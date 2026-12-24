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


def _edit_sentences(value, fn):
    """Rebuild every string from fn(sentence); an empty result drops the sentence. Strings
    in which nothing changed are returned as they were."""

    def edit(text):
        before = split_sentences(text)
        after = [fn(s) for s in before]
        if after == before:
            return text
        return re.sub(r"\s*;$", ".", " ".join(s for s in after if s))

    return _map_strings(value, edit)


# The parts in which a claim can be removed. A contact's name is not a claim.
CLAIM_PARTS = ("short_answer", "law_explanation", "steps", "uncertainty")


def _edit_claims(data: dict, fn) -> dict:
    """Apply fn to every sentence of the answer and tidy up what was emptied."""
    out = dict(data)
    for key in CLAIM_PARTS:
        if key in out:
            out[key] = _edit_sentences(out[key], fn)
    out["steps"] = [s for s in out.get("steps") or [] if s]
    people = []
    for p in out.get("people") or []:
        if isinstance(p, dict) and p.get("legal_position"):
            p = {**p, "legal_position": _edit_sentences(p["legal_position"], fn) or T.NO_SECTION_FOR_PERSON}
        people.append(p)
    out["people"] = people
    out["who_to_contact"] = [
        {**c, "why": _edit_sentences(c.get("why", ""), fn)} if isinstance(c, dict) else c
        for c in out.get("who_to_contact") or []
    ]
    if data.get("short_answer") and not out["short_answer"]:
        rest = split_sentences(as_text(out.get("law_explanation")))
        out["short_answer"] = rest[0] if rest else T.NO_CLEAR_ANSWER
    return out


# ---------------------------------------------------------------------------
# Does each section fit the facts? (the check runs in sources_wikisource.check_sections)
# ---------------------------------------------------------------------------
STATUSES = ("applies", "depends", "does_not_apply")
_NOTHING = re.compile(r"^(?:אין|לא צוין|לא צוינו|לא רלוונטי|ללא|none|n/?a|[\s\-–—.]*)$", re.I)


def _items(value) -> list:
    return [s.strip(" .") for s in _strings(value) if not _NOTHING.match(s.strip(" ."))]


def read_section_check(raw, sources: list) -> dict:
    """{source number: {"status", "missing": [...], "states": [sub-question numbers]}}.

    Only "does_not_apply" removes a section: an unknown fact never does. A section said to
    apply that matches no fact and answers no practical question is at most conditional. One
    that the reranker chose for a practical question and that was rejected while open
    conditions were listed is conditional too: the reason was an unknown fact."""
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
        if status == "does_not_apply" and valid[int(m[0])].get("answers") and _items(item.get("missing")):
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
    return _edit_claims(data, lambda s: "" if unfit & {int(n) for n in CITE.findall(s)} else s)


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

    return _edit_claims(data, fix)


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


def read_covered(raw) -> dict:
    """{sub-question number: [source numbers]} from the answer model's "covered" field."""
    out = {}
    for key, value in raw.items() if isinstance(raw, dict) else []:
        if re.search(r"\d+", str(key)):
            values = value if isinstance(value, list) else [value]
            out[int(re.search(r"\d+", str(key))[0])] = [int(n) for v in values for n in re.findall(r"\d+", str(v))]
    return out


def uncovered_questions(sub_questions: list, unanswered: list, covered: dict, texts: dict) -> list:
    """The sub-questions whose rule no fitting section states. The reranker saw only titles;
    the answer model read the sections, so its verdict decides, when it gave one.
    texts: {n: text} of the sections that fit."""
    if not covered:
        return list(unanswered)
    return [
        q for i, q in enumerate(sub_questions, 1)
        if not any(n in texts and _can_state(q, texts[n]) for n in covered.get(i, []))
    ]


# ---------------------------------------------------------------------------
# Quantities: no deadline, duration or amount without a source
# ---------------------------------------------------------------------------
_UNITS = {
    "יום": "יום", "ימים": "יום", "שעה": "שעה", "שעות": "שעה", "דקות": "דקה", "דקה": "דקה",
    "שבוע": "שבוע", "שבועות": "שבוע", "חודש": "חודש", "חודשים": "חודש", "חדשים": "חודש",
    "שנה": "שנה", "שנים": "שנה", "אחוז": "אחוז", "אחוזים": "אחוז", "%": "אחוז",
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


def quantities(text: str) -> set:
    """{(value, unit)} for every number with a unit, in digits or in Hebrew words."""
    tokens = re.findall(r'\d+(?:[.,]\d+)*|%|₪|ש["״]ח|[א-ת]+', text)
    out = set()
    for i, tok in enumerate(tokens):
        bare = re.sub(r"^[ושהבלמכ]{1,2}(?=(?:יומיים|שעתיים|שבועיים|חודשיים|שנתיים)$)", "", tok)
        if bare in _PAIRS:
            out.add((2.0, _PAIRS[bare]))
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


def require_quantity_sources(data: dict, texts: dict, question: str) -> dict:
    """A sentence with a quantity and no citation gets the citation of the source that states
    it, or is removed. texts maps the numbers of the usable sources to what the model read."""
    stated = {n: quantities(text) for n, text in texts.items()}
    source_words = {
        n: set().union(*(_roots(w) for w in re.findall(r"[א-ת]{3,}", text))) for n, text in texts.items()
    }
    own_numbers = {float(x) for x in re.findall(r"\d+", question)} | {v for v, _ in quantities(question)}

    def fix(sentence):
        found = {q for q in quantities(sentence) if q[0] not in own_numbers and q != (12.0, "שנה")}
        if not found or CITE.search(sentence):
            return sentence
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

    return _edit_claims(data, fix)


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
_TRAILING_CITE = re.compile(r",?\s+(?:לפי|על[- ]פי)\s+((?:\[\d+\]\s*)+)([.!?;]?)$")
_SAME_SECTION = re.compile(r"(לפי|על[- ]פי)\s+(?:אותו|אותה)\s+(?:סעיף|תקנה)")


def fix_citation_wording(value):
    """"לפי [1], זו תקיפה [1]." -> "זו תקיפה [1]."; a number is a reference, not a name."""

    def fix(sentence):
        sentence = _SAME_SECTION.sub(r"\1 החוק", sentence)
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
    """Keep "harmed" only when it is made of the user's own words."""
    known = set().union(*(_roots(w) for w in re.findall(r"[א-ת]+", question)))
    words = [w for w in re.findall(r"[א-ת]{2,}", person.get("harmed", ""))
             if w not in _PLAIN_WORDS and not _ABOUT_HER.fullmatch(w) and not _ABOUT_HIM.fullmatch(w)]
    if words and all(_roots(w) & known for w in words):
        return person
    return {k: v for k, v in person.items() if k != "harmed"}


def describe_harmed(people: list, planned: list) -> list:
    """Open the position of each harmed person with what was done to them, unless the
    model's first sentence already says they were harmed."""

    def name(who):
        words = re.findall(r"[א-ת]+", str(who))
        return re.sub(r"^ה(?=[א-ת]{2})", "", words[0]) if words else ""

    by_name = {}
    for p in planned:
        by_name.setdefault(name(p["who"]), []).append(p.get("harmed", ""))
    out = []
    for p in people:
        harm = by_name.get(name(p.get("who")), []) if isinstance(p, dict) else []
        if len(harm) == 1 and harm[0]:  # two people with the same name: do not guess
            position = as_text(p.get("legal_position"))
            first = (split_sentences(position) or [""])[0]
            if not _SAYS_HARMED.search(first):
                title = "היא הנפגעת" if _ABOUT_HER.search(harm[0]) else (
                    "הוא נפגע" if _ABOUT_HIM.search(harm[0]) else "מי שנפגע")
                p = {**p, "legal_position": f"{title}: {harm[0]}. {position}".strip()}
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


MAX_MISSING = 4


def add_missing(uncertainty, check: dict) -> str:
    """Add what the story leaves open for the sections that depend on it: short, no repeats."""
    lines = split_sentences(as_text(uncertainty))
    seen = [_content_words(line) for line in lines]
    added = []
    age_said = any(_UNDER_12.search(line) for line in lines)
    for item in (m for c in check.values() for m in c["missing"]):
        words = _content_words(item)
        if len(item) > 110 or not words or len(added) >= MAX_MISSING:
            continue
        if _UNDER_12.search(item):  # one line about the age is enough, in whatever words
            if age_said:
                continue
            age_said = True
        if any(len(words & old) >= 0.6 * len(words) for old in seen):
            continue
        seen.append(words)
        added.append(T.MISSING_LINE.format(q=item.rstrip("?")))
    return "\n".join(filter(None, [as_text(uncertainty), *added]))


def _content_words(text: str) -> set:
    skip = _PLAIN_WORDS | {"האם", "אם", "היה", "היתה", "הייתה", "ברור", "ידוע"}
    return {re.sub(r"^[ושהבלמכ](?=[א-ת]{3})", "", w) for w in re.findall(r"[א-ת]{2,}", text) if w not in skip}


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
