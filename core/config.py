# -*- coding: utf-8 -*-
"""应用配置持久化与默认路径管理。"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List


def _resolve_data_dir() -> Path:
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent / "data"
        try:
            base.mkdir(parents=True, exist_ok=True)
            probe = base / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return base
        except Exception:
            local = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "DouyinDownloader" / "data"
            local.mkdir(parents=True, exist_ok=True)
            return local
    return Path(__file__).resolve().parent.parent / "data"


APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
DATA_DIR = _resolve_data_dir()
CONFIG_PATH = DATA_DIR / "config.json"
HISTORY_PATH = DATA_DIR / "history.json"
F2_CONFIG_PATH = DATA_DIR / "f2_douyin.yaml"


def _default_download_dir() -> str:
    downloads = Path.home() / "Downloads" / "Douyin"
    return str(downloads)


@dataclass
class AppConfig:
    download_dir: str = field(default_factory=_default_download_dir)
    cookie: str = ""
    watch_clipboard: bool = True
    auto_download_on_paste: bool = False
    naming: str = "{create}_{desc}"
    folderize: bool = False
    music: bool = False
    cover: bool = False
    desc: bool = False
    max_retries: int = 3
    timeout: int = 20

    @classmethod
    def load(cls) -> "AppConfig":
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if not CONFIG_PATH.exists():
            cfg = cls()
            cfg.save()
            return cfg
        try:
            raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            valid_keys = {k for k in asdict(cls()).keys()}
            filtered = {k: v for k, v in raw.items() if k in valid_keys}
            return cls(**filtered)
        except Exception:
            return cls()

    def save(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


def _yaml_escape_single(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def write_f2_config(cfg: AppConfig, target_url: str | None = None) -> Path:
    """生成 f2 专用 YAML 配置，与外壳配置彻底解耦。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    save_dir = Path(cfg.download_dir)
    save_dir.mkdir(parents=True, exist_ok=True)

    lines: List[str] = [
        "douyin:",
        f"  cookie: {_yaml_escape_single(cfg.cookie.strip())}",
        "  headers:",
        "    User-Agent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'",
        "    Referer: 'https://www.douyin.com/'",
        "  mode: 'one'",
        f"  path: {_yaml_escape_single(str(save_dir))}",
        "  folderize: " + ("true" if cfg.folderize else "false"),
        f"  naming: {_yaml_escape_single(cfg.naming)}",
        "  music: " + ("true" if cfg.music else "false"),
        "  cover: " + ("true" if cfg.cover else "false"),
        "  desc: " + ("true" if cfg.desc else "false"),
        "  lyric: false",
        "  max_counts: 1",
        "  max_connections: 4",
        "  max_tasks: 4",
        f"  max_retries: {int(cfg.max_retries)}",
        f"  timeout: {int(cfg.timeout)}",
    ]
    if target_url:
        lines.append(f"  url: {_yaml_escape_single(target_url)}")

    F2_CONFIG_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return F2_CONFIG_PATH


def load_history(limit: int = 50) -> list[dict]:
    if not HISTORY_PATH.exists():
        return []
    try:
        items = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        if isinstance(items, list):
            return items[:limit]
    except Exception:
        pass
    return []


def save_history(items: list[dict], limit: int = 50) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    HISTORY_PATH.write_text(
        json.dumps(items[:limit], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
