import locale
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

# 读取/修改单个文件的体积上限，防止把超大文件一次性读进内存。
MAX_READ_BYTES = 8 * 1024 * 1024  # 8 MB


def _ensure_file(path: str) -> tuple[Path | None, str]:
    """统一做“路径存在且是文件”的校验，返回 (Path, 错误信息)。校验失败时 Path 为 None。"""
    p = Path(str(path))
    if not p.exists():
        return None, f"文件不存在：{path}"
    if not p.is_file():
        return None, f"不是文件：{path}"
    return p, ""


def _read_text(p: Path, strict: bool = True) -> str:
    """读取文本。newline="" 保留文件原本的 \r\n / \n，否则回写时会把整个文件的换行符改掉。

    strict=True 时严格按 UTF-8 解码，遇到非法字节直接抛 UnicodeDecodeError，
    绝不把坏字节静默替换成 � 再写回磁盘（那会造成不可逆的数据损坏）。
    """
    if strict:
        with open(p, encoding="utf-8", newline="") as f:
            return f.read()
    with open(p, encoding="utf-8", errors="replace", newline="") as f:
        return f.read()


def _write_text_atomic(p: Path, text: str) -> None:
    """原子写入：先写同目录临时文件再 os.replace，中途异常不会把原文件截断成半截。"""
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".tmp-", suffix=p.suffix or ".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _to_int(value, name: str) -> int:
    """模型常把整数参数当字符串传（如 offset="5"），这里统一转换；失败抛 ValueError。"""
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} 必须是整数，收到 {value!r}") from None

# read工具
#      读的文件路径     起始行开始读       最多读多少行
def read(path: str, offset: int =  1, limit: int = 200) -> str:

    # 1. 检查文件的存在性
    p, err = _ensure_file(path)
    if p is None:
        return f"错误：{err}"

    # 参数先做类型/范围校验：offset="5" 这种字符串直接参与减法会抛 TypeError
    try:
        offset = _to_int(offset, "offset")
        limit = _to_int(limit, "limit")
    except ValueError as e:
        return f"错误：{e}"
    if offset < 1:
        return f"错误：offset 从 1 开始，收到 {offset}"
    if limit < 1:
        return f"错误：limit 必须是 >= 1 的整数，收到 {limit}"

    # 大文件保护：即使只读 200 行，也要先把整个文件读进内存，超大文件会 OOM
    try:
        size = p.stat().st_size
    except OSError as e:
        return f"错误：无法访问文件 {path}，{e}"
    if size > MAX_READ_BYTES:
        return (
            f"错误：文件过大（{size} 字节，上限 {MAX_READ_BYTES} 字节）。"
            f"请改用 bash 工具分段查看，例如 findstr /n . {path}"
        )

    # 2.读取文件内容并按行切片
    # errors="replace"：万一文件里有个别奇怪的乱码字符，用替换符兜底，不至于直接解码报错。
    # newline=""：保留文件原本的换行符，避免只读一次就把行号/换行风格改掉。
    try:
        text = _read_text(p, strict=False)
    except OSError as e:
        return f"错误：读取文件失败 {path}，{e}"
    # splitlines()：把整段文本按换行符拆成一行一行的列表。
    lines = text.splitlines()
    # 文本的总行数
    total_lines = len(lines)

    # 下标从 0 开始，所以减 1（offset 上面已校验 >= 1，不会出现 0 或负数）
    start = offset - 1
    # 计算读取范围的结束下标
    end = start + limit
    # 把切片后的内容保存到名为 selected 的新列表变量中
    selected = lines[start:end]

    # 3.加上行号、翻页提示并返回
    # 读取到的内容为空”的情况
    if not selected:
        return f"提示：文件共 {total_lines} 行，起始行 {offset} 超出范围（空文件或已读到末尾）。"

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
        p = Path(str(path))
        # 目标是目录时直接返回错误，否则会抛 IsADirectoryError
        if p.exists() and p.is_dir():
            return f"写入失败：{path} 是一个目录"
        if not isinstance(content, str):
            return f"写入失败：content 必须是字符串，收到 {type(content).__name__}"
        # 原子写入：先写同目录临时文件再 os.replace，
        # 中途异常（磁盘满 / 进程被杀）不会把原文件截断成半截内容。
        _write_text_atomic(p, content)
        bytes_len = len(content.encode("utf-8"))
        return f"成功写入文件：{path}（共 {len(content)} 字符 / {bytes_len} 字节）"
    except Exception as e:
        return f"写入失败：{path}，错误信息：{str(e)}"

# edit 是局部精确替换
def edit(path: str, old_text: str, new_text: str) -> str:
    # 参数类型/空值校验：old_text 为空字符串时会命中 count == 1，把内容插到文件开头
    if not isinstance(old_text, str) or not isinstance(new_text, str):
        return "错误：old_text 和 new_text 都必须是字符串"
    if old_text == "":
        return "错误：old_text 不能为空字符串"

    # 路径存在性校验
    p, err = _ensure_file(path)
    if p is None:
        return f"错误：{err}"

    try:
        size = p.stat().st_size
    except OSError as e:
        return f"错误：无法访问文件 {path}，{e}"
    if size > MAX_READ_BYTES:
        return f"错误：文件过大（{size} 字节，上限 {MAX_READ_BYTES} 字节），请改用 bash 工具分块处理"

    # 严格按 UTF-8 读取，并用 newline="" 保留原换行符。
    # 绝不能像以前那样 errors="replace" 读完再整体写回：那会把无法解码的字节永久替换成 �，
    # 还会把整个文件的换行符统一改掉（LF 文件在 Windows 上会被写成 CRLF）。
    try:
        text = _read_text(p, strict=True)
    except UnicodeDecodeError:
        return f"错误：{path} 不是合法的 UTF-8 文本，为避免损坏文件已拒绝修改"
    except OSError as e:
        return f"错误：读取文件失败 {path}，{e}"

    # 关键校验：检查old_text出现次数
    count = text.count(old_text)
    # 模型经常会记错缩进或少写一个空格，直接告诉它“没找到，去 read 一下”，它就会自己去读原文件再重试。
    if count == 0:
        return "错误：未在文件中找到 old_text。请先用 read 确认原文（注意空格和缩进）。"
    # 如果 old_text 只有一句 return None，文件里可能有好几处 return None
    if count > 1:
        return f"错误：old_text 在文件中出现了 {count} 次，无法唯一确定位置，请多包含几行上下文。"

    # 执行替换
    # 在内存中生成一份新字符串，它不会自动修改硬盘上的文件（变量名不再覆盖参数 new_text）
    updated = text.replace(old_text, new_text, 1)
    # 原子写回原文件，修改才会持久保存
    try:
        _write_text_atomic(p, updated)
    except OSError as e:
        return f"错误：写回文件失败 {path}，{e}"

    # 回显修改后的上下文，方便模型自查改对了没（以前只返回“成功”，模型无法确认）
    pos = updated.find(new_text)
    line_no = updated.count("\n", 0, pos) + 1 if pos >= 0 else 1
    all_lines = updated.splitlines()
    from_line = max(1, line_no - 1)
    to_line = min(len(all_lines), line_no + 1)
    preview = "\n".join(f"{n}:{all_lines[n - 1]}" for n in range(from_line, to_line + 1))
    return f"成功修改文件：{path}\n修改后 {from_line}-{to_line} 行：\n{preview}"

def _kill_tree(proc: subprocess.Popen) -> None:
    """杀进程树：只杀 shell 的话，孙子进程会变成孤儿继续占用端口/文件。"""
    try:
        if sys.platform == "win32":
            subprocess.run(
                f"taskkill /F /T /PID {proc.pid}",
                shell=True,
                capture_output=True,
            )
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    finally:
        try:
            proc.kill()
        except OSError:
            pass


def _decode_output(data: bytes) -> str:
    """子进程输出编码不确定：优先 UTF-8，失败再回退系统首选编码（Windows 上常见 GBK）。"""
    if not data:
        return ""
    candidates: list[str] = []
    for enc in ("utf-8", locale.getpreferredencoding(False)):
        if enc and enc.lower() not in [c.lower() for c in candidates]:
            candidates.append(enc)
    best: tuple[int, str] | None = None
    for enc in candidates:
        try:
            text = data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
        bad = text.count("\ufffd")
        if bad == 0:
            return text
        if best is None or bad < best[0]:
            best = (bad, text)
    return best[1] if best else data.decode("utf-8", errors="replace")


def _truncate_output(text: str, max_len: int = 8000) -> str:
    """头尾各留一半：报错信息通常在末尾，只截头部会把关键信息丢掉。"""
    if len(text) <= max_len:
        return text
    head = max_len // 2
    tail = max_len - head
    dropped = len(text) - max_len
    return (
        text[:head]
        + f"\n\n...[输出过长，已省略中间 {dropped} 字符，总长度 {len(text)} 字符]...\n\n"
        + text[-tail:]
    )


# 实现 bash 工具
#         要执行的命令    默认超过 30 秒就停止
def bash(command: str, timeout: int = 30) -> str:
    if not isinstance(command, str) or not command.strip():
        return "错误：command 不能为空"
    try:
        timeout = _to_int(timeout, "timeout")
    except ValueError as e:
        return f"错误：{e}"
    if timeout <= 0:
        return f"错误：timeout 必须 > 0，收到 {timeout}"

    # 超时后要能杀掉整棵进程树：Windows 用新进程组 + taskkill /T，POSIX 用新会话 + killpg
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True

    try:
        # 用 Popen 而非 run：run 超时后拿不到 pid 去杀整棵树，会残留孤儿进程
        proc = subprocess.Popen(
            command,
            shell=True,  # 通过系统 Shell 解析命令，允许使用管道、重定向等语法
            stdout=subprocess.PIPE,  # 捕获标准输出
            stderr=subprocess.PIPE,  # 捕获标准错误
            **kwargs,
        )
    except Exception as e:
        return f"执行命令失败：{e}"

    try:
        # 先按字节收，再自己解码，避免强制 UTF-8 把 GBK 中文解成乱码
        out_b, err_b = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        try:
            proc.communicate(timeout=5)  # 回收残留管道，避免僵尸进程
        except subprocess.TimeoutExpired:
            pass
        return f"错误：命令执行超时（超过 {timeout} 秒），已强制终止。"

    # 合并正常输出和报错输出
    output = _decode_output(out_b).strip()
    stderr = _decode_output(err_b).strip()
    if stderr:
        output += f"\n[stderr]\n{stderr}"

    output = output.strip() or "(无输出)"

    # 防止输出过长撑爆模型上下文
    output = _truncate_output(output)

    return f"退出码: {proc.returncode}\n{output}"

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
            "description": "对已有文件进行局部精确替换。old_text 必须在文件中唯一匹配且文件须为 UTF-8 文本。",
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
            "description": "在当前工作目录执行终端命令（Windows cmd 环境），返回退出码和输出。超时会杀掉整个进程树。",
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


# 自检：确保 schema 里的参数名与函数真实签名一致，防止两边手工维护时漂移
def _check_schema() -> None:
    import inspect

    for item in tools_schema:
        fn = available_tools[item["function"]["name"]]
        schema_params = set(item["function"]["parameters"]["properties"])
        sig_params = set(inspect.signature(fn).parameters)
        assert schema_params == sig_params, (fn.__name__, schema_params, sig_params)


_check_schema()
