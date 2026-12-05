"""初始化或重置演示数据库。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from studyagent import config  # noqa: E402
from studyagent.db import reset_database  # noqa: E402


if __name__ == "__main__":
    path = reset_database(config.DEFAULT_DB_PATH)
    print(f"数据库已重建：{path}")
    print(f"基准日期：{config.BASE_DATE}")
