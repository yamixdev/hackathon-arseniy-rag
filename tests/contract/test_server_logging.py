"""The default server must not emit query strings into access logs."""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen


def test_default_startup_hides_search_text(tmp_path):
    """Observe the real process output instead of inspecting logging configuration."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    env = {
        **os.environ,
        "DB_PATH": str(tmp_path / "log.db"),
        "LLM_MODE": "mock",
        "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"],
        "RAG_DOCUMENTS_PATH": "",
        "RAG_DEMO": "0",
    }
    marker = "synthetic_private_marker_917"
    with (tmp_path / "server.log").open("w+", encoding="utf-8") as output:
        server = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "scripts.start",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            env=env,
            stdout=output,
            stderr=output,
        )
        try:
            deadline = time.monotonic() + 15
            while True:
                try:
                    with urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1):
                        break
                except (URLError, TimeoutError):
                    if time.monotonic() >= deadline:
                        raise AssertionError("Server did not start")
                    time.sleep(0.1)
            try:
                urlopen(f"http://127.0.0.1:{port}/api/search?q={marker}", timeout=3).close()
            except HTTPError as error:
                assert error.code == 503
        finally:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(server.pid), "/T", "/F"],
                    capture_output=True,
                    check=False,
                )
            else:
                server.terminate()
            server.wait(timeout=10)
        output.seek(0)
        assert marker not in output.read()
