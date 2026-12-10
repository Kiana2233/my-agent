# my-agent (Mini-Pi)

一个受极简编程助手 [Pi](https://pi.dev/) 启发的 Python 实战学习项目，从零构建一个具备本地文件读写、精确代码编辑与终端命令执行能力的命令行 Coding Agent。

## 特性

- **极简核心工具集**：仅保留 4 个基础原语工具（`read`、`write`、`edit`、`bash`），聚焦 Agent Loop 与工具边界设计。
  - `read`：带行号读取文件，支持 `offset` / `limit` 分段翻页与越界提示。
  - `write`：新建或覆写文件，自动创建缺失的父目录。
  - `edit`：基于 `old_text` / `new_text` 的局部精确替换，包含未找到与多处匹配的唯一性校验。
  - `bash`：在当前工作目录执行终端命令，支持超时控制与超长输出截断。
- **多轮交互 REPL**：在内存中维护完整对话上下文，支持多步工具调用推理（单轮最多 15 步）。
- **OpenAI 兼容接口**：基于 `openai` SDK，默认接入 DeepSeek（可通过 `.env` 切换任意 OpenAI 兼容服务）。

## 项目结构

```text
my-agent/
├── main.py          # Mini-Pi 主循环（System Prompt、REPL 与工具调度）
├── tools.py         # read / write / edit / bash 实现及 tools_schema
├── pyproject.toml   # 项目配置与依赖声明（Python >= 3.12）
├── uv.lock          # uv 依赖锁文件
├── .gitignore       # 忽略 .env、.venv 等本地文件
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

启动后即可在终端输入指令进行多轮交互，输入 `exit`、`quit` 或 `/q` 退出。

## 后续学习路线

- [ ] 流式输出（`stream=True`）与 `tool_calls` 分片拼接
- [ ] JSONL 对话持久化与会话恢复（`/resume`）
- [ ] 上下文压缩（`/compact`）与树状会话分支（`/tree`）
- [ ] `AGENTS.md` / `SKILL.md` 按需加载机制

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
