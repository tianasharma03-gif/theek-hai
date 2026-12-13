import { api } from "../api";
import { useAction } from "../state";
import { Banners, ErrorLine } from "../components/Banners";
import { RohanPanel } from "../components/Rohan";
import { AmmaPanel } from "../components/Amma";

export function RohanPage() {
  return (
    <div className="page page-rohan">
      <Banners />
      <main className="page-main"><RohanPanel /></main>
    </div>
  );
}

export function AmmaPage() {
  return (
    <div className="page page-amma">
      <Banners />
      <main className="page-main"><AmmaPanel /></main>
    </div>
  );
}

function DemoBar() {
  const { run, busy, error } = useAction();
  return (
    <section className="demo-bar" aria-label="Demo controls">
      <span className="demo-label">Demo controls</span>
      <div className="demo-buttons">
        <button disabled={busy} onClick={() => run(() => api.demoCall())}>Run 8 am call now</button>
        <button disabled={busy} onClick={() => run(() => api.weekly())}>Preview Sunday summary</button>
        <button disabled={busy} onClick={() => run(() => api.reset("empty"))}>Reset: empty</button>
        <button disabled={busy} onClick={() => run(() => api.reset("week"))}>Reset: sample week</button>
      </div>
      <ErrorLine text={error} />
    </section>
  );
}

export function DemoPage() {
  return (
    <div className="page page-demo">
      <Banners />
      <DemoBar />
      <div className="frames">
        <section className="frame-wrap" aria-label="Rohan's phone">
          <h2 className="frame-title">Rohan, Bengaluru</h2>
          <div className="phone"><div className="phone-screen"><RohanPanel /></div></div>
        </section>
        <section className="frame-wrap" aria-label="Mummy's phone">
          <h2 className="frame-title">Mummy, Lucknow</h2>
          <div className="phone"><div className="phone-screen amma-screen"><AmmaPanel /></div></div>
        </section>
      </div>
    </div>
  );
}
