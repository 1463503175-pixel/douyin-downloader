# -*- coding: utf-8 -*-
"""ddown 引擎解耦封装层。

策略顺序（模仿 1DM 免登录体验，零 F12 / 零手动 Cookie）：
1. 主通道：移动端分享页（iesdouyin.com）解析 `_ROUTER_DATA` → 无水印直链
   （自动尝试 1080p，回退 720p / 原始地址），流式下载 MP4 / 图集，全程无需 Cookie。
2. 兜底通道：调用本地独立环境 `.venv-f2` 中的开源引擎 `Johnserf-Seed/f2`
   （处理需要登录态/Cookie 或特殊接口的作品，支持一键升级）。
"""

from __future__ import annotations

import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, List, Optional

from .config import APP_DIR, AppConfig, write_f2_config

LogCallback = Callable[[str], None]
ProgressCallback = Callable[[float, int, int, float, str], None]

_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1"
)
_ROUTER_DATA_RE = re.compile(r"_ROUTER_DATA\s*=\s*(\{.*?\})\s*</script>", re.S)
_AWEME_ID_RE = re.compile(r"/(?:video|note)/(\d+)")
_SAFE_NAME_RE = re.compile(r'[\\/:*?"<>|\r\n\t]+')


@dataclass
class DownloadResult:
    success: bool
    url: str
    files: List[str] = field(default_factory=list)
    message: str = ""
    raw_log: str = ""
    elapsed_sec: float = 0.0


def _find_venv_dir() -> Path:
    for candidate in (APP_DIR / ".venv-f2", APP_DIR.parent / ".venv-f2"):
        if candidate.exists():
            return candidate
    return APP_DIR / ".venv-f2"


def _venv_python() -> Optional[Path]:
    vd = _find_venv_dir()
    for rel in ("Scripts/python.exe", "bin/python"):
        p = vd / rel
        if p.exists():
            return p
    return None


def _venv_f2() -> Optional[Path]:
    vd = _find_venv_dir()
    for rel in ("Scripts/f2.exe", "bin/f2"):
        p = vd / rel
        if p.exists():
            return p
    return None


def _resolve_python() -> Optional[str]:
    """优先使用项目独立 .venv-f2（Python 3.12），其次回退系统 Python。"""
    vp = _venv_python()
    if vp:
        return str(vp)
    if not getattr(sys, "frozen", False):
        return sys.executable
    for name in ("python", "python3"):
        found = shutil.which(name)
        if found and Path(found).exists():
            return found
    local_py = Path.home() / "AppData" / "Local" / "Programs" / "Python"
    if local_py.exists():
        for py in sorted(local_py.glob("Python*/python.exe"), reverse=True):
            return str(py)
    return None


def _resolve_f2_cmd() -> Optional[List[str]]:
    vf = _venv_f2()
    if vf:
        return [str(vf)]
    vp = _venv_python()
    if vp:
        return [str(vp), "-m", "f2"]
    f2_exe = shutil.which("f2")
    if f2_exe and Path(f2_exe).exists():
        return [f2_exe]
    py = _resolve_python()
    if py:
        return [py, "-m", "f2"]
    return None


def get_f2_version() -> Optional[str]:
    """返回已安装的 f2 版本号；未安装时返回 None。"""
    py = _resolve_python()
    if not py:
        return None
    if not getattr(sys, "frozen", False) and Path(py).resolve() == Path(sys.executable).resolve():
        try:
            return importlib.metadata.version("f2")
        except importlib.metadata.PackageNotFoundError:
            return None
        except Exception:
            return None
    try:
        out = subprocess.check_output(
            [py, "-c", "import importlib.metadata as m; print(m.version('f2'))"],
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            timeout=5,
            creationflags=_CREATE_NO_WINDOW,
        ).strip()
        return out or None
    except Exception:
        return None


def is_f2_installed() -> bool:
    return get_f2_version() is not None


def _build_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _snapshot_files(root: Path) -> dict[str, float]:
    snapshot: dict[str, float] = {}
    if not root.exists():
        return snapshot
    for path in root.rglob("*"):
        if path.is_file():
            try:
                snapshot[str(path)] = path.stat().st_mtime
            except OSError:
                continue
    return snapshot


def _find_new_files(before: dict[str, float], after: dict[str, float]) -> List[str]:
    created = [
        p
        for p, mtime in after.items()
        if (p not in before or mtime > before[p] + 0.01)
        and not p.lower().endswith((".tmp", ".part", ".aria2"))
    ]
    created.sort(key=lambda p: after.get(p, 0), reverse=True)
    return created


def _sanitize_filename(name: str, fallback: str) -> str:
    cleaned = _SAFE_NAME_RE.sub(" ", name).strip().strip(".")
    cleaned = re.sub(r"\s+", " ", cleaned)
    if len(cleaned) > 70:
        cleaned = cleaned[:70].rstrip()
    return cleaned or fallback


def _find_json_key(obj: Any, target: str) -> Any:
    if isinstance(obj, dict):
        if target in obj:
            return obj[target]
        for v in obj.values():
            found = _find_json_key(v, target)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for it in obj:
            found = _find_json_key(it, target)
            if found is not None:
                return found
    return None


def _http_get_text(url: str, timeout: int = 15) -> tuple[str, str]:
    req = urllib.request.Request(url, headers={"User-Agent": _MOBILE_UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        final_url = resp.geturl()
        body = resp.read().decode("utf-8", errors="replace")
        return final_url, body


def _stream_download_file(
    url: str,
    dest: Path,
    timeout: int = 60,
    log_cb: Optional[LogCallback] = None,
    threads: int = 8,
    progress_cb: Optional[ProgressCallback] = None,
    display_title: str = "",
) -> tuple[bool, int, str]:
    """模仿 1DM 多线程分片下载（支持 Range 时 8 线程并发，实时字节级进度回调）。"""
    tmp = dest.with_suffix(dest.suffix + ".part")

    final_url = url
    total = 0
    supports_range = False
    try:
        probe_req = urllib.request.Request(
            url, headers={"User-Agent": _MOBILE_UA, "Range": "bytes=0-0"}
        )
        with urllib.request.urlopen(probe_req, timeout=20) as resp:
            final_url = resp.geturl()
            ct = (resp.headers.get("content-type") or "").lower()
            if "text/html" in ct:
                return False, 0, f"返回非媒体内容：{ct}"
            cr = resp.headers.get("content-range") or ""
            if "/" in cr:
                total_str = cr.rsplit("/", 1)[-1].strip()
                if total_str.isdigit():
                    total = int(total_str)
                    supports_range = True
            if total == 0:
                cl = resp.headers.get("content-length")
                if cl and cl.isdigit():
                    total = int(cl)
                ar = (resp.headers.get("accept-ranges") or "").lower()
                supports_range = "bytes" in ar
    except Exception:
        supports_range = False

    if progress_cb and total > 0:
        progress_cb(0.0, 0, total, 0.0, display_title)

    # 2. 若支持 Range 且文件 >= 2 MB，启用 8 线程分片并发下载（共享锁平滑上报进度）
    if supports_range and total >= 2 * 1024 * 1024 and threads > 1:
        num_parts = min(threads, max(2, total // (2 * 1024 * 1024)))
        part_size = total // num_parts
        ranges = []
        for i in range(num_parts):
            start = i * part_size
            end = (total - 1) if i == num_parts - 1 else ((i + 1) * part_size - 1)
            ranges.append((i, start, end))

        t0 = time.monotonic()
        part_files: dict[int, Path] = {}
        lock = threading.Lock()
        state = {"done": 0, "last_ui": 0.0}

        def report(force: bool = False) -> None:
            if not progress_cb:
                return
            now = time.monotonic()
            if not force and now - state["last_ui"] < 0.2:
                return
            state["last_ui"] = now
            done = state["done"]
            elapsed = max(0.1, now - t0)
            spd = (done / 1048576) / elapsed
            pct = min(99.9, done * 100.0 / total) if total > 0 else 0.0
            progress_cb(pct, done, total, spd, display_title)

        def fetch_part(idx: int, start: int, end: int) -> tuple[int, int]:
            pf = dest.with_suffix(f"{dest.suffix}.p{idx}")
            req = urllib.request.Request(
                final_url,
                headers={"User-Agent": _MOBILE_UA, "Range": f"bytes={start}-{end}"},
            )
            got = 0
            with urllib.request.urlopen(req, timeout=timeout) as r, open(pf, "wb") as f:
                while True:
                    chunk = r.read(128 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    n = len(chunk)
                    got += n
                    with lock:
                        state["done"] += n
                        report(force=False)
            expected = end - start + 1
            if got != expected:
                raise IOError(f"分片 {idx} 不完整：{got}/{expected}")
            part_files[idx] = pf
            return idx, got

        try:
            if log_cb:
                log_cb(f"启用 {num_parts} 线程并发下载（{total/1048576:.1f} MB）…")
            with ThreadPoolExecutor(max_workers=num_parts) as pool:
                futs = [pool.submit(fetch_part, i, s, e) for i, s, e in ranges]
                for fut in as_completed(futs):
                    fut.result()
            with lock:
                report(force=True)
            with open(tmp, "wb") as out:
                for i in range(num_parts):
                    pf = part_files[i]
                    with open(pf, "rb") as src:
                        shutil.copyfileobj(src, out, length=512 * 1024)
            for pf in part_files.values():
                pf.unlink(missing_ok=True)
            tmp.replace(dest)
            if progress_cb:
                elapsed = max(0.1, time.monotonic() - t0)
                progress_cb(100.0, total, total, (total / 1048576) / elapsed, display_title)
            return True, total, ""
        except Exception as exc:
            for pf in part_files.values():
                pf.unlink(missing_ok=True)
            tmp.unlink(missing_ok=True)
            if log_cb:
                log_cb(f"多线程分片回退单线程：{exc}")

    # 3. 单线程流式下载回退
    req = urllib.request.Request(final_url, headers={"User-Agent": _MOBILE_UA})
    written = 0
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ct = (resp.headers.get("content-type") or "").lower()
            if "text/html" in ct:
                return False, 0, f"返回非媒体内容：{ct}"
            cl = resp.headers.get("content-length")
            if cl and cl.isdigit():
                total = int(cl)
            last_ui = 0.0
            last_log = t0
            with open(tmp, "wb") as f:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    written += len(chunk)
                    now = time.monotonic()
                    if progress_cb and now - last_ui >= 0.2:
                        last_ui = now
                        elapsed = max(0.1, now - t0)
                        spd = (written / 1048576) / elapsed
                        pct = min(99.9, written * 100.0 / total) if total > 0 else 0.0
                        progress_cb(pct, written, total, spd, display_title)
                    if log_cb and now - last_log >= 1.5:
                        last_log = now
                        mb = written / 1048576
                        if total > 0:
                            log_cb(f"下载中：{mb:.1f} / {total/1048576:.1f} MB ({written*100.0/total:.0f}%)")
                        else:
                            log_cb(f"下载中：{mb:.1f} MB")
        if written < 1024:
            tmp.unlink(missing_ok=True)
            return False, 0, f"文件过小（{written} 字节）"
        tmp.replace(dest)
        if progress_cb:
            elapsed = max(0.1, time.monotonic() - t0)
            progress_cb(100.0, written, max(total, written), (written / 1048576) / elapsed, display_title)
        return True, written, ""
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        return False, 0, str(exc)


def _download_via_mobile_share(
    url: str,
    cfg: AppConfig,
    log_cb: Optional[LogCallback] = None,
    progress_cb: Optional[ProgressCallback] = None,
) -> DownloadResult:
    """免 Cookie 主通道：解析移动端分享页并直接流式下载无水印 1080p/720p 视频或图集。"""
    t0 = time.monotonic()
    logs: List[str] = []

    def emit(msg: str) -> None:
        logs.append(msg)
        if log_cb:
            log_cb(msg)

    try:
        emit(f"[免 Cookie 通道] 正在解析：{url}")
        final_url, html = _http_get_text(url, timeout=max(15, cfg.timeout))
        m_id = _AWEME_ID_RE.search(final_url)
        if not m_id:
            return DownloadResult(
                success=False,
                url=url,
                message="未能从跳转链接提取作品 ID",
                raw_log="\n".join(logs),
                elapsed_sec=time.monotonic() - t0,
            )
        aweme_id = m_id.group(1)
        emit(f"已提取作品 ID：{aweme_id}")

        if "iesdouyin.com/share/" not in final_url:
            share_url = f"https://www.iesdouyin.com/share/video/{aweme_id}/"
            _, html = _http_get_text(share_url, timeout=max(15, cfg.timeout))

        m_data = _ROUTER_DATA_RE.search(html)
        if not m_data:
            return DownloadResult(
                success=False,
                url=url,
                message="分享页未包含 _ROUTER_DATA",
                raw_log="\n".join(logs),
                elapsed_sec=time.monotonic() - t0,
            )

        data = json.loads(m_data.group(1))
        item_list = _find_json_key(data, "item_list")
        if not item_list or not isinstance(item_list, list):
            return DownloadResult(
                success=False,
                url=url,
                message="分享页未返回作品数据",
                raw_log="\n".join(logs),
                elapsed_sec=time.monotonic() - t0,
            )

        item = item_list[0]
        desc = str(item.get("desc") or "").strip()
        title = _sanitize_filename(desc, fallback=f"douyin_{aweme_id}")
        save_dir = Path(cfg.download_dir)
        save_dir.mkdir(parents=True, exist_ok=True)
        if cfg.folderize:
            save_dir = save_dir / title
            save_dir.mkdir(parents=True, exist_ok=True)

        saved_files: List[str] = []

        # 图集作品
        images = item.get("images")
        if isinstance(images, list) and images:
            emit(f"检测到图集（共 {len(images)} 张），正在无水印下载…")
            for idx, im in enumerate(images, 1):
                url_list = im.get("url_list") or []
                if not url_list:
                    continue
                dest = save_dir / f"{title}_{idx:02d}.jpeg"
                ok, nbytes, err = _stream_download_file(
                    url_list[0], dest, timeout=45, log_cb=None, progress_cb=None
                )
                if ok:
                    saved_files.append(str(dest))
                    emit(f"已保存图片 {idx}/{len(images)}（{nbytes/1024:.0f} KB）")
                    if progress_cb:
                        progress_cb(idx * 100.0 / len(images), idx, len(images), 0.0, title)
                else:
                    emit(f"图片 {idx} 失败：{err}")
            if saved_files:
                elapsed = time.monotonic() - t0
                return DownloadResult(
                    success=True,
                    url=url,
                    files=saved_files,
                    message=f"已完成，保存 {len(saved_files)} 张图片（{elapsed:.1f}s · 免 Cookie）",
                    raw_log="\n".join(logs),
                    elapsed_sec=elapsed,
                )

        # 视频作品：去掉 playwm → play 并优先尝试 1080p
        play_urls = (item.get("video") or {}).get("play_addr", {}).get("url_list") or []
        if not play_urls:
            return DownloadResult(
                success=False,
                url=url,
                message="未在作品数据中找到视频地址",
                raw_log="\n".join(logs),
                elapsed_sec=time.monotonic() - t0,
            )

        candidates: List[tuple[str, str]] = []
        raw_clean = play_urls[0].replace("playwm", "play")
        if "ratio=" in raw_clean:
            candidates.append(("1080p", re.sub(r"ratio=[^&]+", "ratio=1080p", raw_clean)))
        candidates.append(("默认清晰度", raw_clean))

        dest_mp4 = save_dir / f"{title}.mp4"
        for label, cand_url in candidates:
            emit(f"正在下载无水印视频（{label}）…")
            ok, nbytes, err = _stream_download_file(
                cand_url,
                dest_mp4,
                timeout=120,
                log_cb=emit,
                progress_cb=progress_cb,
                display_title=dest_mp4.name,
            )
            if ok:
                saved_files.append(str(dest_mp4))
                mb = nbytes / (1024 * 1024)
                if cfg.desc and desc:
                    txt_path = save_dir / f"{title}.txt"
                    txt_path.write_text(desc, encoding="utf-8")
                    saved_files.append(str(txt_path))
                elapsed = time.monotonic() - t0
                emit(f"下载完成：{dest_mp4.name}（{mb:.1f} MB，{elapsed:.1f}s）")
                return DownloadResult(
                    success=True,
                    url=url,
                    files=saved_files,
                    message=f"已完成，{label} · {mb:.1f} MB（{elapsed:.1f}s · 免 Cookie）",
                    raw_log="\n".join(logs),
                    elapsed_sec=elapsed,
                )
            emit(f"{label} 下载未成功：{err}")

        return DownloadResult(
            success=False,
            url=url,
            message="直链下载失败，将自动尝试 f2 兜底",
            raw_log="\n".join(logs),
            elapsed_sec=time.monotonic() - t0,
        )
    except Exception as exc:
        emit(f"免 Cookie 通道异常：{exc}")
        return DownloadResult(
            success=False,
            url=url,
            message=str(exc),
            raw_log="\n".join(logs),
            elapsed_sec=time.monotonic() - t0,
        )


def run_command_stream(
    args: List[str],
    log_cb: Optional[LogCallback] = None,
    timeout: int = 300,
) -> tuple[int, str]:
    collected: List[str] = []
    start = time.monotonic()

    try:
        proc = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=_build_env(),
            creationflags=_CREATE_NO_WINDOW,
        )
    except Exception as exc:
        msg = f"无法启动子进程：{exc}"
        if log_cb:
            log_cb(msg)
        return -1, msg

    assert proc.stdout is not None
    try:
        for line in proc.stdout:
            text = line.rstrip("\r\n")
            if text:
                collected.append(text)
                if log_cb:
                    log_cb(text)
            if time.monotonic() - start > timeout:
                proc.kill()
                msg = f"执行超时（超过 {timeout} 秒）"
                collected.append(msg)
                if log_cb:
                    log_cb(msg)
                return -2, "\n".join(collected)
        code = proc.wait(timeout=15)
    except Exception as exc:
        proc.kill()
        msg = f"执行异常：{exc}"
        collected.append(msg)
        if log_cb:
            log_cb(msg)
        return -3, "\n".join(collected)

    return code, "\n".join(collected)


def install_or_upgrade_f2(
    use_github_dev: bool = False,
    log_cb: Optional[LogCallback] = None,
) -> tuple[bool, str]:
    """一键安装或升级 f2 兜底引擎（优先使用 uv + 独立 Python 3.12 环境）。"""
    target = (
        "git+https://github.com/Johnserf-Seed/f2.git" if use_github_dev else "f2"
    )
    uv_exe = shutil.which("uv")
    vp = _venv_python()
    if uv_exe and vp:
        args = [uv_exe, "pip", "install", "--python", str(vp), "-U", target]
    else:
        py = _resolve_python()
        if not py:
            return False, "未检测到本机 Python 环境，请先安装 Python 3.12 后重试。"
        args = [py, "-m", "pip", "install", "-U", target]
    if log_cb:
        log_cb(f"正在安装/升级引擎：{' '.join(args)}")
    code, output = run_command_stream(args, log_cb=log_cb, timeout=300)
    if code == 0:
        ver = get_f2_version() or "已安装"
        return True, f"引擎就绪（f2 {ver}）"
    return False, f"安装/升级失败（退出码 {code}）\n{output[-600:]}"


def download_douyin_url(
    url: str,
    cfg: AppConfig,
    log_cb: Optional[LogCallback] = None,
    progress_cb: Optional[ProgressCallback] = None,
) -> DownloadResult:
    """下载单个抖音无水印作品：优先免 Cookie 极速直下，失败自动回退 f2。"""
    t0 = time.monotonic()

    # 若用户未要求额外保存音频/封面（默认极简场景），优先走免 Cookie 极速通道
    if not (cfg.music or cfg.cover):
        fast = _download_via_mobile_share(url, cfg, log_cb=log_cb, progress_cb=progress_cb)
        if fast.success:
            return fast
        if log_cb:
            log_cb("免 Cookie 通道未完成，自动切换至 f2 兜底引擎…")

    if not is_f2_installed():
        return DownloadResult(
            success=False,
            url=url,
            message="免 Cookie 通道未成功，且尚未安装 f2 兜底引擎（设置 → 立即安装）。",
            elapsed_sec=time.monotonic() - t0,
        )

    base_cmd = _resolve_f2_cmd()
    if not base_cmd:
        return DownloadResult(
            success=False,
            url=url,
            message="未找到可用的 f2 或 Python 环境，请在「设置」中检查。",
            elapsed_sec=time.monotonic() - t0,
        )

    save_dir = Path(cfg.download_dir)
    save_dir.mkdir(parents=True, exist_ok=True)
    yaml_path = write_f2_config(cfg, target_url=url)
    before = _snapshot_files(save_dir)

    cmd = [*base_cmd, "dy", "-c", str(yaml_path), "-u", url, "-M", "one", "-p", str(save_dir)]
    if log_cb:
        log_cb(f"调用 f2 解析并下载：{url}")

    code, raw_log = run_command_stream(cmd, log_cb=log_cb, timeout=max(90, cfg.timeout * 6))
    after = _snapshot_files(save_dir)
    new_files = _find_new_files(before, after)
    elapsed = time.monotonic() - t0

    if new_files:
        return DownloadResult(
            success=True,
            url=url,
            files=new_files,
            message=f"已完成，保存 {len(new_files)} 个文件（{elapsed:.1f}s）",
            raw_log=raw_log,
            elapsed_sec=elapsed,
        )

    low = raw_log.lower()
    if "403" in low or "cookie" in low:
        hint = "该作品触发风控（403），如需下载请在「设置」填入 Cookie 后重试。"
    elif code == 0:
        hint = "f2 已执行完成，但未检测到新文件（可能已存在同名文件，或需要有效 Cookie）。"
    else:
        hint = f"下载失败（退出码 {code}），请打开设置日志查看详情。"

    return DownloadResult(
        success=False,
        url=url,
        files=[],
        message=hint,
        raw_log=raw_log,
        elapsed_sec=elapsed,
    )
