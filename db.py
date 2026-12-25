import os
from collections import Counter
from datetime import datetime, timedelta, timezone

import requests

import fetchers

calls = Counter()


def http(method, url, **kw):
    # supabase bills by logged request, so the run says how many it made
    calls[f"{method} {url.rsplit('/', 1)[-1]}"] += 1
    return fetchers.http(method, url, **kw)


def _headers(prefer=None):
    key = os.environ["SUPABASE_KEY"]
    # supabase rejects secret keys sent with a browser user agent
    h = {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "lookout"}
    if prefer:
        h["Prefer"] = prefer
    return h


def _url(table):
    return os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1/" + table


def companies():
    return _all("companies", active="eq.true", order="id")


def filters():
    return http("GET", _url("filters"), headers=_headers(), params={"id": "eq.1"}).json()[0]


def fit_model():
    try:
        rows = http("GET", _url("fit_model"), headers=_headers(), params={"id": "eq.1", "select": "model"}).json()
        model = rows[0]["model"] if rows else None
        return model if isinstance(model, dict) and "w" in model else None
    except Exception:
        # a broken model must never stop jobs from going out
        return None


def _all(table, **params):
    # postgrest caps a reply at 1000 rows, so page through all of them
    out = []
    while True:
        rows = http("GET", _url(table), headers=_headers(), params={
            **params, "limit": "1000", "offset": str(len(out))}).json()
        out += rows
        if len(rows) < 1000:
            return out


def lessons():
    return _all("lessons", select="company_id,external_job_id,title,description,label,fit,created_at", order="id")


def save_lessons(rows):
    if rows:
        http("POST", _url("lessons"), headers=_headers("resolution=merge-duplicates,return=minimal"),
             params={"on_conflict": "company_id,external_job_id"}, json=rows)


def emailed(keys):
    out = {}
    by_company = {}
    for key in keys:
        cid, jid = key.split(":", 1)
        by_company.setdefault(cid, []).append(jid)
    for cid, jids in by_company.items():
        rows = http("GET", _url("seen_jobs"), headers=_headers(), params={
            "select": "company_id,external_job_id,title,description,fit", "company_id": f"eq.{cid}",
            "external_job_id": f"in.({','.join(_quote(j) for j in jids)})"}).json()
        out |= {f"{r['company_id']}:{r['external_job_id']}": r for r in rows}
    return out


def save_model(model, agreement):
    http("POST", _url("fit_model"), headers=_headers("resolution=merge-duplicates,return=minimal"),
         json={"id": 1, "model": model, "agreement": agreement, "trained_at": datetime.now(timezone.utc).isoformat()})


def _quote(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def seen_ids(company_id, ids):
    return _seen(company_id, "external_job_id", ids)


def seen_urls(company_id, urls):
    # an address can be used again by a later job, so only the last 60 days count
    since = (datetime.now(timezone.utc) - timedelta(days=60)).isoformat()
    return _seen(company_id, "url", urls, first_seen_at=f"gt.{since}")


def _seen(company_id, column, ids, **where):
    seen, chunks, cur = set(), [], []
    # look up only these ids, postgrest caps replies at 1000 rows; keep urls short
    for x in ids:
        cur.append(_quote(x))
        if len(cur) >= 500 or sum(len(c) for c in cur) > 4000:
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    for chunk in chunks:
        rows = http("GET", _url("seen_jobs"), headers=_headers(), params={
            "select": column, "company_id": f"eq.{company_id}",
            column: f"in.({','.join(chunk)})", **where}).json()
        seen |= {r[column] for r in rows}
    return seen


def is_repost(company_id, title, location):
    rows = http("GET", _url("seen_jobs"), headers=_headers(), params={
        "select": "id", "company_id": f"eq.{company_id}", "title": f"eq.{title}",
        "location": f"eq.{location}", "limit": "1"}).json()
    return bool(rows)


def emailed_like(company_id, part):
    rows = http("GET", _url("seen_jobs"), headers=_headers(), params={
        "select": "id", "company_id": f"eq.{company_id}", "emailed": "eq.true",
        "external_job_id": f"like.*{part}*", "limit": "1"}).json()
    return bool(rows)


def judged(url, company_id):
    """Why another board already passed on this exact posting, or None."""
    rows = http("GET", _url("seen_jobs"), headers=_headers(), params={
        "select": "drop_reason", "url": f"eq.{url}", "emailed": "eq.false", "company_id": f"neq.{company_id}", "limit": "1"}).json()
    return (rows[0]["drop_reason"] or "title or place") if rows else None


def sent_links(title):
    return http("GET", _url("seen_jobs"), headers=_headers(), params={
        "select": "url,company_id", "emailed": "eq.true", "title": f"eq.{title}"}).json()


def vc_emailed(ats_id):
    # the posting id sits in the apply link on the company's own board and on every vc board
    rows = http("GET", _url("seen_jobs"), headers=_headers(), params={
        "select": "id", "emailed": "eq.true", "url": f"like.*{ats_id}*", "limit": "1"}).json()
    return bool(rows)


def save_jobs(rows):
    for i in range(0, len(rows), 2000):
        http("POST", _url("seen_jobs"), headers=_headers("resolution=ignore-duplicates,return=minimal"),
             params={"on_conflict": "company_id,external_job_id"}, json=rows[i:i + 2000])


def mark_first_run(company_id):
    http("PATCH", _url("companies"), headers=_headers("return=minimal"), params={"id": f"eq.{company_id}"},
         json={"first_run_done": True})


def paused(note_start):
    return http("GET", _url("companies"), headers=_headers(), params={
        "active": "eq.false", "note": f"like.{note_start}*", "order": "name"}).json()


def pause(company_id, note):
    http("PATCH", _url("companies"), headers=_headers("return=minimal"), params={"id": f"eq.{company_id}"},
         json={"active": False, "note": note})


def set_waiting(company, jobs):
    """Remembers jobs whose text could not be read yet, id to when that started."""
    keep = {k: v for k, v in (company.get("overrides") or {}).items() if k != "waiting"}
    http("PATCH", _url("companies"), headers=_headers("return=minimal"), params={"id": f"eq.{company['id']}"},
         json={"overrides": {**keep, **({"waiting": jobs} if jobs else {})}})


def last_id_before(when):
    # first_seen_at has no index, walking back from the newest id stops after a day of rows
    rows = http("GET", _url("seen_jobs"), headers=_headers(), params={
        "select": "id", "first_seen_at": f"lt.{when}", "order": "id.desc", "limit": "1"}).json()
    return rows[0]["id"] if rows else 0


def job_counts():
    return http("GET", _url("job_counts"), headers=_headers(), params={"select": "*", "order": "day"}).json()


def count(table, **params):
    r = http("GET", _url(table), headers=_headers("count=exact"), params={"select": "*", "limit": "1", **params})
    return int(r.headers.get("Content-Range", "*/0").split("/")[-1])


def prune(keep, days=14):
    # old unsent rows whose title can never match are safe to forget; the rest stay as history
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    doomed, last = [], 0
    while True:
        rows = http("GET", _url("seen_jobs"), headers=_headers(), params={
            "select": "id,title", "emailed": "eq.false", "first_seen_at": f"lt.{cutoff}",
            "id": f"gt.{last}", "order": "id", "limit": "1000"}).json()
        if not rows:
            break
        last = rows[-1]["id"]
        doomed += [r["id"] for r in rows if not keep(r["title"] or "")]
    for i in range(0, len(doomed), 500):
        http("DELETE", _url("seen_jobs"), headers=_headers("return=minimal"),
             params={"id": f"in.({','.join(map(str, doomed[i:i + 500]))})"})
    return len(doomed)


def prune_blocked():
    # blocked companies are never checked, so their unsent rows are dead weight; emailed ones stay for the fit model
    ids = [r["id"] for r in http("GET", _url("companies"), headers=_headers(), params={"select": "id", "active": "eq.false"}).json()]
    gone = 0
    for i in range(0, len(ids), 50):
        part = f"in.({','.join(map(str, ids[i:i + 50]))})"
        r = http("DELETE", _url("seen_jobs"), headers=_headers("return=representation"),
                 params={"company_id": part, "emailed": "eq.false", "select": "id"})
        gone += len(r.json())
        # a company switched back on starts fresh instead of mailing every old job
        http("PATCH", _url("companies"), headers=_headers("return=minimal"), params={"id": part}, json={"first_run_done": False})
    return gone


def quiet(days=14):
    # boards with no new job in a while have usually moved or stopped hiring
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows = http("GET", _url("company_activity"), headers=_headers(), params={
        "select": "name,last_new", "added_at": f"lt.{cutoff}", "or": f"(last_new.lt.{cutoff},last_new.is.null)",
        "order": "last_new.asc.nullsfirst"}).json()
    return [f"{r['name']}: last new job {(r['last_new'] or 'never')[:10]}" for r in rows]


def failing():
    rows = http("GET", _url("company_health"), headers=_headers(),
                params={"select": "last_error,companies!inner(name)", "last_error": "not.is.null",
                        "companies.active": "is.true"}).json()
    # a 429 from one run's machine clears on the next, only one lasting an hour is news
    return [f"{r['companies']['name']}: {r['last_error'][:150]}" for r in rows
            if ("429 Client Error" not in r["last_error"] or r["last_error"].startswith("notified: "))
            and not r["last_error"].startswith("empty since ")]


def all_health():
    return {r["company_id"]: r for r in _all("company_health", order="company_id")}


def save_health(rows):
    # one request for every company keeps supabase's request logs small
    if rows:
        http("POST", _url("company_health"), headers=_headers("resolution=merge-duplicates,return=minimal"), json=rows)


def inbox(company_id):
    """Newest job list sent by the browser button, older ones are dropped."""
    rows = http("GET", _url("inbox"), headers=_headers(), params={
        "company_id": f"eq.{company_id}", "order": "received_at.desc", "limit": 1, "select": "id,jobs"}).json()
    if not rows:
        return []
    http("DELETE", _url("inbox"), headers=_headers(), params={"company_id": f"eq.{company_id}", "id": f"lt.{rows[0]['id']}"})
    return rows[0]["jobs"]


def known():
    """Lowercased names and boards of every company on record, on or off."""
    rows = _all("companies", select="name,board", order="id")
    return {r["name"].lower() for r in rows} | {r["board"].lower() for r in rows}


def add_company(row):
    # the board index rejects a company seen before, blocked ones included
    try:
        http("POST", _url("companies"), headers=_headers("return=minimal"), json=row)
        return True
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code == 409:
            return False
        raise
