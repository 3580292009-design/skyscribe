#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""悬浮球：不抢焦点的小圆点，盖在游戏上。

两种形态：
  dot  —— 默认。一个 76px 的小圆，不写字，状态全靠颜色和呼吸表达：
          绿 = 在线且锁到窗口；琥珀 = 没锁定窗口 / 没发进去；灰 = 演示模式；
          蓝 = 正在读屏或等模型（外圈会呼吸）；发完闪一下绿，失败闪一下琥珀。
  card —— 带一句台词的卡片（老样子），想看得详细时用。

为什么要它：以前要切回网页才能看/点，而切网页就把游戏挤到后台，按键容易打进浏览器。
这个小球用 WS_EX_NOACTIVATE 启动，点它也不会抢走游戏焦点。
"""

from __future__ import annotations

import os
import sys
import threading
import time
import tkinter as tk

THEMES = {
    "ice": {
        "name": "冰蓝",
        "card": "#F6FAFF", "border": "#CFE1F5", "gloss": "#FFFFFF",
        "text": "#16324F", "sub": "#6D87A0", "accent": "#3B82D6", "accent_text": "#FFFFFF",
        "dot_on": "#3FBF8F", "dot_warn": "#E2A33C", "dot_off": "#C2CFDC",
    },
    "milk": {
        "name": "奶白",
        "card": "#FFFCF4", "border": "#EFE1C6", "gloss": "#FFFFFF",
        "text": "#4A3A25", "sub": "#9A8A73", "accent": "#C89A4E", "accent_text": "#FFFFFF",
        "dot_on": "#7FB65A", "dot_warn": "#DFA33C", "dot_off": "#D6CBBA",
    },
    "mint": {
        "name": "青瓷",
        "card": "#F4FDFA", "border": "#CBE9E0", "gloss": "#FFFFFF",
        "text": "#1F4A44", "sub": "#6F948C", "accent": "#2F9C86", "accent_text": "#FFFFFF",
        "dot_on": "#57BFA4", "dot_warn": "#DFA33C", "dot_off": "#C4DBD4",
    },
    "lilac": {
        "name": "丁香",
        "card": "#F9F7FF", "border": "#DED5F3", "gloss": "#FFFFFF",
        "text": "#3A3159", "sub": "#8B80A6", "accent": "#7B6AC0", "accent_text": "#FFFFFF",
        "dot_on": "#6FBEA0", "dot_warn": "#DFA33C", "dot_off": "#CFC6E0",
    },
}

CHROMA = "#FF00FE"
CHROMA_RGB = (255, 0, 254)

# 悬浮球在屏幕上的位置（读屏要把这一块屏蔽掉）
BALL_STATE: dict = {"rect": None}


def ball_rect():
    return BALL_STATE.get("rect")


class Ball:
    SIZE = {"dot": (76, 76), "card": (342, 142)}
    RADIUS = 20

    def __init__(self, app, url: str, theme: str = "ice", shape: str = "dot"):
        self.app = app
        self.url = url
        self.theme_name = theme if theme in THEMES else "ice"
        self.t = THEMES[self.theme_name]
        self.shape = shape if shape in self.SIZE else "dot"
        self.W, self.H = self.SIZE[self.shape]

        self.msg = "我在这儿。要不要接一句？"
        self.sub = "等你开口"
        self.state = "idle"          # idle / busy / ok / fail
        self._flash_until = 0.0
        self._busy = False
        self._drag = None
        self._pulse = 0
        self._last_npc_id = 0
        self._pending = None         # (文本, 是否成功)
        self._click_at = None
        self._win_ok = None          # 后台线程缓存：None=未知/演示，True=锁到窗口，False=没锁
        self._hidden = False
        self._skin_src: str = ""
        self._skin_cache: dict[int, object] = {}
        self._skin_tried = False
        self._auto_hidden = False     # 网页/桌面在前台时自动收起，避免挡住网页文字
        self._fg_is_game: bool | None = None
        self._actions: list = []      # 别的线程要主线程做的事，排队交给 _tick
        self._moved = False

        self.root = tk.Tk()
        self.root.title("小光")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        try:
            self.root.attributes("-alpha", 0.96)
            self.root.attributes("-transparentcolor", CHROMA)
        except Exception:
            pass
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x, y = sw - self.W - 30, int(sh * 0.68)
        self.root.geometry("%dx%d+%d+%d" % (self.W, self.H, x, y))
        BALL_STATE["rect"] = (x, y, self.W, self.H)

        self.canvas = tk.Canvas(self.root, width=self.W, height=self.H, bg=CHROMA,
                                highlightthickness=0, bd=0)
        self.canvas.pack()
        self._build()
        self._no_activate()
        if os.environ.get("SKY_BALL_NOMENU") != "1":
            self._bind_menu()
        self.canvas.bind("<B1-Motion>", self._drag_move)
        self.canvas.bind("<ButtonRelease-1>", self._drag_end)
        self.root.bind("<B1-Motion>", self._drag_move)
        self.root.bind("<ButtonRelease-1>", self._drag_end)
        self._tick()
        if os.environ.get("SKY_BALL_NOWATCH") != "1":
            self._watch_log()
            self._watch_status()
            self._hotkeys()

    # ---------------- 画
    def _rr(self, x1, y1, x2, y2, r, **kw):
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
               x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return self.canvas.create_polygon(pts, smooth=True, splinesteps=24, **kw)

    def _build(self):
        c, t = self.canvas, self.t
        c.delete("all")
        self.W, self.H = self.SIZE[self.shape]
        c.configure(width=self.W, height=self.H, bg=CHROMA)
        if self.shape == "dot":
            cx, cy = self.W / 2, self.H / 2
            r = min(self.W, self.H) / 2 - 12
            self.ring = c.create_oval(cx - r - 4, cy - r - 4, cx + r + 4, cy + r + 4,
                                      outline=t["dot_off"], width=4)
            self.disc = c.create_oval(cx - r, cy - r, cx + r, cy + r,
                                      fill=t["card"], outline=t["border"], width=1)
            self.gloss = c.create_arc(cx - r + 6, cy - r + 6, cx + r - 6, cy + r - 6,
                                      start=96, extent=72, style="arc",
                                      outline=t["gloss"], width=3)
            photo = self._skin(int(r * 2) - 3)
            if photo is not None:
                self.skin_id = c.create_image(cx, cy, image=photo)
                self.core = None          # 有头像时，颜色只走外圈光环
                c.delete(self.gloss)
                self.gloss = None
                c.tag_raise(self.ring)
            else:
                self.skin_id = None
                self.core = c.create_oval(cx - 8, cy - 8, cx + 8, cy + 8,
                                          fill=t["dot_on"], outline="")
            c.bind("<Button-1>", self._dot_click)
        else:
            self._rr(6, 6, self.W - 6, self.H - 6, self.RADIUS,
                     fill=t["card"], outline=t["border"], width=1, tags=("body",))
            self._rr(6, 6, self.W - 6, 46, self.RADIUS, fill=t["gloss"], outline="", tags=("body",))
            c.create_line(10, 46, self.W - 10, 46, fill=t["border"], width=1, tags=("body",))
            self.ring = c.create_oval(20, 21, 30, 31, fill=t["dot_off"], outline="", tags=("body",))
            c.create_text(38, 26, text="小光", anchor="w", fill=t["text"],
                          font=("Microsoft YaHei UI", 10, "bold"), tags=("body",))
            self.sub_id = c.create_text(self.W - 20, 26, text=self.sub, anchor="e",
                                        fill=t["sub"], font=("Microsoft YaHei UI", 8), tags=("body",))
            self.msg_id = c.create_text(20, 56, text=self.msg, anchor="nw", width=self.W - 42,
                                        fill=t["text"], font=("Microsoft YaHei UI", 9), tags=("body",))
            bx1, bx2, by1, by2 = 20, 118, self.H - 40, self.H - 12
            self._rr(bx1, by1, bx2, by2, 14, fill=t["accent"], outline="", tags=("say",))
            c.create_text((bx1 + bx2) / 2, (by1 + by2) / 2, text="接一句", fill=t["accent_text"],
                          font=("Microsoft YaHei UI", 9, "bold"), tags=("say",))
            w1, w2 = 130, 218
            self._rr(w1, by1, w2, by2, 14, fill=t["card"], outline=t["border"], width=1, tags=("web",))
            c.create_text((w1 + w2) / 2, (by1 + by2) / 2, text="打开网页", fill=t["text"],
                          font=("Microsoft YaHei UI", 9), tags=("web",))
            c.create_text(self.W - 30, (by1 + by2) / 2, text="×", fill=t["sub"],
                          font=("Microsoft YaHei UI", 12), tags=("quit",))
            c.tag_bind("say", "<Button-1>", lambda e: self.say())
            c.tag_bind("web", "<Button-1>", lambda e: self.open_web())
            c.tag_bind("quit", "<Button-1>", lambda e: self.root.quit())
            c.tag_bind("body", "<Button-1>", self._drag_start)

        self._paint()

    def _state_color(self) -> str:
        t = self.t
        if self.state == "busy":
            return t["accent"]
        if self.state in ("ok", "fail") and time.time() < self._flash_until:
            return t["dot_on"] if self.state == "ok" else t["dot_warn"]
        win = self._window_ok()
        if win is None:
            return t["dot_off"]
        return t["dot_on"] if win else t["dot_warn"]

    def _window_ok(self):
        """只读缓存。主线程里绝不调用 bridge.status()（它会拿锁、可能等好几秒，球就卡住）。"""
        return self._win_ok

    def _paint(self):
        t = self.t
        color = self._state_color()
        if self.shape == "dot":
            self.canvas.itemconfig(self.ring, outline=color,
                                   width=6 if self.state == "busy" else 4)
            self.canvas.itemconfig(self.disc, fill=t["card"], outline=t["border"])
            if self.core is not None:
                self.canvas.itemconfig(self.core, fill=color)
        else:
            self.canvas.itemconfig(self.ring, fill=color)
            self.canvas.itemconfig(self.msg_id, text=self.msg, fill=t["text"])
            self.canvas.itemconfig(self.sub_id, text=self.sub, fill=t["sub"])

    def _anim(self):
        """忙的时候让外圈呼吸，别让人以为卡住了。"""
        if self.state == "busy" and self.shape == "dot":
            self._pulse = (self._pulse + 1) % 4
            self.canvas.itemconfig(self.ring, width=7 if self._pulse in (0, 1) else 4)
        self.root.after(240, self._anim)

    def set_theme(self, name):
        if name not in THEMES:
            return
        self.theme_name = name
        self.t = THEMES[name]
        self._build()

    def set_shape(self, shape):
        if shape not in self.SIZE:
            return
        self.shape = shape
        self.W, self.H = self.SIZE[shape]
        self.root.geometry("%dx%d" % (self.W, self.H))
        self._build()
        self._sync_rect()

    def _sync_rect(self):
        BALL_STATE["rect"] = (self.root.winfo_x(), self.root.winfo_y(), self.W, self.H)

    # ---------------- 自定义头像（图床链接 / 本地图片）
    def _skin_source(self) -> str:
        return (((self.app.config.get("ui") or {}).get("ball_image")) or "").strip()

    def _cache_path(self) -> str:
        return os.path.join(os.path.dirname(os.path.abspath(__file__)), "ball_skin_cache.img")

    def _read_skin_bytes(self, src: str) -> bytes:
        if os.path.isfile(src):
            with open(src, "rb") as f:
                return f.read()
        import urllib.request
        req = urllib.request.Request(src, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) SkyCompanion/4",
        })
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = resp.read()
        if len(data) > 12 * 1024 * 1024:
            raise ValueError("图片太大（超过 12MB）")
        try:
            with open(self._cache_path(), "wb") as f:
                f.write(data)
        except Exception:
            pass
        return data

    def _skin(self, size: int):
        """把图片裁成圆形贴进球里；状态颜色交给外圈光环，不会被图案吃掉。"""
        if size <= 8:
            return None
        if size in self._skin_cache:
            return self._skin_cache[size]
        src = self._skin_source()
        if not src:
            return None
        try:
            from io import BytesIO

            from PIL import Image, ImageDraw, ImageOps
        except Exception as exc:
            print("悬浮球头像：没装 Pillow，跳过（", exc, "）")
            return None
        data = b""
        try:
            data = self._read_skin_bytes(src)
        except Exception as exc:
            try:
                with open(self._cache_path(), "rb") as f:
                    data = f.read()
                print("悬浮球头像：这次没下载成功，改用上次缓存（", exc, "）")
            except Exception:
                print("悬浮球头像：取图失败，继续用圆点。", exc)
                return None
        try:
            im = Image.open(BytesIO(data)).convert("RGBA")
        except Exception as exc:
            print("悬浮球头像：这个链接不是能打开的图片。", exc)
            return None
        im = ImageOps.fit(im, (size * 4, size * 4), Image.LANCZOS, centering=(0.5, 0.4))
        mask = Image.new("L", (size * 4, size * 4), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
        mask = mask.resize((size, size), Image.LANCZOS)
        flat = Image.new("RGB", (size, size), CHROMA_RGB)
        flat.paste(im.resize((size, size), Image.LANCZOS), (0, 0), mask)
        # 先落成 PNG 再交给 Tk 自己的 PhotoImage：不依赖 Pillow 的 _imagingtk，
        # 那个模块在部分 Python/Tk 组合里会直接报 "bad argument type"。
        png_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ball_skin_%d.png" % size)
        try:
            flat.save(png_path, "PNG")
            photo = tk.PhotoImage(file=png_path)
        except Exception as exc:
            print("悬浮球头像：贴图失败，继续用圆点。", exc)
            return None
        self._skin_cache[size] = photo
        return photo

    # ---------------- 不抢焦点
    def _no_activate(self):
        if not sys.platform.startswith("win"):
            return
        try:
            import ctypes
            user32 = ctypes.windll.user32
            hwnd = user32.GetAncestor(self.root.winfo_id(), 2) or self.root.winfo_id()
            GWL_EXSTYLE = -20
            WS_EX_NOACTIVATE = 0x08000000
            WS_EX_TOOLWINDOW = 0x00000080
            cur = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, cur | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
        except Exception as exc:
            print("悬浮球：设置“不抢焦点”失败（点它可能会抢走游戏焦点）：", exc)

    # ---------------- 点击 / 拖动
    def _dot_click(self, e):
        self._moved = False
        self._click_at = (e.x_root, e.y_root)
        self.root.after(90, self._maybe_click)

    def _maybe_click(self):
        if self._drag or self._moved or not self._click_at:
            return
        if self._flash_until > 0 and self.state == "busy":
            return
        self.say()

    def _drag_start(self, e):
        self._drag = (e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y())

    def _drag_move(self, e):
        self._moved = True
        if not self._drag:
            self._drag = (self.W // 2, self.H // 2)
        self.root.geometry("+%d+%d" % (e.x_root - self._drag[0], e.y_root - self._drag[1]))
        self._sync_rect()

    def _drag_end(self, e):
        self._drag = None
        self._sync_rect()

    # ---------------- 右键菜单
    def _bind_menu(self):
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label="接一句（读屏→生成→发送）", command=self.say)
        self.auto_var = tk.BooleanVar(value=bool(self.app.config.get("automation", {}).get("enabled")))
        m.add_checkbutton(label="后台自动接话", onvalue=True, offvalue=False, variable=self.auto_var,
                          command=self._toggle_auto)
        m.add_separator()
        theme_menu = tk.Menu(m, tearoff=0)
        for key, val in THEMES.items():
            theme_menu.add_command(label=val["name"], command=lambda k=key: self.set_theme(k))
        m.add_cascade(label="配色", menu=theme_menu)
        shape_menu = tk.Menu(m, tearoff=0)
        shape_menu.add_command(label="小圆点（不带字）", command=lambda: self.set_shape("dot"))
        shape_menu.add_command(label="卡片（带一句台词）", command=lambda: self.set_shape("card"))
        m.add_cascade(label="形态", menu=shape_menu)
        m.add_command(label="打开网页控制台", command=self.open_web)
        m.add_separator()
        m.add_command(label="退出陪聊台", command=self.root.quit)

        def popup(e):
            try:
                m.tk_popup(e.x_root, e.y_root)
            finally:
                m.grab_release()

        self.canvas.bind("<Button-3>", popup)

    def _toggle_auto(self):
        self.app.config.setdefault("automation", {})["enabled"] = bool(self.auto_var.get())
        self.app.save_config()
        self.sub = "自动接话中" if self.auto_var.get() else "已暂停"

    # ---------------- 动作
    def say(self):
        if self._busy:
            return
        self._busy = True
        self.state = "busy"
        self.msg = "在想…"
        self.sub = "读屏中"
        self._paint()

        def work():
            ok_flag = True
            out = ""
            try:
                r = self.app.auto_step()
                if r is None:
                    out = "没读到新的话"
                else:
                    n = len(r.get("sent") or [])
                    out = (r.get("reply") or "").strip()
                    v = self.app.bridge.last_verify
                    if n and v not in ("ok", "skip", "unverified"):
                        ok_flag = False
            except Exception as exc:
                ok_flag = False
                out = "出错了：" + str(exc)
            self._pending = (out, ok_flag)

        threading.Thread(target=work, name="ball-say", daemon=True).start()

    def open_web(self):
        try:
            import webbrowser
            webbrowser.open(self.url)
        except Exception:
            pass

    def _watch_log(self):
        """自动接话的结果也变成颜色反馈，不再贴字。"""
        def work():
            while True:
                time.sleep(1.0)
                try:
                    items = [i for i in self.app.log_items if i.get("role") == "npc"]
                except Exception:
                    continue
                if not items:
                    continue
                last = items[-1]
                if last.get("id") == self._last_npc_id or self._busy:
                    continue
                self._last_npc_id = last.get("id")
                n = len(last.get("sent") or [])
                v = last.get("verify")
                self.msg = (last.get("text") or "").strip()
                if n:
                    good = v in ("ok", "skip", "unverified")
                    self.sub = "已打进游戏" if good else "画面没确认"
                    self._pending = (None, good)
                else:
                    self.sub = "预览"

        threading.Thread(target=work, name="ball-watch", daemon=True).start()

    def _watch_status(self):
        def work():
            while True:
                time.sleep(1.2)
                try:
                    st = self.app.bridge.status()
                    self._win_ok = None if st.get("fake") else bool(st.get("window"))
                except Exception:
                    self._win_ok = None

        threading.Thread(target=work, name="ball-status", daemon=True).start()

    def _hotkeys(self):
        """全局快捷键：鼠标被游戏占用时也能喊小光接一句。"""
        try:
            from hotkeys import HotkeyWatcher
        except Exception as exc:
            print("快捷键不可用：", exc)
            return
        ui = self.app.config.get("ui") or {}
        binds = {
            (ui.get("hotkey_say") or "ctrl+alt+s"): lambda: self._post(self.say),
            (ui.get("hotkey_toggle") or "ctrl+alt+p"): lambda: self._post(self._hotkey_toggle_auto),
            (ui.get("hotkey_hide") or "ctrl+alt+h"): lambda: self._post(self._toggle_hide),
        }
        try:
            self._hotkey_watcher = HotkeyWatcher(binds)
            self._hotkey_watcher.start()
            print("快捷键：", "；".join("%s＝%s" % (k, v) for k, v in
                                  [("接一句", ui.get("hotkey_say") or "ctrl+alt+s"),
                                   ("暂停/继续", ui.get("hotkey_toggle") or "ctrl+alt+p"),
                                   ("显示/隐藏", ui.get("hotkey_hide") or "ctrl+alt+h")]))
        except Exception as exc:
            print("快捷键启动失败（不影响点球）：", exc)

    def _post(self, fn):
        """把动作排队到主线程。快捷键线程里绝不能直接碰 Tk。"""
        self._actions.append(fn)

    def _hotkey_toggle_auto(self):
        cur = bool(self.app.config.get("automation", {}).get("enabled"))
        self.app.config.setdefault("automation", {})["enabled"] = not cur
        self.app.save_config()
        self._pending = ("自动接话已" + ("打开" if not cur else "暂停"), not cur)

    # ---------------- 只在该出现的时候出现
    @staticmethod
    def _foreground_title() -> str:
        if not sys.platform.startswith("win"):
            return ""
        try:
            import ctypes
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            buf = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, buf, 512)
            return buf.value or ""
        except Exception:
            return ""

    GAME_HINTS = ("光·遇", "光遇", "sky: children", "sky children")
    NOT_GAME_HINTS = ("陪聊台", "sky companion", "companion", "127.0.0.1", "localhost",
                      "chrome", "edge", "firefox", "浏览器", "豆包", "doubao", "explorer", "资源管理器")

    def _is_game_foreground(self, title: str) -> bool:
        low = (title or "").lower()
        if not low:
            return False
        if any(k in low for k in self.NOT_GAME_HINTS):
            return False
        return any(k in low for k in self.GAME_HINTS)

    def _watch_foreground(self):
        """网页一拿到前台，就把球收起来——否则它会盖住面板上的字。
        游戏回到前台，球自动回来。用 F4 手动隐藏时不参与。"""
        if (self.app.config.get("ui") or {}).get("ball_only_in_game", True) is False:
            return

        def work():
            while True:
                time.sleep(0.8)
                title = self._foreground_title()
                if not title:
                    continue
                want_show = self._is_game_foreground(title)
                if want_show != self._fg_is_game:
                    self._fg_is_game = want_show
                    self._post(self._apply_auto_visibility)

        threading.Thread(target=work, name="ball-fg", daemon=True).start()

    def _apply_auto_visibility(self):
        self._auto_hidden = not bool(self._fg_is_game)
        try:
            if self._hidden or self._auto_hidden:
                self.root.withdraw()
                BALL_STATE["rect"] = None
            else:
                self.root.deiconify()
                self.root.attributes("-topmost", True)
                BALL_STATE["rect"] = (self.root.winfo_x(), self.root.winfo_y(), self.W, self.H)
        except Exception:
            pass

    def _toggle_hide(self):
        self._hidden = not self._hidden
        try:
            if self._hidden:
                self.root.withdraw()
            else:
                self.root.deiconify()
                self.root.attributes("-topmost", True)
        except Exception:
            pass
        BALL_STATE["rect"] = None if (self._hidden or self._auto_hidden) else (
            self.root.winfo_x(), self.root.winfo_y(), self.W, self.H)

    def _tick(self):
        while self._actions:
            try:
                self._actions.pop(0)()
            except Exception as exc:
                print("悬浮球动作出错：", exc)
        if self._pending:
            text, ok_flag = self._pending
            self._pending = None
            if text:
                self.msg = text[:80]
            self.state = "ok" if ok_flag else "fail"
            self._flash_until = time.time() + 1.5
            self._busy = False
            self.root.after(1500, self._end_flash)
        self._paint()
        self.root.after(600, self._tick)

    def _end_flash(self):
        if self.state in ("ok", "fail"):
            self.state = "idle"
            self._paint()

    def run(self):
        self._watch_foreground()
        self._anim()
        self.root.mainloop()


def start(app, url: str, theme: str = "ice", shape: str = "dot") -> None:
    """在当前线程跑 Tk 主循环（Windows 上必须主线程）。"""
    Ball(app, url, theme, shape).run()
