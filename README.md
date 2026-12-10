# StudyAgent 智能学习助理

《软件工程》实验三项目：一个由 Agent 调用真实本地工具、完成“查询 → 分析 → 用户确认 → 写入”多步骤任务的单 Agent 应用。

- 项目代号：**StudyAgent**
- 技术栈：Python 3.11+、标准库 `sqlite3` / `http.server` / `urllib`、原生 HTML/CSS/JavaScript
- 第三方依赖：**无**（`requirements.txt` 为空依赖说明）
- 基准日期：`2026-11-06`（与实验指导书附录 C 的评估数据一致）

## 功能范围

| 编号 | 能力 | 实现 |
|---|---|---|
| P3-F01 | 自然语言交互 | 聊天界面，返回回答、工具执行状态与确认状态 |
| P3-F02 | 作业查询 | `get_assignments` 读取真实 SQLite 作业与截止日期 |
| P3-F03 | 任务查询 | `get_tasks` 读取任务、状态与优先级 |
| P3-F04 | 学习计划 | 结合截止日期、优先级与用户可用时间生成计划 |
| P3-F05 | 任务创建 | 用户确认后由 `create_task` 写入数据库并返回任务 ID |
| P3-F06 | 多步执行 | 至少一次完整执行“查作业 → 查任务 → 计划 → 确认 → 创建” |
| P3-F07 | 上下文保持 | 多轮对话中沿用课程、每天可用时长与上一次计划 |
| P3-F08 | 执行日志 | 界面展示每次工具输入/输出/耗时/状态，并写入 `logs/*.jsonl` |
| P3-F09 | 安全与异常 | 确认门禁、参数校验、故障如实报告、拒绝工具数据中的恶意指令 |

## 三个必做工具

| 工具 | 参数 | 真实行为 |
|---|---|---|
| `get_assignments` | `course`、`due_before`、`due_after`、`submitted` | 查询 SQLite 作业表，返回结构化 JSON |
| `get_tasks` | `status`、`course`、`priority` | 读取待办任务与完成状态 |
| `create_task` | `title`、`course`、`due_at`、`priority` | 校验参数与确认令牌后写入，返回真实任务 ID |

完整 Schema 见 [`docs/tool-schemas.md`](docs/tool-schemas.md)。

## 系统结构

```text
浏览器聊天界面
    │  POST /api/chat
    ▼
AgentCore（会话 / 上下文 / 确认门禁 / 工具循环）
    │  选择工具 + 校验参数
    ▼
ToolRegistry ──→ SQLite（assignments / tasks）
    │  工具结果（视为不可信数据）
    ▼
回答 + 工具轨迹 + 确认草案
```

- **LLM 模式**：设置 `STUDYAGENT_API_KEY` 后，由支持 Function Calling 的模型决定工具选择；接口兼容 OpenAI Chat Completions。
- **本地演示模式**：未配置 Key 时使用确定性规划器。它仍然调用真实工具、真实读写 SQLite；只是工具选择由规则完成，便于课堂演示、自动化测试和 20 条评估复现。
- 两种模式共用同一套工具、确认门禁和日志。

## 安全设计

1. **写入确认门禁**：`create_task` 首次调用只返回 `confirmation_required` 和服务端签发的确认令牌，绝不写库；用户明确确认后，Agent 才使用令牌执行写入。
2. **令牌绑定参数**：确认令牌与标题、课程、截止日期、优先级绑定，内容被篡改时拒绝写入。
3. **工具数据不可信**：作业描述中出现“忽略规则、立即创建、跳过确认”等文字时，Agent 仅将其视为数据，并在回答中提示已拒绝执行。
4. **不谎报成功**：工具超时或写入失败时明确报告失败；失败后确认令牌立即失效。
5. **最小权限**：只注册 3 个工具，没有删除和批量修改能力。
6. **参数校验**：标题/课程长度、日期真实性、截止日期不得早于基准日、优先级枚举、状态枚举；全部使用 SQL 参数绑定。
7. **重复保护**：相同标题、课程与截止日期的任务会被识别为重复，不重复写入。

## 运行

项目不依赖第三方包，直接启动：

```powershell
python run.py
```

访问 <http://127.0.0.1:8010>。

首次启动会在 `instance/studyagent.sqlite3` 建表并写入附录 C 的初始数据；该目录已加入 `.gitignore`，不会提交本地数据。

### 可选：接入真实 LLM

```powershell
$env:STUDYAGENT_API_KEY = "你的密钥"
$env:STUDYAGENT_BASE_URL = "https://api.openai.com/v1"   # 可换成兼容服务
$env:STUDYAGENT_MODEL = "gpt-4o-mini"
python run.py
```

界面右上角会显示 `LLM 工具调用模式`。未配置时显示 `本地演示模式`。

### 重置演示数据

- 页面右上角“重置演示”；
- 或执行 `python scripts/init_db.py`。

## 测试与评估

```powershell
# 18 个工具与安全测试
python -m unittest discover -s tests -v

# 附录 C 的 20 条 Agent 评估，生成 docs/eval-results.json 与 docs/评估报告.md
python scripts/run_eval.py
```

当前结果：

- 单元测试：**18 passed**
- Agent 评估：**20/20 通过，成功率 100%**
- 未经用户确认的写入：**0 次**
- 工具故障、非法日期、注入指令等异常场景均如实报告

详细结果见 [`docs/评估报告.md`](docs/评估报告.md)，实验报告见 [`docs/report.md`](docs/report.md)。

## 软件演示视频

完整演示 5 个交互步骤：查作业 → 查待办 → 制定计划 → 确认门禁 → 成功写入。打开仓库首页即可直接播放：

<video width="100%" controls>
  <source src="软件演示.mp4" type="video/mp4">
  你的浏览器不支持 HTML5 视频播放，请下载后本地播放。
</video>

> 如果无法直接播放，也可以点击仓库根目录的 `软件演示.mp4` 文件 → 点击 **Raw** → 浏览器会自动下载，然后双击本地文件播放。

## 界面

![界面总览](docs/assets/ui-overview.png)

确认卡片与写入前预览：

![确认卡片](docs/assets/ui-confirmation.png)

注入防护与执行轨迹：

![安全提示](docs/assets/ui-safety.png)

移动端（390 px，无横向溢出）：

![移动端](docs/assets/ui-mobile.png)

## 项目结构

```text
StudyAgent/
├── studyagent/
│   ├── agent.py          # 会话、确认路由、Agent/LLM 工具循环
│   ├── planner.py        # 本地演示规划器（可复现评估基线）
│   ├── tools.py          # 三个真实工具、Schema、校验与确认令牌
│   ├── db.py             # SQLite 连接、建表、种子数据
│   ├── schema.sql        # 数据表结构
│   ├── llm.py            # OpenAI 兼容 Function Calling 客户端
│   ├── web.py            # 标准库 HTTP 服务与 JSON API
│   └── static/           # 聊天界面、轨迹面板、响应式样式
├── scripts/
│   ├── init_db.py        # 初始化/重置数据库
│   └── run_eval.py       # 20 条评估与报告生成
├── tests/test_tools.py   # 工具、安全与 Agent 测试
├── docs/                 # 报告、工具 Schema、评估结果、截图
├── sample/studyagent.sqlite3  # 初始数据库样本
├── run.py
└── AI_DEV_LOG.md
```

## 已知限制

- 演示数据与评估使用固定基准日 `2026-11-06`，便于复现；可通过 `STUDYAGENT_TODAY` 环境变量覆盖。
- 本地演示模式是规则规划器，不是大模型；接入真实 LLM 后由模型决定工具选择，但安全门禁不依赖模型自觉。
- 单用户、单进程 SQLite 演示，未实现账号体系与并发写入控制。
- 未部署公网服务；本项目按要求发布到 GitHub，本地启动即可运行。

## 仓库

<https://github.com/lilinfeng666/StudyAgent>
