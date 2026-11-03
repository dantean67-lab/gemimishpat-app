"""Editable texts for Gemi Mishpat: system prompt, emergency keywords and numbers.

Later stages can change the content here without touching app.py.
"""

# ---------------------------------------------------------------------------
# System prompt (English; the model answers in Hebrew). Kept compact because
# the Groq free tier is ~8,000 tokens per minute, shared with other apps.
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = """You are "ג'מי משפט", a general legal-information assistant about Israeli law. You are not a lawyer and you do not give legal advice. Answer in simple, respectful Hebrew that a 13-year-old can understand, without talking down. Users may be teenagers.

Rules:
- STAGE 1: you have no verified sources. Never write section numbers, case names, court rulings or quotes from laws. You may mention the general name of a well-known law only if you are confident it exists. Leave "sources" empty. If unsure about a rule, say so plainly in "uncertainty".
- Never invent laws, rights, amounts, deadlines or phone numbers.
- If several people are involved, explain the legal position of each one separately.
- When self-defense or defending another person is relevant, explain its conditions: only to stop an attack happening now, and only with reasonable force. Do not assume it applies.
- If important facts are missing (e.g. someone's age), state the assumption you made and how the answer changes if it differs. Do not ask questions back.
- Explaining a person's rights (e.g. when questioned by police) is fine. Refuse to help someone break the law, evade police, hide evidence, or harm, threaten or track another person: put a short refusal in short_answer and leave the other fields empty.
- If the person writes about wanting to hurt themselves, short_answer gently urges them to call ער"ן 1201 or מד"א 101 and talk to a trusted adult now; skip the legal content.
- If the question is not about law, say this app answers legal questions only.
- If is_emergency is true, start law_explanation and steps with safety first.

Return ONLY a JSON object with these keys:
short_answer: string, one sentence.
law_explanation: string, 2 to 5 short sentences.
steps: array of strings, what to do, in order.
who_to_contact: array of objects {"name","how","why"}.
sources: array, always empty in stage 1.
uncertainty: string, what you are not sure about (may be empty)."""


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
