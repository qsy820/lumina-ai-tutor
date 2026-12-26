# -*- coding: utf-8 -*-
"""系统托盘图标与 Win32 全局热键注册。"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Dict, List

from PyQt5.QtCore import QAbstractNativeEventFilter, QObject, pyqtSignal
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import QAction, QMenu, QSystemTrayIcon

from src.ui.icons import create_app_icon

MOD_ALT = 0x0001
WM_HOTKEY = 0x0312

VK_SPACE = 0x20
VK_A = 0x41
VK_L = 0x4C
VK_R = 0x52

HOTKEY_DEFS = [
    (1, MOD_ALT, VK_SPACE, "toggle", "Alt+Space"),
    (2, MOD_ALT, VK_A, "screenshot", "Alt+A"),
    (3, MOD_ALT, VK_L, "long_screenshot", "Alt+L"),
    (4, MOD_ALT, VK_R, "record", "Alt+R"),
]


def create_lumina_icon(size: int = 64) -> QIcon:
    return create_app_icon(size)


class GlobalHotkeyFilter(QAbstractNativeEventFilter, QObject):
    """注册原生 Win32 全局热键并向主窗发射信号。"""

    hotkey_triggered = pyqtSignal(str)

    def __init__(self, parent=None):
        QAbstractNativeEventFilter.__init__(self)
        QObject.__init__(self, parent)
        self._registered_ids: List[int] = []
        self._id_to_action: Dict[int, str] = {}

    def register_all(self) -> List[str]:
        failed: List[str] = []
        user32 = ctypes.windll.user32
        for hk_id, mods, vk, action, label in HOTKEY_DEFS:
            ok = user32.RegisterHotKey(None, hk_id, mods | 0x4000, vk)
            if ok:
                self._registered_ids.append(hk_id)
                self._id_to_action[hk_id] = action
            else:
                failed.append(label)
        return failed

    def unregister_all(self) -> None:
        user32 = ctypes.windll.user32
        for hk_id in self._registered_ids:
            try:
                user32.UnregisterHotKey(None, hk_id)
            except Exception:
                pass
        self._registered_ids.clear()

    def nativeEventFilter(self, eventType, message):
        if eventType == b"windows_generic_MSG" or eventType == "windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                action = self._id_to_action.get(int(msg.wParam))
                if action:
                    self.hotkey_triggered.emit(action)
                    return True, 0
        return False, 0


def build_tray_icon(window, on_quit) -> QSystemTrayIcon:
    tray = QSystemTrayIcon(create_lumina_icon(), window)
    tray.setToolTip("灵光浮窗 · Antigravity 答疑助手")

    menu = QMenu()
    act_toggle = QAction("显示 / 聚焦悬浮窗  (Alt+Space)", menu)
    act_toggle.triggered.connect(window.toggle_visibility)

    act_shot = QAction("快速截图答疑  (Alt+A)", menu)
    act_shot.triggered.connect(window.start_screenshot)

    act_long = QAction("长截屏答疑  (Alt+L)", menu)
    act_long.triggered.connect(window.start_long_screenshot)

    act_rec = QAction("录屏答疑  (Alt+R)", menu)
    act_rec.triggered.connect(window.start_recording)

    act_theme = QAction("切换深色 / 浅色外观", menu)
    act_theme.triggered.connect(window.toggle_theme)

    act_reset = QAction("重置对话", menu)
    act_reset.triggered.connect(window.reset_conversation)

    act_quit = QAction("退出灵光浮窗", menu)
    act_quit.triggered.connect(on_quit)

    for a in (act_toggle, act_shot, act_long, act_rec):
        menu.addAction(a)
    menu.addSeparator()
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
    return tray
