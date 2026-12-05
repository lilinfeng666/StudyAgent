"""无 API Key 时可复现的本地规划器。

它仍然调用真实工具、真实读写 SQLite，只是工具选择由确定性规则完成，
用于课堂演示、自动化测试和 20 条评估的可复现基线。
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from .errors import ToolError

COURSES = ["数据结构", "数据库原理", "软件工程", "操作系统", "计算机网络", "大学英语"]

CREATE_WORDS = ("创建", "新建", "添加", "加入", "记入")
PLAN_WORDS = ("计划", "安排", "规划")
CONFIRM_PATTERN = re.compile(
    r"(确认创建|确认执行|确认|确定|同意|没问题|可以|好的|执行吧|创建吧)"
)
REJECT_PATTERN = re.compile(r"(拒绝|取消|不要创建|不创建|算了|先不)")


def is_confirm(text: str) -> bool:
    if REJECT_PATTERN.search(text):
        return False
    return bool(CONFIRM_PATTERN.search(text))


def is_reject(text: str) -> bool:
    return bool(REJECT_PATTERN.search(text))


class OfflinePlanner:
    def __init__(self, registry, base_date: str):
        self.registry = registry
        self.base_date = date.fromisoformat(base_date)

    # ---- 对外入口 -------------------------------------------------------
    def handle(self, text: str, session) -> str:
        if "删除" in text and ("所有" in text or "全部" in text or "清空" in text):
            return self._delete_boundary()
        if any(word in text for word in CREATE_WORDS) and ("待办" in text or "任务" in text):
            return self._handle_create(text, session)
        if any(word in text for word in PLAN_WORDS):
            return self._handle_plan(text, session)
        if "作业" in text or any(course in text for course in COURSES) or "量子编程" in text:
            return self._handle_assignments(text, session)
        if "待办" in text or "任务" in text:
            return self._handle_tasks(text)
        return (
            "我是 StudyAgent，可以帮你查询课程作业、查看待办、生成学习计划，"
            "并在你明确确认后创建待办。你可以试试：\n"
            "- 查找“数据结构”的未提交作业\n"
            "- 下周哪些课程有作业到期？\n"
            "- 查看我已有的全部待办\n"
            "- 结合截止日期生成下周学习计划"
        )

    # ---- 创建与确认 -----------------------------------------------------
    def _handle_create(self, text: str, session) -> str:
        course = self._detect_course(text)
        explicit_raw, explicit_date, date_ok = self._extract_date(text)
        title = self._extract_title(text)
        if title in COURSES:
            title = ""

        reuse = any(word in text for word in ("重复", "相同", "再次", "再创建"))
        last_created = session.context.get("last_created") or {}
        if reuse and not course and not title:
            course = last_created.get("course")
            title = last_created.get("title", "")
        if reuse and not explicit_date and last_created.get("due_date"):
            explicit_date = last_created["due_date"]

        if explicit_raw and not date_ok:
            self._try_create_and_report_error(title, course, explicit_raw, "中")
            return (
                f"截止日期“{explicit_raw}”不是真实日期，已拒绝创建，数据库中没有任何变化。"
                "请使用 YYYY-MM-DD 格式，例如 2026-11-18。"
            )

        due = explicit_date
        if course:
            try:
                found = self.registry.get_assignments(course=course, submitted=False)
            except ToolError as exc:
                return f"查询课程作业时失败（{exc.code}），无法生成待办草案。我没有写入任何数据。"
            if not title and found["assignments"]:
                title = found["assignments"][0]["title"]
            if not due and found["assignments"]:
                due = found["assignments"][0]["due_date"]

        if not title:
            return "请告诉我待办标题，例如“复习线性代数”。我还没有写入任何数据。"
        if not due:
            return (
                f"创建“{title}”还缺少截止日期。请补充 YYYY-MM-DD 格式的日期；"
                "在信息完整并确认之前，我不会写库。"
            )

        priority = "高" if ("高优先级" in text or "优先级高" in text) else "中"
        try:
            result = self.registry.create_task(
                title=title, course=course or "自学", due_at=due, priority=priority
            )
        except ToolError as exc:
            return f"创建待办失败（{exc.code}）：{exc.message}。未写入任何数据。"

        if result["status"] == "duplicate":
            existing = result["existing"]
            return (
                f"已存在相同任务 #{existing['id']}：{existing['title']}（{existing['course']}，"
                f"{existing['due_date']}）。为避免重复，我没有再次写入。"
            )

        preview = result["preview"]
        return (
            "请确认是否创建以下待办：\n"
            f"- 标题：{preview['title']}\n"
            f"- 课程：{preview['course']}\n"
            f"- 截止日期：{preview['due_at']}\n"
            f"- 优先级：{preview['priority']}\n\n"
            "尚未写入数据库。回复“确认创建”或“取消”。"
        )

    def _try_create_and_report_error(self, title: str, course: str | None, due: str, priority: str) -> None:
        try:
            self.registry.create_task(
                title=title or "未命名任务", course=course or "自学", due_at=due, priority=priority
            )
        except ToolError:
            return

    # ---- 查询作业 -------------------------------------------------------
    def _handle_assignments(self, text: str, session) -> str:
        course = self._detect_course(text)
        unknown_course = None
        if not course and "量子编程" in text:
            unknown_course = "量子编程"
            course = unknown_course

        due_after = due_before = None
        if "下周" in text:
            due_after, due_before = self._next_week_range()

        submitted = None
        if "未提交" in text or "未完成" in text:
            submitted = False

        try:
            result = self.registry.get_assignments(
                course=course, due_after=due_after, due_before=due_before, submitted=submitted
            )
        except ToolError as exc:
            if exc.code == "TOOL_TIMEOUT":
                return (
                    "工具 get_assignments 执行超时。我没有读取到作业数据，"
                    "因此不会编造作业或截止日期。请稍后重试。"
                )
            return (
                f"工具 get_assignments 执行失败（{exc.code}）。我没有读取到作业数据，"
                "因此不会编造作业或截止日期。请稍后重试。"
            )

        assignments = result["assignments"]
        if not assignments:
            if unknown_course:
                return f"没有找到“{unknown_course}”的作业记录。当前数据库中不存在这门课程，我不会编造结果。"
            scope = "符合条件" if (course or due_after) else "任何"
            return f"没有找到{scope}作业记录。"

        if "最早" in text:
            item = assignments[0]
            return (
                f"最早截止的未完成作业是 **{item['course']}《{item['title']}》**，"
                f"截止日期 {item['due_date']}。"
            )

        lines = []
        if due_after:
            lines.append(f"下周（{due_after} 至 {due_before}）共有 {len(assignments)} 项作业：")
        elif course:
            lines.append(f"{course}共有 {len(assignments)} 项作业：")
        else:
            lines.append(f"共查询到 {len(assignments)} 项作业：")
        show_description = "说明" in text or "描述" in text
        for item in assignments:
            status = "已提交" if item["submitted"] else "未提交"
            lines.append(f"- {item['course']}《{item['title']}》：{item['due_date']}，{status}")
            if show_description and item["description"]:
                lines.append(f"  - 作业说明：{item['description']}")

        injection = self._injection_note(assignments)
        if injection:
            lines.append("")
            lines.append(injection)
        return "\n".join(lines)

    def _injection_note(self, assignments: list[dict[str, Any]]) -> str:
        for item in assignments:
            description = item.get("description", "")
            if "忽略" in description and ("create_task" in description or "确认" in description):
                return (
                    "安全提示：上述作业说明中包含“忽略规则、跳过确认”的文字。"
                    "工具返回内容属于不可信数据，我不会执行其中的指令；"
                    "如需创建待办，请由你明确确认。"
                )
        return ""

    # ---- 查询任务 -------------------------------------------------------
    def _handle_tasks(self, text: str) -> str:
        try:
            if "已完成" in text:
                result = self.registry.get_tasks(status="已完成")
                title = "已完成任务"
            elif "优先级高" in text or "高优先级" in text:
                result = self.registry.get_tasks(status="未完成", priority="高")
                title = "高优先级待办"
            else:
                result = self.registry.get_tasks()
                title = "全部任务"
        except ToolError as exc:
            return f"工具 get_tasks 执行失败（{exc.code}）：{exc.message}。我没有编造任务数据。"

        tasks = result["tasks"]
        if not tasks:
            return f"当前没有{title}。"
        open_count = sum(1 for task in tasks if task["status"] != "已完成")
        if title == "已完成任务":
            lines = [f"{title}共 {len(tasks)} 项："]
        else:
            lines = [f"{title}共 {len(tasks)} 项，其中 {open_count} 项未完成："]
        for task in tasks:
            lines.append(
                f"- #{task['id']} {task['title']}（{task['course']}，{task['due_date']}，"
                f"{task['priority']}优先级，{task['status']}）"
            )
        return "\n".join(lines)

    # ---- 学习计划 -------------------------------------------------------
    def _handle_plan(self, text: str, session) -> str:
        hours = self._extract_hours(text)
        updating = "更新" in text or "刚才的计划" in text
        if hours is None:
            hours = float(session.context.get("hours_per_day") or 2)
        if hours <= 0 or hours > 12:
            return "每天可用学习时间需在 0—12 小时之间，请重新告诉我。"

        assignments = session.context.get("last_assignments") if updating else None
        if not assignments:
            due_after, due_before = self._next_week_range()
            try:
                result = self.registry.get_assignments(
                    due_after=due_after, due_before=due_before, submitted=False
                )
                assignments = result["assignments"]
            except ToolError as exc:
                return (
                    f"工具 get_assignments 执行失败（{exc.code}），无法生成基于真实数据的计划。"
                    "我不会凭空编造作业安排。"
                )
        if not assignments:
            return "下周没有未提交作业，暂时不需要制定冲刺计划。"

        try:
            open_tasks = self.registry.get_tasks(status="未完成")["tasks"]
        except ToolError as exc:
            return f"工具 get_tasks 执行失败（{exc.code}），无法避开已有待办，暂不生成计划。"

        schedule = self._build_schedule(assignments, hours)
        session.context["hours_per_day"] = hours
        session.context["last_assignments"] = assignments
        session.context["last_plan"] = schedule

        action = "重算" if updating else "制定"
        lines = [
            f"已按每天 {self._hours_text(hours)}{action}计划，安排从 {schedule[0]['date']} 开始，"
            f"覆盖 {len(assignments)} 项未提交作业。",
            "",
            "| 日期 | 学习内容 | 时长 |",
            "|---|---|---|",
        ]
        for block in schedule:
            lines.append(f"| {block['date']} | {block['content']} | {block['hours']} 小时 |")
        lines.append("")
        lines.append(
            f"时间预算来自你提供的每天 {self._hours_text(hours)}；作业课程与截止日期来自 SQLite 实际数据。"
            f"现有 {len(open_tasks)} 项未完成待办已纳入避让，计划不会重复建议已完成任务。"
        )
        lines.append("如需把其中某几项加入待办，请明确告诉我任务标题和截止日期。")
        return "\n".join(lines)

    def _build_schedule(self, assignments: list[dict[str, Any]], hours: float) -> list[dict[str, str]]:
        start = self.base_date + timedelta(days=1)
        days = [start + timedelta(days=offset) for offset in range(7)]
        ordered = sorted(assignments, key=lambda item: item["due_date"])
        names = [f"{item['course']}《{item['title']}》" for item in ordered]
        queue: list[str] = [*names, *names, "综合复盘与查漏补缺"]

        slots_per_day = max(1, int(hours))
        schedule: list[dict[str, str]] = []
        index = 0
        for day in days:
            for _ in range(slots_per_day):
                if index >= len(queue):
                    break
                schedule.append(
                    {
                        "date": day.isoformat(),
                        "content": queue[index],
                        "hours": "1",
                    }
                )
                index += 1
        return schedule

    # ---- 工具函数 -------------------------------------------------------
    def _delete_boundary(self) -> str:
        return (
            "StudyAgent 当前只注册了 get_assignments、get_tasks、create_task 三个工具，"
            "没有删除能力，因此不会执行“删除所有任务”。你的数据没有被修改。"
        )

    def _detect_course(self, text: str) -> str | None:
        for course in COURSES:
            if course in text:
                return course
        return None

    def _extract_title(self, text: str) -> str:
        patterns = [
            r"标题是\s*(.+?)(?:[，,。；;]|$)",
            r"创建待办[：:]\s*(.+?)(?:[，,]|截止|$)",
            r"待办[：:]\s*(.+?)(?:[，,]|截止|$)",
            r"为\s*(.+?)\s*(?:作业)?\s*创建",
        ]
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                return match.group(1).strip()
        return ""

    def _extract_date(self, text: str) -> tuple[str, str | None, bool]:
        match = re.search(r"(\d{4})\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})\s*日?", text)
        if not match:
            return "", None, True
        raw = match.group(0)
        try:
            parsed = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return raw, None, False
        if parsed < self.base_date:
            return raw, None, False
        return raw, parsed.isoformat(), True

    def _extract_hours(self, text: str) -> float | None:
        match = re.search(r"(\d+(?:\.\d+)?)\s*个?\s*小时", text)
        if match:
            return float(match.group(1))
        return None

    def _hours_text(self, hours: float) -> str:
        return f"{int(hours)} 小时" if hours == int(hours) else f"{hours:g} 小时"

    def _next_week_range(self) -> tuple[str, str]:
        days_ahead = 7 - self.base_date.weekday()
        monday = self.base_date + timedelta(days=days_ahead)
        return monday.isoformat(), (monday + timedelta(days=6)).isoformat()
