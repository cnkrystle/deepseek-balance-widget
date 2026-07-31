#!/usr/bin/env python3
"""
DeepSeek Balance Widget — 桌面余额小挂件
Tesla 车机风格 UI：黑色主题、圆角、极简设计。

依赖（Python 内置，零额外安装）:
  - tkinter, json, threading, urllib.request

可选依赖（系统托盘）:
  - pip install pystray Pillow
"""

import json
import sys
import time
import threading
import urllib.request
import urllib.error
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, simpledialog

# ── Constants ────────────────────────────────────────────────────────
APP_NAME = "DeepSeek 余额"

def _app_dir():
    """可执行文件所在目录（兼容 PyInstaller 打包）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).parent

CONFIG_FILE = _app_dir() / "config.json"
API_URL = "https://api.deepseek.com/user/balance"
DEFAULT_REFRESH_MINUTES = 5

# Tesla-style dimensions
WINDOW_W = 270
WINDOW_H = 240
RADIUS = 18              # corner radius
PAD = 20                 # internal padding

# Dock / auto-hide
DOCK_STRIP = 6           # visible strip px when docked
DOCK_EDGE  = "right"     # dock to which screen edge
ANIM_STEP  = 6           # px per frame when sliding
ANIM_MS    = 10          # ms between animation frames
POLL_MS    = 120         # ms between mouse position checks
DOCK_DELAY = 1000        # ms to wait before auto-docking

# ── Tesla Color Palette ──────────────────────────────────────────────
C_CARD        = "#0d0d0d"    # 卡片背景 (very dark, near-black)
C_BG_BTN      = "#1a1a1a"    # 按钮 / 分隔线
C_HOVER       = "#2a2a2a"    # hover 态
C_TEXT        = "#ffffff"    # 主文字 (白)
C_LABEL       = "#999999"    # 标签文字 (灰)
C_DIM         = "#555555"    # 弱化文字
C_RED         = "#e82127"    # Tesla 红 (仅用于"已消耗"接近上限时)
C_GREEN       = "#34c759"    # 用量健康


# ── Config Manager ───────────────────────────────────────────────────
class ConfigManager:
    def __init__(self):
        self.data = {
            "api_key": "",
            "initial_total_balance": None,
            "refresh_interval_minutes": DEFAULT_REFRESH_MINUTES,
            "window_x": None,
            "window_y": None,
        }
        self.load()

    def load(self):
        if CONFIG_FILE.exists():
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    self.data.update(json.load(f))
            except (json.JSONDecodeError, IOError):
                pass

    def save(self):
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)

    @property
    def api_key(self):          return self.data.get("api_key", "")
    @api_key.setter
    def api_key(self, v):       self.data["api_key"] = v; self.save()

    @property
    def initial_balance(self):  return self.data.get("initial_total_balance")
    @initial_balance.setter
    def initial_balance(self, v): self.data["initial_total_balance"] = v; self.save()

    @property
    def refresh_interval(self): return self.data.get("refresh_interval_minutes", DEFAULT_REFRESH_MINUTES)
    @refresh_interval.setter
    def refresh_interval(self, v): self.data["refresh_interval_minutes"] = v; self.save()


# ── API Client ───────────────────────────────────────────────────────
class DeepSeekAPI:
    @staticmethod
    def get_balance(api_key: str) -> dict:
        req = urllib.request.Request(API_URL)
        req.add_header("Authorization", f"Bearer {api_key}")
        req.add_header("Accept", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            if e.code == 401:
                raise Exception("API Key 无效")
            if e.code == 403:
                raise Exception("API Key 无权限")
            raise Exception(f"HTTP {e.code}: {body[:200]}")
        except urllib.error.URLError as e:
            raise Exception(f"网络错误 — {e.reason}")
        except json.JSONDecodeError:
            raise Exception("API 返回格式异常")


# ── Optional: Tray Icon ──────────────────────────────────────────────
try:
    import pystray
    from PIL import Image, ImageDraw
    TRAY_AVAILABLE = True
except ImportError:
    TRAY_AVAILABLE = False


# ═══════════════════════════════════════════════════════════════════════
#  Main Widget
# ═══════════════════════════════════════════════════════════════════════
class BalanceWidget:
    def __init__(self):
        self.config = ConfigManager()
        self.balance_data = None
        self.error_message = None
        self._refreshing = False
        self._tray_icon = None
        self._auto_refresh_id = None
        self._drag_xy = (0, 0)

        # Dock / auto-hide state
        self._docked = False
        self._animating = False
        self._auto_hide_enabled = True
        self._poll_job = None
        self._auto_dock_job = None
        self._slide_job = None
        self._full_x = None
        self._full_y = None

        # Create root first (must be single Tk instance)
        self.root = tk.Tk()
        self.root.withdraw()

        if not self.config.api_key:
            self._prompt_api_key()

        self._setup_ui()
        self.refresh_balance()
        self._start_auto_refresh()

        if TRAY_AVAILABLE:
            self._setup_tray()

    # ── First-run ────────────────────────────────────────────────
    def _prompt_api_key(self):
        """使用已有的 root 弹出输入框。"""
        self.root.withdraw()
        key = simpledialog.askstring(
            "设置 API Key",
            "请输入 DeepSeek API Key:\n(platform.deepseek.com → API Keys)",
            parent=self.root,
        )
        if key and key.strip():
            self.config.api_key = key.strip()
        else:
            messagebox.showwarning("未设置", "请点击 ⚙ 设置 API Key", parent=self.root)
        self.root.deiconify()

    # ── UI Setup ────────────────────────────────────────────────
    def _setup_ui(self):
        """配置已创建的 root 窗口。"""
        self.root.title(APP_NAME)
        self.root.geometry(f"{WINDOW_W}x{WINDOW_H}")
        self.root.resizable(False, False)

        # Solid dark background (no transparentcolor — that breaks mouse events)
        self.root.configure(bg=C_CARD)
        self.root.attributes("-topmost", True)
        self.root.overrideredirect(True)

        # Rounded corners via SetWindowRgn (defer for valid HWND)
        self.root.after(10, self._apply_rounded_corners)

        # Restore position
        sx = self.config.data.get("window_x")
        sy = self.config.data.get("window_y")
        if sx is not None and sy is not None:
            self._full_x, self._full_y = sx, sy
            self.root.geometry(f"+{sx}+{sy}")
        else:
            self.root.update_idletasks()
            sw = self.root.winfo_screenwidth()
            self._full_x = sw - WINDOW_W - 20
            self._full_y = 60
            self.root.geometry(f"+{self._full_x}+{self._full_y}")

        # ── Drag: bind to root directly ──
        self.root.bind("<Button-1>", self._drag_start)
        self.root.bind("<B1-Motion>", self._drag_move)

        # ── Right-click context menu ──
        self._ctx_menu = tk.Menu(self.root, tearoff=0, bg=C_BG_BTN, fg=C_TEXT,
                                  font=("Microsoft YaHei UI", 9),
                                  activebackground=C_HOVER, activeforeground=C_TEXT,
                                  bd=0)
        self._ctx_menu.add_command(label="刷新", command=self.refresh_balance)
        self._ctx_menu.add_command(label="设置", command=self._open_settings)
        self._ctx_menu.add_separator()
        self._ctx_menu.add_command(label="隐藏到侧边", command=self._toggle_dock)
        self._ctx_menu.add_command(label="自动隐藏: 开", command=self._toggle_auto_hide)
        self._ctx_menu.add_separator()
        self._ctx_menu.add_command(label="退出", command=self._quit)
        self.root.bind("<Button-3>", lambda e: self._ctx_menu.post(e.x_root, e.y_root))

        # ── Content ──
        self._build_content()

        # ── Dock grip (right edge, subtle indicator when docked) ──
        self._grip = tk.Frame(self.root, bg=C_BG_BTN, width=3)
        self._grip.place(relx=1.0, x=-3, rely=0.15, relheight=0.7)

        # ── Top-right buttons: dock + close ──
        btn_opts = dict(
            bg=C_CARD, fg=C_DIM, font=("Segoe UI", 10),
            bd=0, padx=6, pady=0, cursor="hand2",
        )
        # Dock button
        self._dock_btn = tk.Button(
            self.root, text="◀", command=self._toggle_dock,
            activebackground=C_BG_BTN, activeforeground=C_TEXT,
            **btn_opts,
        )
        self._dock_btn.place(relx=1.0, x=-36, y=8, anchor="ne")

        # Close button
        self._close_btn = tk.Button(
            self.root, text="✕", command=self._on_close,
            activebackground=C_RED, activeforeground=C_TEXT,
            **btn_opts,
        )
        self._close_btn.place(relx=1.0, x=-6, y=8, anchor="ne")

    def _apply_rounded_corners(self):
        """用 SetWindowRgn 物理裁切窗口为圆角矩形（Win10/Win11 均可用）。"""
        try:
            import ctypes
            hwnd = self.root.winfo_id()
            r = RADIUS
            w, h = WINDOW_W, WINDOW_H
            # CreateRoundRectRgn(left, top, right, bottom, ellipse_w, ellipse_h)
            rgn = ctypes.windll.gdi32.CreateRoundRectRgn(
                0, 0, w + 1, h + 1, r * 2, r * 2,
            )
            ctypes.windll.user32.SetWindowRgn(hwnd, rgn, True)
        except Exception:
            pass

    def _build_content(self):
        """直接在 root 上搭建 Tesla 风格的内容层。"""
        F = tk.Frame(self.root, bg=C_CARD, padx=PAD, pady=PAD)
        F.pack(fill=tk.BOTH, expand=True)

        # ── Header: small label ──
        tk.Label(F, text="DEEPSEEK", bg=C_CARD, fg=C_DIM,
                 font=("Segoe UI", 8), anchor="w",
                 ).pack(fill=tk.X, pady=(0, 6))

        # ── Main balance number ──
        self._lbl_total = tk.Label(F, text="---", bg=C_CARD, fg=C_TEXT,
                                    font=("Segoe UI", 26, "bold"), anchor="w")
        self._lbl_total.pack(fill=tk.X)

        tk.Label(F, text="总余额", bg=C_CARD, fg=C_LABEL,
                 font=("Microsoft YaHei UI", 9), anchor="w",
                 ).pack(fill=tk.X, pady=(0, 14))

        # ── Thin divider ──
        sep1 = tk.Frame(F, bg=C_BG_BTN, height=1)
        sep1.pack(fill=tk.X, pady=(0, 12))

        # ── Detail rows ──
        self._value_labels = {}
        detail_font = ("Segoe UI", 10)
        val_font = ("Segoe UI", 10, "bold")

        for label_text, key in [
            ("充值",   "topped_up"),
            ("赠送",   "granted"),
            ("已消耗", "used"),
        ]:
            row = tk.Frame(F, bg=C_CARD)
            row.pack(fill=tk.X, pady=2)

            tk.Label(row, text=label_text, bg=C_CARD, fg=C_LABEL,
                     font=detail_font, anchor="w").pack(side=tk.LEFT)

            val = tk.Label(row, text="---", bg=C_CARD, fg=C_TEXT,
                           font=val_font, anchor="e")
            val.pack(side=tk.RIGHT)
            self._value_labels[key] = val

        # ── Thin divider ──
        sep2 = tk.Frame(F, bg=C_BG_BTN, height=1)
        sep2.pack(fill=tk.X, pady=(12, 10))

        # ── Footer: status + buttons ──
        footer = tk.Frame(F, bg=C_CARD)
        footer.pack(fill=tk.X)

        self._status_lbl = tk.Label(
            footer, text="加载中...", bg=C_CARD, fg=C_DIM,
            font=("Segoe UI", 8), anchor="w",
        )
        self._status_lbl.pack(side=tk.LEFT)

        # Refresh button (subtle text button)
        self._refresh_btn = tk.Button(
            footer, text="刷新", command=self.refresh_balance,
            bg=C_CARD, fg=C_LABEL,
            font=("Microsoft YaHei UI", 8),
            bd=0, padx=6, pady=0,
            activebackground=C_BG_BTN, activeforeground=C_TEXT,
            cursor="hand2",
        )
        self._refresh_btn.pack(side=tk.RIGHT, padx=(4, 0))

        # Settings button
        tk.Button(
            footer, text="设置", command=self._open_settings,
            bg=C_CARD, fg=C_LABEL,
            font=("Microsoft YaHei UI", 8),
            bd=0, padx=6, pady=0,
            activebackground=C_BG_BTN, activeforeground=C_TEXT,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

    # ── Drag ────────────────────────────────────────────────────
    def _drag_start(self, event):
        self._drag_xy = (event.x_root - self.root.winfo_x(),
                         event.y_root - self.root.winfo_y())

    def _drag_move(self, event):
        if self._docked:
            return
        x = event.x_root - self._drag_xy[0]
        y = event.y_root - self._drag_xy[1]
        self.root.geometry(f"+{x}+{y}")
        self._full_x = x
        self._full_y = y

    def _save_position(self):
        if not self._docked:
            self._full_x = self.root.winfo_x()
            self._full_y = self.root.winfo_y()
        if self._full_x is not None:
            self.config.data["window_x"] = self._full_x
            self.config.data["window_y"] = self._full_y
            self.config.save()

    # ── Close / Tray ────────────────────────────────────────────
    def _on_close(self):
        if TRAY_AVAILABLE and self._tray_icon:
            self._save_position()
            self.root.withdraw()
        else:
            self._quit()

    def _quit(self):
        self._save_position()
        self._stop_polling()
        if self._auto_refresh_id:
            self.root.after_cancel(self._auto_refresh_id)
        if self._slide_job:
            self.root.after_cancel(self._slide_job)
        if self._tray_icon:
            self._tray_icon.stop()
        self.root.destroy()

    def _setup_tray(self):
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse([8, 8, 56, 56], fill="#ffffff")
        d.ellipse([14, 14, 50, 50], fill="#0d0d0d")

        menu = pystray.Menu(
            pystray.MenuItem("显示/隐藏", self._tray_toggle, default=True),
            pystray.MenuItem("刷新", lambda: self.root.after(0, self.refresh_balance)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", self._quit),
        )
        self._tray_icon = pystray.Icon(APP_NAME, img, APP_NAME, menu)
        threading.Thread(target=self._tray_icon.run, daemon=True).start()

    def _tray_toggle(self):
        if self.root.state() == "withdrawn":
            self.root.after(0, self._show_window)
        else:
            self.root.after(0, self._hide_window)

    def _show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        if self._docked:
            self._undock()
        self._start_polling()
        self._schedule_auto_dock()

    def _hide_window(self):
        self._save_position()
        self.root.withdraw()

    # ── Dock / Auto-hide ────────────────────────────────────────
    def _toggle_dock(self):
        """右键菜单：手动切换停靠/展开。"""
        if self._docked:
            self._undock()
        else:
            self._dock()

    def _toggle_auto_hide(self):
        """右键菜单：开关自动隐藏。"""
        self._auto_hide_enabled = not self._auto_hide_enabled
        label = "自动隐藏: 开" if self._auto_hide_enabled else "自动隐藏: 关"
        self._ctx_menu.entryconfig(4, label=label)

    def _dock(self):
        """将窗口滑出屏幕，仅留一条窄边。"""
        if self._docked or self._animating:
            return
        self._save_position()
        self._docked = True
        self._animating = True

        screen_w = self.root.winfo_screenwidth()
        target_x = screen_w - DOCK_STRIP if DOCK_EDGE == "right" else DOCK_STRIP - WINDOW_W

        self._slide_to(target_x, self._full_y or self.root.winfo_y(),
                       on_done=self._on_docked)

    def _undock(self):
        """将窗口从停靠状态滑出到完整位置。"""
        if not self._docked or self._animating:
            return
        self._animating = True

        self._slide_to(self._full_x, self._full_y, on_done=self._on_undocked)

    def _on_docked(self):
        self._animating = False
        self._start_polling()

    def _on_undocked(self):
        self._docked = False
        self._animating = False
        self.root.lift()
        self._start_polling()
        self._schedule_auto_dock()

    def _slide_to(self, target_x, target_y, on_done=None):
        """平滑动画移动窗口到目标位置。"""
        cur_x = self.root.winfo_x()
        cur_y = self.root.winfo_y()

        # 只在水平方向滑动（保持 y 不变，除非传了 target_y）
        dx = target_x - cur_x
        dy = (target_y - cur_y) if target_y is not None else 0

        if abs(dx) <= ANIM_STEP and abs(dy) <= ANIM_STEP:
            self.root.geometry(f"+{target_x}+{target_y}")
            if on_done:
                on_done()
            return

        # 每帧移动 ANIM_STEP 像素
        steps = max(abs(dx), abs(dy)) // ANIM_STEP
        if steps == 0:
            steps = 1
        step_x = dx / steps
        step_y = dy / steps

        self._slide_step(cur_x, cur_y, target_x, target_y, step_x, step_y, on_done)

    def _slide_step(self, cx, cy, tx, ty, sx, sy, on_done):
        """动画的每一帧。"""
        cx += sx
        cy += sy

        # 检查是否到达目标
        done = False
        if sx >= 0 and cx >= tx:
            cx = tx; done = True
        elif sx < 0 and cx <= tx:
            cx = tx; done = True
        if sy >= 0 and cy >= ty:
            cy = ty
        elif sy < 0 and cy <= ty:
            cy = ty

        self.root.geometry(f"+{int(cx)}+{int(cy)}")

        if done:
            if on_done:
                on_done()
        else:
            self._slide_job = self.root.after(
                ANIM_MS, lambda: self._slide_step(cx, cy, tx, ty, sx, sy, on_done))

    # ── Mouse polling ───────────────────────────────────────────
    def _start_polling(self):
        self._stop_polling()
        self._poll_mouse()

    def _stop_polling(self):
        if self._poll_job:
            self.root.after_cancel(self._poll_job)
            self._poll_job = None
        if self._auto_dock_job:
            self.root.after_cancel(self._auto_dock_job)
            self._auto_dock_job = None

    def _poll_mouse(self):
        """定时检测鼠标位置，触发停靠/展开。"""
        if self._animating:
            self._poll_job = self.root.after(POLL_MS, self._poll_mouse)
            return

        mx = self.root.winfo_pointerx()
        my = self.root.winfo_pointery()
        wx = self.root.winfo_x()
        wy = self.root.winfo_y()
        screen_w = self.root.winfo_screenwidth()

        if self._docked:
            # 停靠状态 — 检测鼠标是否靠近可见条
            strip_start = screen_w - DOCK_STRIP - 8  # 8px extra trigger zone
            in_trigger = (mx >= strip_start and mx <= screen_w
                          and wy <= my <= wy + WINDOW_H)
            if in_trigger:
                self._undock()
        else:
            # 展开状态 — 检测鼠标是否离开窗口
            in_window = (wx - 8 <= mx <= wx + WINDOW_W + 8
                         and wy - 8 <= my <= wy + WINDOW_H + 8)
            if not in_window and self._auto_hide_enabled:
                if not self._auto_dock_job:
                    self._schedule_auto_dock()
            elif in_window:
                self._cancel_auto_dock()

        self._poll_job = self.root.after(POLL_MS, self._poll_mouse)

    def _schedule_auto_dock(self):
        """鼠标离开窗口后，延迟自动停靠。"""
        self._cancel_auto_dock()
        self._auto_dock_job = self.root.after(DOCK_DELAY, self._dock)

    def _cancel_auto_dock(self):
        if self._auto_dock_job:
            self.root.after_cancel(self._auto_dock_job)
            self._auto_dock_job = None

    # ── Refresh ─────────────────────────────────────────────────
    def refresh_balance(self):
        if self._refreshing:
            return
        if not self.config.api_key:
            self._status_lbl.config(text="请先设置 API Key")
            return

        self._refreshing = True
        self._refresh_btn.config(state=tk.DISABLED, text="...")
        self._status_lbl.config(text="查询中...")

        def _fetch():
            try:
                self.balance_data = DeepSeekAPI.get_balance(self.config.api_key)
                self.error_message = None
            except Exception as e:
                self.balance_data = None
                self.error_message = str(e)
            self.root.after(0, self._update_display)

        threading.Thread(target=_fetch, daemon=True).start()

    def _update_display(self):
        self._refreshing = False
        self._refresh_btn.config(state=tk.NORMAL, text="刷新")

        if self.error_message:
            self._status_lbl.config(text=self.error_message, fg=C_RED)
            self._lbl_total.config(text="---")
            for k in self._value_labels:
                self._value_labels[k].config(text="---", fg=C_DIM)
            return

        if not self.balance_data or not self.balance_data.get("balance_infos"):
            self._status_lbl.config(text="无数据")
            return

        info = self.balance_data["balance_infos"][0]
        symbol = "¥" if info.get("currency", "CNY") == "CNY" else "$"

        total = float(info.get("total_balance", 0))
        granted = float(info.get("granted_balance", 0))
        topped_up = float(info.get("topped_up_balance", 0))

        # Track used
        if self.config.initial_balance is None:
            self.config.initial_balance = total
        elif total > self.config.initial_balance:
            self.config.initial_balance = total

        used = max(0, self.config.initial_balance - total)

        # Big number
        self._lbl_total.config(text=f"{symbol} {total:,.2f}")

        # Detail rows
        self._value_labels["topped_up"].config(text=f"{symbol} {topped_up:,.2f}")
        self._value_labels["granted"].config(text=f"{symbol} {granted:,.2f}")
        self._value_labels["used"].config(text=f"{symbol} {used:,.2f}")

        # Used color
        ratio = used / self.config.initial_balance if self.config.initial_balance > 0 else 0
        if ratio > 0.8:
            self._value_labels["used"].config(fg=C_RED)
        elif ratio > 0.5:
            self._value_labels["used"].config(fg="#ff9500")  # orange warning
        else:
            self._value_labels["used"].config(fg=C_GREEN)

        # Status
        now = time.strftime("%H:%M")
        self._status_lbl.config(
            text=f"已更新 {now}  ·  {self.config.refresh_interval}min/次",
            fg=C_DIM,
        )

    # ── Auto Refresh ────────────────────────────────────────────
    def _start_auto_refresh(self):
        ms = self.config.refresh_interval * 60 * 1000
        self._auto_refresh_id = self.root.after(ms, self._auto_refresh_loop)

    def _auto_refresh_loop(self):
        self.refresh_balance()
        ms = self.config.refresh_interval * 60 * 1000
        self._auto_refresh_id = self.root.after(ms, self._auto_refresh_loop)

    # ── Settings Dialog ─────────────────────────────────────────
    def _open_settings(self):
        dlg = tk.Toplevel(self.root)
        dlg.title("设置")
        dlg.geometry("320x200")
        dlg.resizable(False, False)
        dlg.configure(bg=C_CARD)
        dlg.transient(self.root)
        dlg.grab_set()

        dlg.update_idletasks()
        px = self.root.winfo_x() + WINDOW_W // 2 - 160
        py = self.root.winfo_y() + WINDOW_H // 2 - 100
        dlg.geometry(f"+{px}+{py}")

        P = {"padx": 18, "pady": 2}

        # Title
        tk.Label(dlg, text="设置", bg=C_CARD, fg=C_TEXT,
                 font=("Microsoft YaHei UI", 11, "bold"),
                 ).pack(anchor="w", padx=18, pady=(16, 8))

        # API Key
        tk.Label(dlg, text="API Key", bg=C_CARD, fg=C_LABEL,
                 font=("Segoe UI", 8)).pack(anchor="w", **P)

        key_var = tk.StringVar(value=self.config.api_key)
        key_entry = tk.Entry(
            dlg, textvariable=key_var, show="•",
            bg=C_BG_BTN, fg=C_TEXT, insertbackground=C_TEXT,
            font=("Consolas", 9), relief="flat", bd=6,
        )
        key_entry.pack(fill=tk.X, padx=18, ipady=3)

        # Interval
        tk.Label(dlg, text="刷新间隔 (分钟)", bg=C_CARD, fg=C_LABEL,
                 font=("Segoe UI", 8)).pack(anchor="w", **P, pady=(12, 2))

        iv = tk.IntVar(value=self.config.refresh_interval)
        sp = tk.Spinbox(
            dlg, from_=1, to=60, textvariable=iv,
            bg=C_BG_BTN, fg=C_TEXT, buttonbackground=C_BG_BTN,
            font=("Consolas", 9), relief="flat", bd=6, width=4,
        )
        sp.pack(anchor="w", padx=18, ipady=2)

        # Buttons
        bf = tk.Frame(dlg, bg=C_CARD)
        bf.pack(fill=tk.X, padx=18, pady=18)

        def _save():
            self.config.api_key = key_var.get().strip()
            self.config.refresh_interval = iv.get()
            self.config.save()
            dlg.destroy()
            self.refresh_balance()

        tk.Button(bf, text="保存", command=_save,
                  bg=C_TEXT, fg=C_CARD,
                  font=("Microsoft YaHei UI", 9, "bold"),
                  bd=0, padx=18, pady=4,
                  activebackground=C_LABEL,
                  cursor="hand2").pack(side=tk.RIGHT, padx=3)

        tk.Button(bf, text="取消", command=dlg.destroy,
                  bg=C_BG_BTN, fg=C_LABEL,
                  font=("Microsoft YaHei UI", 9),
                  bd=0, padx=18, pady=4,
                  activebackground=C_HOVER,
                  cursor="hand2").pack(side=tk.RIGHT, padx=3)

    # ── Run ─────────────────────────────────────────────────────
    def run(self):
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.mainloop()


if __name__ == "__main__":
    app = BalanceWidget()
    app.run()
