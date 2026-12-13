# Theek Hai? working demo: build plan

**Goal:** a judge can watch Rohan describe care in plain words, watch Amma answer a real Gemini voice call, and see the result reach Rohan.
**Rule:** Gemini talks, ordinary code decides. An alarm needs one witness; reassurance needs two.
**Stack:** Python 3.13, FastAPI, SQLite, ADK 2.16 + `gemini-3.8-live` on Gemini Enterprise Agent Platform; React + TypeScript + Vite.
**Run Python as** `.venv/bin/python`. **Tests:** `.venv/bin/python -m pytest`. Shapes: `backend/app/models.py` (binding; do not edit, report problems).

## Constraints for every task
- Never store or show "taken" unless both listeners say taken. Show it as "She said she took it".
- Never tell Amma to take a tablet, change a dose, or that a symptom is harmless. No diagnosis.
- Camera opens only after Amma taps "Show strip".
- Rehearsal mode (scripted, no AI) is always labelled on screen: "Rehearsal: scripted, not AI".
- Never invent test results. Never log audio, keys or transcripts to the console.
- Times are India time (Asia/Kolkata). Visible text is plain and short; no em dashes.
- Each task touches only its own files. No git commits. No new dependencies without saying so.

## HTTP (all JSON unless noted; errors are {"detail": "plain sentence"})
| Call | Body | Returns |
|---|---|---|
| GET /api/state | | AppState |
| GET /api/events | | server-sent events; each `data: {"type":"changed"}` means refetch state |
| POST /api/chat | {"text"} | AppState; updates draft |
| POST /api/plan/confirm | | AppState; 409 if no draft or questions remain |
| POST /api/notes/{id}/done | | AppState |
| POST /api/demo/call | {"slot"?: "08:00"} | Call in state ringing; default = first medicine time; 409 if no plan or a call is open |
| POST /api/demo/weekly | | AppState with weekly |
| POST /api/demo/reset | {"seed": "empty" or "week"} | AppState |
| POST /api/calls/{id}/no_answer | | AppState |
| POST /api/calls/{id}/strip | multipart `photo` (jpeg/png, max 8 MB) | StripOutcome |

## WebSocket /ws/call/{id}
Client to server: binary = PCM16 mono 16 kHz, about 100 ms each; text `{"type":"end"}`.
Server to client: binary = PCM16 mono 24 kHz; text messages:
`{"type":"caption","id","who":"amma"|"helper","text","final":bool}` (same id = replace text),
`{"type":"english","id","text"}`, `{"type":"interrupted"}` (drop queued audio),
`{"type":"show_strip"}`, `{"type":"strip_result","outcome":StripOutcome}`,
`{"type":"urgent","text"}`, `{"type":"ended"}`, `{"type":"error","message"}`.

## Task A: rules, storage, service, server
Files: `backend/app/rules.py, store.py, service.py, main.py`, `backend/tests/test_rules.py, test_service.py, test_api.py`.
`rules.py` is pure functions, no I/O:
- `dose_status(live, second) -> DoseStatus`: both taken -> taken; exactly one taken -> unsure; either missed -> missed; either later -> later; else unsure. (None counts as unsure.)
- `compare_strip(a: StripRead, b: StripRead, due: list[PlanItem], plan: Plan) -> StripOutcome`: both readable and equal after normalising, with brand and strength present, else not_sure. Match brand+strength+suffix with a medicine due now -> matches; otherwise different. Same brand but plan lacks strength -> not_sure. `say` lines: matches "Haan, yeh aapki abhi wali goli se milti hai."; different "Yeh abhi wali goli nahi lag rahi. Ise abhi alag rakhiye aur Rohan se pooch lijiye."; not_sure "Mujhe theek se nahi dikh raha. Rohan se pooch lijiye." (child's name from argument).
- `urgent_phrase(text) -> str | None`: finds fall, chest pain, cannot breathe, fainted, stroke signs, in English, Roman Hindi, Devanagari. Must catch "main gir gayi", "gir gaya tha", "seene mein dard", "saans nahi aa rahi", "behosh", "गिर गई", "सीने में दर्द". Must not fire on "agar" , "garam", "girl", "tabiyat theek hai".
- `missing_questions(plan) -> list[str]`: each medicine lacking time or strength gets one plain question. A plan with no medicine asks for one.
- `note_level(note, history) -> level`: urgent kind -> urgent; health -> watch when another health note exists in the last 7 days, else info; food and sleep -> watch when notes exist on 3 different days in the last 5 including today; low_medicine -> watch; else info.
- `visible_to_child(note) -> bool`: not private, or kind in urgent, low_medicine.
- `due_items(plan, slot) -> list[PlanItem]`: medicines at that time.
`store.py`: SQLite, one JSON document per row is fine, `Store(path)`; survives restart.
`service.py`: `Service(store, brain, clock)` holds the flow, including `start_call`, `record_live_dose`, `add_note`, `raise_urgent`, `finish_call` (runs second listener, then dose_status, notes merged without duplicates, summary), `no_answer` (attempt 1 -> one new ringing call marked attempt 2 after 10 minutes, or at once for demo calls; attempt 2 -> urgent-free watch note "She did not answer two calls"), `mark_done`, `weekly`, `reset`. If the second listener fails, second stays None so nothing becomes taken. Urgent phrase in ANY caption from Amma raises one urgent note immediately and only once per call.
`main.py`: FastAPI app, `create_app(service)`, serves `web/dist` with SPA fallback, checks plan times every 20 s.

## Task B: Gemini and voice
Files: `backend/app/config.py, brain.py, voice.py, rehearsal.py`, `backend/tests/test_brain.py, test_voice.py`.
- `config.py`: `Settings` from .env; `readiness() -> tuple[bool, str]`.
- `brain.py`: `class Brain` async methods, google-genai, structured output, temperature unset, 20 s timeout: `draft_plan(text, current: Plan | None) -> Plan`; `read_strip(jpeg: bytes) -> StripRead` (not told the plan); `listen_again(wav: bytes, items: list[PlanItem]) -> SecondListen`; `to_english(text) -> str`. `RehearsalBrain` has the same methods with fixed sensible replies.
- `voice.py`: `async run_live_call(call, context: CallContext, audio_in: AsyncIterator[bytes], out: CallOutput, hooks: CallHooks)`. Protocols below. ADK `Agent` + `Runner.run_live` with tools `record_dose`, `take_note`, `show_strip_button`, `alert_family`, `end_call`.
- `rehearsal.py`: `run_rehearsal_call(...)` same signature: scripted captions on a timer, no audio, calls the same hooks.
Shared protocols live in `backend/app/voice_types.py`.

## Task C: screens
Files: everything in `web/`. Pages `/rohan`, `/amma`, `/demo` (both side by side plus demo bar), `/` goes to `/demo`.

## Task D: noisy-line bench
Files: everything in `testbench/`. Sentence list, noise maker, runner over the same WebSocket, scorer, report.

## Task E: sample week
Files: `backend/app/sample_week.json`, checked against models.

## Review focus
1. "Le lungi" must never end as taken. 2. Second listener down: dose shows unsure. 3. "Rohan ko mat batana" note never reaches /api/state. 4. Call dropped mid-sentence still finishes and saves. 5. Microphone or camera refused: plain message, call can still end.
