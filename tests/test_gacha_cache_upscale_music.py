import ast
import asyncio
import io
import os
import shlex
import time
import types
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image

import core
import genshin_core
import hsr_core
from cogs import emoji_upscale, music as music_cog


def _make_valid_png_bytes(width: int = 128, height: int = 128, min_bytes: int = 600) -> bytes:
    """테스트용 유효 PNG 바이트를 생성합니다(최소 바이트 수 보장)."""
    im = Image.new("RGBA", (width, height), (64, 128, 220, 255))
    try:
        for y in range(0, height, 4):
            for x in range(0, width, 4):
                im.putpixel((x, y), ((x * 7) % 256, (y * 11) % 256, ((x + y) * 5) % 256, 255))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        data = buf.getvalue()
        if len(data) <= min_bytes:
            # PNG IDAT 이후가 아니라 큰 해상도로 재인코딩해 유효 PNG를 유지
            return _make_valid_png_bytes(width * 2, height * 2, min_bytes=min_bytes)
        return data
    finally:
        im.close()


class _FakeHttpResponse:
    def __init__(self, status: int, headers: dict[str, str] | None = None, body: bytes = b""):
        self.status = status
        self.headers = headers or {}
        self._body = body
        self.content_length = len(body)
        self.content = types.SimpleNamespace(iter_chunked=self._iter_chunked)

    async def _iter_chunked(self, size: int):
        for i in range(0, len(self._body), size):
            yield self._body[i : i + size]

    async def read(self) -> bytes:
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeClientSession:
    def __init__(self, handler):
        self.closed = False
        self._handler = handler
        self.calls: list[tuple[str, bool]] = []

    def get(self, url: str, allow_redirects: bool = True, timeout=None):
        self.calls.append((url, allow_redirects))
        return self._handler(url, allow_redirects, timeout)


class TestGachaCacheUpscaleMusic(unittest.TestCase):
    def test_genshin_load_db_sets_retry_backoff_with_stale_cache(self):
        with genshin_core._GENSHIN_DB_LOCK:
            orig_chars = genshin_core.GENSHIN_CHARS
            orig_weapons = genshin_core.GENSHIN_WEAPONS
            orig_artifacts = genshin_core.GENSHIN_ARTIFACTS
            orig_last = genshin_core._GENSHIN_LAST_FETCH
        try:
            stale_char = [{"item_key": "char:10000002", "id": "10000002", "name": "카미사토 아야카", "kind": "char", "rank": 5}]
            stale_wp = [{"item_key": "weapon:11509", "id": "11509", "name": "안개를 가르는 회광", "kind": "weapon", "rank": 5}]
            genshin_core._set_db_state(stale_char, stale_wp, [], 0.0)

            with patch.object(genshin_core.requests, "get", side_effect=ConnectionError("offline")) as mock_get:
                before = time.time()
                chars1, weapons1 = genshin_core.load_genshin_kr_db()
                after = time.time()
                first_call_count = mock_get.call_count
                self.assertGreaterEqual(first_call_count, 1)
                self.assertEqual(chars1, stale_char)
                self.assertEqual(weapons1, stale_wp)
                self.assertTrue(len(genshin_core.GENSHIN_ARTIFACTS) > 0)
                self.assertGreaterEqual(genshin_core._GENSHIN_LAST_FETCH, before - genshin_core.GENSHIN_CACHE_TTL + 295.0)
                self.assertLessEqual(genshin_core._GENSHIN_LAST_FETCH, after - genshin_core.GENSHIN_CACHE_TTL + 305.0)

                chars2, weapons2 = genshin_core.load_genshin_kr_db()
                self.assertEqual(mock_get.call_count, first_call_count)
                self.assertEqual(chars2, stale_char)
                self.assertEqual(weapons2, stale_wp)
        finally:
            genshin_core._set_db_state(orig_chars, orig_weapons, orig_artifacts, orig_last)

    def test_hsr_load_db_sets_retry_backoff_with_stale_cache(self):
        with hsr_core._HSR_DB_LOCK:
            orig_chars = hsr_core.HSR_CHARS
            orig_lcs = hsr_core.HSR_LIGHT_CONES
            orig_relics = hsr_core.HSR_RELICS
            orig_last = hsr_core._HSR_LAST_FETCH
        try:
            stale_char = [{"item_key": "char:1511", "id": "1511", "name": "테스트 캐릭터", "kind": "char", "rank": 5}]
            stale_lc = [{"item_key": "lc:23001", "id": "23001", "name": "테스트 광추", "kind": "lc", "rank": 5}]
            hsr_core._set_db_state(stale_char, stale_lc, 0.0, [])

            with patch.object(hsr_core.requests, "get", side_effect=ConnectionError("offline")) as mock_get:
                before = time.time()
                chars1, lcs1 = hsr_core.load_hsr_kr_db()
                after = time.time()
                first_call_count = mock_get.call_count
                self.assertGreaterEqual(first_call_count, 1)
                self.assertEqual(chars1, stale_char)
                self.assertEqual(lcs1, stale_lc)
                self.assertTrue(len(hsr_core.HSR_RELICS) > 0)
                self.assertGreaterEqual(hsr_core._HSR_LAST_FETCH, before - hsr_core.HSR_CACHE_TTL + 295.0)
                self.assertLessEqual(hsr_core._HSR_LAST_FETCH, after - hsr_core.HSR_CACHE_TTL + 305.0)

                chars2, lcs2 = hsr_core.load_hsr_kr_db()
                self.assertEqual(mock_get.call_count, first_call_count)
                self.assertEqual(chars2, stale_char)
                self.assertEqual(lcs2, stale_lc)
        finally:
            hsr_core._set_db_state(orig_chars, orig_lcs, orig_last, orig_relics)

    def test_gacha_image_response_mime_size_guard_and_cache(self):
        valid_png = _make_valid_png_bytes(128, 128, min_bytes=600)
        html_body = b"<html><body>cloudflare error page " + (b"x" * 1200) + b"</body></html>"

        gi_item = {"kind": "char", "id": "test_gi_mime_999", "icon": "UI_AvatarIcon_Ayaka"}
        hsr_item = {"kind": "char", "id": "test_hsr_mime_999", "icon": "1511"}

        html_resp = types.SimpleNamespace(
            status_code=200,
            content=html_body,
            headers={"Content-Type": "text/html; charset=utf-8"},
        )
        big_resp = types.SimpleNamespace(
            status_code=200,
            content=b"\x89PNG" + (b"0" * (12 * 1024 * 1024 + 1)),
            headers={"Content-Type": "image/png"},
        )
        good_resp = types.SimpleNamespace(
            status_code=200,
            content=valid_png,
            headers={"Content-Type": "image/png"},
        )

        self.assertFalse(genshin_core._is_valid_image_response(html_resp, min_bytes=256))
        self.assertFalse(genshin_core._is_valid_image_response(big_resp, min_bytes=256))
        self.assertTrue(genshin_core._is_valid_image_response(good_resp, min_bytes=256))

        self.assertFalse(hsr_core._is_valid_image_response(html_resp, min_bytes=512))
        self.assertFalse(hsr_core._is_valid_image_response(big_resp, min_bytes=512))
        self.assertTrue(hsr_core._is_valid_image_response(good_resp, min_bytes=512))

        with genshin_core._GENSHIN_IMG_LOCK:
            orig_gi_img = dict(genshin_core._GENSHIN_IMG_CACHE)
            orig_gi_th = dict(genshin_core._GENSHIN_THUMB_CACHE)
            genshin_core._GENSHIN_IMG_CACHE.pop("gi:sp:char:test_gi_mime_999", None)
            genshin_core._GENSHIN_THUMB_CACHE.pop("gi_th:char:test_gi_mime_999", None)
        with hsr_core._HSR_IMG_LOCK:
            orig_hsr_img = dict(hsr_core._HSR_IMG_CACHE)
            orig_hsr_th = dict(hsr_core._HSR_THUMB_CACHE)
            hsr_core._HSR_IMG_CACHE.pop("sp:char:test_hsr_mime_999", None)
            hsr_core._HSR_THUMB_CACHE.pop("char:test_hsr_mime_999", None)

        try:
            sess_html = MagicMock()
            sess_html.get.return_value = html_resp
            with patch.object(core, "_get_http_session", return_value=sess_html):
                self.assertEqual(genshin_core.fetch_genshin_item_image_bytes(gi_item, splash=True), (None, None))
                self.assertIsNone(genshin_core.fetch_genshin_thumb_bytes(gi_item))
                self.assertEqual(hsr_core.fetch_hsr_item_image_bytes(hsr_item, splash=True), (None, "hsr.png"))
                self.assertIsNone(hsr_core.fetch_hsr_thumb_bytes(hsr_item))
                self.assertNotIn("gi:sp:char:test_gi_mime_999", genshin_core._GENSHIN_IMG_CACHE)
                self.assertNotIn("gi_th:char:test_gi_mime_999", genshin_core._GENSHIN_THUMB_CACHE)
                self.assertNotIn("sp:char:test_hsr_mime_999", hsr_core._HSR_IMG_CACHE)
                self.assertNotIn("char:test_hsr_mime_999", hsr_core._HSR_THUMB_CACHE)

            sess_good = MagicMock()
            sess_good.get.return_value = good_resp
            with patch.object(core, "_get_http_session", return_value=sess_good):
                gi_b, gi_fn = genshin_core.fetch_genshin_item_image_bytes(gi_item, splash=True)
                self.assertIsNotNone(gi_b)
                self.assertTrue(gi_fn.startswith("gi_char_test_gi_mime_999_sp."))
                self.assertEqual(genshin_core.fetch_genshin_thumb_bytes(gi_item), valid_png)
                hsr_b, hsr_fn = hsr_core.fetch_hsr_item_image_bytes(hsr_item, splash=True)
                self.assertIsNotNone(hsr_b)
                self.assertTrue(hsr_fn.startswith("hsr_char_test_hsr_mime_999."))
                self.assertEqual(hsr_core.fetch_hsr_thumb_bytes(hsr_item), valid_png)
                self.assertIn("gi:sp:char:test_gi_mime_999", genshin_core._GENSHIN_IMG_CACHE)
                self.assertIn("gi_th:char:test_gi_mime_999", genshin_core._GENSHIN_THUMB_CACHE)
                self.assertIn("sp:char:test_hsr_mime_999", hsr_core._HSR_IMG_CACHE)
                self.assertIn("char:test_hsr_mime_999", hsr_core._HSR_THUMB_CACHE)
        finally:
            with genshin_core._GENSHIN_IMG_LOCK:
                genshin_core._GENSHIN_IMG_CACHE.clear()
                genshin_core._GENSHIN_IMG_CACHE.update(orig_gi_img)
                genshin_core._GENSHIN_THUMB_CACHE.clear()
                genshin_core._GENSHIN_THUMB_CACHE.update(orig_gi_th)
            with hsr_core._HSR_IMG_LOCK:
                hsr_core._HSR_IMG_CACHE.clear()
                hsr_core._HSR_IMG_CACHE.update(orig_hsr_img)
                hsr_core._HSR_THUMB_CACHE.clear()
                hsr_core._HSR_THUMB_CACHE.update(orig_hsr_th)

    def test_genshin_compress_splash_closes_converted_image(self):
        valid_png = _make_valid_png_bytes(64, 64, min_bytes=100)
        closed_flags: list[bool] = []
        orig_convert = Image.Image.convert

        def _tracked_convert(self_im, mode=None, *args, **kwargs):
            converted = orig_convert(self_im, mode, *args, **kwargs)
            orig_close = converted.close

            def _wrapped_close():
                closed_flags.append(True)
                return orig_close()

            converted.close = _wrapped_close
            return converted

        with patch.object(Image.Image, "convert", new=_tracked_convert):
            out_bytes, out_name = genshin_core._compress_splash_if_needed(valid_png, "splash_test", is_splash=True)
        self.assertTrue(out_bytes)
        self.assertTrue(out_name.startswith("splash_test."))
        self.assertTrue(closed_flags, "converted RGBA Image.close() should be called")

    def test_emoji_upscale_ssrf_and_redirect_guards(self):
        valid_png = _make_valid_png_bytes(64, 64, min_bytes=100)
        safe_hosts = {"images.weserv.nl", "cdn.discordapp.com"}

        def _mock_safe(url: str) -> bool:
            return any(url.startswith(f"https://{h}/") for h in safe_hosts)

        def _run_case():
            test_cdn_url = "https://cdn.discordapp.com/avatars/999999/test_ssrf_redir.png"
            emoji_upscale._VERIFIED_WEBHOOK_AVATAR_URLS.pop(test_cdn_url, None)

            # 1) Unsafe initial URL blocked before any HTTP call
            sess_none = _FakeClientSession(lambda url, ar, to: _FakeHttpResponse(200, {"Content-Type": "image/png"}))
            self.assertFalse(asyncio.run(emoji_upscale._check_external_image_url_ok("https://127.0.0.1/a.png", session=sess_none)))
            self.assertEqual(sess_none.calls, [])

            # 2) Unsafe redirect hop (302 -> metadata IP) blocked with allow_redirects=False
            def _bad_redir(url, ar, to):
                if url == "https://images.weserv.nl/a.png":
                    return _FakeHttpResponse(302, {"Location": "http://169.254.169.254/latest/meta-data/"})
                return _FakeHttpResponse(200, {"Content-Type": "image/png"})

            sess_bad = _FakeClientSession(_bad_redir)
            self.assertFalse(asyncio.run(emoji_upscale._check_external_image_url_ok("https://images.weserv.nl/a.png", session=sess_bad)))
            self.assertEqual(sess_bad.calls, [("https://images.weserv.nl/a.png", False)])

            # 3) Safe 1-hop redirect allowed
            def _good_redir(url, ar, to):
                if url == "https://images.weserv.nl/ok.png":
                    return _FakeHttpResponse(302, {"Location": "https://cdn.discordapp.com/avatars/1/a.png"})
                return _FakeHttpResponse(200, {"Content-Type": "image/png"})

            sess_good = _FakeClientSession(_good_redir)
            self.assertTrue(asyncio.run(emoji_upscale._check_external_image_url_ok("https://images.weserv.nl/ok.png", session=sess_good)))
            self.assertEqual(
                sess_good.calls,
                [
                    ("https://images.weserv.nl/ok.png", False),
                    ("https://cdn.discordapp.com/avatars/1/a.png", False),
                ],
            )

            # 4) Redirect loop exceeding max_redirects=3 rejected
            def _loop_redir(url, ar, to):
                return _FakeHttpResponse(302, {"Location": "https://images.weserv.nl/loop.png"})

            sess_loop = _FakeClientSession(_loop_redir)
            self.assertFalse(asyncio.run(emoji_upscale._check_external_image_url_ok("https://images.weserv.nl/loop.png", session=sess_loop)))
            self.assertEqual(len(sess_loop.calls), 4)

            # 5) _check_webhook_avatar_cdn_ok returns False (not True!) on unsafe redirect
            def _cdn_bad_redir(url, ar, to):
                return _FakeHttpResponse(302, {"Location": "http://127.0.0.1/secret"})

            sess_cdn = _FakeClientSession(_cdn_bad_redir)
            self.assertFalse(asyncio.run(emoji_upscale._check_webhook_avatar_cdn_ok(test_cdn_url, session=sess_cdn)))
            self.assertEqual(sess_cdn.calls, [(f"{test_cdn_url}?size=64", False)])
            self.assertNotIn(test_cdn_url, emoji_upscale._VERIFIED_WEBHOOK_AVATAR_URLS)

            # 6) _download_avatar_png_bytes skips unsafe redirect / HTML 200 and succeeds on fallback safe PNG URL
            fake_author = types.SimpleNamespace(
                guild_avatar=types.SimpleNamespace(url="https://cdn.discordapp.com/avatars/111/bad.png"),
                avatar=types.SimpleNamespace(url="https://cdn.discordapp.com/avatars/111/good.png"),
                display_avatar=None,
            )

            def _dl_handler(url, ar, to):
                if "bad.png?size=256" in url:
                    return _FakeHttpResponse(302, {"Location": "http://127.0.0.1/evil.png"})
                if "wsrv.nl" in url:
                    return _FakeHttpResponse(200, {"Content-Type": "text/html"}, b"<html>error</html>")
                if "good.png?size=256" in url:
                    return _FakeHttpResponse(200, {"Content-Type": "image/png"}, valid_png)
                return _FakeHttpResponse(404, {})

            sess_dl = _FakeClientSession(_dl_handler)
            with patch.object(emoji_upscale, "_build_wsrv_avatar_url", return_value="https://images.weserv.nl/fallback.png"):
                out_png = asyncio.run(emoji_upscale._download_avatar_png_bytes(fake_author, session=sess_dl))
            self.assertIsNotNone(out_png)
            self.assertTrue(out_png.startswith(b"\x89PNG"))
            self.assertTrue(all(ar is False for _, ar in sess_dl.calls))

        with patch.object(core, "is_safe_external_url", side_effect=_mock_safe):
            _run_case()

    def test_music_ffmpeg_user_agent_quoting_and_async_dns_offload(self):
        adversarial_cases = [
            ('Mozilla/5.0 "quote\\', 'Mozilla/5.0 "quote\\'),
            ("Mozilla/5.0' -i /etc/passwd --foo", "Mozilla/5.0' -i /etc/passwd --foo"),
            ("Agent\r\nX-Injected: 1\x00Tail", "AgentX-Injected: 1Tail"),
        ]
        for raw_ua, expected_ua in adversarial_cases:
            before_opts, _ = music_cog._build_ffmpeg_audio_options(
                speed=1.0,
                audio_filter="off",
                seek_sec=10,
                user_agent=raw_ua,
            )
            tokens = shlex.split(before_opts)
            self.assertEqual(tokens.count("-user_agent"), 1)
            ua_idx = tokens.index("-user_agent")
            self.assertEqual(tokens[ua_idx + 1], expected_ua)
            self.assertNotIn("-i", tokens)
            self.assertNotIn("/etc/passwd", tokens)
            self.assertNotIn("--foo", tokens)

        music_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "cogs", "music.py")
        with open(music_path, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=music_path)

        found_stream_to_thread = False
        found_playlist_to_thread = False
        for node in ast.walk(tree):
            if isinstance(node, ast.AsyncFunctionDef):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call):
                        # Must not call core.is_safe_external_url(...) or _is_allowed_music_playlist_url(...) directly
                        if (
                            isinstance(sub.func, ast.Attribute)
                            and isinstance(sub.func.value, ast.Name)
                            and sub.func.value.id == "core"
                            and sub.func.attr == "is_safe_external_url"
                        ):
                            self.fail(f"sync core.is_safe_external_url call inside async def {node.name} at line {sub.lineno}")
                        if isinstance(sub.func, ast.Name) and sub.func.id == "_is_allowed_music_playlist_url":
                            self.fail(f"sync _is_allowed_music_playlist_url call inside async def {node.name} at line {sub.lineno}")
                        if (
                            isinstance(sub.func, ast.Attribute)
                            and isinstance(sub.func.value, ast.Name)
                            and sub.func.value.id == "asyncio"
                            and sub.func.attr == "to_thread"
                            and sub.args
                        ):
                            arg0 = sub.args[0]
                            if (
                                isinstance(arg0, ast.Attribute)
                                and isinstance(arg0.value, ast.Name)
                                and arg0.value.id == "core"
                                and arg0.attr == "is_safe_external_url"
                            ):
                                found_stream_to_thread = True
                            elif isinstance(arg0, ast.Name) and arg0.id == "_is_allowed_music_playlist_url":
                                found_playlist_to_thread = True
        self.assertTrue(found_stream_to_thread)
        self.assertTrue(found_playlist_to_thread)


if __name__ == "__main__":
    unittest.main()
