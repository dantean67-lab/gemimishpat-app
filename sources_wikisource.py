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
import time
from urllib.parse import quote

import requests
import streamlit as st

import config_texts as T
import llm
import postprocess as P

API = "https://he.wikisource.org/w/api.php"
WIKI_BASE = "https://he.wikisource.org/wiki/"
USER_AGENT = (
    "GemiMishpat/0.1 (https://gemimishpat.streamlit.app; "
    "https://github.com/dantean67-lab/gemimishpat-app)"
)
TIMEOUT = 15
PLANNER_MODEL = "openai/gpt-oss-20b"
PLANNER_VERSION = "3.6.1"
STORY_MODEL = "qwen/qwen3.8-27b"  # a quota of its own, shared only with the faithfulness check
SPLIT_VERSION = "3.0"  # bump when split_sections changes, so cached laws are split again

MAX_LAWS = 3
MAX_KEYWORDS = 8
MAX_PER_KEYWORD = 3
MAX_CANDIDATES = 20
MAX_SUB_QUESTIONS = 5
SMALL_LAW_SECTIONS = 80    # a law up to this size offers all its section titles to the reranker
MAX_RERANK_TITLES = 120
MAX_RERANK_TOKENS = 2900   # whole rerank prompt; the Groq free tier is ~8,000 tokens a minute
MAX_TITLE_CHARS = 70
MAX_SECTIONS = 8
MAX_PER_LAW = 6
MAX_SENT = 6  # sections that the answer model gets; with more, its reply was cut off
SECTION_CHARS = 1000
TOTAL_CHARS = 5000
LAW_PREFIXES = ("חוק", "פקודת", "תקנות")

DAY = 24 * 60 * 60

# One Wikisource request at a time across all users of this server.
_HTTP_LOCK = threading.Lock()


def _api_get(params: dict) -> dict:
    """One Wikisource call, tried once more after a passing network or server error."""
    try:
        return _api_get_once(params)
    except (requests.RequestException, ValueError):
        time.sleep(1)
        return _api_get_once(params)


def _api_get_once(params: dict) -> dict:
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
{"law_titles": [...], "keywords": [...], "sub_questions": [...], "search_words": [...], "topic": "employment|other", "people": [{"who": "...", "age_group": "adult|minor|unknown"}]}
- law_titles: up to 3 real Israeli laws likely to apply, Hebrew short title without year ("חוק העונשין", "חוק עבודת הנוער"). Omit any law you are not sure exists. Common areas: buying a product or service -> חוק הגנת הצרכן, חוק המכר; renting a home -> חוק השכירות והשאילה; wages -> חוק הגנת השכר, חוק שכר מינימום; insult or rumours -> חוק איסור לשון הרע; photos and privacy -> חוק הגנת הפרטיות; school -> חוק זכויות התלמיד.
- keywords: up to 8 Hebrew terms as they appear IN THE LAW, never the story's own words. Name the legal concept first (דחף ובעט -> תקיפה; משך וזרק ילד -> תקיפה, הגנה על אדם אחר; עבודה של בן 15 -> העסקת נוער, שעות עבודה), then give each concept twice: noun and verb/participle.
  Good pairs: "תקיפה","תוקף" | "העסקה","מעסיק" | "הגנה עצמית","מתגונן" | "אחריות פלילית","אחראי" | "אי־התאמה","ממכר" | "ביטול עסקה","מכר מרחוק". These show the format: use only concepts this question is about.
- sub_questions: 2 to 5 short Hebrew phrases, each one concrete practical question a person in this situation needs the LAW to answer. When a minor works, always these five: "גיל עבודה מותר", "שעות עבודה ביום ובשבוע", "עבודה בלילה", "הפסקות ומנוחה", "תשלום שכר לנוער וגובה השכר" (for vacation work the first is "גיל עבודה מותר בחופשה"). For a fight: "מה נחשב תקיפה", "מתי מותר להגן על אדם אחר בכוח", "מאיזה גיל יש אחריות פלילית". For a purchase that went wrong: "מתי מוצר נחשב לא תקין (אי־התאמה)", "ביטול העסקה ועד מתי", "מה המוכר צריך להחזיר". One topic per phrase, no names, no duplicates.
- search_words: 2 or 3 everyday Hebrew words naming the topic, for a rights-website search ("עבודת נוער", "חופשת קיץ").
- topic: "employment" if the question is about work, wages or an employer; otherwise "other".
- people: everyone the story mentions, each "who" in the user's own words, never a new verb, and nobody the story does not mention (the list may be empty). Parent, teacher, counselor, employer or any grown-up = "adult"; child, pupil, youth, teenager = "minor"; "unknown" only if the story gives no hint."""

# A second, small request. In one request with the search plan, the extra questions made the
# planner return 2 keywords instead of 8, and a whole law was not found.
STORY_PROMPT = """Read a legal question in Hebrew and return ONLY JSON about the story:
{"people": [{"who": "...", "did": "...", "harmed": "...", "ordinary": "..."}], "key_unknowns": ["..."]}
- people: everyone in the story, "who" in the user's own words ("הילדה", "האבא של הילדה"). [] if nobody is described.
  did: if this person used force, threatened or damaged something: what they did, in the user's own verbs, as a clause without the name ("דחף אותה ובעט בה"). Otherwise "".
  harmed: if someone did such a thing TO this person: what was done to them, in the user's own verbs, impersonal plural ("דחפו אותה ובעטו בה"). Otherwise "".
  ordinary: an everyday act of theirs that set things off and is neither force nor damage ("נתנה לחברה לעקוף בתור"). Otherwise "".
- key_unknowns: 1 to 3 facts the user did NOT write and on which the legal outcome turns, most important first. Short Hebrew phrases that start with "אם" or "כמה" and address the user in the plural. For an online purchase: "אם המוכר הוא עסק ישראלי", "כמה ימים עברו מאז שקיבלתם את המוצר". For a fight: "אם הדחיפות עוד נמשכו כשהאב התערב". Leave out whatever the question already says in any words (summer vacation, an age), far-fetched guesses, and actions the user can still take (cancel, notify, complain)."""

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
    return {"law_titles": [], "keywords": keywords[:MAX_KEYWORDS], "people": [],
            "sub_questions": [], "search_words": keywords[:2], "key_unknowns": [], "topic": "other"}


def _unique_strings(raw, limit: int, max_chars: int = 80) -> list:
    out = []
    for v in raw if isinstance(raw, list) else []:
        v = re.sub(r"\s+", " ", v).strip(" ?.") if isinstance(v, str) else ""
        if v and re.search(r"[א-ת]", v) and len(v) <= max_chars and v not in out:
            out.append(v)
    return out[:limit]


def _parse_people(raw_people) -> list:
    people = []
    for p in raw_people if isinstance(raw_people, list) else []:
        if isinstance(p, dict):
            who = str(p.get("who", "")).strip()
            age = str(p.get("age_group", "")).strip().lower()
            harmed, did, ordinary = p.get("harmed"), p.get("did"), p.get("ordinary")
        else:
            who, age, harmed, did, ordinary = str(p).strip(), "", "", "", ""
        if not who:
            continue
        person = {"who": who, "age_group": age if age in AGE_GROUPS else "unknown"}
        for key, clause in (("did", did), ("harmed", harmed), ("ordinary", ordinary)):
            clause = clause.strip(" .") if isinstance(clause, str) else ""
            if re.search(r"[א-ת]{2}", clause) and len(clause) <= 80:
                person[key] = clause
        people.append(person)
    return people[:8]


@st.cache_data(ttl=DAY, show_spinner=False)
def _plan_cached(question: str, version: str) -> dict:
    return llm.retry_once(lambda: _ask_planner(question))


def _ask_planner(question: str) -> dict:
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
    return {
        "law_titles": titles,
        "keywords": keywords,
        "people": _parse_people(data.get("people")),
        "sub_questions": _unique_strings(data.get("sub_questions"), MAX_SUB_QUESTIONS),
        "search_words": _unique_strings(data.get("search_words"), 3, 30) or keywords[:2],
        "topic": "employment" if data.get("topic") == "employment" else "other",
    }


@st.cache_data(ttl=DAY, show_spinner=False)
def _story_cached(question: str, version: str) -> dict:
    raw = llm.chat_json(
        STORY_MODEL,
        [{"role": "system", "content": STORY_PROMPT}, {"role": "user", "content": question}],
        {"temperature": 0, "max_completion_tokens": 600, "response_format": {"type": "json_object"}},
        timeout=20,
    )
    data = json.loads(raw)
    return {"people": _parse_people(data.get("people")), "key_unknowns": _unique_strings(data.get("key_unknowns"), 3, 90)}


def add_story(plan: dict, question: str) -> dict:
    """Add who did what to whom, and the key unknowns. The answer is only a little poorer
    without them, so a failure here changes nothing else."""
    try:
        story = _story_cached(question, PLANNER_VERSION)
    except Exception:
        return {**plan, "key_unknowns": []}
    people = [dict(p) for p in plan["people"]]
    for told in story["people"]:
        same = [p for p in people if P.bare_name(p["who"]) == P.bare_name(told["who"])]
        if len(same) == 1:
            same[0].update({k: told[k] for k in ("did", "harmed", "ordinary") if told.get(k)})
    people = P.infer_harmed([P.check_harmed(p, question) for p in people])
    return {**plan, "people": people, "key_unknowns": story["key_unknowns"]}


LAST_PLAN_ERROR = None  # set when the planner failed, so a test run can see why


def plan_query(question: str) -> dict:
    global LAST_PLAN_ERROR
    try:
        plan = _plan_cached(question, PLANNER_VERSION)
        plan = {
            **plan,
            "people": [
                {**p, "who": P.own_words_label(p["who"], question)}
                for p in plan["people"] if P.is_mentioned(p["who"], question)
            ],
            "sub_questions": list(dict.fromkeys(P.own_words_text(s, question) for s in plan["sub_questions"])),
        }
        LAST_PLAN_ERROR = None
        return add_story(plan, question)
    except Exception as e:
        LAST_PLAN_ERROR = f"{type(e).__name__}: {e}"
        return _fallback_plan(question)


def format_people_for_prompt(people: list) -> str:
    if not people:
        return "PEOPLE: not identified."
    lines = ["PEOPLE (age_group comes from the story; only \"minor\" or \"unknown\" may be treated as possibly under 12):"]
    for p in people:
        lines.append(f"- {p['who']}: {p['age_group']}" + "".join(
            f"; {key.upper()}: {p[key]}" for key in ("did", "harmed") if p.get(key)))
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
_BREAK = "\x03"  # chapter heading: ends the current section; \x03<level>\x02<title>\x03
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
        kind = "item" if name.endswith("*") else "section"
        return f"{_SEC}SEC\x02{num}\x02{title}\x02{anchor}\x02{label}\x02{kind}{_SEC}"
    if name.startswith("ח:קטע"):
        heading = (pos[1] if len(pos) > 1 and pos[1] else pos[0] if pos else "")
        return f"{_BREAK}{name[len('ח:קטע'):] or 0}\x02{heading}{_BREAK}"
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


def _update_chapter(path: dict, tail: list) -> None:
    """Follow the headings after a section: path maps heading level (1-3) to its title.
    A new heading closes every deeper one. Level 4 is only used for notes."""
    for part in tail:
        level, sep, title = part.partition("\x02")
        if not sep or level not in ("1", "2", "3"):
            continue
        for deeper in [k for k in path if k >= level]:
            del path[deeper]
        path[level] = _clean_text(title)


def split_sections(law_title: str, wikitext: str) -> list:
    text = wikitext
    while True:
        new = _TEMPLATE.sub(_render_template, text)
        if new == text:
            break
        text = new
    sections = []
    pieces = re.split(f"({_SEC}SEC[^{_SEC}]*{_SEC})", text)
    path = {}
    _update_chapter(path, pieces[0].split(_BREAK))
    for i in range(1, len(pieces), 2):
        _, num, title, anchor, label, kind = pieces[i].strip(_SEC).split("\x02")
        chapter = tuple(path[k] for k in sorted(path))
        body, *tail = pieces[i + 1].split(_BREAK)
        _update_chapter(path, tail)
        sections.append(
            {
                "law_title": law_title,
                "section_number": _clean_text(num),
                "section_label": _clean_text(label),
                "section_title": _clean_text(title),
                "text": _clean_text(body),
                "url": section_url(law_title, anchor),
                "chapter": chapter,
                "is_item": kind == "item",
                "order": len(sections),
            }
        )
    return sections


@st.cache_data(ttl=7 * DAY, show_spinner=False, max_entries=60)
def _fetch_law_sections(title: str, version: str) -> list:
    data = _api_get({"action": "parse", "page": title, "prop": "wikitext", "redirects": 1})
    parsed = data.get("parse", {})
    return split_sections(parsed.get("title", title), parsed.get("wikitext", ""))


def fetch_law_sections(title: str) -> list:
    return _fetch_law_sections(title, SPLIT_VERSION)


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


def _blocks(text: str) -> list:
    """Split a section into its top-level sub-sections, (א), (ב)… Lines before the first
    one, and the numbered items under each, stay with the block they belong to."""
    out = []
    for line in text.split("\n"):
        if re.match(r"\([א-ת]{1,2}\d*\)", line) or not out:
            out.append(line)
        else:
            out[-1] += "\n" + line
    return out


MAX_RULE_CHARS = 200


def focus_text(text: str, limit: int, about: str) -> str:
    """Shorten a long section to the sub-sections closest to the question. Cutting off the
    tail would often lose the rule itself: a right to cancel can be sub-section (ג)."""
    blocks = _blocks(text)
    if len(text) <= limit or len(blocks) == 1:
        return _trim(text, limit)
    wanted = _token_variants(about)

    def score(i):
        block = blocks[i]
        hits = len(wanted & _token_variants(block))
        grants = bool(re.search(r"(?<![א-ת])(?:רשאי|זכאי|מותר|לא יועסק|יחזיר)", block))
        return (hits + 4 * grants) / (1 + len(block) / 1500)

    kept, room = {}, limit
    if len(blocks[0]) <= min(MAX_RULE_CHARS, limit // 2):  # a short (א) is the rule that the rest build on
        kept[0] = blocks[0]
        room -= len(blocks[0]) + 3
    for i in sorted(set(range(len(blocks))) - set(kept), key=score, reverse=True):
        if room < 120:
            break
        kept[i] = _trim(blocks[i], room)
        room -= len(kept[i]) + 3
    out, last = [], -1
    for i in sorted(kept):
        if i != last + 1:
            out.append("…")
        out.append(kept[i])
        last = i
    return "\n".join(out + (["…"] if last < len(blocks) - 1 else []))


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
# f) Widen the candidates with the neighbouring sections of the same law
# ---------------------------------------------------------------------------
def _usable(sec: dict) -> bool:
    """A real, titled, unrepealed section (not a schedule item)."""
    return bool(
        not sec["is_item"] and sec["section_label"] and sec["section_title"] and len(sec["text"]) >= 20
    )


def _key(sec: dict) -> tuple:
    return sec["law_title"], sec["section_label"]


# Titles about running or enforcing the law, which rarely answer a person's question.
_ADMIN_TITLE = re.compile(
    r"עיצום|קנס|ערעור|אציל|לאצול|דיווח|תחילה|תחילת|שמירת|הודעת|הממונה|טיעון|ריבית|עונשין|ביצוע ותקנות|ערבון|עירבון"
    r"|מחמירות|נהלים|תקנות|ראיה|ראיות|מכס|פרסום|התחייבות|ועדה|ועדות|אגרות|צו "
)


# Titles of sections that never answer a person's question: a bare "ביטול" repeals an old law.
_BOILERPLATE = re.compile(r"ביטול|תחילה|תחילת תוקף|תחולה|פרסום|הגדרות|פירוש|פירושים|שמירת דינים|דין המדינה|ביצוע ותקנות")


def expand_candidates(candidates: list, about: str = "", laws: tuple = ()) -> list:
    """Add the other sections of each candidate's chapter, or of the whole law if it is
    small. A small law among `laws` is added even when no keyword matched it. The keyword candidates come first; the groups then take turns, so that one long
    chapter cannot use up the room. Inside a group, titles that share words with `about` (the
    sub-questions and keywords) come first and administrative ones last.
    At most MAX_RERANK_TITLES in total."""
    groups = {}
    for cand in candidates:
        law = cand["law_title"]
        sections = [s for s in fetch_law_sections(law) if _usable(s)]
        if len(sections) <= SMALL_LAW_SECTIONS:
            groups.setdefault((law, None), sections)
        elif cand["chapter"]:
            groups.setdefault(
                (law, cand["chapter"]), [s for s in sections if s["chapter"] == cand["chapter"]]
            )
    for law in laws:
        if not any(name == law for name, _ in groups):
            sections = [s for s in fetch_law_sections(law) if _usable(s)]
            if len(sections) <= SMALL_LAW_SECTIONS:
                groups[(law, None)] = sections
    out = list(candidates)
    seen = {_key(c) for c in candidates}
    wanted = _token_variants(about)

    def rank(sec):
        admin = bool(_ADMIN_TITLE.search(sec["section_title"]))
        return admin, -len(wanted & _token_variants(sec["section_title"])), sec["order"]

    queues = [sorted((s for s in g if _key(s) not in seen), key=rank) for g in groups.values()]
    while any(queues) and len(out) < MAX_RERANK_TITLES:
        for q in queues:
            while q and _key(q[0]) in seen:
                q.pop(0)
            if q and len(out) < MAX_RERANK_TITLES:
                seen.add(_key(q[0]))
                out.append({**q.pop(0), "_score": 0.0})
    return out[:MAX_RERANK_TITLES]


# ---------------------------------------------------------------------------
# g) Rerank the candidates with the small model (titles only, no section text)
# ---------------------------------------------------------------------------
RERANK_PROMPT = f"""You find the sections of Israeli law that answer a user's legal question.
You get the question, numbered sub_questions, and candidate sections grouped by law, as "id | title". An id is the law's letter and the section number, e.g. A15א.
For EACH sub_question list the 1 to 3 ids that answer it, best first, from any of the laws: the rule itself, an exception made for this very situation (e.g. "עבודה בחופשת לימודים" for summer work), and what follows from the rule (the right to cancel AND what is returned after it). If no title fits, give []. In "also" put up to 2 more ids that matter to the question, such as the section that defines the offence (e.g. "תקיפה – מהי") or a defence it raises.
- Prefer the section that defines the offence, the right or the rule, over procedural, administrative or penalty-only sections.
- A section about a special kind of victim or offender (שוטר, סוהר, עובד ציבור, זקן, חסר ישע) or a special place (בית מגורים, משק חקלאי) or kind of deal (תיירות, יחידות נופש, שירותי רפואה) is relevant ONLY if the question is about one. Otherwise pick the plain version.
- Titles are terse legal wording; words in brackets after a title explain it.
Return ONLY JSON: {{"answers": {{"1": ["A15א", "B82"], "2": []}}, "also": ["A3"]}}, with ids copied exactly from the list."""


def _estimate_tokens(text: str) -> int:
    """Upper estimate for the gpt-oss tokenizer: Hebrew runs at ~2.2 characters per token."""
    hebrew = len(re.findall(r"[֐-׿]", text))
    return int(hebrew / 2 + (len(text) - hebrew) / 2.5) + 1


def rerank_message(question: str, candidates: list, sub_questions: list) -> tuple:
    """Return (user message, {id: candidate}). An id is a law letter plus the section
    number: with plain list positions, the small model answers with section numbers anyway.
    Candidates that do not fit in MAX_RERANK_TOKENS are left out, last ones first."""
    subs = "\n".join(f"{i}. {q}" for i, q in enumerate(sub_questions, 1)) or "(none)"
    head = f"question: {question}\n\nsub_questions:\n{subs}\n\ncandidates:"
    budget = MAX_RERANK_TOKENS - _estimate_tokens(RERANK_PROMPT) - _estimate_tokens(head)
    kept, laws = [], set()
    for cand in candidates:
        # a bare number tells the reranker nothing, and boilerplate misleads it
        if not cand["section_title"] or _BOILERPLATE.fullmatch(cand["section_title"]):
            continue
        cost = _estimate_tokens(_candidate_line("A", cand)) + 1
        if cand["law_title"] not in laws:
            cost += _estimate_tokens(cand["law_title"]) + 2
        if cost > budget:
            break
        budget -= cost
        laws.add(cand["law_title"])
        kept.append(cand)
    lines, by_id = [], {}
    for letter, law in zip("ABCDEFGHIJ", dict.fromkeys(c["law_title"] for c in kept)):
        lines.append(f"# {letter} = {law}")
        # Book order, so that a rule and its exception stand next to each other.
        for cand in sorted((c for c in kept if c["law_title"] == law), key=lambda c: c["order"]):
            line = _candidate_line(letter, cand)
            by_id[line.split(" | ")[0]] = cand
            lines.append(line)
    return head + "\n" + "\n".join(lines), by_id


# Plain words for titles that do not say what the section is about.
TITLE_HINTS = {
    "קטינות": "גיל אחריות פלילית",
    "יום עבודה ושבוע עבודה": "שעות עבודה מותרות",
    "עבודה בחופשת לימודים": "גיל עבודה בחופש",
    "עסקת מכר מרחוק": "קנייה באינטרנט או בטלפון: זכות ביטול ועד מתי",
    "תוצאות ביטול עסקה": "מה המוכר מחזיר, גם בשל פגם",
    "אי־התאמה": "מוצר לא תקין, פגום או שונה מהמוזמן",
    "הודעה על אי־התאמה": "להודיע למוכר על הפגם",
    "ניכוי מהמחיר": "הפחתת מחיר בשל פגם",
    "זוטי דברים": "מעשה קל ערך",
    "הגנה עצמית": "גם הגנה על אדם אחר",
    "צורך": "סכנה שאינה תקיפה",
    "תקיפה – מהי": "מה נחשב תקיפה",
    "הפסקות": "הפסקות ומנוחה ביום העבודה",
    "איסור עבודת לילה": "עבודה בלילה",
    "תשלום שכר עבודה": "שכר לנוער שעבד",
    "מניעת רעש": "רעש חזק, הפרת שקט, שכנים",
    "מניעת ריח": "ריח חזק או עשן",
}

_QUESTION_WORDS = _STOPWORDS | set("מתי מותר עד גם מאיזה איזה צריך נחשב מגיע".split())
MIN_ANCHOR_MATCH = 0.6


def anchor_sections(ranked: list, listed: list, sub_questions: list) -> list:
    """Make sure that the section whose plain-language title answers a sub-question is
    among the choices. The reranker leaves out a different one on each run, even at
    temperature 0. Only titles in TITLE_HINTS count: their words are chosen to match the
    questions. Whether such a section fits the facts is still decided by the check.
    "anchor" lists the sub-questions of which a section is the main one, and only a section
    found here is. The reranker's first choice is not: it is a guess, and protecting it from
    the check let rental-law sections answer a question about noisy neighbours."""
    ranked = [{**s, "answers": list(s.get("answers", [])), "anchor": []} for s in ranked]
    hinted = [
        (s, _token_variants(f"{s['section_title']} {TITLE_HINTS[s['section_title']]}"))
        for s in listed if s["section_title"] in TITLE_HINTS
    ]
    first = []
    for i, question in enumerate(sub_questions, 1):
        words = [_token_variants(w) for w in re.findall(r"[א-ת]{2,}", _norm(question))
                 if w.translate(_FINALS) not in {x.translate(_FINALS) for x in _QUESTION_WORDS}]
        if not words or not hinted:
            continue
        scores = [sum(bool(w & title) for w in words) / len(words) for _, title in hinted]
        best = max(scores)
        if best < MIN_ANCHOR_MATCH or scores.count(best) > 1:
            continue
        sec = hinted[scores.index(best)][0]
        known = next((s for s in first + ranked if _key(s) == _key(sec)), None)
        if known is None:
            known = {**sec, "answers": [], "anchor": []}
        else:
            ranked = [s for s in ranked if s is not known]
        if i not in known["answers"]:
            known["answers"].append(i)
        known["anchor"].append(i)
        if known not in first:
            first.append(known)
    return first + ranked


def _candidate_line(letter: str, sec: dict) -> str:
    number = re.sub(r"^סעיף\s+", "", sec["section_label"]).replace(" ", "_")
    hint = TITLE_HINTS.get(sec["section_title"])
    return f"{letter}{number} | {_trim(sec['section_title'], MAX_TITLE_CHARS)}" + (f" ({hint})" if hint else "")


def parse_ranking(raw: str, ids: tuple, n_subs: int) -> list:
    """Return [(id, [sub-question numbers])], best first, known ids only: the first choice
    for every sub-question, then the second choices, and so on; "also" comes last."""
    data = json.loads(raw)
    by_question = data.get("answers") if isinstance(data.get("answers"), dict) else {}
    lists = {}
    for i in range(1, n_subs + 1):
        value = by_question.get(str(i))
        lists[i] = [str(v).strip() for v in value if str(v).strip() in ids][:3] if isinstance(value, list) else []
    also = data.get("also") if isinstance(data.get("also"), list) else []
    ranked = {}
    for place in range(3):
        for i, found in lists.items():
            if place < len(found):
                answers = ranked.setdefault(found[place], [])
                if i not in answers:
                    answers.append(i)
    for v in also[:2]:
        if str(v).strip() in ids:
            ranked.setdefault(str(v).strip(), [])
    if not ranked:
        raise ValueError("reranker returned no known ids")
    return list(ranked.items())


@st.cache_data(ttl=DAY, show_spinner=False)
def _rerank_cached(message: str, ids: tuple, n_subs: int, version: str) -> list:
    def ask():
        raw = llm.chat_json(
            PLANNER_MODEL,
            [{"role": "system", "content": RERANK_PROMPT}, {"role": "user", "content": message}],
            {
                "temperature": 0,
                "reasoning_effort": "low",
                "max_completion_tokens": 2000,
                "response_format": {"type": "json_object"},
            },
        )
        return parse_ranking(raw, ids, n_subs)

    return llm.retry_once(ask)  # the keyword fallback is much weaker, so a retry is worth the wait


def choose_sections(ranked: list, n_subs: int) -> list:
    """Apply the caps to sections ranked best first. The first section that answers each
    sub-question is kept before the rest, so a cap never drops the only answer to one.
    The rest follow in rank order."""
    chosen, per_law = set(), {}

    def take(i):
        law = ranked[i]["law_title"]
        if i in chosen or len(chosen) >= MAX_SECTIONS or per_law.get(law, 0) >= MAX_PER_LAW:
            return
        chosen.add(i)
        per_law[law] = per_law.get(law, 0) + 1

    for sub in range(1, n_subs + 1):
        if any(sub in ranked[i].get("answers", []) for i in chosen):
            continue
        for i, sec in enumerate(ranked):
            if sub in sec.get("answers", []):
                take(i)
                break
    for i in range(len(ranked)):
        take(i)
    return [ranked[i] for i in sorted(chosen)]


MAX_ADDED = 3


_REFERENCE_LIST = re.compile(r"סעי(?:ף|פים)\s+((?:\d+[א-ת]{0,3}\d*(?:\([^()\s]{1,3}\))*(?:,\s*|\s+או\s+|\s+ו[־-]?\s*)?)+)")


def referenced_numbers(text: str) -> list:
    """Section numbers of the same law that a section relies on: "לפי סעיפים 14א(ג) או 14ג(ג)"."""
    found = []
    for m in _REFERENCE_LIST.finditer(text):
        if re.match(r"\s*(?:ל|של |ב)(?:חוק|פקודת)", text[m.end():]):
            continue  # a section of another law
        found += re.findall(r"\d+[א-ת]{0,3}\d*", re.sub(r"\([^()]*\)", "", m[1]))
    return list(dict.fromkeys(found))


def add_related_sections(chosen: list, keywords: list, laws: list) -> list:
    """Add up to MAX_ADDED sections: first those that open by building on a chosen section (when
    a deal may be cancelled -> what is returned after it), then those whose title contains a
    whole legal term from the plan, then those that a chosen section relies on. The reranker tends to stop at one section for each
    question; an added one that does not fit is dropped by the answer model's check."""
    out = list(chosen)
    seen = {_key(s) for s in out}

    def add(sec):
        in_law = sum(s["law_title"] == sec["law_title"] for s in out)
        if (
            _key(sec) in seen or not _usable(sec) or _BOILERPLATE.fullmatch(sec["section_title"])
            or len(out) - len(chosen) >= MAX_ADDED or in_law >= MAX_PER_LAW or len(out) >= MAX_SECTIONS
        ):
            return
        seen.add(_key(sec))
        out.append({**sec, "answers": []})

    for sec in chosen:
        for other in fetch_law_sections(sec["law_title"]):
            if sec["section_number"] in referenced_numbers(other["text"][:80]) and not _ADMIN_TITLE.search(
                other["section_title"]
            ):
                add(other)
    pool = [s for law in laws for s in fetch_law_sections(law)]
    for stems in (set(_keyword_stems(k)) for k in keywords):
        named = [s for s in pool if len(stems) > 1 and stems <= _token_variants(s["section_title"])]
        if named:
            add(min(named, key=lambda s: len(s["section_title"])))
    for sec in chosen:
        by_number = {s["section_number"]: s for s in fetch_law_sections(sec["law_title"])}
        for number in referenced_numbers(sec["text"]):
            if number in by_number:
                add(by_number[number])
    return out


LAST_RERANK_ERROR = None  # set when the reranker failed, so a test run can see why


def rerank_candidates(question: str, candidates: list, sub_questions: list) -> tuple:
    """Return (chosen sections, sub-questions nobody answers). If the reranker fails, use
    the keyword order; coverage is then unknown, so nothing is reported as missing."""
    global LAST_RERANK_ERROR
    try:
        message, listed = rerank_message(question, candidates, sub_questions)
        ranking = _rerank_cached(message, tuple(listed), len(sub_questions), PLANNER_VERSION)
        LAST_RERANK_ERROR = None
    except Exception as e:
        LAST_RERANK_ERROR = f"{type(e).__name__}: {e}"
        return choose_sections(sorted(candidates, key=lambda c: c["_score"], reverse=True), 0), []
    ranked = [{**listed[i], "answers": answers} for i, answers in ranking]
    chosen = choose_sections(anchor_sections(ranked, list(listed.values()), sub_questions), len(sub_questions))
    covered = {a for sec in chosen for a in sec["answers"]}
    return chosen, [q for i, q in enumerate(sub_questions, 1) if i not in covered]


def budget_sections(sections: list, about: str = "", total: int = TOTAL_CHARS) -> list:
    """Apply the per-section and total character limits and number the sources. Room that
    short sections leave free goes to the long ones."""
    limits, room = {}, total
    by_length = sorted(range(len(sections)), key=lambda i: len(sections[i]["text"]))
    for pos, i in enumerate(by_length):
        limits[i] = min(SECTION_CHARS, len(sections[i]["text"]), room // (len(by_length) - pos))
        room -= limits[i]
    out = []
    for i, sec in enumerate(sections):
        clean = {k: v for k, v in sec.items() if k != "_score"}
        out.append({**clean, "text": focus_text(sec["text"], limits[i], about), "n": i + 1})
    return out


def select_sections(question: str, laws: list, keywords: list, sub_questions: list) -> tuple:
    """Return (chosen sections, sub-questions with no matching section)."""
    candidates = collect_candidates(laws, keywords)
    wide = expand_candidates(candidates, " ".join([*sub_questions, *keywords]), tuple(laws))
    if not wide:
        return [], list(sub_questions)
    chosen, unanswered = rerank_candidates(question, wide, sub_questions)
    if LAST_RERANK_ERROR is None:
        chosen = add_related_sections(chosen, keywords, laws)
    return chosen, unanswered


# ---------------------------------------------------------------------------
# h) Does each section fit the facts? (small model, before the answer is written)
# ---------------------------------------------------------------------------
# A separate call: in one call with the answer, careful reasoning about both does not fit
# the token limit. Prompt + reply stay under 3,000 tokens.
CHECK_CHARS = 3000
CHECK_PROMPT = """For each numbered section of Israeli law, decide whether it fits the facts the user wrote. Compare the section's OWN conditions with those facts.
status:
- "applies": the facts meet its conditions, or it is a general limit, ban or duty that governs the very thing the user asks about (daily hours, night work, breaks, a time limit to cancel). The user needs to know it even if the story says nothing about it.
- "depends": the facts meet some conditions and others are open: the story does not say. An unknown fact (an age, a date, whether the danger was still there) is ALWAYS "depends", never "does_not_apply". Also a definition, defence, age rule or protection that becomes relevant only if some open fact is true (was the force needed at that moment, is the child under 12, did the employer or seller break a duty).
- "does_not_apply": the story contradicts a main condition; or the section is about an act that nobody in the story did; or it is about another kind of person, place, deal or harm (defending a home, drunkenness, a purchase of tourism) that the story does not mention. A duty of a parent whose breach endangered a dependent's life or health does not fit just because a parent appears in the story. A section that requires an injury does not fit if no injury is described.
facts: at most 8 Hebrew words from the user's story that meet its conditions, "" if none.
contradicts: only for "does_not_apply": the exact words of the question, copied letter by letter (at most 6 words), that contradict a condition of the section, e.g. "בן 15" for a rule that starts at age 16. "" if no words of the question do; a fact that the section allows contradicts nothing.
missing: only for "depends": 1 or 2 open conditions, each a short Hebrew phrase starting with "האם".
states: numbers of the sub_questions (not of the sections) whose rule the section's text really gives. One that only mentions the topic, or only says that a right is not cancelled, does not give the rule.
Return ONLY JSON with one entry for EVERY section: {"sections": [{"id": 1, "status": "...", "facts": "...", "contradicts": "", "missing": [], "states": [1]}]}"""


@st.cache_data(ttl=DAY, show_spinner=False)
def _check_cached(message: str, version: str) -> list:
    efforts = iter(["medium", "low"])  # if careful thinking uses up the room, think less

    def ask():
        raw = llm.chat_json(
            PLANNER_MODEL,
            [{"role": "system", "content": CHECK_PROMPT}, {"role": "user", "content": message}],
            {
                "temperature": 0,
                "reasoning_effort": next(efforts, "low"),
                "max_completion_tokens": 2400,  # careful thinking about 6 sections took over 1,600
                "response_format": {"type": "json_object"},
            },
        )
        found = json.loads(raw).get("sections")
        if not isinstance(found, list) or not found:
            raise ValueError("no section check in the reply")
        return found

    return llm.retry_once(ask)


LAST_CHECK_ERROR = None  # set when the check failed, so a test run can see why


def _most_needed(sections: list) -> list:
    """The positions of the MAX_SENT sections to send, in their order: the main section of each
    sub-question first, then others tied to one, then the rest."""
    by_need = sorted(range(len(sections)), key=lambda i: (
        not sections[i].get("anchor"), not sections[i].get("answers"), i))
    return sorted(by_need[:MAX_SENT])


def check_sections(question: str, chosen: list, sub_questions: list, about: str = "") -> tuple:
    """Return (numbered sources, check). The sections that fit come first, with their text;
    those that do not fit follow, only to be listed as "also checked". If the check fails,
    every section is kept and check is empty."""
    global LAST_CHECK_ERROR
    LAST_CHECK_ERROR = None
    if not chosen:
        return [], {}
    brief = budget_sections(chosen, about, CHECK_CHARS)
    ages = mentioned_ages(question)
    subs = "\n".join(f"{i}. {q}" for i, q in enumerate(sub_questions, 1)) or "(none)"
    texts = "\n\n".join(f"[{s['n']}] {s['section_title']}\n{_mark_rules_by_age(s, ages)}" for s in brief)
    try:
        raw = _check_cached(f"question: {question}\n\nsub_questions:\n{subs}\n\nsections:\n{texts}", PLANNER_VERSION)
        check = P.read_section_check(
            raw, [{**s, "ages_covered": ages if covers_age(full, ages) else []} for s, full in zip(brief, chosen)], question)
        if not check:
            raise ValueError("the section check has no usable entry")
    except Exception as e:
        LAST_CHECK_ERROR = f"{type(e).__name__}: {e}"
        return budget_sections([chosen[i] for i in _most_needed(chosen)], about), {}
    for s in brief:  # an entry the model skipped: keep the section and the reranker's view of it
        check.setdefault(s["n"], {"status": "depends", "missing": [], "states": list(s.get("answers", []))})
        # An exemption ("לא יישא אדם באחריות…") always hangs on its own conditions.
        if check[s["n"]]["status"] == "applies" and re.match(r"(?:\(א\) )?לא יישא אדם באחריות", s["text"]):
            check[s["n"]]["status"] = "depends"
        # An exemption by age, in a story about a minor whose age is not given, is always open.
        if not ages and s.get("answers") and re.match(r"(?:\(א\) )?לא יישא אדם באחריות[^.]*מלאו", s["text"]):
            check[s["n"]] = {"status": "depends", "missing": [T.AGE_MISSING], "states": list(s["answers"])}
    central = {s["n"] for s in brief if s.get("answers")}
    if any(check[s["n"]]["status"] == "depends" and P.is_defence(s["text"]) for s in brief):
        for s in brief:  # the defence has two open conditions; other sections need not ask about them again
            entry = check[s["n"]]
            entry["missing"] = list(T.DEFENCE_MISSING) if P.is_defence(s["text"]) and entry["status"] == "depends" else [
                m for m in entry["missing"] if not re.search("הגנה|תקיפה|סביר", m)]
    # A section that answers a practical question stays while its conditions are open. One that
    # was only added for company does not: it fills the answer with side issues.
    for s in brief:
        if central and s["n"] not in central and check[s["n"]]["status"] == "depends":
            check[s["n"]] = {"status": "does_not_apply", "missing": [], "states": []}
    # The law itself says which rule gives way: "על אף האמור בסעיף 2".
    for special, general in find_overrides(brief):
        if check[special]["status"] != "does_not_apply":
            check[general] = {"status": "does_not_apply", "missing": [], "states": []}
    fits = [i for i in range(len(chosen)) if check[i + 1]["status"] != "does_not_apply"]
    fits = [fits[k] for k in _most_needed([chosen[i] for i in fits])]
    unfit = [i for i in range(len(chosen)) if i not in fits]
    for i in unfit:  # also one that fits but has no room: nobody may cite what was not sent
        check[i + 1] = {"status": "does_not_apply", "missing": [], "states": []}
    sources = budget_sections([chosen[i] for i in fits], about)
    sources += [{**brief[i], "n": len(fits) + k} for k, i in enumerate(unfit, 1)]
    return sources, {new: check[old + 1] for new, old in enumerate(fits + unfit, 1)}


def fitting_sources(retrieval: dict) -> list:
    """The sources the answer model may see and cite."""
    check = retrieval.get("check") or {}
    return [s for s in retrieval["sources"] if check.get(s["n"], {}).get("status") != "does_not_apply"]


MAX_QUOTE_CHARS = 450


# Sections whose main rule is not in their first sub-section. 14ג opens with what the seller has
# to disclose; the right to cancel is in (ג).
MAIN_SUBSECTION = {("חוק הגנת הצרכן", "14ג"): "(ג)"}


def whole_text(source: dict) -> str:
    """The source may hold only a part of a long section."""
    try:
        return next(s["text"] for s in fetch_law_sections(source["law_title"]) if _key(s) == _key(source))
    except Exception:
        return source["text"]


def main_rule(source: dict, ages: list) -> list:
    """The section's own words, never a paraphrase: its main sub-section, usually the first, and
    a sub-section that defines a term used there by a time, an age or an amount ("לילה"). A
    first sub-section about another age gives way to the next one."""
    blocks = _blocks(whole_text(source))
    usable = [b for b in blocks if not _mark_rules_by_age({**source, "text": b}, ages).startswith("[DOES NOT APPLY")] or blocks
    label = MAIN_SUBSECTION.get((source["law_title"], source["section_number"]))
    rule = next((b for b in blocks if label and b.startswith(label)), usable[0])
    out = [_trim(rule, MAX_QUOTE_CHARS + 250)]
    for block in blocks:
        used = [t for line in block.split("\n") if P.quantities(line) or re.search(r"\d{1,2}:\d{2}", line)
                for t in re.findall(r"”([^“]{2,30})“(?=,| –| פירוש)", line)
                if re.search(rf"(?<![א-ת])[ושהבלמכ]{{0,3}}{re.escape(t)}(?![א-ת])", rule)]
        if block != rule and used:
            out.append(block if len(block) <= MAX_QUOTE_CHARS else _trim(
                "\n".join(line for line in block.split("\n") if any(f"”{t}“" in line for t in used)), MAX_QUOTE_CHARS))
    return out


def format_open_conditions(check: dict) -> str:
    lines = [
        f"[{n}]: " + ("; ".join(c["missing"]) or "the conditions in its own text")
        for n, c in check.items() if c["status"] == "depends"
    ]
    if not lines:
        return ""
    return ("OPEN CONDITIONS (the story does not say; the source helps only if they hold. Never decide that they "
            "hold or do not hold, not in short_answer and not in people: say in full what the condition is):\n") + "\n".join(lines)


# ---------------------------------------------------------------------------
# Full pipeline
# ---------------------------------------------------------------------------
def _topic(words: str) -> re.Pattern:
    """Any of these words, with up to 3 prefix letters. A word that ends in "*" may go on."""
    forms = "|".join(w.replace("_", r"\s+").replace("*", "[א-ת]*") for w in words.split())
    return re.compile(rf"(?<![א-ת])[{_PREFIX_LETTERS}]{{0,3}}(?:{forms})(?![א-ת])")


# Everyday topics -> the exact Wikisource titles of the laws that cover them. The planner
# sometimes names other laws. A question fits when every pattern of a row is found in it.
LAW_HINTS = [
    ([_topic("רעש* רועש* מרעיש* שכנים שכנה שכנות השכן ריח ריחות מסריח* עשן מעשן מעשנ* עישון")], ["חוק למניעת מפגעים"]),
    ([_topic('בית_ספר בית_הספר בתי_ספר בתי_הספר ביה"ס ביה״ס תלמיד* מורה מורים מורות מחנכ* מחנך כיתה כיתות כתה')], ["חוק זכויות התלמיד"]),
    ([_topic("הזמנתי הזמנו הזמנת קניתי קנינו קנית קנייה קניה קניות רכשתי רכשנו רכישה החזר_כספי זיכוי מוכר חנות "
             "ביטול_עסק* ביטול_הזמנ* ביטול_ה?קני* ביטול_רכיש* ביטול_ה?מנוי (?:לבטל|מבטלים|ביטלתי)_(?:את_)?ה?(?:עסקה|הזמנה|קנייה|קניה|רכישה|מנוי)")],
     ["חוק הגנת הצרכן", "חוק המכר"]),
    ([_topic("נוער נער נערה נערים קטין קטינה ילד ילדה חופש_הגדול (?:בן|בת)_1[0-7]"),
      _topic("עבודה עובד עובדת עובדים לעבוד עבדתי להעסיק העסקה מעסיק* מעביד* משכורת שכר")], ["חוק עבודת הנוער"]),
    ([_topic("אלימות מכות הכה הכתה היכה היכתה הרביץ הרביצה הרביצו הרבצתי מרביץ מרביצה מרביצים להרביץ דחף דחפה דחפו דחפתי דוחף "
             "דחיפה דחיפות בעט בעטה בעטו בעיטה סטר סטרה סטירה תקף תקפה תקפו תקיפה אגרוף")], ["חוק העונשין"]),
]


def hinted_laws(question: str) -> list:
    return list(dict.fromkeys(
        law for topics, laws in LAW_HINTS if all(t.search(question or "") for t in topics) for law in laws))


def find_laws(law_titles: list, keywords: list, hinted: list = ()) -> list:
    """Steps b + c: verified titles first, at most 3; then the laws that LAW_HINTS adds, which
    never replace one of those; then, if there are fewer than 2, search results."""
    laws = []
    try:
        laws.extend(verify_titles(tuple(law_titles))[:MAX_LAWS])
    except Exception:
        pass
    try:
        if hinted:
            laws.extend(t for t in verify_titles(tuple(hinted)) if t not in laws)
    except Exception:
        pass
    room = max(MAX_LAWS, len(laws))
    try:
        named = bool(laws)
        # Two real laws named by the planner are enough: a third one that only shares words
        # with the question would take up room among the candidates.
        for t in search_laws(tuple(keywords)) if len(laws) < 2 else []:
            # With a law named by the planner, a regulation that merely shares a word with the
            # question (e.g. "מוצרי עוף" for a faulty product) only takes up room.
            if t not in laws and not (named and _is_regulation(t)):
                laws.append(t)
    except Exception:
        pass
    return laws[:room]


def add_age_question(plan: dict, laws: list, question: str) -> dict:
    """A possible offence by a minor whose age is not given always raises the age of
    criminal liability, also when the planner did not think of it."""
    subs = plan["sub_questions"]
    if (
        "חוק העונשין" not in laws or mentioned_ages(question)
        or not any(p["age_group"] == "minor" for p in plan["people"])
        or any("גיל" in s for s in subs)
    ):
        return plan
    return {**plan, "sub_questions": [*subs[:MAX_SUB_QUESTIONS - 1], T.AGE_QUESTION]}


LAST_RETRIEVE_ERROR = None  # set when the search failed, so a test run can see why


def retrieve(question: str, on_check=None) -> dict:
    """Return {"status": "ok"|"none"|"error", "sources": [...], "plan": {...}, "laws": [...],
    "unanswered": [sub-questions with no matching section], "check": see check_sections}.
    on_check() is called when the search is over and the check begins. Never raises."""
    global LAST_RETRIEVE_ERROR
    LAST_RETRIEVE_ERROR = None
    plan = plan_query(question)
    try:
        laws = find_laws(plan["law_titles"], plan["keywords"], hinted_laws(question))
        if not laws:
            return {"status": "none", "sources": [], "plan": plan, "laws": [], "unanswered": plan["sub_questions"]}
        plan = add_age_question(plan, laws, question)
        chosen, unanswered = select_sections(question, laws, plan["keywords"], plan["sub_questions"])
        about = " ".join([question, *plan["keywords"], *plan["sub_questions"]])
        if on_check:
            on_check()
        sources, check = check_sections(question, chosen, plan["sub_questions"], about)
        if LAST_PLAN_ERROR and LAST_CHECK_ERROR:
            # The small model is unavailable: these sections only share words with the question,
            # and nothing has compared them with the facts. No source is better than a wrong one.
            raise RuntimeError(f"sections not checked: {LAST_CHECK_ERROR}")
        return {
            "status": "ok" if sources else "none", "sources": sources, "plan": plan,
            "laws": laws, "unanswered": unanswered, "check": check,
        }
    except Exception as e:
        LAST_RETRIEVE_ERROR = f"{type(e).__name__}: {e}"
        # The search itself failed, so we cannot say that the book has no such section.
        return {"status": "error", "sources": [], "plan": plan, "laws": [], "unanswered": []}


def format_sources_for_prompt(sources: list, question: str = "") -> str:
    """The sources as the answer model sees them, with notes that code can work out from the
    law text itself: exceptions, age terms, and rules that do not cover the age in the question."""
    if not sources:
        return "SOURCES: none found."
    ages = mentioned_ages(question)
    lines = ["SOURCES:"]
    for s in sources:
        head = f"[{s['n']}] {s['law_title']}, {s['section_label']}"
        if s["section_title"]:
            head += f": {s['section_title']}"
        lines.append(f"{head}\n{_mark_rules_by_age(s, ages)}")
    notes = [
        f"Source {a} overrides source {b}. If the story fits source {a}, answer by it alone: do not mention the "
        f"conditions, permits, exemptions or authorities of source {b}. Say it in plain words, without talking about sources."
        for a, b in find_overrides(sources)
    ]
    if notes:
        lines.append("EXCEPTIONS (notes for you, not to be quoted):\n" + "\n".join(notes))
    terms = age_definitions(sources)
    if terms:
        lines.append("DEFINED TERMS (who each word in these laws means; no source number):\n" + "\n".join(terms))
    return "\n\n".join(lines)


_OVERRIDE = re.compile(r"על אף (?:האמור ב|הוראות |הוראת )סעיף (\d+[א-ת]{0,3}\d*)(?![א-ת\d])")


def find_overrides(sources: list) -> list:
    """[(n of the exception, n of the general rule)] for every source that says it applies
    "על אף האמור בסעיף X", where section X of the same law is also a source."""
    out = []
    for s in sources:
        for number in dict.fromkeys(_OVERRIDE.findall(s["text"])):
            for general in sources:
                if general["law_title"] == s["law_title"] and general["section_number"] == number:
                    if general["n"] != s["n"]:
                        out.append((s["n"], general["n"]))
    return out


_DEFINITION = re.compile(r"^”([^“]+)“(.*)$")


def _definition_lines(law: str) -> list:
    """[(term, meaning, whole line)] for the law's terms that depend on age: defined by age
    ("מי שטרם מלאו לו 16 שנה") or built from such terms ("ילד או צעיר")."""
    out = []
    try:
        sections = fetch_law_sections(law)
    except Exception:
        return out
    for sec in sections:
        if not re.search(r"הגדרות|פירושים|פרשנות", sec["section_title"]):
            continue
        for line in sec["text"].split("\n"):
            m = _DEFINITION.match(line)
            if not m or len(line) > 160:
                continue
            words = re.findall(r"[א-ת]+", m.group(2))
            known = {term for term, _, _ in out}
            if _AGE_BOUND.search(m.group(2)) or (len(words) <= 5 and set(words) & known):
                out.append((m.group(1), m.group(2), line))
        break  # the law's main definitions section
    return out


def age_definitions(sources: list) -> list:
    """Definitions by age (ילד / צעיר / נער…) from the laws in use, for terms that appear."""
    out = []
    for law in dict.fromkeys(s["law_title"] for s in sources):
        used = " ".join(s["text"] for s in sources if s["law_title"] == law)
        out += [f"{law}: {line}" for term, _, line in _definition_lines(law) if term in used]
    return out[:6]


_AGE_BOUND = re.compile(r"(לא |טרם )?מלאו ל\S+ (\d+)")


def mentioned_ages(question: str) -> list:
    """Ages of minors stated in the question ("בן 15", "בת ה-15", "גיל 15")."""
    found = re.findall(r"(?<![א-ת])[ושהבלמכ]{0,2}(?:בן|בת|בני|בנות|גיל)\s+(?:ה[-־ ]?)?(\d{1,2})(?!\d)", question)
    return sorted({int(a) for a in found if int(a) < 18})


def _terms_covering(law: str, ages: list) -> dict:
    """{term: does it cover any of these ages} by the law's own definitions."""
    covers = {}
    for term, meaning, _ in _definition_lines(law):
        bounds = _AGE_BOUND.findall(meaning)
        if bounds:
            covers[term] = any(
                all(age < int(n) if under else age >= int(n) for under, n in bounds) for age in ages
            )
        else:
            covers[term] = any(covers.get(w) for w in re.findall(r"[א-ת]+", meaning))
    return covers


def covers_age(sec: dict, ages: list) -> bool:
    """Does some line of the section speak of a person of one of these ages? Then the age
    alone cannot be the reason to reject it."""
    covers = _terms_covering(sec["law_title"], ages) if ages else {}
    terms = "|".join(re.escape(k) for k, v in covers.items() if v)

    def fits(line):
        bounds = _AGE_BOUND.findall(line)
        if bounds:
            return any(all(age < int(n) if under else age >= int(n) for under, n in bounds) for age in ages)
        return bool(terms and re.search(rf"(?<![א-ת])[ושהבלמכ]{{0,2}}(?:{terms})(?:ים)?(?![א-ת])", line))

    return any(fits(line) for line in sec["text"].split("\n"))


_FRACTION_HOURS = {"1⁄4": "רבע שעה (15 דקות)", "1⁄2": "חצי שעה (30 דקות)", "3⁄4": "שלושת רבעי שעה (45 דקות)"}


def readable_text(sec: dict) -> str:
    """The section text with the fraction sign written out; models misread "3⁄4 שעה"."""
    return re.sub(r"([13]⁄[24]) שעה", lambda m: _FRACTION_HOURS.get(m[1], m[0]), sec["text"])


def _mark_rules_by_age(sec: dict, ages: list) -> str:
    """The section text for the prompt. A line that speaks only of an age group which the
    person in the question is not in becomes a short note; the page shows the full text."""
    text = readable_text(sec)
    covers = _terms_covering(sec["law_title"], ages) if ages else {}
    if not covers:
        return text

    def mentions(line, covered):
        terms = "|".join(re.escape(k) for k, v in covers.items() if v == covered)
        return terms and re.search(rf"(?<![א-ת])[ושהבלמכ]{{0,2}}(?:{terms})(?:ים)?(?![א-ת])", line)

    who = " or ".join(f"{a}-year-old" for a in ages)
    return "\n".join(
        f"[DOES NOT APPLY to a {who}; never mention it] {_trim(line, 60)}"
        if mentions(line, False) and not mentions(line, True) else line
        for line in text.split("\n")
    )


def format_sub_questions(sub_questions: list, sources: list) -> str:
    """Tell the answer model which source answers which practical question."""
    lines = []
    for i, q in enumerate(sub_questions, 1):
        nums = "".join(f"[{s['n']}]" for s in sources if i in s.get("answers", []))
        lines.append(f"{i}. {q}" + (f" (see {nums})" if nums else ""))
    return "SUB_QUESTIONS:\n" + "\n".join(lines) if lines and sources else ""
