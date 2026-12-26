"""Offline tests for modelscope-h3-image (no network, no paid ModelScope calls).

A loopback mock API exercises the real CLI as a subprocess; pure helper tests
import the module directly.
"""

from __future__ import annotations

import atexit
import base64
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/ms_image.py"
TOKEN_ENV = ("MODELSCOPE_API_TOKEN", "MODELSCOPE_API_KEY", "MODELSCOPE_TOKEN")

# Subprocess tests run a copy of the script in a throwaway skill root. That keeps them
# hermetic even when the developer's real <skill>/.env exists for live testing.
_TEST_SKILL = Path(tempfile.mkdtemp(prefix="ms-image-test-skill-"))
(_TEST_SKILL / "scripts").mkdir(parents=True)
RUN_SCRIPT = _TEST_SKILL / "scripts/ms_image.py"
shutil.copy2(SCRIPT, RUN_SCRIPT)
atexit.register(shutil.rmtree, _TEST_SKILL, True)

# Tiny real images generated with Pillow: 3x2 pixels, same dimensions in 4 formats.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAMAAAACCAIAAAASFvFNAAAAFElEQVR4nGM8kWLEAAZMEIqBgQEAGW4BYlSYGYAAAAAASUVORK5CYII="
)
GIF = base64.b64decode("R0lGODdhAwACAIEAAMhkMgAAAAAAAAAAACwAAAAAAwACAAAIBgABCBwYEAA7")
WEBP = base64.b64decode(
    "UklGRjoAAABXRUJQVlA4IC4AAADwAQCdASoDAAIAAUAmJaACdLoB+AAEyAAA/q4X/zYEDND6YP/SbPE2eJs+OYAA"
)
JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAACAAMDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwCOiiivmj7A/9k="
)

spec = importlib.util.spec_from_file_location("ms_image_under_test", SCRIPT)
assert spec and spec.loader
ms = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ms)


class MockAPI:
    """Loopback ModelScope-like server recording every request."""

    def __init__(self, scenario: str = "success"):
        self.scenario = scenario
        self.requests: list[dict] = []
        self.polls = 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # keep test output quiet
                pass

            def _send(self, status: int, body: bytes, ctype: str = "application/json"):
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _json(self, status: int, obj: dict):
                self._send(status, json.dumps(obj).encode("utf-8"))

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n)
                try:
                    data = json.loads(raw.decode("utf-8"))
                except Exception:  # noqa: BLE001
                    data = None
                outer.requests.append({
                    "method": "POST", "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "json": data, "raw": raw,
                })
                if self.path != "/v1/images/generations":
                    self._json(404, {"error": "not found"})
                    return
                if outer.scenario == "unauthorized":
                    self._json(401, {"error": "invalid token"})
                    return
                if outer.scenario == "insufficient":
                    self._json(402, {"error": "no balance"})
                    return
                if outer.scenario == "alias":
                    self._json(200, {"TaskId": "task-alias"})
                else:
                    self._json(200, {"task_id": "task-1"})

            def do_GET(self):
                outer.requests.append({"method": "GET", "path": self.path})
                if self.path.startswith("/v1/tasks/"):
                    outer.polls += 1
                    task_id = self.path.rsplit("/", 1)[-1]
                    if outer.scenario in ("success", "html"):
                        if outer.polls == 1:
                            self._json(200, {"task_status": "RUNNING"})
                        else:
                            suffix = "bad.html" if outer.scenario == "html" else "img.png"
                            self._json(200, {"task_status": "SUCCEED",
                                             "output_images": [f"{outer.url}{suffix}"]})
                    elif outer.scenario == "alias":
                        if outer.polls == 1:
                            self._json(200, {"TaskStatus": "running"})
                        else:
                            self._json(200, {"TaskStatus": "succeed",
                                             "OutputImages": [f"{outer.url}img.png"]})
                    elif outer.scenario == "canceled":
                        self._json(200, {"task_status": "CANCELED"})
                    elif outer.scenario == "cancel_alias":
                        self._json(200, {"TaskStatus": "canceled"})
                    else:
                        self._json(200, {"task_status": "PENDING"})
                    return
                if self.path == "/img.png":
                    self._send(200, PNG, "image/png")
                    return
                if self.path == "/bad.html":
                    self._send(200, b"<html><body>gateway error</body></html>", "text/html")
                    return
                self._json(404, {"error": "not found"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def posts(self):
        return [r for r in self.requests if r["method"] == "POST"]


class CliFlowTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.api = MockAPI("success")
        self.addCleanup(self.api.close)

    def env(self, **extra):
        env = {k: v for k, v in os.environ.items()}
        for name in (*TOKEN_ENV, "MODELSCOPE_IMAGE_NO_PROMPT", "MODELSCOPE_IMAGE_DEBUG"):
            env.pop(name, None)
        env.update({"MODELSCOPE_API_TOKEN": "test-token", "MODELSCOPE_API_BASE": self.api.url,
                    "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost",
                    "PYTHONIOENCODING": "utf-8"})
        env.update({k: str(v) for k, v in extra.items()})
        return env

    def run_cli(self, *args, env=None, timeout=30):
        return subprocess.run([sys.executable, str(RUN_SCRIPT), *args], env=env or self.env(),
                              capture_output=True, text=True, encoding="utf-8", timeout=timeout)

    def json_of(self, r):
        try:
            return json.loads(r.stdout)
        except Exception:  # noqa: BLE001
            self.fail(f"stdout is not JSON: {r.stdout!r}\nstderr: {r.stderr!r}")

    def test_generate_success_contract(self):
        out = self.tmp / "cat.png"
        r = self.run_cli("generate", "--prompt", "a cat", "--size", "1024x1024",
                         "--seed", "42", "--out", str(out), "--interval", "0.2", "--timeout", "10")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        d = self.json_of(r)
        self.assertEqual(d["schema_version"], 1)
        self.assertTrue(d["ok"])
        self.assertEqual(d["operation"], "generate")
        self.assertEqual(d["status"], "SUCCEED")
        self.assertEqual(d["model"], "MiniMax/MiniMax-H3-Image")
        self.assertEqual(d["task_id"], "task-1")
        self.assertEqual(d["prompt_sha256"], hashlib.sha256(b"a cat").hexdigest())
        self.assertEqual(out.read_bytes(), PNG)
        im = d["image"]
        self.assertEqual((im["format"], im["width"], im["height"]), ("png", 3, 2))
        self.assertEqual(im["bytes"], len(PNG))
        self.assertEqual(im["sha256"], hashlib.sha256(PNG).hexdigest())
        self.assertEqual(im["path"], str(out.resolve()))
        self.assertNotIn("extension_mismatch", im)
        # exactly one submit; payload and headers are right
        posts = self.api.posts()
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["headers"].get("authorization"), "Bearer test-token")
        self.assertEqual(posts[0]["headers"].get("x-modelscope-async-mode"), "true")
        body = posts[0]["json"]
        self.assertEqual(body["model"], "MiniMax/MiniMax-H3-Image")
        self.assertEqual(body["prompt"], "a cat")
        self.assertEqual(body["size"], "1024x1024")
        self.assertEqual(body["seed"], 42)
        self.assertNotIn("image_url", body)

    def test_aliases_and_wait_resumes_without_resubmit(self):
        self.api.scenario = "alias"
        out = self.tmp / "alias.png"
        r = self.run_cli("generate", "--prompt", "x", "--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        d = self.json_of(r)
        self.assertEqual((d["task_id"], d["status"], d["operation"]), ("task-alias", "SUBMITTED", "generate"))
        self.assertEqual(len(self.api.posts()), 1)

        r2 = self.run_cli("wait", "--task-id", "task-alias", "--out", str(out),
                          "--interval", "0.2", "--timeout", "10")
        self.assertEqual(r2.returncode, 0, r2.stderr + r2.stdout)
        d2 = self.json_of(r2)
        self.assertEqual(d2["operation"], "wait")
        self.assertEqual(d2["task_id"], "task-alias")
        self.assertEqual(out.read_bytes(), PNG)
        self.assertEqual(len(self.api.posts()), 1)

    def test_canceled_task_fails_fast(self):
        self.api.scenario = "cancel_alias"
        out = self.tmp / "c.png"
        started = time.monotonic()
        r = self.run_cli("generate", "--prompt", "x", "--out", str(out),
                         "--interval", "0.2", "--timeout", "20")
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(r.returncode, 6, r.stderr + r.stdout)
        d = self.json_of(r)
        self.assertEqual(d["error"]["code"], "TASK_FAILED")
        self.assertEqual(d["error"]["details"]["task_status"], "CANCELED")
        self.assertEqual(d["error"]["details"]["task_id"], "task-1")
        self.assertFalse(out.exists())

    def test_html_download_is_rejected_not_saved(self):
        self.api.scenario = "html"
        out = self.tmp / "bad.png"
        r = self.run_cli("generate", "--prompt", "x", "--out", str(out),
                         "--interval", "0.2", "--timeout", "10")
        self.assertEqual(r.returncode, 5, r.stderr + r.stdout)
        d = self.json_of(r)
        self.assertEqual(d["error"]["code"], "INVALID_RESPONSE")
        self.assertFalse(out.exists())

    def test_401_maps_to_auth_failed(self):
        self.api.scenario = "unauthorized"
        r = self.run_cli("generate", "--prompt", "x", "--out", str(self.tmp / "a.png"))
        self.assertEqual(r.returncode, 3, r.stderr + r.stdout)
        self.assertEqual(self.json_of(r)["error"]["code"], "AUTH_FAILED")

    def test_output_exists_requires_overwrite(self):
        out = self.tmp / "exists.png"
        out.write_bytes(b"old")
        r = self.run_cli("generate", "--prompt", "x", "--out", str(out),
                         "--interval", "0.2", "--timeout", "10")
        self.assertEqual(r.returncode, 2, r.stderr + r.stdout)
        self.assertEqual(self.json_of(r)["error"]["code"], "OUTPUT_EXISTS")
        self.assertEqual(self.api.posts(), [])
        self.assertEqual(out.read_bytes(), b"old")

        r2 = self.run_cli("generate", "--prompt", "x", "--out", str(out), "--overwrite",
                          "--interval", "0.2", "--timeout", "10")
        self.assertEqual(r2.returncode, 0, r2.stderr + r2.stdout)
        self.assertEqual(out.read_bytes(), PNG)

    def test_timeout_then_wait_keeps_single_submit(self):
        self.api.scenario = "pending"
        out = self.tmp / "resume.png"
        r = self.run_cli("generate", "--prompt", "x", "--out", str(out),
                         "--interval", "0.2", "--timeout", "0.35")
        self.assertEqual(r.returncode, 7, r.stderr + r.stdout)
        d = self.json_of(r)
        self.assertEqual(d["error"]["code"], "TASK_TIMEOUT")
        self.assertEqual(d["error"]["details"]["task_id"], "task-1")
        self.assertEqual(len(self.api.posts()), 1)
        self.assertFalse(out.exists())

        self.api.scenario = "success"
        r2 = self.run_cli("wait", "--task-id", "task-1", "--out", str(out),
                          "--interval", "0.2", "--timeout", "10")
        self.assertEqual(r2.returncode, 0, r2.stderr + r2.stdout)
        self.assertEqual(out.read_bytes(), PNG)
        self.assertEqual(len(self.api.posts()), 1)  # wait never re-submits

    def test_prompt_file_and_prompt_mutex(self):
        pf = self.tmp / "prompt.txt"
        pf.write_text("\ufeff一只猫在窗边\n", encoding="utf-8")
        out = self.tmp / "pf.png"
        r = self.run_cli("generate", "--prompt-file", str(pf), "--out", str(out),
                         "--interval", "0.2", "--timeout", "10")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual(self.api.posts()[0]["json"]["prompt"], "一只猫在窗边\n")

        r2 = self.run_cli("generate", "--prompt", "x", "--prompt-file", str(pf),
                          "--out", str(self.tmp / "none.png"))
        self.assertEqual(r2.returncode, 2)
        self.assertEqual(self.json_of(r2)["error"]["code"], "INVALID_ARGUMENT")
        r3 = self.run_cli("generate", "--out", str(self.tmp / "none.png"))
        self.assertEqual(r3.returncode, 2)
        self.assertEqual(self.json_of(r3)["error"]["code"], "INVALID_ARGUMENT")

    def test_edit_defaults_to_reference_size_and_explicit_size_overrides(self):
        # Header dimensions are all the client needs; the mock server does not decode it.
        header = bytearray(PNG)
        header[16:20] = (128).to_bytes(4, "big")
        header[20:24] = (96).to_bytes(4, "big")
        ref = self.tmp / "ref.png"
        ref.write_bytes(bytes(header))
        out = self.tmp / "edited.png"
        common = ["edit", "--prompt", "Edit <Picture 1>. Keep everything else.",
                  "--reference", str(ref), "--interval", "0.2", "--timeout", "10"]
        r = self.run_cli(*common, "--out", str(out))
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        body = self.api.posts()[0]["json"]
        self.assertEqual(body["size"], "128x96")
        self.assertTrue(body["image_url"][0].startswith("data:image/png;base64,"))
        self.assertEqual(self.json_of(r)["operation"], "edit")

        out2 = self.tmp / "edited-512.png"
        r2 = self.run_cli(*common, "--size", "512x512", "--out", str(out2))
        self.assertEqual(r2.returncode, 0, r2.stderr + r2.stdout)
        self.assertEqual(self.api.posts()[1]["json"]["size"], "512x512")

    def test_bad_api_base_and_interval_are_json_errors_without_network(self):
        base = self.env(MODELSCOPE_API_BASE="http://example.com/")
        r = self.run_cli("generate", "--prompt", "x", "--out", str(self.tmp / "x.png"), env=base)
        self.assertEqual(r.returncode, 2, r.stderr + r.stdout)
        self.assertEqual(self.json_of(r)["error"]["code"], "INVALID_API_BASE")
        self.assertEqual(self.api.requests, [])

        r2 = self.run_cli("generate", "--prompt", "x", "--out", str(self.tmp / "x.png"),
                          "--interval", "0.001")
        self.assertEqual(r2.returncode, 2)
        self.assertEqual(self.json_of(r2)["error"]["code"], "INVALID_ARGUMENT")
        self.assertEqual(self.api.posts(), [])

    def test_no_prompt_env_fails_cleanly_without_window(self):
        env = self.env()
        env.pop("MODELSCOPE_API_TOKEN")
        env["MODELSCOPE_IMAGE_NO_PROMPT"] = "1"
        r = self.run_cli("generate", "--prompt", "x", "--out", str(self.tmp / "x.png"), env=env)
        self.assertEqual(r.returncode, 3, r.stderr + r.stdout)
        self.assertEqual(self.json_of(r)["error"]["code"], "AUTH_MISSING")


class UnitTests(unittest.TestCase):
    def test_image_dimensions_for_all_four_formats(self):
        for raw, fmt in ((PNG, "png"), (JPEG, "jpeg"), (WEBP, "webp"), (GIF, "gif")):
            info = ms.image_info(raw)
            self.assertEqual((info["format"], info["width"], info["height"]), (fmt, 3, 2), fmt)
        self.assertEqual(ms.image_info(b"<html>not an image</html>")["format"], "unknown")

    def test_task_status_aliases_normalized(self):
        self.assertEqual(ms.task_status_of({"task_status": "SUCCEED"}), "SUCCEED")
        self.assertEqual(ms.task_status_of({"TaskStatus": "succeed"}), "SUCCEED")
        self.assertEqual(ms.task_status_of({"TaskStatus": "canceled"}), "CANCELED")
        self.assertEqual(ms.task_status_of({}), "UNKNOWN")

    def test_http_status_classification(self):
        self.assertEqual(ms.classify_http_error(401), ("AUTH_FAILED", 3))
        self.assertEqual(ms.classify_http_error(402), ("INSUFFICIENT_BALANCE", 8))
        self.assertEqual(ms.classify_http_error(429), ("RATE_LIMITED", 8))
        self.assertEqual(ms.classify_http_error(400), ("REQUEST_REJECTED", 4))
        for code in (408, 425, 429, 500, 503):
            self.assertIn(code, ms.TRANSIENT_STATUSES)

    def test_token_storage_precedence_and_permissions(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(ms, "SKILL_ROOT", Path(td)):
            saved = {n: os.environ.get(n) for n in TOKEN_ENV}
            try:
                for n in TOKEN_ENV:
                    os.environ.pop(n, None)
                token = self._set_up_token_file(td)
                self.assertEqual(token, "abc123")
                ms.write_token_file("abc123")
                self.assertEqual(ms.read_local_token(), "abc123")
                self.assertEqual((Path(td) / ".env").read_text(encoding="utf-8"),
                                 "MODELSCOPE_API_TOKEN=abc123\n")
                if os.name != "nt":
                    self.assertEqual(Path(td, ".env").stat().st_mode & 0o777, 0o600)
                os.environ["MODELSCOPE_API_TOKEN"] = "from-env"
                self.assertEqual(ms.resolve_token(), "from-env")
                self.assertEqual(ms.token_info()["source"], "environment")
                del os.environ["MODELSCOPE_API_TOKEN"]
                self.assertEqual(ms.resolve_token(), "abc123")
                self.assertEqual(ms.token_info()["source"], "skill_env")
            finally:
                for n, v in saved.items():
                    if v is None:
                        os.environ.pop(n, None)
                    else:
                        os.environ[n] = v

    def _set_up_token_file(self, directory: str) -> str:
        path = Path(directory) / ".env"
        path.write_text('# comment\nexport MODELSCOPE_API_KEY="abc123"\n', encoding="utf-8")
        return ms.read_local_token() or ""

    def test_auth_status_check(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(ms, "SKILL_ROOT", Path(td)):
            saved = {n: os.environ.get(n) for n in TOKEN_ENV}
            try:
                for n in TOKEN_ENV:
                    os.environ.pop(n, None)
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = ms.main(["auth", "status", "--check"])
                self.assertEqual(code, 3)
                self.assertEqual(json.loads(buf.getvalue())["error"]["code"], "AUTH_MISSING")
                buf2 = io.StringIO()
                with contextlib.redirect_stdout(buf2):
                    code2 = ms.main(["auth", "status"])
                self.assertEqual(code2, 0)
                self.assertFalse(json.loads(buf2.getvalue())["configured"])
            finally:
                for n, v in saved.items():
                    if v is None:
                        os.environ.pop(n, None)
                    else:
                        os.environ[n] = v

    def test_unexpected_exception_still_returns_one_json(self):
        with tempfile.TemporaryDirectory() as td:
            args = ["generate", "--prompt", "x", "--out", str(Path(td) / "x.png")]
            env = {n: os.environ.get(n) for n in TOKEN_ENV}
            try:
                os.environ["MODELSCOPE_API_TOKEN"] = "test-token"
                os.environ["MODELSCOPE_API_BASE"] = ms.DEFAULT_API_BASE
                buf = io.StringIO()
                with mock.patch.object(ms, "submit_task", side_effect=RuntimeError("boom")), \
                        contextlib.redirect_stdout(buf):
                    code = ms.main(args)
                self.assertEqual(code, 1)
                d = json.loads(buf.getvalue())
                self.assertFalse(d["ok"])
                self.assertEqual(d["error"]["code"], "INTERNAL_ERROR")
                self.assertEqual(d["schema_version"], 1)
                self.assertIn("RuntimeError", d["error"]["message"])
                self.assertNotIn("Traceback", buf.getvalue())
            finally:
                for n, v in env.items():
                    if v is None:
                        os.environ.pop(n, None)
                    else:
                        os.environ[n] = v


if __name__ == "__main__":
    unittest.main()
