# ── STEP 0: Frozen-mode DLL path fix (MUST be before any C-extension import) ──
import sys
import os

if getattr(sys, 'frozen', False):
    _bundle = sys._MEIPASS
    # Ensure the bundle directory is on PATH for Windows DLL search
    _path = os.environ.get('PATH', '')
    if _bundle not in _path:
        os.environ['PATH'] = _bundle + os.pathsep + _path
    # Python 3.8+ explicit DLL directory registration
    if hasattr(os, 'add_dll_directory'):
        try:
            os.add_dll_directory(_bundle)
        except OSError:
            pass

# ── STEP 1: Now safe to import C-extensions ──
import ctypes
import _ctypes  # noqa: F401 — force-validate DLL loading early

import threading
import time
import traceback
import subprocess
import signal
import urllib.request
import urllib.error

# ── Patch signal to prevent ValueError in Streamlit/FastAPI background threads ──
_original_signal = signal.signal

def _patched_signal(signum, handler):
    if threading.current_thread() is threading.main_thread():
        return _original_signal(signum, handler)
    return None

signal.signal = _patched_signal  # type: ignore


def kill_port(port):
    """Kill any process currently listening on the given port (Windows only)."""
    try:
        result = subprocess.run(
            ['netstat', '-ano'],
            capture_output=True, text=True, timeout=5
        )
        for line in result.stdout.splitlines():
            if f':{port}' in line and 'LISTENING' in line:
                parts = line.split()
                pid = int(parts[-1])
                if pid > 0:
                    try:
                        os.kill(pid, signal.SIGTERM)
                        log_info(f"Killed process {pid} on port {port}")
                    except (ProcessLookupError, PermissionError, OSError) as e:
                        log_error(f"Could not kill PID {pid} on port {port}: {e}")
    except Exception as e:
        log_error(f"kill_port({port}) failed: {e}")

# ── Base path ──
if getattr(sys, 'frozen', False):
    BASE_DIR = sys._MEIPASS
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

# ── Streamlit environment variables (set BEFORE importing streamlit) ──
os.environ['STREAMLIT_SERVER_PORT'] = '8501'
os.environ['STREAMLIT_SERVER_HEADLESS'] = 'true'
os.environ['STREAMLIT_GLOBAL_DEVELOPMENT_MODE'] = 'false'
os.environ['STREAMLIT_BROWSER_GATHER_USAGE_STATS'] = 'false'
os.environ['STREAMLIT_BROWSER_SERVER_ADDRESS'] = '127.0.0.1'

# Crash log
def log_error(msg):
    try:
        log_dir = os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else '.'
        log_path = os.path.join(log_dir, 'crash_log.txt')
        with open(log_path, 'a', encoding='utf-8') as f:
            f.write(f"[{time.ctime()}] {msg}\n")
    except Exception:
        pass


def log_info(msg):
    try:
        log_dir = os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else '.'
        log_path = os.path.join(log_dir, 'crash_log.txt')
        with open(log_path, 'a', encoding='utf-8') as f:
            f.write(f"[{time.ctime()}] INFO: {msg}\n")
    except Exception:
        pass


try:
    # matplotlib — early init
    try:
        import matplotlib
        matplotlib.use('Agg')
    except Exception as e:
        log_error(f"Matplotlib import error: {e}")

    import webview
    import uvicorn

    # ─────────────────────────────────────────────────────
    # FastAPI — uvicorn in-process (no subprocess)
    # ─────────────────────────────────────────────────────
    def start_fastapi():
        try:
            from backend.main import app
            log_info("FastAPI starting on 127.0.0.1:8000")
            uvicorn.run(app, host='127.0.0.1', port=8000, log_level='warning')
        except Exception:
            log_error(f"FastAPI crash: {traceback.format_exc()}")

    # ─────────────────────────────────────────────────────
    # Streamlit — programmatic in-process launch
    # Uses streamlit.web.bootstrap.run() to avoid the
    # subprocess re-spawn that breaks frozen executables.
    # ─────────────────────────────────────────────────────
    def start_streamlit():
        try:
            app_path = os.path.join(BASE_DIR, 'frontend', 'app.py')
            log_info(f"Streamlit app path: {app_path}")
            log_info(f"App path exists: {os.path.exists(app_path)}")

            # ── Method 1: bootstrap.run() — direct in-process, no subprocess ──
            try:
                from streamlit.web.bootstrap import run as st_bootstrap_run
                log_info("Using streamlit.web.bootstrap.run() [in-process]")

                # Streamlit reads flag_options from its internal config
                # We already set env vars above, but also configure via
                # streamlit's config API:
                from streamlit import config
                config.set_option('server.port', 8501)
                config.set_option('server.headless', True)
                config.set_option('global.developmentMode', False)
                config.set_option('browser.gatherUsageStats', False)

                st_bootstrap_run(app_path, args=[], flag_options={}, is_hello=False)
                return
            except ImportError:
                log_info("bootstrap.run not available, falling back to stcli._main_run")

            # ── Method 2: stcli._main_run() — fallback ──
            try:
                from streamlit.web.cli import _main_run
                log_info("Using stcli._main_run() [fallback]")
                _main_run(app_path, args=[])
                return
            except (ImportError, AttributeError):
                log_info("_main_run not available, falling back to stcli.main")

            # ── Method 3: stcli.main() with sys.argv — last resort ──
            from streamlit.web import cli as stcli
            log_info("Using stcli.main() with sys.argv [last resort]")
            sys.argv = [
                "streamlit", "run", app_path,
                "--server.port", "8501",
                "--server.headless", "true",
                "--global.developmentMode", "false",
                "--browser.gatherUsageStats", "false",
            ]
            stcli.main()

        except Exception:
            log_error(f"Streamlit crash: {traceback.format_exc()}")

    # ─────────────────────────────────────────────────────
    # Health check — wait until Streamlit is actually ready
    # ─────────────────────────────────────────────────────
    def wait_for_streamlit(url='http://127.0.0.1:8501', timeout=30):
        """Poll Streamlit until it responds or timeout is reached."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                req = urllib.request.urlopen(url, timeout=2)
                if req.status == 200:
                    log_info("Streamlit is ready!")
                    return True
            except (urllib.error.URLError, OSError):
                pass
            time.sleep(0.5)
        log_error(f"Streamlit did not start within {timeout}s")
        return False

    # ─────────────────────────────────────────────────────
    # Main
    # ─────────────────────────────────────────────────────
    def main():
        try:
            log_info("=" * 50)
            log_info("RaporAjani starting")
            log_info(f"BASE_DIR = {BASE_DIR}")
            log_info(f"Frozen = {getattr(sys, 'frozen', False)}")

            # 1. Free ports if already in use (e.g. previous run didn't exit cleanly)
            kill_port(8000)
            kill_port(8501)

            # 2. Start servers in background threads
            threading.Thread(target=start_fastapi, daemon=True).start()
            threading.Thread(target=start_streamlit, daemon=True).start()

            # 2. Wait until Streamlit is actually serving (not a fixed sleep!)
            log_info("Waiting for Streamlit to become ready...")
            ready = wait_for_streamlit(timeout=30)
            if not ready:
                log_error("Streamlit never became ready — opening webview anyway")

            # 3. Open desktop window
            log_info("Opening pywebview window")
            webview.create_window(
                title='Akademik Rapor Otonom Sistemi',
                url='http://127.0.0.1:8501',
                width=1280,
                height=860,
                resizable=True,
                confirm_close=True,
            )

            webview.start()
            log_info("pywebview closed, exiting")

        except Exception:
            log_error(f"Main loop crash: {traceback.format_exc()}")

    if __name__ == '__main__':
        main()

except Exception as e:
    log_error(f"GLOBAL CRASH: {traceback.format_exc()}")
    print(traceback.format_exc())
    input("Çıkmak için Enter'a basın...")