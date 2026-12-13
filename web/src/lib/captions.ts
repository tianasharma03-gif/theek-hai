export interface LiveCaption {
  id: string;
  who: "amma" | "helper";
  text: string;
  final: boolean;
  english: string;
}
export interface CaptionState {
  list: LiveCaption[];
  pendingEnglish: Record<string, string>;
}
export type CaptionAction =
  | { type: "caption"; id: string; who: "amma" | "helper"; text: string; final: boolean }
  | { type: "english"; id: string; text: string }
  | { type: "clear" };

export const emptyCaptions: CaptionState = { list: [], pendingEnglish: {} };

/** Same id replaces the text in place; a new id is appended. */
export function captionReducer(s: CaptionState, a: CaptionAction): CaptionState {
  if (a.type === "clear") return emptyCaptions;
  if (a.type === "english") {
    if (s.list.some((c) => c.id === a.id)) {
      return { ...s, list: s.list.map((c) => (c.id === a.id ? { ...c, english: a.text } : c)) };
    }
    return { ...s, pendingEnglish: { ...s.pendingEnglish, [a.id]: a.text } };
  }
  const idx = s.list.findIndex((c) => c.id === a.id);
  if (idx >= 0) {
    const list = s.list.slice();
    list[idx] = { ...list[idx], text: a.text, final: a.final, who: a.who };
    return { ...s, list };
  }
  const { [a.id]: pending, ...rest } = s.pendingEnglish;
  return {
    list: [...s.list, { id: a.id, who: a.who, text: a.text, final: a.final, english: pending ?? "" }],
    pendingEnglish: rest,
  };
}
