# -*- coding: utf-8 -*-
"""灵光浮窗主界面：Spotlight × Linear × Claude 极简克制工业设计。"""

from __future__ import annotations

import math
import os
import shutil
import subprocess
import threading
import time
from typing import Callable, Dict, List, Optional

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
    QKeySequence,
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
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QShortcut,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.agy_engine import AgyEngine
from src.capture.long_screenshot import LongScreenshotController
from src.capture.region_selector import RegionSelectorOverlay
from src.capture.screen_recorder import ScreenRecorderController
from src.capture.win_utils import (
    compress_image_for_ai,
    extract_video_thumbnail,
    grab_selected_text,
    is_autostart_enabled,
    set_autostart,
)
from src.config import (
    AGY_BIN,
    CAPTURES_DIR,
    DEFAULT_STUDY_MODE,
    MODEL_PRESETS,
    STUDY_MODES,
    get_model_preset,
    get_study_mode,
    save_settings,
)
from src.history_store import HistoryStore
from src.ui.answer_view import AnswerWebView
from src.ui.icons import make_icon
from src.ui.settings_dialog import SettingsDialog
from src.ui.theme import build_window_qss, get_palette

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
VIDEO_EXTS = {".mp4", ".webm", ".mov", ".mkv"}
DOC_EXTS = {
    ".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx",
    ".txt", ".md", ".csv", ".json", ".xml", ".html",
    ".py", ".c", ".cpp", ".h", ".hpp", ".java", ".js", ".ts", ".v", ".sv", ".vhd", ".vhdl", ".sql", ".sh", ".ps1",
}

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
        self._history: List[str] = []
        self._hist_idx: int = -1
        self._hist_draft: str = ""
        self.textChanged.connect(self._adjust_height)

    def push_history(self, text: str) -> None:
        t = (text or "").strip()
        if not t:
            return
        if not self._history or self._history[-1] != t:
            self._history.append(t)
            if len(self._history) > 40:
                self._history.pop(0)
        self._hist_idx = -1
        self._hist_draft = ""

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
        if event.key() == Qt.Key_Up and self._history:
            cur = self.textCursor()
            if cur.blockNumber() == 0:
                if self._hist_idx == -1:
                    self._hist_draft = self.toPlainText()
                    self._hist_idx = len(self._history) - 1
                elif self._hist_idx > 0:
                    self._hist_idx -= 1
                self.setPlainText(self._history[self._hist_idx])
                c = self.textCursor()
                c.movePosition(c.End)
                self.setTextCursor(c)
                return
        if event.key() == Qt.Key_Down and self._hist_idx != -1:
            cur = self.textCursor()
            if cur.blockNumber() == self.document().blockCount() - 1:
                if self._hist_idx < len(self._history) - 1:
                    self._hist_idx += 1
                    self.setPlainText(self._history[self._hist_idx])
                else:
                    self._hist_idx = -1
                    self.setPlainText(self._hist_draft)
                c = self.textCursor()
                c.movePosition(c.End)
                self.setTextCursor(c)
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

    def __init__(
        self,
        settings: Dict,
        engine: AgyEngine,
        on_hotkeys_changed: Optional[Callable[[Dict[str, str]], List[str]]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.settings = settings
        self.engine = engine
        self._on_hotkeys_changed = on_hotkeys_changed
        self._theme = settings.get("theme", "dark")
        self._study_mode = settings.get("study_mode", DEFAULT_STUDY_MODE)
        self._pending_extract_copy = False
        self._drawer_open = False
        self._drawer_target_h = int(settings.get("drawer_height", 450))
        self._attachments: List[Dict] = []
        self._followup_attachments: List[Dict] = []
        self._capture_target: str = "main"
        self._active_selector: Optional[RegionSelectorOverlay] = None
        self._active_long_ctrl: Optional[LongScreenshotController] = None
        self._active_rec_ctrl: Optional[ScreenRecorderController] = None
        self._is_busy = False
        self._drop_hovering = False

        # 贴边自动收起状态
        self._edge_auto_hide = bool(settings.get("edge_auto_hide", True))
        self._docked_edge: Optional[str] = None
        self._is_edge_hidden = False
        self._saved_unhidden_geom: Optional[QRect] = None
        self._edge_anim: Optional[QPropertyAnimation] = None
        self._edge_hide_timer = QTimer(self)
        self._edge_hide_timer.setSingleShot(True)
        self._edge_hide_timer.setInterval(450)
        self._edge_hide_timer.timeout.connect(self._collapse_to_edge)

        # 异步配额查询回调信号（通过 QTimer 在主线程弹窗）
        self._quota_ready_text: Optional[str] = None

        # 本地历史记录、错题收藏与深度重讲上下文
        self.history_store = HistoryStore()
        self._current_session: Optional[Dict] = None
        self._history_starred_only = False
        self._history_open = False
        self._last_turn_payload: Optional[tuple] = None
        self._latest_response_text = ""
        self._needs_reopen_context = False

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
        self.setAcceptDrops(True)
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

        # 学习模式切换器（讲解 / 引导 / 批改 / 精读）
        self._mode_btn = QPushButton(self._top_bar)
        self._mode_btn.setObjectName("ModelBtn")
        self._mode_btn.setCursor(Qt.PointingHandCursor)
        self._mode_btn.setToolTip("切换学习模式：讲解 / 启发引导 / 作业批改 / 外文精读")
        self._mode_btn.clicked.connect(self._show_study_mode_menu)
        self._update_study_mode_pill()
        top_lay.addWidget(self._mode_btn, 0, Qt.AlignVCenter)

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
        dh_lay.setSpacing(6)

        d_title = QLabel("灵光答疑")
        d_title.setObjectName("DrawerTitle")
        self._d_status = QLabel("就绪")
        self._d_status.setObjectName("DrawerStatus")

        self._btn_star = QPushButton(d_head)
        self._btn_star.setObjectName("HeaderIconBtn")
        self._btn_star.setIconSize(QSize(14, 14))
        self._btn_star.setCursor(Qt.PointingHandCursor)
        self._btn_star.setToolTip("收藏到错题本")
        self._btn_star.clicked.connect(self._toggle_current_star)

        self._btn_history = QPushButton(d_head)
        self._btn_history.setObjectName("HeaderIconBtn")
        self._btn_history.setIconSize(QSize(14, 14))
        self._btn_history.setCursor(Qt.PointingHandCursor)
        self._btn_history.setToolTip("历史记录与错题收藏")
        self._btn_history.clicked.connect(self.toggle_history_panel)

        self._btn_export = QPushButton(d_head)
        self._btn_export.setObjectName("HeaderIconBtn")
        self._btn_export.setIconSize(QSize(14, 14))
        self._btn_export.setCursor(Qt.PointingHandCursor)
        self._btn_export.setToolTip("导出当前对话为 Markdown")
        self._btn_export.clicked.connect(self.export_current_markdown)

        btn_new = QPushButton("新对话")
        btn_new.setObjectName("DrawerMiniBtn")
        btn_new.setCursor(Qt.PointingHandCursor)
        btn_new.clicked.connect(self.reset_conversation)

        btn_fold = QPushButton("收起")
        btn_fold.setObjectName("DrawerMiniBtn")
        btn_fold.setCursor(Qt.PointingHandCursor)
        btn_fold.clicked.connect(lambda: self.set_drawer_open(False))

        dh_lay.addWidget(d_title)
        dh_lay.addWidget(self._d_status)
        dh_lay.addStretch()
        dh_lay.addWidget(self._btn_star)
        dh_lay.addWidget(self._btn_history)
        dh_lay.addWidget(self._btn_export)
        dh_lay.addWidget(btn_new)
        dh_lay.addWidget(btn_fold)
        drawer_lay.addWidget(d_head)

        # 抽屉主视图栈：0=对话流，1=历史记录与错题收藏
        self._drawer_stack = QStackedWidget(self._drawer)

        self._answer_view = AnswerWebView(
            theme=self._theme,
            font_size=int(self.settings.get("answer_font_size", 14)),
            parent=self._drawer_stack,
        )
        self._answer_view.follow_up_requested.connect(self._on_follow_up)
        self._answer_view.custom_followup_requested.connect(self.open_followup_bar)
        self._answer_view.deep_retry_requested.connect(self._retry_with_deep_model)
        self._answer_view.image_open_requested.connect(self._open_image_preview)
        self._drawer_stack.addWidget(self._answer_view)

        # 历史与错题面板
        self._history_panel = QWidget(self._drawer_stack)
        self._history_panel.setObjectName("HistoryView")
        hp_lay = QVBoxLayout(self._history_panel)
        hp_lay.setContentsMargins(14, 10, 14, 8)
        hp_lay.setSpacing(8)

        hp_top = QHBoxLayout()
        hp_top.setSpacing(6)
        self._history_search = QLineEdit(self._history_panel)
        self._history_search.setObjectName("HistorySearch")
        self._history_search.setPlaceholderText("搜索历史提问或关键词…")
        self._history_search.textChanged.connect(self._rebuild_history_list)

        self._filter_all = QPushButton("全部", self._history_panel)
        self._filter_all.setObjectName("FilterPill")
        self._filter_all.setProperty("active", "true")
        self._filter_all.setCursor(Qt.PointingHandCursor)
        self._filter_all.clicked.connect(lambda: self._set_history_filter(False))

        self._filter_star = QPushButton("收藏", self._history_panel)
        self._filter_star.setObjectName("FilterPill")
        self._filter_star.setProperty("active", "false")
        self._filter_star.setCursor(Qt.PointingHandCursor)
        self._filter_star.clicked.connect(lambda: self._set_history_filter(True))

        hp_top.addWidget(self._history_search, 1)
        hp_top.addWidget(self._filter_all)
        hp_top.addWidget(self._filter_star)
        hp_lay.addLayout(hp_top)

        self._history_scroll = QScrollArea(self._history_panel)
        self._history_scroll.setObjectName("HistoryScroll")
        self._history_scroll.setWidgetResizable(True)
        self._history_list_w = QWidget()
        self._history_list_w.setObjectName("HistoryList")
        self._history_list_lay = QVBoxLayout(self._history_list_w)
        self._history_list_lay.setContentsMargins(0, 2, 2, 4)
        self._history_list_lay.setSpacing(4)
        self._history_list_lay.addStretch()
        self._history_scroll.setWidget(self._history_list_w)
        hp_lay.addWidget(self._history_scroll, 1)

        self._drawer_stack.addWidget(self._history_panel)
        drawer_lay.addWidget(self._drawer_stack, 1)

        # Ctrl+Shift+C 一键复制最新一条 AI 回答
        self._copy_latest_sc = QShortcut(QKeySequence("Ctrl+Shift+C"), self)
        self._copy_latest_sc.activated.connect(self._copy_latest_response)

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
        self._refresh_header_icons()
        self._refresh_send_btn()
        self._refresh_followup_send_btn()

    def _refresh_header_icons(self) -> None:
        pal = get_palette(self._theme)
        is_starred = bool(self._current_session and self._current_session.get("starred"))
        star_color = pal["accent"] if is_starred else pal["muted"]
        self._btn_star.setIcon(make_icon("star_filled" if is_starred else "star", star_color, 14))
        hist_color = pal["accent"] if self._history_open else pal["muted"]
        self._btn_history.setIcon(make_icon("history", hist_color, 14))
        self._btn_export.setIcon(make_icon("export", pal["muted"], 14))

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
        self._update_study_mode_pill()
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
        resp_text = meta.get("response") or self._stream_buffer or ""
        if resp_text:
            self._latest_response_text = resp_text
        if self._current_session is not None and (resp_text or meta.get("status") == "SUCCESS"):
            self._current_session["model_short"] = preset["short"]
            self._current_session["turns"].append({
                "role": "assistant",
                "text": resp_text,
                "meta": {
                    "duration_seconds": enriched.get("duration_seconds", 0),
                    "model_short": preset["short"],
                    "usage": enriched.get("usage") or {},
                },
            })
            self.history_store.upsert_session(self._current_session)
            self._refresh_header_icons()
        self._answer_view.finish_assistant_turn(enriched)
        self._stream_buffer = ""
        if self._pending_extract_copy:
            self._pending_extract_copy = False
            if meta.get("status") == "SUCCESS" and resp_text.strip():
                QApplication.clipboard().setText(resp_text.strip())
                self._on_engine_status("ready", "已提取并复制到剪贴板")
                return
        if meta.get("status") != "ERROR":
            self._on_engine_status("ready", f"就绪 · {preset['short']}")

    def _on_engine_error(self, msg: str) -> None:
        self.set_drawer_open(True)
        self._answer_view.show_error(msg)

    # === 菜单与交互 ===
    def _update_study_mode_pill(self) -> None:
        mode = get_study_mode(self._study_mode)
        self._mode_btn.setText(f"{mode['short']} ▾")
        pal = get_palette(self._theme)
        if self._study_mode != "explain":
            self._mode_btn.setStyleSheet(f"color: {pal['accent']}; font-weight: 600;")
        else:
            self._mode_btn.setStyleSheet("")

    def _show_study_mode_menu(self) -> None:
        menu = QMenu(self)
        for m in STUDY_MODES:
            act = QAction(f"{m['label']}  ·  {m['desc']}", menu)
            act.setCheckable(True)
            act.setChecked(m["key"] == self._study_mode)
            act.triggered.connect(lambda checked=False, k=m["key"]: self._switch_study_mode(k))
            menu.addAction(act)
        pos = self._mode_btn.mapToGlobal(QPoint(0, self._mode_btn.height() + 6))
        menu.exec_(pos)

    def _switch_study_mode(self, key: str) -> None:
        self._study_mode = key
        self.settings["study_mode"] = key
        save_settings(self.settings)
        self._update_study_mode_pill()
        mode = get_study_mode(key)
        self._d_status.setText(f"模式 · {mode['label']}")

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

        act_hist = QAction("历史记录与错题收藏", menu)
        act_hist.triggered.connect(lambda: (self.set_drawer_open(True), self.toggle_history_panel(True)))

        act_export = QAction("导出当前对话为 Markdown", menu)
        act_export.triggered.connect(self.export_current_markdown)

        act_top = QAction("保持窗口置顶", menu)
        act_top.setCheckable(True)
        act_top.setChecked(bool(self.settings.get("always_on_top", True)))
        act_top.triggered.connect(self._toggle_always_on_top)

        act_auto = QAction("开机自动启动", menu)
        act_auto.setCheckable(True)
        act_auto.setChecked(is_autostart_enabled())
        act_auto.triggered.connect(self._toggle_autostart)

        act_settings = QAction("偏好设置…", menu)
        act_settings.triggered.connect(self.open_settings_dialog)

        act_quota = QAction("查看官方配额", menu)
        act_quota.triggered.connect(self.show_quota_info)

        act_hide = QAction("隐藏到系统托盘  (Alt+Space)", menu)
        act_hide.triggered.connect(self.hide)

        menu.addAction(act_theme)
        menu.addAction(act_new)
        menu.addAction(act_hist)
        menu.addAction(act_export)
        menu.addSeparator()
        menu.addAction(act_settings)
        menu.addAction(act_quota)
        menu.addAction(act_top)
        menu.addAction(act_auto)
        menu.addSeparator()
        menu.addAction(act_hide)
        pos = self._btn_more.mapToGlobal(QPoint(-110, self._btn_more.height() + 6))
        menu.exec_(pos)

    def open_settings_dialog(self) -> None:
        self.focus_and_show()
        dlg = SettingsDialog(self.settings, theme=self._theme, parent=self)
        dlg.font_size_preview.connect(self._answer_view.set_font_size)
        dlg.settings_applied.connect(self._apply_settings_update)
        dlg.exec_()

    def _apply_settings_update(self, payload: Dict) -> None:
        fs = int(payload.get("answer_font_size", 14))
        self.settings["answer_font_size"] = fs
        self._answer_view.set_font_size(fs)

        mode_key = payload.get("study_mode", DEFAULT_STUDY_MODE)
        self._switch_study_mode(mode_key)

        edge_on = bool(payload.get("edge_auto_hide", True))
        self._edge_auto_hide = edge_on
        self.settings["edge_auto_hide"] = edge_on
        if not edge_on and self._is_edge_hidden:
            self._expand_from_edge()

        srv_on = bool(payload.get("use_shared_server", True))
        self.settings["use_shared_server"] = srv_on
        self.engine.set_use_shared_server(srv_on)

        set_autostart(bool(payload.get("autostart", False)))

        new_hks = payload.get("hotkeys")
        if isinstance(new_hks, dict):
            self.settings["hotkeys"] = new_hks
            if self._on_hotkeys_changed:
                failed = self._on_hotkeys_changed(new_hks)
                if failed:
                    self._d_status.setText(f"快捷键被占用：{', '.join(failed)}")
                else:
                    self._d_status.setText("设置已保存并生效")
        save_settings(self.settings)

    def show_quota_info(self) -> None:
        self.set_drawer_open(True)
        self._d_status.setText("正在查询官方配额…")

        def _fetch():
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                res = subprocess.run(
                    [AGY_BIN, "usage"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=12, creationflags=flags,
                )
                txt = (res.stdout or res.stderr or "").strip() or "未能获取配额信息"
            except Exception as exc:
                txt = f"查询配额失败：{exc}"
            self._quota_ready_text = txt
            QTimer.singleShot(0, self._display_quota_result)

        threading.Thread(target=_fetch, daemon=True).start()

    def _display_quota_result(self) -> None:
        txt = self._quota_ready_text or ""
        self._quota_ready_text = None
        if not txt:
            return
        self._d_status.setText("配额已更新")
        self._answer_view.append_user_turn("查看官方模型配额", [], is_follow_up=False)
        self._answer_view.start_assistant_turn("Antigravity 配额")
        self._answer_view.finish_assistant_turn({
            "status": "SUCCESS",
            "response": f"```text\n{txt}\n```",
            "duration_seconds": 0,
            "model_short": "本地查询",
            "usage": {},
        })

    def _toggle_autostart(self, checked: bool) -> None:
        ok = set_autostart(checked)
        if ok:
            self._d_status.setText("已开启开机自启" if checked else "已关闭开机自启")
        else:
            self._d_status.setText("设置开机自启失败")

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
        if self._is_edge_hidden:
            self._expand_from_edge()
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
        self._current_session = None
        self._last_turn_payload = None
        self._latest_response_text = ""
        self._needs_reopen_context = False
        if self._history_open:
            self.toggle_history_panel(False)
        self._answer_view_clear()
        self._refresh_header_icons()

    def _answer_view_clear(self) -> None:
        self._stream_buffer = ""
        self._followup_attachments.clear()
        self._followup_input.clear()
        self._rebuild_att_strip(self._followup_att_strip, self._followup_att_lay, self._followup_attachments, self._remove_followup_attachment)
        self._followup_wrap.hide()
        self._refresh_followup_send_btn()
        self._answer_view.clear_conversation()

    def _ensure_session(self) -> Dict:
        if self._current_session is None:
            preset = get_model_preset(self.engine.model_slug)
            self._current_session = HistoryStore.new_session(model_short=preset["short"])
        return self._current_session

    def _copy_latest_response(self) -> None:
        if self._latest_response_text:
            QApplication.clipboard().setText(self._latest_response_text)
            self._d_status.setText("已复制最新回答")
        else:
            self._d_status.setText("暂无可复制回答")

    def _toggle_current_star(self) -> None:
        if self._current_session is None or not self._current_session.get("turns"):
            self._d_status.setText("暂无可收藏内容")
            return
        self.history_store.upsert_session(self._current_session)
        starred = self.history_store.toggle_star(self._current_session["id"])
        self._current_session["starred"] = starred
        self._refresh_header_icons()
        self._d_status.setText("已加入错题收藏" if starred else "已取消收藏")
        if self._history_open:
            self._rebuild_history_list()

    def export_current_markdown(self) -> None:
        if self._current_session is None or not self._current_session.get("turns"):
            self._d_status.setText("暂无可导出对话")
            return
        safe_title = "".join(c for c in (self._current_session.get("title") or "灵光答疑") if c not in r'\/:*?"<>|').strip()[:32] or "灵光答疑"
        default_name = os.path.join(os.path.expanduser(r"~\Desktop"), f"{safe_title}.md")
        out_path, _ = QFileDialog.getSaveFileName(self, "导出对话为 Markdown", default_name, "Markdown (*.md)")
        if not out_path:
            return
        try:
            md = HistoryStore.export_session_markdown(self._current_session)
            with open(out_path, "w", encoding="utf-8") as f:
                f.write(md)
            self._d_status.setText("已导出 Markdown")
        except Exception:
            self._d_status.setText("导出失败")

    # === 历史记录与错题面板 ===
    def toggle_history_panel(self, force: Optional[bool] = None) -> None:
        target = (not self._history_open) if force is None else bool(force)
        self._history_open = target
        if target:
            self.set_drawer_open(True)
            self._followup_wrap.hide()
            self._rebuild_history_list()
            self._drawer_stack.setCurrentWidget(self._history_panel)
            self._history_search.setFocus()
        else:
            self._drawer_stack.setCurrentWidget(self._answer_view)
        self._refresh_header_icons()

    def _set_history_filter(self, starred_only: bool) -> None:
        self._history_starred_only = starred_only
        self._filter_all.setProperty("active", "false" if starred_only else "true")
        self._filter_star.setProperty("active", "true" if starred_only else "false")
        for b in (self._filter_all, self._filter_star):
            b.style().unpolish(b)
            b.style().polish(b)
        self._rebuild_history_list()

    def _rebuild_history_list(self) -> None:
        while self._history_list_lay.count():
            item = self._history_list_lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        sessions = self.history_store.list_sessions(
            query=self._history_search.text(),
            starred_only=self._history_starred_only,
        )
        if not sessions:
            empty = QLabel("还没有匹配的收藏错题" if self._history_starred_only else "暂无历史提问记录")
            empty.setObjectName("HistoryEmpty")
            empty.setAlignment(Qt.AlignCenter)
            empty.setContentsMargins(0, 48, 0, 48)
            self._history_list_lay.addWidget(empty)
            self._history_list_lay.addStretch()
            return

        pal = get_palette(self._theme)
        for s in sessions:
            sid = s["id"]
            row = QFrame(self._history_list_w)
            row.setObjectName("HistoryItem")
            row.setCursor(Qt.PointingHandCursor)
            rl = QHBoxLayout(row)
            rl.setContentsMargins(10, 7, 8, 7)
            rl.setSpacing(8)

            text_col = QVBoxLayout()
            text_col.setSpacing(2)
            title_lbl = QLabel(s.get("title") or "未命名提问", row)
            title_lbl.setObjectName("HistoryTitle")
            turn_count = max(1, sum(1 for t in (s.get("turns") or []) if t.get("role") == "user"))
            meta_lbl = QLabel(f"{s.get('updated_at', '')} · {turn_count} 轮 · {s.get('model_short', '极速')}", row)
            meta_lbl.setObjectName("HistoryMeta")
            text_col.addWidget(title_lbl)
            text_col.addWidget(meta_lbl)
            rl.addLayout(text_col, 1)

            star_btn = QPushButton(row)
            star_btn.setObjectName("HeaderIconBtn")
            is_s = bool(s.get("starred"))
            star_btn.setIcon(make_icon("star_filled" if is_s else "star", pal["accent"] if is_s else pal["muted"], 13))
            star_btn.setIconSize(QSize(13, 13))
            star_btn.setCursor(Qt.PointingHandCursor)
            star_btn.clicked.connect(lambda checked=False, _id=sid: self._toggle_history_item_star(_id))

            del_btn = QPushButton(row)
            del_btn.setObjectName("HeaderIconBtn")
            del_btn.setIcon(make_icon("close", pal["muted"], 12))
            del_btn.setIconSize(QSize(12, 12))
            del_btn.setCursor(Qt.PointingHandCursor)
            del_btn.clicked.connect(lambda checked=False, _id=sid: self._delete_history_item(_id))

            rl.addWidget(star_btn)
            rl.addWidget(del_btn)
            row.mousePressEvent = lambda e, _id=sid: self._open_history_session(_id)
            self._history_list_lay.addWidget(row)

        self._history_list_lay.addStretch()

    def _toggle_history_item_star(self, sid: str) -> None:
        starred = self.history_store.toggle_star(sid)
        if self._current_session and self._current_session.get("id") == sid:
            self._current_session["starred"] = starred
            self._refresh_header_icons()
        self._rebuild_history_list()

    def _delete_history_item(self, sid: str) -> None:
        self.history_store.delete_session(sid)
        if self._current_session and self._current_session.get("id") == sid:
            self._current_session = None
            self._refresh_header_icons()
        self._rebuild_history_list()

    def _open_history_session(self, sid: str) -> None:
        s = self.history_store.get_session(sid)
        if not s:
            return
        self._current_session = dict(s)
        self._current_session["turns"] = list(s.get("turns") or [])
        self._needs_reopen_context = True
        turns = self._current_session["turns"]
        # 记录最新一条 AI 回复用于 Ctrl+Shift+C
        self._latest_response_text = ""
        for t in reversed(turns):
            if t.get("role") == "assistant" and t.get("text"):
                self._latest_response_text = t["text"]
                break
        self._last_turn_payload = None
        for t in reversed(turns):
            if t.get("role") == "user":
                self._last_turn_payload = (t.get("text", ""), list(t.get("attachments") or []), bool(t.get("is_follow_up")))
                break
        self._drawer_stack.setCurrentWidget(self._answer_view)
        self._history_open = False
        self._answer_view.load_session(turns)
        self._refresh_header_icons()

    def _build_reopen_context_prefix(self) -> str:
        if not self._needs_reopen_context or not self._current_session:
            return ""
        self._needs_reopen_context = False
        parts = []
        for t in (self._current_session.get("turns") or [])[-4:]:
            role = "学生之前问" if t.get("role") == "user" else "导师之前答"
            txt = (t.get("text") or "").strip().replace("\n", " ")[:260]
            if txt:
                parts.append(f"{role}：{txt}")
        if not parts:
            return ""
        return "【接续历史对话上下文】\n" + "\n".join(parts) + "\n\n"

    def _retry_with_deep_model(self) -> None:
        if not self._last_turn_payload or self.engine.is_busy:
            return
        text, atts, is_fu = self._last_turn_payload
        deep_slug = "gemini-4-carbon-medium"
        self.engine.reset_conversation(deep_slug)
        self._update_model_pill()
        if is_fu:
            self.submit_followup(override_text=text, auto_attachments=atts)
        else:
            self.submit_question(override_text=text, auto_attachments=atts)

    def explain_selection(self) -> None:
        """全局 Alt+E 划词秒答。"""
        selected = grab_selected_text()
        if not selected:
            self.focus_and_show()
            self._d_status.setText("请先选中文字再按 Alt+E")
            return
        prompt = f"请用学生好理解的方式解释下面这段内容：\n\n{selected}"
        self.submit_question(override_text=prompt, auto_attachments=[])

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

    def submit_question(
        self,
        override_text: Optional[str] = None,
        auto_attachments: Optional[List[Dict]] = None,
        is_extract: bool = False,
    ) -> None:
        if self.engine.is_busy:
            self.engine.stop_current_turn()
            return
        text = override_text if override_text is not None else self._input.toPlainText().strip()
        atts = auto_attachments if auto_attachments is not None else list(self._attachments)
        if not text and not atts:
            self._input.setFocus()
            return

        if override_text is None:
            self._input.push_history(text)
            self._input.clear()
        if auto_attachments is None and self._attachments:
            self._attachments.clear()
            self._rebuild_attachment_strip()

        if self._history_open:
            self.toggle_history_panel(False)

        self._pending_extract_copy = bool(is_extract)
        preset = get_model_preset(self.engine.model_slug)
        mode_obj = get_study_mode(self._study_mode)
        display_user_text = text if text else ("提取图中文字与公式" if is_extract else "")
        self._current_session = HistoryStore.new_session(model_short=preset["short"])
        self._current_session["turns"].append({
            "role": "user",
            "text": display_user_text,
            "attachments": atts,
            "is_follow_up": False,
        })
        self._needs_reopen_context = False
        self._last_turn_payload = (text, atts, False)

        self._refresh_send_btn()
        self._refresh_header_icons()
        self.set_drawer_open(True)
        self.focus_and_show()
        self._stream_buffer = ""
        self._answer_view.append_user_turn(display_user_text, atts, is_follow_up=False)
        head_tag = "公式提取" if is_extract else (mode_obj["short"] if self._study_mode != "explain" else preset["short"])
        self._answer_view.start_assistant_turn(f"灵光导师 · {head_tag}")
        self.engine.send_question(
            text,
            atts,
            is_follow_up=False,
            study_mode=self._study_mode,
            is_extract=is_extract,
        )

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
            self._followup_input.push_history(text)
            self._followup_input.clear()
        if auto_attachments is None and self._followup_attachments:
            self._followup_attachments.clear()
            self._rebuild_att_strip(
                self._followup_att_strip,
                self._followup_att_lay,
                self._followup_attachments,
                self._remove_followup_attachment,
            )

        if self._history_open:
            self.toggle_history_panel(False)

        ctx_prefix = self._build_reopen_context_prefix()
        sess = self._ensure_session()
        sess["turns"].append({
            "role": "user",
            "text": text,
            "attachments": atts,
            "is_follow_up": True,
        })
        self._last_turn_payload = (text, atts, True)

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
        self.engine.send_question(ctx_prefix + text, atts, is_follow_up=True)
        self._followup_input.setFocus()

    # === 附件管理 ===
    def add_attachment(self, kind: str, path: str, thumb: str = "", duration: float = 0.0, name: str = "") -> None:
        self._attachments.append({
            "kind": kind,
            "path": path,
            "name": name or os.path.basename(path),
            "thumb": thumb or (path if kind not in ("video", "file") else ""),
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

    def add_followup_attachment(self, kind: str, path: str, thumb: str = "", duration: float = 0.0, name: str = "") -> None:
        self._followup_attachments.append({
            "kind": kind,
            "path": path,
            "name": name or os.path.basename(path),
            "thumb": thumb or (path if kind not in ("video", "file") else ""),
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
            thumb_lbl.setAlignment(Qt.AlignCenter)
            thumb_lbl.setStyleSheet("border-radius:5px; background:rgba(0,0,0,0.18); border:none;")
            kind = att.get("kind", "screenshot")
            preview_path = att.get("thumb") or ""
            if kind == "file":
                thumb_lbl.setPixmap(make_icon("file", pal["text_secondary"], 15).pixmap(15, 15))
            elif preview_path and os.path.isfile(preview_path):
                pm = QPixmap(preview_path).scaled(28, 28, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                thumb_lbl.setPixmap(pm)
            thumb_lbl.setCursor(Qt.PointingHandCursor)
            if kind not in ("video", "file") and os.path.isfile(att.get("path", "")):
                p = att["path"]
                thumb_lbl.mousePressEvent = lambda e, path=p: self._open_image_preview(path)

            if kind == "video":
                label_txt = f"录屏 {att.get('duration', 0):.0f}s"
            elif kind == "long_screenshot":
                label_txt = f"长截屏 {idx + 1}"
            elif kind == "file":
                raw_name = att.get("name") or os.path.basename(att.get("path", ""))
                label_txt = raw_name[:16] + ("…" if len(raw_name) > 16 else "")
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
            if action == "extract":
                self.submit_question(override_text="", auto_attachments=[att], is_extract=True)
                return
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

    # === 拖拽上传图片 / 视频 / 文档 / 代码 ===
    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    ext = os.path.splitext(url.toLocalFile())[1].lower()
                    if ext in IMAGE_EXTS or ext in VIDEO_EXTS or ext in DOC_EXTS:
                        event.acceptProposedAction()
                        self._drop_hovering = True
                        self.update()
                        return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:
        if self._drop_hovering:
            self._drop_hovering = False
            self.update()

    def dropEvent(self, event) -> None:
        self._drop_hovering = False
        self.update()
        to_followup = self._followup_wrap.isVisible() and self._drawer_open
        added = 0
        for url in event.mimeData().urls():
            if not url.isLocalFile():
                continue
            src = url.toLocalFile()
            if not os.path.isfile(src):
                continue
            orig_name = os.path.basename(src)
            ext = os.path.splitext(orig_name)[1].lower()
            ts = time.strftime("%Y%m%d_%H%M%S")
            safe_name = "".join(c for c in orig_name if c not in r'\/:*?"<>|')[:48]
            dst = str(CAPTURES_DIR / f"drop_{ts}_{safe_name}")
            if ext in IMAGE_EXTS:
                try:
                    from PIL import Image
                    with Image.open(src) as im:
                        compress_image_for_ai(im, dst, max_width=1920)
                except Exception:
                    shutil.copy2(src, dst)
                if to_followup:
                    self.add_followup_attachment("screenshot", dst, name=orig_name)
                else:
                    self.add_attachment("screenshot", dst, name=orig_name)
                added += 1
            elif ext in VIDEO_EXTS:
                shutil.copy2(src, dst)
                thumb_p = dst + "_thumb.png"
                thumb, dur = extract_video_thumbnail(dst, thumb_p)
                if to_followup:
                    self.add_followup_attachment("video", dst, thumb=thumb, duration=dur, name=orig_name)
                else:
                    self.add_attachment("video", dst, thumb=thumb, duration=dur, name=orig_name)
                added += 1
            elif ext in DOC_EXTS:
                shutil.copy2(src, dst)
                if to_followup:
                    self.add_followup_attachment("file", dst, name=orig_name)
                else:
                    self.add_attachment("file", dst, name=orig_name)
                added += 1
        if added:
            event.acceptProposedAction()

    # === 贴边自动收起（边缘微胶囊） ===
    def enterEvent(self, event) -> None:
        self._edge_hide_timer.stop()
        if self._is_edge_hidden:
            self._expand_from_edge()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        if (
            self._edge_auto_hide
            and self._docked_edge
            and not self._drawer_open
            and not self._is_busy
            and not self._is_edge_hidden
            and not self._input.toPlainText().strip()
            and not self._attachments
            and self._drag_pos is None
        ):
            self._edge_hide_timer.start()
        super().leaveEvent(event)

    def _collapse_to_edge(self) -> None:
        if not self._docked_edge or self._drawer_open or self._is_busy or self._is_edge_hidden:
            return
        if self.geometry().contains(QApplication.desktop().cursor().pos()):
            return
        self._saved_unhidden_geom = self.geometry()
        self._is_edge_hidden = True
        self._top_bar.hide()
        self._att_strip.hide()
        self.setMinimumWidth(16)
        self.setMinimumHeight(16)

        screen = QApplication.screenAt(self.geometry().center()) or QApplication.primaryScreen()
        sg = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)
        g = self._saved_unhidden_geom
        if self._docked_edge == "top":
            pw, ph = 136, 18
            target = QRect(g.center().x() - pw // 2, sg.top() - 4, pw, ph)
        elif self._docked_edge == "left":
            pw, ph = 18, 104
            target = QRect(sg.left() - 4, g.center().y() - ph // 2, pw, ph)
        else:
            pw, ph = 18, 104
            target = QRect(sg.right() - pw + 4, g.center().y() - ph // 2, pw, ph)

        self.setGeometry(target)
        self.update()

    def _expand_from_edge(self) -> None:
        if not self._is_edge_hidden:
            return
        self._is_edge_hidden = False
        self.setMinimumWidth(520)
        target = self._saved_unhidden_geom
        if target is not None:
            self.setGeometry(target)
        self._top_bar.show()
        if self._attachments:
            self._att_strip.show()
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if self._resize_mode:
            self._resize_mode = None
            self.settings["window_width"] = self.width()
            self.settings["drawer_height"] = self._drawer_target_h
            save_settings(self.settings)
        if self._drag_pos is not None:
            self._drag_pos = None
            self._status_dot.setCursor(Qt.OpenHandCursor)
            # 顶部/左/右边缘轻磁吸与防跑出屏幕边界
            screen = QApplication.screenAt(self.geometry().center()) or QApplication.primaryScreen()
            if screen:
                sg = screen.availableGeometry()
                nx, ny = self.x(), self.y()
                docked: Optional[str] = None
                if not self._drawer_open and self._edge_auto_hide:
                    if abs(ny - sg.top()) <= 14:
                        ny = sg.top()
                        docked = "top"
                    elif abs(nx - sg.left()) <= 14:
                        nx = sg.left()
                        docked = "left"
                    elif abs((nx + self.width()) - sg.right()) <= 14:
                        nx = sg.right() - self.width()
                        docked = "right"
                elif abs(ny - sg.top()) <= 16:
                    ny = sg.top() + 8
                nx = max(sg.left(), min(sg.right() - self.width(), nx))
                ny = max(sg.top(), min(sg.bottom() - COLLAPSED_BAR_H - SHADOW_PAD * 2, ny))
                self._docked_edge = docked
                if (nx, ny) != (self.x(), self.y()):
                    self.move(nx, ny)
            self.settings["window_x"] = self.x()
            self.settings["window_y"] = self.y()
            save_settings(self.settings)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            if self._history_open:
                self.toggle_history_panel(False)
            elif self._followup_wrap.isVisible():
                self.close_followup_bar()
            elif self._drawer_open:
                self.set_drawer_open(False)
            else:
                self.hide()

    # === 极简实感机身与柔和投影（支持贴边微胶囊态） ===
    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        is_dark = self._theme == "dark"

        if self._is_edge_hidden:
            pill = QRectF(self.rect()).adjusted(2, 2, -2, -2)
            bg_col = QColor(24, 24, 27, 236) if is_dark else QColor(250, 249, 246, 244)
            bd_col = QColor(255, 255, 255, 42) if is_dark else QColor(24, 24, 27, 36)
            p.setBrush(bg_col)
            p.setPen(QPen(bd_col, 1.0))
            p.drawRoundedRect(pill, 7.0, 7.0)
            grip_col = QColor("#D97757") if is_dark else QColor("#C2593A")
            p.setPen(Qt.NoPen)
            p.setBrush(grip_col)
            if self._docked_edge == "top":
                p.drawRoundedRect(QRectF(pill.center().x() - 22, pill.center().y() - 1.5, 44, 3), 1.5, 1.5)
            else:
                p.drawRoundedRect(QRectF(pill.center().x() - 1.5, pill.center().y() - 18, 3, 36), 1.5, 1.5)
            return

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

        # 1px 克制阳极氧化边框（拖入文件时切换暖陶色虚线高亮）
        if self._drop_hovering:
            accent = QColor("#D97757") if is_dark else QColor("#C2593A")
            p.setPen(QPen(accent, 1.8, Qt.DashLine))
        else:
            border_col = QColor(255, 255, 255, 28) if is_dark else QColor(24, 24, 27, 28)
            p.setPen(QPen(border_col, 1.0))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
