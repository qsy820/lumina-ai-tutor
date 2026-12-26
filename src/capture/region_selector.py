# -*- coding: utf-8 -*-
"""高颜值全屏冻结框选遮罩（支持快速截图、长截屏选区、录屏选区与放大镜准星）。"""

from __future__ import annotations

import time
from typing import Dict, Optional

from PIL import Image
from PyQt5.QtCore import QPoint, QRect, Qt, pyqtSignal
from PyQt5.QtGui import (
    QColor,
    QFont,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt5.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QPushButton,
    QWidget,
)

from src.capture.win_utils import (
    compress_image_for_ai,
    grab_full_virtual_screen,
    logical_to_physical_rect,
)
from src.config import CAPTURES_DIR


def _pil_to_qpixmap(img: Image.Image) -> QPixmap:
    rgb = img.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimg = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format_RGB888).copy()
    return QPixmap.fromImage(qimg)


class RegionSelectorOverlay(QWidget):
    """全屏框选工具：冻结当前画面，带 2.5× 放大镜、渐变选框、尺寸胶囊与快捷操作条。"""

    # payload keys: mode, action ("ask"|"attach"|"copy"|"start"), path (optional),
    #               logical_rect (QRect), phys_rect (x,y,w,h)
    region_captured = pyqtSignal(dict)
    cancelled = pyqtSignal()

    MODE_HINTS = {
        "screenshot": "框选截图区域 · 松开确认 · 双击选区直接提问 · ESC 取消",
        "long_screenshot": "框选滚动内容区域 · 松开开始长截屏 · ESC 取消",
        "record": "框选录屏区域 · 松开立即开录 · ESC 取消",
    }

    def __init__(self, mode: str = "screenshot", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.mode = mode
        self.setWindowFlags(
            Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)

        # 抓取完整虚拟桌面并冻结
        pil_img, (vx, vy, vw, vh) = grab_full_virtual_screen()
        self._pil_full = pil_img
        self._phys_origin = (vx, vy)
        self._phys_size = (vw, vh)
        self._full_pixmap = _pil_to_qpixmap(pil_img)

        # 确定 Qt 逻辑虚拟桌面矩形
        screens = QApplication.screens()
        vrect = QRect()
        for s in screens:
            vrect = vrect.united(s.geometry())
        if vrect.isEmpty():
            vrect = QRect(0, 0, 1920, 1080)
        self._logical_rect = vrect
        self.setGeometry(vrect)

        # 计算像素比例（物理 / 逻辑）
        self._scale_x = vw / float(max(1, vrect.width()))
        self._scale_y = vh / float(max(1, vrect.height()))

        self._dragging = False
        self._start_pos = QPoint()
        self._curr_pos = QPoint()
        self._cursor_pos = QPoint(vrect.width() // 2, vrect.height() // 2)
        self._selection = QRect()
        self._has_selection = False

        # 顶部模式提示栏（录屏模式带“全屏录制”快捷按钮）
        self._top_bar = QWidget(self)
        self._top_bar.setStyleSheet("""
            QWidget {
                background-color: rgba(24, 24, 27, 238);
                border: 1px solid rgba(255, 255, 255, 32);
                border-radius: 10px;
                color: #F4F4F5;
                font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
                font-size: 12px;
            }
            QPushButton {
                background: #F4F4F5;
                color: #18181B;
                border: none;
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 11.5px;
                font-weight: 600;
            }
            QPushButton:hover { background: #FFFFFF; }
            QPushButton#CancelTop {
                background: rgba(255,255,255,16);
                color: #D4D4D8;
                font-weight: 500;
            }
            QPushButton#CancelTop:hover { background: rgba(255,255,255,28); color: #FFFFFF; }
        """)
        top_layout = QHBoxLayout(self._top_bar)
        top_layout.setContentsMargins(14, 6, 8, 6)
        top_layout.setSpacing(10)

        from PyQt5.QtWidgets import QLabel
        hint_lbl = QLabel(self.MODE_HINTS.get(mode, self.MODE_HINTS["screenshot"]))
        hint_lbl.setStyleSheet("border:none; background:transparent; font-weight:500;")
        top_layout.addWidget(hint_lbl)

        if mode == "record":
            full_btn = QPushButton("全屏录制")
            full_btn.setCursor(Qt.PointingHandCursor)
            full_btn.clicked.connect(self._select_fullscreen_record)
            top_layout.addWidget(full_btn)

        cancel_top = QPushButton("取消")
        cancel_top.setObjectName("CancelTop")
        cancel_top.setCursor(Qt.PointingHandCursor)
        cancel_top.clicked.connect(self._abort)
        top_layout.addWidget(cancel_top)

        self._top_bar.adjustSize()
        self._top_bar.move((self.width() - self._top_bar.width()) // 2, 22)

        # 截图模式完成选区后的悬浮操作栏（CleanShot X 极简黑白）
        self._action_bar = QWidget(self)
        self._action_bar.hide()
        self._action_bar.setStyleSheet("""
            QWidget {
                background-color: rgba(24, 24, 27, 244);
                border: 1px solid rgba(255, 255, 255, 32);
                border-radius: 10px;
                font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
            }
            QPushButton {
                background: transparent;
                color: #D4D4D8;
                border: none;
                border-radius: 6px;
                padding: 5px 10px;
                font-size: 12px;
                font-weight: 500;
            }
            QPushButton:hover {
                background: rgba(255, 255, 255, 20);
                color: #F4F4F5;
            }
            QPushButton#PrimaryAsk {
                background: #F4F4F5;
                color: #18181B;
                font-weight: 600;
                padding: 5px 12px;
            }
            QPushButton#PrimaryAsk:hover {
                background: #FFFFFF;
            }
        """)
        ab_layout = QHBoxLayout(self._action_bar)
        ab_layout.setContentsMargins(5, 5, 5, 5)
        ab_layout.setSpacing(3)

        btn_ask = QPushButton("直接提问")
        btn_ask.setObjectName("PrimaryAsk")
        btn_ask.setCursor(Qt.PointingHandCursor)
        btn_ask.clicked.connect(lambda: self._finalize_screenshot("ask"))

        btn_attach = QPushButton("加入输入框")
        btn_attach.setCursor(Qt.PointingHandCursor)
        btn_attach.clicked.connect(lambda: self._finalize_screenshot("attach"))

        btn_copy = QPushButton("复制")
        btn_copy.setCursor(Qt.PointingHandCursor)
        btn_copy.clicked.connect(lambda: self._finalize_screenshot("copy"))

        btn_cancel = QPushButton("取消")
        btn_cancel.setToolTip("取消 (ESC)")
        btn_cancel.setCursor(Qt.PointingHandCursor)
        btn_cancel.clicked.connect(self._abort)

        for b in (btn_ask, btn_attach, btn_copy, btn_cancel):
            ab_layout.addWidget(b)
        self._action_bar.adjustSize()

        self.show()
        self.activateWindow()
        self.raise_()
        self.setFocus()

    def _to_phys_crop(self, logical_sel: QRect):
        x1 = max(0, int(round(logical_sel.x() * self._scale_x)))
        y1 = max(0, int(round(logical_sel.y() * self._scale_y)))
        x2 = min(self._pil_full.width, int(round((logical_sel.x() + logical_sel.width()) * self._scale_x)))
        y2 = min(self._pil_full.height, int(round((logical_sel.y() + logical_sel.height()) * self._scale_y)))
        return x1, y1, max(1, x2 - x1), max(1, y2 - y1)

    def _to_global_phys_rect(self, logical_sel: QRect):
        rx, ry, rw, rh = self._to_phys_crop(logical_sel)
        return self._phys_origin[0] + rx, self._phys_origin[1] + ry, rw, rh

    def _position_action_bar(self) -> None:
        if not self._has_selection or self.mode != "screenshot":
            self._action_bar.hide()
            return
        bw, bh = self._action_bar.width(), self._action_bar.height()
        x = self._selection.right() - bw
        y = self._selection.bottom() + 10
        x = max(12, min(self.width() - bw - 12, x))
        if y + bh > self.height() - 12:
            y = self._selection.top() - bh - 10
        if y < 12:
            y = self._selection.bottom() - bh - 10
        self._action_bar.move(x, y)
        self._action_bar.show()
        self._action_bar.raise_()

    def _select_fullscreen_record(self) -> None:
        primary = QApplication.primaryScreen()
        g = primary.geometry() if primary else self._logical_rect
        local_g = QRect(g.x() - self._logical_rect.x(), g.y() - self._logical_rect.y(), g.width(), g.height())
        px, py, pw, ph = self._to_global_phys_rect(local_g)
        self.region_captured.emit({
            "mode": "record",
            "action": "start",
            "logical_rect": g,
            "phys_rect": (px, py, pw, ph),
        })
        self.close()

    def _finalize_screenshot(self, action: str) -> None:
        if not self._has_selection or self._selection.width() < 8 or self._selection.height() < 8:
            return
        cx, cy, cw, ch = self._to_phys_crop(self._selection)
        cropped = self._pil_full.crop((cx, cy, cx + cw, cy + ch))
        if action == "copy":
            QApplication.clipboard().setPixmap(_pil_to_qpixmap(cropped))
            self.region_captured.emit({
                "mode": "screenshot",
                "action": "copy",
                "path": "",
                "size": (cw, ch),
            })
            self.close()
            return

        ts = time.strftime("%Y%m%d_%H%M%S")
        out_path = str(CAPTURES_DIR / f"shot_{ts}_{int(time.time() * 1000) % 1000:03d}.png")
        compress_image_for_ai(cropped, out_path, max_width=1920, is_long=False)
        self.region_captured.emit({
            "mode": "screenshot",
            "action": action,
            "path": out_path,
            "size": (cw, ch),
            "logical_rect": QRect(
                self._selection.x() + self._logical_rect.x(),
                self._selection.y() + self._logical_rect.y(),
                self._selection.width(),
                self._selection.height(),
            ),
            "phys_rect": self._to_global_phys_rect(self._selection),
        })
        self.close()

    def _finalize_region_mode(self) -> None:
        if self._selection.width() < 24 or self._selection.height() < 24:
            self._has_selection = False
            self.update()
            return
        global_logical = QRect(
            self._selection.x() + self._logical_rect.x(),
            self._selection.y() + self._logical_rect.y(),
            self._selection.width(),
            self._selection.height(),
        )
        px, py, pw, ph = self._to_global_phys_rect(self._selection)
        self.region_captured.emit({
            "mode": self.mode,
            "action": "start",
            "logical_rect": global_logical,
            "phys_rect": (px, py, pw, ph),
        })
        self.close()

    def _abort(self) -> None:
        self.cancelled.emit()
        self.close()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.RightButton:
            self._abort()
            return
        if event.button() == Qt.LeftButton:
            self._action_bar.hide()
            self._dragging = True
            self._start_pos = event.pos()
            self._curr_pos = event.pos()
            self._cursor_pos = event.pos()
            self._selection = QRect()
            self._has_selection = False
            self.update()

    def mouseMoveEvent(self, event) -> None:
        self._cursor_pos = event.pos()
        if self._dragging:
            self._curr_pos = event.pos()
            self._selection = QRect(self._start_pos, self._curr_pos).normalized()
            self._has_selection = self._selection.width() >= 4 and self._selection.height() >= 4
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._dragging:
            self._dragging = False
            self._curr_pos = event.pos()
            self._selection = QRect(self._start_pos, self._curr_pos).normalized()
            if self._selection.width() >= 10 and self._selection.height() >= 10:
                self._has_selection = True
                if self.mode == "screenshot":
                    self._position_action_bar()
                else:
                    self._finalize_region_mode()
                    return
            else:
                self._has_selection = False
            self.update()

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._has_selection and self.mode == "screenshot":
            if self._selection.contains(event.pos()):
                self._finalize_screenshot("ask")

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self._abort()
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter) and self._has_selection:
            if self.mode == "screenshot":
                self._finalize_screenshot("ask")
            else:
                self._finalize_region_mode()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)

        # 绘制冻结原图
        target = QRect(0, 0, self.width(), self.height())
        p.drawPixmap(target, self._full_pixmap)

        # 半透明暗角蒙版（选区挖空保持高清高亮）
        dim_path = QPainterPath()
        dim_path.addRect(0, 0, self.width(), self.height())
        if self._has_selection:
            sel_path = QPainterPath()
            sel_path.addRect(self._selection.x(), self._selection.y(),
                             self._selection.width(), self._selection.height())
            dim_path = dim_path.subtracted(sel_path)
        p.fillPath(dim_path, QColor(8, 11, 18, 128))

        if self._has_selection:
            r = self._selection
            # 极简高精度黑白双描边选框（任意底色均清晰可读）
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(0, 0, 0, 140), 3.0))
            p.drawRect(r)
            p.setPen(QPen(QColor(255, 255, 255, 240), 1.4))
            p.drawRect(r)

            # 四角极简锚点
            p.setPen(QPen(QColor(0, 0, 0, 110), 1.0))
            p.setBrush(QColor("#FFFFFF"))
            for pt in (r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight()):
                p.drawEllipse(pt, 3.4, 3.4)

            # 尺寸胶囊
            _, _, pw, ph = self._to_phys_crop(r)
            dim_text = f"{pw} × {ph}"
            p.setFont(QFont("Consolas", 9))
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(dim_text) + 16
            th = 22
            tx = r.left()
            ty = r.top() - th - 8
            if ty < 8:
                ty = r.top() + 8
                tx = r.left() + 8
            p.setBrush(QColor(24, 24, 27, 232))
            p.setPen(QPen(QColor(255, 255, 255, 36), 1))
            p.drawRoundedRect(tx, ty, tw, th, 6, 6)
            p.setPen(QColor("#F4F4F5"))
            p.drawText(QRect(tx, ty, tw, th), Qt.AlignCenter, dim_text)

        # 拖拽或未选区时绘制 2.5× 放大镜准星
        if self._dragging or not self._has_selection:
            self._paint_magnifier(p, self._cursor_pos)

    def _paint_magnifier(self, p: QPainter, pos: QPoint) -> None:
        size = 112
        offset = 24
        mx = pos.x() + offset
        my = pos.y() + offset
        if mx + size > self.width() - 8:
            mx = pos.x() - size - offset
        if my + size + 24 > self.height() - 8:
            my = pos.y() - size - offset - 20

        px = max(0, min(self._pil_full.width - 1, int(round(pos.x() * self._scale_x))))
        py = max(0, min(self._pil_full.height - 1, int(round(pos.y() * self._scale_y))))
        half = 22  # 44x44 物理像素放大到 112x112
        src_x = max(0, min(self._pil_full.width - half * 2, px - half))
        src_y = max(0, min(self._pil_full.height - half * 2, py - half))
        patch = self._pil_full.crop((src_x, src_y, src_x + half * 2, src_y + half * 2))
        patch_pm = _pil_to_qpixmap(patch)

        p.save()
        clip_path = QPainterPath()
        clip_path.addRoundedRect(mx, my, size, size, 14, 14)
        p.setClipPath(clip_path)
        p.drawPixmap(QRect(mx, my, size, size), patch_pm)

        # 十字准星
        cx, cy = mx + size // 2, my + size // 2
        p.setPen(QPen(QColor(34, 211, 238, 210), 1.2))
        p.drawLine(mx, cy, mx + size, cy)
        p.drawLine(cx, my, cx, my + size)
        p.restore()

        p.setPen(QPen(QColor(255, 255, 255, 190), 1.5))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(mx, my, size, size, 14, 14)

        # RGB & 坐标标签
        r, g, b = self._pil_full.getpixel((px, py))
        info = f"({px},{py})  #{r:02X}{g:02X}{b:02X}"
        p.setFont(QFont("Consolas", 8))
        p.setBrush(QColor(15, 18, 28, 224))
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.drawRoundedRect(mx - 4, my + size + 5, size + 8, 20, 6, 6)
        p.setPen(QColor("#E2E8F0"))
        p.drawText(QRect(mx - 4, my + size + 5, size + 8, 20), Qt.AlignCenter, info)
