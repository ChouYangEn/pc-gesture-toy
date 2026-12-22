"""網址動作的 browser／profile／private：argv 一格一格對、設定檔驗證、--list-profiles 讀得懂而且不落地。

範例裡的名字與信箱一律虛構（me@example.com）。
"""

from __future__ import annotations

import json

import pytest

from gesture_toy import __main__ as cli
from gesture_toy.actions import Dispatcher
from gesture_toy.config import ConfigError, parse
from gesture_toy.platform import DryRunPlatform, PlatformError
from gesture_toy.platform import browsers
from gesture_toy.platform import win32
from gesture_toy.platform.base import CommandResult

URL = "https://example.com/watch?v=1"


class NoUi:
    def ui_show(self, menu=None, source="ui"): ...
    def ui_hide(self, source="ui"): ...
    def ui_toggle(self, source="ui"): ...


def url_action(**extra) -> str:
    lines = [f"{k} = {json.dumps(v)}" for k, v in extra.items()]
    return "\n".join(['[[actions]]', 'id = "link"', 'type = "url"', 'label = "連結"', f'url = "{URL}"', *lines]) + "\n"


def problems(text: str) -> list[str]:
    with pytest.raises(ConfigError) as exc:
        parse(text)
    return exc.value.problems


# ---------------------------------------------------------------- argv

MATRIX = [
    ("chrome", "", False, ["chrome.exe", URL]),
    ("chrome", "Profile 1", False, ["chrome.exe", "--profile-directory=Profile 1", URL]),
    ("chrome", "", True, ["chrome.exe", "--incognito", URL]),
    ("chrome", "Profile 1", True, ["chrome.exe", "--profile-directory=Profile 1", "--incognito", URL]),
    ("edge", "", False, ["msedge.exe", URL]),
    ("edge", "Default", False, ["msedge.exe", "--profile-directory=Default", URL]),
    ("edge", "", True, ["msedge.exe", "--inprivate", URL]),
    ("edge", "Default", True, ["msedge.exe", "--profile-directory=Default", "--inprivate", URL]),
    ("firefox", "", False, ["firefox.exe", URL]),
    ("firefox", "工作", False, ["firefox.exe", "-P", "工作", URL]),
    ("firefox", "", True, ["firefox.exe", "-private-window", URL]),
    ("firefox", "工作", True, ["firefox.exe", "-P", "工作", "-private-window", URL]),
]


@pytest.mark.parametrize("browser,profile,private,expected", MATRIX)
def test_url_argv_for_every_combination(browser, profile, private, expected):
    exe = {"chrome": "chrome.exe", "edge": "msedge.exe", "firefox": "firefox.exe"}[browser]
    assert browsers.url_argv(exe, browser, URL, profile=profile, private=private) == expected


@pytest.mark.parametrize("browser,profile,private,expected", MATRIX)
def test_config_to_dry_run_gives_the_same_argv(browser, profile, private, expected):
    extra = {"browser": browser}
    if profile:
        extra["profile"] = profile
    if private:
        extra["private"] = True
    cfg = parse(url_action(**extra))
    plat = DryRunPlatform()
    r = Dispatcher(plat, NoUi(), lambda: cfg).run("link")
    assert r.ok, r.message
    assert plat.calls[-1] == ("browser", tuple(expected))
    assert browsers.DISPLAY[browser] in r.message


def test_default_browser_is_unchanged():
    cfg = parse(url_action())
    plat = DryRunPlatform()
    r = Dispatcher(plat, NoUi(), lambda: cfg).run("link")
    assert plat.calls[-1] == ("url", URL)
    assert r.message == "已開啟"
    assert "browser" not in cfg.public()["actions"]["link"]


def test_public_view_describes_the_browser_choice():
    cfg = parse(url_action(browser="edge", profile="Default", private=True))
    pub = cfg.public()["actions"]["link"]["browser"]
    assert pub == {"name": "edge", "profile": "Default", "private": True, "text": "Edge（Default） InPrivate 視窗"}


def test_url_argv_refuses_flag_shaped_values():
    with pytest.raises(ValueError):
        browsers.url_argv("chrome.exe", "chrome", "--disable-web-security")
    with pytest.raises(ValueError):
        browsers.url_argv("chrome.exe", "chrome", URL, profile="--user-data-dir=x")


# ---------------------------------------------------------------- 設定檔驗證

def test_profile_or_private_need_an_explicit_browser():
    text = "\n".join(problems(url_action(profile="Default")))
    assert ".browser" in text and "profile" in text
    text = "\n".join(problems(url_action(private=True)))
    assert ".browser" in text and "private" in text
    text = "\n".join(problems(url_action(browser="default", profile="Default", private=True)))
    assert "profile 和 private" in text


def test_browser_name_typo_gets_a_hint():
    text = "\n".join(problems(url_action(browser="chorme")))
    assert "'chrome'" in text and "default | chrome | edge | firefox" in text


@pytest.mark.parametrize("bad", ["-P", "--incognito", "../Default", ".hidden", 'a"b', "a/b", "a\\b",
                                 " Default", "Default ", "x" * 65, "line\nbreak"])
def test_bad_profile_names_are_rejected(bad):
    p = problems(url_action(browser="chrome", profile=bad))
    assert any(".profile" in m for m in p), p


@pytest.mark.parametrize("good", ["Default", "Profile 1", "Profile 12", "Guest Profile", "default-release",
                                  "dev-edition-default", "工作", "Work (2)"])
def test_good_profile_names_load(good):
    cfg = parse(url_action(browser="firefox", profile=good))
    assert cfg.actions["link"].profile == good


def test_browser_needs_a_web_url():
    p = problems("""
[[actions]]
id = "s"
type = "url"
label = "設定"
url = "ms-settings:"
browser = "edge"
""")
    assert any(".url" in m and "http" in m for m in p)


def test_private_must_be_a_boolean():
    p = problems(url_action(browser="edge", private="yes"))
    assert any("private" in m and "true/false" in m for m in p)


def test_example_has_a_private_and_a_profile_link(example_config):
    urls = [a for a in example_config.actions.values() if a.type == "url" and a.browser != "default"]
    assert any(a.private and not a.profile for a in urls)
    assert any(a.profile == "Default" and not a.private for a in urls)


# ---------------------------------------------------------------- 找瀏覽器

def test_find_browser_looks_in_program_files(tmp_path, monkeypatch):
    monkeypatch.setattr(browsers.shutil, "which", lambda name: None)
    env = {"ProgramFiles": str(tmp_path / "pf"), "ProgramFiles(x86)": str(tmp_path / "pf86"),
           "LOCALAPPDATA": str(tmp_path / "local")}
    assert browsers.find_browser("firefox", env) is None
    ff = tmp_path / "pf" / "Mozilla Firefox" / "firefox.exe"
    ff.parent.mkdir(parents=True)
    ff.write_bytes(b"")
    assert browsers.find_browser("firefox", env) == str(ff)
    edge = tmp_path / "pf86" / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    edge.parent.mkdir(parents=True)
    edge.write_bytes(b"")
    assert browsers.find_browser("auto", env) == str(edge)       # auto：Edge 先、不會選 Firefox
    assert browsers.find_browser("chrome", env) is None
    assert browsers.find_browser("default", env) is None
    assert win32.find_browser is browsers.find_browser            # 舊的匯入位置還在


# ---------------------------------------------------------------- 帳號清單

def make_profiles(root):
    local = root / "Local"
    chrome = local / "Google" / "Chrome" / "User Data"
    chrome.mkdir(parents=True)
    (chrome / "Default").mkdir()
    (chrome / "Profile 1").mkdir()
    (chrome / "Local State").write_text(json.dumps({"profile": {
        "last_used": "Profile 1",
        "profiles_order": ["Default", "Profile 1"],
        "info_cache": {
            "Profile 1": {"name": "工作", "user_name": "work@example.com"},
            "Default": {"name": "Person 1", "user_name": "me@example.com"},
        },
    }}, ensure_ascii=False), encoding="utf-8")
    edge = local / "Microsoft" / "Edge" / "User Data"
    edge.mkdir(parents=True)
    (edge / "Local State").write_text(json.dumps({"profile": {"info_cache": {
        "Profile 10": {"name": "Ten"}, "Profile 2": {"name": "Two"}, "Default": {"name": "Default"}}}}),
        encoding="utf-8")
    roaming = root / "Roaming"
    ff = roaming / "Mozilla" / "Firefox"
    ff.mkdir(parents=True)
    (ff / "profiles.ini").write_text(
        "[Install308046B0AF4A39CB]\nDefault=Profiles/abcd.default-release\nLocked=1\n\n"
        "[Profile1]\nName=工作\nIsRelative=1\nPath=Profiles/efgh.work\n\n"
        "[Profile0]\nName=default-release\nIsRelative=1\nPath=Profiles/abcd.default-release\n\n"
        "[General]\nStartWithLastProfile=1\nVersion=2\n", encoding="utf-8")
    return {"LOCALAPPDATA": str(local), "APPDATA": str(roaming)}


def test_list_profiles_reads_all_three_browsers(tmp_path):
    env = make_profiles(tmp_path)
    got = {li.browser: li for li in browsers.list_profiles(env)}
    chrome = got["chrome"].profiles
    assert [(p.profile, p.name, p.account, p.note) for p in chrome] == [
        ("Default", "Person 1", "me@example.com", ""),
        ("Profile 1", "工作", "work@example.com", "最後使用"),
    ]
    assert [p.profile for p in got["edge"].profiles] == ["Default", "Profile 2", "Profile 10"]  # 自然排序
    ff = {p.profile: p.note for p in got["firefox"].profiles}
    assert ff == {"工作": "", "default-release": "預設"}
    assert all("Users" not in li.source for li in got.values())  # 不印出真的使用者路徑


def test_list_profiles_survives_missing_and_broken_files(tmp_path):
    env = make_profiles(tmp_path)
    (tmp_path / "Local" / "Microsoft" / "Edge" / "User Data" / "Local State").write_text("{not json",
                                                                                         encoding="utf-8")
    env["APPDATA"] = str(tmp_path / "nowhere")
    got = {li.browser: li for li in browsers.list_profiles(env)}
    assert got["chrome"].profiles and not got["chrome"].problem
    assert got["edge"].problem.startswith("讀不懂")
    assert got["firefox"].problem.startswith("找不到")
    assert all(li.problem for li in browsers.list_profiles({}))


def test_list_profiles_cli_shows_emails_on_screen_but_writes_nothing(tmp_path, monkeypatch, capsys):
    env = make_profiles(tmp_path / "appdata")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    home = tmp_path / "home"
    monkeypatch.setenv("GESTURE_TOY_HOME", str(home))
    assert cli.main(["--list-profiles"]) == 0
    out = capsys.readouterr().out
    assert 'profile = "Profile 1"' in out and "work@example.com" in out and "工作" in out
    assert 'profile = "default-release"' in out
    # 什麼都沒寫：連 log 資料夾都沒開
    assert not home.exists()
    written = [p for p in tmp_path.rglob("*") if p.is_file() and "appdata" not in p.parts]
    for p in written:
        assert b"example.com" not in p.read_bytes(), p


def test_profile_exists(tmp_path):
    env = make_profiles(tmp_path)
    assert browsers.profile_exists("chrome", "Profile 1", env) is True
    assert browsers.profile_exists("chrome", "Work", env) is False     # 顯示名稱不是資料夾名
    assert browsers.profile_exists("edge", "Default", env) is False    # 這個假的 Edge 沒有資料夾
    assert browsers.profile_exists("firefox", "工作", env) is True
    assert browsers.profile_exists("firefox", "nope", env) is False
    assert browsers.profile_exists("chrome", "Default", {}) is None     # 看不出來就不擋


# ---------------------------------------------------------------- Windows 的那條路（不真的開）

@pytest.fixture
def windows_like(monkeypatch, tmp_path):
    """在 Linux 上走 WindowsPlatform.open_url 的邏輯：找瀏覽器與子行程都換成假的。"""
    plat = object.__new__(win32.WindowsPlatform)
    launched = []

    def fake_run(argv, **kw):
        launched.append((list(argv), kw["mode"]))
        return CommandResult(True, message="已啟動")

    env = make_profiles(tmp_path)
    monkeypatch.setattr(browsers, "find_browser", lambda b, env=None: f"C:/fake/{b}.exe")
    monkeypatch.setattr(win32, "run_subprocess", fake_run)
    real_exists = browsers.profile_exists
    monkeypatch.setattr(browsers, "profile_exists", lambda b, p, e=None: real_exists(b, p, env))
    return plat, launched


def test_windows_open_url_launches_detached_argv(windows_like):
    plat, launched = windows_like
    plat.open_url(URL, browser="chrome", profile="Profile 1", private=True)
    assert launched == [(["C:/fake/chrome.exe", "--profile-directory=Profile 1", "--incognito", URL], "detach")]


def test_windows_open_url_refuses_an_unknown_profile(windows_like):
    plat, launched = windows_like
    with pytest.raises(PlatformError) as exc:
        plat.open_url(URL, browser="chrome", profile="Work")
    assert "--list-profiles" in str(exc.value)
    assert launched == []  # Chrome 會默默建一個空白帳號，所以根本不開


def test_windows_open_url_says_which_browser_is_missing(windows_like, monkeypatch):
    plat, _ = windows_like
    monkeypatch.setattr(browsers, "find_browser", lambda b, env=None: None)
    with pytest.raises(PlatformError) as exc:
        plat.open_url(URL, browser="firefox")
    assert "Firefox" in str(exc.value)


def test_no_http_request_can_choose_the_browser(client, platform):
    """請求內容塞了 browser／profile 也不看：一律照設定檔。"""
    from conftest import auth

    r = client.post("/api/actions/wiki", headers=auth(),
                    content=json.dumps({"browser": "chrome", "profile": "Default", "private": True}))
    assert r.status_code == 200
    assert platform.calls[-1] == ("url", "https://zh.wikipedia.org/")
