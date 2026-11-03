# ⚖️ ג'מי משפט (Gemi Mishpat)

Hebrew legal-information web app (part of the "Gemi" series). General information only — not legal advice.

**Stage 1 of 6:** app shell, RTL design, deterministic emergency layer, structured answer from Groq (`openai/gpt-oss-120b`). No verified sources yet.

- `app.py` — the Streamlit app (main file).
- `config_texts.py` — system prompt, emergency keyword lists and emergency numbers.
- Secret required on Streamlit Community Cloud: `GROQ_API_KEY` (App settings → Secrets).

Run locally: `pip install -r requirements.txt && streamlit run app.py`
