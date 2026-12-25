"""Isolated parsing processes release resources when the deadline expires."""

import os
import socket
import subprocess
import sys
from time import monotonic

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
        f"import socket,time;s=socket.socket();s.bind(('127.0.0.1',{port}));s.listen();time.sleep(30)",
    ]
    with pytest.raises(subprocess.TimeoutExpired):
        run_bounded(command, b"", timeout=1)
    with socket.socket() as probe:
        assert probe.connect_ex(("127.0.0.1", port)) != 0


def test_timed_out_tree_releases_grandchild_listener_and_pipes(tmp_path):
    """The timeout must cover descendants even when they inherit output pipes."""
    marker = tmp_path / "grandchild-port"
    grandchild = (
        "import socket,time;from pathlib import Path;"
        "s=socket.socket();s.bind(('127.0.0.1',0));s.listen();"
        f"Path({str(marker)!r}).write_text(str(s.getsockname()[1]));"
        "time.sleep(4)"
    )
    parent = (
        "import subprocess,sys,time;"
        f"subprocess.Popen([sys.executable,'-c',{grandchild!r}]);"
        "time.sleep(4)"
    )
    started = monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        run_bounded([sys.executable, "-c", parent], b"", timeout=1)
    duration = monotonic() - started
    port = int(marker.read_text())
    with socket.socket() as probe:
        assert probe.connect_ex(("127.0.0.1", port)) != 0
    assert duration < 3, f"Waited {duration:.2f}s for inherited pipes after the deadline"


def test_worker_failure_preserves_exit_code_and_diagnostic_output():
    with pytest.raises(subprocess.CalledProcessError) as caught:
        run_bounded(
            [sys.executable, "-c", "import sys;sys.stderr.write('parse failed');sys.exit(7)"],
            b"",
            timeout=3,
        )
    assert caught.value.returncode == 7
    assert caught.value.stderr == b"parse failed"


@pytest.mark.skipif(os.name != "nt", reason="Windows taskkill fallback")
def test_stalled_tree_termination_still_reaps_the_direct_worker(monkeypatch):
    from app.infrastructure.jobs import process as worker

    def stalled_taskkill(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(worker.subprocess, "run", stalled_taskkill)
    started = monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        run_bounded([sys.executable, "-c", "import time;time.sleep(10)"], b"", timeout=0.2)
    assert monotonic() - started < 3


def test_pipe_drain_failure_does_not_hide_the_original_timeout(monkeypatch):
    from app.infrastructure.jobs import process as worker

    original = subprocess.Popen

    class DelayedPipe(original):
        def communicate(self, input=None, timeout=None):
            if timeout == 1:
                raise subprocess.TimeoutExpired(self.args, timeout)
            return super().communicate(input=input, timeout=timeout)

    monkeypatch.setattr(worker.subprocess, "Popen", DelayedPipe)
    with pytest.raises(subprocess.TimeoutExpired) as caught:
        run_bounded([sys.executable, "-c", "import time;time.sleep(10)"], b"", timeout=0.2)
    assert caught.value.timeout == 0.2
