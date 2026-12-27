# -*- coding: utf-8 -*-
"""Windows High-DPI 窗口辅助、屏幕抓取、图像压缩与视频缩略图工具。"""

from __future__ import annotations

import ctypes
import os
import subprocess
import time
from pathlib import Path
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


def grab_selected_text(wait_ms: int = 160) -> str:
    """安全模拟 Ctrl+C 抓取当前前台选中的文字，并在完成后恢复原文本剪贴板。"""
    cb = QApplication.clipboard()
    mime = cb.mimeData()
    had_text = bool(mime and mime.hasText())
    had_image = bool(mime and mime.hasImage())
    old_text = cb.text() if had_text and not had_image else ""

    sentinel = f"__LUMINA_SEL_{int(time.time() * 1000)}__"
    if not had_image:
        cb.setText(sentinel)
        QApplication.processEvents()

    try:
        u32 = ctypes.windll.user32
        VK_MENU = 0x12      # Alt
        VK_CONTROL = 0x11   # Ctrl
        VK_C = 0x43
        KEYEVENTF_KEYUP = 0x0002
        # 确保 Alt 触发键已松开，避免发成 Alt+Ctrl+C
        u32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.03)
        u32.keybd_event(VK_CONTROL, 0, 0, 0)
        u32.keybd_event(VK_C, 0, 0, 0)
        time.sleep(0.025)
        u32.keybd_event(VK_C, 0, KEYEVENTF_KEYUP, 0)
        u32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)
    except Exception:
        if not had_image and old_text:
            cb.setText(old_text)
        return ""

    time.sleep(wait_ms / 1000.0)
    QApplication.processEvents()
    grabbed = cb.text() or ""

    if grabbed == sentinel:
        grabbed = ""
    elif had_image and grabbed == old_text:
        grabbed = ""

    # 恢复原有文本剪贴板
    if not had_image:
        cb.setText(old_text)
        QApplication.processEvents()
    return grabbed.strip()


def get_startup_shortcut_path() -> Path:
    appdata = os.environ.get("APPDATA") or os.path.expanduser(r"~\AppData\Roaming")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "灵光浮窗.lnk"


def is_autostart_enabled() -> bool:
    return get_startup_shortcut_path().is_file()


def set_autostart(enabled: bool) -> bool:
    """通过 Windows 启动文件夹快捷方式开关开机自启（无需管理员权限、不改注册表）。"""
    from src.config import PROJECT_ROOT

    lnk = get_startup_shortcut_path()
    if not enabled:
        try:
            if lnk.is_file():
                lnk.unlink()
            return True
        except Exception:
            return False

    vbs = PROJECT_ROOT / "launch_lumina.vbs"
    ico = PROJECT_ROOT / "assets" / "lumina_v2.ico"
    if not ico.is_file():
        ico = PROJECT_ROOT / "assets" / "lumina.ico"

    lnk.parent.mkdir(parents=True, exist_ok=True)
    ps_script = (
        f"$s = New-Object -ComObject WScript.Shell; "
        f"$c = $s.CreateShortcut('{str(lnk)}'); "
        f"$c.TargetPath = 'C:\\Windows\\System32\\wscript.exe'; "
        f"$c.Arguments = '\"{str(vbs)}\"'; "
        f"$c.WorkingDirectory = '{str(PROJECT_ROOT)}'; "
        f"$c.IconLocation = '{str(ico)},0'; "
        f"$c.Description = '灵光浮窗 · Antigravity 答疑助手'; "
        f"$c.Save()"
    )
    try:
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=8,
            capture_output=True,
        )
        return res.returncode == 0 and lnk.is_file()
    except Exception:
        return False
