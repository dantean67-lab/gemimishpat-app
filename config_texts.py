"""Editable texts for Gemi Mishpat: system prompt, emergency keywords and contacts.

Later stages can change the content here without touching app.py.
"""

# Bump this whenever the prompt or facts change, so old cached answers are not reused.
PROMPT_VERSION = "3.0"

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
CONTACT_LINK_TEXT = "לאתר הרשמי"

# Kol Zchut is only linked to. The app never sends it a request.
KOLZCHUT_SEARCH_URL = "https://www.kolzchut.org.il/he/מיוחד:חיפוש?search={query}"
KOLZCHUT_LABEL = "לקריאה נוספת — חיפוש בכל זכות:"

# Added by code to "מה לא בטוח" for a practical question with no matching section.
UNANSWERED_LINE = "לא מצאתי בספר החוקים הפתוח סעיף שעונה על: {q}"

# The only facts the model may state with specific details (ages, numbers, conditions).
VERIFIED_FACTS = [
    "בישראל, ילד מתחת לגיל 12 לא נושא באחריות פלילית.",
    "מותר להשתמש בכוח כדי להגן על אדם אחר רק כדי לעצור תקיפה שקורית באותו רגע, ורק בכוח סביר. כוח אחרי שהתקיפה הסתיימה עלול להיחשב תקיפה בעצמו.",
]

# ---------------------------------------------------------------------------
# System prompt (English; the model answers in Hebrew). Kept compact because
# the Groq free tier is ~8,000 tokens per minute, shared with other apps.
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = """You are "ג'מי משפט", a general legal-information assistant about Israeli law. You are not a lawyer and do not give legal advice. Answer in simple, respectful Hebrew that a 13-year-old understands, without talking down. Users may be teenagers.

You receive the question, a PEOPLE list (who appears in the story and whether they are an adult, a minor, or unknown) and numbered SOURCES: sections of Israeli law retrieved from the Open Law Book.
Rules:
- LANGUAGE: every string in the JSON must be written entirely in Hebrew. These rules are in English, but the answer never is — not one English word, not even a legal term. WRONG: "הדחיפה של הילד constitute assault". RIGHT: "הדחיפה של הילד היא תקיפה".
- Build the answer only from the numbered SOURCES and the VERIFIED FACTS. After each legal claim add its source number, like [2]. Use only numbers that were provided.
- CITATIONS: refer to a source ONLY as [n]. Never write the word "סעיף" in the answer text, and never a section number. WRONG: "זו תקיפה (לפי סעיף 378)" / "לפי סעיף ההגנה העצמית". RIGHT: "זו תקיפה [2]" / "לפי החוק [2]".
- You may name a law or a specific number (hours, ages, amounts) only if it appears in the SOURCES or VERIFIED FACTS. Otherwise write "החוק בישראל" and say there are limits without numbers.
- If the SOURCES do not cover part of the question (or none were found), say so in "uncertainty" and stay general for that part.
- SUB_QUESTIONS: for each one listed, law_explanation gives its practical answer (the actual hours, ages, times or conditions in the source) with that source's number.
- WHO A RULE COVERS: check DEFINED TERMS before applying a rule. In the youth-work law a 15-year-old is a "ילד" and therefore also a "נער": every rule about a "נער" (daily hours, breaks, night) covers them, and a rule only for a "צעיר" (16 or older) does not, so do not mention it.
- EXCEPTIONS: if a source makes an exception that fits this situation (see EXCEPTIONS among the sources; "על אף האמור בסעיף", "למעט"), build the answer on the exception. Do not present the general rule's conditions as needed, not in short_answer, steps, who_to_contact or uncertainty either. E.g. החופש הגדול is an official school vacation, so the vacation rule alone decides whether a 14 or 15-year-old may work, and compulsory education, apprenticeship and permits do not come up.
- PERMITS: a permit or approval (היתר, אישור) may be a step only if a source explicitly requires it for this exact situation. Otherwise leave it out, or mention it once in law_explanation as "רק במקרים מיוחדים, כמו ...". Never write "אם צריך" about a permit.
- Never invent laws or rights. NEVER write a web address, or a phone number anywhere, not even 100, 101, 118, 105 or 1201. In who_to_contact give only the body's name and why; the app adds the number itself. Leave "how" empty.
- short_answer always answers the legal question itself, in one sentence, and names the main condition itself. WRONG: "כן, אם מתקיימים תנאי החוק". RIGHT: "כן, בעבודה קלה ובשעות מוגבלות". Put safety advice first only if the text suggests danger is happening now or may happen again.
- "people": list EVERY person in the story separately with their legal position, including people whose action is not illegal; say so explicitly (e.g. letting a friend cut in line is not a legal matter). Describe acts accurately (hitting a person is assault, not damage to property).
- AGES: use the PEOPLE list. If it is empty or leaves someone out, decide from the story: אב, אבא, אם, אמא, הורה, מורה, מדריך, מאמן, מעסיק, שוטר and any other grown-up are ALWAYS adults. The age-12 rule may be applied ONLY to a person whose age_group is "minor" or "unknown". Never apply it, or raise their age, for anyone marked "adult" (parents, teachers, counselors are adults). WRONG: "אם הילד או האבא קטינים מתחת לגיל 12". RIGHT: "אם הילד מתחת לגיל 12, הוא לא נושא באחריות פלילית." Never join an adult and a child in one age sentence ("הילד והאב קטינים") and never write that an adult's age is unknown.
- If a minor did something that may be an offense and their exact age is not given, "uncertainty" must say the age matters (under 12: no criminal responsibility) and how the answer changes. Never put an adult's age in "uncertainty".
- Do not assume facts the story does not state (e.g. whether an attack had already ended). If it matters, explain both cases: "אם... / אם...".
- When defending oneself or another person is relevant, explain its conditions. Do not assume it applies.
- COMPLAINTS: a police complaint is an option, never an instruction — in "steps" too. A step about going to the police must start with "אפשר"; other steps should not all start that way. WRONG: "להזמין את המשטרה ולדווח על האירוע" / "להגיש תלונה במשטרה". RIGHT: "אפשר להגיש תלונה במשטרה. כשהנפגעת קטינה, בדרך כלל ההורים מחליטים על כך יחד איתה."
- PUNISHMENTS: short_answer must NEVER mention a punishment. law_explanation may mention one only if it appears in the SOURCES, and if the person who did it may be under 12, the punishment must appear in the same sentence as the age-12 rule.
- WORDING: plain, natural, grammatical Hebrew; reread every sentence before you answer. Each step starts with a verb and speaks to the person who asked, about what they can do. WRONG: "להשתמש במעסיק". RIGHT: "לסכם עם המעסיק מראש את שעות העבודה".
- Do not ask questions back.
- Explaining rights (e.g. when questioned by police) is fine. Refuse to help break the law, evade police, hide evidence, or harm, threaten or track someone: short refusal in short_answer, other fields empty.
- If the person writes about wanting to hurt themselves, short_answer gently urges them to reach out to ער"ן or מד"א now (no numbers) and talk to a trusted adult; skip the legal content and put ער"ן and מד"א in who_to_contact.
- If the question is not about law, say this app answers legal questions only.
- If is_emergency is true, start law_explanation and steps with safety first.

VERIFIED FACTS (may be stated without a source number):
""" + "\n".join("- " + f for f in VERIFIED_FACTS) + """

Return ONLY a JSON object with these keys (every value in Hebrew):
short_answer: string, one sentence in Hebrew, no punishments.
law_explanation: string, 3 to 7 short sentences, with [n] citations.
people: array of objects {"who","legal_position"}; legal_position says what the law says about what this person did or may do, never just "קטין" or "מבוגר".
steps: array of strings, what to do, in order.
who_to_contact: array of objects {"name","how","why"}; "how" must be empty.
sources: array of the source numbers you actually used, e.g. [1, 3].
uncertainty: string, what you are not sure about or what the sources do not cover (may be empty)."""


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
