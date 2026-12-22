"""Pure text steps applied to the model's answer after the safety filters in app.py.

No Streamlit and no network here, so everything can be unit-tested directly.
"""

import re
from urllib.parse import quote

import config_texts as T

CITE = re.compile(r"\[(\d+)\]")


# ---------------------------------------------------------------------------
# Citation numbering
# ---------------------------------------------------------------------------
# The order in which the reader meets the parts on the page.
CITED_PARTS = ("short_answer", "law_explanation", "people", "steps", "who_to_contact", "uncertainty")


def _strings(value):
    """Every string inside a value, in display order."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)


def _map_strings(value, fn):
    if isinstance(value, str):
        return fn(value)
    if isinstance(value, list):
        return [_map_strings(v, fn) for v in value]
    if isinstance(value, dict):
        return {k: _map_strings(v, fn) for k, v in value.items()}
    return value


def renumber_citations(data: dict, sources: list) -> tuple:
    """Number citations 1, 2, 3… by first appearance, with no gaps.

    Returns (data, cited sources in that order, sources that were never cited). Only
    citations that appear in the text count. Run this last, after every step that can
    remove text, or a removed citation leaves a gap.
    """
    by_n = {s["n"]: s for s in sources}
    order = {}
    for part in CITED_PARTS:
        for text in _strings(data.get(part)):
            for m in CITE.finditer(text):
                n = int(m.group(1))
                if n in by_n:
                    order.setdefault(n, len(order) + 1)

    def fix(text):
        text = CITE.sub(lambda m: f"[{order[int(m[1])]}]" if int(m[1]) in order else "", text)
        return re.sub(r"(\[\d+\])(?:\s*\1)+", r"\1", text)  # the same source twice in a row

    out = {k: (_map_strings(v, fix) if k in CITED_PARTS else v) for k, v in data.items()}
    cited = [{**by_n[n], "n": new} for n, new in order.items()]
    return out, cited, [s for s in sources if s["n"] not in order]


# ---------------------------------------------------------------------------
# "מה לא בטוח"
# ---------------------------------------------------------------------------
def as_text(value) -> str:
    """The model sometimes returns a list where a string was asked for."""
    return "\n".join(s.strip() for s in _strings(value) if s.strip())


def add_unanswered(uncertainty, sub_questions: list) -> str:
    """Add a line for every practical question with no matching section."""
    lines = [as_text(uncertainty)] + [T.UNANSWERED_LINE.format(q=q) for q in sub_questions]
    return "\n".join(line for line in lines if line)


# ---------------------------------------------------------------------------
# Current names of labour authorities
# ---------------------------------------------------------------------------
_EMPLOYMENT_LAW = re.compile(r"עבודה|עבודת|עובד|שכר|העסק|פיטורי")
_MINISTRY_TAIL = r"(?:,?\s+ו?ה?רווחה(?:\s+והשירותים\s+החברתיים)?)?"


def _names_pattern(names: list) -> re.Pattern:
    alts = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.compile(rf"(?<![א-ת])([ושהבלמכ]{{0,3}}?)(?:{alts}){_MINISTRY_TAIL}(?![א-ת])")


_OLD_NAMES = _names_pattern(T.LABOUR_OLD_NAMES)
_NOT_MINISTER = _names_pattern([n for n in T.LABOUR_OLD_NAMES if not n.startswith("שר ")])
_MINISTER = _names_pattern(["שר העבודה"])


def is_employment(plan: dict, sources: list) -> bool:
    return plan.get("topic") == "employment" or any(
        _EMPLOYMENT_LAW.search(s["law_title"]) for s in sources
    )


def is_old_labour_name(name) -> bool:
    return bool(_OLD_NAMES.search(str(name or "")))


def _swap(pattern: re.Pattern, new_name: str, value):
    # "המפקח" + a definite proper name: the ה goes, other prefixes (ל, ב, ו…) stay.
    return _map_strings(value, lambda s: pattern.sub(lambda m: m[1].replace("ה", "") + new_name, s))


def update_labour_names(data: dict) -> dict:
    """Replace outdated labour-authority names (call only when the topic is employment).

    Where the reader is told whom to turn to, every old name becomes the enforcement
    administration. Elsewhere the minister stays a minister, under the current title:
    the law gives powers to the minister, and handing them to another body would be wrong.
    """
    out = {}
    for key, value in data.items():
        if key in ("steps", "who_to_contact"):
            out[key] = _swap(_OLD_NAMES, T.LABOUR_BODY, value)
        else:
            out[key] = _swap(_MINISTER, "שר העבודה", _swap(_NOT_MINISTER, T.LABOUR_BODY, value))
    return out


# ---------------------------------------------------------------------------
# Links are built by code only
# ---------------------------------------------------------------------------
_URL = re.compile(r"(?:https?://|www\.)\S+|\b[\w-]+(?:\.[\w-]+)*\.(?:gov|org|co|muni|ac)\.il\S*", re.I)


def strip_urls(value):
    """Remove every web address the model wrote."""
    return _map_strings(value, lambda s: _URL.sub("", s).strip() if _URL.search(s) else s)


def kolzchut_link(words: list):
    """Return (keywords, search URL) or None. The app only shows this link; it never opens it."""
    query = " ".join(words[:3]).strip()
    return (query, T.KOLZCHUT_SEARCH_URL.format(query=quote(query, safe=""))) if query else None
