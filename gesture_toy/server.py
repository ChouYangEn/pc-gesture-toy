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
import math
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import hooks
from . import packs as packmod
from .actions import UnknownAction
from .events import CLOSE
from .gestures import registry
from .icons import MEDIA_TYPES, IconError
from .media import OPS as MEDIA_OPS
from .media import SKIP_OP as MEDIA_SKIP_OP
from .media import VALUE_OPS as MEDIA_VALUE_OPS
from .media import MediaError
from .platform import dialogs
from .runtime import GestureError, Runtime
from .settings import SettingsError

log = logging.getLogger(__name__)

WEB_DIR = Path(__file__).resolve().parent / "web"
TOKEN_HEADER = "x-gesturetoy-token"
PANELS = ("none", "settings", "practice", "box")
MAX_BODY = 1024 * 1024  # 請求內容最大 1 MB（匯入的包最多 512 KB、圖示 256 KB）
# 自己上傳的圖示：就算被直接打開，也不能跑腳本、不能載入任何東西（sandbox＝沒有來源、沒有腳本）
ICON_CSP = b"default-src 'none'; style-src 'unsafe-inline'; sandbox"

SECURITY_HEADERS = [
    (b"content-security-policy",
     b"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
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
            try:
                length = int(headers.get(b"content-length", b"0") or 0)
            except ValueError:
                return await _deny(send, 400, "bad content-length")
            if length > MAX_BODY:
                return await _deny(send, 413, "request body too large")
            receive = _limited(receive, MAX_BODY)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                existing = {k.lower() for k, _ in message.get("headers", [])}
                extra = [(k, v) for k, v in SECURITY_HEADERS if k not in existing]
                message = {**message, "headers": list(message.get("headers", [])) + extra}
            await send(message)

        return await self.app(scope, receive, send_with_headers)


def _limited(receive, limit: int):
    """沒寫 Content-Length（chunked）的請求也一樣：讀超過上限就當成斷線。"""
    seen = 0

    async def wrapped():
        nonlocal seen
        message = await receive()
        if message["type"] == "http.request":
            seen += len(message.get("body", b""))
            if seen > limit:
                return {"type": "http.disconnect"}
        return message

    return wrapped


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
        """不開鏡頭也能試手勢綁定：跟真的手勢走同一條路。只收能綁的手勢名稱（可以加 left./right.；舊名字也收）。"""
        if not registry.valid_binding_key(gesture):
            raise HTTPException(status_code=404, detail=f"unknown gesture {gesture!r}")
        hand, name = registry.split(gesture)
        name = registry.canonical(name)
        action_id = await run_in_threadpool(rt.handle_gesture, name, "simulate", False, hand)
        return {"gesture": name, "hand": hand, "action": action_id}

    @app.get("/api/gestures", dependencies=guarded)
    async def gestures() -> dict:
        """全部手勢（手勢庫的目錄＋自己錄的）、綁定、參數、錄製狀態（設定畫面的「手勢」、練習場讀這裡）。"""
        return await run_in_threadpool(rt.gestures_public)

    # ------------------------------------------------------------ 錄自訂手勢（只存數字檔、不執行任何東西）

    def _gesture_error(exc: GestureError) -> JSONResponse:
        return JSONResponse({"error": exc.message, **exc.extra}, status_code=exc.status)

    async def _gesture_call(fn, *args) -> JSONResponse:
        try:
            return JSONResponse(await run_in_threadpool(fn, *args))
        except GestureError as exc:
            return _gesture_error(exc)

    @app.post("/api/gestures/record/start", dependencies=guarded)
    async def record_start(request: Request) -> JSONResponse:
        """``{"kind": "pose"|"motion", "name": "…", "samples": 3～8, "start": "still"|"clutch"}``；要開著鏡頭。"""
        body = await _json(request)
        unknown = set(body) - {"kind", "name", "samples", "start"}
        if unknown:
            raise HTTPException(status_code=422, detail=f"unknown fields: {sorted(unknown)}")
        return await _gesture_call(rt.record_start, body.get("kind"), body.get("name"), body.get("samples", 5),
                                   body.get("start", "still"))

    @app.post("/api/gestures/record/discard", dependencies=guarded)
    async def record_discard() -> JSONResponse:
        """丟掉上一次錄的。沒有參數。"""
        return await _gesture_call(rt.record_discard)

    @app.post("/api/gestures/record/cancel", dependencies=guarded)
    async def record_cancel() -> JSONResponse:
        """不錄了（錄到的全部丟掉）。沒有參數。"""
        return await _gesture_call(rt.record_cancel)

    @app.post("/api/gestures/record/finish", dependencies=guarded)
    async def record_finish() -> JSONResponse:
        """做出定義、存進 gestures 資料夾。太像別的手勢＝409（conflicts 說跟誰）。沒有參數。"""
        return await _gesture_call(rt.record_finish)

    @app.post("/api/gestures/custom/{gid}/rename", dependencies=guarded)
    async def custom_rename(gid: str, request: Request) -> JSONResponse:
        """``{"name": "…"}``：只改顯示的名字。gid 要符合 custom.ID_RE，而且是存在的自訂手勢。"""
        body = await _json(request)
        return await _gesture_call(rt.custom_rename, gid, body.get("name"))

    @app.post("/api/gestures/custom/{gid}/delete", dependencies=guarded)
    async def custom_delete(gid: str) -> JSONResponse:
        """刪掉一個自訂手勢的檔案（只在 gestures 資料夾裡、檔名是 id）。沒有參數。"""
        return await _gesture_call(rt.custom_delete, gid)

    # ------------------------------------------------------------ 設定畫面（只寫檔、不執行；→ settings.py）

    def _store():
        if rt.store is None:
            raise HTTPException(status_code=409, detail="這次啟動沒有設定檔可以改")
        return rt.store

    def _settings_error(exc: SettingsError) -> JSONResponse:
        return JSONResponse({"error": exc.message, "problems": exc.problems}, status_code=exc.status)

    def _snapshot() -> dict:
        return _store().snapshot(rt.config, rt.icons.list())

    @app.get("/api/settings", dependencies=guarded)
    async def settings_get() -> dict:
        return await run_in_threadpool(_snapshot)

    @app.post("/api/settings/apply", dependencies=guarded)
    async def settings_apply(request: Request) -> JSONResponse:
        body = await _json(request)
        store = _store()
        try:
            cfg = await run_in_threadpool(store.apply, body.get("ops"), body.get("rev"))
        except SettingsError as exc:
            return _settings_error(exc)
        await run_in_threadpool(rt.settings_applied, cfg)
        return JSONResponse({"ok": True, "settings": await run_in_threadpool(_snapshot)})

    @app.get("/api/settings/profiles", dependencies=guarded)
    async def settings_profiles() -> dict:
        """瀏覽器帳號：只給資料夾名與顯示名稱，不給信箱（信箱只在 --list-profiles 的終端機上）。"""
        from .platform import browsers

        def collect() -> dict:
            out = {}
            for listing in browsers.list_profiles():
                out[listing.browser] = {
                    "found": not listing.problem,
                    "problem": listing.problem,
                    "profiles": [{"profile": pr.profile, "name": pr.name, "note": pr.note} for pr in listing.profiles],
                }
            return out

        return {"browsers": await run_in_threadpool(collect)}

    @app.post("/api/settings/icons", dependencies=guarded)
    async def settings_icon_upload(request: Request) -> JSONResponse:
        body = await _json(request)
        try:
            icon = await run_in_threadpool(rt.icons.save, body.get("data"))
        except IconError as exc:
            return JSONResponse({"error": str(exc)}, status_code=422)
        return JSONResponse({"icon": icon, "icons": rt.icons.list()})

    @app.get("/api/icons/{name}", dependencies=guarded)
    async def icon_file(name: str) -> Response:
        """自己上傳的圖示。名字要完全合格、檔案要在 icons/ 裡面；SVG 用 sandbox 的 CSP 送。"""
        path = rt.icons.path_of(name)
        if path is None:
            raise HTTPException(status_code=404, detail="no such icon")
        kind = name.rsplit(".", 1)[-1]
        return Response(path.read_bytes(), media_type=MEDIA_TYPES[kind],
                        headers={"content-security-policy": ICON_CSP.decode("ascii"),
                                 "content-disposition": "inline; filename=icon." + kind})

    @app.get("/api/settings/export", dependencies=guarded)
    async def settings_export(orb: str = "") -> JSONResponse:
        try:
            name, text = await run_in_threadpool(_store().export, orb or None)
        except SettingsError as exc:
            return _settings_error(exc)
        return JSONResponse({"filename": name, "text": text})

    @app.post("/api/settings/import/preview", dependencies=guarded)
    async def settings_import_preview(request: Request) -> JSONResponse:
        body = await _json(request)
        try:
            report = await run_in_threadpool(_store().preview_import, body.get("text"), _fmt(body))
        except SettingsError as exc:
            return _settings_error(exc)
        return JSONResponse(report)

    @app.post("/api/settings/import/apply", dependencies=guarded)
    async def settings_import_apply(request: Request) -> JSONResponse:
        body = await _json(request)
        store = _store()
        try:
            cfg, report = await run_in_threadpool(store.apply_import, body.get("text"), _fmt(body), body.get("rev"))
        except SettingsError as exc:
            return _settings_error(exc)
        await run_in_threadpool(rt.settings_applied, cfg)
        return JSONResponse({"ok": True, "report": report, "settings": await run_in_threadpool(_snapshot)})

    @app.post("/api/settings/backups/restore", dependencies=guarded)
    async def settings_restore(request: Request) -> JSONResponse:
        body = await _json(request)
        store = _store()
        try:
            cfg = await run_in_threadpool(store.restore, body.get("name"), body.get("rev"))
        except SettingsError as exc:
            return _settings_error(exc)
        await run_in_threadpool(rt.settings_applied, cfg)
        return JSONResponse({"ok": True, "settings": await run_in_threadpool(_snapshot)})

    # ------------------------------------------------------------ 擴充組（只寫設定檔與 packs/<id>.toml；→ packs.py）

    def _only(body: dict, *keys: str) -> None:
        if set(body) - set(keys):
            raise HTTPException(status_code=422, detail=("只收 " + "、".join(keys)) if keys else "不收任何參數")

    def _pack_error(exc: packmod.PackError) -> JSONResponse:
        return JSONResponse({"error": "這不是一個能用的擴充組", "problems": exc.problems}, status_code=422)

    def _parse_import(text: Any) -> packmod.Pack:
        pack = packmod.parse(text)
        if pack.id in rt.packs and rt.packs[pack.id].builtin:
            raise packmod.PackError([f"跟內建的擴充組同名（{pack.id!r}）：改 [pack].id 與每一項的 id 再匯入"])
        return pack

    @app.get("/api/settings/packs", dependencies=guarded)
    async def settings_packs() -> dict:
        """擴充組：每一組有什麼、你加了沒、現在的按鍵、建議的手勢、那個程式開著嗎。"""
        return {"packs": await run_in_threadpool(rt.packs_public)}

    @app.post("/api/settings/packs/import/preview", dependencies=guarded)
    async def settings_pack_import_preview(request: Request) -> JSONResponse:
        """{"text"}：人選的 .toml 的**內容**（沒有路徑）。過同一個驗證器、算出加進來會怎樣；不寫任何東西。"""
        body = await _json(request)
        _only(body, "text")
        try:
            pack = _parse_import(body.get("text"))
            report = await run_in_threadpool(_store().preview_pack, pack)
        except packmod.PackError as exc:
            return _pack_error(exc)
        except SettingsError as exc:
            return _settings_error(exc)
        return JSONResponse({"pack": packmod.describe(pack, rt.config), "report": report,
                             "replaces": pack.id in rt.packs})

    @app.post("/api/settings/packs/import/apply", dependencies=guarded)
    async def settings_pack_import_apply(request: Request) -> JSONResponse:
        """{"text", "rev"}：加進你的設定（同一個驗證器、版本、備份），再把這一組存成你設定旁邊的 packs/<id>.toml。"""
        body = await _json(request)
        _only(body, "text", "rev")
        store = _store()
        try:
            pack = _parse_import(body.get("text"))
            cfg, report = await run_in_threadpool(store.add_pack, pack, body.get("rev"))
        except packmod.PackError as exc:
            return _pack_error(exc)
        except SettingsError as exc:
            return _settings_error(exc)
        builtin = frozenset(pid for pid, p in rt.packs.items() if p.builtin)
        try:
            await run_in_threadpool(packmod.save_user, body["text"], None, builtin)
        except OSError as exc:
            log.exception("存不了匯入的擴充組")
            return JSONResponse({"error": f"設定加好了，但這一組存不了（之後讀按鍵檔、偵測會用不到）：{exc}"},
                                status_code=500)
        await run_in_threadpool(rt.reload_packs)
        if report["changed"]:
            await run_in_threadpool(rt.settings_applied, cfg)
        return JSONResponse({"ok": True, "pack": pack.id, "report": report,
                             "settings": await run_in_threadpool(_snapshot)})

    @app.post("/api/settings/packs/{pack_id}/add", dependencies=guarded)
    async def settings_pack_add(pack_id: str, request: Request) -> JSONResponse:
        """「加入這組」／「讀按鍵檔」：{"rev", "keys_text"?}。只用 id 找已經載入的那一組（沒有路徑）；
        keys_text＝人選的按鍵檔裡、這一組對照表那幾個 key 的行。只寫設定檔、不執行任何東西。"""
        body = await _json(request)
        _only(body, "rev", "keys_text")
        pack = rt.packs.get(pack_id) if packmod.PACK_ID_RE.match(pack_id) else None
        if pack is None:
            raise HTTPException(status_code=404, detail="沒有這一組")
        store = _store()
        try:
            cfg, report = await run_in_threadpool(store.add_pack, pack, body.get("rev"), body.get("keys_text"))
        except SettingsError as exc:
            return _settings_error(exc)
        if report["changed"]:
            await run_in_threadpool(rt.settings_applied, cfg)
        return JSONResponse({"ok": True, "report": report, "settings": await run_in_threadpool(_snapshot)})

    @app.post("/api/settings/packs/{pack_id}/forget", dependencies=guarded)
    async def settings_pack_forget(pack_id: str, request: Request) -> JSONResponse:
        """沒有參數：從清單拿掉**你匯入的**那一組（刪 packs/<id>.toml）。已經加進設定的球與項目不動；內建的拿不掉。"""
        _only(await _json(request))
        pack = rt.packs.get(pack_id) if packmod.PACK_ID_RE.match(pack_id) else None
        if pack is None or pack.builtin:
            raise HTTPException(status_code=404, detail="沒有你匯入的這一組")
        await run_in_threadpool(packmod.forget_user, pack_id)
        await run_in_threadpool(rt.reload_packs)
        return JSONResponse({"ok": True})

    @app.post("/api/settings/browse", dependencies=guarded)
    async def settings_browse(request: Request) -> JSONResponse:
        """開原生的選檔視窗，回傳人選的路徑。kind 只能是固定的幾種；不讀、不開、不執行那個路徑。"""
        body = await _json(request)
        kind = body.get("kind")
        if kind not in dialogs.KINDS:
            raise HTTPException(status_code=422, detail=f"kind must be one of {dialogs.KINDS}")
        picker = rt.pick_path or (dialogs.pick_with_tk if dialogs.tk_available() else None)
        if picker is None:
            return JSONResponse({"error": "這裡沒有原生的選檔視窗，請直接輸入路徑"}, status_code=501)
        try:
            path = await run_in_threadpool(picker, kind)
        except Exception as exc:  # noqa: BLE001 — 選檔視窗開不起來不能拖垮 server
            log.exception("選檔視窗失敗")
            return JSONResponse({"error": f"開不了選檔視窗：{exc}"}, status_code=500)
        return JSONResponse({"path": path})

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

    @app.post("/api/lab/air-mouse", dependencies=guarded)
    async def lab_air_mouse(request: Request) -> JSONResponse:
        """實驗室的空中滑鼠：開始／停止。只收 ``{"on": true|false}``；要先在設定裡打開（``[air_mouse] enabled``），
        不然 409。不收任何座標、按鍵、目標：游標只跟著鏡頭裡的手走（→ docs/security.md「實驗室：空中滑鼠」）。"""
        body = await _json(request)
        on = body.get("on")
        if set(body) - {"on"} or not isinstance(on, bool):
            raise HTTPException(status_code=422, detail='body must be {"on": true|false}')
        try:
            state = await run_in_threadpool(rt.air_mouse_set, on, "ui")
        except GestureError as exc:
            return _gesture_error(exc)
        return JSONResponse({"air_mouse": state})

    # ------------------------------------------------------------ 媒體控制（gesture_toy/media；→ docs/security.md「媒體控制」）
    # 只收固定的 op 與數字、或清單上的播放器；要按什麼鍵、切到哪個視窗全是程式裡寫死的（media/apps.py）

    @app.get("/api/media", dependencies=guarded)
    async def media_state() -> dict:
        """控制誰、現在播什麼（標題、時間、速度）、每個動作做不做得到、有哪些播放器、球上顯示什麼。"""
        return await run_in_threadpool(rt.media.snapshot)

    @app.post("/api/media/command", dependencies=guarded)
    async def media_command(request: Request) -> JSONResponse:
        """``{"op": "<media.OPS 之一>"}``，或 ``{"op": "seek_to"|"rate", "value": 數字}``（範圍在 media.VALUE_OPS）。"""
        body = await _json(request)
        op, value = body.get("op"), body.get("value")
        ops = (*MEDIA_OPS, MEDIA_SKIP_OP, *MEDIA_VALUE_OPS)
        if set(body) - {"op", "value"} or not isinstance(op, str) or op not in ops:
            raise HTTPException(status_code=422, detail=f"op must be one of {ops}")
        if op in MEDIA_VALUE_OPS:
            lo, hi = MEDIA_VALUE_OPS[op]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                    or not lo <= value <= hi:
                raise HTTPException(status_code=422, detail=f"value must be a number from {lo} to {hi}")
            value = float(value)
        elif value is not None:
            raise HTTPException(status_code=422, detail=f"op {op!r} takes no value")
        result = await run_in_threadpool(rt.media.run, op, value, "ui")
        return JSONResponse({**result.public(), "media": await run_in_threadpool(rt.media.snapshot)})

    @app.get("/api/media/skip", dependencies=guarded)
    async def media_skip() -> dict:
        """現在 YouTube 有沒有出現「略過」按鈕（只看、不按；卡片開著時用來把「略過」點亮）。沒有參數。"""
        return await run_in_threadpool(rt.media.skip.probe)

    @app.post("/api/media/target", dependencies=guarded)
    async def media_target(request: Request) -> JSONResponse:
        """``{"target": "auto" | 清單上的播放器 id | media/apps.py 的名字}``：換控制的播放器（這次啟動有效）。"""
        body = await _json(request)
        target = body.get("target")
        if set(body) - {"target"} or not isinstance(target, str) or not 0 < len(target) <= 256:
            raise HTTPException(status_code=422, detail='body must be {"target": "auto" | <player id>}')
        try:
            snap = await run_in_threadpool(rt.media.set_target, target)
        except MediaError as exc:
            return JSONResponse({"error": str(exc)}, status_code=422)
        return JSONResponse(snap)

    @app.get("/api/media/thumbnail", dependencies=guarded)
    async def media_thumbnail() -> Response:
        """現在控制的那個播放器的縮圖：只從記憶體送（不寫檔），種類看檔頭決定，跟自己的圖示一樣用 sandbox 的 CSP。"""
        got = await run_in_threadpool(rt.media.thumbnail)
        if got is None:
            raise HTTPException(status_code=404, detail="no thumbnail")
        data, kind = got
        return Response(data, media_type=kind, headers={"content-security-policy": ICON_CSP.decode("ascii"),
                                                        "content-disposition": "inline; filename=thumbnail"})

    @app.post("/api/ui/hide", dependencies=guarded)
    async def ui_hide() -> dict:
        await run_in_threadpool(rt.ui_hide, "ui")
        return {"ok": True}

    @app.post("/api/ui/show", dependencies=guarded)
    async def ui_show() -> dict:
        """收成一條時點它：展開（跟快捷鍵同一條路）。沒有參數。"""
        await run_in_threadpool(rt.ui_show, None, "ui")
        return {"ok": True}

    @app.post("/api/ui/panel", dependencies=guarded)
    async def ui_panel(request: Request) -> dict:
        """網頁開了哪個大畫面（固定的幾種）。開著設定、練習場時外殼不自動收起；練習場時手勢不執行動作。"""
        body = await _json(request)
        panel = body.get("panel")
        if panel not in PANELS:
            raise HTTPException(status_code=422, detail=f"panel must be one of {PANELS}")
        await run_in_threadpool(rt.set_panel, panel)
        return {"panel": panel}

    @app.get("/api/perf", dependencies=guarded)
    async def perf() -> dict:
        """效能的數字（設定的「效能」頁）與給人貼回來的純文字報告。只有數字、手勢 id、動作 id：沒有路徑、沒有個人資料。"""
        snap = rt.perf.snapshot()
        return {"perf": snap, "text": rt.perf.text(snap)}

    @app.post("/api/perf/reset", dependencies=guarded)
    async def perf_reset() -> dict:
        """效能的數字從頭量（換了光線、換了解析度之後）。沒有參數、只清數字。"""
        rt.perf.reset()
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

    # ------------------------------------------------------------ v0.4.0 各包的路由（gesture_toy/hooks.py）
    # 每一包只在自己的 /api/<prefix>/ 底下（前綴是 hooks.EXTENSIONS 給的）、一定要 token；宣告在它的 ROUTES，
    # tests/test_server.py 比對真的掛上去的路由、docs/security.md 那一包的一節要寫到每一條
    kit = hooks.RouteKit(json=_json, threadpool=run_in_threadpool, HTTPException=HTTPException, JSONResponse=JSONResponse)
    for ext in rt.ext.values():
        if not ext.prefix:
            continue
        router = APIRouter(prefix=f"/api/{ext.prefix}", dependencies=guarded)
        ext.routes(router, kit)
        # 攤平掛上去（前綴、token 已經在 router 加路由時放進每一條）：新版 FastAPI 的 include_router 會包成一個沒有 path 的
        # _IncludedRouter，白名單測試（test_server、test_contract）就看不到各包的路由了（P10 第一個加路由時撞到的）
        app.router.routes.extend(router.routes)

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return GuardMiddleware(app, rt.port)  # type: ignore[return-value]


def _fmt(body: dict) -> str:
    fmt = body.get("format", "auto")
    if fmt not in ("auto", "toml", "json"):
        raise HTTPException(status_code=422, detail="format must be auto, toml or json")
    return fmt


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
        try:
            await run_in_threadpool(rt.poll_packs)  # 擴充組的程式開著嗎（只問視窗標題；自己控制頻率）
        except Exception:  # noqa: BLE001
            log.exception("擴充組的偵測失敗")
        await run_in_threadpool(rt.poll_extensions)  # v0.4.0 各包（一包壞掉只記 log：hooks.Registry）
