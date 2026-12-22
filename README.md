# ⚖️ ג'מי משפט (Gemi Mishpat)

Hebrew legal-information web app (part of the "Gemi" series). General information only — not legal advice.

**Stage 3 of 6:** answers are built from law sections retrieved from the Open Law Book (ספר החוקים הפתוח) on Hebrew Wikisource. Pipeline: query planning (`openai/gpt-oss-20b`) → title check + search on Wikisource → section split and keyword scoring → neighbouring sections added and reranked by title (`openai/gpt-oss-20b`) → answer (`openai/gpt-oss-120b`) with [n] citations. Source links are built by code, never by the model.

- `app.py` — the Streamlit app (main file).
- `sources_wikisource.py` — retrieval from Hebrew Wikisource.
- `postprocess.py` — citation numbering, labour-authority names, links and "what is uncertain" lines.
- `tests/` — offline unit tests: `python -m unittest discover -s tests -t .`
- `llm.py` — small Groq helper.
- `config_texts.py` — system prompt, verified facts, allowed phones, emergency keyword lists and numbers.

Law texts: Open Law Book on Hebrew Wikisource, CC BY-SA.
- Secret required on Streamlit Community Cloud: `GROQ_API_KEY` (App settings → Secrets).

Run locally: `pip install -r requirements.txt && streamlit run app.py`

Add `?debug=1` to the URL to show the source connection check. Kol Zchut is only linked to; the app never sends it a request.
