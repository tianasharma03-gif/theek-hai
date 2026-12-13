import type { AppState, Call, Dose, DoseStatus } from "../types";
import { dayKey, formatClock, formatHHMM } from "./time";

/** Plain words for a dose status. "taken" is never shown as fact. */
export function statusPhrase(s: DoseStatus): string {
  switch (s) {
    case "taken": return "She said she took it";
    case "missed": return "Missed";
    case "later": return "She said she will take it later";
    case "unsure": return "Not sure. Please check with her.";
    default: return "Checking...";
  }
}

export type Tone = "good" | "warn" | "bad" | "wait";
export function statusTone(s: DoseStatus): Tone {
  return s === "taken" ? "good" : s === "missed" ? "bad" : s === "checking" ? "wait" : "warn";
}

export function doseLine(d: Dose, at?: string | null): string {
  const when = at ? `, ${formatClock(at)}` : "";
  switch (d.status) {
    case "taken": return `She said she took ${d.name}${when}`;
    case "missed": return `Missed ${d.name}`;
    case "later": return `She said she will take ${d.name} later`;
    case "unsure": return `Not sure about ${d.name}. Please check with her.`;
    default: return "Checking...";
  }
}

export interface StatusLine { text: string; tone: Tone }

/** Today's status lines for the top of Rohan's screen. */
export function todayStatus(state: AppState, now: Date = new Date()): StatusLine[] {
  const today = dayKey(now);
  const calls: Call[] = state.calls.filter((c) => dayKey(new Date(c.started_at)) === today);
  if (!state.plan && !state.draft && calls.length === 0) {
    return [{ text: "No plan yet. Tell me about her medicines below.", tone: "wait" }];
  }
  if (calls.length === 0) return [{ text: "No call yet today", tone: "wait" }];
  const lines: StatusLine[] = [];
  const seen = new Set<string>();
  for (const c of calls) {
    if (seen.has(c.slot)) continue; // newest call for a time replaces earlier ones
    seen.add(c.slot);
    if (c.state === "ringing") {
      lines.push({ text: "Calling Mummy now", tone: "wait" });
    } else if (c.state === "live") {
      lines.push({ text: "On the call with Mummy", tone: "wait" });
    } else if (c.state === "checking") {
      lines.push({ text: "Checking what she said...", tone: "wait" });
    } else if (c.state === "no_answer") {
      lines.push({ text: `She did not pick up the ${formatHHMM(c.slot)} call`, tone: "warn" });
    } else {
      for (const d of c.doses) {
        lines.push({ text: doseLine(d, c.ended_at ?? c.started_at), tone: statusTone(d.status) });
      }
    }
  }
  return lines.length ? lines : [{ text: "Checking...", tone: "wait" }];
}
