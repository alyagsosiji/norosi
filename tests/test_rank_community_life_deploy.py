import asyncio
import datetime
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import community_core  # noqa: E402
import core  # noqa: E402
import life_core  # noqa: E402
import rank_core  # noqa: E402
import routine_core  # noqa: E402


class TestRankCommunityLifeDeployHardening(unittest.TestCase):
    def _with_temp_core_db(self):
        class _Ctx:
            def __enter__(ctx_self):
                core.flush_and_wait_persist(timeout=3.0)
                ctx_self._tmp = tempfile.TemporaryDirectory(prefix="norosi_cycle3_")
                ctx_self._orig_df = core.DATA_FILE
                ctx_self._orig_cache = core._DATA_CACHE
                ctx_self._has_fb = hasattr(core, "FIREBASE_URL")
                ctx_self._orig_fb = getattr(core, "FIREBASE_URL", None)
                with core._DATA_LOCK:
                    core.DATA_FILE = os.path.join(ctx_self._tmp.name, "ddays_data.json")
                    core._DATA_CACHE = core.normalize_data({})
                    if ctx_self._has_fb:
                        core.FIREBASE_URL = ""
                return ctx_self._tmp.name

            def __exit__(ctx_self, exc_type, exc, tb):
                core.flush_and_wait_persist(timeout=3.0)
                with core._DATA_LOCK:
                    core.DATA_FILE = ctx_self._orig_df
                    core._DATA_CACHE = ctx_self._orig_cache
                    if ctx_self._has_fb:
                        core.FIREBASE_URL = ctx_self._orig_fb
                ctx_self._tmp.cleanup()
                return False

        return _Ctx()

    def test_rank_avatar_fetch_ssrf_no_redirects_and_size_cap(self):
        # 1) Unsafe URL must never instantiate ClientSession
        unsafe_av = types.SimpleNamespace(
            url="http://127.0.0.1/avatar.png",
            read=AsyncMock(side_effect=RuntimeError("asset read failed")),
        )
        unsafe_target = types.SimpleNamespace(display_avatar=unsafe_av)
        with (
            patch.object(core, "is_safe_external_url", return_value=False) as mock_safe,
            patch.object(rank_core.aiohttp, "ClientSession") as mock_session_cls,
        ):
            res_unsafe = asyncio.run(rank_core._fetch_avatar_png_bytes(unsafe_target))
        self.assertIsNone(res_unsafe)
        mock_safe.assert_called_once_with("http://127.0.0.1/avatar.png")
        mock_session_cls.assert_not_called()

        # 2) Safe URL must disable redirects and reject >5 MiB without awaiting content.read()
        fake_content_big = MagicMock()
        fake_content_big.read = AsyncMock(return_value=b"")

        class _FakeResp:
            def __init__(self, status: int, content_length: int, content):
                self.status = status
                self.content_length = content_length
                self.content = content

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

        seen_kwargs = {}

        class _FakeSession:
            def __init__(self, resp):
                self._resp = resp

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            def get(self, url, **kwargs):
                seen_kwargs["url"] = url
                seen_kwargs.update(kwargs)
                return self._resp

        safe_url = "https://cdn.discordapp.com/avatars/1/a.png"
        safe_target = types.SimpleNamespace(
            display_avatar=types.SimpleNamespace(
                url=safe_url,
                read=AsyncMock(side_effect=RuntimeError("asset read failed")),
            )
        )
        with (
            patch.object(core, "is_safe_external_url", return_value=True),
            patch.object(rank_core.aiohttp, "ClientSession", return_value=_FakeSession(_FakeResp(200, 6 * 1024 * 1024, fake_content_big))),
        ):
            res_big = asyncio.run(rank_core._fetch_avatar_png_bytes(safe_target))
        self.assertIsNone(res_big)
        self.assertEqual(seen_kwargs.get("url"), safe_url)
        self.assertIs(seen_kwargs.get("allow_redirects"), False)
        fake_content_big.read.assert_not_awaited()

        # 3) Safe URL with small valid PNG bytes returns the bytes
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
        fake_content_ok = MagicMock()
        fake_content_ok.read = AsyncMock(return_value=png_bytes)
        with (
            patch.object(core, "is_safe_external_url", return_value=True),
            patch.object(rank_core.aiohttp, "ClientSession", return_value=_FakeSession(_FakeResp(200, len(png_bytes), fake_content_ok))),
        ):
            res_ok = asyncio.run(rank_core._fetch_avatar_png_bytes(safe_target))
        self.assertEqual(res_ok, png_bytes)

        # 4) disp_av.read() returning >5 MiB must be rejected
        oversized_direct = types.SimpleNamespace(
            display_avatar=types.SimpleNamespace(
                url="",
                read=AsyncMock(return_value=b"x" * (5 * 1024 * 1024 + 1)),
            )
        )
        self.assertIsNone(asyncio.run(rank_core._fetch_avatar_png_bytes(oversized_direct)))

    def test_community_url_transform_credentials_ports_countdown_naive_and_banner(self):
        # Credential-bearing URL is skipped
        self.assertIsNone(
            community_core.transform_single_url("https://user:secret@example.com/p?utm_source=fb")
        )
        # Default port :443 on X rewrites cleanly without :443
        res_x = community_core.transform_single_url("https://x.com:443/alice/status/123456?s=20")
        self.assertIsNotNone(res_x)
        self.assertEqual(res_x["cleaned"], "https://fxtwitter.com/alice/status/123456")
        self.assertEqual(res_x["canonical"], "https://x.com/alice/status/123456")
        # Non-default port :8443 preserved on tracking-only strip
        res_port = community_core.transform_single_url("https://example.com:8443/p?utm_source=fb&id=1")
        self.assertIsNotNone(res_port)
        self.assertEqual(res_port["cleaned"], "https://example.com:8443/p?id=1")
        # Invalid port returns None instead of raising ValueError
        self.assertIsNone(
            community_core.transform_single_url("https://example.com:99999/p?utm_source=fb")
        )
        # Naive now_dt works in parse_countdown_time_spec
        ts_val = community_core.parse_countdown_time_spec(
            "내일 20:00",
            now_dt=datetime.datetime(2026, 12, 28, 12, 0),
        )
        expected_ts = int(datetime.datetime(2026, 12, 29, 20, 0, tzinfo=core.KST).timestamp())
        self.assertEqual(ts_val, expected_ts)
        # render_welcome_banner_png returns valid PNG bytes and cleans up resources
        png = community_core.render_welcome_banner_png("테스트서버", "멤버", 10)
        self.assertIsNotNone(png)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_life_community_farm_daily_enforces_global_cap_across_guilds(self):
        with self._with_temp_core_db():
            ok_w1, _ = life_core.contribute_community_farm(100, 777, mode="water", user_name="유저")
            ok_w2, _ = life_core.contribute_community_farm(200, 777, mode="water", user_name="유저")
            self.assertTrue(ok_w1)
            self.assertTrue(ok_w2)

            ok_c1, _ = life_core.claim_community_farm_daily(100, 777, "유저")
            self.assertTrue(ok_c1)
            today = core.get_today_str()
            prof = core._DATA_CACHE["user_profiles"]["777"]
            self.assertEqual(prof.get("guild_farm_daily_claimed_date"), today)
            self.assertEqual(prof.get("last_fish_life_date"), today)

            ok_c2, _ = life_core.claim_community_farm_daily(200, 777, "유저")
            self.assertFalse(ok_c2)

            routine = routine_core.get_daily_routine_status(200, 777, "유저")
            gf_item = next(it for it in routine["items"] if it["key"] == "guild_farm")
            self.assertTrue(gf_item["done"])
            self.assertFalse(gf_item["claimable"])

    def test_deploy_systemd_unit_and_setup_script_invariants(self):
        service_txt = (ROOT / "deploy" / "norosi.service").read_text(encoding="utf-8")
        self.assertIn('elif [ -x "./venv/bin/python3" ]', service_txt)
        self.assertNotIn('elif [ -x "./.venv/bin/python3" ]', service_txt)
        self.assertIn("UMask=0077", service_txt)

        setup_txt = (ROOT / "deploy" / "setup_gcp.sh").read_text(encoding="utf-8")
        self.assertIn("UMask=0077", setup_txt)
        self.assertIn("ExecStart=$VENV_PY -u $APP_DIR/bot.py", setup_txt)

    def test_welcome_banner_nickname_rendering_aliases_and_unicode_fallback(self):
        import io
        import types
        from unittest import mock
        from PIL import Image
        from cogs import community as community_cog

        # 1) Single-pass alias substitution without double-replacement (including spaces/dots/Korean aliases)
        rendered = community_core.format_welcome_text(
            (
                "{username}|{Username}|{닉}|{닉네임}|{nick}|{nickname}|"
                "{user.display_name}|{display name}|{유저 닉네임}|"
                "{서버}|{server.name}|{인원수}|{총인원수}|{unknown}"
            ),
            user_mention="<@1>",
            username="유저{server}",
            server_name="테스트{count}",
            member_count=1234,
        )
        self.assertEqual(
            rendered,
            (
                "유저{server}|유저{server}|유저{server}|유저{server}|유저{server}|유저{server}|"
                "유저{server}|유저{server}|유저{server}|"
                "테스트{count}|테스트{count}|1,234|1,234|{unknown}"
            ),
        )

        # 2) Banner nickname strip (x=232..768, y=90..138) renders visible non-background pixels
        def _count_visible_px(png_bytes: bytes, box: tuple[int, int, int, int] = (232, 90, 768, 138)) -> int:
            with Image.open(io.BytesIO(png_bytes)) as im:
                rgb = im.convert("RGB")
                try:
                    crop = rgb.crop(box)
                    try:
                        raw = crop.tobytes()
                        cnt = 0
                        for i in range(0, len(raw), 3):
                            dr = raw[i] - 29
                            dg = raw[i + 1] - 32
                            db = raw[i + 2] - 46
                            if (dr * dr + dg * dg + db * db) > 8100:
                                cnt += 1
                        return cnt
                    finally:
                        crop.close()
                finally:
                    rgb.close()

        cases = [
            ("아시", "", "{닉}님 환영합니다!"),
            ("✨あし🌸", "ashi", "{count}번째 멤버"),
            ("初音ミク", "miku", "어서오세요"),
            ("𝐀𝐥𝐲𝐚", "alya", "{닉네임}님 환영!"),
            ("ᴋᴀᴍɪ", "kami", "{nick}님 입장!"),
            ("🌸✨", "ashi_handle", "{username}님!"),
            ("🎀초코🤍", "choco", "환영!"),
            ("이모지🔥💫👑🫶🩷🫧", "emoji_u", "환영해요"),
            ("🇰🇷한국", "kr", "어서오세요"),
            ("🐈‍⬛고양이", "cat", "야옹"),
            ("❤️‍🔥불꽃", "fire", "웰컴"),
            ("1️⃣일번", "one", "웰컴"),
            ("୨୧리본୨୧", "ribbon", "반가워요"),
            ("૮꒰ ˊᗜˋ ꒱ა", "kao", "반가워요"),
            ("ฅ^•ﻌ•^ฅ", "nyan", "반가워요"),
            ("ᡣ𐭩", "heart_smp", "반가워요"),
            ("𐙚", "bow_smp", "반가워요"),
            ("ꪖꪶꪗꪖ", "alya_tv", "반가워요"),
            ("ᗩᒪYᗩ", "alya_ca", "반가워요"),
            ("คɭץค", "alya_th", "반가워요"),
            ("\u110b\u1161\u1109\u1175", "nfd", "NFD 테스트"),
            ("아시ㅤ님", "filler", "필러 테스트"),
            ("아̶시̶", "strike", "결합 테스트"),
            ("ภาษาไทย", "thai", "태국어"),
            ("น้ำ", "water", "태국어 결합"),
            ("🅐🅑🅒", "enc1", "원문자"),
            ("🅰🅱🅲", "enc2", "사각문자"),
            ("아주아주아주아주긴한글닉네임테스트입니다정말길어요", "long_u", "환영해요"),
        ]
        for nick, fb, sub in cases:
            png = community_core.render_welcome_banner_png(
                "테스트 서버",
                nick,
                42,
                None,
                subtitle=sub,
                fallback_name=fb,
            )
            self.assertIsNotNone(png, f"PNG failed for {nick!r}")
            vis_cnt = _count_visible_px(png)
            self.assertGreater(vis_cnt, 60, f"Nickname strip looks blank for {nick!r} (fb={fb!r}): {vis_cnt}px")

        # 3) Explicit NFC & Hangul filler normalization checks
        chain_36 = community_core._get_banner_font_chain(36, bold=True)
        nfd_segs = community_core._resolve_banner_segments("\u110b\u1161\u1109\u1175", chain_36, size=36, bold=True)
        self.assertEqual("".join(str(v) for _, v, _ in nfd_segs), "아시")
        filler_segs = community_core._resolve_banner_segments("아시ㅤ님", chain_36, size=36, bold=True)
        self.assertEqual("".join(str(v) for _, v, _ in filler_segs), "아시 님")

        # 4) Synthetic Twemoji + Discord custom emoji PNGs passed via emoji_images render cleanly in badge & subtitle
        def _make_solid_png(rgba: tuple[int, int, int, int]) -> bytes:
            buf = io.BytesIO()
            with Image.new("RGBA", (64, 64), rgba) as sq:
                sq.save(buf, format="PNG")
            return buf.getvalue()

        tw_png = _make_solid_png((0, 255, 128, 255))
        cu_png = _make_solid_png((255, 80, 0, 255))
        custom_tag = "<a:star:123456789012345678>"
        targets = community_core.extract_banner_emoji_fetch_targets([f"🌸 {custom_tag}"], max_items=10)
        target_keys = {k for k, _ in targets}
        self.assertIn("tw:1f338", target_keys)
        self.assertIn("custom:123456789012345678", target_keys)
        sprite_png = community_core.render_welcome_banner_png(
            "테스트 서버",
            "스프라이트",
            77,
            None,
            badge_text=f"WELCOME {custom_tag}",
            subtitle="🌸 환영합니다!",
            emoji_images={"tw:1f338": tw_png, "custom:123456789012345678": cu_png},
        )
        self.assertIsNotNone(sprite_png)
        with Image.open(io.BytesIO(sprite_png)) as im:
            rgb = im.convert("RGB")
            try:
                badge_crop = rgb.crop((232, 44, 600, 76))
                sub_crop = rgb.crop((232, 142, 400, 182))
                try:
                    b_raw = badge_crop.tobytes()
                    s_raw = sub_crop.tobytes()
                    has_orange = any(
                        b_raw[i] > 220 and 50 < b_raw[i + 1] < 120 and b_raw[i + 2] < 40
                        for i in range(0, len(b_raw), 3)
                    )
                    has_green = any(
                        s_raw[i] < 40 and s_raw[i + 1] > 220 and 90 < s_raw[i + 2] < 160
                        for i in range(0, len(s_raw), 3)
                    )
                    self.assertTrue(has_orange, "Custom emoji PNG was not rendered in badge")
                    self.assertTrue(has_green, "Twemoji PNG was not rendered in subtitle")
                finally:
                    badge_crop.close()
                    sub_crop.close()
            finally:
                rgb.close()

        # 5) Thai Sara Am (U+0E33) must NOT false-match NotoSansCJK under RAQM shaping
        water_segs = community_core._resolve_banner_segments("น้ำ", chain_36, size=36, bold=True)
        for kind, val, font_obj in water_segs:
            if kind == "text" and "ำ" in str(val):
                self.assertNotIn(
                    "NotoSansCJK",
                    str(getattr(font_obj, "path", "")),
                    f"RAQM false-positive matched NotoSansCJK for Thai Sara Am: {val!r}",
                )

        # 6) Minimal-font fallback environment (NanumGothic only, no fc-list, no emoji font)
        nanum_path = ROOT / "assets" / "fonts" / "NanumGothic-Bold.ttf"
        nanum_entry = community_core._load_truetype_with_probe(str(nanum_path), 36, 0)
        self.assertIsNotNone(nanum_entry)
        min_chain = [nanum_entry]
        with (
            mock.patch.object(community_core, "_get_banner_font_chain", return_value=min_chain),
            mock.patch.object(community_core, "_find_fontconfig_font_for_char", return_value=(None, None)),
            mock.patch.object(community_core, "_render_emoji_rgba_data", return_value=None),
        ):
            for sample, expect_sub in (("ꪖꪶꪗꪖ", "alya"), ("🅰🅱🅲", "ABC"), ("𐙚", "♡"), ("୨୧", "()")):
                segs = community_core._resolve_banner_segments(sample, min_chain, size=36, bold=True)
                resolved = "".join(str(v) for _, v, _ in segs)
                self.assertEqual(resolved, expect_sub, f"Tier-3 fallback mismatch for {sample!r}: {resolved!r}")

        # 6) _resolve_welcome_member_names prefers server nick > global_name > display_name > handle
        m_nick = types.SimpleNamespace(id=10, nick="서버별명", global_name="글로벌닉", display_name="서버별명", name="user_handle")
        self.assertEqual(community_cog._resolve_welcome_member_names(None, m_nick), ("서버별명", "user_handle"))

        m_global = types.SimpleNamespace(id=11, nick=None, global_name="글로벌닉", display_name="글로벌닉", name="user_handle2")
        self.assertEqual(community_cog._resolve_welcome_member_names(None, m_global), ("글로벌닉", "user_handle2"))

        fake_cached = types.SimpleNamespace(id=12, nick="캐시별명", global_name="글로벌", display_name="캐시별명", name="handle12")
        fake_guild = types.SimpleNamespace(get_member=lambda uid: fake_cached if uid == 12 else None)
        m_user_only = types.SimpleNamespace(id=12, display_name="글로벌", name="handle12")
        self.assertEqual(community_cog._resolve_welcome_member_names(fake_guild, m_user_only), ("캐시별명", "handle12"))


if __name__ == "__main__":
    unittest.main()
