"""Isolated Python Execution Sandbox with AST Policy Enforcement, Secret-Free Subprocess & Docker Support.

Prevents host filesystem access, network exfiltration, secret/env exposure, and
runaway resource consumption when executing analytical resume computations.
"""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.models import SandboxExecResult


ALLOWED_IMPORTS = frozenset(
    {
        "math",
        "statistics",
        "datetime",
        "re",
        "json",
        "collections",
        "itertools",
        "functools",
        "decimal",
    }
)

BLOCKED_CALL_NAMES = frozenset(
    {
        "open",
        "exec",
        "eval",
        "compile",
        "__import__",
        "input",
        "breakpoint",
        "globals",
        "locals",
        "vars",
        "dir",
        "getattr",
        "setattr",
        "delattr",
        "memoryview",
    }
)

BLOCKED_ATTR_PREFIXES = ("__",)


def validate_sandbox_ast(code: str) -> tuple[bool, str | None]:
    """Static AST policy validator — rejects unsafe imports, builtins, or dunder escapes."""
    try:
        tree = ast.parse(code, mode="exec")
    except SyntaxError as exc:
        return False, f"Syntax error in sandbox code: {exc}"

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if root_mod not in ALLOWED_IMPORTS:
                    return False, f"Import '{alias.name}' is blocked by sandbox policy (allowed: {sorted(ALLOWED_IMPORTS)})."
        elif isinstance(node, ast.ImportFrom):
            root_mod = (node.module or "").split(".")[0]
            if root_mod not in ALLOWED_IMPORTS:
                return False, f"Import from '{node.module}' is blocked by sandbox policy."
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in BLOCKED_CALL_NAMES:
                return False, f"Call to blocked builtin '{node.func.id}()' is not permitted in sandbox."
        elif isinstance(node, ast.Attribute):
            if any(node.attr.startswith(p) for p in BLOCKED_ATTR_PREFIXES):
                return False, f"Access to dunder attribute '{node.attr}' is blocked by sandbox policy."
        elif isinstance(node, ast.Name):
            if node.id in ("__builtins__", "__import__", "__loader__", "__spec__"):
                return False, f"Direct access to '{node.id}' is blocked by sandbox policy."

    return True, None


_SANDBOX_HARNESS_WRAPPER = r'''
import io
import json
import sys
import contextlib

# Defense-in-depth: neutralize network sockets inside child process
try:
    import socket
    def _blocked_socket(*args, **kwargs):
        raise PermissionError("Network access is disabled inside ResumeAI sandbox.")
    socket.socket = _blocked_socket
    socket.create_connection = _blocked_socket
except Exception:
    pass

ALLOWED_MODULES = {
    "math", "statistics", "datetime", "re", "json",
    "collections", "itertools", "functools", "decimal"
}

def _safe_import(name, globals=None, locals=None, fromlist=(), level=0):
    root = name.split(".")[0]
    if root not in ALLOWED_MODULES:
        raise ImportError(f"Sandbox blocked import: {name}")
    return __import__(name, globals, locals, fromlist, level)

SAFE_BUILTINS = {
    "abs": abs, "all": all, "any": any, "bool": bool, "dict": dict,
    "enumerate": enumerate, "filter": filter, "float": float, "frozenset": frozenset,
    "int": int, "isinstance": isinstance, "len": len, "list": list, "map": map,
    "max": max, "min": min, "pow": pow, "print": print, "range": range,
    "reversed": reversed, "round": round, "set": set, "slice": slice,
    "sorted": sorted, "str": str, "sum": sum, "tuple": tuple, "zip": zip,
    "ValueError": ValueError, "TypeError": TypeError, "KeyError": KeyError,
    "__import__": _safe_import,
}

def main():
    payload = json.loads(sys.stdin.read())
    code = payload["code"]
    context_data = payload.get("context_data", {})
    stdout_buf = io.StringIO()
    env_globals = {"__builtins__": SAFE_BUILTINS, "context": context_data, "result": None}
    try:
        with contextlib.redirect_stdout(stdout_buf):
            exec(compile(code, "<resumeai_sandbox>", "exec"), env_globals, env_globals)
        out = {
            "success": True,
            "stdout": stdout_buf.getvalue()[:4000],
            "stderr": "",
            "result": env_globals.get("result"),
        }
    except Exception as exc:
        out = {
            "success": False,
            "stdout": stdout_buf.getvalue()[:4000],
            "stderr": f"{type(exc).__name__}: {exc}",
            "result": None,
        }
    sys.stdout.write(json.dumps(out, default=str))

if __name__ == "__main__":
    main()
'''


class SandboxExecutor:
    """Runs analytical Python snippets inside an isolated sandbox environment."""

    def __init__(self) -> None:
        self._settings = get_settings()

    def execute(self, code: str, context_data: dict[str, Any] | None = None) -> SandboxExecResult:
        t0 = time.perf_counter()
        isolation_checks = [
            "ast_static_policy_check",
            "secret_free_environment",
            "ephemeral_isolated_workdir",
            "network_socket_disabled",
            f"timeout_limit_{self._settings.sandbox_timeout_seconds}s",
        ]

        allowed, reason = validate_sandbox_ast(code)
        if not allowed:
            return SandboxExecResult(
                success=False,
                mode=self._settings.sandbox_mode,
                blocked_reason=reason,
                stderr=reason or "Blocked by sandbox AST policy.",
                latency_ms=round((time.perf_counter() - t0) * 1000, 2),
                isolation_checks=isolation_checks,
            )

        payload_str = json.dumps({"code": code, "context_data": context_data or {}}, default=str)

        if self._settings.sandbox_mode == "docker" and shutil.which("docker"):
            return self._run_docker(payload_str, t0, isolation_checks + ["docker_read_only_rootfs", "docker_network_none", "docker_cap_drop_all"])

        return self._run_subprocess(payload_str, t0, isolation_checks)

    def _run_subprocess(
        self, payload_str: str, t0: float, isolation_checks: list[str]
    ) -> SandboxExecResult:
        with tempfile.TemporaryDirectory(prefix="resumeai_sbx_") as tmpdir:
            runner_path = Path(tmpdir) / "runner.py"
            runner_path.write_text(_SANDBOX_HARNESS_WRAPPER, encoding="utf-8")

            # Strict minimal environment — ZERO app secrets, ZERO API keys
            clean_env: dict[str, str] = {
                "PYTHONNOUSERSITE": "1",
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONIOENCODING": "utf-8",
                "TEMP": tmpdir,
                "TMP": tmpdir,
            }
            if os.name == "nt" and "SYSTEMROOT" in os.environ:
                clean_env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]

            try:
                proc = subprocess.run(
                    [sys.executable, "-I", str(runner_path)],
                    input=payload_str,
                    capture_output=True,
                    text=True,
                    cwd=tmpdir,
                    env=clean_env,
                    timeout=self._settings.sandbox_timeout_seconds,
                )
            except subprocess.TimeoutExpired:
                return SandboxExecResult(
                    success=False,
                    mode="subprocess",
                    stderr=f"Sandbox execution timed out after {self._settings.sandbox_timeout_seconds}s.",
                    blocked_reason="timeout_exceeded",
                    latency_ms=round((time.perf_counter() - t0) * 1000, 2),
                    isolation_checks=isolation_checks,
                )

            latency_ms = round((time.perf_counter() - t0) * 1000, 2)
            if proc.returncode != 0 and not proc.stdout.strip():
                return SandboxExecResult(
                    success=False,
                    mode="subprocess",
                    stderr=(proc.stderr or "Sandbox process terminated abnormally.")[:2000],
                    latency_ms=latency_ms,
                    isolation_checks=isolation_checks,
                )

            try:
                parsed = json.loads(proc.stdout)
                return SandboxExecResult(
                    success=bool(parsed.get("success", False)),
                    mode="subprocess",
                    stdout=parsed.get("stdout", ""),
                    stderr=parsed.get("stderr", ""),
                    result=parsed.get("result"),
                    latency_ms=latency_ms,
                    isolation_checks=isolation_checks,
                )
            except json.JSONDecodeError:
                return SandboxExecResult(
                    success=False,
                    mode="subprocess",
                    stdout=proc.stdout[:1000],
                    stderr=f"Invalid sandbox JSON output. stderr={proc.stderr[:500]}",
                    latency_ms=latency_ms,
                    isolation_checks=isolation_checks,
                )

    def _run_docker(
        self, payload_str: str, t0: float, isolation_checks: list[str]
    ) -> SandboxExecResult:
        cmd = [
            "docker",
            "run",
            "--rm",
            "-i",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            f"--memory={self._settings.sandbox_max_memory_mb}m",
            "--cpus=0.5",
            "--pids-limit=32",
            self._settings.sandbox_docker_image,
            "python",
            "-I",
            "-c",
            _SANDBOX_HARNESS_WRAPPER,
        ]
        try:
            proc = subprocess.run(
                cmd,
                input=payload_str,
                capture_output=True,
                text=True,
                timeout=self._settings.sandbox_timeout_seconds + 3,
            )
            parsed = json.loads(proc.stdout)
            return SandboxExecResult(
                success=bool(parsed.get("success", False)),
                mode="docker",
                stdout=parsed.get("stdout", ""),
                stderr=parsed.get("stderr", ""),
                result=parsed.get("result"),
                latency_ms=round((time.perf_counter() - t0) * 1000, 2),
                isolation_checks=isolation_checks,
            )
        except Exception as exc:
            return SandboxExecResult(
                success=False,
                mode="docker",
                stderr=f"Docker sandbox error: {exc}",
                latency_ms=round((time.perf_counter() - t0) * 1000, 2),
                isolation_checks=isolation_checks,
            )


_executor: SandboxExecutor | None = None


def get_sandbox_executor() -> SandboxExecutor:
    global _executor
    if _executor is None:
        _executor = SandboxExecutor()
    return _executor
