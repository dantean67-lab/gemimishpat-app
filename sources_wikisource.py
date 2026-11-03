"""Retrieval from the Open Law Book (ספר החוקים הפתוח) on Hebrew Wikisource.

Format notes (checked against the live wikitext/HTML of "חוק עבודת הנוער" and "חוק העונשין"):
- A section starts with {{ח:סעיף|<number>|<title>|תיקון: ...|אחר=...}}.
  Schedule items use {{ח:סעיף*|(1)||עוגן=תוספת 1 פרט 1}}.
- The rendered HTML gives each section an anchor id "סעיף_<number>" (e.g. #סעיף_2א);
  schedule items get the עוגן value with spaces as underscores (e.g. #תוספת_1_פרט_1).
- Chapter headings are {{ח:קטע1..4|...}}; sub-clause labels are {{ח:תת|(א)}}, {{ח:תתת|(1)}} ...;
  {{ח:ת}} starts plain text; links are {{ח:פנימי|target|display}} / {{ח:חיצוני|target|display}};
  notes are {{ח:הערה|...}}.
"""

import html
import json
import re
import threading
from urllib.parse import quote

import requests
import streamlit as st

import llm

API = "https://he.wikisource.org/w/api.php"
WIKI_BASE = "https://he.wikisource.org/wiki/"
USER_AGENT = (
    "GemiMishpat/0.1 (https://gemimishpat.streamlit.app; "
    "https://github.com/dantean67-lab/gemimishpat-app)"
)
TIMEOUT = 15
PLANNER_MODEL = "openai/gpt-oss-20b"
PLANNER_VERSION = "1"

MAX_LAWS = 3
MAX_SECTIONS = 6
SECTION_CHARS = 700
TOTAL_CHARS = 4000
LAW_PREFIXES = ("חוק", "פקודת", "תקנות")

DAY = 24 * 60 * 60

# One Wikisource request at a time across all users of this server.
_HTTP_LOCK = threading.Lock()


def _api_get(params: dict) -> dict:
    with _HTTP_LOCK:
        r = requests.get(
            API,
            params={**params, "format": "json", "formatversion": 2},
            headers={"User-Agent": USER_AGENT},
            timeout=TIMEOUT,
        )
    r.raise_for_status()
    return r.json()


# ---------------------------------------------------------------------------
# a) Query planning (small model)
# ---------------------------------------------------------------------------
PLANNER_PROMPT = """You plan a search in the Israeli law book (Hebrew Wikisource) for a user's legal question.
Return ONLY JSON: {"law_titles": [...], "keywords": [...]}
- law_titles: up to 3 Israeli laws likely to apply, in Hebrew, short title without year (e.g. "חוק העונשין", "חוק עבודת הנוער").
- keywords: 3 to 6 Hebrew legal terms, in basic form, as they would appear in the law text (e.g. for "דחף ובעט": "תקיפה", "הגנה עצמית", "אחריות פלילית")."""

_STOPWORDS = set(
    "של את על עם אם או גם כי מה מי זה זו זאת הוא היא הם הן אני אנחנו אתה את אתם לא כן יש אין "
    "היה היתה היו אבל רק כל עוד כבר מאוד לי לו לה להם אותי אותו אותה שלי שלו שלה האם איך למה".split()
)


def _fallback_plan(question: str) -> dict:
    words = [w for w in re.findall(r"[א-ת]{3,}", question) if w not in _STOPWORDS]
    seen, keywords = set(), []
    for w in sorted(words, key=len, reverse=True):
        if w not in seen:
            seen.add(w)
            keywords.append(w)
    return {"law_titles": [], "keywords": keywords[:6]}


@st.cache_data(ttl=DAY, show_spinner=False)
def _plan_cached(question: str, version: str) -> dict:
    raw = llm.chat_json(
        PLANNER_MODEL,
        [{"role": "system", "content": PLANNER_PROMPT}, {"role": "user", "content": question}],
        {
            "temperature": 0,
            "reasoning_effort": "low",
            "max_completion_tokens": 400,
            "response_format": {"type": "json_object"},
        },
    )
    data = json.loads(raw)
    titles = [str(t).strip() for t in data.get("law_titles", []) if str(t).strip()][:3]
    keywords = [str(k).strip() for k in data.get("keywords", []) if str(k).strip()][:6]
    if not keywords:
        raise ValueError("planner returned no keywords")
    return {"law_titles": titles, "keywords": keywords}


def plan_query(question: str) -> dict:
    try:
        return _plan_cached(question, PLANNER_VERSION)
    except Exception:
        return _fallback_plan(question)


# ---------------------------------------------------------------------------
# b) Verify law titles
# ---------------------------------------------------------------------------
def _short_title(title: str) -> str:
    # "חוק העונשין, התשל"ז-1977" -> "חוק העונשין"
    return re.split(r",\s*(?:ה?תש|\d{4})", title)[0].strip()


@st.cache_data(ttl=DAY, show_spinner=False)
def verify_titles(titles: tuple) -> list:
    wanted = [_short_title(t) for t in titles if t]
    if not wanted:
        return []
    data = _api_get({"action": "query", "titles": "|".join(wanted), "redirects": 1})
    q = data.get("query", {})
    mapping = {}
    for m in q.get("normalized", []) + q.get("redirects", []):
        mapping[m["from"]] = m["to"]
    existing = {p["title"] for p in q.get("pages", []) if not p.get("missing") and not p.get("invalid")}
    out = []
    for t in wanted:
        final = t
        while final in mapping and mapping[final] != final:
            final = mapping[final]
        if final in existing and final not in out:
            out.append(final)
    return out


# ---------------------------------------------------------------------------
# c) Search
# ---------------------------------------------------------------------------
def _is_law_title(title: str) -> bool:
    return title.startswith(LAW_PREFIXES) and "/" not in title


@st.cache_data(ttl=DAY, show_spinner=False)
def search_laws(keywords: tuple) -> list:
    if not keywords:
        return []
    queries = [
        " ".join(keywords),  # all terms (most relevant)
        " OR ".join(f'"{k}"' if " " in k else k for k in keywords),  # fallback: any term
    ]
    for q in queries:
        data = _api_get(
            {"action": "query", "list": "search", "srnamespace": 0, "srlimit": 10, "srsearch": q}
        )
        titles = [h["title"] for h in data.get("query", {}).get("search", []) if _is_law_title(h["title"])]
        if titles:
            return titles
    return []


# ---------------------------------------------------------------------------
# d) Fetch and split a law into sections
# ---------------------------------------------------------------------------
_SEC = "\x01"   # marks a section header: \x01SEC\x02num\x02title\x02anchor\x02label\x01
_BREAK = "\x03"  # chapter heading: ends the current section
_TEMPLATE = re.compile(r"\{\{([^{}]*)\}\}")
_NAMED = re.compile(r"^\s*[\wא-ת ]{1,20}=")


def _split_params(body: str):
    parts = body.split("|")
    name = parts[0].strip()
    positional, named = [], {}
    for p in parts[1:]:
        if _NAMED.match(p):
            k, v = p.split("=", 1)
            named[k.strip()] = v.strip()
        else:
            positional.append(p.strip())
    return name, positional, named


def _render_template(m: re.Match) -> str:
    name, pos, named = _split_params(m.group(1))
    if name in ("ח:סעיף", "ח:סעיף*"):
        num = pos[0] if pos else ""
        title = pos[1] if len(pos) > 1 else ""
        anchor_name = named.get("עוגן")
        if anchor_name:
            anchor, label = anchor_name, anchor_name
        elif num and not re.search(r"[\[\]]", num):
            anchor, label = f"סעיף {num}", f"סעיף {num}"
        else:
            anchor, label = "", (f"סעיף {num}" if num else "")
        return f"{_SEC}SEC\x02{num}\x02{title}\x02{anchor}\x02{label}{_SEC}"
    if name.startswith("ח:קטע"):
        return _BREAK
    if re.fullmatch(r"ח:ת+", name):
        labels = "".join(pos)
        return f"{labels} " if labels else ""
    if name in ("ח:פנימי", "ח:חיצוני"):
        if len(pos) > 1 and pos[1]:
            return pos[1]
        return pos[0].split("#")[0] if pos else ""
    if name == "ח:הערה":
        return " ".join(pos)
    return ""  # every other template (boxes, separators, metadata) is dropped


def _clean_text(text: str) -> str:
    text = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"'{2,}", "", text)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    lines = []
    for line in text.split("\n"):
        line = line.strip()
        if line.startswith(("{|", "|}", "|-")):
            continue
        line = line.lstrip("|!").strip()
        if line:
            lines.append(re.sub(r"[ \t]+", " ", line))
    return html.unescape("\n".join(lines)).strip()


def section_url(law_title: str, anchor: str) -> str:
    url = WIKI_BASE + quote(law_title.replace(" ", "_"))
    if anchor:
        url += "#" + quote(anchor.replace(" ", "_"))
    return url


def split_sections(law_title: str, wikitext: str) -> list:
    text = wikitext
    while True:
        new = _TEMPLATE.sub(_render_template, text)
        if new == text:
            break
        text = new
    sections = []
    pieces = re.split(f"({_SEC}SEC[^{_SEC}]*{_SEC})", text)
    for i in range(1, len(pieces), 2):
        _, num, title, anchor, label = pieces[i].strip(_SEC).split("\x02")
        body = pieces[i + 1].split(_BREAK)[0] if i + 1 < len(pieces) else ""
        sections.append(
            {
                "law_title": law_title,
                "section_number": _clean_text(num),
                "section_label": _clean_text(label),
                "section_title": _clean_text(title),
                "text": _clean_text(body),
                "url": section_url(law_title, anchor),
            }
        )
    return sections


@st.cache_data(ttl=7 * DAY, show_spinner=False, max_entries=60)
def fetch_law_sections(title: str) -> list:
    data = _api_get({"action": "parse", "page": title, "prop": "wikitext", "redirects": 1})
    parsed = data.get("parse", {})
    return split_sections(parsed.get("title", title), parsed.get("wikitext", ""))


# ---------------------------------------------------------------------------
# e) Score and select sections
# ---------------------------------------------------------------------------
_FINALS = str.maketrans("ךםןףץ", "כמנפצ")
_PREFIX_LETTERS = "והשבלמכ"


def _norm(text: str) -> str:
    text = re.sub("[֑-ׇ]", "", text).translate(_FINALS)
    return re.sub(r"[״\"׳'־\-]", " ", text)


def _stem(word: str) -> str:
    for suf in ("ות", "ים"):
        if word.endswith(suf) and len(word) - 2 >= 3:
            return word[:-2]
    if word[-1:] in ("ה", "ת") and len(word) - 1 >= 3:
        return word[:-1]
    return word


def _token_variants(text: str) -> set:
    out = set()
    for tok in re.findall(r"[א-ת0-9]+", _norm(text)):
        out.add(_stem(tok))
        rest = tok
        for _ in range(3):  # up to 3 prefix letters, e.g. "ושב..."
            if len(rest) > 3 and rest[0] in _PREFIX_LETTERS:
                rest = rest[1:]
                out.add(_stem(rest))
            else:
                break
    return out


def _keyword_stems(keyword: str) -> list:
    return [_stem(w) for w in re.findall(r"[א-ת0-9]+", _norm(keyword))]


def score_section(section: dict, keyword_stems: list):
    """Return (score, set of keyword indexes fully matched by this section)."""
    text_vars = _token_variants(section["text"])
    title_vars = _token_variants(section["section_title"])
    score, full = 0.0, set()
    for i, stems in enumerate(keyword_stems):
        if not stems:
            continue
        in_text = sum(s in text_vars or s in title_vars for s in stems) / len(stems)
        in_title = sum(s in title_vars for s in stems) / len(stems)
        if in_text == 1:
            full.add(i)
        score += (1.0 if in_text == 1 else in_text * 0.5) + in_title
    # mild preference for focused sections over very long ones (e.g. definitions)
    return score / (1 + len(section["text"]) / 4000), full


def _trim(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return cut + " …"


def select_sections(laws: list, keywords: list) -> list:
    keyword_stems = [_keyword_stems(k) for k in keywords]
    scored = []
    for law in laws:
        for sec in fetch_law_sections(law):
            if len(sec["text"]) < 20:  # repealed / empty
                continue
            s, full = score_section(sec, keyword_stems)
            if s >= 0.5:
                scored.append((s, full, sec))
    scored.sort(key=lambda x: x[0], reverse=True)

    # Round-robin: each keyword first gets its best fully-matching section,
    # so one keyword cannot crowd out the others; then fill by overall score.
    picked, used = [], set()
    for k in range(len(keyword_stems)):
        if len(picked) >= MAX_SECTIONS:
            break
        for idx, (_, full, _sec) in enumerate(scored):
            if idx not in used and k in full:
                used.add(idx)
                picked.append(idx)
                break
    for idx in range(len(scored)):
        if len(picked) >= MAX_SECTIONS:
            break
        if idx not in used:
            used.add(idx)
            picked.append(idx)
    picked.sort()  # present in score order

    chosen, total = [], 0
    for sec in (scored[i][2] for i in picked):
        remaining = TOTAL_CHARS - total
        if remaining < 150:
            break
        text = _trim(sec["text"], min(SECTION_CHARS, remaining))
        chosen.append({**sec, "text": text})
        total += len(text)
    for i, sec in enumerate(chosen, 1):
        sec["n"] = i
    return chosen


# ---------------------------------------------------------------------------
# Full pipeline
# ---------------------------------------------------------------------------
def find_laws(law_titles: list, keywords: list) -> list:
    """Steps b + c: verified titles first, then search results; at most 3 laws."""
    laws = []
    try:
        laws.extend(verify_titles(tuple(law_titles)))
    except Exception:
        pass
    try:
        for t in search_laws(tuple(keywords)):
            if t not in laws:
                laws.append(t)
    except Exception:
        pass
    return laws[:MAX_LAWS]


def retrieve(question: str) -> dict:
    """Return {"status": "ok"|"none"|"error", "sources": [...], "plan": {...}}. Never raises."""
    plan = plan_query(question)
    try:
        laws = find_laws(plan["law_titles"], plan["keywords"])
        if not laws:
            return {"status": "none", "sources": [], "plan": plan, "laws": []}
        sources = select_sections(laws, plan["keywords"])
        return {"status": "ok" if sources else "none", "sources": sources, "plan": plan, "laws": laws}
    except Exception:
        return {"status": "error", "sources": [], "plan": plan, "laws": []}


def format_sources_for_prompt(sources: list) -> str:
    if not sources:
        return "SOURCES: none found."
    lines = ["SOURCES:"]
    for s in sources:
        head = f"[{s['n']}] {s['law_title']}, {s['section_label']}"
        if s["section_title"]:
            head += f": {s['section_title']}"
        lines.append(f"{head}\n{s['text']}")
    return "\n\n".join(lines)
