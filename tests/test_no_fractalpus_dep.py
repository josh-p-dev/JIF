from __future__ import annotations

import ast
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_no_fractalpus_imports_in_src_or_tests() -> None:
    offenders: list[str] = []
    for folder in ("src", "tests"):
        root = REPO_ROOT / folder
        if not root.exists():
            continue
        for py_file in root.rglob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name == "fractalpus" or alias.name.startswith("fractalpus."):
                            offenders.append(f"{py_file}: import {alias.name}")
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    if mod == "fractalpus" or mod.startswith("fractalpus."):
                        offenders.append(f"{py_file}: from {mod} import ...")
    assert offenders == [], f"Forbidden fractalpus imports found: {offenders}"


def test_no_fractalpus_dependency_in_pyproject() -> None:
    pyproject_path = REPO_ROOT / "pyproject.toml"
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    project = data.get("project", {})

    deps: list[str] = list(project.get("dependencies", []))
    for extra_deps in project.get("optional-dependencies", {}).values():
        deps.extend(extra_deps)

    forbidden = [dep for dep in deps if "fractalpus" in dep.lower()]
    assert forbidden == [], f"Forbidden fractalpus dependencies in pyproject.toml: {forbidden}"
