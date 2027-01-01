import html
import json
import re
import time
from dataclasses import dataclass, field
from urllib.parse import unquote

import requests
from threading import Lock

DEJOBS_TURN = Lock()
GETRO_TURN = Lock()

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"


@dataclass
class Job:
    id: str
    title: str
    location: str
    url: str
    raw: dict = field(default_factory=dict, repr=False)
    # set on vc portfolio boards, where one board lists many startups
    company: str = ""


def http(method, url, **kw):
    headers = {"User-Agent": UA, "Accept": "application/json", **kw.pop("headers", {})}
    timeout = kw.pop("timeout", 20)
    for attempt in (1, 2):
        try:
            r = (kw.get("session") or requests).request(method, url, headers=headers, timeout=(10, timeout),
                                                       **{k: v for k, v in kw.items() if k != "session"})
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            # a site that does not answer at all is tried again next run
            if attempt == 2 or isinstance(e, requests.ConnectTimeout):
                raise
            wait = 3
            if getattr(e.response, "status_code", None) == 429:
                # rate limited, wait as long as the site asks, within reason
                retry_after = e.response.headers.get("Retry-After", "")
                wait = min(int(retry_after), 20) if retry_after.isdigit() else 15
            time.sleep(wait)


def _greenhouse_list(c):
    data = http("GET", f"https://boards-api.greenhouse.io/v1/boards/{c['board']}/jobs").json()
    return [Job(str(j["id"]), j["title"], (j.get("location") or {}).get("name", ""), j["absolute_url"], j)
            for j in data["jobs"]]


def _greenhouse_detail(c, job):
    data = http("GET", f"https://boards-api.greenhouse.io/v1/boards/{c['board']}/jobs/{job.id}").json()
    return html.unescape(data.get("content") or "")


def _lever_list(c):
    data = http("GET", f"https://api.lever.co/v0/postings/{c['board']}?mode=json").json()
    return [Job(j["id"], j["text"], (j.get("categories") or {}).get("location") or "", j["hostedUrl"], j)
            for j in data]


def _pay_line(low, high, unit=""):
    """Pay kept in its own field, as a line the description can start with."""
    try:
        sums = [f"${float(x):,.2f}".replace(".00", "") for x in dict.fromkeys((low, high)) if x and float(x) >= 7]
    except (TypeError, ValueError):
        return ""
    if not sums:
        return ""
    kind = next((k for k in ("hour", "week", "month", "day") if k in str(unit).lower()), "hour" if float(high or low) < 1000 else "year")
    return f"<p>Pay: {' - '.join(sums)} per {kind}</p>"


def _ld_pay(item):
    base = item.get("baseSalary")
    base = base[0] if isinstance(base, list) and base else base
    if not isinstance(base, dict) or (base.get("currency") or "USD") != "USD":
        return ""
    v = base.get("value")
    if not isinstance(v, dict):
        v = {**base, "value": v}
    return _pay_line(v.get("minValue") or v.get("value"), v.get("maxValue") or v.get("value"), v.get("unitText") or "")


def _lever_detail(c, job):
    j = job.raw
    pay = j.get("salaryRange") or {}
    parts = [_pay_line(pay.get("min"), pay.get("max"), pay.get("interval")) if pay.get("currency") == "USD" else "", j.get("description") or ""]
    for section in j.get("lists") or []:
        parts.append(f"<h3>{section.get('text', '')}</h3><ul>{section.get('content', '')}</ul>")
    parts.append(j.get("additional") or "")
    return "".join(parts)


def _ashby_list(c):
    data = http("GET", f"https://api.ashbyhq.com/posting-api/job-board/{c['board']}?includeCompensation=true").json()
    return [Job(j["id"], j["title"], j.get("location") or "", j["jobUrl"], j) for j in data["jobs"]]


def _ashby_detail(c, job):
    pay = (job.raw.get("compensation") or {}).get("scrapeableCompensationSalarySummary")
    return (f"<p>Pay: {pay}</p>" if pay else "") + (job.raw.get("descriptionHtml") or "")


def _cap(c):
    return c.get("newest") or float("inf")


def _terms(c):
    o = c.get("overrides") or {}
    return o.get("search_texts") or [o.get("search_text", "")]


def _workday_base(c):
    host, tenant = c["board"].split("/", 1)
    return host, f"https://{host}/wday/cxs/{tenant}/{c['site']}"


def _workday_peek(c):
    # new jobs land on the first page, so one request tells whether anything changed
    _, base = _workday_base(c)
    o = c.get("overrides") or {}
    return [p["externalPath"] for term in _terms(c)
            for p in http("POST", f"{base}/jobs", json={"appliedFacets": o.get("workday_facets", {}), "limit": 20, "offset": 0,
                                                        "searchText": term}).json().get("jobPostings") or []
            if p.get("externalPath")]


def _workday_list(c):
    host, base = _workday_base(c)
    o = c.get("overrides") or {}
    jobs = {}
    # wd12.myworkdaysite.com boards put the tenant in the job page path
    page = f"recruiting/{c['board'].split('/', 1)[1]}/" if "myworkdaysite" in host else ""
    # huge boards get searched on workday's side, one term at a time
    for term in _terms(c):
        offset, total = 0, 0
        while True:
            data = http("POST", f"{base}/jobs", json={
                "appliedFacets": o.get("workday_facets", {}), "limit": 20, "offset": offset,
                "searchText": term}).json()
            posts = data.get("jobPostings") or []
            # workday only reports total on the first page
            total = data.get("total") or total
            # workday sometimes sends blank placeholder postings
            for p in posts:
                if p.get("externalPath"):
                    jobs[p["externalPath"]] = Job(p["externalPath"], p.get("title", ""), p.get("locationsText", ""),
                                                  f"https://{host}/{page}{c['site']}{p['externalPath']}", p)
            offset += 20
            if not posts or offset >= total or len(jobs) >= _cap(c):
                break
    return list(jobs.values())


def _workday_detail(c, job):
    _, base = _workday_base(c)
    data = http("GET", f"{base}{job.id}").json()
    info = data.get("jobPostingInfo") or {}
    # the list often says "2 Locations" or nothing; the posting names the country
    country = (info.get("country") or {}).get("descriptor") or ""
    places = "; ".join(p for p in [info.get("location") or ""] + (info.get("additionalLocations") or []) if p)
    if country and country != "United States of America":
        job.location = f"{places}, {country}"
    elif places and re.fullmatch(r"(\d+ Locations)?", job.location.strip()):
        job.location = places
    return info.get("jobDescription") or ""


UKG_SEARCH = {
    "opportunitySearch": {
        "Top": 50, "Skip": 0, "QueryString": "",
        "OrderBy": [{"Value": "postedDateDesc", "PropertyName": "PostedDate", "Ascending": False}],
        "Filters": [{"t": "TermsSearchFilterDto", "fieldName": n, "extra": None, "values": []} for n in (4, 5, 6)],
    },
    "matchCriteria": {"PreferredJobs": [], "Educations": [], "LicenseAndCertifications": [], "Skills": [],
                      "hasNoLicenses": False, "SkippedSkills": []},
}


def _ukg_location(o):
    places = []
    for loc in o.get("Locations") or []:
        a = loc.get("Address") or {}
        country = a.get("Country") or {}
        parts = [a.get("City"), (a.get("State") or {}).get("Code"),
                 country.get("Name") if isinstance(country, dict) else country]
        places.append(", ".join(p for p in parts if p) or loc.get("LocalizedDescription") or "")
    return "; ".join(places)


def _ukg_list(c):
    base = "https://" + c["board"].strip("/")
    jobs = {}
    for term in _terms(c):
        skip = 0
        while True:
            body = {**UKG_SEARCH, "opportunitySearch": {**UKG_SEARCH["opportunitySearch"], "Skip": skip,
                                                        "QueryString": term}}
            data = http("POST", f"{base}/JobBoardView/LoadSearchResults", json=body).json()
            ops = data.get("opportunities") or []
            for o in ops:
                jobs[o["Id"]] = Job(o["Id"], o["Title"], _ukg_location(o),
                                    f"{base}/OpportunityDetail?opportunityId={o['Id']}", o)
            skip += 50
            if not ops or skip >= data.get("totalCount", 0) or len(jobs) >= _cap(c):
                break
    return list(jobs.values())


def _ukg_detail(c, job):
    page = http("GET", job.url, headers={"Accept": "text/html"}).text
    m = re.search(r'"Description":("(?:[^"\\]|\\.)*")', page)
    return json.loads(m.group(1)) if m else ""


def _workable_list(c):
    url = f"https://apply.workable.com/api/v3/accounts/{c['board']}/jobs"
    body = {"query": "", "location": [], "department": [], "worktype": [], "remote": []}
    jobs = []
    for _ in range(50):
        data = http("POST", url, json=body).json()
        for j in data.get("results") or []:
            loc = j.get("location") or {}
            where = ", ".join(p for p in (loc.get("city"), loc.get("region"), loc.get("country")) if p)
            jobs.append(Job(j["shortcode"], j["title"], where,
                            f"https://apply.workable.com/{c['board']}/j/{j['shortcode']}/", j))
        if not data.get("nextPage"):
            break
        body = {**body, "token": data["nextPage"]}
    return jobs


def _workable_detail(c, job):
    data = http("GET", f"https://apply.workable.com/api/v2/accounts/{c['board']}/jobs/{job.id}").json()
    return "".join(data.get(k) or "" for k in ("description", "requirements", "benefits"))


def _oracle_base(c):
    host, site = c["board"].split("/", 1)
    return host, site, f"https://{host}/hcmRestApi/resources/latest"


def _oracle_list(c):
    host, site, api = _oracle_base(c)
    jobs = {}
    for term in _terms(c):
        keyword = f',keyword="{term}"' if term else ""
        offset = 0
        while True:
            data = http("GET", f"{api}/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations"
                               f"&finder=findReqs;siteNumber={site}{keyword},limit=25,offset={offset},"
                               f"sortBy=POSTING_DATES_DESC").json()
            item = (data.get("items") or [{}])[0]
            reqs = item.get("requisitionList") or []
            for r in reqs:
                places = [r.get("PrimaryLocation")] + [s.get("Name") for s in r.get("secondaryLocations") or []]
                jobs[str(r["Id"])] = Job(str(r["Id"]), r["Title"], "; ".join(p for p in places if p),
                                         f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{r['Id']}", r)
            offset += 25
            if not reqs or offset >= (item.get("TotalJobsCount") or 0) or len(jobs) >= _cap(c):
                break
    return list(jobs.values())


def _oracle_detail(c, job):
    _, site, api = _oracle_base(c)
    data = http("GET", f'{api}/recruitingCEJobRequisitionDetails?expand=all&onlyData=true'
                       f'&finder=ById;Id="{job.id}",siteNumber={site}').json()
    d = (data.get("items") or [{}])[0]
    return "".join(d.get(k) or "" for k in ("ExternalDescriptionStr", "ExternalResponsibilitiesStr",
                                            "ExternalQualificationsStr"))


def _smartrecruiters_list(c):
    api = f"https://api.smartrecruiters.com/v1/companies/{c['board']}/postings"
    jobs, offset = [], 0
    while True:
        data = http("GET", f"{api}?limit=100&offset={offset}").json()
        posts = data.get("content") or []
        jobs += [Job(p["id"], p["name"], (p.get("location") or {}).get("fullLocation", ""),
                     f"https://jobs.smartrecruiters.com/{c['board']}/{p['id']}", p) for p in posts]
        offset += 100
        if not posts or offset >= data.get("totalFound", 0) or len(jobs) >= _cap(c):
            return jobs


def _smartrecruiters_detail(c, job):
    data = http("GET", f"https://api.smartrecruiters.com/v1/companies/{c['board']}/postings/{job.id}").json()
    sections = (data.get("jobAd") or {}).get("sections") or {}
    return "".join((sections.get(k) or {}).get("text") or ""
                   for k in ("jobDescription", "qualifications", "additionalInformation"))


def _from_linkedin(job):
    # vc boards copy some jobs from linkedin, often weeks old and with no real posting behind them
    return "linkedin.com" in (job.url or "")


def _consider_list(c):
    host, board = c["board"].split("/", 1)
    s = requests.Session()
    page = http("GET", f"https://{host}/jobs", session=s, headers={"Accept": "text/html"}).text
    token = re.search(r'csrf[^"]*"\s*:\s*"([^"]+)"', page) or re.search(r'name="csrf-token" content="([^"]+)"', page)
    headers = {"x-csrf-token": token.group(1) if token else "", "Referer": f"https://{host}/jobs"}
    jobs, meta = [], {"size": 100}
    while True:
        data = http("POST", f"https://{host}/api-boards/search-jobs", session=s, headers=headers, json={
            "meta": meta, "board": {"id": board, "isParent": True}, "query": {"locations": ["United States"]},
            "grouped": False}).json()
        posts = data.get("jobs") or []
        jobs += [Job(f"{p.get('companySlug')}:{p['jobId']}", p["title"], "; ".join(x.strip() for x in p.get("locations") or []),
                     p.get("applyUrl") or p.get("url"), p, p.get("companyName", "")) for p in posts]
        seq = (data.get("meta") or {}).get("sequence")
        if not posts or not seq or len(jobs) >= min(_cap(c), data.get("total", 0)):
            return [j for j in jobs if not _from_linkedin(j)]
        meta = {"size": 100, "sequence": seq}


def from_apply_link(url):
    # vc boards link to the startup's own board; read the description there when we can
    # waystar puts its own address over its workday board
    url = url.replace("careers.waystar.com/", "waystar.wd1.myworkdayjobs.com/")
    try:
        m = re.match(r"https?://([a-z0-9-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([^/]+)(/job/[^?#]+)", url)
        if m:
            c = {"board": f"{m[1]}.{m[2]}.myworkdayjobs.com/{m[1]}", "site": m[3]}
            return _workday_detail(c, Job(m[4], "", "", url))
        m = re.search(r"greenhouse\.io/(?:embed/job_app\?for=)?([\w-]+)/jobs/(\d+)", url)
        if m:
            return _greenhouse_detail({"board": m[1]}, Job(m[2], "", "", url))
        # greenhouse on the company's own site, "coreweave.com/careers/job?gh_jid=1&board=coreweave"
        m = re.search(r"[?&]gh_jid=(\d+)", url)
        board = re.search(r"[?&]board=([\w-]+)", url)
        if m and board:
            return _greenhouse_detail({"board": board[1]}, Job(m[1], "", "", url))
        m = re.search(r"jobs\.lever\.co/([\w-]+)/([0-9a-f-]{36})", url)
        if m:
            p = http("GET", f"https://api.lever.co/v0/postings/{m[1]}/{m[2]}").json()
            return _lever_detail({}, Job(m[2], "", "", url, p))
        m = re.search(r"jobs\.ashbyhq\.com/([\w.-]+)/([0-9a-f-]{36})", url)
        if m:
            # the page also has unlisted jobs
            found = _sitemap_detail({}, Job("", "", "", url))
            if found:
                return found
            jobs = http("GET", f"https://api.ashbyhq.com/posting-api/job-board/{m[1]}").json().get("jobs") or []
            return next((j.get("descriptionHtml") or "" for j in jobs if j.get("id") == m[2]), "")
        m = re.search(r"https?://([\w.-]+\.oraclecloud\.com)/hcmUI/CandidateExperience/\w+/sites/([\w-]+)/(?:jobs/preview|jobs?)/(\d+)", url)
        if m:
            return _oracle_detail({"board": f"{m[1]}/{m[2]}"}, Job(m[3], "", "", url))
        m = re.search(r"ats\.rippling\.com/([\w-]+)/jobs/([0-9a-f-]{36})", url)
        if m:
            return _rippling_detail({"board": m[1]}, Job(m[2], "", "", url))
        # job sites that need a login are left alone
        if not re.search(r"linkedin\.com|indeed\.com|glassdoor\.com", url):
            return _sitemap_detail({}, Job("", "", "", url))
    except requests.RequestException as e:
        # a closed or locked posting stays blank, anything else is worth another try
        if getattr(e.response, "status_code", None) not in (401, 404, 410):
            raise
    except Exception:
        pass
    return ""


def _consider_detail(c, job):
    # consider has no description; follow the apply link when it is a board we can read
    years = job.raw.get("minYearsExp")
    found = from_apply_link(job.url) if job.url.startswith("http") else ""
    return found or (f"<p>Minimum {years} years of experience</p>" if years else "")


def _getro_parts(c):
    # board is "jobs.accel.com/8672": the vc's board host and getro's collection id
    host, _, coll = c["board"].rpartition("/")
    return host, coll


def _getro_list(c):
    _, coll = _getro_parts(c)
    jobs, page = [], 0
    while True:
        # twenty odd vc boards share getro's api, so take turns or it answers 429
        with GETRO_TURN:
            data = http("POST", f"https://api.getro.com/api/v2/collections/{coll}/search/jobs",
                        json={"hitsPerPage": 100, "page": page, "filters": "", "query": ""}).json()
            time.sleep(0.5)
        res = data.get("results") or {}
        posts = res.get("jobs") or []
        jobs += [Job(str(p["id"]), p["title"], "; ".join(p.get("locations") or []), p["url"], p,
                     (p.get("organization") or {}).get("name", "")) for p in posts]
        page += 1
        if not posts or len(jobs) >= min(_cap(c), res.get("count", 0)):
            # getro tags each job with countries, keep only the ones it places in the US
            return [j for j in jobs if "United States" in (j.raw.get("searchable_locations") or [])
                    and not _from_linkedin(j)]


def _getro_detail(c, job):
    host, _ = _getro_parts(c)
    org = (job.raw.get("organization") or {}).get("slug")
    if not host or not org:
        return from_apply_link(job.url) or ""
    page = http("GET", f"https://{host}/companies/{org}/jobs/{job.raw.get('slug')}", headers={"Accept": "text/html"}).text
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', page, re.S)
    state = json.loads(m.group(1)).get("props", {}).get("pageProps", {}).get("initialState", {}) if m else {}
    return ((state.get("jobs") or {}).get("currentJob") or {}).get("description") or from_apply_link(job.url) or ""


def _rss_list(c):
    # successfactors career sites publish their newest jobs as rss
    # some sites block /services/ in robots but serve the same feed as sitemap.xml
    url = f"https://{c['board']}" if c["board"].endswith(".xml") else f"https://{c['board']}/services/rss/job/?locale=en_US&keywords="
    feed = http("GET", url, headers={"Accept": "application/rss+xml"}).text
    jobs = []
    for item in re.findall(r"<item>(.*?)</item>", feed, re.S):
        get = lambda tag: (re.search(rf"<{tag}>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</{tag}>", item, re.S) or [None, ""])[1].strip()
        link, heading = html.unescape(get("link")).split("?")[0], html.unescape(get("title"))
        m = re.match(r"(.*?)\s*\(([^()]*)\)\s*$", heading)
        title, where = (m.group(1), m.group(2)) if m else (heading, "")
        # "Toronto, ON, CA" ends in a country code, and CA here is Canada; some add a zip after it
        where = re.sub(r",\s*([A-Z]{2})(,\s*\d[\w -]*)?$", lambda x: "" if x.group(1) == "US" else f" ({x.group(1)})", where)
        jid = (re.search(r"/(\d+)/?$", link) or [None, link])[1]
        jobs.append(Job(jid, title, where, link, {"description": get("description")}))
    return jobs


def _rss_detail(c, job):
    text = job.raw.get("description") or ""
    # some feeds send the html escaped instead of in cdata
    return html.unescape(text) if "&lt;" in text else text


def _jibe_list(c):
    jobs, page = [], 1
    # one portal can hold several companies, each a brand
    brand = (c.get("overrides") or {}).get("jibe_brand")
    while True:
        data = http("GET", f"https://{c['board']}/api/jobs?page={page}&limit=100&sortBy=posted_date"
                           "&descending=true&internal=false", params={"brand": brand} if brand else None).json()
        posts = [p["data"] for p in data.get("jobs") or []]
        jobs += [Job(str(p.get("req_id") or p["slug"]), p["title"], p.get("full_location") or "",
                     f"https://{c['board']}/careers-home/jobs/{p['slug']}", p) for p in posts]
        page += 1
        if not posts or len(jobs) >= min(_cap(c), data.get("totalCount", 0)):
            return jobs


def _jibe_detail(c, job):
    return job.raw.get("description") or ""


def _eightfold_parts(c):
    host, domain = c["board"].split("/", 1)
    return host, domain


def _eightfold_list(c):
    host, domain = _eightfold_parts(c)
    jobs, start = [], 0
    while True:
        data = http("GET", f"https://{host}/api/pcsx/search", params={
            "domain": domain, "query": "", "location": "United States", "start": start, "sort_by": "timestamp"}).json()
        d = data.get("data") or {}
        posts = d.get("positions") or []
        jobs += [Job(str(p["id"]), p["name"], "; ".join(p.get("locations") or []),
                     f"https://{host}{p.get('positionUrl') or '/careers/job/' + str(p['id'])}", p) for p in posts]
        start += len(posts)
        if not posts or len(jobs) >= min(_cap(c), d.get("count", 0)):
            return jobs


def _eightfold_detail(c, job):
    host, domain = _eightfold_parts(c)
    data = http("GET", f"https://{host}/api/pcsx/position_details",
                params={"position_id": job.id, "domain": domain, "hl": "en"}).json()
    return (data.get("data") or {}).get("jobDescription") or ""


def _amazon_list(c):
    jobs, offset = [], 0
    while True:
        data = http("GET", "https://www.amazon.jobs/en/search.json", params={
            "country": "USA", "result_limit": 100, "offset": offset, "sort": "recent"}).json()
        posts = data.get("jobs") or []
        jobs += [Job(str(p.get("id_icims") or p["id"]), p["title"], p.get("normalized_location") or p.get("location") or "",
                     "https://www.amazon.jobs" + p["job_path"], p) for p in posts]
        offset += len(posts)
        if not posts or len(jobs) >= min(_cap(c), data.get("hits", 0)):
            return jobs


def _amazon_detail(c, job):
    return "".join(f"<p>{job.raw.get(k) or ''}</p>" for k in ("description", "basic_qualifications", "preferred_qualifications"))


def _phenom_ddo(url, **kw):
    return _phenom_data(http("GET", url, **kw).text)


def _phenom_data(page):
    return json.loads(re.search(r"phApp\.ddo\s*=\s*(\{.*?\});\s*phApp\.", page, re.S).group(1))


def _phenom_list(c):
    # phenom sites embed the search results in the page, 100 at a time
    jobs = {}
    # a board posting a thousand store jobs a day gets searched one term at a time
    for term in _terms(c):
        got = 0
        while True:
            # unsorted results put new jobs anywhere, past the newest-200 window
            data = _phenom_ddo(f"https://{c['board']}/search-results",
                               params={"size": 100, "from": got, "sortBy": "Most recent", **({"keywords": term} if term else {})})
            found = data.get("eagerLoadRefineSearch") or {}
            posts = (found.get("data") or {}).get("jobs") or []
            got += len(posts)
            for p in posts:
                jobs[p["jobSeqNo"]] = Job(p["jobSeqNo"], p["title"], "; ".join(p.get("multi_location") or []) or p.get("location") or "",
                                          f"https://{c['board']}/job/{p['jobId']}", p)
            if not posts or got >= min(_cap(c), found.get("totalHits", 0)):
                break
    return list(jobs.values())


def _phenom_detail(c, job):
    data = _phenom_ddo(job.url)
    return (((data.get("jobDetail") or {}).get("data") or {}).get("job") or {}).get("description") or ""


def _sf_place(item, home=None):
    found = {}
    for label, value in re.findall(r"<label>([^<]*)</label>\s*<value>([^<]*)</value>", item):
        kind = (re.search(r"\b(city|state|province|country)\b", label, re.I) or re.search(r"\b(location|island)\b", label, re.I))
        # "New Jersey (NJ)", "Houston, Texas (USA)" and "SAN RAMON|DANVILLE"
        value = re.sub(r"\s*\([A-Z]{2,3}\)", "", html.unescape(html.unescape(value))).split("|")[0].strip()
        if kind and value and not re.search(r"multi-?state", label, re.I):
            kind = {"province": "state", "location": "city", "island": "city"}.get(kind[1].lower(), kind[1].lower())
            found.setdefault(kind, value)
    # pg&e lists only the town, and "Dublin" is the one in california
    if home and list(found) == ["city"]:
        found["state"] = home
    country, state = found.pop("country", ""), found.get("state", "")
    if not country and STATE_END.search("-" + state):
        country = "United States"
    parts = [p.strip() for v in (found.get("city"), state, country) if v for p in v.split(",")]
    return ", ".join(dict.fromkeys(parts))


def _sfxml_list(c):
    # older successfactors sites list every job as xml, some with the place in labelled fields
    host, company = c["board"].split("/", 1)
    feed = http("GET", f"https://{host}/career", params={
        "company": company, "career_ns": "job_listing_summary", "resultType": "XML"}).text
    jobs = []
    for item in re.findall(r"<Job>(.*?)</Job>", feed, re.S):
        get = lambda tag: (re.search(rf"<{tag}>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</{tag}>", item, re.S) or [None, ""])[1].strip()
        rid = get("ReqId")
        jobs.append(Job(rid, html.unescape(get("JobTitle")), _sf_place(item, (c.get("overrides") or {}).get("home_state")),
                        f"https://{host}/career?company={company}&career_job_req_id={rid}&career_ns=job_listing",
                        {"description": get("Job-Description")}))
    return jobs


def _bamboohr_list(c):
    posts = http("GET", f"https://{c['board']}.bamboohr.com/careers/list").json().get("result") or []
    where = lambda p: ", ".join(x for x in ((p.get("location") or {}).get("city"), (p.get("location") or {}).get("state"),
                                            (p.get("atsLocation") or {}).get("country")) if x)
    return [Job(str(p["id"]), p["jobOpeningName"], where(p), f"https://{c['board']}.bamboohr.com/careers/{p['id']}", p)
            for p in posts]


def _bamboohr_detail(c, job):
    data = http("GET", f"https://{c['board']}.bamboohr.com/careers/{job.id}/detail").json()
    return ((data.get("result") or {}).get("jobOpening") or {}).get("description") or ""


STATE_END = re.compile(r"-(al|ak|az|ar|ca|co|ct|de|fl|ga|hi|id|il|in|ia|ks|ky|la|me|md|ma|mi|mn|ms|mo|mt|ne|nv|nh|nj|nm|ny|nc|nd|oh|ok|or|pa|ri|sc|sd|tn|tx|ut|vt|va|wa|wv|wi|wy|dc)$", re.I)


GUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)


def _sitemap_list(c):
    # some staffing sites only publish their jobs in a sitemap; the url slug stands in for the title
    index = http("GET", f"https://{c['board']}").text
    listed = re.findall(r"<sitemap>\s*<loc>(.*?)</loc>", index)
    # teksystems numbers its sitemaps with no "job" in the name
    maps = [u for u in listed if "job" in u] or listed or [f"https://{c['board']}"]
    urls = []
    for m in maps:
        page = index if m == f"https://{c['board']}" else http("GET", m).text
        # akkodis puts the date before the link
        page = re.sub(r"(<lastmod>[^<]*</lastmod>)\s*(<loc>[^<]*</loc>)", r"\2\1", page)
        urls += re.findall(r"<url>\s*<loc>(.*?)</loc>(?:(?:(?!</url>).)*?<lastmod>(.*?)</lastmod>)?", page, re.S)
    # a group-wide sitemap keeps each company under its own path
    path = (c.get("overrides") or {}).get("sitemap_path", "")
    # small companies keep jobs under a path of their own
    own = (c.get("overrides") or {}).get("job_path")
    links = re.escape(own) + "." if own else r"/job/|/jobdetails/|/job-details/|/jobs/\d+/|/jb/|/careers/jobs/."
    keep = {u: d for u, d in urls if re.search(links, u) and path in u}
    # many share one regen date, the posting number breaks the tie
    num = lambda u: max(map(int, re.findall(r"\d{5,}", u)), default=0)
    urls = sorted(keep.items(), key=lambda x: (x[1], num(x[0])), reverse=True)
    jobs = []
    for url, _ in urls[:int(min(_cap(c), len(urls)))]:
        # the title is the last part with letters, ".../job/plymouth/data-analyst/34088/1027..." included,
        # skipping a trailing place like ".../job/pharmacy-tech/sarasota-fl/2528697/"
        parts = [p for p in reversed(url.rstrip("/").split("/")[3:]) if re.search(r"[a-z]", p, re.I) and p.lower() not in ("job", "jobs")
                 # robert half codes like "00750-0013547113-usen", akkodis "us_en_6_971574_1654600"
                 and not re.fullmatch(r"[\d-]+[a-z]{0,4}|us_en_[\d_]+", p, re.I)]
        parts = [p for p in parts if not GUID.fullmatch(p)] or parts
        # fedex ends with "P25-336093-3", echostar with "Littleton-CO-US/<hash>"
        parts = [p for p in parts if not re.fullmatch(r"P\d+-\d+-\d+|[0-9a-f]{40,}|.*-[A-Z]{2}-[A-Z]{2}", p)] or parts
        slug = next((p for p in parts if not STATE_END.search(p)), parts[0] if parts else "")
        sep = (c.get("overrides") or {}).get("place_after")
        # randstad puts the city after the title, "data-analyst_san-antonio"
        slug = slug.split(sep)[0] if sep else slug
        # talent groups, "data-analyst-in-business-intelligence-jobs-1829163"
        slug = re.sub(r"-in-[a-z-]+-jobs-\d+$", "", slug)
        # eliassen ends with a record id, "-a1wuq0000020nfh2ai"
        slug = re.sub(r"-(?=[a-z]*\d)[a-z0-9]{18}$", "", slug)
        title = html.unescape(unquote(re.sub(r"^\d+-", "", slug)))
        # successfactors slugs end in the state, often with a zip, "HOUSTON-Trading-Analyst-TX-77056"
        place = re.search(r"-([A-Z]{2})(?:-\d{5})?$", title)
        state = place and STATE_END.search("-" + place[1])
        if state:
            title = title[:place.start()]
        # a six digit postal code, like "Cochin-KL-682042", is never a us job; christus ends lowercase slugs with a job number
        elif (c.get("overrides") or {}).get("us_only") or title != title.lower() and re.search(r"-\d{6}$", title):
            continue
        jobs.append(Job(url, title.replace("-", " ").replace("_", " ").strip(), f"{place[1].upper()}, United States" if state else "", url))
    return jobs


STATE_CODES = set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA PR RI SC SD TN TX UT VT VA WA WV WI WY".split())


def _rmk_place(raw):
    raw, ours = re.subn(r",\s*US(,\s*[\d-]+)?$", "", raw)
    m = re.search(r",\s*([A-Z]{2})(?:,\s*((?=[^,]*\d)[A-Z\d][A-Z\d -]{2,9}))?$", raw)
    if ours or not m:
        return raw
    code, zipcode = m.groups()
    # german postcodes are five digits too, delaware ones start with 19
    abroad = code not in STATE_CODES or (zipcode and (not re.match(r"\d{5}", zipcode) or (code == "DE" and zipcode[:2] != "19")))
    return f"{raw[:m.start()]} ({code})" if abroad else raw


def _rmk_list(c):
    # successfactors sites whose robots block the rss feed; the search page sorts newest first
    jobs, row = {}, 0
    while len(jobs) < _cap(c):
        page = http("GET", f"https://{c['board']}/search/", headers={"Accept": "text/html"},
                    params={"q": "", "sortColumn": "referencedate", "sortDirection": "desc", "startrow": row}).text
        rows = re.findall(r'<tr class="data-row">(.*?)</tr>', page, re.S) or re.findall(r'<li class="job-tile(.*?)</li>', page, re.S)
        before = len(jobs)
        for r in rows:
            link = re.search(r'href="(/job/[^"]+)"[^>]*class="jobTitle-link">([^<]*)', r) or re.search(
                r'class="jobTitle-link[^>]*href="(/job/[^"]+)">([^<]*)', r)
            if not link:
                continue
            where = re.search(r'(?:class="jobLocation"|id="[^"]*section-location-value"[^>]*)>\s*([^<]*?)\s*<', r)
            where = _rmk_place(html.unescape(where[1])) if where else ""
            url = f"https://{c['board']}{link[1]}"
            jobs.setdefault(url, Job(url, html.unescape(link[2]).strip(), where, url))
        if len(jobs) == before:
            break
        row += len(rows)
    return list(jobs.values())


PROVINCES = {"AB", "BC", "MB", "NB", "NL", "NS", "ON", "PE", "QC", "SK"}


def _ld_place(found):
    # one place or a list of them
    places = []
    for p in found if isinstance(found, list) else [found]:
        a = p.get("address") if isinstance(p, dict) else None
        if not isinstance(a, dict):
            continue
        country = a.get("addressCountry")
        country = (country.get("name") if isinstance(country, dict) else country) or ""
        # a code like IN would read as indiana
        if len(country) < 4 or country.lower().startswith("united states"):
            # "Chennai, TN" would read as tennessee
            country = {"IN": "India", "AU": "Australia"}.get(country.upper(), "") if country != a.get("addressRegion") else ""
        # fedex lists quebec and ontario jobs with a short country code
        if str(a.get("addressRegion")).upper() in PROVINCES:
            country = "Canada"
        places.append(", ".join(x for x in (a.get("addressLocality"), a.get("addressRegion"), country) if x))
    return "; ".join(dict.fromkeys(x for x in places if x))


def _meta_place(page):
    get = lambda k: html.unescape((re.search(rf'itemprop="{k}" content="([^"]*)"', page) or ["", ""])[1]).strip()
    city, region, country = get("addressLocality"), get("addressRegion"), get("addressCountry")
    if not (city or region or country):
        # "Curitiba, BR" or "Houston, TX, US, 77056"
        parts = [p.strip() for p in get("streetAddress").split(",") if re.search(r"[a-z]", p, re.I)]
        country = parts.pop() if len(parts) > 1 and re.fullmatch(r"[A-Z]{2}", parts[-1]) and not STATE_END.search("-" + parts[-1]) else ""
        city, region = ", ".join(parts), ""
    place = ", ".join(x for x in (city, region) if x)
    if country.upper() in ("US", "USA", "UNITED STATES"):
        return f"{place}, United States".strip(", ")
    return f"{place} ({country})".strip() if len(country) == 2 else ", ".join(x for x in (place, country) if x)


def _sitemap_detail(c, job, headers=None, params=None):
    page = http("GET", job.url, headers=headers or {"Accept": "text/html"}, params=params).text
    for block in re.findall(r"<script[^>]*application/ld(?:\+|&#x2B;|&#43;)json[^>]*>(.*?)</script>", page, re.S):
        try:
            # some sites leave raw line breaks inside the text
            data = json.loads(block, strict=False)
        except ValueError:
            continue
        for item in data.get("@graph", [data]) if isinstance(data, dict) else data:
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                job.title = html.unescape(html.unescape(item.get("title") or job.title))
                job.location = _ld_place(item.get("jobLocation")) or job.location
                if item.get("jobLocationType") == "TELECOMMUTE" and "remote" not in job.location.lower():
                    job.location = f"Remote ({job.location})" if job.location else "Remote"
                # experis leaves the address as "[addressLocality]"
                plain = "[" in job.location and re.search(r'"jobLocation":"([^"]+)"', page)
                if plain:
                    job.location = plain[1]
                desc = html.unescape(item.get("description") or "")
                return desc and _ld_pay(item) + desc
    # comeet keeps the posting in a script
    at = page.find("POSITION_DATA = {", page.find("COMPANY_POSITIONS_DATA ="))
    if "comeet" in job.url and at > 0:
        data, _ = json.JSONDecoder(strict=False).raw_decode(page[at + len("POSITION_DATA = "):])
        return "".join(f"<h3>{d.get('name')}</h3>{d.get('value') or ''}" for d in (data.get("custom_fields") or {}).get("details") or [])
    # phenom sites like teksystems keep the posting in page data
    if "phApp.ddo" in page:
        found = ((_phenom_data(page).get("jobDetail") or {}).get("data") or {}).get("job") or {}
        if found.get("description"):
            job.title = found.get("title") or job.title
            job.location = found.get("cityState") or found.get("location") or job.location
            return found["description"]
    # jazzhr only has the company in its job data
    desc = page.find('id="job-description"')
    if desc > 0:
        end = page.find("resumator-mobile-apply-wrapper", desc)
        return page[page.find(">", desc) + 1:page.rfind("</div>", desc, end if end > 0 else len(page))]
    # apex has the posting in a block with the place in the sidebar
    desc = page.find('class="job-details__description"')
    if desc > 0:
        where = re.search(r'meta-label">Location:</div>\s*<div[^>]*>([^<]*)', page)
        if where:
            job.location = re.sub(r",\s*US$", "", html.unescape(where[1].strip()))
        end = page.find("job-details__sidebar", desc)
        return page[page.find(">", desc) + 1:page.rfind("<", desc, end if end > 0 else len(page))]
    # robert half keeps the posting in escaped page data
    data = re.search(r"\\x22jobs\\x22:\[\{(.*?)\}\]", page, re.S)
    if data:
        unesc = lambda s: re.sub(r"\\x([0-9a-fA-F]{2})|\\u([0-9a-fA-F]{4})|\\(/)",
                                 lambda m: m[3] or chr(int(m[1] or m[2], 16)), s)
        # pages carry other jobs too, the posting code in the url picks this one
        text, code = unesc(page[data.start():]), job.url.rstrip("/").rsplit("/", 1)[-1]
        start = text.find(f'"unique_job_number":"{code}')
        start = start if start >= 0 else text.find('"unique_job_number"')
        end = text.find('"unique_job_number"', start + 1)
        fields = dict(re.findall(r'"(\w+)":"((?:[^"\\]|\\.)*)"', text[start:end if end > 0 else len(text)]))
        job.title = unesc(fields.get("jobtitle") or job.title)
        place = ", ".join(x for x in (fields.get("city"), fields.get("stateprovince")) if x)
        job.location = (f"Remote ({place})" if place else "Remote") if fields.get("remote") == "Yes" else place or job.location
        low, high = fields.get("payrate_min"), fields.get("payrate_max")
        unit = {"Hourly": "an hour", "Yearly": "a year", "Weekly": "a week", "Monthly": "a month"}.get(fields.get("payrate_period"), "")
        money = lambda n: f"${int(float(n)):,}" if float(n) == int(float(n)) else f"${float(n):,.2f}"
        pay = f"<p>Pay: {money(low)} - {money(high)} {unit}".rstrip() + "</p>" if low and high else ""
        return unesc(fields.get("description", "") + fields.get("skills", "")) + pay
    # successfactors career sites only have it in the page, with the place in labelled fields after the description
    fields = re.findall(r'joblayouttoken-label"[^>]*>\s*([^<]*?):?\s*</span>\s*<span[^>]*>\s*([^<]*?)\s*</span>', page)
    place = [html.unescape(v) for k, v in fields if re.search(r"city|state|country|location", k, re.I) and re.search(r"[a-z]", v, re.I)]
    job.location = ", ".join(dict.fromkeys(place)) or _meta_place(page) or job.location
    found = re.search(r'class="jobdescription"[^>]*>|itemprop="description"[^>]*>', page)
    column = page.find('class="jobColumnOne"')
    if not found and column > 0:
        # newer layouts put the whole posting in the first column
        start = page.find(">", column) + 1
        end = page.find('class="jobColumnTwo"', start)
        return page[start:page.rfind("<", start, end if end > 0 else len(page))]
    if not found:
        return ""
    start = found.end()
    end = min(k for k in (page.find("applylink", start), page.find("<script", start), page.find("<style", start), len(page)) if k > 0)
    return page[start:page.rfind("<", start, end)]


def _icims_detail(c, job):
    # icims turns away browser-looking clients that are not browsers
    return _sitemap_detail(c, job, {"Accept": "text/html", "User-Agent": "lookout"}, {"in_iframe": 1})


def _icims_list(c):
    # classic icims portals render plain html, about 20 jobs a page
    jobs, page = [], 0
    while True:
        text = http("GET", f"https://{c['board']}/jobs/search", params={"ss": 1, "in_iframe": 1, "pr": page},
                    headers={"Accept": "text/html", "User-Agent": "lookout"}).text
        cards = re.findall(r'<li class="iCIMS_JobCardItem">(.*?)</li>', text, re.S)
        for card in cards:
            link = re.search(r'href="(https://[^"]+/jobs/(\d+)/[^"]+/job)', card)
            title = re.search(r"<h3[^>]*>(.*?)</h3>", card, re.S)
            where = re.search(r'Job Locations</span>\s*<span[^>]*>(.*?)</span>', card, re.S)
            if link and title:
                jobs.append(Job(link.group(2), html.unescape(title.group(1).strip()),
                                html.unescape(where.group(1).strip()) if where else "", link.group(1)))
        page += 1
        if not cards or len(jobs) >= _cap(c) or f"pr={page}" not in text:
            return jobs


def _selectminds_detail(c, job):
    page = http("GET", job.url, headers={"Accept": "text/html"}).text
    start = page.find('class="job_description"')
    return page[start:page.find("jBlockRegion", start)] if start >= 0 else ""


def _sfxml_detail(c, job):
    text = job.raw.get("description") or ""
    if "[[" not in text:
        return text
    # the feed keeps template fields like [[salaryMin]], the posting page has them filled in
    page = http("GET", job.url, headers={"Accept": "text/html"}).text
    start = page.find('class="joqReqDescription"')
    if start < 0:
        return text
    start = page.find(">", start) + 1
    end = page.find("navBarLevel", start)
    return page[start:page.rfind("<", start, end if end > 0 else len(page))]


def _paylocity_list(c):
    if "/" not in c["board"]:
        # a bare guid is the feed companies embed on their own site
        posts = http("GET", f"https://recruiting.paylocity.com/recruiting/v2/api/feed/jobs/{c['board']}").json().get("jobs") or []
        where = lambda p: ", ".join(p[k] for k in ("city", "state") if p.get(k)) or p.get("locationDisplayName") or p.get("name") or ""
        return [Job(str(p["jobId"]), p["title"], where(p.get("jobLocation") or {}),
                    f"https://recruiting.paylocity.com/Recruiting/Jobs/Details/{p['jobId']}", {"publishedAt": p.get("publishedDate")})
                for p in sorted(posts, key=lambda p: p.get("publishedDate") or "", reverse=True)]
    # board is the guid/name part of recruiting.paylocity.com/recruiting/jobs/All/<guid>/<name>
    page = http("GET", f"https://recruiting.paylocity.com/recruiting/jobs/All/{c['board']}", headers={"Accept": "text/html"}).text
    data = json.loads(re.search(r"window\.pageData\s*=\s*(\{.*?\});\s*\n", page, re.S).group(1))
    where = lambda p: ", ".join(x for x in (p.get("City"), p.get("State"), p.get("Country")) if x)
    posts = sorted(data.get("Jobs") or [], key=lambda p: p.get("PublishedDate") or "", reverse=True)
    return [Job(str(p["JobId"]), p["JobTitle"], where(p.get("JobLocation") or {}) or p.get("LocationName") or "",
                f"https://recruiting.paylocity.com/Recruiting/Jobs/Details/{p['JobId']}", p) for p in posts]


def _taleo_list(c):
    # board is host/career section/portal, e.g. hdr.taleo.net/ex/101430233
    host, section, portal = c["board"].split("/")
    jobs, page = [], 1
    while len(jobs) < _cap(c):
        body = {"multilineEnabled": False, "sortingSelection": {"sortBySelectionParam": "3", "ascendingSortingOrder": "false"},
                "fieldData": {"fields": {"KEYWORD": "", "LOCATION": ""}, "valid": True},
                "filterSelectionParam": {"searchFilterSelections": []},
                "advancedSearchFiltersSelectionParam": {"searchFilterSelections": []}, "pageNo": page}
        data = http("POST", f"https://{host}/careersection/rest/jobboard/searchjobs", params={"lang": "en", "portal": portal},
                    json=body, headers={"tz": "GMT-06:00"}).json()
        posts = data.get("requisitionList") or []
        for p in posts:
            cols = p.get("column") or []
            try:
                where = "; ".join(json.loads(cols[1])) if len(cols) > 1 else ""
            except ValueError:
                where = cols[1]
            jobs.append(Job(p["contestNo"], cols[0] if cols else "", where.replace("-", ", "),
                            f"https://{host}/careersection/{section}/jobdetail.ftl?job={p['contestNo']}&lang=en"))
        if not posts or len(jobs) >= (data.get("pagingData") or {}).get("totalCount", 0):
            return jobs
        page += 1
    return jobs


def _taleo_detail(c, job):
    page = http("GET", job.url, headers={"Accept": "text/html"}).text
    found = re.search(r'id="initialHistory"[^>]*value="([^"]*)"', page)
    if not found:
        return ""
    # the page state is one escaped string of fields, the description is the long html one
    fields = unquote(html.unescape(found[1])).split("!|!")
    return max(fields, key=len).replace("!*!", "").replace("\\:", ":")


def fill_titles(c, jobs):
    # some taleo boards list no columns, the title sits just before the job number on its page
    out = []
    for j in jobs:
        if c["platform"] == "taleo" and not j.title:
            found = re.search(r'id="initialHistory"[^>]*value="([^"]*)"', http("GET", j.url, headers={"Accept": "text/html"}).text)
            fields = unquote(html.unescape(found[1])).split("!|!") if found else []
            if j.id in fields[1:]:
                j = Job(j.id, fields[fields.index(j.id) - 1], j.location, j.url, j.raw, j.company)
        out.append(j)
    return out


NOT_JOBS = re.compile(r"view all|see all|more jobs|unsubscribe|manage|preferences|privacy|apply now|sign in|log in|search jobs|edit alert", re.I)


def _email_list(c):
    # board is a gmail search for the company's job alert emails, e.g. from:tesla.com
    import mail
    jobs = {}
    for body in mail.alerts(c["board"]):
        for href, inner in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', body, re.S):
            title = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", inner)).split())
            if not 3 <= len(title) <= 120 or NOT_JOBS.search(title) or not re.search(r"job|career|posting|req", href, re.I):
                continue
            # tracking links change per email, the requisition number does not
            num = re.findall(r"\d{5,}", unquote(html.unescape(href)))
            jid = num[-1] if num else title.lower()
            jobs.setdefault(jid, Job(jid, title, "", html.unescape(href)))
    return list(jobs.values())


def _inbox_list(c):
    # tesla blocks automated visits, so a button in the user's own browser sends the list
    import db
    slug = lambda t: re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")
    return [Job(str(j["id"]), j["t"], j.get("w") or "", f"https://www.tesla.com/careers/search/job/{slug(j['t'])}-{j['id']}")
            for j in db.inbox(c["id"]) if j.get("id") and j.get("t")]


AVATURE_LINK = re.compile(r'href="([^"]+/(?:Job|Folder)Detail(?:/(?:[^"?]*/)?|\?jobId=)(\d+)(?:[?&][^"]*)?)"[^>]*>\s*(.*?)\s*</a>', re.S)
AVATURE_WHERE = re.compile(r'(?:list-item-location">|subtitle--location">|Location:\s*</div>\s*<div[^>]*>|Location:"[^>]*>\s*<p>)\s*([^<]*)')


def _avature_list(c):
    # board is host plus locale, e.g. insperity.avature.net/en_US, or a full listing path like jobs.enel.com/en_US/careers/JobOpeningsUSA
    url = f"https://{c['board']}" + ("" if c["board"].count("/") > 1 else "/careers/SearchJobs")
    jobs, seen = [], set()
    while len(jobs) < _cap(c):
        page = http("GET", url, params={"jobOffset": len(seen)}, headers={"Accept": "text/html"}).text
        # cards are article or div blocks on newer sites, list items on older ones
        new = 0
        for card in re.split(r'class="article article--result|class="jobResultItem', page)[1:]:
            link = AVATURE_LINK.search(card)
            if not link or link[2] in seen:
                continue
            seen.add(link[2])
            new += 1
            where = AVATURE_WHERE.search(card)
            jobs.append(Job(link[2], html.unescape(link[3]), " ".join(html.unescape(where[1]).split()) if where else "", link[1]))
        if not new:
            return jobs
    return jobs


def _avature_detail(c, job):
    page = http("GET", job.url, headers={"Accept": "text/html"}).text
    start = max(page.find("tf_replaceFieldVideoTokens"), page.find('class="jobDetail'))
    if start < 0:
        # newer sites split the posting into detail sections
        return "".join(re.findall(r'<article class="article article--details.*?</article>', page, re.S))
    start = page.find(">", start) + 1
    ends = [k for k in (page.find('class="article__content"', start), page.find("ApplyFlowCheck", start)) if k > 0]
    return page[start:page.rfind("<", start, min(ends) if ends else len(page))]


def _jazzhr_list(c):
    page = http("GET", f"https://{c['board']}.applytojob.com/apply", headers={"Accept": "text/html"}).text
    jobs = []
    for item in re.findall(r"list-group-item-heading.*?</ul>", page, re.S):
        link = re.search(r'href="([^"]+/apply/(\w+)/[^"]*)">\s*(.*?)\s*</a>', item, re.S)
        where = re.search(r"fa-map-marker'></i>\s*([^<]*)", item)
        if link:
            jobs.append(Job(link[2], html.unescape(link[3]), (where[1].strip() if where else ""), link[1]))
    return jobs


def _recruitee_list(c):
    posts = http("GET", f"https://{c['board']}.recruitee.com/api/offers/").json().get("offers") or []
    posts = sorted(posts, key=lambda p: p.get("published_at") or "", reverse=True)
    return [Job(str(p["id"]), p["title"], p.get("location") or "", p["careers_url"],
                {"description": (p.get("description") or "") + (p.get("requirements") or "")}) for p in posts]



def _wpgh_list(c):
    # board is a wordpress careers page mirroring greenhouse jobs, e.g. arevonenergy.com/careers
    page = http("GET", f"https://{c['board']}/", headers={"Accept": "text/html"}).text
    found = re.findall(r'data-gid="(\d+)">\s*<a href="([^"]+)">\s*<strong class="title">(.*?)</strong>\s*'
                       r'<span class="subtitle">(.*?)</span>', page, re.S)
    return [Job(jid, html.unescape(title.strip()), html.unescape(where.strip()), url) for jid, url, title, where in found]


def _wpgh_detail(c, job):
    page = http("GET", job.url, headers={"Accept": "text/html"}).text
    start = page.find("__content-col__content")
    if start < 0:
        return ""
    start = page.find(">", start) + 1
    end = page.find("__sidebar-col", start)
    return page[start:page.rfind("<", start, end if end > 0 else len(page))]


JOBVITE_ROW = re.compile(r'<(td|div) class="jv-job-list-name">\s*<a href="(/[^"]+/job/(\w+))">(.*?)</a>\s*</\1>\s*<\1 class="jv-job-list-location">(.*?)</\1>', re.S)


def _jobvite_list(c):
    # one html page lists every job, grouped by department
    page = http("GET", f"https://jobs.jobvite.com/{c['board']}/jobs", headers={"Accept": "text/html"}).text
    clean = lambda s: " ".join(html.unescape(re.sub(r"<[^>]+>", "", s)).split()).replace(" ,", ",")
    return [Job(jid, clean(title), clean(where), f"https://jobs.jobvite.com{path}") for _, path, jid, title, where in JOBVITE_ROW.findall(page)]


def _rippling_list(c):
    if "." in c["board"]:
        page = http("GET", f"https://{c['board']}/", headers={"Accept": "text/html"}).text
        found = re.findall(r'href="(/job/(\d+)/[^"]+)" aria-label="Link to job discription for ([^"]+)"', page)
        return [Job(jid, html.unescape(title), "", f"https://{c['board']}{path}") for path, jid, title in found]
    posts = http("GET", f"https://api.rippling.com/platform/api/ats/v1/board/{c['board']}/jobs").json()
    return [Job(p["uuid"], p["name"].strip(), (p.get("workLocation") or {}).get("label") or "", p["url"]) for p in posts]


def _rippling_detail(c, job):
    if "." in c["board"]:
        return _sitemap_detail(c, job)
    data = http("GET", f"https://api.rippling.com/platform/api/ats/v1/board/{c['board']}/jobs/{job.id}").json()
    text = data.get("description") or {}
    return (text.get("role") or "") + (text.get("company") or "")


def _hibob_list(c):
    posts = http("GET", f"https://{c['board']}.careers.hibob.com/api/job-ad", headers={"companyidentifier": c["board"]}).json()
    return [Job(p["id"], p["title"], ", ".join(x for x in (p.get("site"), p.get("country")) if x),
                f"https://{c['board']}.careers.hibob.com/jobs/{p['id']}",
                {"description": "".join(p.get(k) or "" for k in ("requirements", "responsibilities", "description"))})
            for p in posts.get("jobAdDetails") or []]


def _teamtailor_list(c):
    feed = http("GET", f"https://{c['board']}/jobs.rss", headers={"Accept": "application/rss+xml"}).text
    tag = lambda name, item: html.unescape((re.search(rf"<{name}>(.*?)</{name}>", item, re.S) or [None, ""])[1].strip())
    jobs = []
    for item in re.findall(r"<item>(.*?)</item>", feed, re.S):
        link = tag("link", item)
        places = [", ".join(x for x in (tag("tt:city", loc), tag("tt:country", loc)) if x)
                  for loc in re.findall(r"<tt:location>(.*?)</tt:location>", item, re.S)]
        jobs.append(Job(re.search(r"/jobs/(\d+)", link)[1], tag("title", item), "; ".join(p for p in places if p), link,
                        {"description": tag("description", item)}))
    return jobs


def _pinpoint_list(c):
    posts = http("GET", f"https://{c['board']}/postings.json").json().get("data") or []
    # some cities are just the state code, "CA, California"
    where = lambda p: ", ".join(x for x in (p.get("city"), p.get("province")) if x and len(x) > 2)
    return [Job(p["id"], p["title"], where(p.get("location") or {}), p["url"],
                {"description": "".join(p.get(k) or "" for k in ("description", "key_responsibilities", "skills_knowledge_expertise", "benefits"))
                 + (f"<p>{p['compensation']}</p>" if p.get("compensation_visible") and p.get("compensation") else "")}) for p in posts]

SELECTMINDS_JOB = re.compile(r'href="(https://[^"]+/jobs/[\w-]+-(\d+))" class="job_link[^"]*">(.*?)</a>(?:(?!job_link).)*?class="location">\s*(.*?)\s*</span>', re.S)


def _selectminds_list(c):
    # taleo referral sites list every job in a search, ten a page
    page = http("GET", f"https://{c['board']}/jobs/search", headers={"Accept": "text/html"}).text
    search = re.search(r'data-jsid="(\d+)"', page)
    pages = int(float((re.search(r'id="jPaginateNumPages"[^>]*>([\d.]+)', page) or [0, 1])[1]))
    jobs = {}
    for n in range(1, pages + 1):
        if n > 1:
            page = http("GET", f"https://{c['board']}/jobs/search/{search[1]}/page{n}", headers={"Accept": "text/html"}).text
        for url, jid, title, where in SELECTMINDS_JOB.findall(page):
            jobs[jid] = Job(jid, html.unescape(title.strip()), html.unescape(where.strip()), url)
    # results are not by date, a higher id is a newer post
    return sorted(jobs.values(), key=lambda j: int(j.id), reverse=True)


DEJOBS_TITLES = "title:(analyst OR data OR analytics OR intelligence OR reporting OR planner OR consultant OR intern OR buyer OR gis)"


def _dejobs_link(p):
    # dejobs.org links need the place and title, "houston-tx/data-analyst/<guid>/job/"
    place = re.sub(r"[^a-z0-9]+", "-", f"{p.get('city_exact') or ''} {p.get('state_short') or ''}".lower()).strip("-")
    return f"https://dejobs.org/{place}/{p.get('title_slug')}/{p['guid']}/job/"


def _dejobs_list(c):
    # directemployers ".jobs" sites, e.g. aecom.jobs; the search api serves 10 a page, newest first
    # board "dejobs.org" with a dejobs_company override follows one company on the shared site, data titles only
    company = (c.get("overrides") or {}).get("dejobs_company")
    extra = {"company": company, "q": DEJOBS_TITLES, "sort": "date"} if company else {}
    jobs, page = [], 1
    while len(jobs) < _cap(c):
        # 30 odd companies share this one api, so take turns or it answers 429
        with DEJOBS_TURN:
            data = http("GET", "https://prod-search-api.jobsyn.org/api/v1/solr/search", headers={"X-Origin": c["board"]},
                        params={"page": page, "num_items": 10, "location": "United States", **extra}).json()
            time.sleep(0.5)
        posts = data.get("jobs") or []
        jobs += [Job(p["guid"], p.get("title_exact") or "", p.get("location_exact") or "",
                     _dejobs_link(p) if company else f"https://{c['board']}/{p['guid']}/job/",
                     {"description": p.get("description") or ""}) for p in posts]
        if not posts or not (data.get("pagination") or {}).get("has_more_pages"):
            return jobs
        page += 1
    return jobs


def _csod_list(c):
    # board is host/career site id, e.g. linde.csod.com/23; the page hands out a public search token
    host, site = c["board"].split("/")
    corp = host.split(".")[0]
    page = http("GET", f"https://{host}/ux/ats/careersite/{site}/home", params={"c": corp}, headers={"Accept": "text/html"}).text
    token, cloud = re.search(r'"token":"([^"]+)"', page)[1], re.search(r'"cloud":"([^"]+)"', page)[1]
    jobs, num = [], 1
    while len(jobs) < _cap(c):
        body = {"careerSiteId": int(site), "careerSitePageId": int(site), "pageNumber": num, "pageSize": 100, "cultureId": 1,
                "searchText": "", "cultureName": "en-US", "states": [], "countryCodes": [], "cities": [], "placeID": "",
                "radius": None, "postingsWithinDays": None, "customFieldCheckboxKeys": [], "customFieldDropdowns": [],
                "customFieldRadios": []}
        data = http("POST", f"{cloud}rec-job-search/external/jobs", json=body,
                    headers={"Authorization": f"Bearer {token}"}).json().get("data") or {}
        posts = data.get("requisitions") or []
        for p in posts:
            where = "; ".join(", ".join(x for x in (l.get("city"), l.get("state"), l.get("country")) if x) for l in p.get("locations") or [])
            jobs.append(Job(str(p["requisitionId"]), p.get("displayJobTitle") or "", where,
                            f"https://{host}/ux/ats/careersite/{site}/home/requisition/{p['requisitionId']}?c={corp}",
                            {"description": p.get("externalDescription") or ""}))
        if not posts or len(jobs) >= data.get("totalCount", 0):
            return jobs
        num += 1
    return jobs


def _tbe_list(c):
    # taleo business edition, board is host/instance/org/cws, e.g. phh.tbe.taleo.net/phh03/SIERRANEVADABREWINGCO/39
    host, inst, org, cws = c["board"].split("/")
    base = f"https://{host}/{inst}/ats/careers/v2/searchResults"
    jobs, seen = [], set()
    while len(jobs) < _cap(c):
        params = {"org": org, "cws": cws, **({"act": "next", "rowFrom": len(seen)} if seen else {})}
        page = http("GET", base, params=params, headers={"Accept": "text/html"}).text
        found = re.findall(r'<a href="([^"]+rid=(\d+))" class="viewJobLink">(.*?)</a></h4>(.*?)<!--/.accordion-head-info', page, re.S)
        new = [f for f in found if f[1] not in seen]
        for url, rid, title, info in new:
            seen.add(rid)
            # each org picks its own fields here (place, department, job type), so keep them all
            where = ", ".join(html.unescape(x.strip()) for x in re.findall(r"<div[^>]*>(.*?)</div>", info) if x.strip())
            jobs.append(Job(rid, html.unescape(title.strip()), where, html.unescape(url)))
        if not new:
            return jobs
    return jobs


def _tbe_detail(c, job):
    page = http("GET", job.url, headers={"Accept": "text/html"}).text
    start = page.find('name="cwsJobDescription"')
    if start < 0:
        return ""
    start = page.find(">", start) + 1
    return page[start:page.find("<link", start)]


SNAPHOP_TOPICS = ("administrative|finance-and-accounting|information-technology|human-resources|engineering|healthcare"
                  "|marketing|sales|legal|supply-chain|creative")


def _snaphop_list(c):
    # staffing portals on gosnaphop.com; job urls read "<title>-<topic>-<place>-<id>/<uuid>"
    index = http("GET", f"https://{c['board']}/sitemap.xml", headers={"Accept": "text/xml"}).text
    urls = []
    for m in re.findall(r"<loc>(.*?)</loc>", index):
        # the index points at the company's own site, which sits behind a bot check; the portal serves the same files
        sub = re.sub(r"https://[^/]+", f"https://{c['board']}", m)
        urls += re.findall(r"<loc>(.*?/jobs/job/.*?)</loc>", http("GET", sub, headers={"Accept": "text/xml"}).text)
    # the uuid carries its creation time, newest first
    stamp = lambda u: (lambda p: p[2][1:] + p[1] + p[0])(u.rstrip("/").rsplit("/", 1)[-1].split("-"))
    jobs = []
    for u in sorted(set(urls), key=stamp, reverse=True)[:c.get("newest")]:
        slug = u.split("/jobs/job/")[1].split("/")[0]
        m = re.match(rf"^(.+)-({SNAPHOP_TOPICS})-(.+?)-(a1q[a-z0-9]+)$", slug)
        # others end "<title and city>-<state>-<zip>-<number>", only the state splits off cleanly
        z = not m and re.match(r"^(.+)-([a-z]{2})-\d{5}-\d+$", slug)
        title, place = (m[1], m[3]) if m else (z[1], z[2].upper()) if z else (slug, "")
        jobs.append(Job(u.rstrip("/").rsplit("/", 1)[-1], title.replace("-", " ").title(), place if z else place.replace("-", " ").title(),
                        re.sub(r"https://[^/]+", f"https://{c['board']}", u)))
    return jobs


def _snaphop_detail(c, job):
    page = http("GET", job.url, headers={"Accept": "text/html"}).text
    for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        if data.get("description"):
            return data["description"]
    return ""


def _yc_page(path):
    page = http("GET", f"https://www.ycombinator.com{path}", headers={"Accept": "text/html"}).text
    return json.loads(html.unescape(re.search(r'data-page="([^"]+)"', page).group(1)))["props"]


def _yc_list(c):
    # board is a comma list of yc job categories; the public pages show the newest 40 of each
    jobs = {}
    for role in c["board"].split(","):
        for p in _yc_page(f"/jobs/role/{role.strip()}")["jobPostings"]:
            # these companies already said they won't sponsor
            if p.get("visa") != "US citizen/visa only":
                jobs[str(p["id"])] = Job(str(p["id"]), p["title"].strip(), p.get("location") or "",
                                         "https://www.ycombinator.com" + p["url"], p, p.get("companyName") or "")
    return list(jobs.values())


def _yc_detail(c, job):
    j = _yc_page(job.url.removeprefix("https://www.ycombinator.com"))["job"]
    lines = [f"Visa: {j.get('visa')}", f"Experience: {j.get('minExperience')}"] + (j.get("description") or "").splitlines()
    return "".join(f"<p>{html.escape(x)}</p>" for x in lines if x and x.strip())


def _builtin_list(c):
    # board is a comma list of built in job pages, "data-analytics" or "austin/data-analytics"; only the last day's posts
    jobs = {}
    for path in c["board"].split(","):
        for n in range(1, 11):
            page = http("GET", f"https://builtin.com/jobs/{path.strip()}", headers={"Accept": "text/html"},
                        params={"daysSinceUpdated": 1, **({"page": n} if n > 1 else {})}).text
            for card in page.split(' id="job-card-')[1:]:
                m = re.search(r'href="(/job/[^"]+/(\d+))"[^>]*data-id="job-card-title"[^>]*>([^<]+)<', card)
                if not m:
                    continue
                co = re.search(r'data-id="company-title"[^>]*><span>([^<]+)<', card)
                where = re.search(r'fa-location-dot.*?<span class="font-barlow text-gray-04([^>]*)>([^<]+)<', card, re.S)
                # jobs in several places list them in a tooltip, plano tx can show up as mexico
                many = re.findall(r">([^<>]+)</div>", html.unescape(where[1])) if where else []
                many = [x for x in many if x.endswith("USA")] or many
                jobs[m[2]] = Job(m[2], html.unescape(m[3]).strip(), "; ".join(many) or (html.unescape(where[2]).strip() if where else ""),
                                 f"https://builtin.com{m[1]}", None, html.unescape(co[1]).strip() if co else "")
            if f"page={n + 1}" not in page:
                break
    return list(jobs.values())


def _collabera_list(c):
    # ten a page, late posts carry old dates so read them all
    jobs = {}
    for n in range(1, 400):
        page = http("GET", "https://www.collabera.com/job-search/", headers={"Accept": "text/html"},
                    params={"q": n} if n > 1 else {}).text
        for m in re.finditer(r'job-description/\?post=(\d+)">.*?<h5[^>]*>([^<]+)</h5>.*?job-bold">([^<]*)<', page, re.S):
            where = re.sub(r",\s*US$", "", html.unescape(m[3]).strip())
            jobs[m[1]] = Job(m[1], html.unescape(m[2]).strip(), where,
                             f"https://www.collabera.com/job-description/?post={m[1]}")
        if f"&q={n + 1}'" not in page:
            break
    return list(jobs.values())


def _collabera_detail(c, job):
    page = http("GET", job.url, headers={"Accept": "text/html"}).text
    start = page.find('card-body dots_point">')
    if start < 0:
        return ""
    end = page.find('class="col-md-5', start)
    return page[start + len('card-body dots_point">'):page.rfind("</div>", start, end if end > 0 else len(page))]


def _wp_type(c):
    return (c.get("overrides") or {}).get("wp_type", "job-listings")

US_PLACE = re.compile(r"(?:^|, *)(alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois"
                      r"|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana"
                      r"|nebraska|nevada|new hampshire|new jersey|new mexico|new york|north carolina|north dakota|ohio|oklahoma|oregon"
                      r"|pennsylvania|rhode island|south carolina|south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia"
                      r"|wisconsin|wyoming|district of columbia|usa|united states)$", re.I)


def _wpjobs_list(c):
    # wordpress job manager sites, board is the site address
    jobs = []
    for n in range(1, 200):
        rows = http("GET", f"https://{c['board']}/wp-json/wp/v2/{_wp_type(c)}",
                    params={"per_page": 100, "page": n, "_fields": "id,link,title,slug,meta._job_location,date_gmt,class_list"}).json()
        for r in rows:
            title = html.unescape(r["title"]["rendered"]).strip()
            where = (r.get("meta") or {}).get("_job_location") or ""
            # some only name the place in the slug, "order-picker-lexington-ky"
            rest = (r.get("slug") or "")[len(re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")) + 1:]
            m = not where and re.fullmatch(r"([a-z-]+)-([a-z]{2})", rest)
            # harnham lists uk jobs as "Bath, Somerset", with no country
            if (c.get("overrides") or {}).get("us_only") and not US_PLACE.search(where):
                continue
            # the post keeps the date the job first went up, even when it shows on the site later
            raw = {"postDate": r["date_gmt"] + "+00:00"} if r.get("date_gmt") else {}
            if any("temporary" in k or "contract" in k for k in r.get("class_list") or [] if k.startswith("job-type-")):
                raw["contract"] = True
            jobs.append(Job(str(r["id"]), title, f"{m[1].replace('-', ' ').title()}, {m[2].upper()}" if m else where, r["link"], raw))
        if len(rows) < 100 or (c.get("newest") and len(jobs) >= c["newest"]):
            break
    return jobs

def _wpjobs_detail(c, job):
    body = http("GET", f"https://{c['board']}/wp-json/wp/v2/{_wp_type(c)}/{job.id}",
                params={"_fields": "content"}).json()["content"]["rendered"]
    # the job type sits in a tag, not in the posting
    return ("<p>Job type: Temporary/Contract</p>" if (job.raw or {}).get("contract") else "") + body

def _flight_texts(flight):
    # rows are id:json lines or id:T<byte length>,text with no line break after
    b, pos, texts = flight.encode(), 0, {}
    row = re.compile(rb"([0-9a-f]*):(?:T([0-9a-f]+),)?")
    while pos < len(b):
        m = row.match(b, pos)
        if not m:
            break
        if m[2]:
            texts[m[1].decode()] = b[m.end():m.end() + int(m[2], 16)].decode(errors="ignore")
            pos = m.end() + int(m[2], 16)
        else:
            nl = b.find(b"\n", m.end())
            pos = len(b) if nl < 0 else nl + 1
    return texts

def _motion_list(c):
    # the full board has no date order, these three cover data and analyst work
    jobs = {}
    for s in ("data-analyst", "business-analyst", "data-engineering"):
        start = 0
        while start < 400:
            page = http("GET", "https://motionrecruitment.com/tech-jobs", headers={"Accept": "text/html"},
                        params={"specialties": s, **({"start": start} if start else {})}).text
            flight = "".join(json.loads(m[1]) for m in re.finditer(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', page))
            at = flight.find('{"total":')
            if at < 0:
                break
            ds, _ = json.JSONDecoder().raw_decode(flight, at)
            texts = _flight_texts(flight)
            for r in ds["data"]:
                a = r.get("address") or {}
                ref = re.fullmatch(r"\$(\w+)", r.get("description") or "")
                if ref:
                    r["description"] = texts.get(ref[1], "")
                jobs[str(r["id"])] = Job(str(r["id"]), html.unescape(r["title"]).strip(),
                                         ", ".join(x for x in (a.get("city"), a.get("state")) if x), r["url"], r)
            start += 20
            if start >= ds["total"]:
                break
    return list(jobs.values())

def _cybercoders_list(c):
    jobs = []
    for n in range(1, 100):
        d = http("GET", "https://www.cybercoders.com/ccv5-jobs/search",
                 params={"rows": 100, "page": n, "sortType": "date", "buid": 1}).json()
        for r in d["jobs"]:
            where = "; ".join(f"{a}, {b}" for a, b in zip(r.get("City") or [], r.get("StateCode") or []))
            jobs.append(Job(str(r["Id"]), (r.get("JobTitleThirdParty") or r.get("jobTitle") or "").strip(), where,
                            f"https://www.cybercoders.com/{r['JobURL']}"))
        if n * 100 >= d["numFound"]:
            break
    return jobs

def _cybercoders_detail(c, job):
    return http("GET", "https://www.cybercoders.com/ccv5-jobs/details", params={"id": job.id, "buid": 1}).json().get("description") or ""

def _judge_list(c):
    # all it and distribution jobs, late posts carry old dates
    jobs = []
    for n in range(200):
        body = {"payload": {"categories": ["InformationTechnology", "Distribution"], "countries": "USA",
                            "geo": [{"distance": "", "latLong": [0], "location": ""}], "query": "", "states": "",
                            "type": ["Any"], "page": n, "remote": False}}
        d = json.loads(http("POST", "https://www.judge.com/wp-admin/admin-ajax.php?action=jdg_get_jobs", json=body).json())
        jobs += [Job(str(h["jobOrderId"]), h["title"].strip(), h.get("location") or "",
                     f"https://www.judge.com/jobs/details/{h['jobOrderId']}/", h) for h in d["hits"]]
        if (n + 1) * d["size"] >= d["total"]:
            break
    return jobs

def _jobdiva_list(c):
    # the feed firms embed on their own sites, board is the portal key
    text = http("GET", "https://www1.jobdiva.com/candidates/myjobs/getportaljobs.jsp",
                params={"a": c["board"], "noofjobs": 10000}, timeout=90).text
    jobs = []
    # some feeds are not valid xml, so read each field on its own
    for x in re.findall(r"<job>(.*?)</job>", text, re.S):
        def get(k):
            m = re.search(rf"<{k}>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</{k}>", x, re.S)
            return m[1].strip() if m else ""
        # "NY - New York" reads better the usual way round
        where = re.sub(r"^([A-Z]{2}) - (.+)$", r"\2, \1", get("location"))
        jobs.append(Job(get("jobdivaid"), html.unescape(get("title")), where, get("portal_url"), {"description": get("jobdescription")}))
    return jobs

def _catsone_list(c):
    # cats portals list every opening on one page, board is host/careers/<id>
    page = http("GET", f"https://{c['board']}", headers={"Accept": "text/html"}).text
    host = c["board"].split("/")[0]
    return [Job(m[2], html.unescape(m[3]).strip(), html.unescape(m[4]).strip(), f"https://{host}{m[1]}")
            for m in re.finditer(r'href="(/careers/\d+/jobs/(\d+)[^"]*)".*?title-cell">([^<]*)<.*?data-label="Location">([^<]*)<', page, re.S)]

def _catsone_detail(c, job):
    page = http("GET", job.url, headers={"Accept": "text/html"}).text
    m = re.search(r'<div class="job-description">(.*?)(?:<a[^>]*class="btn|<div class="similar-jobs)', page, re.S)
    return m[1] if m else ""

def _calance_list(c):
    # a lotus notes site, one table row per opening
    page = http("GET", "https://www.calancejobs.com/bcsijobs.nsf/view-byTitle?openview&ExpandView&count=2000",
                headers={"Accept": "text/html"}).text
    jobs = []
    for row in re.findall(r'<tr valign="top">(.*?)</tr>', page, re.S):
        m = re.search(r"/bcsijobs\.nsf/o/(\d+)\?OpenDocument[^>]*>([^<]+)<", row)
        cells = [re.sub(r"<[^>]+>|\s+", " ", x).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if m:
            where = re.sub(r"\s+,", ",", html.unescape(cells[-1] if cells else ""))
            jobs.append(Job(m[1], html.unescape(m[2]).strip(), where,
                            f"https://www.calancejobs.com/bcsijobs.nsf/o/{m[1]}?OpenDocument&s=web"))
    return jobs

def _calance_detail(c, job):
    page = http("GET", job.url, headers={"Accept": "text/html"}).text
    return page[page.find("Job Title"):] if "Job Title" in page else page

def _solomonpage_list(c):
    rows = http("GET", "https://opportunities.solomonpage.com/api/jobs", timeout=60).json()
    return [Job(str(r["id"]), (r.get("title") or "").strip(), r.get("metro") or r.get("location") or "",
                f"https://opportunities.solomonpage.com/job/{r['id']}", r) for r in rows]

def _wpjb_list(c):
    # wp job board sites, twenty a page sorted by title, board is host/jobs
    jobs = {}
    for n in range(1, 200):
        page = http("GET", f"https://{c['board']}/" + (f"page/{n}/" if n > 1 else ""), headers={"Accept": "text/html"}).text
        rows = re.findall(r'<a href="([^"]+)" class="wpjb-job_title[^"]*">([^<]+)</a>(.*?)(?=class="wpjb-job_title|$)', page, re.S)
        for url, title, rest in rows:
            where = re.search(r'wpjb-icon-location">([^<]*)<', rest)
            jid = (re.search(r"-(\d+)/?$", url) or [None, url])[1]
            jobs[jid] = Job(jid, html.unescape(title).strip(), html.unescape(where[1]).strip() if where else "", url)
        if not rows:
            break
    return list(jobs.values())

def _wpjb_detail(c, job):
    page = http("GET", job.url, headers={"Accept": "text/html"}).text
    for block in re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', page, re.S):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("description"):
            return data["description"]
    return ""

def _s3_list(c):
    # every opening is in the page data, the page only shows 24 at a time
    # the server names no charset, it is utf-8
    page = http("GET", "https://strategicstaff.com/careers/jobs/", headers={"Accept": "text/html"}).content.decode("utf-8", "ignore")
    flight = "".join(json.loads(m[1]) for m in re.finditer(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', page))
    jobs = {}
    for m in re.finditer(r'\{"id":"(\d+)","slug":"([^"]+)","title":"((?:[^"\\]|\\.)*)"', flight):
        r, _ = json.JSONDecoder().raw_decode(flight, m.start())
        where = ", ".join(x for x in (r.get("city"), r.get("state"), r.get("countryName")) if x)
        jobs[r["id"]] = Job(r["id"], html.unescape(r["title"]).strip(), where,
                            f"https://strategicstaff.com/careers/job/{r['slug']}/")
    return list(jobs.values())

def _vaco_call(method, params):
    # the site's own search, a public salesforce page
    return http("POST", "https://jobs.vaco.com/webruntime/api/apex/execute", timeout=60,
                params={"language": "en-US", "asGuest": "true", "htmlEncode": "false"},
                json={"namespace": "", "classname": "@udd/01pWj00000fO0qb", "method": method, "isContinuation": False,
                      "params": params, "cacheable": False}).json()["returnValue"]

def _bpats_place(r):
    return ", ".join(x for x in (r.get("Address__City__s"), r.get("Address__StateCode__s"), r.get("Address__CountryCode__s")) if x)

def _vaco_list(c):
    jobs = {}
    for n in range(1, 100):
        data = _vaco_call("getJobs_paginated", {"filterDataString": json.dumps({
            "companyName": "", "sortBy": "DESC", "pageNumber": n, "pageSize": 100, "includeURLSlug": True, "getJobCount": True,
            "locationKey": "", "locationSearchType": "in_city_or_state", "searchRadius": 10, "radiusUnit": "mi",
            "locationType": [], "employmentType": [], "industryType": [], "locale": "en-US"})})
        rows = data["jobs"]
        for r in rows:
            slug = (data.get("urlSlugs") or {}).get(r["Id"]) or r["Id"]
            jobs[r["Id"]] = Job(r["Id"], html.unescape(r.get("bpats__Job_Title__c") or r["Name"]).strip(), _bpats_place(r),
                                f"https://jobs.vaco.com/job/{slug}")
        if len(rows) < 100:
            break
    return list(jobs.values())

def _vaco_detail(c, job):
    return _vaco_call("getIndividualJob", {"params": {"jobId": job.id, "locale": "en-US"}}).get("bpats__Job_Description__c") or ""

def _burtch_list(c):
    # salesforce wants the page's current build ids back with the request
    page = unquote(http("GET", "https://jobs.burtchworks.com/s/job-board", headers={"Accept": "text/html"}).text)
    build = re.search(r'"fwuid":"([^"]+)"', page)[1]
    app = "APPLICATION@markup://siteforce:communityApp"
    loaded = re.search(rf'"{app}":"([^"]+)"', page)[1]
    call = {"id": "1;a", "descriptor": "aura://ApexActionController/ACTION$execute", "callingDescriptor": "UNKNOWN",
            "params": {"namespace": "bpats", "classname": "ATS_ExternalJobListController", "method": "getExternalJobs",
                       "params": {}, "cacheable": False, "isContinuation": False}}
    context = {"mode": "PROD", "fwuid": build, "app": "siteforce:communityApp", "loaded": {app: loaded}, "dn": [], "globals": {}, "uad": True}
    data = http("POST", "https://jobs.burtchworks.com/s/sfsites/aura?r=1&aura.ApexAction.execute=1", timeout=60, data={
        "message": json.dumps({"actions": [call]}), "aura.context": json.dumps(context),
        "aura.pageURI": "/s/job-board", "aura.token": "null"}).json()
    jobs = []
    for r in data["actions"][0]["returnValue"]["returnValue"]["jobDetails"]:
        r = r["jobDetails"]
        text = r.get("bpats__Job_Description__c") or ""
        jobs.append(Job(r["Id"], html.unescape(r.get("bpats__Job_Title__c") or r["Name"]).strip(), _bpats_place(r),
                        f"https://jobs.burtchworks.com/s/job-board?jobId={r['Id']}", {"description": text}))
    return jobs

SGA_JOBS = "https://www.sgainc.com/api/jobsvc/v1/jobs"

def _sga_list(c):
    rows = http("GET", f"{SGA_JOBS}/recent-open-roles").json()["top_results"]
    return [Job(r["reference"], r["title"].strip(), ", ".join(x for x in (r.get("city"), r.get("state")) if x),
                f"https://www.sgainc.com/job-search/{r['reference']}") for r in rows]

def _sga_detail(c, job):
    # markdown with escaped symbols
    text = http("GET", f"{SGA_JOBS}/role/{job.id}").json().get("description") or ""
    text = re.sub(r"(?m)^\s*\* ", "- ", re.sub(r"\\+(?=\W)|\*\*", "", text))
    return html.escape(text).replace("\n", "<br>")

ADP = "https://workforcenow.adp.com/mascsr/default/"


def _adp_params(c):
    # board is the cid in the careers link, plus /ccId where a company has more than one career center
    cid, _, center = c["board"].partition("/")
    return {"cid": cid, "ccId": center or "19000101_000001", "lang": "en_US", "locale": "en_US"}


def _adp_list(c):
    params, jobs = _adp_params(c), {}
    link = f"{ADP}mdf/recruitment/recruitment.html?cid={params['cid']}&ccId={params['ccId']}&lang=en_US&jobId="
    skip = 0
    while skip < _cap(c):
        # 20 a page whatever is asked for
        data = http("GET", f"{ADP}careercenter/public/events/staffing/v1/job-requisitions",
                    params={**params, "$top": 20, "$skip": skip}).json()
        posts = data["jobRequisitions"]
        for p in posts:
            places = ((x.get("nameCode") or {}).get("shortName", "").strip() for x in p.get("requisitionLocations") or [])
            number = next((f.get("stringValue") for f in (p.get("customFieldGroup") or {}).get("stringFields") or []
                           if f["nameCode"]["codeValue"] == "ExternalJobID"), None)
            jobs[p["itemID"]] = Job(p["itemID"], p["requisitionTitle"].strip(), "; ".join(x for x in places if x), link + (number or ""), p)
        skip += 20
        if not posts or skip >= data["meta"]["totalNumber"]:
            break
    return sorted(jobs.values(), key=lambda j: j.raw.get("postDate") or "", reverse=True)


def _adp_detail(c, job):
    data = http("GET", f"{ADP}careercenter/public/events/staffing/v1/job-requisitions/{job.id}", params=_adp_params(c)).json()
    pay = job.raw.get("payGradeRange") or {}
    low, high = ((pay.get(k) or {}).get("amountValue") for k in ("minimumRate", "maximumRate"))
    return _pay_line(low, high) + (data.get("requisitionDescription") or "")


def _eog_list(c):
    page = http("GET", "https://careers.eogresources.com/process_jobsearch.asp", headers={"Accept": "text/html"}).text
    rows = re.findall(r'class="coloredlink bold"\s+href="jobdetails\.asp\?jo_num=(\d+)[^"]*">(.*?)</a>\s*<div[^>]*>(.*?)</div>', page, re.S)
    return [Job(n, html.unescape(title.strip()), " ".join(where.split()), f"https://careers.eogresources.com/jobdetails.asp?jo_num={n}")
            for n, title, where in rows]


def _eog_detail(c, job):
    page = http("GET", job.url, headers={"Accept": "text/html"}).text
    # their json has raw line breaks in it
    m = re.search(r'"description"\s*:\s*("(?:[^"\\]|\\.)*")', page)
    return json.loads(m[1], strict=False) if m else ""


def _applicantstack_list(c):
    page = http("GET", f"https://{c['board']}.applicantstack.com/x/openings", headers={"Accept": "text/html"}).text
    rows = re.findall(r'<a href="([^"]+/x/detail/(\w+))">(.*?)</a></td><td[^>]*>(.*?)</td>', page, re.S)
    return [Job(jid, html.unescape(title.strip()), html.unescape(where.strip()), url) for url, jid, title, where in rows]


LIST = {"greenhouse": _greenhouse_list, "lever": _lever_list, "ashby": _ashby_list, "workday": _workday_list,
        "ukg": _ukg_list, "workable": _workable_list, "oracle": _oracle_list, "smartrecruiters": _smartrecruiters_list,
        "consider": _consider_list, "getro": _getro_list, "jibe": _jibe_list, "eightfold": _eightfold_list,
        "rss": _rss_list, "amazon": _amazon_list, "phenom": _phenom_list, "sfxml": _sfxml_list, "bamboohr": _bamboohr_list, "sitemap": _sitemap_list, "icims": _icims_list, "rippling": _rippling_list, "selectminds": _selectminds_list,
        "paylocity": _paylocity_list, "recruitee": _recruitee_list, "jazzhr": _jazzhr_list, "avature": _avature_list, "taleo": _taleo_list, "email": _email_list, "inbox": _inbox_list, "wpgh": _wpgh_list, "jobvite": _jobvite_list, "pinpoint": _pinpoint_list, "dejobs": _dejobs_list, "csod": _csod_list, "tbe": _tbe_list, "yc": _yc_list, "builtin": _builtin_list, "collabera": _collabera_list, "wpjobs": _wpjobs_list, "motion": _motion_list, "cybercoders": _cybercoders_list, "judge": _judge_list, "jobdiva": _jobdiva_list, "catsone": _catsone_list, "calance": _calance_list, "solomonpage": _solomonpage_list, "wpjb": _wpjb_list, "s3": _s3_list, "vaco": _vaco_list, "burtch": _burtch_list, "sga": _sga_list, "snaphop": _snaphop_list, "rmk": _rmk_list, "adp": _adp_list, "eog": _eog_list, "applicantstack": _applicantstack_list, "hibob": _hibob_list, "teamtailor": _teamtailor_list}
DETAIL = {"greenhouse": _greenhouse_detail, "lever": _lever_detail, "ashby": _ashby_detail, "workday": _workday_detail,
          "ukg": _ukg_detail, "workable": _workable_detail, "oracle": _oracle_detail,
          "smartrecruiters": _smartrecruiters_detail, "consider": _consider_detail, "getro": _getro_detail,
          "jibe": _jibe_detail, "eightfold": _eightfold_detail, "rss": _rss_detail,
          "amazon": _amazon_detail, "phenom": _phenom_detail, "sfxml": _sfxml_detail, "bamboohr": _bamboohr_detail, "sitemap": _sitemap_detail, "icims": _icims_detail, "rippling": _rippling_detail, "selectminds": _selectminds_detail,
          "paylocity": _sitemap_detail, "recruitee": _rss_detail, "jazzhr": _sitemap_detail, "avature": _avature_detail, "taleo": _taleo_detail, "email": lambda c, job: "", "inbox": lambda c, job: "", "wpgh": _wpgh_detail, "jobvite": _sitemap_detail, "pinpoint": _rss_detail, "dejobs": _rss_detail, "csod": _rss_detail, "tbe": _tbe_detail, "yc": _yc_detail, "builtin": _sitemap_detail, "collabera": _collabera_detail, "wpjobs": _wpjobs_detail, "cybercoders": _cybercoders_detail, "catsone": _catsone_detail, "calance": _calance_detail, "wpjb": _wpjb_detail, "s3": _wpjb_detail, "vaco": _vaco_detail, "burtch": lambda c, job: job.raw.get("description") or "", "sga": _sga_detail, "solomonpage": lambda c, job: job.raw.get("description") or "", "jobdiva": lambda c, job: job.raw.get("description") or "", "judge": lambda c, job: job.raw.get("description") or "", "motion": lambda c, job: job.raw.get("description") or "", "snaphop": _snaphop_detail, "rmk": _sitemap_detail, "adp": _adp_detail, "eog": _eog_detail, "applicantstack": _sitemap_detail, "hibob": lambda c, job: job.raw.get("description") or "", "teamtailor": lambda c, job: job.raw.get("description") or ""}


def fetch_list(company, newest=None):
    # newest: stop paging after this many, boards list newest first
    return LIST[company["platform"]]({**company, "newest": newest})


def peek(company):
    """Ids on the first page, or None where the board has no cheap first look."""
    return _workday_peek(company) if company["platform"] == "workday" else None


def fetch_detail(company, job):
    return DETAIL[company["platform"]](company, job)
