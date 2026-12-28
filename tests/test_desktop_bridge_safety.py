from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_desktop_api_has_no_public_native_window_attribute():
    tree = ast.parse((ROOT / "desktop_api.py").read_text(encoding="utf-8"))
    assigned = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == "self":
                    assigned.add(target.attr)
    assert "window" not in assigned
    assert "store" not in assigned
    assert "repository" not in assigned
    assert "worker" not in assigned
    assert {"_window", "_store", "_repository", "_worker"}.issubset(assigned)


def test_desktop_app_uses_private_attach_method():
    text = (ROOT / "desktop_app.py").read_text(encoding="utf-8")
    assert "api._attach_window(window)" in text
    assert "api.attach_window(window)" not in text


def test_startup_has_failure_timeout():
    text = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    assert "Never leave the user on an endless splash" in text
    assert "12000" in text
