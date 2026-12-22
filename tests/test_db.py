import db


class Resp:
    def __init__(self, data):
        self._data = data

    def json(self):
        return self._data


def test_prune_keeps_matching_titles(monkeypatch):
    deleted, pages = [], [[{"id": 1, "title": "Welder"}, {"id": 2, "title": "Data Analyst"}], []]

    def http(method, url, **kw):
        if method == "DELETE":
            deleted.append(kw["params"]["id"])
            return Resp(None)
        return Resp(pages.pop(0))

    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "k")
    monkeypatch.setattr(db, "http", http)
    assert db.prune(lambda t: "Analyst" in t) == 1
    assert deleted == ["in.(1)"]


def test_seen_urls_only_counts_recent(monkeypatch):
    asked = []
    monkeypatch.setattr(db, "http", lambda m, u, **kw: asked.append(kw["params"]) or Resp([{"url": "https://x/1"}]))
    monkeypatch.setattr(db, "_headers", lambda prefer=None: {})
    monkeypatch.setenv("SUPABASE_URL", "http://x")
    assert db.seen_urls(7, ["https://x/1", "https://x/2"]) == {"https://x/1"}
    assert asked[0]["url"] == 'in.("https://x/1","https://x/2")' and asked[0]["first_seen_at"].startswith("gt.")


def test_seen_ids_chunks_and_quotes(monkeypatch):
    calls = []

    def http(method, url, **kw):
        calls.append(kw["params"]["external_job_id"])
        return Resp([{"external_job_id": "a,1"}])

    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "k")
    monkeypatch.setattr(db, "http", http)
    assert db.seen_ids(1, ["a,1"] + [str(i) for i in range(1100)]) == {"a,1"}
    assert len(calls) == 3
    assert calls[0].startswith('in.("a,1",')
    long_ids = ["/job/Austin-TX/" + "x" * 80 + str(i) for i in range(100)]
    calls.clear()
    db.seen_ids(1, long_ids)
    assert len(calls) > 1 and all(len(c) < 5000 for c in calls)


def test_quiet_lists_boards_without_new_jobs(monkeypatch):
    calls = []

    def http(method, url, **kw):
        calls.append((url, kw["params"]))
        return Resp([{"name": "Acme", "last_new": "2026-10-01T05:00:00+00:00"}, {"name": "Blank", "last_new": None}])

    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "k")
    monkeypatch.setattr(db, "http", http)
    assert db.quiet() == ["Acme: last new job 2026-10-01", "Blank: last new job never"]
    assert calls[0][0].endswith("/company_activity")
    assert "last_new.is.null" in calls[0][1]["or"]


def test_last_id_before_walks_back_by_id(monkeypatch):
    calls = []
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "k")
    monkeypatch.setattr(db, "http", lambda m, url, **kw: calls.append(kw["params"]) or Resp([{"id": 41}]))
    assert db.last_id_before("2026-11-28T20:00:00") == 41
    assert calls[0]["order"] == "id.desc" and calls[0]["first_seen_at"] == "lt.2026-11-28T20:00:00"


def test_vc_check_sees_jobs_sent_from_the_company_board(monkeypatch):
    calls = []
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "k")
    monkeypatch.setattr(db, "http", lambda method, url, **kw: calls.append(kw["params"]) or Resp([{"id": 7}]))
    assert db.vc_emailed("8970672002")
    assert calls == [{"select": "id", "emailed": "eq.true", "url": "like.*8970672002*", "limit": "1"}]


class Reply:
    def __init__(self, rows):
        self.rows = rows

    def json(self):
        return self.rows


def test_reads_past_1000_rows(monkeypatch):
    rows = [{"company_id": i, "name": f"C{i}", "board": f"b{i}"} for i in range(1030)]

    def http(method, url, headers=None, params=None):
        start = int((params or {}).get("offset", 0))
        return Reply(rows[start:start + 1000])

    monkeypatch.setattr(db, "http", http)
    monkeypatch.setattr(db, "_headers", lambda prefer=None: {})
    monkeypatch.setenv("SUPABASE_URL", "http://x")
    assert len(db.all_health()) == 1030
    assert "c1029" in db.known() and "b1029" in db.known()
    assert len(db.companies()) == 1030
