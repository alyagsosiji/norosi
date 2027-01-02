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

    def test_music_ffmpeg_headers_proxy_hls_and_error_summary(self):
        # Allowlisted headers sanitized, non-allowlisted ignored, http_proxy allowed, socks5 ignored
        before_http, _ = music_cog._build_ffmpeg_audio_options(
            speed=1.0,
            audio_filter="off",
            seek_sec=0,
            user_agent="Mozilla/5.0",
            http_headers={
                "Referer": "https://www.youtube.com/\r\nX-Evil: 1",
                "Origin": "https://www.youtube.com",
                "Host": "evil.example.com",
                "X-Custom": "should-be-dropped",
            },
            http_proxy="http://127.0.0.1:8080\r\n--bad",
            protocol="https",
        )
        toks_http = shlex.split(before_http)
        self.assertIn("-reconnect_streamed", toks_http)
        self.assertIn("-reconnect_on_network_error", toks_http)
        self.assertIn("-headers", toks_http)
        hdr_blob = toks_http[toks_http.index("-headers") + 1]
        self.assertIn("Referer: https://www.youtube.com/X-Evil: 1\r\n", hdr_blob)
        self.assertIn("Origin: https://www.youtube.com\r\n", hdr_blob)
        self.assertNotIn("Host:", hdr_blob)
        self.assertNotIn("X-Custom:", hdr_blob)
        self.assertIn("-http_proxy", toks_http)
        self.assertEqual(toks_http[toks_http.index("-http_proxy") + 1], "http://127.0.0.1:8080--bad")

        before_hls, _ = music_cog._build_ffmpeg_audio_options(
            http_proxy="socks5://127.0.0.1:1080",
            protocol="m3u8_native",
        )
        toks_hls = shlex.split(before_hls)
        self.assertNotIn("-reconnect_streamed", toks_hls)
        self.assertIn("-reconnect_on_network_error", toks_hls)
        self.assertNotIn("-http_proxy", toks_hls)

        # Error classification & secret/URL redaction
        recov_403, msg_403, blk_403 = music_cog._summarize_ffmpeg_playback_error(
            RuntimeError("FFmpeg exited with code 8. Stderr: <no stderr>"),
            "[http @ 0x1] HTTP error 403 Forbidden for https://rr1.googlevideo.com/videoplayback?sig=secret_token_abc",
        )
        self.assertTrue(recov_403)
        self.assertTrue(blk_403)
        self.assertIn("403", msg_403)
        self.assertNotIn("googlevideo.com", msg_403)

        recov_8, msg_8, blk_8 = music_cog._summarize_ffmpeg_playback_error(
            RuntimeError("FFmpeg exited with code 8. Stderr: <no stderr>"),
            "",
        )
        self.assertTrue(recov_8)
        self.assertTrue(blk_8)
        self.assertIn("code 8", msg_8)

        recov_183, msg_183, blk_183 = music_cog._summarize_ffmpeg_playback_error(
            RuntimeError("FFmpeg exited with code 183."),
            "Failed to open segment 0 of playlist 0",
        )
        self.assertTrue(recov_183)
        self.assertFalse(blk_183)
        self.assertIn("183", msg_183)

        # Secret redaction check
        with patch.dict(os.environ, {"YTDLP_PO_TOKEN": "po_super_secret_token_999"}, clear=False):
            _, msg_sec, _ = music_cog._summarize_ffmpeg_playback_error(
                RuntimeError("boom po_super_secret_token_999 https://secret.example.com/a?b=1"),
                "",
            )
            self.assertNotIn("po_super_secret_token_999", msg_sec)
            self.assertNotIn("secret.example.com", msg_sec)

    def test_music_player_self_healing_recovery_and_circuit_breaker(self):
        import time as _time

        async def _run():
            fake_vc = MagicMock()
            fake_vc.is_connected.return_value = True
            fake_vc.channel = MagicMock(members=[types.SimpleNamespace(bot=False)])
            fake_guild = MagicMock(id=999, voice_client=fake_vc)
            fake_bot = MagicMock()
            player = music_cog.GuildVoicePlaylistPlayer(fake_bot, fake_guild)
            player.text_channel = MagicMock()
            player.tracks = [
                {"title": "곡1", "artist": "가수1", "platform": "YouTube", "url": "https://www.youtube.com/watch?v=11111111111"},
                {"title": "곡2", "artist": "가수2", "platform": "YouTube", "url": "https://www.youtube.com/watch?v=22222222222"},
            ]
            player.current_index = 0
            player.track_started_at = _time.time() - 0.5
            player.current_stream_meta = {
                "duration": 180,
                "_from_cache": False,
                "yt_clients": ["android_vr"],
                "source_platform": "YouTube",
            }
            play_calls: list[dict] = []
            report_calls: list[dict] = []

            async def _fake_play(*args, **kwargs):
                play_calls.append({"idx": player.current_index, **kwargs})

            async def _fake_report(err_txt, **kwargs):
                report_calls.append({"err": err_txt, **kwargs})

            with (
                patch.object(core, "invalidate_voice_stream_cache") as mock_inv,
                patch.object(core, "demote_ytdlp_good_profile") as mock_demote,
                patch.object(player, "_play_current_index", side_effect=_fake_play),
                patch.object(player, "_report_playback_error", side_effect=_fake_report),
            ):
                err8 = RuntimeError("FFmpeg exited with code 8. Stderr: <no stderr>")
                # Attempt 1: same track retry with exclude_yt_clients, no error notice yet
                await player._on_track_finished(play_error=err8, stderr_text="HTTP error 403 Forbidden")
                self.assertEqual(mock_inv.call_count, 1)
                self.assertEqual(mock_demote.call_count, 1)
                mock_demote.assert_called_with(["android_vr"])
                self.assertEqual(len(report_calls), 0)
                self.assertEqual(play_calls[-1]["idx"], 0)
                self.assertEqual(play_calls[-1]["exclude_yt_clients"], ["android_vr"])
                self.assertFalse(play_calls[-1]["prefer_fallback_source"])

                # Attempt 2: same track retry with prefer_fallback_source=True, still no error spam
                player.current_stream_meta = {
                    "duration": 180,
                    "_from_cache": False,
                    "yt_clients": ["tv_embedded"],
                    "source_platform": "YouTube",
                }
                await player._on_track_finished(play_error=err8, stderr_text="HTTP error 403 Forbidden")
                self.assertEqual(len(report_calls), 0)
                self.assertEqual(play_calls[-1]["idx"], 0)
                self.assertTrue(play_calls[-1]["prefer_fallback_source"])
                self.assertEqual(sorted(play_calls[-1]["exclude_yt_clients"]), ["android_vr", "tv_embedded"])

                # Attempt 3: track 0 exhausted -> report once and advance to track 1
                player.current_stream_meta = {
                    "duration": 180,
                    "_from_cache": False,
                    "yt_clients": [],
                    "source_platform": "SoundCloud",
                }
                await player._on_track_finished(play_error=err8, stderr_text="HTTP error 403 Forbidden")
                self.assertEqual(len(report_calls), 1)
                self.assertEqual(report_calls[-1].get("stopped_after_failures", 0), 0)
                self.assertEqual(play_calls[-1]["idx"], 1)

                # Exhaust track 1 -> consecutive error circuit breaker stops playback (max_consec=2)
                for _ in range(3):
                    await player._on_track_finished(play_error=err8, stderr_text="HTTP error 403 Forbidden")
                self.assertEqual(len(report_calls), 2)
                self.assertEqual(report_calls[-1].get("stopped_after_failures"), 2)
                self.assertTrue(report_calls[-1].get("is_block"))
                self.assertFalse(player.is_playing_flag)

        asyncio.run(_run())

    def test_jitter_free_audio_buffer_tracks_frames_reaps_process_and_fails_fast(self):
        import threading

        # 1) Normal frame counting + EOF reaps subprocess & invokes _check_process_returncode
        chunks = [b"\x01" * 3840, b"\x02" * 3840, b""]
        check_called = []

        class _FakeProc:
            def __init__(self):
                self.poll_calls = 0
                self.waited = False

            def poll(self):
                self.poll_calls += 1
                return 8 if self.waited else None

            def wait(self, timeout=None):
                self.waited = True
                return 8

        class _FakeRawAudio:
            def __init__(self):
                self._idx = 0
                self._process = _FakeProc()
                self._current_error = None

            def read(self):
                c = chunks[self._idx]
                self._idx += 1
                return c

            def _check_process_returncode(self):
                check_called.append(True)
                self._current_error = RuntimeError("FFmpeg exited with code 8.")

            def is_opus(self):
                return False

            def cleanup(self):
                pass

        raw_ok = _FakeRawAudio()
        buf_ok = music_cog.JitterFreeAudioBuffer(raw_ok, prefetch_frames=1, max_frames=10)
        got = [buf_ok.read(), buf_ok.read(), buf_ok.read()]
        buf_ok._thread.join(timeout=1.0)
        self.assertEqual(buf_ok.frames_read, 2)
        self.assertEqual(len(got[0]), 3840)
        self.assertEqual(len(got[1]), 3840)
        self.assertEqual(got[2], b"")
        self.assertTrue(raw_ok._process.waited)
        self.assertEqual(buf_ok._process_returncode, 8)
        self.assertTrue(check_called)
        self.assertIsInstance(buf_ok._current_error, RuntimeError)
        buf_ok.cleanup()

        # 2) Initial stall (frames_read == 0) stops after 35 empty polls instead of 500
        stop_evt = threading.Event()

        class _HangingSource:
            def read(self):
                stop_evt.wait(timeout=2.0)
                return b""

            def cleanup(self):
                stop_evt.set()

        buf_hang = music_cog.JitterFreeAudioBuffer(_HangingSource(), prefetch_frames=2, max_frames=10)
        buf_hang._first_read_done = True
        empty_silence_count = 0
        with patch.object(buf_hang.queue, "get", side_effect=music_cog.queue.Empty):
            for _ in range(40):
                out = buf_hang.read()
                if out == b"":
                    break
                empty_silence_count += 1
        self.assertEqual(empty_silence_count, 34)
        self.assertEqual(buf_hang.frames_read, 0)
        buf_hang.cleanup()

    def test_music_on_track_finished_recovers_zero_frame_or_fatal_stderr_and_refreshes_panel(self):
        import time as _time
        from unittest.mock import AsyncMock

        async def _run():
            fake_vc = MagicMock()
            fake_vc.is_connected.return_value = True
            fake_vc.channel = MagicMock(members=[types.SimpleNamespace(bot=False)])
            fake_guild = MagicMock(id=998, voice_client=fake_vc)
            player = music_cog.GuildVoicePlaylistPlayer(MagicMock(), fake_guild)
            player.text_channel = MagicMock()
            player.tracks = [
                {"title": "곡A", "artist": "가수A", "platform": "YouTube", "url": "https://www.youtube.com/watch?v=aaaaaaaaaaa"},
                {"title": "곡B", "artist": "가수B", "platform": "YouTube", "url": "https://www.youtube.com/watch?v=bbbbbbbbbbb"},
            ]
            player.current_index = 0
            player.is_playing_flag = True
            player.track_started_at = _time.time() - 8.0
            player.current_stream_meta = {
                "duration": 0,
                "_from_cache": False,
                "yt_clients": ["visionos"],
                "source_platform": "YouTube",
            }
            play_calls: list[dict] = []

            async def _fake_play(*args, **kwargs):
                play_calls.append({"idx": player.current_index, **kwargs})
                return "started"

            refresh_mock = AsyncMock()
            report_mock = AsyncMock()
            with (
                patch.object(core, "invalidate_voice_stream_cache"),
                patch.object(core, "demote_ytdlp_good_profile") as mock_demote,
                patch.object(core, "mark_ytdlp_clients_cooldown") as mock_cool,
                patch.object(player, "_play_current_index", side_effect=_fake_play),
                patch.object(player, "refresh_control_panel", new=refresh_mock),
                patch.object(player, "_report_playback_error", new=report_mock),
            ):
                # play_error=None and duration=0, yet frames_read=0 triggers recovery & refresh_panel=True
                await player._on_track_finished(
                    play_error=None,
                    stderr_text="HTTP error 403 Forbidden",
                    frames_read=0,
                )
                self.assertEqual(len(play_calls), 1)
                self.assertTrue(play_calls[-1]["refresh_panel"])
                self.assertEqual(play_calls[-1]["seek_sec"], 0)
                mock_demote.assert_called_with(["visionos"])
                mock_cool.assert_called_once()

                # Also fatal stderr with < 50 frames triggers recovery even if play_error=None
                await player._on_track_finished(
                    play_error=None,
                    stderr_text="Error opening input: Server returned 403 Forbidden",
                    frames_read=10,
                )
                self.assertEqual(len(play_calls), 2)
                self.assertTrue(play_calls[-1]["prefer_fallback_source"])

                # Exhaust track 0 -> report & advance to track 1
                await player._on_track_finished(play_error=None, stderr_text="HTTP error 403 Forbidden", frames_read=0)
                self.assertEqual(play_calls[-1]["idx"], 1)
                self.assertEqual(report_mock.await_count, 1)

                # Exhaust track 1 -> circuit breaker trips and refreshes control panel
                for _ in range(3):
                    await player._on_track_finished(play_error=None, stderr_text="HTTP error 403 Forbidden", frames_read=0)
                self.assertFalse(player.is_playing_flag)
                self.assertGreaterEqual(refresh_mock.await_count, 1)
                self.assertEqual(report_mock.await_count, 2)

        asyncio.run(_run())

    def test_music_start_playlist_failure_and_control_view_stopped_duration_fallback(self):
        async def _run():
            fake_vc = types.SimpleNamespace(
                is_connected=lambda: True,
                is_playing=lambda: False,
                is_paused=lambda: False,
                channel=types.SimpleNamespace(id=123, name="테스트음성방", mention="<#123>"),
            )
            fake_guild = types.SimpleNamespace(id=997, name="테스트서버", voice_client=fake_vc)
            player = music_cog.GuildVoicePlaylistPlayer(MagicMock(), fake_guild)
            owner = types.SimpleNamespace(id=1, display_name="테스터", name="테스터")
            pl = {
                "id": "pl_fail",
                "name": "실패테스트",
                "emoji": "🎵",
                "platform": "YouTube",
                "tracks": [{"id": "t1", "title": "실패곡", "artist": "가수", "url": "https://youtu.be/11111111111", "duration": 215}],
            }

            async def _fake_conn(vc_ch, self_deaf=True):
                return True, "ok"

            async def _fake_fail_resolve(track, **kwargs):
                return None, "HTTP 403 Forbidden"

            with (
                patch.object(player, "ensure_connected", side_effect=_fake_conn),
                patch.object(core, "resolve_voice_stream", side_effect=_fake_fail_resolve),
            ):
                ok, msg = await player.start_playlist(fake_vc.channel, None, owner, pl, start_index=0)

            self.assertFalse(ok)
            self.assertIn("403", msg)
            self.assertFalse(player.is_playing_flag)

            # Control view shows stopped status + error line (never fake live/길이 미상)
            ctrl_emb = music_cog.VoicePlayerControlView(player).build_embed()
            desc = ctrl_emb.description or ""
            self.assertIn("⚠️ **재생 중단됨**", desc)
            self.assertIn("재생 대기 중", desc)
            self.assertIn("오류 사유", desc)
            self.assertNotIn("🟢 **실시간 재생 중**", desc)
            self.assertNotIn("길이 미상", desc)
            self.assertNotIn("실시간 자동갱신", ctrl_emb.footer.text or "")

            # When playing with missing stream_meta duration, falls back to track-level duration (215s -> 03:35)
            player.is_playing_flag = True
            player.current_stream_meta = {"duration": 0}
            live_emb = music_cog.VoicePlayerControlView(player).build_embed()
            self.assertIn("03:35", live_emb.description or "")
            self.assertNotIn("길이 미상", live_emb.description or "")

            # When playing live track with zero duration, shows 실시간 스트림 (not 길이 미상)
            player.tracks[0].pop("duration", None)
            player.current_stream_meta = {"duration": 0, "is_live": True}
            radio_emb = music_cog.VoicePlayerControlView(player).build_embed()
            self.assertIn("🔴 실시간 스트림", radio_emb.description or "")
            self.assertNotIn("길이 미상", radio_emb.description or "")

        asyncio.run(_run())

    def test_play_current_index_recovery_retry_falls_back_to_spotify_refined_youtube_before_skipping(self):
        async def _run():
            fake_vc = MagicMock()
            fake_vc.is_connected.return_value = True
            fake_vc.is_playing.return_value = False
            fake_vc.is_paused.return_value = False
            fake_vc.channel = MagicMock(id=555, name="음성방")
            fake_guild = MagicMock(id=996, name="테스트서버", voice_client=fake_vc)
            fake_bot = MagicMock()
            player = music_cog.GuildVoicePlaylistPlayer(fake_bot, fake_guild)
            player.tracks = [
                {"title": "곡1", "artist": "가수1", "platform": "YouTube", "url": "https://www.youtube.com/watch?v=11111111111"},
                {"title": "곡2", "artist": "가수2", "platform": "YouTube", "url": "https://www.youtube.com/watch?v=22222222222"},
            ]
            player.current_index = 0
            resolve_calls: list[dict] = []

            async def _fake_resolve(track, **kwargs):
                resolve_calls.append({"title": track["title"], **kwargs})
                if kwargs.get("prefer_fallback_source"):
                    return {
                        "stream_url": "https://rr1---sn.googlevideo.com/alt_audio.webm",
                        "title": "곡1",
                        "duration": 180,
                        "source_platform": "YouTube",
                        "spotify_refined": True,
                    }, None
                return None, "Requested format is not available"

            class _FakeSrc:
                def cleanup(self):
                    pass

            with (
                patch.object(core, "resolve_voice_stream", side_effect=_fake_resolve),
                patch.object(core, "is_safe_external_url", return_value=True),
                patch.object(core, "get_ffmpeg_executable", return_value="ffmpeg"),
                patch.object(core, "ensure_opus_loaded", return_value=True),
                patch.object(music_cog.discord, "FFmpegPCMAudio", return_value=_FakeSrc()),
                patch.object(music_cog.discord, "PCMVolumeTransformer", side_effect=lambda s, volume=1.0: s),
                patch.object(music_cog, "JitterFreeAudioBuffer", side_effect=lambda s, **kw: s),
            ):
                status = await player._play_current_index(
                    initial=False,
                    bypass_cache=True,
                    is_recovery_retry=True,
                    prefer_fallback_source=False,
                    force_ipv4=True,
                    refresh_panel=False,
                )
            player._cancel_prefetch()
            player._cancel_live_panel_task()
            self.assertEqual(status, "started")
            self.assertEqual(player.current_index, 0)
            self.assertEqual(len(resolve_calls), 2)
            self.assertTrue(resolve_calls[0].get("force_ipv4"))
            self.assertFalse(resolve_calls[0].get("prefer_fallback_source", False))
            self.assertEqual(resolve_calls[1]["title"], "곡1")
            self.assertTrue(resolve_calls[1].get("prefer_fallback_source"))
            self.assertTrue(resolve_calls[1].get("force_ipv4"))
            self.assertTrue(player.current_stream_meta.get("spotify_refined"))

            # 봇 확인/cookies.txt 차단 오류 시 중복 재시도 없이 즉시 다음 곡으로 전환(실패 안내)
            bot_resolve_calls: list[dict] = []
            player.current_index = 0

            async def _fake_bot_block(track, **kwargs):
                bot_resolve_calls.append({"title": track["title"], **kwargs})
                return None, "유튜브 봇 확인 차단으로 영상을 불러오지 못했습니다. cookies.txt를 설정해 주세요."

            with (
                patch.object(core, "resolve_voice_stream", side_effect=_fake_bot_block),
                patch.object(player, "_should_notify_error", return_value=False),
            ):
                status_bot = await player._play_current_index(
                    initial=False,
                    bypass_cache=True,
                    is_recovery_retry=True,
                    prefer_fallback_source=False,
                    force_ipv4=True,
                    refresh_panel=False,
                )
            self.assertEqual(status_bot, "failed")
            self.assertEqual(len(bot_resolve_calls), 2)
            # 곡1은 봇 차단 시 prefer_fallback_source=True 재시도 없이 바로 곡2로 넘어가야 함
            self.assertEqual(bot_resolve_calls[0]["title"], "곡1")
            self.assertFalse(bot_resolve_calls[0].get("prefer_fallback_source", False))
            self.assertEqual(bot_resolve_calls[1]["title"], "곡2")
            self.assertFalse(bot_resolve_calls[1].get("prefer_fallback_source", False))

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
