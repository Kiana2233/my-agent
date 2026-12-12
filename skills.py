from pathlib import Path
from pydoc import text

SKILLS_DIR = Path("skills")

# 启动时只把所有技能的 name 和 description 放进 System Prompt（省 Token）
def _parse_frontmatter(text: str) -> dict[str, str]:
    """解析 SKILL.md 顶部的 --- 元信息头（只提取 name 和 description）"""
    # 先把文本按行拆开。如果文件是空的，或者第一行不是 ---，说明没有元信息头，直接返回空字典 {}。
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}

    meta = {}

    # 从第 2 行开始往下扫，一旦碰到闭合的 ---，立刻 break 退出循环——后面的 Markdown 正文全都不管
    for line in lines[1:]:
        if line.strip() == "---":
            break
        # 表示只按第一个冒号切一刀
        if ":" in line:
            key, value = line.split(":", 1)
            meta[key.strip()] = value.strip()
    return meta

# 技能菜单生成器
def build_skills_prompt() -> str:
    # 如果项目里还没建 skills/ 目录，直接返回空字符串 ""
    if not SKILLS_DIR.exists():
        return ""

    items = []
    # 会找出所有类似 skills/git-commit/SKILL.md、skills/code-review/SKILL.md 的文件（sorted 保证每次顺序固定）。
    for skill_file in sorted(SKILLS_DIR.glob("*/SKILL.md")):
        # 只抠名片 + 兜底
        text = skill_file.read_text(encoding="utf-8", errors="replace")
        meta = _parse_frontmatter(text)
        name = meta.get("name") or skill_file.parent.name
        desc = meta.get("description") or "无描述"
        # 统一转成正斜杠路径，方便模型传给 read
        items.append(f"- **{name}** (`{skill_file.as_posix()}`): {desc}")

    if not items:
        return ""

    return (
         "\n\n--- 可用技能 (Skills) ---\n"
        "当用户请求匹配以下某个技能时，请先用 `read` 工具读取对应的 SKILL.md 获取完整指令后再执行：\n"
        + "\n".join(items)
    )