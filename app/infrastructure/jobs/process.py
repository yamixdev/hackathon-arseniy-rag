"""Bound process lifetime, including virtual-environment launchers on Windows."""

import os
import signal
import subprocess


def _stop_tree(process: subprocess.Popen[bytes]) -> None:
    """Stop only the owned Windows tree or isolated POSIX process group."""
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                check=False,
                timeout=5,
            )
        except subprocess.TimeoutExpired:
            pass
        finally:
            if process.poll() is None:
                process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def _drain_after_stop(process: subprocess.Popen[bytes]) -> None:
    """Bound cleanup even if a detached descendant keeps an inherited pipe open."""
    try:
        process.communicate(timeout=1)
    except subprocess.TimeoutExpired:
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                stream.close()
        process.wait(timeout=1)


def run_bounded(command: list[str], payload: bytes, *, timeout: float) -> bytes:
    """Return worker output or terminate the owned process tree after its deadline."""
    with subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=os.name != "nt",
    ) as process:
        try:
            stdout, stderr = process.communicate(payload, timeout=timeout)
        except subprocess.TimeoutExpired:
            _stop_tree(process)
            _drain_after_stop(process)
            raise
        if process.returncode:
            raise subprocess.CalledProcessError(process.returncode, command, stdout, stderr)
        return stdout
