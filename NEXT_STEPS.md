# Stage 4: on branch `stage-4`, not merged

2026-12-24. 188 offline tests pass. The work was not merged because two examples did not pass their check and the live answer about neighbours was wrong. `main` is still `d78848e`.

**Retrieval-only checks of the example questions**

| Example | Fitting sections | Result |
|---|---|---|
| עבודה | חוק עבודת הנוער 2א, 20, 24, 22, 40א | passed |
| קנייה | חוק המכר 11; חוק הגנת הצרכן 14ג, 14ה | passed (retrieval only) |
| שכנים | חוק השכירות והשאילה 11, 23 | **failed**: landlord and tenant rules, nothing about noise. Same result twice |
| בית ספר (השעיה) | חוק זכויות התלמיד 10, 7, 6 | **failed**: 6 and 7 are only about permanent removal, 10 is general |
| בית ספר (תשלומי הורים) | חוק זכויות התלמיד 9 | **failed**: one section, about state matriculation exams |

Only the two that passed are in `T.EXAMPLES`. The grid holds two in a row, so four give 2×2 (seen in a browser at 390px).

**Live answers:** עבודה was right except for its hours, which contradicted section 20 ("the law sets no exact number"). Fixed afterwards and checked by tests and by replaying the saved reply, not by a new run. שכנים answered from the rental law: it sends the reader to a landlord.

What changed:

- **Hebrew repair** in the faithfulness request (`grammar`, `accept_grammar`): numbers, citations, quotes and words that carry the legal meaning must stay, and at most 15% of the letters may change (5 letters in a short sentence). Sentences without a citation are sent too, as "(language only)". None of our fixers made the four slips.
- **"מלשון החוק"**: quotes are in `law_quotes`, shown in their own block. A definition is quoted only if it holds a time, an age or an amount. 14ג is quoted from (ג) (`MAIN_SUBSECTION`).
- **`state_limits`**: a step that sends the reader to the regulations becomes the limit in the cited section. `_say_hours` adds the general limit to the short answer. That hours of holiday work are set by regulations is true (2א) and stays.
- Ministry and minister names become the מינהל only where someone is contacted; regulations are the minister's.
- "המשרד להגנת הצרכן" is corrected; the plural fixer knows כש, לכש and more verbs.
- Page: example buttons, `st.status` steps, amber card, citations set apart from the word.

## Second evening round (no live requests)

195 offline tests pass. Nothing below has been run live.

- **`LAW_HINTS`**: everyday topics in the question add laws to the planner's (at most 3 of its own, all kept). All six titles were checked on Wikisource.
- **Anchor protection** comes only from `TITLE_HINTS` through `anchor_sections`. The fallback to the reranker's first choice is gone: it had turned "does_not_apply" into "depends" for two rental-law sections. Any other section now follows the check's verdict, also a wrong one.
- `TITLE_HINTS` has two new titles, "מניעת רעש" and "מניעת ריח", so they can be main sections.
- With the saved planner replies, "מניעת רעש" is now among the candidates for שכנים and is its main section. The main sections for עבודה and קנייה are as before.
- **"למי פונים"**: whoever is not in `CONTACT_DIRECTORY` shows only the purpose line.

## Plan for the next session, in this order

1. Run `python -m unittest`. Read each model's remaining requests. A full run costs 3 of gpt-oss-20b, 1 of gpt-oss-120b (2 if a retry is needed) and 2 of Qwen. The whole plan needs up to 18 of gpt-oss-20b.
2. Retrieval only (planner, search, rerank, check; no answer), 65 seconds apart, with `W.retrieve(app.normalize_question(q))` and `W.fitting_sources(...)`. Read the text of the sections, do not only count them:
   - שכנים: "השכנים עושים רעש חזק כל לילה ואני לא מצליח לישון. מה אפשר לעשות?" Passes with at least 2 relevant sections, about noise and not about renting.
   - בית ספר, candidate 1: "המורה צעק עליי והעליב אותי מול כל הכיתה. מותר לו?"
   - בית ספר, candidate 2: "המורה הקריאה את הציונים של כולם בקול מול הכיתה. מותר לה?"
   - Keep the first school candidate with at least 2 relevant sections from חוק זכויות התלמיד. If neither passes, ship with 3 buttons. Do not invent another question.
3. Add what passed to `T.EXAMPLES`, in the order 🏫 בית ספר, 💼 עבודה בגיל נוער, 📦 קנייה באינטרנט, 🏠 שכנים, and update `test_examples_only_fill_the_box`.
4. Answer runs through `app.ask_groq` and `app.complete_answer`, 65 seconds apart: שכנים, the kept school example, עבודה. Check in עבודה that the short answer and section 20 agree on the hours.
5. Merge `stage-4` into `main` and push only if all of them pass, with 3 or 4 buttons. Otherwise push `stage-4` only.
6. Never print, log or commit the key.

# Stage 3.6: live-tested, passed, merged into `main`

Live-tested on 2026-12-24, 16 answer runs. In the last round (runs 14 to 16, one per question, on commit `cac0928`) all three met the acceptance criteria listed under stage 3.5, so the branch was merged into `main`, which deploys to the live app. 165 offline unit tests pass, none of them uses the network.

**Not covered by a live run:** two bugs seen in runs 14 and 16 were fixed after them and checked only by unit tests and by replaying the saved replies. The models are not deterministic, so one pass per question is not proof.

| Run | Question | Result |
|---|---|---|
| 1 | Q3 | met the criteria; the consumer authority was shown without its link (alias added later) |
| 2 | Q1 | failed: the check removed the girl's only sentence, so her line said "no section was found" |
| 3 | Q2 | failed: only 3 of the 5 sources (20 and 24 were judged "does_not_apply") |
| 4 | Q3 | failed: the planner returned 2 keywords and the Consumer Protection Law sections were not found |
| 5 | Q1 | failed: the boy's legal position was removed; "reasonable force" was cut from two sentences; "ההדחה" for "הדחיפה" |
| 6 | Q3 | passed; it named a body that does not exist ("הוועדה להגנת הצרכן"), which code now corrects |

The 3 extra runs, all on commit `73e0eda`:

| Run | Question | Result |
|---|---|---|
| 7 | Q1 | met the criteria. The faithfulness check did not run (a bug in the test script, not in the app); run afterwards on the saved answer, it found all 11 sentences supported |
| 8 | Q2 | **failed**: the section check judged 2א (work in the school holiday) "does_not_apply", so the answer said that employing a 15-year-old is forbidden except in special cases. Sources: only 2 and 40א |
| 9 | Q3 | met the criteria, with the check and the authority's link. Two flaws, see below |

The check, run afterwards on the saved Q2 answer, left the wrong short answer in place: section 2 does say it. It cannot notice that a section is missing.

Runs 1 to 6: every failure led to a fix. Runs 3 and 4 came from the new fields in the planner prompt, so that prompt is again exactly the one of stage 3.5, and a separate small request (`STORY_PROMPT`) returns who did what to whom and the key unknowns.

What the fixes had been checked with before runs 7 to 9:

- Q1 (runs 2 and 5): only by replaying the saved replies through the current code and the real verifier. Both replays met the criteria.
- Q2: only a retrieval run, without an answer. All 5 sources came back (24 as "depends").
- Q3: run 6 was live on the current retrieval and check. The body's name was fixed after it.

Runs 10 to 13 (4 answer runs, the spare used once for a technical failure):

| Run | Commit | Question | Result |
|---|---|---|---|
| 10 | `30a94e3` | Q2 | **failed**: cited only 2א and 40א. 24 was rejected by the section check; 20 and 22 were given to the answer model, which did not use them and said that the hours are not in the sources |
| 11 | `45a5904` | Q1 | no answer (technical): the reply hit the token cap, and the second try met a 3-second rate limit that was not waited out |
| 12 | `45a5904` | Q3 | met the criteria; one flaw, see below |
| 13 | `1501524` | Q1 (spare) | met the criteria; it starts with the misspelt word "ההדחיפה" |

## What changed before and during runs 10 to 13

- **Rejecting a section needs a quote.** A section tied to a sub-question (by `anchor_sections` or the reranker) is "does_not_apply" only if the new field `contradicts` holds at most 6 words that are literally in the question. Otherwise it is "depends". Code also refuses a quoted age that a rule in the section covers (`covers_age`): "בן 15" cannot reject 2א, 20 or 24. The one exception is unchanged: a general rule that another section overrides ("על אף האמור בסעיף 2") is still dropped by code.
- **Why 24 was rejected in run 10** (and probably in run 3): `focus_text` cut out its one-line rule, "(א) נער לא יועסק ולא ירכול בלילה", so the check saw only the lines for ages 16 and up. A short (א) is now always kept. Run 10's saved reply, replayed on the fixed code, keeps all 5 sources. **Q2 has not been run live since this fix.**
- **"מה לא בטוח"**: lines stay separate when a sentence is removed. A sentence such as "אם לא, …" stays on the line of what it answers and is dropped with it.
- **Copy of the charge cancellation (14ה(א)(1))**: `fix_charge_copy` cuts it wherever it is said as the user's task; as the seller's duty it stays.
- `uncite_advice` matches "עורך דין".
- `retry_once` waits out a short rate limit that follows a cut-off reply.
- "הדיפה" is deliberately not replaced: it is a real legal word (34י, "להדוף תקיפה").

## Last round: runs 14 to 16

| Run | Question | Result |
|---|---|---|
| 14 | Q2 | met the criteria: all 5 sources and the line about the youth pay rate. The model again left out 20 and 24; code quoted them. One step was cut in its middle ("אם משך העבודה עולה על"), fixed after the run |
| 15 | Q1 | met the criteria: 378, 34ו, 34י; the check changed nothing |
| 16 | Q3 | met the written criteria, but the short answer only defined a defect and no longer said that the deal can be cancelled. Fixed after the run |

What changed:

- **Coverage is decided by code** (`uncovered_questions`), not by the model's "covered" field: a sub-question is covered when a fitting section is tied to it. "How much" questions still need a number in the section.
- **An uncited main section is quoted** at the end of "מה החוק אומר" (`main_rule`, `add_quoted_rules`): its first sub-section, plus the sub-section that defines a term used there. This is the last step, after the faithfulness check, so nothing edits the law's words. A first sub-section about another age is skipped. No quotes are added when the section check itself failed.
- `drop_false_gaps` removes a remark that the sources do not state something they do state.
- **`anchor`**: each sub-question has one main section, found by `anchor_sections` or else the reranker's first choice. Only main sections need a quote to be rejected, and only they are quoted when uncited. Other sections that the reranker tied (380 and 34יז in run 11) count as side sections.
- The answer model gets at most 6 sections (`MAX_SENT`), main ones first.
- **Steps are never deleted** (`bare_action`): a doubted step loses its citation, numbers, deadlines and amounts. A condition that rests on a number goes as a whole. The age of 12 stays.
- `fix_return_item` removes only "ולקבל את המוצר בחזרה", not the whole sentence (run 16).
- "ההדחיפה" becomes "הדחיפה".

## To do next

- [ ] Live runs of Q2 and Q3 on the two fixes made after runs 14 and 16.
- [ ] If 14ג is ever left uncited, its first sub-section is quoted, and that is the list of details the seller must disclose. The right to cancel is in (ג).
- [ ] The quotes can be long and hard to read (24(ב) with its reference to the compulsory education law).

Requests left after run 16: gpt-oss-20b 37, gpt-oss-120b 90, Qwen 73 (of 100 each).

## Faithfulness check (`faithfulness.py`)

- Model: `qwen/qwen3.8-27b`. Limits seen: **100 requests per day**, 8,000 tokens per minute, and 7,000 **input** tokens per minute.
- It checks only sentences with a citation. Advice without one is covered by the rules in `postprocess.py`.
- If it fails or times out, the answer is shown as it was, and only the type of the error is logged.
- It is not fully consistent: the same sentence got "partly" in one run and "supported" in another. Raise `VERSION` when `PROMPT` changes, otherwise cached results are used.
- The literal "(רק אם...)" on the page came from our own 3.5 prompt, which told the model to write it. The prompt is fixed, and `strip_templates` removes such text.

## Cost per question now

6 requests when nothing is retried: 3 on gpt-oss-20b, 1 on gpt-oss-120b, 2 on Qwen. About 13,600 tokens for Q1 (run 5) and 14,400 for Q3 (run 6).

| Model | Call | Prompt tokens | Reply tokens |
|---|---|---|---|
| gpt-oss-20b | Planner (runs 5 and 6) | 804-856 | 134-375 |
| Qwen | Story (runs 5 and 6) | 402-467 | 86-260 |
| gpt-oss-20b | Reranker | 890-2,088 | 61-540 |
| gpt-oss-20b | Section check | 1,116-1,873 | 1,166-2,154 |
| gpt-oss-120b | Answer | 2,296-3,131 | 1,165-2,745 |
| Qwen | Faithfulness check | 1,127-3,317 | 201-409 |

gpt-oss-20b is still the bottleneck: about **33 questions a day** (100 / 3). Qwen allows about 50 (100 / 2). gpt-oss-120b also has a limit of 100 requests per day. By the response headers, a used request comes back about every 14 minutes, not all at midnight.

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
