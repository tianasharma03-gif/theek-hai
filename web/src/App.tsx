import { useEffect, useState } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { StateProvider } from "./state";
import { AmmaPage, DemoPage, RohanPage } from "./pages/Pages";
import { AccessGate } from "./components/AccessGate";
import { api } from "./api";

function ToDemo() {
  const { search } = useLocation();
  return <Navigate to={{ pathname: "/demo", search }} replace />;
}

export default function App() {
  const [gate, setGate] = useState<"checking" | "locked" | "open">("checking");
  useEffect(() => {
    const lock = () => setGate("locked");
    window.addEventListener("th-access-required", lock);
    api.access().then((r) => setGate(r.public && !r.ok ? "locked" : "open")).catch(() => setGate("open"));
    return () => window.removeEventListener("th-access-required", lock);
  }, []);

  if (gate === "checking") return null;
  if (gate === "locked") return <AccessGate onOpen={() => api.access().then(() => setGate("open")).catch(() => setGate("open"))} />;
  return (
    <StateProvider>
      <Routes>
        <Route path="/" element={<ToDemo />} />
        <Route path="/rohan" element={<RohanPage />} />
        <Route path="/amma" element={<AmmaPage />} />
        <Route path="/demo" element={<DemoPage />} />
        <Route path="*" element={<ToDemo />} />
      </Routes>
    </StateProvider>
  );
}
