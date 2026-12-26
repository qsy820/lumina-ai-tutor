# -*- coding: utf-8 -*-
"""灵光浮窗自动化验证套件：长截屏拼接、FFmpeg 录屏、agy 流式双轮答疑、PyQt5 UI 烟雾测试。"""

from __future__ import annotations

import os
import sys
import time

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import cv2
import numpy as np
from PIL import Image, ImageDraw
from PyQt5.QtCore import QEventLoop, QRect, Qt, QTimer
from PyQt5.QtWidgets import QApplication

from src.agy_engine import AgyEngine
from src.capture.long_screenshot import LongScreenshotStitcher
from src.capture.screen_recorder import ScreenRecorderController
from src.config import CAPTURES_DIR, DEFAULT_MODEL_SLUG, load_settings
from src.ui.floating_window import LuminaFloatingWindow


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def test_long_screenshot_stitcher() -> None:
    print("[1/4] Testing LongScreenshotStitcher (sticky header + overlap + end-of-page)...")
    # 构造一张长内容图（600x1100），顶部带固定导航栏（60px）
    w, view_h, sticky_h = 480, 400, 60
    full_body_h = 900
    body = np.full((full_body_h, w, 3), 245, dtype=np.uint8)
    for idx in range(0, full_body_h, 40):
        color = (int((idx * 37) % 180 + 40), int((idx * 71) % 160 + 50), int((idx * 23) % 190 + 30))
        cv2.rectangle(body, (24, idx + 6), (w - 40, idx + 34), color, -1)
        cv2.putText(body, f"ROW {idx // 40:02d}  content-{idx}", (36, idx + 26),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2)

    header = np.full((sticky_h, w, 3), (38, 42, 60), dtype=np.uint8)
    cv2.putText(header, "STICKY NAV HEADER", (24, 38),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)

    def make_view(offset_y: int) -> np.ndarray:
        frame = np.vstack([header, body[offset_y:offset_y + (view_h - sticky_h)]])
        return frame

    stitcher = LongScreenshotStitcher()
    offsets = [0, 180, 360]
    for off in offsets:
        ok, status = stitcher.add_frame(make_view(off))
        _assert(ok, f"Frame offset={off} failed to stitch: {status}")

    expected_h = sticky_h + 360 + (view_h - sticky_h)  # 60 + 360 + 340 = 760
    actual_h = stitcher.total_height
    print(f"      frames={stitcher.frame_count}, sticky_top={stitcher.sticky_top}, actual_h={actual_h}, expected={expected_h}")
    _assert(stitcher.sticky_top >= 50 and stitcher.sticky_top <= 66, f"Bad sticky_top={stitcher.sticky_top}")
    _assert(abs(actual_h - expected_h) <= 6, f"Height mismatch: actual={actual_h}, expected={expected_h}")

    # 验证到达底部检测（连续喂入相同帧）
    ok_dup1, _ = stitcher.add_frame(make_view(360))
    ok_dup2, _ = stitcher.add_frame(make_view(360))
    _assert(not ok_dup1 and not ok_dup2, "Duplicate frames should not append")
    _assert(stitcher.unchanged_count >= 2, f"Expected unchanged_count >= 2, got {stitcher.unchanged_count}")
    print("      PASS")


def test_ffmpeg_recorder() -> None:
    print("[2/4] Testing ScreenRecorderController (FFmpeg gdigrab 2s smoke test)...")
    ctrl = ScreenRecorderController(QRect(0, 0, 320, 240), (0, 0, 320, 240), show_hud=False)
    started = ctrl.start()
    _assert(started, "FFmpeg failed to start")
    time.sleep(2.1)
    result = ctrl.stop(auto_ask=False, sync=True)
    _assert(result is not None, "Screen recorder returned None on stop")
    mp4_path, thumb_path, duration = result
    try:
        _assert(os.path.isfile(mp4_path), f"MP4 missing: {mp4_path}")
        fsize = os.path.getsize(mp4_path)
        print(f"      mp4={os.path.basename(mp4_path)}, size={fsize}B, duration={duration}s, thumb={bool(thumb_path)}")
        _assert(fsize > 2048, f"MP4 too small: {fsize} bytes")
        _assert(duration > 0.5, f"Duration too short: {duration}s")
        _assert(thumb_path and os.path.isfile(thumb_path), "Thumbnail missing")
    finally:
        for p in (mp4_path, thumb_path):
            if p and os.path.isfile(p):
                os.remove(p)
    print("      PASS")


def test_agy_engine_e2e(app: QApplication) -> None:
    print("[3/4] Testing AgyEngine (Turn 1 image + Turn 2 warm follow-up)...")
    img_path = str(CAPTURES_DIR / "_test_equation.png")
    im = Image.new("RGB", (460, 140), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.text((34, 52), "Solve:  3x + 5 = 20, x = ?", fill=(15, 23, 42))
    im.save(img_path)

    engine = AgyEngine(model_slug=DEFAULT_MODEL_SLUG)
    events = {"deltas": 0, "result": None}

    def run_turn(text: str, atts: list, timeout_ms: int = 35000):
        events["deltas"] = 0
        events["result"] = None
        loop = QEventLoop()
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)

        def on_delta(d_txt):
            events["deltas"] += 1

        def on_done(res):
            events["result"] = res
            loop.quit()

        engine.delta_received.connect(on_delta)
        engine.turn_finished.connect(on_done)
        timer.start(timeout_ms)
        engine.send_question(text, atts)
        loop.exec_()
        timer.stop()
        engine.delta_received.disconnect(on_delta)
        engine.turn_finished.disconnect(on_done)
        return events["result"], events["deltas"]

    try:
        r1, d1 = run_turn("", [{"kind": "screenshot", "path": img_path}])
        _assert(r1 is not None, "Turn 1 timed out")
        print(f"      Turn1: status={r1['status']}, time={r1['duration_seconds']}s, deltas={d1}, usage={r1.get('usage')}")
        _assert(r1["status"] == "SUCCESS", f"Turn 1 error: {r1.get('error')}")
        _assert(d1 > 0, "Turn 1 produced no streaming deltas")
        _assert("5" in (r1.get("response") or ""), f"Turn 1 answer missing '5': {r1.get('response')[:120]}")

        r2, d2 = run_turn("为什么第一步要先减5？一句话用生活例子说明。", [])
        _assert(r2 is not None, "Turn 2 timed out")
        print(f"      Turn2: status={r2['status']}, time={r2['duration_seconds']}s, deltas={d2}, usage={r2.get('usage')}")
        _assert(r2["status"] == "SUCCESS", f"Turn 2 error: {r2.get('error')}")
        cache_read = (r2.get("usage") or {}).get("cache_read_tokens", 0)
        _assert(cache_read > 0, f"Expected cache_read_tokens > 0 on Turn 2, got {cache_read}")
        print("      PASS")
    finally:
        engine.shutdown()
        if os.path.isfile(img_path):
            os.remove(img_path)


def test_ui_smoke(app: QApplication) -> None:
    print("[4/4] Testing LuminaFloatingWindow UI & AnswerWebView smoke...")
    settings = load_settings()
    engine = AgyEngine(model_slug=settings["model"])
    win = LuminaFloatingWindow(settings=settings, engine=engine)
    win.show()

    def pump(ms: int) -> None:
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec_()

    pump(400)
    # 展开抽屉、投喂流式 Markdown + LaTeX
    win.set_drawer_open(True)
    pump(350)
    win._answer_view.append_user_turn("解释一下勾股定理", [])
    win._answer_view.start_assistant_turn("灵光导师 · 极速")
    win._answer_view.update_streaming_markdown(
        "### 🎯 一句话结论\n\n直角三角形里，$a^2 + b^2 = c^2$。\n\n```python\nc = (a**2 + b**2) ** 0.5\n```"
    )
    pump(300)
    win._answer_view.finish_assistant_turn({
        "status": "SUCCESS",
        "duration_seconds": 1.2,
        "model_short": "极速",
        "usage": {"cache_read_tokens": 1200},
    })
    pump(250)

    # 切换深浅主题 & 收起抽屉
    win.toggle_theme()
    pump(200)
    win.toggle_theme()
    win.set_drawer_open(False)
    pump(300)

    # 恢复默认设置，避免测试污染用户配置
    win.close()
    engine.shutdown()
    print("      PASS")


def main() -> int:
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)

    test_long_screenshot_stitcher()
    test_ffmpeg_recorder()
    test_agy_engine_e2e(app)
    test_ui_smoke(app)
    print("\nALL 4 VERIFICATION TESTS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
