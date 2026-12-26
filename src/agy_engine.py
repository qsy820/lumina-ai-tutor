# -*- coding: utf-8 -*-
"""官方 Antigravity CLI (`agy`) 持久化流式引擎。

通过官方 `agy --agent study-tutor --input-format stream-json --output-format stream-json`
维持单个常驻会话，完全合规零风控，支持图片/录屏多模态读取、实时逐字流式输出与 Prefix Cache 复用。
"""

from __future__ import annotations

import collections
import json
import os
import subprocess
import threading
import time
from typing import Dict, List, Optional

from PyQt5.QtCore import QObject, pyqtSignal

from src.config import AGENT_NAME, AGY_BIN, CAPTURES_DIR, DEFAULT_MODEL_SLUG, PROJECT_ROOT, get_model_preset


def _friendly_error(raw: str) -> str:
    low = (raw or "").lower()
    if "authentication" in low or "login" in low or "sign in" in low or "unauthenticated" in low:
        return "尚未登录 Antigravity 账号，请在终端运行 `agy login` 完成一次登录后重试。"
    if "quota" in low or "rate limit" in low or "resource exhausted" in low or "429" in low:
        return "当前模型额度已达限制或请求过于频繁，请稍后再试或切换其他模型档位。"
    if "not recognized as a known model" in low or "invalid model" in low:
        return f"所选模型当前不可用：{raw.strip()[:160]}"
    if "no such file" in low or "cannot find the file" in low:
        return "未找到官方 `agy` CLI，请确认已安装并加入系统 PATH。"
    return f"连接 AI 引擎时遇到问题：{(raw or '未知错误').strip()[:220]}"


class AgyEngine(QObject):
    """管理常驻 `agy` 子进程并向 Qt UI 发射流式事件信号。"""

    # state: "warming" | "ready" | "thinking" | "reading" | "streaming" | "error"
    status_changed = pyqtSignal(str, str)
    delta_received = pyqtSignal(str)
    turn_finished = pyqtSignal(dict)
    error_occurred = pyqtSignal(str)

    def __init__(self, model_slug: str = DEFAULT_MODEL_SLUG, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.model_slug = model_slug
        self._proc: Optional[subprocess.Popen] = None
        self._stderr_buf: collections.deque[str] = collections.deque(maxlen=40)
        self._lock = threading.Lock()
        self._reader_thread: Optional[threading.Thread] = None
        self._stderr_thread: Optional[threading.Thread] = None
        self._generation = 0
        self._busy = False
        self._warm = False
        self._shutting_down = False
        self._conversation_id = ""
        self._turn_start_ts = 0.0
        self._turn_text_parts: List[str] = []
        self._last_usage: Dict[str, int] = {}

    @property
    def is_busy(self) -> bool:
        return self._busy

    @property
    def is_warm(self) -> bool:
        return self._warm and self._proc is not None and self._proc.poll() is None

    @property
    def conversation_id(self) -> str:
        return self._conversation_id

    def start_warm(self, model_slug: Optional[str] = None) -> None:
        """在后台预启动常驻 `agy` 会话进程。"""
        if model_slug:
            self.model_slug = model_slug
        self._shutting_down = False
        threading.Thread(target=self._ensure_process_safe, args=(False,), daemon=True).start()

    def _build_command(self) -> List[str]:
        return [
            AGY_BIN,
            "--agent", AGENT_NAME,
            "--model", self.model_slug,
            "--disable-slash-commands",
            "--input-format", "stream-json",
            "--output-format", "stream-json",
            "--add-dir", str(CAPTURES_DIR),
        ]

    def _ensure_process_safe(self, emit_ready_only: bool = False) -> bool:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return True
            if self._shutting_down:
                return False

            self._generation += 1
            gen = self._generation
            self._stderr_buf.clear()
            self._warm = False
            self._conversation_id = ""
            preset = get_model_preset(self.model_slug)
            self.status_changed.emit("warming", f"正在预热 {preset['short']} 引擎…")

            cmd = self._build_command()
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(PROJECT_ROOT),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    creationflags=creationflags,
                )
            except Exception as exc:
                msg = _friendly_error(str(exc))
                self.status_changed.emit("error", "引擎启动失败")
                self.error_occurred.emit(msg)
                return False

            self._proc = proc
            self._warm = True

            self._stderr_thread = threading.Thread(
                target=self._stderr_loop, args=(proc, gen), daemon=True
            )
            self._reader_thread = threading.Thread(
                target=self._stdout_loop, args=(proc, gen), daemon=True
            )
            self._stderr_thread.start()
            self._reader_thread.start()

            if not self._busy:
                self.status_changed.emit("ready", f"就绪 · {preset['short']}引擎")
            return True

    def _stderr_loop(self, proc: subprocess.Popen, gen: int) -> None:
        if proc.stderr is None:
            return
        try:
            for line in proc.stderr:
                text = line.strip()
                if text:
                    self._stderr_buf.append(text)
        except Exception:
            pass

    def _stdout_loop(self, proc: subprocess.Popen, gen: int) -> None:
        if proc.stdout is None:
            return
        try:
            for raw_line in proc.stdout:
                if gen != self._generation:
                    break
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                self._handle_event(ev, gen)
        except Exception:
            pass
        finally:
            if gen == self._generation and not self._shutting_down:
                self._warm = False
                if self._busy:
                    self._busy = False
                    stderr_text = " ".join(self._stderr_buf)
                    err_msg = _friendly_error(stderr_text or "AI 会话意外断开，已准备自动重连。")
                    self.status_changed.emit("error", "连接中断")
                    self.turn_finished.emit({
                        "status": "ERROR",
                        "response": "".join(self._turn_text_parts),
                        "duration_seconds": round(time.time() - self._turn_start_ts, 2),
                        "usage": self._last_usage,
                        "conversation_id": self._conversation_id,
                        "error": err_msg,
                    })

    def _handle_event(self, ev: Dict, gen: int) -> None:
        if gen != self._generation:
            return
        et = ev.get("event")
        if et == "init":
            cid = ev.get("conversation_id") or ""
            if cid:
                self._conversation_id = cid
            if not self._busy:
                preset = get_model_preset(self.model_slug)
                self.status_changed.emit("ready", f"就绪 · {preset['short']}引擎")
            return

        if et == "step_update":
            su = ev.get("step_update") or {}
            st = su.get("step_type")
            state = su.get("state")
            if st == "tool" and state == "ACTIVE":
                tname = su.get("tool_name") or ""
                if tname in ("read_file", "view_file"):
                    self.status_changed.emit("reading", "正在仔细看你的画面…")
                else:
                    self.status_changed.emit("thinking", "正在整理资料…")
            elif st == "agent_response":
                delta = su.get("text_delta") or ""
                if delta:
                    self._turn_text_parts.append(delta)
                    self.status_changed.emit("streaming", "正在为你讲解…")
                    self.delta_received.emit(delta)
                if state == "DONE" and su.get("usage"):
                    self._last_usage = su["usage"]
            return

        if et == "result":
            res = ev.get("result") or {}
            status = res.get("status") or "SUCCESS"
            cid = res.get("conversation_id") or self._conversation_id
            self._conversation_id = cid
            elapsed = round(max(0.01, time.time() - self._turn_start_ts), 2)
            usage = res.get("usage") or self._last_usage or {}
            response_text = res.get("response") or "".join(self._turn_text_parts)
            raw_err = res.get("error") or ""
            self._busy = False

            if status == "SUCCESS":
                preset = get_model_preset(self.model_slug)
                self.status_changed.emit("ready", f"就绪 · {preset['short']}引擎")
                self.turn_finished.emit({
                    "status": "SUCCESS",
                    "response": response_text,
                    "duration_seconds": elapsed,
                    "usage": usage,
                    "conversation_id": cid,
                    "error": "",
                })
            else:
                friendly = _friendly_error(raw_err or " ".join(self._stderr_buf))
                self.status_changed.emit("error", "回答出错")
                self.turn_finished.emit({
                    "status": status,
                    "response": response_text,
                    "duration_seconds": elapsed,
                    "usage": usage,
                    "conversation_id": cid,
                    "error": friendly,
                })

    @staticmethod
    def build_prompt(
        text: str,
        attachments: Optional[List[Dict]] = None,
        is_follow_up: bool = False,
    ) -> str:
        clean_text = (text or "").strip()
        atts = attachments or []
        if not atts:
            if is_follow_up and clean_text:
                return f"【针对当前题目的追问】{clean_text}"
            return clean_text

        lines: List[str] = []
        has_video = any(a.get("kind") == "video" for a in atts)
        has_long = any(a.get("kind") == "long_screenshot" for a in atts)

        if is_follow_up:
            lines.append("【针对当前题目的追问】请紧密结合刚才讨论的题目与上下文，并查看新附媒体内容继续解答。")

        for idx, att in enumerate(atts, 1):
            path = str(att.get("path") or "")
            kind = att.get("kind") or "screenshot"
            if kind == "video":
                dur = att.get("duration") or 0
                fps_hint = "1" if dur <= 30 else "0.5"
                lines.append(
                    f"[附件{idx} 录屏视频 | 时长约 {dur}s] 路径: {path} "
                    f"(请调用 read_file 查看，VideoOptions 建议 FPS={fps_hint}, ContentLayers=[\"frames\",\"transcript\"])"
                )
            elif kind == "long_screenshot":
                lines.append(f"[附件{idx} 长截屏] 路径: {path} (请调用 read_file 完整阅读并结合上下内容讲解)")
            else:
                lines.append(f"[附件{idx} 截图] 路径: {path} (请调用 read_file 查看)")

        if clean_text:
            lines.append("")
            label = "学生追问" if is_follow_up else "学生的问题"
            lines.append(f"{label}：{clean_text}")
        else:
            lines.append("")
            if is_follow_up:
                if has_video:
                    lines.append("请观看这段新附的录屏视频，紧密结合刚才讨论的那道题继续为学生讲解疑惑。")
                elif has_long:
                    lines.append("请阅读这张新附的长截屏，紧密结合刚才讨论的那道题继续为学生梳理并解答疑惑。")
                else:
                    lines.append("请查看这张新附的截图，紧密结合刚才讨论的那道题继续为学生讲解疑惑。")
            elif has_video:
                lines.append("请观看这段录屏视频，结合画面中的操作、题目或报错，用学生好理解的方式直接帮我解答疑惑。")
            elif has_long:
                lines.append("请完整阅读这张长截屏里的题目或知识点，用学生好理解的方式梳理重点并解答疑惑。")
            else:
                lines.append("请仔细查看这张截图中的题目或内容，用学生好理解的方式直接帮我解答或讲解。")
        return "\n".join(lines)

    def send_question(
        self,
        text: str,
        attachments: Optional[List[Dict]] = None,
        is_follow_up: bool = False,
    ) -> None:
        """异步发送一轮提问到常驻 `agy` 进程。"""
        prompt = self.build_prompt(text, attachments, is_follow_up=is_follow_up)
        if not prompt.strip():
            return
        threading.Thread(target=self._send_worker, args=(prompt,), daemon=True).start()

    def _send_worker(self, prompt: str) -> None:
        if not self._ensure_process_safe():
            self.turn_finished.emit({
                "status": "ERROR",
                "response": "",
                "duration_seconds": 0.0,
                "usage": {},
                "conversation_id": "",
                "error": _friendly_error(" ".join(self._stderr_buf) or "无法启动官方 agy 引擎。"),
            })
            return

        with self._lock:
            proc = self._proc
            if proc is None or proc.stdin is None or proc.poll() is not None:
                self.error_occurred.emit("AI 引擎尚未就绪，请重试。")
                return
            self._busy = True
            self._turn_start_ts = time.time()
            self._turn_text_parts = []
            self._last_usage = {}
            self.status_changed.emit("thinking", "正在思考中…")
            payload = json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
            try:
                proc.stdin.write(payload)
                proc.stdin.flush()
            except Exception as exc:
                self._busy = False
                self._warm = False
                msg = _friendly_error(str(exc))
                self.status_changed.emit("error", "发送失败")
                self.turn_finished.emit({
                    "status": "ERROR",
                    "response": "",
                    "duration_seconds": 0.0,
                    "usage": {},
                    "conversation_id": self._conversation_id,
                    "error": msg,
                })

    def _kill_proc_locked(self) -> None:
        self._generation += 1
        proc = self._proc
        self._proc = None
        self._warm = False
        self._conversation_id = ""
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        except Exception:
            pass

    def stop_current_turn(self) -> None:
        """立刻中断当前输出，并后台重新预热干净的会话。"""
        def _do():
            partial = "".join(self._turn_text_parts)
            elapsed = round(max(0.01, time.time() - self._turn_start_ts), 2) if self._turn_start_ts else 0.0
            with self._lock:
                was_busy = self._busy
                self._busy = False
                self._kill_proc_locked()
            if was_busy:
                self.turn_finished.emit({
                    "status": "CANCELED",
                    "response": partial,
                    "duration_seconds": elapsed,
                    "usage": self._last_usage,
                    "conversation_id": "",
                    "error": "",
                })
            if not self._shutting_down:
                self._ensure_process_safe()

        threading.Thread(target=_do, daemon=True).start()

    def reset_conversation(self, model_slug: Optional[str] = None) -> None:
        """切换模型或开启新对话时，重置常驻进程以保持单一模型缓存策略。"""
        if model_slug:
            self.model_slug = model_slug

        def _do():
            with self._lock:
                self._busy = False
                self._kill_proc_locked()
            if not self._shutting_down:
                self._ensure_process_safe()

        threading.Thread(target=_do, daemon=True).start()

    def shutdown(self) -> None:
        self._shutting_down = True
        with self._lock:
            self._busy = False
            self._kill_proc_locked()
