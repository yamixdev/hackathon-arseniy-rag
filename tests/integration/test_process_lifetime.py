"""Isolated parsing processes release resources when the deadline expires."""

import socket
import subprocess
import sys

import pytest

from app.infrastructure.jobs.process import run_bounded


def test_timed_out_child_releases_its_listener():
    """A virtual-environment launcher must not leave the interpreter behind."""
    with socket.socket() as available:
        available.bind(("127.0.0.1", 0))
        port = available.getsockname()[1]
    command = [
        sys.executable,
        "-c",
        f"import socket,time;s=socket.socket();s.bind(('127.0.0.1',{port}));"
        "s.listen();time.sleep(30)",
    ]
    with pytest.raises(subprocess.TimeoutExpired):
        run_bounded(command, b"", timeout=1)
    with socket.socket() as probe:
        assert probe.connect_ex(("127.0.0.1", port)) != 0
