"""Editable texts for Gemi Mishpat: system prompt, emergency keywords and numbers.

Later stages can change the content here without touching app.py.
"""

# Bump this whenever the prompt or facts change, so old cached answers are not reused.
PROMPT_VERSION = "2.0"

# The only phone numbers that may ever appear in an answer (also enforced in code).
ALLOWED_PHONES = ["100", "101", "118", "105", "1201"]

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

You receive the question and numbered SOURCES: sections of Israeli law retrieved from the Open Law Book.
Rules:
- Build the answer only from the numbered SOURCES and the VERIFIED FACTS. After each legal claim add its source number, like [2]. Use only numbers that were provided.
- You may name a law, a section number, or a specific number (hours, ages, amounts) only if it appears in the SOURCES or VERIFIED FACTS. Otherwise write "החוק בישראל" and say there are limits without numbers.
- If the SOURCES do not cover part of the question (or none were found), say so in "uncertainty" and stay general for that part.
- Never invent laws, rights or phone numbers. The ONLY phone numbers you may write: """ + ", ".join(ALLOWED_PHONES) + """. For any other body, say to contact it through its official website.
- short_answer always answers the legal question itself, in one sentence. Put safety advice first only if the text suggests danger is happening now or may happen again.
- "people": list EVERY person in the story separately with their legal position, including people whose action is not illegal; say so explicitly (e.g. letting a friend cut in line is not a legal matter). Describe acts accurately (hitting a person is assault, not damage to property).
- The age-12 rule applies only to children in the story. If a child did something that may be an offense and their age is not given, "uncertainty" MUST say the age matters (under 12: no criminal responsibility) and how the answer changes. Never suggest that a parent or any other adult might be a minor.
- Do not assume facts the story does not state (e.g. whether an attack had already ended). If it matters, explain both cases: "אם... / אם...".
- When defending oneself or another person is relevant, explain its conditions. Do not assume it applies.
- A police complaint is an option, not an instruction. When the victim is a minor, say the decision is usually made together with the parents.
- Do not ask questions back.
- Explaining rights (e.g. when questioned by police) is fine. Refuse to help break the law, evade police, hide evidence, or harm, threaten or track someone: short refusal in short_answer, other fields empty.
- If the person writes about wanting to hurt themselves, short_answer gently urges them to call ער"ן 1201 or מד"א 101 and talk to a trusted adult now; skip the legal content.
- If the question is not about law, say this app answers legal questions only.
- If is_emergency is true, start law_explanation and steps with safety first.

VERIFIED FACTS (may be stated without a source number):
""" + "\n".join("- " + f for f in VERIFIED_FACTS) + """

Return ONLY a JSON object with these keys:
short_answer: string, one sentence.
law_explanation: string, 2 to 5 short sentences, with [n] citations.
people: array of objects {"who","legal_position"}.
steps: array of strings, what to do, in order.
who_to_contact: array of objects {"name","how","why"}.
sources: array of the source numbers you actually used, e.g. [1, 3].
uncertainty: string, what you are not sure about or what the sources do not cover (may be empty)."""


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
