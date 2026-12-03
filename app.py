"""GNOME/Wayland desktop card for TokenCard."""

import json
import os
import subprocess
import sys
import ctypes
from datetime import datetime
from decimal import Decimal, InvalidOperation
from math import log10
from threading import Thread

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GdkX11", "4.0")
from gi.repository import Adw, Gdk, GdkX11, GLib, Gtk, Pango

from desktop import (
    APP_ID, AUTOSTART, CARD_CACHE, atomic_write, load_settings, save_settings, set_autostart,
)
from sources import (
    CACHE_REASON_ORDER, SOURCES, SourceError, Stats, money, number, remaining,
    retain_missing_stats,
)
from visuals import (
    MISS_COLORS, PALETTE, STREET, colored_money_number, colored_token_number,
    cylinder_gauge, daily_bar_chart, daily_cost_chart, daily_miss_chart, equalizer,
    horizontal_band, looks_like_money, model_pie_chart, token_tier, usage_table_row,
)


METRICS = {
    "today": "今日已用 Token",
    "plan_5h": "5 小时剩余额度",
    "plan_5h_reset": "5 小时重置时间",
    "plan_week": "每周剩余额度",
    "plan_week_reset": "每周重置时间",
    "tokens": "已用 Token",
    "costs": "已用费用",
    "budget": "费用预算剩余",
    "quota": "Token 预算剩余",
    "balance": "真实账户余额",
    "openai_balance": "OpenAI 账户余额",
    "deepseek_balance": "DeepSeek 账户余额",
}
CARD_METRICS = {
    "today": "Tokens used today",
    "plan_5h": "5-hour limit remaining",
    "plan_5h_reset": "5-hour reset time",
    "plan_week": "Weekly limit remaining",
    "plan_week_reset": "Weekly reset time",
    "tokens": "Tokens used",
    "costs": "Cost used",
    "budget": "Cost budget remaining",
    "quota": "Token budget remaining",
    "balance": "Account balance",
    "openai_balance": "OpenAI account balance",
    "deepseek_balance": "DeepSeek account balance",
}
DEFAULT_METRICS = ["today", "plan_5h", "plan_5h_reset", "plan_week", "plan_week_reset", "tokens"]
SOURCE_IDS = list(SOURCES)
DAILY_SOURCES = {"chatgpt", "openai", "deepseek"}
STYLE = b"""
window.equalizer-window, window.equalizer-window > contents {
    background: alpha(#000000, 0);
    box-shadow: none;
    border: none;
}
.token-card {
    color: #26324a;
    background: rgba(246, 250, 255, 0.76);
    border: none;
    border-radius: 0;
    box-shadow: none;
    padding: 14px;
}
.brand-kicker { color: #b8ff36; font-size: 0.69em; font-weight: 900; letter-spacing: 0.22em; }
.token-wordmark { color: #fffdf7; font-size: 1.38em; font-weight: 900; letter-spacing: -0.03em; }
.graffiti-tag {
    color: #26324a; background: #ff7fba; font-size: 0.67em; font-weight: 900;
    border-radius: 0; padding: 4px 8px; margin-left: 8px;
}
.source-picker {
    color: #526078; background: #edf2f8; border: none; border-radius: 0;
    box-shadow: none; min-height: 29px; padding: 0 8px;
}
.source-picker:hover { background: #dfeaff; }
.card-action {
    color: #246bfd; background: #e7f0ff; border: none; border-radius: 0;
    box-shadow: none; min-width: 30px; min-height: 30px; padding: 0;
}
.card-action:hover { background: #d0ff7c; }
.card-action.secondary { color: #526078; background: #edf2f8; }
.card-action.secondary:hover { background: #dfeaff; }
.metric-tile { background: #ffffff; border: none; border-radius: 0; padding: 12px; }
.metric-index { color: #ff4fa3; font-size: 0.65em; font-weight: 900; }
.metric-name { color: #9c9c98; font-size: 0.72em; font-weight: 700; }
.metric-value { color: #fffdf7; font-size: 1.15em; font-weight: 900; }
.metric-accent { background: #b8ff36; border-radius: 0; min-height: 4px; }
.card-status { color: #7f7f7a; font-size: 0.69em; }
.empty-card { color: #9c9c98; font-size: 0.88em; padding: 23px; }
.street-window, .street-window > contents { background: #f4f7fb; color: #26324a; }
.street-header { background: #ffffff; color: #26324a; border: none; box-shadow: none; }
.street-page { background: #f4f7fb; color: #26324a; }
.street-title { color: #b8ff36; font-size: 1.35em; font-weight: 900; letter-spacing: 0.08em; }
.street-note { color: #898984; font-size: 0.78em; }
.provider-label { color: #ff4fa3; font-size: 0.72em; font-weight: 900; margin: 2px 12px; }
.street-window button { color: #526078; background: #edf2f8; border: none; border-radius: 0; box-shadow: none; }
.street-window button:hover { background: #dfeaff; }
.street-window headerbar { background: #ffffff; color: #26324a; border: none; box-shadow: none; }
.comic-app { background: #f4f7fb; color: #26324a; }
.comic-topbar { background: #ffffff; padding: 10px 14px; }
.comic-nav button {
    color: #7b879c; background: alpha(#000000, 0); border: none; border-radius: 0;
    box-shadow: none; padding: 8px 13px; font-weight: 900; letter-spacing: 0.08em;
}
.comic-nav button:hover { color: #246bfd; background: #eef4ff; }
.comic-nav button.active { color: #246bfd; background: #e7f0ff; }
.comic-action {
    color: #526078; background: #edf2f8; border: none; border-radius: 0;
    box-shadow: none; min-width: 34px; min-height: 34px;
}
.comic-action:hover { color: #246bfd; background: #dfeaff; }
.comic-canvas { background: #f4f7fb; color: #26324a; padding: 22px; }
.comic-heading { color: #26324a; font-size: 1.55em; font-weight: 800; letter-spacing: -0.03em; }
.comic-kicker { color: #e72d75; font-size: 0.72em; font-weight: 900; letter-spacing: 0.18em; }
.comic-copy { color: #5f5d57; font-size: 0.82em; }
.comic-section { background: #ffffff; color: #26324a; border: none; border-radius: 0; padding: 16px; }
.comic-section-title { color: #26324a; font-size: 1.05em; font-weight: 800; }
.comic-warning { color: #526078; background: #edf2f8; border-radius: 0; padding: 12px; font-weight: 700; }
.comic-model-name { color: #26324a; font-weight: 700; }
.comic-model-value { color: #e72d75; font-weight: 900; }
.usage-table { background: #ffffff; padding: 4px 18px; }
.usage-row { min-height: 58px; border-bottom: 1px solid #e8eaed; }
.usage-row:hover { background: #f7f9fb; }
.usage-name { color: #30343b; font-weight: 700; }
.token-number { font-size: 1.30em; font-weight: 900; font-family: monospace; }
.token-low { color: #20a464; }
.token-mid { color: #3478df; }
.token-high { color: #e5484d; }
.summary-row { margin-bottom: 2px; }
.summary-box { background: #ffffff; padding: 16px 18px; min-height: 78px; }
.summary-name { color: #727780; font-size: 0.75em; font-weight: 700; }
.summary-value { color: #26324a; font-size: 1.70em; font-weight: 900; }
.vendor-card { background: #ffffff; padding: 17px; }
.vendor-name { color: #246bfd; font-size: 0.82em; font-weight: 900; }
.vendor-metric-name { color: #8792a5; font-size: 0.68em; font-weight: 700; }
.vendor-metric-value { color: #26324a; font-size: 1.35em; font-weight: 900; }
.model-row { background: #ffffff; padding: 9px 12px; border-bottom: 1px solid #eceef1; }
.model-dot { color: #3478df; font-size: 1.25em; }
.comic-app preferencespage, .comic-app preferenceswindow > contents { background: #f4f7fb; color: #26324a; }
.comic-app preferencesgroup { color: #26324a; }
.comic-app row { background: #ffffff; color: #26324a; border: none; border-radius: 0; }
.comic-app entry { color: #26324a; background: #ffffff; border-radius: 0; }
.comic-app switch { border-radius: 0; }
/* Final visual language: restrained black-and-white manga ink. */
.token-card { color:#111216; background:rgba(255,255,255,.76); }
.comic-app, .comic-canvas { background:#f3f3f0; color:#111216; }
.comic-topbar { background:#ffffff; border-bottom:2px solid #111216; }
.comic-nav button { color:#77787c; background:alpha(#000000, 0); }
.comic-nav button:hover { color:#111216; background:#eeeeeb; }
.comic-nav button.active { color:#111216; background:#ffffff; border-bottom:3px solid #111216; }
.comic-action { color:#111216; background:#eeeeeb; }
.comic-action:hover { color:#ffffff; background:#111216; }
.comic-heading, .comic-section-title, .comic-model-name,
.summary-value, .vendor-metric-value { color:#111216; }
.comic-section, .summary-box, .vendor-card, .usage-table, .model-row { background:#ffffff; }
.vendor-name { color:#111216; border-left:4px solid #111216; padding-left:8px; }
.model-dot { color:#111216; }
.token-low { color:#77787c; }
.token-mid { color:#44454a; }
.token-high { color:#111216; }
.usage-row:hover { background:#f0f0ed; }
.comic-warning { color:#44454a; background:#e8e8e4; }
.street-window row, .street-window preferencesgroup, .street-window .card {
    color: #26324a; background: #ffffff; border: none; box-shadow: none;
}
.chart-panel { padding: 16px; border-radius: 0; }
.chart-axis { font-size: 0.86em; }

/* StyleKit / pop-art final layer. Flat fills only; dots are print texture. */
window.equalizer-window, window.equalizer-window > contents {
    background: alpha(#000000, 0);
}
.token-card {
    color: #000000;
    background-color: #ffdd00;
    border: 4px solid #000000;
    border-radius: 0;
    box-shadow: 6px 6px 0 #000000;
    padding: 16px;
}
.empty-card {
    color: #000000;
    background: #ffffff;
    border: 4px solid #000000;
    border-radius: 0;
    box-shadow: 4px 4px 0 #000000;
    font-size: 1em;
    font-weight: 900;
    padding: 24px;
}
.street-window, .street-window > contents, .comic-app, .comic-canvas {
    color: #000000;
    background: #ffdd00;
}
.comic-topbar {
    background: #ffffff;
    border-bottom: 4px solid #000000;
    padding: 12px 16px;
}
.comic-nav button, .comic-action, .street-window button {
    color: #000000;
    background: #ffffff;
    border: 4px solid #000000;
    border-radius: 0;
    box-shadow: 4px 4px 0 #000000;
    font-weight: 900;
    letter-spacing: .04em;
    min-height: 44px;
    padding: 8px 14px;
    transition: none;
}
.comic-nav button:hover, .comic-action:hover, .street-window button:hover {
    color: #000000;
    background: #ff69b4;
    box-shadow: 6px 6px 0 #000000;
}
.comic-nav button:active, .comic-action:active, .street-window button:active {
    background: #00bfff;
    box-shadow: 2px 2px 0 #000000;
    transform: translate(4px, 4px);
}
.comic-nav button:focus-visible, .comic-action:focus-visible,
.street-window button:focus-visible, .comic-app entry:focus-visible {
    outline: 3px solid #a486ff;
    outline-offset: 3px;
}
.comic-nav button.active {
    color: #000000;
    background: #ffdd00;
    border: 4px solid #000000;
    box-shadow: 4px 4px 0 #000000;
}
.comic-canvas { padding: 28px; }
.comic-hero {
    color: #000000;
    background-color: #00bfff;
    border: 4px solid #000000;
    border-radius: 0;
    box-shadow: 6px 6px 0 #000000;
    padding: 24px;
}
.comic-heading {
    color: #ffffff;
    font-family: "Arial Black", Impact, Sans;
    font-size: 3.2em;
    font-weight: 900;
    letter-spacing: -.02em;
    text-shadow: 4px 4px 0 #000000;
}
.comic-kicker {
    color: #000000;
    background: #ff69b4;
    border: 3px solid #000000;
    border-radius: 0;
    font-size: 1em;
    font-weight: 900;
    letter-spacing: .08em;
    padding: 6px 10px;
}
.comic-copy {
    color: #000000;
    font-size: 1em;
    font-weight: 900;
}
.comic-section, .summary-box, .vendor-card, .usage-table, .chart-panel {
    color: #000000;
    background: #ffffff;
    border: 4px solid #000000;
    border-radius: 0;
    box-shadow: 6px 6px 0 #000000;
}
.comic-section, .summary-box, .vendor-card { padding: 20px; }
.comic-section-title {
    color: #000000;
    font-family: "Arial Black", Impact, Sans;
    font-size: 1.35em;
    font-weight: 900;
    letter-spacing: -.02em;
}
.summary-name, .vendor-metric-name {
    color: #000000;
    font-size: .85em;
    font-weight: 900;
    letter-spacing: .04em;
}
.summary-value, .vendor-metric-value, .token-number {
    color: #000000;
    font-size: 1.45em;
    font-weight: 900;
}
.summary-box:nth-child(2n) { background: #ff69b4; }
.summary-box:nth-child(3n) { background: #00bfff; }
.vendor-card:nth-child(2n) { background: #ffdd00; }
.vendor-card:nth-child(3n) { background: #ff69b4; }
.vendor-name {
    color: #000000;
    background: #00bfff;
    border: 3px solid #000000;
    border-radius: 0;
    font-size: 1em;
    font-weight: 900;
    padding: 6px 10px;
}
.usage-row, .model-row {
    color: #000000;
    background: #ffffff;
    border-bottom: 3px solid #000000;
    min-height: 62px;
    padding: 8px 12px;
}
.usage-row:hover, .model-row:hover { background: #ffdd00; }
.usage-name, .comic-model-name { color: #000000; font-weight: 900; }
.model-dot, .token-low { color: #00bfff; }
.token-mid { color: #a486ff; }
.token-high { color: #ff69b4; }
.comic-warning {
    color: #000000;
    background: #ffdd00;
    border: 4px solid #000000;
    border-radius: 0;
    box-shadow: 4px 4px 0 #000000;
    font-size: 1em;
    font-weight: 900;
    padding: 18px;
}
.comic-app preferencespage, .comic-app preferenceswindow > contents { background: #ffdd00; color: #000000; }
.comic-app preferencesgroup { color: #000000; }
.comic-app row, .comic-app entry {
    color: #000000;
    background: #ffffff;
    border: 3px solid #000000;
    border-radius: 0;
}
.comic-app entry:focus { border-color: #ff69b4; box-shadow: 4px 4px 0 #ff69b4; }
.comic-app switch { border: 4px solid #1a1c2c; border-radius: 0; }
.chart-axis { color: #000000; font-size: .9em; font-weight: 900; }

/* StyleKit / pop-art final layer. Flat saturated fills and heavy outlines. */
* { transition: none; }
.token-card {
    color: #000000;
    background: #ffffff;
    border: 4px solid #000000;
    border-radius: 0;
    box-shadow: 4px 4px 0 #000000;
    padding: 12px;
}
.pixel-card-header {
    color: #ffffff;
    background: #1a1c2c;
    border-bottom: 4px solid #ff004d;
    padding: 8px;
}
.pixel-card-title {
    color: #ffec27;
    font-family: Monospace;
    font-size: 1em;
    font-weight: 900;
    letter-spacing: .12em;
}
.card-action, .comic-nav button, .comic-action, .street-window button {
    color: #000000;
    background: #ff69b4;
    border: 4px solid #000000;
    border-radius: 0;
    box-shadow: 4px 4px 0 #000000;
    min-width: 44px;
    min-height: 44px;
    padding: 8px;
    transition: none;
}
.card-action:hover, .comic-nav button:hover, .comic-action:hover, .street-window button:hover {
    color: #ffffff;
    background: #00bfff;
    box-shadow: 4px 4px 0 #000000;
}
.card-action:active, .comic-nav button:active, .comic-action:active, .street-window button:active {
    background: #00bfff;
    box-shadow: none;
    transform: translate(4px, 4px);
}
.card-action:checked { color: #000000; background: #ffdd00; }
.card-footer { border-top: 4px solid #000000; padding-top: 8px; }
.resize-grip {
    color: #000000;
    background: #ffdd00;
    border: 4px solid #000000;
    border-radius: 0;
    min-width: 32px;
    min-height: 32px;
    padding: 0;
}
.empty-card, .comic-section, .summary-box, .vendor-card, .usage-table, .chart-panel {
    color: #000000;
    background: #ffffff;
    border: 4px solid #000000;
    border-radius: 0;
    box-shadow: 4px 4px 0 #000000;
}
.street-window, .street-window > contents, .comic-app, .comic-canvas,
.comic-app preferencespage, .comic-app preferenceswindow > contents {
    color: #000000;
    background: #ffffff;
}
.comic-topbar {
    background: #000000;
    border-bottom: 4px solid #ff69b4;
    padding: 8px 12px;
}
.comic-nav button.active { color: #000000; background: #ffdd00; border: 4px solid #ffffff; }
.comic-canvas { padding: 24px; }
.comic-hero {
    color: #ffffff;
    background: #1a1c2c;
    border: 4px solid #1a1c2c;
    border-radius: 0;
    box-shadow: 4px 4px 0 #ff004d;
    padding: 24px;
}
.comic-heading {
    color: #ffec27;
    font-family: Monospace;
    font-size: 2em;
    font-weight: 900;
    letter-spacing: .05em;
    text-shadow: none;
}
.comic-kicker {
    color: #ffffff;
    background: #ff004d;
    border: 4px solid #ffffff;
    border-radius: 0;
    font-family: Monospace;
    font-weight: 900;
    letter-spacing: .12em;
    padding: 4px 8px;
}
.comic-copy { color: #ffffff; font-family: Monospace; font-size: 1em; font-weight: 400; }
.comic-section-title, .summary-value, .vendor-metric-value, .token-number,
.usage-name, .comic-model-name, .summary-name, .vendor-metric-name {
    color: #1a1c2c;
    font-family: Monospace;
    font-weight: 900;
}
.summary-box:nth-child(2n) { background: #00bfff; }
.summary-box:nth-child(3n) { background: #ffdd00; }
.vendor-card:nth-child(2n) { background: #a486ff; }
.vendor-card:nth-child(3n) { background: #ffdd00; }
.vendor-name {
    color: #ffffff;
    background: #ff69b4;
    border: 4px solid #000000;
    border-radius: 0;
    padding: 4px 8px;
}
.usage-row, .model-row {
    color: #000000;
    background: #ffffff;
    border-bottom: 4px solid #000000;
}
.usage-row:hover, .model-row:hover { background: #00bfff; }
.model-dot, .token-mid { color: #00bfff; }
.token-low { color: #a486ff; }
.token-high { color: #ff69b4; }
.comic-warning {
    color: #000000;
    background: #ffdd00;
    border: 4px solid #000000;
    border-radius: 0;
    box-shadow: 4px 4px 0 #000000;
}
.comic-app row, .comic-app entry {
    color: #1a1c2c;
    background: #ffffff;
    border: 4px solid #1a1c2c;
    border-radius: 0;
}
.comic-app entry:focus { border-color: #29adff; box-shadow: inset 0 0 0 2px #29adff; }
.comic-app switch { border: 4px solid #1a1c2c; border-radius: 0; }
.chart-axis { color: #1a1c2c; font-family: Monospace; font-weight: 900; }

/* StyleKit / glitch-art final override: sharp CMY signal on black. */
* {
    font-family: Monospace;
    border-radius: 0;
    transition: none;
}
.equalizer-window, .token-card, .street-window, .street-window > contents,
.comic-app, .comic-canvas, .comic-app preferencespage,
.comic-app preferenceswindow > contents {
    color: #ffffff;
    background: #0a0a0a;
}
.token-card {
    border: 3px solid #00ffff;
    border-left: 8px solid #00ffff;
    box-shadow: 4px 4px 0 #ff00ff;
}
.card-footer, .comic-topbar { border-color: #ff00ff; background: #0a0a0a; }
.card-action, .comic-nav button, .comic-action, .street-window button {
    color: #0a0a0a;
    background: #00ffff;
    border: 2px solid #00ffff;
    box-shadow: 4px 4px 0 #ff00ff;
    font-weight: 900;
    letter-spacing: .14em;
}
.card-action:hover, .comic-nav button:hover, .comic-action:hover,
.street-window button:hover, .comic-nav button.active {
    color: #0a0a0a;
    background: #ff00ff;
    border-color: #ff00ff;
    box-shadow: 4px 4px 0 #00ffff;
}
.card-action:active, .comic-nav button:active, .comic-action:active,
.street-window button:active { box-shadow: none; transform: skew(-6deg, 0deg) scaleY(.9); }
.comic-section, .summary-box, .vendor-card, .usage-table, .chart-panel,
.empty-card, .comic-warning {
    color: #ffffff;
    background: #111111;
    border: 0;
    border-left: 6px solid #00ffff;
    box-shadow: none;
}
.comic-section:hover, .summary-box:hover, .vendor-card:hover { border-left-color: #ff00ff; }
.summary-box:nth-child(2n), .summary-box:nth-child(3n),
.vendor-card:nth-child(2n), .vendor-card:nth-child(3n), .chart-current {
    color: #ffffff;
    background: #111111;
}
.comic-section-title, .vendor-name {
    color: #ffffff;
    background: transparent;
    border: 0;
    font-size: 1.65em;
    font-weight: 900;
    letter-spacing: .08em;
    text-shadow: 3px 0 #ff00ff, -3px 0 #00ffff;
}
.summary-name, .vendor-metric-name { color: #ffff00; font-size: 1em; letter-spacing: .14em; }
.summary-value, .vendor-metric-value, .comic-model-value { color: #00ffff; font-size: 1.35em; font-weight: 900; }
.token-number, .token-number label { font-size: 1.45em; font-weight: 900; }
.token-low { color: #00ffff; }
.token-mid { color: #ffff00; }
.token-high { color: #ff00ff; }
.comic-model-name { color: #ffffff; font-size: 1.22em; font-weight: 900; }
.model-row { color: #ffffff; background: #111111; border-bottom: 2px solid #00ffff; padding: 10px; }
.model-row:hover { background: #0a0a0a; border-color: #ff00ff; }
.comic-warning { color: #ffff00; }
.comic-app row, .comic-app entry {
    color: #00ffff;
    background: #0a0a0a;
    border: 2px solid #00ffff;
}
.comic-app entry:focus { border-color: #ff00ff; box-shadow: 3px 0 #00ffff, -3px 0 #ffff00; }
.chart-axis { color: #00ffff; }

/* StyleKit / comic-style final override: paper panels and heavy ink. */
* { font-family: "Comic Sans MS", "Segoe UI", sans-serif; }
.equalizer-window, .street-window, .street-window > contents, .comic-app,
.comic-canvas, .comic-app preferencespage, .comic-app preferenceswindow > contents {
    color: #1a1a1a;
    background: #ffffff;
}
.token-card {
    color: #1a1a1a;
    background: #ffffff;
    border: 4px solid #1a1a1a;
    border-radius: 0;
    box-shadow: 8px 8px 0 #1a1a1a;
    padding: 12px;
}
.card-action, .comic-nav button, .comic-action, .street-window button {
    color: #1a1a1a;
    background: #ffffff;
    border: 4px solid #1a1a1a;
    border-radius: 0;
    box-shadow: 4px 4px 0 #1a1a1a;
    font-weight: 900;
    letter-spacing: .08em;
}
.card-action:hover, .comic-nav button:hover, .comic-action:hover,
.street-window button:hover, .comic-nav button.active {
    color: #1a1a1a;
    background: #ffcc00;
    border-color: #1a1a1a;
    box-shadow: 4px 4px 0 #ff3333;
}
.card-action:active, .comic-nav button:active, .comic-action:active,
.street-window button:active { box-shadow: none; transform: translate(4px, 4px); }
.comic-topbar { color: #1a1a1a; background: #ffffff; border-bottom: 4px solid #1a1a1a; }
.comic-section, .summary-box, .vendor-card, .usage-table, .chart-panel,
.empty-card, .comic-warning, .summary-box:nth-child(2n),
.summary-box:nth-child(3n), .vendor-card:nth-child(2n),
.vendor-card:nth-child(3n), .chart-current {
    color: #1a1a1a;
    background: #ffffff;
    border: 4px solid #1a1a1a;
    border-radius: 0;
    box-shadow: 4px 4px 0 #1a1a1a;
}
.comic-section-title, .vendor-name {
    color: #ff3333;
    background: transparent;
    border: 0;
    font-family: Impact, "Arial Black", sans-serif;
    font-size: 1.7em;
    font-weight: 900;
    letter-spacing: .06em;
    text-shadow: 3px 3px 0 #ffcc00;
}
.summary-name, .vendor-metric-name { color: #1a1a1a; font-size: 1em; font-weight: 900; }
.summary-value, .vendor-metric-value, .comic-model-value { color: #3366ff; font-size: 1.35em; font-weight: 900; }
.token-number, .token-number label { font-size: 1.45em; font-weight: 900; }
.token-low { color: #33cc33; }
.token-mid { color: #3366ff; }
.token-high { color: #ff3333; }
.comic-model-name { color: #1a1a1a; font-size: 1.22em; font-weight: 900; }
.model-row { color: #1a1a1a; background: #ffffff; border-bottom: 4px solid #1a1a1a; padding: 10px; }
.model-row:hover { color: #1a1a1a; background: #ffcc00; border-color: #1a1a1a; }
.comic-warning { color: #1a1a1a; background: #ffcc00; }
.comic-app row, .comic-app entry {
    color: #1a1a1a;
    background: #ffffff;
    border: 4px solid #1a1a1a;
}
.comic-app entry:focus { border-color: #3366ff; box-shadow: 4px 4px 0 #1a1a1a; }
.chart-axis { color: #1a1a1a; }

/* StyleKit / ink-wash final override: restrained ink on xuan paper. */
* {
    font-family: "Noto Serif CJK SC", "Songti SC", STSong, Georgia, serif;
}
.equalizer-window, .street-window, .street-window > contents, .comic-app,
.comic-canvas, .comic-app preferencespage, .comic-app preferenceswindow > contents {
    color: #2c2c2c;
    background: #f8f5f0;
}
.token-card {
    color: #2c2c2c;
    background: #f8f5f0;
    border: 1px solid alpha(#2c2c2c, .24);
    border-radius: 0;
    box-shadow: none;
    padding: 16px;
}
.card-action, .comic-nav button, .comic-action, .street-window button {
    color: #2c2c2c;
    background: transparent;
    border: 1px solid alpha(#2c2c2c, .30);
    border-radius: 0;
    box-shadow: none;
    font-weight: 500;
    letter-spacing: .18em;
}
.card-action:hover, .comic-nav button:hover, .comic-action:hover,
.street-window button:hover, .comic-nav button.active {
    color: #2c2c2c;
    background: alpha(#c4b9a8, .28);
    border-color: alpha(#2c2c2c, .60);
    box-shadow: none;
    transform: none;
}
.card-action:active, .comic-nav button:active, .comic-action:active,
.street-window button:active { box-shadow: none; transform: none; }
.comic-topbar { color: #2c2c2c; background: #f8f5f0; border-bottom: 1px solid alpha(#2c2c2c, .20); }
.comic-section, .summary-box, .vendor-card, .usage-table, .chart-panel,
.empty-card, .comic-warning, .summary-box:nth-child(2n),
.summary-box:nth-child(3n), .vendor-card:nth-child(2n),
.vendor-card:nth-child(3n), .chart-current {
    color: #2c2c2c;
    background: #f8f5f0;
    border: 1px solid alpha(#2c2c2c, .16);
    border-radius: 0;
    box-shadow: none;
}
.comic-section:hover, .summary-box:hover, .vendor-card:hover {
    border-color: alpha(#2c2c2c, .35);
    box-shadow: none;
}
.comic-section-title, .vendor-name {
    color: #2c2c2c;
    background: transparent;
    border: 0;
    font-family: "Noto Serif CJK SC", "Songti SC", STSong, Georgia, serif;
    font-size: 1.65em;
    font-weight: 400;
    letter-spacing: .12em;
    text-shadow: none;
}
.summary-name, .vendor-metric-name { color: #6b7b6e; font-size: 1em; font-weight: 500; letter-spacing: .12em; }
.summary-value, .vendor-metric-value, .comic-model-value { color: #697a7c; font-size: 1.35em; font-weight: 500; }
.token-number, .token-number label { font-size: 1.45em; font-weight: 500; }
.token-low { color: #6b7b6e; }
.token-mid { color: #697a7c; }
.token-high { color: #a89279; }
.comic-model-name { color: #2c2c2c; font-size: 1.22em; font-weight: 400; }
.model-row { color: #2c2c2c; background: #f8f5f0; border-bottom: 1px solid alpha(#2c2c2c, .18); padding: 12px; }
.model-row:hover { color: #2c2c2c; background: alpha(#c4b9a8, .24); border-color: alpha(#2c2c2c, .35); }
.comic-warning { color: #6b7b6e; background: alpha(#c4b9a8, .24); }
.comic-app row, .comic-app entry {
    color: #2c2c2c;
    background: #f8f5f0;
    border: 1px solid alpha(#2c2c2c, .20);
    box-shadow: none;
}
.comic-app entry:focus { border-color: #6b7b6e; box-shadow: none; }
.chart-axis { color: #697a7c; }

/* Final StyleKit / pop-art restoration. */
* { font-family: "Arial Black", Impact, sans-serif; }
.equalizer-window, .street-window, .street-window > contents, .comic-app,
.comic-canvas, .comic-app preferencespage, .comic-app preferenceswindow > contents {
    color: #000000;
    background: #ffdd00;
}
.token-card {
    color: #000000;
    background: #ffffff;
    border: 4px solid #000000;
    border-radius: 2px;
    box-shadow: 6px 6px 0 #000000;
    padding: 12px;
}
.card-action, .comic-nav button, .comic-action, .street-window button {
    color: #000000;
    background: #ff69b4;
    border: 4px solid #000000;
    border-radius: 2px;
    box-shadow: 4px 4px 0 #000000;
    font-weight: 900;
}
.card-action:hover, .comic-nav button:hover, .comic-action:hover,
.street-window button:hover, .comic-nav button.active {
    color: #000000;
    background: #00bfff;
    border-color: #000000;
    box-shadow: 6px 6px 0 #000000;
    transform: none;
}
.card-action:active, .comic-nav button:active, .comic-action:active,
.street-window button:active { box-shadow: none; transform: translate(4px, 4px); }
.comic-topbar { color: #000000; background: #ffffff; border-bottom: 4px solid #000000; }
.comic-section, .summary-box, .vendor-card, .usage-table, .chart-panel,
.empty-card, .comic-warning, .summary-box:nth-child(2n),
.summary-box:nth-child(3n), .vendor-card:nth-child(2n),
.vendor-card:nth-child(3n), .chart-current {
    color: #000000;
    background: #ffffff;
    border: 4px solid #000000;
    border-radius: 2px;
    box-shadow: 4px 4px 0 #000000;
}
.summary-box:nth-child(2n), .vendor-card:nth-child(2n) { background: #00bfff; }
.summary-box:nth-child(3n), .vendor-card:nth-child(3n) { background: #ffdd00; }
.comic-section-title, .vendor-name {
    color: #000000;
    background: #ff69b4;
    border: 4px solid #000000;
    font-family: "Arial Black", Impact, sans-serif;
    font-size: 1.65em;
    font-weight: 900;
    letter-spacing: .06em;
    text-shadow: none;
    padding: 6px 10px;
}
.summary-name, .vendor-metric-name { color: #000000; font-size: 1em; font-weight: 900; }
.summary-value, .vendor-metric-value, .comic-model-value { color: #000000; font-size: 1.65em; font-weight: 900; }
.token-number, .token-number label { font-size: 1.8em; font-weight: 900; }
.summary-row > .summary-box .token-number,
.summary-row > .summary-box .token-number label { font-size: 2.05em; }
.token-low { color: #000000; }
.token-mid { color: #a486ff; }
.token-high { color: #ff69b4; }
.comic-model-name { color: #000000; font-size: 1.22em; font-weight: 900; }
.model-row { color: #000000; background: #ffffff; border-bottom: 4px solid #000000; padding: 10px; }
.model-row:hover { color: #000000; background: #00bfff; border-color: #000000; }
.comic-warning { color: #000000; background: #ffdd00; }
.comic-app row, .comic-app entry {
    color: #000000;
    background: #ffffff;
    border: 4px solid #000000;
    box-shadow: none;
}
.comic-app entry:focus { border-color: #ff69b4; box-shadow: 4px 4px 0 #ff69b4; }
.chart-axis { color: #000000; }
.comic-expander {
    color: #000000;
    background: #ffffff;
    border: 4px solid #000000;
    border-radius: 2px;
    box-shadow: 4px 4px 0 #000000;
    padding: 14px;
    font-size: 1.15em;
    font-weight: 900;
}
.comic-expander:hover { background: #ff69b4; }
.summary-detail {
    color: #000000; background: #ffffff; border: 4px solid #000000;
    box-shadow: 4px 4px 0 #000000; padding: 12px;
}
.model-provider {
    color: #000000; background: #ffdd00; border: 3px solid #000000;
    font-size: 1em; font-weight: 900; padding: 5px 9px;
}
.summary-detail .comic-model-name, .summary-detail .comic-model-name label {
    font-size: 1.48em; font-weight: 900;
}
.comic-model-name {
    color: #25123f; background: #8fe7ff; border: 3px solid #4c2782;
    border-radius: 3px; padding: 5px 9px;
}
.day-detail .comic-model-name {
    color: #25123f; border-color: #4c2782;
    border-radius: 0;
}
.day-detail .model-provider { border-radius: 0; }
.day-detail .provider-openai { background: #00bfff; }
.day-detail .provider-opencode { background: #b8ff36; }
.day-detail .provider-codex { color: #ffffff; background: #246bfd; }
.day-detail .provider-deepseek { color: #ffffff; background: #246bfd; }
.day-detail .provider-anthropic { background: #ff9f43; }
.day-detail .provider-google { color: #ffffff; background: #00a06a; }
.day-detail .provider-other { background: #ffffff; }
.summary-detail .provider-openai { background: #00bfff; }
.summary-detail .provider-opencode { background: #b8ff36; }
.summary-detail .provider-codex { color: #ffffff; background: #246bfd; }
.summary-detail .provider-deepseek { color: #ffffff; background: #246bfd; }
.summary-detail .provider-anthropic { background: #ff9f43; }
.summary-detail .provider-google { color: #ffffff; background: #00a06a; }
.summary-detail .provider-other { background: #ffffff; }
.vendor-name.vendor-deepseek {
    color: #246bfd;
    border-left-color: #246bfd;
}
.model-family-openai.model-shade-0 { background: #c7fff4; }
.model-family-openai.model-shade-1 { background: #9af0df; }
.model-family-openai.model-shade-2 { background: #e2fff9; }
.model-family-opencode.model-shade-0 { background: #ffd4e9; }
.model-family-opencode.model-shade-1 { background: #ffb9da; }
.model-family-opencode.model-shade-2 { background: #ffe7f2; }
.model-family-codex.model-shade-0 { background: #fff1a8; }
.model-family-codex.model-shade-1 { background: #ffe878; }
.model-family-codex.model-shade-2 { background: #fff7cf; }
.model-family-deepseek.model-shade-0 { background: #e5d7ff; }
.model-family-deepseek.model-shade-1 { background: #cdb7f7; }
.model-family-deepseek.model-shade-2 { background: #f1eaff; }
.model-family-anthropic.model-shade-0 { background: #fff1a8; }
.model-family-anthropic.model-shade-1 { background: #ffe878; }
.model-family-anthropic.model-shade-2 { background: #fff7cf; }
.model-family-google.model-shade-0 { background: #d5f7dc; }
.model-family-google.model-shade-1 { background: #b7ebc2; }
.model-family-google.model-shade-2 { background: #eafbed; }
.model-color-0 { background: #8fe7ff; }
.model-color-1 { background: #ffd6ea; }
.model-color-2 { background: #eee4ff; }
.model-color-3 { background: #fff1a8; }
.token-card {
    border-color: #4c2782; box-shadow: 5px 5px 0 #a486ff;
    background: #fff8cc;
}
.card-live-header { background: #ff69b4; border: 2px solid #4c2782; padding: 4px 7px; }
.card-live-title { color: #25123f; font-size: .9em; font-weight: 900; letter-spacing: .12em; }
.card-live-dot { color: #12a84f; font-size: 1.05em; font-weight: 900; }
.card-live-text { color: #25123f; font-size: .7em; font-weight: 900; }
.compact-band {
    min-height: 34px; padding: 2px 5px; border-left: 4px solid #a486ff;
    background: alpha(#ffffff, .72);
}
.compact-band.band-green, .compact-band.band-cyan { border-left-color: #12a84f; }
.compact-band.band-blue, .compact-band.band-purple { border-left-color: #7c35d8; }
.compact-band.band-red, .compact-band.band-pink { border-left-color: #ff1744; }
.compact-band-title { color: #4c2782; font-size: .78em; font-weight: 900; letter-spacing: .08em; }
.compact-band-value { color: #16121d; font-size: .92em; font-weight: 900; }
.compact-band .token-number, .compact-band .token-number label { font-size: 1.05em; }
.token-low { color: #12a84f; }
.token-mid { color: #7c35d8; }
.token-high { color: #ff1744; }
.token-rank-0 { color: #159a68; }
.token-rank-1 { color: #7c35d8; }
.token-rank-2 { color: #246bfd; }
.token-rank-3 { color: #e87918; }
.token-rank-4 { color: #d83b91; }
.token-rank-5 { color: #008fa8; }
.card-footer { border-top: 2px solid #a486ff; padding-top: 4px; }
.card-footer .mini-action {
    color: #4c2782; background: #ffffff; border: 2px solid #4c2782;
    border-radius: 10px; box-shadow: 2px 2px 0 #ff69b4;
    min-width: 22px; min-height: 22px; padding: 1px;
}
.card-footer .mini-action:hover { background: #ffdd00; box-shadow: 2px 2px 0 #00bfff; }
.card-footer .mini-action:checked { color: #ffffff; background: #7c35d8; }

/* Desktop card: pop-art print surface with segmented Dot Cards. */
.token-card {
    color: #000000;
    background: #ffdd00;
    border: 4px solid #000000;
    border-radius: 2px;
    box-shadow: 6px 6px 0 #000000;
    padding: 12px;
}
.card-toolbar {
    min-height: 32px;
    padding: 0 0 8px 0;
    margin-bottom: 8px;
    background: transparent;
    border: none;
    border-bottom: 4px solid #000000;
    border-radius: 0;
    box-shadow: none;
}
.card-drag-hint { color: #000000; font-size: .72em; font-weight: 900; letter-spacing: .08em; }
.card-toolbar .mini-action {
    color: #000000;
    background: #ffffff;
    border: 4px solid #000000;
    border-radius: 2px;
    box-shadow: 4px 4px 0 #000000;
    min-width: 30px;
    min-height: 30px;
    padding: 0;
}
.card-toolbar .mini-action:hover { color: #000000; background: #00bfff; border-color: #000000; box-shadow: 6px 6px 0 #000000; }
.card-toolbar .mini-action:checked { color: #000000; background: #ff69b4; border-color: #000000; box-shadow: 4px 4px 0 #000000; }
.compact-band {
    min-height: 32px;
    padding: 5px 10px;
    border: 4px solid #000000;
    border-radius: 2px;
    background: #ffffff;
    box-shadow: 4px 4px 0 #000000;
    margin: 0;
}
.compact-band:hover, .compact-band:active, .compact-band:focus-within {
    background: #ffffff;
    border: 4px solid #000000;
    border-left-color: #e87918;
    box-shadow: 4px 4px 0 #000000;
    transform: none;
}
.metric-grip { color: #000000; font-size: 1em; }
.compact-band:hover .metric-grip { color: #000000; }
.compact-band-title {
    color: #000000;
    font-size: .76em;
    font-weight: 900;
    letter-spacing: .04em;
}
.compact-band-value { color: #000000; font-size: 1.18em; font-weight: 900; }
.compact-band .token-number, .compact-band .token-number label { font-size: 1.24em; }
.summary-row > .summary-box .token-number,
.summary-row > .summary-box .token-number label { font-size: 1.8em; }
.model-row .token-number, .model-row .token-number label { font-size: 1.4em; }
@keyframes tokencard-swap-up {
    0% { transform: translate(0px, 56px) scale(.99); }
    100% { transform: translate(0px, 0px) scale(1); }
}
@keyframes tokencard-swap-down {
    0% { transform: translate(0px, -56px) scale(.99); }
    100% { transform: translate(0px, 0px) scale(1); }
}
.sortable-metric {
    transition: transform 220ms cubic-bezier(.22, 1, .36, 1),
                box-shadow 220ms cubic-bezier(.22, 1, .36, 1),
                background-color 220ms ease-out;
}
.sortable-metric.metric-drag-selected,
.sortable-metric.metric-drag-selected:hover {
    opacity: 0;
    transition: none;
}
.floating-metric,
.floating-metric:hover {
    background: #ffffff;
    border-color: #e87918;
    border-left-color: #e87918;
    box-shadow: 8px 8px 0 #000000;
    transform: scale(1.012);
    transition: none;
}
.sortable-metric.row-moving {
    transform: translateY(-3px) scale(1.015);
    background-color: #fff8cc;
    box-shadow: 8px 8px 0 #000000;
}
.sortable-metric.swap-up { animation: tokencard-swap-up 320ms cubic-bezier(.22, 1, .36, 1); }
.sortable-metric.swap-down { animation: tokencard-swap-down 320ms cubic-bezier(.22, 1, .36, 1); }
/* Token digits: cyan, pale yellow, blue, purple, dark red from the right. */
.token-rank-0 { color: #008fa8; }
.token-rank-1 { color: #dfc200; }
.token-rank-2 { color: #246bfd; }
.token-rank-3 { color: #6a1fb0; }
.token-rank-4 { color: #b71c1c; }
.token-rank-5 { color: #7f0000; }
.money-suffix { color: #1f4fce; }
.money-integer,
.token-number .money-integer,
.money-integer.token-rank-0,
.money-integer.token-rank-1,
.money-integer.token-rank-2,
.money-integer.token-rank-3,
.money-integer.token-rank-4,
.money-integer.token-rank-5,
.money-integer.money-high { color: #246bfd; }
.money-unit { color: #dfc200; }
.money-fraction { color: #008fa8; }
.money-high { color: #d35400; }
.token-low { color: #0a7a39; }
.token-mid { color: #1f4fc4; }
.token-high { color: #b71c1c; }
.summary-row > .summary-box .summary-value {
    font-size: 1.95em;
    font-weight: 900;
    font-family: "Noto Sans CJK SC", "Inter", sans-serif;
    line-height: 1.2;
}
.compact-band-value {
    font-family: "Noto Sans CJK SC", "Inter", sans-serif;
    line-height: 1.2;
}
.comic-model-value { font-size: 1.6em; }
.comic-section, .summary-box, .vendor-card, .usage-table, .chart-panel,
.summary-detail, .comic-expander { border-radius: 8px; }
.comic-nav button, .comic-action, .street-window button { border-radius: 6px; }
.model-row { border-radius: 5px; }

/* Details window: pop-art print surface, thick ink, flat color blocks. */
.comic-app {
    background: #ffffff;
    color: #000000;
}
.comic-canvas {
    background: #ffdd00;
    color: #000000;
    padding: 24px;
}
.comic-topbar {
    background: #e5484d;
    border-bottom: 4px solid #000000;
    padding: 9px 14px;
}
.comic-nav button {
    color: #000000;
    background: #ffffff;
    border: 4px solid #000000;
    border-radius: 2px;
    box-shadow: 4px 4px 0 #000000;
    padding: 5px 9px;
    font-weight: 900;
    letter-spacing: .04em;
}
.comic-nav button:hover { color: #000000; background: #00bfff; box-shadow: 6px 6px 0 #000000; }
.comic-nav button.active { color: #000000; background: #ff69b4; border-bottom: 4px solid #000000; }
.comic-action {
    color: #000000;
    background: #ffffff;
    border: 4px solid #000000;
    border-radius: 2px;
    box-shadow: 4px 4px 0 #000000;
}
.comic-action:hover { color: #000000; background: #00bfff; box-shadow: 6px 6px 0 #000000; }
.comic-canvas { padding: 24px; }
.comic-section,
.summary-box,
.vendor-card,
.usage-table,
.chart-panel {
    background: #ffffff;
    border: 4px solid #000000;
    border-radius: 2px;
    box-shadow: 6px 6px 0 #000000;
    padding: 16px;
    margin: 2px 8px 8px 0;
}
.summary-row { margin: 2px 8px 8px 0; }
.summary-box { margin: 0 10px 0 0; padding: 14px 16px; }
.summary-box {
    transition: transform 150ms ease-out, box-shadow 150ms ease-out,
                background-color 150ms ease-out, border-color 150ms ease-out;
}
.summary-box.selected-card {
    transform: translateY(-4px) scale(1.02);
    background: #ffffff;
    box-shadow: 8px 8px 0 #000000;
}
.summary-box:hover, .summary-box:active, .summary-box:focus-within {
    background: #ffffff;
    border-color: #000000;
    box-shadow: 6px 6px 0 #000000;
    transform: none;
}
.summary-box.selected-card:hover,
.summary-box.selected-card:active,
.summary-box.selected-card:focus-within {
    background: #ffffff;
    border-color: #000000;
    box-shadow: 8px 8px 0 #000000;
    transform: translateY(-4px) scale(1.02);
}
.summary-row > .summary-box:last-child { margin-right: 0; }
.summary-row > .summary-box,
.summary-row > .summary-box:nth-child(2n),
.summary-row > .summary-box:nth-child(3n) {
    background: #ffffff;
    color: #000000;
}
.summary-row > .summary-box:hover,
.summary-row > .summary-box:active,
.summary-row > .summary-box:focus-within,
.summary-row > .summary-box.selected-card:hover,
.summary-row > .summary-box.selected-card:active,
.summary-row > .summary-box.selected-card:focus-within {
    background: #ffffff;
    border-color: #000000;
}
.comic-section-title {
    color: #000000;
    background: transparent;
    border: none;
    padding: 0;
    box-shadow: none;
    font-size: 1.12em;
    font-weight: 900;
    letter-spacing: .04em;
}
.comic-copy { color: #000000; font-size: .84em; font-weight: 700; }
.comic-warning {
    color: #000000;
    background: #ff69b4;
    border: 4px solid #000000;
    border-radius: 2px;
    box-shadow: 4px 4px 0 #000000;
    padding: 12px;
    font-weight: 900;
}
.model-row {
    background: #ffffff;
    border: 3px solid #000000;
    border-radius: 2px;
    padding: 8px 10px;
    margin: 3px 0;
}
.model-row:hover { background: #ffdd00; }
.comic-model-name { color: #000000; font-weight: 900; }
.model-dot { color: #000000; }
.comic-expander {
    background: #ffdd00;
    border: 4px solid #000000;
    border-radius: 2px;
    box-shadow: 4px 4px 0 #000000;
    padding: 4px 10px;
    margin: 2px 8px 8px 0;
}
.summary-detail {
    background: #ffdd00;
    border: 4px solid #000000;
    border-radius: 2px;
    padding: 10px 12px;
}
.day-detail {
    background: #ffffff;
    border: 4px solid #000000;
    border-radius: 2px;
    box-shadow: 4px 4px 0 #000000;
    padding: 10px 12px;
}
.comic-app row { background: #ffffff; color: #000000; border-radius: 2px; }
.comic-app .comic-model-name {
    color: #000000;
    border: 4px solid #000000;
    border-radius: 2px;
    font-weight: 900;
}
.comic-app .model-provider { border: 4px solid #000000; border-radius: 2px; }
/* Vendor/model color language: OpenAI & Codex green, their models cyan;
   Claude yellow, its models orange. */
.comic-app .provider-openai, .comic-app .provider-codex { background: #0b6e35; color: #ffffff; }
.comic-app .provider-deepseek { background: #246bfd; color: #ffffff; }
.comic-app .provider-anthropic { background: #ffdd00; color: #000000; }
.model-family-openai.model-shade-0, .model-family-codex.model-shade-0 { background: #b8f4ff; }
.model-family-openai.model-shade-1, .model-family-codex.model-shade-1 { background: #7fe7ff; }
.model-family-openai.model-shade-2, .model-family-codex.model-shade-2 { background: #e0fbff; }
/* Keep Sol and Auto Review in the cyan family, with deliberately separated
   light/dark values so their labels cannot collapse into the same color. */
.comic-app .comic-model-name.model-sol { background: #c9f7ff; }
.comic-app .comic-model-name.model-auto-review { background: #39c8ec; }
.model-family-anthropic.model-shade-0 { background: #ffd9a8; }
.model-family-anthropic.model-shade-1 { background: #ffbf73; }
.model-family-anthropic.model-shade-2 { background: #fff0d9; }

/* The colored provider/model labels remain; remove only their shared outer row. */
.comic-app .model-ranking-row {
    background: transparent;
    border: none;
    border-bottom: 2px solid #000000;
    border-radius: 0;
    box-shadow: none;
    min-height: 0;
    margin: 0;
    padding: 3px 2px 1px;
}
.comic-app .model-ranking-row:hover {
    background: #ffdd00;
    border-bottom-color: #000000;
}
.model-ranking-row .token-number,
.model-ranking-row .token-number label {
    font-size: 1.75em;
    font-style: italic;
    font-weight: 900;
}
.comic-app row.display-section,
.comic-app row.display-section:hover,
.comic-app row.display-section:active,
.comic-app row.display-section:focus {
    border: none;
    border-radius: 0;
    box-shadow: none;
    outline: none;
}
/* Preferences uses a native header bar rather than the custom red details bar. */
.comic-app headerbar {
    color: #000000;
    background: #e5484d;
    background-image: none;
    border-color: #000000;
    box-shadow: none;
}
.details-shell {
    background: #ffffff;
    border: 3px solid #000000;
    border-radius: 3px;
}

/* Scrollbars: visible pop-art slider, transparent trough. */
scrollbar {
    background: transparent;
    border: none;
    box-shadow: none;
}
scrollbar trough {
    background: transparent;
    border: none;
    box-shadow: none;
}
scrollbar slider {
    background: #ff69b4;
    background-image: none;
    border: 2px solid #000000;
    border-radius: 2px;
    box-shadow: none;
    outline: none;
}
scrollbar slider:hover { background: #ff69b4; }
scrollbar slider:active { background: #ff69b4; }
scrollbar.horizontal slider { min-height: 9px; min-width: 38px; }
scrollbar.vertical slider { min-width: 9px; min-height: 38px; }
scrollbar button { background: transparent; border: none; box-shadow: none; }
overshoot, undershoot { background: transparent; }
"""

def label(text, css=None, wrap=False):
    widget = Gtk.Label(label=text, xalign=0, wrap=wrap)
    if css:
        widget.add_css_class(css)
    return widget


def aligned_value_slot(widget, size_group):
    """A shared-width value column: the longest value grows right, shorter values align to its end."""
    slot = Gtk.CenterBox(halign=Gtk.Align.START, valign=Gtk.Align.CENTER)
    widget.set_halign(Gtk.Align.END)
    slot.set_end_widget(widget)
    size_group.add_widget(slot)
    return slot


def column(spacing=10, pad=0):
    return Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL, spacing=spacing,
        margin_top=pad, margin_bottom=pad, margin_start=pad, margin_end=pad,
    )


def clear(box):
    while child := box.get_first_child():
        box.remove(child)


def scroll(child):
    window = Gtk.ScrolledWindow(
        hscrollbar_policy=Gtk.PolicyType.NEVER,
        vscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
        vexpand=True,
    )
    window.set_child(child)
    return window


def icon_button(icon, tooltip, action):
    button = Gtk.Button(icon_name=icon)
    button.update_property([Gtk.AccessibleProperty.LABEL], [tooltip])
    button.connect("clicked", lambda _: action())
    return button


def card_icon_button(icon, tooltip, action, secondary=False):
    button = icon_button(icon, tooltip, action)
    button.add_css_class("card-action")
    if secondary:
        button.add_css_class("secondary")
    return button


def limits_from(settings, source):
    settings = settings.get(source, {}) if isinstance(settings, dict) else {}
    if not isinstance(settings, dict):
        return None, None
    try:
        budget = Decimal(str(settings.get("usd", "")))
        if not budget.is_finite() or not 0 <= budget <= 1_000_000_000:
            budget = None
    except InvalidOperation:
        budget = None
    try:
        quota = int(str(settings.get("tokens", "")))
        if not 0 <= quota <= 10**15:
            quota = None
    except ValueError:
        quota = None
    return budget, quota


def measure(stats, budget, quota):
    def currencies(values):
        return " · ".join(money(value, currency) for currency, value in sorted(values.items())) if values else "—"

    cost = stats.costs.get("USD") if stats.costs is not None else None
    money_left = remaining(budget, cost)
    tokens_left = remaining(quota, stats.tokens)
    return {
        "tokens": number(stats.tokens) if stats.tokens is not None else "—",
        "costs": currencies(stats.costs),
        "budget": money(money_left, "USD") if money_left is not None else "—",
        "quota": number(tokens_left) if tokens_left is not None else "—",
        "balance": currencies(stats.balances),
    }


def chart_levels(stats, budget, quota):
    usd = stats.costs.get("USD") if stats.costs else None

    def level(value, maximum, unit):
        if value is None:
            return None, "暂无数据"
        if maximum is not None:
            ratio = min(1, max(0, value / maximum)) if maximum else (1 if value > 0 else 0)
            return float(ratio), "相对于自设预算"
        ceiling = 1_000_000_000 if unit == "Token" else 1000
        return min(1, log10(1 + max(0, float(value))) / log10(1 + ceiling)), f"对数刻度 · 上限 {number(ceiling)} {unit}"

    currency, balance = next(iter(sorted((stats.balances or {}).items())), ("", None))
    return {
        "tokens": level(stats.tokens, quota, "Token"),
        "costs": level(usd, budget, "USD"),
        "budget": level(remaining(budget, usd), budget, "USD"),
        "quota": level(remaining(quota, stats.tokens), quota, "Token"),
        "balance": level(balance, None, currency),
    }


class TokenCard(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)
        self.settings = load_settings()
        metrics = self.settings.get("metrics")
        if isinstance(metrics, list) and "balance" in metrics:
            metrics[metrics.index("balance")] = "deepseek_balance"
        if (
            isinstance(metrics, list)
            and "today" not in metrics
            and not self.settings.get("today_metric_added")
        ):
            metrics.insert(0, "today")
            self.settings["today_metric_added"] = True
            try:
                save_settings(self.settings)
            except OSError:
                pass
        self.source = self.settings.get("source")
        if not isinstance(self.source, str) or self.source not in SOURCES:
            self.source = "opencode"
        self.card = self.details = self.preferences = None
        self.data = {}
        self.status = {}
        self.pending = set()
        self.chart_tabs = {}
        self.expanded_days = set()
        self.dashboard_tab = "token"
        self.token_view = "daily"
        self.dashboard_buttons = {}
        self.pinned = bool(self.settings.get("pinned", False))
        self.selected_day = None
        self.selected_cache_day = None
        self.cache_source = None
        self.pending_swap = None
        self.daily_scroll_position = None

    def card_x11_position(self):
        """Return the card's root-window coordinates when running through XWayland."""
        surface = self.card.get_surface() if self.card else None
        if not isinstance(surface, GdkX11.X11Surface):
            return None
        x11 = ctypes.CDLL("libX11.so.6")
        x11.XOpenDisplay.restype = ctypes.c_void_p
        display = x11.XOpenDisplay(None)
        if not display:
            return None
        try:
            window = GdkX11.X11Surface.get_xid(surface)
            x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            x11.XDefaultRootWindow.restype = ctypes.c_ulong
            x11.XTranslateCoordinates.argtypes = [
                ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong,
                ctypes.c_int, ctypes.c_int,
                ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_ulong),
            ]
            root_x, root_y, child = ctypes.c_int(), ctypes.c_int(), ctypes.c_ulong()
            ok = x11.XTranslateCoordinates(
                display, window, x11.XDefaultRootWindow(display), 0, 0,
                ctypes.byref(root_x), ctypes.byref(root_y), ctypes.byref(child),
            )
            return (root_x.value, root_y.value) if ok else None
        finally:
            x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
            x11.XCloseDisplay(display)

    def restore_card_position(self):
        position = self.settings.get("card_position")
        surface = self.card.get_surface() if self.card else None
        if not self.pinned or not isinstance(surface, GdkX11.X11Surface):
            return GLib.SOURCE_REMOVE
        if not (
            isinstance(position, dict)
            and isinstance(position.get("x"), int)
            and isinstance(position.get("y"), int)
        ):
            return GLib.SOURCE_REMOVE
        x11 = ctypes.CDLL("libX11.so.6")
        x11.XOpenDisplay.restype = ctypes.c_void_p
        display = x11.XOpenDisplay(None)
        if display:
            try:
                x11.XMoveWindow(
                    display, GdkX11.X11Surface.get_xid(surface),
                    position["x"], position["y"],
                )
                x11.XFlush(display)
            finally:
                x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
                x11.XCloseDisplay(display)
        return GLib.SOURCE_REMOVE

    def do_activate(self):
        if self.card is not None:
            (self.details or self.card).present()
            return
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
        provider = Gtk.CssProvider()
        provider.load_from_data(STYLE)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        if not self.data:
            self.data = self.load_card_cache()
        self.card = Gtk.ApplicationWindow(
            application=self, title="TokenCard", default_width=420, default_height=470,
            decorated=False, resizable=True,
        )
        self.card.add_css_class("equalizer-window")
        self.card.connect("close-request", self.close_card)
        wrapper = column(10)
        wrapper.add_css_class("token-card")
        self.card.set_child(wrapper)
        actions = Gtk.Box(spacing=7)
        actions.add_css_class("card-toolbar")
        actions.append(Gtk.Box(hexpand=True))
        expand = icon_button("view-fullscreen-symbolic", "打开详细统计", self.show_details)
        self.pin_button = Gtk.ToggleButton(icon_name="view-pin-symbolic", active=self.pinned)
        self.pin_button.update_property([Gtk.AccessibleProperty.LABEL], ["固定卡片位置"])
        self.pin_button.connect("toggled", self.toggle_card_pin)
        close = icon_button("window-close-symbolic", "关闭卡片", self.card.close)
        for button in (expand, self.pin_button, close):
            button.add_css_class("mini-action")
            actions.append(button)
        wrapper.append(actions)
        self.widget_body = column(0)
        self.card_box = column(8)
        self.card_box.set_homogeneous(True)
        self.card_box.set_vexpand(True)
        self.card_overlay = Gtk.Overlay()
        self.card_overlay.set_child(self.card_box)
        self.card_drag_layer = Gtk.Fixed(hexpand=True, vexpand=True, can_target=False)
        self.card_overlay.add_overlay(self.card_drag_layer)
        self.widget_body.append(self.card_overlay)
        self.widget_body.set_vexpand(True)
        wrapper.append(self.widget_body)
        self.install_gestures(wrapper, actions)
        self.card.present()
        GLib.idle_add(self.restore_card_position)
        self.refresh()
        self.timer = GLib.timeout_add_seconds(180, self.refresh)
        self.clock = GLib.timeout_add_seconds(60, self.tick)

    def window(self, title, width, height):
        win = Adw.ApplicationWindow(application=self, title=title, default_width=width, default_height=height)
        box = column(0)
        toolbar = Adw.HeaderBar()
        box.append(toolbar)
        win.set_content(box)
        return win, toolbar, box

    def close_card(self, *_):
        if self.pinned:
            position = self.card_x11_position()
            if position is not None:
                self.settings["card_position"] = {"x": position[0], "y": position[1]}
                self.persist()
        GLib.source_remove(self.timer)
        GLib.source_remove(self.clock)
        self.quit()
        return True

    def tick(self):
        self.render_card()
        return GLib.SOURCE_CONTINUE

    def install_gestures(self, wrapper, move_area):
        open_card = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
        def activate_card(_gesture, count, _x, _y):
            if count == 2:
                self.show_details()
            elif count == 1:
                self.refresh()
        open_card.connect("released", activate_card)
        self.widget_body.add_controller(open_card)
        right = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        right.connect("released", lambda *_: self.card.close())
        wrapper.add_controller(right)

        drag = Gtk.GestureDrag(
            button=Gdk.BUTTON_PRIMARY,
            propagation_phase=Gtk.PropagationPhase.CAPTURE,
        )
        moving = {"started": False}

        def move(gesture, dx, dy):
            if self.pinned or moving["started"] or abs(dx) + abs(dy) < 9:
                return
            device = gesture.get_current_event_device()
            event = gesture.get_last_event(gesture.get_last_updated_sequence())
            if device and event:
                ok, x, y = event.get_position()
                if ok:
                    moving["started"] = True
                    gesture.set_state(Gtk.EventSequenceState.CLAIMED)
                    self.card.get_surface().begin_move(device, Gdk.BUTTON_PRIMARY, x, y, event.get_time())
        drag.connect("drag-update", move)
        drag.connect("drag-end", lambda *_args: moving.update(started=False))
        move_area.add_controller(drag)

        def edge_at(x, y):
            width, height, margin = wrapper.get_width(), wrapper.get_height(), 10
            left, right = x <= margin, x >= width - margin
            top, bottom = y <= margin, y >= height - margin
            if top and left:
                return Gdk.SurfaceEdge.NORTH_WEST
            if top and right:
                return Gdk.SurfaceEdge.NORTH_EAST
            if bottom and left:
                return Gdk.SurfaceEdge.SOUTH_WEST
            if bottom and right:
                return Gdk.SurfaceEdge.SOUTH_EAST
            if top:
                return Gdk.SurfaceEdge.NORTH
            if bottom:
                return Gdk.SurfaceEdge.SOUTH
            if left:
                return Gdk.SurfaceEdge.WEST
            if right:
                return Gdk.SurfaceEdge.EAST
            return None

        cursors = {
            Gdk.SurfaceEdge.NORTH: "n-resize", Gdk.SurfaceEdge.SOUTH: "s-resize",
            Gdk.SurfaceEdge.WEST: "w-resize", Gdk.SurfaceEdge.EAST: "e-resize",
            Gdk.SurfaceEdge.NORTH_WEST: "nw-resize", Gdk.SurfaceEdge.NORTH_EAST: "ne-resize",
            Gdk.SurfaceEdge.SOUTH_WEST: "sw-resize", Gdk.SurfaceEdge.SOUTH_EAST: "se-resize",
        }
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _motion, x, y: wrapper.set_cursor_from_name(
            cursors.get(edge_at(x, y), "default")
        ))
        wrapper.add_controller(motion)

        resize = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        def begin_edge_resize(gesture, _count, x, y):
            edge = edge_at(x, y)
            event = gesture.get_current_event()
            device = gesture.get_current_event_device()
            if edge is not None and event and device:
                gesture.set_state(Gtk.EventSequenceState.CLAIMED)
                self.card.get_surface().begin_resize(
                    edge, device, Gdk.BUTTON_PRIMARY, x, y, event.get_time()
                )
        resize.connect("pressed", begin_edge_resize)
        wrapper.add_controller(resize)

    def install_window_gestures(self, window, surface, drag_area):
        drag = Gtk.GestureDrag(button=Gdk.BUTTON_PRIMARY, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        moving = {"started": False}
        def move(gesture, dx, dy):
            if moving["started"] or abs(dx) + abs(dy) < 9:
                return
            device = gesture.get_current_event_device()
            event = gesture.get_last_event(gesture.get_last_updated_sequence())
            if device and event:
                ok, x, y = event.get_position()
                if ok:
                    moving["started"] = True
                    gesture.set_state(Gtk.EventSequenceState.CLAIMED)
                    window.get_surface().begin_move(device, Gdk.BUTTON_PRIMARY, x, y, event.get_time())
        drag.connect("drag-update", move)
        drag.connect("drag-end", lambda *_args: moving.update(started=False))
        drag_area.add_controller(drag)

        double = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
        def toggle_maximize(_gesture, count, _x, _y):
            if count == 2:
                if window.is_maximized():
                    window.unmaximize()
                else:
                    window.maximize()
        double.connect("released", toggle_maximize)
        drag_area.add_controller(double)

        def edge_at(x, y):
            width, height, margin = window.get_width(), window.get_height(), 10
            left, right = x <= margin, x >= width - margin
            top, bottom = y <= margin, y >= height - margin
            if top and left:
                return Gdk.SurfaceEdge.NORTH_WEST
            if top and right:
                return Gdk.SurfaceEdge.NORTH_EAST
            if bottom and left:
                return Gdk.SurfaceEdge.SOUTH_WEST
            if bottom and right:
                return Gdk.SurfaceEdge.SOUTH_EAST
            if top:
                return Gdk.SurfaceEdge.NORTH
            if bottom:
                return Gdk.SurfaceEdge.SOUTH
            if left:
                return Gdk.SurfaceEdge.WEST
            if right:
                return Gdk.SurfaceEdge.EAST
            return None

        cursors = {
            Gdk.SurfaceEdge.NORTH: "n-resize", Gdk.SurfaceEdge.SOUTH: "s-resize",
            Gdk.SurfaceEdge.WEST: "w-resize", Gdk.SurfaceEdge.EAST: "e-resize",
            Gdk.SurfaceEdge.NORTH_WEST: "nw-resize", Gdk.SurfaceEdge.NORTH_EAST: "ne-resize",
            Gdk.SurfaceEdge.SOUTH_WEST: "sw-resize", Gdk.SurfaceEdge.SOUTH_EAST: "se-resize",
        }
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _motion, x, y: surface.set_cursor_from_name(
            cursors.get(edge_at(x, y), "default")
        ))
        surface.add_controller(motion)

        resize = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        def begin_edge_resize(gesture, _count, x, y):
            edge = edge_at(x, y)
            event = gesture.get_current_event()
            device = gesture.get_current_event_device()
            if edge is not None and event and device:
                gesture.set_state(Gtk.EventSequenceState.CLAIMED)
                window.get_surface().begin_resize(edge, device, Gdk.BUTTON_PRIMARY, x, y, event.get_time())
        resize.connect("pressed", begin_edge_resize)
        surface.add_controller(resize)

    def select_source(self, dropdown, _):
        self.source = SOURCE_IDS[dropdown.get_selected()]
        self.settings["source"] = self.source
        self.persist()
        self.render_card()

    def persist(self):
        try:
            save_settings(self.settings)
        except OSError:
            self.alert("无法保存设置", "请检查配置目录的写入权限。")

    def load_card_cache(self):
        try:
            raw = json.loads(CARD_CACHE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        loaded = {}
        for source, item in raw.items():
            if not isinstance(item, dict):
                continue
            try:
                loaded[source] = Stats(
                    tokens=item.get("tokens"),
                    costs={key: Decimal(value) for key, value in (item.get("costs") or {}).items()},
                    balances={key: Decimal(value) for key, value in (item.get("balances") or {}).items()},
                    daily={key: value for key, value in (item.get("daily") or {}).items()},
                    models={key: int(value) for key, value in (item.get("models") or {}).items()},
                    daily_models={
                        day: {key: int(value) for key, value in values.items()}
                        for day, values in (item.get("daily_models") or {}).items()
                    },
                    daily_costs={
                        day: {key: Decimal(value) for key, value in values.items()}
                        for day, values in (item.get("daily_costs") or {}).items()
                    },
                    model_costs={
                        model: {key: Decimal(value) for key, value in values.items()}
                        for model, values in (item.get("model_costs") or {}).items()
                    },
                    limits=item.get("limits") or {},
                    providers={
                        name: {
                            "tokens": int(value.get("tokens", 0)),
                            "cost": Decimal(str(value.get("cost", "0"))),
                            "requests": int(value.get("requests", 0)),
                            "input_tokens": int(value.get("input_tokens", 0)),
                            "output_tokens": int(value.get("output_tokens", 0)),
                        }
                        for name, value in (item.get("providers") or {}).items()
                    },
                    plan_type=item.get("plan_type"),
                    plan_since=item.get("plan_since"),
                )
            except (ValueError, TypeError, ArithmeticError):
                continue
        return loaded

    def save_card_cache(self):
        payload = {}
        for source, stats in self.data.items():
            if not stats:
                continue
            payload[source] = {
                "tokens": stats.tokens,
                "costs": {key: str(value) for key, value in (stats.costs or {}).items()},
                "balances": {key: str(value) for key, value in (stats.balances or {}).items()},
                "daily": {key: value for key, value in stats.daily.items() if value is not None},
                "models": stats.models,
                "daily_models": stats.daily_models,
                "daily_costs": {
                    day: {key: str(value) for key, value in values.items()}
                    for day, values in stats.daily_costs.items()
                },
                "model_costs": {
                    model: {key: str(value) for key, value in values.items()}
                    for model, values in stats.model_costs.items()
                },
                "limits": stats.limits,
                "providers": {
                    name: {
                        "tokens": value.get("tokens", 0),
                        "cost": str(value.get("cost", "0")),
                        "requests": value.get("requests", 0),
                        "input_tokens": value.get("input_tokens", 0),
                        "output_tokens": value.get("output_tokens", 0),
                    }
                    for name, value in stats.providers.items()
                },
                "plan_type": stats.plan_type,
                "plan_since": stats.plan_since,
            }
        try:
            atomic_write(CARD_CACHE, json.dumps(payload, ensure_ascii=False))
        except OSError:
            pass

    def set_pinned(self, pinned):
        self.pinned = bool(pinned)
        self.settings["pinned"] = self.pinned
        self.persist()
        if getattr(self, "pin_button", None) and self.pin_button.get_active() != self.pinned:
            self.pin_button.handler_block_by_func(self.toggle_card_pin)
            self.pin_button.set_active(self.pinned)
            self.pin_button.handler_unblock_by_func(self.toggle_card_pin)

    def toggle_pin_switch(self, switch, _property):
        self.set_pinned(switch.get_active())

    def toggle_card_pin(self, button):
        self.set_pinned(button.get_active())

    def alert(self, title, message):
        dialog = Adw.AlertDialog(heading=title, body=message)
        dialog.add_response("ok", "确定")
        dialog.present(self.preferences or self.details or self.card)

    def refresh(self):
        for source, (_, _, _, adapter) in SOURCES.items():
            if source in self.pending:
                continue
            self.pending.add(source)
            proxy_url = self.settings.get("litellm_url") if source in ("deepseek", "litellm") else None
            Thread(target=self.fetch, args=(source, adapter, proxy_url), daemon=True).start()
        self.render_card()
        self.render_details()
        return GLib.SOURCE_CONTINUE

    def fetch(self, source, adapter, proxy_url=None):
        try:
            data = adapter(proxy_url) if source in ("deepseek", "litellm") else adapter()
            status = datetime.now().strftime("更新于 %H:%M:%S")
        except SourceError as error:
            data, status = None, str(error)
        except (ValueError, KeyError, TypeError, OSError, ArithmeticError):
            data, status = None, "无法识别统计数据。"
        GLib.idle_add(self.on_result, source, data, status)

    def on_result(self, source, data, status):
        self.pending.discard(source)
        previous = self.data.get(source)
        if data is None and previous is not None:
            status = f"刷新失败，继续显示上次数据 · {status}"
        elif data is not None:
            data = retain_missing_stats(previous, data)
            if previous is not None and data.messages:
                status = f"部分更新，失败项沿用上次数据 · {status}"
            self.data[source] = data
        self.status[source] = status
        # Batch the first paint until every source has returned. Rendering after
        # each source made the card visibly fill in one metric at a time.
        if not self.pending:
            self.save_card_cache()
            self.render_card()
            self.render_details()
        return GLib.SOURCE_REMOVE

    def status_for(self, source):
        if source in self.pending:
            return "正在刷新…"
        return self.status.get(source, "等待刷新")

    def display_metrics(self):
        configured = self.settings.get("metrics", DEFAULT_METRICS)
        if not isinstance(configured, list):
            configured = DEFAULT_METRICS
        # Preserve the saved order; append only previously unknown configured keys.
        return [m for m in configured if m in METRICS]

    def move_metric(self, key, offset):
        metrics = self.display_metrics()
        if key not in metrics or not offset:
            return
        old_index = metrics.index(key)
        new_index = max(0, min(len(metrics) - 1, old_index + offset))
        if new_index == old_index:
            return
        metrics.insert(new_index, metrics.pop(old_index))
        self.settings["metrics"] = metrics
        self.pending_swap = (old_index, new_index)
        self.persist()
        self.render_card()

    def animate_reorder(self, key, steps):
        if not steps:
            return GLib.SOURCE_REMOVE
        # Rebuild once at the final position. Rebuilding once per crossed row
        # made long drags visibly stop and start between every intermediate slot.
        self.move_metric(key, steps)
        return GLib.SOURCE_REMOVE

    def values(self, source):
        stats = self.data.get(source) or Stats()
        values = measure(stats, *limits_from(self.settings.get("limits"), source))
        if source == "chatgpt":
            for key, window_key in (("5h", "primary"), ("week", "secondary")):
                window = stats.limits.get(window_key)
                if window:
                    values[f"plan_{key}"] = f"剩 {100 - window['used']}% · 已用 {window['used']}%"
                    values[f"plan_{key}_reset"] = self.until(
                        window.get("resets_at"), "hours" if key == "5h" else "days",
                    )
                else:
                    values[f"plan_{key}"] = values[f"plan_{key}_reset"] = "—"
        return values

    @staticmethod
    def until(timestamp, compact=None):
        if not timestamp:
            return "—"
        seconds = int(timestamp - datetime.now().timestamp())
        if compact == "hours" and seconds <= 0:
            return "0h00min"
        if compact == "days" and seconds <= 0:
            return "0d0h"
        if seconds <= 0:
            return "已重置"
        days, seconds = divmod(seconds, 86400)
        hours, seconds = divmod(seconds, 3600)
        minutes = seconds // 60
        if compact == "hours":
            return f"{days * 24 + hours}h{minutes:02d}min"
        if compact == "days":
            return f"{days}d{hours}h"
        return (f"{days}天 {hours}小时" if days else f"{hours}小时 {minutes}分") + "后"

    @staticmethod
    def eligible_metrics(source):
        if source == "chatgpt":
            return {"today", "plan_5h", "plan_5h_reset", "plan_week", "plan_week_reset"}
        if source == "deepseek":
            return {"today", "balance"}
        return {"today", "tokens", "costs", "budget", "quota"}

    def today_tokens(self):
        today = datetime.now().date().isoformat()
        values = []
        for name in ("chatgpt", "openai", "deepseek"):
            stats = self.data.get(name)
            if stats and stats.daily.get(today) is not None:
                values.append(stats.daily[today])
        if values:
            return sum(values)
        opencode = self.data.get("opencode")
        if opencode and opencode.daily.get(today) is not None:
            return opencode.daily[today]
        return None

    @staticmethod
    def token_level(raw):
        color = token_tier(raw)
        ceilings = [10**6, 10**7, 10**8, 10**9, 10**10, 10**11]
        ceiling = next((n for n in ceilings if raw < n), ceilings[-1])
        return min(1, raw / ceiling), color

    def metric_band(self, key, value, source):
        stats = self.data.get(source) or Stats()
        ratio, color, hint = 0, "green", CARD_METRICS[key]
        if key.startswith("plan_"):
            window_key = "primary" if "5h" in key else "secondary"
            window = stats.limits.get(window_key) or {}
            if key.endswith("_reset"):
                fallback = 7 * 86400 if key.startswith("plan_week") else 5 * 3600
                duration = (window.get("duration_minutes") or 0) * 60 or fallback
                left = max(0, (window.get("resets_at") or 0) - datetime.now().timestamp())
                ratio, color = min(1, left / duration), "pink"
                hint = "The band shortens toward reset, then fills again."
            else:
                ratio = (100 - window.get("used", 100)) / 100
                color = "green" if ratio >= .55 else "blue" if ratio >= .20 else "red"
                hint = "Green is comfortable, blue needs attention, red is nearly depleted."
        elif key == "today":
            raw = self.today_tokens() or 0
            ratio, color = self.token_level(raw)
            hint = "Tokens used today across the connected sources."
        elif key == "tokens":
            if source == "combined":
                raw = sum(item.tokens for name, item in self.data.items()
                          if name in ("chatgpt", "openai", "deepseek") and item and item.tokens is not None)
            else:
                raw = stats.tokens or 0
            ratio, color = self.token_level(raw)
            hint = "Color tiers scale from 1 million to 100 billion tokens."
        elif key == "quota":
            _budget, quota = limits_from(self.settings.get("limits"), source)
            left = remaining(quota, stats.tokens)
            ratio = float(left / quota) if quota and left is not None else 0
            color = "green" if ratio >= .55 else "blue" if ratio >= .20 else "red"
        else:
            level_key = "balance" if key in ("openai_balance", "deepseek_balance") else key
            level = chart_levels(stats, *limits_from(self.settings.get("limits"), source)).get(level_key)
            ratio = level[0] or 0 if level else 0
            color = "cyan"
        row = horizontal_band(
            CARD_METRICS[key], value, ratio, color, hint,
            show_value=value != "—",
            show_bar=True,
        )
        row.add_css_class("sortable-metric")
        row.metric_key = key
        row.set_tooltip_text(f"{hint}\n按住并上下拖动可调整顺序")
        drag = Gtk.GestureDrag(button=Gdk.BUTTON_PRIMARY)
        moving = {
            "start": None, "target": None, "height": 1, "rows": [],
            "floating": None, "provider": None, "classes": [],
            "x": 0, "y": 0,
        }

        def children():
            result = []
            child = self.card_box.get_first_child()
            while child:
                result.append(child)
                child = child.get_next_sibling()
            return result

        def preview_target(target, animate=True):
            provider = moving["provider"]
            if not provider:
                return
            start = moving["start"]
            height = moving["height"]
            duration = "180ms" if animate else "0ms"
            rules = []
            for index, css_class in enumerate(moving["classes"]):
                offset = 0
                if start < index <= target:
                    offset = -height
                elif target <= index < start:
                    offset = height
                rules.append(
                    f".{css_class} {{ transform: translateY({offset}px); "
                    f"transition: transform {duration} cubic-bezier(.22, 1, .36, 1); }}"
                )
            provider.load_from_data("\n".join(rules))

        def begin_moving(_gesture, _x, _y):
            current_rows = children()
            if row in current_rows:
                moving["start"] = current_rows.index(row)
                moving["target"] = moving["start"]
                moving["rows"] = current_rows
                moving["height"] = max(1, row.get_height() + self.card_box.get_spacing())

                provider = Gtk.CssProvider()
                classes = []
                drag_id = f"drag-peer-{id(row)}"
                for index, item in enumerate(current_rows):
                    css_class = f"{drag_id}-{index}"
                    item.add_css_class(css_class)
                    classes.append(css_class)
                Gtk.StyleContext.add_provider_for_display(
                    Gdk.Display.get_default(), provider,
                    Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1,
                )
                moving["provider"] = provider
                moving["classes"] = classes

                allocation = row.get_allocation()
                moving["x"], moving["y"] = allocation.x, allocation.y
                floating = horizontal_band(
                    CARD_METRICS[key], value, ratio, color, hint,
                    show_value=value != "—", show_bar=True,
                )
                floating.add_css_class("floating-metric")
                floating.set_size_request(row.get_width(), row.get_height())
                self.card_drag_layer.put(floating, allocation.x, allocation.y)
                moving["floating"] = floating
                row.add_css_class("metric-drag-selected")
                preview_target(moving["start"], animate=False)

        def start_moving(_gesture, _dx, dy):
            if moving["start"] is None:
                return
            floating = moving["floating"]
            if floating:
                self.card_drag_layer.move(
                    floating, moving["x"], moving["y"] + dy,
                )
            height = moving["height"]
            target = moving["target"]
            margin = min(12, height * .14)
            last = len(moving["rows"]) - 1
            # Hysteresis keeps a pointer hovering near a row boundary from
            # repeatedly swapping the preview up and down every frame.
            while target < last and dy > (target - moving["start"] + .5) * height + margin:
                target += 1
            while target > 0 and dy < (target - moving["start"] - .5) * height - margin:
                target -= 1
            if target != moving["target"]:
                moving["target"] = target
                preview_target(target)

        def finish_moving(_gesture, _dx, dy):
            if moving["start"] is None:
                return
            target = moving["target"]
            original_rows = moving["rows"]
            preview_target(moving["start"], animate=False)
            without_row = [item for item in original_rows if item is not row]
            sibling = without_row[target - 1] if target > 0 else None
            self.card_box.reorder_child_after(row, sibling)
            row.remove_css_class("metric-drag-selected")
            floating = moving["floating"]
            if floating:
                self.card_drag_layer.remove(floating)
            provider = moving["provider"]
            if provider:
                Gtk.StyleContext.remove_provider_for_display(
                    Gdk.Display.get_default(), provider,
                )
            for item, css_class in zip(original_rows, moving["classes"]):
                item.remove_css_class(css_class)
            ordered = [getattr(child, "metric_key", None) for child in children()]
            ordered = [item for item in ordered if item in METRICS]
            if ordered and ordered != self.display_metrics():
                self.settings["metrics"] = ordered
                self.persist()
            moving.update(
                start=None, target=None, height=1, rows=[], floating=None,
                provider=None, classes=[], x=0, y=0,
            )
        drag.connect("drag-begin", begin_moving)
        drag.connect("drag-update", start_moving)
        drag.connect("drag-end", finish_moving)
        row.add_controller(drag)
        row.set_cursor_from_name("grab")
        return row

    def render_card(self):
        clear(self.card_box)
        keys = self.display_metrics()
        pending = self.pending_swap
        self.pending_swap = None
        if keys:
            for index, key in enumerate(keys):
                value, source = self.card_value(key)
                row = self.metric_band(key, value, source)
                if pending:
                    old_index, new_index = pending
                    if index == new_index:
                        row.add_css_class("swap-down" if new_index > old_index else "swap-up")
                    elif min(old_index, new_index) <= index <= max(old_index, new_index):
                        row.add_css_class("swap-up" if new_index > old_index else "swap-down")
                self.card_box.append(row)
        else:
            text = label("Choose the information to show in Settings.", "empty-card", wrap=True)
            text.set_size_request(-1, 82)
            self.card_box.append(text)

    def card_value(self, key):
        if key == "today":
            total = self.today_tokens()
            return number(total) if total is not None else "—", "combined"
        if key.startswith("plan_"):
            if not key.endswith("_reset"):
                window_key = "primary" if "5h" in key else "secondary"
                window = (self.data.get("chatgpt") or Stats()).limits.get(window_key)
                if window:
                    used = window["used"]
                    return f"{100 - used}% left", "chatgpt"
            return self.values("chatgpt").get(key, "—"), "chatgpt"
        if key == "tokens":
            values = [stats.tokens for source, stats in self.data.items()
                      if source in ("chatgpt", "openai", "deepseek") and stats and stats.tokens is not None]
            total = sum(values) if values else None
            return number(total) if total is not None else "—", "combined"
        if key == "costs":
            costs = {}
            for source in ("openai",):
                for currency, value in ((self.data.get(source) or Stats()).costs or {}).items():
                    costs[currency] = costs.get(currency, Decimal(0)) + value
            deepseek_costs = (self.data.get("deepseek") or Stats()).costs or {}
            if deepseek_costs:
                for currency, value in deepseek_costs.items():
                    costs[currency] = costs.get(currency, Decimal(0)) + value
            else:
                deepseek_usage = self.local_provider_usage("deepseek")
                if deepseek_usage:
                    costs["USD"] = costs.get("USD", Decimal(0)) + deepseek_usage["cost"]
            return (" · ".join(money(value, currency) for currency, value in sorted(costs.items())) or "—"), "combined"
        if key in ("balance", "deepseek_balance"):
            return self.values("deepseek").get("balance", "—"), "deepseek"
        if key == "openai_balance":
            return self.values("openai").get("balance", "—"), "openai"
        # Local budgets remain tied to OpenCode; exact source values stay in details.
        return self.values("opencode").get(key, "—"), "opencode"

    def show_details(self):
        if self.details:
            self.details.present()
            return
        self.daily_scroll_position = None
        self.details = Gtk.ApplicationWindow(
            application=self, title="TokenCard", default_width=1080, default_height=720,
            decorated=False, resizable=True,
        )
        self.details.add_css_class("comic-app")
        self.details.set_resizable(True)
        self.details.set_size_request(1, 1)
        root = column(0)
        root.add_css_class("details-shell")
        self.details.set_child(root)
        top = Gtk.Box(spacing=8)
        top.add_css_class("comic-topbar")
        nav = Gtk.Box(spacing=2, hexpand=True)
        nav.add_css_class("comic-nav")
        for key, title in (("token", "TOKEN"), ("litellm", "LITELLM"), ("openai", "OPENAI"), ("deepseek", "DEEPSEEK")):
            button = Gtk.Button(label=title)
            button.connect("clicked", lambda _button, selected=key: self.select_dashboard(selected))
            nav.append(button)
            self.dashboard_buttons[key] = button
        top.append(nav)
        for icon, tip, action in (
            ("view-refresh-symbolic", "刷新", self.refresh),
            ("emblem-system-symbolic", "选择卡片展示项", self.show_preferences),
            ("window-close-symbolic", "返回卡片", self.details.close),
        ):
            button = icon_button(icon, tip, action)
            button.add_css_class("comic-action")
            top.append(button)
        root.append(top)
        self.detail_box = column(18)
        self.detail_box.add_css_class("comic-canvas")
        self.detail_scroll = scroll(self.detail_box)
        # Long provider/model or multi-currency strings must scroll inside the
        # details view instead of increasing the window's minimum width.
        # Only charts own horizontal scrolling. A second horizontal adjustment
        # here competes with the daily chart while its scrollbar is dragged.
        self.detail_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.detail_scroll.set_propagate_natural_width(False)
        root.append(self.detail_scroll)
        self.details.connect("close-request", self.close_details)
        self.install_window_gestures(self.details, root, top)
        self.select_dashboard(self.dashboard_tab)
        self.details.present()
        self.card.set_opacity(0)
        self.card.set_can_target(False)

    def select_dashboard(self, tab):
        self.dashboard_tab = tab
        for key, button in self.dashboard_buttons.items():
            (button.add_css_class if key == tab else button.remove_css_class)("active")
        self.render_details()

    def close_details(self, *_):
        self.details = None
        self.card.set_opacity(1)
        self.card.set_can_target(True)
        self.render_card()
        self.card.queue_draw()
        GLib.idle_add(self.render_card)
        return False

    def render_details(self):
        if not self.details:
            return
        clear(self.detail_box)
        if self.dashboard_tab == "token":
            self.render_token_summary()
            if self.token_view == "cumulative":
                self.render_token_model_view("累计 TOKEN", None, self.summary_cumulative)
            elif self.token_view == "today":
                self.render_token_model_view("今日 TOKEN", datetime.now().date().isoformat())
            else:
                self.render_daily_bands()
        elif self.dashboard_tab == "openai":
            self.render_openai_dashboard()
        elif self.dashboard_tab == "deepseek":
            self.render_provider_dashboard("deepseek")
        elif self.dashboard_tab == "litellm":
            self.render_litellm_dashboard()
        else:
            self.dashboard_tab = "token"
            self.token_view = "daily"
            self.render_token_summary()
            self.render_daily_bands()

    def daily_limit(self):
        try:
            value = int(str(self.settings.get("daily_limit", "")).strip())
        except (TypeError, ValueError):
            return None
        return value if 0 < value <= 10**15 else None

    def chatgpt_subscription(self, plan_type=None):
        try:
            value = Decimal(str(self.settings.get("chatgpt_subscription", "")).strip())
        except (InvalidOperation, ValueError):
            value = None
        if value is not None and value.is_finite() and 0 <= value <= 1_000_000:
            return value
        plan = str(plan_type or "").lower()
        prices = {
            "plus": Decimal("20"), "chatgpt_plus": Decimal("20"), "chatgptplus": Decimal("20"),
            "pro": Decimal("200"), "chatgpt_pro": Decimal("200"), "chatgptpro": Decimal("200"),
        }
        return prices.get(plan)

    def render_daily_bands(self):
        if self.pending & DAILY_SOURCES:
            box = self.comic_section("每日 TOKEN", "正在合并所有数据源的每日 Token 记录。")
            box.append(label("LOADING LATEST DAILY DATA…", "comic-warning", wrap=True))
            return
        daily = {}
        for source, stats in self.data.items():
            if source in ("opencode", "litellm"):
                continue
            if not stats:
                continue
            for day, value in stats.daily.items():
                if value is not None:
                    daily.setdefault(day, {})[SOURCES[source][0]] = value
        if not daily:
            box = self.comic_section("每日 TOKEN", "暂无每日 Token 数据。刷新或连接数据源后重试。")
            box.append(label("NO DAILY DATA // PRESS REFRESH", "comic-warning", wrap=True))
            return
        totals = {day: sum(rows.values()) for day, rows in daily.items()}
        ordered_totals = sorted(totals.items())
        limit = self.daily_limit()
        rule = f"自设上限 {number(limit)} Token" if limit else "默认 500M 上限"
        explanation = (
            f"{rule} · 七格：前 4 格 0–50M，后 3 格 50M–500M · "
            "颜色：<10M 青色，10–50M 蓝色，50–100M 橙色，100–500M 紫色，500M+ 红色"
        )
        chart = self.comic_section("每日 TOKEN", explanation)
        viewport = daily_bar_chart(ordered_totals, self.select_day, self.selected_day, ceiling=limit)
        self.daily_chart_scroll = viewport
        chart.append(viewport)
        self.daily_breakdown = daily
        self.day_detail_host = column(10)
        chart.append(self.day_detail_host)
        if self.selected_day in totals:
            self.render_day_details(self.selected_day, daily[self.selected_day], self.day_detail_host)

    def select_day(self, day):
        self.selected_day = None if self.selected_day == day else day
        if getattr(self, "daily_chart_scroll", None) and hasattr(self.daily_chart_scroll, "set_selected_day"):
            self.daily_chart_scroll.set_selected_day(self.selected_day)
        if getattr(self, "day_detail_host", None):
            clear(self.day_detail_host)
            if self.selected_day in getattr(self, "daily_breakdown", {}):
                self.render_day_details(
                    self.selected_day, self.daily_breakdown[self.selected_day], self.day_detail_host,
                )

    def render_day_details(self, day, providers, parent=None):
        records = self.model_records(day)
        box = column(9)
        box.add_css_class("comic-section")
        box.add_css_class("day-detail")
        (parent or self.detail_box).append(box)
        if not records:
            # Some sources expose a verified daily total but no model-level
            # breakdown.  The chart already has those provider totals, so show
            # them instead of leaving the selected day looking empty.
            for provider, value in sorted(providers.items(), key=lambda item: -item[1]):
                row = Gtk.Box(spacing=10)
                row.add_css_class("model-row")
                row.add_css_class("model-ranking-row")
                provider_label = label(provider, "model-provider")
                provider_label.add_css_class(self.provider_css(provider))
                row.append(provider_label)
                row.append(Gtk.Box(hexpand=True))
                row.append(colored_token_number(value))
                box.append(row)
            return
        for provider, model_name, value in records[:16]:
            row = Gtk.Box(spacing=10)
            row.add_css_class("model-row")
            row.add_css_class("model-ranking-row")
            provider_label = label(provider, "model-provider")
            provider_label.add_css_class(self.provider_css(provider))
            row.append(provider_label)
            model = self.model_label(model_name, provider)
            model.set_halign(Gtk.Align.START)
            row.append(model)
            row.append(Gtk.Box(hexpand=True))
            row.append(colored_token_number(value))
            box.append(row)

    @staticmethod
    def provider_css(provider):
        name = provider.lower()
        for marker, css in (
            ("openai", "provider-openai"), ("opencode", "provider-opencode"),
            ("codex", "provider-openai"), ("deepseek", "provider-deepseek"),
            ("anthropic", "provider-anthropic"), ("claude", "provider-anthropic"),
            ("google", "provider-google"),
        ):
            if marker in name:
                return css
        return "provider-other"

    @staticmethod
    def model_label(name, provider=None):
        widget = label(name, "comic-model-name")
        widget.set_ellipsize(Pango.EllipsizeMode.END)
        widget.set_wrap(False)
        widget.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        widget.set_max_width_chars(20)
        widget.set_tooltip_text(f"{name}\n点击展开查看全名")
        widget.set_cursor_from_name("pointer")
        state = {"expanded": False}

        def set_expanded(expanded):
            state["expanded"] = expanded
            widget.set_wrap(expanded)
            widget.set_ellipsize(
                Pango.EllipsizeMode.NONE if expanded else Pango.EllipsizeMode.END
            )
            # Expanding reveals the full name by wrapping inside the existing
            # column; it must never resize the provider row or details window.
            widget.set_max_width_chars(20)
            widget.set_tooltip_text(
                f"{name}\n点击{'收起' if expanded else '展开查看全名'}"
            )

        def toggle_name(*_args):
            set_expanded(not state["expanded"])

        click = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
        click.connect("released", toggle_name)
        widget.add_controller(click)
        motion = Gtk.EventControllerMotion()
        motion.connect("leave", lambda *_args: set_expanded(False))
        widget.add_controller(motion)
        lowered_name = name.lower()
        checksum = sum(name.encode("utf-8"))
        if "sol" in lowered_name:
            widget.add_css_class("model-sol")
        if "auto" in lowered_name and ("review" in lowered_name or "revial" in lowered_name):
            widget.add_css_class("model-auto-review")
        if not provider and "/" in name:
            provider = name.split("/", 1)[0]
        if provider:
            family = TokenCard.provider_css(provider).removeprefix("provider-")
            widget.add_css_class(f"model-family-{family}")
            # gpt-5.6-sol shares codex-auto-review's cyan family, but keeps a
            # neighboring shade so the two models remain distinguishable.
            shade = 0 if lowered_name.startswith("gpt-5.6-sol") else checksum % 3
            widget.add_css_class(f"model-shade-{shade}")
        else:
            widget.add_css_class(f"model-color-{checksum % 4}")
        return widget

    def comic_section(self, title, subtitle=""):
        box = column(9)
        box.add_css_class("comic-section")
        box.append(label(title, "comic-section-title"))
        if subtitle:
            box.append(label(subtitle, "comic-copy", wrap=True))
        self.detail_box.append(box)
        return box

    def summary_box(self, title, value, compact_tokens=True, preserve_token_position=False, action=None):
        box = column(5)
        box.add_css_class("summary-box")
        name = label(title, "summary-name")
        name.set_halign(Gtk.Align.CENTER)
        name.set_xalign(.5)
        box.append(name)
        if isinstance(value, int):
            number_widget = colored_token_number(value, max_groups=3 if compact_tokens else None)
            if preserve_token_position:
                number_widget.set_halign(Gtk.Align.START)
                number_widget.set_margin_start(64)
            else:
                number_widget.set_halign(Gtk.Align.CENTER)
            box.append(number_widget)
        elif isinstance(value, str) and looks_like_money(value):
            box.append(colored_money_number(value))
        else:
            text = label(value, "summary-value")
            text.set_halign(Gtk.Align.CENTER)
            text.set_valign(Gtk.Align.CENTER)
            text.set_xalign(.5)
            box.append(text)
        if action:
            click = Gtk.GestureClick(button=1)
            click.connect("released", lambda *_args: action())
            box.add_controller(click)
            box.set_cursor_from_name("pointer")
            box.set_tooltip_text("点击查看统计")
        return box

    def collapsed_panel(self, title, fixed_height=None):
        expander = Gtk.Expander(label=title, expanded=False)
        expander.add_css_class("comic-expander")
        content = column(12, 10)
        if fixed_height:
            viewport = Gtk.ScrolledWindow(
                hscrollbar_policy=Gtk.PolicyType.NEVER,
                vscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
            )
            viewport.set_size_request(-1, fixed_height)
            viewport.set_child(content)
            expander.set_child(viewport)
        else:
            expander.set_child(content)
        self.detail_box.append(expander)
        return content

    def render_token_summary(self):
        daily = {}
        for source, stats in self.data.items():
            if source == "opencode":
                continue
            for day, value in (stats.daily if stats else {}).items():
                if value is not None:
                    daily[day] = daily.get(day, 0) + value
        cumulative = sum(daily.values()) if daily else None
        self.summary_cumulative = cumulative
        active = [value for value in daily.values() if value]
        average = round(sum(active) / len(active)) if active else None
        today = datetime.now().date().isoformat()
        row = Gtk.Box(spacing=10, homogeneous=True)
        row.add_css_class("summary-row")
        cards = (
            ("每日 TOKEN", average if average is not None else "—", None),
            ("累计 TOKEN", cumulative if cumulative is not None else "—", None),
            ("今日 TOKEN", daily.get(today, "—"), today),
        )
        self.summary_cards = cards
        self.summary_daily = daily
        self.summary_row = row
        self.populate_summary_row()
        self.detail_box.append(row)

    def populate_summary_row(self):
        clear(self.summary_row)
        self.summary_card_widgets = {}
        views = {"每日 TOKEN": "daily", "累计 TOKEN": "cumulative", "今日 TOKEN": "today"}
        for title, value, day in self.summary_cards:
            card = self.summary_box(title, value)
            card.set_cursor_from_name("pointer")
            click = Gtk.GestureClick(button=1)
            click.connect(
                "released",
                lambda *_args, key=title, selected_day=day, exact=value:
                    self.select_summary_card(key, selected_day, exact),
            )
            card.add_controller(click)
            if views.get(title) == self.token_view:
                card.add_css_class("selected-card")
            self.summary_row.append(card)
            self.summary_card_widgets[title] = card

    def select_summary_card(self, key, day, exact_value):
        views = {"每日 TOKEN": "daily", "累计 TOKEN": "cumulative", "今日 TOKEN": "today"}
        if key not in views:
            return
        self.token_view = views[key]
        self.render_details()

    def render_token_model_view(self, title, day, exact_total=None):
        total = f" · {number(exact_total)} TOKEN" if exact_total is not None else ""
        box = self.comic_section(f"{title}{total} · 模型明细" + (f" · {day}" if day else ""))
        records = self.model_records(day)
        if not records:
            box.append(label("暂无可核验的模型级记录", "comic-copy"))
        value_group = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        for provider, model_name, value in records[:32]:
            row = Gtk.Grid(column_homogeneous=True, column_spacing=12)
            row.add_css_class("model-row")
            row.add_css_class("model-ranking-row")
            identity = Gtk.Box(spacing=12)
            provider_label = label(provider, "model-provider")
            provider_label.add_css_class(self.provider_css(provider))
            identity.append(provider_label)
            model = self.model_label(model_name, provider)
            model.set_halign(Gtk.Align.START)
            identity.append(model)
            row.attach(identity, 0, 0, 1, 1)
            token_value = colored_token_number(value)
            row.attach(aligned_value_slot(token_value, value_group), 1, 0, 1, 1)
            row.attach(Gtk.Box(), 2, 0, 1, 1)
            box.append(row)

    def model_records(self, day=None):
        records = []
        display = {"chatgpt": "OPENAI", "openai": "OPENAI", "opencode": "OPENCODE", "deepseek": "DEEPSEEK"}
        for source, stats in self.data.items():
            if not stats:
                continue
            if source == "litellm":
                continue
            models = stats.daily_models.get(day, {}) if day else stats.models
            for raw_name, value in models.items():
                provider = display.get(source, source.upper())
                model_name = raw_name
                if source == "opencode" and "/" in raw_name:
                    raw_provider, model_name = raw_name.split("/", 1)
                    provider = raw_provider.upper()
                if provider == "OPENCODE":
                    continue
                records.append((provider, model_name, value))
        return sorted(records, key=lambda item: -item[2])

    CACHE_SOURCES = (
        ("opencode", "OpenCode"), ("chatgpt", "Codex"),
        ("openai", "OpenAI API"), ("deepseek", "DeepSeek"),
    )

    def cache_summary_data(self, source):
        """Return one source's cache counters; sources are never added together."""
        stats = self.data.get(source)
        if not stats:
            return 0, 0, {}, [], False
        daily = {}
        for day, item in stats.cache_daily.items():
            daily[day] = {
                "hits": item.get("hits", 0),
                "misses": item.get("misses", 0),
                "reasons": dict(item.get("reasons") or {}),
            }
        hits = stats.cache_hits or 0
        misses = stats.cache_misses or 0
        if not hits and not misses and daily:
            hits = sum(item["hits"] for item in daily.values())
            misses = sum(item["misses"] for item in daily.values())
        month_start = datetime.now().date().replace(day=1).isoformat()
        events = sorted(
            (event for event in stats.cache_events
             if str(event.get("day", "")) >= month_start and event.get("source") == source),
            key=lambda event: str(event.get("time", "")),
        )
        available = bool(daily) or stats.cache_hits is not None
        return hits, misses, daily, events, available

    def cache_available_sources(self):
        return [
            (source, name) for source, name in self.CACHE_SOURCES
            if self.cache_summary_data(source)[4]
        ]

    def render_cache_summary(self):
        content = self.collapsed_panel("缓存统计 · 点击展开")
        self.cache_content = content
        sources = self.cache_available_sources()
        if self.cache_source not in {source for source, _name in sources}:
            self.cache_source = sources[0][0] if sources else None
        self.populate_cache_content(content, sources)

    def populate_cache_content(self, content, sources):
        if not sources:
            content.append(label("暂无可核验的缓存统计。连接来源或刷新后重试。", "comic-warning", wrap=True))
            return
        content.append(label("按来源独立统计，不跨来源相加", "comic-copy"))
        overview = column(3)
        for source, name in sources:
            hits, misses, _daily, _events, _available = self.cache_summary_data(source)
            total = hits + misses
            row = Gtk.Box(spacing=10)
            row.add_css_class("model-row")
            row.append(label(name, "comic-model-name"))
            row.append(label(f"{hits / total:.1%}" if total else "—", "comic-model-value"))
            row.append(Gtk.Box(hexpand=True))
            row.append(label("命中", "comic-copy"))
            row.append(colored_token_number(hits))
            row.append(label("未命中", "comic-copy"))
            row.append(colored_token_number(misses))
            overview.append(row)
        content.append(overview)

        labels = [name for _source, name in sources]
        dropdown = Gtk.DropDown.new_from_strings(labels)
        selected = next(
            (index for index, (source, _name) in enumerate(sources) if source == self.cache_source),
            0,
        )
        dropdown.set_selected(selected)
        dropdown.connect("notify::selected", self.select_cache_source, sources)
        content.append(dropdown)

        hits, misses, daily, events, _available = self.cache_summary_data(self.cache_source)
        row = Gtk.Box(spacing=10, homogeneous=True)
        row.add_css_class("summary-row")
        total = hits + misses
        row.append(self.summary_box("缓存命中", hits))
        row.append(self.summary_box("缓存未命中", misses))
        row.append(self.summary_box("命中率", f"{hits / total:.1%}" if total else "—"))
        content.append(row)

        reason_totals = {}
        for item in daily.values():
            for reason, tokens in item["reasons"].items():
                reason_totals[reason] = reason_totals.get(reason, 0) + tokens
        reasons = [reason for reason in CACHE_REASON_ORDER if reason in reason_totals]
        reasons += [reason for reason in sorted(reason_totals) if reason not in reasons]
        maximum = max(reason_totals.values(), default=0) or 1

        if reason_totals:
            content.append(label("未命中原因 · 按 Token 归因", "comic-section-title"))
            for index, reason in enumerate(reasons):
                value = reason_totals[reason]
                row = Gtk.Box(spacing=10)
                row.add_css_class("model-row")
                swatch = Gtk.DrawingArea(content_width=14, content_height=14, valign=Gtk.Align.CENTER)
                rgb = MISS_COLORS[index % len(MISS_COLORS)]
                swatch.set_draw_func(
                    lambda _area, ctx, width, height, color=rgb: (
                        ctx.set_source_rgb(*color), ctx.rectangle(0, 0, width, height), ctx.fill()
                    )
                )
                row.append(swatch)
                row.append(label(reason, "comic-copy"))
                row.append(Gtk.Box(hexpand=True))
                row.append(label(f"{value / maximum:.0%}", "comic-model-value"))
                row.append(colored_token_number(value))
                content.append(row)

        chart_rows = [
            (day, item["reasons"]) for day, item in sorted(daily.items()) if item["misses"]
        ]
        if chart_rows:
            content.append(label("未命中 · 按日期（颜色对应上方原因）", "comic-section-title"))
            self.cache_daily = daily
            self.cache_events = events
            self.cache_reasons = reasons
            self.cache_detail_host = column(8)
            viewport = daily_miss_chart(
                chart_rows, reasons, self.select_cache_day, self.selected_cache_day,
            )
            self.cache_chart_scroll = viewport
            content.append(viewport)
            content.append(self.cache_detail_host)
            if self.selected_cache_day in daily:
                self.render_cache_day(self.selected_cache_day)
        else:
            text = "没有可用的逐日未命中明细；汇总数字仍来自数据源。" if misses else "本月没有记录到缓存未命中。"
            content.append(label(text, "comic-copy", wrap=True))

        if events:
            recent = Gtk.Expander(label=f"最近未命中记录 · {len(events)} 次")
            recent.add_css_class("comic-expander")
            listing = column(6, 8)
            for event in reversed(events[-30:]):
                row = Gtk.Box(spacing=10)
                row.add_css_class("model-row")
                row.append(label(str(event.get("time", ""))[5:16].replace("T", " "), "comic-copy"))
                model = f"{event.get('provider', '')} / {event.get('model', '')}"
                row.append(self.model_label(model, event.get("provider")))
                row.append(Gtk.Box(hexpand=True))
                row.append(label(event.get("reason", ""), "comic-copy"))
                row.append(colored_token_number(event.get("tokens", 0)))
                listing.append(row)
            recent.set_child(listing)
            content.append(recent)

    def select_cache_source(self, dropdown, _property, sources):
        index = dropdown.get_selected()
        if not 0 <= index < len(sources):
            return
        self.cache_source = sources[index][0]
        self.selected_cache_day = None
        content = getattr(self, "cache_content", None)
        if content is None:
            return
        clear(content)
        self.populate_cache_content(content, sources)

    def select_cache_day(self, day):
        self.selected_cache_day = None if self.selected_cache_day == day else day
        if getattr(self, "cache_chart_scroll", None) and hasattr(self.cache_chart_scroll, "set_selected_day"):
            self.cache_chart_scroll.set_selected_day(self.selected_cache_day)
        if getattr(self, "cache_detail_host", None):
            clear(self.cache_detail_host)
            if self.selected_cache_day in getattr(self, "cache_daily", {}):
                self.render_cache_day(self.selected_cache_day)

    def render_cache_day(self, day):
        item = getattr(self, "cache_daily", {}).get(day)
        if not item or not getattr(self, "cache_detail_host", None):
            return
        panel = column(6)
        panel.add_css_class("summary-detail")
        panel.append(label(
            f"{day} · 命中 {number(item['hits'])} / 未命中 {number(item['misses'])}",
            "comic-section-title",
        ))
        for reason in getattr(self, "cache_reasons", []):
            tokens = (item.get("reasons") or {}).get(reason)
            if not tokens:
                continue
            row = Gtk.Box(spacing=10)
            row.add_css_class("model-row")
            row.append(label(reason, "comic-copy"))
            row.append(Gtk.Box(hexpand=True))
            row.append(colored_token_number(tokens))
            panel.append(row)
        day_events = [
            event for event in getattr(self, "cache_events", [])
            if event.get("day") == day
        ]
        if day_events:
            panel.append(label("逐次未命中", "comic-section-title"))
            for event in day_events[-10:]:
                row = Gtk.Box(spacing=10)
                row.add_css_class("model-row")
                row.append(label(str(event.get("time", ""))[11:16], "comic-copy"))
                row.append(self.model_label(
                    f"{event.get('provider', '')} / {event.get('model', '')}",
                    event.get("provider"),
                ))
                row.append(Gtk.Box(hexpand=True))
                row.append(label(event.get("reason", ""), "comic-copy"))
                row.append(colored_token_number(event.get("tokens", 0)))
                panel.append(row)
        else:
            panel.append(label("该日期的来源只提供汇总计数，没有逐次未命中记录。", "comic-copy", wrap=True))
        self.cache_detail_host.append(panel)

    def vendor_metric(self, title, value):
        box = column(3)
        box.set_hexpand(True)
        box.append(label(title, "vendor-metric-name"))
        if isinstance(value, int):
            box.append(colored_token_number(value))
        elif isinstance(value, str) and looks_like_money(value):
            box.append(colored_money_number(value))
        else:
            box.append(label(value, "vendor-metric-value"))
        return box

    def render_vendor_summary(self):
        content = self.collapsed_panel("厂商 TOKEN · 点击展开")
        grid = column(10)
        for source, name in (("chatgpt", "OPENAI · CODEX"), ("openai", "OPENAI API"), ("deepseek", "DEEPSEEK")):
            stats = self.data.get(source) or Stats()
            provider = None
            if source == "deepseek":
                provider = self.local_provider_usage("deepseek")
            card = column(11)
            card.add_css_class("vendor-card")
            vendor_name = label(name, "vendor-name")
            if source == "deepseek":
                vendor_name.add_css_class("vendor-deepseek")
            card.append(vendor_name)
            metrics = Gtk.Box(spacing=18, homogeneous=True)
            token_value = provider["tokens"] if provider else stats.tokens
            metrics.append(self.vendor_metric("TOKEN", token_value if token_value is not None else "—"))
            card.append(metrics)
            grid.append(card)
        content.append(grid)

    def local_provider_usage(self, provider_name):
        totals = {"tokens": 0, "cost": Decimal(0)}
        found = False
        for name, values in (self.data.get("opencode") or Stats()).providers.items():
            if provider_name in name:
                found = True
                totals["tokens"] += values["tokens"]
                totals["cost"] += values["cost"]
        return totals if found else None

    def render_model_legend(self):
        models = {}
        for source in ("openai", "opencode"):
            for name, value in (self.data.get(source) or Stats()).models.items():
                models[name] = models.get(name, 0) + value
        box = self.comic_section("模型 TOKEN 分配", "饼图统计 OpenAI API 与 OpenCode 本机模型记录；Codex 每日接口只返回每日总量。")
        rows = sorted(models.items(), key=lambda item: -item[1])[:12]
        box.append(model_pie_chart(rows))
        total = sum(value for _, value in rows) or 1
        for index, (name, value) in enumerate(rows):
            row = Gtk.Box(spacing=10)
            row.add_css_class("model-row")
            swatch = Gtk.DrawingArea(content_width=16, content_height=16)
            color = PALETTE[index % len(PALETTE)]
            swatch.set_draw_func(lambda _a, ctx, _w, _h, rgb=color: (ctx.set_source_rgb(*rgb), ctx.rectangle(0, 0, 16, 16), ctx.fill()))
            row.append(swatch)
            model = self.model_label(name)
            model.set_halign(Gtk.Align.START)
            row.append(model)
            row.append(Gtk.Box(hexpand=True))
            row.append(label(f"{value / total:.1%}", "comic-model-value"))
            row.append(colored_token_number(value))
            box.append(row)
        if not models:
            box.append(label("暂无可用的按模型统计。", "comic-copy"))

    def render_openai_dashboard(self):
        codex_stats = self.data.get("chatgpt") or Stats()
        api_stats = self.data.get("openai") or Stats()
        token_values = [value for value in (codex_stats.tokens, api_stats.tokens) if value is not None]
        total_tokens = sum(token_values) if token_values else None
        subscription = self.chatgpt_subscription(codex_stats.plan_type)
        costs = {}
        for stats in (codex_stats, api_stats):
            for currency, value in (stats.costs or {}).items():
                costs[currency] = costs.get(currency, Decimal(0)) + value
        if subscription is not None:
            costs["USD"] = costs.get("USD", Decimal(0)) + subscription
        combined = Stats(
            tokens=total_tokens, costs=costs or None,
            balances={"USD": Decimal(0)}, daily_costs=api_stats.daily_costs,
            plan_type=codex_stats.plan_type, plan_since=codex_stats.plan_since,
        )
        self.render_vendor_overview(
            "OPENAI", combined,
            cost_label="总费用（API+订阅）", balance_label="余额",
            cost_details=lambda: self.build_cost_details(
                combined, "OpenAI 费用详情",
                "每日柱状图是组织 API 成本；ChatGPT 订阅费用已按官网价计入上方总费用。",
                provider="openai", unit="$",
            ),
        )

        limits = codex_stats.limits or {}
        primary = limits.get("primary") or {}
        secondary = limits.get("secondary") or {}
        row = Gtk.Box(spacing=8, homogeneous=True)
        row.add_css_class("summary-row")
        for title, value in (
            ("5H 剩余", f"{100 - primary.get('used', 100)}%" if primary else "—"),
            ("5H 重置", self.until(primary.get("resets_at"), "hours") if primary else "—"),
            ("每周剩余", f"{100 - secondary.get('used', 100)}%" if secondary else "—"),
            ("每周重置", self.until(secondary.get("resets_at"), "days") if secondary else "—"),
            ("订阅计划", codex_stats.plan_type.upper() if codex_stats.plan_type else "—"),
        ):
            row.append(self.summary_box(title, value))
        self.detail_box.append(row)

        models = dict(codex_stats.models)
        for name, value in api_stats.models.items():
            models[name] = models.get(name, 0) + value
        for name, value in self.opencode_models("openai").items():
            models[name] = models.get(name, 0) + value
        self.render_model_section(
            "OPENAI MODELS", models,
            "Codex 与 OpenAI API 合并到 OpenAI；Codex 属于 OpenAI。", provider="openai",
        )

        proxy = (self.data.get("litellm") or Stats()).providers.get("openai")
        if proxy:
            section = self.comic_section(
                "OPENAI VIA LITELLM",
                "仅统计经过 LiteLLM Proxy 的 OpenAI 请求；与上方官方组织统计分开，避免重复计数。",
            )
            metrics = Gtk.Box(spacing=10, homogeneous=True)
            metrics.add_css_class("summary-row")
            metrics.append(self.summary_box("请求", int(proxy.get("requests", 0))))
            metrics.append(self.summary_box("输入 TOKEN", int(proxy.get("input_tokens", 0))))
            metrics.append(self.summary_box("输出 TOKEN", int(proxy.get("output_tokens", 0))))
            metrics.append(self.summary_box("总 TOKEN", int(proxy.get("tokens", 0))))
            section.append(metrics)
            self.detail_box.append(section)

            proxy_models = {
                name.removeprefix("openai/"): value
                for name, value in (self.data.get("litellm") or Stats()).models.items()
                if name.startswith("openai/")
            }
            self.render_model_section(
                "OPENAI PROXY MODELS", proxy_models,
                "LiteLLM 中 OpenAI 模型的实时 Token 明细。", provider="openai",
            )

    def build_cost_details(self, stats, title, note="", provider=None, unit="¥"):
        content = column(9)
        content.add_css_class("comic-section")
        content.append(label(title, "comic-section-title"))
        if note:
            content.append(label(note, "comic-copy", wrap=True))
        daily = stats.daily_costs or {}
        currency = next(iter(stats.costs or {}), "CNY" if unit == "¥" else "USD")
        if daily:
            rows = [
                (day, float(values.get(currency, 0)))
                for day, values in sorted(daily.items())
            ]
            content.append(daily_cost_chart(rows, ceiling=100.0, unit=unit))
        if stats.plan_type:
            price = self.chatgpt_subscription(stats.plan_type)
            content.append(label("订阅消费", "comic-section-title"))
            row = Gtk.Box(spacing=10)
            row.add_css_class("model-row")
            row.append(label(stats.plan_since or "—", "comic-copy"))
            plan_label = label(stats.plan_type.upper(), "comic-model-name")
            plan_label.set_halign(Gtk.Align.START)
            row.append(plan_label)
            row.append(Gtk.Box(hexpand=True))
            if price is not None:
                row.append(colored_money_number(f"{money(price, 'USD')} / 月"))
            content.append(row)
        if stats.model_costs:
            content.append(label("模型花费", "comic-section-title"))
            value_group = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
            for model, values in sorted(
                stats.model_costs.items(), key=lambda item: -sum(item[1].values())
            ):
                row = Gtk.Grid(column_homogeneous=True, column_spacing=12)
                row.add_css_class("model-row")
                row.add_css_class("model-ranking-row")
                row.attach(self.model_label(model, provider), 0, 0, 1, 1)
                amount = colored_money_number(
                    " · ".join(money(value, cur) for cur, value in sorted(values.items()))
                )
                row.attach(aligned_value_slot(amount, value_group), 1, 0, 1, 1)
                row.attach(Gtk.Box(), 2, 0, 1, 1)
                content.append(row)
        elif stats.costs:
            content.append(label("该来源接口不提供按模型拆分费用。", "comic-copy", wrap=True))
        return content

    def render_provider_dashboard(self, provider):
        stats = self.data.get(provider) or Stats()
        usage = None
        if provider == "deepseek" and stats.tokens is None:
            usage = self.local_provider_usage(provider)
        self.render_vendor_overview(
            "DEEPSEEK", stats, usage,
            cost_details=lambda: self.build_cost_details(
                stats, "DeepSeek 每日费用",
                "Platform 充值消费；七格：前 4 格 0–15 ¥，后面 15–100 ¥；颜色 <8 ¥ 青色，8-15 ¥ 蓝色，15-30 ¥ 橙色，30-100 ¥ 紫色，100 ¥ 以上红色。",
                provider="deepseek", unit="¥",
            ),
        )
        models = dict(stats.models)
        for name, value in self.opencode_models("deepseek").items():
            models[name] = models.get(name, 0) + value
        model_total = sum(models.values())
        self.render_model_section(
            f"DEEPSEEK MODELS · {number(model_total)} TOKEN", models,
            "DeepSeek API 导出数据与 OpenCode 本机记录。", provider="deepseek",
        )

    def render_litellm_dashboard(self):
        stats = self.data.get("litellm") or Stats()
        overview = self.comic_section(
            "LITELLM PROXY", "本月所有经过代理的供应商统计；不会与官方来源重复相加。",
        )
        totals = Gtk.Box(spacing=10, homogeneous=True)
        totals.add_css_class("summary-row")
        totals.append(self.summary_box("累计 TOKEN", stats.tokens if stats.tokens is not None else "—"))
        cost = " · ".join(
            money(value, currency) for currency, value in sorted((stats.costs or {}).items())
        ) or "—"
        totals.append(self.summary_box("代理费用", cost))
        overview.append(totals)

        providers = self.comic_section("供应商", "按 LiteLLM custom_llm_provider 聚合。")
        value_group = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        for name, values in sorted(
            stats.providers.items(), key=lambda item: -int(item[1].get("tokens", 0))
        ):
            row = Gtk.Grid(column_homogeneous=True, column_spacing=12)
            row.add_css_class("model-row")
            row.add_css_class("model-ranking-row")
            provider_label = label(name.upper(), "model-provider")
            provider_label.add_css_class(self.provider_css(name))
            row.attach(provider_label, 0, 0, 1, 1)
            token_value = colored_token_number(int(values.get("tokens", 0)))
            traffic = column(2)
            traffic.append(token_value)
            traffic.append(label(
                f"{number(int(values.get('requests', 0)))} 请求 · "
                f"输入 {number(int(values.get('input_tokens', 0)))} · "
                f"输出 {number(int(values.get('output_tokens', 0)))}",
                "comic-copy", wrap=True,
            ))
            row.attach(aligned_value_slot(traffic, value_group), 1, 0, 1, 1)
            row.attach(colored_money_number(money(values.get("cost", Decimal(0)), "CNY")), 2, 0, 1, 1)
            providers.append(row)
        if not stats.providers:
            providers.append(label(self.status_for("litellm"), "comic-warning", wrap=True))

        self.render_model_section(
            "LITELLM MODELS", stats.models,
            "供应商/模型的完整 Token 明细，按用量从高到低。",
        )

    def render_opencode_dashboard(self):
        stats = self.data.get("opencode") or Stats()
        self.render_vendor_overview("OPENCODE", stats)
        overview = self.comic_section("LOCAL TOTAL", "OpenCode 本月本机记录。")
        row = Gtk.Box(spacing=10, homogeneous=True)
        row.append(self.summary_box("已用 TOKEN", stats.tokens if stats.tokens is not None else "—"))
        row.append(self.summary_box("记录费用", self.values("opencode")["costs"]))
        overview.append(row)
        self.render_model_section("USED MODELS", stats.models, "按模型累计 Token，用量从高到低。")

    def render_vendor_overview(self, _name, stats, provider_usage=None, cost_details=None, cost_label="费用", balance_label="余额"):
        """Keep vendor totals inside that vendor's own dashboard."""
        metrics = Gtk.Box(spacing=10, homogeneous=True)
        metrics.add_css_class("summary-row")
        tokens = provider_usage["tokens"] if provider_usage else stats.tokens
        if provider_usage:
            cost = money(provider_usage["cost"], "USD")
        elif stats.costs:
            cost = " · ".join(money(value, currency) for currency, value in sorted(stats.costs.items()))
        else:
            cost = "—"
        balance = " · ".join(
            money(value, currency) for currency, value in sorted((stats.balances or {}).items())
        ) or "—"
        details = cost_details() if cost_details else None
        container = column(0)
        def toggle_cost():
            if details is None:
                return
            if details.get_parent() is None:
                container.append(details)
                cost_box.add_css_class("selected-card")
            else:
                container.remove(details)
                cost_box.remove_css_class("selected-card")
        metrics.append(self.summary_box("累计 TOKEN", tokens if tokens is not None else "—"))
        cost_box = self.summary_box(cost_label, cost, action=toggle_cost if details else None)
        metrics.append(cost_box)
        metrics.append(self.summary_box(balance_label, balance))
        container.append(metrics)
        self.detail_box.append(container)

    def opencode_models(self, provider):
        models = {}
        for name, value in (self.data.get("opencode") or Stats()).models.items():
            lowered = name.lower()
            if provider == "deepseek" and "deepseek" in lowered:
                models[name] = value
            elif provider == "openai" and any(mark in lowered for mark in ("openai", "gpt-", "codex")):
                models[name] = value
        return models

    def render_model_section(self, title, models, subtitle="", provider=None):
        box = self.comic_section(title, subtitle)
        rows = sorted(models.items(), key=lambda item: -item[1])
        if not rows:
            box.append(label("暂无模型用量记录", "comic-copy"))
            return
        value_group = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        for name, value in rows[:16]:
            row = Gtk.Grid(column_homogeneous=True, column_spacing=12)
            row.add_css_class("model-row")
            row.add_css_class("model-ranking-row")
            identity = Gtk.Box(spacing=10)
            identity.append(label("●", "model-dot"))
            model = self.model_label(name, provider)
            model.set_halign(Gtk.Align.START)
            identity.append(model)
            row.attach(identity, 0, 0, 1, 1)
            token_value = colored_token_number(value)
            row.attach(aligned_value_slot(token_value, value_group), 1, 0, 1, 1)
            row.attach(Gtk.Box(), 2, 0, 1, 1)
            box.append(row)

    def usage_charts(self, name, data):
        panel = column(9)
        panel.add_css_class("card")
        panel.add_css_class("chart-panel")
        panel.append(label(f"{name} / Token 频谱", "title-3"))
        stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vhomogeneous=False)
        switcher = Gtk.StackSwitcher(stack=stack, halign=Gtk.Align.START)
        panel.append(switcher)
        panel.append(stack)
        for key, title, rows in (
            ("days", "按日期", sorted(data.daily.items())),
            ("models", "按模型", sorted(data.models.items(), key=lambda item: -item[1])),
        ):
            pane = column(7)
            stack.add_titled(pane, key, title)
            if not rows:
                message = "暂无可显示的统计。" if data.tokens is None else "当月没有对应记录。"
                pane.append(label(message, "dim-label"))
                continue
            shown = rows if key == "days" else rows[:12]
            peak = max((value or 0 for _, value in shown), default=0)
            pane.append(equalizer([
                (caption, (value / peak if peak else 0) if value is not None else None,
                 f"{caption} · {number(value) + ' Token' if value is not None else '无数据'}", i)
                for i, (caption, value) in enumerate(shown)
            ]))
            axis = Gtk.Box()
            first = label(shown[0][0][5:] if key == "days" else "用量最高 →", "chart-axis")
            first.set_hexpand(True)
            axis.append(first)
            tail = shown[-1][0][5:] if key == "days" else f"前 {len(shown)} 个模型"
            axis.append(label(tail, "chart-axis"))
            pane.append(axis)
            group = Adw.PreferencesGroup()
            exact = Adw.ExpanderRow(title="逐项精确数值")
            group.add(exact)
            for caption, value in rows:
                row = Adw.ActionRow(title=caption, use_markup=False)
                row.add_suffix(label(f"{number(value)} Token" if value is not None else "无数据", wrap=True))
                exact.add_row(row)
            pane.append(group)
        stack.set_visible_child_name(self.chart_tabs.get(name, "days"))
        stack.connect("notify::visible-child-name", lambda page, _: self.chart_tabs.update({name: page.get_visible_child_name() or "days"}))
        return panel

    @staticmethod
    def add_row(group, name, value):
        row = Adw.ActionRow(title=name, use_markup=False)
        row.add_suffix(label(value, wrap=True))
        group.add(row)

    def show_preferences(self):
        if self.preferences:
            self.preferences.present()
            return
        parent = self.details or self.card
        self.preferences = Adw.PreferencesWindow(
            application=self, transient_for=parent, modal=True, title="TokenCard 设置",
            default_width=530, default_height=635, search_enabled=False,
        )
        self.preferences.add_css_class("comic-app")
        self.preferences.connect("close-request", self.close_preferences)
        page = Adw.PreferencesPage()
        self.preferences.add(page)
        display = Adw.PreferencesGroup(
            title="卡片显示项目",
            description="只影响小卡片；回到卡片后可直接上下拖动信息行调整顺序。",
        )
        page.add(display)
        display_sections = (
            ("TOKEN", "Token 用量、费用与本地预算", ("today", "tokens", "costs", "budget", "quota")),
            ("OPENAI", "ChatGPT 限额与 OpenAI 账户信息", (
                "plan_5h", "plan_5h_reset", "plan_week", "plan_week_reset", "openai_balance",
            )),
            ("DEEPSEEK", "DeepSeek 官方账户信息", ("deepseek_balance",)),
        )
        enabled_metrics = self.display_metrics()
        for section_title, subtitle, keys in display_sections:
            section = Adw.ExpanderRow(title=section_title, subtitle=subtitle)
            section.add_css_class("display-section")
            display.add(section)
            for key in keys:
                switch = Adw.SwitchRow(title=METRICS[key], active=key in enabled_metrics)
                switch.connect("notify::active", self.toggle_metric, key)
                section.add_row(switch)

        launch = Adw.PreferencesGroup(title="启动与卡片")
        switch = Adw.SwitchRow(title="登录桌面后自动打开", active=AUTOSTART.is_file())
        switch.connect("notify::active", self.toggle_autostart)
        launch.add(switch)
        pinned = Adw.SwitchRow(
            title="固定卡片位置",
            subtitle="固定后拖动卡片不会移动；关闭后恢复拖动。",
            active=self.pinned,
        )
        pinned.connect("notify::active", self.toggle_pin_switch)
        launch.add(pinned)
        page.add(launch)

        guide = Adw.PreferencesGroup(
            title="连接数据源",
            description="OpenCode 无需密钥。远程来源需要先将密钥放入 GNOME 密钥环，详见 README。",
        )
        openai_row = Adw.ActionRow(title="OpenAI API", subtitle="需要组织管理员密钥，不是项目 API Key")
        openai_row.add_suffix(Gtk.LinkButton(
            uri="https://platform.openai.com/settings/organization/admin-keys",
            label="打开密钥页面", valign=Gtk.Align.CENTER,
        ))
        guide.add(openai_row)
        guide.add(Adw.ActionRow(title="DeepSeek API", subtitle="需要 DeepSeek API Key"))
        page.add(guide)

        for source in ("opencode", "openai"):
            name, _, _, _ = SOURCES[source]
            budget, quota = limits_from(self.settings.get("limits"), source)
            group = Adw.PreferencesGroup(title=f"{name} · 自设月预算", description="仅用于本地提醒，填空并应用可清除。")
            entries = []
            for title, value in (("费用预算（USD）", budget), ("Token 预算（整数）", quota)):
                entry = Adw.EntryRow(title=title, text="" if value is None else str(value))
                group.add(entry)
                entries.append(entry)
            row = Adw.ActionRow(title="应用本来源预算")
            button = Gtk.Button(label="应用", valign=Gtk.Align.CENTER)
            button.connect("clicked", self.apply_limits, source, *entries)
            row.add_suffix(button)
            row.set_activatable_widget(button)
            group.add(row)
            page.add(group)

        daily_group = Adw.PreferencesGroup(
            title="每日 Token 上限",
            description="只调整图表满高与颜色，不限制实际使用。留空采用默认 500M；纵轴七格，仅显示 K/M。",
        )
        daily_entry = Adw.EntryRow(
            title="每日 Token 上限（整数）",
            text="" if self.daily_limit() is None else str(self.daily_limit()),
        )
        daily_group.add(daily_entry)
        daily_row = Adw.ActionRow(title="应用每日上限")
        daily_button = Gtk.Button(label="应用", valign=Gtk.Align.CENTER)
        daily_button.connect("clicked", self.apply_daily_limit, daily_entry)
        daily_row.add_suffix(daily_button)
        daily_row.set_activatable_widget(daily_button)
        daily_group.add(daily_row)
        page.add(daily_group)

        sub_group = Adw.PreferencesGroup(
            title="ChatGPT 订阅",
            description="只用于在 OpenAI 详情中显示月费；API 不返回订阅价格。可识别 Plus/Pro 计划类型。",
        )
        sub_value = self.chatgpt_subscription()
        sub_entry = Adw.EntryRow(
            title="订阅月费（USD）", text="" if sub_value is None else str(sub_value),
        )
        sub_group.add(sub_entry)
        sub_row = Adw.ActionRow(title="应用订阅月费")
        sub_button = Gtk.Button(label="应用", valign=Gtk.Align.CENTER)
        sub_button.connect("clicked", self.apply_chatgpt_subscription, sub_entry)
        sub_row.add_suffix(sub_button)
        sub_row.set_activatable_widget(sub_button)
        sub_group.add(sub_row)
        page.add(sub_group)

        proxy_group = Adw.PreferencesGroup(
            title="LiteLLM Proxy",
            description="统一读取全部供应商的本月请求、Token、模型和费用。密钥只保存到 GNOME 密钥环。",
        )
        proxy_url = Adw.EntryRow(
            title="Proxy 地址",
            text=str(self.settings.get("litellm_url") or "http://localhost:4000"),
        )
        proxy_key = Adw.PasswordEntryRow(title="LiteLLM Master Key / 可读取日志的 Key")
        proxy_group.add(proxy_url)
        proxy_group.add(proxy_key)
        proxy_row = Adw.ActionRow(title="保存 LiteLLM 并刷新")
        proxy_button = Gtk.Button(label="连接", valign=Gtk.Align.CENTER)
        proxy_button.connect("clicked", self.apply_litellm, proxy_url, proxy_key)
        proxy_row.add_suffix(proxy_button)
        proxy_row.set_activatable_widget(proxy_button)
        proxy_group.add(proxy_row)
        page.add(proxy_group)

        key_group = Adw.PreferencesGroup(
            title="DeepSeek 密钥",
            description="保存到 GNOME 密钥环，仅用于读取官方余额；不会写入设置文件。",
        )
        key_entry = Adw.PasswordEntryRow(title="DeepSeek API Key")
        key_group.add(key_entry)
        key_row = Adw.ActionRow(title="保存 DeepSeek Key 并刷新")
        key_button = Gtk.Button(label="保存", valign=Gtk.Align.CENTER)
        key_button.connect("clicked", self.apply_source_key, key_entry, "deepseek", "TokenCard · DeepSeek")
        key_row.add_suffix(key_button)
        key_row.set_activatable_widget(key_button)
        key_group.add(key_row)
        page.add(key_group)
        self.preferences.present()

    def close_preferences(self, *_):
        self.preferences = None
        return False

    def apply_daily_limit(self, _button, entry):
        text = entry.get_text().strip()
        value = None
        if text:
            try:
                value = int(text)
            except ValueError:
                value = None
            if value is None or not 0 < value <= 10**15:
                self.alert("每日上限格式无效", "请输入 1 到 10¹⁵ 的整数，或留空自动按最高日留出余量。")
                return
        self.settings["daily_limit"] = value
        self.persist()
        self.render_details()

    def apply_source_key(self, _button, entry, source, label):
        key = entry.get_text().strip()
        if not key:
            self.alert("密钥为空", "请粘贴 DeepSeek API Key。")
            return
        try:
            run = subprocess.run(
                ["secret-tool", "store", "--label", label, "application", "tokencard", "source", source],
                input=key, text=True, capture_output=True, timeout=15, check=False,
            )
        except FileNotFoundError:
            self.alert("缺少 secret-tool", "请安装 libsecret，或使用 README 中的终端命令。")
            return
        except (OSError, subprocess.SubprocessError):
            self.alert("无法保存密钥", "请确认 GNOME 密钥环已解锁。")
            return
        if run.returncode != 0:
            self.alert("无法保存密钥", run.stderr.strip() or "secret-tool 返回错误。")
            return
        entry.set_text("")
        self.alert("已保存", "DeepSeek API Key 已保存到 GNOME 密钥环，正在刷新余额。")
        self.refresh()

    def apply_litellm(self, _button, url_entry, key_entry):
        url = url_entry.get_text().strip().rstrip("/")
        key = key_entry.get_text().strip()
        if not url.startswith(("http://", "https://")):
            self.alert("Proxy 地址无效", "请输入以 http:// 或 https:// 开头的 LiteLLM Proxy 地址。")
            return
        if not key:
            self.alert("密钥为空", "请输入能够读取 LiteLLM spend logs 的 Master Key 或授权 Key。")
            return
        try:
            run = subprocess.run(
                ["secret-tool", "store", "--label", "TokenCard · LiteLLM Proxy",
                 "application", "tokencard", "source", "litellm"],
                input=key, text=True, capture_output=True, timeout=15, check=False,
            )
        except FileNotFoundError:
            self.alert("缺少 secret-tool", "请安装 libsecret 后再保存 LiteLLM 密钥。")
            return
        except (OSError, subprocess.SubprocessError):
            self.alert("无法保存密钥", "请确认 GNOME 密钥环已解锁。")
            return
        if run.returncode != 0:
            self.alert("无法保存密钥", run.stderr.strip() or "secret-tool 返回错误。")
            return
        self.settings["litellm_url"] = url
        self.persist()
        key_entry.set_text("")
        self.alert("LiteLLM 已连接", "正在读取本月全部供应商的 Token、模型与费用明细。")
        self.refresh()

    def apply_chatgpt_subscription(self, _button, entry):
        text = entry.get_text().strip()
        value = None
        if text:
            try:
                value = Decimal(text)
            except InvalidOperation:
                value = None
            if value is None or not value.is_finite() or not 0 <= value <= 1_000_000:
                self.alert("订阅月费格式无效", "请输入 0 到 1,000,000 的美元金额，或留空清除。")
                return
        self.settings["chatgpt_subscription"] = str(value) if value is not None else ""
        self.persist()
        self.render_details()

    def apply_limits(self, _button, source, budget_entry, quota_entry):
        budget = budget_entry.get_text().strip()
        quota = quota_entry.get_text().strip()
        new_limits = {source: {"usd": budget, "tokens": quota}}
        parsed_budget, parsed_quota = limits_from(new_limits, source)
        if (budget and parsed_budget is None) or (quota and parsed_quota is None):
            self.alert("预算格式无效", "费用需为 0 到 10 亿美元的数字；Token 需为 0 到 10¹⁵ 的整数。")
            return
        if not isinstance(self.settings.get("limits"), dict):
            self.settings["limits"] = {}
        self.settings["limits"].update(new_limits)
        self.persist()
        self.render_card()
        self.render_details()

    def toggle_metric(self, switch, _property, key):
        metrics = self.display_metrics()
        if switch.get_active() and key not in metrics:
            metrics.append(key)
        elif not switch.get_active() and key in metrics:
            metrics.remove(key)
        self.settings["metrics"] = metrics
        self.persist()
        self.render_card()

    def toggle_autostart(self, switch, _property):
        try:
            set_autostart(switch.get_active())
        except OSError:
            switch.handler_block_by_func(self.toggle_autostart)
            switch.set_active(AUTOSTART.is_file())
            switch.handler_unblock_by_func(self.toggle_autostart)
            self.alert("无法更改登录自启动", "请检查 autostart 目录的写入权限。")


if __name__ == "__main__":
    sys.exit(TokenCard().run(sys.argv))
