import { describe, expect, it } from "vitest";
import { Resampler, floatToPcm16 } from "../audio/resample";
import { captionReducer, emptyCaptions } from "../lib/captions";
import { doseLine, statusPhrase, todayStatus } from "../lib/status";
import { fitSize } from "../lib/image";
import type { AppState } from "../types";

function sine(rate: number, seconds: number, hz = 440) {
  const n = Math.round(rate * seconds);
  return Float32Array.from({ length: n }, (_, i) => 0.5 * Math.sin((2 * Math.PI * hz * i) / rate));
}

describe("Resampler", () => {
  it("turns 48 kHz into 16 kHz chunks of about 100 ms", () => {
    const rs = new Resampler(48000);
    const chunks = rs.push(sine(48000, 1));
    expect(chunks.length).toBe(10);
    expect(chunks.every((c) => c.length === 1600)).toBe(true);
  });
  it("handles 44.1 kHz and keeps state across blocks", () => {
    const rs = new Resampler(44100);
    const data = sine(44100, 1);
    let total = 0;
    for (let i = 0; i < data.length; i += 128) total += rs.push(data.subarray(i, i + 128)).reduce((a, c) => a + c.length, 0);
    expect(total).toBe(16000 - (16000 % 1600));
  });
  it("keeps the level of a tone and clamps to PCM16", () => {
    const out = new Resampler(48000).push(sine(48000, 0.5)).flatMap((c) => Array.from(c));
    const peak = Math.max(...out.map(Math.abs));
    expect(peak).toBeGreaterThan(0.4 * 32767);
    expect(peak).toBeLessThan(0.6 * 32767);
    expect(Array.from(floatToPcm16([2, -2]))).toEqual([32767, -32768]);
  });
});

describe("captionReducer", () => {
  it("same id replaces text", () => {
    let s = captionReducer(emptyCaptions, { type: "caption", id: "1", who: "amma", text: "Haan", final: false });
    s = captionReducer(s, { type: "caption", id: "1", who: "amma", text: "Haan, kha li", final: true });
    expect(s.list).toHaveLength(1);
    expect(s.list[0].text).toBe("Haan, kha li");
    expect(s.list[0].final).toBe(true);
  });
  it("attaches english, even when it arrives first", () => {
    let s = captionReducer(emptyCaptions, { type: "english", id: "2", text: "Yes" });
    s = captionReducer(s, { type: "caption", id: "2", who: "helper", text: "Ji", final: true });
    expect(s.list[0].english).toBe("Yes");
  });
});

describe("status wording", () => {
  it("renders taken as she said she took it", () => {
    expect(statusPhrase("taken")).toBe("She said she took it");
    const line = doseLine({ item_id: "a", name: "Telma 40", time: "08:00", live: "taken", second: "taken", status: "taken", quote: "" }, "2026-01-05T08:04:00+05:30");
    expect(line).toBe("She said she took Telma 40, 8:04 am");
    expect(line).not.toMatch(/^Taken|\btaken\b/);
  });
  it("uses plain words for the other states", () => {
    expect(statusPhrase("unsure")).toMatch(/Not sure/);
    expect(statusPhrase("missed")).toBe("Missed");
    expect(statusPhrase("later")).toBe("She said she will take it later");
    expect(statusPhrase("checking")).toBe("Checking...");
  });
  it("today status says she is on the call while it is open", () => {
    const now = new Date("2026-01-05T08:02:00+05:30");
    const s = { plan: { items: [], questions: [] }, draft: null, notes: [], chat: [], weekly: null,
      calls: [{ id: "c", state: "live", started_at: "2026-01-05T08:00:00+05:30", ended_at: null, doses: [], slot: "08:00" }] } as unknown as AppState;
    expect(todayStatus(s, now)[0].text).toBe("On the call with Mummy");
  });
});

describe("fitSize", () => {
  it("limits the long side to 1600", () => {
    expect(fitSize(4000, 3000)).toEqual({ w: 1600, h: 1200 });
    expect(fitSize(800, 600)).toEqual({ w: 800, h: 600 });
  });
});
