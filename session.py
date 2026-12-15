import json
import uuid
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
# def append_message(session_path: Path, message: dict) -> None:
#     """把单条消息追加写入到 jsonl 文件末尾（一行一条 JSON）"""
#     # 用 "a"（append 追加模式）打开文件，把一条消息字典转成单行 JSON 写到文件末尾，加上换行符 \n。
#     with session_path.open("a",encoding="utf-8") as f:
#         f.write(json.dumps(message, ensure_ascii=False) + "\n")


# 读档
# def load_session(session_path: Path, system_prompt: str) -> list[dict]:
#     """从 jsonl 文件恢复对话历史，并在最前面拼上最新的 system prompt"""
#     # 恢复会话时，先往空列表里放一条最新的 {"role": "system", "content": system_prompt}。
#     messages = [{"role": "system", "content": system_prompt}]
#     if not session_path.exists():
#         return messages
#
#     # 然后逐行读取 .jsonl 文件，跳过空行，把每一行 json.loads() 还原成字典塞进列表，最后返回完整的 messages。
#     # 为什么 .jsonl 里不存 system？ 因为你以后可能会修改 SYSTEM_PROMPT 或换目录运行，恢复时动态拼上最新的 system_prompt 最灵活
#     for line in session_path.read_text(encoding="utf-8").splitlines():
#         line = line.strip()
#         if line:
#             messages.append(json.loads(line))
#     return messages

# 把一条消息包上 id 和 parent_id，追加写到 .jsonl 文件末尾，并把新生成的 node_id 返回给调用方
def append_node(session_path: Path, message: dict, parent_id: str | None) -> str:
    """追加一个带 id 和 parent_id 的树节点，返回新节点的 id"""
    # uuid.uuid4()：Python 标准库 uuid 用来生成一个随机的全局唯一 ID，原本长这样：550e8400-e29b-41d4-a716-446655440000
    # .hex：把里面的横杠 - 去掉，变成 32 位纯字符： 550e8400e29b41d4a716446655440000
    # [:8]：只截取前 8 个字符作为 node_id："550e8400"
    node_id = uuid.uuid4().hex[:8]
    node = {
        "id": node_id,
        "parent_id": parent_id,
        "message": message,
    }
    # 打开 session_path 对应的 .jsonl 文件 "a"（append，追加模式）：
    with session_path.open("a", encoding="utf-8") as f:
        # 把一条 Python 字典变成一行能直接看懂的 JSON 写进文件
        f.write(json.dumps(node, ensure_ascii=False) + "\n")
    return node_id

# 把 .jsonl 文件里的每一行 JSON 解析成字典，原封不动装进列表 nodes 返回。
def load_nodes(session_path: Path) -> list[dict]:
    """读取会话文件里的全部节点"""
    if not session_path.exists():
        return []
    nodes = []
    for lines in session_path.read_text(encoding="utf-8").splitlines():
        line = lines.strip()
        if line:
            nodes.append(json.loads(line))
    return nodes

# 拿着全部节点 nodes 和你当前所在的书签 head_id，只抽出当前这一条分支的对话历史，并在最前面拼上 system_prompt，准备发给大模型
def get_branch_messages(
        nodes: list[dict],head_id: str | None, system_prompt: str
) -> list[dict]:
    """顺着 parent_id 从 head_id 爬回根节点，还原当前分支的 messages"""
    node_map  = {n["id"]: n for n in nodes}
    branch = []
    cur_id = head_id
    while cur_id and cur_id in node_map:
        node = node_map[cur_id]
        branch.append(node["message"])
        cur_id = node["parent_id"]

    branch.reverse()  # 从叶爬到根是倒序的，反转回正序
    return [{"role": "system", "content": system_prompt}, *branch]

# 这个函数负责把节点按父子关系重新排队，并算出每个节点应该缩进几层（depth）。
def flatten_tree(nodes: list[dict]) -> list[tuple[dict, int]]:
    """把节点按树形父子关系展开（只展示 user 与最终 assistant 节点），返回 [(node, 缩进深度), ...]"""
    children_map: dict[str | None, list[dict]] = {}
    for n in nodes:
        children_map.setdefault(n["parent_id"], []).append(n)

    result: list[tuple[dict, int]] = []

    def dfs(parent_id: str | None, depth: int) -> None:
        for child in children_map.get(parent_id, []):
            msg = child["message"]
            is_dialogue = msg.get("role") == "user" or (
                msg.get("role") == "assistant" and "tool_calls" not in msg
            )
            if is_dialogue:
                result.append((child, depth))
                dfs(child["id"], depth + 1)
            else:
                # 中间的 tool_calls / tool 节点不展示，也不增加缩进层级
                dfs(child["id"], depth)

    dfs(None, 0)
    return result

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