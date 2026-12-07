"""Read the public Google Forms schema; fail closed on unsupported layouts."""

from dataclasses import asdict, dataclass
import hashlib
from html.parser import HTMLParser
import json
import re
from urllib.parse import urlparse
from urllib.request import Request, urlopen

TIMEOUT = 30
KINDS = {0: "short_text", 1: "paragraph", 2: "radio", 3: "dropdown", 4: "checkboxes", 5: "scale"}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def normalize(text):
    return " ".join(text.split())


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.hidden = {}
        self.actions = []
        self.parts = []
        self.suppressed = 0
        self.email_collection = False
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("script", "style"):
            self.suppressed += 1
        if tag == "form":
            self.actions.append(attrs.get("action", ""))
        if attrs.get("name") == "emailAddress":
            self.email_collection = True
        if tag == "input" and attrs.get("type") == "hidden":
            self.hidden[attrs.get("name")] = attrs.get("value", "")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.suppressed = max(0, self.suppressed - 1)

    def handle_data(self, data):
        if not self.suppressed:
            self.parts.append(data)

    @property
    def text(self):
        return normalize(" ".join(self.parts))


@dataclass
class Question:
    entry: str
    label: str
    kind: str
    required: bool
    choices: list[str]
    issue: str = ""


@dataclass
class Form:
    url: str
    title: str
    questions: list[Question]
    fingerprint: str
    confirmation: str
    hidden: dict
    issues: list[str]

    @property
    def submit_url(self):
        return self.url.removesuffix("/viewform") + "/formResponse"

    @property
    def key(self):
        return digest(self.url)[:24]

    def snapshot(self):
        return {"url": self.url, "title": self.title, "fingerprint": self.fingerprint,
                "questions": [asdict(q) for q in self.questions], "issues": self.issues}


def canonical_url(url):
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.netloc != "docs.google.com":
        raise ValueError("Use an https://docs.google.com/forms/d/e/.../viewform public URL")
    match = re.fullmatch(r"/forms/d/e/([A-Za-z0-9_-]+)/(?:viewform|formResponse)/?", parsed.path)
    if not match:
        raise ValueError("Expected a published Google Forms /forms/d/e/.../viewform URL")
    return f"https://docs.google.com/forms/d/e/{match[1]}/viewform"


def parse_form(url, html):
    url = canonical_url(url)
    marker = re.search(r"\bFB_PUBLIC_LOAD_DATA_\s*=\s*", html)
    if not marker:
        raise ValueError("No public form schema found; the form may be closed or require sign-in")
    try:
        data, _ = json.JSONDecoder().raw_decode(html[marker.end():])
        raw_questions = data[1][1] or []
        title = data[1][8]
        confirmation = data[1][2][0] or "Your response has been recorded."
    except (ValueError, IndexError, TypeError) as exc:
        raise ValueError("Unrecognized Google Forms schema") from exc
    page = Page(html)
    issues = []
    if not any("/formResponse" in action for action in page.actions):
        issues.append("Form is not accepting public submissions or requires sign-in")
    if page.email_collection:
        issues.append("Automatic email collection is not supported; use a normal email question")
    questions = []
    for item in raw_questions:
        kind = item[3]
        if kind in (6, 11, 12):  # Section titles, images, videos: no answers.
            continue
        if kind == 8:
            issues.append("Multi-page forms and sections are not supported in v0.1")
            continue
        entries = item[4] if len(item) > 4 else None
        if not entries:
            issues.append(f"Cannot identify answer field for {item[1]!r}")
            continue
        issue = ""
        if kind not in KINDS or len(entries) != 1:
            issue = f"Unsupported question type {kind} (native date/time, grids, uploads, etc.)"
        entry = entries[0]
        options = entry[1] or []
        choices = [option[0] for option in options if not (len(option) > 4 and option[4])]
        if any(len(option) > 2 and option[2] not in (None, -1, -2) for option in options):
            issue = "Branching answers are not supported"
        if len(entry) > 4 and entry[4]:
            issue = "Custom response validation is not supported in v0.1"
        if kind in (2, 3, 4, 5) and not choices:
            issue = "No ordinary choices are available (Other-only questions are unsupported)"
        questions.append(Question(f"entry.{entry[0]}", item[1], KINDS.get(kind, f"unsupported_{kind}"),
                                  bool(entry[2]), choices, issue))
    if not questions:
        issues.append("No answerable questions found")
    fingerprint = digest({"title": title, "questions": raw_questions, "email_collection": page.email_collection})
    return Form(url, title, questions, fingerprint, Page(confirmation).text, page.hidden, issues)


def fetch_form(url):
    url = canonical_url(url)
    request = Request(url, headers={"User-Agent": "GoogleFormRunner/0.1 (synthetic form testing)"})
    with urlopen(request, timeout=TIMEOUT) as response:
        final = canonical_url(response.geturl())
        if final != url:
            raise ValueError("Unexpected redirect to another form")
        html = response.read().decode("utf-8")
    return parse_form(url, html)


def ensure_supported(form):
    issues = form.issues + [f"{q.label}: {q.issue}" for q in form.questions if q.issue]
    if issues:
        raise ValueError("Form cannot run:\n- " + "\n- ".join(issues))
