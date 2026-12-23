import email
import email.header
import html
import imaplib
import os
import re
import smtplib
from email.message import EmailMessage

from filters import HISTORY, SOFT, TOOLS, YEARS, _sentences, html_to_text, pay, years_required

MARK = re.compile(YEARS.pattern + "|" + TOOLS.pattern, re.I)


def _highlight(p):
    def hit(m):
        s = m.group(0)
        if not TOOLS.fullmatch(s):
            # "18 years of age" and "30 years in business" are not asks, the words around the number tell
            near = p[max(0, m.start() - 80):m.end() + 80].lower()
            if re.match(r"\s*(of age|old)\b", p[m.end():], re.I) or not ("experience" in near or "+" in s):
                return s
        return f"<mark style='background:#fff3a3;color:#202124'>{s}</mark>"
    return MARK.sub(hit, p)


# the first match wins, so "preferred qualifications" is not a plain qualification
SECTIONS = [
    ("skip", re.compile(r"(our |great |other (employee )?|employee |company )?(benefits?|perks|rewards)\b|total rewards|what we('ll)? (offer|provide)|about (us\b|[a-z&. ]+ (inc|llc|company)\b)"
                        r"|who (we are|are we)|why |our (company|values|commitment|culture|promise|mission|story)|company (overview|description)|equal |eeo|e-verify"
                        r"|(base )?(pay|salary)\b|compensation|(reasonable )?accommodation|physical |mental|working conditions|work environment|to apply|apply |how to apply"
                        r"|privacy|disclaimer|additional locations|diversity|job (family|segment|category)|background screening|information for", re.I)),
    ("nice", re.compile(r"(preferred|desired|nice[- ]to[- ]have|bonus|additional (qualifications?|skills)|(great )?(if you|pluses))", re.I)),
    ("do", re.compile(r"((key|job|primary|essential|major|general|main|core|your(?! (experience|background|skills|qualif|profile))|position|principal|significant) )*(job )?(duties|responsibilit|functions|accountabilit|activities|work activities)"
                      r"|what you('ll| will)? (do|be doing|be responsible)|in this role|a day in|day[- ]to[- ]day|how you('ll| will) (contribute|make)|the work", re.I)),
    ("need", re.compile(r"((required|minimum|basic|technical|critical|core|position|job|key|other|work|most relevant) )*(qualifications?|requirements?|required|skills|education|experience|competencies"
                        r"|certifications?|licenses|knowledge)|must[- ]haves?|your (experience|background|skills|qualifications|profile)|what (you('ll| will)? (bring|need|have)|we('re| are) looking for|it takes)|who (you are|are you|we are looking for)|about you\b", re.I)),
    ("about", re.compile(r"((job|position|role) )?(summary|overview|description|purpose)|(about )?(the|this) (role|job|position|opportunity|team|department)|the opportunity", re.I)),
]
LEGAL = re.compile(r"equal (employment )?(opportunity|housing)|without regard|discriminat|reasonable accommodation|e-verify|protected veteran", re.I)
# company text that follows the last bullet with no heading of its own
FLUFF = re.compile(r"our mission|we are committed|we('re| are) proud|benefits (package|include)|comprehensive benefits|401\(?k|pay is based|base pay|(salary|pay|hourly) (range|rate)"
                   r"|range for this (role|position)|application (deadline|window)|minimum wage laws|telecommuter policy|great place to work|talent (community|network)", re.I)
# headings that only repeat the block they sit in
PLAIN_HEAD = re.compile(r"qualification|requirement|required|responsibilit|duties|functions|preferred|nice|desired|bonus|what you|what we|who |about|overview|summary|description|in this role|the (role|opportunity)", re.I)
WORK_AUTH = re.compile(r"sponsor(?!ed (health|medical|dental|vision|benefit|insurance|plan|401|retirement|event))|\bvisas?\b|h-?1-?b|work authori|authoriz\w+ to work|citizen(?!s (bank|financial))"
                       r"|green ?card|permanent resident|clearance|\bitar\b", re.I)


def _kind(line):
    s = line.strip(" *#_:").replace("’", "'")
    if not s or len(s) > 70 or re.match(r"[-•·]", line) or re.search(r"[.!;,]$", s):
        return None
    return next((k for k, p in SECTIONS if p.match(s)), None)


def _work_auth(s):
    if not WORK_AUTH.search(s):
        return False
    if re.search(r"sponsor", s, re.I):
        # "Media & Sponsorship" and "sponsors with 145 million fans" are not about visas
        return bool(re.search(r"visa|immigra|h-?1|authoriz|employment|candidate|applicant|require|unable|eligib|available|provide|offer|consider|\b(not|no)\b.{0,30}sponsor", s, re.I)
                    and not re.search(r"sponsors\b|sponsored (event|health)", s, re.I))
    return not re.search(r"regard|discriminat|protected|color, |\brace\b", s, re.I)


def _sections(text):
    """The posting's lines by part: need, nice, do, about, skip, plus what it says on work authorization."""
    parts, kind = {k: [] for k in ("need", "nice", "do", "about", "skip")}, "about"
    # some boards send plain text with markdown stars
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text.replace("\\_", "_"))
    for line in text.splitlines():
        line = re.sub(r"^\s*[+§•·*]\s+", "- ", line).strip()
        if not line:
            continue
        head = _kind(line)
        if head:
            kind = head
            # education and skills keep their own small headings
            parts[kind].append("" if kind == "skip" or PLAIN_HEAD.search(line) else line)
        elif LEGAL.search(line) or (not line.startswith("-") and FLUFF.search(line) and not TOOLS.search(line)):
            parts["skip"].append(line)
        # a years ask or a tool is never hidden with the company text
        elif kind == "skip" and YEARS.search(line) and "experience" in line.lower() and not HISTORY.search(line):
            parts["need"].append(line)
        elif kind == "skip" and TOOLS.search(line):
            parts["about"].append(line)
        else:
            parts[kind].append(line)
    auth = [s[:300] for s in _sentences(text) if _work_auth(s)]
    # with no headings to go by, nothing but the legal text is left out
    if not any(parts["need"] + parts["do"]) or sum(map(len, parts["skip"])) > 0.6 * len(text):
        lines = [re.sub(r"^\s*[+§•·*]\s+", "- ", x).strip() for x in text.splitlines() if x.strip()]
        parts = {**dict.fromkeys(parts, []), "about": [x for x in lines if not LEGAL.search(x)], "skip": [x for x in lines if LEGAL.search(x)]}
    return parts, list(dict.fromkeys(auth))


def _lines(lines):
    out, items = [], []

    def flush():
        if items:
            out.append("<ul style='margin:0 0 12px;padding-left:22px'>" + "".join(f"<li style='margin:0 0 6px'>{x}</li>" for x in items) + "</ul>")
            items.clear()
    for line in lines:
        if not line:
            continue
        shown = _highlight(html.escape(line.lstrip("- "), quote=False))
        if line.startswith("-"):
            items.append(shown)
            continue
        flush()
        small = len(line) < 70 and not re.search(r"[.!?;,]$", line)
        out.append(f"<p style='margin:{'14px 0 4px;font-weight:bold' if small else '0 0 12px'}'>{shown}</p>")
    flush()
    return "".join(out)


def _tools(text):
    return {m.lower(): m for m in TOOLS.findall(text)}


def _tool_rows(text, parts):
    need = [s for s in _sentences("\n".join(parts["need"])) if not SOFT.search(s)]
    must = _tools("\n".join(need))
    nice = _tools("\n".join(parts["nice"] + [s for s in _sentences("\n".join(parts["need"])) if SOFT.search(s)]))
    rest = _tools(text)
    pick = lambda found, *seen: ", ".join(v for k, v in found.items() if not any(k in s for s in seen))
    return [("Must have", pick(must)), ("Nice to have", pick(nice, must)), ("Also mentioned", pick(rest, must, nice))]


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
    # a heading right after a list would stick to its last bullet
    text = html_to_text(re.sub(r"(?i)</(li|ul|ol)>", "<br>", jd_html))
    parts, auth = _sections(text)
    years = years_required(text)
    h1b = [x for x in flags if "H-1B" in x]
    asked = "not listed" if years is None else f"{years} year{'' if years == 1 else 's'}"
    rows = [("Years asked", asked),
            ("Sponsorship", "\n".join([x[0].upper() + x[1:] for x in h1b] + auth[:4]) or "not mentioned"),
            ("Location", (job.location or "not listed").replace("; ", "\n")), ("Pay", pay(text) or "not listed"), *_tool_rows(text, parts)]
    small = [("Fit", fit), ("First posted", posted), ("First seen", first_seen), ("Note", ", ".join(x for x in flags if x not in h1b))]
    blocks = [("Requirements", parts["need"]), ("Nice to have", parts["nice"]), ("What you would do", parts["do"]), ("About the job", parts["about"])]
    left_out = "Benefits, company and legal text are left out. The full posting is on the apply page." if any(parts["skip"]) else ""

    plain = "\n".join([f"Apply: {job.url}", "", f"{job.title}, {company}", *(f"{k}: {v}" for k, v in rows if v), ""]
                      + [f"{name}\n" + "\n".join(x for x in lines if x) + "\n" for name, lines in blocks if any(lines)]
                      + [f"{k}: {v}" for k, v in small if v] + [left_out])

    e = html.escape
    table = "".join(f"<tr><td style='color:#5f6368;padding:5px 16px 5px 0;vertical-align:top;white-space:nowrap'>{k}</td>"
                    f"<td style='padding:5px 0;vertical-align:top;font-weight:bold'>{e(str(v)).replace(chr(10), '<br>')}</td></tr>" for k, v in rows if v)
    body = "".join(f"<h2 style='font-size:18px;line-height:1.3;margin:28px 0 8px'>{name}</h2>{_lines(lines)}" for name, lines in blocks if any(lines))
    foot = "".join(f"<div>{k}: {e(str(v))}</div>" for k, v in small if v) + (f"<div style='margin-top:8px'>{left_out}</div>" if left_out else "")
    rich = (f"<div style='font-family:Arial,sans-serif;font-size:15px;line-height:1.5;color:#202124;max-width:640px'>"
            f"<p style='margin:0 0 20px'><a href='{e(job.url)}' style='display:inline-block;background:#1a5fc4;color:#ffffff;padding:13px 32px;"
            f"border-radius:6px;text-decoration:none;font-size:18px;font-weight:bold'>Apply now</a></p>"
            f"<h1 style='font-size:22px;line-height:1.3;margin:0 0 2px'>{e(job.title)}</h1><p style='margin:0 0 14px'>{e(company)}</p>"
            f"<table style='border-collapse:collapse;font-size:15px;line-height:1.45'>{table}</table>{body}"
            f"<div style='margin-top:28px;padding-top:12px;border-top:1px solid #dadce0;color:#5f6368;font-size:13px'>{foot}</div></div>")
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
