# Stage 3.6 (branch `stage-3.6`): in progress, not live-tested

Only items A-D of the addition are done, offline (94 unit tests, plus a replay of the 6 saved answers of stage 3.5). The main stage 3.6 task is not included. **Do not merge into `main` before a live test.**

Extra Q1 acceptance criteria:

- [ ] The girl is described first as the one harmed (pushed and kicked), then as having no criminal liability for letting her friend cut in line. Code adds the first part; only the prompt asks for the second.
- [ ] 34יז (זוטי דברים) is never cited as a reason someone may be liable.
- [ ] "No other way" is attributed only to 34יא (צורך), never to 34י (הגנה עצמית).
- [ ] No citation is attached to a word; clusters ascend; the short answer has at most 3 citations.
- [ ] A profession (עורך דין, רופא, פסיכולוג) shows only its purpose.

The planner's new `harmed` field has never been produced by the real model.

---

# Stage 3.5: status

**Live-tested on 2026-12-24** and merged into `main` (which deploys to the live app). 6 answer runs: Q1 three times, Q2 once, Q3 twice. 86 offline unit tests pass.

## Live test result

| Question | Runs | Result |
|---|---|---|
| Q1, fight at the youth movement | 3 | runs 1 and 2 failed and led to fixes; run 3 passed |
| Q2, 15-year-old in the summer holiday | 1 | passed |
| Q3, broken headphones bought online | 2 | both passed |

Acceptance criteria:

- [x] Q1 does not cite 337.
- [x] Q1 short answer states the father's condition.
- [x] No singular imperatives in any answer.
- [x] Q2 keeps its 5 sources (2א, 20, 24, 22, 40א) and says that no section with the youth pay rate was found.
- [x] Q3 cites consumer/sale-law sections, and every number of days has a citation.

Not covered by a live run: fixes made after a question's last run were only replayed on the saved model replies. These are the repeated condition in Q1's short answer and the choice of citation for a deadline (both after the last run that showed them). Q2 ran before the changes to cut-off answers, side sections and the step rule in the prompt. gpt-oss-20b is not deterministic, so one pass is not proof.

## What was wrong and what changed (3.2)

- **Lost sections (34ו, 2א, 14ג).** All three always reached the reranker's list. The reranker left out a different one each time, and nothing reserved a place for them. `anchor_sections` now guarantees the section whose title or plain-language hint (`TITLE_HINTS`) matches a sub-question. This only covers titles that have a hint.
- **"depends" no longer removes a section** that answers a sub-question; only "does_not_apply" does. An exemption by age stays open until an age is given. Side sections that answer no sub-question and are only "depends" go to "סעיפים נוספים שנבדקו".
- **Age of criminal liability** is added as a sub-question when a minor of unknown age is involved and the Penal Law is used.
- **Defending someone.** The model decided that the father's force was unreasonable. Code now replaces such a verdict with the conditions.
- **Cut-off answers.** A reply that reaches the token cap is asked again with less reasoning. Before, an answer without the father and the steps was shown.
- **Deadlines.** The citation that code adds goes to the source closest to the sentence, or to both on a close call.

## Known weak points

- Q3 tells the user to send the headphones back. By 14ה(א)(2), for a faulty product the buyer keeps them ready for the seller where they were delivered. The prompt has a rule about this, but the model ignored it in the last run.
- Q3, last run: "including delivery costs" is in no source.
- The section check with `medium` reasoning ran out of tokens on Q1 in runs 1 and 2 (caps 1,200 and 1,600). With 2,400 it did not, in one run.
- The answer model still needed a second request for Q1 in the last run.

## Test questions

- **Q1:** "במסיבה של תנועת נוער, ילדה נתנה לחברה לעקוף בתור. ילד שעמד מאחור דחף אותה ובעט בה. האבא של הילדה הגיע, משך את הילד בחולצה, זרק אותו על כיסא וצעק עליו. מה החוק אומר על כל אחד מהם, ומה עושים?"
- **Q2:** "האם מותר להעסיק נער בן 15 בחופש הגדול?"
- **Q3:** "הזמנתי אוזניות מאתר אינטרנט והן הגיעו שבורות. מה מגיע לי?"

Keep 65 seconds between runs. Never print, log or commit the key.

## Cost per question

Requests: **4** when nothing is retried (1 on gpt-oss-120b, 3 on gpt-oss-20b). Q1 took 5 or 6. The 6 runs used 28 requests: 20 on gpt-oss-20b and 8 on gpt-oss-120b.

| Model | Call | Prompt tokens | Reply tokens (successful calls) | Cap |
|---|---|---|---|---|
| gpt-oss-20b | Planner | 797–856 | 134–375 | 1,500 |
| gpt-oss-20b | Reranker | 1,845–1,999 | 92–1,651 | 2,000 |
| gpt-oss-20b | Section check | 1,040–1,873 | 263–1,606 | 2,400 |
| gpt-oss-120b | Answer | 2,348–3,003 | 1,079–2,540 | 3,000 |

## Groq limits observed (free tier, `on_demand`)

- gpt-oss-20b: **100 requests per day**, 8,000 tokens per minute.
- gpt-oss-120b: 8,000 tokens per minute. Its daily limit was not reached, so it is unknown.
- So about **33 questions a day** (100 / 3) and about one a minute. Retries lower this.
- If the live app uses the same key, testing takes from its daily limit.
