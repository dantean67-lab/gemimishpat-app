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

    def test_unknown_facts_do_not_remove_a_section(self):
        got = P.read_section_check([check(1, "applies", facts=""), check("[2]", "depends", facts="אין"),
                                    check(3, "depends", facts="", states=[1]), check(9, "applies"), {"id": 3, "status": "maybe"}, "x"],
                                   [src(1), src(2), src(3)])
        self.assertEqual({n: c["status"] for n, c in got.items()},
                         {1: "depends", 2: "depends", 3: "depends"})

    def test_rejection_for_an_open_condition_is_conditional(self):
        entry = [check(1, "does_not_apply", missing=["האם הנכס התקבל לפני פחות מ-14 ימים"])]
        self.assertEqual(P.read_section_check(entry, [{**src(1), "answers": [2]}])[1],
                         {"status": "depends", "missing": ["האם הנכס התקבל לפני פחות מ-14 ימים"], "states": [2]})
        self.assertEqual(P.read_section_check(entry, [src(1)])[1]["status"], "does_not_apply")
        entry[0].update(missing=[], contradicts="קניתי בחנות")
        main = {**src(1), "answers": [2], "anchor": [2]}
        for question, want in (("קניתי, בחנות אוזניות", "does_not_apply"), ("הזמנתי אוזניות", "depends")):
            self.assertEqual(P.read_section_check(entry, [main], question)[1]["status"], want)

    def test_age_exemption_is_open_until_an_age_is_given(self):
        sec = {**src(1, num="34ו", text="לא יישא אדם באחריות פלילית בשל מעשה שעשה בטרם מלאו לו שתים עשרה שנים."),
               "answers": [1]}
        for question, want in (("ילד דחף אותי", "depends"), ("ילד בן 14 דחף אותי", "does_not_apply")):
            W._check_cached.clear()
            with mock.patch.object(W.llm, "chat_json",
                                   return_value=json.dumps({"sections": [{**check(1, "does_not_apply", facts=""), "contradicts": "בן 14"}]})), \
                 mock.patch.object(W, "fetch_law_sections", return_value=[]):
                _, got = W.check_sections(question, [sec], [T.AGE_QUESTION])
            self.assertEqual(got[1]["status"], want)
            self.assertEqual(got[1]["missing"], [T.AGE_MISSING] if want == "depends" else [])

    def test_reranker_view_fills_in_left_out_states(self):
        entry = {"id": 1, "status": "depends", "facts": "", "missing": ["האם הילד מתחת לגיל 12"]}
        self.assertEqual(P.read_section_check([entry], [{**src(1), "answers": [3]}])[1]["states"], [3])
        self.assertEqual(P.read_section_check([entry], [src(1)])[1]["states"], [])

    def test_missing_conditions_are_listed_once(self):
        got = P.compose_uncertainty("לא ידוע אם התקיפה עדיין נמשכה.", [], {
            2: {"missing": ["האם התקיפה עדיין נמשכה", "האם הכוח היה סביר?"]}, 3: {"missing": ["האם הכוח היה סביר"]}}, [])
        self.assertEqual(got.split("\n"), ["לא כתוב אם הכוח היה סביר", "לא ידוע אם התקיפה עדיין נמשכה."])

    def test_coverage_needs_a_stated_rule(self):
        tied = [{**src(i, text=text), "answers": [i]} for i, text in enumerate(("עד 8 שעות ביום", "ט", "ט"), 1)]
        data, *_ = finalize(
            {"section_check": [check(1, "applies"), check(2, "depends"), check(3, "does_not_apply")],
             "covered": {"1": [], "2": [2], "3": [3]}, "law_explanation": "א [1]. ב [2]."},
            retrieval(tied, sub_questions=["שעות", "גובה השכר", "היתר"]))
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
        data, *_ = app.finalize_answer({"law_explanation": "א"}, retrieval([src(1)], sub_questions=["אחת", "שתיים"], unanswered=["שתיים"]))
        self.assertEqual(data["uncertainty"], T.UNANSWERED_LINE.format(q="שתיים"))

    def test_how_much_needs_a_sum(self):
        questions = ["תשלום שכר לנוער וגובה השכר", "ביטול העסקה ועד מתי"]
        for text, want in (("אינה פוטרת מתשלום שכר", questions), ("30 שקלים לשעה, תוך 14 ימים", [])):
            self.assertEqual(P.uncovered_questions(questions, [{**src(1, text=text), "answers": [1, 2]}]), want)


DEFENCE = "לא יישא אדם באחריות פלילית למעשה שהיה דרוש באופן מיידי כדי להדוף תקיפה שלא כדין"


class Defence(unittest.TestCase):
    """The first live answer of this version decided that the father's force was unreasonable."""

    def answer(self, short, position):
        found = retrieval([src(1, text=DEFENCE), src(2, text="הדוחף אדם – הרי זו תקיפה"),
                           src(3, text="הוראות סעיף 34י לא יחולו כאשר המעשה לא היה סביר")])
        found["check"] = {n: {"status": s, "missing": [], "states": []} for n, s in
                          ((1, "depends"), (2, "applies"), (3, "depends"))}
        return app.finalize_answer({
            "short_answer": short,
            "law_explanation": "דחיפה היא תקיפה [2]. הגנה מותרת רק נגד תקיפה שקורית באותו רגע [1]; "
                               "כאן הפעולה של האב לא נראית סבירה [3].",
            "people": [{"who": "האב", "legal_position": position}]}, found)

    def test_verdict_becomes_the_condition(self):
        data, cited, *_ = self.answer("הדחיפה היא תקיפה, והאב פעל שלא בהגנה סבירה [2][1]", "הכוח אינו סביר ולכן הוא אחראי [2][1][3]")
        self.assertEqual(data["short_answer"], f"דחיפה היא תקיפה [1]. {T.DEFENCE_SHORT} [2].")
        self.assertEqual(data["people"][0]["legal_position"], T.DEFENCE_POSITION.format(cite="[2]"))
        self.assertNotIn("לא נראית סבירה", data["law_explanation"])
        self.assertEqual(len(cited), 2)

    def test_condition_that_is_already_there_stays(self):
        short = "הדחיפה היא תקיפה, ולאב היה מותר להתערב רק אם עצר תקיפה באותו רגע ובכוח סביר [2][1]"
        position = "אם התקיפה נמשכה, מותר היה לו להגן [1]"
        data, *_ = self.answer(short, position)
        self.assertEqual(data["short_answer"], short.replace("[2][1]", "[1][2]"))
        self.assertEqual(data["people"][0]["legal_position"], position.replace("[1]", "[2]"))

    def test_long_or_muddled_condition_is_replaced(self):
        data, *_ = self.answer("הדחיפה היא תקיפה, והאב אחראי אם לא היה צורך מיידי והכוח לא היה סביר [2][1]",
                               "הוא אחראי אלא אם יוכיח שהגן [1]")
        self.assertEqual(data["short_answer"], f"דחיפה היא תקיפה [1]. {T.DEFENCE_SHORT} [2].")
        self.assertNotIn("יוכיח", data["people"][0]["legal_position"])

    def test_condition_is_not_said_twice(self):
        given = "הדחיפה היא תקיפה, והאב היה רשאי להתערב רק אם עצר תקיפה; הילדה לא עברה עבירה [2][1]"
        self.assertEqual(self.answer(given, "מותר רק אם [1]")[0]["short_answer"], given.replace("[2][1]", "[1][2]"))
        long = given.replace("הילדה", "הילדה " + "שם " * 40)
        self.assertEqual(self.answer(long, "מותר רק אם [1]")[0]["short_answer"].count("רק אם"), 1)

    def test_side_sections_with_open_conditions_are_left_out(self):
        chosen = [{**src(1, text=DEFENCE), "answers": [1]}, {**src(2), "answers": [2]}, src(3), src(4)]
        reply = {"sections": [check(1, "depends", missing=["האם היה סכנה"]), check(2, "depends", missing=["האם היה תקיפה"]),
                              check(3, "depends", missing=["האם המעשה קל ערך"]), check(4, "applies")]}
        W._check_cached.clear()
        with mock.patch.object(W.llm, "chat_json", return_value=json.dumps(reply)):
            _, got = W.check_sections("ש", chosen, ["א", "ב"])
        self.assertEqual([got[n]["status"] for n in (1, 2, 3, 4)], ["depends", "depends", "applies", "does_not_apply"])
        self.assertEqual((got[1]["missing"], got[2]["missing"]), (T.DEFENCE_MISSING, []))

    def test_cut_off_answer_is_asked_again(self):
        def reply(reason):
            return mock.Mock(choices=[mock.Mock(finish_reason=reason, message=mock.Mock(content='{"short_answer": "כן"}'))])
        app.ask_groq.clear()
        with mock.patch("groq.Groq") as client, mock.patch.object(W.llm, "api_key", return_value="x"):
            create = client.return_value.chat.completions.create
            create.side_effect = [reply("length"), reply("stop")]
            self.assertEqual(app.ask_groq("ש", False, "t", "", ""), '{"short_answer": "כן"}')
        self.assertEqual([c.kwargs["reasoning_effort"] for c in create.call_args_list], ["medium", "low"])

    def test_story_without_a_defender_is_left_alone(self):
        data, *_ = self.answer("הדחיפה היא תקיפה [2].", "עשה תקיפה [2]")
        self.assertEqual(data["short_answer"], "הדחיפה היא תקיפה [1].")

    def test_open_conditions_are_named(self):
        W._check_cached.clear()
        with mock.patch.object(W.llm, "chat_json", return_value=json.dumps({"sections": [check(1, "applies")]})):
            _, got = W.check_sections("ש", [src(1, text=DEFENCE)], [])
        self.assertEqual(got[1]["missing"], T.DEFENCE_MISSING)

    def test_age_is_listed_once(self):
        got = P.compose_uncertainty("", [], {1: {"missing": [T.AGE_MISSING]}, 2: {"missing": ["האם הילד מתחת לשנים עשר"]}}, [])
        self.assertEqual(got, P.unknown_line(T.AGE_MISSING))


class LiveQ1Fixes(unittest.TestCase):
    TRIVIAL = "לא יישא אדם באחריות פלילית למעשה, אם, לאור טיבו של המעשה, המעשה הוא קל ערך."
    Q = "ילדה נתנה לחברה לעקוף בתור. ילד דחף אותה ובעט בה. האבא משך את הילד וזרק אותו על כיסא"

    def test_harmed_person_comes_first(self):
        plan = [W._parse_people([{"who": w, "age_group": "minor", "harmed": h}])[0] for w, h in
                (("הילדה", "דחפו אותה ובעטו בה"), ("הילד", "משכו אותו וזרקו אותו על כיסא"), ("האבא", ""))]
        plan[1]["did"] = "דחף אותה ובעט בה"
        plan = [P.check_harmed(p, self.Q) for p in plan]
        self.assertIn("HARMED: דחפו אותה ובעטו בה", W.format_people_for_prompt(plan))
        data, *_ = app.finalize_answer({"law_explanation": "זו תקיפה [1].", "people": [
            {"who": "הילדה", "legal_position": "המעשה שלה אינו נחשב תקיפה לפי ההגדרה ב[1]"},
            {"who": "הילד", "legal_position": "זו תקיפה [1]"},
            {"who": "האבא", "legal_position": "זו תקיפה[1]"}]}, retrieval([src(1)], people=plan), question=self.Q)
        self.assertEqual([p["legal_position"] for p in data["people"]], [
            "היא הנפגעת: דחפו אותה ובעטו בה. המעשה שלה אינו נחשב תקיפה לפי ההגדרה בחוק [1]. לפי מה שכתבתם, אין לה אחריות פלילית.",
            "דחף אותה ובעט בה. אחר כך משכו אותו וזרקו אותו על כיסא. זו תקיפה [1]", "זו תקיפה [1]"])

    def test_person_who_did_something_is_never_called_innocent(self):
        people = [{"who": "הילד", "legal_position": "ביצע תקיפה [1]"}]
        for plan in ({"who": "הילד", "harmed": "משכו אותו"},                         # the planner forgot what he did
                     P.check_harmed({"who": "הילד", "harmed": "משכו אותו", "did": "חנק אותה"}, self.Q)):
            self.assertEqual(P.describe_harmed(people, [plan]), people)

    def test_harm_that_the_user_did_not_describe_is_dropped(self):
        self.assertNotIn("harmed", P.check_harmed({"who": "הילדה", "harmed": "חנקו אותה"}, self.Q))

    def test_detached_citations(self):
        for given, want in {"לפי ההגדרה ב[1]": "לפי ההגדרה בחוק [1]", "כתוב ב-[2].": "כתוב בחוק [2].",
                            "תקיפה[1][2]": "תקיפה [1][2]", "של[1]": "של [1]", "לפי [1] ו[2]": "לפי [1] [2]"}.items():
            self.assertEqual(P.detach_citations(given), want)

    def test_section_reference_is_not_left_glued(self):
        data, *_ = app.finalize_answer({"law_explanation": "ההגדרה מופיעה בסעיף 378."}, retrieval([src(1, num="378")]))
        self.assertEqual(data["law_explanation"], "ההגדרה מופיעה בחוק [1].")

    def test_clusters_ascend_and_short_answer_has_three(self):
        data, cited, _ = P.renumber_citations(
            {"short_answer": "א [7].", "law_explanation": "ב [5]. ג [9]. ד [9][5][7][5]."}, [src(i) for i in range(1, 10)])
        self.assertTrue(data["law_explanation"].endswith("ד [1][2][3]."))
        self.assertEqual(P.limit_citations("א [1][5][4][3]."), "א [1][5][4].")
        self.assertEqual(P.limit_citations("א [1][2][3]. ב [4]."), "א [1][2]. ב [4].")

    def test_professions_get_only_a_purpose(self):
        got = app.fix_contacts([{"name": n, "why": "ייעוץ"} for n in
                                ("עורך דין", "רופא משפחה", "פסיכולוג", "לשכת עורכי הדין")])
        self.assertEqual([c["how"] for c in got], ["", "", "", T.CONTACT_HOW_FALLBACK])

    def test_trivial_act_never_makes_anyone_liable(self):
        texts = {1: "תקיפה", 2: self.TRIVIAL}
        for given, want in {"הילד נושא באחריות פלילית [1][2].": "הילד נושא באחריות פלילית [1].",
                            "הוא אחראי כי המעשה קל ערך [2].": "",
                            "אם המעשה קל ערך, אין אחריות פלילית [2].": "אם המעשה קל ערך, אין אחריות פלילית [2]."}.items():
            self.assertEqual(P.check_trivial_act({"law_explanation": given}, texts)["law_explanation"], want)

    def test_no_other_way_belongs_to_necessity(self):
        necessity = "מותר לפעול מתוך צורך רק אם לא הייתה דרך אחרת [2]."
        data = P.require_defence_condition({
            "short_answer": "לאב היה מותר להתערב רק אם לא הייתה לו דרך אחרת [1].",
            "law_explanation": f"הגנה עצמית מותרת רק ללא דרך אחרת [1]. {necessity}",
            "people": [{"who": "האב", "legal_position": "מותר רק אם אין דרך אחרת [1]"}]}, {1: DEFENCE, 2: "צורך: ולא היתה לו דרך אחרת"})
        self.assertEqual(data["short_answer"], f"{T.DEFENCE_SHORT} [1].")
        self.assertEqual(data["law_explanation"], f"{necessity} {T.DEFENCE_POSITION.format(cite='[1]')}")
        self.assertEqual(data["people"][0]["legal_position"], T.DEFENCE_POSITION.format(cite="[1]"))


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


    def test_same_number_in_two_sources(self):
        texts = {1: "רשאי הצרכן לבטל את העסקה עד ארבעה עשר ימים מיום קבלת הנכס",
                 2: "יחזיר העוסק לצרכן בתוך 14 ימים מיום קבלת ההודעה על הביטול את מחיר העסקה ששולם"}
        out = P.require_quantity_sources(
            {"steps": ["לבטל את העסקה תוך 14 ימים מקבלת הנכס", "לוודא שהעוסק יחזיר את המחיר בתוך 14 ימים מקבלת ההודעה"]},
            texts, "")
        self.assertIn("[1]", out["steps"][0])  # a close call: citing both is allowed
        self.assertTrue(out["steps"][1].endswith("ההודעה [2]"))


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
        for given, want in {"אפשר לבטל ולקבל החזר, לפי [1][2].": "אפשר לבטל ולקבל החזר [1][2].",
                            "לפי [1], זו תקיפה [1].": "זו תקיפה [1].", "לפי [2], מותר להתגונן.": "לפי החוק [2], מותר להתגונן.",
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


class Anchors(unittest.TestCase):
    """The sections that were lost in the last live checks, with the planner's usual phrases."""

    def anchored(self, titles, subs, ranked=()):
        listed = [src(i, num=num, title=title) for i, (num, title) in enumerate(titles, 1)]
        chosen = [{**s, "answers": list(ranked[s["section_number"]])} for s in listed if s["section_number"] in ranked]
        got = W.choose_sections(W.anchor_sections(chosen, listed, subs), len(subs))
        return {s["section_number"]: s["answers"] for s in got}

    def test_age_of_criminal_liability(self):
        titles = [("34ו", "קטינות"), ("34י", "הגנה עצמית"), ("34יא", "צורך"), ("353", "סייג לאחריות פלילית"),
                  ("378", "תקיפה – מהי"), ("368ב", "תקיפת קטין או חסר ישע")]
        subs = ["מה נחשב תקיפה", "מתי מותר להגן על אדם אחר בכוח", "מאיזה גיל יש אחריות פלילית"]
        self.assertEqual(self.anchored(titles, subs, {"378": [1]}), {"378": [1], "34י": [2], "34ו": [3]})

    def test_youth_work_is_not_pushed_out(self):
        titles = [("2", "גיל עבודה"), ("2א", "עבודה בחופשת לימודים"), ("16", "בדיקה רפואית עד גיל 21"),
                  ("20", "יום עבודה ושבוע עבודה"), ("21", "שעות המנוחה השבועית"), ("22", "הפסקות"),
                  ("24", "איסור עבודת לילה"), ("25", "היתר עבודת לילה"), ("40א", "תשלום שכר עבודה")]
        subs = ["גיל עבודה מותר בחופשה", "שעות עבודה ביום ובשבוע", "עבודה בלילה", "הפסקות ומנוחה",
                "תשלום שכר לנוער וגובה השכר"]
        ranked = {"16": [1], "2": [1], "21": [4], "25": [3]}
        self.assertLessEqual({"2א", "20", "22", "24", "40א"}, set(self.anchored(titles, subs, ranked)))

    def test_online_purchase(self):
        titles = [("14ג", "עסקת מכר מרחוק"), ("13ד", "ביטול עסקה מתמשכת"), ("14ה", "תוצאות ביטול עסקה"),
                  ("11", "אי־התאמה"), ("14", "הודעה על אי־התאמה")]
        subs = ["מתי מוצר נחשב לא תקין (אי־התאמה)", "ביטול העסקה ועד מתי", "מה המוכר צריך להחזיר"]
        self.assertEqual(self.anchored(titles, subs), {"11": [1], "14ג": [2], "14ה": [3]})

    def test_unrelated_question_gets_no_anchor(self):
        self.assertEqual(self.anchored([("34ו", "קטינות"), ("22", "הפסקות")], ["החזרת פיקדון בסוף השכירות"]), {})

    def test_age_question_is_added_only_when_open(self):
        plan = {"sub_questions": list("אבגדה"), "people": [{"who": "ילד", "age_group": "minor"}]}
        got = W.add_age_question(plan, ["חוק העונשין"], "ילד דחף אותי")["sub_questions"]
        self.assertEqual(got, [*"אבגד", T.AGE_QUESTION])
        self.assertIs(W.add_age_question(plan, ["חוק העונשין"], "ילד בן 14 דחף אותי"), plan)
        self.assertIs(W.add_age_question(plan, ["חוק המכר"], "ילד דחף אותי"), plan)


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
