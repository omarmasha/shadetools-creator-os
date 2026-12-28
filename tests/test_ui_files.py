import re
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


def test_desktop_ui_assets_exist():
    assert (BASE / "ui" / "index.html").is_file()
    assert (BASE / "ui" / "styles.css").is_file()
    assert (BASE / "ui" / "app.js").is_file()
    assert (BASE / "assets" / "robot_face_pixel.png").is_file()
    assert (BASE / "assets" / "s_ball_pixel.png").is_file()
    assert (BASE / "assets" / "shadetools_s.ico").is_file()


def test_interface_is_native_desktop_not_streamlit_or_browser_redirect():
    desktop = (BASE / "desktop_app.py").read_text(encoding="utf-8")
    html = (BASE / "ui" / "index.html").read_text(encoding="utf-8")
    assert "webview.create_window" in desktop
    assert "frameless=True" in desktop
    assert "streamlit" not in desktop.lower()
    assert "localhost:8501" not in html.lower()
    assert "pywebview-drag-region" in html


def test_chat_is_sequential_not_static_form():
    js = (BASE / "ui" / "app.js").read_text(encoding="utf-8")
    assert "askCurrentQuestion" in js
    assert "submitAnswer" in js
    assert "showConfirmation" in js
    assert "How many creators do you need" in js
    assert "Which countries" in js
    assert "Which platforms" in js
    assert "What niches" in js
