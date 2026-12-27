# -*- coding: utf-8 -*-
"""高锐度 2× HiDPI 单色矢量图标与极简工业风应用图标。"""

from __future__ import annotations

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import (
    QColor,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)


def make_icon(name: str, color: str, size: int = 16) -> QIcon:
    """绘制 2× 分辨率单色线性图标（1.5px 描边，RoundCap/RoundJoin）。"""
    scale = 2
    px = size * scale
    pm = QPixmap(px, px)
    pm.fill(Qt.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(scale, scale)

    col = QColor(color)
    pen = QPen(col, 1.45, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    if name == "screenshot":
        # 四角取景框
        m, arm = 2.6, 3.2
        r = size - m
        # 左上
        p.drawLine(QPointF(m, m + arm), QPointF(m, m))
        p.drawLine(QPointF(m, m), QPointF(m + arm, m))
        # 右上
        p.drawLine(QPointF(r - arm, m), QPointF(r, m))
        p.drawLine(QPointF(r, m), QPointF(r, m + arm))
        # 左下
        p.drawLine(QPointF(m, r - arm), QPointF(m, r))
        p.drawLine(QPointF(m, r), QPointF(m + arm, r))
        # 右下
        p.drawLine(QPointF(r - arm, r), QPointF(r, r))
        p.drawLine(QPointF(r, r), QPointF(r, r - arm))
        # 中心微点
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawEllipse(QPointF(size / 2.0, size / 2.0), 1.15, 1.15)

    elif name == "long_screenshot":
        # 顶部边框 + 纵向延伸与向下箭头
        p.drawLine(QPointF(3.2, 3.0), QPointF(3.2, 8.0))
        p.drawLine(QPointF(12.8, 3.0), QPointF(12.8, 8.0))
        p.drawLine(QPointF(3.2, 3.0), QPointF(12.8, 3.0))
        # 向下滚动箭头
        p.drawLine(QPointF(8.0, 6.2), QPointF(8.0, 12.8))
        p.drawLine(QPointF(5.6, 10.6), QPointF(8.0, 13.0))
        p.drawLine(QPointF(10.4, 10.6), QPointF(8.0, 13.0))

    elif name == "record":
        # 经典硬件录制圆环 + 实心中心点
        c = size / 2.0
        p.drawEllipse(QPointF(c, c), 5.3, 5.3)
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawEllipse(QPointF(c, c), 2.15, 2.15)

    elif name == "send":
        # 干净向上箭头
        pen.setWidthF(1.75)
        p.setPen(pen)
        p.drawLine(QPointF(8.0, 12.4), QPointF(8.0, 3.8))
        p.drawLine(QPointF(4.4, 7.2), QPointF(8.0, 3.6))
        p.drawLine(QPointF(11.6, 7.2), QPointF(8.0, 3.6))

    elif name == "stop":
        # 居中圆角小方块
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(4.9, 4.9, 6.2, 6.2), 1.4, 1.4)

    elif name == "chevron_down":
        p.drawLine(QPointF(4.2, 6.4), QPointF(8.0, 10.2))
        p.drawLine(QPointF(11.8, 6.4), QPointF(8.0, 10.2))

    elif name == "chevron_up":
        p.drawLine(QPointF(4.2, 9.8), QPointF(8.0, 6.0))
        p.drawLine(QPointF(11.8, 9.8), QPointF(8.0, 6.0))

    elif name == "more":
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        for cx in (4.0, 8.0, 12.0):
            p.drawEllipse(QPointF(cx, 8.0), 1.15, 1.15)

    elif name == "close":
        p.drawLine(QPointF(4.6, 4.6), QPointF(11.4, 11.4))
        p.drawLine(QPointF(11.4, 4.6), QPointF(4.6, 11.4))

    elif name == "small_chevron":
        pen.setWidthF(1.3)
        p.setPen(pen)
        p.drawLine(QPointF(4.8, 6.6), QPointF(8.0, 9.8))
        p.drawLine(QPointF(11.2, 6.6), QPointF(8.0, 9.8))

    elif name == "rect":
        p.drawRoundedRect(QRectF(2.8, 3.8, 10.4, 8.4), 1.6, 1.6)

    elif name == "pen":
        # 简洁斜笔杆 + 笔尖
        p.drawLine(QPointF(4.0, 12.2), QPointF(11.6, 4.6))
        p.drawLine(QPointF(10.0, 3.0), QPointF(13.0, 6.0))
        p.drawLine(QPointF(4.0, 12.2), QPointF(3.0, 13.0))
        p.drawLine(QPointF(3.0, 13.0), QPointF(4.8, 12.6))

    elif name == "undo":
        # 左向撤销弧线箭头
        path = QPainterPath()
        path.moveTo(4.0, 6.8)
        path.lineTo(9.4, 6.8)
        path.arcTo(QRectF(6.2, 6.8, 6.4, 5.8), 90, -180)
        p.drawPath(path)
        p.drawLine(QPointF(6.2, 4.4), QPointF(3.8, 6.8))
        p.drawLine(QPointF(6.2, 9.2), QPointF(3.8, 6.8))

    elif name in ("star", "star_filled"):
        import math
        cx, cy = size / 2.0, size / 2.0 + 0.2
        r_out, r_in = 5.6, 2.5
        star = QPainterPath()
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            rad = r_out if i % 2 == 0 else r_in
            pt = QPointF(cx + rad * math.cos(ang), cy + rad * math.sin(ang))
            if i == 0:
                star.moveTo(pt)
            else:
                star.lineTo(pt)
        star.closeSubpath()
        if name == "star_filled":
            p.setPen(Qt.NoPen)
            p.setBrush(col)
        else:
            pen.setWidthF(1.35)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
        p.drawPath(star)

    elif name == "history":
        c = size / 2.0
        p.drawArc(QRectF(2.8, 2.8, 10.4, 10.4), 140 * 16, 290 * 16)
        p.drawLine(QPointF(8.0, 5.2), QPointF(8.0, 8.2))
        p.drawLine(QPointF(8.0, 8.2), QPointF(10.2, 9.4))
        p.drawLine(QPointF(2.6, 3.8), QPointF(2.8, 6.2))
        p.drawLine(QPointF(2.8, 6.2), QPointF(5.2, 5.8))

    elif name == "export":
        # 外框 + 向上导出箭头
        p.drawLine(QPointF(8.0, 2.8), QPointF(8.0, 9.6))
        p.drawLine(QPointF(5.5, 5.3), QPointF(8.0, 2.8))
        p.drawLine(QPointF(10.5, 5.3), QPointF(8.0, 2.8))
        p.drawLine(QPointF(3.2, 8.6), QPointF(3.2, 12.6))
        p.drawLine(QPointF(3.2, 12.6), QPointF(12.8, 12.6))
        p.drawLine(QPointF(12.8, 12.6), QPointF(12.8, 8.6))

    elif name == "file":
        # 极简折角文档
        doc = QPainterPath()
        doc.moveTo(4.0, 2.6)
        doc.lineTo(9.4, 2.6)
        doc.lineTo(12.2, 5.4)
        doc.lineTo(12.2, 13.4)
        doc.lineTo(4.0, 13.4)
        doc.closeSubpath()
        p.drawPath(doc)
        p.drawLine(QPointF(9.2, 2.6), QPointF(9.2, 5.6))
        p.drawLine(QPointF(9.2, 5.6), QPointF(12.2, 5.6))

    p.end()
    pm.setDevicePixelRatio(float(scale))
    return QIcon(pm)


def create_app_icon(size: int = 64) -> QIcon:
    """极简工业风应用图标：哑光炭黑圆角方 + 象牙白几何四芒棱镜。"""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)

    pad = size * 0.08
    rect = QRectF(pad, pad, size - pad * 2, size - pad * 2)
    radius = size * 0.23

    # 哑光炭黑底座
    p.setBrush(QColor("#18181B"))
    p.setPen(QPen(QColor("#323239"), max(1.0, size * 0.025)))
    p.drawRoundedRect(rect, radius, radius)

    # 内部轻微金属光泽边
    inner = rect.adjusted(size * 0.03, size * 0.03, -size * 0.03, -size * 0.03)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 22), max(0.8, size * 0.015)))
    p.drawRoundedRect(inner, radius * 0.85, radius * 0.85)

    # 居中象牙白几何四芒光学星
    cx, cy = size / 2.0, size / 2.0
    outer_r = size * 0.26
    waist_r = size * 0.068
    star = QPainterPath()
    star.moveTo(cx, cy - outer_r)
    star.quadTo(cx + waist_r, cy - waist_r, cx + outer_r, cy)
    star.quadTo(cx + waist_r, cy + waist_r, cx, cy + outer_r)
    star.quadTo(cx - waist_r, cy + waist_r, cx - outer_r, cy)
    star.quadTo(cx - waist_r, cy - waist_r, cx, cy - outer_r)
    star.closeSubpath()

    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#F4F4F5"))
    p.drawPath(star)

    # 右上极小暖陶色光学指示点（克制的品牌记忆点）
    dot_r = size * 0.048
    p.setBrush(QColor("#D97757"))
    p.drawEllipse(QPointF(cx + size * 0.19, cy - size * 0.19), dot_r, dot_r)

    p.end()
    return QIcon(pm)
