#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全局快捷键（Windows）：用 GetAsyncKeyState 轮询，不注入按键、不抢焦点。

为什么不用第三方库：`keyboard` 需要装包，而且它的钩子在某些游戏里会失效；
GetAsyncKeyState 读的是系统级按键状态，游戏独占鼠标键盘时也能读到。
"""

from __future__ import annotations

import sys
import threading
import time

if not sys.platform.startswith("win"):
    GetAsyncKeyState = None
else:
    import ctypes
    GetAsyncKeyState = ctypes.windll.user32.GetAsyncKeyState

VK = {
    "ctrl": 0x11, "control": 0x11,
    "alt": 0x12, "shift": 0x10,
    "win": 0x5B, "space": 0x20, "enter": 0x0D, "return": 0x0D,
    "esc": 0x1B, "escape": 0x1B, "tab": 0x09,
    "`": 0xC0, "-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD, "\\": 0xDC,
    ";": 0xBA, "'": 0xDE, ",": 0xBC, ".": 0xBE, "/": 0xBF,
}
for i in range(1, 13):
    VK["f%d" % i] = 0x6F + i
for c in "abcdefghijklmnopqrstuvwxyz":
    VK[c] = ord(c.upper())
for d in "0123456789":
    VK[d] = ord(d)


def parse_combo(text: str) -> tuple[int, ...] | None:
    parts = [p.strip().lower() for p in (text or "").split("+") if p.strip()]
    if not parts:
        return None
    codes = []
    for p in parts:
        code = VK.get(p)
        if code is None:
            return None
        codes.append(code)
    return tuple(codes)


class HotkeyWatcher(threading.Thread):
    def __init__(self, binds: dict[str, callable], interval: float = 0.06):
        super().__init__(name="ball-hotkeys", daemon=True)
        self.binds = []
        for combo, fn in binds.items():
            codes = parse_combo(combo)
            if codes:
                self.binds.append((codes, fn, combo))
        self._down: dict[tuple, bool] = {c: False for c, _, _ in self.binds}
        self.interval = interval

    def _is_down(self, code: int) -> bool:
        if GetAsyncKeyState is None:
            return False
        return bool(GetAsyncKeyState(code) & 0x8000)

    def run(self):
        if GetAsyncKeyState is None:
            return
        while True:
            time.sleep(self.interval)
            for codes, fn, combo in self.binds:
                active = all(self._is_down(c) for c in codes)
                was = self._down[codes]
                self._down[codes] = active
                if active and not was:          # 只认“按下的那一刻”
                    try:
                        fn()
                    except Exception:
                        pass
