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
PLANNER_VERSION = "3.0"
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
SECTION_CHARS = 1000
TOTAL_CHARS = 5600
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
{"law_titles": [...], "keywords": [...], "sub_questions": [...], "search_words": [...], "topic": "employment|other", "people": [{"who": "...", "age_group": "adult|minor|unknown"}]}
- law_titles: up to 3 real Israeli laws likely to apply, Hebrew short title without year ("חוק העונשין", "חוק עבודת הנוער"). Omit any law you are not sure exists.
- keywords: up to 8 Hebrew terms as they appear IN THE LAW, never the story's own words. Name the legal concept first (דחף ובעט -> תקיפה; משך וזרק ילד -> תקיפה, הגנה על אדם אחר; עבודה של בן 15 -> העסקת נוער, שעות עבודה), then give each concept twice: noun and verb/participle.
  Good pairs: "תקיפה","תוקף" | "העסקה","מעסיק" | "הגנה עצמית","מתגונן" | "אחריות פלילית","אחראי". These show the format: use only concepts this question is about.
- sub_questions: 2 to 5 short Hebrew phrases, each one concrete practical question a person in this situation needs the LAW to answer. When a minor works, always these five: "גיל עבודה מותר", "שעות עבודה ביום ובשבוע", "עבודה בלילה", "הפסקות ומנוחה", "תשלום שכר" (for vacation work the first is "גיל עבודה מותר בחופשה"). For a fight: "מה נחשב תקיפה", "מתי מותר להגן על אדם אחר בכוח", "מאיזה גיל יש אחריות פלילית". One topic per phrase, no names, no duplicates.
- search_words: 2 or 3 everyday Hebrew words naming the topic, for a rights-website search ("עבודת נוער", "חופשת קיץ").
- topic: "employment" if the question is about work, wages or an employer; otherwise "other".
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
    return {"law_titles": [], "keywords": keywords[:MAX_KEYWORDS], "people": [],
            "sub_questions": [], "search_words": keywords[:2], "topic": "other"}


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
        else:
            who, age = str(p).strip(), ""
        if not who:
            continue
        people.append({"who": who, "age_group": age if age in AGE_GROUPS else "unknown"})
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


def expand_candidates(candidates: list) -> list:
    """Add the other sections of each candidate's chapter, or of the whole law if it is
    small. The keyword candidates come first; the groups then take turns, so that one long
    chapter cannot use up the room. At most MAX_RERANK_TITLES in total."""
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
    out = list(candidates)
    seen = {_key(c) for c in candidates}
    queues = [[s for s in g if _key(s) not in seen] for g in groups.values()]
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
RERANK_PROMPT = f"""You choose sections of Israeli law that answer a user's legal question.
You get the question, numbered sub_questions, and candidate sections grouped by law, as "id | title". An id is the law's letter and the section number, e.g. A15א.
Choose up to {MAX_SECTIONS} ids (at most {MAX_PER_LAW} from one law), most relevant first. For each, list the numbers of the sub_questions that section's title shows it answers: usually one, may be empty.
- Cover every sub_question that some candidate answers. If no candidate title fits a sub_question, do not force a match.
- Prefer the section that defines the offence, the right or the rule, over procedural, administrative or penalty-only sections. If the question is about an offence, include the section that defines it (e.g. "תקיפה – מהי").
- Always include an exception made for this very situation (e.g. "עבודה בחופשת לימודים" for summer work).
- Titles are terse legal wording: "קטינות" in the Penal Law is the age of criminal responsibility; "יום עבודה ושבוע עבודה" is the limit on working hours.
- A section about a special kind of victim or offender (שוטר, סוהר, עובד ציבור, זקן, חסר ישע) is relevant ONLY if the question really involves such a person. Otherwise pick the plain version of the offence.
- A defence or exemption the question raises (e.g. הגנה עצמית) is highly relevant; keep it.
Return ONLY JSON: {{"sections": [{{"id": "A15א", "answers": [1]}}, {{"id": "B82", "answers": []}}]}}, with ids copied exactly from the list."""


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


def _candidate_line(letter: str, sec: dict) -> str:
    number = re.sub(r"^סעיף\s+", "", sec["section_label"]).replace(" ", "_")
    return f"{letter}{number} | {_trim(sec['section_title'], MAX_TITLE_CHARS)}"


def parse_ranking(raw: str, ids: tuple, n_subs: int) -> list:
    """Return [(id, [sub-question numbers])] in the model's order, known ids only."""
    out, seen = [], set()
    for item in json.loads(raw).get("sections", []):
        if not isinstance(item, dict):
            item = {"id": item}
        i = str(item.get("id") or "").strip()
        if i not in ids or i in seen:
            continue
        seen.add(i)
        raw_answers = item.get("answers")
        answers = []
        for a in raw_answers if isinstance(raw_answers, list) else []:
            if str(a).isdigit() and 1 <= int(a) <= n_subs and int(a) not in answers:
                answers.append(int(a))
        out.append((i, answers))
    if not out:
        raise ValueError("reranker returned no known ids")
    return out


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
    Sections that answer nothing fill the room that is left."""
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
    for i in sorted(range(len(ranked)), key=lambda i: not ranked[i].get("answers")):
        take(i)
    return [ranked[i] for i in sorted(chosen)]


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
    chosen = choose_sections(
        [{**listed[i], "answers": answers} for i, answers in ranking], len(sub_questions)
    )
    covered = {a for sec in chosen for a in sec["answers"]}
    return chosen, [q for i, q in enumerate(sub_questions, 1) if i not in covered]


def budget_sections(sections: list) -> list:
    """Apply the per-section and total character limits and number the sources. Room that
    short sections leave free goes to the long ones."""
    limits, room = {}, TOTAL_CHARS
    by_length = sorted(range(len(sections)), key=lambda i: len(sections[i]["text"]))
    for pos, i in enumerate(by_length):
        limits[i] = min(SECTION_CHARS, len(sections[i]["text"]), room // (len(by_length) - pos))
        room -= limits[i]
    out = []
    for i, sec in enumerate(sections):
        clean = {k: v for k, v in sec.items() if k != "_score"}
        out.append({**clean, "text": _trim(sec["text"], limits[i]), "n": i + 1})
    return out


def select_sections(question: str, laws: list, keywords: list, sub_questions: list) -> tuple:
    """Return (numbered sources, sub-questions with no matching section)."""
    candidates = collect_candidates(laws, keywords)
    if not candidates:
        return [], list(sub_questions)
    chosen, unanswered = rerank_candidates(question, expand_candidates(candidates), sub_questions)
    return budget_sections(chosen), unanswered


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
    """Return {"status": "ok"|"none"|"error", "sources": [...], "plan": {...}, "laws": [...],
    "unanswered": [sub-questions with no matching section]}. Never raises."""
    plan = plan_query(question)
    try:
        laws = find_laws(plan["law_titles"], plan["keywords"])
        if not laws:
            return {"status": "none", "sources": [], "plan": plan, "laws": [], "unanswered": plan["sub_questions"]}
        sources, unanswered = select_sections(question, laws, plan["keywords"], plan["sub_questions"])
        return {
            "status": "ok" if sources else "none", "sources": sources, "plan": plan,
            "laws": laws, "unanswered": unanswered,
        }
    except Exception:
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


_FRACTION_HOURS = {"1⁄4": "רבע שעה (15 דקות)", "1⁄2": "חצי שעה (30 דקות)", "3⁄4": "שלושת רבעי שעה (45 דקות)"}


def _mark_rules_by_age(sec: dict, ages: list) -> str:
    """The section text for the prompt. A line that speaks only of an age group which the
    person in the question is not in gets a warning; the page itself shows the plain text."""
    text = re.sub(r"([13]⁄[24]) שעה", lambda m: _FRACTION_HOURS.get(m[1], m[0]), sec["text"])
    covers = _terms_covering(sec["law_title"], ages) if ages else {}
    if not covers:
        return text

    def mentions(line, covered):
        terms = "|".join(re.escape(k) for k, v in covers.items() if v == covered)
        return terms and re.search(rf"(?<![א-ת])[ושהבלמכ]{{0,2}}(?:{terms})(?:ים)?(?![א-ת])", line)

    who = " or ".join(f"{a}-year-old" for a in ages)
    return "\n".join(
        f"[DOES NOT APPLY to a {who}; never mention it] {line}"
        if mentions(line, False) and not mentions(line, True) else line
        for line in text.split("\n")
    )


def format_sub_questions(sub_questions: list, sources: list) -> str:
    """Tell the answer model which source answers which practical question."""
    lines = []
    for i, q in enumerate(sub_questions, 1):
        nums = "".join(f"[{s['n']}]" for s in sources if i in s.get("answers", []))
        if nums:
            lines.append(f"- {q}: {nums}")
    return "SUB_QUESTIONS to cover in law_explanation:\n" + "\n".join(lines) if lines else ""
