"""我的東西（P9）：票、檔名、@files/、複製或只連過去、上限、會執行的檔、下載標記、拿掉與 .trash、匯出匯入、拖放（v040-experience.md 7.8）。

全部在 dry-run：不開真的選檔視窗（``rt.pick_path`` 換成假的）、不開真的檔、不執行任何東西。路徑一律有中文（7.1、契約 1.2）。
"""

from __future__ import annotations

import datetime as dt
import io
import json
import logging
import os
import sys
import types
import zipfile
from pathlib import Path

import pytest

from gesture_toy import config as configmod
from gesture_toy import myfiles, paths
from gesture_toy.config import ConfigError
from gesture_toy.myfiles import (FILES_PREFIX, MyFilesError, Tickets, copy_file, is_exec, kind_icon, make_ref, read_zip,
                                 resolve, safe_name, split_ref)
from gesture_toy.platform import motw

from conftest import BASE, TOKEN, V030, auth

ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------- fixture：跟真的啟動一樣讀你自己的設定檔

@pytest.fixture
def app(isolated_home, platform):
    from fastapi.testclient import TestClient

    from gesture_toy.runtime import Runtime
    from gesture_toy.server import create_app

    paths.user_config().parent.mkdir(parents=True, exist_ok=True)
    paths.user_config().write_bytes(V030.read_bytes())
    cfg = configmod.load(paths.ensure_user_config().path)
    rt = Runtime(cfg, platform, token=TOKEN, port=8765, home=isolated_home)
    events: list[dict] = []
    rt.hub.listen(lambda ev: events.append(ev) if ev.get("type") == "myfiles" else None)
    with TestClient(create_app(rt, reload_interval=0), base_url=BASE) as c:
        c.rt = rt
        c.ext = rt.ext["myfiles"]
        c.events = events
        yield c
    rt.shutdown()


@pytest.fixture
def docs(tmp_path):
    """使用者自己的資料夾（中文、有空白）：選檔視窗會選到這裡的檔。"""
    d = tmp_path / "使用者 小明" / "文件"
    d.mkdir(parents=True)
    return d


def pick(c, path: Path, kind: str = "file") -> dict:
    c.rt.pick_path = lambda _k: str(path)
    r = c.post("/api/myfiles/pick", headers=auth(), json={"kind": kind})
    assert r.status_code == 200, r.text
    return r.json()


def rev(c) -> str:
    return c.get("/api/settings", headers=auth()).json()["rev"]


def put_open(c, aid: str, path: str, **extra) -> None:
    action = {"id": aid, "type": "open", "label": "報告", "path": path, **extra}
    r = c.post("/api/settings/apply", headers=auth(), json={"rev": rev(c), "ops": [{"op": "put_action", "action": action}]})
    assert r.status_code == 200, r.text


def add_copy(c, src: Path, aid: str = "my-report", **body) -> dict:
    t = pick(c, src)
    r = c.post("/api/myfiles/add", headers=auth(), json={"ticket": t["ticket"], "id": aid, **body})
    assert r.status_code == 200, r.text
    got = r.json()
    put_open(c, aid, got["path"], source=got["source"])
    return got


def part_files(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.name.startswith(myfiles.PART_PREFIX)]


# ---------------------------------------------------------------- 檔名（7.6）

@pytest.mark.parametrize("raw, want", [
    ("..\\..\\x", "x"),
    ("../../etc/passwd", "passwd"),
    ("CON.txt", "_CON.txt"),
    ("nul", "_nul"),
    ("Com3.tar.gz", "_Com3.tar.gz"),
    ("報告.docx...", "報告.docx"),
    ("  報告 .docx . . ", "報告 .docx"),
    ("a\x00b\x1fc.txt", "abc.txt"),
    ("發票\u202egpj.exe", "發票gpj.exe"),          # 看不見的方向字元（假裝成 .jpg 的 .exe）拿掉
    ('what?<is>:"this"|*.md', "whatisthis.md"),
    ("..", "file"),
    ("", "file"),
    (".gt-part-x.tmp", "_.gt-part-x.tmp"),
])
def test_safe_name_cleans_paths_controls_reserved_names_and_trailing_dots(raw, want):
    assert safe_name(raw) == want
    assert safe_name(want) == want   # 洗過的再洗一次不變（@files/ 的檢查靠這個）


def test_safe_name_keeps_chinese_and_caps_at_120_characters_with_the_extension():
    long = "很長的檔名" * 60 + ".pdf"   # 304 字
    got = safe_name(long)
    assert len(got) == myfiles.MAX_NAME and got.endswith(".pdf") and got.startswith("很長的檔名")
    assert safe_name("期末報告（最終版）.docx") == "期末報告（最終版）.docx"


# ---------------------------------------------------------------- @files/ 參照與驗證器

def test_files_refs_resolve_only_inside_the_files_folder(isolated_home):
    assert split_ref("@files/my-report/報告.docx") == ("my-report", "報告.docx")
    p = resolve("@files/my-report/報告.docx")
    assert p == paths.files_dir() / "my-report" / "報告.docx"
    for bad in ("@files/../actions.toml", "@files/a/../../actions.toml", "@files/my-report", "@files/a/b/c.txt",
                "@files/My-Report/x.txt", "@files/a./x.txt", "@files/.trash/x.txt", "@files/a/x.txt:Zone.Identifier",
                "@files/a/CON", "@files/a/x.txt.", "@files//x.txt", "@files\\a\\x.txt"):
        with pytest.raises(ValueError):
            resolve(bad)
    assert myfiles.ref_problem("@files/my-report/報告.docx") is None
    assert "不能有 .." in myfiles.ref_problem("@files/../actions.toml")


def _one_open(path: str) -> str:
    return f'[[actions]]\nid = "my-report"\ntype = "open"\nlabel = "報告"\npath = {json.dumps(path, ensure_ascii=False)}\n'


def test_the_validator_rejects_files_refs_that_leave_the_folder():
    with pytest.raises(ConfigError) as e:
        configmod.parse(_one_open("@files/../actions.toml"))
    assert "id='my-report'.path" in str(e.value) and ".." in str(e.value)
    with pytest.raises(ConfigError):
        configmod.parse(_one_open("@files/x/..\\..\\secret.txt"))
    cfg = configmod.parse(_one_open("@files/my-report/報告.docx"))
    a = cfg.action("my-report")
    assert a.path == "@files/my-report/報告.docx"
    assert a.detail() == "我的東西：報告.docx"   # 畫面上不出現 @files/ 這種內部寫法
    # 一般的路徑照舊（只連過去）
    assert configmod.parse(_one_open("C:/Users/me/Documents/報告.docx")).action("my-report").detail().endswith("報告.docx")


def test_expand_path_turns_a_files_ref_into_the_copy_in_appdata(isolated_home):
    got = configmod.expand_path("@files/my-report/報告.docx")
    assert Path(got) == paths.files_dir() / "my-report" / "報告.docx"
    with pytest.raises(ValueError):
        configmod.expand_path("@files/../actions.toml")


# ---------------------------------------------------------------- 票（7.6、7.8）

def test_tickets_are_single_use_expire_and_are_bound_to_one_purpose(tmp_path):
    now = [100.0]
    t = Tickets(ttl=300, clock=lambda: now[0])
    tok = t.issue(tmp_path, "file", "file", "file")
    assert t.peek(tok).path == tmp_path            # 看不算用
    assert t.take(tok).path == tmp_path
    with pytest.raises(MyFilesError) as e:
        t.take(tok)                                  # 用過的
    assert e.value.status == 410
    with pytest.raises(MyFilesError) as e:
        t.take(None)                                 # 沒有票
    assert e.value.code == "ticket"
    with pytest.raises(MyFilesError):
        t.take("C:/Users/me/Documents/報告.docx")   # 路徑不是票
    tok = t.issue(tmp_path, "file", "file", "file")
    with pytest.raises(MyFilesError):
        t.take(tok, "import")                        # 給別的事用的
    now[0] += 301
    with pytest.raises(MyFilesError) as e:
        t.take(tok)                                  # 過期的
    assert e.value.status == 410


ROUTE_BODIES = {
    "/api/myfiles/pick": {"kind": "file"},
    "/api/myfiles/add": {"ticket": "x" * 24, "id": "my-report", "exec_ok": False},
    "/api/myfiles/cancel": {"id": "my-report"},
    "/api/myfiles/replace": {"id": "my-report", "ticket": "x" * 24, "rev": "r", "exec_ok": False},
    "/api/myfiles/remove": {"id": "my-report", "rev": "r", "delete_copy": False},
    "/api/myfiles/reveal": {},
    "/api/myfiles/clean": {},
    "/api/myfiles/trash/empty": {},
    "/api/myfiles/import/preview": {"ticket": "x" * 24},
    "/api/myfiles/import/apply": {"ticket": "x" * 24, "rev": "r", "files": [], "big_ok": False},
}


def test_no_myfiles_route_accepts_a_path_from_the_request(app):
    """每一條 POST 只收寫明的欄位：多了 path、source、file 這種欄位一律 422，連看都不看。"""
    posts = {f"/api/myfiles{p}" for m, p, _w in myfiles.MyFilesExt.ROUTES if "POST" in m}
    assert posts == set(ROUTE_BODIES)
    for route, body in ROUTE_BODIES.items():
        for key in ("path", "source", "file", "dest"):
            r = app.post(route, headers=auth(), json={**body, key: "C:/Users/me/Documents/報告.docx"})
            assert r.status_code == 422, (route, key, r.text)
            assert r.json()["code"] == "fields"
    # 「add」的形狀釘住：沒有任何一個欄位是路徑
    r = app.post("/api/myfiles/add", headers=auth(), json={"path": "C:/x.txt", "id": "my-report"})
    assert r.status_code == 422


def test_routes_need_the_token(app):
    for m, p, _w in myfiles.MyFilesExt.ROUTES:
        r = app.request(m[0], f"/api/myfiles{p}", headers={"Content-Type": "application/json"}, content=b"{}")
        assert r.status_code == 403, p


def test_add_refuses_without_a_ticket_with_a_used_one_and_with_a_stale_one(app, docs):
    src = docs / "報告.docx"
    src.write_bytes(b"docx")
    r = app.post("/api/myfiles/add", headers=auth(), json={"id": "my-report"})
    assert r.status_code == 422 and r.json()["code"] == "ticket"
    t = pick(app, src)
    assert app.post("/api/myfiles/add", headers=auth(), json={"ticket": t["ticket"], "id": "my-report"}).status_code == 200
    r = app.post("/api/myfiles/add", headers=auth(), json={"ticket": t["ticket"], "id": "my-report"})
    assert r.status_code == 410
    t = pick(app, src)
    app.ext.tickets.clock = lambda: 10 ** 9   # 5 分鐘過去了
    r = app.post("/api/myfiles/add", headers=auth(), json={"ticket": t["ticket"], "id": "my-report"})
    assert r.status_code == 410


# ---------------------------------------------------------------- 複製（中文路徑、中文檔名）

def test_pick_then_copy_a_chinese_named_file_into_appdata_and_open_it_by_id(app, docs, platform):
    src = docs / "期末 報告.docx"
    src.write_bytes(b"\x50\x4b" + "內容".encode("utf-8") * 1000)
    t = pick(app, src)
    assert t["name"] == "期末 報告.docx" and t["size"] == src.stat().st_size and t["kind"] == "file"
    assert t["suggest"] == "copy" and not t["exec"] and t["icon"] == "note" and t["path"] == str(src)
    r = app.post("/api/myfiles/add", headers=auth(), json={"ticket": t["ticket"], "id": "my-report"})
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["path"] == "@files/my-report/期末 報告.docx" and got["source"] == str(src)
    copy = paths.files_dir() / "my-report" / "期末 報告.docx"
    assert copy.read_bytes() == src.read_bytes()
    assert not part_files(paths.files_dir())
    ops = [o for o in app.events if o["op"] in ("progress", "done")]
    assert ops and {k: v for k, v in ops[-1].items() if k != "ts"} == {
        "type": "myfiles", "op": "done", "id": "my-report", "done": src.stat().st_size, "total": src.stat().st_size}
    assert not [c for c in platform.calls if c[0] in ("open", "command")], "加的時候絕不開、不執行"
    put_open(app, "my-report", got["path"], source=got["source"])
    src.unlink()   # 原本的檔搬走了：這裡還是打得開
    r = app.post("/api/actions/my-report", headers=auth(), json={})
    assert r.status_code == 200 and r.json()["ok"], r.text
    assert platform.calls[-1] == ("open", str(copy))


def test_link_only_keeps_the_original_path_and_copies_nothing(app, docs):
    src = docs / "常用清單.xlsx"
    src.write_bytes(b"x")
    t = pick(app, src)
    put_open(app, "list", t["path"])   # 「只連過去」＝精靈直接寫原本的路徑（設定畫面的寫入）
    assert not paths.files_dir().exists() or not any(paths.files_dir().rglob("*"))
    assert app.rt.config.action("list").path == str(src)
    listing = app.get("/api/myfiles/state", headers=auth()).json()
    item = next(i for i in listing["items"] if i["id"] == "list")
    assert item["mode"] == "link" and item["name"] == "常用清單.xlsx" and item["kind"] == "grid"


def test_a_folder_is_only_linked_never_copied(app, docs):
    t = pick(app, docs, kind="folder")
    assert t["kind"] == "folder" and not t["can_copy"] and t["suggest"] == "link" and t["icon"] == "folder"
    r = app.post("/api/myfiles/add", headers=auth(), json={"ticket": t["ticket"], "id": "docs"})
    assert r.status_code == 422 and r.json()["code"] == "folder"


def test_a_second_tool_with_the_same_folder_name_gets_its_own_folder(app, docs):
    a = docs / "a.txt"
    a.write_text("a", encoding="utf-8")
    add_copy(app, a, "notes")
    # 把 notes 改名成 notes2：它的檔還在 files/notes/；新的 notes 不能蓋過去
    snap = app.get("/api/settings", headers=auth()).json()
    raw = next(x for x in snap["actions"] if x["id"] == "notes")
    r = app.post("/api/settings/apply", headers=auth(), json={"rev": snap["rev"], "ops": [
        {"op": "put_action", "action": {**raw, "id": "notes2"}, "rename_from": "notes"}]})
    assert r.status_code == 200, r.text
    b = docs / "b.txt"
    b.write_text("b", encoding="utf-8")
    t = pick(app, b)
    got = app.post("/api/myfiles/add", headers=auth(), json={"ticket": t["ticket"], "id": "notes"}).json()
    assert got["path"] == "@files/notes-2/b.txt"
    assert (paths.files_dir() / "notes" / "a.txt").read_text(encoding="utf-8") == "a"


# ---------------------------------------------------------------- 上限、空間、取消

def test_big_files_warn_huge_ones_default_to_link_and_too_big_ones_are_refused(app, docs, monkeypatch):
    src = docs / "影片.mp4"
    src.write_bytes(b"0" * 3000)
    monkeypatch.setattr(myfiles, "WARN_BYTES", 1000)
    monkeypatch.setattr(myfiles, "LINK_BYTES", 2000)
    t = pick(app, src)
    assert t["big"] and t["suggest"] == "link" and t["can_copy"] and t["icon"] == "video"
    monkeypatch.setattr(myfiles, "MAX_COPY", 2500)
    t = pick(app, src)
    assert t["too_big"] and not t["can_copy"]
    r = app.post("/api/myfiles/add", headers=auth(), json={"ticket": t["ticket"], "id": "movie"})
    assert r.status_code == 413 and r.json()["code"] == "too_big"
    assert not (paths.files_dir() / "movie").exists()


def test_not_enough_space_is_said_before_copying_and_keeps_the_ticket(app, docs, monkeypatch):
    src = docs / "大檔.bin"
    src.write_bytes(b"1" * 4096)
    monkeypatch.setattr(myfiles, "free_bytes", lambda _p: 1024)
    t = pick(app, src)
    r = app.post("/api/myfiles/add", headers=auth(), json={"ticket": t["ticket"], "id": "big"})
    assert r.status_code == 507 and "空間不夠" in r.json()["error"]
    assert not (paths.files_dir() / "big").exists()
    monkeypatch.setattr(myfiles, "free_bytes", lambda _p: None)
    assert app.post("/api/myfiles/add", headers=auth(), json={"ticket": t["ticket"], "id": "big"}).status_code == 200


def test_cancelling_halfway_leaves_no_half_file(tmp_path, monkeypatch):
    monkeypatch.setattr(myfiles, "CHUNK", 1024)
    src = tmp_path / "來源.bin"
    src.write_bytes(os.urandom(10 * 1024))
    dst = tmp_path / "我的東西" / "x"
    import threading

    cancel = threading.Event()
    with pytest.raises(myfiles.Cancelled):
        copy_file(src, dst, "來源.bin", cancel=cancel, progress=lambda done, total: cancel.set() if done >= 3072 else None)
    assert list(dst.iterdir()) == []
    with pytest.raises(MyFilesError) as e:   # 讀到一半發現超過上限（檔案在複製時變大）也一樣
        copy_file(src, dst, "來源.bin", limit=4096)
    assert e.value.code == "too_big" and list(dst.iterdir()) == []


def test_cancel_route_stops_a_running_copy(app, docs, monkeypatch):
    monkeypatch.setattr(myfiles, "CHUNK", 1024)
    src = docs / "慢.bin"
    src.write_bytes(b"z" * 8192)
    t = pick(app, src)
    seen = []

    def on(ev):
        if ev.get("type") == "myfiles" and ev["op"] == "progress" and not seen:
            seen.append(ev)
            assert app.ext.cancel({"id": "slow"})["cancelled"]
    app.rt.hub.listen(on)
    monkeypatch.setattr(myfiles, "PROGRESS_EVERY", 0.0)
    r = app.post("/api/myfiles/add", headers=auth(), json={"ticket": t["ticket"], "id": "slow"})
    assert r.status_code == 409 and r.json()["code"] == "cancelled"
    assert not (paths.files_dir() / "slow" / "慢.bin").exists() and not part_files(paths.files_dir())
    assert app.events[-1]["op"] == "error"


# ---------------------------------------------------------------- 會執行的檔案、下載標記

@pytest.mark.parametrize("name", ["setup.exe", "run.bat", "x.cmd", "a.ps1", "捷徑.lnk", "s.vbs", "s.js", "i.msi", "r.reg"])
def test_executables_and_scripts_are_on_the_list(name):
    assert is_exec(name) and is_exec(name.upper()) and kind_icon(name) == "terminal"


def test_copying_an_executable_needs_the_extra_confirmation_and_never_runs_it(app, docs, platform):
    src = docs / "安裝程式.exe"
    src.write_bytes(b"MZ" + b"\0" * 64)
    t = pick(app, src)
    assert t["exec"] and t["suggest"] == "link" and t["icon"] == "terminal"
    r = app.post("/api/myfiles/add", headers=auth(), json={"ticket": t["ticket"], "id": "setup"})
    assert r.status_code == 422 and r.json()["code"] == "exec" and "我知道這是一個程式" in r.json()["error"]
    assert not (paths.files_dir() / "setup").exists()
    r = app.post("/api/myfiles/add", headers=auth(), json={"ticket": t["ticket"], "id": "setup", "exec_ok": True})
    assert r.status_code == 200   # 票還在：勾了再按一次就好
    assert (paths.files_dir() / "setup" / "安裝程式.exe").read_bytes() == src.read_bytes()
    assert not [c for c in platform.calls if c[0] in ("open", "command")]


def test_the_mark_of_the_web_travels_with_the_copy(tmp_path):
    """在 Linux 上假裝是 Windows：「檔名:Zone.Identifier」是旁邊的一個普通檔，剛好拿來驗 motw 搬了什麼。"""
    src = tmp_path / "下載的.exe"
    src.write_bytes(b"MZ")
    zone = b"[ZoneTransfer]\r\nZoneId=3\r\nHostUrl=https://example.com/x.exe\r\n"
    (tmp_path / ("下載的.exe" + motw.STREAM)).write_bytes(zone)
    dst = tmp_path / "copy.exe"
    dst.write_bytes(b"MZ")
    assert motw.read(src, system="nt") == zone
    assert motw.copy(src, dst, system="nt")
    assert (tmp_path / ("copy.exe" + motw.STREAM)).read_bytes() == zone
    assert motw.read(src, system="posix") is None and not motw.copy(src, dst, system="posix")
    assert not motw.copy(tmp_path / "沒有標記.txt", dst, system="nt")


def test_copy_file_stamps_the_mark_on_the_temp_file_before_renaming(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(motw, "copy", lambda s, d: calls.append((Path(s), Path(d), Path(d).exists())))
    src = tmp_path / "a.exe"
    src.write_bytes(b"MZ")
    final = copy_file(src, tmp_path / "out", "a.exe")
    assert calls == [(src, calls[0][1], True)]
    assert calls[0][1].name.startswith(myfiles.PART_PREFIX) and calls[0][1].parent == final.parent


# ---------------------------------------------------------------- 找不到檔案

def test_a_missing_copy_is_reported_before_pressing_and_pressing_it_is_skipped_not_an_error(app, docs, platform):
    src = docs / "報告.docx"
    src.write_bytes(b"x")
    got = add_copy(app, src)
    assert app.ext.check_missing() == ()
    resolve(got["path"]).unlink()   # 有人從資料夾把那一份刪了
    assert app.ext.check_missing() == ("my-report",)
    assert app.events[-1]["op"] == "missing" and app.events[-1]["ids"] == ["my-report"]
    assert app.get("/api/state", headers=auth()).json()["myfiles"]["missing"] == ["my-report"]
    r = app.post("/api/actions/my-report", headers=auth(), json={}).json()
    assert not r["ok"] and r["skipped"] and r["message"] == myfiles.MISSING_TEXT
    assert not [c for c in platform.calls if c[0] == "open"]


def test_a_missing_linked_file_is_listed_too_on_a_real_platform(app, docs):
    put_open(app, "gone", str(docs / "不在了.pdf"))
    app.ext.check_links = True   # dry-run 的範例路徑都是假的，平常不看
    assert "gone" in app.ext.missing_ids()
    put_open(app, "unc", "\\\\server\\share\\x.pdf")   # 網路上的不看（可能卡很久）
    assert "unc" not in app.ext.missing_ids()


# ---------------------------------------------------------------- 拿掉、.trash、還原備份、換成新的版本

def test_remove_asks_about_the_copy_trash_keeps_it_and_restoring_a_backup_brings_it_back(app, docs, platform):
    src = docs / "報告.docx"
    src.write_bytes(b"v1")
    got = add_copy(app, src)
    copy = resolve(got["path"])
    backups_before = {b["name"] for b in app.get("/api/settings", headers=auth()).json()["backups"]}
    r = app.post("/api/myfiles/remove", headers=auth(), json={"id": "my-report", "rev": rev(app), "delete_copy": True})
    assert r.status_code == 200 and r.json()["trashed"]
    assert app.rt.config.action("my-report") is None and not copy.exists()
    trashed = list((paths.files_dir() / ".trash").rglob("報告.docx"))
    assert len(trashed) == 1 and trashed[0].parent.name == "my-report"
    # 還原拿掉之前的那一份備份：設定又指到它 → 自己從 .trash 搬回來、打得開
    snap = app.get("/api/settings", headers=auth()).json()
    newest = sorted(b["name"] for b in snap["backups"] if b["name"] not in backups_before)[-1]
    r = app.post("/api/settings/backups/restore", headers=auth(), json={"name": newest, "rev": snap["rev"]})
    assert r.status_code == 200, r.text
    assert app.rt.config.action("my-report").path == got["path"]
    assert copy.read_bytes() == b"v1"
    assert app.post("/api/actions/my-report", headers=auth(), json={}).json()["ok"]
    assert platform.calls[-1] == ("open", str(copy))


def test_remove_can_keep_the_copy_and_clean_or_empty_trash_handle_it_later(app, docs):
    src = docs / "筆記.txt"
    src.write_text("筆記", encoding="utf-8")
    got = add_copy(app, src, "notes")
    r = app.post("/api/myfiles/remove", headers=auth(), json={"id": "notes", "rev": rev(app), "delete_copy": False})
    assert r.status_code == 200 and not r.json()["trashed"]
    assert resolve(got["path"]).exists()
    listing = app.get("/api/myfiles/state", headers=auth()).json()
    assert listing["orphans"]["count"] == 1
    assert app.post("/api/myfiles/clean", headers=auth(), json={}).json()["moved"] == 1
    assert not resolve(got["path"]).exists()
    listing = app.get("/api/myfiles/state", headers=auth()).json()
    assert listing["orphans"]["count"] == 0 and listing["trash"]["count"] == 1
    assert app.post("/api/myfiles/trash/empty", headers=auth(), json={}).json()["removed"] == 1
    assert app.get("/api/myfiles/state", headers=auth()).json()["trash"]["count"] == 0


def test_a_copy_used_by_another_tool_is_never_trashed(app, docs):
    src = docs / "共用.pdf"
    src.write_bytes(b"pdf")
    got = add_copy(app, src, "shared")
    put_open(app, "shared-too", got["path"])
    r = app.post("/api/myfiles/remove", headers=auth(), json={"id": "shared", "rev": rev(app), "delete_copy": True})
    assert r.status_code == 200 and not r.json()["trashed"]
    assert resolve(got["path"]).exists()


def test_trash_older_than_30_days_and_leftover_temp_files_are_purged(app, docs):
    root = paths.files_dir()
    old = root / ".trash" / "20200101-000000-abc123" / "x" / "a.txt"
    new = root / ".trash" / (dt.datetime.now().strftime("%Y%m%d-%H%M%S") + "-def456") / "y" / "b.txt"
    for p in (old, new):
        p.parent.mkdir(parents=True)
        p.write_text("x", encoding="utf-8")
    leftover = root / "z" / (myfiles.PART_PREFIX + "dead.tmp")
    leftover.parent.mkdir(parents=True)
    leftover.write_bytes(b"half")
    assert app.ext.purge() == 1
    assert not old.exists() and new.exists() and not leftover.exists()


def test_replace_with_a_new_version_updates_the_path_and_trashes_the_old_copy(app, docs):
    v1 = docs / "報告.docx"
    v1.write_bytes(b"v1")
    got = add_copy(app, v1)
    v2 = docs / "報告-第二版.pdf"
    v2.write_bytes(b"v2")
    t = pick(app, v2)
    r = app.post("/api/myfiles/replace", headers=auth(), json={"id": "my-report", "ticket": t["ticket"], "rev": rev(app)})
    assert r.status_code == 200, r.text
    a = app.rt.config.action("my-report")
    assert a.path == "@files/my-report/報告-第二版.pdf" and a.source == str(v2) and a.label == "報告"
    assert resolve(a.path).read_bytes() == b"v2" and not resolve(got["path"]).exists()
    assert list((paths.files_dir() / ".trash").rglob("報告.docx"))
    # 版本不對：什麼都不複製
    t = pick(app, v1)
    r = app.post("/api/myfiles/replace", headers=auth(), json={"id": "my-report", "ticket": t["ticket"], "rev": "old"})
    assert r.status_code == 409 and resolve(a.path).read_bytes() == b"v2"


def test_replace_with_the_same_name_keeps_the_old_one_in_trash(app, docs):
    v1 = docs / "報告.docx"
    v1.write_bytes(b"v1")
    got = add_copy(app, v1)
    v1.write_bytes("v2 改過了".encode("utf-8"))
    t = pick(app, v1)
    r = app.post("/api/myfiles/replace", headers=auth(), json={"id": "my-report", "ticket": t["ticket"], "rev": rev(app)})
    assert r.status_code == 200
    assert resolve(got["path"]).read_bytes() == "v2 改過了".encode("utf-8")
    assert [p.read_bytes() for p in (paths.files_dir() / ".trash").rglob("報告.docx")] == [b"v1"]


# ---------------------------------------------------------------- 管理頁、打開資料夾

def test_the_state_lists_where_each_copy_lives_its_size_and_the_totals(app, docs):
    a = docs / "報告.docx"
    a.write_bytes(b"x" * 1500)
    add_copy(app, a)
    s = app.get("/api/myfiles/state", headers=auth()).json()
    item = next(i for i in s["items"] if i["id"] == "my-report")
    assert item["mode"] == "copy" and item["size"] == 1500 and item["name"] == "報告.docx" and not item["missing"]
    assert item["where"].endswith(os.path.join("files", "my-report", "報告.docx")) and item["source"] == str(a)
    assert item["copied"] and s["total"] == {"count": 1, "bytes": 1500} and s["picker"]
    assert s["folder"].endswith("files")


def test_reveal_only_opens_folders(app, docs, platform):
    src = docs / "報告.docx"
    src.write_bytes(b"x")
    got = add_copy(app, src)
    assert app.post("/api/myfiles/reveal", headers=auth(), json={"id": "my-report"}).status_code == 200
    assert platform.calls[-1] == ("open", str(resolve(got["path"]).parent))
    assert app.post("/api/myfiles/reveal", headers=auth(), json={}).status_code == 200
    assert platform.calls[-1] == ("open", str(paths.files_dir()))
    put_open(app, "linked", str(src))
    assert app.post("/api/myfiles/reveal", headers=auth(), json={"id": "linked"}).status_code == 200
    assert platform.calls[-1] == ("open", str(docs))   # 只連過去的：打開它所在的資料夾，不是開檔
    assert app.post("/api/myfiles/reveal", headers=auth(), json={"id": "repo-status"}).status_code == 422
    assert app.post("/api/myfiles/reveal", headers=auth(), json={"id": "../x"}).status_code == 422


# ---------------------------------------------------------------- 匯出、匯入（.zip）

def _export(app) -> bytes:
    r = app.get("/api/myfiles/export", headers=auth())
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert "attachment" in r.headers["content-disposition"]
    return r.content


def test_export_then_import_into_an_empty_folder_and_every_tool_opens(app, docs, tmp_path, monkeypatch, platform):
    a = docs / "報告.docx"
    a.write_bytes(b"docx")
    b = docs / "工具.exe"
    b.write_bytes(b"MZ")
    add_copy(app, a)
    add_copy(app, b, "tool", exec_ok=True)
    data = _export(app)
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert {"actions.toml", "files/my-report/報告.docx", "files/tool/工具.exe", "gesturetoy-export.json"} <= set(names)
    zpath = tmp_path / "匯出 備份.zip"
    zpath.write_bytes(data)
    # 換到一個全新的設定資料夾（另一台電腦）
    home2 = tmp_path / "另一台"
    monkeypatch.setenv("GESTURE_TOY_HOME", str(home2))
    paths.user_config().parent.mkdir(parents=True)
    paths.user_config().write_bytes(V030.read_bytes())
    from fastapi.testclient import TestClient

    from gesture_toy.runtime import Runtime
    from gesture_toy.server import create_app

    rt = Runtime(configmod.load(paths.user_config()), platform, token=TOKEN, port=8765, home=home2)
    with TestClient(create_app(rt, reload_interval=0), base_url=BASE) as c2:
        c2.rt = rt
        t = pick(c2, zpath, kind="import")
        assert t["kind"] == "file"
        pv = c2.post("/api/myfiles/import/preview", headers=auth(), json={"ticket": t["ticket"]}).json()
        files = {f["entry"]: f for f in pv["files"]}
        assert files["files/tool/工具.exe"]["exec"] and not files["files/my-report/報告.docx"]["exec"]
        assert {x["id"] for x in pv["settings"]["added"]} == {"my-report", "tool"} and pv["total"] == 6
        r = c2.post("/api/myfiles/import/apply", headers=auth(), json={
            "ticket": t["ticket"], "rev": rev(c2), "files": list(files), "big_ok": False})
        assert r.status_code == 200, r.text
        for aid in ("my-report", "tool"):
            assert rt.config.action(aid).path.startswith(FILES_PREFIX)
            res = c2.post(f"/api/actions/{aid}", headers=auth(), json={}).json()
            assert res["ok"], res
        assert (home2 / "files" / "my-report" / "報告.docx").read_bytes() == b"docx"
        # 票用過了
        r = c2.post("/api/myfiles/import/apply", headers=auth(), json={"ticket": t["ticket"], "rev": rev(c2), "files": []})
        assert r.status_code == 410
    rt.shutdown()


def _zip(tmp_path: Path, entries: dict[str, bytes], name: str = "x.zip") -> Path:
    p = tmp_path / name
    with zipfile.ZipFile(p, "w") as zf:
        for k, v in entries.items():
            zf.writestr(k, v)
    return p


@pytest.mark.parametrize("bad", ["../evil.txt", "files/../../evil.txt", "files/a/../../../x", "/abs/x", "C:/x.txt",
                                 "files\\a\\..\\x", "files/a/x.txt:Zone.Identifier"])
def test_a_zip_with_an_escaping_entry_is_refused_whole(app, tmp_path, bad):
    z = _zip(tmp_path, {"files/ok/a.txt": b"a", bad: b"x"})
    with pytest.raises(MyFilesError) as e:
        read_zip(z)
    assert e.value.code == "zip_slip"
    t = pick(app, z, kind="import")
    r = app.post("/api/myfiles/import/preview", headers=auth(), json={"ticket": t["ticket"]})
    assert r.status_code == 422 and r.json()["code"] == "zip_slip"
    r = app.post("/api/myfiles/import/apply", headers=auth(), json={"ticket": t["ticket"], "rev": rev(app),
                                                                       "files": ["files/ok/a.txt"]})
    assert r.status_code == 422
    assert not (paths.files_dir() / "ok").exists()


def test_import_sanitizes_names_and_only_unpacks_what_was_ticked(app, tmp_path):
    z = _zip(tmp_path, {"files/a/CON.txt": b"c", "files/a/ok.txt": b"o", "files/b/run.bat": b"@echo"})
    t = pick(app, z, kind="import")
    pv = app.post("/api/myfiles/import/preview", headers=auth(), json={"ticket": t["ticket"]}).json()
    by = {f["entry"]: f for f in pv["files"]}
    assert by["files/a/CON.txt"]["name"] == "_CON.txt" and by["files/a/CON.txt"]["renamed"]
    assert by["files/b/run.bat"]["exec"]
    r = app.post("/api/myfiles/import/apply", headers=auth(), json={
        "ticket": t["ticket"], "rev": rev(app), "files": ["files/a/CON.txt", "files/a/ok.txt", "files/../x"]})
    assert r.status_code == 200, r.text
    root = paths.files_dir()
    assert (root / "a" / "_CON.txt").read_bytes() == b"c" and (root / "a" / "ok.txt").exists()
    assert not (root / "b").exists()   # 沒勾的會執行的檔不解開


def test_a_big_import_needs_a_second_confirmation(app, tmp_path, monkeypatch):
    z = _zip(tmp_path, {"files/a/big.bin": b"0" * 4000})
    monkeypatch.setattr(myfiles, "IMPORT_SOFT", 1000)
    t = pick(app, z, kind="import")
    pv = app.post("/api/myfiles/import/preview", headers=auth(), json={"ticket": t["ticket"]}).json()
    assert pv["big"] and not pv["too_big"]
    body = {"ticket": t["ticket"], "rev": rev(app), "files": ["files/a/big.bin"]}
    r = app.post("/api/myfiles/import/apply", headers=auth(), json=body)
    assert r.status_code == 422 and r.json()["code"] == "big"
    assert app.post("/api/myfiles/import/apply", headers=auth(), json={**body, "big_ok": True}).status_code == 200
    monkeypatch.setattr(myfiles, "IMPORT_HARD", 2000)
    t = pick(app, z, kind="import")
    r = app.post("/api/myfiles/import/apply", headers=auth(), json={**body, "ticket": t["ticket"], "big_ok": True})
    assert r.status_code == 413


def test_import_tickets_and_file_tickets_do_not_mix(app, tmp_path, docs):
    z = _zip(tmp_path, {"files/a/a.txt": b"a"})
    t = pick(app, z)   # 一般的「選檔案」
    r = app.post("/api/myfiles/import/preview", headers=auth(), json={"ticket": t["ticket"]})
    assert r.status_code == 422 and r.json()["code"] == "ticket"
    t = pick(app, z, kind="import")
    r = app.post("/api/myfiles/add", headers=auth(), json={"ticket": t["ticket"], "id": "zz"})
    assert r.status_code == 422 and r.json()["code"] == "ticket"


# ---------------------------------------------------------------- 拖放（原生視窗）

def test_a_native_drop_turns_the_full_path_into_a_ticket(app, docs):
    src = docs / "拖進來的.pdf"
    src.write_bytes(b"pdf")
    info = app.ext.native_drop({"type": "drop", "dataTransfer": {"files": [
        {"name": "拖進來的.pdf", "size": 3}, {"name": "x", "pywebviewFullPath": str(src)}]}})
    assert info and info["name"] == "拖進來的.pdf" and info["path"] == str(src) and info["icon"] == "book"
    ev = app.events[-1]
    assert ev["op"] == "dropped" and ev["ticket"] == info["ticket"]
    assert app.ext.tickets.peek(info["ticket"]).origin == "drop"
    assert app.ext.native_drop({"dataTransfer": {"files": [{"name": "x.txt", "size": 1}]}}) is None   # 拿不到完整路徑
    assert app.ext.native_drop("garbage") is None and app.ext.native_drop({"dataTransfer": "x"}) is None


def test_the_drop_handler_is_attached_to_the_native_window_on_every_page_load(app, monkeypatch):
    class Container(list):
        def __iadd__(self, fn):
            self.append(fn)
            return self

        def __isub__(self, fn):
            self.remove(fn)
            return self

    class Handler:
        def __init__(self, cb, prevent_default=False, stop_propagation=False):
            self.callback, self.prevent_default = cb, prevent_default

    dom = types.ModuleType("webview.dom")
    dom.DOMEventHandler = Handler
    monkeypatch.setitem(sys.modules, "webview", types.ModuleType("webview"))
    monkeypatch.setitem(sys.modules, "webview.dom", dom)
    drop = Container()
    loaded = Container()
    window = types.SimpleNamespace(events=types.SimpleNamespace(loaded=loaded),
                                   dom=types.SimpleNamespace(document=types.SimpleNamespace(events=types.SimpleNamespace(drop=drop))))
    app.rt.shell = types.SimpleNamespace(window=window, public=lambda: {"name": "webview"})
    app.ext.hook_window(wait=0)
    assert loaded == [app.ext._on_loaded] and not drop
    loaded[0]()
    loaded[0]()   # 重新整理頁面：換掉舊的，不會掛兩次
    assert len(drop) == 1 and drop[0].callback == app.ext.native_drop and not drop[0].prevent_default
    assert app.ext.drop_ready and app.get("/api/state", headers=auth()).json()["myfiles"]["drop"]


# ---------------------------------------------------------------- 選檔視窗

def test_pick_without_a_dialog_says_so_and_cancel_returns_nothing(app, monkeypatch):
    from gesture_toy.platform import dialogs

    monkeypatch.setattr(dialogs, "tk_available", lambda: False)
    app.rt.pick_path = None
    r = app.post("/api/myfiles/pick", headers=auth(), json={"kind": "file"})
    assert r.status_code == 501 and r.json()["code"] == "no_picker"
    app.rt.pick_path = lambda _k: None
    assert app.post("/api/myfiles/pick", headers=auth(), json={"kind": "file"}).json() == {"cancelled": True}
    assert app.post("/api/myfiles/pick", headers=auth(), json={"kind": "C:/x"}).status_code == 422


def test_the_fake_dialog_only_works_in_dry_run(app, tmp_path, monkeypatch, docs):
    src = docs / "假的選檔.txt"
    src.write_text("x", encoding="utf-8")
    answer = tmp_path / "pick.txt"
    answer.write_text(str(src) + "\n", encoding="utf-8")
    monkeypatch.setenv(myfiles.FAKE_PICK_ENV, str(answer))
    app.rt.pick_path = None
    assert app.post("/api/myfiles/pick", headers=auth(), json={"kind": "file"}).json()["name"] == "假的選檔.txt"
    answer.write_text("", encoding="utf-8")
    assert app.post("/api/myfiles/pick", headers=auth(), json={"kind": "file"}).json() == {"cancelled": True}
    monkeypatch.setattr(app.rt.platform, "dry_run", False)
    sentinel = lambda _k: None  # noqa: E731
    app.rt.pick_path = sentinel
    assert app.ext.picker() is sentinel   # 真的平台：一律是系統的視窗


# ---------------------------------------------------------------- log 只寫 id、安裝程式

def test_the_log_names_the_tool_by_id_never_the_file_or_the_path(app, docs, caplog):
    src = docs / "秘密計畫.docx"
    src.write_bytes(b"x")
    with caplog.at_level(logging.DEBUG, logger="gesture_toy.myfiles"):
        got = add_copy(app, src, "plan")
        app.post("/api/myfiles/remove", headers=auth(), json={"id": "plan", "rev": rev(app), "delete_copy": True})
    text = "\n".join(r.getMessage() for r in caplog.records if r.name == "gesture_toy.myfiles")
    assert "plan" in text and "秘密計畫" not in text and str(docs) not in text and got["path"] not in text


def test_uninstall_keeps_my_files_unless_the_user_deletes_their_data():
    iss = (ROOT / "packaging" / "gesture_toy.iss").read_text(encoding="utf-8")
    body = iss.split("procedure DeleteSettings", 1)[1].split("end;", 1)[0]
    assert "RemoveTree(D + '\\files');" in body
    assert "我的東西" in iss.split("zhtw.AskDeleteUserData=", 1)[1].split("\n", 1)[0]
    # 只有在「要刪」的那一支才叫 DeleteSettings（靜默一律保留、/DELETEUSERDATA 才刪）
    step = iss.split("procedure CurUninstallStepChanged", 1)[1]
    assert step.index("if Wipe then begin") < step.index("DeleteSettings(SettingsPath)")
    assert paths.files_dir().name == "files" and paths.files_dir().parent == paths.config_dir()
