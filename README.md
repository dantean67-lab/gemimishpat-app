# ⚖️ ג'מי משפט (Gemi Mishpat)

Hebrew legal-information web app (part of the "Gemi" series). General information only — not legal advice.

**Stage 2 of 6:** answers are built from law sections retrieved from the Open Law Book (ספר החוקים הפתוח) on Hebrew Wikisource. Pipeline: query planning (`openai/gpt-oss-20b`) → title check + search on Wikisource → section split and keyword scoring → answer (`openai/gpt-oss-120b`) with [n] citations. Source links are built by code, never by the model.

- `app.py` — the Streamlit app (main file).
- `sources_wikisource.py` — retrieval from Hebrew Wikisource.
- `llm.py` — small Groq helper.
- `config_texts.py` — system prompt, verified facts, allowed phones, emergency keyword lists and numbers.

Law texts: Open Law Book on Hebrew Wikisource, CC BY-SA.
- Secret required on Streamlit Community Cloud: `GROQ_API_KEY` (App settings → Secrets).

Run locally: `pip install -r requirements.txt && streamlit run app.py`
