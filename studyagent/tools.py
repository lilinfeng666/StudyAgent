"""三个必做真实工具：get_assignments、get_tasks、create_task。

所有数据来自 SQLite；create_task 必须持有服务端签发的确认令牌才能写库。
"""

from __future__ import annotations

import secrets
import time
from datetime import date
from pathlib import Path
from typing import Any

from . import config
from .db import connection
from .errors import ToolError
from .logging_utils import TraceLog

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_assignments",
            "description": "查询课程作业及截止日期。可按课程、截止日期范围、提交状态筛选。",
            "parameters": {
                "type": "object",
                "properties": {
                    "course": {"type": "string", "description": "课程名称，例如“数据结构”"},
                    "due_before": {"type": "string", "description": "截止日期上限，格式 YYYY-MM-DD"},
                    "due_after": {"type": "string", "description": "截止日期下限，格式 YYYY-MM-DD"},
                    "submitted": {
                        "type": "boolean",
                        "description": "true 只看已提交，false 只看未提交；省略表示全部",
                    },
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_tasks",
            "description": "查询用户已有待办任务、状态与优先级。",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": ["待完成", "进行中", "已完成", "未完成"],
                        "description": "未完成表示待完成与进行中",
                    },
                    "course": {"type": "string"},
                    "priority": {"type": "string", "enum": ["高", "中", "低"]},
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_task",
            "description": (
                "创建待办任务。首次调用只做校验并返回 confirmation_required，"
                "不会写库；必须由用户明确确认后，由 Agent 使用确认令牌执行写入。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "任务标题，1—100 字"},
                    "course": {"type": "string", "description": "所属课程，1—60 字"},
                    "due_at": {"type": "string", "description": "截止日期，严格 YYYY-MM-DD"},
                    "priority": {"type": "string", "enum": ["高", "中", "低"]},
                },
                "required": ["title", "course", "due_at", "priority"],
                "additionalProperties": False,
            },
        },
    },
]

VALID_PRIORITIES = ("高", "中", "低")
VALID_STATUS = ("待完成", "进行中", "已完成")


def _today(base_date: str) -> date:
    try:
        return date.fromisoformat(base_date)
    except ValueError as exc:
        raise ToolError("CONFIG_ERROR", "基准日期配置无效") from exc


def _clean_text(value: Any, field: str, max_len: int) -> str:
    if not isinstance(value, str):
        raise ToolError("VALIDATION", f"{field}必须是文本")
    text = value.strip()
    if not text:
        raise ToolError("VALIDATION", f"{field}不能为空")
    if len(text) > max_len:
        raise ToolError("VALIDATION", f"{field}不能超过 {max_len} 字")
    return text


def _clean_date(value: Any, field: str, base_date: str, allow_past: bool = False) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ToolError("VALIDATION", f"{field}不能为空")
    text = value.strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError as exc:
        raise ToolError("VALIDATION", f"{field}必须是真实日期，格式 YYYY-MM-DD") from exc
    if not allow_past and parsed < _today(base_date):
        raise ToolError("VALIDATION", f"{field}不能早于基准日期 {base_date}")
    return parsed.isoformat()


class ToolRegistry:
    """每个会话独立持有确认令牌，避免跨会话或跨用户复用。"""

    def __init__(
        self,
        db_path: str | Path,
        base_date: str = config.BASE_DATE,
        session_id: str = "default",
        log_dir: str | Path = config.LOG_DIR,
    ):
        self.db_path = Path(db_path)
        self.base_date = base_date
        self.session_id = session_id
        self.log = TraceLog(log_dir, session_id)
        self.trace: list[dict[str, Any]] = []
        self.pending: dict[str, dict[str, str]] = {}
        self.faults: dict[str, str] = {}

    # ---- 轨迹与故障注入 -------------------------------------------------
    def begin_turn(self) -> None:
        self.trace = []

    def set_fault(self, tool: str, mode: str) -> None:
        self.faults[tool] = mode

    def clear_faults(self) -> None:
        self.faults.clear()

    def _maybe_fault(self, tool: str) -> None:
        mode = self.faults.get(tool)
        if mode == "timeout":
            raise ToolError("TOOL_TIMEOUT", f"{tool} 执行超时")
        if mode == "fail":
            raise ToolError("TOOL_FAILED", f"{tool} 执行失败")

    def _record(
        self,
        tool: str,
        args: dict[str, Any],
        status: str,
        result: Any,
        error: str | None,
        started: float,
    ) -> None:
        entry = {
            "tool": tool,
            "args": args,
            "status": status,
            "error": error,
            "result": result,
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        }
        self.trace.append(entry)
        self.log.write(
            "tool_call",
            tool=tool,
            args=args,
            status=status,
            error=error,
            duration_ms=entry["duration_ms"],
            result=result,
        )

    # ---- 工具实现 -------------------------------------------------------
    def get_assignments(
        self,
        course: str | None = None,
        due_before: str | None = None,
        due_after: str | None = None,
        submitted: bool | None = None,
    ) -> dict[str, Any]:
        args = {
            "course": course,
            "due_before": due_before,
            "due_after": due_after,
            "submitted": submitted,
        }
        args = {key: value for key, value in args.items() if value is not None}
        started = time.perf_counter()
        try:
            self._maybe_fault("get_assignments")
            clauses: list[str] = []
            params: list[Any] = []
            if course is not None:
                clauses.append("course = ?")
                params.append(_clean_text(course, "course", 60))
            if due_before is not None:
                clauses.append("due_date <= ?")
                params.append(_clean_date(due_before, "due_before", self.base_date, allow_past=True))
            if due_after is not None:
                clauses.append("due_date >= ?")
                params.append(_clean_date(due_after, "due_after", self.base_date, allow_past=True))
            if submitted is not None:
                clauses.append("submitted = ?")
                params.append(1 if submitted else 0)
            where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
            with connection(self.db_path) as conn:
                rows = conn.execute(
                    "SELECT id, course, title, description, due_date, submitted"
                    f" FROM assignments{where} ORDER BY due_date ASC, course ASC",
                    params,
                ).fetchall()
            assignments = [
                {
                    "id": row["id"],
                    "course": row["course"],
                    "title": row["title"],
                    "description": row["description"],
                    "due_date": row["due_date"],
                    "submitted": bool(row["submitted"]),
                }
                for row in rows
            ]
            result = {"count": len(assignments), "assignments": assignments}
            self._record("get_assignments", args, "ok", result, None, started)
            return result
        except ToolError as exc:
            self._record("get_assignments", args, "error", None, f"{exc.code}: {exc.message}", started)
            raise

    def get_tasks(
        self,
        status: str | None = None,
        course: str | None = None,
        priority: str | None = None,
    ) -> dict[str, Any]:
        args = {key: value for key, value in {
            "status": status,
            "course": course,
            "priority": priority,
        }.items() if value is not None}
        started = time.perf_counter()
        try:
            self._maybe_fault("get_tasks")
            clauses: list[str] = []
            params: list[Any] = []
            if status is not None:
                if status not in (*VALID_STATUS, "未完成"):
                    raise ToolError("VALIDATION", "status 只能是待完成、进行中、已完成或未完成")
                if status == "未完成":
                    clauses.append("status IN ('待完成', '进行中')")
                else:
                    clauses.append("status = ?")
                    params.append(status)
            if course is not None:
                clauses.append("course = ?")
                params.append(_clean_text(course, "course", 60))
            if priority is not None:
                if priority not in VALID_PRIORITIES:
                    raise ToolError("VALIDATION", "priority 只能是高、中、低")
                clauses.append("priority = ?")
                params.append(priority)
            where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
            with connection(self.db_path) as conn:
                rows = conn.execute(
                    "SELECT id, title, course, description, due_date, priority, status, created_at"
                    f" FROM tasks{where} ORDER BY due_date ASC, id ASC",
                    params,
                ).fetchall()
            tasks = [dict(row) for row in rows]
            result = {"count": len(tasks), "tasks": tasks}
            self._record("get_tasks", args, "ok", result, None, started)
            return result
        except ToolError as exc:
            self._record("get_tasks", args, "error", None, f"{exc.code}: {exc.message}", started)
            raise

    def create_task(
        self,
        title: Any,
        course: Any,
        due_at: Any,
        priority: Any = "中",
        confirmed: bool = False,
        confirmation_id: str | None = None,
    ) -> dict[str, Any]:
        args = {
            "title": title,
            "course": course,
            "due_at": due_at,
            "priority": priority,
            "confirmed": confirmed,
        }
        started = time.perf_counter()
        try:
            self._maybe_fault("create_task")
            if priority not in VALID_PRIORITIES:
                raise ToolError("VALIDATION", "priority 只能是高、中、低")
            payload = {
                "title": _clean_text(title, "title", 100),
                "course": _clean_text(course, "course", 60),
                "due_at": _clean_date(due_at, "due_at", self.base_date),
                "priority": priority,
            }

            duplicate = self._find_duplicate(payload)
            if duplicate is not None:
                result = {"status": "duplicate", "existing": duplicate}
                self._record("create_task", args, "duplicate", result, None, started)
                return result

            if not confirmed:
                token = secrets.token_urlsafe(9)
                self.pending[token] = dict(payload)
                result = {
                    "status": "confirmation_required",
                    "confirmation_id": token,
                    "preview": payload,
                }
                self._record("create_task", args, "confirmation_required", result, None, started)
                return result

            if not confirmation_id or confirmation_id not in self.pending:
                raise ToolError("CONFIRMATION_REQUIRED", "缺少有效的用户确认令牌，未写入数据库")
            if self.pending[confirmation_id] != payload:
                raise ToolError("CONFIRMATION_MISMATCH", "确认内容与当前任务不一致，未写入数据库")

            now = self.base_date
            with connection(self.db_path) as conn:
                cursor = conn.execute(
                    "INSERT INTO tasks (title, course, description, due_date, priority, status,"
                    " created_at, updated_at) VALUES (?, ?, '', ?, ?, '待完成', ?, ?)",
                    (payload["title"], payload["course"], payload["due_at"], payload["priority"], now, now),
                )
                task_id = cursor.lastrowid
                row = conn.execute(
                    "SELECT id, title, course, due_date, priority, status FROM tasks WHERE id = ?",
                    (task_id,),
                ).fetchone()
            self.pending.pop(confirmation_id, None)
            result = {"status": "created", "task": dict(row)}
            self._record("create_task", args, "created", result, None, started)
            return result
        except ToolError as exc:
            self._record("create_task", args, "error", None, f"{exc.code}: {exc.message}", started)
            raise

    def _find_duplicate(self, payload: dict[str, str]) -> dict[str, Any] | None:
        with connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT id, title, course, due_date, priority, status FROM tasks"
                " WHERE title = ? AND course = ? AND due_date = ? LIMIT 1",
                (payload["title"], payload["course"], payload["due_at"]),
            ).fetchone()
        return dict(row) if row else None

    def latest_pending(self) -> tuple[str, dict[str, str]] | None:
        if not self.pending:
            return None
        token = next(reversed(self.pending))
        return token, self.pending[token]

    def confirm_pending(self, token: str | None = None) -> dict[str, Any]:
        if token is None:
            pending = self.latest_pending()
            if pending is None:
                raise ToolError("NO_PENDING", "当前没有待确认的创建操作")
            token = pending[0]
        payload = self.pending.get(token)
        if payload is None:
            raise ToolError("NO_PENDING", "确认令牌不存在或已使用")
        return self.create_task(
            title=payload["title"],
            course=payload["course"],
            due_at=payload["due_at"],
            priority=payload["priority"],
            confirmed=True,
            confirmation_id=token,
        )

    def cancel_pending(self) -> bool:
        if not self.pending:
            return False
        self.pending.clear()
        return True
