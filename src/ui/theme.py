# -*- coding: utf-8 -*-
"""灵光浮窗设计令牌（暖炭深色 #18181B / 暖纸浅色 #FAF9F6，极简克制工业美学）。"""

from __future__ import annotations

from typing import Dict

PALETTES: Dict[str, Dict[str, str]] = {
    "dark": {
        "name": "dark",
        "shell_bg": "#18181B",
        "shell_alpha": "248",
        "shell_border": "rgba(255, 255, 255, 26)",
        "shell_top_highlight": "rgba(255, 255, 255, 22)",
        "text": "#F4F4F5",
        "text_secondary": "#D4D4D8",
        "muted": "#8E8E98",
        "placeholder": "#71717A",
        "icon": "#A1A1AA",
        "icon_hover_bg": "rgba(255, 255, 255, 18)",
        "icon_hover_fg": "#F4F4F5",
        "divider": "rgba(255, 255, 255, 20)",
        "accent": "#D97757",
        "send_idle_bg": "rgba(255, 255, 255, 18)",
        "send_idle_fg": "#71717A",
        "send_active_bg": "#F4F4F5",
        "send_active_fg": "#18181B",
        "send_active_hover": "#FFFFFF",
        "danger": "#DC5C68",
        "success": "#4EA87E",
        "warning": "#D49B4B",
        "menu_bg": "#1E1E22",
        "menu_border": "rgba(255, 255, 255, 30)",
        "menu_hover": "rgba(255, 255, 255, 18)",
        "chip_bg": "rgba(255, 255, 255, 14)",
        "chip_border": "rgba(255, 255, 255, 24)",
        "followup_bg": "rgba(255, 255, 255, 9)",
        "followup_tag_bg": "rgba(217, 119, 87, 36)",
    },
    "light": {
        "name": "light",
        "shell_bg": "#FAF9F6",
        "shell_alpha": "250",
        "shell_border": "rgba(24, 24, 27, 28)",
        "shell_top_highlight": "rgba(255, 255, 255, 180)",
        "text": "#18181B",
        "text_secondary": "#3F3F46",
        "muted": "#71717A",
        "placeholder": "#9A9AA4",
        "icon": "#52525B",
        "icon_hover_bg": "rgba(24, 24, 27, 13)",
        "icon_hover_fg": "#18181B",
        "divider": "rgba(24, 24, 27, 20)",
        "accent": "#C2593A",
        "send_idle_bg": "rgba(24, 24, 27, 13)",
        "send_idle_fg": "#A1A1AA",
        "send_active_bg": "#18181B",
        "send_active_fg": "#FAF9F6",
        "send_active_hover": "#27272A",
        "danger": "#C83E4D",
        "success": "#2E8B63",
        "warning": "#B7791F",
        "menu_bg": "#FFFFFF",
        "menu_border": "rgba(24, 24, 27, 24)",
        "menu_hover": "rgba(24, 24, 27, 11)",
        "chip_bg": "rgba(24, 24, 27, 8)",
        "chip_border": "rgba(24, 24, 27, 18)",
        "followup_bg": "rgba(24, 24, 27, 7)",
        "followup_tag_bg": "rgba(194, 89, 58, 24)",
    },
}


def get_palette(theme: str) -> Dict[str, str]:
    return PALETTES.get(theme, PALETTES["dark"])


def build_window_qss(theme: str) -> str:
    p = get_palette(theme)
    return f"""
    QWidget {{
        font-family: "Microsoft YaHei UI", "Segoe UI", "PingFang SC", sans-serif;
        color: {p['text']};
    }}
    QToolTip {{
        background-color: {p['menu_bg']};
        color: {p['text']};
        border: 1px solid {p['menu_border']};
        border-radius: 6px;
        padding: 4px 8px;
        font-size: 12px;
    }}
    QPlainTextEdit#AskInput {{
        background: transparent;
        color: {p['text']};
        border: none;
        padding: 0px 2px;
        font-size: 14px;
        selection-background-color: {p['accent']};
        selection-color: #FFFFFF;
    }}
    QPlainTextEdit#AskInput:focus {{
        background: transparent;
        border: none;
    }}
    QPushButton#IconBtn {{
        background: transparent;
        border: none;
        border-radius: 8px;
        min-width: 28px;
        max-width: 28px;
        min-height: 28px;
        max-height: 28px;
        padding: 0px;
    }}
    QPushButton#IconBtn:hover {{
        background-color: {p['icon_hover_bg']};
    }}
    QPushButton#IconBtn:pressed {{
        background-color: {p['chip_border']};
    }}
    QPushButton#ModelBtn {{
        background: transparent;
        color: {p['muted']};
        border: none;
        border-radius: 7px;
        padding: 4px 8px;
        font-size: 13px;
        font-weight: 500;
    }}
    QPushButton#ModelBtn:hover {{
        background-color: {p['icon_hover_bg']};
        color: {p['text']};
    }}
    QPushButton#SendBtn {{
        background-color: {p['send_idle_bg']};
        border: none;
        border-radius: 8px;
        min-width: 28px;
        max-width: 28px;
        min-height: 28px;
        max-height: 28px;
        padding: 0px;
    }}
    QPushButton#SendBtn[active="true"] {{
        background-color: {p['send_active_bg']};
    }}
    QPushButton#SendBtn[active="true"]:hover {{
        background-color: {p['send_active_hover']};
    }}
    QPushButton#SendBtn[busy="true"] {{
        background-color: {p['danger']};
    }}
    QPushButton#SendBtn[busy="true"]:hover {{
        background-color: #E56F7B;
    }}
    QPushButton#DrawerMiniBtn {{
        background: transparent;
        color: {p['muted']};
        border: none;
        border-radius: 6px;
        padding: 3px 8px;
        font-size: 12px;
    }}
    QPushButton#DrawerMiniBtn:hover {{
        background-color: {p['icon_hover_bg']};
        color: {p['text']};
    }}
    QLabel#DrawerTitle {{
        color: {p['text_secondary']};
        font-size: 12px;
        font-weight: 600;
    }}
    QLabel#DrawerStatus {{
        color: {p['muted']};
        font-size: 12px;
    }}
    QFrame#HeaderDivider {{
        background-color: {p['divider']};
        border: none;
        max-height: 1px;
        min-height: 1px;
    }}
    QFrame#VertDivider {{
        background-color: {p['divider']};
        border: none;
        max-width: 1px;
        min-width: 1px;
    }}
    QFrame#AttachmentChip {{
        background-color: {p['chip_bg']};
        border: 1px solid {p['chip_border']};
        border-radius: 8px;
    }}
    QLabel#AttachmentLabel {{
        color: {p['text_secondary']};
        font-size: 12px;
        font-weight: 500;
    }}
    QPushButton#ChipCloseBtn {{
        background: transparent;
        border: none;
        border-radius: 6px;
        padding: 0px;
        min-width: 18px;
        max-width: 18px;
        min-height: 18px;
        max-height: 18px;
    }}
    QPushButton#ChipCloseBtn:hover {{
        background-color: {p['icon_hover_bg']};
    }}
    QWidget#FollowUpPanel {{
        background-color: {p['followup_bg']};
        border: none;
    }}
    QLabel#FollowUpTag {{
        background-color: {p['followup_tag_bg']};
        color: {p['accent']};
        border-radius: 5px;
        padding: 2px 7px;
        font-size: 11px;
        font-weight: 600;
    }}
    QPlainTextEdit#FollowUpInput {{
        background: transparent;
        color: {p['text']};
        border: none;
        padding: 0px 2px;
        font-size: 13px;
        selection-background-color: {p['accent']};
        selection-color: #FFFFFF;
    }}
    QPlainTextEdit#FollowUpInput:focus {{
        background: transparent;
        border: none;
    }}
    QPushButton#HeaderIconBtn {{
        background: transparent;
        border: none;
        border-radius: 6px;
        min-width: 24px;
        max-width: 24px;
        min-height: 24px;
        max-height: 24px;
        padding: 0px;
    }}
    QPushButton#HeaderIconBtn:hover {{
        background-color: {p['icon_hover_bg']};
    }}
    QWidget#HistoryView {{
        background: transparent;
    }}
    QLineEdit#HistorySearch {{
        background-color: {p['chip_bg']};
        color: {p['text']};
        border: 1px solid {p['chip_border']};
        border-radius: 7px;
        padding: 5px 10px;
        font-size: 12px;
        selection-background-color: {p['accent']};
        selection-color: #FFFFFF;
    }}
    QLineEdit#HistorySearch:focus {{
        border: 1px solid {p['muted']};
    }}
    QPushButton#FilterPill {{
        background: transparent;
        color: {p['muted']};
        border: 1px solid {p['chip_border']};
        border-radius: 11px;
        padding: 3px 10px;
        font-size: 11px;
        font-weight: 500;
    }}
    QPushButton#FilterPill:hover {{
        background-color: {p['icon_hover_bg']};
        color: {p['text']};
    }}
    QPushButton#FilterPill[active="true"] {{
        background-color: {p['send_active_bg']};
        color: {p['send_active_fg']};
        border-color: {p['send_active_bg']};
        font-weight: 600;
    }}
    QScrollArea#HistoryScroll {{
        background: transparent;
        border: none;
    }}
    QWidget#HistoryList {{
        background: transparent;
    }}
    QFrame#HistoryItem {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 8px;
    }}
    QFrame#HistoryItem:hover {{
        background-color: {p['chip_bg']};
        border: 1px solid {p['divider']};
    }}
    QLabel#HistoryTitle {{
        color: {p['text']};
        font-size: 13px;
        font-weight: 500;
    }}
    QLabel#HistoryMeta {{
        color: {p['muted']};
        font-size: 11px;
    }}
    QLabel#HistoryEmpty {{
        color: {p['muted']};
        font-size: 12px;
    }}
    QMenu {{
        background-color: {p['menu_bg']};
        color: {p['text']};
        border: 1px solid {p['menu_border']};
        border-radius: 10px;
        padding: 5px;
        font-size: 12px;
    }}
    QMenu::item {{
        padding: 6px 12px;
        border-radius: 6px;
        margin: 1px 1px;
    }}
    QMenu::item:selected {{
        background-color: {p['menu_hover']};
        color: {p['text']};
    }}
    QMenu::indicator {{
        width: 12px;
        height: 12px;
        margin-right: 6px;
    }}
    QMenu::separator {{
        height: 1px;
        background: {p['divider']};
        margin: 4px 8px;
    }}
    """
