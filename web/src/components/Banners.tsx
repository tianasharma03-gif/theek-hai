import { useAppState } from "../state";
import { MOCK } from "../api";

export function Banners() {
  const { state, error } = useAppState();
  return (
    <div className="banners">
      {MOCK && <div className="badge badge-sample">Sample data</div>}
      {state?.mode === "rehearsal" && <div className="badge badge-rehearsal">Rehearsal: scripted, not AI</div>}
      {state && !state.ready && (
        <div className="banner banner-warn" role="alert">
          {state.ready_message || "The helper is not ready yet."}
        </div>
      )}
      {error && <div className="banner banner-error" role="alert">{error}</div>}
    </div>
  );
}

export function ErrorLine({ text }: { text: string }) {
  return text ? <p className="err" role="alert">{text}</p> : null;
}
