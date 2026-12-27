# -*- coding: utf-8 -*-
"""灵光浮窗本地历史对话、错题收藏、Markdown 导出与安全清理存储。"""

from __future__ import annotations

import json
import os
import tempfile
import time
import uuid
from pathlib import Path
from typing import Dict, List, Optional

from src.config import PROJECT_ROOT

HISTORY_FILE = PROJECT_ROOT / "history.json"
MAX_UNSTARRED_SESSIONS = 100


def _now_str() -> str:
    return time.strftime("%Y-%m-%d %H:%M")


def _make_title(turns: List[Dict]) -> str:
    for t in turns:
        if t.get("role") == "user":
            txt = (t.get("text") or "").strip().replace("\n", " ")
            if txt:
                return txt[:36] + ("…" if len(txt) > 36 else "")
            atts = t.get("attachments") or []
            if atts:
                kind = atts[0].get("kind") or "screenshot"
                name = atts[0].get("name") or ""
                if kind == "video":
                    return f"录屏提问 ({atts[0].get('duration', 0)}s)"
                if kind == "long_screenshot":
                    return "长截屏提问"
                if kind == "file" and name:
                    return f"文件提问：{name[:24]}"
                return "截图提问"
    return "未命名提问"


class HistoryStore:
    """持久化历史答疑记录（原子写入，收藏记录永不自动清除）。"""

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else HISTORY_FILE
        self._sessions: List[Dict] = []
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            self._sessions = []
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                self._sessions = [s for s in data if isinstance(s, dict) and s.get("id")]
            else:
                self._sessions = []
        except Exception:
            self._sessions = []

    def _save(self) -> None:
        # 仅限制未收藏的旧记录数量，收藏错题永远保留
        starred = [s for s in self._sessions if s.get("starred")]
        unstarred = [s for s in self._sessions if not s.get("starred")]
        unstarred.sort(key=lambda s: s.get("updated_at", ""), reverse=True)
        keep = starred + unstarred[:MAX_UNSTARRED_SESSIONS]
        keep.sort(key=lambda s: s.get("updated_at", ""), reverse=True)
        self._sessions = keep

        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(
            dir=str(self.path.parent), prefix=".history_", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self._sessions, f, ensure_ascii=False, indent=2)
            os.replace(tmp_path, str(self.path))
        except Exception:
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except Exception:
                pass

    @staticmethod
    def new_session(model_short: str = "极速") -> Dict:
        now = _now_str()
        return {
            "id": uuid.uuid4().hex[:12],
            "title": "新提问",
            "created_at": now,
            "updated_at": now,
            "starred": False,
            "model_short": model_short,
            "turns": [],
        }

    def list_sessions(self, query: str = "", starred_only: bool = False) -> List[Dict]:
        q = (query or "").strip().lower()
        results: List[Dict] = []
        for s in self._sessions:
            if starred_only and not s.get("starred"):
                continue
            if q:
                haystack = (s.get("title") or "").lower()
                if q not in haystack:
                    matched = any(q in (t.get("text") or "").lower() for t in s.get("turns") or [])
                    if not matched:
                        continue
            results.append(s)
        results.sort(key=lambda s: s.get("updated_at", ""), reverse=True)
        return results

    def get_session(self, session_id: str) -> Optional[Dict]:
        for s in self._sessions:
            if s.get("id") == session_id:
                return s
        return None

    def upsert_session(self, session: Dict) -> Dict:
        if not session.get("id"):
            session["id"] = uuid.uuid4().hex[:12]
        turns = session.get("turns") or []
        if not session.get("title") or session.get("title") == "新提问":
            session["title"] = _make_title(turns)
        if not session.get("created_at"):
            session["created_at"] = _now_str()
        session["updated_at"] = _now_str()

        for i, existing in enumerate(self._sessions):
            if existing.get("id") == session["id"]:
                self._sessions[i] = session
                break
        else:
            self._sessions.append(session)
        self._save()
        return session

    def toggle_star(self, session_id: str) -> bool:
        for s in self._sessions:
            if s.get("id") == session_id:
                s["starred"] = not bool(s.get("starred"))
                self._save()
                return bool(s["starred"])
        return False

    def delete_session(self, session_id: str) -> None:
        self._sessions = [s for s in self._sessions if s.get("id") != session_id]
        self._save()

    @staticmethod
    def export_session_markdown(session: Dict) -> str:
        title = session.get("title") or "灵光答疑记录"
        created = session.get("created_at") or _now_str()
        model = session.get("model_short") or "极速"
        lines: List[str] = [
            f"# {title}",
            "",
            f"- 时间：{created}",
            f"- 模型：{model}",
            f"- 收藏：{'是' if session.get('starred') else '否'}",
            "",
            "---",
            "",
        ]
        for turn in session.get("turns") or []:
            role = turn.get("role")
            text = (turn.get("text") or "").strip()
            if role == "user":
                tag = "追问" if turn.get("is_follow_up") else "提问"
                lines.append(f"## {tag}")
                atts = turn.get("attachments") or []
                if atts:
                    att_names = []
                    for a in atts:
                        name = a.get("name") or os.path.basename(str(a.get("path") or ""))
                        if name:
                            att_names.append(f"`{name}`")
                    if att_names:
                        lines.append(f"附件：{', '.join(att_names)}")
                        lines.append("")
                lines.append(text if text else "（基于附件画面提问）")
                lines.append("")
            else:
                lines.append("## 解答")
                lines.append(text)
                lines.append("")
                lines.append("---")
                lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    def referenced_paths(self) -> set[str]:
        refs: set[str] = set()
        for s in self._sessions:
            for t in s.get("turns") or []:
                for a in t.get("attachments") or []:
                    for key in ("path", "thumb"):
                        val = a.get(key)
                        if val:
                            try:
                                refs.add(os.path.normcase(os.path.abspath(str(val))))
                            except Exception:
                                pass
        return refs

    def prune_stale_captures(self, captures_dir: Path, max_age_days: int = 14) -> int:
        """安全清理超过 max_age_days 天且未被任何历史/收藏记录引用的临时采集文件。"""
        cdir = Path(captures_dir)
        if not cdir.is_dir():
            return 0
        refs = self.referenced_paths()
        cutoff = time.time() - max(1, max_age_days) * 86400.0
        removed = 0
        for entry in cdir.iterdir():
            if not entry.is_file():
                continue
            try:
                norm = os.path.normcase(os.path.abspath(str(entry)))
                if norm in refs:
                    continue
                if entry.stat().st_mtime < cutoff:
                    entry.unlink()
                    removed += 1
            except Exception:
                pass
        return removed
