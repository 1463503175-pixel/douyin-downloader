# -*- coding: utf-8 -*-
"""从抖音分享口令或任意文本中提取规范化链接。"""

from __future__ import annotations

import re
from typing import List

# 匹配抖音常见分享域名（短链与长链）
_DOUYIN_URL_RE = re.compile(
    r"https?://(?:v\.douyin\.com|www\.douyin\.com|www\.iesdouyin\.com|vm\.tiktok\.com|vt\.tiktok\.com|www\.tiktok\.com)/[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]+",
    re.IGNORECASE,
)

# 去除中文标点或尾随括号等粘贴噪声
_TRAILING_PUNCT = ".,;:!?)]}，。；：！？）》】」』'\"`"


def extract_douyin_urls(text: str) -> List[str]:
    """从分享口令文本中提取去重后的抖音/TikTok 链接列表。"""
    if not text:
        return []
    seen = set()
    urls: List[str] = []
    for match in _DOUYIN_URL_RE.finditer(text):
        url = match.group(0).rstrip(_TRAILING_PUNCT)
        if url and url not in seen:
            seen.add(url)
            urls.append(url)
    return urls


def extract_first_douyin_url(text: str) -> str | None:
    """返回文本中的第一个抖音链接，没有则返回 None。"""
    urls = extract_douyin_urls(text)
    return urls[0] if urls else None


def is_douyin_share_text(text: str) -> bool:
    """快速判断一段文本是否包含可处理的抖音链接。"""
    return bool(extract_first_douyin_url(text))
