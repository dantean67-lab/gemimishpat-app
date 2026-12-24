"""Gemi Mishpat (ג'מי משפט) — app shell, safety layer, structured Groq answer."""

import html
import json
import re

import requests
import streamlit as st

import config_texts as T
import faithfulness as F
import postprocess as P
import sources_wikisource as W
from llm import RateLimited, chat_json, retry_once
from llm import have_key as llm_have_key

st.set_page_config(page_title="ג'מי משפט", page_icon="⚖️", layout="centered")

MODEL = "openai/gpt-oss-120b"
MAX_CHARS = 1000
USER_AGENT = (
    "GemiMishpat/0.1 (https://gemimishpat.streamlit.app; "
    "https://github.com/dantean67-lab/gemimishpat-app)"
)
WIKISOURCE_API = "https://he.wikisource.org/w/api.php"

# ---------------------------------------------------------------------------
# RTL design
# ---------------------------------------------------------------------------
CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Heebo:wght@300;400;500;700;800&display=swap');

html, body, .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"],
.main, .block-container {
    direction: rtl;
    text-align: right;
}
html, body, .stApp, p, li, label, h1, h2, h3, h4, h5, h6, textarea, input, button,
.stMarkdown, .stAlert, [data-testid="stExpander"] summary, [data-testid="stWidgetLabel"] {
    font-family: 'Heebo', 'Segoe UI', Arial, sans-serif !important;
}
/* keep Streamlit's icon font working */
[data-testid="stIconMaterial"], .material-symbols-rounded, span[class*="material"] {
    font-family: 'Material Symbols Rounded' !important;
}
.stMarkdown, .stMarkdown p, .stAlert, .stAlert p, [data-testid="stNotification"],
[data-testid="stExpander"], [data-testid="stExpander"] summary, [data-testid="stWidgetLabel"],
label, .stTextArea, .stButton, [data-testid="stCaptionContainer"] {
    direction: rtl;
    text-align: right;
}
textarea { direction: rtl !important; text-align: right !important; font-size: 1.05rem !important; }
.stButton, .stButton > button { direction: rtl; }
[data-testid="stExpander"] summary { flex-direction: row; }
ul, ol { direction: rtl; padding-right: 1.4em !important; padding-left: 0 !important; margin-right: 0; }
li { text-align: right; }

h1.gm-title { text-align: center; font-weight: 800; margin-bottom: 0; }
p.gm-sub { text-align: center; opacity: 0.85; font-size: 1.1rem; margin-top: 0.2rem; }

.gm-box { border-radius: 12px; padding: 0.9rem 1.1rem; margin: 0.7rem 0; line-height: 1.7; direction: rtl; text-align: right; }
.gm-box h4 { margin: 0 0 0.4rem 0; font-size: 1.1rem; font-weight: 700; }
.gm-box ul, .gm-box ol { margin: 0.2rem 0; }
.gm-beta { background: #4a3b00; border: 1px solid #e0b400; color: #ffe27a; font-weight: 500; }
.gm-disclaimer { background: #1c2333; border: 1px solid #3d4a66; color: #d6def0; }
.gm-note { font-size: 0.9rem; opacity: 0.8; margin: 0.6rem 0 0.2rem 0; }
.gm-emergency { background: #4a0f12; border: 2px solid #ff4b4b; color: #ffe1e1; }
.gm-emergency h4 { color: #ffffff; font-size: 1.2rem; }
.gm-emergency li { font-weight: 600; font-size: 1.05rem; }
.gm-short { background: #12324a; border: 1px solid #3fa2e8; color: #ffffff; font-size: 1.15rem; font-weight: 500; }
.gm-section { background: #161b26; border: 1px solid #2a3245; color: #e8ecf4; }
.gm-uncertain { background: #2b2414; border: 1px solid #7a6228; color: #eadfc2; font-size: 0.97rem; }
.gm-uncertain h4 { color: #f0cd7c; }
.gm-short, .gm-section, .gm-uncertain { padding: 1rem 1.1rem; margin: 0.8rem 0; overflow-wrap: anywhere; }
.gm-short p, .gm-section p { margin: 0 0 0.5rem 0; }
.gm-section li, .gm-uncertain li { margin-bottom: 0.45rem; }
.gm-quotes { margin-top: 0.8rem; }
.gm-quotes-title { font-weight: 700; font-size: 0.95rem; color: #D4A537; }
.gm-quote { border-right: 3px solid #D4A537; padding: 0.1rem 0.8rem 0.1rem 0; margin: 0.5rem 0 0.8rem 0; font-size: 0.92rem; color: #cfd6e4; }
.gm-quote-lead { font-weight: 500; opacity: 0.85; }
.gm-raw { background: #1e1e1e; border: 1px solid #444; color: #ddd; white-space: pre-wrap; }
.gm-final { background: #1d2b22; border: 1px solid #3c7a52; color: #dcefe2; font-size: 0.95rem; }
.gm-contact-name { font-weight: 700; }
.gm-sources a { color: #8cc8ff; text-decoration: none; }
a.gm-cite { color: #8cc8ff; text-decoration: none; font-size: 0.85em; vertical-align: super; line-height: 1; padding: 0.2em 0.15em; }
a.gm-cite:hover { text-decoration: underline; }
.gm-sources a:hover { text-decoration: underline; }
.gm-attrib { font-size: 0.8rem; opacity: 0.7; margin: 0.5rem 0 0 0; }
.gm-lawtext { direction: rtl; text-align: right; line-height: 1.7; margin-bottom: 0.9rem; font-size: 0.93rem; overflow-wrap: anywhere; }

/* example buttons: two in a row, on a phone too (st.columns would stack them) */
.st-key-gm_examples { display: grid !important; grid-template-columns: 1fr 1fr; gap: 0.6rem; }
.st-key-gm_examples > div { width: 100% !important; min-width: 0; }
.st-key-gm_examples button { min-height: 48px; padding: 0.4rem 0.5rem; }
.st-key-gm_examples button p { text-align: center; }
.st-key-gm_submit button { min-height: 48px; }
p.gm-examples-title { font-size: 0.95rem; opacity: 0.85; margin: 0.4rem 0 0 0; }
@media (max-width: 640px) {
    .block-container, [data-testid="stMainBlockContainer"] { padding-left: 1rem !important; padding-right: 1rem !important; }
    .gm-section ul, .gm-section ol, .gm-uncertain ul { padding-right: 1.2em !important; }
}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


def esc(value) -> str:
    """HTML-escape any value coming from the user or the model."""
    return html.escape(str(value or "")).replace("\n", "<br>")


def box(css_class: str, body_html: str, title: str = "") -> None:
    title_html = f"<h4>{esc(title)}</h4>" if title else ""
    st.markdown(f'<div class="gm-box {css_class}">{title_html}{body_html}</div>', unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Emergency layer (deterministic)
# ---------------------------------------------------------------------------
HEB = "א-ת"
PREFIXES = "והשבלמכ"


def normalize_question(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


_FINALS = str.maketrans("ךםןףץ", "כמנפצ")


def _strip_niqqud(text: str) -> str:
    """Remove niqqud and turn final letters into regular ones (so stems match)."""
    return re.sub("[֑-ׇ]", "", text).translate(_FINALS)


def _keyword_pattern(keyword: str) -> re.Pattern:
    # Each word may carry up to 3 Hebrew prefix letters and up to 4 suffix letters.
    words = [re.escape(w) for w in _strip_niqqud(keyword).split()]
    parts = [rf"[{PREFIXES}]{{0,3}}{w}[{HEB}]{{0,4}}" for w in words]
    body = (r"[^" + HEB + r"]+").join(parts)
    return re.compile(rf"(?<![{HEB}]){body}(?![{HEB}])")


_PATTERNS = {
    name: [_keyword_pattern(k) for k in kws]
    for name, kws in {
        "violence": T.VIOLENCE_KEYWORDS,
        "online": T.ONLINE_HARM_KEYWORDS,
        "self_harm": T.SELF_HARM_KEYWORDS,
    }.items()
}


def detect_emergency(text: str) -> dict:
    clean = _strip_niqqud(normalize_question(text)).replace("״", '"').replace("׳", "'")
    return {name: any(p.search(clean) for p in pats) for name, pats in _PATTERNS.items()}


def render_emergency(flags: dict) -> None:
    items = list(T.EMERGENCY_ALWAYS)
    if flags.get("violence"):
        items.append(T.EMERGENCY_VIOLENCE)
    if flags.get("online"):
        items.append(T.EMERGENCY_ONLINE)
    if flags.get("self_harm"):
        items.append(T.EMERGENCY_SELF_HARM)
    lis = "".join(f"<li>{esc(i)}</li>" for i in items)
    box("gm-emergency", f"<ul>{lis}</ul>", T.EMERGENCY_TITLE)


# ---------------------------------------------------------------------------
# Groq answer call
# ---------------------------------------------------------------------------
ANSWER_PARAMS = {
    "temperature": 0.2,
    "reasoning_effort": "medium",  # "low" ignores exceptions and assumes facts
    "max_completion_tokens": 3000,  # prompt + answer stay under ~6,500 tokens
    "response_format": {"type": "json_object"},
}


@st.cache_data(ttl=24 * 60 * 60, show_spinner=False)
def ask_groq(
    normalized_question: str,
    is_emergency: bool,
    prompt_version: str,
    sources_text: str,
    people_text: str,
) -> str:
    """Return the model's raw text. Errors raise (and are therefore not cached).

    prompt_version, sources_text and people_text are part of the cache key, so a changed
    prompt or different retrieved sources never reuse an old answer.
    """
    user_msg = (
        f"is_emergency: {'true' if is_emergency else 'false'}\n"
        f"question: {normalized_question}\n\n"
        f"{people_text}\n\n"
        f"{sources_text}"
    )
    messages = [
        {"role": "system", "content": T.SYSTEM_PROMPT},
        {"role": "user", "content": user_msg},
    ]
    efforts = iter([ANSWER_PARAMS["reasoning_effort"], "low"])  # after a cut-off answer, think less
    raw = retry_once(lambda: chat_json(MODEL, messages, {**ANSWER_PARAMS, "reasoning_effort": next(efforts, "low")}))
    if english_words(raw):
        # The model occasionally drops an English word mid-sentence. Ask once more.
        retry = messages + [
            {"role": "assistant", "content": raw},
            {"role": "user", "content": T.HEBREW_REMINDER},
        ]
        try:
            second = chat_json(MODEL, retry, ANSWER_PARAMS)
        except RateLimited:
            raise
        except Exception:
            return raw
        if parse_answer(second) is not None and len(english_words(second)) < len(english_words(raw)):
            return second
    return raw


_LATIN_WORD = re.compile(r"[A-Za-z]{3,}")


def english_words(raw: str) -> list:
    """Latin words inside the answer's values (the JSON keys themselves are English)."""
    data = parse_answer(raw)
    if data is None:
        return []
    texts = []

    def walk(v):
        if isinstance(v, str):
            texts.append(v)
        elif isinstance(v, list):
            for x in v:
                walk(x)
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)

    walk(data)
    return _LATIN_WORD.findall(" ".join(texts))


def strip_english(text):
    """Last resort: drop a stray English word so the reader never sees one."""
    if not isinstance(text, str) or not _LATIN_WORD.search(text):
        return text
    out = _LATIN_WORD.sub("", text)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return re.sub(r"\s+([,.;:!?])", r"\1", out).strip()


# ---------------------------------------------------------------------------
# Rendering the answer
# ---------------------------------------------------------------------------
NO_SOURCES_TEXT = "לא נמצאו סעיפי חוק רלוונטיים. התשובה כללית בלבד."
NO_CITED_TEXT = "התשובה לא נשענת על סעיף מסוים."
ATTRIBUTION = "נוסח החוקים: ספר החוקים הפתוח בוויקיטקסט (CC BY-SA). ייתכן שהנוסח שם אינו מעודכן לגמרי."
FINAL_NOTE = (
    "⚖️ זה מידע כללי, לא ייעוץ משפטי. במקרה אמיתי כדאי להתייעץ עם עורך דין. "
    "ייתכן שאתם זכאים לסיוע משפטי חינם: בעניינים אזרחיים — הסיוע המשפטי של משרד המשפטים "
    "(לפי מבחני זכאות), ובחשד או אישום פלילי — הסנגוריה הציבורית."
)


def parse_answer(raw: str):
    text = (raw or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        match = re.search(r"\{.*\}", text, re.S)
        if not match:
            return None
        try:
            data = json.loads(match.group(0))
        except (ValueError, TypeError):
            return None
    return data if isinstance(data, dict) else None


# ---------------------------------------------------------------------------
# Phone-number filter (enforced in code, not only in the prompt)
# ---------------------------------------------------------------------------
# 7+ digits with optional single dashes/spaces between them, e.g. 1-700-0-0000, 03-1234567.
_LONG_NUMBER = re.compile(r"(?<![\d*])\d(?:[ \-\u2010-\u2013]?\d){6,}(?!\d)")
# Star numbers, e.g. *2930
_STAR_NUMBER = re.compile(r"\*\s?\d{3,5}(?!\d)")
# The short emergency numbers. The model may not write these either; the app adds them.
_DIRECTORY_NUMBER = re.compile(
    r"(?<![\d*])(?:" + "|".join(sorted(set(T.DIRECTORY_PHONES), key=len, reverse=True)) + r")(?!\d)"
)
# Contexts where such a short number is clearly not a phone number.
_NOT_PHONE_BEFORE = re.compile(
    r"(?:סעיף|סעיפים|תקנה|פרק|תוספת|גיל|בן|בת|שנת|עמוד|מספר|מס')\s*$"
)
_NOT_PHONE_AFTER = re.compile(
    r"^\s*(?:ש\"ח|שקל|שקלים|₪|אגורות|ימים|יום|שנים|שנה|חודשים|חודש|שעות|שעה|דקות|אחוז|%)"
)


def _looks_like_phone(match_text: str) -> bool:
    if match_text.startswith("*"):
        return True
    groups = re.split(r"[ \-\u2010-\u2013]", match_text)
    if len(groups) == 1 or re.search(r"[\-\u2010-\u2013]", match_text):
        return True
    # Space-separated only: treat as a phone only if it starts like one (0x / 1-700 style),
    # so a run of separate numbers like "15 8 2026" is left alone.
    return groups[0].startswith("0") or (groups[0] == "1" and len(groups) > 1 and groups[1][:1] in "5789")


def strip_phones(text):
    """Return (clean_text, removed_anything) for one string.

    Every phone number is removed, including the emergency numbers: the model is
    never the source of a number, so a number can never land on the wrong body.
    """
    if not isinstance(text, str):
        return text, False
    removed = False

    def _sub(m):
        nonlocal removed
        if _looks_like_phone(m.group(0)):
            removed = True
            return ""
        return m.group(0)

    def _sub_short(m):
        nonlocal removed
        if _NOT_PHONE_BEFORE.search(m.string[: m.start()]) or _NOT_PHONE_AFTER.match(m.string[m.end():]):
            return m.group(0)
        removed = True
        return ""

    out = _STAR_NUMBER.sub(_sub, text)
    out = _LONG_NUMBER.sub(_sub, out)
    out = _DIRECTORY_NUMBER.sub(_sub_short, out)
    if removed:
        out = re.sub(r"\(\s*\)", "", out)
        # dangling Hebrew prefix left behind, e.g. "התקשרו ל-" or "או"
        out = re.sub(r"(?<![\u05d0-\u05ea])[לבו]-(?=\s|[,.;:]|$)", "", out)
        out = re.sub(r"(?<![\u05d0-\u05ea])או\s*(?=[,.;:]|$)", "", out)
        # dangling cue word left behind, e.g. "פנו למשטרה בטלפון ."
        out = re.sub(
            r"(?<![\u05d0-\u05ea])(?:בטלפון|בטל'|טלפון|טל'|חייגו|חייג|התקשרו|התקשר|במספר|למספר)"
            r"\s*(?=[,.;:)]|$)",
            "",
            out,
        )
        out = re.sub(r"[ \t]{2,}", " ", out)
        out = re.sub(r"\s+([,.;:!?)])", r"\1", out)
        out = re.sub(r"[:\-–—]\s*([,.;]|$)", r"\1", out).strip()
    return out, removed


# ---------------------------------------------------------------------------
# Contact directory: the app, not the model, attaches the phone number
# ---------------------------------------------------------------------------
def _norm_contact(text: str) -> str:
    """Fold quote marks and final letters so 'מד״א' and 'מדא' match the same entry."""
    t = _strip_niqqud(str(text or ""))
    return re.sub(r"[\"\'״׳\u2018-\u201d]", "", t)


_DIRECTORY = [
    {
        **e,
        "norm_keywords": [_norm_contact(k) for k in e["keywords"]],
        "norm_exclude": [_norm_contact(k) for k in e.get("exclude", [])],
    }
    for e in T.CONTACT_DIRECTORY
]


def match_contact(name: str, employment: bool = False):
    """Return the directory entry whose keywords appear in this body's name.

    An entry's "exclude" words block the match, so a different body with a similar
    name (e.g. משרד העבודה והרווחה) never gets another body's number.
    """
    norm = _norm_contact(name)
    if not norm:
        return None
    if employment and P.is_old_labour_name(name):
        return next(e for e in _DIRECTORY if e["label"] == T.LABOUR_BODY)
    for entry in _DIRECTORY:
        if any(k and k in norm for k in entry["norm_exclude"]):
            continue
        if any(k and k in norm for k in entry["norm_keywords"]):
            return entry
    return None


def fix_contacts(raw_contacts: list, employment: bool = False) -> list:
    """Build who_to_contact: a known body gets its own number and link from the
    directory, anything else gets neither. A body named twice is listed once."""
    out, listed = [], {}
    for c in raw_contacts:
        if not isinstance(c, dict):
            text = strip_phones(c)[0]
            if str(text).strip():
                out.append({"name": str(text).strip(), "how": "", "why": ""})
            continue
        name = str(c.get("name", "")).strip()
        entry = match_contact(name, employment)  # matched on the model's raw name, before stripping
        why = strip_phones(c.get("why", ""))[0]
        if entry:
            known = listed.get(entry["label"])
            if known:
                known["why"] = known["why"] or why
                continue
            phone, link = entry.get("phone"), entry.get("link")
            how = f"בטלפון {phone}" if phone else "" if link else T.CONTACT_HOW_FALLBACK
            contact = {"name": entry["label"], "how": how, "why": why}
            if link:
                contact["link"] = link
            listed[entry["label"]] = contact
            out.append(contact)
            continue
        how, removed = strip_phones(c.get("how", ""))
        how = str(how).strip()
        if P.is_profession(name):
            how = ""
        elif removed or not how:
            how = T.CONTACT_HOW_FALLBACK
        clean_name = strip_phones(name)[0].strip()
        if clean_name or why:
            out.append({"name": clean_name, "how": how, "why": why})
    return out


# ---------------------------------------------------------------------------
# The age-12 rule may never be applied to an adult (enforced in code)
# ---------------------------------------------------------------------------
# Grown-ups who appear in these stories. A parent or teacher is never a minor.
ADULT_WORDS = [
    "אבא", "אב", "אמא", "אם", "הורה", "הורים", "אפוטרופוס",
    "מורה", "מדריך", "מדריכה", "מאמן", "מאמנת", "יועץ", "יועצת",
    "מעסיק", "מעסיקה", "מנהל", "מנהלת", "שוטר", "שוטרת", "מבוגר", "מבוגרת",
]
_ADULT_ALT = "|".join(sorted((re.escape(w) for w in ADULT_WORDS), key=len, reverse=True))
_CHILD_ALT = "ילד|ילדה|ילדים|קטין|קטינה|קטינים|קטינות|נער|נערה|תלמיד|תלמידה"
_AGE_RULE = re.compile(r"(?:מתחת ל|מ)?גיל\s*12")

# "הילד והאב" / "הילד או האבא" right before an age-12 sentence: drop the adult.
_PAIR_CHILD_FIRST = re.compile(
    rf"((?:ה?(?:{_CHILD_ALT}))\w*)\s*(?:,\s*)?(?:ו|או)\s*(ה?(?:{_ADULT_ALT}))\b"
)
_PAIR_ADULT_FIRST = re.compile(
    rf"(?:ה?(?:{_ADULT_ALT}))\b\s*(?:,\s*)?(?:ו|או)\s*((?:ה?(?:{_CHILD_ALT}))\w*)"
)
_NEAR = 70  # how far after the pair the age-12 rule still counts as the same sentence


def _is_adult(who: str) -> bool:
    words = re.findall(r"[א-ת]+", _strip_niqqud(str(who or "")))
    for w in words:
        bare = w[1:] if w[:1] == "ה" and len(w) > 2 else w
        if bare in ADULT_WORDS:
            return True
    return False


def drop_adult_from_age_rule(text):
    """Remove an adult from a sentence that applies the under-12 rule to them."""
    if not isinstance(text, str) or not _AGE_RULE.search(text):
        return text

    collapsed = []

    def _pair(m, keep_group):
        tail = m.string[m.end(): m.end() + _NEAR]
        if _AGE_RULE.search(tail):
            collapsed.append(m.end(keep_group))
            return m.group(keep_group)
        return m.group(0)

    out = _PAIR_CHILD_FIRST.sub(lambda m: _pair(m, 1), text)
    collapsed.clear()
    out = _PAIR_ADULT_FIRST.sub(lambda m: _pair(m, 1), out)
    if collapsed or _PAIR_CHILD_FIRST.search(text):
        out = _singularize_after(out)
    return re.sub(r"[ \t]{2,}", " ", out).strip()


# Two people became one, so the plural that followed them has to follow suit.
_PLURAL_FIX_M = {
    "קטינים": "קטין", "ילדים": "ילד", "הם": "הוא", "נושאים": "נושא",
    "אחראים": "אחראי", "חשופים": "חשוף", "עלולים": "עלול", "יהיו": "יהיה",
}
_PLURAL_FIX_F = {
    "קטינים": "קטינה", "ילדים": "ילדה", "הם": "היא", "נושאים": "נושאת",
    "אחראים": "אחראית", "חשופים": "חשופה", "עלולים": "עלולה", "יהיו": "תהיה",
}
_PLURAL_RE = re.compile(r"(?<![א-ת])(" + "|".join(_PLURAL_FIX_M) + r")(?![א-ת])")
_FEMININE = re.compile(r"(?<![א-ת])ה?(?:ילדה|קטינה|נערה|תלמידה|בת)(?![א-ת])")


def _singularize_after(text: str) -> str:
    """Fix the plural agreement left behind when an adult was dropped from a pair."""
    out = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if not _AGE_RULE.search(sentence):
            out.append(sentence)
            continue
        table = _PLURAL_FIX_F if _FEMININE.search(sentence) else _PLURAL_FIX_M
        out.append(_PLURAL_RE.sub(lambda m: table[m.group(1)], sentence))
    return " ".join(out)


def fix_adult_ages(data: dict) -> dict:
    """Keep the under-12 rule away from adults, in the people list and in free text."""
    clean = dict(data)
    for key in ("short_answer", "law_explanation", "uncertainty"):
        clean[key] = drop_adult_from_age_rule(clean.get(key))
    clean["steps"] = [drop_adult_from_age_rule(s) for s in _as_list(clean.get("steps"))]

    people = []
    for p in _as_list(clean.get("people")):
        if isinstance(p, dict) and _is_adult(p.get("who")):
            p = dict(p)
            pos = str(p.get("legal_position") or "")
            kept = [
                part for part in re.split(r"\s*[;.]\s*", pos)
                if part and not _AGE_RULE.search(part)
            ]
            p["legal_position"] = "; ".join(kept) if kept else pos
        elif isinstance(p, dict):
            p = {k: drop_adult_from_age_rule(v) for k, v in p.items()}
        else:
            p = drop_adult_from_age_rule(p)
        people.append(p)
    clean["people"] = people
    return clean


# ---------------------------------------------------------------------------
# A police complaint is an option, never an instruction (enforced in code)
# ---------------------------------------------------------------------------
_COMPLAINT = re.compile(r"(?:משטרה|תלונה|להתלונן|תלונת)")
_ALREADY_OPTIONAL = re.compile(r"^\s*(?:אפשר|אפשרות|ניתן|כדאי לשקול|יש אפשרות|אם רוצים|אתם יכולים|את יכולה|אתה יכול)")
_INFINITIVE = re.compile(r"^\s*ל[א-ת]{2,}")
PARENTS_NOTE = "אם הנפגע או הנפגעת קטינים, בדרך כלל ההורים מחליטים על כך יחד איתם."


# An obligation to go to the police, turned into the option it really is.
_MUST_TO_MAY = {
    "צריך": "יכול", "צריכה": "יכולה", "צריכים": "יכולים", "צריכות": "יכולות",
    "חייב": "יכול", "חייבת": "יכולה", "חייבים": "יכולים", "חייבות": "יכולות",
    "מומלץ": "אפשר", "יש": "אפשר", "עליך": "אפשר", "עליכם": "אפשר", "עליכן": "אפשר",
}
_MUST_COMPLAIN = re.compile(
    r"(?<![א-ת])(" + "|".join(_MUST_TO_MAY) + r")\s+"
    r"(ל(?:דווח|הגיש|התלונן|פנות|הזמין)[^.,;]{0,40}?(?:משטרה|תלונה))"
)


def soften_complaints(text):
    """"צריך לדווח למשטרה" is an obligation the law does not impose — make it an option."""
    if not isinstance(text, str):
        return text
    return _MUST_COMPLAIN.sub(lambda m: f"{_MUST_TO_MAY[m.group(1)]} {m.group(2)}", text)


def fix_complaint_steps(steps: list, has_minor: bool) -> list:
    """Turn "להגיש תלונה במשטרה" into "אפשר להגיש תלונה במשטרה", and add the
    parents note when a minor is involved."""
    out = []
    for s in steps:
        text = soften_complaints(str(s).strip())
        if text and _COMPLAINT.search(text):
            if _INFINITIVE.match(text) and not _ALREADY_OPTIONAL.match(text):
                text = "אפשר " + text.lstrip()
            if has_minor and PARENTS_NOTE not in text:
                text = text.rstrip()
                if not text.endswith((".", "!", "?")):
                    text += "."
                text += " " + PARENTS_NOTE
        out.append(text)
    return out


def sanitize_answer(data: dict, has_minor: bool = False, employment: bool = False) -> dict:
    """Remove every phone number and web address from the model's text and rebuild who_to_contact."""
    data = P.strip_urls({**data, "uncertainty": P.as_text(data.get("uncertainty"))})
    if employment:
        data = P.update_labour_names(data)
    clean = fix_adult_ages(data)
    for key in ("short_answer", "law_explanation", "uncertainty"):
        clean[key] = strip_english(soften_complaints(strip_phones(clean.get(key))[0]))
    steps = [P.fix_imperative(strip_english(strip_phones(s)[0])) for s in _as_list(clean.get("steps"))]
    clean["steps"] = fix_complaint_steps(steps, has_minor)

    people = []
    for p in _as_list(clean.get("people")):
        if isinstance(p, dict):
            p = {k: strip_english(strip_phones(v)[0]) for k, v in p.items()}
        else:
            p = strip_english(strip_phones(p)[0])
        people.append(p)
    clean["people"] = people

    clean["who_to_contact"] = fix_contacts(_as_list(clean.get("who_to_contact")), employment)
    return clean


# ---------------------------------------------------------------------------
# Section references: the model must cite as [n], never as "סעיף X"
# ---------------------------------------------------------------------------
_DROP = "\x00"  # marks a reference to a section we did not provide
_SECTION_REF = re.compile(
    r"(?:סעיפים|סעיף|ס')\s*"
    r"(\d+[א-ת]{0,3})"
    r"(?:\s*\(\s*[^()]{1,8}\s*\))?"          # sub-clause, e.g. 378(א)
    r"(?:\s+ל?(?:חוק|פקודת|תקנות)[^,.;:)\]]{0,40})?"  # "... לחוק העונשין"
)
# A sub-clause with no section number, e.g. "לפי סעיף (ב)(1) של החוק": means nothing to the reader.
_BARE_CLAUSE = re.compile(
    r",?\s*(?:לפי |על[- ]פי )?ב?סעיף(?: קטן)?\s*(?:\(\s*[^()]{1,4}\s*\)\s*)+(?:(?:של|ל)\s?ה?חוק)?"
)
_WRAPPED_DROP = re.compile(r"\(\s*(?:לפי|על[- ]פי|בהתאם ל|ראו|ראה)?\s*" + _DROP + r"\s*\)")
_WRAPPED_CITE = re.compile(
    r"\(\s*(?:לפי|על[- ]פי|בהתאם ל|ראו|ראה)?\s*((?:\[\d+\])+)\s*\)"
)


def _norm_section_number(value) -> str:
    return re.sub(r"[\s\"'״׳]", "", str(value or "")).translate(_FINALS)


def apply_section_refs(data: dict, sources: list):
    """Turn any "סעיף X" the model wrote into [n], or drop it if we have no such source."""
    by_num = {}
    for s in sources:
        by_num.setdefault(_norm_section_number(s["section_number"]), []).append(s)
    used = set()

    def fix_text(text: str) -> str:
        if "סעיף" not in text and "ס'" not in text:
            return text

        def sub(m):
            cands = by_num.get(_norm_section_number(m.group(1)), [])
            if len(cands) > 1:
                named = [c for c in cands if _short_law(c["law_title"]) in m.group(0)]
                cands = named or cands
            if not cands:
                return _DROP
            used.add(cands[0]["n"])
            return f"[{cands[0]['n']}]"

        out = _BARE_CLAUSE.sub(" ", _SECTION_REF.sub(sub, text))
        out = _WRAPPED_DROP.sub("", out)
        out = _WRAPPED_CITE.sub(r"\1", out)
        out = re.sub(r"(?:לפי|על[- ]פי|בהתאם ל|ראו|ראה)\s*" + _DROP, "", out)
        out = re.sub(r"\sב?" + _DROP, "", out)
        out = out.replace(_DROP, "")
        out = re.sub(r"\(\s*(?:לפי|על[- ]פי|בהתאם ל)?\s*\)", "", out)
        out = re.sub(r"[ \t]+([,.;:!?)])", r"\1", out)
        out = re.sub(r"[ \t]{2,}", " ", out)
        return out.strip()

    def walk(v):
        if isinstance(v, str):
            return fix_text(v)
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        return v

    clean = {k: (v if k == "sources" else walk(v)) for k, v in data.items()}
    return clean, used


def _short_law(title: str) -> str:
    return re.split(r",\s*(?:ה?תש|\d{4})", title)[0].strip()


# ---------------------------------------------------------------------------
# Citations: keep only [n] for sources we actually provided
# ---------------------------------------------------------------------------
_CITATION = re.compile(r"\[\s*(\d+(?:\s*[,،]\s*\d+)*)\s*\]")


def clean_citations(text, valid: set):
    """Return (text, used_numbers). Removes [n] whose n was not provided."""
    if not isinstance(text, str):
        return text, set()
    used = set()

    def _sub(m):
        nums = [int(x) for x in re.findall(r"\d+", m.group(1))]
        keep = [n for n in nums if n in valid]
        used.update(keep)
        return "".join(f"[{n}]" for n in keep)

    out = _CITATION.sub(_sub, text)
    # the model sometimes invents bracket tokens like "[verified]" or "[החוק בישראל]"
    out = re.sub(r"\s*\[(?![\d\s,]*\])[^\[\]]{1,60}\]", "", out)
    out = re.sub(r"(?<![א-ת])(?:לפי|על[- ]פי|בהתאם ל)\s*(?=[,.;:)]|$)", "", out)
    out = re.sub(r"[ \t]+([,.;:])", r"\1", out)
    out = re.sub(r"[ \t]{2,}", " ", out).strip()
    return out, used


def apply_citations(data: dict, valid: set):
    """Clean citations in every text field. Returns (data, used_numbers)."""
    used = set()

    def fix(v):
        if isinstance(v, str):
            out, u = clean_citations(v, valid)
            used.update(u)
            return out
        if isinstance(v, list):
            return [fix(x) for x in v]
        if isinstance(v, dict):
            return {k: fix(x) for k, x in v.items()}
        return v

    clean = {k: (v if k == "sources" else fix(v)) for k, v in data.items()}
    for n in _as_list(data.get("sources")):
        try:
            if int(n) in valid:
                used.add(int(n))
        except (TypeError, ValueError):
            continue
    return clean, used


def finalize_answer(data: dict, retrieval: dict, self_harm: bool = False, question: str = "") -> tuple:
    """Every code step between the model's JSON and the page.

    Returns (data, cited sources, uncited sources, Kol Zchut search words).
    """
    sources, plan = retrieval["sources"], retrieval["plan"]
    check = retrieval.get("check") or {}
    data = {k: v for k, v in data.items() if k != "covered"}
    data, _ = apply_section_refs(data, sources)
    data, _ = apply_citations(data, {s["n"] for s in sources})
    data = P.detach_citations(data)
    has_minor = any(p.get("age_group") in ("minor", "unknown") for p in plan.get("people", []))
    data = sanitize_answer(data, has_minor, P.is_employment(plan, sources))
    data = P.fix_citation_wording(P.fix_number_gender(P.fix_under_12(P.remove_unfit(data, check))))
    sources = [{**s, "open": check.get(s["n"], {}).get("status") == "depends"} for s in sources]
    data = P.require_defence_condition(data, {s["n"]: s["text"] for s in sources if s["open"]})
    if question:
        for p in data["people"]:
            if isinstance(p, dict) and p.get("who"):
                p["who"] = P.own_words_label(p["who"], question)

        data["people"] = P.describe_harmed(
            data["people"], plan.get("people", []),
            [s for s in sources if check.get(s["n"], {}).get("status") != "does_not_apply"])
    # A refusal, an off-topic question or a self-harm message gets no legal extras.
    words = []
    if not self_harm and (P.as_text(data.get("law_explanation")) or data["steps"]):
        def clean(texts):
            return [s for s in (strip_english(strip_phones(t)[0]) for t in P.strip_urls(texts)) if s]

        usable = {
            s["n"]: W.readable_text(s) for s in sources
            if check.get(s["n"], {}).get("status") != "does_not_apply"
        }
        data = P.require_quantity_sources(data, usable, question)
        check = {n: {**c, "missing": clean(c["missing"])} for n, c in check.items()}
        fitting = [s for s in sources if s["n"] in usable]
        unanswered = P.uncovered_questions(plan.get("sub_questions", []), fitting) if check else retrieval["unanswered"]
        data["uncertainty"] = P.drop_false_gaps(data["uncertainty"], plan.get("sub_questions", []), unanswered)
        data["uncertainty"] = P.compose_uncertainty(
            data["uncertainty"], clean(P.key_unknowns(plan, fitting, question)), check, clean(unanswered))
        words = clean(plan.get("search_words", []))
    data = P.finish(data, [s for s in sources if check.get(s["n"], {}).get("status") != "does_not_apply"], question)
    # Last: the steps above may remove a citation, and that must not leave a gap.
    data, cited, uncited = P.renumber_citations(data, sources)
    return data, cited, uncited, words


def rules_to_quote(retrieval: dict, question: str) -> list:
    """[(source, verbatim parts)] for the fitting sections that must appear in the answer: the main
    section of every sub-question, or the first one tied to it when the main one does not fit."""
    check = retrieval.get("check") or {}
    fitting = [s for s in retrieval["sources"] if check.get(s["n"], {}).get("status") in ("applies", "depends")]
    needed = []
    for i in range(1, len(retrieval["plan"].get("sub_questions", [])) + 1):
        tied = [s for s in fitting if i in s.get("answers", [])]
        needed += [s for s in [s for s in tied if i in s.get("anchor", [])] or tied[:1] if s not in needed]
    ages = W.mentioned_ages(question)
    return [(s, W.main_rule(s, ages)) for s in needed]


def complete_answer(data: dict, retrieval: dict, self_harm: bool, question: str) -> tuple:
    """Everything between the model's JSON and render_answer. The quotes and the limits come after
    the check: they make up for a citation that it removed, and nothing edits the law's words."""
    result = finalize_answer(data, retrieval, self_harm, question)
    result = F.verify_answer(result, question, retrieval["plan"].get("people", []))
    if self_harm or not (P.as_text(result[0].get("law_explanation")) or result[0]["steps"]):
        return result
    result = P.add_quoted_rules(result, rules_to_quote(retrieval, question))
    return P.state_limits(result, {s["n"]: W.whole_text(s) for s in result[1]}, W.mentioned_ages(question))


def _as_list(value) -> list:
    if isinstance(value, list):
        return value
    if value in (None, ""):
        return []
    return [value]


_CITE_TOKEN = re.compile(r"\s*\[(\d+)\]")


def esc_cited(value, by_n: dict) -> str:
    """Escape model text and turn every [n] into a link to that source, set apart from the
    word before it but on the same line."""
    out = esc(value)

    def _sub(m):
        s = by_n.get(int(m.group(1)))
        if not s:
            return m.group(0)
        url = html.escape(s["url"], quote=True)
        return f'&nbsp;<a class="gm-cite" href="{url}" target="_blank" rel="noopener">[{m.group(1)}]</a>'

    return _CITE_TOKEN.sub(_sub, out)


def source_label(s: dict, numbered: bool = True) -> str:
    label = f"{s['law_title']} — {s['section_label']}"
    if s["section_title"]:
        label += f": {s['section_title']}"
    return f"[{s['n']}] {label}" if numbered else label


def _source_items(sources: list, numbered: bool = True) -> str:
    return "".join(
        f'<li><a href="{html.escape(s["url"], quote=True)}" target="_blank" rel="noopener">'
        f"{esc(source_label(s, numbered))}</a></li>"
        for s in sources
    )


def render_sources(cited: list, uncited: list, search_words: list) -> None:
    if cited:
        body = f'<ul class="gm-sources">{_source_items(cited)}</ul>'
    else:
        body = f"<p>{esc(NO_CITED_TEXT if uncited else NO_SOURCES_TEXT)}</p>"
    if cited or uncited:
        body += f'<p class="gm-attrib">{esc(ATTRIBUTION)}</p>'
    link = P.kolzchut_link(search_words)
    if link:
        body += (
            f'<p class="gm-sources">{esc(T.KOLZCHUT_LABEL)} '
            f'<a href="{html.escape(link[1], quote=True)}" target="_blank" rel="noopener">{esc(link[0])}</a></p>'
        )
    box("gm-section", body, "מקורות")
    if cited:
        with st.expander("📖 הנוסח המלא של הסעיפים"):
            for s in cited:
                st.markdown(
                    f'<div class="gm-lawtext"><b>{esc(source_label(s))}</b><br>{esc(s["text"])}</div>',
                    unsafe_allow_html=True,
                )
    if uncited:
        with st.expander("סעיפים נוספים שנבדקו"):
            st.markdown(
                f'<ul class="gm-sources">{_source_items(uncited, numbered=False)}</ul>',
                unsafe_allow_html=True,
            )


def render_answer(data: dict, cited: list, uncited: list, search_words: list) -> None:
    by_n = {s["n"]: s for s in cited}

    short = data.get("short_answer")
    if short:
        box("gm-short", esc_cited(short, by_n), "בשורה אחת")

    explanation = data.get("law_explanation")
    people_items = []
    for p in _as_list(data.get("people")):
        if isinstance(p, dict):
            who = esc_cited(p.get("who"), by_n)
            pos = esc_cited(p.get("legal_position"), by_n)
            if who or pos:
                people_items.append(f"<li><b>{who}</b>{' — ' + pos if pos else ''}</li>")
        elif str(p).strip():
            people_items.append(f"<li>{esc_cited(p, by_n)}</li>")
    quotes = "".join(
        f'<div class="gm-quote"><span class="gm-quote-lead">{esc(q["lead"])}</span><br>'
        f'{esc(chr(34) + q["text"] + chr(34))}{esc_cited(q["cite"], by_n)}</div>'
        for q in _as_list(data.get("law_quotes")))
    if explanation or people_items or quotes:
        body = f"<p>{esc_cited(explanation, by_n)}</p>" if explanation else ""
        if people_items:
            body += f"<ul>{''.join(people_items)}</ul>"
        if quotes:
            body += f'<div class="gm-quotes"><span class="gm-quotes-title">{esc(T.QUOTES_TITLE)}</span>{quotes}</div>'
        box("gm-section", body, "מה החוק אומר")

    steps = [s for s in _as_list(data.get("steps")) if str(s).strip()]
    if steps:
        lis = "".join(f"<li>{esc_cited(s, by_n)}</li>" for s in steps)
        box("gm-section", f"<ol>{lis}</ol>", "מה אפשר לעשות")

    contacts = _as_list(data.get("who_to_contact"))
    if contacts:
        lis = []
        for c in contacts:
            if isinstance(c, dict):
                name, how, why = esc_cited(c.get("name"), by_n), esc(c.get("how")), esc_cited(c.get("why"), by_n)
                line = f'<span class="gm-contact-name">{name}</span>'
                if how:
                    line += f" — {how}"
                if c.get("link"):  # set only from CONTACT_DIRECTORY
                    url = html.escape(c["link"], quote=True)
                    line += f' — <a href="{url}" target="_blank" rel="noopener">{esc(T.CONTACT_LINK_TEXT)}</a>'
                if why:
                    line += f"<br><small>{why}</small>"
            else:
                line = esc(c)
            lis.append(f"<li>{line}</li>")
        box("gm-section", f"<ul>{''.join(lis)}</ul>", "למי פונים")

    uncertainty = P.as_text(data.get("uncertainty"))
    if uncertainty:
        lis = "".join(f"<li>{esc_cited(line, by_n)}</li>" for line in uncertainty.split("\n") if line.strip())
        box("gm-uncertain", f"<ul>{lis}</ul>", "מה לא בטוח")

    render_sources(cited, uncited, search_words)


# ---------------------------------------------------------------------------
# Temporary source connectivity check
# ---------------------------------------------------------------------------
def connectivity_check() -> None:
    headers = {"User-Agent": USER_AGENT}
    st.markdown("**ויקיטקסט (ספר החוקים הפתוח)**")
    try:
        r = requests.get(
            WIKISOURCE_API,
            headers=headers,
            params={
                "action": "query",
                "list": "search",
                "srsearch": "חוק העונשין תקיפה",
                "srlimit": 3,
                "format": "json",
            },
            timeout=15,
        )
        st.text(f"HTTP status: {r.status_code}")
        try:
            titles = [h.get("title", "") for h in r.json().get("query", {}).get("search", [])]
            st.text("תוצאות:\n" + ("\n".join(titles) if titles else "(אין תוצאות)"))
        except ValueError:
            st.text("התשובה אינה JSON: " + r.text[:200])
    except Exception as e:
        st.text(f"שגיאה: {type(e).__name__}: {e}")


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
st.markdown('<h1 class="gm-title">⚖️ ג\'מי משפט</h1>', unsafe_allow_html=True)
st.markdown('<p class="gm-sub">מידע משפטי כללי בעברית פשוטה</p>', unsafe_allow_html=True)
box("gm-beta", esc(T.BETA_BANNER))
box(
    "gm-disclaimer",
    esc("ג'מי משפט נותן מידע משפטי כללי בלבד, והוא לא עורך דין. רק עורך דין מוסמך רשאי לתת ייעוץ משפטי."),
)
st.markdown(
    '<p class="gm-note">אל תכתבו שמות מלאים, מספרי תעודת זהות או פרטים מזהים.</p>',
    unsafe_allow_html=True,
)


def fill_question(text: str) -> None:
    """An example only fills the box. The reader sends it, so a click costs no requests."""
    st.session_state["question"] = text


st.markdown(f'<p class="gm-examples-title">{esc(T.EXAMPLES_TITLE)}</p>', unsafe_allow_html=True)
with st.container(key="gm_examples"):
    for label, example in T.EXAMPLES:
        st.button(label, on_click=fill_question, args=(example,), use_container_width=True)

question = st.text_area(
    "מה קרה? תארו את המצב במילים שלכם",
    max_chars=MAX_CHARS,
    placeholder="מה עושים כש... / האם זה חוקי ש...",
    height=140,
    key="question",
)

if st.button("קבלו תשובה", type="primary", use_container_width=True, key="gm_submit"):
    q = normalize_question(question)
    if not q:
        st.warning("נראה שעוד לא כתבתם שאלה. ספרו לנו במשפט או שניים מה קרה, ונשתדל לעזור 🙂")
    else:
        flags = detect_emergency(q)
        is_emergency = any(flags.values())
        if is_emergency:
            render_emergency(flags)  # shown first, even if Groq fails later

        if not llm_have_key():
            st.error("חסר מפתח הגישה לשירות התשובות (GROQ_API_KEY). יש להוסיף אותו בהגדרות ה-Secrets של האפליקציה.")
        else:
            raw = data = result = problem = None
            with st.status(T.PROGRESS[0], expanded=True) as status:
                shown = [T.PROGRESS[0]]

                def next_step(i: int) -> None:
                    st.markdown(f"✓ {shown[-1].rstrip('…')}")
                    shown.append(T.PROGRESS[i])
                    status.update(label=T.PROGRESS[i], expanded=True)

                retrieval = W.retrieve(q, on_check=lambda: next_step(1))
                sources, usable = retrieval["sources"], W.fitting_sources(retrieval)
                next_step(2)
                try:
                    raw = ask_groq(
                        q,
                        is_emergency,
                        T.PROMPT_VERSION,
                        "\n\n".join(filter(None, [
                            W.format_sources_for_prompt(usable, q),
                            W.format_open_conditions(retrieval.get("check") or {}),
                            W.format_sub_questions(retrieval["plan"].get("sub_questions", []), usable),
                        ])),
                        W.format_people_for_prompt(retrieval["plan"].get("people", [])),
                    )
                except RateLimited:
                    problem = st.warning, "המכסה החינמית התמלאה לרגע. נסו שוב בעוד דקה."
                except Exception:
                    problem = st.error, "משהו השתבש בקבלת התשובה. נסו שוב בעוד רגע."
                if raw is not None:
                    data = parse_answer(raw)
                    if data is not None:
                        next_step(3)
                        result = complete_answer(data, retrieval, flags["self_harm"], q)
                failed = not (raw or "").strip()
                status.update(label=T.PROGRESS_FAILED if failed else T.PROGRESS_DONE,
                              state="error" if failed else "complete", expanded=False)
            if problem:
                problem[0](problem[1])

            if raw is not None:
                if result is not None:
                    render_answer(*result)
                elif raw.strip():
                    text = clean_citations(P.strip_urls(strip_phones(raw)[0]), {s["n"] for s in usable})[0]
                    data, cited, uncited = P.renumber_citations({"law_explanation": text}, sources)
                    box("gm-raw", esc(data["law_explanation"]))
                    render_sources(cited, uncited, [])
                else:
                    st.error("התקבלה תשובה ריקה. נסו שוב בעוד רגע.")
                box("gm-final", esc(FINAL_NOTE))

if st.query_params.get("debug") == "1":
    st.markdown("<br>", unsafe_allow_html=True)
    with st.expander("🔧 בדיקת חיבור למקורות (זמני)"):
        if st.button("בדוק חיבור"):
            connectivity_check()
