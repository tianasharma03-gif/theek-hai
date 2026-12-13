import asyncio
import json

import httpx
import numpy as np
from websockets.asyncio.server import serve

import run
from tb_common import SR, write_wav


def mock_http(state, calls_log):
    call = {"id": "c1", "state": "ringing", "doses": []}

    def handler(req: httpx.Request):
        calls_log.append((req.method, req.url.path))
        if req.url.path == "/api/state":
            return httpx.Response(200, json={**state, "calls": [call], "notes": []})
        if req.url.path == "/api/demo/reset":
            return httpx.Response(200, json={})
        if req.url.path == "/api/demo/call":
            return httpx.Response(200, json={"id": "c1", "state": "ringing"})
        return httpx.Response(404, json={"detail": "no"})
    return handler, call


def test_refuses_rehearsal(tmp_path, capsys):
    log = []
    h, _ = mock_http({"mode": "rehearsal", "ready": True}, log)
    rc = run.main(["--clips", str(tmp_path), "--results", str(tmp_path), "--yes-reset"],
                  transport=httpx.MockTransport(h))
    assert rc == 2 and "rehearsal" in capsys.readouterr().out
    assert ("POST", "/api/demo/reset") not in log and ("POST", "/api/demo/call") not in log


def test_refuses_not_ready(tmp_path, capsys):
    h, _ = mock_http({"mode": "live", "ready": False, "ready_message": "no login"}, [])
    assert run.main(["--clips", str(tmp_path), "--yes-reset"], transport=httpx.MockTransport(h)) == 2
    assert "not ready" in capsys.readouterr().out


def test_over_20_needs_yes_and_reset_needs_confirm(tmp_path, capsys):
    for i in range(1, 22):
        write_wav(tmp_path / "quiet" / f"synthetic-x__s{i:02d}.wav", np.zeros(SR // 2))
    log = []
    h, _ = mock_http({"mode": "live", "ready": True}, log)
    args = ["--clips", str(tmp_path), "--results", str(tmp_path / "r"), "--conditions", "quiet"]
    assert run.main(args, transport=httpx.MockTransport(h)) == 2
    assert "--yes" in capsys.readouterr().out
    assert run.main(args + ["--yes"], transport=httpx.MockTransport(h)) == 2  # no tty, no --yes-reset
    assert "--yes-reset" in capsys.readouterr().out
    assert ("POST", "/api/demo/reset") not in log


def test_full_flow_with_fake_server(tmp_path):
    tone = (0.3 * np.sin(2 * np.pi * 400 * np.arange(SR) / SR)).astype(np.float32)
    write_wav(tmp_path / "clean" / "synthetic-x__s01.wav", tone)
    write_wav(tmp_path / "quiet" / "synthetic-x__s01.wav", tone)
    log = []
    h, call = mock_http({"mode": "live", "ready": True}, log)
    got = {"chunks": 0, "sizes": set()}

    async def ws_handler(ws):
        await ws.send(b"\1" * 480)
        replied = False
        async for m in ws:
            if isinstance(m, bytes):
                got["chunks"] += 1
                got["sizes"].add(len(m))
                if not replied and got["chunks"] >= 12:
                    replied = True
                    await ws.send(b"\1" * 480)
            elif json.loads(m)["type"] == "end":
                call.update(state="done", doses=[{"live": "taken", "second": "taken", "status": "taken"}])

    async def go():
        async with serve(ws_handler, "127.0.0.1", 0) as srv:
            port = srv.sockets[0].getsockname()[1]
            args = run.build_parser().parse_args(
                ["--clips", str(tmp_path), "--results", str(tmp_path / "res"), "--run", "t",
                 "--conditions", "quiet", "--yes-reset"])
            cfg = run.Cfg(quiet_s=0.2, pace=0.0, greeting_timeout=5, reply_timeout=5, done_timeout=5)
            async with httpx.AsyncClient(base_url="http://x", transport=httpx.MockTransport(h)) as http:
                return await run.amain(args, http, f"ws://127.0.0.1:{port}", cfg)

    assert asyncio.run(go()) == 0
    row = json.loads((tmp_path / "res" / "t.jsonl").read_text().splitlines()[0])
    assert row["final"] == "taken" and row["error"] is None and row["speaker_type"] == "computer voice"
    assert row["reply_delay_s"] is not None and got["sizes"] == {3200}
    assert ("POST", "/api/demo/reset") in log
