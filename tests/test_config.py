"""設定檔讀取與驗證：錯誤要一次列完、要說在哪裡、打錯字要猜得到。"""

from __future__ import annotations

import pytest

from gesture_toy import config as configmod
from gesture_toy.config import BUILTIN_ACTIONS, ConfigError, parse

from conftest import write_config

MINIMAL = """
[[actions]]
id = "hello"
type = "url"
label = "你好"
url = "https://example.com/"
"""


def problems(text: str) -> list[str]:
    with pytest.raises(ConfigError) as exc:
        parse(text)
    return exc.value.problems


def test_example_config_loads(example_config):
    cfg = example_config
    # 正式名稱＝手勢庫目錄的 id（舊名字 swipe_up、both_palms 讀檔時換過來，見 test_gesture_link.py）
    assert cfg.bindings == {"motion.swipe_up": "ui.show", "motion.swipe_left": "desktop-prev",
                            "motion.swipe_right": "desktop-next", "two.both_open": "ui.lock",
                            "fingers.1100.swipe_up": "ui.show"}
    assert cfg.actions["desktop-next"].keys == ("ctrl", "win", "right")
    assert cfg.actions["repo-status"].argv == ("git", "status", "--short", "--branch")
    # 啟動就開鏡頭（只在套件與模型都在的時候：test_default_launch.py）；啟動時展開、狀態那一疊打開
    assert cfg.camera.enabled is True and cfg.app.start_view == "status"
    assert cfg.navigation.enabled and cfg.navigation.hand == "any" and not cfg.air_mouse.enabled  # 空中滑鼠預設關
    # 首頁＝右邊那一排球：幾個分類選單＋兩個直接執行的
    assert cfg.launcher == ("desktop", "media", "tools", "web", "settings", "snip")
    assert cfg.actions["tools"].items[-1] == "dev" and cfg.actions["dev"].type == "menu"  # 示範第二層
    assert (cfg.app.window, cfg.app.layout) == ("sidebar", "orbs")
    for aid in cfg.launcher:
        assert aid in cfg.actions
    assert set(BUILTIN_ACTIONS) <= set(cfg.actions)


def test_example_config_is_harmless(example_config):
    # 範例裡沒有真的路徑、真的名字：只有公開網站、C:/work/… 與 ~
    for a in example_config.actions.values():
        if a.type == "url":
            assert a.url.startswith(("https://", "ms-settings:", "shell:"))  # shell:Screenshots：截圖的資料夾（P6）
        if a.cwd:
            assert a.cwd.startswith("C:/work/")
        if a.type == "open":
            assert a.path in ("~",) or a.path.startswith("C:/work/")


def test_minimal_config_gets_defaults():
    cfg = parse(MINIMAL)
    assert cfg.app.port == 8765
    assert cfg.app.summon_hotkey == ("ctrl", "alt", "space")
    assert cfg.launcher == ("hello",)
    assert cfg.bindings == {}
    assert cfg.detector.arm_hold == 0.5


def test_default_launcher_skips_items_inside_menus():
    cfg = parse(MINIMAL + """
[[actions]]
id = "m"
type = "menu"
label = "選單"
items = ["inner"]

[[actions]]
id = "inner"
type = "hotkey"
label = "裡面"
keys = ["ctrl", "c"]
""")
    assert cfg.launcher == ("hello", "m")


def test_all_problems_are_reported_at_once_with_hints():
    p = problems("""
[app]
prot = 9000

[[actions]]
id = "a"
type = "hotkey"
label = "A"
kyes = ["ctrl", "c"]

[[actions]]
id = "b"
type = "comand"
label = "B"
""")
    text = "\n".join(p)
    assert "'prot'" in text and "'port'" in text           # 打錯字有提示
    assert "'kyes'" in text and "'keys'" in text
    assert "'comand'" in text and "'command'" in text
    assert "至少要一個按鍵" in text                           # keys 沒寫到
    assert len(p) >= 4


def test_argv_must_be_a_list_not_a_shell_string():
    p = problems("""
[[actions]]
id = "x"
type = "command"
label = "X"
argv = "git status && rm -rf /"
""")
    assert any("argv" in m and "shell" in m for m in p)


def test_unknown_key_and_modifier_only_hotkeys():
    p = problems("""
[[actions]]
id = "x"
type = "hotkey"
label = "X"
keys = ["ctrl", "rigth"]

[[actions]]
id = "y"
type = "hotkey"
label = "Y"
keys = ["ctrl", "alt"]
""")
    text = "\n".join(p)
    assert "'rigth'" in text and "'right'" in text
    assert "只有修飾鍵" in text


@pytest.mark.parametrize("url", ["javascript:alert(1)", "data:text/html,x", "file:///C:/x", "example.com", ""])
def test_bad_urls_are_rejected(url):
    p = problems(f"""
[[actions]]
id = "x"
type = "url"
label = "X"
url = "{url}"
""")
    assert any(".url" in m for m in p)


def test_ids_colors_and_reserved_names():
    p = problems("""
[[actions]]
id = "Bad Id"
type = "url"
label = "X"
url = "https://example.com"

[[actions]]
id = "ui.mine"
type = "url"
label = "X"
url = "https://example.com"

[[actions]]
id = "dup"
type = "url"
label = "X"
url = "https://example.com"
color = "red; background: url(x)"

[[actions]]
id = "dup"
type = "url"
label = "Y"
url = "https://example.com"
""")
    text = "\n".join(p)
    assert "'Bad Id'" in text
    assert "保留" in text
    assert "#rgb" in text
    assert "重複" in text


def test_bindings_and_references_are_checked():
    p = problems(MINIMAL + """
[gestures.bindings]
swipe_upp = "hello"
swipe_left = "nope"

[launcher]
items = ["hello", "ghost"]

[[actions]]
id = "m"
type = "menu"
label = "M"
items = ["m", "missing"]
""")
    text = "\n".join(p)
    assert "'swipe_upp'" in text and "'swipe_up'" in text
    assert "'nope'" in text
    assert "'ghost'" in text
    assert "'missing'" in text
    assert "不能包含自己" in text


def test_builtin_ui_actions_can_be_bound():
    cfg = parse(MINIMAL + """
[gestures.bindings]
swipe_up = "ui.show"
swipe_down = "ui.hide"
""")
    assert cfg.bindings["motion.swipe_down"] == "ui.hide"  # 舊名字照樣能寫，讀進來是正式名稱


def test_detector_ranges_are_checked():
    p = problems(MINIMAL + """
[gestures]
arm_hold = 99
swipe_time = "fast"
""")
    text = "\n".join(p)
    assert "arm_hold" in text and "swipe_time" in text


def test_toml_syntax_error_is_a_config_error():
    p = problems("[[actions]\nid = ")
    assert "TOML" in p[0]


def test_file_with_bom_and_chinese_loads(tmp_path):
    path = tmp_path / "actions.toml"
    path.write_text(MINIMAL, encoding="utf-8-sig")  # Windows 記事本會加 BOM
    cfg = configmod.load(path)
    assert cfg.actions["hello"].label == "你好"
    assert cfg.source == path


def test_non_utf8_file_gives_a_clear_error(tmp_path):
    path = tmp_path / "actions.toml"
    path.write_bytes(MINIMAL.encode("cp950"))
    with pytest.raises(ConfigError) as exc:
        configmod.load(path)
    assert "UTF-8" in exc.value.problems[0]


def test_missing_file(tmp_path):
    with pytest.raises(ConfigError):
        configmod.load(tmp_path / "nope.toml")


def test_command_fields(tmp_path):
    cfg = configmod.load(write_config(tmp_path / "a.toml", """
[[actions]]
id = "st"
type = "command"
label = "狀態"
argv = ["git", "status"]
cwd = "~/work"
mode = "capture"
timeout = 5
encoding = "cp950"
"""))
    a = cfg.actions["st"]
    assert (a.mode, a.timeout, a.encoding, a.cwd) == ("capture", 5.0, "cp950", "~/work")
    assert a.public()["detail"] == "git status"


def test_unknown_encoding_and_mode():
    p = problems("""
[[actions]]
id = "st"
type = "command"
label = "狀態"
argv = ["git"]
mode = "background"
encoding = "klingon"
""")
    text = "\n".join(p)
    assert "mode" in text and "klingon" in text


def test_public_view_has_no_surprises(example_config):
    pub = example_config.public()
    assert pub["launcher"] == list(example_config.launcher)
    assert pub["actions"]["desktop-next"]["keycaps"] == ["Ctrl", "Win", "→"]
    assert {b["gesture"] for b in pub["bindings"]} == {"motion.swipe_up", "motion.swipe_left", "motion.swipe_right",
                                                       "two.both_open", "fingers.1100.swipe_up"}
