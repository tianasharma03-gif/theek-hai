import type { AppState, Call, Note } from "../types";

export type FeedItem =
  | { type: "call"; at: string; call: Call }
  | { type: "note"; at: string; note: Note };

/** Calls and notes merged by time, newest first. Open urgent notes live in the red card instead. */
export function buildFeed(state: AppState): FeedItem[] {
  const items: FeedItem[] = [];
  for (const call of state.calls) items.push({ type: "call", at: call.ended_at ?? call.started_at, call });
  for (const note of state.notes) {
    if (note.level === "urgent" && note.status === "open") continue;
    items.push({ type: "note", at: note.at, note });
  }
  return items.sort((a, b) => Date.parse(b.at) - Date.parse(a.at));
}

export function openUrgent(state: AppState): Note[] {
  return state.notes.filter((n) => n.level === "urgent" && n.status === "open");
}
