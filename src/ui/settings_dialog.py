# -*- coding: utf-8 -*-
"""灵光浮窗偏好设置对话框（字体大小实时预览、学习模式、贴边自动收起、共享加速与全局快捷键）。"""

from __future__ import annotations

from typing import Dict, Optional

from PyQt5.QtCore import QPoint, QRectF, QSize, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from src.capture.win_utils import is_autostart_enabled
from src.config import DEFAULT_HOTKEYS, STUDY_MODES
from src.ui.icons import make_icon
from src.ui.theme import get_palette
from src.ui.tray import parse_hotkey_string

SHADOW_PAD = 10

HOTKEY_LABELS = [
    ("toggle", "显示 / 隐藏悬浮窗"),
    ("screenshot", "快速截图答疑"),
    ("explain_selection", "划词秒答"),
    ("long_screenshot", "滚动长截屏"),
    ("record", "区域 / 全屏录屏"),
]

_QT_KEY_NAMES = {
    Qt.Key_Space: "Space",
    Qt.Key_Return: "Return",
    Qt.Key_Enter: "Enter",
    Qt.Key_Tab: "Tab",
    Qt.Key_Backspace: "Backspace",
    Qt.Key_Delete: "Delete",
    Qt.Key_Insert: "Insert",
    Qt.Key_Home: "Home",
    Qt.Key_End: "End",
    Qt.Key_PageUp: "PgUp",
    Qt.Key_PageDown: "PgDn",
    Qt.Key_Up: "Up",
    Qt.Key_Down: "Down",
    Qt.Key_Left: "Left",
    Qt.Key_Right: "Right",
}


class _HotkeyCaptureEdit(QLineEdit):
    """点击后直接按下组合键即可录入的极简快捷键输入框。"""

    def __init__(self, initial: str, parent=None):
        super().__init__(parent)
        self.setObjectName("HotkeyEdit")
        self.setReadOnly(True)
        self.setAlignment(Qt.AlignCenter)
        self.setText(initial)
        self.setPlaceholderText("按下组合键…")
        self.setCursor(Qt.PointingHandCursor)

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key in (Qt.Key_Control, Qt.Key_Shift, Qt.Key_Alt, Qt.Key_Meta, Qt.Key_AltGr):
            return
        if key == Qt.Key_Escape:
            self.clearFocus()
            return
        mods = event.modifiers()
        parts = []
        if mods & Qt.ControlModifier:
            parts.append("Ctrl")
        if mods & Qt.AltModifier:
            parts.append("Alt")
        if mods & Qt.ShiftModifier:
            parts.append("Shift")
        if not parts:
            return
        if key in _QT_KEY_NAMES:
            key_name = _QT_KEY_NAMES[key]
        elif Qt.Key_F1 <= key <= Qt.Key_F12:
            key_name = f"F{key - Qt.Key_F1 + 1}"
        elif Qt.Key_A <= key <= Qt.Key_Z:
            key_name = chr(key)
        elif Qt.Key_0 <= key <= Qt.Key_9:
            key_name = chr(key)
        else:
            return
        combo = "+".join(parts + [key_name])
        if parse_hotkey_string(combo):
            self.setText(combo)
            self.clearFocus()


class SettingsDialog(QDialog):
    """与主浮窗同源的极简无边框偏好设置面板。"""

    font_size_preview = pyqtSignal(int)
    settings_applied = pyqtSignal(dict)

    def __init__(self, settings: Dict, theme: str = "dark", parent=None):
        super().__init__(parent)
        self._settings = dict(settings)
        self._theme = theme
        self._orig_font_size = int(settings.get("answer_font_size", 14))
        self._drag_pos: Optional[QPoint] = None
        self._hk_edits: Dict[str, _HotkeyCaptureEdit] = {}

        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setFixedWidth(440)

        self._build_ui()
        self._apply_qss()

    def _build_ui(self) -> None:
        pal = get_palette(self._theme)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(SHADOW_PAD + 18, SHADOW_PAD + 14, SHADOW_PAD + 18, SHADOW_PAD + 16)
        outer.setSpacing(12)

        # 标题栏
        head = QHBoxLayout()
        title = QLabel("偏好设置")
        title.setObjectName("DlgTitle")
        close_btn = QPushButton()
        close_btn.setObjectName("CloseBtn")
        close_btn.setIcon(make_icon("close", pal["muted"], 14))
        close_btn.setIconSize(QSize(14, 14))
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self._on_cancel)
        head.addWidget(title)
        head.addStretch()
        head.addWidget(close_btn)
        outer.addLayout(head)

        outer.addWidget(self._divider())

        # === 外观与阅读 ===
        outer.addWidget(self._sec_label("外观与阅读"))

        fs_row = QHBoxLayout()
        fs_lbl = QLabel("回答字号")
        fs_lbl.setObjectName("FieldLabel")
        self._fs_slider = QSlider(Qt.Horizontal)
        self._fs_slider.setRange(12, 18)
        self._fs_slider.setValue(self._orig_font_size)
        self._fs_slider.setCursor(Qt.PointingHandCursor)
        self._fs_val = QLabel(f"{self._orig_font_size} px")
        self._fs_val.setObjectName("MetaLabel")
        self._fs_val.setFixedWidth(38)
        self._fs_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._fs_slider.valueChanged.connect(self._on_font_changed)
        fs_row.addWidget(fs_lbl)
        fs_row.addWidget(self._fs_slider, 1)
        fs_row.addWidget(self._fs_val)
        outer.addLayout(fs_row)

        mode_row = QHBoxLayout()
        mode_lbl = QLabel("默认学习模式")
        mode_lbl.setObjectName("FieldLabel")
        self._mode_combo = QComboBox()
        self._mode_combo.setObjectName("ModeCombo")
        cur_mode = self._settings.get("study_mode", "explain")
        cur_idx = 0
        for idx, m in enumerate(STUDY_MODES):
            self._mode_combo.addItem(f"{m['label']}（{m['short']}）", m["key"])
            if m["key"] == cur_mode:
                cur_idx = idx
        self._mode_combo.setCurrentIndex(cur_idx)
        mode_row.addWidget(mode_lbl)
        mode_row.addStretch()
        mode_row.addWidget(self._mode_combo, 1)
        outer.addLayout(mode_row)

        outer.addWidget(self._divider())

        # === 桌面与引擎 ===
        outer.addWidget(self._sec_label("桌面与引擎"))

        self._chk_edge = QCheckBox("贴边自动收起（拖到屏幕顶/左/右边缘时缩成微胶囊）")
        self._chk_edge.setChecked(bool(self._settings.get("edge_auto_hide", True)))
        outer.addWidget(self._chk_edge)

        self._chk_server = QCheckBox("启用后台预热池加速（新对话与中断重试秒级切换，零额外额度）")
        self._chk_server.setChecked(bool(self._settings.get("use_shared_server", True)))
        outer.addWidget(self._chk_server)

        self._chk_autostart = QCheckBox("随 Windows 开机自动启动")
        self._chk_autostart.setChecked(is_autostart_enabled())
        outer.addWidget(self._chk_autostart)

        outer.addWidget(self._divider())

        # === 全局快捷键 ===
        hk_head = QHBoxLayout()
        hk_head.addWidget(self._sec_label("全局快捷键（点击输入框后直接按键）"))
        hk_head.addStretch()
        btn_reset_hk = QPushButton("恢复默认")
        btn_reset_hk.setObjectName("GhostBtn")
        btn_reset_hk.setCursor(Qt.PointingHandCursor)
        btn_reset_hk.clicked.connect(self._reset_hotkeys)
        hk_head.addWidget(btn_reset_hk)
        outer.addLayout(hk_head)

        cur_hks = dict(DEFAULT_HOTKEYS)
        if isinstance(self._settings.get("hotkeys"), dict):
            cur_hks.update(self._settings["hotkeys"])

        for key, label in HOTKEY_LABELS:
            row = QHBoxLayout()
            lbl = QLabel(label)
            lbl.setObjectName("FieldLabel")
            edit = _HotkeyCaptureEdit(cur_hks.get(key, DEFAULT_HOTKEYS[key]))
            edit.setFixedWidth(136)
            self._hk_edits[key] = edit
            row.addWidget(lbl)
            row.addStretch()
            row.addWidget(edit)
            outer.addLayout(row)

        self._hint_lbl = QLabel("")
        self._hint_lbl.setObjectName("ErrHint")
        self._hint_lbl.hide()
        outer.addWidget(self._hint_lbl)

        # 底部操作栏
        outer.addSpacing(4)
        foot = QHBoxLayout()
        foot.addStretch()
        btn_cancel = QPushButton("取消")
        btn_cancel.setObjectName("SecondaryBtn")
        btn_cancel.setCursor(Qt.PointingHandCursor)
        btn_cancel.clicked.connect(self._on_cancel)
        btn_save = QPushButton("保存并生效")
        btn_save.setObjectName("PrimaryBtn")
        btn_save.setCursor(Qt.PointingHandCursor)
        btn_save.clicked.connect(self._on_save)
        foot.addWidget(btn_cancel)
        foot.addWidget(btn_save)
        outer.addLayout(foot)

    def _divider(self) -> QFrame:
        f = QFrame()
        f.setObjectName("DlgDiv")
        f.setFixedHeight(1)
        return f

    def _sec_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("SecLabel")
        return lbl

    def _apply_qss(self) -> None:
        p = get_palette(self._theme)
        self.setStyleSheet(f"""
        QDialog {{ background: transparent; }}
        QWidget {{
            font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
            color: {p['text']};
        }}
        QLabel#DlgTitle {{
            font-size: 14px;
            font-weight: 600;
            color: {p['text']};
        }}
        QLabel#SecLabel {{
            font-size: 11px;
            font-weight: 600;
            color: {p['muted']};
        }}
        QLabel#FieldLabel {{
            font-size: 12px;
            color: {p['text_secondary']};
        }}
        QLabel#MetaLabel {{
            font-size: 12px;
            color: {p['muted']};
            font-family: "Consolas", monospace;
        }}
        QLabel#ErrHint {{
            font-size: 11px;
            color: {p['danger']};
        }}
        QFrame#DlgDiv {{
            background-color: {p['divider']};
            border: none;
        }}
        QCheckBox {{
            font-size: 12px;
            color: {p['text_secondary']};
            spacing: 7px;
        }}
        QSlider::groove:horizontal {{
            height: 3px;
            background: {p['chip_border']};
            border-radius: 2px;
        }}
        QSlider::sub-page:horizontal {{
            background: {p['accent']};
            border-radius: 2px;
        }}
        QSlider::handle:horizontal {{
            width: 14px;
            height: 14px;
            margin: -6px 0;
            border-radius: 7px;
            background: {p['send_active_bg']};
            border: 1px solid {p['divider']};
        }}
        QComboBox#ModeCombo {{
            background: {p['chip_bg']};
            color: {p['text']};
            border: 1px solid {p['chip_border']};
            border-radius: 7px;
            padding: 4px 10px;
            font-size: 12px;
            min-width: 240px;
        }}
        QComboBox#ModeCombo QAbstractItemView {{
            background: {p['menu_bg']};
            color: {p['text']};
            border: 1px solid {p['menu_border']};
            selection-background-color: {p['menu_hover']};
        }}
        QLineEdit#HotkeyEdit {{
            background: {p['chip_bg']};
            color: {p['text']};
            border: 1px solid {p['chip_border']};
            border-radius: 7px;
            padding: 4px 8px;
            font-family: "Consolas", monospace;
            font-size: 12px;
        }}
        QLineEdit#HotkeyEdit:focus {{
            border: 1px solid {p['accent']};
        }}
        QPushButton#CloseBtn {{
            background: transparent;
            border: none;
            border-radius: 6px;
            min-width: 24px; max-width: 24px;
            min-height: 24px; max-height: 24px;
        }}
        QPushButton#CloseBtn:hover {{ background: {p['icon_hover_bg']}; }}
        QPushButton#GhostBtn {{
            background: transparent;
            color: {p['muted']};
            border: none;
            font-size: 11px;
            padding: 2px 6px;
            border-radius: 5px;
        }}
        QPushButton#GhostBtn:hover {{ color: {p['text']}; background: {p['icon_hover_bg']}; }}
        QPushButton#SecondaryBtn {{
            background: {p['chip_bg']};
            color: {p['text_secondary']};
            border: 1px solid {p['chip_border']};
            border-radius: 8px;
            padding: 6px 14px;
            font-size: 12px;
        }}
        QPushButton#SecondaryBtn:hover {{ background: {p['icon_hover_bg']}; color: {p['text']}; }}
        QPushButton#PrimaryBtn {{
            background: {p['send_active_bg']};
            color: {p['send_active_fg']};
            border: none;
            border-radius: 8px;
            padding: 6px 16px;
            font-size: 12px;
            font-weight: 600;
        }}
        QPushButton#PrimaryBtn:hover {{ background: {p['send_active_hover']}; }}
        """)

    def _on_font_changed(self, value: int) -> None:
        self._fs_val.setText(f"{value} px")
        self.font_size_preview.emit(value)

    def _reset_hotkeys(self) -> None:
        for key, edit in self._hk_edits.items():
            edit.setText(DEFAULT_HOTKEYS[key])
        self._hint_lbl.hide()

    def _on_cancel(self) -> None:
        # 还原字号实时预览
        self.font_size_preview.emit(self._orig_font_size)
        self.reject()

    def _on_save(self) -> None:
        new_hks: Dict[str, str] = {}
        seen = set()
        for key, edit in self._hk_edits.items():
            val = edit.text().strip()
            if not parse_hotkey_string(val):
                self._hint_lbl.setText(f"无效快捷键：{val or '空'}")
                self._hint_lbl.show()
                return
            norm = val.lower()
            if norm in seen:
                self._hint_lbl.setText(f"快捷键重复：{val}")
                self._hint_lbl.show()
                return
            seen.add(norm)
            new_hks[key] = val

        payload = {
            "answer_font_size": int(self._fs_slider.value()),
            "study_mode": self._mode_combo.currentData(),
            "edge_auto_hide": bool(self._chk_edge.isChecked()),
            "use_shared_server": bool(self._chk_server.isChecked()),
            "autostart": bool(self._chk_autostart.isChecked()),
            "hotkeys": new_hks,
        }
        self.settings_applied.emit(payload)
        self.accept()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self._on_cancel()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPos() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None and (event.buttons() & Qt.LeftButton):
            self.move(event.globalPos() - self._drag_pos)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        is_dark = self._theme == "dark"
        body = self.rect().adjusted(SHADOW_PAD, SHADOW_PAD, -SHADOW_PAD, -SHADOW_PAD)
        for i in range(SHADOW_PAD, 0, -2):
            alpha = int((SHADOW_PAD - i + 1) * (5.2 if is_dark else 2.6))
            sc = QColor(0, 0, 0, alpha) if is_dark else QColor(24, 24, 27, alpha)
            p.setPen(Qt.NoPen)
            p.setBrush(sc)
            p.drawRoundedRect(QRectF(body.adjusted(-i + 2, -i + 3, i - 2, i + 1)), 14 + i * 0.3, 14 + i * 0.3)

        path = QPainterPath()
        path.addRoundedRect(QRectF(body), 14.0, 14.0)
        bg = QColor(24, 24, 27, 252) if is_dark else QColor(250, 249, 246, 252)
        p.fillPath(path, bg)
        border = QColor(255, 255, 255, 30) if is_dark else QColor(24, 24, 27, 28)
        p.setPen(QPen(border, 1.0))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
