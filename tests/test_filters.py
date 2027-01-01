import pytest

from filters import (employer_title_drop, software_required, abroad, dealbreakers, html_to_text, location_ok, years_preferred, years_required, pay, pay_line, pay_floor, skills_ok, student_only,
                     title_maybe, title_ok, title_wide)

F = {
    "title_include": ["data", "analytics", "bi", "business intelligence", "supply chain", "gis", "risk", "trading",
                      "energy", "commodities", "settlements", "fundamentals", "planning", "demand", "procurement", "marketing", "investment", "product", "business", "operations", "audit"],
    "title_exclude": ["senior", "sr", "lead", "manager", "data center", "data entry", "helpdesk", "pqa", "scientist",
                      "cybersecurity", "benefits", "fp&a", "financial planning", "accounting", "accountant", "actuarial", "actuary"],
    "dealbreakers": ["unable to sponsor", "no sponsorship", "security clearance"],
    "locations_allowed": ["United States", "USA", "US", "Texas", "TX", "CA"],
    "locations_blocked": ["Canada", "India", "(DE)", "(CA)"],
}


def test_consultant_titles():
    assert title_ok("Data Consultant", F) and title_ok("Sr. BI Consultant", {**F, "title_exclude": []})
    assert not title_ok("Management Consultant", F) and not title_ok("IT Consultant", F)


def test_titles():
    good = ["Data Analyst", "Associate Data Engineer", "Supply Chain Analyst - Leadership Program", "Analytics Engineer",
            "Analyst, Supply Chain Planning", "Financial Data Analyst", "Finance Data Analyst II", "Business Intelligence Analyst - Marketing",
            "Data Engineer with PostgreSQL", "Procurement Planner", "Marketing Analyst", "Investment Analyst",
            "BI Developer", "Data Analytics Intern",
            "Product Associate, Data & Analytics-Payments", "Engineer, Data Platform",
            "Strategic Analytics [Multiple Positions Available]", "Buyer - Procurement Planning",
            "Clinical Data / Reporting Analyst", "Product Support Analyst",
            "Analyst, Client Audit and Performance",
            # ai engineer roles paused for now
            # "AI/ML Engineer", "AI Engineer", "Generative AI Developer",
            "Data Steward", "Data Governance Analyst", "GIS Analyst I", "GIS Data Entry Analyst", "GIS Technician",
            "Energy Trading Analyst", "Commodities Risk Analyst", "Power Settlements Analyst", "Natural Gas Fundamentals Analyst"]
    bad = ["Senior Data Analyst", "Sr. Analyst", "Analyst Manager", "Leadership Coordinator",
           "Data Center Critical Infrastructure Engineer", "Modem System Test Engineer -  6G/5G Data and Networking",
           "Administrative Support Representative/Data Entry Operator", "PQA Analyst", "Helpdesk Analyst", "Data Scientist",
           "Cybersecurity Analyst I", "Benefits Support Analyst, Missed Enrollments (US)",
           "Laboratory Informatics Master Data Assistant", "Modem Machine Learning Engineer", "Managing SAP Consultant Basis",
           "Software Engineer", "Data Center Asset Management, Commercial Associate",
           "Corp FP&A Financial Analyst II - (B2)", "Financial Planning and Analysis", "Accounting Analyst", "Financial Analyst",
           "Export & Agency Finance (EAF US) - LatAm Focus - Analyst", "FP&A Analyst", "Data Entry Clerk", "Pharmacy Technician",
           "Actuarial Associate - IR Pricing & Product Development"]
    for t in good:
        assert title_ok(t, F), t
    for t in bad:
        assert not title_ok(t, F), t


def test_unknown_analyst_titles_need_skills():
    assert title_maybe("Transcript Analyst I", F)
    assert title_maybe("Labor & Productivity Analyst", F)
    assert not title_maybe("Data Analyst", F)
    assert not title_maybe("PQA Analyst", F)
    assert not title_maybe("Software Engineer", F)
    assert skills_ok("Strong SQL and Excel skills, build dashboards")
    # excel, sap and oracle roles count, from the sysco, invesco and henry schein postings
    assert skills_ok("Advanced Excel skills required") and skills_ok("Experience with SAP and Oracle")
    assert skills_ok("Proficient in Microsoft Access") and not skills_ok("Gain access to our tools")
    # excel can't stand in for a software language
    assert software_required("Required: experience with Java or Excel.")
    assert not software_required("Required: Advanced Excel and SAP.")
    assert skills_ok("Pull reports with SQL or Python")
    assert not skills_ok("Review transcripts for accuracy and answer calls")
    assert not skills_ok("Builds par level systems. Processes supply and implant requisitions. Basic communication skills.")


def test_locations():
    assert location_ok("Houston, TX", F)
    assert location_ok("United States - TX - The Woodlands", F)
    assert location_ok("Remote - US", F)
    assert location_ok("Houston Corporate", F)
    mx = {**F, "locations_allowed": F["locations_allowed"] + ["California", "New Mexico"], "locations_blocked": F["locations_blocked"] + ["Mexico"]}
    assert not location_ok("Mexicali, Baja California, Mexico", mx)
    assert location_ok("Albuquerque, New Mexico", mx) and location_ok("San Diego, California", mx)
    assert location_ok("2 Locations", F)
    assert location_ok("", F)
    # a foreign place next to a us one means the role can be filled abroad
    assert not location_ok("Calgary, AB, Canada; Houston, TX, United States", F)
    assert not location_ok("Austin, TX; Bangalore, India", F)
    assert not location_ok("Toronto, ON, Canada", F)
    assert not location_ok("Remote - India", F)
    assert not location_ok("Leduc, AB, Canada", F)
    assert not location_ok("Munich (DE)", F)
    assert not location_ok("Toronto (CA)", F)
    assert location_ok("San Diego, CA", F)
    assert not location_ok("IN-Pune", F)
    assert not location_ok("CA-Ontario-Toronto", F)
    assert not location_ok("IL-Israel-Remote", F)
    assert location_ok("US-CA-Menlo Park", F)
    assert location_ok("US-TX-Remote", F)
    assert location_ok("TX - San Angelo", F)
    assert not location_ok("IN - Bengaluru, India", {**F, "locations_allowed": F["locations_allowed"] + ["IN"]})
    assert not location_ok("MYS - Selangor - Petaling Jaya (Ascent Paradigm)", F)
    assert location_ok("USA - Texas - Houston", F)
    # a foreign city beats a code shared by a state and a country, a plain state code still wins
    g = {**F, "locations_allowed": F["locations_allowed"] + ["IN", "OH"], "locations_blocked": F["locations_blocked"] + ["Bangalore", "Dublin"]}
    assert not location_ok("Bangalore, IN", g)
    assert location_ok("Indianapolis, IN", g)
    assert location_ok("Dublin, OH", g)
    assert not location_ok("Kulim, 02 (MY)", F)
    assert not location_ok("King Abdullah Economic City, 02", F)
    assert location_ok("Houston, TX 77056", F)
    assert location_ok("Houston (US)", F)
    assert not location_ok("Barceloneta, Puerto Rico", F)
    assert not location_ok("San Juan, PR, United States", F)
    assert not location_ok("Hagatna, Guam, USA", F)
    tn = {**F, "locations_allowed": F["locations_allowed"] + ["Tennessee", "TN"]}
    assert not location_ok("Tennessee, USA; Bengaluru, Karnataka, India; Chennai, Tamil Nadu, India", tn)
    assert not location_ok("Nashville, TN; Bengaluru, Karnataka, India", tn)
    assert location_ok("Tennessee, USA", tn)
    assert location_ok("Austin, tx area", F) is True  # names match any case, unclear passes


def test_dealbreakers():
    blocked = [
        "We are UNABLE TO SPONSOR visas",
        "U.S. work authorization sponsorship (H-1B, TN, J, etc.) is offered exclusively for Principal-level roles and above.",
        "Roles below the Principal level require candidates to possess unrestricted U.S. work authorization at the time of hire.",
        "Candidates must be eligible to work in the United States without sponsorship.",
        "Sponsorship for this role is not being offered at this time.",
        "We cannot sponsor visas for this position.",
        "This role is ineligible for visa sponsorship.",
        "Visa sponsorship is unavailable.",
        "The company won’t sponsor work visas.",
        "Candidates must be a U.S. Citizen or Permanent Resident.",
        "This position requires US citizenship.",
        "Open to green card holders only.",
        "Must be a U.S. person as defined by ITAR.",
        "Requires an active Secret clearance.",
        "This position is open only to individuals who would not require visa support including H-1B or CPT/OPT/STEM, etc., now or in the future.",
        "We are unable to support OPT or H1B candidates for this role.",
        "Applicants requiring a work permit will not be considered.",
        "Ability to obtain a security clearance.",
    ]
    for s in blocked:
        assert dealbreakers(s, F), s
    allowed = [
        "Review organizations considered for company sponsorship or employee participation.",
        "Any sponsorship considerations are subject to company policy.",
        "We offer visa sponsorship for qualified candidates.",
        "Must be authorized to work in the US.",
        "We consider all applicants without regard to race, national origin or citizenship status.",
        "We participate in E-Verify and must confirm the identity of U.S. citizens and noncitizens.",
        "No security clearance required.",
        "Coordinate customs clearance for imports.",
        "We do not discriminate on the basis of immigration status.",
        "Visa sponsorship is available for this role.",
        "Candidates who need H-1B transfer are welcome to apply.",
        "If you prefer that your profile not be used in this process, you can opt out at any time.",
        "Where roles have hard requirements (eg days in office, unable to provide visas, etc), tell us.",
        "- Employer sponsored health, dental and vision plan with no monthly premium",
        "Benefits are an integral part of total rewards and First Citizens Bank is committed to meet the needs of our associates.",
        "Citizens Bank needs analysts who are eligible for promotion.",
        "While relocation, immigration, and/or tax compliance support are not guaranteed, we may offer assistance.",
    ]
    for s in allowed:
        assert dealbreakers(s, F) == [], s


def test_abroad():
    gratkorn = "Location: Gratkorn, Austria | Part-time. More information about NXP in Austria."
    assert abroad("Gratkorn", gratkorn, {**F, "locations_blocked": ["Austria"]})
    assert not abroad("Austin (Oakhill, Office)", "More information about NXP in the United States.",
                      {**F, "locations_blocked": ["Austria"]})
    assert abroad("Houston, TX", gratkorn, {**F, "locations_blocked": ["Austria"]})
    assert abroad("Dela Rosa - Street office", ", Philippines\nSupports US and local reporting.",
                  {**F, "locations_blocked": ["Philippines"]})
    assert not abroad("Remote","Work from anywhere in the US. Teams in India too.", F)
    # no location and nothing foreign is fine, remote roles often say nothing
    assert not abroad("", "Join our well services team in Aberdeen.", F)
    assert abroad("Houston, TX", "This role can be based in Houston or Bengaluru, India.", F)
    assert not abroad("", "Based at our office in Houston, TX.", F)
    assert not abroad("", "This role sits in Texas.", F)
    caps = {**F, "locations_blocked": ["CAN", "IND"]}
    assert not abroad("MN, United States", "Located in a bustling town, you can drive to lunch.", caps)
    assert abroad("", "Work location: Toronto, CAN.", caps)


def test_student_only():
    assert student_only("Internship: Software Engineer", "Ongoing studies in Computer Science.")
    assert student_only("Data Analyst Intern", "Must be currently enrolled in a degree program.")
    assert student_only("Summer Internship - Data", "Rising senior pursuing a bachelor's degree.")
    assert student_only("Support Group Intern - Data Engineering", "Requirements: Current university student")
    assert student_only("Data Intern", "Must be a current full-time undergraduate student.")
    assert student_only("Data Engineering Intern", "Pursuing Bachelor's or Master’s degree in Computer Science")
    for line in ("Must be enrolled in an undergraduate program at an accredited university", "Have enrolled student status at a college",
                 "Enrolled in higher education BS or MS program", "Working towards a Bachelor's Degree in Computer Science",
                 "Pursuing a PhD in Computer Science"):
        assert student_only("Data Intern", line)
    assert not student_only("Planning Intern", "Working toward a degree in supply chain, or on a comparable path")
    assert not student_only("Pharmacy Intern", "High school diploma OR Enrolled in accredited program")
    assert not student_only("Data Analyst Intern", "Bachelor's degree in a related field.")
    assert not student_only("Data Analyst", "Must be currently enrolled in a degree program.")


def test_min_years():
    assert years_required("2+ years of SQL experience") == 2
    assert years_required("3+ years of experience") == 3
    assert years_required("4+ years experience required") == 4
    assert years_required("2-4 years of relevant experience") == 2
    # nrg left the word years out
    assert years_required("Minimum of 4 of experience in compensation analysis, including experience supporting "
                          "or administering sales compensation or incentive plans.") == 4
    assert years_required("Experience: 5 years preferred, 1 year required") == 1
    assert years_required("three (3) years of experience") == 3
    assert years_required("a minimum of 5+ years of field sales experience and at least 2 years of experience selling") == 5
    assert years_required("3+ years of SQL experience, 2+ years of Python experience") == 3
    assert years_required("1-3 years of experience in analytics") == 1
    # davita innovation sr analyst, a range from 3 up counts by its top
    assert years_required("Experience: 3-5 years of work experience.") == 3
    assert years_required("THREE (3) or more years of experience in anti-money laundering") == 3
    assert years_required("5 or more years of relevant experience") == 5
    assert years_required("8+ years in management consulting at a strategy consulting firm or similar, synthesizing "
                          "analysis and advising senior executives. A degree or equivalent experience") == 8
    assert years_required("5 years working in supply chain planning") == 5
    assert years_required("Five years running as industry award winner. Requires 1 year of data analysis experience.") == 1
    uhg = ("Required Qualifications:\n- 2+ years of experience with data engineering, SQL and ETL tools\n"
           "- 2+ years of experience with big data processing\n- 1+ years of experience with cloud tools\n"
           "- Proven ability to collaborate across teamsPreferred Qualifications:\n- 4+ years of experience in software engineering")
    assert years_required(uhg) == 2
    assert years_required("[7+] years in revenue operations, sales operations, deal desk") == 7
    # every required line has to be met
    assert years_required("- 5+ years of healthcare domain experience\n- 3+ years of relevant experience") == 5
    tmobile = ("- Bachelor's degree in statistics or computer science, plus 3 years of related work experience. "
               "Or, Advanced degree with 1 year of related work experience.\n"
               "- 4-7 years related analyst work experience in settlements, financial analysis, or partner management.")
    assert years_required(tmobile) == 4
    geisinger = ("*Relevant experience may be a combination of related work experience and degree obtained "
                 "(Associate's Degree = 2 years; Bachelor's Degree = 4 years; Master's Degree = 6 years).\n"
                 "Experience:\nMinimum of 4 years-Relevant experience* (Required)")
    assert years_required(geisinger) == 4
    assert years_required("- Bachelor's degree AND 2+ years of related experience [Required] OR\n"
                          "- Associate degree AND 4+ years of related experience [Required]") == 2
    assert years_required("- At least 3 year of experience in implementing Oracle PPM cloud modules OR\n"
                          "- At least 5 years of experience in implementing Oracle E-Business Suite modules") == 3
    assert years_required("Bachelor's degree and 4 years of experience, or Master's degree and 2 years of experience") == 2
    assert years_required("Bachelor's Degree with 5+ years (or Master's with 3+ years, or equivalent 8+ years) of "
                          "professional experience in data analysis.") == 3
    assert years_required("2-4+ years of experience in business analytics, finance/accounting, or related field(s)") == 2
    assert years_required("- 2+ years of experience with SQL\n- 1+ years of experience analyzing data using cloud tools") == 2
    assert years_required("Requirements:\n- 2 years of experience\nNice to have:\n- 6+ years of experience in banking") == 2
    assert years_required("3 years or more in a similar procurement, sourcing or supply chain role") == 3
    assert years_required("2 years in Revenue Cycle Operations in a hospital setting, multi-hospital setting preferred") == 2
    assert years_required("Minimum Qualifications:\n- High school diploma\nPreferred Qualifications:\n- 2-4 years of accounting experience") is None
    assert years_required("no experience needed") is None
    assert years_required("We have been in business 10 years") is None
    assert years_required("With over 30 years of experience serving customers") is None
    assert years_required("Offer includes 401(k) and 2 weeks PTO") is None


def test_pay():
    assert pay("Salary: $70,000 - $85,000 per year") == "$70,000 - $85,000"
    assert pay("Pay $25.50 to $31 hourly") == "$25.50 to $31"
    assert pay("Competitive pay") is None
    assert pay("JR210610 Product Operations Analyst Employee referral: $250 CareBridge Health") is None
    assert pay("Sign-on bonus $5,000. Salary range $68,000 to $90,000") == "$68,000 to $90,000"
    assert pay("Corebridge matches donations to tax-exempt organizations 1:1, up to $5,000.") is None
    assert pay("The anticipated salary range is $115, 000 to $120, 000 at the start.") == "$115, 000 to $120, 000"


def test_pay_with_unit():
    for text, want in [("Chicago - $37.00-$47.00 Per Hr Description", "$37.00-$47.00 an hour"), ("Contract - $53-63 Per HR", "$53-63 an hour"),
                       ("Pay Range: $20.00 to $22..00/hour*", "$20.00 to $22.00 an hour"), ("Pay Range $19—$26 USD", "$19—$26 an hour"),
                       ("Pay Range ($35.12 - $52.67)", "$35.12 - $52.67 an hour"), ("Pay Rate: $31.68 Job Overview", "$31.68 an hour"),
                       ("Pay: 100K-150K Annually", "100K-150K a year"), ("80,000.00 - 95,000.00 USD Annual", "80,000.00 - 95,000.00 a year"),
                       ("Salary $70,000 - $85,000", "$70,000 - $85,000 a year"), ("pays $2,100 per week", "$2,100 a week"),
                       ("salary range: $131.900,00 to $184.100,00", "$131,900 to $184,100 a year"),
                       ("Salary Range: $110 000,00 - $125 000,00 In addition", "$110,000 - $125,000 a year")]:
        assert pay_line(text) == want
    for text in ("LMI invests $120+ billion of capital", "Launched with a $10B partnership", "sales greater than $2 billion",
                 "salary range is displayed as a $0 amount", "take 10-15 calls per hour", "minimum wage is $15"):
        assert pay_line(text) is None
    assert pay_floor("$74.00-$84.00 per Hr") == 74 * 2080 and pay_floor("pays $2,100 per week") is None


def test_pay_floor():
    assert pay_floor("Pay range: $173,000.00 to $242,500.00") == 173000
    assert pay_floor("Salary: $70,000 - $85,000 per year") == 70000
    assert pay_floor("Pay $25.50 to $31 hourly") == 25.5 * 2080
    assert pay_floor("Base pay $120-150k") == 120000
    assert pay_floor("$140K - $160K") == 140000
    assert pay_floor("Competitive pay") is None


def test_html_to_text():
    out = html_to_text("<p>Hi&amp;bye</p><ul><li>SQL</li><li>Python</li></ul><script>x()</script>")
    assert out == "Hi&bye\n\n- SQL\n- Python"


def test_software_languages_only_when_required():
    assert not software_required("Requirements:\n- SQL, Python, and Java")
    assert not software_required("Develop and maintain analytical applications using C#, Python, SQL, and related technologies.")
    assert software_required("Must have strong C++ skills.")
    assert not software_required("Programming languages (eg, Python, C#, Java, or SQL).")
    assert not software_required("Requirements:\n- SQL and Python\nPreferred Qualifications:\n- Java and C++")
    assert not software_required("Java experience is a plus.")
    assert not software_required("Grade C or better in statistics. Go-to partner for reporting.")


def test_new_tools_and_weak_ones():
    assert skills_ok("Build Spotfire dashboards") and skills_ok("Python/R") and skills_ok("Alteryx workflows")
    assert skills_ok("AWS and Azure") and skills_ok("GCP pipelines") and not skills_ok("Our R&D team")


def test_offshore_firms_never_followed():
    from filters import offshore
    for n in ("Accenture", "Capgemini", "Cognizant", "Tata Consultancy Services", "TCS", "HCLTech", "EXL", "Genpact", "NTT DATA"):
        assert offshore(n), n
    for n in ("Chubb", "Excel Energy", "Charles Schwab", "Texas Children's", "Duke Energy", "Wells Fargo", "Trust Bank"):
        assert not offshore(n), n


def test_gis_entry_level_only():
    from filters import gis_senior, max_years
    for t in ("Senior GIS Analyst", "Sr. GIS Specialist", "GIS Analyst III", "Lead GIS Technician", "Advanced GIS Analyst", "GIS Manager"):
        assert gis_senior(t), t
    for t in ("GIS Analyst", "Jr. GIS Analyst", "GIS Technician II", "Senior Logistics Analyst", "Senior Data Analyst"):
        assert not gis_senior(t), t
    assert max_years("GIS Analyst") == 2
    assert max_years("Logistics Analyst") == 3


def test_google_senior_levels_skipped():
    from filters import google_senior
    assert google_senior("Google", "Senior Financial Analyst, Technical Infrastructure, Supply Chain")
    assert google_senior("Google", "Technical Program Manager III, AI Product Growth, Google Ads")
    assert google_senior("Google", "Partner Incentives Senior Analyst, Google Cloud")
    assert not google_senior("Google", "Financial Analyst, Cloud Product Finance")
    assert not google_senior("Google", "Data Analytics and Systems Analyst, Tax Technology")
    assert not google_senior("Google", "Business Analyst II, Payments")
    assert not google_senior("Chubb", "Senior Data Analyst")


def test_cloud_and_business_titles_without_analyst():
    assert not title_ok("Cloud Network Engineer", F) and not title_ok("AWS Connect Developer", F)
    assert title_ok("Cloud Data Engineer", F) and title_ok("Azure Data Engineer", F)
    assert not title_ok("Servo Control Engineer", F)
    # no analyst in the title, the posting has to name a real data tool
    assert title_wide("Associate, Tax-Driven Investment", F) and title_maybe("Associate, Tax-Driven Investment", F)
    assert title_wide("Inventory Specialist", F) and title_wide("Risk Associate", F)
    assert not title_wide("Wealth Management Associate - TX, Dallas", F) and not title_wide("Scheduling Coordinator", F)
    assert not title_wide("Research Associate, Antibody Discovery", F) and not title_wide("Operations Specialist", F)
    assert not title_wide("Store Associate", F) and not title_wide("Data Analyst", F) and not title_wide("Claims Analyst", F)
    assert skills_ok("Excel") and not skills_ok("Excel", office=False)


def test_additional_requirements_still_count():
    jd = ("Preferred Qualifications\nTwo or more years of analytical experience.\nWorking knowledge of SAP.\n"
          "Additional Requirements\nAbility to manage multiple responsibilities.\n"
          "The Specialist/Analyst level requires a bachelor's degree or equivalent experience and 2-5 years of relevant job-related experience\n"
          "The Senior Specialist/Analyst level requires a bachelor's degree or equivalent experience and 5-8 years of relevant job-related experience")
    assert years_required(jd) == 2
    assert years_required("Additional Qualifications\n5+ years of experience with Tableau") is None


def test_sas_alone_is_not_a_known_tool():
    assert not skills_ok("Develop SAS programs for the creation of ADaM data sets following CDISC standards.")
    assert skills_ok("Reporting in SAS and SQL")


def test_not_cs_degree_and_finance_work():
    from filters import not_cs
    # voya, finance-only degree list
    assert not_cs("Qualifications\n- Bachelor's degree in finance, economics, business administration, or a related field.\n")
    # hpe, finance experience with no data tools named
    assert not_cs("Education and Experience Required:\nTypically 0-2 years experience in strategy, planning, operations, finance, "
                  "or related functional area. First level university degree.\n")
    # corewell finops, cloud names alone don't make it data work
    assert not_cs("Required\n- Bachelor's Degree or equivalent\n- Working experience with a public Cloud Financial Management product\n"
                  "- Knowledge of AWS, Azure and GCP cost tools\n", "FinOps Analyst")
    # ally, the job sits in a finance risk team even though sql is listed
    assert not_cs("The Analyst II will work in Ally's Model Risk Management function, under the direction of the Model Validation Director.\n"
                  "Required\n- Bachelor's degree required; Master's degree preferred.\n- Advanced knowledge of Microsoft Office Excel, Word and SQL required.\n",
                  "Analytical Tool Validation Analyst II")
    # murphy, finance data and automation names the tools
    assert not_cs("Qualifications\n- Bachelor's degree in Finance, Accounting, Data Analytics, Information Systems, Computer Science, or related fields.\n"
                  "- Minimum 6 months Experience in finance and/or accounting\n- Experience with SQL or Python\n",
                  "Associate Analyst, Finance Data & Automation") is None
    # capital one, a quantitative list that includes computer science
    assert not_cs("Basic Qualifications\n- Bachelor's degree in a quantitative field (Statistics, Economics, Operations Research, Analytics, "
                  "Mathematics, Computer Science, or a related quantitative field)\n", "Sr. Business Analyst") is None
    # a preferred mba or finance degree drops nothing
    assert not_cs("Requirements\n- Bachelor's degree\nPreferred Qualifications\n- MBA or degree in Finance\n") is None
    # "toll operations, banking, medical" is one option of several, not finance work
    assert not_cs("Requirements\n- Bachelor's degree or equivalent experience\n") is None


def test_language_list_in_brackets_can_be_met_with_python():
    assert not software_required("Requirements:\n- Experience in object-oriented programming languages (Python, Java, C#).")
    assert software_required("Requirements:\n- Experience in object-oriented languages (Java, C#).")


def test_data_titles_on_tax_or_credit_teams_stay():
    from filters import employer_title_drop
    assert employer_title_drop("Acme", "Data Analyst - Tax (NYC)") is None
    assert employer_title_drop("Acme", "Senior Tax Analyst") == "title word: Tax"
    assert employer_title_drop("Acme", "Tax Data Manager") == "title word: Manager"


def test_procore_as_employer_is_not_a_tool():
    from filters import jd_drop
    assert jd_drop("Senior GRC Analyst", "Austin, TX", "Procore Technologies is the leading partner for construction. "
                   "Requirements:\n- SQL and Python for risk reporting.") is None
    assert jd_drop("Project Analyst", "Austin, TX", "Requirements:\n- Experience with Procore and SQL.")


def test_company_intro_naming_europe_is_not_the_job_place():
    f = {**F, "locations_blocked": ["Europe"]}
    intro = "Sunoco LP is a leading energy infrastructure and fuel distribution master limited partnership operating across 33 countries and territories in North America, the Greater Caribbean, and Europe. " + "It moves fuel. " * 5
    assert not abroad("2 Locations", intro + "\nTexas and other US terminals", f)
    assert abroad("2 Locations", "Berlin, Europe\nWork with the US team", f)


def test_state_code_before_a_street_is_ours():
    for place in ("TX-DALLAS, 740 W PEACHTREE ST", "CA-WALNUT CREEK, 220 VIRGINIA AVE", "Dublin, CA", "Dublin, California",
                  "Lebanon, PA", "North Wales, PA, United States"):
        assert location_ok(place, F), place
    assert not location_ok("IN-Pune", F) and not location_ok("CA-Ontario-Toronto", F)


def test_software_titles_drop_even_with_data():
    assert employer_title_drop("Aledade", "Software Engineer II - Data Platform")
    assert not employer_title_drop("Aledade", "Data Engineer")


def test_months_of_experience_count_as_years():
    assert years_required("Requested Qualification:\n\n60 Months Demonstrated hands-on experience with SQL programming\n36 Months analytics experience") == 5
    assert years_required("Requirements\n- 24 months of experience with SQL") == 2
    assert years_required("Duration: 24 Months\nRequirements\n- 1 year of experience with SQL") == 1
    assert years_required("Requirements\n- 12-24 months contract, SQL experience") is None
    assert years_required("Requirements\n- 6–12 months of related experience with SQL") is None


@pytest.mark.parametrize("text, years", [
    ("- 5+ years of data engineering experience modernizing legacy database systems", 5),
    ("- 6+ years of experience with cross-functional leadership", 6),
    ("- Bachelor’s Degree in Computer Science preferred, and a minimum of three (3) + years’ experience in business systems analysis", 3),
    ("- 5 or more years of hands-on GA4 implementation", 5),
    ("Experience Required: 8-10", 8),
    ("810 years of overall experience in data engineering", 8),
    ("Preferred Qualifications:\nMinimum 4 years of hands-on Snowflake implementation experience.", 4),
    ("The preferred qualifications are a bonus, not a requirement.\n- 6+ years of strategy experience", 6),
    ("Preferred Qualifications:\n- 6+ years of strategy experience", None),
    ("For 12 years our legacy has been experience and care", None),
    ("- Three to five (3-5) years of experience in accounting", 3),
    ("- One or more (1+) years of professional experience", 1),
    ("- 5-years of relevant position experience", 5),
    ("equivalent experience.5+ years' administrative experience", 5),
    ("- 2+ years of data analytics experience serving clinics", 2),
    ("Preferred: Master's Degree\nRequired: 5 years Experience with managed care", 5),
    ("- Minimum of zero to two (0 - 2) years of related experience", 0),
    ("- 0-2 years of experience", 0),
    ("Bachelor's degree (4-year) or work experience", None),
    ("4-year degree or equivalent experience", None),
    ("We are a leader with 10 years of experience", None),
    ("Bachelor's degree and 5+ years of experience preferred", None),
])
def test_years_seen_in_real_postings(text, years):
    assert years_required(text) == years


def test_years_only_preferred():
    text = "Requirements\n- SQL\nPreferred Qualifications:\n- 5+ years of experience in analytics"
    assert (years_required(text), years_preferred(text)) == (None, 5)


def test_itar_line_naming_protected_individuals_is_a_bar():
    s = ("To conform to International Traffic in Arms Regulations (ITAR), you must be a US citizen, lawful permanent resident of the US "
         "(ie, current Green Card holder), or protected individual as defined by 8 USC.")
    assert dealbreakers(s, F)
    assert not dealbreakers("All applicants are considered without regard to citizenship or protected veteran status.", F)


def test_legal_titles_are_dropped():
    for title in ("Legal Operations Analyst", "Legal Data Analyst - NYC", "Paralegal/Senior Analyst Contracts"):
        assert employer_title_drop("Acme", title)
    assert not employer_title_drop("Acme", "Data Analyst (Contract)")


def test_contract_titles_are_judged_by_the_posting():
    from filters import contract_work
    data = "Requirements\n- 2 years of experience with SQL and Power BI"
    assert contract_work("Contract Analyst", data) is None
    assert contract_work("Contract Analyst", data + "\n- Experience reviewing and negotiating contracts")
    assert contract_work("Contract Specialist", "Requirements\n- Strong writing")
    assert contract_work("Data Analyst (Contract)", "Requirements\n- Experience with contract management") is None
    assert employer_title_drop("Acme", "Contract Analyst") is None


def test_data_titles_pass_without_a_named_tool():
    from filters import jd_drop
    text = "Requirements\n- Ability to do analysis on large Excel reports\n- Data governance"
    for title in ("Data Management Analyst", "Data Analyst Entry Level", "SAP Data Quality Analyst"):
        assert jd_drop(title, "Charlotte, NC", text) is None, title
    for title in ("Data Entry Analyst", "Data Annotation Analyst", "Itsm Analyst", "Research Data Coordinator"):
        assert jd_drop(title, "Charlotte, NC", text) == "no technical skill", title
    assert employer_title_drop("Acme", "eDiscovery Data Analyst")


def test_misspelled_sponsorship():
    assert dealbreakers("MUST BE ABLE TO WORK WITHOUT SPONSERSHIP NOW AND IN THE FUTURE", F)


def test_usc_gc_only():
    assert dealbreakers("W2 Requirement\nUSC/GC/GC\nEAD", F)
    assert dealbreakers("GC/USC only", F)
    assert not dealbreakers("Visa: USC, GC, OPT, H1B", F)
    assert not dealbreakers("Degree from USC preferred", F)


def test_c2c_only():
    from filters import c2c_only
    assert c2c_only("$50-55/hr C2C\nPython and SQL")
    for ok in ("W2 only, no C2C", "C2C or W2", "Open to C2C", "C2C not accepted", "SQL"):
        assert not c2c_only(ok)


def test_desired_over_preferred_is_the_ask():
    ask = "Desired Qualifications:\n- Five to seven years of experience in Data Engineering\n"
    assert years_required(ask + "Preferred Qualifications:\n- Knowledge of AWS") == 5
    assert years_required(ask) is None
    assert years_required("Required Qualifications:\n- 2+ years of experience\n" + ask + "Preferred Skills:\n- AWS") == 2


def test_required_glued_to_additional_skills():
    text = ("Additional Skills & QualificationsRequired Qualifications Bachelors degree in Data Science. "
            "5+ years of experience in data analytics.Preferred Qualifications Experience with 8+ years of experience in pharma")
    assert years_required(text) == 5


def test_supply_chain_specialists_dropped():
    from filters import employer_title_drop as drop
    for t in ["Supply Chain Specialist", "Sr. Supply Chain Specialist", "Supply Chain Logistics Associate", "Procurement Specialist", "Logistics Coordinator", "Supply Chain Engineer"]:
        assert drop("Acme", t), t
    for t in ["Supply Chain Analyst", "Associate Supply Chain Analyst", "Supply Chain Data Specialist", "SAP Materials Management Specialist",
              "Digital Supply Chain Specialist", "Supply Chain Data Engineer", "Material Planner", "Associate Data Analyst"]:
        assert not drop("Acme", t), t


def test_export_license_is_not_visa_sponsorship():
    s = ("Please note that any offer of employment may be conditioned on your authorization to receive software or technology "
         "controlled under these U.S. export laws without sponsorship for an export license.")
    assert dealbreakers(s, F) == []
    assert dealbreakers("We are unable to sponsor visas for this role.", F)


def test_years_line_ending_in_preferred_is_a_wish():
    t = ("What You'll Bring:\n- Bachelor's Degree - Required\n"
         "- 2-4 years hospital/payer claims data analysis (hospital claims, etc.), including testing and verification of accuracy – Preferred .\n"
         "- Strong math and analytical skills - Required .")
    assert years_required(t) is None
    assert years_preferred(t) == 2


def test_finance_titles_paused():
    import filters as flt
    assert not flt.FINANCE_OPEN
    for t in ["Financial Analyst", "Financial Analyst I", "FP&A Analyst", "Finance Analyst", "Financial Reporting Analyst"]:
        assert employer_title_drop("Acme", t), t
    for t in ["Financial Data Analyst", "Finance Business Intelligence Analyst", "Analytics Engineer, Finance"]:
        assert employer_title_drop("Acme", t) is None, t
    assert flt.finance_gate("Financial Analyst", "") is None


def test_finance_analyst_titles_open_but_accounting_stays_blocked(monkeypatch):
    import filters as flt
    monkeypatch.setattr(flt, "FINANCE_OPEN", True)
    for t in ["Financial Analyst", "Senior Financial Analyst", "FP&A Analyst", "Finance Analyst II", "Financial Reporting Analyst"]:
        assert employer_title_drop("Acme", t) is None, t
    for t in ["Staff Accountant", "Credit Analyst", "Tax Analyst", "Financial Analyst Manager", "Treasury Analyst"]:
        assert employer_title_drop("Acme", t), t
    assert employer_title_drop("JPMorgan Chase", "Financial Analyst") == "finance employer"
    assert flt.finance_gate("Data Analyst", "Requirements:\n- 5 years of experience") is None


def test_finance_gate_years_degree_and_accounting(monkeypatch):
    import filters as flt
    monkeypatch.setattr(flt, "FINANCE_OPEN", True)
    ok = "Requirements:\n- 2 years of experience in financial analysis\n- Advanced Excel and SQL"
    assert flt.finance_gate("Financial Analyst", ok) is None
    assert flt.finance_gate("Financial Analyst", "Requirements:\n- 3+ years of experience in FP&A\n- Excel") == "finance title asks 3 years"
    assert flt.finance_gate("FP&A Analyst", "Requirements:\n- Bachelor's degree in Finance or Accounting\n- Excel")
    assert flt.finance_gate("Financial Analyst I", "Requirements:\n- Bachelor's degree in Finance, Statistics or related field\n- Excel") is None
    assert flt.finance_gate("Financial Analyst", "Requirements:\n- Bachelor's degree in Finance, Statistics or related field\n- Excel") == "finance title with no years listed"
    assert flt.finance_gate("Senior Financial Analyst", ok) == "senior finance title"
    assert flt.finance_gate("Financial Analyst II", ok) == "senior finance title"
    assert flt.finance_gate("Financial Analyst", "Requirements:\n- 0-2 years of experience\n- Excel") is None
    assert flt.finance_gate("Financial Analyst", "Requirements:\n- 1 year of accounting experience\n- Excel")
    assert flt.finance_gate("Financial Analyst", "Requirements:\n- CPA required")
    assert flt.finance_gate("Financial Analyst", "") == "finance title with no description"


def test_entry_level():
    import filters as flt
    assert flt.entry_level("Data Analyst", "Requirements\n- 0-1 years of experience with SQL")
    assert flt.entry_level("Data Analyst", "Requirements\n- 1+ years of experience with SQL")
    assert not flt.entry_level("Data Analyst", "Requirements\n- 2+ years of experience with SQL")
    assert not flt.entry_level("Junior Data Analyst", "Requirements\n- 3+ years of experience with SQL")
    assert not flt.entry_level("Senior Analyst, Business Analytics", "Requirements\n- 1+ years of experience with SQL")
    assert not flt.entry_level("Experienced Analyst", "Requirements\n- 0-1 years of experience with SQL")
    for t in ("Junior Data Analyst", "Jr. BI Analyst", "Data Analyst I", "Entry Level Reporting Analyst", "Associate Data Analyst",
              "Data Analyst, New Grad"):
        assert flt.entry_level(t, "Requirements\n- SQL and Excel"), t
    for t in ("Data Analyst", "Associate Director, Analytics", "Senior Associate, Data", "Data Analyst II"):
        assert not flt.entry_level(t, "Requirements\n- SQL and Excel"), t
