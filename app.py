"""Echoes｜跨语言信息保真度评估 —— 正式演示界面。

这一层只做两件事：收集输入、把结果展示清楚。
真正的抽取 / 对齐 / 评分 / 报告都在 src/ 里完成，界面不重复实现任何算法。

视觉规范：深色画布配金色强调（Semi Design token 层：3px 小圆角、
状态胶囊标签），颜色与圆角统一经 --ec-* 别名映射，换主题只改 token 层。
没有配置模型密钥时依然能打开界面，但结果会整篇标记「需人工复核」，
不会伪造自动评分 —— 这是项目边界，不要在演示时把它藏掉。
"""

from __future__ import annotations

import csv
import html
import io
import json
from collections import Counter
from pathlib import Path

from typing import Any, Optional

import streamlit as st

from src.batch_analysis import REQUIRED_COLUMNS, analyze_pair, analyze_rows
from src.evaluator import LABELS as EVAL_LABELS
from src.evaluator import WEIGHTS as DEFAULT_WEIGHTS
from src.evaluator import build_score_trace, resolve_weights
from src.llm_client import (
    DEFAULT_ALIGNMENT_RUNS,
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    DEFAULT_TEMPERATURE,
    MAX_ALIGNMENT_RUNS,
    public_settings,
    runtime_config,
    save_env_settings,
    test_connection,
)

# ============================================================
# 1. 页面配置与常量
# ============================================================

st.set_page_config(
    page_title="Echoes｜跨语言信息保真度评估",
    page_icon="🔍",
    layout="wide",
    initial_sidebar_state="expanded",
)

VALUE_NONE = "未指定"
LANGUAGE_OPTIONS = [VALUE_NONE, "zh", "en", "other"]

# 对齐状态的中文名、语义色与一句话解释。
# 颜色用于快速区分问题类型，均为浅底深字，不抢主内容的注意力。
STATUS_META = {
    "preserved": {
        "label": "完整保留",
        "fg": "#8fd0a8",
        "bg": "rgba(111, 174, 139, .16)",
        "bar": "#6fae8b",
        "desc": "译文完整表达了原文主张",
    },
    "partial": {
        "label": "部分保留",
        "fg": "#e8c378",
        "bg": "rgba(217, 164, 65, .16)",
        "bar": "#d9a441",
        "desc": "主要意思在，但细节有缺失或弱化",
    },
    "omitted": {
        "label": "遗漏",
        "fg": "#f0a08c",
        "bg": "rgba(217, 99, 74, .16)",
        "bar": "#d9634a",
        "desc": "原文主张在译文中找不到",
    },
    "added": {
        "label": "增添",
        "fg": "#9cc3d6",
        "bg": "rgba(127, 168, 189, .16)",
        "bar": "#7fa8bd",
        "desc": "译文出现原文没有的信息",
    },
    "contradicted": {
        "label": "矛盾",
        "fg": "#f58a72",
        "bg": "rgba(224, 86, 58, .18)",
        "bar": "#e0563a",
        "desc": "译文意思与原文相冲突",
    },
    "tone_shift": {
        "label": "语气变化",
        "fg": "#eaa65c",
        "bg": "rgba(217, 136, 63, .16)",
        "bar": "#d9883f",
        "desc": "事实相近但立场、语气发生偏移",
    },
    "needs_review": {
        "label": "需复核",
        "fg": "#a8a296",
        "bg": "rgba(139, 143, 149, .16)",
        "bar": "#8b8f95",
        "desc": "无法自动判断，需要人工确认",
    },
}

# 示例：一段真实的英译中，用来演示界面，不需要用户自己找文本。
EXAMPLE_SOURCE = "It's not just you - recent research showed nature can regulate our sense of time."
EXAMPLE_TARGET = "不仅仅是你，最近的研究表明，大自然可以调节我们的时间感。"

# ============================================================
# 2. 视觉样式（只作用于本页，用 .ec- 前缀避免污染）
# ============================================================

CUSTOM_CSS = """
<style>
  /*
   * Semi Design token layer.
   * Semi (https://semi.design) 是字节跳动的 React 组件库；Streamlit 自己持有
   * React 树，无法直接挂载 Semi 组件，因此这里采用它的语义 token 命名、
   * 3px 小圆角和组件规格，而不是手写一套组件。项目内的 --ec-* 全部通过
   * var() 映射到这一层，换主题只需改下面的 --semi-* 值。
   */
  :root {
    --semi-color-primary: #faf7ef;
    --semi-color-primary-hover: #c8a878;
    --semi-color-primary-active: #a98f68;
    --semi-color-primary-disabled: #3a3631;
    --semi-color-primary-light-default: rgba(200, 168, 120, .16);
    --semi-color-primary-light-hover: rgba(200, 168, 120, .22);
    --semi-color-primary-light-active: rgba(200, 168, 120, .28);
    --semi-color-focus-border: #c8a878;
    --semi-color-bg-0: #0b0b0b;
    --semi-color-bg-1: #131312;
    --semi-color-bg-2: #171614;
    --semi-color-bg-3: #1c1b19;
    --semi-color-bg-4: #1a1712;
    --semi-color-text-0: #faf7ef;
    --semi-color-text-1: #e4e0d8;
    --semi-color-text-2: #b3aea4;
    --semi-color-text-3: #8b8f95;
    --semi-color-text-4: #6b6e73;
    --semi-color-border: #2a2724;
    --semi-color-fill-0: #1a1917;
    --semi-color-fill-1: #201e1b;
    --semi-color-fill-2: #1a1712;
    --semi-color-success: #6fae8b;
    --semi-color-success-hover: #82bd99;
    --semi-color-success-active: #5a9677;
    --semi-color-success-light-default: rgba(111, 174, 139, .16);
    --semi-color-warning: #d9a441;
    --semi-color-warning-hover: #e3b257;
    --semi-color-warning-active: #b98a34;
    --semi-color-warning-light-default: rgba(217, 164, 65, .16);
    --semi-color-danger: #d9634a;
    --semi-color-danger-hover: #e3775f;
    --semi-color-danger-active: #b94f39;
    --semi-color-danger-light-default: rgba(217, 99, 74, .16);
    --semi-color-link: #7fa8bd;
    --semi-border-radius-small: 3px;
    --semi-border-radius-medium: 6px;
    --semi-border-radius-large: 12px;
    --semi-border-radius-circle: 50%;
    --semi-font-family-regular: "Inter", "Segoe UI", "Noto Sans SC",
      "Microsoft YaHei", system-ui, sans-serif;
    --semi-font-size-small: 12px;
    --semi-font-size-regular: 14px;
    --semi-font-size-medium: 16px;
    --semi-font-size-large: 20px;
    --semi-font-size-header-5: 24px;
    --semi-font-size-header-4: 28px;
    --semi-font-size-header-3: 32px;
    --semi-font-size-header-2: 40px;
    --semi-font-size-header-1: 48px;

    /* 项目别名：所有颜色、圆角、字体都落到上面的 Semi token 层。 */
    --ec-canvas: var(--semi-color-bg-0);
    --ec-surface: var(--semi-color-bg-1);
    --ec-surface-soft: var(--semi-color-fill-0);
    --ec-surface-feature: var(--semi-color-bg-4);
    --ec-ink: var(--semi-color-text-0);
    --ec-primary: var(--semi-color-primary);
    --ec-primary-hover: var(--semi-color-primary-hover);
    --ec-charcoal: var(--semi-color-text-1);
    --ec-slate: var(--semi-color-text-2);
    --ec-steel: var(--semi-color-text-3);
    --ec-muted: var(--semi-color-text-4);
    --ec-red: var(--semi-color-danger);
    --ec-red-deep: var(--semi-color-danger-active);
    --ec-red-soft: var(--semi-color-danger-light-default);
    --ec-green: var(--semi-color-success);
    --ec-green-deep: var(--semi-color-success-active);
    --ec-green-dark: var(--semi-color-success);
    --ec-green-soft: var(--semi-color-success-light-default);
    --ec-amber: var(--semi-color-warning);
    --ec-amber-soft: var(--semi-color-warning-light-default);
    --ec-teal: var(--semi-color-link);
    --ec-hairline: var(--semi-color-border);
    --ec-hairline-soft: var(--semi-color-fill-1);
    --ec-hairline-strong: #3d382f;
    --ec-accent: #c8a878;
    --ec-accent-soft: rgba(200, 168, 120, .16);
    --ec-rule: rgba(250, 247, 239, .16);
    --ec-rule-strong: rgba(250, 247, 239, .34);
    --ec-surface-2: var(--semi-color-bg-2);
    --ec-on-ink: #0b0b0b;
    --ec-red-ink: #f0a08c;
    --ec-green-ink: #8fd0a8;
    --ec-amber-ink: #e8c378;
    --ec-radius-card: var(--semi-border-radius-small);
    --ec-radius-input: var(--semi-border-radius-small);
    --ec-radius-pill: var(--semi-border-radius-small);
    --ec-font: var(--semi-font-family-regular);
    --ec-serif: "Source Serif 4", "Iowan Old Style", "Noto Serif SC",
      "Songti SC", "SimSun", Georgia, serif;
    --ec-mono: "JetBrains Mono", "Cascadia Mono", "Source Code Pro",
      ui-monospace, monospace;
  }

  /* 首帧兜底：视图容器一并压暗 + 深色 color-scheme，消除 React 挂载前的白闪。 */
  html, body, .stApp,
  [data-testid="stAppViewContainer"],
  [data-testid="stMain"] {
    background-color: var(--ec-canvas);
    color: var(--ec-ink);
    font-family: var(--ec-font);
  }

  html { color-scheme: dark; }

  .stApp {
    font-size: 16px;
    line-height: 1.55;
    -webkit-font-smoothing: antialiased;
  }

  .stApp, [data-testid="stAppViewContainer"] {
    background-image:
      radial-gradient(64% 42% at 50% 0%, rgba(179, 154, 114, .11), rgba(11, 11, 11, 0) 72%),
      radial-gradient(rgba(250, 247, 239, .032) 0.6px, transparent 0.6px);
    background-size: 100% 100%, 6px 6px;
    background-repeat: no-repeat, repeat;
  }

  .stApp p, .stApp li, .stApp label, .stApp input, .stApp textarea,
  .stApp button, .stApp select {
    font-family: var(--ec-font);
  }

  [data-testid="stHeader"] {
    background: transparent;
    border-bottom: 0;
    height: 0;
  }

  [data-testid="stToolbar"],
  [data-testid="stAppDeployButton"],
  #MainMenu,
  footer:not(.ec-footer) {
    display: none !important;
  }

  [data-testid="stToolbar"]:has([data-testid="stExpandSidebarButton"]) {
    display: flex !important;
  }

  [data-testid="stExpandSidebarButton"] {
    position: fixed;
    top: 14px;
    right: 14px;
    z-index: 999999;
    color: var(--ec-ink);
    background: var(--ec-surface-2);
    border: 1px solid var(--ec-rule);
    border-radius: 6px;
  }

  [data-testid="stMainBlockContainer"],
  .block-container {
    max-width: 1320px;
    padding: 22px 40px 80px;
  }

  [data-testid="stAppViewContainer"] {
    flex-direction: row-reverse;
  }

  [data-testid="stSidebar"] {
    background: #0e0e0d;
    border-left: 1px solid var(--ec-hairline);
  }

  [data-testid="stSidebar"]:not([data-collapsed="true"]) {
    width: 244px !important;
    min-width: 244px !important;
  }

  [data-testid="stSidebar"][data-collapsed="true"] {
    transform: translateX(300px);
  }

  [data-testid="stSidebarResizeHandle"] {
    display: none;
  }

  [data-testid="stSidebarContent"] {
    padding: 26px 22px 40px;
  }

  [data-testid="stSidebarCollapsedControl"] button {
    color: var(--ec-ink);
  }

  /* ---------- 报头 ---------- */
  .ec-masthead {
    display: grid;
    grid-template-columns: 1fr auto auto;
    align-items: end;
    gap: 28px;
    padding: 6px 0 14px;
    border-bottom: 2px solid var(--ec-rule-strong);
  }

  .ec-brand {
    display: inline-block;
    color: var(--ec-ink) !important;
    text-decoration: none !important;
    font-family: var(--ec-serif);
    font-size: 30px;
    font-weight: 600;
    line-height: .9;
    letter-spacing: -0.8px;
  }

  .ec-brand em {
    font-style: normal;
    color: var(--ec-accent);
  }

  .ec-brand span {
    display: block;
    margin-top: 7px;
    color: var(--ec-steel);
    font-family: var(--ec-mono);
    font-size: 9px;
    font-weight: 500;
    letter-spacing: 1.5px;
    text-transform: uppercase;
  }

  .ec-nav {
    display: flex;
    align-items: center;
    gap: 22px;
    padding-bottom: 2px;
  }

  .ec-nav a {
    color: var(--ec-slate) !important;
    font-family: var(--ec-mono);
    font-size: 11px;
    letter-spacing: .6px;
    text-decoration: none !important;
    padding-bottom: 4px;
    border-bottom: 1px solid transparent;
    transition: color 140ms ease, border-color 140ms ease;
  }

  .ec-nav a:hover {
    color: var(--ec-red) !important;
    border-bottom-color: var(--ec-accent);
  }

  .ec-edition {
    color: var(--ec-steel);
    font-family: var(--ec-mono);
    font-size: 9px;
    line-height: 1.7;
    letter-spacing: .7px;
    text-align: right;
    text-transform: uppercase;
  }

  .ec-live {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    margin-top: 5px;
    color: var(--ec-green-ink);
  }

  .ec-live::before {
    content: "";
    width: 6px;
    height: 6px;
    background: var(--ec-green);
    border-radius: 50%;
  }

  .ec-live--off {
    color: var(--ec-amber);
  }

  .ec-live--off::before {
    background: var(--ec-amber);
  }

  .ec-anchor {
    display: block;
    height: 0;
    scroll-margin-top: 24px;
  }

  /* ---------- 章节标题 ---------- */
  .ec-sec {
    display: grid;
    grid-template-columns: 170px minmax(0, 1fr);
    column-gap: 28px;
    row-gap: 6px;
    margin: 0 0 26px;
    padding-top: 30px;
  }

  .ec-sec-kicker {
    grid-column: 1;
    grid-row: 1 / span 2;
    padding-top: 9px;
    color: var(--ec-accent);
    font-family: var(--ec-mono);
    font-size: 9px;
    font-weight: 500;
    letter-spacing: 1.4px;
    line-height: 1.5;
    text-transform: uppercase;
  }

  .ec-sec h2 {
    grid-column: 2;
    grid-row: 1;
    margin: 0;
    padding: 0;
    color: var(--ec-ink);
    font-family: var(--ec-serif);
    font-size: 38px;
    font-weight: 500;
    line-height: 1.14;
    letter-spacing: -0.8px;
  }

  .ec-sec p {
    grid-column: 2;
    grid-row: 2;
    margin: 0;
    max-width: 72ch;
    color: var(--ec-slate);
    font-size: 14px;
    line-height: 1.65;
  }

  .ec-sec--compact {
    margin-bottom: 14px;
    padding-top: 22px;
  }

  .ec-sec--compact h2 {
    font-size: 27px;
    letter-spacing: -0.4px;
  }

  /* ---------- 试用区 ---------- */
  .st-key-echo-settings {
    padding: 18px 22px;
    background: var(--ec-surface);
    border: 1px solid var(--ec-hairline-strong);
    border-left: 3px solid var(--ec-accent);
    border-radius: 0;
    margin-bottom: 16px;
  }

  .ec-setting-label {
    margin: 0 0 3px;
    color: var(--ec-ink);
    font-family: var(--ec-mono);
    font-size: 10px;
    font-weight: 500;
    letter-spacing: 1px;
    text-transform: uppercase;
  }

  .ec-setting-copy {
    margin: 0;
    color: var(--ec-slate);
    font-size: 13px;
    line-height: 1.55;
  }

  .st-key-echo-single-input,
  .st-key-echo-batch-input {
    padding: 24px;
    background: var(--ec-surface);
    border: 1px solid var(--ec-hairline-strong);
    border-radius: 0;
    box-shadow: 0 18px 44px rgba(0, 0, 0, .45);
  }

  .ec-result-rule {
    height: 1px;
    margin: 32px 0 4px;
    background: var(--ec-rule-strong);
  }

  .ec-muted {
    color: var(--ec-steel) !important;
    font-size: 13px !important;
    margin: 0 !important;
  }

  .ec-note {
    padding: 12px 14px;
    border: 1px solid var(--ec-hairline);
    border-left: 3px solid var(--ec-accent);
    border-radius: 0;
    background: var(--ec-surface);
    color: var(--ec-slate);
    font-size: 12px;
    line-height: 1.6;
  }

  /* ---------- 状态标签 ---------- */
  .ec-badge {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 3px 7px;
    border-radius: 2px;
    font-family: var(--ec-mono);
    font-size: 9px;
    font-weight: 500;
    letter-spacing: .3px;
    line-height: 1.35;
    white-space: nowrap;
  }

  .ec-badge::before {
    content: "";
    width: 5px;
    height: 5px;
    border-radius: 50%;
    background: currentColor;
    opacity: .9;
  }

  .ec-chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 4px 9px;
    border: 1px solid var(--ec-hairline-strong);
    border-radius: 2px;
    background: var(--ec-surface);
    color: var(--ec-steel);
    font-family: var(--ec-mono);
    font-size: 9px;
    line-height: 1.5;
    letter-spacing: .2px;
  }

  .ec-chip strong {
    color: var(--ec-ink);
    font-weight: 600;
  }

  .ec-meta-row {
    display: flex;
    flex-wrap: wrap;
    gap: 7px;
    margin: 12px 0;
  }

  .ec-alert {
    display: grid;
    grid-template-columns: 26px 1fr;
    gap: 11px;
    margin: 10px 0;
    padding: 12px 14px;
    border: 1px solid;
    border-left-width: 3px;
    border-radius: 0;
  }

  .ec-alert-mark {
    display: grid;
    place-items: center;
    width: 24px;
    height: 24px;
    border-radius: 2px;
    font-family: var(--ec-mono);
    font-size: 12px;
    font-weight: 600;
    line-height: 1;
  }

  .ec-alert-title {
    margin-bottom: 2px;
    font-size: 12px;
    font-weight: 600;
    letter-spacing: .2px;
    line-height: 1.45;
  }

  .ec-alert-body {
    font-size: 12px;
    line-height: 1.6;
  }

  .ec-alert-body code {
    padding: 1px 4px;
    background: rgba(250, 247, 239, .08);
    font-family: var(--ec-mono);
    font-size: 11px;
  }

  .ec-alert--error {
    background: rgba(217, 99, 74, .10);
    border-color: rgba(217, 99, 74, .38);
    color: var(--ec-red-ink);
  }
  .ec-alert--error .ec-alert-mark { background: var(--ec-red-soft); color: var(--ec-red-ink); }

  .ec-alert--success {
    background: rgba(111, 174, 139, .10);
    border-color: rgba(111, 174, 139, .36);
    color: var(--ec-green-ink);
  }
  .ec-alert--success .ec-alert-mark { background: var(--ec-green-soft); color: var(--ec-green-ink); }

  .ec-alert--warning {
    background: rgba(217, 164, 65, .10);
    border-color: rgba(217, 164, 65, .36);
    color: var(--ec-amber-ink);
  }
  .ec-alert--warning .ec-alert-mark { background: var(--ec-amber-soft); color: var(--ec-amber-ink); }

  .ec-alert--info {
    background: var(--ec-surface);
    border-color: var(--ec-hairline-strong);
    color: var(--ec-slate);
  }
  .ec-alert--info .ec-alert-mark { background: var(--ec-surface-soft); color: var(--ec-teal); }

  /* ---------- 结果卡 ---------- */
  .ec-score {
    position: relative;
    padding: 26px;
    border: 1px solid var(--ec-rule);
    border-radius: 0;
    background: var(--ec-surface-2);
  }

  .ec-score::after {
    content: "SCORE";
    position: absolute;
    top: 12px;
    right: 14px;
    color: var(--ec-muted);
    font-family: var(--ec-mono);
    font-size: 8px;
    letter-spacing: 1.5px;
  }

  .ec-score-kicker {
    color: var(--ec-steel);
    font-family: var(--ec-mono);
    font-size: 9px;
    font-weight: 500;
    letter-spacing: 1.1px;
    text-transform: uppercase;
  }

  .ec-score .num {
    margin: 8px 0 14px;
    font-family: var(--ec-serif);
    font-size: 72px;
    font-weight: 500;
    line-height: 1;
    letter-spacing: -2px;
    font-variant-numeric: tabular-nums;
  }

  .ec-score .num small {
    margin-left: 2px;
    color: var(--ec-muted);
    font-family: var(--ec-mono);
    font-size: 13px;
    font-weight: 400;
    letter-spacing: 0;
  }

  .ec-score-foot {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 9px;
  }

  .ec-score-hint {
    color: var(--ec-steel);
    font-family: var(--ec-mono);
    font-size: 9px;
  }

  .ec-meter {
    margin: 14px 0;
  }

  .ec-meter-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 16px;
    margin-bottom: 6px;
  }

  .ec-meter-label {
    color: var(--ec-charcoal);
    font-size: 13px;
    font-weight: 500;
  }

  .ec-meter-weight {
    margin-left: 7px;
    color: var(--ec-steel);
    font-family: var(--ec-mono);
    font-size: 9px;
    font-weight: 400;
  }

  .ec-meter-score {
    color: var(--ec-ink);
    font-family: var(--ec-mono);
    font-size: 12px;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
  }

  .ec-meter-track {
    height: 6px;
    overflow: hidden;
    border-radius: 0;
    background: var(--ec-surface-soft);
  }

  .ec-meter-fill {
    height: 100%;
    border-radius: 0;
    transition: width 180ms ease;
  }

  .ec-dist-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    margin: 12px 0 5px;
  }

  .ec-dist-count {
    color: var(--ec-steel);
    font-family: var(--ec-mono);
    font-size: 9px;
    font-variant-numeric: tabular-nums;
  }

  .ec-card {
    height: 100%;
    padding: 22px;
    border: 1px solid var(--ec-rule);
    border-radius: 0;
    background: var(--ec-surface-2);
  }

  .ec-card-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 16px;
    margin-bottom: 14px;
    padding-bottom: 10px;
    border-bottom: 1px solid var(--ec-hairline);
  }

  .ec-card-head h3 {
    margin: 0;
    padding: 0;
    color: var(--ec-ink);
    font-family: var(--ec-serif);
    font-size: 19px;
    font-weight: 600;
    line-height: 1.35;
  }

  .ec-card-head span {
    color: var(--ec-steel);
    font-family: var(--ec-mono);
    font-size: 9px;
  }

  /* ---------- 表格 ---------- */
  .ec-table-wrap {
    overflow-x: auto;
    border: 1px solid var(--ec-rule);
    border-radius: 0;
    background: var(--ec-surface-2);
  }

  .ec-table {
    width: 100%;
    min-width: 900px;
    border-collapse: collapse;
    font-size: 12px;
    line-height: 1.55;
  }

  .ec-table thead th {
    padding: 10px 12px;
    border-bottom: 1px solid var(--ec-rule-strong);
    background: var(--ec-surface-soft);
    color: var(--ec-steel);
    font-family: var(--ec-mono);
    font-size: 8px;
    font-weight: 500;
    letter-spacing: .8px;
    text-align: left;
    text-transform: uppercase;
    white-space: nowrap;
  }

  .ec-table td {
    padding: 12px;
    border-bottom: 1px solid var(--ec-hairline-soft);
    color: var(--ec-charcoal);
    vertical-align: top;
  }

  .ec-table tbody tr:last-child td { border-bottom: 0; }
  .ec-table tbody tr:hover { background: rgba(250, 247, 239, .04); }

  /* ---------- Streamlit 控件 ---------- */
  .stApp [data-testid="stTextInputRootElement"],
  .stApp [data-testid="stTextAreaRootElement"],
  .stApp [data-testid="stSelectbox"] [role="group"] {
    border: 1px solid var(--ec-hairline-strong) !important;
    border-radius: 2px !important;
    background: var(--ec-surface-2) !important;
  }

  .stApp [data-testid="stTextInputRootElement"]:focus-within,
  .stApp [data-testid="stTextAreaRootElement"]:focus-within,
  .stApp [data-testid="stSelectbox"] [role="group"]:focus-within {
    border-color: var(--ec-accent) !important;
    box-shadow: 0 0 0 2px rgba(200, 168, 120, .16);
  }

  .stApp [data-baseweb="input"] input,
  .stApp [data-testid="stTextInputField"],
  .stApp [data-testid="stTextAreaRootElement"] textarea,
  .stApp [data-testid="stSelectbox"] input {
    color: var(--ec-ink) !important;
    font-size: 14px;
  }

  .stApp [data-testid="stTextAreaRootElement"] textarea {
    background: transparent !important;
    line-height: 1.6;
  }

  .stApp [data-testid="stWidgetLabel"] p {
    color: var(--ec-steel);
    font-family: var(--ec-mono);
    font-size: 10px;
    font-weight: 500;
    letter-spacing: .3px;
  }

  .stApp .stButton > button,
  .stApp [data-testid="stDownloadButton"] button,
  .stApp [data-testid="stFileUploader"] button {
    min-height: 42px;
    padding: 9px 18px;
    border: 1px solid var(--ec-rule-strong);
    border-radius: 2px;
    background: transparent;
    color: var(--ec-ink);
    font-family: var(--ec-mono);
    font-size: 11px;
    font-weight: 500;
    letter-spacing: .4px;
    line-height: 1.3;
    transition: background 180ms ease, color 180ms ease,
      border-color 180ms ease, transform 180ms ease, box-shadow 180ms ease;
  }

  .stApp .stButton > button:hover,
  .stApp [data-testid="stDownloadButton"] button:hover,
  .stApp [data-testid="stFileUploader"] button:hover {
    border-color: var(--ec-ink);
    background: var(--ec-ink);
    color: var(--ec-on-ink);
  }

  .stApp button[kind="primary"],
  .stApp [data-testid="stBaseButton-primary"] {
    border-color: var(--ec-ink) !important;
    background: var(--ec-ink) !important;
    color: var(--ec-on-ink) !important;
  }

  .stApp button[kind="primary"]:hover,
  .stApp [data-testid="stBaseButton-primary"]:hover {
    border-color: var(--ec-accent) !important;
    background: var(--ec-accent) !important;
    color: var(--ec-on-ink) !important;
  }

  .stApp button:focus-visible,
  .stApp [data-testid="stDownloadButton"] button:focus-visible {
    outline: 2px solid var(--ec-accent);
    outline-offset: 2px;
    box-shadow: none;
  }

  .st-key-run_single button,
  .st-key-run_batch button {
    min-width: 190px;
    min-height: 46px;
    padding: 11px 24px;
    font-size: 12px;
  }

  .st-key-load_example button {
    min-height: 36px;
    padding: 6px 14px;
    font-size: 10px;
  }

  .stApp [data-testid="stCheckbox"] label p {
    color: var(--ec-ink);
    font-size: 14px;
    font-weight: 600;
  }

  /* Streamlit 1.68 给复选框标签套了 nowrap + ellipsis 容器，长文案会被截断，强制允许换行 */
  .stApp [data-testid="stCheckbox"] .stMarkdownEllipsis {
    white-space: normal;
    overflow: visible;
    text-overflow: clip;
  }

  .stApp [data-testid="stCheckbox"] .stMarkdownEllipsis p {
    white-space: normal;
  }

  .stApp [data-testid="stCheckbox"] label > div:first-of-type {
    display: grid;
    place-items: center;
    width: 17px;
    height: 17px;
    border: 1.5px solid var(--ec-hairline-strong);
    border-radius: 2px;
    background: var(--ec-surface-2);
  }

  .stApp [data-testid="stCheckbox"][data-selected="true"] label > div:first-of-type {
    border-color: var(--ec-ink) !important;
    background: var(--ec-ink) !important;
  }

  .stApp [data-testid="stCheckbox"] svg {
    width: 11px;
    height: 11px;
  }

  .stApp [data-testid="stCheckbox"] svg polyline {
    fill: none;
    stroke: var(--ec-on-ink) !important;
    stroke-width: 2.2;
  }

  .stApp [data-testid="stCheckbox"] label:focus-within > div:first-of-type {
    box-shadow: 0 0 0 2px rgba(200, 168, 120, .22);
  }

  .stApp [data-testid="stCaptionContainer"] p {
    color: var(--ec-steel);
    font-family: var(--ec-mono);
    font-size: 9px;
    letter-spacing: .3px;
    line-height: 1.5;
  }

  .stApp [data-testid="stTabs"] [role="tablist"] {
    width: 100% !important;
    gap: 0;
    padding: 0;
    border: 0 !important;
    border-bottom: 1px solid var(--ec-rule-strong) !important;
    border-radius: 0;
    background: transparent;
    box-shadow: none;
  }

  .stApp [data-testid="stTab"] {
    min-height: 44px;
    margin-right: 28px;
    padding: 10px 2px;
    border: 0 !important;
    border-radius: 0;
    background: transparent;
    color: var(--ec-steel);
    cursor: pointer;
    transition: color 150ms ease, box-shadow 150ms ease;
  }

  .stApp [data-testid="stTab"] p {
    margin: 0 !important;
    color: inherit !important;
    font-family: var(--ec-mono) !important;
    font-size: 11px !important;
    font-weight: 500 !important;
    letter-spacing: .6px !important;
    text-transform: uppercase;
  }

  .stApp [data-testid="stTab"]:hover {
    background: transparent !important;
    color: var(--ec-red) !important;
  }

  .stApp [data-testid="stTab"][aria-selected="true"] {
    background: transparent !important;
    color: var(--ec-ink) !important;
    box-shadow: inset 0 -3px 0 var(--ec-accent);
  }

  .stApp [data-testid="stTab"][aria-selected="true"]:hover {
    background: transparent !important;
    color: var(--ec-ink) !important;
  }

  .stApp [data-testid="stTab"] .react-aria-SelectionIndicator {
    display: none !important;
  }

  .stApp [data-testid="stTabPanel"] {
    padding-top: 26px;
  }

  .stApp [data-testid="stExpander"] details {
    overflow: hidden;
    border: 1px solid var(--ec-hairline-strong);
    border-radius: 0;
    background: var(--ec-surface);
  }

  .stApp [data-testid="stExpander"] summary {
    padding: 13px 16px;
    color: var(--ec-ink);
    font-family: var(--ec-mono);
    font-size: 10px;
    font-weight: 500;
    letter-spacing: .4px;
  }

  .stApp [data-testid="stExpander"] summary:hover {
    background: var(--ec-surface-soft);
  }

  .stApp [data-testid="stFileUploaderDropzone"] {
    padding: 26px;
    border: 1px dashed var(--ec-hairline-strong);
    border-radius: 2px;
    background: var(--ec-surface);
  }

  .stApp [data-testid="stFileUploaderDropzone"]:hover {
    border-color: var(--ec-accent);
    background: rgba(200, 168, 120, .08);
  }

  .stApp [data-testid="stMetric"] {
    padding: 20px 22px;
    border: 1px solid var(--ec-rule);
    border-radius: 0;
    background: var(--ec-surface-2);
  }

  .stApp [data-testid="stMetricLabel"] p {
    color: var(--ec-steel);
    font-family: var(--ec-mono);
    font-size: 9px;
    letter-spacing: .6px;
    text-transform: uppercase;
  }

  .stApp [data-testid="stMetricValue"] {
    color: var(--ec-ink);
    font-family: var(--ec-serif);
    font-size: 40px;
    font-weight: 500;
    letter-spacing: -1px;
    font-variant-numeric: tabular-nums;
  }

  .stApp [data-testid="stDataFrame"] {
    overflow: hidden;
    border: 1px solid var(--ec-rule);
    border-radius: 0;
  }

  .stApp [data-testid="stSpinner"] p {
    color: var(--ec-steel);
    font-family: var(--ec-mono);
    font-size: 10px;
  }

  /* ---------- 侧边栏 ---------- */
  .ec-side-brand {
    display: flex;
    align-items: center;
    gap: 12px;
    padding-bottom: 20px;
    margin-bottom: 22px;
    border-bottom: 2px solid var(--ec-rule-strong);
  }

  .ec-side-mark {
    display: grid;
    place-items: center;
    width: 38px;
    height: 38px;
    border-radius: 0;
    background: var(--ec-ink);
    color: var(--ec-on-ink);
    font-family: var(--ec-serif);
    font-size: 19px;
    font-weight: 600;
  }

  .ec-side-name {
    color: var(--ec-ink);
    font-family: var(--ec-serif);
    font-size: 19px;
    font-weight: 600;
    line-height: 1.1;
  }

  .ec-side-sub {
    margin-top: 3px;
    color: var(--ec-steel);
    font-family: var(--ec-mono);
    font-size: 8px;
    font-weight: 500;
    letter-spacing: 1px;
    text-transform: uppercase;
  }

  .ec-side-copy {
    margin: 0 0 22px !important;
    color: var(--ec-slate) !important;
    font-size: 13px !important;
    line-height: 1.65 !important;
  }

  .ec-side-label {
    margin: 0 0 10px;
    color: var(--ec-accent);
    font-family: var(--ec-mono);
    font-size: 9px;
    font-weight: 500;
    letter-spacing: 1.2px;
    text-transform: uppercase;
  }

  .ec-weight-row {
    display: flex;
    justify-content: space-between;
    gap: 12px;
    margin: 10px 0 5px;
    color: var(--ec-charcoal);
    font-size: 12px;
  }

  .ec-weight-row strong {
    color: var(--ec-ink);
    font-family: var(--ec-mono);
    font-size: 10px;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
  }

  .ec-weight-track {
    height: 3px;
    margin-bottom: 10px;
    overflow: hidden;
    border-radius: 0;
    background: var(--ec-hairline);
  }

  .ec-weight-fill {
    height: 100%;
    border-radius: 0;
    background: var(--ec-accent);
  }

  .ec-legend-row {
    display: flex;
    align-items: flex-start;
    gap: 9px;
    padding: 7px 0;
    border-bottom: 1px dotted var(--ec-hairline);
    color: var(--ec-steel);
    font-size: 11px;
    line-height: 1.5;
  }

  .ec-legend-row:last-child { border-bottom: 0; }
  .ec-legend-row .ec-badge { flex: 0 0 auto; margin-top: 1px; }

  .ec-footer {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    gap: 12px 24px;
    margin-top: 54px;
    padding-top: 14px;
    border-top: 1px solid var(--ec-rule);
    color: var(--ec-steel);
    font-family: var(--ec-mono);
    font-size: 9px;
    letter-spacing: .4px;
    line-height: 1.6;
  }

  .ec-side-key {
    margin: 0;
    color: var(--ec-slate);
    font-size: 11px;
    line-height: 1.7;
  }

  .ec-side-note {
    margin-top: 22px;
    padding: 12px 14px;
    border: 1px solid var(--ec-hairline-strong);
    border-left: 3px solid var(--ec-accent);
    border-radius: 0;
    background: rgba(200, 168, 120, .07);
    color: var(--ec-slate);
    font-size: 11px;
    line-height: 1.6;
  }

  /* ---------- 评估页顶部返回条 ---------- */
  .st-key-echo-app-bar {
    margin: 4px 0 0;
  }

  .stApp .st-key-back_home .stButton > button,
  .stApp .st-key-side_back .stButton > button {
    width: auto;
    min-height: 36px;
    padding: 6px 14px;
    font-size: 10px;
  }

  /* ---------- 浮现动效 ---------- */
  @keyframes ec-rise {
    from { opacity: 0; transform: translateY(12px); }
    to { opacity: 1; transform: none; }
  }

  @keyframes ec-safety {
    to { opacity: 1; }
  }

  /* 组件挂载前先藏起来，避免先闪现再动画；1.5s 后无论如何放行。 */
  .stApp:not(.ec-ready) .ec-masthead,
  .stApp:not(.ec-ready) .st-key-echo-app-bar,
  .stApp:not(.ec-ready) .ec-sec,
  .stApp:not(.ec-ready) .st-key-echo-settings,
  .stApp:not(.ec-ready) .st-key-echo-single-input,
  .stApp:not(.ec-ready) .st-key-echo-batch-input {
    opacity: 0;
    animation: ec-safety 0s linear 1.5s forwards;
  }

  .stApp.ec-ready .ec-masthead {
    animation: ec-rise .7s cubic-bezier(.22, .61, .36, 1) .04s both;
  }

  .stApp.ec-ready .st-key-echo-app-bar {
    animation: ec-rise .7s cubic-bezier(.22, .61, .36, 1) .1s both;
  }

  .stApp.ec-ready .ec-sec {
    animation: ec-rise .75s cubic-bezier(.22, .61, .36, 1)
      calc(.16s + var(--ec-i, 0) * 70ms) both;
  }

  .stApp.ec-ready .ec-result-rule,
  .stApp.ec-ready .ec-card,
  .stApp.ec-ready .ec-score,
  .stApp.ec-ready .ec-meta-row,
  .stApp.ec-ready .ec-dist-row {
    animation: ec-rise .6s cubic-bezier(.22, .61, .36, 1) .1s both;
  }

  /* ---------- 小动画 ---------- */
  @keyframes ec-grow {
    from { transform: scaleX(0); }
    to { transform: none; }
  }

  @keyframes ec-pop {
    from { opacity: 0; transform: translateY(10px) scale(.97); }
    to { opacity: 1; transform: none; }
  }

  @keyframes ec-pulse {
    0%, 100% { box-shadow: 0 0 0 0 rgba(111, 174, 139, .5); }
    60% { box-shadow: 0 0 0 6px rgba(111, 174, 139, 0); }
  }

  @keyframes ec-pulse-amber {
    0%, 100% { box-shadow: 0 0 0 0 rgba(217, 164, 65, .5); }
    60% { box-shadow: 0 0 0 6px rgba(217, 164, 65, 0); }
  }

  .ec-meter-fill {
    transform-origin: left center;
    animation: ec-grow .9s cubic-bezier(.22, .61, .36, 1) .12s both;
  }

  .ec-weight-fill {
    transform-origin: left center;
    animation: ec-grow 1s cubic-bezier(.22, .61, .36, 1) .2s both;
  }

  .ec-score .num {
    animation: ec-pop .7s cubic-bezier(.22, .61, .36, 1) .18s both;
  }

  .ec-live::before {
    animation: ec-pulse 2.6s ease-in-out infinite;
  }

  .ec-live--off::before {
    animation: ec-pulse-amber 2.6s ease-in-out infinite;
  }

  .ec-alert-mark {
    animation: ec-pop .5s cubic-bezier(.22, .61, .36, 1) both;
  }

  .ec-card,
  .ec-score {
    transition: transform .3s cubic-bezier(.22, .61, .36, 1),
      border-color .3s ease, box-shadow .3s ease;
  }

  .ec-card:hover {
    transform: translateY(-3px);
    border-color: var(--ec-accent);
    box-shadow: 0 18px 40px rgba(0, 0, 0, .5);
  }

  .ec-score:hover {
    border-color: var(--ec-accent);
  }

  .ec-table tbody tr {
    transition: background-color .2s ease;
  }

  .stApp .stButton > button:active,
  .stApp [data-testid="stDownloadButton"] button:active,
  .stApp [data-testid="stFileUploader"] button:active {
    transform: translateY(1px);
  }

  /* ---------- 页面转场：首页 → 工作台 ---------- */
  @keyframes ec-leave {
    from { opacity: 1; transform: scale(1); }
    to { opacity: 0; transform: scale(1.018); }
  }

  .stApp.ec-leaving [data-testid="stAppViewContainer"] {
    transform-origin: 50% 42%;
    animation: ec-leave .38s cubic-bezier(.4, 0, .6, 1) forwards;
  }

  /* ---------- 分析按钮加载态 ---------- */
  @keyframes ec-spin { to { transform: rotate(360deg); } }

  .st-key-run-single-busy button,
  .st-key-run-batch-busy button {
    cursor: progress;
  }

  .st-key-run-single-busy button::before,
  .st-key-run-batch-busy button::before {
    content: "";
    flex: none;
    width: 12px;
    height: 12px;
    margin-right: 9px;
    border: 2px solid rgba(11, 11, 11, .28);
    border-top-color: var(--ec-on-ink);
    border-radius: 50%;
    animation: ec-spin .8s linear infinite;
  }

  /* ---------- 结果区骨架屏与分阶段进度 ---------- */
  @keyframes ec-shimmer {
    from { background-position: -460px 0; }
    to { background-position: 460px 0; }
  }

  .ec-skel {
    overflow: hidden;
    background: var(--ec-surface-soft);
    background-image: linear-gradient(90deg,
      rgba(250, 247, 239, 0) 0%, rgba(250, 247, 239, .07) 50%, rgba(250, 247, 239, 0) 100%);
    background-size: 460px 100%;
    background-repeat: no-repeat;
    animation: ec-shimmer 1.5s ease-in-out infinite;
  }

  .ec-skel-wrap {
    margin: 18px 0 6px;
    padding: 22px;
    border: 1px solid var(--ec-rule);
    background: var(--ec-surface-2);
  }

  .ec-stages {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
    margin-bottom: 20px;
    font-family: var(--ec-mono);
    font-size: 10px;
    letter-spacing: .8px;
  }

  @keyframes ec-stage-on {
    0%, 100% { color: var(--ec-muted); }
    8%, 28% { color: var(--ec-accent); }
  }

  .ec-stage { animation: ec-stage-on 2.7s ease-in-out infinite; color: var(--ec-muted); }
  .ec-stage--2 { animation-delay: .9s; }
  .ec-stage--3 { animation-delay: 1.8s; }
  .ec-stage-sep { color: var(--ec-hairline-strong); }

  .ec-skel-grid {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1.7fr);
    gap: 22px;
  }

  .ec-skel-score { height: 172px; }
  .ec-skel-line { height: 13px; margin: 12px 0; }
  .ec-skel-block { height: 92px; margin-top: 18px; }

  @media (max-width: 900px) {
    .ec-skel-grid { grid-template-columns: 1fr; }
    .ec-skel-score { height: 120px; }
  }

  /* ---------- 文本框快捷工具与实时统计 ---------- */
  .ec-ta-tools {
    position: absolute;
    top: 0;
    right: 0;
    z-index: 6;
    display: flex;
    gap: 6px;
  }

  .ec-ta-tools button {
    padding: 2px 9px;
    border: 1px solid var(--ec-hairline-strong);
    border-radius: 2px;
    background: var(--ec-surface);
    color: var(--ec-steel);
    font-family: var(--ec-mono);
    font-size: 9px;
    letter-spacing: .6px;
    cursor: pointer;
    transition: border-color .2s ease, color .2s ease, background .2s ease;
  }

  .ec-ta-tools button:hover {
    border-color: var(--ec-accent);
    color: var(--ec-accent);
    background: var(--ec-accent-soft);
  }

  .ec-ta-stats {
    display: flex;
    align-items: baseline;
    gap: 12px;
    margin-top: 6px;
  }

  .ec-ta-hint {
    color: var(--ec-muted);
    font-family: var(--ec-mono);
    font-size: 9px;
    letter-spacing: .4px;
  }

  .ec-ta-lang {
    margin-left: auto;
    color: var(--ec-accent);
    font-family: var(--ec-mono);
    font-size: 9px;
    letter-spacing: .4px;
  }

  .ec-ta-count {
    color: var(--ec-steel);
    font-family: var(--ec-mono);
    font-size: 10px;
    font-variant-numeric: tabular-nums;
  }

  /* ---------- 四维得分：桌面端 2×2 网格卡片 ---------- */
  .ec-dim-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px;
    margin: 14px 0;
  }

  .ec-dim-grid .ec-meter {
    margin: 0;
    padding: 15px 18px;
    border: 1px solid var(--ec-rule);
    background: var(--ec-surface-2);
    transition: border-color .3s ease;
  }

  .ec-dim-grid .ec-meter:hover { border-color: var(--ec-accent); }

  @media (max-width: 900px) {
    .ec-dim-grid { grid-template-columns: 1fr; }
  }

  /* ---------- 逐句对齐：筛选胶囊 ---------- */
  .ec-filter-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    margin: 4px 0 12px;
  }

  .ec-filter-label {
    margin-right: 4px;
    color: var(--ec-muted);
    font-family: var(--ec-mono);
    font-size: 9px;
    letter-spacing: 1px;
    text-transform: uppercase;
  }

  .ec-pill {
    padding: 4px 12px;
    border: 1px solid var(--ec-hairline-strong);
    border-radius: 2px;
    background: transparent;
    color: var(--ec-slate);
    font-family: var(--ec-mono);
    font-size: 10px;
    letter-spacing: .5px;
    cursor: pointer;
    transition: border-color .2s ease, color .2s ease, background .2s ease;
  }

  .ec-pill:hover { border-color: var(--ec-accent); color: var(--ec-ink); }

  .ec-pill.is-active {
    border-color: var(--ec-accent);
    background: var(--ec-accent-soft);
    color: var(--ec-accent);
  }

  .ec-pill em { font-style: normal; opacity: .65; }

  /* ---------- 逐句对齐：主详情双层结构行 ---------- */
  .ec-align-list {
    border: 1px solid var(--ec-rule);
    background: var(--ec-surface-2);
  }

  .ec-align {
    border-bottom: 1px solid var(--ec-hairline-soft);
    border-left: 2px solid transparent;
    transition: background-color .2s ease;
  }

  .ec-align:last-child { border-bottom: 0; }
  .ec-align:hover { background: rgba(250, 247, 239, .025); }
  .ec-align--ok { border-left-color: rgba(111, 174, 139, .55); }
  .ec-align--warn { border-left-color: rgba(217, 164, 65, .6); }
  .ec-align--bad { border-left-color: rgba(217, 99, 74, .65); }
  .ec-align--review { border-left-color: rgba(139, 143, 149, .5); }

  .ec-align-main {
    display: grid;
    grid-template-columns: 46px minmax(0, 1fr) minmax(0, 1fr) auto 84px;
    grid-template-areas: "idx src tgt status score";
    gap: 8px 16px;
    align-items: start;
    padding: 14px 16px 12px;
  }

  .ec-align-idx {
    grid-area: idx;
    padding-top: 14px;
    color: var(--ec-muted);
    font-family: var(--ec-mono);
    font-size: 10px;
  }

  .ec-align-src { grid-area: src; }
  .ec-align-tgt { grid-area: tgt; }
  .ec-align-status { grid-area: status; padding-top: 12px; }

  .ec-align-score {
    grid-area: score;
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 2px;
  }

  .ec-align-score-num {
    color: var(--ec-ink);
    font-family: var(--ec-mono);
    font-size: 17px;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
  }

  .ec-align-side {
    display: block;
    margin-bottom: 4px;
    color: var(--ec-muted);
    font-family: var(--ec-mono);
    font-size: 8px;
    letter-spacing: 1px;
    text-transform: uppercase;
  }

  .ec-align-score .ec-align-side { margin: 0; }

  .ec-align-text {
    color: var(--ec-charcoal);
    font-size: 13px;
    line-height: 1.65;
    overflow-wrap: anywhere;
  }

  .ec-align-detail {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-start;
    justify-content: space-between;
    gap: 10px 18px;
    margin: 0 16px;
    padding: 10px 0 13px 46px;
    border-top: 1px dashed var(--ec-hairline);
  }

  .ec-align-reason {
    flex: 1 1 320px;
    margin: 0;
    color: var(--ec-slate);
    font-size: 12px;
    line-height: 1.7;
  }

  .ec-align-tags {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    flex: none;
  }

  @media (max-width: 900px) {
    .ec-align-main {
      grid-template-columns: 38px minmax(0, 1fr) auto;
      grid-template-areas:
        "idx src score"
        "idx tgt status";
      row-gap: 12px;
    }
    .ec-align-idx { padding-top: 2px; }
    .ec-align-status { justify-self: end; padding-top: 2px; }
    .ec-align-detail { padding-left: 0; }
  }

  /* ---------- 复制报告摘要 + Toast ---------- */
  .ec-copy-btn {
    width: 100%;
    min-height: 42px;
    padding: 9px 18px;
    border: 1px solid var(--ec-rule-strong);
    border-radius: 2px;
    background: transparent;
    color: var(--ec-ink);
    font-family: var(--ec-mono);
    font-size: 11px;
    font-weight: 500;
    letter-spacing: .4px;
    cursor: pointer;
    transition: background 180ms ease, color 180ms ease, border-color 180ms ease;
  }

  .ec-copy-btn:hover {
    border-color: var(--ec-ink);
    background: var(--ec-ink);
    color: var(--ec-on-ink);
  }

  .ec-toast {
    position: fixed;
    bottom: 30px;
    left: 50%;
    z-index: 999998;
    padding: 10px 20px;
    border: 1px solid var(--ec-accent);
    background: var(--ec-surface-2);
    color: var(--ec-ink);
    font-family: var(--ec-mono);
    font-size: 11px;
    letter-spacing: .8px;
    opacity: 0;
    transform: translateX(-50%) translateY(10px);
    transition: opacity .25s ease, transform .25s ease;
    pointer-events: none;
  }

  .ec-toast.is-on {
    opacity: 1;
    transform: translateX(-50%) translateY(0);
  }

  /* ---------- 下拉弹层 ---------- */
  [data-baseweb="popover"] [role="listbox"],
  [data-testid="stSelectboxVirtualDropdown"] {
    background: var(--ec-surface-2) !important;
    border: 1px solid var(--ec-rule-strong) !important;
    border-radius: 2px !important;
  }

  [data-baseweb="popover"] [role="option"] {
    background: transparent !important;
    color: var(--ec-ink) !important;
    font-family: var(--ec-font);
    font-size: 13px;
  }

  [data-baseweb="popover"] [role="option"]:hover,
  [data-baseweb="popover"] [role="option"][aria-selected="true"] {
    background: var(--ec-accent-soft) !important;
  }

  /* ---------- 配置窗口与评分溯源 ---------- */
  [data-testid="stDialog"] [role="dialog"] {
    background: var(--ec-surface) !important;
    border: 1px solid var(--ec-rule-strong) !important;
    border-radius: 2px !important;
    color: var(--ec-ink) !important;
  }

  .stApp .st-key-open_config_top .stButton > button,
  .stApp .st-key-open_config_settings .stButton > button,
  .stApp .st-key-open_config_side .stButton > button {
    min-height: 36px;
    padding: 6px 14px;
    font-size: 10px;
  }

  .ec-cfg-banner {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    margin-bottom: 14px;
    padding: 11px 14px;
    border: 1px solid var(--ec-hairline-strong);
    border-left: 3px solid var(--ec-accent);
    background: var(--ec-surface-2);
  }

  .ec-cfg-section {
    margin: 14px 0 8px;
    padding-bottom: 5px;
    border-bottom: 1px solid var(--ec-hairline);
    color: var(--ec-accent);
    font-family: var(--ec-mono);
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 1px;
    text-transform: uppercase;
  }

  .ec-trace-formula {
    margin: 10px 0 16px;
    padding: 16px 20px;
    border: 1px solid var(--ec-rule);
    border-left: 3px solid var(--ec-accent);
    background: var(--ec-surface-2);
  }

  .ec-trace-formula-kicker {
    margin-bottom: 6px;
    color: var(--ec-accent);
    font-family: var(--ec-mono);
    font-size: 9px;
    letter-spacing: 1.2px;
    text-transform: uppercase;
  }

  .ec-trace-formula-eq {
    color: var(--ec-ink);
    font-family: var(--ec-mono);
    font-size: 13px;
    line-height: 1.65;
    word-break: break-word;
  }

  .ec-trace-kpis {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 10px;
    margin: 12px 0 18px;
  }

  .ec-trace-kpi {
    padding: 12px 14px;
    border: 1px solid var(--ec-hairline-strong);
    background: var(--ec-surface);
  }

  .ec-trace-kpi-label {
    color: var(--ec-steel);
    font-family: var(--ec-mono);
    font-size: 9px;
    letter-spacing: .6px;
    text-transform: uppercase;
  }

  .ec-trace-kpi-val {
    margin-top: 4px;
    color: var(--ec-ink);
    font-family: var(--ec-serif);
    font-size: 20px;
    font-weight: 600;
    line-height: 1.25;
  }

  .ec-trace-kpi-sub {
    margin-top: 3px;
    color: var(--ec-slate);
    font-size: 11px;
    line-height: 1.45;
  }

  .ec-tag {
    display: inline-block;
    padding: 2px 6px;
    border: 1px solid var(--ec-hairline-strong);
    border-radius: 2px;
    background: var(--ec-surface-soft);
    color: var(--ec-slate);
    font-family: var(--ec-mono);
    font-size: 9px;
    white-space: nowrap;
  }

  .ec-tag--model { border-color: rgba(111, 174, 139, .45); color: #8fd0a8; }
  .ec-tag--default { border-color: rgba(217, 164, 65, .45); color: #e8c378; }
  .ec-tag--excluded { border-color: rgba(139, 143, 149, .35); color: #8b8f95; }
  .ec-tag--diff { border-color: rgba(217, 99, 74, .5); color: #f0a08c; }

  .ec-passage-box {
    padding: 16px 18px;
    border: 1px solid var(--ec-rule);
    background: var(--ec-surface);
    color: var(--ec-charcoal);
    font-size: 14px;
    line-height: 1.75;
    min-height: 112px;
    word-break: break-word;
  }

  .ec-passage-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
    margin-bottom: 8px;
    padding-bottom: 6px;
    border-bottom: 1px solid var(--ec-hairline);
    color: var(--ec-steel);
    font-family: var(--ec-mono);
    font-size: 9px;
    letter-spacing: .8px;
    text-transform: uppercase;
  }

  mark.ec-hl {
    padding: 1px 4px;
    border-radius: 2px;
    font-weight: 500;
  }

  .ec-slot-list {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-top: 10px;
  }

  @media (max-width: 900px) {
    .ec-trace-kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  }

  @media (max-width: 640px) {
    .ec-trace-kpis { grid-template-columns: 1fr; }
  }

  @media (prefers-reduced-motion: reduce) {
    .stApp:not(.ec-ready) .ec-masthead,
    .stApp:not(.ec-ready) .st-key-echo-app-bar,
    .stApp:not(.ec-ready) .ec-sec,
    .stApp:not(.ec-ready) .st-key-echo-settings,
    .stApp:not(.ec-ready) .st-key-echo-single-input,
    .stApp:not(.ec-ready) .st-key-echo-batch-input {
      opacity: 1;
      animation: none;
    }

    .stApp.ec-ready .ec-masthead,
    .stApp.ec-ready .st-key-echo-app-bar,
    .stApp.ec-ready .ec-sec,
    .stApp.ec-ready .ec-result-rule,
    .stApp.ec-ready .ec-card,
    .stApp.ec-ready .ec-score,
    .stApp.ec-ready .ec-meta-row,
    .stApp.ec-ready .ec-dist-row {
      animation: none;
    }
  }

  @media (max-width: 900px) {
    [data-testid="stMainBlockContainer"],
    .block-container { padding: 18px 22px 56px; }
    .ec-masthead { grid-template-columns: 1fr auto; }
    .ec-nav { display: none; }
    .ec-sec { grid-template-columns: 1fr; row-gap: 4px; }
    .ec-sec-kicker, .ec-sec h2, .ec-sec p { grid-column: 1; grid-row: auto; }
    .ec-sec-kicker { padding-top: 0; }
    .ec-sec h2 { font-size: 31px; }
  }

  @media (max-width: 640px) {
    .ec-masthead { grid-template-columns: 1fr; gap: 10px; }
    .ec-edition { text-align: left; }
    .st-key-echo-single-input,
    .st-key-echo-batch-input,
    .st-key-echo-settings { padding: 16px; }
    .ec-sec h2 { font-size: 27px; }
  }

  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after {
      transition-duration: .01ms !important;
      animation-duration: .01ms !important;
      animation-iteration-count: 1 !important;
    }
  }
</style>

"""
st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

# ============================================================
# 3. 小工具函数：把结果里的数字 / 状态变成好看的展示
# ============================================================


def _score_text(value) -> str:
    """分数统一显示为两位小数；没有证据时写「未评估」，不拿 0 分冒充。"""
    if value is None:
        return "未评估"
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return "未评估"


def _to_ratio(value) -> float:
    """0-100 的分数转成 0-1，给进度条用。"""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(v / 100.0, 1.0))


def _grade(score) -> tuple[str, str, str]:
    """按综合分给一个等级、前景色和浅底色。"""
    if score is None:
        return "未评估", "#a8a296", "rgba(139, 143, 149, .16)"
    v = float(score)
    if v >= 85:
        return "优秀", "#8fd0a8", "rgba(111, 174, 139, .16)"
    if v >= 70:
        return "良好", "#9cc3d6", "rgba(127, 168, 189, .16)"
    if v >= 55:
        return "一般", "#e8c378", "rgba(217, 164, 65, .16)"
    return "偏低", "#f0a08c", "rgba(217, 99, 74, .16)"


def _status(status: str) -> dict:
    return STATUS_META.get(status, STATUS_META["needs_review"])


def _badge(status: str) -> str:
    """把英文状态渲染成浅底胶囊标签。未知状态一律当「需复核」。"""
    meta = _status(status)
    return (
        f'<span class="ec-badge" style="background:{meta["bg"]};color:{meta["fg"]}">'
        f"{html.escape(meta['label'])}</span>"
    )


def _bar_row(label: str, score, weight: float = None, color: str = "#c8a878") -> str:
    """一维分数条：左边名称，中间进度条，右边分数。

    注意必须输出单行、无缩进的 HTML：st.markdown 里带 4 空格缩进的多行片段
    会被当作 Markdown 代码块原样显示（而不是渲染成 DOM）。
    """
    ratio = _to_ratio(score)
    weight_text = f"权重 {weight * 100:.0f}%" if weight is not None else ""
    weight_html = f'<span class="ec-meter-weight">{weight_text}</span>' if weight_text else ""
    return (
        '<div class="ec-meter">'
        '<div class="ec-meter-head">'
        f'<span class="ec-meter-label">{html.escape(label)}{weight_html}</span>'
        f'<span class="ec-meter-score">{_score_text(score)}</span>'
        "</div>"
        '<div class="ec-meter-track">'
        f'<div class="ec-meter-fill" style="width:{ratio * 100:.1f}%;background:{color}"></div>'
        "</div>"
        "</div>"
    )


def _escaped(value) -> str:
    """往 HTML 表格里塞文本前先转义，防止译文里的尖括号破坏页面。"""
    text = "" if value is None else str(value)
    return html.escape(text).replace("\n", "<br>")


def _alert(kind: str, title: str, body: str = "") -> None:
    """统一的提示条。body 需先由调用方转义。"""
    marks = {"error": "!", "warning": "!", "success": "✓", "info": "i"}
    mark = marks.get(kind, "i")
    st.markdown(
        f'<div class="ec-alert ec-alert--{kind}" role="alert">'
        f'<div class="ec-alert-mark">{mark}</div>'
        f'<div><div class="ec-alert-title">{html.escape(title)}</div>'
        f'<div class="ec-alert-body">{body}</div></div></div>',
        unsafe_allow_html=True,
    )


_sec_index = 0


def _section_header(kicker: str, title: str, description: str = "", *, compact: bool = False) -> None:
    global _sec_index
    _sec_index += 1
    klass = "ec-sec ec-sec--compact" if compact else "ec-sec"
    desc = f"<p>{html.escape(description)}</p>" if description else ""
    st.markdown(
        f'<div class="{klass}" style="--ec-i:{_sec_index}">'
        f'<div class="ec-sec-kicker">{html.escape(kicker)}</div>'
        f"<h2>{html.escape(title)}</h2>{desc}</div>",
        unsafe_allow_html=True,
    )


# ============================================================
# 4. 视图切换、输入草稿与巴别塔组件
# ============================================================

VIEW_HOME = "home"
VIEW_APP = "app"

if "view" not in st.session_state:
    st.session_state["view"] = VIEW_APP if st.query_params.get("view") == VIEW_APP else VIEW_HOME


def _goto(view: str) -> None:
    """切换首页 / 评估应用，并把视图写进地址栏，方便直接分享链接。"""
    st.session_state["view"] = view
    st.query_params["view"] = view
    st.rerun()


_ASSET_DIR = Path(__file__).with_name("assets") / "babel_globe"
_babel_globe = st.components.v2.component(
    "babel_globe",
    html=(_ASSET_DIR / "babel_globe.html").read_text(encoding="utf-8"),
    css=(_ASSET_DIR / "babel_globe.css").read_text(encoding="utf-8"),
    js=(_ASSET_DIR / "babel_globe.js").read_text(encoding="utf-8"),
)

# 进入评估页时给 .stApp 挂上 ec-ready，触发一次性的浮现动效；
# 组件卸载（回到首页）时摘掉，下次进入重新播放。
_reveal = st.components.v2.component(
    "echo_reveal",
    html="",
    css="",
    js=(
        "export default function (component) {\n"
        "  var app = document.querySelector('.stApp');\n"
        "  if (app) { app.classList.add('ec-ready'); }\n"
        "  return function () {\n"
        "    if (app) { app.classList.remove('ec-ready'); }\n"
        "  };\n"
        "}\n"
    ),
)

# 首页离场转场：点击 / Enter 触发进入工作台时，先播放 380ms 缩放淡出，
# 覆盖 websocket 往返时间，替代生硬硬切。
_HOME_JS = """
export default function () {
  var doc = document;
  var leaveTimer = 0;
  function mark() {
    var app = doc.querySelector('.stApp');
    if (!app) { return; }
    app.classList.add('ec-leaving');
    clearTimeout(leaveTimer);
    // 兜底：1.4s 后强制摘掉离场类，任何情况下都不让页面停在透明态
    leaveTimer = setTimeout(function () { app.classList.remove('ec-leaving'); }, 1400);
  }
  function enter() {
    var btn = doc.querySelector('.st-key-cta_babel button');
    if (!btn || btn.disabled) { return; }
    mark();
    btn.click();
  }
  function onKey(e) {
    if (e.key !== 'Enter' || e.repeat) { return; }
    var tag = ((e.target && e.target.tagName) || '').toLowerCase();
    if (tag === 'input' || tag === 'textarea' || tag === 'button') { return; }
    enter();
  }
  function onClick(e) {
    if (e.target.closest && e.target.closest('.st-key-cta_babel button')) { mark(); }
  }
  doc.addEventListener('keydown', onKey);
  doc.addEventListener('click', onClick);
  return function () {
    clearTimeout(leaveTimer);
    doc.removeEventListener('keydown', onKey);
    doc.removeEventListener('click', onClick);
    var app = doc.querySelector('.stApp');
    if (app) { app.classList.remove('ec-leaving'); }
  };
}
"""

_home_js = st.components.v2.component("echo_home_js", html="", css="", js=_HOME_JS)

# 工作台微交互：文本框粘贴/清空/实时统计、Ctrl+Enter 提交、
# 字符集自动识别展示、对齐筛选胶囊、复制报告摘要 + Toast。
# 全部为纯前端增强，不改变 Streamlit 的服务端状态语义。
_DESK_JS = r"""
export default function () {
  var doc = document;
  var seen = new WeakSet();

  function statsText(text) {
    if (!text.trim()) { return '0 words · 0 sentences'; }
    var cjk = (text.match(/[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]/g) || []).length;
    var words = (text
      .replace(/[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]/g, ' ')
      .match(/[A-Za-z0-9\u00c0-\u024f''-]+/g) || []).length;
    var sentences = text.split(/[.!?\u3002\uff01\uff1f;\uff1b\n]+/)
      .filter(function (s) { return s.trim().length > 0; }).length;
    if (cjk >= words) { return (cjk + words) + ' \u5b57 · ' + sentences + ' \u53e5'; }
    return words + (words === 1 ? ' word · ' : ' words · ') +
      sentences + (sentences === 1 ? ' sentence' : ' sentences');
  }

  function detectLang(text) {
    if (!text.trim()) { return null; }
    var cjk = (text.match(/[\u4e00-\u9fff]/g) || []).length;
    var latin = (text.match(/[A-Za-z]/g) || []).length;
    if (cjk > latin) { return '\u7b80\u4f53\u4e2d\u6587'; }
    if (latin > 0) { return 'English'; }
    return null;
  }

  /* 语言仍为「未指定」时，把选择框展示更新为识别到的语言（仅展示层），
     并在对应文本框右下角亮出识别徽标，折叠抽屉收起时也能看到。 */
  function showLang(key, label) {
    var box = doc.querySelector('.st-key-' + key);
    if (box) {
      // Streamlit 1.6x 的 selectbox 是 react-aria ComboBox，值在 combobox input 上；
      // 直接改 DOM value 只影响展示，不触发 React 状态，下一次 rerun 自然还原。
      var input = box.querySelector('input[role="combobox"]');
      if (input) {
        if ((input.value || '').trim() === '\u672a\u6307\u5b9a') {
          input.value = label + '\uff08\u8bc6\u522b\uff09';
        }
      } else {
        var nodes = box.querySelectorAll('[data-baseweb="select"] div, [data-baseweb="select"] span');
        for (var i = 0; i < nodes.length; i++) {
          var n = nodes[i];
          if (!n.children.length && n.textContent.trim() === '\u672a\u6307\u5b9a') {
            n.textContent = label + '\uff08\u8bc6\u522b\uff09';
            break;
          }
        }
      }
    }
    var taKey = key === 'source_language' ? 'source_text' : 'translated_text';
    var badge = doc.querySelector('.st-key-' + taKey + ' .ec-ta-lang');
    if (badge) { badge.textContent = 'auto \u00b7 ' + label; }
  }

  function setValue(ta, value) {
    var setter = Object.getOwnPropertyDescriptor(
      window.HTMLTextAreaElement.prototype, 'value').set;
    setter.call(ta, value);
    ta.dispatchEvent(new Event('input', { bubbles: true }));
  }

  function initTextArea(key) {
    var host = doc.querySelector('.st-key-' + key);
    if (!host) { return; }
    var ta = host.querySelector('textarea');
    if (!ta) { return; }
    host.style.position = 'relative';

    if (!host.querySelector('.ec-ta-tools')) {
      var tools = doc.createElement('div');
      tools.className = 'ec-ta-tools';
      tools.innerHTML = '<button type="button" data-act="paste">\u7c98\u8d34</button>' +
        '<button type="button" data-act="clear">\u6e05\u7a7a</button>';
      host.appendChild(tools);
      tools.addEventListener('click', function (e) {
        var btn = e.target.closest('button');
        var cur = host.querySelector('textarea');
        if (!btn || !cur) { return; }
        if (btn.dataset.act === 'clear') {
          setValue(cur, '');
          refresh();
          cur.focus();
          return;
        }
        if (btn.dataset.act === 'paste') {
          var old = btn.textContent;
          navigator.clipboard.readText().then(function (text) {
            if (!text) { return; }
            var start = cur.selectionStart == null ? cur.value.length : cur.selectionStart;
            var end = cur.selectionEnd == null ? start : cur.selectionEnd;
            setValue(cur, cur.value.slice(0, start) + text + cur.value.slice(end));
            refresh();
            var lang = detectLang(text);
            if (lang) {
              showLang(key === 'source_text' ? 'source_language' : 'target_language', lang);
            }
            cur.focus();
          }).catch(function () {
            btn.textContent = '\u65e0\u6743\u9650';
            setTimeout(function () { btn.textContent = old; }, 1200);
          });
        }
      });
    }

    if (!host.querySelector('.ec-ta-stats')) {
      var stats = doc.createElement('div');
      stats.className = 'ec-ta-stats';
      stats.innerHTML = '<span class="ec-ta-hint">Ctrl / \u2318 + Enter \u5f00\u59cb\u5206\u6790</span>' +
        '<span class="ec-ta-lang"></span>' +
        '<span class="ec-ta-count"></span>';
      host.appendChild(stats);
    }

    function refresh() {
      var c = host.querySelector('.ec-ta-count');
      var t = host.querySelector('textarea');
      if (!c || !t) { return; }
      var next = statsText(t.value);
      // 仅在内容变化时写入：textContent 赋值本身会触发 MutationObserver，
      // 无条件写入会形成「observer → scan → refresh → 变更 → observer」死循环卡死主线程。
      if (c.textContent !== next) { c.textContent = next; }
    }
    refresh();

    if (seen.has(ta)) { return; }
    seen.add(ta);
    ta.addEventListener('input', refresh);
    ta.addEventListener('keydown', function (e) {
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
        e.preventDefault();
        ta.blur();
        setTimeout(function () {
          var run = doc.querySelector('.st-key-run_single button');
          if (run && !run.disabled) { run.click(); }
        }, 240);
      }
    });
  }

  function toast(msg) {
    var el = doc.querySelector('.ec-toast');
    if (!el) {
      el = doc.createElement('div');
      el.className = 'ec-toast';
      doc.body.appendChild(el);
    }
    el.textContent = msg;
    el.classList.add('is-on');
    clearTimeout(el._ecTimer);
    el._ecTimer = setTimeout(function () { el.classList.remove('is-on'); }, 1800);
  }

  function onDocClick(e) {
    var pill = e.target.closest('.ec-pill[data-ec-filter]');
    if (pill) {
      var row = pill.closest('.ec-filter-row');
      row.querySelectorAll('.ec-pill').forEach(function (p) {
        p.classList.toggle('is-active', p === pill);
      });
      var scope = row.closest('[data-testid="stVerticalBlock"]') || doc;
      var list = scope.querySelector('.ec-align-list');
      if (list) {
        var lossOnly = pill.dataset.ecFilter === 'loss';
        list.querySelectorAll('.ec-align').forEach(function (item) {
          item.style.display = (lossOnly && item.dataset.loss !== '1') ? 'none' : '';
        });
      }
      return;
    }
    var copy = e.target.closest('.ec-copy-btn');
    if (copy) {
      navigator.clipboard.writeText(copy.dataset.summary || '').then(function () {
        toast('\u5df2\u590d\u5236\u5230\u526a\u8d34\u677f');
      }).catch(function () {
        toast('\u590d\u5236\u5931\u8d25\uff1a\u6d4f\u89c8\u5668\u9650\u5236');
      });
    }
  }
  doc.addEventListener('click', onDocClick);

  function scan() {
    initTextArea('source_text');
    initTextArea('translated_text');
  }
  scan();
  // 用 requestAnimationFrame 合并同一帧内的连续 DOM 变更，避免观察者同步递归扫描。
  var raf = 0;
  function schedule() {
    if (raf) { return; }
    raf = requestAnimationFrame(function () { raf = 0; scan(); });
  }
  var mo = new MutationObserver(schedule);
  mo.observe(doc.body, { childList: true, subtree: true });
  return function () {
    mo.disconnect();
    if (raf) { cancelAnimationFrame(raf); }
    doc.removeEventListener('click', onDocClick);
  };
}
"""

_desk_js = st.components.v2.component("echo_desk_js", html="", css="", js=_DESK_JS)

# 分析完成后平滑滚动聚焦到总分卡片（或批量统计区）。
_scroll_to_result = st.components.v2.component(
    "echo_scroll_result",
    html="",
    css="",
    js=(
        "export default function (component) {\n"
        "  var selector = (component.data && component.data.selector) || '.ec-score';\n"
        "  var t = setTimeout(function () {\n"
        "    var el = document.querySelector(selector);\n"
        "    if (el) { el.scrollIntoView({ behavior: 'smooth', block: 'start' }); }\n"
        "  }, 300);\n"
        "  return function () { clearTimeout(t); };\n"
        "}\n"
    ),
)

_DRAFT_KEYS = (
    "source_title",
    "source_url",
    "source_language",
    "target_language",
    "source_text",
    "translated_text",
    "use_llm",
)


def _seed_draft() -> None:
    """回到评估页时恢复上次的输入：widget 没渲染的那一轮，状态会被回收。"""
    draft = st.session_state.get("_draft") or {}
    for key in _DRAFT_KEYS:
        if key not in st.session_state and key in draft:
            st.session_state[key] = draft[key]


def _keep_draft() -> None:
    st.session_state["_draft"] = {
        key: st.session_state[key] for key in _DRAFT_KEYS if key in st.session_state
    }


def _effective_overrides() -> Optional[dict[str, Any]]:
    cfg = st.session_state.get("runtime_config")
    return dict(cfg) if isinstance(cfg, dict) and cfg else None


def _effective_settings() -> dict[str, Any]:
    with runtime_config(_effective_overrides()):
        return public_settings()


def _effective_weights() -> dict[str, float]:
    return resolve_weights(st.session_state.get("custom_weights"))


def _reset_dialog_weights() -> None:
    st.session_state["cfg_w_claim"] = round(DEFAULT_WEIGHTS["claim_preservation"] * 100, 1)
    st.session_state["cfg_w_detail"] = round(DEFAULT_WEIGHTS["detail_consistency"] * 100, 1)
    st.session_state["cfg_w_tone"] = round(DEFAULT_WEIGHTS["stance_tone"] * 100, 1)
    st.session_state["cfg_w_trace"] = round(DEFAULT_WEIGHTS["traceability"] * 100, 1)


def _seed_config_dialog() -> None:
    settings = _effective_settings()
    weights = _effective_weights()
    curr_override = st.session_state.get("runtime_config") or {}
    st.session_state["cfg_api_key"] = ""
    st.session_state["cfg_clear_key"] = curr_override.get("api_key") == ""
    st.session_state["cfg_base_url"] = settings.get("base_url", "")
    st.session_state["cfg_model"] = settings.get("model", DEFAULT_MODEL)
    st.session_state["cfg_temperature"] = float(settings.get("temperature", DEFAULT_TEMPERATURE))
    st.session_state["cfg_max_tokens"] = int(settings.get("max_tokens", DEFAULT_MAX_TOKENS))
    st.session_state["cfg_alignment_runs"] = int(
        settings.get("alignment_runs", DEFAULT_ALIGNMENT_RUNS)
    )
    st.session_state["cfg_w_claim"] = round(weights["claim_preservation"] * 100, 1)
    st.session_state["cfg_w_detail"] = round(weights["detail_consistency"] * 100, 1)
    st.session_state["cfg_w_tone"] = round(weights["stance_tone"] * 100, 1)
    st.session_state["cfg_w_trace"] = round(weights["traceability"] * 100, 1)
    st.session_state["cfg_probe_result"] = None


def _build_dialog_overrides() -> dict[str, Any]:
    curr_override = st.session_state.get("runtime_config") or {}
    typed_key = (st.session_state.get("cfg_api_key") or "").strip()
    clear_key = bool(st.session_state.get("cfg_clear_key"))
    if clear_key:
        api_key_val: Optional[str] = ""
    elif typed_key:
        api_key_val = typed_key
    elif curr_override.get("api_key") == "":
        api_key_val = None
    else:
        api_key_val = curr_override.get("api_key")

    return {
        "api_key": api_key_val,
        "base_url": (st.session_state.get("cfg_base_url") or "").strip(),
        "model": (st.session_state.get("cfg_model") or "").strip() or DEFAULT_MODEL,
        "temperature": float(st.session_state.get("cfg_temperature", DEFAULT_TEMPERATURE)),
        "max_tokens": int(st.session_state.get("cfg_max_tokens", DEFAULT_MAX_TOKENS)),
        "alignment_runs": int(st.session_state.get("cfg_alignment_runs", DEFAULT_ALIGNMENT_RUNS)),
    }


def _dialog_weights() -> dict[str, float]:
    return resolve_weights(
        {
            "claim_preservation": st.session_state.get("cfg_w_claim", 35.0),
            "detail_consistency": st.session_state.get("cfg_w_detail", 30.0),
            "stance_tone": st.session_state.get("cfg_w_tone", 20.0),
            "traceability": st.session_state.get("cfg_w_trace", 15.0),
        }
    )


def _weights_are_default(weights: dict[str, float]) -> bool:
    return all(abs(weights[k] - DEFAULT_WEIGHTS[k]) < 1e-4 for k in DEFAULT_WEIGHTS)


def _dialog_env_updates(overrides: dict[str, Any]) -> dict[str, Optional[str]]:
    """把对话框里待保存的模型连接与推理参数整理成 .env 键值；密钥留空时保留原值。"""
    curr_override = st.session_state.get("runtime_config") or {}
    typed_key = (st.session_state.get("cfg_api_key") or "").strip()
    clear_key = bool(st.session_state.get("cfg_clear_key"))
    if clear_key:
        env_api_key: Optional[str] = ""
    elif typed_key:
        env_api_key = typed_key
    elif curr_override.get("api_key") is not None:
        env_api_key = str(curr_override["api_key"])
    else:
        env_api_key = None

    temp_str = f"{float(overrides['temperature']):.2f}".rstrip("0").rstrip(".") or "0"
    return {
        "OPENAI_API_KEY": env_api_key,
        "OPENAI_BASE_URL": str(overrides["base_url"]),
        "OPENAI_MODEL": str(overrides["model"]),
        "OPENAI_MAX_TOKENS": str(overrides["max_tokens"]),
        "OPENAI_TEMPERATURE": temp_str,
        "ALIGNMENT_RUNS": str(overrides["alignment_runs"]),
    }


def _apply_dialog_config(eff: dict[str, Any], *, persist_env: bool) -> None:
    """应用配置窗口的修改；persist_env=True 时写入 .env 并立即作为环境默认生效。"""
    overrides = _build_dialog_overrides()
    new_weights = _dialog_weights()
    prev_ready = bool(eff["has_api_key"])
    env_error: Optional[str] = None
    if persist_env:
        try:
            save_env_settings(Path(__file__).with_name(".env"), _dialog_env_updates(overrides))
        except OSError as exc:
            env_error = str(exc)

    if persist_env and env_error is None:
        # 已写入 .env（save_env_settings 会同步进程环境变量），清掉会话覆盖，界面直接反映 .env 真值
        st.session_state["runtime_config"] = {}
        new_ready = public_settings()["has_api_key"]
    else:
        st.session_state["runtime_config"] = overrides
        with runtime_config(overrides):
            new_ready = public_settings()["has_api_key"]
    st.session_state["custom_weights"] = None if _weights_are_default(new_weights) else new_weights

    if not new_ready:
        st.session_state["use_llm"] = False
    elif not prev_ready and new_ready:
        st.session_state["use_llm"] = True

    st.session_state.pop("config_error", None)
    if env_error is not None:
        st.session_state["config_error"] = f"已应用到当前会话，但写入 .env 失败：{env_error}"
        st.session_state.pop("config_notice", None)
    elif persist_env:
        st.session_state["config_notice"] = "配置已保存到仓库根目录 .env，并立即生效。"
    else:
        st.session_state["config_notice"] = "已应用到当前会话，未写入 .env（刷新页面后失效）。"
    st.rerun()


@st.dialog("模型与评估配置", width="large")
def _config_dialog() -> None:
    eff = _effective_settings()
    status_label = "MODEL READY" if eff["has_api_key"] else "SAFE MODE"
    key_desc = eff["api_key_masked"] if eff["has_api_key"] else "未配置密钥"
    scope_desc = "当前会话覆盖生效中" if eff["overridden_fields"] else "读取自环境变量 / .env"
    st.markdown(
        '<div class="ec-cfg-banner">'
        f'<span>当前状态：<strong>{html.escape(status_label)}</strong>（{html.escape(key_desc)}）</span>'
        f'<span class="ec-tag">{html.escape(scope_desc)}</span>'
        "</div>",
        unsafe_allow_html=True,
    )

    st.markdown('<div class="ec-cfg-section">01 / 模型连接与密钥</div>', unsafe_allow_html=True)
    st.text_input(
        "API Key（留空则保持当前密钥不变）",
        type="password",
        key="cfg_api_key",
        placeholder="sk-...（留空保持当前密钥；保存并应用时写入仓库根目录 .env）",
    )
    st.toggle("停用密钥（强制切回 Safe Mode 分句演示）", key="cfg_clear_key")

    conn_cols = st.columns([1.3, 1], gap="medium")
    with conn_cols[0]:
        st.text_input(
            "接口地址 Base URL（留空使用官方 OpenAI）",
            key="cfg_base_url",
            placeholder="https://api.openai.com/v1 或 https://api.deepseek.com/v1",
        )
    with conn_cols[1]:
        st.text_input(
            "模型名称 (OPENAI_MODEL)",
            key="cfg_model",
            placeholder=DEFAULT_MODEL,
        )
    st.caption(
        "使用 DeepSeek、中转或兼容 OpenAI 协议的端点时请填写 Base URL（通常以 /v1 结尾）。"
    )

    st.markdown('<div class="ec-cfg-section">02 / 推理与对齐稳定性</div>', unsafe_allow_html=True)
    gen_cols = st.columns(3, gap="medium")
    with gen_cols[0]:
        st.slider(
            "采样温度 (Temperature)",
            min_value=0.0,
            max_value=2.0,
            step=0.1,
            key="cfg_temperature",
            help="默认 0.0 以降低随机波动；若端点不支持将自动降级或省略。",
        )
    with gen_cols[1]:
        st.number_input(
            "最大输出 Token",
            min_value=256,
            max_value=65536,
            step=256,
            key="cfg_max_tokens",
        )
    with gen_cols[2]:
        st.slider(
            "多轮对齐次数",
            min_value=1,
            max_value=MAX_ALIGNMENT_RUNS,
            step=1,
            key="cfg_alignment_runs",
            help="默认 2 轮取多数共识；设为 1 可减半对齐调用开销。",
        )

    weight_head_l, weight_head_r = st.columns([3, 1], gap="small")
    with weight_head_l:
        st.markdown('<div class="ec-cfg-section">03 / 四维评分权重 (%)</div>', unsafe_allow_html=True)
    with weight_head_r:
        st.button("恢复默认权重", key="cfg_reset_weights", on_click=_reset_dialog_weights)

    w_cols = st.columns(4, gap="small")
    with w_cols[0]:
        st.number_input("核心主张保留", min_value=0.0, max_value=100.0, step=5.0, key="cfg_w_claim")
    with w_cols[1]:
        st.number_input("事实细节一致", min_value=0.0, max_value=100.0, step=5.0, key="cfg_w_detail")
    with w_cols[2]:
        st.number_input("立场语气一致", min_value=0.0, max_value=100.0, step=5.0, key="cfg_w_tone")
    with w_cols[3]:
        st.number_input("来源可追溯性", min_value=0.0, max_value=100.0, step=5.0, key="cfg_w_trace")

    raw_sum = (
        float(st.session_state.get("cfg_w_claim", 0.0))
        + float(st.session_state.get("cfg_w_detail", 0.0))
        + float(st.session_state.get("cfg_w_tone", 0.0))
        + float(st.session_state.get("cfg_w_trace", 0.0))
    )
    if raw_sum <= 0:
        _alert("warning", "四维权重之和不能为 0", "保存时将自动回退默认比例 35 / 30 / 20 / 15。")
    elif abs(raw_sum - 100.0) > 1e-3:
        st.caption(f"当前权重总和为 {raw_sum:.1f}%，计算综合分时将自动按比例归一化到 100%。")
    else:
        st.caption("当前权重总和：100.0%（保存后将同步更新侧边栏与后续分析评分）。")

    probe = st.session_state.get("cfg_probe_result")
    if isinstance(probe, dict):
        if probe.get("ok"):
            _alert(
                "success",
                f"模型连接成功 · {probe.get('latency_ms', '?')} ms",
                f"模型：<code>{_escaped(probe.get('model'))}</code> · "
                f"接口：<code>{_escaped(probe.get('base_url'))}</code> · "
                f"响应：{_escaped(probe.get('reply_preview'))}",
            )
        else:
            _alert(
                "error",
                "模型连接测试失败",
                f"{_escaped(probe.get('error'))}（目标：<code>{_escaped(probe.get('base_url'))}</code>）",
            )

    act_cols = st.columns([1, 1.1, 1, 1], gap="small")
    with act_cols[0]:
        if st.button("测试连接", key="cfg_test_conn"):
            with st.spinner("正在探测模型连通性…"):
                st.session_state["cfg_probe_result"] = test_connection(_build_dialog_overrides())
            st.rerun(scope="fragment")
    with act_cols[1]:
        if st.button("保存并应用", type="primary", key="cfg_save_apply"):
            _apply_dialog_config(eff, persist_env=True)
    with act_cols[2]:
        if st.button("仅本次会话", key="cfg_session_only"):
            _apply_dialog_config(eff, persist_env=False)
    with act_cols[3]:
        if st.button("恢复环境默认", key="cfg_reset_env"):
            st.session_state["runtime_config"] = {}
            st.session_state["custom_weights"] = None
            st.session_state["cfg_probe_result"] = None
            st.session_state.pop("config_error", None)
            with runtime_config(None):
                st.session_state["use_llm"] = public_settings()["has_api_key"]
            st.session_state["config_notice"] = "已清除前端会话覆盖，恢复读取 .env / 环境变量。"
            st.rerun()
    st.caption(
        "「保存并应用」把模型连接与推理参数写入仓库根目录 .env（保留注释与其他键），刷新或重启后依然生效；"
        "「仅本次会话」不改动 .env，刷新即失效；四维权重仅对当前会话生效。"
    )


def _open_config_dialog() -> None:
    _seed_config_dialog()
    _config_dialog()


# ============================================================
# 5. 侧边栏：方法说明 + 图例（答辩时评委常问这两块）
# ============================================================

eff_settings = _effective_settings()
eff_weights = _effective_weights()
llm_ready = bool(eff_settings["has_api_key"])
_llm_state = "MODEL READY" if llm_ready else "SAFE MODE"
_llm_class = "ec-live" if llm_ready else "ec-live ec-live--off"

_weight_rows = [
    (EVAL_LABELS[key], round(eff_weights[key] * 100, 1))
    for key in DEFAULT_WEIGHTS
]
_weights_html = "".join(
    f'<div class="ec-weight-row"><span>{label}</span><strong>{weight:g}%</strong></div>'
    f'<div class="ec-weight-track"><div class="ec-weight-fill" style="width:{min(weight, 100)}%"></div></div>'
    for label, weight in _weight_rows
)
_sidebar_html = f"""
<div class="ec-side-label">Margin notes / 方法边注</div>
<p class="ec-side-copy">一次检验看四件事：主张有没有保留、细节是否一致、
立场语气是否偏移、来源还能不能追溯。</p>
<div class="ec-side-label">四维评分</div>
{_weights_html}
<div class="ec-side-label" style="margin-top:24px">状态读法</div>
<p class="ec-side-key">绿＝保留　琥珀＝弱化<br>红＝遗漏 / 矛盾<br>灰＝需复核</p>
"""
_trigger_config_dialog = False
if st.session_state["view"] == VIEW_APP:
    with st.sidebar:
        st.markdown(_sidebar_html, unsafe_allow_html=True)
        if st.button("⚙ 配置模型与权重", key="open_config_side"):
            _trigger_config_dialog = True
        # 「返回首页」只保留顶部导航一处，避免与 MARGIN NOTES 侧栏重复。

# ============================================================
# 6. 报头与首页
# ============================================================

_HOME_CSS = """
<style>
  html, body, .stApp,
  [data-testid="stAppViewContainer"],
  [data-testid="stMain"] {
    background-color: #0b0b0b;
    background-image: none;
  }

  [data-testid="stMainBlockContainer"],
  .block-container {
    max-width: 1080px;
    padding: 0 24px 40px;
  }

  .st-key-echo-babel {
    padding: 0;
    min-height: calc(100vh - 40px);
    justify-content: center;
  }

  .st-key-babel-hero {
    background: radial-gradient(46% 54% at 50% 46%,
      rgba(179, 154, 114, .13), rgba(11, 11, 11, 0) 72%);
  }

  .st-key-echo-babel .st-key-cta_babel {
    width: 100% !important;
    animation: ec-rise 1s cubic-bezier(.22, .61, .36, 1) 2.2s both;
  }

  .stApp .st-key-cta_babel .stButton > button {
    width: 100%;
    min-height: 44px;
    padding: 10px 26px;
    border: 1px solid rgba(250, 247, 239, .26) !important;
    border-radius: 999px;
    background: transparent !important;
    color: #faf7ef !important;
    font-size: 11px;
    letter-spacing: 2.4px;
    transition: border-color .28s ease, background-color .28s ease,
      color .28s ease, transform .28s ease;
  }

  .stApp .st-key-cta_babel .stButton > button:hover {
    border-color: #faf7ef !important;
    background: #faf7ef !important;
    color: #0b0b0b !important;
    transform: translateY(-1px);
  }

  .ec-home-hint {
    margin: 14px 0 0;
    color: #6b6e73;
    font-family: var(--ec-mono);
    font-size: 9px;
    letter-spacing: 1.6px;
    text-align: center;
    text-transform: uppercase;
    animation: ec-rise 1s cubic-bezier(.22, .61, .36, 1) 2.6s both;
  }

  .ec-home-hint kbd {
    padding: 1px 6px;
    border: 1px solid rgba(250, 247, 239, .22);
    border-radius: 3px;
    color: #b3aea4;
    font-family: var(--ec-mono);
    font-size: 9px;
  }
</style>
"""


def _masthead(nav_html: str) -> None:
    """报头：品牌 + 导航 + 版本状态。导航内容随视图变化。"""
    st.markdown(
        f"""
        <header class="ec-masthead" id="top">
          <a class="ec-brand" href="#top">Echoes<em>.</em>
            <span>Cross-lingual fidelity desk</span></a>
          <nav class="ec-nav">{nav_html}</nav>
          <div class="ec-edition">Specimen 026 · 2026<br>
            <span class="{_llm_class}">{_llm_state}</span></div>
        </header>
        """,
        unsafe_allow_html=True,
    )


def _footer() -> None:
    st.markdown(
        """
        <footer class="ec-footer">
          <span>Echoes · 跨语言信息保真度评估</span>
          <span>只比较两段文本之间的信息，不判断原文真假</span>
          <span>Specimen 026 · 2026</span>
        </footer>
        """,
        unsafe_allow_html=True,
    )


if st.session_state["view"] == VIEW_HOME:
    st.markdown(_HOME_CSS, unsafe_allow_html=True)
    _home_js(key="home_js")
    with st.container(key="echo-babel"):
        _babel_globe(key="babel-hero", data={"lon": 55, "cmd": 0, "speed": 0.0045})
        _, cta_mid, _ = st.columns([1, 0.62, 1], gap="small")
        with cta_mid:
            if st.button("进入翻译评估 →", key="cta_babel"):
                _goto(VIEW_APP)
            st.markdown(
                '<p class="ec-home-hint">按 <kbd>Enter</kbd> 直接进入</p>',
                unsafe_allow_html=True,
            )
    st.stop()

# ---------- 评估应用 ----------
_sec_index = 0
_reveal(key="echo_reveal")
_desk_js(key="desk_js")
_masthead("")
with st.container(key="echo-app-bar"):
    bar_left, bar_cfg, bar_right = st.columns([1, 0.22, 0.16], gap="small")
    with bar_left:
        base_label = eff_settings["base_url"] or "默认 OpenAI"
        st.markdown(
            '<div class="ec-meta-row" style="margin:2px 0 0">'
            f'<span class="ec-chip">模型 <strong>{_escaped(eff_settings["model"])}</strong></span>'
            f'<span class="ec-chip">地址 <strong>{_escaped(base_label)}</strong></span>'
            f'<span class="ec-chip">温度 <strong>{eff_settings["temperature"]:g}</strong></span>'
            f'<span class="ec-chip">对齐轮数 <strong>{eff_settings["alignment_runs"]}</strong></span>'
            "</div>",
            unsafe_allow_html=True,
        )
    with bar_cfg:
        if st.button("⚙ 配置模型与参数", key="open_config_top"):
            _trigger_config_dialog = True
    with bar_right:
        if st.button("← 返回首页", key="back_home"):
            _goto(VIEW_HOME)

_seed_draft()

config_error = st.session_state.pop("config_error", None)
if config_error:
    _alert("error", "配置写入 .env 失败", config_error)
config_notice = st.session_state.pop("config_notice", None)
if config_notice:
    _alert("success", config_notice)

st.markdown('<div id="try" class="ec-anchor"></div>', unsafe_allow_html=True)
_section_header(
    "03 / 开始试用",
    "把一段原文和译文放进来。",
    "先用示例文本跑一遍，再看批量。没有配置模型密钥也能打开，只是会走「需复核」的安全降级。",
)

if not llm_ready:
    _alert(
        "warning",
        "未检测到模型密钥",
        "抽取会降级为按标点分句，对齐结果整篇标记「需复核」，不会输出自动评分。"
        "这是刻意设计的安全降级，不是程序出错。"
        "可点击右上角「配置模型与参数」直接填写密钥并测试连接，或配置仓库根目录 <code>.env</code>。",
    )

with st.container(key="echo-settings"):
    setting_left, setting_mid, setting_right = st.columns([2.0, 0.8, 1.6], gap="large")
    with setting_left:
        st.markdown(
            '<div class="ec-setting-label">Config / 评估配置</div>'
            '<p class="ec-setting-copy"><strong>完整语义评估</strong>：调用模型完成主张抽取、'
            "四维评分与逐句对齐。<strong>离线演示模式（Mock）</strong>：只按标点分句演示"
            "界面流程，结果整篇标记「需复核」，不产生自动评分。单篇与批量共用该模式。</p>",
            unsafe_allow_html=True,
        )
    with setting_mid:
        if st.button("打开配置窗口", key="open_config_settings"):
            _trigger_config_dialog = True
    with setting_right:
        if "use_llm" not in st.session_state:
            st.session_state["use_llm"] = llm_ready
        use_llm = st.checkbox("完整语义评估（关闭 = 离线演示 Mock）", key="use_llm")

if _trigger_config_dialog:
    _open_config_dialog()

# ============================================================
# 7. 结果展示区与评分溯源（单篇与批量下钻共用）
# ============================================================

_ORIGIN_TAGS = {
    "status_rule": ("状态映射", "ec-tag ec-tag--model"),
    "model": ("模型直接评分", "ec-tag ec-tag--model"),
    "status_default": ("状态默认回退", "ec-tag ec-tag--default"),
    "tone_shift_default": ("语气变化记 0", "ec-tag ec-tag--default"),
    "excluded": ("不计入平均", "ec-tag ec-tag--excluded"),
}


def _origin_tag(source_key: str) -> str:
    label, cls = _ORIGIN_TAGS.get(source_key, ("其他", "ec-tag"))
    return f'<span class="{cls}">{html.escape(label)}</span>'


# 对齐状态 → (左侧色条变体, 是否计入「存在信息损失」筛选)。
_LOSS_VARIANT = {
    "preserved": ("ok", False),
    "partial": ("warn", True),
    "omitted": ("bad", True),
    "added": ("bad", True),
    "contradicted": ("bad", True),
    "tone_shift": ("warn", True),
    "needs_review": ("review", True),
}


def _analysis_skeleton() -> None:
    """分析等待期的暗黑骨架屏 + 分阶段进度提示，替代 10 秒静默。"""
    st.markdown(
        '<div class="ec-skel-wrap">'
        '<div class="ec-stages" aria-live="polite">'
        '<span class="ec-stage">1. 抽取原子主张</span>'
        '<span class="ec-stage-sep">→</span>'
        '<span class="ec-stage ec-stage--2">2. 多轮语义对齐</span>'
        '<span class="ec-stage-sep">→</span>'
        '<span class="ec-stage ec-stage--3">3. 四维加权评分</span>'
        "</div>"
        '<div class="ec-skel-grid">'
        '<div class="ec-skel ec-skel-score"></div>'
        "<div>"
        '<div class="ec-skel ec-skel-line" style="width:46%"></div>'
        '<div class="ec-skel ec-skel-line"></div>'
        '<div class="ec-skel ec-skel-line" style="width:82%"></div>'
        '<div class="ec-skel ec-skel-line" style="width:64%"></div>'
        "</div></div>"
        '<div class="ec-skel ec-skel-line" style="width:34%;margin-top:20px"></div>'
        '<div class="ec-skel ec-skel-block"></div>'
        "</div>",
        unsafe_allow_html=True,
    )


def _build_summary_text(result: dict) -> str:
    """把一次评估压缩成可直接粘贴进邮件 / 聊天工具的纯文本摘要。"""
    evaluation = result.get("evaluation") or {}
    overall = evaluation.get("overall_score")
    grade, _, _ = _grade(overall)
    lines = [
        "Echoes · 跨语言信息保真度评估 — 报告摘要",
        f"综合分：{_score_text(overall)} / 100（{grade}）",
    ]
    for key, item in (evaluation.get("dimensions") or {}).items():
        weight = item.get("weight")
        weight_txt = f"（权重 {weight * 100:.0f}%）" if weight is not None else ""
        lines.append(f"· {item.get('label', key)}{weight_txt}：{_score_text(item.get('score'))}")
    alignments = result.get("alignments") or []
    loss_n = sum(
        1 for a in alignments if _LOSS_VARIANT.get(a.get("status"), ("review", True))[1]
    )
    lines.append(f"逐句对齐：共 {len(alignments)} 条，存在信息损失 {loss_n} 条")
    counts = evaluation.get("counts") or {}
    if counts:
        lines.append(
            "状态分布：" + "，".join(f"{_status(k)['label']} {v}" for k, v in counts.items())
        )
    if result.get("degraded"):
        reasons = "；".join(result.get("degraded_reasons") or []) or "存在降级"
        lines.append(f"降级：已触发，整篇需人工复核（{reasons}）")
    return "\n".join(lines)


def _highlight_passage(
    passage: str,
    claim: Optional[dict],
    *,
    fg: str,
    bg: str,
    empty_msg: str,
) -> str:
    if claim is None:
        return f'<p class="ec-muted">{html.escape(empty_msg)}</p>'
    if not passage:
        return f'<p class="ec-muted">原文/译文全文未保存：{ _escaped(claim.get("text")) }</p>'
    span = claim.get("span")
    if not span or not isinstance(span, (list, tuple)) or len(span) != 2:
        return (
            f"{_escaped(passage)}"
            '<div style="margin-top:10px">'
            '<span class="ec-tag ec-tag--default">模型语义提炼 · 原文无逐字连续片段</span>'
            "</div>"
        )
    start, end = int(span[0]), int(span[1])
    start = max(0, min(start, len(passage)))
    end = max(start, min(end, len(passage)))
    before = _escaped(passage[:start])
    matched = _escaped(passage[start:end])
    after = _escaped(passage[end:])
    return (
        f"{before}"
        f'<mark class="ec-hl" style="background:{bg};color:{fg};border-bottom:2px solid {fg}">'
        f"{matched}</mark>"
        f"{after}"
    )


def _render_claim_slots(claim: Optional[dict], side_label: str) -> str:
    if claim is None:
        return (
            f'<div class="ec-card"><div class="ec-card-head"><h3>{html.escape(side_label)}</h3>'
            "<span>缺失</span></div><p class=\"ec-muted\">该对齐项在此侧没有对应主张。</p></div>"
        )
    slots = [
        ("类型", claim.get("kind") or "未标注"),
        ("抽取方式", claim.get("method") or "unknown"),
        ("主体", claim.get("subject") or "—"),
        ("谓词", claim.get("predicate") or "—"),
        ("客体", claim.get("object") or "—"),
    ]
    qualifiers = claim.get("qualifiers") or []
    if qualifiers:
        slots.append(("限定条件", " / ".join(str(q) for q in qualifiers)))
    chips = "".join(
        f'<span class="ec-chip">{html.escape(k)} <strong>{_escaped(v)}</strong></span>'
        for k, v in slots
    )
    cid = _escaped(claim.get("id") or "—")
    return (
        f'<div class="ec-card"><div class="ec-card-head"><h3>{html.escape(side_label)} · {cid}</h3>'
        f'<span>{_escaped(claim.get("method") or "")}</span></div>'
        f'<p style="margin:0 0 8px;color:var(--ec-ink);font-size:13px">{_escaped(claim.get("text"))}</p>'
        f'<div class="ec-slot-list">{chips}</div></div>'
    )


def _render_trace_overall(trace: dict) -> None:
    overall_trace = trace.get("overall") or {}
    contributions = overall_trace.get("contributions") or []
    rows = []
    for item in contributions:
        included = bool(item.get("included"))
        status_pill = (
            '<span class="ec-tag ec-tag--model">已计入</span>'
            if included
            else '<span class="ec-tag ec-tag--excluded">未评估/剔除</span>'
        )
        raw_w = f"{float(item.get('raw_weight', 0.0)) * 100:.0f}%"
        eff_w = f"{float(item.get('effective_weight', 0.0)) * 100:.1f}%" if included else "0.0%"
        score_txt = _score_text(item.get("score")) if included else "未评估"
        contrib_txt = f"+{float(item.get('weighted_points', 0.0)):.2f}" if included else "—"
        note_txt = "按归一化权重计入综合分" if included else item.get("exclude_reason", "")
        rows.append(
            "<tr>"
            f"<td><strong>{_escaped(item.get('label'))}</strong></td>"
            f"<td>{raw_w}</td>"
            f"<td>{status_pill}</td>"
            f"<td>{eff_w}</td>"
            f"<td>{score_txt}</td>"
            f"<td><strong>{contrib_txt}</strong></td>"
            f"<td>{_escaped(note_txt)}</td>"
            "</tr>"
        )
    st.markdown(
        '<div class="ec-table-wrap"><table class="ec-table" aria-label="综合分维度贡献溯源">'
        "<thead><tr>"
        "<th>评分维度</th><th>配置权重</th><th>参与状态</th>"
        "<th>归一化权重</th><th>维度得分</th><th>综合分贡献</th><th>说明 / 剔除原因</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>",
        unsafe_allow_html=True,
    )
    if overall_trace.get("degraded"):
        reasons = overall_trace.get("degraded_reasons") or ["触发降级门控"]
        reason_html = "<br>".join(f"• {_escaped(r)}" for r in reasons)
        _alert("error", "降级熔断溯源", reason_html)


def _render_trace_dimension(trace: dict, key_prefix: str) -> None:
    dims = trace.get("dimensions") or {}
    dim_keys = ["claim_preservation", "detail_consistency", "stance_tone", "traceability"]
    selected_dim = st.selectbox(
        "选择要溯源的评分维度",
        dim_keys,
        format_func=lambda k: f"{EVAL_LABELS.get(k, k)}（得分 {_score_text((dims.get(k) or {}).get('score'))}）",
        key=f"trace_dim_{key_prefix}",
    )
    dim_data = dims.get(selected_dim) or {}
    st.markdown(
        f'<div class="ec-note"><strong>计分规则：</strong>{_escaped(dim_data.get("rule_summary"))}</div>',
        unsafe_allow_html=True,
    )

    if selected_dim == "traceability":
        meta = dim_data.get("source_metadata") or {}
        raw_val = dim_data.get("raw_score")
        raw_txt = f"{raw_val:.2f}（对应维度分 {_score_text(dim_data.get('score'))}）" if raw_val is not None else "未评估（null）"
        reason_txt = dim_data.get("reason") or "未返回来源可追溯性理由（原文可能无明确引述对象或发生降级）。"
        st.markdown(
            '<div class="ec-trace-formula">'
            '<div class="ec-trace-formula-kicker">Traceability Evidence / 来源归属依据</div>'
            f'<div class="ec-trace-formula-eq">评分：{html.escape(raw_txt)}</div>'
            f'<p style="margin:8px 0 0;color:var(--ec-charcoal);font-size:13px">{_escaped(reason_txt)}</p>'
            f'<div class="ec-meta-row" style="margin-bottom:0">'
            f'<span class="ec-chip">原文标题 <strong>{_escaped(meta.get("title") or "未填")}</strong></span>'
            f'<span class="ec-chip">原文链接 <strong>{_escaped(meta.get("url") or "未填")}</strong></span>'
            "</div></div>",
            unsafe_allow_html=True,
        )
        src_attr = dim_data.get("source_attribution_claims") or []
        tgt_attr = dim_data.get("target_attribution_claims") or []
        attr_rows = []
        for side_name, items in (("原文引述线索", src_attr), ("译文引述线索", tgt_attr)):
            for c in items:
                attr_rows.append(
                    "<tr>"
                    f"<td>{html.escape(side_name)}</td>"
                    f"<td><code>{_escaped(c.get('id'))}</code></td>"
                    f"<td>{_escaped(c.get('text'))}</td>"
                    f"<td>{_escaped(c.get('subject') or '—')}</td>"
                    "</tr>"
                )
        if attr_rows:
            st.markdown(
                '<div class="ec-table-wrap"><table class="ec-table" aria-label="来源归属类主张">'
                "<thead><tr><th>侧别</th><th>主张 ID</th><th>引述/来源类主张</th><th>主语/来源</th></tr></thead>"
                "<tbody>" + "".join(attr_rows) + "</tbody></table></div>",
                unsafe_allow_html=True,
            )
        else:
            st.caption("抽取结果中未标注 kind=attribution 的显式来源类主张；对齐器会结合全句引述链综合评估。")
        return

    items = dim_data.get("items") or []
    inc = dim_data.get("included_count", 0)
    exc = dim_data.get("excluded_count", 0)
    raw_avg = dim_data.get("raw_average")
    avg_txt = f"{raw_avg:.4f} → {_score_text(dim_data.get('score'))} 分" if raw_avg is not None else "无有效样本 → 未评估"
    st.markdown(
        '<div class="ec-meta-row">'
        f'<span class="ec-chip">纳入平均 <strong>{inc} 条</strong></span>'
        f'<span class="ec-chip">排除项 <strong>{exc} 条</strong></span>'
        f'<span class="ec-chip">均值与得分 <strong>{html.escape(avg_txt)}</strong></span>'
        "</div>",
        unsafe_allow_html=True,
    )

    rows = []
    for entry in items:
        sid = entry.get("source_id") or "—"
        tid = entry.get("target_id") or "—"
        val = entry.get("value")
        val_txt = f"{float(val):.2f}" if val is not None else "—"
        rows.append(
            "<tr>"
            f"<td><code>{_escaped(sid)} ↔ {_escaped(tid)}</code></td>"
            f"<td>{_escaped(entry.get('source_text'))}</td>"
            f"<td>{_escaped(entry.get('target_text'))}</td>"
            f"<td>{_badge(entry.get('status') or 'needs_review')}</td>"
            f"<td>{_origin_tag(entry.get('value_source') or 'excluded')}</td>"
            f"<td><strong>{val_txt}</strong></td>"
            f"<td>{_escaped(entry.get('rule_note'))}</td>"
            "</tr>"
        )
    if rows:
        st.markdown(
            '<div class="ec-table-wrap"><table class="ec-table" aria-label="维度逐条计分溯源">'
            "<thead><tr>"
            "<th>配对</th><th>原文主张</th><th>译文主张</th><th>状态</th>"
            "<th>分值来源</th><th>计入分值</th><th>计分依据</th>"
            "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>",
            unsafe_allow_html=True,
        )
    else:
        _alert("info", "没有可展示的逐条计分明细")


def _render_trace_claims_evidence(trace: dict, key_prefix: str, result: dict) -> None:
    alignments = result.get("alignments") or []
    if not alignments:
        _alert("info", "当前没有对齐项可供证据定位")
        return

    claims_info = trace.get("claims") or {}
    source_map = {c.get("id"): c for c in claims_info.get("source") or [] if c.get("id")}
    target_map = {c.get("id"): c for c in claims_info.get("target") or [] if c.get("id")}
    source_passage = claims_info.get("source_text") or ""
    target_passage = claims_info.get("target_text") or ""

    def _fmt_pair(idx: int) -> str:
        item = alignments[idx]
        sid = item.get("source_id") or "—"
        tid = item.get("target_id") or "—"
        label = _status(item.get("status", "needs_review"))["label"]
        return f"#{idx + 1} · {sid} ↔ {tid} · {label}"

    selected_idx = st.selectbox(
        "选择对齐项，定位原文与译文证据片段",
        list(range(len(alignments))),
        format_func=_fmt_pair,
        key=f"trace_item_{key_prefix}",
    )
    selected = alignments[selected_idx]
    status_meta = _status(selected.get("status", "needs_review"))
    src_claim = source_map.get(selected.get("source_id"))
    tgt_claim = target_map.get(selected.get("target_id"))

    col_src, col_tgt = st.columns(2, gap="large")
    with col_src:
        src_body = _highlight_passage(
            source_passage,
            src_claim,
            fg=status_meta["fg"],
            bg=status_meta["bg"],
            empty_msg="此项为译文增添，原文无对应主张。",
        )
        st.markdown(
            '<div class="ec-passage-box">'
            f'<div class="ec-passage-head"><span>原文全文定位</span><span>{_escaped(selected.get("source_id") or "无原文侧")}</span></div>'
            f"{src_body}</div>",
            unsafe_allow_html=True,
        )
    with col_tgt:
        tgt_body = _highlight_passage(
            target_passage,
            tgt_claim,
            fg=status_meta["fg"],
            bg=status_meta["bg"],
            empty_msg="此项为原文遗漏，译文无对应主张。",
        )
        st.markdown(
            '<div class="ec-passage-box">'
            f'<div class="ec-passage-head"><span>译文全文定位</span><span>{_escaped(selected.get("target_id") or "无译文侧")}</span></div>'
            f"{tgt_body}</div>",
            unsafe_allow_html=True,
        )

    slot_cols = st.columns(2, gap="large")
    with slot_cols[0]:
        st.markdown(_render_claim_slots(src_claim, "原文主张结构"), unsafe_allow_html=True)
    with slot_cols[1]:
        st.markdown(_render_claim_slots(tgt_claim, "译文主张结构"), unsafe_allow_html=True)

    dims = trace.get("dimensions") or {}
    pair_key = (selected.get("source_id"), selected.get("target_id"))
    dim_lookup = {}
    for dkey in ("claim_preservation", "detail_consistency", "stance_tone"):
        for entry in (dims.get(dkey) or {}).get("items") or []:
            if (entry.get("source_id"), entry.get("target_id")) == pair_key:
                dim_lookup[dkey] = entry
                break

    def _pair_dim_txt(dkey: str) -> str:
        entry = dim_lookup.get(dkey)
        if not entry or entry.get("value") is None:
            return "未计入"
        return f"{float(entry['value']):.2f}（{entry.get('rule_note', '')}）"

    st.markdown(
        '<div class="ec-trace-formula" style="margin-top:14px">'
        '<div class="ec-trace-formula-kicker">Item Score Footprint / 该条对齐的评分足迹</div>'
        f'<div class="ec-meta-row" style="margin:6px 0 8px">'
        f'{_badge(selected.get("status", "needs_review"))}'
        f'<span class="ec-chip">置信度 <strong>{_score_text(selected.get("confidence"))}</strong></span>'
        f'<span class="ec-chip">主张分 <strong>{_escaped(_pair_dim_txt("claim_preservation"))}</strong></span>'
        f'<span class="ec-chip">细节分 <strong>{_escaped(_pair_dim_txt("detail_consistency"))}</strong></span>'
        f'<span class="ec-chip">语气分 <strong>{_escaped(_pair_dim_txt("stance_tone"))}</strong></span>'
        "</div>"
        f'<p style="margin:0;color:var(--ec-charcoal);font-size:13px"><strong>对齐依据：</strong>{_escaped(selected.get("reason") or "无说明")}</p>'
        "</div>",
        unsafe_allow_html=True,
    )


def _render_trace_multirun(trace: dict, result: dict) -> None:
    cfg = trace.get("run_config") or {}
    if cfg:
        mode_txt = "模型分析" if cfg.get("use_llm", True) else "离线启发式"
        weights_cfg = cfg.get("weights") or {}
        w_txt = " / ".join(f"{float(weights_cfg.get(k, DEFAULT_WEIGHTS[k])) * 100:.0f}%" for k in DEFAULT_WEIGHTS)
        chips = [
            f'<span class="ec-chip">运行模式 <strong>{html.escape(mode_txt)}</strong></span>',
        ]
        if cfg.get("model"):
            chips.append(f'<span class="ec-chip">模型 <strong>{_escaped(cfg.get("model"))}</strong></span>')
        if cfg.get("base_url"):
            chips.append(f'<span class="ec-chip">接口 <strong>{_escaped(cfg.get("base_url"))}</strong></span>')
        if cfg.get("temperature") is not None:
            chips.append(f'<span class="ec-chip">温度 <strong>{float(cfg["temperature"]):g}</strong></span>')
        if cfg.get("max_tokens") is not None:
            chips.append(f'<span class="ec-chip">Max Tokens <strong>{int(cfg["max_tokens"])}</strong></span>')
        if cfg.get("alignment_runs") is not None:
            chips.append(f'<span class="ec-chip">配置轮数 <strong>{int(cfg["alignment_runs"])}</strong></span>')
        chips.append(f'<span class="ec-chip">权重 <strong>{html.escape(w_txt)}</strong></span>')
        st.markdown('<div class="ec-meta-row">' + "".join(chips) + "</div>", unsafe_allow_html=True)

    multi = trace.get("multi_run") or {}
    if not multi.get("has_runs"):
        _alert(
            "info",
            "暂无多轮模型原始轨迹",
            "当前结果为离线启发式分句、历史导入数据或未记录轮次明细，无法对比多轮模型波动。",
        )
        return

    runs = multi.get("runs") or []
    run_chips = []
    for rec in runs:
        rno = rec.get("run", "?")
        if rec.get("ok"):
            tr = rec.get("traceability_score")
            tr_txt = f"{float(tr):.2f}" if tr is not None else "null"
            flag = "降级" if rec.get("degraded") else "正常"
            run_chips.append(
                f'<span class="ec-chip">第 {rno} 轮 <strong>{flag} · traceability={tr_txt}</strong></span>'
            )
        else:
            run_chips.append(
                f'<span class="ec-chip">第 {rno} 轮 <strong>失败：{_escaped(rec.get("error"))}</strong></span>'
            )
    st.markdown('<div class="ec-meta-row">' + "".join(run_chips) + "</div>", unsafe_allow_html=True)

    ok_runs = [rec for rec in runs if rec.get("ok")]
    headers = ["<th>配对</th>"] + [f"<th>第 {int(r.get('run', i + 1))} 轮</th>" for i, r in enumerate(ok_runs)] + [
        "<th>最终聚合</th>",
        "<th>轮间一致性</th>",
    ]
    rows_html = []
    for row in multi.get("rows") or []:
        sid = row.get("source_id") or "—"
        tid = row.get("target_id") or "—"
        per_run = row.get("per_run") or {}
        run_cells = []
        for i, rec in enumerate(ok_runs):
            rno = int(rec.get("run", i + 1))
            item = per_run.get(rno)
            if not item:
                run_cells.append("<td><span class=\"ec-tag ec-tag--excluded\">未返回</span></td>")
                continue
            d_txt = _score_text(item.get("detail_score"))
            t_txt = _score_text(item.get("tone_score"))
            run_cells.append(
                f"<td>{_badge(item.get('status', 'needs_review'))}<br>"
                f"<span style=\"color:var(--ec-steel);font-family:var(--ec-mono);font-size:10px\">"
                f"细节 {d_txt} · 语气 {t_txt}</span></td>"
            )
        final_d = _score_text(row.get("final_detail_score"))
        final_t = _score_text(row.get("final_tone_score"))
        final_cell = (
            f"<td>{_badge(row.get('final_status', 'needs_review'))}<br>"
            f"<span style=\"color:var(--ec-steel);font-family:var(--ec-mono);font-size:10px\">"
            f"细节 {final_d} · 语气 {final_t}</span></td>"
        )
        if row.get("status_diverged"):
            cons_tag = '<span class="ec-tag ec-tag--diff">状态分歧</span>'
        elif row.get("score_diverged"):
            cons_tag = '<span class="ec-tag ec-tag--default">分值波动（已取中位数）</span>'
        else:
            cons_tag = '<span class="ec-tag ec-tag--model">完全一致</span>'
        rows_html.append(
            f"<tr><td><code>{_escaped(sid)} ↔ {_escaped(tid)}</code></td>"
            + "".join(run_cells)
            + final_cell
            + f"<td>{cons_tag}</td></tr>"
        )
    if rows_html:
        st.markdown(
            '<div class="ec-table-wrap"><table class="ec-table" aria-label="多轮对齐一致性轨迹">'
            "<thead><tr>" + "".join(headers) + "</tr></thead><tbody>" + "".join(rows_html) + "</tbody></table></div>",
            unsafe_allow_html=True,
        )


def _render_score_traceability(result: dict, *, key_prefix: str = "single") -> dict:
    """渲染四层评分溯源工作台，并返回构建好的 trace 字典供导出。"""
    trace = build_score_trace(result)
    overall_trace = trace.get("overall") or {}
    contributions = overall_trace.get("contributions") or []
    included_dims = sum(1 for c in contributions if c.get("included"))
    claim_dim = (trace.get("dimensions") or {}).get("claim_preservation") or {}
    trace_dim = (trace.get("dimensions") or {}).get("traceability") or {}
    stability = result.get("stability") or {}
    runs_done = stability.get("runs") or 0
    runs_attempted = stability.get("attempted") or runs_done

    _section_header(
        "PROVENANCE / 评分溯源",
        "评分溯源与证据链",
        "从综合分逐层下钻到维度权重、逐条计分依据、原文证据定位与多轮对齐轨迹。",
        compact=True,
    )

    st.markdown(
        '<div class="ec-trace-formula">'
        '<div class="ec-trace-formula-kicker">Score Derivation / 综合分合成算式</div>'
        f'<div class="ec-trace-formula-eq">{_escaped(overall_trace.get("formula_text"))}</div>'
        "</div>",
        unsafe_allow_html=True,
    )

    weight_cov = float(overall_trace.get("evaluated_weight") or 0.0) * 100
    src_total = len((trace.get("claims") or {}).get("source") or [])
    src_inc = int(claim_dim.get("included_count") or 0)
    run_label = (
        f"{runs_done}/{runs_attempted} 轮 · {'存在分歧' if result.get('unstable') else '结果一致'}"
        if runs_attempted
        else "未运行多轮模型"
    )
    trace_score_txt = _score_text(trace_dim.get("score"))
    trace_reason_short = trace_dim.get("reason") or "未提供来源引用线索"
    if len(trace_reason_short) > 42:
        trace_reason_short = trace_reason_short[:42] + "…"

    st.markdown(
        '<div class="ec-trace-kpis">'
        '<div class="ec-trace-kpi">'
        '<div class="ec-trace-kpi-label">参与评估维度</div>'
        f'<div class="ec-trace-kpi-val">{included_dims} / 4</div>'
        f'<div class="ec-trace-kpi-sub">有效权重覆盖 {weight_cov:.0f}%</div>'
        "</div>"
        '<div class="ec-trace-kpi">'
        '<div class="ec-trace-kpi-label">入均原文主张</div>'
        f'<div class="ec-trace-kpi-val">{src_inc} / {src_total}</div>'
        '<div class="ec-trace-kpi-sub">核心主张保留度分母</div>'
        "</div>"
        '<div class="ec-trace-kpi">'
        '<div class="ec-trace-kpi-label">多轮一致性</div>'
        f'<div class="ec-trace-kpi-val">{html.escape(run_label)}</div>'
        f'<div class="ec-trace-kpi-sub">方法：{_escaped(result.get("alignment_method") or "未知")}</div>'
        "</div>"
        '<div class="ec-trace-kpi">'
        '<div class="ec-trace-kpi-label">来源可追溯性</div>'
        f'<div class="ec-trace-kpi-val">{html.escape(trace_score_txt)}</div>'
        f'<div class="ec-trace-kpi-sub">{_escaped(trace_reason_short)}</div>'
        "</div>"
        "</div>",
        unsafe_allow_html=True,
    )

    trace_views = ["总分合成链路", "维度逐条明细", "主张与原文定位", "多轮与运行溯源"]
    picked = (
        st.segmented_control(
            "溯源视角",
            trace_views,
            default=trace_views[0],
            key=f"trace_view_{key_prefix}",
            label_visibility="collapsed",
        )
        or trace_views[0]
    )

    if picked == "总分合成链路":
        _render_trace_overall(trace)
    elif picked == "维度逐条明细":
        _render_trace_dimension(trace, key_prefix)
    elif picked == "主张与原文定位":
        _render_trace_claims_evidence(trace, key_prefix, result)
    else:
        _render_trace_multirun(trace, result)

    return trace


def _render_result(result: dict, *, key_prefix: str = "single") -> None:
    """渲染一篇分析的结果：总分卡片 → 四维条 → 评分溯源 → 对齐明细 → 报告。"""
    if result.get("error"):
        st.markdown('<div class="ec-result-rule"></div>', unsafe_allow_html=True)
        _section_header(
            "RESULT / 评估结果",
            "样本处理失败",
            "该样本没有完成评估，不影响同批次其他样本。",
        )
        _alert("error", f"样本 {result.get('sample_id', '')} 处理失败", _escaped(result["error"]))
        return
    evaluation = result.get("evaluation", {})
    overall = evaluation.get("overall_score")
    grade, grade_fg, grade_bg = _grade(overall)
    dimensions = evaluation.get("dimensions", {})

    st.markdown('<div class="ec-result-rule"></div>', unsafe_allow_html=True)
    scroll_selector = st.session_state.pop("result_scroll", None)
    if scroll_selector:
        _scroll_to_result(key=f"scroll-{key_prefix}", data={"selector": scroll_selector})
    _section_header(
        "RESULT / 评估结果",
        "保真度评估",
        "综合分衡量两段文本之间的信息保真度，不替代人工判断。",
    )

    # --- 综合分 + 降级提示 ---
    left, right = st.columns([1, 1.7], gap="large")
    with left:
        score_html = _score_text(overall)
        show_denom = score_html != "未评估"
        denom_html = "<small>/ 100</small>" if show_denom else ""
        st.markdown(
            f"""<div class="ec-score">
              <div class="ec-score-kicker">综合保真度 / 0–100</div>
              <div class="num" style="color:{grade_fg}">{html.escape(score_html)}
                {denom_html}</div>
              <div class="ec-score-foot">
                <span class="ec-badge" style="background:{grade_bg};color:{grade_fg}">
                  {html.escape(grade)}</span>
                <span class="ec-score-hint">四维加权得分</span>
              </div>
            </div>""",
            unsafe_allow_html=True,
        )
    with right:
        if result.get("degraded"):
            reasons = "；".join(result.get("degraded_reasons") or []) or "存在降级"
            _alert("error", "本次结果整篇退回人工复核", _escaped(reasons))
        else:
            _alert(
                "success",
                "本次分析完成了自动对齐与评分",
                "结果可用于演示，但仍应结合原文逐条核对。",
            )
        if result.get("unstable"):
            stability = result.get("stability") or {}
            body = (
                f"本次运行 {stability.get('attempted') or stability.get('runs') or '多'} 轮，"
                f"状态变化 {stability.get('status_changes', '?')} 处，"
                f"分数变化 {stability.get('score_changes', '?')} 处。"
                "以下分数为聚合值，建议逐条复核。"
            )
            _alert("warning", "多轮对齐结果不一致", _escaped(body))

        method = result.get("alignment_method") or "未记录"
        weight = evaluation.get("evaluated_weight") or 0
        st.markdown(
            '<div class="ec-meta-row">'
            f'<span class="ec-chip">对齐方式 <strong>{_escaped(method)}</strong></span>'
            f'<span class="ec-chip">评估权重覆盖 <strong>{weight * 100:.0f}%</strong></span>'
            "</div>",
            unsafe_allow_html=True,
        )
        st.markdown(
            '<div class="ec-note">分数衡量的是两段文本之间的信息保真度，'
            "不代表原文主张为真，也不替代人工判断。</div>",
            unsafe_allow_html=True,
        )

    # --- 四维得分：桌面端 2×2 网格卡片，压缩纵向高度 ---
    _section_header(
        "DIMENSIONS / 评分维度",
        "四维得分",
        "缺少证据的维度不计分，其余维度重新归一化。",
        compact=True,
    )
    meter_colors = ["#c8a878", "#a98f68", "#8b8f95", "#6e6a63"]
    bars = "".join(
        _bar_row(
            item.get("label", key),
            item.get("score"),
            item.get("weight"),
            meter_colors[i % len(meter_colors)],
        )
        for i, (key, item) in enumerate(dimensions.items())
    )
    st.markdown(f'<div class="ec-dim-grid">{bars}</div>', unsafe_allow_html=True)

    # --- 评分溯源 ---
    trace = _render_score_traceability(result, key_prefix=key_prefix)

    # --- 逐句对齐：双层结构行（主信息行 + 通栏详情行） ---
    _section_header(
        "ALIGNMENT / 逐句对齐",
        "逐句对齐",
        "每一条对应一组原文与译文主张；无法判断的项目明确标为「需复核」。",
        compact=True,
    )
    source_texts = {c.get("id"): c.get("text", "") for c in result.get("source_claims", [])}
    target_texts = {c.get("id"): c.get("text", "") for c in result.get("target_claims", [])}
    align_items = result.get("alignments") or []
    loss_n = sum(
        1 for a in align_items if _LOSS_VARIANT.get(a.get("status"), ("review", True))[1]
    )
    with st.container(key=f"align-block-{key_prefix}"):
        if align_items:
            st.markdown(
                '<div class="ec-filter-row">'
                '<span class="ec-filter-label">Filter / 筛选</span>'
                '<button type="button" class="ec-pill is-active" data-ec-filter="all">'
                f"全部 <em>{len(align_items)}</em></button>"
                '<button type="button" class="ec-pill" data-ec-filter="loss">'
                f"存在信息损失 <em>{loss_n}</em></button>"
                "</div>",
                unsafe_allow_html=True,
            )
            cards = []
            for i, item in enumerate(align_items, 1):
                status = item.get("status", "needs_review")
                variant, loss = _LOSS_VARIANT.get(status, ("review", True))
                src = _escaped(source_texts.get(item.get("source_id"), "—"))
                tgt = _escaped(target_texts.get(item.get("target_id"), "—"))
                reason = _escaped(item.get("reason")) or "（模型未给出理由）"
                cards.append(
                    f'<div class="ec-align ec-align--{variant}" data-loss="{int(loss)}">'
                    '<div class="ec-align-main">'
                    f'<span class="ec-align-idx">#{i:02d}</span>'
                    '<div class="ec-align-src"><span class="ec-align-side">SRC / 原文主张</span>'
                    f'<div class="ec-align-text">{src}</div></div>'
                    '<div class="ec-align-tgt"><span class="ec-align-side">TGT / 译文主张</span>'
                    f'<div class="ec-align-text">{tgt}</div></div>'
                    f'<div class="ec-align-status">{_badge(status)}</div>'
                    '<div class="ec-align-score">'
                    f'<span class="ec-align-score-num">{_score_text(item.get("confidence"))}</span>'
                    '<span class="ec-align-side">置信度</span></div>'
                    "</div>"
                    '<div class="ec-align-detail">'
                    f'<p class="ec-align-reason">{reason}</p>'
                    '<div class="ec-align-tags">'
                    f'<span class="ec-chip">信息 <strong>{_score_text(item.get("confidence"))}</strong></span>'
                    f'<span class="ec-chip">事实 <strong>{_score_text(item.get("detail_score"))}</strong></span>'
                    f'<span class="ec-chip">语气 <strong>{_score_text(item.get("tone_score"))}</strong></span>'
                    "</div></div></div>"
                )
            st.markdown(
                '<div class="ec-align-list">' + "".join(cards) + "</div>",
                unsafe_allow_html=True,
            )
        else:
            _alert("info", "没有可展示的对齐明细")

    # --- 报告与溯源导出 ---
    _section_header("EXPORT / 导出", "报告与溯源归档", compact=True)
    markdown = result.get("report_markdown", "")
    trace_json = json.dumps({"result": result, "score_trace": trace}, ensure_ascii=False, indent=2)
    summary_text = _build_summary_text(result)
    dl_cols = st.columns([1, 1, 1, 1], gap="small")
    with dl_cols[0]:
        st.download_button(
            "下载 Markdown 报告",
            data=markdown.encode("utf-8"),
            file_name="echoes_report.md",
            mime="text/markdown",
            key=f"dl_md_{key_prefix}",
        )
    with dl_cols[1]:
        st.markdown(
            '<button type="button" class="ec-copy-btn" data-summary="'
            f'{html.escape(summary_text, quote=True)}">复制报告摘要</button>',
            unsafe_allow_html=True,
        )
    with dl_cols[2]:
        st.download_button(
            "下载评分溯源 JSON",
            data=trace_json.encode("utf-8"),
            file_name="echoes_trace.json",
            mime="application/json",
            key=f"dl_trace_{key_prefix}",
        )
    with st.expander("查看完整报告"):
        st.markdown(markdown)


# ============================================================
# 8. 页签一：单篇分析
# ============================================================

tab_single, tab_batch = st.tabs(["单篇分析", "CSV 批量"])

with tab_single:
    _section_header(
        "SINGLE / 单篇输入",
        "原文与译文",
        "输入一段原文和它的译文，逐条查看信息保留情况。",
    )
    with st.container(key="echo-single-input"):
        # 核心输入放在第一视觉顺位；快捷按钮与统计由 desk_js 组件注入。
        text_cols = st.columns(2, gap="large")
        with text_cols[0]:
            source_text = st.text_area("原文", height=170, key="source_text")
        with text_cols[1]:
            translated_text = st.text_area("译文", height=170, key="translated_text")

        # 可选项收拢为一行：示例入口 + 折叠抽屉，避免占用首屏垂直空间。
        def _seed_example() -> None:
            # on_click 回调在下一轮 widget 实例化前运行，可安全写入 widget 状态
            st.session_state["source_text"] = EXAMPLE_SOURCE
            st.session_state["translated_text"] = EXAMPLE_TARGET
            # 示例即英译中，语言一并落位，免去手动选择
            st.session_state["source_language"] = "en"
            st.session_state["target_language"] = "zh"

        quick_cols = st.columns([0.5, 2.4], gap="medium")
        with quick_cols[0]:
            st.button("填入示例文本", key="load_example", on_click=_seed_example)
        with quick_cols[1]:
            with st.expander("可选元数据：出处与语言（保持「未指定」时自动检测）"):
                meta_cols = st.columns([1.1, 1.4, 0.8, 0.8], gap="medium")
                with meta_cols[0]:
                    source_title = st.text_input("原文出处 · 标题（可选）", key="source_title")
                with meta_cols[1]:
                    source_url = st.text_input("原文出处 · 链接（可选）", key="source_url")
                with meta_cols[2]:
                    source_language = st.selectbox("原文语言", LANGUAGE_OPTIONS, key="source_language")
                with meta_cols[3]:
                    target_language = st.selectbox("译文语言", LANGUAGE_OPTIONS, key="target_language")

        # 两阶段运行态：点击 → 置 running 并 rerun → 按钮禁用 + spinner + 骨架屏 → 分析 → rerun。
        single_running = bool(st.session_state.get("single_running"))
        with st.container(key="run-single-busy" if single_running else "run-single-idle"):
            run_clicked = st.button(
                "正在分析语义…" if single_running else "开始分析",
                type="primary",
                key="run_single",
                disabled=single_running,
            )

        if run_clicked:
            if not source_text.strip() or not translated_text.strip():
                _alert("error", "原文和译文都不能为空")
            else:
                st.session_state["single_result"] = None
                st.session_state["single_running"] = True
                st.rerun()

        if st.session_state.get("single_running"):
            _analysis_skeleton()
            try:
                with runtime_config(_effective_overrides()):
                    st.session_state["single_result"] = analyze_pair(
                        source_text,
                        translated_text,
                        source_title=source_title,
                        source_url=source_url,
                        source_language=None if source_language == VALUE_NONE else source_language,
                        target_language=None if target_language == VALUE_NONE else target_language,
                        use_llm=use_llm,
                        weights=eff_weights,
                    )
                st.session_state["result_scroll"] = ".ec-score"
            except Exception as exc:
                st.session_state["single_error"] = str(exc)
            finally:
                st.session_state["single_running"] = False
            st.rerun()

        single_error = st.session_state.pop("single_error", None)
        if single_error:
            _alert("error", "分析失败", _escaped(single_error))

    if st.session_state.get("single_result") is not None:
        _render_result(st.session_state["single_result"], key_prefix="single")

# ============================================================
# 9. 页签二：CSV 批量 + 统计可视化 + 样本下钻溯源
# ============================================================


def _render_batch_results(results: list[dict]) -> None:
    st.markdown('<div class="ec-result-rule"></div>', unsafe_allow_html=True)
    _section_header(
        "BATCH / 批量结果",
        "统计概览",
        "先看整体分布，再下钻到单个样本进行评分溯源。",
    )

    # 统计一：各对齐状态出现次数；统计二：维度均分；统计三：样本分。
    status_counts = Counter()
    dimension_sums = Counter()
    dimension_n = Counter()
    overall_values = []

    for item in results:
        evaluation = item.get("evaluation", {})
        for status, count in (evaluation.get("counts") or {}).items():
            status_counts[status] += count
        for key, dim in (evaluation.get("dimensions") or {}).items():
            score = dim.get("score")
            if score is not None:
                dlabel = dim.get("label", key)
                dimension_sums[dlabel] += float(score)
                dimension_n[dlabel] += 1
        if evaluation.get("overall_score") is not None:
            overall_values.append(float(evaluation["overall_score"]))

    col_a, col_b = st.columns(2, gap="large")
    with col_a:
        if status_counts:
            total = sum(status_counts.values())
            dist_rows = []
            for status, count in status_counts.most_common():
                meta = _status(status)
                pct = count / total * 100
                dist_rows.append(
                    '<div class="ec-dist-row">'
                    f'{_badge(status)}'
                    f'<span class="ec-dist-count">{count} 条 · {pct:.0f}%</span>'
                    "</div>"
                    '<div class="ec-meter-track">'
                    f'<div class="ec-meter-fill" style="width:{pct:.1f}%;'
                    f'background:{meta["bar"]}"></div></div>'
                )
            dist_body = "".join(dist_rows)
            dist_meta = f"{total} 条判断"
        else:
            dist_body = '<p class="ec-muted">没有状态统计。</p>'
            dist_meta = "暂无数据"
        st.markdown(
            '<div class="ec-card"><div class="ec-card-head">'
            f"<h3>对齐状态分布</h3><span>{dist_meta}</span></div>"
            f"{dist_body}</div>",
            unsafe_allow_html=True,
        )

    with col_b:
        if dimension_sums:
            meter_colors = ["#c8a878", "#a98f68", "#8b8f95", "#6e6a63"]
            avg_body = "".join(
                _bar_row(
                    dlabel,
                    total / dimension_n[dlabel],
                    color=meter_colors[i % len(meter_colors)],
                )
                for i, (dlabel, total) in enumerate(dimension_sums.items())
            )
            avg_meta = f"{len(dimension_sums)} 个维度"
        else:
            avg_body = '<p class="ec-muted">没有可用的维度分数（可能全部降级）。</p>'
            avg_meta = "暂无数据"
        st.markdown(
            '<div class="ec-card"><div class="ec-card-head">'
            f"<h3>各维度平均分</h3><span>{avg_meta}</span></div>"
            f"{avg_body}</div>",
            unsafe_allow_html=True,
        )

    if overall_values:
        st.metric(
            "样本平均综合分",
            f"{sum(overall_values) / len(overall_values):.2f}",
            help=f"基于 {len(overall_values)} 条有评分的样本",
        )

    _section_header(
        "SAMPLES / 样本明细",
        "逐样本结果",
        "降级与不稳定状态会直接标在表格里，便于定位需要复核的样本。",
        compact=True,
    )
    st.dataframe(
        [
            {
                "样本": item.get("sample_id"),
                "综合分": _score_text(item.get("evaluation", {}).get("overall_score")),
                "降级": "是" if item.get("degraded") else "否",
                "不稳定": "是" if item.get("unstable") else "否",
                "原因": "；".join(
                    list(item.get("degraded_reasons") or [])
                    + (["多轮对齐结果不一致"] if item.get("unstable") else [])
                ),
            }
            for item in results
        ],
        width="stretch",
        hide_index=True,
    )
    payload = json.dumps(results, ensure_ascii=False, indent=2)
    st.download_button(
        "下载 JSON 结果",
        data=payload.encode("utf-8"),
        file_name="echoes_batch.json",
        mime="application/json",
        key="dl_batch_json",
    )

    _section_header(
        "DRILL-DOWN / 样本评分溯源",
        "单样本下钻溯源",
        "任选一条样本，展开其四维计算依据、主张定位与多轮轨迹。",
        compact=True,
    )
    selected_sample_idx = st.selectbox(
        "选择要溯源的样本",
        list(range(len(results))),
        format_func=lambda idx: (
            f"{results[idx].get('sample_id', f'row{idx + 1}')} · "
            + (
                "失败"
                if results[idx].get("error")
                else f"综合分 {_score_text((results[idx].get('evaluation') or {}).get('overall_score'))}"
            )
        ),
        key="batch_sample_select",
    )
    _render_result(results[selected_sample_idx], key_prefix=f"batch_{selected_sample_idx}")


with tab_batch:
    _section_header(
        "BATCH / 批量输入",
        "上传 CSV",
        "上传含 source_text 和 translated_text 两列的 CSV，批量分析后直接看到分布统计、逐样本分数与评分溯源。",
    )
    with st.container(key="echo-batch-input"):
        uploaded = st.file_uploader("上传 CSV", type=["csv"], key="batch_csv")

        if uploaded is not None:
            missing_cols: list[str] = []
            read_ok = True
            try:
                text = uploaded.getvalue().decode("utf-8-sig")
                reader = csv.DictReader(io.StringIO(text))
                fieldnames = reader.fieldnames or []
                missing_cols = [name for name in REQUIRED_COLUMNS if name not in fieldnames]
                rows = [] if missing_cols else list(reader)
            except Exception as exc:
                read_ok = False
                rows = []
                _alert("error", "CSV 读取失败", _escaped(exc))

            if read_ok and missing_cols:
                _alert(
                    "error",
                    "CSV 缺少必需列",
                    _escaped(
                        f"缺少列：{'、'.join(missing_cols)}。"
                        "文件需包含 source_text 和 translated_text 两列。"
                    ),
                )
            elif read_ok and not rows:
                _alert(
                    "warning",
                    "CSV 里没有数据行",
                    "请至少提供一条包含 source_text 和 translated_text 的样本。",
                )

            if rows:
                st.caption(f"共读到 {len(rows)} 条样本")
                batch_running = bool(st.session_state.get("batch_running"))
                with st.container(key="run-batch-busy" if batch_running else "run-batch-idle"):
                    batch_clicked = st.button(
                        f"正在分析 {len(rows)} 条样本…" if batch_running else "开始批量分析",
                        type="primary",
                        key="run_batch",
                        disabled=batch_running,
                    )
                if batch_clicked and not batch_running:
                    st.session_state.pop("batch_sample_select", None)
                    st.session_state["batch_results"] = []
                    st.session_state["batch_running"] = True
                    st.rerun()
                if st.session_state.get("batch_running"):
                    _analysis_skeleton()
                    progress_bar = st.progress(0.0, text=f"准备分析 {len(rows)} 条样本…")

                    def _on_batch_progress(done: int, total: int, item: dict) -> None:
                        sample_id = item.get("sample_id", f"row{done}")
                        state = "失败" if item.get("error") else "完成"
                        progress_bar.progress(
                            done / max(total, 1),
                            text=f"已处理 {done} / {total} 条 · 最近：{sample_id}（{state}）",
                        )

                    try:
                        with runtime_config(_effective_overrides()):
                            st.session_state["batch_results"] = analyze_rows(
                                rows,
                                use_llm=use_llm,
                                weights=eff_weights,
                                progress=_on_batch_progress,
                            )
                        st.session_state["result_scroll"] = ".ec-dist-row"
                    except Exception as exc:
                        st.session_state["batch_error"] = str(exc)
                        st.session_state["batch_results"] = []
                    finally:
                        st.session_state["batch_running"] = False
                    st.rerun()
                batch_error = st.session_state.pop("batch_error", None)
                if batch_error:
                    _alert("error", "批量分析失败", _escaped(batch_error))

    if st.session_state.get("batch_results"):
        _render_batch_results(st.session_state["batch_results"])

_keep_draft()
_footer()
