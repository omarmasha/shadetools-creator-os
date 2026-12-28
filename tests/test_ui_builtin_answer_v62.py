from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
JS = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
CSS = (ROOT / "ui" / "styles.css").read_text(encoding="utf-8")


def test_builtin_answer_controls_exist():
    for element_id in (
        "use-built-in-brief",
        "settings-use-built-in",
        "copy-built-in-answer",
        "built-in-answer-text",
    ):
        assert f'id="{element_id}"' in HTML


def test_builtin_brief_is_complete():
    required = [
        "50 creators",
        "UAE",
        "Qatar",
        "KSA",
        "YouTube",
        "Instagram",
        "TikTok",
        "Twitch",
        "Gaming",
        "Technology",
        "Lifestyle",
        "Balanced",
        "65% Low tier",
    ]
    for value in required:
        assert value in JS


def test_default_brief_command_is_recognized():
    assert "use the shadetools default brief" in JS.lower()
    assert "function isBuiltInBriefCommand" in JS
    assert "function useBuiltInBrief" in JS


def test_v62_theme_overrides_are_last_and_subdued():
    assert "ShadeTools Creator OS v6.2" in CSS
    final_root = CSS.rfind(":root")
    assert final_root > CSS.find("--blue: #1da8ff")
    final_section = CSS[final_root:]
    assert "--blue: #8ab4cc" in final_section
    assert "--panel: rgba(14, 17, 20, .98)" in final_section
    assert "background: linear-gradient(180deg, #eef3f5, #dbe5ea)" in CSS


def test_html_ids_are_unique():
    ids = re.findall(r'id="([^"]+)"', HTML)
    assert len(ids) == len(set(ids))
