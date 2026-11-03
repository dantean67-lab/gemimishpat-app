"""Gemi Mishpat (ג'מי משפט) — Stage 1: app shell, safety layer, structured Groq answer."""

import html
import json
import re

import requests
import streamlit as st

import config_texts as T
import sources_wikisource as W
from llm import RateLimited, chat_json

st.set_page_config(page_title="ג'מי משפט", page_icon="⚖️", layout="centered")

MODEL = "openai/gpt-oss-120b"
MAX_CHARS = 1000
USER_AGENT = (
    "GemiMishpat/0.1 (https://gemimishpat.streamlit.app; "
    "https://github.com/dantean67-lab/gemimishpat-app)"
)
KOLZCHUT_TEST_URL = "https://www.kolzchut.org.il/he/הגשת_בקשה_לסיוע_המשפטי_ממשרד_המשפטים"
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
.gm-uncertain { background: #262a30; border: 1px solid #555c66; color: #c3c8d0; font-size: 0.92rem; }
.gm-raw { background: #1e1e1e; border: 1px solid #444; color: #ddd; white-space: pre-wrap; }
.gm-final { background: #1d2b22; border: 1px solid #3c7a52; color: #dcefe2; font-size: 0.95rem; }
.gm-contact-name { font-weight: 700; }
.gm-sources a { color: #8cc8ff; text-decoration: none; }
.gm-sources a:hover { text-decoration: underline; }
.gm-attrib { font-size: 0.8rem; opacity: 0.7; margin: 0.5rem 0 0 0; }
.gm-lawtext { direction: rtl; text-align: right; line-height: 1.7; margin-bottom: 0.9rem; font-size: 0.93rem; }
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
    "reasoning_effort": "low",
    "max_completion_tokens": 1800,
    "response_format": {"type": "json_object"},
}


@st.cache_data(ttl=24 * 60 * 60, show_spinner=False)
def ask_groq(normalized_question: str, is_emergency: bool, prompt_version: str, sources_text: str) -> str:
    """Return the model's raw text. Errors raise (and are therefore not cached).

    prompt_version and sources_text are part of the cache key, so a changed prompt or
    different retrieved sources never reuse an old answer.
    """
    user_msg = (
        f"is_emergency: {'true' if is_emergency else 'false'}\n"
        f"question: {normalized_question}\n\n"
        f"{sources_text}"
    )
    messages = [
        {"role": "system", "content": T.SYSTEM_PROMPT},
        {"role": "user", "content": user_msg},
    ]
    return chat_json(MODEL, messages, ANSWER_PARAMS)


# ---------------------------------------------------------------------------
# Rendering the answer
# ---------------------------------------------------------------------------
NO_SOURCES_TEXT = "לא נמצאו סעיפי חוק רלוונטיים. התשובה כללית בלבד."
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
CONTACT_HOW_FALLBACK = "דרך האתר הרשמי של הגוף"


def _looks_like_phone(match_text: str) -> bool:
    digits = re.sub(r"\D", "", match_text)
    if digits in T.ALLOWED_PHONES:
        return False
    if match_text.startswith("*"):
        return True
    groups = re.split(r"[ \-\u2010-\u2013]", match_text)
    if len(groups) == 1 or re.search(r"[\-\u2010-\u2013]", match_text):
        return True
    # Space-separated only: treat as a phone only if it starts like one (0x / 1-700 style),
    # so a run of separate numbers like "15 8 2026" is left alone.
    return groups[0].startswith("0") or (groups[0] == "1" and len(groups) > 1 and groups[1][:1] in "5789")


def strip_phones(text):
    """Return (clean_text, removed_anything) for one string."""
    if not isinstance(text, str):
        return text, False
    removed = False

    def _sub(m):
        nonlocal removed
        if _looks_like_phone(m.group(0)):
            removed = True
            return ""
        return m.group(0)

    out = _STAR_NUMBER.sub(_sub, text)
    out = _LONG_NUMBER.sub(_sub, out)
    if removed:
        out = re.sub(r"\(\s*\)", "", out)
        # dangling Hebrew prefix left behind, e.g. "התקשרו ל-" or "או"
        out = re.sub(r"(?<![\u05d0-\u05ea])[לבו]-(?=\s|[,.;:]|$)", "", out)
        out = re.sub(r"(?<![\u05d0-\u05ea])או\s*(?=[,.;:]|$)", "", out)
        out = re.sub(r"[ \t]{2,}", " ", out)
        out = re.sub(r"\s+([,.;:!?)])", r"\1", out)
        out = re.sub(r"[:\-–—]\s*([,.;]|$)", r"\1", out).strip()
    return out, removed


def sanitize_answer(data: dict) -> dict:
    """Remove phone numbers that are not on the allowed list from every text field."""
    clean = dict(data)
    for key in ("short_answer", "law_explanation", "uncertainty"):
        clean[key] = strip_phones(clean.get(key))[0]
    clean["steps"] = [strip_phones(s)[0] for s in _as_list(clean.get("steps"))]

    people = []
    for p in _as_list(clean.get("people")):
        if isinstance(p, dict):
            p = {k: strip_phones(v)[0] for k, v in p.items()}
        else:
            p = strip_phones(p)[0]
        people.append(p)
    clean["people"] = people

    contacts = []
    for c in _as_list(clean.get("who_to_contact")):
        if isinstance(c, dict):
            c = dict(c)
            for k in list(c):
                c[k], removed = strip_phones(c[k])
                if k == "how" and removed:
                    c[k] = CONTACT_HOW_FALLBACK
        else:
            c = strip_phones(c)[0]
        contacts.append(c)
    clean["who_to_contact"] = contacts
    return clean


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


def _as_list(value) -> list:
    if isinstance(value, list):
        return value
    if value in (None, ""):
        return []
    return [value]


def render_sources(sources: list, used: set, status: str) -> None:
    shown = [s for s in sources if s["n"] in used] or sources
    if not shown:
        msg = NO_SOURCES_TEXT
        box("gm-section", esc(msg), "מקורות")
        return
    lis = []
    for s in shown:
        label = f"[{s['n']}] {s['law_title']} — {s['section_label']}"
        if s["section_title"]:
            label += f": {s['section_title']}"
        lis.append(f'<li><a href="{html.escape(s["url"], quote=True)}" target="_blank" rel="noopener">{esc(label)}</a></li>')
    body = f'<ul class="gm-sources">{"".join(lis)}</ul><p class="gm-attrib">{esc(ATTRIBUTION)}</p>'
    box("gm-section", body, "מקורות")
    with st.expander("📖 הנוסח המלא של הסעיפים"):
        for s in shown:
            head = f"[{s['n']}] {s['law_title']} — {s['section_label']}"
            if s["section_title"]:
                head += f": {s['section_title']}"
            st.markdown(
                f'<div class="gm-lawtext"><b>{esc(head)}</b><br>{esc(s["text"])}</div>',
                unsafe_allow_html=True,
            )


def render_answer(data: dict, sources: list, used: set, status: str) -> None:
    short = data.get("short_answer")
    if short:
        box("gm-short", esc(short), "בשורה אחת")

    explanation = data.get("law_explanation")
    people_items = []
    for p in _as_list(data.get("people")):
        if isinstance(p, dict):
            who, pos = esc(p.get("who")), esc(p.get("legal_position"))
            if who or pos:
                people_items.append(f"<li><b>{who}</b>{' — ' + pos if pos else ''}</li>")
        elif str(p).strip():
            people_items.append(f"<li>{esc(p)}</li>")
    if explanation or people_items:
        body = f"<p>{esc(explanation)}</p>" if explanation else ""
        if people_items:
            body += f"<ul>{''.join(people_items)}</ul>"
        box("gm-section", body, "מה החוק אומר")

    steps = [s for s in _as_list(data.get("steps")) if str(s).strip()]
    if steps:
        lis = "".join(f"<li>{esc(s)}</li>" for s in steps)
        box("gm-section", f"<ol>{lis}</ol>", "מה אפשר לעשות")

    contacts = _as_list(data.get("who_to_contact"))
    if contacts:
        lis = []
        for c in contacts:
            if isinstance(c, dict):
                name, how, why = esc(c.get("name")), esc(c.get("how")), esc(c.get("why"))
                line = f'<span class="gm-contact-name">{name}</span>'
                if how:
                    line += f" — {how}"
                if why:
                    line += f"<br><small>{why}</small>"
            else:
                line = esc(c)
            lis.append(f"<li>{line}</li>")
        box("gm-section", f"<ul>{''.join(lis)}</ul>", "למי פונים")

    render_sources(sources, used, status)

    uncertainty = data.get("uncertainty")
    if isinstance(uncertainty, str) and uncertainty.strip():
        box("gm-uncertain", esc(uncertainty), "מה לא בטוח")


# ---------------------------------------------------------------------------
# Temporary source connectivity check
# ---------------------------------------------------------------------------
def connectivity_check() -> None:
    headers = {"User-Agent": USER_AGENT}
    st.markdown("**כל זכות**")
    try:
        r = requests.get(
            KOLZCHUT_TEST_URL,
            headers={**headers, "Accept": "text/markdown"},
            timeout=15,
        )
        st.text(f"HTTP status: {r.status_code}\nContent-Type: {r.headers.get('Content-Type', '')}")
        st.code(r.text[:300], language=None)
    except Exception as e:
        st.text(f"שגיאה: {type(e).__name__}: {e}")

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
box("gm-beta", esc("🧪 גרסת בדיקה — עדיין אין מקורות מאומתים. אל תסתמכו על התשובות."))
box(
    "gm-disclaimer",
    esc("ג'מי משפט נותן מידע משפטי כללי בלבד, והוא לא עורך דין. רק עורך דין מוסמך רשאי לתת ייעוץ משפטי."),
)
st.markdown(
    '<p class="gm-note">אל תכתבו שמות מלאים, מספרי תעודת זהות או פרטים מזהים.</p>',
    unsafe_allow_html=True,
)

question = st.text_area(
    "מה קרה? תארו את המצב במילים שלכם",
    max_chars=MAX_CHARS,
    placeholder="מה עושים כש... / האם זה חוקי ש...",
    height=140,
)

if st.button("קבלו תשובה", type="primary", use_container_width=True):
    q = normalize_question(question)
    if not q:
        st.warning("נראה שעוד לא כתבתם שאלה. ספרו לנו במשפט או שניים מה קרה, ונשתדל לעזור 🙂")
    else:
        flags = detect_emergency(q)
        is_emergency = any(flags.values())
        if is_emergency:
            render_emergency(flags)  # shown first, even if Groq fails later

        try:
            has_key = bool(st.secrets.get("GROQ_API_KEY"))
        except Exception:
            has_key = False

        if not has_key:
            st.error("חסר מפתח הגישה לשירות התשובות (GROQ_API_KEY). יש להוסיף אותו בהגדרות ה-Secrets של האפליקציה.")
        else:
            raw = None
            with st.spinner("🔎 מחפש בספר החוקים הפתוח..."):
                retrieval = W.retrieve(q)
            sources = retrieval["sources"]
            try:
                with st.spinner("✍️ כותב תשובה..."):
                    raw = ask_groq(q, is_emergency, T.PROMPT_VERSION, W.format_sources_for_prompt(sources))
            except RateLimited:
                st.warning("המכסה החינמית התמלאה לרגע. נסו שוב בעוד דקה.")
            except Exception:
                st.error("משהו השתבש בקבלת התשובה. נסו שוב בעוד רגע.")

            if raw is not None:
                data = parse_answer(raw)
                valid = {s["n"] for s in sources}
                if data is not None:
                    data, used = apply_citations(data, valid)
                    render_answer(sanitize_answer(data), sources, used, retrieval["status"])
                elif raw.strip():
                    text, used = clean_citations(strip_phones(raw)[0], valid)
                    box("gm-raw", esc(text))
                    render_sources(sources, used, retrieval["status"])
                else:
                    st.error("התקבלה תשובה ריקה. נסו שוב בעוד רגע.")
                box("gm-final", esc(FINAL_NOTE))

st.markdown("<br>", unsafe_allow_html=True)
with st.expander("🔧 בדיקת חיבור למקורות (זמני)"):
    if st.button("בדוק חיבור"):
        connectivity_check()
