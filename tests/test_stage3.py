"""Offline unit tests. Run: python -m unittest discover -s tests -t ."""

import json
import logging
import re
import unittest
from unittest import mock
from urllib.parse import unquote

logging.disable(logging.CRITICAL)  # Streamlit warns when it runs without a server

from streamlit.testing.v1 import AppTest

import app
import config_texts as T
import postprocess as P
import sources_wikisource as W


def src(n, law="חוק עבודת הנוער", num=None, text="טקסט", title="כותרת"):
    num = num or str(n)
    return {"n": n, "law_title": law, "section_number": num, "section_label": f"סעיף {num}",
            "section_title": title, "text": text, "order": n, "url": f"https://he.wikisource.org/wiki/x#{n}"}


def retrieval(sources, **plan):
    unanswered = plan.pop("unanswered", [])
    return {"sources": sources, "plan": plan, "unanswered": unanswered}


def cites(data):
    return [int(n) for part in P.CITED_PARTS for s in P._strings(data.get(part)) for n in P.CITE.findall(s)]


class Renumber(unittest.TestCase):
    def test_gaps_close_in_order_of_appearance(self):
        data, cited, uncited = P.renumber_citations(
            {"law_explanation": "א [4]. ב [1][6].", "steps": ["ג [6]", "ד [3]"]},
            [src(i) for i in range(1, 7)])
        self.assertEqual(data["law_explanation"], "א [1]. ב [2][3].")
        self.assertEqual(data["steps"], ["ג [3]", "ד [4]"])
        self.assertEqual([(s["n"], s["section_number"]) for s in cited], [(1, "4"), (2, "1"), (3, "6"), (4, "3")])
        self.assertEqual([s["section_number"] for s in uncited], ["2", "5"])

    def test_every_part_counts(self):
        data, cited, _ = P.renumber_citations(
            {"uncertainty": "ה [1]", "who_to_contact": [{"name": "א", "how": "", "why": "ד [2]"}],
             "steps": ["ג [3]"], "people": [{"who": "נער", "legal_position": "ב [4]"}],
             "law_explanation": "א [5]", "short_answer": "כן"},
            [src(i) for i in range(1, 6)])
        self.assertEqual(cites(data), [1, 2, 3, 4, 5])
        self.assertEqual([s["section_number"] for s in cited], ["5", "4", "3", "2", "1"])

    def test_swapped_numbers_are_not_replaced_twice(self):
        data, _, _ = P.renumber_citations({"law_explanation": "[2] א [1] ב [2]"}, [src(1), src(2)])
        self.assertEqual(data["law_explanation"], "[1] א [2] ב [1]")

    def test_unknown_and_repeated(self):
        data, cited, _ = P.renumber_citations({"law_explanation": "א [9] ב [2][2]"}, [src(1), src(2)])
        self.assertEqual(cites(data), [1])
        self.assertEqual(len(cited), 1)

    def test_no_citations(self):
        data, cited, uncited = P.renumber_citations({"law_explanation": "א"}, [src(1)])
        self.assertEqual((cited, len(uncited)), ([], 1))

    def test_inputs_are_not_changed(self):
        sources = [src(1), src(2)]
        P.renumber_citations({"law_explanation": "[2]"}, sources)
        self.assertEqual([s["n"] for s in sources], [1, 2])


class Finalize(unittest.TestCase):
    def test_sources_field_alone_is_not_a_citation(self):
        data, cited, uncited, _ = app.finalize_answer(
            {"law_explanation": "א [2]", "steps": [], "sources": [1, 2]}, retrieval([src(1), src(2)]))
        self.assertEqual([s["section_number"] for s in cited], ["2"])
        self.assertEqual(len(uncited), 1)

    def test_section_reference_becomes_citation(self):
        data, *_ = app.finalize_answer({"law_explanation": "זו תקיפה (לפי סעיף 378)."},
                                       retrieval([src(1), src(2, num="378")]))
        self.assertEqual(data["law_explanation"], "זו תקיפה [1].")

    def test_sub_clause_without_a_section_is_dropped(self):
        data, *_ = app.finalize_answer({"law_explanation": "הוא עובד כחניך, לפי סעיף (ב)(1) של החוק [1]."},
                                       retrieval([src(1)]))
        self.assertEqual(data["law_explanation"], "הוא עובד כחניך [1].")

    def test_citation_removed_by_a_safety_filter_leaves_no_gap(self):
        data, cited, *_ = app.finalize_answer(
            {"law_explanation": "א", "people": [
                {"who": "האבא", "legal_position": "מתחת לגיל 12 אין אחריות [1]; אסור לתקוף [2]"}]},
            retrieval([src(1), src(2)]))
        self.assertEqual(cites(data), [1])
        self.assertEqual(cited[0]["section_number"], "2")

    def test_unanswered_lines(self):
        data, *_ = app.finalize_answer({"law_explanation": "א", "uncertainty": ["הגיל לא ברור", ""]},
                                       retrieval([src(1)], unanswered=["תשלום שכר", "חייגו 100"]))
        self.assertEqual(data["uncertainty"].split("\n")[:2],
                         ["הגיל לא ברור", "לא מצאתי בספר החוקים הפתוח סעיף שעונה על: תשלום שכר"])
        self.assertNotIn("100", data["uncertainty"])

    def test_no_legal_extras_for_self_harm_or_refusal(self):
        r = retrieval([src(1)], unanswered=["שאלה"], search_words=["מילה"])
        for answer, flag in (({"law_explanation": "א"}, True), ({"short_answer": "לא אוכל לעזור בזה."}, False)):
            data, _, _, words = app.finalize_answer(answer, r, flag)
            self.assertEqual((data["uncertainty"], words), ("", []))


class Contacts(unittest.TestCase):
    def test_old_labour_names(self):
        for name in T.LABOUR_OLD_NAMES + ["מפקח עבודה אזורי", T.LABOUR_BODY]:
            data = app.sanitize_answer({"who_to_contact": [{"name": name, "why": "תלונה"}]}, employment=True)
            c = data["who_to_contact"][0]
            self.assertEqual((c["name"], c["how"]), (T.LABOUR_BODY, ""), name)
            self.assertTrue(c["link"].startswith("https://www.gov.il/"))

    def test_old_names_listed_once(self):
        got = app.fix_contacts([{"name": "משרד העבודה"}, {"name": "מפקח עבודה", "why": "תלונה"}], True)
        self.assertEqual([(c["name"], c["why"]) for c in got], [(T.LABOUR_BODY, "תלונה")])

    def test_not_employment_leaves_names(self):
        c = app.fix_contacts([{"name": "משרד העבודה והרווחה"}])[0]
        self.assertEqual((c["name"], c["how"]), ("משרד העבודה והרווחה", T.CONTACT_HOW_FALLBACK))
        self.assertNotIn("link", c)

    def test_text_keeps_prefix_and_minister(self):
        out = P.update_labour_names({
            "steps": ["לפנות למשרד העבודה והרווחה ולהתלונן"],
            "law_explanation": "שר העבודה והרווחה קובע תנאים, והמפקח עבודה בודק."})
        self.assertEqual(out["steps"], [f"לפנות ל{T.LABOUR_BODY} ולהתלונן"])
        self.assertTrue(out["law_explanation"].startswith("שר העבודה קובע"))

    def test_phones_come_only_from_the_directory(self):
        got = app.fix_contacts([{"name": "משטרה", "how": "03-1234567"}, {"name": "עירייה", "how": "*1234"},
                                {"name": "משרד הרווחה"}])
        self.assertEqual([c["how"] for c in got], ["בטלפון 100", T.CONTACT_HOW_FALLBACK, "בטלפון 118"])

    def test_model_urls_removed(self):
        data = app.sanitize_answer({"who_to_contact": [{"name": "עירייה", "how": "www.fake.gov.il/x"}],
                                    "steps": ["להיכנס לאתר https://fake.example/a"]})
        self.assertEqual(data["who_to_contact"][0]["how"], T.CONTACT_HOW_FALLBACK)
        self.assertNotIn("fake", json.dumps(data))


class EarlierSafetyNets(unittest.TestCase):
    def test_phone_filter(self):
        self.assertNotRegex(app.strip_phones("התקשרו ל-100 או 03-1234567")[0], r"\d")
        self.assertEqual(app.strip_phones("בגיל 105 שנים")[0], "בגיל 105 שנים")

    def test_adult_never_gets_age_12_rule(self):
        self.assertEqual(app.drop_adult_from_age_rule("אם הילד והאבא קטינים מתחת לגיל 12, אין אחריות."),
                         "אם הילד קטין מתחת לגיל 12, אין אחריות.")

    def test_complaint_is_an_option(self):
        step = app.fix_complaint_steps(["להגיש תלונה במשטרה"], True)[0]
        self.assertTrue(step.startswith("אפשר "))
        self.assertIn(app.PARENTS_NOTE, step)

    def test_emergency_flags(self):
        self.assertTrue(app.detect_emergency("הוא בעט בי")["violence"])
        self.assertTrue(app.detect_emergency("אני רוצה למות")["self_harm"])


class Page(unittest.TestCase):
    """The whole page, with the search and the model replaced."""

    def run_page(self, answer, debug=False):
        found = {**retrieval([src(1), src(2), src(3)], people=[], search_words=["עבודת נוער"],
                             unanswered=["תשלום שכר"]), "status": "ok"}
        app.ask_groq.clear()
        with mock.patch.object(W, "retrieve", return_value=found), \
             mock.patch.object(W, "fetch_law_sections", return_value=[]), \
             mock.patch("llm.chat_json", return_value=json.dumps(answer)), \
             mock.patch("llm.have_key", return_value=True), \
             mock.patch("requests.get", side_effect=AssertionError("network")) as get:
            at = AppTest.from_file(app.__file__, default_timeout=30)
            if debug:
                at.query_params["debug"] = "1"
            at.run()
            at.text_area[0].set_value("שאלה לבדיקה")
            next(b for b in at.button if b.label == "קבלו תשובה").click().run()
        self.assertFalse(at.exception)
        get.assert_not_called()
        return at, "\n".join(m.value for m in at.markdown)

    def test_answer_page(self):
        at, page = self.run_page({"short_answer": "כן", "law_explanation": "א [3]. ב [1].", "steps": ["לבקש החזר"],
                                  "who_to_contact": [{"name": "מפקח עבודה", "why": "תלונה"}]})
        self.assertEqual([e.label for e in at.expander], ["📖 הנוסח המלא של הסעיפים", "סעיפים נוספים שנבדקו"])
        self.assertIn("[1] חוק עבודת הנוער — סעיף 3", page)
        self.assertIn("[2] חוק עבודת הנוער — סעיף 1", page)
        self.assertNotIn("[3]", page)
        self.assertIn("שעונה על: תשלום שכר", page)
        self.assertIn(T.KOLZCHUT_LABEL, page)
        self.assertIn('href="https://www.gov.il/he/departments/units/regularization-and-enforcement"', page)
        order = ["<h4>בשורה אחת", "<h4>מה החוק אומר", "<h4>מה אפשר לעשות", "<h4>למי פונים", "<h4>מה לא בטוח",
                 "<h4>מקורות", "gm-lawtext\"", "סעיף 2"]
        places = [page.index(x) for x in order]
        self.assertEqual(places, sorted(places))

    def test_debug_expander_only_with_the_parameter(self):
        labels = [e.label for e in self.run_page({"law_explanation": "א [1]"}, debug=True)[0].expander]
        self.assertIn("🔧 בדיקת חיבור למקורות (זמני)", labels)


class KolZchut(unittest.TestCase):
    def test_link(self):
        words, url = P.kolzchut_link(["עבודת נוער", "חופשת קיץ"])
        self.assertEqual(words, "עבודת נוער")  # a second pair would make 4 words
        self.assertRegex(url.split("search=")[1], r"^[\w%.-]+$")
        self.assertEqual(unquote(url.split("search=")[1]), words)
        self.assertIsNone(P.kolzchut_link([]))
        for phrases in (["תקיפה", "הגנה עצמית", "אחריות פלילית"], ["א ב ג ד ה"], ["א", "ב", "ג", "ד"]):
            self.assertLessEqual(len(P.kolzchut_link(phrases)[0].split()), 3)

    def test_only_the_constant_mentions_the_site(self):
        for mod in (app, P, W):
            with open(mod.__file__, encoding="utf-8") as f:
                self.assertNotIn("kolzchut.org", f.read())


WIKI = """{{ח:קטע2|פרק א|פרק א׳: כללי}}
{{ח:סעיף|1|הגדרות}}
{{ח:ת}} ”ילד“ – מי שטרם מלאו לו 16 שנה;
{{ח:קטע2|פרק ב|פרק ב׳: עבודה}}
{{ח:קטע3|פרק ב סימן א|סימן א׳: {{ח:פנימי|סעיף 2|שעות}}}}
{{ח:סעיף|2|שעות עבודה}}
{{ח:ת}} לא יועסק ילד יותר משמונה שעות ביום.
{{ח:סעיף|3|הפסקות}}
{{ח:ת}} הפסקה של חצי שעה לפחות תינתן לילד.
{{ח:קטע2|פרק ג|פרק ג׳: שונות}}
{{ח:סעיף|4|ביצוע}}
{{ח:ת}} השר ממונה על ביצוע חוק זה ועל תקנותיו.
{{ח:קטע2|תוספת|תוספת}}
{{ח:סעיף*|(1)||עוגן=תוספת 1 פרט 1}}
{{ח:ת}} פריט ארוך מספיק בתוספת הראשונה."""


class Retrieval(unittest.TestCase):
    def setUp(self):
        self.secs = W.split_sections("חוק א", WIKI)

    def expand(self, cands, limit=80):
        with mock.patch.object(W, "fetch_law_sections", return_value=self.secs), \
             mock.patch.object(W, "SMALL_LAW_SECTIONS", limit):
            return [s["section_number"] for s in W.expand_candidates([{**c, "_score": 1.0} for c in cands])]

    def test_chapters(self):
        self.assertEqual([s["chapter"] for s in self.secs[:4]], [
            ("פרק א׳: כללי",), ("פרק ב׳: עבודה", "סימן א׳: שעות"),
            ("פרק ב׳: עבודה", "סימן א׳: שעות"), ("פרק ג׳: שונות",)])
        self.assertEqual(self.secs[1]["text"], "לא יועסק ילד יותר משמונה שעות ביום.")
        self.assertTrue(self.secs[4]["is_item"])

    def test_expansion(self):
        self.assertEqual(self.expand([self.secs[1]], limit=2), ["2", "3"])       # large law: same chapter
        self.assertEqual(self.expand([self.secs[1]]), ["2", "1", "3", "4"])      # small law: all of it

    def test_prompt_limits(self):
        many = [{**src(i, title="כותרת ארוכה של סעיף בחוק " * 4), "chapter": ("א",), "is_item": False,
                 "text": "ט" * 40} for i in range(1, 400)]
        with mock.patch.object(W, "fetch_law_sections", return_value=many):
            out = W.expand_candidates([{**many[0], "_score": 1.0}])
        self.assertEqual(len(out), W.MAX_RERANK_TITLES)
        msg, listed = W.rerank_message("שאלה " * 200, out, ["א", "ב"])
        self.assertLess(W._estimate_tokens(W.RERANK_PROMPT + msg), 3000)
        self.assertEqual(len(re.findall(r"^A\d+ \| ", msg, re.M)), len(listed))

    def test_parse_ranking(self):
        raw = json.dumps({"answers": {"1": ["A20", "A2", "A99"], "2": ["A20", "B2"], "7": ["A2"]}, "also": ["C5", 3]})
        self.assertEqual(W.parse_ranking(raw, ("A2", "A20", "B2", "C5"), 2),
                         [("A20", [1, 2]), ("A2", [1]), ("B2", [2]), ("C5", [])])

    def test_ids_are_law_letter_and_section_number(self):
        msg, listed = W.rerank_message("ש", [src(1, num="20"), src(2, law="חוק ב", num="20")], [])
        self.assertEqual({k: s["n"] for k, s in listed.items()}, {"A20": 1, "B20": 2})
        self.assertIn("# B = חוק ב", msg)

    def test_caps_keep_the_only_answer(self):
        ranked = [{**src(i), "answers": []} for i in range(1, 9)] + [{**src(9), "answers": [1]}]
        ranked += [{**src(i, law="חוק ב"), "answers": []} for i in range(10, 15)]
        got = W.choose_sections(ranked, 1)
        self.assertEqual(len(got), W.MAX_SECTIONS)
        self.assertEqual(sum(s["law_title"] == "חוק עבודת הנוער" for s in got), W.MAX_PER_LAW)
        self.assertIn("9", [s["section_number"] for s in got])

    def test_unanswered_sub_questions(self):
        cands = [{**s, "_score": 1.0} for s in self.secs[:3]]
        reply = '{"answers":{"1":["A2"]}}'
        W._rerank_cached.clear()
        with mock.patch.object(W.llm, "chat_json", return_value=reply):
            chosen, missing = W.rerank_candidates("ש", cands, ["שעות", "שכר"])
        self.assertEqual(([s["section_number"] for s in chosen], missing), (["2"], ["שכר"]))
        with mock.patch.object(W.llm, "chat_json", side_effect=RuntimeError):
            chosen, missing = W.rerank_candidates("ש אחרת", cands, ["שעות"])
        self.assertEqual((len(chosen), missing), (3, []))

    def test_rerank_waits_out_a_short_rate_limit_once(self):
        cands = [{**self.secs[1], "_score": 1.0}]
        reply = '{"answers":{"1":["A2"]}}'
        for wait, calls, error in ((3, 2, False), (60, 1, True)):
            W._rerank_cached.clear()
            with mock.patch.object(W.llm, "chat_json", side_effect=[W.llm.RateLimited(wait), reply]) as chat, \
                 mock.patch.object(W.llm.time, "sleep"):
                W.rerank_candidates("ש", cands, ["שעות"])
            self.assertEqual((chat.call_count, bool(W.LAST_RERANK_ERROR)), (calls, error))

    def test_budget_shares_room(self):
        out = W.budget_sections([src(i, text="מילה " * 400) for i in range(1, 8)] + [src(8, text="קצר")])
        self.assertEqual(len(out), 8)
        self.assertLessEqual(sum(len(s["text"]) for s in out), W.TOTAL_CHARS + 16)
        self.assertEqual(out[7]["text"], "קצר")

    def test_overrides(self):
        a = src(1, num="2", text="כלל")
        b = src(2, num="2א", text="מותר, על אף האמור בסעיף 2, בעבודות קלות; על אף האמור בסעיף קטן (א); על אף האמור בסעיף 21")
        self.assertEqual(W.find_overrides([a, b, src(3, law="חוק ב", num="2")]), [(2, 1)])
        with mock.patch.object(W, "fetch_law_sections", return_value=[]):
            self.assertIn("Source 2 overrides source 1", W.format_sources_for_prompt([a, b]))

    def test_definition_built_from_age_terms(self):
        defs = [src(1, title="פירושים", text="”ילד“ פירושו – מי שלא מלאו לו 16 שנה;\n”נער“ פירושו – ילד או צעיר;\n"
                    "”פנקס“ – (נמחקה);")]
        with mock.patch.object(W, "fetch_law_sections", return_value=defs):
            self.assertEqual(W.age_definitions([src(2, text="לא יועסק נער")]),
                             ["חוק עבודת הנוער: ”נער“ פירושו – ילד או צעיר;"])

    def test_rule_for_another_age_is_marked(self):
        defs = [src(1, title="פירושים", text="”ילד“ פירושו – מי שעדיין לא מלאו לו 16 שנה;\n"
                    "”צעיר“ פירושו – מי שמלאו לו 16 שנה, אך עדיין לא מלאו לו 18 שנה;\n”נער“ פירושו – ילד או צעיר;")]
        night = src(2, text="נער לא יועסק בלילה.\nלגבי ילד וצעיר – 12 שעות.\nרשאי להעסיק צעיר עד 01:00.\nהפסקה 3⁄4 שעה.")
        with mock.patch.object(W, "fetch_law_sections", return_value=defs):
            at = {age: W._mark_rules_by_age(night, [age]).split("\n") for age in (15, 17)}
        self.assertEqual([line.startswith("[DOES NOT") for line in at[15]], [False, False, True, False])
        self.assertFalse(any(line.startswith("[DOES NOT") for line in at[17]))
        self.assertIn("45 דקות", at[15][3])

    def test_mentioned_ages(self):
        self.assertEqual(W.mentioned_ages("נער בן 15 ואחותו בת 9, אבא בן 45, משנת 2015"), [9, 15])

    def test_age_definitions(self):
        with mock.patch.object(W, "fetch_law_sections", return_value=self.secs):
            self.assertEqual(len(W.age_definitions([self.secs[1]])), 1)


if __name__ == "__main__":
    unittest.main()
