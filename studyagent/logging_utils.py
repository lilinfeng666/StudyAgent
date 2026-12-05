"""执行轨迹日志：内存一份给界面，JSONL 一份落盘。"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path


class TraceLog:
    def __init__(self, log_dir: str | Path, session_id: str):
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.session_id = session_id
        self._lock = threading.Lock()
        self._file = self.log_dir / f"agent-{datetime.now():%Y%m%d}.jsonl"

    def write(self, event: str, **fields) -> None:
        record = {
            "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
            "session": self.session_id,
            "event": event,
            **fields,
        }
        line = json.dumps(record, ensure_ascii=False, default=str)
        with self._lock:
            with self._file.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
