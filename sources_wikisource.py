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
PLANNER_VERSION = "2.5d"

MAX_LAWS = 3
MAX_KEYWORDS = 8
MAX_PER_KEYWORD = 3
MAX_CANDIDATES = 20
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
PLANNER_PROMPT = """Plan a search in the Israeli law book for a legal question. Return ONLY JSON:
{"law_titles": [...], "keywords": [...], "people": [{"who": "...", "age_group": "adult|minor|unknown"}]}
- law_titles: up to 3 real Israeli laws likely to apply, Hebrew short title without year ("חוק העונשין", "חוק עבודת הנוער"). Omit any law you are not sure exists.
- keywords: up to 8 Hebrew terms as they appear IN THE LAW, never the story's own words. Name the legal concept first (דחף ובעט -> תקיפה; משך וזרק ילד -> תקיפה, הגנה על אדם אחר; עבודה של בן 15 -> העסקת נוער, שעות עבודה), then give each concept twice: noun and verb/participle.
  Good pairs: "תקיפה","תוקף" | "העסקה","מעסיק" | "הגנה עצמית","מתגונן" | "אחריות פלילית","אחראי".
- people: everyone the story mentions. Parent, teacher, counselor, employer or any grown-up = "adult"; child, pupil, youth, teenager = "minor"; "unknown" only if the story gives no hint."""

AGE_GROUPS = ("adult", "minor", "unknown")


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
    return {"law_titles": [], "keywords": keywords[:MAX_KEYWORDS], "people": []}


def _parse_people(raw_people) -> list:
    people = []
    for p in raw_people if isinstance(raw_people, list) else []:
        if isinstance(p, dict):
            who = str(p.get("who", "")).strip()
            age = str(p.get("age_group", "")).strip().lower()
        else:
            who, age = str(p).strip(), ""
        if not who:
            continue
        people.append({"who": who, "age_group": age if age in AGE_GROUPS else "unknown"})
    return people[:8]


@st.cache_data(ttl=DAY, show_spinner=False)
def _plan_cached(question: str, version: str) -> dict:
    raw = llm.chat_json(
        PLANNER_MODEL,
        [{"role": "system", "content": PLANNER_PROMPT}, {"role": "user", "content": question}],
        {
            "temperature": 0,
            "reasoning_effort": "low",
            "max_completion_tokens": 1500,
            "response_format": {"type": "json_object"},
        },
    )
    data = json.loads(raw)
    titles = [str(t).strip() for t in data.get("law_titles", []) if str(t).strip()][:3]
    keywords, seen = [], set()
    for k in data.get("keywords", []):
        k = str(k).strip()
        if k and k.lower() not in seen:
            seen.add(k.lower())
            keywords.append(k)
    keywords = keywords[:MAX_KEYWORDS]
    if not keywords:
        raise ValueError("planner returned no keywords")
    return {"law_titles": titles, "keywords": keywords, "people": _parse_people(data.get("people"))}


LAST_PLAN_ERROR = None  # set when the planner failed, so a test run can see why


def plan_query(question: str) -> dict:
    global LAST_PLAN_ERROR
    try:
        plan = _plan_cached(question, PLANNER_VERSION)
        LAST_PLAN_ERROR = None
        return plan
    except Exception as e:
        LAST_PLAN_ERROR = f"{type(e).__name__}: {e}"
        return _fallback_plan(question)


def format_people_for_prompt(people: list) -> str:
    if not people:
        return "PEOPLE: not identified."
    lines = ["PEOPLE (age_group comes from the story; only \"minor\" or \"unknown\" may be treated as possibly under 12):"]
    for p in people:
        lines.append(f"- {p['who']}: {p['age_group']}")
    return "\n".join(lines)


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
        " ".join(keywords[:4]),  # first terms together (most relevant)
        " OR ".join(f'"{k}"' if " " in k else k for k in keywords),  # fallback: any term
    ]
    for i, q in enumerate(queries):
        data = _api_get(
            {"action": "query", "list": "search", "srnamespace": 0, "srlimit": 10, "srsearch": q}
        )
        titles = [h["title"] for h in data.get("query", {}).get("search", []) if _is_law_title(h["title"])]
        if i:
            # The "any term" fallback matches almost anything, so keep main laws only:
            # a stray regulation (aviation, ports…) must not become one of our 3 laws.
            titles = [t for t in titles if not t.startswith("תקנות")]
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


def score_section(section: dict, keyword_stems: list) -> list:
    """Return one score per keyword for this section."""
    text_vars = _token_variants(section["text"])
    title_vars = _token_variants(section["section_title"])
    # mild preference for focused sections over very long ones (e.g. definitions)
    length_penalty = 1 + len(section["text"]) / 4000
    scores = []
    for stems in keyword_stems:
        if not stems:
            scores.append(0.0)
            continue
        in_text = sum(s in text_vars or s in title_vars for s in stems) / len(stems)
        in_title = sum(s in title_vars for s in stems) / len(stems)
        base = (1.0 if in_text == 1 else in_text * 0.5) + in_title
        scores.append(base / length_penalty)
    return scores


def _trim(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return cut + " …"


def _is_regulation(law_title: str) -> bool:
    return law_title.startswith("תקנות")


def collect_candidates(laws: list, keywords: list) -> list:
    """Up to MAX_CANDIDATES sections: at most 3 per keyword, best first,
    a main law before its regulations."""
    keyword_stems = [_keyword_stems(k) for k in keywords]
    scored = []
    for law in laws:
        for sec in fetch_law_sections(law):
            if len(sec["text"]) < 20 or not sec["section_label"]:  # repealed / empty / unlabelled
                continue
            scores = score_section(sec, keyword_stems)
            if max(scores, default=0.0) > 0:
                scored.append((sec, scores, sum(scores)))

    picked, seen = [], set()

    def take(entry):
        key = (entry[0]["law_title"], entry[0]["section_label"])
        if key in seen:
            return False
        seen.add(key)
        picked.append(entry)
        return True

    # Round-robin over keywords, so one keyword cannot crowd out the others.
    for k in range(len(keyword_stems)):
        ranked = sorted((e for e in scored if e[1][k] >= 0.5), key=lambda e: e[1][k], reverse=True)
        taken = 0
        for entry in ranked:
            if taken >= MAX_PER_KEYWORD or len(picked) >= MAX_CANDIDATES:
                break
            if take(entry):
                taken += 1
    # Fill any remaining room with the best overall sections.
    for entry in sorted(scored, key=lambda e: e[2], reverse=True):
        if len(picked) >= MAX_CANDIDATES:
            break
        take(entry)

    picked.sort(key=lambda e: (_is_regulation(e[0]["law_title"]), -e[2]))
    return [{**sec, "_score": total} for sec, _scores, total in picked]


# ---------------------------------------------------------------------------
# f) Rerank the candidates with the small model (titles only, no section text)
# ---------------------------------------------------------------------------
RERANK_PROMPT = """You rank sections of Israeli law by how relevant they are to a user's legal question.
You get the question and a numbered list of candidate sections, as "id: law title — section number: section title".
Pick the %d most relevant ids, most relevant first.
- Prefer the general section that defines the offence, the right or the rule the question is about, over procedural, administrative or penalty-only sections.
- A section about a special kind of victim or offender (שוטר, סוהר, עובד ציבור, זקן, חסר ישע) is relevant ONLY if the question really involves such a person. Otherwise pick the plain version of the offence.
- A defence or exemption the question raises (e.g. הגנה עצמית) is highly relevant; keep it.
Return ONLY JSON: {"ids": [3, 7, 1, ...]} with ids from the list.""" % MAX_SECTIONS


def candidate_label(sec: dict) -> str:
    label = f"{sec['law_title']} — {sec['section_label']}"
    if sec["section_title"]:
        label += f": {sec['section_title']}"
    return label


@st.cache_data(ttl=DAY, show_spinner=False)
def _rerank_cached(question: str, labels: tuple, version: str) -> list:
    listing = "\n".join(f"{i}: {lab}" for i, lab in enumerate(labels, 1))
    raw = llm.chat_json(
        PLANNER_MODEL,
        [
            {"role": "system", "content": RERANK_PROMPT},
            {"role": "user", "content": f"question: {question}\n\ncandidates:\n{listing}"},
        ],
        {
            "temperature": 0,
            "reasoning_effort": "low",
            "max_completion_tokens": 1200,
            "response_format": {"type": "json_object"},
        },
    )
    data = json.loads(raw)
    ids, seen = [], set()
    for v in data.get("ids", []):
        try:
            i = int(v)
        except (TypeError, ValueError):
            continue
        if 1 <= i <= len(labels) and i not in seen:
            seen.add(i)
            ids.append(i)
    if not ids:
        raise ValueError("reranker returned no ids")
    return ids[:MAX_SECTIONS]


def rerank_candidates(question: str, candidates: list) -> list:
    """Return the chosen sections, most relevant first. Falls back to the score order."""
    if len(candidates) <= MAX_SECTIONS:
        return candidates
    try:
        ids = _rerank_cached(question, tuple(candidate_label(c) for c in candidates), PLANNER_VERSION)
        return [candidates[i - 1] for i in ids]
    except Exception:
        return sorted(candidates, key=lambda c: c["_score"], reverse=True)[:MAX_SECTIONS]


def budget_sections(sections: list) -> list:
    """Apply the per-section and total character limits and number the sources."""
    chosen, total = [], 0
    for sec in sections[:MAX_SECTIONS]:
        remaining = TOTAL_CHARS - total
        if remaining < 150:
            break
        text = _trim(sec["text"], min(SECTION_CHARS, remaining))
        clean = {k: v for k, v in sec.items() if k != "_score"}
        chosen.append({**clean, "text": text})
        total += len(text)
    for i, sec in enumerate(chosen, 1):
        sec["n"] = i
    return chosen


def select_sections(question: str, laws: list, keywords: list) -> list:
    candidates = collect_candidates(laws, keywords)
    if not candidates:
        return []
    return budget_sections(rerank_candidates(question, candidates))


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
        sources = select_sections(question, laws, plan["keywords"])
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
