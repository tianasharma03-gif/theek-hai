// Sample data used only with ?mock=1. Never loaded as a fallback for real failures.
import type { AppState, Call, Note, Plan, StripOutcome, ServerMsg } from "../types";
import type { SessionHandlers, CallSessionLike } from "../audio/callSession";

const IST = "+05:30";
const iso = (daysAgo: number, hhmm: string) => {
  const d = new Date(Date.now() - daysAgo * 86400000);
  const day = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(d);
  return `${day}T${hhmm}:00${IST}`;
};

const base = (): AppState => ({
  mode: "rehearsal",
  ready: true,
  ready_message: "",
  family: { parent_name: "Mummy", child_name: "Rohan", language: "Hindi" },
  plan: null, draft: null, chat: [], calls: [], notes: [], weekly: null,
});

const samplePlan: Plan = {
  items: [
    { id: "m1", kind: "medicine", name: "Telma", strength: "40", suffix: "", purpose: "BP", time: "08:00", note: "after breakfast" },
    { id: "m2", kind: "medicine", name: "Glycomet", strength: "500", suffix: "", purpose: "sugar", time: "20:00", note: "after dinner" },
    { id: "t1", kind: "topic", name: "Her knee", strength: "", suffix: "", purpose: "", time: null, note: "ask about her knee" },
  ],
  questions: [],
};

function week(): AppState {
  const s = base();
  s.plan = samplePlan;
  const doneCall = (id: string, daysAgo: number, taken: boolean): Call => ({
    id, slot: "08:00", attempt: 1, state: "done", source: "demo",
    started_at: iso(daysAgo, "08:00"), ended_at: iso(daysAgo, "08:04"),
    doses: [{ item_id: "m1", name: "Telma 40", time: "08:00", live: taken ? "taken" : "unsure", second: taken ? "taken" : "unsure", status: taken ? "taken" : "unsure", quote: "Haan, kha li" }],
    strip: null,
    captions: [
      { id: id + "a", who: "helper", text: "Namaste Mummy, goli kha li?", english: "Hello Mummy, did you take your tablet?", at: iso(daysAgo, "08:01") },
      { id: id + "b", who: "amma", text: "Haan beta, Telma kha li.", english: "Yes son, I took Telma.", at: iso(daysAgo, "08:01") },
    ],
    summary: taken ? "She said she took Telma 40. She sounded cheerful." : "Not clear about Telma 40. Her knee hurts a little.",
  });
  s.calls = [doneCall("c1", 0, true), doneCall("c2", 1, true), doneCall("c3", 2, false)];
  s.notes = [
    { id: "n1", call_id: "c3", kind: "request", text: "She would like you to call on Sunday evening.", quote: "Sunday ko phone karna", private: false, level: "info", status: "open", told_parent: false, at: iso(0, "08:03") },
    { id: "n2", call_id: "c2", kind: "happy", text: "She made aloo paratha for the neighbour.", quote: "", private: false, level: "info", status: "open", told_parent: false, at: iso(1, "08:03") },
    { id: "n3", call_id: "c3", kind: "health", text: "Knee pain for two days.", quote: "Ghutna dard kar raha hai", private: false, level: "watch", status: "open", told_parent: false, at: iso(2, "08:03") },
  ];
  s.chat = [{ id: "h1", role: "helper", text: "Plan is running. I will call at 8:00 am and 8:00 pm.", kind: "text", at: iso(3, "10:00") }];
  return s;
}

let state: AppState = base();
const subs = new Set<() => void>();
const emit = () => subs.forEach((f) => f());
const nowIso = () => iso(0, new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit" }).format(new Date()));
let n = 100;
const id = (p: string) => `${p}${++n}`;
const clone = (): AppState => JSON.parse(JSON.stringify(state)) as AppState;
const wait = (ms = 250) => new Promise((r) => setTimeout(r, ms));

export const mockStore = {
  subscribe(f: () => void) { subs.add(f); return () => { subs.delete(f); }; },
  async get(): Promise<AppState> { return clone(); },

  async chat(text: string): Promise<AppState> {
    await wait();
    state.chat.push({ id: id("u"), role: "child", text, kind: "text", at: nowIso() });
    const askStrength = /sugar|glycomet/i.test(text) && !/\d/.test(text);
    state.draft = askStrength
      ? { items: [{ ...samplePlan.items[0] }, { id: "m9", kind: "medicine", name: "Glycomet", strength: "", suffix: "", purpose: "sugar", time: "20:00", note: "" }], questions: ["What is the strength of Glycomet? Look for a number on the strip, like 500."] }
      : { items: samplePlan.items.map((i) => ({ ...i })), questions: [] };
    state.chat.push({ id: id("h"), role: "helper", text: state.draft.questions.length ? "I have one question before I can start." : "Here is the plan I understood.", kind: "plan_draft", at: nowIso() });
    emit(); return clone();
  },
  async confirm(): Promise<AppState> {
    await wait();
    if (!state.draft || state.draft.questions.length) throw new Error("There are still questions to answer.");
    state.plan = state.draft; state.draft = null;
    state.chat.push({ id: id("h"), role: "helper", text: "Done. I will call Mummy at the times above.", kind: "text", at: nowIso() });
    emit(); return clone();
  },
  async done(noteId: string): Promise<AppState> {
    await wait(150);
    state.notes = state.notes.map((x): Note => (x.id === noteId ? { ...x, status: "done" } : x));
    emit(); return clone();
  },
  async demoCall(): Promise<AppState> {
    await wait();
    if (!state.plan) throw new Error("Please set up a plan first.");
    if (state.calls.some((c) => c.state === "ringing" || c.state === "live")) throw new Error("A call is already open.");
    state.calls.unshift({ id: id("call"), slot: "08:00", attempt: 1, state: "ringing", source: "demo", started_at: nowIso(), ended_at: null, doses: [], strip: null, captions: [], summary: "" });
    emit(); return clone();
  },
  async weekly(): Promise<AppState> {
    await wait();
    state.weekly = {
      title: "Mummy's week",
      doses_taken: 12, doses_total: 14, doses_unsure: 1,
      highlights: ["She told you about her neighbour's grandson.", "She walked in the park on four days."],
      watch: ["Knee pain on two mornings.", "She skipped lunch twice."],
      ask_her: "Ask her how the knee feels when she climbs stairs.",
    };
    emit(); return clone();
  },
  async reset(seed: "empty" | "week"): Promise<AppState> {
    await wait();
    state = seed === "week" ? week() : base();
    emit(); return clone();
  },
  async noAnswer(callId: string): Promise<AppState> {
    await wait();
    state.calls = state.calls.map((c) => (c.id === callId ? { ...c, state: "no_answer", ended_at: nowIso() } : c));
    emit(); return clone();
  },
  async strip(): Promise<StripOutcome> {
    await wait(1200);
    return { result: "matches", item_id: "m1", say: "Haan, yeh aapki abhi wali goli se milti hai.", english: "Yes, this matches the tablet due now." };
  },
  startCall(callId: string) {
    state.calls = state.calls.map((c) => (c.id === callId ? { ...c, state: "live" } : c));
    emit();
  },
  finishCall(callId: string) {
    state.calls = state.calls.map((c) =>
      c.id === callId
        ? { ...c, state: "done", ended_at: nowIso(),
            doses: [{ item_id: "m1", name: "Telma 40", time: "08:00", live: "taken", second: "taken", status: "taken", quote: "Haan, kha li" }],
            summary: "She said she took Telma 40. She sounded cheerful." }
        : c);
    emit();
  },
};

/** Scripted fake call for ?mock=1: no audio, no microphone. */
export class MockCallSession implements CallSessionLike {
  private timers: number[] = [];
  private closed = false;
  constructor(private callId: string, private h: SessionHandlers) {
    mockStore.startCall(callId);
    const send = (ms: number, m: ServerMsg) => this.timers.push(window.setTimeout(() => { if (!this.closed) this.h.onMessage(m); }, ms));
    send(500, { type: "caption", id: "a1", who: "helper", text: "Namaste Mummy, main Theek Hai se bol rahi hoon.", final: true });
    send(600, { type: "english", id: "a1", text: "Hello Mummy, I am calling from Theek Hai." });
    send(2500, { type: "caption", id: "a2", who: "helper", text: "Aapne subah ki goli li?", final: true });
    send(2600, { type: "english", id: "a2", text: "Did you take your morning tablet?" });
    send(4200, { type: "caption", id: "b1", who: "amma", text: "Haan beta, abhi", final: false });
    send(5000, { type: "caption", id: "b1", who: "amma", text: "Haan beta, abhi kha li.", final: true });
    send(5100, { type: "english", id: "b1", text: "Yes son, I just took it." });
    send(6500, { type: "show_strip" });
  }
  end() { this.h.onMessage({ type: "ended" }); }
  close() {
    if (this.closed) return;
    this.closed = true;
    this.timers.forEach(clearTimeout);
    mockStore.finishCall(this.callId);
  }
}
