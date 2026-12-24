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
CITED_PARTS = ("short_answer", "law_explanation", "law_quotes", "people", "steps", "who_to_contact", "uncertainty")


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


_CLUSTER = re.compile(r"\[\d+\](?:\s*\[\d+\])+")


def _sorted_cluster(m) -> str:
    """"[5][1][5]" -> "[1][5]"."""
    return "".join(f"[{n}]" for n in sorted({int(n) for n in CITE.findall(m[0])}))


_LETTER_CITE = re.compile(r"(?<![א-ת])(ו?)([בלמהש])[-־]?(?=\[\d+\])")
_LETTER_WORD = {"ב": "בחוק ", "ל": "לחוק ", "מ": "מהחוק ", "ה": "החוק ", "ש": "שבחוק "}


def detach_citations(value):
    """"לפי ההגדרה ב[1]" -> "לפי ההגדרה בחוק [1]"; "תקיפה[1]" -> "תקיפה [1]"."""

    def fix(text):
        text = _LETTER_CITE.sub(lambda m: m[1] + _LETTER_WORD[m[2]], text)
        text = re.sub(r"(?<![א-ת])ו[-־]?(?=\[\d+\])", "", text)  # "[1] ו[2]" -> "[1] [2]"
        return re.sub(r"(?<=[א-ת\d\"״)])(?=\[\d+\])", " ", text)

    return _map_strings(value, fix)


MAX_SHORT_CITATIONS = 3


def limit_citations(text: str, limit: int = MAX_SHORT_CITATIONS) -> str:
    """At most `limit` different sources. Each sentence keeps its first one before any gets
    a second; the explanation below still cites the rest."""
    per_sentence = [list(dict.fromkeys(CITE.findall(s))) for s in split_sentences(text)]
    keep = []
    for place in range(max(map(len, per_sentence), default=0)):
        for cites in per_sentence:
            if place < len(cites) and cites[place] not in keep and len(keep) < limit:
                keep.append(cites[place])
    if len({n for c in per_sentence for n in c}) <= limit:
        return text
    text = CITE.sub(lambda m: m[0] if m[1] in keep else "", text)
    return re.sub(r"\s+(?=[.,;:!?]|$)", "", text)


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
        return _CLUSTER.sub(_sorted_cluster, text)

    out = {k: (_map_strings(v, fix) if k in CITED_PARTS else v) for k, v in data.items()}
    cited = [{**by_n[n], "n": new} for n, new in order.items()]
    return out, cited, [s for s in sources if s["n"] not in order]


# ---------------------------------------------------------------------------
# Sentences
# ---------------------------------------------------------------------------
# A sentence keeps the citation that follows its full stop: "זו תקיפה. [1]".
_SENTENCE = re.compile(r"[^\n]*?(?:[.!?;](?:\s*\[\d+\])*(?=\s|$)|(?=\n)|$)")


def split_sentences(text: str) -> list:
    return [s.strip() for s in _SENTENCE.findall(text) if s.strip()]


def split_lines(text: str) -> list:
    """The lines of a text; a citation at the start of a line belongs to the line before it."""
    return [line for line in re.sub(r"\s*\n\s*(?=\[\d+\])", " ", text).split("\n") if line.strip()]


# "If not, …", "in that case …": means nothing without the sentence before it.
_LEANS = re.compile(
    r"ו?(?:(?:אם|במידה ש?ו?) ?(?:לא|כן)(?:\s*[,:–—]|\s+-|\s+ייתכן)|(?:אחרת|לכן|על כן|אז|גם אז|אבל|אך|אולם|עם זאת|לעומת זאת|מצד שני"
    r"|(?:במקרה|במצב) (?:כזה|זה|הזה))(?![א-ת]))")


def _edit_sentences(value, fn, split=None, standalone=False):
    """Rebuild every string from fn(sentence), line by line; an empty result drops the
    sentence. Strings in which nothing changed are returned as they were. standalone: also drop
    a sentence that leans on one before it in its line, when that one is not there."""

    def edit(text):
        changed, lines = False, []
        for line in split_lines(text):
            kept, before = [], ""
            for s in (split or split_sentences)(line):
                before = "" if standalone and not before and _LEANS.match(fn(s)) else fn(s)
                changed = changed or before != s
                if before:
                    kept.append(before)
            lines.append(re.sub(r"\s*;$", ".", " ".join(kept)))
        return "\n".join(line for line in lines if line) if changed else text

    return _map_strings(value, edit)


# The parts in which a claim can be removed. A contact's name is not a claim.
CLAIM_PARTS = ("short_answer", "law_explanation", "steps", "uncertainty")


def edit_claims(data: dict, fn, split=None) -> dict:
    """Apply fn to every sentence of the answer and tidy up what was emptied. An emptied short
    answer is rebuilt from the first sentence that is left and has a source."""
    out = dict(data)
    for key in CLAIM_PARTS:
        if key in out:
            out[key] = _edit_sentences(out[key], fn, split, standalone=key == "uncertainty")
    out["steps"] = [s for s in out.get("steps") or [] if s]
    people = []
    for p in out.get("people") or []:
        if isinstance(p, dict) and p.get("legal_position"):
            p = {**p, "legal_position": _edit_sentences(p["legal_position"], fn, split) or T.NO_SECTION_FOR_PERSON}
        people.append(p)
    out["people"] = people
    out["who_to_contact"] = [
        {**c, "why": _edit_sentences(c.get("why", ""), fn, split)} if isinstance(c, dict) else c
        for c in out.get("who_to_contact") or []
    ]
    if data.get("short_answer") and not out["short_answer"]:
        rest = split_sentences(as_text(out.get("law_explanation")))
        rest = [s for s in rest if CITE.search(s)] or rest
        out["short_answer"] = rest[0] if rest else T.NO_CLEAR_ANSWER
    return out


# ---------------------------------------------------------------------------
# Does each section fit the facts? (the check runs in sources_wikisource.check_sections)
# ---------------------------------------------------------------------------
STATUSES = ("applies", "depends", "does_not_apply")
_NOTHING = re.compile(r"^(?:אין|לא צוין|לא צוינו|לא רלוונטי|ללא|none|n/?a|[\s\-–—.]*)$", re.I)


def _items(value) -> list:
    return [s.strip(" .") for s in _strings(value) if not _NOTHING.match(s.strip(" ."))]


MAX_QUOTE_WORDS = 6


def _plain(text) -> str:
    return " ".join(re.findall(r"[א-ת\d]+", str(text or "")))


def is_quoted(quote, question: str) -> bool:
    """Are these words in the question, letter by letter? Spaces and punctuation do not count.
    A quote of nearly everything points at no fact."""
    quote = _plain(quote)
    return bool(quote) and len(quote.split()) <= MAX_QUOTE_WORDS and bool(
        re.search(rf"(?<!\d){re.escape(quote)}(?![א-ת\d])", _plain(question)))


def read_section_check(raw, sources: list, question: str = "") -> dict:
    """{source number: {"status", "missing": [...], "states": [sub-question numbers]}}.

    Only "does_not_apply" removes a section: an unknown fact never does. A section said to
    apply that matches no fact and answers no practical question is at most conditional. One
    tied to a practical question ("answers") is rejected only with a quote from the question that
    contradicts it. Without one, or while open conditions are listed, it is conditional: the
    model is not steady enough to take away such a section on its word alone.
    "ages_covered" in a source: ages from the question that its rules do cover, so that quoting
    such an age contradicts nothing."""
    valid = {s["n"]: s for s in sources}
    out = {}
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        m = re.search(r"\d+", str(item.get("id", "")))
        status = str(item.get("status", "")).strip().lower()
        if not m or int(m[0]) not in valid or status not in STATUSES:
            continue
        states = item.get("states")
        if not states and status == "depends":  # often left out; the reranker's view then counts
            states = valid[int(m[0])].get("answers")
        if status == "applies" and not _items(item.get("facts")) and not states:
            status = "depends"
        if status == "does_not_apply" and valid[int(m[0])].get("answers"):
            main = valid[int(m[0])].get("anchor")
            quote = item.get("contradicts")
            covered = set(map(str, valid[int(m[0])].get("ages_covered") or [])) & set(re.findall(r"\d+", str(quote)))
            if _items(item.get("missing")) or main and (covered or not is_quoted(quote, question)):
                status = "depends"
                states = states or valid[int(m[0])]["answers"]
        out[int(m[0])] = {
            "status": status,
            "missing": _items(item.get("missing")) if status == "depends" else [],
            "states": [int(x) for x in states if str(x).isdigit()]
            if isinstance(states, list) and status != "does_not_apply" else [],
        }
    return out


def remove_unfit(data: dict, check: dict) -> dict:
    """Remove every sentence that cites a section which does not fit the facts."""
    unfit = {n for n, c in check.items() if c["status"] == "does_not_apply"}
    if not unfit:
        return data
    return edit_claims(data, lambda s: "" if unfit & {int(n) for n in CITE.findall(s)} else s)


# ---------------------------------------------------------------------------
# Defence: the answer may state its conditions, never decide that they were (not) met
# ---------------------------------------------------------------------------
_CONDITIONAL = re.compile(r"(?<![א-ת])ו?(?:אם|רק|כאשר|תלוי|תלויה|בתנאי|אלא|ייתכן|עלול|עלולה)(?![א-ת])")


_NO_OTHER_WAY = re.compile(r"(?:ללא|בלי|אין|לא (?:הי[יו]?תה|היה|נותרה))\s+(?:לו\s+|לה\s+|כל\s+)*(?:דרך|ברירה|אפשרות)\s+אחרת")

_TRIVIAL = re.compile(r"קל(?:ת|י)?[- ]ערך|זוטי|של מה בכך|פעוט")
_LIABLE = re.compile(r"(?<![א-ת])(?:אחראי|אחראית|נושא|נושאת|יישא|תישא|חייב|חייבת|אשם|אשמה)(?![א-ת])")
_NOT_LIABLE = re.compile(r"(?<![א-ת])[וש]?(?:לא|אין|אינו|אינה|פטור|פטורה|אלא|אם|ייתכן|תלוי|תלויה)(?![א-ת])")


def check_trivial_act(data: dict, texts: dict) -> dict:
    """The trivial-act rule only ever frees someone from liability. Its citation is removed from a
    sentence that does not speak of a trivial act, or that uses it to hold someone liable."""
    trivial = {n for n, text in texts.items() if "המעשה הוא קל ערך" in text}
    if not trivial:
        return data

    def fix(sentence):
        if not trivial & {int(n) for n in CITE.findall(sentence)}:
            return sentence
        if _TRIVIAL.search(sentence):
            return "" if _LIABLE.search(sentence) and not _NOT_LIABLE.search(sentence) else sentence
        sentence = CITE.sub(lambda m: "" if int(m[1]) in trivial else m[0], sentence)
        return re.sub(r"\s+(?=[.,;:!?]|$)", "", sentence)

    return edit_claims(data, fix)


MAX_SHORT_WORDS = 40  # the prompt asks for 35


def is_defence(text: str) -> bool:
    return "להדוף תקיפה" in text


def require_defence_condition(data: dict, open_texts: dict) -> dict:
    """open_texts: {n: text} of the sources whose conditions are open. A sentence that cites
    the defence, or the limit on it ("לא היה סביר"), without any condition is a verdict on
    facts nobody told us. It is removed, and the short answer and the person's position get
    the conditions instead."""
    defence = next((n for n, text in open_texts.items() if is_defence(text)), None)
    if defence is None:
        return data
    group = {defence} | {n for n, text in open_texts.items() if "לא היה סביר" in text}

    def cites(text):
        return bool(group & {int(n) for n in CITE.findall(text)})

    def wrong_test(sentence):
        """"No other way" is a condition of necessity, not of self-defence."""
        about = defence in {int(n) for n in CITE.findall(sentence)} or (
            "הגנ" in sentence and "צורך" not in sentence and not CITE.search(sentence))
        return about and bool(_NO_OTHER_WAY.search(sentence))

    def verdict(sentence):
        # "unless he proves it" is wrong too: a defendant only has to raise a reasonable doubt
        return wrong_test(sentence) or cites(sentence) and (not _CONDITIONAL.search(sentence) or bool(re.search("יוכיח|להוכיח", sentence)))

    out = dict(data)
    out["law_explanation"] = _edit_sentences(data.get("law_explanation") or "", lambda s: "" if verdict(s) else s)
    law = as_text(data.get("law_explanation"))
    if any(map(wrong_test, split_sentences(law))) and not cites(as_text(out["law_explanation"])):
        position = T.DEFENCE_POSITION.format(cite=f"[{defence}]")  # the rule itself must not vanish
        out["law_explanation"] = f"{as_text(out['law_explanation'])} {position}".strip()
    people, used = [], False
    for p in data.get("people") or []:
        position = p.get("legal_position") if isinstance(p, dict) else None
        if isinstance(position, str) and cites(position):
            used = True
            if any(verdict(s) for s in split_sentences(position)):
                rest = " ".join(s for s in split_sentences(position) if not verdict(s))
                p = {**p, "legal_position": f"{rest} {T.DEFENCE_POSITION.format(cite=f'[{defence}]')}".strip()}
        people.append(p)
    out["people"] = people
    short = as_text(data.get("short_answer"))
    # Read as a whole: the citations at its end also cover the parts before a semicolon.
    fine = cites(short) and not _NO_OTHER_WAY.search(short) and re.search(r"(?<![א-ת])רק(?![א-ת])", short) and len(short.split()) <= MAX_SHORT_WORDS
    if (used or cites(short)) and not fine:
        kept = next((s for s in split_sentences(short) if CITE.search(s) and not cites(s) and ";" not in short), "")
        if not kept:  # the rule that was cited without the defence, e.g. "הדחיפה היא תקיפה [1]"
            kept = next((s for s in split_sentences(as_text(out["law_explanation"]))
                         if CITE.search(s) and not cites(s) and not _NO_OTHER_WAY.search(s)), "")
        kept = re.sub(r"(?<=[א-ת\]])$", ".", kept.strip())
        out["short_answer"] = f"{kept} {T.DEFENCE_SHORT} [{defence}].".strip()
    return out


_ASKS_AMOUNT = re.compile(r"גובה|סכום|כמה (?:כסף|צריך לשלם|מגיע)|שיעור")
_ASKS_TIME = re.compile(r"עד מתי|תוך כמה|כמה זמן|כמה שעות|שעות עבודה")


def _can_state(question: str, text: str) -> bool:
    """A section without any sum cannot answer "how much", nor one without a time "until when"."""
    units = {unit for _, unit in quantities(text)}
    if _ASKS_AMOUNT.search(question):
        return bool(units & {"שקל", "אחוז"})
    if _ASKS_TIME.search(question):
        return bool(units - {"שקל", "אחוז"}) or bool(re.search(r"מיד|זמן סביר", text))
    return True


def uncovered_questions(sub_questions: list, sources: list) -> list:
    """The sub-questions to which no fitting section is tied. Code decides: the answer model
    once called a rule missing that it had been given. sources: the sections that fit."""
    return [
        q for i, q in enumerate(sub_questions, 1)
        if not any(i in s.get("answers", []) and _can_state(q, s["text"]) for s in sources)
    ]


_SAYS_GAP = re.compile(
    r"(?:מקור(?:ות)?|סעיף|סעיפים|חוק|חוקים)(?![א-ת])[^.]{0,30}?(?<![א-ת])(?:לא|אינם|אינו|אינה|אינן|אין)\s+(?:ב?הם\s+)?"
    r"(?:מציינ|מציין|מצוינ|מצוין|מפרט|מפורט|קובע|אומר|מופיע|נות[נן]|כולל|מזכיר|מגדיר|כתוב|נמצא|עונ|מידע|פירוט)"
    r"|(?<![א-ת])(?:לא|אין)\s[^.]{0,40}?ב(?:מקורות|סעיפים)(?![א-ת])|(?<![א-ת])לא (?:נמצא|מצאתי|מצאנו)")
_PEOPLE_ROOTS = {"נער", "ילד", "קטנ", "קטינ", "צער"}


def drop_false_gaps(text, sub_questions: list, uncovered: list) -> str:
    """Remove a remark that the sources do not state something, when it is closer to a question
    that a source does cover than to one that is really open."""

    def shared(sentence, question):
        words = [_roots(w) for w in re.findall(r"[א-ת]{3,}", question)]
        words = [w for w in words if not w & _PEOPLE_ROOTS]  # "לנער" says nothing about the subject
        said = set().union(set(), *(_roots(w) for w in re.findall(r"[א-ת]{3,}", sentence)))
        return sum(bool(w & said) for w in words)

    def fix(s):
        if not _SAYS_GAP.search(s):
            return s
        real = max((shared(s, q) for q in uncovered), default=0)
        return "" if max((shared(s, q) for q in sub_questions if q not in uncovered), default=0) > real else s

    return _edit_sentences(as_text(text), fix, standalone=True)


def quote_text(parts: list) -> str:
    """The law's words as they are, without the label that opens each part: "(א)", "(ד)(1)"."""
    return "\n".join(re.sub(r"^(?:\([^()\s]{1,4}\))+\s*", "", part) for part in parts)


def add_quoted_rules(result: tuple, rules: list) -> tuple:
    """rules: [(source, [verbatim parts])] for sections that answer a sub-question; each one that
    the answer does not cite is quoted in "law_quotes", which the page shows in its own block.
    Runs after every step that edits sentences, so nothing changes the law's words."""
    data, cited, uncited, words = result
    known = {(s["law_title"], s["section_label"]) for s in cited}
    added, quotes = [], []
    for source, parts in rules:
        key = source["law_title"], source["section_label"]
        if key in known:
            continue
        known.add(key)
        added.append({**source, "n": len(cited) + len(added) + 1})
        quotes.append({
            "lead": T.QUOTE_LEAD.format(section=source["section_label"], law=source["law_title"]),
            "text": quote_text(parts), "cite": f"[{added[-1]['n']}]"})
    if not added:
        return result
    data = {**data, "law_quotes": quotes}
    data, cited, dropped = renumber_citations(data, [*cited, *added])
    new = {(s["law_title"], s["section_label"]) for s in added}
    return data, cited, dropped + [s for s in uncited if (s["law_title"], s["section_label"]) not in new], words




# ---------------------------------------------------------------------------
# Quantities: no deadline, duration or amount without a source
# ---------------------------------------------------------------------------
_UNITS = {
    "יום": "יום", "ימים": "יום", "שעה": "שעה", "שעות": "שעה", "דקות": "דקה", "דקה": "דקה",
    "שבוע": "שבוע", "שבועות": "שבוע", "חודש": "חודש", "חודשים": "חודש", "חדשים": "חודש",
    "ימי": "יום", "שבועיות": "שבוע", "חודשי": "חודש", "חדשי": "חודש", "שנות": "שנה", "שנה": "שנה", "שנים": "שנה", "אחוז": "אחוז", "אחוזים": "אחוז", "%": "אחוז",
    "שקל": "שקל", "שקלים": "שקל", "₪": "שקל", 'ש"ח': "שקל", "ש״ח": "שקל",
}
_PAIRS = {"יומיים": "יום", "שעתיים": "שעה", "שבועיים": "שבוע", "חודשיים": "חודש", "שנתיים": "שנה"}
_ONES = {
    w: n for n, words in {
        1: "אחד אחת", 2: "שני שתי שניים שתיים שנים שתים", 3: "שלושה שלוש שלושת", 4: "ארבעה ארבע ארבעת",
        5: "חמישה חמש חמשה חמשת", 6: "שישה שש ששה ששת", 7: "שבעה שבע שבעת", 8: "שמונה שמונת",
        9: "תשעה תשע תשעת", 10: "עשרה עשר עשרת",
    }.items() for w in words.split()
}
_TENS = {"עשרים": 20, "שלושים": 30, "ארבעים": 40, "חמישים": 50, "שישים": 60, "ששים": 60,
         "שבעים": 70, "שמונים": 80, "תשעים": 90, "מאה": 100, "מאתיים": 200, "אלף": 1000}
_WORDS = {**_ONES, **_TENS}


def _number(token: str):
    """(value, had a leading ו) for a number token, with up to two prefix letters, or None."""
    if token[:1].isdigit():
        return float(token.replace(",", "")), False
    for cut in range(3):
        if token[cut:] in _WORDS and re.fullmatch(r"[ושהבלמכ]*", token[:cut]):
            return float(_WORDS[token[cut:]]), token[:1] == "ו" and cut > 0
    return None


# "סעיף 14(ב)", "סעיפים 14א(ג), 14ג(ג) או 14ג1(ג)", "תקנה 3": numbers of sections, not amounts.
_ONE_SECTION = r"\d+[א-ת]{0,2}\d*(?:\s?\([^()\s]{1,4}\))*(?![\d⁄])"
_SECTION_NUMBERS = re.compile(
    rf"(?:סעי(?:ף|פים)|תקנ(?:ה|ות)|פסק(?:ה|אות)|פרט)(?:\s+קט(?:ן|נים))?\s+{_ONE_SECTION}"
    rf"(?:(?:,\s*|\s+או\s+|\s+ו[-־]?\s*|\s*[-–]\s*){_ONE_SECTION}(?!\s+[א-ת\"״%₪]*(?:יום|ימים|שע|שנ|חוד|שבוע|שקל|ש[\"״]ח|אחוז|%|₪)))*")


def quantities(text: str) -> set:
    """{(value, unit)} for every number with a unit, in digits or in Hebrew words. A section
    number has no unit, whatever word follows it."""
    text = _SECTION_NUMBERS.sub(" § ", text)
    tokens = re.findall(r'\d+(?:[.,]\d+)*|%|₪|§|ש["״]ח|[א-ת]+', text)
    out = set()
    for i, tok in enumerate(tokens):
        bare = re.sub(r"^[ושהבלמכ]{1,2}(?=(?:יומיים|שעתיים|שבועיים|חודשיים|שנתיים)$)", "", tok)
        if bare in _PAIRS:
            out.add((2.0, _PAIRS[bare]))
        if tok not in _UNITS and tok[:1] == "ה" and tok[1:] in _UNITS:
            tok = tok[1:]  # "14 הימים"
        if tok not in _UNITS or not i:
            continue
        last = _number(tokens[i - 1])
        if last is None:
            continue
        value, joined = last
        before = _number(tokens[i - 2]) if i > 1 else None
        if before and tokens[i - 1] in ("עשר", "עשרה") and before[0] < 10:
            value += before[0]                       # ארבעה עשר ימים
        elif before and joined and value < 10 <= before[0] and not tokens[i - 2][0].isdigit():
            value += before[0]                       # שלושים ושש שעות
        out.add((value, _UNITS[tok]))
    return out


# There is no such committee or ministry; the model means the consumer authority.
_NO_SUCH_BODY = re.compile(r"(?<![א-ת])([ושכהלבמ]{0,3}?)(?:וו?עדה|משרד) להגנת הצרכן(?: ולסחר הוגן)?")


def fix_body_name(text: str) -> str:
    def name(m):
        prefix = re.sub(r"(?<=[לב])ה$", "", m[1])
        return f"{prefix if re.search('[הלב]$', prefix) else prefix + 'ה'}רשות להגנת הצרכן ולסחר הוגן"

    return _NO_SUCH_BODY.sub(name, text)


def require_quantity_sources(data: dict, texts: dict, question: str) -> dict:
    """A quantity must be stated, with its unit, by a source that the sentence cites; otherwise the
    sentence is removed. A sentence with a quantity and no citation gets the citation of the source that states
    it, or is removed. texts maps the numbers of the usable sources to what the model read."""
    stated = {n: quantities(text) for n, text in texts.items()}
    source_words = {
        n: set().union(*(_roots(w) for w in re.findall(r"[א-ת]{3,}", text))) for n, text in texts.items()
    }
    own_numbers = {float(x) for x in re.findall(r"\d+", question)} | {v for v, _ in quantities(question)}

    def fix(sentence):
        found = {q for q in quantities(sentence) if q[0] not in own_numbers and q != (12.0, "שנה")}
        if not found:
            return sentence
        own = {int(n) for n in CITE.findall(sentence)}
        if own:
            known = set().union(*(stated.get(n, set()) for n in own))
            return sentence if found <= known else ""
        # Two sources can state the same number (14 days to cancel, 14 days to refund): take the
        # one that shares the most words with the sentence, or both when it is a close call.
        words = set().union(*(_roots(w) for w in re.findall(r"[א-ת]{3,}", sentence)))
        fits = [n for n, known in stated.items() if found <= known]
        if not fits:
            return ""
        shared = {n: len(words & source_words[n]) for n in fits}
        cite = "".join(f"[{n}]" for n in fits if shared[n] >= 0.75 * max(shared.values()))
        m = re.search(r"[.!?;]*$", sentence)
        return f"{sentence[:m.start()]} {cite}{m[0]}"

    return edit_claims(data, fix)


# ---------------------------------------------------------------------------
# Hebrew wording
# ---------------------------------------------------------------------------
_IMPERATIVES = {}  # singular imperative, masculine or feminine -> infinitive
for _inf, _forms in {
    "לוודא": "ודא וודא ודאי וודאי", "לבדוק": "בדוק בדקי", "לפנות": "פנה פני", "לשמור": "שמור שמרי",
    "לתעד": "תעד תעדי", "לקבל": "קבל קבלי", "לבקש": "בקש בקשי", "לשלוח": "שלח שלחי",
    "לכתוב": "כתוב כתבי", "לצלם": "צלם צלמי", "לדבר": "דבר דברי", "לספר": "ספר ספרי",
    "להתייעץ": "התייעץ התייעצי", "להיוועץ": "היוועץ היוועצי", "להתקשר": "התקשר התקשרי",
    "לדווח": "דווח דווחי", "להגיש": "הגש הגישי", "להודיע": "הודע הודיעי", "לדרוש": "דרוש דרשי",
    "לבטל": "בטל בטלי", "להחזיר": "החזר החזירי", "לאסוף": "אסוף אספי", "להקפיד": "הקפד הקפידי",
    "לארגן": "ארגן ארגני", "לקבוע": "קבע קבעי", "לסכם": "סכם סכמי", "לשלם": "שלם שלמי",
    "להימנע": "הימנע הימנעי", "לזכור": "זכור זכרי", "לקרוא": "קרא קראי", "למסור": "מסור מסרי",
    "להזמין": "הזמן הזמיני", "להציע": "הצע הציעי", "להסביר": "הסבר הסבירי", "לברר": "ברר בררי",
    "לחפש": "חפש חפשי", "להשאיר": "השאר השאירי", "להתרחק": "התרחק התרחקי", "לעשות": "עשה עשי",
    "ללכת": "לך לכי", "לקחת": "קח קחי", "לתת": "תן תני", "להשתמש": "השתמש השתמשי",
    "להבטיח": "הבטח הבטיחי", "לספק": "ספק ספקי", "לרשום": "רשום רשמי", "להיכנס": "היכנס היכנסי",
    "לנסות": "נסה נסי", "לשאול": "שאל שאלי", "להציג": "הצג הציגי", "להכין": "הכן הכיני",
    "לצרף": "צרף צרפי", "לעצור": "עצור עצרי", "להפסיק": "הפסק הפסיקי", "לשקול": "שקול שקלי",
    "לתכנן": "תכנן תכנני", "לתאם": "תאם תאמי", "להעביר": "העבר העבירי", "לציין": "ציין צייני",
    "לחכות": "חכה חכי", "להמתין": "המתן המתיני", "לוותר": "ותר וותר ותרי", "לזהות": "זהה זהי",
}.items():
    for _form in _forms.split():
        _IMPERATIVES[_form] = _inf
_AFTER_NEGATION = {
    "תשתמש": "להשתמש", "תחתום": "לחתום", "תזרוק": "לזרוק", "תשלם": "לשלם", "תוותר": "לוותר",
    "תמחק": "למחוק", "תחזיר": "להחזיר", "תפעיל": "להפעיל", "תפנה": "לפנות", "תשכח": "לשכוח",
    "תגיב": "להגיב", "תסכים": "להסכים", "תחכה": "לחכות", "תיגש": "לגשת", "תשלח": "לשלוח",
}
_FIRST_WORD = re.compile(r"^(\s*)([א-ת]+)(?![א-ת])")
_NEXT_VERB = re.compile(r"(?<![א-ת])ו([א-ת]+)(?![א-ת])")


def fix_imperative(step: str) -> str:
    """"בדוק ושמור" -> "לבדוק ולשמור". Only at the start of a sentence: in the middle,
    a word like "דבר" or "ספר" is usually a noun. A joined verb changes only after one that did."""

    def fix(sentence):
        neg = re.match(r"^אל (ת[א-ת]+?)י?(?![א-ת])", sentence)
        if neg and neg[1] in _AFTER_NEGATION:
            return "לא " + _AFTER_NEGATION[neg[1]] + sentence[neg.end():]
        m = _FIRST_WORD.match(sentence)
        if not m or m[2] not in _IMPERATIVES:
            return sentence
        rest = _NEXT_VERB.sub(
            lambda v: "ו" + _IMPERATIVES[v[1]] if v[1] in _IMPERATIVES else v[0], sentence[m.end():]
        )
        return m[1] + _IMPERATIVES[m[2]] + rest

    return _edit_sentences(step, fix)


_FEMININE_NUMBER = {"שלושה": "שלוש", "ארבעה": "ארבע", "חמישה": "חמש", "חמשה": "חמש", "שישה": "שש",
                    "ששה": "שש", "שבעה": "שבע", "תשעה": "תשע", "עשרה": "עשר"}  # שמונה: same in both
_MASCULINE_NUMBER = {"שלוש": "שלושה", "ארבע": "ארבעה"}
_BEFORE_FEMININE = re.compile(
    r"(?<![א-ת])([ושהבלמכ]{0,2})(" + "|".join(_FEMININE_NUMBER) + r")(?=\s+(?:שעות|דקות|שנים|פעמים)(?![א-ת]))")
_BEFORE_QUARTERS = re.compile(r"(?<![א-ת])([ושהבלמכ]{0,2})(שלוש|ארבע)(?=\s+רבעי(?![א-ת]))")


def fix_number_gender(value):
    """"שישה שעות" -> "שש שעות"; "שלוש רבעי שעה" -> "שלושה רבעי שעה"."""

    def fix(text):
        text = _BEFORE_FEMININE.sub(lambda m: m[1] + _FEMININE_NUMBER[m[2]], text)
        return _BEFORE_QUARTERS.sub(lambda m: m[1] + _MASCULINE_NUMBER[m[2]], text)

    return _map_strings(value, fix)


_LEADING_CITE = re.compile(r"^(?:לפי|על[- ]פי)\s+(\[\d+\])\s*,?\s*")
_CITE_AS_SUBJECT = re.compile(
    r"ב?((?:חוק|פקודת|תקנות) [^\[\],.;]{2,40}?),?\s*(\[\d+\])\s+(?=(?:מאפשר|קובע|מתיר|אוסר|מחייב|מגדיר|נותן|מורה|דורש|אומר)(?![א-ת]))")
_PERSON_ALLOWED = re.compile(
    r"(?<![א-ת])(ו?)ה(אבא|אב|אמא|הורה|ילדה|ילד|נערה|נער|מורה|מדריך|מעסיק|צרכן|קונה)\s+(מותר|אסור)(?=\s+(?:היה\s+)?ל[א-ת])")
_TRAILING_CITE = re.compile(r",?\s+(?:לפי|על[- ]פי)\s+((?:\[\d+\]\s*)+)([.!?;]?)$")
_SAME_SECTION = re.compile(r"(לפי|על[- ]פי)\s+(?:אותו|אותה)\s+(?:סעיף|תקנה)")


def fix_citation_wording(value):
    """"לפי [1], זו תקיפה [1]." -> "זו תקיפה [1]."; a number is a reference, not a name."""

    def fix(sentence):
        sentence = _SAME_SECTION.sub(r"\1 החוק", sentence)
        sentence = _PERSON_ALLOWED.sub(r"\1ל\2 \3", sentence)  # "האב מותר ל" -> "לאב מותר ל"
        # "לפי [1] ו-34י [2]": a section number without the word "סעיף" means nothing here
        sentence = re.sub(r"\s*(?<![\d⁄])(?:ו[-‑־]?)?\d{1,3}[א-ת]{1,2}\d?(?![א-ת\d])(?=\s*(?:\[|[.,;]|$))", "", sentence)
        sentence = re.sub(r"(?<=[א-ת])\s+(?:לפי|על[- ]פי)\s+(?=\[\d+\]\s*\[)", " ", sentence)
        named = re.search(r"\s+(?:לפי|על[- ]פי)\s+(\[\d+\])(?=\s*:)", sentence)
        if named and named[1] in sentence[named.end():]:  # "חובה לפי [2]: הפסקה [2]"
            sentence = sentence[:named.start()] + sentence[named.end():]
        m = _CITE_AS_SUBJECT.search(sentence)
        if m:  # "בחוק הגנת הצרכן, [3] מאפשר לבטל [3]." -> "חוק הגנת הצרכן מאפשר לבטל [3]."
            sentence = f"{sentence[:m.start()]}{m[1]} {sentence[m.end():]}"
            if m[2] not in sentence:
                sentence = re.sub(r"\s*([.!?;]?)$", rf" {m[2]}\1", sentence, count=1)
        sentence = _TRAILING_CITE.sub(r" \1\2", sentence)
        m = _LEADING_CITE.match(sentence)
        if not m:
            return sentence
        rest = sentence[m.end():]
        return rest if m[1] in rest else f"לפי החוק {m[1]}, {rest}"

    return _edit_sentences(value, fix)


# ---------------------------------------------------------------------------
# People are described in the user's own words
# ---------------------------------------------------------------------------
_FINALS = str.maketrans("ךםןףץ", "כמנפצ")
_PLAIN_WORDS = set("של שלו שלה שלי שלך שלהם שלהן שלנו שלכם את עם על אל לא הוא היא הם הן בן בת או גם".split())


def _roots(word: str) -> set:
    """Rough forms of a Hebrew word: without prefixes, common endings and the letters ו/י,
    so that "לעקוף" and "שעקפה" meet."""
    word = word.translate(_FINALS)
    out = set()
    for cut in range(4):
        if cut and (len(word) <= cut or word[cut - 1] not in "ושהבלמכ"):
            break
        stem = re.sub("[וי]", "", word[cut:])
        for end in ("", "ה", "ת", "מ", "נ", "א"):
            form = stem[: len(stem) - len(end)] if end and stem.endswith(end) else stem
            if len(form) >= 2:
                out.add(form)
    return out


def own_words_label(who: str, question: str) -> str:
    """Cut a description at the first word that the user did not write: "הילד שנדבק" ->
    "הילד". The first word names the person and always stays."""
    known = set().union(*(_roots(w) for w in re.findall(r"[א-ת]+", question))) if question else set()
    parts = str(who).split()
    for i, part in enumerate(parts[1:], 1):
        word = "".join(re.findall(r"[א-ת]+", part))
        if word and word not in _PLAIN_WORDS and not (_roots(word) & known):
            parts = parts[:i]
            break
    while len(parts) > 1 and parts[-1] in ("של", "את", "עם", "על", "אל", "או", "גם", "לא"):
        parts.pop()
    return " ".join(parts).rstrip(" ,-–—(")


def is_mentioned(who: str, question: str) -> bool:
    """Does the user's text contain this person at all?"""
    first = re.search(r"[א-ת]+", str(who))
    return bool(first) and any(_roots(first[0]) & _roots(w) for w in re.findall(r"[א-ת]+", question))


_KEEP_READY = "יעמידו לרשות העוסק"
_FAULT = re.compile(r"שבור|שבר|פגום|פגומ|פגם|מקולקל|התקלקל|תקול|לא (?:עובד|תקין|פועל)|קרוע|סדוק|נזק|אחר ממה|לא מה ש")
_BOUGHT = re.compile(r"(?:הזמנתי|הזמנו|קניתי|קנינו|רכשתי|רכשנו|קיבלתי|קיבלנו)\s+(?:את\s+)?ה?([א-ת]{3,})")


def fix_return_item(data: dict, sources: list, question: str) -> dict:
    """When a deal is cancelled because of a fault, the law has the buyer keep the product ready
    for the dealer where it was delivered. A sentence about sending it back is corrected."""
    n = next((s["n"] for s in sources if _KEEP_READY in s["text"]), None)
    if n is None or not _FAULT.search(question):
        return data
    names = {"מוצר", "נכס", "פריט", "חבילה", "סחורה", "ממכר", "טובין", *_BOUGHT.findall(question)}
    item = rf"(?:ה?(?:{'|'.join(map(re.escape, sorted(names)))})|אות[והםן])(?:\s+ה?(?:שבור|פגומ|פגום|תקול|מקולקל)[א-ת]*)?"
    back = (rf"(?:ו?(?:ל|ש|מ|ת|נ|י)?(?:החזיר|השיב|שלוח|חזיר|שיב|שלח)[ויםה]*|ול?השיב|[ולב]*(?:החזרת|החזרה של|שליחת|שליחה של))"
            rf"\s+(?:(?:אלי[א-ת]*|ל[א-ת]+|בחזרה|חזרה|בדואר)\s+){{0,2}}(?:את\s+)?{item}(?![א-ת])"
            rf"|[ול]*(?:קבל|קבלת|אסוף|קבלו|יקבל)\s+(?:את\s+)?{item}\s+(?:בחזרה|חזרה)")
    sends = re.compile(rf"(?<![א-ת])(?:{back})(?:\s+(?:בחזרה|חזרה|למוכר|לחברה|לעסק|לעוסק|לחנות|לאתר))*")
    aside = re.compile(rf",?\s+(?:כולל|תוך|לרבות|בתמורה ל|לאחר|אחרי|עם|ו?ל?(?:דרוש|בקש)(?:\s+מ[א-ת]+)?)\s*(?:את\s+)?{sends.pattern.replace('(?<![א-ת])', '', 1)}")

    def wrong(s):
        return sends.search(s) and not (re.search("אות[והםן]", sends.search(s)[0]) and re.search("כסף|תשלום|סכום", s))

    def cut(s):
        return aside.sub("", s) if wrong(s) else s

    def with_rule(s):
        if not wrong(s):
            return s
        rule = f"{T.KEEP_ITEM_LAW} [{n}]."
        return rule if wrong(cut(s)) else f"{cut(s)} {rule}"  # the rest of the sentence was fine

    joined = re.compile(rf"\s+(?=ול){sends.pattern}(?=\s*(?:\[|[,.;]|$))")

    def without(s):
        s = joined.sub("", cut(s)) if wrong(cut(s)) else cut(s)  # "... ולקבל את המוצר בחזרה"
        return "" if wrong(s) else s

    out = dict(data)
    steps = [f"{T.KEEP_ITEM_STEP} [{n}]" if isinstance(s, str) and wrong(cut(s)) else cut(s) if isinstance(s, str) else s
             for s in data.get("steps") or []]
    out["steps"] = list(dict.fromkeys(steps)) if all(isinstance(s, str) for s in steps) else steps
    law = split_sentences(_edit_sentences(as_text(data.get("law_explanation")), with_rule))
    out["law_explanation"] = " ".join(dict.fromkeys(law)) if law else data.get("law_explanation", "")
    rest = edit_claims({**out, "steps": []}, without)
    return {**rest, "law_explanation": out["law_explanation"], "steps": out["steps"]}


_DELIVERY = r"(?:עלו(?:ת|יות)|דמי|הוצאות|מחיר)\s+ה?(?:משלוח|הובלה|שילוח)"
_DELIVERY_ASIDE = re.compile(rf",?\s+(?:כולל|לרבות|וגם|ואת|ו)\s*(?:את\s+)?{_DELIVERY}(?:\s+ה?(?:מקורי|ראשוני)[א-ת]*)?")


def drop_delivery_costs(data: dict, sources: list) -> dict:
    """No claim about delivery costs unless one of the sections speaks of them."""
    if any(re.search("משלוח|הובלה|שילוח", s["text"]) for s in sources):
        return data

    def fix(s):
        s = _DELIVERY_ASIDE.sub("", s)
        return "" if re.search(_DELIVERY, s) else s

    return edit_claims(data, fix) if any(re.search(_DELIVERY, t) for t in _strings(data)) else data


_SELLER = r"(?:מוכר|מוכרת|עוסק|חברה|חנות|אתר|עסק|ספק|בעל העסק|בית העסק)"
_CHARGE_COPY = re.compile(
    r",?\s*(?<![א-ת])(?P<verb>ו?(?:גם )?(?:ל?מסור|לתת|להעביר|לשלוח|להמציא|להגיש|להציג|[ימתנ]מסור|[ית]מסרו|מוסר(?:ת|ים)?|מסירת))"
    r"(?P<gap>(?:\s+[א-ת]+){0,2}?)\s+(?:עותק|העתק)\s+(?:של\s+)?מ?ה?הודעת\s+(?:על\s+)?ה?ביטול\s+ה?חיוב(?:\s+כאמור)?")
_DOER = re.compile(
    rf"(?<![א-ת])(?:(?P<seller>(?:[ושכ]{{0,2}}|מ|על )ה{_SELLER})|(?P<buyer>[ושכ]{{0,2}}(?:ה?צרכן|הצרכנית|ה?קונה|הלקוח|אתם)|עליכם|תוכלו|תצטרכו))(?![א-ת])")
_ASKS_SELLER = re.compile(r"(?<![א-ת])[ול]*(?:דרוש|בקש|וודא|בדוק|הזכיר|תבוע|הבהיר)(?![א-ת])")


def fix_charge_copy(data: dict) -> dict:
    """After a cancelled deal the dealer cancels the charge and gives the consumer a copy of that
    notice. Said as something the buyer has to do, it is cut out of the sentence."""

    def sellers_duty(sentence, m, step):
        if step and not _ASKS_SELLER.search(sentence[: m.start("verb")]) and not re.match(rf"ה{_SELLER}(?![א-ת])", sentence):
            return False
        doers = [d for d in _DOER.finditer(sentence[: m.start("verb")])
                 if not re.search(r"(?<![א-ת])(?:מול|עם|אל|את|של)\s+$", sentence[: d.start()])]
        if doers:
            return bool(doers[-1]["seller"])
        # nobody named: "ימסור לכם עותק" is said of the seller, "למסור עותק" to the reader
        return not step and bool(re.search(r"לכם|לצרכן|לקונה|ללקוח", m["gap"]) or re.match("ו?(?:גם )?(?:ימסור|מוסר)", m["verb"]))

    def fix(sentence, step=False):
        m = _CHARGE_COPY.search(sentence)
        if not m or sellers_duty(sentence, m, step):
            return sentence
        rest = sentence[: m.start()] + sentence[m.end():]
        return rest.strip() if len(re.findall(r"[א-ת]{2,}", sentence[: m.start()])) >= 2 else ""

    if not any(_CHARGE_COPY.search(t) for t in _strings(data)):
        return data
    people = [
        p if not isinstance(p, dict) or re.match(rf"ה?{_SELLER}(?![א-ת])", as_text(p.get("who")))
        else {**p, "legal_position": _edit_sentences(as_text(p.get("legal_position")), fix) or T.NO_SECTION_FOR_PERSON}
        for p in data.get("people") or []]
    steps = [_edit_sentences(s, lambda x: fix(x, step=True)) for s in data.get("steps") or []]
    out = edit_claims({**data, "people": [], "steps": []}, fix)
    return {**out, "people": people, "steps": [s for s in steps if s]}


# ---------------------------------------------------------------------------
# A step that the check doubts keeps its action, without the details
# ---------------------------------------------------------------------------
def _amount_pattern() -> re.Pattern:
    words = "|".join(sorted(map(re.escape, _WORDS), key=len, reverse=True))
    units = "|".join(sorted(map(re.escape, _UNITS), key=len, reverse=True))
    fraction = r"[בלמ]?(?:(?:שלושה\s+)?רבעי?|חצי|מחצית ה?)\s*ה?שעה(?![א-ת])"
    number = rf"(?:[בלמכ]?[-־]?\d+(?:[.,]\d+)*|[ושהבלמכ]{{0,2}}(?:{words})(?:\s+(?:ו?(?:{words})|עשר|עשרה))?)"
    lead = (r"(?:(?:ו?ב?תוך|עד|לא יאוחר מ|לפני|אחרי|לאחר|כעבור|במשך|בסך|בסכום|בגובה|בשיעור|של|מעל|לפחות)(?:\s+|(?<=מ)[-־]?)){0,3}")
    tail = (r"(?:\s+(?:לפחות|לכל היותר|עסקים))?(?:\s+(?:מ(?:יום|היום|מועד|המועד|תאריך|רגע|הרגע|אז|קבלת|מחיר)|אחרי|לאחר)(?![א-ת])[^,.;]*?(?=\s+ול|[,.;]|\s*$))?")
    return re.compile(
        rf"(?:,?\s+|^)(?<![א-ת]){lead}(?:{fraction}|{number}\s*ה?(?:{units})(?![א-ת])|[בלמ]?(?:{'|'.join(_PAIRS)})(?![א-ת])|(?<=תוך )(?:יום|שבוע|חודש|שנה|שעה)(?![א-ת])){tail}")


_AMOUNT = _amount_pattern()
_CONDITION = re.compile(r"(?:^|(?<=[.;,])|,?\s)\s*(?:אם|כאשר|במקרה ש[א-ת]*)\s[^,.;]*(?:,\s*|(?=[.;])|$)")


def bare_action(step: str) -> str:
    """"לבטל בתוך 14 ימים מיום הקבלה [1]" -> "לבטל". The age of 12 stays: it is a verified fact,
    and without it the condition would turn into a claim about every child."""

    def is_detail(text):
        return (12.0, "שנה") not in quantities(text)

    # A condition that rests on an amount goes as a whole: "אם עובדים יותר משש שעות" has no short form.
    text = _CONDITION.sub(
        lambda m: " " if is_detail(m[0]) and (_AMOUNT.search(m[0]) or quantities(m[0])) else m[0], CITE.sub("", step))
    text = _AMOUNT.sub(lambda m: m[0] if not is_detail(m[0]) else "", text)
    text = re.sub(r"(?<!גיל )(?<!בן )(?<!בת )(?<![\d.,⁄])\d+(?:[.,]\d+)*(?!\d)\s*", "", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", re.sub(r"[ \t]{2,}", " ", text))
    return text.strip(" ,;")


def finish(data: dict, sources: list, question: str) -> dict:
    """The rules that must hold for whatever is shown, so they run again after the
    faithfulness check has changed the text. Renumbering comes after this."""
    data = require_defence_condition(data, {s["n"]: s["text"] for s in sources if s.get("open")})
    data = check_trivial_act(data, {s["n"]: s["text"] for s in sources})
    data = drop_delivery_costs(fix_return_item(data, sources, question), sources)
    data = fix_charge_copy(data)
    data = _map_strings(data, lambda s: _REGULATIONS_OF.sub(r"\1שר העבודה", fix_body_name(s)))
    if "דחף" in question:  # a slip the model makes: "dismissal" for "push"
        data = _map_strings(data, lambda s: re.sub(r"(?<![א-ת])(ו?ה?)הדחה(?![א-ת])", r"\1דחיפה", s))
    data = _map_strings(data, lambda s: re.sub(r"(?<![א-ת])ההדחיפה(?![א-ת])", "הדחיפה", s))  # a doubled letter
    data = {k: (strip_templates(plural_address(v)) if k in CITED_PARTS else v) for k, v in data.items()}
    data["steps"] = [s for s in uncite_advice(data.get("steps") or []) if s]
    data["short_answer"] = limit_citations(as_text(data.get("short_answer")))
    data["uncertainty"] = _edit_sentences(as_text(data.get("uncertainty")), lambda s: s, standalone=True)
    return data


# ---------------------------------------------------------------------------
# No template text on the page
# ---------------------------------------------------------------------------
_DOTS = r"(?:\.{3,}|…)"
_TEMPLATE_TEXT = re.compile(
    rf"\s*\([^()\n]*{_DOTS}[^()\n]*\)"                      # "(רק אם...)"
    rf"|,?\s*(?<![א-ת])(?:רק אם|אלא אם|אם|כאשר|כמו|כולל|או)\s*{_DOTS}(?:\s*/\s*(?:אם\s*)?{_DOTS})?"
    r"|\{[^{}\n]*\}|<[^<>\n]*>|\[(?:n|N|\.+|…|מספר)\]")


def strip_templates(value):
    """Remove pieces of a prompt pattern that the model copied instead of filling in."""

    def fix(text):
        out = _TEMPLATE_TEXT.sub("", text)
        out = re.sub(rf"\s*{_DOTS}", "", out)
        if out == text:
            return text
        return re.sub(r"[ \t]{2,}", " ", re.sub(r"\s+([,.;:!?])", r"\1", out)).strip()

    return _map_strings(value, fix)


# ---------------------------------------------------------------------------
# The reader is addressed in the plural
# ---------------------------------------------------------------------------
_PAST = {w: w + "ם" for w in (
    "קיבלת שילמת ביטלת קנית רכשת שלחת ביקשת הודעת פנית חתמת כתבת סיפרת עשית היית רצית ראית גילית "
    "נפגעת הותקפת פוטרת עבדת הגשת מסרת פתחת החזרת דיברת תיעדת צילמת בחרת הסכמת נתת "
    "התחלת הגעת דרשת שמרת מצאת הפסקת").split()}
_AMBIGUOUS_PAST = {"הזמנת", "החזרת", "מסרת", "פתחת", "הודעת", "נפגעת", "פנית", "הסכמת", "בחרת", "הותקפת",
                   "התחלת", "הגעת", "הפסקת"}  # also nouns or "she"
_FUTURE = {
    "תוכל": "תוכלו", "תוכלי": "תוכלו", "תרצה": "תרצו", "תרצי": "תרצו", "תצטרך": "תצטרכו", "תצטרכי": "תצטרכו",
    "תקבל": "תקבלו", "תקבלי": "תקבלו", "תשלם": "תשלמו", "תשלמי": "תשלמו", "תבטל": "תבטלו", "תבטלי": "תבטלו",
    "תפנה": "תפנו", "תפני": "תפנו", "תחליט": "תחליטו", "תחליטי": "תחליטו", "תודיע": "תודיעו", "תודיעי": "תודיעו",
    "תבקש": "תבקשו", "תבקשי": "תבקשו", "תשלח": "תשלחו", "תשלחי": "תשלחו", "תגיש": "תגישו", "תגישי": "תגישו",
    "תעבוד": "תעבדו", "תעבדי": "תעבדו", "תתחיל": "תתחילו", "תתחילי": "תתחילו", "תגיע": "תגיעו", "תגיעי": "תגיעו",
    "תדרוש": "תדרשו", "תדרשי": "תדרשו", "תשמור": "תשמרו", "תשמרי": "תשמרו", "תדע": "תדעו", "תדעי": "תדעו",
    "תבדוק": "תבדקו", "תבדקי": "תבדקו", "תחתום": "תחתמו", "תחתמי": "תחתמו", "תמסור": "תמסרו", "תמסרי": "תמסרו",
    "תחזיר": "תחזירו", "תחזירי": "תחזירו",
}
_POSSESSIVE = {"שלך": "שלכם", "אותך": "אתכם", "עליך": "עליכם", "עלייך": "עליכם", "אליך": "אליכם", "אלייך": "אליכם",
               "ממך": "מכם", "בשבילך": "בשבילכם", "לך": "לכם", "אצלך": "אצלכם", "איתך": "איתכם", "עצמך": "עצמכם",
               "לעצמך": "לעצמכם", "זכותך": "זכותכם", "ברשותך": "ברשותכם", "בידך": "בידכם", "כספך": "כספכם"}
_ABLE = {"יכול": "יכולים", "יכולה": "יכולים", "רשאי": "רשאים", "רשאית": "רשאים", "זכאי": "זכאים", "זכאית": "זכאים",
         "צריך": "צריכים", "צריכה": "צריכים", "חייב": "חייבים", "חייבת": "חייבים", "רוצה": "רוצים"}
_YOU_ARE = re.compile(rf"(?<![א-ת])([ושכ]{{0,2}})(?:אתה|את)(\s+(?:לא\s+|גם\s+|עדיין\s+)?)({'|'.join(_ABLE)})(?![א-ת])")
_YOU = re.compile(r"(?<![א-ת])([ושכ]{0,2})אתה(?![א-ת])")
_SINGULAR = re.compile(rf"(?<![א-ת])([ושכ]{{0,2}}|ו?[שמ]?(?:לכש|כש))({'|'.join(sorted({*_PAST, 'הזמנת', *_FUTURE, *_POSSESSIVE}, key=len, reverse=True))})(?![א-ת])")
_LAW_QUOTE = re.compile(r'(”[^“\n]*“|“[^”\n]*”|(?<![א-ת])"[^"\n]{2,}"(?![א-ת]))')
_BEFORE_YOU = {"אם", "אז", "גם", "כך", "כי", "לא", "כבר", "ואז", "ואם", "עדיין", "רק", "כאשר", "אחרי", "לאחר", "מה", "עד"}


def _to_plural(text: str) -> str:
    text = _YOU_ARE.sub(lambda m: f"{m[1]}אתם{m[2]}{_ABLE[m[3]]}", text)
    text = _YOU.sub(r"\1אתם", text)

    def swap(m):
        prefix, word = m[1], m[2]
        if word in _POSSESSIVE:
            return prefix + _POSSESSIVE[word]
        before = re.findall(r"[א-ת]+|[^א-תs\s]", text[: m.start()])
        # "היא תוכל", "הזמנת מוצר": the same letters are also "she will" and nouns.
        ours = not before or not re.match("[א-ת]", before[-1]) or before[-1] in _BEFORE_YOU
        if ours and before and before[-1] == "לא" and len(before) > 1 and re.match("ה[א-ת]", before[-2]):
            ours = False
        if word in _FUTURE:
            return prefix + _FUTURE[word] if ours or prefix else m[0]
        if word in _AMBIGUOUS_PAST:
            after = text[m.end():].lstrip()
            verb = after.startswith("את ") or "ש" in prefix or (bool(before) and before[-1] in _BEFORE_YOU)
            return prefix + word + "ם" if verb else m[0]
        return prefix + word + "ם"

    return _SINGULAR.sub(swap, text)


def plural_address(value):
    """"אם קיבלת, תוכל לבטל" -> "אם קיבלתם, תוכלו לבטל". Quotes from the law stay as they are."""

    def fix(text):
        text = re.sub(r"(?<![א-ת])ו(?:לידע|ליידע|לידיע)(?![א-ת])", "וליידע", text)
        text = re.sub(r"(?<![א-ת])לידע(?![א-ת])", "ליידע", text)
        return "".join(part if i % 2 else _to_plural(part) for i, part in enumerate(_LAW_QUOTE.split(text)))

    return _map_strings(value, fix)


def singular_address(value) -> list:
    """Singular forms that are still there, for the live test."""
    return [t for t in _strings(value) if plural_address(t) != t]


def is_profession(name: str) -> bool:
    """"עורך דין", "רופא משפחה"; not "לשכת עורכי הדין", which is a body."""
    return any(re.match(rf"\s*ה?{re.escape(p)}(?![א-ת])", str(name)) for p in T.PROFESSIONS)


# ---------------------------------------------------------------------------
# Whoever was harmed is described first as the one harmed
# ---------------------------------------------------------------------------
_ABOUT_HER = re.compile(r"(?<![א-ת])(?:אותה|בה|לה|עליה|ממנה)(?![א-ת])")
_ABOUT_HIM = re.compile(r"(?<![א-ת])(?:אותו|בו|לו|עליו|ממנו)(?![א-ת])")
_SAYS_HARMED = re.compile(r"(?<![א-ת])[והש]*(?:נפגע|נפגעת|נפגעה|קורבן|קרבן|הותקף|הותקפה)(?![א-ת])")


def check_harmed(person: dict, question: str) -> dict:
    """Keep "did" and "harmed" only when they are made of the user's own words."""
    known = set().union(set(), *(_roots(w) for w in re.findall(r"[א-ת]+", question)))

    def own(clause):
        words = [w for w in re.findall(r"[א-ת]{2,}", clause)
                 if w not in _PLAIN_WORDS and not _ABOUT_HER.fullmatch(w) and not _ABOUT_HIM.fullmatch(w)]
        return bool(words) and all(_roots(w) & known for w in words)

    out = {k: v for k, v in person.items() if k not in ("did", "harmed", "ordinary") or own(v)}
    if "did" in person and "did" not in out:
        out["did_unclear"] = True  # they did something, so "harmed first" would be wrong
    return out


_FEMALE = {"ילדה", "נערה", "אמא", "אם", "אישה", "חברה", "תלמידה", "אחות", "בת", "מדריכה", "סבתא", "שכנה", "גננת", "מנהלת"}


def bare_name(who) -> str:
    words = re.findall(r"[א-ת]+", str(who))
    name = re.sub(r"^ה(?=[א-ת]{2})", "", words[0]) if words else ""
    return {"אבא": "אב", "אימא": "אמא"}.get(name, name)


def infer_harmed(people: list) -> list:
    """The planner often says what someone did but not to whom. "דחף אותה" with one girl in the
    story means her; "משך את הילד" names him. When it is not clear, nothing is added."""
    out = [dict(p) for p in people]
    names = [bare_name(p["who"]) for p in out]
    for i, actor in enumerate(out):
        did = actor.get("did")
        if not did:
            continue
        named = [j for j in range(len(out)) if j != i and re.search(rf"(?<![א-ת])[בל]?ה?{names[j]}(?![א-ת])", did)]
        if not named:
            her, him = _ABOUT_HER.search(did), _ABOUT_HIM.search(did)
            if bool(her) != bool(him):
                named = [j for j in range(len(out)) if j != i and (names[j] in _FEMALE) == bool(her)]
        if len(named) == 1 and not out[named[0]].get("harmed"):
            out[named[0]]["harmed"] = f"{actor['who']} {did}"
    return out


def _did_wrong(position: str) -> bool:
    """The model says this person did something, even if the planner did not."""
    return any(
        re.search(r"(?<![א-ת])[ושה]*(?:ביצע|ביצעה|תקף|תקפה|דחף|דחפה|בעט|בעטה|אחראי|אחראית|נושא|נושאת)(?![א-ת])", s)
        and not re.search(r"(?<![א-ת])[וש]?(?:לא|אינו|אינה|אין)(?![א-ת])", s) and not _SAYS_HARMED.search(s)
        for s in split_sentences(position))


_FORCE = re.compile(r"(?<![א-ת])ו?(?:דחפ?|דחפה|דחף|בעט|בעטה|הכה|היכה|הכתה|משך|משכה|זרק|זרקה|תפס|תפסה|הרביץ|הרביצה|סטר|סטרה)(?![א-ת])")


def _force_position(person: dict, sources: list) -> str:
    """The legal position of someone who used force, from the sections alone. Used when the
    model's own sentence was removed."""
    assault = next((s["n"] for s in sources if "הרי זו תקיפה" in s["text"]), None)
    if assault is None or not _FORCE.search(person.get("did", "")):
        return ""
    out = f"{T.FORCE_POSITION} [{assault}]."
    if person.get("age_group") == "adult":
        defence = next((s["n"] for s in sources if is_defence(s["text"])), None)
        return f"{out} {T.DEFENCE_POSITION.format(cite=f'[{defence}]')}" if defence else out
    age = next((s["n"] for s in sources if "לא יישא אדם באחריות" in s["text"] and "מלאו לו שתים עשרה" in s["text"]), None)
    line = T.UNDER_12_GIRL if bare_name(person["who"]) in _FEMALE else T.UNDER_12_BOY
    return f"{out} {line} [{age}]." if age else out


_LEGAL_WORDS = re.compile(r"\[\d+\]|תקיפה|אחריות|אחראי|עבירה|עברה|עונש|פטור|מותר|אסור|חוק|זכאי|רשאי|חייב")


def describe_harmed(people: list, planned: list, sources: list = ()) -> list:
    """Someone who did nothing wrong and was harmed is described first as the one harmed.
    Someone who also did something is described in the order of events: what they did, what was
    then done to them, their legal position."""

    def says(text, clause):
        words = [w for w in re.findall(r"[א-ת]{3,}", clause) if w not in _PLAIN_WORDS and not w.startswith("אות")]
        known = set().union(set(), *(_roots(w) for w in re.findall(r"[א-ת]+", text)))
        return all(_roots(w) & known for w in words)

    by_name = {}
    for p in planned:
        by_name.setdefault(bare_name(p["who"]), []).append(p)
    out = []
    for p in people:
        found = by_name.get(bare_name(p.get("who")), []) if isinstance(p, dict) else []
        plan = found[0] if len(found) == 1 else {}  # two people with the same name: do not guess
        harmed, did = plan.get("harmed"), plan.get("did")
        position = as_text(p.get("legal_position")) if isinstance(p, dict) else ""
        empty = position == T.NO_SECTION_FOR_PERSON
        if empty and harmed and not did:
            position = ""
        elif did and (empty or not _LEGAL_WORDS.search(position)):  # nothing, or only the story
            rebuilt = _force_position(plan, list(sources))
            if rebuilt:
                position = rebuilt
                p = {**p, "legal_position": position}
        if harmed and did:
            if not (says(position, did) and says(position, harmed)):
                p = {**p, "legal_position": f"{did}. אחר כך {harmed}. {position}".strip()}
        elif harmed and not plan.get("did_unclear") and not _did_wrong(position):
            her = bare_name(p["who"]) in _FEMALE or bool(_ABOUT_HER.search(harmed))
            ordinary = plan.get("ordinary", "")
            first, *rest = split_sentences(position) or [""]
            if _SAYS_HARMED.search(first) and not says(first, harmed) and len(first.split()) <= 6 and not CITE.search(first):
                position = " ".join(rest)  # "היא נפגעה בתקיפה;" does not say what happened
            if not (_SAYS_HARMED.search(first) and says(position, harmed)):
                title = "היא הנפגעת" if her else "הוא הנפגע"
                position = f"{title}: {harmed}. {position}".strip()
            denied = re.search(r"(?:אין|לא|אינה|אינו)\s[^.]*(?:אחריות|עבירה|עברה|אחראית|אחראי|אשמה)", position)
            if not denied or ordinary and not says(position, ordinary):
                if ordinary:  # the full line replaces a bare "אין עליה אחריות פלילית."
                    position = " ".join(s for s in split_sentences(position) if not (
                        len(s.split()) <= 5 and re.match(r"אין (?:עליה|עליו|לה|לו) אחריות", s)))
                line = T.HARMED_NO_OFFENCE.format(him="לה" if her else "לו", act=f" על כך ש{ordinary}" if ordinary else "")
                position = f"{position.rstrip(' .;')}. {line}."
            p = {**p, "legal_position": position}
        out.append(p)
    return out


_CHILD_DOES = re.compile(r"(?<![א-ת])((?:[ולבשמ]?ה)?(?:ילד|ילדה|נער|נערה|אב|אבא|אמא)) (ש[א-ת]{3,})(?![א-ת])")


def own_words_text(text: str, question: str) -> str:
    """The same inside a phrase: "האם הילד שנדבק יכול…" -> "האם הילד יכול…"."""
    return _CHILD_DOES.sub(lambda m: own_words_label(m[0], question), text)


# ---------------------------------------------------------------------------
# Under 12 there is no criminal liability at all
# ---------------------------------------------------------------------------
_UNDER_12 = re.compile(r"מתחת ל-?(?:12|שנים[- ]עשר|שתים[- ]עשרה)|(?:גיל|בן|בת)\s*-?(?:12|שתים[- ]עשרה|שתיים[- ]עשרה)(?!\d)|(?:12|שתים[- ]עשרה)\s+שנ")
_NO_NEED = re.compile(r"(?:אין|לא)\s+(?:צורך|צריך)")
_LAWSUIT = re.compile(r"תביעה\s+פלילית")


def under_12_sentence(sentence: str) -> str:
    girl = re.search(r"(?<![א-ת])ה?(?:ילדה|נערה|קטינה)(?![א-ת])", sentence)
    boy = re.search(r"(?<![א-ת])ה?(?:ילד|נער|קטין)(?![א-ת])", sentence)
    line = T.UNDER_12_GIRL if girl and not boy else T.UNDER_12_BOY
    return line + "".join(f" [{n}]" for n in dict.fromkeys(CITE.findall(sentence))) + "."


def fix_under_12(data: dict) -> dict:
    """"אין צורך בתביעה פלילית" suggests a choice. Under 12 the law allows no criminal
    liability, and code says exactly that. It is not an action, so it leaves the steps."""
    moved = []

    def wrong(s):
        return _NO_NEED.search(s) and (_UNDER_12.search(s) or _LAWSUIT.search(s)) or (
            _LAWSUIT.search(s) and _UNDER_12.search(s))

    def fix(s):
        return under_12_sentence(s) if wrong(s) else _LAWSUIT.sub("הליך פלילי", s)

    def fix_step(s):
        if wrong(s):
            moved.append(under_12_sentence(s))
            return ""
        return _LAWSUIT.sub("הליך פלילי", s)

    out = {k: (v if k == "steps" else _edit_sentences(v, fix)) for k, v in data.items()}
    out["steps"] = [s for s in _edit_sentences(data.get("steps") or [], fix_step) if s]
    if moved and T.UNDER_12_BOY not in as_text(out) and T.UNDER_12_GIRL not in as_text(out):
        out["uncertainty"] = "\n".join(filter(None, [as_text(out.get("uncertainty")), moved[0]]))
    return out


# ---------------------------------------------------------------------------
# "מה לא בטוח"
# ---------------------------------------------------------------------------
def as_text(value) -> str:
    """The model sometimes returns a list where a string was asked for."""
    return "\n".join(s.strip() for s in _strings(value) if s.strip())


MAX_UNCERTAIN = 4
_ADVICE = re.compile(r"משטרה|תלונה|עור(?:ך|כת|כי|כות)[- ־]ה?דין|עו[\"״]ד|ייעוץ|רווחה")


def uncite_advice(steps: list) -> list:
    """Going to the police or to a lawyer is advice, not something a section says, so a citation
    there is misleading."""
    def fix(s):
        if not isinstance(s, str) or not _ADVICE.search(s) or quantities(s) or _UNDER_12.search(s):
            return s
        return re.sub(r"\s*\[\d+\]", "", s)

    return [fix(s) for s in steps]


_PINNED = {*T.DEFENCE_MISSING, T.AGE_MISSING}  # open conditions that code knows to be decisive

# Something the user can still do, or an answer to it. That it has not happened is not a doubt.
_ACTION = re.compile(
    r"(?<![א-ת])[וש]?(?:ביטל[א-ת]*|בוטל[א-ת]*|יבטל[א-ת]*|הודיע[א-ת]*|יודיע[א-ת]*|הודעת[א-ת]*|שלח[א-ת]*|נשלח[א-ת]*|"
    r"הגיש[א-ת]*|הגשת[א-ת]*|הוגש[א-ת]*|פנה|פנו|פנתה|פניתם|התלוננ[א-ת]*|התלונן|דרש[א-ת]*|ביקש[א-ת]*|תיעד[א-ת]*|צילמ[א-ת]*|"
    r"(?:נתנ|מסר|נמסר|קיבל|התקבל)[א-ת]*\s+(?:[א-ת]+\s+)?(?:את\s+)?ה?(?:הודעה|ביטול|החזר|אישור|תלונה)[א-ת]*)(?![א-ת])")
_ASKS = re.compile(r"^(?:אם|כמה|מתי|מה|מי|איפה|היכן|איך|באיזה|באיזו|לאיזה|בן כמה|בת כמה|בני כמה)(?![א-ת])")
_ABOUT_AGE = re.compile(r"(?<![א-ת])[בהלמ]?(?:גיל[א-ת]*|בן כמה|בת כמה|בני כמה)(?![א-ת])")


def unknown_line(item: str) -> str:
    """"האם המוכר ישראלי?" -> "לא כתוב אם המוכר ישראלי"."""
    item = re.sub(r"^(?:לא (?:כתוב|ידוע|ברור|צוין)(?: מהתיאור)?[:,]?\s*)", "", item.strip(" .?"))
    item = re.sub(r"^האם\s+", "אם ", item)
    return T.UNKNOWN_LINE.format(q=item if _ASKS.match(item) else f"אם {item}")


def key_unknowns(plan: dict, sources: list, question: str) -> list:
    """The planner's unknowns that are worth showing, or the usual ones for this kind of deal."""
    age_given = re.search(r"(?:בן|בת|גיל)\s+(?:ה[-־ ]?)?\d", question)
    found = [u for u in plan.get("key_unknowns") or []
             if not _ACTION.search(u) and not (age_given and _ABOUT_AGE.search(u))]
    if not found:
        found = [u for s in sources for u in T.DEFAULT_UNKNOWNS.get(s["section_title"], [])]
    return found[:3]


def compose_uncertainty(text, unknowns: list, check: dict, unanswered: list) -> str:
    """At most MAX_UNCERTAIN lines, without repeats: facts that would change the answer, open
    conditions of the sections, the model's own remarks, questions with no section. The first
    remark and the first unanswered question always get a place."""
    remarks = []
    for s in split_sentences(as_text(text)):
        if not _LEANS.match(s):
            remarks.append(unknown_line(s) if s.startswith("האם") and not re.search("משפיע|תלוי", s) else s)
        elif remarks:  # "אם לא, …" shares the line, and the fate, of what it answers
            remarks[-1] = re.sub(r"(?<![.!?;\]])$", ".", remarks[-1]) + " " + s
    groups = [
        [unknown_line(u) for u in unknowns],
        [unknown_line(m) for c in check.values() for m in c["missing"] if len(m) <= 110],
        remarks,
        [T.UNANSWERED_LINE.format(q=q) for q in unanswered],
    ]
    pinned = [unknown_line(m) for c in check.values() for m in c["missing"] if m in _PINNED]
    groups[0] = list(dict.fromkeys(pinned + ([] if len(set(pinned)) >= 3 else groups[0])))
    groups[:3] = [[s for s in g if not _ACTION.search(s)] for g in groups[:3]]
    if any(_UNDER_12.search(s) for g in groups[:3] for s in g):  # it says more than "בן כמה הילד"
        groups[0] = [s for s in groups[0] if _UNDER_12.search(s) or not _ABOUT_AGE.search(s)]
    chosen, seen, age_said = [], [], False
    candidates = [(place, i, s) for place, g in enumerate(groups) for i, s in enumerate(g)]
    first = [c for c in candidates if c[1] == 0 and c[0] >= 2]
    first += [c for c in candidates if c[0] == 0][: MAX_UNCERTAIN - len(first)]
    if pinned:  # so that the model's remark is compared with them
        first = [c for c in candidates if c[0] == 0][: MAX_UNCERTAIN - 1] + first
    for c in first + candidates:
        words = _content_words(split_sentences(c[2])[0] if c[0] == 2 else c[2])
        about_12 = bool(_UNDER_12.search(c[2]))
        if c in chosen or len(chosen) >= MAX_UNCERTAIN or not words or about_12 and age_said:
            continue
        if c[0] == 2 and seen and len(words & set().union(*seen)) >= 0.5 * len(words):
            continue  # a remark that only repeats the lines above it
        if c[0] < 3 and any(len(words & old) >= 0.6 * min(len(words), len(old)) for old in seen):
            continue
        age_said = age_said or about_12
        seen.append(words)
        chosen.append(c)
    return "\n".join(s for _, _, s in sorted(chosen))


def _content_words(text: str) -> set:
    skip = _PLAIN_WORDS | {"כתוב", "האם", "אם", "היה", "היתה", "הייתה", "ברור", "ידוע"}
    return {re.sub(r"^[ושהבלמכ](?=[א-ת]{3})", "", w) for w in re.findall(r"[א-ת]{2,}", text) if w not in skip}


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


# Regulations are the minister's, whatever body the model credits them to.
_REGULATIONS_OF = re.compile(
    r"((?<![א-ת])[ושהבלמכ]{0,3}תקנות(?:\s+(?!אתר|באתר|של|מול|עם|אצל|דרך)[א-ת]+){0,3}?\s+(?:של\s+)?)"
    rf"ה?(?:מינהל הסדרה ואכיפת חוקי ה?עבודה|משרד העבודה{_MINISTRY_TAIL})(?![א-ת])")
_CONTACT_BEFORE = re.compile(
    r"(?<![א-ת])ו?(?:ש?ל?(?:פנות|התקשר|התלונן|דווח|שאול|ברר|התייעץ|היעזר|הגיש)|פני[יה]ה|תלונה|פנו|אצל|מול)(?![א-ת])[^.;,]*$")


def update_labour_names(data: dict) -> dict:
    """Replace outdated labour-authority names (call only when the topic is employment).

    Where the reader is told whom to turn to, every old name becomes the enforcement
    administration. Elsewhere a minister or a ministry stays one, under the current title:
    the law gives powers to the minister, and handing them to another body would be wrong.
    """
    def in_text(text):
        def swap(m):
            if _CONTACT_BEFORE.search(text[: m.start()] + " ") or not re.search("שר העבודה|משרד העבודה", m[0]):
                return m[1].replace("ה", "") + T.LABOUR_BODY
            return m[1] + ("משרד העבודה" if "משרד" in m[0] else "שר העבודה")

        return _OLD_NAMES.sub(swap, text)

    return {
        key: _swap(_OLD_NAMES, T.LABOUR_BODY, value) if key == "who_to_contact" else _map_strings(value, in_text)
        for key, value in data.items()
    }


# ---------------------------------------------------------------------------
# A step states the limit instead of sending the reader to the regulations
# ---------------------------------------------------------------------------
_CHECKS_REGULATIONS = re.compile(
    r",?\s*(?<![א-ת])ו?ל(?:בדוק|ברר|עיין|קרוא|חפש|ראות|וודא|היעזר|הסתכל)(?![א-ת])[^.;]*?(?<![א-ת])[בהלומ]{0,2}תקנות(?![א-ת])[^.;]*[.;]?"
    r"|(?<![א-ת])לפנות [^.;]*?(?:מידע|פרטים|בירור|הסבר)[^.;]*?(?<![א-ת])[בהלומ]{0,2}תקנות(?![א-ת])[^.;]*[.;]?")


def _hours_in(text: str):
    """{"day": "8", "week": "40"} from the words of the law, or None."""
    m = re.search(r"לא יועסק נער יותר מ(\S+) שעות עבודה ליום ו(\S+) שעות עבודה לשבוע", text)
    day, week = (_number(m[1]), _number(m[2])) if m else (None, None)
    return {"day": f"{day[0]:g}", "week": f"{week[0]:g}"} if day and week else None


def _hours_limit(text: str, ages: list):
    hours = _hours_in(text)
    return T.LIMIT_HOURS.format(**hours) if hours else None


# "the law gives no number of hours", next to a section that gives one
_NO_HOURS_CLAUSE = re.compile(
    r",? ?(?<![א-ת])(?:ולכן|אך|אבל|לכן) (?:החוק|הסעיף|המקורות) (?:אינו|לא|אינם) (?:קובע|מציינ|מציין|מפרט)(?:ים)? (?:את )?ה?מספר[^.,;\[]*?(?=\s*(?:\[|[.,;]|$))")
_NO_HOURS_LINE = re.compile(r"שעות.*(?:אינו|לא|אינן|אינם) (?:מצוינ|מצוין|מופיע|מפורט|כתוב)\S* (?:במקורות|בחוק|בסעיפים)")
_HOURS_BY_REGULATION = re.compile(r"מספר ה?שעות[^.,;\[]*?(?<![א-ת])בתקנות(?: שיקבע השר| השר| של שר העבודה)?(?![א-ת])")


def _say_hours(data: dict, texts: dict) -> dict:
    """Section 2א leaves the hours of holiday work to regulations, and the general limit is in
    section 20. The first is true and stays; "there is no number" goes, and the short answer
    gives the general limit too."""
    n, hours = next(((n, h) for n, text in texts.items() if (h := _hours_in(text))), (None, None))
    if not hours:
        return data
    out = dict(data)
    if isinstance(data.get("law_explanation"), str):
        parts = data["law_explanation"].split("\n")
        out["law_explanation"] = "\n".join(
            _NO_HOURS_CLAUSE.sub("", p) if "שעות" in p else p for p in parts)
    if isinstance(data.get("uncertainty"), str):
        out["uncertainty"] = "\n".join(s for s in data["uncertainty"].split("\n") if not _NO_HOURS_LINE.search(s))
    short = data.get("short_answer")
    if isinstance(short, str) and not {f for f in re.findall(r"\d+", CITE.sub("", short))} & set(hours.values()):
        out["short_answer"] = _HOURS_BY_REGULATION.sub(
            lambda m: f"{m[0]} {T.LIMIT_HOURS_RULE.format(**hours, n=n)}", short, count=1)
    return out


def _night_limit(text: str, ages: list):
    if not re.search(r"(?:נער|ילד) לא יועסק[^.]*בלילה", text):
        return None
    m = re.search(r"”לילה“, לגבי ילד[^:]*?(\d{2}:\d{2}) ובין (\d{2}:\d{2})", text)
    # For someone older the hours depend on whether compulsory education still covers them.
    return T.LIMIT_NIGHT.format(start=m[1], end=m[2]) if m and ages and max(ages) < 16 else T.LIMIT_NIGHT_OTHER


def _breaks_limit(text: str, ages: list):
    return T.LIMIT_BREAKS if re.search(r"תופסק עבודתו למנוחה", text) else None


# (what the step is about, the limit as the law's text gives it)
_LIMITS = [(re.compile(r"שעות(?! הלילה)|שעתי|משך העבודה"), _hours_limit), (re.compile(r"ליל"), _night_limit),
           (re.compile(r"הפסק|מנוחה"), _breaks_limit)]


def state_limits(result: tuple, texts: dict, ages: list) -> tuple:
    """"לבדוק את התקנות לגבי מספר השעות" -> the limit itself, when a cited section states it.
    texts: {n: whole text} of the cited sections. Every number is read from that text."""
    original, cited, uncited, words = result
    data = _say_hours(original, texts)
    steps, changed = [], data != original
    for step in data.get("steps") or []:
        m = _CHECKS_REGULATIONS.search(step) if isinstance(step, str) else None
        limits = []
        for topic, limit_of in _LIMITS if m else []:
            if topic.search(m[0]):
                limits += next(([f"{said} [{n}]"] for n, text in texts.items() if (said := limit_of(text, ages))), [])
        if not limits:
            steps.append(step)
            continue
        changed = True
        rest = (step[: m.start()].strip(" ,;"), step[m.end():].strip())
        steps += [s for s in rest if s and not re.fullmatch(r"לפנות ל\S+", s)] + limits
    if not changed:
        return result

    def said_elsewhere(i):
        amounts = quantities(steps[i])
        return amounts and any(j != i and amounts <= quantities(s) and (s != steps[i] or j < i)
                               for j, s in enumerate(steps) if isinstance(s, str))

    steps = [s for i, s in enumerate(steps) if not said_elsewhere(i) or s in original["steps"]]
    data, still_cited, dropped = renumber_citations({**data, "steps": list(dict.fromkeys(steps))}, cited)
    return data, still_cited, dropped + uncited, words


# ---------------------------------------------------------------------------
# Links are built by code only
# ---------------------------------------------------------------------------
_URL = re.compile(r"(?:https?://|www\.)\S+|\b[\w-]+(?:\.[\w-]+)*\.(?:gov|org|co|muni|ac)\.il\S*", re.I)


def strip_urls(value):
    """Remove every web address the model wrote."""
    return _map_strings(value, lambda s: _URL.sub("", s).strip() if _URL.search(s) else s)


MAX_SEARCH_WORDS = 3


def kolzchut_link(phrases: list):
    """Return (keywords, search URL) or None: at most MAX_SEARCH_WORDS words. A phrase that
    does not fit is skipped rather than cut in the middle.
    The app only shows this link; it never opens it."""
    words = []
    for phrase in phrases:
        new = [w for w in phrase.split() if w not in words]
        if not words or len(words) + len(new) <= MAX_SEARCH_WORDS:
            words += new[:MAX_SEARCH_WORDS]
    query = " ".join(words)
    return (query, T.KOLZCHUT_SEARCH_URL.format(query=quote(query, safe=""))) if query else None
