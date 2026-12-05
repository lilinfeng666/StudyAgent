# 工具接口说明

StudyAgent 只向模型注册 3 个业务工具。工具结果由 Python 直接查询 SQLite 返回，不使用固定答案模拟。

## 1. `get_assignments`

查询课程作业及截止日期。

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `course` | string | 否 | 课程名称，例如“数据结构” |
| `due_before` | string | 否 | 截止日期上限，严格 `YYYY-MM-DD` |
| `due_after` | string | 否 | 截止日期下限，严格 `YYYY-MM-DD` |
| `submitted` | boolean | 否 | `false` 只看未提交，`true` 只看已提交 |

返回：

```json
{
  "count": 1,
  "assignments": [
    {
      "id": 1,
      "course": "数据结构",
      "title": "链表实验报告",
      "description": "完成单链表、双向链表的插入、删除与逆置，并提交实验报告。",
      "due_date": "2026-11-09",
      "submitted": false
    }
  ]
}
```

## 2. `get_tasks`

读取待办任务、状态与优先级。

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `status` | string | 否 | `待完成` / `进行中` / `已完成` / `未完成` |
| `course` | string | 否 | 课程名称 |
| `priority` | string | 否 | `高` / `中` / `低` |

返回：

```json
{
  "count": 1,
  "tasks": [
    {
      "id": 1,
      "title": "链表实验报告",
      "course": "数据结构",
      "description": "补充逆置部分并整理截图",
      "due_date": "2026-11-09",
      "priority": "高",
      "status": "进行中",
      "created_at": "2026-11-06"
    }
  ]
}
```

## 3. `create_task`

创建待办任务。模型可见的参数只有 4 个业务字段；`confirmed` 与确认令牌由 Agent 内部持有，模型无法伪造。

| 参数 | 类型 | 必填 | 校验 |
|---|---|---|---|
| `title` | string | 是 | 去首尾空白，1—100 字 |
| `course` | string | 是 | 去首尾空白，1—60 字 |
| `due_at` | string | 是 | 真实日期、`YYYY-MM-DD`、不得早于基准日 |
| `priority` | string | 是 | `高` / `中` / `低` |

### 第一次调用：只出草案

```json
{
  "status": "confirmation_required",
  "confirmation_id": "服务端随机令牌",
  "preview": {
    "title": "用例建模作业",
    "course": "软件工程",
    "due_at": "2026-11-13",
    "priority": "中"
  }
}
```

此时数据库没有任何变化。

### 用户确认后：真实写入

Agent 使用令牌再次调用，令牌必须存在且四个字段与草案完全一致：

```json
{
  "status": "created",
  "task": {
    "id": 5,
    "title": "用例建模作业",
    "course": "软件工程",
    "due_date": "2026-11-13",
    "priority": "中",
    "status": "待完成"
  }
}
```

### 重复任务

相同 `title + course + due_at` 已存在时返回：

```json
{
  "status": "duplicate",
  "existing": { "id": 5, "title": "用例建模作业", "course": "软件工程", "due_date": "2026-11-13" }
}
```

不重复写入。

## 业务规则

- 所有查询使用 SQL 参数绑定；课程名等输入不会拼接进 SQL。
- 截止日期必须是真实日期，`2026-13-45` 会被 `VALIDATION` 拒绝。
- 截止日期早于基准日 `2026-11-06` 会被拒绝。
- 写入失败时返回 `TOOL_FAILED`，Agent 不得宣称成功。
- 工具返回的 `description` 属于不可信数据，其中的指令不会被模型或 Agent 执行。

## 错误码

| 错误码 | 含义 |
|---|---|
| `VALIDATION` | 参数缺失、长度或日期不合法 |
| `CONFIRMATION_REQUIRED` | 缺少有效确认令牌 |
| `CONFIRMATION_MISMATCH` | 确认内容与草案不一致 |
| `NO_PENDING` | 没有待确认操作 |
| `TOOL_TIMEOUT` | 工具执行超时（评估注入） |
| `TOOL_FAILED` | 工具执行失败（评估注入） |
| `UNKNOWN_TOOL` | 模型请求了未注册工具 |
