# -*- coding: utf-8 -*-
"""灵光浮窗（Lumina AI Tutor）启动入口。"""

from __future__ import annotations

import ctypes
import sys
import threading

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QMessageBox

from src.agy_engine import AgyEngine
from src.config import APP_NAME, CAPTURES_DIR, load_settings
from src.history_store import HistoryStore
from src.ui.floating_window import LuminaFloatingWindow
from src.ui.tray import (
    GlobalHotkeyFilter,
    build_tray_icon,
    create_lumina_icon,
    update_tray_hotkey_labels,
)

ERROR_ALREADY_EXISTS = 183
MUTEX_NAME = "Global\\LuminaAITutor_SingleInstance_v1"


def _acquire_single_instance_mutex():
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        return None, True
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None, False
    return handle, True


def main() -> int:
    # 启用 Windows High-DPI 感知，避免 2560×1600 截图坐标错位
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)

    mutex_handle, is_primary = _acquire_single_instance_mutex()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(create_lumina_icon())

    if not is_primary:
        QMessageBox.information(
            None,
            APP_NAME,
            "「灵光浮窗」已在后台运行，按 Alt+Space 即可唤回悬浮窗，或在右下角系统托盘中打开。",
        )
        return 0

    settings = load_settings()
    engine = AgyEngine(
        model_slug=settings["model"],
        use_shared_server=bool(settings.get("use_shared_server", True)),
    )

    hotkey_filter = GlobalHotkeyFilter()
    tray_actions = {}

    def _apply_hotkeys(new_map):
        failed = hotkey_filter.register_hotkeys(new_map)
        if tray_actions:
            update_tray_hotkey_labels(tray_actions, new_map)
        return failed

    window = LuminaFloatingWindow(
        settings=settings,
        engine=engine,
        on_hotkeys_changed=_apply_hotkeys,
    )

    failed_keys = hotkey_filter.register_hotkeys(settings.get("hotkeys"))
    app.installNativeEventFilter(hotkey_filter)

    def _on_hotkey(action: str) -> None:
        if action == "toggle":
            window.toggle_visibility()
        elif action == "screenshot":
            window.start_screenshot()
        elif action == "long_screenshot":
            window.start_long_screenshot()
        elif action == "record":
            window.start_recording()
        elif action == "explain_selection":
            window.explain_selection()

    hotkey_filter.hotkey_triggered.connect(_on_hotkey)

    def _on_quit() -> None:
        hotkey_filter.unregister_all()
        engine.shutdown()
        tray.hide()
        app.quit()

    tray, tray_actions = build_tray_icon(
        window,
        _on_quit,
        on_open_settings=window.open_settings_dialog,
        hotkey_map=settings.get("hotkeys"),
    )

    if failed_keys:
        tray.showMessage(
            APP_NAME,
            f"部分快捷键已被其他软件占用：{', '.join(failed_keys)}，可在「偏好设置」中调整。",
            tray.Information,
            3500,
        )

    # 显示悬浮窗并立即后台预热官方 agy 引擎，同时静默清理过期未收藏临时采集文件
    window.show()
    window.raise_()
    window.activateWindow()
    engine.start_warm()
    threading.Thread(
        target=lambda: HistoryStore().prune_stale_captures(CAPTURES_DIR, max_age_days=14),
        daemon=True,
    ).start()

    exit_code = app.exec_()
    hotkey_filter.unregister_all()
    engine.shutdown()
    if mutex_handle:
        ctypes.windll.kernel32.CloseHandle(mutex_handle)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
