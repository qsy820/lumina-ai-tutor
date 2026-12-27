# -*- coding: utf-8 -*-
"""系统托盘图标与可自定义 Win32 全局热键管理。"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Dict, List, Optional, Tuple

from PyQt5.QtCore import QAbstractNativeEventFilter, QObject, pyqtSignal
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import QAction, QMenu, QSystemTrayIcon

from src.config import DEFAULT_HOTKEYS
from src.ui.icons import create_app_icon

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312

SPECIAL_VK: Dict[str, int] = {
    "SPACE": 0x20,
    "RETURN": 0x0D,
    "ENTER": 0x0D,
    "TAB": 0x09,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "BACKSPACE": 0x08,
    "UP": 0x26,
    "DOWN": 0x28,
    "LEFT": 0x25,
    "RIGHT": 0x27,
    "DELETE": 0x2E,
    "INSERT": 0x2D,
    "HOME": 0x24,
    "END": 0x23,
    "PGUP": 0x21,
    "PGDN": 0x22,
}
for _i in range(1, 13):
    SPECIAL_VK[f"F{_i}"] = 0x6F + _i

ACTION_ORDER = [
    ("toggle", 1),
    ("screenshot", 2),
    ("long_screenshot", 3),
    ("record", 4),
    ("explain_selection", 5),
]


def parse_hotkey_string(combo: str) -> Optional[Tuple[int, int]]:
    """将 'Alt+Space' / 'Ctrl+Shift+A' 等快捷键字符串解析为 (win32_mods, vk_code)。"""
    raw = (combo or "").strip()
    if not raw:
        return None
    parts = [p.strip().upper() for p in raw.split("+") if p.strip()]
    if not parts:
        return None
    mods = 0
    key_token = ""
    for p in parts:
        if p in ("ALT", "OPTION"):
            mods |= MOD_ALT
        elif p in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif p == "SHIFT":
            mods |= MOD_SHIFT
        elif p in ("WIN", "META", "SUPER", "CMD"):
            mods |= MOD_WIN
        else:
            key_token = p
    if not key_token or mods == 0:
        return None
    if key_token in SPECIAL_VK:
        return mods, SPECIAL_VK[key_token]
    if len(key_token) == 1 and ("A" <= key_token <= "Z" or "0" <= key_token <= "9"):
        return mods, ord(key_token)
    return None


def create_lumina_icon(size: int = 64) -> QIcon:
    return create_app_icon(size)


class GlobalHotkeyFilter(QAbstractNativeEventFilter, QObject):
    """支持运行时热更新的原生 Win32 全局热键监听器。"""

    hotkey_triggered = pyqtSignal(str)

    def __init__(self, parent=None):
        QAbstractNativeEventFilter.__init__(self)
        QObject.__init__(self, parent)
        self._registered_ids: List[int] = []
        self._id_to_action: Dict[int, str] = {}

    def register_hotkeys(self, hotkey_map: Optional[Dict[str, str]] = None) -> List[str]:
        self.unregister_all()
        mapping = dict(DEFAULT_HOTKEYS)
        if isinstance(hotkey_map, dict):
            mapping.update(hotkey_map)

        failed: List[str] = []
        user32 = ctypes.windll.user32
        for action, hk_id in ACTION_ORDER:
            combo = mapping.get(action, "")
            parsed = parse_hotkey_string(combo)
            if not parsed:
                failed.append(combo or action)
                continue
            mods, vk = parsed
            ok = user32.RegisterHotKey(None, hk_id, mods | MOD_NOREPEAT, vk)
            if ok:
                self._registered_ids.append(hk_id)
                self._id_to_action[hk_id] = action
            else:
                failed.append(combo)
        return failed

    def register_all(self) -> List[str]:
        return self.register_hotkeys(DEFAULT_HOTKEYS)

    def unregister_all(self) -> None:
        user32 = ctypes.windll.user32
        for hk_id in self._registered_ids:
            try:
                user32.UnregisterHotKey(None, hk_id)
            except Exception:
                pass
        self._registered_ids.clear()
        self._id_to_action.clear()

    def nativeEventFilter(self, eventType, message):
        if eventType == b"windows_generic_MSG" or eventType == "windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                action = self._id_to_action.get(int(msg.wParam))
                if action:
                    self.hotkey_triggered.emit(action)
                    return True, 0
        return False, 0


def build_tray_icon(
    window,
    on_quit,
    on_open_settings=None,
    hotkey_map: Optional[Dict[str, str]] = None,
) -> Tuple[QSystemTrayIcon, Dict[str, QAction]]:
    hk = dict(DEFAULT_HOTKEYS)
    if hotkey_map:
        hk.update(hotkey_map)

    tray = QSystemTrayIcon(create_lumina_icon(), window)
    tray.setToolTip("灵光浮窗 · Antigravity 答疑助手")

    menu = QMenu()
    act_toggle = QAction(f"显示 / 聚焦悬浮窗  ({hk['toggle']})", menu)
    act_toggle.triggered.connect(window.toggle_visibility)

    act_shot = QAction(f"快速截图答疑  ({hk['screenshot']})", menu)
    act_shot.triggered.connect(window.start_screenshot)

    act_long = QAction(f"长截屏答疑  ({hk['long_screenshot']})", menu)
    act_long.triggered.connect(window.start_long_screenshot)

    act_rec = QAction(f"录屏答疑  ({hk['record']})", menu)
    act_rec.triggered.connect(window.start_recording)

    act_sel = QAction(f"划词秒答  ({hk['explain_selection']})", menu)
    act_sel.triggered.connect(window.explain_selection)

    act_settings = QAction("偏好设置…", menu)
    if on_open_settings:
        act_settings.triggered.connect(on_open_settings)

    act_theme = QAction("切换深色 / 浅色外观", menu)
    act_theme.triggered.connect(window.toggle_theme)

    act_reset = QAction("重置对话", menu)
    act_reset.triggered.connect(window.reset_conversation)

    act_quit = QAction("退出灵光浮窗", menu)
    act_quit.triggered.connect(on_quit)

    for a in (act_toggle, act_shot, act_long, act_rec, act_sel):
        menu.addAction(a)
    menu.addSeparator()
    menu.addAction(act_settings)
    menu.addAction(act_theme)
    menu.addAction(act_reset)
    menu.addSeparator()
    menu.addAction(act_quit)

    tray.setContextMenu(menu)
    tray.activated.connect(
        lambda reason: window.toggle_visibility()
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick)
        else None
    )
    tray.show()

    actions = {
        "toggle": act_toggle,
        "screenshot": act_shot,
        "long_screenshot": act_long,
        "record": act_rec,
        "explain_selection": act_sel,
    }
    return tray, actions


def update_tray_hotkey_labels(actions: Dict[str, QAction], hotkey_map: Dict[str, str]) -> None:
    labels = {
        "toggle": "显示 / 聚焦悬浮窗",
        "screenshot": "快速截图答疑",
        "long_screenshot": "长截屏答疑",
        "record": "录屏答疑",
        "explain_selection": "划词秒答",
    }
    for key, text in labels.items():
        act = actions.get(key)
        if act:
            act.setText(f"{text}  ({hotkey_map.get(key, DEFAULT_HOTKEYS[key])})")
