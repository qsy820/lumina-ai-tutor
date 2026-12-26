# -*- coding: utf-8 -*-
"""Windows High-DPI 窗口辅助、屏幕抓取、图像压缩与视频缩略图工具。"""

from __future__ import annotations

import ctypes
from typing import Tuple

import cv2
import numpy as np
from PIL import Image, ImageGrab
from PyQt5.QtCore import QPoint, QRect
from PyQt5.QtGui import QScreen
from PyQt5.QtWidgets import QApplication

try:
    import win32api
    import win32con
except ImportError:
    win32api = None
    win32con = None

WDA_EXCLUDEFROMCAPTURE = 0x00000011
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020


def exclude_window_from_capture(hwnd: int) -> bool:
    """将窗口排除出屏幕截图与录屏（Windows 10 2004+ 支持）。"""
    if not hwnd:
        return False
    try:
        res = ctypes.windll.user32.SetWindowDisplayAffinity(
            int(hwnd), WDA_EXCLUDEFROMCAPTURE
        )
        return bool(res)
    except Exception:
        return False


def set_window_click_through(hwnd: int, enable: bool = True) -> bool:
    """切换窗口鼠标穿透属性，便于滚屏或录屏时直接操作下方内容。"""
    if not hwnd:
        return False
    try:
        user32 = ctypes.windll.user32
        style = user32.GetWindowLongW(int(hwnd), GWL_EXSTYLE)
        if enable:
            new_style = style | WS_EX_LAYERED | WS_EX_TRANSPARENT
        else:
            new_style = style & ~WS_EX_TRANSPARENT
        user32.SetWindowLongW(int(hwnd), GWL_EXSTYLE, new_style)
        return True
    except Exception:
        return False


def get_virtual_screen_metrics() -> Tuple[int, int, int, int]:
    """返回物理虚拟桌面 (left, top, width, height)。"""
    try:
        u32 = ctypes.windll.user32
        left = u32.GetSystemMetrics(76)   # SM_XVIRTUALSCREEN
        top = u32.GetSystemMetrics(77)    # SM_YVIRTUALSCREEN
        width = u32.GetSystemMetrics(78)  # SM_CXVIRTUALSCREEN
        height = u32.GetSystemMetrics(79) # SM_CYVIRTUALSCREEN
        if width > 0 and height > 0:
            return left, top, width, height
    except Exception:
        pass
    screen = QApplication.primaryScreen()
    if screen:
        g = screen.geometry()
        dpr = screen.devicePixelRatio()
        return int(g.x() * dpr), int(g.y() * dpr), int(g.width() * dpr), int(g.height() * dpr)
    return 0, 0, 1920, 1080


def logical_to_physical_rect(rect: QRect, screen: QScreen | None = None) -> Tuple[int, int, int, int]:
    """将 Qt 逻辑坐标矩形精确映射为 Windows 物理像素矩形 (x, y, w, h)。"""
    if screen is None:
        center = rect.center()
        screen = QApplication.screenAt(center) or QApplication.primaryScreen()
    if screen is None:
        return rect.x(), rect.y(), max(1, rect.width()), max(1, rect.height())

    sg = screen.geometry()
    dpr = float(screen.devicePixelRatio()) or 1.0
    # 主屏逻辑原点为 (0,0)，副屏通过 screen geometry 偏移计算
    phys_origin_x = int(round(sg.x() * dpr))
    phys_origin_y = int(round(sg.y() * dpr))
    px = phys_origin_x + int(round((rect.x() - sg.x()) * dpr))
    py = phys_origin_y + int(round((rect.y() - sg.y()) * dpr))
    pw = max(1, int(round(rect.width() * dpr)))
    ph = max(1, int(round(rect.height() * dpr)))
    return px, py, pw, ph


def grab_physical_region(x: int, y: int, w: int, h: int) -> Image.Image:
    """使用 PIL ImageGrab 高清抓取指定物理像素区域。"""
    x1, y1 = int(x), int(y)
    x2, y2 = x1 + max(1, int(w)), y1 + max(1, int(h))
    try:
        return ImageGrab.grab(bbox=(x1, y1, x2, y2), all_screens=True).convert("RGB")
    except TypeError:
        return ImageGrab.grab(bbox=(x1, y1, x2, y2)).convert("RGB")


def grab_full_virtual_screen() -> Tuple[Image.Image, Tuple[int, int, int, int]]:
    """抓取整个虚拟桌面，返回 (PIL.Image, (left, top, width, height))。"""
    left, top, width, height = get_virtual_screen_metrics()
    try:
        img = ImageGrab.grab(bbox=(left, top, left + width, top + height), all_screens=True).convert("RGB")
        return img, (left, top, img.width, img.height)
    except Exception:
        img = ImageGrab.grab().convert("RGB")
        return img, (0, 0, img.width, img.height)


def pil_to_bgr(img: Image.Image) -> np.ndarray:
    arr = np.asarray(img.convert("RGB"))
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)


def bgr_to_pil(arr: np.ndarray) -> Image.Image:
    rgb = cv2.cvtColor(arr, cv2.COLOR_BGR2RGB)
    return Image.fromarray(rgb)


def compress_image_for_ai(
    img: Image.Image,
    path: str,
    max_width: int = 1920,
    is_long: bool = False,
) -> str:
    """在保证文字锐利清晰的前提下压缩图像，加快多模态上传与阅读速度。"""
    out = img.convert("RGB")
    target_w = 1440 if is_long else max_width
    if out.width > target_w:
        scale = target_w / float(out.width)
        new_h = max(1, int(round(out.height * scale)))
        out = out.resize((target_w, new_h), Image.Resampling.LANCZOS)

    if is_long and out.height > 12000:
        out = out.crop((0, 0, out.width, 12000))

    if str(path).lower().endswith((".jpg", ".jpeg")):
        out.save(path, format="JPEG", quality=88, optimize=True)
    else:
        out.save(path, format="PNG", optimize=True, compress_level=6)
    return str(path)


def send_scroll_wheel(phys_x: int, phys_y: int, delta: int = -360) -> None:
    """将鼠标移到目标物理坐标并发送滚轮事件（默认向下滚动）。"""
    if win32api is not None and win32con is not None:
        try:
            win32api.SetCursorPos((int(phys_x), int(phys_y)))
            win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL, 0, 0, int(delta), 0)
            return
        except Exception:
            pass
    try:
        u32 = ctypes.windll.user32
        u32.SetCursorPos(int(phys_x), int(phys_y))
        u32.mouse_event(0x0800, 0, 0, int(delta), 0)  # MOUSEEVENTF_WHEEL
    except Exception:
        pass


def extract_video_thumbnail(mp4_path: str, out_png: str) -> Tuple[str, float]:
    """从 MP4 中提取清晰预览缩略图并计算时长（秒）。"""
    duration = 0.0
    cap = cv2.VideoCapture(str(mp4_path))
    if not cap.isOpened():
        return "", 0.0
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        frame_count = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
        if fps > 0 and frame_count > 0:
            duration = frame_count / fps
        # 优先取前 1/3 处或第 0 帧
        target_frame = int(frame_count * 0.25) if frame_count >= 4 else 0
        if target_frame > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, target_frame)
        ok, frame = cap.read()
        if not ok:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = cap.read()
        if ok and frame is not None:
            h, w = frame.shape[:2]
            if w > 320:
                scale = 320.0 / w
                frame = cv2.resize(frame, (320, max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
            cv2.imwrite(str(out_png), frame)
            return str(out_png), round(duration, 1)
    finally:
        cap.release()
    return "", round(duration, 1)
