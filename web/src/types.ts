// Mirrors backend/app/models.py. Keep in step with that file.
export type ItemKind = "medicine" | "meal" | "activity" | "topic";
export type Heard = "taken" | "missed" | "later" | "unsure";
export type DoseStatus = "checking" | "taken" | "missed" | "later" | "unsure";
export type StripResult = "matches" | "different" | "not_sure";
export type NoteKind =
  | "request" | "happy" | "feeling" | "food" | "sleep" | "health" | "low_medicine" | "plan" | "urgent";
export type CallState = "ringing" | "live" | "checking" | "done" | "no_answer";

export interface PlanItem {
  id: string;
  kind: ItemKind;
  name: string;
  strength: string;
  suffix: string;
  purpose: string;
  time: string | null;
  note: string;
}
export interface Plan { items: PlanItem[]; questions: string[] }
export interface StripOutcome {
  result: StripResult;
  item_id: string | null;
  say: string;
  english: string;
}
export interface Dose {
  item_id: string;
  name: string;
  time: string | null;
  live: Heard | null;
  second: Heard | null;
  status: DoseStatus;
  quote: string;
}
export interface Note {
  id: string;
  call_id: string | null;
  kind: NoteKind;
  text: string;
  quote: string;
  private: boolean;
  level: "info" | "watch" | "urgent";
  status: "open" | "done";
  told_parent: boolean;
  at: string;
}
export interface Caption {
  id: string;
  who: "amma" | "helper";
  text: string;
  english: string;
  at: string;
}
export interface Call {
  id: string;
  slot: string;
  attempt: number;
  state: CallState;
  source: "schedule" | "demo" | "test";
  started_at: string;
  ended_at: string | null;
  doses: Dose[];
  strip: StripOutcome | null;
  captions: Caption[];
  summary: string;
}
export interface ChatMessage {
  id: string;
  role: "child" | "helper";
  text: string;
  kind: "text" | "plan_draft";
  at: string;
}
export interface Weekly {
  title: string;
  doses_taken: number;
  doses_total: number;
  doses_unsure: number;
  highlights: string[];
  watch: string[];
  ask_her: string;
}
export interface Family { parent_name: string; child_name: string; language: string }
export interface AppState {
  mode: "live" | "rehearsal";
  ready: boolean;
  ready_message: string;
  family: Family;
  plan: Plan | null;
  draft: Plan | null;
  chat: ChatMessage[];
  calls: Call[];
  notes: Note[];
  weekly: Weekly | null;
}

// WebSocket server messages
export type ServerMsg =
  | { type: "caption"; id: string; who: "amma" | "helper"; text: string; final: boolean }
  | { type: "english"; id: string; text: string }
  | { type: "interrupted" }
  | { type: "show_strip" }
  | { type: "strip_result"; outcome: StripOutcome }
  | { type: "urgent"; text: string }
  | { type: "ended" }
  | { type: "error"; message: string };
