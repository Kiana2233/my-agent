import os
import json

from dotenv import load_dotenv
from openai import OpenAI
from pathlib import Path

from tools import available_tools, tools_schema
from session import (
    append_node,
    flatten_tree,
    get_branch_messages,
    list_sessions,
    load_nodes,
    new_session_path,
)
from skills import build_skills_prompt
from agent import Agent

# 1. 把 .env 文件里的 DEEPSEEK_API_KEY 加载到系统环境变量中
load_dotenv()

client = OpenAI(
    api_key=os.getenv("DEEPSEEK_API_KEY"),
    base_url=os.getenv("DEEPSEEK_BASE_URL"),
)

# os.getcwd():获取当前工作目录
BASE_SYSTEM_PROMPT = f"""你是一个极简、高效的编程助手（Mini-Pi）。
当前操作系统：Windows
当前工作目录：{os.getcwd()} 

你可以使用以下 4 个工具：read、write、edit、bash。
工作原则：
1. 修改已有文件前，先用 read 查看上下文，再优先用 edit 局部修改，避免整文件重写。
2. 遇到报错时，根据工具返回信息自行排查并修正。
3. 回答简洁直接。"""

# AGETNTS.md
def build_system_prompt() ->  str:
    prompt = BASE_SYSTEM_PROMPT
    prompt += build_skills_prompt()
    agents_file = Path("AGENTS.md")
    if agents_file.exists():
        content = agents_file.read_text(encoding="utf-8",errors="replace").strip()
        if content:
            prompt += f"\n\n --- 项目规范(AGENTS.md) --- \n{content}"
    return prompt


# 压缩上下文： 当对话太长时，把几十条臃肿的历史折叠成 1 条高密度摘要，让下一轮对话既能接着干活，又把 Token 降回最低
def compact_messages(messages: list) -> tuple[list[dict], str]:
    """将历史对话压缩成一条摘要，返回 (新messages, 摘要文本)"""
    # 1. 把除 system 外的历史整理成纯文本（避免直接塞 tool_calls 导致接口校验报错）
    lines = []
    # 跳过 messages[0] system 提示词，这个是在内存中的，不是在jsonl里的
    for msg in messages[1:]:
        role = msg.get("role","unkown")
        content = msg.get("content") or ""
        if role == "tool":
            # 工具返回通常很长，压缩前先截断一下
            lines.append(f"[tool 结果]: {str(content)[:300]}")
        elif "tool_calls" in msg:
            names = [tc["function"]["name"] for tc in msg["tool_calls"]]
            lines.append(f"[assistant 调用工具]: {', '.join(names)} {content}")
        else:
            lines.append(f"[{role}]: {content}")

    # 把它拍平成 [user]: ...、[tool 结果]: ... 的纯文本后，总结请求就变成了一次最普通的单轮问答，任何接口都能稳过
    transcript = "\n".join(lines)

    # 2. 让模型生成结构化工作交接摘要
    resp = client.chat.completions.create(
        model="deepseek-flash",
        messages = [
            {
                "role": "system",
                "content": "你是一个精确的对话总结助手。请将以下编程对话历史压缩成一份简洁、高密度的工作交接摘要，必须保留：1)" 
                           "用户的核心目标；2) 已读取或修改过的文件路径与关键结论；3) 当前进度与待办事项。"
            },
            {
                "role": "user",
                "content": transcript
            },
        ],
    )
    summary = resp.choices[0].message.content or ""

    # 3. 组装瘦身后的新 messages
    # 总结的消息
    summary_msg = {
        "role": "user",
        "content": f"[以下是此前对话的压缩摘要，请基于此继续协助用户]\n\n{summary}"
    }
    # 新 messages 里只保留最新的 system 提示词和压缩后的 summary_msg
    new_messages = [
        {
            "role": "system",
            "content": build_system_prompt()
        },
        summary_msg
    ]
    return new_messages, summary

# Agent Loop
def repl():
    # 新建会话路径
    session_path = new_session_path()
    # 当前所处的树节点指针
    head_id: str | None = None
    # 一开始先记下：“我还没打印过 Pi: 呢。
    printed_prefix = False

    def handle_event(event: dict) -> None:
        # 解决的是 “函数套函数时，里面想修改外面那层函数的变量” 的问题
        nonlocal printed_prefix, head_id
        t = event["type"]

        # 模型流式吐出一小段文字时
        if t == "text_delta":
            if not printed_prefix:
                print("\nPi: ", end="", flush=True)
                printed_prefix = True
            print(event["delta"], end="", flush=True)
        # 本次流式文字全部吐完时
        elif t == "text_end":
            print()
            printed_prefix = False
        # 模型决定调工具、即将执行前
        elif t == "tool_start":
            print(f"🛠️  [{event['name']}] 参数: {event['arguments']}")
        # 工具函数执行完毕、拿到返回值后
        elif t == "tool_end":
            preview = event["result"][:120].replace("\r", " ").replace("\n", " ")
            print(f"🔧 结果预览: {preview}...")
        elif t == "message":
            # 统一在这里落盘！挂载到当前 head_id 下，并把 head_id 往前推进一步
            head_id = append_node(session_path, event["message"], head_id)
        elif t == "max_steps":
            print("\n⚠️ 达到单轮最大推理步数，已中断本轮。")

    agent = Agent(
        client=client,
        model="deepseek-flash",
        system_prompt=build_system_prompt(),
        available_tools=available_tools,
        tools_schema=tools_schema,
        # 不加括号：表示不立刻运行，而是把函数本身（相当于“联系方式”）递给 Agent
        on_event=handle_event
    )

    print(f"Mini-Pi 已启动(会话:{session_path.name})")
    print("命令提示：/new 新建会话 | /resume 恢复历史会话 | /compact 压缩上下文 | /tree 查看与切换分支 | exit 退出")

    while True:
        user_input = input("\n你: ").strip()
        if not user_input:
            continue
        if user_input.lower() in {"exit", "quit", "/q", "q"}:
            print("再见！")
            break

        # 新建对话
        if user_input == "/new":
            session_path = new_session_path()
            head_id = None
            # 把 agent 脑子里的 messages 全部清空，只留一条全新的 system 提示词
            agent.reset(build_system_prompt())
            print(f"✨ 已开启新会话: {session_path.name}")
            continue

        if user_input == "/resume":
            sessions = list_sessions()
            if not sessions:
                print("⚠️ 没有历史会话可恢复。")
                continue
            for idx, p in enumerate(sessions):
                print(f"  [{idx}] {p.name}")
            choice = input("输入编号恢复（直接回车取消）: ").strip()
            # 检查有没有越界
            if choice.isdigit() and 0 <= int(choice) < len(sessions):
                # 选择的对话编号
                session_path = sessions[int(choice)]
                # 读取jsonl文件中的所有节点，默认停在最后一个节点上
                nodes = load_nodes(session_path)
                head_id = nodes[-1]["id"] if nodes else None
                loaded = get_branch_messages(nodes, head_id, build_system_prompt())
                # 把 agent 的记忆重置为：最新的系统提示词 + 当前分支的历史对话
                agent.reset(build_system_prompt(), loaded[1:])
                print(f"📂 已恢复: {session_path.name}（当前分支共 {len(loaded) - 1} 条历史消息）")
            continue

        if user_input == "/compact":
            if len(agent.messages) <= 2:
                print("⚠️ 当前对话还很短，不需要压缩。")
                continue
            old_count = len(agent.messages) - 1
            print("🗜️ 正在压缩上下文...")
            new_messages, summary = compact_messages(agent.messages)
            session_path = new_session_path()
            head_id = append_node(session_path, new_messages[1], None)
            agent.reset(build_system_prompt(), [new_messages[1]])
            print(f"✅ 压缩完成：{old_count} 条历史已浓缩为 1 条摘要（新会话: {session_path.name}）")
            print(f"\n--- 摘要预览 ---\n{summary}\n----------------")
            continue

        if user_input == "/tree":
            nodes = load_nodes(session_path)
            if not nodes:
                print("⚠️ 当前会话还没有消息。")
                continue
            tree_items = flatten_tree(nodes)
            for idx, (node, depth) in enumerate(tree_items):
                indent = "  " * depth
                marker = " 👈 [当前]" if node["id"] == head_id else ""
                msg = node["message"]
                role = msg.get("role", "?")
                preview = (msg.get("content") or "[工具调用]").replace("\r", " ").replace("\n", " ")[:40]
                print(f"  [{idx}] {indent}[{role}] {preview}{marker}")

            choice = input("输入要切换到的节点编号（直接回车取消）: ").strip()
            if choice.isdigit() and 0 <= int(choice) < len(tree_items):
                target_node = tree_items[int(choice)][0]
                if "tool_calls" in target_node["message"]:
                    print("⚠️ 该节点是工具调用请求，请选择 user 或最终 assistant 回复节点来分叉。")
                    continue
                head_id = target_node["id"]
                branch_msgs = get_branch_messages(nodes, head_id, build_system_prompt())
                agent.reset(build_system_prompt(), branch_msgs[1:])
                print(f"🌿 已切换到节点 [{head_id}]（当前分支共 {len(branch_msgs) - 1} 条消息）")
            continue

        agent.run_turn(user_input)


if __name__ == "__main__":
    repl()