import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import type { ServerMsg, StripOutcome } from "../types";
import { api, errorText, MOCK } from "../api";
import { useAppState } from "../state";
import { CallSession, type CallSessionLike } from "../audio/callSession";
import { MockCallSession } from "../mock/mockApi";
import { captionReducer, emptyCaptions } from "../lib/captions";
import { clockParts, nextCallTime } from "../lib/time";
import { StripCheck } from "./StripCheck";

function useNow(ms = 1000) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => { const t = window.setInterval(() => setNow(new Date()), ms); return () => window.clearInterval(t); }, [ms]);
  return now;
}

const mmss = (s: number) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;

function UrgentCalm({ onClose }: { onClose?: () => void }) {
  return (
    <div className="calm" role="alert">
      <p>Rohan ko bata diya hai. Zaroorat ho to 112 par call kijiye.</p>
      <a className="big-btn big-calm" href="tel:112">112 par call kijiye</a>
      {onClose && <button className="big-btn big-neutral" onClick={onClose}>Theek hai</button>}
    </div>
  );
}

export function AmmaPanel() {
  const { state } = useAppState();
  const now = useNow();
  const [callId, setCallId] = useState<string | null>(null);
  const [captions, dispatch] = useReducer(captionReducer, emptyCaptions);
  const [seconds, setSeconds] = useState(0);
  const [stripOffered, setStripOffered] = useState(false);
  const [stripOpen, setStripOpen] = useState(false);
  const [socketOutcome, setSocketOutcome] = useState<StripOutcome | null>(null);
  const [urgent, setUrgent] = useState("");
  const [notice, setNotice] = useState("");
  const [micMsg, setMicMsg] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const session = useRef<CallSessionLike | null>(null);
  const noticeTimer = useRef<number | undefined>(undefined);

  const ringing = state?.calls.find((c) => c.state === "ringing") ?? null;
  const inCall = callId !== null;

  const endLocal = useCallback((message?: string) => {
    session.current?.close();
    session.current = null;
    setCallId(null);
    setStripOpen(false);
    setStripOffered(false);
    setMicMsg(false);
    if (message) {
      setNotice(message);
      window.clearTimeout(noticeTimer.current);
      noticeTimer.current = window.setTimeout(() => setNotice(""), 8000);
    }
  }, []);

  // Free the microphone, socket and audio on unmount.
  useEffect(() => () => { session.current?.close(); session.current = null; window.clearTimeout(noticeTimer.current); }, []);

  useEffect(() => {
    if (!inCall) return;
    setSeconds(0);
    const t = window.setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => window.clearInterval(t);
  }, [inCall]);

  const onMessage = useCallback((m: ServerMsg) => {
    switch (m.type) {
      case "caption": dispatch({ type: "caption", id: m.id, who: m.who, text: m.text, final: m.final }); break;
      case "english": dispatch({ type: "english", id: m.id, text: m.text }); break;
      case "show_strip": setStripOffered(true); break;
      case "strip_result": setSocketOutcome(m.outcome); break;
      case "urgent": setUrgent(m.text || "urgent"); break;
      case "error": setErr(m.message); break;
      case "ended": endLocal(); break;
      default: break;
    }
  }, [endLocal]);

  const answer = () => {
    if (!ringing || session.current) return;
    dispatch({ type: "clear" });
    setUrgent(""); setNotice(""); setErr(""); setSocketOutcome(null);
    const handlers = {
      onMessage,
      onDropped: () => endLocal("Call kat gayi"),
      onMicProblem: () => setMicMsg(true),
    };
    // Created directly inside the tap so the browser lets audio start.
    session.current = MOCK ? new MockCallSession(ringing.id, handlers) : new CallSession(ringing.id, handlers);
    setCallId(ringing.id);
  };

  const notNow = async () => {
    if (!ringing) return;
    setBusy(true); setErr("");
    try { await api.noAnswer(ringing.id); } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };

  const hangUp = () => { session.current?.end(); };

  const closeStrip = useCallback(() => { setStripOpen(false); setStripOffered(false); setSocketOutcome(null); }, []);

  const times = useMemo(
    () => (state?.plan?.items ?? []).filter((i) => i.kind === "medicine" && i.time).map((i) => i.time as string),
    [state?.plan],
  );
  const c = clockParts(now);

  // In call
  if (inCall) {
    const shown = captions.list.slice(-3);
    return (
      <div className="amma amma-call">
        <header className="call-head">
          <div><p className="call-name">Theek Hai?</p><p className="call-sub">Call chal rahi hai</p></div>
          <p className="timer" aria-label="Call ka samay">{mmss(seconds)}</p>
        </header>
        {urgent && <UrgentCalm />}
        {micMsg && (
          <p className="mic-msg" role="alert">
            Microphone band hai. Browser mein allow kijiye.
            <small>The microphone is blocked. Allow it in the browser.</small>
          </p>
        )}
        {err && <p className="err-big" role="alert">{err}</p>}
        <div className="live-captions" role="log" aria-live="polite" aria-label="Baatcheet">
          {shown.length === 0 && <p className="cap-wait">Ruk jaiye, call jud rahi hai...</p>}
          {shown.map((cap, i) => (
            <div key={cap.id} className={`cap ${cap.who} ${i === shown.length - 1 ? "latest" : ""}`}>
              <p className="cap-text">{cap.text}</p>
              {cap.english && <p className="cap-en">{cap.english}</p>}
            </div>
          ))}
        </div>
        <div className="call-actions">
          {stripOffered && !stripOpen && (
            <button className="big-btn big-marigold" onClick={() => setStripOpen(true)}>Strip dikhaiye</button>
          )}
          <button className="big-btn big-red" onClick={hangUp}>Call khatam</button>
        </div>
        {stripOpen && callId && (
          <div className="strip-overlay" role="dialog" aria-modal="true" aria-label="Strip ki photo">
            <StripCheck callId={callId} socketOutcome={socketOutcome} onClose={closeStrip} />
          </div>
        )}
      </div>
    );
  }

  // Ringing
  if (ringing) {
    return (
      <div className="amma amma-ring">
        <div className="ring-top">
          <div className="ring-pulse" aria-hidden="true" />
          <p className="ring-title">Theek Hai?</p>
          <p className="ring-sub">aapka haal poochne ke liye</p>
        </div>
        {err && <p className="err-big" role="alert">{err}</p>}
        <div className="ring-actions">
          <button className="big-btn big-green giant-btn" onClick={answer}>Uthaiye</button>
          <button className="big-btn big-red small-red" disabled={busy} onClick={notNow}>Abhi nahi</button>
        </div>
      </div>
    );
  }

  // Idle
  return (
    <div className="amma amma-idle">
      <div className="clock" aria-label="Samay">
        <span className="clock-time">{c.hh}:{c.mm}</span>
        <span className="clock-ampm">{c.ampm}</span>
      </div>
      {times.length > 0 && <p className="next-call">Agli call {nextCallTime(times, now)} baje</p>}
      {notice && <p className="notice" role="alert">{notice}</p>}
      {urgent && <UrgentCalm onClose={() => setUrgent("")} />}
      {err && <p className="err-big" role="alert">{err}</p>}
    </div>
  );
}
