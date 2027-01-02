import html
import re

NUMBER_WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                "nine": 9, "ten": 10}
YEARS = re.compile(r"(?<!\d)(?<!\d\.)(\d{1,2}|" + "|".join(NUMBER_WORDS) + r")\s*\+?\]?\s*(?:\(\d{1,2}\)\s*\+?\s*)?"
                   r"(?:(?:-|–|to)\s*(?:\d{1,2}|" + "|".join(NUMBER_WORDS) + r")\s*\+?\s*)?"
                   r"(?:(?:or more|or greater|plus)\s+)?(?:\(\d{1,2}[^)\n]{0,8}\)\s*)?"
                   # "5-years of experience", not "4-year degree"
                   r"(?:-(?=years?\s+(?:of\s+)?(?:relevant|minimum|experience|work|professional)))?(?:(?:years?|yrs?)\b|(?=\s+of\s+experience))", re.I)
# "$115, 000" shows up with a stray space after the comma
NUM = r"(?:\d{1,3}(?:,\s?\d{3})+|\d+)(?:\.\d+)?"
UNIT = r"(?:(?:/|\bper\b|\ban?\b)\s*(?P<{0}>hr|hour|h|year|yr|annum|week|wk|month|day)s?\b|\b(?P<{0}x>hourly|annually|annual|yearly|weekly|monthly)\b)"
_BETWEEN = r"(?:\s*USD)?(?:\s*(?:/|\bper\b|\ban?\b)\s*(?:hr|hour|year|yr|annum)\b\.?)?\s*(?:-|–|—|\bto\b|\band\b(?=\s*\$))\s*"
PAY = re.compile(rf"\$\s?{NUM}\s*(?:[kK]\b)?(?:{_BETWEEN}(?:USD\s*)?\$?\s?{NUM}\s*(?:[kK]\b)?)?")
# "100K-150K Annually" and "80,000.00 - 95,000.00 USD Annual" have no dollar sign
PAY_BARE = re.compile(rf"(?<![\d$.,])(?:USD\s*)?{NUM}\s*(?:[kK]\b)?\s*(?:-|–|—|\bto\b)\s*(?:USD\s*)?{NUM}\s*(?:[kK]\b)?(?=\s*(?:USD\b|{UNIT.format('b')}))", re.I)
PAY_WORD = re.compile(r"\b(pay|rate|salary|compensation|wages?|hourly|range)\b", re.I)
PAY_UNIT = re.compile(rf"^[\s*().]*(?:USD|US dollars)?[\s*().,]*{UNIT.format('u')}", re.I)
UNITS = {"h": "an hour", "y": "a year", "a": "a year", "w": "a week", "m": "a month", "d": "a day"}


def _matches(terms, text, flags=re.I):
    # codes like CAN and IND only count in capitals, not "can" or "ind"
    return [t for t in terms if re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", text, 0 if t.isupper() else flags)]


ROLES = ["analyst", "engineer", "developer", "specialist", "associate", "planner", "coordinator", "buyer", "steward", "intern",
         "internship", "co-op", "technician", "consultant"]
# gis data entry and gis technician jobs are real entry gis work
GIS_OK = ["data entry", "technician"]
# engineers and developers only count for data work, not "Data Center Engineer" style titles
BUILDERS = ["engineer", "developer"]
DATA_DOMAINS = ["data", "analytics", "bi", "business intelligence", "etl", "sql", "reporting", "power bi", "tableau",
                "database", "data warehouse", "visualization", "gis"]
# applied ai work like llm apps, rag and agents, not machine learning research
AI_DOMAINS = ["ai", "genai", "gen ai", "generative ai", "llm", "llms", "rag", "agentic", "artificial intelligence"]
# associates, specialists and interns are too broad for words like operations or product
CORE_DOMAINS = DATA_DOMAINS + ["supply chain", "demand", "procurement", "sourcing",
                               "pricing", "information systems", "s&op", "insights"]
WORK = ["business intelligence", "analytics",
        "data analysis", "data engineering"]
# data tools from the resume
SKILLS = ["sql", "python", "power bi", "power query", "dax", "tableau", "looker", "snowflake", "etl", "pandas", "postgresql",
          "sql server", "bigquery", "airflow", "dbt", "kafka", "gis", "esri", "qgis", "postgis", "arcgis", "databricks",
          # "employees spark the innovation" is not the tool
          "alteryx", "(?-i:Spark)", "pyspark", "redshift", "azure data factory", "synapse", "mysql", "qlik", "ssrs", "ssis",
          "spotfire", "aws", "azure", "gcp", "google cloud"]
# a bare "R" is too common a letter, only clear uses count
R_TOOL = re.compile(r"\bRStudio\b|\bR (programming|language|studio)\b|(?<![\w&-])R\s*/|/\s*R(?![\w&'-])")
# core software languages; C and Go only count next to another language or the word programming
LANGS = re.compile(r"C\+\+|C#|\bJava\b(?!\s*[Ss]cript)|\bJavaScript\b|\bTypeScript\b|\bGolang\b|\bRust\b|\bKotlin\b"
                   r"|(?<![\w-])C(?![\w+#-])|(?<![\w-])Go(?![\w-])")
SOFT = re.compile(r"prefer|nice to have|a plus|bonus|desired|ideally|familiarity|exposure", re.I)
# outsourcing firms that staff us roles from abroad; never followed, whatever their board says
OFFSHORE = re.compile(r"accenture|capgemini|cognizant|infosys|wipro|tata consultancy|\btcs\b|hcl|tech mahindra|ltimindtree|mindtree"
                      r"|larsen|\blti\b|mphasis|hexaware|virtusa|ntt data|persistent systems|zensar|birlasoft|coforge|genpact"
                      r"|\bexl\b|exlservice|\bwns\b|mu sigma|tiger analytics|latentview|fractal|igate|syntel|mastech|\bust\b|ust global"
                      r"|sutherland|firstsource|concentrix|teleperformance|dxc|kyndryl|\bcgi\b|epam|sonata software|cyient|tredence"
                      r"|sigmoid|course5|quess|happiest minds|kpit|nagarro|globallogic|itc infotech|sasken|mindtree", re.I)


def offshore(name):
    return bool(OFFSHORE.search(name or ""))


TERRITORIES = re.compile(r"puerto rico|guam|virgin islands|american samoa|mariana islands|\bPR\b(?=,? (US|USA|United States)\b|$)", re.I)
PARTS = re.compile(r"\s[-–—|/]\s|[,()|:–—]")
LEVEL = re.compile(r"\b([ivx]+|\d+|jr\.?|junior|entry[- ]level|level \w+)\b", re.I)


def _excluded(title, f):
    hits = _matches(f["title_exclude"], title)
    if _matches(["gis"], title):
        hits = [h for h in hits if h not in GIS_OK]
    return hits


def _roles(title, f):
    """Yields (role, matched) for each role word, matched when a domain word sits with it."""
    if _excluded(title, f):
        return
    parts = [p.strip() for p in PARTS.split(title) if p.strip()]
    for part in parts:
        roles = [r.lower() for r in _matches(ROLES, part)]
        # "Analyst, Supply Chain Planning": a role on its own takes its domain from the other parts
        alone = LEVEL.sub("", part).strip(" .").lower() in roles
        for role in roles:
            if role in BUILDERS:
                # ai engineer roles paused for now, put AI_DOMAINS back to resume
                # yield role, any(_matches(DATA_DOMAINS + AI_DOMAINS, p) for p in (parts if alone else [part]))
                yield role, any(_matches(DATA_DOMAINS, p) for p in (parts if alone else [part]))
            else:
                yield role, bool(_matches(f["title_include"] if role in ("analyst", "planner") else CORE_DOMAINS, title))


DATA_ENGINEER = re.compile(r"\b(data|analytics|etl|databases?|cloud|snowflake|databricks|big data|warehouse|bi|business intelligence)\b.*\bengineers?\b", re.I)


def senior_data_engineer(title):
    return bool(DATA_ENGINEER.search(title) and re.search(r"\b(senior|sr)\b", title, re.I)
                and not re.search(r"\b(mid|junior|jr)\b", title, re.I))


GIS = re.compile(r"\bgis\b", re.I)


def max_years(title):
    return 2 if GIS.search(title) else 3


def gis_senior(title):
    return bool(GIS.search(title) and (re.search(r"\b(senior|sr|staff|lead|principal|advanced|supervisor|manager|director|head)\b", title, re.I)
                                       or re.search(r"\b(III|IV|V|VI)\b", title)))


def title_ok(title, f):
    # some titles name only the work, like "Financial Planning and Analysis"
    work = not _excluded(title, f) and _matches(WORK, title)
    return bool(work) or any(ok for _, ok in _roles(title, f))


WIDE = ["associate", "specialist", "consultant", "coordinator", "intern", "internship", "co-op"]
# wide roles need a data, supply chain or markets word; "wealth", "sales" or "research" alone pull in advisors, retail and lab work
WIDE_DOMAINS = CORE_DOMAINS + ["investment", "investments", "portfolio", "capital markets", "trading", "quantitative", "valuation",
                               "derivatives", "inventory", "logistics", "materials", "planning", "settlements", "structuring",
                               "fundamentals", "commodity", "commodities", "revenue", "credit", "risk"]


def title_wide(title, f):
    # "Associate, Tax-Driven Investments" never says analyst, its posting has to name a real data tool
    return (not title_ok(title, f) and bool(_matches(WIDE_DOMAINS, title))
            and any(r in WIDE for r, _ in _roles(title, f)))


def title_maybe(title, f):
    # an analyst title without a known domain, worth reading the description for
    return not title_ok(title, f) and (any(r == "analyst" for r, _ in _roles(title, f)) or title_wide(title, f))


# excel-only roles are wanted too, a bare "access" is too common a word
OFFICE = ["excel", "sap", "oracle", "microsoft access", "ms access"]
# longest first so "sql server" wins over "sql"
TOOLS = re.compile(r"(?<!\w)(?:" + "|".join(sorted(SKILLS + OFFICE, key=len, reverse=True)) + r")(?!\w)", re.I)


def skills_ok(text, office=True):
    return bool(R_TOOL.search(text)) or (office and any(re.search(rf"(?<!\w){s}(?!\w)", text, re.I) for s in OFFICE)) or any(re.search(rf"(?<!\w){s}(?!\w)", text, re.I) for s in SKILLS)


def software_required(text):
    """The first required line asking for a core software language like Java or C++, or None."""
    for s in (s for line in _required_lines(text) for s in _sentences(line)):
        hits = LANGS.findall(s)
        if not hits or SOFT.search(s):
            continue
        if set(hits) <= {"C", "Go"} and not re.search(r"programming|languages?|coding", s, re.I):
            continue
        # an extra language next to python or sql is fine
        if skills_ok(s, office=False):
            continue
        return s
    return None


def _us_marked(place, f):
    allowed = f["locations_allowed"]
    # two-letter state codes only count in capitals
    codes = [t for t in allowed if len(t) == 2 and t.isupper()]
    names = [t for t in allowed if t not in codes]
    # "(DE)" style country codes are not states
    return bool(_matches(names, place) or _matches(codes, re.sub(r"\([A-Z]{2}\)", "", place), 0))


# state codes that are also country codes
TWIN_CODES = {"IN", "CA", "DE", "AR", "CO", "MA", "PA", "ID", "IL", "GA", "SC", "AL", "MD", "ME", "MN", "MT", "NE", "SD", "VA"}


US_TOWNS = re.compile(r"\s*(dublin, ca|lebanon, (pa|in)|north wales, pa)\b", re.I)


def _place_ok(place, f):
    if US_TOWNS.match(place):
        return True
    # territories often say "United States" too
    if TERRITORIES.search(place):
        return False
    # "IN-Pune", "CA-Ontario-Toronto": a leading code is a country, only US- is ours
    m = re.match(r"\s*([A-Z]{3})( - |-)\S", place)
    if m:
        return m.group(1) == "USA"
    m = re.match(r"\s*([A-Z]{2})( - |-)\S", place)
    if m:
        # "TX - San Angelo" is a state, "IN - Bengaluru, India" is not Indiana
        # and "IN-INDIANAPOLIS, 220 VIRGINIA AVE" with a street is
        sure = m.group(2) == " - " or m.group(1) not in TWIN_CODES or re.search(r",\s*\d+ ", place)
        state = sure and m.group(1) in f["locations_allowed"] and not _matches(f["locations_blocked"], place)
        return m.group(1) == "US" or state
    # "King Abdullah Economic City, 02": us states are letters, never numbered regions
    if re.search(r",\s*\d{1,3}\s*$", place):
        return False
    # "Kulim, 02 (MY)", "London (GB)": a bracketed code is a country too
    m = re.search(r"\(([A-Z]{2})\)", place)
    if m:
        return m.group(1) == "US"
    if not _matches(f["locations_blocked"], place):
        return True
    # "Mexicali, Baja California, Mexico" ends in the country
    tail = place.split(",")[-1]
    if _matches(f["locations_blocked"], tail) and not _us_marked(tail, f):
        return False
    # "Dublin, OH" is ours, but in "Bangalore, IN" or "Toronto, CA" the code is a country, not a state
    return _us_marked(place, {**f, "locations_allowed": [t for t in f["locations_allowed"] if t not in TWIN_CODES]})


def _places(location):
    return [p for p in re.split(r"[;|]", location) if p.strip()]


def location_ok(location, f):
    places = _places(location)
    if not places:
        return True
    # any foreign place means the role can be filled abroad, so "Austin, TX; Bangalore, India" is out
    return all(_place_ok(p, f) for p in places)


WHERE = re.compile(r"based in|located in|work location|job location|location:|onsite in|on-site in|hybrid in|remote in|this (role|position) (is|will be|can be)", re.I)


def abroad(location, text, f):
    foreign = [t for t in f["locations_blocked"] if not t.startswith("(")]
    # "based in Houston or Bengaluru, India" can be filled abroad even with a us city listed
    for s in re.split(r"(?<=[.!?;])\s+|\n", text):
        if WHERE.search(s) and _matches(foreign, s):
            return True
    # a bare town like "Gratkorn" says nothing, so ask the description
    if any(_us_marked(p, f) or re.match(r"\s*US-", p) for p in _places(location)):
        return False
    names = [t for t in f["locations_allowed"] if not (len(t) == 2 and t.isupper())]
    us = _matches(names, text) or re.search(r"\bU\.?S\.?A?\b", text)
    # workday puts the full location on the first line, ", Philippines", while the body may still mention US work
    head = text.strip().split("\n", 1)[0]
    # a long first line is the company intro, not a place
    if len(head) < 200 and _matches(foreign, head) and not _us_marked(head, f):
        return True
    return bool(_matches(foreign, text)) and not us


def _clean(text):
    return " ".join(text.replace("’", "'").replace("‑", "-").split())


NEGATIVE = re.compile(r"\b(without|not|no|unable|cannot|can't|won't|never|ineligible|unavailable)\b", re.I)
VISA = re.compile(r"spons[oe]r|\bvisas?\b|\bh-?1-?b\b|\bopt\b(?![- ]?(out|in)\b)|\bcpt\b|stem opt|immigration|work permit", re.I)
# bank names like First Citizens and Citizens Bank are not citizenship
CITIZEN = re.compile(r"(?<!first )citizen(?!s (bank|financial))|green ?card|permanent resident|\bu\.?s\.? persons?\b|\bitar\b", re.I)
REQUIRED = re.compile(r"\b(must|required?|requires|requirement|only|need|needs|eligible|obtain)\b", re.I)
# "USC/GC" alone, a list that goes on to OPT or H1B is open
USC_GC = re.compile(r"\bUSC?\s*(/|,|&|and|or)\s*GC\b|\bGC\s*(/|,|&|and|or)\s*USC?\b")
OTHER_VISAS = re.compile(r"\bOPT\b|\bCPT\b|\bH-?[14]|\bTN\b|\bL2\b|any visa|all visa", re.I)
CLEARANCE = re.compile(r"security clearance|secret clearance|\bts/sci\b|public trust", re.I)
# equal opportunity and e-verify text mentions citizenship without restricting it
BOILERPLATE = re.compile(r"regard|discriminat|equal (employment )?opportunity|e-verify|\bi-9\b|protected"
                         # "employer sponsored health plan" is a benefit, not a visa
                         r"|sponsored (health|medical|dental|vision|benefit|insurance|plan|401|retirement|events?)"
                         # "support is not guaranteed, we may offer assistance" leaves it open
                         r"|not guaranteed", re.I)
STUDENT = re.compile(r"currently enrolled|current(ly)? (an? )?([\w-]+ ){0,3}(student|pursuing)"
                     r"|pursuing (an? |your |their )?(bachelor|master|undergrad|graduate|degree|ph\.?d|[bm]\.?s\b)"
                     r"|working towards? (an? |your )?(bachelor|master)|enrolled student|enrolled in (an undergraduate|higher education)"
                     r"|rising (junior|senior)|returning to school|enrolled in an? (accredited )?(university|college|degree)"
                     r"|expected graduation|graduation date|ongoing studies|fit your studies|student position", re.I)


def _sentences(text):
    text = re.sub(r"\bU\.\s?S\.(\s?A\.)?|\be\.g\.|\bi\.e\.", lambda m: m.group(0).replace(".", ""), text.replace("’", "'"))
    return [" ".join(s.split()) for s in re.split(r"(?<=[.!?;])\s+|\n", text) if s.strip()]


def dealbreakers(text, f):
    phrases = [p.lower() for p in f["dealbreakers"]]
    for s in _sentences(text):
        # "citizen, green card holder or protected individual" under itar is a bar, not an equal opportunity note
        itar = re.search(r"\bITAR\b|traffic in arms|export (control|regulation)", s, re.I) and re.search(r"\bmust be\b", s, re.I)
        if BOILERPLATE.search(s) and not itar:
            continue
        # an export license for controlled technology is not a visa
        if re.search(r"export licens", s, re.I) and not re.search(r"\bvisas?\b|h-?1-?b|immigra|employment (visa )?sponsorship", s, re.I):
            continue
        # the agency's name is not a citizenship rule
        s = re.sub(r"citizenship (and|&) immigration services?", "USCIS", s, flags=re.I)
        low = s.lower()
        # fair chance notices mention clearance too, and talen adds one about its nuclear plants to office jobs
        no_clearance = re.search(r"not required|no (security )?clearance|arrest (and|or) conviction"
                                 r"|roles supporting .{0,40}nuclear facilities", s, re.I)
        hit = next((p for p in phrases if p in low and not (no_clearance and "clearance" in p)), None)
        # "e.g. unable to provide visas" in a note about screening is an example, not this role
        example = not re.search(r"sponsor", s, re.I) and re.search(r"\be\.?g\b|for example", s, re.I)
        if not hit and VISA.search(s) and NEGATIVE.search(s) and not example:
            hit = "no sponsorship"
        # "sponsorship is offered exclusively for principal roles", "require unrestricted work authorization"
        if not hit and re.search(r"unrestricted (u\.?s\.? |us )?work authori|sponsor\w* .*\b(exclusively|only) (for|to) (principal|director|senior)", s, re.I):
            hit = "no sponsorship"
        if not hit and (CITIZEN.search(s) and REQUIRED.search(s) or USC_GC.search(s) and not OTHER_VISAS.search(text)):
            hit = "citizenship or green card required"
        if not hit and CLEARANCE.search(s) and not no_clearance:
            hit = "clearance"
        if hit:
            return [f"{hit}: {s[:120]}"]
    return []


def google_senior(company, title):
    # google's pages are closed to robots, so its level words stand in for the years
    return company.lower() == "google" and bool(re.search(r"\b(senior|sr|staff|lead|principal|manager|director|head)\b", title, re.I)
                                                or re.search(r"\b(III|IV|V|VI)\b", title))


# a graduation still ahead means a student program, the degree was finished may 2026
GRAD_AHEAD = re.compile(r"graduat\w*[^.\n]{0,40}\b20(2[7-9]|3\d)\b", re.I)


def student_only(title, text):
    return bool(re.search(r"\bintern(ship)?\b|co-op|\bsummer\b|\bstudent\b|apprentice", title, re.I)
                and (STUDENT.search(text) or GRAD_AHEAD.search(text)))


# "additional requirements" are still requirements, only extra qualifications are wishes
PREFERRED = re.compile(r"(preferred|desired) (qualifications?|skills|experience|requirements)|additional (qualifications?|skills|experience)"
                       r"|nice[- ]to[- ]haves?"
                       r"|bonus points|preferred:", re.I)
HEADING = re.compile(r"(additional requirements|required|basic|minimum|must[- ]haves?|qualifications|requirements|what you|who you|about you"
                     r"|your experience|experience|skills|education|responsibilities)\b", re.I)
HISTORY = re.compile(r"award|winn|history|founded|\bserv(e|es|ed|ing)\b|been in business|in business for|\bleaders?\b|anniversar|\b(our|a) legacy|celebrat"
                     r"|\bour \d|\bwe('ve| have)\b|company has", re.I)
GENERAL = re.compile(r"\s*(of\s+)?((professional|relevant|related|work|working|industry|progressive|full[- ]time|total"
                     r"|overall|prior|previous|practical|hands[- ]on|post[- ]graduate)\s+)*(experience|exp)\b"
                     # plain means nothing narrows it, "experience analyzing data" or "experience with SQL" is a skill
                     r"(?=\s*($|[.,;:)]|(is )?required|needed|minimum|or\b|and\b|in an? (similar|related|relevant|comparable)"
                     r"|in (the|this|a) (field|industry|role)))", re.I)
DEGREES = re.compile(r"bachelor|master|degree|\bBS\b|\bMS\b|equivalent", re.I)


REQUIRED_HEAD = re.compile(r"(Required|Minimum|Basic) (Qualifications|Requirements|Skills)")


def _split_lines(text):
    # headings glued to the line before, like "teamsPreferred Qualifications:"
    text = re.sub("additional requirements|" + PREFERRED.pattern, lambda m: "\n" + m.group(0), text.replace("’", "'"), flags=re.I)
    text = REQUIRED_HEAD.sub(lambda m: "\n" + m.group(0), text)
    # "desired" over a separate "preferred" list is the real ask
    desired_ask = re.search(r"^\W*preferred (qualifications?|skills|experience|requirements)", text, re.I | re.M) and not REQUIRED_HEAD.search(text)
    keep, wished, preferred = [], [], False
    for line in text.splitlines():
        s = line.strip(" -*•\t")
        m = PREFERRED.match(s)
        # "the preferred qualifications are a bonus" is a sentence, not a heading
        if m and not re.match(r"\s+(are|is) ", s[m.end():]):
            preferred = not (desired_ask and s.lower().startswith("desired"))
        else:
            if len(s) < 60 and HEADING.match(s) or REQUIRED_HEAD.match(s):
                preferred = False
            # staffing posts put "minimum 4 years" under preferred
            must = re.match(r"minimum\b.{0,12}\byears?\b|required\s*:", s, re.I) or re.search(r"(?<!not )\brequired\W*$", s, re.I)
            (wished if preferred and not must else keep).append(s)
    return keep, wished


def _required_lines(text):
    return _split_lines(text)[0]


# a stem opt job has to use the cs degree, so finance-only or other non-cs degrees and finance work are out
DEGREE_FIELD = re.compile(r"(bachelor'?s?|masters?'s?|master's|degree|\bB\.?[AS]\.?\b|\bM\.?S\.?\b|\bMBA\b)[^;]{0,30}?\b(?:in|of)\s+(.{0,160})", re.I)
NON_CS = re.compile(r"financ|accounting|business|economics|commerce|marketing|supply chain|logistics|operations management|human resources"
                    r"|health|nursing|communications|real estate|taxation|law\b|liberal arts|hospitality|fine arts|industrial relations", re.I)
# "or related field" leans on the list before it, so only a cs-side field in the list saves it
CS_OK = re.compile(r"computer|information (systems|technology|science)|\bIT\b|\bMIS\b|data|analytics|statistic|math|engineering|\bSTEM\b"
                   r"|quantitative|technical|physics|\bGIS\b|geograph|operations research|any (field|discipline)", re.I)
FINANCE_EXP = re.compile(r"experience\b.{0,60}\b(finance|accounting|financial (analysis|planning|reporting|management)|fp&a|investment (banking|operations)"
                         r"|commercial banking|equity research|credit|treasury|audit(ing)?|tax)\b"
                         r"|\b(finance|accounting|fp&a|financial planning|credit|treasury)\b.{0,25}\bexperience", re.I)
FINANCE_TEAM = re.compile(r"\b(work|sit|be) (in|on|within)\b.{0,25}?\b(model risk management|model validation|fp&a|financial planning (and|&) analysis"
                          r"|treasury|accounting|investment operations|tax|audit) (function|team|group|department)"
                          r"|\bjoin (our|the)\b.{0,25}?\b(model risk management|fp&a|treasury|accounting|investment operations|tax|audit) (function|team|group)", re.I)
# tools do not make up for a required industry
INDUSTRY = r"(insurance|reinsurance|p&c|property (and|&) casualty|banking|financial services|mortgage)"
INDUSTRY_EXP = re.compile(rf"experience (in|with|within|working (in|for|with)|across)\b.{{0,40}}\b{INDUSTRY}\b"
                          rf"|\b{INDUSTRY}( industry| domain| sector)?,? (or {INDUSTRY} )?(industry |domain |sector )?experience\b", re.I)
# one industry among other choices is not a requirement
OTHER_FIELDS = re.compile(r"\bor (an? )?(another|other|related|similar|comparable)\b|regulated|technology|saas|consulting|analytics|e-commerce"
                          r"|customer service|energy|oil and gas|retail|healthcare", re.I)
DATA_TOOLS = re.compile(r"\bsql\b|python|power bi|tableau|looker|\bbi\b|business intelligence|data pipelines?|\betl\b|\bdbt\b|snowflake"
                        r"|databricks|(?-i:Spark)|pandas", re.I)
DATA_TITLE = re.compile(r"\bdata\b|automation|\bbi\b|business intelligence|analytics|engineer|developer|\bsystems?\b", re.I)


def not_cs(text, title=""):
    """The first required line asking for a non-cs degree or finance work, or None."""
    lines = [s for line in _required_lines(text) for s in _sentences(line) if not SOFT.search(s)]
    # finance data and automation is still data work when the requirements name the tools
    tools = any(DATA_TOOLS.search(s) or R_TOOL.search(s) for s in lines)
    for s in lines:
        m = DEGREE_FIELD.search(s)
        if m and NON_CS.search(m[2]) and not CS_OK.search(m[2]):
            return s
        if FINANCE_EXP.search(s) and not tools:
            return s
    team = FINANCE_TEAM.search(text)
    return team[0] if team and not DATA_TITLE.search(title) else None

# "60 Months hands-on experience" on state contracts
MONTHS = re.compile(r"(?<!\d)(?<!\d[–—-])(?<!\d [–—-] )(?<!to )(\d{2,3})\+?\s*months?\b(?=[^.\n]{0,120}\b(?:experience|proficiency|understanding|hands-on)\b)(?![^.\n]{0,40}\b(?:contract|duration|assignment|probation|extension)\b)", re.I)


def _plain_years(text):
    text = html.unescape(text)
    text = re.sub(r"(experience required\s*:\s*\d{1,2}(?:\s*[-–]\s*\d{1,2})?\+?)(?=\s*(?:\n|$))", r"\1 years", text, flags=re.I)
    # "8–10 years" that lost its dash on the board
    text = re.sub(r"(?<![\d.,$])(?:([5-9])(?=1[0-2]\s+years of)|(1[0-2])(?=1[2-5]\s+years of))", r"\1\2-", text)
    return MONTHS.sub(lambda m: f"{int(m[1]) // 12} years" if int(m[1]) >= 12 else m[0], text)


# "5+ years of experience serving hospitals" opens an ask, not company history
ASK = re.compile(r"(at least|minimum( of)?|requires?)?\s*\d{1,2}\s*(\+|(-|–|to)\s*\d{1,2}\+?)\s*(years?|yrs?)\b", re.I)


def years_required(text):
    return _years(_required_lines(_plain_years(text)))


def years_preferred(text):
    """Years listed only as a wish, or None."""
    keep, wished = _split_lines(_plain_years(text))
    return _years(wished + [x for x in keep if WISH_END.search(x)], wish=True)


# "2-4 years claims analysis – Preferred" puts the wish at the end of the line
WISH_END = re.compile(r"[-–—(]\s*(preferred|a plus|nice to have)\W*$", re.I)


def _years(lines, wish=False):
    # every required line has to be met, so the biggest counts; "or" lines are other ways in
    groups, joined = [], False
    for line in lines:
        vals = []
        if not wish and WISH_END.search(line):
            continue
        for s in _sentences(line):
            # "Bachelor's Degree = 4 years" turns a degree into years, it is not a bar
            if (HISTORY.search(s) and not ASK.match(s)) or re.search(r"degree\s*=\s*\d", s, re.I):
                continue
            found = []
            for m in YEARS.finditer(s):
                # "8+ years in consulting" or "5 years working" count without the word experience
                # a bullet that opens with the years is an ask, "2-4 years claims analysis"
                work = ("+" in m.group(0) or "or more" in m.group(0).lower() or re.match(r"\s+(or more\s+)?(working|in|as|of hands-on)\b", s[m.end():], re.I)
                        or not s[:m.start()].strip(" -*•–"))
                if "experience" not in s.lower() and not work:
                    continue
                # "5 years preferred" is a wish, not a bar
                if not wish and re.search(r"prefer|nice to have|a plus|bonus", s[m.end():m.end() + 30], re.I):
                    continue
                nums = [NUMBER_WORDS[x.lower()] if x.lower() in NUMBER_WORDS else int(x) for x in re.findall(r"\d{1,2}|" + "|".join(NUMBER_WORDS), m.group(0), re.I)]
                # the low end of a range is the bar, "3-5 years" takes three
                # bigger numbers are company history, like "over 30 years of experience"
                if nums[0] <= 15:
                    found.append(nums[0])
            # "5+ years with a bachelor's (or 3+ with a master's)" is one requirement, the easier path counts
            if DEGREES.search(s) and len(found) > 1:
                found = [min(found)]
            vals += found
        alt = re.match(r"or\b", line, re.I) or (groups and LEVEL_LINE.search(line) and LEVEL_LINE.search(groups[-1][1]))
        if vals:
            # "plus 3 years. Or, advanced degree with 1 year" on one line
            v = min(vals) if DEGREES.search(line) and re.search(r"\bor\b", line, re.I) else max(vals)
            if (joined or alt) and groups:
                groups[-1][0].append(v)
            else:
                groups.append(([v], line))
        joined = bool(re.search(r"\bor\s*$", line, re.I)) or (joined and not vals)
    return max(min(g) for g, _ in groups) if groups else None


# "the senior analyst level requires 5-8 years" sits beside the lower level
LEVEL_LINE = re.compile(r"\blevel\b.{0,40}\brequires\b", re.I)


def _pay(text):
    """The first posted pay and its unit letter, or None."""
    text = re.sub(r"(\d)\.\.(\d)", r"\1.\2", _clean(text))
    # "$131.900,00" and "$110 000,00" are thousands
    text = re.sub(r"\$\s?(\d{2,3})[. ](\d{3})(?:,00)?(?!\d)", r"$\1,\2", text)
    for m in [*PAY.finditer(text), *PAY_BARE.finditer(text)]:
        lead = text[max(0, m.start() - 150):m.start()]
        before = re.split(r"[.\n]\s", lead)[-1]
        after = text[m.end():m.end() + 30]
        # "employee referral: $250" or a signing bonus is not the salary
        if re.search(r"referral|bonus|stipend|reimburs|allowance|gift|credit|donat|charit|match|contribut|tuition|relocat|co-?pay|minimum wage", before, re.I):
            continue
        if re.match(r"\s*\+?\s*(billion|million|trillion|bn\b|mm?\b)|\s*\+?B\b", after, re.I):
            continue
        shown = m.group(0).strip()
        low = re.split(r"-|–|—|\bto\b|\band\b", shown)[0]
        amount = float(re.sub(r"[^\d.]", "", low).strip(".") or 0)
        unit = PAY_UNIT.match(after)
        unit = (unit["u"] or unit["ux"])[0].lower() if unit else None
        big = amount >= 1000 or re.search(r"\d\s*[kK]\b", shown)
        # a small number with no unit needs pay words right before it
        if big or (unit == "h" and amount >= 7) or (not unit and 7 <= amount <= 250 and PAY_WORD.search(lead[-60:]) and "$" in shown):
            return shown, unit or ("y" if amount >= 10_000 or re.search(r"\d\s*[kK]\b", shown) else "h" if amount <= 250 else None)
    return None


def pay(text):
    found = _pay(text)
    return found and found[0]


def pay_line(text):
    """Pay with its unit, "$37.00-$47.00 an hour"."""
    found = _pay(text)
    return found and " ".join(filter(None, [found[0], UNITS.get(found[1])]))


# a posted floor above this is past entry level
PAY_MAX = 130_000


def pay_floor(text):
    """The lowest posted pay as a yearly amount, or None."""
    p, unit = _pay(text) or (None, None)
    if not p or unit in ("w", "m", "d"):
        return None
    low = re.split(r"\s*(?:-|–|—|\bto\b|\band\b)\s*", p)[0]
    n = float(re.sub(r"[^\d.]", "", low).rstrip(".") or 0)
    # "$120-150k" puts the k only on the top end
    if re.search(r"\d\s*[kK]", low) or (n < 1000 and re.search(r"[kK]$", p)):
        n *= 1000
    # hourly
    if n < 1000:
        n *= 2080
    return n


def html_to_text(raw):
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", raw or "")
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|h\d|tr)>", "\n", s)
    s = re.sub(r"(?i)<li[^>]*>", "\n- ", s)
    s = html.unescape(re.sub(r"<[^>]+>", "", s)).replace("\xa0", " ")
    lines = [" ".join(line.split()) for line in s.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# employers ruled out whatever the job
AUTO_REJECT = re.compile(r"southern company|georgia power|alabama power|mississippi power|nicor gas|southern power|powersecure"
                         r"|\bu\.?\s?s\.? bank\b|\bally\b|totalenergies|\bx\.?ai\b|addison group|home depot|centerpoint|\bdhl\b", re.I)
BIG = re.compile(r"^(amazon|aws|google|microsoft|meta|apple|visa|cisco|stripe|bank of america)\b", re.I)
EARLY = re.compile(r"new grad|university|early career|entry[- ]level|\bassociate\b", re.I)
# internships are judged on their description, see student_only
TITLE_DROP = re.compile(r"\b(lead|principal|staff|manager|director|head of|financial analyst|finance analyst|fp&a|accountant"
                        r"|accounting|credit|treasury|tax|auditor|sourcing|affairs|regulatory|compliance|cloud engineer|software"
                        r"|legal|paralegal|litigation|e-?discovery|counsel|attorney|finance|financial|accounts (?:payable|receivable))\b", re.I)


MEDICAL_TITLE = re.compile(
    r"\b(clinical|medical|claims?|epic|cerner|patients?|pharmacy|nurse|nursing|health ?care|health plans?|revenue cycle|rcm"
    r"|payers?|providers?|ehr|emr|ecw|meditech|utilization|prior auth(orization)?|340b)\b", re.I)
MEDICAL_TEXT = re.compile(
    r"\b((?-i:HIPAA|PHI|ICD-10|CPT|HCPCS|CMS|HEDIS|NCQA|HL7|FHIR|PBM)|EDI 83[57]|medicare|medicaid|member eligibility"
    r"|care management|population health|value-based care|formulary|hospitals?|health systems?|clinics?|physicians?"
    r"|encounter data|epic clarity|epic caboodle)\b", re.I)

# claims, clinical or patient data is fine when the job is data or reporting work
HEALTH_DATA = re.compile(r"^(?=.*\b(data|bi|business intelligence|analytics|reports?|reporting|sql|power bi|tableau|etl|dashboards?)\b)"
                         r"(?=.*\b(analysts?|engineers?|developers?|writer|consultant|intern)\b)"
                         r"(?!.*\b(epic|cerner|meditech|ecw|pharmacy|pharmacist|nurse|nursing|340b)\b)", re.I)
# epic certification only comes through an employer
EPIC_EXP = re.compile(r"\bEpic\b.{0,60}(?i:certif|experience|proficien|build|required)|(?i:experience|certif\w*|proficien\w*|knowledge|expertise)\b.{0,60}\bEpic\b"
                      r"|\b(Caboodle|Cogito|Epic Clarity|Clarity (database|reporting|tables))\b")

CLAIMS_EXP = re.compile(r"\b(?-i:Facets|QNXT)\b"
                        r"|\b(experience|knowledge|proficien\w*|understanding|expertise|background)\b.{0,80}"
                        r"\b(claims? (data|processing|adjudication|systems?|analysis|analytics)|(health ?care|health|medical|insurance|payer|medicare|medicaid|pharmacy|facility|professional) claims?)\b"
                        r"|\b(claims? (data|processing|adjudication|systems?|analysis|analytics)|(health ?care|health|medical|insurance|payer|medicare|medicaid|pharmacy) claims?)\b.{0,30}\bexperience\b", re.I)

HEALTH_EMPLOYER = re.compile(r"health|hospital|\bmedical\b|medicine|cancer|kettering|cedars|geisinger|ascension|sutter|providence|kaiser|mount sinai"
                             r"|intermountain|trinity|davita|humana|centene|cigna|elevance|molina|optum|\bcvs\b|labcorp|quest diagnostics|mckesson"
                             r"|cencora|upmc|md anderson|children's|\bhca\b|lifepoint|iqvia|dana-farber|gainwell|caresource|cotiviti|southwestern", re.I)
# company systems nobody can practice at home; sap is fine
WORK_TOOLS = re.compile(r"\b(Workday|Oracle (ERP|EBS|E-Business|Fusion|Cloud ERP|Financials|HCM)|PeopleSoft|JD ?Edwards|JDE|NetSuite|Anaplan|Hyperion|Essbase"
                        r"|OneStream|BlackLine|Blue ?Yonder|JDA|Kinaxis|Allegro|Endur|RightAngle|TriplePoint)\b")
# "an erp like oracle or netsuite" is met by knowing sap
TOOL_CHOICE = re.compile(r"\bSAP\b|\bor\b.{0,25}\b(similar|other|another|comparable|equivalent|related)\b|such as|e\.g|\blike\b|\bsimilar\b|\basset\b|one (or more )?of|combination|\[eg", re.I)


_ASK = r"(?i:experience|knowledge|proficien\w*|expertise|hands-on|certif\w*|configur\w*|administration)"
TOOL_ASK = re.compile(rf"{_ASK}.{{0,60}}{WORK_TOOLS.pattern}|{WORK_TOOLS.pattern}.{{0,40}}{_ASK}")


def work_tool(company, title, text):
    """The required line naming a company system, or None. Healthcare only rules out epic and claims."""
    if HEALTH_EMPLOYER.search(company):
        return None
    m = WORK_TOOLS.search(title)
    if m:
        return title
    return next((x for line in _required_lines(text) for x in _sentences(line)
                 if TOOL_ASK.search(x) and not SOFT.search(x) and not TOOL_CHOICE.search(x)), None)


# vc boards relist these under other names, so the company being paused is not enough
FINANCE_EMPLOYER = re.compile(
    r"\b(jpmorgan|j\.p\. morgan|chase bank|bank of america|wells fargo|citi|citibank|citigroup|capital one|u\.s\. bank|ally|truist|keybank"
    r"|first citizens|bmo|pnc|fifth third|regions bank|schwab|bny|state street|voya|fidelity investments|blackrock|vanguard|goldman sachs"
    r"|morgan stanley|brighthouse|liberty mutual|visa|mastercard|american express|amex|paypal|simility|discover financial|sentilink|aon"
    r"|marsh|hub international|travelers|verisk|assurant|cna|new york life|prudential"
    # bought companies the vc boards list them under
    r"|pismo|featurespace|finicity|ekata|recorded future|venmo|braintree|xoom|hyperwallet|wepay|marcus by goldman"
    r"|mercer|oliver wyman|guy carpenter|preqin|aperio)\b", re.I)
FINANCE_TITLE = re.compile(
    r"\b(quant|quantitative|risk|fraud|aml|kyc|credit|loans?|lending|underwriting|underwriter|actuarial|actuary|treasury|fp&a"
    r"|accounting|accountant|audit|auditor|insurance|reinsurance|compliance|regulatory reporting|financial reporting|wealth|portfolio|investments?|chargebacks?|deal desk|pricing"
    r"|lenders?|mortgages?|borrowers?|foreclosures?|escrow|debt|banking|securities|derivatives|fixed income|index management|ratings? analyst)\b",
    re.I)
ASK_HEAD = re.compile(r"(required|basic|minimum|must[- ]haves?|qualifications|requirements|what you('ll)? (bring|need|have)"
                      r"|who you are|about you|your (experience|background|skills)|skills|education|experience)\b", re.I)
OTHER_HEAD = re.compile(r"(preferred|desired|nice[- ]to[- ]have|benefits|perks|about (us|the)|compensation|pay\b|salary|equal opportunity"
                        r"|eeo|what we offer|why |responsibilities|what you('ll)? do|duties|location|who we are)", re.I)
ASKS = re.compile(r"\b(experience|knowledge|familiarity|understanding|background|expertise)\b.{0,15}\b(with|in|of)\b", re.I)


def asked_lines(text):
    """Lines under a requirements heading, and sentences asking for experience with something."""
    keep, asking = [], False
    for line in (text or "").splitlines():
        s = line.strip(" -*•\t")
        heading = len(s) < 60 and (s.endswith(":") or len(s.split()) <= 4)
        if heading and (ASK_HEAD.match(s) or OTHER_HEAD.match(s)):
            asking = bool(ASK_HEAD.match(s)) and not OTHER_HEAD.match(s)
            continue
        if asking or ASKS.search(s):
            keep.append(s)
    return keep


def medical_text(text):
    """The medical terms a description asks for, when there are two or more."""
    found = list(dict.fromkeys(m[0] for m in MEDICAL_TEXT.finditer("\n".join(asked_lines(text)))))
    seen = {re.sub(r"s$", "", t.lower()) for t in found}
    return found if len(seen) >= 2 else []


SUPPLY = re.compile(r"\b(supply chain|logistics?|procurement|purchasing|sourcing|inventory|materials?|warehouse|freight|shipping|distribution)\b", re.I)
SUPPLY_JOB = re.compile(r"\b(specialist|associate|assoc|coordinator|buyer|clerk|engineer)\b", re.I)
SUPPLY_DATA = re.compile(r"analy|\b(data|bi|insights?|reporting|sap|systems?|digital)\b", re.I)


# plain finance analyst titles are open, judged on the posting by finance_gate
FIN_OPEN = re.compile(r"\b(financial|finance|fp&a)\b", re.I)
FIN_WORDS = re.compile(r"(?i)financial analyst|finance analyst|fp&a|finance|financial|financial reporting")
ACCOUNTING_ASK = re.compile(r"\bCPA\b|\b(accounting|audit(ing)?|tax|general ledger|GAAP)\b.{0,30}\b(experience|background)\b"
                            r"|\b(experience|background)\b.{0,60}\b(accounting|audit(ing)?|tax|general ledger)\b", re.I)


FIN_SENIOR = re.compile(r"\b(senior|sr|lead|principal|staff|ii|iii|iv|2|3)\b", re.I)
FIN_ENTRY = re.compile(r"\b(junior|jr|entry|associate|graduate|new grad|i|1)\b", re.I)


# paused, set True to let 0 to 2 year finance analyst titles through again
FINANCE_OPEN = False


def finance_open(title):
    return bool(FINANCE_OPEN and FIN_OPEN.search(title) and re.search(r"\banalyst", title, re.I))


def finance_gate(title, text):
    """Why an open finance title fails on its posting, or None."""
    if not finance_open(title):
        return None
    if not text:
        return "finance title with no description"
    if FIN_SENIOR.search(title):
        return "senior finance title"
    years = years_required(text)
    if years is not None and years > 2:
        return f"finance title asks {years} years"
    if years is None and not FIN_ENTRY.search(title):
        return "finance title with no years listed"
    for s in (s for line in _required_lines(text) for s in _sentences(line) if not SOFT.search(s)):
        m = DEGREE_FIELD.search(s)
        if m and re.search(r"financ|accounting|economics", m[2], re.I) and not CS_OK.search(m[2]):
            return f"finance degree only: {s[:120]}"
        if ACCOUNTING_ASK.search(s):
            return f"accounting background: {s[:120]}"
    return None


def employer_title_drop(company, title):
    """Why the company or title rules this job out, or None. Needs no description."""
    if AUTO_REJECT.search(company):
        return "auto-reject employer"
    if FINANCE_EMPLOYER.search(company):
        return "finance employer"
    m = MEDICAL_TITLE.search(title)
    if m and not HEALTH_DATA.search(title):
        return f"medical title: {m[0]}"
    # risk and pricing are energy trading work too
    m = next((x for x in FINANCE_TITLE.finditer(title) if not (
        re.fullmatch(r"(?i)risk|pricing|derivatives", x[0]) and (ENERGY.search(company) or ENERGY.search(title)))
        and not (FIN_WORDS.fullmatch(x[0]) and finance_open(title))), None)
    if m:
        return f"finance title: {m[0]}"
    if SUPPLY.search(title) and SUPPLY_JOB.search(title) and not SUPPLY_DATA.search(title):
        return "supply chain job, not analyst work"
    if re.search(r"\bgis\b.*\bspecialists?\b|\bspecialists?\b.*\bgis\b", title, re.I):
        return "gis specialist"
    if BIG.search(company) and not EARLY.search(title):
        return "big brand, not early career"
    # a data role on a tax or finance team is still data work
    words = [w for w in TITLE_DROP.findall(title)
             if not (re.fullmatch(r"(?i)credit|treasury|tax|accounting|fp&a|finance|financial", w) and DATA_TITLE.search(title))
             and not (FIN_WORDS.fullmatch(w) and finance_open(title))]
    return f"title word: {words[0]}" if words else None


# "Data Analyst (Contract)" is only the job type, these handle contracts
CONTRACTS_JOB = re.compile(r"\bcontracts\b|\bcontract (?=analyst|specialist|associate|coordinator|administrat|management|variance|operations|services|negotiat)", re.I)
CONTRACT_EXP = re.compile(r"\bcontracts?\b[^.\n]{0,15}\b(management|administration|review|negotiat\w+|drafting|law|compliance|lifecycle|analysis|terms|language|experience)\b"
                          r"|\b(review|negotiat|draft|administer|interpret|manag|analyz)\w*\b[^.\n]{0,30}\bcontracts?\b", re.I)


def contract_work(title, text):
    """Why a contracts title is not data work, or None."""
    if not CONTRACTS_JOB.search(title):
        return None
    lines = [s for line in _required_lines(text) for s in _sentences(line) if not SOFT.search(s)]
    for s in lines:
        if CONTRACT_EXP.search(s) and re.search(r"experience|knowledge|years|background|understanding|familiar", s, re.I):
            return f"contracts experience: {s[:120]}"
    return None if any(DATA_TOOLS.search(s) for s in lines) else "contracts work with no data skills"


C2C = re.compile(r"\bc2c\b|\bcorp[- ]to[- ]corp\b", re.I)
C2C_OPEN = re.compile(r"\bw-?2\b|\bc2h\b|contract[- ]to[- ](hire|perm)|\b(no|not|without|or|open to|also|accept\w*)\b[^.\n]{0,20}(\bc2c\b|corp[- ]to[- ]corp)"
                      r"|(\bc2c\b|corp[- ]to[- ]corp)[^.\n]{0,20}\b(not|no|or|ok|okay|accept\w*|available|welcome)\b", re.I)


def c2c_only(text):
    """A visa holder cannot bill through their own company."""
    return bool(C2C.search(text) and not C2C_OPEN.search(text))


# a real data title often names no tool, only excel or the work itself
CORE_DATA_TITLE = re.compile(r"^(?!.*\b(annotation|collection|entry (analyst|specialist|clerk)|processing|partnerships?|coordinator|registrar|oncology|intern)\b)"
                             r".*(\bdata\b[^,]*\b(analyst|engineer|developer|specialist|steward)\b|\bbusiness intelligence\b|\bbi (analyst|developer|engineer)\b"
                             r"|\b(reporting|analytics) (analyst|engineer|developer|specialist)\b)", re.I)
DATA_WORK = re.compile(r"\bexcel\b|\bsap\b|data (governance|quality|management|analysis|analytics|model\w*|warehouse|visualization|pipelines?|migration|profiling)"
                       r"|dashboards?|large data ?sets", re.I)
TECH_REQUIRED = re.compile(r"\b(sql|python|power bi|tableau|looker|snowflake|databricks|dbt|aws|azure|gcp|google cloud|(?-i:Spark)|etl|alteryx"
                           r"|qlik|bigquery|redshift|pandas|sas|stata|matlab|vba|javascript|java|c\+\+|c#|scala|arcgis|gis"
                           r"|visualization tools?|data visualization)\b", re.I)
NO_SPONSOR = re.compile(r"time-limited visa status|will not seek to sponsor|will not sponsor at any time|unable to sponsor"
                        r"|must not require sponsorship now or in the future|export licens\w* approval", re.I)
STATES = ("alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa"
          "|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada"
          "|new hampshire|new jersey|new mexico|new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island"
          "|south carolina|south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|wisconsin|wyoming")
RESIDENCY = re.compile(rf"(may be hired only in\s+|must (reside|live) in\s+|remote\s*-\s*)(the state of )?({STATES})\b", re.I)
SUPERVISES = re.compile(r"accountable for direct supervision|supervis\w* (a team of |other )?analysts|recommendations concerning selection, "
                        r"termination|performance appraisal", re.I)
LABOR_CERT = re.compile(r"\(\d\) years of experience in each of the following", re.I)
# years tied to work outside the cs and data lane
FUNCTION_YEARS = re.compile(r"revenue operations|sales operations|pharmacy|\bpbm\b|managed care|call planning|territory alignment"
                            r"|transportation|fleet|as an it (business|functional) analyst|\bscm\b|credit risk|paid search|affiliate"
                            r"|web analytics|identity and access|\biam\b", re.I)
FUNCTION_TOOLS = re.compile(r"(?i:google analytics|adobe analytics|procore(?! technologies))|\bEpic\b")


def jd_drop(title, location, text):
    """Why the description rules this job out, or None. Only for jobs with a description."""
    lines = [x for line in _required_lines(text) for x in _sentences(line) if not SOFT.search(x)]
    epic = next((x for line in _required_lines(text) for x in _sentences(line) if EPIC_EXP.search(x) and not SOFT.search(x)), None)
    if epic:
        return f"epic experience: {epic[:120]}"
    claims = next((x for line in _required_lines(text) for x in _sentences(line) if CLAIMS_EXP.search(x) and not SOFT.search(x)
                   and not re.match(r"develops?\b", x.strip(), re.I)), None)
    if claims:
        return f"claims experience: {claims[:120]}"
    medical = medical_text(text)
    if medical and not HEALTH_DATA.search(title):
        return "medical work: " + ", ".join(medical[:4])
    # a preferred sql still marks a technical job, excel or sap alone never does
    if not (TECH_REQUIRED.search(text) or R_TOOL.search(text)) and not (CORE_DATA_TITLE.search(title) and DATA_WORK.search(text)):
        return "no technical skill"
    for x in _sentences(text):
        if NO_SPONSOR.search(x):
            return f"sponsorship: {x[:120]}"
    m = RESIDENCY.search(f"{title}\n{location}\n{text}")
    if m and m[4].lower() != "texas":
        return f"state residency: {m[0]}"
    m = SUPERVISES.search(text)
    if m:
        return f"supervision: {m[0]}"
    if LABOR_CERT.search(text) or ("multiple positions available" in text.lower() and "#li-dni" in text.lower()):
        return "labor certification ad"
    for x in lines:
        if INDUSTRY_EXP.search(x) and not OTHER_FIELDS.search(x):
            return f"industry experience: {x[:120]}"
        if (YEARS.search(x) and FUNCTION_YEARS.search(x)) or FUNCTION_TOOLS.search(x):
            return f"function years: {x[:120]}"
    return None


SPONSOR_OK = re.compile(r"will consider sponsoring|sponsorship (is )?available|visa sponsorship (is )?provided", re.I)
UNIVERSITY = re.compile(r"universit|\bcollege\b|institute of technology", re.I)
ENERGY = re.compile(r"energy|power|electric|\boil\b|\bgas\b|petroleum|\blng\b|midstream|pipeline|utilit|refin|solar|wind|nuclear|grid"
                    r"|ercot|oncor|chevron|exxon|shell|\bbp\b|conoco|occidental|valero|phillips 66|kinder morgan|cheniere|baker hughes"
                    r"|\bslb\b|halliburton|\bnrg\b|vistra|centerpoint|entergy|nextera|dominion|xcel|ameren|evergy|\bdte\b|edison|sempra"
                    r"|calpine|constellation|talen|\bapa\b|devon|diamondback|coterra|targa|williams companies|oneok|enbridge|marathon"
                    r"|murphy oil|citgo|hf sinclair|pbf|delek|motiva|crescent|chord|permian|talos|nov\b|westlake|lyondell", re.I)


def sponsor_friendly(company, text):
    return bool(SPONSOR_OK.search(text or "") or UNIVERSITY.search(company))


CONTRACT_TITLE = re.compile(r"\b(contract|contractor|temp|temporary|c2h)\b", re.I)
CONTRACT_TEXT = re.compile(
    r"\bcontract[- ]to[- ](hire|perm)|\bc2h\b|\bc2c\b|\bcorp[- ]to[- ]corp\b|\bon (a )?w-?2\b|\bw-?2 only\b"
    r"|\bduration\s*:|\b(employment|job|position|assignment)\s+type\s*:?\s*(contract|temporary|temp)\b"
    r"|\b\d{1,2}\+?\s*(-\s*\d{1,2}\s*)?(month|mo)s?\b.{0,20}\b(contract|assignment|engagement)\b"
    r"|\b(contract|temporary|temp)\s+(role|position|assignment|opportunity|job)\b", re.I)


def contract(title, text):
    return bool(CONTRACT_TITLE.search(title or "") or CONTRACT_TEXT.search(text or ""))


ENTRY_TITLE = re.compile(r"\b(junior|jr|entry[- ]level|new grad|associate)\b|\b(analyst|engineer|scientist|specialist)\s+(i|1)\b", re.I)
NOT_ENTRY = re.compile(r"\b(senior|sr|lead|principal|staff|manager|director|head|experienced|ii|iii|iv|2|3)\b", re.I)


def entry_level(title, text):
    if NOT_ENTRY.search(title):
        return False
    years = years_required(text)
    return years <= 1 if years is not None else bool(ENTRY_TITLE.search(title))


def fit_boost(company, location):
    return bool(re.search(r"\b(TX|Texas)\b", location or "") or ENERGY.search(company))
