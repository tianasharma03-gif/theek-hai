import { useEffect, useRef, useState } from "react";
import type { AppState, Call, Note, Plan, Weekly } from "../types";
import { api } from "../api";
import { useAction, useAppState } from "../state";
import { buildFeed, openUrgent } from "../lib/feed";
import { todayStatus } from "../lib/status";
import { formatClock, formatDay, formatHHMM } from "../lib/time";
import { ErrorLine } from "./Banners";

function itemLabel(i: Plan["items"][number]) {
  const n = [i.name, i.strength, i.suffix].filter(Boolean).join(" ");
  return i.purpose ? `${n} (${i.purpose})` : n;
}

function DraftCard({ draft }: { draft: Plan }) {
  const { run, busy, error } = useAction();
  const items = draft.items.slice().sort((a, b) => (a.time ?? "99:99").localeCompare(b.time ?? "99:99"));
  return (
    <section className="card draft" aria-label="Plan draft">
      <h3>Plan draft</h3>
      <ul className="plan-list">
        {items.map((i, k) => (
          <li key={i.id || k}>
            <span className="plan-time">{i.time ? formatHHMM(i.time) : "Any time"}</span>
            <span className="plan-name">{itemLabel(i)}{i.note ? <small> {i.note}</small> : null}</span>
          </li>
        ))}
      </ul>
      {draft.questions.length > 0 && (
        <div className="questions">
          <p className="q-title">Before I can start:</p>
          {draft.questions.map((q, k) => <p key={k}>{q}</p>)}
          <p className="hint">Type the answer below.</p>
        </div>
      )}
      {draft.questions.length === 0 && (
        <button className="btn btn-primary" disabled={busy} onClick={() => run(() => api.confirm())}>
          {busy ? "Starting..." : "Yes, start"}
        </button>
      )}
      <ErrorLine text={error} />
    </section>
  );
}

function UrgentCard({ note }: { note: Note }) {
  const { run, busy, error } = useAction();
  return (
    <section className="urgent" role="alert" aria-label="Urgent alert">
      <h2>Please check on Mummy now</h2>
      <p className="urgent-text">{note.text}</p>
      {note.quote && <p className="urgent-quote">Her words: {note.quote}</p>}
      <div className="urgent-actions">
        <button className="btn btn-call" disabled aria-disabled="true">Call Mummy</button>
        <span className="urgent-hint">Demo: no number set</span>
      </div>
      <button className="btn btn-ghost-light" disabled={busy} onClick={() => run(() => api.noteDone(note.id))}>
        {busy ? "Saving..." : "I have seen this"}
      </button>
      <ErrorLine text={error} />
    </section>
  );
}

function WeeklyCard({ w }: { w: Weekly }) {
  return (
    <section className="card weekly" aria-label="Weekly summary">
      <h3>{w.title}</h3>
      <p className="big-line">She said she took {w.doses_taken} of {w.doses_total}</p>
      {w.doses_unsure > 0 && <p className="muted">Not sure about {w.doses_unsure}</p>}
      {w.highlights.length > 0 && (<><h4>Good moments</h4><ul>{w.highlights.map((h, k) => <li key={k}>{h}</li>)}</ul></>)}
      {w.watch.length > 0 && (<><h4>Things to watch</h4><ul>{w.watch.map((h, k) => <li key={k}>{h}</li>)}</ul></>)}
      {w.ask_her && (<><h4>One thing to ask her</h4><p>{w.ask_her}</p></>)}
    </section>
  );
}

function CallItem({ call }: { call: Call }) {
  const [open, setOpen] = useState(false);
  const active = call.state === "ringing" || call.state === "live" || call.state === "checking";
  const title = active ? "Calling Mummy now" : call.state === "no_answer" ? `No answer at ${call.slot}` : `${call.slot} call`;
  const hasCaps = call.captions.length > 0;
  return (
    <li className="feed-item feed-call">
      <div className="feed-head">
        <strong>{title}</strong>
        <time>{formatDay(call.started_at)} {formatClock(call.ended_at ?? call.started_at)}</time>
      </div>
      {call.summary && <p>{call.summary}</p>}
      {call.strip && <p className="muted">Strip check: {call.strip.english}</p>}
      {hasCaps && (
        <>
          <button className="link" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? "Hide what was said" : "Show what was said"}
          </button>
          {open && (
            <ol className="captions-log">
              {call.captions.map((c) => (
                <li key={c.id} className={c.who}>
                  <span className="who">{c.who === "amma" ? "Mummy" : "Helper"}</span> {c.text}
                  {c.english && <small>{c.english}</small>}
                </li>
              ))}
            </ol>
          )}
        </>
      )}
    </li>
  );
}

function NoteItem({ note }: { note: Note }) {
  const { run, busy, error } = useAction();
  const isTodo = note.kind === "request";
  const cls = note.kind === "happy" ? "feed-happy" : note.level === "watch" || note.level === "urgent" ? "feed-alert" : "feed-note";
  const tag = isTodo ? "To do" : note.kind === "happy" ? "Happy moment" : note.level !== "info" ? "Worth a look" : "Note";
  return (
    <li className={`feed-item ${cls}`}>
      <div className="feed-head">
        <strong>{tag}</strong>
        <time>{formatDay(note.at)} {formatClock(note.at)}</time>
      </div>
      <p>{note.text}</p>
      {note.quote && <p className="quote">She said: {note.quote}</p>}
      {isTodo && note.status === "open" && (
        <button className="btn btn-small" disabled={busy} onClick={() => run(() => api.noteDone(note.id))}>
          {busy ? "Saving..." : "Done"}
        </button>
      )}
      {isTodo && note.status === "done" && <p className="muted">Done</p>}
      <ErrorLine text={error} />
    </li>
  );
}

const DEMO_MESSAGE =
  "Telma 40 at 8 am after breakfast, Glycomet 500 SR at 9 pm after dinner. " +
  "Ask what she cooked for lunch, if she went for her evening walk and who she met, " +
  "and if she is really feeling fine, because she hides her knee pain. " +
  "Tell her I have booked my tickets and I am coming home on the 24th.";

const IDEAS: [label: string, line: string][] = [
  ["Is she eating well?", "Ask what she cooked or ate today."],
  ["Did she go for her walk?", "Ask if she went for her evening walk and who she met."],
  ["Is she really fine?", "Ask how she is feeling. She always says all is well."],
  ["Is she hiding a pain?", "Ask gently if any pain is bothering her."],
  ["Is she sleeping well?", "Ask if she slept well."],
  ["Is she feeling lonely?", "Ask who she talked to and what is new with her friends."],
  ["Any strange calls?", "Ask if anyone called her for an OTP or money."],
  ["Does she need anything?", "Ask if she needs anything for the house."],
  ["Share my news", "Tell her "],
];

function Ideas({ onPick, onDemo }: { onPick: (line: string) => void; onDemo: () => void }) {
  return (
    <div className="ideas">
      <p className="ideas-title">What's on your mind about Mummy?</p>
      <ul className="idea-list">
        {IDEAS.map(([label, line]) => (
          <li key={label}><button type="button" className="idea" onClick={() => onPick(line)}>{label}</button></li>
        ))}
      </ul>
      <button type="button" className="idea-demo" onClick={onDemo}>Fill in an example</button>
    </div>
  );
}

function Chat({ state }: { state: AppState }) {
  const { run, busy, error } = useAction();
  const [text, setText] = useState("");
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => { endRef.current?.scrollIntoView?.({ block: "nearest" }); }, [state.chat.length, state.draft]);

  const boxRef = useRef<HTMLTextAreaElement>(null);
  const fill = (next: string) => { setText(next); boxRef.current?.focus(); };
  const pick = (line: string) => {
    if (text.includes(line.trim())) return;
    fill(text.trim() ? `${text.trim()} ${line}` : line);
  };
  const ideas = <Ideas onPick={pick} onDemo={() => fill(DEMO_MESSAGE)} />;

  const send = async () => {
    const t = text.trim();
    if (!t) return;
    const r = await run(() => api.chat(t));
    if (r) setText("");
  };
  return (
    <section className="chat" aria-label="Chat with the helper">
      <div className="chat-log" aria-live="polite">
        {state.chat.length === 0 && !state.draft && (
          <p className="chat-empty">Tell me her medicines and times, and anything you would like to know. I will chat with her like family, a little each call, and tell you what she shares.</p>
        )}
        {state.chat.map((m) => (
          <div key={m.id} className={`bubble ${m.role}`}>{m.text}</div>
        ))}
        {state.draft && <DraftCard draft={state.draft} />}
        <div ref={endRef} />
      </div>
      {state.chat.length === 0 && !state.draft
        ? ideas
        : <details className="ideas-more"><summary>Ideas to ask about</summary>{ideas}</details>}
      <form className="chat-form" onSubmit={(e) => { e.preventDefault(); void send(); }}>
        <label htmlFor="chat-text" className="sr-only">Write to the helper</label>
        <textarea
          id="chat-text" ref={boxRef} rows={text.length > 70 ? 6 : 2} value={text} disabled={busy}
          placeholder="Write in your own words"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void send(); } }}
        />
        <button className="btn btn-primary" type="submit" disabled={busy || !text.trim()}>{busy ? "Sending..." : "Send"}</button>
      </form>
      <ErrorLine text={error} />
    </section>
  );
}

export function RohanPanel() {
  const { state } = useAppState();
  if (!state) return <div className="panel-loading" aria-live="polite">Loading...</div>;
  const urgent = openUrgent(state);
  const feed = buildFeed(state);
  const status = todayStatus(state);
  return (
    <div className="rohan">
      {urgent.map((n) => <UrgentCard key={n.id} note={n} />)}
      <header className="rohan-head">
        <p className="eyebrow">Today</p>
        <ul className="status-lines" aria-live="polite">
          {status.map((s, k) => (
            <li key={k} className={`tone-${s.tone}`}><span className="dot" aria-hidden="true" />{s.text}</li>
          ))}
        </ul>
      </header>
      <Chat state={state} />
      {state.weekly && <WeeklyCard w={state.weekly} />}
      {feed.length > 0 && (
        <section aria-label="Updates">
          <h3 className="feed-title">Updates</h3>
          <ul className="feed">
            {feed.map((f) => f.type === "call" ? <CallItem key={"c" + f.call.id} call={f.call} /> : <NoteItem key={"n" + f.note.id} note={f.note} />)}
          </ul>
        </section>
      )}
    </div>
  );
}
