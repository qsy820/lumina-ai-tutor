# -*- coding: utf-8 -*-
"""FFmpeg gdigrab 屏幕区域录制控制器与灵动岛录制胶囊。"""

from __future__ import annotations

import collections
import os
import subprocess
import threading
import time
from typing import Optional, Tuple

from PyQt5.QtCore import QObject, QRect, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPen
from PyQt5.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QWidget

from src.capture.win_utils import (
    exclude_window_from_capture,
    extract_video_thumbnail,
    set_window_click_through,
)
from src.config import CAPTURES_DIR, FFMPEG_BIN

MAX_RECORD_SECONDS = 120


def build_ffmpeg_record_cmd(
    phys_x: int, phys_y: int, phys_w: int, phys_h: int, out_mp4: str, fps: int = 15
) -> list[str]:
    """构建 FFmpeg gdigrab 命令，确保宽高为偶数（H.264 yuv420p 要求）。"""
    even_w = max(2, int(phys_w) & ~1)
    even_h = max(2, int(phys_h) & ~1)
    return [
        FFMPEG_BIN,
        "-y",
        "-f", "gdigrab",
        "-framerate", str(fps),
        "-draw_mouse", "1",
        "-offset_x", str(int(phys_x)),
        "-offset_y", str(int(phys_y)),
        "-video_size", f"{even_w}x{even_h}",
        "-i", "desktop",
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "26",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(out_mp4),
    ]


class _RecordBorderOverlay(QWidget):
    def __init__(self, logical_rect: QRect):
        super().__init__(None)
        self.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        pad = 3
        self.setGeometry(logical_rect.adjusted(-pad, -pad, pad, pad))
        self.show()
        hwnd = int(self.winId())
        set_window_click_through(hwnd, True)
        exclude_window_from_capture(hwnd)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(220, 92, 104, 210), 1.8, Qt.DashLine)
        p.setPen(pen)
        p.drawRoundedRect(self.rect().adjusted(2, 2, -2, -2), 5, 5)


class _RecordingHud(QWidget):
    stop_requested = pyqtSignal(bool)  # True=auto_ask, False=attach
    cancel_requested = pyqtSignal()

    def __init__(self, anchor_rect: QRect):
        super().__init__(None)
        self.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._blink = True

        pill = QWidget(self)
        pill.setObjectName("RecPill")
        pill.setStyleSheet("""
            QWidget#RecPill {
                background-color: rgba(24, 24, 27, 244);
                border: 1px solid rgba(255, 255, 255, 32);
                border-radius: 10px;
                font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
            }
            QLabel { color: #F4F4F5; font-size: 12px; background: transparent; border: none; }
            QPushButton {
                background: rgba(255,255,255,16);
                color: #D4D4D8;
                border: none;
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 11.5px;
                font-weight: 500;
            }
            QPushButton:hover { background: rgba(255,255,255,28); color: #FFFFFF; }
            QPushButton#StopAsk {
                background: #F4F4F5;
                color: #18181B;
                font-weight: 600;
                padding: 4px 12px;
            }
            QPushButton#StopAsk:hover { background: #FFFFFF; }
        """)
        layout = QHBoxLayout(pill)
        layout.setContentsMargins(12, 6, 6, 6)
        layout.setSpacing(7)

        self._dot_lbl = QLabel("●")
        self._dot_lbl.setStyleSheet("color:#DC5C68; font-size:11px;")
        self._time_lbl = QLabel("00:00")
        self._time_lbl.setStyleSheet("font-family: 'Consolas', monospace; font-weight:600; color:#F4F4F5;")

        stop_ask = QPushButton("停止并提问")
        stop_ask.setObjectName("StopAsk")
        stop_ask.setCursor(Qt.PointingHandCursor)
        stop_ask.clicked.connect(lambda: self.stop_requested.emit(True))

        stop_attach = QPushButton("添入")
        stop_attach.setCursor(Qt.PointingHandCursor)
        stop_attach.clicked.connect(lambda: self.stop_requested.emit(False))

        cancel_btn = QPushButton("取消")
        cancel_btn.setCursor(Qt.PointingHandCursor)
        cancel_btn.clicked.connect(self.cancel_requested.emit)

        for w in (self._dot_lbl, self._time_lbl, stop_ask, stop_attach, cancel_btn):
            layout.addWidget(w)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(pill)
        self.adjustSize()

        screen = QApplication.screenAt(anchor_rect.center()) or QApplication.primaryScreen()
        sg = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)
        x = max(sg.left() + 12, min(sg.right() - self.width() - 12, sg.center().x() - self.width() // 2))
        y = sg.top() + 18
        self.move(x, y)
        self.show()
        exclude_window_from_capture(int(self.winId()))

    def update_timer(self, seconds: int) -> None:
        self._blink = not self._blink
        self._dot_lbl.setStyleSheet(
            f"color:{'#DC5C68' if self._blink else 'rgba(220,92,104,90)'}; font-size:11px;"
        )
        mm, ss = divmod(max(0, seconds), 60)
        self._time_lbl.setText(f"{mm:02d}:{ss:02d}")


class ScreenRecorderController(QObject):
    """管理 FFmpeg 区域录屏生命周期（支持 headless 测试与 UI 模式）。"""

    # (mp4_path, thumb_path, duration_sec, auto_ask)
    finished = pyqtSignal(str, str, float, bool)
    failed = pyqtSignal(str)
    cancelled = pyqtSignal()

    def __init__(
        self,
        logical_rect: QRect,
        phys_rect: Tuple[int, int, int, int],
        show_hud: bool = True,
        parent: Optional[QObject] = None,
    ):
        super().__init__(parent)
        self.logical_rect = logical_rect
        self.phys_rect = phys_rect
        self.show_hud = show_hud
        self._proc: Optional[subprocess.Popen] = None
        self._out_mp4: str = ""
        self._stderr_buf: collections.deque[str] = collections.deque(maxlen=25)
        self._start_ts = 0.0
        self._border: Optional[_RecordBorderOverlay] = None
        self._hud: Optional[_RecordingHud] = None
        self._stopping = False
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_tick)

    def start(self) -> bool:
        ts = time.strftime("%Y%m%d_%H%M%S")
        self._out_mp4 = str(CAPTURES_DIR / f"rec_{ts}_{int(time.time() * 1000) % 1000:03d}.mp4")
        cmd = build_ffmpeg_record_cmd(*self.phys_rect, self._out_mp4)
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                creationflags=creationflags,
            )
        except Exception as exc:
            self.failed.emit(f"无法启动录屏引擎 FFmpeg：{exc}")
            return False

        threading.Thread(target=self._drain_stderr, args=(self._proc,), daemon=True).start()
        self._start_ts = time.time()

        if self.show_hud:
            self._border = _RecordBorderOverlay(self.logical_rect)
            self._hud = _RecordingHud(self.logical_rect)
            self._hud.stop_requested.connect(self.stop)
            self._hud.cancel_requested.connect(self.cancel)
        self._timer.start(1000)
        return True

    def _drain_stderr(self, proc: subprocess.Popen) -> None:
        if not proc.stderr:
            return
        try:
            for raw in proc.stderr:
                line = raw.decode("utf-8", errors="ignore").strip()
                if line:
                    self._stderr_buf.append(line)
        except Exception:
            pass

    def _on_tick(self) -> None:
        elapsed = int(time.time() - self._start_ts)
        if self._hud:
            self._hud.update_timer(elapsed)
        if elapsed >= MAX_RECORD_SECONDS:
            self.stop(auto_ask=True)

    def _cleanup_ui(self) -> None:
        self._timer.stop()
        if self._border:
            self._border.close()
            self._border = None
        if self._hud:
            self._hud.close()
            self._hud = None

    def stop(self, auto_ask: bool = True, sync: bool = False) -> Optional[Tuple[str, str, float]]:
        if self._stopping:
            return None
        self._stopping = True
        self._cleanup_ui()

        def _finalize():
            proc = self._proc
            self._proc = None
            if proc is not None and proc.poll() is None:
                try:
                    if proc.stdin:
                        proc.stdin.write(b"q\n")
                        proc.stdin.flush()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2.0)
                    except Exception:
                        proc.kill()

            mp4_path = self._out_mp4
            if not mp4_path or not os.path.isfile(mp4_path) or os.path.getsize(mp4_path) < 1024:
                err = " ".join(self._stderr_buf)[-220:] or "未生成有效视频文件"
                self.failed.emit(f"录屏失败：{err}")
                return None
            thumb_path = mp4_path[:-4] + "_thumb.png"
            thumb, duration = extract_video_thumbnail(mp4_path, thumb_path)
            if duration <= 0:
                duration = round(max(0.1, time.time() - self._start_ts), 1)
            self.finished.emit(mp4_path, thumb, duration, auto_ask)
            return mp4_path, thumb, duration

        if sync:
            return _finalize()
        threading.Thread(target=_finalize, daemon=True).start()
        return None

    def cancel(self) -> None:
        if self._stopping:
            return
        self._stopping = True
        self._cleanup_ui()
        proc = self._proc
        self._proc = None
        mp4_path = self._out_mp4

        def _kill_and_remove():
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=2.0)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            if mp4_path and os.path.isfile(mp4_path):
                try:
                    os.remove(mp4_path)
                except Exception:
                    pass
            self.cancelled.emit()

        threading.Thread(target=_kill_and_remove, daemon=True).start()
