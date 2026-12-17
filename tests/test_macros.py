"""Unit tests for reusable workflow macros."""

import pytest

from snaptab import macros


def test_macro_crud_and_render(tmp_path, monkeypatch):
    monkeypatch.setattr(macros, "MACROS_DIR", tmp_path)

    steps = [
        {"op": "fill", "target": "1", "text": "{{title}}"},
        {"op": "click", "target": "2"},
    ]
    path = macros.save_macro("demo-task", steps, description="Fill and click")
    assert path.is_file()

    listed = macros.list_macros()
    assert len(listed) == 1
    assert listed[0]["name"] == "demo-task"
    assert listed[0]["steps"] == 2

    loaded = macros.load_macro("demo-task")
    rendered = macros.render_macro_steps(loaded["steps"], {"title": "Ship v0.2"})
    assert rendered[0]["text"] == "Ship v0.2"

    with pytest.raises(ValueError, match="Missing macro variable"):
        macros.render_macro_steps(loaded["steps"], {})

    assert macros.delete_macro("demo-task") is True
    assert macros.delete_macro("demo-task") is False


def test_invalid_macro_name_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(macros, "MACROS_DIR", tmp_path)
    with pytest.raises(ValueError):
        macros.save_macro("../escape", [{"op": "snap"}])
