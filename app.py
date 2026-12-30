# -*- coding: utf-8 -*-
"""ddown v1.3.0 — Windows 单文件便携版。

珍珠白毛玻璃 + B 站 3 列 16:10 大封面网格 + 同图模糊铺底 + 真实本地视频封面抽帧。
"""

from __future__ import annotations

import ctypes
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Callable, Optional

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageTk

from core.config import DATA_DIR, AppConfig, load_history, save_history
from core.engine import (
    DownloadResult,
    download_douyin_url,
    get_f2_version,
    install_or_upgrade_f2,
)
from core.link_extractor import extract_douyin_urls

# ---------------------------------------------------------------------------
# 珍珠白毛玻璃设计令牌
# ---------------------------------------------------------------------------
BG_WINDOW = "#EEF1F5"
BG_CARD = "#FFFFFF"
BG_INPUT = "#FFFFFF"
BG_HOVER = "#E6EAF0"
BORDER = "#E1E6EE"
BORDER_STRONG = "#D1D6DE"

TEXT_PRIMARY = "#141518"
TEXT_SECONDARY = "#5B616B"
TEXT_TERTIARY = "#7A808A"

ACCENT = "#141518"
ACCENT_HOVER = "#2A2C31"
ACCENT_LIGHT = "#E8F2FC"

GREEN = "#248A3D"
ORANGE = "#B25000"
ORANGE_BG = "#FFF3E0"
RED = "#C81E1E"
RED_BG = "#FDECEC"

FONT_FAMILY = "Microsoft YaHei UI"
_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_COVER_CACHE_DIR = DATA_DIR / "covers"


def _enable_dpi_awareness() -> None:
    if os.name == "nt":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def _shorten_path(path_str: str, max_len: int = 30) -> str:
    if len(path_str) <= max_len:
        return path_str
    p = Path(path_str)
    parts = p.parts
    if len(parts) >= 3:
        drive = parts[0].rstrip("\\/")
        candidate = f"{drive}\\…\\{parts[-2]}\\{parts[-1]}"
        if len(candidate) <= max_len + 8:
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
    target = Path(path_str)
    if os.name == "nt":
        if target.exists():
            subprocess.Popen(["explorer", f"/select,{str(target)}"])
        elif target.parent.exists():
            os.startfile(str(target.parent))  # type: ignore[attr-defined]
        else:
            messagebox.showwarning("提示", f"目录不存在：\n{target.parent}")


def _extract_windows_thumb(video_path: str) -> Optional[Path]:
    """零依赖使用 Windows Shell 接口抽取真实视频封面并缓存。"""
    if os.name != "nt":
        return None
    vp = Path(video_path)
    if not vp.exists():
        return None
    _COVER_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = f"{abs(hash(str(vp.resolve()))) & 0xFFFFFFFF:08x}.png"
    out_png = _COVER_CACHE_DIR / key
    if out_png.exists() and out_png.stat().st_size > 200:
        return out_png

    ps_script = f"""
$code = @"
using System;
using System.Runtime.InteropServices;
using System.Drawing;
using System.Drawing.Imaging;
public class DdownThumb {{
    [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("bcc18b79-ba16-442f-80c4-8a59c30c463b")]
    public interface IShellItemImageFactory {{
        void GetImage([In, MarshalAs(UnmanagedType.Struct)] SIZE size, [In] int flags, [Out] out IntPtr phbm);
    }}
    [StructLayout(LayoutKind.Sequential)]
    public struct SIZE {{ public int cx; public int cy; public SIZE(int x, int y) {{ cx = x; cy = y; }} }}
    [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = false)]
    public static extern void SHCreateItemFromParsingName(string p, IntPtr b, [MarshalAs(UnmanagedType.LPStruct)] Guid g, out IShellItemImageFactory v);
    [DllImport("gdi32.dll")]
    public static extern bool DeleteObject(IntPtr h);
    public static void Save(string path, string outPath, int sz) {{
        IShellItemImageFactory f;
        SHCreateItemFromParsingName(path, IntPtr.Zero, typeof(IShellItemImageFactory).GUID, out f);
        IntPtr h; f.GetImage(new SIZE(sz, sz), 0, out h);
        using (Bitmap bmp = Bitmap.FromHbitmap(h)) {{ bmp.Save(outPath, ImageFormat.Png); }}
        DeleteObject(h);
    }}
}}
"@
Add-Type -TypeDefinition $code -ReferencedAssemblies System.Drawing
[DdownThumb]::Save('{str(vp).replace("'", "''")}', '{str(out_png).replace("'", "''")}', 560)
"""
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            timeout=10,
            capture_output=True,
            creationflags=_CREATE_NO_WINDOW,
        )
        if out_png.exists() and out_png.stat().st_size > 200:
            return out_png
    except Exception:
        pass
    return None


def _compose_blur_cover(img_path: Path, cw: int, ch: int, overlay_text: str = "") -> ImageTk.PhotoImage:
    """生成 16:10 「同图高斯模糊铺底 + 完整居中前景 + 底部渐隐角标」合成封面。"""
    src = Image.open(img_path).convert("RGB")
    sw, sh = src.size

    # 背景：同图放大裁剪 + 高斯模糊 + 轻微压暗
    bg_scale = max(cw / max(1, sw), ch / max(1, sh))
    bw, bh = max(1, int(sw * bg_scale)), max(1, int(sh * bg_scale))
    bg = src.resize((bw, bh), Image.Resampling.BILINEAR)
    left, top = (bw - cw) // 2, (bh - ch) // 2
    bg = bg.crop((left, top, left + cw, top + ch))
    bg = bg.filter(ImageFilter.GaussianBlur(radius=14))
    bg = ImageEnhance.Brightness(bg).enhance(0.76)

    # 前景：完整等比居中（绝不裁人脸、绝不裁字）
    fg_scale = min(cw / max(1, sw), ch / max(1, sh))
    fw, fh = max(1, int(sw * fg_scale)), max(1, int(sh * fg_scale))
    fg = src.resize((fw, fh), Image.Resampling.LANCZOS)
    bg.paste(fg, ((cw - fw) // 2, (ch - fh) // 2))

    # 底部柔和渐隐层
    scrim_h = max(24, int(ch * 0.28))
    overlay = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for y in range(scrim_h):
        alpha = int(170 * (y / scrim_h) ** 1.4)
        od.line([(0, ch - scrim_h + y), (cw, ch - scrim_h + y)], fill=(0, 0, 0, alpha))

    result = Image.alpha_composite(bg.convert("RGBA"), overlay)
    return ImageTk.PhotoImage(result)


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
    def __init__(
        self,
        master: tk.Misc,
        text: str,
        command: Optional[Callable[[], None]] = None,
        bg_color: str = ACCENT,
        hover_color: str = ACCENT_HOVER,
        fg_color: str = "#FFFFFF",
        border_color: Optional[str] = None,
        width: int = 88,
        height: int = 34,
        radius: int = 9,
        font_size: int = 10,
        bold: bool = True,
        parent_bg: str = BG_CARD,
    ) -> None:
        super().__init__(master, width=width, height=height, bg=parent_bg, highlightthickness=0, bd=0, cursor="hand2")
        self._text = text
        self._command = command
        self._fg_color = fg_color
        self._btn_w = width
        self._btn_h = height
        self._font = (FONT_FAMILY, font_size, "bold" if bold else "normal")
        self._disabled = False
        self._hover = False
        self._img_normal = _make_rounded_image(width, height, radius, bg_color, border_color)
        self._img_hover = _make_rounded_image(width, height, radius, hover_color, border_color)
        self._img_disabled = _make_rounded_image(width, height, radius, "#E5E5EA", None)
        self._render()
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", lambda _e: (not self._disabled and self._command and self._command()))

    def _set_hover(self, h: bool) -> None:
        if not self._disabled:
            self._hover = h
            self._render()

    def _render(self) -> None:
        self.delete("all")
        if self._disabled:
            img, fg = self._img_disabled, TEXT_TERTIARY
        elif self._hover:
            img, fg = self._img_hover, self._fg_color
        else:
            img, fg = self._img_normal, self._fg_color
        self.create_image(0, 0, anchor="nw", image=img)
        self.create_text(self._btn_w // 2, self._btn_h // 2, text=self._text, fill=fg, font=self._font)

    def set_text(self, text: str) -> None:
        self._text = text
        self._render()

    def set_disabled(self, disabled: bool) -> None:
        self._disabled = disabled
        self.configure(cursor="arrow" if disabled else "hand2")
        self._render()


class IOSToggle(tk.Canvas):
    def __init__(
        self,
        master: tk.Misc,
        value: bool = True,
        on_change: Optional[Callable[[bool], None]] = None,
        parent_bg: str = BG_WINDOW,
        width: int = 36,
        height: int = 20,
    ) -> None:
        super().__init__(master, width=width, height=height, bg=parent_bg, highlightthickness=0, bd=0, cursor="hand2")
        self._value = bool(value)
        self._on_change = on_change
        self._sw = width
        self._sh = height
        self._img_on = self._draw(True)
        self._img_off = self._draw(False)
        self._render()
        self.bind("<ButtonRelease-1>", self._toggle)

    def _draw(self, on: bool) -> ImageTk.PhotoImage:
        s = 3
        w, h = self._sw * s, self._sh * s
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, w - 1, h - 1], radius=h // 2, fill="#34C759" if on else "#D1D6DE")
        pad = 2 * s
        kd = h - 2 * pad
        x0 = (w - pad - kd) if on else pad
        d.ellipse([x0, pad, x0 + kd, pad + kd], fill="#FFFFFF")
        return ImageTk.PhotoImage(img.resize((self._sw, self._sh), Image.Resampling.LANCZOS))

    def _render(self) -> None:
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._img_on if self._value else self._img_off)

    def _toggle(self, _e: tk.Event) -> None:
        self._value = not self._value
        self._render()
        if self._on_change:
            self._on_change(self._value)


class RoundedCard(tk.Frame):
    def __init__(self, master: tk.Misc, width: int, height: int, radius: int = 14, bg: str = BG_CARD, parent_bg: str = BG_WINDOW, border: str = BORDER) -> None:
        super().__init__(master, bg=parent_bg, bd=0, highlightthickness=0)
        self._canvas = tk.Canvas(self, width=width, height=height, bg=parent_bg, highlightthickness=0, bd=0)
        self._canvas.pack(fill="both", expand=True)
        self._bg_img = _make_rounded_image(width, height, radius, bg, border, outline_width=1)
        self._canvas.create_image(0, 0, anchor="nw", image=self._bg_img)
        self.body = tk.Frame(self._canvas, bg=bg, bd=0, highlightthickness=0)
        self._canvas.create_window(16, 10, anchor="nw", window=self.body, width=width - 32, height=height - 20)


# ---------------------------------------------------------------------------
# 主应用窗口（3 列 16:10 B 站大封面网格）
# ---------------------------------------------------------------------------
class DouyinDownloaderApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        try:
            self._dpi = max(1.0, float(root.winfo_fpixels("1i")) / 96.0)
        except Exception:
            self._dpi = 1.0

        self.WIN_W = self._px(960)
        self.WIN_H = self._px(690)
        self.COLS = 3
        self.COVER_W = self._px(286)
        self.COVER_H = self._px(178)

        self.cfg = AppConfig.load()
        self.history: list[dict] = load_history(limit=50)
        self._ui_queue: queue.Queue = queue.Queue()
        self._last_clipboard = ""
        self._settings_win: Optional[tk.Toplevel] = None
        self._log_lines: list[str] = []
        self._active_widgets: dict[str, dict] = {}
        self._photo_refs: dict[str, ImageTk.PhotoImage] = {}
        self._thumb_pending: set[str] = set()

        self._setup_window()
        self._build_ui()
        self._refresh_engine_badge()
        self._render_history()

        try:
            self._last_clipboard = self.root.clipboard_get()
        except Exception:
            self._last_clipboard = ""

        self.root.after(120, self._drain_ui_queue)
        self.root.after(900, self._poll_clipboard)

    def _px(self, val: int) -> int:
        return int(round(val * self._dpi))

    def _setup_window(self) -> None:
        self.root.title("ddown")
        self.root.configure(bg=BG_WINDOW)
        self.root.resizable(False, False)
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.root.geometry(f"{self.WIN_W}x{self.WIN_H}+{max(0, (sw - self.WIN_W)//2)}+{max(0, (sh - self.WIN_H)//2 - 20)}")
        try:
            res_base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
            icon_png = res_base / "assets" / "app_icon.png"
            if icon_png.exists():
                icon = Image.open(icon_png).convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
                self._app_icon = ImageTk.PhotoImage(icon)
                self.root.iconphoto(True, self._app_icon)
        except Exception:
            pass

    def _build_ui(self) -> None:
        container = tk.Frame(self.root, bg=BG_WINDOW, padx=self._px(24), pady=self._px(18))
        container.pack(fill="both", expand=True)

        # 一体化磨砂输入条（无多余大字顶栏）
        card_w = self.WIN_W - self._px(48)
        dock = RoundedCard(container, width=card_w, height=self._px(58), radius=self._px(14), border=BORDER)
        dock.pack(fill="x")
        entry_row = tk.Frame(dock.body, bg=BG_CARD)
        entry_row.pack(fill="both", expand=True)

        self._url_var = tk.StringVar()
        self._url_entry = tk.Entry(
            entry_row,
            textvariable=self._url_var,
            font=(FONT_FAMILY, 10),
            fg=TEXT_PRIMARY,
            bg=BG_CARD,
            bd=0,
            relief="flat",
            insertbackground=TEXT_PRIMARY,
        )
        self._url_entry.pack(side="left", fill="x", expand=True, padx=(self._px(4), self._px(10)))
        self._url_entry.bind("<Return>", lambda _e: self._submit_input())

        PillButton(
            entry_row,
            text="下载",
            command=self._submit_input,
            bg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            width=self._px(88),
            height=self._px(36),
            radius=self._px(10),
            font_size=10,
            bold=True,
            parent_bg=BG_CARD,
        ).pack(side="right")

        # 轻盈工具行
        ctrl = tk.Frame(container, bg=BG_WINDOW)
        ctrl.pack(fill="x", pady=(self._px(10), self._px(14)))

        left_ctrl = tk.Frame(ctrl, bg=BG_WINDOW)
        left_ctrl.pack(side="left")

        IOSToggle(left_ctrl, value=self.cfg.watch_clipboard, on_change=self._on_watch_toggle, width=self._px(34), height=self._px(18)).pack(side="left")
        tk.Label(left_ctrl, text="监听剪贴板", font=(FONT_FAMILY, 9), fg=TEXT_SECONDARY, bg=BG_WINDOW).pack(side="left", padx=(self._px(6), 0))
        self._engine_badge = tk.Label(left_ctrl, text="", font=(FONT_FAMILY, 8), fg=TEXT_TERTIARY, bg=BG_WINDOW)
        self._engine_badge.pack(side="left", padx=(self._px(10), 0))
        self._status_bar = tk.Label(left_ctrl, text="", font=(FONT_FAMILY, 9), fg=TEXT_PRIMARY, bg=BG_WINDOW)
        self._status_bar.pack(side="left", padx=(self._px(14), 0))

        right_ctrl = tk.Frame(ctrl, bg=BG_WINDOW)
        right_ctrl.pack(side="right")
        self._path_label = tk.Label(right_ctrl, text=_shorten_path(self.cfg.download_dir, 26), font=(FONT_FAMILY, 8), fg=TEXT_TERTIARY, bg=BG_WINDOW)
        self._path_label.pack(side="left", padx=(0, self._px(12)))

        for txt, fn, fg in [
            ("更改", self._choose_folder, TEXT_SECONDARY),
            ("打开目录", lambda: _open_path(self.cfg.download_dir), TEXT_SECONDARY),
            ("清空", self._clear_history, TEXT_SECONDARY),
            ("设置", self._open_settings, TEXT_PRIMARY),
        ]:
            lbl = tk.Label(right_ctrl, text=txt, font=(FONT_FAMILY, 9, "bold" if txt == "设置" else "normal"), fg=fg, bg=BG_WINDOW, cursor="hand2")
            lbl.pack(side="left", padx=(self._px(10), 0))
            lbl.bind("<ButtonRelease-1>", lambda _e, f=fn: f())

        # 可滚动 3 列 B 站大封面网格
        list_outer = tk.Frame(container, bg=BG_WINDOW)
        list_outer.pack(fill="both", expand=True)

        self._list_canvas = tk.Canvas(list_outer, bg=BG_WINDOW, highlightthickness=0, bd=0)
        self._scrollbar = tk.Scrollbar(list_outer, orient="vertical", command=self._list_canvas.yview)
        self._list_inner = tk.Frame(self._list_canvas, bg=BG_WINDOW)
        self._list_inner.bind("<Configure>", lambda _e: self._list_canvas.configure(scrollregion=self._list_canvas.bbox("all")))
        self._list_window = self._list_canvas.create_window((0, 0), window=self._list_inner, anchor="nw")
        self._list_canvas.configure(yscrollcommand=self._scrollbar.set)
        self._list_canvas.pack(side="left", fill="both", expand=True)
        self._list_canvas.bind("<Configure>", lambda e: self._list_canvas.itemconfigure(self._list_window, width=e.width))
        self._list_canvas.bind_all("<MouseWheel>", lambda e: self._list_canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"))

    # ------------------------------------------------------------------
    # 状态 / 剪贴板 / 下载
    # ------------------------------------------------------------------
    def _refresh_engine_badge(self) -> None:
        ver = get_f2_version()
        self._engine_badge.configure(text=f"f2 {ver}" if ver else "免 Cookie 直连")

    def _set_status(self, text: str, color: str = TEXT_PRIMARY) -> None:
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

    def _on_watch_toggle(self, val: bool) -> None:
        self.cfg.watch_clipboard = val
        self.cfg.save()
        self._set_status("已开启剪贴板检测（填入后需点「下载」确认）" if val else "已关闭剪贴板检测", TEXT_SECONDARY)

    def _choose_folder(self) -> None:
        folder = filedialog.askdirectory(title="选择保存目录", initialdir=self.cfg.download_dir)
        if folder:
            self.cfg.download_dir = folder
            self.cfg.save()
            self._path_label.configure(text=_shorten_path(folder, 26))

    def _poll_clipboard(self) -> None:
        if self.cfg.watch_clipboard:
            try:
                current = self.root.clipboard_get()
            except Exception:
                current = ""
            if current and current != self._last_clipboard:
                self._last_clipboard = current
                urls = extract_douyin_urls(current)
                if urls:
                    self._url_var.set(urls[0])
                    self._set_status("已填入剪贴板链接，点「下载」确认", "#0071E3")
        self.root.after(900, self._poll_clipboard)

    def _submit_input(self) -> None:
        raw = self._url_var.get().strip()
        urls = extract_douyin_urls(raw)
        if not urls:
            self._set_status("请填入有效链接", RED)
            return
        self._url_var.set("")
        self._set_status("")
        for url in urls:
            self._enqueue_download(url)

    def _enqueue_download(self, url: str) -> None:
        item_id = f"{time.time():.6f}"
        item = {
            "id": item_id,
            "url": url,
            "title": url,
            "status": "downloading",
            "percent": 0.0,
            "message": "正在解析…",
            "files": [],
            "time": datetime.now().strftime("%H:%M"),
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
                    item["message"] = f"{done/1048576:.1f} / {total/1048576:.1f} MB · {spd:.1f} MB/s"
                else:
                    item["message"] = "下载中…"
                self._update_active_card(item)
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
                    item["message"] = result.message.replace("已完成，", "").replace(" · 免 Cookie", "")
                    self._set_status("")
                else:
                    item["status"] = "error"
                    item["message"] = result.message
                    self._set_status(result.message, RED)
                save_history(self.history, limit=50)
                self._render_history()

            self._post_ui(finish)

        threading.Thread(target=worker, daemon=True).start()

    def _update_active_card(self, item: dict) -> None:
        w = self._active_widgets.get(str(item.get("id", "")))
        if not w:
            return
        try:
            pct = float(item.get("percent") or 0.0)
            w["title"].configure(text=str(item.get("title") or item.get("url") or ""))
            w["cover_left"].configure(text=item.get("message", ""))
            w["cover_right"].configure(text=f"{int(round(pct))}%")
            bar = w["bar"]
            bar.coords(w["fill_id"], 0, 0, int(self.COVER_W * min(100.0, pct) / 100.0), self._px(4))
        except Exception:
            pass

    def _ensure_cover_async(self, item: dict, canvas: tk.Canvas, img_item_id: int) -> None:
        files = item.get("files") or []
        if not files:
            return
        fp = files[0]
        if fp in self._photo_refs:
            canvas.itemconfigure(img_item_id, image=self._photo_refs[fp])
            return
        if fp in self._thumb_pending:
            return
        self._thumb_pending.add(fp)

        def job() -> None:
            thumb_path = _extract_windows_thumb(fp)
            if thumb_path:
                def apply() -> None:
                    try:
                        photo = _compose_blur_cover(thumb_path, self.COVER_W, self.COVER_H)
                        self._photo_refs[fp] = photo
                        if canvas.winfo_exists():
                            canvas.itemconfigure(img_item_id, image=photo)
                    except Exception:
                        pass
                self._post_ui(apply)
            self._thumb_pending.discard(fp)

        threading.Thread(target=job, daemon=True).start()

    def _clear_history(self) -> None:
        self.history = [it for it in self.history if it.get("status") == "downloading"]
        save_history(self.history, limit=50)
        self._render_history()

    def _render_history(self) -> None:
        self._active_widgets.clear()
        for child in self._list_inner.winfo_children():
            child.destroy()

        if not self.history:
            empty = tk.Frame(self._list_inner, bg=BG_WINDOW, pady=self._px(120))
            empty.pack(fill="both", expand=True)
            tk.Label(empty, text="复制链接后粘贴到上方，点「下载」开始", font=(FONT_FAMILY, 10), fg=TEXT_TERTIARY, bg=BG_WINDOW).pack()
            self._scrollbar.pack_forget()
            return

        if len(self.history) > 6:
            self._scrollbar.pack(side="right", fill="y")
        else:
            self._scrollbar.pack_forget()

        for c in range(self.COLS):
            self._list_inner.columnconfigure(c, weight=1)

        for idx, item in enumerate(self.history[:30]):
            r, c = divmod(idx, self.COLS)
            self._build_grid_card(item, r, c)

    def _build_grid_card(self, item: dict, row: int, col: int) -> None:
        status = item.get("status", "done")
        card = tk.Frame(
            self._list_inner,
            bg=BG_CARD,
            highlightbackground=BORDER,
            highlightthickness=1,
        )
        card.grid(row=row, column=col, sticky="nsew", padx=self._px(6), pady=self._px(8))

        # 16:10 大封面画布
        cover_bg = "#FDECEC" if status == "error" else "#1C1C1E"
        cover = tk.Canvas(card, width=self.COVER_W, height=self.COVER_H, bg=cover_bg, highlightthickness=0, bd=0, cursor="hand2")
        cover.pack(fill="x")
        img_id = cover.create_image(0, 0, anchor="nw")

        if status == "error":
            cover.create_text(self.COVER_W // 2, self.COVER_H // 2, text="解析失败", fill=RED, font=(FONT_FAMILY, 11, "bold"))
        elif status == "downloading":
            pct = float(item.get("percent") or 0.0)
            cover.create_text(self.COVER_W // 2, self.COVER_H // 2 - self._px(8), text=f"{int(round(pct))}%" if pct > 0 else "解析中", fill="#FFFFFF", font=(FONT_FAMILY, 14, "bold"))
        else:
            if item.get("files"):
                self._ensure_cover_async(item, cover, img_id)
                cover.bind("<ButtonRelease-1>", lambda _e, p=item["files"][0]: _open_path(p))

        # 封面底部文字层 / 进度条
        bar_canvas: Optional[tk.Canvas] = None
        fill_id: Optional[int] = None
        lbl_left: Optional[tk.Label] = None
        lbl_right: Optional[tk.Label] = None
        if status == "downloading":
            bh = self._px(4)
            bar_canvas = tk.Canvas(card, height=bh, bg="#E5E7EB", highlightthickness=0, bd=0)
            bar_canvas.pack(fill="x")
            pct = float(item.get("percent") or 0.0)
            fill_id = bar_canvas.create_rectangle(0, 0, int(self.COVER_W * min(100.0, pct) / 100.0), bh, fill=ACCENT, width=0)

        body = tk.Frame(card, bg=BG_CARD, padx=self._px(10), pady=self._px(9))
        body.pack(fill="both", expand=True)

        title_lbl = tk.Label(
            body,
            text=str(item.get("title") or item.get("url") or ""),
            font=(FONT_FAMILY, 9, "bold"),
            fg=TEXT_PRIMARY,
            bg=BG_CARD,
            anchor="w",
            justify="left",
            wraplength=self.COVER_W - self._px(20),
        )
        title_lbl.pack(fill="x", anchor="w")

        foot = tk.Frame(body, bg=BG_CARD)
        foot.pack(fill="x", side="bottom", pady=(self._px(8), 0))

        lbl_left = tk.Label(
            foot,
            text=str(item.get("message", "")) if status == "downloading" else f"{item.get('time', '')} · {str(item.get('message', ''))[:16]}",
            font=(FONT_FAMILY, 8),
            fg=TEXT_SECONDARY,
            bg=BG_CARD,
            anchor="w",
        )
        lbl_left.pack(side="left", fill="x", expand=True)

        if status == "downloading":
            lbl_right = tk.Label(foot, text=f"{int(round(float(item.get('percent') or 0)))}%", font=(FONT_FAMILY, 8, "bold"), fg=TEXT_PRIMARY, bg=BG_CARD)
            lbl_right.pack(side="right")
            self._active_widgets[str(item.get("id", ""))] = {
                "title": title_lbl,
                "cover_left": lbl_left,
                "cover_right": lbl_right,
                "bar": bar_canvas,
                "fill_id": fill_id,
            }
        elif status == "done" and item.get("files"):
            fp = item["files"][0]
            loc = tk.Label(foot, text="位置", font=(FONT_FAMILY, 8, "bold"), fg=TEXT_SECONDARY, bg="#F1F3F6", padx=self._px(8), pady=self._px(2), cursor="hand2")
            loc.pack(side="left", padx=(0, self._px(5)))
            loc.bind("<ButtonRelease-1>", lambda _e, p=fp: _reveal_in_folder(p))
            op = tk.Label(foot, text="打开", font=(FONT_FAMILY, 8, "bold"), fg="#FFFFFF", bg=ACCENT, padx=self._px(9), pady=self._px(2), cursor="hand2")
            op.pack(side="left")
            op.bind("<ButtonRelease-1>", lambda _e, p=fp: _open_path(p))
        elif status == "error" and item.get("url"):
            u = item["url"]
            rt = tk.Label(foot, text="重试", font=(FONT_FAMILY, 8, "bold"), fg="#FFFFFF", bg=ACCENT, padx=self._px(9), pady=self._px(2), cursor="hand2")
            rt.pack(side="right")
            rt.bind("<ButtonRelease-1>", lambda _e, url=u: self._enqueue_download(url))

    # ------------------------------------------------------------------
    # 设置弹窗
    # ------------------------------------------------------------------
    def _open_settings(self) -> None:
        if self._settings_win and self._settings_win.winfo_exists():
            self._settings_win.focus_force()
            return
        win = tk.Toplevel(self.root)
        self._settings_win = win
        win.title("设置")
        win.configure(bg=BG_WINDOW)
        win.geometry(f"{self._px(560)}x{self._px(600)}")
        win.resizable(False, False)
        win.transient(self.root)

        pad = tk.Frame(win, bg=BG_WINDOW, padx=self._px(22), pady=self._px(16))
        pad.pack(fill="both", expand=True)
        footer = tk.Frame(pad, bg=BG_WINDOW)
        footer.pack(side="bottom", fill="x", pady=(self._px(10), 0))

        tk.Label(pad, text="下载引擎", font=(FONT_FAMILY, 10, "bold"), fg=TEXT_PRIMARY, bg=BG_WINDOW).pack(anchor="w")
        eng = tk.Frame(pad, bg=BG_WINDOW, pady=self._px(6))
        eng.pack(fill="x")
        ver = get_f2_version()
        ver_lbl = tk.Label(eng, text=f"主通道：免 Cookie 8 线程  ·  兜底 f2：{'已装 ' + ver if ver else '未装（可选）'}", font=(FONT_FAMILY, 9), fg=TEXT_SECONDARY, bg=BG_WINDOW)
        ver_lbl.pack(side="left")

        def run_up() -> None:
            up_btn.set_disabled(True)
            up_btn.set_text("升级中…")
            def w() -> None:
                ok, msg = install_or_upgrade_f2(False, log_cb=lambda l: self._post_ui(lambda s=l: self._append_log(s)))
                def d() -> None:
                    self._refresh_engine_badge()
                    nv = get_f2_version()
                    ver_lbl.configure(text=f"主通道：免 Cookie 8 线程  ·  兜底 f2：{'已装 ' + nv if nv else '未装（可选）'}")
                    up_btn.set_disabled(False)
                    up_btn.set_text("升级 f2")
                    self._set_status(msg.splitlines()[0], GREEN if ok else RED)
                self._post_ui(d)
            threading.Thread(target=w, daemon=True).start()

        up_btn = PillButton(eng, text="升级 f2" if ver else "安装 f2", command=run_up, width=self._px(86), height=self._px(30), radius=self._px(8), font_size=9, parent_bg=BG_WINDOW)
        up_btn.pack(side="right")

        tk.Frame(pad, bg=BORDER, height=1).pack(fill="x", pady=self._px(10))
        tk.Label(pad, text="Cookie（可选，仅私密/特殊作品需要）", font=(FONT_FAMILY, 10, "bold"), fg=TEXT_PRIMARY, bg=BG_WINDOW).pack(anchor="w")
        cbox = tk.Text(pad, height=4, font=("Consolas", 9), bg=BG_CARD, fg=TEXT_PRIMARY, bd=0, highlightbackground=BORDER, highlightthickness=1, wrap="char", padx=8, pady=6)
        cbox.pack(fill="x", pady=(self._px(6), self._px(10)))
        cbox.insert("1.0", self.cfg.cookie)

        tk.Label(pad, text="运行日志", font=(FONT_FAMILY, 10, "bold"), fg=TEXT_PRIMARY, bg=BG_WINDOW).pack(anchor="w")
        lbox = tk.Text(pad, height=8, font=("Consolas", 8), bg="#141518", fg="#F5F5F7", bd=0, padx=8, pady=6)
        lbox.pack(fill="both", expand=True, pady=(self._px(6), 0))
        if self._log_lines:
            lbox.insert("1.0", "\n".join(self._log_lines) + "\n")
            lbox.see("end")
        lbox.configure(state="disabled")
        self._settings_log_text = lbox

        def save_close() -> None:
            self.cfg.cookie = cbox.get("1.0", "end").strip()
            self.cfg.save()
            win.destroy()

        PillButton(footer, text="保存", command=save_close, width=self._px(88), height=self._px(34), radius=self._px(8), parent_bg=BG_WINDOW).pack(side="right")
        cl = tk.Label(footer, text="取消", font=(FONT_FAMILY, 10), fg=TEXT_SECONDARY, bg=BG_WINDOW, cursor="hand2", padx=self._px(12))
        cl.pack(side="right")
        cl.bind("<ButtonRelease-1>", lambda _e: win.destroy())


def main() -> None:
    _enable_dpi_awareness()
    root = tk.Tk()
    DouyinDownloaderApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
