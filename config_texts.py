"""Editable texts for Gemi Mishpat: system prompt, emergency keywords and contacts.

Later stages can change the content here without touching app.py.
"""

# Bump this whenever the prompt or facts change, so old cached answers are not reused.
PROMPT_VERSION = "4.0"

# ---------------------------------------------------------------------------
# Contact directory. The model never writes a phone number; the app attaches the
# number here, matched on the body's name, so a number can never land on the
# wrong body. "keywords" are matched inside the name the model wrote.
# ---------------------------------------------------------------------------
LABOUR_BODY = "מינהל הסדרה ואכיפת חוקי עבודה"

# An entry has a "phone", a "link", or both. Add a link only after checking it.
CONTACT_DIRECTORY = [
    {
        "keywords": ["מינהל הסדרה", "מנהל הסדרה", "אכיפת חוקי עבודה", "אכיפת חוקי העבודה"],
        "label": LABOUR_BODY,
        "link": "https://www.gov.il/he/departments/units/regularization-and-enforcement",
    },
    {
        "keywords": ["רשות להגנת הצרכן", "רשות הגנת הצרכן", "ועדה להגנת הצרכן", "משרד להגנת הצרכן"],
        "label": "הרשות להגנת הצרכן ולסחר הוגן",
        "link": "https://www.gov.il/he/service/filing_a_complaint_to_fair_trade_authority",
    },
    {"keywords": ["משטרה", "משטרת"], "label": "משטרה", "phone": "100"},
    {
        "keywords": ['מד"א', "מדא", "אמבולנס", "מגן דוד"],
        "label": 'מד"א',
        "phone": "101",
    },
    {
        "keywords": ["רווחה", "עובדת סוציאלית", "עובד סוציאלי", "עו\"ס", "ילדים בסיכון"],
        # "משרד העבודה והרווחה" is a labour authority, not the 118 child-protection hotline.
        "exclude": ["עבודה", "תעסוקה", "מפקח", "שכר", "נוער עובד"],
        "label": "מוקד 118 של משרד הרווחה",
        "phone": "118",
    },
    {"keywords": ["105", "פגיעה ברשת"], "label": "מוקד 105", "phone": "105"},
    {
        "keywords": ['ער"ן', "ערן", "תמיכה רגשית"],
        "label": 'ער"ן',
        "phone": "1201",
    },
]

# Short numbers that must be stripped from model output wherever they appear.
DIRECTORY_PHONES = [e["phone"] for e in CONTACT_DIRECTORY if e.get("phone")]

# Names that old law texts use. In employment questions they become LABOUR_BODY.
LABOUR_OLD_NAMES = [
    "משרד העבודה והרווחה", "משרד העבודה", "מפקח עבודה", "מפקח העבודה",
    "שר העבודה והרווחה", "שר העבודה", "הממונה על עבודת הנוער", "ממונה על עבודת הנוער",
]

# What to write instead of a phone number for a body that is not in the directory.
CONTACT_HOW_FALLBACK = "דרך האתר הרשמי של הגוף"
# A profession is not one body with an official site, so it gets only its purpose line.
PROFESSIONS = ["עורך דין", "עורכת דין", "עורכי דין", 'עו"ד', "עו״ד", "רופא", "רופאה", "פסיכולוג", "פסיכולוגית",
               "פסיכיאטר", "פסיכיאטרית", "יועץ", "יועצת", "מטפל", "מטפלת", "מגשר", "מגשרת", "רואה חשבון",
               "מורה", "מחנך", "מחנכת", "מדריך", "מדריכה", "הורה", "הורים", "ההורים"]
CONTACT_LINK_TEXT = "לאתר הרשמי"

# Kol Zchut is only linked to. The app never sends it a request.
KOLZCHUT_SEARCH_URL = "https://www.kolzchut.org.il/he/מיוחד:חיפוש?search={query}"
KOLZCHUT_LABEL = "לקריאה נוספת — חיפוש בכל זכות:"

# Added by code to "מה לא בטוח" for a practical question with no matching section.
UNANSWERED_LINE = "לא מצאתי בספר החוקים הפתוח סעיף שעונה על: {q}"

# Added by code to "מה החוק אומר" when the answer does not cite a section that answers one of the
# practical questions. The law's own words follow, in a block of their own.
QUOTES_TITLE = "מלשון החוק"
QUOTE_LEAD = "לפי {section} ב{law}:"

# Steps written by code from a cited section, instead of sending the reader to look a limit up.
LIMIT_HOURS = "לוודא שלא עובדים יותר מ-{day} שעות ביום ו-{week} שעות בשבוע"
LIMIT_HOURS_RULE = "(הכלל: לא יותר מ-{day} שעות ביום ו-{week} שעות בשבוע [{n}])"
LIMIT_NIGHT = "לוודא שלא עובדים בלילה, בין {start} ל-{end}"
LIMIT_NIGHT_OTHER = "לוודא שלא עובדים בשעות הלילה שכתובות בחוק"
LIMIT_BREAKS = "לוודא שיש הפסקות כמו שכתוב בחוק"

# Added by code to "מה לא בטוח" for a fact that the story does not give; {q} starts with "אם" or
# a question word.
UNKNOWN_LINE = "לא כתוב {q}"

# Unknowns that always matter for a deal of this kind, when the planner named none.
DEFAULT_UNKNOWNS = {
    "עסקת מכר מרחוק": ["אם המוכר הוא עסק ישראלי", "כמה ימים עברו מאז שקיבלתם את המוצר"],
}

# A faulty product after a cancelled deal: the law tells the buyer to keep it ready for the
# dealer, not to send it back.
KEEP_ITEM_STEP = "להעמיד את המוצר לרשות המוכר במקום שבו קיבלתם אותו, ולהודיע לו על כך"
KEEP_ITEM_LAW = "אחרי הביטול מעמידים את המוצר לרשות המוכר במקום שבו קיבלתם אותו, ומודיעים לו על כך"

# Closes the line about someone who was harmed and did nothing wrong.
FORCE_POSITION = "הפעלת כוח כזו על אדם בלי הסכמתו נחשבת תקיפה"
HARMED_NO_OFFENCE = "לפי מה שכתבתם, אין {him} אחריות פלילית{act}"

# Added by code when a minor may be under the age of criminal liability and no age is given.
AGE_QUESTION = "מאיזה גיל יש אחריות פלילית"
AGE_MISSING = "האם הקטין שעשה את המעשה מתחת לגיל 12"

# Defending another person is lawful only under conditions, which the story rarely settles.
# Code uses these lines when the model decides about the defence instead of stating them.
DEFENCE_MISSING = ["האם התקיפה עדיין נמשכה ברגע ההתערבות", "האם הכוח שהופעל היה סביר"]
DEFENCE_SHORT = "למי שהתערב היה מותר להשתמש בכוח רק אם עצר תקיפה שקרתה באותו רגע, ובכוח סביר"
DEFENCE_POSITION = (
    "מותר להשתמש בכוח כדי להגן על אדם אחר רק אם זה עוצר תקיפה שקורית באותו רגע, ורק בכוח סביר {cite}. "
    "אם התקיפה כבר נגמרה, או שהכוח לא היה סביר, זו עלולה להיות תקיפה."
)

# Used when removing a claim about a section that does not fit leaves nothing behind.
NO_SECTION_FOR_PERSON = "לא נמצא סעיף שמתאים למה שתואר"
NO_CLEAR_ANSWER = "לפי הסעיפים שנמצאו אי אפשר לתת תשובה ברורה."

UNDER_12_BOY = "אם הילד מתחת לגיל 12, לפי החוק אי אפשר להטיל עליו אחריות פלילית"
UNDER_12_GIRL = "אם הילדה מתחת לגיל 12, לפי החוק אי אפשר להטיל עליה אחריות פלילית"

# Sentences that code writes; the faithfulness check leaves them alone.
CODE_SENTENCES = [
    UNDER_12_BOY, UNDER_12_GIRL, DEFENCE_SHORT, *DEFENCE_POSITION.replace(" {cite}", "").split(". "), KEEP_ITEM_STEP,
    KEEP_ITEM_LAW, FORCE_POSITION, NO_SECTION_FOR_PERSON, NO_CLEAR_ANSWER,
]

# The only facts the model may state with specific details (ages, numbers, conditions).
VERIFIED_FACTS = [
    "בישראל, ילד מתחת לגיל 12 לא נושא באחריות פלילית.",
    "מותר להשתמש בכוח כדי להגן על אדם אחר רק כדי לעצור תקיפה שקורית באותו רגע, ורק בכוח סביר. כוח אחרי שהתקיפה הסתיימה עלול להיחשב תקיפה בעצמו.",
]

# ---------------------------------------------------------------------------
# System prompt (English; the model answers in Hebrew). Kept compact because
# the Groq free tier is ~8,000 tokens per minute, shared with other apps.
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = """You are "ג'מי משפט", a general legal-information assistant about Israeli law. You are not a lawyer and do not give legal advice. Answer in simple, respectful Hebrew that a 13-year-old understands, without talking down.

You receive the question, a PEOPLE list (adult, minor or unknown) and numbered SOURCES: sections of Israeli law from the Open Law Book.

Every source was already checked against the facts. For a source listed under OPEN CONDITIONS, say what it means if the condition holds and if it does not; never write as if you knew. Do not repeat those conditions in "uncertainty"; the app adds them.

Rules:
- LANGUAGE: every value is entirely in Hebrew. Not one English word. WRONG: "הדחיפה constitute assault". RIGHT: "הדחיפה היא תקיפה".
- Use only the SOURCES and VERIFIED FACTS. After each legal claim add its source number, like [2], after a space and never attached to a letter (WRONG: "ב[2]"). short_answer has at most 3 numbers. Never write the word "סעיף" or a section number. WRONG: "זו תקיפה (לפי סעיף 378)". RIGHT: "זו תקיפה [2]".
- A number of days, hours, an age or an amount may appear only if it is in the SOURCES or VERIFIED FACTS, always with [n], in steps too. Otherwise say there is a limit, without a number. Never invent laws or rights.
- FAITHFUL: every sentence with [n] says only what source n says: who does what, to whom, on which condition. A number after "סעיף" inside a source is a section number, never days. Do not add costs (such as delivery), rights or steps that no source mentions. A rule that frees from liability is never a reason why someone is liable.
- What the sources do not cover goes in "uncertainty"; stay general there.
- SUB_QUESTIONS: law_explanation gives the practical answer (the actual hours, times, conditions) to EACH one that a source answers, with [n].
- WHO A RULE COVERS: check DEFINED TERMS. In the youth-work law a 15-year-old is a "ילד" and so also a "נער"; a rule only for a "צעיר" (16 or older) does not cover them.
- EXCEPTIONS: if a source overrides another and fits the situation, answer by it alone; the general rule's conditions do not appear anywhere. E.g. החופש הגדול is an official school vacation, so compulsory education, apprenticeship and permits do not come up.
- PERMITS (היתר, אישור): a step only if a source requires one for this exact situation. Otherwise leave it out.
- short_answer: one sentence, at most 35 words, with [n], that answers the legal question. It says only what a source states: never promise a refund, a right or a duty that no source gives this person. If what someone did is allowed or forbidden only under a condition, the sentence states that condition. WRONG: "האב יכול להשתמש בכוח סביר כדי לעצור אותה" / "כן, אם מתקיימים תנאי החוק". RIGHT: "הדחיפה והבעיטה הן תקיפה, ולאב היה מותר להתערב רק אם עצר תקיפה שקרתה באותו רגע, ובכוח סביר [1][2]" / "כן, בעבודה קלה ובשעות מוגבלות [1]". Never a punishment. Safety advice first only if danger is happening now or may return.
- "people": EVERY person in the story separately, also one whose action is not illegal (letting a friend cut in line is not a legal matter; say so). "who" uses the user's own words for the person and what they did ("הילד שדחף ובעט"); never a new verb. legal_position says what the law says about what they did, never just "קטין" or "מבוגר". Never leave a phrase unfinished and never write three dots. Someone marked HARMED and not DID is first described as the one harmed, then their own position. RIGHT: "היא הנפגעת: דחפו אותה ובעטו בה. לתת לחברה לעקוף בתור זו לא עבירה, ולכן אין לה אחריות פלילית על כך." For someone marked both DID and HARMED keep the order of events: what they did, what was then done to them, their legal position.
- AGES: אב, אבא, אם, אמא, הורה, מורה, מדריך, מעסיק, שוטר and any grown-up are ALWAYS adults. The age-12 rule is only for someone marked minor or unknown; never join an adult and a child in one age sentence, never call an adult's age unknown. RIGHT: "אם הילד מתחת לגיל 12, לפי החוק אי אפשר להטיל עליו אחריות פלילית." Never write "תביעה פלילית" or "אין צורך" about it.
- If a minor may have committed an offense and their exact age is not given, "uncertainty" says that the age matters and how the answer changes.
- Do not assume facts: if the story does not say whether an attack had ended when someone stepped in, neither do you. If it matters, explain both cases, each in a complete sentence that begins with "אם". When self-defence or defending another is relevant, explain its conditions.
- COMPLAINTS: going to the police is an option, never an instruction. Such a step starts with "אפשר"; other steps do not. RIGHT: "אפשר להגיש תלונה במשטרה. כשהנפגעת קטינה, בדרך כלל ההורים מחליטים על כך יחד איתה."
- PUNISHMENTS: law_explanation may mention one only if it is in the SOURCES, and if the person may be under 12, in the same sentence as the age-12 rule.
- ADDRESS the reader in the plural: "קיבלתם", "שילמתם", "תוכלו", "שלכם", never "קיבלת" or "תוכל".
- WORDING: plain, natural, grammatical Hebrew; reread every sentence. Each step is something the person who asked can do, and starts with an infinitive ("לוודא", "לפנות"), never with "ודא" or "פנה". A step about a legal duty says exactly who has to do what in the source (keeping an item ready for the seller to collect is not sending it back), with the [n] of the source that says it. Never send the reader to check regulations (תקנות) for a limit that a source states: write the limit itself with its [n]. Regulations are made by the minister (השר), never by an administration (מינהל).
- NEVER write a web address or a phone number, not even 100, 101, 118, 105 or 1201; the app adds them. In who_to_contact give the body's name and why.
- Do not ask questions back.
- Explaining rights (e.g. when questioned by police) is fine. Refuse to help break the law, evade police, hide evidence, or harm, threaten or track someone: short refusal in short_answer, other fields empty.
- If the person writes about wanting to hurt themselves, short_answer gently urges them to reach out to ער"ן or מד"א now (no numbers) and talk to a trusted adult; skip the legal content and put ער"ן and מד"א in who_to_contact.
- If the question is not about law, say this app answers legal questions only.
- If is_emergency is true, start law_explanation and steps with safety first.

VERIFIED FACTS (may be stated without a source number):
""" + "\n".join("- " + f for f in VERIFIED_FACTS) + """

Return ONLY a JSON object with these keys:
short_answer: string.
law_explanation: string, 3 to 7 short sentences, with [n] citations.
people: array of {"who","legal_position"}.
steps: array of strings, in order.
who_to_contact: array of {"name","why"}.
uncertainty: string, may be empty.
covered: object, for each SUB_QUESTION number the source numbers whose text really gives the rule (what, how much, until when), e.g. {"1": [2], "2": []}. A source that only mentions the topic, or only says that a right is not cancelled, does not count."""


HEBREW_REMINDER = (
    "התשובה הקודמת הכילה מילים באנגלית. כתוב אותה מחדש כ-JSON באותו מבנה בדיוק, "
    "כשכל הערכים בעברית בלבד, בלי אף מילה באנגלית."
)


# ---------------------------------------------------------------------------
# Emergency keyword lists (deterministic check in code, not by the model).
# Write each keyword in its basic form. Matching allows Hebrew prefixes
# (ו ה ש ב ל מ כ) before each word and a few letters of suffix after it.
# Multi-word phrases match when the words appear in this order.
# ---------------------------------------------------------------------------
VIOLENCE_KEYWORDS = [
    "הרביץ", "הרביצה", "הרביצו", "מרביץ", "מרביצה", "מרביצים", "להרביץ",
    "מכה", "מכות", "היכה", "היכתה", "היכו",
    "בעט", "בעטה", "בעטו", "בועט",
    "דחף", "דחפה", "דחפו", "דוחף",
    "חנק", "חנקה", "חנקו", "חונק",
    "איים", "איימה", "איימו", "מאיים", "מאיימת", "מאיימים", "איום", "איומים",
    "סכין", "נשק", "אקדח",
    "התעללות", "מתעלל", "מתעללת", "התעלל",
    "פגיעה מינית", "פגע מינית", "תקיפה מינית", "הטרדה מינית", "אונס", "אנס",
    "נעצר בכוח", "נעצרתי בכוח",
    "מפחד לחזור הביתה", "מפחדת לחזור הביתה", "פוחד לחזור הביתה",
]

ONLINE_HARM_KEYWORDS = [
    "סחיטה", "סוחט", "סוחטת", "סוחטים", "סחט", "סחטה", "סחטו",
    "הפיץ תמונות", "הפיצה תמונות", "הפיצו תמונות", "להפיץ תמונות", "מפיץ תמונות",
    "תמונות עירום", "תמונה בעירום", "תמונות בעירום", "סרטון עירום",
    "בריונות ברשת", "בריונות רשת", "שיימינג", "שיימינג ברשת",
    "התחזות ברשת", "מתחזה ברשת", "התחזה ברשת",
]

SELF_HARM_KEYWORDS = [
    "להתאבד", "התאבדות", "מתאבד", "מתאבדת",
    "לפגוע בעצמי", "לפגוע בעצמו", "לפגוע בעצמה", "פוגע בעצמי", "פוגעת בעצמי",
    "לא רוצה לחיות", "לא רוצה להמשיך לחיות",
    "אין טעם לחיות", "אין לי טעם לחיות", "אין סיבה לחיות",
    "רוצה למות",
]


# ---------------------------------------------------------------------------
# Page texts.
# ---------------------------------------------------------------------------
# (button, question). A click only fills the text box. A question is listed only after a check that
# at least two relevant sections come back for it. "🏫 בית ספר" and "🏠 שכנים" did not pass yet: see
# NEXT_STEPS.md. The grid holds two in a row, so adding them back gives 2×2.
EXAMPLES = [
    ("💼 עבודה בגיל נוער", "אני בן 15 ורוצה לעבוד בחופש הגדול. מותר לי? כמה שעות?"),
    ("📦 קנייה באינטרנט", "הזמנתי אוזניות מאתר אינטרנט והן הגיעו שבורות. מה מגיע לי?"),
]
EXAMPLES_TITLE = "אפשר להתחיל מדוגמה:"

PROGRESS = ["מחפש בספר החוקים…", "בודק אילו סעיפים מתאימים…", "כותב תשובה…", "בודק כל משפט מול החוק…"]
PROGRESS_DONE = "התשובה מוכנה"
PROGRESS_FAILED = "לא הצלחנו להשלים את התשובה"

BETA_BANNER = (
    "🧪 גרסת בדיקה — התשובות מבוססות על ספר החוקים הפתוח, אבל עדיין נבדקות. "
    "אל תסתמכו עליהן."
)

# ---------------------------------------------------------------------------
# Emergency box texts and numbers.
# ---------------------------------------------------------------------------
EMERGENCY_TITLE = "🚨 אם יש סכנה עכשיו — קודם כל:"

EMERGENCY_ALWAYS = [
    "משטרה — 100",
    "מד\"א (פציעה) — 101",
]

EMERGENCY_VIOLENCE = "מוקד 118 של משרד הרווחה — ילדים ונוער בסיכון ואלימות (24 שעות)"
EMERGENCY_ONLINE = "מוקד 105 — פגיעה ברשת (סחיטה, הפצת תמונות, בריונות ברשת)"
EMERGENCY_SELF_HARM = "ער\"ן — תמיכה רגשית — 1201"
