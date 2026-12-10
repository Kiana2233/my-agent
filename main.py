import os
import json
from urllib import response

from dotenv import load_dotenv
from openai import OpenAI

# 1. 把 .env 文件里的 DEEPSEEK_API_KEY 加载到系统环境变量中
load_dotenv()

client = OpenAI(
    api_key=os.getenv("DEEPSEEK_API_KEY"),
    base_url=os.getenv("DEEPSEEK_BASE_URL"),
)

# 测试类，可以不用了
def test_chat():
    response = client.chat.completions.create(
        model="deepseek-flash",
        messages=[
            {"role": "system", "content": "你是一个简洁的助手"},
            {"role": "user", "content": "你好，请用一句话证明你已连接成功。"}
        ]
    )

    print(response.choices[0].message.content)

# 获取天气的tool
def get_weather(city: str) -> str:
    mock_data = {"北京": "晴，22°C", "上海": "小雨，18°C", "首尔": "多云，16°C"}
    return mock_data.get(city, f"暂无{city}的天气数据")

# 用字典把“函数名字符串”映射到“真正的函数对象”，方便等会儿根据模型返回的文字找到对应函数
available_tools = {
    "get_weather": get_weather
}

tools_schema = [
    {
        "type": "function",
        "function": {
            "name": "get_weather", # 必须和上面字典里的名字一模一样
            "description": "询指定城市的实时天气。当用户询问某地天气时调用。", # 模型全靠这句话决定要不要调工具
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "城市名称,例如：北京、上海、首尔"
                    }
                },
                "required": ["city"]
            }
        }
    }
]

def run_agent(user_prompt: str):
    # 初始化对话上下文
    messages = [
        {"role": "system", "content": "你是一个智能助手，必要时可以调用工具获取信息"},
        {"role": "user", "content": user_prompt},
    ]

    # 开启Agent循环（设置最大步数防止死循环）
    max_step = 5
    for step in range(max_step):
        print(f"\n--- 第 {step + 1} 轮思考---")

        response = client.chat.completions.create(
            model="deepseek-flash",
            messages=messages,
            tools=tools_schema # 关键：把工具给LLM
        )

        # 从模型的响应中取出第一条回复
        msg = response.choices[0].message

        # 情况A：模型没有调用工具，直接给出了最终回答
        if not msg.tool_calls:
            print(f"最终回答：{msg.content}")
            return msg.content

        # 情况B：模型决定调用工具
        # 1. 必须先把模型的这条“工具用请求”添加到对话上下文中，否则后续传回结果会报错
        messages.append(msg)

        # 2. 遍历所有工具调用请求（模型有时会同时请求多个工具，比如同时查北京和上海）
        for tool_call in msg.tool_calls:
            # 获取工具函数名
            func_name = tool_call.function.name
            # 获取参数字符串
            func_args = json.loads(tool_call.function.arguments)

            print(f"🛠️ 触发工具: {func_name} | 参数: {func_args}")

            # 3. 在本地执行对应的python函数
            if func_name in available_tools:
                tool_result = available_tools[func_name](**func_args)
            else:
                print(f"❌ 未找到函数: {func_name}")

            print(f"🔧 工具返回: {tool_result}")

            # 4. 把工具返回的结果也添加到对话上下文中，供模型下一轮思考使用
            messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": str(tool_result)
            })

    print("⚠️ 达到最大推理步数，强制结束。")

if __name__ == "__main__":
    run_agent("帮我查一下北京和首尔今天的天气，顺便建议我穿什么衣服。")