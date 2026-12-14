import json
from typing import Callable
from openai import OpenAI


# 告诉外界Agent到底内部干了什么
class Agent:
    # 初始化“实例对象”
    def __init__(
            self,
            client: OpenAI,
            model: str,
            system_prompt: str,
            available_tools: dict,
            tools_schema: list,
            on_event: Callable[[dict], None] # 专门用来接收一个“事件处理函数”
    ):
        self.client = client
        self.model = model
        self.available_tools = available_tools
        self.tools_schema = tools_schema
        self.on_event = on_event
        self.messages: list[dict] = [{"role": "system", "content": system_prompt}]

    # event是传入的函数，用于处理事件
    def _emit(self, event: dict) -> None:
        """统一向外部广播事件"""
        # 确认创建 Agent 时外部确实传了监听器函数进来
        if self.on_event:
            # 把 event 字典塞进去
            self.on_event(event)

    def _add_message(self,msg: dict) -> None:
        """同时更新内存历史，并广播 message 事件给外部存盘"""
        self.messages.append(msg)
        self._emit({"type": "message", "message": msg})

    def reset(self, system_prompt: str, history: list[dict] | None = None) -> None:
        """重置上下文（给 /new 或 /resume 用）"""
        self.messages = [{"role": "system", "content": system_prompt}]
        if history:
            self.messages.extend(history)

    # 向大模型发起一次流式请求，并把结果拼回一条完整的 assistant 消息返回给 run_turn()
    def _call_llm_stream(self) -> dict:
        stream = self.client.chat.completions.create(
            model=self.model,
            messages=self.messages,
            tools=self.tools_schema,
            stream=True, # 发起流式请求
        )

        # 攒完整文本
        full_content = ""
        # 按序号攒工具调用
        tool_calls_map = {} # key 是工具序号 index (0, 1, 2...)，value 是拼装中的工具字典
        # 控制只打印一次 Pi: 的开关
        has_text = False

        # 边收包边处理
        for chunk in stream:
            # 防空包:有些尾包没有choice，跳过防越界
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta

            # 1.收到文本碎片 -> 立即打印 + 拼接
            # 先判断这一帧有没有文字内容
            if delta.content: # 分岔 1 — 收到文字 立即刷到屏幕上，同时加到 full_content上
                has_text = True
                # 把碎片拼回 full_content 字符串里，等整条流结束后再存进 messages 对话历史
                full_content += delta.content
                self._emit({"type": "text_delta", "delta": delta.content})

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

        if has_text:
            self._emit({"type": "text_end"})

        assistant_msg = {"role": "assistant", "content": full_content or None}
        # 因为如果模型没调工具，你传一个空的 "tool_calls": [] 给接口，很多大模型 API 会直接报错。
        if tool_calls_map:
            assistant_msg["tool_calls"] = [tool_calls_map[i] for i in sorted(tool_calls_map)]

        return assistant_msg

    def run_turn(self, user_input: str, max_steps: int = 15) -> None:
        """执行一轮完整的多步推理"""
        self._add_message({"role": "user", "content": user_input})

        for _ in range(max_steps):
            # 让大模型思考一次，并把这一轮的结果打包接回来，放进 assistant_msg 里
            assistant_msg = self._call_llm_stream()
            self._add_message(assistant_msg)

            if "tool_calls" not in assistant_msg:
                return

            for tool_call in assistant_msg["tool_calls"]:
                func_name = tool_call["function"]["name"]
                args_str = tool_call["function"]["arguments"]
                self._emit({"type": "tool_start", "name": func_name, "arguments": args_str})

                try:
                    func_args = json.loads(args_str)
                    if func_name in self.available_tools:
                        tool_result = self.available_tools[func_name](**func_args)
                    else:
                        tool_result = f"错误：未知工具 {func_name}"
                except Exception as e:
                    tool_result = f"工具调用异常：{e}"

                self._emit({"type": "tool_end", "name": func_name, "result": str(tool_result)})
                self._add_message({
                    "role": "tool",
                    "tool_call_id": tool_call["id"],
                    "content": str(tool_result),
                })

        self._emit({"type": "max_steps", "max_steps": max_steps})

