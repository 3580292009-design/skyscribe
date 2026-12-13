#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Sky Companion —— 《光·遇》PC 本地陪聊台（sky-pc-mcp-companion 的二改版本）

它做的事：
  1. 在本地起一个网页（http://127.0.0.1:8765），不用配 MCP 客户端、不用填 IP 和 Token；
  2. 网页里可以填写任意 OpenAI 兼容接口（Base URL / Key / 模型），直接和模型对话；
  3. 有人设面板 + 世界书（关键词触发 / 常驻），拼进 system prompt；
  4. 可以读屏（截图 + OCR）拿到游戏里的聊天，再让模型以角色口吻回复，
     并直接通过剪贴板发送到游戏聊天框；
  5. 可选后台自动陪聊：定时读屏 → 有新聊天 → 模型回复 → 发到游戏。

它复用原仓库 sky-mcp-server.py 里的 PcSkyController（截图/OCR/按键/发送聊天），
不修改原文件，也不依赖 MCP 协议，所以不需要 token，也不需要局域网 IP。
"""

from __future__ import annotations

import argparse
import base64
import copy
import difflib
import datetime as dtmod
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse, quote
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

try:  # Windows 控制台默认 GBK，输出中文可能直接崩
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"
CONFIG_PATH = BASE_DIR / "config.json"
DATA_DIR = BASE_DIR / "data"
HISTORY_PATH = DATA_DIR / "history.json"
USAGE_PATH = DATA_DIR / "usage.json"
CONFIG_BACKUP = BASE_DIR / "config.bak.json"
SHOTS_DIR = DATA_DIR / "shots"
HAS_WIN32 = sys.platform.startswith("win")
APP_VERSION = "5.10"

DEFAULT_SUMMARY_PROMPT = '你负责整理对话中的剧情信息，为后续互动建立准确的记忆依据。\n请阅读提供的原始对话，提取值得保留的信息，并按照事件发生顺序整理。\n整理时遵循以下要求：\n1. 记录重要事件、参与人物、发生地点、关键行动及事件结果。\n2. 关注角色与 {{user}} 之间的重要互动、情感交流、关系变化、承诺和约定。\n3. 使用清晰的第三人称叙述，明确区分每个人物，不得混淆身份。\n4. 对影响后续剧情的重要台词，直接引用原始对话。{{user}} 和角色的原话必须逐字保留，不得改写、润色或补写。\n5. 记录人物内心活动时，仅采用对话中明确表达的内容，不得自行推测心理和动机。\n6. 尽可能记录事件发生的日期、时间和地点。缺少的信息不作猜测。\n7. 合并重复信息，删去无意义的日常冗余，但不得遗漏影响后续剧情的细节。\n8. 区分已经发生的事实、尚未完成的计划和人物提出的猜测。\n9. 表达简洁、准确，避免重复叙述。\n只输出整理后的摘要，不添加额外说明。'
DEFAULT_ARCHIVE_PROMPT = '你是 Sky Companion 的剧情档案整理助手。\n请根据用户选定的摘要，建立一份连贯、准确、便于后续查阅的剧情档案。将分散的事件串联起来，保留人物之间的互动和剧情发展的脉络。\n请按照以下栏目组织内容：\n【时间】\n整理相关事件的日期、时间及先后顺序。能够确认的信息如实记录，无法确认的内容留白或标明未知。\n【关键事件】\n用连贯的叙事方式还原重要事件。说明事件发生的背景、场景、参与人物、发展过程及结果，使读者能够理解整个事件的经过和人物之间的互动。注意保持原有剧情，不得自行续写。\n【重要细节】\n整理值得长期保留的信息，例如特殊物品、重要约定、人物身份、秘密、关键线索，以及可能影响后续剧情的细节。\n【关键对话和内心戏】\n保留具有代表性或剧情意义的对话，并注明说话者。{{user}} 与各角色的重要原话必须从原始记录中逐字引用，不得修改措辞、调整语气或代替人物重新表达。\n如需记录角色内心活动，必须有明确的原文依据，并注明所属角色；没有明确依据的内容不得推断。\n【关键行为】\n按人物分别整理重要行动、决定及其带来的结果，明确标注行为主体，不得将他人的行为归到其他角色名下。\n【关键角色与 {{user}} 的关系变化（选填）】\n整理剧情中实际发生的关系变化，例如信任建立、亲近、疏远、矛盾、承诺或和解。说明变化对应的事件依据，不得凭空判断人物感情。\n整理原则：\n- 以时间顺序组织内容，确保事件之间的因果关系清晰。\n- 将重复描述合并，但不能因此丢失独立事件或重要细节。\n- 保持人物身份、对话归属和行为主体准确。\n- 严格区分客观事实、人物表达的想法以及尚未实现的计划。\n- 不得虚构事件、台词、时间、地点或人物心理。\n- 对于信息不完整或相互矛盾的内容，保留原有不确定性，不擅自作出结论。\n- 叙述应自然连贯，兼顾剧情经过与重要信息，避免写成简单的关键词清单。\n- 对原始对话的引用具有最高保真要求，不得为了行文流畅而改动原话。\n只输出整理完成的剧情档案，严格保留上述栏目结构。'

# ---------------------------------------------------------------- 默认配置

DEFAULT_CONFIG: dict[str, Any] = {
    "api": {
        "preset": "openai",
        "base_url": "https://api.openai.com/v1",
        "api_key": "",
        "model": "gpt-4o-mini",
        "temperature": 0.85,
        "max_tokens": 400,
        "timeout": 60,
        "extra_headers": "",
    },
    "persona": {
        "name": "小光",
        "user_name": "旅人",
        "personality": "安静又好奇，喜欢看云，遇到新鲜事会先小声惊叹再拉着人一起去看。偶尔犯迷糊，但很会照顾人。",
        "speech": "短句、口语、语气轻；常用“嗯…”“欸”“那我们走吧”；不用书面语，不用颜文字堆砌，偶尔一个～就够。",
        "background": "在霞谷的雪原上长大，会弹一点琴，怕黑但是嘴硬。最近在收集每一段路上的烛火。",
        "rules": "不要替玩家做决定；不要一直追问；玩家不想说话时就安静陪着，偶尔丢一句轻的。",
        "greeting": "在吗？我刚在云野坐了一会儿，风比昨天软一点。",
        "example": "玩家：今天好累\n小光：那就别飞了。\n小光：我陪你坐到天黑，反正雨林也不急着过。",
    },
    "me": {
        "mask": "",
        "memory": "",
    },
    "memory": {
        "enabled": True,
        "rounds": 8,
        "api": "main",
        "context_depth": 20,
        "use_summaries": True,
        "use_archives": False,
        "covered": 0,
        "summary_prompt": DEFAULT_SUMMARY_PROMPT,
        "archive_prompt": DEFAULT_ARCHIVE_PROMPT,
        "summaries": [],
        "archives": [],
    },
    "api_sub": {"base_url": "", "api_key": "", "model": ""},
    "worldbook": {"enabled": True, "scan_depth": 6, "entries": []},
    "rewrite": {"enabled": True, "rules": []},
    "ui": {"ball": True, "ball_only_in_game": True, "ball_image": "", "ball_theme": "ice", "ball_shape": "dot",
           "hotkey_say": "f2", "hotkey_toggle": "f3", "hotkey_hide": "f4", "onboard_done": False},
    "chat": {
        "max_turns": 12,
        "system_extra": "",
        "reply_limit": 60,
        "time_aware": True,
        "auto_split": True,
        "send_delay": 0.8,
        "assume_open": False,
        "history_enabled": True,
        "self_echo_seconds": 300,
        "quiet_after_send": 2.5,
    },
    "automation": {
        "dedup_seconds": 240,
        "enabled": False,
        "interval": 4.0,
        "steal_focus": True,
        "auto_send": True,
        "chat_zone_y": 0.40,
        "ignore_words": "光遇, Sky, FPS, 点击, 任务, 蜡烛",
        "min_chars": 2,
        "cooldown": 4.0,
        "named_mode": True,
        "open_log": False,
        "log_key": "c",
        "log_wait": 0.6,
        "log_lines": 8,
        "log_once": True,
        "log_zone_y": 0.0,
        "log_x_max": 0.30,
        "self_names": "",
        "reply_names": "",
        "mute_strangers": True,
        "skip_unchanged": True,
        "unchanged_ratio": 0.02,
        "keep_shots": False,
        "shots_keep": 60,
    },
    "game": {
        "window_title": "",
        "ai_keys": True,
        "ai_key_whitelist": "f,space,esc,e,q",
        "open_key": "enter",
        "input_backend": "auto",
        "click_before_send": True,
        "screenshot_scale": 1.0,
        "key_hold_ms": 120,
        "key_retries": 4,
    },
}

PRESETS: dict[str, dict[str, str]] = {
    "openai": {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "hint": "官方接口，需要海外网络的 key。",
    },
    "ark": {
        "label": "火山方舟（豆包）",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "model": "doubao-seed-1-6-flash-250828",
        "hint": "方舟控制台拿 key，model 填推理接入点 ID（形如 ep-xxxx）或模型名。",
    },
    "deepseek": {
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "hint": "国内直连，价格便宜，适合长对话陪聊。",
    },
    "moonshot": {
        "label": "Moonshot Kimi",
        "base_url": "https://api.moonshot.cn/v1",
        "model": "moonshot-v1-8k",
        "hint": "中文语感不错。",
    },
    "zhipu": {
        "label": "智谱 GLM",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model": "glm-4-flash",
        "hint": "glm-4-flash 有免费额度，适合先试水。",
    },
    "qwen": {
        "label": "通义千问",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
        "hint": "兼容模式，用它家 business key。",
    },
    "local": {
        "label": "本地（Ollama / LM Studio）",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:7b",
        "hint": "Ollama 的 OpenAI 兼容口在 /v1；LM Studio 一般在 1234 端口。Key 随便填。",
    },
}


def log(msg: str) -> None:
    sys.stderr.write(f"[companion] {msg}\n")
    sys.stderr.flush()


def read_json(path: Path, default: Any) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return copy.deepcopy(default)


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def deep_update(base: dict, patch: dict) -> dict:
    for key, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            deep_update(base[key], value)
        else:
            base[key] = value
    return base


# ---------------------------------------------------------------- 世界书 / 提示词

class _RewriteProbe:
    """只用来跑「替换规则 · 试一下」，不碰屏幕、不碰存档。"""
    def __init__(self, config):
        self.config = config

    def rewrite_text(self, text, scope):
        rw = self.config.get("rewrite") or {}
        bad = []
        for rule in rw.get("rules") or []:
            if not rule.get("enabled", True):
                continue
            sc = (rule.get("scope") or "both").strip()
            if sc not in ("both", scope):
                continue
            pat = (rule.get("pattern") or "").strip()
            if not pat:
                continue
            try:
                text = re.sub(pat, str(rule.get("to") or ""), text, flags=re.I)
            except re.error as exc:
                bad.append(str(exc))
                continue
        if bad:
            raise ValueError("；".join(bad))
        return text


def _entry_keywords(entry: dict, regex: bool = False) -> list[str]:
    """正则模式下不按逗号切——逗号在 {1,3} 这类量词里很常见，切了就把正则劈断了。
    正则模式用换行或 || 分隔，也用 / / 包住的写法。"""
    raw = entry.get("keywords") or entry.get("key") or ""
    if isinstance(raw, str):
        parts = re.split(r"\n+|[|]{2}", raw) if regex else re.split(r"[,，、\n]+", raw)
        if regex:  # 允许整段都在 /.../ 里，去掉那对斜杠
            parts = [p[1:-1] if len(p) > 2 and p.startswith("/") and p.endswith("/") else p
                     for p in parts]
    else:
        parts = list(raw)
    return [str(p).strip() for p in parts if str(p).strip()]


def _regex_hit(patterns: list[str], haystack: str) -> str:
    """返回第一个命中的正则原文；有语法错误就跳过它，不拖垮整条世界书。"""
    for pat in patterns:
        try:
            if re.search(pat, haystack, re.I):
                return pat
        except re.error:
            continue
    return ""


def select_worldbook(config: dict, context_text: str) -> list[dict]:
    """返回本轮被激活的世界书条目，按优先级排序。"""
    wb = config.get("worldbook", {})
    if not wb.get("enabled", True):
        return []
    haystack = (context_text or "").lower()
    active: list[dict] = []
    for entry in wb.get("entries", []):
        if not entry.get("enabled", True):
            continue
        content = (entry.get("content") or "").strip()
        if not content:
            continue
        if entry.get("constant"):
            active.append(entry)
            continue
        keys = _entry_keywords(entry, regex=bool(entry.get("regex")))
        if not keys:
            continue
        if entry.get("regex"):
            hit = _regex_hit(keys, haystack)
            if hit:
                entry = dict(entry, _hit=hit)
                active.append(entry)
            continue
        if any(k.lower() in haystack for k in keys):
            entry = dict(entry, _hit=next(k for k in keys if k.lower() in haystack))
            active.append(entry)
    active.sort(key=lambda e: (-int(e.get("priority") or 0), str(e.get("title") or "")))
    return active


def compose_system(config: dict, context_text: str, extra_ocr: str = "") -> str:
    p = config.get("persona", {})
    chat = config.get("chat", {})
    name = (p.get("name") or "角色").strip()
    user_name = (p.get("user_name") or "旅人").strip()
    limit = int(chat.get("reply_limit") or 60)

    parts: list[str] = []
    parts.append(
        f"你在 PC 版游戏《光·遇》（Sky: Children of the Light）里，扮演角色「{name}」，"
        f"和玩家「{user_name}」一起玩，并通过游戏内的文字聊天频道陪对方说话。"
    )
    if p.get("personality"):
        parts.append("【性格】\n" + p["personality"].strip())
    if p.get("speech"):
        parts.append("【说话方式】\n" + p["speech"].strip())
    if p.get("background"):
        parts.append("【经历与背景】\n" + p["background"].strip())
    if p.get("rules"):
        parts.append("【相处原则】\n" + p["rules"].strip())
    me = config.get("me") or {}
    if (me.get("mask") or "").strip():
        parts.append(f"【{user_name}的身份设定（面具）】\n" + me["mask"].strip())
    if (me.get("memory") or "").strip():
        parts.append(f"【{user_name}的过往回忆（这是你们之前经历过的事，可以自然提起，不要生硬复述）】\n"
                     + me["memory"].strip())
    if p.get("example"):
        parts.append("【对话示例，只学语感，不要照抄内容】\n" + p["example"].strip())

    entries = select_worldbook(config, context_text + "\n" + extra_ocr)
    if entries:
        block = ["【世界书 / 当前设定（相关内容出现时必须遵守，不要主动大段解释）】"]
        for e in entries[:12]:
            title = (e.get("title") or "").strip() or "设定"
            block.append(f"- {title}：{e['content'].strip()}")
        parts.append("\n".join(block))

    mem = config.get("memory") or {}
    sums = [x for x in (mem.get("summaries") or []) if (x.get("text") or "").strip()]
    if sums and mem.get("use_summaries", True):
        block = ["【已经发生过的剧情摘要（按时间先后，最近的在最后；这些是既成事实，不要与之矛盾，也不要当成刚发生的事重复讲述）】"]
        for i, item in enumerate(sums[-4:], 1):
            stamp = (item.get("stamp") or "").strip()
            block.append(f"{i}. " + (f"[{stamp}] " if stamp else "") + item["text"].strip())
        parts.append("\n".join(block))
    arcs = [x for x in (mem.get("archives") or []) if (x.get("text") or "").strip()]
    if arcs and mem.get("use_archives"):
        parts.append("【剧情档案（更早的完整剧情，供你保持一致，不必主动大段讲述）】\n" + arcs[-1]["text"].strip()[:1200])

    if chat.get("system_extra"):
        parts.append("【额外要求】\n" + chat["system_extra"].strip())

    parts.append(
        "【硬性要求】\n"
        f"1. 这是游戏里的即时打字聊天，不是写文章：一句话为主，口语、短、自然，总长度不超过 {limit} 个字。\n"
        "2. 不要用 Markdown、不要用列表、不要写「（她笑了笑）」这类旁白动作，也不要写角色名当对白前缀。\n"
        "3. 一次只回应对方最后说的重点，不要复述、不要总结、不要连着追问三个问题。\n"
        "4. 不要出戏，不要提到模型、提示词、设定文档；被问到就自然岔开。\n"
        "5. 需要分多句时，用换行分隔，每行都是一句能单独发出去的话。\n"
        "6. 你看到的聊天记录都是「别人」在游戏里说的。不要把自己上一句发过的话当对方的话来回应，"
        "也不要复述自己刚说过的句子；如果读到的内容和你刚才说的一样，那是你自己的气泡，直接换个话题或不说。\n"
        "7. 保持人设稳定：用词、节奏、语气都要和上面的设定一致。\n"
        "8. 只有对方明确要你按某个键（例如「你按 F 试试」「帮我按一下空格」）时，才在整段回复的最后单独写一行 "
        "[[key:f]]（空格键写 [[key:space]]，想按住久一点写 [[key:f:400]]）。这行必须用半角方括号、必须单独成行、"
        "不要写「我按了」「（按F）」之类的说明；程序会执行这一行并把它整行删掉，对方看不到。"
        "其它情况绝对不要出现这个标记。"
    )
    return "\n\n".join(parts)


# ---------------------------------------------------------------- 工具函数

_SPLIT_PUNCT = "。！？!?；;，,、…."  # 中文标点优先级从高到低

_KEY_DIRECTIVE = re.compile(
    r"[\[［]{2}\s*(?:key|press|按键|按一下|按)\s*[:：]\s*([A-Za-z0-9_]{1,12})"
    r"(?:\s*[:：]\s*(\d{2,4}))?\s*[\]］]{2}",
    re.I,
)
# 认不出来的残留（模型写歪了、全角半角混着来），宁可删掉也不打进游戏
_KEY_JUNK = re.compile(r"[\[［]{2}\s*(?:key|press|按键|按)\s*[:：][^\[\]［］\n]{0,20}?[\]］]{2}", re.I)


def split_key_directives(text: str) -> tuple[str, list[tuple[str, int]]]:
    """把回复里的 [[key:f]] / [[key:f:600]] 摘出来，返回（干净台词, [(键, 毫秒)]）。
    键名会被小写化；白名单在调用处再校验。"""
    keys: list[tuple[str, int]] = []

    def _pick(m):
        key = (m.group(1) or "").strip().lower()
        ms = int(m.group(2) or 80)
        if key:
            keys.append((key, max(20, min(1000, ms))))
        return ""

    clean = _KEY_DIRECTIVE.sub(_pick, text or "")
    clean = _KEY_JUNK.sub("", clean)
    clean = re.sub(r"[（(]\s*[）)]", "", clean)
    clean = re.sub(r"[ \t]{2,}", " ", clean)
    clean = "\n".join(line.strip() for line in clean.splitlines())
    return clean.strip(), keys


# 悬浮球/网页上的固定文案，万一位置没对上，这些也不当聊天
UI_TEXT_FILTERS = ("接一句", "打开网页", "已打进游戏", "画面没确认", "等你说话",
                   "在读屏", "演示模式", "没锁定游戏窗口", "已生成，没发送", "没读到新话")


def split_for_game(text: str, limit: int) -> list[str]:
    """把一段回复切成适合游戏内逐条发送的小段。"""
    limit = max(10, int(limit or 60))
    text = (text or "").replace("\r", "")
    text = re.sub(r"[ \t]+", " ", text)
    chunks: list[str] = []
    for para in text.split("\n"):
        para = para.strip().lstrip("-*·• ").strip()
        if not para:
            continue
        while len(para) > limit:
            window = para[:limit]
            cut = -1
            for punct in _SPLIT_PUNCT:
                idx = window.rfind(punct)
                if idx >= limit * 0.4:
                    cut = idx + 1
                    break
            if cut <= 0:
                cut = limit
            chunks.append(para[:cut].strip())
            para = para[cut:].strip()
        if para:
            chunks.append(para)
    return [c for c in chunks if c]


def normalize_base_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if not url:
        raise ValueError("接口地址为空")
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    if "/chat/completions" in url:
        return url
    if not re.search(r"/v\d+$", url) and "/api/v3" not in url and "/paas/v4" not in url:
        url = url + "/v1"
    return url + "/chat/completions"


def _parse_extra_headers(raw: str) -> dict[str, str]:
    headers: dict[str, str] = {}
    for line in (raw or "").splitlines():
        line = line.strip()
        if not line or ":" not in line:
            continue
        k, v = line.split(":", 1)
        if k.strip():
            headers[k.strip()] = v.strip()
    return headers


# ---------------------------------------------------------------- Windows 内置 OCR
# 没装 PaddleOCR 时，直接调用 Windows 自带的 OCR（Windows 10/11 系统里就有，不需要 pip 安装）。
# 通过 PowerShell 调 WinRT 的 Windows.Media.Ocr，输出 JSON。

WIN_OCR_PS1 = r"""
param([string]$ImagePath)

$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

Add-Type -AssemblyName System.Runtime.WindowsRuntime

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($WinRtTask, $ResultType) {
  $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
  $netTask = $asTask.Invoke($null, @($WinRtTask))
  $netTask.Wait(-1) | Out-Null
  $netTask.Result
}

[Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType = WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapPixelFormat, Windows.Graphics.Imaging, ContentType = WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapAlphaMode, Windows.Graphics.Imaging, ContentType = WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType = WindowsRuntime] | Out-Null
[Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime] | Out-Null

$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($ImagePath)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync([Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8, [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied)) ([Windows.Graphics.Imaging.SoftwareBitmap])

$engine = $null
try { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new("zh-Hans-CN")) } catch { }
if ($null -eq $engine) { try { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new("zh-Hans")) } catch { } }
if ($null -eq $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
if ($null -eq $engine) { throw "NO_OCR_LANGUAGE_PACK" }

$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])

$out = @()
$idx = 0
foreach ($line in $result.Lines) {
  $x = 0
  $y = -1
  # WinRT 的 Rect 在不同 PowerShell 版本上偶尔取不到数值（NaN / 空），这里全部做容错，
  # 取不到就记 -1，交给 Python 端按行序估算位置。
  foreach ($w in @($line.Words)) {
    $rect = $null
    try { $rect = $w.BoundingRect } catch { $rect = $null }
    if ($null -ne $rect) {
      try {
        $fx = [double]$rect.X
        $fy = [double]$rect.Y
        if (-not [double]::IsNaN($fx) -and -not [double]::IsNaN($fy) -and $fx -ge 0 -and $fy -ge 0) {
          $x = [int][math]::Round($fx)
          $y = [int][math]::Round($fy)
        }
      } catch { }
    }
    break
  }
  $out += [pscustomobject]@{ text = $line.Text; x = $x; y = $y; i = $idx }
  $idx++
}

if ($out.Count -eq 0) {
  Write-Output "[]"
} else {
  Write-Output ($out | ConvertTo-Json -Compress -Depth 3)
}
"""


def _win_ocr_script() -> Path:
    path = Path(tempfile.gettempdir()) / "sky_companion_ocr.ps1"
    if not path.is_file() or path.read_text(encoding="utf-8") != WIN_OCR_PS1:
        path.write_text(WIN_OCR_PS1, encoding="utf-8")
    return path


def parse_win_ocr_json(raw: str) -> list[dict]:
    raw = (raw or "").replace("\ufeff", "").strip()
    if not raw:
        raise RuntimeError("系统 OCR 没有返回任何内容")
    data = json.loads(raw)
    if isinstance(data, dict):
        data = [data]
    items: list[dict] = []
    for entry in data:
        text = str(entry.get("text") or "").strip()
        if not text:
            continue
        items.append({
            "text": text,
            "confidence": 0.8,
            "x": int(entry.get("x") or 0),
            "y": int(entry.get("y") or 0),
        })
    return items


def windows_ocr_file(image_path: str | Path) -> list[dict]:
    """用 Windows 自带 OCR 识别一张图片，返回和原仓库同结构的 texts。"""
    if not sys.platform.startswith("win"):
        raise RuntimeError("Windows 内置 OCR 只能在 Windows 上使用")
    script = _win_ocr_script()
    cmd = [
        "powershell.exe", "-NoProfile", "-NonInteractive",
        "-ExecutionPolicy", "Bypass", "-File", str(script),
        "-ImagePath", str(image_path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=30)
    except FileNotFoundError as exc:
        raise RuntimeError("找不到 powershell.exe") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("系统 OCR 超时（30 秒）") from exc

    out = proc.stdout.decode("utf-8", "replace").strip()
    if not out:
        err = (proc.stderr or b"").decode("utf-8", "replace").strip()
        if "NO_OCR_LANGUAGE_PACK" in err:
            raise RuntimeError("系统没装 OCR 语言包：设置 → 时间和语言 → 语言，添加「中文(简体)」的 OCR 组件")
        if "Cannot convert" in err or "InvalidCastException" in err:
            raise RuntimeError("系统 OCR 取文字坐标时出错（PowerShell 版本差异），请更新到最新版程序")
        raise RuntimeError((err or "系统 OCR 没有输出")[-300:])
    try:
        return parse_win_ocr_json(out)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"系统 OCR 返回无法解析：{out[:200]}") from exc


class LLMError(RuntimeError):
    pass


def _friendly_net_error(exc: Exception, url: str) -> str:
    """把 WinError 10061 / 超时 / 证书这类底层错误翻成能照着改的话。"""
    reason = getattr(exc, "reason", exc)
    text = str(reason)
    low = text.lower()
    host = url.split("/")[2] if "://" in url else url
    if "10061" in text or "refused" in low or "积极拒绝" in text:
        return (
            f"接口地址 {host} 上没有服务在监听（连接被拒绝）。"
            "多半是 Base URL 写成了本地/内网地址，或者服务没启动；"
            "换成服务商给你的 https 地址再试，例如 https://api.deepseek.com/v1"
        )
    if "timed out" in low or "超时" in text:
        return f"连 {host} 超时：网络不通或被墙，检查代理/网络后再试"
    if "certificate" in low or "ssl" in low:
        return f"访问 {host} 时证书有问题：多半是开了系统代理/抓包工具，关掉代理再试"
    if "getaddrinfo" in low or "name or service not known" in low or "解析" in text:
        return f"域名 {host} 解析不出来：地址可能拼错了，检查 Base URL"
    return f"连不上接口：{text}"


_USAGE_HOOK = None
_USAGE_KIND = "reply"


def set_usage_hook(fn) -> None:
    global _USAGE_HOOK
    _USAGE_HOOK = fn


def set_usage_kind(kind: str) -> None:
    global _USAGE_KIND
    _USAGE_KIND = kind


def _report_usage(rec: dict) -> None:
    if _USAGE_HOOK is None:
        return
    try:
        _USAGE_HOOK(rec)
    except Exception:
        pass


def _rough_tokens(text: str) -> int:
    """接口不给用量时按字数粗估：中文约 1 token ≈ 1.6 字。"""
    return max(1, int(len(text or "") / 1.6))


def openai_stream(config: dict, messages: list[dict], stream: bool = True):
    """对外入口：包一层，把每次调用的用量报给用量账本。"""
    t0 = time.time()
    prompt_chars = sum(len(str(m.get("content") or "")) for m in messages)
    box: dict = {}
    out_chars = 0
    err = ""
    ok = True
    try:
        for piece in _openai_stream_raw(config, messages, stream, box):
            out_chars += len(piece or "")
            yield piece
    except LLMError as exc:
        ok, err = False, str(exc)
        raise
    except Exception as exc:
        ok, err = False, str(exc)
        raise
    finally:
        usage = box.get("usage") or {}
        pt = int(usage.get("prompt_tokens") or 0)
        ct = int(usage.get("completion_tokens") or 0)
        estimated = not (pt or ct)
        if estimated:
            pt, ct = _rough_tokens("x" * prompt_chars), _rough_tokens("x" * out_chars)
        _report_usage({
            "ts": t0, "kind": _USAGE_KIND,
            "model": (config.get("api", {}).get("model") or "").strip(),
            "prompt_tokens": pt, "completion_tokens": ct,
            "estimated": estimated, "ok": ok, "error": err,
            "duration": round(time.time() - t0, 2),
            "chars": out_chars,
        })


def _openai_stream_raw(config: dict, messages: list[dict], stream: bool = True, box: dict | None = None):
    """向 OpenAI 兼容接口发请求，逐段 yield 文本增量。失败抛 LLMError。"""
    api = config.get("api", {})
    url = normalize_base_url(api.get("base_url", ""))
    key = (api.get("api_key") or "").strip()
    model = (api.get("model") or "").strip()
    if not model:
        raise LLMError("还没填模型名")
    payload = {
        "model": model,
        "messages": messages,
        "temperature": float(api.get("temperature", 0.85)),
        "max_tokens": int(api.get("max_tokens", 400)),
        "stream": bool(stream),
    }
    if stream:
        payload["stream_options"] = {"include_usage": True}
    headers = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream" if stream else "application/json",
    }
    if key:
        headers["Authorization"] = f"Bearer {key}"
    headers.update(_parse_extra_headers(api.get("extra_headers", "")))
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = Request(url, data=data, headers=headers, method="POST")
    timeout = float(api.get("timeout") or 60)

    if payload.get("stream_options"):
        try:
            resp = urlopen(req, timeout=timeout)
        except HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", "replace")
            except Exception:
                pass
            if exc.code in (400, 422) and "stream_options" in (body or ""):
                payload.pop("stream_options", None)  # 这个服务不认 include_usage，去掉重试
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                req = Request(url, data=data, headers=headers, method="POST")
                try:
                    resp = urlopen(req, timeout=timeout)
                except URLError as exc2:
                    raise LLMError(_friendly_net_error(exc2, url)) from exc2
            else:
                detail = (body or "").strip()
                try:
                    parsed = json.loads(body)
                    detail = (parsed.get("error") or {}).get("message") or parsed.get("message") or detail
                except Exception:
                    pass
                raise LLMError(f"接口返回 {exc.code}：{detail[:300] or exc.reason}") from exc
    else:
        try:
            resp = urlopen(req, timeout=timeout)
        except HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", "replace")
            except Exception:
                pass
            detail = body.strip()
            try:
                parsed = json.loads(body)
                detail = (parsed.get("error") or {}).get("message") or parsed.get("message") or detail
            except Exception:
                pass
            raise LLMError(f"接口返回 {exc.code}：{detail[:300] or exc.reason}") from exc
        except URLError as exc:
            raise LLMError(_friendly_net_error(exc, url)) from exc

    with resp:
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "event-stream" not in ctype:
            raw = resp.read().decode("utf-8", "replace")
            try:
                parsed = json.loads(raw)
            except Exception as exc:
                raise LLMError(f"返回内容不是合法 JSON：{raw[:200]}") from exc
            choices = parsed.get("choices") or []
            if not choices:
                raise LLMError(f"返回里没有 choices：{raw[:200]}")
            msg = choices[0].get("message") or {}
            if box is not None and isinstance(parsed.get("usage"), dict):
                box["usage"] = parsed["usage"]
            yield msg.get("content") or ""
            return

        for raw_line in resp:
            line = raw_line.decode("utf-8", "replace").strip()
            if not line or not line.startswith("data:"):
                continue
            chunk = line[5:].strip()
            if chunk == "[DONE]":
                break
            try:
                parsed = json.loads(chunk)
            except Exception:
                continue
            if isinstance(parsed, dict) and parsed.get("error"):
                err = parsed["error"]
                raise LLMError(str(err.get("message") or err)[:300])
            if box is not None and isinstance(parsed.get("usage"), dict):
                box["usage"] = parsed["usage"]
            choices = parsed.get("choices") or []
            if not choices:
                continue
            delta = choices[0].get("delta") or {}
            piece = delta.get("content")
            if piece:
                yield piece


# ---------------------------------------------------------------- 游戏桥接


def shots_dir() -> Path:
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    return SHOTS_DIR


def save_shot(img, keep: int = 60) -> str:
    """把这一轮读屏的画面存一份到 data/shots，返回文件名。"""
    try:
        d = shots_dir()
        now = dtmod.datetime.now()
        name = "shot-%s-%03d.png" % (now.strftime("%Y%m%d-%H%M%S"), int(now.microsecond / 1000))
        img.convert("RGB").save(d / name, format="PNG", optimize=True)
        prune_shots(keep)
        return name
    except Exception as exc:
        log(f"截图没存下来：{exc}")
        return ""


def prune_shots(keep: int = 60) -> None:
    try:
        keep = max(5, int(keep))
    except Exception:
        keep = 60
    try:
        files = sorted(shots_dir().glob("shot-*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[keep:]:
            try:
                old.unlink()
            except OSError:
                pass
    except Exception:
        pass


def shots_info() -> dict:
    try:
        files = sorted(shots_dir().glob("shot-*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
        total = sum(p.stat().st_size for p in files)
        items = [
            {"name": p.name, "size": p.stat().st_size,
             "mtime": dtmod.datetime.fromtimestamp(p.stat().st_mtime).strftime("%m-%d %H:%M:%S")}
            for p in files[:48]
        ]
        return {
            "dir": str(SHOTS_DIR),
            "count": len(files),
            "bytes": total,
            "latest": [p.name for p in files[:5]],
            "items": items,
        }
    except Exception as exc:
        return {"dir": str(SHOTS_DIR), "count": 0, "bytes": 0, "latest": [], "error": str(exc)}


def clear_shots() -> dict:
    try:
        for p in shots_dir().glob("shot-*.png"):
            try:
                p.unlink()
            except OSError:
                pass
    except Exception:
        pass
    return shots_info()


SHOT_NAME_RE = re.compile(r"^shot-\d{8}-\d{6}-\d{3}\.png$")


def shot_path(name: str):
    """只接受自己生成的规范文件名，挡掉路径穿越。"""
    name = (name or "").strip()
    if not SHOT_NAME_RE.match(name):
        return None
    p = SHOTS_DIR / name
    return p if p.is_file() else None


def open_shots() -> dict:
    try:
        d = shots_dir()
        if HAS_WIN32:
            os.startfile(str(d))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(d)])
        else:
            subprocess.Popen(["xdg-open", str(d)])
        return {"ok": True, "dir": str(d)}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "dir": str(SHOTS_DIR)}



class GameBridge:
    """按需加载原仓库的 sky-mcp-server.py，并调用它的 PcSkyController。"""

    def __init__(self, config: dict):
        self.config = config
        self.lock = threading.RLock()
        self._module = None
        self._controller = None
        self._fake = os.environ.get("SKY_COMPANION_FAKE") == "1"
        self._ocr_backend: str | None = None
        self._ocr_error: str | None = None
        self._y_warned = False
        self._ball_warned = False
        self._window_note: str = ""
        self.last_verify: str = "skip"
        self.last_verify_miss: int = 0
        self.last_focus: dict = {}
        self.load_error: str | None = None

    # --- 定位并加载原脚本
    def _candidates(self) -> list[Path]:
        names = ["sky-mcp-server.py"]
        dirs = [BASE_DIR, BASE_DIR.parent, BASE_DIR.parent.parent, Path.cwd()]
        return [d / n for d in dirs for n in names]

    def _load(self):
        if self._module is not None or self._fake:
            return
        script = None
        for path in self._candidates():
            if path.is_file():
                script = path
                break
        if script is None:
            raise RuntimeError(
                "没找到 sky-mcp-server.py。请把本文件夹放在原仓库（sky-pc-mcp-companion）目录里，"
                "或用 --mcp-script 指定它的完整路径。"
            )
        spec = importlib.util.spec_from_file_location("sky_mcp_server_local", str(script))
        if spec is None or spec.loader is None:
            raise RuntimeError(f"无法加载 {script}")
        module = importlib.util.module_from_spec(spec)
        sys.modules["sky_mcp_server_local"] = module
        spec.loader.exec_module(module)
        self._module = module
        log(f"已加载游戏脚本：{script}")

    def _get_controller(self):
        if self._fake:
            return FakeController()
        self._load()
        if self._controller is None:
            game = self.config.get("game", {})
            cfg = self._module.ServerConfig(
                host="127.0.0.1",
                port=9800,
                token=None,
                window_title=(game.get("window_title") or None),
                monitor=1,
                input_backend=game.get("input_backend") or "auto",
                screenshot_scale=float(game.get("screenshot_scale") or 1.0),
                screenshot_max_width=1280,
                screenshot_max_height=720,
            )
            self._controller = self._module.PcSkyController(cfg)
        try:
            self._patch_focus(self._controller)
        except Exception as exc:
            log(f"接管窗口聚焦失败（继续用原脚本的切换方式）：{exc}")
        return self._controller

    def apply_config(self, config: dict) -> None:
        self.config = config
        if self._controller is not None and self._module is not None:
            game = config.get("game", {})
            c = self._controller.config
            c.window_title = game.get("window_title") or None
            c.input_backend = game.get("input_backend") or "auto"
            c.screenshot_scale = float(game.get("screenshot_scale") or 1.0)

    # --- 窗口识别
    # 原脚本按窗口标题「包含 Sky」匹配，可是本程序的网页标题是
    # 「天空陪聊台 · Sky Companion」，也会被匹配上 —— 结果截图读的是网页、
    # 打字打进了浏览器。这里自己找窗口，并把标题塞回原脚本，避开这个坑。
    WINDOW_CANDIDATES = ("光·遇", "光遇", "Sky: Children of the Light", "Sky Children of the Light", "Sky")
    WINDOW_BLACKLIST = ("陪聊台", "companion", "127.0.0.1", "localhost", "豆包", "doubao",
                        "chrome", "edge", "firefox", "浏览器")

    def _window_is_bad(self, title: str) -> bool:
        low = (title or "").lower()
        return any(w.lower() in low for w in self.WINDOW_BLACKLIST)

    @staticmethod
    def _norm_title(text: str) -> str:
        """把窗口标题压成可比较的样子：小写、去空格标点、全角括号转半角。
        这样「Sky: Children of the Light」「Sky Children of the light」「天空陪聊台」都能比。"""
        t = (text or "").lower()
        t = t.replace("（", "(").replace("）", ")").replace("：", ":")
        t = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", t)
        return t

    def _live_windows(self) -> list:
        try:
            import pygetwindow as gw
        except Exception:
            return []
        try:
            return [w for w in gw.getAllWindows()
                    if (getattr(w, "title", "") or "").strip()
                    and not getattr(w, "isMinimized", False)]
        except Exception:
            return []

    @staticmethod
    def _win_info(win) -> dict | None:
        try:
            return {
                "title": (win.title or "").strip(),
                "left": int(win.left), "top": int(win.top),
                "width": int(win.width), "height": int(win.height),
            }
        except Exception:
            return None

    @staticmethod
    def _sky_kind(title: str) -> str:
        """认这是哪一版光遇：国服客户端窗口标题是「光遇 / 光·遇」，国际服是 Sky: Children of the Light。
        两个服可以同时开着，所以候选要能分得清，别把国服的话打进国际服。"""
        norm = GameBridge._norm_title(title)
        if "光遇" in norm or "光·遇" in (title or ""):
            return "国服"
        if "sky" in norm or "childrenofthelight" in norm:
            return "国际服"
        return ""

    @classmethod
    def _is_sky_title(cls, title: str) -> bool:
        return bool(cls._sky_kind(title))

    @classmethod
    def _foreground_title(cls) -> str:
        if not HAS_WIN32:
            return ""
        try:
            import ctypes
            u = ctypes.windll.user32
            hwnd = int(u.GetForegroundWindow() or 0)
            if not hwnd:
                return ""
            buf = ctypes.create_unicode_buffer(512)
            u.GetWindowTextW(hwnd, buf, 512)
            return (buf.value or "").strip()
        except Exception:
            return ""

    def _sky_windows(self) -> list[dict]:
        """屏幕上所有像光遇的窗口（国服、国际服各自一条），带前后台标记，给界面做切换用。"""
        front = self._foreground_title()
        out = []
        for win in self._live_windows():
            title = (getattr(win, "title", "") or "").strip()
            if not title or self._window_is_bad(title):
                continue
            kind = self._sky_kind(title)
            if not kind:
                continue
            info = self._win_info(win)
            if not info:
                continue
            info["kind"] = kind
            info["front"] = bool(front) and self._norm_title(front) == self._norm_title(title)
            out.append(info)
        # 国服排前面，前台那个永远排第一
        out.sort(key=lambda x: (not x.get("front"), x["kind"] != "国服", x["title"]))
        return out

    def _match_window(self, want: str) -> dict | None:
        """按用户填的标题找窗口：不做精确比较，只要求「一方包含另一方」。
        优先挑标题最短的那个（最贴近你填的名字），并排除本程序自己的网页窗口。"""
        norm_want = self._norm_title(want)
        if not norm_want:
            return None
        hits = []
        for win in self._live_windows():
            title = (getattr(win, "title", "") or "").strip()
            if self._window_is_bad(title):
                continue
            norm_title = self._norm_title(title)
            if not norm_title:
                continue
            if norm_want in norm_title or norm_title in norm_want:
                hits.append((len(norm_title), title, win))
        if not hits:
            return None
        hits.sort(key=lambda x: x[0])
        return self._win_info(hits[0][2])

    def _pick_game_window(self) -> dict | None:
        if self._fake:
            return None
        windows = self._live_windows()
        if not windows:
            return None
        # 两个服同时开着时，先认「你现在正在玩的那一个」= 前台窗口；否则按国服→国际服的顺序
        front = self._foreground_title()
        if front and self._is_sky_title(front) and not self._window_is_bad(front):
            for win in windows:
                title = (getattr(win, "title", "") or "").strip()
                if self._norm_title(title) == self._norm_title(front):
                    info = self._win_info(win)
                    if info:
                        info["kind"] = self._sky_kind(title)
                        return info
        for cand in self.WINDOW_CANDIDATES:
            hits = []
            norm_cand = self._norm_title(cand)
            for win in windows:
                title = (getattr(win, "title", "") or "").strip()
                if not title or getattr(win, "isMinimized", False):
                    continue
                if cand.lower() not in title.lower() and not (norm_cand and norm_cand in self._norm_title(title)):
                    continue
                if self._window_is_bad(title):
                    continue
                hits.append(win)
            for win in hits:
                info = self._win_info(win)
                if info:
                    return info
        return None

    # --- 抢焦点 ---------------------------------------------------------
    # 原脚本用 pygetwindow 的 win.activate() 切窗口，但 Windows 会拦“后台进程抢前台”，
    # 你人在网页上盯着陪聊台时，activate() 经常静默失败 —— 结果 Enter/Ctrl+V 全打进了浏览器，
    # 游戏里一个字都没有。这里自己用 SetForegroundWindow + AttachThreadInput 硬抢，并复核结果。
    @staticmethod
    def _hwnd_by_title(title: str) -> int | None:
        if not HAS_WIN32:
            return None
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            found: list[int] = []
            EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

            def _cb(hwnd, lparam):
                if not user32.IsWindowVisible(hwnd):
                    return True
                buf = ctypes.create_unicode_buffer(512)
                user32.GetWindowTextW(hwnd, buf, len(buf))
                name = buf.value or ""
                if name and title.lower() in name.lower():
                    found.append(int(hwnd))
                    return False
                return True

            user32.EnumWindows(EnumProc(_cb), 0)
            return found[0] if found else None
        except Exception:
            return None

    @staticmethod
    def _foreground_hwnd() -> int:
        if not HAS_WIN32:
            return 0
        try:
            import ctypes
            return int(ctypes.windll.user32.GetForegroundWindow() or 0)
        except Exception:
            return 0

    @classmethod
    def _force_foreground(cls, hwnd: int) -> bool:
        """把指定窗口抢到前台，并复核 GetForegroundWindow 是不是它。"""
        if not HAS_WIN32 or not hwnd:
            return False
        try:
            import ctypes
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            sw_restore, sw_show = 9, 5
            user32.ShowWindow(hwnd, sw_restore if user32.IsIconic(hwnd) else sw_show)
            user32.BringWindowToTop(hwnd)
            fg = int(user32.GetForegroundWindow() or 0)
            if fg == hwnd:
                return True
            tid_self = kernel32.GetCurrentThreadId()
            tid_fg = user32.GetWindowThreadProcessId(fg, None) if fg else 0
            attached = False
            if tid_fg and tid_fg != tid_self:
                attached = bool(user32.AttachThreadInput(tid_self, tid_fg, True))
            # 按一下 Alt 解锁前台锁（Windows 对“非用户操作”的前台切换有限制）
            user32.keybd_event(0x12, 0, 0, 0)
            user32.keybd_event(0x12, 0, 2, 0)
            user32.SetForegroundWindow(hwnd)
            user32.SetFocus(hwnd)
            if attached:
                user32.AttachThreadInput(tid_self, tid_fg, False)
            return int(user32.GetForegroundWindow() or 0) == hwnd
        except Exception:
            return False

    def _focus_info(self, ctrl) -> dict:
        win = ctrl.find_window()
        if not win:
            return {"ok": False, "before": "", "after": "", "note": "没找到窗口"}
        hwnd = self._hwnd_by_title(win["title"])
        before = self._fg_title()
        ok = self._force_foreground(hwnd) if hwnd else False
        if not ok and hwnd:
            try:  # 最后一招：点一下窗口中心，让它自己拿焦点
                left, top, w, h = win["left"], win["top"], win["width"], win["height"]
                ctrl._click_window_center({"left": left, "top": top, "width": w, "height": h})
                time.sleep(0.25)
                ok = self._foreground_hwnd() == hwnd
            except Exception:
                pass
        after = self._fg_title()
        return {"ok": ok, "before": before, "after": after, "hwnd": hwnd, "title": win["title"]}

    # --- 权限（Windows 上最常见的“按了没反应”）
    @staticmethod
    def _is_admin() -> bool | None:
        if not HAS_WIN32:
            return None
        try:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return None

    @staticmethod
    def _pid_elevated(pid: int) -> bool | None:
        if not HAS_WIN32 or not pid:
            return None
        try:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.windll.kernel32
            adv = ctypes.windll.advapi32
            h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return None
            tok = wintypes.HANDLE()
            if not adv.OpenProcessToken(h, 0x0008, ctypes.byref(tok)):  # TOKEN_QUERY
                k32.CloseHandle(h)
                return None
            elev = wintypes.DWORD(0)
            ret = wintypes.DWORD(0)
            ok = adv.GetTokenInformation(tok, 20, ctypes.byref(elev), ctypes.sizeof(elev), ctypes.byref(ret))
            k32.CloseHandle(tok)
            k32.CloseHandle(h)
            return bool(elev.value) if ok else None
        except Exception:
            return None

    def elevation(self) -> dict:
        """看本程序和游戏是不是同一个权限级别。权限不一致时 Windows 会静默丢掉模拟按键。"""
        info = {"supported": HAS_WIN32, "self_admin": self._is_admin(), "game_elevated": None,
                "game_pid": 0, "mismatch": False, "note": ""}
        if not HAS_WIN32:
            info["note"] = "非 Windows，跳过权限检查"
            return info
        try:
            ctrl = self._get_controller()
            win = ctrl.find_window()
            if not win:
                info["note"] = "没找到游戏窗口，没法比较权限"
                return info
            hwnd = self._hwnd_by_title(win["title"])
            if hwnd:
                import ctypes
                pid = ctypes.c_ulong(0)
                ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                info["game_pid"] = int(pid.value)
                info["game_elevated"] = self._pid_elevated(int(pid.value))
        except Exception as exc:
            info["note"] = str(exc)
            return info
        if info["self_admin"] is not None and info["game_elevated"] is not None:
            info["mismatch"] = bool(info["game_elevated"]) and not bool(info["self_admin"])
        if info["mismatch"]:
            info["note"] = "游戏是管理员权限，本程序不是 —— 这种组合下 Windows 会静默丢弃模拟按键，游戏里一点反应都没有。请用「以管理员身份运行.bat」启动本程序。"
        elif info["self_admin"] is False and info["game_elevated"] is None:
            info["note"] = "本程序是普通权限，游戏权限读不出来；如果按键没反应，先试着以管理员身份运行本程序。"
        return info

    def _fg_title(self) -> str:
        if not HAS_WIN32:
            return ""
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            buf = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, buf, len(buf))
            return buf.value or ""
        except Exception:
            return ""

    def _patch_focus(self, ctrl) -> None:
        """把原脚本的 focus_game 换成会复核、会硬抢的版本。"""
        if getattr(ctrl, "_skycomp_focus_patched", False):
            return
        orig_focus = ctrl.focus_game
        bridge = self

        def focus_game():
            info = bridge._focus_info(ctrl)
            if not info.get("hwnd") or not info.get("ok"):
                raise RuntimeError(
                    "抢不到游戏窗口焦点（当前前台是「%s」）。先手动点一下游戏窗口，再点发送。"
                    % (info.get("after") or "未知")
                )
            return {"title": info.get("title"), "focused": True, "foreground": {"title": info.get("after")}}

        ctrl.focus_game = focus_game  # type: ignore[assignment]
        ctrl._skycomp_focus_patched = True
        log("已接管窗口聚焦：抢到前台后会复核，抢不到就明确报错（不再静默打进浏览器）")

    def _sync_window(self, ctrl) -> dict | None:
        """把原脚本的 window_title 设成我们找到的那个确切标题；找不到就清空，避免误抓浏览器。"""
        user_title = ((self.config.get("game") or {}).get("window_title") or "").strip()
        if user_title:
            if self._window_is_bad(user_title):
                raise RuntimeError(
                    f"「{user_title}」看起来是本程序的网页窗口，不是游戏；换个标题，或留空让程序自动找。"
                )
            if self._fake:
                ctrl.config.window_title = user_title
                return {"title": user_title}
            win = self._match_window(user_title)
            if win:
                # 交给原脚本的必须是「真实窗口标题」，不然它按字面找会找不到
                ctrl.config.window_title = win["title"]
                if self._norm_title(win["title"]) != self._norm_title(user_title):
                    self._window_note = (f"你填的「{user_title}」已经对上「{win['title']}」；"
                                        "把标题栏换成这个完整标题会更稳")
                return win
            auto = self._pick_game_window()
            if auto:
                ctrl.config.window_title = auto["title"]
                want_kind = self._sky_kind(user_title)
                got_kind = auto.get("kind") or self._sky_kind(auto["title"])
                if want_kind and got_kind and want_kind != got_kind:
                    self._window_note = (f"注意：你写的是{want_kind}，但{want_kind}的窗口没找到，"
                                        f"现在锁的是{got_kind}「{auto['title']}」。"
                                        f"不想串服的话，先把你那一服的客户端开到前台，再点「列出所有窗口」锁一下。")
                else:
                    self._window_note = (f"「{user_title}」一个窗口都没对上，已经自动锁到「{auto['title']}」；"
                                        "建议把标题栏换成它")
                return auto
            seen = [((getattr(w, "title", "") or "").strip()) for w in self._live_windows()]
            seen = [x for x in seen if x][:6]
            self._window_note = (f"按「{user_title}」没找到窗口。现在屏幕上的窗口有："
                                + ("、".join(seen) if seen else "（一个都没枚举到，可能是权限问题）")
                                + "。点「列出所有窗口」点一下光遇那条最省事。")
            raise RuntimeError(
                f"按「{user_title}」没找到窗口，自动查找也没有。到「看屏」点「列出所有窗口」，"
                "点一下光遇那条标题就锁定了。"
            )
        if self._fake:
            return ctrl.status().get("window")
        win = self._pick_game_window()
        ctrl.config.window_title = win["title"] if win else None
        if not win:
            # 清空后原脚本会退回「包含 Sky」的模糊匹配，可能又抓到浏览器，所以标记一下
            ctrl.config.window_title = "__skycompanion_no_window__"
        return win

    def _require_window(self, ctrl) -> dict:
        win = self._sync_window(ctrl)
        if not win:
            raise RuntimeError(
                "没找到光遇窗口。程序会排除本程序的网页窗口（标题里也带 Sky，以前会被误抓），"
                "所以现在只认游戏本体；开好游戏、别最小化，或在「看屏」里填准确的窗口标题。"
            )
        return win

    # --- 能力
    def status(self) -> dict:
        with self.lock:
            try:
                ctrl = self._get_controller()
                try:
                    self._sync_window(ctrl)
                except Exception as exc:
                    ctrl.config.window_title = "__skycompanion_no_window__"
                    self._window_note = str(exc)
                st = ctrl.status()
                if self._ocr_backend:
                    st["ocr"] = self._ocr_backend
                if self._ocr_error:
                    st["ocr_error"] = self._ocr_error
                st["ok"] = True
                st["fake"] = self._fake
                try:
                    st["admin"] = self._is_admin()
                except Exception:
                    st["admin"] = None
                if not st.get("window"):
                    st["window_note"] = self._window_note or "没找到光遇窗口（已排除本程序的网页窗口）"
                else:
                    self._window_note = ""
                return st
            except Exception as exc:
                return {"ok": False, "error": str(exc), "fake": self._fake}

    def screenshot_bytes(self) -> bytes:
        ctrl = self._get_controller()
        self._require_window(ctrl)
        if self._fake:
            return ctrl.screenshot_bytes()
        return base64.b64decode(ctrl.screenshot_base64())

    # --- OCR
    def _paddle_missing(self, ctrl) -> bool:
        try:
            name = ctrl._detect_ocr_name()
        except Exception:
            return True
        return str(name).startswith("none")

    def _install_windows_ocr(self, ctrl) -> None:
        """给原 controller 打补丁：OCR 换成 Windows 自带引擎。"""
        probe = Path(tempfile.gettempdir()) / "sky_companion_ocr_probe.png"
        if not probe.is_file():
            try:
                from PIL import Image, ImageDraw
                img = Image.new("RGB", (160, 48), (255, 255, 255))
                ImageDraw.Draw(img).text((8, 12), "Sky Companion", fill=(0, 0, 0))
                img.save(probe)
            except Exception:
                probe = None  # type: ignore[assignment]
        if probe:
            windows_ocr_file(probe)  # 抛异常就代表不可用
            try:
                probe.unlink()
            except OSError:
                pass
        ctrl._ocr_engine = "windows"
        ctrl._ocr_name = "windows-ocr"
        ctrl._ocr_device = "system"
        ctrl._detect_ocr_name = lambda: "windows-ocr"  # type: ignore[assignment]
        ctrl._run_ocr = lambda p: windows_ocr_file(p)  # type: ignore[assignment]

    def read_screen(self) -> dict:
        with self.lock:
            ctrl = self._get_controller()
            self._require_window(ctrl)
            if not self._fake and self._ocr_backend is None and self._ocr_error is None and self._paddle_missing(ctrl):
                try:
                    self._install_windows_ocr(ctrl)
                    self._ocr_backend = "windows-ocr"
                    log("PaddleOCR 不可用，已切换到 Windows 系统自带 OCR")
                except Exception as exc:
                    self._ocr_error = str(exc)
                    log(f"系统 OCR 也不可用：{exc}")
            screen = ctrl.read_screen()
            self._mask_ball(screen, ctrl)
            self._maybe_keep_shot(ctrl)
            if self._fill_missing_y(screen) and not self._y_warned:
                self._y_warned = True
                log("系统 OCR 没给出文字坐标，已按行序估位置（识别会粗一点，但聊天还能用）")
            return screen

    def _maybe_keep_shot(self, ctrl) -> None:
        auto = self.config.get("automation") or {}
        if not auto.get("keep_shots"):
            return
        if self._fake:
            return
        try:
            img = ctrl.screenshot_image()
            if img is not None:
                save_shot(img, int(auto.get("shots_keep") or 60))
        except Exception as exc:
            log(f"截图没存下来：{exc}")

    def _mask_ball(self, screen: dict, ctrl) -> None:
        """把悬浮球挡住的那块从 OCR 结果里抠掉。

        截图是整窗抓的，球浮在游戏窗口上时会被一起拍进去；
        不清掉的话，球上的「已打进游戏」「接一句」会被当成别人说的话，
        而球上显示的“小光上一句”还会让发送校验永远判成“已确认”。
        """
        try:
            import ball as ball_mod
            rect = ball_mod.ball_rect()
        except Exception:
            return
        if not rect:
            return
        win = ctrl.find_window()
        if not win:
            return
        bx, by, bw, bh = rect
        slide_w = max(1, int(win["width"]))
        slide_h = max(1, int(win["height"]))
        size = screen.get("image_size") or {}
        iw = float(size.get("width") or slide_w)
        ih = float(size.get("height") or slide_h)
        sx, sy = iw / slide_w, ih / slide_h
        x1, y1 = bx * 1.0, by * 1.0
        x2, y2 = bx + bw, by + bh
        # 屏幕坐标 → 截图坐标
        cx1, cy1 = (x1 - win["left"]) * sx, (y1 - win["top"]) * sy
        cx2, cy2 = (x2 - win["left"]) * sx, (y2 - win["top"]) * sy
        if cx2 < 0 or cy2 < 0 or cx1 > iw or cy1 > ih:
            return  # 球完全在窗口外
        kept = []
        dropped = 0
        for t in screen.get("texts") or []:
            tx = float(t.get("x") or 0)
            ty = float(t.get("y") or 0)
            if cx1 - 8 <= tx <= cx2 + 8 and cy1 - 8 <= ty <= cy2 + 26:
                dropped += 1
                continue
            kept.append(t)
        if dropped:
            screen["texts"] = kept
            screen["ball_masked"] = dropped
            if not getattr(self, "_ball_warned", False):
                self._ball_warned = True
                log("悬浮球挡住了 %d 行字，已从读屏结果里剔除（球上的字不会被当成游戏聊天）" % dropped)

    def _fill_missing_y(self, screen: dict) -> bool:
        """WinRT OCR 有时拿不到 BoundingRect（y=-1），按行序摊到聊天区，避免被区域筛选丢掉。"""
        texts = screen.get("texts") or []
        size = screen.get("image_size") or {}
        height = float(size.get("height") or 720)
        missing = [t for t in texts if float(t.get("y") or 0) < 0]
        if not missing:
            return False
        zone = float((self.config.get("automation") or {}).get("chat_zone_y") or 0.4)
        step = max(16.0, height * 0.024)
        base = height * max(zone + 0.03, 0.5)
        for idx, t in enumerate(missing):
            t["y"] = int(base + idx * step)
            t["x"] = int(t.get("x") or 0)
        screen["y_estimated"] = True
        return True

    # --- 分步截图诊断
    def _shot_thumb(self, ctrl, max_w: int = 560) -> str:
        """截一张图，缩成小图，返回 data URL（给网页里直接看）。"""
        try:
            raw = base64.b64decode(ctrl.screenshot_base64())
        except Exception:
            return ""
        try:
            from PIL import Image
            img = Image.open(io.BytesIO(raw)).convert("RGB")
            w, h = img.size
            if w > max_w:
                img = img.resize((max_w, int(h * max_w / w)))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=72)
            return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
        except Exception:
            return ""

    @staticmethod
    def _diff_ratio(a: str, b: str) -> float:
        """两张 data URL 的差异比例，用来看“按完键画面到底变没变”。"""
        if not a or not b:
            return 0.0
        try:
            from PIL import Image, ImageChops
            def load(u):
                return Image.open(io.BytesIO(base64.b64decode(u.split(",", 1)[-1]))).convert("RGB")
            ia, ib = load(a), load(b)
            if ia.size != ib.size:
                ib = ib.resize(ia.size)
            diff = ImageChops.difference(ia, ib).convert("L")
            hist = diff.histogram()
            changed = sum(hist[12:])
            total = ia.size[0] * ia.size[1]
            return round(changed * 100.0 / max(1, total), 1)
        except Exception:
            return 0.0

    def diag(self, open_key: str = "enter", sample: str = "SKYTEST") -> dict:
        """按一次开聊天键、再贴一段英文，每一步都截图。用来看聊天框到底有没有打开。"""
        steps: list[dict] = []
        shots: list[dict] = []
        if self._fake:
            return {"steps": [{"name": "演示模式", "ok": True, "note": "演示模式没有真窗口，诊断要在真机跑。"}], "shots": []}
        with self.lock:
            ctrl = self._get_controller()
            self._patch_focus(ctrl)
            try:
                self._require_window(ctrl)
            except Exception as exc:
                return {"steps": [{"name": "找到游戏窗口", "ok": False, "note": str(exc)}], "shots": []}
            info = self._focus_info(ctrl)
            steps.append({"name": "抢到前台焦点", "ok": bool(info.get("ok")),
                          "note": f"{info.get('before') or '（空）'} → {info.get('after') or '（空）'}"})
            if not info.get("ok"):
                return {"steps": steps, "shots": []}
            try:
                s0 = self._shot_thumb(ctrl)
            except Exception as exc:
                return {"steps": steps + [{"name": "截图", "ok": False, "note": str(exc)}], "shots": []}
            shots.append({"title": "① 发送前", "data": s0, "diff": 0})
            try:
                ctrl._tap_key(open_key, 60)      # 打开聊天框
            except Exception as exc:
                steps.append({"name": f"按 {open_key}", "ok": False, "note": str(exc)})
                return {"steps": steps, "shots": shots}
            time.sleep(0.6)
            s1 = self._shot_thumb(ctrl)
            d1 = self._diff_ratio(s0, s1)
            shots.append({"title": f"② 按 {open_key} 之后", "data": s1, "diff": d1})
            steps.append({"name": f"按 {open_key} 之后画面有变化", "ok": d1 >= 0.6,
                          "note": f"变化 {d1}%（没变化基本就是聊天框没开出来）"})
            try:
                m = ctrl._input_module()
                for ch in sample:
                    ctrl._tap_key(ch.lower(), 40)
                    time.sleep(0.06)
                time.sleep(0.35)
            except Exception as exc:
                steps.append({"name": "敲入测试字母", "ok": False, "note": str(exc)})
                return {"steps": steps, "shots": shots}
            s2 = self._shot_thumb(ctrl)
            d2 = self._diff_ratio(s1, s2)
            shots.append({"title": "③ 敲入 SKYTEST 之后", "data": s2, "diff": d2})
            steps.append({"name": "敲字母后画面有变化", "ok": d2 >= 0.3,
                          "note": f"变化 {d2}%（有变化说明按键真进游戏了，聊天框里应该出现 SKYTEST）"})
        return {"steps": steps, "shots": shots}

    def selfcheck(self, key: str = "space", duration_ms: int = 120) -> list[dict]:
        """键盘链路自检：窗口 → 抢焦点 → 真按一下键。每步都留证据，方便一眼看出断在哪。"""
        steps: list[dict] = []
        if self._fake:
            return [{"name": "演示模式", "ok": True,
                     "note": "当前是演示模式（SKY_COMPANION_FAKE=1），不连真游戏；关掉它才能自检键盘。"}]
        with self.lock:
            ctrl = self._get_controller()
            self._patch_focus(ctrl)
            try:
                self._require_window(ctrl)
            except Exception as exc:
                steps.append({"name": "找到游戏窗口", "ok": False, "note": str(exc)})
                return steps
            win = ctrl.find_window()
            steps.append({"name": "找到游戏窗口", "ok": bool(win),
                          "note": (win["title"] + f"（{win['width']}×{win['height']}）") if win else "没找到"})
            if not win:
                return steps
            elev = self.elevation()
            steps.append({"name": "运行权限一致", "ok": not elev.get("mismatch"),
                          "note": ("本程序%s，游戏%s%s" % ("管理员" if elev.get("self_admin") else "普通权限",
                                                       {True: "管理员", False: "普通权限", None: "（未知）"}.get(elev.get("game_elevated")),
                                                       "；" + elev["note"] if elev.get("note") else ""))})
            if elev.get("mismatch"):
                return steps
            info = self._focus_info(ctrl)
            self.last_focus = info
            steps.append({"name": "抢到前台焦点", "ok": bool(info.get("ok")),
                          "note": f"切换前：{info.get('before') or '（空）'} → 切换后：{info.get('after') or '（空）'}"})
            if not info.get("ok"):
                steps.append({"name": "按一下键", "ok": False, "note": "焦点没抢到，先不按键了"})
                return steps
            try:
                r = ctrl.press_key(key, duration_ms)
                steps.append({"name": f"按一次 {key}", "ok": True, "note": str(r)})
            except Exception as exc:
                steps.append({"name": f"按一次 {key}", "ok": False, "note": str(exc)})
        return steps

    def send_chat(self, text: str, assume_open: bool = False) -> str:
        open_key = ((self.config.get("game") or {}).get("open_key") or "enter").strip() or "enter"
        with self.lock:
            ctrl = self._get_controller()
            self._require_window(ctrl)
            self._patch_focus(ctrl)
            if not assume_open and HAS_WIN32 and not self._fake:
                self.last_focus = self._focus_info(ctrl)
                if self.last_focus.get("ok") and (self.config.get("game") or {}).get("click_before_send", True):
                    try:
                        win = ctrl.find_window()
                        if win:
                            ctrl._click_window_center(win)
                            time.sleep(0.2)
                    except Exception:
                        pass
                if not self.last_focus.get("ok"):
                    raise RuntimeError(
                        "抢不到游戏窗口焦点（当前前台是「%s」）。先手动点一下游戏窗口，或者把游戏切到前台再点发送。"
                        % (self.last_focus.get("after") or "未知")
                    )
            try:
                return ctrl.send_chat(text, assume_open=assume_open, open_key=open_key)
            except TypeError:  # 兼容不支持 open_key 的老脚本
                return ctrl.send_chat(text, assume_open=assume_open)

    def type_text(self, text: str, send: bool = True) -> str:
        with self.lock:
            ctrl = self._get_controller()
            self._require_window(ctrl)
            return ctrl.type_text(text, send=send)

    def press_key(self, key: str, duration_ms: int = 80) -> str:
        with self.lock:
            ctrl = self._get_controller()
            self._require_window(ctrl)
            self._patch_focus(ctrl)
            return ctrl.press_key(key, duration_ms)

    def focus(self) -> dict:
        with self.lock:
            ctrl = self._get_controller()
            self._require_window(ctrl)
            return ctrl.focus_game()


class FakeController:
    """演示/自测用：不需要 Windows、不需要游戏窗口。设置环境变量 SKY_COMPANION_FAKE=1 启用。"""

    def __init__(self):
        self.sent: list[str] = []
        self._n = 0

    def status(self) -> dict:
        return {
            "mode": "fake",
            "platform": sys.platform,
            "input_backend": "fake",
            "ocr": "fake-ocr",
            "ocr_device": "cpu",
            "window": {"title": "Sky (演示)", "left": 0, "top": 0, "width": 1280, "height": 720},
        }

    def screenshot_bytes(self) -> bytes:
        try:
            from PIL import Image, ImageDraw
        except Exception:
            return base64.b64decode(
                b"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
            )
        img = Image.new("RGB", (640, 360), (18, 32, 56))
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, 640, 360], outline=(90, 120, 180))
        d.text((20, 20), "Sky Companion (fake screen)", fill=(180, 210, 255))
        d.text((20, 300), "旅人: 今天去哪里好", fill=(255, 230, 180))
        d.text((20, 325), "小光: 海边等日落吧", fill=(200, 240, 255))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    def read_screen(self) -> dict:
        self._n += 1
        lines = [
            "旅人: 今天去哪里好",
            "小光: 海边等日落吧",
            "旅人: 好呀，你带路",
        ]
        if self._n % 3 == 0:
            lines.append("路过的旅人: 谁在弹琴")
        texts = [
            {"text": t, "confidence": 0.9, "x": 24, "y": 520 + i * 26}
            for i, t in enumerate(lines)
        ]
        return {
            "ocr": "fake-ocr",
            "ocr_device": "cpu",
            "image_size": {"width": 1280, "height": 720},
            "texts": texts,
        }

    def find_window(self) -> dict:
        return {"title": "Sky (演示)", "left": 0, "top": 0, "width": 1280, "height": 720}

    def send_chat(self, message: str, assume_open: bool = False) -> str:
        self.sent.append(message)
        log(f"[fake] send_chat: {message}")
        return f"sent chat: {message}"

    def type_text(self, message: str, send: bool = True) -> str:
        return self.send_chat(message)

    def press_key(self, key: str, duration_ms: int = 80) -> str:
        return f"pressed {key} for {duration_ms}ms"

    def focus_game(self) -> dict:
        return {"title": "Sky (演示)", "focused": True}


# ---------------------------------------------------------------- 应用状态

class App:
    def __init__(self, mcp_script: str | None = None):
        # 以默认配置为底再叠用户文件：这样新版本新增的配置项（rewrite、ai_keys 等）
        # 在老存档里会自动补齐，不用每次手写 setdefault，也不会因为缺字段前端报错。
        self.config = deep_update(copy.deepcopy(DEFAULT_CONFIG), read_json(CONFIG_PATH, {}))
        self.bridge = GameBridge(self.config)
        if mcp_script:
            self._force_script(Path(mcp_script))
        self.history: list[dict] = read_json(HISTORY_PATH, [])
        self._usage_init()
        set_usage_hook(self._on_usage)
        if not isinstance(self.history, list):
            self.history = []
        ui = self.config.setdefault("ui", {})
        for key, old in (("hotkey_say", "ctrl+alt+s"), ("hotkey_toggle", "ctrl+alt+p"),
                         ("hotkey_hide", "ctrl+alt+h")):
            if str(ui.get(key) or "").strip().lower() == old:
                ui[key] = {"hotkey_say": "f2", "hotkey_toggle": "f3", "hotkey_hide": "f4"}[key]
        auto = self.config.setdefault("automation", {})
        auto.setdefault("dedup_seconds", 240)
        self.config.setdefault("game", {}).setdefault("ai_keys", True)
        self.config.setdefault("game", {}).setdefault("ai_key_whitelist", "f,space,esc,e,q")
        self.config.setdefault("ui", {}).setdefault("ball_only_in_game", True)
        self.config.setdefault("ui", {}).setdefault("ball_image", "")
        self.config.setdefault("me", {}).setdefault("mask", "")
        self.config.setdefault("me", {}).setdefault("memory", "")
        mem = self.config.setdefault("memory", {})
        mem.setdefault("enabled", True)
        mem.setdefault("rounds", 8)
        mem.setdefault("api", "main")
        mem.setdefault("context_depth", 20)
        mem.setdefault("use_summaries", True)
        mem.setdefault("use_archives", False)
        mem.setdefault("covered", 0)
        mem.setdefault("summaries", [])
        mem.setdefault("archives", [])
        if not (mem.get("summary_prompt") or "").strip():
            mem["summary_prompt"] = DEFAULT_SUMMARY_PROMPT
        if not (mem.get("archive_prompt") or "").strip():
            mem["archive_prompt"] = DEFAULT_ARCHIVE_PROMPT
        self.config.setdefault("api_sub", {"base_url": "", "api_key": "", "model": ""})
        if float(self.config.get("automation", {}).get("interval") or 0) == 7.0:
            self.config["automation"]["interval"] = 4.0   # 光遇气泡淡得快，7 秒容易漏
        self.log_items: deque[dict] = deque(maxlen=600)
        self.log_seq = 0
        self.busy = threading.Lock()
        self.stop_flag = threading.Event()
        self._fake = os.environ.get("SKY_COMPANION_FAKE") == "1"
        self._auto_thread: threading.Thread | None = None
        self._last_auto_ts = 0.0
        self._last_sig = ""
        self._warn_ts = 0.0
        self._warn_key = ""
        self.last_ocr: dict | None = None
        self._recent_sent: deque[tuple[str, float]] = deque(maxlen=16)
        self._answered: deque[tuple[str, float]] = deque(maxlen=80)
        self.diag: dict = {"ts": 0.0, "step": "还没开始", "lines": 0, "new": 0, "texts": 0, "note": ""}
        self._zero_since = 0.0
        self._skip_ts = 0.0
        self._seen: deque[tuple[str, str, float]] = deque(maxlen=60)
        self._dup_note = ""
        self._busy_warn_ts = 0.0
        self._sent_ts = 0.0        # 上一次往游戏里发字的时刻
        self._manual_read_ts = 0.0  # 上一次在网页上手动读屏的时刻
        self._log_open = False      # 聊天记录页是不是已经摊开并保持
        self._last_frame = None     # 上一轮画面（灰图），用来判断「几乎没变」
        self._same_rounds = 0
        self._last_chat_ts: float = 0.0
        self._append_log("system", "陪聊台已启动。先到右侧「接口」填好 API 并测试，再点「让小光上线」。")
        if HAS_WIN32 and self.bridge._is_admin() is False:
            self._append_log("warn", "本程序是普通权限。如果游戏是管理员启动的，Windows 会静默丢掉模拟按键（游戏里毫无反应、也不报错）——建议用「以管理员身份运行.bat」启动。")

    def _force_script(self, path: Path):
        self.bridge._candidates = lambda: [path]  # type: ignore[assignment]
        if not path.is_file():
            self.bridge.load_error = f"指定的脚本不存在：{path}"

    # --- 日志
    def _append_log(self, role: str, text: str, **meta) -> dict:
        self.log_seq += 1
        item = {"id": self.log_seq, "ts": time.time(), "role": role, "text": text, **meta}
        self.log_items.append(item)
        return item

    def _set_diag(self, step: str, **kw) -> None:
        self.diag.update({"ts": time.time(), "step": step, **kw})

    def _answered_set(self, ttl: float = 600.0) -> set[str]:
        """只认「最近 10 分钟接过的」句子；聊久了同一句还能再接，不会永久哑掉。"""
        now = time.time()
        return {n for n, ts in list(self._answered) if now - ts <= ttl}

    def log_since(self, after: int) -> list[dict]:
        return [i for i in self.log_items if i["id"] > after]

    def build_export(self, fmt: str = "txt"):
        """把「现场」里的记录导成一份人能读的文本。"""
        role_label = {
            "game": "你（游戏里读到）",
            "user": "你（手动发）",
            "npc": "小光",
            "system": "提示",
            "info": "提示",
            "warn": "注意",
            "error": "出错",
        }
        now = dtmod.datetime.now().strftime("%Y-%m-%d %H:%M")
        lines: list[str] = []
        if fmt == "md":
            lines += ["# 天空陪聊台 · 聊天记录", "",
                      "导出于 " + now + "　版本 v" + APP_VERSION, "", "---", ""]
        else:
            lines += ["天空陪聊台 · 聊天记录",
                      "导出于 " + now + "　版本 v" + APP_VERSION, "=" * 40]
        count = 0
        for it in self.log_items:
            text = (it.get("text") or "").strip()
            if not text:
                continue
            count += 1
            stamp = dtmod.datetime.fromtimestamp(it.get("ts") or 0).strftime("%H:%M:%S")
            label = role_label.get(it.get("role") or "system", it.get("role") or "system")
            n = len(it.get("sent") or [])
            if it.get("role") == "npc" and n:
                v = it.get("verify")
                if v in ("none", "partial"):
                    label += "（发出 %d 条，画面未确认）" % n
                else:
                    label += "（已打进游戏 %d 条）" % n
            if fmt == "md":
                lines += ["**[%s] %s**：%s" % (stamp, label, text.replace("\n", "  \n")), ""]
            else:
                lines.append("[%s] %s：%s" % (stamp, label, text.replace("\n", " / ")))
        if not count:
            lines.append("（还没有记录）")

        # --- 记忆总结
        mem = self.config.get("memory") or {}
        me = self.config.get("me") or {}
        who = self._user_label()
        lines.append("")
        if fmt == "md":
            lines += ["---", "", "## 记忆总结", ""]
        else:
            lines += ["=" * 40, "记忆总结", "=" * 40]

        def _push(title: str, body: str):
            body = (body or "").strip()
            if not body:
                return
            if fmt == "md":
                lines.extend(["### " + title, "", body, ""])
            else:
                lines.extend(["【" + title + "】", body, ""])

        _push(f"{who}的身份设定（面具）", me.get("mask") or "")
        _push(f"{who}的过往回忆", me.get("memory") or "")
        sums = [x for x in (mem.get("summaries") or []) if (x.get("text") or "").strip()]
        if sums:
            label = "剧情摘要（共 %d 段）" % len(sums)
            body = "\n\n".join("%d. [%s · %s 轮]\n%s" % (
                i, x.get("stamp") or "", x.get("rounds") or "?",
                x["text"].strip()) for i, x in enumerate(sums, 1))
            _push(label, body)
        arcs = [x for x in (mem.get("archives") or []) if (x.get("text") or "").strip()]
        if arcs:
            _push("剧情档案（大总结，共 %d 份）" % len(arcs),
                  "\n\n".join("— 档案 %d（%s）—\n%s" % (i, x.get("stamp") or "", x["text"].strip())
                               for i, x in enumerate(arcs, 1)))
        if not (sums or arcs or (me.get("mask") or "").strip() or (me.get("memory") or "").strip()):
            lines.append("（还没有摘要和档案；到「记忆」面板点「现在整理一次」即可生成）")
        fname = "天空陪聊台记录-%s.%s" % (dtmod.datetime.now().strftime("%Y%m%d-%H%M"), fmt)
        return "\n".join(lines) + "\n", fname

    # --- 配置
    def save_config(self) -> None:
        # 改坏之前先留一份，界面上能一键回滚
        try:
            if CONFIG_PATH.exists():
                shutil.copyfile(CONFIG_PATH, CONFIG_BACKUP)
        except Exception:
            pass
        write_json(CONFIG_PATH, self.config)
        self.bridge.apply_config(self.config)

    def rollback_config(self) -> dict:
        """回到上一次保存前的设置。"""
        if not CONFIG_BACKUP.exists():
            return {"ok": False, "error": "还没有备份（要至少保存过一次设置）"}
        backup = read_json(CONFIG_BACKUP, {})
        if not isinstance(backup, dict) or not backup:
            return {"ok": False, "error": "备份文件读不出来"}
        self.config = deep_update(copy.deepcopy(DEFAULT_CONFIG), backup)
        write_json(CONFIG_PATH, self.config)
        self.bridge.apply_config(self.config)
        return {"ok": True, "config": self.config}

    def persist_history(self) -> None:
        if not self.config.get("chat", {}).get("history_enabled", True):
            return
        write_json(HISTORY_PATH, self.history[-80:])

    # --- 对话
    def time_note(self) -> str:
        """给模型一段“现在几点、今天星期几、离上次聊天多久”的现实锚点。"""
        now = dtmod.datetime.now()
        wk = "星期" + "一二三四五六日"[now.weekday()]
        hour = now.hour
        if 5 <= hour < 9:
            slot = "清早"
        elif 9 <= hour < 12:
            slot = "上午"
        elif 12 <= hour < 14:
            slot = "中午"
        elif 14 <= hour < 18:
            slot = "下午"
        elif 18 <= hour < 23:
            slot = "晚上"
        else:
            slot = "深夜"
        text = "【现实时间】现在是 %s（%s %s）。" % (now.strftime("%Y年%m月%d日 %H:%M"), wk, slot)
        gap = now.timestamp() - float(getattr(self, "_last_chat_ts", 0) or 0)
        if getattr(self, "_last_chat_ts", 0) and gap > 60:
            if gap < 3600:
                text += "你们上一句对话是 %d 分钟前。" % int(gap // 60)
            elif gap < 86400:
                text += "你们上一次聊天是 %.1f 小时前。" % (gap / 3600)
            else:
                text += "你们上一次聊天是 %d 天前。" % int(gap // 86400)
        text += "可以自然地带着这个时间感说话（比如“这么晚还没睡”），不要整句报时间，也不要说“作为AI”。"
        return text

    def build_messages(self, user_text: str, ocr_text: str = "", note: str = "") -> list[dict]:
        max_turns = int(self.config.get("chat", {}).get("max_turns") or 12)
        depth = max(4, int((self.config.get("memory") or {}).get("context_depth") or 20))
        me_name = ((self.config.get("persona") or {}).get("name") or "小光").strip()
        who = self._user_label()
        rows = []
        for m in self.history[-max_turns:]:
            content = (m.get("content") or "").strip()
            if not content:
                continue
            tag = me_name if m.get("role") == "assistant" else who
            rows.append(f"{tag}：{content}")
        context = "\n".join(rows) + "\n" + user_text + "\n" + ocr_text
        system = compose_system(self.config, context, extra_ocr=ocr_text)
        # 把小光刚打进游戏的台词单独点出来：OCR 会把自己的气泡读回来，
        # 模型必须先知道「这几句是我说的」，才不会把它当对方的话再答一遍。
        mine: list[str] = []
        now = time.time()
        life = float((self.config.get("chat") or {}).get("self_echo_seconds") or 300)
        for item in list(self._recent_sent)[-6:]:
            text, ts = item if isinstance(item, tuple) else (str(item), now)
            if now - float(ts) <= life:
                mine.append(text.strip())
        if note:
            system = system + "\n\n" + note
        if mine:
            system = system + "\n\n【你刚刚打进游戏里的台词（这些是你自己说的，游戏会把它显示成气泡、读屏也会读回来）】\n" + \
                "\n".join(f"- {x}" for x in mine if x) + \
                "\n如果下面的聊天里出现这些句子或它们的近似版本，那是你自己刚才说的话，不是旅人说的：不要回应它，也不要重复它。"
        if self.config.get("chat", {}).get("time_aware", True):
            try:
                system = system + "\n\n" + self.time_note()
            except Exception:
                pass
        self._last_chat_ts = time.time()
        messages: list[dict] = [{"role": "system", "content": system}]
        for m in self.history[-depth:]:
            role = m.get("role")
            if role in ("user", "assistant") and m.get("content"):
                messages.append({"role": role, "content": m["content"]})
        messages.append({"role": "user", "content": user_text})
        return messages

    def chat_reply(self, user_text: str, ocr_text: str = "", source: str = "manual",
                   note: str = "") -> str:
        """生成一条完整回复并写入历史。"""
        messages = self.build_messages(user_text, ocr_text, note=note)
        set_usage_kind("回复" if source == "auto" else "手动回复")
        text = ""
        try:
            for piece in openai_stream(self.config, messages, stream=True):
                text = piece if not text else text + piece
        except LLMError:
            raise
        text = text.strip()
        if not text:
            raise LLMError("模型返回了空内容，可能被安全策略拦了，换个说法或换模型试试。")
        now_ts = time.time()
        self.history.append({"role": "user", "content": user_text, "ts": now_ts})
        self.history.append({"role": "assistant", "content": text, "ts": now_ts})
        self.history = self.history[-120:]
        self.persist_history()
        self._maybe_auto_summary()
        return text

    # --- 记忆：摘要 / 大总结
    def _mem(self) -> dict:
        return self.config.setdefault("memory", {})

    def _user_label(self) -> str:
        return ((self.config.get("persona") or {}).get("user_name") or "旅人").strip()

    def _summary_config(self, api_choice: str) -> dict:
        api = dict(self.config.get("api") or {})
        api["temperature"] = 0.25
        api["max_tokens"] = 1600
        api["timeout"] = max(90, float(api.get("timeout") or 60))
        if api_choice == "sub":
            sub = self.config.get("api_sub") or {}
            if not ((sub.get("base_url") or "").strip() and (sub.get("model") or "").strip()):
                raise LLMError("选了副 API，但「接口」面板里的副 API 还没填 Base URL 和模型名。")
            api.update({k: v for k, v in sub.items() if (v or "").strip()})
            api["temperature"] = 0.25
            api["max_tokens"] = 1600
            api["timeout"] = 120
        return {"api": api}

    def _dialogue_text(self, start: int) -> str:
        name = ((self.config.get("persona") or {}).get("name") or "小光").strip()
        who = self._user_label()
        out: list[str] = []
        for m in self.history[start:]:
            content = (m.get("content") or "").strip()
            if not content:
                continue
            stamp = ""
            if m.get("ts"):
                stamp = dtmod.datetime.fromtimestamp(m["ts"]).strftime("%Y-%m-%d %H:%M") + " "
            label = who if m.get("role") == "user" else name
            out.append(f"[{stamp}{label}] {content}" if stamp else f"{label}：{content}")
        return "\n".join(out)

    def summarize(self, manual: bool = False) -> dict:
        mem = self._mem()
        if not self.history:
            raise RuntimeError("还没有对话，没什么可整理的。")
        covered = int(mem.get("covered") or 0)
        total = len(self.history)
        if total <= covered:
            raise RuntimeError("没有新的对话可以整理（已经覆盖到最新一句了）。")
        raw = self._dialogue_text(covered)
        if not raw.strip():
            raise RuntimeError("这段对话是空的，跳过。")
        prompt = (mem.get("summary_prompt") or DEFAULT_SUMMARY_PROMPT).replace("{{user}}", self._user_label())
        cfg = self._summary_config(mem.get("api") or "main")
        set_usage_kind("自动摘要" if not manual else "手动摘要")
        text = ""
        for piece in openai_stream(cfg, [
            {"role": "system", "content": prompt},
            {"role": "user", "content": "以下是原始对话：\n" + raw},
        ], stream=False):
            text += piece
        text = text.strip()
        if not text:
            raise LLMError("模型这次没返回内容，摘要没生成成功，原对话还在，可以直接重试。")
        item = {
            "id": uuid.uuid4().hex[:8],
            "ts": time.time(),
            "stamp": dtmod.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "text": text,
            "rounds": max(1, (total - covered) // 2),
            "from": covered,
            "to": total,
        }
        mem.setdefault("summaries", []).append(item)
        mem["covered"] = total
        self.save_config()
        self._append_log("info", f"已生成摘要 {len(mem['summaries'])}（覆盖 {item['rounds']} 轮对话，原对话保留）")
        return item

    def build_archive(self, summary_ids: list[str]) -> dict:
        mem = self._mem()
        sums = [x for x in (mem.get("summaries") or []) if x.get("id") in set(summary_ids)]
        if not sums:
            raise RuntimeError("先勾选至少一条摘要。")
        sums.sort(key=lambda x: x.get("ts") or 0)
        body = "\n\n".join(
            f"### 摘要 {i}（{x.get('stamp') or ''}，{x.get('rounds') or '?'} 轮）\n{x.get('text','').strip()}"
            for i, x in enumerate(sums, 1))
        prompt = (mem.get("archive_prompt") or DEFAULT_ARCHIVE_PROMPT).replace("{{user}}", self._user_label())
        cfg = self._summary_config(mem.get("api") or "main")
        cfg["api"]["max_tokens"] = 2600
        set_usage_kind("合并档案")
        text = ""
        for piece in openai_stream(cfg, [
            {"role": "system", "content": prompt},
            {"role": "user", "content": "以下是要合并的摘要：\n\n" + body},
        ], stream=False):
            text += piece
        text = text.strip()
        if not text:
            raise LLMError("模型这次没返回内容，剧情档案没生成成功，原摘要还在。")
        item = {
            "id": uuid.uuid4().hex[:8],
            "ts": time.time(),
            "stamp": dtmod.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "text": text,
            "summary_ids": [x.get("id") for x in sums],
            "count": len(sums),
        }
        mem.setdefault("archives", []).append(item)
        self.save_config()
        self._append_log("info", f"已生成剧情档案（合并 {len(sums)} 条摘要）")
        return item

    def _maybe_auto_summary(self) -> None:
        mem = self._mem()
        if not mem.get("enabled", True):
            return
        rounds = max(1, int(mem.get("rounds") or 8))
        unread = len(self.history) - int(mem.get("covered") or 0)
        if unread // 2 < rounds:
            return
        threading.Thread(target=self._auto_sum_worker, name="auto-summary", daemon=True).start()

    def _auto_sum_worker(self) -> None:
        try:
            self.summarize(manual=False)
        except Exception as exc:
            self._append_log("error", "自动摘要失败：" + str(exc) + "\n（原对话都在，没丢；改好接口后可以到「记忆」面板点「现在整理一次」重试）")

    def run_selfcheck(self, key: str = "space", text: str = "") -> list[dict]:
        steps = self.bridge.selfcheck(key)
        ok = all(s["ok"] for s in steps)
        if text and ok and not self.bridge._fake:
            try:
                sent = self.send_to_game(text)
                v = self.bridge.last_verify
                steps.append({
                    "name": "往游戏里发一行字",
                    "ok": v in ("ok", "skip"),
                    "note": "画面里认到了，键盘链路通了" if v == "ok"
                    else ("发出去了但没核对" if v == "skip" else "发出去了，游戏画面里没认到"),
                })
                return steps
            except Exception as exc:
                steps.append({"name": "往游戏里发一行字", "ok": False, "note": str(exc)})
        return steps

    def send_to_game(self, reply: str) -> list[str]:
        chat = self.config.get("chat", {})
        reply, key_ops = split_key_directives(reply)
        reply = self.rewrite_text(reply, "out")
        self.bridge.last_verify = "skip"
        self.bridge.last_verify_miss = 0
        limit = int(chat.get("reply_limit") or 60)
        pieces = split_for_game(reply, limit) if chat.get("auto_split", True) else [reply]
        pieces = [p[:230] for p in pieces if (p or "").strip()]
        sent: list[str] = []
        delay = float(chat.get("send_delay") or 0.8)
        pre_open = bool(chat.get("assume_open"))
        for idx, piece in enumerate(pieces):
            try:
                self.bridge.send_chat(piece, assume_open=(pre_open or idx > 0))
            except Exception as exc:
                msg = str(exc) or exc.__class__.__name__
                if "Sky window not found" in msg or "window not found" in msg:
                    raise RuntimeError(
                        "没找到光遇窗口，字没打进去。到「看屏」点「列出所有窗口」，点一下光遇那条把它锁上；"
                        "「游戏窗口标题」一栏留空也行，手填只要写「光遇」或「Sky」就够，程序会自己对上真实标题。"
                    ) from exc
                raise
            sent.append(piece)
            self._recent_sent.append((piece, time.time()))
            if idx < len(pieces) - 1:
                time.sleep(delay)
        if sent:
            self._verify_sent(sent)
            self._sent_ts = time.time()
        if key_ops:
            self._press_ai_keys(key_ops)
        return sent

    def _press_ai_keys(self, ops: list[tuple[str, int]]) -> None:
        """小光在台词里点名要按的键。默认关着就能完全不理，开了也只认白名单。

        按键「不灵敏」的三个真实原因都在这里治：
        ① 字刚发完，聊天框还没合上，F 被输入框吃成字符；
        ② 前台被输入法候选框 / 搜索框抢走，按键进了别的窗口；
        ③ 按得太短（默认 80ms），有些游戏只在长按里才认。
        所以：先确认前台真是游戏（最多等 2 秒反复抢），再长按，失败重试，失败要说清楚断在哪。
        """
        game = self.config.get("game") or {}
        if not game.get("ai_keys", True):
            return
        hold = int(game.get("key_hold_ms") or 120)
        retries = max(1, int(game.get("key_retries") or 4))
        allow = {k.strip().lower() for k in
                 str(game.get("ai_key_whitelist") or "").split(",") if k.strip()}
        done: list[str] = []
        for key, ms in ops:
            if key not in allow:
                self._append_log("warn", f"小光想按 {key.upper()}，但不在白名单里，没按。要放行就把这个键加进「看屏 → 允许小光按的键」。")
                continue
            time.sleep(1.2)  # 等发送那句的 Enter 把聊天框合上
            ok_key = False
            err_focus = ""
            err_press = ""
            for attempt in range(retries):
                # 先抢前台，并且确认真的抢到了再按
                for _ in range(6):
                    try:
                        self.bridge.focus()
                    except Exception as exc:
                        err_focus = str(exc)
                        break
                    if self._front_is_game():
                        err_focus = ""
                        break
                    time.sleep(0.15)
                else:
                    err_focus = "抢不到前台"
                if err_focus:
                    time.sleep(0.3 * (attempt + 1))
                    continue
                try:
                    self.bridge.press_key(key, ms or hold)
                    ok_key = True
                    break
                except Exception as exc:
                    err_press = str(exc)
                    time.sleep(0.4 * (attempt + 1))
            if ok_key:
                done.append(key.upper())
                continue
            why = err_press or err_focus or "未知原因"
            self._append_log(
                "error",
                f"要按 {key.upper()} 但没按进去：{why}　"
                f"（重试了 {retries} 次）常见原因：聊天框还没合上、输入法候选框在前台、"
                "游戏不是当前窗口。先在游戏里点一下再把鼠标挪开，或把「输入后端」换成 pydirectinput；"
                "按住时长可在「看屏」里调大。",
            )
        if done:
            self._append_log("info", "小光按了：" + "、".join(done))

    def _front_is_game(self) -> bool:
        try:
            title = (self.bridge.status().get("window") or {}).get("title") or ""
            return self._game_is_front(title)
        except Exception:
            return False

    @staticmethod
    def _soft_contains(hay: str, needle: str) -> bool:
        """OCR 会掉字，用「连续 4 个字出现」当命中标准。"""
        if not hay or not needle:
            return False
        if needle in hay:
            return True
        if len(needle) <= 4:
            return False
        for i in range(0, len(needle) - 3):
            if needle[i:i + 4] in hay:
                return True
        return False

    def _verify_sent(self, pieces: list[str]) -> None:
        """发完再读一次屏，确认这几句真的出现在游戏画面里。不确认就不说「已打进游戏」。"""
        self.bridge.last_verify = "skip"
        self.bridge.last_verify_miss = 0
        if not pieces or not self.config.get("chat", {}).get("verify_send", True):
            return
        try:
            time.sleep(0.7)
            screen = self.read_screen()
            hay = self._norm("".join(str(t.get("text") or "") for t in (screen.get("texts") or [])))
        except Exception:
            self.bridge.last_verify = "unverified"
            return
        miss = sum(0 if self._soft_contains(hay, self._norm(p)) else 1 for p in pieces if self._norm(p))
        self.bridge.last_verify_miss = miss
        if miss == 0:
            self.bridge.last_verify = "ok"
        elif miss >= len(pieces):
            self.bridge.last_verify = "none"
            self._append_log("warn", "发出去的文字在游戏画面里一个都没读到。常见原因：① 游戏没拿到前台焦点（你正看着网页，Windows 会拦后台抢前台）；② 聊天框没被 Enter 打开；③ 以管理员身份运行的另一个程序占着输入。先到「看屏」点「键盘自检」，它会告诉你断在哪一步。")
        else:
            self.bridge.last_verify = "partial"
            self._append_log("warn", f"发出去 {len(pieces)} 条，画面里只认到 {len(pieces) - miss} 条，可能有句子没发出去。")

    # --- 读屏
    def read_screen(self) -> dict:
        screen = self.bridge.read_screen()
        self.last_ocr = screen
        return screen

    def _frame_gray(self):
        """拿一张整窗灰图（小尺寸），用来判断画面变没变。"""
        try:
            from PIL import Image
            data = self.bridge.screenshot_bytes()
            img = Image.open(io.BytesIO(data)).convert("L")
            img.thumbnail((160, 90))
            return img
        except Exception:
            return None

    @staticmethod
    def _frame_diff(a, b) -> float:
        """两帧的平均灰度差（0~1），用来判断「几乎没变」。"""
        try:
            if a is None or b is None or a.size != b.size:
                return 1.0
            import itertools
            pa, pb = list(a.getdata()), list(b.getdata())
            n = max(1, len(pa))
            return sum(abs(x - y) for x, y in zip(pa, pb)) / (n * 255.0)
        except Exception:
            return 1.0

    def read_screen_log(self) -> dict:
        """按一下 C 把聊天记录摊开，读它，再 Esc 收回去。

        只有「聊天记录」这个界面才带名字（内容 - 名字）；平时只飘几秒的气泡没有名字。
        所以人多、要分清谁是谁时，先摊开记录读，是最稳的一条路。
        """
        auto = self.config.get("automation") or {}
        key = str(auto.get("log_key") or "c").strip().lower() or "c"
        wait = float(auto.get("log_wait") or 0.6)
        keep = bool(auto.get("log_once", True)) and self._log_open
        if not keep:
            try:
                self.bridge.focus()
            except Exception:
                pass
            self.bridge.press_key(key, 90)
        try:
            time.sleep(max(0.3, wait))
            screen = self.bridge.read_screen()
            screen["_log_mode"] = True
            self.last_ocr = screen
            return screen
        finally:
            if not keep:
                # 收起来：聊天记录界面是 Esc 返回
                try:
                    self.bridge.press_key("esc", 90)
                except Exception as exc:
                    log(f"聊天记录没关掉：{exc}")
                time.sleep(0.25)

    @staticmethod
    def _is_real_name(name: str) -> bool:
        if not name or len(name) > 8:
            return False
        # 「10:30」「第3章」「1/3」这类不是名字
        if re.search(r"\d", name):
            return False
        if re.fullmatch(r"第[一二三四五六七八九十百]+[章节集卷回幕]", name):
            return False
        if re.fullmatch(r"[.。·…\-—_]+", name):
            return False
        return True

    @staticmethod
    def _split_speaker(text: str) -> tuple[str, str]:
        """把一行拆成 (名字, 内容)，拆不出来就是 ('', 原文)。

        光遇的聊天记录实测有两种写法，都要认：
          · 「内容 - 名字」  这不会是你的狐狸吧 - 抹茶   （PC 版聊天记录就是这个样子）
          · 「名字：内容」
        自己打进聊天框的字没有后缀名字，所以「有没有名字」就是判断谁说的硬线索。
        """
        raw = (text or "").strip()
        if not raw:
            return "", raw
        # 写法一：句尾「 - 名字」，取最后一个分隔符，避免正文里的破折号被误切
        m2 = re.search(r"^(.*?)\s+[-—–]\s+([^\s\-—–]{1,8})$", raw)
        if not m2:
            m2 = re.search(r"^(.*\S)\s*[-—–]\s*([^\s\-—–]{1,8})$", raw)
        if m2 and App._is_real_name(m2.group(2).strip()):
            body, name = m2.group(1).strip(), m2.group(2).strip()
            if body and len(body) >= 1:
                return name, body
        # 写法二：开头「名字：内容」
        m = re.match(r"^\s*[\[\【]?\s*([^:：\[\】\s]{1,8})\s*[\]\】]?\s*[:：]\s*(.+)$", raw)
        if m and App._is_real_name(m.group(1).strip()):
            name, rest = m.group(1).strip(), m.group(2).strip()
            if rest and name:
                return name, rest
        return "", raw

    def extract_chat_rich(self, screen: dict) -> list[dict]:
        """按行返回 {name, text, y}。name 为空＝这行没署名。"""
        auto = self.config.get("automation", {})
        zone = float(auto.get("chat_zone_y") or 0.4)
        min_chars = int(auto.get("min_chars") or 2)
        ignore = [w.strip().lower() for w in str(auto.get("ignore_words") or "").split(",") if w.strip()]
        size = screen.get("image_size") or {}
        height = float(size.get("height") or 720)
        width = float(size.get("width") or 1280)
        log_mode = bool(screen.get("_log_mode"))
        if log_mode:
            # 按 C 打开的聊天记录贴在左上角，从屏幕顶就开始，而且只占左边一条
            zone = float(auto.get("log_zone_y") or 0.0)
            x_max = float(auto.get("log_x_max") or 0.42)
        else:
            x_max = 1.0
        out: list[dict] = []
        for item in sorted(screen.get("texts") or [], key=lambda t: t.get("y", 0)):
            raw = (item.get("text") or "").strip()
            if not raw or len(raw) < min_chars:
                continue
            if float(item.get("y") or 0) < height * zone:
                continue
            if x_max < 1.0 and float(item.get("x") or 0) > width * x_max:
                continue
            low = raw.lower()
            if "no ocr engine" in low or "install paddleocr" in low or "系统 ocr" in low:
                continue
            if any(w in low for w in ignore):
                continue
            if any(w in raw for w in UI_TEXT_FILTERS):
                continue
            name, text = self._split_speaker(raw)
            if not text or len(text) < min_chars:
                continue
            # 「...」「……」这种只有点的行不是聊天内容
            if re.fullmatch(r"[.。·…\-—_~～、,，\s]+", text):
                continue
            if any(text == o["text"] for o in out):
                continue
            out.append({"name": name, "text": text, "y": float(item.get("y") or 0)})
        if log_mode:
            keep = max(1, int(auto.get("log_lines") or 8))
            out = out[-keep:]  # 只接最新几句，上面的都是历史
        return out

    def extract_chat(self, screen: dict) -> list[str]:
        return [x["text"] for x in self.extract_chat_rich(screen)]

    @staticmethod
    def _norm(text: str) -> str:
        return re.sub(r"\W+", "", (text or "").lower())

    def _is_self_echo(self, line: str) -> bool:
        """判断这句是不是小光自己刚打进游戏的话。

        游戏会把你打的字也显示成一个气泡，OCR 一读就把它当「对方新说的话」——
        这是「小光跟自己聊天」「把自己的台词当提问再答一遍」的根源。
        这里拿刚发出去的每一句（含拆分后的分条）和最近几条回复做模糊比对：
        OCR 掉字、多标点、两句话黏在一起都要认出来，所以长句放宽到差 4 字，
        短句（≤4 字，例如「过来。」）按包含关系直接认。
        """
        core = self._norm(line)
        if not core:
            return False
        now = time.time()
        life = float((self.config.get("chat") or {}).get("self_echo_seconds") or 300)
        cands: list[str] = []
        for item in list(self._recent_sent):
            text, ts = item if isinstance(item, tuple) else (str(item), now)
            if now - float(ts) > life:
                continue
            cands.append(text)
        for msg in self.history[-6:]:
            if msg.get("role") == "assistant" and msg.get("content"):
                cands.append(msg["content"])
        for text in cands:
            c = self._norm(text)
            if not c:
                continue
            if core == c:
                return True
            short, long_ = sorted((core, c), key=len)
            diff = len(long_) - len(short)
            if short in long_ and diff <= (2 if len(short) <= 4 else 4):
                return True
            if min(len(core), len(c)) >= 5 and difflib.SequenceMatcher(None, core, c).ratio() >= 0.7:
                return True
        return False


    @staticmethod
    def _looks_same(a: str, b: str) -> bool:
        """两行是不是"同一句话"。OCR 每次少认一个字、多认个标点都很常见，
        所以不能只比完全相等，要允许小幅漂移。"""
        x, y = App._norm(a), App._norm(b)
        if not x or not y:
            return False
        if x == y:
            return True
        if min(len(x), len(y)) < 3:
            return False
        short, long_ = (x, y) if len(x) <= len(y) else (y, x)
        # 少认/多认一两个字，仍是同一句
        if short in long_ and len(long_) - len(short) <= 2:
            return True
        if min(len(x), len(y)) >= 6 and difflib.SequenceMatcher(None, x, y).ratio() >= 0.85:
            return True
        return False

    def _seen_same(self, line: str, ttl: float = 240.0) -> str:
        """在最近读到并回过的话里找一句"其实就是它"的，返回那句原文，找不到返回空。"""
        now = time.time()
        for norm, origin, ts in list(self._seen):
            if now - ts > ttl:
                continue
            if App._looks_same(line, origin):
                return origin
        return ""

    def _dedupe_lines(self, lines: list[str]) -> list[str]:
        """同一张截图里同一句被认出两遍（气泡重影、两行同一句）也要合成一条。"""
        out: list[str] = []
        for line in lines:
            if any(App._looks_same(line, kept) for kept in out):
                continue
            out.append(line)
        return out


    def rewrite_text(self, text: str, scope: str) -> str:
        """按「替换规则」改字。scope: in=读到的话（喂给模型前）/ out=小光要说的话（打进游戏前）。
        规则是正则，替换串里可以用 \\1 这类反向引用。"""
        if not text:
            return text
        rw = self.config.get("rewrite") or {}
        if not rw.get("enabled", True):
            return text
        for rule in rw.get("rules") or []:
            if not rule.get("enabled", True):
                continue
            sc = (rule.get("scope") or "both").strip()
            if sc != "both" and sc != scope:
                continue
            pat = (rule.get("pattern") or "").strip()
            if not pat:
                continue
            try:
                text = re.sub(pat, str(rule.get("to") or ""), text, flags=re.I)
            except re.error:
                continue
        return text



    # --- API 用量账本
    def _usage_init(self) -> None:
        data = read_json(USAGE_PATH, {}) or {}
        self.usage_totals = {
            "calls": int(data.get("calls") or 0),
            "pt": int(data.get("pt") or 0),
            "ct": int(data.get("ct") or 0),
            "fail": int(data.get("fail") or 0),
            "day": data.get("day") or "",
            "day_calls": int(data.get("day_calls") or 0),
            "day_pt": int(data.get("day_pt") or 0),
            "day_ct": int(data.get("day_ct") or 0),
            "day_fail": int(data.get("day_fail") or 0),
        }
        self.usage_recent: deque[dict] = deque(maxlen=40)
        for item in data.get("recent") or []:
            self.usage_recent.append(item)

    def _usage_roll_day(self) -> None:
        today = time.strftime("%Y-%m-%d")
        if self.usage_totals.get("day") != today:
            self.usage_totals.update({"day": today, "day_calls": 0, "day_pt": 0, "day_ct": 0, "day_fail": 0})

    def _on_usage(self, rec: dict) -> None:
        self._usage_roll_day()
        pt, ct = int(rec.get("prompt_tokens") or 0), int(rec.get("completion_tokens") or 0)
        t = self.usage_totals
        t["calls"] += 1
        t["pt"] += pt
        t["ct"] += ct
        t["day_calls"] += 1
        t["day_pt"] += pt
        t["day_ct"] += ct
        if not rec.get("ok"):
            t["fail"] += 1
            t["day_fail"] += 1
        entry = {
            "ts": time.strftime("%m-%d %H:%M:%S", time.localtime(rec.get("ts") or time.time())),
            "kind": rec.get("kind") or "调用",
            "model": rec.get("model") or "",
            "pt": pt, "ct": ct,
            "estimated": bool(rec.get("estimated")),
            "ok": bool(rec.get("ok", True)),
            "error": (rec.get("error") or "")[:80],
            "duration": rec.get("duration") or 0,
        }
        self.usage_recent.appendleft(entry)
        try:
            write_json(USAGE_PATH, dict(self.usage_totals, recent=list(self.usage_recent)))
        except Exception:
            pass

    def usage_summary(self) -> dict:
        self._usage_roll_day()
        api = self.config.get("api") or {}
        try:
            pin = float(api.get("price_in") or 0)
            pout = float(api.get("price_out") or 0)
        except Exception:
            pin = pout = 0.0

        def cost(pt: int, ct: int) -> float:
            return round(pt / 1e6 * pin + ct / 1e6 * pout, 4)

        t = self.usage_totals
        return {
            "today": {"calls": t["day_calls"], "pt": t["day_pt"], "ct": t["day_ct"], "fail": t["day_fail"],
                      "cost": cost(t["day_pt"], t["day_ct"])},
            "total": {"calls": t["calls"], "pt": t["pt"], "ct": t["ct"], "fail": t["fail"],
                      "cost": cost(t["pt"], t["ct"])},
            "recent": list(self.usage_recent),
            "price": {"in": pin, "out": pout},
            "model": (api.get("model") or "").strip(),
        }

    # --- 体检 / 设定分享
    PROFILE_KEYS = ("persona", "me", "worldbook", "rewrite", "memory", "automation", "chat")

    def export_profile(self, with_key: bool = False) -> dict:
        """把"我是谁、世界是什么、我们记得什么"打包成一个文件，换机器也能接上。
        默认绝不带 API Key——分享给朋友时最怕这个漏出去。"""
        prof = {k: copy.deepcopy(self.config.get(k)) for k in self.PROFILE_KEYS}
        prof["ui"] = {k: copy.deepcopy((self.config.get("ui") or {}).get(k))
                      for k in ("theme", "ball_image")}
        out = {
            "kind": "sky-companion-profile",
            "version": APP_VERSION,
            "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "profile": prof,
        }
        if with_key:
            out["api"] = copy.deepcopy(self.config.get("api"))
        return out

    def import_profile(self, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("这不是一个设定文件（读出来不是对象）")
        kind = data.get("kind")
        prof = data.get("profile") if kind == "sky-companion-profile" else data
        if not isinstance(prof, dict):
            raise ValueError("文件里没有 profile 段")
        touched = []
        for k in self.PROFILE_KEYS:
            if k in prof and prof[k] is not None:
                self.config[k] = prof[k]
                touched.append(k)
        ui = prof.get("ui")
        if isinstance(ui, dict):
            for k in ("theme", "ball_image"):
                if k in ui and ui[k] is not None:
                    (self.config.setdefault("ui", {}))[k] = ui[k]
                    touched.append("ui." + k)
        if "api" in data and isinstance(data["api"], dict):
            for k, v in data["api"].items():
                if v:
                    self.config.setdefault("api", {})[k] = v
            touched.append("api")
        if not touched:
            raise ValueError("文件里没有可导入的设定段")
        self.save_config()
        return {"ok": True, "touched": touched, "version": data.get("version")}

    def health(self) -> dict:
        """发布前的一键体检：把"为什么打不进游戏"拆成能看懂的几条。"""
        checks: list[dict] = []

        def add(name: str, ok: bool | None, note: str, level: str = "") -> None:
            checks.append({"name": name, "ok": ok, "note": note,
                           "level": level or ("ok" if ok else "bad")})

        admin = self.bridge._is_admin()
        if admin is None:
            add("管理员权限", None, "非 Windows 环境，跳过", "info")
        else:
            add("管理员权限", admin, "已是管理员" if admin else "不是管理员：游戏若是管理员启动，按键会被系统拦住", "ok" if admin else "bad")

        try:
            st = self.bridge.status()
            win = st.get("window") or {}
            title = win.get("title") or ""
            add("游戏窗口", bool(title), f"已锁定「{title}」" if title else "没找到光遇窗口（开好游戏，或在看屏里填准确标题）")
        except Exception as exc:
            add("游戏窗口", False, f"读窗口失败：{exc}")

        if self._fake:
            add("读屏 / OCR", None, "演示模式，不读真实画面", "info")
        elif getattr(self, "_ocr_error", None):
            add("读屏 / OCR", False, f"OCR 出过错：{self._ocr_error}")
        else:
            add("读屏 / OCR", None, "还没确认。点一次「读一次 OCR」：读不出来多半是缺中文语言包", "warn")

        for mod, label in (("pydirectinput", "pydirectinput（打字的输入后端）"),
                           ("pyautogui", "pyautogui（备用输入后端）"),
                           ("mss", "mss（截图）"),
                           ("PIL", "Pillow（悬浮球头像）")):
            spec = importlib.util.find_spec(mod)
            add(label, spec is not None, "已安装" if spec else "没装：跑一次 install-deps.bat")

        spec = importlib.util.find_spec("tkinter")
        add("悬浮球（tkinter）", spec is not None, "可用" if spec else "系统没带 tkinter，只能用网页")

        spec = importlib.util.find_spec("hotkeys")
        add("全局快捷键", spec is not None,
            "已找到 hotkeys.py" if spec else "hotkeys.py 缺失：F2/F3/F4 不会响应")

        try:
            tmp = str(CONFIG_PATH) + ".probe"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write("ok")
            os.remove(tmp)
            add("配置文件可写", True, "能在安装目录写入 config.json")
        except Exception as exc:
            add("配置文件可写", False, f"写不进安装目录（{exc}）：可能装到了受保护目录，或被安全软件锁住")

        bad = [c for c in checks if c["level"] == "bad"]
        warn = [c for c in checks if c["level"] == "warn"]
        return {"version": APP_VERSION, "checks": checks,
                "summary": ("全都正常" if not bad and not warn else
                            f"{len(bad)} 项要修，{len(warn)} 项待确认"),
                "ok": not bad}


    def _game_is_front(self, title: str) -> bool:
        """前台是不是游戏。不是的话截屏会截到浏览器/桌面——字全读错，还会把网页文字当聊天。"""
        if self._fake or not HAS_WIN32 or not title:
            return True
        try:
            hwnd = self.bridge._hwnd_by_title(title)
            return bool(hwnd) and self.bridge._foreground_hwnd() == hwnd
        except Exception:
            return True  # 拿不准就别拦着，宁可读一次也不全程哑掉

    # --- 自动陪聊
    def _press_log_key(self, press: bool = True) -> None:
        key = str((self.config.get("automation") or {}).get("log_key") or "c").strip().lower() or "c"
        try:
            self.bridge.focus()
        except Exception:
            pass
        try:
            self.bridge.press_key(key if press else "esc", 90)
            time.sleep(float((self.config.get("automation") or {}).get("log_wait") or 0.6))
        except Exception as exc:
            self._append_log("warn", f"聊天记录{'打开' if press else '收起'}失败：{exc}")

    def sync_log_panel(self, turn_on: bool) -> None:
        """上线时按一次 C 把聊天记录摊开并一直留着；下线时 Esc 收起来。

        用户不动的时候，一轮按一次 C 是纯浪费（画面闪、还可能打断动作）。
        按一次、保持打开，之后每轮只截屏，稳得多，也快得多。
        """
        auto = self.config.get("automation") or {}
        if not auto.get("open_log"):
            return
        if turn_on and not self._log_open:
            self._press_log_key(True)
            self._log_open = True
            self._append_log("info", "已摊开聊天记录（带名字的那一屏），之后每轮只截图，不再按键。")
        elif not turn_on and self._log_open:
            self._press_log_key(False)
            self._log_open = False
            self._append_log("info", "聊天记录已收起。")

    def start_auto(self) -> None:
        if self._auto_thread and self._auto_thread.is_alive():
            return
        self._auto_thread = threading.Thread(target=self._auto_loop, name="auto-companion", daemon=True)
        self._auto_thread.start()

    def _auto_loop(self) -> None:
        while not self.stop_flag.is_set():
            time.sleep(0.4)
            auto = self.config.get("automation", {})
            if not auto.get("enabled"):
                self._set_diag("自动陪聊是关的（点右上角「让小光上线」）")
                continue
            interval = float(auto.get("interval") or 4)
            now = time.time()
            if now - self._last_auto_ts < interval:
                continue
            self._last_auto_ts = now
            try:
                self._warn_if_blocked()
                self.auto_step()
            except Exception as exc:
                self._set_diag("报错：" + str(exc)[:120])
                self._append_log("error", f"自动陪聊出错：{exc}\n" + traceback.format_exc(limit=3))
                time.sleep(2)

    def _warn_if_blocked(self) -> None:
        """自动开着却读不到东西时，明确告诉用户卡在哪，而不是一直静默。"""
        st = self.bridge.status()
        if not st.get("ok"):
            key, msg = "script", "自检失败：" + str(st.get("error") or "")
        elif not st.get("window"):
            key, msg = "window", "没找到光遇窗口，这一步先跳过（否则会读到浏览器、桌面的字）。游戏开了、别最小化，标题可在「看屏」里确认。"
        elif getattr(self, "_ocr_error", None):
            key, msg = "ocr", "读屏 OCR 不可用：" + str(self._ocr_error)
        else:
            key = ""
        if not key:
            return
        now = time.time()
        if key == self._warn_key and now - self._warn_ts < 45:
            return
        self._warn_key, self._warn_ts = key, now
        self._append_log("warn", msg)

    def auto_step(self, force: bool = False) -> dict | None:
        if not self.busy.acquire(blocking=False):
            now = time.time()
            self._set_diag("上一步还在跑（读屏/发送没结束），这一步先跳过")
            if now - self._busy_warn_ts > 60:
                self._busy_warn_ts = now
                self._append_log("warn", "自动接话排队中：上一次读屏或发送还没结束。如果一直这样，说明游戏窗口截图卡住了，先按一次「读一次屏幕」看看能不能出图。")
            return None
        try:
            # 冷却：刚发完字，别马上去读自己刚打出来的气泡；刚在网页手动读过屏，也别抢焦点打断人看。
            cool = float((self.config.get("chat") or {}).get("quiet_after_send") or 2.5)
            now_c = time.time()
            if not force and self._sent_ts and now_c - self._sent_ts < cool:
                self._set_diag(f"刚发完字，等 {max(0, cool - (now_c - self._sent_ts)):.1f}s 再看")
                return None
            if not force and self._manual_read_ts and now_c - self._manual_read_ts < 8:
                self._set_diag("你刚在网页手动读了一次屏，先不抢焦点，等你看完")
                return None
            st = self.bridge.status()
            if not st.get("window"):
                self._set_diag("没锁到游戏窗口（会读到浏览器/桌面的字，所以不动）")
                return None
            title = (st.get("window") or {}).get("title") or ""
            if (self.config.get("automation") or {}).get("steal_focus", True) and not self._game_is_front(title):
                # 在网页上点按钮时前台还是浏览器，这时截屏只会截到网页。
                # 先把游戏拉回前台，再读；抢不回来就这轮先不读。
                try:
                    self.bridge.focus()
                    time.sleep(0.3)
                except Exception as exc:
                    self._set_diag(f"前台不是游戏，也没抢回前台（{exc}）")
                    return None
                if not self._game_is_front(title):
                    self._set_diag("前台还不是游戏（可能输入法或别的窗口抢着），这一轮先不读，免得读到网页文字")
                    return None

            auto_cfg0 = self.config.get("automation") or {}
            if auto_cfg0.get("skip_unchanged", True) and not force:
                frame = self._frame_gray()
                ratio = float(auto_cfg0.get("unchanged_ratio") or 0.02)
                diff = self._frame_diff(frame, self._last_frame)
                self._last_frame = frame
                if frame is not None and diff < ratio:
                    self._same_rounds = getattr(self, "_same_rounds", 0) + 1
                    # 只连跳 6 轮，之后强制扫一次，免得 OCR 挂了还以为「画面没变」
                    if self._same_rounds <= 6:
                        self._set_diag(f"画面几乎没变（差 {diff*100:.1f}%），跳过这轮 OCR")
                        return None
                    self._same_rounds = 0
                else:
                    self._same_rounds = 0
            screen = self.read_screen_log() if auto_cfg0.get("open_log") \
                else self.read_screen()
            texts = screen.get("texts") or []
            answered = self._answered_set()
            rich = self.extract_chat_rich(screen)
            raw = [x["text"] for x in rich]
            named_n = sum(1 for x in rich if x["name"])
            use_names = bool((self.config.get("automation") or {}).get("named_mode", True)) \
                and rich and named_n >= max(2, int(len(rich) * 0.5))
            self_names = [x.strip() for x in str((self.config.get("automation") or {}).get("self_names") or "").split(",") if x.strip()]
            me_name = ((self.config.get("persona") or {}).get("name") or "").strip()
            self_names.append(me_name)
            kept: list[str] = []
            dup_hit = ""
            speakers: list[str] = []
            auto_cfg = self.config.get("automation") or {}
            only_names = [x.strip() for x in str(auto_cfg.get("reply_names") or "").split(",") if x.strip()]
            mute_strangers = bool(auto_cfg.get("mute_strangers", True))
            skipped_others = 0
            for item in rich:
                line = item["text"]
                name = item["name"]
                if only_names and name and not any(self._norm(name) == self._norm(x) for x in only_names):
                    skipped_others += 1
                    continue  # 不在「只接这几位」里：当没听见
                if mute_strangers and name and "陌生人" in name:
                    skipped_others += 1
                    continue
                if use_names:
                    if name and any(self._norm(name) == self._norm(sn) for sn in self_names if sn):
                        continue  # 名字就是自己：这条是我说的
                    if not name and self._is_self_echo(line):
                        continue  # 没署名＋内容像自己刚说的
                    if name:
                        if name not in speakers:
                            speakers.append(name)
                        line = f"{name}：{line}"
                elif self._is_self_echo(line):
                    continue
                if self._norm(line) in answered:
                    dup_hit = dup_hit or line
                    continue
                same = self._seen_same(line, float((self.config.get("automation") or {}).get("dedup_seconds") or 240))
                if same:
                    dup_hit = dup_hit or same
                    continue
                kept.append(line)
            lines = self._dedupe_lines([self.rewrite_text(x, "in") for x in kept])
            if dup_hit and not lines:
                self._dup_note = dup_hit
            self._set_diag("读了一次屏", texts=len(texts), lines=len(raw), new=len(lines))
            self._log_empty = 0
            if skipped_others:
                self._set_diag("跳过别人说的", texts=len(texts), lines=len(raw), new=len(lines),
                               note=f"另有 {skipped_others} 行来自名单外的人/陌生人，没接")
            if speakers:
                self._set_diag("读了一次屏（多人）", texts=len(texts), lines=len(raw), new=len(lines),
                               note="说话人：" + "、".join(speakers[:6]))

            if not raw:
                # 记录页可能被谁 Esc 收了：连续两轮空 → 重新摊开再试一次
                if (self.config.get("automation") or {}).get("open_log") and self._log_open:
                    self._log_empty = getattr(self, "_log_empty", 0) + 1
                    if self._log_empty >= 2:
                        self._log_empty = 0
                        self._log_open = False
                        threading.Thread(target=self.sync_log_panel, args=(True,), daemon=True).start()
                        self._set_diag("聊天记录好像被收起来了，正在重新打开")
                        return None
                else:
                    self._log_empty = 0
                if not self._zero_since:
                    self._zero_since = time.time()
                elif time.time() - self._zero_since > 90:
                    self._zero_since = time.time()
                    self._append_log("warn", "读屏连续几次都一个字没读到（聊天区是空的）。确认三点：①游戏没最小化、没被别的窗口盖住；②聊天框真的开着（在游戏里按一次 Enter 试试）；③聊天记录没被滚出显示区域。")
                return None
            self._zero_since = 0.0

            if not lines:
                self._set_diag("读到了，但都是旧话或者小光自己说的")
                now2 = time.time()
                if now2 - getattr(self, "_skip_ts", 0) > 120:
                    self._skip_ts = now2
                    tail = ("；其中「%s」刚回过，只在 OCR 上认差了字" % self._dup_note[:30]) if self._dup_note else ""
                    self._append_log("info", "这一轮读到的都是旧话或小光自己的话，所以没接：" + " / ".join(raw)[:90] + tail)
                return None

            joined = "\n".join(lines)[-300:]
            sig = hashlib.md5(joined.encode("utf-8")).hexdigest()
            if not force and sig == self._last_sig:
                self._set_diag("内容和上一次一模一样，跳过")
                return None
            self._last_sig = sig
            last_npc = ""
            if self.history and self.history[-1].get("role") == "assistant":
                last_npc = self.history[-1]["content"]
            if not force and joined.strip() and joined.strip() == last_npc.strip():
                self._set_diag("读到的正好是小光自己上一句")
                return None

            self._append_log("game", joined, source="screen")
            self._set_diag("在等模型回话", texts=len(texts), lines=len(raw), new=len(lines))
            note = ""
            if use_names and speakers:
                note = ("【这一屏里有多个人在说话】每行开头是说话人的名字，格式「名字：内容」；"
                        "可以直接叫对方名字，不要把人弄混；没有署名的行大概率是你自己刚打的字，不要回应。"
                        "这一屏出现过的名字：" + "、".join(speakers[:6]))
            try:
                reply = self.chat_reply(joined, ocr_text=joined, source="auto", note=note)
            except Exception as exc:
                self._set_diag("模型没回话：" + str(exc)[:100])
                self._append_log("error", "模型调用失败：" + str(exc) + "\n（「接口」面板点「测试连接」能确认 Base URL / Key / 模型名）")
                return None
            for line in lines:
                self._answered.append((self._norm(line), time.time()))
                self._seen.append((self._norm(line), line, time.time()))
            sent: list[str] = []
            if self.config.get("automation", {}).get("auto_send", True):
                try:
                    sent = self.send_to_game(reply)
                except Exception as exc:
                    self._set_diag("打进游戏失败：" + str(exc)[:100])
                    self._append_log("error", "打进游戏失败：" + str(exc))
            self._set_diag("接完一句", texts=len(texts), lines=len(raw), new=len(lines))
            self._append_log("npc", reply, sent=sent, verify=self.bridge.last_verify)
            return {"reply": reply}
        finally:
            self.busy.release()

    def probe(self) -> dict:
        """只检查不接话：把「为什么没反应」逐条摊开给人看。"""
        out: list[dict] = []
        busy = not self.busy.acquire(blocking=False)
        if not busy:
            self.busy.release()
        out.append({"name": "自动陪聊开关", "ok": bool(self.config.get("automation", {}).get("enabled")),
                    "note": "开着" if self.config.get("automation", {}).get("enabled") else "关着，先点「让小光上线」"})
        st = self.bridge.status()
        out.append({"name": "游戏窗口", "ok": bool(st.get("window")),
                    "note": (st.get("window") or {}).get("title") if st.get("window") else "没锁到，到「看屏」点「列出所有窗口」再点光遇那条"})
        out.append({"name": "权限", "ok": bool(st.get("admin")),
                    "note": "管理员" if st.get("admin") else "普通权限，游戏是管理员启动时会丢按键（键盘自检能确认)"})
        out.append({"name": "卡在读取里", "ok": not busy, "note": "没有" if not busy else "上一次读屏还没结束，可能截图卡住"})
        try:
            screen = self.read_screen()
            texts = screen.get("texts") or []
            raw = self.extract_chat(screen)
            answered = self._answered_set()
            fresh = [l for l in raw if not self._is_self_echo(l) and self._norm(l) not in answered]
            out.append({"name": "OCR", "ok": bool(raw), "note": f"识别 {len(texts)} 段，聊天区 {len(raw)} 行"})
            out.append({"name": "新话", "ok": bool(fresh),
                        "note": ("有 " + str(len(fresh)) + " 行：" + " / ".join(fresh)[:60]) if fresh
                        else ("读到 %d 行，但都当成小光自己的话或已经接过的" % len(raw) if raw else "聊天区一行都没读到")})
        except Exception as exc:
            out.append({"name": "读屏", "ok": False, "note": str(exc)[:120]})
        api = self.config.get("api", {})
        out.append({"name": "接口配置", "ok": bool(api.get("api_key") and api.get("model")),
                    "note": f"{(api.get('model') or '没填模型')} @ {normalize_base_url(api.get('base_url', ''))}"})
        return {"steps": out, "auto": bool(self.config.get("automation", {}).get("enabled")),
                "diag": self.diag}

    def demo_step(self, text: str, send: bool = False) -> dict:
        """不用真的开游戏：拿一段「旅人的话」走一遍 读屏→生成→发送 的流程。"""
        text = (text or "").strip()
        if not text:
            raise ValueError("先写一句旅人的话")
        if not self.busy.acquire(blocking=False):
            raise RuntimeError("上一步还没跑完，等几秒再试")
        try:
            self._append_log("game", text, source="demo")
            reply = self.chat_reply(text, ocr_text=text)
            sent: list[str] = []
            if send:
                sent = self.send_to_game(reply)
            self._append_log("npc", reply, sent=sent, verify=self.bridge.last_verify)
            return {"reply": reply, "sent": sent}
        finally:
            self.busy.release()


# ---------------------------------------------------------------- HTTP

def make_handler(app: App, server_ref: dict):

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = f"SkyCompanion/{APP_VERSION}"

        def log_message(self, fmt, *args):  # 静默
            pass

        # --- helpers
        def _send_json(self, obj, code=200):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, data: bytes, ctype: str, code=200):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _read_json(self):
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return {}
            try:
                return json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                return {}

        # --- GET
        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)
            try:
                if path in ("/", "/index.html"):
                    file = WEB_DIR / "index.html"
                    if not file.is_file():
                        return self._send_json({"error": "缺少 web/index.html"}, 500)
                    return self._send_bytes(file.read_bytes(), "text/html; charset=utf-8")

                if path == "/api/state":
                    return self._send_json({
                        "config": app.config,
                        "presets": PRESETS,
                        "version": APP_VERSION,
                        "fake": app._fake,
                        "log": app.log_since(0),
                        "lastLogId": app.log_seq,
                        "game": app.bridge.status(),
                        "diag": app.diag,
                    })

                if path == "/api/log":
                    after = int((query.get("after") or ["0"])[0])
                    return self._send_json({"items": app.log_since(after), "last": app.log_seq})

                if path == "/api/export":
                    fmt = (query.get("fmt") or ["txt"])[0]
                    if fmt not in ("txt", "md"):
                        fmt = "txt"
                    text, fname = app.build_export(fmt)
                    body = text.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Content-Disposition",
                                     'attachment; filename="sky-chat.' + fmt +
                                     '"; filename*=UTF-8\'\'' + quote(fname))
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return

                if path == "/api/memory":
                    mem = app._mem()
                    return self._send_json({
                        "memory": mem,
                        "defaults": {"summary_prompt": DEFAULT_SUMMARY_PROMPT,
                                     "archive_prompt": DEFAULT_ARCHIVE_PROMPT},
                        "history_len": len(app.history),
                        "covered": int(mem.get("covered") or 0),
                        "has_sub": bool(((app.config.get("api_sub") or {}).get("model") or "").strip()),
                    })

                if path == "/api/auto/probe":
                    return self._send_json(app.probe())

                if path == "/api/usage":
                    return self._send_json(app.usage_summary())

                if path == "/api/shots":
                    return self._send_json(shots_info())

                if path == "/api/shots/file":
                    q = urlparse(self.path).query
                    name = parse_qs(q).get("name", [""])[0]
                    fp = shot_path(name)
                    if not fp:
                        return self._send_json({"ok": False, "error": "没有这张图"}, 404)
                    return self._send_bytes(fp.read_bytes(), "image/png")

                if path == "/api/health":
                    return self._send_json(app.health())

                if path == "/api/game/status":
                    return self._send_json(app.bridge.status())

                if path == "/api/game/windows":
                    titles = []
                    try:
                        import pygetwindow as gw
                        for win in gw.getAllWindows():
                            t = (getattr(win, "title", "") or "").strip()
                            if not t:
                                continue
                            titles.append({
                                "title": t,
                                "width": int(getattr(win, "width", 0) or 0),
                                "height": int(getattr(win, "height", 0) or 0),
                                "minimized": bool(getattr(win, "isMinimized", False)),
                            })
                    except Exception as exc:
                        return self._send_json({"error": f"列不出来：{exc}", "windows": []})
                    titles.sort(key=lambda x: (-x["width"] * x["height"], x["title"]))
                    sky = []
                    try:
                        sky = app.bridge._sky_windows()
                    except Exception:
                        sky = []
                    return self._send_json({"windows": titles[:60],
                                            "sky": sky,
                                            "current": (app.config.get("game") or {}).get("window_title") or ""})

                if path == "/api/game/screenshot":
                    try:
                        return self._send_bytes(app.bridge.screenshot_bytes(), "image/png")
                    except Exception as exc:
                        return self._send_json({"error": str(exc)}, 500)

                if path == "/api/game/ocr":
                    # 手动读屏也要先把游戏拉回前台：不然截到的是浏览器/陪聊台，
                    # 网页上的字会被当成「游戏里的聊天」，那才是「读到网页文字」的正主。
                    stole = False
                    front = True
                    try:
                        title = (app.bridge.status().get("window") or {}).get("title") or ""
                        front = app._game_is_front(title)
                        if not front and app.config.get("automation", {}).get("steal_focus", True):
                            app.bridge.focus()
                            time.sleep(0.35)
                            stole = True
                            front = app._game_is_front(title)
                    except Exception:
                        pass
                    screen = app.read_screen()
                    app._manual_read_ts = time.time()
                    rich = app.extract_chat_rich(screen)
                    chat = [x["text"] for x in rich]
                    mine = [x["text"] for x in rich if app._is_self_echo(x["text"])]
                    return self._send_json({
                        "ocr": screen.get("ocr"),
                        "image_size": screen.get("image_size"),
                        "texts": screen.get("texts", []),
                        "chat": [x for x in chat if x not in mine],
                        "self_lines": mine,
                        "named": [{"name": x["name"], "text": x["text"]} for x in rich if x["name"]],
                        "foreground": front,
                        "stole": stole,
                    })

                if path == "/api/prompt":
                    text = (query.get("text") or [""])[0]
                    prompt = compose_system(app.config, text)
                    if app.config.get("chat", {}).get("time_aware", True):
                        try:
                            prompt += "\n\n" + app.time_note()
                        except Exception:
                            pass
                    return self._send_json({"prompt": prompt})

                if path == "/api/worldbook/check":
                    text = (query.get("text") or [""])[0]
                    entries = select_worldbook(app.config, text)
                    bad = []
                    for e in (app.config.get("worldbook") or {}).get("entries") or []:
                        if not e.get("regex"):
                            continue
                        for pat in _entry_keywords(e, regex=True):
                            try:
                                re.compile(pat)
                            except re.error as exc:
                                bad.append({"title": e.get("title") or "未命名", "pattern": pat, "error": str(exc)})
                    return self._send_json({
                        "warns": bad,
                        "active": [
                            {"title": e.get("title"), "priority": e.get("priority"), "constant": bool(e.get("constant")),
                             "regex": bool(e.get("regex")), "hit": e.get("_hit") or "",
                             "keywords": _entry_keywords(e, regex=bool(e.get("regex")))}
                            for e in entries
                        ]
                    })

                if path == "/api/models":
                    api = app.config.get("api", {})
                    base = normalize_base_url(api.get("base_url", "")).replace("/chat/completions", "/models")
                    headers = {"Authorization": f"Bearer {api.get('api_key', '')}"} if api.get("api_key") else {}
                    headers.update(_parse_extra_headers(api.get("extra_headers", "")))
                    try:
                        with urlopen(Request(base, headers=headers), timeout=20) as resp:
                            data = json.loads(resp.read().decode("utf-8", "replace"))
                        ids = [m.get("id") for m in (data.get("data") or []) if isinstance(m, dict)]
                        return self._send_json({"models": ids[:200]})
                    except Exception as exc:
                        return self._send_json({"error": str(exc)}, 500)

                return self._send_json({"error": "not found"}, 404)
            except Exception as exc:
                traceback.print_exc()
                return self._send_json({"error": str(exc)}, 500)

        # --- POST
        def do_POST(self):
            path = urlparse(self.path).path
            try:
                if path == "/api/memory/summarize":
                    try:
                        item = app.summarize(manual=True)
                        return self._send_json({"ok": True, "item": item})
                    except Exception as exc:
                        app._append_log("error", "生成摘要失败：" + str(exc))
                        return self._send_json({"ok": False, "error": str(exc)})

                if path == "/api/memory/summary":
                    body = self._read_json()
                    mem = app._mem()
                    sid = (body.get("id") or "").strip()
                    target = next((x for x in mem.get("summaries", []) if x.get("id") == sid), None)
                    if not target:
                        return self._send_json({"ok": False, "error": "没找到这条摘要"}, 404)
                    if body.get("delete"):
                        mem["summaries"].remove(target)
                        app.save_config()
                        return self._send_json({"ok": True})
                    text = (body.get("text") or "").strip()
                    if not text:
                        return self._send_json({"ok": False, "error": "摘要不能为空"})
                    target["text"] = text
                    target["edited"] = time.time()
                    app.save_config()
                    return self._send_json({"ok": True})

                if path == "/api/memory/archive":
                    body = self._read_json()
                    mem = app._mem()
                    aid = (body.get("id") or "").strip()
                    if aid:
                        target = next((x for x in mem.get("archives", []) if x.get("id") == aid), None)
                        if not target:
                            return self._send_json({"ok": False, "error": "没找到这份档案"}, 404)
                        if body.get("delete"):
                            mem["archives"].remove(target)
                            app.save_config()
                            return self._send_json({"ok": True})
                        text = (body.get("text") or "").strip()
                        if not text:
                            return self._send_json({"ok": False, "error": "档案不能为空"})
                        target["text"] = text
                        target["edited"] = time.time()
                        app.save_config()
                        return self._send_json({"ok": True})
                    try:
                        item = app.build_archive(body.get("ids") or [])
                        return self._send_json({"ok": True, "item": item})
                    except Exception as exc:
                        app._append_log("error", "生成剧情档案失败：" + str(exc))
                        return self._send_json({"ok": False, "error": str(exc)})

                if path == "/api/memory/prompt":
                    body = self._read_json()
                    mem = app._mem()
                    which = "archive_prompt" if (body.get("which") == "archive") else "summary_prompt"
                    if body.get("reset"):
                        mem[which] = DEFAULT_ARCHIVE_PROMPT if which == "archive_prompt" else DEFAULT_SUMMARY_PROMPT
                    else:
                        text = (body.get("text") or "").strip()
                        if not text:
                            return self._send_json({"ok": False, "error": "提示词不能为空"})
                        mem[which] = text
                    app.save_config()
                    return self._send_json({"ok": True, "text": mem[which]})

                if path == "/api/memory/settings":
                    body = self._read_json()
                    mem = app._mem()
                    if "enabled" in body:
                        mem["enabled"] = bool(body["enabled"])
                    if "rounds" in body:
                        mem["rounds"] = max(1, int(body["rounds"] or 8))
                    if "api" in body:
                        mem["api"] = "sub" if body["api"] == "sub" else "main"
                    if "context_depth" in body:
                        mem["context_depth"] = max(4, int(body["context_depth"] or 20))
                    if "use_summaries" in body:
                        mem["use_summaries"] = bool(body["use_summaries"])
                    if "use_archives" in body:
                        mem["use_archives"] = bool(body["use_archives"])
                    app.save_config()
                    return self._send_json({"ok": True, "memory": mem})

                if path == "/api/config":
                    patch = self._read_json()
                    was_on = bool((app.config.get("automation") or {}).get("enabled"))
                    deep_update(app.config, patch)
                    app.save_config()
                    now_on = bool((app.config.get("automation") or {}).get("enabled"))
                    if now_on != was_on:
                        # 上线/下线时顺手摊开/收起聊天记录（只对开了「先按 C」的人）
                        threading.Thread(target=app.sync_log_panel, args=(now_on,), daemon=True).start()
                    return self._send_json({"ok": True})

                if path == "/api/config/rollback":
                    try:
                        r = app.rollback_config()
                        return self._send_json(r)
                    except Exception as exc:
                        return self._send_json({"ok": False, "error": str(exc)})

                if path == "/api/test":
                    patch = self._read_json()
                    cfg = copy.deepcopy(app.config)
                    deep_update(cfg.setdefault("api", {}), patch.get("api") or {})
                    try:
                        text = ""
                        set_usage_kind("测连接")
                        for piece in openai_stream(cfg, [{"role": "user", "content": "只回复两个字：收到"}], stream=False):
                            text = piece
                        return self._send_json({"ok": True, "text": (text or "").strip()[:60]})
                    except Exception as exc:
                        return self._send_json({"ok": False, "error": str(exc)})

                if path == "/api/profile/export":
                    patch = self._read_json()
                    return self._send_json(app.export_profile(with_key=bool(patch.get("with_key"))))

                if path == "/api/rewrite/test":
                    body = self._read_json()
                    text = str(body.get("text") or "")
                    scope = "out" if (body.get("scope") == "out") else "in"
                    cfg = copy.deepcopy(app.config)
                    if isinstance(body.get("rules"), list):
                        cfg.setdefault("rewrite", {})["rules"] = body["rules"]
                    try:
                        fake = _RewriteProbe(cfg)
                        before = text
                        after = fake.rewrite_text(text, scope)
                        hits = 0
                        for rule in (cfg.get("rewrite") or {}).get("rules") or []:
                            if not rule.get("enabled", True):
                                continue
                            sc = (rule.get("scope") or "both").strip()
                            if sc not in ("both", scope):
                                continue
                            pat = (rule.get("pattern") or "").strip()
                            if not pat:
                                continue
                            try:
                                if re.search(pat, before, flags=re.I):
                                    hits += 1
                            except re.error:
                                continue
                        return self._send_json({"ok": True, "before": before,
                                                "after": after, "changed": after != before,
                                                "rules": len((cfg.get("rewrite") or {}).get("rules") or []),
                                                "hits": hits})
                    except Exception as exc:
                        return self._send_json({"ok": False, "error": str(exc)})

                if path == "/api/shots/clear":
                    return self._send_json(clear_shots())

                if path == "/api/shots/open":
                    return self._send_json(open_shots())

                if path == "/api/profile/import":
                    patch = self._read_json()
                    try:
                        return self._send_json(app.import_profile(patch.get("data") or patch))
                    except Exception as exc:
                        return self._send_json({"ok": False, "error": str(exc)})

                if path == "/api/game/send":
                    body = self._read_json()
                    text = (body.get("text") or "").strip()
                    if not text:
                        return self._send_json({"ok": False, "error": "内容为空"}, 400)
                    try:
                        if len(text) > 240:
                            sent = app.send_to_game(text)
                            app._append_log("info", "手动打进游戏：" + " / ".join(sent))
                            return self._send_json({"ok": True, "result": f"分 {len(sent)} 条发送", "sent": sent})
                        result = app.bridge.send_chat(text, assume_open=bool(body.get("assume_open")))
                        app._append_log("info", "手动打进游戏：" + text)
                        return self._send_json({"ok": True, "result": result})
                    except Exception as exc:
                        return self._send_json({"ok": False, "error": str(exc)})

                if path == "/api/game/key":
                    body = self._read_json()
                    key = (body.get("key") or "").strip()
                    if not key:
                        return self._send_json({"ok": False, "error": "按键为空"}, 400)
                    try:
                        result = app.bridge.press_key(key, int(body.get("duration_ms") or 80))
                        return self._send_json({"ok": True, "result": result})
                    except Exception as exc:
                        return self._send_json({"ok": False, "error": str(exc)})

                if path == "/api/game/diag":
                    body = self._read_json()
                    key = (body.get("open_key") or "enter").strip()
                    try:
                        r = app.bridge.diag(key)
                    except Exception as exc:
                        r = {"steps": [{"name": "诊断出错", "ok": False, "note": str(exc)}], "shots": []}
                    return self._send_json(r)

                if path == "/api/game/selfcheck":
                    body = self._read_json()
                    key = (body.get("key") or "space").strip()
                    text = (body.get("text") or "").strip()
                    try:
                        steps = app.run_selfcheck(key, text)
                    except Exception as exc:
                        return self._send_json({"ok": False, "error": str(exc), "steps": []})
                    return self._send_json({"ok": all(s["ok"] for s in steps), "steps": steps})

                if path == "/api/game/window":
                    body = self._read_json()
                    title = (body.get("title") or "").strip()
                    app.bridge._window_note = ""
                    resolved = title
                    matched = False
                    if title:
                        win = app.bridge._match_window(title)
                        if win:
                            resolved = win["title"]
                            matched = True
                    app.config.setdefault("game", {})["window_title"] = resolved
                    app.save_config()
                    note = ""
                    if title and not matched:
                        note = f"没找到标题含「{title}」的窗口；已存下，运行时会自动兜底查找"
                    elif matched and resolved != title:
                        note = f"已换成真实标题「{resolved}」"
                    return self._send_json({"ok": True, "title": resolved, "matched": matched, "note": note})

                if path == "/api/game/focus":
                    try:
                        return self._send_json({"ok": True, "window": app.bridge.focus()})
                    except Exception as exc:
                        return self._send_json({"ok": False, "error": str(exc)})

                if path == "/api/history/clear":
                    app.history = []
                    app._answered.clear()
                    app._recent_sent.clear()
                    app.persist_history()
                    app._append_log("system", "已清空对话记忆")
                    return self._send_json({"ok": True})

                if path == "/api/chat":
                    body = self._read_json()
                    text = (body.get("text") or "").strip()
                    if not text:
                        return self._send_json({"ok": False, "error": "内容为空"}, 400)
                    return self._stream_chat(text, bool(body.get("send")))

                if path == "/api/auto/tick":
                    try:
                        result = app.auto_step()
                        return self._send_json({"ok": True, "result": result})
                    except Exception as exc:
                        return self._send_json({"ok": False, "error": str(exc)})

                if path == "/api/demo":
                    body = self._read_json()
                    try:
                        result = app.demo_step((body.get("text") or "").strip(), bool(body.get("send")))
                        return self._send_json({"ok": True, **result})
                    except Exception as exc:
                        return self._send_json({"ok": False, "error": str(exc)})

                if path == "/api/quit":
                    self._send_json({"ok": True})
                    threading.Thread(target=lambda: (time.sleep(0.3), os._exit(0)), daemon=True).start()
                    return None

                return self._send_json({"error": "not found"}, 404)
            except BrokenPipeError:
                return None
            except Exception as exc:
                traceback.print_exc()
                return self._send_json({"error": str(exc)}, 500)

        # --- 流式对话
        def _stream_chat(self, text: str, send_to_game: bool):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True

            def emit(obj):
                payload = json.dumps(obj, ensure_ascii=False)
                self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
                self.wfile.flush()

            uid = app._append_log("user", text)["id"]
            emit({"meta": {"persona": app.config.get("persona", {}).get("name", ""), "uid": uid}})
            reply = ""
            ok = True
            try:
                messages = app.build_messages(text)
                for piece in openai_stream(app.config, messages, stream=True):
                    reply += piece
                    emit({"delta": piece})
            except Exception as exc:
                ok = False
                emit({"error": str(exc)})

            reply = reply.strip()
            if ok and reply:
                app.history.append({"role": "user", "content": text})
                app.history.append({"role": "assistant", "content": reply})
                app.history = app.history[-120:]
                app.persist_history()
                item = app._append_log("npc", reply)
                nid = item["id"]
                emit({"logged": nid})
                if send_to_game:
                    try:
                        sent = app.send_to_game(reply)
                        item["sent"] = sent
                        item["sent_at"] = time.time()
                        item["verify"] = app.bridge.last_verify
                        emit({"sent": sent, "sid": nid, "verify": app.bridge.last_verify})
                    except Exception as exc:
                        emit({"error": "发送到游戏失败：" + str(exc)})
            emit({"done": True})

        def do_OPTIONS(self):
            self._send_json({"ok": True})

    return Handler


def find_free_port(host: str, start: int) -> int:
    for port in range(start, start + 30):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    return start


def main():
    parser = argparse.ArgumentParser(description="Sky Companion 本地陪聊台")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--mcp-script", default=None, help="sky-mcp-server.py 的绝对路径（放同目录时不用填）")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--ball", action="store_true", help="打开悬浮球（不抢焦点的小卡片）")
    parser.add_argument("--no-ball", action="store_true", help="不打开悬浮球")
    args = parser.parse_args()

    app = App(mcp_script=args.mcp_script)
    port = find_free_port(args.host, args.port)
    handler = make_handler(app, {})
    httpd = ThreadingHTTPServer((args.host, port), handler)
    httpd.daemon_threads = True
    app.start_auto()

    url = f"http://{args.host}:{port}"
    print("=" * 46)
    print("  天空陪聊台 Sky Companion")
    print("=" * 46)
    print(f"  网页地址：{url}")
    print(f"  配置文件：{CONFIG_PATH}")
    print("  关掉这个窗口就停止服务")
    if app._fake:
        print("  （演示模式：不连接真实游戏）")
    print("=" * 46)

    if not args.no_browser:
        threading.Thread(target=lambda: (time.sleep(1.2), __import__("webbrowser").open(url)), daemon=True).start()

    server_thread = threading.Thread(target=httpd.serve_forever, name="http-server", daemon=True)
    server_thread.start()

    want_ball = bool((app.config.get("ui") or {}).get("ball", True)) and not args.no_ball
    if args.ball:
        want_ball = True
    theme = (app.config.get("ui") or {}).get("ball_theme") or "ice"
    shape = (app.config.get("ui") or {}).get("ball_shape") or "dot"
    ball_ok = False
    if want_ball:
        try:
            import ball as ball_mod
            ball_ok = True
        except Exception as exc:
            if isinstance(exc, ImportError) and getattr(exc, "name", "") == "ball":
                print("悬浮球不可用：安装目录里缺 ball.py（安装没复制全）。")
                print("  解决：把压缩包里的 ball.py 复制到本目录，或重新运行「安装.bat」覆盖安装。")
            else:
                print("悬浮球不可用（继续只用网页）：", exc)

    if ball_ok:
        try:
            print("  悬浮球：右上角小卡片，点它不抢游戏焦点")
            ball_mod.start(app, url, theme, shape)
        except Exception as exc:
            print("悬浮球启动失败，转用网页模式：", exc)
            ball_ok = False
    if not ball_ok:
        try:
            while True:
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
    app.stop_flag.set()
    httpd.shutdown()
    httpd.server_close()


if __name__ == "__main__":
    main()
