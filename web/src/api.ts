import type { AppState, StripOutcome } from "./types";
import { mockStore } from "./mock/mockApi";

export const MOCK = typeof window !== "undefined" && new URLSearchParams(window.location.search).get("mock") === "1";

export class ApiError extends Error {}

function friendly(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  if (e instanceof Error && e.message) return e.message;
  return "Something went wrong. Please try again.";
}
export { friendly as errorText };

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, init);
  } catch {
    throw new ApiError("Could not reach the server. Please check it is running and try again.");
  }
  if (res.status === 401 && typeof window !== "undefined") window.dispatchEvent(new Event("th-access-required"));
  if (!res.ok) {
    let msg = `Something went wrong (${res.status}).`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") msg = body.detail;
      else if (Array.isArray(body?.detail)) msg = "Please check what you entered and try again.";
    } catch { /* keep default */ }
    throw new ApiError(msg);
  }
  return (await res.json()) as T;
}

const post = <T,>(path: string, body?: unknown) =>
  request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

export const api = {
  access: (): Promise<{ public: boolean; ok: boolean }> => (MOCK ? Promise.resolve({ public: false, ok: true }) : request("/api/access")),
  unlock: (code: string): Promise<{ ok: boolean }> => post("/api/access", { code }),
  getState: (): Promise<AppState> => (MOCK ? mockStore.get() : request("/api/state")),
  chat: (text: string): Promise<AppState> => (MOCK ? mockStore.chat(text) : post("/api/chat", { text })),
  confirm: (): Promise<AppState> => (MOCK ? mockStore.confirm() : post("/api/plan/confirm")),
  noteDone: (id: string): Promise<AppState> => (MOCK ? mockStore.done(id) : post(`/api/notes/${encodeURIComponent(id)}/done`)),
  demoCall: (slot?: string): Promise<unknown> => (MOCK ? mockStore.demoCall() : post("/api/demo/call", slot ? { slot } : {})),
  weekly: (): Promise<AppState> => (MOCK ? mockStore.weekly() : post("/api/demo/weekly")),
  reset: (seed: "empty" | "week"): Promise<AppState> => (MOCK ? mockStore.reset(seed) : post("/api/demo/reset", { seed })),
  noAnswer: (callId: string): Promise<AppState> => (MOCK ? mockStore.noAnswer(callId) : post(`/api/calls/${encodeURIComponent(callId)}/no_answer`)),
  strip: (callId: string, jpeg: Blob): Promise<StripOutcome> => {
    if (MOCK) return mockStore.strip();
    const fd = new FormData();
    fd.append("photo", jpeg, "strip.jpg");
    return request(`/api/calls/${encodeURIComponent(callId)}/strip`, { method: "POST", body: fd });
  },
};
