# -*- coding: utf-8 -*-
"""Lumina AI Tutor — 全局路径、模型预设与用户配置管理。"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List

APP_NAME = "灵光浮窗"
APP_SUBTITLE = "Lumina AI Tutor"
AGENT_NAME = "study-tutor"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CAPTURES_DIR = PROJECT_ROOT / "captures"
ASSETS_DIR = PROJECT_ROOT / "assets"
VENDOR_DIR = ASSETS_DIR / "vendor"
SETTINGS_FILE = PROJECT_ROOT / "user_settings.json"

CAPTURES_DIR.mkdir(parents=True, exist_ok=True)
VENDOR_DIR.mkdir(parents=True, exist_ok=True)


def _find_binary(cmd: str, fallbacks: List[str]) -> str:
    found = shutil.which(cmd)
    if found:
        return found
    for fb in fallbacks:
        expanded = os.path.expandvars(fb)
        if os.path.isfile(expanded):
            return expanded
    return cmd


AGY_BIN = _find_binary(
    "agy",
    [
        r"%LOCALAPPDATA%\agy\bin\agy.exe",
        r"%USERPROFILE%\AppData\Local\agy\bin\agy.exe",
    ],
)

FFMPEG_BIN = _find_binary(
    "ffmpeg",
    [
        r"%USERPROFILE%\.dsh\tools\ffmpeg\bin\ffmpeg.exe",
        r"C:\ffmpeg\bin\ffmpeg.exe",
    ],
)

MODEL_PRESETS: List[Dict[str, str]] = [
    {
        "slug": "gemini-helium-low",
        "short": "极速",
        "badge": "极速",
        "label": "Gemini Helium (Low)",
        "desc": "新一代高能效模型，秒级响应更省额度",
    },
    {
        "slug": "gemini-helium-medium",
        "short": "均衡",
        "badge": "均衡",
        "label": "Gemini Helium (Medium)",
        "desc": "速度与解析细节平衡，高性价比",
    },
    {
        "slug": "gemini-4-carbon-medium",
        "short": "深度",
        "badge": "深度",
        "label": "Gemini Carbon (Medium)",
        "desc": "数理压轴题与复杂代码精讲",
    },
    {
        "slug": "gemini-4-neon-medium",
        "short": "旗舰",
        "badge": "旗舰",
        "label": "Gemini Neon (Medium)",
        "desc": "高难度综合推理与深度辅导",
    },
]

DEFAULT_MODEL_SLUG = MODEL_PRESETS[0]["slug"]

QUICK_FOLLOWUPS: List[Dict[str, str]] = [
    {"label": "换个例子", "prompt": "能换一个更贴近日常生活的通俗例子再讲一遍吗？"},
    {"label": "讲细一点", "prompt": "请把中间最容易卡壳的那一步再拆细讲清楚。"},
    {"label": "出一道练习题", "prompt": "请出一道同类型但稍有变化的练习题，先别给答案，等我回答后帮我批改。"},
    {"label": "总结笔记", "prompt": "把刚才的核心知识点总结成 3 条方便考前复习的简短笔记。"},
]

DEFAULT_SETTINGS: Dict[str, Any] = {
    "theme": "dark",
    "model": DEFAULT_MODEL_SLUG,
    "auto_ask_on_capture": True,
    "always_on_top": True,
    "window_x": None,
    "window_y": None,
    "window_width": 640,
    "drawer_height": 450,
}


def get_model_preset(slug: str) -> Dict[str, str]:
    for preset in MODEL_PRESETS:
        if preset["slug"] == slug:
            return preset
    return MODEL_PRESETS[0]


def load_settings() -> Dict[str, Any]:
    data = dict(DEFAULT_SETTINGS)
    if SETTINGS_FILE.is_file():
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                data.update(raw)
        except Exception:
            pass
    # 迁移旧版默认模型 slug 到新一代 Helium
    legacy_map = {
        "gemini-4-hydrogen-low": "gemini-helium-low",
        "gemini-4-hydrogen-medium": "gemini-helium-medium",
    }
    if data.get("model") in legacy_map:
        data["model"] = legacy_map[data["model"]]
    # 确保模型 slug 有效
    valid_slugs = {m["slug"] for m in MODEL_PRESETS}
    if data.get("model") not in valid_slugs:
        data["model"] = DEFAULT_MODEL_SLUG
    if data.get("theme") not in ("dark", "light"):
        data["theme"] = "dark"
    return data


def save_settings(settings: Dict[str, Any]) -> None:
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
