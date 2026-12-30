"""Opt-in execution of submitted code, for development only.

This is **not** an isolation boundary. Submissions run in a separate process,
but as the same user as the API and with its network access, so they can read
the API's environment (``SECRET_KEY``, ``DATABASE_URL``) through ``/proc``. The
construct deny-list below is easily bypassed and stops accidents, not attacks.

Execution is therefore disabled unless ``CODE_EXECUTION_ENABLED=true``, which
``config.py`` refuses in production. Enabling it safely needs a real boundary
first: a container or gVisor/Firecracker-style sandbox with its own user, no
network, and none of the API's secrets.

Notes:
  * The child runs with ``-I`` (isolated) and a stripped environment.
  * CPU time, address space, file count, and process count are limited on
    POSIX via ``setrlimit``.
  * Wall-clock timeouts are enforced by the parent.
  * Output size is bounded.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from ...config import get_settings


@dataclass(frozen=True)
class SandboxResult:
    stdout: str
    stderr: str
    exit_code: int
    timed_out: bool
    rejected: bool = False
    rejection_reason: str | None = None


_REJECTED_SUBSTRINGS = (
    "__import__(",
    "importlib",
    "ctypes",
    "socket",
    "subprocess",
    "os.system",
    "os.popen",
    "eval(",
    "exec(",
    "compile(",
)


def _posix_limits(cpu_seconds: int, memory_mb: int):
    import resource

    def apply() -> None:  # pragma: no cover - executed in the child
        # ``resource`` is POSIX-only: typeshed's stubs are guarded by platform,
        # so the attribute errors only appear when checking on Windows. The
        # ``unused-ignore`` code keeps the ignores valid on both platforms
        # (``warn_unused_ignores`` is enabled in pyproject.toml).
        resource.setrlimit(  # type: ignore[attr-defined, unused-ignore]
            resource.RLIMIT_CPU,  # type: ignore[attr-defined, unused-ignore]
            (cpu_seconds, cpu_seconds + 1),
        )
        resource.setrlimit(  # type: ignore[attr-defined, unused-ignore]
            resource.RLIMIT_AS,  # type: ignore[attr-defined, unused-ignore]
            (memory_mb * 1024 * 1024, memory_mb * 1024 * 1024),
        )
        resource.setrlimit(  # type: ignore[attr-defined, unused-ignore]
            resource.RLIMIT_NOFILE,  # type: ignore[attr-defined, unused-ignore]
            (32, 32),
        )
        resource.setrlimit(  # type: ignore[attr-defined, unused-ignore]
            resource.RLIMIT_NPROC,  # type: ignore[attr-defined, unused-ignore]
            (16, 16),
        )

    return apply


def run_python(
    code: str,
    *,
    timeout_seconds: float = 2.0,
    max_output_bytes: int = 64 * 1024,
    memory_mb: int = 256,
    cpu_seconds: int = 2,
) -> SandboxResult:
    """Execute ``code`` in a subprocess with resource limits.

    Nothing runs unless the deployment has opted in. The check lives here, at
    the only place that starts a process, so no caller can skip it.
    """
    if not get_settings().code_execution_enabled:
        return SandboxResult(
            stdout="",
            stderr="Code execution is disabled on this server.",
            exit_code=-1,
            timed_out=False,
            rejected=True,
            rejection_reason="code execution is disabled on this server",
        )

    lowered = code.lower()
    for marker in _REJECTED_SUBSTRINGS:
        if marker in lowered:
            return SandboxResult(
                stdout="",
                stderr="Code was rejected by the execution policy.",
                exit_code=-1,
                timed_out=False,
                rejected=True,
                rejection_reason=f"blocked construct: {marker}",
            )

    with tempfile.TemporaryDirectory(prefix="unmist-sandbox-") as workdir:
        script = Path(workdir) / "submission.py"
        script.write_text(code, encoding="utf-8")
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONHASHSEED": "0",
            "PYTHONIOENCODING": "utf-8",
        }
        if os.name == "nt":
            # Windows needs a few system variables to bootstrap the interpreter.
            for key in ("SystemRoot", "WINDIR", "TEMP", "TMP", "USERPROFILE", "COMSPEC"):
                value = os.environ.get(key)
                if value:
                    env[key] = value
        else:
            env["HOME"] = workdir
        command = [sys.executable, "-I", str(script)]
        kwargs: dict = dict(
            cwd=workdir,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout_seconds,
            text=True,
            errors="replace",
        )
        if os.name == "posix":
            kwargs["preexec_fn"] = _posix_limits(cpu_seconds, memory_mb)
        try:
            completed = subprocess.run(command, **kwargs)
        except subprocess.TimeoutExpired as exc:
            return SandboxResult(
                stdout=(exc.stdout or "")[:max_output_bytes] if isinstance(exc.stdout, str) else "",
                stderr="Execution timed out.",
                exit_code=-1,
                timed_out=True,
            )
        except Exception as exc:  # pragma: no cover - defensive
            return SandboxResult(
                stdout="",
                stderr=f"Sandbox error: {type(exc).__name__}",
                exit_code=-1,
                timed_out=False,
            )

        return SandboxResult(
            stdout=(completed.stdout or "")[:max_output_bytes],
            stderr=(completed.stderr or "")[:max_output_bytes],
            exit_code=completed.returncode,
            timed_out=False,
        )
