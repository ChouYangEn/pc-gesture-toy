"""聲音（P7）：系統音量、喇叭靜音、麥克風靜音（``platform/audio.py``＋``media/sound.py``＋內建動作 ``sound.*``＋「聲音」那一組）；
媒體工具組收尾：做不到＝「沒送出」、``[kits.media] thumbnail``、``[media]`` 寫得進設定畫面。

Windows 的 Core Audio 用**假的 COM**（:class:`FakeCom`：列舉器、裝置、``IAudioEndpointVolume``）跑真的 :class:`WindowsAudio`
（自己的執行緒、逾時、每次重新拿預設裝置）；介面的 vtable 順序照 SDK 的標頭釘住。真的音量只能在 Windows 上手動驗
（docs/media.md「要在 Windows 上驗的」）；Windows CI 上另外有一個只建介面、只讀不寫的測試。
"""

from __future__ import annotations

import importlib
import json
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import TOKEN, auth, wait_for
from gesture_toy import config as configmod
from gesture_toy import kits as kitmod
from gesture_toy.config import BUILTIN_ACTIONS, RESERVED_PREFIXES, ConfigError
from gesture_toy.media import (SOUND_OPS, SOUND_VALUE_OPS, VALUE_OPS, MediaConfig, MediaController, MediaError,
                               MediaMenus, media_orbs)
from gesture_toy.media.controller import is_media_action
from gesture_toy.media.fake import FULL, FakeBackend, FakeSession
from gesture_toy.media.sound import SoundControl, next_level
from gesture_toy.platform import audio as audiomod
from gesture_toy.platform.appwindows import DryRunAppWindows
from gesture_toy.platform.audio import (CAPTURE_ROLES, CLSCTX_ALL, E_CAPTURE, E_COMMUNICATIONS, E_CONSOLE, E_RENDER,
                                        AudioState, DryRunAudio, MacAudio, NullAudio, WindowsAudio)

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "config" / "actions.example.toml"


# ================================================================ 假的 COM（Core Audio）

class FakeEndpoint:
    """IAudioEndpointVolume：音量（0～1）、靜音。"""

    def __init__(self, level: float = 0.4, muted: bool = False) -> None:
        self.level = level
        self.mute_state = muted
        self.calls: list[tuple] = []

    def GetMasterVolumeLevelScalar(self):  # noqa: N802 — COM 的名字
        return self.level

    def SetMasterVolumeLevelScalar(self, level, ctx):  # noqa: N802
        assert ctx is None
        self.calls.append(("level", level, threading.current_thread().name))
        self.level = level

    def GetMute(self):  # noqa: N802
        return int(self.mute_state)  # BOOL

    def SetMute(self, value, ctx):  # noqa: N802
        assert ctx is None and isinstance(value, bool)
        self.calls.append(("mute", value, threading.current_thread().name))
        self.mute_state = value


class FakeIface:
    _iid_ = "IID-IAudioEndpointVolume"


class FakeUnknown:
    def __init__(self, ep: FakeEndpoint) -> None:
        self.ep = ep

    def QueryInterface(self, iface):  # noqa: N802
        assert iface is FakeIface
        return self.ep


class FakeDevice:
    def __init__(self, ep: FakeEndpoint, log: list) -> None:
        self.ep = ep
        self.log = log

    def Activate(self, iid, ctx, params):  # noqa: N802
        self.log.append(("activate", iid, ctx, params))
        return FakeUnknown(self.ep)


class FakeEnumerator:
    def __init__(self, com: "FakeCom") -> None:
        self.com = com

    def GetDefaultAudioEndpoint(self, flow, role):  # noqa: N802
        self.com.log.append(("default", flow, role, threading.current_thread().name))
        if self.com.block is not None:
            self.com.block.wait(5)
        ep = self.com.devices.get((flow, role))
        if ep is None:
            raise OSError("E_NOTFOUND (0x80070490)")  # 沒有這種裝置：comtypes 丟 COMError
        return FakeDevice(ep, self.com.log)


class FakeCom:
    """``WindowsAudio(com=…)`` 的三樣：有沒有 comtypes、這條執行緒進 MTA、建列舉器。"""

    def __init__(self, speaker=None, mic=None, comms=None, *, present: bool = True) -> None:
        self.devices: dict[tuple[int, int], FakeEndpoint] = {}
        if speaker is not None:
            self.devices[(E_RENDER, E_CONSOLE)] = speaker
        if mic is not None:
            self.devices[(E_CAPTURE, E_CONSOLE)] = mic
        if comms is not None:
            self.devices[(E_CAPTURE, E_COMMUNICATIONS)] = comms
        self.present = present
        self.inits: list[str] = []
        self.made = 0
        self.log: list[tuple] = []
        self.block: threading.Event | None = None

    def available(self):
        return (True, "") if self.present else (False, "少了 comtypes 套件")

    def init(self):
        self.inits.append(threading.current_thread().name)

    def enumerator(self):
        self.made += 1
        return FakeEnumerator(self), FakeIface


def win(**kw) -> tuple[WindowsAudio, FakeCom]:
    com = FakeCom(**kw)
    return WindowsAudio(timeout=0.5, com=com), com


# ================================================================ platform/audio.py

def test_for_platform_picks_the_backend(monkeypatch):
    assert isinstance(audiomod.for_platform(SimpleNamespace(dry_run=True)), DryRunAudio)
    assert isinstance(audiomod.for_platform(SimpleNamespace(dry_run=False, name="windows")), WindowsAudio)
    monkeypatch.setattr(sys, "platform", "linux")
    assert type(audiomod.for_platform(SimpleNamespace(dry_run=False, name="other"))) is NullAudio
    monkeypatch.setattr(sys, "platform", "darwin")
    mac = audiomod.for_platform(SimpleNamespace(dry_run=False, name="other"))
    assert isinstance(mac, MacAudio) and mac.name == "macos"
    assert mac.volume() is None and mac.muted() is None and mac.mic_muted() is None
    assert not mac.set_volume(0.5) and not mac.set_muted(True) and not mac.set_mic_muted(True)
    assert mac.available() == (False, mac.reason) and "macOS" in mac.reason


def test_dry_run_audio_records_every_change_and_can_pretend_no_device():
    a = DryRunAudio()
    assert a.read() == AudioState(0.5, False, False) and a.dry_run
    assert a.set_volume(1.7) and a.volume() == 1.0 and a.set_volume(-1) and a.volume() == 0.0
    assert a.set_muted(True) and a.muted() is True and a.set_mic_muted(True) and a.mic_muted() is True
    assert a.calls == [("volume", 1.0), ("volume", 0.0), ("muted", True), ("mic_muted", True)]
    a.has_mic = False
    a.has_output = False
    assert a.read() == AudioState() and not a.set_mic_muted(False) and not a.set_volume(0.3) and not a.set_muted(False)


def test_windows_audio_reads_the_default_devices_on_its_own_thread():
    speaker, mic, comms = FakeEndpoint(0.4), FakeEndpoint(0.9, muted=True), FakeEndpoint(0.7, muted=False)
    a, com = win(speaker=speaker, mic=mic, comms=comms)
    assert a.read() == AudioState(0.4, False, False)  # 麥克風：一般與通訊兩個都靜音才算靜音
    comms.mute_state = True
    assert a.mic_muted() is True
    threads = {entry[-1] for entry in com.log if entry[0] == "default"}
    assert threads and all(t.startswith("audio-com") for t in threads) and threading.current_thread().name not in threads
    assert com.inits and all(t.startswith("audio-com") for t in com.inits)
    assert com.made == 1  # 列舉器建一次；預設裝置每次重新拿（插拔耳機會換）
    flows = [(f, r) for kind, f, r, _ in (e for e in com.log if e[0] == "default")][:3]
    assert flows == [(E_RENDER, E_CONSOLE)] + [(E_CAPTURE, r) for r in CAPTURE_ROLES]
    act = next(e for e in com.log if e[0] == "activate")
    assert act[1:] == (FakeIface._iid_, CLSCTX_ALL, None)
    a.close()


def test_windows_audio_sets_volume_speaker_and_every_default_microphone():
    speaker, mic, comms = FakeEndpoint(0.4), FakeEndpoint(), FakeEndpoint()
    a, _ = win(speaker=speaker, mic=mic, comms=comms)
    assert a.set_volume(1.5) and speaker.level == 1.0
    assert a.set_volume(0.25) and speaker.level == 0.25
    assert a.set_muted(True) and speaker.mute_state is True
    assert a.set_mic_muted(True) and mic.mute_state is True and comms.mute_state is True  # 會議軟體常用「通訊」那一個
    assert all(c[2].startswith("audio-com") for c in speaker.calls + mic.calls)
    a.close()


def test_windows_audio_without_a_device_says_unknown():
    a, _ = win()  # 沒插喇叭、沒有麥克風：E_NOTFOUND
    assert a.read() == AudioState() and not a.set_volume(0.5) and not a.set_muted(True) and not a.set_mic_muted(True)
    b, _ = win(speaker=FakeEndpoint(0.3))  # 只有喇叭
    assert b.read() == AudioState(0.3, False, None) and not b.set_mic_muted(True)
    a.close()
    b.close()


def test_a_stuck_audio_service_times_out_and_the_next_call_works():
    a, com = win(speaker=FakeEndpoint(0.6))
    com.block = threading.Event()
    t0 = time.monotonic()
    assert a.volume() is None and time.monotonic() - t0 < 1.5  # 逾時＝不知道（畫面那一列不出現），不卡住
    t0 = time.monotonic()
    assert a.read() == AudioState() and not a.set_mic_muted(True) and time.monotonic() - t0 < 0.2  # 還卡著：不再排隊等
    com.block.set()
    com.block = None
    assert wait_for(lambda: a.volume() == 0.6)
    a.close()


def test_without_comtypes_nothing_starts():
    a, com = win(speaker=FakeEndpoint(), present=False)
    assert a.available() == (False, "少了 comtypes 套件")
    assert a.read() == AudioState() and not a.set_volume(0.1)
    assert a._pool is None and com.made == 0 and com.inits == []


def test_close_releases_on_the_com_thread():
    a, com = win(speaker=FakeEndpoint())
    a.volume()
    assert a._enum is not None
    a.close()
    assert wait_for(lambda: a._enum is None) and a._pool is None


def test_vtable_order_follows_the_sdk_headers():
    """mmdeviceapi.h／endpointvolume.h 的順序（IUnknown 的三個之後）。用到的方法一定要在這個位置，不然會叫到別的方法。"""
    assert audiomod.ENDPOINT_VOLUME_METHODS == (
        "RegisterControlChangeNotify", "UnregisterControlChangeNotify", "GetChannelCount", "SetMasterVolumeLevel",
        "SetMasterVolumeLevelScalar", "GetMasterVolumeLevel", "GetMasterVolumeLevelScalar", "SetChannelVolumeLevel",
        "SetChannelVolumeLevelScalar", "GetChannelVolumeLevel", "GetChannelVolumeLevelScalar", "SetMute", "GetMute",
        "GetVolumeStepInfo", "VolumeStepUp", "VolumeStepDown", "QueryHardwareSupport", "GetVolumeRange")
    v = audiomod.ENDPOINT_VOLUME_METHODS
    assert (v.index("SetMasterVolumeLevelScalar"), v.index("GetMasterVolumeLevelScalar"), v.index("SetMute"),
            v.index("GetMute")) == (4, 6, 11, 12)
    assert audiomod.DEVICE_METHODS.index("Activate") == 0
    assert audiomod.ENUMERATOR_METHODS.index("GetDefaultAudioEndpoint") == 1
    names = set(v) | set(audiomod.DEVICE_METHODS) | set(audiomod.ENUMERATOR_METHODS)
    assert audiomod.USED <= names
    assert (E_RENDER, E_CAPTURE, E_CONSOLE, E_COMMUNICATIONS, CLSCTX_ALL) == (0, 1, 0, 2, 0x17)
    assert audiomod.IID_AUDIO_ENDPOINT_VOLUME == "{5CDF2C82-841E-4546-9722-0CF74078229A}"
    assert audiomod.CLSID_MM_DEVICE_ENUMERATOR == "{BCDE0395-E52F-467C-8E3D-C4579291692E}"


def test_the_audio_module_imports_without_comtypes_and_writes_no_generated_code():
    import ast

    mod = importlib.import_module("gesture_toy.platform.audio")
    assert "comtypes" not in mod.__dict__
    tree = ast.parse((ROOT / "gesture_toy" / "platform" / "audio.py").read_text(encoding="utf-8"))
    attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names} | \
        {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert "GetModule" not in attrs and "GetModule" not in imported  # exe 不准把產生的程式碼寫到硬碟
    assert not any(isinstance(n, (ast.Import, ast.ImportFrom)) and "comtypes" in ast.dump(n) for n in tree.body)


@pytest.mark.skipif(sys.platform != "win32", reason="只在 Windows（CI）上：真的 comtypes 建得出介面、讀得到（不寫）")
def test_windows_core_audio_interfaces_build_and_read_without_writing():
    pytest.importorskip("comtypes")
    a = WindowsAudio()

    def build():
        audiomod.ComTypes().init()
        enum_iface, vol_iface = audiomod.interfaces()
        return len(enum_iface._methods_), len(vol_iface._methods_)

    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        assert pool.submit(build).result(10) == (5, 18)
    state = a.read()  # CI 的機器可能沒有音訊裝置：讀不到＝None，但不能丟例外
    assert state.volume is None or 0.0 <= state.volume <= 1.0
    a.close()


# ================================================================ media/sound.py：一個動作怎麼做、做不到怎麼退

def sound(level=0.5, **kw):
    a = DryRunAudio(level)
    keys: list[tuple] = []
    changed: list[int] = []
    s = SoundControl(a, send_key=lambda k: keys.append(tuple(k)), changed=lambda: changed.append(1), **kw)
    return s, a, keys, changed


@pytest.mark.parametrize("level,up,want", [(0.5, True, 0.55), (0.53, True, 0.55), (0.5, False, 0.45), (0.53, False, 0.5),
                                           (0.98, True, 1.0), (1.0, True, 1.0), (0.02, False, 0.0), (0.0, False, 0.0),
                                           (0.549999, True, 0.6)])
def test_volume_steps_snap_to_five_percent(level, up, want):
    assert next_level(level, up) == want


def test_volume_up_and_down_use_core_audio_and_unmute():
    s, a, keys, changed = sound(0.5)
    a.speaker_off = True
    r = s.run("volume_up")
    assert r.ok and r.via == "audio" and r.message == "音量 55%" and a.level == 0.55 and a.speaker_off is False
    r = s.run("volume_down")
    assert r.ok and a.level == 0.5 and keys == [] and len(changed) == 2
    a.level = 1.0
    r = s.run("volume_up")
    assert r.ok and "最大" in r.message and a.calls[-1] == ("volume", 0.5)  # 已經到頭：不再設


def test_without_a_readable_volume_the_keyboard_volume_keys_are_sent():
    s, a, keys, _ = sound()
    a.has_output = False
    assert s.run("volume_up").via == "media_key" and s.run("volume_down").ok
    r = s.run("volume_mute")  # 切換：讀不到也可以交給靜音鍵
    assert r.ok and r.via == "media_key"
    assert keys == [("volumeup",), ("volumedown",), ("volumemute",)]
    r = s.run("volume_mute", 1.0)  # 「設成靜音」：讀不到現在的樣子就不猜
    assert not r.ok and r.skipped and "讀不到" in r.message
    r = s.run("volume", 0.3)
    assert not r.ok and r.skipped and keys == [("volumeup",), ("volumedown",), ("volumemute",)]
    nokey = SoundControl(a)
    r = nokey.run("volume_up")
    assert not r.ok and r.skipped


def test_speaker_and_microphone_toggle_or_set():
    s, a, keys, changed = sound(0.4)
    r = s.run("volume_mute")
    assert r.ok and r.message == "靜音" and a.speaker_off is True
    r = s.run("volume_mute")
    assert r.ok and r.message == "取消靜音（音量 40%）" and a.speaker_off is False
    assert s.run("volume_mute", 1).ok and s.run("volume_mute", 1).ok and a.speaker_off is True  # 設成：點兩下不會弄反
    r = s.run("mic_mute")
    assert r.ok and a.mic is True and "每個程式都聽不到" in r.message
    assert s.run("mic_mute", 0).ok and a.mic is False and s.run("mic_mute", 0).ok and a.mic is False
    assert keys == []  # 麥克風永遠不送鍵（不猜會議軟體的快捷鍵）


def test_no_microphone_is_not_sent_with_a_reason():
    s, a, keys, changed = sound()
    a.has_mic = False
    r = s.run("mic_mute")
    assert not r.ok and r.skipped and "麥克風" in r.message and keys == [] and changed == []
    null = SoundControl(NullAudio("這個系統還沒有音量控制"), send_key=lambda k: None)
    r = null.run("mic_mute")
    assert r.skipped and r.message == "這個系統還沒有音量控制"


def test_the_slider_sets_a_level_and_unmutes():
    s, a, _, changed = sound(0.5)
    a.speaker_off = True
    r = s.run("volume", 0.3)
    assert r.ok and a.level == 0.3 and a.speaker_off is False and r.message == "音量 30%"
    a.speaker_off = True
    assert s.run("volume", 0.0).ok and a.speaker_off is True  # 拉到 0 不取消靜音
    r = s.run("volume", 1.5)
    assert not r.ok and not r.skipped and a.level == 0.0
    r = s.run("volume")
    assert not r.ok and "數字" in r.message


def test_a_failed_set_is_an_error_not_a_skip():
    s, a, *_ = sound()
    a.set_volume = lambda level: False  # Windows 的音訊服務沒回應
    a.set_mic_muted = lambda m: False
    for r in (s.run("volume_up"), s.run("volume", 0.2), s.run("mic_mute")):
        assert not r.ok and not r.skipped and "沒有回應" in r.message


def test_state_for_the_card():
    s, a, *_ = sound(0.42)
    a.mic = True
    assert s.state() == {"available": True, "volume": 0.42, "muted": False, "mic": True, "backend": "dry-run",
                         "demo": True, "reason": ""}
    a.has_output = False
    a.has_mic = False
    st = s.state()
    assert st["available"] is False and st["mic"] is None and st["reason"]
    st = SoundControl(NullAudio("沒有")).state()
    assert st["available"] is False and st["reason"] == "沒有"


def test_unknown_sound_op():
    s, *_ = sound()
    assert not s.run("louder").ok


# ================================================================ 媒體控制接上聲音；做不到＝沒送出

def yt(**kw) -> FakeSession:
    d = dict(title="影片", artist="頻道", status="playing", position=100.0, duration=600.0, rate=1.0,
             caps=replace(FULL, rate=False))
    d.update(kw)
    return FakeSession("Chrome", **d)


def ctl_with(sessions=(), backend=None, **kw):
    backend = backend or FakeBackend(list(sessions))
    ctl = MediaController(backend, DryRunAppWindows([]), MediaConfig(), send_media_key=lambda k: None,
                          sleep=lambda s: None, **kw)
    return ctl, backend


def test_sound_ops_go_through_the_media_controller():
    ctl, _ = ctl_with([yt()])
    r = ctl.run("mic_mute")
    assert not r.ok and r.skipped  # 沒有接上聲音
    s, a, *_ = sound()
    ctl.sound = s
    assert ctl.run("volume_up").ok and a.level == 0.55
    assert ctl.run("volume", 0.2).ok and a.level == 0.2
    snap = ctl.snapshot()
    assert snap["sound"]["volume"] == 0.2 and snap["sound"]["mic"] is False
    ctl.close()


def test_unsupported_media_ops_are_not_sent_not_errors():
    ctl, backend = ctl_with([yt()])  # YouTube：SMTC 不收速度；沒開退回快捷鍵
    r = ctl.run("faster")
    assert not r.ok and r.skipped and "不接受加速" in r.message
    empty, _ = ctl_with([])
    r = empty.run("seek_forward")
    assert not r.ok and r.skipped and "沒有在播放" in r.message
    one, _ = ctl_with([yt()])
    r = one.run("target_next")
    assert not r.ok and r.skipped
    backend.update("Chrome", accept=False)  # 播放器自己說不要（例如廣告播的時候）
    r = ctl.run("seek_forward")
    assert not r.ok and r.skipped and "沒有接受" in r.message
    for c in (ctl, empty, one):
        c.close()


def test_a_stuck_windows_media_service_is_an_error():
    backend = FakeBackend([])
    backend.fail_with = MediaError("Windows 的媒體控制沒有回應")
    ctl, _ = ctl_with(backend=backend)
    r = ctl.run("seek_forward")
    assert not r.ok and not r.skipped and "沒有回應" in r.message
    ctl.close()


def test_menus_with_only_sound_are_not_media_orbs():
    cfg = configmod.parse(
        '[launcher]\nitems = ["tunes", "loud"]\n'
        '[[actions]]\nid = "tunes"\ntype = "menu"\nlabel = "音樂"\nitems = ["media.next", "sound.volume_up"]\n'
        '[[actions]]\nid = "loud"\ntype = "menu"\nlabel = "音量"\nitems = ["sound.volume_up", "sound.mic_mute"]\n')
    assert media_orbs(cfg) == ["tunes"]
    assert is_media_action(cfg.actions["media.next"]) and not is_media_action(cfg.actions["sound.mic_mute"])


def test_the_kit_media_orb_is_the_media_orb_and_carries_the_thumbnail_option():
    cfg = configmod.parse(SEED.read_text(encoding="utf-8"))
    orbs = media_orbs(cfg)
    assert isinstance(orbs, MediaMenus) and orbs == ["kit.media"] and orbs.thumbnail is True
    off = configmod.parse(SEED.read_text(encoding="utf-8") + '\n[kits.media]\nthumbnail = false\n')
    assert media_orbs(off).thumbnail is False and media_orbs(off) == ["kit.media"]


def test_thumbnail_option_hides_the_thumbnail():
    from gesture_toy.media.fake import solid_png

    menus = MediaMenus(["kit.media"])
    ctl, _ = ctl_with([yt(thumbnail=(solid_png(255, 0, 0), "image/png"))], media_menus=lambda: menus)
    assert ctl.snapshot()["current"]["thumbnail"] and ctl.thumbnail() is not None
    menus.thumbnail = False
    assert ctl.snapshot()["current"]["thumbnail"] is None and ctl.thumbnail() is None
    assert ctl.snapshot()["indicator"]["orbs"] == ["kit.media"]
    ctl.close()


def test_the_skip_path_never_touches_the_sound():
    """「略過」只按 YouTube 自己的按鈕：那條路碰不到音量、靜音、麥克風（廣告不靜音；docs/media.md）。"""
    from gesture_toy.media import make
    from gesture_toy.platform import DryRunPlatform

    ctl = make(DryRunPlatform(), MediaConfig(auto_press_skip=False))
    audio = ctl.sound.audio
    assert ctl.run("press_skip").ok  # 示範的 YouTube 有一顆「略過」
    assert ctl.skip.tick() is None and audio.calls == []
    text = (ROOT / "gesture_toy" / "media" / "skip.py").read_text(encoding="utf-8")
    for word in ("sound", "audio", "volume", "SOUND_"):
        assert word not in text, word
    ctl.close()


# ================================================================ 內建動作 sound.*、「聲音」那一組

def test_sound_builtins_are_reserved_media_type_actions():
    ids = [f"sound.{op}" for op in SOUND_OPS]
    for aid in ids:
        a = BUILTIN_ACTIONS[aid]
        assert a.type == "media" and a.op == aid.split(".", 1)[1] and a.builtin and a.label and a.hint and a.icon
        assert a.category == "聲音"
    assert "sound." in RESERVED_PREFIXES
    with pytest.raises(ConfigError):
        configmod.parse('[[actions]]\nid = "sound.mine"\ntype = "url"\nlabel = "x"\nurl = "https://example.com"\n')
    assert set(SOUND_VALUE_OPS) <= set(VALUE_OPS) and SOUND_VALUE_OPS["volume"] == (0.0, 1.0)


def test_the_sound_kit_uses_the_builtins_and_renames_the_shell_ids():
    k = kitmod.catalog().kits["sound"]
    assert k.ball == "kit.sound" and not k.home and k.default
    assert [i for i in k.items() if i not in k.hidden] == [f"sound.{op}" for op in SOUND_OPS]
    assert k.hidden == frozenset({"kit.sound.output", "kit.sound.mixer"})
    assert k.actions["kit.sound.output"].url == "ms-settings:sound"
    assert k.renamed == {"kit.sound.volume_up": "sound.volume_up", "kit.sound.volume_down": "sound.volume_down",
                         "kit.sound.mute": "sound.volume_mute"}
    assert k.suggested == {"pose.fist": "sound.mic_mute"}
    media = kitmod.catalog().kits["media"]
    assert media.items()[-1] == "kit.sound"
    # 綁在 P5 空殼的舊 id 上的手勢：跟過去
    cfg = configmod.parse('[kits]\nenabled = ["media", "sound"]\n[gestures.bindings]\n"pose.ok" = "kit.sound.mute"\n')
    assert cfg.bindings["pose.ok"] == "sound.volume_mute"
    assert cfg.actions["kit.media"].items[-1] == "kit.sound"
    assert cfg.actions["kit.sound"].items == tuple(f"sound.{op}" for op in SOUND_OPS)


def test_kits_describe_shows_the_thumbnail_default_on():
    cfg = configmod.parse(SEED.read_text(encoding="utf-8"))
    media = next(k for k in kitmod.describe(cfg)["kits"] if k["id"] == "media")
    assert media["options"] == {"thumbnail": True}
    off = configmod.parse(SEED.read_text(encoding="utf-8") + '\n[kits.media]\nthumbnail = false\n')
    assert next(k for k in kitmod.describe(off)["kits"] if k["id"] == "media")["options"] == {"thumbnail": False}


# ================================================================ 接上 runtime 與 API

def test_sound_actions_run_by_id(runtime, platform):
    audio = runtime.media.sound.audio
    r = runtime.run_action("sound.volume_up")
    assert r.ok and r.message == "音量 55%" and audio.level == 0.55
    assert runtime.run_action("sound.mic_mute").ok and audio.mic is True
    assert runtime.run_action("sound.volume_mute").ok and audio.speaker_off is True
    audio.has_mic = False
    r = runtime.run_action("sound.mic_mute")
    assert not r.ok and r.skipped and "麥克風" in r.message


def test_media_faster_in_dry_run_is_not_sent_not_an_error(runtime):
    """dry-run 的示範 Chrome（YouTube）不收速度：以前回錯誤，現在是「沒送出」＋原因（契約 4.3、1.2 的規矩 1）。"""
    r = runtime.run_action("media.faster")
    assert not r.ok and r.skipped and "加速" in r.message


def test_the_command_endpoint_takes_the_card_sound_values(client, runtime):
    audio = runtime.media.sound.audio
    post = lambda body: client.post("/api/media/command", headers=auth(), content=json.dumps(body))  # noqa: E731
    r = post({"op": "volume", "value": 0.3})
    assert r.status_code == 200 and r.json()["ok"] and audio.level == 0.3
    assert r.json()["media"]["sound"]["volume"] == 0.3
    assert post({"op": "mic_mute", "value": 1}).json()["media"]["sound"]["mic"] is True
    assert post({"op": "volume_mute", "value": 1}).json()["media"]["sound"]["muted"] is True
    for bad in ({"op": "volume"}, {"op": "volume", "value": 2}, {"op": "volume", "value": True},
                {"op": "volume", "value": "0.5"}, {"op": "volume_up"}, {"op": "volume", "value": 0.5, "x": 1}):
        assert post(bad).status_code == 422, bad
    assert audio.level == 0.3
    snap = client.get("/api/media", headers=auth()).json()
    assert snap["sound"]["available"] and snap["known"][0]["id"] and snap["skip"]["default_names"]


def test_media_settings_are_written_through_the_settings_screen(client):
    s = client.get("/api/settings", headers=auth()).json()
    assert "media" in s["sections"]
    ops = [{"op": "set_section", "section": "media",
            "values": {"seek_seconds": 15, "fallback_keys": ["faster", "slower", "speed_reset"], "auto_press_skip": True,
                       "skip_names": ["略過", "Skip"], "target": "spotify", "speed_step": 0.5}}]
    r = client.post("/api/settings/apply", headers=auth(), content=json.dumps({"rev": s["rev"], "ops": ops}))
    assert r.status_code == 200, r.text
    media = r.json()["settings"]["sections"]["media"]
    assert media["seek_seconds"] == 15 and media["auto_press_skip"] is True and media["skip_names"] == ["略過", "Skip"]
    st = client.get("/api/state", headers=auth()).json()
    assert st["config"]["media"]["seek_seconds"] == 15 and st["config"]["media"]["target"] == "spotify"
    snap = client.get("/api/media", headers=auth()).json()
    assert snap["skip"]["auto"] is True and snap["skip"]["names"] == ["略過", "Skip"]
    # 同一個驗證器：壞的值一個字都不寫
    rev = r.json()["settings"]["rev"]
    bad = [{"op": "set_section", "section": "media", "values": {"seek_seconds": 999, "fallback_keys": ["fly"]}}]
    r = client.post("/api/settings/apply", headers=auth(), content=json.dumps({"rev": rev, "ops": bad}))
    assert r.status_code == 422 and any("seek_seconds" in p for p in r.json()["problems"])
    # null＝拿掉那一個（回到預設）
    ops = [{"op": "set_section", "section": "media", "values": {"skip_names": None, "auto_press_skip": None}}]
    r = client.post("/api/settings/apply", headers=auth(), content=json.dumps({"rev": rev, "ops": ops}))
    media = r.json()["settings"]["sections"]["media"]
    assert "skip_names" not in media and "auto_press_skip" not in media
