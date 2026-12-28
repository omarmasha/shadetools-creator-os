from __future__ import annotations

import ctypes
import logging
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
RUNTIME_DIR = BASE_DIR / "runtime"
RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = RUNTIME_DIR / "desktop_app.log"

logging.basicConfig(
    filename=LOG_PATH,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    encoding="utf-8",
    force=True,
)

# Keep third-party bridge logging concise. Application errors still go to desktop_app.log.
logging.getLogger("pywebview").setLevel(logging.WARNING)
logging.getLogger("webview").setLevel(logging.WARNING)




class SingleInstance:
    def __init__(self):
        self.handle = None
        self.file = None

    def acquire(self) -> bool:
        if os.name == "nt":
            kernel32 = ctypes.windll.kernel32
            kernel32.CreateMutexW.restype = ctypes.c_void_p
            kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
            self.handle = kernel32.CreateMutexW(None, False, "ShadeToolsCreatorOS_Desktop")
            return bool(self.handle) and kernel32.GetLastError() != 183
        try:
            import fcntl
            lock_path = RUNTIME_DIR / "desktop_app.lock"
            self.file = lock_path.open("w")
            fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except (OSError, ImportError):
            return False

    def release(self) -> None:
        if os.name == "nt" and self.handle:
            ctypes.windll.kernel32.ReleaseMutex(self.handle)
            ctypes.windll.kernel32.CloseHandle(self.handle)
        elif self.file:
            try:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)
            except (OSError, ImportError):
                pass
            self.file.close()


def show_error(title: str, message: str) -> None:
    logging.error("%s: %s", title, message, exc_info=True)
    if os.name == "nt":
        ctypes.windll.user32.MessageBoxW(0, message, title, 0x10)
    else:
        print(f"{title}: {message}", file=sys.stderr)


def main() -> int:
    instance = SingleInstance()
    if not instance.acquire():
        if os.name == "nt":
            ctypes.windll.user32.MessageBoxW(0, "ShadeTools Creator OS is already open.", "ShadeTools Creator OS", 0x40)
        return 0
    try:
        import webview
        from desktop_api import DesktopAPI

        api = DesktopAPI()
        index_path = BASE_DIR / "ui" / "index.html"
        icon_path = BASE_DIR / "assets" / "shadetools_s.ico"
        if not index_path.exists():
            raise FileNotFoundError(f"Missing interface file: {index_path}")

        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
        webview.settings["SHOW_DEFAULT_MENUS"] = False
        webview.settings["ALLOW_DOWNLOADS"] = False
        webview.settings["ALLOW_FILE_URLS"] = True

        entry_url = str(index_path.relative_to(BASE_DIR)).replace("\\", "/")
        window = webview.create_window(
            "ShadeTools Creator OS",
            url=entry_url,
            js_api=api,
            width=1480,
            height=920,
            min_size=(1120, 700),
            resizable=True,
            frameless=True,
            easy_drag=False,
            shadow=True,
            background_color="#05090d",
            text_select=True,
            zoomable=False,
        )
        api._attach_window(window)

        def _shutdown_searches(*_args):
            active = api._store.active_job()
            if active:
                api._worker.cancel(active["job_id"])
            return True

        def _on_loaded(*_args):
            logging.info("Desktop interface DOM loaded")
            try:
                window.evaluate_js(
                    "window.dispatchEvent(new Event('shadetools:native-loaded'));"
                    "if (window.__shadeToolsNativeLoaded) window.__shadeToolsNativeLoaded();"
                )
            except Exception as error:
                logging.warning("Could not signal frontend after DOM load: %s", error)

        def _on_shown(*_args):
            logging.info("Desktop native window shown")

        window.events.loaded += _on_loaded
        window.events.shown += _on_shown
        window.events.closing += _shutdown_searches
        logging.info("Starting ShadeTools Creator OS native window using %s", entry_url)
        webview.start(
            debug=False,
            http_server=True,
            private_mode=False,
            storage_path=str(RUNTIME_DIR / "webview_storage"),
            icon=str(icon_path) if icon_path.exists() else None,
        )
        return 0
    except Exception as error:
        show_error(
            "ShadeTools Creator OS",
            "The desktop app could not start.\n\n"
            f"{type(error).__name__}: {error}\n\n"
            f"A technical log was saved to:\n{LOG_PATH}",
        )
        return 1
    finally:
        instance.release()


if __name__ == "__main__":
    raise SystemExit(main())
