import os
import json

from dotenv import load_dotenv
from openai import OpenAI
from pathlib import Path

from tools import available_tools, tools_schema
from session import append_message, list_sessions, load_session, new_session_path
from skills import build_skills_prompt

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

# 流式输出
def call_llm_stream(messages: list) -> dict:
    # client：已配置好的 DeepSeek/OpenAI 客户端
    # chat.completions.create：发起一次聊天补全请求
    stream = client.chat.completions.create(
        model="deepseek-flash",
        messages=messages, # 把当前系统提示、历史对话、用户问题和工具结果一起发给模型
        tools=tools_schema, # 工具介绍告诉LLM
        stream=True, # 关键：开启流式
    )

    # 攒完整文本
    full_content = ""
    # 按序号攒工具调用
    tool_calls_map = {} # key 是工具序号 index (0, 1, 2...)，value 是拼装中的工具字典
    # 控制只打印一次 Pi: 的开关
    printed_prefix = False

    # 边收包边处理
    for chunk in stream:
        # 防空包:有些尾包没有choice，跳过防越界
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta

        # 1.收到文本碎片 -> 立即打印 + 拼接
        # 先判断这一帧有没有文字内容
        if delta.content:  # 分岔 1 — 收到文字 立即刷到屏幕上，同时加到 full_content上
            # 第一次真正收到文字时，打印一次 \nPi:，并立刻把开关 printed_prefix 设为 True，确保后面的碎片不会重复打印 Pi:
            if not printed_prefix:
                print("\nPi: ", end="", flush=True)
                printed_prefix = True
            # 写上 end="" 才能让碎片紧挨着横着连成一句话 加上 flush=True 就会强制立刻刷新输出
            print(delta.content, end="", flush=True)
            # 屏幕上印出来给用户看的同时，把碎片拼回 full_content 字符串里，等整条流结束后再存进 messages 对话历史
            full_content += delta.content

        # 2.收到工具调用碎片 -> 按 index 分别拼接
        if delta.tool_calls: # 分岔 2 — 收到工具调用 流式模式下，工具参数是打碎了分批传的
            for tc in delta.tool_calls:
                idx = tc.index
                if idx not in tool_calls_map:
                    tool_calls_map[idx] = {
                        "id": "",
                        "type": "function",
                        "function": {"name": "", "arguments": ""},
                    }
                if tc.id:
                    tool_calls_map[idx]["id"] += tc.id
                if tc.function:
                    if tc.function.name:
                        tool_calls_map[idx]["function"]["name"] += tc.function.name
                    if tc.function.arguments:
                        tool_calls_map[idx]["function"]["arguments"] += tc.function.arguments

    if printed_prefix:
        print() # 收到的最后一条流结束后，换行

    # 3. 拼成一条标准版的 assistance 消息字典返回
    assistant_msg = {
        "role": "assistant",
        "content": full_content or None,
    }
    # 因为如果模型没调工具，你传一个空的 "tool_calls": [] 给接口，很多大模型 API 会直接报错。
    if tool_calls_map:
        assistant_msg["tool_calls"] = [tool_calls_map[i] for i in sorted(tool_calls_map)]

    return assistant_msg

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
    session_path = new_session_path()
    messages = [{"role": "system", "content": build_system_prompt()}]
    print(f"Mini-Pi 已启动(会话:{session_path.name})")
    print("命令提示：/new 新建会话 | /resume 恢复历史会话 | exit 退出")

    while True:
        # strip()去除首尾空白字符
        user_input = input("\n你: ").strip()
        if not user_input:
            continue
        # 把用户刚才输入的字符串全部转换成小写字母
        if user_input.lower() in {"exit", "quit", "/q"}:
            print("再见！")
            break

        # 新建会话内容
        if user_input == "/new":
            session_path = new_session_path()
            messages = [{"role": "system", "content": build_system_prompt()}]
            print(f"✨ 已开启新会话: {session_path.name}")
            continue

        # 恢复历史会话
        if user_input == "/resume":
            sessions = list_sessions()
            if not sessions:
                print("⚠️ 没有历史会话可恢复。")
                continue
            for idx, p in enumerate(sessions):
                print(f"  [{idx}] {p.name}")
            choice = input("输入编号恢复（直接回车取消）: ").strip()
            # 用来安全校验用户输入的编号是否合法
            if choice.isdigit() and 0 <= int (choice) < len(sessions):
                session_path = sessions[int(choice)]
                messages = load_session(session_path, build_system_prompt())
                print(f"📂 已恢复: {session_path.name}（加载了 {len(messages) - 1} 条历史消息）")
            continue

        # 压缩上下文
        if user_input == "/compact":
            if len(messages) <= 2:
                print("⚠️ 当前对话还很短，不需要压缩。")
                continue
            # 统计真正被压缩的对话历史条数 (少了一个系统提示词)
            old_count = len(messages) - 1
            print("🗜️ 正在压缩上下文...")
            messages, summary = compact_messages(messages)
            # 新建一个会话文件存放压缩后的起点，旧文件保留作归档
            session_path = new_session_path()
            # 因为压缩之后，新的 messages 里只有 2 条内容
            # 把这条压缩摘要作为第一行写进新的 .jsonl 文件里
            append_message(session_path, messages[1])
            print(f"✅ 压缩完成：{old_count} 条历史已浓缩为 1 条摘要（新会话: {session_path.name}）")
            print(f"\n--- 摘要预览 ---\n{summary}\n----------------")
            continue


        # 追加用户的消息
        user_msg = {"role": "user", "content": user_input}
        messages.append(user_msg)
        append_message(session_path, user_msg)

        # 内层 Agent 循环：允许模型连续调多次工具直到给出最终回答
        max_step = 15
        for step in range(max_step):
            # 调用流式输出
            assistan_msg = call_llm_stream(messages)
            # 消息追加
            messages.append(assistan_msg)
            append_message(session_path, assistan_msg)

            # 情况A：没有工具调用，说明回答完毕 （文字在流式里已经打印过了）
            if "tool_calls" not in assistan_msg:
                break

            # 情况B：遍历执行所有工具调用（注意这里从对象属性 . 改成了字典取值 []）
            for tool_call in assistan_msg["tool_calls"]:
                # 把列表里的每个工具请求轮流取出来，放进变量 tool_call 里
                func_name = tool_call["function"]["name"]
                # 从 "function" 里取出 "arguments"
                args_str = tool_call["function"]["arguments"]
                print(f"🛠️  [{func_name}] 参数: {args_str}")

                try:
                    # 把上一步拿到的 JSON 字符串转换成 Python 字典
                    func_args = json.loads(args_str)
                    # 先核对一下工具名在不在我们的 available_tools 字典里，防止模型产生“幻觉”
                    if func_name in available_tools:
                        # available_tools[func_name]：按名字从字典里取出真正的函数对象
                        # (**func_args)：Python 的字典解包语法。如果 func_args 是 {"path": "main.py", "limit": 50}，
                        # 加两个星号 ** 传进去，就完全等价于写 read(path="main.py", limit=50)。
                        tool_result = available_tools[func_name](**func_args)
                    else:
                        # 如果模型真的幻觉了一个不存在的工具，就给它返回这段提示，让它知道自己用错了
                        tool_result = f"错误：未知工具 {func_name}"
                except Exception as e:
                    tool_result = f"工具调用异常：{e}"

                # 把工具返回的完整结果压缩成“最多 120 个字符、且不换行”的一小段预览
                preview = str(tool_result)[:120].replace("\n", " ")
                print(f"🔧 结果预览: {preview}...")

                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call["id"],
                    "content": str(tool_result),
                })
                append_message(session_path, {
                    "role": "tool",
                    "tool_call_id": tool_call["id"],
                    "content": str(tool_result),
                })

        else:
            print("\n⚠️ 达到单轮最大推理步数，已中断本轮。")


if __name__ == "__main__":
    repl()