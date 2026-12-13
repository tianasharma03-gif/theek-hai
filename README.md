# Theek Hai?

**A Gemini voice companion that chats with elderly parents at medicine time, like family and not like a supervisor, and tells their child how they are really doing.**

Parents living alone often say "sab theek hai" so their children don't worry. Theek Hai? has a short, warm conversation in natural Hindi, checks on medicines along the way, and passes on what matters: a missed tablet, a knee that aches, or "TV ka recharge kar do".

![Rohan's phone with the care plan, next to Mummy's phone](docs/images/demo.jpg)

## How it works
1. **Rohan writes one message.** Medicines, what he is curious about (did she eat, did she go for her walk, is she really fine), and news to share. Gemini turns it into a plan he confirms.
2. **Priya calls.** She always says she is Rohan's AI helper. She asks about tablets, then chats about a few things, taking turns across calls so it never feels like a checklist.
3. **Not sure which tablet?** Mummy shows the strip to the camera. The answer is *matches*, *different* or *not sure*. It never guesses.
4. **Rohan sees what she said**, in her own words, with requests as to-dos. When he marks one done, the next call tells her.

## An alarm needs one witness, reassurance needs two
- A dose is recorded as "She said she took it" only when the live agent **and** a separate Gemini check of the call audio agree. Otherwise it says "not sure".
- A single sign of an emergency, such as "main gir gayi", alerts the family at once.
- Quotes are checked against what she actually said.
- It never diagnoses, changes a dose or tells her to take a tablet.
- Things she asks to keep private stay private, except emergencies, doses and medicine running low.

Gemini proposes, ordinary code decides: see [`backend/app/rules.py`](backend/app/rules.py).

## Built with
| Part | Technology |
|---|---|
| Voice call | Gemini 3.8 Live, in Mumbai (`asia-south1`) |
| Agent and tools | Google Agent Development Kit (ADK) |
| Post-call check, strip reading | Gemini 4 Hydrogen, with Gemini 3.5 Flash-Lite as backup |
| Planning, English captions | Gemini 3.5 Flash-Lite |
| Platform | Gemini Enterprise Agent Platform, Cloud Run |
| App | Python, FastAPI, WebSockets, SQLite, React, TypeScript |

## Run it
Needs Python 3.13 and Node 22.

```bash
python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt
cd web && npm ci && npm run build && cd ..
```

Rehearsal mode is scripted, with no AI and no cost:

```bash
VOICE_MODE=rehearsal .venv/bin/uvicorn --factory app.main:build_app --app-dir backend --port 8000
```

For real Gemini calls, copy `.env.example` to `.env`, add your Google Cloud project ID, run `gcloud auth application-default login`, then start it without `VOICE_MODE=rehearsal`. Open http://localhost:8000/demo in Chrome and allow the microphone.

## Tests
```bash
.venv/bin/python -m pytest
cd web && npx vitest run
```

An early check of the **backup** post-call model alone, using one computer-generated Hindi voice and simulated noise:

| Line | Replies | Correct | Wrongly "taken" |
|---|---|---|---|
| Quiet | 30 | 28 | 2 |
| Phone with TV noise | 30 | 24 | 2 |

This is not the accuracy of the whole system, where two checks must agree before a dose counts as taken. Full tests with real, older speakers are still to do.

## Limits of this prototype
- Calls run in the browser, not over the phone network.
- Alerts appear on the child's screen; no SMS or WhatsApp yet.
- Tested mainly in Hindi.
- It is a demo, not a medical device or an emergency service.
