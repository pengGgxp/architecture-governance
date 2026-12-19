"""
文件名：python_edges.py
作者：str1ct
修改日期：2026-12-19
描述：只读采样 Python 源码中的本地导入边及禁向发现。
"""

from __future__ import annotations

import argparse
import ast
import json
import keyword
import os
import stat
import tokenize
import warnings as python_warnings
from collections import defaultdict
from pathlib import Path

Edge = tuple[str, str]
Rule = tuple[str, str]


def _identifier(part: str) -> bool:
    return part.isidentifier() and not keyword.iskeyword(part)


def _rule(text: str) -> Rule:
    parts = text.split(":")
    if len(parts) != 2 or not all(
        all(_identifier(name) for name in part.split(".")) for part in parts
    ):
        raise argparse.ArgumentTypeError(
            "预期 SOURCE:TARGET，双方均为点分隔的包或模块前缀"
        )
    return parts[0], parts[1]


def _root(text: str) -> Path:
    try:
        root = Path(text).resolve(strict=True)
        if text and root.is_dir():
            return root
    except (OSError, RuntimeError, ValueError):
        pass
    raise argparse.ArgumentTypeError(f"扫描根不是可访问目录：{text}")


def _inside(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _issue(
    items: list[dict], kind: str, file: str, line: int | None = None, **info: str
) -> None:
    items.append({"kind": kind, "file": file, "line": line, **info})


def _is_link(metadata: os.stat_result) -> bool:
    # 重解析属性也覆盖 Python 3.10 中的 Windows 目录联接。
    return stat.S_ISLNK(metadata.st_mode) or bool(
        getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _index(
    root: Path, warnings: list[dict]
) -> tuple[dict[Path, str], set[str], set[str]]:
    prefix = (root.name,) if (root / "__init__.py").is_file() else ()
    sources: dict[Path, str] = {}
    definitions: dict[str, list[str]] = defaultdict(list)
    packages: set[str] = set()

    def walk_error(error: OSError) -> None:
        path = Path(error.filename) if error.filename else root
        if path == root:
            raise error
        _issue(warnings, "unreadable_directory", path.relative_to(root).as_posix())

    for directory, folders, files in os.walk(root, onerror=walk_error):
        directory_path = Path(directory)
        for name in sorted(folders + [f for f in files if f.endswith(".py")]):
            path = directory_path / name
            relative = path.relative_to(root)
            folder = name in folders
            try:
                metadata = path.lstat()
            except OSError:
                _issue(warnings, "unreadable_path", relative.as_posix())
                if folder:
                    folders.remove(name)
                continue
            if _is_link(metadata):
                _issue(warnings, "skipped_link", relative.as_posix())
                if folder:
                    folders.remove(name)
                continue
            if folder:
                continue
            if not stat.S_ISREG(metadata.st_mode):
                _issue(warnings, "non_regular_source", relative.as_posix())
                continue
            package_parts = prefix + relative.parts[:-1]
            is_init = path.name == "__init__.py"
            parts = package_parts if is_init else (*package_parts, path.stem)
            if not parts or not all(_identifier(part) for part in parts):
                _issue(warnings, "invalid_module_path", relative.as_posix())
                continue
            module = ".".join(parts)
            sources[path] = module
            definitions[module].append(relative.as_posix())
            packages.update(
                ".".join(package_parts[:i]) for i in range(1, len(package_parts) + 1)
            )
        folders.sort()

    ambiguous = set()
    for module, paths in sorted(definitions.items()):
        if len(paths) > 1 or (
            module in packages and Path(paths[0]).name != "__init__.py"
        ):
            ambiguous.add(module)
            _issue(warnings, "ambiguous_module", paths[0], module=module)
    if not sources:
        _issue(warnings, "no_python_sources", ".")
    return sources, set(definitions) | packages, ambiguous


def _import_base(node: ast.ImportFrom, module: str, is_init: bool) -> str | None:
    if not node.level:
        return node.module
    parts = module.split(".") if is_init else module.split(".")[:-1]
    if len(parts) < node.level:
        return None
    parts = parts[: len(parts) - node.level + 1]
    if node.module:
        parts.append(node.module)
    return ".".join(parts)


def _dynamic_names(nodes: list[ast.AST]) -> tuple[set[str], set[str]]:
    importlib_names = {"importlib"}
    call_names = {"__import__", "exec", "eval"}
    for node in nodes:
        if isinstance(node, ast.Import):
            importlib_names.update(
                alias.asname or alias.name
                for alias in node.names
                if alias.name == "importlib"
            )
        if isinstance(node, ast.ImportFrom) and node.level == 0:
            for alias in node.names:
                if (node.module, alias.name) in {
                    ("importlib", "import_module"),
                    ("builtins", "__import__"),
                }:
                    call_names.add(alias.asname or alias.name)
    return importlib_names, call_names


def _is_dynamic(call: ast.Call, libraries: set[str], names: set[str]) -> bool:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id in names
    return (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Name)
        and (
            (func.value.id in libraries and func.attr == "import_module")
            or (func.value.id == "builtins" and func.attr == "__import__")
        )
    )


def _parse(path: Path, file: str, warnings: list[dict]) -> ast.Module | None:
    # 解析异常和警告都可能含源码原文，只保留类型和位置。
    with python_warnings.catch_warnings(record=True) as notices:
        python_warnings.simplefilter("always")
        try:
            with tokenize.open(path) as stream:
                tree = ast.parse(stream.read(), filename=file)
        except (SyntaxError, LookupError, ValueError, RecursionError) as error:
            _issue(
                warnings,
                "parse_error",
                file,
                getattr(error, "lineno", None),
                error_type=type(error).__name__,
            )
            return None
        except OSError:
            _issue(warnings, "unreadable_file", file)
            return None
    for notice in notices:
        _issue(
            warnings,
            "parse_warning",
            file,
            notice.lineno,
            warning_type=notice.category.__name__,
        )
    return tree


def _scan(root: Path, rules: list[Rule]) -> tuple[dict, dict[Edge, dict]]:
    warnings: list[dict] = []
    unresolved: list[dict] = []
    edges: dict[Edge, set[tuple[str, int]]] = defaultdict(set)
    sources, modules, ambiguous = _index(root, warnings)

    def add_edge(source: str, target: str, file: str, line: int) -> None:
        if target not in modules:
            _issue(
                unresolved,
                "module_not_indexed",
                file,
                line,
                source=source,
                target=target,
            )
        elif any(_inside(target, name) for name in ambiguous):
            _issue(
                unresolved, "ambiguous_target", file, line, source=source, target=target
            )
        else:
            edges[source, target].add((file, line))

    for path, source in sources.items():
        file = path.relative_to(root).as_posix()
        tree = _parse(path, file, warnings)
        if tree is None:
            continue
        nodes = list(ast.walk(tree))
        libraries, names = _dynamic_names(nodes)
        for node in nodes:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    add_edge(source, alias.name, file, node.lineno)
            elif isinstance(node, ast.ImportFrom):
                base = _import_base(node, source, path.name == "__init__.py")
                if base is None:
                    _issue(
                        unresolved,
                        "relative_beyond_root",
                        file,
                        node.lineno,
                        source=source,
                        target="." * node.level + (node.module or ""),
                    )
                    continue
                for alias in node.names:
                    candidate = f"{base}.{alias.name}"
                    if alias.name == "*":
                        _issue(warnings, "star_import", file, node.lineno, target=base)
                    elif base in modules and candidate not in modules:
                        _issue(
                            unresolved,
                            "from_member_origin_unknown",
                            file,
                            node.lineno,
                            source=source,
                            target=candidate,
                        )
                    # 先找实际子模块；否则只能记录 from 左侧基模块，不追踪符号来源。
                    add_edge(
                        source,
                        candidate if candidate in modules else base,
                        file,
                        node.lineno,
                    )
            elif isinstance(node, ast.Call) and _is_dynamic(node, libraries, names):
                _issue(warnings, "dynamic_import_or_execution", file, node.lineno)

    edge_records = []
    violations: dict[Edge, dict] = {}
    for (source, target), locations in sorted(edges.items()):
        record = {
            "source": source,
            "target": target,
            "locations": [
                {"file": file, "line": line} for file, line in sorted(locations)
            ],
        }
        edge_records.append(record)
        matches = [
            f"{a}:{b}" for a, b in rules if _inside(source, a) and _inside(target, b)
        ]
        if matches:
            violations[source, target] = {**record, "rules": matches}

    def ordered(items: list[dict]) -> list[dict]:
        return sorted(
            items,
            key=lambda item: (
                item["file"],
                item["line"] or 0,
                item["kind"],
                item.get("target", ""),
            ),
        )

    return {
        "edges": edge_records,
        "violations": list(violations.values()),
        "unresolved": ordered(unresolved),
        "coverage_warnings": ordered(warnings),
    }, violations


def _main() -> int:
    parser = argparse.ArgumentParser(
        description="只读采样本地 Python 导入与禁向发现，不是门禁。", allow_abbrev=False
    )
    parser.add_argument("root", metavar="ROOT", type=_root)
    parser.add_argument("--before", metavar="OLD_ROOT", type=_root)
    parser.add_argument(
        "--forbid", metavar="SOURCE:TARGET", action="append", type=_rule, default=[]
    )
    args = parser.parse_args()
    rules = sorted(set(args.forbid))
    try:
        current, current_hits = _scan(args.root, rules)
        before, before_hits = _scan(args.before, rules) if args.before else (None, {})
    except OSError as error:
        parser.error(f"读取扫描根失败：{error}")
    result = {
        "rules": [f"{a}:{b}" for a, b in rules],
        "current": current,
        "before": before,
        "new": None,
        "removed": None,
        "unchanged": None,
    }
    if before is not None:
        result.update(
            new=[
                current_hits[key]
                for key in sorted(current_hits.keys() - before_hits.keys())
            ],
            removed=[
                before_hits[key]
                for key in sorted(before_hits.keys() - current_hits.keys())
            ],
            unchanged=[
                current_hits[key]
                for key in sorted(current_hits.keys() & before_hits.keys())
            ],
        )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
