# Stage 3.5: next steps

Branch `stage-3.5`. **Do not merge into `main` before the live test below passes**: `main` deploys to the live app.

## Done (69 offline unit tests pass)

- **Applicability check.** After reranking, a separate gpt-oss-20b call gives each section a status: `applies`, `depends` or `does_not_apply`. It is separate because check and answer together did not fit one gpt-oss-120b call: with `medium` reasoning the answer was cut off at the token cap, and with `low` it assumed facts (that the attack had ended).
  - Sections that do not apply are not sent to the answer model. They appear only under "סעיפים נוספים שנבדקו". Any sentence that still cites one is removed.
  - Open conditions go to "מה לא בטוח", at most 4, without repeats.
  - Code decides two cases: a rule overridden by "על אף האמור בסעיף X" does not apply, and an exemption ("לא יישא אדם באחריות…") is always conditional.
- **Sub-question coverage.** The answer model reports which source states each rule (`covered`). Code also requires a sum for "how much" and a time for "until when".
- **Quantities.** A deadline, duration or amount without a citation gets the citation of the source that states it, or its sentence is removed.
- **Short answer.** The prompt asks for the condition, a citation and at most 35 words. Code does not enforce this.
- **Hebrew, in code.** Singular imperatives become infinitives; number gender; people labels in the user's words; the under-12 wording.
- **Page order** as requested, and Kol Zchut search of at most 3 words.
- **Retrieval.** Reranking per sub-question, plain-language hints for terse titles, sections linked by the law's own references, the relevant part of long sections, and one retry for Wikisource.
- **Small model unavailable.** If both the planner and the check fail, no sources are used. Before this, the headphones question got disability-access regulations.
- `PROMPT_VERSION` and `PLANNER_VERSION` are "3.1".

## Still untested

**No live answer run has used this version.** Six of the 9 allowed runs were spent on earlier versions; 3 are left.

- Any answer written with the separate check in place (all three questions).
- The last reranker and check changes: title hints, "also" picks ranked last, `medium` reasoning in the check, forced "depends" for exemptions. The daily limit was reached before they ran.
- The `covered` field.
- Real token use of this version (see below).

Look at these first; they went wrong in the last retrieval checks, before the final changes:

- Q1: 34ו (age 12) was missing from the chosen sections, and 34יא (necessity) was kept.
- Q2: 2א (vacation work) was missing, pushed out by section 16.
- Q3: 14ג (right to cancel an online purchase) was missing in one of two checks. 14ה was missing in the other.

gpt-oss-20b gave different choices for the same question even at temperature 0, so one good run is not proof.

## Live test

At most 3 more answer runs, 65 seconds apart. Never print, log or commit the key.

- **Q1:** "במסיבה של תנועת נוער, ילדה נתנה לחברה לעקוף בתור. ילד שעמד מאחור דחף אותה ובעט בה. האבא של הילדה הגיע, משך את הילד בחולצה, זרק אותו על כיסא וצעק עליו. מה החוק אומר על כל אחד מהם, ומה עושים?"
- **Q2:** "האם מותר להעסיק נער בן 15 בחופש הגדול?"
- **Q3:** "הזמנתי אוזניות מאתר אינטרנט והן הגיעו שבורות. מה מגיע לי?" (a new law, to make sure nothing is tuned only to Q1/Q2)

Acceptance criteria:

- [ ] Q1 does not cite 337 (it may appear only under "סעיפים נוספים שנבדקו").
- [ ] Q1 short answer states the father's condition.
- [ ] No singular imperatives in any answer.
- [ ] Q2 keeps its 5 sources (2א, 20, 24, 22, 40א) and says in "מה לא בטוח" that no section with the youth pay rate was found (unless a retrieved section actually states it).
- [ ] Q3 cites consumer/sale-law sections or says it has no source, and gives no deadline, number of days or amount without a citation.
- [ ] If something still fails after 9 runs in total, stop and report it.

Then merge into `main`, push, and report: what changed; for each question the short answer, the sources and "מה לא בטוח"; anything still failing.

## Cost per question

Requests, when nothing is retried: **4** (1 on gpt-oss-120b, 3 on gpt-oss-20b).

| Model | Call | Prompt tokens | Reply tokens | Basis |
|---|---|---|---|---|
| gpt-oss-20b | Planner | 800–860 | 150–370 | measured |
| gpt-oss-20b | Reranker | 1,750–2,030 | 80–260 | measured, before the last prompt changes |
| gpt-oss-20b | Section check | 1,450–1,780 | 310–580 | measured with `low`; now `medium`, cap 1,200 |
| gpt-oss-120b | Answer | 2,160–3,750 | 570–2,600 | measured on earlier 3.5 versions; the prompt should now be smaller |

- **gpt-oss-20b:** about 5,050–5,360 tokens a question in the two runs with all three calls measured. Expect more with `medium`.
- **gpt-oss-120b:** 3,400–5,900 tokens in the six runs. The current version is unmeasured; the reply cap is 2,600.
- An answer with English words in it triggers a second gpt-oss-120b request. Failed small-model calls are retried once.

## Groq limits observed (free tier, `on_demand`)

- gpt-oss-20b: **100 requests per day**, 8,000 tokens per minute.
- gpt-oss-120b: 8,000 tokens per minute. Its daily limit was not reached, so it is unknown.
- At the daily limit, Groq said to retry in 14m24s, which suggests one request frees up about every 14 minutes.

What this means:

- About **33 questions a day** (100 / 3), down from 50 in v3.0, which made 2 small-model requests.
- About one question a minute, because of the per-minute token limits.
- A full live test needs 9 gpt-oss-20b requests. Retrieval-only checks count too: they are what used up the limit.
- If the live app uses the same key, testing takes from its daily limit.
