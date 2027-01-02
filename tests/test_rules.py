import json
import os

import filters as flt

POSTINGS = {p["key"]: p for p in json.load(open(os.path.join(os.path.dirname(__file__), "postings.json"), encoding="utf-8"))}


def reason(p):
    return flt.employer_title_drop(p["company"], p["title"]) or (
        p["text"] and (flt.jd_drop(p["title"], p["location"], p["text"]) or flt.not_cs(p["text"], p["title"])))


def test_real_postings():
    want = {"totalenergies": "auto-reject employer", "mdanderson": "epic experience", "adi": "sponsorship",
            "homedepot": "auto-reject employer", "stripe": "big brand", "hpe": "no technical skill", "southerngas": "auto-reject employer",
            "capone": "finance employer"}
    for key, start in want.items():
        assert (reason(POSTINGS[key]) or "").startswith(start), key
    for key in ("upenn", "marathon"):
        assert reason(POSTINGS[key]) is None, key
    assert flt.sponsor_friendly(POSTINGS["capone"]["company"], POSTINGS["capone"]["text"])
    assert flt.sponsor_friendly(POSTINGS["upenn"]["company"], POSTINGS["upenn"]["text"])


def test_stripe_posting_is_a_labor_certification_ad():
    p = POSTINGS["stripe"]
    assert flt.jd_drop(p["title"], p["location"], p["text"]) == "labor certification ad"


def test_totalenergies_visa_line():
    # from totalenergies' operational compliance analyst posting
    text = "Requirements\n- Experience with SQL\nThe company is unable to sponsor employment visas or consider candidates on time-limited visa status for this position."
    assert flt.jd_drop("Analyst", "Houston, TX", text).startswith("sponsorship")


def test_gis_specialists_drop():
    assert flt.employer_title_drop("Oncor", "GIS Specialist II") == "gis specialist"
    assert flt.employer_title_drop("Oncor", "Specialist, GIS Data") == "gis specialist"
    assert flt.employer_title_drop("Oncor", "GIS Data Analyst") is None
    assert flt.employer_title_drop("Oncor", "GIS Analyst") is None


def test_company_and_title_rules():
    assert flt.employer_title_drop("Georgia Power", "Data Analyst") == "auto-reject employer"
    assert flt.employer_title_drop("U.S. Bank", "Data Analyst") == "auto-reject employer"
    assert flt.employer_title_drop("Northwell Health", "Data Analyst") is None
    assert flt.employer_title_drop("Stryker", "Data Analyst") is None
    assert flt.employer_title_drop("Medline", "Data Analyst") is None
    assert flt.employer_title_drop("Amazon", "Data Engineer, New Grad") is None
    assert flt.employer_title_drop("Google", "Data Analyst") == "big brand, not early career"
    assert flt.employer_title_drop("Acme", "Lead Data Analyst") == "title word: Lead"
    assert flt.employer_title_drop("Acme", "Staffing Analyst") is None
    assert flt.employer_title_drop("Acme", "International Trade Analyst") is None
    assert flt.employer_title_drop("Acme", "Financial Data Analyst") is None
    for t in ("Senior Financial Analyst", "Sr. Finance Analyst", "Senior Analyst, Finance", "Financial Operations Analyst", "FP&A Financial Analyst"):
        assert flt.employer_title_drop("Acme", t), t
    for t in ("Accounts Receivable Analyst", "Business Affairs Analyst",
              "Senior Regulatory Affairs Specialist - Data Management", "Regulatory Affairs Data Specialist"):
        assert flt.employer_title_drop("Acme", t), t
    for t in ("Analytics Engineer, Finance", "Finance Business Intelligence Analyst", "Financial Systems Analyst"):
        assert flt.employer_title_drop("Acme", t) is None, t
    assert flt.employer_title_drop("Freeport LNG", "Sr. Analyst, Financial Reporting")
    assert flt.employer_title_drop("Alcoa", "Global IT Sourcing Specialist") == "supply chain job, not analyst work"
    assert flt.employer_title_drop("Acme", "IT Analyst - Cloud Engineer 2") == "title word: Cloud Engineer"
    for t in ("Regulatory Data Analyst", "Analyst, Regulatory Operations", "Compliance Data Analyst"):
        assert flt.employer_title_drop("Acme", t), t


def test_description_rules():
    base = "Requirements\n- 2+ years with SQL and Python\n"
    assert flt.jd_drop("Analyst", "", base) is None
    assert flt.jd_drop("Analyst", "", "Requirements\n- Advanced Excel and SAP\n") == "no technical skill"
    # athenahealth: "our employees spark the innovation"
    athena = "Our employees spark the innovation.\nRequirements\n- 2-4 years of customer service experience\n"
    assert flt.jd_drop("Live Operator Analyst", "", athena) == "no technical skill"
    assert not flt.skills_ok(athena) and not flt.DATA_TOOLS.search(athena)
    assert flt.jd_drop("Analyst", "", "Requirements\n- Spark and Databricks\n") is None
    # robert half: "proficiency with visualization tools"
    assert flt.jd_drop("Data Analyst", "", "Qualifications\n- Proficiency with visualization tools, spreadsheets\n") is None
    assert flt.jd_drop("Data Analyst", "", "Qualifications\n- Experience in data visualization\n") is None
    assert flt.skills_ok("Apache Spark") and flt.skills_ok("PySpark jobs")
    assert flt.jd_drop("Analyst", "", base + "Must reside in Ohio.").startswith("state residency")
    assert flt.jd_drop("Analyst", "", base + "Must reside in Texas.") is None
    assert flt.jd_drop("Analyst", "REMOTE-California", base).startswith("state residency")
    assert flt.jd_drop("Analyst", "", base + "Multiple Positions Available.\n#LI-DNI") == "labor certification ad"
    assert flt.jd_drop("Analyst", "", base + "- 3+ years of experience in revenue operations\n").startswith("function years")
    assert flt.jd_drop("Analyst", "", base + "- Experience with Google Analytics\n").startswith("function years")


def test_internship_and_years():
    assert flt.student_only("Summer Analyst Program", "Must be graduating in May 2027.")
    assert not flt.student_only("Data Analyst", "Graduated in May 2026 or earlier.")
    assert flt.years_required("Requirements\n- 3-5 years of experience") == 3


def test_boosts():
    assert flt.fit_boost("Acme", "Houston, TX") and flt.fit_boost("Oncor", "Dallas") and not flt.fit_boost("Acme", "Boston, MA")
    assert flt.sponsor_friendly("University of Pennsylvania", "") and not flt.sponsor_friendly("Acme", "We do not sponsor.")


def test_interns_need_their_description():
    assert flt.employer_title_drop("Live Nation", "Strategy and Analytics Intern") is None
    assert flt.employer_title_drop("DaVita", "Data Analyst") is None


def test_contract_roles():
    assert flt.contract("Data Analyst (Contract)", "")
    assert flt.contract("Data Analyst", "Duration: 6-12 months to start")
    assert flt.contract("BI Developer", "Pay Range: $18 to $20 p/h on w-2")
    assert flt.contract("Data Analyst", "This is a 6 month contract to hire role.")
    assert flt.contract("Data Analyst", "Employment Type: Contract")
    assert flt.contract("Data Analyst", "Temporary assignment through March")
    assert not flt.contract("Data Analyst", "Manage vendor contracts and contract renewals.")
    assert not flt.contract("Payroll Analyst", "Process W-2 forms each year.")
    assert not flt.contract("Data Analyst", "Full-time. Our contractors and employees love it here.")


def test_medical_jobs():
    assert flt.employer_title_drop("Acme", "Claims Data Analyst") is None
    assert flt.employer_title_drop("Acme", "Claims Analyst") == "medical title: Claims"
    assert flt.employer_title_drop("Acme", "Clinical Reporting Analyst") is None
    assert flt.employer_title_drop("Acme", "Clinical Data Coordinator") == "medical title: Clinical"
    assert flt.employer_title_drop("Acme", "Pharmacy Data Analyst") == "medical title: Pharmacy"
    assert flt.employer_title_drop("Acme", "Epic Clarity Report Writer") == "medical title: Epic"
    assert flt.employer_title_drop("Acme", "Revenue Cycle Analyst") == "medical title: Revenue Cycle"
    assert flt.employer_title_drop("Acme", "340B Program Analyst") == "medical title: 340B"
    assert flt.employer_title_drop("Acme", "Data Analyst") is None
    assert flt.employer_title_drop("Acme", "Hospitality Data Analyst") is None
    base = "Requirements\n- 2+ years with SQL and Python\n"
    assert flt.jd_drop("Operations Analyst", "", base + "- Experience with Medicare and Medicaid data\n") == "medical work: Medicare, Medicaid"
    assert flt.jd_drop("Analyst", "", "Requirements\n- SQL and Python\n- Knowledge of HIPAA and PHI handling\n") == "medical work: HIPAA, PHI"
    # a hospital's own pages mention patients and hipaa, the role itself is plain data work
    hospital = ("About us\nOur hospital and clinics serve patients across Texas. We follow HIPAA.\n"
                "Requirements\n- 2+ years with SQL and Python\nBenefits\nPhysicians and staff get great care.\n")
    assert flt.jd_drop("Data Analyst", "", hospital) is None
    assert flt.jd_drop("Data Analyst", "", base + "Our hospitality group uses a CMS for the website.") is None
    assert flt.jd_drop("Data Analyst", "", base + "Medical, dental and vision. HIPAA notice.") is None


def test_finance_titles():
    for t, w in [("Quant Analytics Senior Associate", "Quant"), ("Credit Risk Data Analyst", "Credit"), ("Fraud Intelligence Analyst", "Fraud"),
                 ("AML/KYC Analyst", "AML"), ("Pricing Analyst", "Pricing"), ("Deal Desk Analyst", "Deal Desk"),
                 ("Regulatory Reporting Analyst", "Regulatory Reporting"), ("Portfolio Solutions Associate", "Portfolio"),
                 ("Loan Data Analyst", "Loan"), ("Mortgage Operations Analyst", "Mortgage"), ("OTC Derivatives Analyst", "Derivatives"),
                 ("Analyst, Index Management", "Index Management"), ("Data Analyst - Commercial Banking", "Banking")]:
        assert flt.employer_title_drop("Acme", t) == f"finance title: {w}", t
    assert flt.employer_title_drop("Acme", "Data Analyst") is None
    assert flt.employer_title_drop("Acme", "Business Intelligence Analyst") is None


def test_finance_employers():
    for name in ["Pismo", "Braintree", "Finicity", "Oliver Wyman", "Simility, a Paypal Service", "Goldman Sachs", "American Express", "Discover Financial Services", "SentiLink", "JPMorgan Chase"]:
        assert flt.employer_title_drop(name, "Data Analyst") == "finance employer", name
    assert flt.employer_title_drop("Discovery Education", "Data Analyst") is None


def test_xai_blocked():
    for name in ["xAI", "X.AI", "Addison Group", "The Home Depot", "CenterPoint Energy", "DHL Supply Chain"]:
        assert flt.employer_title_drop(name, "Analytics Engineer") == "auto-reject employer", name
    assert flt.employer_title_drop("Maxai Labs", "Data Analyst") is None


def test_energy_keeps_risk_and_pricing():
    assert flt.employer_title_drop("NRG Energy", "Risk Analyst") is None
    assert flt.employer_title_drop("Acme", "Power Pricing Analyst") is None
    assert flt.employer_title_drop("Vistra Energy", "Energy Risk Analyst") is None
    assert flt.employer_title_drop("Vistra Energy", "Derivatives Analyst") is None
    assert flt.employer_title_drop("NRG Energy", "Credit Analyst") == "finance title: Credit"
    assert flt.employer_title_drop("Acme", "Pricing Analyst") == "finance title: Pricing"


def test_industry_experience_required():
    jd = ("Required Skills & Experience\n- 3+ years of experience in a Data Analyst role\n"
          "- Prior experience working in the insurance industry is required\n- Strong SQL and Power BI skills\n")
    assert flt.jd_drop("Data Analyst", "Boston, MA", jd).startswith("industry experience")
    banking = "Requirements\n- 2 years of SQL experience\n- Banking or financial services experience required\n"
    assert flt.jd_drop("Data Analyst", "Dallas, TX", banking).startswith("industry experience")
    preferred = "Requirements\n- SQL and Python\nPreferred Qualifications\n- Insurance industry experience\n"
    assert flt.jd_drop("Data Analyst", "Dallas, TX", preferred) is None
    assert flt.employer_title_drop("Motion Recruitment", "Insurance Data Analyst - Boston, MA") == "finance title: Insurance"


def test_uscis_and_nuclear_site_notes_are_not_requirements():
    f = {"dealbreakers": ["security clearance", "us citizen"]}
    for ok in ("Eligible to work in the United States in accordance with US Citizenship and Immigration Services regulations.",
               "Please note that roles supporting Talen Energy's nuclear facilities are subject to rigorous background investigation and "
               "security clearance requirements consistent with federal regulatory standards."):
        assert not flt.dealbreakers(ok, f), ok
    for bad in ("U.S. citizenship is required for this role.", "Must be a US citizen.", "This role requires an active security clearance.",
                "This position requires security clearance at our nuclear facilities.",
                "Must have US citizenship and be registered with US Citizenship and Immigration Services."):
        assert flt.dealbreakers(bad, f), bad


def test_fair_chance_notice_is_not_a_clearance():
    f = {"dealbreakers": ["security clearance"]}
    notice = ("The Company will consider qualified applicants with arrest and conviction records in accordance with "
              "federal, state, and local laws and/or security clearance requirements, including, as applicable:")
    assert not flt.dealbreakers(notice, f)
    assert flt.dealbreakers("Active security clearance required.", f)


def test_health_data_jobs_pass_unless_they_need_epic():
    base = "Requirements\n- 2+ years with SQL and Python\n"
    assert flt.jd_drop("Data Analyst", "", base + "- Experience with Medicare and Medicaid data\n") is None
    for line in ("- Epic certification required\n", "- Experience with Epic Clarity\n", "- Knowledge of Caboodle\n"):
        assert flt.jd_drop("Data Analyst", "", base + line).startswith("epic experience"), line
    assert flt.jd_drop("Data Analyst", "", base + "- Epic experience preferred\n") is None
    assert flt.jd_drop("Data Analyst", "", base + "- Write epics and user stories\n") is None


def test_every_role_gets_three_years():
    assert flt.max_years("Data Engineer II") == flt.max_years("Azure Cloud Engineer") == 3
    assert flt.max_years("Data Analyst") == flt.max_years("BI Developer") == 3
    for t in ("Senior Data Engineer - AWS - REMOTE", "Sr. Data Engineer", "Data Engineer, Senior", "Senior Analytics Engineer"):
        assert flt.senior_data_engineer(t), t
    for t in ("Data Engineer", "Data Engineer II", "Mid – Senior Data Engineer", "Senior Data Analyst", "Senior BI Developer"):
        assert not flt.senior_data_engineer(t), t
    assert flt.jd_drop("Data Engineer", "", "Great team, SQL daily") is None


def test_health_insurance_claims_experience_is_out():
    base = "Requirements\n- 2+ years with SQL and Python\n"
    for line in ("- 2 years of experience with healthcare claims data\n", "- Knowledge of Facets\n", "- Medical claims experience\n"):
        assert flt.jd_drop("Data Analyst", "", base + line).startswith("claims experience"), line
    for line in ("- Claims data experience preferred\n", "- Experience with Oracle ERP and SAP\n", "- Knowledge of healthcare data\n",
                 "- Our team investigates claims about product quality\n"):
        assert flt.jd_drop("Data Analyst", "", base + line) is None, line


def test_company_systems_are_out_except_in_healthcare():
    text = "Requirements\n- SQL\n- Experience with Oracle ERP\n"
    assert flt.work_tool("Acme", "Data Analyst", text) == "Experience with Oracle ERP"
    assert flt.work_tool("Cigna", "Data Analyst", text) is None
    assert flt.work_tool("Acme", "Workday Analyst", "SQL")
    for line in ("Experience with SAP", "Experience with SAP or Oracle ERP", "Experience with an ERP such as NetSuite",
                 "NetSuite experience preferred", "You will work a normal workday"):
        assert flt.work_tool("Acme", "Data Analyst", f"Requirements\n- {line}\n") is None, line
