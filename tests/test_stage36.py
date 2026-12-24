"""Offline tests for stage 3.6: faithfulness, quantities, template text, plural address."""

import json
import re
import unittest
from unittest import mock

from tests.test_stage3 import app, cites, retrieval, src

import config_texts as T
import faithfulness as F
import postprocess as P
import sources_wikisource as W

SALE_15 = ("לא היתה אי־ההתאמה ניתנת לגילוי בבדיקה סבירה, זכאי הקונה להסתמך עליה על אף האמור בסעיף 14, "
           "ובלבד שנתן למוכר הודעה עליה מיד לאחר שגילה אותה")
CONSUMER_14C = "רשאי הצרכן לבטל את העסקה עד ארבעה עשר ימים מיום קבלת הנכס"
CONSUMER_14E = ("ביטל צרכן חוזה עקב פגם בנכס (1) יחזיר העוסק לצרכן בתוך 14 ימים מיום קבלת ההודעה על הביטול את מחיר "
                "העסקה (2) קיבל הצרכן את הנכס, יעמידו לרשות העוסק במקום שבו נמסר לו הנכס ויודיע על כך לעוסק")
Q3 = "הזמנתי אוזניות מאתר אינטרנט והן הגיעו שבורות. מה מגיע לי?"


class Faithfulness(unittest.TestCase):
    def setUp(self):
        F._ask.clear()
        patch = mock.patch.object(W, "fetch_law_sections", return_value=[])
        patch.start()
        self.addCleanup(patch.stop)

    def run_check(self, data, sources, results, question=Q3):
        data = {"steps": [], "people": [], "who_to_contact": [], "uncertainty": "", **data}
        reply = results if isinstance(results, Exception) else json.dumps({"results": results})
        with mock.patch.object(F.llm, "chat_json", **(
                {"side_effect": reply} if isinstance(reply, Exception) else {"return_value": reply})) as chat:
            out = F.verify_answer((data, sources, [], ["מילה"]), question)
        self.chat = chat
        return out

    def test_unsupported_is_removed_and_numbers_close(self):
        data, cited, uncited, words = self.run_check(
            {"short_answer": "אפשר לבטל [1].", "law_explanation": "אפשר לבטל את העסקה [1]. הוא אחראי למעשה [2]. יש החזר [3]."},
            [src(1), src(2), src(3)],
            [{"id": 1, "status": "supported"}, {"id": 2, "status": "supported"}, {"id": 3, "status": "not_supported"},
             {"id": 4, "status": "supported"}])
        self.assertEqual(data["law_explanation"], "אפשר לבטל את העסקה [1]. יש החזר [2].")
        self.assertEqual([s["section_number"] for s in cited], ["1", "3"])
        self.assertEqual(([s["section_number"] for s in uncited], words), (["2"], ["מילה"]))

    def test_partly_is_replaced_only_by_a_good_correction(self):
        sentence = "המוכר יחזיר את הכסף כולל עלות המשלוח [1]."
        for corrected, want in {
            "המוכר יחזיר את הכסף.": "המוכר יחזיר את הכסף [1].",
            "המוכר יחזיר את הכסף בתוך 30 ימים [1].": "",       # a number the law does not state
            "המוכר יחזיר את הכסף [2].": "",                     # a source the sentence did not cite
            "המוכר must להחזיר [1].": "", "לפי סעיף 14 יחזיר [1].": "", "יחזיר (רק אם...) [1].": "", "": "",
            "תוכל לקבל את הכסף [1].": "תוכלו לקבל את הכסף [1].",
        }.items():
            data, *_ = self.run_check({"law_explanation": f"אפשר לבטל את העסקה [1]. {sentence}"}, [src(1, text=CONSUMER_14E), src(2)],
                                      [{"id": 2, "status": "partly", "corrected": corrected}])
            self.assertEqual(data["law_explanation"], f"אפשר לבטל את העסקה [1]. {want}".strip(), corrected)
            F._ask.clear()

    def test_short_answer_is_rebuilt(self):
        data, *_ = self.run_check({"short_answer": "החברה חייבת לפצות אתכם [1].", "law_explanation": "כדאי לשמור על הקופסה. אפשר לבטל את העסקה [1]."},
                                  [src(1)], [{"id": 1, "status": "not_supported"}])
        self.assertEqual(data["short_answer"], "אפשר לבטל את העסקה [1].")
        F._ask.clear()
        data, *_ = self.run_check({"short_answer": "החברה חייבת לפצות אתכם [1]."}, [src(1)], [{"id": 1, "status": "not_supported"}])
        self.assertEqual(data["short_answer"], T.NO_CLEAR_ANSWER)

    def test_failure_shows_the_answer_and_logs_no_details(self):
        given = {"short_answer": "אפשר לבטל [1].", "law_explanation": "אפשר לבטל את העסקה [1]."}
        for error in (F.llm.GroqFailed("secret"), F.llm.RateLimited(900), ValueError("secret"), TimeoutError("secret")):
            F._ask.clear()
            with self.assertLogs(F.log, "WARNING") as logs, mock.patch.object(F.log, "disabled", False):
                import logging
                logging.disable(logging.NOTSET)
                try:
                    data, cited, *_ = self.run_check(given, [src(1)], error)
                finally:
                    logging.disable(logging.CRITICAL)
            self.assertEqual((data["short_answer"], len(cited)), (given["short_answer"], 1))
            self.assertNotIn("secret", "".join(logs.output))
        F._ask.clear()
        self.assertEqual(self.run_check(given, [src(1)], [{"id": 77, "status": "supported"}])[0]["short_answer"], given["short_answer"])

    def test_liability_never_rests_on_a_rule_that_frees(self):
        data, cited, *_ = self.run_check(
            {"law_explanation": "דחיפה היא תקיפה [1].", "people": [{"who": "האב", "legal_position": "עלול להיות אחראי [2]"}]},
            [src(1), src(2)], [{"id": 1, "status": "supported"}, {"id": 2, "status": "not_supported"}])
        self.assertEqual((data["people"][0]["legal_position"], len(cited)), (T.NO_SECTION_FOR_PERSON, 1))

    def test_what_is_sent(self):
        self.run_check({"short_answer": f"{T.DEFENCE_SHORT} [1].", "law_explanation": "חלק ראשון; חלק שני של המשפט [1].",
                        "steps": ["לשמור את הקבלה"], "uncertainty": "לא כתוב אם המוכר ישראלי"}, [src(1)], [{"id": 1, "status": "supported"}])
        self.assertEqual(self.chat.call_args.args[0], F.MODEL)
        self.assertNotIn(F.MODEL, (app.MODEL, W.PLANNER_MODEL))
        sent = self.chat.call_args.args[1][1]["content"].split("SENTENCES:\n")[1]
        self.assertEqual(sent, "1. חלק ראשון; חלק שני של המשפט [1].\n2. (language only) לשמור את הקבלה")

    def test_size_and_full_text(self):
        long = "\n".join(f"({c}) " + "מילה " * 300 for c in "אבגדהו")
        with mock.patch.object(W, "fetch_law_sections", return_value=[src(1, text=long)]):
            text = F.full_text(src(1, text="קטע קצר"))
        self.assertEqual(text, long)
        message = F.build_message("ש" * 1000, ["משפט ארוך למדי " * 8 + "[1]."] * 25, {n: long for n in range(1, 9)}, {n: "ת" for n in range(1, 9)})
        self.assertLess(W._estimate_tokens(F.PROMPT + message), 8000)
        self.assertLess(len(message.split("SENTENCES")[0]), F.MAX_LAW_CHARS + 1400)

    def test_page_checks_the_answer(self):
        with open(app.__file__, encoding="utf-8") as f:
            self.assertRegex(f.read(), r"(?s)result = complete_answer\(data, retrieval, flags\[.self_harm.\], q\).*render_answer\(\*result\)")


class Units(unittest.TestCase):
    def test_section_numbers_are_not_quantities(self):
        for text in (SALE_15, "לפי סעיף 14(ב) ימים אחדים", "בסעיף 14", "סעיפים 14א(ג), 14ג(ג) או 14ג1(ג)", "תקנה 3 שעות העבודה"):
            self.assertEqual({q for q in P.quantities(text) if q[0] in (3, 12, 14)}, set(), text)
        self.assertEqual(P.quantities("לפי סעיף 14, 30 ימים"), {(30.0, "יום")})
        self.assertEqual(P.quantities("אחרי 14 הימים, 3 ימי עסקים, 100 ש\"ח, 5%"), {(14.0, "יום"), (3.0, "יום"), (100.0, "שקל"), (5.0, "אחוז")})

    def test_sale_law_15_does_not_state_14_days(self):
        texts = {1: CONSUMER_14C, 4: SALE_15}
        got = P.require_quantity_sources({"law_explanation": "הצרכן יכול להסתמך עליו גם אחרי 14 הימים [4]. אפשר לבטל עד 14 ימים [1]."}, texts, Q3)
        self.assertEqual(got["law_explanation"], "אפשר לבטל עד 14 ימים [1].")

    def test_same_number_other_unit(self):
        got = P.require_quantity_sources({"law_explanation": "מותר לעבוד. עד 8 ימים [1]. עד שמונה שעות [1]."}, {1: "לא יותר משמונה שעות ביום"}, "")
        self.assertEqual(got["law_explanation"], "מותר לעבוד. עד שמונה שעות [1].")


class TemplateText(unittest.TestCase):
    def test_prompts_have_nothing_unfinished_to_copy(self):
        conditions = W.format_open_conditions({1: {"status": "depends", "missing": []}})
        for prompt in (T.SYSTEM_PROMPT, conditions, W.CHECK_PROMPT, F.PROMPT, T.HEBREW_REMINDER):
            self.assertNotRegex(prompt, r"[א-ת]\s*(?:\.{3}|…)")

    def test_nothing_reaches_the_page(self):
        bad = "אפשר לבטל (רק אם...) את העסקה [1]. מותר רק אם... [1]. אם... / אם... כך [1]. {q} <b> [n] עוד …"
        data, *_ = app.finalize_answer(
            {"short_answer": bad, "law_explanation": bad, "steps": [bad], "uncertainty": bad, "people": [{"who": "המוכר", "legal_position": bad}],
             "who_to_contact": [{"name": "עירייה", "why": bad}]}, retrieval([src(1)]), question="המוכר")
        self.assertNotRegex(json.dumps(data, ensure_ascii=False), r"\.\.\.|…|רק אם|\{q|<b>|\[n\]")
        self.assertIn("אפשר לבטל את העסקה [1].", data["law_explanation"])

    def test_code_texts_are_filled_in(self):
        self.assertNotIn("{", P.unknown_line("האם א") + "".join(T.CODE_SENTENCES))
        self.assertEqual(P.strip_templates("אפשר, אם תרצו. רק אם זה סביר."), "אפשר, אם תרצו. רק אם זה סביר.")


class ReturnItem(unittest.TestCase):
    SOURCES = [src(1, text=CONSUMER_14C), src(2, text=CONSUMER_14E)]

    def fix(self, question=Q3, **data):
        return P.fix_return_item({"law_explanation": "", "steps": [], "people": [], **data}, self.SOURCES, question)

    def test_steps(self):
        for step in ("להחזיר את האוזניות השבורות למוכר לפי הוראותיו", "לשלוח למוכר את המוצר בחזרה", "לארוז ולהחזיר את האוזניות",
                     "לתאם עם החברה את החזרת המוצר", "להחזיר אותן לחנות"):
            self.assertEqual(self.fix(steps=[step])["steps"], [f"{T.KEEP_ITEM_STEP} [2]"], step)
        for step in ("לבקש מהמוכר להחזיר את הכסף", "לשלוח למוכר תמונות של האוזניות", "לשלוח למוכר הודעת ביטול",
                     "לוודא שהמוכר מחזיר את מחיר המוצר", "לשמור את האוזניות והאריזה"):
            self.assertEqual(self.fix(steps=[step])["steps"], [step])

    def test_text(self):
        got = self.fix(short_answer="אפשר לבטל ולקבל החזר מלא, כולל החזרת המוצר השבור, ללא דמי ביטול [1][2].",
                       law_explanation="המוכר חייב להחזיר את הכסף ולדרוש מהצרכן להחזיר את המוצר [2].",
                       people=[{"who": "החברה", "legal_position": "חייבת לקבל את המוצר בחזרה [2]"}])
        self.assertEqual(got["short_answer"], "אפשר לבטל ולקבל החזר מלא, ללא דמי ביטול [1][2].")
        self.assertEqual(got["law_explanation"], f"המוכר חייב להחזיר את הכסף [2]. {T.KEEP_ITEM_LAW} [2].")
        self.assertEqual(self.fix(law_explanation="הצרכן צריך להחזיר את המוצר [2].")["law_explanation"], f"{T.KEEP_ITEM_LAW} [2].")
        self.assertEqual(got["people"][0]["legal_position"], T.NO_SECTION_FOR_PERSON)

    def test_delivery_costs_need_a_source(self):
        given = {"steps": ["לבקש החזר מלא כולל עלות המשלוח, ללא דמי ביטול", "לדרוש את דמי המשלוח"], "law_explanation": "יש החזר [1]."}
        self.assertEqual(P.drop_delivery_costs(given, self.SOURCES)["steps"], ["לבקש החזר מלא, ללא דמי ביטול"])
        self.assertEqual(P.drop_delivery_costs(given, [src(1, text="הוצאות המשלוח יוחזרו")]), given)

    def test_only_for_a_fault(self):
        self.assertEqual(self.fix("הזמנתי אוזניות והתחרטתי", steps=["להחזיר את האוזניות"])["steps"], ["להחזיר את האוזניות"])


class Uncertainty(unittest.TestCase):
    def test_actions_are_not_doubts(self):
        for item in ("האם ביטל את העסקה", "האם קיבל את ההודעה על הביטול", "האם הצרכן הודיע למוכר", "האם נשלחה הודעה", "האם הוגשה תלונה"):
            self.assertEqual(P.compose_uncertainty("", [], {1: {"missing": [item]}}, []), "", item)
        self.assertEqual(P.compose_uncertainty("", [], {1: {"missing": ["האם קיבלתם את המוצר"]}}, []), "לא כתוב אם קיבלתם את המוצר")

    def test_lines(self):
        got = P.compose_uncertainty("הגיל משפיע על האחריות", ["אם המוכר הוא עסק ישראלי", "כמה ימים עברו מאז שקיבלתם את המוצר", "אם יש קבלה"],
                                    {1: {"missing": ["האם המוכר הוא עסק ישראלי", "האם המוצר נפתח"]}}, ["גובה השכר", "זמן"]).split("\n")
        self.assertEqual(got, ["לא כתוב אם המוכר הוא עסק ישראלי", "לא כתוב כמה ימים עברו מאז שקיבלתם את המוצר",
                               "הגיל משפיע על האחריות", T.UNANSWERED_LINE.format(q="גובה השכר")])

    def test_no_line_twice(self):
        self.assertEqual(P.compose_uncertainty("", [], {}, ["גובה השכר"]), T.UNANSWERED_LINE.format(q="גובה השכר"))

    def test_usual_unknowns_when_the_planner_gives_none(self):
        remote = [src(1, title="עסקת מכר מרחוק")]
        self.assertEqual(P.key_unknowns({"key_unknowns": ["אם ביטלתם את העסקה"]}, remote, Q3), T.DEFAULT_UNKNOWNS["עסקת מכר מרחוק"])
        self.assertEqual(P.key_unknowns({"key_unknowns": ["בן כמה הנער", "אם זו חופשה רשמית"]}, [], "נער בן 15"), ["אם זו חופשה רשמית"])


class PluralAddress(unittest.TestCase):
    def test_forms(self):
        for given, want in {
            "אם קיבלת את המוצר, תוכל לבטל": "אם קיבלתם את המוצר, תוכלו לבטל", "הכסף ששילמת": "הכסף ששילמתם",
            "המוצר שהזמנת": "המוצר שהזמנתם", "אם ביטלת, מגיע לך החזר": "אם ביטלתם, מגיע לכם החזר",
            "אתה יכול לבטל": "אתם יכולים לבטל", "את זכאית להחזר": "אתם זכאים להחזר", "הזכות שלך": "הזכות שלכם",
            "לבקש חשבונית ולידע את המוכר": "לבקש חשבונית וליידע את המוכר", "לידע את המוכר": "ליידע את המוכר",
            # not the reader
            "החברה תוכל לבקש": "החברה תוכל לבקש", "הזמנת מוצר באינטרנט": "הזמנת מוצר באינטרנט", "החזרת הכסף": "החזרת הכסף",
            "הילדה לא תוכל להעיד": "הילדה לא תוכל להעיד", "לבטל את העסקה": "לבטל את העסקה", "וליידע אותו": "וליידע אותו",
            "בחוק כתוב ”אם קיבלת הודעה“ ותוכל": "בחוק כתוב ”אם קיבלת הודעה“ ותוכלו",
        }.items():
            self.assertEqual(P.plural_address(given), want)
        self.assertEqual(P.singular_address({"a": ["תוכלו"], "b": "אם קיבלת"}), ["אם קיבלת"])


class LiveQ1(unittest.TestCase):
    """The first live Q1 of stage 3.6: the planner did not say who was harmed."""

    PLAN = [{"who": "הילדה", "ordinary": "נתנה לחברה לעקוף בתור"}, {"who": "הילד", "did": "דחף אותה ובעט בה"},
            {"who": "האב", "did": "משך את הילד בחולצה, זרק אותו על כיסא וצעק עליו"}]

    def test_harm_is_inferred(self):
        got = P.infer_harmed(self.PLAN)
        self.assertEqual([p.get("harmed") for p in got],
                         ["הילד דחף אותה ובעט בה", "האב משך את הילד בחולצה, זרק אותו על כיסא וצעק עליו", None])
        two_girls = [*self.PLAN[:2], {"who": "החברה"}]
        self.assertFalse(any(p.get("harmed") for p in P.infer_harmed(two_girls)))

    def test_emptied_line_is_written_again(self):
        plan = P.infer_harmed(self.PLAN)
        want = "היא הנפגעת: הילד דחף אותה ובעט בה. לפי מה שכתבתם, אין לה אחריות פלילית על כך שנתנה לחברה לעקוף בתור."
        for position in (T.NO_SECTION_FOR_PERSON, "היא הנפגעת: הילד דחף אותה ובעט בה."):
            self.assertEqual(P.describe_harmed([{"who": "הילדה", "legal_position": position}], plan)[0]["legal_position"], want)
        F._ask.clear()
        data = {"short_answer": "", "law_explanation": "זו תקיפה [1].", "steps": [], "uncertainty": "",
                "people": [{"who": "הילדה", "legal_position": "אין עליה אחריות פלילית [1]"}]}
        with mock.patch.object(W, "fetch_law_sections", return_value=[]), mock.patch.object(
                F.llm, "chat_json", return_value='{"results": [{"id": 2, "status": "not_supported"}]}'):
            got = F.verify_answer((data, [src(1)], [], []), "ש", plan)[0]
        self.assertEqual(got["people"][0]["legal_position"], want)

    def test_story_is_added_to_the_plan(self):
        plan = {"people": [{"who": "הילדה", "age_group": "minor"}, {"who": "הילד", "age_group": "minor"}, {"who": "האבא", "age_group": "adult"}],
                "keywords": ["תקיפה"]}
        question = "ילדה נתנה לחברה לעקוף בתור. ילד דחף אותה ובעט בה. האב משך את הילד"
        story = {"people": [{"who": "ילדה", "harmed": "דחפו אותה ובעטו בה", "ordinary": "נתנה לחברה לעקוף בתור"},
                            {"who": "הילד", "did": "דחף אותה ובעט בה"}, {"who": "האב", "did": "משך את הילד"}],
                 "key_unknowns": ["אם הילד מתחת לגיל 12"]}
        W._story_cached.clear()
        with mock.patch.object(W.llm, "chat_json", return_value=json.dumps(story)):
            got = W.add_story(plan, question)
        self.assertEqual([p.get("harmed") for p in got["people"]], ["דחפו אותה ובעטו בה", "האבא משך את הילד", None])
        self.assertEqual((got["keywords"], got["key_unknowns"]), (["תקיפה"], ["אם הילד מתחת לגיל 12"]))
        W._story_cached.clear()
        with mock.patch.object(W.llm, "chat_json", side_effect=W.llm.GroqFailed()):
            self.assertEqual(W.add_story(plan, question), {**plan, "key_unknowns": []})
        self.assertNotIn(W.STORY_MODEL, (W.PLANNER_MODEL, app.MODEL))

    def test_thin_line_says_what_happened(self):
        plan = [{"who": "הילדה", "harmed": "דחפו אותה ובעטו בה", "ordinary": "נתנה לחברה לעקוף בתור"}]
        got = P.describe_harmed([{"who": "הילדה", "legal_position": "היא נפגעה בתקיפה; אין עליה אחריות פלילית."}], plan)
        self.assertEqual(got[0]["legal_position"], "היא הנפגעת: דחפו אותה ובעטו בה. לפי מה שכתבתם, אין לה אחריות פלילית "
                                                   "על כך שנתנה לחברה לעקוף בתור.")

    def test_removed_position_is_rebuilt_from_the_sections(self):
        sources = [src(1, text="הדוחף אדם – הרי זו תקיפה"), src(2, text="לא יישא אדם באחריות פלילית בטרם מלאו לו שתים עשרה שנים"),
                   src(3, text="מעשה שהיה דרוש כדי להדוף תקיפה")]
        plan = [{"who": "הילד", "age_group": "minor", "did": "דחף אותה", "harmed": "משכו אותו"},
                {"who": "האב", "age_group": "adult", "did": "משך את הילד"}]
        got = [p["legal_position"] for p in P.describe_harmed(
            [{"who": p["who"], "legal_position": T.NO_SECTION_FOR_PERSON} for p in plan], plan, sources)]
        self.assertEqual(got[0], f"דחף אותה. אחר כך משכו אותו. {T.FORCE_POSITION} [1]. {T.UNDER_12_BOY} [2].")
        self.assertEqual(got[1], f"{T.FORCE_POSITION} [1]. {T.DEFENCE_POSITION.format(cite='[3]')}")
        # the check removed the only legal sentence and left the story
        again = P.describe_harmed([{"who": "הילד", "legal_position": "דחף אותה. אחר כך משכו אותו."}], plan, sources)
        self.assertEqual(again[0]["legal_position"], got[0])
        self.assertEqual(P.describe_harmed(again, plan, sources), again)

    def test_checker_sees_the_limit_and_the_person(self):
        defence = src(1, law="חוק העונשין", num="34י", text="מעשה שהיה דרוש כדי להדוף תקיפה")
        limit = src(2, law="חוק העונשין", num="34טז", text="הוראות סעיפים 34י, 34יא לא יחולו כאשר המעשה לא היה סביר")
        with mock.patch.object(W, "fetch_law_sections", return_value=[defence, limit]):
            self.assertIn("לא היה סביר", F.limits_of(defence))
            self.assertEqual(F.limits_of(src(3)), "")
        self.assertIn("1. (about האב) הוא תקף [1].", F.build_message("ש", ["הוא תקף [1]."], {1: "ט"}, {1: "כ"}, {"הוא תקף [1].": "האב"}))

    def test_advice_has_no_citation(self):
        self.assertEqual(P.uncite_advice(["אפשר לפנות למשטרה [5].", "לבטל בתוך 14 ימים [1]", "לשמור קבלה [2]"]),
                         ["אפשר לפנות למשטרה.", "לבטל בתוך 14 ימים [1]", "לשמור קבלה [2]"])

    def test_wording(self):
        for given, want in {"הוא חשוף לעונש לפי [1] ו‑34י [2][5]": "הוא חשוף לעונש [1] [2][5]",
                            "האב מותר להשתמש בכוח [1]": "לאב מותר להשתמש בכוח [1]", "השימוש מותר לאב": "השימוש מותר לאב",
                            "לא ברור האם מותר להעסיק בלילה": "לא ברור האם מותר להעסיק בלילה",
                            "הפסקה חובה לפי [2]: חצי שעה [2].": "הפסקה חובה: חצי שעה [2].",
                            "עד 14 ימים [1]": "עד 14 ימים [1]"}.items():
            self.assertEqual(P.fix_citation_wording(given), want)

    def test_decisive_conditions_come_first(self):
        check = {1: {"missing": T.DEFENCE_MISSING}, 2: {"missing": [T.AGE_MISSING]}}
        remark = "לא ידוע אם התקיפה נמשכה ברגע ההתערבות של האב והאם הכוח שהשתמש היה סביר, וכן לא מצוין גיל הילד אם הוא מתחת או מעל 12."
        got = P.compose_uncertainty(remark, ["אם הילד מתחת לגיל 12", "אם הילד היה במצב חירום"], check, []).split("\n")
        self.assertEqual(got, [P.unknown_line(m) for m in (*T.DEFENCE_MISSING, T.AGE_MISSING)])


class Directory(unittest.TestCase):
    def test_consumer_authority(self):
        for name in ("הרשות להגנת הצרכן ולסחר הוגן", "הרשות להגנת הצרכן", "רשות הגנת הצרכן", "רשות להגנת הצרכן",
                     "הוועדה להגנת הצרכן"):
            c = app.fix_contacts([{"name": name}])[0]
            self.assertEqual((c["name"], c["how"], c["link"]), (
                "הרשות להגנת הצרכן ולסחר הוגן", "", "https://www.gov.il/he/service/filing_a_complaint_to_fair_trade_authority"))
        self.assertNotIn("link", app.fix_contacts([{"name": "המועצה הישראלית להגנת הצרכן"}])[0])


    def test_invented_committee(self):
        name = "רשות להגנת הצרכן ולסחר הוגן"
        for given, want in {"אפשר לפנות להוועדה להגנת הצרכן": f"אפשר לפנות ל{name}", "לפנות לוועדה להגנת הצרכן.": f"לפנות ל{name}.",
                            "הוועדה להגנת הצרכן": f"ה{name}"}.items():
            self.assertEqual(P.fix_body_name(given), want)


class CitationIsNotASubject(unittest.TestCase):
    def test_wording(self):
        for given, want in {"בחוק הגנת הצרכן, [3] מאפשר לבטל עסקה [3].": "חוק הגנת הצרכן מאפשר לבטל עסקה [3].",
                            "חוק המכר [2] קובע כלל.": "חוק המכר קובע כלל [2]."}.items():
            self.assertEqual(P.fix_citation_wording(given), want)


YOUTH = "חוק עבודת הנוער"
Q2 = "האם מותר להעסיק נער בן 15 בחופש הגדול?"
YOUTH_TERMS = {**src(99, title="הגדרות"), "text": "”ילד“ – מי שטרם מלאו לו 16 שנה\n”צעיר“ – מי שמלאו לו 16 שנה וטרם מלאו לו 18 שנה\n”נער“ – ילד או צעיר"}
S2 = "(א) לא יועסק ילד שעדיין לא מלאו לו 15 שנה."
S2A = "(א) ילד שמלאו לו 14 שנה, מותר להעבידו בתקופת חופשת לימודים רשמית, על אף האמור בסעיף 2, בעבודות קלות"
S20 = "(א) לא יועסק נער יותר משמונה שעות עבודה ליום וארבעים שעות עבודה לשבוע.\n(א1) יכול שיועסק צעיר עד תשע שעות ליום עבודה"
S24 = "(א) נער לא יועסק ולא ירכול בלילה.\n(ד)(1) מעסיק רשאי להעסיק צעיר בתקופת חופשת לימודים רשמית עד השעה 01:00"


class RejectionNeedsAQuote(unittest.TestCase):
    """Live runs 3 and 8: one wrong "does_not_apply" took away a section that Q2 depends on."""

    def statuses(self, sections, rejected, question=Q2):
        """sections: {number: text}, all tied to a sub-question. rejected: {number: quote}."""
        chosen = [{**src(i, law=YOUTH, num=num, text=text), "answers": [i], "anchor": [i]} for i, (num, text) in enumerate(sections.items(), 1)]
        reply = {"sections": [
            {"id": s["n"], "status": "does_not_apply", "facts": "", "missing": [], "states": [], "contradicts": rejected[s["section_number"]]}
            if s["section_number"] in rejected else {"id": s["n"], "status": "applies", "facts": "בן 15", "states": [s["n"]]} for s in chosen]}
        W._check_cached.clear()
        with mock.patch.object(W.llm, "chat_json", return_value=json.dumps(reply)), \
             mock.patch.object(W, "fetch_law_sections", return_value=[YOUTH_TERMS]):
            sources, check = W.check_sections(question, chosen, ["שאלה"] * len(chosen))
        self.assertIsNone(W.LAST_CHECK_ERROR)
        return {s["section_number"]: check[s["n"]]["status"] for s in sources}

    def test_run_8_holiday_work_stays(self):
        for quote in ("", None, "נער בן 14", "עבודה בחופשה", "בן 15"):  # by 2א itself, 15 is old enough
            self.assertEqual(self.statuses({"2": S2, "2א": S2A}, {"2א": quote}), {"2א": "depends", "2": "does_not_apply"}, quote)

    def test_run_3_hours_and_night_stay(self):
        for quote in ("", "בן 15"):
            got = self.statuses({"2א": S2A, "20": S20, "24": S24}, {"20": quote, "24": quote})
            self.assertEqual(got, {"2א": "applies", "20": "depends", "24": "depends"}, quote)

    def test_true_negative_only_with_the_quote(self):
        for text in ("לא יועסק אדם בעבודה זו אלא אם מלאו לו 16 שנה", "צעיר רשאי לעבוד עד השעה 23:00"):
            for quote, want in (("בן 15", "does_not_apply"), ("„בן  15.”", "does_not_apply"), ("", "depends"), ("בן 1", "depends"), ("גיל 15", "depends")):
                self.assertEqual(self.statuses({"2א": S2A, "30": text}, {"30": quote})["30"], want, (text, quote))

    def test_run_10_shortening_keeps_the_rule(self):
        """The check saw only the lines about ages 16+, and rejected 24 with the quote "נער בן 15"."""
        text = ("(א) נער לא יועסק ולא ירכול בלילה.\n(ב) בסעיף זה, ”לילה“, לגבי ילד וצעיר שחוק לימוד חובה חל עליהם – פרק זמן של 12 שעות " + "ועוד " * 60
                + "\n(ד)(1) על אף האמור בסעיף קטן (א), מעסיק רשאי להעסיק צעיר בתקופת חופשת לימודים רשמית עד השעה 01:00 " + "העסקה בחופשה " * 60)
        about = "עבודה בלילה העסקת צעיר מעסיק חופשת לימודים שעות"
        self.assertTrue(W.focus_text(text, 500, about).startswith("(א) נער לא יועסק ולא ירכול בלילה."))
        self.assertLessEqual(len(W.focus_text(text, 500, about)), 510)
        with mock.patch.object(W, "focus_text", return_value="(ד)(1) מעסיק רשאי להעסיק צעיר"):  # whatever is cut, the whole section counts
            self.assertEqual(self.statuses({"2א": S2A, "24": text}, {"24": "נער בן 15"})["24"], "depends")

    def test_whole_question_is_not_a_fact(self):
        self.assertEqual(self.statuses({"2א": S2A, "30": "מלאו לו 16 שנה"}, {"30": Q2})["30"], "depends")

    def test_a_section_tied_to_nothing_needs_no_quote(self):
        entry = [{"id": 1, "status": "does_not_apply", "facts": "", "missing": [], "states": []}]
        self.assertEqual(P.read_section_check(entry, [src(1)], Q2)[1]["status"], "does_not_apply")

    def test_a_side_section_follows_the_verdict(self):
        """Live run 11: 380 and 34יז were tied to a sub-question that has a better section."""
        entry = [{"id": 1, "status": "does_not_apply", "facts": "", "missing": [], "states": [], "contradicts": ""}]
        for more, want in (({"anchor": [1]}, "depends"), ({}, "does_not_apply")):
            self.assertEqual(P.read_section_check(entry, [{**src(1), "answers": [1], **more}], Q2)[1]["status"], want)

    def test_one_main_section_for_each_question(self):
        listed = {"A378": src(1, num="378", title="תקיפה – מהי"), "A380": src(2, num="380"), "A9": src(3, num="9"), "A8": src(4, num="8")}
        ranking = [("A380", [1]), ("A378", [1]), ("A9", [2]), ("A8", [2])]
        with mock.patch.object(W, "rerank_message", return_value=("", listed)), mock.patch.object(W, "_rerank_cached", return_value=ranking):
            chosen, _ = W.rerank_candidates("ש", list(listed.values()), ["מה נחשב תקיפה", "שאלה אחרת"])
        self.assertEqual({s["section_number"]: s.get("anchor") for s in chosen}, {"378": [1], "380": [], "9": [], "8": []})  # only TITLE_HINTS make a main one

    def test_at_most_six_sections_and_the_main_ones_first(self):
        chosen = [{**src(i), "answers": [1] if i in (3, 8) else [], "anchor": [1] if i == 8 else []} for i in range(1, 9)]
        reply = {"sections": [{"id": i, "status": "applies", "facts": "עובדה", "states": [1]} for i in range(1, 9)]}
        W._check_cached.clear()
        for result in (json.dumps(reply), "{}"):
            with mock.patch.object(W.llm, "chat_json", return_value=result), mock.patch.object(W, "fetch_law_sections", return_value=[]):
                sources, check = W.check_sections("ש", chosen, ["א"])
            sent = [s["section_number"] for s in W.fitting_sources({"sources": sources, "check": check})]
            self.assertEqual(sent, ["1", "2", "3", "4", "5", "8"])

    def test_the_check_is_asked_for_the_quote(self):
        self.assertIn('"contradicts"', W.CHECK_PROMPT)


class UncertaintyLines(unittest.TestCase):
    """Live run 9: the lines were joined and "אם לא, …" stayed without what it answers."""

    FRAGMENT = "אם לא, ייתכן שהזכות לביטול פגה."

    def edit(self, text, removed):
        return P.edit_claims({"uncertainty": text}, lambda s: "" if s == removed else s)["uncertainty"]

    def test_other_lines_stay_separate_and_the_fragment_goes(self):
        first, second = "לא כתוב אם המוכר הוא עסק ישראלי", "לא כתוב כמה ימים עברו מאז שקיבלתם את המוצר"
        doubt = "אפשר לבטל רק בתוך 14 ימים [1]."
        self.assertEqual(self.edit(f"{first}\n{doubt} {self.FRAGMENT}\n{second}", doubt), f"{first}\n{second}")
        self.assertEqual(self.edit(f"{first}\n{doubt}\n{second}", doubt), f"{first}\n{second}")

    def test_the_faithfulness_check_keeps_lines(self):
        F._ask.clear()
        data = {"short_answer": "", "law_explanation": "אפשר לבטל את העסקה [1].", "steps": [], "people": [], "who_to_contact": [],
                "uncertainty": f"לא כתוב אם המוכר הוא עסק ישראלי\nאפשר לבטל רק מיד [1]. {self.FRAGMENT}\nלא כתוב אם יש קבלה"}
        with mock.patch.object(W, "fetch_law_sections", return_value=[]), mock.patch.object(
                F.llm, "chat_json", return_value='{"results": [{"id": 2, "status": "not_supported"}]}'):
            got = F.verify_answer((data, [src(1)], [], []), Q3)[0]
        self.assertEqual(got["uncertainty"], "לא כתוב אם המוכר הוא עסק ישראלי\nלא כתוב אם יש קבלה")

    def test_a_fragment_stays_with_what_it_answers(self):
        doubt = "לא ברור אם עברו 14 ימים."
        self.assertEqual(self.edit(f"{doubt} {self.FRAGMENT}", "אחר"), f"{doubt} {self.FRAGMENT}")
        self.assertEqual(P.compose_uncertainty(f"{doubt} {self.FRAGMENT}", [], {}, []), f"{doubt} {self.FRAGMENT}")

    def test_a_fragment_shares_the_fate_of_its_remark(self):
        remark = f"לא ידוע אם המוכר הוא עסק ישראלי. {self.FRAGMENT}"
        self.assertEqual(P.compose_uncertainty(remark, ["אם המוכר הוא עסק ישראלי"], {}, []), remark)
        got = P.compose_uncertainty("לא ברור אם התקיפה עדיין נמשכה ברגע ההתערבות. אם לא, זו עלולה להיות תקיפה.", [], {1: {"missing": T.DEFENCE_MISSING}}, [])
        self.assertEqual(got.split("\n"), [P.unknown_line(m) for m in T.DEFENCE_MISSING])

    def test_nothing_that_leans_on_a_missing_line_is_shown(self):
        for bad in (self.FRAGMENT, "אם כן, מגיע לכם החזר.", "אחרת הזכות פגה.", "במקרה כזה אין החזר.", "לכן אין החזר."):
            self.assertEqual(P.finish({"uncertainty": f"לא כתוב אם יש קבלה\n{bad}"}, [], Q3)["uncertainty"], "לא כתוב אם יש קבלה", bad)
        whole = "אם לא היה פגם, ייתכן שתשלמו דמי ביטול."
        self.assertEqual(P.finish({"uncertainty": whole}, [], Q3)["uncertainty"], whole)


class ChargeCancellationCopy(unittest.TestCase):
    """14ה(א)(1): the dealer returns the money, cancels the charge and gives the consumer a copy."""

    COPY = "עותק מהודעת ביטול החיוב"

    def finish(self, **data):
        return P.finish({"law_explanation": "", "steps": [], "people": [], **data}, [src(1)], Q3)

    def test_never_a_step_for_the_user(self):
        for given, want in {f"לבטל את העסקה בכתב ולמסור {self.COPY} [1]": ["לבטל את העסקה בכתב [1]"],
                            f"להודיע למוכר על הביטול ולמסור לו {self.COPY}": ["להודיע למוכר על הביטול"],
                            f"למסור למוכר {self.COPY} [1]": [], f"לשלוח {self.COPY}": []}.items():
            self.assertEqual(self.finish(steps=[given])["steps"], want, given)

    def test_the_seller_may_be_asked_for_it(self):
        for step in (f"לדרוש מהמוכר להחזיר את הכסף ולמסור לכם {self.COPY} [1]", f"לבקש מהמוכר {self.COPY} [1]",
                     f"לוודא שהמוכר מחזיר את הכסף ומוסר לכם {self.COPY} [1]"):
            self.assertEqual(self.finish(steps=[step])["steps"], [step])

    def test_text(self):
        for text in (f"המוכר חייב להחזיר את הכסף בתוך 14 ימים, לבטל את החיוב ולמסור {self.COPY} [1].",
                     f"אם הצרכן ביטל, העוסק יבטל את החיוב וימסור לו {self.COPY} [1]."):
            self.assertEqual(self.finish(law_explanation=text)["law_explanation"], text)
        got = self.finish(law_explanation=f"הצרכן צריך להודיע על הביטול ולמסור {self.COPY} [1].", short_answer=f"תוכלו לבטל את העסקה ולמסור {self.COPY} [1].")
        self.assertEqual(got["law_explanation"], "הצרכן צריך להודיע על הביטול [1].")
        self.assertEqual(got["short_answer"], "תוכלו לבטל את העסקה [1].")

    def test_people(self):
        duty = f"חייב להחזיר את הכסף ולמסור {self.COPY} [1]"
        got = self.finish(people=[{"who": "המוכר", "legal_position": duty}, {"who": "אתם", "legal_position": f"רשאים לבטל ולמסור {self.COPY} [1]"}])
        self.assertEqual([p["legal_position"] for p in got["people"]], [duty, "רשאים לבטל [1]"])


S20_FULL = ("(א) לא יועסק נער יותר משמונה שעות עבודה ליום וארבעים שעות עבודה לשבוע.\n(א1) על אף הוראות סעיף קטן (א), יכול שיועסק צעיר עד תשע שעות ליום עבודה.\n"
            "(ב) ביום שלפני חג לא יועסק נער יותר משבע שעות עבודה.\n(ג) ”שעות עבודה“ פירושו – הזמן שבו עומד הנער לרשות העבודה.")
S22_FULL = "(א) הועסק נער שש שעות עבודה ליום, תופסק עבודתו למנוחה, 3⁄4 שעה לפחות.\n(ב) ההפסקה לא תעלה על שלוש שעות."
S24_FULL = "(א) נער לא יועסק ולא ירכול בלילה.\n(ב) בסעיף זה, ”לילה“, לגבי ילד וצעיר – פרק זמן של 12 שעות שבין 20:00 ובין 08:00.\n(ג) רואים נער כמועסק."
S40A = "העסקת נער בניגוד להוראות חוק זה אינה פוטרת את המעסיק מתשלום שכר העבודה"


class CoverageByCode(unittest.TestCase):
    """Live run 10: the answer model got 20 and 22, did not use them, and said they do not exist."""

    SUBS = ["גיל עבודה מותר בחופשה", "שעות עבודה ביום ובשבוע", "הפסקות ומנוחה", "עבודה בלילה", "תשלום שכר לנוער וגובה השכר"]
    PAY = T.UNANSWERED_LINE.format(q="תשלום שכר לנוער וגובה השכר")

    def answer(self, status="applies", verdicts=(), **data):
        texts = {"2א": S2A, "20": S20_FULL, "22": S22_FULL, "24": S24_FULL, "40א": S40A}
        sources = [{**src(i, law=YOUTH, num=num, text=text), "answers": [i], "anchor": [i]} for i, (num, text) in enumerate(texts.items(), 1)]
        found = retrieval(sources, sub_questions=self.SUBS, people=[])
        found["check"] = {s["n"]: {"status": status if s["n"] in (2, 3) else "applies", "missing": [], "states": []} for s in sources}
        given = {"short_answer": "כן, מותר בעבודה קלה [1].", "law_explanation": "מותר להעסיק בעבודה קלה [1]. אסור בלילה [4]. השכר מגיע בכל מקרה [5].",
                 "steps": ["לוודא שהעבודה קלה"], "people": [], "covered": {"1": [1], "2": [], "3": [], "4": [4], "5": [5]}, "uncertainty": "", **data}
        F._ask.clear()
        with mock.patch.object(W, "fetch_law_sections", return_value=[*sources, YOUTH_TERMS]), \
             mock.patch.object(F.llm, "chat_json", return_value=json.dumps({"results": list(verdicts) or [{"id": 1, "status": "supported"}]})):
            return app.complete_answer(given, found, False, Q2)

    def test_received_but_not_cited_is_quoted(self):
        for status in ("applies", "depends"):
            data, cited, uncited, _ = self.answer(status, uncertainty="המקורות אינם מציינים במדויק את מספר השעות המקסימלי המותר לנער בן 15 בחופשה, ולכן יש לבדוק\nלא כתוב אם העבודה קשה")
            self.assertEqual(data["law_quotes"], [
                {"lead": "לפי סעיף 20 בחוק עבודת הנוער:", "text": S20_FULL.splitlines()[0][4:], "cite": "[4]"},
                {"lead": "לפי סעיף 22 בחוק עבודת הנוער:", "text": S22_FULL.splitlines()[0][4:], "cite": "[5]"}])
            self.assertEqual([s["section_number"] for s in cited], ["2א", "24", "40א", "20", "22"])
            self.assertEqual([s["n"] for s in cited], [1, 2, 3, 4, 5])
            self.assertEqual(uncited, [])
            self.assertEqual(data["uncertainty"].split("\n"), ["לא כתוב אם העבודה קשה", self.PAY])

    def test_a_defined_term_brings_its_definition(self):
        data, *_ = self.answer(law_explanation="מותר [1]. עד 8 שעות [2]. הפסקה [3]. שכר [5].")
        a, b, _ = S24_FULL.split("\n")
        self.assertEqual(data["law_quotes"], [{"lead": "לפי סעיף 24 בחוק עבודת הנוער:", "text": f"{a[4:]}\n{b[4:]}", "cite": "[5]"}])

    def test_everything_cited_adds_nothing(self):
        text = "מותר [1]. עד 8 שעות [2]. הפסקה [3]. אסור בלילה [4]. שכר [5]."
        data, *_ = self.answer(law_explanation=text)
        self.assertEqual((data["law_explanation"], data.get("law_quotes")), (text, None))

    def test_a_citation_removed_by_the_check_is_made_up_for(self):
        data, cited, *_ = self.answer(law_explanation="מותר [1]. עד 8 שעות [2]. הפסקה [3]. אסור תמיד [4]. שכר [5].",
                                      verdicts=[{"id": 4, "status": "not_supported"}])
        self.assertNotIn("אסור תמיד", data["law_explanation"])
        self.assertEqual([q["lead"] for q in data["law_quotes"]], ["לפי סעיף 24 בחוק עבודת הנוער:"])
        self.assertEqual(len(cited), 5)

    def test_the_exact_false_line_of_run_10(self):
        subs = ["גיל עבודה מותר", "שעות עבודה ביום ובשבוע", "עבודה בלילה", "הפסקות ומנוחה", "תשלום שכר לנוער וגובה השכר"]
        line = ("המקורות אינם מציינים במדויק את מספר השעות המקסימלי המותר לנער בן 15 בחופשה, "
                "ולכן יש לבדוק את התקנות הרלוונטיות של השר")
        self.assertEqual(P.drop_false_gaps(line, subs, subs[-1:]), "")
        self.assertEqual(P.drop_false_gaps(line, subs, [subs[1], subs[-1]]), line)

    def test_a_line_about_a_real_gap_stays(self):
        gap = "המקורות אינם מציינים את גובה השכר לנוער"
        self.assertIn(gap, self.answer(uncertainty=gap)[0]["uncertainty"])

    def test_refusal_and_failed_check_get_no_quotes(self):
        self.assertEqual(self.answer(short_answer="לא אוכל לעזור.", law_explanation="", steps=[])[0]["law_explanation"], "")
        sources = [{**src(1, text="כלל"), "answers": [1], "anchor": [1]}]
        with mock.patch.object(F.llm, "chat_json", side_effect=F.llm.GroqFailed()):
            data, *_ = app.complete_answer({"law_explanation": "א"}, retrieval(sources, sub_questions=["ב"], people=[]), False, "ש")
        self.assertEqual(data["law_explanation"], "א")

    def test_a_rule_for_another_age_is_not_quoted(self):
        sec = src(1, law=YOUTH, text="(א) צעיר רשאי לעבוד עד 23:00.\n(ב) ילד לא יעבוד אחרי 20:00.")
        with mock.patch.object(W, "fetch_law_sections", return_value=[sec, YOUTH_TERMS]):
            self.assertEqual(W.main_rule(sec, [15]), ["(ב) ילד לא יעבוד אחרי 20:00."])


class ShortAnswerKeepsTheRight(unittest.TestCase):
    def test_run_16(self):
        """Only the words about taking the product back go, not the right to cancel."""
        text = ("האוזניות השבורות נחשבות לאי‑התאמה, ולכן הצרכן רשאי לבטל את העסקה בתוך 14 ימים ממועד קבלתה, "
                "והמוכר חייב להחזיר את המחיר{} [1][2][3]")
        law = "קיבל הצרכן את הנכס נושא העסקה או החוזה, יעמידו לרשות העוסק במקום שבו נמסר לו הנכס"
        got = P.fix_return_item({"short_answer": text.format(" ולקבל את המוצר בחזרה"), "law_explanation": "מוצר פגום הוא אי־התאמה [1].",
                                 "steps": [], "people": []}, [src(3, text=law)], Q3)
        self.assertEqual(got["short_answer"], text.format(""))


class StepsAreNeverDeleted(unittest.TestCase):
    def steps(self, step, **verdict):
        F._ask.clear()
        data = {"short_answer": "", "law_explanation": "אפשר לבטל את העסקה [1].", "steps": [step], "people": [], "who_to_contact": [], "uncertainty": ""}
        reply = json.dumps({"results": [{"id": 1, "status": "supported"}, {"id": 2, **verdict}]})
        with mock.patch.object(W, "fetch_law_sections", return_value=[]), mock.patch.object(F.llm, "chat_json", return_value=reply):
            return F.verify_answer((data, [src(1), src(2)], [], []), Q3)[0]["steps"]

    def test_run_12(self):
        step = "להודיע למוכר על הפגם ולבקש ביטול העסקה בתוך ארבעה עשר ימים מיום קבלת האוזניות [1][2]"
        want = ["להודיע למוכר על הפגם ולבקש ביטול העסקה"]
        self.assertEqual(self.steps(step, status="not_supported"), want)
        self.assertEqual(self.steps(step, status="partly", corrected="להודיע למוכר [1]"), want)
        self.assertEqual(self.steps(step, status="supported"), [step])

    def test_numbers_deadlines_and_amounts(self):
        for given, want in {
            "לבטל עד 14 ימים מיום קבלת המוצר ולשמור אישור [1]": "לבטל ולשמור אישור",
            "לדרוש החזר בסך 100 ש\"ח [1]": "לדרוש החזר", "לשלם דמי ביטול של 5% ממחיר המוצר [1]": "לשלם דמי ביטול",
            "לכתוב למוכר תוך יומיים, ולצרף תמונה [1].": "לכתוב למוכר, ולצרף תמונה.",
            "לפנות למוכר [2]": "לפנות למוכר",
            # live run 14: the condition was cut in its middle
            "להקפיד על הפסקה של לפחות שלושה רבעי שעה אם משך העבודה עולה על שש שעות [2]": "להקפיד על הפסקה",
            "אם עובדים יותר משש שעות, לתת הפסקה של חצי שעה [2]": "לתת הפסקה",
            "אם המוכר לא מחזיר את הכסף תוך 14 ימים, לפנות לרשות [1]": "לפנות לרשות",
            "לברר את הגיל. אם הילד מתחת לגיל 12, לספר זאת [1]": "לברר את הגיל. אם הילד מתחת לגיל 12, לספר זאת",
        }.items():
            self.assertEqual(self.steps(given, status="not_supported"), [want], given)


class DoubledLetter(unittest.TestCase):
    def test_only_the_exact_word(self):
        got = P.finish({"short_answer": "ההדחיפה והבעיטה הן תקיפה", "law_explanation": "ההדיפה, הדחיפה ומההדחיפה"}, [], "ש")
        self.assertEqual((got["short_answer"], got["law_explanation"]), ("הדחיפה והבעיטה הן תקיפה", "ההדיפה, הדחיפה ומההדחיפה"))


class LawyerAdvice(unittest.TestCase):
    def test_no_citation(self):
        for who in ("עורך דין", "עורכת דין", "עורכי דין", "עורך־דין", "עורך הדין", 'עו"ד'):
            self.assertEqual(P.uncite_advice([f"להתייעץ עם {who} [2]"]), [f"להתייעץ עם {who}"])


class Retry(unittest.TestCase):
    def outcome(self, *results):
        call = mock.Mock(side_effect=results)
        with mock.patch.object(W.llm.time, "sleep") as sleep:
            try:
                return W.llm.retry_once(call), call.call_count, sleep.call_count
            except Exception as e:
                return type(e), call.call_count, sleep.call_count

    def test_short_rate_limit_after_a_cut_off_reply_is_waited_out(self):
        """Live run 11: Q1 showed no answer because of a 3-second limit on the second try."""
        limited = W.llm.RateLimited
        self.assertEqual(self.outcome(W.llm.CutOff(), limited(3.0), "ok"), ("ok", 3, 1))
        self.assertEqual(self.outcome(W.llm.CutOff(), limited(900)), (limited, 2, 0))
        self.assertEqual(self.outcome(limited(3.0), limited(3.0)), (limited, 2, 1))
        self.assertEqual(self.outcome(W.llm.CutOff(), W.llm.CutOff()), (W.llm.CutOff, 2, 0))


    def test_a_third_try_still_thinks_less(self):
        app.ask_groq.clear()
        replies = [W.llm.CutOff(), W.llm.RateLimited(3.0), '{"short_answer": "כן"}']
        with mock.patch.object(app, "chat_json", side_effect=replies) as chat, mock.patch.object(W.llm.time, "sleep"):
            self.assertEqual(app.ask_groq("ש", False, "t3", "", ""), replies[-1])
        self.assertEqual([c.args[2]["reasoning_effort"] for c in chat.call_args_list], ["medium", "low", "low"])


class Network(unittest.TestCase):
    def test_blocked(self):
        with self.assertRaises(AssertionError):
            W.requests.get("https://he.wikisource.org")


if __name__ == "__main__":
    unittest.main()
