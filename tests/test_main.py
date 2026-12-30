import re
from datetime import datetime, timezone
import pytest

import main
from fetchers import Job

F = {"title_include": ["analyst"], "title_exclude": ["senior"], "dealbreakers": ["no sponsorship"],
     "locations_allowed": ["TX"], "locations_blocked": ["India"]}


@pytest.fixture
def world(monkeypatch):
    w = {"jobs": [], "jd": {}, "saved": [], "sent": [], "health": {}, "marked": [], "fail": set(), "send_fails": False}

    def fetch_list(c, newest=None):
        if c["id"] in w["fail"]:
            raise RuntimeError("boom https://secret.example/jobs")
        return w["jobs"]

    def send(msg):
        if w["send_fails"]:
            raise OSError("smtp down")
        w["sent"].append(msg["Subject"])

    monkeypatch.setattr(main.fetchers, "fetch_list", fetch_list)
    monkeypatch.setattr(main.fetchers, "peek", lambda c: None)
    monkeypatch.setattr(main.fetchers, "fetch_detail", lambda c, j: w["jd"].get(j.id, "<p>Great job using SQL</p>"))
    monkeypatch.setattr(main.db, "save_jobs", lambda rows: w["saved"].extend(rows))
    monkeypatch.setattr(main.db, "seen_ids", lambda cid, ids: {r["external_job_id"] for r in w["saved"]} & set(ids))
    monkeypatch.setattr(main.db, "mark_first_run", lambda cid: w["marked"].append(cid))
    monkeypatch.setattr(main.db, "is_repost", lambda cid, t, loc: any(
        r["title"] == t and r["location"] == loc for r in w["saved"]))
    monkeypatch.setattr(main.db, "emailed_like", lambda cid, part: any(
        r["emailed"] and part in r["external_job_id"] for r in w["saved"]))
    monkeypatch.setattr(main.db, "judged", lambda url, cid: next(
        (r.get("drop_reason") or "title or place" for r in w["saved"] if r["url"] == url and r["company_id"] != cid and not r["emailed"]), None))
    monkeypatch.setattr(main.db, "sent_links", lambda t: [{"url": r["url"], "company_id": r["company_id"]} for r in w["saved"] if r["emailed"] and r["title"] == t])
    monkeypatch.setattr(main.db, "all_health", lambda: {k: dict(v) for k, v in w["health"].items()})
    monkeypatch.setattr(main.db, "save_health", lambda rows: [w["health"].__setitem__(r["company_id"], r) for r in rows])
    monkeypatch.setattr(main.db, "filters", lambda: w.get("filters", F))
    monkeypatch.setattr(main.db, "fit_model", lambda: None)
    monkeypatch.setattr(main.mail, "send", send)
    monkeypatch.setenv("GMAIL_USER", "me@example.com")
    monkeypatch.setenv("ALERT_TO", "me@example.com")
    return w


def company(cid=1, first_run_done=True):
    return {"id": cid, "name": "Acme", "platform": "greenhouse", "first_run_done": first_run_done, "overrides": {}}


def test_reuploaded_job_is_not_mailed_again(world, monkeypatch):
    monkeypatch.setattr(main.db, "seen_urls", lambda cid, urls: {r["url"] for r in world["saved"]} & set(urls))
    board = {**company(), "platform": "wpjobs"}
    world["jobs"] = [job(1)]
    assert main.check(board, F)[0] == 1
    world["jobs"] = [Job("2", "Data Analyst", "Houston, TX", "https://x/1"), job(3)]
    assert main.check(board, F)[0] == 1
    assert [r["external_job_id"] for r in world["saved"]] == ["1", "3"]


def job(i, title="Data Analyst", loc="Houston, TX"):
    return Job(str(i), title, loc, f"https://x/{i}")


def test_emailed_job_saves_description_and_fit(world, monkeypatch):
    monkeypatch.setattr(main.fit, "score", lambda model, title, text: 0.9)
    world["jobs"] = [job(1)]
    assert main.check(company(), F, model={"w": {}, "b": 0, "good": 30, "bad": 30})[0] == 1
    row = [r for r in world["saved"] if r["emailed"]][0]
    # austin is in texas, which raises the fit
    assert row["fit"] == 1.0 and "SQL" in row["description"]


def test_email_shows_when_the_board_first_posted_it(world, monkeypatch):
    mails = []
    monkeypatch.setattr(main.mail, "send", mails.append)
    now = datetime.now(timezone.utc)
    old = Job("1", "Data Analyst", "Houston, TX", "https://x/1", {"first_published": "2026-07-23T16:58:02-04:00"})
    new = Job("2", "BI Analyst", "Austin, TX", "https://x/2", {"first_published": now.isoformat()})
    bare = Job("3", "Ops Analyst", "Dallas, TX", "https://x/3", None)
    world["jobs"] = [old, new, bare]
    main.check(company(), F)
    text = [m.get_body(("plain",)).get_content() for m in mails]
    assert mails[0]["Subject"].startswith("OLD JUL 23 | ") and "First posted: Jul 23, 2026 (" in text[0]
    assert "OLD" not in mails[1]["Subject"] and "First posted: " in text[1] and "(today)" in text[1]
    assert "First posted" not in text[2]


def test_broken_model_still_emails(world, monkeypatch):
    monkeypatch.setattr(main.db, "companies", lambda: [company()])
    monkeypatch.setattr(main.db, "fit_model", lambda: None)
    world["jobs"] = [job(1)]
    main.run()
    assert world["sent"] == ["yrs ? | Data Analyst | Acme | Houston, TX | SQL"]


def test_first_run_saves_all_and_sends_nothing(world):
    world["jobs"] = [job(1), job(2, "Welder")]
    assert main.check(company(first_run_done=False), F)[:2] == (0, 2)
    assert len(world["saved"]) == 2 and world["sent"] == [] and world["marked"] == [1]


def test_new_matching_job_is_emailed_once(world):
    world["jobs"] = [job(1)]
    assert main.check(company(), F)[0] == 1
    assert world["sent"] == ["yrs ? | Data Analyst | Acme | Houston, TX | SQL"]
    assert main.check(company(), F)[0] == 0


def test_rejected_jobs_are_saved_not_emailed(world):
    world["jobs"] = [job(1), job(2), job(3, "Welder"), job(4, loc="Pune, India")]
    world["jd"] = {"1": "<p>5+ years of experience</p>", "2": "<p>No sponsorship available</p>"}
    assert main.check(company(), F)[:2] == (0, 4)
    assert {r["external_job_id"] for r in world["saved"]} == {"1", "2", "3", "4"}
    assert not any(r["emailed"] for r in world["saved"])


def test_experience_cutoff(world):
    world["jobs"] = [job(1), job(2), job(3)]
    world["jd"] = {"1": "<p>5-7 years of experience</p>", "2": "<p>1-3 years of experience with SQL</p>",
                   "3": "<p>2+ years of experience with Tableau</p>"}
    assert main.check(company(), F)[0] == 2


def test_every_role_caps_at_three_years(world):
    world["jobs"] = [job(1, "Data Engineer"), job(2, "BI Analyst"), job(3, "Data Analyst")]
    world["jd"] = {"1": "<p>4 years of experience with SQL</p>", "2": "<p>3 years of experience with SQL</p>",
                   "3": "<p>4+ years of experience with SQL</p>"}
    assert main.check(company(), F)[0] == 1


def test_senior_titles_cap_at_three_years(world):
    world["jobs"] = [job(1, "Senior Data Analyst"), job(2, "Sr. Analytics Analyst"), job(3, "Senior BI Analyst")]
    world["jd"] = {"1": "<p>5+ years of experience with SQL</p>", "2": "<p>4 years of experience with SQL</p>",
                   "3": "<p>Great team, SQL daily</p>"}
    # no years stated still goes out, the reader may have missed them
    assert main.check(company(), {**F, "title_exclude": []})[0] == 1


def test_data_title_without_data_tools_is_skipped(world):
    world["jobs"] = [job(1), job(2)]
    world["jd"] = {"1": "<p>Track orders and answer calls</p>", "2": ""}
    assert main.check(company(), F)[0] == 1


def test_no_description_sends_any_matching_title(world):
    world["jobs"] = [job(1, "Supply Chain Analyst"), job(2, "Welder")]
    world["jd"] = {"1": "", "2": ""}
    assert main.check(company(), F)[0] == 1


def test_failed_send_is_retried_next_run(world):
    world["jobs"] = [job(1)]
    world["send_fails"] = True
    with pytest.raises(OSError):
        main.check(company(), F)
    assert world["saved"] == []
    world["send_fails"] = False
    assert main.check(company(), F)[0] == 1


def test_repost_flagged(world):
    world["saved"].append({"company_id": 1, "external_job_id": "old", "title": "Data Analyst",
                           "location": "Houston, TX", "emailed": True})
    world["jobs"] = [job(9)]
    main.check(company(), F)
    assert world["saved"][-1]["possible_repost"] is True


def test_one_failing_company_does_not_stop_others(world, monkeypatch, capsys):
    monkeypatch.setattr(main.db, "companies", lambda: [company(1), company(2)])
    world["fail"] = {1}
    world["jobs"] = [job(1)]
    assert main.run() == (2, 1)
    assert sorted(world["sent"]) == ["Acme fetch failed", "yrs ? | Data Analyst | Acme | Houston, TX | SQL"]
    out = capsys.readouterr().out
    assert out.splitlines()[-1] == "checked 2 companies, 1 new jobs, 1 failed"


def test_failure_alert_only_once_and_recovery_clears(world, monkeypatch):
    monkeypatch.setattr(main.db, "companies", lambda: [company(1)])
    world["fail"] = {1}
    main.run()
    main.run()
    assert world["sent"].count("Acme fetch failed") == 1
    world["fail"] = set()
    main.run()
    assert world["health"][1]["last_error"] is None


def test_short_blip_sends_no_email(world, monkeypatch):
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(main.db, "companies", lambda: [company(1)])
    world["health"][1] = {"last_success_at": (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()}
    world["fail"] = {1}
    main.run()
    world["health"][1]["last_success_at"] = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    main.run()
    assert world["sent"] == []
    world["health"][1]["last_success_at"] = (datetime.now(timezone.utc) - timedelta(hours=4)).isoformat()
    main.run()
    main.run()
    assert world["sent"] == ["Acme fetch failed"]


def test_zero_jobs_warns_once(world, monkeypatch):
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(main.db, "companies", lambda: [company(1)])
    world["health"][1] = {"last_job_count": 10}
    main.run()
    main.run()
    assert world["sent"] == []
    world["health"][1]["last_error"] = "empty since " + (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    main.run()
    main.run()
    assert world["sent"] == ["Acme returned zero jobs"]


def test_one_empty_read_sends_no_email(world, monkeypatch):
    monkeypatch.setattr(main.db, "companies", lambda: [company(1)])
    world["health"][1] = {"last_job_count": 10}
    main.run()
    world["jobs"] = [job(1)]
    main.run()
    assert world["sent"] == ["yrs ? | Data Analyst | Acme | Houston, TX | SQL"]
    assert world["health"][1]["last_error"] is None


def test_crash_prints_no_details(world, monkeypatch, capsys):
    monkeypatch.setattr(main.db, "filters", lambda: (_ for _ in ()).throw(RuntimeError("https://secret.example")))
    monkeypatch.setattr(main, "load_env", lambda: None)
    import runpy
    with pytest.raises(SystemExit):
        runpy.run_module("main", run_name="__main__")
    out = capsys.readouterr().out
    assert "secret" not in out


def test_portfolio_email_names_startup(world):
    world["jobs"] = [Job("1", "Data Analyst", "Austin, TX", "https://x/1", {}, "Startup Co")]
    world["jd"] = {"1": ""}
    c = {**company(), "name": "Accel portfolio"}
    assert main.check(c, F)[0] == 1
    assert world["sent"] == ["NO JD | Data Analyst | Startup Co (via Accel portfolio) | Austin, TX"]


def test_unchanged_board_skips_database(world, monkeypatch):
    monkeypatch.setattr(main.db, "companies", lambda: [company(1)])
    world["jobs"] = [job(1)]
    main.run()
    lookups = []
    monkeypatch.setattr(main.db, "seen_ids", lambda cid, ids: lookups.append(cid) or set())
    main.run()
    assert lookups == [] and world["sent"] == ["yrs ? | Data Analyst | Acme | Houston, TX | SQL"]
    world["jobs"] = [job(1), job(2, "BI Analyst")]
    main.run()
    assert lookups == [1]


def test_weekly_audit_pauses_companies_that_stopped_sponsoring(world, monkeypatch):
    paused = []
    monkeypatch.setattr(main.db, "pause", lambda cid, note: paused.append((cid, note)))
    vc = {**company(3), "platform": "getro"}
    monkeypatch.setattr(main.db, "companies", lambda: [company(1), company(2), vc])
    world["jobs"] = [job(i, f"Data Analyst {i}") for i in range(1, 7)]
    world["jd"] = {str(i): "<p>No sponsorship for this role.</p>" for i in range(1, 5)}
    main.audit()
    assert [cid for cid, _ in paused] == [1, 2] and "4/6" in paused[0][1]
    assert world["sent"] == ["Lookout weekly: 2 paused"]


def test_weekly_audit_keeps_companies_with_few_hits(world, monkeypatch):
    paused = []
    monkeypatch.setattr(main.db, "pause", lambda cid, note: paused.append(cid))
    monkeypatch.setattr(main.db, "companies", lambda: [company(1)])
    world["jobs"] = [job(i, f"Data Analyst {i}") for i in range(1, 12)]
    world["jd"] = {str(i): "<p>No sponsorship for this role.</p>" for i in range(1, 4)}
    main.audit()
    assert paused == [] and world["sent"] == ["Lookout weekly: 0 paused"]


def test_unreadable_posting_waits_an_hour_then_goes_with_its_link(world, monkeypatch):
    held = []
    monkeypatch.setattr(main.db, "set_waiting", lambda c, jobs: held.append(jobs))
    world["jobs"] = [job(1), job(2)]
    real = main.fetchers.fetch_detail
    tries = []
    def flaky(c, j):
        if j.id == "1":
            tries.append(1)
            raise OSError("404")
        return real(c, j)
    monkeypatch.setattr(main.fetchers, "fetch_detail", flaky)
    sent, _, mark = main.check(company(), F)
    assert sent == 1 and len(tries) == 2 and mark is None and list(held[-1]) == ["1"]
    # not stored, so the next run sees it as new
    assert "1" not in {r["external_job_id"] for r in world["saved"]}
    old = (main.datetime.now(main.timezone.utc) - main.timedelta(hours=2)).isoformat()
    sent, _, mark = main.check({**company(), "overrides": {"waiting": {"1": old}}}, F)
    assert sent == 1 and mark and held[-1] == {} and world["sent"][-1].startswith("NO JD")


def test_senior_titles_need_a_low_years_ask(world):
    world["jobs"] = [job(1, "Senior Data Analyst"), job(2, "Sr. Data Analyst"), job(3, "Senior Data Analyst II")]
    world["jd"] = {"1": "<p>2-3 years of experience in SQL</p>", "2": "<p>5+ years of experience</p>", "3": "<p>Great team, Python daily</p>"}
    f = {**F, "title_exclude": []}
    assert main.check(company(), f)[0] == 2
    assert world["sent"] == ["2 yrs | Senior Data Analyst | Acme | Houston, TX | SQL",
                             "yrs ? | Senior Data Analyst II | Acme | Houston, TX | Python"]


def test_weekly_audit_ignores_jobs_outside_the_us(world, monkeypatch):
    paused = []
    monkeypatch.setattr(main.db, "pause", lambda cid, note: paused.append(cid))
    monkeypatch.setattr(main.db, "companies", lambda: [company(1)])
    world["jobs"] = [job(i, f"Data Analyst {i}", "") for i in range(1, 6)]
    world["jd"] = {str(i): "<p>Based in Bengaluru, India. No sponsorship for this role.</p>" for i in range(1, 6)}
    main.audit()
    assert paused == []


def test_weekly_audit_needs_most_postings_to_say_no(world, monkeypatch):
    paused = []
    monkeypatch.setattr(main.db, "pause", lambda cid, note: paused.append(cid))
    monkeypatch.setattr(main.db, "companies", lambda: [company(1)])
    world["jobs"] = [job(i, f"Data Analyst {i}") for i in range(1, 11)]
    world["jd"] = {str(i): "<p>No sponsorship for this role. SQL daily.</p>" for i in range(1, 6)}
    main.audit()
    assert paused == []


def test_weekly_audit_counts_a_title_once(world, monkeypatch):
    paused = []
    monkeypatch.setattr(main.db, "pause", lambda cid, note: paused.append(cid))
    monkeypatch.setattr(main.db, "companies", lambda: [company(1)])
    world["jobs"] = [job(i, "Risk Analyst") for i in range(1, 5)] + [job(5, "Data Analyst"), job(6, "BI Analyst")]
    world["jd"] = {str(i): "<p>No sponsorship for this role. SQL daily.</p>" for i in range(1, 5)}
    main.audit()
    assert paused == []


def test_weekly_audit_ignores_internships(world, monkeypatch):
    paused = []
    monkeypatch.setattr(main.db, "pause", lambda cid, note: paused.append(cid))
    monkeypatch.setattr(main.db, "companies", lambda: [company(1)])
    titles = ["Data Analyst Intern", "Analyst Internship", "Analyst Co-op", "Summer Analyst Program", "Data Analyst"]
    world["jobs"] = [job(i, t) for i, t in enumerate(titles, 1)]
    world["jd"] = {str(i): "<p>No sponsorship for this role. SQL daily.</p>" for i in range(1, 5)}
    main.audit()
    assert paused == []


def test_weekly_audit_skips_places_the_posting_page_fills_in(world, monkeypatch):
    paused = []
    monkeypatch.setattr(main.db, "pause", lambda cid, note: paused.append(cid))
    monkeypatch.setattr(main.db, "companies", lambda: [company(1)])
    world["jobs"] = [job(i, f"Data Analyst {i}", "2 Locations") for i in range(1, 9)]

    def detail(c, j):
        if int(j.id) > 4:
            j.location = "Taguig, India"
            return "<p>SQL daily.</p>"
        return "<p>No sponsorship for this role.</p>"
    monkeypatch.setattr(main.fetchers, "fetch_detail", detail)
    main.audit()
    assert paused == [1]


def test_learn_saves_lessons_and_reports_agreement(monkeypatch):
    old = ([{"company_id": 2, "external_job_id": str(i), "title": "Data Analyst", "description": "power bi sql dashboards",
             "label": 1, "fit": None} for i in range(25)]
           + [{"company_id": 2, "external_job_id": f"b{i}", "title": "Research Engineer", "description": "phd physics",
               "label": -1, "fit": None} for i in range(25)])
    saved, models = [], []
    monkeypatch.setattr(main.mail, "reactions", lambda: {"1:a": 1, "1:b": -1, "3:c": -1})
    monkeypatch.setattr(main.db, "companies", lambda: [company(), {**company(3), "overrides": {"no_lessons": True}}])
    monkeypatch.setattr(main.db, "emailed", lambda keys: {
        "3:c": {"company_id": 3, "external_job_id": "c", "title": "Data Analyst", "description": "sql", "fit": 0.9},
        "1:a": {"company_id": 1, "external_job_id": "a", "title": "BI Analyst", "description": "power bi", "fit": 0.9},
        "1:b": {"company_id": 1, "external_job_id": "b", "title": "Consultant", "description": "client lead", "fit": 0.8}})
    monkeypatch.setattr(main.db, "lessons", lambda: old + saved)
    monkeypatch.setattr(main.db, "save_lessons", lambda rows: saved.extend(rows))
    monkeypatch.setattr(main.db, "save_model", lambda model, line: models.append(model))
    line = main.learn()
    assert sorted(r["label"] for r in saved) == [-1, 1] and models[0] is not None
    assert line.startswith("Fit agreed with you on 1 of 2 reactions today")


def test_heartbeat_survives_learn_failure(world, monkeypatch):
    monkeypatch.setattr(main.db, "companies", lambda: [])
    monkeypatch.setattr(main.db, "count", lambda *a, **k: 0)
    monkeypatch.setattr(main.db, "last_id_before", lambda when: 0)
    monkeypatch.setattr(main.db, "failing", lambda: [])
    monkeypatch.setattr(main.db, "prune", lambda keep: 0)
    bodies = []
    monkeypatch.setattr(main.mail, "send", lambda m: bodies.append(m.get_content()))
    monkeypatch.setattr(main, "learn", lambda: 1 / 0)
    main.heartbeat()
    assert "Fit model not updated today (ZeroDivisionError)." in bodies[0]
    monkeypatch.setattr(main, "learn", lambda: "Fit agreed with you on 3 of 4 reactions today")
    main.heartbeat()
    assert "Fit agreed with you on 3 of 4" in bodies[1]


def test_workday_down_in_its_weekly_window():
    utc = lambda *a: datetime(*a, tzinfo=timezone.utc)
    assert main.workday_down(utc(2026, 11, 7, 7, 10))
    assert main.workday_down(utc(2026, 11, 7, 10, 59))
    assert not main.workday_down(utc(2026, 11, 7, 11, 0))
    assert not main.workday_down(utc(2026, 11, 6, 6, 50))


def test_title_place_counts_when_location_missing(world):
    # suntory lists no location and names germany only in the title
    world["jobs"] = [job(1, "Frankfurt, Germany Working Student Insights & Analytics Frankfurt HE", loc=""),
                     job(2, "Data Analyst - Remote", loc="")]
    world["jd"] = {"1": "<p>Werkstudent Insights & Analytics, Power BI und Excel</p>"}
    assert main.check(company(), {**F, "title_include": ["analy"], "locations_blocked": ["Germany"]})[0] == 1
    assert world["sent"] == ["yrs ? | Data Analyst - Remote | Acme | Remote | SQL"]


def test_wide_titles_need_a_real_data_tool(world):
    world["jobs"] = [job(1, "Settlements Associate"), job(2, "Settlements Associate II"), job(3, "Settlements Associate I")]
    world["jd"] = {"1": "<p>Build reports in SQL and Tableau</p>", "2": "<p>Advanced Excel</p>", "3": ""}
    assert main.check(company(), F)[0] == 1


def test_empty_first_read_is_not_marked_done(world):
    world["jobs"] = []
    assert main.check(company(first_run_done=False), F)[:2] == (0, 0)
    assert world["marked"] == []


def test_paged_boards_read_fewer_jobs(world, monkeypatch):
    asked = []
    monkeypatch.setattr(main.fetchers, "fetch_list", lambda c, newest=None: asked.append((c["platform"], newest)) or [])
    main.check({**company(), "platform": "workday"}, F)
    main.check({**company(), "platform": "greenhouse"}, F)
    main.check({**company(first_run_done=False), "platform": "workday"}, F)
    assert asked == [("workday", 100), ("greenhouse", 200), ("workday", 2000)]


def test_board_with_small_pages_reads_its_own_newest(world, monkeypatch):
    asked = []
    monkeypatch.setattr(main.fetchers, "fetch_list", lambda c, newest=None: asked.append(newest) or [])
    c = {**company(), "platform": "avature", "overrides": {"newest": 30}}
    main.check(c, F)
    main.check({**c, "first_run_done": False}, F)
    assert asked == [30, 2000]


def test_many_boards_down_send_one_email(world, monkeypatch):
    monkeypatch.setattr(main.db, "companies", lambda: [company(i) for i in range(1, 6)])
    world["fail"] = {1, 2, 3, 4, 5}
    main.run()
    main.run()
    assert world["sent"] == ["5 job boards are not responding"]


def test_run_prints_where_the_time_went(world, monkeypatch, capsys):
    monkeypatch.setattr(main.db, "companies", lambda: [company(1), company(2)])
    main.run()
    assert re.match(r"work \d+s over 12 workers, took \d+s, slowest greenhouse \d+s, greenhouse \d+s$",
                    capsys.readouterr().out.splitlines()[0])


def test_late_board_in_a_known_outage_sends_no_email(world, monkeypatch):
    monkeypatch.setattr(main.db, "companies", lambda: [company(i) for i in range(1, 6)])
    for i in range(1, 5):
        world["health"][i] = {"last_error": "notified: HTTPError: 521"}
    world["fail"] = {1, 2, 3, 4, 5}
    main.run()
    assert world["sent"] == []


def test_many_boards_with_zero_jobs_send_one_email(world, monkeypatch):
    monkeypatch.setattr(main.db, "companies", lambda: [company(i) for i in range(1, 6)])
    from datetime import datetime, timedelta, timezone
    for i in range(1, 6):
        world["health"][i] = {"last_job_count": 10, "last_error": "empty since " + (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()}
    main.run()
    assert world["sent"] == ["5 job boards are not responding"]


def test_run_saves_unsent_jobs_in_one_request(world, monkeypatch):
    monkeypatch.setattr(main.db, "companies", lambda: [company(1), company(2), company(3)])
    world["jobs"] = [job(1, title="Nurse"), job(2, title="Chef")]
    calls = []
    monkeypatch.setattr(main.db, "save_jobs", lambda rows: calls.append(len(rows)))
    main.run()
    assert calls == [6]


def test_unchanged_first_page_skips_the_full_read(world, monkeypatch):
    c = {**company(), "platform": "workday"}
    monkeypatch.setattr(main.fetchers, "peek", lambda c: ["/job/2", "/job/1"])
    world["jobs"] = [job(1), job(2)]
    sent, count, top = main.check(c, F, {})
    assert (sent, count) == (2, 2)
    monkeypatch.setattr(main.fetchers, "fetch_list", lambda c, newest=None: 1 / 0)
    assert main.check(c, F, {"ids_hash": top, "last_job_count": 2}) == (0, 2, top)


def test_retitled_posting_is_not_emailed_again(world):
    a = "https://jobs.mdanderson.org/search/jobdetails/data-engineer---data--al-solution/ffa7ddf0-b647-43fe-8acb-6faf314ec977"
    b = a.replace("--al-", "--ai-")
    world["jobs"] = [Job(a, "Data Engineer", "Houston, TX", a)]
    assert main.check(company(), F)[0] == 1
    world["jobs"] = [Job(b, "Data Engineer", "Houston, TX", b)]
    assert main.check(company(), F)[0] == 0
    assert len(world["sent"]) == 1


def test_posting_number_is_the_last_part_of_the_address():
    assert main._posting("https://careers.unitedhealthgroup.com/job/plymouth/data-analyst/34088/103166226304") == "103166226304"
    assert main._posting("https://jobs.lear.com/job/Southfield-Analyst-MI-48033/1457317533/") == "1457317533"
    assert main._posting("https://x/job/analyst/2026") is None
    assert main._posting("4618135") is None


def test_a_site_that_turns_the_run_away_is_left_alone(world, monkeypatch, capsys):
    monkeypatch.setattr(main.db, "companies", lambda: [company(i) for i in range(1, 41)])
    asked = []

    def refuse(c, newest=None):
        asked.append(c["id"])
        raise RuntimeError("429 Client Error: Too Many Requests")

    monkeypatch.setattr(main.fetchers, "fetch_list", refuse)
    main.run()
    assert len(asked) <= 17
    assert world["health"][40]["last_error"] is None
    assert "skipped" in capsys.readouterr().out


def test_turned_away_sends_one_email_a_day(world, monkeypatch):
    monkeypatch.setattr(main.db, "companies", lambda: [company(i) for i in range(1, 41)])
    monkeypatch.setattr(main.fetchers, "fetch_list", lambda c, newest=None: (_ for _ in ()).throw(RuntimeError("429 Client Error")))
    told = []
    monkeypatch.setattr(main.mail, "sent_lately", lambda q, days=1: bool(told))
    main.run()
    assert sum("turning Lookout away" in s for s in world["sent"]) == 1
    told.append("sent today")
    main.run()
    assert sum("turning Lookout away" in s for s in world["sent"]) == 1


def test_long_location_is_cut_to_fit_the_index(world):
    world["jobs"] = [job(1, title="Nurse", loc="Houston, TX; " * 500)]
    main.check(company(), F)
    assert len(world["saved"][0]["location"]) == 500


def test_unsorted_workday_board_gets_a_full_read_each_hour(world, monkeypatch):
    c = {**company(), "platform": "workday", "overrides": {"unsorted": True}}
    monkeypatch.setattr(main.db, "companies", lambda: [c])
    asked = []
    monkeypatch.setattr(main.fetchers, "fetch_list", lambda c, newest=None: asked.append(newest) or [job(1)])
    main.run()
    assert asked == [main.FIRST_CHECK]
    assert world["health"][1]["deep_at"]
    main.run()
    assert asked[-1] == main.PAGED_NEWEST["workday"]


def test_same_startup_job_from_two_vc_boards_sends_once(world, monkeypatch):
    monkeypatch.setattr(main.db, "vc_emailed", lambda ats: False)
    main.VC_SENT.clear()
    link = "https://jobs.ashbyhq.com/parallel/31b2eb9b-4213-45f5-8fc4-2b51148460dd"
    world["jd"] = {"1": "<p>Requirements: SQL and Python</p>", "2": "<p>Requirements: SQL and Python</p>"}
    world["jobs"] = [Job("1", "Analytics Engineer", "Palo Alto, CA", link, {}, "Parallel Web Systems")]
    assert main.check({**company(), "name": "Khosla Ventures portfolio", "platform": "getro"}, F)[0] == 1
    world["jobs"] = [Job("2", "Analytics Engineer", "Palo Alto, CA", link + "?utm_source=jobs.firstround.com", {}, "Parallel Web Systems")]
    assert main.check({**company(), "id": 2, "name": "First Round portfolio", "platform": "consider"}, F)[0] == 0


def test_same_posting_on_two_boards_sends_once(world):
    main.SENT.clear()
    world["jobs"] = [Job("1", "Supply Chain Analyst", "Durham, NC", "https://careers.dukehealth.org/us/en/job/276926")]
    assert main.check(company(), F)[0] == 1
    world["jobs"] = [Job("2", "Supply Chain Analyst", "", "https://career4.successfactors.com/career?company=duke&career_job_req_id=276926&x=1")]
    assert main.check(company(2), F)[0] == 0
    assert world["saved"][-1]["drop_reason"] == "already sent from another board"
    world["jobs"] = [Job("3", "Data Analyst", "Austin, TX", "https://careers.kula.ai/invoca/54655")]
    assert main.check(company(3), F)[0] == 1
    world["jobs"] = [Job("4", "Data Analyst", "Austin, TX", "https://careers.kula.ai/invoca/54655")]
    assert main.check(company(4), F)[0] == 0
    # same number, different title is a different job
    world["jobs"] = [Job("5", "Business Analyst", "Austin, TX", "https://other.example/job/276926")]
    assert main.check(company(5), F)[0] == 1
    # one company's links share a code, two postings with one title both go out
    world["jobs"] = [Job("6", "Planning Analyst", "Austin, TX", "https://sf.example/career?company=C0003043182P&req=9215"),
                     Job("7", "Planning Analyst", "Austin, TX", "https://sf.example/career?company=C0003043182P&req=9217")]
    assert main.check(company(6), F)[0] == 2


def test_vc_copy_of_a_job_the_company_board_dropped_is_skipped(world, monkeypatch):
    monkeypatch.setattr(main.db, "vc_emailed", lambda ats: False)
    main.VC_SENT.clear()
    link = "https://visa.wd5.myworkdayjobs.com/Visa/job/US---Austin-TX/Product-Analyst_REF091151W"
    world["saved"].append({"company_id": 176, "external_job_id": "/job/x", "title": "Product Analyst", "location": "Austin, TX",
                           "url": link, "emailed": False, "drop_reason": "big brand, not early career"})
    world["jobs"] = [Job("p:1", "Product Analyst", "Austin, TX", link, {}, "Startup Co")]
    assert main.check({**company(), "name": "Accel portfolio", "platform": "consider"}, F)[0] == 0
    assert world["saved"][-1]["drop_reason"] == "judged on another board: big brand, not early career"


def test_pay_floor_above_level_drops(world):
    world["jobs"] = [job(1), job(2)]
    world["jd"] = {"1": "<p>Requirements: SQL. Pay range: $173,000.00 to $242,500.00</p>",
                   "2": "<p>Requirements: SQL. Pay range: $86,480 - $156,055. Raised $5,000,000 in funding</p>"}
    assert main.check(company(), F)[0] == 1
    assert [r["drop_reason"] for r in world["saved"] if r["external_job_id"] == "1"] == ["pay starts at $173,000.00 to $242,500.00"]


def test_rule_drops_keep_their_reason(world):
    world["jobs"] = [Job("1", "Lead Data Analyst", "Austin, TX", "https://x/1")]
    main.check(company(), F)
    assert world["saved"][-1]["drop_reason"] == "title word: Lead"


def test_intern_title_drops_only_without_description(world):
    world["jobs"] = [Job("1", "Data Analyst Intern", "Austin, TX", "https://x/1"), Job("2", "Data Analyst Intern II", "Austin, TX", "https://x/2")]
    world["jd"] = {"1": "", "2": "<p>Requirements: SQL and Python. Open to recent graduates.</p>"}
    assert main.check(company(), F)[0] == 1
    assert [r["drop_reason"] for r in world["saved"] if r["external_job_id"] == "1"] == ["intern title with no description"]


def test_contract_role_is_tagged_in_subject(world):
    world["jobs"] = [job(1)]
    world["jd"] = {"1": "Duration: 6 months\nRequirements\n- 2+ years with SQL and Python\n"}
    main.check(company(), F)
    assert world["sent"] == ["CONTRACT | 2 yrs | Data Analyst | Acme | Houston, TX | SQL, Python"]


def test_h1b_sponsor_is_tagged_in_subject(world):
    world["jobs"] = [job(1)]
    world["jd"] = {"1": "Requirements\n- 2+ years with SQL and Python\n"}
    main.check({**company(), "h1b_new": 430}, F)
    assert world["sent"] == ["H-1B | 2 yrs | Data Analyst | Acme | Houston, TX | SQL, Python"]


def test_entry_and_energy_tags_lead_the_subject(world):
    world["jobs"] = [job(1)]
    world["jd"] = {"1": "Requirements\n- 0-1 years with SQL and Python\n"}
    main.check({**company(), "name": "Acme Energy"}, F)
    assert world["sent"] == ["ENTRY | ENERGY | 0 yrs | Data Analyst | Acme Energy | Houston, TX | SQL, Python"]


def test_title_from_the_posting_is_checked_again(world, monkeypatch):
    world["jobs"] = [job(1, "data analyst data raleigh nc")]
    def detail(c, j):
        j.title = "Contract Administrator"
        return "<p>Great job using SQL</p>"
    monkeypatch.setattr(main.fetchers, "fetch_detail", detail)
    main.check(company(), F)
    assert world["sent"] == []


def test_place_skips_are_counted_as_cut(world):
    world["jobs"] = [job(1, "Data Analyst", loc="Toronto, Canada")]
    main.check(company(), {**F, "locations_blocked": ["Canada"]})
    assert [r["drop_reason"] for r in world["saved"]] == ["location"]


def test_heartbeat_shows_running_totals(world, monkeypatch):
    monkeypatch.setattr(main.db, "companies", lambda: [])
    monkeypatch.setattr(main.db, "count", lambda *a, **k: 0)
    monkeypatch.setattr(main.db, "last_id_before", lambda when: 0)
    monkeypatch.setattr(main.db, "failing", lambda: [])
    monkeypatch.setattr(main.db, "prune", lambda keep: 0)
    monkeypatch.setattr(main, "learn", lambda: "")
    monkeypatch.setattr(main.db, "job_counts", lambda: [{"day": "2026-11-01", "seen": 1000, "matched": 30, "cut": 20, "emailed": 10},
                                                        {"day": "2026-11-02", "seen": 500, "matched": 9, "cut": 5, "emailed": 4}])
    bodies = []
    monkeypatch.setattr(main.mail, "send", lambda m: bodies.append(m.get_content()))
    main.heartbeat()
    assert "Since Nov 01: 1,500 postings checked, 39 matched your roles, 25 cut by the rules, 14 emailed." in bodies[0]


def test_builtin_skips_tracked_and_offshore_employers(world, monkeypatch):
    monkeypatch.setattr(main.db, "known", lambda: {"realtor.com"})
    world["jobs"] = [Job("1", "Data Analyst", "Austin, TX", "https://x/1", None, "Realtor.com"),
                     Job("2", "Data Analyst", "Austin, TX", "https://x/2", None, "Infosys"),
                     Job("3", "Data Analyst", "Austin, TX", "https://x/3", None, "Heron Power")]
    main.check({**company(), "name": "Built In", "platform": "builtin"}, F)
    reasons = {r["external_job_id"]: r["drop_reason"] for r in world["saved"]}
    assert reasons["1"] == "tracked directly" and reasons["2"] == "offshore firm"
    assert len(world["sent"]) == 1


def test_company_suffix_does_not_hide_a_tracked_company():
    assert main._plain("Centene Corporation") == main._plain("Centene") == "centene"
    assert main._plain("Keeper Security, Inc.") == "keeper security"
    assert main._plain("Costco") == "costco"
