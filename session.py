import json
from datetime import datetime
from pathlib import Path

SESSIONS_DIR = Path(".sessions")

# 建档
def new_session_path() -> Path:
    """ 确保 .sessions 目录存在，并按当前时间生成一个新的会话文件路径 """
    # 确保 .sessions 文件夹存在（mkdir(exist_ok=True)，已存在也不报错）
    SESSIONS_DIR.mkdir(exist_ok=True)
    # 用当前年月日时分秒（如 20261211_143110）拼出一个 .jsonl 文件路径返回。
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return SESSIONS_DIR / f"{ts}.jsonl"

# 记账
# JSON Lines（.jsonl） 每一行都是合法的独立 JSON，彼此互不依赖
# 普通 .json 每次加新消息都得把整份文件重新覆写一遍；
# jsonl 只在末尾追加一行，速度极快，而且哪怕程序突然崩溃，前面已经写进去的对话一行都不会丢
def append_message(session_path: Path, message: dict) -> None:
    """把单条消息追加写入到 jsonl 文件末尾（一行一条 JSON）"""
    # 用 "a"（append 追加模式）打开文件，把一条消息字典转成单行 JSON 写到文件末尾，加上换行符 \n。
    with session_path.open("a",encoding="utf-8") as f:
        f.write(json.dumps(message, ensure_ascii=False) + "\n")


# 读档
def load_session(session_path: Path, system_prompt: str) -> list[dict]:
    """从 jsonl 文件恢复对话历史，并在最前面拼上最新的 system prompt"""
    # 恢复会话时，先往空列表里放一条最新的 {"role": "system", "content": system_prompt}。
    messages = [{"role": "system", "content": system_prompt}]
    if not session_path.exists():
        return messages

    # 然后逐行读取 .jsonl 文件，跳过空行，把每一行 json.loads() 还原成字典塞进列表，最后返回完整的 messages。
    # 为什么 .jsonl 里不存 system？ 因为你以后可能会修改 SYSTEM_PROMPT 或换目录运行，恢复时动态拼上最新的 system_prompt 最灵活
    for line in session_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            messages.append(json.loads(line))
    return messages
# 翻目录
def list_sessions(limit: int = 10) -> list[Path]:
    """列出最近的会话文件（按修改时间从新到旧排序）"""
    if not SESSIONS_DIR.exists():
        return []
    # 用 SESSIONS_DIR.glob("*.jsonl") 找出所有历史会话文件
    # 按文件的最后修改时间 p.stat().st_mtime 从大到小排序 专门给后面的 /resume 选单用
    files = sorted(
        SESSIONS_DIR.glob("*.jsonl"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return files[:limit]


if __name__ == "__main__":
    p = new_session_path()
    append_message(p, {"role": "user", "content": "你好，Mini-Pi"})
    append_message(p, {"role": "assistant", "content": "你好！有什么可以帮你？"})

    print("当前会话列表:", list_sessions())
    restored = load_session(p, "你是测试助手")
    print("恢复后的消息条数:", len(restored))
    print("最后一条:", restored[-1])
