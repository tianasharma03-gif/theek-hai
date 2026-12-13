import { useState, type FormEvent } from "react";
import { api, errorText } from "../api";
import "./AccessGate.css";

export function AccessGate({ onOpen }: { onOpen: () => void }) {
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!code.trim() || busy) return;
    setBusy(true);
    setError("");
    try {
      await api.unlock(code.trim());
      onOpen();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="gate">
      <form className="gate-card" onSubmit={submit}>
        <p className="eyebrow">Theek Hai?</p>
        <h1>Enter the access code</h1>
        <p className="muted">This demo uses paid voice calls, so it needs the code you were given.</p>
        <label className="sr-only" htmlFor="gate-code">Access code</label>
        <input id="gate-code" type="password" autoComplete="off" value={code} onChange={(e) => setCode(e.target.value)} />
        {error && <p className="err" role="alert">{error}</p>}
        <button className="btn btn-primary" type="submit" disabled={busy || !code.trim()}>Open the demo</button>
      </form>
    </div>
  );
}
