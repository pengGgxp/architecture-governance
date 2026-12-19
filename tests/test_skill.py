"""
文件名：test_skill.py
作者：str1ct
修改日期：2026-12-19
描述：验证架构治理 Skill 的入口、模式及文档分发路径。
"""

import re
import unittest
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote

_ROOT = Path(__file__).resolve().parents[1]
_ENTRY = _ROOT / "SKILL.md"
_MODES = {"audit", "design", "bootstrap", "refactor", "review", "verify"}
_FRONTMATTER = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.DOTALL)
_BLOCKS = re.compile(
    r"^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[ \t]*$|<!--.*?-->",
    re.MULTILINE | re.DOTALL,
)
# 只识别包内使用的行内链接；跳过代码示例，不实现通用 Markdown。
_LINK = re.compile(r"(?<!\\)\[[^\]\n]+\]\([ \t]*<?([^<>\s()]+)>?[ \t]*\)|`[^`\n]*`")
_HOST_PATH = re.compile(
    r"(?i)(?<![\w/:])(?:[a-z]:[\\/]|file://|\\\\[^\\\s]+[\\/]"
    r"|~[\\/]|/(?:home|users|root|mnt|volumes|private|opt|tmp|var/tmp)/)"
)


def _documents() -> Iterator[Path]:
    for path in sorted(_ROOT.rglob("*.md")):
        if not any(part.startswith(".") for part in path.relative_to(_ROOT).parts):
            yield path


class SkillPackageTests(unittest.TestCase):
    """验证可复制的 Skill 包与文档导航。"""

    def test_root_frontmatter(self) -> None:
        """检查包根入口声明标准名称与非空的单行描述。"""
        header = _FRONTMATTER.match(_ENTRY.read_text(encoding="utf-8"))
        if header is None:
            self.fail("SKILL.md 必须以 --- 分隔的 frontmatter 开头")
        fields = {}
        for key in ("name", "description"):
            values = re.findall(rf"^{key}:[ \t]+([^\n]*)", header[1], re.MULTILINE)
            self.assertEqual(len(values), 1, f"frontmatter 应恰好声明一个 {key}")
            value = values[0].strip()
            if value.startswith(('"', "'")):
                self.assertGreaterEqual(len(value), 2)
                self.assertEqual(value[0], value[-1], f"{key} 的引号未闭合")
                value = value[1:-1].strip()
            fields[key] = value
        self.assertEqual(fields["name"], "architecture-governance")
        description = fields["description"]
        self.assertTrue(description and not description.startswith("#"))
        self.assertNotIn(description.lower(), {"null", "~", "[]", "{}", "|", ">"})

    def test_entry_declares_six_modes(self) -> None:
        """检查模式表首列的六个公开标识，不固定文案或顺序。"""
        body = _FRONTMATTER.sub("", _ENTRY.read_text(encoding="utf-8"), count=1)
        labels = re.findall(
            r"^[ \t]*\|[ \t]*`([a-z]+)`[^|\n]*\|", _BLOCKS.sub("", body), re.MULTILINE
        )
        self.assertCountEqual(labels, _MODES)

    def test_local_links_resolve_inside_package(self) -> None:
        """检查本地链接目标是包内现存文件，不探测外链或锚点。"""
        for source in _documents():
            text = _BLOCKS.sub("", source.read_text(encoding="utf-8"))
            for target in filter(None, _LINK.findall(text)):
                path = unquote(target.split("#", 1)[0].split("?", 1)[0])
                if not path:
                    continue
                with self.subTest(source=source.relative_to(_ROOT), target=target):
                    self.assertNotRegex(path, r"(?i)^(?:[a-z]:|file:|/)|\\")
                    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", path):
                        continue
                    resolved = (source.parent / path).resolve()
                    self.assertTrue(resolved.is_relative_to(_ROOT), "链接越出 Skill 包")
                    self.assertTrue(resolved.is_file(), "链接目标不是现存文件")

    def test_docs_do_not_embed_host_paths(self) -> None:
        """检查正文及命令示例没有写死常见宿主路径。"""
        for source in _documents():
            lines = source.read_text(encoding="utf-8").splitlines()
            for number, line in enumerate(lines, 1):
                if _HOST_PATH.search(line):
                    with self.subTest(source=source.relative_to(_ROOT), line=number):
                        self.fail("请改用包内相对路径或由使用者提供的项目根")
