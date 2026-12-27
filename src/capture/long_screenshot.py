# -*- coding: utf-8 -*-
"""滚动长截屏拼接引擎与悬浮控制栏（自动去重固定顶栏 + 自动/手动双模式滚屏）。"""

from __future__ import annotations

import time
from typing import Optional, Tuple

import cv2
import numpy as np
from PyQt5.QtCore import QObject, QRect, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPen
from PyQt5.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from src.capture.win_utils import (
    bgr_to_pil,
    compress_image_for_ai,
    exclude_window_from_capture,
    grab_physical_region,
    pil_to_bgr,
    send_scroll_wheel,
    set_window_click_through,
)
from src.config import CAPTURES_DIR


class LongScreenshotStitcher:
    """纯算法长截屏垂直拼接器（可独立单元测试）。"""

    def __init__(self, max_height: int = 14000, max_frames: int = 35):
        self.max_height = max_height
        self.max_frames = max_frames
        self.canvas: Optional[np.ndarray] = None
        self.prev_frame: Optional[np.ndarray] = None
        self.sticky_top: int = 0
        self._sticky_detected: bool = False
        self.frame_count: int = 0
        self.unchanged_count: int = 0

    @property
    def total_height(self) -> int:
        return int(self.canvas.shape[0]) if self.canvas is not None else 0

    @property
    def reached_limit(self) -> bool:
        return self.total_height >= self.max_height or self.frame_count >= self.max_frames

    def _detect_sticky_header(self, prev: np.ndarray, curr: np.ndarray) -> int:
        """检测顶部固定不动的导航栏高度，避免拼接时重复出现顶栏。"""
        h = min(prev.shape[0], curr.shape[0])
        max_scan = int(h * 0.28)
        diff = np.abs(prev[:max_scan].astype(np.int16) - curr[:max_scan].astype(np.int16))
        row_diff_ratio = np.mean(diff > 8, axis=(1, 2))
        sticky = 0
        for y in range(max_scan):
            if row_diff_ratio[y] < 0.015:
                sticky = y + 1
            else:
                break
        # 至少 20px 且下方内容确实有变化才视为固定顶栏
        body_diff = np.mean(np.abs(prev[max_scan:].astype(np.int16) - curr[max_scan:].astype(np.int16)))
        if sticky >= 20 and body_diff > 2.0:
            return sticky
        return 0

    def add_frame(self, frame_bgr: np.ndarray) -> Tuple[bool, str]:
        """追加一帧，返回 (是否成功新增内容, 状态说明)。"""
        if frame_bgr is None or frame_bgr.size == 0:
            return False, "empty"

        if self.canvas is None or self.prev_frame is None:
            self.canvas = frame_bgr.copy()
            self.prev_frame = frame_bgr.copy()
            self.frame_count = 1
            self.unchanged_count = 0
            return True, "first"

        if self.reached_limit:
            return False, "limit"

        prev = self.prev_frame
        curr = frame_bgr
        h, w = curr.shape[:2]
        if prev.shape[:2] != (h, w):
            curr = cv2.resize(curr, (prev.shape[1], prev.shape[0]))
            h, w = curr.shape[:2]

        # 快速判断整体几乎未变化（到达页面底部）
        mean_diff = float(np.mean(np.abs(prev.astype(np.int16) - curr.astype(np.int16))))
        if mean_diff < 1.2:
            self.unchanged_count += 1
            return False, "unchanged"

        # 第二帧起检测固定顶栏
        if not self._sticky_detected:
            self.sticky_top = self._detect_sticky_header(prev, curr)
            self._sticky_detected = True

        # 左右裁去滚动条干扰
        margin_x = min(14, max(0, w // 25))
        prev_gray = cv2.cvtColor(prev[:, margin_x:w - margin_x], cv2.COLOR_BGR2GRAY)
        curr_gray = cv2.cvtColor(curr[:, margin_x:w - margin_x], cv2.COLOR_BGR2GRAY)

        # 底部预留一点边距避开固定页脚，使用 Sobel 纹理能量自动挑选最富含文字/线条的候选匹配条
        foot_pad = min(20, max(4, int(h * 0.04)))
        avail_h = h - self.sticky_top - foot_pad
        strip_h = max(36, min(140, int(avail_h * 0.28)))
        if avail_h <= strip_h + 8:
            self.unchanged_count += 1
            return False, "too_short"

        min_y1 = max(self.sticky_top + 6, int(h * 0.40))
        max_y1 = h - foot_pad - strip_h
        if min_y1 > max_y1:
            candidates = [max_y1]
        else:
            # 从下向上采样，优先选择靠下且具备足够纹理（非大片留白）的条带，避免大步滚屏时被顶栏遮挡
            candidates = [int(round(y)) for y in np.linspace(max_y1, min_y1, 7)]

        best_y1 = max_y1
        best_score = -1.0
        for cand_y1 in candidates:
            strip = prev_gray[cand_y1:cand_y1 + strip_h, :]
            sobel_y = cv2.Sobel(strip, cv2.CV_32F, 0, 1, ksize=3)
            energy = float(np.mean(np.abs(sobel_y))) + float(np.std(strip)) * 0.5
            if energy >= 8.0:
                best_y1 = cand_y1
                break
            if energy > best_score:
                best_score = energy
                best_y1 = cand_y1

        strip_y1 = best_y1
        strip_y2 = strip_y1 + strip_h
        template = prev_gray[strip_y1:strip_y2, :]

        # 在 curr 的非固定顶栏区域内匹配 template
        search_region = curr_gray[self.sticky_top:strip_y2, :]
        if search_region.shape[0] <= template.shape[0]:
            self.unchanged_count += 1
            return False, "no_space"

        res = cv2.matchTemplate(search_region, template, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        matched_y = self.sticky_top + max_loc[1]
        scroll_delta = strip_y1 - matched_y

        if max_val >= 0.72 and scroll_delta > 4:
            curr_anchor = matched_y + strip_h
            # 精确裁去上一帧 strip 以下的尾部（可能是空白或固定页脚），再拼接 curr 的对应新像素
            prev_tail = h - strip_y2
            if prev_tail > 0 and self.canvas.shape[0] > prev_tail:
                self.canvas = self.canvas[:-prev_tail]
            new_slice = curr[curr_anchor:, :]
            if new_slice.shape[0] > 0:
                self.canvas = np.vstack([self.canvas, new_slice])
                self.prev_frame = curr.copy()
                self.frame_count += 1
                self.unchanged_count = 0
                return True, f"appended:{scroll_delta}"

        # 若未匹配到可靠重叠但整体明显滚动，兜底记录避免死循环
        self.unchanged_count += 1
        return False, f"no_match:{max_val:.2f}"


class _LongBorderOverlay(QWidget):
    """围绕滚动区域的翠绿发光边框（鼠标穿透 + 排除出截屏）。"""

    def __init__(self, logical_rect: QRect):
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        pad = 4
        self.setGeometry(logical_rect.adjusted(-pad, -pad, pad, pad))
        self.show()
        hwnd = int(self.winId())
        set_window_click_through(hwnd, True)
        exclude_window_from_capture(hwnd)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(78, 168, 126, 210), 1.8, Qt.DashLine)
        p.setPen(pen)
        p.drawRoundedRect(self.rect().adjusted(2, 2, -2, -2), 5, 5)


class _LongCaptureHud(QWidget):
    """悬浮控制胶囊（排除出截屏）。"""

    toggle_auto = pyqtSignal()
    finish_requested = pyqtSignal(bool)  # True=auto_ask, False=attach
    cancel_requested = pyqtSignal()

    def __init__(self, anchor_rect: QRect):
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._container = QWidget(self)
        self._container.setStyleSheet("""
            QWidget#HudPill {
                background-color: rgba(24, 24, 27, 244);
                border: 1px solid rgba(255, 255, 255, 32);
                border-radius: 10px;
                font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
            }
            QLabel {
                color: #F4F4F5;
                font-size: 12px;
                background: transparent;
                border: none;
            }
            QPushButton {
                background: rgba(255, 255, 255, 16);
                color: #D4D4D8;
                border: none;
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 11.5px;
                font-weight: 500;
            }
            QPushButton:hover { background: rgba(255, 255, 255, 28); color: #FFFFFF; }
            QPushButton#AskBtn {
                background: #F4F4F5;
                color: #18181B;
                font-weight: 600;
                padding: 4px 12px;
            }
            QPushButton#AskBtn:hover { background: #FFFFFF; }
            QPushButton#CancelBtn:hover { background: rgba(220,92,104,180); color: #FFF; }
        """)
        self._container.setObjectName("HudPill")

        layout = QHBoxLayout(self._container)
        layout.setContentsMargins(12, 6, 6, 6)
        layout.setSpacing(7)

        self._status_lbl = QLabel("● 自动滚屏中")
        self._status_lbl.setStyleSheet("color:#4EA87E; font-weight:600;")
        self._stat_lbl = QLabel("1 帧")
        self._stat_lbl.setStyleSheet("color:#8E8E98; font-family:'Consolas',monospace; font-size:11.5px;")

        self._mode_btn = QPushButton("切到手动")
        self._mode_btn.setCursor(Qt.PointingHandCursor)
        self._mode_btn.clicked.connect(self.toggle_auto.emit)

        ask_btn = QPushButton("完成并提问")
        ask_btn.setObjectName("AskBtn")
        ask_btn.setCursor(Qt.PointingHandCursor)
        ask_btn.clicked.connect(lambda: self.finish_requested.emit(True))

        attach_btn = QPushButton("添入")
        attach_btn.setCursor(Qt.PointingHandCursor)
        attach_btn.clicked.connect(lambda: self.finish_requested.emit(False))

        cancel_btn = QPushButton("取消")
        cancel_btn.setObjectName("CancelBtn")
        cancel_btn.setCursor(Qt.PointingHandCursor)
        cancel_btn.clicked.connect(self.cancel_requested.emit)

        for w in (self._status_lbl, self._stat_lbl, self._mode_btn, ask_btn, attach_btn, cancel_btn):
            layout.addWidget(w)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._container)
        self.adjustSize()

        # 尽量放在选区正下方或正上方
        x = anchor_rect.center().x() - self.width() // 2
        y = anchor_rect.bottom() + 12
        if y + self.height() > anchor_rect.bottom() + 800:
            y = anchor_rect.top() - self.height() - 12
        from PyQt5.QtWidgets import QApplication
        screen = QApplication.screenAt(anchor_rect.center()) or QApplication.primaryScreen()
        if screen:
            sg = screen.availableGeometry()
            x = max(sg.left() + 8, min(sg.right() - self.width() - 8, x))
            if y + self.height() > sg.bottom() - 8:
                y = max(sg.top() + 8, anchor_rect.top() - self.height() - 12)
        self.move(x, y)
        self.show()
        exclude_window_from_capture(int(self.winId()))

    def update_state(self, auto_mode: bool, frames: int, total_h: int, hint: str = "") -> None:
        if hint:
            self._status_lbl.setText(hint)
        elif auto_mode:
            self._status_lbl.setText("● 自动滚屏中")
            self._status_lbl.setStyleSheet("color:#4EA87E; font-weight:600;")
            self._mode_btn.setText("切到手动")
        else:
            self._status_lbl.setText("○ 手动滚轮")
            self._status_lbl.setStyleSheet("color:#D49B4B; font-weight:600;")
            self._mode_btn.setText("继续自动")
        self._stat_lbl.setText(f"{frames} 帧 · {total_h}px")

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.cancel_requested.emit()


class LongScreenshotController(QObject):
    """协调长截屏的自动滚屏、手动滚轮拼接与保存导出。"""

    finished = pyqtSignal(str, bool)  # (png_path, auto_ask)
    cancelled = pyqtSignal()

    def __init__(self, logical_rect: QRect, phys_rect: Tuple[int, int, int, int], parent: Optional[QObject] = None):
        super().__init__(parent)
        self.logical_rect = logical_rect
        self.phys_rect = phys_rect  # (x, y, w, h)
        self.stitcher = LongScreenshotStitcher()
        self.auto_mode = True
        self._active = False
        self._border: Optional[_LongBorderOverlay] = None
        self._hud: Optional[_LongCaptureHud] = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def start(self) -> None:
        self._active = True
        self._border = _LongBorderOverlay(self.logical_rect)
        self._hud = _LongCaptureHud(self.logical_rect)
        self._hud.toggle_auto.connect(self._toggle_auto)
        self._hud.finish_requested.connect(self.finish)
        self._hud.cancel_requested.connect(self.cancel)

        # 抓取首帧
        QTimer.singleShot(140, self._capture_first_and_run)

    def _capture_first_and_run(self) -> None:
        if not self._active:
            return
        img = grab_physical_region(*self.phys_rect)
        self.stitcher.add_frame(pil_to_bgr(img))
        if self._hud:
            self._hud.update_state(self.auto_mode, self.stitcher.frame_count, self.stitcher.total_height)
        self._timer.start(360)

    def _toggle_auto(self) -> None:
        self.auto_mode = not self.auto_mode
        self.stitcher.unchanged_count = 0
        if self._hud:
            self._hud.update_state(self.auto_mode, self.stitcher.frame_count, self.stitcher.total_height)
        self._timer.setInterval(480 if self.auto_mode else 280)

    def _tick(self) -> None:
        if not self._active:
            return
        if self.auto_mode:
            px, py, pw, ph = self.phys_rect
            send_scroll_wheel(px + pw // 2, py + ph // 2, delta=-380)
            QTimer.singleShot(260, self._grab_and_stitch)
        else:
            self._grab_and_stitch()

    def _grab_and_stitch(self) -> None:
        if not self._active:
            return
        img = grab_physical_region(*self.phys_rect)
        self.stitcher.add_frame(pil_to_bgr(img))
        if self._hud:
            self._hud.update_state(self.auto_mode, self.stitcher.frame_count, self.stitcher.total_height)

        if self.stitcher.reached_limit:
            self._timer.stop()
            if self._hud:
                self._hud.update_state(False, self.stitcher.frame_count, self.stitcher.total_height, "已达上限 · 请点完成")
            return

        if self.auto_mode and self.stitcher.unchanged_count >= 2:
            self._timer.stop()
            self.auto_mode = False
            if self._hud:
                self._hud.update_state(False, self.stitcher.frame_count, self.stitcher.total_height, "✓ 已到底部 · 请点完成")

    def _cleanup_ui(self) -> None:
        self._active = False
        self._timer.stop()
        if self._border:
            self._border.close()
            self._border = None
        if self._hud:
            self._hud.close()
            self._hud = None

    def finish(self, auto_ask: bool = True) -> None:
        canvas = self.stitcher.canvas
        self._cleanup_ui()
        if canvas is None or canvas.size == 0:
            self.cancelled.emit()
            return
        ts = time.strftime("%Y%m%d_%H%M%S")
        out_path = str(CAPTURES_DIR / f"long_{ts}_{int(time.time() * 1000) % 1000:03d}.png")
        pil_img = bgr_to_pil(canvas)
        compress_image_for_ai(pil_img, out_path, is_long=True)
        self.finished.emit(out_path, auto_ask)

    def cancel(self) -> None:
        self._cleanup_ui()
        self.cancelled.emit()
