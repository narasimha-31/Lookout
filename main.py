import hashlib
import os
import random
import re
import sys
import time
import traceback
from collections import Counter
from threading import Lock
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

import db
import fetchers
import filters as flt
import fit
import mail

NEWEST = 200
# these two serve 10 or 20 a page; dejobs is read one company at a time, so its pages set the run length
PAGED_NEWEST = {"workday": 100, "dejobs": 50}
# vc boards list tens of thousands of jobs worldwide
FIRST_CHECK = 2000
DEEP_PER_RUN = 20


def load_env(path=".env"):
    if not os.path.exists(path):
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


def _row(company, job, emailed=False, repost=False, description=None, score=None, reason=None):
    # a posting listing dozens of offices overflows the database index
    return {"company_id": company["id"], "external_job_id": job.id, "title": job.title[:300], "location": job.location[:500],
            "url": job.url, "emailed": emailed, "possible_repost": repost, "description": description, "fit": score,
            "drop_reason": reason and reason[:300]}


VC = ("consider", "getro")
WAIT = timedelta(hours=1)
# vc boards share startups, one posting shows up on several; ids sent this run, the database covers earlier runs
VC_SENT, VC_LOCK = set(), Lock()
# one employer can list the same posting on two boards, same title and number in the link
SENT = {}


def _numbers(url):
    return set(re.findall(r"\d{5,}", url))


def _sent_elsewhere(cid, title, url):
    # a company's own links share codes, so only other companies count
    nums = _numbers(url)
    if not nums:
        return False
    with VC_LOCK:
        if any(SENT.get((title, n), cid) != cid for n in nums):
            return True
        if any(nums & _numbers(r["url"]) for r in db.sent_links(title) if r["company_id"] != cid):
            return True
        SENT.update({(title, n): cid for n in nums})
    return False


def _ats_id(url):
    """The startup board's own posting id in a link, the same whichever vc board lists it."""
    m = (re.search(r"gh_jid=(\d+)", url) or re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", url, re.I)
         or re.search(r"/(\d{6,})(?:[/?#]|$)", url))
    return m and m[1].lower()


def _why(company, job, text, years, f):
    """The first rule that drops this job, or None."""
    name = job.company or company["name"]
    checks = [
        # sitemap boards only have the link text until the posting is read
        lambda: not (flt.title_ok(job.title, f) or flt.title_maybe(job.title, f)) and "title on the posting",
        lambda: not text and flt.title_wide(job.title, f) and "wide title with no description",
        lambda: not text and re.search(r"\bintern(ship)?s?\b|co-?op", job.title, re.I) and "intern title with no description",
        lambda: text and flt.jd_drop(job.title, job.location, text),
        lambda: text and flt.contract_work(job.title, text),
        lambda: text and flt.c2c_only(text) and "c2c only",
        lambda: text and (tool := flt.work_tool(name, job.title, text)) and f"company system: {tool[:120]}",
        lambda: text and (flt.not_cs(text, job.title) and f"degree or finance work: {flt.not_cs(text, job.title)}"),
        lambda: flt.finance_gate(job.title, text),
        lambda: (flt.software_required(text) or "") and f"software language: {flt.software_required(text)}",
        lambda: (flt.dealbreakers(text, f) or [None])[0],
        lambda: flt.student_only(job.title, text) and "internship needs enrollment",
        lambda: flt.google_senior(name, job.title) and "google senior level",
        lambda: flt.gis_senior(job.title) and "senior gis",
        lambda: flt.senior_data_engineer(job.title) and "senior data engineer",
        # with no location listed the title can name the place, "Frankfurt, Germany Working Student"
        lambda: not flt.location_ok(job.location, f) and "location",
        lambda: flt.abroad(job.location, text if job.location else f"{job.title}\n{text}", f) and "outside the us",
        lambda: years is not None and years > flt.max_years(job.title) and f"asks {years} years",
        # a million or more is funding or revenue, not pay
        lambda: flt.PAY_MAX < (flt.pay_floor(text) or 0) < 1_000_000 and f"pay starts at {flt.pay(text)}",
    ]
    return next((r for r in (c() for c in checks) if r), None)


def _posting(job_id):
    # the number a web address ends in stays the same when the title in it is edited
    last = job_id.rstrip("/").rsplit("/", 1)[-1] if job_id.startswith("http") else ""
    return last if fetchers.GUID.fullmatch(last) or re.fullmatch(r"\d{6,}", last) else None


def check(company, f, before=None, model=None, save=None, deep=False):
    """Returns (emails sent, jobs listed, fingerprint of the job list)."""
    f = {**f, **{k: v for k, v in (company.get("overrides") or {}).items() if k in f}}
    # a run hands in one list, so unsent rows from every company go to the database together
    save = save or db.save_jobs
    # after the first check only the newest jobs matter
    paged = (company.get("overrides") or {}).get("newest") or PAGED_NEWEST.get(company["platform"], NEWEST)
    newest = paged if company["first_run_done"] and not deep else FIRST_CHECK
    mark = lambda ids: hashlib.sha1("\n".join(sorted(ids)).encode()).hexdigest()[:16]
    # workday limits how often it is asked, so its five pages are only read when the first one changed
    top = fetchers.peek(company) if company["first_run_done"] and not deep else None
    if top is not None and mark(top) == (before or {}).get("ids_hash"):
        return 0, (before or {}).get("last_job_count") or 0, mark(top)
    jobs = list({j.id: j for j in fetchers.fetch_list(company, newest)}.values())
    fingerprint = mark(j.id for j in jobs) if top is None else mark(top)

    if not company["first_run_done"]:
        db.save_jobs([_row(company, j) for j in jobs])
        # an empty first read is a board hiccup; marking it done would mail every open job next time
        if jobs:
            db.mark_first_run(company["id"])
        return 0, len(jobs), fingerprint
    # same list as last time means nothing new
    if fingerprint == (before or {}).get("ids_hash"):
        return 0, len(jobs), fingerprint
    # some wordpress sites reupload every job under a new id a few times a day
    if company["platform"] == "wpjobs":
        known = db.seen_urls(company["id"], [j.url for j in jobs])
        listed, jobs = len(jobs), [j for j in jobs if j.url not in known]
    else:
        listed = len(jobs)

    blank = [j.id for j in jobs if not j.title]
    if blank:
        known = db.seen_ids(company["id"], blank)
        jobs = [j for j in jobs if j.title or j.id not in known]
        jobs = fetchers.fill_titles(company, jobs)
    # only matching titles are looked up by id, supabase logs every request url and long id lists fill the log quota
    jobs_ok = [j for j in jobs if flt.title_ok(j.title, f) or flt.title_maybe(j.title, f)]
    seen = db.seen_ids(company["id"], [j.id for j in jobs_ok]) if jobs_ok else set()
    new = [j for j in jobs_ok if j.id not in seen]
    skipped = [j for j in new if not flt.location_ok(j.location, f)]
    # the rest still gets stored, duplicates are ignored by the database
    ok_ids = {j.id for j in jobs_ok}
    others = [j for j in jobs if j.id not in ok_ids]
    if skipped or others:
        save([_row(company, j, reason="location") for j in skipped] + [_row(company, j) for j in others])

    sent, waiting = 0, (company.get("overrides") or {}).get("waiting") or {}
    held = {}
    skipped_ids = {j.id for j in skipped}
    for job in (j for j in new if j.id not in skipped_ids):
        name = job.company or company["name"]
        # company and title rules need no description, so the page is not even fetched
        why = flt.employer_title_drop(name, job.title) or (flt.offshore(name) and "offshore firm")
        # built in relists companies whose own boards are already checked
        if not why and company["platform"] == "builtin" and _plain(name) in tracked():
            why = "tracked directly"
        if why:
            save([_row(company, job, reason=why)])
            continue
        jd = _detail(company, job)
        if jd is None:
            # most of these load a few runs later, after an hour it is sent with only its link
            since = waiting.get(job.id) or datetime.now(timezone.utc).isoformat()
            if datetime.fromisoformat(since) > datetime.now(timezone.utc) - WAIT:
                held[job.id] = since
                continue
            jd = ""
        text = flt.html_to_text(jd)
        years = flt.years_required(text)
        why = _why(company, job, text, years, f)
        if why:
            save([_row(company, job, reason=why)])
            continue
        # an edited title changes the address of a posting already sent
        number = _posting(job.id)
        if number and db.emailed_like(company["id"], number):
            save([_row(company, job, reason="already sent, title edited")])
            continue
        ats = _ats_id(job.url) if company["platform"] in VC else None
        with VC_LOCK:
            dup = ats and (ats in VC_SENT or db.vc_emailed(ats))
            if ats and not dup:
                VC_SENT.add(ats)
        if dup:
            save([_row(company, job, reason="already sent from another vc board")])
            continue
        # vc boards relist big employers under a bought startup's name, visa jobs as "pismo"
        before = company["platform"] in VC and db.judged(job.url, company["id"])
        if before:
            save([_row(company, job, reason=f"judged on another board: {before}"[:300])])
            continue
        if _sent_elsewhere(company["id"], job.title, job.url):
            save([_row(company, job, reason="already sent from another board")])
            continue
        repost = db.is_repost(company["id"], job.title[:300], job.location[:500])
        flags = []
        if repost:
            flags.append("possible repost")
        if not text:
            flags.append("no description on this board, check sponsorship on the posting")
        tags = (["ENTRY"] if flt.entry_level(job.title, text) else []) + (["ENERGY"] if flt.ENERGY.search(name) else []) + (
            ["NO JD"] if not text else []) + (["CONTRACT"] if flt.contract(job.title, text) else []) + (
            ["SPONSOR-FRIENDLY"] if flt.sponsor_friendly(name, text) else []) + (
            ["H-1B"] if (company.get("h1b_new") or 0) >= 5 else [])
        if (company.get("h1b_new") or 0) >= 5:
            flags.append(f"sponsored {company['h1b_new']} new H-1Bs in FY2026")
        label = f"{job.company} (via {company['name']})" if job.company else company["name"]
        first_seen = datetime.now(ZoneInfo("America/Chicago")).strftime("%b %d, %I:%M %p CT")
        score = fit.score(model, job.title, text)
        fit_line = fit.label(model, job.title, text)
        if flt.fit_boost(name, job.location):
            # texas and energy companies rank higher
            score = score if score is None else min(1.0, score + 0.1)
            fit_line = f"{round(score * 100)}% (raised for Texas or energy)" if score is not None else fit_line
            flags.append("Texas or energy company")
        posted, posted_line = _posted(job), None
        if posted:
            day, age = posted
            posted_line = f"{day:%b %d, %Y} ({'today' if age < 1 else f'{age} days ago'})"
            if age > 14:
                tags = [f"OLD {day:%b %d}".upper()] + tags
        # send before saving so a failed send is retried next run
        mail.send(mail.job_email(label, job, jd, flags, first_seen, fit=fit_line, key=f"{company['id']}:{job.id}", tags=tags,
                                 posted=posted_line))
        db.save_jobs([_row(company, job, emailed=True, repost=repost, description=text[:fit.TEXT_CHARS], score=score)])
        sent += 1
    if held != waiting:
        db.set_waiting(company, held)
    # no fingerprint, so an unchanged list is still read again for the held jobs
    return sent, listed, None if held else fingerprint


def _posted(job):
    """The day the board first published this job and its age in days, or None."""
    raw = job.raw if isinstance(job.raw, dict) else {}
    # greenhouse, smartrecruiters, ashby, adp, paylocity
    when = next((raw[k] for k in ("first_published", "releasedDate", "publishedAt", "postDate", "PublishedDate") if raw.get(k)), None)
    try:
        day = datetime.fromisoformat(when).astimezone(ZoneInfo("America/Chicago")).date()
    except (TypeError, ValueError):
        return None
    return day, (datetime.now(ZoneInfo("America/Chicago")).date() - day).days


def _detail(company, job):
    """The posting's html, "" when the page has none, None when it could not be reached."""
    for _ in range(2):
        try:
            return fetchers.fetch_detail(company, job)
        except Exception:
            pass
    return None


@lru_cache(maxsize=1)
def tracked():
    return {_plain(n) for n in db.known()}


def _plain(name):
    # built in writes "Centene Corporation" and "Coherent Corp."
    return re.sub(r"[\s,]+(corporation|corp|inc|llc|company|co|ltd)\.?$", "", name.lower().strip())


def _quietly(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except Exception:
        return None


def _one(c, f, before, model=None, save=None, deep=False):
    """Returns (emails sent, failed, health row, down alert)."""
    row = {"company_id": c["id"], "last_success_at": before.get("last_success_at"),
           "last_job_count": before.get("last_job_count"), "last_error": before.get("last_error"),
           "ids_hash": before.get("ids_hash"), "deep_at": before.get("deep_at")}
    try:
        n, count, fingerprint = check(c, f, before, model, save, deep)
    except Exception as e:
        error = f"{type(e).__name__}: {e}"[:1000]
        last_ok = before.get("last_success_at")
        # short blips like rate limits are normal, only report boards down for over an hour
        down_long = not last_ok or datetime.fromisoformat(last_ok) < datetime.now(timezone.utc) - timedelta(hours=3)
        notified = (before.get("last_error") or "").startswith("notified: ")
        alert = (f"{c['name']} fetch failed", f"Not working for over an hour.\n\n{error}", c["platform"]) if down_long and not notified else None
        if down_long or notified:
            error = "notified: " + error
        return 0, 1, {**row, "last_error": error}, alert
    alert, error, now = None, None, datetime.now(timezone.utc)
    if count == 0 and (before.get("last_job_count") or 0) > 0:
        # boards often come back empty for a run or two, only an hour of nothing is news
        since = re.match(r"empty since (\S+)", before.get("last_error") or "")
        since = datetime.fromisoformat(since[1]) if since else now
        if since < now - timedelta(hours=1):
            alert = (f"{c['name']} returned zero jobs", "The job board returned no jobs. It may be under maintenance, "
                     "have nothing posted right now, or have moved to a new address.", c["platform"])
        else:
            count, error = before["last_job_count"], f"empty since {since.isoformat()}"
    return n, 0, {**row, "last_success_at": now.isoformat(), "last_job_count": count,
                  "last_error": error, "ids_hash": fingerprint,
                  "deep_at": datetime.now(timezone.utc).isoformat() if deep else row["deep_at"]}, alert


def workday_down(now=None):
    # workday's weekly update takes its sites down friday 11 pm to saturday 3 am pacific
    t = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("America/Los_Angeles"))
    return (t.weekday() == 4 and t.hour >= 23) or (t.weekday() == 5 and t.hour < 3)


def run():
    f = db.filters()
    companies = [c for c in db.companies() if not flt.offshore(c["name"])]
    if workday_down():
        companies = [c for c in companies if c["platform"] != "workday"]
    # once workday says 429 the rest are skipped, so nobody should always be last
    random.shuffle(companies)
    health = db.all_health()
    model = db.fit_model()
    # companies sit on different job boards, so a few at once is still polite
    took, unsent = {}, []

    refused, skipped = Counter(), Counter()
    # some workday boards are not sorted newest first, so a new job can sit past the pages read every run
    hour_ago = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    due = [c for c in companies if (c.get("overrides") or {}).get("unsorted") and c["first_run_done"]
           and ((health.get(c["id"]) or {}).get("deep_at") or "") < hour_ago]
    # the longest waiting first, a few per run so one run never asks a site for thousands of pages
    deep = {c["id"] for c in sorted(due, key=lambda c: (health.get(c["id"]) or {}).get("deep_at") or "")[:DEEP_PER_RUN]}

    def timed(c):
        before = health.get(c["id"]) or {}
        # a site that keeps answering 429 is refusing this machine, asking the rest only adds to it
        if refused[c["platform"]] >= 5:
            skipped[c["platform"]] += 1
            return 0, 0, {"company_id": c["id"], **{k: before.get(k) for k in
                                                    ("last_success_at", "last_job_count", "last_error", "ids_hash", "deep_at")}}, None
        start = time.monotonic()
        try:
            result = _one(c, f, before, model, unsent.extend, c["id"] in deep)
            if result[1] and "429 Client Error" in (result[2]["last_error"] or ""):
                refused[c["platform"]] += 1
            return result
        finally:
            took[c["id"]] = (time.monotonic() - start, c["platform"])

    start = time.monotonic()
    with ThreadPoolExecutor(12) as pool:
        results = list(pool.map(timed, companies))
    slowest = ", ".join(f"{p} {s:.0f}s" for s, p in sorted(took.values(), reverse=True)[:10])
    print(f"work {sum(s for s, _ in took.values()):.0f}s over 12 workers, took {time.monotonic() - start:.0f}s, slowest {slowest}")
    if skipped:
        print("skipped after 429s " + ", ".join(f"{k} {v}" for k, v in skipped.items()))
        for platform, n in skipped.items():
            subject = f"{platform.title()} is turning Lookout away"
            # once a day is enough to know
            if not _quietly(mail.sent_lately, f"subject:({subject})"):
                _quietly(mail.send, mail.notice(subject, f"{n} {platform} boards were skipped this run after repeated 429s. "
                                                         "They are tried again on the next run."))
    if unsent:
        _quietly(db.save_jobs, unsent)
    _quietly(db.save_health, [r[2] for r in results])
    # an outage spreads, later boards on a site already reported are the same news
    known = Counter(c["platform"] for c in companies
                    if ((health.get(c["id"]) or {}).get("last_error") or "").startswith("notified: "))
    down = [r[3][:2] for r in results if r[3] and known[r[3][2]] <= 3]
    # a whole job site going down is one piece of news, not a hundred
    if len(down) > 3:
        # the kind of error says whether it is an outage or the site turning us away
        kinds = Counter(re.sub(r" for url.*|https?://\S+|\(host=.*", "", body.split("\n\n")[-1])[:80] for _, body in down)
        _quietly(mail.send, mail.notice(f"{len(down)} job boards are not responding",
                                        "Down for over an hour or returning no jobs. Often maintenance.\n\n"
                                        + "\n".join(f"{n} x {k}" for k, n in kinds.most_common()) + "\n\n"
                                        + "\n".join(subject for subject, _ in down)))
    else:
        for subject, body in down:
            _quietly(mail.send, mail.notice(subject, body))
    if db.calls:
        print("database requests " + ", ".join(f"{k} {v}" for k, v in db.calls.most_common()))
    sent, failed = sum(r[0] for r in results), sum(r[1] for r in results)
    print(f"checked {len(companies)} companies, {sent} new jobs, {failed} failed")
    return len(companies), sent


def _agreed(rows):
    rows = [r for r in rows if r.get("fit") is not None]
    return sum((r["fit"] >= 0.5) == (r["label"] > 0) for r in rows), len(rows)


def learn():
    """Saves today's stars and deletes as lessons, retrains on every lesson, and says how often the score agreed."""
    reacted = mail.reactions()
    jobs = db.emailed(list(reacted))
    before = {f"{r['company_id']}:{r['external_job_id']}": r["label"] for r in db.lessons()}
    # a delete over a dead link says nothing about the job
    dead_links = {c["id"] for c in db.companies() if (c.get("overrides") or {}).get("no_lessons")}
    new = [{"company_id": row["company_id"], "external_job_id": row["external_job_id"], "title": row["title"],
            "description": row["description"], "label": label, "source": "star" if label > 0 else "trash", "fit": row["fit"]}
           for key, label in reacted.items() if (row := jobs.get(key)) and before.get(key) != label
           and row["company_id"] not in dead_links]
    db.save_lessons(new)
    every = db.lessons()
    model = fit.train([(r["title"] or "", r["description"] or "", r["label"]) for r in every])
    a, n = _agreed(new)
    a50, n50 = _agreed([r for r in every if r.get("fit") is not None][-50:])
    line = (f"Fit agreed with you on {a} of {n} reactions today, {a50} of {n50} over the last 50."
            + ("" if model else f" Still learning: needs {fit.MIN_EACH} starred and {fit.MIN_EACH} deleted jobs."))
    db.save_model(model, line)
    return line


def heartbeat():
    since = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    companies = len(db.companies())
    # counting by date scans the whole table and times out, ids are indexed
    after = f"gt.{db.last_id_before(since)}"
    seen = db.count("seen_jobs", id=after)
    emailed = db.count("seen_jobs", id=after, emailed="eq.true")
    bad = db.failing()
    try:
        fit_line = learn()
    except Exception as e:
        # gmail or training trouble must not stop the daily summary
        fit_line = f"Fit model not updated today ({type(e).__name__})."
    f = db.filters()
    old = _quietly(db.prune, lambda title: flt.title_ok(title, f) or flt.title_maybe(title, f)) or 0
    gone = _quietly(db.prune_blocked) or 0
    days = _quietly(db.job_counts) or []
    total = {k: sum(d[k] for d in days) for k in ("seen", "matched", "cut", "emailed")}
    since = datetime.fromisoformat(days[0]["day"]).strftime("%b %d") if days else ""
    totals = (f"Since {since}: {total['seen']:,} postings checked, {total['matched']:,} matched your roles, "
              f"{total['cut']:,} cut by the rules, {total['emailed']:,} emailed.\n") if days else ""
    body = (f"Watching {companies} companies.\nLast 24 hours: {seen} new postings seen, {emailed} emailed to you.\n{totals}"
            + ("\nFailing boards:\n" + "\n".join(bad) if bad else "\nAll job boards working.") + f"\n\n{fit_line}"
            + f"\nCleanup: {old} unrelated postings over 14 days old and {gone} from blocked companies deleted.")
    mail.send(mail.notice(f"Lookout daily: {emailed} sent, {len(bad)} failing", body))


AUDIT_JDS = 10
AUDIT_BLOCK = 4


def _audit_one(c, f):
    """Returns (descriptions read, the dealbreaker lines found) for the company's newest matching jobs."""
    # student programs carry their own sponsorship line, it says nothing about full-time roles
    jobs = [j for j in fetchers.fetch_list(c, NEWEST)
            if (flt.title_ok(j.title, f) or flt.title_maybe(j.title, f)) and flt.location_ok(j.location, f)
            and not re.search(r"\bintern(s|ship)?\b|co-?op\b|summer analyst", j.title, re.I)]
    # one job posted in five cities is still one job
    titles = set()
    jobs = [j for j in jobs if not (j.title.strip().lower() in titles or titles.add(j.title.strip().lower()))]
    read, hits = 0, []
    for job in jobs:
        if read == AUDIT_JDS:
            break
        text = flt.html_to_text(fetchers.fetch_detail(c, job))
        # only us jobs count, some boards list no location so the description has to say
        # the posting page can fill in a place the list left as "2 Locations"
        if (not (flt.title_ok(job.title, f) or flt.skills_ok(text)) or not flt.location_ok(job.location, f)
                or flt.abroad(job.location, text, f)):
            continue
        read += 1
        hits += flt.dealbreakers(text, f)[:1]
    return read, hits


def audit():
    # companies change their wording, so recheck every company's newest descriptions each week
    f = db.filters()
    # vc boards mix many startups, each job is already checked on its own
    companies = [c for c in db.companies() if c["platform"] not in ("consider", "getro")]

    def safe(c):
        try:
            return _audit_one(c, f)
        except Exception:
            return 0, []
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(safe, companies))
    paused, close = [], []
    day = datetime.now(ZoneInfo("America/Chicago")).strftime("%Y-%m-%d")
    for c, (read, hits) in zip(companies, results):
        # 4 of 10 can be one internship program's wording, so most of them have to say it
        if len(hits) >= AUDIT_BLOCK and len(hits) * 2 > read:
            db.pause(c["id"], f"blocked: no sponsorship {len(hits)}/{read} (weekly check {day})")
            paused.append(f"{c['name']}: {len(hits)} of {read}, e.g. {hits[0][:110]}")
        elif hits:
            close.append(f"{c['name']}: {len(hits)} of {read}")
    body = (f"Checked the newest descriptions at {len(companies)} companies.\n\n"
            + ("Paused, 4 or more say no sponsorship or citizenship:\n" + "\n".join(paused) if paused else "Nothing paused.")
            + ("\n\nClose, still tracked:\n" + "\n".join(close) if close else ""))
    mail.send(mail.notice(f"Lookout weekly: {len(paused)} paused", body))


if __name__ == "__main__":
    load_env()
    try:
        audit() if "--audit" in sys.argv else heartbeat() if "--heartbeat" in sys.argv else learn() if "--learn" in sys.argv else run()
    except Exception as e:
        # never print details, the logs are public
        print(f"run failed: {type(e).__name__}")
        _quietly(mail.send, mail.notice("tracker failed", traceback.format_exc()))
        sys.exit(1)
