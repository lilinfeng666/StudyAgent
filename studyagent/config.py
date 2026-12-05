"""StudyAgent 的路径、基准日期与运行模式配置。"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSTANCE_DIR = ROOT / "instance"
DEFAULT_DB_PATH = INSTANCE_DIR / "studyagent.sqlite3"
LOG_DIR = ROOT / "logs"
STATIC_DIR = Path(__file__).resolve().parent / "static"

# 实验指导书附录 C 规定固定测试基准日为 2026-11-06。
BASE_DATE = os.environ.get("STUDYAGENT_TODAY", "2026-11-06")

API_KEY = os.environ.get("STUDYAGENT_API_KEY", "").strip()
BASE_URL = os.environ.get("STUDYAGENT_BASE_URL", "https://api.openai.com/v1").rstrip("/")
MODEL = os.environ.get("STUDYAGENT_MODEL", "gpt-4o-mini")

HOST = os.environ.get("STUDYAGENT_HOST", "127.0.0.1")
PORT = int(os.environ.get("STUDYAGENT_PORT", "8010"))

MAX_TOOL_ROUNDS = 6


def runtime_mode() -> str:
    """有 API Key 时为 llm，否则使用可复现的本地演示规划器。"""
    return "llm" if API_KEY else "offline"
