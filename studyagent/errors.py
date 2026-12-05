"""工具与 Agent 的统一错误类型。"""

from __future__ import annotations


class ToolError(Exception):
    """工具执行失败。code 用于 UI 与评估脚本区分失败类型。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message
