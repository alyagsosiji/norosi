import os
import pathlib
import shutil
import socket
import subprocess
import unittest
from unittest.mock import AsyncMock, patch

import core
import sns_embed_core


class _FakeContent:
    def __init__(self, payload: bytes):
        self._payload = payload

    async def iter_chunked(self, _size: int):
        if self._payload:
            yield self._payload


class _FakeResponse:
    def __init__(self, status: int, headers: dict[str, str], payload: bytes):
        self.status = status
        self.headers = headers
        self.content = _FakeContent(payload)

    async def __aenter__(self):
        return self

    async def __aexit__(self, _exc_type, _exc, _tb):
        return False


class _FakeSession:
    def __init__(self, response: _FakeResponse):
        self._response = response

    def get(self, _url: str, **_kwargs):
        return self._response


class NetworkAndDashboardSecurityTests(unittest.IsolatedAsyncioTestCase):
    def test_sns_is_safe_public_url_blocks_cgnat_ipv4_mapped_and_dual_stack_ipv6(self):
        for bad_url in (
            "http://100.64.0.1/a",
            "http://[::ffff:127.0.0.1]/",
            "http://[::ffff:100.64.0.1]/",
            "http://[::ffff:169.254.169.254]/",
            "http://metadata.google.internal/",
            "http://example.com:99999/",
        ):
            self.assertFalse(sns_embed_core._is_safe_public_url(bad_url), f"Expected blocked: {bad_url}")

        mixed_infos = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0)),
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", 0, 0, 0)),
        ]
        with patch.object(sns_embed_core.socket, "getaddrinfo", return_value=mixed_infos):
            self.assertFalse(sns_embed_core._is_safe_public_url("https://dualstack.example/post"))

        public_infos = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0)),
        ]
        with patch.object(sns_embed_core.socket, "getaddrinfo", return_value=public_infos):
            self.assertTrue(sns_embed_core._is_safe_public_url("https://public.example/post"))

    def test_sns_sanitize_discord_url_rejects_credentials_and_preserves_valid_urls(self):
        self.assertEqual(sns_embed_core._sanitize_discord_url("https://alice:secret@x.com/u/status/1"), "")
        self.assertEqual(sns_embed_core._sanitize_discord_url("https://tokenonly@x.com/u/status/1"), "")
        signed = "https://cdn.discordapp.com/attachments/1/2/pic.png?ex=abc&sig=a%2Fb%2Bc%3D"
        cleaned = sns_embed_core._sanitize_discord_url(signed)
        self.assertEqual(cleaned, signed)

    async def test_sns_media_download_rejects_html_as_video_and_falls_back(self):
        post = sns_embed_core.SnsPostData(
            platform="x",
            url="https://x.com/user/status/123",
            author_name="Tester",
            author_handle="user",
            video_url="https://video.twimg.com/ext_tw_video/123/pu/vid/demo.mp4",
        )
        html_session = _FakeSession(
            _FakeResponse(200, {"Content-Type": "text/html; charset=utf-8"}, b"<html>captcha</html>")
        )
        with (
            patch.object(sns_embed_core, "_is_safe_public_url_async", new_callable=AsyncMock, return_value=True),
            patch.object(sns_embed_core, "_get_http_session", new_callable=AsyncMock, return_value=html_session),
        ):
            raw = await sns_embed_core._safe_session_get_bytes(
                html_session,
                post.video_url,
                headers={"User-Agent": sns_embed_core.HTTP_UA},
                timeout_sec=5.0,
                max_bytes=1024,
                allowed_content_prefixes=("video/", "application/octet-stream", "binary/octet-stream"),
            )
            self.assertIsNone(raw)
            layout, files = await sns_embed_core.build_sns_components_v2_payload(
                post,
                top_text="https://x.com/user/status/123",
            )
            self.assertIsNone(layout)
            self.assertEqual(files, [])

        mp4_session = _FakeSession(
            _FakeResponse(200, {"Content-Type": "video/mp4"}, b"\x00\x00\x00\x18ftypmp42")
        )
        with (
            patch.object(sns_embed_core, "_is_safe_public_url_async", new_callable=AsyncMock, return_value=True),
            patch.object(sns_embed_core, "_get_http_session", new_callable=AsyncMock, return_value=mp4_session),
        ):
            layout_ok, files_ok = await sns_embed_core.build_sns_components_v2_payload(
                post,
                top_text="https://x.com/user/status/123",
            )
            self.assertIsNotNone(layout_ok)
            self.assertEqual(len(files_ok), 1)
            self.assertEqual(files_ok[0].filename, "sns_video.mp4")

    def test_requests_compat_blocks_non_http_schemes_and_is_safe_external_url_hardening(self):
        with patch.object(core.urllib.request, "urlopen") as mock_open:
            with self.assertRaises(ValueError):
                core._RequestsCompat.get("file:///etc/passwd")
            with self.assertRaises(ValueError):
                core._RequestsCompat.post("ftp://example.com/a", data={"k": "v"})
            with self.assertRaises(ValueError):
                core._RequestsCompat.put("data:text/plain,hi")
            mock_open.assert_not_called()

        for bad_url in (
            "http://svc.internal/",
            "http://box.local/",
            "http://[::ffff:127.0.0.1]/",
            "http://100.64.0.1/a",
        ):
            self.assertFalse(core.is_safe_external_url(bad_url), f"Expected blocked: {bad_url}")

    def test_bot_csp_allows_google_fonts_and_keeps_strict_directives(self):
        repo_root = pathlib.Path(__file__).resolve().parent.parent
        bot_src = (repo_root / "bot.py").read_text(encoding="utf-8")
        index_html = (repo_root / "web" / "index.html").read_text(encoding="utf-8")

        self.assertIn("https://fonts.googleapis.com", index_html)
        self.assertIn("https://fonts.gstatic.com", index_html)
        self.assertIn("style-src 'self' 'unsafe-inline' https://fonts.googleapis.com", bot_src)
        self.assertIn("font-src 'self' https://fonts.gstatic.com", bot_src)
        self.assertIn("script-src 'self'", bot_src)
        self.assertIn("connect-src 'self'", bot_src)
        self.assertIn("frame-ancestors 'self'", bot_src)

    def test_preview_server_security_loopback_auth_headers_and_nan_safety(self):
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node is not installed")
        repo_root = pathlib.Path(__file__).resolve().parent.parent

        syntax = subprocess.run(
            [node_bin, "-c", "preview_server.cjs"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(syntax.returncode, 0, syntax.stderr)

        js_check = r"""
const assert = require("assert");
const http = require("http");
const mod = require("./preview_server.cjs");

assert.strictEqual(mod.isLoopbackRequest({ headers: {}, socket: { remoteAddress: "127.0.0.1" } }), true);
assert.strictEqual(mod.isLoopbackRequest({ headers: {}, socket: { remoteAddress: "::1" } }), true);
assert.strictEqual(mod.isLoopbackRequest({ headers: {}, socket: { remoteAddress: "203.0.113.5" } }), false);
assert.strictEqual(
  mod.isLoopbackRequest({ headers: { "x-forwarded-for": "203.0.113.5" }, socket: { remoteAddress: "127.0.0.1" } }),
  false
);
assert.strictEqual(mod.toSafeNum("not-a-num"), 0);
assert.strictEqual(mod.toSafeNum(NaN), 0);
assert.strictEqual(mod.toSafeNum(42), 42);
assert.strictEqual(mod.SECURITY_HEADERS["X-Frame-Options"], "SAMEORIGIN");
assert.ok(mod.SECURITY_HEADERS["Content-Security-Policy"].includes("https://fonts.googleapis.com"));
assert.ok(mod.SECURITY_HEADERS["Content-Security-Policy"].includes("https://fonts.gstatic.com"));

function reqJson(port, path, headers = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request({ host: "127.0.0.1", port, path, method: "GET", headers }, (res) => {
      let body = "";
      res.on("data", (c) => (body += c));
      res.on("end", () => resolve({ status: res.statusCode, headers: res.headers, json: JSON.parse(body) }));
    });
    req.on("error", reject);
    req.end();
  });
}

(async () => {
  await new Promise((resolve) => mod.server.listen(0, "127.0.0.1", resolve));
  try {
    const port = mod.server.address().port;
    const localRes = await reqJson(port, "/api/owner/dashboard");
    assert.strictEqual(localRes.status, 200);
    assert.strictEqual(localRes.headers["x-frame-options"], "SAMEORIGIN");
    assert.strictEqual(localRes.json.auth_required, false);

    const extRes = await reqJson(port, "/api/owner/dashboard", { "X-Forwarded-For": "203.0.113.9" });
    assert.strictEqual(extRes.status, 403);
    assert.strictEqual(extRes.headers["x-frame-options"], "SAMEORIGIN");
    assert.strictEqual(extRes.json.auth_required, true);
  } finally {
    await new Promise((resolve) => mod.server.close(resolve));
  }
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
        run_env = {"PATH": os.environ.get("PATH", "")}
        res = subprocess.run(
            [node_bin, "-e", js_check],
            cwd=repo_root,
            env=run_env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)

        tok_res = subprocess.run(
            [
                node_bin,
                "-e",
                "const assert=require('assert');const m=require('./preview_server.cjs');assert.strictEqual(m.buildPreviewDashboardPayload().auth_required,true);",
            ],
            cwd=repo_root,
            env={**run_env, "OWNER_DASHBOARD_TOKEN": "test_tok_123"},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(tok_res.returncode, 0, tok_res.stderr + tok_res.stdout)


if __name__ == "__main__":
    unittest.main()
