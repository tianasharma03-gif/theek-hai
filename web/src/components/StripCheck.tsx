import { useEffect, useRef, useState } from "react";
import type { StripOutcome } from "../types";
import { api, errorText } from "../api";
import { fileToJpeg, toJpeg } from "../lib/image";

const LOOK = {
  matches: { cls: "ok", icon: "✓", word: "Milti hai" },
  different: { cls: "warn", icon: "\u25B2", word: "Alag lag rahi hai" },
  not_sure: { cls: "grey", icon: "?", word: "Pakka nahi" },
} as const;

interface Props {
  callId: string;
  /** Outcome that arrived over the call socket, if any. */
  socketOutcome: StripOutcome | null;
  onClose: () => void;
}

/** Opens the camera only because this component was mounted by her tap on "Strip dikhaiye". */
export function StripCheck({ callId, socketOutcome, onClose }: Props) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const [cam, setCam] = useState<"starting" | "on" | "off">("starting");
  const [phase, setPhase] = useState<"shoot" | "checking" | "result">("shoot");
  const [outcome, setOutcome] = useState<StripOutcome | null>(null);
  const [err, setErr] = useState("");

  const stopCam = () => {
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
  };

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        if (!navigator.mediaDevices?.getUserMedia) throw new Error("no camera");
        const s = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: "environment" }, width: { ideal: 1920 } },
          audio: false,
        });
        if (cancelled) { s.getTracks().forEach((t) => t.stop()); return; }
        streamRef.current = s;
        if (videoRef.current) { videoRef.current.srcObject = s; void videoRef.current.play().catch(() => {}); }
        setCam("on");
      } catch {
        if (!cancelled) setCam("off");
      }
    })();
    return () => { cancelled = true; stopCam(); };
  }, []);

  useEffect(() => { if (socketOutcome && phase === "checking") { setOutcome(socketOutcome); setPhase("result"); stopCam(); } }, [socketOutcome, phase]);

  // Go back to the call a little after the answer is shown.
  useEffect(() => {
    if (phase !== "result") return;
    const t = window.setTimeout(onClose, 12000);
    return () => window.clearTimeout(t);
  }, [phase, onClose]);

  const send = async (make: () => Promise<Blob>) => {
    setErr("");
    setPhase("checking");
    try {
      const blob = await make();
      stopCam();
      const o = await api.strip(callId, blob);
      setOutcome(o);
      setPhase("result");
    } catch (e) {
      setErr(errorText(e) + " Dobara koshish kijiye.");
      setPhase("shoot");
    }
  };

  const takePhoto = () => {
    const v = videoRef.current;
    if (!v || !v.videoWidth) { setErr("Camera abhi tayyar nahi hai. Thoda ruk kar dobara dabaiye."); return; }
    void send(() => toJpeg(v, v.videoWidth, v.videoHeight));
  };
  const pickFile = (f: File | undefined) => { if (f) void send(() => fileToJpeg(f)); };

  if (phase === "checking") {
    return (
      <div className="strip strip-wait" role="status">
        <p className="giant">Dekh rahe hain...</p>
        <p className="small-en">Checking the photo</p>
      </div>
    );
  }
  if (phase === "result" && outcome) {
    const look = LOOK[outcome.result];
    return (
      <div className={`strip strip-result ${look.cls}`} role="status" aria-live="assertive">
        <div className="result-badge"><span className="result-icon" aria-hidden="true">{look.icon}</span> {look.word}</div>
        <p className="giant">{outcome.say}</p>
        <p className="small-en">{outcome.english}</p>
        <button className="big-btn big-neutral" onClick={onClose}>Call par wapas</button>
      </div>
    );
  }
  return (
    <div className="strip">
      <div className="viewfinder">
        <video ref={videoRef} playsInline muted aria-label="Camera" />
        {cam === "on" && <div className="frame-guide" aria-hidden="true" />}
        {cam === "starting" && <p className="vf-msg">Camera khul raha hai...</p>}
        {cam === "off" && (
          <p className="vf-msg">Camera nahi khul paya. Neeche se photo chuniye.<br /><small>The camera could not open. Please pick a photo instead.</small></p>
        )}
      </div>
      <p className="hint-big">Strip ko is dabbe ke andar rakhiye</p>
      {err && <p className="err-big" role="alert">{err}</p>}
      {cam === "on" && <button className="big-btn big-green" onClick={takePhoto}>Photo lijiye</button>}
      <label className={`big-btn ${cam === "on" ? "big-neutral" : "big-green"} file-btn`}>
        Photo chuniye
        <input type="file" accept="image/*" capture="environment" onChange={(e) => pickFile(e.target.files?.[0])} />
      </label>
      <button className="big-btn big-neutral" onClick={onClose}>Wapas</button>
    </div>
  );
}
