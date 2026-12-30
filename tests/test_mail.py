import mail
from fetchers import Job


def test_job_email(monkeypatch):
    monkeypatch.setenv("GMAIL_USER", "me@example.com")
    monkeypatch.setenv("ALERT_TO", "me@example.com")
    job = Job("1", "Data Analyst", "Houston, TX", "https://x/1")
    msg = mail.job_email("Acme", job, "<p>Pay $70,000 - $85,000</p>Line one&amp;#xa;&#xa;Line two",
                         ["possible repost"], "Nov 02, 08:25 AM CT")
    assert msg["Subject"] == "yrs ? | Data Analyst | Acme | Houston, TX"
    plain = msg.get_body(("plain",)).get_content()
    rich = msg.get_body(("html",)).get_content()
    assert "#xa" not in plain and "#xa" not in rich
    assert "Line one" in plain and "Line two" in plain
    assert "$70,000 - $85,000" in plain
    assert "href='https://x/1'" in rich and "possible repost" in rich


def test_subject_shows_years_place_and_tools():
    job = Job("1", "Data Analyst", "431 S 18th St, Columbus, OH, 43205, United States; Dayton, OH", "u")
    text = "Requirements\n- 1+ years of experience with Tableau, dbt, SAP and SQL"
    assert mail._subject("Ohio State", job, text, ["H-1B"]) == "H-1B | 1 yr | Data Analyst | Ohio State | Columbus, OH | SQL, SAP, Tableau"
    assert mail._short_place("United States; Remote") == "Remote"
    assert mail._short_place("United States") == "US" and mail._short_place("") == "location ?"


def test_entry_job_gets_a_banner(monkeypatch):
    monkeypatch.setenv("GMAIL_USER", "a@b.c")
    monkeypatch.setenv("ALERT_TO", "a@b.c")
    job = Job("1", "Junior Data Analyst", "Houston, TX", "https://x/1")
    msg = mail.job_email("Acme", job, "<p>SQL</p>", [], "Nov 06", tags=["ENTRY"])
    assert "Entry level" in msg.get_body(("html",)).get_content()
    assert "Entry level" in msg.get_body(("plain",)).get_content()
    other = mail.job_email("Acme", job, "<p>SQL</p>", [], "Nov 06")
    assert "Entry level" not in other.get_body(("html",)).get_content()


def test_email_has_fit_row_and_job_header(monkeypatch):
    monkeypatch.setenv("GMAIL_USER", "a@b.c")
    monkeypatch.setenv("ALERT_TO", "a@b.c")
    job = Job("1", "Data Analyst", "Houston, TX", "https://x/1")
    msg = mail.job_email("Acme", job, "<p>SQL</p>", [], "Nov 06", fit="82% (learned from 60 reactions)", key="7:abc")
    assert msg["X-Lookout-Job"] == "7:abc"
    page = msg.get_body(("html",)).get_content()
    assert "Fit" in page and "82%" in page


class FakeBox:
    folders = {'"[Gmail]/All Mail"': {b"1": "1:a", b"2": "1:b", b"3": None}, '"[Gmail]/Trash"': {b"9": "1:a"}}

    def __init__(self, host):
        self.folder = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self, user, password):
        pass

    def select(self, folder, readonly=False):
        assert readonly
        self.folder = folder

    def search(self, charset, *query):
        return "OK", [b" ".join(self.folders[self.folder])]

    def fetch(self, i, spec):
        key = self.folders[self.folder][i]
        return "OK", [(b"x", (f"X-Lookout-Job: {key}\r\n\r\n" if key else "\r\n").encode())]


def test_reactions_trash_wins_and_ignores_unkeyed(monkeypatch):
    monkeypatch.setenv("GMAIL_USER", "a@b.c")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "x")
    monkeypatch.setattr(mail.imaplib, "IMAP4_SSL", FakeBox)
    assert mail.reactions() == {"1:a": -1, "1:b": 1}


def test_email_highlights_experience_and_tools(monkeypatch):
    monkeypatch.setenv("GMAIL_USER", "a@b.c")
    monkeypatch.setenv("ALERT_TO", "a@b.c")
    job = Job("1", "Analyst - Cost", "Houston, TX", "https://x/1")
    jd = "<p class='sql'>2-5 years of relevant job-related experience</p><li>Strong SQL and Power BI skills, Excel</li>"
    rich = mail.job_email("Acme", job, jd, [], "Nov 06").get_body(("html",)).get_content()
    mark = "<mark style='background:#fff3a3;color:#202124'>"
    assert f"{mark}2-5 years</mark>" in rich
    assert f"{mark}SQL</mark>" in rich and f"{mark}Power BI</mark>" in rich and f"{mark}Excel</mark>" in rich
    assert "Also mentioned</td>" in rich and rich.count("&nbsp;SQL&nbsp;</mark>") == 1


def test_email_without_description_has_no_tools_row(monkeypatch):
    monkeypatch.setenv("GMAIL_USER", "a@b.c")
    monkeypatch.setenv("ALERT_TO", "a@b.c")
    job = Job("1", "Data Analyst", "Houston, TX", "https://x/1")
    rich = mail.job_email("Acme", job, "", [], "Nov 06").get_body(("html",)).get_content()
    assert "Tools" not in rich and "<mark" not in rich


def test_plain_text_description_keeps_its_paragraphs(monkeypatch):
    monkeypatch.setenv("GMAIL_USER", "a@b.c")
    monkeypatch.setenv("ALERT_TO", "a@b.c")
    job = Job("1", "Ops Analyst", "Pennington, NJ", "https://x/1")
    jd = ("**To proceed, you must be at least 18 years of age.**\n  \n\n  \n**Job Description:**\nHandles tax reporting & more.\n\n"
          "+ Proficient in Excel\n+ 3+ years of experience in reporting\n§ Link (https://x/job\_1)")
    rich = mail.job_email("Acme", job, jd, [], "Nov 06").get_body(("html",)).get_content()
    mark = "<mark style='background:#fff3a3;color:#202124'>"
    assert ">To proceed, you must be at least 18 years of age.</p>" in rich
    assert ">Handles tax reporting &amp; more.</p>" in rich
    assert f">Proficient in {mark}Excel</mark></li>" in rich and f">{mark}3+ years</mark> of experience" in rich
    assert "job_1" in rich


def test_body_puts_the_ask_first_and_drops_company_text(monkeypatch):
    monkeypatch.setenv("GMAIL_USER", "a@b.c")
    monkeypatch.setenv("ALERT_TO", "a@b.c")
    job = Job("1", "Data Analyst", "Houston, TX; Pearland, TX", "https://x/1")
    jd = ("<p>About Us</p><p>We are the best.</p><p>We will not sponsor visas for this position.</p><p>Needs 2 years of experience here.</p>"
          "<p>Responsibilities</p><li>Build weekly reports for the operations team and explain what changed</li><li>Clean data from several sources and keep it correct</li><li>Work with managers to find out what they need to know</li><p>Required Qualifications:</p><li>SQL</li><li>Tableau preferred</li>"
          "<p>Preferred Qualifications</p><li>Python</li><p>Benefits</p><li>Free lunch</li>"
          "<p>Equal opportunity employer without regard to race or citizenship.</p>")
    msg = mail.job_email("Acme", job, jd, ["sponsored 9 new H-1Bs in FY2026"], "Dec 23")
    plain = msg.get_body(("plain",)).get_content()
    assert plain.startswith("Apply: https://x/1")
    for line in ("Years asked: 2 years", "Must have: SQL", "Nice to have: Python, Tableau", "We will not sponsor visas for this position.",
                 "Sponsored 9 new H-1Bs in FY2026", "Houston, TX\nPearland, TX", "Needs 2 years of experience here."):
        assert line in plain, line
    assert plain.index("Requirements\n") < plain.index("What you would do\n")
    for gone in ("Free lunch", "We are the best", "without regard"):
        assert gone not in plain, gone


def test_company_sponsorship_is_not_visa_sponsorship():
    assert not mail._work_auth("Our Media & Sponsorship arm connects sponsors with fans.")
    assert mail._work_auth("Applicants must be authorized to work without sponsorship.")
    assert mail._work_auth("Must be a U.S. citizen.")


def test_only_experience_years_are_highlighted(monkeypatch):
    monkeypatch.setenv("GMAIL_USER", "a@b.c")
    monkeypatch.setenv("ALERT_TO", "a@b.c")
    job = Job("1", "Ops Analyst", "Pennington, NJ", "https://x/1")
    jd = "<p>Must be 18 years of age. We have led the field for 30 years.</p><p>Minimum 2 years experience with SQL.</p>"
    rich = mail.job_email("Acme", job, jd, [], "Nov 06").get_body(("html",)).get_content()
    assert "18 years of age" in rich and "30 years." in rich and ">2 years</mark>" in rich and ">SQL</mark>" in rich


def test_other_skills_are_blue_and_listed_once(monkeypatch):
    monkeypatch.setenv("GMAIL_USER", "a@b.c")
    monkeypatch.setenv("ALERT_TO", "a@b.c")
    jd = ("<p>Requirements</p><ul><li>Excel, Word, and PowerPoint</li><li>Git, Jira and MS Excel</li><li>Python, R, or SAS</li>"
          "<li>Excel in a fast team, strong communication skills</li></ul><p>Preferred</p><ul><li>Tableau and Salesforce</li></ul>")
    m = mail.job_email("Acme", Job("1", "Data Analyst", "Austin, TX", "https://x/1"), jd, [], "Dec 23")
    plain, rich = (m.get_body((k,)).get_content() for k in ("plain", "html"))
    assert "Must have: Excel, Python, R, SAS, Word, PowerPoint, Git, Jira" in plain
    assert "Nice to have: Tableau, Salesforce" in plain
    assert "background:#cfe4ff;color:#202124'>Git</mark>" in rich and "background:#fff3a3;color:#202124'>Python</mark>" in rich
    assert ">communication skills</mark>" in rich


def test_plain_words_are_not_skills():
    found = [v[0] for _, v in mail._skills("Access to teams by word of mouth. R&D outlook. A lean budget. You excel at work.")]
    assert found == []


def test_pay_row_says_the_unit(monkeypatch):
    monkeypatch.setenv("GMAIL_USER", "a@b.c")
    monkeypatch.setenv("ALERT_TO", "a@b.c")
    m = mail.job_email("Acme", Job("1", "Data Analyst", "Chicago, IL", "https://x/1"), "<p>Contract - $37.00-$47.00 Per Hr</p>", [], "Dec 23")
    assert "Pay: $37.00-$47.00 an hour" in m.get_body(("plain",)).get_content()


def test_preferred_years_are_named_as_preferred(monkeypatch):
    monkeypatch.setenv("GMAIL_USER", "me@example.com")
    monkeypatch.setenv("ALERT_TO", "me@example.com")
    job = Job("1", "Data Analyst", "Houston, TX", "u")
    text = "Requirements\n- SQL\nPreferred Qualifications:\n- 5+ years of experience in analytics"
    assert mail._subject("Acme", job, text, []).startswith("5 yrs preferred | Data Analyst")
    msg = mail.job_email("Acme", job, "<p>" + text.replace("\n", "</p><p>") + "</p>", [], "Dec 24")
    assert "none required, 5 preferred" in msg.get_body(("plain",)).get_content()
