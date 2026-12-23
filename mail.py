import email
import email.header
import html
import imaplib
import os
import re
import smtplib
from email.message import EmailMessage

from filters import TOOLS, YEARS, html_to_text, pay, years_required

MARK = re.compile(YEARS.pattern + "|" + TOOLS.pattern, re.I)


def _highlight(p):
    def hit(m):
        s = m.group(0)
        if not TOOLS.fullmatch(s):
            # "18 years of age" and "30 years in business" are not asks, the words around the number tell
            near = p[max(0, m.start() - 80):m.end() + 80].lower()
            if re.match(r"\s*(of age|old)\b", p[m.end():], re.I) or not ("experience" in near or "+" in s):
                return s
        return f"<mark style='background:#fff3a3'>{s}</mark>"
    return MARK.sub(hit, p)


def _paragraphs(text):
    # some boards send plain text with markdown stars, which an email would run together
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(text.replace("\\_", "_"), quote=False))
    text = re.sub(r"(?m)^[ \t]*[+§][ \t]+", "• ", text)
    return "".join(f"<p>{p.strip().replace(chr(10), '<br>')}</p>" for p in re.split(r"\n\s*\n", text) if p.strip())


def _one_line(s):
    return " ".join(str(s).split())


def _message(subject, text, html_body=None):
    m = EmailMessage()
    m["Subject"] = _one_line(subject)
    m["From"] = os.environ["GMAIL_USER"]
    m["To"] = os.environ["ALERT_TO"]
    m.set_content(text)
    if html_body:
        m.add_alternative(html_body, subtype="html")
    return m


COUNTRY = re.compile(r"\b(united states( of america)?|usa|us)\b", re.I)
SHOW_FIRST = ["SQL", "Power BI", "SAP", "Python", "Tableau", "Excel"]


def _short_place(location):
    if re.search(r"remote|work\s+at\s+home|virtual", location, re.I):
        return "Remote"
    first = re.sub(r"\b\d{5}(-\d{4})?\b", "", COUNTRY.sub("", location.split(";")[0]))
    parts = [p.strip(" -") for p in first.split(",") if p.strip(" -")]
    # a street address says less than the city
    if len(parts) > 1 and parts[0][0].isdigit():
        parts = parts[1:]
    return ", ".join(parts[:2]) or ("US" if location.strip() else "location ?")


def _subject(company, job, text, tags):
    years = years_required(text)
    asked = [] if not text else ["yrs ?"] if years is None else [f"{years} yr{'' if years == 1 else 's'}"]
    found = {m.lower(): m for m in TOOLS.findall(text)}
    tools = [t for t in SHOW_FIRST if found.pop(t.lower(), None)] + list(found.values())
    place = job.location or ("Remote" if re.search(r"\bremote\b", job.title, re.I) else "")
    return " | ".join([*tags, *asked, job.title, company, _short_place(place)] + ([", ".join(tools[:3])] if tools else []))


def job_email(company, job, jd_html, flags, first_seen, fit=None, key=None, tags=(), posted=None):
    # some boards send line breaks as escaped "&#xa;" text
    jd_html = re.sub(r"&(?:amp;)?#x[aA];", "<br>", jd_html or "")
    text = html_to_text(jd_html)
    salary = pay(text)
    rows = [("Company", company), ("Title", job.title), ("Location", job.location or "not listed"),
            ("Pay", salary), ("Tools", ", ".join({m.lower(): m for m in TOOLS.findall(text)}.values())),
            ("Fit", fit), ("First posted", posted), ("First seen", first_seen)]
    head = "\n".join(f"{k}: {v}" for k, v in rows if v)
    plain = f"{head}\nApply: {job.url}\nFlags: {', '.join(flags)}\n\n{text}"

    e = html.escape
    table = "".join(f"<tr><td style='color:#666;padding-right:12px'>{k}</td><td><b>{e(str(v))}</b></td></tr>"
                    for k, v in rows if v)
    body = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", jd_html or "")
    if not re.search(r"<\w+[^>]*>", body):
        body = _paragraphs(body)
    # yellow on years and tools, only in the words between tags
    body = "".join(p if p.startswith("<") else _highlight(p) for p in re.split(r"(<[^>]+>)", body))
    rich = (f"<div style='font-family:Arial,sans-serif;max-width:680px'>"
            f"<table>{table}</table>"
            f"<p><a href='{e(job.url)}' style='display:inline-block;background:#1a73e8;color:#fff;padding:12px 28px;"
            f"border-radius:6px;text-decoration:none;font-size:18px'>Apply now</a></p>"
            f"<p style='color:#444'>{e(', '.join(flags))}</p><hr>{body}</div>")
    m = _message(_subject(company, job, text, tags), plain, rich)
    if key:
        # lets a star or delete in gmail be matched back to this job
        m["X-Lookout-Job"] = key
    return m


def notice(subject, body):
    return _message(subject, body)


def send(msg):
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
        s.login(os.environ["GMAIL_USER"], os.environ["GMAIL_APP_PASSWORD"])
        s.send_message(msg)


def alerts(query, days=14):
    """Html bodies of recent emails matching a Gmail search, e.g. from:tesla.com."""
    import email
    import imaplib
    with imaplib.IMAP4_SSL("imap.gmail.com") as box:
        box.login(os.environ["GMAIL_USER"], os.environ["GMAIL_APP_PASSWORD"])
        # all mail, so a filter can keep the alerts out of the inbox
        box.select('"[Gmail]/All Mail"', readonly=True)
        _, ids = box.search(None, "X-GM-RAW", f'"{query} newer_than:{days}d"')
        bodies = []
        for i in ids[0].split():
            _, data = box.fetch(i, "(RFC822)")
            msg = email.message_from_bytes(data[0][1])
            for part in msg.walk():
                if part.get_content_type() == "text/html":
                    bodies.append(part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "ignore"))
        return bodies


def sent_lately(query, days=1):
    import imaplib
    with imaplib.IMAP4_SSL("imap.gmail.com") as box:
        box.login(os.environ["GMAIL_USER"], os.environ["GMAIL_APP_PASSWORD"])
        # deleted mail is only in the trash
        for folder in ('"[Gmail]/All Mail"', '"[Gmail]/Trash"'):
            box.select(folder, readonly=True)
            _, ids = box.search(None, "X-GM-RAW", f'"{query} newer_than:{days}d"')
            if ids[0].split():
                return True
        return False


def reactions(days=30):
    """Job key to +1 for a starred job email, -1 for one in trash. Read-only."""
    found = {}
    with imaplib.IMAP4_SSL("imap.gmail.com") as box:
        box.login(os.environ["GMAIL_USER"], os.environ["GMAIL_APP_PASSWORD"])
        # trash goes last so a starred email that was then deleted counts as bad
        for folder, query, label in (('"[Gmail]/All Mail"', f'"is:starred newer_than:{days}d"', 1),
                                     ('"[Gmail]/Trash"', f'"newer_than:{days}d"', -1)):
            box.select(folder, readonly=True)
            _, ids = box.search(None, "X-GM-RAW", query)
            for i in ids[0].split():
                _, data = box.fetch(i, "(BODY.PEEK[HEADER.FIELDS (X-LOOKOUT-JOB)])")
                key = email.message_from_bytes(data[0][1]).get("X-Lookout-Job")
                # long url ids come back encoded and folded over lines
                key = key and str(email.header.make_header(email.header.decode_header(key))).replace("\r\n", "").replace("\n", "")
                if key and ":" in key:
                    found[key.strip()] = label
    return found
