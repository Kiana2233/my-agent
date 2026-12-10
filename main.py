import os
import json
from urllib import response

from dotenv import load_dotenv
from openai import OpenAI
from tools import available_tools, tools_schema

# 1. 把 .env 文件里的 DEEPSEEK_API_KEY 加载到系统环境变量中
load_dotenv()

client = OpenAI(
    api_key=os.getenv("DEEPSEEK_API_KEY"),
    base_url=os.getenv("DEEPSEEK_BASE_URL"),
)

# os.getcwd():获取当前工作目录
SYSTEM_PROMPT = f"""你是一个极简、高效的编程助手（Mini-Pi）。
当前操作系统：Windows
当前工作目录：{os.getcwd()} 

你可以使用以下 4 个工具：read、write、edit、bash。
工作原则：
1. 修改已有文件前，先用 read 查看上下文，再优先用 edit 局部修改，避免整文件重写。
2. 遇到报错时，根据工具返回信息自行排查并修正。
3. 回答简洁直接。"""

def repl():
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    print("Mini-Pi 已启动（输入 exit 或 quit 退出）")

    while True:
        # strip()去除首尾空白字符
        user_input = input("\n你: ").strip()
        if not user_input:
            continue
        # 把用户刚才输入的字符串全部转换成小写字母
        if user_input.lower() in {"exit", "quit", "/q"}:
            print("再见！")
            break

        # 追加用户的消息
        messages.append({"role": "user", "content": user_input})

        # 内层 Agent 循环：允许模型连续调多次工具直到给出最终回答
        max_step = 15
        for step in range(max_step):
            # client：已配置好的 DeepSeek/OpenAI 客户端
            # chat.completions.create：发起一次聊天补全请求
            response = client.chat.completions.create(
                model="deepseek-flash",
                messages=messages, # 把当前系统提示、历史对话、用户问题和工具结果一起发给模型
                tools=tools_schema,  # 工具介绍告诉LLM
            )
            # 从响应的候选结果中取第一个回复对象
            msg = response.choices[0].message

            # 情况 A：模型不再调工具，给出最终回答
            if not msg.tool_calls:
                print(f"\nPi: {msg.content}")
                # 关键：把助手的最终回复也存进历史，下一轮对话才记得住！
                messages.append({"role": "assistant", "content": msg.content or ""})
                # 只跳出内层的 for step in range(max_step) 循环 用户不想停永远不会停的
                break

            # 情况 B：模型请求调用工具
            messages.append(msg)
            # 遍历模型这次回复中请求执行的所有工具调用
            for tool_call in msg.tool_calls:
                # 取出工具名，例如：read write edit bash
                func_name = tool_call.function.name
                print(f"🛠️  [{func_name}] 参数: {tool_call.function.arguments}")

                try:
                    # 这行是把模型传来的 JSON 格式参数字符串转换成 Python 字典
                    func_args = json.loads(tool_call.function.arguments)
                    # 检查工具名是否存在于工具字典：如果存在，就调用该工具；否则，返回错误信息
                    if func_name in available_tools:
                        tool_result = available_tools[func_name](**func_args)
                    else:
                        tool_result = f"错误：未知工具 {func_name}"
                except Exception as e:
                    # 防止模型传错 JSON 或参数类型不对导致程序崩溃
                    tool_result = f"工具调用异常：{e}"

                preview = str(tool_result)[:120].replace("\n", " ")
                print(f"🔧 结果预览: {preview}...")

                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": str(tool_result),
                })
        else:
            print("\n⚠️ 达到单轮最大推理步数，已中断本轮。")


if __name__ == "__main__":
    repl()