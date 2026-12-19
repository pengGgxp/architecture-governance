"""
文件名：test_python_edges.py
作者：str1ct
修改日期：2026-12-19
描述：通过命令行验证 Python 导入采样、身份比较与覆盖报告。
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
SCRIPT = PROJECT / "scripts" / "python_edges.py"
EXAMPLES = PROJECT / "examples" / "python"


def _tree(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def _run(root: Path, *args: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), str(root), *(str(arg) for arg in args)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=10,
    )


def _snapshot(root: Path) -> dict[str, bytes | None]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes() if path.is_file() else None
        for path in root.rglob("*")
    }


class PythonEdgesTests(unittest.TestCase):
    """检查示例工具的可观察行为，不导入被测源码。"""

    def _report(self, root: Path, *args: str | Path) -> dict:
        result = _run(root, *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def test_equal_count_replaces_identity_at_same_location(self) -> None:
        """同一导入位置的等数替换不能抵消禁向新增。"""
        report = self._report(
            EXAMPLES / "after",
            "--before",
            EXAMPLES / "before",
            "--forbid",
            "domain:infra",
        )
        self.assertEqual(len(report["current"]["violations"]), 1)
        self.assertEqual(len(report["before"]["violations"]), 1)
        self.assertEqual(report["unchanged"], [])
        (new,) = report["new"]
        (removed,) = report["removed"]
        self.assertEqual(
            (new["source"], new["target"]), ("domain.service", "infra.replacement")
        )
        self.assertEqual(
            (removed["source"], removed["target"]), ("domain.service", "infra.legacy")
        )
        self.assertEqual(new["locations"], [{"file": "domain/service.py", "line": 8}])
        self.assertEqual(new["locations"], removed["locations"])

    def test_identity_ignores_line_moves_and_prefixes_stop_at_dot(self) -> None:
        """移动行号不改变依赖身份，相似字符串不是包前缀。"""
        with tempfile.TemporaryDirectory() as directory:
            files = {
                "domain/service.py": "import infra.adapter\nimport infra.adapter\nimport infrared\n",
                "domain_extra/service.py": "import infra.adapter\n",
                "infra/adapter.py": "",
                "infrared.py": "",
            }
            base = Path(directory)
            old = _tree(base / "old", files)
            files["domain/service.py"] = "\n\n" + files["domain/service.py"]
            new = _tree(base / "new", files)
            report = self._report(
                new,
                "--before",
                old,
                "--forbid",
                "domain:infra",
                "--forbid",
                "domain.service:infra.adapter",
                "--forbid",
                "domain:infra",
            )
        self.assertEqual(len(report["current"]["edges"]), 3)
        self.assertEqual((report["new"], report["removed"]), ([], []))
        (record,) = report["unchanged"]
        self.assertEqual(
            record["rules"], ["domain:infra", "domain.service:infra.adapter"]
        )
        self.assertEqual([item["line"] for item in record["locations"]], [3, 4])

    def test_relative_imports_include_package_root_and_do_not_execute_sources(
        self,
    ) -> None:
        """包根冠以目录名，采样相对导入但完全不执行源码。"""
        with tempfile.TemporaryDirectory() as directory:
            root = _tree(
                Path(directory) / "app",
                {
                    "__init__.py": "raise RuntimeError('executed')\nfrom . import infra\n",
                    "domain/service.py": "from ..infra import store\nfrom .peer import contract\n",
                    "domain/peer.py": "contract = object()\n",
                    "infra/store.py": "raise RuntimeError('executed')\n",
                },
            )
            files_before = _snapshot(root)
            report = self._report(root, "--forbid", "app.domain:app.infra")
            self.assertEqual(_snapshot(root), files_before)
        current = report["current"]
        self.assertIn(
            ("app", "app.infra"), {(e["source"], e["target"]) for e in current["edges"]}
        )
        (edge,) = current["violations"]
        self.assertEqual(
            (edge["source"], edge["target"]), ("app.domain.service", "app.infra.store")
        )
        (item,) = current["unresolved"]
        self.assertEqual(
            (item["kind"], item["target"]),
            ("from_member_origin_unknown", "app.domain.peer.contract"),
        )
        self.assertIsNone(report["before"])
        self.assertIsNone(report["new"])

    def test_reports_warnings_and_unresolved_with_no_rule(self) -> None:
        """无规则仍输出动态、坏语法和未解析证据，不把空禁向表当绿灯。"""
        with tempfile.TemporaryDirectory() as directory:
            root = _tree(
                Path(directory),
                {
                    "a.py": "import importlib as loader\nfrom importlib import import_module as load\n"
                    "loader.import_module('dep')\nload(name)\n__import__(name)\nimport dep\n"
                    "from . import other\nfrom dep import *\nimport unindexed\n",
                    "b.py": "# coding: secretlike_codec_marker\nfrom no parse\n",
                    "dep.py": "",
                    "warning.py": r"value = '\q'",
                },
            )
            current = self._report(root)["current"]
        self.assertEqual(len(current["edges"]), 1)
        self.assertEqual(current["violations"], [])
        warnings = current["coverage_warnings"]
        self.assertEqual(
            [w["line"] for w in warnings if w["kind"] == "dynamic_import_or_execution"],
            [3, 4, 5],
        )
        self.assertIn(
            ("star_import", "a.py", 8),
            {(w["kind"], w["file"], w["line"]) for w in warnings},
        )
        (parse_error,) = (w for w in warnings if w["kind"] == "parse_error")
        self.assertEqual(parse_error["file"], "b.py")
        self.assertEqual(parse_error["error_type"], "SyntaxError")
        self.assertNotIn("secretlike_codec_marker", json.dumps(warnings))
        self.assertIn(
            ("parse_warning", "warning.py", 1),
            {(w["kind"], w["file"], w["line"]) for w in warnings},
        )
        self.assertEqual(
            {w["kind"] for w in current["unresolved"]},
            {"relative_beyond_root", "module_not_indexed"},
        )

    def test_reports_ambiguous_and_empty_index(self) -> None:
        """名称冲突和空扫描均显式发出覆盖警告。"""
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            empty = base / "empty"
            empty.mkdir()
            root = _tree(
                base / "collision",
                {
                    "service.py": "import dep\nimport dep.child\n",
                    "dep.py": "",
                    "dep/child.py": "",
                },
            )
            self.assertEqual(
                self._report(empty)["current"]["coverage_warnings"][0]["kind"],
                "no_python_sources",
            )
            current = self._report(root, "--forbid", "service:dep")["current"]
        self.assertEqual(current["violations"], [])
        self.assertEqual(
            [w["kind"] for w in current["coverage_warnings"]], ["ambiguous_module"]
        )
        self.assertEqual(
            [w["kind"] for w in current["unresolved"]], ["ambiguous_target"] * 2
        )

    def test_invalid_arguments_exit_two_without_json(self) -> None:
        """根目录或规则无效时以退出码 2 报告用法错误。"""
        for root, args in (
            (EXAMPLES / "absent", ()),
            (EXAMPLES / "after" / "infra" / "replacement.py", ()),
            (EXAMPLES / "after", ("--before", EXAMPLES / "absent")),
            (EXAMPLES / "after", ("--forbid", "domain:infra:")),
            (EXAMPLES / "after", ("--forbid", "domain:infra.*")),
        ):
            with self.subTest(root=root, args=args):
                result = _run(root, *args)
                self.assertEqual(result.returncode, 2)
                self.assertIn("usage:", result.stderr.lower())
                self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
