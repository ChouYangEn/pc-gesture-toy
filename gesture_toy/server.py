"""本機 web server：網頁 UI ＋ 一小組 API。安全設計見 docs/security.md。

- 只綁 127.0.0.1。
- 每個請求都檢查 Host（擋 DNS rebinding）；有 Origin 就要是自己。
- 每個 /api/* 都要這次啟動隨機產生的 token（header；只有 SSE 因為 EventSource 不能帶 header 才收 query）。
- POST 一律要 ``Content-Type: application/json``（跨站的「簡單請求」送不出這個，會先被 preflight 擋下）。
- 沒有 CORS header（不准跨來源讀）。
- 動作只能用設定檔裡的 id 觸發；**沒有**任何收指令／網址／路徑的端點。
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from .actions import UnknownAction
from .events import CLOSE
from .gestures.detector import GESTURES
from .runtime import Runtime

log = logging.getLogger(__name__)

WEB_DIR = Path(__file__).resolve().parent / "web"
TOKEN_HEADER = "x-gesturetoy-token"

SECURITY_HEADERS = [
    (b"content-security-policy",
     b"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
     b"connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; "
     b"form-action 'none'; frame-ancestors 'none'"),
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
    (b"cache-control", b"no-store"),
]


class GuardMiddleware:
    """純 ASGI 的守門員：Host、Origin、Content-Type，再幫每個回應加上安全 header。"""

    def __init__(self, app, port: int) -> None:
        self.app = app
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":  # 沒有 websocket
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            return
        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        host = headers.get(b"host", b"").decode("latin-1").strip().lower()
        if host not in self.hosts:
            return await _deny(send, 403, "bad host")
        origin = headers.get(b"origin")
        if origin is not None and origin.decode("latin-1") not in self.origins:
            return await _deny(send, 403, "bad origin")
        path = scope.get("path", "")
        if path.startswith("/api/") and headers.get(b"sec-fetch-site", b"") == b"cross-site":
            return await _deny(send, 403, "cross-site")
        if scope.get("method") == "POST":
            ctype = headers.get(b"content-type", b"").decode("latin-1").split(";")[0].strip().lower()
            if ctype != "application/json":
                return await _deny(send, 415, "content-type must be application/json")

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                existing = {k.lower() for k, _ in message.get("headers", [])}
                extra = [(k, v) for k, v in SECURITY_HEADERS if k not in existing]
                message = {**message, "headers": list(message.get("headers", [])) + extra}
            await send(message)

        return await self.app(scope, receive, send_with_headers)


async def _deny(send, status: int, text: str) -> None:
    body = json.dumps({"error": text}).encode("utf-8")
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": [(b"content-type", b"application/json; charset=utf-8"),
                    (b"content-length", str(len(body)).encode("ascii"))] + SECURITY_HEADERS,
    })
    await send({"type": "http.response.body", "body": body})


def _sse(event: Any) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def create_app(rt: Runtime, *, reload_interval: float = 1.0) -> FastAPI:
    def require_token(request: Request) -> None:
        supplied = request.headers.get(TOKEN_HEADER, "")
        if not supplied and request.url.path == "/api/events":
            supplied = request.query_params.get("token", "")  # EventSource 不能帶 header
        if not supplied or not hmac.compare_digest(supplied.encode("utf-8"), rt.token.encode("utf-8")):
            raise HTTPException(status_code=403, detail="missing or wrong token")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        rt.hub.bind(asyncio.get_running_loop())
        rt.start()
        task = asyncio.create_task(_watch_config(rt, reload_interval)) if reload_interval > 0 else None
        try:
            yield
        finally:
            if task:
                task.cancel()
            rt.shutdown()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    guarded = [Depends(require_token)]

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        # 頁面本身沒有秘密；沒有 token 的話它只會顯示「請從 GestureToy 開啟」
        return FileResponse(WEB_DIR / "index.html", media_type="text/html; charset=utf-8")

    @app.get("/api/state", dependencies=guarded)
    async def state() -> dict:
        return rt.public_state()

    @app.post("/api/actions/{action_id}", dependencies=guarded)
    async def run_action(action_id: str) -> JSONResponse:
        if rt.config.action(action_id) is None:
            raise HTTPException(status_code=404, detail=f"no action with id {action_id!r}")
        try:
            result = await run_in_threadpool(rt.run_action, action_id, "ui")
        except UnknownAction:
            raise HTTPException(status_code=404, detail=f"no action with id {action_id!r}") from None
        return JSONResponse(result.public(), status_code=200)

    @app.post("/api/gestures/{gesture}/simulate", dependencies=guarded)
    async def simulate(gesture: str) -> dict:
        """不開鏡頭也能試手勢綁定：跟真的手勢走同一條路。只收已知的手勢名稱。"""
        if gesture not in GESTURES:
            raise HTTPException(status_code=404, detail=f"unknown gesture {gesture!r}")
        action_id = await run_in_threadpool(rt.handle_gesture, gesture, "simulate")
        return {"gesture": gesture, "action": action_id}

    @app.post("/api/camera", dependencies=guarded)
    async def camera(request: Request) -> dict:
        body = await _json(request)
        on = body.get("on")
        if not isinstance(on, bool):
            raise HTTPException(status_code=422, detail='body must be {"on": true|false}')
        state = await run_in_threadpool(rt.camera_on if on else rt.camera_off)
        return {"camera": state}

    @app.post("/api/camera/install", dependencies=guarded)
    async def camera_install() -> JSONResponse:
        """一鍵安裝鏡頭套件。沒有參數：argv 是寫死的（camera_install.pip_argv），請求內容一律不看。"""
        ok, why = await run_in_threadpool(rt.installer.start)
        if not ok:
            return JSONResponse({"started": False, "reason": why, "manual": rt.installer.public()["manual"]},
                                status_code=409)
        return JSONResponse({"started": True}, status_code=202)

    @app.post("/api/ui/hide", dependencies=guarded)
    async def ui_hide() -> dict:
        await run_in_threadpool(rt.ui_hide, "ui")
        return {"ok": True}

    @app.get("/api/events", dependencies=guarded)
    async def events(request: Request) -> StreamingResponse:
        q = rt.hub.subscribe()

        async def gen():
            try:
                yield _sse({"type": "hello", "state": rt.public_state()})
                for ev in list(rt.hub.latest.values()):
                    yield _sse(ev)
                while True:
                    try:
                        item = await asyncio.wait_for(q.get(), timeout=15)
                    except asyncio.TimeoutError:
                        yield ": ping\n\n"
                        continue
                    if item is CLOSE:
                        break
                    yield _sse(item)
            finally:
                rt.hub.unsubscribe(q)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"X-Accel-Buffering": "no"})

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return GuardMiddleware(app, rt.port)  # type: ignore[return-value]


async def _json(request: Request) -> dict:
    try:
        data = json.loads((await request.body()).decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="body must be JSON") from None
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="body must be a JSON object")
    return data


async def _watch_config(rt: Runtime, interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await run_in_threadpool(rt.reload_if_changed)
        except Exception:  # noqa: BLE001
            log.exception("重新載入設定檔失敗")
