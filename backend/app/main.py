"""FastAPI server. create_app(service) takes any service; build_app() wires the real one."""
from __future__ import annotations
import asyncio
import json
import logging
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import Depends, FastAPI, File, Request, UploadFile, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

from .public import CookieMiddleware, Public, same_origin
from .service import Service, ServiceError

log = logging.getLogger("theek_hai")
WEB_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"
MAX_PHOTO = 8 * 1024 * 1024


class ChatBody(BaseModel):
    text: str


class CallBody(BaseModel):
    slot: str | None = None


class ResetBody(BaseModel):
    seed: str = "empty"


class AccessBody(BaseModel):
    code: str = ""


class _WsOut:
    """CallOutput over a WebSocket. A closed socket never raises into the call."""
    def __init__(self, ws: WebSocket):
        self.ws, self.lock, self.open = ws, asyncio.Lock(), True

    async def audio(self, pcm24k: bytes) -> None:
        await self._do(self.ws.send_bytes(pcm24k))

    async def send(self, message: dict) -> None:
        await self._do(self.ws.send_text(json.dumps(message)))

    async def _do(self, coro) -> None:
        if not self.open:
            coro.close()
            return
        async with self.lock:
            try:
                await coro
            except Exception:
                self.open = False


async def event_stream(service: Service, ping_seconds: float = 15.0, alive=None):
    """alive() turning false (a dropped visitor) ends the stream, so the browser reconnects to its new demo."""
    q = service.subscribe()
    try:
        yield 'data: {"type":"changed"}\n\n'
        while True:
            if alive is not None and not alive():
                return
            try:
                yield f"data: {json.dumps(await asyncio.wait_for(q.get(), ping_seconds))}\n\n"
            except asyncio.TimeoutError:
                yield ": ping\n\n"
    finally:
        service.unsubscribe(q)


def create_app(service: Service | None, static_dir: Path | None = WEB_DIST, scheduler_seconds: float = 20.0,
               public: Public | None = None) -> FastAPI:
    """With public=None this is the local app: one service, nothing gated. With public set, every browser
    gets its own service, /api and /ws need the access code, and scheduled calls never start."""
    async def scheduler():
        while True:
            await asyncio.sleep(scheduler_seconds)
            try:
                if public:
                    public.sweep()
                else:
                    service.tick()
            except Exception as e:
                log.warning("scheduler tick failed: %s", type(e).__name__)

    def current(request: Request) -> Service:
        if public is None:
            return service
        v = public.require(request)
        request.state.visitor = v
        return v.service

    @asynccontextmanager
    async def lifespan(app):
        task = asyncio.create_task(scheduler())
        yield
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    app = FastAPI(lifespan=lifespan)
    if public:
        app.add_middleware(CookieMiddleware)

    @app.exception_handler(ServiceError)
    async def _service_error(_, e: ServiceError):
        return JSONResponse({"detail": e.detail}, status_code=e.status)

    @app.exception_handler(RequestValidationError)
    async def _bad_request(_, e):
        return JSONResponse({"detail": "That request was not complete. Please try again."}, status_code=422)

    @app.get("/api/health")
    async def health():
        return {"ok": True}

    @app.get("/api/access")
    async def access_status(request: Request):
        """Tells the page whether a code is needed. When it is already accepted, also makes this browser's demo."""
        if public is None:
            return {"public": False, "ok": True}
        ok = public.has_access(request)
        if ok:
            public.visitor(request, create=True)
        return {"public": True, "ok": ok}

    @app.post("/api/access")
    async def access_check(request: Request, body: AccessBody):
        if public is None:
            return {"public": False, "ok": True}
        public.try_code(request, body.code)
        public.visitor(request, create=True)
        return {"public": True, "ok": True}

    @app.get("/api/state")
    async def state(service: Service = Depends(current)):
        return service.state()

    @app.get("/api/events")
    async def events(request: Request):
        alive = None
        if public is None:
            svc = service
        else:
            v = public.require(request, create=False)
            svc, alive = v.service, (lambda: public.visitors.is_current(v))
        return StreamingResponse(event_stream(svc, alive=alive), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/api/chat")
    async def chat(request: Request, body: ChatBody, service: Service = Depends(current)):
        if public:
            public.guard_chat(request.state.visitor, body.text)
        return await service.chat(body.text)

    @app.post("/api/plan/confirm")
    async def confirm(service: Service = Depends(current)):
        return service.confirm_plan()

    @app.post("/api/notes/{note_id}/done")
    async def note_done(note_id: str, service: Service = Depends(current)):
        return service.mark_done(note_id)

    @app.post("/api/demo/call")
    async def demo_call(request: Request, body: CallBody | None = None, service: Service = Depends(current)):
        if public:
            public.guard_call(request.state.visitor)
        return service.start_call(body.slot if body else None)

    @app.post("/api/demo/weekly")
    async def demo_weekly(service: Service = Depends(current)):
        return service.show_weekly()

    @app.post("/api/demo/reset")
    async def demo_reset(body: ResetBody | None = None, service: Service = Depends(current)):
        return service.reset(body.seed if body else "empty")

    @app.post("/api/calls/{call_id}/no_answer")
    async def no_answer(call_id: str, service: Service = Depends(current)):
        return service.no_answer(call_id)

    @app.post("/api/calls/{call_id}/strip")
    async def strip(request: Request, call_id: str, photo: UploadFile = File(...),
                    service: Service = Depends(current)):
        if public:
            call = service.call(call_id)
            if call is not None and call.state == "live":      # a photo outside a call costs nothing
                public.guard_strip(request.state.visitor)
        data = await photo.read(MAX_PHOTO + 1)
        return await service.strip(call_id, data)

    @app.websocket("/ws/call/{call_id}")
    async def ws_call(ws: WebSocket, call_id: str):
        svc, visitor, slot = service, None, False
        if public:
            # Refuse before the handshake completes: no code, no demo of their own, or another site.
            if not same_origin(ws) or not public.has_access(ws):
                await ws.close(code=4401)
                return
            try:
                visitor = public.visitor(ws, create=False)
            except ServiceError:
                await ws.close(code=4401)
                return
            svc = visitor.service
        await ws.accept()
        if visitor is not None:
            call = svc.call(call_id)
            if call is not None and call.state == "ringing" and (svc.mode != "live" or svc.ready):
                msg = public.limits.acquire_live(visitor.id, call_id)
                if msg:
                    with suppress(Exception):
                        await ws.send_text(json.dumps({"type": "error", "message": msg}))
                        await ws.close()
                    return
                slot = True
                visitor.open_calls += 1

        async def source():
            try:
                while True:
                    msg = await ws.receive()
                    if msg["type"] == "websocket.disconnect":
                        return
                    if msg.get("bytes") is not None:
                        yield msg["bytes"]
                    elif msg.get("text"):
                        try:
                            if json.loads(msg["text"]).get("type") == "end":
                                return
                        except ValueError:
                            pass
            except Exception:
                return

        try:
            await svc.handle_call(call_id, source(), _WsOut(ws))
        finally:
            if slot:
                public.limits.release_live(call_id)
                visitor.open_calls -= 1
            with suppress(Exception):
                await ws.close()

    if static_dir and Path(static_dir).is_dir():
        root = Path(static_dir).resolve()

        @app.get("/{path:path}")
        async def spa(path: str):
            if path.startswith(("api/", "ws/")):
                return JSONResponse({"detail": "Not found."}, status_code=404)
            target = (root / path).resolve()
            if path and target.is_file() and root in target.parents:
                return FileResponse(target)
            return FileResponse(root / "index.html")

    return app


def _construct(cls, settings):
    try:
        return cls(settings)
    except TypeError:
        return cls()


def _parts(settings):
    """(brain, runner, ready) for the chosen voice mode. Brain holds no per-visitor state, so it can be shared."""
    if settings.voice_mode == "live":
        from .brain import Brain
        from .voice import run_live_call
        return _construct(Brain, settings), run_live_call, settings.readiness()
    from .brain import RehearsalBrain
    from .rehearsal import run_rehearsal_call
    return _construct(RehearsalBrain, settings), run_rehearsal_call, (True, "")


def build_service() -> Service:
    from .config import Settings
    from .store import Store
    settings = Settings.load()
    brain, runner, ready = _parts(settings)
    service = Service(Store(settings.db_path), brain, run_call=runner, mode=settings.voice_mode, ready=ready)
    service.recover()
    return service


def build_public(settings) -> Public:
    """Every visitor gets a Service on its own in-memory Store, seeded with the sample week."""
    from .store import Store
    brain, runner, ready = _parts(settings)

    def factory():
        store = Store(":memory:")
        svc = Service(store, brain, run_call=runner, mode=settings.voice_mode, ready=ready)
        svc.reset("week")
        return svc, store
    return Public(settings, factory)


def build_app() -> FastAPI:
    from .config import Settings
    settings = Settings.load()
    if settings.public_demo:
        return create_app(None, public=build_public(settings))
    return create_app(build_service())


_app: FastAPI | None = None


def __getattr__(name: str):
    """`app` is built on first use, so importing this module needs no config."""
    global _app
    if name == "app":
        _app = _app or build_app()
        return _app
    raise AttributeError(name)
