# -*- coding: utf-8 -*-
"""灵光浮窗（Lumina AI Tutor）启动入口。"""

from __future__ import annotations

import ctypes
import sys

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QMessageBox

from src.agy_engine import AgyEngine
from src.config import APP_NAME, load_settings
from src.ui.floating_window import LuminaFloatingWindow
from src.ui.tray import GlobalHotkeyFilter, build_tray_icon, create_lumina_icon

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
    engine = AgyEngine(model_slug=settings["model"])
    window = LuminaFloatingWindow(settings=settings, engine=engine)

    # 系统托盘与全局热键
    hotkey_filter = GlobalHotkeyFilter()
    failed_keys = hotkey_filter.register_all()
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

    hotkey_filter.hotkey_triggered.connect(_on_hotkey)

    def _on_quit() -> None:
        hotkey_filter.unregister_all()
        engine.shutdown()
        tray.hide()
        app.quit()

    tray = build_tray_icon(window, _on_quit)

    if failed_keys:
        tray.showMessage(
            APP_NAME,
            f"部分快捷键已被其他软件占用：{', '.join(failed_keys)}，你仍可点击悬浮窗按钮使用。",
            tray.Information,
            3500,
        )

    # 显示悬浮窗并立即后台预热官方 agy 引擎
    window.show()
    window.raise_()
    window.activateWindow()
    engine.start_warm()

    exit_code = app.exec_()
    hotkey_filter.unregister_all()
    engine.shutdown()
    if mutex_handle:
        ctypes.windll.kernel32.CloseHandle(mutex_handle)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
