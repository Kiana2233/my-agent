import subprocess
from pathlib import Path

# read工具
#      读的文件路径     起始行开始读       最多读多少行
def read(path: str, offset: int =  1, limit: int = 200) -> str:

    # 1. 检查文件的存在性
    p = Path(path)
    if not p.exists():
        return f"文件不存在：{path}"
    if not p.is_file():
        return f"不是文件：{path}"

    # 2.读取文件内容并按行切片
    # errors="replace"：万一文件里有个别奇怪的乱码字符，用替换符兜底，不至于直接解码报错。
    text = p.read_text(encoding="utf-8", errors="replace")
    # splitlines()：把整段文本按换行符拆成一行一行的列表。
    lines = text.splitlines()
    # 文本的总行数
    total_lines = len(lines)

    # 下标从 0 开始，所以减 1; 用 max(0, ...) 是防止模型万一传了个 0 或负数过来导致切片出错
    start = max(0, offset - 1)
    # 计算读取范围的结束下标
    end = start + limit
    # 把切片后的内容保存到名为 selected 的新列表变量中
    selected = lines[start:end]

    # 3.加上行号、翻页提示并返回
    # 读取到的内容为空”的情况
    if not selected:
        return f"提示：文件共 {total_lines} 行，起始行 {offset} 超出范围。"

    # 把选中的行加上真实行号
    numbered = [
        f"{idx}:{line}"
        # ["10:第10行\n", "11:第11行\n"]
        for idx, line in enumerate(selected, start=start + 1)
    ]
    # 把列表中的元素连接成一个字符串，中间用换行符 \n 分隔
    # 结果:   10:第10行
    #         11:第11行
    result = "\n".join(numbered)

    # 判断是否还有后续内容未读取
    if end < total_lines:
        # 提示：共 100 行，已显示 1-50 行。如需继续读取，请传 offset=51
        result += f"\n\n[提示：共 {total_lines} 行，已显示 {start + 1}-{min(end, total_lines)} 行。如需继续读取，请传 offset={end + 1}]"

    return result

# write 是整文件覆写：适合新建文件，或者重写很短的小文件。
def write(path: str, content: str) -> str:
    try:
        # 把路径字符串转换成 Path 对象
        p = Path(path)
        # 创建父目录；parents=True 可递归创建，exist_ok=True 表示目录已存在也不报错。
        p.parent.mkdir(parents=True, exist_ok=True)
        # 以 UTF-8 编码写入文件；若文件存在会覆盖，若不存在会创建。
        p.write_text(content, encoding="utf-8")
        return f"成功写入文件：{path}（共 {len(content)} 字符）"
    except Exception as e:
        return f"写入失败：{path}，错误信息：{str(e)}"

# edit 是局部精确替换
def edit(path: str, old_text: str, new_text: str) -> str:
    # 把路径字符串转换为 Path 对象
    p = Path(path)
    # 如果文件不存在
    if not p.exists():
        return f"错误：文件不存在 -> {path}"
    # 路径存在但不是文件
    if not p.is_file():
        return f"错误：该路径不是文件 -> {path}"

    # 读取 p 对应文件的文本，遇到无法按 UTF-8 正确解码的字节时，用替换字符 � 替代，避免读取报错
    text = p.read_text(encoding="utf-8", errors="replace")

    # 关键校验：检查old_text出现次数
    count = text.count(old_text)
    # 模型经常会记错缩进或少写一个空格，直接告诉它“没找到，去 read 一下”，它就会自己去读原文件再重试。
    if count == 0:
        return "错误：未在文件中找到 old_text。请先用 read 确认原文（注意空格和缩进）。"
    # 如果 old_text 只有一句 return None，文件里可能有好几处 return None
    if count > 1:
        return f"错误：old_text 在文件中出现了 {count} 次，无法唯一确定位置，请多包含几行上下文。"

    # 执行替换
    # 在内存中生成一份新字符串，它不会自动修改硬盘上的文件
    new_text = text.replace(old_text, new_text, 1)
    # 把内存中的新字符串写回原文件，修改才会持久保存
    p.write_text(new_text, encoding="utf-8")
    return f"成功修改文件：{path}"

# 实现 bash 工具
#         要执行的命令    默认超过 30 秒就停止
def bash(command: str, timeout: int = 30) -> str:
    try:
        # 启动外部进程并执行命令
        res = subprocess.run(
            command,
            shell=True, # 通过系统 Shell 解析命令，允许使用管道、重定向等语法
            capture_output=True, # 同时捕获标准输出和标准错误
            text=True, # 把输出按文本处理，不是原始字节
            encoding="utf-8", # 使用 UTF-8 解码输出。
            errors="replace", # 错误字符串进行替换
            timeout=timeout, # 超过指定秒数抛出超时异常。
        )
    except subprocess.TimeoutExpired:
        return f"错误：命令执行超时（超过 {timeout} 秒），已强制终止。"
    except Exception as e:
        return f"执行命令失败：{e}"

    # 合并正常输出和报错输出
    output = ""
    if res.stdout:
        output+=res.stdout
    if res.stderr:
        output+= f"\n[stderr]\n{res.stderr}"

    output = output.strip() or "(无输出)"

    # 防止输出过长撑爆模型上下文
    max_len = 8000
    if len(output) > max_len:
        output = output[:max_len] + f"\n\n...[输出过长，已截断，总长度 {len(output)} 字符]"

    return f"退出码: {res.returncode}\n{output}"

# 工具字典（方便按名字调用函数）：
available_tools = {
    "read": read,
    "write": write,
    "edit": edit,
    "bash": bash,
}

# 工具说明书 tools_schema（告诉大模型每个工具叫什么、有什么参数、哪些参数必填）
tools_schema = [
    {
        "type": "function",
        "function": {
            "name": "read",
            "description": "读取指定文件的内容（带行号）。适合在修改代码前先查看文件内容。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "文件路径"},
                    "offset": {"type": "integer", "description": "起始行号，从 1 开始，默认 1"},
                    "limit": {"type": "integer", "description": "最多读取行数，默认 200"},
                },
                "required": ["path"],
            },
        }
    },
    {
        "type": "function",
        "function": {
            "name": "write",
            "description": "创建新文件或完整覆盖写入文件（会自动创建缺失的父目录）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "文件路径"},
                    "content": {"type": "string", "description": "要写入的完整文本内容"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit",
            "description": "对已有文件进行局部精确替换。old_text 必须在文件中唯一匹配。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "文件路径"},
                    "old_text": {"type": "string", "description": "要被替换的原始文本（需与原文完全一致）"},
                    "new_text": {"type": "string", "description": "替换后的新文本"},
                },
                "required": ["path", "old_text", "new_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": "在当前工作目录执行终端命令（Windows cmd 环境），返回退出码和输出。",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "要执行的命令"},
                    "timeout": {"type": "integer", "description": "超时时间（秒），默认 30"},
                },
                "required": ["command"],
            },
        },
    },
]
