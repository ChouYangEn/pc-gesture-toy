"""紀錄與隱私（P11，``gesture_toy/history.py``；v040-experience.md 8.1、5.1、A18）。

三種模式（session／keep／off）、一筆只有 id、單筆刪與全部清掉、``no_history``、log 只寫 id（Redactor）、「清除紀錄與 log」、
事件紀錄（觸發了、沒執行的原因、沒滑成）與「不是我要的」、首次導覽的狀態。全部 dry-run、TestClient、暫存的 GESTURE_TOY_HOME。
"""

from __future__ import annotations

import io
import json
import logging
import logging.handlers
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gesture_toy import config as configmod
from gesture_toy import history, paths, settings
from gesture_toy.platform import DryRunPlatform
from gesture_toy.runtime import Runtime
from gesture_toy.server import create_app

from conftest import BASE, PORT, TOKEN, V030, auth, wait_for

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "config" / "actions.example.toml"

# 虛構的設定：一個網址、一個檔案、一個指令（有 cwd）、一個「不要記下我用過這個」、一個快捷鍵
MINI = """
[[actions]]
id = "notes"
type = "url"
label = "筆記網站"
url = "https://example.com/notes/today"

[[actions]]
id = "report"
type = "open"
label = "季報告"
path = "C:/Users/me/Documents/report-q3.docx"

[[actions]]
id = "status"
type = "command"
label = "專案狀態"
argv = ["git", "status", "--short"]
cwd = "C:/work/sandbox-app"

[[actions]]
id = "secret"
type = "url"
label = "私人網站"
url = "https://example.com/private-place"
no_history = true

[[actions]]
id = "play"
type = "hotkey"
label = "播放鍵"
keys = ["playpause"]

[gestures.bindings]
"motion.swipe_up" = "ui.show"
"pose.thumbs_up" = "play"
"motion.swipe_left" = "secret"
"right.pose.ok" = "notes"
"two.both_open" = "ui.lock"
"""
CONTENTS = ("筆記網站", "example.com", "https://", "季報告", "report-q3", "C:/Users", "C:/work", "sandbox-app",
            "--short", "私人網站", "private-place")


def make(tmp_path, text: str = MINI, privacy: str = "", **kw) -> Runtime:
    if privacy:
        text = text + "\n[privacy]\n" + privacy + "\n"
    return Runtime(configmod.parse(text), DryRunPlatform(), token=TOKEN, port=PORT, home=tmp_path,
                   gestures_dir=tmp_path / "g", **kw)


def ext(rt: Runtime) -> history.HistoryExt:
    return rt.ext["history"]


def capture(rt: Runtime) -> list[dict]:
    got: list[dict] = []
    real = rt.hub.publish
    rt.hub.publish = lambda ev: (got.append(ev), real(ev))[1]
    return got


def run_all(rt: Runtime) -> None:
    for aid in ("notes", "report", "status", "play", "secret"):
        rt.run_action(aid, "ui")


def file_lines() -> list[str]:
    f = paths.history_file()
    return f.read_text(encoding="utf-8").splitlines() if f.exists() else []


@pytest.fixture
def logbuf():
    """一個掛著 REDACTOR 的 log handler（跟 __main__ 的每一個 handler 一樣），測完拿掉。"""
    buf = io.StringIO()
    h = history.install(logging.StreamHandler(buf))
    h.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    level = root.level
    root.addHandler(h)
    root.setLevel(logging.DEBUG)
    yield buf
    root.removeHandler(h)
    root.setLevel(level)


# ================================================================ 三種模式

def test_session_keeps_entries_in_memory_and_nothing_on_disk(tmp_path):
    rt = make(tmp_path)
    run_all(rt)
    rt.handle_gesture("pose.thumbs_up", "simulate")
    rt.executor.shutdown(wait=True)   # 手勢的動作在 action 執行緒上跑
    entries = ext(rt).store.entries()
    assert [e["action"] for e in entries if e["kind"] == "action"] == ["play", "play", "status", "report", "notes"]
    assert any(e["kind"] == "gesture" and e["gesture"] == "pose.thumbs_up" and e["result"] == "ran" for e in entries)
    ext(rt).poll(10.0)
    rt.shutdown()
    assert not paths.history_file().exists()
    assert not list(paths.state_dir().glob("history.jsonl*"))
    # 一筆只有 id 與代號：名字不存（session）、名字在畫面上才從 id 查
    assert all(e["label"] == "" for e in entries)


def test_keep_writes_ids_atomically_utf8_and_capped(tmp_path):
    rt = make(tmp_path, privacy='history = "keep"\nhistory_size = 50')
    for _ in range(14):
        run_all(rt)   # 14 × 4（secret 不記）＝56 筆 > 50
    ext(rt).poll(10.0)
    lines = file_lines()
    assert len(lines) == 50
    assert not paths.history_file().with_name("history.jsonl.tmp").exists()
    for ln in lines:
        e = json.loads(ln)
        assert set(e) == set(history.FILE_FIELDS)
        assert "message" not in e and "id" not in e
    text = paths.history_file().read_text(encoding="utf-8")
    for word in ("example.com", "https://", "report-q3", "C:/", "sandbox-app", "--short", "private-place", "secret"):
        assert word not in text, word
    assert "季報告" in text   # keep：存一份當時的名字（UTF-8，不是 \\u 跳脫）
    rt.shutdown()


def test_keep_reloads_the_file_and_keeps_the_name_of_a_deleted_tool(tmp_path):
    rt = make(tmp_path, privacy='history = "keep"')
    rt.run_action("report", "ui")
    rt.shutdown()
    paths.history_file().write_text(paths.history_file().read_text(encoding="utf-8") + "不是 JSON\n{\"kind\": \"x\"}\n",
                                    encoding="utf-8")
    text = MINI.replace('id = "report"\ntype = "open"\nlabel = "季報告"\npath = "C:/Users/me/Documents/report-q3.docx"',
                        'id = "report2"\ntype = "open"\nlabel = "別的"\npath = "C:/x.txt"')
    rt2 = make(tmp_path, text=text, privacy='history = "keep"')
    recent = ext(rt2).public()["recent"]
    assert [(e["action"], e["label"]) for e in recent] == [("report", "季報告")]   # 壞掉的兩行跳過
    rt2.shutdown()


def test_off_records_nothing_and_publishes_nothing(tmp_path):
    rt = make(tmp_path, privacy='history = "off"')
    got = capture(rt)
    run_all(rt)
    rt.handle_gesture("pose.thumbs_up", "simulate")
    rt.hub.publish({"type": "miss", "hand": "right", "reason": "too_short", "direction": "up"})
    ext(rt).poll(10.0)
    rt.shutdown()
    assert len(ext(rt).store) == 0 and ext(rt).public()["recent"] == []
    assert not [e for e in got if e["type"] == "history"]
    assert not paths.history_file().exists()


def test_switching_modes_moves_or_deletes_the_file(tmp_path):
    rt = make(tmp_path)
    got = capture(rt)
    rt.run_action("play", "ui")
    old = rt.config
    keep = configmod.parse(MINI + '\n[privacy]\nhistory = "keep"\n')
    rt.apply_config(keep)
    ext(rt).poll(100.0)
    assert len(file_lines()) == 1                      # 這次已經記下的也寫下去
    rt.apply_config(old)                               # 回到「只在這次」：硬碟上的那一份刪掉
    assert not paths.history_file().exists() and len(ext(rt).store) == 1
    rt.apply_config(configmod.parse(MINI + '\n[privacy]\nhistory = "off"\n'))
    assert len(ext(rt).store) == 0
    assert {"type": "history", "op": "clear"}.items() <= next(e for e in got if e.get("op") == "clear").items()
    rt.shutdown()


# ================================================================ 事件紀錄：觸發了、沒執行、沒滑成

def test_gestures_that_ran_were_suppressed_or_were_practice(tmp_path):
    rt = make(tmp_path)
    got = capture(rt)
    rt.handle_gesture("pose.thumbs_up", "gesture", hand="left")
    rt.set_panel("settings")
    rt.ui_visible = True
    rt.handle_gesture("pose.thumbs_up", "gesture", hand="right")
    rt.set_panel("practice")
    rt.handle_gesture("pose.thumbs_up", "gesture")
    rt.set_panel("none")
    rt.handle_gesture("pose.fist", "simulate")
    g = [e for e in ext(rt).store.entries("gesture")]
    assert [(e["result"], e["reason"], e["hand"]) for e in reversed(g)] == [
        ("ran", "", "left"), ("suppressed", "settings", "right"), ("unbound", "", "")]
    adds = [e["entry"] for e in got if e["type"] == "history" and e["op"] == "add" and e["entry"]["kind"] == "gesture"]
    assert adds[1]["why"] == "設定開著：手勢只顯示、不執行"     # 原因的人話：跟 runtime 的 SKIP_WHY 同一句
    assert all(set(a) <= {"id", "t", "kind", "action", "type", "gesture", "hand", "source", "result", "reason",
                          "label", "why", "message"} for a in adds)
    rt.shutdown()


def test_misses_are_kept_only_for_bound_swipes_and_real_reasons(tmp_path):
    rt = make(tmp_path)
    for reason, d in (("too_short", "up"), ("too_early", "up"), ("closed", "up"), ("too_slow", "down"),
                      ("diagonal", "up"), ("exited_early", "left")):
        rt.hub.publish({"type": "miss", "hand": "right", "reason": reason, "direction": d, "distance": 0.7})
    m = ext(rt).store.entries("miss")
    # 往下沒綁：沒滑成也不記；too_early／closed 是平常的手在動
    assert sorted((e["gesture"], e["reason"]) for e in m) == [
        ("motion.swipe_left", "exited_early"), ("motion.swipe_up", "diagonal"), ("motion.swipe_up", "too_short")]
    rt.shutdown()


def test_no_history_tool_stays_out_of_every_list_and_the_log(tmp_path, logbuf):
    rt = make(tmp_path, privacy='history = "keep"')
    rt.run_action("secret", "ui")
    rt.handle_gesture("motion.swipe_left", "simulate")   # 綁到 secret
    rt.handle_gesture("motion.swipe_left", "gesture")
    ext(rt).poll(10.0)
    assert not [e for e in ext(rt).store.entries() if e["action"] == "secret"]
    assert not file_lines()
    out = logbuf.getvalue()
    assert "secret" not in out and "private-place" not in out and "私人網站" not in out
    rt.shutdown()


# ================================================================ 單筆刪、全部清掉（路由）

@pytest.fixture
def keep_client(tmp_path):
    rt = make(tmp_path, privacy='history = "keep"')
    app = create_app(rt, reload_interval=0)
    with TestClient(app, base_url=BASE) as c:
        yield rt, c
    rt.shutdown()


def test_remove_one_entry_then_clear_all(keep_client):
    rt, c = keep_client
    got = capture(rt)
    for aid in ("notes", "report", "play"):
        assert c.post(f"/api/actions/{aid}", headers=auth(), json={}).status_code == 200
    listing = c.get("/api/history/list", headers=auth()).json()
    ids = [e["id"] for e in listing["entries"] if e["kind"] == "action"]
    assert len(ids) == 3 and listing["mode"] == "keep"
    r = c.post("/api/history/remove", headers=auth(), json={"id": ids[1]})
    assert r.status_code == 200
    ext(rt).poll(1e9)
    assert [json.loads(x)["action"] for x in file_lines()] == ["notes", "play"]   # 檔也少那一筆
    assert c.post("/api/history/remove", headers=auth(), json={"id": ids[1]}).status_code == 404
    assert c.post("/api/history/remove", headers=auth(), json={"id": str(ids[0])}).status_code == 422
    assert c.post("/api/history/remove", headers=auth(), json={"id": ids[0], "path": "x"}).status_code == 422
    assert c.post("/api/history/clear", headers=auth(), json={"all": True}).status_code == 422
    assert c.post("/api/history/clear", headers=auth(), json={}).json() == {"ok": True, "entries": 2}
    assert c.get("/api/history/list", headers=auth()).json()["entries"] == []
    assert file_lines() == []
    ops = [e["op"] for e in got if e["type"] == "history"]
    assert ops.count("add") == 3 and "remove" in ops and ops[-1] == "clear"
    assert {"type": "history", "op": "remove", "id": ids[1]}.items() <= next(e for e in got if e.get("op") == "remove").items()


def test_history_routes_need_the_token(keep_client):
    _rt, c = keep_client
    assert c.get("/api/history/list").status_code == 403
    assert c.post("/api/history/clear", json={}, headers={"Content-Type": "application/json"}).status_code == 403


def test_state_carries_recent_actions_and_the_privacy_switches(keep_client):
    rt, c = keep_client
    c.post("/api/actions/notes", headers=auth(), json={})
    rt.handle_gesture("pose.thumbs_up", "simulate")
    st = c.get("/api/state", headers=auth()).json()["history"]
    assert st["mode"] == "keep" and st["show_recent"] is True and st["log_actions"] is True
    # 「最近」只有用過的工具（叫出、收起、打開一顆球不算）
    assert [e["action"] for e in st["recent"]] == ["play", "notes"]
    assert st["onboarding"] == {"show": False, "state": "new", "step": 0}


# ================================================================ log 只寫 id

def test_log_lines_carry_ids_not_names_urls_paths_or_arguments(tmp_path, logbuf):
    """8.1 的測試：用種子設定跑一輪（＋一份有網址、檔案、指令的），log 的每一行過檢查：不含任何 label／url／path。"""
    seed = configmod.parse(SEED.read_text(encoding="utf-8"))
    rt = Runtime(seed, DryRunPlatform(), token=TOKEN, port=PORT, home=tmp_path, gestures_dir=tmp_path / "g")
    words = set()
    for a in seed.actions.values():
        if a.type in ("menu", "ui"):
            continue
        rt.run_action(a.id, "ui")
        if not a.builtin:
            words |= {a.label, a.url, a.path} - {""}
    rt.shutdown()
    rt = make(tmp_path)
    run_all(rt)
    rt.set_panel("settings")
    rt.ui_visible = True
    rt.handle_gesture("pose.ok", "gesture", hand="right")   # 綁到 notes：被略過那一行
    logging.getLogger("gesture_toy.test").warning("讀不到 %s：%s", "C:/Users/me/Documents/report-q3.docx",
                                                  "https://example.com/notes/today")
    rt.shutdown()
    out = logbuf.getvalue()
    assert "動作 notes（url，來源 ui）" in out and "動作 status（command，來源 ui）" in out   # id 照寫
    assert "‹網址›" in out and "‹路徑›" in out
    for line in out.splitlines():
        for w in CONTENTS + tuple(words):
            assert w not in line, (w, line)


def test_log_actions_false_writes_no_activity_and_hides_ids_in_errors(tmp_path, logbuf):
    rt = make(tmp_path, privacy="log_actions = false")
    run_all(rt)
    rt.handle_gesture("pose.thumbs_up", "simulate")
    logging.getLogger("gesture_toy.actions").error("動作 %s 失敗", "notes")
    rt.shutdown()
    out = logbuf.getvalue()
    assert "[dry-run]" not in out and "動作 notes（" not in out and "被略過" not in out
    assert "動作 ‹動作› 失敗" in out
    for aid in ("notes", "report", "status", "play"):
        assert not re.search(rf"(?<![\w.-]){aid}(?![\w-])", out), aid
    assert len(ext(rt).store) > 0   # log 不寫不等於不記：「最近」照常


def test_history_off_also_keeps_the_log_quiet(tmp_path, logbuf):
    rt = make(tmp_path, privacy='history = "off"')
    run_all(rt)
    rt.shutdown()
    assert "動作 notes" not in logbuf.getvalue() and "[dry-run]" not in logbuf.getvalue()


def test_exceptions_in_the_log_are_scrubbed_too(tmp_path, logbuf):
    make(tmp_path).shutdown()
    try:
        raise OSError("找不到 C:/Users/me/Documents/report-q3.docx（季報告）")
    except OSError:
        logging.getLogger("gesture_toy.actions").exception("動作 %s 失敗", "report")
    out = logbuf.getvalue()
    assert "動作 report 失敗" in out and "Traceback" in out
    assert "report-q3" not in out and "季報告" not in out and "‹路徑›" in out


def test_setup_logging_puts_the_redactor_on_every_handler(tmp_path):
    from gesture_toy import __main__ as main

    handlers = main._setup_logging(tmp_path, False)
    assert handlers and all(history.REDACTOR in h.filters for h in handlers)
    assert any(isinstance(h, logging.FileHandler) and Path(h.baseFilename) == tmp_path / "logs" / "gesture-toy.log"
               for h in handlers)


# ================================================================ 清除紀錄與 log

def test_purge_empties_history_usage_and_the_log_files_while_running(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    fh = logging.handlers.RotatingFileHandler(logs / "gesture-toy.log", maxBytes=1_000_000, backupCount=2,
                                              encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(message)s"))
    root = logging.getLogger()
    root.addHandler(fh)
    level = root.level
    root.setLevel(logging.INFO)
    try:
        rt = make(tmp_path, privacy='history = "keep"')
        app = create_app(rt, reload_interval=0)
        run_all(rt)
        ext(rt).poll(10.0)
        (logs / "gesture-toy.log.1").write_text("舊的 log\n", encoding="utf-8")
        (logs / "crash.txt").write_text("crash\n", encoding="utf-8")
        (logs / "notes.txt").write_text("不是我們的\n", encoding="utf-8")
        paths.usage_file().write_text('{"notes": [1]}', encoding="utf-8")
        assert "動作 notes" in (logs / "gesture-toy.log").read_text(encoding="utf-8")
        with TestClient(app, base_url=BASE) as c:
            assert c.post("/api/history/purge", headers=auth(), json={"keep": "logs"}).status_code == 422
            r = c.post("/api/history/purge", headers=auth(), json={})
        assert r.status_code == 200 and r.json()["entries"] == 4 and r.json()["logs"] == 3
        fh.flush()
        text = (logs / "gesture-toy.log").read_text(encoding="utf-8")
        assert "動作 notes" not in text and "清除紀錄與 log" in text   # 開著的那一個截成 0、之後照常寫
        assert not (logs / "gesture-toy.log.1").exists() and not (logs / "crash.txt").exists()
        assert (logs / "notes.txt").exists()                              # 別人的檔不碰
        assert not paths.usage_file().exists()
        assert file_lines() == [] and len(ext(rt).store) == 0
        logging.getLogger("gesture_toy.test").info("之後還寫得進去")
        fh.flush()
        assert "之後還寫得進去" in (logs / "gesture-toy.log").read_text(encoding="utf-8")
        rt.shutdown()
    finally:
        root.removeHandler(fh)
        fh.close()
        root.setLevel(level)


# ================================================================ 首次導覽

def test_onboarding_shows_only_for_a_fresh_config_folder(tmp_path):
    seed = Runtime(configmod.parse(SEED.read_text(encoding="utf-8")), DryRunPlatform(), token=TOKEN, port=PORT,
                   home=tmp_path, gestures_dir=tmp_path / "g")
    assert ext(seed).public()["onboarding"]["show"] is True
    old = Runtime(configmod.load(V030), DryRunPlatform(), token=TOKEN, port=PORT, home=tmp_path,
                  gestures_dir=tmp_path / "g")
    assert ext(old).public()["onboarding"]["show"] is False     # 升級的人不會被打斷
    ext(seed).guide("open")
    ext(seed).guide("step", 2)
    assert json.loads(paths.onboarding_file().read_text(encoding="utf-8"))["state"] == "started"
    assert history.Onboarding(paths.onboarding_file()).due(fresh=False)     # 走到一半關掉：下次接著出現
    assert ext(seed).guide("done") == {"show": False, "state": "done", "step": 2}
    assert not history.Onboarding(paths.onboarding_file()).due(fresh=True)
    assert not paths.onboarding_file().with_name("onboarding.json.tmp").exists()
    seed.shutdown()
    old.shutdown()


def test_onboarding_shows_gestures_but_does_not_run_them(tmp_path):
    rt = make(tmp_path)
    got = capture(rt)
    ext(rt).guide("open")
    rt.handle_gesture("pose.thumbs_up", "gesture")
    g = [e for e in got if e["type"] == "gesture"][-1]
    assert g["suppressed"] == "onboarding" and g["why"] == "導覽開著：手勢只顯示、不執行"
    rt.handle_gesture("pose.thumbs_up", "simulate")   # 「試試」照舊
    ext(rt).guide("close")
    rt.handle_gesture("pose.thumbs_up", "gesture")
    rt.executor.shutdown(wait=True)
    assert [e["source"] for e in got if e["type"] == "action"] == ["simulate", "gesture"]
    rt.shutdown()


def test_onboarding_lets_go_when_the_page_is_gone(tmp_path):
    rt = make(tmp_path)
    ext(rt).guide("open")
    start = ext(rt).guiding
    ext(rt).poll(start + 1)
    assert ext(rt).guiding               # 沒有網頁連著：再等一下
    ext(rt).poll(start + 1 + history.GUIDE_ALONE + 1)
    assert not ext(rt).guiding
    rt.shutdown()


def test_onboarding_route_only_takes_fixed_words(keep_client):
    _rt, c = keep_client
    assert c.post("/api/history/onboarding", headers=auth(), json={"op": "rm -rf"}).status_code == 422
    assert c.post("/api/history/onboarding", headers=auth(), json={"op": "step", "step": 9}).status_code == 422
    assert c.post("/api/history/onboarding", headers=auth(), json={"op": "step", "step": True}).status_code == 422
    assert c.post("/api/history/onboarding", headers=auth(), json={"op": "done", "path": "x"}).status_code == 422
    r = c.post("/api/history/onboarding", headers=auth(), json={"op": "skip"})
    assert r.status_code == 200 and r.json()["state"] == "skipped"


def test_onboarding_fits_in_a_minute():
    """5.1：四張卡、≤ 60 秒（每一張的預算寫在 onboarding.js 的 SECONDS；e2e 另外量真的走一次）。"""
    js = (ROOT / "gesture_toy" / "web" / "onboarding.js").read_text(encoding="utf-8")
    m = re.search(r"const SECONDS = \[([\d,\s]+)\]", js)
    seconds = [int(x) for x in m.group(1).split(",")]
    assert len(seconds) == history.ONBOARDING_STEPS == 4 and sum(seconds) <= 60


# ================================================================ 不是我要的

def _params(rt: Runtime) -> dict:
    return {g["id"]: g.get("params", {}) for g in rt.gestures_public()["gestures"]}


def test_fixes_for_a_swipe_a_pose_a_hand_and_two_hands(tmp_path):
    rt = make(tmp_path)
    cfg, p = rt.config, _params(rt)
    swipe = {f["kind"]: f for f in history.fixes(cfg, "motion.swipe_up", "right", p["motion.swipe_up"])}
    assert swipe["dull"]["ops"] == [{"op": "set_section", "section": "gestures", "values": {"sensitivity": "normal"}}]
    assert "四個滑動" in swipe["dull"]["note"]
    assert swipe["unbind"]["ops"] == [{"op": "set_bindings", "bindings": {"motion.swipe_up": None}}]
    hands = [f for f in history.fixes(cfg, "motion.swipe_up", "right", p["motion.swipe_up"]) if f["kind"] == "hand"]
    assert [f["ops"][0]["bindings"] for f in hands] == [
        {"motion.swipe_up": None, "left.motion.swipe_up": "ui.show"},
        {"motion.swipe_up": None, "right.motion.swipe_up": "ui.show"}]
    pose = {f["kind"]: f for f in history.fixes(cfg, "pose.thumbs_up", None, p["pose.thumbs_up"])}
    assert pose["dull"]["ops"][0]["op"] == "set_gesture_params" and pose["dull"]["ops"][0]["gesture"] == "pose.thumbs_up"
    ok = history.fixes(cfg, "pose.ok", "right", p["pose.ok"])       # 只綁右手的：沒有「只認一隻手」
    assert [f["kind"] for f in ok] == ["dull", "unbind"] and ok[-1]["ops"][0]["bindings"] == {"right.pose.ok": None}
    assert history.fixes(cfg, "pose.ok", "left", p["pose.ok"]) == []  # 左手比的 OK 沒有綁
    both = history.fixes(cfg, "two.both_open", None, p["two.both_open"])
    assert "hand" not in [f["kind"] for f in both]
    strict = configmod.parse(MINI + '\n[gestures]\nsensitivity = "strict"\n')
    assert "dull" not in [f["kind"] for f in history.fixes(strict, "motion.swipe_up", None, p["motion.swipe_up"])]
    rt.shutdown()


def test_every_fix_goes_through_the_settings_validator(tmp_path):
    """「不是我要的」的每一種修改都是普通的設定修改：同一個驗證器、寫完綁定真的變了。"""
    rt = make(tmp_path)
    p = _params(rt)
    for gesture, hand in (("motion.swipe_up", "right"), ("pose.thumbs_up", None), ("pose.ok", "right"),
                          ("two.both_open", None)):
        for fix in history.fixes(rt.config, gesture, hand, p[gesture]):
            path = tmp_path / f"cfg-{gesture}-{fix['kind']}-{fix.get('hand', '')}.toml"
            path.write_text(MINI, encoding="utf-8")
            st = settings.Store(path)
            new = st.apply(fix["ops"], st.rev())
            if fix["kind"] == "unbind":
                assert new.resolve_binding(gesture, hand) is None
            elif fix["kind"] == "hand":
                other = "left" if fix["hand"] == "right" else "right"
                assert new.resolve_binding(gesture, fix["hand"]) and new.resolve_binding(gesture, other) is None
            else:
                assert new != rt.config
    rt.shutdown()


def test_list_route_gives_fixes_for_the_gestures_in_the_log(keep_client):
    rt, c = keep_client
    rt.handle_gesture("pose.thumbs_up", "simulate", hand="left")
    rt.hub.publish({"type": "miss", "hand": "right", "reason": "too_short", "direction": "up"})
    listing = c.get("/api/history/list", headers=auth()).json()
    assert set(listing["fixes"]) == {"left|pose.thumbs_up", "right|motion.swipe_up"}
    assert [f["kind"] for f in listing["fixes"]["left|pose.thumbs_up"]] == ["dull", "hand", "hand", "unbind"]


def test_usage_and_log_switches_have_one_answer():
    P = history.PrivacyConfig
    assert history.usage_allowed(P()) and not history.usage_allowed(P(history="off"))
    assert not history.usage_allowed(P(usage=False))
    assert history.logs_actions(P()) and not history.logs_actions(P(log_actions=False))
    assert not history.logs_actions(P(history="off"))


def test_redaction_keeps_ids_and_whole_words_only(tmp_path):
    """參數 ``log``、``status`` 只換掉整個字（``catalog``、``repo-status`` 照寫）；動作 id 就算跟參數同一個字也照寫。"""
    text = MINI + '''
[[actions]]
id = "repo-log"
type = "command"
label = "最近的提交"
argv = ["git", "log", "--oneline"]
'''
    rt = make(tmp_path, text=text)
    r = history.REDACTOR
    assert r.scrub("catalog dialog git log --oneline repo-status") == "catalog dialog git ‹參數› ‹參數› repo-status"
    rec = logging.LogRecord("gesture_toy.actions", logging.INFO, __file__, 1, "動作 %s（%s）", ("status", "command"), None)
    assert r.filter(rec) and rec.getMessage() == "動作 status（command）"
    rec = logging.LogRecord("gesture_toy.x", logging.INFO, __file__, 1, "%s", ("最近的提交 在 C:/work/sandbox-app",), None)
    assert r.filter(rec) and rec.getMessage() == "‹名字› 在 ‹路徑›"
    rt.shutdown()
