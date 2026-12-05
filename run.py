"""本地启动入口：python run.py"""

from __future__ import annotations

from studyagent import config
from studyagent.db import init_database
from studyagent.web import StudyAgentServer


def main() -> None:
    init_database(config.DEFAULT_DB_PATH, seed=True)
    StudyAgentServer(config.DEFAULT_DB_PATH).serve()


if __name__ == "__main__":
    main()
