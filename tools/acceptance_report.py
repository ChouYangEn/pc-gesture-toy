"""v0.4.0 的驗收表：跑 ``tests/test_everyday.py``（＋各包自己的測試檔，有的話），印出 A1～A18 每一條過了沒、量到的數字。

    python tools/acceptance_report.py              # 全部（約半分鐘）
    python tools/acceptance_report.py --only A3    # 只跑某幾條（可以寫好幾次）
    python tools/acceptance_report.py --no-owners  # 只跑 test_everyday.py，不跑各包自己的測試檔
    python tools/acceptance_report.py --json out.json   # 另外寫一份 JSON（UTF-8）

每一條的狀態：
  過      這一條的測試全過（負責的包自己的測試檔也全過）
  沒過    有測試失敗——**真的退步了**，要修
  等 Pn   還在等那幾包併回（測試標了 xfail，原因寫著是誰的）；``XPASS``＝其實已經過了，把那個 xfail 拿掉
  網頁    只能在 e2e（Playwright：``GESTURE_TOY_E2E=1 python -m pytest tests/test_e2e.py``）量
  手動    只能在 Windows＋真鏡頭上做：docs/trial-week.md 的 M1～M13

慣例（tests/test_everyday.py 開頭）：測試名 ``test_aNN_…``＝第 NN 條；數字用 ``record_property("acceptance", {...})`` 記，
``n_`` 開頭的跨參數加總。說明：docs/acceptance.md。純標準庫＋pytest，不碰鏡頭、不送按鍵。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

EVERYDAY = "tests/test_everyday.py"

# (編號, 條件, 目標, 負責的包自己的測試檔)：docs/plans/v040-experience.md 5.5
ITEMS: list[tuple[str, str, str, tuple[str, ...]]] = [
    ("A1", "向上滑的成功率（容易）", "≥ 90%", ("tests/test_swipe_realism.py",)),
    ("A2", "每 3 格掉 1 格的向上滑", "≥ 80%", ()),
    ("A3", "日常動作，預設綁定", "0 動作、0 點擊", ()),
    ("A4", "日常動作，空中滑鼠開著", "0 點擊、0 按著", ()),
    ("A5", "暫停／回來（11.10 的 18＋4.3 的 6）", "全過", ("tests/test_presence.py", "tests/test_navigator.py")),
    ("A6", "暫停或關之後", "沒有按著的鍵", ("tests/test_air_mouse.py",)),
    ("A7", "快捏快放進入／捏住調位置誤進入", "≥ 90%／0%", ()),
    ("A8", "新增一個工具", "≤ 4 點擊＋1 輸入", ()),
    ("A9", "全新的設定資料夾，首頁每一項", "成功或沒送出＋原因", ("tests/test_kits.py",)),
    ("A10", "440 px 的每一頁", "0 錯誤、不被蓋住、有名字", ()),
    ("A11", "鏡頭執行緒丟例外", "不掛、關＋人話、重試", ("tests/test_camera_lifecycle.py",)),
    ("A12", "0.3.0 的設定檔", "不改字讀得進來、行為相同", ("tests/test_config.py",)),
    ("A13", "內建工具組升級", "讀得進來、修改都在", ("tests/test_kits.py",)),
    ("A14", "手勢完成 → 光／球有反應", "p95 ≤ 150 ms", ()),
    ("A15", "叫出 → 可以操作", "p95 ≤ 400 ms", ()),
    ("A16", "最愛的功能：手勢開始 → 送出", "≤ 1.5 s", ()),
    ("A17", "滑鼠的每一個鍵；食指捏 1000 次", "全過；右／中鍵 0", ("tests/test_mouse_buttons.py",
                                                       "tests/test_cursor_realism.py")),
    ("A18", "我的東西、紀錄與隱私", "全過；off 時 0 筆", ("tests/test_myfiles.py", "tests/test_history.py")),
    ("§4", "難的條件：暗、模糊、掉格、左撇子、累了（4.7～4.9）", "滑動 ≥ 80%、誤觸 0（暫定）", ()),
    ("字串", "畫面不再說「解鎖」「手勢鎖」", "0 個", ()),
]
WEB_ONLY = {"A8", "A10", "A14", "A15"}   # 這幾條的主體在 e2e；test_everyday 只確定那一步在
MANUAL = ["M1", "M2", "M3", "M4", "M5", "M6", "M7", "M7b", "M8", "M9", "M10", "M11", "M12", "M13"]


@dataclass
class Result:
    node: str
    outcome: str          # pass｜fail｜xfail｜xpass｜skip
    reason: str = ""
    numbers: dict = field(default_factory=dict)


class Collector:
    """pytest 外掛：每一個測試的結果、xfail 的原因、``record_property("acceptance", …)`` 記的數字。"""

    def __init__(self) -> None:
        self.results: list[Result] = []

    def pytest_runtest_logreport(self, report) -> None:
        if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
            xf = getattr(report, "wasxfail", None)
            if report.passed:
                outcome = "xpass" if xf is not None else "pass"
            elif report.skipped:
                outcome = "xfail" if xf is not None else "skip"
            else:
                outcome = "fail"
            nums = {}
            for name, value in report.user_properties:
                if name == "acceptance" and isinstance(value, dict):
                    nums.update(value)
            self.results.append(Result(report.nodeid, outcome, xf or "", nums))


def item_of(node: str) -> str | None:
    """測試 → 第幾條：參數裡有 A 幾就是那一條（``[A8]``、``[A13-test_kits]``），不然看名字 ``test_aNN_``。"""
    m = re.search(r"\[(A\d+)\b", node)
    if m:
        return m.group(1)
    name = node.split("::")[-1]
    if name.startswith("test_wording"):
        return "字串"
    if name.startswith("test_s4_"):
        return "§4"
    m = re.match(r"test_a(\d+)_", name)
    return f"A{int(m.group(1))}" if m else None


def summarize_numbers(results: list[Result]) -> str:
    sums: dict[str, float] = defaultdict(float)
    other: dict[str, list] = defaultdict(list)
    for r in results:
        for k, v in r.numbers.items():
            if k.startswith("n_") and isinstance(v, (int, float)):
                sums[k[2:]] += v
            elif v not in other[k]:
                other[k].append(v)
    parts = [f"{k}={round(v, 2):g}" for k, v in sums.items()]
    for k, vs in other.items():
        shown = vs[0] if len(vs) == 1 else vs
        parts.append(f"{k}={json.dumps(shown, ensure_ascii=False)}")
    return " ".join(parts)


def packages(reasons: list[str]) -> str:
    """xfail 的原因「P1、P5：……」→「P1、P5」。"""
    out: list[str] = []
    for r in reasons:
        head = r.split("：", 1)[0]
        for p in re.split(r"[、,]\s*", head):
            if p and p not in out:
                out.append(p)
    return "、".join(out)


def status(item: str, mine: list[Result], owners: dict[str, list[Result]]) -> str:
    """一條的狀態：有失敗＝沒過；有 xfail＝等那幾包（各包的測試檔還沒有，test_everyday 有一條 xfail 等它）；其他＝過。"""
    outcomes = [r.outcome for r in mine] + [r.outcome for rs in owners.values() for r in rs]
    if "fail" in outcomes:
        return "沒過"
    waiting = [r.reason for r in mine if r.outcome == "xfail"]
    if waiting:
        return "等 " + packages(waiting)
    if item in WEB_ONLY:
        return "網頁"
    if not mine:
        return "—"
    if "xpass" in outcomes:
        return "過（有 XPASS）"
    return "過"


def run(only: list[str], owners: bool) -> tuple[list[Result], dict[str, list[str]]]:
    import pytest

    want = [i for i in ITEMS if not only or i[0] in only]
    files = [EVERYDAY]
    missing: dict[str, list[str]] = {}
    if owners:
        for item, _, _, paths in want:
            for p in paths:
                if (ROOT / p).is_file():
                    if p not in files:
                        files.append(p)
                else:
                    missing.setdefault(item, []).append(p)
    args = [str(ROOT / f) for f in files] + ["-q", "--no-header", "--tb=line", "-p", "no:cacheprovider",
                                            "-o", "addopts=", "--rootdir", str(ROOT)]
    if only:
        keys = [f"test_a{int(i[1:]):02d}" if i.startswith("A") else "test_s4" if i == "§4" else "test_wording" for i in only]
        keys += [f"[{i}" for i in only if i.startswith("A")]
        # 各包自己的測試檔整個跑；test_everyday 只跑那幾條
        args += ["-k", " or ".join(keys + [Path(f).stem for f in files if f != EVERYDAY])]
    col = Collector()
    pytest.main(args, plugins=[col])
    return col.results, missing


def table(results: list[Result], missing: dict[str, list[str]], only: list[str]) -> tuple[str, list[dict]]:
    by_item: dict[str, list[Result]] = defaultdict(list)
    by_file: dict[str, list[Result]] = defaultdict(list)
    for r in results:
        f = r.node.split("::")[0]
        if f.endswith(Path(EVERYDAY).name):
            it = item_of(r.node)
            if it:
                by_item[it].append(r)
        else:
            by_file[Path(f).name].append(r)
    rows, data = [], []
    for item, title, target, paths in ITEMS:
        if only and item not in only:
            continue
        mine = by_item.get(item, [])
        own = {Path(p).name: by_file.get(Path(p).name, []) for p in paths if Path(p).name in by_file}
        st = status(item, mine, own)
        counts = defaultdict(int)
        for r in mine:
            counts[r.outcome] += 1
        tests = " ".join(f"{k} {v}" for k, v in sorted(counts.items()))
        extra = []
        for name, rs in own.items():
            bad = sum(r.outcome == "fail" for r in rs)
            extra.append(f"{name} {len(rs) - bad}/{len(rs)}")
        for p in missing.get(item, []):
            extra.append(f"{Path(p).name} 還沒有")
        nums = summarize_numbers(mine)
        rows.append((item, title, target, st, tests, nums, "；".join(extra)))
        data.append({"item": item, "title": title, "target": target, "status": st, "tests": dict(counts),
                     "numbers": [r.numbers for r in mine if r.numbers], "owner_suites": extra,
                     "waiting_for": sorted({r.reason for r in mine if r.outcome == "xfail"})})
    lines = ["v0.4.0 驗收（docs/plans/v040-experience.md 5.5；說明 docs/acceptance.md）", ""]
    for item, title, target, st, tests, nums, extra in rows:
        lines.append(f"{item:<4} {st:<14} {title}（目標 {target}）")
        lines.append(f"       測試：{tests or '—'}" + (f"　各包的測試檔：{extra}" if extra else ""))
        if nums:
            lines.append(f"       數字：{nums}")
    lines += ["", "要人在 Windows＋真鏡頭上做的：" + "、".join(MANUAL) + "（docs/trial-week.md）"]
    return "\n".join(lines), data


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python tools/acceptance_report.py", description=__doc__.split("\n")[0])
    ap.add_argument("--only", action="append", default=[], help="只跑這幾條（A1…A18、§4、字串）")
    ap.add_argument("--no-owners", action="store_true", help="不跑各包自己的測試檔")
    ap.add_argument("--json", type=Path, help="另外寫一份 JSON")
    args = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # 導到檔案時也是 UTF-8（Windows 預設 cp950）
    except (AttributeError, ValueError):
        pass
    only = [o.upper() if o.lower().startswith("a") else o for o in args.only]
    results, missing = run(only, not args.no_owners)
    text, data = table(results, missing, only)
    sys.stdout.write("\n" + text + "\n")
    if args.json:
        args.json.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return 1 if any(d["status"] == "沒過" for d in data) else 0


if __name__ == "__main__":
    raise SystemExit(main())
