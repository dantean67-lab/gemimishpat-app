"""Offline tests for the applicability check and the Hebrew fixes."""

import json
import unittest
from unittest import mock

from tests.test_stage3 import app, cites, retrieval, src

import config_texts as T
import postprocess as P
import sources_wikisource as W


def check(n, status, facts="עובדה", missing=(), states=()):
    return {"id": n, "status": status, "facts": facts, "missing": list(missing), "states": list(states)}


def finalize(answer, found):
    entries = answer.pop("section_check")
    return app.finalize_answer(answer, {**found, "check": P.read_section_check(entries, found["sources"])})


class SectionCheck(unittest.TestCase):
    def test_unfit_sections_are_kept_from_the_answer_model(self):
        chosen = [src(1, num="2", text="לא יועסק ילד בגיל הזה בכלל."), src(2, num="337", text="הורה שהפר חובה"),
                  src(3, num="2א", text="מותר להעבידו בחופשה על אף האמור בסעיף 2.")]
        reply = {"sections": [check(1, "applies"), check(2, "does_not_apply"), check(3, "applies", states=[1])]}
        W._check_cached.clear()
        with mock.patch.object(W.llm, "chat_json", return_value=json.dumps(reply)), \
             mock.patch.object(W, "fetch_law_sections", return_value=[]):
            sources, got = W.check_sections("ש", chosen, ["גיל"])
        self.assertEqual([(s["n"], s["section_number"]) for s in sources], [(1, "2א"), (2, "2"), (3, "337")])
        self.assertEqual([got[n]["status"] for n in (1, 2, 3)], ["applies", "does_not_apply", "does_not_apply"])
        self.assertEqual([s["n"] for s in W.fitting_sources({"sources": sources, "check": got})], [1])

    def test_failed_check_keeps_every_section(self):
        W._check_cached.clear()
        with mock.patch.object(W.llm, "chat_json", return_value="{}"):
            sources, got = W.check_sections("ש", [src(1), src(2)], [])
        self.assertEqual((len(sources), got), (2, {}))

    def test_unfit_section_is_not_cited(self):
        data, cited, uncited, _ = finalize({
            "section_check": [check(1, "applies"), check(2, "does_not_apply")],
            "short_answer": "הדחיפה היא תקיפה [1].",
            "law_explanation": "הדחיפה היא תקיפה [1]. הורה אחראי למנוע פגיעה של ילדו [2]. סוף.",
            "people": [{"who": "האב", "legal_position": "הפר חובה [2]"}],
            "steps": ["לבדוק את חובת ההורה [2]", "לדבר עם המדריך"],
            "uncertainty": "לא ברור אם ההורה הפר חובה. [2]",
        }, retrieval([src(1, num="378"), src(2, num="337")]))
        self.assertEqual(data["law_explanation"], "הדחיפה היא תקיפה [1]. סוף.")
        self.assertEqual(data["people"][0]["legal_position"], T.NO_SECTION_FOR_PERSON)
        self.assertEqual((data["steps"], data["uncertainty"]), (["לדבר עם המדריך"], ""))
        self.assertEqual([s["section_number"] for s in cited], ["378"])
        self.assertEqual([s["section_number"] for s in uncited], ["337"])

    def test_short_answer_never_disappears(self):
        bad = [check(1, "applies"), check(2, "does_not_apply")]
        for text, want in (("זו תקיפה [1].", "זו תקיפה [1]."), ("הפר חובה [2].", T.NO_CLEAR_ANSWER)):
            data, *_ = finalize(
                {"section_check": bad, "short_answer": "כן [2].", "law_explanation": text, "steps": ["לפנות"]},
                retrieval([src(1), src(2)]))
            self.assertEqual(data["short_answer"], want)

    def test_fit_without_facts_is_unfit(self):
        got = P.read_section_check([check(1, "applies", facts=""), check("[2]", "depends", facts="אין"),
                                    check(3, "depends", facts="", states=[1]), check(9, "applies"), {"id": 3, "status": "maybe"}, "x"],
                                   [src(1), src(2), src(3)])
        self.assertEqual({n: c["status"] for n, c in got.items()},
                         {1: "does_not_apply", 2: "does_not_apply", 3: "depends"})

    def test_reranker_view_fills_in_left_out_states(self):
        entry = {"id": 1, "status": "depends", "facts": "", "missing": ["האם הילד מתחת לגיל 12"]}
        self.assertEqual(P.read_section_check([entry], [{**src(1), "answers": [3]}])[1]["states"], [3])
        self.assertEqual(P.read_section_check([entry], [src(1)])[1]["status"], "does_not_apply")

    def test_missing_conditions_are_listed_once(self):
        got = P.add_missing("לא ידוע אם התקיפה עדיין נמשכה.", {
            2: {"missing": ["האם התקיפה עדיין נמשכה", "האם הכוח היה סביר?"]}, 3: {"missing": ["האם הכוח היה סביר"]}})
        self.assertEqual(got.split("\n"), ["לא ידוע אם התקיפה עדיין נמשכה.", "לא ברור מהתיאור: האם הכוח היה סביר"])

    def test_coverage_needs_a_stated_rule(self):
        data, *_ = finalize(
            {"section_check": [check(1, "applies"), check(2, "depends"), check(3, "does_not_apply")],
             "covered": {"1": [1], "2": [], "3": [3]}, "law_explanation": "א [1]. ב [2]."},
            retrieval([src(1, text="עד 8 שעות ביום"), src(2), src(3)], sub_questions=["שעות", "גובה השכר", "היתר"]))
        self.assertNotIn("שעות", data["uncertainty"])
        self.assertIn(T.UNANSWERED_LINE.format(q="גובה השכר"), data["uncertainty"])
        self.assertIn(T.UNANSWERED_LINE.format(q="היתר"), data["uncertainty"])

    def test_exemption_is_always_conditional(self):
        W._check_cached.clear()
        with mock.patch.object(W.llm, "chat_json", return_value=json.dumps({"sections": [check(1, "applies")]})):
            _, got = W.check_sections("ש", [src(1, text="לא יישא אדם באחריות פלילית למעשה שהיה דרוש")], [])
        self.assertEqual(got[1]["status"], "depends")
        self.assertIn("[1]", W.format_open_conditions(got))

    def test_without_a_check_the_reranker_decides(self):
        self.assertEqual(P.uncovered_questions(["א", "ב"], ["ב"], {}, {}), ["ב"])

    def test_how_much_needs_a_sum(self):
        states = {1: [1], 2: [1]}
        questions = ["תשלום שכר לנוער וגובה השכר", "ביטול העסקה ועד מתי"]
        self.assertEqual(P.uncovered_questions(questions, [], states, {1: "אינה פוטרת מתשלום שכר"}), questions)
        self.assertEqual(P.uncovered_questions(questions, [], states, {1: "30 שקלים לשעה, תוך 14 ימים"}), [])


class Quantities(unittest.TestCase):
    def test_reading(self):
        self.assertEqual(P.quantities("ארבעה עשר ימים, 5% או 100 שקלים חדשים, שלושים ושש שעות, תוך שבועיים"),
                         {(14.0, "יום"), (5.0, "אחוז"), (100.0, "שקל"), (36.0, "שעה"), (2.0, "שבוע")})
        self.assertEqual(P.quantities("ביום שלפני חג, לפי סעיף 14"), set())

    def test_uncited_quantity(self):
        out = P.require_quantity_sources(
            {"law_explanation": "אפשר לבטל תוך 14 ימים. יש אחריות של 12 חודשים. קניתי לפני 3 ימים.", "steps": []},
            {1: "כללי", 2: "ארבעה עשר ימים מיום קבלת הנכס"}, "קניתי לפני 3 ימים")
        self.assertEqual(out["law_explanation"], "אפשר לבטל תוך 14 ימים [2]. קניתי לפני 3 ימים.")


class Hebrew(unittest.TestCase):
    def test_imperatives(self):
        for given, want in {
            "ודא שהשעות נשמרות": "לוודא שהשעות נשמרות", "וודא שישולם שכר": "לוודא שישולם שכר",
            "בדקי את המוצר ושמרי קבלה": "לבדוק את המוצר ולשמור קבלה", "פנה למוכר. תעד הכול.": "לפנות למוכר. לתעד הכול.",
            "אל תזרוק את האריזה": "לא לזרוק את האריזה", "לשמור את הספר": "לשמור את הספר",
            "אפשר לפנות למוכר": "אפשר לפנות למוכר", "פנו למוכר": "פנו למוכר", "לספר מה קרה ודבר נוסף": "לספר מה קרה ודבר נוסף",
        }.items():
            self.assertEqual(P.fix_imperative(given), want)

    def test_imperative_police_step_becomes_an_option(self):
        data = app.sanitize_answer({"steps": ["פנה למשטרה והגש תלונה"]})
        self.assertEqual(data["steps"], ["אפשר לפנות למשטרה ולהגיש תלונה"])

    def test_number_gender(self):
        for given, want in {
            "אחרי שישה שעות": "אחרי שש שעות", "עד שמונה שעות": "עד שמונה שעות", "בשלושה שעות": "בשלוש שעות",
            "עשרים וארבעה שעות": "עשרים וארבע שעות", "ארבעה ימים": "ארבעה ימים", "עשרה שעות": "עשר שעות",
            "שלוש רבעי שעה": "שלושה רבעי שעה", "ארבע רבעי": "ארבעה רבעי", "שלושת רבעי שעה": "שלושת רבעי שעה",
            "חמישה שעות ותשעה שעות ושבעה שעות": "חמש שעות ותשע שעות ושבע שעות", "חמישה שעונים": "חמישה שעונים",
        }.items():
            self.assertEqual(P.fix_number_gender(given), want)

    def test_labels_use_the_users_words(self):
        q = "ילדה נתנה לחברה לעקוף בתור. ילד שעמד מאחור דחף אותה ובעט בה. האבא של הילדה הגיע"
        for given, want in {"הילד שנדבק": "הילד", "הילד שדחף ובעט": "הילד שדחף ובעט", "האבא של הילדה": "האבא של הילדה",
                            "הילדה שנתנה לחברה לעקוף": "הילדה שנתנה לחברה לעקוף", "המעסיק": "המעסיק"}.items():
            self.assertEqual(P.own_words_label(given, q), want)
        self.assertEqual(P.own_words_text("האם הילד שנדבק יכול להתגונן", q), "האם הילד יכול להתגונן")
        self.assertEqual(P.own_words_text("האם הילד שלהם אחראי", q), "האם הילד שלהם אחראי")

    def test_citation_is_not_a_name(self):
        for given, want in {"לפי [1], זו תקיפה [1].": "זו תקיפה [1].", "לפי [2], מותר להתגונן.": "לפי החוק [2], מותר להתגונן.",
                            "גם זו תקיפה לפי אותו סעיף [1].": "גם זו תקיפה לפי החוק [1]."}.items():
            self.assertEqual(P.fix_citation_wording(given), want)

    def test_under_12(self):
        data, *_ = app.finalize_answer({
            "law_explanation": "אם הילד מתחת לגיל 12, אין צורך בתביעה פלילית [1].",
            "steps": ["אם הילדה מתחת לגיל 12, אין צורך בתביעה פלילית", "לדבר עם ההורים"],
            "people": [{"who": "האב", "legal_position": "עלול לעמוד בפני תביעה פלילית"}]}, retrieval([src(1)]))
        self.assertEqual(data["law_explanation"], T.UNDER_12_BOY + " [1].")
        self.assertEqual(data["steps"], ["לדבר עם ההורים"])
        self.assertEqual(data["people"][0]["legal_position"], "עלול לעמוד בפני הליך פלילי")
        self.assertNotRegex(str(data), "אין צורך|תביעה פלילית")


class Retrieval(unittest.TestCase):
    def test_long_section_keeps_the_relevant_part(self):
        text = "(א) חייב העוסק לגלות פרטים:\n(1) " + "שם " * 150 + "\n(ב) " + "מסמך " * 100 + \
               "\n(ג) רשאי הצרכן לבטל את העסקה תוך ארבעה עשר ימים."
        got = W.focus_text(text, 400, "ביטול העסקה ועד מתי")
        self.assertIn("ארבעה עשר ימים", got)
        self.assertLessEqual(len(got), 410)
        self.assertEqual(W.focus_text("קצר", 400, ""), "קצר")

    def test_search_fills_in_only_when_needed(self):
        with mock.patch.object(W, "search_laws", return_value=["תקנות מוצרי עוף", "חוק ג"]):
            for named, want in ((["חוק א", "חוק ב"], ["חוק א", "חוק ב"]), (["חוק א"], ["חוק א", "חוק ג"]),
                                ([], ["תקנות מוצרי עוף", "חוק ג"])):
                with mock.patch.object(W, "verify_titles", return_value=named):
                    self.assertEqual(W.find_laws(named, ["מוצר"]), want)

    def test_neighbours_close_to_the_question_come_first(self):
        def sec(i, title):
            return {**src(i, title=title, text="ט" * 30), "chapter": ("א",), "is_item": False}
        secs = [sec(1, "החזר כספי"), sec(2, "עיצום כספי"), sec(3, "הגדרות"), sec(4, "תוצאות ביטול עסקה")]
        with mock.patch.object(W, "fetch_law_sections", return_value=secs):
            got = W.expand_candidates([{**secs[0], "_score": 1.0}], "ביטול העסקה ועד מתי")
        self.assertEqual([s["n"] for s in got], [1, 4, 3, 2])

    def test_unvetted_sections_are_not_used(self):
        W._plan_cached.clear(), W._check_cached.clear()
        with mock.patch.object(W.llm, "chat_json", side_effect=W.llm.RateLimited(900)), \
             mock.patch.object(W, "find_laws", return_value=["חוק א"]), \
             mock.patch.object(W, "select_sections", return_value=([src(1)], [])):
            got = W.retrieve("הזמנתי אוזניות")
        self.assertEqual((got["status"], got["sources"]), ("error", []))

    def test_wikisource_is_tried_twice(self):
        fine = mock.Mock(json=lambda: {"ok": 1})
        with mock.patch.object(W.requests, "get", side_effect=[W.requests.ConnectionError(), fine]), \
             mock.patch.object(W.time, "sleep"):
            self.assertEqual(W._api_get({}), {"ok": 1})

    def test_references_inside_the_law(self):
        self.assertEqual(W.referenced_numbers("ביטל לפי סעיפים 14א(ג), 14ג(ג) או 14ג1(ג) עקב פגם"), ["14א", "14ג", "14ג1"])
        self.assertEqual(W.referenced_numbers("לפי סעיף 5(א) לחוק שעות עבודה; לפי סעיף 22א, חוץ"), ["22א"])

    def test_related_sections_are_added(self):
        def sec(i, title, text="ט" * 30):
            return {**src(i, title=title, text=text), "is_item": False}
        secs = [sec(1, "תוצאות ביטול", "ביטל לפי סעיף 2(ג) עקב פגם במוצר"), sec(2, "מכר מרחוק"),
                sec(3, "ביטול"), sec(4, "החזר כספי לצרכן")]
        with mock.patch.object(W, "fetch_law_sections", return_value=secs):
            got = W.add_related_sections(secs[:1], ["ביטול", "החזר כספי"], ["חוק א"])
            back = W.add_related_sections(secs[1:2], [], ["חוק א"])
        self.assertEqual([s["n"] for s in got], [1, 4, 2])
        self.assertEqual([s["n"] for s in back], [2, 1])

    def test_small_law_without_a_keyword_hit_is_offered(self):
        secs = [{**src(1, law="חוק המכר", text="ט" * 30), "chapter": ("א",), "is_item": False}]
        with mock.patch.object(W, "fetch_law_sections", return_value=secs):
            self.assertEqual(len(W.expand_candidates([], "", ("חוק המכר",))), 1)

    def test_person_who_is_not_in_the_story(self):
        self.assertFalse(P.is_mentioned("הילד שדחף ובעט", "הזמנתי אוזניות והן הגיעו שבורות"))
        self.assertTrue(P.is_mentioned("המעסיק", "האם מותר להעסיק נער"))
        self.assertTrue(P.is_mentioned("האב", "האבא של הילדה הגיע"))

    def test_planner_words_are_checked(self):
        plan = {"law_titles": [], "keywords": ["א"], "sub_questions": ["האם הילד שנדבק אחראי"], "search_words": [],
                "topic": "other", "people": [{"who": "הילד שנדבק", "age_group": "minor"}]}
        with mock.patch.object(W, "_plan_cached", return_value=plan):
            got = W.plan_query("ילד דחף אותי")
        self.assertEqual((got["people"][0]["who"], got["sub_questions"]), ("הילד", ["האם הילד אחראי"]))


if __name__ == "__main__":
    unittest.main()
