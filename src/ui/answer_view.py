# -*- coding: utf-8 -*-
"""基于 QWebEngineView + 本地离线 KaTeX/Marked 的极简杂志风流式答疑视图。"""

from __future__ import annotations

import json
import os
from typing import Dict, List, Optional

from PyQt5.QtCore import QObject, QUrl, Qt, pyqtSignal, pyqtSlot
from PyQt5.QtWebChannel import QWebChannel
from PyQt5.QtWebEngineWidgets import QWebEngineSettings, QWebEngineView
from PyQt5.QtWidgets import QApplication

from src.config import QUICK_FOLLOWUPS, VENDOR_DIR

_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN" data-theme="dark">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<link rel="stylesheet" href="katex.min.css" />
<link id="hljs-theme" rel="stylesheet" href="github-dark.min.css" />
<script src="qrc:///qtwebchannel/qwebchannel.js"></script>
<script src="marked.min.js"></script>
<script src="katex.min.js"></script>
<script src="auto-render.min.js"></script>
<script src="highlight.min.js"></script>
<script src="mermaid.min.js"></script>
<style>
  :root {
    --base-font-size: 14px;
    --text: #ECECEF;
    --text-sec: #C8C8D0;
    --muted: #84848F;
    --divider: rgba(255, 255, 255, 0.08);
    --user-bg: rgba(255, 255, 255, 0.055);
    --user-border: rgba(255, 255, 255, 0.09);
    --code-bg: #111114;
    --code-head: rgba(255, 255, 255, 0.045);
    --inline-code-bg: rgba(255, 255, 255, 0.085);
    --inline-code-fg: #E4E4E7;
    --accent: #D97757;
    --chip-bg: transparent;
    --chip-border: rgba(255, 255, 255, 0.13);
    --chip-hover: rgba(255, 255, 255, 0.075);
    --scroll-thumb: rgba(255, 255, 255, 0.15);
    --blockquote-bg: rgba(255, 255, 255, 0.03);
    --table-border: rgba(255, 255, 255, 0.10);
    --err-bg: rgba(220, 92, 104, 0.10);
    --err-border: rgba(220, 92, 104, 0.30);
    --err-fg: #F2A2AA;
    --toast-bg: #F4F4F5;
    --toast-fg: #18181B;
  }
  html[data-theme="light"] {
    --text: #18181B;
    --text-sec: #3F3F46;
    --muted: #71717A;
    --divider: rgba(24, 24, 27, 0.09);
    --user-bg: rgba(24, 24, 27, 0.045);
    --user-border: rgba(24, 24, 27, 0.08);
    --code-bg: #F2F1EC;
    --code-head: rgba(24, 24, 27, 0.04);
    --inline-code-bg: rgba(24, 24, 27, 0.065);
    --inline-code-fg: #27272A;
    --accent: #C2593A;
    --chip-bg: transparent;
    --chip-border: rgba(24, 24, 27, 0.14);
    --chip-hover: rgba(24, 24, 27, 0.055);
    --scroll-thumb: rgba(24, 24, 27, 0.16);
    --blockquote-bg: rgba(24, 24, 27, 0.03);
    --table-border: rgba(24, 24, 27, 0.11);
    --err-bg: rgba(200, 62, 77, 0.07);
    --err-border: rgba(200, 62, 77, 0.25);
    --err-fg: #A12B37;
    --toast-bg: #18181B;
    --toast-fg: #FAF9F6;
  }

  * { box-sizing: border-box; }
  html, body {
    margin: 0; padding: 0;
    background: transparent;
    color: var(--text);
    font-family: "Microsoft YaHei UI", "Segoe UI", "PingFang SC", sans-serif;
    font-size: var(--base-font-size);
    line-height: 1.72;
    overflow-x: hidden;
    -webkit-font-smoothing: antialiased;
  }
  ::-webkit-scrollbar { width: 5px; height: 5px; }
  ::-webkit-scrollbar-track { background: transparent; }
  ::-webkit-scrollbar-thumb {
    background: var(--scroll-thumb);
    border-radius: 3px;
  }
  #stream-root {
    padding: 14px 18px 20px 18px;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  /* 极简排版空状态 */
  .welcome-state {
    padding: 36px 20px 26px 20px;
    text-align: center;
  }
  .welcome-title {
    font-size: 14.5px;
    font-weight: 600;
    color: var(--text);
    margin-bottom: 6px;
    letter-spacing: 0.2px;
  }
  .welcome-sub {
    font-size: 12.4px;
    color: var(--muted);
    line-height: 1.6;
  }
  .shortcut-row {
    margin-top: 16px;
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: 8px;
  }
  .kbd-item {
    font-size: 11.2px;
    color: var(--muted);
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }
  .kbd-item kbd {
    font-family: "Consolas", "Segoe UI", monospace;
    font-size: 10.5px;
    color: var(--text-sec);
    background: var(--user-bg);
    border: 1px solid var(--chip-border);
    border-radius: 5px;
    padding: 1px 6px;
  }

  /* 安静克制的用户提问条 */
  .turn-user {
    align-self: flex-end;
    max-width: 88%;
    background: var(--user-bg);
    border: 1px solid var(--user-border);
    border-radius: 10px;
    padding: 8px 12px;
    font-size: 13.2px;
    color: var(--text);
    word-break: break-word;
  }
  .att-grid {
    display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 6px;
  }
  .att-grid:last-child { margin-bottom: 0; }
  .att-thumb {
    position: relative;
    border-radius: 7px; overflow: hidden;
    border: 1px solid var(--user-border);
    cursor: pointer;
    background: rgba(0,0,0,0.16);
    max-width: 156px; max-height: 88px;
    display: flex; align-items: center;
  }
  .att-thumb img {
    display: block; max-width: 156px; max-height: 88px; object-fit: cover;
  }
  .att-badge {
    position: absolute; bottom: 4px; left: 4px;
    background: rgba(24, 24, 27, 0.82);
    color: #F4F4F5;
    font-size: 10px; font-weight: 500;
    padding: 1px 6px; border-radius: 4px;
  }

  /* 无框杂志风 AI 回答 */
  .turn-ai {
    padding: 2px 2px 14px 2px;
    border-bottom: 1px solid var(--divider);
    animation: fadeIn 0.18s ease-out;
  }
  .turn-ai:last-child {
    border-bottom: none;
    padding-bottom: 4px;
  }
  @keyframes fadeIn {
    from { opacity: 0; transform: translateY(4px); }
    to { opacity: 1; transform: translateY(0); }
  }
  .ai-head {
    display: flex; align-items: center; justify-content: space-between;
    margin-bottom: 7px; font-size: 11.4px; color: var(--muted);
  }
  .ai-head-left { display: flex; align-items: center; gap: 6px; }
  .ai-dot {
    width: 6px; height: 6px; border-radius: 50%;
    background: var(--accent);
  }
  .ai-model-tag { font-weight: 600; color: var(--text-sec); }
  .ai-status-text {
    font-size: 11px; color: var(--muted);
  }

  /* 简洁三点等待动画 */
  .thinking-dots {
    display: inline-flex; gap: 4px; align-items: center; padding: 6px 2px;
  }
  .thinking-dots span {
    width: 5px; height: 5px; border-radius: 50%;
    background: var(--muted); opacity: 0.35;
    animation: dotPulse 1.1s infinite ease-in-out;
  }
  .thinking-dots span:nth-child(2) { animation-delay: 0.18s; }
  .thinking-dots span:nth-child(3) { animation-delay: 0.36s; }
  @keyframes dotPulse {
    0%, 100% { opacity: 0.25; }
    50% { opacity: 0.9; }
  }

  /* Markdown 精排 */
  .ai-body { color: var(--text); word-break: break-word; }
  .ai-body > *:first-child { margin-top: 0; }
  .ai-body > *:last-child { margin-bottom: 0; }
  .ai-body p { margin: 0 0 10px 0; }
  .ai-body h1, .ai-body h2, .ai-body h3, .ai-body h4 {
    margin: 14px 0 6px 0; font-weight: 600; line-height: 1.45; color: var(--text);
  }
  .ai-body h1 { font-size: 15.6px; }
  .ai-body h2 { font-size: 14.6px; }
  .ai-body h3 { font-size: 13.9px; }
  .ai-body ul, .ai-body ol {
    margin: 4px 0 10px 0; padding-left: 20px;
  }
  .ai-body li { margin-bottom: 4px; }
  .ai-body strong { color: var(--text); font-weight: 650; }
  .ai-body blockquote {
    margin: 10px 0; padding: 6px 12px;
    background: var(--blockquote-bg);
    border-left: 2.5px solid var(--accent);
    border-radius: 0 6px 6px 0;
    color: var(--text-sec);
  }
  .ai-body code {
    background: var(--inline-code-bg);
    color: var(--inline-code-fg);
    padding: 1.5px 5px;
    border-radius: 4px;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 12.5px;
  }
  .code-wrap {
    margin: 10px 0;
    border-radius: 8px;
    overflow: hidden;
    border: 1px solid var(--divider);
    background: var(--code-bg);
  }
  .code-head {
    display: flex; align-items: center; justify-content: space-between;
    padding: 4px 10px;
    background: var(--code-head);
    font-size: 10.8px; color: var(--muted);
    font-family: "Consolas", monospace;
  }
  .copy-code-btn {
    background: transparent; border: none; color: var(--muted);
    font-size: 11px; cursor: pointer; padding: 2px 6px; border-radius: 4px;
    user-select: none; -webkit-user-select: none;
  }
  .copy-code-btn:hover { background: var(--chip-hover); color: var(--text); }
  .code-wrap pre {
    margin: 0; padding: 10px 12px; overflow-x: auto;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 12.4px; line-height: 1.55;
  }
  .code-wrap pre code {
    background: transparent; color: inherit; padding: 0; border-radius: 0;
  }
  .mermaid-wrap {
    margin: 10px 0;
    border-radius: 8px;
    overflow: hidden;
    border: 1px solid var(--divider);
    background: var(--code-bg);
  }
  .mermaid-stage {
    padding: 12px 10px;
    overflow-x: auto;
    display: flex;
    justify-content: center;
    align-items: center;
    min-height: 44px;
  }
  .mermaid-stage svg {
    max-width: 100%;
    height: auto;
  }
  .mermaid-placeholder {
    color: var(--muted);
    font-size: 12px;
    padding: 10px 12px;
  }
  .ai-body table {
    border-collapse: collapse; margin: 10px 0; width: 100%; font-size: 12.8px;
  }
  .ai-body th, .ai-body td {
    border: 1px solid var(--table-border);
    padding: 5px 9px; text-align: left;
  }
  .ai-body th { background: var(--code-head); font-weight: 600; }
  .katex-display {
    overflow-x: auto; overflow-y: hidden; padding: 6px 2px; margin: 9px 0;
  }
  .katex { font-size: 1.05em; }

  /* 极简底部信息与追问胶囊 */
  .ai-footer {
    margin-top: 10px;
    display: flex; align-items: center; justify-content: space-between;
    font-size: 11px; color: var(--muted);
  }
  .ai-footer-actions {
    display: inline-flex; align-items: center; gap: 6px;
  }
  .ai-copy-btn {
    background: transparent; border: 1px solid var(--chip-border);
    color: var(--muted); border-radius: 6px;
    padding: 2px 8px; font-size: 11px; cursor: pointer;
    user-select: none; -webkit-user-select: none;
  }
  .ai-copy-btn:hover { background: var(--chip-hover); color: var(--text); }

  .followup-row {
    margin-top: 10px;
    display: flex; flex-wrap: wrap; gap: 6px; align-items: center;
  }
  .followup-chip {
    background: var(--chip-bg);
    border: 1px solid var(--chip-border);
    color: var(--text-sec);
    border-radius: 99px;
    padding: 3px 10px;
    font-size: 11.4px;
    cursor: pointer;
    user-select: none; -webkit-user-select: none;
    transition: background 0.14s ease, color 0.14s ease, border-color 0.14s ease;
  }
  .followup-chip:hover {
    background: var(--chip-hover);
    border-color: var(--muted);
    color: var(--text);
  }
  .followup-chip.followup-custom {
    display: inline-flex; align-items: center; gap: 5px;
    border-color: rgba(217, 119, 87, 0.42);
    color: var(--text);
  }
  .followup-chip.followup-custom:hover {
    background: rgba(217, 119, 87, 0.13);
    border-color: var(--accent);
  }
  .fu-dot {
    width: 5px; height: 5px; border-radius: 50%;
    background: var(--accent); display: inline-block;
  }
  .turn-fu-tag {
    display: inline-block;
    font-size: 10.2px;
    font-weight: 600;
    color: var(--accent);
    margin-bottom: 3px;
    letter-spacing: 0.3px;
  }

  .error-card {
    background: var(--err-bg);
    border: 1px solid var(--err-border);
    color: var(--err-fg);
    border-radius: 8px;
    padding: 9px 12px;
    font-size: 12.5px;
    line-height: 1.5;
  }

  #toast {
    position: fixed; bottom: 14px; left: 50%; transform: translateX(-50%) translateY(12px);
    background: var(--toast-bg); color: var(--toast-fg);
    padding: 4px 12px; border-radius: 99px; font-size: 11.5px; font-weight: 600;
    opacity: 0; pointer-events: none; transition: all 0.18s ease;
  }
  #toast.show { opacity: 1; transform: translateX(-50%) translateY(0); }
</style>
</head>
<body>
<div id="stream-root"></div>
<div id="toast">已复制</div>

<script>
let qtBridge = null;
if (window.qt && qt.webChannelTransport) {
  new QWebChannel(qt.webChannelTransport, function(channel) {
    qtBridge = channel.objects.bridge;
  });
}

const root = document.getElementById("stream-root");
const FOLLOWUPS = __FOLLOWUPS_JSON__;
let activeBody = null;
let activeStatus = null;
let activeCard = null;
let activeRawMarkdown = "";
let userScrolledUp = false;
let latestTurnAnchor = null;
let mmdSeq = 0;
let currentTheme = "dark";

function initMermaidTheme(mode) {
  currentTheme = mode === "light" ? "light" : "dark";
  if (!window.mermaid) return;
  const isDark = currentTheme === "dark";
  try {
    window.mermaid.initialize({
      startOnLoad: false,
      securityLevel: "loose",
      theme: "base",
      themeVariables: isDark ? {
        background: "transparent",
        fontFamily: '"Microsoft YaHei UI", "Segoe UI", sans-serif',
        fontSize: "13px",
        primaryColor: "#26262C",
        primaryTextColor: "#F4F4F5",
        primaryBorderColor: "#52525B",
        secondaryColor: "#1E1E22",
        secondaryTextColor: "#E4E4E7",
        secondaryBorderColor: "#3F3F46",
        tertiaryColor: "#2B2B31",
        lineColor: "#A1A1AA",
        textColor: "#ECECEF",
        edgeLabelBackground: "#18181B",
        mainBkg: "#26262C",
        nodeBorder: "#52525B",
        clusterBkg: "rgba(255,255,255,0.03)",
        clusterBorder: "#3F3F46",
        titleColor: "#F4F4F5",
      } : {
        background: "transparent",
        fontFamily: '"Microsoft YaHei UI", "Segoe UI", sans-serif',
        fontSize: "13px",
        primaryColor: "#FFFFFF",
        primaryTextColor: "#18181B",
        primaryBorderColor: "#A1A1AA",
        secondaryColor: "#F2F1EC",
        secondaryTextColor: "#27272A",
        secondaryBorderColor: "#D4D4D8",
        tertiaryColor: "#EAE8E1",
        lineColor: "#52525B",
        textColor: "#18181B",
        edgeLabelBackground: "#FAF9F6",
        mainBkg: "#FFFFFF",
        nodeBorder: "#A1A1AA",
        clusterBkg: "rgba(24,24,27,0.03)",
        clusterBorder: "#D4D4D8",
        titleColor: "#18181B",
      },
      flowchart: { useMaxWidth: true, htmlLabels: true, curve: "basis" },
    });
  } catch (e) {}
}
initMermaidTheme("dark");

function renderMermaidInto(stage, src) {
  if (!window.mermaid || !stage) return false;
  const id = "mmd_svg_" + (++mmdSeq);
  try {
    window.mermaid.render(id, src, function(svgCode) {
      stage.innerHTML = svgCode;
    });
    return true;
  } catch (e) {
    // 清理 mermaid 失败时可能残留在 body 的临时节点
    const stray = document.getElementById("d" + id) || document.getElementById(id);
    if (stray && stray.parentNode) stray.parentNode.removeChild(stray);
    return false;
  }
}

function rerenderAllMermaid() {
  document.querySelectorAll(".mermaid-wrap[data-mermaid-src]").forEach(wrap => {
    const src = wrap.getAttribute("data-mermaid-src") || "";
    const stage = wrap.querySelector(".mermaid-stage");
    if (src && stage) {
      renderMermaidInto(stage, src);
    }
  });
}

window.addEventListener("scroll", function() {
  const dist = document.documentElement.scrollHeight - window.scrollY - window.innerHeight;
  userScrolledUp = dist > 72;
});

function scrollToBottom(force) {
  if (!force && userScrolledUp) return;
  window.scrollTo({ top: document.documentElement.scrollHeight, behavior: "auto" });
}

function smartScrollForStreaming() {
  if (userScrolledUp) return;
  if (latestTurnAnchor) {
    const anchorTop = latestTurnAnchor.getBoundingClientRect().top + window.scrollY;
    const totalNeeded = document.documentElement.scrollHeight - anchorTop;
    if (totalNeeded <= window.innerHeight - 12) {
      window.scrollTo({ top: Math.max(0, anchorTop - 10), behavior: "auto" });
      return;
    }
  }
  window.scrollTo({ top: document.documentElement.scrollHeight, behavior: "auto" });
}

function showToast(msg) {
  const t = document.getElementById("toast");
  t.textContent = msg || "已复制";
  t.classList.add("show");
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => t.classList.remove("show"), 1200);
}

function copyViaBridge(text) {
  if (qtBridge && qtBridge.copyText) {
    qtBridge.copyText(text);
  } else if (navigator.clipboard) {
    navigator.clipboard.writeText(text).catch(() => {});
  }
  showToast("已复制");
}

function escapeHtml(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function renderMarkdownWithMath(md) {
  const src = String(md || "");
  if (!src.trim()) return "";

  const placeholders = [];
  function stash(raw, isBlockMath, isInlineMath) {
    const id = "@@MATH_SLOT_" + placeholders.length + "@@";
    placeholders.push({ id, raw, isBlockMath, isInlineMath });
    return id;
  }

  let safe = src.replace(/```[\s\S]*?```/g, m => stash(m, false, false));
  safe = safe.replace(/`[^`\n]+`/g, m => stash(m, false, false));
  safe = safe.replace(/\$\$([\s\S]+?)\$\$/g, (m, inner) => stash(inner, true, false));
  safe = safe.replace(/\\\[([\s\S]+?)\\\]/g, (m, inner) => stash(inner, true, false));
  safe = safe.replace(/\$([^\$\n]+?)\$/g, (m, inner) => stash(inner, false, true));
  safe = safe.replace(/\\\((.+?)\\\)/g, (m, inner) => stash(inner, false, true));

  safe = safe.replace(/@@MATH_SLOT_(\d+)@@/g, (m, idx) => {
    const item = placeholders[Number(idx)];
    if (!item.isBlockMath && !item.isInlineMath) return item.raw;
    return m;
  });

  let html = "";
  if (window.marked && typeof window.marked.parse === "function") {
    html = window.marked.parse(safe, { breaks: true, gfm: true });
  } else {
    html = escapeHtml(safe).replace(/\n/g, "<br/>");
  }

  html = html.replace(/@@MATH_SLOT_(\d+)@@/g, (m, idx) => {
    const item = placeholders[Number(idx)];
    if (window.katex && (item.isBlockMath || item.isInlineMath)) {
      try {
        return window.katex.renderToString(item.raw.trim(), {
          displayMode: item.isBlockMath,
          throwOnError: false,
          strict: false
        });
      } catch (e) {
        return escapeHtml(item.isBlockMath ? "$$" + item.raw + "$$" : "$" + item.raw + "$");
      }
    }
    if (item.isBlockMath) return "$$" + escapeHtml(item.raw) + "$$";
    if (item.isInlineMath) return "$" + escapeHtml(item.raw) + "$";
    return item.raw;
  });

  return html;
}

function enhanceCodeBlocks(container, isFinal) {
  const pres = container.querySelectorAll("pre");
  pres.forEach((pre) => {
    if (pre.parentElement && (pre.parentElement.classList.contains("code-wrap") || pre.parentElement.classList.contains("mermaid-wrap"))) return;
    const code = pre.querySelector("code");
    const rawText = code ? code.textContent : pre.textContent;
    let lang = "text";
    if (code && code.className) {
      const m = code.className.match(/language-([\w+-]+)/);
      if (m) lang = m[1].toLowerCase();
    }

    // Mermaid 矢量图解：流式输出期间先显示柔和占位，完成后离线渲染 SVG
    if (lang === "mermaid" && window.mermaid) {
      const wrap = document.createElement("div");
      wrap.className = "mermaid-wrap";
      wrap.setAttribute("data-mermaid-src", rawText);

      const head = document.createElement("div");
      head.className = "code-head";
      const lbl = document.createElement("span");
      lbl.textContent = "图解 · mermaid";
      const btn = document.createElement("button");
      btn.className = "copy-code-btn";
      btn.textContent = "复制源码";
      btn.onclick = () => {
        copyViaBridge(rawText);
        btn.textContent = "已复制";
        setTimeout(() => btn.textContent = "复制源码", 1100);
      };
      head.appendChild(lbl);
      head.appendChild(btn);
      wrap.appendChild(head);

      if (!isFinal) {
        const ph = document.createElement("div");
        ph.className = "mermaid-placeholder";
        ph.textContent = "正在绘制矢量图解…";
        wrap.appendChild(ph);
        pre.parentNode.insertBefore(wrap, pre);
        pre.remove();
        return;
      }

      const stage = document.createElement("div");
      stage.className = "mermaid-stage";
      const ok = renderMermaidInto(stage, rawText.trim());
      if (ok) {
        wrap.appendChild(stage);
        pre.parentNode.insertBefore(wrap, pre);
        pre.remove();
        return;
      }
      // 语法异常时平滑回退到高亮代码块
    }

    if (code && window.hljs) {
      try { window.hljs.highlightElement(code); } catch (e) {}
    }
    const wrap = document.createElement("div");
    wrap.className = "code-wrap";
    const head = document.createElement("div");
    head.className = "code-head";
    const lbl = document.createElement("span");
    lbl.textContent = lang;
    const btn = document.createElement("button");
    btn.className = "copy-code-btn";
    btn.textContent = "复制";
    btn.onclick = () => {
      copyViaBridge(rawText);
      btn.textContent = "已复制";
      setTimeout(() => btn.textContent = "复制", 1100);
    };
    head.appendChild(lbl);
    head.appendChild(btn);
    pre.parentNode.insertBefore(wrap, pre);
    wrap.appendChild(head);
    wrap.appendChild(pre);
  });
}

function renderWelcome() {
  root.innerHTML = `
    <div class="welcome-state">
      <div class="welcome-title">随时提问</div>
      <div class="welcome-sub">截一道题、拖一段长笔记，或录制屏幕画面，直接在下方展开讲解。</div>
      <div class="shortcut-row">
        <span class="kbd-item"><kbd>Alt+Space</kbd> 呼出</span>
        <span class="kbd-item"><kbd>Alt+A</kbd> 截图</span>
        <span class="kbd-item"><kbd>Alt+L</kbd> 长截屏</span>
        <span class="kbd-item"><kbd>Alt+R</kbd> 录屏</span>
        <span class="kbd-item"><kbd>Ctrl+V</kbd> 贴图</span>
      </div>
    </div>
  `;
}

window.LuminaAPI = {
  setTheme(mode) {
    document.documentElement.setAttribute("data-theme", mode === "light" ? "light" : "dark");
    const link = document.getElementById("hljs-theme");
    if (link) link.href = mode === "light" ? "github.min.css" : "github-dark.min.css";
    initMermaidTheme(mode);
    rerenderAllMermaid();
  },

  setFontSize(px) {
    const size = Math.max(12, Math.min(18, Number(px) || 14));
    document.documentElement.style.setProperty("--base-font-size", size + "px");
  },

  clearConversation() {
    activeBody = null;
    activeStatus = null;
    activeCard = null;
    activeRawMarkdown = "";
    userScrolledUp = false;
    renderWelcome();
  },

  appendUserTurn(text, attachmentsJson, isFollowUp) {
    const wc = root.querySelector(".welcome-state");
    if (wc) wc.remove();
    root.querySelectorAll(".followup-row").forEach(el => el.remove());

    const card = document.createElement("div");
    card.className = "turn-user";
    if (isFollowUp) {
      const tag = document.createElement("div");
      tag.className = "turn-fu-tag";
      tag.textContent = "追问";
      card.appendChild(tag);
    }
    let atts = [];
    try { atts = JSON.parse(attachmentsJson || "[]"); } catch (e) {}

    if (atts.length > 0) {
      const grid = document.createElement("div");
      grid.className = "att-grid";
      atts.forEach(a => {
        const box = document.createElement("div");
        box.className = "att-thumb";
        const previewSrc = a.preview_url || "";
        if (previewSrc) {
          const img = document.createElement("img");
          img.src = previewSrc;
          box.appendChild(img);
        }
        const badge = document.createElement("span");
        badge.className = "att-badge";
        if (a.kind === "video") badge.textContent = "录屏 " + (a.duration || 0) + "s";
        else if (a.kind === "long_screenshot") badge.textContent = "长截屏";
        else if (a.kind === "file") {
          box.style.padding = "6px 10px";
          box.style.fontSize = "11.5px";
          box.style.color = "var(--text-sec)";
          box.textContent = a.name || "附件文件";
          grid.appendChild(box);
          return;
        }
        else badge.textContent = "截图";
        box.appendChild(badge);
        box.onclick = () => {
          if (qtBridge && qtBridge.openImage && a.kind !== "video") {
            qtBridge.openImage(a.path || "");
          }
        };
        grid.appendChild(box);
      });
      card.appendChild(grid);
    }

    if (text && text.trim()) {
      const p = document.createElement("div");
      p.textContent = text;
      card.appendChild(p);
    } else if (atts.length > 0) {
      const p = document.createElement("div");
      p.style.color = "var(--muted)";
      p.style.fontSize = "12px";
      p.textContent = "请讲解画面中的内容";
      card.appendChild(p);
    }

    root.appendChild(card);
    latestTurnAnchor = card;
    userScrolledUp = false;
    card.scrollIntoView({ behavior: "auto", block: "start" });
  },

  startAssistantTurn(modelLabel) {
    const card = document.createElement("div");
    card.className = "turn-ai";

    const head = document.createElement("div");
    head.className = "ai-head";
    head.innerHTML = `<div class="ai-head-left"><span class="ai-dot"></span><span class="ai-model-tag">${escapeHtml(modelLabel || "灵光导师")}</span></div>`;
    const status = document.createElement("span");
    status.className = "ai-status-text";
    status.textContent = "思考中…";
    head.appendChild(status);

    const body = document.createElement("div");
    body.className = "ai-body";
    body.innerHTML = `<div class="thinking-dots"><span></span><span></span><span></span></div>`;

    card.appendChild(head);
    card.appendChild(body);
    root.appendChild(card);

    activeCard = card;
    activeStatus = status;
    activeBody = body;
    activeRawMarkdown = "";
    scrollToBottom(true);
  },

  updateStatus(label) {
    if (activeStatus) {
      activeStatus.textContent = label || "";
      activeStatus.style.display = label ? "inline" : "none";
    }
  },

  updateStreamingMarkdown(fullMarkdown) {
    if (!activeBody) return;
    activeRawMarkdown = fullMarkdown || "";
    activeBody.innerHTML = renderMarkdownWithMath(activeRawMarkdown);
    enhanceCodeBlocks(activeBody, false);
    smartScrollForStreaming();
  },

  finishAssistantTurn(metaJson) {
    let meta = {};
    try { meta = JSON.parse(metaJson || "{}"); } catch (e) {}
    if (!activeCard || !activeBody) return;

    if (activeStatus) activeStatus.style.display = "none";

    const finalMd = meta.response || activeRawMarkdown || "";
    if (finalMd) {
      activeBody.innerHTML = renderMarkdownWithMath(finalMd);
      enhanceCodeBlocks(activeBody, true);
    } else if (meta.status === "CANCELED") {
      activeBody.innerHTML = `<div style="color:var(--muted);font-size:12.5px;">已停止生成。</div>`;
    }

    if (meta.error) {
      const errBox = document.createElement("div");
      errBox.className = "error-card";
      errBox.style.marginTop = finalMd ? "8px" : "0";
      errBox.textContent = meta.error;
      activeCard.appendChild(errBox);
    }

    if (meta.status === "SUCCESS" || finalMd) {
      const footer = document.createElement("div");
      footer.className = "ai-footer";
      const parts = [];
      if (meta.duration_seconds) parts.push(Number(meta.duration_seconds).toFixed(1) + "s");
      if (meta.usage && meta.usage.cache_read_tokens > 0) parts.push("缓存命中");
      if (meta.model_short) parts.push(meta.model_short);
      const left = document.createElement("span");
      left.textContent = parts.join(" · ") || "完成";

      const actions = document.createElement("div");
      actions.className = "ai-footer-actions";

      if (meta.status === "SUCCESS" && (meta.model_short === "极速" || meta.model_short === "均衡")) {
        const deepBtn = document.createElement("button");
        deepBtn.className = "ai-copy-btn";
        deepBtn.textContent = "深度重讲";
        deepBtn.onclick = () => {
          if (qtBridge && qtBridge.requestDeepRetry) qtBridge.requestDeepRetry();
        };
        actions.appendChild(deepBtn);
      }

      const copyAll = document.createElement("button");
      copyAll.className = "ai-copy-btn";
      copyAll.textContent = "复制";
      copyAll.onclick = () => copyViaBridge(finalMd);
      actions.appendChild(copyAll);

      footer.appendChild(left);
      footer.appendChild(actions);
      activeCard.appendChild(footer);

      if (meta.status === "SUCCESS" && Array.isArray(FOLLOWUPS) && FOLLOWUPS.length > 0) {
        const frow = document.createElement("div");
        frow.className = "followup-row";
        FOLLOWUPS.forEach(item => {
          const btn = document.createElement("button");
          btn.className = "followup-chip";
          btn.textContent = item.label;
          btn.onclick = () => {
            if (qtBridge && qtBridge.askFollowUp) qtBridge.askFollowUp(item.prompt);
          };
          frow.appendChild(btn);
        });
        const customBtn = document.createElement("button");
        customBtn.className = "followup-chip followup-custom";
        customBtn.innerHTML = `<span class="fu-dot"></span><span>继续追问</span>`;
        customBtn.onclick = () => {
          if (qtBridge && qtBridge.openCustomFollowUp) qtBridge.openCustomFollowUp();
        };
        frow.appendChild(customBtn);
        activeCard.appendChild(frow);
      }
    }

    activeCard = null;
    activeBody = null;
    activeStatus = null;
    smartScrollForStreaming();
  },

  loadSession(turnsJson) {
    activeBody = null;
    activeStatus = null;
    activeCard = null;
    activeRawMarkdown = "";
    latestTurnAnchor = null;
    userScrolledUp = false;
    root.innerHTML = "";
    let turns = [];
    try { turns = JSON.parse(turnsJson || "[]"); } catch (e) {}
    if (!turns.length) {
      renderWelcome();
      return;
    }
    turns.forEach((t, idx) => {
      if (t.role === "user") {
        window.LuminaAPI.appendUserTurn(t.text || "", JSON.stringify(t.attachments || []), !!t.is_follow_up);
      } else {
        const meta = Object.assign({}, t.meta || {}, { response: t.text || "", status: "SUCCESS" });
        const modelLabel = "灵光导师" + (meta.model_short ? " · " + meta.model_short : "");
        window.LuminaAPI.startAssistantTurn(modelLabel);
        window.LuminaAPI.finishAssistantTurn(JSON.stringify(meta));
      }
    });
    window.scrollTo({ top: 0, behavior: "auto" });
  },

  showError(msg) {
    const wc = root.querySelector(".welcome-state");
    if (wc) wc.remove();
    const err = document.createElement("div");
    err.className = "error-card";
    err.textContent = msg || "发生未知错误";
    root.appendChild(err);
    scrollToBottom(true);
  }
};

renderWelcome();
</script>
</body>
</html>
"""


class _WebBridge(QObject):
    follow_up_requested = pyqtSignal(str)
    custom_followup_requested = pyqtSignal()
    deep_retry_requested = pyqtSignal()
    image_open_requested = pyqtSignal(str)

    @pyqtSlot(str)
    def copyText(self, text: str) -> None:
        QApplication.clipboard().setText(text or "")

    @pyqtSlot(str)
    def askFollowUp(self, prompt: str) -> None:
        if prompt and prompt.strip():
            self.follow_up_requested.emit(prompt.strip())

    @pyqtSlot()
    def openCustomFollowUp(self) -> None:
        self.custom_followup_requested.emit()

    @pyqtSlot()
    def requestDeepRetry(self) -> None:
        self.deep_retry_requested.emit()

    @pyqtSlot(str)
    def openImage(self, path: str) -> None:
        if path and os.path.isfile(path):
            self.image_open_requested.emit(path)


class AnswerWebView(QWebEngineView):
    """透明背景、离线秒开的杂志风流式 Markdown + LaTeX 回答视图。"""

    follow_up_requested = pyqtSignal(str)
    custom_followup_requested = pyqtSignal()
    deep_retry_requested = pyqtSignal()
    image_open_requested = pyqtSignal(str)

    def __init__(self, theme: str = "dark", font_size: int = 14, parent=None):
        super().__init__(parent)
        self._theme = theme
        self._font_size = max(12, min(18, int(font_size)))
        self._loaded = False
        self._pending_js: List[str] = []

        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setStyleSheet("background: transparent;")
        self.page().setBackgroundColor(Qt.transparent)
        self.setContextMenuPolicy(Qt.NoContextMenu)

        settings = self.settings()
        settings.setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls, True)
        settings.setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, False)
        settings.setAttribute(QWebEngineSettings.JavascriptEnabled, True)

        self._channel = QWebChannel(self.page())
        self._bridge = _WebBridge(self)
        self._bridge.follow_up_requested.connect(self.follow_up_requested.emit)
        self._bridge.custom_followup_requested.connect(self.custom_followup_requested.emit)
        self._bridge.deep_retry_requested.connect(self.deep_retry_requested.emit)
        self._bridge.image_open_requested.connect(self.image_open_requested.emit)
        self._channel.registerObject("bridge", self._bridge)
        self.page().setWebChannel(self._channel)

        self.loadFinished.connect(self._on_loaded)

        html = _HTML_TEMPLATE.replace(
            "__FOLLOWUPS_JSON__", json.dumps(QUICK_FOLLOWUPS, ensure_ascii=False)
        )
        base_url = QUrl.fromLocalFile(str(VENDOR_DIR) + os.sep)
        self.setHtml(html, base_url)

    def _on_loaded(self, ok: bool) -> None:
        self._loaded = True
        self.set_theme(self._theme)
        self.set_font_size(self._font_size)
        while self._pending_js:
            code = self._pending_js.pop(0)
            self.page().runJavaScript(code)

    def _run_js(self, code: str) -> None:
        if not self._loaded:
            self._pending_js.append(code)
            return
        self.page().runJavaScript(code)

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        self._run_js(f"window.LuminaAPI && window.LuminaAPI.setTheme({json.dumps(theme)});")

    def set_font_size(self, px: int) -> None:
        self._font_size = max(12, min(18, int(px)))
        self._run_js(f"window.LuminaAPI && window.LuminaAPI.setFontSize({self._font_size});")

    def clear_conversation(self) -> None:
        self._run_js("window.LuminaAPI && window.LuminaAPI.clearConversation();")

    def append_user_turn(
        self,
        text: str,
        attachments: Optional[List[Dict]] = None,
        is_follow_up: bool = False,
    ) -> None:
        packed = []
        for a in attachments or []:
            preview_path = a.get("thumb") or a.get("path") or ""
            preview_url = ""
            if preview_path and os.path.isfile(preview_path):
                preview_url = QUrl.fromLocalFile(preview_path).toString()
            packed.append({
                "kind": a.get("kind", "screenshot"),
                "path": a.get("path", ""),
                "name": a.get("name", ""),
                "duration": a.get("duration", 0),
                "preview_url": preview_url,
            })
        self._run_js(
            f"window.LuminaAPI && window.LuminaAPI.appendUserTurn("
            f"{json.dumps(text or '', ensure_ascii=False)}, "
            f"{json.dumps(json.dumps(packed, ensure_ascii=False))}, "
            f"{'true' if is_follow_up else 'false'});"
        )

    def load_session(self, turns: List[Dict]) -> None:
        packed_turns = []
        for t in turns or []:
            if t.get("role") == "user":
                atts = []
                for a in t.get("attachments") or []:
                    preview_path = a.get("thumb") or a.get("path") or ""
                    preview_url = ""
                    if preview_path and os.path.isfile(preview_path) and a.get("kind") != "file":
                        preview_url = QUrl.fromLocalFile(preview_path).toString()
                    atts.append({
                        "kind": a.get("kind", "screenshot"),
                        "path": a.get("path", ""),
                        "name": a.get("name", ""),
                        "duration": a.get("duration", 0),
                        "preview_url": preview_url,
                    })
                packed_turns.append({
                    "role": "user",
                    "text": t.get("text", ""),
                    "attachments": atts,
                    "is_follow_up": bool(t.get("is_follow_up")),
                })
            else:
                packed_turns.append({
                    "role": "assistant",
                    "text": t.get("text", ""),
                    "meta": t.get("meta") or {},
                })
        self._run_js(
            f"window.LuminaAPI && window.LuminaAPI.loadSession("
            f"{json.dumps(json.dumps(packed_turns, ensure_ascii=False))});"
        )

    def start_assistant_turn(self, model_label: str) -> None:
        self._run_js(
            f"window.LuminaAPI && window.LuminaAPI.startAssistantTurn({json.dumps(model_label, ensure_ascii=False)});"
        )

    def update_status(self, label: str) -> None:
        self._run_js(
            f"window.LuminaAPI && window.LuminaAPI.updateStatus({json.dumps(label, ensure_ascii=False)});"
        )

    def update_streaming_markdown(self, full_md: str) -> None:
        self._run_js(
            f"window.LuminaAPI && window.LuminaAPI.updateStreamingMarkdown({json.dumps(full_md, ensure_ascii=False)});"
        )

    def finish_assistant_turn(self, meta: Dict) -> None:
        self._run_js(
            f"window.LuminaAPI && window.LuminaAPI.finishAssistantTurn({json.dumps(json.dumps(meta, ensure_ascii=False))});"
        )

    def show_error(self, msg: str) -> None:
        self._run_js(
            f"window.LuminaAPI && window.LuminaAPI.showError({json.dumps(msg, ensure_ascii=False)});"
        )
