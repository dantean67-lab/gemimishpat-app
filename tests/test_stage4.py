"""Stage 4: Hebrew repair, law quotes, limits in steps, example buttons, layout. No network."""

import json
import unittest
from unittest import mock

from streamlit.testing.v1 import AppTest

from tests.test_stage3 import app, retrieval, src
from tests.test_stage36 import CONSUMER_14C, Q2, Q3, S20_FULL, S22_FULL, S24_FULL, YOUTH, YOUTH_TERMS

F, P, T, W = app.F, app.P, app.T, app.W


class GrammarRepair(unittest.TestCase):
    def test_accepted(self):
        for given, want in {
            "הצדק שלכם הוא לבטל את העסקה בתוך 14 ימים [1].": "הזכות שלכם היא לבטל את העסקה בתוך 14 ימים [1].",
            "העבודה לא תזיק לבריאותו ובפיתוחו של הנער [1].": "העבודה לא תזיק לבריאותו ובהתפתחותו של הנער [1].",
            "על המעסיק לשלם לשכר העבודה [2]": "על המעסיק לשלם את שכר העבודה [2]",
            "אפשר לבטל בתוך ארבעה עשר ימים ממועד קבלה [1].": "אפשר לבטל בתוך ארבעה עשר ימים ממועד הקבלה [1].",
            "ההפסקה היא שלוש רבעי שעה [1].": "ההפסקה היא שלושה רבעי שעה [1].",
        }.items():
            self.assertEqual(F.accept_grammar(given, want), want)

    def test_refused(self):
        given = 'לפי החוק "נער לא יועסק בלילה", ולכן המעסיק לא רשאי להעסיק ילד יותר משמונה שעות ביום, ועד 40 בשבוע [1].'
        for a, b in (("40", "45"), ("[1]", "[2]"), (" [1]", ""), ("משמונה", "מתשע"), ("יועסק", "יעבוד"), ("לא רשאי", "רשאי"),
                     ("ילד", "ילדה"), ("ועד", "ולפחות"), ("המעסיק", "העובד"), ("ביום", "daily")):
            self.assertIn(a, given)
            self.assertEqual(F.accept_grammar(given, given.replace(a, b)), given, (a, b))
        self.assertEqual(F.accept_grammar(given, "משפט אחר לגמרי [1]."), given)
        for junk in ("", None, 5, given + "\nעוד"):
            self.assertEqual(F.accept_grammar(given, junk), given)

    def verify(self, results, **data):
        F._ask.clear()
        data = {"short_answer": "", "law_explanation": "", "steps": [], "people": [], "who_to_contact": [], "uncertainty": "", **data}
        with mock.patch.object(W, "fetch_law_sections", return_value=[]), \
             mock.patch.object(F.llm, "chat_json", return_value=json.dumps({"results": results})) as chat:
            out = F.verify_answer((data, [src(1, text="ביטול בתוך 14 ימים")], [], []), Q3)[0]
        return out, chat

    def test_one_request_repairs_cited_and_uncited_sentences(self):
        out, chat = self.verify(
            [{"id": 1, "status": "supported", "grammar": "הזכות שלכם היא לבטל את העסקה [1]."},
             {"id": 2, "status": "not_supported", "grammar": "לשמור את הקבלה של המוצר שקניתם"}],
            law_explanation="הצדק שלכם הוא לבטל את העסקה [1].", steps=["לשמור את קבלה של המוצר שקניתם"])
        self.assertEqual(out["law_explanation"], "הזכות שלכם היא לבטל את העסקה [1].")
        self.assertEqual(out["steps"], ["לשמור את הקבלה של המוצר שקניתם"])  # its verdict does not count
        self.assertEqual(chat.call_count, 1)
        self.assertIn("2. (language only) לשמור", chat.call_args.args[1][1]["content"])
        self.assertIn('"grammar"', F.PROMPT)

    def test_a_doubted_step_is_still_reduced(self):
        out, _ = self.verify([{"id": 1, "status": "supported"}, {"id": 2, "status": "partly", "grammar": "לבטל את העסקה תוך 14 ימים [1]"}],
                             law_explanation="אפשר לבטל את העסקה [1].", steps=["לבטל את עסקה תוך 14 ימים [1]"])
        self.assertEqual(out["steps"], ["לבטל את העסקה"])


class LawQuotes(unittest.TestCase):
    def rule(self, text, ages=(15,), num="1", law=YOUTH):
        sec = src(1, law=law, num=num, text=text)
        with mock.patch.object(W, "fetch_law_sections", return_value=[sec, YOUTH_TERMS]):
            return W.main_rule(sec, list(ages))

    def test_only_a_definition_with_a_time_or_amount(self):
        a, b, _ = S24_FULL.split("\n")
        self.assertEqual(self.rule(S24_FULL), [a, b])
        self.assertEqual(self.rule(S20_FULL), [S20_FULL.split("\n")[0]])
        section_numbers = "(א) לא יועסק נער יותר משמונה שעות עבודה ליום.\n(ג) ”שעות עבודה“ פירושו – הזמן שבו עומד הנער לרשות העבודה, לרבות הפסקות לפי סעיף 22א, חוץ מהפסקות על פי סעיף 22."
        self.assertEqual(len(self.rule(section_numbers)), 1)

    def test_14c_quotes_the_right_to_cancel(self):
        right = "(ג) בעסקת מכר מרחוק רשאי הצרכן לבטל את העסקה –\n(1) בנכס – מיום עשיית העסקה ועד ארבעה עשר ימים מיום קבלת הנכס;"
        text = "(א) בשיווק מרחוק חייב העוסק לגלות לצרכן פרטים אלה:\n(1) השם;\n(ב) מסמך בכתב.\n" + right + "\n(ד) חריגים."
        self.assertEqual(self.rule(text, (), "14ג", "חוק הגנת הצרכן"), [right])
        self.assertEqual(self.rule(text, (), "14ד", "חוק הגנת הצרכן")[0][:3], "(א)")

    def test_labels_are_dropped_and_the_block_is_separate(self):
        self.assertEqual(P.quote_text(["(א) נער לא יועסק.", "(ד)(1) מעסיק רשאי –\n(1) כך"]), "נער לא יועסק.\nמעסיק רשאי –\n(1) כך")
        data = {"law_explanation": "מותר [1].", "law_quotes": [{"lead": "לפי סעיף 24 בחוק עבודת הנוער:", "text": "נער <לא> יועסק.", "cite": "[2]"}]}
        with mock.patch.object(app.st, "markdown") as md, mock.patch.object(app.st, "expander"):
            app.render_answer(data, [src(1), src(2)], [], [])
        card = next(c.args[0] for c in md.call_args_list if "מה החוק אומר" in c.args[0])
        self.assertIn("מלשון החוק", card)
        self.assertIn("&quot;נער &lt;לא&gt; יועסק.&quot;", card)
        self.assertIn("[2]</a>", card)
        self.assertIn("gm-quote", card)


class Limits(unittest.TestCase):
    CITED = [src(1, law=YOUTH, num="20", text=S20_FULL), src(2, law=YOUTH, num="24", text=S24_FULL), src(3, law=YOUTH, num="22", title="הפסקות", text=S22_FULL)]
    HOURS = "לוודא שלא עובדים יותר מ-8 שעות ביום ו-40 שעות בשבוע [1]"
    NIGHT = "לוודא שלא עובדים בלילה, בין 20:00 ל-08:00 [2]"

    def steps(self, *steps, ages=(15,), cited=None):
        cited = self.CITED if cited is None else cited
        data = {"law_explanation": "א [1]. ב [2]. ג [3].", "steps": list(steps)}
        return P.state_limits((data, cited, [], []), {s["n"]: s["text"] for s in cited}, list(ages))[0]["steps"]

    def test_the_limit_replaces_the_errand(self):
        self.assertEqual(self.steps("לבדוק את התקנות של שר העבודה לגבי מספר השעות המותר", "לשמור תלושי שכר"), [self.HOURS, "לשמור תלושי שכר"])
        self.assertEqual(self.steps("לעיין בתקנות לגבי עבודה בלילה"), [self.NIGHT])
        self.assertEqual(self.steps("לברר בתקנות מהן השעות המותרות ומה הדין לגבי עבודת לילה"), [self.HOURS, self.NIGHT])
        self.assertEqual(self.steps("לשמור תלושים ולבדוק את התקנות לגבי שעות העבודה"), ["לשמור תלושים", self.HOURS])
        self.assertEqual(self.steps("לבדוק את התקנות לגבי הפסקות"), ["לוודא שיש הפסקות כמו שכתוב בחוק [3]"])

    def test_not_twice(self):
        said = "לא לעבוד יותר משמונה שעות ביום וארבעים שעות בשבוע [1]"
        self.assertEqual(self.steps(said, "לבדוק את התקנות לגבי מספר השעות"), [said])

    def test_night_hours_depend_on_the_age(self):
        for ages in ((), (17,)):
            self.assertEqual(self.steps("לבדוק בתקנות מה מותר בלילה", ages=ages), ["לוודא שלא עובדים בשעות הלילה שכתובות בחוק [2]"])

    def test_what_no_source_states_stays(self):
        for step in ("לבדוק את התקנות לגבי סוגי העבודות הקלות", "לשאול את המעסיק על השעות"):
            self.assertEqual(self.steps(step), [step])
        self.assertEqual(self.steps("לבדוק את התקנות לגבי מספר השעות", cited=[src(1, text="כלל")]), ["לבדוק את התקנות לגבי מספר השעות"])

    def test_live_work_answer(self):
        """The first live "work" answer: section 2א leaves the hours to regulations, section 20 has the general limit."""
        rule = "(הכלל: לא יותר מ-8 שעות ביום ו-40 שעות בשבוע [1])"
        data = {
            "short_answer": "כן, מותר לכם לעבוד בחופשת הלימודים, אך מספר השעות המותר נקבע בתקנות, והמעביד חייב לשלם שכר [2]",
            "law_explanation": "מספר השעות המותר לעבודה בחופשה נקבע בתקנות שיקבע השר, ולכן החוק אינו קובע מספר מדויק כאן [2]. יש הפסקה [3].",
            "steps": ["לפנות למעסיק ולוודא שהעבודה היא קלה והשעון עומד בתקנות השר לגבי מספר השעות", "לשמור תלושים",
                      f"לפנות ל{T.LABOUR_BODY} לקבלת פרטים על התקנות הקובעות את מספר השעות המותר"],
            "uncertainty": "לא כתוב כמה שעות ביום ובשבוע אתם מתכננים לעבוד\nהמספר המדויק של שעות המותר לעבודה בחופשה אינו מצוין במקורות, והוא נקבע בתקנות שיקבע השר"}
        got, cited, *_ = P.state_limits((data, self.CITED, [], []), {s["n"]: s["text"] for s in self.CITED}, [15])
        # numbers follow the order of appearance: section 20 now comes first
        self.assertEqual(got["short_answer"], f"כן, מותר לכם לעבוד בחופשת הלימודים, אך מספר השעות המותר נקבע בתקנות {rule}, והמעביד חייב לשלם שכר [2]")
        self.assertEqual(got["law_explanation"], "מספר השעות המותר לעבודה בחופשה נקבע בתקנות שיקבע השר [2]. יש הפסקה [3].")
        self.assertEqual(got["steps"], [self.HOURS, "לשמור תלושים"])
        self.assertEqual(got["uncertainty"], "לא כתוב כמה שעות ביום ובשבוע אתם מתכננים לעבוד")
        self.assertEqual([s["section_number"] for s in cited], ["20", "24", "22"])

    def test_without_a_limit_in_the_law_nothing_changes(self):
        data = {"short_answer": "מספר השעות נקבע בתקנות [1]", "uncertainty": "מספר השעות אינו מצוין במקורות", "steps": []}
        result = (data, [src(1, text="כלל")], [], [])
        self.assertEqual(P.state_limits(result, {1: "כלל"}, [15]), result)

    def test_regulations_belong_to_the_minister(self):
        for given, want in {
            f"התקנות של {T.LABOUR_BODY} קובעות": "התקנות של שר העבודה קובעות",
            f"לבדוק בתקנות הרלוונטיות של {T.LABOUR_BODY}": "לבדוק בתקנות הרלוונטיות של שר העבודה",
            "התקנות של משרד העבודה והרווחה": "התקנות של שר העבודה",
            f"לבדוק את התקנות ולפנות ל{T.LABOUR_BODY}": f"לבדוק את התקנות ולפנות ל{T.LABOUR_BODY}",
            f"לקרוא על התקנות באתר {T.LABOUR_BODY}": f"לקרוא על התקנות באתר {T.LABOUR_BODY}",
        }.items():
            self.assertEqual(P.finish({"law_explanation": given}, [], Q2)["law_explanation"], want)

    def test_names_change_only_where_someone_is_contacted(self):
        got = P.update_labour_names({
            "steps": ["לפנות למשרד העבודה והרווחה", "לבקש היתר משר העבודה והרווחה", "להתלונן אצל משרד העבודה", "לבדוק את התקנות של משרד העבודה והרווחה לגבי השעות"],
            "who_to_contact": [{"name": "משרד העבודה"}], "law_explanation": "משרד העבודה והרווחה אחראי."})
        self.assertEqual(got["steps"][:3], [f"לפנות ל{T.LABOUR_BODY}", "לבקש היתר משר העבודה", f"להתלונן אצל {T.LABOUR_BODY}"])
        self.assertNotIn(T.LABOUR_BODY, got["steps"][3])
        self.assertEqual(got["who_to_contact"][0]["name"], T.LABOUR_BODY)
        self.assertEqual(got["law_explanation"], "משרד העבודה אחראי.")

    def test_the_prompt_says_so(self):
        self.assertIn("never by an administration", T.SYSTEM_PROMPT)


class Leftovers(unittest.TestCase):
    def test_consumer_body(self):
        body = "רשות להגנת הצרכן ולסחר הוגן"
        for given, want in {"המשרד להגנת הצרכן": "ה" + body, "לפנות למשרד להגנת הצרכן": "לפנות ל" + body, "לוועדה להגנת הצרכן": "ל" + body,
                            "מהמשרד להגנת הצרכן": "מה" + body, "במשרד להגנת הצרכן": "ב" + body, "הוועדה להגנת הצרכן ולסחר הוגן": "ה" + body,
                            "המשרד להגנת הסביבה": "המשרד להגנת הסביבה"}.items():
            self.assertEqual(P.fix_body_name(given), want)
        contact = app.fix_contacts([{"name": "המשרד להגנת הצרכן"}])[0]
        self.assertEqual(contact["name"], "ה" + body)
        self.assertIn("gov.il", contact["link"])

    def test_plural_with_prefixes(self):
        for given, want in {"כדי שתוכל לבטל": "כדי שתוכלו לבטל", "ותוכל לבטל": "ותוכלו לבטל", "כשקיבלת את המוצר": "כשקיבלתם את המוצר",
                            "לכשתקבל את הכסף": "לכשתקבלו את הכסף", "מכיוון שכשקיבלת אותו": "מכיוון שכשקיבלתם אותו", "מרגע שתתחיל לעבוד": "מרגע שתתחילו לעבוד",
                            "לפני שתעבוד": "לפני שתעבדו", "כשהגעת לחנות": "כשהגעתם לחנות", "ותשמור את הקבלה": "ותשמרו את הקבלה",
                            "הגעת המוצר": "הגעת המוצר", "התחלת העבודה": "התחלת העבודה", "החברה תשמור": "החברה תשמור", "לקחת קבלה": "לקחת קבלה"}.items():
            self.assertEqual(P.plural_address(given), want)


class Page(unittest.TestCase):
    def open(self):
        return AppTest.from_file(app.__file__, default_timeout=30).run()

    def button(self, at, label):
        return next(b for b in at.button if b.label == label)

    def test_examples_only_fill_the_box(self):
        self.assertEqual([label for label, _ in T.EXAMPLES], ["💼 עבודה בגיל נוער", "📦 קנייה באינטרנט"])
        at = self.open()
        with mock.patch.object(W, "retrieve") as retrieve:
            for label, text in T.EXAMPLES:
                self.button(at, label).click().run()
                self.assertEqual(at.text_area[0].value, text)
                self.assertFalse(at.exception)
        retrieve.assert_not_called()

    def test_notices_are_unchanged(self):
        page = "\n".join(m.value for m in self.open().markdown)
        for text in (T.BETA_BANNER, "רק עורך דין מוסמך רשאי לתת ייעוץ משפטי.", "אל תכתבו שמות מלאים"):
            self.assertIn(app.esc(text), page)

    def test_progress_steps(self):
        self.assertEqual(T.PROGRESS, ["מחפש בספר החוקים…", "בודק אילו סעיפים מתאימים…", "כותב תשובה…", "בודק כל משפט מול החוק…"])
        seen = []
        with mock.patch.object(W, "plan_query", return_value={"law_titles": [], "keywords": [], "sub_questions": [], "people": []}), \
             mock.patch.object(W, "find_laws", return_value=["חוק"]), mock.patch.object(W, "select_sections", return_value=([], [])), \
             mock.patch.object(W, "check_sections", side_effect=lambda *a: seen.append("check") or ([], {})):
            W.retrieve("ש", on_check=lambda: seen.append("step"))
            W.retrieve("ש")
        self.assertEqual(seen, ["step", "check", "check"])

    def test_citation_is_not_glued_to_the_word(self):
        for text in ("מותר [1].", "מותר[1]."):
            self.assertRegex(app.esc_cited(text, {1: src(1)}), r"^מותר&nbsp;<a [^>]+>\[1\]</a>\.$")

    def test_uncertainty_has_a_card_with_a_line_for_each_item(self):
        with mock.patch.object(app.st, "markdown") as md:
            app.render_answer({"uncertainty": "אחד\nשניים"}, [], [], [])
        card = next(c.args[0] for c in md.call_args_list if "מה לא בטוח" in c.args[0])
        self.assertIn("<li>אחד</li><li>שניים</li>", card)
        self.assertIn("gm-uncertain", card)


NUISANCE, SCHOOL, CONSUMER, SALE, PENAL = "חוק למניעת מפגעים", "חוק זכויות התלמיד", "חוק הגנת הצרכן", "חוק המכר", "חוק העונשין"
NEIGHBOURS = "השכנים עושים רעש חזק כל לילה ואני לא מצליח לישון. מה אפשר לעשות?"


class LawHints(unittest.TestCase):
    def test_topics(self):
        for question, want in {
            NEIGHBOURS: [NUISANCE], "יש ריח רע מהמפעל ליד הבית": [NUISANCE], "השכן מעשן ונכנס לי עשן לחדר": [NUISANCE],
            "המורה צעק עליי והעליב אותי מול כל הכיתה. מותר לו?": [SCHOOL], "השעו אותי מבית הספר ליומיים": [SCHOOL],
            Q3: [CONSUMER, SALE], "איך מבטלים עסקה ומקבלים החזר כספי?": [CONSUMER, SALE],
            Q2: [YOUTH], "אני בן 15 ורוצה לעבוד בחופש הגדול. מותר לי? כמה שעות?": [YOUTH],
            "ילד דחף אותי ובעט בי": [PENAL], "תלמיד הרביץ לי בכיתה": [SCHOOL, PENAL],
        }.items():
            self.assertEqual(W.hinted_laws(question), want, question)

    def test_no_topic(self):
        for question in ("בעל הדירה לא מחזיר לי את הפיקדון", "פרסמו עליי תמונה באינטרנט", "אני בן 40 והמעסיק לא שילם לי שכר",
                         "לא הלכתי, שכן ירד גשם", "הוזמנתי לחקירה במשטרה", "ההתנהגות שלו לא מכובדת", ""):
            self.assertEqual(W.hinted_laws(question), [], question)

    def laws(self, named, hinted, found=()):
        with mock.patch.object(W, "verify_titles", side_effect=list), mock.patch.object(W, "search_laws", return_value=list(found)) as search:
            return W.find_laws(named, ["מילה"], hinted), search.called

    def test_added_and_never_replacing(self):
        self.assertEqual(self.laws(["א", "ב"], [NUISANCE]), (["א", "ב", NUISANCE], False))
        self.assertEqual(self.laws(["א", "ב", "ג"], [CONSUMER, SALE]), (["א", "ב", "ג", CONSUMER, SALE], False))
        self.assertEqual(self.laws([SALE, "ב"], [CONSUMER, SALE]), ([SALE, "ב", CONSUMER], False))
        self.assertEqual(self.laws([], [NUISANCE], ["חוק ג"]), ([NUISANCE, "חוק ג"], True))

    def test_retrieve_passes_the_hints(self):
        with mock.patch.object(W, "plan_query", return_value={"law_titles": ["חוק א"], "keywords": [], "sub_questions": [], "people": []}), \
             mock.patch.object(W, "find_laws", return_value=[]) as find:
            W.retrieve(NEIGHBOURS)
        self.assertEqual(find.call_args.args, (["חוק א"], [], [NUISANCE]))


class NeighboursCase(unittest.TestCase):
    """Live: two rental-law sections were judged "does_not_apply", but the reranker's first
    choice counted as a main section, and that turned the verdict into "depends"."""

    SUBS = ["מה נחשב הפרת שקט", "מתי ניתן להגיש תלונה", "איזה צעדים ניתן לנקוט לפני פנייה למשטרה", "האם ניתן לקבל פיצוי"]

    def run_case(self, sections, ranking, verdicts):
        listed = {f"A{s['section_number']}": s for s in sections}
        with mock.patch.object(W, "rerank_message", return_value=("", listed)), mock.patch.object(W, "_rerank_cached", return_value=ranking):
            chosen, _ = W.rerank_candidates(NEIGHBOURS, sections, self.SUBS)
        reply = {"sections": [{"id": i, "status": verdicts[s["section_number"]], "facts": "רעש" if verdicts[s["section_number"]] == "applies" else "",
                               "contradicts": "", "missing": [], "states": [1]} for i, s in enumerate(chosen, 1)]}
        W._check_cached.clear()
        with mock.patch.object(W.llm, "chat_json", return_value=json.dumps(reply)), mock.patch.object(W, "fetch_law_sections", return_value=[]):
            sources, check = W.check_sections(NEIGHBOURS, chosen, self.SUBS)
        self.assertIsNone(W.LAST_CHECK_ERROR)
        return [s["section_number"] for s in W.fitting_sources({"sources": sources, "check": check})]

    RENTAL = [src(1, law="חוק השכירות והשאילה", num="11", title="שימוש ללא הפרעה", text="המשכיר חייב לאפשר לשוכר להשתמש במושכר ללא הפרעה מצדו."),
              src(2, law="חוק השכירות והשאילה", num="23", title="תרופות כלליות בשל הפרת חוזה", text="התרופות לפי פרק זה באות להוסיף על הוראות חוק החוזים.")]

    def test_rental_sections_are_rejected(self):
        got = self.run_case(self.RENTAL, [("A11", [1, 2, 3]), ("A23", [4])], {"11": "does_not_apply", "23": "does_not_apply"})
        self.assertEqual(got, [])

    def test_the_noise_section_stays(self):
        noise = src(3, law=NUISANCE, num="2", title="מניעת רעש", text="לא יגרום אדם לרעש חזק או בלתי סביר, אם הוא מפריע לאדם המצוי בקרבת מקום.")
        got = self.run_case([*self.RENTAL, noise], [("A11", [1, 2]), ("A2", [1]), ("A23", [4])],
                            {"11": "does_not_apply", "23": "does_not_apply", "2": "applies"})
        self.assertEqual(got, ["2"])


class UnknownContacts(unittest.TestCase):
    def test_only_the_purpose(self):
        got = app.fix_contacts([{"name": n, "how": how, "why": "להפסקת הרעש"} for n, how in
                                (("בעל הבית", "דרך האתר הרשמי של הגוף"), ("השכן", ""), ("עירייה", "03-1234567"), ("ועד הבית", "במכתב"))])
        self.assertEqual([(c["how"], c["why"], "link" in c) for c in got], [("", "להפסקת הרעש", False)] * 4)


if __name__ == "__main__":
    unittest.main()
