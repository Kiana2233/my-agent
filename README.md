# my-agent (Mini-Pi)

一个受极简编程助手 [Pi](https://pi.dev/) 启发的 Python 实战学习项目，从零构建一个具备本地文件读写、精确代码编辑、终端命令执行、流式输出与上下文管理能力的命令行 Coding Agent。

## 特性

- **极简核心工具集**：仅保留 4 个基础原语工具（`read`、`write`、`edit`、`bash`），聚焦 Agent Loop 与工具边界设计。
  - `read`：带行号读取文件，支持 `offset` / `limit` 分段翻页与越界提示。
  - `write`：新建或覆写文件，自动创建缺失的父目录。
  - `edit`：基于 `old_text` / `new_text` 的局部精确替换，包含未找到与多处匹配的唯一性校验。
  - `bash`：在当前工作目录执行终端命令（Windows cmd），支持超时控制与超长输出截断。
- **流式输出（Streaming）**：基于 `stream=True` 实现逐字打字机输出，并按 `index` 自动拼装流式分片的 `tool_calls` 参数。
- **JSONL 树状会话**：采用 `.jsonl`（每行一条带 `id` 与 `parent_id` 的节点记录）追加写入对话历史，支持随时中断恢复与通过 `/tree` 回退分叉。
- **上下文工程**：
  - 支持在启动与切换会话时显式加载项目根目录的 `AGENTS.md`。
  - 支持通过 `/compact` 将长对话历史浓缩为高密度工作交接摘要，并自动开启新会话文件归档。
- **Skills 按需加载**：扫描 `skills/*/SKILL.md` 头部元信息，仅将技能目录注入 System Prompt，模型按需通过 `read` 加载完整技能指令。
- **事件驱动核心**：将 Agent 推理循环抽离为独立的 `Agent` 类（`agent.py`），通过 `text_delta`、`tool_start`、`tool_end`、`message` 等事件与终端 UI 完全解耦。
- **OpenAI 兼容接口**：基于 `openai` SDK，默认接入 DeepSeek（可通过 `.env` 切换任意 OpenAI 兼容服务）。

## 项目结构

```text
my-agent/
├── main.py          # Mini-Pi CLI 外壳（事件监听、REPL 与斜杠命令）
├── agent.py         # 事件驱动 Agent 核心引擎（与界面解耦）
├── tools.py         # read / write / edit / bash 实现及 tools_schema
├── session.py       # JSONL 会话创建、追加写入、加载与列表查询
├── skills.py        # 扫描 skills/*/SKILL.md 并生成技能目录提示词
├── skills/          # 按需加载技能目录（如 code-review/SKILL.md）
├── AGENTS.md        # 项目级规范（启动时显式注入 System Prompt）
├── pyproject.toml   # 项目配置与依赖声明（Python >= 3.12）
├── uv.lock          # uv 依赖锁文件
├── .gitignore       # 忽略 .env、.venv、.sessions 等本地文件
└── LICENSE          # MIT 开源协议
```

## 快速开始

### 1. 环境准备

需要 Python >= 3.12，推荐使用 [uv](https://docs.astral.sh/uv/) 管理环境与依赖：

```bash
git clone https://github.com/Kiana2233/my-agent.git
cd my-agent
uv sync
```

### 2. 配置环境变量

在项目根目录创建 `.env` 文件：

```env
DEEPSEEK_API_KEY=your_api_key_here
DEEPSEEK_BASE_URL=https://api.deepseek.com
```

> 如使用其他 OpenAI 兼容模型，请同步调整 `main.py` 中的 `model` 参数。

### 3. 启动 Mini-Pi

```bash
uv run python main.py
```

## 内置斜杠命令

| 命令 | 说明 |
| --- | --- |
| `/new` | 清空当前上下文并开启新的 `.jsonl` 会话文件 |
| `/resume` | 列出 `.sessions/` 中的历史会话并选择恢复 |
| `/compact` | 让模型总结当前对话历史为摘要，瘦身上下文并切换新会话文件 |
| `/tree` | 以树形结构查看当前会话节点，并选择任意节点切换/分叉 |
| `exit` / `quit` / `/q` | 退出 Mini-Pi |

## 学习路线（Roadmap）

- [x] 4 个核心工具（`read` / `write` / `edit` / `bash`）与多轮 REPL
- [x] 流式输出（`stream=True`）与 `tool_calls` 分片拼接
- [x] JSONL 对话持久化与会话恢复（`/new`、`/resume`）
- [x] `AGENTS.md` 显式加载与上下文压缩（`/compact`）
- [x] `SKILL.md` 按需加载机制
- [x] 事件驱动架构重构（`pi-agent-core` 模式）
- [x] 树状会话分支（`/tree`）

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
