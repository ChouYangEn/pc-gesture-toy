"""平台層：Windows 是真的，其他都是 dry-run。"""

from __future__ import annotations

import logging
import os

from .base import CommandResult, Foreground, Platform, PlatformError
from .dryrun import DryRunPlatform

log = logging.getLogger(__name__)

__all__ = ["CommandResult", "Foreground", "Platform", "PlatformError", "DryRunPlatform", "get_platform"]


def get_platform(dry_run: bool = False) -> Platform:
    if dry_run:
        return DryRunPlatform()
    if os.name == "nt":
        from .win32 import WindowsPlatform

        return WindowsPlatform()
    log.warning("不是 Windows：自動改用 dry-run（只記錄、不執行）")
    return DryRunPlatform()
