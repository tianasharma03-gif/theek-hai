const TZ = "Asia/Kolkata";

export function clockParts(d: Date): { h: number; m: number; ampm: string; hh: string; mm: string } {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: TZ, hour: "2-digit", minute: "2-digit", hour12: false,
  }).formatToParts(d);
  const h = Number(parts.find((p) => p.type === "hour")?.value ?? 0) % 24;
  const m = Number(parts.find((p) => p.type === "minute")?.value ?? 0);
  return { h, m, ampm: h >= 12 ? "pm" : "am", hh: String(h % 12 || 12), mm: String(m).padStart(2, "0") };
}

export function formatClock(iso: string | Date): string {
  const d = typeof iso === "string" ? new Date(iso) : iso;
  if (isNaN(d.getTime())) return "";
  const c = clockParts(d);
  return `${c.hh}:${c.mm} ${c.ampm}`;
}

export function formatHHMM(t: string | null): string {
  if (!t) return "";
  const [h, m] = t.split(":").map(Number);
  if (Number.isNaN(h)) return t;
  return `${h % 12 || 12}:${String(m ?? 0).padStart(2, "0")} ${h >= 12 ? "pm" : "am"}`;
}

export function dayKey(d: Date): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: TZ }).format(d);
}

export function formatDay(iso: string): string {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  const today = dayKey(new Date());
  if (dayKey(d) === today) return "Today";
  return new Intl.DateTimeFormat("en-IN", { timeZone: TZ, weekday: "short", day: "numeric", month: "short" }).format(d);
}

/** "Agli call" time for the idle screen, from medicine times in the plan. */
export function nextCallTime(times: string[], now: Date): string {
  const sorted = Array.from(new Set(times)).sort();
  if (!sorted.length) return "";
  const c = clockParts(now);
  const nowStr = `${String(c.h).padStart(2, "0")}:${String(c.m).padStart(2, "0")}`;
  const t = sorted.find((x) => x > nowStr) ?? sorted[0];
  const [h, m] = t.split(":").map(Number);
  return `${h % 12 || 12}:${String(m).padStart(2, "0")}`;
}
