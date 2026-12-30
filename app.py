# -*- coding: utf-8 -*-
"""抖音链接一键自动下载工具 — Apple HIG 极简 Windows 桌面端。

底层引擎完全解耦至 core.engine（默认封装 Johnserf-Seed/f2），
无需自建 API 或 Docker，支持粘贴即下、剪贴板自动监听与一键升级引擎。
"""

from __future__ import annotations

import ctypes
import os
import queue
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Callable, Optional

from PIL import Image, ImageDraw, ImageTk

from core.config import AppConfig, load_history, save_history
from core.engine import (
    DownloadResult,
    download_douyin_url,
    get_f2_version,
    install_or_upgrade_f2,
)
from core.link_extractor import extract_douyin_urls

# ---------------------------------------------------------------------------
# Apple HIG 浅色设计令牌
# ---------------------------------------------------------------------------
BG_WINDOW = "#F5F5F7"
BG_CARD = "#FFFFFF"
BG_INPUT = "#F2F2F7"
BG_HOVER = "#EAEAEE"
BORDER = "#E5E5EA"
BORDER_STRONG = "#D1D1D6"

TEXT_PRIMARY = "#1D1D1F"
TEXT_SECONDARY = "#6E6E73"
TEXT_TERTIARY = "#8E8E93"

ACCENT = "#0071E3"
ACCENT_HOVER = "#0077ED"
ACCENT_LIGHT = "#E8F2FC"

GREEN = "#248A3D"
GREEN_BG = "#E8F7ED"
GREEN_SWITCH = "#34C759"

ORANGE = "#B25000"
ORANGE_BG = "#FFF3E0"

RED = "#D70015"
RED_BG = "#FDECEC"

FONT_FAMILY = "Microsoft YaHei UI"


def _enable_dpi_awareness() -> None:
    if os.name == "nt":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def _shorten_path(path_str: str, max_len: int = 34) -> str:
    if len(path_str) <= max_len:
        return path_str
    p = Path(path_str)
    parts = p.parts
    if len(parts) >= 3:
        candidate = f"{parts[0]}\\…\\{parts[-2]}\\{parts[-1]}"
        if len(candidate) <= max_len + 6:
            return candidate
    return "…" + path_str[-(max_len - 1) :]


def _open_path(path_str: str) -> None:
    target = Path(path_str)
    if not target.exists():
        messagebox.showwarning("提示", f"路径不存在：\n{path_str}")
        return
    if os.name == "nt":
        os.startfile(str(target))  # type: ignore[attr-defined]


def _reveal_in_folder(path_str: str) -> None:
    """打开文件所在文件夹并高亮选中该文件。"""
    target = Path(path_str)
    if os.name == "nt":
        if target.exists():
            import subprocess as _sp
            _sp.Popen(["explorer", f"/select,{str(target)}"])
        elif target.parent.exists():
            os.startfile(str(target.parent))  # type: ignore[attr-defined]
        else:
            messagebox.showwarning("提示", f"目录不存在：\n{target.parent}")


# ---------------------------------------------------------------------------
# 2× 超采样抗锯齿圆角绘图组件
# ---------------------------------------------------------------------------
def _make_rounded_image(
    width: int,
    height: int,
    radius: int,
    fill: str,
    outline: Optional[str] = None,
    outline_width: int = 1,
    scale: int = 3,
) -> ImageTk.PhotoImage:
    w, h, r = max(1, width * scale), max(1, height * scale), max(1, radius * scale)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    inset = (outline_width * scale) / 2 if outline else 0
    draw.rounded_rectangle(
        [inset, inset, w - 1 - inset, h - 1 - inset],
        radius=r,
        fill=fill,
        outline=outline,
        width=outline_width * scale if outline else 0,
    )
    img = img.resize((max(1, width), max(1, height)), Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(img)


class PillButton(tk.Canvas):
    """Apple HIG 风格圆角胶囊按钮（PIL 超采样抗锯齿）。"""

    def __init__(
        self,
        master: tk.Misc,
        text: str,
        command: Optional[Callable[[], None]] = None,
        bg_color: str = ACCENT,
        hover_color: str = ACCENT_HOVER,
        fg_color: str = "#FFFFFF",
        border_color: Optional[str] = None,
        width: int = 96,
        height: int = 34,
        radius: int = 10,
        font_size: int = 10,
        bold: bool = True,
        parent_bg: str = BG_CARD,
    ) -> None:
        super().__init__(
            master,
            width=width,
            height=height,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._text = text
        self._command = command
        self._bg_color = bg_color
        self._hover_color = hover_color
        self._fg_color = fg_color
        self._border_color = border_color
        self._btn_w = width
        self._btn_h = height
        self._btn_r = radius
        self._font = (FONT_FAMILY, font_size, "bold" if bold else "normal")
        self._disabled = False
        self._hover = False
        self._img_normal = _make_rounded_image(width, height, radius, bg_color, border_color)
        self._img_hover = _make_rounded_image(width, height, radius, hover_color, border_color)
        self._img_disabled = _make_rounded_image(width, height, radius, "#E5E5EA", None)
        self._render()

        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", self._on_click)

    def _render(self) -> None:
        self.delete("all")
        if self._disabled:
            img = self._img_disabled
            fg = TEXT_TERTIARY
        elif self._hover:
            img = self._img_hover
            fg = self._fg_color
        else:
            img = self._img_normal
            fg = self._fg_color
        self.create_image(0, 0, anchor="nw", image=img)
        self.create_text(self._btn_w // 2, self._btn_h // 2, text=self._text, fill=fg, font=self._font)

    def set_text(self, text: str) -> None:
        self._text = text
        self._render()

    def set_disabled(self, disabled: bool) -> None:
        self._disabled = disabled
        self.configure(cursor="arrow" if disabled else "hand2")
        self._render()

    def _on_enter(self, _e: tk.Event) -> None:
        if not self._disabled:
            self._hover = True
            self._render()

    def _on_leave(self, _e: tk.Event) -> None:
        self._hover = False
        self._render()

    def _on_click(self, _e: tk.Event) -> None:
        if not self._disabled and self._command:
            self._command()


class IOSToggle(tk.Canvas):
    """Apple iOS 风格胶囊开关。"""

    def __init__(
        self,
        master: tk.Misc,
        value: bool = True,
        on_change: Optional[Callable[[bool], None]] = None,
        parent_bg: str = BG_CARD,
        width: int = 40,
        height: int = 22,
    ) -> None:
        super().__init__(
            master,
            width=width,
            height=height,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._value = bool(value)
        self._on_change = on_change
        self._sw = width
        self._sh = height
        self._scale = 3
        self._img_on = self._draw_toggle(True)
        self._img_off = self._draw_toggle(False)
        self._render()
        self.bind("<ButtonRelease-1>", self._toggle)

    def _draw_toggle(self, on: bool) -> ImageTk.PhotoImage:
        s = self._scale
        w, h = self._sw * s, self._sh * s
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        track = GREEN_SWITCH if on else "#D1D1D6"
        d.rounded_rectangle([0, 0, w - 1, h - 1], radius=h // 2, fill=track)
        pad = 2 * s
        knob_d = h - 2 * pad
        x0 = (w - pad - knob_d) if on else pad
        d.ellipse([x0, pad, x0 + knob_d, pad + knob_d], fill="#FFFFFF")
        return ImageTk.PhotoImage(img.resize((self._sw, self._sh), Image.Resampling.LANCZOS))

    def _render(self) -> None:
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._img_on if self._value else self._img_off)

    def _toggle(self, _e: tk.Event) -> None:
        self._value = not self._value
        self._render()
        if self._on_change:
            self._on_change(self._value)

    def get(self) -> bool:
        return self._value

    def set(self, val: bool) -> None:
        self._value = bool(val)
        self._render()


class RoundedCard(tk.Frame):
    """带圆角白色表面与极细描边的容器卡片。"""

    def __init__(
        self,
        master: tk.Misc,
        width: int,
        height: int,
        radius: int = 16,
        bg: str = BG_CARD,
        parent_bg: str = BG_WINDOW,
        border: str = BORDER,
    ) -> None:
        super().__init__(master, bg=parent_bg, bd=0, highlightthickness=0)
        self._canvas = tk.Canvas(
            self,
            width=width,
            height=height,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
        )
        self._canvas.pack(fill="both", expand=True)
        self._bg_img = _make_rounded_image(width, height, radius, bg, border, outline_width=1)
        self._canvas.create_image(0, 0, anchor="nw", image=self._bg_img)
        self.body = tk.Frame(self._canvas, bg=bg, bd=0, highlightthickness=0)
        self._canvas.create_window(
            18, 16, anchor="nw", window=self.body, width=width - 36, height=height - 32
        )


        # --- 主应用窗口 ---
class DouyinDownloaderApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        # 根据 Windows DPI 动态计算缩放系数，避免高分屏裁切
        try:
            self._dpi = max(1.0, float(root.winfo_fpixels("1i")) / 96.0)
        except Exception:
            self._dpi = 1.0
        self.WIN_W = self._px(720)
        self.WIN_H = self._px(680)

        self.cfg = AppConfig.load()
        self.history: list[dict] = load_history(limit=50)
        self._ui_queue: queue.Queue = queue.Queue()
        self._last_clipboard = ""
        self._seen_urls: set[str] = set()
        self._is_downloading = False
        self._settings_win: Optional[tk.Toplevel] = None
        self._log_lines: list[str] = []
        self._active_widgets: dict[str, dict] = {}

        self._setup_window()
        self._build_ui()
        self._refresh_engine_badge()
        self._render_history()

        # 初始化剪贴板基线，避免启动时误下载已有内容
        try:
            self._last_clipboard = self.root.clipboard_get()
        except Exception:
            self._last_clipboard = ""

        self.root.after(150, self._drain_ui_queue)
        self.root.after(900, self._poll_clipboard)

    def _px(self, val: int) -> int:
        return int(round(val * self._dpi))

    def _setup_window(self) -> None:
        self.root.title("抖音下载")
        self.root.configure(bg=BG_WINDOW)
        self.root.resizable(False, False)

        # 居中显示
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(0, (sw - self.WIN_W) // 2)
        y = max(0, (sh - self.WIN_H) // 2 - 20)
        self.root.geometry(f"{self.WIN_W}x{self.WIN_H}+{x}+{y}")

        # 尝试生成一个简洁的圆角蓝底图标
        try:
            icon = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            d = ImageDraw.Draw(icon)
            d.rounded_rectangle([2, 2, 62, 62], radius=16, fill=ACCENT)
            # 极简下载箭头
            d.line([(32, 16), (32, 41)], fill="#FFFFFF", width=5)
            d.line([(21, 31), (32, 42), (43, 31)], fill="#FFFFFF", width=5, joint="curve")
            d.line([(18, 48), (46, 48)], fill="#FFFFFF", width=4)
            self._app_icon = ImageTk.PhotoImage(icon)
            self.root.iconphoto(True, self._app_icon)
        except Exception:
            pass

    def _build_ui(self) -> None:
        container = tk.Frame(self.root, bg=BG_WINDOW, padx=self._px(24), pady=self._px(20))
        container.pack(fill="both", expand=True)

        # --- 顶栏 Header（去掉解释性废话副标） ---
        header = tk.Frame(container, bg=BG_WINDOW)
        header.pack(fill="x", pady=(0, self._px(18)))

        title_box = tk.Frame(header, bg=BG_WINDOW)
        title_box.pack(side="left")

        tk.Label(
            title_box,
            text="抖音下载",
            font=(FONT_FAMILY, 20, "bold"),
            fg=TEXT_PRIMARY,
            bg=BG_WINDOW,
        ).pack(anchor="w")

        right_header = tk.Frame(header, bg=BG_WINDOW)
        right_header.pack(side="right", pady=self._px(4))

        self._engine_badge = tk.Label(
            right_header,
            text="检查中",
            font=(FONT_FAMILY, 9),
            fg=TEXT_SECONDARY,
            bg=BG_WINDOW,
            padx=self._px(6),
            pady=self._px(2),
        )
        self._engine_badge.pack(side="left", padx=(0, self._px(12)))

        settings_link = tk.Label(
            right_header,
            text="设置",
            font=(FONT_FAMILY, 10),
            fg=TEXT_SECONDARY,
            bg=BG_WINDOW,
            cursor="hand2",
            padx=self._px(6),
            pady=self._px(2),
        )
        settings_link.pack(side="left")
        settings_link.bind("<ButtonRelease-1>", lambda _e: self._open_settings())
        settings_link.bind("<Enter>", lambda _e: settings_link.configure(fg=TEXT_PRIMARY))
        settings_link.bind("<Leave>", lambda _e: settings_link.configure(fg=TEXT_SECONDARY))

        # --- 主输入卡片（收紧圆角 radius=10，去框套框，唯一蓝底主按钮） ---
        card_w = self.WIN_W - self._px(48)
        input_card = RoundedCard(container, width=card_w, height=self._px(148), radius=self._px(10))
        input_card.pack(fill="x", pady=(0, self._px(22)))
        ib = input_card.body

        tk.Label(
            ib,
            text="分享链接",
            font=(FONT_FAMILY, 9, "bold"),
            fg=TEXT_SECONDARY,
            bg=BG_CARD,
        ).pack(anchor="w", pady=(0, self._px(6)))

        entry_row = tk.Frame(ib, bg=BG_CARD)
        entry_row.pack(fill="x")

        # 无外描边浅底输入槽，避免框套框
        entry_wrap = tk.Frame(entry_row, bg=BG_INPUT, bd=0, highlightthickness=0)
        entry_wrap.pack(side="left", fill="x", expand=True, ipady=self._px(7), ipadx=self._px(10))

        self._url_var = tk.StringVar()
        self._url_entry = tk.Entry(
            entry_wrap,
            textvariable=self._url_var,
            font=(FONT_FAMILY, 10),
            fg=TEXT_PRIMARY,
            bg=BG_INPUT,
            bd=0,
            relief="flat",
            insertbackground=ACCENT,
        )
        self._url_entry.pack(fill="x", expand=True)
        self._url_entry.bind("<Return>", lambda _e: self._submit_input())
        self._url_entry.bind("<<Paste>>", self._on_paste_event)

        self._download_btn = PillButton(
            entry_row,
            text="下载",
            command=self._submit_input,
            bg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            fg_color="#FFFFFF",
            width=self._px(84),
            height=self._px(34),
            radius=self._px(7),
            font_size=10,
            bold=True,
            parent_bg=BG_CARD,
        )
        self._download_btn.pack(side="left", padx=(self._px(10), 0))

        # 快捷控制行：开关 + 轻量文字操作（降级非主操作，突出唯一主按钮）
        ctrl_row = tk.Frame(ib, bg=BG_CARD)
        ctrl_row.pack(fill="x", pady=(self._px(14), 0))

        toggle_box = tk.Frame(ctrl_row, bg=BG_CARD)
        toggle_box.pack(side="left")

        self._watch_toggle = IOSToggle(
            toggle_box,
            value=self.cfg.watch_clipboard,
            on_change=self._on_watch_toggle,
            parent_bg=BG_CARD,
            width=self._px(38),
            height=self._px(20),
        )
        self._watch_toggle.pack(side="left")

        tk.Label(
            toggle_box,
            text="监听剪贴板",
            font=(FONT_FAMILY, 9),
            fg=TEXT_PRIMARY,
            bg=BG_CARD,
        ).pack(side="left", padx=(self._px(8), 0))

        path_btns = tk.Frame(ctrl_row, bg=BG_CARD)
        path_btns.pack(side="right")

        self._path_label = tk.Label(
            path_btns,
            text=_shorten_path(self.cfg.download_dir, 30),
            font=(FONT_FAMILY, 8),
            fg=TEXT_TERTIARY,
            bg=BG_CARD,
        )
        self._path_label.pack(side="left", padx=(0, self._px(10)))

        change_link = tk.Label(
            path_btns,
            text="更改",
            font=(FONT_FAMILY, 9),
            fg=ACCENT,
            bg=BG_CARD,
            cursor="hand2",
        )
        change_link.pack(side="left", padx=(0, self._px(10)))
        change_link.bind("<ButtonRelease-1>", lambda _e: self._choose_folder())

        open_link = tk.Label(
            path_btns,
            text="打开目录",
            font=(FONT_FAMILY, 9),
            fg=TEXT_SECONDARY,
            bg=BG_CARD,
            cursor="hand2",
        )
        open_link.pack(side="left")
        open_link.bind("<ButtonRelease-1>", lambda _e: _open_path(self.cfg.download_dir))

        # --- 状态反馈行（仅在有动态事件或异常时显示内容） ---
        self._status_bar = tk.Label(
            container,
            text="",
            font=(FONT_FAMILY, 9),
            fg=TEXT_SECONDARY,
            bg=BG_WINDOW,
            anchor="w",
        )
        self._status_bar.pack(fill="x", pady=(0, self._px(8)))

        # --- 最近任务区（无外大框，扁平分割线排版，减少框套框） ---
        history_wrap = tk.Frame(container, bg=BG_WINDOW)
        history_wrap.pack(fill="both", expand=True)
        hb = history_wrap

        h_top = tk.Frame(hb, bg=BG_WINDOW)
        h_top.pack(fill="x", pady=(0, self._px(8)))

        self._history_title = tk.Label(
            h_top,
            text="最近记录",
            font=(FONT_FAMILY, 10, "bold"),
            fg=TEXT_PRIMARY,
            bg=BG_WINDOW,
        )
        self._history_title.pack(side="left")

        clear_btn = tk.Label(
            h_top,
            text="清空",
            font=(FONT_FAMILY, 9),
            fg=TEXT_SECONDARY,
            bg=BG_WINDOW,
            cursor="hand2",
        )
        clear_btn.pack(side="right")
        clear_btn.bind("<ButtonRelease-1>", lambda _e: self._clear_history())
        clear_btn.bind("<Enter>", lambda _e: clear_btn.configure(fg=TEXT_PRIMARY))
        clear_btn.bind("<Leave>", lambda _e: clear_btn.configure(fg=TEXT_SECONDARY))

        tk.Frame(hb, bg=BORDER, height=1).pack(fill="x", pady=(0, self._px(4)))

        # 可滚动任务列表（直接铺在窗口底色上，拒绝框套框）
        list_outer = tk.Frame(hb, bg=BG_WINDOW)
        list_outer.pack(fill="both", expand=True)

        self._list_canvas = tk.Canvas(
            list_outer, bg=BG_WINDOW, highlightthickness=0, bd=0
        )
        self._scrollbar = tk.Scrollbar(
            list_outer, orient="vertical", command=self._list_canvas.yview
        )
        self._list_inner = tk.Frame(self._list_canvas, bg=BG_WINDOW)
        self._list_inner.bind(
            "<Configure>",
            lambda _e: self._list_canvas.configure(
                scrollregion=self._list_canvas.bbox("all")
            ),
        )
        self._list_window = self._list_canvas.create_window(
            (0, 0), window=self._list_inner, anchor="nw"
        )
        self._list_canvas.configure(yscrollcommand=self._scrollbar.set)
        self._list_canvas.pack(side="left", fill="both", expand=True)
        self._list_canvas.bind(
            "<Configure>",
            lambda e: self._list_canvas.itemconfigure(self._list_window, width=e.width),
        )
        self._list_canvas.bind_all(
            "<MouseWheel>",
            lambda e: self._list_canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"),
        )

    # ------------------------------------------------------------------
    # 状态与引擎
    # ------------------------------------------------------------------
    def _refresh_engine_badge(self) -> None:
        ver = get_f2_version()
        if ver:
            self._engine_badge.configure(text=f"f2 {ver}", fg=TEXT_SECONDARY, bg=BG_WINDOW)
        else:
            # 单文件免 Cookie 通道已开箱即用，不显示吓人的「未安装」橙标
            self._engine_badge.configure(text="免 Cookie 直连", fg=TEXT_SECONDARY, bg=BG_WINDOW)

    def _set_status(self, text: str, color: str = TEXT_SECONDARY) -> None:
        self._status_bar.configure(text=text, fg=color)

    def _append_log(self, line: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self._log_lines.append(f"[{ts}] {line}")
        if len(self._log_lines) > 250:
            self._log_lines = self._log_lines[-250:]
        if self._settings_win and self._settings_win.winfo_exists():
            txt = getattr(self, "_settings_log_text", None)
            if txt is not None:
                txt.configure(state="normal")
                txt.insert("end", f"[{ts}] {line}\n")
                txt.see("end")
                txt.configure(state="disabled")

    def _drain_ui_queue(self) -> None:
        while True:
            try:
                fn = self._ui_queue.get_nowait()
                fn()
            except queue.Empty:
                break
            except Exception:
                pass
        self.root.after(120, self._drain_ui_queue)

    def _post_ui(self, fn: Callable[[], None]) -> None:
        self._ui_queue.put(fn)

    # ------------------------------------------------------------------
    # 交互与剪贴板监听
    # ------------------------------------------------------------------
    def _on_watch_toggle(self, val: bool) -> None:
        self.cfg.watch_clipboard = val
        self.cfg.save()
        if val:
            self._set_status("已开启剪贴板监听：复制抖音链接将自动下载。", GREEN)
        else:
            self._set_status("已关闭剪贴板监听：请手动粘贴链接后下载。", TEXT_SECONDARY)

    def _choose_folder(self) -> None:
        folder = filedialog.askdirectory(
            title="选择视频保存目录",
            initialdir=self.cfg.download_dir,
        )
        if folder:
            self.cfg.download_dir = folder
            self.cfg.save()
            self._path_label.configure(text=_shorten_path(folder, 30))
            self._set_status(f"保存目录已更新：{folder}", TEXT_SECONDARY)

    def _on_paste_event(self, _e: tk.Event) -> None:
        if self.cfg.auto_download_on_paste:
            self.root.after(120, self._submit_input)

    def _poll_clipboard(self) -> None:
        if self.cfg.watch_clipboard:
            try:
                current = self.root.clipboard_get()
            except Exception:
                current = ""
            if current and current != self._last_clipboard:
                self._last_clipboard = current
                urls = extract_douyin_urls(current)
                for url in urls:
                    if url not in self._seen_urls:
                        self._seen_urls.add(url)
                        self._url_var.set(url)
                        self._set_status(f"检测到新链接，正在自动解析：{url}", ACCENT)
                        self._enqueue_download(url)
        self.root.after(900, self._poll_clipboard)

    def _submit_input(self) -> None:
        raw = self._url_var.get().strip()
        if not raw:
            self._set_status("请先粘贴抖音分享口令或链接。", ORANGE)
            return
        urls = extract_douyin_urls(raw)
        if not urls:
            self._set_status("未在输入内容中识别到有效的抖音链接。", RED)
            return
        self._url_var.set("")
        for url in urls:
            self._seen_urls.add(url)
            self._enqueue_download(url)

    def _enqueue_download(self, url: str) -> None:
        item_id = f"{time.time():.6f}"
        item = {
            "id": item_id,
            "url": url,
            "title": url,
            "status": "downloading",
            "percent": 0.0,
            "message": "正在解析无水印地址…",
            "files": [],
            "time": datetime.now().strftime("%H:%M:%S"),
        }
        self.history.insert(0, item)
        self._render_history()

        def on_progress(pct: float, done: int, total: int, spd: float, display_title: str) -> None:
            def apply() -> None:
                if item.get("status") != "downloading":
                    return
                item["percent"] = pct
                if display_title:
                    item["title"] = display_title
                if total > 0 and spd > 0:
                    msg = f"{done/1048576:.1f} / {total/1048576:.1f} MB · {spd:.2f} MB/s"
                elif total > 0 and spd == 0:
                    msg = f"正在保存 {done}/{total}" if total < 200 else f"0.0 / {total/1048576:.1f} MB"
                else:
                    msg = f"已下载 {done/1048576:.1f} MB"
                item["message"] = msg
                self._update_active_row(item)

            self._post_ui(apply)

        def worker() -> None:
            result: DownloadResult = download_douyin_url(
                url,
                self.cfg,
                log_cb=lambda line: self._post_ui(lambda l=line: self._append_log(l)),
                progress_cb=on_progress,
            )

            def finish() -> None:
                self._active_widgets.pop(item_id, None)
                if result.success:
                    item["status"] = "done"
                    item["percent"] = 100.0
                    item["files"] = result.files
                    item["title"] = Path(result.files[0]).name if result.files else url
                    item["message"] = result.message
                    self._set_status(f"下载完成：{item['title']}", GREEN)
                else:
                    item["status"] = "error"
                    item["message"] = result.message
                    self._set_status(result.message, RED)
                save_history(self.history, limit=50)
                self._render_history()

            self._post_ui(finish)

        threading.Thread(target=worker, daemon=True).start()

    def _update_active_row(self, item: dict) -> None:
        widgets = self._active_widgets.get(item.get("id", ""))
        if not widgets:
            return
        try:
            pct = float(item.get("percent") or 0.0)
            badge = widgets["badge"]
            if pct > 0:
                badge.configure(text=f"{int(round(pct))}%")
            else:
                badge.configure(text="解析中")
            title_lbl = widgets["title"]
            t = str(item.get("title") or item.get("url") or "")
            title_lbl.configure(text=t)
            msg_lbl = widgets["msg"]
            msg_lbl.configure(text=f"{item.get('time', '')}  ·  {item.get('message', '')}")
            bar = widgets.get("bar")
            fill_id = widgets.get("fill_id")
            if bar is not None and fill_id is not None:
                bw = int(bar.winfo_width())
                if bw <= 1:
                    bw = self._px(480)
                bh = int(bar.winfo_height()) or self._px(4)
                bar.coords(fill_id, 0, 0, max(0, int(bw * min(100.0, pct) / 100.0)), bh)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # 任务列表渲染
    # ------------------------------------------------------------------
    def _clear_history(self) -> None:
        self.history = [it for it in self.history if it.get("status") == "downloading"]
        save_history(self.history, limit=50)
        self._render_history()

    def _render_history(self) -> None:
        self._active_widgets.clear()
        for child in self._list_inner.winfo_children():
            child.destroy()

        count = len(self.history)
        self._history_title.configure(text=f"最近记录（{count}）" if count else "最近记录")

        if count == 0:
            empty = tk.Frame(self._list_inner, bg=BG_WINDOW, pady=self._px(64))
            empty.pack(fill="both", expand=True)
            tk.Label(
                empty,
                text="复制抖音分享口令即可开始",
                font=(FONT_FAMILY, 10),
                fg=TEXT_TERTIARY,
                bg=BG_WINDOW,
            ).pack()
            self._scrollbar.pack_forget()
            return

        if count > 4:
            self._scrollbar.pack(side="right", fill="y")
        else:
            self._scrollbar.pack_forget()

        for idx, item in enumerate(self.history[:30]):
            self._build_history_row(item, show_divider=(idx < min(count, 30) - 1))

    def _build_history_row(self, item: dict, show_divider: bool) -> None:
        row = tk.Frame(self._list_inner, bg=BG_WINDOW, pady=self._px(12))
        row.pack(fill="x")

        status = item.get("status", "done")
        badge_lbl: Optional[tk.Label] = None
        # 标签只给特别/异常信息：已完成不贴彩色色块
        if status == "downloading":
            pct = float(item.get("percent") or 0.0)
            badge_lbl = tk.Label(
                row,
                text=f"{int(round(pct))}%" if pct > 0 else "解析中",
                font=(FONT_FAMILY, 8, "bold"),
                fg=ACCENT,
                bg=ACCENT_LIGHT,
                width=6,
                pady=self._px(2),
            )
            badge_lbl.pack(side="left", anchor="n", pady=(self._px(2), 0))
        elif status == "error":
            tk.Label(
                row,
                text="失败",
                font=(FONT_FAMILY, 8, "bold"),
                fg=RED,
                bg=RED_BG,
                padx=self._px(7),
                pady=self._px(2),
            ).pack(side="left", anchor="n", pady=(self._px(2), 0))
        else:
            tk.Label(
                row,
                text="✓",
                font=(FONT_FAMILY, 10, "bold"),
                fg=TEXT_TERTIARY,
                bg=BG_WINDOW,
                width=3,
            ).pack(side="left", anchor="n", pady=(self._px(1), 0))

        mid = tk.Frame(row, bg=BG_WINDOW)
        mid.pack(side="left", fill="x", expand=True, padx=(self._px(10), self._px(8)))

        title = str(item.get("title") or item.get("url") or "")
        title_lbl = tk.Label(
            mid,
            text=title,
            font=(FONT_FAMILY, 9, "bold"),
            fg=TEXT_PRIMARY,
            bg=BG_WINDOW,
            anchor="w",
            wraplength=self._px(450),
            justify="left",
        )
        title_lbl.pack(fill="x")

        bar_canvas: Optional[tk.Canvas] = None
        fill_id: Optional[int] = None
        if status == "downloading":
            bh = self._px(4)
            bar_canvas = tk.Canvas(
                mid, height=bh, bg=BORDER, highlightthickness=0, bd=0
            )
            bar_canvas.pack(fill="x", pady=(self._px(5), self._px(2)))
            pct = float(item.get("percent") or 0.0)
            fill_id = bar_canvas.create_rectangle(
                0, 0, int(self._px(480) * min(100.0, pct) / 100.0), bh, fill=ACCENT, width=0
            )

        msg = f"{item.get('time', '')}  ·  {item.get('message', '')}"
        msg_lbl = tk.Label(
            mid,
            text=msg,
            font=(FONT_FAMILY, 8),
            fg=TEXT_SECONDARY,
            bg=BG_WINDOW,
            anchor="w",
            wraplength=self._px(460),
            justify="left",
        )
        msg_lbl.pack(fill="x", pady=(self._px(2), 0))

        if status == "downloading" and badge_lbl is not None:
            self._active_widgets[str(item.get("id", ""))] = {
                "badge": badge_lbl,
                "title": title_lbl,
                "msg": msg_lbl,
                "bar": bar_canvas,
                "fill_id": fill_id,
            }

        actions = tk.Frame(row, bg=BG_WINDOW)
        actions.pack(side="right", anchor="n")

        if status == "done" and item.get("files"):
            first_file = item["files"][0]
            open_btn = tk.Label(
                actions,
                text="打开",
                font=(FONT_FAMILY, 9),
                fg=ACCENT,
                bg=BG_WINDOW,
                cursor="hand2",
                padx=self._px(6),
                pady=self._px(2),
            )
            open_btn.pack(side="right")
            open_btn.bind("<ButtonRelease-1>", lambda _e, p=first_file: _open_path(p))

            loc_btn = tk.Label(
                actions,
                text="位置",
                font=(FONT_FAMILY, 9),
                fg=TEXT_SECONDARY,
                bg=BG_WINDOW,
                cursor="hand2",
                padx=self._px(6),
                pady=self._px(2),
            )
            loc_btn.pack(side="right", padx=(0, self._px(4)))
            loc_btn.bind("<ButtonRelease-1>", lambda _e, p=first_file: _reveal_in_folder(p))
            loc_btn.bind("<Enter>", lambda _e, w=loc_btn: w.configure(fg=TEXT_PRIMARY))
            loc_btn.bind("<Leave>", lambda _e, w=loc_btn: w.configure(fg=TEXT_SECONDARY))
        elif status == "error" and item.get("url"):
            u = item["url"]
            btn = tk.Label(
                actions,
                text="重试",
                font=(FONT_FAMILY, 9),
                fg=ACCENT,
                bg=BG_WINDOW,
                cursor="hand2",
                padx=self._px(6),
                pady=self._px(2),
            )
            btn.pack(side="right")
            btn.bind("<ButtonRelease-1>", lambda _e, url=u: self._enqueue_download(url))

        if show_divider:
            tk.Frame(self._list_inner, bg=BORDER, height=1).pack(fill="x")

    # ------------------------------------------------------------------
    # 设置弹窗（Cookie、引擎一键升级、附加选项、运行日志）
    # ------------------------------------------------------------------
    def _open_settings(self) -> None:
        if self._settings_win and self._settings_win.winfo_exists():
            self._settings_win.focus_force()
            return

        win = tk.Toplevel(self.root)
        self._settings_win = win
        win.title("设置与引擎管理")
        win.configure(bg=BG_WINDOW)
        sw = self._px(580)
        sh = self._px(640)
        win.geometry(f"{sw}x{sh}")
        win.resizable(False, False)
        win.transient(self.root)

        pad = tk.Frame(win, bg=BG_WINDOW, padx=self._px(22), pady=self._px(16))
        pad.pack(fill="both", expand=True)

        # 底部按钮优先 pack(side="bottom") 确保永不被裁切
        footer = tk.Frame(pad, bg=BG_WINDOW)
        footer.pack(side="bottom", fill="x", pady=(self._px(10), 0))

        # 1. 引擎区
        tk.Label(
            pad, text="下载引擎", font=(FONT_FAMILY, 10, "bold"), fg=TEXT_PRIMARY, bg=BG_WINDOW
        ).pack(anchor="w")

        eng_frame = tk.Frame(pad, bg=BG_WINDOW, pady=self._px(6))
        eng_frame.pack(fill="x", pady=(self._px(2), self._px(10)))

        ver = get_f2_version()
        ver_label = tk.Label(
            eng_frame,
            text=f"主通道：免 Cookie 8 线程（内置）  ·  兜底 f2：{'已装 ' + ver if ver else '未装（可选）'}",
            font=(FONT_FAMILY, 9),
            fg=TEXT_SECONDARY,
            bg=BG_WINDOW,
        )
        ver_label.pack(side="left")

        def run_upgrade(dev: bool = False) -> None:
            upgrade_btn.set_disabled(True)
            upgrade_btn.set_text("升级中…")

            def worker() -> None:
                ok, msg = install_or_upgrade_f2(
                    use_github_dev=dev,
                    log_cb=lambda line: self._post_ui(lambda l=line: self._append_log(l)),
                )

                def done() -> None:
                    self._refresh_engine_badge()
                    new_ver = get_f2_version()
                    ver_label.configure(
                        text=f"当前状态：{'已安装 f2 ' + new_ver if new_ver else '尚未安装 f2'}",
                        fg=GREEN if ok else RED,
                    )
                    upgrade_btn.set_disabled(False)
                    upgrade_btn.set_text("一键升级")
                    self._set_status(msg.splitlines()[0], GREEN if ok else RED)

                self._post_ui(done)

            threading.Thread(target=worker, daemon=True).start()

        upgrade_btn = PillButton(
            eng_frame,
            text="升级 f2" if ver else "安装 f2",
            command=lambda: run_upgrade(False),
            bg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            fg_color="#FFFFFF",
            width=self._px(90),
            height=self._px(30),
            radius=self._px(7),
            font_size=9,
            bold=True,
            parent_bg=BG_WINDOW,
        )
        upgrade_btn.pack(side="right")

        tk.Frame(pad, bg=BORDER, height=1).pack(fill="x", pady=(0, self._px(12)))

        # 2. Cookie 区
        tk.Label(
            pad,
            text="抖音网页端 Cookie（防 403 / 提高成功率）",
            font=(FONT_FAMILY, 10, "bold"),
            fg=TEXT_PRIMARY,
            bg=BG_WINDOW,
        ).pack(anchor="w")

        cookie_box = tk.Text(
            pad,
            height=4,
            font=("Consolas", 9),
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            bd=0,
            relief="flat",
            highlightbackground=BORDER,
            highlightthickness=1,
            wrap="char",
            padx=8,
            pady=6,
        )
        cookie_box.pack(fill="x", pady=(self._px(6), self._px(12)))
        cookie_box.insert("1.0", self.cfg.cookie)

        tk.Frame(pad, bg=BORDER, height=1).pack(fill="x", pady=(0, self._px(12)))

        # 3. 附加选项（2x2 网格，去掉多余外框）
        tk.Label(
            pad, text="下载选项", font=(FONT_FAMILY, 10, "bold"), fg=TEXT_PRIMARY, bg=BG_WINDOW
        ).pack(anchor="w")

        opt_frame = tk.Frame(pad, bg=BG_WINDOW, pady=self._px(6))
        opt_frame.pack(fill="x", pady=(self._px(2), self._px(10)))
        opt_frame.columnconfigure(0, weight=1)
        opt_frame.columnconfigure(1, weight=1)

        var_folderize = tk.BooleanVar(value=self.cfg.folderize)
        var_music = tk.BooleanVar(value=self.cfg.music)
        var_cover = tk.BooleanVar(value=self.cfg.cover)
        var_desc = tk.BooleanVar(value=self.cfg.desc)

        for idx, (label, var) in enumerate([
            ("按作品建子文件夹", var_folderize),
            ("同时保存音频", var_music),
            ("同时保存封面", var_cover),
            ("同时保存文案", var_desc),
        ]):
            tk.Checkbutton(
                opt_frame,
                text=label,
                variable=var,
                font=(FONT_FAMILY, 9),
                fg=TEXT_PRIMARY,
                bg=BG_WINDOW,
                activebackground=BG_WINDOW,
                selectcolor=BG_CARD,
                anchor="w",
            ).grid(row=idx // 2, column=idx % 2, sticky="w", padx=(0, self._px(12)), pady=self._px(2))

        # 4. 运行日志
        tk.Label(
            pad, text="运行日志", font=(FONT_FAMILY, 10, "bold"), fg=TEXT_PRIMARY, bg=BG_WINDOW
        ).pack(anchor="w")

        log_text = tk.Text(
            pad,
            height=6,
            font=("Consolas", 8),
            bg="#1D1D1F",
            fg="#F5F5F7",
            bd=0,
            relief="flat",
            padx=8,
            pady=6,
            state="normal",
        )
        log_text.pack(fill="both", expand=True, pady=(self._px(6), 0))
        if self._log_lines:
            log_text.insert("1.0", "\n".join(self._log_lines) + "\n")
            log_text.see("end")
        log_text.configure(state="disabled")
        self._settings_log_text = log_text

        def save_and_close() -> None:
            self.cfg.cookie = cookie_box.get("1.0", "end").strip()
            self.cfg.folderize = var_folderize.get()
            self.cfg.music = var_music.get()
            self.cfg.cover = var_cover.get()
            self.cfg.desc = var_desc.get()
            self.cfg.save()
            self._set_status("设置已保存。", GREEN)
            win.destroy()

        PillButton(
            footer,
            text="保存",
            command=save_and_close,
            bg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            fg_color="#FFFFFF",
            width=self._px(90),
            height=self._px(34),
            radius=self._px(7),
            font_size=10,
            bold=True,
            parent_bg=BG_WINDOW,
        ).pack(side="right")

        cancel_link = tk.Label(
            footer,
            text="取消",
            font=(FONT_FAMILY, 10),
            fg=TEXT_SECONDARY,
            bg=BG_WINDOW,
            cursor="hand2",
            padx=self._px(14),
            pady=self._px(6),
        )
        cancel_link.pack(side="right", padx=(0, self._px(6)))
        cancel_link.bind("<ButtonRelease-1>", lambda _e: win.destroy())


def main() -> None:
    _enable_dpi_awareness()
    root = tk.Tk()
    DouyinDownloaderApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
