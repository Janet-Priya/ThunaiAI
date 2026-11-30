# துணை Thunai · CompanionAI

A voice-first companion for cancer patients in India. It talks in Tamil, English or a mix, remembers earlier conversations,
shows caregivers an emotion trend, and lets the patient leave **legacy messages** for loved ones, delivered only with safeguards.

> Not a medical device and not a legal will. It never gives medical advice and redirects health questions to the care team.

## Run it (one command)

```bash
docker compose up --build
# open http://localhost:3000
```

The app starts and shows its main screen **without any keys**. Without `GROQ_API_KEY` the Talk screen shows a "key not set"
message; the Care team view (seeded demo patient) and Messages screen still work.

To enable voice conversation, copy `.env.example` to `.env` and fill in the keys you have:

| Variable | Used for | Required |
|---|---|---|
| `GROQ_API_KEY` | Whisper speech-to-text and the reply model | for voice chat |
| `SARVAM_API_KEY` | Tamil ↔ English translation (falls back to the Groq model) | optional |
| `NEO4J_URI` / `NEO4J_USER` / `NEO4J_PASSWORD` | Graph memory on Neo4j Aura (falls back to in-memory) | optional |

The browser microphone works on `localhost` or HTTPS only.

## How it works

1. Browser records speech → **Whisper large-v3** (Groq) → transcript and language.
2. Tamil is translated to English (**Sarvam Translate**); the model only ever reasons in English.
3. **Memory:** ChromaDB (XLM-R multilingual embeddings) recalls similar past notes; **Neo4j** returns people, treatments and fears.
4. The reply is generated with a no-medical-advice prompt, checked by a safety filter, translated back, and spoken with **edge-tts** (`ta-IN`).
5. In the background, facts, relations, an emotion label, a 1-10 score and a risk flag are extracted and stored.

**Safety:** Tamil and English crisis keywords return a pre-written care message with Tele-MANAS 14416 / 112 and alert the care team,
without depending on any external service. Medical/dosage questions get a redirect to the doctor.

**Legacy messages:** opt-in; the patient chooses recipient and trigger (date, occasion, or "if I can't be reached"), confirms by
listening back, and can edit or delete at any time. "Unreachable" never delivers on absence alone: check-ins escalate, then
**both** trusted contacts must confirm. Only the patient's own recording, or their own typed words, is ever delivered; no AI-generated speech in their voice.

## Stack
FastAPI · ChromaDB · Neo4j · SQLite · APScheduler · hosted speech APIs (Groq Whisper, Sarvam, edge-tts) · plain HTML/JS (no build step)

## Demo data
A simulated patient ("Lakshmi") is seeded on first start. `python reset_demo.py` (server stopped) restores it.
All data is simulated; no real patient data is included.
