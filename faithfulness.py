"""Does each sentence of the answer say what its sources say?

One request, to a model with a quota of its own, compares the finished answer with the law
text. A sentence that goes too far is corrected or removed. If the check fails for any
reason, the answer is shown as it was. A step is never removed: it only loses its details.
"""

import json
import logging
import re
import time

import streamlit as st

import config_texts as T
import llm
import postprocess as P
import sources_wikisource as W

MODEL = "qwen/qwen3.8-27b"  # the strongest chat model on the key besides the two gpt-oss ones
VERSION = "1.2"
TIMEOUT = 25
MAX_LAW_CHARS = 6000   # all sections together, about 2,600 tokens
MAX_SECTION_CHARS = 2000
STATUSES = ("supported", "partly", "not_supported")

log = logging.getLogger("gemimishpat.faithfulness")

PROMPT = """You check a Hebrew legal answer against the text of Israeli law. You get the user's question, numbered law SECTIONS, and numbered SENTENCES. Judge each sentence ONLY by the sections it cites, never by what you know.
status:
- "supported": the cited sections say it, in any wording. A plain summary, or leaving out details, is still supported.
- "partly": one part is in the cited sections and another part is not.
- "not_supported": the cited sections do not say it, say something else, or are about something else.
Be strict about who has to do what, to whom, under which condition, how much and until when. In particular:
- A number after "סעיף" in the law is a section number, never a number of days.
- Making an item available to the seller where it was delivered is NOT sending or returning it.
- A rule that frees someone from liability never supports the claim that someone is liable.
- A cost, a right or a condition that the cited text does not mention is not supported (for example delivery costs).
- What the law tells the dealer (העוסק) to do is never something the reader has to do.
- What happened in the user's story needs no source.
GENERAL FACTS that are also true: """ + " ".join(T.VERIFIED_FACTS) + """
corrected: only for "partly": the sentence in simple Hebrew, keeping only what the cited sections say, with the same [n]. Never drop a condition that the sections or the general facts do support. Address the reader in the plural (אתם). No new facts, no section numbers.
Return ONLY JSON with one entry for EVERY sentence: {"results": [{"id": 1, "status": "supported"}, {"id": 2, "status": "partly", "corrected": "..."}]}"""


def split_claims(text: str) -> list:
    """Sentences, where a part before a semicolon stays with the citation that follows it."""
    out = []
    for line in P.split_lines(text):
        parts = []
        for s in P.split_sentences(line):
            if parts and parts[-1].endswith(";") and not P.CITE.search(parts[-1]):
                parts[-1] += " " + s
            else:
                parts.append(s)
        out += parts
    return out


def _is_ours(sentence: str) -> bool:
    """Written by code from checked texts, so there is nothing to verify."""
    bare = re.sub(r"\s*\[\d+\]", "", sentence).strip(" .")
    return any(bare in own or own in bare for own in (t.strip(" .") for t in T.CODE_SENTENCES))


def claims(data: dict) -> list:
    """Every sentence with a citation, once. Without one there is no text to compare with, and
    in tests the model judged such sentences badly; the rules in postprocess cover them."""
    texts = [P.as_text(data.get("short_answer")), P.as_text(data.get("law_explanation"))]
    texts += [P.as_text(p.get("legal_position")) for p in data.get("people") or [] if isinstance(p, dict)]
    texts += [P.as_text(s) for s in data.get("steps") or []] + [P.as_text(data.get("uncertainty"))]
    found = dict.fromkeys(s for t in texts for s in split_claims(t))
    return [s for s in found if P.CITE.search(s) and not _is_ours(s)]


def full_text(source: dict) -> str:
    """The whole section; the answer model may have seen only a part of a long one."""
    try:
        for sec in W.fetch_law_sections(source["law_title"]):
            if sec["section_label"] == source["section_label"]:
                return W.readable_text(sec)
    except Exception:
        pass
    return W.readable_text(source)


def limits_of(source: dict) -> str:
    """The defence is limited by another section of the same law: the act must be reasonable.
    Without that text the check would call "reasonable force" unsupported."""
    if not P.is_defence(source["text"]):
        return ""
    try:
        for sec in W.fetch_law_sections(source["law_title"]):
            if "לא היה סביר" in sec["text"] and source["section_number"] in W.referenced_numbers(sec["text"]):
                return f"\n({sec['section_label']}, which limits it: {sec['text']})"
    except Exception:
        pass
    return ""


def build_message(question: str, sentences: list, texts: dict, titles: dict, about: dict = {}) -> str:
    """about: {sentence: the person it is about}, since "הוא ביצע תקיפה" alone cannot be judged."""
    used = sorted(texts)
    lines, room = [], MAX_LAW_CHARS
    for left, n in zip(range(len(used), 0, -1), sorted(used, key=lambda n: len(texts[n]))):
        citing = " ".join(s for s in sentences if f"[{n}]" in s)
        text = W.focus_text(texts[n], min(MAX_SECTION_CHARS, room // left), citing)
        room -= len(text)
        lines.append((n, f"[{n}] {titles[n]}\n{text}"))
    items = [f"{i}. " + (f"(about {about[s]}) " if about.get(s) else "") + s for i, s in enumerate(sentences, 1)]
    return (f"QUESTION: {question}\n\nSECTIONS:\n" + "\n\n".join(t for _, t in sorted(lines))
            + "\n\nSENTENCES:\n" + "\n".join(items))


@st.cache_data(ttl=24 * 60 * 60, show_spinner=False)
def _ask(message: str, model: str, version: str) -> list:
    def call():
        raw = llm.chat_json(
            model,
            [{"role": "system", "content": PROMPT}, {"role": "user", "content": message}],
            {"temperature": 0, "max_completion_tokens": 2000, "response_format": {"type": "json_object"}},
            timeout=TIMEOUT,
        )
        results = json.loads(raw).get("results")
        if not isinstance(results, list) or not results:
            raise ValueError("no results")
        return results

    try:
        return call()
    except llm.RateLimited as e:  # the only failure worth a short wait
        if e.retry_after is None or e.retry_after > llm.MAX_RETRY_WAIT:
            raise
        time.sleep(e.retry_after + 0.5)
        return call()


def read_results(results: list, sentences: list) -> dict:
    """{sentence: (status, corrected)}; an entry that makes no sense is ignored."""
    out = {}
    for r in results:
        if not isinstance(r, dict) or r.get("status") not in STATUSES:
            continue
        m = re.fullmatch(r"\s*(\d+)\s*", str(r.get("id", "")))
        if m and 1 <= int(m[1]) <= len(sentences):
            corrected = r.get("corrected")
            out[sentences[int(m[1]) - 1]] = (r["status"], corrected if isinstance(corrected, str) else "")
    return out


def accept_correction(original: str, corrected: str, texts: dict, question: str) -> str:
    """The corrected sentence after the usual fixers, or "" if it breaks one of the rules."""
    own = [int(n) for n in P.CITE.findall(original)]
    text = P.detach_citations(corrected.strip())
    if (
        not re.search("[א-ת]{2}", text) or re.search("[A-Za-z]{2}", text) or P.strip_templates(text) != text
        or P.strip_urls(text) != text or re.search(r"סעיף\s*\d", text) or re.search(r"\d[\d -]{5,}\d", text)
        or len(text) > 1.5 * len(original) + 60 or not set(map(int, P.CITE.findall(text))) <= set(own)
    ):
        return ""
    if own and not P.CITE.search(text):
        end = re.search(r"[.!?;]*$", text)
        text = f"{text[:end.start()]} {''.join(f'[{n}]' for n in own)}{end[0]}"
    if original.rstrip().endswith((".", ";")) and not text.endswith((".", "!", "?")):
        text += "."
    if not re.search(r"[.!?;]$", original.rstrip()):
        text = text.rstrip(" .")
    fixed = P.fix_citation_wording(P.fix_number_gender(P.plural_address(text)))
    return P.require_quantity_sources({"short_answer": "", "law_explanation": fixed}, texts, question)["law_explanation"]


def verify_answer(result: tuple, question: str, people: list = ()) -> tuple:
    """result is what app.finalize_answer returned; the same shape comes back. people: the
    planner's list, to write a line again that lost its only sentence."""
    data, cited, uncited, words = result
    sentences = claims(data)
    if not cited or not sentences:
        return result
    try:
        texts = {s["n"]: full_text(s) + limits_of(s) for s in cited}
        titles = {s["n"]: f"{s['law_title']}, {s['section_label']}: {s['section_title']}" for s in cited}
        about = {s: p.get("who") for p in data.get("people") or [] if isinstance(p, dict)
                 for s in split_claims(P.as_text(p.get("legal_position")))}
        message = build_message(question, sentences, texts, titles, about)
        verdicts = read_results(_ask(message, MODEL, VERSION), sentences)
        if not verdicts:
            raise ValueError("no usable result")
        fixed = {}
        for sentence, (status, corrected) in verdicts.items():
            if status == "partly":
                fixed[sentence] = accept_correction(sentence, corrected, texts, question)
            elif status == "not_supported":
                fixed[sentence] = ""
        log.info("faithfulness: %d checked, %d changed", len(verdicts), len(fixed))
        if not fixed:
            return result
        # What a person can do is advice: a step loses its details, never its action.
        steps = [
            " ".join(P.bare_action(s) if s in fixed else s for s in split_claims(P.as_text(step)))
            for step in data.get("steps") or []]
        out = P.edit_claims({**data, "steps": []}, lambda s: fixed.get(s, s), split_claims)
        out["steps"] = list(dict.fromkeys(s for s in steps if s))
        out["people"] = P.describe_harmed(out["people"], list(people), cited)
        out = P.finish(out, cited, question)
        out, still_cited, dropped = P.renumber_citations(out, cited)
        return out, still_cited, dropped + uncited, words
    except Exception as e:
        # Never the message of the error: it may hold parts of the request.
        log.warning("faithfulness check skipped: %s", type(e).__name__)
        return result
