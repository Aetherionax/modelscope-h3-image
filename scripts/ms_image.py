#!/usr/bin/env python3
"""ModelScope MiniMax-H3-Image client for text-to-image and one-reference editing.

Only the Python standard library is required. stdout is always one JSON object;
progress messages go to stderr. The only optional Token file lives inside the Skill.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import getpass
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

SKILL_VERSION = "0.7.1"
SCHEMA_VERSION = 1
MODEL_ID = "MiniMax/MiniMax-H3-Image"
DEFAULT_API_BASE = "https://api-inference.modelscope.cn/"
DEFAULT_INTERVAL = 5.0
MIN_INTERVAL = 0.2
DEFAULT_TIMEOUT = 600.0
MAX_API_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_IMAGE_BYTES = 64 * 1024 * 1024
API_BASE_ENV = "MODELSCOPE_API_BASE"
NO_PROMPT_ENV = "MODELSCOPE_IMAGE_NO_PROMPT"
ENV_TOKEN_NAMES = ("MODELSCOPE_API_TOKEN", "MODELSCOPE_API_KEY", "MODELSCOPE_TOKEN")
LOCAL_ENV_FILENAME = ".env"
USER_AGENT = f"modelscope-h3-image-skill/{SKILL_VERSION}"

SIZE_MIN = 64
SIZE_MAX = 2048
SEED_MAX = 2**31 - 1
MAX_REFERENCE_BYTES = 5 * 1024 * 1024
MAX_RESPONSE_CHARS = 2000
TRANSIENT_STATUSES = {408, 425, 429, 500, 502, 503, 504}
TERMINAL_FAILURE_STATUSES = {"FAILED", "CANCELED", "CANCELLED", "EXPIRED", "ABORTED", "TIMED_OUT"}
POLL_RETRY_DELAYS = (1.0, 2.0, 4.0)
DOWNLOAD_RETRY_DELAYS = (1.0, 2.0)
TIMEOUT_ERRORS = (TimeoutError, socket.timeout)
INTERACTIVE_LOGIN_TIMEOUT = 300.0
LOGIN_STATUS_POLL = 0.1


class SkillError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        exit_code: int = 1,
        retryable: bool = False,
        hint: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code
        self.retryable = retryable
        self.hint = hint
        self.details = details

    def to_dict(self) -> dict[str, Any]:
        error: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
        }
        if self.hint:
            error["hint"] = self.hint
        if self.details:
            error["details"] = self.details
        return {"ok": False, "error": error}


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        raise SkillError("INVALID_ARGUMENT", message, exit_code=2)


def log(message: str) -> None:
    print(f"[ms-image] {message}", file=sys.stderr, flush=True)


def output_json(value: dict[str, Any]) -> None:
    value.setdefault("schema_version", SCHEMA_VERSION)
    print(json.dumps(value, ensure_ascii=False, indent=2))


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            with contextlib.suppress(OSError, ValueError):
                reconfigure(encoding="utf-8", errors="backslashreplace")


def redact(text: str, token: str) -> str:
    return text.replace(token, "***REDACTED***") if token else text


def redact_known_secrets(text: str) -> str:
    """Best-effort redaction for unexpected exception messages."""
    candidates = [os.environ.get(name, "").strip() for name in ENV_TOKEN_NAMES]
    with contextlib.suppress(OSError, UnicodeError):
        stored = read_local_token()
        if stored:
            candidates.append(stored)
    for value in candidates:
        if value:
            text = redact(text, value)
    return text


# ---------------------------------------------------------------------------
# Credentials: process environment > <skill>/.env. Nothing outside the Skill.
# ---------------------------------------------------------------------------


SKILL_ROOT = Path(__file__).resolve().parents[1]


def credentials_path() -> Path:
    return SKILL_ROOT / LOCAL_ENV_FILENAME


def read_local_token() -> str | None:
    try:
        lines = credentials_path().read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return None
    values: dict[str, str] = {}
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped[7:].lstrip()
        key, separator, value = stripped.partition("=")
        key, value = key.strip(), value.strip()
        if not separator or key not in ENV_TOKEN_NAMES or not value:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if value and key not in values:
            values[key] = value
    return next((values[name] for name in ENV_TOKEN_NAMES if name in values), None)


def write_token_file(token: str) -> Path:
    path = credentials_path()
    payload = f"MODELSCOPE_API_TOKEN={token}\n".encode()
    fd, temporary = tempfile.mkstemp(
        prefix=f"{LOCAL_ENV_FILENAME}.", dir=str(path.parent)
    )
    try:
        with contextlib.suppress(OSError):
            os.chmod(temporary, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        temporary = ""
        with contextlib.suppress(OSError):
            os.chmod(path, 0o600)
    finally:
        if temporary:
            with contextlib.suppress(OSError):
                os.unlink(temporary)
    return path


def validate_token(token: str) -> str:
    token = token.strip()
    if not token:
        raise SkillError(
            "AUTH_MISSING",
            "未配置 ModelScope Token。",
            hint=(
                "请在用户自己的终端运行 `auth set`，或由宿主注入 MODELSCOPE_API_TOKEN。"
            ),
            exit_code=3,
        )
    if any(char.isspace() for char in token) or len(token) > 4096:
        raise SkillError(
            "AUTH_INVALID_FORMAT",
            "Token 格式异常；请重新运行 `auth set`，只粘贴令牌本身。",
            exit_code=3,
        )
    return token


def resolve_token() -> str:
    for name in ENV_TOKEN_NAMES:
        value = os.environ.get(name, "").strip()
        if value:
            return validate_token(value)
    stored = read_local_token()
    if stored:
        return validate_token(stored)
    return validate_token("")


def token_info() -> dict[str, Any]:
    for name in ENV_TOKEN_NAMES:
        if os.environ.get(name, "").strip():
            return {"configured": True, "source": "environment", "variable": name}
    stored = read_local_token()
    if stored:
        return {
            "configured": True,
            "source": "skill_env",
            "file": str(credentials_path()),
        }
    return {
        "configured": False,
        "source": None,
        "default_file": str(credentials_path()),
    }


def save_credential(token: str) -> dict[str, Any]:
    token = validate_token(token)
    try:
        path = write_token_file(token)
    except OSError as exc:
        raise SkillError(
            "CREDENTIAL_STORAGE_FAILED",
            "无法写入 Skill 目录内的 .env。",
            hint="让 Skill 目录可写，或只用宿主环境变量。",
            details={"reason": type(exc).__name__},
        ) from None
    return {"storage": "skill_env", "file": str(path)}


def prompt_and_save() -> dict[str, Any]:
    try:
        entered = getpass.getpass("ModelScope Access Token（输入不会显示）: ")
    except EOFError:
        raise SkillError(
            "AUTH_MISSING",
            "未读取到 ModelScope Token。",
            hint="请重新运行 `auth set`，或由宿主设置 MODELSCOPE_API_TOKEN。",
            exit_code=3,
        ) from None
    if not entered.strip():
        raise SkillError(
            "AUTH_MISSING",
            "未输入 ModelScope Token。",
            hint="请重新运行 `auth set`，或由宿主设置 MODELSCOPE_API_TOKEN。",
            exit_code=3,
        )
    return save_credential(entered)


def _write_login_status(path: Path, code: int) -> None:
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(str(int(code)), encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        with contextlib.suppress(OSError):
            temporary.unlink()


def _read_login_status(path: Path) -> int | None:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def handle_terminal_login(args: argparse.Namespace) -> int:
    """Run inside a separate terminal; plain text only and never prints the Token."""
    code = 1
    try:
        result = prompt_and_save()
        print(f"Token 已保存到 {result['file']}。完成后可关闭此窗口。", flush=True)
        code = 0
    except SkillError as exc:
        print(f"配置失败：{exc.message}", file=sys.stderr, flush=True)
        code = exc.exit_code
    except KeyboardInterrupt:
        print("已取消。", file=sys.stderr, flush=True)
        code = 130
    except Exception as exc:  # noqa: BLE001 - terminal boundary must report a status
        print(f"配置失败：{type(exc).__name__}", file=sys.stderr, flush=True)
        code = 1
    finally:
        if args.status_file:
            _write_login_status(Path(args.status_file), code)
    if code and args.pause_on_error:
        with contextlib.suppress(EOFError, KeyboardInterrupt):
            input("按回车关闭窗口...")
    return code


def _wait_for_login(
    status_path: Path, process: subprocess.Popen[bytes] | None = None
) -> int | None:
    """Return the child code, -1 if it failed to start, None on timeout."""
    deadline = time.monotonic() + INTERACTIVE_LOGIN_TIMEOUT
    while True:
        code = _read_login_status(status_path)
        if code is not None:
            return code
        if process is not None:
            return_code = process.poll()
            if return_code is not None and return_code != 0:
                return -1
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        time.sleep(min(LOGIN_STATUS_POLL, remaining))


def _login_in_macos_terminal() -> bool:
    runtime = Path(tempfile.mkdtemp(prefix="ms-image-login-"))
    status = runtime / "status"
    launcher = runtime / "ModelScope Token.command"
    python = shlex.quote(sys.executable)
    script = shlex.quote(str(Path(__file__).resolve()))
    result_file = shlex.quote(str(status))
    launcher.write_text(
        "#!/bin/sh\n"
        f"{python} {script} _login\n"
        "rc=$?\n"
        f"printf '%s\\n' \"$rc\" > {result_file}\n"
        'exit "$rc"\n',
        encoding="utf-8",
    )
    os.chmod(launcher, 0o700)
    try:
        opened = subprocess.run(
            ["/usr/bin/open", "-a", "Terminal", str(launcher)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        shutil.rmtree(runtime, ignore_errors=True)
        return False
    if opened.returncode != 0:
        shutil.rmtree(runtime, ignore_errors=True)
        return False
    code = _wait_for_login(status)
    if code is not None:
        shutil.rmtree(runtime, ignore_errors=True)
        return code == 0
    # The user may still finish typing after our wait expires; keep the launcher.
    return False


def _login_in_windows_terminal() -> bool:
    python = sys.executable
    if Path(python).name.lower() == "pythonw.exe":
        console_python = Path(python).with_name("python.exe")
        if console_python.is_file():
            python = str(console_python)
    command = [
        "cmd.exe",
        "/d",
        "/c",
        "start",
        "",
        "/wait",
        python,
        str(Path(__file__).resolve()),
        "_login",
        "--pause-on-error",
    ]
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return process.wait(timeout=INTERACTIVE_LOGIN_TIMEOUT) == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _login_in_linux_terminal() -> bool:
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False
    runtime = Path(tempfile.mkdtemp(prefix="ms-image-login-"))
    status = runtime / "status"
    base = [
        sys.executable,
        str(Path(__file__).resolve()),
        "_login",
        "--status-file",
        str(status),
    ]
    terminals = (
        ("x-terminal-emulator", ["-e", *base]),
        ("gnome-terminal", ["--wait", "--", *base]),
        ("konsole", ["-e", *base]),
        ("xfce4-terminal", ["--disable-server", "-x", *base]),
        ("xterm", ["-e", *base]),
        ("kitty", base),
        ("alacritty", ["-e", *base]),
    )
    for name, arguments in terminals:
        executable = shutil.which(name)
        if executable is None:
            continue
        try:
            process = subprocess.Popen(
                [executable, *arguments],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError:
            continue
        started = time.monotonic()
        code = _wait_for_login(status, process)
        if code is None:
            # Keep the status directory for the still-open login window.
            return False
        if code >= 0:
            shutil.rmtree(runtime, ignore_errors=True)
            return code == 0
        if time.monotonic() - started < 2:
            continue
        shutil.rmtree(runtime, ignore_errors=True)
        return False
    shutil.rmtree(runtime, ignore_errors=True)
    return False


def launch_login_terminal() -> bool:
    if sys.platform == "darwin":
        return _login_in_macos_terminal()
    if os.name == "nt":
        return _login_in_windows_terminal()
    return _login_in_linux_terminal()


def _env_enabled(name: str) -> bool:
    value = os.environ.get(name, "").strip().lower()
    return value not in ("", "0", "false", "no", "off")


def acquire_token() -> str:
    """Resolve a Token; if absent, let the user enter it outside the Agent."""
    try:
        return resolve_token()
    except SkillError as exc:
        if exc.code != "AUTH_MISSING":
            raise
    if _env_enabled(NO_PROMPT_ENV) or any(
        _env_enabled(name)
        for name in ("CI", "GITHUB_ACTIONS", "GITLAB_CI", "BUILDKITE", "TF_BUILD")
    ):
        return validate_token("")
    if sys.stdin.isatty() and sys.stdout.isatty():
        log("未检测到 Token，请在本终端输入（输入不会显示）。")
        saved = prompt_and_save()
        log(f"Token 已保存到 {saved['file']}，继续执行。")
        return resolve_token()
    log("未检测到 Token，正在打开本地终端窗口供输入。")
    if not launch_login_terminal():
        raise SkillError(
            "AUTH_MISSING",
            "未配置 ModelScope Token，窗口登录未完成。",
            hint="在终端运行 `auth set`，或由宿主设置 MODELSCOPE_API_TOKEN。",
            exit_code=3,
        )
    log("Token 已保存，继续执行。")
    return resolve_token()


def handle_auth(args: argparse.Namespace) -> int:
    if args.auth_command == "status":
        info = token_info()
        if getattr(args, "check", False) and not info.get("configured"):
            raise SkillError(
                "AUTH_MISSING",
                "未配置 ModelScope Token。",
                hint="运行 `auth set`，或由宿主设置 MODELSCOPE_API_TOKEN。",
                exit_code=3,
            )
        output_json({"ok": True, **info})
        return 0
    if args.auth_command == "set":
        output_json({"ok": True, **prompt_and_save()})
        return 0
    if args.auth_command == "clear":
        path = credentials_path()
        try:
            path.unlink()
            removed = [str(path)]
        except FileNotFoundError:
            removed = []
        except OSError as exc:
            raise SkillError(
                "CREDENTIAL_CLEAR_FAILED",
                "无法删除 Skill 目录内的 .env。",
                details={"reason": type(exc).__name__, "file": str(path)},
            ) from None
        output_json(
            {
                "ok": True,
                "removed_files": removed,
                "still_configured_from_environment": any(
                    os.environ.get(name, "").strip() for name in ENV_TOKEN_NAMES
                ),
            }
        )
        return 0
    raise SkillError(
        "INVALID_ARGUMENT", f"未知 auth 操作: {args.auth_command}", exit_code=2
    )


# ---------------------------------------------------------------------------
# ModelScope API and polling
# ---------------------------------------------------------------------------


def api_base() -> str:
    raw = os.environ.get(API_BASE_ENV, DEFAULT_API_BASE).strip() or DEFAULT_API_BASE
    parsed = urllib.parse.urlsplit(raw)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    local_http = scheme == "http" and host in ("127.0.0.1", "localhost", "::1")
    if scheme != "https" and not local_http:
        raise SkillError(
            "INVALID_API_BASE",
            f"{API_BASE_ENV} 只允许 https（本机回环 http 仅用于测试）。",
            exit_code=2,
            hint="不要通过明文 HTTP 发送 Token；测试请使用 127.0.0.1 / localhost。",
        )
    if not parsed.netloc or parsed.query or parsed.fragment:
        raise SkillError(
            "INVALID_API_BASE",
            f"{API_BASE_ENV} 不是有效的 API 根地址。",
            exit_code=2,
            hint="形如 https://api-inference.modelscope.cn/，不要带查询串或片段。",
        )
    return raw.rstrip("/") + "/"


def classify_http_error(status: int) -> tuple[str, int]:
    if status in (401, 403):
        return "AUTH_FAILED", 3
    if status == 402:
        return "INSUFFICIENT_BALANCE", 8
    if status == 429:
        return "RATE_LIMITED", 8
    if status in (400, 404, 409, 422):
        return "REQUEST_REJECTED", 4
    if status >= 500:
        return "SERVER_ERROR", 5
    return "HTTP_ERROR", 5


def response_preview(raw: bytes, token: str) -> str:
    text = raw.decode("utf-8", errors="replace")
    try:
        value: Any = json.loads(text)
        if isinstance(value, (dict, list)):
            text = json.dumps(value, ensure_ascii=False)
    except json.JSONDecodeError:
        pass
    return redact(text, token)[:MAX_RESPONSE_CHARS]


def request_json(
    method: str,
    path: str,
    token: str,
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    body = None
    request_headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(
            "utf-8"
        )
        request_headers["Content-Type"] = "application/json"
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(
        api_base() + path.lstrip("/"), data=body, headers=request_headers, method=method
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(MAX_API_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raw_error = exc.read(64 * 1024)
        code, exit_code = classify_http_error(exc.code)
        hint = (
            "检查 Token、账号绑定和实名认证状态。"
            if code == "AUTH_FAILED"
            else "查看 details.response；不要盲目重复提交付费任务。"
        )
        raise SkillError(
            code,
            f"HTTP {exc.code}: {method} {path}",
            exit_code=exit_code,
            retryable=exc.code in TRANSIENT_STATUSES,
            hint=hint,
            details={
                "http_status": exc.code,
                "response": response_preview(raw_error, token),
            },
        ) from None
    except TIMEOUT_ERRORS:
        raise SkillError(
            "NETWORK_TIMEOUT",
            f"请求超时: {method} {path}",
            hint="提交请求可能已排队；先用任务历史核对，不要自动重新提交。",
            exit_code=5,
        ) from None
    except urllib.error.URLError as exc:
        timed_out = isinstance(exc.reason, TIMEOUT_ERRORS)
        raise SkillError(
            "NETWORK_TIMEOUT" if timed_out else "NETWORK_ERROR",
            f"网络错误: {method} {path}",
            hint="核对网络和任务状态；提交请求不要自动重试。",
            exit_code=5,
            retryable=not timed_out,
        ) from None
    except OSError:
        raise SkillError(
            "NETWORK_ERROR",
            f"网络错误: {method} {path}",
            hint="核对网络和任务状态；提交请求不要自动重试。",
            exit_code=5,
            retryable=True,
        ) from None
    if len(raw) > MAX_API_RESPONSE_BYTES:
        raise SkillError(
            "INVALID_RESPONSE",
            f"API 响应超过 {MAX_API_RESPONSE_BYTES} 字节上限: {method} {path}",
            exit_code=5,
        )
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise SkillError(
            "INVALID_RESPONSE",
            f"响应不是有效 JSON: {method} {path}",
            exit_code=5,
            details={"response": response_preview(raw, token)},
        ) from None
    if not isinstance(value, dict):
        raise SkillError("INVALID_RESPONSE", "响应 JSON 不是对象。", exit_code=5)
    return value


def submit_task(token: str, payload: dict[str, Any]) -> str:
    log("提交生成任务")
    result = request_json(
        "POST",
        "v1/images/generations",
        token,
        payload,
        headers={"X-ModelScope-Async-Mode": "true"},
    )
    task_id = result.get("task_id") or result.get("TaskId")
    if not task_id:
        raise SkillError("INVALID_RESPONSE", "提交响应缺少 task_id。", exit_code=5)
    task_id = str(task_id)
    # 提交成功后立刻把凭证写到 stderr：即使进程马上被杀，也能用 wait 续查。
    log(f"task_id={task_id}（可用 wait --task-id 续查）")
    return task_id


def task_status_of(data: dict[str, Any]) -> str:
    raw = data.get("task_status") or data.get("TaskStatus") or "UNKNOWN"
    return str(raw).strip().upper() or "UNKNOWN"


def await_image(token: str, task_id: str, interval: float, timeout: float) -> str:
    path = "v1/tasks/" + urllib.parse.quote(task_id, safe="")
    deadline = time.monotonic() + timeout
    last_status: str | None = None
    poll_failures = 0
    while True:
        try:
            data = request_json(
                "GET",
                path,
                token,
                headers={"X-ModelScope-Task-Type": "image_generation"},
            )
            poll_failures = 0
        except SkillError as exc:
            if not exc.retryable or poll_failures >= len(POLL_RETRY_DELAYS):
                exc.details = {**(exc.details or {}), "task_id": task_id}
                raise
            delay = POLL_RETRY_DELAYS[poll_failures]
            poll_failures += 1
            log(f"轮询暂时失败，{delay:g} 秒后重试")
            time.sleep(min(delay, max(0.0, deadline - time.monotonic())))
            continue
        status = task_status_of(data)
        if status != last_status:
            log(f"任务 {task_id}: {status}")
            last_status = status
        if status == "SUCCEED":
            images = data.get("output_images") or data.get("OutputImages")
            if (
                not isinstance(images, list)
                or len(images) != 1
                or not isinstance(images[0], str)
            ):
                raise SkillError(
                    "INVALID_RESPONSE",
                    "任务成功，但响应不是恰好一张图片。",
                    exit_code=5,
                    details={"task_id": task_id},
                )
            return images[0]
        if status in TERMINAL_FAILURE_STATUSES:
            detail = redact(json.dumps(data, ensure_ascii=False), token)[
                :MAX_RESPONSE_CHARS
            ]
            raise SkillError(
                "TASK_FAILED",
                f"模型任务未成功（{status}）。",
                exit_code=6,
                hint="向用户报告任务状态；不要悄悄重新生成或重复提交。",
                details={"task_id": task_id, "task_status": status, "response": detail},
            )
        now = time.monotonic()
        if now >= deadline:
            raise SkillError(
                "TASK_TIMEOUT",
                f"任务 {task_id} 在 {timeout:g} 秒内未完成。",
                exit_code=7,
                retryable=True,
                hint=f"用 `wait --task-id {task_id}` 继续等待，不要重新提交。",
                details={"task_id": task_id, "last_status": last_status},
            )
        time.sleep(min(interval, deadline - now))


# ---------------------------------------------------------------------------
# Reference images, download, and image saving
# ---------------------------------------------------------------------------


def sniff_image_type(raw: bytes) -> str | None:
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return None


def encode_reference(reference: str) -> str:
    path = Path(reference).expanduser()
    if not path.is_file():
        raise SkillError("REFERENCE_NOT_FOUND", f"参考图不存在: {path}", exit_code=2)
    size = path.stat().st_size
    if size == 0:
        raise SkillError("INVALID_REFERENCE", "参考图为空。", exit_code=2)
    if size > MAX_REFERENCE_BYTES:
        raise SkillError(
            "REFERENCE_TOO_LARGE",
            "参考图超过 5 MiB，请先缩小或转成压缩后的 JPEG。",
            exit_code=2,
        )
    raw = path.read_bytes()
    mime = sniff_image_type(raw)
    if mime is None:
        raise SkillError(
            "UNSUPPORTED_REFERENCE", "参考图不是 PNG、JPEG、WebP 或 GIF。", exit_code=2
        )
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


def fetch_image(url: str) -> bytes:
    if urllib.parse.urlparse(url).scheme not in ("http", "https"):
        raise SkillError("DOWNLOAD_FAILED", "图片地址不是 HTTP(S)。", exit_code=5)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            raw = response.read(MAX_IMAGE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise SkillError(
            "DOWNLOAD_FAILED",
            f"下载图片失败: HTTP {exc.code}",
            exit_code=5,
            retryable=exc.code in TRANSIENT_STATUSES,
        ) from None
    except (urllib.error.URLError, OSError):
        raise SkillError(
            "DOWNLOAD_FAILED", "下载图片时网络失败。", exit_code=5, retryable=True
        ) from None
    if not raw:
        raise SkillError(
            "DOWNLOAD_FAILED", "下载到的图片为空。", exit_code=5, retryable=True
        )
    if len(raw) > MAX_IMAGE_BYTES:
        raise SkillError(
            "DOWNLOAD_FAILED",
            f"下载的图片超过 {MAX_IMAGE_BYTES // (1024 * 1024)} MiB 上限，已拒绝保存。",
            exit_code=5,
            retryable=False,
            hint="用 wait --task-id 重新获取时仍会超限；请联系服务方或换更小尺寸。",
        )
    return raw


def download_image(url: str) -> bytes:
    for attempt in range(len(DOWNLOAD_RETRY_DELAYS) + 1):
        try:
            return fetch_image(url)
        except SkillError as exc:
            if not exc.retryable or attempt >= len(DOWNLOAD_RETRY_DELAYS):
                raise
            delay = DOWNLOAD_RETRY_DELAYS[attempt]
            log(f"下载暂时失败，{delay:g} 秒后重试")
            time.sleep(delay)
    raise AssertionError("unreachable")


_SOF_MARKERS = {
    0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF
}


def _jpeg_dimensions(raw: bytes) -> tuple[int | None, int | None]:
    """Read width/height from the first SOF segment (stdlib only)."""
    i, n = 2, len(raw)
    while i + 3 < n:
        if raw[i] != 0xFF:
            i += 1
            continue
        while i < n and raw[i] == 0xFF:
            i += 1
        if i >= n:
            break
        marker = raw[i]
        i += 1
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            continue
        if marker in (0xD9, 0xDA) or i + 2 > n:
            break
        seg_len = int.from_bytes(raw[i : i + 2], "big")
        if seg_len < 2 or i + seg_len > n:
            break
        if marker in _SOF_MARKERS and seg_len >= 7:
            height = int.from_bytes(raw[i + 3 : i + 5], "big")
            width = int.from_bytes(raw[i + 5 : i + 7], "big")
            if width > 0 and height > 0:
                return width, height
        i += seg_len
    return None, None


def _webp_dimensions(raw: bytes) -> tuple[int | None, int | None]:
    """Read canvas dimensions from VP8 / VP8L / VP8X chunks (stdlib only)."""
    if len(raw) < 25:
        return None, None
    fourcc, data = raw[12:16], raw[20:]
    if fourcc == b"VP8 " and len(data) >= 10 and data[3:6] == b"\x9d\x01\x2a":
        width = int.from_bytes(data[6:8], "little") & 0x3FFF
        height = int.from_bytes(data[8:10], "little") & 0x3FFF
        return (width or None), (height or None)
    if fourcc == b"VP8L" and len(data) >= 5 and data[0] == 0x2F:
        bits = int.from_bytes(data[1:5], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if fourcc == b"VP8X" and len(data) >= 10:
        width = int.from_bytes(data[4:7], "little") + 1
        height = int.from_bytes(data[7:10], "little") + 1
        return width, height
    return None, None


def image_info(raw: bytes) -> dict[str, Any]:
    if raw.startswith(b"\x89PNG\r\n\x1a\n") and len(raw) >= 24:
        return {
            "format": "png",
            "width": int.from_bytes(raw[16:20], "big"),
            "height": int.from_bytes(raw[20:24], "big"),
        }
    if raw.startswith(b"\xff\xd8\xff"):
        width, height = _jpeg_dimensions(raw)
        return {"format": "jpeg", "width": width, "height": height}
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        width, height = _webp_dimensions(raw)
        return {"format": "webp", "width": width, "height": height}
    if raw[:6] in (b"GIF87a", b"GIF89a") and len(raw) >= 10:
        return {
            "format": "gif",
            "width": int.from_bytes(raw[6:8], "little"),
            "height": int.from_bytes(raw[8:10], "little"),
        }
    return {"format": "unknown", "width": None, "height": None}


def check_output_path(path: Path, overwrite: bool) -> None:
    if not path.exists():
        return
    if path.is_dir():
        raise SkillError("INVALID_ARGUMENT", f"输出路径是目录: {path}", exit_code=2)
    if not overwrite:
        raise SkillError(
            "OUTPUT_EXISTS",
            f"输出文件已存在: {path}",
            exit_code=2,
            hint="换一个 --out，或确认覆盖后加 --overwrite。",
        )


_FORMAT_SUFFIXES = {
    "png": {".png"},
    "jpeg": {".jpg", ".jpeg"},
    "webp": {".webp"},
    "gif": {".gif"},
}


def save_image(raw: bytes, path: Path, overwrite: bool) -> dict[str, Any]:
    info = image_info(raw)
    if info["format"] == "unknown":
        raise SkillError(
            "INVALID_RESPONSE",
            "下载内容不是可识别的图片（PNG / JPEG / WebP / GIF），已拒绝保存。",
            exit_code=5,
            hint="任务可能已完成并计费；先检查服务方状态或 CDN 返回，不要盲目重新生成。",
        )
    suffix = path.suffix.lower()
    known_suffixes = set().union(*_FORMAT_SUFFIXES.values())
    mismatch = suffix in known_suffixes and suffix not in _FORMAT_SUFFIXES.get(info["format"], set())
    if mismatch:
        log(f"警告: 返回格式为 {info['format']}，与 --out 后缀 {suffix} 不一致；文件按实际字节内容保存。")
    check_output_path(path, overwrite)
    temporary = ""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".ms-image-", dir=str(path.parent))
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        check_output_path(path, overwrite)
        os.replace(temporary, path)
        temporary = ""
    except SkillError:
        raise
    except OSError as exc:
        raise SkillError(
            "OUTPUT_WRITE_FAILED",
            f"无法写入图片: {path}",
            exit_code=5,
            details={"reason": type(exc).__name__},
        ) from None
    finally:
        if temporary:
            with contextlib.suppress(OSError):
                os.unlink(temporary)
    return {
        "path": str(path.resolve()),
        **info,
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        **({"extension_mismatch": True} if mismatch else {}),
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def add_request_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--prompt", help="生成或编辑指令（与 --prompt-file 二选一）")
    parser.add_argument(
        "--prompt-file",
        metavar="PATH",
        help="从 UTF-8 文本文件读取提示词（适合长提示；与 --prompt 二选一）",
    )
    parser.add_argument(
        "--size", help="输出尺寸 WIDTHxHEIGHT，64–2048；省略为服务默认竖图"
    )
    parser.add_argument("--seed", type=int, help=f"随机种子，0–{SEED_MAX}")
    parser.add_argument("--out", help="输出文件；除 --no-wait 外必填")
    parser.add_argument(
        "--interval", type=float, default=DEFAULT_INTERVAL, help=argparse.SUPPRESS
    )
    parser.add_argument(
        "--timeout", type=float, default=DEFAULT_TIMEOUT, help="等待秒数，默认 600"
    )
    parser.add_argument("--no-wait", action="store_true", help="只提交并返回 task_id")
    parser.add_argument("--overwrite", action="store_true", help="允许覆盖已有输出文件")


def build_parser() -> argparse.ArgumentParser:
    parser = JsonArgumentParser(
        prog="ms_image.py", description="ModelScope MiniMax-H3-Image 图片生成与编辑"
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {SKILL_VERSION}"
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    auth = commands.add_parser("auth", help="查看、保存或删除 ModelScope Token")
    actions = auth.add_subparsers(dest="auth_command", required=True, metavar="ACTION")
    status_action = actions.add_parser("status", help="查看 Token 是否已配置（不显示 Token）")
    status_action.add_argument(
        "--check", action="store_true", help="未配置时以退出码 3 失败（供脚本/CI 前置检查）"
    )
    actions.add_parser("set", help="隐藏输入并保存到 Skill 目录内的 .env")
    actions.add_parser("clear", help="删除已保存的凭据（不改环境变量）")

    generate = commands.add_parser("generate", help="文生图")
    add_request_options(generate)

    edit = commands.add_parser("edit", help="用一张本地参考图编辑")
    add_request_options(edit)
    edit.add_argument(
        "--reference",
        action="append",
        required=True,
        metavar="PATH",
        help="本地参考图，只支持一张",
    )

    wait = commands.add_parser("wait", help="续查 task_id 并保存结果，不重新提交")
    wait.add_argument("--task-id", required=True)
    wait.add_argument("--out", required=True)
    wait.add_argument(
        "--interval", type=float, default=DEFAULT_INTERVAL, help=argparse.SUPPRESS
    )
    wait.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    wait.add_argument("--overwrite", action="store_true")

    return parser


def build_payload(args: argparse.Namespace, operation: str) -> dict[str, Any]:
    prompt = getattr(args, "prompt", None)
    prompt_file = getattr(args, "prompt_file", None)
    if prompt is not None and prompt_file is not None:
        raise SkillError(
            "INVALID_ARGUMENT", "--prompt 与 --prompt-file 只能用一个。", exit_code=2
        )
    if prompt_file is not None:
        try:
            prompt = Path(prompt_file).expanduser().read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise SkillError(
                "INVALID_ARGUMENT",
                f"无法读取 --prompt-file: {prompt_file} ({type(exc).__name__})",
                exit_code=2,
                hint="确认文件存在且是 UTF-8 文本。",
            ) from None
        if prompt.startswith("\ufeff"):
            prompt = prompt[1:]
    if prompt is None:
        raise SkillError(
            "INVALID_ARGUMENT", "必须提供 --prompt 或 --prompt-file。", exit_code=2
        )
    if not prompt.strip():
        raise SkillError("INVALID_ARGUMENT", "提示词不能为空。", exit_code=2)
    payload: dict[str, Any] = {"model": MODEL_ID, "prompt": prompt}
    if args.size is not None:
        match = re.fullmatch(r"([1-9][0-9]{0,5})x([1-9][0-9]{0,5})", args.size)
        if not match:
            raise SkillError(
                "INVALID_ARGUMENT",
                "--size 格式应为 WIDTHxHEIGHT，例如 1024x1024。",
                exit_code=2,
            )
        width, height = int(match.group(1)), int(match.group(2))
        if not (SIZE_MIN <= width <= SIZE_MAX and SIZE_MIN <= height <= SIZE_MAX):
            raise SkillError(
                "INVALID_ARGUMENT",
                f"--size 每边须在 {SIZE_MIN}–{SIZE_MAX} 之间。",
                exit_code=2,
            )
        payload["size"] = args.size
    if args.seed is not None:
        if not 0 <= args.seed <= SEED_MAX:
            raise SkillError(
                "INVALID_ARGUMENT", f"--seed 须在 0–{SEED_MAX} 之间。", exit_code=2
            )
        payload["seed"] = args.seed
    if operation == "edit":
        if len(args.reference) != 1:
            raise SkillError(
                "INVALID_ARGUMENT", "edit 只支持一张 --reference。", exit_code=2
            )
        reference = Path(args.reference[0]).expanduser()
        payload["image_url"] = [encode_reference(args.reference[0])]
        if args.size is None:
            # Real API testing showed omitted size falls back to 760x1280 even when the
            # reference is square. Default edit to the reference canvas when it fits.
            ref_info = image_info(reference.read_bytes())
            width, height = ref_info.get("width"), ref_info.get("height")
            if (
                isinstance(width, int)
                and isinstance(height, int)
                and SIZE_MIN <= width <= SIZE_MAX
                and SIZE_MIN <= height <= SIZE_MAX
            ):
                payload["size"] = f"{width}x{height}"
                log(f"未指定 --size，使用参考图尺寸 {width}x{height}（{ref_info['format']}）")
            else:
                log("未指定 --size，且参考图尺寸未知或超出 64–2048；将使用服务默认尺寸。")
    return payload


def check_wait_options(interval: float, timeout: float) -> None:
    if not math.isfinite(interval) or interval < MIN_INTERVAL:
        raise SkillError(
            "INVALID_ARGUMENT",
            f"--interval 须是不小于 {MIN_INTERVAL:g} 秒的有限数。",
            exit_code=2,
        )
    if not math.isfinite(timeout) or timeout <= 0:
        raise SkillError(
            "INVALID_ARGUMENT", "--timeout 须为正数且有限。", exit_code=2
        )


def output_path(value: str) -> Path:
    return Path(value).expanduser()


def handle_request(args: argparse.Namespace, operation: str) -> int:
    started = time.monotonic()
    check_wait_options(args.interval, args.timeout)
    destination = output_path(args.out) if args.out else None
    if not args.no_wait and destination is None:
        raise SkillError(
            "INVALID_ARGUMENT",
            "请用 --out 指定输出文件；--no-wait 提交时可省略。",
            exit_code=2,
        )
    if destination is not None:
        check_output_path(destination, args.overwrite)
    payload = build_payload(args, operation)
    api_base()  # fail fast on unsafe/invalid configuration before asking for a Token
    prompt_sha256 = hashlib.sha256(payload["prompt"].encode("utf-8")).hexdigest()
    token = acquire_token()
    task_id = submit_task(token, payload)
    if args.no_wait:
        output_json(
            {
                "ok": True,
                "operation": operation,
                "task_id": task_id,
                "status": "SUBMITTED",
                "model": MODEL_ID,
                "prompt_sha256": prompt_sha256,
            }
        )
        return 0
    assert destination is not None
    url = await_image(token, task_id, args.interval, args.timeout)
    raw_image = download_image(url)
    image = save_image(raw_image, destination, args.overwrite)
    output_json(
        {
            "ok": True,
            "operation": operation,
            "task_id": task_id,
            "status": "SUCCEED",
            "model": MODEL_ID,
            "prompt_sha256": prompt_sha256,
            "image": image,
            "elapsed_seconds": round(time.monotonic() - started, 3),
        }
    )
    return 0


def handle_wait(args: argparse.Namespace) -> int:
    started = time.monotonic()
    check_wait_options(args.interval, args.timeout)
    destination = output_path(args.out)
    check_output_path(destination, args.overwrite)
    api_base()
    token = acquire_token()
    url = await_image(token, args.task_id, args.interval, args.timeout)
    raw_image = download_image(url)
    image = save_image(raw_image, destination, args.overwrite)
    output_json(
        {
            "ok": True,
            "operation": "wait",
            "task_id": args.task_id,
            "status": "SUCCEED",
            "model": MODEL_ID,
            "image": image,
            "elapsed_seconds": round(time.monotonic() - started, 3),
        }
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    arguments = sys.argv[1:] if argv is None else argv
    if arguments and arguments[0] == "_login":
        login_parser = argparse.ArgumentParser(add_help=False)
        login_parser.add_argument("--status-file")
        login_parser.add_argument("--pause-on-error", action="store_true")
        return handle_terminal_login(login_parser.parse_args(arguments[1:]))
    try:
        args = build_parser().parse_args(arguments)
        if args.command == "auth":
            return handle_auth(args)
        if args.command == "generate":
            return handle_request(args, "generate")
        if args.command == "edit":
            return handle_request(args, "edit")
        if args.command == "wait":
            return handle_wait(args)
        raise SkillError("INVALID_ARGUMENT", f"未知命令: {args.command}", exit_code=2)
    except SkillError as exc:
        output_json(exc.to_dict())
        return exc.exit_code
    except KeyboardInterrupt:
        output_json(
            {
                "ok": False,
                "error": {
                    "code": "INTERRUPTED",
                    "message": (
                        "调用被中断；若已提交，先核对任务状态，不要立即重复提交。"
                    ),
                    "retryable": False,
                },
            }
        )
        return 130
    except Exception as exc:  # noqa: BLE001 - stdout contract: always one JSON object
        if _env_enabled("MODELSCOPE_IMAGE_DEBUG"):
            print(redact_known_secrets(traceback.format_exc()), file=sys.stderr, end="")
        message = redact_known_secrets(f"{type(exc).__name__}: {exc}")[:600]
        output_json(
            {
                "ok": False,
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": message,
                    "retryable": False,
                    "hint": "这是未预期的内部错误。保留错误信息反馈；若已提交任务，先核对任务状态，不要立即重新提交。",
                },
            }
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
