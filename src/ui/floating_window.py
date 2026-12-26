# -*- coding: utf-8 -*-
"""灵光浮窗主界面：Spotlight × Linear × Claude 极简克制工业设计。"""

from __future__ import annotations

import math
import os
import time
from typing import Dict, List, Optional

from PyQt5.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    pyqtSignal,
)
from PyQt5.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
)
from PyQt5.QtWidgets import (
    QAction,
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.agy_engine import AgyEngine
from src.capture.long_screenshot import LongScreenshotController
from src.capture.region_selector import RegionSelectorOverlay
from src.capture.screen_recorder import ScreenRecorderController
from src.capture.win_utils import compress_image_for_ai
from src.config import (
    CAPTURES_DIR,
    MODEL_PRESETS,
    get_model_preset,
    save_settings,
)
from src.ui.answer_view import AnswerWebView
from src.ui.icons import make_icon
from src.ui.theme import build_window_qss, get_palette

SHADOW_PAD = 10
COLLAPSED_BAR_H = 48
DRAWER_HEADER_H = 34
RESIZE_GRIP_H = 10
CORNER_RADIUS = 14.0


class _StatusDot(QWidget):
    """克制的 7px 哑光状态圆点（无光晕、无高光珠），兼作左端拖拽把手。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(16, 16)
        self._state = "warming"
        self._phase = 0.0
        self._theme = "dark"
        self.setCursor(Qt.OpenHandCursor)

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        self.update()

    def set_state(self, state: str, tooltip: str = "") -> None:
        self._state = state
        if tooltip:
            self.setToolTip(tooltip)
        self.update()

    def set_phase(self, phase: float) -> None:
        self._phase = phase
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        pal = get_palette(self._theme)

        color_map = {
            "ready": pal["success"],
            "warming": pal["warning"],
            "thinking": pal["accent"],
            "reading": pal["accent"],
            "streaming": pal["accent"],
            "error": pal["danger"],
        }
        col = QColor(color_map.get(self._state, pal["success"]))
        if self._state in ("thinking", "reading", "streaming", "warming"):
            pulse = 0.5 + 0.5 * math.sin(self._phase * 2.0 * math.pi)
            col.setAlpha(int(120 + 135 * pulse))

        p.setPen(Qt.NoPen)
        p.setBrush(col)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        r = 3.5
        p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))


class _AskInputEdit(QPlainTextEdit):
    """无边框一体化输入框：Enter 发送，Shift+Enter 换行，Ctrl+V 直接粘贴截图。"""

    send_requested = pyqtSignal()
    image_pasted = pyqtSignal(str)
    height_changed = pyqtSignal()
    escape_pressed = pyqtSignal()

    def __init__(self, parent=None, object_name: str = "AskInput", placeholder: str = "输入问题，或截屏 / Ctrl+V 粘贴图片…"):
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setPlaceholderText(placeholder)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setTabChangesFocus(True)
        self.setFrameShape(QFrame.NoFrame)
        self.document().setDocumentMargin(4)
        self.setFont(QApplication.font())
        f = self.font()
        f.setFamily("Microsoft YaHei UI")
        f.setPointSize(10)
        self.setFont(f)
        self.setFixedHeight(29)
        self.textChanged.connect(self._adjust_height)

    def _adjust_height(self) -> None:
        lines = max(1, min(3, self.document().blockCount()))
        target = 29 + (lines - 1) * 20
        if self.height() != target:
            self.setFixedHeight(target)
            self.height_changed.emit()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.escape_pressed.emit()
            return
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not (event.modifiers() & Qt.ShiftModifier):
            self.send_requested.emit()
            return
        super().keyPressEvent(event)

    def insertFromMimeData(self, source) -> None:
        if source.hasImage():
            qimg = source.imageData()
            if qimg is not None and not qimg.isNull():
                ts = time.strftime("%Y%m%d_%H%M%S")
                out_path = str(CAPTURES_DIR / f"paste_{ts}_{int(time.time() * 1000) % 1000:03d}.png")
                qimg.save(out_path, "PNG")
                try:
                    from PIL import Image
                    with Image.open(out_path) as im:
                        compress_image_for_ai(im, out_path, max_width=1920)
                except Exception:
                    pass
                self.image_pasted.emit(out_path)
                return
        super().insertFromMimeData(source)


class _ImagePreviewDialog(QDialog):
    """极简无边框图片放大预览。"""

    def __init__(self, image_path: str, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(True)

        screen = QApplication.primaryScreen().availableGeometry()
        max_w = int(screen.width() * 0.82)
        max_h = int(screen.height() * 0.84)

        pm = QPixmap(image_path)
        container = QWidget(self)
        container.setStyleSheet("""
            QWidget {
                background-color: rgba(24, 24, 27, 250);
                border: 1px solid rgba(255, 255, 255, 28);
                border-radius: 12px;
            }
            QPushButton {
                background: rgba(255,255,255,18); color: #F4F4F5;
                border: none; border-radius: 7px; padding: 4px 10px;
                font-size: 11.5px; font-weight: 500;
            }
            QPushButton:hover { background: rgba(255,255,255,34); }
        """)
        lay = QVBoxLayout(container)
        lay.setContentsMargins(14, 10, 14, 14)
        lay.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel(f"{os.path.basename(image_path)}  ·  {pm.width()} × {pm.height()}")
        title.setStyleSheet("border:none; background:transparent; color:#A1A1AA; font-size:12px;")
        close_btn = QPushButton("关闭 ESC")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self.accept)
        head.addWidget(title)
        head.addStretch()
        head.addWidget(close_btn)
        lay.addLayout(head)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border:none; background:transparent; }")
        lbl = QLabel()
        lbl.setAlignment(Qt.AlignCenter)
        lbl.setStyleSheet("border:none; background:transparent;")
        if not pm.isNull():
            if pm.height() > pm.width() * 1.8 and pm.width() > max_w - 40:
                pm_show = pm.scaledToWidth(max_w - 52, Qt.SmoothTransformation)
            elif pm.height() > pm.width() * 1.8:
                pm_show = pm
            else:
                pm_show = pm.scaled(max_w - 52, max_h - 80, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            lbl.setPixmap(pm_show)
            w = min(max_w, max(420, pm_show.width() + 44))
            h = min(max_h, max(260, pm_show.height() + 72))
        else:
            lbl.setText("无法读取图片")
            w, h = 400, 200
        scroll.setWidget(lbl)
        lay.addWidget(scroll)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(container)
        self.resize(w, h)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.accept()


class LuminaFloatingWindow(QWidget):
    """灵光浮窗主窗口。"""

    def __init__(self, settings: Dict, engine: AgyEngine, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.engine = engine
        self._theme = settings.get("theme", "dark")
        self._drawer_open = False
        self._drawer_target_h = int(settings.get("drawer_height", 450))
        self._attachments: List[Dict] = []
        self._followup_attachments: List[Dict] = []
        self._capture_target: str = "main"
        self._active_selector: Optional[RegionSelectorOverlay] = None
        self._active_long_ctrl: Optional[LongScreenshotController] = None
        self._active_rec_ctrl: Optional[ScreenRecorderController] = None
        self._is_busy = False

        # 流式渲染节流
        self._stream_buffer = ""
        self._stream_dirty = False
        self._stream_timer = QTimer(self)
        self._stream_timer.setInterval(33)
        self._stream_timer.timeout.connect(self._flush_stream_buffer)

        # 忙碌时极细暖陶色扫描进度条（空闲 0% CPU，完全隐藏）
        self._scan_phase = 0.0
        self._scan_active = False
        self._scan_timer = QTimer(self)
        self._scan_timer.setInterval(33)
        self._scan_timer.timeout.connect(self._tick_scan)

        # 拖拽与缩放
        self._drag_pos: Optional[QPoint] = None
        self._resize_mode: Optional[str] = None
        self._resize_start_geom: Optional[QRect] = None
        self._resize_start_global: Optional[QPoint] = None
        self._anim: Optional[QPropertyAnimation] = None

        self._init_window_flags()
        self._build_ui()
        self._apply_theme(self._theme)
        self._wire_engine()
        self._position_initial()

    def _init_window_flags(self) -> None:
        flags = Qt.FramelessWindowHint | Qt.Window
        if self.settings.get("always_on_top", True):
            flags |= Qt.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self.setMinimumWidth(520)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(SHADOW_PAD, SHADOW_PAD, SHADOW_PAD, SHADOW_PAD)
        root.setSpacing(0)

        # === 顶部一体化命令栏（Spotlight × Linear 风格） ===
        self._top_bar = QWidget(self)
        self._top_bar.setMinimumHeight(COLLAPSED_BAR_H)
        self._top_bar.setMaximumHeight(COLLAPSED_BAR_H + 44)
        top_lay = QHBoxLayout(self._top_bar)
        top_lay.setContentsMargins(14, 8, 10, 8)
        top_lay.setSpacing(4)

        self._status_dot = _StatusDot(self._top_bar)
        top_lay.addWidget(self._status_dot, 0, Qt.AlignVCenter)
        top_lay.addSpacing(4)

        self._input = _AskInputEdit(self._top_bar)
        self._input.send_requested.connect(self.submit_question)
        self._input.image_pasted.connect(lambda p: self.add_attachment("screenshot", p))
        self._input.height_changed.connect(self._sync_window_height)
        self._input.textChanged.connect(self._refresh_send_btn)
        top_lay.addWidget(self._input, 1, Qt.AlignVCenter)

        top_lay.addSpacing(4)

        # 三个克制的单色矢量图标按钮：截图 / 长截屏 / 录屏
        self._btn_shot = self._make_icon_btn("快速截图答疑 (Alt+A)", self.start_screenshot)
        self._btn_long = self._make_icon_btn("滚动长截屏答疑 (Alt+L)", self.start_long_screenshot)
        self._btn_rec = self._make_icon_btn("区域 / 全屏录屏答疑 (Alt+R)", self.start_recording)
        top_lay.addWidget(self._btn_shot, 0, Qt.AlignVCenter)
        top_lay.addWidget(self._btn_long, 0, Qt.AlignVCenter)
        top_lay.addWidget(self._btn_rec, 0, Qt.AlignVCenter)

        # 细微竖向分割线
        top_lay.addSpacing(2)
        div = QFrame(self._top_bar)
        div.setObjectName("VertDivider")
        div.setFixedHeight(16)
        top_lay.addWidget(div, 0, Qt.AlignVCenter)
        top_lay.addSpacing(2)

        # 纯文字克制模型切换器
        self._model_btn = QPushButton(self._top_bar)
        self._model_btn.setObjectName("ModelBtn")
        self._model_btn.setCursor(Qt.PointingHandCursor)
        self._model_btn.setToolTip("切换官方模型档位")
        self._model_btn.clicked.connect(self._show_model_menu)
        self._update_model_pill()
        top_lay.addWidget(self._model_btn, 0, Qt.AlignVCenter)

        # 展开/收起 & 更多菜单（将外观/新对话/隐藏收进 ⋯，保持主栏清爽）
        self._btn_expand = self._make_icon_btn("展开 / 收起答疑面板", self.toggle_drawer)
        self._btn_more = self._make_icon_btn("更多选项", self._show_more_menu)
        top_lay.addWidget(self._btn_expand, 0, Qt.AlignVCenter)
        top_lay.addWidget(self._btn_more, 0, Qt.AlignVCenter)

        top_lay.addSpacing(4)

        # 最右侧实心单色发送 / 停止按键
        self._send_btn = QPushButton(self._top_bar)
        self._send_btn.setObjectName("SendBtn")
        self._send_btn.setIconSize(QSize(15, 15))
        self._send_btn.setProperty("active", "false")
        self._send_btn.setProperty("busy", "false")
        self._send_btn.setCursor(Qt.PointingHandCursor)
        self._send_btn.setToolTip("发送提问 (Enter)")
        self._send_btn.clicked.connect(self._on_send_or_stop)
        top_lay.addWidget(self._send_btn, 0, Qt.AlignVCenter)

        root.addWidget(self._top_bar)

        # === 附件预览条 ===
        self._att_strip = QWidget(self)
        self._att_strip.hide()
        self._att_lay = QHBoxLayout(self._att_strip)
        self._att_lay.setContentsMargins(14, 0, 14, 8)
        self._att_lay.setSpacing(7)
        self._att_lay.addStretch()
        root.addWidget(self._att_strip)

        # === 下方答疑抽屉（无框杂志阅读排版） ===
        self._drawer = QWidget(self)
        self._drawer.hide()
        drawer_lay = QVBoxLayout(self._drawer)
        drawer_lay.setContentsMargins(0, 0, 0, 0)
        drawer_lay.setSpacing(0)

        divider = QFrame(self._drawer)
        divider.setObjectName("HeaderDivider")
        drawer_lay.addWidget(divider)

        d_head = QWidget(self._drawer)
        d_head.setFixedHeight(DRAWER_HEADER_H)
        dh_lay = QHBoxLayout(d_head)
        dh_lay.setContentsMargins(16, 0, 10, 0)
        dh_lay.setSpacing(8)

        d_title = QLabel("灵光答疑")
        d_title.setObjectName("DrawerTitle")
        self._d_status = QLabel("就绪")
        self._d_status.setObjectName("DrawerStatus")

        btn_new = QPushButton("新对话")
        btn_new.setObjectName("DrawerMiniBtn")
        btn_new.setCursor(Qt.PointingHandCursor)
        btn_new.clicked.connect(self.reset_conversation)

        btn_clear = QPushButton("清空")
        btn_clear.setObjectName("DrawerMiniBtn")
        btn_clear.setCursor(Qt.PointingHandCursor)
        btn_clear.clicked.connect(self._answer_view_clear)

        btn_fold = QPushButton("收起")
        btn_fold.setObjectName("DrawerMiniBtn")
        btn_fold.setCursor(Qt.PointingHandCursor)
        btn_fold.clicked.connect(lambda: self.set_drawer_open(False))

        dh_lay.addWidget(d_title)
        dh_lay.addWidget(self._d_status)
        dh_lay.addStretch()
        dh_lay.addWidget(btn_new)
        dh_lay.addWidget(btn_clear)
        dh_lay.addWidget(btn_fold)
        drawer_lay.addWidget(d_head)

        self._answer_view = AnswerWebView(theme=self._theme, parent=self._drawer)
        self._answer_view.follow_up_requested.connect(self._on_follow_up)
        self._answer_view.custom_followup_requested.connect(self.open_followup_bar)
        self._answer_view.image_open_requested.connect(self._open_image_preview)
        drawer_lay.addWidget(self._answer_view, 1)

        # === 抽屉底部专属追问栏（点击「继续追问」或添加追问附件时展开） ===
        self._followup_wrap = QWidget(self._drawer)
        self._followup_wrap.hide()
        fu_wrap_lay = QVBoxLayout(self._followup_wrap)
        fu_wrap_lay.setContentsMargins(0, 0, 0, 0)
        fu_wrap_lay.setSpacing(0)

        fu_div = QFrame(self._followup_wrap)
        fu_div.setObjectName("HeaderDivider")
        fu_wrap_lay.addWidget(fu_div)

        self._followup_att_strip = QWidget(self._followup_wrap)
        self._followup_att_strip.hide()
        self._followup_att_lay = QHBoxLayout(self._followup_att_strip)
        self._followup_att_lay.setContentsMargins(14, 7, 14, 2)
        self._followup_att_lay.setSpacing(7)
        self._followup_att_lay.addStretch()
        fu_wrap_lay.addWidget(self._followup_att_strip)

        self._followup_panel = QWidget(self._followup_wrap)
        self._followup_panel.setObjectName("FollowUpPanel")
        self._followup_panel.setMinimumHeight(44)
        fu_lay = QHBoxLayout(self._followup_panel)
        fu_lay.setContentsMargins(14, 6, 10, 6)
        fu_lay.setSpacing(4)

        fu_tag = QLabel("追问", self._followup_panel)
        fu_tag.setObjectName("FollowUpTag")
        fu_lay.addWidget(fu_tag, 0, Qt.AlignVCenter)
        fu_lay.addSpacing(4)

        self._followup_input = _AskInputEdit(
            self._followup_panel,
            object_name="FollowUpInput",
            placeholder="继续追问本题，或截屏 / Ctrl+V 贴图…",
        )
        self._followup_input.send_requested.connect(self.submit_followup)
        self._followup_input.image_pasted.connect(lambda p: self.add_followup_attachment("screenshot", p))
        self._followup_input.escape_pressed.connect(self.close_followup_bar)
        self._followup_input.textChanged.connect(self._refresh_followup_send_btn)
        fu_lay.addWidget(self._followup_input, 1, Qt.AlignVCenter)

        self._fu_btn_shot = self._make_icon_btn("继续截图追问", self.start_followup_screenshot, parent=self._followup_panel)
        self._fu_btn_long = self._make_icon_btn("继续长截屏追问", self.start_followup_long_screenshot, parent=self._followup_panel)
        self._fu_btn_rec = self._make_icon_btn("继续录屏追问", self.start_followup_recording, parent=self._followup_panel)
        self._fu_btn_close = self._make_icon_btn("收起追问栏 (ESC)", self.close_followup_bar, parent=self._followup_panel)
        fu_lay.addWidget(self._fu_btn_shot, 0, Qt.AlignVCenter)
        fu_lay.addWidget(self._fu_btn_long, 0, Qt.AlignVCenter)
        fu_lay.addWidget(self._fu_btn_rec, 0, Qt.AlignVCenter)
        fu_lay.addWidget(self._fu_btn_close, 0, Qt.AlignVCenter)

        fu_lay.addSpacing(2)
        self._fu_send_btn = QPushButton(self._followup_panel)
        self._fu_send_btn.setObjectName("SendBtn")
        self._fu_send_btn.setIconSize(QSize(15, 15))
        self._fu_send_btn.setProperty("active", "false")
        self._fu_send_btn.setProperty("busy", "false")
        self._fu_send_btn.setCursor(Qt.PointingHandCursor)
        self._fu_send_btn.setToolTip("发送追问 (Enter)")
        self._fu_send_btn.clicked.connect(self._on_followup_send_or_stop)
        fu_lay.addWidget(self._fu_send_btn, 0, Qt.AlignVCenter)

        fu_wrap_lay.addWidget(self._followup_panel)
        drawer_lay.addWidget(self._followup_wrap)

        self._grip = QWidget(self._drawer)
        self._grip.setFixedHeight(RESIZE_GRIP_H)
        self._grip.setCursor(Qt.SizeVerCursor)
        self._grip.setToolTip("拖动调整高度")
        drawer_lay.addWidget(self._grip)

        root.addWidget(self._drawer, 1)

    def _make_icon_btn(self, tooltip: str, slot, parent=None) -> QPushButton:
        btn = QPushButton(parent or self._top_bar)
        btn.setObjectName("IconBtn")
        btn.setIconSize(QSize(16, 16))
        btn.setCursor(Qt.PointingHandCursor)
        btn.setToolTip(tooltip)
        btn.clicked.connect(slot)
        return btn

    def _refresh_icons(self) -> None:
        pal = get_palette(self._theme)
        ic = pal["icon"]
        self._btn_shot.setIcon(make_icon("screenshot", ic, 16))
        self._btn_long.setIcon(make_icon("long_screenshot", ic, 16))
        self._btn_rec.setIcon(make_icon("record", ic, 16))
        self._btn_expand.setIcon(
            make_icon("chevron_up" if self._drawer_open else "chevron_down", ic, 15)
        )
        self._btn_more.setIcon(make_icon("more", ic, 16))
        self._fu_btn_shot.setIcon(make_icon("screenshot", ic, 16))
        self._fu_btn_long.setIcon(make_icon("long_screenshot", ic, 16))
        self._fu_btn_rec.setIcon(make_icon("record", ic, 16))
        self._fu_btn_close.setIcon(make_icon("close", pal["muted"], 14))
        self._refresh_send_btn()
        self._refresh_followup_send_btn()

    def _update_send_button_style(self, btn: QPushButton, has_content: bool, idle_tip: str) -> None:
        pal = get_palette(self._theme)
        if self._is_busy:
            btn.setProperty("busy", "true")
            btn.setProperty("active", "false")
            btn.setIcon(make_icon("stop", "#FFFFFF", 14))
            btn.setToolTip("停止生成")
        elif has_content:
            btn.setProperty("busy", "false")
            btn.setProperty("active", "true")
            btn.setIcon(make_icon("send", pal["send_active_fg"], 15))
            btn.setToolTip(idle_tip)
        else:
            btn.setProperty("busy", "false")
            btn.setProperty("active", "false")
            btn.setIcon(make_icon("send", pal["send_idle_fg"], 15))
            btn.setToolTip(idle_tip)
        btn.style().unpolish(btn)
        btn.style().polish(btn)

    def _refresh_send_btn(self) -> None:
        has_content = bool(self._input.toPlainText().strip() or self._attachments)
        self._update_send_button_style(self._send_btn, has_content, "发送提问 (Enter)")

    def _refresh_followup_send_btn(self) -> None:
        has_content = bool(self._followup_input.toPlainText().strip() or self._followup_attachments)
        self._update_send_button_style(self._fu_send_btn, has_content, "发送追问 (Enter)")

    def _apply_theme(self, theme: str) -> None:
        self._theme = theme
        pal = get_palette(theme)
        self.setStyleSheet(build_window_qss(theme))

        # 精确设定输入框占位符文字颜色
        for edit in (self._input, self._followup_input):
            inp_pal = edit.palette()
            inp_pal.setColor(QPalette.PlaceholderText, QColor(pal["placeholder"]))
            edit.setPalette(inp_pal)

        self._status_dot.set_theme(theme)
        self._refresh_icons()
        if hasattr(self, "_answer_view"):
            self._answer_view.set_theme(theme)
        self.update()

    def _position_initial(self) -> None:
        w = max(560, int(self.settings.get("window_width", 640)))
        h = self._collapsed_total_height()
        screen = QApplication.primaryScreen().availableGeometry()
        sx = self.settings.get("window_x")
        sy = self.settings.get("window_y")
        if isinstance(sx, int) and isinstance(sy, int) and screen.contains(QPoint(sx + 60, sy + 20)):
            x, y = sx, sy
        else:
            x = screen.center().x() - w // 2
            y = screen.top() + 62
        self.setGeometry(x, y, w, h)

    def _collapsed_total_height(self) -> int:
        bar_h = max(COLLAPSED_BAR_H, self._input.height() + 16)
        att_h = 46 if self._attachments else 0
        return SHADOW_PAD * 2 + bar_h + att_h

    def _expanded_total_height(self) -> int:
        return self._collapsed_total_height() + self._drawer_target_h

    def _sync_window_height(self) -> None:
        if self._anim and self._anim.state() == QPropertyAnimation.Running:
            return
        target_h = self._expanded_total_height() if self._drawer_open else self._collapsed_total_height()
        self.resize(self.width(), target_h)
        self.update()

    # === Engine 连接 ===
    def _wire_engine(self) -> None:
        self.engine.status_changed.connect(self._on_engine_status)
        self.engine.delta_received.connect(self._on_delta)
        self.engine.turn_finished.connect(self._on_turn_finished)
        self.engine.error_occurred.connect(self._on_engine_error)

    def _on_engine_status(self, state: str, label: str) -> None:
        self._status_dot.set_state(state, f"灵光引擎 · {label}")
        self._d_status.setText(label)
        self._is_busy = state in ("thinking", "reading", "streaming")
        self._refresh_send_btn()
        self._refresh_followup_send_btn()

        want_scan = state in ("thinking", "reading", "streaming", "warming")
        if want_scan and not self._scan_active:
            self._scan_active = True
            self._scan_timer.start()
        elif not want_scan and self._scan_active:
            self._scan_active = False
            self._scan_timer.stop()
            self.update()

        if self._is_busy:
            self._answer_view.update_status(label)

    def _tick_scan(self) -> None:
        self._scan_phase = (self._scan_phase + 0.022) % 1.0
        self._status_dot.set_phase(self._scan_phase)
        self.update()

    def _on_delta(self, delta: str) -> None:
        self._stream_buffer += delta
        self._stream_dirty = True
        if not self._stream_timer.isActive():
            self._stream_timer.start()

    def _flush_stream_buffer(self) -> None:
        if not self._stream_dirty:
            return
        self._stream_dirty = False
        self._answer_view.update_streaming_markdown(self._stream_buffer)

    def _on_turn_finished(self, meta: Dict) -> None:
        self._stream_timer.stop()
        if self._stream_dirty:
            self._stream_dirty = False
        preset = get_model_preset(self.engine.model_slug)
        enriched = dict(meta)
        enriched["model_short"] = preset["short"]
        self._answer_view.finish_assistant_turn(enriched)
        self._stream_buffer = ""
        if meta.get("status") != "ERROR":
            self._on_engine_status("ready", f"就绪 · {preset['short']}")

    def _on_engine_error(self, msg: str) -> None:
        self.set_drawer_open(True)
        self._answer_view.show_error(msg)

    # === 菜单与交互 ===
    def _update_model_pill(self) -> None:
        preset = get_model_preset(self.engine.model_slug)
        self._model_btn.setText(f"{preset['short']} ▾")

    def _show_model_menu(self) -> None:
        menu = QMenu(self)
        for m in MODEL_PRESETS:
            act = QAction(f"{m['short']}  ·  {m['label']}  ({m['desc']})", menu)
            act.setCheckable(True)
            act.setChecked(m["slug"] == self.engine.model_slug)
            act.triggered.connect(lambda checked=False, slug=m["slug"]: self._switch_model(slug))
            menu.addAction(act)
        pos = self._model_btn.mapToGlobal(QPoint(0, self._model_btn.height() + 6))
        menu.exec_(pos)

    def _show_more_menu(self) -> None:
        menu = QMenu(self)
        theme_label = "切换到浅色外观" if self._theme == "dark" else "切换到深色外观"
        act_theme = QAction(theme_label, menu)
        act_theme.triggered.connect(self.toggle_theme)

        act_new = QAction("新建对话", menu)
        act_new.triggered.connect(self.reset_conversation)

        act_top = QAction("保持窗口置顶", menu)
        act_top.setCheckable(True)
        act_top.setChecked(bool(self.settings.get("always_on_top", True)))
        act_top.triggered.connect(self._toggle_always_on_top)

        act_hide = QAction("隐藏到系统托盘  (Alt+Space)", menu)
        act_hide.triggered.connect(self.hide)

        menu.addAction(act_theme)
        menu.addAction(act_new)
        menu.addAction(act_top)
        menu.addSeparator()
        menu.addAction(act_hide)
        pos = self._btn_more.mapToGlobal(QPoint(-110, self._btn_more.height() + 6))
        menu.exec_(pos)

    def _toggle_always_on_top(self, checked: bool) -> None:
        self.settings["always_on_top"] = checked
        save_settings(self.settings)
        geom = self.geometry()
        flags = Qt.FramelessWindowHint | Qt.Window
        if checked:
            flags |= Qt.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setGeometry(geom)
        self.show()

    def _switch_model(self, slug: str) -> None:
        if slug == self.engine.model_slug:
            return
        self.settings["model"] = slug
        save_settings(self.settings)
        self.engine.reset_conversation(slug)
        self._update_model_pill()
        preset = get_model_preset(slug)
        self._d_status.setText(f"已切换 · {preset['short']}")

    def toggle_theme(self) -> None:
        new_theme = "light" if self._theme == "dark" else "dark"
        self.settings["theme"] = new_theme
        save_settings(self.settings)
        self._apply_theme(new_theme)

    def toggle_drawer(self) -> None:
        self.set_drawer_open(not self._drawer_open)

    def set_drawer_open(self, open_: bool) -> None:
        if self._drawer_open == open_:
            return
        self._drawer_open = open_
        pal = get_palette(self._theme)
        self._btn_expand.setIcon(
            make_icon("chevron_up" if open_ else "chevron_down", pal["icon"], 15)
        )

        start_rect = self.geometry()
        target_h = self._expanded_total_height() if open_ else self._collapsed_total_height()
        target_y = start_rect.y()

        if open_:
            self._drawer.show()
            screen = QApplication.screenAt(start_rect.center()) or QApplication.primaryScreen()
            if screen:
                sg = screen.availableGeometry()
                if target_y + target_h > sg.bottom() - 8:
                    target_y = max(sg.top() + 8, sg.bottom() - target_h - 8)
        end_rect = QRect(start_rect.x(), target_y, start_rect.width(), target_h)

        if self._anim:
            self._anim.stop()
            try:
                self._anim.finished.disconnect()
            except TypeError:
                pass
            self._anim.deleteLater()
        self._anim = QPropertyAnimation(self, b"geometry", self)
        self._anim.setDuration(220)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.setStartValue(start_rect)
        self._anim.setEndValue(end_rect)
        if not open_:
            self._anim.finished.connect(self._on_drawer_closed)
        self._anim.start()

    def _on_drawer_closed(self) -> None:
        if not self._drawer_open:
            self._drawer.hide()
            if self.layout():
                self.layout().activate()
            self.setMinimumHeight(0)
            target_h = self._collapsed_total_height()
            self.setGeometry(self.x(), self.y(), self.width(), target_h)
            self.update()

    def focus_and_show(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()
        self._input.setFocus()

    def toggle_visibility(self) -> None:
        if self.isVisible() and self.isActiveWindow():
            self.hide()
        else:
            self.focus_and_show()

    def reset_conversation(self) -> None:
        self.engine.reset_conversation()
        self._answer_view_clear()

    def _answer_view_clear(self) -> None:
        self._stream_buffer = ""
        self._followup_attachments.clear()
        self._followup_input.clear()
        self._rebuild_att_strip(self._followup_att_strip, self._followup_att_lay, self._followup_attachments, self._remove_followup_attachment)
        self._followup_wrap.hide()
        self._refresh_followup_send_btn()
        self._answer_view.clear_conversation()

    def _on_send_or_stop(self) -> None:
        if self.engine.is_busy:
            self.engine.stop_current_turn()
        else:
            self.submit_question()

    def _on_followup_send_or_stop(self) -> None:
        if self.engine.is_busy:
            self.engine.stop_current_turn()
        else:
            self.submit_followup()

    def submit_question(self, override_text: Optional[str] = None, auto_attachments: Optional[List[Dict]] = None) -> None:
        if self.engine.is_busy:
            self.engine.stop_current_turn()
            return
        text = override_text if override_text is not None else self._input.toPlainText().strip()
        atts = auto_attachments if auto_attachments is not None else list(self._attachments)
        if not text and not atts:
            self._input.setFocus()
            return

        if override_text is None:
            self._input.clear()
        if auto_attachments is None and self._attachments:
            self._attachments.clear()
            self._rebuild_attachment_strip()

        self._refresh_send_btn()
        self.set_drawer_open(True)
        self.focus_and_show()
        self._stream_buffer = ""
        self._answer_view.append_user_turn(text, atts, is_follow_up=False)
        preset = get_model_preset(self.engine.model_slug)
        self._answer_view.start_assistant_turn(f"灵光导师 · {preset['short']}")
        self.engine.send_question(text, atts, is_follow_up=False)

    def _on_follow_up(self, prompt: str) -> None:
        self.submit_followup(override_text=prompt, auto_attachments=[])

    # === 专属追问栏 ===
    def open_followup_bar(self) -> None:
        self.set_drawer_open(True)
        self._followup_wrap.show()
        self._refresh_followup_send_btn()
        self.show()
        self.raise_()
        self.activateWindow()
        self._followup_input.setFocus()

    def close_followup_bar(self) -> None:
        self._followup_wrap.hide()
        self._input.setFocus()

    def submit_followup(
        self,
        override_text: Optional[str] = None,
        auto_attachments: Optional[List[Dict]] = None,
    ) -> None:
        if self.engine.is_busy:
            self.engine.stop_current_turn()
            return
        text = override_text if override_text is not None else self._followup_input.toPlainText().strip()
        atts = auto_attachments if auto_attachments is not None else list(self._followup_attachments)
        if not text and not atts:
            self._followup_input.setFocus()
            return

        if override_text is None:
            self._followup_input.clear()
        if auto_attachments is None and self._followup_attachments:
            self._followup_attachments.clear()
            self._rebuild_att_strip(
                self._followup_att_strip,
                self._followup_att_lay,
                self._followup_attachments,
                self._remove_followup_attachment,
            )

        self._refresh_followup_send_btn()
        self.set_drawer_open(True)
        self._followup_wrap.show()
        self.show()
        self.raise_()
        self.activateWindow()
        self._stream_buffer = ""
        self._answer_view.append_user_turn(text, atts, is_follow_up=True)
        preset = get_model_preset(self.engine.model_slug)
        self._answer_view.start_assistant_turn(f"灵光导师 · {preset['short']}")
        self.engine.send_question(text, atts, is_follow_up=True)
        self._followup_input.setFocus()

    # === 附件管理 ===
    def add_attachment(self, kind: str, path: str, thumb: str = "", duration: float = 0.0) -> None:
        self._attachments.append({
            "kind": kind,
            "path": path,
            "thumb": thumb or (path if kind != "video" else ""),
            "duration": duration,
        })
        self._rebuild_attachment_strip()
        self._refresh_send_btn()
        self._sync_window_height()
        self.focus_and_show()

    def _remove_attachment(self, index: int) -> None:
        if 0 <= index < len(self._attachments):
            self._attachments.pop(index)
            self._rebuild_attachment_strip()
            self._refresh_send_btn()
            self._sync_window_height()

    def add_followup_attachment(self, kind: str, path: str, thumb: str = "", duration: float = 0.0) -> None:
        self._followup_attachments.append({
            "kind": kind,
            "path": path,
            "thumb": thumb or (path if kind != "video" else ""),
            "duration": duration,
        })
        self._rebuild_att_strip(
            self._followup_att_strip,
            self._followup_att_lay,
            self._followup_attachments,
            self._remove_followup_attachment,
        )
        self.open_followup_bar()

    def _remove_followup_attachment(self, index: int) -> None:
        if 0 <= index < len(self._followup_attachments):
            self._followup_attachments.pop(index)
            self._rebuild_att_strip(
                self._followup_att_strip,
                self._followup_att_lay,
                self._followup_attachments,
                self._remove_followup_attachment,
            )
            self._refresh_followup_send_btn()

    def _rebuild_attachment_strip(self) -> None:
        self._rebuild_att_strip(
            self._att_strip,
            self._att_lay,
            self._attachments,
            self._remove_attachment,
        )

    def _rebuild_att_strip(self, strip: QWidget, lay: QHBoxLayout, items: List[Dict], remove_cb) -> None:
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        if not items:
            strip.hide()
            return

        pal = get_palette(self._theme)
        for idx, att in enumerate(items):
            chip = QFrame(strip)
            chip.setObjectName("AttachmentChip")
            cl = QHBoxLayout(chip)
            cl.setContentsMargins(5, 4, 4, 4)
            cl.setSpacing(6)

            thumb_lbl = QLabel(chip)
            thumb_lbl.setFixedSize(28, 28)
            thumb_lbl.setStyleSheet("border-radius:5px; background:rgba(0,0,0,0.18); border:none;")
            preview_path = att.get("thumb") or ""
            if preview_path and os.path.isfile(preview_path):
                pm = QPixmap(preview_path).scaled(28, 28, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                thumb_lbl.setPixmap(pm)
            thumb_lbl.setCursor(Qt.PointingHandCursor)
            if att.get("kind") != "video" and os.path.isfile(att.get("path", "")):
                p = att["path"]
                thumb_lbl.mousePressEvent = lambda e, path=p: self._open_image_preview(path)

            kind = att.get("kind", "screenshot")
            if kind == "video":
                label_txt = f"录屏 {att.get('duration', 0):.0f}s"
            elif kind == "long_screenshot":
                label_txt = f"长截屏 {idx + 1}"
            else:
                label_txt = f"截图 {idx + 1}"

            name_lbl = QLabel(label_txt, chip)
            name_lbl.setObjectName("AttachmentLabel")

            close_btn = QPushButton(chip)
            close_btn.setObjectName("ChipCloseBtn")
            close_btn.setIcon(make_icon("close", pal["muted"], 11))
            close_btn.setIconSize(QSize(11, 11))
            close_btn.setCursor(Qt.PointingHandCursor)
            close_btn.clicked.connect(lambda checked=False, i=idx: remove_cb(i))

            cl.addWidget(thumb_lbl)
            cl.addWidget(name_lbl)
            cl.addWidget(close_btn)
            lay.addWidget(chip)

        lay.addStretch()
        strip.show()

    def _open_image_preview(self, path: str) -> None:
        if path and os.path.isfile(path):
            dlg = _ImagePreviewDialog(path, self)
            dlg.exec_()

    # === 截图 / 长截屏 / 录屏 ===
    def _begin_capture_overlay(self, mode: str) -> None:
        was_visible = self.isVisible()
        self._restore_after_capture = was_visible
        if was_visible:
            self.hide()
        QTimer.singleShot(140, lambda: self._launch_selector(mode))

    def _launch_selector(self, mode: str) -> None:
        sel = RegionSelectorOverlay(mode=mode)
        sel.region_captured.connect(self._on_region_captured)
        sel.cancelled.connect(self._on_capture_cancelled)
        self._active_selector = sel

    def _on_capture_cancelled(self) -> None:
        self._active_selector = None
        is_fu = self._capture_target == "followup"
        self._capture_target = "main"
        if getattr(self, "_restore_after_capture", True):
            self.focus_and_show()
            if is_fu:
                self._followup_wrap.show()
                self._followup_input.setFocus()

    def _on_region_captured(self, payload: Dict) -> None:
        self._active_selector = None
        mode = payload.get("mode")
        action = payload.get("action")
        target = self._capture_target

        if mode == "screenshot":
            self._capture_target = "main"
            if action == "copy":
                self.focus_and_show()
                self._d_status.setText("已复制到剪贴板")
                return
            path = payload.get("path", "")
            att = {"kind": "screenshot", "path": path, "thumb": path, "duration": 0}
            if target == "followup":
                if action == "ask":
                    self.submit_followup(override_text="", auto_attachments=[att])
                else:
                    self.add_followup_attachment("screenshot", path)
            else:
                if action == "ask":
                    self.submit_question(override_text="", auto_attachments=[att])
                else:
                    self.add_attachment("screenshot", path)
            return

        if mode == "long_screenshot":
            ctrl = LongScreenshotController(payload["logical_rect"], payload["phys_rect"], self)
            ctrl.finished.connect(self._on_long_finished)
            ctrl.cancelled.connect(self._on_capture_cancelled)
            self._active_long_ctrl = ctrl
            ctrl.start()
            return

        if mode == "record":
            ctrl = ScreenRecorderController(payload["logical_rect"], payload["phys_rect"], show_hud=True, parent=self)
            ctrl.finished.connect(self._on_record_finished)
            ctrl.failed.connect(self._on_record_failed)
            ctrl.cancelled.connect(self._on_capture_cancelled)
            self._active_rec_ctrl = ctrl
            if not ctrl.start():
                self._capture_target = "main"
                self.focus_and_show()

    def _on_long_finished(self, path: str, auto_ask: bool) -> None:
        self._active_long_ctrl = None
        target = self._capture_target
        self._capture_target = "main"
        att = {"kind": "long_screenshot", "path": path, "thumb": path, "duration": 0}
        if target == "followup":
            if auto_ask:
                self.submit_followup(override_text="", auto_attachments=[att])
            else:
                self.add_followup_attachment("long_screenshot", path)
        else:
            if auto_ask:
                self.submit_question(override_text="", auto_attachments=[att])
            else:
                self.add_attachment("long_screenshot", path)

    def _on_record_finished(self, mp4_path: str, thumb_path: str, duration: float, auto_ask: bool) -> None:
        self._active_rec_ctrl = None
        target = self._capture_target
        self._capture_target = "main"
        att = {"kind": "video", "path": mp4_path, "thumb": thumb_path, "duration": duration}
        if target == "followup":
            if auto_ask:
                self.submit_followup(override_text="", auto_attachments=[att])
            else:
                self.add_followup_attachment("video", mp4_path, thumb=thumb_path, duration=duration)
        else:
            if auto_ask:
                self.submit_question(override_text="", auto_attachments=[att])
            else:
                self.add_attachment("video", mp4_path, thumb=thumb_path, duration=duration)

    def _on_record_failed(self, err: str) -> None:
        self._active_rec_ctrl = None
        self._capture_target = "main"
        self.focus_and_show()
        self.set_drawer_open(True)
        self._answer_view.show_error(err)

    def start_screenshot(self) -> None:
        self._capture_target = "main"
        self._begin_capture_overlay("screenshot")

    def start_long_screenshot(self) -> None:
        self._capture_target = "main"
        self._begin_capture_overlay("long_screenshot")

    def start_recording(self) -> None:
        self._capture_target = "main"
        self._begin_capture_overlay("record")

    def start_followup_screenshot(self) -> None:
        self._capture_target = "followup"
        self._begin_capture_overlay("screenshot")

    def start_followup_long_screenshot(self) -> None:
        self._capture_target = "followup"
        self._begin_capture_overlay("long_screenshot")

    def start_followup_recording(self) -> None:
        self._capture_target = "followup"
        self._begin_capture_overlay("record")

    # === 拖拽与边缘缩放 ===
    def _hit_resize(self, pos: QPoint) -> Optional[str]:
        if not self._drawer_open:
            return None
        r = self.rect().adjusted(SHADOW_PAD, SHADOW_PAD, -SHADOW_PAD, -SHADOW_PAD)
        near_bottom = abs(pos.y() - r.bottom()) <= 10
        near_right = abs(pos.x() - r.right()) <= 14
        if near_bottom and near_right:
            return "corner"
        if near_bottom:
            return "bottom"
        return None

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            rm = self._hit_resize(event.pos())
            if rm:
                self._resize_mode = rm
                self._resize_start_geom = self.geometry()
                self._resize_start_global = event.globalPos()
                return
            self._drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            self._status_dot.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event) -> None:
        if self._resize_mode and self._resize_start_geom and self._resize_start_global:
            delta = event.globalPos() - self._resize_start_global
            g = self._resize_start_geom
            new_w = max(520, min(1160, g.width() + (delta.x() if self._resize_mode == "corner" else 0)))
            min_total_h = self._collapsed_total_height() + 220
            new_h = max(min_total_h, min(920, g.height() + delta.y()))
            self._drawer_target_h = new_h - self._collapsed_total_height()
            self.setGeometry(g.x(), g.y(), new_w, new_h)
            return

        if self._drag_pos is not None and (event.buttons() & Qt.LeftButton):
            self.move(event.globalPos() - self._drag_pos)
            return

        rm = self._hit_resize(event.pos())
        if rm == "corner":
            self.setCursor(Qt.SizeFDiagCursor)
        elif rm == "bottom":
            self.setCursor(Qt.SizeVerCursor)
        else:
            self.setCursor(Qt.ArrowCursor)

    def mouseReleaseEvent(self, event) -> None:
        if self._resize_mode:
            self._resize_mode = None
            self.settings["window_width"] = self.width()
            self.settings["drawer_height"] = self._drawer_target_h
            save_settings(self.settings)
        if self._drag_pos is not None:
            self._drag_pos = None
            self._status_dot.setCursor(Qt.OpenHandCursor)
            self.settings["window_x"] = self.x()
            self.settings["window_y"] = self.y()
            save_settings(self.settings)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            if self._drawer_open:
                self.set_drawer_open(False)
            else:
                self.hide()

    # === 极简实感机身与柔和投影 ===
    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        is_dark = self._theme == "dark"
        body = self.rect().adjusted(SHADOW_PAD, SHADOW_PAD, -SHADOW_PAD, -SHADOW_PAD)

        # 柔和中性多层阴影
        for i in range(SHADOW_PAD, 0, -2):
            alpha = int((SHADOW_PAD - i + 1) * (5.2 if is_dark else 2.6))
            sc = QColor(0, 0, 0, alpha) if is_dark else QColor(24, 24, 27, alpha)
            p.setPen(Qt.NoPen)
            p.setBrush(sc)
            p.drawRoundedRect(
                QRectF(body.adjusted(-i + 2, -i + 3, i - 2, i + 1)),
                CORNER_RADIUS + i * 0.35,
                CORNER_RADIUS + i * 0.35,
            )

        path = QPainterPath()
        path.addRoundedRect(QRectF(body), CORNER_RADIUS, CORNER_RADIUS)

        # 高不透明度暖炭 / 暖纸机身（杜绝背景杂乱文字透底）
        bg_col = QColor(24, 24, 27, 248) if is_dark else QColor(250, 249, 246, 250)
        p.fillPath(path, bg_col)

        # 顶部 1px 精致高光内边
        p.save()
        p.setClipPath(path)
        hi_col = QColor(255, 255, 255, 22) if is_dark else QColor(255, 255, 255, 200)
        p.fillRect(body.left(), body.top(), body.width(), 1, hi_col)

        # 仅在忙碌时显示极细暖陶色单色扫描线（平时完全隐藏）
        if self._scan_active:
            accent = QColor("#D97757") if is_dark else QColor("#C2593A")
            bar_w = body.width() * 0.28
            x0 = body.left() - bar_w + (body.width() + bar_w * 2) * self._scan_phase
            grad = QLinearGradient(x0, body.top(), x0 + bar_w, body.top())
            c_zero = QColor(accent)
            c_zero.setAlpha(0)
            c_mid = QColor(accent)
            c_mid.setAlpha(210)
            grad.setColorAt(0.0, c_zero)
            grad.setColorAt(0.5, c_mid)
            grad.setColorAt(1.0, c_zero)
            p.fillRect(body.left(), body.top(), body.width(), 2, grad)
        p.restore()

        # 1px 克制阳极氧化边框
        border_col = QColor(255, 255, 255, 28) if is_dark else QColor(24, 24, 27, 28)
        p.setPen(QPen(border_col, 1.0))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
