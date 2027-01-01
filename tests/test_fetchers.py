import pytest
import json

import fetchers
import filters as flt
import mail
from fetchers import Job


class Resp:
    def __init__(self, data=None, text=""):
        self._data, self.text = data, text

    def json(self):
        return self._data


def fake_http(routes, calls):
    def http(method, url, **kw):
        calls.append((method, url, kw))
        for key, value in routes.items():
            if key in url:
                return value(kw) if callable(value) else value
        raise AssertionError(url)
    return http


def test_greenhouse(monkeypatch):
    calls = []
    monkeypatch.setattr(fetchers, "http", fake_http({
        "/jobs/7": Resp({"content": "&lt;p&gt;Hello&lt;/p&gt;"}),
        "/jobs": Resp({"jobs": [{"id": 7, "title": "Data Analyst", "location": {"name": "Houston, TX"},
                                 "absolute_url": "https://x/7"}]}),
    }, calls))
    c = {"platform": "greenhouse", "board": "acme"}
    jobs = fetchers.fetch_list(c)
    assert jobs[0].id == "7" and jobs[0].location == "Houston, TX"
    assert fetchers.fetch_detail(c, jobs[0]) == "<p>Hello</p>"


def test_workday_pages_and_facets(monkeypatch):
    calls = []

    def page(kw):
        off = kw["json"]["offset"]
        posts = [{"externalPath": f"/job/{i}", "title": "Analyst", "locationsText": "Houston, TX"}
                 for i in range(off, min(off + 20, 25))] + [{"bulletFields": ["21018"]}]
        return Resp({"total": 25 if off == 0 else 0, "jobPostings": posts})

    monkeypatch.setattr(fetchers, "http", fake_http({"/jobs": page}, calls))
    c = {"platform": "workday", "board": "acme.wd5.myworkdayjobs.com/acme", "site": "Careers",
         "overrides": {"workday_facets": {"locations": ["abc"]}}}
    jobs = fetchers.fetch_list(c)
    assert len(jobs) == 25
    assert calls[0][1] == "https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/Careers/jobs"
    assert calls[0][2]["json"]["appliedFacets"] == {"locations": ["abc"]}
    assert jobs[0].url == "https://acme.wd5.myworkdayjobs.com/Careers/job/0"


def test_workday_search_terms_merge(monkeypatch):
    calls = []

    def page(kw):
        term = kw["json"]["searchText"]
        ids = {"analyst": [1, 2], "data": [2, 3]}[term]
        return Resp({"total": len(ids), "jobPostings": [{"externalPath": f"/job/{i}", "title": term} for i in ids]})

    monkeypatch.setattr(fetchers, "http", fake_http({"/jobs": page}, calls))
    c = {"platform": "workday", "board": "acme.wd5.myworkdayjobs.com/acme", "site": "Careers",
         "overrides": {"search_texts": ["analyst", "data"]}}
    assert sorted(j.id for j in fetchers.fetch_list(c)) == ["/job/1", "/job/2", "/job/3"]


def test_workday_newest_cap(monkeypatch):
    calls = []

    def page(kw):
        off = kw["json"]["offset"]
        return Resp({"total": 100, "jobPostings": [{"externalPath": f"/job/{i}"} for i in range(off, off + 20)]})

    monkeypatch.setattr(fetchers, "http", fake_http({"/jobs": page}, calls))
    c = {"platform": "workday", "board": "acme.wd5.myworkdayjobs.com/acme", "site": "Careers"}
    assert len(fetchers.fetch_list(c, newest=40)) == 40 and len(calls) == 2
    calls.clear()
    assert len(fetchers.fetch_list(c)) == 100 and len(calls) == 5


def test_ukg(monkeypatch):
    calls = []
    op = {"Id": "abc", "Title": "Data Analyst",
          "Locations": [{"Address": {"City": "Houston", "State": {"Code": "TX"}, "Country": {"Name": "United States"}}}]}
    page = 'x CandidateOpportunityDetail({"Title":"Data Analyst","Description":"<p>Hi \\"there\\"</p>"}); y'
    monkeypatch.setattr(fetchers, "http", fake_http({
        "LoadSearchResults": Resp({"opportunities": [op], "totalCount": 1}),
        "OpportunityDetail": Resp(text=page),
    }, calls))
    c = {"platform": "ukg", "board": "recruiting.ultipro.com/ABC/JobBoard/guid/"}
    jobs = fetchers.fetch_list(c)
    assert jobs[0].location == "Houston, TX, United States"
    assert jobs[0].url == "https://recruiting.ultipro.com/ABC/JobBoard/guid/OpportunityDetail?opportunityId=abc"
    assert fetchers.fetch_detail(c, jobs[0]) == '<p>Hi "there"</p>'


def test_oracle_pages(monkeypatch):
    calls = []

    def page(kw):
        off = int(calls[-1][1].split("offset=")[1].split(",")[0])
        reqs = [{"Id": i, "Title": "Analyst", "PrimaryLocation": "Houston, TX, United States",
                 "secondaryLocations": [{"Name": "Midland, TX"}]} for i in range(off, min(off + 25, 30))]
        return Resp({"items": [{"TotalJobsCount": 30, "requisitionList": reqs}]})

    monkeypatch.setattr(fetchers, "http", fake_http({
        "Details": Resp({"items": [{"ExternalDescriptionStr": "<p>A</p>", "ExternalQualificationsStr": "<p>B</p>"}]}),
        "recruitingCEJobRequisitions": page}, calls))
    c = {"platform": "oracle", "board": "abcd.fa.us2.oraclecloud.com/CX_1"}
    jobs = fetchers.fetch_list(c)
    assert len(jobs) == 30
    assert jobs[0].location == "Houston, TX, United States; Midland, TX"
    assert jobs[0].url == "https://abcd.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/0"
    assert fetchers.fetch_detail(c, jobs[0]) == "<p>A</p><p>B</p>"


def test_smartrecruiters(monkeypatch):
    calls = []
    post = {"id": "7", "name": "Data Analyst", "location": {"fullLocation": "Austin, TX, United States"}}
    monkeypatch.setattr(fetchers, "http", fake_http({
        "postings/7": Resp({"jobAd": {"sections": {"jobDescription": {"text": "<p>A</p>"},
                                                   "qualifications": {"text": "<p>B</p>"}}}}),
        "postings?": Resp({"content": [post], "totalFound": 1})}, calls))
    c = {"platform": "smartrecruiters", "board": "acme"}
    jobs = fetchers.fetch_list(c)
    assert jobs[0].location == "Austin, TX, United States"
    assert jobs[0].url == "https://jobs.smartrecruiters.com/acme/7"
    assert fetchers.fetch_detail(c, jobs[0]) == "<p>A</p><p>B</p>"


def test_lever_detail_joins_sections():
    j = Job("1", "Analyst", "Houston", "u", {"description": "<p>A</p>",
                                            "lists": [{"text": "Needs", "content": "<li>SQL</li>"}],
                                            "additional": "<p>B</p>"})
    assert fetchers.fetch_detail({"platform": "lever"}, j) == "<p>A</p><h3>Needs</h3><ul><li>SQL</li></ul><p>B</p>"


def test_getro_keeps_startup_name(monkeypatch):
    calls = []
    post = {"id": 5, "title": "Data Analyst", "locations": ["Austin, TX, USA"], "url": "https://x/5",
            "organization": {"name": "Startup Co"}, "searchable_locations": ["Austin, TX, USA", "United States"]}
    riga = {"id": 6, "title": "Consulting Analyst", "locations": ["Riga, Latvia"], "url": "https://x/6",
            "organization": {"name": "Pismo"}, "searchable_locations": ["Riga, Latvia", "Latvia"]}
    monkeypatch.setattr(fetchers, "http", fake_http({"search/jobs": Resp({"results": {"jobs": [post, riga], "count": 2}})}, calls))
    slept = []
    monkeypatch.setattr(fetchers.time, "sleep", slept.append)
    jobs = fetchers.fetch_list({"platform": "getro", "board": "8672"})
    assert (jobs[0].id, jobs[0].company, jobs[0].location) == ("5", "Startup Co", "Austin, TX, USA")
    # boards share one api, each page waits its turn
    assert slept and fetchers.GETRO_TURN.acquire(blocking=False)
    fetchers.GETRO_TURN.release()


def test_consider_years_from_field():
    j = Job("a:1", "Data Analyst", "Austin, TX", "u", {"minYearsExp": 2}, "Startup Co")
    assert fetchers.fetch_detail({"platform": "consider"}, j) == "<p>Minimum 2 years of experience</p>"


def test_apply_link_on_own_domain_reads_greenhouse(monkeypatch):
    calls = []
    monkeypatch.setattr(fetchers, "http", fake_http({"boards/coreweave/jobs/4735126006": Resp({"content": "&lt;p&gt;7+ years&lt;/p&gt;"})}, calls))
    assert "7+ years" in fetchers.from_apply_link("https://coreweave.com/careers/job?gh_jid=4735126006&board=coreweave")


def test_eightfold_asks_for_us_and_pages(monkeypatch):
    calls = []

    def page(kw):
        start = kw["params"]["start"]
        assert kw["params"]["location"] == "United States"
        pos = [{"id": i, "name": "Data Analyst", "locations": ["Boise, Idaho, United States of America"],
                "positionUrl": f"/careers/job/{i}"} for i in range(start, min(start + 10, 25))]
        return Resp({"data": {"count": 25, "positions": pos}})

    monkeypatch.setattr(fetchers, "http", fake_http({"pcsx/search": page}, calls))
    jobs = fetchers.fetch_list({"platform": "eightfold", "board": "careers.acme.com/acme.com"})
    assert len(jobs) == 25 and jobs[0].url == "https://careers.acme.com/careers/job/0"


def test_jibe_uses_slug_page(monkeypatch):
    calls = []
    post = {"data": {"req_id": "86587", "slug": "86587", "title": "Data Analyst", "full_location": "Austin, Texas",
                     "description": "<p>Hi</p>"}}
    monkeypatch.setattr(fetchers, "http", fake_http({"/api/jobs": Resp({"jobs": [post], "totalCount": 1})}, calls))
    c = {"platform": "jibe", "board": "careers.acme.com"}
    jobs = fetchers.fetch_list(c)
    assert jobs[0].url == "https://careers.acme.com/careers-home/jobs/86587"
    assert fetchers.fetch_detail(c, jobs[0]) == "<p>Hi</p>"


def test_rss_feed(monkeypatch):
    calls = []
    feed = ("<rss><item><title><![CDATA[Logistics Analyst (Fort Worth, TX, US)]]></title>"
            "<link>https://careers.acme.com/job/Fort-Worth-Logistics-Analyst/1453497833/?feedId=null&amp;utm=x</link>"
            "<description><![CDATA[<p>2 years of experience</p>]]></description></item>"
            "<item><title><![CDATA[Buyer (Toronto, ON, CA)]]></title><link>https://careers.acme.com/job/x/77/</link>"
            "<description>d</description></item>"
            "<item><title>Data Analyst (Bangalore, KA, IN, 560066)</title><link>https://careers.acme.com/job/y/78/</link>"
            "<description>d</description></item>"
            "<item><title>Data Analyst (Houston, TX, US, 77002)</title><link>https://careers.acme.com/job/z/79/</link>"
            "<description>d</description></item></rss>")
    monkeypatch.setattr(fetchers, "http", fake_http({"services/rss": Resp(text=feed)}, calls))
    c = {"platform": "rss", "board": "careers.acme.com"}
    a, b, india, houston = fetchers.fetch_list(c)
    assert (a.id, a.title, a.location) == ("1453497833", "Logistics Analyst", "Fort Worth, TX")
    assert a.url == "https://careers.acme.com/job/Fort-Worth-Logistics-Analyst/1453497833/"
    assert b.location == "Toronto, ON (CA)"
    assert india.location == "Bangalore, KA (IN)"
    assert houston.location == "Houston, TX"
    assert fetchers.fetch_detail(c, a) == "<p>2 years of experience</p>"


def test_consider_reads_description_from_workday_apply_link(monkeypatch):
    calls = []
    monkeypatch.setattr(fetchers, "http", fake_http({
        "/wday/cxs/guidehouse/External/job/": Resp({"jobPostingInfo": {"jobDescription": "<p>Public Trust</p>"}})}, calls))
    url = "https://guidehouse.wd1.myworkdayjobs.com/External/job/US---Remote/Cyber-Analyst_45309"
    j = Job("bain:1", "Cyber Analyst", "United States", url, {"minYearsExp": None}, "Guidehouse")
    assert fetchers.fetch_detail({"platform": "consider"}, j) == "<p>Public Trust</p>"
    assert calls[0][1] == "https://guidehouse.wd1.myworkdayjobs.com/wday/cxs/guidehouse/External/job/US---Remote/Cyber-Analyst_45309"


def test_vc_boards_skip_linkedin_copies(monkeypatch):
    calls = []
    us = ["New York, NY, USA", "United States"]
    posts = [{"id": 1, "title": "ML Intern", "locations": us[:1], "url": "https://www.linkedin.com/jobs/view/1",
              "organization": {"name": "Scale AI"}, "searchable_locations": us},
             {"id": 2, "title": "Data Analyst", "locations": us[:1], "url": "https://job-boards.greenhouse.io/x/jobs/2",
              "organization": {"name": "X"}, "searchable_locations": us}]
    monkeypatch.setattr(fetchers, "http", fake_http({"search/jobs": Resp({"results": {"jobs": posts, "count": 2}})}, calls))
    assert [j.id for j in fetchers.fetch_list({"platform": "getro", "board": "jobs.accel.com/8672"})] == ["2"]


def test_getro_falls_back_to_apply_link(monkeypatch):
    routes = {"/companies/spacex/jobs/": Resp(text="<html>no data</html>"),
              "boards-api.greenhouse.io": Resp({"content": "&lt;p&gt;SQL dashboards&lt;/p&gt;", "location": {"name": "Austin"}})}
    monkeypatch.setattr(fetchers, "http", fake_http(routes, []))
    j = Job("1", "Data Analyst", "", "https://boards.greenhouse.io/spacex/jobs/89",
            {"organization": {"slug": "spacex"}, "slug": "data-analyst"})
    assert "SQL dashboards" in fetchers.fetch_detail({"platform": "getro", "board": "jobs.accel.com/8672"}, j)


def test_amazon(monkeypatch):
    calls = []
    post = {"id": "x1", "id_icims": "10594811", "title": "Data Analyst", "normalized_location": "Austin, Texas, USA",
            "job_path": "/en/jobs/10594811/data-analyst", "description": "<p>A</p>", "basic_qualifications": "2+ years"}
    monkeypatch.setattr(fetchers, "http", fake_http({"search.json": Resp({"jobs": [post], "hits": 1})}, calls))
    c = {"platform": "amazon", "board": "amazon.jobs"}
    j = fetchers.fetch_list(c)[0]
    assert (j.id, j.url) == ("10594811", "https://www.amazon.jobs/en/jobs/10594811/data-analyst")
    assert "2+ years" in fetchers.fetch_detail(c, j)
    assert calls[0][2]["params"]["country"] == "USA"


def test_phenom(monkeypatch):
    calls = []
    post = {"jobSeqNo": "UFSUFAUS123EXTERNALENUS", "jobId": "123", "title": "Pricing Analyst",
            "multi_location": ["Rosemont, Illinois, United States", "Houston, Texas, United States"], "location": "x"}
    listing = 'x phApp.ddo = {"eagerLoadRefineSearch": {"totalHits": 1, "data": {"jobs": [%s]}}}; phApp.sessionParams = {};' % json.dumps(post)
    detail = 'phApp.ddo = {"jobDetail": {"data": {"job": {"description": "<p>2 years</p>"}}}}; phApp.x = 1;'
    monkeypatch.setattr(fetchers, "http", fake_http({"search-results": Resp(text=listing), "/job/123": Resp(text=detail)}, calls))
    c = {"platform": "phenom", "board": "careers.usfoods.com/us/en"}
    j = fetchers.fetch_list(c)[0]
    assert (j.id, j.url) == ("UFSUFAUS123EXTERNALENUS", "https://careers.usfoods.com/us/en/job/123")
    assert j.location == "Rosemont, Illinois, United States; Houston, Texas, United States"
    assert calls[0][2]["params"] == {"size": 100, "from": 0, "sortBy": "Most recent"}
    assert fetchers.fetch_detail(c, j) == "<p>2 years</p>"


def test_sfxml(monkeypatch):
    calls = []
    feed = ("<Job-Listing><Job><JobTitle><![CDATA[Data Analyst &amp; BI]]></JobTitle>"
            "<Job-Description><![CDATA[<p>Irvine, CA</p>]]></Job-Description><ReqId>1456</ReqId></Job></Job-Listing>")
    monkeypatch.setattr(fetchers, "http", fake_http({"/career": Resp(text=feed)}, calls))
    c = {"platform": "sfxml", "board": "career8.successfactors.com/kia1"}
    j = fetchers.fetch_list(c)[0]
    assert (j.id, j.title) == ("1456", "Data Analyst & BI")
    assert j.url == "https://career8.successfactors.com/career?company=kia1&career_job_req_id=1456&career_ns=job_listing"
    assert calls[0][2]["params"]["company"] == "kia1"
    assert fetchers.fetch_detail(c, j) == "<p>Irvine, CA</p>"


def test_bamboohr(monkeypatch):
    calls = []
    post = {"id": "156", "jobOpeningName": "AI Engineer", "location": {"city": "Austin", "state": "Texas"},
            "atsLocation": {"country": "United States"}}
    monkeypatch.setattr(fetchers, "http", fake_http({
        "/careers/list": Resp({"result": [post]}),
        "/careers/156/detail": Resp({"result": {"jobOpening": {"description": "<p>JD</p>"}}})}, calls))
    c = {"platform": "bamboohr", "board": "energyx"}
    j = fetchers.fetch_list(c)[0]
    assert (j.id, j.location, j.url) == ("156", "Austin, Texas, United States", "https://energyx.bamboohr.com/careers/156")
    assert fetchers.fetch_detail(c, j) == "<p>JD</p>"


def test_sitemap_state_zip(monkeypatch):
    urls = ("<urlset><url><loc>https://jobs.engie.com/job/HOUSTON-Trading-Support-Analyst-II-TX-77056/1375953355/</loc></url>"
            "<url><loc>https://jobs.engie.com/job/Madrid-TPI-Settlement-Analyst-28042/1375109055/</loc></url></urlset>")
    monkeypatch.setattr(fetchers, "http", fake_http({"sitemap.xml": Resp(text=urls)}, []))
    c = {"platform": "sitemap", "board": "jobs.engie.com/sitemap.xml"}
    jobs = fetchers.fetch_list(c)
    assert ("HOUSTON Trading Support Analyst II", "TX, United States") in [(j.title, j.location) for j in jobs]
    urls2 = "<urlset><url><loc>https://k.com/job/Lenexa-Project-Controls-Analyst-KS/1/</loc></url></urlset>"
    monkeypatch.setattr(fetchers, "http", fake_http({"sitemap.xml": Resp(text=urls2)}, []))
    assert [(j.title, j.location) for j in fetchers.fetch_list({"platform": "sitemap", "board": "k.com/sitemap.xml"})] == [
        ("Lenexa Project Controls Analyst", "KS, United States")]
    monkeypatch.setattr(fetchers, "http", fake_http({"sitemap.xml": Resp(text=urls)}, []))
    c["overrides"] = {"us_only": True}
    assert [j.location for j in fetchers.fetch_list(c)] == ["TX, United States"]
    urls3 = "<urlset><url><loc>https://h.com/job/Cochin-Analyst-II-KL-682042/2/</loc></url></urlset>"
    monkeypatch.setattr(fetchers, "http", fake_http({"sitemap.xml": Resp(text=urls3)}, []))
    assert fetchers.fetch_list({"platform": "sitemap", "board": "h.com/sitemap.xml"}) == []


def test_sitemap(monkeypatch):
    calls = []
    index = "<sitemapindex><sitemap><loc>https://x.com/page-sitemap.xml</loc></sitemap><sitemap><loc>https://x.com/job_listing-sitemap.xml</loc></sitemap></sitemapindex>"
    urls = ("<urlset><url><loc>https://x.com/job/1-old-data-analyst-austin-tx/</loc><lastmod>2026-10-01</lastmod></url>"
            "<url><loc>https://x.com/job/2-data-analyst-austin-tx/</loc><lastmod>2026-11-01</lastmod></url>"
            "<url><loc>https://x.com/about/</loc></url></urlset>")
    ld = {"@type": "JobPosting", "title": "Data Analyst", "description": "&lt;p&gt;2 years&lt;/p&gt;",
          "jobLocation": {"address": {"addressLocality": "Austin", "addressRegion": "Texas"}}}
    page = '<script type="application/ld+json">%s</script>' % json.dumps(ld)
    monkeypatch.setattr(fetchers, "http", fake_http({"sitemap_index": Resp(text=index), "job_listing-sitemap": Resp(text=urls),
                                                     "/job/2-": Resp(text=page)}, calls))
    c = {"platform": "sitemap", "board": "x.com/sitemap_index.xml"}
    jobs = fetchers.fetch_list(c)
    assert [j.title for j in jobs] == ["data analyst austin tx", "old data analyst austin tx"]
    assert len(fetchers.fetch_list(c, 1)) == 1
    j = jobs[0]
    assert fetchers.fetch_detail(c, j) == "<p>2 years</p>"
    assert (j.title, j.location) == ("Data Analyst", "Austin, Texas")
    uhg = "<urlset><url><loc>https://y.com/job/plymouth/data-analyst/34088/1027</loc><lastmod>2026-11-01</lastmod></url></urlset>"
    monkeypatch.setattr(fetchers, "http", fake_http({"y.com": Resp(text=uhg)}, calls))
    assert fetchers.fetch_list({"platform": "sitemap", "board": "y.com/sitemap.xml"})[0].title == "data analyst"
    eh = "<urlset><url><loc>https://e.com/job/data-analyst/birmingham-al/2532189/</loc></url></urlset>"
    monkeypatch.setattr(fetchers, "http", fake_http({"e.com": Resp(text=eh)}, calls))
    assert fetchers.fetch_list({"platform": "sitemap", "board": "e.com/sitemap.xml"})[0].title == "data analyst"
    md = ("<urlset><url><loc>https://m.org/search/jobdetails/data-engineer/4828d718-26b3-48d8-83e6-17d08a15e580</loc>"
          "<changefreq>daily</changefreq><lastmod>2026-11-04</lastmod></url>"
          "<url><loc>https://m.org/search/jobdetails/old-analyst/5828d718-26b3-48d8-83e6-17d08a15e580</loc><lastmod>2026-10-01</lastmod></url></urlset>")
    mpage = '<script type="application/ld&#x2B;json">{"@type": "JobPosting", "title": "Data Engineer", "description": "SQL"}</script>'
    monkeypatch.setattr(fetchers, "http", fake_http({"sitemap.xml": Resp(text=md), "jobdetails/data-engineer": Resp(text=mpage)}, calls))
    mj = fetchers.fetch_list({"platform": "sitemap", "board": "m.org/sitemap.xml"})
    assert [j.title for j in mj] == ["data engineer", "old analyst"]
    assert fetchers.fetch_detail({"platform": "sitemap"}, mj[0]) == "SQL"
    sf = "<urlset><url><loc>https://z.com/acme/job/Planner%2C-Supply-Chain/14/</loc></url></urlset>"
    sf_page = '<span class="jobdescription"><p>SQL</p><div>2 years</div></span></span><a class="applylink">Apply</a>'
    monkeypatch.setattr(fetchers, "http", fake_http({"sitemap.xml": Resp(text=sf), "/job/": Resp(text=sf_page)}, calls))
    j = fetchers.fetch_list({"platform": "sitemap", "board": "z.com/sitemap.xml"})[0]
    assert j.title == "Planner, Supply Chain"
    assert fetchers.fetch_detail({"platform": "sitemap"}, j) == "<p>SQL</p><div>2 years</div></span></span>"
    te = '<span itemprop="description" class="x"><p>Excel</p></span><span itemprop="description"><p>1 year</p></span><style>a{}</style>'
    monkeypatch.setattr(fetchers, "http", fake_http({"/job/": Resp(text=te)}, calls))
    assert fetchers.fetch_detail({"platform": "sitemap"}, j) == '<p>Excel</p></span><span itemprop="description"><p>1 year</p>'


def test_icims(monkeypatch):
    calls = []
    card = ('<li class="iCIMS_JobCardItem"><span class="sr-only field-label">Job Locations</span> <span > US-TX-Houston</span>'
            '<a href="https://careers-x.icims.com/jobs/3483/energy-risk-analyst/job?in_iframe=1"><h3 > Energy Risk &amp; Analyst</h3></a></li>')
    pages = {0: f"{card} <a href='?pr=1'>2</a>", 1: ""}
    monkeypatch.setattr(fetchers, "http", fake_http({"/jobs/search": lambda kw: Resp(text=pages[kw["params"]["pr"]])}, calls))
    j = fetchers.fetch_list({"platform": "icims", "board": "careers-x.icims.com"})[0]
    assert (j.id, j.title, j.location) == ("3483", "Energy Risk & Analyst", "US-TX-Houston")
    assert j.url == "https://careers-x.icims.com/jobs/3483/energy-risk-analyst/job"
    assert len(calls) == 2


def test_hibob(monkeypatch):
    calls = []
    post = {"id": "db3c", "title": "Data Analyst", "site": "GX Houston", "country": "United States",
            "description": "<p>About GX</p>", "requirements": "<p>SQL, 1 year</p>", "responsibilities": "<p>Build curves</p>", "benefits": None}
    monkeypatch.setattr(fetchers, "http", fake_http({"/api/job-ad": Resp({"jobAdDetails": [post]})}, calls))
    j = fetchers.fetch_list({"platform": "hibob", "board": "generalindex"})[0]
    assert (j.id, j.title, j.location) == ("db3c", "Data Analyst", "GX Houston, United States")
    assert j.url == "https://generalindex.careers.hibob.com/jobs/db3c"
    assert calls[0][2]["headers"]["companyidentifier"] == "generalindex"
    assert fetchers.fetch_detail({"platform": "hibob"}, j) == "<p>SQL, 1 year</p><p>Build curves</p><p>About GX</p>"


def test_teamtailor(monkeypatch):
    calls = []
    feed = """<rss><channel><item>
      <title>Reporter, Power &amp; Gas</title>
      <description>&lt;p&gt;SQL a plus&lt;/p&gt;</description>
      <link>https://careers.argusmedia.com/jobs/8733830-reporter-power</link>
      <tt:locations><tt:location><tt:city>Houston</tt:city><tt:country>United States</tt:country></tt:location>
      <tt:location><tt:city>New York</tt:city><tt:country>United States</tt:country></tt:location></tt:locations>
    </item></channel></rss>"""
    monkeypatch.setattr(fetchers, "http", fake_http({"/jobs.rss": Resp(text=feed)}, calls))
    j = fetchers.fetch_list({"platform": "teamtailor", "board": "careers.argusmedia.com"})[0]
    assert (j.id, j.title) == ("8733830", "Reporter, Power & Gas")
    assert j.location == "Houston, United States; New York, United States"
    assert j.url == "https://careers.argusmedia.com/jobs/8733830-reporter-power"
    assert calls[0][1] == "https://careers.argusmedia.com/jobs.rss"
    assert fetchers.fetch_detail({"platform": "teamtailor"}, j) == "<p>SQL a plus</p>"


def test_rippling(monkeypatch):
    calls = []
    page = '<a href="/job/1063983/project-finance-analyst" aria-label="Link to job discription for Project Finance &amp; Analyst">'
    monkeypatch.setattr(fetchers, "http", fake_http({"rippling-ats.com/": Resp(text=page)}, calls))
    j = fetchers.fetch_list({"platform": "rippling", "board": "net-power-llc.rippling-ats.com"})[0]
    assert (j.id, j.title) == ("1063983", "Project Finance & Analyst")
    assert j.url == "https://net-power-llc.rippling-ats.com/job/1063983/project-finance-analyst"


def test_paylocity_newest_first(monkeypatch):
    jobs = [{"JobId": 1, "JobTitle": "Merchandiser", "PublishedDate": "2026-10-01", "LocationName": "Humble",
             "JobLocation": {"City": "Pasadena", "State": "TX", "Country": "USA"}},
            {"JobId": 2, "JobTitle": "Data Analyst", "PublishedDate": "2026-11-01", "LocationName": "Houston", "JobLocation": None}]
    page = "<script>window.pageData = %s;\n</script>" % json.dumps({"Jobs": jobs})
    monkeypatch.setattr(fetchers, "http", fake_http({"jobs/All/abc/Acme": Resp(text=page)}, []))
    got = fetchers.fetch_list({"platform": "paylocity", "board": "abc/Acme"})
    assert [(j.id, j.location) for j in got] == [("2", "Houston"), ("1", "Pasadena, TX, USA")]
    assert got[0].url == "https://recruiting.paylocity.com/Recruiting/Jobs/Details/2"


def test_recruitee(monkeypatch):
    offers = {"offers": [{"id": 7, "title": "Business Operations Analyst", "location": "Austin, Texas, United States",
                          "careers_url": "https://acme.recruitee.com/o/boa", "published_at": "2026-11-04",
                          "description": "<p>SQL</p>", "requirements": "<p>2 years</p>"}]}
    monkeypatch.setattr(fetchers, "http", fake_http({"acme.recruitee.com/api/offers": Resp(offers)}, []))
    c = {"platform": "recruitee", "board": "acme"}
    j = fetchers.fetch_list(c)[0]
    assert (j.title, j.location) == ("Business Operations Analyst", "Austin, Texas, United States")
    assert fetchers.fetch_detail(c, j) == "<p>SQL</p><p>2 years</p>"


def test_jazzhr(monkeypatch):
    page = ("<li class=\"list-group-item\"><h3 class='list-group-item-heading'><a href=\"https://acme.applytojob.com/apply/aB1/Data-Analyst\">"
            "\n Data Analyst &amp; BI </a></h3><ul class='list-inline'><li><i class='fa fa-map-marker'></i>Houston, TX</li></ul></li>")
    monkeypatch.setattr(fetchers, "http", fake_http({"acme.applytojob.com/apply": Resp(text=page)}, []))
    j = fetchers.fetch_list({"platform": "jazzhr", "board": "acme"})[0]
    assert (j.id, j.title, j.location, j.url) == ("aB1", "Data Analyst & BI", "Houston, TX", "https://acme.applytojob.com/apply/aB1/Data-Analyst")


def test_avature_pages_until_nothing_new(monkeypatch):
    card = ('<article class="article article--result"><a href="https://a.avature.net/en_US/careers/JobDetail/Houston-Data-Analyst/%s">'
            "\n Data Analyst \n</a><span class=\"list-item-location\">Houston, Texas, United States</span></article>")
    pages = {0: card % 1 + card % 2, 2: card % 3, 3: card % 3}
    monkeypatch.setattr(fetchers, "http", lambda m, u, params=None, **kw: Resp(text=pages[params["jobOffset"]]))
    jobs = fetchers.fetch_list({"platform": "avature", "board": "a.avature.net/en_US"})
    assert [(j.id, j.title, j.location) for j in jobs] == [("1", "Data Analyst", "Houston, Texas, United States"),
                                                           ("2", "Data Analyst", "Houston, Texas, United States"),
                                                           ("3", "Data Analyst", "Houston, Texas, United States")]
    detail = '<div class="x tf_replaceFieldVideoTokens"><p>SQL, 2 years</p></div><div class="article__content"><a>Apply</a>'
    monkeypatch.setattr(fetchers, "http", lambda *a, **kw: Resp(text=detail))
    assert fetchers.fetch_detail({"platform": "avature"}, jobs[0]) == "<p>SQL, 2 years</p></div>"


def test_taleo(monkeypatch):
    calls = []
    page = {"requisitionList": [{"contestNo": "197703", "column": ["Data Analyst", '["United States-Texas-Houston"]', "Nov 4, 2026"]}],
            "pagingData": {"totalCount": 1}}
    monkeypatch.setattr(fetchers, "http", fake_http({"searchjobs": Resp(page)}, calls))
    c = {"platform": "taleo", "board": "hdr.taleo.net/ex/101430233"}
    j = fetchers.fetch_list(c)[0]
    assert (j.id, j.title, j.location) == ("197703", "Data Analyst", "United States, Texas, Houston")
    assert calls[0][2]["params"]["portal"] == "101430233" and j.url.endswith("/careersection/ex/jobdetail.ftl?job=197703&lang=en")
    state = 'ftlx0!|!short!|!!*!&lt;p&gt;SQL%5C: 2 years&lt;/p&gt;!|!x'
    monkeypatch.setattr(fetchers, "http", fake_http({"jobdetail": Resp(text=f'<input id="initialHistory" value="{state}">')}, calls))
    assert fetchers.fetch_detail(c, j) == "<p>SQL: 2 years</p>"


def test_taleo_title_from_the_job_page_when_the_list_has_none(monkeypatch):
    state = "ftlx0!|!154044!|!false!|!Data Analyst!|!STR0037!|!801 Charlotte!|!Kansas City"
    monkeypatch.setattr(fetchers, "http", fake_http({"jobdetail": Resp(text=f'<input id="initialHistory" value="{state}">')}, []))
    c = {"platform": "taleo", "board": "evergy.taleo.net/evergy_external_career_section/8360483464"}
    blank, named = Job("STR0037", "", "", "https://x/jobdetail.ftl?job=STR0037"), Job("A1", "Planner", "", "u")
    assert [j.title for j in fetchers.fill_titles(c, [blank, named])] == ["Data Analyst", "Planner"]
    assert fetchers.fill_titles({"platform": "greenhouse"}, [blank])[0].title == ""


def test_sfxml_fills_template_fields_from_the_posting(monkeypatch):
    job = Job("1559", "Retail Marketing Analyst", "", "https://career8.successfactors.com/career?company=kia1&career_job_req_id=1559",
              {"description": "<p>Pay [[salaryMin]] - [[salaryMid]]</p>"})
    page = '<div class="joqReqDescription"><p>Pay $57,980 - $75,411</p></div><input id="navBarLevel">'
    monkeypatch.setattr(fetchers, "http", fake_http({"career_job_req_id=1559": Resp(text=page)}, []))
    assert fetchers.fetch_detail({"platform": "sfxml"}, job) == "<p>Pay $57,980 - $75,411</p></div>"
    plain = Job("2", "Analyst", "", "u", {"description": "<p>Pay $50,000</p>"})
    assert fetchers.fetch_detail({"platform": "sfxml"}, plain) == "<p>Pay $50,000</p>"


def test_email_alerts_split_into_roles(monkeypatch):
    body = ('<a href="https://t.co/click?u=https%3A%2F%2Fwww.tesla.com%2Fcareers%2Fsearch%2Fjob%2Fdata-analyst-251234">Data Analyst, Supply Chain</a>'
            '<a href="https://www.tesla.com/careers/search/job/sr-engineer-251999"><b>Senior Engineer</b></a>'
            '<a href="https://www.tesla.com/careers/search">View all jobs</a><a href="https://www.tesla.com/unsubscribe">Unsubscribe</a>')
    again = '<a href="https://t.co/other?u=https%3A%2F%2Fwww.tesla.com%2Fcareers%2Fsearch%2Fjob%2Fdata-analyst-251234">Data Analyst, Supply Chain</a>'
    monkeypatch.setattr(mail, "alerts", lambda q: [body, again])
    jobs = fetchers.fetch_list({"platform": "email", "board": "from:tesla.com"})
    assert [(j.id, j.title) for j in jobs] == [("251234", "Data Analyst, Supply Chain"), ("251999", "Senior Engineer")]
    assert fetchers.fetch_detail({"platform": "email"}, jobs[0]) == ""


def test_inbox_jobs_from_the_browser_button(monkeypatch):
    import db
    monkeypatch.setattr(db, "inbox", lambda cid: [{"id": "280882", "t": "Supply Chain Data Analyst", "w": "Palo Alto, CA"}, {"t": "no id"}])
    jobs = fetchers.fetch_list({"platform": "inbox", "id": 7, "board": "tesla.com/careers"})
    assert [(j.id, j.title, j.location, j.url) for j in jobs] == [
        ("280882", "Supply Chain Data Analyst", "Palo Alto, CA", "https://www.tesla.com/careers/search/job/supply-chain-data-analyst-280882")]


def test_wpgh(monkeypatch):
    calls = []
    monkeypatch.setattr(fetchers, "http", fake_http({
        "/careers/rto-policy-manager/": Resp(text='<div class="x__content-col__content"><p>Do policy</p></div>'
                                                  '<div class="x__sidebar-col">apply</div>'),
        "/careers/": Resp(text='<li data-oid="209" data-gid="5247176007"> <a href="https://a.com/careers/rto-policy-manager/">'
                               ' <strong class="title">RTO &amp; Policy Manager</strong> <span class="subtitle">Scottsdale, AZ</span>'),
    }, calls))
    c = {"platform": "wpgh", "board": "a.com/careers"}
    jobs = fetchers.fetch_list(c)
    assert jobs[0].id == "5247176007" and jobs[0].title == "RTO & Policy Manager" and jobs[0].location == "Scottsdale, AZ"
    assert fetchers.fetch_detail(c, jobs[0]) == "<p>Do policy</p></div>"


def test_sitemap_staffing_boards(monkeypatch):
    # teksystems: numbered sitemaps, one regen date for all, newest by posting number
    index = ("<sitemapindex><sitemap><loc>https://t.com/us/en/sitemap1.xml</loc></sitemap>"
             "<sitemap><loc>https://t.com/us/en/sitemap2.xml</loc></sitemap></sitemapindex>")
    one = ("<urlset><url><loc>https://t.com/us/en/job/JP-006421894/Data-Analyst</loc><lastmod>2026-12-11T14:51:09+00:00</lastmod></url>"
           "<url><loc>https://t.com/us/en/job/JP-006441200/Power-BI-Developer</loc><lastmod>2026-12-11T14:51:09+00:00</lastmod></url></urlset>")
    two = "<urlset><url><loc>https://t.com/us/en/job/JP-006433205/SQL-Analyst</loc><lastmod>2026-12-11T14:51:09+00:00</lastmod></url></urlset>"
    monkeypatch.setattr(fetchers, "http", fake_http({"sitemap_index": Resp(text=index), "sitemap1": Resp(text=one), "sitemap2": Resp(text=two)}, []))
    jobs = fetchers.fetch_list({"platform": "sitemap", "board": "t.com/us/en/sitemap_index.xml"})
    assert [j.title for j in jobs] == ["Power BI Developer", "SQL Analyst", "Data Analyst"]
    # randstad: /jobs/<n>/ links with the city after an underscore
    rs = ("<urlset><url><loc>https://r.com/jobs/308/ab_5207907/data-analyst_san-antonio/</loc><lastmod>2026-12-11</lastmod></url>"
          "<url><loc>https://r.com/jobs/q-data-analyst/</loc></url></urlset>")
    monkeypatch.setattr(fetchers, "http", fake_http({"sitemap-jobs": Resp(text=rs)}, []))
    jobs = fetchers.fetch_list({"platform": "sitemap", "board": "r.com/sitemaps/us/sitemap-jobs.xml", "overrides": {"place_after": "_"}})
    assert [j.title for j in jobs] == ["data analyst"]
    # robert half: the posting code ends in letters, the title sits before it
    rh = "<urlset><url><loc>https://h.com/us/en/job/brea-ca/data-analyst/00750-0013547113-usen</loc><lastmod>2026-12-11</lastmod></url></urlset>"
    monkeypatch.setattr(fetchers, "http", fake_http({"details-sitemap": Resp(text=rh)}, []))
    assert [j.title for j in fetchers.fetch_list({"platform": "sitemap", "board": "h.com/job-details-sitemap.xml"})] == ["data analyst"]
    # talent groups: the category and posting number follow the title
    tg = ("<urlset><url><loc>https://g.com/job-details/senior-epic-data-analyst-in-data-science-and-analytics-jobs-1826484</loc></url>"
          "<url><loc>https://g.com/job-details/licensing-aide-in-administrative-jobs-1826683</loc></url></urlset>")
    monkeypatch.setattr(fetchers, "http", fake_http({"g.com/sitemap.xml": Resp(text=tg)}, []))
    assert [j.title for j in fetchers.fetch_list({"platform": "sitemap", "board": "g.com/sitemap.xml"})] == [
        "licensing aide", "senior epic data analyst"]
    # eliassen: a record id, then a guid
    el = "<urlset><url><loc>https://c.com/job/data-analyst-data-mclean-va-a1wuq0000020nfh2ai/3e77b760-f3fb-11f1-b81b-024253b85853</loc></url></urlset>"
    monkeypatch.setattr(fetchers, "http", fake_http({"c.com/sitemap.xml": Resp(text=el)}, []))
    assert [j.title for j in fetchers.fetch_list({"platform": "sitemap", "board": "c.com/sitemap.xml"})] == ["data analyst data mclean va"]


def test_robert_half_detail_from_page_data(monkeypatch):
    page = (r"var x = '\x22jobs\x22:[{\x22unique_job_number\x22:\x2200720-1-usen\x22,\x22jobtitle\x22:\x22Data Analyst\x22,"
            r"\x22description\x22:\x22<p>Build dashboards<\/p>\x22,\x22skills\x22:\x22<p>2 years SQL<\/p>\x22,"
            r"\x22city\x22:\x22Stamford\x22,\x22stateprovince\x22:\x22CT\x22}]';")
    monkeypatch.setattr(fetchers, "http", fake_http({"/job/": Resp(text=page)}, []))
    j = Job("u", "data analyst", "", "https://h.com/us/en/job/stamford-ct/data-analyst/00720-1-usen")
    d = fetchers.fetch_detail({"platform": "sitemap"}, j)
    assert d == "<p>Build dashboards</p><p>2 years SQL</p>"
    assert (j.title, j.location) == ("Data Analyst", "Stamford, CT")


def test_robert_half_picks_its_own_job_with_pay_and_remote(monkeypatch):
    other = (r"\x22jobs\x22:[{\x22unique_job_number\x22:\x2202310-9-usen\x22,\x22jobtitle\x22:\x22Portfolio Analyst\x22,"
             r"\x22description\x22:\x22<p>Other<\/p>\x22,\x22city\x22:\x22Boston\x22,\x22stateprovince\x22:\x22MA\x22,"
             r"\x22payrate_min\x22:\x22120000\x22,\x22payrate_max\x22:\x22160000\x22,\x22payrate_period\x22:\x22Yearly\x22,\x22remote\x22:\x22No\x22}],")
    own = (r"\x22jobs\x22:[{\x22unique_job_number\x22:\x2202303-95-usen\x22,\x22jobtitle\x22:\x22Business Analyst Consultant\x22,"
           r"\x22description\x22:\x22<p>ERP work<\/p>\x22,\x22city\x22:\x22Minneapolis\x22,\x22payrate_min\x22:\x2245\x22,"
           r"\x22payrate_max\x22:\x2250\x22,\x22payrate_period\x22:\x22Hourly\x22,\x22remote\x22:\x22Yes\x22,\x22stateprovince\x22:\x22MN\x22}]")
    monkeypatch.setattr(fetchers, "http", fake_http({"/job/": Resp(text="var x = '" + other + own + "';")}, []))
    j = Job("u", "business analyst consultant", "", "https://h.com/us/en/job/minneapolis-mn/business-analyst-consultant/02303-95-use")
    d = fetchers.fetch_detail({"platform": "sitemap"}, j)
    assert d == "<p>ERP work</p><p>Pay: $45 - $50 an hour</p>"
    assert (j.title, j.location) == ("Business Analyst Consultant", "Remote (Minneapolis, MN)")


def test_sitemap_reads_phenom_pages(monkeypatch):
    page = ('<script>phApp.ddo = {"jobDetail":{"data":{"job":{"title":"Data Analyst","cityState":"Austin, Texas",'
            '"description":"<p>SQL and Power BI</p>"}}}}; phApp.ddoRealPath = {}</script>')
    monkeypatch.setattr(fetchers, "http", fake_http({"/job/": Resp(text=page)}, []))
    j = Job("u", "data analyst", "", "https://careers.teksystems.com/us/en/job/JP-1/Data-Analyst")
    assert fetchers.fetch_detail({"platform": "sitemap"}, j) == "<p>SQL and Power BI</p>"
    assert (j.title, j.location) == ("Data Analyst", "Austin, Texas")


def test_jazzhr_job_pages(monkeypatch):
    page = ('<script type="application/ld+json">{"@type": "Organization", "name": "Key Capture Energy"}</script>'
            '<div class=\'col col-xs-7 description\' id="job-description">\n<p>Model ERCOT prices in Python</p>'
            '                </div>\n                <div class="resumator-mobile-apply-wrapper mobile">Apply</div>')
    monkeypatch.setattr(fetchers, "http", fake_http({"/apply/": Resp(text=page)}, []))
    j = Job("u", "analyst", "Remote", "https://kce.applytojob.com/apply/8C6b/Analyst")
    assert fetchers.fetch_detail({"platform": "jazzhr"}, j).strip() == "<p>Model ERCOT prices in Python</p>"


def test_staffing_details_without_usable_job_data(monkeypatch):
    # experis leaves the structured address as a template
    ex = ('<script type="application/ld+json">{"@type":"JobPosting","title":"Data Analyst","description":"SQL",'
          '"jobLocation":{"address":{"addressLocality":"[addressLocality]","addressRegion":"[addressRegion]"}}}</script>'
          '<script>{"jobLocation":"Forest City, IA","lattitude":"43.2"}</script>')
    monkeypatch.setattr(fetchers, "http", fake_http({"/en/job/": Resp(text=ex)}, []))
    j = Job("u", "data analyst", "", "https://e.com/en/job/1/data-analyst")
    assert fetchers.fetch_detail({"platform": "sitemap"}, j) == "SQL"
    assert j.location == "Forest City, IA"
    # apex has no job data, the posting and place are in the page
    ap = ('<div class="job-details__description"><p>Build reports in SQL</p></div></div>'
          '<div class="job-details__sidebar"><div class="job-details__meta-label">Location:</div>\n'
          '  <div class="job-details__meta-value">Huntsville, AL, US</div>')
    monkeypatch.setattr(fetchers, "http", fake_http({"/job/": Resp(text=ap)}, []))
    j = Job("u", "data analyst", "", "https://a.com/job/3062133_usa/data-analyst")
    assert "Build reports in SQL" in fetchers.fetch_detail({"platform": "sitemap"}, j)
    assert j.location == "Huntsville, AL"


def test_rss_feed_at_sitemap(monkeypatch):
    calls = []
    monkeypatch.setattr(fetchers, "http", fake_http({
        "sitemap.xml": Resp(text="<item><title>Data Analyst (Kingsport, TN, US, 37660)</title>"
                                 "<link>https://jobs.x.com/job/Kingsport-Data-Analyst/1439680700/</link>"
                                 "<description>hi</description></item>"),
    }, calls))
    jobs = fetchers.fetch_list({"platform": "rss", "board": "jobs.x.com/sitemap.xml"})
    assert calls[0][1] == "https://jobs.x.com/sitemap.xml"
    assert jobs[0].id == "1439680700" and jobs[0].location == "Kingsport, TN"


def test_rss_escaped_description():
    job = fetchers.Job("1", "Data Analyst", "", "", {"description": "&lt;p&gt;Use SQL &amp;amp; Tableau&lt;/p&gt;"})
    assert fetchers.fetch_detail({"platform": "rss"}, job) == "<p>Use SQL &amp; Tableau</p>"


def test_jibe_brand(monkeypatch):
    calls = []
    monkeypatch.setattr(fetchers, "http", fake_http({
        "/api/jobs": Resp({"totalCount": 1, "jobs": [{"data": {"req_id": "38", "slug": "38", "title": "Data Analyst"}}]}),
    }, calls))
    c = {"platform": "jibe", "board": "j.com", "overrides": {"jibe_brand": "Reyes Coca-Cola Bottling"}}
    assert fetchers.fetch_list(c)[0].id == "38"
    assert calls[0][2]["params"] == {"brand": "Reyes Coca-Cola Bottling"}


def test_sitemap_path(monkeypatch):
    calls = []
    monkeypatch.setattr(fetchers, "http", fake_http({
        "sitemap.xml": Resp(text="<url><loc>https://v.com/EA/job/Reston-Data-Analyst-VA-20190/1/</loc></url>"
                                 "<url><loc>https://v.com/Audi/job/Ingolstadt-Mechanic/2/</loc></url>"),
    }, calls))
    jobs = fetchers.fetch_list({"platform": "sitemap", "board": "v.com/sitemap.xml", "overrides": {"sitemap_path": "/EA/"}})
    assert [j.title for j in jobs] == ["Reston Data Analyst"]


def test_jobvite(monkeypatch):
    calls = []
    page = ('<td class="jv-job-list-name">\n <a href="/acme/job/oAbc1">Data &amp; Analyst</a>\n </td>\n'
            '<td class="jv-job-list-location">\n Remote<span>,</span>\n United States\n </td>')
    monkeypatch.setattr(fetchers, "http", fake_http({"jobvite.com/acme/jobs": Resp(text=page)}, calls))
    j = fetchers.fetch_list({"platform": "jobvite", "board": "acme"})[0]
    assert (j.id, j.title, j.location) == ("oAbc1", "Data & Analyst", "Remote, United States")
    assert j.url == "https://jobs.jobvite.com/acme/job/oAbc1"


def test_jobvite_div_rows(monkeypatch):
    page = ('<div class="jv-job-list-name">\n <a href="/acme/job/oX2">Data Engineer - 26397</a>\n </div>\n'
            '<div class="jv-job-list-location">\n Houston,\n Texas\n </div>')
    monkeypatch.setattr(fetchers, "http", fake_http({"jobvite.com/acme/jobs": Resp(text=page)}, []))
    j = fetchers.fetch_list({"platform": "jobvite", "board": "acme"})[0]
    assert (j.id, j.title, j.location) == ("oX2", "Data Engineer - 26397", "Houston, Texas")


def test_rippling_api_board(monkeypatch):
    calls = []
    monkeypatch.setattr(fetchers, "http", fake_http({
        "/jobs/u1": Resp({"description": {"role": "<p>2 years</p>", "company": "<p>About</p>"}}),
        "/board/acme/jobs": Resp([{"uuid": "u1", "name": "Data Analyst ", "workLocation": {"label": "Austin, TX"},
                                   "url": "https://ats.rippling.com/acme/jobs/u1"}]),
    }, calls))
    c = {"platform": "rippling", "board": "acme"}
    j = fetchers.fetch_list(c)[0]
    assert (j.id, j.title, j.location) == ("u1", "Data Analyst", "Austin, TX")
    assert fetchers.fetch_detail(c, j) == "<p>2 years</p><p>About</p>"


def test_pinpoint(monkeypatch):
    post = {"id": "9", "title": "Data Analyst", "url": "https://x/en/postings/9", "description": "<p>SQL</p>",
            "compensation_visible": True, "compensation": "$90,000 / year", "location": {"city": "CA", "province": "California"}}
    monkeypatch.setattr(fetchers, "http", fake_http({"careers.acme.com/postings.json": Resp({"data": [post]})}, []))
    c = {"platform": "pinpoint", "board": "careers.acme.com"}
    j = fetchers.fetch_list(c)[0]
    assert (j.id, j.location) == ("9", "California")
    assert fetchers.fetch_detail(c, j) == "<p>SQL</p><p>$90,000 / year</p>"


def test_selectminds_search_pages(monkeypatch):
    calls = []
    card = ('<p><a href="https://x.referrals.selectminds.com/ETP/jobs/data-analyst-{0}" class="job_link font_bold">Data &amp; Analyst</a></p>'
            '<p class="jlr_company">Acme</p><p class="jlr_cat_loc"><span class="font_bold">Location:</span>'
            '<span class="location">\n BEAUMONT, Texas \n</span></p>')
    first = '<div data-jsid="55">' + card.format(1) + '<div id="jPaginateNumPages" class="ghost">2.0</div>'
    monkeypatch.setattr(fetchers, "http", fake_http({"/jobs/search/55/page2": Resp(text=card.format(2)),
                                                     "/jobs/search": Resp(text=first)}, calls))
    jobs = fetchers.fetch_list({"platform": "selectminds", "board": "x.referrals.selectminds.com/ETP"})
    assert [(j.id, j.title, j.location) for j in jobs] == [("2", "Data & Analyst", "BEAUMONT, Texas"), ("1", "Data & Analyst", "BEAUMONT, Texas")]


def test_dejobs(monkeypatch):
    calls = []
    page = lambda kw: Resp({"jobs": [{"guid": "AB12", "title_exact": "GIS Analyst", "location_exact": "Boston, MA",
                                      "description": "Hi"}] if kw["params"]["page"] == 1 else [],
                            "pagination": {"has_more_pages": kw["params"]["page"] == 1}})
    monkeypatch.setattr(fetchers, "http", fake_http({"jobsyn.org": page}, calls))
    c = {"platform": "dejobs", "board": "aecom.jobs"}
    jobs = fetchers.fetch_list(c)
    assert len(jobs) == 1 and calls[0][2]["headers"] == {"X-Origin": "aecom.jobs"}
    assert jobs[0].url == "https://aecom.jobs/AB12/job/" and fetchers.fetch_detail(c, jobs[0]) == "Hi"


def test_csod(monkeypatch):
    calls = []
    monkeypatch.setattr(fetchers, "http", fake_http({
        "/careersite/23/home": Resp(text='{"cloud":"https://us.api.csod.com/","token":"tok"}'),
        "rec-job-search": Resp({"data": {"totalCount": 1, "requisitions": [
            {"requisitionId": 5, "displayJobTitle": "Data Analyst", "locations": [{"city": "Danbury", "state": "CT", "country": "US"}],
             "externalDescription": "Hi"}]}}),
    }, calls))
    c = {"platform": "csod", "board": "linde.csod.com/23"}
    jobs = fetchers.fetch_list(c)
    assert calls[1][2]["headers"] == {"Authorization": "Bearer tok"}
    assert jobs[0].location == "Danbury, CT, US" and jobs[0].url.endswith("/requisition/5?c=linde")


def test_tbe(monkeypatch):
    calls = []
    card = ('<h4 class="oracletaleocwsv2-head-title"><a href="https://h/phh03/ats/careers/v2/viewRequisition?org=X&amp;cws=1&amp;rid=7" '
            'class="viewJobLink">Data Analyst</a></h4>\n<div tabindex="0" >Finance</div>\n<div tabindex="0" >Chico</div>\n</div>\n'
            '<!--/.accordion-head-info -->')
    monkeypatch.setattr(fetchers, "http", fake_http({
        "searchResults": lambda kw: Resp(text="" if "rowFrom" in kw["params"] else card),
        "viewRequisition": Resp(text='<div name="cwsJobDescription" class="x"><p>Hi</p></div><link rel="stylesheet">'),
    }, calls))
    c = {"platform": "tbe", "board": "h/phh03/X/1"}
    jobs = fetchers.fetch_list(c)
    assert [(j.id, j.title, j.location) for j in jobs] == [("7", "Data Analyst", "Finance, Chico")]
    assert fetchers.fetch_detail(c, jobs[0]) == "<p>Hi</p></div>"


def test_yc_skips_no_sponsor_jobs(monkeypatch):
    import html as h, json as j
    posts = [{"id": 1, "title": "Data Analyst ", "url": "/companies/a/jobs/1", "location": "Remote (US)", "visa": "Will sponsor", "companyName": "A"},
             {"id": 2, "title": "Data Analyst", "url": "/companies/b/jobs/2", "location": "SF", "visa": "US citizen/visa only", "companyName": "B"}]
    page = lambda props: Resp(text=f'<div data-page="{h.escape(j.dumps({"props": props}))}"></div>')
    monkeypatch.setattr(fetchers, "http", fake_http({
        "/jobs/role/operations": page({"jobPostings": posts}),
        "/companies/a/jobs/1": page({"job": {"visa": "Will sponsor", "minExperience": "1+ years", "description": "Use SQL & dbt\n\nRemote"}}),
    }, []))
    c = {"platform": "yc", "board": "operations"}
    jobs = fetchers.fetch_list(c)
    assert [(x.id, x.title, x.company) for x in jobs] == [("1", "Data Analyst", "A")]
    assert fetchers.fetch_detail(c, jobs[0]) == "<p>Visa: Will sponsor</p><p>Experience: 1+ years</p><p>Use SQL &amp; dbt</p><p>Remote</p>"


def test_dejobs_one_company_on_shared_site(monkeypatch):
    calls = []
    post = {"guid": "AB12", "title_exact": "Data Analyst", "location_exact": "Houston, TX", "city_exact": "Houston",
            "state_short": "TX", "title_slug": "data-analyst", "description": "<p>SQL</p>"}
    monkeypatch.setattr(fetchers, "http", fake_http({"solr/search": Resp({"jobs": [post], "pagination": {"has_more_pages": False}})}, calls))
    c = {"platform": "dejobs", "board": "dejobs.org", "overrides": {"dejobs_company": "HCA Healthcare"}}
    jobs = fetchers.fetch_list(c)
    assert jobs[0].url == "https://dejobs.org/houston-tx/data-analyst/AB12/job/"
    assert calls[0][2]["params"]["company"] == "HCA Healthcare" and calls[0][2]["params"]["sort"] == "date"


def test_snaphop_splits_slug_and_sorts_newest(monkeypatch):
    old = "https://www.x.com/jobs/job/clerk-administrative-reno-nv-a1qaa/00000000-0000-11e0-0000-000000000000"
    new = "https://www.x.com/jobs/job/software-engineering-manager-information-technology-houston-metro-area-texas-a1qbb/00000000-0000-11f1-0000-000000000000"
    monkeypatch.setattr(fetchers, "http", fake_http({
        "/sitemap.xml": Resp(text="<sitemapindex><sitemap><loc>https://www.x.com/jobs/job_sitemap_0_100.xml</loc></sitemap></sitemapindex>"),
        "job_sitemap_0_100.xml": Resp(text=f"<urlset><url><loc>{old}</loc></url><url><loc>{new}</loc></url></urlset>"),
    }, []))
    jobs = fetchers.fetch_list({"platform": "snaphop", "board": "x.gosnaphop.com"})
    assert [(j.title, j.location) for j in jobs] == [("Software Engineering Manager", "Houston Metro Area Texas"), ("Clerk", "Reno Nv")]
    assert jobs[0].url.startswith("https://x.gosnaphop.com/jobs/job/")


def test_successfactors_place_after_description(monkeypatch):
    page = ('<span itemprop="description">Strategy work with Excel and Tableau.</span><script></script>'
            '<span class="joblayouttoken-label" role="heading">Posting City: </span> <span class="rtltextaligneligible"># </span>'
            '<span class="joblayouttoken-label" role="heading">Job Country: </span> <span lang="en-US">India </span>'
            '<span class="joblayouttoken-label" role="heading">Travel Required: </span> <span>Less than 10%</span>')
    monkeypatch.setattr(fetchers, "http", fake_http({"/job/": Resp(text=page)}, []))
    job = Job("1", "Senior Analyst Corporate Strategy KA", "", "https://careers.te.com/job/x/1/")
    assert "Tableau" in fetchers._sitemap_detail({}, job)
    assert job.location == "India"


def test_workday_posting_country_only_when_abroad(monkeypatch):
    abroad = {"jobPostingInfo": {"jobDescription": "SQL", "location": "Buenos Aires",
                                 "country": {"descriptor": "Argentina"}}}
    home = {"jobPostingInfo": {"jobDescription": "SQL", "location": "Owings Mills, MD",
                               "additionalLocations": ["Colorado Springs, CO"], "country": {"descriptor": "United States of America"}}}
    c = {"board": "x.wd1.myworkdayjobs.com/x", "site": "s"}
    monkeypatch.setattr(fetchers, "http", fake_http({"/a": Resp(abroad), "/b": Resp(home)}, []))
    job = Job("/a", "Business & Data Architecture Developer", "", "")
    fetchers._workday_detail(c, job)
    assert job.location == "Buenos Aires, Argentina"
    job = Job("/b", "Associate Analyst, Real-Time Desk", "2 Locations", "")
    fetchers._workday_detail(c, job)
    assert job.location == "Owings Mills, MD; Colorado Springs, CO"


def test_phenom_searches_huge_boards_by_term(monkeypatch):
    calls = []
    post = {"jobSeqNo": "A1", "jobId": "1", "title": "Analyst, Strategy and Operations", "location": "Remote"}
    listing = 'x phApp.ddo = {"eagerLoadRefineSearch": {"totalHits": 1, "data": {"jobs": [%s]}}}; phApp.sessionParams = {};' % json.dumps(post)
    monkeypatch.setattr(fetchers, "http", fake_http({"search-results": Resp(text=listing)}, calls))
    c = {"platform": "phenom", "board": "jobs.cvshealth.com/us/en", "overrides": {"search_texts": ["analyst", "engineer"]}}
    # the same job found under two terms is listed once
    assert [j.id for j in fetchers.fetch_list(c, 200)] == ["A1"]
    assert [k[2]["params"].get("keywords") for k in calls] == ["analyst", "engineer"]


def test_workday_peek_reads_one_page(monkeypatch):
    calls = []
    posts = [{"externalPath": f"/job/{i}", "title": "Analyst"} for i in range(20)] + [{"bulletFields": ["x"]}]
    monkeypatch.setattr(fetchers, "http", fake_http({"/jobs": Resp({"total": 300, "jobPostings": posts})}, calls))
    c = {"platform": "workday", "board": "acme.wd5.myworkdayjobs.com/acme", "site": "Careers", "overrides": {}}
    assert fetchers.peek(c) == [f"/job/{i}" for i in range(20)]
    assert len(calls) == 1
    assert fetchers.peek({"platform": "greenhouse", "board": "acme"}) is None


def test_rmk_search_newest_first(monkeypatch):
    row = ('<tr class="data-row"><td class="colTitle"><span class="jobTitle hidden-phone">'
           '<a href="/job/Manchester-Pricing-Analyst-Manchester%2C-NH-NH-03109-5311/1453222800/" class="jobTitle-link">'
           'Manchester Pricing Analyst</a></span></td><td class="colLocation hidden-phone"><span class="jobLocation">\n'
           '            Manchester, NH, US, 03109\n        </span></td></tr>')
    calls = []
    pages = iter([Resp(text=row * 2), Resp(text="")])
    monkeypatch.setattr(fetchers, "http", fake_http({"/search/": lambda kw: next(pages)}, calls))
    jobs = fetchers.fetch_list({"platform": "rmk", "board": "careers.hubbell.com"})
    assert [(j.id, j.title, j.location) for j in jobs] == [(
        "https://careers.hubbell.com/job/Manchester-Pricing-Analyst-Manchester%2C-NH-NH-03109-5311/1453222800/",
        "Manchester Pricing Analyst", "Manchester, NH")]
    assert calls[0][2]["params"]["sortColumn"] == "referencedate"


@pytest.mark.parametrize("raw, place", [
    ("Newark, NJ, US, 07101", "Newark, NJ"), ("Tempe, AZ, US", "Tempe, AZ"), ("Houston", "Houston"),
    ("Austin, TX, USA", "Austin, TX, USA"), ("Austin, TX", "Austin, TX"), ("Austin, TX, 78701-1234", "Austin, TX, 78701-1234"),
    ("Pickering, ON, CA, L1W 1Z8", "Pickering, ON (CA)"),
    ("Wilmington, DE, US, 19801", "Wilmington, DE"), ("Wilmington, DE, 19801", "Wilmington, DE, 19801"),
    ("Mccomb, Mississippi, United States", "Mccomb, Mississippi, United States"),
    ("Düsseldorf, DE, 40221", "Düsseldorf (DE)"), ("Birmingham, GB, B37 7YE", "Birmingham (GB)"), ("Malmö, SE, 211 24", "Malmö (SE)")])
def test_rmk_place(raw, place):
    assert fetchers._rmk_place(raw) == place


def test_rmk_tiles(monkeypatch):
    link = '<a class="jobTitle-link fontcolor2c" data-focus-tile=".job-id-1" href="/job/Newark-Data-Analyst-NJ-07101/1/">\n  Data &amp; Risk Analyst\n</a>'
    tile = ('<li class="job-tile job-id-1 job-row-index-1" data-url="/job/Newark-Data-Analyst-NJ-07101/1/" data-row-index="1">' + link +
            '<span id="job-1-desktop-section-location-label" aria-describedby="job-1-desktop-section-location-value"> Location </span>'
            '<div id="job-1-desktop-section-location-value">Newark, NJ, US, 07101 </div>' + link + '</li>')
    pages = iter([Resp(text=tile), Resp(text="")])
    monkeypatch.setattr(fetchers, "http", fake_http({"/search/": lambda kw: next(pages)}, []))
    jobs = fetchers.fetch_list({"platform": "rmk", "board": "jobs.pseg.com"})
    assert [(j.url, j.title, j.location) for j in jobs] == [
        ("https://jobs.pseg.com/job/Newark-Data-Analyst-NJ-07101/1/", "Data & Risk Analyst", "Newark, NJ")]


def test_apply_link_reads_rippling_and_plain_pages(monkeypatch):
    page = ('<script type="application/ld+json">{"@type": "JobPosting", "title": "Data Analyst",'
            ' "description": "<p>Build Tableau reports</p>"}</script>')
    routes = {"api.rippling.com/platform/api/ats/v1/board/loop/jobs/96016774": Resp({"description": {"role": "<p>SQL models</p>"}}),
              "careers.upstart.com": Resp(text=page)}
    monkeypatch.setattr(fetchers, "http", fake_http(routes, []))
    assert "SQL models" in fetchers.from_apply_link("https://ats.rippling.com/loop/jobs/96016774-127c-4474-a21c-7ae1899019dc")
    assert "Tableau" in fetchers.from_apply_link("https://careers.upstart.com/jobs?gh_jid=8460862")


def test_sitemap_own_job_path(monkeypatch):
    page = ("<urlset><url><loc>https://www.w.com/about-us/careers</loc></url><url><loc>https://www.w.com/blog/gas-analyst</loc></url>"
            "<url><loc>https://www.w.com/careers/analyst-gas-scheduling</loc></url></urlset>")
    monkeypatch.setattr(fetchers, "http", fake_http({"www.w.com/sitemap.xml": Resp(text=page)}, []))
    jobs = fetchers.fetch_list({"platform": "sitemap", "board": "www.w.com/sitemap.xml", "overrides": {"job_path": "/careers/"}})
    assert [(j.title, j.url) for j in jobs] == [("analyst gas scheduling", "https://www.w.com/careers/analyst-gas-scheduling")]


def test_builtin(monkeypatch):
    card = ('<div class="c" id="job-card-{i}" data-id="job-card"><a href="/company/x" data-id="company-title"><span>{co}</span></a>'
            '<h2><a href="/job/{slug}/{i}" data-id="job-card-title" class="t">{title}</a></h2>'
            '<i class="fa-regular fa-location-dot"></i></div> <div><span class="font-barlow text-gray-04">{loc}</span></div></div>')
    page1 = card.format(i=11, co="Realtor.com", slug="data-analyst", title="Data Analyst", loc="Austin, TX") + 'href="?page=2"'
    page2 = card.format(i=12, co="Heron &amp; Co", slug="bi-analyst", title="BI Analyst", loc="San Francisco, CA")
    calls = []
    pages = lambda kw: Resp(text=page2 if kw["params"].get("page") == 2 else page1)
    monkeypatch.setattr(fetchers, "http", fake_http({"builtin.com/jobs/data-analytics": pages}, calls))
    jobs = fetchers.fetch_list({"platform": "builtin", "board": "data-analytics"})
    assert [(j.id, j.title, j.location, j.company, j.url) for j in jobs] == [
        ("11", "Data Analyst", "Austin, TX", "Realtor.com", "https://builtin.com/job/data-analyst/11"),
        ("12", "BI Analyst", "San Francisco, CA", "Heron & Co", "https://builtin.com/job/bi-analyst/12")]
    assert calls[0][2]["params"]["daysSinceUpdated"] == 1


def test_builtin_many_locations(monkeypatch):
    card = ('<div class="c" id="job-card-5" data-id="job-card"><h2><a href="/job/a/5" data-id="job-card-title">Data Analyst</a></h2>'
            '<i class="fa-regular fa-location-dot fs-xs"></i></div> <div><span class="font-barlow text-gray-04 z-1" data-bs-title="'
            '&lt;div class=&#x27;text-truncate&#x27;&gt;Plano Oriente, Chihuahua, MEX&lt;/div&gt;&lt;div class=&#x27;text-truncate&#x27;&gt;Dallas, TX, USA&lt;/div&gt;&lt;div class=&#x27;text-truncate&#x27;&gt;Boston, MA, USA&lt;/div&gt;'
            '">2 Locations </span></div><i class="fa-sack-dollar"></i><span class="font-barlow text-gray-04">62K-82K Annually</span>')
    monkeypatch.setattr(fetchers, "http", fake_http({"builtin.com/jobs/data-analytics": Resp(text=card)}, []))
    jobs = fetchers.fetch_list({"platform": "builtin", "board": "data-analytics"})
    assert [j.location for j in jobs] == ["Dallas, TX, USA; Boston, MA, USA"]


def test_collabera(monkeypatch):
    card = ('<div class="card banking "><div class="card-body"><a href="https://www.collabera.com/job-description/?post={i}">'
            '<p class="card-text p-tertiary">Banking</p><h5 class="pt-2 pb-2">{title}</h5><div class="los">'
            '<p class="p-secondary">Contract:<span class="job-bold"> {loc}</span></p></div>')
    page1 = card.format(i=1, title="Data Analyst", loc="Dallas, Texas, US") + "&q=2'>2</a>"
    page2 = card.format(i=2, title="BI &amp; Reporting Analyst", loc="Remote, US")
    pages = lambda kw: Resp(text=page2 if (kw.get("params") or {}).get("q") == 2 else page1)
    calls = []
    monkeypatch.setattr(fetchers, "http", fake_http({"collabera.com/job-search/": pages}, calls))
    jobs = fetchers.fetch_list({"platform": "collabera", "board": ""})
    assert [(j.id, j.title, j.location) for j in jobs] == [
        ("1", "Data Analyst", "Dallas, Texas"), ("2", "BI & Reporting Analyst", "Remote")]
    page = ('<div class="card-body dots_point"><p>Build SQL reports.</p></div></div>'
            '<div class="col-md-5"><p>Apply Now</p></div>')
    monkeypatch.setattr(fetchers, "http", fake_http({"post=1": Resp(text=page)}, []))
    assert "Build SQL reports" in fetchers.fetch_detail({"platform": "collabera"}, jobs[0])
    assert "Apply Now" not in fetchers.fetch_detail({"platform": "collabera"}, jobs[0])


def test_wpjobs(monkeypatch):
    row = lambda i, t: {"id": i, "link": f"https://bhsg.com/jobs/job/{i}/", "title": {"rendered": t},
                        "meta": {"_job_location": "Dallas, Texas"}}
    page1 = [row(i, "Data Analyst") for i in range(100)]
    page2 = [row(100, "BI &#038; Reporting Analyst")]
    pages = lambda kw: Resp(page2 if kw["params"]["page"] == 2 else page1)
    calls = []
    monkeypatch.setattr(fetchers, "http", fake_http({"wp/v2/job-listings": pages}, calls))
    jobs = fetchers.fetch_list({"platform": "wpjobs", "board": "bhsg.com/jobs"})
    assert len(jobs) == 101 and len(calls) == 2 and calls[0][1].startswith("https://bhsg.com/jobs/")
    assert (jobs[-1].id, jobs[-1].title, jobs[-1].location) == ("100", "BI & Reporting Analyst", "Dallas, Texas")
    monkeypatch.setattr(fetchers, "http", fake_http({"job-listings/100": Resp({"content": {"rendered": "<p>Build SQL reports.</p>"}})}, []))
    assert "Build SQL reports" in fetchers.fetch_detail({"platform": "wpjobs", "board": "bhsg.com/jobs"}, jobs[-1])
    calls = []
    monkeypatch.setattr(fetchers, "http", fake_http({"wp/v2/job": lambda kw: Resp([row(1, "Data Analyst")])}, calls))
    fetchers.fetch_list({"platform": "wpjobs", "board": "hirewell.com", "overrides": {"wp_type": "job"}})
    monkeypatch.setattr(fetchers, "http", fake_http({"wp/v2/job": lambda kw: Resp([
        {"id": 7, "link": "l", "title": {"rendered": "Supply Chain Analyst"}, "slug": "supply-chain-analyst-fort-worth-tx", "meta": []}])}, []))
    assert fetchers.fetch_list({"platform": "wpjobs", "board": "staffmark.com", "overrides": {"wp_type": "job"}})[0].location == "Fort Worth, TX"
    assert calls[0][1] == "https://hirewell.com/wp-json/wp/v2/job"


def test_motion(monkeypatch):
    def page(total, start, ids):
        data = {"total": total, "start": start, "count": 20, "data": [
            {"id": i, "title": "Data Analyst", "url": f"https://motionrecruitment.com/tech-jobs/x/{i}",
             "address": {"city": "Dallas", "state": "Texas", "country": "United States"},
             "description": "<p>SQL \"and\" Tableau</p>"} for i in ids]}
        data["data"][-1]["description"] = "$1c"
        payload = '0:["$","div",null,{"dataSet":' + json.dumps(data) + '}]\n1b:T4,data1c:Ta,<p>R\u00e9</p>2:["x"]\n'
        return Resp(text=f"<script>self.__next_f.push([1,{json.dumps(payload)}])</script>")
    def pages(kw):
        s, start = kw["params"]["specialties"], kw["params"].get("start", 0)
        if s == "data-analyst":
            return page(21, start, range(20) if start == 0 else [20])
        return page(1, 0, [5])
    calls = []
    monkeypatch.setattr(fetchers, "http", fake_http({"motionrecruitment.com/tech-jobs": pages}, calls))
    jobs = fetchers.fetch_list({"platform": "motion", "board": ""})
    assert len(jobs) == 21 and len(calls) == 4
    assert (jobs[-1].id, jobs[-1].location) == ("20", "Dallas, Texas")
    assert fetchers.fetch_detail({"platform": "motion"}, jobs[0]) == '<p>SQL "and" Tableau</p>'
    assert fetchers.fetch_detail({"platform": "motion"}, jobs[-1]) == "<p>R\u00e9</p>"


def test_cybercoders(monkeypatch):
    row = lambda i: {"Id": str(i), "JobTitleThirdParty": "Data Analyst", "JobURL": f"data-analyst-job-{i}",
                     "City": ["Austin", "Dallas"], "StateCode": ["TX", "TX"]}
    pages = lambda kw: Resp({"numFound": 150, "jobs": [row(i) for i in (range(100) if kw["params"]["page"] == 1 else range(100, 150))]})
    calls = []
    monkeypatch.setattr(fetchers, "http", fake_http({"ccv5-jobs/search": pages}, calls))
    jobs = fetchers.fetch_list({"platform": "cybercoders", "board": ""})
    assert len(jobs) == 150 and len(calls) == 2 and calls[0][2]["params"]["sortType"] == "date"
    assert (jobs[0].location, jobs[0].url) == ("Austin, TX; Dallas, TX", "https://www.cybercoders.com/data-analyst-job-0")
    monkeypatch.setattr(fetchers, "http", fake_http({"ccv5-jobs/details": Resp({"description": "<p>SQL</p>"})}, []))
    assert fetchers.fetch_detail({"platform": "cybercoders"}, jobs[0]) == "<p>SQL</p>"


def test_judge(monkeypatch):
    hit = lambda i: {"jobOrderId": i, "title": "Data Analyst ", "location": "Dallas, TX", "description": "<p>SQL</p>"}
    def pages(kw):
        n = kw["json"]["payload"]["page"]
        return Resp(json.dumps({"total": 25, "size": 20, "hits": [hit(i) for i in (range(20) if n == 0 else range(20, 25))]}))
    calls = []
    monkeypatch.setattr(fetchers, "http", fake_http({"jdg_get_jobs": pages}, calls))
    jobs = fetchers.fetch_list({"platform": "judge", "board": ""})
    assert len(jobs) == 25 and len(calls) == 2
    assert calls[0][2]["json"]["payload"]["categories"] == ["InformationTechnology", "Distribution"]
    assert (jobs[0].title, jobs[0].url) == ("Data Analyst", "https://www.judge.com/jobs/details/0/")
    assert fetchers.fetch_detail({"platform": "judge"}, jobs[0]) == "<p>SQL</p>"


def test_jobdiva(monkeypatch):
    feed = ('<?xml version="1.0" encoding="UTF-8" standalone="yes" ?><outertag><jobs>'
            '<job><jobdivaid>29778941</jobdivaid><portal_url><![CDATA[https://www1.jobdiva.com/x?id=29778941]]></portal_url>'
            '<title><![CDATA[Data Analyst &amp; BI]]></title><location>NY - New York</location><division>R&D &nbsp;</division>'
            '<jobdescription><![CDATA[<p>SQL</p>]]></jobdescription></job>'
            '<job><jobdivaid>2</jobdivaid><portal_url><![CDATA[u]]></portal_url><title><![CDATA[Analyst]]></title>'
            '<location>Remote</location><jobdescription><![CDATA[]]></jobdescription></job></jobs></outertag>')
    calls = []
    monkeypatch.setattr(fetchers, "http", fake_http({"getportaljobs.jsp": Resp(text=feed)}, calls))
    jobs = fetchers.fetch_list({"platform": "jobdiva", "board": "abc"})
    assert calls[0][2]["params"]["a"] == "abc"
    assert [(j.id, j.title, j.location) for j in jobs] == [("29778941", "Data Analyst & BI", "New York, NY"), ("2", "Analyst", "Remote")]
    assert jobs[0].url == "https://www1.jobdiva.com/x?id=29778941"
    assert fetchers.fetch_detail({"platform": "jobdiva"}, jobs[0]) == "<p>SQL</p>"


def test_snaphop_zip_slug(monkeypatch):
    u = "https://www.x.com/jobs/job/data-reporting-analyst-boston-ma-02115-33654742/00000000-0000-11f1-0000-000000000000"
    monkeypatch.setattr(fetchers, "http", fake_http({
        "/sitemap.xml": Resp(text="<sitemapindex><sitemap><loc>https://www.x.com/jobs/job_sitemap_0_100.xml</loc></sitemap></sitemapindex>"),
        "job_sitemap_0_100.xml": Resp(text=f"<urlset><url><loc>{u}</loc></url></urlset>"),
    }, []))
    jobs = fetchers.fetch_list({"platform": "snaphop", "board": "mondo.gosnaphop.com"})
    assert [(j.title, j.location) for j in jobs] == [("Data Reporting Analyst Boston", "MA")]


def test_catsone(monkeypatch):
    row = ('<a class="table-row" href="/careers/5543/jobs/16882856-Reporting-Analyst-onsite" data-discover="true">'
           '<div class="data-cell title-cell">Reporting Analyst (onsite) &amp; BI</div><div class="data-cell" data-label="Category"></div>'
           '<div class="data-cell" data-label="Location">Oklahoma City, OK</div></a>')
    calls = []
    monkeypatch.setattr(fetchers, "http", fake_http({"/careers/5543": Resp(text=row)}, calls))
    jobs = fetchers.fetch_list({"platform": "catsone", "board": "x.catsone.com/careers/5543"})
    assert [(j.id, j.title, j.location) for j in jobs] == [("16882856", "Reporting Analyst (onsite) & BI", "Oklahoma City, OK")]
    assert jobs[0].url == "https://x.catsone.com/careers/5543/jobs/16882856-Reporting-Analyst-onsite"
    page = '<div class="job-description"><p>SQL and Power BI</p></div><a class="btn" href="/apply">Apply</a><div class="similar-jobs-container">Data Analyst</div>'
    monkeypatch.setattr(fetchers, "http", fake_http({"/jobs/16882856": Resp(text=page)}, []))
    text = fetchers.fetch_detail({"platform": "catsone"}, jobs[0])
    assert "Power BI" in text and "Apply" not in text


def test_calance(monkeypatch):
    row = ('<tr valign="top"><td nowrap><font face="Calibri"><a href="/bcsijobs.nsf/6b/1c?OpenDocument">'
           '<a href=/bcsijobs.nsf/o/45332?OpenDocument&s=web>Data Analyst &amp; BI</a></a></font></td>'
           '<td nowrap><font face="Calibri">12/10/2026</font></td><td></td><td nowrap><font face="Calibri">Data</font></td>'
           '<td nowrap><font face="Calibri">Tullahoma , TN</font></td></tr>')
    monkeypatch.setattr(fetchers, "http", fake_http({"view-byTitle": Resp(text=f"<table>{row}</table>")}, []))
    jobs = fetchers.fetch_list({"platform": "calance", "board": ""})
    assert [(j.id, j.title, j.location) for j in jobs] == [("45332", "Data Analyst & BI", "Tullahoma, TN")]
    page = "<a>For Employeers</a><td>Job Title</td><td>Data Analyst</td><p>SQL reports</p>"
    monkeypatch.setattr(fetchers, "http", fake_http({"/o/45332": Resp(text=page)}, []))
    text = fetchers.fetch_detail({"platform": "calance"}, jobs[0])
    assert "SQL reports" in text and "Employeers" not in text


def test_solomonpage(monkeypatch):
    rows = [{"id": 1, "title": "Data Analyst", "metro": "Dallas, TX", "location": "Texas", "description": "<p>SQL</p>"},
            {"id": 2, "title": "Analyst", "location": "New York", "description": ""}]
    monkeypatch.setattr(fetchers, "http", fake_http({"opportunities.solomonpage.com/api/jobs": Resp(rows)}, []))
    jobs = fetchers.fetch_list({"platform": "solomonpage", "board": ""})
    assert [(j.id, j.location, j.url) for j in jobs] == [("1", "Dallas, TX", "https://opportunities.solomonpage.com/job/1"),
                                                       ("2", "New York", "https://opportunities.solomonpage.com/job/2")]
    assert fetchers.fetch_detail({"platform": "solomonpage"}, jobs[0]) == "<p>SQL</p>"


def test_wpjb(monkeypatch):
    row = ('<a href="https://x.com/job/data-analyst-61626086/" class="wpjb-job_title wpjb-title">Data Analyst &amp; BI</a>'
           '<span class="wpjb-glyphs wpjb-icon-location">Charlotte, North Carolina</span>')
    pages = lambda kw: Resp(text=row)
    calls = []
    monkeypatch.setattr(fetchers, "http", fake_http({"/jobs/page/2/": Resp(text="<p>none</p>"), "/jobs/": pages}, calls))
    jobs = fetchers.fetch_list({"platform": "wpjb", "board": "x.com/jobs"})
    assert [(j.id, j.title, j.location) for j in jobs] == [("61626086", "Data Analyst & BI", "Charlotte, North Carolina")]
    assert len(calls) == 2
    page = '<script type="application/ld+json">{"@type": "JobPosting", "description": "<p>SQL<\\/p>"}</script>'
    monkeypatch.setattr(fetchers, "http", fake_http({"data-analyst-61626086": Resp(text=page)}, []))
    assert fetchers.fetch_detail({"platform": "wpjb"}, jobs[0]) == "<p>SQL</p>"


def test_s3(monkeypatch):
    data = ('[{"id":"249017","slug":"business-analyst-249017","title":"Business Analyst &amp; BI","summary":"x",'
            '"city":"McLean","state":"Virginia","countryName":"United States","postedAt":"2026-12-17"}]')
    page = f"<script>self.__next_f.push([1,{json.dumps('5:' + data)}])</script>"
    resp = Resp(text=page)
    resp.content = page.encode()
    monkeypatch.setattr(fetchers, "http", fake_http({"strategicstaff.com/careers/jobs/": resp}, []))
    jobs = fetchers.fetch_list({"platform": "s3", "board": ""})
    assert [(j.id, j.title, j.location, j.url) for j in jobs] == [
        ("249017", "Business Analyst & BI", "McLean, Virginia, United States", "https://strategicstaff.com/careers/job/business-analyst-249017/")]


def test_wpjobs_us_only(monkeypatch):
    rows = [{"id": i, "link": "l", "title": {"rendered": "Data Analyst"}, "meta": {"_job_location": w}}
            for i, w in enumerate(["Dallas, Texas", "New York", "Bath, Somerset", "Dallas, Moray", "London"])]
    monkeypatch.setattr(fetchers, "http", fake_http({"wp/v2/job-listings": Resp(rows)}, []))
    jobs = fetchers.fetch_list({"platform": "wpjobs", "board": "x.com", "overrides": {"us_only": True}})
    assert [j.location for j in jobs] == ["Dallas, Texas", "New York"]


def test_sitemap_jb_links(monkeypatch):
    xml = ("<urlset><url><loc>https://jobs.x.com/jb/Data-Analyst-Jobs-in-Orlando-Florida/14426848</loc>"
           "<lastmod>2026-12-21</lastmod></url></urlset>")
    monkeypatch.setattr(fetchers, "http", fake_http({"sitemap.xml": Resp(text=xml)}, []))
    jobs = fetchers.fetch_list({"platform": "sitemap", "board": "jobs.x.com/sitemap.xml", "overrides": {"place_after": "-Jobs-in-"}})
    assert [j.title for j in jobs] == ["Data Analyst"]


def test_vaco(monkeypatch):
    row = lambda i: {"Id": f"a{i}", "Name": "x", "bpats__Job_Title__c": "Data Analyst", "Address__City__s": "Dallas",
                     "Address__StateCode__s": "TX", "Address__CountryCode__s": "US"}

    def reply(kw):
        call = kw["json"]
        if call["method"] == "getIndividualJob":
            return Resp({"returnValue": {"bpats__Job_Description__c": "<p>SQL</p>"}})
        n = json.loads(call["params"]["filterDataString"])["pageNumber"]
        rows = [row(i) for i in range(100)] if n == 1 else [row(100)]
        return Resp({"returnValue": {"jobs": rows, "urlSlugs": {"a100": "312-data-analyst"}}})
    monkeypatch.setattr(fetchers, "http", fake_http({"apex/execute": reply}, []))
    jobs = fetchers.fetch_list({"platform": "vaco", "board": ""})
    assert len(jobs) == 101
    assert (jobs[-1].location, jobs[-1].url) == ("Dallas, TX, US", "https://jobs.vaco.com/job/312-data-analyst")
    assert fetchers.fetch_detail({"platform": "vaco"}, jobs[0]) == "<p>SQL</p>"


def test_burtch(monkeypatch):
    page = '%22fwuid%22%3A%22B1%22%2C%22APPLICATION%40markup%3A%2F%2Fsiteforce%3AcommunityApp%22%3A%22L1%22'
    job = {"Id": "a1", "Name": "Client - Data Analyst", "bpats__Job_Title__c": "Data Analyst", "Address__City__s": "Remote",
           "Address__CountryCode__s": "US", "bpats__Job_Description__c": "<p>SQL</p>"}
    seen = {}

    def reply(kw):
        seen.update(json.loads(kw["data"]["aura.context"]))
        return Resp({"actions": [{"returnValue": {"returnValue": {"jobDetails": [{"jobDetails": job}]}}}]})
    monkeypatch.setattr(fetchers, "http", fake_http({"sfsites/aura": reply, "s/job-board": Resp(text=page)}, []))
    jobs = fetchers.fetch_list({"platform": "burtch", "board": ""})
    assert (jobs[0].title, jobs[0].location) == ("Data Analyst", "Remote, US")
    assert seen["fwuid"] == "B1" and list(seen["loaded"].values()) == ["L1"]
    assert fetchers.fetch_detail({"platform": "burtch"}, jobs[0]) == "<p>SQL</p>"


def test_sga(monkeypatch):
    rows = {"top_results": [{"reference": "26-1", "title": "Data Analyst", "city": "Dallas", "state": "TX"}]}
    detail = Resp({"description": "Guidance \\& Assistance\n * **3+ years** of SQL"})
    monkeypatch.setattr(fetchers, "http", fake_http({"recent-open-roles": Resp(rows), "role/26-1": detail}, []))
    jobs = fetchers.fetch_list({"platform": "sga", "board": ""})
    assert (jobs[0].location, jobs[0].url) == ("Dallas, TX", "https://www.sgainc.com/job-search/26-1")
    assert fetchers.fetch_detail({"platform": "sga"}, jobs[0]) == "Guidance &amp; Assistance<br>- 3+ years of SQL"


def test_sitemap_akkodis_links(monkeypatch):
    xml = "<urlset><url>\n<lastmod>2026-12-02</lastmod>\n<loc>https://www.x.com/en-us/careers/jobs/senior-data-analyst-oaks/us_en_6_971574_1654600</loc></url></urlset>"
    monkeypatch.setattr(fetchers, "http", fake_http({"us.xml": Resp(text=xml)}, []))
    assert [j.title for j in fetchers.fetch_list({"platform": "sitemap", "board": "www.x.com/us.xml"})] == ["senior data analyst oaks"]


def test_adp(monkeypatch):
    def row(i):
        return {"itemID": f"{i}_1", "requisitionTitle": "Data Analyst ", "postDate": f"2026-12-{i + 1:02}T00:00:00",
                "requisitionLocations": [{"nameCode": {"shortName": " Houston, TX, US"}}],
                "customFieldGroup": {"stringFields": [{"nameCode": {"codeValue": "ExternalJobID"}, "stringValue": f"60{i}"}]}}

    def reply(kw):
        rows = [row(i) for i in range(21)][kw["params"]["$skip"]:][:20]
        return Resp({"jobRequisitions": rows, "meta": {"totalNumber": 21}})
    monkeypatch.setattr(fetchers, "http", fake_http({"job-requisitions/20_1": Resp({"requisitionDescription": "<p>SQL</p>"}),
                                                     "job-requisitions": reply}, []))
    c = {"platform": "adp", "board": "abc"}
    jobs = fetchers.fetch_list(c)
    assert len(jobs) == 21
    assert (jobs[0].title, jobs[0].location) == ("Data Analyst", "Houston, TX, US")
    assert jobs[0].url.endswith("?cid=abc&ccId=19000101_000001&lang=en_US&jobId=6020")
    assert fetchers.fetch_detail(c, jobs[0]) == "<p>SQL</p>"


def test_paylocity_feed(monkeypatch):
    feed = {"jobs": [{"jobId": 5, "title": "Data Analyst", "publishedDate": "2026-12-15T15:08:41Z",
                      "jobLocation": {"name": "HQ", "city": "Houston", "state": "TX"}}]}
    monkeypatch.setattr(fetchers, "http", fake_http({"feed/jobs/abc": Resp(feed)}, []))
    j = fetchers.fetch_list({"platform": "paylocity", "board": "abc"})[0]
    assert (j.id, j.location, j.url[-10:]) == ("5", "Houston, TX", "/Details/5")


def test_eog(monkeypatch):
    row = ('<a class="coloredlink bold"  href="jobdetails.asp?jo_num=12&apply=yes&">Risk Analyst</a>\n'
           '<div class="col-md-12 thinrow " >\n Houston, TX\n </div>')
    detail = '"title" : "Risk Analyst", "description" : "Uses \\"SQL\\"\n daily", "x": 1'
    monkeypatch.setattr(fetchers, "http", fake_http({"jobsearch": Resp(text=row), "jo_num=12": Resp(text=detail)}, []))
    c = {"platform": "eog", "board": "careers.eogresources.com"}
    j = fetchers.fetch_list(c)[0]
    assert (j.id, j.title, j.location) == ("12", "Risk Analyst", "Houston, TX")
    assert fetchers.fetch_detail(c, j) == 'Uses "SQL"\n daily'


def test_applicantstack(monkeypatch):
    row = '<td class=""><a href="https://x.applicantstack.com/x/detail/a2">Sales &amp; Data Intern</a></td><td class="">Norman, OK</td>'
    monkeypatch.setattr(fetchers, "http", fake_http({"x/openings": Resp(text=row)}, []))
    j = fetchers.fetch_list({"platform": "applicantstack", "board": "x"})[0]
    assert (j.id, j.title, j.location) == ("a2", "Sales & Data Intern", "Norman, OK")


def test_posting_places_can_be_a_list():
    at = lambda city, region, country: {"address": {"addressLocality": city, "addressRegion": region, "addressCountry": country}}
    assert fetchers._ld_place([at("Noida", "Uttar Pradesh", "India")]) == "Noida, Uttar Pradesh, India"
    assert fetchers._ld_place([at("Torrance", "California", "United States"), at("", "", "Remote")]) == "Torrance, California; Remote"
    assert fetchers._ld_place(at("Noida", "UP", "IN")) == "Noida, UP, India"
    assert fetchers._ld_place(at("Gary", "IN", "IN")) == "Gary, IN"
    assert fetchers._ld_place(None) == ""


def test_successfactors_feed_place():
    item = lambda *p: "".join(f"<filter1>\n<label>{k}</label>\n<value>{v}</value>\n</filter1>" for k, v in p)
    assert fetchers._sf_place(item(("Country", "United States"), ("State/Province", "Florida"), ("City", "Juno Beach"))) == "Juno Beach, Florida, United States"
    assert fetchers._sf_place(item(("Job Posting State/Province", "New Jersey (NJ)"), ("Job Posting City", "Plainsboro"))) == "Plainsboro, New Jersey"
    assert fetchers._sf_place(item(("City", "Lebanon"), ("State", "PA"))) == "Lebanon, PA, United States"
    assert fetchers._sf_place(item(("Country", "India"), ("Job Location State", "Telangana"))) == "Telangana, India"
    assert fetchers._sf_place(item(("Job Location", "San Ramon|Danville"), ("Multi-State", "x"), ("Job Function", "IT"))) == "San Ramon"
    assert fetchers._sf_place(item(("Job Location", "Dublin")), "California") == "Dublin, California"
    assert fetchers._sf_place("") == ""


def test_place_in_page_tags():
    tag = lambda **p: "".join(f'<meta itemprop="{k}" content="{v}">' for k, v in p.items())
    assert fetchers._meta_place(tag(addressLocality="Ft.Wayne", addressRegion="IN", addressCountry="US")) == "Ft.Wayne, IN, United States"
    assert fetchers._meta_place(tag(addressLocality="Oakville", addressRegion="ON", addressCountry="CA")) == "Oakville, ON (CA)"
    assert fetchers._meta_place(tag(streetAddress="Curitiba, BR")) == "Curitiba (BR)"
    assert fetchers._meta_place(tag(streetAddress="Houston, TX, US, 77056")) == "Houston, TX, United States"
    assert fetchers._meta_place("") == ""


def test_workday_names_the_places_behind_a_count(monkeypatch):
    info = {"location": "Houston, TX", "additionalLocations": ["Pearland, TX"], "country": {"descriptor": "United States of America"}}
    monkeypatch.setattr(fetchers, "http", lambda *a, **k: Resp({"jobPostingInfo": info}))
    monkeypatch.setattr(fetchers, "_workday_base", lambda c: ("", ""))
    for listed, want in (("2 Locations", "Houston, TX; Pearland, TX"), ("Houston Office", "Houston Office")):
        job = Job("/x", "GIS Analyst", listed, "u")
        fetchers._workday_detail({}, job)
        assert job.location == want


def test_pay_kept_outside_the_description():
    item = {"baseSalary": {"currency": "USD", "value": {"minValue": 100000, "maxValue": 150000, "unitText": "YEAR"}}}
    assert fetchers._ld_pay(item) == "<p>Pay: $100,000 - $150,000 per year</p>"
    assert fetchers._pay_line(37.5, 47, "per-hour-wage") == "<p>Pay: $37.50 - $47 per hour</p>"
    assert fetchers._ld_pay({"baseSalary": {"currency": "CAD", "value": 5}}) == "" and fetchers._pay_line(0, 0) == "" and fetchers._pay_line("DOE", None) == ""
    job = fetchers.Job("1", "Analyst", "", "", {"descriptionHtml": "<p>Hi</p>", "compensation": {"scrapeableCompensationSalarySummary": "$80K - $95K"}})
    assert fetchers._ashby_detail({}, job) == "<p>Pay: $80K - $95K</p><p>Hi</p>"


def test_dead_site_is_not_retried(monkeypatch):
    calls = []

    def down(*a, **k):
        calls.append(k["timeout"])
        raise fetchers.requests.ConnectTimeout()
    monkeypatch.setattr(fetchers.requests, "request", down)
    with pytest.raises(fetchers.requests.ConnectTimeout):
        fetchers.http("GET", "https://x")
    assert calls == [(10, 20)]


def test_apply_link_failures_are_tried_again_but_closed_jobs_are_not(monkeypatch):
    import pytest
    import requests

    def answer(status):
        def http(*a, **kw):
            r = requests.Response()
            r.status_code = status
            raise requests.HTTPError(response=r)
        return http
    url = "https://acme.wd1.myworkdayjobs.com/Ext/job/Austin/Data-Analyst_R1"
    monkeypatch.setattr(fetchers, "http", answer(404))
    assert fetchers.from_apply_link(url) == ""
    monkeypatch.setattr(fetchers, "http", answer(429))
    with pytest.raises(requests.HTTPError):
        fetchers.from_apply_link(url)


def test_sitemap_titles_skip_posting_codes(monkeypatch):
    urls = ["https://x.com/data-analyst/job/P25-336093-3",
            "https://x.com/jobs/view/Reporting-Analyst/Littleton-CO-US/" + "c4" * 28 + "/"]
    page = "".join(f"<url><loc>{u}</loc></url>" for u in urls)
    monkeypatch.setattr(fetchers, "http", lambda *a, **k: type("R", (), {"text": page}))
    for own, want in ((None, "data analyst"), ("/jobs/view/", "Reporting Analyst")):
        c = {"platform": "sitemap", "board": "x.com/sitemap.xml", "overrides": {"job_path": own} if own else {}}
        assert [j.title for j in fetchers.fetch_list(c)] == [want]


def test_province_means_canada():
    place = {"address": {"addressLocality": "Saint-Laurent", "addressRegion": "QC", "addressCountry": "CA"}}
    assert fetchers._ld_place(place) == "Saint-Laurent, QC, Canada"


def test_sitemap_keeps_lowercase_job_numbers(monkeypatch):
    page = "<url><loc>https://x.com/opportunity/data-analyst-ii-349076</loc></url>"
    monkeypatch.setattr(fetchers, "http", lambda *a, **k: type("R", (), {"text": page}))
    c = {"platform": "sitemap", "board": "x.com/s.xml", "overrides": {"job_path": "/opportunity/"}}
    assert len(fetchers.fetch_list(c)) == 1


def test_telecommute_posting_reads_remote(monkeypatch):
    page = ('<script type="application/ld+json">{"@type":"JobPosting","title":"Client Analyst","description":"<p>Excel</p>",'
            '"jobLocationType":"TELECOMMUTE"}</script>')
    monkeypatch.setattr(fetchers, "http", fake_http({"/job/": Resp(text=page)}, []))
    j = Job("1", "Client Analyst", "US", "https://builtin.com/job/client-analyst/1")
    fetchers.fetch_detail({"platform": "builtin"}, j)
    assert j.location == "Remote (US)"


def test_wpjobs_keeps_post_date_and_contract_type(monkeypatch):
    row = {"id": 5, "link": "l", "title": {"rendered": "Data Analyst"}, "meta": {"_job_location": "Carmel, Indiana"},
           "date_gmt": "2026-12-11T20:27:00", "class_list": ["job_listing", "job-type-temporary-contract"]}
    monkeypatch.setattr(fetchers, "http", fake_http({"wp/v2/job-listings": lambda kw: Resp([row])}, []))
    job = fetchers.fetch_list({"platform": "wpjobs", "board": "bhsg.com/jobs"})[0]
    assert job.raw["postDate"] == "2026-12-11T20:27:00+00:00"
    monkeypatch.setattr(fetchers, "http", fake_http({"job-listings/5": Resp({"content": {"rendered": "<p>SQL</p>"}})}, []))
    assert flt.contract(job.title, fetchers.fetch_detail({"platform": "wpjobs", "board": "bhsg.com/jobs"}, job))
