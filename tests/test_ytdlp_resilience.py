import base64
import os
import pathlib
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

BASE_DIR = pathlib.Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import importlib.util

import core as _maybe_core  # noqa: E402

if hasattr(_maybe_core, "extract_ytdlp_info_with_fallback"):
    core = _maybe_core
else:
    _saved_discord = {k: sys.modules.pop(k) for k in list(sys.modules) if k == "discord" or k.startswith("discord.")}
    try:
        _spec = importlib.util.spec_from_file_location("_norosi_real_core", str(BASE_DIR / "core.py"))
        core = importlib.util.module_from_spec(_spec)
        assert _spec and _spec.loader
        _spec.loader.exec_module(core)
    finally:
        sys.modules.update(_saved_discord)


class TestYtDlpBotCheckResilience(unittest.TestCase):
    def setUp(self):
        with core._YTDLP_GOOD_PROFILE_LOCK:
            core._YTDLP_LAST_GOOD_PROFILE["clients"] = None
            core._YTDLP_LAST_GOOD_PROFILE["use_cookies"] = None
            core._YTDLP_LAST_GOOD_PROFILE["ts"] = 0.0
        with core._YTDLP_B64_COOKIE_LOCK:
            core._YTDLP_B64_COOKIE_CACHE["hash"] = ""
            core._YTDLP_B64_COOKIE_CACHE["path"] = ""
        core.clear_ytdlp_client_cooldowns()

    def test_bot_check_error_detector_handles_unicode_smart_apostrophe(self):
        # 사용자 실제 GCP 로그 원문(유니코드 ’ 포함)
        raw_log = (
            "ERROR: [youtube] OvwJfuPraPg: Sign in to confirm you\u2019re not a bot. "
            "Use --cookies-from-browser or --cookies for the authentication."
        )
        self.assertTrue(core.is_ytdlp_bot_check_error(raw_log))
        self.assertTrue(core.is_ytdlp_bot_check_error("Sign in to confirm you're not a bot"))
        self.assertFalse(core.is_ytdlp_bot_check_error("HTTP Error 404: Not Found"))
        self.assertFalse(core.is_ytdlp_bot_check_error(""))

    def test_cookie_resolution_file_b64_browser_and_redaction(self):
        with tempfile.TemporaryDirectory(prefix="norosi_cookie_test_") as td:
            cfile = os.path.join(td, "my_cookies.txt")
            with open(cfile, "w", encoding="utf-8") as f:
                f.write("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tval\n")

            clean_env = {
                "YTDLP_COOKIES_FILE": cfile,
                "YTDLP_COOKIES_B64": "",
                "YTDLP_COOKIES_FROM_BROWSER": "",
                "YTDLP_PROXY": "http://proxy.example.com:8080",
            }
            with patch.dict(os.environ, clean_env, clear=False):
                opts = core.resolve_ytdlp_cookie_options()
                self.assertEqual(opts.get("cookiefile"), os.path.abspath(cfile))
                self.assertEqual(opts.get("proxy"), "http://proxy.example.com:8080")

            raw_cookie_bytes = b"# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSAPISID\tabc123\n"
            b64_val = base64.b64encode(raw_cookie_bytes).decode("ascii")
            with patch.dict(
                os.environ,
                {
                    "YTDLP_COOKIES_FILE": "",
                    "YTDLP_COOKIES_B64": b64_val,
                    "YTDLP_COOKIES_FROM_BROWSER": "",
                    "YTDLP_PO_TOKEN": "web+secret_po_token_123456",
                    "YTDLP_PROXY": "",
                },
                clear=False,
            ):
                opts_b64 = core.resolve_ytdlp_cookie_options()
                mat_path = opts_b64.get("cookiefile")
                self.assertTrue(mat_path and os.path.isfile(mat_path))
                with open(mat_path, "rb") as rf:
                    self.assertEqual(rf.read(), raw_cookie_bytes)
                mode = os.stat(mat_path).st_mode & 0o777
                self.assertEqual(mode, 0o600)

                built = core.build_ytdlp_options(
                    {"socket_timeout": 8},
                    target="https://www.youtube.com/watch?v=OvwJfuPraPg",
                    youtube_clients=["web", "mweb"],
                )
                self.assertEqual(built["extractor_args"]["youtube"]["player_client"], ["web", "mweb"])
                self.assertEqual(built["extractor_args"]["youtube"]["po_token"], ["web+secret_po_token_123456"])
                self.assertNotIn("web+secret_po_token_123456", core.redact_secrets("err web+secret_po_token_123456"))
                self.assertNotIn(b64_val, core.redact_secrets(f"leak {b64_val}"))
                try:
                    os.remove(mat_path)
                except OSError:
                    pass

    def test_youtube_multi_client_fallback_recovers_from_bot_check_and_caches_good_profile(self):
        attempts: list[list[str]] = []

        class _FakeYDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def extract_info(self, target, download=False):
                clients = list(((self.opts.get("extractor_args") or {}).get("youtube") or {}).get("player_client") or [])
                attempts.append(clients)
                logger = self.opts.get("logger")
                if clients == ["visionos", "ios_producer"]:
                    if logger:
                        logger.error("ERROR: [youtube] OvwJfuPraPg: Sign in to confirm you\u2019re not a bot.")
                    raise RuntimeError("Sign in to confirm you\u2019re not a bot.")
                return {
                    "id": "OvwJfuPraPg",
                    "title": "Test Track",
                    "url": "https://cdn.example.com/audio.webm",
                    "duration": 180,
                }

        fake_mod = types.SimpleNamespace(YoutubeDL=_FakeYDL)
        env_clean = {
            "YTDLP_COOKIES_FILE": "",
            "YTDLP_COOKIES_B64": "",
            "YTDLP_COOKIES_FROM_BROWSER": "",
            "YTDLP_YOUTUBE_CLIENTS": "",
            "YTDLP_PO_TOKEN": "",
            "YTDLP_PROXY": "",
        }
        with (
            patch.object(core, "yt_dlp", fake_mod),
            patch.dict(os.environ, env_clean, clear=False),
            patch.object(core, "resolve_ytdlp_cookie_options", return_value={}),
        ):
            info, err, hit_bot = core.extract_ytdlp_info_with_fallback(
                "https://www.youtube.com/watch?v=OvwJfuPraPg",
                {"socket_timeout": 8},
            )
            self.assertIsNone(err)
            self.assertFalse(hit_bot)
            self.assertEqual(info["id"], "OvwJfuPraPg")
            self.assertEqual(attempts, [["visionos", "ios_producer"], ["tv_samsung", "tv_downgraded"]])

            # 두 번째 호출은 방금 성공한 tv_samsung 프로필을 1순위로 즉시 시도
            attempts.clear()
            info2, err2, _ = core.extract_ytdlp_info_with_fallback(
                "https://www.youtube.com/watch?v=OvwJfuPraPg",
                {"socket_timeout": 8},
            )
            self.assertIsNone(err2)
            self.assertEqual(info2["id"], "OvwJfuPraPg")
            self.assertEqual(attempts, [["tv_samsung", "tv_downgraded"]])

    def test_resolve_voice_stream_fast_failover_to_soundcloud_on_youtube_bot_block(self):
        seen_targets: list[str] = []

        class _FakeYDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def extract_info(self, target, download=False):
                seen_targets.append(target)
                logger = self.opts.get("logger")
                if core.is_youtube_ytdlp_target(target):
                    if logger:
                        logger.error("ERROR: [youtube] OvwJfuPraPg: Sign in to confirm you\u2019re not a bot.")
                    return None
                return {
                    "entries": [
                        {
                            "title": "SoundCloud Fallback Track",
                            "uploader": "SC Artist",
                            "url": "https://cf-media.sndcdn.com/stream.mp3",
                            "webpage_url": "https://soundcloud.com/artist/track",
                            "duration": 205,
                        }
                    ]
                }

        fake_mod = types.SimpleNamespace(YoutubeDL=_FakeYDL)
        track = {
            "id": "yt_bot_test_1",
            "title": "테스트곡",
            "artist": "아티스트",
            "platform": "YouTube",
            "url": "https://www.youtube.com/watch?v=OvwJfuPraPg",
        }
        core.invalidate_voice_stream_cache(track)
        with (
            patch.object(core, "yt_dlp", fake_mod),
            patch.object(core, "resolve_ytdlp_cookie_options", return_value={}),
            patch.dict(os.environ, {"YTDLP_YOUTUBE_CLIENTS": "android_vr,tv_embedded"}, clear=False),
        ):
            meta, err = core.resolve_voice_stream_sync(track, bypass_cache=True)
            self.assertIsNone(err)
            self.assertIsNotNone(meta)
            self.assertEqual(meta["stream_url"], "https://cf-media.sndcdn.com/stream.mp3")
            # 직접 URL 1회(2개 프로필) 실패 후 ytsearch 중복 시도를 건너뛰고 즉시 scsearch로 전환되었는지 검증
            self.assertFalse(any(t.startswith("ytsearch") for t in seen_targets))
            self.assertTrue(any(t.startswith("scsearch") for t in seen_targets))
        core.invalidate_voice_stream_cache(track)

    def test_resolve_voice_stream_returns_korean_cookie_guidance_when_all_blocked(self):
        class _AlwaysBotBlockedYDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def extract_info(self, target, download=False):
                logger = self.opts.get("logger")
                if core.is_youtube_ytdlp_target(target):
                    if logger:
                        logger.error("ERROR: [youtube] OvwJfuPraPg: Sign in to confirm you\u2019re not a bot.")
                    return None
                return {"entries": []}

        fake_mod = types.SimpleNamespace(YoutubeDL=_AlwaysBotBlockedYDL)
        track = {
            "id": "yt_bot_test_2",
            "title": "차단테스트곡",
            "artist": "테스터",
            "platform": "YouTube",
            "url": "https://www.youtube.com/watch?v=OvwJfuPraPg",
        }
        core.invalidate_voice_stream_cache(track)
        with (
            patch.object(core, "yt_dlp", fake_mod),
            patch.object(core, "resolve_ytdlp_cookie_options", return_value={}),
            patch.dict(os.environ, {"YTDLP_YOUTUBE_CLIENTS": "android_vr"}, clear=False),
        ):
            meta, err = core.resolve_voice_stream_sync(track, bypass_cache=True)
            self.assertIsNone(meta)
            self.assertIsNotNone(err)
            self.assertIn("cookies.txt", err)
            self.assertIn("YTDLP_COOKIES_FILE", err)

    def test_demote_good_profile_exclude_clients_and_profile_out(self):
        with core._YTDLP_GOOD_PROFILE_LOCK:
            core._YTDLP_LAST_GOOD_PROFILE["clients"] = ["android_vr"]
            core._YTDLP_LAST_GOOD_PROFILE["use_cookies"] = False
            core._YTDLP_LAST_GOOD_PROFILE["ts"] = 9999999999.0

        # 다른 클라이언트만 지정 시 유지
        core.demote_ytdlp_good_profile(["ios"])
        with core._YTDLP_GOOD_PROFILE_LOCK:
            self.assertEqual(core._YTDLP_LAST_GOOD_PROFILE["clients"], ["android_vr"])

        # 실패한 클라이언트 포함 시 즉시 초기화
        core.demote_ytdlp_good_profile(["android_vr"])
        with core._YTDLP_GOOD_PROFILE_LOCK:
            self.assertIsNone(core._YTDLP_LAST_GOOD_PROFILE["clients"])
            self.assertEqual(core._YTDLP_LAST_GOOD_PROFILE["ts"], 0.0)

        seen_clients: list[list[str]] = []

        class _FakeYDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def extract_info(self, target, download=False):
                clients = list(((self.opts.get("extractor_args") or {}).get("youtube") or {}).get("player_client") or [])
                seen_clients.append(clients)
                return {
                    "id": "abc123",
                    "title": "Rotated Client Track",
                    "formats": [
                        {
                            "url": "https://cdn.example.com/hls.m3u8",
                            "acodec": "aac",
                            "protocol": "m3u8_native",
                            "abr": 256,
                        },
                        {
                            "url": "https://cdn.example.com/direct.webm",
                            "acodec": "opus",
                            "protocol": "https",
                            "abr": 128,
                            "http_headers": {"Referer": "https://www.youtube.com/"},
                        },
                    ],
                    "duration": 180,
                }

        fake_mod = types.SimpleNamespace(YoutubeDL=_FakeYDL)
        prof_out: dict = {}
        with (
            patch.object(core, "yt_dlp", fake_mod),
            patch.object(core, "resolve_ytdlp_cookie_options", return_value={"proxy": "http://127.0.0.1:8888"}),
            patch.dict(os.environ, {"YTDLP_YOUTUBE_CLIENTS": "android_vr;tv_embedded"}, clear=False),
        ):
            info, err, _ = core.extract_ytdlp_info_with_fallback(
                "https://www.youtube.com/watch?v=abc123",
                {"socket_timeout": 8},
                exclude_clients=["android_vr"],
                profile_out=prof_out,
            )
            self.assertIsNone(err)
            self.assertIsNotNone(info)
            self.assertEqual(seen_clients, [["tv_embedded"]])
            self.assertEqual(prof_out["clients"], ["tv_embedded"])
            self.assertEqual(prof_out["proxy"], "http://127.0.0.1:8888")

            track = {
                "id": "yt_rot_1",
                "title": "회전테스트",
                "artist": "아티스트",
                "platform": "YouTube",
                "url": "https://www.youtube.com/watch?v=abc123",
            }
            seen_clients.clear()
            meta, err2 = core.resolve_voice_stream_sync(track, exclude_yt_clients=["android_vr"])
            self.assertIsNone(err2)
            self.assertIsNotNone(meta)
            # HLS 256kbps보다 직통 HTTPS 128kbps 우선 선택 검증
            self.assertEqual(meta["stream_url"], "https://cdn.example.com/direct.webm")
            self.assertEqual(meta["protocol"], "https")
            self.assertEqual(meta["http_headers"].get("Referer"), "https://www.youtube.com/")
            self.assertEqual(meta["yt_clients"], ["tv_embedded"])
            self.assertEqual(meta["proxy"], "http://127.0.0.1:8888")
            self.assertEqual(meta["source_platform"], "YouTube")
            self.assertEqual(seen_clients, [["tv_embedded"]])
            core.invalidate_voice_stream_cache(track)

    def test_resolve_voice_stream_prefer_fallback_source_skips_youtube(self):
        seen_targets: list[str] = []

        class _FakeYDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def extract_info(self, target, download=False):
                seen_targets.append(target)
                return {
                    "entries": [
                        {
                            "title": "SC Direct Failover",
                            "uploader": "SC Artist",
                            "url": "https://cf-media.sndcdn.com/failover.mp3",
                            "webpage_url": "https://soundcloud.com/artist/failover",
                            "protocol": "https",
                            "duration": 195,
                        }
                    ]
                }

        fake_mod = types.SimpleNamespace(YoutubeDL=_FakeYDL)
        track = {
            "id": "yt_fb_1",
            "title": "폴백곡",
            "artist": "아티스트",
            "platform": "YouTube",
            "url": "https://www.youtube.com/watch?v=OvwJfuPraPg",
        }
        core.invalidate_voice_stream_cache(track)
        with (
            patch.object(core, "yt_dlp", fake_mod),
            patch.object(core, "resolve_ytdlp_cookie_options", return_value={}),
        ):
            meta, err = core.resolve_voice_stream_sync(track, prefer_fallback_source=True)
            self.assertIsNone(err)
            self.assertIsNotNone(meta)
            self.assertEqual(meta["source_platform"], "SoundCloud")
            self.assertFalse(any(core.is_youtube_ytdlp_target(t) for t in seen_targets))
            self.assertTrue(all(t.startswith("scsearch") for t in seen_targets))
        core.invalidate_voice_stream_cache(track)

    def test_build_ytdlp_options_injects_detected_js_runtimes_and_remote_components(self):
        orig_js_cache = core._YTDLP_JS_RUNTIMES_CACHE
        orig_ejs_cache = core._YTDLP_HAS_EJS_CACHE
        try:
            core._YTDLP_JS_RUNTIMES_CACHE = None
            with patch.object(
                core.shutil,
                "which",
                side_effect=lambda name: {"node": "/usr/bin/node", "bun": "/usr/bin/bun"}.get(name),
            ):
                detected = core._detect_ytdlp_js_runtimes()
            self.assertEqual(detected, {"node": {"path": "/usr/bin/node"}})

            core._YTDLP_JS_RUNTIMES_CACHE = {"node": {"path": "/usr/bin/node"}}
            core._YTDLP_HAS_EJS_CACHE = False
            with (
                patch.object(core, "resolve_ytdlp_cookie_options", return_value={}),
                patch.dict(os.environ, {"YTDLP_DISABLE_REMOTE_COMPONENTS": ""}, clear=False),
            ):
                opts = core.build_ytdlp_options(
                    {"socket_timeout": 8},
                    target="https://www.youtube.com/watch?v=abc123",
                )
                self.assertEqual(opts["js_runtimes"], {"node": {"path": "/usr/bin/node"}})
                self.assertEqual(opts["remote_components"], ["ejs:github"])

            core._YTDLP_HAS_EJS_CACHE = True
            with patch.object(core, "resolve_ytdlp_cookie_options", return_value={}):
                opts_ejs = core.build_ytdlp_options(
                    {"socket_timeout": 8},
                    target="https://www.youtube.com/watch?v=abc123",
                )
                self.assertNotIn("remote_components", opts_ejs)

            with patch.object(core, "resolve_ytdlp_cookie_options", return_value={}):
                opts_sc = core.build_ytdlp_options(
                    {"socket_timeout": 8},
                    target="scsearch1:test",
                )
                self.assertNotIn("js_runtimes", opts_sc)
        finally:
            core._YTDLP_JS_RUNTIMES_CACHE = orig_js_cache
            core._YTDLP_HAS_EJS_CACHE = orig_ejs_cache

    def test_playable_audio_stream_url_and_duration_extraction(self):
        # Reject webpage URLs, non-audio extensions, and video-only formats
        self.assertFalse(core._is_playable_audio_stream_url("https://www.youtube.com/watch?v=abc123"))
        self.assertFalse(core._is_playable_audio_stream_url("https://youtu.be/abc123"))
        self.assertFalse(core._is_playable_audio_stream_url("https://soundcloud.com/artist/track"))
        self.assertFalse(core._is_playable_audio_stream_url("https://cdn.example.com/sb.mhtml", ext="mhtml"))
        self.assertFalse(core._is_playable_audio_stream_url("https://cdn.example.com/video.mp4", ext="mp4", acodec="none"))
        self.assertFalse(core._is_playable_audio_stream_url("ftp://cdn.example.com/audio.webm"))

        # Accept CDN audio URLs
        self.assertTrue(core._is_playable_audio_stream_url("https://rr1---sn.googlevideo.com/videoplayback?itag=251", ext="webm", acodec="opus"))
        self.assertTrue(core._is_playable_audio_stream_url("https://playback.media-streaming.soundcloud.cloud/a/playlist.m3u8", ext="m3u8"))

        # Duration extraction across formats
        self.assertEqual(core._extract_entry_duration_seconds({"duration": 225.8}), 226)
        self.assertEqual(core._extract_entry_duration_seconds({}, {"approxDurationMs": "183400"}), 183)
        self.assertEqual(core._extract_entry_duration_seconds({"duration_string": "04:13"}), 253)
        self.assertEqual(core._extract_entry_duration_seconds({"duration_string": "1:02:03"}), 3723)
        self.assertEqual(core.normalize_playlist_track({"title": "A", "duration": "199.4"}).get("duration"), 199)
        self.assertNotIn("duration", core.normalize_playlist_track({"title": "A", "duration": 0}))

    def test_probe_voice_stream_url_direct_and_hls_and_html_guards(self):
        import io
        import urllib.error
        import urllib.request

        class _FakeResp:
            def __init__(self, status: int, content_type: str, body: bytes):
                self.status = status
                self.headers = {"Content-Type": content_type}
                self._body = body

            def read(self, n=-1):
                return self._body if n < 0 else self._body[:n]

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        def _make_opener(handler):
            return types.SimpleNamespace(open=lambda req, timeout=4.0: handler(req.full_url))

        def _safe_host(url: str) -> bool:
            return url.startswith("https://cdn.example.com/")

        with patch.object(core, "is_safe_external_url", side_effect=_safe_host):
            # Unsafe IP rejected immediately
            ok_unsafe, reason_unsafe = core.probe_voice_stream_url("http://127.0.0.1/audio.mp3")
            self.assertFalse(ok_unsafe)
            self.assertEqual(reason_unsafe, "unsafe_url")

            # Direct HTTP 403 rejected
            def _h403(u):
                raise urllib.error.HTTPError(u, 403, "Forbidden", {}, io.BytesIO(b""))

            with patch.object(urllib.request, "build_opener", return_value=_make_opener(_h403)):
                ok, reason = core.probe_voice_stream_url("https://cdn.example.com/audio.webm")
                self.assertFalse(ok)
                self.assertIn("403", reason)

            # text/html 200 rejected
            with patch.object(
                urllib.request,
                "build_opener",
                return_value=_make_opener(lambda u: _FakeResp(200, "text/html; charset=utf-8", b"<html>nope</html>")),
            ):
                ok_html, reason_html = core.probe_voice_stream_url("https://cdn.example.com/page")
                self.assertFalse(ok_html)
                self.assertIn("HTML", reason_html)

            # HLS playlist whose first media segment returns 403 is rejected
            def _hls_bad_seg(u):
                if u.endswith("playlist.m3u8"):
                    return _FakeResp(200, "application/vnd.apple.mpegurl", b"#EXTM3U\n#EXTINF:10,\nseg0.ts\n")
                raise urllib.error.HTTPError(u, 403, "Forbidden", {}, io.BytesIO(b""))

            with patch.object(urllib.request, "build_opener", return_value=_make_opener(_hls_bad_seg)):
                ok_hls_bad, reason_hls_bad = core.probe_voice_stream_url("https://cdn.example.com/playlist.m3u8")
                self.assertFalse(ok_hls_bad)
                self.assertIn("403", reason_hls_bad)

            # HLS playlist whose first media segment returns 206 passes
            def _hls_ok_seg(u):
                if u.endswith("playlist.m3u8"):
                    return _FakeResp(200, "application/vnd.apple.mpegurl", b"#EXTM3U\n#EXTINF:10,\nseg0.ts\n")
                return _FakeResp(206, "audio/mp4", b"\x00\x00\x00\x18ftyp")

            with patch.object(urllib.request, "build_opener", return_value=_make_opener(_hls_ok_seg)):
                ok_hls_good, _ = core.probe_voice_stream_url("https://cdn.example.com/playlist.m3u8")
                self.assertTrue(ok_hls_good)

            # Direct 206 audio passes
            with patch.object(
                urllib.request,
                "build_opener",
                return_value=_make_opener(lambda u: _FakeResp(206, "audio/webm", b"\x1a\x45\xdf\xa3")),
            ):
                ok_direct, _ = core.probe_voice_stream_url("https://cdn.example.com/audio.webm")
                self.assertTrue(ok_direct)

    def test_resolve_voice_stream_rotates_on_403_probe_cooldowns_and_fails_over_to_soundcloud(self):
        seen_calls: list[tuple[str, list[str]]] = []

        class _FakeYDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def extract_info(self, target, download=False):
                clients = list(((self.opts.get("extractor_args") or {}).get("youtube") or {}).get("player_client") or [])
                seen_calls.append((target, clients))
                if core.is_youtube_ytdlp_target(target):
                    # Also include a webpage entry and storyboard format to verify filtering
                    return {
                        "entries": [
                            {"_type": "url", "url": "https://www.youtube.com/watch?v=badpage", "title": "Bad"},
                            {
                                "id": "vid1",
                                "title": "YT Blocked",
                                "duration": 200,
                                "formats": [
                                    {"url": "https://cdn.example.com/sb.mhtml", "ext": "mhtml", "acodec": "none"},
                                    {"url": "https://rr1.googlevideo.com/blocked", "ext": "webm", "acodec": "opus", "protocol": "https"},
                                ],
                            },
                        ]
                    }
                return {
                    "entries": [
                        {
                            "title": "Preview Track",
                            "format_id": "hls_aac_preview",
                            "url": "https://playback.media-streaming.soundcloud.cloud/preview.m3u8",
                            "webpage_url": "https://soundcloud.com/a/preview",
                            "duration": 30,
                            "protocol": "m3u8_native",
                        },
                        {
                            "title": "Overlong Loop Track",
                            "format_id": "hls_aac_160k",
                            "url": "https://playback.media-streaming.soundcloud.cloud/loop900.m3u8",
                            "webpage_url": "https://soundcloud.com/a/loop900",
                            "duration": 900,
                            "protocol": "m3u8_native",
                        },
                        {
                            "title": "Full SC Track",
                            "format_id": "hls_aac_160k",
                            "url": "https://playback.media-streaming.soundcloud.cloud/full.m3u8",
                            "webpage_url": "https://soundcloud.com/a/full",
                            "duration": 252.2,
                            "protocol": "m3u8_native",
                        },
                    ]
                }

        def _fake_probe(url, http_headers=None, proxy="", timeout=4.0):
            if "googlevideo.com" in url:
                return False, "HTTP 403"
            return True, "HTTP 206"

        fake_mod = types.SimpleNamespace(YoutubeDL=_FakeYDL)
        track = {
            "id": "yt_probe_failover_1",
            "title": "밤편지",
            "artist": "아이유",
            "platform": "YouTube",
        }
        core.invalidate_voice_stream_cache(track)
        with (
            patch.object(core, "yt_dlp", fake_mod),
            patch.object(core, "resolve_ytdlp_cookie_options", return_value={}),
            patch.object(core, "probe_voice_stream_url", side_effect=_fake_probe),
            patch.dict(os.environ, {"YTDLP_YOUTUBE_CLIENTS": ""}, clear=False),
        ):
            meta, err = core.resolve_voice_stream_sync(track, bypass_cache=True, verify_stream=True)
            self.assertIsNone(err)
            self.assertIsNotNone(meta)
            self.assertEqual(meta["source_platform"], "SoundCloud")
            self.assertEqual(meta["stream_url"], "https://playback.media-streaming.soundcloud.cloud/full.m3u8")
            self.assertEqual(meta["duration"], 252)
            # Both failed YouTube profiles should be placed on cooldown
            cooled = core.get_cooled_down_ytdlp_clients()
            self.assertIn("visionos", cooled)
            self.assertIn("tv_samsung", cooled)
            # Verified rotation happened before SoundCloud fallback
            yt_targets = [c for c in seen_calls if core.is_youtube_ytdlp_target(c[0])]
            self.assertGreaterEqual(len(yt_targets), 2)
        core.invalidate_voice_stream_cache(track)


if __name__ == "__main__":
    unittest.main()
