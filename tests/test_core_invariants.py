"""Zero-network unit tests for core invariants across norosi modules."""
from __future__ import annotations
import asyncio
import copy
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import core  # noqa: E402
import economy_core  # noqa: E402
import fishing_core  # noqa: E402
import genshin_core  # noqa: E402
import hsr_core  # noqa: E402


class TestCoreInvariants(unittest.TestCase):
    def test_github_webhook_endpoint_and_delivery_failures(self):
        import asyncio
        import hashlib
        import hmac
        import json
        import os
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch
        import bot as bot_mod
        import cogs.logger as logger_cog

        self.assertEqual(
            logger_cog.build_github_webhook_endpoint("https://alerts.example.com/norosi/"),
            "https://alerts.example.com/norosi/api/github/webhook",
        )
        self.assertIsNone(logger_cog.build_github_webhook_endpoint("http://alerts.example.com"))
        self.assertIsNone(logger_cog.build_github_webhook_endpoint("https://127.0.0.1:10000"))
        self.assertIsNone(logger_cog.build_github_webhook_endpoint("https://localhost"))

        async def _run():
            secret = "test-webhook-secret"
            raw_body = json.dumps({"zen": "Keep it logically awesome.", "repository": {"full_name": "org/repo"}}).encode()
            signature = "sha256=" + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()

            def _request():
                return SimpleNamespace(
                    content_length=len(raw_body),
                    headers={"X-Hub-Signature-256": signature, "X-GitHub-Event": "ping"},
                    query={},
                    read=AsyncMock(return_value=raw_body),
                )

            bot = bot_mod.NorosiBot()
            with patch.dict(os.environ, {"GITHUB_WEBHOOK_SECRET": secret}), patch.object(
                core, "get_cached_data_ro", return_value={"github_webhook_configs": {}}
            ):
                no_targets = await bot.handle_github_webhook(_request())
            self.assertEqual(no_targets.status, 503)
            self.assertIn("No enabled GitHub notification channels", no_targets.text)

            configs = {"github_webhook_configs": {"100": {"channel_id": 42, "enabled": True}}}
            with (
                patch.dict(os.environ, {"GITHUB_WEBHOOK_SECRET": secret}),
                patch.object(core, "get_cached_data_ro", return_value=configs),
                patch.object(bot, "resolve_channel", new=AsyncMock(return_value=SimpleNamespace(id=42))),
                patch.object(core, "send_v2", new=AsyncMock(side_effect=RuntimeError("send failed"))),
            ):
                failed_delivery = await bot.handle_github_webhook(_request())
            self.assertEqual(failed_delivery.status, 502)
            self.assertEqual(json.loads(failed_delivery.text)["failed_channels"], 1)

            successful_send = AsyncMock()
            with (
                patch.dict(os.environ, {"GITHUB_WEBHOOK_SECRET": secret}),
                patch.object(core, "get_cached_data_ro", return_value=configs),
                patch.object(bot, "resolve_channel", new=AsyncMock(return_value=SimpleNamespace(id=42))),
                patch.object(core, "send_v2", new=successful_send),
            ):
                delivered = await bot.handle_github_webhook(_request())
            self.assertEqual(delivered.status, 200)
            self.assertEqual(json.loads(delivered.text)["dispatched_channels"], 1)

        asyncio.run(_run())

    def test_server_log_excluded_channels_normalize_and_filter_threads(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        import cogs.logger as logger_cog

        cfg = core.normalize_server_log_config({
            "excluded_channel_ids": [123, "456", "123", 0, "bad", -7, True],
        })
        self.assertEqual(cfg["excluded_channel_ids"], [123, 456])
        self.assertEqual(core.normalize_server_log_config({})["excluded_channel_ids"], [])

        cog = logger_cog.LoggerCog(bot=None)
        parent = SimpleNamespace(id=123)
        thread = SimpleNamespace(id=789, parent=parent)
        guild = SimpleNamespace(
            id=100,
            get_channel_or_thread=lambda channel_id: thread if channel_id == thread.id else None,
            get_channel=lambda _channel_id: None,
        )
        data = {"server_logs": {"100": cfg}}
        self.assertTrue(cog._is_configured_log_channel(guild, data, 123))
        self.assertTrue(cog._is_configured_log_channel(guild, data, thread.id))
        self.assertFalse(cog._is_configured_log_channel(guild, data, 999))

        selectable_channels = {
            channel_id: SimpleNamespace(
                id=channel_id,
                type=logger_cog.discord.ChannelType.text,
            )
            for channel_id in (123, 456)
        }
        settings_guild = SimpleNamespace(
            id=100,
            name="테스트 서버",
            get_channel=selectable_channels.get,
        )
        view = logger_cog.ServerLogHubView(settings_guild, cfg)
        excluded_select = view.excluded_channel_select
        self.assertIsNotNone(excluded_select)
        self.assertEqual(excluded_select.max_values, 25)
        self.assertEqual(
            [default.id for default in excluded_select.default_values],
            [123, 456],
        )

        async def _verify_multi_select_update():
            update = AsyncMock()
            view._mutate_cfg_and_refresh = update
            excluded_select._values = list(selectable_channels.values())
            await excluded_select.callback(SimpleNamespace())
            update.assert_awaited_once()
            updated_cfg = {}
            update.await_args.args[1](updated_cfg)
            self.assertEqual(updated_cfg["excluded_channel_ids"], [123, 456])

        asyncio.run(_verify_multi_select_update())

    def test_proseka_rarity_short_labels_never_show_5star(self):
        r4 = next(c for c in core.PROSEKA_KR_CARDS if c.get("rarity_type") == "rarity_4")
        rb = next(c for c in core.PROSEKA_KR_CARDS if c.get("rarity_type") == "rarity_birthday")
        r3 = next(c for c in core.PROSEKA_KR_CARDS if c.get("rarity_type") == "rarity_3")
        self.assertEqual(core.get_card_rarity_short_label(r4), "★4")
        self.assertEqual(core.get_card_rarity_short_label(rb), "🎀생일")
        self.assertEqual(core.get_card_rarity_short_label(r3), "★3")

    def test_builtin_forecast_events_normalized(self):
        self.assertGreaterEqual(len(core.BUILTIN_FORECAST_EVENTS), 17)
        valid_attrs = {"🌿퓨어", "🌸큐트", "🧡해피", "🌙미스테리어스", "❄️쿨"}
        by_id = {ev["id"]: ev for ev in core.BUILTIN_FORECAST_EVENTS}
        self.assertTrue(by_id[200]["is_fes"])
        for ev in core.BUILTIN_FORECAST_EVENTS:
            self.assertIn(ev["attribute"], valid_attrs)
            self.assertNotIn("나이트코드에서", ev["unit"])
            self.assertNotIn(" / ", ev["theme_song"])

    def test_economy_unified_stats_separates_birthday_and_uses_deck_fallback(self):
        r4 = next(c for c in core.PROSEKA_KR_CARDS if c.get("rarity_type") == "rarity_4")
        rb = next(c for c in core.PROSEKA_KR_CARDS if c.get("rarity_type") == "rarity_birthday")
        mock_data = {
            "users": {"999": {"name": "tester", "crystals": 500}},
            "gacha_users": {
                core.GLOBAL_GACHA_BUCKET: {
                    "999": {
                        "cards": {
                            str(r4["id"]): dict(r4, count=1, level=1, master_rank=0),
                            str(rb["id"]): dict(rb, count=1, level=1, master_rank=0),
                        },
                        "deck": [str(r4["id"]), str(rb["id"])],
                    }
                }
            },
        }
        stats = economy_core.collect_user_unified_stats(mock_data, 123, 999, "tester")
        self.assertEqual(stats["sekai"]["star4_count"], 1)
        self.assertEqual(stats["sekai"]["bday_count"], 1)
        self.assertGreater(stats["sekai"]["deck_power"], 0)

    def test_delete_all_user_and_guild_data_cleans_nested_keys(self):
        mem_store = {
            "user_profiles": {"42": {"name": "u"}},
            "user_todos": {"42": {"history": {}}},
            "fishing_users": {"100": {"42": {"gold": 10}, "99": {"gold": 20}}},
            "life_users": {"100": {"42": {"farm": {}}}},
            "other_life_users": {"100": {"42": {"endings": []}}},
            "gacha_users": {core.GLOBAL_GACHA_BUCKET: {"42": {"cards": {}}, "99": {"cards": {"1": {"id": 1}}}}},
            "gacha_hall_of_fame": {core.GLOBAL_GACHA_BUCKET: {"top_records": []}},
            "genshin_hall_of_fame": {core.GLOBAL_GACHA_BUCKET: {"top_records": []}},
            "hsr_hall_of_fame": {core.GLOBAL_GACHA_BUCKET: {"top_records": []}},
            "fishing_boss_raids": {"100": {"boss": {}}},
            "fishing_records": {"100": {"max_cm": {}}},
            "github_webhook_configs": {"100": {"channel_id": 1}},
        }
        orig_load = core.load_data
        orig_save = core.save_data
        try:
            core.load_data = lambda: copy.deepcopy(mem_store)

            def _fake_save(d):
                mem_store.clear()
                mem_store.update(copy.deepcopy(d))

            core.save_data = _fake_save

            u_res = core.delete_all_user_data("42")
            self.assertNotIn("42", mem_store["user_profiles"])
            self.assertNotIn("42", mem_store["user_todos"])
            self.assertNotIn("42", mem_store["fishing_users"]["100"])
            self.assertIn("99", mem_store["fishing_users"]["100"])
            self.assertNotIn("42", mem_store["life_users"]["100"])
            self.assertNotIn("42", mem_store["other_life_users"]["100"])
            self.assertNotIn("42", mem_store["gacha_users"][core.GLOBAL_GACHA_BUCKET])
            self.assertIn("99", mem_store["gacha_users"][core.GLOBAL_GACHA_BUCKET])
            self.assertTrue(len(u_res["removed_sections"]) >= 5)

            g_res = core.delete_all_guild_data("100")
            for k in (
                "fishing_users",
                "life_users",
                "other_life_users",
                "fishing_boss_raids",
                "fishing_records",
                "github_webhook_configs",
            ):
                self.assertNotIn("100", mem_store[k], f"Guild 100 was not deleted from {k}")
            # 전 서버 통합 가챠 데이터는 서버 삭제 시 보존되어야 함
            self.assertIn("99", mem_store["gacha_users"][core.GLOBAL_GACHA_BUCKET])
            self.assertIn(core.GLOBAL_GACHA_BUCKET, mem_store["gacha_hall_of_fame"])
            self.assertTrue(len(g_res["removed_sections"]) >= 6)
        finally:
            core.load_data = orig_load
            core.save_data = orig_save

    def test_banner_keys_and_cache_bounds(self):
        self.assertIn("lc", hsr_core.HSR_BANNER_CONFIGS)
        self.assertIn("weapon", genshin_core.GENSHIN_BANNER_CONFIGS)
        self.assertGreaterEqual(len(economy_core.BADGE_CATALOG), 13)
        self.assertIsInstance(fishing_core.FISHING_CAST_COOLDOWN, dict)
        self.assertGreaterEqual(len(fishing_core.FISH_SPECIES_DB), 36000)
        self.assertIn("json.gz", fishing_core.FISH_DB_SOURCE)

    def test_reset_dday_and_music_data_isolated_per_guild(self):
        mem_store = {
            "ddays": {
                "100::exam": {"guild_id": 100, "name": "exam"},
                "200::trip": {"guild_id": 200, "name": "trip"},
            },
            "guild_settings": {
                "100": {"dday_alert_channel_id": 1, "other_setting": True},
                "200": {"dday_alert_channel_id": 2},
            },
            "guild_music_prefs": {"100": {"genre": "pop"}, "200": {"genre": "rock"}},
            "music_schedules": [{"guild_id": 100, "time": "08:00"}, {"guild_id": 200, "time": "09:00"}],
        }
        orig_load, orig_save = core.load_data, core.save_data
        try:
            core.load_data = lambda: copy.deepcopy(mem_store)
            core.save_data = lambda d: (mem_store.clear(), mem_store.update(copy.deepcopy(d)))
            core.reset_dday_and_music_data(guild_id=100)
            self.assertNotIn("100::exam", mem_store["ddays"])
            self.assertIn("200::trip", mem_store["ddays"])
            self.assertNotIn("dday_alert_channel_id", mem_store["guild_settings"]["100"])
            self.assertTrue(mem_store["guild_settings"]["100"]["other_setting"])
            self.assertEqual(mem_store["guild_settings"]["200"]["dday_alert_channel_id"], 2)
            self.assertNotIn("100", mem_store["guild_music_prefs"])
            self.assertIn("200", mem_store["guild_music_prefs"])
            self.assertEqual(len(mem_store["music_schedules"]), 1)
            self.assertEqual(mem_store["music_schedules"][0]["guild_id"], 200)
        finally:
            core.load_data, core.save_data = orig_load, orig_save

    def test_user_update_notice_humanizes_changelog(self):
        import version_info
        import re

        sample = version_info.VERSION_HISTORY[:2]
        self.assertTrue(isinstance(sample[0].get("user_notes"), dict))
        # Ensure user_notes never leak .py filenames
        for section in sample[0]["user_notes"].values():
            for line in section:
                self.assertIsNone(re.search(r"\b\w+\.py\b", line), f"Raw .py filename in user_notes: {line}")

    def test_local_db_backup_auto_recovery(self):
        import json
        import tempfile

        orig_data_file = core.DATA_FILE
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
                fake_db = pathlib.Path(tmpdir) / "ddays_data.json"
                fake_bak1 = pathlib.Path(tmpdir) / "ddays_data.json.bak.1"
                fake_db.write_text("{corrupted_json!!!", encoding="utf-8")
                fake_bak1.write_text(json.dumps({"users": {"7": {"name": "recovered"}}}), encoding="utf-8")
                core.DATA_FILE = str(fake_db)
                recovered = core._load_local_file_safely()
                self.assertIsInstance(recovered, dict)
                self.assertEqual(recovered.get("user_profiles", {}).get("7", {}).get("name") or recovered.get("users", {}).get("7", {}).get("name"), "recovered")
        finally:
            core.flush_and_wait_persist(timeout=3.0)
            core.DATA_FILE = orig_data_file

    def test_sns_shared_session_and_music_player_cleanup(self):
        import asyncio
        import sns_embed_core
        import cogs.music as music_cog_mod

        # Verify close_http_session safely handles None/closed state
        asyncio.run(sns_embed_core.close_http_session())
        self.assertIsNone(sns_embed_core._SHARED_SNS_SESSION)

        # Verify cleanup_guild_voice_player removes dummy player cleanly
        class _DummyPlayer:
            _stop_requested = False
            stay_247 = True
            _sleep_task = None

        music_cog_mod._VOICE_PLAYERS[999888777] = _DummyPlayer()
        music_cog_mod.cleanup_guild_voice_player(999888777)
        self.assertNotIn(999888777, music_cog_mod._VOICE_PLAYERS)

    def test_fishing_cast_session_bound(self):
        import cogs.fishing as fishing_mod

        orig = dict(fishing_mod._ACTIVE_CASTS)
        try:
            fishing_mod._ACTIVE_CASTS.clear()
            for uid in range(2005):
                fishing_mod._get_or_create_cast_session(1, uid)
            self.assertLessEqual(len(fishing_mod._ACTIVE_CASTS), 2000)
        finally:
            fishing_mod._ACTIVE_CASTS.clear()
            fishing_mod._ACTIVE_CASTS.update(orig)

    def test_pooled_requests_proxy_shared_across_cores(self):
        import genshin_core
        import hsr_core

        self.assertIs(genshin_core.requests, core.requests)
        self.assertIs(hsr_core.requests, core.requests)
        if hasattr(core.requests, "_session"):
            s1 = core.requests._session()
            s2 = core.requests._session()
            self.assertIs(s1, s2)

    def test_community_link_transform_strips_tracking_params(self):
        import community_core

        cfg = community_core.get_link_preview_config({}, 12345)
        cfg["enabled"] = True
        items = community_core.extract_and_transform_urls(
            "https://x.com/testuser/status/1234567890?s=20&t=abcdef",
            cfg,
        )
        self.assertTrue(len(items) >= 1)
        cleaned = items[0].get("cleaned_url", "")
        self.assertNotIn("s=20", cleaned)
        self.assertNotIn("t=abcdef", cleaned)

    def test_ticket_and_life_core_invariants(self):
        import ticket_core
        import life_core
        import other_life_endings

        fake_data = {}
        t_cfg = ticket_core.get_ticket_config(100, data=fake_data)
        self.assertIsInstance(t_cfg, dict)
        self.assertEqual(ticket_core.count_user_open_tickets(100, 200, data=fake_data), 0)

        l_user = life_core.ensure_life_user(fake_data, 100, 200, "테스터")
        self.assertIsInstance(l_user, dict)
        self.assertIn("plots", l_user)

        endings = other_life_endings.ENDINGS
        self.assertGreaterEqual(len(endings), 1000)

    def test_select_unannounced_update_entries(self):
        import bot as bot_mod

        entries = [
            {"commit": "aaa1111", "user_notes": {"fixed": ["최신 수정"]}},
            {"commit": "bbb2222", "user_notes": {"added": ["이전 추가"]}},
            {"commit": "ccc3333", "user_notes": {"changed": ["더 이전 변경"]}},
            {"commit": "ddd4444", "fixed": ["과거 기록"]},
        ]
        # 1) 공지 이력이 전혀 없으면 user_notes가 있는 최근 연속 항목 모두 포함
        first_pick = bot_mod.select_unannounced_update_entries(entries, last_announced_commit="")
        self.assertEqual([e["commit"] for e in first_pick], ["aaa1111", "bbb2222", "ccc3333"])

        # 2) ccc3333까지 공지했다면 그 이후 쌓인 aaa1111, bbb2222 2건 포함
        delta_pick = bot_mod.select_unannounced_update_entries(entries, last_announced_commit="ccc3333")
        self.assertEqual([e["commit"] for e in delta_pick], ["aaa1111", "bbb2222"])

        # 3) 이미 최신(aaa1111)까지 공지했다면 최신 1건 반환
        repeat_pick = bot_mod.select_unannounced_update_entries(entries, last_announced_commit="aaa1111")
        self.assertEqual([e["commit"] for e in repeat_pick], ["aaa1111"])

        # 4) 숫자를 직접 지정하면 해당 개수 반환
        explicit_pick = bot_mod.select_unannounced_update_entries(entries, last_announced_commit="aaa1111", explicit_count=2)
        self.assertEqual([e["commit"] for e in explicit_pick], ["aaa1111", "bbb2222"])

    def test_ux_safety_confirm_views_and_guards(self):
        import cogs.tickets as tickets_mod
        import cogs.stats as stats_mod

        self.assertTrue(hasattr(tickets_mod, "TicketDeleteConfirmView"))
        self.assertTrue(hasattr(stats_mod.UserProfileInspectView, "interaction_check"))
        fake_tok = ".".join(["M" * 24, "AbCdEf", "x" * 28])
        masked = core.redact_secrets(f"token={fake_tok}")
        self.assertNotIn("AbCdEf", masked)

    def test_custom_update_notice_edit_and_split(self):
        import tempfile
        import bot as bot_mod

        orig_data_file = core.DATA_FILE
        orig_cache = core._DATA_CACHE
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
                core.DATA_FILE = str(pathlib.Path(tmpdir) / "ddays_data.json")
                core._DATA_CACHE = None
                bot_mod._save_custom_update_notice_sync("## 커스텀 공지\n- 직접 수정함", "abc1234")
                self.assertEqual(bot_mod._get_custom_update_notice_sync("abc1234"), "## 커스텀 공지\n- 직접 수정함")
                # 새 커밋이 올라오면 이전 커스텀 초안은 자동 만료
                self.assertEqual(bot_mod._get_custom_update_notice_sync("fff9999"), "")
                bot_mod._clear_custom_update_notice_sync()
                self.assertEqual(bot_mod._get_custom_update_notice_sync("abc1234"), "")

                # 버전별 개별 저장/조회/초기화 검증
                bot_mod._save_version_custom_notice_sync("d40c851", "## d40c851 전용 공지", "fff9999")
                self.assertEqual(bot_mod._get_version_custom_notice_sync("d40c851", "fff9999"), "## d40c851 전용 공지")
                self.assertIn("d40c851", bot_mod._get_all_version_custom_keys_sync())
                bot_mod._clear_version_custom_notice_sync("d40c851")
                self.assertEqual(bot_mod._get_version_custom_notice_sync("d40c851", "fff9999"), "")
        finally:
            core.flush_and_wait_persist(timeout=3.0)
            core.DATA_FILE = orig_data_file
            core._DATA_CACHE = orig_cache

        found = bot_mod._find_version_entry_by_sha([{"commit": "d40c851", "title": "t"}], "d40c")
        self.assertIsNotNone(found)
        self.assertEqual(found["commit"], "d40c851")

        chunks = bot_mod._split_notice_chunks("\n".join(f"- line {i}" for i in range(400)), limit=500)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c) <= 500 for c in chunks))

    def test_safeview_confirm_lock_and_response_redaction(self):
        import asyncio
        from types import SimpleNamespace
        import cogs.genshin as genshin_cog
        import cogs.hsr as hsr_cog

        self.assertTrue(hasattr(genshin_cog, "GenshinPokedexSearchModal"))
        self.assertTrue(hasattr(hsr_cog, "HSRPokedexSearchModal"))

        sent_messages: list[tuple[str, bool]] = []

        class _FakeResponse:
            def is_done(self):
                return False

            async def send_message(self, content="", ephemeral=False, **_kwargs):
                sent_messages.append((str(content), bool(ephemeral)))
                return None

        fake_inter = SimpleNamespace(
            user=SimpleNamespace(id=12345),
            response=_FakeResponse(),
            followup=SimpleNamespace(send=lambda *a, **kw: None),
        )

        async def _run():
            view = core.SafeView(timeout=60)
            lock1 = view.get_action_lock()
            lock2 = view.get_action_lock()
            self.assertIs(lock1, lock2)
            self.assertIsInstance(lock1, asyncio.Lock)

            # 1차 클릭 -> 경고 후 False
            ok1 = await view.confirm_destructive_action(fake_inter, "del_test", "⚠️ 정말 삭제할까요?")
            self.assertFalse(ok1)
            self.assertEqual(len(sent_messages), 1)
            self.assertTrue(sent_messages[0][1])

            # 2차 클릭(15초 이내) -> True
            ok2 = await view.confirm_destructive_action(fake_inter, "del_test", "⚠️ 정말 삭제할까요?")
            self.assertTrue(ok2)

            # 2차 통과 후 다시 클릭 -> 재확인 필요(False)
            ok3 = await view.confirm_destructive_action(fake_inter, "del_test", "⚠️ 정말 삭제할까요?")
            self.assertFalse(ok3)

            # safe_send_response 자동 마스킹 검증
            fake_tok = ".".join(["N" * 24, "XyZaBc", "z" * 28])
            await core.safe_send_response(fake_inter, f"secret={fake_tok}", ephemeral=True)
            self.assertNotIn("XyZaBc", sent_messages[-1][0])

        asyncio.run(_run())

    def test_ui_no_duplicate_emojis_and_roles_safe_fetch(self):
        import ast
        import asyncio
        from types import SimpleNamespace
        import cogs.roles as roles_cog

        # 1) 모든 .py 파일의 버튼/SelectOption에 label 선두 이모지 + emoji= 중복 지정이 없는지 회귀 검증
        dup_hits = []
        for py_path in sorted(ROOT.rglob("*.py")):
            if ".git" in py_path.parts or "__pycache__" in py_path.parts:
                continue
            tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    fn = node.func.attr if isinstance(node.func, ast.Attribute) else (node.func.id if isinstance(node.func, ast.Name) else "")
                    if fn in ("button", "Button", "SelectOption"):
                        kws = {kw.arg: kw.value for kw in node.keywords if kw.arg}
                        lbl = kws.get("label")
                        emo = kws.get("emoji")
                        if (
                            isinstance(lbl, ast.Constant)
                            and isinstance(lbl.value, str)
                            and isinstance(emo, ast.Constant)
                            and isinstance(emo.value, str)
                            and emo.value
                            and lbl.value.startswith(emo.value)
                        ):
                            dup_hits.append(f"{py_path.relative_to(ROOT)}:{node.lineno}")
        self.assertEqual(dup_hits, [], f"Duplicate button/select emojis found: {dup_hits}")

        # 2) 일일 미션 패스 힌트가 삭제된 슬래시 대신 /설정 안내를 사용하는지 검증
        st = economy_core.collect_user_unified_stats({}, 1, 2, "tester")
        for m in st["daily_mission_pass"]["missions"]:
            self.assertIn("/설정", m["hint"])

        # 3) roles._safe_get_bot_member가 fetch_member 예외 시 크래시 없이 None을 반환하는지 검증
        class _FailGuild:
            me = None

            async def fetch_member(self, _uid):
                raise RuntimeError("transient network error")

        async def _check():
            res = await roles_cog._safe_get_bot_member(_FailGuild(), SimpleNamespace(id=123))
            self.assertIsNone(res)

        asyncio.run(_check())

    def test_feature_pack_2_3_4_core_invariants(self):
        import tempfile
        import other_life_core as olc
        import routine_core as rc
        import bot as bot_mod

        orig_data_file = core.DATA_FILE
        orig_cache = core._DATA_CACHE
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
                core.DATA_FILE = str(pathlib.Path(tmpdir) / "ddays_data.json")
                core._DATA_CACHE = None

                # 1) 3대 가챠 성적표 & 프로필 카드 커스텀
                ok_c, _ = economy_core.set_profile_card_custom(7001, bg_hex="#FF7EB6", primary_game="genshin", user_name="테스터")
                self.assertTrue(ok_c)
                bad_c, _ = economy_core.set_profile_card_custom(7001, bg_hex="NOTHEX")
                self.assertFalse(bad_c)
                d = core.load_data()
                st = economy_core.collect_user_unified_stats(d, 100, 7001, "테스터")
                self.assertEqual(st["custom_bg_hex"], "#FF7EB6")
                self.assertEqual(st["primary_game"], "genshin")
                rep = economy_core.build_gacha_report_stats(d, 100, 7001, "테스터")
                self.assertEqual(rep["total_pulls"], 0)
                self.assertIn("sekai", rep)

                # 2) 낚시 도감 완성 보상
                f_ms = fishing_core.get_fishing_pokedex_milestone_status(100, 7001, "테스터")
                self.assertEqual(f_ms["total_count"], len(fishing_core.FISHING_POKEDEX_MILESTONES))
                self.assertEqual(f_ms["claimable_count"], 0)

                # 3) 타인의 삶 시드 공유 결정성 & 시즌 도전과제
                ok1, _, u1 = olc.start_new_life(100, 7001, "A", seed_code="TESTSEED99")
                ok2, _, u2 = olc.start_new_life(100, 7002, "B", seed_code="TESTSEED99")
                self.assertTrue(ok1 and ok2)
                self.assertEqual(u1["active_life"]["name"], u2["active_life"]["name"])
                self.assertEqual(u1["active_life"]["origin_id"], u2["active_life"]["origin_id"])
                self.assertEqual(u1["active_life"]["hometown"], u2["active_life"]["hometown"])
                ch_st = olc.get_season_challenge_status(100, 7001, "A")
                self.assertEqual(ch_st["total_count"], len(olc.SEASON_CHALLENGES))

                # 4) 파티 미니게임 4종 (OX · 숫자야구 · 라이어 · 빙고)
                ox_q = rc.pick_ox_question()
                self.assertIn("question", ox_q)
                cat, word = rc.pick_liar_round()
                self.assertTrue(cat and word)
                sec = rc.generate_baseball_secret(3)
                self.assertEqual(len(sec), 3)
                ok_b, _, s_cnt, _ = rc.evaluate_baseball_guess(sec, sec)
                self.assertTrue(ok_b and s_cnt == 3)
                brd = rc.generate_bingo_board(3)
                self.assertEqual(rc.count_bingo_lines(brd, set(brd[:3]), 3), 1)

                # 5) 통합 개인 알림 설정 & 반복 할 일 자동 주입
                ok_n, state_after, prefs = core.toggle_user_personal_notify_pref(7001, "birthday", "테스터")
                self.assertTrue(ok_n and state_after is False)
                self.assertFalse(prefs["birthday"])
                ok_rt, _, rec_list = core.add_user_recurring_todo(7001, "매일 물 2L 마시기", "daily", "테스터")
                self.assertTrue(ok_rt and len(rec_list) == 1)
                d2 = core.load_data()
                tasks = d2["user_profiles"]["7001"]["todo"]["tasks"]
                self.assertTrue(any(t.get("title") == "매일 물 2L 마시기" for t in tasks))

                # 6) 서버별 공지 채널 & 봇주 운영 리포트
                bot_mod._set_update_notice_channel_sync(100, 55555)
                self.assertEqual(bot_mod._get_all_update_notice_channels_sync().get("100"), 55555)
                bot_mod._set_update_notice_channel_sync(100, None)
                self.assertNotIn("100", bot_mod._get_all_update_notice_channels_sync())
                core.record_feature_usage("/설정", 7001)
                core.record_runtime_error()
                ops = core.build_owner_ops_report(d2, bot_guilds=[])
                self.assertGreaterEqual(ops["active_users_7d"], 1)
                self.assertGreaterEqual(ops["errors_7d"], 1)
                self.assertTrue(any(k == "/설정" for k, _ in ops["top_features"]))
        finally:
            core.flush_and_wait_persist(timeout=3.0)
            core.DATA_FILE = orig_data_file
            core._DATA_CACHE = orig_cache

    def test_full_audit_bugfix_regressions(self):
        import datetime
        import tempfile
        import time
        import community_core
        import life_core
        import routine_core
        from cogs.help import _parse_settings_path_to_tab_page

        orig_data_file = core.DATA_FILE
        orig_cache = core._DATA_CACHE
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
                core.DATA_FILE = str(pathlib.Path(tmpdir) / "ddays_data.json")
                core._DATA_CACHE = None

                # 1) 하드코어 스터디 보라잔디(🟪) 메타데이터 보존 검증
                d = core.load_data()
                prof = core.ensure_user_profile(d, "8001", "스터디유저")
                todo = core.ensure_user_todo_today(prof)
                today = core.get_today_str()
                todo["history"][today]["hardcore_completed"] = True
                todo["history"][today]["hardcore_mins"] = 100
                todo["history"][today]["hardcore_topic"] = "알고리즘"
                core.sync_todo_history_today(todo)
                core.ensure_user_todo_today(prof)
                grass_bar, grass_det = core.get_todo_galaxy_grass(prof)
                self.assertIn("🟪", grass_bar)
                self.assertIn("하드코어 100분 완주", grass_det)

                # 2) 개인 농장 비료 즉시 완료(무한 파밍) 차단 검증
                d["fishing_users"] = {"100": {"8001": {"gold": 5000}}}
                prof["crystals"] = 1000
                core.save_data(d)
                ok_buy, _ = life_core.buy_seed(100, 8001, "crystal_berry", 1, currency="crystal", user_name="스터디유저")
                self.assertTrue(ok_buy)
                ok_plant, _ = life_core.plant_crop(100, 8001, "crystal_berry", user_name="스터디유저")
                self.assertTrue(ok_plant)
                ok_fert, _ = life_core.fertilize_plot(100, 8001, user_name="스터디유저")
                self.assertTrue(ok_fert)
                d_after_fert = core.load_data()
                ready_at = d_after_fert["life_users"]["100"]["8001"]["plots"][0]["ready_at"]
                self.assertGreater(ready_at, time.time() + 120)

                # 3) 출석 시 생활 보너스(공동농장/펫/요리) 반영 검증
                gf = life_core.ensure_guild_farm(d_after_fert, 100)
                gf["exp"] = 50
                core.save_data(d_after_fert)
                att_res = core.process_user_attendance(100, "테스트서버", 8001, "스터디유저")
                self.assertFalse(att_res["already_checked"])
                self.assertGreater(att_res.get("life_bonus", 0), 0)

                # 4) 가챠 성적표 천장·배지 키 & <10회 측정 대기 등급 검증
                d_g = core.load_data()
                d_g["gacha_users"] = {core.GLOBAL_GACHA_BUCKET: {"8001": {"total_pulls": 5, "gacha_badges": 42, "cards": {}}}}
                d_g["genshin_users"] = {core.GLOBAL_GACHA_BUCKET: {"8001": {"total_pulls": 15, "artifact_pulls": 10, "pity_char": 67, "items": {}}}}
                d_g["hsr_users"] = {core.GLOBAL_GACHA_BUCKET: {"8001": {"total_pulls": 5, "pity_char": 33, "items": {}}}}
                rep = economy_core.build_gacha_report_stats(d_g, 100, 8001, "스터디유저")
                self.assertEqual(rep["sekai"]["pity_badges"], 42)
                self.assertEqual(rep["genshin"]["pity_cur"], 67)
                self.assertEqual(rep["genshin"]["pulls"], 5)
                self.assertEqual(rep["hsr"]["pity_cur"], 33)
                self.assertIn("측정 대기", rep["overall_grade"])

                # 5) 낚시 미보유 그물 강화 차단 & 도감 마일스톤 칭호 owned_titles 해금 검증
                ok_net, _, _ = fishing_core.enhance_fishing_gear(100, 8001, "net")
                self.assertFalse(ok_net)
                d_f = core.load_data()
                fu = fishing_core.ensure_fishing_user(d_f, 100, 8001, "스터디유저")
                for sp_id in list(fishing_core.FISH_BY_ID.keys())[:12]:
                    fu["pokedex"][sp_id] = {"count": 1, "max_cm": 30.0}
                core.save_data(d_f)
                ok_ms, _, newly_ms = fishing_core.claim_fishing_pokedex_milestones(100, 8001, "스터디유저")
                self.assertTrue(ok_ms and any(m["id"] == "all_10" for m in newly_ms))
                d_f2 = core.load_data()
                self.assertIn("fishing_ms_all_10", d_f2["user_profiles"]["8001"]["owned_titles"])

                # 6) 카운트다운 한국어 시각 파서('오후 9시', '내일 9시') & 숫자 야구 유니코드 숫자 차단
                base_dt = datetime.datetime(2026, 12, 2, 10, 0, tzinfo=core.KST)
                ts_pm9 = community_core.parse_countdown_time_spec("오후 9시", now_dt=base_dt)
                self.assertEqual(ts_pm9, int(datetime.datetime(2026, 12, 2, 21, 0, tzinfo=core.KST).timestamp()))
                ts_tom9 = community_core.parse_countdown_time_spec("내일 9시", now_dt=base_dt)
                self.assertEqual(ts_tom9, int(datetime.datetime(2026, 12, 3, 9, 0, tzinfo=core.KST).timestamp()))
                ok_uni, _, _, _ = routine_core.evaluate_baseball_guess("123", "１２３")
                self.assertFalse(ok_uni)

                # 7) 도움말 경로 파서 검증
                self.assertEqual(_parse_settings_path_to_tab_page("⚙️ /설정 홈 (일반·고급·미니게임·개인)"), ("home", 0))
                self.assertEqual(_parse_settings_path_to_tab_page("🏠 홈 빠른 실행 > 📜 이용약관 · 개인정보 처리방침"), ("home", 0))
                self.assertEqual(_parse_settings_path_to_tab_page("⚙️ 고급 3p/4p > 🐙 GitHub 연동"), ("advanced", 3))
        finally:
            core.flush_and_wait_persist(timeout=3.0)
            core.DATA_FILE = orig_data_file
            core._DATA_CACHE = orig_cache

    def test_content_accuracy_invariants(self):
        import genshin_core
        import hsr_core
        import routine_core
        import cogs.help as help_cog

        # 1) 원신 공식 한국어 용어 검증 (별빛 포착 · 신의 궤도 · 앰버)
        self.assertIn("별빛 포착", genshin_core.GENSHIN_BANNER_CONFIGS["char1"]["desc"])
        self.assertIn("신의 궤도", genshin_core.GENSHIN_BANNER_CONFIGS["weapon"]["desc"])
        self.assertIn("앰버", genshin_core.GENSHIN_BANNER_CONFIGS["standard"]["desc"])

        # 2) 스타레일 공식 한국어 배너명 및 6개월 상점 로테이션 검증
        self.assertIn("세월의 응고", hsr_core.HSR_BANNER_CONFIGS["lc"]["name"])
        self.assertEqual(hsr_core.HSR_STARLIGHT_CHAR_ROTATION[0], ("1001", "1202"))  # 1·7월 Mar.7th · 정운
        self.assertEqual(hsr_core.HSR_STARLIGHT_CHAR_ROTATION[1], ("1109", "1106"))  # 2·8월 후크 · 페라
        self.assertEqual(hsr_core.HSR_STARLIGHT_CHAR_ROTATION[2], ("1206", "1201"))  # 3·9월 소상 · 청작
        self.assertEqual(hsr_core.HSR_STARLIGHT_CHAR_ROTATION[3], ("1009", "1008"))  # 4·10월 아스타 · 아를란
        self.assertEqual(hsr_core.HSR_STARLIGHT_CHAR_ROTATION[4], ("1002", "1103"))  # 5·11월 단항 · 서벌
        self.assertEqual(hsr_core.HSR_STARLIGHT_CHAR_ROTATION[5], ("1105", "1108"))  # 6·12월 나타샤 · 삼포

        # 3) 프로세카 라이브 악곡 MASTER 레벨 & BPM 정합성
        songs = {s["id"]: s for s in core.PROSEKA_LIVE_SONGS}
        self.assertEqual((songs["stella"]["level"], songs["stella"]["bpm"]), (30, 196))
        self.assertEqual((songs["senbonzakura"]["level"], songs["senbonzakura"]["bpm"]), (32, 154))
        self.assertEqual((songs["shoushitsu"]["level"], songs["shoushitsu"]["bpm"]), (35, 240))

        # 4) 낚시 겨울 제철 감성돔 & 갑오징어 설명 중복어 제거 검증
        self.assertIn("sea_black_seabream", fishing_core.SEASONS_META["winter"]["species_ids"])
        self.assertIn("감성돔", fishing_core.SEASONS_META["winter"]["keywords"])
        self.assertNotIn("묵직하게 끌려오는 묵직한", fishing_core.FISH_BY_ID["sea_cuttlefish"]["desc"])

        # 5) 초성 퀴즈 및 도움말 핵심 경로 정합성
        words = [w for _, w in routine_core.CHOSUNG_WORDS]
        self.assertIn("신의 궤도", words)
        self.assertIn("돈가스", words)
        self.assertNotIn("운명의 궤도", words)
        self.assertNotIn("김밥천국", words)

        help_by_name = {it["name"]: it for it in help_cog.COMMAND_CATALOG}
        self.assertIn("👤 개인 1p", help_by_name["📊 3대 가챠 성적표 & 🎨 카드 커스텀"]["settings_path"])
        self.assertIn("👤 개인 3p", help_by_name["🔁 반복 할 일 루틴 & 🔔 개인 알림 설정"]["settings_path"])
        self.assertIn("👤 개인 4p", help_by_name["🎟️ 주간 무료 행운 추첨"]["settings_path"])

    def test_profile_lookup_fixes(self):
        import datetime
        import tempfile
        from types import SimpleNamespace
        import cogs.stats as stats_cog
        import cogs.genshin as genshin_cog
        import cogs.hsr as hsr_cog
        import cogs.fishing as fishing_cog

        # 1) build_user_profile_embed: 대표 역할 이름(원문 <@& 미노출), 문자열 생일, 실시간 메시지 보너스, 생일 카드 집계
        fake_avatar = SimpleNamespace(url="https://cdn.discordapp.com/embed/avatars/0.png")
        fake_role_top = SimpleNamespace(name="세카이 마스터", mention="<@&999999>")
        fake_role_ev = SimpleNamespace(name="@everyone", mention="@everyone")
        fake_perms = SimpleNamespace(
            administrator=False, manage_guild=False, manage_channels=False,
            manage_messages=False, ban_members=False, kick_members=False,
        )
        fake_target = SimpleNamespace(
            id=9001,
            name="miku_fan",
            display_name="미쿠팬",
            mention="<@9001>",
            bot=False,
            color=None,
            created_at=datetime.datetime(2024, 1, 1, 0, 0, tzinfo=datetime.timezone.utc),
            joined_at=datetime.datetime(2025, 1, 1, 0, 0, tzinfo=datetime.timezone.utc),
            premium_since=None,
            roles=[fake_role_ev, fake_role_top],
            guild_permissions=fake_perms,
            display_avatar=fake_avatar,
        )
        # isinstance(target, discord.Member) 우회 없이도 동작하도록 기본 경로 + 역할/생일/실시간 채팅 검증
        fake_inter = SimpleNamespace(
            guild=None,
            guild_id=100,
            user=SimpleNamespace(display_name="요청자"),
        )
        sample_data = {
            "user_profiles": {"9001": {"crystals": 1200, "oshi": "하츠네 미쿠"}},
            "guild_attendance": {"100": {"9001": {"total_days": 5, "streak": 3}}},
            "gacha_users": {
                core.GLOBAL_GACHA_BUCKET: {
                    "9001": {
                        "cards": {
                            "101": {"id": 101, "star_num": 4, "rarity_type": "rarity_4"},
                            "102": {"id": 102, "star_num": 3, "rarity_type": "rarity_birthday"},
                        }
                    }
                }
            },
            "server_stats": {"100": {"active_users": {"9001": 10}}},
            "birthdays": {"9001": {"month": "3", "day": "9"}},
        }
        emb = stats_cog.build_user_profile_embed(fake_inter, fake_target, sample_data, live_msg_bonus=7)
        role_field = next(f for f in emb.fields if "보유 역할 정보" in f.name)
        self.assertNotIn("<@&", role_field.name)
        act_field = next(f for f in emb.fields if "세카이 & 서버 활동 지표" in f.name)
        self.assertIn("17회", act_field.value)
        self.assertIn("03월 09일", act_field.value)
        self.assertIn("★4·생일 `2종`", act_field.value)

        # 2) 다중 서버 환경 프로세카 5인 덱 조회(서버별 덱 우선)
        d_multi = {
            "user_profiles": {"9001": {"deck": ["99999"]}},
            "gacha_users": {
                core.GLOBAL_GACHA_BUCKET: {
                    "9001": {
                        "deck": [501],
                        "cards": {
                            "501": {
                                "id": 501,
                                "char_name": "하츠네 미쿠",
                                "prefix": "테스트",
                                "rarity_label": "★4",
                                "rarity_type": "rarity_4",
                                "star_num": 4,
                                "level": 60,
                            }
                        },
                    }
                }
            },
        }
        st_uni = economy_core.collect_user_unified_stats(d_multi, 100, 9001, "미쿠팬")
        self.assertGreater(st_uni["sekai"]["deck_power"], 0)

        # 3) 원신/스타레일 프로필 빈 이미지 URL 방어 및 정확 일치 우선 탐색
        u_gi = {
            "profile_char": "bad_char",
            "items": {
                "bad_char": {"kind": "char", "name": "푸리나", "rank": 5, "rarity_label": "★5", "constellation": 2, "level": 90},
                "other_char": {"kind": "char", "name": "푸리나 얼터", "rank": 5, "rarity_label": "★5"},
            },
        }
        self.assertEqual(genshin_cog._resolve_genshin_owned_char_key(u_gi["items"], "푸리나"), "bad_char")
        self.assertIsNone(genshin_cog._resolve_genshin_owned_char_key(u_gi["items"], "없는캐릭터"))
        gi_emb = genshin_cog._build_genshin_profile_embed(fake_target, u_gi)
        self.assertEqual(gi_emb.thumbnail.url, fake_avatar.url)

        u_hsr = {
            "profile_char": "bad_hsr",
            "items": {
                "bad_hsr": {"kind": "char", "name": "반디", "rank": 5, "rarity_label": "★5", "eidolon": 1, "level": 80},
                "other_hsr": {"kind": "char", "name": "반디 SP", "rank": 5, "rarity_label": "★5"},
            },
        }
        self.assertEqual(hsr_cog._resolve_hsr_owned_char_key(u_hsr["items"], "반디"), "bad_hsr")
        self.assertIsNone(hsr_cog._resolve_hsr_owned_char_key(u_hsr["items"], "미보유"))
        hsr_emb = hsr_cog._build_hsr_profile_embed(fake_target, u_hsr)
        self.assertEqual(hsr_emb.thumbnail.url, fake_avatar.url)

        # 4) 낚시 프로필 알 수 없는 특수터 키 방어
        orig_data_file = core.DATA_FILE
        orig_cache = core._DATA_CACHE
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
                core.DATA_FILE = str(pathlib.Path(tmpdir) / "ddays_data.json")
                core._DATA_CACHE = None
                d_f = core.load_data()
                fu = fishing_core.ensure_fishing_user(d_f, 100, 9001, "미쿠팬")
                fu["unlocked_spots"] = ["nonexistent_legacy_spot"]
                core.save_data(d_f)
                f_emb = fishing_cog._build_fishing_profile_embed(100, fake_target)
                self.assertIn("낚시꾼 라이선스", f_emb.title)
        finally:
            core.flush_and_wait_persist(timeout=3.0)
            core.DATA_FILE = orig_data_file
            core._DATA_CACHE = orig_cache

    def test_profile_card_content_accuracy(self):
        import cogs.economy as econ_cog

        mock_data = {
            "user_profiles": {
                "9101": {
                    "crystals": 5000,
                    "oshi": "하츠네 미쿠",
                    "profile_custom_bg_hex": "#6366F1",
                    "profile_primary_game": "other_life",
                    "showcase_mode": "fishing",
                }
            },
            "gacha_users": {
                core.GLOBAL_GACHA_BUCKET: {
                    "9101": {
                        "cards": {
                            "1": {"id": 1, "char_name": "하츠네 미쿠", "prefix": "", "rarity_type": "rarity_4", "rarity_label": "★4", "star_num": 4, "count": 3},
                            "2": {"id": 2, "char_name": "카가미네 린", "prefix": "생일", "rarity_type": "rarity_birthday", "rarity_label": "🎀생일", "star_num": 4, "count": 2},
                        }
                    }
                }
            },
            "genshin_users": {core.GLOBAL_GACHA_BUCKET: {"9101": {"total_pulls": 100, "artifact_pulls": 40, "items": {}}}},
            "hsr_users": {core.GLOBAL_GACHA_BUCKET: {"9101": {"total_pulls": 90, "relic_pulls": 30, "items": {}}}},
            "other_life_users": {"100": {"9101": {"unlocked_endings": {"e1": 1, "e2": 1}}}},
        }
        st = economy_core.collect_user_unified_stats(mock_data, 100, 9101, "카드테스터")
        # 1) 원신/스타레일 기원·워프 횟수는 성유물/유물 파밍 횟수 제외 (가챠 성적표 일치)
        self.assertEqual(st["genshin"]["total_pulls"], 60)
        self.assertEqual(st["hsr"]["total_pulls"], 60)
        # 2) 낚시 쇼케이스는 수족관 오표기 대신 낚시 대표 대물 & 0.0cm 미노출
        self.assertIn("낚시 대표 대물", st["showcase_summary"])
        self.assertNotIn("0.0cm", st["showcase_summary"])
        # 3) 일일 미션 패스 short 라벨 정상화 ('오늘의'/'오늘' 방지)
        shorts = [m["short"] for m in st["daily_mission_pass"]["missions"]]
        self.assertEqual(shorts, ["출석", "목표·루틴", "가챠·라이브", "낚시·생활"])
        # 4) 프로필 카드 Embed 내용 정합성
        emb = econ_cog.build_profile_card_embed(st)
        self.assertIn("#6366F1", emb.description)
        all_fields = "\n".join(f.value for f in emb.fields)
        self.assertIn("★4 `1종` · 생일 `1종`", all_fields)
        self.assertIn("공동농장 `미개설`", all_fields)
        self.assertIn("타인의 삶 `2종`", all_fields)
        self.assertNotIn("`오늘의`", all_fields)
        # 5) 어두운 커스텀 색상에 흰 텍스트 대비 & 대표 게임 명칭
        self.assertEqual(economy_core._contrast_text_rgba((99, 102, 241)), (255, 255, 255, 255))
        self.assertEqual(economy_core._contrast_text_rgba((250, 204, 21)), (12, 16, 28, 255))
        self.assertIn("타인의 삶", economy_core.PROFILE_PRIMARY_GAMES["other_life"]["label"])

    def test_currency_balance_invariants(self):
        import tempfile
        import life_core
        import routine_core

        orig_data_file = core.DATA_FILE
        orig_cache = core._DATA_CACHE
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
                core.DATA_FILE = str(pathlib.Path(tmpdir) / "ddays_data.json")
                core._DATA_CACHE = None

                # 1) 중복 카드 환전 일일 상한(600💎) 및 미변환 카드 수량 보존 검증
                d = core.load_data()
                d["gacha_users"] = {
                    core.GLOBAL_GACHA_BUCKET: {
                        "9201": {
                            "cards": {
                                "1": {"id": 1, "char_name": "미쿠", "prefix": "A", "rarity_type": "rarity_4", "rarity_label": "★4", "count": 20},
                            }
                        }
                    }
                }
                core.save_data(d)
                res1 = core.execute_duplicate_card_conversion(100, 9201)
                self.assertEqual(res1["gained_crystals"], 560)  # 7장 * 80💎 = 560 <= 600
                self.assertEqual(res1["converted_count"], 7)
                self.assertTrue(res1["capped"])
                d_after = core.load_data()
                self.assertEqual(d_after["gacha_users"][core.GLOBAL_GACHA_BUCKET]["9201"]["cards"]["1"]["count"], 13)  # 20 - 7 = 13장 보존

                # 2) 다중 서버 출석 시 전역 크리스탈 중복 수령 차단 검증
                att1 = core.process_user_attendance(100, "서버A", 9202, "멀티유저")
                att2 = core.process_user_attendance(200, "서버B", 9202, "멀티유저")
                self.assertFalse(att1["cross_guild_reduced"])
                self.assertTrue(att2["cross_guild_reduced"])
                self.assertEqual(att1["gained_crystals"], 100)
                self.assertEqual(att2["gained_crystals"], 20)

                # 3) 순자산 환율 정합성 (100💎 -> 450🪙 환전 시 순자산 뻥튀기 불가)
                before_nw = 100 + int(0 * 0.20)
                after_nw = 0 + int(routine_core.EXCHANGE_CRYSTAL_TO_GOLD_GAIN * 0.20)
                self.assertLessEqual(after_nw, before_nw)

                # 4) 주간 무료 추첨 1등 미당첨 시 이월 잭팟 정상 증가(+200💎)
                ok_t, _, _ = economy_core.buy_lottery_tickets(9202, "멀티유저", 1, [1, 2, 3, 4])
                self.assertTrue(ok_t)
                draw = economy_core.execute_lottery_draw(triggered_by="test", winning_override=[17, 18, 19, 20])
                self.assertTrue(draw["rolled_over"])
                self.assertEqual(draw["next_jackpot"], 1200)

                # 5) 농장 씨앗 크리스탈 가격 ↔ 공식 환전소 정합성 & 낚시 가방/수족관 곡선
                for sid, s in life_core.SEEDS.items():
                    if s["price_gold"] > 0:
                        self.assertLessEqual(s["price_gold"] / s["price_crystal"], 5.0, f"seed {sid} crystal arbitrage")
                self.assertEqual(fishing_core.BAG_UPGRADE_STEPS[180]["price"], 12000)
                self.assertEqual(fishing_core.get_tank_expand_cost(4), 1000)
                self.assertGreater(fishing_core.get_tank_expand_cost(18), 10000)
        finally:
            core.flush_and_wait_persist(timeout=3.0)
            core.DATA_FILE = orig_data_file
            core._DATA_CACHE = orig_cache

    def test_gacha_unified_across_all_servers(self):
        raw = {
            "gacha_users": {
                "100": {"7": {"cards": {"1": {"id": 1, "count": 2}}, "total_pulls": 10, "gacha_badges": 5}},
                "200": {"7": {"cards": {"1": {"id": 1, "count": 1}, "2": {"id": 2, "count": 1}}, "total_pulls": 20, "gacha_badges": 3}},
            },
            "genshin_users": {
                "100": {"7": {"items": {"a": {"count": 1}}, "total_pulls": 30, "pity_char": 40}},
                "200": {"7": {"items": {"b": {"count": 1}}, "total_pulls": 5, "pity_char": 70}},
            },
        }
        d = core.normalize_data(raw)
        self.assertEqual(list(d["gacha_users"].keys()), [core.GLOBAL_GACHA_BUCKET])
        u = d["gacha_users"][core.GLOBAL_GACHA_BUCKET]["7"]
        self.assertEqual(u["cards"]["1"]["count"], 3)
        self.assertIn("2", u["cards"])
        self.assertEqual(u["gacha_badges"], 8)
        g = d["genshin_users"][core.GLOBAL_GACHA_BUCKET]["7"]
        self.assertEqual(g["total_pulls"], 35)
        self.assertEqual(g["pity_char"], 70)
        self.assertEqual(set(g["items"]), {"a", "b"})
        # 멱등성
        d2 = core.normalize_data(copy.deepcopy(d))
        self.assertEqual(d2["gacha_users"][core.GLOBAL_GACHA_BUCKET]["7"]["cards"]["1"]["count"], 3)

    def test_persistent_view_restoration_and_hsr_warp_buttons(self):
        from types import SimpleNamespace
        import discord
        import cogs.logger as logger_cog
        import cogs.hsr as hsr_cog
        import cogs.genshin as genshin_cog
        import cogs.gacha as gacha_cog
        import cogs.music as music_cog
        import cogs.life as life_cog

        # 1) HSRWarpAgainView row 2 contains 파티 편성 & 도감 buttons
        w_view = hsr_cog.HSRWarpAgainView(banner_key="char1", skip_anim=True, practice=True)
        labels = [getattr(c, "label", "") for c in w_view.children]
        self.assertIn("⚔️ 파티 편성", labels)
        self.assertIn("📖 도감", labels)

        # 2) ServerLogHubView restores selected_category from embed title and rebuilds sub_select
        fake_msg_log = SimpleNamespace(
            embeds=[SimpleNamespace(title="📂 [💬 Messages] 카테고리 상세 설정", description="")],
            components=[],
        )
        fake_inter_log = SimpleNamespace(
            user=SimpleNamespace(id=1, display_name="관리자"),
            guild=SimpleNamespace(id=100),
            guild_id=100,
            message=fake_msg_log,
        )
        log_view = core.reconstruct_safe_view(logger_cog.ServerLogHubView, fake_inter_log)
        self.assertIsNotNone(log_view)
        self.assertEqual(log_view.selected_category, "messages")
        cids = [getattr(c, "custom_id", "") for c in log_view.children]
        self.assertIn("norosi:ServerLogHubView:sub_select", cids)
        overview_view = logger_cog.ServerLogHubView(
            SimpleNamespace(id=100, name="테스트 서버", get_channel=lambda _channel_id: None),
            {},
        )
        overview_cids = [getattr(c, "custom_id", "") for c in overview_view.children]
        self.assertIn("norosi:ServerLogHubView:excluded_channels_select", overview_cids)

        # 3) GenshinPokedexView & HSRPokedexView restore tab, kind_filter, search_keyword, page
        fake_msg_dex = SimpleNamespace(
            embeds=[
                SimpleNamespace(
                    title="📖 도감",
                    description="🔍 **검색 필터:** `번개`",
                    footer=SimpleNamespace(text="페이지 3/5 • 보유율 50%"),
                )
            ],
            components=[
                SimpleNamespace(
                    children=[
                        SimpleNamespace(label="🔒 미보유 목록", style=discord.ButtonStyle.primary),
                        SimpleNamespace(label="🗡️ 무기", style=discord.ButtonStyle.success),
                    ]
                )
            ],
        )
        gi_dex = genshin_cog.GenshinPokedexView(guild_id=100)
        gi_dex._restore_from_message(SimpleNamespace(message=fake_msg_dex))
        self.assertEqual(gi_dex.tab, "unowned")
        self.assertEqual(gi_dex.kind_filter, "weapon")
        self.assertEqual(gi_dex.search_keyword, "번개")

        # 4) EventForecastView restores year, month, and selected_event_id
        fake_msg_fc = SimpleNamespace(
            embeds=[SimpleNamespace(title="🔮 2026년 5월 한섭 미래시 달력", description="", fields=[])],
            components=[
                SimpleNamespace(
                    children=[
                        SimpleNamespace(options=[SimpleNamespace(default=True, value="200")])
                    ]
                )
            ],
        )
        fc_view = gacha_cog.EventForecastView()
        fc_view._restore_from_message(SimpleNamespace(message=fake_msg_fc))
        self.assertEqual(fc_view.year, 2026)
        self.assertEqual(fc_view.month, 5)
        self.assertEqual(fc_view.selected_event_id, 200)

        # 5) MoodRadioView & CookingView restore toggle states
        fake_msg_mood = SimpleNamespace(
            components=[
                SimpleNamespace(
                    children=[
                        SimpleNamespace(
                            custom_id="norosi:MoodRadioView:mood_cafe",
                            label="카페피아노",
                            style=discord.ButtonStyle.primary,
                        ),
                        SimpleNamespace(
                            custom_id="norosi:MoodRadioView:shuffle",
                            label="셔플: OFF",
                            style=discord.ButtonStyle.secondary,
                        ),
                    ]
                )
            ]
        )
        mr_view = music_cog.MoodRadioView()
        mr_view._restore_from_message(SimpleNamespace(message=fake_msg_mood))
        self.assertEqual(mr_view.selected_mood, "cafe")
        self.assertFalse(mr_view.shuffle_on)

        fake_msg_cook = SimpleNamespace(
            components=[
                SimpleNamespace(
                    children=[
                        SimpleNamespace(
                            custom_id="norosi:CookingView:toggle_auto_eat",
                            label="⚡ 조리 후 즉시 취식: ON",
                        )
                    ]
                )
            ]
        )
        ck_view = life_cog.CookingView(guild_id=100)
        ck_view._restore_from_message(SimpleNamespace(message=fake_msg_cook))
        self.assertTrue(ck_view.auto_eat)

    def test_ops_improvements_persistence_snapshots_maintenance_and_healthcheck(self):
        import tempfile
        from types import SimpleNamespace
        import bot as bot_mod
        import cogs.dashboard as dash_cog

        orig_data_file = core.DATA_FILE
        orig_cache = core._DATA_CACHE
        orig_usage = dict(core._OPS_USAGE_BUFFER)
        orig_err = dict(core._OPS_ERROR_BUFFER)
        orig_users = {k: set(v) for k, v in core._OPS_ACTIVE_USERS.items()}
        orig_recent = list(core._OPS_RECENT_ERRORS)
        orig_hydrated = core._OPS_HYDRATED_FROM_DB
        orig_owner_id = core.BOT_OWNER_ID
        orig_runtime_owners = set(core._RUNTIME_OWNER_IDS)
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
                core.DATA_FILE = str(pathlib.Path(tmpdir) / "ddays_data.json")
                core._DATA_CACHE = None
                core._OPS_USAGE_BUFFER.clear()
                core._OPS_ERROR_BUFFER.clear()
                core._OPS_ACTIVE_USERS.clear()
                core._OPS_RECENT_ERRORS.clear()
                core._OPS_HYDRATED_FROM_DB = False

                # 1) Ops metrics & recent error persistence across restarts
                d = core.load_data()
                core.record_feature_usage("/설정", 9101)
                core.record_feature_usage("/설정", 9102)
                core.record_runtime_error("/테스트명령", ValueError("sample error 123"))
                core.save_data(d)
                core.flush_pending_saves()

                # Simulate process restart by clearing in-memory ops buffers and reloading from disk
                core._DATA_CACHE = None
                core._OPS_USAGE_BUFFER.clear()
                core._OPS_ERROR_BUFFER.clear()
                core._OPS_ACTIVE_USERS.clear()
                core._OPS_RECENT_ERRORS.clear()
                core._OPS_HYDRATED_FROM_DB = False

                d_reloaded = core.load_data()
                rep = core.build_owner_ops_report(d_reloaded, bot_guilds=[])
                self.assertGreaterEqual(rep["active_users_7d"], 2)
                self.assertGreaterEqual(rep["errors_7d"], 1)
                self.assertTrue(any(rec.get("where") == "/테스트명령" for rec in rep["recent_errors"]))

                # Clear recent errors
                cleared_cnt = core.clear_recent_runtime_errors()
                self.assertGreaterEqual(cleared_cnt, 1)
                rep_after_clear = core.build_owner_ops_report(core.load_data(), bot_guilds=[])
                self.assertEqual(len(rep_after_clear["recent_errors"]), 0)

                # 2) Maintenance mode toggle + owner allowed / regular user blocked across slash, prefix, SafeView, SafeModal
                self.assertFalse(core.get_maintenance_mode()["enabled"])
                m_on = core.set_maintenance_mode(True, "DB 스키마 점검", "10분 후")
                self.assertTrue(m_on["enabled"])
                self.assertEqual(m_on["reason"], "DB 스키마 점검")

                import asyncio
                core.register_bot_owner_ids(999999)
                sent_notices: list[str] = []

                class _RespStub:
                    def is_done(self):
                        return False

                    async def send_message(self, content="", **kw):
                        sent_notices.append(str(content))

                owner_inter = SimpleNamespace(
                    user=SimpleNamespace(id=999999),
                    guild_id=100,
                    guild=SimpleNamespace(id=100),
                    client=bot_mod.bot,
                    message=None,
                    response=_RespStub(),
                )
                user_inter = SimpleNamespace(
                    user=SimpleNamespace(id=123456),
                    guild_id=100,
                    guild=SimpleNamespace(id=100),
                    client=bot_mod.bot,
                    message=None,
                    response=_RespStub(),
                )

                async def _fake_ctx_send(msg="", **kw):
                    sent_notices.append(str(msg or kw.get("content") or ""))

                owner_ctx = SimpleNamespace(author=SimpleNamespace(id=999999), guild=SimpleNamespace(id=100), send=_fake_ctx_send)
                user_ctx = SimpleNamespace(author=SimpleNamespace(id=123456), guild=SimpleNamespace(id=100), send=_fake_ctx_send)

                async def _verify_maint_guards():
                    # Bot owner passes all checks during maintenance
                    self.assertTrue(await bot_mod.bot._global_tree_interaction_check(owner_inter))
                    self.assertTrue(await bot_mod.bot._global_prefix_command_check(owner_ctx))
                    self.assertTrue(await core.SafeView(timeout=60).interaction_check(owner_inter))
                    self.assertTrue(await core.SafeModal(title="점검테스트").interaction_check(owner_inter))
                    self.assertEqual(len(sent_notices), 0)

                    # Regular user is blocked on all checks during maintenance
                    self.assertFalse(await bot_mod.bot._global_tree_interaction_check(user_inter))
                    self.assertFalse(await bot_mod.bot._global_prefix_command_check(user_ctx))
                    self.assertFalse(await core.SafeView(timeout=60).interaction_check(user_inter))
                    self.assertFalse(await core.SafeModal(title="점검테스트").interaction_check(user_inter))
                    self.assertEqual(len(sent_notices), 4)
                    for notice in sent_notices:
                        self.assertIn("점검", notice)
                        self.assertIn("DB 스키마 점검", notice)

                asyncio.run(_verify_maint_guards())

                m_off = core.set_maintenance_mode(False)
                self.assertFalse(m_off["enabled"])

                # 3) Owner currency adjustment
                adj = core.adjust_user_currency_by_owner(9101, crystals_delta=1500, gold_delta=25000, guild_id=100, user_name="운영테스터")
                self.assertTrue(adj["ok"])
                self.assertEqual(adj["new_crystals"], 1500)
                self.assertEqual(adj["new_gold"], adj["old_gold"] + 25000)

                # 4) Daily compressed DB snapshot create, list, and restore
                snap = core.create_daily_db_snapshot("unittest")
                self.assertTrue(snap["ok"])
                snaps = core.list_db_snapshots()
                self.assertGreaterEqual(len(snaps), 1)

                # Mutate crystals then restore from snapshot
                core.adjust_user_currency_by_owner(9101, crystals_delta=-1000, gold_delta=0, guild_id=100)
                self.assertEqual(core.load_data()["user_profiles"]["9101"]["crystals"], 500)
                rest = core.restore_db_from_snapshot(snap["filename"])
                self.assertTrue(rest["ok"])
                self.assertEqual(core.load_data()["user_profiles"]["9101"]["crystals"], 1500)

                # 5) Critical error alert embed builder (60s cooldown)
                tb_text = 'Traceback (most recent call last):\n  File "cogs/gacha.py", line 100, in pull\nRuntimeError: Critical DB failure'
                emb1 = bot_mod.bot.build_critical_error_alert_embed(tb_text)
                self.assertIsNotNone(emb1)
                emb2 = bot_mod.bot.build_critical_error_alert_embed(tb_text)
                self.assertIsNone(emb2)  # Cooldown active

                # 6) Guild health check embed builder
                fake_perms = SimpleNamespace(
                    administrator=False,
                    send_messages=True,
                    embed_links=True,
                    attach_files=True,
                    manage_messages=True,
                    manage_roles=False,
                    manage_channels=True,
                    view_audit_log=False,
                    connect=True,
                    speak=True,
                )
                fake_guild = SimpleNamespace(
                    id=100,
                    name="테스트서버",
                    me=SimpleNamespace(
                        guild_permissions=fake_perms,
                        top_role=SimpleNamespace(name="norosi", position=5),
                    ),
                    roles=[SimpleNamespace(id=1, position=1), SimpleNamespace(id=2, position=5)],
                    get_channel=lambda _cid: None,
                    get_role=lambda _rid: SimpleNamespace(id=_rid, name="신규멤버", position=8),
                )
                d_hc = core.load_data()
                d_hc.setdefault("welcome_configs", {})["100"] = {
                    "welcome_enabled": True,
                    "welcome_channel_id": 99999,
                    "auto_role_id": 777,
                }
                hc_emb = dash_cog.build_guild_health_check_embed(bot_mod.bot, fake_guild, d_hc)
                self.assertIn("테스트서버", hc_emb.title)
                self.assertTrue(any("발견된 문제" in f.name for f in hc_emb.fields))

                # 7) Owner prefix command help (!도움말) category routing, embeds, and view
                self.assertEqual(bot_mod.resolve_owner_prefix_help_category(""), "overview")
                self.assertEqual(bot_mod.resolve_owner_prefix_help_category("점검"), "ops")
                self.assertEqual(bot_mod.resolve_owner_prefix_help_category("업데이트"), "deploy")
                self.assertEqual(bot_mod.resolve_owner_prefix_help_category("무로시"), "deploy")
                self.assertEqual(bot_mod.resolve_owner_prefix_help_category("업뎃공지"), "notice")
                self.assertEqual(bot_mod.resolve_owner_prefix_help_category("후원자"), "member")
                self.assertIsNotNone(bot_mod.bot.get_command("무로시"))
                self.assertIsNone(bot_mod.bot.get_command("업데이트"))
                for cat_key in ("overview", "ops", "deploy", "notice", "member"):
                    h_emb = bot_mod.build_owner_prefix_help_embed(cat_key, "테스트")
                    self.assertGreaterEqual(len(h_emb.fields), 2)
                    if cat_key in ("overview", "deploy"):
                        joined_fields = "\n".join(f"{f.name}\n{f.value}" for f in h_emb.fields)
                        self.assertIn("!무로시", joined_fields)
                        self.assertNotRegex(joined_fields, r"!업데이트(?!공지)")
                h_view = bot_mod.OwnerPrefixHelpView(category="ops")
                self.assertEqual(h_view.category, "ops")
        finally:
            core.flush_and_wait_persist(timeout=3.0)
            core.DATA_FILE = orig_data_file
            core._DATA_CACHE = orig_cache
            core._OPS_USAGE_BUFFER.clear()
            core._OPS_USAGE_BUFFER.update(orig_usage)
            core._OPS_ERROR_BUFFER.clear()
            core._OPS_ERROR_BUFFER.update(orig_err)
            core._OPS_ACTIVE_USERS.clear()
            core._OPS_ACTIVE_USERS.update(orig_users)
            core._OPS_RECENT_ERRORS.clear()
            core._OPS_RECENT_ERRORS.extend(orig_recent)
            core._OPS_HYDRATED_FROM_DB = orig_hydrated
            core.BOT_OWNER_ID = orig_owner_id
            core._RUNTIME_OWNER_IDS.clear()
            core._RUNTIME_OWNER_IDS.update(orig_runtime_owners)

    def test_fishing_global_unification_and_gacha_in_place_edit(self):
        import cogs.gacha as gacha_mod
        import cogs.genshin as genshin_mod
        import cogs.hsr as hsr_mod

        raw = {
            "fishing_users": {
                "101": {
                    "777": {
                        "name": "낚시왕",
                        "gold": 1300,
                        "total_catches": 12,
                        "owned_rods": ["bamboo", "carbon"],
                        "gear_enhance": {"rod": 3, "reel": 1, "net": 0},
                        "baits": {"worm": 10, "shrimp": 4},
                        "pokedex": {
                            "lake_crucian": {"count": 5, "max_cm": 31.2, "min_cm": 14.0, "max_kg": 0.62, "variants": ["golden"]},
                        },
                        "bag": [{"uid": "f1", "name": "붕어", "rarity": 1}],
                        "tank": [{"uid": "t1", "name": "비단잉어", "rarity": 3}],
                    }
                },
                "202": {
                    "777": {
                        "name": "낚시왕",
                        "gold": 800,
                        "total_catches": 8,
                        "owned_rods": ["bamboo", "titanium"],
                        "gear_enhance": {"rod": 2, "reel": 4, "net": 1},
                        "baits": {"worm": 8, "lure": 3},
                        "pokedex": {
                            "lake_crucian": {"count": 3, "max_cm": 35.8, "min_cm": 12.5, "max_kg": 0.85, "variants": ["albino"]},
                            "sea_tuna": {"count": 1, "max_cm": 180.0, "min_cm": 180.0, "max_kg": 95.0, "max_crown": True},
                        },
                        "bag": [{"uid": "f1", "name": "붕어", "rarity": 1}, {"uid": "f2", "name": "참다랑어", "rarity": 5}],
                        "tank": [{"uid": "t2", "name": "돗돔", "rarity": 5}],
                    }
                },
            },
            "fishing_records": {
                "101": {"lake_crucian": {"max_cm": {"val": 31.2, "user_id": "777"}, "max_kg": {"val": 0.62, "user_id": "777"}}},
                "202": {"lake_crucian": {"max_cm": {"val": 35.8, "user_id": "777"}, "max_kg": {"val": 0.85, "user_id": "777"}}},
            },
        }
        norm = core.normalize_data(raw)
        self.assertEqual(list(norm["fishing_users"].keys()), [core.GLOBAL_GACHA_BUCKET])
        self.assertEqual(list(norm["fishing_records"].keys()), [core.GLOBAL_GACHA_BUCKET])
        fu = norm["fishing_users"][core.GLOBAL_GACHA_BUCKET]["777"]
        # 1300 + (800 - 300 starter) = 1800
        self.assertEqual(fu["gold"], 1800)
        self.assertEqual(fu["total_catches"], 20)
        self.assertEqual(set(fu["owned_rods"]), {"bamboo", "carbon", "titanium"})
        self.assertEqual(fu["gear_enhance"]["rod"], 3)
        self.assertEqual(fu["gear_enhance"]["reel"], 4)
        self.assertEqual(fu["pokedex"]["lake_crucian"]["count"], 8)
        self.assertEqual(fu["pokedex"]["lake_crucian"]["max_cm"], 35.8)
        self.assertEqual(fu["pokedex"]["lake_crucian"]["min_cm"], 12.5)
        self.assertEqual(set(fu["pokedex"]["lake_crucian"]["variants"]), {"golden", "albino"})
        self.assertIn("sea_tuna", fu["pokedex"])
        self.assertEqual(len(fu["bag"]), 2)
        self.assertEqual(len(fu["tank"]), 2)
        self.assertEqual(norm["fishing_records"][core.GLOBAL_GACHA_BUCKET]["lake_crucian"]["max_cm"]["val"], 35.8)

        # 다른 서버 ID로 ensure_fishing_user 호출 시에도 동일한 통합 프로필 반환 검증
        u_a = fishing_core.ensure_fishing_user(norm, 101, 777)
        u_b = fishing_core.ensure_fishing_user(norm, 999, 777)
        self.assertIs(u_a, u_b)

        # 가챠 3종(프로세카/원신/스타레일) 임베드 하이라이트 필드 및 edit_in_place 파라미터 검증
        import inspect
        self.assertIn("edit_in_place", inspect.signature(gacha_mod.send_gacha_pull_result).parameters)
        self.assertIn("edit_in_place", inspect.signature(genshin_mod.send_genshin_pull_result).parameters)
        self.assertIn("edit_in_place", inspect.signature(hsr_mod.send_hsr_warp_result).parameters)

    def test_gacha_subviews_include_back_to_gacha_button(self):
        from types import SimpleNamespace
        import cogs.gacha as gacha_mod
        import cogs.genshin as genshin_mod
        import cogs.hsr as hsr_mod

        fake_user = SimpleNamespace(id=777, display_name="테스터")

        # 1) Proseka Gacha subviews
        proseka_views = [
            gacha_mod.DuplicateConvertConfirmView(guild_id=100, user=fake_user),
            gacha_mod.GachaCeilingExchangeView(user=fake_user, guild_id=100),
            gacha_mod.SelectListGachaView(user=fake_user, guild_id=100),
            gacha_mod.CharacterRankView(user=fake_user, guild_id=100),
            gacha_mod.CharacterCostumeWardrobeView(user=fake_user, guild_id=100),
            gacha_mod.MyInventoryView(user=fake_user, card_list=[], guild_id=100),
            gacha_mod.CardIllustToggleView(card={}, guild_id=100, owner_id=777),
            gacha_mod.CardPokedexView(user=fake_user, stats={}, guild_id=100),
            gacha_mod.MasterRankView(user=fake_user, guild_id=100),
            gacha_mod.SekaiLiveView(user=fake_user, guild_id=100),
        ]
        for v in proseka_views:
            labels = [getattr(c, "label", "") or "" for c in v.children]
            self.assertTrue(
                any("돌아가기" in lbl for lbl in labels),
                f"{type(v).__name__} missing 돌아가기 button (found: {labels})",
            )

        # 2) Genshin Gacha subviews
        genshin_views = [
            genshin_mod.GenshinFatePathView(guild_id=100, user=fake_user),
            genshin_mod.GenshinInventoryView(guild_id=100, user=fake_user),
            genshin_mod.GenshinItemDetailView(guild_id=100, user=fake_user),
            genshin_mod.GenshinPokedexView(guild_id=100, user=fake_user),
            genshin_mod.GenshinShopView(guild_id=100, user=fake_user),
            genshin_mod.GenshinPartyView(guild_id=100, user=fake_user),
        ]
        for v in genshin_views:
            labels = [getattr(c, "label", "") or "" for c in v.children]
            self.assertTrue(
                any("돌아가기" in lbl for lbl in labels),
                f"{type(v).__name__} missing 돌아가기 button (found: {labels})",
            )

        # 3) HSR Warp subviews
        hsr_views = [
            hsr_mod.HSRStandard300View(guild_id=100, user=fake_user),
            hsr_mod.HSRInventoryView(guild_id=100, user=fake_user),
            hsr_mod.HSRItemDetailView(guild_id=100, user=fake_user),
            hsr_mod.HSRPokedexView(guild_id=100, user=fake_user),
            hsr_mod.HSRShopView(guild_id=100, user=fake_user),
            hsr_mod.HSRPartyView(guild_id=100, user=fake_user),
        ]
        for v in hsr_views:
            labels = [getattr(c, "label", "") or "" for c in v.children]
            self.assertTrue(
                any("돌아가기" in lbl for lbl in labels),
                f"{type(v).__name__} missing 돌아가기 button (found: {labels})",
            )

        # 4) Verify safe_edit_response revives a stopped view and re-registers it in _view_store
        async def _verify_revive():
            gacha_view = gacha_mod.GachaPullAgainView(user=fake_user, guild_id=100)
            gacha_view.stop()
            self.assertTrue(gacha_view.is_finished())

            added_views = []

            class DummyViewStore:
                def add_view(self, v, mid):
                    added_views.append((v, mid))

            class DummyResponse:
                def is_done(self):
                    return True

            fake_msg = SimpleNamespace(id=987654321, flags=SimpleNamespace(ephemeral=False))

            async def _edit_orig(**kwargs):
                return fake_msg

            fake_inter = SimpleNamespace(
                message=fake_msg,
                response=DummyResponse(),
                edit_original_response=_edit_orig,
                _state=SimpleNamespace(_view_store=DummyViewStore()),
            )
            await core.safe_edit_response(fake_inter, view=gacha_view)
            self.assertFalse(gacha_view.is_finished(), "safe_edit_response must revive a stopped view")
            self.assertEqual(len(added_views), 1)
            self.assertIs(added_views[0][0], gacha_view)
            self.assertEqual(added_views[0][1], 987654321)

        asyncio.run(_verify_revive())

    def test_button_views_and_restore_invariants(self):
        import tempfile
        import types
        from unittest.mock import AsyncMock
        import discord
        import bot as bot_mod
        from cogs import gacha, genshin, hsr, fishing, music, help as help_cog, stats as stats_cog

        orig_data_file = core.DATA_FILE
        orig_cache = core._DATA_CACHE
        orig_owner_id = core.BOT_OWNER_ID
        orig_runtime_owners = set(core._RUNTIME_OWNER_IDS)

        def _make_user(uid: int, name: str):
            return types.SimpleNamespace(
                id=uid,
                display_name=name,
                name=name,
                mention=f"<@{uid}>",
                bot=False,
                display_avatar=types.SimpleNamespace(url="https://cdn.discordapp.com/embed/avatars/0.png"),
            )

        def _make_guild(gid: int, name: str, members: list):
            m_map = {m.id: m for m in members}
            return types.SimpleNamespace(
                id=gid,
                name=name,
                member_count=len(members),
                members=members,
                get_member=lambda uid: m_map.get(uid),
            )

        def _make_interaction(user, guild, client=None, msg=None):
            done_flag = {"v": False}

            async def _send_message(*args, **kwargs):
                done_flag["v"] = True
                return msg

            async def _edit_message(*args, **kwargs):
                done_flag["v"] = True
                return msg

            async def _defer(*args, **kwargs):
                done_flag["v"] = True

            resp = types.SimpleNamespace(
                is_done=lambda: done_flag["v"],
                send_message=AsyncMock(side_effect=_send_message),
                edit_message=AsyncMock(side_effect=_edit_message),
                defer=AsyncMock(side_effect=_defer),
            )
            followup = types.SimpleNamespace(send=AsyncMock(return_value=msg))
            return types.SimpleNamespace(
                user=user,
                guild=guild,
                guild_id=guild.id if guild else 0,
                channel=None,
                channel_id=1001,
                client=client,
                message=msg,
                response=resp,
                followup=followup,
                edit_original_response=AsyncMock(return_value=msg),
                data={},
            )

        def _wrap_msg(embed=None, view=None):
            rows = [types.SimpleNamespace(children=list(view.children))] if view is not None else []
            embeds = [embed] if embed is not None else []
            return types.SimpleNamespace(id=777001, embeds=embeds, components=rows, flags=types.SimpleNamespace(ephemeral=False))

        def _sent_text(mock_fn) -> str:
            if not mock_fn.call_args:
                return ""
            args = mock_fn.call_args.args
            return str(args[0] if args else mock_fn.call_args.kwargs.get("content", ""))

        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
                core.DATA_FILE = str(pathlib.Path(tmpdir) / "ddays_data.json")
                core._DATA_CACHE = None

                u_owner = _make_user(101, "주인유저")
                u_viewer = _make_user(202, "조회유저")
                u_other = _make_user(303, "제삼자")
                guild = _make_guild(555, "테스트서버", [u_owner, u_viewer, u_other])
                u_map = {u.id: u for u in (u_owner, u_viewer, u_other)}
                client = types.SimpleNamespace(
                    get_user=lambda uid: u_map.get(uid),
                    user=_make_user(999, "norosi"),
                    owner_id=1,
                    owner_ids={1},
                )
                core.register_bot_owner_ids(u_owner.id)

                # DB seed for gacha, genshin, hsr, music playlists
                d = core.load_data()
                c0 = dict(core.PROSEKA_KR_CARDS[0], count=2, star_num=4, locked=False)
                c1 = dict(core.PROSEKA_KR_CARDS[1], count=1, star_num=4, locked=False)
                d["gacha_users"] = {
                    core.GLOBAL_GACHA_BUCKET: {
                        str(u_owner.id): {
                            "cards": {str(c0["id"]): c0, str(c1["id"]): c1},
                            "total_pulls": 20,
                        }
                    }
                }
                d["gacha_hall_of_fame"] = {
                    core.GLOBAL_GACHA_BUCKET: {
                        "user_best_10pull": {
                            str(u_owner.id): {
                                "uid": str(u_owner.id),
                                "high_count": 3,
                                "pickup_count": 1,
                                "cards": ["카드A"],
                                "banner": "픽업",
                                "achieved_at": "2026-12-05 10:00",
                            }
                        },
                        "recent_pickup_logs": [],
                        "recent_high_logs": [],
                    }
                }
                gen_u = genshin_core.ensure_genshin_user(d, guild.id, u_owner.id)
                first_char_g = genshin_core.GENSHIN_EMBEDDED_FALLBACK_CHARS[0]
                gen_u["items"][f"char:{first_char_g['id']}"] = {
                    "item_key": f"char:{first_char_g['id']}",
                    "kind": "char",
                    "name": first_char_g["name"],
                    "rank": first_char_g.get("rank", 5),
                    "rarity_label": "★★★★★",
                    "element_name": first_char_g.get("element_name", ""),
                    "element_emoji": first_char_g.get("element_emoji", ""),
                    "weapon_type_name": first_char_g.get("weapon_type_name", ""),
                    "weapon_type_emoji": first_char_g.get("weapon_type_emoji", ""),
                    "count": 1,
                }
                hsr_u = hsr_core.ensure_hsr_user(d, guild.id, u_owner.id)
                first_char_h = hsr_core.HSR_EMBEDDED_FALLBACK_CHARS[0]
                hsr_u["items"][f"char:{first_char_h['id']}"] = {
                    "item_key": f"char:{first_char_h['id']}",
                    "kind": "char",
                    "name": first_char_h["name"],
                    "rank": first_char_h.get("rank", 5),
                    "rarity_label": "★★★★★",
                    "element_name": first_char_h.get("element_name", ""),
                    "element_emoji": first_char_h.get("element_emoji", ""),
                    "path_name": first_char_h.get("path_name", ""),
                    "path_emoji": first_char_h.get("path_emoji", ""),
                    "count": 1,
                }
                prof = core.ensure_user_profile(d, u_owner.id, u_owner.display_name)
                pls = core.ensure_user_playlists(prof, u_owner.display_name)
                pls.append({
                    "id": "pl_custom2",
                    "name": "두번째플리",
                    "desc": "설명",
                    "emoji": "🎶",
                    "platform": "Spotify",
                    "tracks": [
                        {"id": f"trk_{i}", "title": f"곡{i}", "artist": f"가수{i}", "platform": "Spotify"}
                        for i in range(7)
                    ],
                    "likes": [],
                    "share_count": 2,
                })
                core.save_data(d)

                async def _run_checks():
                    # 1) ProsekaProfileView custom_id vs SimpleCardIllustToggleView
                    base_v = gacha.SimpleCardIllustToggleView(c0, target_user=u_owner)
                    prof_v = gacha.ProsekaProfileView(c0, target_user=u_owner, guild_id=guild.id)
                    self.assertTrue(base_v.normal_btn.custom_id.startswith("norosi:SimpleCardIllustToggleView:"))
                    self.assertEqual(prof_v.normal_btn.custom_id, "norosi:ProsekaProfileView:normal_btn")
                    self.assertEqual(prof_v.awakened_btn.custom_id, "norosi:ProsekaProfileView:awakened_btn")
                    self.assertEqual(prof_v.dual_btn.custom_id, "norosi:ProsekaProfileView:dual_btn")
                    self.assertEqual(prof_v.custom_profile_btn.custom_id, "norosi:ProsekaProfileView:custom_profile_btn")

                    # 2) MyInventoryView, CardPokedexView & CardIllustToggleView viewer_id permission checks + restore
                    inv_v = gacha.MyInventoryView(
                        u_owner, [c0, c1], search_keyword=c0["char_name"], guild_id=guild.id, viewer_id=u_viewer.id
                    )
                    self.assertTrue(await inv_v.interaction_check(_make_interaction(u_viewer, guild, client)))
                    self.assertFalse(await inv_v.interaction_check(_make_interaction(u_other, guild, client)))
                    inv_msg = _wrap_msg(inv_v.build_embed(), inv_v)
                    inv_restored = gacha.MyInventoryView(u_viewer, [c0, c1], guild_id=guild.id)
                    inv_restored._restore_from_message(_make_interaction(u_viewer, guild, client, inv_msg))
                    self.assertEqual(inv_restored.user.id, u_owner.id)
                    self.assertEqual(inv_restored.search_keyword, c0["char_name"])

                    detail_v = gacha.CardIllustToggleView(
                        c0,
                        guild_id=guild.id,
                        owner_id=u_owner.id,
                        parent_inventory_view=inv_v,
                    )
                    viewer_back_inter = _make_interaction(u_viewer, guild, client)
                    await detail_v.back_to_inventory_btn.callback(viewer_back_inter)
                    self.assertTrue(viewer_back_inter.edit_original_response.called)
                    other_back_inter = _make_interaction(u_other, guild, client)
                    await detail_v.back_to_inventory_btn.callback(other_back_inter)
                    self.assertTrue(other_back_inter.response.send_message.called)
                    self.assertIn("본인만 조작", _sent_text(other_back_inter.response.send_message))

                    pdx_stats = core.get_card_pokedex_stats(guild.id, u_owner.id)
                    pdx_v = gacha.CardPokedexView(u_owner, pdx_stats, guild_id=guild.id, initial_tab="unowned", viewer_id=u_viewer.id)
                    self.assertTrue(await pdx_v.interaction_check(_make_interaction(u_viewer, guild, client)))
                    self.assertFalse(await pdx_v.interaction_check(_make_interaction(u_other, guild, client)))
                    pdx_v.filter_val = "R4"
                    pdx_v.filter_label = "★★★★ (4성)"
                    pdx_v.current_page = 1
                    pdx_msg = _wrap_msg(pdx_v.build_embed(), pdx_v)
                    pdx_restored = gacha.CardPokedexView(u_viewer, core.get_card_pokedex_stats(guild.id, u_viewer.id), guild_id=guild.id)
                    pdx_restored._restore_from_message(_make_interaction(u_viewer, guild, client, pdx_msg))
                    self.assertEqual(pdx_restored.user.id, u_owner.id)
                    self.assertEqual(pdx_restored.active_tab, "unowned")
                    self.assertEqual(pdx_restored.filter_val, "R4")
                    self.assertEqual(pdx_restored.current_page, 1)

                    # 3) GachaRankingView _restore_from_message
                    rank_v = gacha.GachaRankingView(u_viewer, guild.name, len(core.PROSEKA_KR_CARDS), [], {})
                    rank_v.current_tab = "hof"
                    rank_v._refresh_buttons()
                    rank_msg = _wrap_msg(rank_v.build_embed(), rank_v)
                    rank_restored = gacha.GachaRankingView(u_viewer, "서버", 1, [], {})
                    rank_restored._restore_from_message(_make_interaction(u_viewer, guild, client, rank_msg))
                    self.assertEqual(rank_restored.current_tab, "hof")
                    self.assertTrue(len(rank_restored.stats_list) >= 1)
                    self.assertTrue(len(rank_restored.hall_of_fame.get("top_records") or []) >= 1)

                    # 4) FishingCastView._prune_last_catch
                    cast_v = fishing.FishingCastView(u_owner, guild.id)
                    sp = fishing_core.FISH_SPECIES_DB[0]
                    f1 = {"uid": "u1", "name": sp["name"], "gold": 100}
                    f2 = {"uid": "u2", "name": sp["name"], "gold": 250}
                    cast_v.last_catches = [f1, f2]
                    cast_v.last_catch = {
                        "catches": [{"fish": f1, "species": sp}, {"fish": f2, "species": sp}],
                        "catch_count": 2,
                        "fish": f1,
                        "species": sp,
                        "total_gold_value": 350,
                    }
                    cast_v._prune_last_catch({"u2"})
                    self.assertEqual([x["uid"] for x in cast_v.last_catches], ["u2"])
                    self.assertEqual(cast_v.last_catch["catch_count"], 1)
                    self.assertEqual(cast_v.last_catch["fish"]["uid"], "u2")
                    cast_v._prune_last_catch(set())
                    self.assertEqual(cast_v.last_catches, [])
                    self.assertIsNone(cast_v.last_catch)

                    # 5) FishingDuelView _restore_from_message
                    duel_v = fishing.FishingDuelView(u_owner, guild.id, opponent=u_viewer)
                    duel_v.phase = "active"
                    duel_v.p1_rolls = [{"emoji": "🐟", "variant_emoji": "✨", "is_trophy": True, "rarity": 4, "name": "황금잉어", "length_cm": 55.2, "score": 1234}]
                    duel_v.sync_controls()
                    duel_msg = _wrap_msg(duel_v.build_embed(), duel_v)
                    duel_restored = fishing.FishingDuelView(u_owner, guild.id)
                    duel_restored._restore_from_message(_make_interaction(u_viewer, guild, client, duel_msg))
                    self.assertEqual(duel_restored.challenger.id, u_owner.id)
                    self.assertEqual(duel_restored.opponent.id, u_viewer.id)
                    self.assertEqual(duel_restored.phase, "active")
                    self.assertEqual(len(duel_restored.p1_rolls), 1)
                    self.assertEqual(duel_restored.p1_rolls[0]["score"], 1234)
                    self.assertTrue(duel_restored.p1_rolls[0]["is_trophy"])

                    # 6) FishingGiftView _restore_from_message
                    gift_v = fishing.FishingGiftView(u_owner, guild.id, receiver=u_viewer)
                    gift_msg = _wrap_msg(gift_v.build_embed(), gift_v)
                    gift_restored = fishing.FishingGiftView(u_owner, guild.id, receiver=None)
                    self.assertTrue(gift_restored._receiver_missing)
                    gift_restored._restore_from_message(_make_interaction(u_owner, guild, client, gift_msg))
                    self.assertEqual(gift_restored.receiver.id, u_viewer.id)
                    self.assertFalse(gift_restored._receiver_missing)

                    # 7) SharedPlaylistView & PlaylistStudioView _restore_from_message
                    real_pl = pls[1]
                    sh_v = music.SharedPlaylistView(u_owner, real_pl)
                    sh_v.current_page = 1
                    sh_v.display_platform = "Spotify"
                    sh_msg = _wrap_msg(sh_v.build_embed(), sh_v)
                    sh_restored = music.SharedPlaylistView(u_viewer, {"id": "pl_1", "name": "공유 플레이리스트", "tracks": []})
                    self.assertTrue(sh_restored._is_placeholder)
                    sh_restored._restore_from_message(_make_interaction(u_viewer, guild, client, sh_msg))
                    self.assertFalse(sh_restored._is_placeholder)
                    self.assertEqual(sh_restored.owner.id, u_owner.id)
                    self.assertEqual(sh_restored.playlist["id"], "pl_custom2")
                    self.assertEqual(sh_restored.current_page, 1)
                    self.assertEqual(sh_restored.display_platform, "Spotify")

                    ghost_pl = {"id": "pl_ghost", "name": "없는플리", "platform": "YouTube", "tracks": []}
                    ghost_v = music.SharedPlaylistView(u_owner, ghost_pl)
                    ghost_msg = _wrap_msg(ghost_v.build_embed(), ghost_v)
                    sh_missing = music.SharedPlaylistView(u_viewer, {"id": "pl_1", "name": "공유 플레이리스트", "tracks": []})
                    sh_missing._restore_from_message(_make_interaction(u_viewer, guild, client, ghost_msg))
                    self.assertTrue(sh_missing._is_placeholder)

                    st_v = music.PlaylistStudioView(u_owner, u_owner, core.load_data(), initial_pl_id="pl_custom2")
                    st_v.current_page = 1
                    st_msg = _wrap_msg(st_v.build_embed(), st_v)
                    st_restored = music.PlaylistStudioView(u_owner, u_owner, core.load_data())
                    st_restored._restore_from_message(_make_interaction(u_owner, guild, client, st_msg))
                    self.assertEqual(st_restored.current_pl_id, "pl_custom2")
                    self.assertEqual(st_restored.current_page, 1)

                    # 8) HelpCategoryView _restore_from_message with search_kw
                    hv = help_cog.HelpCategoryView(client, category="all", search_kw="낚시", author=u_owner, perm_filter="user")
                    hv.page = 0
                    hv.update_buttons()
                    hv_emb = help_cog.build_help_embed(category="all", search_kw="낚시", page=0, perm_filter="user")
                    hv_msg = _wrap_msg(hv_emb, hv)
                    hv_restored = help_cog.HelpCategoryView(client, author=u_owner)
                    hv_restored._restore_from_message(_make_interaction(u_owner, guild, client, hv_msg))
                    self.assertEqual(hv_restored.search_kw, "낚시")
                    self.assertEqual(hv_restored.perm_filter, "user")
                    self.assertEqual(hv_restored.page, 0)

                    # 9) Genshin/HSR Inventory/Pokedex/Ranking & ServerStats/Sponsor restore
                    g_inv = genshin.GenshinInventoryView(guild.id, u_owner, search_keyword=first_char_g["name"])
                    g_inv_msg = _wrap_msg(g_inv.build_embed(), g_inv)
                    g_inv_r = genshin.GenshinInventoryView(guild.id, u_owner)
                    g_inv_r._restore_from_message(_make_interaction(u_owner, guild, client, g_inv_msg))
                    self.assertEqual(g_inv_r.search_keyword, first_char_g["name"])

                    h_inv = hsr.HSRInventoryView(guild.id, u_owner, search_keyword=first_char_h["name"])
                    h_inv_msg = _wrap_msg(h_inv.build_embed(), h_inv)
                    h_inv_r = hsr.HSRInventoryView(guild.id, u_owner)
                    h_inv_r._restore_from_message(_make_interaction(u_owner, guild, client, h_inv_msg))
                    self.assertEqual(h_inv_r.search_keyword, first_char_h["name"])

                    g_pdx = genshin.GenshinPokedexView(guild.id, u_owner, tab="all", kind_filter="char", page=1, search_keyword="행자")
                    g_pdx_msg = _wrap_msg(g_pdx.build_embed(), g_pdx)
                    g_pdx_r = genshin.GenshinPokedexView(guild.id, u_owner)
                    g_pdx_r._restore_from_message(_make_interaction(u_owner, guild, client, g_pdx_msg))
                    self.assertEqual(g_pdx_r.tab, "all")
                    self.assertEqual(g_pdx_r.kind_filter, "char")
                    self.assertEqual(g_pdx_r.search_keyword, "행자")

                    h_pdx = hsr.HSRPokedexView(guild.id, u_owner, tab="unowned", kind_filter="r5", page=0, search_keyword="개척")
                    h_pdx_msg = _wrap_msg(h_pdx.build_embed(), h_pdx)
                    h_pdx_r = hsr.HSRPokedexView(guild.id, u_owner)
                    h_pdx_r._restore_from_message(_make_interaction(u_owner, guild, client, h_pdx_msg))
                    self.assertEqual(h_pdx_r.tab, "unowned")
                    self.assertEqual(h_pdx_r.kind_filter, "r5")
                    self.assertEqual(h_pdx_r.search_keyword, "개척")

                    g_rk = genshin.GenshinRankingView(guild.id, mode="hof")
                    g_rk_r = genshin.GenshinRankingView(guild.id, mode="multiple")
                    self.assertEqual(g_rk_r.mode, "ranking")
                    g_rk_r._restore_from_message(_make_interaction(u_owner, guild, client, _wrap_msg(None, g_rk)))
                    self.assertEqual(g_rk_r.mode, "hof")

                    h_rk = hsr.HSRRankingView(guild.id, mode="recent")
                    h_rk_r = hsr.HSRRankingView(guild.id, mode="multiple")
                    self.assertEqual(h_rk_r.mode, "ranking")
                    h_rk_r._restore_from_message(_make_interaction(u_owner, guild, client, _wrap_msg(None, h_rk)))
                    self.assertEqual(h_rk_r.mode, "recent")

                    ss_v = stats_cog.ServerStatsDashboardView(guild, core.load_data(), timeframe="weekly", mode="detailed", user=u_owner)
                    ss_r = stats_cog.ServerStatsDashboardView(guild, core.load_data(), mode="multiple", user=u_owner)
                    self.assertEqual(ss_r.mode, "summary")
                    ss_r._restore_from_message(_make_interaction(u_owner, guild, client, _wrap_msg(None, ss_v)))
                    self.assertEqual(ss_r.mode, "detailed")
                    self.assertEqual(ss_r.timeframe, "weekly")

                    sp_v = stats_cog.SponsorView(client.user.id, mode="hof")
                    sp_r = stats_cog.SponsorView(client.user.id, mode="multiple")
                    self.assertEqual(sp_r.mode, "info")
                    sp_r._restore_from_message(_make_interaction(u_owner, guild, client, _wrap_msg(None, sp_v)))
                    self.assertEqual(sp_r.mode, "hof")

                    # 10) SafeView.on_timeout supersede guard (including view=None clear) & SafeView.on_error record_runtime_error
                    old_v = core.SafeView(timeout=10)
                    new_v = core.SafeView(timeout=10)
                    btn = discord.ui.Button(label="테스트")
                    old_v.add_item(btn)
                    btn2 = discord.ui.Button(label="새버튼")
                    new_v.add_item(btn2)
                    edit_mock = AsyncMock()

                    class _FakeViewStore:
                        def __init__(self, initial):
                            self._synced_message_views = dict(initial)

                        def add_view(self, v, mid):
                            if mid is not None:
                                self._synced_message_views[mid] = v

                        def remove_view(self, v):
                            for k, cur in list(self._synced_message_views.items()):
                                if cur is v:
                                    self._synced_message_views.pop(k, None)

                    fake_vs = _FakeViewStore({888001: old_v})
                    fake_msg = types.SimpleNamespace(
                        id=888001,
                        flags=types.SimpleNamespace(ephemeral=False),
                        edit=edit_mock,
                        _state=types.SimpleNamespace(_view_store=fake_vs),
                    )
                    old_v.message = fake_msg
                    trans_inter = _make_interaction(u_owner, guild, client, fake_msg)
                    trans_inter._state = fake_msg._state
                    await core.safe_edit_response(trans_inter, view=new_v)
                    self.assertTrue(getattr(old_v, "_norosi_superseded", False))
                    self.assertTrue(old_v.is_finished())
                    await old_v.on_timeout()
                    self.assertFalse(btn.disabled)
                    self.assertFalse(edit_mock.called)

                    clear_inter = _make_interaction(u_owner, guild, client, fake_msg)
                    clear_inter._state = fake_msg._state
                    new_v.message = fake_msg
                    await core.safe_edit_response(clear_inter, view=None)
                    self.assertTrue(getattr(new_v, "_norosi_superseded", False))
                    self.assertTrue(new_v.is_finished())
                    await new_v.on_timeout()
                    self.assertFalse(btn2.disabled)
                    self.assertFalse(edit_mock.called)

                    core.clear_recent_runtime_errors()
                    err_inter = _make_interaction(u_owner, guild, client)
                    await new_v.on_error(err_inter, RuntimeError("boom_button"), btn)
                    self.assertTrue(err_inter.response.send_message.called)
                    self.assertTrue(
                        any("boom_button" in str(item.get("msg", "")) for item in core._OPS_RECENT_ERRORS),
                        "SafeView.on_error must record runtime errors with details",
                    )

                    # 11) OwnerSnapshotManageView.btn_restore_selected uses self.confirm_destructive_action
                    snap_info = core.create_daily_db_snapshot(tag="unitbtn")
                    self.assertTrue(snap_info.get("ok"))
                    snap_v = bot_mod.OwnerSnapshotManageView([snap_info])
                    arm_inter = _make_interaction(u_owner, guild, client)
                    await snap_v.btn_restore_selected.callback(arm_inter)
                    self.assertTrue(arm_inter.response.send_message.called)
                    self.assertIn(snap_info["filename"], _sent_text(arm_inter.response.send_message))
                    exec_inter = _make_interaction(u_owner, guild, client)
                    await snap_v.btn_restore_selected.callback(exec_inter)
                    self.assertTrue(exec_inter.followup.send.called)
                    self.assertIn("성공적으로 복원", _sent_text(exec_inter.followup.send))

                    # 12) Proseka return_to_proseka_gacha_view banner standby fallbacks & all subviews' back_to_gacha_btn
                    for bkey in ("normal", "fes", "birthday"):
                        d_b = core.load_data()
                        d_b.setdefault("gacha_pickup", {})["banner_type"] = bkey
                        core.save_data(d_b)
                        ret_inter = _make_interaction(u_owner, guild, client)
                        await core.safe_defer(ret_inter)
                        await gacha.return_to_proseka_gacha_view(ret_inter, None, guild.id, u_owner)
                        self.assertTrue(ret_inter.edit_original_response.called)
                        standby_view = ret_inter.edit_original_response.call_args.kwargs["view"]
                        self.assertTrue(standby_view.has_components_v2())
                        comps = standby_view.to_components()
                        txt = core.extract_message_text(types.SimpleNamespace(embeds=[], components=comps))
                        self.assertIn(core.BANNER_CONFIGS[bkey]["name"], txt)
                        self.assertEqual(comps[0]["accent_color"], discord.Color.from_rgb(*core.BANNER_CONFIGS[bkey]["color"]).value)
                    d_b = core.load_data()
                    d_b.setdefault("gacha_pickup", {})["banner_type"] = "normal"
                    core.save_data(d_b)

                    subview_names = [
                        "DuplicateConvertConfirmView",
                        "GachaCeilingExchangeView",
                        "SelectListGachaView",
                        "CharacterRankView",
                        "CardIllustToggleView",
                        "CharacterCostumeWardrobeView",
                        "MyInventoryView",
                        "CardPokedexView",
                        "MasterRankView",
                        "SekaiLiveView",
                    ]
                    for sv_name in subview_names:
                        sv_inter = _make_interaction(u_owner, guild, client)
                        sv = core.reconstruct_safe_view(sv_name, sv_inter)
                        back_btn = next(
                            (ch for ch in sv.children if "돌아가기" in (getattr(ch, "label", "") or "")),
                            None,
                        )
                        self.assertIsNotNone(back_btn, f"{sv_name} missing 돌아가기 button")
                        self.assertTrue(await sv.interaction_check(sv_inter), f"{sv_name} interaction_check failed")
                        await back_btn.callback(sv_inter)
                        self.assertTrue(sv_inter.edit_original_response.called, f"{sv_name} back_to_gacha_btn did not edit")

                    dup_v = gacha.DuplicateConvertConfirmView(
                        guild.id, u_owner, core.preview_duplicate_cards(guild.id, u_owner.id)
                    )
                    dup_other_inter = _make_interaction(u_other, guild, client)
                    await dup_v.back_to_gacha_btn.callback(dup_other_inter)
                    self.assertTrue(dup_other_inter.response.send_message.called)
                    self.assertFalse(dup_other_inter.edit_original_response.called)

                    same_edit_mock = AsyncMock()
                    same_msg = types.SimpleNamespace(
                        id=999001,
                        embeds=[],
                        components=[],
                        flags=types.SimpleNamespace(ephemeral=False),
                        edit=same_edit_mock,
                    )
                    lock_v = gacha.CardIllustToggleView(
                        c0,
                        guild_id=guild.id,
                        owner_id=u_owner.id,
                        parent_inventory_view=inv_v,
                        parent_inventory_message=same_msg,
                    )
                    lock_inter = _make_interaction(u_owner, guild, client, same_msg)
                    await lock_v.lock_toggle_btn.callback(lock_inter)
                    self.assertFalse(same_edit_mock.called)
                    self.assertTrue(lock_inter.edit_original_response.called)

                asyncio.run(_run_checks())
        finally:
            core.clear_recent_runtime_errors()
            core.flush_and_wait_persist(timeout=3.0)
            core.DATA_FILE = orig_data_file
            core._DATA_CACHE = orig_cache
            core.BOT_OWNER_ID = orig_owner_id
            core._RUNTIME_OWNER_IDS.clear()
            core._RUNTIME_OWNER_IDS.update(orig_runtime_owners)


class TestContentAndFunctionalErrorRegressions(unittest.TestCase):
    def test_content_and_functional_fixes(self):
        import asyncio
        import pathlib
        import re
        import tempfile
        import types
        from unittest.mock import AsyncMock
        import discord
        import core
        from cogs import (
            dashboard,
            dday,
            economy,
            gacha,
            help as help_cog,
            music,
            routine,
            stats as stats_cog,
        )

        orig_data_file = core.DATA_FILE
        orig_cache = core._DATA_CACHE
        orig_owner_id = core.BOT_OWNER_ID
        orig_runtime_owners = set(core._RUNTIME_OWNER_IDS)

        def _make_user(uid: int, name: str, avatar_url: str | None = "https://cdn.discordapp.com/embed/avatars/0.png", admin: bool = False):
            return types.SimpleNamespace(
                id=uid,
                display_name=name,
                name=name,
                mention=f"<@{uid}>",
                bot=False,
                display_avatar=types.SimpleNamespace(url=avatar_url) if avatar_url else None,
                guild_permissions=types.SimpleNamespace(
                    administrator=admin,
                    manage_guild=admin,
                    manage_roles=admin,
                    manage_channels=admin,
                    manage_messages=admin,
                ),
            )

        def _make_interaction(user, guild, client):
            done_flag = {"v": False}

            async def _send_message(*args, **kwargs):
                done_flag["v"] = True
                return None

            async def _edit_message(*args, **kwargs):
                done_flag["v"] = True
                return None

            async def _defer(*args, **kwargs):
                done_flag["v"] = True

            resp = types.SimpleNamespace(
                is_done=lambda: done_flag["v"],
                send_message=AsyncMock(side_effect=_send_message),
                edit_message=AsyncMock(side_effect=_edit_message),
                defer=AsyncMock(side_effect=_defer),
            )
            return types.SimpleNamespace(
                user=user,
                guild=guild,
                guild_id=guild.id if guild else 0,
                channel=None,
                channel_id=1001,
                client=client,
                message=None,
                response=resp,
                followup=types.SimpleNamespace(send=AsyncMock(return_value=None)),
                edit_original_response=AsyncMock(return_value=None),
                data={},
            )

        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
                core.DATA_FILE = str(pathlib.Path(tmpdir) / "ddays_data.json")
                core._DATA_CACHE = None

                u_owner = _make_user(101, "주인", admin=True)
                u_admin = _make_user(202, "서버관리자", admin=True)
                u_stub = _make_user(303, "스텁유저", avatar_url=None)
                guild = types.SimpleNamespace(
                    id=555,
                    name="테스트서버",
                    member_count=3,
                    members=[u_owner, u_admin, u_stub],
                    channels=[],
                    text_channels=[],
                    voice_channels=[],
                    categories=[],
                    roles=[],
                    get_member=lambda uid: {101: u_owner, 202: u_admin, 303: u_stub}.get(uid),
                )
                client = types.SimpleNamespace(
                    user=u_owner,
                    guilds=[guild],
                    get_user=lambda uid: {101: u_owner, 202: u_admin, 303: u_stub}.get(uid),
                    owner_id=u_owner.id,
                    owner_ids={u_owner.id},
                    is_bot_owner_user=AsyncMock(side_effect=lambda u: getattr(u, "id", 0) == u_owner.id),
                )
                core.BOT_OWNER_ID = u_owner.id
                core.register_bot_owner_ids(u_owner.id)

                # 1. Duplicate card rate labels match core.DUPLICATE_CRYSTAL_RATES
                summary = core.preview_duplicate_cards(guild.id, u_owner.id)
                for r_key, rate_val in core.DUPLICATE_CRYSTAL_RATES.items():
                    self.assertIn(
                        f"({rate_val}💎)",
                        summary["by_rarity"][r_key]["label"],
                        f"Duplicate rate label mismatch for {r_key}",
                    )

                # 2. delete_all_user_data removes hall of fame and fishing_records for target uid while preserving others
                d = core.load_data()
                d["gacha_hall_of_fame"] = {
                    core.GLOBAL_GACHA_BUCKET: {
                        "user_best_10pull": {
                            "777": {"uid": "777", "high_count": 4},
                            "888": {"uid": "888", "high_count": 2},
                        },
                        "top_records": [{"uid": "777", "cards": ["A"]}, {"uid": "888", "cards": ["B"]}],
                        "recent_pickup_logs": [{"uid": "777", "label": "X"}, {"uid": "888", "label": "Y"}],
                        "recent_high_logs": [{"uid": "777", "label": "X"}, {"uid": "888", "label": "Y"}],
                    }
                }
                d["genshin_hall_of_fame"] = {
                    core.GLOBAL_GACHA_BUCKET: {
                        "top_records": [{"uid": "777"}, {"uid": "888"}],
                        "recent_5_logs": [{"uid": "777"}, {"uid": "888"}],
                    }
                }
                d["hsr_hall_of_fame"] = {
                    core.GLOBAL_GACHA_BUCKET: {
                        "top_records": [{"uid": "777"}, {"uid": "888"}],
                        "recent_5_logs": [{"uid": "777"}, {"uid": "888"}],
                    }
                }
                d["fishing_records"] = {
                    core.GLOBAL_GACHA_BUCKET: {
                        "sp_only_target": {"max_cm": {"user_id": "777", "val": 100.0}},
                        "sp_mixed": {
                            "max_cm": {"user_id": "777", "val": 90.0},
                            "max_kg": {"user_id": "888", "val": 20.0},
                        },
                    }
                }
                core.save_data(d)

                core.delete_all_user_data(777)
                d_after = core.load_data()
                p_hof = d_after["gacha_hall_of_fame"][core.GLOBAL_GACHA_BUCKET]
                self.assertEqual(set(p_hof["user_best_10pull"].keys()), {"888"})
                self.assertEqual([x["uid"] for x in p_hof["top_records"]], ["888"])
                self.assertEqual([x["uid"] for x in p_hof["recent_pickup_logs"]], ["888"])
                self.assertEqual([x["uid"] for x in p_hof["recent_high_logs"]], ["888"])
                for h_key in ("genshin_hall_of_fame", "hsr_hall_of_fame"):
                    h_b = d_after[h_key][core.GLOBAL_GACHA_BUCKET]
                    self.assertEqual([x["uid"] for x in h_b["top_records"]], ["888"])
                    self.assertEqual([x["uid"] for x in h_b["recent_5_logs"]], ["888"])
                f_b = d_after["fishing_records"][core.GLOBAL_GACHA_BUCKET]
                self.assertNotIn("sp_only_target", f_b)
                self.assertNotIn("max_cm", f_b["sp_mixed"])
                self.assertEqual(f_b["sp_mixed"]["max_kg"]["user_id"], "888")

                # 3. help COMMAND_CATALOG settings_path & permissions match MasterDashboardView
                dash_v = dashboard.MasterDashboardView(client, u_admin, guild)
                pages = dash_v._build_catalog_pages()
                cat_names = {"general": "🌐 일반", "advanced": "⚙️ 고급", "minigame": "🎮 미니게임", "personal": "👤 개인"}
                actual_labels = {}
                for c_key, plist in pages.items():
                    for pidx, page_obj in enumerate(plist, 1):
                        items = page_obj["items"] if isinstance(page_obj, dict) else page_obj
                        actual_labels[(cat_names[c_key], f"{pidx}p")] = [
                            f"{it.get('emoji', '')} {it.get('label', '')}".strip() for it in items
                        ]
                for entry in help_cog.COMMAND_CATALOG:
                    sp = entry.get("settings_path", "")
                    for part in sp.split(" / "):
                        part = part.strip()
                        if not part or part.startswith("🏠") or part.startswith("⚙️ /설정") or part.startswith("!도움말"):
                            continue
                        m = re.match(r"^(🌐 일반|⚙️ 고급|🎮 미니게임|👤 개인)\s+(\d+p)\s*>\s*(.+)$", part)
                        self.assertIsNotNone(m, f"Unparseable settings_path for {entry['name']}: {part}")
                        leaf = m.group(3).split(">")[0].strip()
                        leaf_clean = re.sub(r"\s*\((?:또는|및).*$", "", leaf).strip()
                        expected = actual_labels.get((m.group(1), m.group(2)), [])
                        self.assertIn(leaf_clean, expected, f"Catalog path mismatch for {entry['name']}: {leaf_clean} not in {expected}")

                by_name = {e["name"]: e for e in help_cog.COMMAND_CATALOG}
                for cmd_name in ("/서버캐릭터초기화", "/원신 서버초기화", "/스타레일 서버초기화"):
                    self.assertEqual(by_name[cmd_name]["perm"], "owner")
                self.assertEqual(
                    by_name["/서버자가진단"]["settings_path"],
                    "⚙️ 고급 3p > ⚠️ 서버 데이터초기화 > 🩺 서버 설정·권한 자가진단",
                )

                # 4. Dashboard home summary & global reset bot-owner gate
                home_emb = dash_v._build_home_embed()
                general_field = next(f.value for f in home_emb.fields if "일반" in f.name)
                self.assertIn("임시음성방 리모컨", general_field)
                self.assertNotIn("오디오진단", general_field)

                # 5. OtherLife bonus labels (+80) & hardcore study choice labels
                ol_src = (pathlib.Path(core.__file__).resolve().parent / "cogs" / "other_life.py").read_text(encoding="utf-8")
                self.assertNotIn("+120💎", ol_src)
                hc_choices = {c.value: c.name for c in dday.DDayCog.hardcore_study_cmd._params["목표시간"].choices}
                self.assertIn("250", hc_choices[50])
                self.assertIn("500", hc_choices[100])
                self.assertIn("750", hc_choices[150])
                self.assertIn("900", hc_choices[200])
                self.assertIn("900", hc_choices[250])

                # 6. Stub users with display_avatar=None and VoicePlayerControlView without voice_client
                stub_dash = dashboard.MasterDashboardView(client, u_stub, guild)
                self.assertIsInstance(stub_dash._build_home_embed(), discord.Embed)
                self.assertIsInstance(routine.ShowcaseView(u_stub, guild.id).build_embed(), discord.Embed)
                self.assertIsInstance(dday.AttendanceCalendarView(client, u_stub, None).build_embed(), discord.Embed)
                card0 = dict(core.PROSEKA_KR_CARDS[0], count=1, star_num=4)
                res_emb, _ = gacha.build_gacha_pull_embed([card0], {"banner_type": "normal", "unit": "NONE", "char": "NONE", "include_limited": True}, 1, user=u_stub)
                self.assertIsInstance(res_emb, discord.Embed)
                self.assertIsInstance(gacha.MySekaiHubView(u_stub, u_stub, guild.id, core.load_data()).build_embed(), discord.Embed)

                vc_none_view = music.VoicePlayerControlView(None)
                self.assertIsInstance(vc_none_view.build_embed(), discord.Embed)
                stub_player = types.SimpleNamespace(
                    guild=types.SimpleNamespace(),
                    tracks=[],
                    current_track=None,
                    current_index=0,
                    volume=0.5,
                    loop_mode="all",
                    deaf_mode=False,
                    playback_speed=1.0,
                    stay_247=False,
                    playlist_platform="YouTube",
                    playlist_name="테스트",
                    sleep_until_ts=0,
                    is_paused_flag=False,
                )
                self.assertIsInstance(music.VoicePlayerControlView(stub_player).build_embed(), discord.Embed)
                # Ensure economy leaderboard & genshin/hsr ranking views render without load errors
                self.assertIsInstance(economy.EconomyLeaderboardView(u_stub, guild.id).build_embed(), discord.Embed)

                async def _async_checks():
                    # Non-owner guild admin blocked on global reset handlers
                    for reset_fn in (dash_v._sub_reset_sekai, dash_v._sub_reset_genshin, dash_v._sub_reset_hsr):
                        inter_blk = _make_interaction(u_admin, guild, client)
                        await reset_fn(inter_blk)
                        self.assertTrue(inter_blk.response.send_message.called)
                        sent_kw = inter_blk.response.send_message.call_args.kwargs
                        v_blk = sent_kw.get("view")
                        self.assertTrue(v_blk is None or (core.is_layout_view(v_blk) and not v_blk.is_dispatchable()))

                    # ProsekaRegisterView with user=None works safely and defers first
                    reg_v = gacha.ProsekaRegisterView(None, guild_id=guild.id)
                    reg_inter = _make_interaction(u_stub, guild, client)
                    await reg_v.register_btn.callback(reg_inter)
                    self.assertTrue(reg_inter.response.defer.called)
                    self.assertFalse(reg_inter.response.edit_message.called)
                    self.assertTrue(reg_inter.followup.send.called)

                    # SupporterManageView.refresh_message defers before to_thread build_embed
                    sup_v = stats_cog.SupporterManageView(client, u_owner.id)
                    sup_inter = _make_interaction(u_owner, guild, client)
                    await sup_v.refresh_message(sup_inter, notice="테스트")
                    self.assertTrue(sup_inter.response.defer.called)
                    self.assertFalse(sup_inter.response.edit_message.called)
                    self.assertTrue(sup_inter.edit_original_response.called)

                asyncio.run(_async_checks())
        finally:
            core.flush_and_wait_persist(timeout=3.0)
            core.DATA_FILE = orig_data_file
            core._DATA_CACHE = orig_cache
            core.BOT_OWNER_ID = orig_owner_id
            core._RUNTIME_OWNER_IDS.clear()
            core._RUNTIME_OWNER_IDS.update(orig_runtime_owners)

    def test_server_stats_excludes_private_and_admin_channels(self):
        import asyncio
        import pathlib
        import tempfile
        import types
        from unittest.mock import AsyncMock
        import discord
        import core
        from cogs import stats as stats_cog

        orig_data_file = core.DATA_FILE
        orig_cache = core._DATA_CACHE

        class _FakeRole:
            def __init__(self, rid: int, name: str, *, view_channel: bool, administrator: bool, manage_messages: bool, managed: bool, is_default: bool):
                perms = discord.Permissions.none()
                perms.update(
                    view_channel=view_channel,
                    administrator=administrator,
                    manage_messages=manage_messages,
                )
                self.id = rid
                self.name = name
                self.managed = managed
                self.permissions = perms
                self._is_default = is_default

            def is_default(self) -> bool:
                return self._is_default

            def __hash__(self) -> int:
                return self.id

            def __eq__(self, other) -> bool:
                return getattr(other, "id", None) == self.id

        def _make_role(
            rid: int,
            name: str,
            *,
            view_channel: bool = True,
            administrator: bool = False,
            manage_messages: bool = False,
            managed: bool = False,
            is_default: bool = False,
        ):
            return _FakeRole(
                rid,
                name,
                view_channel=view_channel,
                administrator=administrator,
                manage_messages=manage_messages,
                managed=managed,
                is_default=is_default,
            )

        def _make_guild_box(gid: int, name: str, roles: list, default_role, members: list):
            return types.SimpleNamespace(
                id=gid,
                name=name,
                roles=roles,
                default_role=default_role,
                members=members,
                member_count=len(members),
                text_channels=[],
                voice_channels=[],
                categories=[],
                threads=[],
                channels=[],
                get_channel=lambda cid: None,
                get_thread=lambda cid: None,
                get_channel_or_thread=lambda cid: None,
            )

        def _wire_guild_lookups(g, text_chs, voice_chs, threads, categories=None):
            g.text_channels = list(text_chs)
            g.voice_channels = list(voice_chs)
            g.categories = list(categories or [])
            g.threads = list(threads)
            g.channels = list(text_chs) + list(voice_chs) + list(g.categories)
            ch_map = {c.id: c for c in g.channels}
            th_map = {t.id: t for t in g.threads}
            all_map = {**ch_map, **th_map}
            g.get_channel = lambda cid: ch_map.get(cid)
            g.get_thread = lambda cid: th_map.get(cid)
            g.get_channel_or_thread = lambda cid: all_map.get(cid)

        def _make_channel(
            cid: int,
            name: str,
            guild_ref,
            *,
            overwrites: dict | None = None,
            ch_type=discord.ChannelType.text,
            members: list | None = None,
            category_id: int | None = None,
        ):
            ow_map = dict(overwrites or {})
            ev_role = guild_ref.default_role

            def _overwrites_for(role):
                if role in ow_map:
                    return discord.PermissionOverwrite(view_channel=ow_map[role])
                return discord.PermissionOverwrite()

            def _permissions_for(role):
                p = discord.Permissions(ev_role.permissions.value)
                if getattr(role, "permissions", None) is not None:
                    p.value |= role.permissions.value
                if p.administrator:
                    return discord.Permissions.all()
                if ev_role in ow_map:
                    p.update(view_channel=ow_map[ev_role])
                if role != ev_role and role in ow_map:
                    p.update(view_channel=ow_map[role])
                return p

            return types.SimpleNamespace(
                id=cid,
                name=name,
                guild=guild_ref,
                type=ch_type,
                category_id=category_id,
                members=list(members or []),
                overwrites_for=_overwrites_for,
                permissions_for=_permissions_for,
            )

        def _make_thread(tid: int, name: str, guild_ref, *, parent=None, parent_id=None, private: bool = False):
            return types.SimpleNamespace(
                id=tid,
                name=name,
                guild=guild_ref,
                type=discord.ChannelType.private_thread if private else discord.ChannelType.public_thread,
                is_private=lambda: private,
                parent=parent,
                parent_id=parent.id if parent is not None else parent_id,
                category_id=getattr(parent, "category_id", None) if parent is not None else None,
            )

        u_human1 = types.SimpleNamespace(
            id=1001,
            name="유저1",
            bot=False,
            guild_permissions=types.SimpleNamespace(administrator=False, manage_guild=False),
        )
        u_admin = types.SimpleNamespace(
            id=1002,
            name="관리자1",
            bot=False,
            guild_permissions=types.SimpleNamespace(administrator=False, manage_guild=True),
        )
        u_bot = types.SimpleNamespace(id=1009, name="봇", bot=True)

        ev_normal = _make_role(1, "@everyone", view_channel=True, is_default=True)
        r_admin = _make_role(2, "관리자", view_channel=True, administrator=True)
        r_staff = _make_role(3, "스태프", view_channel=True, manage_messages=True)
        g_norm = _make_guild_box(7001, "일반길드", [ev_normal, r_admin, r_staff], ev_normal, [u_human1, u_admin, u_bot])

        cat_secret = _make_channel(500, "운영카테고리", g_norm, ch_type=discord.ChannelType.category)
        ch_admin = _make_channel(101, "관리자전용", g_norm, overwrites={ev_normal: False, r_admin: True})
        ch_ticket = _make_channel(102, "티켓-001", g_norm, overwrites={ev_normal: False, r_staff: True}, category_id=cat_secret.id)
        ch_pub = _make_channel(103, "자유채팅", g_norm)
        vc_admin = _make_channel(201, "운영진음성", g_norm, overwrites={ev_normal: False}, ch_type=discord.ChannelType.voice, members=[u_human1, u_admin, u_bot])
        vc_pub = _make_channel(202, "공개음성", g_norm, ch_type=discord.ChannelType.voice, members=[u_human1])
        th_pub_in_pub = _make_thread(301, "공개스레드", g_norm, parent=ch_pub, private=False)
        th_priv_in_pub = _make_thread(302, "비공개스레드", g_norm, parent=ch_pub, private=True)
        th_pub_in_admin = _make_thread(303, "관리자스레드", g_norm, parent=ch_admin, private=False)
        th_in_secret_cat = _make_thread(304, "티켓스레드", g_norm, parent=ch_ticket, private=False)
        _wire_guild_lookups(
            g_norm,
            [ch_admin, ch_ticket, ch_pub],
            [vc_admin, vc_pub],
            [th_pub_in_pub, th_priv_in_pub, th_pub_in_admin, th_in_secret_cat],
            categories=[cat_secret],
        )

        # 1) 기본값(제외 채널 미지정): 권한과 무관하게 모든 채널이 집계 대상
        empty_data = {"server_stats": {}}
        for ch in (ch_admin, ch_ticket, ch_pub, vc_admin, vc_pub, th_pub_in_pub, th_priv_in_pub, th_pub_in_admin, th_in_secret_cat):
            self.assertFalse(stats_cog.is_channel_excluded_for_stats(ch, data=empty_data, guild=g_norm))

        # 2) 수동 제외 지정 시: 지정 채널 + 해당 부모 채널의 스레드 + 지정 카테고리의 하위 채널·스레드만 제외
        manual_data = {"server_stats": {}}
        saved_ids = stats_cog.set_stats_excluded_channel_ids(manual_data, g_norm.id, [ch_admin, vc_admin, str(cat_secret.id), "invalid"])
        self.assertEqual(saved_ids, ["101", "201", "500"])
        self.assertTrue(stats_cog.is_channel_excluded_for_stats(ch_admin, data=manual_data, guild=g_norm))
        self.assertTrue(stats_cog.is_channel_excluded_for_stats(vc_admin, data=manual_data, guild=g_norm))
        self.assertTrue(stats_cog.is_channel_excluded_for_stats(th_pub_in_admin, data=manual_data, guild=g_norm))
        self.assertTrue(stats_cog.is_channel_excluded_for_stats(ch_ticket, data=manual_data, guild=g_norm))
        self.assertTrue(stats_cog.is_channel_excluded_for_stats(th_in_secret_cat, data=manual_data, guild=g_norm))
        self.assertFalse(stats_cog.is_channel_excluded_for_stats(ch_pub, data=manual_data, guild=g_norm))
        self.assertFalse(stats_cog.is_channel_excluded_for_stats(vc_pub, data=manual_data, guild=g_norm))
        self.assertFalse(stats_cog.is_channel_excluded_for_stats(th_pub_in_pub, data=manual_data, guild=g_norm))
        self.assertFalse(stats_cog.is_channel_excluded_for_stats(th_priv_in_pub, data=manual_data, guild=g_norm))

        # 스키마 정규화 및 클라우드 병합 보존 검증
        norm_test = core.normalize_data({
            "server_stats": {
                str(g_norm.id): {"excluded_channels": ["201", 101, "101", "bad"]},
            }
        })
        self.assertEqual(norm_test["server_stats"][str(g_norm.id)]["excluded_channels"], ["101", "201"])
        merged = core._merge_local_and_remote(
            {"server_stats": {str(g_norm.id): {"excluded_channels": ["101", "201"]}}},
            {"server_stats": {str(g_norm.id): {"today_msgs": 10}}},
        )
        self.assertEqual(merged["server_stats"][str(g_norm.id)]["excluded_channels"], ["101", "201"])

        # 삭제된 채널 ID는 ChannelSelect default_values에서 안전하게 필터링
        defaults = stats_cog._build_excluded_channel_defaults(g_norm, {"101", "999999", "500"})
        self.assertEqual([d.id for d in defaults], [101, 500])

        # 3) StatsCog.on_message 수집, embed 필터링, 드롭다운 UI/권한/초기화 검증
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
                core.DATA_FILE = str(pathlib.Path(tmpdir) / "ddays_data.json")
                core._DATA_CACHE = None

                async def _verify_collection_and_dropdown():
                    cog = stats_cog.StatsCog(bot=None)
                    cog._msg_save_counter = 0

                    async def _send(author, channel, webhook_id=None):
                        msg = types.SimpleNamespace(
                            guild=g_norm,
                            channel=channel,
                            author=author,
                            webhook_id=webhook_id,
                        )
                        await cog.on_message(msg)

                    # (A) 기본 상태(제외 채널 없음): 관리자/티켓/비공개스레드/공개채널 모두 집계
                    await _send(u_human1, ch_admin)
                    await _send(u_human1, ch_ticket)
                    await _send(u_human1, th_priv_in_pub)
                    await _send(u_human1, ch_pub)
                    await _send(u_bot, ch_admin)
                    await cog._flush_msg_stats()

                    saved = core.load_data()
                    st = saved["server_stats"][str(g_norm.id)]
                    self.assertEqual(st["today_msgs"], 4)
                    self.assertEqual(st["today_bot_msgs"], 1)
                    self.assertIn(str(ch_admin.id), st["channel_msgs"])
                    self.assertIn(str(ch_ticket.id), st["channel_msgs"])
                    self.assertIn(str(th_priv_in_pub.id), st["channel_msgs"])
                    self.assertIn(str(ch_pub.id), st["channel_msgs"])

                    # (B) 드롭다운 UI: 무인자 SafeView 복구 + 비관리자 완전 숨김 + 관리자 노출/저장 + 초기화
                    zero_view = stats_cog.ServerStatsDashboardView()
                    self.assertIsNotNone(zero_view.excluded_select)

                    # 일반 유저가 연 대시보드에는 제외채널 드롭다운 및 초기화 버튼이 아예 표시되지 않음
                    non_admin_view = stats_cog.ServerStatsDashboardView(g_norm, saved, user=u_human1)
                    self.assertIsNone(non_admin_view.excluded_select)
                    non_admin_cids = {getattr(c, "custom_id", None) for c in non_admin_view.children}
                    self.assertNotIn("norosi:ServerStatsDashboardView:excluded_channels_select", non_admin_cids)
                    self.assertNotIn("norosi:ServerStatsDashboardView:clear_excluded_btn", non_admin_cids)
                    non_admin_emb = non_admin_view.build_embed()
                    self.assertNotIn("드롭다운", str(getattr(non_admin_emb.footer, "text", "") or ""))

                    # 서버 관리자가 연 대시보드에는 제외채널 드롭다운 및 초기화 버튼이 표시됨
                    view = stats_cog.ServerStatsDashboardView(g_norm, saved, user=u_admin)
                    self.assertIsNotNone(view.excluded_select)
                    self.assertIn(view.excluded_select, view.children)
                    self.assertIn(view.clear_excluded_btn, view.children)
                    self.assertTrue(view.clear_excluded_btn.disabled)

                    def _make_interaction(user, custom_id):
                        resp = types.SimpleNamespace(
                            is_done=lambda: False,
                            send_message=AsyncMock(),
                            edit_message=AsyncMock(),
                            defer=AsyncMock(),
                        )
                        followup = types.SimpleNamespace(send=AsyncMock())
                        return types.SimpleNamespace(
                            user=user,
                            guild=g_norm,
                            client=None,
                            data={"custom_id": custom_id},
                            response=resp,
                            followup=followup,
                            edit_original_response=AsyncMock(),
                            message=types.SimpleNamespace(edit=AsyncMock(), components=[]),
                        )

                    # 관리자가 공개 채널에 연 대시보드라도 일반 유저는 드롭다운/초기화 버튼 조작 불가
                    non_admin_inter = _make_interaction(u_human1, "norosi:ServerStatsDashboardView:excluded_channels_select")
                    self.assertFalse(await view.interaction_check(non_admin_inter))
                    self.assertTrue(non_admin_inter.response.send_message.await_count >= 1)

                    # 서버 관리자는 비공개 채널 드롭다운 변경 가능
                    admin_inter = _make_interaction(u_admin, "norosi:ServerStatsDashboardView:excluded_channels_select")
                    self.assertTrue(await view.interaction_check(admin_inter))
                    view.excluded_select._values = [ch_admin, vc_admin, cat_secret]
                    await view._handle_excluded_channels_update(admin_inter, [ch_admin, vc_admin, cat_secret])

                    after_excl = core.load_data()
                    self.assertEqual(
                        after_excl["server_stats"][str(g_norm.id)]["excluded_channels"],
                        ["101", "201", "500"],
                    )
                    self.assertFalse(view.clear_excluded_btn.disabled)
                    self.assertIn("3개 제외 중", view.excluded_select.placeholder)

                    # (C) 제외 지정 후 on_message: 제외된 채널/스레드/카테고리는 수집 안 함, 비제외 채널만 수집
                    await _send(u_human1, ch_admin)
                    await _send(u_human1, ch_ticket)
                    await _send(u_human1, th_pub_in_admin)
                    await _send(u_human1, th_in_secret_cat)
                    await _send(u_bot, vc_admin)
                    self.assertEqual(cog._msg_buffer, {})

                    await _send(u_human1, ch_pub)
                    await cog._flush_msg_stats()
                    after_msg = core.load_data()
                    self.assertEqual(after_msg["server_stats"][str(g_norm.id)]["channel_msgs"][str(ch_pub.id)]["count"], 2)
                    self.assertEqual(after_msg["server_stats"][str(g_norm.id)]["channel_msgs"][str(ch_admin.id)]["count"], 1)

                    # (D) 제외 채널 초기화 버튼 클릭 시 다시 전체 집계 복원
                    clear_inter = _make_interaction(u_admin, "norosi:ServerStatsDashboardView:clear_excluded_btn")
                    self.assertTrue(await view.interaction_check(clear_inter))
                    await view.clear_excluded_btn.callback(clear_inter)
                    after_clear = core.load_data()
                    self.assertEqual(after_clear["server_stats"][str(g_norm.id)]["excluded_channels"], [])
                    self.assertTrue(view.clear_excluded_btn.disabled)

                asyncio.run(_verify_collection_and_dropdown())

                # 4) build_server_stats_embed: 기본 전체 집계 vs 수동 비공개 지정 시 필터링 비교
                base_data = {
                    "server_stats": {
                        str(g_norm.id): {
                            "today_date": core.get_today_str(),
                            "today_msgs": 65,
                            "weekly_msgs": 100,
                            "total_msgs": 200,
                            "today_bot_msgs": 3,
                            "weekly_bot_msgs": 5,
                            "total_bot_msgs": 10,
                            "channel_msgs": {
                                str(ch_admin.id): {"name": "#관리자전용", "count": 40},
                                "999999": {"name": "#삭제된채널", "count": 10},
                                str(ch_pub.id): {"name": "#자유채팅", "count": 15},
                            },
                            "hourly_msgs": {"12": 65},
                            "active_users": {str(u_human1.id): 65},
                        }
                    }
                }
                # 기본 상태: 모든 채널(관리자전용·티켓·운영진음성·삭제된채널 포함) 집계
                all_sum = stats_cog.build_server_stats_embed(g_norm, base_data, timeframe="daily", mode="summary")
                self.assertIn("텍스트 `3개` · 음성 `2개`", all_sum.description)
                self.assertIn("현재 `2개` 채널 · 총 `4명`", all_sum.description)
                self.assertIn("👤 유저 `65개`", all_sum.description)
                self.assertIn("`#관리자전용` (`40개`", all_sum.description)
                self.assertIn("전체 채널 집계 중", all_sum.footer.text)

                # 수동 제외 지정: ch_admin, vc_admin, cat_secret(ch_ticket 포함), 999999 제외
                stats_cog.set_stats_excluded_channel_ids(base_data, g_norm.id, [ch_admin, vc_admin, cat_secret, "999999"])
                filt_sum = stats_cog.build_server_stats_embed(g_norm, base_data, timeframe="daily", mode="summary")
                self.assertIn("텍스트 `1개` · 음성 `1개`", filt_sum.description)
                self.assertIn("현재 `1개` 채널 · 총 `1명`", filt_sum.description)
                self.assertIn("👤 유저 `15개`", filt_sum.description)
                self.assertIn("*(누적 👤 `150`", filt_sum.description)
                self.assertIn("`#자유채팅` (`15개` / `100.0%`)", filt_sum.description)
                self.assertNotIn("관리자전용", filt_sum.description)
                self.assertNotIn("운영진음성", filt_sum.description)
                self.assertNotIn("삭제된채널", filt_sum.description)
                self.assertIn("비공개(집계 제외) 지정 채널 4개 제외 중", filt_sum.footer.text)

                filt_det = stats_cog.build_server_stats_embed(g_norm, base_data, timeframe="weekly", mode="detailed")
                self.assertIn("텍스트 `1개` · 음성 `1개`", filt_det.description)
                self.assertIn("👤 유저 `50개`", filt_det.description)
                self.assertIn("**1위.** `#자유채팅` — `15개` (`30.0%`)", filt_det.description)
                self.assertIn("통화 진행 채널: `#공개음성` (👤1명)", filt_det.description)
                self.assertNotIn("관리자전용", filt_det.description)
                self.assertNotIn("운영진음성", filt_det.description)
                self.assertNotIn("삭제된채널", filt_det.description)
                self.assertIn("비공개(집계 제외) 지정 채널 4개 제외 중", filt_det.footer.text)
        finally:
            core.flush_and_wait_persist(timeout=3.0)
            core.DATA_FILE = orig_data_file
            core._DATA_CACHE = orig_cache

    def test_proseka_gacha_3star_illust_toggle_and_view_restores(self):
        import asyncio
        import pathlib
        import tempfile
        import types
        from unittest.mock import AsyncMock
        import discord
        import core
        from cogs import gacha

        orig_data_file = core.DATA_FILE
        orig_cache = core._DATA_CACHE
        orig_owner_id = core.BOT_OWNER_ID
        orig_runtime_owners = set(core._RUNTIME_OWNER_IDS)
        orig_fetch_img = core.fetch_proseka_card_image_bytes
        orig_dual_img = core.build_dual_proseka_card_image_bytes
        orig_grid_img = core.build_10pull_grid_image_bytes
        orig_flag_img = core.build_character_rank_flag_image_bytes

        def _make_user(uid: int, name: str):
            return types.SimpleNamespace(
                id=uid,
                display_name=name,
                name=name,
                mention=f"<@{uid}>",
                bot=False,
                display_avatar=types.SimpleNamespace(url="https://cdn.discordapp.com/embed/avatars/0.png"),
            )

        def _make_interaction(user, guild, client=None, msg=None):
            done_flag = {"v": False}

            async def _send_message(*args, **kwargs):
                done_flag["v"] = True
                return msg

            async def _edit_message(*args, **kwargs):
                done_flag["v"] = True
                return msg

            async def _defer(*args, **kwargs):
                done_flag["v"] = True

            resp = types.SimpleNamespace(
                is_done=lambda: done_flag["v"],
                send_message=AsyncMock(side_effect=_send_message),
                edit_message=AsyncMock(side_effect=_edit_message),
                defer=AsyncMock(side_effect=_defer),
            )
            return types.SimpleNamespace(
                user=user,
                guild=guild,
                guild_id=guild.id if guild else 0,
                channel=None,
                channel_id=1001,
                client=client,
                message=msg,
                response=resp,
                followup=types.SimpleNamespace(send=AsyncMock(return_value=msg)),
                edit_original_response=AsyncMock(return_value=msg),
                data={},
            )

        def _wrap_msg(embed_or_embeds=None, view=None, *, interaction_user=None):
            rows = []
            if view is not None:
                row_nums = sorted({getattr(c, "row", 0) or 0 for c in view.children})
                for rnum in row_nums:
                    rows.append(
                        types.SimpleNamespace(
                            children=[c for c in view.children if (getattr(c, "row", 0) or 0) == rnum]
                        )
                    )
            if isinstance(embed_or_embeds, list):
                embeds = embed_or_embeds
            elif embed_or_embeds is not None:
                embeds = [embed_or_embeds]
            else:
                embeds = []
            meta = types.SimpleNamespace(user=interaction_user) if interaction_user is not None else None
            return types.SimpleNamespace(
                id=888123,
                embeds=embeds,
                components=rows,
                flags=types.SimpleNamespace(ephemeral=False),
                interaction_metadata=meta,
            )

        def _sent_text(mock_fn) -> str:
            if not mock_fn.call_args:
                return ""
            args = mock_fn.call_args.args
            return str(args[0] if args else mock_fn.call_args.kwargs.get("content", ""))

        try:
            core.fetch_proseka_card_image_bytes = lambda card, mode="normal": (b"PNGDATA", "dummy.png")
            core.build_dual_proseka_card_image_bytes = lambda card: (b"DUALPNG", "dual.png")
            core.build_10pull_grid_image_bytes = lambda drawn, banner="normal", tag="": (b"GRIDPNG", "grid.png")
            core.build_character_rank_flag_image_bytes = lambda info, eq: (b"FLAGPNG", "flag.png")

            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
                core.DATA_FILE = str(pathlib.Path(tmpdir) / "ddays_data.json")
                core._DATA_CACHE = None

                u_owner = _make_user(101, "주인유저")
                u_other = _make_user(303, "제삼자")
                u_map = {u_owner.id: u_owner, u_other.id: u_other}
                guild = types.SimpleNamespace(
                    id=555,
                    name="테스트서버",
                    member_count=2,
                    members=[u_owner, u_other],
                    get_member=lambda uid: u_map.get(uid),
                )
                client = types.SimpleNamespace(
                    user=_make_user(999, "norosi"),
                    get_user=lambda uid: u_map.get(uid),
                    owner_id=u_owner.id,
                    owner_ids={u_owner.id},
                    is_bot_owner_user=AsyncMock(side_effect=lambda u: getattr(u, "id", 0) == u_owner.id),
                )
                core.BOT_OWNER_ID = u_owner.id
                core.register_bot_owner_ids(u_owner.id)

                r4_cards = [c for c in core.PROSEKA_KR_CARDS if c.get("rarity_type") == "rarity_4"]
                r3_cards = [c for c in core.PROSEKA_KR_CARDS if c.get("rarity_type") == "rarity_3"]
                r2_cards = [c for c in core.PROSEKA_KR_CARDS if c.get("rarity_type") == "rarity_2"]
                r4 = dict(r4_cards[0])
                r3a = dict(r3_cards[0])
                r3b = dict(r3_cards[1])
                r2_pool = [dict(c) for c in r2_cards[:9]]

                # Find a female costume card whose origin_char_id != 1 for Wardrobe view_mode="costume" test
                cos_card = None
                for c in r4_cards:
                    cos_obj = core.get_costume_for_card(c.get("id"))
                    if cos_obj and cos_obj.get("gender") == "female" and int(cos_obj.get("origin_char_id", 0) or 0) != 1:
                        cos_card = dict(c)
                        cos_meta = cos_obj
                        break
                self.assertIsNotNone(cos_card)

                core.register_proseka_gacha_user(guild.id, u_owner.id)
                core.adjust_user_select_tickets(u_owner.id, 2, u_owner.display_name, u_owner.id, "test")
                d = core.load_data()
                prof = core.ensure_user_profile(d, u_owner.id, u_owner.display_name)
                prof["crystals"] = 50000
                u_cards = core.ensure_dict_path(d, "gacha_users", core.GLOBAL_GACHA_BUCKET, str(u_owner.id), "cards")
                # Seed >= 30 duplicate cards for multi-page DuplicateConvertConfirmView & MasterRankView
                for src in r2_cards[:18] + r3_cards[:15]:
                    entry = dict(src, count=3, level=1, master_rank=0, locked=False)
                    u_cards[str(entry["id"])] = entry
                u_cards[str(r4["id"])] = dict(r4, count=2, level=1, master_rank=0, locked=False)
                u_cards[str(cos_card["id"])] = dict(cos_card, count=1, level=1, master_rank=0, locked=False)
                core.save_data(d)
                ok_cos, _, _, _ = core.purchase_and_equip_costume(guild.id, u_owner.id, 1, cos_meta["costume_id"])
                self.assertTrue(ok_cos)

                pickup_cfg = dict(core.DEFAULT_CONFIG["gacha_pickup"])

                async def _run_all():
                    # 1. Verify _build_gacha_result_payload & _has_awakenable_result on ON vs OFF across pull shapes
                    cases = [
                        ("10pull_1x3", [dict(r3a)] + [dict(c) for c in r2_pool[:9]], 10, 2, 1, True, False),
                        ("10pull_2x3", [dict(r3a), dict(r3b)] + [dict(c) for c in r2_pool[:8]], 10, 3, 1, True, False),
                        ("10pull_4+2x3", [dict(r4), dict(r3a), dict(r3b)] + [dict(c) for c in r2_pool[:7]], 10, 4, 2, True, True),
                        ("1pull_3", [dict(r3a)], 1, 2, 1, True, False),
                        ("1pull_2", [dict(r2_pool[0])], 1, 1, 1, False, False),
                    ]
                    for label, drawn, pcnt, exp_on, exp_off, awk_on, awk_off in cases:
                        em_on, _, _, _ = await gacha._build_gacha_result_payload(
                            drawn, pickup_cfg, pcnt, u_owner, show_3star_illust=True
                        )
                        em_off, _, _, _ = await gacha._build_gacha_result_payload(
                            drawn, pickup_cfg, pcnt, u_owner, show_3star_illust=False
                        )
                        self.assertEqual(len(em_on), exp_on, f"{label} ON embed count")
                        self.assertEqual(len(em_off), exp_off, f"{label} OFF embed count")
                        if label == "1pull_3":
                            self.assertIsNone(em_off[0].image.url, "1pull ★3 with OFF must hide ★3 image")
                        elif label == "1pull_2":
                            self.assertIsNotNone(em_off[0].image.url, "1pull ★2 should still show ★2 card image")
                        v_on = gacha.GachaPullAgainView(u_owner, guild_id=guild.id, show_3star_illust=True)
                        v_on.bind_pull_result(drawn, pickup_cfg=pickup_cfg, pull_count=pcnt)
                        self.assertEqual(v_on._has_awakenable_result(), awk_on, f"{label} ON awakenable")
                        v_off = gacha.GachaPullAgainView(u_owner, guild_id=guild.id, show_3star_illust=False)
                        v_off.bind_pull_result(drawn, pickup_cfg=pickup_cfg, pull_count=pcnt)
                        self.assertEqual(v_off._has_awakenable_result(), awk_off, f"{label} OFF awakenable")

                    # 2. GachaPullAgainView restart recovery (including cross-row Row 3 + Row 4 dual button) & toggle_3star_illust
                    drawn_10_r3 = [dict(r3a, is_pickup=True, is_new=True)] + [dict(c) for c in r2_pool[:9]]
                    em_dual, _, _, _ = await gacha._build_gacha_result_payload(
                        drawn_10_r3, pickup_cfg, 10, u_owner, illust_mode="dual", show_3star_illust=True
                    )
                    pv_orig = gacha.GachaPullAgainView(u_owner, guild_id=guild.id, skip_anim=True, show_3star_illust=True)
                    pv_orig.bind_pull_result(drawn_10_r3, pickup_cfg=pickup_cfg, pull_count=10)
                    pv_orig.illust_mode = "dual"
                    pv_orig._refresh_components()
                    msg_on_dual = _wrap_msg(em_dual, pv_orig, interaction_user=u_owner)

                    pv_restored_on = gacha.GachaPullAgainView(u_owner, guild_id=guild.id, skip_anim=False, show_3star_illust=False)
                    pv_restored_on._restore_from_message(_make_interaction(u_owner, guild, client, msg_on_dual))
                    self.assertTrue(pv_restored_on.show_3star_illust)
                    self.assertTrue(pv_restored_on.skip_anim)
                    self.assertEqual(pv_restored_on.illust_mode, "dual")
                    self.assertEqual(len(pv_restored_on.drawn_cards), 10)
                    self.assertEqual(pv_restored_on.drawn_cards[0]["id"], r3a["id"])
                    self.assertTrue(pv_restored_on.drawn_cards[0].get("is_pickup"))
                    self.assertTrue(pv_restored_on.drawn_cards[0].get("is_new"))

                    tog_off_inter = _make_interaction(u_owner, guild, client, msg_on_dual)
                    await pv_restored_on.toggle_3star_illust.callback(tog_off_inter)
                    self.assertFalse(pv_restored_on.show_3star_illust)
                    self.assertTrue(tog_off_inter.edit_original_response.called)
                    edited_kw = tog_off_inter.edit_original_response.call_args.kwargs
                    edited_view = edited_kw["view"]
                    self.assertTrue(edited_view.has_components_v2())
                    off_comps = edited_view.to_components()
                    self.assertEqual(len([c for c in off_comps if c.get("type") == 17]), 1)
                    self.assertNotIn(pv_restored_on.normal_illust_btn, edited_view.children)

                    msg_off = types.SimpleNamespace(
                        id=1,
                        embeds=[],
                        components=off_comps,
                        flags=types.SimpleNamespace(components_v2=True),
                        interaction_metadata=types.SimpleNamespace(user=u_owner),
                    )
                    pv_restored_off = gacha.GachaPullAgainView(u_owner, guild_id=guild.id, show_3star_illust=True)
                    pv_restored_off._restore_from_message(
                        core.wrap_v2_compat_interaction(_make_interaction(u_owner, guild, client, msg_off))
                    )
                    self.assertFalse(pv_restored_off.show_3star_illust)
                    self.assertEqual(len(pv_restored_off.drawn_cards), 10)
                    tog_on_inter = _make_interaction(u_owner, guild, client, msg_off)
                    await pv_restored_off.toggle_3star_illust.callback(tog_on_inter)
                    self.assertTrue(pv_restored_off.show_3star_illust)
                    edited_on_kw = tog_on_inter.edit_original_response.call_args.kwargs
                    edited_on_view = edited_on_kw["view"]
                    self.assertTrue(edited_on_view.has_components_v2())
                    self.assertEqual(len([c for c in edited_on_view.to_components() if c.get("type") == 17]), 2)
                    self.assertIn(pv_restored_off.normal_illust_btn, edited_on_view.children)

                    # 3. Restore round-trips across all fixed Proseka views
                    # 3a) DuplicateConvertConfirmView (page 📄 2/N, filter R3_DOWN)
                    dup_prev = core.preview_duplicate_cards(guild.id, u_owner.id)
                    dup_v = gacha.DuplicateConvertConfirmView(guild.id, u_owner, dup_prev)
                    dup_v.filter_mode = "R3_DOWN"
                    dup_v.page = 1
                    dup_v.selected_ids.discard(str(r4["id"]))
                    dup_msg = _wrap_msg(dup_v.build_preview_embed(), dup_v, interaction_user=u_owner)
                    dup_r = gacha.DuplicateConvertConfirmView(guild.id, u_owner, dup_prev)
                    dup_r._restore_from_message(_make_interaction(u_owner, guild, client, dup_msg))
                    self.assertEqual(dup_r.filter_mode, "R3_DOWN")
                    self.assertEqual(dup_r.page, 1)
                    self.assertNotIn(str(r4["id"]), dup_r.selected_ids)

                    # 3b) GachaCeilingExchangeView
                    ceil_v = gacha.GachaCeilingExchangeView(u_owner, guild_id=guild.id)
                    ceil_v.unit_filter = "ALL"
                    ceil_v.unowned_only = True
                    ceil_v._reload_state()
                    ceil_v.page = 1
                    target_ceil_id = str(ceil_v.filtered_cards[16]["id"]) if len(ceil_v.filtered_cards) > 16 else ceil_v.selected_card_id
                    ceil_v.selected_card_id = target_ceil_id
                    ceil_v._refresh_components()
                    ceil_msg = _wrap_msg(ceil_v.build_embed(), ceil_v, interaction_user=u_owner)
                    ceil_r = gacha.GachaCeilingExchangeView(u_owner, guild_id=guild.id)
                    ceil_r._restore_from_message(_make_interaction(u_owner, guild, client, ceil_msg))
                    self.assertEqual(ceil_r.unit_filter, "ALL")
                    self.assertTrue(ceil_r.unowned_only)
                    self.assertEqual(ceil_r.page, 1)
                    self.assertEqual(ceil_r.selected_card_id, target_ceil_id)

                    # 3c) SelectListGachaView (page 1 must not be overwritten by pull_btn "(10/10)")
                    sel_v = gacha.SelectListGachaView(u_owner, guild_id=guild.id, skip_anim=True)
                    sel_v.unowned_only = True
                    sel_v._reload_state()
                    sel_v.page = 1
                    sel_v.selected_ids = [str(c["id"]) for c in sel_v.filtered_cards[:10]]
                    sel_v._refresh_components()
                    self.assertIn("(10/10)", sel_v.pull_btn.label)
                    sel_msg = _wrap_msg(sel_v.build_embed(), sel_v, interaction_user=u_owner)
                    sel_r = gacha.SelectListGachaView(u_owner, guild_id=guild.id, skip_anim=False)
                    sel_r._restore_from_message(_make_interaction(u_owner, guild, client, sel_msg))
                    self.assertEqual(sel_r.page, 1)
                    self.assertTrue(sel_r.unowned_only)
                    self.assertTrue(sel_r.skip_anim)
                    self.assertEqual(sel_r.selected_ids, sel_v.selected_ids)

                    # 3d) CharacterRankView
                    cr_v = gacha.CharacterRankView(u_owner, guild_id=guild.id, initial_char_id=r4["char_id"])
                    cr_emb, _ = await cr_v.build_embed_and_file()
                    cr_msg = _wrap_msg(cr_emb, cr_v, interaction_user=u_owner)
                    cr_r = gacha.CharacterRankView(u_owner, guild_id=guild.id)
                    cr_r._restore_from_message(_make_interaction(u_owner, guild, client, cr_msg))
                    self.assertEqual(cr_r.selected_char_id, r4["char_id"])
                    self.assertEqual(cr_r.selected_unit, core.CHARACTER_MAP[r4["char_id"]]["unit"])

                    # 3e) MyInventoryView sort_mode="star3_first"
                    inv_v = gacha.MyInventoryView(u_owner, list(u_cards.values()), guild_id=guild.id)
                    inv_v.apply_filters_and_sort("star3_first")
                    inv_msg = _wrap_msg(inv_v.build_embed(), inv_v, interaction_user=u_owner)
                    inv_r = gacha.MyInventoryView(u_owner, list(u_cards.values()), guild_id=guild.id)
                    inv_r._restore_from_message(_make_interaction(u_owner, guild, client, inv_msg))
                    self.assertEqual(inv_r.sort_mode, "star3_first")

                    # 3f) CharacterCostumeWardrobeView illust_stage + view_mode="costume"
                    wd_v = gacha.CharacterCostumeWardrobeView(u_owner, guild_id=guild.id, initial_char_id=1)
                    wd_v.view_mode = "costume"
                    wd_v.illust_stage = "after_training"
                    wd_msg = _wrap_msg(wd_v.build_embed(), wd_v, interaction_user=u_owner)
                    wd_r = gacha.CharacterCostumeWardrobeView(u_owner, guild_id=guild.id, initial_char_id=1)
                    wd_r._restore_from_message(_make_interaction(u_owner, guild, client, wd_msg))
                    self.assertEqual(wd_r.illust_stage, "after_training")
                    self.assertEqual(wd_r.view_mode, "costume")

                    # 3g) MasterRankView illust_stage="after_training"
                    mr_v = gacha.MasterRankView(u_owner, guild_id=guild.id, initial_card_id=str(r4["id"]))
                    mr_v.illust_stage = "after_training"
                    mr_msg = _wrap_msg(mr_v.build_embed(), mr_v, interaction_user=u_owner)
                    mr_r = gacha.MasterRankView(u_owner, guild_id=guild.id)
                    mr_r._restore_from_message(_make_interaction(u_owner, guild, client, mr_msg))
                    self.assertEqual(mr_r.illust_stage, "after_training")
                    self.assertEqual(mr_r.selected_card_id, str(r4["id"]))

                    # 3h) ProsekaRatePaginationView
                    rate_v = gacha.ProsekaRatePaginationView(pickup_cfg=pickup_cfg, banner_type="fes")
                    rate_v.all_prob_cards = core.calculate_card_probabilities(pickup_cfg, banner_type="fes")
                    rate_v._apply_filter("R4")
                    rate_v.current_page = 1
                    rate_msg = _wrap_msg(rate_v.build_embed(), rate_v, interaction_user=u_owner)
                    rate_r = gacha.ProsekaRatePaginationView(pickup_cfg=pickup_cfg, banner_type="normal")
                    rate_r._restore_from_message(_make_interaction(u_owner, guild, client, rate_msg))
                    self.assertEqual(rate_r.banner_type, "fes")
                    self.assertEqual(rate_r.current_filter_val, "R4")
                    self.assertEqual(rate_r.current_page, 1)

                    # 3i) SekaiLiveView
                    live_song_id = core.PROSEKA_LIVE_SONGS[2]["id"]
                    live_v = gacha.SekaiLiveView(u_owner, guild_id=guild.id, initial_song_id=live_song_id)
                    live_msg = _wrap_msg(live_v.build_embed(), live_v, interaction_user=u_owner)
                    live_r = gacha.SekaiLiveView(u_owner, guild_id=guild.id)
                    live_r._restore_from_message(_make_interaction(u_owner, guild, client, live_msg))
                    self.assertEqual(live_r.selected_song_id, live_song_id)

                    # 3j) SimpleCardIllustToggleView (normal -> dual)
                    sim_t_v = gacha.SimpleCardIllustToggleView(r4, initial_mode="normal")
                    sim_t_v.current_mode = "dual"
                    sim_t_v.update_buttons()
                    sim_emb = discord.Embed(title=f"🖼️ [특훈 전·후] [{r4['prefix']}] {r4['char_name']}")
                    sim_msg = _wrap_msg(sim_emb, sim_t_v, interaction_user=u_owner)
                    sim_t_r = gacha.SimpleCardIllustToggleView(None)
                    sim_t_r._restore_from_message(_make_interaction(u_owner, guild, client, sim_msg))
                    self.assertEqual(sim_t_r.current_mode, "dual")

                    # 4. Expired trade & destiny reroll guards
                    trade_v = gacha.CardTradeAcceptView(guild.id, u_other, u_other, r4, r3a)
                    trade_inter = _make_interaction(u_other, guild, client)
                    await trade_v.cancel_trade.callback(trade_inter)
                    self.assertTrue(trade_inter.response.send_message.called)
                    self.assertIn("만료", _sent_text(trade_inter.response.send_message))
                    self.assertFalse(trade_inter.edit_original_response.called)

                    dest_v = gacha.DestinyRerollView(u_owner, guild.id, pickup_cfg, "normal", first_set=[])
                    dest_inter = _make_interaction(u_owner, guild, client)
                    await dest_v.confirm_set.callback(dest_inter)
                    self.assertTrue(dest_inter.response.send_message.called)
                    self.assertIn("세션이 만료", _sent_text(dest_inter.response.send_message))

                asyncio.run(_run_all())
        finally:
            core.fetch_proseka_card_image_bytes = orig_fetch_img
            core.build_dual_proseka_card_image_bytes = orig_dual_img
            core.build_10pull_grid_image_bytes = orig_grid_img
            core.build_character_rank_flag_image_bytes = orig_flag_img
            core.flush_and_wait_persist(timeout=3.0)
            core.DATA_FILE = orig_data_file
            core._DATA_CACHE = orig_cache
            core.BOT_OWNER_ID = orig_owner_id
            core._RUNTIME_OWNER_IDS.clear()
            core._RUNTIME_OWNER_IDS.update(orig_runtime_owners)

    def test_logger_webhook_app_delivery_retry_and_fallback(self):
        import asyncio
        import io
        import types
        from unittest.mock import AsyncMock
        import discord
        from cogs import logger as logger_cog

        # 1) Constants, username sanitization & murosi identity builder (uses bot avatar, not guild icon)
        self.assertEqual(logger_cog.SERVER_LOG_WEBHOOK_NAME, "무로시")
        sanitized = logger_cog._sanitize_log_webhook_username("Discord Clyde @everyone here\n```test```")
        self.assertNotIn("\n", sanitized)
        self.assertNotIn("```", sanitized)
        self.assertNotIn("discord", sanitized.lower())
        self.assertNotIn("clyde", sanitized.lower())
        self.assertNotIn("everyone", sanitized.lower())
        self.assertNotIn("here", sanitized.lower())
        self.assertLessEqual(len(sanitized), 80)
        self.assertEqual(logger_cog._sanitize_log_webhook_username("a"), "무로시")

        replace_calls: list[tuple[str | None, int | None]] = []

        def _fake_replace(*, format=None, size=None):
            replace_calls.append((format, size))
            return types.SimpleNamespace(
                url="https://cdn.discordapp.com/avatars/999111/murosi_pfp.png?size=256",
                read=AsyncMock(return_value=b"PNG_MUROSI_AVATAR"),
            )

        bot_av_asset = types.SimpleNamespace(
            url="https://cdn.discordapp.com/avatars/999111/murosi_pfp.webp?size=1024",
            read=AsyncMock(return_value=b"WEBP_MUROSI_AVATAR"),
            replace=_fake_replace,
        )
        me_av_asset = types.SimpleNamespace(
            url="https://cdn.discordapp.com/guilds/8801/users/999111/avatars/me_pfp.gif?size=512",
            read=AsyncMock(return_value=b"GIF_ME_AVATAR"),
        )
        bot_with_av = types.SimpleNamespace(
            user=types.SimpleNamespace(id=999111, display_avatar=bot_av_asset, avatar=None),
        )
        g_with_icon = types.SimpleNamespace(
            id=8801,
            name="테스트길드",
            icon=types.SimpleNamespace(url="https://cdn.discordapp.com/icons/8801/guild_icon.png"),
            me=types.SimpleNamespace(id=999111, display_avatar=me_av_asset, avatar=None),
        )

        u_name, u_av = logger_cog.build_server_log_webhook_identity(g_with_icon, "messages", bot=bot_with_av)
        self.assertEqual(u_name, "무로시")
        self.assertEqual(u_av, "https://cdn.discordapp.com/avatars/999111/murosi_pfp.png")

        # Falls back to guild.me.display_avatar when bot is None
        u_name2, u_av2 = logger_cog.build_server_log_webhook_identity(g_with_icon, bot=None)
        self.assertEqual(u_name2, "무로시")
        self.assertEqual(u_av2, "https://cdn.discordapp.com/guilds/8801/users/999111/avatars/me_pfp.png")

        async def _run():
            logger_cog._LOG_WEBHOOK_CACHE.clear()
            logger_cog._LOG_WEBHOOK_LOCKS.clear()
            logger_cog._LOG_WEBHOOK_PERM_NOTICED_CHANNELS.clear()
            logger_cog._LOG_WEBHOOK_AVATAR_BYTES_CACHE.clear()
            logger_cog._LOG_WEBHOOK_HAS_UPLOADED_AVATAR.clear()
            try:
                def _make_guild_and_channel(ch_id: int, *, manage_webhooks: bool):
                    wh_holder = {"list": [], "created": []}
                    perms = types.SimpleNamespace(manage_webhooks=manage_webhooks)
                    guild = types.SimpleNamespace(
                        id=8801,
                        name="테스트길드",
                        icon=types.SimpleNamespace(url="https://cdn.discordapp.com/icons/8801/guild_icon.png"),
                        me=types.SimpleNamespace(id=999111, display_avatar=me_av_asset, avatar=None),
                    )

                    async def _webhooks():
                        return list(wh_holder["list"])

                    async def _create_webhook(*, name, reason=None, avatar=None):
                        wh = types.SimpleNamespace(
                            id=ch_id * 10 + len(wh_holder["created"]) + 1,
                            name=name,
                            token=f"tok-{len(wh_holder['created']) + 1}",
                            avatar="set" if avatar else None,
                            user=bot_with_av.user,
                            edit=AsyncMock(),
                            send=AsyncMock(return_value=types.SimpleNamespace(id=7001)),
                        )
                        wh.edit.return_value = wh
                        wh_holder["created"].append(wh)
                        wh_holder["list"].append(wh)
                        return wh

                    ch = types.SimpleNamespace(
                        id=ch_id,
                        name="감사로그",
                        mention=f"<#{ch_id}>",
                        guild=guild,
                        permissions_for=lambda _m: perms,
                        webhooks=AsyncMock(side_effect=_webhooks),
                        create_webhook=AsyncMock(side_effect=_create_webhook),
                        send=AsyncMock(return_value=types.SimpleNamespace(id=6001)),
                    )
                    guild.get_channel = lambda cid: ch if cid == ch_id else None
                    return guild, ch, perms, wh_holder

                # 2) Webhook creation requests 256px PNG, passes name="무로시" and avatar bytes, omits avatar_url override
                guild_ok, ch_ok, perms_ok, wh_holder = _make_guild_and_channel(9101, manage_webhooks=True)
                disp = logger_cog._ServerLogChannelDispatcher(ch_ok, guild=guild_ok, category_key="messages", bot=bot_with_av)
                await disp.send(embed=discord.Embed(title="삭제 로그"))
                await disp.send(embed=discord.Embed(title="수정 로그"))

                self.assertEqual(replace_calls, [("png", 256)])
                self.assertEqual(disp.last_delivery_mode, "webhook")
                self.assertEqual(ch_ok.send.await_count, 0)
                self.assertEqual(ch_ok.webhooks.await_count, 1)
                self.assertEqual(ch_ok.create_webhook.await_count, 1)
                self.assertEqual(ch_ok.create_webhook.call_args.kwargs["name"], "무로시")
                self.assertEqual(ch_ok.create_webhook.call_args.kwargs["avatar"], b"PNG_MUROSI_AVATAR")
                wh1 = wh_holder["created"][0]
                self.assertEqual(wh1.send.await_count, 2)
                first_kw = wh1.send.call_args_list[0].kwargs
                self.assertNotIn("content", first_kw)
                self.assertNotIn("avatar_url", first_kw)
                self.assertEqual(first_kw["username"], "무로시")
                self.assertTrue(first_kw["wait"])
                self.assertIsInstance(first_kw["allowed_mentions"], discord.AllowedMentions)
                self.assertNotIn("embed", first_kw)
                self.assertTrue(core.is_layout_view(first_kw["view"]))

                # 2-a) HTTP 400 rejection on V2 webhook send falls back cleanly to V1 embed delivery
                resp_400 = types.SimpleNamespace(status=400, reason="Bad Request")
                wh_fb = types.SimpleNamespace(
                    id=5998,
                    name="무로시",
                    token="tok-fb",
                    avatar=None,
                    user=bot_with_av.user,
                    send=AsyncMock(side_effect=[discord.HTTPException(resp_400, "components v2 unsupported"), types.SimpleNamespace(id=7998)]),
                )
                await core.send_webhook_v2(wh_fb, embed=discord.Embed(title="V1 폴백 로그"), username="무로시", wait=True)
                self.assertEqual(wh_fb.send.await_count, 2)
                self.assertTrue(core.is_layout_view(wh_fb.send.call_args_list[0].kwargs["view"]))
                self.assertIsInstance(wh_fb.send.call_args_list[1].kwargs["embed"], discord.Embed)

                # 2-b) When avatar upload is unavailable (no read & wh.avatar is None), pass cleaned .png avatar_url
                no_read_asset = types.SimpleNamespace(
                    url="https://cdn.discordapp.com/avatars/999222/fallback_pfp.webp?size=1024",
                )
                bot_no_read = types.SimpleNamespace(
                    user=types.SimpleNamespace(id=999222, display_avatar=no_read_asset, avatar=None),
                )
                guild_nr, ch_nr, _, nr_holder = _make_guild_and_channel(9106, manage_webhooks=True)
                guild_nr.me = types.SimpleNamespace(id=999222, display_avatar=no_read_asset, avatar=None)
                disp_nr = logger_cog._ServerLogChannelDispatcher(ch_nr, guild=guild_nr, category_key="messages", bot=bot_no_read)
                await disp_nr.send(embed=discord.Embed(title="URL 폴백 로그"))
                self.assertEqual(disp_nr.last_delivery_mode, "webhook")
                nr_wh = nr_holder["created"][0]
                self.assertEqual(nr_wh.send.call_args.kwargs["avatar_url"], "https://cdn.discordapp.com/avatars/999222/fallback_pfp.png")

                # 3) Legacy "서버 감사 로그" webhook is upgraded to "무로시" with avatar bytes
                guild_leg, ch_leg, _, leg_holder = _make_guild_and_channel(9104, manage_webhooks=True)
                legacy_wh = types.SimpleNamespace(
                    id=5999,
                    name="서버 감사 로그",
                    token="tok-leg",
                    avatar=None,
                    user=bot_with_av.user,
                    edit=AsyncMock(),
                    send=AsyncMock(return_value=types.SimpleNamespace(id=7999)),
                )
                legacy_wh.edit.return_value = legacy_wh
                leg_holder["list"].append(legacy_wh)
                disp_leg = logger_cog._ServerLogChannelDispatcher(ch_leg, guild=guild_leg, category_key="messages", bot=bot_with_av)
                await disp_leg.send(embed=discord.Embed(title="업그레이드 로그"))
                self.assertEqual(disp_leg.last_delivery_mode, "webhook")
                self.assertEqual(ch_leg.create_webhook.await_count, 0)
                self.assertEqual(legacy_wh.edit.await_count, 1)
                self.assertEqual(legacy_wh.edit.call_args.kwargs["name"], "무로시")
                self.assertEqual(legacy_wh.edit.call_args.kwargs["avatar"], b"PNG_MUROSI_AVATAR")
                self.assertNotIn("avatar_url", legacy_wh.send.call_args.kwargs)

                # 4) NotFound retry recreates webhook and resets discord.File
                captured_bytes = []

                async def _wh1_not_found(**kw):
                    _ = kw["file"].fp.read()
                    resp = types.SimpleNamespace(status=404, reason="Not Found")
                    raise discord.NotFound(resp, {"code": 10015, "message": "Unknown Webhook"})

                wh1.send = AsyncMock(side_effect=_wh1_not_found)
                orig_create = ch_ok.create_webhook.side_effect

                async def _create_wh_capture(*, name, reason=None, avatar=None):
                    new_wh = await orig_create(name=name, reason=reason, avatar=avatar)

                    async def _wh2_ok(**kw):
                        captured_bytes.append(kw["file"].fp.read())
                        return types.SimpleNamespace(id=7002)

                    new_wh.send = AsyncMock(side_effect=_wh2_ok)
                    return new_wh

                ch_ok.create_webhook = AsyncMock(side_effect=_create_wh_capture)
                wh_holder["list"].clear()
                f_obj = discord.File(io.BytesIO(b"hello log"), filename="deleted.txt")
                await disp.send(embed=discord.Embed(title="대량 삭제"), file=f_obj)
                self.assertEqual(disp.last_delivery_mode, "webhook")
                self.assertEqual(captured_bytes, [b"hello log"])
                self.assertEqual(ch_ok.send.await_count, 0)
                self.assertEqual(len(wh_holder["created"]), 2)

                # 5) NO bot fallback when manage_webhooks=False -> 1-time permission notice per channel
                guild_np, ch_np, perms_np, _ = _make_guild_and_channel(9102, manage_webhooks=False)
                disp_np = logger_cog._ServerLogChannelDispatcher(ch_np, guild=guild_np, category_key="mod_admin", bot=bot_with_av)
                res1 = await disp_np.send(embed=discord.Embed(title="절대봇으로보내면안됨1"))
                res2 = await disp_np.send(embed=discord.Embed(title="절대봇으로보내면안됨2"))
                self.assertIsNone(res1)
                self.assertIsNone(res2)
                self.assertEqual(disp_np.last_delivery_mode, "blocked_permission")
                self.assertEqual(ch_np.send.await_count, 1)
                def _v2_kw_text(kw):
                    def _walk(nodes):
                        out = []
                        for n in nodes or []:
                            if isinstance(n, dict):
                                if n.get("type") == 10:
                                    out.append(str(n.get("content") or ""))
                                out.extend(_walk(n.get("components")))
                                if isinstance(n.get("accessory"), dict):
                                    out.extend(_walk([n["accessory"]]))
                        return out
                    if "embed" in kw and kw["embed"] is not None:
                        return f"{kw['embed'].title or ''}\n{kw['embed'].description or ''}"
                    return "\n".join(_walk(kw["view"].to_components()))

                notice_kw = ch_np.send.call_args.kwargs
                self.assertTrue(core.is_layout_view(notice_kw["view"]))
                notice_txt = _v2_kw_text(notice_kw)
                self.assertIn("⚠️ 감사 로그 웹훅 권한 안내", notice_txt)
                self.assertIn("무로시", notice_txt)
                self.assertIn("Manage Webhooks", notice_txt)
                self.assertNotIn("절대봇으로보내면안됨", notice_txt)

                # emit_perm_notice=False sends 0 messages to channel
                guild_silent, ch_silent, _, _ = _make_guild_and_channel(9105, manage_webhooks=False)
                disp_silent = logger_cog._ServerLogChannelDispatcher(
                    ch_silent, guild=guild_silent, category_key="mod_admin", bot=bot_with_av, emit_perm_notice=False
                )
                await disp_silent.send(embed=discord.Embed(title="테스트 로그"))
                self.assertEqual(disp_silent.last_delivery_mode, "blocked_permission")
                self.assertEqual(ch_silent.send.await_count, 0)

                # After permission granted and webhook succeeds, notice flag clears so future revocation notifies once again
                perms_np.manage_webhooks = True
                await disp_np.send(embed=discord.Embed(title="복구 후 정상 로그"))
                self.assertEqual(disp_np.last_delivery_mode, "webhook")
                self.assertNotIn(9102, logger_cog._LOG_WEBHOOK_PERM_NOTICED_CHANNELS)

                perms_np.manage_webhooks = False
                logger_cog._LOG_WEBHOOK_CACHE.pop(9102, None)
                await disp_np.send(embed=discord.Embed(title="재회수 로그1"))
                await disp_np.send(embed=discord.Embed(title="재회수 로그2"))
                self.assertEqual(disp_np.last_delivery_mode, "blocked_permission")
                self.assertEqual(ch_np.send.await_count, 2)

                # 6) Generic Exception during webhook send -> NO bot fallback, webhook_failed, 1-time notice
                guild_err, ch_err, _, err_holder = _make_guild_and_channel(9103, manage_webhooks=True)
                disp_err = logger_cog._ServerLogChannelDispatcher(ch_err, guild=guild_err, category_key="mod_admin", bot=bot_with_av)

                async def _create_err_wh(*, name, reason=None, avatar=None):
                    wh = types.SimpleNamespace(
                        id=6000,
                        name=name,
                        token="tok-err",
                        avatar="set",
                        user=bot_with_av.user,
                        edit=AsyncMock(),
                        send=AsyncMock(side_effect=RuntimeError("boom")),
                    )
                    wh.edit.return_value = wh
                    err_holder["created"].append(wh)
                    err_holder["list"].append(wh)
                    return wh

                ch_err.create_webhook = AsyncMock(side_effect=_create_err_wh)
                await disp_err.send(embed=discord.Embed(title="예외 로그1"))
                await disp_err.send(embed=discord.Embed(title="예외 로그2"))
                self.assertEqual(disp_err.last_delivery_mode, "webhook_failed")
                self.assertEqual(ch_err.send.await_count, 1)
                self.assertTrue(core.is_layout_view(ch_err.send.call_args.kwargs["view"]))
                self.assertIn("⚠️ 감사 로그 웹훅 권한 안내", _v2_kw_text(ch_err.send.call_args.kwargs))

                # 7) Cache eviction listeners on LoggerCog
                cog = logger_cog.LoggerCog(bot_with_av)
                logger_cog._LOG_WEBHOOK_CACHE[9101] = wh1
                logger_cog._LOG_WEBHOOK_HAS_UPLOADED_AVATAR.add(wh1.id)
                logger_cog._LOG_WEBHOOK_PERM_NOTICED_CHANNELS.add(9101)
                await cog.on_webhooks_update(ch_ok)
                self.assertNotIn(9101, logger_cog._LOG_WEBHOOK_CACHE)
                self.assertNotIn(wh1.id, logger_cog._LOG_WEBHOOK_HAS_UPLOADED_AVATAR)
                self.assertNotIn(9101, logger_cog._LOG_WEBHOOK_PERM_NOTICED_CHANNELS)

                logger_cog._LOG_WEBHOOK_CACHE[9101] = wh1
                logger_cog._LOG_WEBHOOK_HAS_UPLOADED_AVATAR.add(wh1.id)
                logger_cog._LOG_WEBHOOK_LOCKS[9101] = asyncio.Lock()
                logger_cog._LOG_WEBHOOK_PERM_NOTICED_CHANNELS.add(9101)
                await cog.on_guild_channel_delete(ch_ok)
                self.assertNotIn(9101, logger_cog._LOG_WEBHOOK_CACHE)
                self.assertNotIn(wh1.id, logger_cog._LOG_WEBHOOK_HAS_UPLOADED_AVATAR)
                self.assertNotIn(9101, logger_cog._LOG_WEBHOOK_LOCKS)
                self.assertNotIn(9101, logger_cog._LOG_WEBHOOK_PERM_NOTICED_CHANNELS)

                # 8) ServerLogHubView embed shows 무로시 webhook mode vs 권한 필요 (봇 기본 전송 미사용)
                perms_ok.manage_webhooks = True
                hub_ok = logger_cog.ServerLogHubView(guild_ok, {"enabled": True, "channel_id": 9101})
                self.assertIn("무로시", hub_ok.build_embed().description)
                self.assertIn("전용 웹훅 앱", hub_ok.build_embed().description)
                hub_ok_det = logger_cog.ServerLogHubView(guild_ok, {"enabled": True, "channel_id": 9101}, selected_category="messages")
                self.assertIn("무로시", hub_ok_det.build_embed().description)

                perms_np.manage_webhooks = False
                hub_fb = logger_cog.ServerLogHubView(guild_np, {"enabled": True, "channel_id": 9102})
                self.assertIn("웹훅 권한 필요", hub_fb.build_embed().description)
                self.assertIn("봇 기본 전송 미사용", hub_fb.build_embed().description)
                hub_fb_det = logger_cog.ServerLogHubView(guild_np, {"enabled": True, "channel_id": 9102}, selected_category="messages")
                self.assertIn("웹훅 권한 필요", hub_fb_det.build_embed().description)

                hub_empty = logger_cog.ServerLogHubView(guild_np, {"enabled": False, "channel_id": None})
                self.assertIn("채널 지정 시 자동 생성", hub_empty.build_embed().description)
                self.assertIn("무로시", hub_empty.build_embed().description)
            finally:
                logger_cog._LOG_WEBHOOK_CACHE.clear()
                logger_cog._LOG_WEBHOOK_LOCKS.clear()
                logger_cog._LOG_WEBHOOK_PERM_NOTICED_CHANNELS.clear()
                logger_cog._LOG_WEBHOOK_AVATAR_BYTES_CACHE.clear()
                logger_cog._LOG_WEBHOOK_HAS_UPLOADED_AVATAR.clear()

        asyncio.run(_run())

    def test_server_audit_log_no_truncation_no_collapsible_and_clean_split(self):
        import types
        from unittest.mock import AsyncMock
        import discord
        from cogs import logger as logger_cog

        def _extract_td_texts(nodes):
            out = []
            for n in (nodes or []):
                if not isinstance(n, dict):
                    continue
                if n.get("type") == 10 and isinstance(n.get("content"), str):
                    out.append(n["content"])
                if isinstance(n.get("components"), list):
                    out.extend(_extract_td_texts(n["components"]))
            return out

        async def _run():
            sent_payloads = []

            async def _wh_send(**kw):
                sent_payloads.append(kw)
                return types.SimpleNamespace(id=7000 + len(sent_payloads))

            wh = types.SimpleNamespace(
                id=8801,
                name="무로시",
                token="tok-audit-notrunc",
                avatar="set",
                user=types.SimpleNamespace(id=999111),
                send=AsyncMock(side_effect=_wh_send),
            )
            perms = types.SimpleNamespace(manage_webhooks=True, view_channel=True, send_messages=True)
            bot_obj = types.SimpleNamespace(user=types.SimpleNamespace(id=999111, display_avatar=None, avatar=None))
            guild = types.SimpleNamespace(id=9201, name="감사로그검증서버", icon=None, me=bot_obj.user)
            ch = types.SimpleNamespace(
                id=9202,
                name="감사로그",
                guild=guild,
                permissions_for=lambda _m: perms,
                webhooks=AsyncMock(return_value=[wh]),
                create_webhook=AsyncMock(),
                send=AsyncMock(),
            )
            guild.get_channel = lambda cid: ch if cid == 9202 else None

            logger_cog._LOG_WEBHOOK_CACHE.clear()
            logger_cog._LOG_WEBHOOK_LOCKS.clear()
            logger_cog._LOG_WEBHOOK_PERM_NOTICED_CHANNELS.clear()
            logger_cog._LOG_WEBHOOK_CACHE[9202] = wh
            logger_cog._LOG_WEBHOOK_HAS_UPLOADED_AVATAR.add(8801)
            try:
                disp = logger_cog._ServerLogChannelDispatcher(ch, guild=guild, category_key="messages", bot=bot_obj)

                # 1) 2,500-char deleted message log with attachment section -> 1 message, zero Collapsible(type 24), 100% preserved
                del_body = ("삭제원본줄-" * 200) + "FINAL_DEL_MARKER_END"
                self.assertGreater(len(del_body), 1200)
                emb_del = discord.Embed(
                    title="🗑️ 메시지 삭제",
                    description=(
                        "👤 **작성자:** <@123> (`유저` / **ID: `123`**)\n"
                        "📢 **채널:** <#456> (**메시지 ID: `789`**)\n"
                        "👮 **삭제 실행자:** 작성자 본인 (또는 시스템)\n\n"
                        f"📝 **삭제된 내용 원본:**\n```text\n{logger_cog._escape_codeblock_text(del_body)}\n```\n\n"
                        "📎 **삭제된 첨부파일 및 미디어:**\n• [proof.png](https://example.com/proof.png)"
                    ),
                    color=discord.Color.red(),
                )
                sent_payloads.clear()
                await disp.send(embed=emb_del)
                self.assertEqual(len(sent_payloads), 1)
                v2_del = sent_payloads[0]["view"].to_components()
                self.assertFalse(core.has_v2_collapsible(v2_del), "Audit log must never auto-collapse")
                del_txt = "\n".join(_extract_td_texts(v2_del))
                self.assertIn("FINAL_DEL_MARKER_END", del_txt)
                self.assertIn("proof.png", del_txt)
                self.assertIn(del_body, del_txt)

                # 2) Long edit log (~5,800 chars: 2,800 before + 2,800 after) -> clean multi-part split, balanced fences, <= 4000 chars each
                before_msg = ("수정전-" * 695) + "BEFORE_END_MARK"
                after_msg = ("수정후-" * 695) + "AFTER_END_MARK"
                emb_edit = discord.Embed(
                    title="✏️ 메시지 수정",
                    description=(
                        "👤 **작성자:** <@123> (`유저` / **ID: `123`**)\n"
                        "📢 **채널:** <#456>\n\n"
                        f"🔴 **수정 전 (원본 내용):**\n```text\n{logger_cog._escape_codeblock_text(before_msg)}\n```\n"
                        f"🟢 **수정 후 (변경 내용):**\n```text\n{logger_cog._escape_codeblock_text(after_msg)}\n```"
                    ),
                    color=discord.Color.gold(),
                )
                sent_payloads.clear()
                await disp.send(embed=emb_edit)
                self.assertGreaterEqual(len(sent_payloads), 2)
                combined_parts = []
                for idx, kw in enumerate(sent_payloads, start=1):
                    v2_p = kw["view"].to_components()
                    self.assertFalse(core.has_v2_collapsible(v2_p))
                    part_texts = _extract_td_texts(v2_p)
                    part_joined = "\n".join(part_texts)
                    self.assertLessEqual(sum(len(t) for t in part_texts), 4000, f"Part {idx} exceeded 4000 chars")
                    self.assertEqual(part_joined.count("```") % 2, 0, f"Part {idx} has unbalanced code fence")
                    combined_parts.append(part_joined)
                all_edit_txt = "\n".join(combined_parts)
                self.assertIn("BEFORE_END_MARK", all_edit_txt)
                self.assertIn("AFTER_END_MARK", all_edit_txt)

                # 3) Triple backtick escaping prevents premature code block breakout
                tricky = "hello ```text\nbreak``` world"
                escaped = logger_cog._escape_codeblock_text(tricky)
                self.assertNotIn("```", escaped)
                wrapped = f"```text\n{escaped}\n```"
                self.assertEqual(wrapped.count("```"), 2)

                # 4) Ultra-long audit log (>6 parts, ~25,000 chars) caps at 6 parts and attaches audit_log_full.txt
                mega_lines = [f"줄-{i:04d}: " + ("가" * 60) for i in range(360)] + ["MEGA_FINAL_TAIL_MARKER"]
                mega_emb = discord.Embed(
                    title="🗑️ 메시지 삭제",
                    description="📝 **삭제된 내용 원본:**\n```text\n" + "\n".join(mega_lines) + "\n```",
                    color=discord.Color.red(),
                )
                sent_payloads.clear()
                await disp.send(embed=mega_emb)
                self.assertEqual(len(sent_payloads), 6)
                last_files = sent_payloads[-1].get("files") or []
                self.assertEqual(len(last_files), 1)
                self.assertEqual(last_files[0].filename, "audit_log_full.txt")
                last_files[0].fp.seek(0)
                full_txt = last_files[0].fp.read().decode("utf-8")
                self.assertIn("MEGA_FINAL_TAIL_MARKER", full_txt)
                self.assertIn("줄-0000:", full_txt)
            finally:
                logger_cog._LOG_WEBHOOK_CACHE.clear()
                logger_cog._LOG_WEBHOOK_LOCKS.clear()
                logger_cog._LOG_WEBHOOK_PERM_NOTICED_CHANNELS.clear()
                logger_cog._LOG_WEBHOOK_HAS_UPLOADED_AVATAR.clear()

        asyncio.run(_run())


class TestFishingBanners(unittest.TestCase):
    def _setup_temp_env(self):
        import tempfile
        tmpdir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        orig_data_file = core.DATA_FILE
        orig_cache = core._DATA_CACHE
        orig_owner_id = core.BOT_OWNER_ID
        orig_runtime_owners = set(core._RUNTIME_OWNER_IDS)
        core.DATA_FILE = str(pathlib.Path(tmpdir.name) / "ddays_data.json")
        core._DATA_CACHE = None
        fishing_core.clear_fishing_cooldown()

        def _cleanup():
            fishing_core.clear_fishing_cooldown()
            core.flush_and_wait_persist(timeout=3.0)
            core.DATA_FILE = orig_data_file
            core._DATA_CACHE = orig_cache
            core.BOT_OWNER_ID = orig_owner_id
            core._RUNTIME_OWNER_IDS.clear()
            core._RUNTIME_OWNER_IDS.update(orig_runtime_owners)
            tmpdir.cleanup()

        return _cleanup

    def test_global_banner_schema_and_rotation(self):
        import datetime

        cleanup = self._setup_temp_env()
        try:
            self.assertEqual(
                set(fishing_core.FISHING_BANNERS.keys()),
                {"standard", "all_weather", "star_up", "trophy_variant"},
            )
            norm = core.normalize_data({"fishing_banner": {"mode": "bad_mode", "banner_id": "invalid_banner"}})
            self.assertEqual(norm["fishing_banner"]["mode"], "manual")
            self.assertEqual(norm["fishing_banner"]["banner_id"], "standard")

            for b_id in fishing_core.FISHING_BANNERS:
                eff = fishing_core.set_global_fishing_banner(b_id, mode="manual", updated_by="101")
                self.assertEqual(eff["id"], b_id)
                self.assertFalse(eff["is_auto_rotation"])
                self.assertEqual(fishing_core.get_active_fishing_banner_id(), b_id)
                # Verify global banner applies to different users equally
                for uid in (2001, 2002):
                    summary = fishing_core.get_user_fishing_summary(100, uid, f"유저{uid}")
                    self.assertEqual(summary["banner"]["id"], b_id)
                    params = fishing_core.prepare_cast_parameters(100, uid, f"유저{uid}")
                    self.assertEqual(params["banner_id"], b_id)
                    self.assertEqual(params["banner"]["id"], b_id)

            # Verify KST 2-hour rotation covers all 4 banners across 4 consecutive 2-hour slots
            rotated_ids = []
            for h in (0, 2, 4, 6):
                dt = datetime.datetime(2026, 12, 9, h, 30, tzinfo=core.KST)
                eff_rot = fishing_core.resolve_effective_fishing_banner({"mode": "time_rotation"}, now_dt=dt)
                self.assertTrue(eff_rot["is_auto_rotation"])
                rotated_ids.append(eff_rot["id"])
            self.assertEqual(set(rotated_ids), set(fishing_core.FISHING_BANNERS.keys()))
        finally:
            cleanup()

    def test_all_weather_weights_and_variant_floor(self):
        from unittest.mock import patch

        hab = "sea"
        avail_r = [r for r in range(1, 6) if fishing_core.FISH_BY_HABITAT_RARITY.get((hab, r))]
        r = avail_r[-1]
        _, cum_day_clear_std = fishing_core._get_cached_species_cum_weights(
            hab, r, "day", "clear", "dough", False, "all", "", ignore_weather_time=False
        )
        _, cum_night_storm_std = fishing_core._get_cached_species_cum_weights(
            hab, r, "night", "storm", "dough", False, "all", "", ignore_weather_time=False
        )
        _, cum_day_clear_allw = fishing_core._get_cached_species_cum_weights(
            hab, r, "day", "clear", "dough", False, "all", "", ignore_weather_time=True
        )
        _, cum_night_storm_allw = fishing_core._get_cached_species_cum_weights(
            hab, r, "night", "storm", "dough", False, "all", "", ignore_weather_time=True
        )
        self.assertEqual(cum_day_clear_allw, cum_night_storm_allw)
        if len(cum_day_clear_std) > 1:
            self.assertNotEqual(cum_day_clear_std, cum_night_storm_std)

        # Verify variant_mult=0.75 is not clamped up to 1.0 (at r=0.004, 1.0->abyssal vs 0.75->albino)
        with patch.object(fishing_core.random, "random", return_value=0.004):
            self.assertEqual(fishing_core._roll_fish_variant(1.0), "abyssal")
            self.assertEqual(fishing_core._roll_fish_variant(0.75), "albino")

    def test_banner_cooldown_and_finalize_catch_all_banners(self):
        import types
        from unittest.mock import patch

        cleanup = self._setup_temp_env()
        try:
            uid = 3003
            now_ref = {"t": 1000.0}
            with patch.object(fishing_core.time, "time", side_effect=lambda: now_ref["t"]):
                # standard: +0.0s -> 4.0s
                fishing_core.set_global_fishing_banner("standard", mode="manual")
                self.assertEqual(fishing_core.check_and_update_fishing_cooldown(uid, 100), (True, 0.0))
                now_ref["t"] = 1004.1
                self.assertEqual(fishing_core.check_and_update_fishing_cooldown(uid, 100), (True, 0.0))

                # star_up: +1.0s -> 5.0s
                fishing_core.clear_fishing_cooldown(uid)
                now_ref["t"] = 2000.0
                fishing_core.set_global_fishing_banner("star_up", mode="manual")
                self.assertEqual(fishing_core.check_and_update_fishing_cooldown(uid, 100), (True, 0.0))
                now_ref["t"] = 2004.5
                ok, rem = fishing_core.check_and_update_fishing_cooldown(uid, 100)
                self.assertFalse(ok)
                self.assertAlmostEqual(rem, 0.5, places=1)
                now_ref["t"] = 2005.1
                self.assertEqual(fishing_core.check_and_update_fishing_cooldown(uid, 100), (True, 0.0))

                # trophy_variant: +0.5s -> 4.5s
                fishing_core.clear_fishing_cooldown(uid)
                now_ref["t"] = 3000.0
                fishing_core.set_global_fishing_banner("trophy_variant", mode="manual")
                self.assertEqual(fishing_core.check_and_update_fishing_cooldown(uid, 100), (True, 0.0))
                now_ref["t"] = 3004.2
                ok2, rem2 = fishing_core.check_and_update_fishing_cooldown(uid, 100)
                self.assertFalse(ok2)
                self.assertAlmostEqual(rem2, 0.3, places=1)
                now_ref["t"] = 3004.6
                self.assertEqual(fishing_core.check_and_update_fishing_cooldown(uid, 100), (True, 0.0))

            from cogs import fishing

            u_obj = types.SimpleNamespace(id=uid, display_name="쿨유저", name="쿨유저")
            for b_id in ("standard", "all_weather", "star_up", "trophy_variant"):
                fishing_core.set_global_fishing_banner(b_id, mode="manual")
                res = fishing_core.finalize_fish_catch(100, uid, "쿨유저", "lake", "dough", 1.2)
                self.assertEqual(res["banner"]["id"], b_id)
                self.assertEqual(res["banner_id"], b_id)
                png = fishing_core.build_catch_card_bytes(res, "쿨유저", 0)
                if png is not None:
                    self.assertTrue(png.getvalue().startswith(b"\x89PNG"))

                cast_v = fishing.FishingCastView(u_obj, guild_id=100)
                self.assertEqual(cast_v.banner_id, b_id)
                self.assertEqual(cast_v.btn_open_banner.label, fishing_core.FISHING_BANNERS[b_id]["button_label"])
                dash_emb = cast_v.build_dashboard_embed()
                self.assertIn(fishing_core.FISHING_BANNERS[b_id]["name"], dash_emb.description or "")
                catch_emb = cast_v.build_catch_embed(res)
                if b_id != "standard":
                    self.assertIn(fishing_core.FISHING_BANNERS[b_id]["name"], catch_emb.description or "")
        finally:
            cleanup()

    def test_fishing_banner_owner_only_and_dashboard_controls(self):
        import types
        from unittest.mock import AsyncMock
        import discord
        from cogs import dashboard, fishing

        cleanup = self._setup_temp_env()
        try:
            self.assertIn("FishingCastView", core.SAFE_VIEW_REGISTRY)
            self.assertIn("FishingBannerView", core.SAFE_VIEW_REGISTRY)
            for cb_nm in (
                "_act_owner_fishing_banner_hub",
                "_sub_owner_fishing_auto",
                "_sub_owner_fishing_all_weather",
                "_sub_owner_fishing_star_up",
                "_sub_owner_fishing_trophy_variant",
                "_sub_owner_fishing_reset",
            ):
                self.assertIn(cb_nm, core.OWNER_IMMUNE_CALLBACK_NAMES)

            u_owner = types.SimpleNamespace(id=101, display_name="봇주인", name="봇주인", bot=False)
            u_regular = types.SimpleNamespace(id=4004, display_name="일반유저", name="일반유저", bot=False)
            core.BOT_OWNER_ID = u_owner.id
            core.register_bot_owner_ids(u_owner.id)

            guild = types.SimpleNamespace(id=100, name="테스트길드", member_count=2, owner_id=9999)
            u_map = {u_owner.id: u_owner, u_regular.id: u_regular}
            client = types.SimpleNamespace(
                user=types.SimpleNamespace(id=999, name="norosi"),
                get_user=lambda uid: u_map.get(uid),
                cogs={},
                is_bot_owner_user=AsyncMock(side_effect=lambda u: getattr(u, "id", 0) == u_owner.id),
            )
            fish_cog = fishing.FishingCog(client)

            def _make_inter(user_obj, msg_obj=None):
                done_flag = {"v": False}

                async def _defer(*args, **kwargs):
                    done_flag["v"] = True

                async def _send_msg(*args, **kwargs):
                    done_flag["v"] = True
                    return msg_obj

                async def _edit_msg(*args, **kwargs):
                    done_flag["v"] = True
                    return msg_obj

                return types.SimpleNamespace(
                    user=user_obj,
                    guild=guild,
                    guild_id=100,
                    channel=None,
                    channel_id=10,
                    client=client,
                    message=msg_obj,
                    response=types.SimpleNamespace(
                        is_done=lambda: done_flag["v"],
                        defer=AsyncMock(side_effect=_defer),
                        send_message=AsyncMock(side_effect=_send_msg),
                        edit_message=AsyncMock(side_effect=_edit_msg),
                    ),
                    followup=types.SimpleNamespace(send=AsyncMock(return_value=msg_obj)),
                    edit_original_response=AsyncMock(return_value=msg_obj),
                    data={},
                )

            def _assert_view_ui(view):
                comps = view.to_components()
                if getattr(view, "has_components_v2", None) and view.has_components_v2():
                    self.assertLessEqual(core._count_v2_components(comps), 40)
                    check_rows = [
                        {"type": 1, "components": list(getattr(r, "children", []))}
                        for r in core.flatten_v2_action_rows(types.SimpleNamespace(components=comps))
                    ]
                else:
                    check_rows = comps
                self.assertLessEqual(len(check_rows), 5)
                for row in check_rows:
                    row_comps = row.get("components", []) if isinstance(row, dict) else getattr(row, "children", [])
                    width = sum(
                        5 if (
                            isinstance(c, discord.ui.Select)
                            or (isinstance(c, dict) and c.get("type", 2) in (3, 5, 6, 7, 8))
                            or getattr(c, "type", None) in (3, 5, 6, 7, 8)
                        ) else 1
                        for c in row_comps
                    )
                    self.assertLessEqual(width, 5)
                for child in view.children:
                    if isinstance(child, discord.ui.Button) and child.emoji and child.label:
                        self.assertNotIn(str(child.emoji), str(child.label))

            async def _run():
                fishing_core.set_global_fishing_banner("standard", mode="manual")

                # 1) Regular user: Row 0 owner buttons disabled, callbacks blocked, command blocked, dashboard hub blocked
                banner_v_reg = fishing.FishingBannerView(u_regular, guild_id=100, is_owner=False)
                _assert_view_ui(banner_v_reg)
                for btn in (
                    banner_v_reg.btn_banner_auto,
                    banner_v_reg.btn_banner_standard,
                    banner_v_reg.btn_banner_all_weather,
                    banner_v_reg.btn_banner_star_up,
                    banner_v_reg.btn_banner_trophy_variant,
                ):
                    self.assertTrue(btn.disabled)
                self.assertFalse(banner_v_reg.btn_refresh_banner.disabled)
                self.assertFalse(banner_v_reg.btn_open_market.disabled)

                inter_reg = _make_inter(u_regular, types.SimpleNamespace(id=701, embeds=[], flags=types.SimpleNamespace(ephemeral=True)))
                await banner_v_reg.btn_banner_star_up.callback(inter_reg)
                self.assertTrue(inter_reg.response.send_message.called)
                self.assertIn("권한 부족", str(inter_reg.response.send_message.call_args))
                self.assertEqual(fishing_core.get_active_fishing_banner_id(), "standard")

                inter_cmd_reg = _make_inter(u_regular)
                await fish_cog.fishing_banner_setup_cmd.callback(fish_cog, inter_cmd_reg, 배너="star_up")
                self.assertTrue(inter_cmd_reg.response.send_message.called)
                self.assertIn("권한 부족", str(inter_cmd_reg.response.send_message.call_args))
                self.assertEqual(fishing_core.get_active_fishing_banner_id(), "standard")

                dash_reg = dashboard.MasterDashboardView(bot=client, user=u_regular, guild=guild, data=core.load_data())
                inter_dash_reg = _make_inter(u_regular)
                await dash_reg._act_owner_fishing_banner_hub(inter_dash_reg)
                self.assertIsNone(dash_reg.sub_mode)
                await dash_reg._sub_owner_fishing_star_up(inter_dash_reg)
                self.assertEqual(fishing_core.get_active_fishing_banner_id(), "standard")

                # 2) Bot owner: Row 0 enabled, view/command/dashboard hub all switch global banner cleanly
                cast_v = fishing.FishingCastView(u_owner, guild_id=100)
                msg_banner = types.SimpleNamespace(id=777, embeds=[], flags=types.SimpleNamespace(ephemeral=True))
                banner_v = fishing.FishingBannerView(u_owner, guild_id=100, parent_view=cast_v, is_owner=True)
                banner_v.message = msg_banner
                _assert_view_ui(cast_v)
                _assert_view_ui(banner_v)
                self.assertFalse(banner_v.btn_banner_star_up.disabled)

                inter_owner = _make_inter(u_owner, msg_banner)
                await banner_v.btn_banner_star_up.callback(inter_owner)
                self.assertEqual(fishing_core.get_active_fishing_banner_id(), "star_up")
                self.assertEqual(banner_v.btn_banner_star_up.style, discord.ButtonStyle.success)
                self.assertEqual(cast_v.banner_id, "star_up")
                self.assertEqual(cast_v.btn_open_banner.label, fishing_core.FISHING_BANNERS["star_up"]["button_label"])

                # Auto rotation via button
                await banner_v.btn_banner_auto.callback(inter_owner)
                self.assertEqual(banner_v.btn_banner_auto.style, discord.ButtonStyle.success)
                self.assertTrue(fishing_core.resolve_effective_fishing_banner()["is_auto_rotation"])

                # /낚시 배너설정 as owner
                inter_cmd_owner = _make_inter(u_owner)
                await fish_cog.fishing_banner_setup_cmd.callback(fish_cog, inter_cmd_owner, 배너="trophy_variant")
                self.assertEqual(fishing_core.get_active_fishing_banner_id(), "trophy_variant")

                # /설정 dashboard advanced 4p (7 items) -> owner_fishing_banner sub-hub
                dash_owner = dashboard.MasterDashboardView(bot=client, user=u_owner, guild=guild, data=core.load_data())
                dash_owner.current_category = "advanced"
                dash_owner.current_page = 3
                dash_owner.refresh_components()
                _assert_view_ui(dash_owner)
                adv4_items = dash_owner._pages_cache["advanced"][3]["items"]
                self.assertEqual(len(adv4_items), 7)
                self.assertIn("[봇주인] 낚시 배너", [it["label"] for it in adv4_items])

                inter_dash_owner = _make_inter(u_owner)
                await dash_owner._act_owner_fishing_banner_hub(inter_dash_owner)
                self.assertEqual(dash_owner.sub_mode, "owner_fishing_banner")
                _assert_view_ui(dash_owner)
                await dash_owner._sub_owner_fishing_all_weather(inter_dash_owner)
                self.assertEqual(fishing_core.get_active_fishing_banner_id(), "all_weather")

                # Reconstruct views from registry after simulated restart
                recon_cast = core.reconstruct_safe_view(fishing.FishingCastView, inter_owner)
                recon_banner = core.reconstruct_safe_view(fishing.FishingBannerView, inter_owner)
                self.assertIsNotNone(recon_cast)
                self.assertIsNotNone(recon_banner)
                self.assertEqual(recon_cast.banner_id, "all_weather")
                self.assertEqual(recon_banner.banner_id, "all_weather")
                self.assertFalse(recon_banner.btn_banner_all_weather.disabled)

                # Non-owner reconstruction must keep Row 0 controls locked
                recon_banner_reg = core.reconstruct_safe_view(fishing.FishingBannerView, inter_reg)
                self.assertIsNotNone(recon_banner_reg)
                self.assertTrue(recon_banner_reg.btn_banner_all_weather.disabled)

            asyncio.run(_run())
        finally:
            cleanup()

    def test_fishing_banner_fixes_callbacks_restore_and_legal_20261210(self):
        import types
        from unittest.mock import AsyncMock, MagicMock
        import datetime as _dt
        import discord
        import core
        import fishing_core
        from cogs import (
            fishing,
            dashboard,
            stats,
            dday,
            economy,
            music,
            other_life,
            routine,
            roles,
            logger as logger_cog,
            community,
        )

        # 1) Rotation next_banner_id + dead selected_banner removal
        fixed_dt = _dt.datetime(2026, 12, 10, 12, 0, tzinfo=core.KST)
        rot = fishing_core.get_fishing_banner_rotation_context(fixed_dt)
        self.assertIn("next_banner_id", rot)
        cur_idx = fishing_core.FISHING_BANNER_ROTATION_ORDER.index(rot["banner_id"])
        expected_next = fishing_core.FISHING_BANNER_ROTATION_ORDER[(cur_idx + 1) % len(fishing_core.FISHING_BANNER_ROTATION_ORDER)]
        self.assertEqual(rot["next_banner_id"], expected_next)

        eff_rot = fishing_core.resolve_effective_fishing_banner({"mode": "time_rotation"}, now_dt=fixed_dt)
        self.assertEqual(eff_rot["next_banner_id"], expected_next)
        self.assertTrue(eff_rot["next_banner_name"])
        self.assertTrue(eff_rot["next_banner_emoji"])

        eff_man = fishing_core.resolve_effective_fishing_banner({"mode": "manual", "banner_id": "star_up"})
        self.assertEqual(eff_man["next_banner_id"], "")

        fresh_data = core.normalize_data({})
        u_rec = fishing_core.ensure_fishing_user(fresh_data, 100, 555, "테스터")
        self.assertNotIn("selected_banner", u_rec)

        # 2) Dashboard callback registry zero unmapped callbacks
        client = MagicMock()
        client.user = types.SimpleNamespace(id=9999, display_avatar=types.SimpleNamespace(url="https://example.com/a.png"))
        client.get_user.return_value = None
        client.is_bot_owner_user = AsyncMock(return_value=True)
        owner_user = types.SimpleNamespace(id=int(core.BOT_OWNER_ID or 1), display_name="봇주인", name="owner", bot=False)
        guild_mock = types.SimpleNamespace(
            id=100,
            name="테스트길드",
            members=[owner_user],
            get_member=lambda uid: owner_user if uid == owner_user.id else None,
        )
        dash = dashboard.MasterDashboardView(bot=client, user=owner_user, guild=guild_mock, data=fresh_data)
        known_cbs = (
            set(core.CALLBACK_TO_FEATURE_KEY.keys())
            | set(core.OWNER_IMMUNE_CALLBACK_NAMES)
            | set(core.SYSTEM_ALWAYS_ON_CALLBACK_NAMES)
        )
        for cat_pages in dash._pages_cache.values():
            for p_obj in cat_pages:
                for it in p_obj.get("items", []):
                    cb = it.get("cb")
                    cb_name = getattr(cb, "_feat_cb_name", None) or getattr(cb, "__name__", "")
                    self.assertIn(cb_name, known_cbs, f"Unmapped page callback: {cb_name}")

        sub_keys = [
            "sekai_schedule", "music_voice", "routine_daily", "community_extra",
            "game_extra", "gacha_sim", "admin_setup", "admin_auto", "admin_cleanup",
            "owner_sekai_pickup", "owner_gi_pickup", "owner_hsr_pickup",
            "owner_fishing_banner", "owner_terminal", "owner_backup_sync",
            "pokedex_hub", "ranking_hub", "fishing_personal", "bday_partner",
            "meal_recommendation",
        ]
        for sk in sub_keys:
            sdef = dash._get_sub_mode_definition(sk)
            for _lbl, _em, _st, b_cb in sdef.get("buttons", []):
                cb_name = getattr(b_cb, "_feat_cb_name", None) or getattr(b_cb, "__name__", "")
                self.assertIn(cb_name, known_cbs, f"Unmapped sub_mode ({sk}) callback: {cb_name}")

        poke_def = dash._get_sub_mode_definition("pokedex_hub")
        self.assertIn("_sub_fishing_banner_status", [cb.__name__ for _, _, _, cb in poke_def["buttons"]])

        # 3) Async checks: btn_cast banner sync, active-bite overwrite guard, ephemeral dashboard refresh
        cleanup = self._setup_temp_env()
        try:
            core.save_data(core.normalize_data({}))

            async def _async_checks():
                fishing_core.set_global_fishing_banner("standard", mode="manual")
                cast_v = fishing.FishingCastView(owner_user, guild_id=100)
                self.assertEqual(cast_v.banner_id, "standard")

                # Owner changes global banner while cast_v is idle
                fishing_core.set_global_fishing_banner("star_up", mode="manual")
                cast_msg = MagicMock()
                cast_msg.id = 888
                cast_msg.embeds = []
                cast_msg.flags = types.SimpleNamespace(ephemeral=False)
                cast_msg.edit = AsyncMock(return_value=cast_msg)
                cast_v.message = cast_msg

                done_v = {"v": False}

                async def _defer(*a, **kw):
                    done_v["v"] = True

                inter_cast = types.SimpleNamespace(
                    user=owner_user,
                    guild=guild_mock,
                    guild_id=100,
                    channel=None,
                    channel_id=10,
                    client=client,
                    message=cast_msg,
                    response=types.SimpleNamespace(
                        is_done=lambda: done_v["v"],
                        defer=AsyncMock(side_effect=_defer),
                        send_message=AsyncMock(),
                        edit_message=AsyncMock(),
                    ),
                    followup=types.SimpleNamespace(send=AsyncMock(return_value=cast_msg)),
                    edit_original_response=AsyncMock(return_value=cast_msg),
                    data={},
                )
                fishing_core.clear_fishing_cooldown(owner_user.id)
                await cast_v.btn_cast.callback(inter_cast)
                self.assertEqual(cast_v.banner_id, "star_up")
                self.assertEqual(cast_v.summary["banner"]["id"], "star_up")

                # Session is now waiting_bite -> _sync_parent_cast_view MUST NOT overwrite cast_msg
                sess = fishing._get_or_create_cast_session(100, owner_user.id)
                fishing._cancel_session_tasks(sess)
                sess.phase = "biting"
                banner_v = fishing.FishingBannerView(owner_user, guild_id=100, parent_view=cast_v, parent_message=cast_msg, is_owner=True)
                cast_msg.edit.reset_mock()
                await banner_v._sync_parent_cast_view()
                self.assertFalse(cast_msg.edit.called)
                sess.phase = "idle"

                # Ephemeral /설정 refresh uses edit_original_response
                eph_msg = types.SimpleNamespace(id=999, embeds=[], flags=types.SimpleNamespace(ephemeral=True), edit=AsyncMock())
                done_e = {"v": False}

                async def _defer_e(*a, **kw):
                    done_e["v"] = True

                inter_eph = types.SimpleNamespace(
                    user=owner_user,
                    guild=guild_mock,
                    guild_id=100,
                    channel=None,
                    channel_id=10,
                    client=client,
                    message=eph_msg,
                    response=types.SimpleNamespace(
                        is_done=lambda: done_e["v"],
                        defer=AsyncMock(side_effect=_defer_e),
                        send_message=AsyncMock(),
                    ),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                    edit_original_response=AsyncMock(return_value=eph_msg),
                    data={},
                )
                dash_eph = dashboard.MasterDashboardView(bot=client, user=owner_user, guild=guild_mock, data=core.load_data())
                dash_eph.sub_mode = "owner_fishing_banner"
                dash_eph.message = eph_msg
                await dash_eph._sub_owner_fishing_trophy_variant(inter_eph)
                self.assertTrue(inter_eph.edit_original_response.called)
                self.assertFalse(eph_msg.edit.called)

                # 4) _restore_from_message checks for all 17 stateful views
                other_mem = types.SimpleNamespace(id=222222, display_name="상대멤버", name="other_mem", bot=False)
                guild_m2 = types.SimpleNamespace(
                    id=100,
                    name="테스트길드",
                    members=[owner_user, other_mem],
                    get_member=lambda uid: other_mem if uid == 222222 else (owner_user if uid == owner_user.id else None),
                )

                def _make_restore_inter(title="", desc="", footer="", fields=None, thumb="", comp_labels=None):
                    emb = discord.Embed(title=title, description=desc)
                    if footer:
                        emb.set_footer(text=footer)
                    for fn, fv in (fields or []):
                        emb.add_field(name=fn, value=fv, inline=False)
                    if thumb:
                        emb.set_thumbnail(url=thumb)
                    comps = []
                    if comp_labels:
                        comps.append(types.SimpleNamespace(children=[types.SimpleNamespace(label=lbl, disabled=dis) for lbl, dis in comp_labels]))
                    msg = types.SimpleNamespace(id=300, embeds=[emb], components=comps)
                    return types.SimpleNamespace(
                        user=owner_user,
                        guild=guild_m2,
                        guild_id=100,
                        client=client,
                        message=msg,
                    )

                with core._DATA_LOCK:
                    core._DATA_CACHE = core.normalize_data({
                        "reaction_roles": {"111": {"guild_id": 100, "title": "A", "roles": []}, "222": {"guild_id": 100, "title": "B", "roles": []}, "333": {"guild_id": 100, "title": "C", "roles": []}, "444": {"guild_id": 100, "title": "D", "roles": []}, "555": {"guild_id": 100, "title": "E", "roles": []}, "666": {"guild_id": 100, "title": "F", "roles": []}},
                        "relay_novels": {"100": {"completed": [{"title": "첫번째", "turns": []}, {"title": "은하철도", "turns": []}]}},
                    })

                v_aqua = fishing.FishingAquariumView(owner_user, owner_user, guild_id=100)
                v_aqua._restore_from_message(_make_restore_inter(title="🐠 상대멤버님의 수족관 (0/4칸)"))
                self.assertEqual(v_aqua.target_user.id, 222222)

                v_tourney = fishing.FishingTournamentView(owner_user, guild_id=100, tab="live")
                v_tourney._restore_from_message(_make_restore_inter(title="🏆 역대 낚시 토너먼트 명예의 전당"))
                self.assertEqual(v_tourney.tab, "history")

                v_fprof = fishing.FishingProfileView(guild_id=100, target_user=owner_user)
                v_fprof._restore_from_message(_make_restore_inter(title="🎣 상대멤버님의 낚시꾼 라이선스 (Lv.3)", thumb="https://cdn.discordapp.com/avatars/222222/abc.png"))
                self.assertEqual(v_fprof.target_user.id, 222222)

                v_uprof = stats.UserProfileInspectView(author_id=owner_user.id, target_user=owner_user)
                v_uprof._restore_from_message(_make_restore_inter(desc="• **고유 ID:** `222222`"))
                self.assertEqual(v_uprof.target_user.id, 222222)

                v_terms = stats.TermsPrivacyView(tab="tos")
                v_terms._restore_from_message(_make_restore_inter(title="🔒 개인정보 처리방침 및 데이터 자기결정권 안내 (2026-12-10 개정)"))
                self.assertEqual(v_terms.tab, "privacy")
                link_urls = [c.url for c in v_terms.children if isinstance(c, discord.ui.Button) and c.url]
                self.assertIn(core.TERMS_PRIVACY_DOC_URL, link_urls)
                self.assertIn(core.PRIVACY_POLICY_DOC_URL, link_urls)

                v_bstat = stats.BotStatusRefreshView(owner_id=owner_user.id, mode="detailed")
                v_bstat._restore_from_message(_make_restore_inter(title="⚡ norosi 봇 시스템 상태 요약"))
                self.assertEqual(v_bstat.mode, "summary")

                v_wth = stats.WeatherRefreshView("서울", {}, user=owner_user)
                v_wth._restore_from_message(_make_restore_inter(title="🌧️ [부산광역시] 실시간 기상 & 대기질 리포트"))
                self.assertEqual(v_wth.query, "부산광역시")

                att_entries_data = core.normalize_data({
                    "guild_attendance": {
                        "100": {
                            str(i): {"total_days": 100 - i, "last_date": core.get_today_str(), "streak": i, "user_name": f"U{i}"}
                            for i in range(1, 26)
                        }
                    }
                })
                inter_att = _make_restore_inter(
                    title="🏆 🌍 전체 서버 통합 출석 랭킹",
                    desc="• **정렬 기준:** `🔥 연속 출석일순`",
                    comp_labels=[("📄 2 / 3", True)],
                )
                inter_att.guild = None
                v_att = dday.AttendanceRankingView(
                    types.SimpleNamespace(guild=None, user=owner_user),
                    att_entries_data,
                    initial_scope="global",
                    initial_sort="total",
                )
                v_att._restore_from_message(inter_att)
                self.assertEqual(v_att.sort_by, "streak")

                v_dd = dday.DDayListBoardView(client, owner_user, core.get_cached_data_ro(), guild_m2)
                v_dd._restore_from_message(_make_restore_inter(title="🌌 D-Day 은하수 잔디 보드", footer="정렬: 진행률 높은순 • 필터: 7일 이내 임박만"))
                self.assertEqual(v_dd.sort_mode, "percent")
                self.assertEqual(v_dd.filter_mode, "urgent")

                v_gr = economy.GachaReportView(owner_user, guild_id=100, tab="summary")
                v_gr._restore_from_message(_make_restore_inter(title="🚄 스타레일 워프 성적표 — 유저"))
                self.assertEqual(v_gr.tab, "hsr")

                v_elb = economy.EconomyLeaderboardView(owner_user, guild_id=100, mode="net_worth", lb={"by_crystal": [], "by_gold": [], "by_total": []})
                v_elb._restore_from_message(_make_restore_inter(title="🪙 통합 낚시·생활 골드 랭킹 TOP 15"))
                self.assertEqual(v_elb.mode, "gold")

                songs = [{"title": f"Song {i}", "url": f"https://youtu.be/{i}", "added_at": f"2026-12-{i:02d}"} for i in range(1, 13)]
                v_mlib = music.MusicLibraryPaginationView("❤️ 음악 보관함", songs, items_per_page=5, owner_id=owner_user.id)
                v_mlib._restore_from_message(_make_restore_inter(title="❤️ 음악 보관함", footer="페이지 2 / 3 • 총 12곡 보관 중"))
                self.assertEqual(v_mlib.current_page, 1)

                chron_state = {
                    "active_life": {
                        "name": "주인공",
                        "age": 40,
                        "chronicle": [f"사건 {i}" for i in range(25)],
                        "turning_points": [],
                    }
                }
                v_ol = other_life.OtherLifeChronicleView(owner_user, guild_id=100, user_state=chron_state, page=0)
                v_ol._restore_from_message(_make_restore_inter(fields=[("🕰️ 연대기 (11~15 / 총 25건)", "> ...")]))
                self.assertEqual(v_ol.page, 1)

                v_sc = routine.ShowcaseView(owner_user, guild_id=100, tab="summary")
                v_sc._restore_from_message(_make_restore_inter(desc="🐠 **수족관 대표 대물 TOP 3**"))
                self.assertEqual(v_sc.tab, "life")

                v_rr = roles.ReactionRoleListView(100, [])
                v_rr._restore_from_message(_make_restore_inter(comp_labels=[("📄 2 / 2", True)]))
                self.assertEqual(v_rr.page, 1)

                inact_dummy = [{"member": owner_user, "days_inactive": 40, "last_activity_str": "-"} for _ in range(15)]
                v_inact = logger_cog.InactiveUserListView(owner_user, guild_m2, 30, inact_dummy, 20)
                v_inact._restore_from_message(_make_restore_inter(desc="최근 **`45일 이상`** 활동", footer="페이지 2/2 · 비활성 15명"))
                self.assertEqual(v_inact.days_threshold, 45)
                self.assertEqual(v_inact.page, 1)

                v_rel = community.RelayArchiveView()
                v_rel._restore_from_message(_make_restore_inter(title="📕 완결 릴레이 소설: 『은하철도』"))
                self.assertEqual(v_rel.current_idx, 1)

            asyncio.run(_async_checks())
        finally:
            cleanup()

    def test_suggestion_core_slash_email_dm_and_owner_reply(self):
        import re
        import types
        from unittest.mock import AsyncMock, MagicMock, patch
        from discord import app_commands
        import bot as bot_mod
        import core
        from cogs import stats

        # 1) Both bot.py and deploy/force_resync.py keep '/건의', '/출석체크', '/랭크', '/티켓닫기' among the 11 core slash commands
        expected_core = {"설정", "도움말", "출석체크", "랭크", "티켓닫기", "건의", "후원", "초대", "약관", "데이터삭제", "서버데이터삭제"}
        b = bot_mod.NorosiBot()

        @app_commands.command(name="건의", description="test")
        async def _dummy_sugg(inter):
            pass

        @app_commands.command(name="출석체크", description="test")
        async def _dummy_att(inter):
            pass

        @app_commands.command(name="랭크", description="test")
        async def _dummy_act_rank(inter):
            pass

        @app_commands.command(name="티켓닫기", description="test")
        async def _dummy_tkt_close(inter):
            pass

        @app_commands.command(name="출석달력", description="test")
        async def _dummy_cal(inter):
            pass

        @app_commands.command(name="출석랭킹", description="test")
        async def _dummy_rank(inter):
            pass

        @app_commands.command(name="설정", description="test")
        async def _dummy_cfg(inter):
            pass

        @app_commands.command(name="기타제거대상", description="test")
        async def _dummy_drop(inter):
            pass

        _dummy_tkt_group = app_commands.Group(name="티켓", description="test")

        b.tree.add_command(_dummy_sugg)
        b.tree.add_command(_dummy_att)
        b.tree.add_command(_dummy_act_rank)
        b.tree.add_command(_dummy_tkt_close)
        b.tree.add_command(_dummy_cal)
        b.tree.add_command(_dummy_rank)
        b.tree.add_command(_dummy_cfg)
        b.tree.add_command(_dummy_drop)
        b.tree.add_command(_dummy_tkt_group)
        kept = set(b.prune_slash_tree_to_core())
        self.assertIn("건의", kept)
        self.assertIn("출석체크", kept)
        self.assertIn("랭크", kept)
        self.assertIn("티켓닫기", kept)
        self.assertIn("설정", kept)
        self.assertNotIn("티켓", kept)
        self.assertNotIn("출석달력", kept)
        self.assertNotIn("출석랭킹", kept)
        self.assertNotIn("기타제거대상", kept)

        fr_src = (ROOT / "deploy" / "force_resync.py").read_text(encoding="utf-8")
        m_fr = re.search(r"allowed\s*=\s*(\{[^\}]+\})", fr_src)
        self.assertIsNotNone(m_fr)
        self.assertEqual(eval(m_fr.group(1)), expected_core)

        # 2) Email / DM validation logic
        ok1, rm1, em1, _ = stats._validate_suggestion_contact("tester@example.com", is_anonymous=True)
        self.assertTrue(ok1)
        self.assertEqual(rm1, "email")
        self.assertEqual(em1, "tester@example.com")

        ok2, rm2, em2, _ = stats._validate_suggestion_contact("DM", is_anonymous=False)
        self.assertTrue(ok2)
        self.assertEqual(rm2, "dm")
        self.assertEqual(em2, "")

        ok3, _, _, err3 = stats._validate_suggestion_contact("DM", is_anonymous=True)
        self.assertFalse(ok3)
        self.assertIn("봇 DM으로 답장을 보낼 수 없습니다", err3)

        ok4, _, _, err4 = stats._validate_suggestion_contact("invalid-email", is_anonymous=False)
        self.assertFalse(ok4)
        self.assertIn("봇의 DM을 받을 수 있도록", err4)

        ok5, _, _, _ = stats._validate_suggestion_contact("", is_anonymous=True)
        self.assertFalse(ok5)

        cleanup = self._setup_temp_env()
        try:
            async def _run():
                # 3) Modal & View UI constraints + email/DM guidance
                m_anon = stats.SuggestionSubmitModal(b, is_anonymous=True, category="bug")
                m_pub = stats.SuggestionSubmitModal(b, is_anonymous=False, category="feature", initial_email="u@test.kr")
                self.assertTrue(m_anon.sugg_email.required)
                self.assertTrue(m_pub.sugg_email.required)
                self.assertEqual(m_pub.sugg_email.default, "u@test.kr")

                v_sel = stats.SuggestionTypeSelectView(b, category="ux")
                ov_emb = v_sel.build_overview_embed()
                self.assertIn("본인 이메일", ov_emb.description or "")
                self.assertIn("봇의 DM", ov_emb.description or "")
                self.assertLessEqual(len(v_sel.to_components()), 5)

                # Category restore
                v_sel_restored = stats.SuggestionTypeSelectView(b)
                v_sel_restored._restore_from_message(
                    types.SimpleNamespace(message=types.SimpleNamespace(embeds=[ov_emb]))
                )
                self.assertEqual(v_sel_restored.category, "ux")

                # 4) save_and_notify_suggestion persists fields and attaches SuggestionOwnerReplyView for public
                owner_user = types.SimpleNamespace(id=int(core.BOT_OWNER_ID or 123456789012345678), send=AsyncMock())
                fake_bot = MagicMock()
                fake_bot.get_user = MagicMock(return_value=owner_user)
                fake_bot.fetch_user = AsyncMock(return_value=owner_user)
                sender_user = types.SimpleNamespace(id=777888999000111222, display_name="건의유저", mention="<@777888999000111222>")
                guild_mock = types.SimpleNamespace(id=100, name="테스트서버")

                core.save_data(core.normalize_data({}))
                with patch.object(core, "BOT_OWNER_ID", owner_user.id):
                    entry_pub = await stats.save_and_notify_suggestion(
                        fake_bot,
                        sender_user,
                        guild_mock,
                        "건의 제목",
                        "상세 건의 내용입니다.",
                        False,
                        category="bug",
                        reply_email="",
                        reply_method="dm",
                    )
                    self.assertEqual(entry_pub["category"], "bug")
                    self.assertEqual(entry_pub["reply_method"], "dm")
                    self.assertIsNone(entry_pub["reply_email"])
                    self.assertTrue(owner_user.send.called)
                    send_kw = owner_user.send.call_args.kwargs
                    self.assertIsInstance(send_kw["view"], stats.SuggestionOwnerReplyView)

                    # Restore owner reply view from V2 DM components
                    self.assertTrue(send_kw["view"].has_components_v2())
                    dm_v2_msg = types.SimpleNamespace(
                        embeds=[],
                        components=send_kw["view"].to_components(),
                        flags=types.SimpleNamespace(components_v2=True),
                    )
                    v_reply_recon = stats.SuggestionOwnerReplyView()
                    v_reply_recon._restore_from_message(
                        core.wrap_v2_compat_interaction(types.SimpleNamespace(message=dm_v2_msg))
                    )
                    self.assertEqual(v_reply_recon.sugg_id, entry_pub["id"])
                    self.assertEqual(v_reply_recon.target_user_id, sender_user.id)
                    self.assertEqual(v_reply_recon.sugg_title, "건의 제목")

                    # Anonymous does not attach owner reply DM view
                    owner_user.send.reset_mock()
                    entry_anon = await stats.save_and_notify_suggestion(
                        fake_bot,
                        sender_user,
                        guild_mock,
                        "익명 제목",
                        "익명 내용입니다.",
                        True,
                        category="feature",
                        reply_email="anon@example.com",
                        reply_method="email",
                    )
                    self.assertEqual(entry_anon["reply_email"], "anon@example.com")
                    self.assertEqual(entry_anon["reply_method"], "email")
                    anon_v = owner_user.send.call_args.kwargs.get("view")
                    self.assertNotIsInstance(anon_v, stats.SuggestionOwnerReplyView)
                    self.assertTrue(anon_v is None or not anon_v.is_dispatchable())

            asyncio.run(_run())
        finally:
            cleanup()

    def test_attendance_core_slash_and_feature_guard(self):
        import types
        from unittest.mock import AsyncMock, MagicMock, patch
        import bot as bot_mod
        import core
        from cogs import dday, help as help_mod

        cleanup = self._setup_temp_env()
        try:
            b = bot_mod.NorosiBot()
            cog = dday.DDayCog(b)

            async def _run():
                core.save_data(core.normalize_data({}))
                # 1) Disabled feat_attendance blocks standalone /출석체크 ephemerally without recording attendance
                core.set_guild_feature_enabled(100, "feat_attendance", False)
                inter_off = types.SimpleNamespace(
                    guild_id=100,
                    guild=types.SimpleNamespace(id=100, name="출석차단서버"),
                    user=types.SimpleNamespace(id=555666777888999000, display_name="출석테스터", display_avatar=types.SimpleNamespace(url="https://example.com/avatar.png")),
                    response=types.SimpleNamespace(
                        is_done=MagicMock(return_value=False),
                        send_message=AsyncMock(),
                        defer=AsyncMock(),
                    ),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                await cog.attendance_check_cmd.callback(cog, inter_off)
                self.assertTrue(inter_off.response.send_message.called)
                self.assertTrue(inter_off.response.send_message.call_args.kwargs.get("ephemeral"))
                self.assertIn("비활성화되어", inter_off.response.send_message.call_args.kwargs.get("content", ""))
                self.assertFalse(inter_off.followup.send.called)
                d_after_off = core.load_data()
                self.assertEqual(
                    core.safe_get_dict(d_after_off, "guild_attendance", "100", "555666777888999000"),
                    {},
                )

                # 2) Enabled feat_attendance processes attendance and attaches AttendanceQuickActionView
                core.set_guild_feature_enabled(100, "feat_attendance", True)
                inter_on = types.SimpleNamespace(
                    guild_id=100,
                    guild=types.SimpleNamespace(id=100, name="출석허용서버"),
                    user=types.SimpleNamespace(id=555666777888999000, display_name="출석테스터", display_avatar=types.SimpleNamespace(url="https://example.com/avatar.png")),
                    response=types.SimpleNamespace(
                        is_done=MagicMock(return_value=False),
                        send_message=AsyncMock(),
                        defer=AsyncMock(),
                    ),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                with patch.object(core, "fetch_proseka_card_image_bytes", return_value=(None, None)):
                    await cog.attendance_check_cmd.callback(cog, inter_on)
                self.assertTrue(inter_on.followup.send.called)
                fw_kw = inter_on.followup.send.call_args.kwargs
                self.assertIsInstance(fw_kw["view"], dday.AttendanceQuickActionView)
                self.assertTrue(fw_kw["view"].has_components_v2())
                att_txt = core.extract_message_text(types.SimpleNamespace(embeds=[], components=fw_kw["view"].to_components()))
                self.assertIn("출석체크 완료", att_txt)

                # 3) Help embed displays 11 core commands including /출석체크, /랭크, /티켓닫기
                home_emb = help_mod.build_help_embed(category="all", page=0)
                self.assertIn("핵심 명령어 11종", home_emb.description or "")
                self.assertIn("`/출석체크`", home_emb.description or "")
                self.assertIn("`/랭크`", home_emb.description or "")
                self.assertIn("`/티켓닫기`", home_emb.description or "")

            asyncio.run(_run())
        finally:
            cleanup()

    def test_guild_feature_presets_integrity_and_security_raid_def(self):
        import core

        cleanup = self._setup_temp_env()
        try:
            valid_mods = {m["key"] for m in core.GUILD_FEATURE_MODULES}
            for preset_key, meta in core.GUILD_FEATURE_PRESETS.items():
                for mk in meta.get("on_modules", []):
                    self.assertIn(mk, valid_mods, f"preset {preset_key} invalid on_module {mk}")
                for mk in meta.get("off_modules", []):
                    self.assertIn(mk, valid_mods, f"preset {preset_key} invalid off_module {mk}")
                for fk in meta.get("auto_features_on", []):
                    self.assertIn(
                        fk,
                        core.DEFAULT_OFF_FEATURE_KEYS,
                        f"preset {preset_key} invalid auto_features_on key {fk}",
                    )

            data, _ = core.apply_guild_feature_preset(9001, "security")
            self.assertTrue(core.is_guild_feature_enabled(9001, "feat_raid_def", data))
            self.assertTrue(core.is_guild_feature_enabled(9001, "feat_audit_log", data))
            self.assertTrue(core.is_guild_feature_enabled(9001, "feat_link_fix", data))
        finally:
            cleanup()

    def test_ux_improvements_search_synonyms_and_back_navigation(self):
        import types
        from unittest.mock import patch
        import core
        import other_life_core
        import cogs.dashboard as dash_mod
        import cogs.fishing as fish_mod
        import cogs.other_life as ol_mod
        import cogs.routine as routine_mod

        # 1) Dashboard search supports Korean/English/legacy synonyms, space-insensitive queries & relevance ranking
        fake_dash = types.SimpleNamespace(
            _pages_cache={
                "general": [
                    {
                        "page_title": "일상 · 출석",
                        "items": [
                            {"label": "오늘 출석체크", "desc": "매일 출석 보상 수령 (/출석체크 지원)"},
                            {"label": "오늘목표 · 은하수잔디", "desc": "오늘의 할 일 체크와 7일 잔디"},
                            {"label": "음악 라디오 & BGM", "desc": "음성 채널 음악 재생"},
                        ],
                    }
                ],
                "minigame": [
                    {
                        "page_title": "스토리 · 낚시 · 가챠",
                        "items": [
                            {"label": "타인의 삶", "desc": "타인의 일생을 살아가는 스토리 시뮬레이션"},
                            {"label": "수족관 전시", "desc": "낚시로 잡은 물고기 전시"},
                            {"label": "프로세카 뽑기", "desc": "10연 뽑기 시뮬레이터"},
                        ],
                    }
                ],
            },
            _get_sub_mode_definition=lambda _k: None,
        )

        res_ol = dash_mod.search_dashboard_features(fake_dash, "타인의인생")
        self.assertTrue(any("타인의 삶" in r["item"]["label"] for r in res_ol), "타인의인생 should match 타인의 삶")

        res_att = dash_mod.search_dashboard_features(fake_dash, "출첵")
        self.assertTrue(any("출석체크" in r["item"]["label"] for r in res_att), "출첵 should match 출석체크")

        res_bgm = dash_mod.search_dashboard_features(fake_dash, "bgm")
        self.assertTrue(any("음악" in r["item"]["label"] for r in res_bgm), "bgm should match 음악")

        res_gacha = dash_mod.search_dashboard_features(fake_dash, "가챠")
        self.assertTrue(any("뽑기" in r["item"]["label"] for r in res_gacha), "가챠 should match 뽑기")

        res_tank = dash_mod.search_dashboard_features(fake_dash, "어항")
        self.assertTrue(any("수족관" in r["item"]["label"] for r in res_tank), "어항 should match 수족관")

        # Exact label match outranks partial/synonym match
        self.assertGreater(
            dash_mod._score_search_match(["타인의삶"], "타인의 삶", "타인의 삶 설명"),
            dash_mod._score_search_match(["타인의인생"], "타인의 삶", "타인의 삶 설명"),
        )

        # 2) Read-only getters use non-blocking cached data instead of disk load_data
        import fishing_core
        import routine_core

        with patch.object(core, "load_data", side_effect=AssertionError("must not call load_data")):
            with patch.object(core, "get_cached_data", return_value={}), patch.object(
                core, "get_cached_data_ro", return_value={}
            ):
                st = other_life_core.get_season_challenge_status(123, 456, "유저")
                self.assertIn("challenges", st)
                self.assertEqual(st["claimed_count"], 0)
                self.assertEqual(other_life_core.get_other_life_ranking(123), [])
                ms = fishing_core.get_fishing_pokedex_milestone_status(123, 456, "유저")
                self.assertIn("milestones", ms)
                ex = routine_core.get_exchange_state(123, 456, "유저")
                self.assertIn("crystals", ex)
                dr = routine_core.get_daily_routine_status(123, 456, "유저")
                self.assertIn("items", dr)
                sc = routine_core.build_showcase_data(123, 456, "유저")
                self.assertIn("sekai_total", sc)

        # 3) All 8 fishing subviews include ↩️ 낚시터로 돌아가기, OtherLifeSeasonChallengeView has back button,
        #    DailyRoutineHubView includes 🌱 오늘목표, EconomyLeaderboardView includes 💱 환전소
        import cogs.economy as econ_mod

        for cls_name in (
            "FishingBannerView",
            "FishingBagView",
            "FishingAquariumView",
            "FishingShopView",
            "FishingRankingView",
            "FishingPokedexMilestoneView",
            "FishingMarketView",
            "FishingBossRaidView",
        ):
            cls = getattr(fish_mod, cls_name)
            self.assertTrue(hasattr(cls, "btn_back_fishing"), f"{cls_name} missing btn_back_fishing")

        self.assertTrue(hasattr(ol_mod.OtherLifeSeasonChallengeView, "btn_back_story"))
        self.assertTrue(hasattr(routine_mod.DailyRoutineHubView, "btn_todo"))
        self.assertTrue(hasattr(econ_mod.EconomyLeaderboardView, "btn_open_exchange"))

    def test_dashboard_button_menu_no_truncation_invariants(self):
        """Ensure /설정 dashboard home/category/sub-mode/search/feature-toggle/shortcut-edit buttons fit mobile (<=385px) with no separate Unicode emoji."""
        import types
        import discord
        import cogs.dashboard as dash_mod

        def _est_btn_px(btn) -> float:
            lbl = str(getattr(btn, "label", "") or "")
            em = getattr(btn, "emoji", None)
            has_sep_emoji = em is not None and str(em) != ""
            px = 63.0 if has_sep_emoji else 33.0
            for ch in lbl:
                code = ord(ch)
                if code in (0xFE0F, 0xFE0E, 0x200D):
                    continue
                if (
                    (0x1F000 <= code <= 0x1FAFF)
                    or (0x2600 <= code <= 0x27BF)
                    or (0x2300 <= code <= 0x23FF)
                    or (0x2B00 <= code <= 0x2BFF)
                ):
                    px += 14.0
                elif code in (0x25C0, 0x25B6):
                    px += 10.0
                elif code == 0x00B7:
                    px += 4.5
                elif code > 127:
                    px += 10.25
                elif ("A" <= ch <= "Z") or ch == "/":
                    px += 8.2
                elif ch == " ":
                    px += 4.0
                else:
                    px += 6.0
            return px

        def _assert_rows_compact(view, ctx_label: str, max_row_px: float = 385.0):
            if hasattr(view, "to_components"):
                view.to_components()
            by_row = {}
            for item in view.children:
                if isinstance(item, discord.ui.Button):
                    r = item.row if item.row is not None else 0
                    by_row.setdefault(r, []).append(item)
            for r, btns in by_row.items():
                self.assertLessEqual(len(btns), 5, f"{ctx_label} row {r} exceeds 5 buttons")
                row_px = sum(_est_btn_px(b) for b in btns) + max(0, len(btns) - 1) * 9.0
                self.assertLessEqual(
                    row_px,
                    max_row_px,
                    f"{ctx_label} row {r} too wide ({row_px:.1f}px > {max_row_px:.0f}px): {[b.label for b in btns]}",
                )
                for b in btns:
                    lbl = str(b.label or "")
                    self.assertTrue(lbl.strip(), f"{ctx_label} row {r} empty button label")
                    self.assertNotIn("…", lbl, f"{ctx_label} row {r} truncated label: {lbl!r}")
                    if b.emoji and getattr(b.emoji, "id", None) is None:
                        self.fail(f"{ctx_label} row {r} has separate Unicode emoji {b.emoji!r} on labeled button {lbl!r}")

        async def _run():
            import core

            for meta in dash_mod.HOME_SHORTCUT_CATALOG:
                sh = meta.get("short", "")
                self.assertTrue(sh, f"HOME_SHORTCUT_CATALOG missing short label: {meta.get('key')}")
                self.assertLessEqual(
                    dash_mod._display_units(sh),
                    6,
                    f"HOME_SHORTCUT_CATALOG short label too wide: {sh!r}",
                )
            sc_widths = sorted(
                (
                    _est_btn_px(types.SimpleNamespace(label=f"{meta['emoji']}{meta['short']}", emoji=None))
                    for meta in dash_mod.HOME_SHORTCUT_CATALOG
                ),
                reverse=True,
            )
            self.assertLessEqual(sum(sc_widths[:5]) + 4 * 9.0, 385.0, "Worst-case 5 shortcuts exceed 385px")

            cleanup = self._setup_temp_env()
            owner_id = 777001
            member_id = 777002
            prev_owner = core.BOT_OWNER_ID
            core.BOT_OWNER_ID = owner_id
            try:
                client = types.SimpleNamespace(
                    user=types.SimpleNamespace(id=999999, display_name="Norosi"),
                    application_id=999999,
                    owner_id=owner_id,
                    get_cog=lambda name: None,
                )
                u_owner = types.SimpleNamespace(
                    id=owner_id,
                    display_name="Owner",
                    mention=f"<@{owner_id}>",
                    guild_permissions=types.SimpleNamespace(administrator=True),
                )
                u_member = types.SimpleNamespace(
                    id=member_id,
                    display_name="Member",
                    mention=f"<@{member_id}>",
                    guild_permissions=types.SimpleNamespace(administrator=False, manage_guild=False, manage_roles=False, manage_channels=False, manage_messages=False),
                )
                guild = types.SimpleNamespace(
                    id=100,
                    name="TestGuild",
                    owner_id=owner_id,
                    get_member=lambda uid: u_owner if uid == owner_id else (u_member if uid == member_id else None),
                )

                sub_keys = (
                    "sekai_schedule",
                    "music_voice",
                    "relay_novel",
                    "admin_ticket",
                    "admin_sticky",
                    "admin_dday",
                    "admin_music_sched",
                    "admin_reset",
                    "owner_sekai_pickup",
                    "owner_gi_pickup",
                    "owner_hsr_pickup",
                    "owner_fishing_banner",
                    "owner_terminal",
                    "owner_backup_sync",
                    "pokedex_hub",
                    "ranking_hub",
                    "sekai_pull_hub",
                    "gi_banner_hub",
                    "hsr_banner_hub",
                    "life_personal_hub",
                    "sekai_deck",
                    "gi_personal",
                    "hsr_personal",
                    "fishing_personal",
                    "bday_partner",
                )

                for state_tag, all_off in (("ON", False), ("OFF", True)):
                    data = core.load_data()
                    if all_off:
                        st = core._get_guild_toggle_store(data, guild.id, create=True)
                        st["modules"] = {m["key"]: False for m in core.GUILD_FEATURE_MODULES}
                        st["features"] = {k: False for k in core.GUILD_FEATURE_MAP}
                    dash = dash_mod.MasterDashboardView(bot=client, user=u_owner, guild=guild, data=data)

                    # 1) Home view
                    dash.current_category = "home"
                    dash.refresh_components()
                    _assert_rows_compact(dash, f"dashboard:{state_tag}:home")

                    # 2) Every category & every page (owner + regular member)
                    chopped_labels = {"오늘", "월간", "지금", "협동", "채널", "비활성", "즉석 미니"}
                    for cat_key, pages in dash._pages_cache.items():
                        for pg_idx in range(len(pages)):
                            dash.current_category = cat_key
                            dash.current_page = pg_idx
                            dash.sub_mode = None
                            dash.refresh_components()
                            _assert_rows_compact(dash, f"dashboard:{state_tag}:{cat_key}:p{pg_idx + 1}")
                            for r in (0, 1):
                                feat_btns = [
                                    item for item in dash.children
                                    if isinstance(item, discord.ui.Button) and item.row == r
                                ]
                                if feat_btns:
                                    feat_px = sum(_est_btn_px(b) for b in feat_btns) + max(0, len(feat_btns) - 1) * 9.0
                                    self.assertLessEqual(
                                        feat_px,
                                        360.0,
                                        f"dashboard:{state_tag}:{cat_key}:p{pg_idx + 1} row {r} exceeds 360px ({feat_px:.1f}px)",
                                    )
                                    for fb in feat_btns:
                                        lbl_txt = str(fb.label or "")
                                        for bad_tok in chopped_labels:
                                            self.assertFalse(
                                                lbl_txt.endswith(bad_tok) and len(lbl_txt) <= len(bad_tok) + 3,
                                                f"Chopped dashboard label detected in {cat_key} p{pg_idx + 1}: {lbl_txt!r}",
                                            )

                    # 3) Every sub-mode panel (must be <= 3 buttons per feature row)
                    for sk in sub_keys:
                        dash.current_category = "general"
                        dash.sub_mode = sk
                        dash.refresh_components()
                        _assert_rows_compact(dash, f"dashboard:{state_tag}:sub:{sk}")
                        for r in range(4):
                            row_btns = [
                                item
                                for item in dash.children
                                if isinstance(item, discord.ui.Button) and item.row == r
                            ]
                            self.assertLessEqual(
                                len(row_btns),
                                3,
                                f"sub_mode {sk} row {r} should have <=3 buttons",
                            )

                    # 4) DashboardSearchResultView (empty quick keywords & matched results)
                    sv_empty = dash_mod.DashboardSearchResultView(
                        parent_view=dash,
                        keyword="없는기능검색어",
                        matches=[],
                        owner_id=owner_id,
                    )
                    _assert_rows_compact(sv_empty, f"dashboard:{state_tag}:search_empty")

                    sample_items = (
                        dash._pages_cache["general"][0]["items"]
                        + dash._pages_cache["advanced"][0]["items"][:4]
                    )
                    sv = dash_mod.DashboardSearchResultView(
                        parent_view=dash,
                        keyword="테스트",
                        matches=[{"item": it} for it in sample_items],
                        owner_id=owner_id,
                    )
                    _assert_rows_compact(sv, f"dashboard:{state_tag}:search")
                    for r in range(4):
                        row_btns = [
                            item
                            for item in sv.children
                            if isinstance(item, discord.ui.Button) and item.row == r
                        ]
                        self.assertLessEqual(len(row_btns), 3, f"search view row {r} should have <=3 buttons")

                # Regular member tier across all category pages
                dash_mem = dash_mod.MasterDashboardView(bot=client, user=u_member, guild=guild, data=core.load_data())
                for cat_key, pages in dash_mem._pages_cache.items():
                    for pg_idx in range(len(pages)):
                        dash_mem.current_category = cat_key
                        dash_mem.current_page = pg_idx
                        dash_mem.sub_mode = None
                        dash_mem.refresh_components()
                        _assert_rows_compact(dash_mem, f"dashboard:member:{cat_key}:p{pg_idx + 1}")

                # 5) GuildFeatureToggleView (overview + all 13 feature modules)
                fv_ov = dash_mod.GuildFeatureToggleView(
                    bot=client,
                    user=u_owner,
                    guild=guild,
                    data=core.load_data(),
                    parent_view=dash_mem,
                )
                fv_ov.overview_mode = True
                fv_ov._rebuild_items()
                _assert_rows_compact(fv_ov, "feature_toggle:overview")
                for mod_meta in core.GUILD_FEATURE_MODULES:
                    fv = dash_mod.GuildFeatureToggleView(
                        bot=client,
                        user=u_owner,
                        guild=guild,
                        data=core.load_data(),
                        parent_view=dash_mem,
                        initial_module_key=mod_meta["key"],
                    )
                    _assert_rows_compact(fv, f"feature_toggle:{mod_meta['key']}")
                    for item in fv.children:
                        if isinstance(item, discord.ui.Button) and item.row in (1, 2):
                            self.assertNotIn("[ON]", str(item.label or ""))
                            self.assertNotIn("[OFF]", str(item.label or ""))

                # 6) HomeShortcutEditView
                hsev = dash_mod.HomeShortcutEditView(
                    bot=client,
                    user=u_owner,
                    guild=guild,
                    data=core.load_data(),
                    parent_view=dash_mem,
                )
                _assert_rows_compact(hsev, "dashboard:home_shortcut_edit")
            finally:
                core.BOT_OWNER_ID = prev_owner
                cleanup()

        asyncio.run(_run())

    def test_all_safe_views_buttons_compact_and_persistent_roundtrip(self):
        """All SafeViews stay <=560px per row, preserve custom_id on persistent roundtrip, and restore states cleanly."""
        import asyncio
        import importlib
        import pathlib
        import types
        from unittest.mock import MagicMock
        import discord
        import bot as bot_mod
        import core
        from cogs import dashboard as dash_mod, dday as dday_cog, genshin as genshin_cog, hsr as hsr_cog, logger as log_cog, music as music_cog

        for p in sorted((pathlib.Path(__file__).resolve().parent.parent / "cogs").glob("*.py")):
            if p.stem != "__init__":
                importlib.import_module(f"cogs.{p.stem}")

        def _est_btn_px(btn: discord.ui.Button) -> float:
            lbl = str(getattr(btn, "label", "") or "")
            px = 28.0 + (22.0 if getattr(btn, "emoji", None) else 0.0)
            for ch in lbl:
                if ord(ch) > 127:
                    px += 13.0
                elif ch.isspace():
                    px += 4.0
                else:
                    px += 7.5
            return px

        def _iter_action_rows(items: list) -> list[dict]:
            rows: list[dict] = []
            for comp in items:
                if isinstance(comp, dict):
                    if comp.get("type") == 1:
                        rows.append(comp)
                    nested = comp.get("components")
                    if isinstance(nested, list):
                        rows.extend(_iter_action_rows(nested))
            return rows

        def _assert_compact(view: discord.ui.View, label_ctx: str) -> None:
            is_v2 = core.is_layout_view(view)
            comp_rows = view.to_components() if hasattr(view, "to_components") else []
            if is_v2:
                self.assertLessEqual(view.total_children_count, 40, f"{label_ctx}: V2 total_children_count > 40")
                self.assertLessEqual(view.content_length(), 4000, f"{label_ctx}: V2 content_length > 4000")
                for row_idx, rdict in enumerate(_iter_action_rows(comp_rows)):
                    mpx = core.estimate_mobile_row_px(rdict)
                    self.assertLessEqual(
                        mpx,
                        385.0,
                        f"{label_ctx} V2 rendered row {row_idx}: {mpx:.1f}px > 385px",
                    )
                all_items = list(view.walk_children())
            else:
                if comp_rows:
                    self.assertLessEqual(len(comp_rows), 5, f"{label_ctx}: to_components exceeds 5 rows ({len(comp_rows)})")
                    for row_idx, rdict in enumerate(comp_rows):
                        mpx = core.estimate_mobile_row_px(rdict)
                        self.assertLessEqual(
                            mpx,
                            385.0,
                            f"{label_ctx} rendered row {row_idx}: {mpx:.1f}px > 385px",
                        )
                all_items = list(view.children)
            by_row: dict[int, list[discord.ui.Button]] = {}
            cids: set[str] = set()
            for item in all_items:
                cid = getattr(item, "custom_id", None)
                if cid:
                    self.assertNotIn(cid, cids, f"{label_ctx}: duplicate custom_id {cid!r}")
                    cids.add(cid)
                if isinstance(item, discord.ui.Button):
                    if not is_v2:
                        by_row.setdefault(item.row if item.row is not None else -1, []).append(item)
                    lbl = str(item.label or "")
                    self.assertTrue(lbl.strip() or item.emoji, f"{label_ctx}: empty button")
                    self.assertNotIn("…", lbl, f"{label_ctx}: truncated button label {lbl!r}")
                    if item.emoji and getattr(item.emoji, "id", None) is None and lbl.strip():
                        self.fail(f"{label_ctx}: separate Unicode emoji {item.emoji!r} on labeled button {lbl!r}")
                    if item.emoji:
                        em_s = str(item.emoji).replace("\ufe0f", "")
                        self.assertFalse(
                            lbl.replace("\ufe0f", "").startswith(em_s),
                            f"{label_ctx}: duplicate emoji in {lbl!r}",
                        )
                    parts = [p.replace("\ufe0f", "") for p in lbl.split(" ") if p.strip()]
                    if len(parts) >= 2 and parts[0] == parts[1] and any(ord(c) > 0x2600 for c in parts[0]):
                        self.fail(f"{label_ctx}: consecutive identical emoji in {lbl!r}")
                    self.assertNotIn("📺 🌐", lbl.replace("\ufe0f", ""), f"{label_ctx}: double platform emoji in {lbl!r}")
            for r, btns in by_row.items():
                self.assertLessEqual(len(btns), 5, f"{label_ctx} row {r}: >5 buttons")
                rpx = sum(_est_btn_px(b) for b in btns) + max(0, len(btns) - 1) * 8.0
                self.assertLessEqual(
                    rpx,
                    560.0,
                    f"{label_ctx} row {r}: {rpx:.0f}px > 560px ({[b.label for b in btns]})",
                )

        def _est_mobile_px(btn: discord.ui.Button) -> float:
            lbl = str(getattr(btn, "label", "") or "")
            em = getattr(btn, "emoji", None)
            has_sep = em is not None and str(em) != ""
            px = 63.0 if has_sep else 33.0
            for ch in lbl:
                code = ord(ch)
                if code in (0xFE0F, 0xFE0E, 0x200D):
                    continue
                if (
                    (0x1F000 <= code <= 0x1FAFF)
                    or (0x2600 <= code <= 0x27BF)
                    or (0x2300 <= code <= 0x23FF)
                    or (0x2B00 <= code <= 0x2BFF)
                ):
                    px += 14.0
                elif code in (0x25C0, 0x25B6):
                    px += 10.0
                elif code == 0x00B7:
                    px += 4.5
                elif code > 127:
                    px += 10.25
                elif ("A" <= ch <= "Z") or ch == "/":
                    px += 8.2
                elif ch == " ":
                    px += 4.0
                else:
                    px += 6.0
            return px

        def _fake_rows(view: discord.ui.View):
            by_row: dict[int, list[discord.ui.Item]] = {}
            for ch in view.children:
                by_row.setdefault(ch.row if ch.row is not None else 0, []).append(ch)
            return [types.SimpleNamespace(children=by_row[r]) for r in sorted(by_row)]

        async def _run():
            cleanup = self._setup_temp_env()
            owner_id = 777001
            prev_owner = core.BOT_OWNER_ID
            core.BOT_OWNER_ID = owner_id
            try:
                # 0) SafeView._fold_unicode_button_emoji unit invariants
                class _FoldTestView(core.SafeView):
                    pass

                try:
                    fv = _FoldTestView()
                    b_uni = discord.ui.Button(label="테스트", emoji="🚀", row=0)
                    pre_lbl = "🚀 이미포함"
                    b_pre = discord.ui.Button(label=pre_lbl, emoji="🚀", row=0)
                    b_cust = discord.ui.Button(
                        label="커스텀",
                        emoji=discord.PartialEmoji(name="custom_em", id=123456789),
                        row=0,
                    )
                    b_only = discord.ui.Button(label=None, emoji="◀️", row=0)
                    b_dyn = discord.ui.Button(label="동적", row=0)
                    fv.add_item(b_uni)
                    fv.add_item(b_pre)
                    fv.add_item(b_cust)
                    fv.add_item(b_only)
                    fv.add_item(b_dyn)

                    self.assertEqual(b_uni.label, "🚀 테스트")
                    self.assertIsNone(b_uni.emoji)
                    self.assertEqual(b_uni.custom_id, "norosi:_FoldTestView:테스트")
                    self.assertEqual(b_pre.label, "🚀 이미포함")
                    self.assertIsNone(b_pre.emoji)
                    self.assertEqual(b_cust.label, "커스텀")
                    self.assertIsNotNone(b_cust.emoji)
                    self.assertEqual(b_cust.emoji.id, 123456789)
                    self.assertIsNone(b_only.label)
                    self.assertEqual(str(b_only.emoji), "◀️")

                    b_dyn.emoji = "🎵"
                    fv.to_components()
                    self.assertEqual(b_dyn.label, "🎵 동적")
                    self.assertIsNone(b_dyn.emoji)

                    rv = _FoldTestView()
                    wide_labels = ["✨ 매우긴첫번째버튼", "🎲 두번째긴버튼", "🎁 세번째긴버튼", "💎 네번째긴버튼", "🏆 다섯번째버튼"]
                    for wi, wlbl in enumerate(wide_labels):
                        rv.add_item(discord.ui.Button(label=wlbl, row=0, custom_id=f"norosi:_FoldTestView:w{wi}"))
                    before_meta = [(c.label, c.custom_id, c.row) for c in rv.children]
                    reflowed = rv.to_components()
                    self.assertGreater(len(reflowed), 1, "Expected wide 5-button row to reflow across multiple rows")
                    self.assertLessEqual(len(reflowed), 5)
                    for rdict in reflowed:
                        self.assertLessEqual(core.estimate_mobile_row_px(rdict), 385.0)
                    self.assertEqual([(c.label, c.custom_id, c.row) for c in rv.children], before_meta)
                finally:
                    core.SAFE_VIEW_REGISTRY.pop("_FoldTestView", None)

                b = bot_mod.NorosiBot()
                user = MagicMock()
                user.id = owner_id
                user.name = "ci_user"
                user.display_name = "CI유저"
                user.mention = f"<@{owner_id}>"
                user.bot = False
                user.display_avatar = MagicMock(url="https://cdn.discordapp.com/embed/avatars/0.png")
                user.guild_permissions = discord.Permissions.all()

                guild = MagicMock()
                guild.id = 100
                guild.name = "TestGuild"
                guild.members = [user]
                guild.roles = []
                guild.categories = []
                guild.channels = []
                guild.text_channels = []
                guild.voice_channels = []
                guild.me = user
                guild.owner_id = owner_id
                guild.get_member.return_value = user
                guild.get_channel.return_value = None
                guild.get_role.return_value = None

                channel = MagicMock(id=111222333, name="general")

                seen = set()
                for cls in list(core.SAFE_VIEW_REGISTRY.values()):
                    if cls in seen or getattr(cls, "__module__", "").startswith("tests."):
                        continue
                    seen.add(cls)
                    msg0 = MagicMock(id=1, embeds=[], components=[], attachments=[], content="")
                    inter0 = MagicMock(user=user, guild=guild, guild_id=guild.id, channel=channel, channel_id=channel.id, client=b, message=msg0, data={})
                    v = core.reconstruct_safe_view(cls, inter0)
                    self.assertIsNotNone(v, f"{cls.__name__}: reconstruct returned None")
                    _assert_compact(v, cls.__name__)

                    if cls in (music_cog.SharedPlaylistView, music_cog.PlaylistStudioView):
                        r0_btns = [c for c in v.children if isinstance(c, discord.ui.Button) and (c.row or 0) == 0]
                        r0_px = sum(_est_mobile_px(bt) for bt in r0_btns) + max(0, len(r0_btns) - 1) * 9.0
                        self.assertLessEqual(r0_px, 385.0, f"{cls.__name__} Row 0 mobile overflow: {r0_px:.1f}px")

                    rows1 = _fake_rows(v)
                    interactive_cls = (
                        discord.ui.Button,
                        discord.ui.Select,
                        discord.ui.UserSelect,
                        discord.ui.RoleSelect,
                        discord.ui.ChannelSelect,
                        discord.ui.MentionableSelect,
                    )
                    v_items = list(v.walk_children()) if hasattr(v, "walk_children") else list(v.children)
                    for child in v_items:
                        if not isinstance(child, interactive_cls):
                            continue
                        if getattr(child, "url", None) is not None or getattr(child, "style", None) == discord.ButtonStyle.link:
                            continue
                        if getattr(child, "disabled", False):
                            continue
                        cid = getattr(child, "custom_id", "") or ""
                        self.assertTrue(cid, f"{cls.__name__}: missing custom_id")
                        norm_cid = cid
                        for pfx, v_nm in {
                            "countdown:": "CountdownCardView",
                            "link_preview:": "LinkCleanupView",
                            "raid_defense:": "RaidAlertControlView",
                            "relay_novel:": "RelayNovelView",
                            "temp_voice:": "TempVoiceControlView",
                        }.items():
                            if norm_cid.startswith(pfx):
                                norm_cid = f"norosi:{v_nm}:{norm_cid.split(':', 1)[1]}"
                                break
                        if not norm_cid.startswith("norosi:"):
                            continue
                        parts = norm_cid.split(":", 2)
                        v_cls2 = core.SAFE_VIEW_REGISTRY.get(parts[1])
                        self.assertIsNotNone(v_cls2, f"{cls.__name__}: unregistered target {parts[1]!r}")
                        msg2 = MagicMock(id=2, embeds=[], components=rows1, attachments=[], content="")
                        inter2 = MagicMock(
                            user=user, guild=guild, guild_id=guild.id, channel=channel, channel_id=channel.id,
                            client=b, message=msg2,
                            data={"custom_id": cid, "component_type": 2 if isinstance(child, discord.ui.Button) else 3},
                        )
                        v2 = core.reconstruct_safe_view(v_cls2, inter2)
                        self.assertIsNotNone(v2, f"{cls.__name__}: roundtrip reconstruct None for {cid!r}")
                        v2_items = list(v2.walk_children()) if hasattr(v2, "walk_children") else list(v2.children)
                        self.assertTrue(
                            any(getattr(c, "custom_id", None) in (norm_cid, cid) for c in v2_items),
                            f"{cls.__name__}: cid {cid!r} missing after persistent reconstruct",
                        )

                # MasterDashboardView ALL-OFF (Home Row 1 + all 25 sub_modes)
                with core._DATA_LOCK:
                    d_off = core.load_data()
                    store = core._get_guild_toggle_store(d_off, guild.id, create=True)
                    store["modules"] = {m["key"]: False for m in core.GUILD_FEATURE_MODULES}
                    store["features"] = {k: False for k in core.GUILD_FEATURE_MAP}
                    core.save_data(d_off)
                dash_off = dash_mod.MasterDashboardView(bot=b, user=user, guild=guild, data=d_off)
                dash_off.current_category = "home"
                dash_off.refresh_components()
                _assert_compact(dash_off, "dashboard_all_off:home")
                for sk in (
                    "sekai_schedule", "music_voice", "relay_novel", "admin_ticket", "admin_sticky",
                    "admin_dday", "admin_music_sched", "admin_reset", "owner_sekai_pickup",
                    "owner_gi_pickup", "owner_hsr_pickup", "owner_fishing_banner", "owner_terminal",
                    "owner_backup_sync", "pokedex_hub", "ranking_hub", "sekai_pull_hub",
                    "gi_banner_hub", "hsr_banner_hub", "life_personal_hub", "sekai_deck",
                    "gi_personal", "hsr_personal", "fishing_personal", "bday_partner",
                ):
                    dash_off.current_category = "general"
                    dash_off.sub_mode = sk
                    dash_off.refresh_components()
                    _assert_compact(dash_off, f"dashboard_all_off:sub:{sk}")

                # ServerLogHubView detail mode (ON/OFF), AnnouncementPreviewView mention restore, MoodRadioView shuffle restore
                first_k = next(iter(log_cog.LOG_CATEGORY_MAP.keys()))
                for on_val in (True, False):
                    slh = log_cog.ServerLogHubView(guild, {"enabled": True, "events": {first_k: on_val}, "channels": {first_k: 123}}, selected_category=first_k)
                    _assert_compact(slh, f"ServerLogHubView:detail(on={on_val})")

                ap = log_cog.AnnouncementPreviewView(user, guild, channel, "공지제목", "공지본문", mention_mode="here")
                ap_msg = MagicMock(id=10, embeds=[], components=_fake_rows(ap), attachments=[], content="")
                ap_rest = core.reconstruct_safe_view(
                    log_cog.AnnouncementPreviewView,
                    MagicMock(user=user, guild=guild, guild_id=guild.id, channel=channel, channel_id=channel.id, client=b, message=ap_msg, data={}),
                )
                self.assertEqual(ap_rest.mention_mode, "here")

                mr = music_cog.MoodRadioView(user=user, guild=guild, selected_mood="lofi", shuffle_on=False)
                mr_msg = MagicMock(id=11, embeds=[], components=_fake_rows(mr), attachments=[], content="")
                mr_rest = core.reconstruct_safe_view(
                    music_cog.MoodRadioView,
                    MagicMock(user=user, guild=guild, guild_id=guild.id, channel=channel, channel_id=channel.id, client=b, message=mr_msg, data={}),
                )
                self.assertFalse(mr_rest.shuffle_on)

                # BirthdayBoardView public embed with user=None & Genshin/HSR Inventory search compactness
                bb = dday_cog.BirthdayBoardView(None, guild, {"birthdays": {"1": {"month": 5, "day": 1, "user_id": 1}}})
                emb = bb.build_embed(public=True)
                self.assertNotIn("👤 **내 생일", emb.description or "")

                gi = genshin_cog.GenshinInventoryView(guild.id, user)
                gi.search_keyword = "라이덴쇼군"
                gi._build()
                _assert_compact(gi, "GenshinInventoryView:search")

                hi = hsr_cog.HSRInventoryView(guild.id, user)
                hi.search_keyword = "카프카"
                hi._build()
                _assert_compact(hi, "HSRInventoryView:search")
            finally:
                core.BOT_OWNER_ID = prev_owner
                cleanup()

        asyncio.run(_run())


    def test_personal_notify_dnd_deferred_queue_birthday_d1_and_banner_subs(self):
        """Verify #6 personal notify extensions: KST DND window, deferred DM queue, birthday D-1, and banner change notifications."""
        import asyncio
        import datetime
        from unittest.mock import MagicMock
        import bot as bot_mod
        import core
        from cogs import dday as dday_cog

        async def _run():
            cleanup = self._setup_temp_env()
            try:
                ok_w, w_parsed, _ = core.parse_dnd_window_text("23:00~07:00")
                self.assertTrue(ok_w)
                self.assertEqual(w_parsed, {"enabled": True, "start_hour": 23, "end_hour": 7})
                ok_bad, bad_parsed, _ = core.parse_dnd_window_text("25:00~08:00")
                self.assertFalse(ok_bad)
                self.assertIsNone(bad_parsed)

                uid = 881001
                core.set_user_notify_dnd(uid, True, 23, 7, "유저A")
                d = core.load_data()

                # Wrap-around 23:00~07:00 KST
                self.assertTrue(core.is_in_user_dnd_window(d, uid, datetime.datetime(2026, 12, 15, 23, 30, tzinfo=core.KST)))
                self.assertTrue(core.is_in_user_dnd_window(d, uid, datetime.datetime(2026, 12, 16, 6, 59, tzinfo=core.KST)))
                self.assertFalse(core.is_in_user_dnd_window(d, uid, datetime.datetime(2026, 12, 16, 7, 0, tzinfo=core.KST)))
                self.assertFalse(core.is_in_user_dnd_window(d, uid, datetime.datetime(2026, 12, 15, 22, 59, tzinfo=core.KST)))

                # Same-day window 13:00~15:00 KST
                core.set_user_notify_dnd(uid, True, 13, 15, "유저A")
                d = core.load_data()
                self.assertTrue(core.is_in_user_dnd_window(d, uid, datetime.datetime(2026, 12, 15, 13, 0, tzinfo=core.KST)))
                self.assertTrue(core.is_in_user_dnd_window(d, uid, datetime.datetime(2026, 12, 15, 14, 59, tzinfo=core.KST)))
                self.assertFalse(core.is_in_user_dnd_window(d, uid, datetime.datetime(2026, 12, 15, 12, 59, tzinfo=core.KST)))
                self.assertFalse(core.is_in_user_dnd_window(d, uid, datetime.datetime(2026, 12, 15, 15, 0, tzinfo=core.KST)))

                # Deferred DM queue dedup + hold during DND + release after DND
                added1 = core.enqueue_user_pending_notify_dm_in_data(
                    d, uid, "생일 D-1 알림", "내일은 생일!", dedup_key="bday_d1:2026-12-16"
                )
                added_dup = core.enqueue_user_pending_notify_dm_in_data(
                    d, uid, "생일 D-1 알림", "중복", dedup_key="bday_d1:2026-12-16"
                )
                self.assertTrue(added1)
                self.assertFalse(added_dup)

                during_dnd = core.pop_due_pending_notify_dms_in_data(
                    d, now_kst=datetime.datetime(2026, 12, 15, 13, 30, tzinfo=core.KST)
                )
                self.assertEqual(during_dnd, [])

                after_dnd = core.pop_due_pending_notify_dms_in_data(
                    d, now_kst=datetime.datetime(2026, 12, 15, 15, 5, tzinfo=core.KST)
                )
                self.assertEqual(len(after_dnd), 1)
                self.assertEqual(after_dnd[0][0], str(uid))
                self.assertEqual(after_dnd[0][1]["title"], "생일 D-1 알림")
                self.assertEqual(
                    core.pop_due_pending_notify_dms_in_data(
                        d, now_kst=datetime.datetime(2026, 12, 15, 15, 10, tzinfo=core.KST)
                    ),
                    [],
                )

                # Banner notification subscriptions & change detection
                subs, prefs_after = core.set_user_banner_notify_subs(uid, ["proseka_fes"], "유저A")
                self.assertEqual(subs, ["proseka_fes"])
                self.assertTrue(prefs_after["banner"])

                b = bot_mod.NorosiBot()
                d_ban = core.load_data()
                d_ban.setdefault("gacha_pickup", {})["banner_type"] = "normal"
                # Seed run (no previous baseline -> silent seed)
                first_dms, first_changed = b._collect_banner_change_dms(
                    d_ban, now_kst=datetime.datetime(2026, 12, 15, 10, 0, tzinfo=core.KST)
                )
                self.assertEqual(first_dms, [])
                self.assertTrue(first_changed)

                # Transition to Colorful Fes outside DND -> queued/returned DM
                d_ban["gacha_pickup"]["banner_type"] = "fes"
                fes_dms, fes_changed = b._collect_banner_change_dms(
                    d_ban, now_kst=datetime.datetime(2026, 12, 15, 10, 1, tzinfo=core.KST)
                )
                self.assertTrue(fes_changed)
                self.assertEqual(len(fes_dms), 1)
                self.assertEqual(fes_dms[0][0], str(uid))
                self.assertIn("컬러풀 페스", fes_dms[0][1]["title"])

                # Same state again -> no duplicate
                dup_dms, _ = b._collect_banner_change_dms(
                    d_ban, now_kst=datetime.datetime(2026, 12, 15, 10, 2, tzinfo=core.KST)
                )
                self.assertEqual(dup_dms, [])

                # Unsubscribe empties banner toggle too
                subs_off, prefs_off = core.set_user_banner_notify_subs(uid, [], "유저A")
                self.assertEqual(subs_off, [])
                self.assertFalse(prefs_off["banner"])

                # Birthday D-1 opt-in & PersonalNotifySettingsView layout check (defaults to True)
                init_p = core.get_user_personal_notify_prefs(core.load_data(), uid)
                self.assertTrue(init_p["birthday_d1"])
                _, d1_off, p_off = core.toggle_user_personal_notify_pref(uid, "birthday_d1", "유저A")
                self.assertFalse(d1_off)
                self.assertFalse(p_off["birthday_d1"])
                _, d1_on, all_p = core.toggle_user_personal_notify_pref(uid, "birthday_d1", "유저A")
                self.assertTrue(all_p["birthday_d1"])
                self.assertTrue(d1_on)
                u_mock = MagicMock(id=uid, display_name="유저A")
                nv = dday_cog.PersonalNotifySettingsView(
                    u_mock,
                    prefs=all_p,
                    dnd={"enabled": True, "start_hour": 23, "end_hour": 7},
                    banner_subs=["proseka_fes"],
                )
                n_rows = nv.to_components()
                self.assertLessEqual(len(n_rows), 5)
                for row_dict in n_rows:
                    self.assertLessEqual(core.estimate_mobile_row_px(row_dict), 385.0)
            finally:
                cleanup()

        asyncio.run(_run())

    def test_meal_recommendation_dashboard_randomizes_each_meal(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch

        from cogs import dashboard

        view = dashboard.MasterDashboardView(
            user=SimpleNamespace(id=123, display_name="tester"),
            data={},
        )
        self.assertIn(
            "아침·점심·저녁 추천",
            [item["label"] for item in view._pages_cache["personal"][2]["items"]],
        )
        self.assertEqual(dashboard.SUB_MODE_PARENT_MAP["meal_recommendation"], ("personal", 2))
        self.assertEqual(
            len(view._get_sub_mode_definition("meal_recommendation")["buttons"]),
            4,
        )

        view.current_category = "personal"
        view.current_page = 2
        view.sub_mode = "meal_recommendation"
        view.refresh_components()
        with patch("cogs.dashboard.random.choice", side_effect=lambda options: options[0]):
            initial = view._get_meal_recommendations().copy()
        for meal, menu in initial.items():
            self.assertIn(menu, dashboard._MEAL_RECOMMENDATION_OPTIONS[meal])

        embed = view.build_current_embed()
        for meal_label in ("아침", "점심", "저녁"):
            self.assertIn(meal_label, embed.description)

        new_breakfast = dashboard._MEAL_RECOMMENDATION_OPTIONS["breakfast"][-1]

        async def _reroll_breakfast():
            with patch("cogs.dashboard.random.choice", return_value=new_breakfast), patch.object(
                core,
                "safe_edit_response",
                new=AsyncMock(),
            ):
                await view._sub_meal_recommend_breakfast(SimpleNamespace())

        asyncio.run(_reroll_breakfast())
        rerolled = view._get_meal_recommendations()
        self.assertEqual(rerolled["breakfast"], new_breakfast)
        self.assertEqual(rerolled["lunch"], initial["lunch"])
        self.assertEqual(rerolled["dinner"], initial["dinner"])

    def test_dashboard_recent_used_features_mru_quick_jump_and_embed(self):
        """Verify #7 /설정 MRU tracking (cap 5), permission/disabled filtering in quick_jump_select, routing, and Home embed summary."""
        import asyncio
        import types
        from unittest.mock import AsyncMock, MagicMock, patch
        import core
        import cogs.dashboard as dash_mod

        async def _run():
            cleanup = self._setup_temp_env()
            owner_id = 777001
            member_id = 777002
            prev_owner = core.BOT_OWNER_ID
            core.BOT_OWNER_ID = owner_id
            try:
                uid = member_id
                cbs = [
                    "_act_attendance",
                    "_act_fishing",
                    "_act_music_recommend",
                    "_act_gacha_main",
                    "_act_life_hub",
                    "_act_today_fortune",
                    "_act_attendance",  # promote duplicate to front
                    "_act_admin_dday",  # admin-only item to verify member filtering
                ]
                for cb_name in cbs:
                    with core._DATA_LOCK:
                        d_mut = core.load_data()
                        core.record_user_recent_dashboard_feature_in_data(d_mut, uid, cb_name, "멤버")
                        core.save_data(d_mut)

                d = core.load_data()
                recent = core.get_user_recent_dashboard_features(d, uid)
                self.assertLessEqual(len(recent), 5)
                self.assertEqual(recent[0], "_act_admin_dday")
                self.assertEqual(recent[1], "_act_attendance")
                self.assertEqual(len(set(recent)), len(recent))

                # Disable fishing on guild 100
                store = core._get_guild_toggle_store(d, 100, create=True)
                store["features"]["feat_fishing"] = False
                core.save_data(d)

                u_member = types.SimpleNamespace(
                    id=member_id,
                    display_name="Member",
                    mention=f"<@{member_id}>",
                    guild_permissions=types.SimpleNamespace(
                        administrator=False,
                        manage_guild=False,
                        manage_roles=False,
                        manage_channels=False,
                        manage_messages=False,
                    ),
                )
                guild = types.SimpleNamespace(id=100, name="TestGuild", owner_id=owner_id, get_member=lambda x: u_member if x == member_id else None)
                client = types.SimpleNamespace(
                    user=types.SimpleNamespace(id=999999, display_name="Norosi"),
                    application_id=999999,
                    owner_id=owner_id,
                    get_cog=lambda name: None,
                )
                dash = dash_mod.MasterDashboardView(bot=client, user=u_member, guild=guild, data=core.load_data())
                dash.current_category = "home"
                dash.refresh_components()

                qj_sel = next(
                    c for c in dash.children
                    if getattr(c, "custom_id", "") == "norosi:Settings:quick_jump_select"
                )
                qj_opts = qj_sel.options
                self.assertLessEqual(len(qj_opts), 25)
                recent_vals = [opt.value for opt in qj_opts if str(opt.value).startswith("recent:")]
                self.assertIn("recent:_act_attendance", recent_vals)
                self.assertNotIn("recent:_act_admin_dday", recent_vals)
                self.assertNotIn("recent:_act_fishing", recent_vals)

                emb = dash._build_home_embed()
                emb_blob = "\n".join([emb.description or ""] + [f"{f.name}\n{f.value}" for f in emb.fields])
                self.assertIn("최근 사용", emb_blob)

                # Verify recent:<cb_name> selection invokes target callback
                real_att_item = next(
                    it
                    for cat_pages in dash._pages_cache.values()
                    for p_obj in cat_pages
                    for it in p_obj.get("items", [])
                    if dash._extract_callback_name(it.get("cb")) == "_act_attendance"
                )
                mock_cb = AsyncMock()
                mock_cb._feat_cb_name = "_act_attendance"
                inter = MagicMock(
                    user=u_member,
                    guild=guild,
                    guild_id=guild.id,
                    client=client,
                    data={"values": ["recent:_act_attendance"]},
                )
                with patch.dict(real_att_item, {"cb": mock_cb}):
                    await dash._on_home_quick_jump_selected(inter)
                mock_cb.assert_awaited_once_with(inter)
            finally:
                core.BOT_OWNER_ID = prev_owner
                cleanup()

        asyncio.run(_run())

    def test_owner_console_channel_binding_commands_and_safety(self):
        """Verify Owner Console Channel binding, guild cleanup, non-owner/#/@everyone safety, and secret redaction."""
        import asyncio
        import types
        from unittest.mock import AsyncMock, MagicMock
        import discord
        import bot as bot_mod
        import core

        async def _run():
            cleanup = self._setup_temp_env()
            owner_id = 777001
            other_id = 777002
            prev_owner = core.BOT_OWNER_ID
            core.BOT_OWNER_ID = owner_id
            try:
                with core._DATA_LOCK:
                    d = core.load_data()
                    s_dict = core.ensure_dict_path(d, "settings")
                    con_map = s_dict.setdefault("owner_console_channels", {})
                    con_map["100"] = 555001
                    con_map["200"] = 555002
                    core.save_data(d)

                d2 = core.normalize_data(core.load_data())
                self.assertEqual(d2["settings"]["owner_console_channels"].get("100"), 555001)
                core.delete_all_guild_data(100)
                d3 = core.load_data()
                self.assertNotIn("100", d3["settings"].get("owner_console_channels", {}))
                self.assertIn("200", d3["settings"].get("owner_console_channels", {}))

                # Re-bind guild 100 channel 555001 for dispatch tests
                with core._DATA_LOCK:
                    d4 = core.load_data()
                    d4.setdefault("settings", {}).setdefault("owner_console_channels", {})["100"] = 555001
                    core.save_data(d4)

                b = bot_mod.NorosiBot()
                b.process_commands = AsyncMock()
                ch_mock = MagicMock(id=555001)
                ch_mock.send = AsyncMock()
                guild_mock = types.SimpleNamespace(id=100, name="OpsGuild", member_count=42, get_channel=lambda cid: ch_mock if cid == 555001 else None)

                # Non-owner / bot / webhook / '#' comment / '!' prefix should be ignored via on_message
                for bad_msg in (
                    types.SimpleNamespace(author=types.SimpleNamespace(id=other_id, bot=False), webhook_id=None, guild=guild_mock, channel=ch_mock, content="도움"),
                    types.SimpleNamespace(author=types.SimpleNamespace(id=owner_id, bot=True), webhook_id=None, guild=guild_mock, channel=ch_mock, content="도움"),
                    types.SimpleNamespace(author=types.SimpleNamespace(id=owner_id, bot=False), webhook_id=999, guild=guild_mock, channel=ch_mock, content="도움"),
                    types.SimpleNamespace(author=types.SimpleNamespace(id=owner_id, bot=False), webhook_id=None, guild=guild_mock, channel=ch_mock, content="# 메모용 주석"),
                    types.SimpleNamespace(author=types.SimpleNamespace(id=owner_id, bot=False), webhook_id=None, guild=guild_mock, channel=ch_mock, content="!상태"),
                ):
                    await b.on_message(bad_msg)
                ch_mock.send.assert_not_called()

                # Owner executes console commands (including through on_message)
                for cmd_txt in ("도움", "상태", "배너", "유저", "db", "git status"):
                    ch_mock.send.reset_mock()
                    ok_msg = types.SimpleNamespace(
                        author=types.SimpleNamespace(id=owner_id, bot=False),
                        webhook_id=None,
                        guild=guild_mock,
                        channel=ch_mock,
                        content=cmd_txt,
                    )
                    await b.on_message(ok_msg)
                    ch_mock.send.assert_awaited()
                    call_kw = ch_mock.send.call_args.kwargs
                    am = call_kw.get("allowed_mentions")
                    self.assertIsNotNone(am)
                    self.assertEqual(am.to_dict(), discord.AllowedMentions.none().to_dict())

                # Redact secrets check
                fake_tok = "gsk_1234567890abcdefghij1234567890"
                red = core.redact_secrets(f"Bearer {fake_tok}")
                self.assertNotIn(fake_tok, red)
            finally:
                core.BOT_OWNER_ID = prev_owner
                cleanup()

        asyncio.run(_run())

    def test_per_server_birthdays_legacy_migration_and_button_ux(self):
        """Verify per-server birthday isolation, legacy migration to 하은이 놀이터, modal prefill, board refresh, and dynamic button UX."""
        import asyncio
        import types
        from unittest.mock import AsyncMock, MagicMock
        import discord
        import core
        from cogs import dday as dday_cog, stats as stats_cog

        async def _run():
            cleanup = self._setup_temp_env()
            try:
                guild_haeun = types.SimpleNamespace(id=100, name="하은이 놀이터", get_member=lambda uid: None)
                guild_other = types.SimpleNamespace(id=200, name="다른 서버", get_member=lambda uid: None)
                user_a = types.SimpleNamespace(
                    id=9001,
                    name="haeun_user",
                    display_name="하은유저",
                    mention="<@9001>",
                    display_avatar=types.SimpleNamespace(url="https://example.com/a.png"),
                    created_at=None,
                    joined_at=None,
                    roles=[],
                )

                # 1) Seed legacy flat birthdays and confirm strict isolation before migration
                with core._DATA_LOCK:
                    d = core.load_data()
                    d["birthdays"] = {
                        "9001": {"month": 3, "day": 9, "name": "하은유저", "memo": "기존 메모"},
                        "9002": {"month": 8, "day": 31, "name": "미쿠팬", "memo": ""},
                    }
                    core.save_data(d)

                d_pre = core.load_data()
                # Other named server must NOT see legacy 하은이 놀이터 entries
                self.assertEqual(
                    core.get_guild_birthdays_map(d_pre, guild_other.id, guild_name=guild_other.name),
                    {},
                )
                self.assertIsNone(
                    core.get_user_birthday_in_guild(d_pre, guild_other.id, user_a.id, guild_name=guild_other.name)
                )

                # 2) Auto-migrate legacy flat birthdays into 하은이 놀이터
                migrated_count, migrated_gid, migrated_gname = core.migrate_legacy_birthdays_for_guilds_in_data(
                    d_pre, [guild_other, guild_haeun]
                )
                self.assertEqual(migrated_count, 2)
                self.assertEqual(migrated_gid, 100)
                self.assertEqual(migrated_gname, "하은이 놀이터")
                self.assertEqual(d_pre.get("birthdays"), {})
                self.assertEqual(d_pre.get("settings", {}).get("legacy_birthdays_migrated_guild_id"), 100)
                haeun_map = core.get_guild_birthdays_map(d_pre, guild_haeun.id, guild_name=guild_haeun.name)
                self.assertIn("9001", haeun_map)
                self.assertIn("9002", haeun_map)
                self.assertEqual(haeun_map["9001"]["memo"], "기존 메모")
                self.assertEqual(
                    core.get_guild_birthdays_map(d_pre, guild_other.id, guild_name=guild_other.name),
                    {},
                )

                # Idempotent re-run & merge_remote_and_local_data anti-resurrection
                self.assertEqual(
                    core.migrate_legacy_birthdays_for_guilds_in_data(d_pre, [guild_other, guild_haeun])[0],
                    0,
                )
                remote_stale = core.normalize_data({
                    "birthdays": {"9999": {"month": 1, "day": 1, "name": "유령"}},
                })
                merged = core._merge_local_and_remote(d_pre, remote_stale)
                self.assertEqual(merged.get("birthdays"), {})
                self.assertIn("9001", merged.get("guild_birthdays", {}).get("100", {}))
                merged_rev = core._merge_local_and_remote(remote_stale, d_pre)
                self.assertEqual(merged_rev.get("birthdays"), {})
                self.assertIn("9001", merged_rev.get("guild_birthdays", {}).get("100", {}))

                # 3) Same user registers different birthday in another server -> completely isolated
                core.set_guild_birthday_in_data(
                    d_pre, guild_other.id, user_a.id,
                    "다른별명", 11, 22, "서버2 메모",
                    guild_name=guild_other.name,
                )
                core.save_data(d_pre)

                b_haeun = core.get_user_birthday_in_guild(d_pre, guild_haeun.id, user_a.id, guild_name=guild_haeun.name)
                b_other = core.get_user_birthday_in_guild(d_pre, guild_other.id, user_a.id, guild_name=guild_other.name)
                self.assertEqual((b_haeun["month"], b_haeun["day"]), (3, 9))
                self.assertEqual((b_other["month"], b_other["day"]), (11, 22))

                # Profile embed reflects each guild's own birthday
                inter_100 = types.SimpleNamespace(guild=guild_haeun, guild_id=guild_haeun.id, user=user_a)
                inter_200 = types.SimpleNamespace(guild=guild_other, guild_id=guild_other.id, user=user_a)
                emb_100 = stats_cog.build_user_profile_embed(inter_100, user_a, d_pre)
                emb_200 = stats_cog.build_user_profile_embed(inter_200, user_a, d_pre)
                blob_100 = "\n".join(f"{f.name} {f.value}" for f in emb_100.fields)
                blob_200 = "\n".join(f"{f.name} {f.value}" for f in emb_200.fields)
                self.assertIn("03월 09일", blob_100)
                self.assertNotIn("11월 22일", blob_100)
                self.assertIn("11월 22일", blob_200)
                self.assertNotIn("03월 09일", blob_200)

                # 4) BirthdayBoardView dynamic UX & BirthdayRegisterModal prefill
                user_new = types.SimpleNamespace(id=9999, display_name="신규유저", mention="<@9999>")
                view_new = dday_cog.BirthdayBoardView(user_new, guild_haeun, d_pre)
                view_reg = dday_cog.BirthdayBoardView(user_a, guild_haeun, d_pre)
                self.assertEqual(view_new.register_bday_btn.label, "🎂 내 생일 등록")
                self.assertEqual(view_new.register_bday_btn.style, discord.ButtonStyle.success)
                self.assertEqual(view_reg.register_bday_btn.label, "✏️ 내 생일 수정")
                self.assertEqual(view_reg.register_bday_btn.style, discord.ButtonStyle.primary)
                self.assertEqual(view_reg.refresh_bday_btn.label, "🔄 새로고침")

                for v_chk in (view_new, view_reg):
                    comp_rows = v_chk.to_components()
                    self.assertLessEqual(len(comp_rows), 5)
                    for rdict in comp_rows:
                        self.assertLessEqual(core.estimate_mobile_row_px(rdict), 385.0)

                modal_prefill = dday_cog.BirthdayRegisterModal(
                    view_reg,
                    existing_bday={"month": 3, "day": 9, "memo": "기존 메모"},
                )
                self.assertEqual(modal_prefill.mm_dd_input.default, "03-09")
                self.assertEqual(modal_prefill.memo_input.default, "기존 메모")

                # 5) Posted board refresh targets only the requested guild when guild_id is specified
                msg_100 = MagicMock()
                msg_100.edit = AsyncMock()
                msg_200 = MagicMock()
                msg_200.edit = AsyncMock()
                ch_100 = MagicMock()
                ch_100.fetch_message = AsyncMock(return_value=msg_100)
                ch_200 = MagicMock()
                ch_200.fetch_message = AsyncMock(return_value=msg_200)
                bot_user = types.SimpleNamespace(id=1, display_name="Norosi", mention="<@1>")
                guild_haeun.get_channel = lambda cid: ch_100 if cid == 501 else None
                guild_other.get_channel = lambda cid: ch_200 if cid == 502 else None
                guild_haeun.me = bot_user
                guild_other.me = bot_user

                with core._DATA_LOCK:
                    d_posts = core.load_data()
                    d_posts["birthday_board_posts"] = {
                        "100": {"channel_id": 501, "message_id": 601},
                        "200": {"channel_id": 502, "message_id": 602},
                    }
                    core.save_data(d_posts)

                fake_bot = types.SimpleNamespace(
                    user=bot_user,
                    get_guild=lambda gid: guild_haeun if gid == 100 else (guild_other if gid == 200 else None),
                    get_channel=lambda cid: ch_100 if cid == 501 else (ch_200 if cid == 502 else None),
                    fetch_channel=AsyncMock(),
                )
                refreshed_count = await dday_cog.refresh_posted_birthday_boards(fake_bot, guild_id=100)
                self.assertEqual(refreshed_count, 1)
                msg_100.edit.assert_awaited_once()
                edit_kwargs = msg_100.edit.await_args.kwargs
                import json as _json
                self.assertIsInstance(edit_kwargs.get("view"), dday_cog.PostedBirthdayBoardView)
                self.assertTrue(edit_kwargs["view"].has_components_v2())
                self.assertIn("🎂 내 생일 등록", _json.dumps(edit_kwargs["view"].to_components(), ensure_ascii=False))
                msg_200.edit.assert_not_called()

                # 5b) PostedBirthdayBoardView persistent buttons, mobile width, modal register & 2-step delete
                dday_cog.PostedBirthdayBoardView._confirm_bday_del_until.clear()
                dday_cog.PostedBirthdayBoardView._guild_refresh_ts.clear()
                pub_view = dday_cog.PostedBirthdayBoardView()
                self.assertIsNone(pub_view.timeout)
                self.assertEqual(pub_view.register_my_bday_btn.label, "🎂 내 생일 등록")
                self.assertEqual(pub_view.delete_my_bday_btn.label, "🗑️ 내 생일 삭제")
                self.assertEqual(pub_view.refresh_public_board_btn.label, "🔄 새로고침")
                self.assertEqual(pub_view.countdown_detail_btn.label, "⏱️ 카운트다운")
                self.assertEqual(pub_view.cycle_theme_btn.label, "🎨 테마 전환")
                pub_rows = pub_view.to_components()
                self.assertEqual(len(pub_rows), 3)
                for rdict in pub_rows:
                    self.assertLessEqual(core.estimate_mobile_row_px(rdict), 350.0)
                for item in pub_view.children:
                    self.assertTrue(bool(getattr(item, "custom_id", None)))
                    self.assertIsNone(getattr(item, "emoji", None))

                # Click [🎂 내 생일 등록] on posted board -> opens BirthdayRegisterModal -> submits & updates board
                pub_msg = MagicMock()
                pub_msg.id = 601
                pub_msg.edit = AsyncMock()
                sent_modals = []

                class _FakeResp:
                    def __init__(self):
                        self._done = False
                        self.sent = []
                        self.deferred = False

                    def is_done(self):
                        return self._done

                    async def send_modal(self, modal):
                        self._done = True
                        sent_modals.append(modal)

                    async def defer(self, **kwargs):
                        self._done = True
                        self.deferred = True

                    async def send_message(self, content=None, **kwargs):
                        self._done = True
                        self.sent.append((content, kwargs))

                    async def edit_message(self, **kwargs):
                        self._done = True

                user_c = types.SimpleNamespace(id=9003, display_name="신규멤버", mention="<@9003>")
                inter_open = types.SimpleNamespace(
                    guild=guild_haeun,
                    user=user_c,
                    message=pub_msg,
                    client=fake_bot,
                    response=_FakeResp(),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                await pub_view.register_my_bday_btn.callback(inter_open)
                self.assertEqual(len(sent_modals), 1)
                opened_modal = sent_modals[0]
                self.assertIsNone(opened_modal.board_view)
                self.assertIs(opened_modal._public_board_message, pub_msg)

                opened_modal.mm_dd_input._value = "07-19"
                opened_modal.memo_input._value = "전광판 직등록"
                inter_submit = types.SimpleNamespace(
                    guild=guild_haeun,
                    user=user_c,
                    message=pub_msg,
                    client=fake_bot,
                    response=_FakeResp(),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                await opened_modal.on_submit(inter_submit)
                d_after_pub_reg = core.load_data()
                rec_c = core.get_user_birthday_in_guild(d_after_pub_reg, guild_haeun.id, user_c.id, guild_name=guild_haeun.name)
                self.assertIsNotNone(rec_c)
                self.assertEqual((rec_c["month"], rec_c["day"], rec_c["memo"]), (7, 19, "전광판 직등록"))
                self.assertIsNone(core.get_user_birthday_in_guild(d_after_pub_reg, guild_other.id, user_c.id, guild_name=guild_other.name))
                pub_msg.edit.assert_awaited_once()
                self.assertIsInstance(pub_msg.edit.await_args.kwargs.get("view"), dday_cog.PostedBirthdayBoardView)

                # Click [🗑️ 내 생일 삭제] twice (1st arms across fresh view instance, 2nd deletes & updates board)
                pub_msg.edit.reset_mock()
                inter_del_1 = types.SimpleNamespace(
                    guild=guild_haeun,
                    user=user_c,
                    message=pub_msg,
                    client=fake_bot,
                    response=_FakeResp(),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                await pub_view.delete_my_bday_btn.callback(inter_del_1)
                self.assertIsNotNone(core.get_user_birthday_in_guild(core.load_data(), guild_haeun.id, user_c.id, guild_name=guild_haeun.name))

                pub_view_fresh = dday_cog.PostedBirthdayBoardView()
                inter_del_2 = types.SimpleNamespace(
                    guild=guild_haeun,
                    user=user_c,
                    message=pub_msg,
                    client=fake_bot,
                    response=_FakeResp(),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                await pub_view_fresh.delete_my_bday_btn.callback(inter_del_2)
                self.assertIsNone(core.get_user_birthday_in_guild(core.load_data(), guild_haeun.id, user_c.id, guild_name=guild_haeun.name))
                pub_msg.edit.assert_awaited_once()

                # 6) Deletion isolation (guild & user cleanup)
                d_del = core.load_data()
                self.assertTrue(core.delete_guild_birthday_in_data(d_del, guild_haeun.id, user_a.id))
                core.save_data(d_del)
                self.assertIsNone(core.get_user_birthday_in_guild(d_del, guild_haeun.id, user_a.id, guild_name=guild_haeun.name))
                self.assertIsNotNone(core.get_user_birthday_in_guild(d_del, guild_other.id, user_a.id, guild_name=guild_other.name))

                core.delete_all_guild_data(guild_other.id)
                d_after_guild_del = core.load_data()
                self.assertNotIn("200", d_after_guild_del.get("guild_birthdays", {}))
                self.assertNotIn("200", d_after_guild_del.get("birthday_board_posts", {}))
                self.assertNotIn("200", d_after_guild_del.get("birthday_board_themes", {}))
                self.assertIn("100", d_after_guild_del.get("guild_birthdays", {}))

                core.delete_all_user_data(9002)
                d_after_user_del = core.load_data()
                self.assertNotIn("9002", d_after_user_del.get("guild_birthdays", {}).get("100", {}))
            finally:
                cleanup()

        asyncio.run(_run())

    def test_birthday_board_animations_and_per_server_countdown_component(self):
        """Verify animated GIF banner rendering, per-server animation themes, live countdown math, and ServerBirthdayCountdownView UI."""
        import datetime as _dt
        import types
        import discord
        from unittest.mock import AsyncMock, patch
        import cogs.dday as dday_cog

        async def _run():
            cleanup = self._setup_temp_env()
            try:
                now_fixed = _dt.datetime(2026, 6, 15, 14, 30, 0, tzinfo=core.KST)
                guild_a = types.SimpleNamespace(
                    id=101,
                    name="알파 서버",
                    get_member=lambda uid: types.SimpleNamespace(id=uid) if uid in (5001, 5002, 5003) else None,
                    me=types.SimpleNamespace(id=1, display_name="Norosi", mention="<@1>"),
                )
                guild_b = types.SimpleNamespace(
                    id=202,
                    name="베타 서버",
                    get_member=lambda uid: types.SimpleNamespace(id=uid) if uid in (6001,) else None,
                    me=types.SimpleNamespace(id=1, display_name="Norosi", mention="<@1>"),
                )
                user_1 = types.SimpleNamespace(id=5001, display_name="오늘주인공", mention="<@5001>", guild_permissions=discord.Permissions(administrator=True))
                user_2 = types.SimpleNamespace(id=5002, display_name="임박멤버", mention="<@5002>", guild_permissions=discord.Permissions.none())

                with core._DATA_LOCK:
                    d = core.load_data()
                    core.set_guild_birthday_in_data(d, guild_a.id, 5001, "오늘주인공", 6, 15, "축하해줘!", guild_name=guild_a.name)
                    core.set_guild_birthday_in_data(d, guild_a.id, 5002, "임박멤버", 6, 20, "5일 남음", guild_name=guild_a.name)
                    core.set_guild_birthday_in_data(d, guild_a.id, 5003, "가을멤버", 10, 3, "가을 생일", guild_name=guild_a.name)
                    core.set_guild_birthday_in_data(d, guild_b.id, 6001, "베타멤버", 12, 25, "크리스마스", guild_name=guild_b.name)
                    core.save_data(d)

                # 1) Per-server countdown snapshot math & isolation
                snap_a = core.compute_guild_birthday_countdowns(
                    d, guild_a.id, guild_name=guild_a.name, member_filter=guild_a.get_member, now_kst=now_fixed
                )
                snap_b = core.compute_guild_birthday_countdowns(
                    d, guild_b.id, guild_name=guild_b.name, member_filter=guild_b.get_member, now_kst=now_fixed
                )
                self.assertEqual(snap_a["total_count"], 3)
                self.assertEqual(snap_a["this_month_count"], 2)
                self.assertEqual(snap_a["within_30d_count"], 2)
                self.assertEqual(snap_a["effective_mode"], "today")
                self.assertEqual(len(snap_a["today_list"]), 1)
                self.assertEqual(snap_a["today_list"][0]["user_id"], 5001)
                self.assertEqual(snap_a["today_list"][0]["progress_pct"], 100)
                self.assertEqual(snap_a["today_list"][0]["hours_left"], 9)
                self.assertEqual(snap_a["today_list"][0]["minutes_left"], 30)

                entry_5002 = next(e for e in snap_a["entries"] if e["user_id"] == 5002)
                self.assertEqual(entry_5002["days_left"], 5)
                self.assertEqual(entry_5002["urgency"], "imminent")
                self.assertGreater(entry_5002["target_ts"], int(now_fixed.timestamp()))
                self.assertEqual(entry_5002["season_badge"], "🌊 여름")

                self.assertEqual(snap_b["total_count"], 1)
                self.assertEqual(snap_b["effective_mode"], "normal")
                self.assertEqual(snap_b["next_entry"]["user_id"], 6001)
                self.assertEqual(snap_b["next_entry"]["season_badge"], "❄️ 겨울")

                # 1b) Remaining-time & theme display helpers (fixes days omission & auto theme mismatch)
                self.assertEqual(
                    core.format_birthday_remaining_time(snap_a["today_list"][0]),
                    "자정까지 9시간 30분 남음",
                )
                self.assertEqual(
                    core.format_birthday_remaining_time(entry_5002),
                    "4일 9시간 30분 남음",
                )
                self.assertEqual(
                    core.format_birthday_remaining_time({"is_today": False, "exact_days": 0, "hours_left": 9, "minutes_left": 30}),
                    "9시간 30분 남음",
                )
                auto_today_theme = core.resolve_birthday_theme_display(snap_a)
                self.assertIn("자동", auto_today_theme["effective_label"])
                self.assertIn("파티", auto_today_theme["effective_label"])
                self.assertEqual(auto_today_theme["next_key"], "confetti")
                self.assertIn("네온 파티", auto_today_theme["next_label"])
                auto_imminent = core.resolve_birthday_theme_display(
                    {"theme_key": "auto", "effective_mode": "imminent", "today_list": []}
                )
                self.assertIn("자동", auto_imminent["effective_label"])
                self.assertIn("임박", auto_imminent["effective_label"])

                # 2) Per-server theme cycle & isolation
                self.assertEqual(core.get_guild_birthday_theme(d, guild_a.id), "auto")
                self.assertEqual(core.cycle_guild_birthday_theme_in_data(d, guild_a.id), "confetti")
                self.assertEqual(core.cycle_guild_birthday_theme_in_data(d, guild_a.id), "aurora")
                self.assertEqual(core.get_guild_birthday_theme(d, guild_b.id), "auto")
                core.save_data(d)

                # 3) Animated GIF renderer executes all frames, draws pure Korean remaining-time/theme labels, and produces valid GIF payload
                saved_gif_calls = []
                drawn_texts = []

                class _DummyImg:
                    def __init__(self, mode="RGBA", size=(760, 210)):
                        self.mode = mode
                        self.size = size
                    def copy(self): return _DummyImg(self.mode, self.size)
                    def convert(self, mode, **kw): return _DummyImg(mode, self.size)
                    def save(self, fp, **kw):
                        saved_gif_calls.append(kw)
                        fp.write(b"GIF89a_TEST_ANIMATED_BANNER")

                class _DummyDraw:
                    def line(self, *a, **kw): pass
                    def polygon(self, *a, **kw): pass
                    def rectangle(self, *a, **kw): pass
                    def ellipse(self, *a, **kw): pass
                    def rounded_rectangle(self, *a, **kw): pass
                    def text(self, xy, text, *a, **kw):
                        drawn_texts.append(str(text))
                    def textbbox(self, xy, text, *a, **kw):
                        return (0, 0, max(20, len(str(text)) * 10), 20)

                fake_image_mod = types.SimpleNamespace(
                    new=lambda mode, size, color=None: _DummyImg(mode, size),
                    alpha_composite=lambda im1, im2: _DummyImg("RGBA", im1.size),
                    ADAPTIVE=1,
                )
                fake_draw_mod = types.SimpleNamespace(Draw=lambda im: _DummyDraw())
                with patch.object(core, "Image", fake_image_mod), patch.object(core, "ImageDraw", fake_draw_mod):
                    for t_key in core.BIRTHDAY_BOARD_THEME_ORDER:
                        snap_t = core.compute_guild_birthday_countdowns(
                            d, guild_a.id, guild_name=guild_a.name, member_filter=guild_a.get_member, now_kst=now_fixed, theme_override=t_key
                        )
                        gif_bytes, gif_name = core.build_birthday_board_banner_gif_bytes(snap_t, num_frames=8)
                        self.assertEqual(gif_name, "birthday_board_banner.gif")
                        self.assertTrue(gif_bytes.startswith(b"GIF89a"))
                    # Also render a multi-day upcoming board (guild_b) to verify days+hours+minutes text on GIF
                    snap_b_gif = core.compute_guild_birthday_countdowns(
                        d, guild_b.id, guild_name=guild_b.name, member_filter=guild_b.get_member, now_kst=now_fixed, theme_override="auto"
                    )
                    core.build_birthday_board_banner_gif_bytes(snap_b_gif, num_frames=4)
                    self.assertEqual(len(saved_gif_calls), 5)
                    self.assertTrue(any("자정까지 9시간 30분" in t for t in drawn_texts), f"Expected Korean today countdown in GIF: {drawn_texts[:20]}")
                    self.assertTrue(any("일 9시간 30분" in t for t in drawn_texts), f"Expected Korean multi-day countdown in GIF: {drawn_texts[-20:]}")
                    self.assertTrue(any("테마:" in t for t in drawn_texts), f"Expected Korean theme tag in GIF: {drawn_texts[:20]}")
                    for kw in saved_gif_calls[:4]:
                        self.assertEqual(kw.get("format"), "GIF")
                        self.assertTrue(kw.get("save_all"))
                        self.assertEqual(kw.get("loop"), 0)
                        self.assertEqual(len(kw.get("append_images", [])), 7)

                # 4) BirthdayBoardView embed includes per-server countdown component fields, live <t:...:R>, and banner attachment
                board_v = dday_cog.BirthdayBoardView(user_1, guild_a, d)
                for rdict in board_v.to_components():
                    self.assertLessEqual(core.estimate_mobile_row_px(rdict), 385.0)
                emb_with_banner = board_v.build_embed(public=True, has_banner=True)
                self.assertEqual(emb_with_banner.image.url, "attachment://birthday_board_banner.gif")
                field_names = [f.name for f in emb_with_banner.fields]
                self.assertTrue(any("실시간 카운트다운" in fn for fn in field_names))
                self.assertTrue(any("애니메이션" in fn for fn in field_names))
                self.assertIn("<t:", emb_with_banner.fields[0].value)
                self.assertIn("다음 테마:", "\n".join(f.value for f in emb_with_banner.fields))

                # 5) ServerBirthdayCountdownView interactive filters, member selector, theme preview, focus-me, and mobile width
                cd_view = dday_cog.ServerBirthdayCountdownView(user_2, guild_a, d)
                self.assertLessEqual(len(cd_view.to_components()), 5)
                for rdict in cd_view.to_components():
                    if rdict["components"][0]["type"] == 2:
                        self.assertLessEqual(core.estimate_mobile_row_px(rdict), 385.0)
                opt_values = [o.value for o in cd_view.member_countdown_select.options]
                self.assertIn("auto", opt_values)
                self.assertIn("5001", opt_values)
                self.assertIn("5002", opt_values)
                self.assertNotIn("6001", opt_values)

                cd_emb = cd_view.build_embed(has_banner=True)
                self.assertIn("알파 서버", cd_emb.title)
                self.assertIn("<t:", cd_emb.description)
                self.assertEqual(cd_emb.image.url, "attachment://birthday_board_banner.gif")

                # Filter & preview theme & focus-me callbacks
                class _Resp:
                    def __init__(self): self._done = False; self.sent = []
                    def is_done(self): return self._done
                    async def defer(self, **kw): self._done = True
                    async def send_message(self, content=None, **kw): self._done = True; self.sent.append((content, kw))
                    async def edit_message(self, **kw): self._done = True

                inter_cd = types.SimpleNamespace(
                    guild=guild_a, user=user_2, response=_Resp(),
                    edit_original_response=AsyncMock(),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                await cd_view.filter_soon_btn.callback(inter_cd)
                self.assertEqual(cd_view.filter_mode, "soon")

                prev_theme = cd_view._compute_summary()["theme_key"]
                await cd_view.preview_theme_btn.callback(inter_cd)
                self.assertNotEqual(cd_view.preview_theme, prev_theme)

                await cd_view.focus_me_btn.callback(inter_cd)
                self.assertEqual(cd_view.focus_user_id, user_2.id)

                # 6) PostedBirthdayBoardView [⏱️ 카운트다운] opens ServerBirthdayCountdownView, [🎨 테마 전환] enforces admin check
                pub_v = dday_cog.PostedBirthdayBoardView()
                inter_open_cd = types.SimpleNamespace(
                    guild=guild_a, user=user_2, response=_Resp(),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                await pub_v.countdown_detail_btn.callback(inter_open_cd)
                inter_open_cd.followup.send.assert_awaited_once()
                self.assertIsInstance(inter_open_cd.followup.send.await_args.kwargs.get("view"), dday_cog.ServerBirthdayCountdownView)

                inter_non_admin_theme = types.SimpleNamespace(
                    guild=guild_a, user=user_2, response=_Resp(),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                await pub_v.cycle_theme_btn.callback(inter_non_admin_theme)
                self.assertEqual(core.get_guild_birthday_theme(core.load_data(), guild_a.id), "aurora")

                inter_admin_theme = types.SimpleNamespace(
                    guild=guild_a, user=user_1, response=_Resp(),
                    edit_original_response=AsyncMock(),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                await pub_v.cycle_theme_btn.callback(inter_admin_theme)
                self.assertEqual(core.get_guild_birthday_theme(core.load_data(), guild_a.id), "sakura")
            finally:
                cleanup()

        asyncio.run(_run())

    def test_playlist_track_position_defaults_to_end_and_validates_requested_slot(self):
        from types import SimpleNamespace

        from cogs import music as music_cog

        view = SimpleNamespace(
            get_current_playlist=lambda: {"platform": "YouTube"},
            message=None,
        )
        modal = music_cog.PlaylistAddTrackModal(view)
        self.assertFalse(modal.position_input.required)
        self.assertEqual(music_cog._playlist_track_insert_index("", 3), 3)
        self.assertEqual(music_cog._playlist_track_insert_index("1", 3), 0)
        self.assertEqual(music_cog._playlist_track_insert_index("2", 3), 1)
        self.assertEqual(music_cog._playlist_track_insert_index("4", 3), 3)
        self.assertIsNone(music_cog._playlist_track_insert_index("0", 3))
        self.assertIsNone(music_cog._playlist_track_insert_index("5", 3))
        self.assertIsNone(music_cog._playlist_track_insert_index("first", 3))

    def test_playlist_add_track_inserts_at_the_selected_position(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch

        from cogs import music as music_cog

        playlist = {
            "id": "test-playlist",
            "tracks": [{"title": "first"}, {"title": "last"}],
        }
        owner = SimpleNamespace(id=42, display_name="tester")
        studio = SimpleNamespace(
            owner=owner,
            current_pl_id="test-playlist",
            get_current_playlist=lambda: playlist,
            message=None,
            data={},
            current_page=0,
            items_per_page=10,
            build_embed=lambda: None,
        )
        modal = music_cog.PlaylistAddTrackModal(studio)
        modal.track_input._value = "middle"
        modal.position_input._value = "2"
        new_track = {
            "title": "middle",
            "artist": "artist",
            "url": "https://example.com/track",
            "platform": "YouTube",
        }
        interaction = SimpleNamespace(
            followup=SimpleNamespace(send=AsyncMock()),
        )

        async def _run():
            with (
                patch.object(music_cog.core, "safe_defer", new=AsyncMock()),
                patch.object(music_cog.core, "safe_edit_response", new=AsyncMock()),
                patch.object(music_cog.core, "is_playlist_url", return_value=(False, None)),
                patch.object(music_cog.core, "resolve_playlist_track", new=AsyncMock(return_value=new_track)),
                patch.object(music_cog.core, "ensure_user_profile", return_value={}),
                patch.object(music_cog.core, "ensure_user_playlists", return_value=[playlist]),
                patch.object(
                    music_cog.core,
                    "async_mutate_data",
                    new=AsyncMock(side_effect=lambda mutator: mutator(studio.data)),
                ),
            ):
                await modal.on_submit(interaction)

        asyncio.run(_run())
        self.assertEqual([track["title"] for track in playlist["tracks"]], ["first", "middle", "last"])
        self.assertIn("#02", interaction.followup.send.await_args.args[0])

    def test_mobile_button_ux_no_truncation_and_no_cramped_emojis(self):
        """Ensure SafeView mobile reflow threshold <=310px, zero cramped no-space emoji button labels, and mobile-safe widths across key feature views."""
        import ast
        import inspect
        import pathlib
        import re
        import types
        import discord
        from cogs import (
            dashboard as dash_mod,
            dday as dday_cog,
            fishing as fish_cog,
            gacha as gacha_cog,
            genshin as gi_cog,
            help as help_cog,
            hsr as hsr_cog,
            life as life_cog,
            logger as log_cog,
            music as music_cog,
            other_life as ol_cog,
            routine as routine_cog,
        )

        # 1) SafeView mobile reflow threshold tightened to <=310px
        sig = inspect.signature(core.SafeView._reflow_mobile_component_rows)
        self.assertLessEqual(float(sig.parameters["max_row_px"].default), 310.0)

        # 2) Zero cramped no-space emoji button labels across all cogs/*.py
        cramped_re = re.compile(
            r"^([\U0001F300-\U0001FAFF\u2600-\u27BF\u23E9-\u23FA][\uFE0F\u20E3\u200D\U0001F300-\U0001FAFF]*)([가-힣A-Za-z0-9/+\-])"
        )
        cogs_dir = pathlib.Path(__file__).resolve().parent.parent / "cogs"
        cramped_hits = []
        for py_path in sorted(cogs_dir.glob("*.py")):
            tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    fn = node.func
                    fname = fn.attr if isinstance(fn, ast.Attribute) else (fn.id if isinstance(fn, ast.Name) else "")
                    if fname in ("Button", "button"):
                        for kw in node.keywords:
                            if kw.arg == "label":
                                for sub in ast.walk(kw.value):
                                    if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and cramped_re.match(sub.value):
                                        cramped_hits.append((py_path.name, node.lineno, sub.value))
        self.assertEqual(cramped_hits, [], f"Found cramped no-space emoji button labels: {cramped_hits[:10]}")

        # 3) Realistic mobile row width check across key feature views (<= 350px real px, <= 5 rows)
        def _real_btn_px(lbl: str, has_emoji: bool = False) -> float:
            px = 28.0 + (20.0 if has_emoji else 0.0)
            for ch in lbl:
                cp = ord(ch)
                if cp >= 0x1F000 or (0x2600 <= cp <= 0x27BF) or (0x2300 <= cp <= 0x23FF):
                    px += 19.0
                elif ch in ("\ufe0f", "\u200d", "\u20e3"):
                    px += 0.0
                elif cp > 127:
                    px += 13.0
                else:
                    px += 7.5
            return px

        def _real_row_px(row_dict: dict) -> float:
            btns = [c for c in row_dict.get("components", []) if c.get("type") == 2]
            if not btns:
                return 0.0
            return sum(_real_btn_px(str(b.get("label") or ""), bool(b.get("emoji"))) for b in btns) + max(0, len(btns) - 1) * 8.0

        async def _run():
            cleanup = self._setup_temp_env()
            try:
                fake_user = types.SimpleNamespace(
                    id=501,
                    display_name="모바일유저",
                    mention="<@501>",
                    guild_permissions=discord.Permissions(administrator=True),
                )
                fake_guild = types.SimpleNamespace(
                    id=200,
                    name="모바일서버",
                    owner_id=501,
                    get_member=lambda uid: fake_user if uid == 501 else None,
                    get_channel=lambda cid: None,
                    me=types.SimpleNamespace(id=1, display_name="Norosi", mention="<@1>"),
                )
                fake_bot = types.SimpleNamespace(
                    user=types.SimpleNamespace(id=1, display_name="Norosi"),
                    owner_id=501,
                    get_cog=lambda n: None,
                    cogs={},
                )
                data = core.load_data()
                views_to_check = [
                    ("BirthdayBoardView", dday_cog.BirthdayBoardView(fake_user, fake_guild, data)),
                    ("PostedBirthdayBoardView", dday_cog.PostedBirthdayBoardView()),
                    ("ServerBirthdayCountdownView", dday_cog.ServerBirthdayCountdownView(fake_user, fake_guild, data)),
                    ("FishingCastView", fish_cog.FishingCastView(fake_user, guild_id=200)),
                    ("FishingBagView", fish_cog.FishingBagView(fake_user, guild_id=200)),
                    ("FishingPokedexView", fish_cog.FishingPokedexView(fake_user, guild_id=200)),
                    ("FishingShopView", fish_cog.FishingShopView(fake_user, guild_id=200)),
                    ("GachaPullAgainView", gacha_cog.GachaPullAgainView(fake_user, guild_id=200)),
                    ("PlaylistStudioView", music_cog.PlaylistStudioView(fake_user, fake_user, data)),
                    ("VoicePlayerControlView", music_cog.VoicePlayerControlView()),
                    ("DailyRoutineHubView", routine_cog.DailyRoutineHubView(bot=fake_bot, user=fake_user, guild_id=200)),
                    ("HelpCategoryView", help_cog.HelpCategoryView()),
                    ("FarmView", life_cog.FarmView(fake_user, guild_id=200)),
                    ("OtherLifeCollectionView", ol_cog.OtherLifeCollectionView(fake_user, guild_id=200)),
                    ("OtherLifeGameView", ol_cog.OtherLifeGameView(fake_user, guild_id=200)),
                    ("GenshinPokedexView", gi_cog.GenshinPokedexView(guild_id=200, user=fake_user)),
                    ("HSRPokedexView", hsr_cog.HSRPokedexView(guild_id=200, user=fake_user)),
                    ("MasterDashboardView:home", dash_mod.MasterDashboardView(bot=fake_bot, user=fake_user, guild=fake_guild, data=data)),
                ]
                for mod in core.GUILD_FEATURE_MODULES:
                    views_to_check.append(
                        (f"GuildFeatureToggleView:{mod['key']}", dash_mod.GuildFeatureToggleView(bot=fake_bot, user=fake_user, guild=fake_guild, data=data, initial_module_key=mod["key"]))
                    )
                for sel_cat in (None, "message"):
                    slh = log_cog.ServerLogHubView(guild=fake_guild, guild_cfg={})
                    slh.selected_category = sel_cat
                    slh.rebuild_components()
                    views_to_check.append((f"ServerLogHubView:{sel_cat}", slh))

                for vname, vobj in views_to_check:
                    rows = vobj.to_components()
                    self.assertLessEqual(len(rows), 5, f"{vname}: exceeds 5 action rows ({len(rows)})")
                    for idx, rdict in enumerate(rows):
                        rpx = _real_row_px(rdict)
                        self.assertLessEqual(
                            rpx,
                            350.0,
                            f"{vname} row {idx} exceeds 350px mobile budget ({rpx:.1f}px): {[c.get('label') for c in rdict.get('components', [])]}",
                        )
            finally:
                cleanup()

        asyncio.run(_run())

    def test_feature_audit_fixes_regression(self):
        """Regression guard for reminder parser/callers, !상태 maintenance check, /봇상태 costume count, /타인의삶 help, and welcome formatting."""
        import community_core
        import cogs.help as help_cog

        # 1. Reminder natural-language time parser (오후/오전, 오늘/내일/모레, negative rejection)
        for valid_expr in ("30분 뒤", "1시간 20분 후", "15:30", "오후 8시", "오후 12시 30분", "오전 12시", "내일 오전 9시", "내일 15:30"):
            dt, label = core.parse_natural_reminder_time(valid_expr)
            self.assertIsNotNone(dt, f"Expected valid reminder time for {valid_expr!r}, got error: {label!r}")
            self.assertTrue(label and "KST" in label, f"Expected KST label for {valid_expr!r}, got {label!r}")

        dt_pm8, _ = core.parse_natural_reminder_time("오후 8시")
        self.assertEqual((dt_pm8.hour, dt_pm8.minute), (20, 0))
        dt_noon, _ = core.parse_natural_reminder_time("오후 12시 30분")
        self.assertEqual((dt_noon.hour, dt_noon.minute), (12, 30))
        dt_mid, _ = core.parse_natural_reminder_time("오전 12시")
        self.assertEqual((dt_mid.hour, dt_mid.minute), (0, 0))

        for invalid_expr in ("", "0분 뒤", "-5분 뒤", "오후 15시", "오전 0시", "24:00", "99:99"):
            dt, err = core.parse_natural_reminder_time(invalid_expr)
            self.assertIsNone(dt, f"Expected invalid reminder time for {invalid_expr!r}, got {dt!r}")
            self.assertTrue(bool(err))

        # 2. Reminder callers in cogs/dday.py must NOT reject truthy formatted labels
        root = pathlib.Path(core.__file__).resolve().parent
        dday_src = (root / "cogs" / "dday.py").read_text(encoding="utf-8")
        self.assertNotIn("if err or not target_dt:", dday_src)
        self.assertGreaterEqual(dday_src.count("target_dt, parsed_msg = core.parse_natural_reminder_time("), 2)

        # 3. bot.py uses core.get_maintenance_mode and module-level _LEGACY_PREFIX_VIEW_MAP
        bot_src = (root / "bot.py").read_text(encoding="utf-8")
        self.assertNotIn("get_maintenance_status", bot_src)
        self.assertNotIn('getattr(core, "_LEGACY_PREFIX_VIEW_MAP"', bot_src)
        self.assertIn("_LEGACY_PREFIX_VIEW_MAP = {", bot_src)

        # 4. cogs/stats.py reads core.PROSEKA_KR_COSTUMES instead of nonexistent PROSEKA_COSTUMES_CACHE
        stats_src = (root / "cogs" / "stats.py").read_text(encoding="utf-8")
        self.assertNotIn("PROSEKA_COSTUMES_CACHE", stats_src)
        self.assertIn("PROSEKA_KR_COSTUMES", stats_src)

        # 5. cogs/help.py uses /타인의삶 (not stale /인생)
        help_names = {e["name"] for e in help_cog.COMMAND_CATALOG}
        for expected_cmd in ("/타인의삶 플레이", "/타인의삶 도감", "/타인의삶 랭킹"):
            self.assertIn(expected_cmd, help_names)
        for stale_cmd in ("/인생 플레이", "/인생 도감", "/인생 랭킹"):
            self.assertNotIn(stale_cmd, help_names)

        # 6. community_core.format_welcome_text performs single-pass substitution without double-replacement
        rendered = community_core.format_welcome_text(
            "환영 {user} ({username}) @ {server} #{count}",
            user_mention="<@1>",
            username="유저{server}{count}",
            server_name="서버{user}",
            member_count=42,
        )
        self.assertEqual(rendered, "환영 <@1> (유저{server}{count}) @ 서버{user} #42")

    def test_logger_forced_voice_state_moderator_attribution_and_race_retry(self):
        """Verify forced voice mute/deafen/stage suppress moderator attribution, gateway correlation, consumed IDs, and isolation."""
        import asyncio
        import datetime
        import time
        import types
        from unittest.mock import AsyncMock, MagicMock
        import discord
        from cogs import logger as logger_cog

        def _make_voice_state(
            channel=None,
            *,
            mute=False,
            deaf=False,
            suppress=False,
            self_mute=False,
            self_deaf=False,
            self_stream=False,
            self_video=False,
        ):
            return types.SimpleNamespace(
                channel=channel,
                mute=mute,
                deaf=deaf,
                suppress=suppress,
                self_mute=self_mute,
                self_deaf=self_deaf,
                self_stream=self_stream,
                self_video=self_video,
            )

        async def _run():
            cleanup = self._setup_temp_env()
            try:
                gid = 4401
                log_ch_id = 9901
                vc1 = types.SimpleNamespace(id=5501, name="일반통화", mention="<#5501>", members=[])
                vc2 = types.SimpleNamespace(id=5502, name="회의실", mention="<#5502>", members=[])

                with core._DATA_LOCK:
                    d = core.load_data()
                    d["server_logs"] = {
                        str(gid): {
                            "enabled": True,
                            "channel_id": log_ch_id,
                            "events": {"voice": True, "mod_admin": True},
                            "sub_events": {
                                "voice": {"voice_move": True, "voice_stream": True, "voice_state": True},
                                "mod_admin": {"voice_mod": True, "nickname": True, "timeout": True},
                            },
                        }
                    }
                    core.save_data(d)

                logger_cog._LOG_WEBHOOK_CACHE.clear()
                logger_cog._LOG_WEBHOOK_LOCKS.clear()
                logger_cog._LOG_WEBHOOK_PERM_NOTICED_CHANNELS.clear()
                logger_cog._LOG_WEBHOOK_AVATAR_BYTES_CACHE.clear()
                logger_cog._LOG_WEBHOOK_HAS_UPLOADED_AVATAR.clear()

                log_wh = types.SimpleNamespace(
                    id=88001,
                    name=logger_cog.SERVER_LOG_WEBHOOK_NAME,
                    token="wh-tok-test",
                    avatar="avhash",
                    user=types.SimpleNamespace(id=999999),
                    send=AsyncMock(return_value=types.SimpleNamespace(id=99001)),
                )
                log_ch_perms = types.SimpleNamespace(manage_webhooks=True)
                log_ch = MagicMock(id=log_ch_id, name="감사로그")
                log_ch.send = AsyncMock()
                log_ch.permissions_for = lambda _m: log_ch_perms
                log_ch.webhooks = AsyncMock(return_value=[log_wh])
                log_ch.create_webhook = AsyncMock(return_value=log_wh)

                audit_rest_entries: list = []

                async def _fake_audit_logs(limit=10, action=None):
                    for e in audit_rest_entries[:limit]:
                        if action is None or getattr(e, "action", None) == action:
                            yield e

                guild_perms = types.SimpleNamespace(view_audit_log=True)
                guild = types.SimpleNamespace(
                    id=gid,
                    name="로그테스트서버",
                    icon=None,
                    me=types.SimpleNamespace(guild_permissions=guild_perms),
                    get_channel=lambda cid: log_ch if cid == log_ch_id else None,
                    get_member=lambda uid: None,
                    audit_logs=_fake_audit_logs,
                )
                bot_mock = types.SimpleNamespace(
                    user=types.SimpleNamespace(
                        id=999999,
                        display_avatar=types.SimpleNamespace(url="https://cdn.discordapp.com/avatars/999999/murosi.png"),
                    ),
                    get_user=lambda uid: None,
                )
                cog = logger_cog.LoggerCog(bot_mock)

                target_user = types.SimpleNamespace(
                    id=3001,
                    name="target_u",
                    display_name="대상유저",
                    mention="<@3001>",
                    bot=False,
                    guild=guild,
                    display_avatar=types.SimpleNamespace(url="https://example.com/t.png"),
                )
                wrong_mod = types.SimpleNamespace(id=1001, name="WrongMod", mention="<@1001>")
                real_mod = types.SimpleNamespace(id=1002, name="RealMod", mention="<@1002>")
                mod_a = types.SimpleNamespace(id=1003, name="ModA", mention="<@1003>")
                mod_b = types.SimpleNamespace(id=1004, name="ModB", mention="<@1004>")

                # 1. Delayed gateway audit entry arrives ~0.05s later while wrong_mod's nick entry is in REST
                now_utc = datetime.datetime.now(datetime.timezone.utc)
                audit_rest_entries[:] = [
                    types.SimpleNamespace(
                        id=70001,
                        action=discord.AuditLogAction.member_update,
                        user=wrong_mod,
                        user_id=wrong_mod.id,
                        target=target_user,
                        created_at=now_utc,
                        after=types.SimpleNamespace(nick="새별명"),
                        reason="닉네임 변경",
                        guild=guild,
                    )
                ]

                async def _emit_delayed_mute():
                    await asyncio.sleep(0.05)
                    delayed_entry = types.SimpleNamespace(
                        id=70002,
                        action=discord.AuditLogAction.member_update,
                        user=real_mod,
                        user_id=real_mod.id,
                        target=target_user,
                        created_at=datetime.datetime.now(datetime.timezone.utc),
                        after=types.SimpleNamespace(mute=True),
                        reason="회의 중 소음",
                        guild=guild,
                    )
                    await cog.on_audit_log_entry_create(delayed_entry)

                emitter_task = asyncio.create_task(_emit_delayed_mute())
                await cog.on_voice_state_update(
                    target_user,
                    _make_voice_state(vc1, mute=False),
                    _make_voice_state(vc1, mute=True),
                )
                await emitter_task

                self.assertEqual(log_wh.send.await_count, 1)
                self.assertEqual(log_ch.send.await_count, 0)
                def _fv_text(kw):
                    def _walk(nodes):
                        out = []
                        for n in nodes or []:
                            if isinstance(n, dict):
                                if n.get("type") == 10:
                                    out.append(str(n.get("content") or ""))
                                out.extend(_walk(n.get("components")))
                        return out
                    if "embed" in kw and kw["embed"] is not None:
                        return f"{kw['embed'].title or ''}\n{kw['embed'].description or ''}"
                    return "\n".join(_walk(kw["view"].to_components()))

                txt_1 = _fv_text(log_wh.send.call_args.kwargs)
                self.assertIn("RealMod", txt_1)
                self.assertIn(str(real_mod.id), txt_1)
                self.assertIn("회의 중 소음", txt_1)
                self.assertNotIn("WrongMod", txt_1)
                log_wh.send.reset_mock()

                # 2. Repeated toggle with REST retaining old Mod A entry -> consumed ID prevents stale attribution
                now_utc2 = datetime.datetime.now(datetime.timezone.utc)
                entry_mod_a_on = types.SimpleNamespace(
                    id=70010,
                    action=discord.AuditLogAction.member_update,
                    user=mod_a,
                    user_id=mod_a.id,
                    target=target_user,
                    created_at=now_utc2,
                    after=types.SimpleNamespace(mute=True),
                    reason="1차 뮤트",
                    guild=guild,
                )
                entry_mod_a_off = types.SimpleNamespace(
                    id=70011,
                    action=discord.AuditLogAction.member_update,
                    user=mod_a,
                    user_id=mod_a.id,
                    target=target_user,
                    created_at=now_utc2,
                    after=types.SimpleNamespace(mute=False),
                    reason="해제",
                    guild=guild,
                )
                entry_mod_b_on = types.SimpleNamespace(
                    id=70012,
                    action=discord.AuditLogAction.member_update,
                    user=mod_b,
                    user_id=mod_b.id,
                    target=target_user,
                    created_at=now_utc2,
                    after=types.SimpleNamespace(mute=True),
                    reason="2차 뮤트",
                    guild=guild,
                )
                audit_rest_entries[:] = [entry_mod_a_on]
                await cog.on_voice_state_update(
                    target_user,
                    _make_voice_state(vc1, mute=False),
                    _make_voice_state(vc1, mute=True),
                )
                self.assertIn("ModA", _fv_text(log_wh.send.call_args.kwargs))
                log_wh.send.reset_mock()

                audit_rest_entries.insert(0, entry_mod_a_off)
                await cog.on_voice_state_update(
                    target_user,
                    _make_voice_state(vc1, mute=True),
                    _make_voice_state(vc1, mute=False),
                )
                log_wh.send.reset_mock()

                # Now Mod B mutes again while entry_mod_a_on is still sitting in audit_rest_entries
                # Add Mod B slightly after via gateway so Mod B is attributed without hitting consumed Mod A
                async def _emit_mod_b():
                    await asyncio.sleep(0.03)
                    await cog.on_audit_log_entry_create(entry_mod_b_on)

                task_b = asyncio.create_task(_emit_mod_b())
                await cog.on_voice_state_update(
                    target_user,
                    _make_voice_state(vc1, mute=False),
                    _make_voice_state(vc1, mute=True),
                )
                await task_b
                emb_b_txt = _fv_text(log_wh.send.call_args.kwargs); emb_b = types.SimpleNamespace(title=emb_b_txt, description=emb_b_txt)
                self.assertIn("ModB", emb_b.description)
                self.assertNotIn("ModA", emb_b.description)
                log_wh.send.reset_mock()

                # 3. Simultaneous move + forced deafen with uncached gateway actor (user=None, user_id=7777)
                audit_rest_entries[:] = []
                uncached_entry = types.SimpleNamespace(
                    id=70020,
                    action=discord.AuditLogAction.member_update,
                    user=None,
                    user_id=7777,
                    target=None,
                    _target_id=target_user.id,
                    created_at=datetime.datetime.now(datetime.timezone.utc),
                    after=types.SimpleNamespace(deaf=True),
                    reason="이동 동시 강제 청취 차단",
                    guild=guild,
                )
                await cog.on_audit_log_entry_create(uncached_entry)
                await cog.on_voice_state_update(
                    target_user,
                    _make_voice_state(vc1, deaf=False),
                    _make_voice_state(vc2, deaf=True),
                )
                self.assertEqual(log_wh.send.await_count, 2)
                titles = [_fv_text(c.kwargs) for c in log_wh.send.call_args_list]
                descs = [_fv_text(c.kwargs) for c in log_wh.send.call_args_list]
                self.assertTrue(any("🔄 음성 채널 이동" in t for t in titles))
                self.assertTrue(any("🔇 음성 채널 서버 강제 음소거 조치" in t for t in titles))
                vmod_desc = next(d for d in descs if "🔇 음성 채널 서버 강제 음소거 조치" in d)
                self.assertIn("<@7777>", vmod_desc)
                self.assertIn("7777", vmod_desc)
                self.assertIn("강제 헤드셋 음소거", vmod_desc)
                log_wh.send.reset_mock()

                # 4. Stage suppress forced by admin vs self-action
                stage_admin = types.SimpleNamespace(id=1005, name="StageAdmin", mention="<@1005>")
                audit_rest_entries[:] = [
                    types.SimpleNamespace(
                        id=70030,
                        action=discord.AuditLogAction.member_update,
                        user=stage_admin,
                        user_id=stage_admin.id,
                        target=target_user,
                        created_at=datetime.datetime.now(datetime.timezone.utc),
                        after=types.SimpleNamespace(suppress=True),
                        reason="발언 종료",
                        guild=guild,
                    )
                ]
                await cog.on_voice_state_update(
                    target_user,
                    _make_voice_state(vc1, suppress=False),
                    _make_voice_state(vc1, suppress=True),
                )
                sup_admin_desc = _fv_text(log_wh.send.call_args.kwargs)
                self.assertIn("조치 관리자:", sup_admin_desc)
                self.assertIn("StageAdmin", sup_admin_desc)
                log_wh.send.reset_mock()

                # Self-action stage move (actor == member.id) must not claim moderator attribution
                audit_rest_entries[:] = [
                    types.SimpleNamespace(
                        id=70031,
                        action=discord.AuditLogAction.member_update,
                        user=target_user,
                        user_id=target_user.id,
                        target=target_user,
                        created_at=datetime.datetime.now(datetime.timezone.utc),
                        after=types.SimpleNamespace(suppress=True),
                        reason=None,
                        guild=guild,
                    )
                ]
                await cog.on_voice_state_update(
                    target_user,
                    _make_voice_state(vc1, suppress=False),
                    _make_voice_state(vc1, suppress=True),
                )
                sup_self_desc = _fv_text(log_wh.send.call_args.kwargs)
                self.assertNotIn("조치 관리자:", sup_self_desc)
                log_wh.send.reset_mock()

                # 5. Missing view_audit_log permission -> fast-return without retry delay and explicit permission message
                guild_perms.view_audit_log = False
                t0 = time.monotonic()
                await cog.on_voice_state_update(
                    target_user,
                    _make_voice_state(vc1, mute=False),
                    _make_voice_state(vc1, mute=True),
                )
                elapsed = time.monotonic() - t0
                self.assertLess(elapsed, 0.25)
                no_perm_desc = _fv_text(log_wh.send.call_args.kwargs)
                self.assertIn("'감사 로그 보기' 권한 필요", no_perm_desc)
                guild_perms.view_audit_log = True
                log_wh.send.reset_mock()

                # 6. member_disconnect audit entry with target=None & uncached actor user_id=8888
                disc_entry = types.SimpleNamespace(
                    id=70040,
                    action=discord.AuditLogAction.member_disconnect,
                    user=None,
                    user_id=8888,
                    target=None,
                    reason=None,
                    extra=types.SimpleNamespace(count=1),
                    after=None,
                    guild=guild,
                )
                await cog.on_audit_log_entry_create(disc_entry)
                self.assertEqual(log_wh.send.await_count, 1)
                disc_desc = _fv_text(log_wh.send.call_args.kwargs)
                self.assertIn("<@8888>", disc_desc)
                self.assertNotIn("시스템 / 오토모드", disc_desc)
                self.assertNotIn("`None`", disc_desc)
                self.assertIn("개별 대상 미기재", disc_desc)
                log_wh.send.reset_mock()

                # 7. on_member_update nickname/timeout isolation + format_audit_log_diff timed_out_until
                mute_only_entry = types.SimpleNamespace(
                    id=70050,
                    action=discord.AuditLogAction.member_update,
                    user=real_mod,
                    user_id=real_mod.id,
                    target=target_user,
                    created_at=datetime.datetime.now(datetime.timezone.utc),
                    after=types.SimpleNamespace(mute=True),
                    reason="음소거",
                    guild=guild,
                )
                audit_rest_entries[:] = [mute_only_entry]
                m_before = types.SimpleNamespace(
                    id=target_user.id,
                    name="target_u",
                    mention="<@3001>",
                    guild=guild,
                    nick="이전별명",
                    roles=[],
                    timed_out_until=None,
                    guild_avatar=None,
                    display_avatar=target_user.display_avatar,
                )
                m_after = types.SimpleNamespace(
                    id=target_user.id,
                    name="target_u",
                    mention="<@3001>",
                    guild=guild,
                    nick="새별명",
                    roles=[],
                    timed_out_until=None,
                    guild_avatar=None,
                    display_avatar=target_user.display_avatar,
                )
                await cog.on_member_update(m_before, m_after)
                nick_desc = _fv_text(log_wh.send.call_args.kwargs)
                self.assertNotIn("RealMod", nick_desc)
                self.assertEqual(log_ch.send.await_count, 0)

                to_dt = datetime.datetime(2026, 12, 20, 12, 0, tzinfo=datetime.timezone.utc)
                diff_before = discord.AuditLogDiff()
                diff_before.timed_out_until = None
                diff_after = discord.AuditLogDiff()
                diff_after.timed_out_until = to_dt
                diff_entry = types.SimpleNamespace(before=diff_before, after=diff_after)
                diff_lines = logger_cog.format_audit_log_diff(diff_entry)
                self.assertTrue(any("타임아웃(활동 제한)" in line and "KST" in line for line in diff_lines))
            finally:
                logger_cog._LOG_WEBHOOK_CACHE.clear()
                logger_cog._LOG_WEBHOOK_LOCKS.clear()
                logger_cog._LOG_WEBHOOK_PERM_NOTICED_CHANNELS.clear()
                logger_cog._LOG_WEBHOOK_AVATAR_BYTES_CACHE.clear()
                logger_cog._LOG_WEBHOOK_HAS_UPLOADED_AVATAR.clear()
                cleanup()

        asyncio.run(_run())

    def test_persistent_view_hot_reload_refresh_and_no_double_ack_40060(self):
        """Verify ViewStore refresh on reload, stale eviction returning True, sync check order, 40060 suppression, and register modal."""
        import asyncio
        import types
        from unittest.mock import AsyncMock, MagicMock, patch
        import discord
        import bot as bot_mod
        import core
        from cogs import dday as dday_cog

        async def _run():
            cleanup = self._setup_temp_env()
            try:
                b = bot_mod.NorosiBot()
                vs = b._connection._view_store

                # Fake stale class copies (simulating pre-reload classes while SAFE_VIEW_REGISTRY holds latest)
                class _StalePosted(core.SafeView):
                    def __init__(self):
                        super().__init__(timeout=None)

                    @discord.ui.button(
                        label="🎂 내 생일 등록",
                        style=discord.ButtonStyle.success,
                        custom_id="norosi:PostedBirthdayBoardView:register_my_bday_btn",
                        row=0,
                    )
                    async def register_my_bday_btn(self, interaction, button):
                        pass

                _StalePosted.__name__ = "PostedBirthdayBoardView"
                stale_global = _StalePosted()
                vs.add_view(stale_global, None)

                class _StaleMsgView(core.SafeView):
                    def __init__(self):
                        super().__init__(timeout=300)

                    @discord.ui.button(
                        label="🔄 새로고침",
                        style=discord.ButtonStyle.secondary,
                        custom_id="norosi:BirthdayBoardView:refresh_btn",
                        row=0,
                    )
                    async def refresh_btn(self, interaction, button):
                        pass

                _StaleMsgView.__name__ = "BirthdayBoardView"
                stale_msg_v = _StaleMsgView()
                msg_id = 777701
                vs.add_view(stale_msg_v, msg_id)

                # Temporarily ensure SAFE_VIEW_REGISTRY points to real latest classes
                prev_pbb = core.SAFE_VIEW_REGISTRY.get("PostedBirthdayBoardView")
                prev_bbv = core.SAFE_VIEW_REGISTRY.get("BirthdayBoardView")
                core.SAFE_VIEW_REGISTRY["PostedBirthdayBoardView"] = dday_cog.PostedBirthdayBoardView
                core.SAFE_VIEW_REGISTRY["BirthdayBoardView"] = dday_cog.BirthdayBoardView
                try:
                    # 1. refresh_views_after_reload purges stale global + msg views and re-registers fresh PostedBirthdayBoardView
                    purged = b.refresh_views_after_reload()
                    self.assertGreaterEqual(purged, 2)
                    self.assertTrue(stale_global.is_finished())
                    self.assertTrue(getattr(stale_global, "_norosi_superseded", False))
                    self.assertTrue(stale_msg_v.is_finished())
                    self.assertNotIn(msg_id, vs._synced_message_views)
                    self.assertNotIn(msg_id, vs._views)

                    reg_key = (2, "norosi:PostedBirthdayBoardView:register_my_bday_btn")
                    fresh_item = vs._views.get(None, {}).get(reg_key)
                    self.assertIsNotNone(fresh_item)
                    self.assertIs(fresh_item.view.__class__, dday_cog.PostedBirthdayBoardView)

                    # 2. Un-purged stale view in _views[None]: returns True on first click (already scheduled) & False next click
                    stale_unpurged = _StalePosted()
                    vs.add_view(stale_unpurged, None)
                    inter_click = types.SimpleNamespace(
                        id=888001,
                        type=discord.InteractionType.component,
                        data={"custom_id": "norosi:PostedBirthdayBoardView:register_my_bday_btn", "component_type": 2},
                        message=types.SimpleNamespace(id=msg_id, embeds=[], components=[]),
                        user=types.SimpleNamespace(id=501, display_name="테스터", mention="<@501>"),
                        guild=types.SimpleNamespace(id=100, name="테스트서버"),
                        guild_id=100,
                        response=MagicMock(is_done=MagicMock(return_value=False)),
                    )
                    self.assertTrue(b.is_component_handled_by_view_store(inter_click))
                    self.assertTrue(stale_unpurged.is_finished())
                    self.assertTrue(getattr(stale_unpurged, "_norosi_superseded", False))
                    self.assertFalse(b.is_component_handled_by_view_store(inter_click))

                    # 3. Live ViewStore view: on_interaction returns before awaiting is_bot_owner_user or fallback
                    b.refresh_views_after_reload()
                    b.is_bot_owner_user = AsyncMock(return_value=False)
                    b.handle_persistent_button_fallback = AsyncMock()
                    inter_live = types.SimpleNamespace(
                        id=888002,
                        type=discord.InteractionType.component,
                        data={"custom_id": "norosi:PostedBirthdayBoardView:register_my_bday_btn", "component_type": 2},
                        message=types.SimpleNamespace(id=msg_id, embeds=[], components=[]),
                        user=types.SimpleNamespace(id=502, display_name="라이브유저", mention="<@502>"),
                        guild=types.SimpleNamespace(id=100, name="테스트서버"),
                        guild_id=100,
                        response=MagicMock(is_done=MagicMock(return_value=False)),
                    )
                    await b.on_interaction(inter_live)
                    b.handle_persistent_button_fallback.assert_not_called()
                    b.is_bot_owner_user.assert_not_called()

                    # Restore real handle_persistent_button_fallback for direct fallback tests
                    del b.handle_persistent_button_fallback

                    # 4a. handle_persistent_button_fallback exits early when interaction.response.is_done() is True
                    inter_done = types.SimpleNamespace(
                        id=888003,
                        type=discord.InteractionType.component,
                        data={"custom_id": "norosi:PostedBirthdayBoardView:register_my_bday_btn", "component_type": 2},
                        message=types.SimpleNamespace(id=msg_id, embeds=[], components=[]),
                        user=types.SimpleNamespace(id=503, display_name="중복유저", mention="<@503>"),
                        guild=types.SimpleNamespace(id=100, name="테스트서버"),
                        guild_id=100,
                        response=MagicMock(is_done=MagicMock(return_value=True), send_modal=AsyncMock()),
                    )
                    await b.handle_persistent_button_fallback(inter_done)
                    inter_done.response.send_modal.assert_not_called()

                    # 4b. handle_persistent_button_fallback suppresses HTTPException 40060 cleanly without recording runtime error
                    err_40060 = discord.HTTPException(
                        MagicMock(status=400, reason="Bad Request"),
                        {"code": 40060, "message": "Interaction has already been acknowledged."},
                    )
                    inter_race = types.SimpleNamespace(
                        id=888004,
                        type=discord.InteractionType.component,
                        data={"custom_id": "norosi:PostedBirthdayBoardView:register_my_bday_btn", "component_type": 2},
                        message=types.SimpleNamespace(id=msg_id, embeds=[], components=[]),
                        user=types.SimpleNamespace(id=504, display_name="경합유저", mention="<@504>"),
                        guild=types.SimpleNamespace(id=100, name="테스트서버"),
                        guild_id=100,
                        channel=None,
                        response=MagicMock(
                            is_done=MagicMock(return_value=False),
                            send_modal=AsyncMock(side_effect=err_40060),
                        ),
                    )
                    with patch.object(core, "record_runtime_error") as rec_err, patch.object(
                        core, "safe_send_response", new=AsyncMock()
                    ) as safe_resp:
                        await b.handle_persistent_button_fallback(inter_race)
                    rec_err.assert_not_called()
                    safe_resp.assert_not_called()

                    # 5. Fresh PostedBirthdayBoardView.register_my_bday_btn opens BirthdayRegisterModal cleanly once
                    fresh_view = vs._views[None][reg_key].view
                    modal_inter = types.SimpleNamespace(
                        guild=types.SimpleNamespace(id=100, name="테스트서버"),
                        guild_id=100,
                        user=types.SimpleNamespace(id=505, display_name="생일유저", mention="<@505>"),
                        message=types.SimpleNamespace(id=msg_id),
                        response=MagicMock(
                            is_done=MagicMock(return_value=False),
                            send_modal=AsyncMock(),
                        ),
                    )
                    await fresh_view.register_my_bday_btn.callback(modal_inter)
                    modal_inter.response.send_modal.assert_awaited_once()
                    sent_modal = modal_inter.response.send_modal.call_args.args[0]
                    self.assertIsInstance(sent_modal, dday_cog.BirthdayRegisterModal)
                finally:
                    if prev_pbb is not None:
                        core.SAFE_VIEW_REGISTRY["PostedBirthdayBoardView"] = prev_pbb
                    if prev_bbv is not None:
                        core.SAFE_VIEW_REGISTRY["BirthdayBoardView"] = prev_bbv
            finally:
                cleanup()

        asyncio.run(_run())

    def test_activity_rank_chat_antispam_voice_leaderboard_and_exclusions(self):
        """Verify chat/voice rank anti-spam, voice tracking, excluded channels/categories, /랭크 command, leaderboard, admin gating, and persistence."""
        import asyncio
        import types
        from unittest.mock import AsyncMock, MagicMock
        import discord
        import core
        import rank_core
        from cogs import stats

        # 1. Pure Anti-Spam filter checks
        spam = rank_core.ChatAntiSpamTracker(cooldown_sec=10.0, duplicate_window_sec=60.0)
        ok, reason, xp = spam.check_and_record(100, 1, "   ", now=100.0)
        self.assertFalse(ok)
        self.assertEqual(reason, "empty")
        ok, reason, xp = spam.check_and_record(100, 1, "!", now=101.0)
        self.assertFalse(ok)
        self.assertEqual(reason, "too_short")
        ok, reason, xp = spam.check_and_record(100, 1, "ㅋㅋㅋㅋㅋㅋㅋㅋ", now=102.0)
        self.assertFalse(ok)
        self.assertEqual(reason, "repeated_char")
        ok, reason, xp = spam.check_and_record(100, 1, "안녕하세요 반갑습니다!", now=105.0)
        self.assertTrue(ok)
        self.assertEqual(reason, "ok")
        self.assertGreaterEqual(xp, rank_core.CHAT_BASE_XP)
        # Within 10s cooldown -> blocked
        ok, reason, _ = spam.check_and_record(100, 1, "두 번째 메시지입니다", now=110.0)
        self.assertFalse(ok)
        self.assertEqual(reason, "cooldown")
        # After 10s cooldown, identical duplicate within 60s -> blocked
        ok, reason, _ = spam.check_and_record(100, 1, "  안녕하세요   반갑습니다! ", now=120.0)
        self.assertFalse(ok)
        self.assertEqual(reason, "duplicate")
        # Distinct message after cooldown -> passes
        ok, reason, xp2 = spam.check_and_record(100, 1, "오늘 음성방 같이 하실 분 계신가요?", now=121.0)
        self.assertTrue(ok)
        self.assertGreaterEqual(xp2, rank_core.CHAT_BASE_XP)
        # Attachment with empty text passes after cooldown, but still obeys cooldown
        ok, reason, _ = spam.check_and_record(100, 1, "", has_attachment=True, now=125.0)
        self.assertFalse(ok)
        self.assertEqual(reason, "cooldown")
        ok, reason, _ = spam.check_and_record(100, 1, "", has_attachment=True, now=135.0)
        self.assertTrue(ok)

        # 2. Pure Voice session tracker + AFK & excluded category/channel checks
        cat_excl = types.SimpleNamespace(id=900, name="잡담제외카테고리", type=discord.ChannelType.category)
        vc_ok1 = types.SimpleNamespace(id=301, name="수다방1", category_id=800, type=discord.ChannelType.voice, members=[])
        vc_ok2 = types.SimpleNamespace(id=302, name="수다방2", category_id=800, type=discord.ChannelType.voice, members=[])
        vc_excl = types.SimpleNamespace(id=303, name="제외음성방", category_id=900, type=discord.ChannelType.voice, members=[])
        vc_afk = types.SimpleNamespace(id=399, name="잠수방", category_id=800, type=discord.ChannelType.voice, members=[])
        txt_ok = types.SimpleNamespace(id=201, name="자유채팅", category_id=800, type=discord.ChannelType.text)
        txt_in_excl_cat = types.SimpleNamespace(id=202, name="봇명령어", category_id=900, type=discord.ChannelType.text)
        thread_in_excl = types.SimpleNamespace(id=203, name="제외스레드", parent_id=202, parent=txt_in_excl_cat, type=discord.ChannelType.public_thread)
        ch_map = {c.id: c for c in (cat_excl, vc_ok1, vc_ok2, vc_excl, vc_afk, txt_ok, txt_in_excl_cat, thread_in_excl)}

        m_alice = types.SimpleNamespace(
            id=1001, name="Alice", display_name="앨리스", bot=False,
            guild_permissions=types.SimpleNamespace(administrator=False, manage_guild=False),
            display_avatar=types.SimpleNamespace(url="https://example.com/a.png"),
        )
        m_bob = types.SimpleNamespace(
            id=1002, name="Bob", display_name="밥", bot=False,
            guild_permissions=types.SimpleNamespace(administrator=False, manage_guild=False),
            display_avatar=types.SimpleNamespace(url="https://example.com/b.png"),
        )
        m_admin = types.SimpleNamespace(
            id=1003, name="Admin", display_name="관리자", bot=False,
            guild_permissions=types.SimpleNamespace(administrator=False, manage_guild=True),
            display_avatar=types.SimpleNamespace(url="https://example.com/c.png"),
        )
        m_bot = types.SimpleNamespace(id=1099, name="BotUser", display_name="봇", bot=True)
        member_map = {m.id: m for m in (m_alice, m_bob, m_admin, m_bot)}
        guild = types.SimpleNamespace(
            id=777,
            name="랭크테스트서버",
            owner_id=9999,
            afk_channel=vc_afk,
            voice_channels=[vc_ok1, vc_ok2, vc_excl, vc_afk],
            stage_channels=[],
            get_channel=lambda cid: ch_map.get(int(cid)),
            get_member=lambda uid: member_map.get(int(uid)),
        )
        for m in (m_alice, m_bob, m_admin, m_bot):
            m.guild = guild
        for ch in ch_map.values():
            ch.guild = guild

        excl_set = {"900"}
        self.assertFalse(rank_core.is_channel_excluded_for_rank(txt_ok, guild=guild, excluded_ids=excl_set))
        self.assertTrue(rank_core.is_channel_excluded_for_rank(txt_in_excl_cat, guild=guild, excluded_ids=excl_set))
        self.assertTrue(rank_core.is_channel_excluded_for_rank(thread_in_excl, guild=guild, excluded_ids=excl_set))
        self.assertTrue(rank_core.is_channel_excluded_for_rank(vc_excl, guild=guild, excluded_ids=excl_set))

        vt = rank_core.VoiceSessionTracker(min_session_sec=5)
        # Bot ignored
        self.assertEqual(vt.handle_voice_state_update(guild, m_bot, None, vc_ok1, excluded_ids=excl_set, now=1000.0), 0)
        # Alice joins vc_ok1, switches to vc_ok2 (continuous), then moves into excluded vc_excl -> settles 180s
        self.assertEqual(vt.handle_voice_state_update(guild, m_alice, None, vc_ok1, excluded_ids=excl_set, now=1000.0), 0)
        self.assertEqual(vt.handle_voice_state_update(guild, m_alice, vc_ok1, vc_ok2, excluded_ids=excl_set, now=1060.0), 0)
        self.assertEqual(vt.get_live_voice_seconds(777, 1001, now=1100.0), 100)
        settled = vt.handle_voice_state_update(guild, m_alice, vc_ok2, vc_excl, excluded_ids=excl_set, now=1180.0)
        self.assertEqual(settled, 180)
        # Moving from excluded vc_excl to AFK settles 0
        self.assertEqual(vt.handle_voice_state_update(guild, m_alice, vc_excl, vc_afk, excluded_ids=excl_set, now=1300.0), 0)
        # Ping-pong < 5s settles 0
        self.assertEqual(vt.handle_voice_state_update(guild, m_bob, None, vc_ok1, excluded_ids=excl_set, now=2000.0), 0)
        self.assertEqual(vt.handle_voice_state_update(guild, m_bob, vc_ok1, None, excluded_ids=excl_set, now=2003.0), 0)

        # 3. End-to-end StatsCog + /랭크 + ActivityRankView + Admin exclusions + Data persistence & deletion
        cleanup = self._setup_temp_env()
        try:
            async def _run():
                cog = stats.StatsCog(types.SimpleNamespace(guilds=[guild]))
                # Pre-exclude category 900 in DB
                d0 = core.load_data()
                rank_core.set_rank_excluded_channel_ids(d0, guild.id, [900])
                core.save_data(d0)

                # Message in excluded category -> ignored by rank
                msg_excl = types.SimpleNamespace(
                    guild=guild, channel=txt_in_excl_cat, author=m_alice, webhook_id=None,
                    content="제외 카테고리 메시지입니다", attachments=[], stickers=[],
                )
                await cog.on_message(msg_excl)
                # Valid chat from Alice + immediate spam (cooldown) + valid chat from Bob
                msg_a1 = types.SimpleNamespace(
                    guild=guild, channel=txt_ok, author=m_alice, webhook_id=None,
                    content="안녕하세요 랭크 테스트 중입니다!", attachments=[], stickers=[],
                )
                msg_a2_spam = types.SimpleNamespace(
                    guild=guild, channel=txt_ok, author=m_alice, webhook_id=None,
                    content="바로 연속 도배 테스트 메시지입니다!", attachments=[], stickers=[],
                )
                msg_b1 = types.SimpleNamespace(
                    guild=guild, channel=txt_ok, author=m_bob, webhook_id=None,
                    content="반가워요 오늘 음성방 들어가요", attachments=[], stickers=[],
                )
                await cog.on_message(msg_a1)
                await cog.on_message(msg_a2_spam)
                await cog.on_message(msg_b1)

                # Add settled voice for Bob (360s = 6m = 60 XP) so Bob leads voice & total
                cog._queue_rank_delta(guild.id, m_bob.id, name="밥", voice_seconds=360)
                await cog._flush_rank_stats(settle_live=False)

                saved = core.load_data()
                users_saved = saved["activity_ranks"][str(guild.id)]["users"]
                self.assertEqual(users_saved[str(m_alice.id)]["chat_count"], 1)  # excluded + cooldown spam filtered!
                self.assertEqual(users_saved[str(m_bob.id)]["chat_count"], 1)
                self.assertEqual(users_saved[str(m_bob.id)]["voice_seconds"], 360)
                self.assertEqual(users_saved[str(m_bob.id)]["voice_xp"], 60)

                # /랭크 command for Alice (non-admin): no admin exclusion button visible!
                fake_client = types.SimpleNamespace(cogs={"StatsCog": cog})
                inter_a = types.SimpleNamespace(
                    guild=guild,
                    guild_id=guild.id,
                    user=m_alice,
                    client=fake_client,
                    response=MagicMock(is_done=MagicMock(return_value=False), defer=AsyncMock(), send_message=AsyncMock()),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                await cog.activity_rank_cmd.callback(cog, inter_a, 멤버=None, 보기=None)
                self.assertTrue(inter_a.followup.send.called)
                import json as _json
                sent_view = inter_a.followup.send.call_args.kwargs["view"]
                self.assertIsInstance(sent_view, stats.ActivityRankView)
                self.assertTrue(sent_view.has_components_v2())
                sent_comps = sent_view.to_components()
                sent_txt = core.extract_message_text(types.SimpleNamespace(embeds=[], components=sent_comps))
                self.assertIn("앨리스", sent_txt)
                sent_files = inter_a.followup.send.call_args.kwargs.get("files") or []
                if sent_files:
                    self.assertIn("attachment://rank_card.png", _json.dumps(sent_comps, ensure_ascii=False))
                    self.assertIn("Lv.", sent_txt)
                    fallback_emb = sent_view.build_embed(has_card_image=False)
                    self.assertIn("1회", str(fallback_emb.fields[0].value))
                else:
                    self.assertIn("1회", sent_txt)

                # 일반 유저 뷰에서는 profile / leaderboard 모드 모두 제외채널 설정 버튼이 숨겨짐
                alice_cids = {getattr(c, "custom_id", None) for c in sent_view.children}
                self.assertNotIn("norosi:ActivityRankView:mode_settings", alice_cids)
                alice_lb_view = stats.ActivityRankView(guild=guild, data=saved, target_user=m_alice, mode="total", user=m_alice)
                alice_lb_cids = {getattr(c, "custom_id", None) for c in alice_lb_view.children}
                self.assertNotIn("norosi:ActivityRankView:mode_settings", alice_lb_cids)
                # 일반 유저가 settings 모드로 뷰를 생성해도 안전하게 profile 모드로 폴백
                alice_forced_cfg = stats.ActivityRankView(guild=guild, data=saved, target_user=m_alice, mode="settings", user=m_alice)
                self.assertEqual(alice_forced_cfg.mode, "profile")
                self.assertNotIn("norosi:ActivityRankView:excluded_channels_select", {getattr(c, "custom_id", None) for c in alice_forced_cfg.children})

                # 티어 색상 매핑 & PNG 랭크 카드 첨부 동작 검증 (모의 PNG 버퍼로 attachment://rank_card.png 연동 확인)
                self.assertEqual(rank_core.get_rank_tier_color(1), (74, 222, 128))
                self.assertEqual(rank_core.get_rank_tier_color(60), (244, 114, 182))
                import io as _io
                orig_card_builder = rank_core.build_activity_rank_card_bytes
                async def _fake_card_builder(*args, **kwargs):
                    return {}, _io.BytesIO(b"\x89PNG\r\n\x1a\nFAKE")
                try:
                    rank_core.build_activity_rank_card_bytes = _fake_card_builder
                    card_emb, card_files = await sent_view.build_embed_and_files()
                    self.assertEqual(len(card_files), 1)
                    self.assertEqual(card_files[0].filename, "rank_card.png")
                    self.assertEqual(getattr(card_emb.image, "url", None), "attachment://rank_card.png")
                    # 새로고침/탭 전환 시(cache_bust=True) 고유 파일명으로 캐시 무효화
                    cb_emb, cb_files = await sent_view.build_embed_and_files(cache_bust=True)
                    self.assertEqual(len(cb_files), 1)
                    self.assertTrue(cb_files[0].filename.startswith(f"rank_card_{m_alice.id}_"))
                    self.assertTrue(cb_files[0].filename.endswith(".png"))
                    self.assertEqual(getattr(cb_emb.image, "url", None), f"attachment://{cb_files[0].filename}")
                    # 리더보드 탭 전환 시 첨부파일이 비워짐 (attachments=[])
                    lb_view_card = stats.ActivityRankView(guild=guild, data=saved, target_user=m_alice, mode="total", user=m_alice)
                    _, lb_files = await lb_view_card.build_embed_and_files()
                    self.assertEqual(lb_files, [])
                finally:
                    rank_core.build_activity_rank_card_bytes = orig_card_builder

                # Switch to voice leaderboard -> Bob is #1
                lb_emb, _, _ = stats.build_rank_leaderboard_embed(guild, saved, board_type="voice", viewer_id=m_bob.id)
                self.assertIn("음성 활동 랭크 순위", lb_emb.title or "")
                self.assertIn("밥", lb_emb.description or "")
                self.assertIn("6분", lb_emb.description or "")
                # 타인 프로필 조회 후 순위표 전환 시 '내 현재 순위' 대신 대상 이름 표시
                other_lb_view = stats.ActivityRankView(guild=guild, data=saved, target_user=m_bob, mode="voice", user=m_alice)
                other_lb_emb = other_lb_view.build_embed()
                self.assertTrue(any("밥 님의 현재 순위" in (f.name or "") for f in other_lb_emb.fields))

                # 서버 관리자 뷰에서는 제외채널 버튼과 settings 드롭다운이 정상 노출됨
                admin_view = stats.ActivityRankView(guild=guild, data=saved, target_user=m_admin, mode="profile", user=m_admin)
                self.assertIn("norosi:ActivityRankView:mode_settings", {getattr(c, "custom_id", None) for c in admin_view.children})
                admin_cfg_view = stats.ActivityRankView(guild=guild, data=saved, target_user=m_admin, mode="settings", user=m_admin)
                self.assertEqual(admin_cfg_view.mode, "settings")
                self.assertIn("norosi:ActivityRankView:excluded_channels_select", {getattr(c, "custom_id", None) for c in admin_cfg_view.children})

                # Non-admin blocked from admin settings mode & exclusion update (even on admin-opened view)
                inter_non_admin = types.SimpleNamespace(
                    guild=guild,
                    guild_id=guild.id,
                    user=m_alice,
                    client=fake_client,
                    data={"custom_id": "norosi:ActivityRankView:mode_settings"},
                    response=MagicMock(is_done=MagicMock(return_value=False), send_message=AsyncMock(), defer=AsyncMock()),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                allowed = await admin_view.interaction_check(inter_non_admin)
                self.assertFalse(allowed)

                # Admin can open settings and update excluded channels/categories & clear them
                inter_admin = types.SimpleNamespace(
                    guild=guild,
                    guild_id=guild.id,
                    user=m_admin,
                    client=fake_client,
                    data={"custom_id": "norosi:ActivityRankView:excluded_channels_select"},
                    response=MagicMock(is_done=MagicMock(return_value=False), defer=AsyncMock(), send_message=AsyncMock(), edit_message=AsyncMock()),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                    edit_original_response=AsyncMock(),
                )
                self.assertTrue(await admin_cfg_view.interaction_check(inter_admin))
                await admin_cfg_view._handle_excluded_channels_update(inter_admin, [txt_ok, cat_excl])
                after_upd = core.load_data()
                self.assertEqual(rank_core.get_rank_excluded_channel_ids(after_upd, guild.id), {"201", "900"})
                await admin_cfg_view._handle_excluded_channels_update(inter_admin, [])
                after_clr = core.load_data()
                self.assertEqual(rank_core.get_rank_excluded_channel_ids(after_clr, guild.id), set())

                # Zero-arg SafeView reconstruction succeeds cleanly (restoring target & mode & hiding admin controls for non-admin)
                inter_restore = types.SimpleNamespace(
                    guild=guild,
                    guild_id=guild.id,
                    user=m_alice,
                    client=fake_client,
                    message=types.SimpleNamespace(
                        embeds=[],
                        components=sent_comps,
                        flags=types.SimpleNamespace(components_v2=True),
                    ),
                )
                rebuilt = core.reconstruct_safe_view(stats.ActivityRankView, inter_restore)
                self.assertIsNotNone(rebuilt)
                self.assertEqual(rebuilt.mode, "profile")
                self.assertEqual(rebuilt.target_user.id, m_alice.id)
                self.assertNotIn("norosi:ActivityRankView:mode_settings", {getattr(c, "custom_id", None) for c in rebuilt.children})
                self.assertTrue(rebuilt.to_components())

                # user=None으로 초기화된 뷰도 비관리자 복원 시 관리자 컨트롤을 즉시 숨김
                bare_rank_view = stats.ActivityRankView()
                bare_rank_view._restore_from_message(inter_restore)
                self.assertNotIn("norosi:ActivityRankView:mode_settings", {getattr(c, "custom_id", None) for c in bare_rank_view.children})

                bare_stats_view = stats.ServerStatsDashboardView()
                bare_stats_view._restore_from_message(inter_restore)
                bare_stats_cids = {getattr(c, "custom_id", None) for c in bare_stats_view.children}
                self.assertNotIn("norosi:ServerStatsDashboardView:excluded_channels_select", bare_stats_cids)
                self.assertNotIn("norosi:ServerStatsDashboardView:clear_excluded_btn", bare_stats_cids)

                # Normalization + Cloud merge + /데이터삭제 + /서버데이터삭제
                norm_d = core.normalize_data({"activity_ranks": {"777": {"excluded_channels": ["900", "bad"], "users": {"1001": {"chat_count": 3, "chat_xp": 50, "voice_seconds": 120}}}}})
                self.assertEqual(norm_d["activity_ranks"]["777"]["excluded_channels"], ["900"])
                self.assertEqual(norm_d["activity_ranks"]["777"]["users"]["1001"]["voice_xp"], 20)

                merged = core._merge_local_and_remote(
                    {"activity_ranks": {"777": {"excluded_channels": ["900"], "users": {"1001": {"name": "앨리스", "chat_count": 5, "chat_xp": 90, "voice_seconds": 240}}}}},
                    {"activity_ranks": {"777": {"excluded_channels": [], "users": {"1001": {"name": "앨리스", "chat_count": 2, "chat_xp": 30, "voice_seconds": 60}}}}},
                )
                self.assertEqual(merged["activity_ranks"]["777"]["excluded_channels"], ["900"])
                self.assertEqual(merged["activity_ranks"]["777"]["users"]["1001"]["chat_count"], 5)
                self.assertEqual(merged["activity_ranks"]["777"]["users"]["1001"]["voice_seconds"], 240)

                core.delete_all_user_data(m_alice.id)
                d_after_u = core.load_data()
                self.assertNotIn(str(m_alice.id), d_after_u["activity_ranks"][str(guild.id)]["users"])
                self.assertIn(str(m_bob.id), d_after_u["activity_ranks"][str(guild.id)]["users"])

                core.delete_all_guild_data(guild.id)
                d_after_g = core.load_data()
                self.assertNotIn(str(guild.id), d_after_g.get("activity_ranks", {}))

            asyncio.run(_run())
        finally:
            cleanup()

    def test_bulk_role_assign_remove_and_auto_role_settings(self):
        """Verify bulk role assign/remove all, AutoRoleConfigView, on_member_join sync, hierarchy safety, and /설정 exposure."""
        import asyncio
        import types
        from unittest.mock import AsyncMock, MagicMock
        import discord
        import community_core
        import core
        from cogs import community as community_cog
        from cogs import dashboard as dashboard_cog
        from cogs import roles as roles_cog

        cleanup = self._setup_temp_env()
        try:
            async def _run():
                class _FakeRole:
                    def __init__(self, rid: int, name: str, position: int, *, default: bool = False, managed: bool = False, admin: bool = False):
                        self.id = rid
                        self.name = name
                        self.position = position
                        self._default = default
                        self.managed = managed
                        self.mention = f"<@&{rid}>"
                        self.permissions = types.SimpleNamespace(administrator=admin)

                    def is_default(self):
                        return self._default

                    def __lt__(self, other):
                        return self.position < other.position

                    def __ge__(self, other):
                        return self.position >= other.position

                    def __eq__(self, other):
                        return isinstance(other, _FakeRole) and self.id == other.id

                    def __hash__(self):
                        return hash(self.id)

                role_everyone = _FakeRole(1, "@everyone", 0, default=True)
                role_member = _FakeRole(101, "멤버", 5)
                role_event = _FakeRole(102, "이벤트", 6)
                role_high = _FakeRole(103, "상위관리", 50, admin=True)
                role_bot_top = _FakeRole(104, "봇역할", 20)
                role_admin_top = _FakeRole(105, "관리자역할", 30, admin=True)

                class _FakeMember(discord.Member):
                    def __init__(self, uid: int, name: str, member_roles: list, *, bot: bool = False, top_role=None, perms=None, guild=None):
                        self._id = uid
                        self._name = name
                        self._display_name = name
                        self._mention = f"<@{uid}>"
                        self._bot = bot
                        self._fake_roles = list(member_roles)
                        self._top_role = top_role or (member_roles[-1] if member_roles else role_everyone)
                        self._guild_permissions = perms or types.SimpleNamespace(administrator=False, manage_roles=False, manage_guild=False)
                        self.guild = guild
                        self.add_calls = []
                        self.remove_calls = []

                    @property
                    def id(self):
                        return self._id

                    @property
                    def name(self):
                        return self._name

                    @property
                    def display_name(self):
                        return self._display_name

                    @property
                    def mention(self):
                        return self._mention

                    @property
                    def bot(self):
                        return self._bot

                    @property
                    def roles(self):
                        return self._fake_roles

                    @property
                    def top_role(self):
                        return self._top_role

                    @property
                    def guild_permissions(self):
                        return self._guild_permissions

                    def __str__(self):
                        return self._name

                    def __eq__(self, other):
                        return isinstance(other, _FakeMember) and self._id == other._id

                    def __hash__(self):
                        return hash(self._id)

                    async def add_roles(self, *r_objs, reason=None):
                        self.add_calls.append(([r.id for r in r_objs], reason))
                        for r in r_objs:
                            if r not in self._fake_roles:
                                self._fake_roles.append(r)

                    async def remove_roles(self, *r_objs, reason=None):
                        self.remove_calls.append(([r.id for r in r_objs], reason))
                        for r in r_objs:
                            if r in self._fake_roles:
                                self._fake_roles.remove(r)

                role_map = {r.id: r for r in (role_everyone, role_member, role_event, role_high, role_bot_top, role_admin_top)}
                guild = types.SimpleNamespace(
                    id=99001,
                    name="역할테스트서버",
                    owner=None,
                    me=None,
                    members=[],
                    chunked=True,
                    get_role=lambda rid: role_map.get(int(rid)),
                    get_channel=lambda cid: None,
                )

                bot_me = _FakeMember(
                    999, "norosi", [role_everyone, role_bot_top], bot=True, top_role=role_bot_top,
                    perms=types.SimpleNamespace(administrator=False, manage_roles=True, manage_guild=True), guild=guild,
                )
                admin_user = _FakeMember(
                    10, "서버관리자", [role_everyone, role_admin_top], bot=False, top_role=role_admin_top,
                    perms=types.SimpleNamespace(administrator=True, manage_roles=True, manage_guild=True), guild=guild,
                )
                mod_low = _FakeMember(
                    11, "하위역할관리자", [role_everyone, role_member], bot=False, top_role=role_member,
                    perms=types.SimpleNamespace(administrator=False, manage_roles=True, manage_guild=False), guild=guild,
                )
                m1 = _FakeMember(1001, "유저1", [role_everyone], bot=False, guild=guild)
                m2 = _FakeMember(1002, "유저2", [role_everyone, role_member], bot=False, guild=guild)
                m3_bot = _FakeMember(1003, "서브봇", [role_everyone], bot=True, guild=guild)

                guild.me = bot_me
                guild.owner = admin_user
                guild.members = [admin_user, m1, m2, m3_bot, bot_me]

                # 1) Pure filter_bulk_role_targets: add/remove across humans, all, bots
                t_add_h, skip_a_h, skip_s_h = roles_cog.filter_bulk_role_targets(guild.members, role_member, "add", "humans")
                self.assertEqual([m.id for m in t_add_h], [10, 1001])
                self.assertEqual(skip_a_h, 1)  # m2 already has role_member
                self.assertEqual(skip_s_h, 2)  # m3_bot + bot_me skipped

                t_add_all, skip_a_all, skip_s_all = roles_cog.filter_bulk_role_targets(guild.members, role_member, "add", "all")
                self.assertEqual([m.id for m in t_add_all], [10, 1001, 1003, 999])
                self.assertEqual(skip_a_all, 1)
                self.assertEqual(skip_s_all, 0)

                t_add_bots, skip_a_b, skip_s_b = roles_cog.filter_bulk_role_targets(guild.members, role_member, "add", "bots")
                self.assertEqual([m.id for m in t_add_bots], [1003, 999])
                self.assertEqual(skip_s_b, 3)

                t_rem_h, skip_r_h, _ = roles_cog.filter_bulk_role_targets(guild.members, role_member, "remove", "humans")
                self.assertEqual([m.id for m in t_rem_h], [1002])
                self.assertEqual(skip_r_h, 2)  # admin_user + m1 don't have it

                # 2) Hierarchy enforcement: mod_low cannot bulk-manage role_high or role_event (>= top_role)
                ok_h, _ = await roles_cog._validate_bulk_role_permission(guild, mod_low, bot_me, role_high)
                self.assertFalse(ok_h)
                ok_bot_h, _ = await roles_cog._validate_bulk_role_permission(guild, admin_user, bot_me, role_high)
                self.assertFalse(ok_bot_h)  # higher than bot top_role
                ok_valid, _ = await roles_cog._validate_bulk_role_permission(guild, admin_user, bot_me, role_member)
                self.assertTrue(ok_valid)

                # 3) Execute bulk role ADD (humans only) & REMOVE (humans only)
                fake_client = types.SimpleNamespace(user=bot_me, is_bot_owner_user=AsyncMock(return_value=False))
                inter = types.SimpleNamespace(
                    guild=guild,
                    guild_id=guild.id,
                    user=admin_user,
                    client=fake_client,
                    response=MagicMock(is_done=MagicMock(return_value=True), send_message=AsyncMock(), defer=AsyncMock(), edit_message=AsyncMock()),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                    edit_original_response=AsyncMock(),
                )
                res_add = await roles_cog._execute_bulk_role_job(
                    inter, guild=guild, actor=admin_user, roles_list=[role_member], action="add", target_scope="humans", delay_sec=0.0, edit_original=True
                )
                self.assertTrue(res_add["ok"])
                self.assertEqual(res_add["success"], 2)  # admin_user + m1
                self.assertEqual(res_add["skipped"], 1)  # m2
                self.assertIn(role_member, m1.roles)
                self.assertNotIn(role_member, m3_bot.roles)
                self.assertNotIn(guild.id, roles_cog._ACTIVE_BULK_ROLE_JOBS)

                res_rem = await roles_cog._execute_bulk_role_job(
                    inter, guild=guild, actor=admin_user, roles_list=[role_member], action="remove", target_scope="humans", delay_sec=0.0, edit_original=True
                )
                self.assertTrue(res_rem["ok"])
                self.assertEqual(res_rem["success"], 3)  # admin_user, m1, m2 all removed
                self.assertNotIn(role_member, m1.roles)
                self.assertNotIn(role_member, m2.roles)

                # 4) Auto-role config persistence + on_member_join delivery (even with welcome_enabled=False)
                with core._DATA_LOCK:
                    d = core.load_data()
                    cfg = community_core.get_welcome_config(d, guild.id)
                    self.assertTrue(cfg["auto_role_enabled"])
                    self.assertFalse(cfg["auto_role_include_bots"])
                    community_core.update_welcome_auto_roles(cfg, [role_member.id, role_event.id])
                    cfg["welcome_enabled"] = False
                    community_core.save_welcome_config(d, guild.id, cfg)
                    core.save_data(d)

                comm = community_cog.CommunityCog(fake_client)
                new_human = _FakeMember(2001, "신규유저", [role_everyone], bot=False, guild=guild)
                new_bot = _FakeMember(2002, "신규봇", [role_everyone], bot=True, guild=guild)
                await comm.on_member_join(new_human)
                await comm.on_member_join(new_bot)
                self.assertIn(role_member, new_human.roles)
                self.assertIn(role_event, new_human.roles)
                self.assertNotIn(role_member, new_bot.roles)

                # Disable auto_role_enabled -> human join receives nothing
                with core._DATA_LOCK:
                    d = core.load_data()
                    cfg = community_core.get_welcome_config(d, guild.id)
                    cfg["auto_role_enabled"] = False
                    community_core.save_welcome_config(d, guild.id, cfg)
                    core.save_data(d)
                new_human_off = _FakeMember(2003, "비활성유저", [role_everyone], bot=False, guild=guild)
                await comm.on_member_join(new_human_off)
                self.assertNotIn(role_member, new_human_off.roles)

                # Re-enable with auto_role_include_bots=True -> bot join also receives auto-roles
                with core._DATA_LOCK:
                    d = core.load_data()
                    cfg = community_core.get_welcome_config(d, guild.id)
                    cfg["auto_role_enabled"] = True
                    cfg["auto_role_include_bots"] = True
                    community_core.save_welcome_config(d, guild.id, cfg)
                    core.save_data(d)
                new_bot_on = _FakeMember(2004, "허용봇", [role_everyone], bot=True, guild=guild)
                await comm.on_member_join(new_bot_on)
                self.assertIn(role_member, new_bot_on.roles)

                # 5) Zero-arg SafeView instantiation & embed generation for all new role views
                for cls in (
                    roles_cog.AutoRoleConfigView,
                    roles_cog.BulkRoleManageView,
                    roles_cog.BulkRoleConfirmView,
                    roles_cog.BulkRoleProgressView,
                    roles_cog.ReactionRoleStudioView,
                ):
                    inst = cls()
                    self.assertTrue(inst.to_components())

                ar_view = roles_cog.AutoRoleConfigView(admin_user.id, guild, community_core.get_welcome_config(core.load_data(), guild.id))
                self.assertIn("신규 멤버 자동 역할 지급 설정", ar_view.build_embed().title)
                bm_view = roles_cog.BulkRoleManageView(guild=guild, author=admin_user, selected_role_id=role_member.id)
                self.assertIn("역할 전체 지급 / 전체 제거", bm_view.build_embed().title)

                # 6) /설정 dashboard exposes Auto-Role & Role Management hub directly on ⚙️ 고급 1p
                dash = dashboard_cog.MasterDashboardView(bot=fake_client, user=admin_user, guild=guild, data=core.load_data())
                adv1_labels = [it["label"] for it in dash._pages_cache["advanced"][0]["items"]]
                self.assertIn("자동 역할 지급", adv1_labels)
                self.assertIn("역할 관리·전체지급", adv1_labels)
                self.assertEqual(len(adv1_labels), 6)
                self.assertEqual(dashboard_cog.SUB_MODE_PARENT_MAP.get("admin_roles"), ("advanced", 0))
                self.assertEqual(core.CALLBACK_TO_FEATURE_KEY.get("_act_admin_auto_role"), "feat_admin_roles")
                self.assertEqual(core.CALLBACK_TO_FEATURE_KEY.get("_sub_role_bulk_manage"), "feat_admin_roles")

            asyncio.run(_run())
        finally:
            cleanup()

    def test_ticket_button_label_config_modal_and_panel_safety(self):
        import types
        from unittest.mock import AsyncMock, MagicMock
        import discord
        import ticket_core
        from cogs import dashboard as dashboard_cog
        from cogs import tickets as tickets_cog

        cleanup = self._setup_temp_env()
        try:
            # 1) Default & sanitization rules
            self.assertTrue(ticket_core.DEFAULT_TICKET_BUTTON_LABEL)
            self.assertEqual(ticket_core.sanitize_ticket_button_label(""), ticket_core.DEFAULT_TICKET_BUTTON_LABEL)
            self.assertEqual(ticket_core.sanitize_ticket_button_label("   "), ticket_core.DEFAULT_TICKET_BUTTON_LABEL)
            self.assertEqual(ticket_core.sanitize_ticket_button_label("  문의   열기\n버튼  "), "문의 열기 버튼")
            self.assertEqual(len(ticket_core.sanitize_ticket_button_label("가" * 120)), 80)

            cfg = ticket_core.update_ticket_config(
                100,
                button_label="커스텀 1:1 문의",
                panel_channel_id=555,
                panel_message_id=777,
            )
            self.assertEqual(cfg["button_label"], "커스텀 1:1 문의")
            self.assertEqual(cfg["panel_message_id"], 777)
            self.assertTrue(cfg.get("updated_at"))

            # 2) TicketPanelView keeps custom label and stable custom_id
            panel_v = tickets_cog.TicketPanelView(button_label="커스텀 1:1 문의")
            self.assertEqual(panel_v.btn_open_ticket.label, "커스텀 1:1 문의")
            self.assertEqual(panel_v.btn_open_ticket.custom_id, "norosi:TicketPanelView:open_ticket")

            # 3) TicketConfigRoleView Row 4 fits mobile width (<= 350px)
            def _btn_w(lbl: str) -> float:
                w = 24.0
                for ch in lbl:
                    if ord(ch) > 0x2000:
                        w += 14.0
                    elif ch == " ":
                        w += 4.0
                    else:
                        w += 8.0
                return w

            role_v = tickets_cog.TicketConfigRoleView(guild_id=100)
            row4 = [c for c in role_v.children if getattr(c, "row", None) == 4]
            self.assertEqual(len(row4), 4)
            row4_width = sum(_btn_w(c.label or "") for c in row4) + 8.0 * (len(row4) - 1)
            self.assertLessEqual(row4_width, 350.0, f"Row 4 too wide: {row4_width}")

            async def _run():
                # 4) TicketButtonLabelModal saves config and live-edits posted panel message
                edited_panel = AsyncMock()
                panel_msg = types.SimpleNamespace(id=777, edit=edited_panel)
                panel_ch = types.SimpleNamespace(id=555, fetch_message=AsyncMock(return_value=panel_msg))
                guild = types.SimpleNamespace(id=100, name="테스트서버", get_channel=lambda cid: panel_ch if cid == 555 else None)
                cfg_msg = types.SimpleNamespace(edit=AsyncMock())
                role_v.message = cfg_msg

                modal = tickets_cog.TicketButtonLabelModal(guild_id=100, current_label="커스텀 1:1 문의", config_view=role_v)
                modal.button_label._value = "  실시간   변경 문의  "

                inter = types.SimpleNamespace(
                    guild=guild,
                    guild_id=100,
                    user=types.SimpleNamespace(id=101, display_name="관리자", guild_permissions=discord.Permissions(administrator=True)),
                    response=types.SimpleNamespace(is_done=lambda: False, defer=AsyncMock(), send_message=AsyncMock()),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                await modal.on_submit(inter)
                self.assertEqual(ticket_core.get_ticket_config(100)["button_label"], "실시간 변경 문의")
                edited_panel.assert_awaited_once()
                sent_view = edited_panel.call_args.kwargs["view"]
                self.assertEqual(sent_view.btn_open_ticket.label, "실시간 변경 문의")
                self.assertEqual(sent_view.btn_open_ticket.custom_id, "norosi:TicketPanelView:open_ticket")

                # 5) ticket_panel_cmd handles Forbidden without persisting panel_message_id
                ticket_core.update_ticket_config(100, panel_message_id=None)
                cog = tickets_cog.TicketGroupCog(types.SimpleNamespace())
                resp = types.SimpleNamespace(status=403, reason="Forbidden")
                forbid_ch = types.SimpleNamespace(
                    id=556,
                    send=AsyncMock(side_effect=discord.Forbidden(resp, "missing perms")),
                )
                admin_user = types.SimpleNamespace(
                    id=101,
                    display_name="관리자",
                    guild_permissions=discord.Permissions(administrator=True),
                )
                inter_panel = types.SimpleNamespace(
                    guild=guild,
                    guild_id=100,
                    channel=forbid_ch,
                    user=admin_user,
                    response=types.SimpleNamespace(is_done=lambda: False, defer=AsyncMock(), send_message=AsyncMock()),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                await cog.ticket_panel_cmd.callback(cog, inter_panel, 채널=forbid_ch)
                self.assertIsNone(ticket_core.get_ticket_config(100)["panel_message_id"])
                self.assertIn("권한", inter_panel.followup.send.call_args.args[0])

                # 6) MasterDashboardView._sub_ticket_create_panel passes interaction.channel (TextChannel)
                fake_t_cog = types.SimpleNamespace(ticket_panel_cmd=types.SimpleNamespace(callback=AsyncMock()))
                dash = dashboard_cog.MasterDashboardView(
                    bot=types.SimpleNamespace(user=types.SimpleNamespace(id=999), cogs={"Tickets": fake_t_cog}),
                    user=admin_user,
                    guild=guild,
                    data=core.load_data(),
                )
                dash.check_admin_permission = AsyncMock(return_value=True)
                mock_text_ch = MagicMock(spec=discord.TextChannel)
                inter_dash = types.SimpleNamespace(
                    guild=guild,
                    guild_id=100,
                    channel=mock_text_ch,
                    user=admin_user,
                    response=types.SimpleNamespace(is_done=lambda: False, defer=AsyncMock(), send_message=AsyncMock()),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                await dash._sub_ticket_create_panel(inter_dash)
                fake_t_cog.ticket_panel_cmd.callback.assert_awaited_once()
                self.assertIs(fake_t_cog.ticket_panel_cmd.callback.call_args.kwargs["채널"], mock_text_ch)

            asyncio.run(_run())
        finally:
            cleanup()

    def test_rank_leaderboard_readability_max_level_and_buffer_purge(self):
        import types
        import rank_core
        from cogs import stats as stats_cog

        cleanup = self._setup_temp_env()
        try:
            guild = types.SimpleNamespace(id=100, name="가독성서버", get_member=lambda _uid: None)
            users_data = {
                "1": {"name": "alice_*[test]", "chat_count": 500, "chat_xp": 5000, "voice_seconds": 3600},
                "2": {"name": "밥", "chat_count": 300, "chat_xp": 3000, "voice_seconds": 360},
                "3": {"name": "찰리", "chat_count": 200, "chat_xp": 2000, "voice_seconds": 180},
                "4": {"name": "데이브", "chat_count": 100, "chat_xp": 1000, "voice_seconds": 60},
                "5": {"name": "이브", "chat_count": 50, "chat_xp": 500, "voice_seconds": 30},
            }
            data = {"activity_ranks": {"100": {"users": users_data}}}

            for b_type in ("total", "chat", "voice"):
                emb, pg, total_pg = stats_cog.build_rank_leaderboard_embed(
                    guild,
                    data,
                    board_type=b_type,
                    page=0,
                    viewer_id=2,
                    viewer_is_self=False,
                    viewer_name="밥",
                )
                self.assertEqual(pg, 0)
                self.assertEqual(total_pg, 1)
                desc = emb.description or ""
                field_names = "\n".join(f.name for f in emb.fields)
                field_vals = "\n".join(f.value for f in emb.fields)
                self.assertIn("🏅 TOP 3", desc)
                self.assertIn("`04`", desc)
                self.assertIn("상위", desc + "\n" + field_vals)
                self.assertNotIn("alice_*[test]", desc)
                self.assertIn(r"alice\_\*[test]", desc)
                self.assertIn("밥 님의 현재 순위", field_names)
                self.assertIn("ID 2 · 페이지 1 / 1", emb.footer.text)
                if b_type == "voice":
                    self.assertIn("음성 활동 랭크 순위", emb.title)
                    self.assertIn("6분", desc)

            # Max level 999 card label renders MAX Lv.999 instead of Lv.999 -> Lv.1000
            captured_texts = []
            orig_fit = rank_core._card_fit_text

            def _spy_fit(draw, text, font, max_w):
                captured_texts.append(text)
                return orig_fit(draw, text, font, max_w)

            from unittest.mock import patch

            with patch.object(rank_core, "_card_fit_text", side_effect=_spy_fit):
                max_data = {
                    "activity_ranks": {
                        "100": {
                            "users": {
                                "99": {
                                    "name": "만렙유저",
                                    "chat_count": 9_999_999,
                                    "chat_xp": 999_999_999,
                                    "voice_seconds": 99_999_999,
                                }
                            }
                        }
                    }
                }
                max_summary = rank_core.get_user_rank_summary(max_data, 100, 99, display_name="만렙유저")
                self.assertEqual(max_summary["total_info"]["level"], 999)
                card_buf = rank_core.render_activity_rank_card_png(max_summary, guild_name="가독성서버", avatar_bytes=None)
            self.assertIsNotNone(card_buf)
            self.assertIn("MAX Lv.999  ·  최고 레벨 달성", captured_texts)

            # Purge user/guild buffers cleanly
            async def _run_purge():
                cog = stats_cog.StatsCog(types.SimpleNamespace())
                cog._msg_buffer[(100, "2026-12-21")] = {"users": {"1": 5, "2": 3}}
                cog._rank_buffer["100"] = {"1": {"chat": 2}, "2": {"chat": 4}}
                cog._rank_buffer["200"] = {"1": {"chat": 1}}
                await cog.purge_user_buffers(1)
                self.assertNotIn("1", cog._msg_buffer[(100, "2026-12-21")]["users"])
                self.assertIn("2", cog._msg_buffer[(100, "2026-12-21")]["users"])
                self.assertNotIn("1", cog._rank_buffer["100"])
                self.assertNotIn("1", cog._rank_buffer["200"])
                await cog.purge_guild_buffers(100)
                self.assertNotIn((100, "2026-12-21"), cog._msg_buffer)
                self.assertNotIn("100", cog._rank_buffer)

            asyncio.run(_run_purge())
        finally:
            cleanup()

    def test_audit_security_and_dashboard_regressions(self):
        import types
        from unittest.mock import AsyncMock, MagicMock, patch
        import discord
        import bot as bot_mod
        import fishing_core
        from cogs import dashboard as dashboard_cog
        from cogs import dday as dday_cog
        from cogs import fishing as fishing_cog
        from cogs import roles as roles_cog

        cleanup = self._setup_temp_env()
        try:
            async def _run():
                # 1) handle_persistent_button_fallback fails closed on interaction_check exception
                cb_mock = AsyncMock()

                class _ExplodingCheckView(core.SafeView):
                    def __init__(self):
                        super().__init__(timeout=60)
                        b = discord.ui.Button(label="위험", custom_id="norosi:_ExplodingCheckView:boom")
                        b.callback = cb_mock
                        self.add_item(b)

                    async def interaction_check(self, interaction):
                        raise RuntimeError("check boom")

                prev_reg = core.SAFE_VIEW_REGISTRY.get("_ExplodingCheckView")
                core.SAFE_VIEW_REGISTRY["_ExplodingCheckView"] = _ExplodingCheckView
                try:
                    fake_bot = object.__new__(bot_mod.NorosiBot)
                    inter = types.SimpleNamespace(
                        data={"custom_id": "norosi:_ExplodingCheckView:boom"},
                        message=types.SimpleNamespace(id=1, embeds=[], components=[]),
                        guild=None,
                        guild_id=None,
                        user=types.SimpleNamespace(id=222, display_name="테스터"),
                        response=types.SimpleNamespace(is_done=lambda: False, send_message=AsyncMock(), defer=AsyncMock()),
                        followup=types.SimpleNamespace(send=AsyncMock()),
                    )
                    await fake_bot.handle_persistent_button_fallback(inter)
                    cb_mock.assert_not_awaited()
                    self.assertTrue(inter.response.send_message.called or inter.followup.send.called)
                finally:
                    if prev_reg is None:
                        core.SAFE_VIEW_REGISTRY.pop("_ExplodingCheckView", None)
                    else:
                        core.SAFE_VIEW_REGISTRY["_ExplodingCheckView"] = prev_reg

                # 2) D-Day _has_dday_manage_perm returns False in DM
                dm_inter = types.SimpleNamespace(guild=None, user=types.SimpleNamespace(id=101))
                self.assertFalse(dday_cog._has_dday_manage_perm(dm_inter))

                # 3) PersistentRoleButton rejects unregistered panel / invalid role_id
                rr_btn = roles_cog.PersistentRoleButton(role_id=99999, label="테스트")
                fake_member = MagicMock(spec=discord.Member)
                fake_member.id = 333
                rr_inter = types.SimpleNamespace(
                    guild=types.SimpleNamespace(id=100),
                    user=fake_member,
                    message=types.SimpleNamespace(id=888888),
                    response=types.SimpleNamespace(is_done=lambda: False, send_message=AsyncMock(), defer=AsyncMock()),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                await rr_btn.callback(rr_inter)
                self.assertIn("삭제되었거나 수정된 역할 패널", rr_inter.response.send_message.call_args.kwargs.get("content", "") or rr_inter.response.send_message.call_args.args[0])

                # 4) FishingCastView.btn_pull double-pull guard + FishingAquariumView cross-user guard
                u_owner = types.SimpleNamespace(id=501, display_name="어부", name="어부", bot=False)
                u_other = types.SimpleNamespace(id=502, display_name="타인", name="타인", bot=False)
                cast_v = fishing_cog.FishingCastView(u_owner, guild_id=100)
                sess = fishing_cog._get_or_create_cast_session(100, u_owner.id)
                sess.phase = "resolved"
                with patch.object(fishing_core, "finalize_fish_catch") as mock_catch:
                    p_inter = types.SimpleNamespace(
                        guild_id=100,
                        user=u_owner,
                        message=types.SimpleNamespace(id=4444, embeds=[types.SimpleNamespace(title="입질 경보!!", description="")]),
                        response=types.SimpleNamespace(is_done=lambda: False, defer=AsyncMock(), send_message=AsyncMock()),
                        followup=types.SimpleNamespace(send=AsyncMock()),
                    )
                    await cast_v.btn_pull.callback(p_inter)
                    mock_catch.assert_not_called()

                    sess.phase = "idle"
                    fishing_cog._mark_pull_msg_redeemed(4444)
                    await cast_v.btn_pull.callback(p_inter)
                    mock_catch.assert_not_called()

                aq_v = fishing_cog.FishingAquariumView(caller=u_other, target_user=u_owner, guild_id=100)
                aq_inter = types.SimpleNamespace(
                    guild_id=100,
                    user=u_other,
                    message=types.SimpleNamespace(id=5555),
                    response=types.SimpleNamespace(is_done=lambda: False, defer=AsyncMock(), send_message=AsyncMock()),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                with patch.object(fishing_core, "harvest_tank_gold") as mock_harv:
                    await aq_v.btn_harvest.callback(aq_inter)
                    mock_harv.assert_not_called()
                aq_v.withdraw_select._values = ["fake_uid"]
                with patch.object(fishing_core, "remove_fish_from_tank") as mock_rm:
                    await aq_v.withdraw_select.callback(aq_inter)
                    mock_rm.assert_not_called()

                # 5) Dashboard quick_jump_select stays <= 25 and preserves trailing 4 core options
                core.BOT_OWNER_ID = u_owner.id
                core.register_bot_owner_ids(u_owner.id)
                owner_member = types.SimpleNamespace(
                    id=u_owner.id,
                    display_name="봇주",
                    guild_permissions=discord.Permissions(administrator=True),
                )
                d_data = core.load_data()
                d_data.setdefault("dashboard_recent", {})[str(u_owner.id)] = [
                    "_act_attendance",
                    "_act_profile_card_png",
                    "_act_sekai_pull_10",
                    "_act_fishing_cast",
                    "_act_ranking_hub",
                ]
                dash = dashboard_cog.MasterDashboardView(
                    bot=types.SimpleNamespace(user=types.SimpleNamespace(id=999), cogs={}),
                    user=owner_member,
                    guild=types.SimpleNamespace(id=100, name="테스트길드"),
                    data=d_data,
                )
                q_sels = [c for c in dash.children if getattr(c, "custom_id", "") == "norosi:Settings:quick_jump_select"]
                self.assertEqual(len(q_sels), 1)
                opts = q_sels[0].options
                self.assertLessEqual(len(opts), 25)
                opt_vals = {o.value for o in opts}
                self.assertTrue({"invite", "terms", "data_delete", "sponsor"}.issubset(opt_vals))

            asyncio.run(_run())
        finally:
            cleanup()

    def test_sticky_message_murosi_webhook_delivery_edit_delete_and_perm_notice(self):
        import types
        from unittest.mock import AsyncMock
        import discord
        import community_core
        from cogs import community as comm_cog
        from cogs import dashboard as dashboard_cog

        cleanup = self._setup_temp_env()
        comm_cog._STICKY_WEBHOOK_CACHE.clear()
        comm_cog._STICKY_WEBHOOK_LOCKS.clear()
        comm_cog._STICKY_WEBHOOK_PERM_NOTICED_CHANNELS.clear()
        comm_cog._STICKY_WEBHOOK_AVATAR_BYTES_CACHE.clear()
        comm_cog._STICKY_WEBHOOK_HAS_UPLOADED_AVATAR.clear()
        try:
            async def _run():
                # Build fake bot with 256px PNG avatar replace support
                png_asset = types.SimpleNamespace(read=AsyncMock(return_value=b"\x89PNG-avatar"))
                avatar_asset = types.SimpleNamespace(
                    url="https://cdn.discordapp.com/avatars/999/abc.webp?size=1024",
                    replace=lambda format="png", size=256: png_asset,
                )
                fake_bot = types.SimpleNamespace(user=types.SimpleNamespace(id=999, display_avatar=avatar_asset, avatar=avatar_asset))

                # 1) Create "무로시" webhook with native PNG avatar, omit avatar_url on send
                sent_msg_1 = types.SimpleNamespace(id=10001)
                wh_1 = types.SimpleNamespace(
                    id=501,
                    name="무로시",
                    token="tok1",
                    avatar="native_hash",
                    user=fake_bot.user,
                    send=AsyncMock(return_value=sent_msg_1),
                    edit_message=AsyncMock(),
                    delete_message=AsyncMock(),
                )
                perms_ok = types.SimpleNamespace(send_messages=True, embed_links=True, manage_webhooks=True, manage_messages=True)
                guild_ok = types.SimpleNamespace(id=100, name="테스트서버", me=types.SimpleNamespace(id=999), roles=[])
                ch = types.SimpleNamespace(
                    id=701,
                    name="공지채널",
                    mention="<#701>",
                    guild=guild_ok,
                    permissions_for=lambda _m: perms_ok,
                    webhooks=AsyncMock(return_value=[]),
                    create_webhook=AsyncMock(return_value=wh_1),
                    send=AsyncMock(),
                    fetch_message=AsyncMock(),
                )
                guild_ok.get_channel = lambda cid: ch if cid == 701 else None

                cfg = {"title": "공지", "content": "본문", "color": "gold", "use_embed": True}
                posted, mode = await comm_cog._send_sticky_via_webhook(ch, cfg, guild=guild_ok, bot=fake_bot, emit_perm_notice=True)
                self.assertIs(posted, sent_msg_1)
                self.assertEqual(mode, "webhook")
                self.assertEqual(ch.create_webhook.call_args.kwargs["name"], "무로시")
                self.assertEqual(ch.create_webhook.call_args.kwargs["avatar"], b"\x89PNG-avatar")
                send_kw = wh_1.send.call_args.kwargs
                self.assertEqual(send_kw["username"], "무로시")
                self.assertTrue(send_kw["wait"])
                self.assertNotIn("avatar_url", send_kw)
                ch.send.assert_not_awaited()

                # 2) NotFound invalidates cache, recreates webhook, retries once
                sent_msg_2 = types.SimpleNamespace(id=10002)
                wh_2 = types.SimpleNamespace(
                    id=502,
                    name="무로시",
                    token="tok2",
                    avatar=None,
                    user=fake_bot.user,
                    send=AsyncMock(return_value=sent_msg_2),
                    edit_message=AsyncMock(),
                    delete_message=AsyncMock(),
                )
                resp_404 = types.SimpleNamespace(status=404, reason="Not Found")
                wh_1.send = AsyncMock(side_effect=discord.NotFound(resp_404, "unknown webhook"))
                ch.create_webhook = AsyncMock(return_value=wh_2)

                posted2, mode2 = await comm_cog._send_sticky_via_webhook(ch, cfg, guild=guild_ok, bot=fake_bot, emit_perm_notice=True)
                self.assertIs(posted2, sent_msg_2)
                self.assertEqual(mode2, "webhook")
                self.assertEqual(ch.create_webhook.await_count, 1)
                wh_2.send.assert_awaited_once()

                # 3) Edit & delete use webhook first, fall back to fetch_message on failure
                ok_edit = await comm_cog._edit_sticky_message(ch, 10002, {"title": "수정", "content": "텍스트", "use_embed": False}, guild=guild_ok, bot=fake_bot)
                self.assertTrue(ok_edit)
                edit_kw = wh_2.edit_message.call_args.kwargs
                self.assertEqual(edit_kw["embeds"], [])
                self.assertIn("수정", edit_kw["content"])

                ok_del = await comm_cog._delete_sticky_message(ch, 10002, guild=guild_ok, bot=fake_bot)
                self.assertTrue(ok_del)
                wh_2.delete_message.assert_awaited_once_with(10002)
                ch.fetch_message.assert_not_awaited()

                legacy_msg = types.SimpleNamespace(edit=AsyncMock(), delete=AsyncMock())
                wh_2.edit_message = AsyncMock(side_effect=RuntimeError("not webhook msg"))
                wh_2.delete_message = AsyncMock(side_effect=RuntimeError("not webhook msg"))
                ch.fetch_message = AsyncMock(return_value=legacy_msg)
                self.assertTrue(await comm_cog._edit_sticky_message(ch, 999, cfg, guild=guild_ok, bot=fake_bot))
                self.assertTrue(await comm_cog._delete_sticky_message(ch, 999, guild=guild_ok, bot=fake_bot))
                self.assertEqual(legacy_msg.edit.await_count, 1)
                self.assertEqual(legacy_msg.delete.await_count, 1)

                # 4) _execute_sticky_repost sends new sticky via webhook and deletes old via webhook
                with core._DATA_LOCK:
                    d = core.load_data()
                    community_core.set_sticky_config(d, 100, 701, "공지", "본문", last_message_id=10002)
                    core.save_data(d)
                wh_2.delete_message = AsyncMock()
                wh_2.send = AsyncMock(return_value=types.SimpleNamespace(id=10003))
                cog = comm_cog.CommunityCog(fake_bot)
                await cog._execute_sticky_repost(ch, 100, 701)
                wh_2.send.assert_awaited_once()
                wh_2.delete_message.assert_awaited_once_with(10002)
                self.assertEqual(community_core.get_sticky_config(core.load_data(), 100, 701)["last_message_id"], 10003)

                # 5) Missing manage_webhooks: NO bot fallback, 1-time notice, preserves old last_message_id, resets on on_webhooks_update
                perms_no_wh = types.SimpleNamespace(send_messages=True, embed_links=True, manage_webhooks=False, manage_messages=True)
                ch_no_wh = types.SimpleNamespace(
                    id=702,
                    name="권한없음",
                    mention="<#702>",
                    guild=guild_ok,
                    permissions_for=lambda _m: perms_no_wh,
                    webhooks=AsyncMock(return_value=[]),
                    create_webhook=AsyncMock(),
                    send=AsyncMock(),
                    fetch_message=AsyncMock(),
                )
                with core._DATA_LOCK:
                    d = core.load_data()
                    community_core.set_sticky_config(d, 100, 702, "안내", "본문", last_message_id=20001)
                    core.save_data(d)
                await cog._execute_sticky_repost(ch_no_wh, 100, 702)
                await cog._execute_sticky_repost(ch_no_wh, 100, 702)
                self.assertEqual(ch_no_wh.send.await_count, 1)
                notice_v = ch_no_wh.send.call_args.kwargs["view"]
                self.assertTrue(notice_v.has_components_v2())
                notice_txt = core.extract_message_text(types.SimpleNamespace(embeds=[], components=notice_v.to_components()))
                self.assertIn("⚠️ 자동 고정 메시지 웹훅 권한 안내", notice_txt)
                self.assertEqual(community_core.get_sticky_config(core.load_data(), 100, 702)["last_message_id"], 20001)

                await cog.on_webhooks_update(ch_no_wh)
                self.assertNotIn(702, comm_cog._STICKY_WEBHOOK_PERM_NOTICED_CHANNELS)

                # 6) StickyDetailConfigView & health check expose Murosi webhook status / missing Manage Webhooks
                v_ok = comm_cog.StickyDetailConfigView(101, guild_ok, ch, cfg)
                self.assertIn("무로시", v_ok.build_embed().description)
                v_bad = comm_cog.StickyDetailConfigView(101, guild_ok, ch_no_wh, cfg)
                self.assertIn("웹훅 권한 필요", v_bad.build_embed().description)

                guild_hc = types.SimpleNamespace(
                    id=100,
                    name="테스트서버",
                    me=types.SimpleNamespace(id=999, guild_permissions=perms_no_wh, top_role=None),
                    roles=[],
                    get_channel=lambda cid: ch_no_wh if cid == 702 else None,
                )
                hc_emb = dashboard_cog.build_guild_health_check_embed(fake_bot, guild_hc, core.load_data())
                self.assertTrue(any("웹훅 관리" in f.value for f in hc_emb.fields))

            asyncio.run(_run())
        finally:
            comm_cog._STICKY_WEBHOOK_CACHE.clear()
            comm_cog._STICKY_WEBHOOK_LOCKS.clear()
            comm_cog._STICKY_WEBHOOK_PERM_NOTICED_CHANNELS.clear()
            comm_cog._STICKY_WEBHOOK_AVATAR_BYTES_CACHE.clear()
            comm_cog._STICKY_WEBHOOK_HAS_UPLOADED_AVATAR.clear()
            cleanup()

    def test_attendance_card_illustration_fallback_and_retry(self):
        import asyncio
        import io
        import json
        import os
        import types
        from unittest.mock import MagicMock, patch
        import core
        from cogs import dday

        # 1) All 26 characters' fallback cards match verified per-character suffixes (no bogus no004 for 22/26 chars);
        #    cross-check proseka_kr_cache.json when present (file is gitignored in CI checkout).
        fallback_cards = core.build_fallback_proseka_cards()
        self.assertEqual(len({c["char_id"] for c in fallback_cards}), 26)
        for fc in fallback_cards:
            cid = fc["char_id"]
            if fc["rarity_type"] in ("rarity_4", "rarity_birthday") and cid not in (1, 22, 23):
                self.assertFalse(
                    fc["assetbundleName"].endswith("_no004"),
                    f"Char {cid} ({fc['rarity_type']}) must not use non-existent no004",
                )
        cache_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "proseka_kr_cache.json")
        if os.path.exists(cache_path):
            with open(cache_path, "r", encoding="utf-8") as f:
                cache_cards = json.load(f)
            valid_assets = {c.get("assetbundleName") for c in cache_cards if isinstance(c, dict)}
            for fc in fallback_cards:
                self.assertIn(
                    fc["assetbundleName"],
                    valid_assets,
                    f"Fallback asset {fc['assetbundleName']} missing from cache for char {fc['char_id']} ({fc['rarity_type']})",
                )
        miku_assets = {c["rarity_type"]: c["assetbundleName"] for c in fallback_cards if c["char_id"] == 21}
        self.assertEqual(miku_assets["rarity_3"], "res021_no007")
        self.assertEqual(miku_assets["rarity_4"], "res021_no008")
        self.assertEqual(miku_assets["rarity_birthday"], "res021_no027")

        # 2) _resolve_card_asset_name upgrades legacy _no001 awakenable card using real per-char map
        orig_by_id = core.PROSEKA_KR_CARDS_BY_ID
        try:
            core.PROSEKA_KR_CARDS_BY_ID = {}
            resolved = core._resolve_card_asset_name({
                "id": 999999,
                "char_id": 21,
                "rarity_type": "rarity_4",
                "star_num": 4,
                "assetbundleName": "res021_no001",
            })
            self.assertEqual(resolved, "res021_no008")
        finally:
            core.PROSEKA_KR_CARDS_BY_ID = orig_by_id

        # 3) fetch_proseka_card_image_bytes(card, "auto") falls back to after_training when normal returns 404,
        #    caches under auto_normal, and does NOT leak after_training into normal_strict.
        from PIL import Image
        raw_pixels = bytes(((i * 37) ^ (i >> 3)) & 0xFF for i in range(64 * 64 * 3))
        buf = io.BytesIO()
        Image.frombytes("RGB", (64, 64), raw_pixels).save(buf, format="JPEG", quality=95)
        img_payload = buf.getvalue()
        self.assertGreater(len(img_payload), 1000)

        fake_asset = "res021_test_no999"
        test_card = {
            "id": 999901,
            "char_id": 21,
            "rarity_type": "rarity_4",
            "star_num": 4,
            "assetbundleName": fake_asset,
        }
        cache_keys_to_clean = [
            f"{fake_asset}:normal",
            f"{fake_asset}:after_training",
            f"{fake_asset}:auto_normal",
            f"{fake_asset}:auto_after_training",
        ]
        seen_urls: list[str] = []

        class _FakeResp:
            def __init__(self, status_code: int, content: bytes = b""):
                self.status_code = status_code
                self.content = content

        class _FakeSession:
            def get(self, url, headers=None, timeout=None):
                seen_urls.append(url)
                if "card_after_training.webp" in url and "sekai-jp-assets/character/member/" in url:
                    return _FakeResp(200, img_payload)
                return _FakeResp(404, b"")

        try:
            with patch.object(core, "_get_http_session", return_value=_FakeSession()):
                out_bytes, out_fn = core.fetch_proseka_card_image_bytes(test_card, "auto")
                self.assertIsNotNone(out_bytes)
                self.assertIn("after_training", out_fn)
                self.assertTrue(any("card_normal" in u for u in seen_urls))
                first_normal_idx = next(i for i, u in enumerate(seen_urls) if "card_normal" in u)
                first_after_idx = next(i for i, u in enumerate(seen_urls) if "card_after_training" in u)
                self.assertLess(first_normal_idx, first_after_idx)
                self.assertTrue(any("sekai-en-assets" in u for u in seen_urls))
                self.assertTrue(any("sekai-tc-assets" in u for u in seen_urls))
                self.assertTrue(any("member_small" in u for u in seen_urls))
                # No thumbnail/chara should be attempted before full after_training succeeded
                self.assertFalse(any("thumbnail/chara" in u for u in seen_urls))

                # Second "auto" call hits auto_normal cache with 0 additional HTTP requests
                count_after_first = len(seen_urls)
                out_bytes2, out_fn2 = core.fetch_proseka_card_image_bytes(test_card, "auto")
                self.assertEqual(len(seen_urls), count_after_first)
                self.assertEqual(out_fn2, out_fn)
                self.assertEqual(out_bytes2, out_bytes)

                # normal_strict must NOT return the cached after_training image
                strict_bytes, strict_fn = core.fetch_proseka_card_image_bytes(test_card, "normal_strict")
                self.assertIsNone(strict_bytes)
                self.assertIsNone(strict_fn)
                self.assertIsNotNone(core.get_verified_proseka_card_image_url(test_card, "auto"))
                self.assertIsNone(core.get_verified_proseka_card_image_url(test_card, "normal_strict"))
        finally:
            with core._IMAGE_CACHE_LOCK:
                for k in cache_keys_to_clean:
                    core._IMAGE_BYTES_CACHE.pop(k, None)
                    core._ASSET_URL_CACHE.pop(k, None)

        # 4) execute_and_build_attendance_response is plain/original (no PRSK quote or card illustration fetch)
        cleanup = self._setup_temp_env()
        try:
            async def _run():
                inter1 = types.SimpleNamespace(
                    guild_id=100,
                    guild=types.SimpleNamespace(id=100, name="오리지널서버"),
                    user=types.SimpleNamespace(id=888111222, display_name="출석테스터", display_avatar=types.SimpleNamespace(url="https://example.com/a.png")),
                )
                with (
                    patch.object(core, "get_random_proseka_quote", side_effect=AssertionError("must not fetch PRSK quote")),
                    patch.object(core, "fetch_proseka_card_image_bytes", side_effect=AssertionError("must not fetch PRSK image")),
                ):
                    emb1, file1, _ = await dday.execute_and_build_attendance_response(inter1, MagicMock())
                self.assertIsNone(file1)
                self.assertIsNone(emb1.image.url)
                self.assertIn("출석체크 완료", emb1.title or "")
                self.assertIn("오늘도 출석 도장을 찍었습니다!", emb1.description or "")
                for forbidden in ("세카이 메시지", "오시 등장", "마이세카이"):
                    self.assertNotIn(forbidden, emb1.description or "")

            asyncio.run(_run())
        finally:
            cleanup()

    def test_discord_components_v2_and_modern_modals(self):
        import asyncio
        import types
        from unittest.mock import AsyncMock, MagicMock

        import discord

        import bot as bot_mod
        import core
        import ticket_core
        from cogs import community as comm_cog
        from cogs import dashboard as dash_cog
        from cogs import dday as dday_cog
        from cogs import fishing as fish_cog
        from cogs import logger as logger_cog
        from cogs import music as music_cog
        from cogs import roles as roles_cog
        from cogs import stats as stats_cog
        from cogs import tickets as tickets_cog

        # 1) SafeLayoutView registration, serialization, and safe_send/edit stripping content & embed
        for v2_name in (
            "TicketPanelV2View",
            "TicketWelcomeV2View",
            "TicketCloseSummaryV2View",
            "SuggestionResultV2View",
            "ReactionRolePanelV2View",
            "AnnouncementV2View",
        ):
            self.assertIn(v2_name, core.SAFE_VIEW_REGISTRY)

        panel_v2 = tickets_cog.TicketPanelV2View(
            title="테스트 티켓 센터",
            description="문의 버튼을 눌러 주세요.",
            button_label="커스텀 문의 열기",
            guild_name="테스트서버",
            max_per_user=3,
            thumbnail_url="https://cdn.discordapp.com/embed/avatars/0.png",
        )
        self.assertTrue(core.is_layout_view(panel_v2))
        self.assertTrue(panel_v2.has_components_v2())
        self.assertLessEqual(panel_v2.total_children_count, 40)
        self.assertEqual(panel_v2.btn_open_ticket.custom_id, "norosi:TicketPanelView:open_ticket")
        self.assertIsInstance(panel_v2.to_components(), list)

        welcome_v2 = tickets_cog.TicketWelcomeV2View(
            {
                "ticket_no": 12,
                "status": "open",
                "opener_id": 101,
                "opener_name": "요청자",
                "subject": "[신고·제보] 테스트 제목",
                "details": "테스트 본문",
                "created_at": "2026-12-23 10:00",
            },
            {"staff_role_id": 999},
            category_label="🚨 신고 · 제보",
            opener_avatar_url="https://cdn.discordapp.com/embed/avatars/0.png",
            staff_ping_text="<@101> <@&999>",
            image_filenames=["t0012_1_shot.png"],
            file_filenames=["t0012_2_log.txt"],
        )
        self.assertTrue(welcome_v2.has_components_v2())
        self.assertLessEqual(welcome_v2.total_children_count, 40)
        welcome_types = [type(c).__name__ for c in welcome_v2.walk_children()]
        self.assertIn("MediaGallery", welcome_types)
        self.assertIn("File", welcome_types)
        self.assertIn("Section", welcome_types)
        self.assertIn("Thumbnail", welcome_types)

        close_v2 = tickets_cog.TicketCloseSummaryV2View(
            discord.Embed(title="🔒 티켓 종료", description="대화록이 저장되었습니다."),
            transcript_filename="ticket-0012.txt",
        )
        self.assertTrue(close_v2.has_components_v2())
        self.assertLessEqual(close_v2.total_children_count, 40)
        close_types = [type(c).__name__ for c in close_v2.walk_children()]
        self.assertIn("File", close_types)
        self.assertIn("Button", close_types)

        sugg_v2 = stats_cog.SuggestionResultV2View({
            "id": "sg_test1",
            "category": "bug",
            "title": "테스트 버그",
            "content": "상세 설명",
            "is_anonymous": True,
            "reply_method": "email",
            "reply_email": "u@test.kr",
            "attachment_url": "https://cdn.discordapp.com/attachments/1/2/a.png",
        })
        self.assertTrue(sugg_v2.has_components_v2())
        self.assertIn("MediaGallery", [type(c).__name__ for c in sugg_v2.walk_children()])

        rr_v2 = roles_cog.ReactionRolePanelV2View(
            [{"emoji": "🎮", "role_id": 777, "role_name": "게임", "button_label": "게임", "style": "primary"}],
            title="역할 선택",
            description="원하는 역할을 눌러 주세요.",
            mode="multiple",
            guild_name="테스트서버",
            guild_icon_url="https://cdn.discordapp.com/embed/avatars/0.png",
        )
        self.assertTrue(rr_v2.has_components_v2())
        self.assertLessEqual(rr_v2.total_children_count, 40)
        self.assertTrue(any(isinstance(c, discord.ui.Button) for c in rr_v2.walk_children()))

        ann_v2 = logger_cog.AnnouncementV2View(
            title="점검 공지",
            content="오늘 밤 점검이 진행됩니다.",
            badge_label="📢 공지",
            guild_name="테스트서버",
            guild_icon_url="https://cdn.discordapp.com/embed/avatars/0.png",
            author_name="관리자",
            banner_url="https://cdn.discordapp.com/embed/avatars/1.png",
        )
        self.assertTrue(ann_v2.has_components_v2())
        self.assertLessEqual(ann_v2.total_children_count, 40)
        self.assertIn("MediaGallery", [type(c).__name__ for c in ann_v2.walk_children()])

        # 1b) Universal V2 helpers & SafeModal.to_components() auto-upgrade
        v1_msg = types.SimpleNamespace(
            content="본문텍스트",
            embeds=[discord.Embed(title="임베드제목", description="임베드설명")],
            components=[],
        )
        self.assertIn("임베드제목", core.extract_message_text(v1_msg))
        self.assertIn("임베드설명", core.extract_message_text(v1_msg))

        v2_msg = types.SimpleNamespace(
            content="",
            embeds=[],
            components=[
                types.SimpleNamespace(
                    children=[discord.ui.TextDisplay("V2 텍스트 본문")]
                )
            ],
        )
        self.assertIn("V2 텍스트 본문", core.extract_message_text(v2_msg))

        v2_dict_msg = types.SimpleNamespace(
            content="",
            embeds=[],
            components=[{"type": 17, "components": [{"type": 10, "content": "딕셔너리 V2 본문"}]}],
        )
        self.assertIn("딕셔너리 V2 본문", core.extract_message_text(v2_dict_msg))

        built_v2 = core.build_v2_layout_from_embed(
            discord.Embed(title="변환 제목", description="변환 본문", color=0x38BDF8),
            extra_media_urls=["https://cdn.discordapp.com/embed/avatars/2.png"],
            file_filenames=["sample.txt"],
        )
        self.assertTrue(core.is_layout_view(built_v2))
        built_comps = built_v2.to_components()

        def _collect_built_types(nodes):
            found = set()
            for n in nodes:
                if isinstance(n, dict):
                    if "type" in n:
                        found.add(n["type"])
                    if isinstance(n.get("accessory"), dict):
                        found.update(_collect_built_types([n["accessory"]]))
                    if isinstance(n.get("components"), list):
                        found.update(_collect_built_types(n["components"]))
            return found

        built_types = _collect_built_types(built_comps)
        self.assertIn(12, built_types)
        self.assertIn(13, built_types)

        class _LegacyTextModal(core.SafeModal, title="구형 모달 테스트"):
            legacy_field = discord.ui.TextInput(label="기존 입력창", placeholder="값", max_length=30)

        def _collect_types(nodes):
            found = set()
            for n in nodes:
                if isinstance(n, dict):
                    if "type" in n:
                        found.add(n["type"])
                    if isinstance(n.get("component"), dict):
                        found.update(_collect_types([n["component"]]))
                    if isinstance(n.get("components"), list):
                        found.update(_collect_types(n["components"]))
            return found

        legacy_comps = _LegacyTextModal().to_components()
        legacy_types = _collect_types(legacy_comps)
        self.assertIn(18, legacy_types)
        self.assertNotIn(1, legacy_types)

        # 2) Instantiate & serialize ALL 39 semantic modals (15 Phase 1 + 24 Phase 2)
        fake_bot = MagicMock()
        fake_ch = types.SimpleNamespace(id=555, name="general")
        fake_dash = MagicMock(bot=fake_bot)
        fake_hub = MagicMock(channel_id=555, guild_id=100)
        fake_bl_view = MagicMock()
        fake_studio = MagicMock(
            current_title="제목",
            current_desc="설명",
            selected_playlist=None,
            active_playlist_id=None,
            playlists={},
            guild_id=100,
            owner_id=101,
            target_channel=fake_ch,
            roles_list=[],
        )
        fake_lobby = MagicMock(
            title="파티",
            current_title="파티",
            description="모집",
            content="모집",
            max_slots=4,
            max_players=4,
            voice_mode="free",
        )
        fake_view = MagicMock(channel_id=555, guild_id=100, owner_id=101, user_id=101)

        modals_spec = [
            # Phase 1 (15 classes; OwnerBlacklistModal tested in user+guild modes)
            (tickets_cog.TicketCreateModal(), {18, 3, 4, 19}),
            (tickets_cog.TicketMemberModal(), {10, 18, 5}),
            (tickets_cog.TicketButtonLabelModal(guild_id=100, current_label="기존 버튼"), {10, 18, 4}),
            (dash_cog.DashboardMessagePurgeModal(fake_bot), {18, 4, 21, 5, 23}),
            (dash_cog.DashboardTicketCustomPanelModal(fake_bot), {18, 8, 4}),
            (dash_cog.DashboardTicketMemberModal(fake_bot), {18, 5, 21}),
            (dash_cog.BotBannerModal(), {18, 19, 4, 23}),
            (dash_cog.DashboardDDayAddModal(fake_dash), {18, 4, 22, 23}),
            (dash_cog.OwnerBlacklistModal(fake_bl_view, "user", True), {18, 5, 4}),
            (dash_cog.OwnerBlacklistModal(fake_bl_view, "guild", False), {18, 4}),
            (dday_cog.DDayQuickAddModal(MagicMock()), {18, 4, 22, 23}),
            (dday_cog.BirthdayRegisterModal(existing_bday={"month": 5, "day": 12, "memo": "소원"}), {10, 18, 4}),
            (dday_cog.ReminderAddModal(fake_hub), {18, 4, 21}),
            (stats_cog.RecruitModal(), {18, 4, 3, 21}),
            (stats_cog.SuggestionSubmitModal(fake_bot, is_anonymous=False, category="feature"), {18, 4, 19}),
            (comm_cog.StickyConfigModal(fake_ch, use_embed=True), {18, 4, 23}),
            # Phase 2 (24 classes)
            (bot_mod.OwnerCurrencyAdjustModal(), {18, 5, 4}),
            (bot_mod.OwnerGuildManageModal(), {18, 3, 4}),
            (fish_cog.FishingTournamentStartModal(guild_id=100), {18, 21, 3, 4}),
            (music_cog.PlaylistCreateEditModal(fake_studio, is_edit=False), {18, 21, 4}),
            (music_cog.PlaylistAddTrackModal(fake_studio), {18, 21, 4}),
            (music_cog.PlaylistImportUrlModal(fake_studio), {18, 21, 4}),
            (logger_cog.ServerLogConfigModal(fake_view, {}), {10, 18, 22}),
            (logger_cog.AnnouncementEditModal(fake_view, "공지", "내용"), {18, 4, 19}),
            (roles_cog.ReactionRolePanelModal(fake_studio), {18, 4, 21}),
            (roles_cog.AddRoleMappingModal(fake_studio), {18, 6, 3, 4}),
            (roles_cog.QuickRoleButtonModal(fake_ch), {18, 6, 4}),
            (roles_cog.AttachExistingMessageModal(fake_studio), {18, 6, 4}),
            (dday_cog.RecurringTodoAddModal(fake_view), {18, 4, 21}),
            (dday_cog.SecretDDayAddModal(fake_view), {18, 4, 23}),
            (dday_cog.PartnerDDayAddModal(fake_view), {18, 4, 23}),
            (dash_cog.DashboardHardcoreStudyModal(fake_bot), {18, 4, 22}),
            (dash_cog.DashboardInactiveAuditModal(fake_bot), {18, 21}),
            (dash_cog.DashboardMorningMusicPrefsModal(fake_bot), {18, 3, 4}),
            (dash_cog.DashboardSekaiOwnerPickupModal(fake_bot), {18, 3, 4, 23}),
            (dash_cog.CardEnhanceQuickModal(fake_bot), {18, 4, 21}),
            (stats_cog.RecruitEditModal(fake_lobby), {18, 3, 4}),
            (stats_cog.SupporterHallOfFameModal(fake_view, {}), {18, 4, 23}),
            (stats_cog.WordChainCustomSetupModal(fake_view), {18, 5, 4}),
            (stats_cog.RouletteCustomSetupModal(fake_view), {18, 21}),
        ]

        for modal, expected_types in modals_spec:
            payload = modal.to_dict()
            comps = payload.get("components", [])
            self.assertLessEqual(len(comps), 5, f"{type(modal).__name__}: >5 top-level components")
            present_types = _collect_types(comps)
            self.assertNotIn(1, present_types, f"{type(modal).__name__}: unexpected legacy type-1 ActionRow")
            self.assertTrue(
                expected_types.issubset(present_types),
                f"{type(modal).__name__}: expected types {expected_types}, got {present_types}",
            )

        # 3) Async runtime checks: V2 send/edit strip content/embed, TicketButtonLabelModal V2 edit,
        #    persistent fallback walk_children(), and key Phase 1 + Phase 2 modal on_submit logic.
        cleanup = self._setup_temp_env()
        try:
            async def _run():
                # 3a) safe_send_response & safe_edit_response strip content/embed for LayoutView
                send_msg = AsyncMock()
                inter_v2 = types.SimpleNamespace(
                    response=types.SimpleNamespace(is_done=lambda: False, send_message=send_msg, edit_message=AsyncMock()),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                    message=None,
                )
                await core.safe_send_response(inter_v2, embed=discord.Embed(title="strip"), content="strip", view=panel_v2, ephemeral=True)
                sent_kw = send_msg.call_args.kwargs
                self.assertNotIn("embed", sent_kw)
                self.assertNotIn("content", sent_kw)
                self.assertIs(sent_kw["view"], panel_v2)

                await core.safe_edit_response(inter_v2, embed=discord.Embed(title="strip"), content="strip", view=panel_v2)
                edit_kw = inter_v2.response.edit_message.call_args.kwargs
                self.assertNotIn("embed", edit_kw)
                self.assertNotIn("content", edit_kw)
                self.assertIs(edit_kw["view"], panel_v2)

                # 3b) TicketButtonLabelModal live-edits V2 panel with TicketPanelV2View
                ticket_core.update_ticket_config(100, panel_channel_id=555, panel_message_id=888)
                v2_edit = AsyncMock()
                v2_panel_msg = types.SimpleNamespace(id=888, flags=types.SimpleNamespace(is_components_v2=True), edit=v2_edit)
                v2_ch = types.SimpleNamespace(id=555, fetch_message=AsyncMock(return_value=v2_panel_msg))
                guild = types.SimpleNamespace(id=100, name="V2서버", icon=None, get_channel=lambda cid: v2_ch if cid == 555 else None)
                lbl_modal = tickets_cog.TicketButtonLabelModal(guild_id=100, current_label="이전")
                lbl_modal.button_label._value = "신규 V2 문의"
                inter_lbl = types.SimpleNamespace(
                    guild=guild,
                    guild_id=100,
                    user=types.SimpleNamespace(id=101, display_name="관리자", guild_permissions=discord.Permissions(administrator=True)),
                    response=types.SimpleNamespace(is_done=lambda: False, defer=AsyncMock(), send_message=AsyncMock()),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                await lbl_modal.on_submit(inter_lbl)
                self.assertIsInstance(v2_edit.call_args.kwargs["view"], tickets_cog.TicketPanelV2View)
                self.assertEqual(v2_edit.call_args.kwargs["view"].btn_open_ticket.label, "신규 V2 문의")

                # 3c) handle_persistent_button_fallback finds nested button inside SafeLayoutView
                class _NestedV2TestView(core.SafeLayoutView):
                    def __init__(self):
                        self.clicked = False
                        b = discord.ui.Button(label="중첩", custom_id="norosi:_NestedV2TestView:deep_btn")

                        async def _cb(interaction):
                            self.clicked = True
                            await interaction.response.send_message("ok")

                        b.callback = _cb
                        super().__init__(timeout=None)
                        self.add_item(discord.ui.Container(discord.ui.ActionRow(b)))

                try:
                    test_bot = bot_mod.NorosiBot()
                    inter_fb = types.SimpleNamespace(
                        data={"custom_id": "norosi:_NestedV2TestView:deep_btn", "component_type": 2},
                        message=types.SimpleNamespace(id=1, embeds=[], components=[]),
                        user=types.SimpleNamespace(id=101, display_name="테스터"),
                        guild=guild,
                        guild_id=100,
                        channel=v2_ch,
                        channel_id=555,
                        client=test_bot,
                        response=types.SimpleNamespace(is_done=lambda: False, send_message=AsyncMock()),
                        followup=types.SimpleNamespace(send=AsyncMock()),
                    )
                    await test_bot.handle_persistent_button_fallback(inter_fb)
                    inter_fb.response.send_message.assert_awaited_once_with("ok")
                finally:
                    core.SAFE_VIEW_REGISTRY.pop("_NestedV2TestView", None)

                # 3d) DashboardMessagePurgeModal respects pinned protection & RadioGroup filter
                purge_m = dash_cog.DashboardMessagePurgeModal(types.SimpleNamespace(is_bot_owner_user=AsyncMock(return_value=True)))
                purge_m.count_input._value = "10"
                purge_m.filter_radio._value = "bots"
                purge_m.protect_pinned._value = True
                purge_m.keyword_input._value = ""
                captured_check = {}

                async def _fake_purge(limit, check):
                    captured_check["fn"] = check
                    return []

                purge_ch = MagicMock(spec=discord.TextChannel)
                purge_ch.mention = "#gen"
                purge_ch.purge = AsyncMock(side_effect=_fake_purge)
                admin_mem = MagicMock(spec=discord.Member)
                admin_mem.id = 101
                admin_mem.guild_permissions = discord.Permissions(administrator=True, manage_messages=True)
                inter_purge = types.SimpleNamespace(
                    guild=guild,
                    channel=purge_ch,
                    user=admin_mem,
                    response=types.SimpleNamespace(is_done=lambda: False, defer=AsyncMock(), send_message=AsyncMock()),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                await purge_m.on_submit(inter_purge)
                chk_fn = captured_check["fn"]
                self.assertFalse(chk_fn(types.SimpleNamespace(pinned=True, author=types.SimpleNamespace(bot=True, id=2), content="hi", attachments=[], embeds=[])))
                self.assertFalse(chk_fn(types.SimpleNamespace(pinned=False, author=types.SimpleNamespace(bot=False, id=3), content="hi", attachments=[], embeds=[])))
                self.assertTrue(chk_fn(types.SimpleNamespace(pinned=False, author=types.SimpleNamespace(bot=True, id=2), content="hi", attachments=[], embeds=[])))

                # 3e) ReminderAddModal persists selected RadioGroup mode
                hub = MagicMock(channel_id=555, guild_id=100, data={}, update_select=MagicMock(), build_embed=MagicMock(return_value=discord.Embed(title="r")))
                rem_m = dday_cog.ReminderAddModal(hub)
                rem_m.time_input._value = "10분 뒤"
                rem_m.content_input._value = "DM 테스트"
                rem_m.mode_radio._value = "dm"
                inter_rem = types.SimpleNamespace(
                    guild_id=100,
                    channel_id=555,
                    user=types.SimpleNamespace(id=101, display_name="테스터"),
                    response=types.SimpleNamespace(is_done=lambda: False, defer=AsyncMock(), send_message=AsyncMock(), edit_message=AsyncMock()),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                    edit_original_response=AsyncMock(),
                )
                await rem_m.on_submit(inter_rem)
                saved_rems = core.load_data().get("reminders", [])
                self.assertTrue(any(r.get("content") == "DM 테스트" and r.get("mode") == "dm" for r in saved_rems))

                # 3f) ServerLogConfigModal persists 7-category CheckboxGroup selection
                log_parent = MagicMock(rebuild_components=MagicMock(), build_embed=MagicMock(return_value=discord.Embed(title="log")))
                log_m = logger_cog.ServerLogConfigModal(log_parent, {})
                log_m.events_group._values = ["mod_admin", "voice", "server"]
                inter_log = types.SimpleNamespace(
                    guild=guild,
                    guild_id=100,
                    user=admin_mem,
                    response=types.SimpleNamespace(is_done=lambda: False, defer=AsyncMock(), edit_message=AsyncMock(), send_message=AsyncMock()),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                    edit_original_response=AsyncMock(),
                )
                await log_m.on_submit(inter_log)
                ev_saved = core.load_data()["server_logs"]["100"]["events"]
                self.assertTrue(ev_saved["mod_admin"])
                self.assertTrue(ev_saved["voice"])
                self.assertTrue(ev_saved["server"])
                self.assertFalse(ev_saved["messages"])
                self.assertFalse(ev_saved["members"])
                self.assertFalse(ev_saved["channels"])
                self.assertFalse(ev_saved["roles"])

                # 3g) RecurringTodoAddModal persists RadioGroup schedule
                rec_view = MagicMock(_rebuild=MagicMock(), _refresh_parent_board=AsyncMock(), build_embed=MagicMock(return_value=discord.Embed(title="todo")))
                rec_m = dday_cog.RecurringTodoAddModal(rec_view)
                rec_m.task_input._value = "물 2L 마시기"
                rec_m.schedule_radio._value = "weekday"
                await rec_m.on_submit(inter_rem)
                saved_rec = core.get_user_recurring_todos(core.load_data(), 101)
                self.assertTrue(any(item.get("text") == "물 2L 마시기" and item.get("schedule") == "weekday" for item in saved_rec))

                # 3h) FishingTournamentStartModal forwards RadioGroup + Select options
                ft_m = fish_cog.FishingTournamentStartModal(guild_id=100)
                ft_m.mode_radio._value = "max_cm"
                ft_m.habitat_select._values = ["sea"]
                ft_m.duration_select._values = ["180"]
                ft_m.title_input._value = "바다 대물 테스트 대회"
                inter_ft = types.SimpleNamespace(
                    guild=guild,
                    guild_id=100,
                    message=None,
                    user=types.SimpleNamespace(id=101, display_name="어부"),
                    response=types.SimpleNamespace(is_done=lambda: False, defer=AsyncMock(), send_message=AsyncMock()),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                await ft_m.on_submit(inter_ft)
                ft_status = fish_cog.fishing_core.get_fishing_tournament_status(100)
                active_ft = ft_status.get("active") or {}
                self.assertEqual(active_ft.get("mode"), "max_cm")
                self.assertEqual(active_ft.get("habitat"), "sea")
                self.assertEqual(active_ft.get("title"), "바다 대물 테스트 대회")

                # 3i) DashboardHardcoreStudyModal passes CheckboxGroup flags through
                study_cb = AsyncMock()
                fake_study_cog = types.SimpleNamespace(hardcore_study_cmd=types.SimpleNamespace(callback=study_cb))
                study_bot = types.SimpleNamespace(cogs={"StudyCog": fake_study_cog})
                hc_m = dash_cog.DashboardHardcoreStudyModal(study_bot)
                hc_m.study_goal._value = "시험 집중"
                hc_m.target_min._value = "120"
                hc_m.voice_opts._values = ["tts"]
                await hc_m.on_submit(inter_ft)
                study_cb.assert_awaited_once()
                self.assertTrue(study_cb.call_args.kwargs["음성안내"])
                self.assertFalse(study_cb.call_args.kwargs["자동음소거"])
                self.assertEqual(study_cb.call_args.kwargs["목표시간"], 120)

                # 4) V1->V2 stress test: 25 buttons + 25 fields + 5000 chars + 2 embeds + .png + .txt
                import json as _json
                big_e1 = discord.Embed(title="초대형 임베드 1", description="가" * 5000, color=0x10B981)
                for fi in range(25):
                    big_e1.add_field(name=f"필드 {fi}", value=f"값 {fi} " * 8)
                big_e2 = discord.Embed(title="초대형 임베드 2", description="나" * 1000, color=0x6366F1)
                big_rows = [
                    {"type": 1, "components": [{"type": 2, "style": 2, "label": f"B{r*5+c}", "custom_id": f"cid_{r}_{c}"} for c in range(5)]}
                    for r in range(5)
                ]
                stress_comps = core.build_v2_components_from_payload(
                    [big_e1, big_e2],
                    content="상단 안내 문구",
                    file_filenames=["shot.png", "report.txt"],
                    action_row_dicts=big_rows,
                )
                self.assertLessEqual(core._count_v2_components(stress_comps), 40)
                stress_json = _json.dumps(stress_comps, ensure_ascii=False)
                self.assertIn("attachment://shot.png", stress_json)
                self.assertIn("attachment://report.txt", stress_json)
                def _walk_td(nodes):
                    for n in (nodes or []):
                        if isinstance(n, dict):
                            if n.get("type") == 10:
                                yield n.get("content", "")
                            yield from _walk_td(n.get("components"))
                            if isinstance(n.get("accessory"), dict):
                                yield from _walk_td([n["accessory"]])
                td_list = list(_walk_td(stress_comps))
                self.assertTrue(all(str(t).strip() != "" for t in td_list))
                self.assertLessEqual(sum(len(str(t)) for t in td_list), 3900)

                # 5) Every registered SafeView bound with a sample embed serializes valid V2 (<=40 components)
                sample_emb = discord.Embed(title="검증 카드", description="모든 뷰 V2 직렬화 테스트", color=0x38BDF8)
                sample_emb.add_field(name="항목", value="내용")
                sample_emb.set_footer(text="푸터 텍스트")
                checked_views = 0
                for v_name, v_cls in sorted(core.SAFE_VIEW_REGISTRY.items()):
                    if not isinstance(v_cls, type) or not issubclass(v_cls, core.SafeView) or v_cls is core.SafeView:
                        continue
                    v_inst = core.reconstruct_safe_view(v_cls, types.SimpleNamespace(
                        user=types.SimpleNamespace(id=101, display_name="테스터", name="tester", mention="<@101>", display_avatar=types.SimpleNamespace(url="https://cdn.discordapp.com/embed/avatars/0.png")),
                        guild=guild,
                        guild_id=100,
                        channel=v2_ch,
                        channel_id=555,
                        client=MagicMock(),
                        message=None,
                        data={},
                    ))
                    if v_inst is None:
                        continue
                    v_inst.bind_v2_payload(embeds=[sample_emb])
                    self.assertTrue(v_inst.has_components_v2(), f"{v_name}: missing V2 flag")
                    v_comps = v_inst.to_components()
                    self.assertLessEqual(core._count_v2_components(v_comps), 40, f"{v_name}: >40 V2 components")
                    checked_views += 1
                self.assertGreater(checked_views, 150)

                # 6) _V2CompatMessageProxy round-trip restoration on V2 messages
                dd_orig = dday_cog.DDayListBoardView(MagicMock(), types.SimpleNamespace(id=101, display_name="테스터"), {}, guild)
                dd_orig.filter_mode = "urgent"
                dd_orig.sort_mode = "percent"
                dd_v2_comps = core.build_v2_components_from_payload(
                    [discord.Embed(title="📅 D-Day 보드", description="테스트").set_footer(text="7일 이내 임박만 · 진행률 높은순")],
                    action_row_dicts=dd_orig.to_components(),
                )
                dd_v2_msg = types.SimpleNamespace(
                    id=9001, embeds=[], components=dd_v2_comps,
                    flags=types.SimpleNamespace(components_v2=True),
                    interaction_metadata=types.SimpleNamespace(user=types.SimpleNamespace(id=101, display_name="테스터")),
                )
                dd_rest = core.reconstruct_safe_view(
                    dday_cog.DDayListBoardView,
                    types.SimpleNamespace(
                        user=types.SimpleNamespace(id=101, display_name="테스터"),
                        guild=guild, guild_id=100, channel=v2_ch, channel_id=555,
                        client=MagicMock(), message=dd_v2_msg, data={},
                    ),
                )
                self.assertEqual(dd_rest.filter_mode, "urgent")
                self.assertEqual(dd_rest.sort_mode, "percent")

                sr_v2_comps = core.build_v2_components_from_payload(
                    [discord.Embed(title="🔍 기능 검색 결과: 출석 (2건)", description="검색 결과")],
                )
                sr_v2_msg = types.SimpleNamespace(
                    id=9002, embeds=[], components=sr_v2_comps,
                    flags=types.SimpleNamespace(components_v2=True),
                )
                sr_view = dash_cog.DashboardSearchResultView(
                    parent_view=dash_cog.MasterDashboardView(bot=MagicMock(), user=types.SimpleNamespace(id=101, display_name="테스터"), guild=guild, data={}),
                    keyword="",
                    matches=[],
                )
                sr_view._restore_from_message(core.wrap_v2_compat_interaction(types.SimpleNamespace(message=sr_v2_msg)))
                self.assertEqual(sr_view.keyword, "출석")

                # 7) V1->V2 edit transition clears legacy content/embeds, V2->V2 omits them, plain text view=None wraps cleanly
                legacy_v1_msg = types.SimpleNamespace(id=9100, content="old", embeds=[discord.Embed(title="old")], flags=types.SimpleNamespace(components_v2=False))
                tr_kw = core.build_v2_edit_kwargs(embed=discord.Embed(title="new"), existing_msg=legacy_v1_msg)
                self.assertIsNone(tr_kw["content"])
                self.assertEqual(tr_kw["embeds"], [])
                self.assertTrue(core.is_layout_view(tr_kw["view"]))

                already_v2_msg = types.SimpleNamespace(id=9101, content="", embeds=[], flags=types.SimpleNamespace(components_v2=True))
                keep_kw = core.build_v2_edit_kwargs(embed=discord.Embed(title="new2"), existing_msg=already_v2_msg)
                self.assertNotIn("content", keep_kw)
                self.assertNotIn("embeds", keep_kw)
                self.assertTrue(core.is_layout_view(keep_kw["view"]))

                done_kw = core.build_v2_edit_kwargs(content="완료", view=None, existing_msg=already_v2_msg)
                self.assertTrue(core.is_layout_view(done_kw["view"]))
                self.assertFalse(done_kw["view"].is_dispatchable())
                self.assertIn("완료", core.extract_message_text(types.SimpleNamespace(embeds=[], components=done_kw["view"].to_components())))

                # 8) Bottom ActionRow button UX (zero top Section buttons) on RecruitLobbyView & PostedBirthdayBoardView
                def _has_section_btn(nodes):
                    for n in (nodes or []):
                        if not isinstance(n, dict):
                            continue
                        acc = n.get("accessory")
                        if n.get("type") == 9 and isinstance(acc, dict) and acc.get("type") in (2, 25):
                            return True
                        if isinstance(n.get("components"), list) and _has_section_btn(n["components"]):
                            return True
                    return False

                def _bottom_action_row_btns(comps):
                    return [
                        b
                        for k in comps[0]["components"]
                        if isinstance(k, dict) and k.get("type") == 1
                        for b in (k.get("components") or [])
                        if isinstance(b, dict) and b.get("type") == 2
                    ]

                rl_v = stats_cog.RecruitLobbyView(game="프로세카", capacity=5, goal="자유")
                rl_v.bind_v2_payload(embeds=[rl_v.build_embed()])
                rl_comps = rl_v.to_components()
                self.assertFalse(_has_section_btn(rl_comps))
                self.assertEqual(rl_comps[0]["components"][-1]["type"], 1)
                self.assertTrue(any(b.get("custom_id") == rl_v.join_btn.custom_id for b in _bottom_action_row_btns(rl_comps)))

                pb_v = dday_cog.PostedBirthdayBoardView()
                pb_v.bind_v2_payload(embeds=[discord.Embed(title="🎂 생일 게시판", description="등록해 보세요!")])
                pb_comps = pb_v.to_components()
                self.assertFalse(_has_section_btn(pb_comps))
                self.assertEqual(pb_comps[0]["components"][-1]["type"], 1)
                self.assertTrue(any(b.get("label") == "🎂 내 생일 등록" for b in _bottom_action_row_btns(pb_comps)))

            asyncio.run(_run())
        finally:
            cleanup()

    def test_components_v2_all_features_ux_upgrades(self):
        """전 기능 Components V2 가독성(H3 필드·썸네일 분리)·Hero CTA Section·Modal V2 안내/설명을 검증합니다."""
        import types
        from unittest.mock import MagicMock
        import discord
        import core
        from cogs import (
            community as comm_cog,
            dashboard as dash_cog,
            dday as dday_cog,
            economy as econ_cog,
            emoji_upscale as emo_cog,
            fishing as fish_cog,
            gacha as gacha_cog,
            genshin as gen_cog,
            help as help_cog,
            hsr as hsr_cog,
            life as life_cog,
            logger as log_cog,
            music as music_cog,
            other_life as ol_cog,
            roles as roles_cog,
            routine as rout_cog,
            stats as stats_cog,
            tickets as tkt_cog,
        )

        # 1) H3 field headers + smart Thumbnail Section splitting + compat embed round-trip
        long_desc = "첫 번째 핵심 요약 줄입니다.\n" + "\n".join(
            [f"• 세부 안내 항목 {i}: 가독성을 높이는 본문 설명" for i in range(1, 6)]
        )
        rich_emb = discord.Embed(title="🌟 종합 보드", description=long_desc, color=0x38BDF8)
        rich_emb.set_author(name="NOROSI STUDIO")
        rich_emb.set_thumbnail(url="https://cdn.discordapp.com/embed/avatars/1.png")
        rich_emb.add_field(name="**📊 현황 요약**", value="채팅 120회 · 음성 45분", inline=True)
        rich_emb.add_field(name="🏆 순위", value="서버 1위", inline=True)
        rich_emb.set_footer(text="실시간 갱신")

        v2_rich = core.build_v2_components_from_payload([rich_emb])
        self.assertEqual(v2_rich[0]["type"], 17)
        c_kids = v2_rich[0]["components"]
        # First child is Section(type 9) with Thumbnail(type 11) and concise header (author + title + lead)
        self.assertEqual(c_kids[0]["type"], 9)
        self.assertEqual(c_kids[0]["accessory"]["type"], 11)
        sec_text = c_kids[0]["components"][0]["content"]
        self.assertIn("-# NOROSI STUDIO", sec_text)
        self.assertIn("## 🌟 종합 보드", sec_text)
        self.assertNotIn("세부 안내 항목 5", sec_text)
        # Remaining body separated below a spacer and fields rendered with H3 headings (no double bold)
        all_texts = [
            n["content"] for n in c_kids if isinstance(n, dict) and n.get("type") == 10
        ]
        joined = "\n".join(all_texts)
        self.assertIn("세부 안내 항목 5", joined)
        self.assertIn("### 📊 현황 요약", joined)
        self.assertNotIn("### **📊 현황 요약**", joined)
        self.assertIn("### 🏆 순위", joined)

        # Compat reconstruction restores title (skipping -# author kicker) and H3 fields
        recon = core.reconstruct_compat_embed_from_v2(
            types.SimpleNamespace(embeds=[], components=v2_rich, flags=types.SimpleNamespace(components_v2=True))
        )
        self.assertIsNotNone(recon)
        self.assertEqual(recon.title, "🌟 종합 보드")
        field_names = [f.name for f in recon.fields]
        self.assertIn("📊 현황 요약", field_names)
        self.assertIn("🏆 순위", field_names)

        # 2) Hero CTA Section(type 9) + Button Accessory(type 2) across all 18 cogs (zero duplicate custom_ids)
        def _collect_btn_cids(nodes):
            out = []
            for n in (nodes or []):
                if not isinstance(n, dict):
                    continue
                if n.get("type") in (2, 26) and n.get("custom_id"):
                    out.append(n["custom_id"])
                if n.get("type") == 25 and isinstance(n.get("groups"), list):
                    for grp in n["groups"]:
                        if isinstance(grp, dict) and isinstance(grp.get("components"), list):
                            out.extend(_collect_btn_cids(grp["components"]))
                if isinstance(n.get("accessory"), dict):
                    out.extend(_collect_btn_cids([n["accessory"]]))
                if isinstance(n.get("components"), list):
                    out.extend(_collect_btn_cids(n["components"]))
            return out

        def _has_hero_button_section(nodes):
            for n in (nodes or []):
                if not isinstance(n, dict):
                    continue
                if n.get("type") == 9 and isinstance(n.get("accessory"), dict) and n["accessory"].get("type") in (2, 25):
                    return True
                if isinstance(n.get("components"), list) and _has_hero_button_section(n["components"]):
                    return True
            return False

        def _collect_action_row_btn_cids(nodes):
            out = []
            for n in (nodes or []):
                if not isinstance(n, dict):
                    continue
                if n.get("type") == 1:
                    for b in (n.get("components") or []):
                        if isinstance(b, dict) and b.get("type") == 2 and b.get("custom_id"):
                            out.append(b["custom_id"])
                elif isinstance(n.get("components"), list):
                    out.extend(_collect_action_row_btn_cids(n["components"]))
            return out

        hero_view_classes = [
            comm_cog.RelayNovelView,
            dash_cog.MasterDashboardView,
            dday_cog.DDayListBoardView,
            econ_cog.LotteryStudioView,
            emo_cog.EmojiUpscaleConfigView,
            fish_cog.FishingQuestView,
            gacha_cog.EventInfoView,
            gen_cog.GenshinPartyView,
            help_cog.HelpCategoryView,
            hsr_cog.HSRPartyView,
            life_cog.LifeDashboardView,
            log_cog.ServerLogHubView,
            music_cog.MusicScheduleHubView,
            ol_cog.OtherLifeRankingView,
            roles_cog.AutoRoleConfigView,
            rout_cog.DailyRoutineHubView,
            stats_cog.ServerStatsDashboardView,
            tkt_cog.TicketConfigRoleView,
        ]
        # Verify all 18 cogs declare _v2_hero_cta and promote cleanly without button loss/duplication
        sample_guild = types.SimpleNamespace(id=777, name="V2서버", icon=None, roles=[], channels=[], text_channels=[], voice_channels=[], categories=[], members=[], get_channel=lambda _cid: None, get_role=lambda _rid: None)
        sample_user = types.SimpleNamespace(id=888, display_name="테스터", name="tester", mention="<@888>", display_avatar=types.SimpleNamespace(url="https://cdn.discordapp.com/embed/avatars/0.png"))
        sample_ch = types.SimpleNamespace(id=999, name="일반", mention="<#999>", guild=sample_guild)
        sample_inter = types.SimpleNamespace(
            user=sample_user, guild=sample_guild, guild_id=777, channel=sample_ch, channel_id=999,
            client=MagicMock(), message=None, data={},
        )
        plain_emb = discord.Embed(title="✨ 기능 패널", description="핵심 요약 설명입니다.\n두 번째 안내 줄입니다.", color=0x5865F2)
        plain_emb.add_field(name="항목", value="값")

        async def _check_views_and_modals():
            for v_cls in hero_view_classes:
                hero_attrs = tuple(getattr(v_cls, "_v2_hero_cta", ()) or ())
                self.assertTrue(
                    bool(hero_attrs),
                    f"{v_cls.__name__} missing _v2_hero_cta",
                )
                v_inst = core.reconstruct_safe_view(v_cls, sample_inter)
                self.assertIsNotNone(v_inst, f"Failed to reconstruct {v_cls.__name__}")
                raw_cids = _collect_btn_cids(discord.ui.View.to_components(v_inst))
                v_inst.bind_v2_payload(embeds=[plain_emb])
                v2_comps = v_inst.to_components()
                self.assertLessEqual(core._count_v2_components(v2_comps), 40, f"{v_cls.__name__} exceeded 40 components")
                v2_cids = _collect_btn_cids(v2_comps)
                self.assertEqual(len(v2_cids), len(set(v2_cids)), f"{v_cls.__name__} duplicate custom_ids")
                self.assertEqual(set(v2_cids), set(raw_cids), f"{v_cls.__name__} button mismatch")
                self.assertFalse(_has_hero_button_section(v2_comps), f"{v_cls.__name__} must not place buttons/overflow in top Section")
                row_cids = set(_collect_action_row_btn_cids(v2_comps))
                resolved_hero_cids = {
                    str(getattr(getattr(v_inst, h, None), "custom_id", "") or "")
                    for h in hero_attrs
                } - {""}
                hero_matched = [
                    c for c in row_cids
                    if c in resolved_hero_cids or any(c == h or c.endswith(f":{h}") for h in hero_attrs)
                ]
                self.assertTrue(hero_matched, f"{v_cls.__name__} Hero CTA {hero_attrs} ({resolved_hero_cids}) missing from bottom ActionRow (got {row_cids})")

            # Thumbnail stays on header Section (type 11) while all buttons live in bottom ActionRows (zero top buttons)
            v_thumb = help_cog.HelpCategoryView(sample_user)
            v_thumb.bind_v2_payload(embeds=[rich_emb])
            vt_comps = v_thumb.to_components()
            self.assertEqual(vt_comps[0]["components"][0]["type"], 9)
            self.assertEqual(vt_comps[0]["components"][0]["accessory"]["type"], 11)
            self.assertFalse(_has_hero_button_section(vt_comps))

            # 3) Modal V2 _modal_intro (type 10) + _modal_field_descriptions (type 18 description) & 5-component cap
            m_help = help_cog.HelpSearchModal(v_thumb)
            m_help_comps = m_help.to_components()
            self.assertEqual(m_help_comps[0]["type"], 10)
            self.assertIn("도움말", m_help_comps[0]["content"])
            self.assertEqual(m_help_comps[1]["type"], 18)
            self.assertTrue(bool(m_help_comps[1].get("description")))
            self.assertLessEqual(len(m_help_comps[1]["description"]), 100)

            m_5 = comm_cog.WelcomeBannerCardModal(MagicMock())
            m_5_comps = m_5.to_components()
            self.assertEqual(len(m_5_comps), 5)
            self.assertTrue(all(c["type"] == 18 and bool(c.get("description")) for c in m_5_comps))

        asyncio.run(_check_views_and_modals())

    def test_owner_web_dashboard_api_auth_and_responsive_assets(self):
        import asyncio
        import json
        import os
        import pathlib
        import types
        from unittest.mock import MagicMock

        import bot as bot_mod
        import core

        # 1) Static responsive dashboard assets exist with viewport & breakpoints
        root = pathlib.Path(__file__).resolve().parent.parent
        html_path = root / "web" / "index.html"
        css_path = root / "web" / "styles.css"
        js_path = root / "web" / "app.js"
        self.assertTrue(html_path.is_file())
        self.assertTrue(css_path.is_file())
        self.assertTrue(js_path.is_file())

        html_src = html_path.read_text(encoding="utf-8")
        css_src = css_path.read_text(encoding="utf-8")
        js_src = js_path.read_text(encoding="utf-8")
        self.assertIn('name="viewport"', html_src)
        self.assertIn("section-overview", html_src)
        self.assertIn("section-usage", html_src)
        self.assertIn("section-guilds", html_src)
        self.assertIn("section-health", html_src)
        self.assertIn("@media (max-width: 1023px)", css_src)
        self.assertIn("@media (max-width: 639px)", css_src)
        self.assertNotIn("innerHTML", js_src)

        cleanup = self._setup_temp_env()
        prev_tok = os.environ.get("OWNER_DASHBOARD_TOKEN")
        try:
            core.save_data(core.normalize_data({
                "guild_attendance": {
                    "100": {"1": {}, "2": {}},
                    "200": {"3": {}},
                },
                "guild_feature_toggles": {
                    "200": {"feat_fishing": False},
                },
                "user_profiles": {
                    "1": {"crystals": 500},
                },
            }))
            core.record_feature_usage("/출석체크", user_id=1)
            core.record_feature_usage("/설정", user_id=2)

            os.environ["OWNER_DASHBOARD_TOKEN"] = "secret_dash_token_12345"
            self.assertNotIn("secret_dash_token_12345", core.redact_secrets("leak secret_dash_token_12345 here"))
            core.record_runtime_error("web_test", RuntimeError("oops secret_dash_token_12345"))

            g1 = types.SimpleNamespace(
                id=100, name="알파서버", member_count=50, premium_tier=2,
                icon=types.SimpleNamespace(url="https://cdn.discordapp.com/icons/100/a.png"),
            )
            g2 = types.SimpleNamespace(
                id=200, name="베타서버", member_count=120, premium_tier=0, icon=None,
            )
            fake_bot = bot_mod.NorosiBot()
            fake_bot._connection = MagicMock(
                guilds=[g1, g2],
                user=types.SimpleNamespace(display_name="norosi", name="norosi", display_avatar=types.SimpleNamespace(url="https://cdn.discordapp.com/avatars/1/b.png")),
            )

            # 2) Telemetry builder payload structure, sorting, redaction
            payload = core.build_owner_web_dashboard_payload(
                core.load_data(),
                bot=fake_bot,
                bot_guilds=[g1, g2],
                version_sha="abc123456",
                version_title="테스트 버전",
            )
            self.assertEqual(payload["mode"], "live")
            self.assertTrue(payload["auth_required"])
            self.assertEqual(len(payload["usage"]["daily_series"]), 7)
            self.assertEqual(payload["guilds"][0]["id"], "100")  # attendance_users=2 > 1
            self.assertEqual(payload["guilds"][1]["disabled_features_count"], 1)
            self.assertEqual(payload["realtime"]["version_sha"], "abc1234")
            for err_item in payload["recent_errors"]:
                self.assertNotIn("secret_dash_token_12345", err_item["msg"])

            # 3) HTTP handlers: Accept negotiation, asset allowlist, fail-closed auth
            async def _run_http():
                # Plain health check for probes
                r_probe = await fake_bot.handle_health_check(types.SimpleNamespace(headers={"Accept": "*/*"}))
                self.assertEqual(r_probe.status, 200)
                self.assertIn("running", r_probe.text)

                # Browser HTML dashboard
                r_html = await fake_bot.handle_health_check(types.SimpleNamespace(headers={"Accept": "text/html,application/xhtml+xml"}))
                self.assertEqual(r_html.status, 200)
                self.assertEqual(r_html.content_type, "text/html")
                self.assertIn("노로시 봇 주인 대시보드", r_html.text)

                # Asset allowlist & path traversal rejection
                r_css = await fake_bot.handle_owner_dashboard_asset(types.SimpleNamespace(match_info={"filename": "styles.css"}))
                self.assertEqual(r_css.status, 200)
                self.assertEqual(r_css.content_type, "text/css")
                r_js = await fake_bot.handle_owner_dashboard_asset(types.SimpleNamespace(match_info={"filename": "app.js"}))
                self.assertEqual(r_js.status, 200)
                r_bad = await fake_bot.handle_owner_dashboard_asset(types.SimpleNamespace(match_info={"filename": "../bot.py"}))
                self.assertEqual(r_bad.status, 404)

                # API auth: 401 without token, 401 wrong token, 200 valid Bearer token
                r_unauth = await fake_bot.handle_owner_dashboard_api(types.SimpleNamespace(headers={}))
                self.assertEqual(r_unauth.status, 401)
                r_wrong = await fake_bot.handle_owner_dashboard_api(types.SimpleNamespace(headers={"Authorization": "Bearer wrong"}))
                self.assertEqual(r_wrong.status, 401)
                r_ok = await fake_bot.handle_owner_dashboard_api(types.SimpleNamespace(headers={"Authorization": "Bearer secret_dash_token_12345"}))
                self.assertEqual(r_ok.status, 200)
                parsed = json.loads(r_ok.text)
                self.assertEqual(parsed["mode"], "live")
                self.assertIn("daily_series", parsed["usage"])
                self.assertNotIn("secret_dash_token_12345", r_ok.text)

                # Open local mode when OWNER_DASHBOARD_TOKEN is empty
                os.environ["OWNER_DASHBOARD_TOKEN"] = ""
                r_open = await fake_bot.handle_owner_dashboard_api(types.SimpleNamespace(headers={}))
                self.assertEqual(r_open.status, 200)
                self.assertFalse(json.loads(r_open.text)["auth_required"])

            asyncio.run(_run_http())
        finally:
            if prev_tok is None:
                os.environ.pop("OWNER_DASHBOARD_TOKEN", None)
            else:
                os.environ["OWNER_DASHBOARD_TOKEN"] = prev_tok
            cleanup()

    def test_components_v2_collapsible_accordion_and_fallback(self):
        """Components V2 Collapsible(type 24) 자동 접기·아코디언·호환 복원·HTTP 400 폴백을 검증합니다."""
        import types
        from unittest.mock import AsyncMock, MagicMock
        import discord
        from cogs import help as help_cog, stats as stats_cog

        prev_enabled = core._V2_COLLAPSIBLE_API_ENABLED
        prev_until = core._V2_COLLAPSIBLE_DISABLED_UNTIL
        core._V2_COLLAPSIBLE_API_ENABLED = True
        core._V2_COLLAPSIBLE_DISABLED_UNTIL = 0.0
        try:
            # 1) build_v2_collapsible enforces plain text <=100, 1..10 items, no nested 17/24, strips custom emoji/colon
            raw_items = [
                {
                    "label": f"**섹션 {i}** <:gem:123456> `[코드]`: " + ("가" * 110),
                    "description": f"## 설명 {i} " + ("나" * 110),
                    "expanded": (i == 0),
                    "components": [
                        {"type": 10, "content": f"본문 {i}"},
                        {"type": 24, "items": []},  # nested collapsible must be filtered out
                        {"type": 17, "components": []},  # nested container must be filtered out
                    ],
                }
                for i in range(12)
            ]
            coll = core.build_v2_collapsible(raw_items)
            self.assertIsNotNone(coll)
            self.assertEqual(coll["type"], 24)
            self.assertEqual(len(coll["items"]), 10)
            self.assertTrue(coll["items"][0]["expanded"])
            self.assertFalse(coll["items"][1]["expanded"])
            for it in coll["items"]:
                self.assertLessEqual(len(it["label"]), 100)
                self.assertNotIn("**", it["label"])
                self.assertNotIn("`", it["label"])
                self.assertNotIn("<:gem:", it["label"])
                self.assertLessEqual(len(it.get("description", "")), 100)
                self.assertEqual([c["type"] for c in it["components"]], [10])

            # 2) Auto mode: short 2-field card stays open; dense 4-field card keeps #1 open & folds #2..#4
            short_emb = discord.Embed(title="간단 카드", description="요약")
            short_emb.add_field(name="항목 A", value="값 A")
            short_emb.add_field(name="항목 B", value="값 B")
            v2_short = core.build_v2_components_from_payload([short_emb])
            self.assertFalse(core.has_v2_collapsible(v2_short))

            dense_emb = discord.Embed(title="📊 종합 대시보드", description="전체 현황 요약", color=0x38BDF8)
            dense_emb.add_field(name="핵심 지표", value="채팅 500회 · 음성 3시간")
            dense_emb.add_field(name="채널별 상세", value="일반: 200회\n잡담: 150회\n게임: 150회")
            dense_emb.add_field(name="주간 추이", value="월 80 · 화 90 · 수 110 · 목 100 · 금 120")
            dense_emb.add_field(name="집계 안내", value="도배 방지 쿨다운이 적용됩니다.")
            v2_dense = core.build_v2_components_from_payload([dense_emb])
            self.assertTrue(core.has_v2_collapsible(v2_dense))
            self.assertLessEqual(core._count_v2_components(v2_dense), 40)
            c_kids = v2_dense[0]["components"]
            coll_nodes = [k for k in c_kids if isinstance(k, dict) and k.get("type") == 24]
            self.assertEqual(len(coll_nodes), 1)
            self.assertEqual(len(coll_nodes[0]["items"]), 3)
            self.assertEqual(coll_nodes[0]["items"][0]["label"], "채널별 상세")
            self.assertFalse(coll_nodes[0]["items"][0]["expanded"])
            self.assertTrue(bool(coll_nodes[0]["items"][0].get("description")))

            # 2b) Description-only markdown sections (### / standalone **제목**) fold properly too!
            desc_only_emb = discord.Embed(
                title="📜 서버 심층 활성도 리포트",
                description=(
                    "🏠 **서버 총원:** 120명\n"
                    "📢 **채널 구성:** 텍스트 15개 · 음성 5개\n\n"
                    "💬 **1. 채팅량 & 채널별 점유율:**\n"
                    "• 오늘 채팅: 420개\n• #일반 210개\n\n"
                    "🔊 **2. 음성 세션 실시간 데이터:**\n"
                    "• 통화 인원: 6명\n• #음성1 (6명)\n\n"
                    "📅 **3. 출석 마일스톤 현황:**\n"
                    "• 오늘 출석률: 55.0%\n• 연속 7일+: 12명"
                ),
            )
            v2_desc_only = core.build_v2_components_from_payload([desc_only_emb], collapsible_mode="all")
            self.assertTrue(core.has_v2_collapsible(v2_desc_only))
            self.assertLessEqual(core._count_v2_components(v2_desc_only), 40)
            d_coll = next(k for k in v2_desc_only[0]["components"] if k.get("type") == 24)
            self.assertEqual(len(d_coll["items"]), 3)
            self.assertEqual(d_coll["items"][0]["label"], "💬 1. 채팅량 & 채널별 점유율")
            # Lead intro stays visible above collapsible
            self.assertIn("서버 총원", v2_desc_only[0]["components"][0]["content"])

            # 2c) Busy 25-button dashboard (action_comp_est == 30) still preserves Collapsible within <=40 limit
            busy_rows = [
                {"type": 1, "components": [{"type": 2, "style": 2, "label": f"B{r}_{c}", "custom_id": f"b:{r}:{c}"} for c in range(5)]}
                for r in range(5)
            ]
            v2_busy = core.build_v2_components_from_payload([dense_emb], action_row_dicts=busy_rows, collapsible_mode="all")
            self.assertTrue(core.has_v2_collapsible(v2_busy))
            self.assertLessEqual(core._count_v2_components(v2_busy), 40)

            # Compat text extraction & embed reconstruction recover all folded fields
            compat_msg = types.SimpleNamespace(
                embeds=[], components=v2_dense, flags=types.SimpleNamespace(components_v2=True)
            )
            extracted = core.extract_message_text(compat_msg)
            self.assertIn("채널별 상세", extracted)
            self.assertIn("집계 안내", extracted)
            recon = core.reconstruct_compat_embed_from_v2(compat_msg)
            self.assertIsNotNone(recon)
            recon_names = [f.name for f in recon.fields]
            self.assertIn("핵심 지표", recon_names)
            self.assertIn("채널별 상세", recon_names)
            self.assertIn("집계 안내", recon_names)

            # 3) Accordion mode on HelpCategoryView & TermsPrivacyView (including real description-only ToS embed!)
            async def _check_views_and_fallback():
                sample_user = types.SimpleNamespace(id=123, display_name="테스터", name="tester")
                h_view = help_cog.HelpCategoryView(bot_instance=MagicMock(), author=sample_user)
                h_view.bind_v2_payload(embeds=[dense_emb])
                h_comps = h_view.to_components()
                self.assertTrue(core.has_v2_collapsible(h_comps))
                h_coll = next(k for k in h_comps[0]["components"] if k.get("type") == 24)
                self.assertEqual(len(h_coll["items"]), 4)
                self.assertTrue(h_coll["items"][0]["expanded"])
                self.assertFalse(h_coll["items"][1]["expanded"])

                t_view = stats_cog.TermsPrivacyView(tab="tos")
                t_view.bind_v2_payload(embeds=[t_view.build_embed()])
                t_comps = t_view.to_components()
                self.assertTrue(core.has_v2_collapsible(t_comps))

                # 4) HTTP 400/50035 graceful fallback flattens type 24 into H3 layout & engages cooldown ONLY on type-24 rejection
                sent_payloads = []

                async def _flaky_send(**kw):
                    comps = kw["view"].to_components()
                    sent_payloads.append(comps)
                    if core.has_v2_collapsible(comps):
                        resp = types.SimpleNamespace(status=400, reason="Bad Request")
                        raise discord.HTTPException(resp, {"code": 50035, "message": "Invalid component type 24"})
                    return types.SimpleNamespace(id=5555)

                ch_mock = types.SimpleNamespace(send=AsyncMock(side_effect=_flaky_send))
                res = await core.send_v2(ch_mock, embed=dense_emb)
                self.assertIsNotNone(res)
                self.assertEqual(len(sent_payloads), 2)
                self.assertTrue(core.has_v2_collapsible(sent_payloads[0]))
                self.assertFalse(core.has_v2_collapsible(sent_payloads[1]))
                self.assertFalse(core._is_v2_collapsible_enabled())

                # Unrelated 400 error (not mentioning type 24 / collapsible) must NOT trip global cooldown
                core._V2_COLLAPSIBLE_DISABLED_UNTIL = 0.0
                sent_other = []

                async def _other_400_send(**kw):
                    comps = kw["view"].to_components()
                    sent_other.append(comps)
                    if core.has_v2_collapsible(comps):
                        resp = types.SimpleNamespace(status=400, reason="Bad Request")
                        raise discord.HTTPException(resp, {"code": 50035, "message": "Invalid Form Body: attachment missing"})
                    return types.SimpleNamespace(id=6666)

                ch_other = types.SimpleNamespace(send=AsyncMock(side_effect=_other_400_send))
                await core.send_v2(ch_other, embed=dense_emb)
                self.assertEqual(len(sent_other), 2)
                self.assertTrue(core._is_v2_collapsible_enabled())

            asyncio.run(_check_views_and_fallback())
        finally:
            core._V2_COLLAPSIBLE_API_ENABLED = prev_enabled
            core._V2_COLLAPSIBLE_DISABLED_UNTIL = prev_until

    def test_audit_log_modernization_and_no_unknown_output(self):
        """Verify latest Discord audit log action IDs (up to 213+), clean fallbacks, diff formatting, and deduplication."""
        import asyncio
        import types
        from unittest.mock import AsyncMock
        from cogs import logger as logger_cog

        # 1. Numeric/unknown action resolution & Korean labels (never raw 'unknown_...')
        cases = {
            "unknown_130": ("soundboard_sound_create", "사운드보드"),
            "unknown_192": ("voice_channel_status_create", "음성 채널 상태"),
            "unknown_193": ("voice_channel_status_delete", "음성 채널 상태"),
            "unknown_200": ("guild_scheduled_event_exception_create", "반복 이벤트"),
            "unknown_210": ("guild_member_verification_update", "가입 심사"),
            "unknown_211": ("guild_profile_update", "서버 프로필"),
            "unknown_212": ("guild_migrate_pin_permission", "메시지 고정"),
            "unknown_213": ("guild_migrate_bypass_slowmode_permission", "슬로우 모드"),
        }
        for raw_name, (expected_key, expected_substr) in cases.items():
            expected_id = int(raw_name.split("_")[1])
            fake_action = types.SimpleNamespace(name=raw_name, value=expected_id)
            resolved_key, resolved_id = logger_cog.resolve_audit_log_action_key(fake_action)
            self.assertEqual(resolved_key, expected_key)
            self.assertEqual(resolved_id, expected_id)
            kr_label = logger_cog.format_audit_log_action_kr(fake_action)
            self.assertIn(expected_substr, kr_label)
            self.assertNotIn("unknown", kr_label.lower())

        # Future unknown ID must render clean Korean label with code number, never raw unknown_999
        future_action = types.SimpleNamespace(name="unknown_999", value=999)
        future_kr = logger_cog.format_audit_log_action_kr(future_action)
        self.assertIn("#999", future_kr)
        self.assertNotIn("unknown", future_kr.lower())

        # Channel type formatter handles numeric IDs and unknown types cleanly
        self.assertIn("포럼", logger_cog.format_channel_type_kr(types.SimpleNamespace(name="unknown_15", value=15)))
        self.assertIn("미디어", logger_cog.format_channel_type_kr(types.SimpleNamespace(name="unknown_16", value=16)))
        ch_future = logger_cog.format_channel_type_kr(types.SimpleNamespace(name="unknown_88", value=88))
        self.assertIn("#88", ch_future)
        self.assertNotIn("unknown", ch_future.lower())

        # 2. Diff formatter handles new attributes, _changes fallback, and unknown enum values
        fake_entry = types.SimpleNamespace(
            action=types.SimpleNamespace(name="unknown_211", value=211),
            before={
                "tag": "OLD",
                "brand_color_primary": 0x112233,
                "status": types.SimpleNamespace(name="unknown_42", value=42),
            },
            after={
                "tag": "NEW",
                "brand_color_primary": 0xAABBCC,
                "status": types.SimpleNamespace(name="active", value=2),
            },
            _changes=None,
        )
        diff_lines = logger_cog.format_audit_log_diff(fake_entry)
        self.assertIsInstance(diff_lines, list)
        diff_txt = "\n".join(diff_lines)
        self.assertIn("서버 태그", diff_txt)
        self.assertIn("#112233", diff_txt.lower())
        self.assertIn("#aabbcc", diff_txt.lower())
        self.assertIn("코드 #42", diff_txt)
        self.assertNotIn("unknown_", diff_txt.lower())

        raw_changes_entry = types.SimpleNamespace(
            action=types.SimpleNamespace(name="unknown_211", value=211),
            before=None,
            after=None,
            _changes=[{"key": "tag", "old_value": "ALPHA", "new_value": "BETA"}],
        )
        raw_diff_txt = "\n".join(logger_cog.format_audit_log_diff(raw_changes_entry))
        self.assertIn("ALPHA", raw_diff_txt)
        self.assertIn("BETA", raw_diff_txt)

        # 3. on_audit_log_entry_create deduplicates message_delete and formats voice_channel_status dict extra
        self.assertIn("message_delete", logger_cog.LoggerCog._DEDICATED_LISTENER_AUDIT_ACTIONS)
        self.assertIn("message_bulk_delete", logger_cog.LoggerCog._DEDICATED_LISTENER_AUDIT_ACTIONS)

        async def _check_listener():
            cog = logger_cog.LoggerCog(types.SimpleNamespace(user=types.SimpleNamespace(id=999)))
            fake_log_ch = types.SimpleNamespace(send=AsyncMock())
            cog._get_log_channel = lambda *a, **kw: fake_log_ch
            fake_vc = types.SimpleNamespace(id=555, name="수다방", mention="<#555>")
            fake_guild = types.SimpleNamespace(
                id=101,
                name="감사서버",
                get_channel=lambda cid: fake_vc if int(cid) == 555 else None,
                get_thread=lambda _cid: None,
                get_role=lambda _rid: None,
                get_member=lambda _uid: None,
                get_scheduled_event=lambda _eid: None,
            )
            fake_actor = types.SimpleNamespace(id=202, mention="<@202>", display_avatar=types.SimpleNamespace(url="https://example.com/a.png"))

            # Dedicated action -> skipped by generic audit listener
            del_entry = types.SimpleNamespace(
                guild=fake_guild,
                action=types.SimpleNamespace(name="message_delete", value=72),
                user=fake_actor,
                target=None,
                reason=None,
                extra=None,
                before=None,
                after=None,
                changes=None,
            )
            await cog.on_audit_log_entry_create(del_entry)
            fake_log_ch.send.assert_not_called()

            # Voice channel status update (192) with dict extra -> dispatched cleanly
            vc_status_entry = types.SimpleNamespace(
                guild=fake_guild,
                action=types.SimpleNamespace(name="unknown_192", value=192),
                user=fake_actor,
                target=None,
                _target_id=555,
                reason=None,
                extra={"status": "음악 감상 중", "channel_id": "555"},
                before=None,
                after=None,
                changes=None,
            )
            await cog.on_audit_log_entry_create(vc_status_entry)
            fake_log_ch.send.assert_awaited_once()
            sent_emb = fake_log_ch.send.call_args.kwargs["embed"]
            self.assertIn("음성 채널 상태", sent_emb.title or "")
            self.assertNotIn("unknown", (sent_emb.title or "").lower())
            self.assertIn("음악 감상 중", str(sent_emb.description or "") + " ".join(f.value for f in sent_emb.fields))

        asyncio.run(_check_listener())

    def test_music_stream_cache_eq_progress_and_live_queue(self):
        """Verify voice stream TTL cache, FFmpeg EQ/seek options, progress bar, live queue ops, and views."""
        import asyncio
        import time
        import types
        import core
        from cogs import music as music_cog

        # 1. Stream URL TTL cache put/get/invalidate & bypass_cache
        sample_track = {
            "id": "yt_abc123",
            "title": "밤을 달리다",
            "artist": "YOASOBI",
            "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        }
        core.invalidate_voice_stream_cache(sample_track)
        self.assertFalse(core.has_cached_voice_stream(sample_track))
        cache_key = core._voice_stream_cache_key(sample_track)
        self.assertTrue(bool(cache_key))
        core._put_cached_voice_stream(
            cache_key,
            {"stream_url": "https://cdn.example.com/audio.webm", "title": "밤을 달리다", "duration": 261, "http_headers": {}},
        )
        self.assertTrue(core.has_cached_voice_stream(sample_track))
        cached_hit, cached_err = core.resolve_voice_stream_sync(sample_track, bypass_cache=False)
        self.assertIsNone(cached_err)
        self.assertIsNotNone(cached_hit)
        self.assertTrue(cached_hit.get("_from_cache"))
        self.assertEqual(cached_hit.get("duration"), 261)
        core.invalidate_voice_stream_cache(sample_track)
        self.assertFalse(core.has_cached_voice_stream(sample_track))

        # 2. FFmpeg audio filter & seek option builder
        before_opts, after_opts = music_cog._build_ffmpeg_audio_options(
            speed=1.25,
            audio_filter="bass",
            seek_sec=42.5,
            user_agent="Mozilla/5.0 Test",
        )
        self.assertIn("-ss 42", before_opts)
        self.assertIn("-user_agent", before_opts)
        self.assertIn("atempo=1.25", after_opts)
        self.assertIn("bass=g=6", after_opts)
        self.assertIn("-filter:a", after_opts)

        # 3. Progress bar formatting
        bar_play = music_cog._build_progress_bar(90.0, 180.0, is_paused=False)
        self.assertIn("01:30", bar_play)
        self.assertIn("03:00", bar_play)
        self.assertIn("50%", bar_play)
        bar_pause = music_cog._build_progress_bar(30.0, 0.0, is_paused=True)
        self.assertIn("⏸️", bar_pause)
        self.assertIn("00:30", bar_pause)

        # 4 & 5. GuildVoicePlaylistPlayer async live queue operations, elapsed time & views
        async def _check_music_player_and_views():
            fake_guild = types.SimpleNamespace(id=998877, name="음악서버", voice_client=None)
            fake_bot = types.SimpleNamespace(loop=None)
            player = music_cog.GuildVoicePlaylistPlayer(fake_bot, fake_guild)
            t1 = {"id": "t1", "title": "Track One", "artist": "Artist A", "url": "https://youtu.be/11111111111", "duration": 200}
            t2 = {"id": "t2", "title": "Track Two", "artist": "Artist B", "url": "https://youtu.be/22222222222", "duration": 180}
            t3 = {"id": "t3", "title": "Track Three", "artist": "Artist C", "url": "https://youtu.be/33333333333", "duration": 240}
            t2_dup = {"id": "t2_dup", "title": "Track Two", "artist": "Artist B", "url": "https://youtu.be/22222222222", "duration": 180}

            added, total = await player.enqueue_tracks([t1, t2], play_next=False)
            self.assertEqual((added, total), (2, 2))
            added_next, total_next = await player.enqueue_tracks([t3], play_next=True)
            self.assertEqual((added_next, total_next), (1, 3))
            # t3 inserted right after current_index (0)
            self.assertEqual([t["title"] for t in player.tracks], ["Track One", "Track Three", "Track Two"])

            # Promote Track Two (idx 2) to next (idx 1)
            moved_item = await player.move_track_next(2)
            self.assertIsNotNone(moved_item)
            self.assertEqual(moved_item["title"], "Track Two")
            self.assertEqual(player.tracks[1]["title"], "Track Two")

            # Deduplicate queue
            await player.enqueue_tracks([t2_dup], play_next=False)
            removed_dups = await player.deduplicate_queue()
            self.assertEqual(removed_dups, 1)
            self.assertEqual(len(player.tracks), 3)

            # Remove track at idx 2
            removed_item = await player.remove_track(2)
            self.assertIsNotNone(removed_item)
            self.assertEqual(len(player.tracks), 2)

            # Elapsed time accounts for seek offset & pause
            now_t = time.time()
            player.is_playing_flag = True
            player.is_paused_flag = True
            player.track_started_at = now_t - 25.0
            player._track_seek_offset = 10.0
            player._paused_at = now_t - 5.0
            player.current_stream_meta = {"duration": 200, "title": "Track One"}
            elapsed = player.get_elapsed_seconds()
            self.assertGreaterEqual(elapsed, 29)
            self.assertLessEqual(elapsed, 31)

            fake_guild.voice_client = types.SimpleNamespace(
                is_connected=lambda: True,
                is_playing=lambda: False,
                is_paused=lambda: True,
                channel=types.SimpleNamespace(name="음악감상방", mention="<#777>"),
            )
            ctrl_view = music_cog.VoicePlayerControlView(player)
            ctrl_emb = ctrl_view.build_embed()
            self.assertIn("Track One", (ctrl_emb.title or "") + (ctrl_emb.description or ""))
            self.assertIn("03:20", ctrl_emb.description or "")

            # Worst-case dynamic state mobile row width check
            player.is_paused_flag = True
            player.loop_mode = "off"
            player.playback_speed = 1.25
            player.audio_filter = "nightcore"
            player.sleep_until_ts = time.time() + 3600
            player.stay_247 = True
            player.deaf_mode = False
            worst_ctrl_view = music_cog.VoicePlayerControlView(player)
            worst_rows = worst_ctrl_view.to_components()
            self.assertLessEqual(len(worst_rows), 5)
            for row_idx, rdict in enumerate(worst_rows):
                est_px = core.estimate_mobile_row_px(rdict)
                self.assertLessEqual(
                    est_px,
                    385.0,
                    f"VoicePlayerControlView worst-case row {row_idx}: {est_px:.1f}px > 385px",
                )

            q_view = music_cog.VoiceQueueView(player, page=0)
            q_emb = q_view.build_embed()
            self.assertIn("실시간 대기열", q_emb.title or "")
            self.assertIn("Track Two", q_emb.description or "")

            empty_q_view = music_cog.VoiceQueueView(player=None, page=0)
            self.assertIn("등록된 곡이 없습니다", empty_q_view.build_embed().description or "")

            # 6. Real-time live autoplay remote ticker, live countdown <t:...:R>, and clean shutdown
            player.is_paused_flag = False
            player._paused_at = 0.0
            player.playback_speed = 1.25
            rem_wall = player.get_remaining_wall_seconds()
            self.assertIsNotNone(rem_wall)
            self.assertGreater(rem_wall, 0)
            live_emb = music_cog.VoicePlayerControlView(player).build_embed()
            self.assertIn("🟢 **실시간 재생 중**", live_emb.description or "")
            self.assertIn(":R>", live_emb.description or "")
            self.assertIn("실시간 자동갱신", live_emb.footer.text or "")

            # Background live ticker invokes core.edit_v2 automatically and stops cleanly when cleared
            from unittest.mock import AsyncMock, patch
            orig_iv = music_cog.LIVE_PANEL_REFRESH_INTERVAL_SEC
            orig_gap = music_cog.LIVE_PANEL_MIN_GAP_SEC
            try:
                music_cog.LIVE_PANEL_REFRESH_INTERVAL_SEC = 0.02
                music_cog.LIVE_PANEL_MIN_GAP_SEC = 0.0
                fake_msg = types.SimpleNamespace(id=445566)
                with patch.object(core, "edit_v2", new=AsyncMock()) as edit_mock:
                    player.control_message = fake_msg
                    self.assertIsNotNone(player._live_panel_task)
                    self.assertFalse(player._live_panel_task.done())
                    await asyncio.sleep(0.07)
                    self.assertGreaterEqual(edit_mock.await_count, 1)
                    player.control_message = None
                    await asyncio.sleep(0.02)
                    self.assertIsNone(player._live_panel_task)
            finally:
                music_cog.LIVE_PANEL_REFRESH_INTERVAL_SEC = orig_iv
                music_cog.LIVE_PANEL_MIN_GAP_SEC = orig_gap

        asyncio.run(_check_music_player_and_views())

    def test_music_voice_play_race_and_already_playing_recovery(self):
        """Verify concurrent start_playlist calls, slow AudioPlayer stop teardown,
        transient Already-playing ClientException retry, and JitterFreeAudioBuffer instant wake-up."""
        import asyncio
        import threading
        import time
        import types
        from unittest.mock import patch
        import discord
        import core
        from cogs import music as music_cog

        # 1. JitterFreeAudioBuffer.cleanup() must wake blocked read() immediately (<< 200ms)
        release_evt = threading.Event()

        class _SlowRawSource:
            def __init__(self):
                self.cleaned = False

            def read(self):
                release_evt.wait(timeout=1.0)
                return b""

            def cleanup(self):
                self.cleaned = True
                release_evt.set()

        raw_src = _SlowRawSource()
        buf = music_cog.JitterFreeAudioBuffer(raw_src, prefetch_frames=5, max_frames=20)
        read_done = {}

        def _reader():
            t0 = time.monotonic()
            read_done["data"] = buf.read()
            read_done["dt"] = time.monotonic() - t0

        rt = threading.Thread(target=_reader, daemon=True)
        rt.start()
        time.sleep(0.03)
        buf.cleanup()
        rt.join(timeout=0.5)
        self.assertFalse(rt.is_alive())
        self.assertEqual(read_done.get("data"), b"")
        self.assertLess(read_done.get("dt", 1.0), 0.18)
        self.assertTrue(raw_src.cleaned)

        # 2. GuildVoicePlaylistPlayer concurrent start_playlist + slow vc.stop() + retry recovery
        async def _check_race_safety():
            loop = asyncio.get_running_loop()

            class _FakePlayerThread:
                def __init__(self):
                    self._alive = True

                def is_alive(self):
                    return self._alive

            class _FakeSource:
                def __init__(self, *args, **kwargs):
                    self.cleaned = False

                def cleanup(self):
                    self.cleaned = True

            class _FakeVoiceClient:
                def __init__(self):
                    self.connected = True
                    self.playing = True
                    self.paused = False
                    self._player = _FakePlayerThread()
                    self.stop_calls = 0
                    self.play_calls = 0
                    self.fail_first_play_with_already = True
                    self.channel = types.SimpleNamespace(id=777, name="음악방", mention="<#777>")
                    self.ws = None

                def is_connected(self):
                    return self.connected

                def is_playing(self):
                    return self.playing

                def is_paused(self):
                    return self.paused

                def stop(self):
                    self.stop_calls += 1
                    # Simulate slow AudioPlayer teardown taking ~120ms after stop()
                    def _finish_stop():
                        self.playing = False
                        self.paused = False
                        if self._player is not None:
                            self._player._alive = False
                            self._player = None

                    loop.call_later(0.12, _finish_stop)

                def play(self, source, after=None):
                    if self.playing or (self._player is not None and self._player.is_alive()):
                        raise discord.ClientException("Already playing audio.")
                    if self.fail_first_play_with_already:
                        self.fail_first_play_with_already = False
                        self.playing = True
                        self._player = _FakePlayerThread()
                        raise discord.ClientException("Already playing audio.")
                    self.play_calls += 1
                    self.playing = True
                    self._player = _FakePlayerThread()

            fake_vc = _FakeVoiceClient()
            fake_guild = types.SimpleNamespace(id=556677, name="레이스서버", voice_client=fake_vc)
            fake_bot = types.SimpleNamespace(loop=loop)
            player = music_cog.GuildVoicePlaylistPlayer(fake_bot, fake_guild)

            async def _fake_ensure_connected(vc_ch, self_deaf=True):
                await asyncio.sleep(0.02)
                return True, "연결 성공"

            async def _fake_resolve(track, bypass_cache=False):
                await asyncio.sleep(0.03)
                return {"stream_url": "https://cdn.example.com/test.webm", "title": track["title"], "duration": 120}, None

            owner = types.SimpleNamespace(id=42, display_name="테스터", name="테스터")
            pl_a = {
                "id": "pl_a",
                "name": "플리A",
                "emoji": "🎵",
                "platform": "YouTube",
                "tracks": [{"id": "a1", "title": "Song A", "artist": "Art A", "url": "https://youtu.be/aaaaaaaaaaa"}],
            }
            pl_b = {
                "id": "pl_b",
                "name": "플리B",
                "emoji": "🎶",
                "platform": "YouTube",
                "tracks": [{"id": "b1", "title": "Song B", "artist": "Art B", "url": "https://youtu.be/bbbbbbbbbbb"}],
            }

            with (
                patch.object(player, "ensure_connected", side_effect=_fake_ensure_connected),
                patch.object(core, "resolve_voice_stream", side_effect=_fake_resolve),
                patch.object(core, "is_safe_external_url", return_value=True),
                patch.object(core, "get_ffmpeg_executable", return_value="ffmpeg"),
                patch.object(core, "ensure_opus_loaded", return_value=True),
                patch.object(discord, "FFmpegPCMAudio", side_effect=_FakeSource),
                patch.object(discord, "PCMVolumeTransformer", side_effect=lambda src, volume=1.0: src),
                patch.object(music_cog, "JitterFreeAudioBuffer", side_effect=lambda src, **kw: src),
            ):
                # Fire two overlapping start_playlist calls simultaneously (simulates button double-click)
                res_a, res_b = await asyncio.gather(
                    player.start_playlist(fake_vc.channel, None, owner, pl_a, start_index=0),
                    player.start_playlist(fake_vc.channel, None, owner, pl_b, start_index=0),
                )
                self.assertTrue(res_a[0])
                self.assertTrue(res_b[0])
                self.assertGreaterEqual(fake_vc.stop_calls, 2)
                self.assertGreaterEqual(fake_vc.play_calls, 1)
                self.assertTrue(fake_vc.is_playing())
                self.assertEqual(player.playlist_id, "pl_b")

                # Clean up any background tasks created by playback
                player._cancel_prefetch()
                player._cancel_live_panel_task()

        asyncio.run(_check_race_safety())

    def test_safe_send_modal_and_interaction_check_fast_path(self):
        """Verify core.safe_send_modal handles 10062/40060 safely, re-raises real errors,
        SafeView.interaction_check avoids unnecessary async owner calls on normal clicks,
        and SafeView/SafeModal on_error suppresses expired 10062 without wasted followups."""
        import asyncio
        import types
        from unittest.mock import AsyncMock, patch
        import discord
        import core

        async def _check():
            class _FakeHTTP(discord.NotFound):
                def __init__(self, code):
                    Exception.__init__(self, f"err {code}")
                    self.code = code

            class _DummyModal(core.SafeModal, title="테스트 모달"):
                pass

            # 1) safe_send_modal catches 10062 and marks _norosi_expired_10062
            inter_10062 = types.SimpleNamespace(
                response=types.SimpleNamespace(
                    is_done=lambda: False,
                    send_modal=AsyncMock(side_effect=_FakeHTTP(10062)),
                )
            )
            ok_10062 = await core.safe_send_modal(inter_10062, _DummyModal())
            self.assertFalse(ok_10062)
            self.assertTrue(getattr(inter_10062, "_norosi_expired_10062", False))

            # 2) safe_send_modal catches 40060 without raising
            inter_40060 = types.SimpleNamespace(
                response=types.SimpleNamespace(
                    is_done=lambda: False,
                    send_modal=AsyncMock(side_effect=_FakeHTTP(40060)),
                )
            )
            self.assertFalse(await core.safe_send_modal(inter_40060, _DummyModal()))

            # 3) safe_send_modal re-raises genuine schema errors (e.g. 50035)
            inter_50035 = types.SimpleNamespace(
                response=types.SimpleNamespace(
                    is_done=lambda: False,
                    send_modal=AsyncMock(side_effect=_FakeHTTP(50035)),
                )
            )
            with self.assertRaises(discord.HTTPException):
                await core.safe_send_modal(inter_50035, _DummyModal())

            # 4) SafeView.interaction_check fast path skips is_bot_owner_interaction when no block flags are active
            class _FastView(core.SafeView):
                pass

            v = _FastView()
            normal_inter = types.SimpleNamespace(
                user=types.SimpleNamespace(id=123456),
                guild_id=987654,
                guild=types.SimpleNamespace(id=987654),
                message=None,
                client=types.SimpleNamespace(_hot_reload_in_progress=False),
            )
            with (
                patch.object(core, "is_user_blacklisted", return_value=False),
                patch.object(core, "is_guild_blacklisted", return_value=False),
                patch.object(core, "get_maintenance_mode", return_value={"enabled": False}),
                patch.object(core, "is_bot_owner_interaction", new=AsyncMock(return_value=False)) as owner_mock,
            ):
                self.assertTrue(await v.interaction_check(normal_inter))
                owner_mock.assert_not_awaited()

            # 5) SafeView.on_error suppresses 10062 without calling safe_send_response
            with patch.object(core, "safe_send_response", new=AsyncMock()) as send_mock:
                err_inter = types.SimpleNamespace()
                await v.on_error(err_inter, _FakeHTTP(10062), types.SimpleNamespace(custom_id="test_btn", label="곡추가"))
                self.assertTrue(getattr(err_inter, "_norosi_expired_10062", False))
                send_mock.assert_not_awaited()

        asyncio.run(_check())

    def test_attendance_illustration_quote_and_source_consistency(self):
        """Verify attendance check-in illustration always matches dialogue and card source
        across preferred_card (equipped costume), CDN fallback card swaps, and general voice lines."""
        import asyncio
        import types
        from unittest.mock import MagicMock, patch
        import core
        from cogs import dday

        card_a = {
            "id": 910001,
            "char_id": 21,
            "char_name": "하츠네 미쿠",
            "unit": "VIRTUAL SINGER",
            "effective_unit": "VIRTUAL SINGER",
            "rarity_type": "rarity_4",
            "rarity_label": "★★★★",
            "star_num": 4,
            "prefix": "별빛 스테이지",
            "limit_label": "한정",
            "assetbundleName": "res021_test_a",
            "gachaPhrase": "별빛 아래서 함께 노래하자!",
        }
        card_b = {
            "id": 910002,
            "char_id": 21,
            "char_name": "하츠네 미쿠",
            "unit": "VIRTUAL SINGER",
            "effective_unit": "VIRTUAL SINGER",
            "rarity_type": "rarity_4",
            "rarity_label": "★★★★",
            "star_num": 4,
            "prefix": "새벽의 멜로디",
            "limit_label": "통상",
            "assetbundleName": "res021_test_b",
            "gachaPhrase": "새벽 공기에 울리는 멜로디야!",
        }
        card_no_phrase = {
            "id": 910003,
            "char_id": 21,
            "char_name": "하츠네 미쿠",
            "unit": "VIRTUAL SINGER",
            "effective_unit": "VIRTUAL SINGER",
            "rarity_type": "rarity_2",
            "rarity_label": "★★",
            "star_num": 2,
            "prefix": "세카이의 기본 의상",
            "limit_label": "통상",
            "assetbundleName": "res021_test_c",
            "gachaPhrase": "",
        }
        quotes_pool = [
            {
                "char_id": 21,
                "char_name": "하츠네 미쿠",
                "unit": "VIRTUAL SINGER",
                "quote": card_b["gachaPhrase"],
                "source": core.format_proseka_card_source(card_b),
                "card": card_b,
            },
            {
                "char_id": 21,
                "char_name": "하츠네 미쿠",
                "unit": "VIRTUAL SINGER",
                "quote": "세카이 홈에 잘 왔어!",
                "source": "세카이 홈 보이스 대사",
                "card": None,
            },
        ]

        orig_cards = list(core.PROSEKA_KR_CARDS)
        orig_quotes = list(core.PROSEKA_KR_QUOTES)
        cleanup = self._setup_temp_env()
        try:
            core.PROSEKA_KR_CARDS[:] = [card_a, card_b, card_no_phrase]
            core.PROSEKA_KR_QUOTES[:] = [quotes_pool[0]]

            # 1) Oshi + preferred_card with gachaPhrase: must NOT mix card_b's quote/source with card_a's art
            with patch("random.random", return_value=0.0):
                q1 = core.get_random_proseka_quote(preferred_oshi="하츠네 미쿠", preferred_card=card_a)
            self.assertEqual(q1["card"]["id"], card_a["id"])
            self.assertEqual(q1["quote"], card_a["gachaPhrase"])
            self.assertEqual(q1["source"], "[한정] ★★★★ [별빛 스테이지]")
            self.assertTrue(q1["quote_matches_card"])

            # 2) Oshi + preferred_card WITHOUT gachaPhrase: must fall back to general voice line (never card_b's quote/source)
            core.PROSEKA_KR_QUOTES[:] = quotes_pool
            with patch("random.random", return_value=0.0):
                q2 = core.get_random_proseka_quote(preferred_oshi="하츠네 미쿠", preferred_card=card_no_phrase)
            self.assertEqual(q2["card"]["id"], card_no_phrase["id"])
            self.assertNotEqual(q2["quote"], card_b["gachaPhrase"])
            self.assertEqual(q2["source"], "세카이 홈 보이스 대사")
            self.assertFalse(q2["quote_matches_card"])

            # 3) Plain original attendance embeds, no PRSK pokedex shortcuts, and no oshi tag on AttendanceRankingView
            async def _run_plain_attendance_checks():
                inter1 = types.SimpleNamespace(
                    guild_id=401,
                    guild=types.SimpleNamespace(id=401, name="일반출석서버1"),
                    user=types.SimpleNamespace(
                        id=777001,
                        display_name="출석테스터",
                        display_avatar=types.SimpleNamespace(url="https://example.com/u.png"),
                    ),
                )
                with (
                    patch.object(core, "get_random_proseka_quote", side_effect=AssertionError("must not fetch PRSK quote")),
                    patch.object(core, "fetch_proseka_card_image_bytes", side_effect=AssertionError("must not fetch PRSK image")),
                ):
                    emb1, file1, qv1 = await dday.execute_and_build_attendance_response(inter1, MagicMock())
                self.assertIsNone(file1)
                self.assertIsNone(emb1.image.url)
                self.assertIn("출석체크 완료", emb1.title or "")
                self.assertIn("오늘도 출석 도장을 찍었습니다!", emb1.description or "")
                for forbidden in ("세카이 메시지", "오시 등장", "마이세카이"):
                    self.assertNotIn(forbidden, emb1.description or "")
                self.assertFalse(hasattr(qv1, "open_pokedex"))

                # Duplicate check-in also omits my-sekai copy and images
                emb2, file2, _ = await dday.execute_and_build_attendance_response(inter1, MagicMock())
                self.assertIsNone(file2)
                self.assertIsNone(emb2.image.url)
                self.assertNotIn("마이세카이", emb2.description or "")

                # AttendanceCalendarView has no pokedex_btn
                cal_info = core.build_monthly_attendance_calendar(401, "일반출석서버1", 777001, "출석테스터")
                cal_view = dday.AttendanceCalendarView(MagicMock(), inter1.user, cal_info)
                self.assertFalse(hasattr(cal_view, "pokedex_btn"))

                # AttendanceRankingView omits 💖 oshi tag even when user has oshi configured
                with core._DATA_LOCK:
                    d_rank = core.load_data()
                    prof = core.ensure_user_profile(d_rank, 777001, "출석테스터")
                    prof["oshi"] = "하츠네 미쿠"
                    core.save_data(d_rank)
                rv = dday.AttendanceRankingView(inter1, core.load_data(), initial_scope="guild")
                rv_emb = rv.build_embed()
                rank_text = "\n".join(f.value for f in rv_emb.fields)
                self.assertNotIn("💖", rank_text)
                self.assertNotIn("하츠네 미쿠", rank_text)

            asyncio.run(_run_plain_attendance_checks())
        finally:
            core.PROSEKA_KR_CARDS[:] = orig_cards
            core.PROSEKA_KR_QUOTES[:] = orig_quotes
            cleanup()

    def test_all_features_ux_polish_modals_errors_autocomplete_and_describe(self):
        """Verify 0 raw send_modal calls outside core.py, 100% @app_commands.describe coverage,
        Korean error/permission formatting, synonym search, autocomplete callbacks, and meal reroll UX."""
        import ast
        import asyncio
        import pathlib
        import types
        from unittest.mock import AsyncMock, MagicMock, patch
        import discord
        from discord import app_commands
        import core
        from cogs import dashboard, dday, help as help_cog

        root = pathlib.Path(__file__).resolve().parent.parent

        # 1) 0 raw .response.send_modal(...) calls outside core.py
        raw_modal_hits = []
        for py_path in [root / "bot.py"] + sorted((root / "cogs").glob("*.py")):
            tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "send_modal"
                    and isinstance(node.func.value, ast.Attribute)
                    and node.func.value.attr == "response"
                ):
                    raw_modal_hits.append((py_path.name, node.lineno))
        self.assertEqual(raw_modal_hits, [], f"Found raw .response.send_modal calls: {raw_modal_hits}")

        # 2) 100% @app_commands.describe coverage on slash commands with params beyond (self, interaction)
        missing_describe = []
        for py_path in sorted((root / "cogs").glob("*.py")):
            tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.AsyncFunctionDef):
                    decs = [ast.unparse(d) for d in node.decorator_list]
                    if any("app_commands.command" in d for d in decs):
                        params = [a.arg for a in node.args.args if a.arg not in ("self", "interaction")]
                        if params and not any("app_commands.describe" in d for d in decs):
                            missing_describe.append((py_path.name, node.name, params))
        self.assertEqual(missing_describe, [], f"Slash commands missing @app_commands.describe: {missing_describe}")

        # 3) core.format_missing_permissions_ko & core.format_user_error
        perms_ko = core.format_missing_permissions_ko(["manage_messages", "manage_webhooks", "administrator"])
        self.assertIn("메시지 관리", perms_ko)
        self.assertIn("웹훅 관리", perms_ko)
        self.assertIn("관리자", perms_ko)

        dummy_resp = types.SimpleNamespace(status=429, reason="Too Many Requests")
        err_429 = discord.HTTPException(dummy_resp, {"message": "rate limited", "code": 0})
        err_429.status = 429
        self.assertIn("Rate Limit", core.format_user_error(err_429, action="테스트"))
        self.assertIn("권한이 부족", core.format_user_error(discord.Forbidden(dummy_resp, {"message": "forbidden"}), action="테스트"))
        self.assertIn("유효 시간", core.format_user_error(discord.NotFound(dummy_resp, {"message": "missing"}), action="테스트"))
        self.assertIn("대기 시간", core.format_user_error(TimeoutError("boom"), action="테스트"))
        self.assertIn("시간 형식이 올바르지 않아요", core.format_user_error(ValueError("시간 형식이 올바르지 않아요"), action="알림"))

        with patch.object(core, "TOKEN", "super_secret_token_12345"):
            redacted_msg = core.format_user_error(RuntimeError("failed with super_secret_token_12345"), action="작업")
            self.assertNotIn("super_secret_token_12345", redacted_msg)
            self.assertIn("REDACTED", redacted_msg)

        # 4) help.py synonym search & autocomplete
        for kw, expected_substr in (("점메추", "추천"), ("프세카", "프로세카"), ("출첵", "출석")):
            hits = help_cog._filter_catalog(category="all", search_kw=kw)
            self.assertTrue(
                any(expected_substr in (h["name"] + h["desc"]) for h in hits),
                f"help synonym search {kw!r} did not match {expected_substr!r}",
            )

        async def _check_autocompletes():
            help_cog_inst = help_cog.HelpCog(MagicMock())
            h_choices = await help_cog_inst._ac_help_search(MagicMock(), "점메추")
            self.assertTrue(1 <= len(h_choices) <= 25)
            for ch in h_choices:
                self.assertIsInstance(ch, app_commands.Choice)
                self.assertLessEqual(len(ch.name), 100)
                self.assertLessEqual(len(ch.value), 100)

            # 5) dashboard autocomplete respects permission tier and matches synonyms
            normal_user = types.SimpleNamespace(
                id=12345,
                display_name="일반유저",
                guild_permissions=discord.Permissions(send_messages=True),
            )
            fake_guild = types.SimpleNamespace(id=55555, owner_id=99999)
            fake_bot = types.SimpleNamespace(owner_id=99999, owner_ids=set())
            inter_user = types.SimpleNamespace(user=normal_user, guild=fake_guild)
            dash_cog = dashboard.Dashboard(fake_bot)
            d_choices = await dash_cog._ac_settings_search(inter_user, "점메추")
            self.assertTrue(1 <= len(d_choices) <= 25)
            self.assertTrue(any("추천" in c.value for c in d_choices))

            # Regular user must NOT see admin-only audit log item via autocomplete
            d_admin_choices = await dash_cog._ac_settings_search(inter_user, "제외채널")
            self.assertFalse(
                any("감사로그" in c.value for c in d_admin_choices),
                f"Regular user should not see admin-only audit log item: {d_admin_choices}",
            )

            admin_user = types.SimpleNamespace(
                id=77777,
                display_name="관리자",
                guild_permissions=discord.Permissions(administrator=True),
            )
            inter_admin = types.SimpleNamespace(user=admin_user, guild=fake_guild)
            d_admin_ok = await dash_cog._ac_settings_search(inter_admin, "제외채널")
            self.assertTrue(any("감사로그" in c.value for c in d_admin_ok))

            # 6) dday reminder time autocomplete
            dday_cog = dday.DDayCog(fake_bot)
            r_choices_empty = await dday_cog._ac_reminder_time(inter_user, "")
            self.assertTrue(1 <= len(r_choices_empty) <= 25)
            r_choices_custom = await dday_cog._ac_reminder_time(inter_user, "45분 뒤")
            self.assertTrue(len(r_choices_custom) >= 1)
            self.assertEqual(r_choices_custom[0].value, "45분 뒤")
            self.assertIn("45분 뒤", r_choices_custom[0].name)

            # 7) meal recommendation reroll avoids repeating current item
            mv = dashboard.MasterDashboardView(user=normal_user, data={})
            mv._meal_recommendations = {
                meal: opts[0]
                for meal, opts in dashboard._MEAL_RECOMMENDATION_OPTIONS.items()
            }
            prev_all = dict(mv._meal_recommendations)
            with patch.object(core, "safe_edit_response", new=AsyncMock()):
                await mv._reroll_meal_recommendation(types.SimpleNamespace(), "breakfast")
                self.assertNotEqual(mv._meal_recommendations["breakfast"], prev_all["breakfast"])
                prev_before_all = dict(mv._meal_recommendations)
                await mv._sub_meal_recommend_all(types.SimpleNamespace())
                for meal in dashboard._MEAL_RECOMMENDATION_OPTIONS:
                    self.assertNotEqual(mv._meal_recommendations[meal], prev_before_all[meal])

        asyncio.run(_check_autocompletes())

    def test_dday_board_edit_flow_rename_channel_sync_and_permissions(self):
        """Verify D-Day editing from DDayListBoardView and DDayChannelSetupView:
        button presence & mobile row widths, permission checks, prefilled DDayEditModal,
        rename + voice banner channel sync + live board refresh, collision guard, and date validation."""
        import asyncio
        import types
        from unittest.mock import AsyncMock, MagicMock, patch
        import discord
        import core
        from cogs import dday as dday_cog

        async def _run():
            cleanup = self._setup_temp_env()
            try:
                fake_ch = MagicMock(id=9001, name="🌠ㅣ기말고사 / D-10")
                fake_ch.edit = AsyncMock()
                fake_guild = MagicMock(id=55501, name="테스트서버")
                fake_ch.guild = fake_guild
                fake_guild.channels = [fake_ch]
                fake_guild.get_channel = lambda cid: fake_ch if int(cid) == 9001 else None

                admin_member = MagicMock(spec=discord.Member)
                admin_member.id = 1001
                admin_member.display_name = "관리자"
                admin_member.guild_permissions = discord.Permissions(administrator=True)

                normal_member = MagicMock(spec=discord.Member)
                normal_member.id = 1002
                normal_member.display_name = "일반유저"
                normal_member.guild_permissions = discord.Permissions(send_messages=True)

                initial_data = {
                    "ddays": {
                        "기말고사": {
                            "display_name": "기말고사",
                            "date": "2027-06-20",
                            "start_date": "2027-01-01",
                            "emoji": "🌠",
                            "repeat": False,
                            "plus_one": False,
                            "channel_id": 9001,
                            "category_id": None,
                            "guild_id": 55501,
                        },
                        "여름여행": {
                            "display_name": "여름여행",
                            "date": "2027-08-01",
                            "start_date": "2027-01-01",
                            "emoji": "🏖️",
                            "repeat": False,
                            "plus_one": False,
                            "channel_id": None,
                            "category_id": None,
                            "guild_id": 55501,
                        },
                    }
                }
                core.save_data(initial_data)

                fake_bot = types.SimpleNamespace(cogs={})
                board_view = dday_cog.DDayListBoardView(fake_bot, admin_member, initial_data, guild=fake_guild)
                board_view.message = MagicMock(id=7001)
                setup_view = dday_cog.DDayChannelSetupView(fake_bot, admin_member, fake_guild, initial_data)

                # 1) Both views expose edit button and pass mobile width (<= 385px) & <= 5 rows
                board_rows = board_view.to_components()
                self.assertLessEqual(len(board_rows), 5)
                for r_idx, rdict in enumerate(board_rows):
                    self.assertLessEqual(
                        core.estimate_mobile_row_px(rdict),
                        385.0,
                        f"DDayListBoardView row {r_idx} exceeds 385px mobile budget",
                    )
                self.assertTrue(any(getattr(c, "label", "") == "✏️ 수정" for c in board_view.children))

                setup_rows = setup_view.to_components()
                self.assertLessEqual(len(setup_rows), 5)
                for r_idx, rdict in enumerate(setup_rows):
                    self.assertLessEqual(
                        core.estimate_mobile_row_px(rdict),
                        385.0,
                        f"DDayChannelSetupView row {r_idx} exceeds 385px mobile budget",
                    )
                self.assertTrue(
                    any(getattr(c, "custom_id", "") == "norosi:DDayChannelSetup:edit_dday" for c in setup_view.children)
                )

                # 2) Non-admin rejected from edit_dday_btn
                inter_denied = MagicMock(
                    user=normal_member,
                    guild=fake_guild,
                    guild_id=55501,
                    client=fake_bot,
                )
                with patch.object(core, "safe_send_response", new=AsyncMock()) as deny_mock:
                    await board_view.edit_dday_btn.callback(inter_denied)
                    deny_mock.assert_awaited_once()
                    self.assertIn("관리 권한", deny_mock.call_args.args[1])

                # 3) Authorized admin clicking edit_dday_btn opens DDayEditSelectView
                inter_open = MagicMock(
                    user=admin_member,
                    guild=fake_guild,
                    guild_id=55501,
                    client=fake_bot,
                )
                inter_open.followup = MagicMock(send=AsyncMock())
                with patch.object(core, "safe_defer", new=AsyncMock()):
                    await board_view.edit_dday_btn.callback(inter_open)
                edit_sel_view = inter_open.followup.send.await_args.kwargs["view"]
                self.assertIsInstance(edit_sel_view, dday_cog.DDayEditSelectView)

                # Zero-arg reconstruction safety check
                empty_sel = dday_cog.DDayEditSelectView()
                self.assertIsInstance(empty_sel, core.SafeView)

                # 4) Selecting a D-Day opens prefilled DDayEditModal
                sel_item = edit_sel_view.children[0]
                sel_item._values = ["기말고사"]
                inter_sel = MagicMock(
                    user=admin_member,
                    guild=fake_guild,
                    guild_id=55501,
                    client=fake_bot,
                )
                with patch.object(core, "safe_send_modal", new=AsyncMock(return_value=True)) as modal_mock:
                    await sel_item.callback(inter_sel)
                modal_mock.assert_awaited_once()
                sent_modal = modal_mock.await_args.args[1]
                self.assertIsInstance(sent_modal, dday_cog.DDayEditModal)
                self.assertEqual(sent_modal.d_name.default, "기말고사")
                self.assertEqual(sent_modal.d_date.default, "2027-06-20")
                self.assertEqual(sent_modal.d_start_date.default, "2027-01-01")
                self.assertEqual(sent_modal.d_emoji.default, "🌠")

                # 5) Invalid date rejected without mutating data
                bad_modal = dday_cog.DDayEditModal("기말고사", initial_data["ddays"]["기말고사"], fake_bot, fake_guild, board_view)
                bad_modal.d_name._value = "중간고사"
                bad_modal.d_date._value = "2027/99/99"
                bad_modal.d_start_date._value = "2027-01-01"
                bad_modal.d_emoji._value = "🔥"
                bad_modal.d_options._values = []
                with patch.object(core, "safe_send_response", new=AsyncMock()) as bad_resp:
                    await bad_modal.on_submit(inter_open)
                    bad_resp.assert_awaited_once()
                    self.assertIn("YYYY-MM-DD", bad_resp.await_args.args[1])
                self.assertIn("기말고사", core.load_data()["ddays"])

                # 6) Rename collision with existing D-Day in same guild blocked cleanly
                col_modal = dday_cog.DDayEditModal("기말고사", initial_data["ddays"]["기말고사"], fake_bot, fake_guild, board_view)
                col_modal.d_name._value = "여름여행"
                col_modal.d_date._value = "2027-07-01"
                col_modal.d_start_date._value = "2027-02-01"
                col_modal.d_emoji._value = "🔥"
                col_modal.d_options._values = []
                inter_col = MagicMock(user=admin_member, guild=fake_guild, guild_id=55501, client=fake_bot)
                inter_col.followup = MagicMock(send=AsyncMock())
                with patch.object(core, "safe_defer", new=AsyncMock()):
                    await col_modal.on_submit(inter_col)
                self.assertIn("이미", inter_col.followup.send.await_args.args[0])
                after_col = core.load_data()["ddays"]
                self.assertIn("기말고사", after_col)
                self.assertEqual(after_col["여름여행"]["date"], "2027-08-01")

                # 7) Valid edit renames key, updates all fields, syncs voice channel, and refreshes board
                sent_modal.d_name._value = "수능"
                sent_modal.d_date._value = "2027-11-18"
                sent_modal.d_start_date._value = "2027-03-01"
                sent_modal.d_emoji._value = "🔥"
                sent_modal.d_options._values = ["repeat", "plus_one"]
                inter_submit = MagicMock(user=admin_member, guild=fake_guild, guild_id=55501, client=fake_bot)
                inter_submit.followup = MagicMock(send=AsyncMock())
                with (
                    patch.object(core, "safe_defer", new=AsyncMock()),
                    patch.object(core, "edit_v2", new=AsyncMock()) as edit_v2_mock,
                    patch.object(core, "send_v2", new=AsyncMock()) as send_v2_mock,
                ):
                    await sent_modal.on_submit(inter_submit)

                updated_ddays = core.load_data()["ddays"]
                self.assertNotIn("기말고사", updated_ddays)
                self.assertIn("수능", updated_ddays)
                entry = updated_ddays["수능"]
                self.assertEqual(entry["display_name"], "수능")
                self.assertEqual(entry["date"], "2027-11-18")
                self.assertEqual(entry["start_date"], "2027-03-01")
                self.assertEqual(entry["emoji"], "🔥")
                self.assertTrue(entry["repeat"])
                self.assertTrue(entry["plus_one"])
                self.assertEqual(entry["channel_id"], 9001)

                expected_ch_name = core.format_dday_channel_name("수능", "2027-11-18", "🔥", plus_one=True)
                fake_ch.edit.assert_awaited_once()
                self.assertEqual(fake_ch.edit.await_args.kwargs["name"], expected_ch_name)
                edit_v2_mock.assert_awaited_once()
                send_v2_mock.assert_awaited_once()
                confirm_emb = send_v2_mock.await_args.kwargs["embed"]
                self.assertIn("수정 완료", confirm_emb.title)
                self.assertIn("수능", confirm_emb.description)
            finally:
                cleanup()

        asyncio.run(_run())

    def test_v2_collapsible_mention_resolution_and_overflow_menu_buttons(self):
        """Verify:
        A) Collapsible (type 24) plain-text mention resolution (출석 ~외 N줄 + <#>, <@&>, <t:>)
        B) Overflow Menu (type 25/26) schema, Danger styles, Hero CTA protection, <=40 components,
           <=3950 TextDisplay chars, and zero lost/duplicate custom_ids across upgraded views
        C) sync_v2_overflow_view_store + bot.on_interaction live dispatch for component_type == 26
        D) HTTP 400/50035 graceful fallback & cooldown without unrelated 400 tripping cooldown
        """
        import asyncio
        import time
        import types
        from unittest.mock import AsyncMock, patch
        import discord
        import core
        import bot as bot_mod
        from cogs import dday, gacha, genshin, hsr, music, fishing, economy, tickets, community, roles

        orig_ov_until = core._V2_OVERFLOW_DISABLED_UNTIL
        orig_co_until = core._V2_COLLAPSIBLE_DISABLED_UNTIL

        def _collect_collapsibles(nodes):
            found = []
            for n in (nodes or []):
                if not isinstance(n, dict):
                    continue
                if n.get("type") == 24:
                    found.append(n)
                if isinstance(n.get("components"), list):
                    found.extend(_collect_collapsibles(n["components"]))
                if isinstance(n.get("items"), list):
                    for it in n["items"]:
                        if isinstance(it, dict):
                            found.extend(_collect_collapsibles(it.get("components")))
            return found

        def _collect_overflow_menus(nodes):
            found = []
            for n in (nodes or []):
                if not isinstance(n, dict):
                    continue
                if n.get("type") == 25:
                    found.append(n)
                if isinstance(n.get("accessory"), dict):
                    found.extend(_collect_overflow_menus([n["accessory"]]))
                if isinstance(n.get("components"), list):
                    found.extend(_collect_overflow_menus(n["components"]))
                if isinstance(n.get("items"), list):
                    for it in n["items"]:
                        if isinstance(it, dict):
                            found.extend(_collect_overflow_menus(it.get("components")))
            return found

        def _collect_action_cids(nodes):
            out = []
            for n in (nodes or []):
                if not isinstance(n, dict):
                    continue
                if n.get("type") in (2, 26) and n.get("custom_id"):
                    out.append(str(n["custom_id"]))
                if n.get("type") == 25 and isinstance(n.get("groups"), list):
                    for g in n["groups"]:
                        if isinstance(g, dict):
                            out.extend(_collect_action_cids(g.get("components")))
                if isinstance(n.get("accessory"), dict):
                    out.extend(_collect_action_cids([n["accessory"]]))
                if isinstance(n.get("components"), list):
                    out.extend(_collect_action_cids(n["components"]))
                if isinstance(n.get("items"), list):
                    for it in n["items"]:
                        if isinstance(it, dict):
                            out.extend(_collect_action_cids(it.get("components")))
            return out

        def _collect_hero_accessory_cids(nodes):
            out = []
            for n in (nodes or []):
                if not isinstance(n, dict):
                    continue
                if n.get("type") == 9 and isinstance(n.get("accessory"), dict):
                    acc = n["accessory"]
                    if acc.get("type") == 2 and acc.get("custom_id"):
                        out.append(str(acc["custom_id"]))
                if isinstance(n.get("components"), list):
                    out.extend(_collect_hero_accessory_cids(n["components"]))
            return out

        def _total_text_display_len(nodes):
            total = 0
            for n in (nodes or []):
                if not isinstance(n, dict):
                    continue
                if n.get("type") == 10 and isinstance(n.get("content"), str):
                    total += len(n["content"])
                if isinstance(n.get("components"), list):
                    total += _total_text_display_len(n["components"])
                if isinstance(n.get("items"), list):
                    for it in n["items"]:
                        if isinstance(it, dict):
                            total += _total_text_display_len(it.get("components"))
            return total

        async def _run():
            try:
                core._V2_OVERFLOW_DISABLED_UNTIL = 0.0
                core._V2_COLLAPSIBLE_DISABLED_UNTIL = 0.0

                # === A. Collapsible plain-text mention resolution ===
                core.register_plain_mention_name(123456789012345678, "카미", kind="user")
                core.register_plain_mention_name(987654321098765432, "출석채널", kind="channel")
                core.register_plain_mention_name(555555555555555555, "관리자", kind="role")

                s1 = core.strip_v2_collapsible_plain_text("<@123456789012345678> · 외 3줄")
                self.assertIn("@카미", s1)
                self.assertNotIn("<@", s1)

                s2 = core.strip_v2_collapsible_plain_text("<@123456789012345678> (카미짱) · 외 1줄")
                self.assertIn("@카미짱", s2)
                self.assertNotIn("<@", s2)

                s3 = core.strip_v2_collapsible_plain_text("<@999999999999999999> · 외 2줄")
                self.assertNotIn("<@", s3)
                self.assertIn("@멤버", s3)

                s4 = core.strip_v2_collapsible_plain_text("채널 <#987654321098765432> / 역할 <@&555555555555555555> / 시각 <t:1700000000:f>")
                self.assertIn("#출석채널", s4)
                self.assertIn("@관리자", s4)
                self.assertNotIn("<#", s4)
                self.assertNotIn("<@&", s4)
                self.assertNotIn("<t:", s4)

                # AttendanceRankingView (guild & global) Collapsible checks
                mem1 = types.SimpleNamespace(id=111001, display_name="알파닉", name="alpha")
                mem2 = types.SimpleNamespace(id=111002, display_name="베타닉", name="beta")
                fake_guild = types.SimpleNamespace(
                    id=5050,
                    name="출석서버",
                    icon=None,
                    roles=[],
                    channels=[],
                    text_channels=[],
                    voice_channels=[],
                    categories=[],
                    members=[mem1, mem2],
                    get_member=lambda uid: {111001: mem1, 111002: mem2}.get(int(uid)),
                    get_channel=lambda _cid: None,
                    get_role=lambda _rid: None,
                )
                fake_caller = types.SimpleNamespace(
                    id=111001,
                    display_name="알파닉",
                    name="alpha",
                    mention="<@111001>",
                    display_avatar=types.SimpleNamespace(url="https://cdn.discordapp.com/embed/avatars/0.png"),
                )
                today_s = core.get_today_str()
                att_data = {
                    "guild_attendance": {
                        "5050": {
                            "111001": {"total_days": 12, "streak": 5, "last_date": today_s, "user_name": "알파닉"},
                            "111002": {"total_days": 8, "streak": 3, "last_date": today_s, "user_name": "베타닉"},
                            "111003": {"total_days": 4, "streak": 1, "last_date": today_s, "user_name": "감마닉"},
                        }
                    },
                    "user_profiles": {
                        "111001": {"attendance": {"total_days": 12, "streak": 5, "last_date": today_s, "user_name": "알파닉"}},
                        "111002": {"attendance": {"total_days": 8, "streak": 3, "last_date": today_s, "user_name": "베타닉"}},
                        "111003": {"attendance": {"total_days": 4, "streak": 1, "last_date": today_s, "user_name": "감마닉"}},
                    },
                }
                def _render_v2(view, emb):
                    view.bind_v2_payload(embeds=[emb])
                    return view.to_components()

                att_inter = types.SimpleNamespace(guild=fake_guild, guild_id=5050, user=fake_caller)
                for scope in ("guild", "global"):
                    rv = dday.AttendanceRankingView(att_inter, att_data, initial_scope=scope)
                    emb = rv.build_embed()
                    v2p = _render_v2(rv, emb)
                    colls = _collect_collapsibles(v2p)
                    self.assertTrue(colls, f"AttendanceRankingView ({scope}) should emit Collapsible nodes")
                    first_item = colls[0]["items"][0]
                    self.assertTrue(first_item.get("expanded"), f"AttendanceRankingView ({scope}) first item must be expanded")
                    for cnode in colls:
                        for it in cnode.get("items") or []:
                            lbl = str(it.get("label") or "")
                            desc = str(it.get("description") or "")
                            self.assertNotIn("<@111", lbl, f"Raw user mention leaked in Collapsible label: {lbl}")
                            self.assertNotIn("<@111", desc, f"Raw user mention leaked in Collapsible desc: {desc}")

                # === B. Overflow Menu (type 25/26) & Hero CTA integrity across upgraded views ===
                fake_bot = types.SimpleNamespace(user=types.SimpleNamespace(id=7070))
                sample_card = {
                    "id": 9001,
                    "char_id": 21,
                    "char_name": "하츠네 미쿠",
                    "unit": "VIRTUAL SINGER",
                    "effective_unit": "VIRTUAL SINGER",
                    "rarity_type": "rarity_4",
                    "star_num": 4,
                    "prefix": "테스트",
                    "assetbundleName": "res021_test",
                }

                # View factory + expected Danger custom_id suffixes inside Overflow Menu + expected Hero CTA suffix
                upgraded_specs = [
                    (dday.AttendanceQuickActionView(fake_bot, fake_caller), set(), None),
                    (dday.PersonalNotifySettingsView(fake_caller), set(), "dnd_cycle"),
                    (gacha.GachaPullAgainView(fake_caller, guild_id=5050), set(), "pull_ten_more"),
                    (gacha.ProsekaProfileView(sample_card, target_user=fake_caller, guild_id=5050), set(), "custom_profile_btn"),
                    (gacha.SelectListGachaView(fake_caller, guild_id=5050), set(), "pull_btn"),
                    (genshin.GenshinPullAgainView(fake_caller), set(), "pull_10"),
                    (hsr.HSRWarpAgainView(fake_caller), set(), "warp_10"),
                    (music.VoicePlayerControlView(None), set(), None),
                    (music.VoiceQueueView(None), {"remove_selected_btn"}, "play_selected_btn"),
                    (fishing.FishingCastView(fake_caller, guild_id=5050), set(), None),
                    (fishing.FishingTournamentView(fake_caller, guild_id=5050), {"btn_settle"}, "btn_go_fish"),
                    (economy.ProfileCardView(fake_caller, guild_id=5050), set(), "refresh"),
                    (economy.LotteryStudioView(fake_caller, guild_id=5050), set(), "btn_auto_1"),
                    (tickets.TicketControlView(), {"btn_delete"}, "btn_claim"),
                    (community.TempVoiceSetupView(fake_caller.id, guild=fake_guild), {"clear_generators_btn"}, "toggle_btn"),
                    (community.WelcomeConfigView(fake_caller.id, guild=fake_guild), {"clear_role_btn"}, "edit_modal_btn"),
                    (roles.ReactionRoleStudioView(guild=fake_guild, author=fake_caller), set(), "quick_button_panel_btn"),
                ]

                sample_embed = discord.Embed(title="🌟 V2 테스트 패널", description="버튼 업그레이드 검증용 본문입니다.")
                sample_embed.add_field(name="📊 항목 1", value="값 1\n값 2\n값 3\n값 4", inline=False)
                sample_embed.add_field(name="📋 항목 2", value="세부 정보 A\n세부 정보 B", inline=False)

                for view, danger_suffixes, hero_suffix in upgraded_specs:
                    vname = view.__class__.__name__
                    expected_btn_cids = [
                        str(ch.custom_id)
                        for ch in view.walk_children()
                        if isinstance(ch, discord.ui.Button) and getattr(ch, "custom_id", None)
                    ]
                    v2p = _render_v2(view, sample_embed)
                    self.assertTrue(core.has_v2_overflow_menu(v2p), f"{vname} must emit Overflow Menu (type 25)")

                    ov_menus = _collect_overflow_menus(v2p)
                    self.assertTrue(ov_menus, f"{vname} missing type 25 node")
                    ov_item_cids = set()
                    for mnode in ov_menus:
                        groups = mnode.get("groups") or []
                        self.assertGreaterEqual(len(groups), 1, f"{vname} overflow groups < 1")
                        self.assertLessEqual(len(groups), 8, f"{vname} overflow groups > 8")
                        total_items = 0
                        for grp in groups:
                            for mi in grp.get("components") or []:
                                self.assertEqual(mi.get("type"), 26, f"{vname} menu item must be type 26")
                                self.assertIn(mi.get("style"), (1, 2, 3), f"{vname} invalid menu item style")
                                lbl = str(mi.get("label") or "")
                                self.assertTrue(1 <= len(lbl) <= 80, f"{vname} invalid menu item label length")
                                if "description" in mi:
                                    self.assertLessEqual(len(str(mi["description"])), 100, f"{vname} description > 100")
                                if mi.get("style") in (1, 2):
                                    cid = str(mi.get("custom_id") or "")
                                    self.assertTrue(cid, f"{vname} style 1/2 missing custom_id")
                                    ov_item_cids.add(cid)
                                    sfx = cid.rsplit(":", 1)[-1]
                                    if sfx in danger_suffixes:
                                        self.assertEqual(mi.get("style"), 2, f"{vname}.{sfx} must be Danger (style 2)")
                                total_items += 1
                        self.assertGreaterEqual(total_items, 2, f"{vname} overflow total_items < 2")
                        self.assertLessEqual(total_items, 8, f"{vname} overflow total_items > 8")

                    # Component & text limits
                    self.assertLessEqual(core._count_v2_components(v2p), 40, f"{vname} exceeds 40 components")
                    self.assertLessEqual(_total_text_display_len(v2p), 3950, f"{vname} exceeds 3950 text chars")

                    # Zero lost / duplicate custom_ids
                    actual_cids = _collect_action_cids(v2p)
                    self.assertEqual(len(actual_cids), len(set(actual_cids)), f"{vname} has duplicate custom_ids: {actual_cids}")
                    self.assertEqual(set(expected_btn_cids), set(actual_cids), f"{vname} lost/mismatched custom_ids")

                    # Zero top Section button/overflow accessories; Hero CTA must sit in bottom ActionRow (never swallowed into Overflow Menu)
                    self.assertFalse(
                        _collect_hero_accessory_cids(v2p),
                        f"{vname} must not place buttons inside top Section accessory",
                    )
                    if hero_suffix:
                        bottom_btn_cids = [
                            str(b.get("custom_id"))
                            for k in v2p[0].get("components", [])
                            if isinstance(k, dict) and k.get("type") == 1
                            for b in (k.get("components") or [])
                            if isinstance(b, dict) and b.get("type") == 2 and b.get("custom_id")
                        ]
                        self.assertTrue(
                            any(c == hero_suffix or c.endswith(f":{hero_suffix}") for c in bottom_btn_cids),
                            f"{vname} Hero CTA '{hero_suffix}' missing from bottom ActionRow (got {bottom_btn_cids})",
                        )
                        self.assertFalse(
                            any(c == hero_suffix or c.endswith(f":{hero_suffix}") for c in ov_item_cids),
                            f"{vname} Hero CTA '{hero_suffix}' must not be swallowed into Overflow Menu",
                        )

                    # flatten_v2_action_rows exposes overflowed items
                    flat_cids = {
                        str(getattr(comp, "custom_id", ""))
                        for r in core.flatten_v2_action_rows(types.SimpleNamespace(components=v2p))
                        for comp in (getattr(r, "children", None) or [])
                        if getattr(comp, "custom_id", None)
                    }
                    self.assertTrue(ov_item_cids.issubset(flat_cids), f"{vname} flatten_v2_action_rows missing overflow items")

                # === C. sync_v2_overflow_view_store + bot.on_interaction live dispatch ===
                import collections
                t_view = tickets.TicketControlView()
                mid = 888777666
                fake_vs = types.SimpleNamespace(
                    _views={},
                    _synced_message_views={},
                    add_task=lambda t: None,
                )
                fake_state = types.SimpleNamespace(_view_store=fake_vs)
                core.sync_v2_overflow_view_store(t_view, discord.Object(id=mid), state=fake_state)
                self.assertIn((26, "norosi:TicketControlView:btn_add_member"), fake_vs._views[mid])
                self.assertIs(fake_vs._views[mid][(26, "norosi:TicketControlView:btn_add_member")], t_view.btn_add_member)

                fake_vs._synced_message_views[mid] = t_view
                dispatched_calls = []

                def _fake_dispatch(item, inter):
                    dispatched_calls.append((item, inter))
                    return None

                t_view._dispatch_item = _fake_dispatch
                dummy_bot = object.__new__(bot_mod.NorosiBot)
                dummy_bot._connection = fake_state
                dummy_bot._handled_interaction_ids = collections.OrderedDict()
                dummy_bot._hot_reload_in_progress = False
                dummy_bot.handle_persistent_button_fallback = AsyncMock()
                inter_26 = types.SimpleNamespace(
                    id=999001,
                    type=discord.InteractionType.component,
                    data={"component_type": 26, "custom_id": "norosi:TicketControlView:btn_export_txt"},
                    message=types.SimpleNamespace(id=mid),
                    user=fake_caller,
                    response=types.SimpleNamespace(is_done=lambda: False),
                )
                # C1: Native ViewStore path detects (26, cid) so on_interaction avoids double-dispatch
                self.assertTrue(dummy_bot.is_component_handled_by_view_store(inter_26))
                await bot_mod.NorosiBot.on_interaction(dummy_bot, inter_26)
                self.assertEqual(len(dispatched_calls), 0)
                dummy_bot.handle_persistent_button_fallback.assert_not_awaited()

                # C2: Belt-and-suspenders live dispatch path when only _synced_message_views holds the view
                fake_vs._views.clear()
                inter_26_live = types.SimpleNamespace(
                    id=999002,
                    type=discord.InteractionType.component,
                    data={"component_type": 26, "custom_id": "norosi:TicketControlView:btn_export_txt"},
                    message=types.SimpleNamespace(id=mid),
                    user=fake_caller,
                    response=types.SimpleNamespace(is_done=lambda: False),
                )
                await bot_mod.NorosiBot.on_interaction(dummy_bot, inter_26_live)
                self.assertEqual(len(dispatched_calls), 1)
                self.assertIs(dispatched_calls[0][0], t_view.btn_export_txt)
                dummy_bot.handle_persistent_button_fallback.assert_not_awaited()

                # === D. HTTP 400/50035 graceful fallback & cooldown ===
                class _Fake400(discord.HTTPException):
                    def __init__(self, msg):
                        Exception.__init__(self, msg)
                        self.status = 400
                        self.code = 50035
                        self.text = msg

                # D1: send_v2 retries with flattened type:2 buttons when Discord rejects type 25
                ov_view = tickets.TicketControlView()
                expected_cids_ov = {str(ch.custom_id) for ch in ov_view.walk_children() if isinstance(ch, discord.ui.Button)}
                send_payloads = []

                async def _fake_send(**kw):
                    send_payloads.append(kw["view"].to_components())
                    if len(send_payloads) == 1:
                        raise _Fake400("Invalid Form Body: components.0: unknown component type 25")
                    return types.SimpleNamespace(id=12345)

                fake_ch = types.SimpleNamespace(send=_fake_send)
                with patch.object(core, "sync_v2_overflow_view_store"):
                    await core.send_v2(fake_ch, embed=sample_embed, view=ov_view)
                self.assertEqual(len(send_payloads), 2)
                self.assertTrue(core.has_v2_overflow_menu(send_payloads[0]))
                self.assertFalse(core.has_v2_overflow_menu(send_payloads[1]))
                self.assertEqual(expected_cids_ov, set(_collect_action_cids(send_payloads[1])))
                self.assertGreater(core._V2_OVERFLOW_DISABLED_UNTIL, time.monotonic())

                # D2: safe_edit_response retries with flattened type:2 buttons on overflow rejection
                core._V2_OVERFLOW_DISABLED_UNTIL = 0.0
                edit_view = tickets.TicketControlView()
                edit_payloads = []

                async def _fake_edit(**kw):
                    edit_payloads.append(kw["view"].to_components())
                    if len(edit_payloads) == 1:
                        raise _Fake400("Invalid Form Body: overflow menu component type 25 invalid")
                    return types.SimpleNamespace(id=54321)

                edit_inter = types.SimpleNamespace(
                    message=types.SimpleNamespace(id=54321, flags=types.SimpleNamespace(ephemeral=False)),
                    response=types.SimpleNamespace(is_done=lambda: False, edit_message=_fake_edit),
                    _state=None,
                )
                with patch.object(core, "sync_v2_overflow_view_store"):
                    await core.safe_edit_response(edit_inter, embed=sample_embed, view=edit_view)
                self.assertEqual(len(edit_payloads), 2)
                self.assertTrue(core.has_v2_overflow_menu(edit_payloads[0]))
                self.assertFalse(core.has_v2_overflow_menu(edit_payloads[1]))
                self.assertEqual(expected_cids_ov, set(_collect_action_cids(edit_payloads[1])))
                self.assertGreater(core._V2_OVERFLOW_DISABLED_UNTIL, time.monotonic())

                # D3: Unrelated HTTP 400 (attachment missing) must NOT trip either global cooldown
                core._V2_OVERFLOW_DISABLED_UNTIL = 0.0
                core._V2_COLLAPSIBLE_DISABLED_UNTIL = 0.0
                unrelated_err = _Fake400("Invalid Form Body: attachment missing")
                core._record_v2_collapsible_api_rejection(unrelated_err)
                self.assertEqual(core._V2_OVERFLOW_DISABLED_UNTIL, 0.0)
                self.assertEqual(core._V2_COLLAPSIBLE_DISABLED_UNTIL, 0.0)
            finally:
                core._V2_OVERFLOW_DISABLED_UNTIL = orig_ov_until
                core._V2_COLLAPSIBLE_DISABLED_UNTIL = orig_co_until

        asyncio.run(_run())

    def test_all_features_all_buttons_v2_overflow_hero_and_layout_invariants(self):
        """Verify ALL features & ALL buttons across SAFE_VIEW_REGISTRY + SafeLayoutView + Link items + auto-overflow."""
        import asyncio
        import collections
        import importlib
        import time
        import types
        from unittest.mock import AsyncMock, MagicMock
        import discord
        import core
        import bot as bot_mod
        from cogs import tickets as tickets_cog, stats as stats_cog

        for _cog_mod in (
            "cogs.community", "cogs.dashboard", "cogs.dday", "cogs.economy",
            "cogs.emoji_upscale", "cogs.fishing", "cogs.gacha", "cogs.genshin",
            "cogs.help", "cogs.hsr", "cogs.life", "cogs.logger", "cogs.music",
            "cogs.other_life", "cogs.roles", "cogs.routine", "cogs.stats", "cogs.tickets",
        ):
            importlib.import_module(_cog_mod)

        orig_ov_until = core._V2_OVERFLOW_DISABLED_UNTIL
        orig_co_until = core._V2_COLLAPSIBLE_DISABLED_UNTIL

        def _collect_btn_and_link_refs(nodes):
            cids, urls = [], []
            for n in (nodes or []):
                if not isinstance(n, dict):
                    continue
                t = n.get("type")
                if t in (2, 26):
                    if n.get("custom_id"):
                        cids.append(str(n["custom_id"]))
                    if n.get("url"):
                        urls.append(str(n["url"]))
                if t == 25 and isinstance(n.get("groups"), list):
                    for g in n["groups"]:
                        if isinstance(g, dict):
                            gc, gu = _collect_btn_and_link_refs(g.get("components"))
                            cids.extend(gc)
                            urls.extend(gu)
                if isinstance(n.get("accessory"), dict):
                    ac, au = _collect_btn_and_link_refs([n["accessory"]])
                    cids.extend(ac)
                    urls.extend(au)
                if isinstance(n.get("components"), list):
                    cc, cu = _collect_btn_and_link_refs(n["components"])
                    cids.extend(cc)
                    urls.extend(cu)
                if isinstance(n.get("items"), list):
                    for it in n["items"]:
                        if isinstance(it, dict):
                            ic, iu = _collect_btn_and_link_refs(it.get("components"))
                            cids.extend(ic)
                            urls.extend(iu)
            return cids, urls

        def _collect_overflow_nodes(nodes):
            out = []
            for n in (nodes or []):
                if not isinstance(n, dict):
                    continue
                if n.get("type") == 25:
                    out.append(n)
                if isinstance(n.get("accessory"), dict):
                    out.extend(_collect_overflow_nodes([n["accessory"]]))
                if isinstance(n.get("components"), list):
                    out.extend(_collect_overflow_nodes(n["components"]))
                if isinstance(n.get("items"), list):
                    for it in n["items"]:
                        if isinstance(it, dict):
                            out.extend(_collect_overflow_nodes(it.get("components")))
            return out

        def _collect_hero_cids(nodes):
            out = []
            for n in (nodes or []):
                if not isinstance(n, dict):
                    continue
                if n.get("type") == 9 and isinstance(n.get("accessory"), dict):
                    acc = n["accessory"]
                    if acc.get("type") == 2 and acc.get("custom_id"):
                        out.append(str(acc["custom_id"]))
                if isinstance(n.get("components"), list):
                    out.extend(_collect_hero_cids(n["components"]))
            return out

        def _total_text_len(nodes):
            total = 0
            for n in (nodes or []):
                if not isinstance(n, dict):
                    continue
                if n.get("type") == 10 and isinstance(n.get("content"), str):
                    total += len(n["content"])
                if isinstance(n.get("components"), list):
                    total += _total_text_len(n["components"])
                if isinstance(n.get("items"), list):
                    for it in n["items"]:
                        if isinstance(it, dict):
                            total += _total_text_len(it.get("components"))
            return total

        async def _run():
            try:
                core._V2_OVERFLOW_DISABLED_UNTIL = 0.0
                core._V2_COLLAPSIBLE_DISABLED_UNTIL = 0.0

                sample_guild = types.SimpleNamespace(
                    id=7771, name="전체검증서버", icon=None, roles=[], channels=[],
                    text_channels=[], voice_channels=[], categories=[], members=[],
                    get_channel=lambda _c: None, get_role=lambda _r: None, get_member=lambda _m: None,
                )
                sample_user = types.SimpleNamespace(
                    id=8881, display_name="검증유저", name="verify", mention="<@8881>",
                    display_avatar=types.SimpleNamespace(url="https://cdn.discordapp.com/embed/avatars/0.png"),
                    guild_permissions=discord.Permissions.all(),
                )
                sample_ch = types.SimpleNamespace(id=9991, name="일반", mention="<#9991>", guild=sample_guild)
                sample_inter = types.SimpleNamespace(
                    user=sample_user, guild=sample_guild, guild_id=7771,
                    channel=sample_ch, channel_id=9991, client=MagicMock(), message=None, data={},
                )
                sample_emb = discord.Embed(title="🌟 전체 V2 버튼 점검", description="모든 기능 버튼 검증용 요약입니다.")
                sample_emb.add_field(name="📊 요약", value="항목 A\n항목 B\n항목 C", inline=False)
                sample_emb.add_field(name="📋 상세", value="세부 1\n세부 2", inline=False)

                # 1) Full Registry Sweep (all unique SafeView classes)
                skip_names = {"SafeView", "SafeLayoutView", "_V2EmbedCardView"}
                seen_cls = set()
                overflow_emitted = []
                checked_safe_views = 0

                for _name, v_cls in sorted(core.SAFE_VIEW_REGISTRY.items()):
                    if v_cls in seen_cls or v_cls.__name__ in skip_names:
                        continue
                    seen_cls.add(v_cls)
                    if not issubclass(v_cls, core.SafeView):
                        continue
                    inst = core.reconstruct_safe_view(v_cls, sample_inter)
                    if inst is None:
                        continue
                    checked_safe_views += 1
                    vname = v_cls.__name__

                    pre_rows = discord.ui.View.to_components(inst)
                    pre_cids, pre_urls = _collect_btn_and_link_refs(pre_rows)

                    inst.bind_v2_payload(embeds=[sample_emb])
                    v2_comps = inst.to_components()

                    self.assertLessEqual(core._count_v2_components(v2_comps), 40, f"{vname} exceeded 40 V2 components")
                    self.assertLessEqual(_total_text_len(v2_comps), 3950, f"{vname} exceeded 3950 TextDisplay chars")

                    v2_cids, v2_urls = _collect_btn_and_link_refs(v2_comps)
                    self.assertEqual(len(v2_cids), len(set(v2_cids)), f"{vname} duplicate custom_ids in V2: {v2_cids}")
                    self.assertEqual(set(pre_cids), set(v2_cids), f"{vname} lost/changed button custom_ids in V2")
                    self.assertEqual(set(pre_urls), set(v2_urls), f"{vname} lost/changed Link URLs in V2")

                    def _has_any_top_btn_or_ov_section(nodes):
                        for n in (nodes or []):
                            if not isinstance(n, dict):
                                continue
                            acc = n.get("accessory")
                            if n.get("type") == 9 and isinstance(acc, dict) and acc.get("type") in (2, 25):
                                return True
                            if isinstance(n.get("components"), list) and _has_any_top_btn_or_ov_section(n["components"]):
                                return True
                        return False

                    self.assertFalse(
                        _has_any_top_btn_or_ov_section(v2_comps),
                        f"{vname} must not place buttons or Overflow Menu inside header Section",
                    )
                    hero_cids = set(_collect_hero_cids(v2_comps))
                    ov_nodes = _collect_overflow_nodes(v2_comps)
                    if ov_nodes:
                        overflow_emitted.append(vname)
                    for mnode in ov_nodes:
                        groups = mnode.get("groups") or []
                        self.assertTrue(1 <= len(groups) <= 8, f"{vname} overflow groups out of range: {len(groups)}")
                        total_items = 0
                        for grp in groups:
                            for mi in (grp.get("components") or []):
                                self.assertEqual(mi.get("type"), 26, f"{vname} overflow child must be type 26")
                                st = mi.get("style")
                                self.assertIn(st, (1, 2, 3), f"{vname} invalid menu item style: {st}")
                                lbl = str(mi.get("label") or "")
                                self.assertTrue(1 <= len(lbl) <= 80, f"{vname} invalid menu item label length: {len(lbl)}")
                                if "description" in mi:
                                    self.assertLessEqual(len(str(mi["description"])), 100, f"{vname} description > 100")
                                if st in (1, 2):
                                    cid = str(mi.get("custom_id") or "")
                                    self.assertTrue(cid, f"{vname} style 1/2 missing custom_id")
                                    self.assertNotIn(cid, hero_cids, f"{vname} Hero CTA {cid} duplicated inside Overflow Menu")
                                else:
                                    url = str(mi.get("url") or "")
                                    self.assertTrue(url.startswith(("http://", "https://")), f"{vname} invalid link URL: {url}")
                                    self.assertNotIn("custom_id", mi, f"{vname} Link item must not carry custom_id")
                                total_items += 1
                        self.assertTrue(2 <= total_items <= 8, f"{vname} overflow total_items out of range: {total_items}")

                self.assertGreaterEqual(checked_safe_views, 100, f"Expected >=100 reconstructed SafeViews, got {checked_safe_views}")
                self.assertGreaterEqual(len(overflow_emitted), 60, f"Expected >=60 views emitting Overflow Menu, got {len(overflow_emitted)}: {overflow_emitted[:15]}")

                # 2) SafeLayoutView Overflow Menu (TicketWelcomeV2View)
                tw_view = tickets_cog.TicketWelcomeV2View(
                    rec={"ticket_no": 42, "status": "open", "subject": "문의 테스트", "details": "상세", "opener_id": 8881, "opener_name": "검증유저"},
                    cfg={"staff_role_id": None},
                )
                tw_comps = tw_view.to_components()
                self.assertTrue(core.has_v2_overflow_menu(tw_comps), "TicketWelcomeV2View must emit Overflow Menu (type 25)")
                tw_ov_nodes = _collect_overflow_nodes(tw_comps)
                tw_ov_map = {
                    str(mi.get("custom_id")): mi
                    for mn in tw_ov_nodes
                    for grp in (mn.get("groups") or [])
                    for mi in (grp.get("components") or [])
                }
                self.assertIn("norosi:TicketControlView:btn_add_member", tw_ov_map)
                self.assertIn("norosi:TicketControlView:btn_export_txt", tw_ov_map)
                self.assertIn("norosi:TicketControlView:btn_delete", tw_ov_map)
                self.assertEqual(tw_ov_map["norosi:TicketControlView:btn_delete"].get("style"), 2, "btn_delete must be Danger (style 2)")
                tw_all_cids, _ = _collect_btn_and_link_refs(tw_comps)
                for keep_cid in ("norosi:TicketControlView:btn_claim", "norosi:TicketControlView:btn_close", "norosi:TicketControlView:btn_reopen"):
                    self.assertIn(keep_cid, tw_all_cids)
                    self.assertNotIn(keep_cid, tw_ov_map)

                # ViewStore sync + belt-and-suspenders live dispatch for SafeLayoutView
                tw_mid = 999111222
                fake_vs = types.SimpleNamespace(_views={}, _synced_message_views={}, add_task=lambda _t: None)
                fake_state = types.SimpleNamespace(_view_store=fake_vs)
                core.sync_v2_overflow_view_store(tw_view, discord.Object(id=tw_mid), state=fake_state)
                self.assertIn((26, "norosi:TicketControlView:btn_delete"), fake_vs._views[tw_mid])

                fake_vs._views.clear()
                fake_vs._synced_message_views[tw_mid] = tw_view
                tw_dispatched = []
                tw_view._dispatch_item = lambda item, inter: tw_dispatched.append(item) or None
                dummy_bot = object.__new__(bot_mod.NorosiBot)
                dummy_bot._connection = fake_state
                dummy_bot._handled_interaction_ids = collections.OrderedDict()
                dummy_bot._hot_reload_in_progress = False
                dummy_bot.handle_persistent_button_fallback = AsyncMock()
                await bot_mod.NorosiBot.on_interaction(dummy_bot, types.SimpleNamespace(
                    id=777001,
                    type=discord.InteractionType.component,
                    data={"component_type": 26, "custom_id": "norosi:TicketControlView:btn_export_txt"},
                    message=types.SimpleNamespace(id=tw_mid),
                    user=sample_user,
                    response=types.SimpleNamespace(is_done=lambda: False),
                ))
                self.assertEqual(len(tw_dispatched), 1)
                self.assertIs(tw_dispatched[0], tw_view.btn_export_txt)
                dummy_bot.handle_persistent_button_fallback.assert_not_awaited()

                # HTTP 400/50035 fallback on SafeLayoutView
                class _Fake400(discord.HTTPException):
                    def __init__(self, msg):
                        Exception.__init__(self, msg)
                        self.status = 400
                        self.code = 50035
                        self.text = msg

                tw_sent = []

                async def _tw_send(**kw):
                    tw_sent.append(kw["view"].to_components())
                    if len(tw_sent) == 1:
                        raise _Fake400("Invalid Form Body: component type 25 not supported")
                    return types.SimpleNamespace(id=tw_mid)

                core._V2_OVERFLOW_DISABLED_UNTIL = 0.0
                await core.send_v2(types.SimpleNamespace(send=_tw_send), view=tw_view)
                self.assertEqual(len(tw_sent), 2)
                self.assertTrue(core.has_v2_overflow_menu(tw_sent[0]))
                self.assertFalse(core.has_v2_overflow_menu(tw_sent[1]))
                self.assertEqual(set(tw_all_cids), set(_collect_btn_and_link_refs(tw_sent[1])[0]))
                self.assertGreater(core._V2_OVERFLOW_DISABLED_UNTIL, time.monotonic())
                core._V2_OVERFLOW_DISABLED_UNTIL = 0.0

                # 3) Link Action Items (style == 3) on SponsorView & TermsPrivacyView
                for lv in (stats_cog.SponsorView(), stats_cog.TermsPrivacyView()):
                    lv.bind_v2_payload(embeds=[sample_emb])
                    lcomps = lv.to_components()
                    link_items = [
                        mi
                        for mn in _collect_overflow_nodes(lcomps)
                        for grp in (mn.get("groups") or [])
                        for mi in (grp.get("components") or [])
                        if mi.get("style") == 3
                    ]
                    self.assertGreaterEqual(len(link_items), 2, f"{lv.__class__.__name__} must have >=2 Link Menu Action Items")
                    for li in link_items:
                        self.assertEqual(li.get("type"), 26)
                        self.assertTrue(str(li.get("url") or "").startswith("https://"))
                        self.assertNotIn("custom_id", li)

                # 4) Engine Auto-Overflow (apply_v2_auto_overflow_menu): <5 inline, >=5 auto-overflow + opt-out (_v2_overflow_mode = "none")
                class _AdHocCompact4View(core.SafeView):
                    @discord.ui.button(label="실행", style=discord.ButtonStyle.success)
                    async def run_btn(self, i, b):
                        pass

                    @discord.ui.button(label="옵션", style=discord.ButtonStyle.primary)
                    async def opt_btn(self, i, b):
                        pass

                    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary)
                    async def refresh_btn(self, i, b):
                        pass

                    @discord.ui.button(label="🗑️ 전체 삭제", style=discord.ButtonStyle.danger)
                    async def delete_all_btn(self, i, b):
                        pass

                class _AdHocAutoView(_AdHocCompact4View):
                    @discord.ui.button(label="확인", style=discord.ButtonStyle.primary)
                    async def confirm_btn(self, i, b):
                        pass

                class _AdHocOptOutView(_AdHocAutoView):
                    _v2_overflow_mode = "none"

                compact4_v = _AdHocCompact4View()
                compact4_v.bind_v2_payload(embeds=[sample_emb])
                self.assertFalse(core.has_v2_overflow_menu(compact4_v.to_components()), "Compact <=4 button views must stay 1-click inline without overflow")

                auto_v = _AdHocAutoView()
                auto_pre_cids, _ = _collect_btn_and_link_refs(discord.ui.View.to_components(auto_v))
                auto_v.bind_v2_payload(embeds=[sample_emb])
                auto_comps = auto_v.to_components()
                self.assertTrue(core.has_v2_overflow_menu(auto_comps), "Auto-overflow must emit type 25 for 3 primary + 2 util/danger buttons (>=5 total)")
                auto_post_cids, _ = _collect_btn_and_link_refs(auto_comps)
                self.assertEqual(set(auto_pre_cids), set(auto_post_cids))

                auto_vs = types.SimpleNamespace(_views={}, _synced_message_views={}, add_task=lambda _t: None)
                core.sync_v2_overflow_view_store(auto_v, discord.Object(id=555666), state=types.SimpleNamespace(_view_store=auto_vs))
                self.assertIn((26, auto_v.refresh_btn.custom_id), auto_vs._views[555666])
                self.assertIn((26, auto_v.delete_all_btn.custom_id), auto_vs._views[555666])

                optout_v = _AdHocOptOutView()
                optout_v.bind_v2_payload(embeds=[sample_emb])
                self.assertFalse(core.has_v2_overflow_menu(optout_v.to_components()), "_v2_overflow_mode='none' must disable auto-overflow")
            finally:
                core.SAFE_VIEW_REGISTRY.pop("_AdHocCompact4View", None)
                core.SAFE_VIEW_REGISTRY.pop("_AdHocAutoView", None)
                core.SAFE_VIEW_REGISTRY.pop("_AdHocOptOutView", None)
                core._V2_OVERFLOW_DISABLED_UNTIL = orig_ov_until
                core._V2_COLLAPSIBLE_DISABLED_UNTIL = orig_co_until

        asyncio.run(_run())

    def test_v2_complete_modernization_webhooks_modals_color_picker_media_obfuscation_and_user_install(self):
        import ast
        import asyncio
        import types
        from pathlib import Path
        from unittest.mock import AsyncMock
        import discord
        import core

        async def _run():
            import bot as bot_mod
            import cogs.community as comm_cog
            import cogs.economy as eco_cog
            import cogs.emoji_upscale as up_cog
            import cogs.fishing as fish_cog
            import cogs.gacha as gacha_cog
            import cogs.help as help_cog
            import cogs.logger as logger_cog
            import cogs.roles as roles_cog
            import cogs.stats as stats_cog
            import cogs.tickets as tickets_cog

            orig_cp_until = core._V2_COLOR_PICKER_DISABLED_UNTIL
            orig_ov_until = core._V2_OVERFLOW_DISABLED_UNTIL
            orig_co_until = core._V2_COLLAPSIBLE_DISABLED_UNTIL
            try:
                core._V2_COLOR_PICKER_DISABLED_UNTIL = 0.0
                core._V2_OVERFLOW_DISABLED_UNTIL = 0.0
                core._V2_COLLAPSIBLE_DISABLED_UNTIL = 0.0

                # 1) Sticky webhook V2 + silent=True & use_embed=False plain-text contract
                sent_wh_calls = []

                async def _cap_send(**kw):
                    sent_wh_calls.append(kw)
                    return types.SimpleNamespace(id=99000 + len(sent_wh_calls))

                fake_wh = types.SimpleNamespace(
                    id=881,
                    name="무로시",
                    token="tok-s",
                    avatar=None,
                    user=types.SimpleNamespace(id=777),
                    send=AsyncMock(side_effect=_cap_send),
                )
                perms = types.SimpleNamespace(manage_webhooks=True, send_messages=True, embed_links=True, view_channel=True)
                guild = types.SimpleNamespace(id=123, name="테스트서버", me=types.SimpleNamespace(id=777, display_avatar=None, avatar=None))
                ch = types.SimpleNamespace(id=456, name="공지", guild=guild, permissions_for=lambda _m: perms, webhooks=AsyncMock(return_value=[fake_wh]), create_webhook=AsyncMock(return_value=fake_wh))
                guild.get_channel = lambda cid: ch if cid == 456 else None
                fake_bot = types.SimpleNamespace(user=guild.me)
                comm_cog._STICKY_WEBHOOK_CACHE.clear()
                try:
                    await comm_cog._send_sticky_via_webhook(ch, {"title": "고정", "content": "본문", "use_embed": True}, guild=guild, bot=fake_bot)
                    self.assertTrue(sent_wh_calls[-1].get("silent"))
                    self.assertTrue(core.is_layout_view(sent_wh_calls[-1].get("view")))
                    await comm_cog._send_sticky_via_webhook(ch, {"title": "텍스트", "content": "본문", "use_embed": False}, guild=guild, bot=fake_bot)
                    self.assertTrue(sent_wh_calls[-1].get("silent"))
                    self.assertIn("텍스트", sent_wh_calls[-1].get("content", ""))
                finally:
                    comm_cog._STICKY_WEBHOOK_CACHE.clear()

                # 2) 100% SafeModal sweep across repo (intro + field descriptions <= 100 chars)
                modal_files = ["bot.py"] + sorted(str(p) for p in Path("cogs").glob("*.py"))
                modal_count = 0
                for fp in modal_files:
                    tree = ast.parse(Path(fp).read_text(encoding="utf-8"), fp)
                    for node in tree.body:
                        if not isinstance(node, ast.ClassDef):
                            continue
                        is_sm = any(
                            (isinstance(b, ast.Attribute) and b.attr == "SafeModal")
                            or (isinstance(b, ast.Name) and b.id == "SafeModal")
                            for b in node.bases
                        )
                        if not is_sm:
                            continue
                        modal_count += 1
                        attrs = {
                            t.id: stmt.value
                            for stmt in node.body
                            if isinstance(stmt, ast.Assign)
                            for t in stmt.targets
                            if isinstance(t, ast.Name)
                        }
                        self.assertIn("_modal_intro", attrs, f"{fp}:{node.name} missing _modal_intro")
                        self.assertIn("_modal_field_descriptions", attrs, f"{fp}:{node.name} missing _modal_field_descriptions")
                        intro_val = ast.literal_eval(attrs["_modal_intro"])
                        self.assertTrue(isinstance(intro_val, str) and intro_val.strip(), f"{fp}:{node.name} empty _modal_intro")
                        desc_val = ast.literal_eval(attrs["_modal_field_descriptions"])
                        self.assertTrue(isinstance(desc_val, dict) and desc_val, f"{fp}:{node.name} empty _modal_field_descriptions")
                        for dk, dv in desc_val.items():
                            self.assertLessEqual(len(str(dv)), 100, f"{fp}:{node.name}.{dk} description > 100 chars")
                self.assertGreaterEqual(modal_count, 93)

                # 3) Color Picker (type 28), #000000 (0) parsing, and HTTP 400 TextInput fallback
                dummy_custom_view = types.SimpleNamespace(cur_hex="#38BDF8")
                cp_modal = eco_cog.ProfileCustomHexModal(dummy_custom_view)
                cp_comps = cp_modal.to_components()
                self.assertLessEqual(len(cp_comps), 5)
                self.assertTrue(
                    any(
                        c.get("type") == 18 and isinstance(c.get("component"), dict) and c["component"].get("type") == 28
                        for c in cp_comps
                    ),
                    "ProfileCustomHexModal must emit Color Picker type 28 inside Label",
                )
                dummy_w_view = types.SimpleNamespace(cfg={})
                wb_modal = comm_cog.WelcomeBannerCardModal(dummy_w_view)
                wb_comps = wb_modal.to_components()
                self.assertEqual(len(wb_comps), 5)
                self.assertTrue(
                    any(
                        c.get("type") == 18 and isinstance(c.get("component"), dict) and c["component"].get("type") == 28
                        for c in wb_comps
                    ),
                    "WelcomeBannerCardModal must emit Color Picker type 28",
                )
                # #000000 rgb int 0 must parse correctly (not falsy-dropped)
                cid_hex = cp_modal.hex_input.custom_id
                fake_inter_black = types.SimpleNamespace(
                    data={"components": [{"type": 18, "component": {"type": 28, "custom_id": cid_hex, "value": 0}}]}
                )
                self.assertEqual(core.parse_color_picker_hex(fake_inter_black, cid_hex), "#000000")
                # HTTP 400 rejection falls back to TextInput
                resp_400 = types.SimpleNamespace(status=400, reason="Bad Request")
                seen_modal_types = []

                async def _mock_send_modal(m):
                    seen_modal_types.append(
                        any(
                            c.get("type") == 18 and isinstance(c.get("component"), dict) and c["component"].get("type") == 28
                            for c in m.to_components()
                        )
                    )
                    if len(seen_modal_types) == 1:
                        raise discord.HTTPException(resp_400, "component type 28 color picker invalid")

                fake_modal_inter = types.SimpleNamespace(
                    response=types.SimpleNamespace(is_done=lambda: False, send_modal=AsyncMock(side_effect=_mock_send_modal)),
                    user=types.SimpleNamespace(id=1),
                )
                ok_sent = await core.safe_send_modal(fake_modal_inter, eco_cog.ProfileCustomHexModal(dummy_custom_view))
                self.assertTrue(ok_sent)
                self.assertEqual(seen_modal_types, [True, False])

                # 4) MediaGallery description/spoiler, Container.spoiler, Thumbnail.size, header Section Overflow Menu + flatten
                emb_m = discord.Embed(title="미디어 테스트", description="설명")
                emb_m.set_thumbnail(url="https://example.com/t.png")
                v2_media = core.build_v2_components_from_payload(
                    [emb_m],
                    media_items=[
                        {"url": "attachment://a.png", "description": "🌸 특훈 전", "spoiler": True},
                        {"url": "attachment://b.png", "description": "✨ 특훈 후"},
                    ],
                    spoiler=True,
                    thumbnail_size=2,
                )
                c0 = v2_media[0]
                self.assertTrue(c0["spoiler"])
                sec0 = c0["components"][0]
                self.assertEqual(sec0["accessory"]["size"], 2)
                mg = next(n for n in c0["components"] if n.get("type") == 12)
                self.assertEqual(mg["items"][0]["description"], "🌸 특훈 전")
                self.assertTrue(mg["items"][0]["spoiler"])
                self.assertEqual(mg["items"][1]["description"], "✨ 특훈 후")

                # Header Section Overflow Menu (type 25) + flatten
                ov_sample = [{
                    "type": 17,
                    "components": [
                        {
                            "type": 9,
                            "components": [{"type": 10, "content": "# 제목"}],
                            "accessory": {
                                "type": 25,
                                "groups": [{"components": [{"type": 26, "label": "메뉴1", "custom_id": "m1"}]}],
                            },
                        }
                    ],
                }]
                flattened = core.flatten_v2_overflow_menus(ov_sample)
                flat_kids = flattened[0]["components"]
                self.assertFalse(any(k.get("type") == 9 and k.get("accessory", {}).get("type") == 25 for k in flat_kids))
                self.assertTrue(any(k.get("type") == 1 and any(b.get("custom_id") == "m1" for b in k.get("components", [])) for k in flat_kids))

                # 5) CHANNEL_OBFUSCATED (1 << 17 / "___hidden___") masking & non-caching
                obf_ch = types.SimpleNamespace(name="___hidden___", flags=types.SimpleNamespace(value=core.DISCORD_CHANNEL_OBFUSCATED_FLAG))
                self.assertTrue(core.is_obfuscated_channel(obf_ch))
                self.assertEqual(core.format_channel_display_name(obf_ch), "🔒 비공개 채널")
                core.register_plain_mention_name("channel", 987654321, "___hidden___")
                self.assertNotIn(987654321, getattr(core, "_PLAIN_CHANNEL_NAMES", {}))

                # 6) 4 polished SafeLayoutViews (bottom ActionRow, zero top buttons) + responsive thumbnail & no double separators
                tp_no_thumb = tickets_cog.TicketPanelV2View(title="문의", description="안내", button_label="열기", thumbnail_url=None)
                tp_c0 = tp_no_thumb.to_components()[0]
                self.assertEqual(tp_c0["components"][0]["type"], 10)
                self.assertFalse(any(k.get("type") == 9 and (k.get("accessory") or {}).get("type") in (2, 25) for k in tp_c0["components"]))
                self.assertEqual(tp_c0["components"][-1]["type"], 1)
                self.assertTrue(any(b.get("custom_id") == tp_no_thumb.btn_open_ticket.custom_id for b in tp_c0["components"][-1]["components"]))

                # Responsive medium thumbnail (size == 2, Medium Responsive) for dense header text (>= 160 chars)
                dense_thumb_emb = discord.Embed(title="상세 안내 패널", description="가" * 180)
                dense_thumb_emb.set_thumbnail(url="https://example.com/dense.png")
                dense_v2 = core.build_v2_components_from_payload([dense_thumb_emb])
                self.assertEqual(dense_v2[0]["components"][0]["type"], 9)
                self.assertEqual(dense_v2[0]["components"][0]["accessory"]["type"], 11)
                self.assertEqual(dense_v2[0]["components"][0]["accessory"].get("size"), 2)

                # Zero consecutive double Separator (type 14) nodes
                def _has_double_sep(nodes):
                    prev_sep = False
                    for n in (nodes or []):
                        if not isinstance(n, dict):
                            continue
                        is_sep = (n.get("type") == 14)
                        if is_sep and prev_sep:
                            return True
                        prev_sep = is_sep
                        if isinstance(n.get("components"), list) and _has_double_sep(n["components"]):
                            return True
                    return False

                self.assertFalse(_has_double_sep(tp_c0["components"]))
                self.assertFalse(_has_double_sep(dense_v2[0]["components"]))

                tc_sum = tickets_cog.TicketCloseSummaryV2View(close_embed=discord.Embed(title="종료", description="완료"))
                tc_btns = [b for k in tc_sum.to_components()[0]["components"] if k.get("type") == 1 for b in k["components"]]
                del_btn = next(b for b in tc_btns if "삭제" in b.get("label", ""))
                self.assertEqual(del_btn["style"], discord.ButtonStyle.danger.value)

                rr_roles = [{"role_id": 100 + i, "role_name": f"역할{i}", "emoji": "🎭"} for i in range(7)]
                rr_v = roles_cog.ReactionRolePanelV2View(rr_roles, title="많은 역할")
                self.assertTrue(any(k.get("type") == 24 for k in rr_v.to_components()[0]["components"]))
                rr_v._v2_collapsible_disabled = True
                self.assertFalse(any(k.get("type") == 24 for k in rr_v.to_components()[0]["components"]))

                ann_v = logger_cog.AnnouncementV2View(
                    "공지", "내용", banner_url="https://example.com/b.png", banner_description="배너 설명", spoiler=True
                )
                ann_c0 = ann_v.to_components()[0]
                self.assertTrue(ann_c0["spoiler"])
                ann_mg = next(k for k in ann_c0["components"] if k.get("type") == 12)
                self.assertEqual(ann_mg["items"][0]["description"], "배너 설명")

                # 7) 20 MiB upload constants & @core.user_installable_command contexts
                self.assertEqual(core.DISCORD_DEFAULT_UPLOAD_LIMIT_BYTES, 20 * 1024 * 1024)
                self.assertEqual(bot_mod.MAX_BOT_BANNER_BYTES, 20 * 1024 * 1024)
                self.assertEqual(up_cog.MAX_CDN_DOWNLOAD_BYTES, 20 * 1024 * 1024)
                self.assertEqual(tickets_cog._TICKET_MAX_UPLOAD_BYTES, 20 * 1024 * 1024)

                for cmd_obj in (
                    help_cog.HelpCog.help_cmd,
                    eco_cog.ProfileCardStandaloneCog.profile_card_slash,
                    gacha_cog.GachaCog.proseka_pull_cmd,
                    gacha_cog.GachaCog.card_pokedex_cmd,
                    gacha_cog.GachaCog.event_forecast_cmd,
                    gacha_cog.GachaCog.proseka_event_cmd,
                    stats_cog.StatsCog.sponsor_cmd,
                    stats_cog.StatsCog.invite_cmd,
                    stats_cog.StatsCog.terms_privacy_cmd,
                    stats_cog.StatsCog.accurate_weather_cmd,
                    fish_cog.FishingStandaloneCog.slash_fishing_ranking_standalone,
                ):
                    self.assertTrue(cmd_obj.allowed_installs.user, f"{cmd_obj.name} should allow user install")
                    self.assertTrue(cmd_obj.allowed_contexts.dm_channel, f"{cmd_obj.name} should allow DM context")
            finally:
                core._V2_COLOR_PICKER_DISABLED_UNTIL = orig_cp_until
                core._V2_OVERFLOW_DISABLED_UNTIL = orig_ov_until
                core._V2_COLLAPSIBLE_DISABLED_UNTIL = orig_co_until

        asyncio.run(_run())

    def test_chat_archive_export_deleted_channel_audit_extract_and_admin_only(self):
        import asyncio
        import datetime
        import json
        import os
        import tempfile
        import time
        import types
        from unittest.mock import AsyncMock, patch
        import discord
        import core
        import chat_archive_core
        import cogs.logger as logger_cog

        async def _run():
            tmp_dir = tempfile.TemporaryDirectory()
            orig_db = chat_archive_core.CHAT_ARCHIVE_DB_PATH
            orig_data_file = core.DATA_FILE
            orig_counts = dict(chat_archive_core._insert_counts)
            try:
                tmp_db = os.path.join(tmp_dir.name, "test_archive.sqlite3")
                tmp_data = os.path.join(tmp_dir.name, "test_ddays_data.json")
                chat_archive_core.CHAT_ARCHIVE_DB_PATH = tmp_db
                core.DATA_FILE = tmp_data
                chat_archive_core._insert_counts.clear()
                chat_archive_core.init_db()

                gid = 77001
                cid_live = 88001
                cid_del = 88002
                cid_excl = 88003
                cid_log = 88009

                # 1) Strict server-admin gating (DM / non-admin / manage_messages-only rejected; administrator & owner allowed)
                fake_guild = types.SimpleNamespace(id=gid, name="아카이브테스트서버", owner_id=1001, me=None)
                inter_dm = types.SimpleNamespace(guild=None, user=types.SimpleNamespace(id=1001, guild_permissions=types.SimpleNamespace(administrator=True)))
                inter_member = types.SimpleNamespace(guild=fake_guild, user=types.SimpleNamespace(id=2002, guild_permissions=types.SimpleNamespace(administrator=False, manage_messages=False)))
                inter_mod = types.SimpleNamespace(guild=fake_guild, user=types.SimpleNamespace(id=2003, guild_permissions=types.SimpleNamespace(administrator=False, manage_messages=True)))
                inter_admin = types.SimpleNamespace(guild=fake_guild, user=types.SimpleNamespace(id=3003, guild_permissions=types.SimpleNamespace(administrator=True)))
                inter_owner = types.SimpleNamespace(guild=fake_guild, user=types.SimpleNamespace(id=1001, guild_permissions=types.SimpleNamespace(administrator=False)))

                self.assertFalse(logger_cog._is_strict_server_admin(inter_dm))
                self.assertFalse(logger_cog._is_strict_server_admin(inter_member))
                self.assertFalse(logger_cog._is_strict_server_admin(inter_mod))
                self.assertTrue(logger_cog._is_strict_server_admin(inter_admin))
                self.assertTrue(logger_cog._is_strict_server_admin(inter_owner))

                # 2) Config gating & SQLite archive lifecycle
                data = {"server_logs": {str(gid): {"enabled": True, "channel_id": cid_log}}}
                chat_archive_core.set_archive_config(data, gid, enabled=True, excluded_channel_ids=[cid_excl], retention_days=90, max_messages_per_guild=5000)
                core.save_data(data)
                self.assertFalse(chat_archive_core.is_channel_archived(gid, cid_excl, None, data))
                self.assertFalse(chat_archive_core.is_channel_archived(gid, cid_log, None, data))
                self.assertFalse(chat_archive_core.is_channel_archived(gid, cid_live, None, data, is_bot=True))
                self.assertTrue(chat_archive_core.is_channel_archived(gid, cid_del, None, data))

                now_ts = int(time.time())
                chat_archive_core.record_message(
                    guild_id=gid, channel_id=cid_del, channel_name="비밀회의실", message_id=101,
                    author_id=501, author_name="alice", author_display_name="앨리스",
                    content="첫 번째 대화 token=secret_abc123", created_at=now_ts - 60,
                )
                chat_archive_core.record_message(
                    guild_id=gid, channel_id=cid_del, channel_name="비밀회의실", message_id=102,
                    author_id=502, author_name="bob", author_display_name="밥",
                    content="두 번째 대화 안녕하세요", created_at=now_ts - 30,
                )
                chat_archive_core.mark_message_edited(102, "수정된 두 번째 대화 안녕하세요")
                chat_archive_core.mark_messages_deleted([101])
                chat_archive_core.mark_channel_deleted(gid, cid_del, channel_name="비밀회의실")

                arch_chs = chat_archive_core.list_archived_channels(gid)
                self.assertEqual(len(arch_chs), 1)
                self.assertTrue(arch_chs[0]["is_deleted"])
                self.assertEqual(arch_chs[0]["message_count"], 2)

                filtered = chat_archive_core.query_archived_messages(gid, cid_del, keyword="수정된")
                self.assertEqual(len(filtered), 1)
                self.assertEqual(filtered[0]["message_id"], 102)
                self.assertIsNotNone(filtered[0]["edited_at"])

                all_del_msgs = chat_archive_core.query_archived_messages(gid, cid_del)
                with patch.dict(os.environ, {"GITHUB_WEBHOOK_SECRET": "secret_abc123"}):
                    txt_b = chat_archive_core.format_transcript_txt("테스트서버", "비밀회의실", cid_del, all_del_msgs, is_deleted_channel=True)
                    json_b = chat_archive_core.format_transcript_json("테스트서버", "비밀회의실", cid_del, all_del_msgs, is_deleted_channel=True)
                txt_s = txt_b.decode("utf-8")
                self.assertIn("삭제된 채널", txt_s)
                self.assertIn("[삭제됨]", txt_s)
                self.assertIn("[수정됨]", txt_s)
                self.assertNotIn("secret_abc123", txt_s)
                parsed_j = json.loads(json_b.decode("utf-8"))
                self.assertTrue(parsed_j["is_deleted_channel"])
                self.assertEqual(parsed_j["message_count"], 2)

                # 3) Feature #1: Live channel.history() export (ephemeral=True) + non-admin rejection
                sent_followups = []

                class _FakeFollowup:
                    async def send(self, **kw):
                        sent_followups.append(kw)
                        return types.SimpleNamespace(id=9001)

                class _FakeLiveCh:
                    id = cid_live
                    name = "일반채팅"

                    def permissions_for(self, _m):
                        return types.SimpleNamespace(view_channel=True, read_message_history=True)

                    async def history(self, **_kw):
                        yield types.SimpleNamespace(
                            id=201,
                            author=types.SimpleNamespace(id=501, name="alice", display_name="앨리스", bot=False),
                            webhook_id=None,
                            content="실시간 추출 메시지",
                            attachments=[],
                            stickers=[],
                            embeds=[],
                            components=[],
                            reference=None,
                            created_at=datetime.datetime.now(datetime.timezone.utc),
                            edited_at=None,
                        )

                live_ch = _FakeLiveCh()
                fake_guild.get_channel = lambda cid: live_ch if cid == cid_live else (fake_log_ch if cid == cid_log else None)
                fake_guild.get_channel_or_thread = fake_guild.get_channel

                deny_resp = []
                inter_deny = types.SimpleNamespace(
                    guild=fake_guild,
                    user=types.SimpleNamespace(id=2002, guild_permissions=types.SimpleNamespace(administrator=False, manage_messages=True)),
                    response=types.SimpleNamespace(is_done=lambda: False, send_message=AsyncMock(side_effect=lambda **kw: deny_resp.append(kw))),
                    followup=_FakeFollowup(),
                )
                await logger_cog._export_live_channel_history(inter_deny, live_ch, limit=50)
                self.assertEqual(len(deny_resp), 1)
                self.assertTrue(deny_resp[0].get("ephemeral"))
                self.assertEqual(len(sent_followups), 0)

                inter_ok = types.SimpleNamespace(
                    guild=fake_guild,
                    user=types.SimpleNamespace(id=3003, guild_permissions=types.SimpleNamespace(administrator=True)),
                    response=types.SimpleNamespace(is_done=lambda: True),
                    followup=_FakeFollowup(),
                )
                await logger_cog._export_live_channel_history(inter_ok, live_ch, limit=50, fmt="txt")
                self.assertEqual(len(sent_followups), 1)
                self.assertTrue(sent_followups[-1].get("ephemeral"))
                self.assertIn("실시간 추출 메시지", sent_followups[-1]["file"].fp.read().decode("utf-8"))

                # 4) Feature #2: Archived export for a DELETED channel (SQLite + RAM cache merge)
                fake_bot = types.SimpleNamespace(user=types.SimpleNamespace(id=999), get_guild=lambda _g: fake_guild)
                cog = logger_cog.LoggerCog(fake_bot)
                cog._recent_messages[103] = {
                    "id": 103, "guild_id": gid, "channel_id": cid_del, "author_id": 503,
                    "author_name": "charlie", "author_display_name": "찰리", "content": "RAM 캐시에만 있던 마지막 대화",
                    "created_unix": now_ts - 5,
                }
                await logger_cog._export_archived_channel_history(inter_ok, cog, channel_id=cid_del, fmt="txt")
                self.assertEqual(len(sent_followups), 2)
                arch_out = sent_followups[-1]["file"].fp.read().decode("utf-8")
                self.assertIn("첫 번째 대화", arch_out)
                self.assertIn("RAM 캐시에만 있던 마지막 대화", arch_out)

                # 5) Feature #3: on_guild_channel_delete attaches transcript backup file to audit log
                ch_del_sent = []
                fake_log_ch = types.SimpleNamespace(
                    id=cid_log, name="감사로그", guild=fake_guild,
                    permissions_for=lambda _m: types.SimpleNamespace(manage_webhooks=False, send_messages=True, embed_links=True, view_channel=True, read_message_history=True),
                    webhooks=AsyncMock(return_value=[]),
                    create_webhook=AsyncMock(),
                    send=AsyncMock(side_effect=lambda **kw: ch_del_sent.append(kw)),
                )
                deleted_ch_obj = types.SimpleNamespace(
                    id=cid_del, name="비밀회의실", guild=fake_guild, type=discord.ChannelType.text,
                    category=None, topic="주제", slowmode_delay=0, nsfw=False, bitrate=0, user_limit=0,
                    available_tags=[], overwrites={},
                )
                fake_disp = types.SimpleNamespace(send=AsyncMock(side_effect=lambda **kw: ch_del_sent.append(kw)))
                with (
                    patch.object(core, "get_cached_data_ro", return_value=data),
                    patch.object(cog, "_get_log_channel", return_value=fake_disp),
                    patch.object(cog, "_fetch_recent_audit_entry", AsyncMock(return_value=None)),
                ):
                    await cog.on_guild_channel_delete(deleted_ch_obj)
                self.assertEqual(len(ch_del_sent), 1)
                self.assertIn("file", ch_del_sent[0])
                self.assertEqual(ch_del_sent[0]["file"].filename, f"deleted_channel_{cid_del}_transcript.txt")
                bk_txt = ch_del_sent[0]["file"].fp.read().decode("utf-8")
                self.assertIn("RAM 캐시에만 있던 마지막 대화", bk_txt)
                self.assertNotIn(103, cog._recent_messages)

                # 6) Feature #4: Reverse extraction from existing V1 + V2 audit log channel + bulk-delete .txt attachment
                fake_att = types.SimpleNamespace(
                    filename=f"deleted_messages_{cid_del}.txt",
                    size=64,
                    read=AsyncMock(return_value="대량삭제 백업 줄: 복원 성공".encode("utf-8")),
                )

                class _FakeAuditLogCh:
                    id = cid_log
                    name = "감사로그"

                    def permissions_for(self, _m):
                        return types.SimpleNamespace(view_channel=True, read_message_history=True)

                    async def history(self, **_kw):
                        yield types.SimpleNamespace(
                            id=301,
                            content="",
                            embeds=[discord.Embed(title="🗑️ 메시지 삭제", description=f"📢 **채널:** <#{cid_del}>\n원본: V1 삭제 로그 내용")],
                            components=[],
                            attachments=[],
                            jump_url="https://discord.com/channels/1/2/301",
                            created_at=datetime.datetime.now(datetime.timezone.utc),
                        )
                        yield types.SimpleNamespace(
                            id=302,
                            content="",
                            embeds=[],
                            components=[{"type": 17, "components": [{"type": 10, "content": f"## 🗑️ 메시지 대량 삭제\n채널: <#{cid_del}> (V2 로그)"}]}],
                            attachments=[fake_att],
                            jump_url="https://discord.com/channels/1/2/302",
                            created_at=datetime.datetime.now(datetime.timezone.utc),
                        )

                audit_ch_obj = _FakeAuditLogCh()
                fake_guild.get_channel = lambda cid: audit_ch_obj if cid == cid_log else None
                fake_guild.get_channel_or_thread = fake_guild.get_channel
                with patch.object(core, "get_cached_data_ro", return_value=data):
                    await logger_cog._export_audit_log_reverse_extract(inter_ok, target_channel_id=cid_del, scan_limit=100, fmt="txt")
                self.assertEqual(len(sent_followups), 3)
                rev_txt = sent_followups[-1]["file"].fp.read().decode("utf-8")
                self.assertIn("V1 삭제 로그 내용", rev_txt)
                self.assertIn("V2 로그", rev_txt)
                self.assertIn("대량삭제 백업 줄: 복원 성공", rev_txt)

                # 7) Deleted channel discovery parser (V1 + V2, ignores live channels) & 4-source merge + selectable dropdown + autocomplete
                cid_del_v2 = 88004
                cid_del_discord = 88005
                fake_guild.channels = [live_ch, audit_ch_obj]
                fake_guild.threads = []
                fake_guild.me = types.SimpleNamespace(guild_permissions=types.SimpleNamespace(view_audit_log=True))

                async def _fake_audit_logs(**_kw):
                    yield types.SimpleNamespace(
                        target=types.SimpleNamespace(id=cid_del_discord, name="구음성방"),
                        before=types.SimpleNamespace(name="구음성방"),
                        created_at=datetime.datetime.now(datetime.timezone.utc),
                    )
                    yield types.SimpleNamespace(
                        target=types.SimpleNamespace(id=cid_live, name="일반채팅"),
                        before=types.SimpleNamespace(name="일반채팅"),
                        created_at=datetime.datetime.now(datetime.timezone.utc),
                    )

                fake_guild.audit_logs = _fake_audit_logs
                parsed_del = chat_archive_core.parse_deleted_channels_from_audit_messages(
                    [
                        types.SimpleNamespace(
                            id=401, content="",
                            embeds=[discord.Embed(title="➖ 채널 삭제", description=f"📢 **삭제된 채널:** `#옛자유방` (**ID: `{cid_del_v2}`**)")],
                            components=[], created_at=datetime.datetime.now(datetime.timezone.utc),
                        ),
                        types.SimpleNamespace(
                            id=402, content="", embeds=[],
                            components=[{"type": 17, "components": [{"type": 10, "content": f"채널 <#{cid_live}> (`#일반채팅`) 및 <#{cid_del}> (`#비밀회의실`)"}]}],
                            created_at=datetime.datetime.now(datetime.timezone.utc),
                        ),
                    ],
                    existing_channel_ids={cid_live, cid_log},
                )
                parsed_ids = {int(c["channel_id"]) for c in parsed_del}
                self.assertIn(cid_del_v2, parsed_ids)
                self.assertIn(cid_del, parsed_ids)
                self.assertNotIn(cid_live, parsed_ids)

                logger_cog._DELETED_CHANNELS_SCAN_CACHE.clear()
                cog._recent_messages[104] = {
                    "id": 104, "guild_id": gid, "channel_id": cid_del_v2, "author_id": 504,
                    "author_name": "dana", "author_display_name": "다나", "content": "캐시 메시지",
                    "created_unix": now_ts - 10,
                }
                with patch.object(core, "get_cached_data_ro", return_value=data):
                    discovered = await logger_cog._discover_deleted_channels(fake_guild, cog, force_refresh=True, limit=25)
                disc_map = {int(c["channel_id"]): c for c in discovered}
                self.assertIn(cid_del, disc_map)
                self.assertIn(cid_del_discord, disc_map)
                self.assertIn(cid_del_v2, disc_map)
                self.assertNotIn(cid_live, disc_map)
                self.assertIn("archive", disc_map[cid_del]["sources"])
                self.assertIn("discord_audit", disc_map[cid_del_discord]["sources"])
                self.assertIn("ram_cache", disc_map[cid_del_v2]["sources"])

                # Autocomplete: admin gets choices, non-admin gets []
                ac_admin = await cog.chat_history_deleted_channel_autocomplete(inter_admin, "비밀")
                self.assertTrue(any(c.value == str(cid_del) for c in ac_admin))
                ac_member = await cog.chat_history_deleted_channel_autocomplete(inter_member, "")
                self.assertEqual(ac_member, [])

                # 8) chat_only pure chat export (excludes bots, attachment-only, headers, IDs, [삭제됨]/[수정됨] tags)
                chat_archive_core.record_message(
                    guild_id=gid, channel_id=cid_del, channel_name="비밀회의실", message_id=105,
                    author_id=900, author_name="bot", author_display_name="봇계정", is_bot=True,
                    content="봇 안내 메시지입니다", created_at=now_ts - 20,
                )
                chat_archive_core.record_message(
                    guild_id=gid, channel_id=cid_del, channel_name="비밀회의실", message_id=106,
                    author_id=502, author_name="bob", author_display_name="밥", is_bot=False,
                    content="   ", attachments=["img.png (https://example.com/img.png)"], created_at=now_ts - 15,
                )
                with patch.dict(os.environ, {"GITHUB_WEBHOOK_SECRET": "secret_abc123"}):
                    co_bytes, co_cnt = chat_archive_core.format_chat_only_txt(chat_archive_core.query_archived_messages(gid, cid_del))
                co_txt = co_bytes.decode("utf-8")
                self.assertEqual(co_cnt, 2)
                self.assertIn("앨리스: 첫 번째 대화", co_txt)
                self.assertIn("밥: 수정된 두 번째 대화 안녕하세요", co_txt)
                self.assertNotIn("secret_abc123", co_txt)
                self.assertNotIn("봇 안내 메시지입니다", co_txt)
                self.assertNotIn("===", co_txt)
                self.assertNotIn("ID:", co_txt)
                self.assertNotIn("[삭제됨]", co_txt)
                self.assertNotIn("[수정됨]", co_txt)

                await logger_cog._export_archived_channel_history(inter_ok, cog, channel_id=cid_del, fmt="chat_only")
                self.assertTrue(sent_followups[-1]["file"].filename.endswith("_only.txt"))
                co_export_txt = sent_followups[-1]["file"].fp.read().decode("utf-8")
                self.assertIn("앨리스: 첫 번째 대화", co_export_txt)
                self.assertNotIn("봇 안내 메시지입니다", co_export_txt)

                # 9) Privacy deletion hooks (user & guild)
                u_res = core.delete_all_user_data(501)
                self.assertTrue(any("채팅 아카이브" in s for s in u_res["removed_sections"]))
                self.assertEqual(len(chat_archive_core.query_archived_messages(gid, cid_del, author_id=501)), 0)
                self.assertEqual(len(chat_archive_core.query_archived_messages(gid, cid_del, author_id=502)), 2)

                g_res = core.delete_all_guild_data(gid)
                self.assertTrue(any("채팅 내역 아카이브" in s for s in g_res["removed_sections"]))
                self.assertEqual(chat_archive_core.get_guild_archive_stats(gid)["total_messages"], 0)

                # 10) New SafeModals & SafeViews V2 invariants (including del_ch_select & modal name prefill)
                for m_cls in (logger_cog.ChatArchiveConfigModal, logger_cog.ChatHistoryExportModal, logger_cog.ChatHistoryAuditExtractModal):
                    m = m_cls()
                    self.assertTrue(str(m._modal_intro or "").strip())
                    self.assertTrue(bool(m._modal_field_descriptions))
                    for dv in m._modal_field_descriptions.values():
                        self.assertLessEqual(len(str(dv)), 100)
                    self.assertLessEqual(len(m.to_components()), 5)
                exp_modal = logger_cog.ChatHistoryExportModal()
                self.assertIn("chat_only", [o.value for o in exp_modal.format_radio.options])
                audit_modal_prefill = logger_cog.ChatHistoryAuditExtractModal(default_channel_id=cid_del, default_channel_name="비밀회의실")
                self.assertEqual(audit_modal_prefill.target_channel_id.default, str(cid_del))
                self.assertEqual(audit_modal_prefill.target_channel_name.default, "비밀회의실")

                hv = logger_cog.ChatArchiveHubView(
                    guild=fake_guild,
                    deleted_channels=discovered,
                    selected_channel_id=cid_del,
                    selected_channel_name="비밀회의실",
                    selected_channel_is_deleted=True,
                )
                del_select = next(it for it in hv.children if getattr(it, "custom_id", "") == "norosi:ChatArchiveHubView:del_ch_select")
                self.assertFalse(del_select.disabled)
                self.assertTrue(any(opt.value == str(cid_del) for opt in del_select.options))
                hv.bind_v2_payload(embeds=[hv.build_embed()])
                self.assertTrue(core.has_v2_overflow_menu(hv.to_components()))
                logger_cog.ChatArchivePurgeConfirmView()
                logger_cog._DELETED_CHANNELS_SCAN_CACHE.clear()
            finally:
                chat_archive_core.CHAT_ARCHIVE_DB_PATH = orig_db
                core.DATA_FILE = orig_data_file
                chat_archive_core._insert_counts.clear()
                chat_archive_core._insert_counts.update(orig_counts)
                tmp_dir.cleanup()

        asyncio.run(_run())

    def test_v2_button_ux_compaction_overflow_reflow_and_repo_invariants(self):
        """전 기능 파일(bot.py + cogs/*.py) V2 버튼 UX 정합성(Hero vs Overflow 무충돌, 고아 줄 병합, type 25 모바일 리플로우, 자동 설명) 검증"""
        import ast
        import re
        from pathlib import Path
        # 1) _compact_v2_button_rows: 1-button orphan merge & type 25 right-edge pin
        rows = [
            {"type": 1, "components": [
                {"type": 2, "style": 1, "label": "확인", "custom_id": "a"},
                {"type": 25, "groups": [{"components": [{"type": 26, "label": "설정", "custom_id": "s"}]}]},
            ]},
            {"type": 1, "components": [
                {"type": 2, "style": 2, "label": "취소", "custom_id": "b"},
            ]},
        ]
        compacted = core.SafeView._compact_v2_button_rows(rows)
        self.assertEqual(len(compacted), 1)
        self.assertEqual(compacted[0]["components"][-1]["type"], 25)

        # Pagination row must NOT absorb unrelated trailing orphan button
        pag_rows = [
            {"type": 1, "components": [
                {"type": 2, "style": 2, "label": "◀️ 이전", "custom_id": "prev"},
                {"type": 2, "style": 2, "label": "1/5", "custom_id": "page", "disabled": True},
                {"type": 2, "style": 2, "label": "다음 ▶️", "custom_id": "next"},
            ]},
            {"type": 1, "components": [
                {"type": 2, "style": 1, "label": "단독", "custom_id": "solo"},
            ]},
        ]
        self.assertEqual(len(core.SafeView._compact_v2_button_rows(pag_rows)), 2)

        # 2) _reflow_mobile_component_rows: reflow wide row containing type 25 without orphaning type 25 alone
        wide_with_ov = [{
            "type": 1,
            "components": [
                {"type": 2, "style": 1, "label": "아주 긴 첫번째 실행 버튼", "custom_id": "b1"},
                {"type": 2, "style": 2, "label": "아주 긴 두번째 실행 버튼", "custom_id": "b2"},
                {"type": 2, "style": 2, "label": "세번째 버튼", "custom_id": "b3"},
                {"type": 25, "groups": [{"components": [{"type": 26, "label": "더보기", "custom_id": "m1"}]}]},
            ],
        }]
        reflowed = core.SafeView._reflow_mobile_component_rows(wide_with_ov, max_row_px=296.0)
        self.assertGreaterEqual(len(reflowed), 2)
        self.assertEqual(reflowed[-1]["components"][-1]["type"], 25)
        self.assertGreaterEqual(len(reflowed[-1]["components"]), 2)

        # 3) _button_dict_to_menu_action_item: automatic Korean description fallback (<= 100 chars)
        for sample_btn in (
            {"type": 2, "style": 2, "label": "🔄 새로고침", "custom_id": "v:refresh_btn"},
            {"type": 2, "style": 4, "label": "🗑️ 전체 초기화", "custom_id": "v:reset_all"},
            {"type": 2, "style": 5, "label": "공식 가이드", "url": "https://example.com"},
            {"type": 2, "style": 2, "label": "⚙️ 알림 설정", "custom_id": "v:notify_cfg"},
        ):
            item = core._button_dict_to_menu_action_item(sample_btn, descriptions={})
            self.assertIsNotNone(item)
            desc = str(item.get("description") or "")
            self.assertGreaterEqual(len(desc), 4)
            self.assertLessEqual(len(desc), 100)

        # 4) SafeLayoutView._reflow_layout_action_rows reflows wide V2 Container ActionRows
        layout_payload = [{
            "type": 17,
            "components": [
                {"type": 10, "content": "# 타이틀"},
                {"type": 14, "divider": True, "spacing": 1},
                {"type": 1, "components": [
                    {"type": 2, "style": 1, "label": "길이가 매우 긴 첫번째 액션 버튼", "custom_id": "l1"},
                    {"type": 2, "style": 2, "label": "길이가 매우 긴 두번째 액션 버튼", "custom_id": "l2"},
                    {"type": 2, "style": 2, "label": "세번째 버튼", "custom_id": "l3"},
                ]},
            ],
        }]
        reflowed_layout = core.SafeLayoutView._reflow_layout_action_rows(layout_payload)
        action_rows = [c for c in reflowed_layout[0]["components"] if c.get("type") == 1]
        self.assertEqual(len(action_rows), 2)

        # 5) Repo-wide AST invariants across bot.py + all cogs/*.py
        files = ["bot.py"] + sorted(str(p) for p in Path("cogs").glob("*.py"))
        cramped_re = re.compile(
            r"^[\U0001F300-\U0001FAFF\u2600-\u27BF\u23E9-\u23FA\u2B50\u2705\u274C\u2728\u26A0\u2699\u2764\u26A1\u2753\u270F\u2714\u2716\uFE0F\u200D]+[가-힣A-Za-z0-9/+\-]"
        )
        for fp in files:
            tree = ast.parse(Path(fp).read_text(encoding="utf-8"), fp)
            for node in tree.body:
                if not isinstance(node, ast.ClassDef):
                    continue
                bases = [
                    b.attr if isinstance(b, ast.Attribute) else (b.id if isinstance(b, ast.Name) else "")
                    for b in node.bases
                ]
                if not any(b in ("SafeView", "SafeLayoutView") for b in bases):
                    continue
                attrs = {}
                for stmt in node.body:
                    if isinstance(stmt, ast.Assign):
                        for t in stmt.targets:
                            if isinstance(t, ast.Name):
                                try:
                                    attrs[t.id] = ast.literal_eval(stmt.value)
                                except Exception:
                                    attrs[t.id] = "<expr>"
                btn_count = 0
                for sub in ast.walk(node):
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        for dec in sub.decorator_list:
                            if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.func.attr == "button":
                                btn_count += 1
                                for kw in dec.keywords:
                                    if kw.arg == "label" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                                        self.assertIsNone(cramped_re.match(kw.value.value), f"Cramped emoji label: {fp}:{node.name}.{sub.name} -> {kw.value.value!r}")
                    elif isinstance(sub, ast.Call):
                        fn = sub.func
                        if (isinstance(fn, ast.Attribute) and fn.attr == "Button") or (isinstance(fn, ast.Name) and fn.id == "Button"):
                            btn_count += 1
                            for kw in sub.keywords:
                                if kw.arg == "label" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                                    self.assertIsNone(cramped_re.match(kw.value.value), f"Cramped emoji label: {fp}:{node.name} -> {kw.value.value!r}")

                hero = attrs.get("_v2_hero_cta")
                ov = attrs.get("_v2_overflow_menus")
                if isinstance(hero, (tuple, list)) and isinstance(ov, (tuple, list)):
                    ov_targets = {
                        str(tgt)
                        for spec in ov if isinstance(spec, dict)
                        for g in spec.get("groups", ()) if isinstance(g, (tuple, list)) and len(g) >= 2
                        for tgt in g[1]
                    }
                    for h in hero:
                        hs = str(h)
                        for ot in ov_targets:
                            self.assertFalse(
                                hs == ot or hs.endswith(":" + ot) or ot.endswith(":" + hs),
                                f"Hero vs Overflow conflict in {fp}:{node.name}: hero={hs!r}, overflow={ot!r}",
                            )
                if "SafeView" in bases:
                    if btn_count >= 2:
                        self.assertTrue(bool(hero), f"Multi-button SafeView missing _v2_hero_cta: {fp}:{node.name}")
                    if btn_count >= 5:
                        self.assertTrue(
                            bool(ov) or attrs.get("_v2_overflow_mode") == "none",
                            f"Dense SafeView missing _v2_overflow_menus or _v2_overflow_mode='none': {fp}:{node.name}",
                        )

    def test_button_alignment_symmetric_balance_and_trailing_nav(self):
        """모든 버튼 줄 정렬(취소/돌아가기 우측, ⋯ 맨 우측, 4+1→3+2 / 4+2→3+3 대칭 재배치, 단독 ⋯ 방지, 2+2 균형 리플로우, 탭/페이지 보존) 검증"""
        # 1) Single-row alignment: cancel/back right-aligned before type 25 overflow
        row_messy = {
            "type": 1,
            "components": [
                {"type": 25, "groups": [{"components": [{"type": 26, "label": "옵션", "custom_id": "o1"}]}]},
                {"type": 2, "style": 2, "label": "❌ 취소", "custom_id": "v:btn_cancel"},
                {"type": 2, "style": 3, "label": "✅ 실행", "custom_id": "v:btn_go"},
                {"type": 2, "style": 2, "label": "🔄 새로고침", "custom_id": "v:btn_refresh"},
            ],
        }
        aligned = core.SafeView._align_single_button_row(row_messy)
        ids = [c.get("custom_id", "OV") for c in aligned["components"]]
        self.assertEqual(ids, ["v:btn_go", "v:btn_refresh", "v:btn_cancel", "OV"])

        # 2) Lopsided 4+1 action rows -> rebalanced symmetrically to 3+2 (when merged 5 > max_row_px)
        lopsided_4_1 = [
            {"type": 1, "components": [
                {"type": 2, "style": 3, "label": "버튼 A 실행", "custom_id": "v:a"},
                {"type": 2, "style": 2, "label": "버튼 B 실행", "custom_id": "v:b"},
                {"type": 2, "style": 2, "label": "버튼 C 실행", "custom_id": "v:c"},
                {"type": 2, "style": 2, "label": "버튼 D 실행", "custom_id": "v:d"},
            ]},
            {"type": 1, "components": [
                {"type": 2, "style": 2, "label": "버튼 E 실행", "custom_id": "v:e"},
            ]},
        ]
        bal_3_2 = core.SafeView._compact_v2_button_rows(lopsided_4_1, max_row_px=288.0)
        self.assertEqual([len(r["components"]) for r in bal_3_2], [3, 2])

        # 3) Lopsided 4+2 action rows -> rebalanced symmetrically to 3+3
        lopsided_4_2 = [
            {"type": 1, "components": [
                {"type": 2, "style": 3, "label": "액션 1", "custom_id": "v:a1"},
                {"type": 2, "style": 2, "label": "액션 2", "custom_id": "v:a2"},
                {"type": 2, "style": 2, "label": "액션 3", "custom_id": "v:a3"},
                {"type": 2, "style": 2, "label": "액션 4", "custom_id": "v:a4"},
            ]},
            {"type": 1, "components": [
                {"type": 2, "style": 2, "label": "액션 5", "custom_id": "v:a5"},
                {"type": 2, "style": 2, "label": "액션 6", "custom_id": "v:a6"},
            ]},
        ]
        bal_3_3 = core.SafeView._compact_v2_button_rows(lopsided_4_2, max_row_px=288.0)
        self.assertEqual([len(r["components"]) for r in bal_3_3], [3, 3])

        # 4) Lone trailing Overflow Menu ([⋯]) is never left alone when preceding row has >= 2 buttons
        lone_ov = [
            {"type": 1, "components": [
                {"type": 2, "style": 1, "label": "길이가 긴 첫번째 작업", "custom_id": "v:x1"},
                {"type": 2, "style": 2, "label": "길이가 긴 두번째 작업", "custom_id": "v:x2"},
                {"type": 2, "style": 2, "label": "길이가 긴 세번째 작업", "custom_id": "v:x3"},
            ]},
            {"type": 1, "components": [
                {"type": 25, "groups": [{"components": [{"type": 26, "label": "관리", "custom_id": "m1"}]}]},
            ]},
        ]
        paired = core.SafeView._compact_v2_button_rows(lone_ov, max_row_px=288.0)
        self.assertEqual([len(r["components"]) for r in paired], [2, 2])
        self.assertEqual(paired[-1]["components"][-1]["type"], 25)

        # 5) Intentional 4-tab bar + 2 utility buttons must NOT break the 4-tab row
        tab_plus_util = [
            {"type": 1, "components": [
                {"type": 2, "style": 1, "label": "탭1", "custom_id": "v:tab_1"},
                {"type": 2, "style": 2, "label": "탭2", "custom_id": "v:tab_2"},
                {"type": 2, "style": 2, "label": "탭3", "custom_id": "v:tab_3"},
                {"type": 2, "style": 2, "label": "탭4", "custom_id": "v:tab_4"},
            ]},
            {"type": 1, "components": [
                {"type": 2, "style": 2, "label": "새로고침", "custom_id": "v:refresh"},
                {"type": 2, "style": 2, "label": "닫기", "custom_id": "v:close"},
            ]},
        ]
        kept_tabs = core.SafeView._compact_v2_button_rows(tab_plus_util, max_row_px=288.0)
        self.assertEqual([len(r["components"]) for r in kept_tabs], [4, 2])

        # 6) Symmetric 2+2 mobile reflow on a wide 4-button row (instead of jagged 3+1)
        wide_4 = [{
            "type": 1,
            "components": [
                {"type": 2, "style": 1, "label": "첫번째 항목 보기", "custom_id": "v:w1"},
                {"type": 2, "style": 2, "label": "두번째 항목 보기", "custom_id": "v:w2"},
                {"type": 2, "style": 2, "label": "세번째 항목 보기", "custom_id": "v:w3"},
                {"type": 2, "style": 2, "label": "네번째 항목 보기", "custom_id": "v:w4"},
            ],
        }]
        reflowed_2_2 = core.SafeView._reflow_mobile_component_rows(wide_4, max_row_px=296.0)
        self.assertEqual([len(r["components"]) for r in reflowed_2_2], [2, 2])

    def test_responsive_screen_size_button_width_alignment(self):
        """화면 크기별(소형 모바일 V2 컨테이너·일반 모바일·태블릿·데스크톱) 시각적 가로폭 균형 정렬 및 3단계 Overflow 배치 검증"""
        # 1) Mixed-width 5-button row: [Wide, S1, S2, S3, S4] splits into width-matched 2+3 (~200px / ~200px) instead of lopsided 3+2
        mixed_5 = [{
            "type": 1,
            "components": [
                {"type": 2, "style": 3, "label": "📊 상세 통계 전체 보기", "custom_id": "v:wide"},
                {"type": 2, "style": 2, "label": "조회", "custom_id": "v:s1"},
                {"type": 2, "style": 2, "label": "기록", "custom_id": "v:s2"},
                {"type": 2, "style": 2, "label": "목록", "custom_id": "v:s3"},
                {"type": 2, "style": 2, "label": "닫기", "custom_id": "v:s4"},
            ],
        }]
        res_mixed = core.SafeView._harmonize_responsive_button_rows(mixed_5, inside_v2_container=True)
        self.assertEqual([len(r["components"]) for r in res_mixed], [2, 3])
        w0 = core.estimate_mobile_row_px(res_mixed[0])
        w1 = core.estimate_mobile_row_px(res_mixed[1])
        self.assertLessEqual(max(w0, w1), core.V2_RESPONSIVE_REFLOW_PX)
        self.assertLess(abs(w0 - w1), 65.0)

        # 2) Pre-split lopsided 3+2 rows with huge width mismatch rebalance to width-matched 2+3 within compact phone V2 width
        lopsided_width_rows = [
            {"type": 1, "components": [
                {"type": 2, "style": 3, "label": "📊 상세 통계 전체 보기", "custom_id": "v:wide"},
                {"type": 2, "style": 2, "label": "조회", "custom_id": "v:s1"},
                {"type": 2, "style": 2, "label": "기록", "custom_id": "v:s2"},
            ]},
            {"type": 1, "components": [
                {"type": 2, "style": 2, "label": "목록", "custom_id": "v:s3"},
                {"type": 2, "style": 2, "label": "닫기", "custom_id": "v:s4"},
            ]},
        ]
        rebal = core.SafeView._harmonize_responsive_button_rows(lopsided_width_rows, inside_v2_container=True)
        self.assertEqual([len(r["components"]) for r in rebal], [2, 3])
        self.assertLessEqual(
            max(core.estimate_mobile_row_px(r) for r in rebal),
            core.V2_RESPONSIVE_REFLOW_PX,
        )

        # 3) Container(286px) vs Root(296px) budget distinction: a ~293px row splits inside V2 Container/Collapsible but stays 1 row at root
        mid_row = {"type": 1, "components": [
            {"type": 2, "style": 3, "label": "출석 체크하기", "custom_id": "v:m1"},
            {"type": 2, "style": 2, "label": "보상 수령하기", "custom_id": "v:m2"},
            {"type": 2, "style": 2, "label": "랭킹 보기", "custom_id": "v:m3"},
        ]}
        mid_w = core.estimate_mobile_row_px(mid_row)
        self.assertGreater(mid_w, core.V2_RESPONSIVE_REFLOW_PX)
        self.assertLessEqual(mid_w, core.LEGACY_RESPONSIVE_REFLOW_PX)
        in_container = core.SafeLayoutView._reflow_layout_action_rows([
            {"type": 17, "components": [{"type": 24, "components": [mid_row]}]},
        ])
        inner_ars = [c for c in in_container[0]["components"][0]["components"] if c.get("type") == 1]
        self.assertEqual(len(inner_ars), 2)
        at_root = core.SafeLayoutView._reflow_layout_action_rows([mid_row])
        self.assertEqual(len(at_root), 1)

        # 4) 3-tier Overflow Menu placement picks the row that stays <= V2_RESPONSIVE_REFLOW_PX (286px)
        ov_rows = [
            {"type": 1, "components": [
                {"type": 2, "style": 1, "label": "첫번째 긴 실행 버튼", "custom_id": "v:r0a"},
                {"type": 2, "style": 2, "label": "두번째 긴 실행 버튼", "custom_id": "v:r0b"},
            ]},
            {"type": 1, "components": [
                {"type": 2, "style": 2, "label": "새로고침", "custom_id": "v:r1a"},
                {"type": 2, "style": 2, "label": "설정", "custom_id": "v:opt1"},
                {"type": 2, "style": 2, "label": "초기화", "custom_id": "v:opt2"},
            ]},
        ]
        applied = core.apply_v2_overflow_menus(
            ov_rows,
            [{"groups": [("⚙️ 관리", ["v:opt1", "v:opt2"])]}],
        )
        # Row 0 + ⋯ exceeds 286px, while Row 1 ("새로고침" + ⋯) fits comfortably inside 286px
        self.assertEqual(applied[1]["components"][-1]["type"], 25)
        self.assertLessEqual(core.estimate_mobile_row_px(applied[1]), core.V2_RESPONSIVE_REFLOW_PX)

    def test_intentional_button_layout_bypass_auto_alignment(self):
        """의도한 버튼 배치(명시적 row=, 의미적 고정 줄, SafeLayoutView 명시적 ActionRow, _v2_preserve_button_layout)는 자동 정렬 없이 원배치 그대로 통과 검증"""
        import discord

        # 1) Explicit row=0 (3 buttons) + row=1 (solo confirm button) -> NOT merged & order NOT reshuffled
        b_cancel = discord.ui.Button(label="취소", style=discord.ButtonStyle.secondary, custom_id="v:c", row=0)
        b_go = discord.ui.Button(label="실행", style=discord.ButtonStyle.primary, custom_id="v:go", row=0)
        b_solo = discord.ui.Button(label="확정 수령", style=discord.ButtonStyle.success, custom_id="v:ok", row=1)
        raw_rows = [
            {"type": 1, "components": [
                {"type": 2, "style": 2, "label": "취소", "custom_id": "v:c"},
                {"type": 2, "style": 1, "label": "실행", "custom_id": "v:go"},
            ]},
            {"type": 1, "components": [
                {"type": 2, "style": 3, "label": "확정 수령", "custom_id": "v:ok"},
            ]},
        ]
        intent_idxs = core.SafeView._detect_intentional_row_indices([b_cancel, b_go, b_solo], raw_rows)
        self.assertEqual(intent_idxs, {0, 1})
        kept = core.SafeView._harmonize_responsive_button_rows(
            raw_rows,
            inside_v2_container=True,
            intentional_rows=intent_idxs,
        )
        self.assertEqual(len(kept), 2)
        self.assertEqual([c["custom_id"] for c in kept[0]["components"]], ["v:c", "v:go"])
        self.assertEqual([c["custom_id"] for c in kept[1]["components"]], ["v:ok"])

        # 2) Auto-packed (row=None) buttons are NOT intentional -> still auto-aligned & merged
        b_auto1 = discord.ui.Button(label="취소", style=discord.ButtonStyle.secondary, custom_id="v:ac")
        b_auto2 = discord.ui.Button(label="실행", style=discord.ButtonStyle.primary, custom_id="v:ago")
        b_auto3 = discord.ui.Button(label="확인", style=discord.ButtonStyle.success, custom_id="v:aok")
        auto_rows = [
            {"type": 1, "components": [
                {"type": 2, "style": 2, "label": "취소", "custom_id": "v:ac"},
                {"type": 2, "style": 1, "label": "실행", "custom_id": "v:ago"},
            ]},
            {"type": 1, "components": [
                {"type": 2, "style": 3, "label": "확인", "custom_id": "v:aok"},
            ]},
        ]
        auto_intent = core.SafeView._detect_intentional_row_indices([b_auto1, b_auto2, b_auto3], auto_rows)
        self.assertEqual(auto_intent, set())
        merged = core.SafeView._harmonize_responsive_button_rows(
            auto_rows,
            inside_v2_container=True,
            intentional_rows=auto_intent,
        )
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["components"][-1]["custom_id"], "v:ac")

        # 3) Semantic intentional rows (all-link, all-danger, all-primary/success, symbol keypad) are preserved untouched
        semantic_rows = [
            {"type": 1, "components": [
                {"type": 2, "style": 3, "label": "파티 참가", "custom_id": "v:join"},
                {"type": 2, "style": 1, "label": "지금 출발", "custom_id": "v:start"},
            ]},
            {"type": 1, "components": [
                {"type": 2, "style": 5, "label": "공식 문서", "url": "https://example.com/1"},
                {"type": 2, "style": 5, "label": "지원 서버", "url": "https://example.com/2"},
            ]},
            {"type": 1, "components": [
                {"type": 2, "style": 2, "label": "1", "custom_id": "v:k1"},
                {"type": 2, "style": 2, "label": "2", "custom_id": "v:k2"},
                {"type": 2, "style": 2, "label": "3", "custom_id": "v:k3"},
            ]},
        ]
        sem_out = core.SafeView._compact_v2_button_rows(semantic_rows)
        self.assertEqual([len(r["components"]) for r in sem_out], [2, 2, 3])
        self.assertEqual([c["custom_id"] for c in sem_out[0]["components"]], ["v:join", "v:start"])

        # 4) Hard opt-out (preserve_layout=True or per-row _preserve_layout=True) skips even wide reflow & strips internal flag
        wide_preserved = [{
            "type": 1,
            "_preserve_layout": True,
            "components": [
                {"type": 2, "style": 2, "label": "취소", "custom_id": "v:p0"},
                {"type": 2, "style": 1, "label": "아주 긴 첫번째 실행 버튼", "custom_id": "v:p1"},
                {"type": 2, "style": 2, "label": "아주 긴 두번째 실행 버튼", "custom_id": "v:p2"},
                {"type": 2, "style": 2, "label": "아주 긴 세번째 실행 버튼", "custom_id": "v:p3"},
            ],
        }]
        out_per_row = core.SafeView._harmonize_responsive_button_rows(wide_preserved, inside_v2_container=True)
        self.assertEqual(len(out_per_row), 1)
        self.assertNotIn("_preserve_layout", out_per_row[0])
        self.assertEqual([c["custom_id"] for c in out_per_row[0]["components"]], ["v:p0", "v:p1", "v:p2", "v:p3"])

        out_full = core.SafeView._harmonize_responsive_button_rows(
            [{"type": 1, "components": wide_preserved[0]["components"]}],
            inside_v2_container=True,
            preserve_layout=True,
        )
        self.assertEqual(len(out_full), 1)
        self.assertEqual([c["custom_id"] for c in out_full[0]["components"]], ["v:p0", "v:p1", "v:p2", "v:p3"])

        # 5) SafeLayoutView explicit ActionRows (intentional_sigs) do NOT merge intentional solo row into previous row
        layout_nodes = [{
            "type": 17,
            "components": [
                {"type": 1, "components": [
                    {"type": 2, "style": 2, "label": "옵션 A", "custom_id": "lv:a"},
                    {"type": 2, "style": 2, "label": "옵션 B", "custom_id": "lv:b"},
                ]},
                {"type": 1, "components": [
                    {"type": 2, "style": 2, "label": "돌아가기", "custom_id": "lv:back"},
                ]},
            ],
        }]
        sigs = core.SafeLayoutView._collect_layout_button_row_sigs(layout_nodes)
        reflowed_lv = core.SafeLayoutView._reflow_layout_action_rows(layout_nodes, intentional_sigs=sigs)
        self.assertEqual(len(reflowed_lv[0]["components"]), 2)
        self.assertEqual(reflowed_lv[0]["components"][1]["components"][0]["custom_id"], "lv:back")

    def test_server_voice_mod_mute_deaf_who_and_how_audit_details(self):
        """감사로그 서버 관리자 마이크 음소거·헤드셋 차단/해제 실행자(누가) 및 전후 변경 내역(어떻게) 상세 표시 검증"""
        import ast
        from pathlib import Path
        import types

        # Verify source structure & helper contracts without requiring discord.py runtime when offline
        logger_src = Path("cogs/logger.py").read_text(encoding="utf-8")
        tree = ast.parse(logger_src, "cogs/logger.py")
        logger_cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "LoggerCog")
        method_names = {n.name for n in logger_cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        for req_m in (
            "_extract_audit_after_map",
            "_extract_audit_before_map",
            "_resolve_audit_actor_async",
            "_build_server_voice_mod_embed",
            "_handle_voice_mod_audit_fallback",
            "on_voice_state_update",
            "on_audit_log_entry_create",
        ):
            self.assertIn(req_m, method_names, f"LoggerCog missing {req_m}")

        # Exercise _build_server_voice_mod_embed & _extract_audit_before/after_map directly when cogs.logger imports cleanly
        try:
            from cogs import logger as logger_cog
        except ModuleNotFoundError:
            return

        fake_ch = types.SimpleNamespace(id=555, name="회의실", mention="<#555>")
        # 1) Apply mic mute + headset deafen
        emb_apply = logger_cog.LoggerCog._build_server_voice_mod_embed(
            target_user_str="<@2001> (`타겟` / **ID: `2001`**)",
            target_id=2001,
            target_avatar_url=None,
            channel=fake_ch,
            actor_str="<@1001> (`관리자A` / **ID: `1001`**)",
            actor_id=1001,
            reason="소음 차단",
            has_audit_perm=True,
            mute_change=(False, True),
            deaf_change=(False, True),
            after_mute_state=True,
            after_deaf_state=True,
        )
        self.assertIn("🔇 음성 채널 서버 강제 음소거 조치", emb_apply.title)
        self.assertIn("마이크 차단·헤드셋 차단", emb_apply.title)
        self.assertIn("관리자A", emb_apply.description)
        self.assertIn("해제(발언 가능)` ➔ **`적용됨(마이크 차단)`", emb_apply.description)
        self.assertIn("해제(듣기 가능)` ➔ **`적용됨(헤드셋 차단)`", emb_apply.description)
        self.assertIn("마이크 `🔇 차단중` · 헤드셋 `🙉 차단중`", emb_apply.description)
        self.assertIn("소음 차단", emb_apply.description)

        # 2) Release headset deafen (self-action badge when actor == target)
        emb_release = logger_cog.LoggerCog._build_server_voice_mod_embed(
            target_user_str="<@1001> (`관리자A` / **ID: `1001`**)",
            target_id=1001,
            target_avatar_url=None,
            channel=fake_ch,
            actor_str="<@1001> (`관리자A` / **ID: `1001`**)",
            actor_id=1001,
            reason=None,
            has_audit_perm=True,
            mute_change=None,
            deaf_change=(True, False),
            after_mute_state=False,
            after_deaf_state=False,
        )
        self.assertIn("🔊 음성 채널 서버 강제 음소거 해제", emb_release.title)
        self.assertIn("헤드셋 해제", emb_release.title)
        self.assertIn("본인 직접 조작", emb_release.description)
        self.assertIn("적용됨(헤드셋 차단)` ➔ **`해제됨(듣기 허용)`", emb_release.description)

        # 3) Raw _changes extraction merges mute/deaf into both after_map and before_map
        fake_entry = types.SimpleNamespace(
            after={"nick": "새닉네임"},
            before={"nick": "옛닉네임"},
            _changes=[
                {"key": "mute", "old_value": False, "new_value": True},
                {"key": "deaf", "old_value": True, "new_value": False},
            ],
        )
        amap = logger_cog.LoggerCog._extract_audit_after_map(fake_entry)
        bmap = logger_cog.LoggerCog._extract_audit_before_map(fake_entry)
        self.assertEqual(amap.get("mute"), True)
        self.assertEqual(amap.get("deaf"), False)
        self.assertEqual(bmap.get("mute"), False)
        self.assertEqual(bmap.get("deaf"), True)


class TestFullCodebaseAuditRemediations(unittest.TestCase):
    def test_security_ssrf_github_url_dashboard_api_and_music_playlist_url(self):
        import asyncio
        import os
        import tempfile
        import types
        from unittest.mock import patch
        import bot as bot_mod
        import core
        from cogs import music as music_cog

        # 1) SSRF blocks CGNAT 100.64.0.0/10 and loopback
        self.assertFalse(core.is_safe_external_url("http://100.64.0.1/a"))
        self.assertFalse(core.is_safe_external_url("http://127.0.0.1/"))

        # 2) _sanitize_github_url checks exact hostname
        self.assertEqual(
            bot_mod.NorosiBot._sanitize_github_url("https://github.com.evil.com/a/b"),
            "https://github.com",
        )
        self.assertEqual(
            bot_mod.NorosiBot._sanitize_github_url("https://github.com/alyagsosiji/norosi"),
            "https://github.com/alyagsosiji/norosi",
        )

        # 3) Owner dashboard API blocks non-loopback & proxied access when token unset, strips snapshot disk path
        fake_bot = bot_mod.NorosiBot.__new__(bot_mod.NorosiBot)
        fake_bot._check_web_rate_limit = lambda *a, **kw: True

        async def _run():
            with patch.dict(os.environ, {"OWNER_DASHBOARD_TOKEN": "", "OWNER_DASHBOARD_ALLOW_OPEN": ""}):
                req_remote = types.SimpleNamespace(headers={}, remote="203.0.113.5")
                resp_remote = await fake_bot.handle_owner_dashboard_api(req_remote)
                self.assertEqual(resp_remote.status, 403)

                req_proxy = types.SimpleNamespace(
                    headers={"X-Forwarded-For": "203.0.113.5"},
                    remote="127.0.0.1",
                )
                resp_proxy = await fake_bot.handle_owner_dashboard_api(req_proxy)
                self.assertEqual(resp_proxy.status, 403)

        asyncio.run(_run())

        with tempfile.TemporaryDirectory() as tmp_dir:
            snap_file = os.path.join(tmp_dir, "snap_20261227_000000.json.gz")
            with open(snap_file, "wb") as fp:
                fp.write(b"fake")
            orig_snap_dir = getattr(core, "BACKUP_DIR", None)
            try:
                if orig_snap_dir is not None:
                    core.BACKUP_DIR = tmp_dir
                with patch.object(
                    core,
                    "list_db_snapshots",
                    return_value=[{"filename": "snap_20261227_000000.json.gz", "path": snap_file, "size_bytes": 4, "mtime": 1.0}],
                ):
                    payload = core.build_owner_web_dashboard_payload({})
                latest = payload.get("snapshots", {}).get("latest")
                self.assertIsInstance(latest, dict)
                self.assertNotIn("path", latest)
            finally:
                if orig_snap_dir is not None:
                    core.BACKUP_DIR = orig_snap_dir

        # 4) Playlist URL validator checks exact hostname and SSRF
        self.assertFalse(music_cog._is_allowed_music_playlist_url("https://evil.com/youtube.com/playlist"))
        self.assertFalse(music_cog._is_allowed_music_playlist_url("http://127.0.0.1/youtube.com"))
        with patch.object(core, "is_safe_external_url", return_value=True):
            self.assertTrue(music_cog._is_allowed_music_playlist_url("https://www.youtube.com/playlist?list=PL123"))

    def test_persistence_merge_todo_grass_dnd_minutes_and_reminder_parser(self):
        import datetime
        import os
        import tempfile
        import core

        # 1) _merge_local_and_remote preserves all 9 previously omitted keys
        local = {
            "chat_archive_configs": {"123": {"enabled": True}},
            "guild_feature_toggles": {"123": {"attendance": False}},
            "blacklist": {"users": {"99": {"reason": "spam"}}, "guilds": {}},
            "github_webhook_configs": {"123": {"channel_id": 456}},
            "guild_settings": {"123": {"default_category_id": 789}},
            "guild_music_prefs": {"123": {"channel_id": 321}},
            "ops_metrics": {"usage": {"2026-12-27": {"cmd": 5}}, "errors": {"2026-12-27": 1}},
            "fishing_tournaments": {"123": {"active": {"id": "t1"}}},
            "fishing_boss_raids": {"123": {"active": {"hp": 100}}},
        }
        merged = core._merge_local_and_remote(local, {"ddays": {}})
        for k, expected in local.items():
            self.assertIn(k, merged, f"missing merged key: {k}")
            if k == "blacklist":
                self.assertEqual(merged[k]["users"], expected["users"])
            elif k == "ops_metrics":
                self.assertEqual(merged[k]["usage"], expected["usage"])
                self.assertEqual(merged[k]["errors"], expected["errors"])
            else:
                self.assertEqual(merged[k], expected)

        # 2) Todo galaxy grass preserves today's completed count after clearing done tasks
        today_s = core.get_today_str()
        todo = {"tasks": [{"text": "공부", "done": False}], "history": {}}
        core.sync_todo_history_today(todo, cleared_done_delta=2)
        self.assertEqual(todo["history"][today_s]["done"], 2)
        self.assertEqual(todo["history"][today_s]["cleared_done"], 2)
        core.sync_todo_history_today(todo)
        self.assertEqual(todo["history"][today_s]["done"], 2)
        self.assertEqual(todo["history"][today_s]["cleared_done"], 2)
        bar, stats_or_cnt = core.get_todo_galaxy_grass({"todo": todo})
        self.assertIsInstance(bar, str)
        self.assertGreaterEqual(int(stats_or_cnt if isinstance(stats_or_cnt, int) else 2), 2)

        # 3) DND minutes support & boundary checks
        ok, parsed, _ = core.parse_dnd_window_text("22:30~08:15")
        self.assertTrue(ok)
        self.assertEqual(parsed["start_hour"], 22)
        self.assertEqual(parsed["start_minute"], 30)
        self.assertEqual(parsed["end_hour"], 8)
        self.assertEqual(parsed["end_minute"], 15)

        orig_data_file = core.DATA_FILE
        orig_cache = core._DATA_CACHE
        orig_fb = getattr(core, "FIREBASE_URL", "")
        with tempfile.TemporaryDirectory() as tmp_dir:
            try:
                core.DATA_FILE = os.path.join(tmp_dir, "data.json")
                core._DATA_CACHE = None
                if hasattr(core, "FIREBASE_URL"):
                    core.FIREBASE_URL = ""
                core.set_user_notify_dnd(99001, True, 22, 8, "Tester", start_minute=30, end_minute=15)
                d = core.load_data()
                tz = core.KST
                self.assertFalse(core.is_in_user_dnd_window(d, 99001, datetime.datetime(2026, 12, 27, 22, 29, tzinfo=tz)))
                self.assertTrue(core.is_in_user_dnd_window(d, 99001, datetime.datetime(2026, 12, 27, 22, 30, tzinfo=tz)))
                self.assertTrue(core.is_in_user_dnd_window(d, 99001, datetime.datetime(2026, 12, 28, 8, 14, tzinfo=tz)))
                self.assertFalse(core.is_in_user_dnd_window(d, 99001, datetime.datetime(2026, 12, 28, 8, 15, tzinfo=tz)))
            finally:
                core.DATA_FILE = orig_data_file
                core._DATA_CACHE = orig_cache
                if hasattr(core, "FIREBASE_URL"):
                    core.FIREBASE_URL = orig_fb

        # 4) Natural reminder parser rejects invalid clock/date expressions cleanly
        dt_bad1, err1 = core.parse_natural_reminder_time("25:99")
        self.assertIsNone(dt_bad1)
        self.assertTrue(err1)
        dt_bad2, err2 = core.parse_natural_reminder_time("2026-02-31 10:00")
        self.assertIsNone(dt_bad2)
        self.assertTrue(err2)

    def test_v2_engine_and_suggestion_attachment_safety(self):
        import types
        import discord
        import core
        from cogs import stats as stats_cog

        # 1) flatten_v2_action_rows unwraps type 25 overflow menu & converts style int -> ButtonStyle
        msg_raw = types.SimpleNamespace(
            components=[
                {
                    "type": 17,
                    "components": [
                        {
                            "type": 1,
                            "components": [
                                {"type": 2, "style": 3, "label": "저장", "custom_id": "btn_save"},
                                {
                                    "type": 25,
                                    "groups": [
                                        {
                                            "label": "더보기",
                                            "components": [
                                                {"type": 26, "label": "설정", "custom_id": "btn_cfg"},
                                            ],
                                        }
                                    ],
                                },
                            ],
                        }
                    ],
                }
            ]
        )
        rows = core.flatten_v2_action_rows(msg_raw)
        flat_children = [c for r in rows for c in getattr(r, "children", [])]
        btn_save = next((c for c in flat_children if getattr(c, "custom_id", "") == "btn_save"), None)
        btn_cfg = next((c for c in flat_children if getattr(c, "custom_id", "") == "btn_cfg"), None)
        self.assertIsNotNone(btn_save)
        self.assertEqual(btn_save.style, discord.ButtonStyle.success)
        self.assertIsNotNone(btn_cfg)

        # 2) reconstruct_compat_embed_from_v2 avoids duplicating ### field headers & traverses Collapsible(type 24)
        msg_v2 = types.SimpleNamespace(
            components=[
                {
                    "type": 17,
                    "accent_color": 0x38BDF8,
                    "components": [
                        {"type": 10, "content": "## 제목 테스트\n본문 내용"},
                        {"type": 10, "content": "### 필드A\n필드값A"},
                        {
                            "type": 24,
                            "items": [
                                {
                                    "label": "숨김필드",
                                    "components": [{"type": 10, "content": "숨김값"}],
                                }
                            ],
                        },
                    ],
                }
            ]
        )
        compat = core.reconstruct_compat_embed_from_v2(msg_v2)
        self.assertIsNotNone(compat)
        field_names = [f.name for f in compat.fields]
        self.assertIn("필드A", field_names)
        self.assertIn("숨김필드", field_names)
        self.assertNotIn("### 필드A", compat.description or "")

        # 3) build_v2_edit_kwargs with view=None on existing V2 message keeps buttonless _V2EmbedCardView
        v2_msg = types.SimpleNamespace(flags=types.SimpleNamespace(value=32768))
        emb = discord.Embed(title="유지 테스트", description="내용")
        edit_kw = core.build_v2_edit_kwargs(embed=emb, view=None, message=v2_msg)
        self.assertIsInstance(edit_kw.get("view"), core._V2EmbedCardView)
        self.assertTrue(edit_kw["view"].to_components())

        # 4) SuggestionResultV2View routes .log to TextDisplay and .png to MediaGallery
        def _collect_types(comps):
            found = []
            for item in comps:
                t = item.get("type") if isinstance(item, dict) else getattr(getattr(item, "type", None), "value", None)
                found.append(t)
                sub = item.get("components") if isinstance(item, dict) else getattr(item, "children", None)
                if sub:
                    found.extend(_collect_types(sub))
            return found

        v_log = stats_cog.SuggestionResultV2View(
            {
                "id": "SG-1",
                "title": "로그 첨부",
                "content": "테스트 본문",
                "attachment_name": "error.log",
                "attachment_url": "https://cdn.discordapp.com/attachments/1/2/error.log",
            }
        )
        self.assertNotIn(12, _collect_types(v_log.to_components()))

        v_png = stats_cog.SuggestionResultV2View(
            {
                "id": "SG-2",
                "title": "이미지 첨부",
                "content": "테스트 본문",
                "attachment_name": "shot.png",
                "attachment_url": "https://cdn.discordapp.com/attachments/1/2/shot.png",
            }
        )
        self.assertIn(12, _collect_types(v_png.to_components()))

    def test_logger_category_exclusion_and_chat_archive_hardening(self):
        import json
        import os
        import stat
        import tempfile
        import time
        import types
        import chat_archive_core
        from cogs import logger as logger_cog

        orig_db = chat_archive_core.CHAT_ARCHIVE_DB_PATH
        orig_init = set(chat_archive_core._INITIALIZED_DB_PATHS)
        orig_counts = dict(chat_archive_core._insert_counts)
        with tempfile.TemporaryDirectory() as tmp_dir:
            try:
                db_path = os.path.join(tmp_dir, "arch.sqlite3")
                chat_archive_core.CHAT_ARCHIVE_DB_PATH = db_path
                chat_archive_core._INITIALIZED_DB_PATHS.clear()
                chat_archive_core._insert_counts.clear()

                now_ts = int(time.time())
                chat_archive_core.record_message(
                    guild_id=10,
                    channel_id=100,
                    channel_name="general",
                    message_id=1,
                    author_id=500,
                    author_name="alice",
                    author_display_name="Alice",
                    is_bot=False,
                    content="literal 100%_match test",
                    created_at=now_ts,
                )
                chat_archive_core.record_message(
                    guild_id=10,
                    channel_id=100,
                    channel_name="general",
                    message_id=2,
                    author_id=500,
                    author_name="alice",
                    author_display_name="Alice",
                    is_bot=False,
                    content="literal 100XXmatch test",
                    created_at=now_ts + 1,
                )

                # 1) 0o600 DB permissions
                mode = stat.S_IMODE(os.stat(db_path).st_mode)
                self.assertEqual(mode, 0o600)

                # 2) Escaped LIKE wildcards
                hits = chat_archive_core.query_archived_messages(10, 100, keyword="100%_match")
                self.assertEqual([m["message_id"] for m in hits], [1])

                # 3) _walk_v2_component_texts traverses type 24 Collapsible items
                extracted = chat_archive_core._walk_v2_component_texts(
                    [{"type": 24, "items": [{"label": "섹션", "components": [{"type": 10, "content": "collapsible body"}]}]}]
                )
                self.assertIn("collapsible body", extracted)

                # 4) format_transcript_json respects max_bytes
                big_msgs = [
                    {
                        "message_id": i,
                        "author_name": "u",
                        "author_display_name": "User",
                        "content": "가" * 120,
                        "created_at": now_ts + i,
                    }
                    for i in range(60)
                ]
                raw_json = chat_archive_core.format_transcript_json(
                    "G", "general", 100, big_msgs, max_bytes=4500
                )
                self.assertLessEqual(len(raw_json), 4500)
                parsed_json = json.loads(raw_json.decode("utf-8"))
                self.assertTrue(parsed_json.get("truncated"))
                self.assertIn("messages", parsed_json)

                # 5) format_audit_chat_only_txt extracts pure text
                pure_bytes, kept_cnt = chat_archive_core.format_audit_chat_only_txt(
                    [
                        {"created_at_kst": "2026-12-27 12:00", "text": "안녕하세요 테스트"},
                        {"created_at_kst": "2026-12-27 12:01", "text": ""},
                    ]
                )
                self.assertEqual(kept_cnt, 1)
                self.assertIn("안녕하세요 테스트", pure_bytes.decode("utf-8"))

                # 6) category_id & parent_category_id exclusions in is_channel_archived
                cfg_data = {}
                chat_archive_core.set_archive_config(
                    cfg_data, 10, enabled=True, excluded_channel_ids=[777]
                )
                self.assertFalse(
                    chat_archive_core.is_channel_archived(10, 200, None, cfg_data, category_id=777)
                )
                self.assertFalse(
                    chat_archive_core.is_channel_archived(10, 300, 200, cfg_data, parent_category_id=777)
                )
                self.assertTrue(
                    chat_archive_core.is_channel_archived(10, 201, None, cfg_data, category_id=888)
                )

                # 7) LoggerCog._is_configured_log_channel excludes category & thread parent category
                cog = logger_cog.LoggerCog(types.SimpleNamespace())
                ch_in_cat = types.SimpleNamespace(id=200, category_id=777, parent=None)
                th_in_cat = types.SimpleNamespace(id=300, category_id=None, parent=ch_in_cat)
                ch_other = types.SimpleNamespace(id=201, category_id=888, parent=None)
                guild_map = {200: ch_in_cat, 300: th_in_cat, 201: ch_other}
                fake_guild = types.SimpleNamespace(
                    id=10,
                    get_channel_or_thread=lambda cid: guild_map.get(cid),
                    get_channel=lambda cid: guild_map.get(cid),
                )
                log_data = {"server_logs": {"10": {"excluded_channel_ids": [777]}}}
                self.assertTrue(cog._is_configured_log_channel(fake_guild, log_data, 200))
                self.assertTrue(cog._is_configured_log_channel(fake_guild, log_data, 300))
                self.assertFalse(cog._is_configured_log_channel(fake_guild, log_data, 201))
            finally:
                chat_archive_core.CHAT_ARCHIVE_DB_PATH = orig_db
                chat_archive_core._INITIALIZED_DB_PATHS.clear()
                chat_archive_core._INITIALIZED_DB_PATHS.update(orig_init)
                chat_archive_core._insert_counts.clear()
                chat_archive_core._insert_counts.update(orig_counts)

    def test_cogs_core_audit_remediations(self):
        import datetime
        import os
        import tempfile
        import time
        import types
        from unittest.mock import patch
        import core
        import fishing_core
        import genshin_core
        import hsr_core
        import life_core
        import other_life_core
        import rank_core
        import sns_embed_core
        import ticket_core
        from cogs import gacha as gacha_cog

        # 1) Proseka _build_proseka_profile_payload reads user_profiles (not users)
        fake_data = {
            "user_profiles": {"42": {"crystals": 1234, "oshi": "하츠네 미쿠", "liked_music": [], "attendance": {}}},
            "users": {"42": {"crystals": 9999, "oshi": "WRONG"}},
            "gacha_users": {core.GLOBAL_GACHA_BUCKET: {"42": {"cards": {}}}},
            "guild_attendance": {},
        }
        fake_user = types.SimpleNamespace(id=42, display_name="MikuFan", name="mikufan", display_avatar=types.SimpleNamespace(url="https://cdn.discordapp.com/a.png"))
        with patch.object(core, "get_cached_data_ro", return_value=fake_data):
            emb, _ = gacha_cog._build_proseka_profile_payload(1, fake_user)
        emb_txt = (emb.description or "") + " " + " ".join(f.value for f in emb.fields)
        self.assertIn("1,234", emb_txt)
        self.assertIn("하츠네 미쿠", emb_txt)
        self.assertNotIn("WRONG", emb_txt)

        # 2) Genshin & HSR shop redemption passes grant_currency=False
        orig_df, orig_c = core.DATA_FILE, core._DATA_CACHE
        orig_fb = getattr(core, "FIREBASE_URL", "")
        with tempfile.TemporaryDirectory() as tmp_dir:
            try:
                core.DATA_FILE = os.path.join(tmp_dir, "shop.json")
                core._DATA_CACHE = None
                if hasattr(core, "FIREBASE_URL"):
                    core.FIREBASE_URL = ""

                gi_cat = genshin_core.get_genshin_shop_catalog()
                if gi_cat.get("chars"):
                    gi_char = gi_cat["chars"][0]
                    d = core.load_data()
                    gi_u = genshin_core.ensure_genshin_user(d, 1, 77)
                    gi_u["starglitter"] = 40
                    gi_u["stardust"] = 0
                    gi_u["items"] = {gi_char["id"]: {**gi_char, "count": 1, "constellation": 0}}
                    core.save_data(d)
                    ok, _, after_gi = genshin_core.purchase_genshin_shop_item(1, 77, f"buy_char:{gi_char['id']}")
                    self.assertTrue(ok)
                    self.assertEqual(after_gi["starglitter"], 6)
                    self.assertEqual(after_gi["stardust"], 0)

                hsr_cat = hsr_core.get_hsr_shop_catalog()
                if hsr_cat.get("chars"):
                    hsr_char = hsr_cat["chars"][0]
                    d = core.load_data()
                    hsr_u = hsr_core.ensure_hsr_user(d, 1, 77)
                    hsr_u["starlight"] = 150
                    hsr_u["embers"] = 0
                    hsr_u["items"] = {hsr_char["id"]: {**hsr_char, "count": 1, "eidolon": 0}}
                    core.save_data(d)
                    ok, _, after_hsr = hsr_core.purchase_hsr_shop_item(1, 77, f"buy_char:{hsr_char['id']}")
                    self.assertTrue(ok)
                    self.assertEqual(after_hsr["starlight"], 10)
                    self.assertEqual(after_hsr["embers"], 0)

                # 6) ticket_core.register_ticket persists custom metadata
                rec = ticket_core.register_ticket(
                    1,
                    202,
                    77,
                    "Tester",
                    "문의 제목",
                    "내용",
                    ticket_no=5,
                    category_label="버그 제보",
                    staff_ping_text="<@&999>",
                    image_filenames=["a.png"],
                    file_filenames=["b.txt"],
                )
                self.assertEqual(rec["category_label"], "버그 제보")
                self.assertEqual(rec["staff_ping_text"], "<@&999>")
                self.assertEqual(rec["image_filenames"], ["a.png"])
                self.assertEqual(rec["file_filenames"], ["b.txt"])
            finally:
                core.DATA_FILE, core._DATA_CACHE = orig_df, orig_c
                if hasattr(core, "FIREBASE_URL"):
                    core.FIREBASE_URL = orig_fb

        # 3) life_core.consume_attendance_life_bonus preserves gold_bonus dish (rare_bonus=0)
        future_ts = time.time() + 3600
        life_data = {
            "life_users": {
                "1": {
                    "77": {
                        "active_buffs": [
                            {
                                "name": "골드 구이",
                                "expires_at": future_ts,
                                "attendance_bonus": 20,
                                "rare_bonus": 0.0,
                                "gold_bonus": 0.25,
                            }
                        ]
                    }
                }
            }
        }
        bonus, _ = life_core.consume_attendance_life_bonus(life_data, 1, 77)
        self.assertEqual(bonus, 20)
        rem_buffs = life_data["life_users"]["1"]["77"]["active_buffs"]
        self.assertEqual(len(rem_buffs), 1)
        self.assertEqual(rem_buffs[0]["attendance_bonus"], 0)
        self.assertEqual(rem_buffs[0]["gold_bonus"], 0.25)

        # 4) other_life_core._check_challenge_done recognizes migrated legacy ending IDs
        legacy_key = next(iter(other_life_core.LEGACY_ENDING_MAP))
        mapped_id = other_life_core.LEGACY_ENDING_MAP[legacy_key]
        mapped_meta = other_life_core.ENDINGS[mapped_id]
        fake_ol_u = {"unlocked_endings": {legacy_key: 1}, "history": []}
        self.assertTrue(
            other_life_core._check_challenge_done(
                fake_ol_u,
                {"origin_id": mapped_meta["origin_id"], "career": mapped_meta["career"]},
            )
        )
        self.assertTrue(other_life_core._check_challenge_done(fake_ol_u, {"min_endings": 1}))

        # 5) sns_embed_core._sanitize_discord_url preserves signed percent-escapes
        signed_url = "https://cdn.discordapp.com/attachments/1/2/pic.png?ex=abc&sig=a%2Fb%2Bc%3D"
        cleaned_url = sns_embed_core._sanitize_discord_url(signed_url)
        self.assertIn("%2F", cleaned_url)
        self.assertIn("%2B", cleaned_url)
        self.assertIn("%3D", cleaned_url)

        # 7) rank_core attachment spam & solo/deaf voice pause
        chat_tracker = rank_core.ChatAntiSpamTracker(cooldown_sec=10.0)
        ok1, _, _ = chat_tracker.check_and_record(1, 77, "", has_attachment=True, now=100.0)
        ok2, reason2, _ = chat_tracker.check_and_record(1, 77, "", has_attachment=True, now=115.0)
        self.assertTrue(ok1)
        self.assertFalse(ok2)
        self.assertEqual(reason2, "attachment_cooldown")

        m_human_solo = types.SimpleNamespace(id=1, bot=False, voice=types.SimpleNamespace(self_deaf=False, deaf=False))
        m_bot = types.SimpleNamespace(id=2, bot=True, voice=types.SimpleNamespace(self_deaf=False, deaf=False))
        m_deaf = types.SimpleNamespace(id=3, bot=False, voice=types.SimpleNamespace(self_deaf=True, deaf=False))
        vc_solo = types.SimpleNamespace(id=50, category_id=None, members=[m_human_solo, m_bot])
        vc_pair_deaf = types.SimpleNamespace(id=51, category_id=None, members=[m_human_solo, m_deaf])
        self.assertFalse(rank_core.VoiceSessionTracker.is_member_voice_eligible(m_human_solo, vc_solo))
        self.assertFalse(rank_core.VoiceSessionTracker.is_member_voice_eligible(m_deaf, vc_pair_deaf))

        # 8) fishing_core tank non-retroactive feed buff & custom tournament anti-farm guard
        t0 = datetime.datetime(2026, 12, 27, 10, 0, tzinfo=core.KST)
        t1 = datetime.datetime(2026, 12, 27, 12, 0, tzinfo=core.KST)
        u_tank = {
            "tank": [{"rarity": 1, "is_trophy": False, "variant": None}],
            "last_tank_collect": t0.isoformat(),
            "tank_feed_buff_until": None,
            "tank_banked_gold": 0,
        }
        before_pending, base_rate = fishing_core.get_tank_pending_gold(u_tank, now=t1)
        fishing_core._accrue_tank_pending_to_bank(u_tank, now=t1)
        u_tank["tank_feed_buff_until"] = (t1 + datetime.timedelta(hours=2)).isoformat()
        after_pending, boosted_rate = fishing_core.get_tank_pending_gold(u_tank, now=t1)
        self.assertEqual(after_pending, before_pending)
        self.assertGreater(boosted_rate, base_rate)

        t_data = {}
        tourney = {
            "id": "custom_1",
            "title": "테스트 대회",
            "is_auto_weekend": False,
            "started_at": t1.isoformat(),
            "ends_at": (t1 + datetime.timedelta(hours=1)).isoformat(),
            "participants": {"77": {"user_id": "77", "user_name": "Solo", "seasonal_pts": 500, "catch_count": 1}},
        }
        res = fishing_core._settle_tournament_unlocked(t_data, 1, tourney)
        self.assertTrue(res["prizes_forfeited"])
        self.assertEqual(res["final_rankings"][0]["reward_gold"], 0)
        self.assertEqual(res["final_rankings"][0]["reward_crystals"], 0)

    def test_ci_ruff_banner_redirects_and_background_task_tracking(self):
        import ast
        import builtins
        import pathlib
        import types
        from unittest.mock import MagicMock, patch
        import bot as bot_mod
        from cogs import music as music_mod

        # 1) Direct assignment keeps atexit flush hook registered
        self.assertIs(getattr(builtins, "_norosi_atexit_flush_fn", None), core.flush_pending_saves)

        # 2) extract_message_text handles multi-item type-24 collapsible without leaking between items
        msg = types.SimpleNamespace(
            embeds=[],
            components=[
                {
                    "type": 24,
                    "items": [
                        {
                            "label": "섹션 A",
                            "components": [{"type": 10, "content": "본문 A"}],
                        },
                        {
                            "label": "섹션 B",
                            "components": [{"components": [{"type": 10, "content": "본문 B"}]}],
                        },
                    ],
                }
            ],
        )
        extracted = core.extract_message_text(msg)
        self.assertEqual(extracted, "### 섹션 A\n본문 A\n\n### 섹션 B\n본문 B")

        # 3) _download_banner_bytes_from_url: relative multi-hop redirect, unsafe target, too many redirects
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16

        class _FakeContent:
            def __init__(self, payload: bytes):
                self._payload = payload

            async def read(self, n: int = -1) -> bytes:
                return self._payload if n < 0 else self._payload[:n]

        class _FakeResp:
            def __init__(self, status: int, headers: dict[str, str], payload: bytes = b""):
                self.status = status
                self.headers = headers
                self.content_length = len(payload)
                self.content = _FakeContent(payload)

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

        class _FakeSession:
            def __init__(self, routes: dict[str, _FakeResp]):
                self._routes = routes
                self.requested_urls: list[str] = []

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            def get(self, url: str, allow_redirects: bool = False):
                if allow_redirects:
                    raise AssertionError("allow_redirects must be False")
                self.requested_urls.append(url)
                return self._routes[url]

        checked_urls: list[str] = []

        def _check_safe(u: str) -> bool:
            checked_urls.append(u)
            return "127.0.0.1" not in u

        # 3a) Relative redirect -> final .png with octet-stream header succeeds
        routes_ok = {
            "https://example.com/start": _FakeResp(302, {"Location": "/cdn/step2"}),
            "https://example.com/cdn/step2": _FakeResp(302, {"Location": "https://cdn.example/final.png"}),
            "https://cdn.example/final.png": _FakeResp(200, {"Content-Type": "application/octet-stream"}, png_bytes),
        }
        sess_ok = _FakeSession(routes_ok)
        with (
            patch.object(core, "is_safe_external_url", side_effect=_check_safe),
            patch.object(bot_mod.aiohttp, "ClientSession", return_value=sess_ok),
        ):
            got = asyncio.run(bot_mod._download_banner_bytes_from_url("https://example.com/start"))
        self.assertEqual(got, png_bytes)
        self.assertEqual(
            checked_urls,
            [
                "https://example.com/start",
                "https://example.com/cdn/step2",
                "https://cdn.example/final.png",
            ],
        )

        # 3b) Unsafe redirect target is blocked
        routes_unsafe = {
            "https://example.com/start": _FakeResp(302, {"Location": "http://127.0.0.1/secret"}),
        }
        sess_unsafe = _FakeSession(routes_unsafe)
        with (
            patch.object(core, "is_safe_external_url", side_effect=_check_safe),
            patch.object(bot_mod.aiohttp, "ClientSession", return_value=sess_unsafe),
        ):
            with self.assertRaisesRegex(ValueError, "안전하지 않은 리다이렉트 URL"):
                asyncio.run(bot_mod._download_banner_bytes_from_url("https://example.com/start"))

        # 3c) Redirect loop exceeding 3 hops is rejected
        routes_loop = {
            f"https://example.com/hop{i}": _FakeResp(302, {"Location": f"https://example.com/hop{i + 1}"})
            for i in range(5)
        }
        sess_loop = _FakeSession(routes_loop)
        with (
            patch.object(core, "is_safe_external_url", return_value=True),
            patch.object(bot_mod.aiohttp, "ClientSession", return_value=sess_loop),
        ):
            with self.assertRaisesRegex(ValueError, "리다이렉트 횟수가 너무 많습니다"):
                asyncio.run(bot_mod._download_banner_bytes_from_url("https://example.com/hop0"))

        # 4) AST check: no bare expression-statement create_task(...) calls in bot.py, core.py, cogs/*.py
        repo_root = pathlib.Path(__file__).resolve().parent.parent
        py_files = [repo_root / "bot.py", repo_root / "core.py", *sorted((repo_root / "cogs").glob("*.py"))]
        bare_calls: list[str] = []
        for path in py_files:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                    fn = node.value.func
                    fn_name = fn.attr if isinstance(fn, ast.Attribute) else (fn.id if isinstance(fn, ast.Name) else "")
                    if fn_name == "create_task":
                        bare_calls.append(f"{path.name}:{node.lineno}")
        self.assertEqual(bare_calls, [], f"Unreferenced create_task calls found: {bare_calls}")

        # 5) GuildVoicePlaylistPlayer.set_sleep_timer falls back synchronously when no loop is running
        fake_guild = types.SimpleNamespace(id=424242)
        player = music_mod.GuildVoicePlaylistPlayer(bot=MagicMock(), guild=fake_guild)
        player.stay_247 = True
        with patch.object(core, "clear_voice_247_config") as mock_clear:
            player.set_sleep_timer(5)
        self.assertFalse(player.stay_247)
        mock_clear.assert_called_once_with(424242)

    def test_multi_ticket_panels_crud_live_edit_routing_and_cleanup(self):
        import types
        from unittest.mock import AsyncMock, MagicMock, patch
        import discord
        import bot as bot_mod
        import core
        import ticket_core
        from cogs import tickets as tickets_cog

        cleanup = TestFishingBanners._setup_temp_env(self)
        try:
            # 1) Legacy single-panel config auto-migrates transparently to "default"
            d = core.load_data()
            d["ticket_configs"] = {
                "100": {
                    "panel_channel_id": 501,
                    "panel_message_id": 601,
                    "staff_role_id": 701,
                    "category_id": 801,
                    "log_channel_id": 901,
                    "mode": "channel",
                    "max_per_user": 1,
                    "counter": 5,
                    "panel_title": "레거시 문의",
                    "panel_desc": "기존 안내 문구",
                    "button_label": "레거시 열기",
                    "updated_at": "2026-12-20 10:00:00",
                }
            }
            core.save_data(d)

            def_cfg = ticket_core.get_ticket_config(100)
            self.assertEqual(def_cfg["id"], ticket_core.DEFAULT_TICKET_PANEL_ID)
            self.assertEqual(def_cfg["panel_title"], "레거시 문의")
            self.assertEqual(def_cfg["staff_role_id"], 701)
            self.assertEqual(def_cfg["counter"], 5)

            ticket_core.update_ticket_config(100, button_label="기본 문의 버튼")
            self.assertEqual(ticket_core.get_ticket_config(100)["button_label"], "기본 문의 버튼")
            raw_root = core.load_data()["ticket_configs"]["100"]
            self.assertEqual(raw_root["button_label"], "기본 문의 버튼")
            self.assertIn("default", raw_root["panels"])

            # 2) Create multiple independent panels and enforce max cap (20)
            ok2, _, p2 = ticket_core.create_ticket_panel(
                100,
                name="신고 제보",
                panel_title="🚨 신고 센터",
                panel_desc="신고 내용을 작성해 주세요.",
                button_label="🚨 신고하기",
                panel_channel_id=502,
                staff_role_id=702,
                category_id=802,
                log_channel_id=902,
                mode="thread",
                max_per_user=2,
            )
            self.assertTrue(ok2)
            self.assertIsNotNone(p2)
            ok3, _, p3 = ticket_core.create_ticket_panel(
                100,
                name="제휴 문의",
                panel_title="🤝 제휴 안내",
                panel_desc="제휴 제안 내용을 적어주세요.",
                button_label="🤝 제휴 문의",
                panel_channel_id=503,
                staff_role_id=703,
                category_id=803,
                log_channel_id=903,
                mode="channel",
                max_per_user=3,
            )
            self.assertTrue(ok3)
            self.assertEqual(len(ticket_core.list_ticket_panels(100)), 3)

            # Fill up to MAX_TICKET_PANELS_PER_GUILD (20) and verify cap rejection
            for i in range(ticket_core.MAX_TICKET_PANELS_PER_GUILD - 3):
                ok_x, _, px = ticket_core.create_ticket_panel(100, name=f"추가{i}")
                self.assertTrue(ok_x)
                self.assertIsNotNone(px)
            self.assertEqual(len(ticket_core.list_ticket_panels(100)), ticket_core.MAX_TICKET_PANELS_PER_GUILD)
            ok_over, _, p_over = ticket_core.create_ticket_panel(100, name="초과")
            self.assertFalse(ok_over)
            self.assertIsNone(p_over)
            # Clean extra dummy panels back to 3 (default, p2, p3)
            for p_extra in ticket_core.list_ticket_panels(100):
                if p_extra["id"] not in ("default", p2["id"], p3["id"]):
                    ok_del, _, _ = ticket_core.delete_ticket_panel(100, p_extra["id"])
                    self.assertTrue(ok_del)
            self.assertEqual(len(ticket_core.list_ticket_panels(100)), 3)

            # 3) reserve/rollback preserve panels & keep monotonic guild counter
            n1 = ticket_core.reserve_next_ticket_number(100)
            self.assertEqual(n1, 6)
            self.assertEqual(len(ticket_core.list_ticket_panels(100)), 3)
            ticket_core.rollback_ticket_number(100, 6)
            self.assertEqual(ticket_core.get_ticket_config(100)["counter"], 5)
            self.assertEqual(len(ticket_core.list_ticket_panels(100)), 3)
            n2 = ticket_core.reserve_next_ticket_number(100)
            self.assertEqual(n2, 6)

            # 4) Per-panel max_per_user isolation & deleted panel rejection
            ticket_core.register_ticket(
                100, 1001, 200, "유저", "기본문의", "본문",
                ticket_no=n2, panel_id="default", panel_name="기본 1:1 문의",
            )
            allowed_def, _, _ = ticket_core.can_open_ticket(100, 200, panel_id="default")
            allowed_p2, _, _ = ticket_core.can_open_ticket(100, 200, panel_id=p2["id"])
            allowed_deleted, msg_deleted, _ = ticket_core.can_open_ticket(100, 200, panel_id="p_missing")
            self.assertFalse(allowed_def)
            self.assertTrue(allowed_p2)
            self.assertFalse(allowed_deleted)
            self.assertIn("삭제", msg_deleted)
            # Legacy zero-panel_id count stays total open count across panels
            self.assertEqual(ticket_core.count_user_open_tickets(100, 200), 1)
            self.assertEqual(ticket_core.count_user_open_tickets(100, 200, panel_id=p2["id"]), 0)

            # 5) custom_id stays legacy for default, deterministic suffix for extra panels
            pv_def = tickets_cog.TicketPanelV2View(panel_id="default")
            pv_p2 = tickets_cog.TicketPanelV2View(panel_id=p2["id"], panel_name=p2["name"])
            self.assertEqual(pv_def.btn_open_ticket.custom_id, "norosi:TicketPanelView:open_ticket")
            self.assertEqual(pv_p2.btn_open_ticket.custom_id, f"norosi:TicketPanelView:open_ticket:{p2['id']}")

            # 6) SafeView reconstruction in guild & DM contexts + delete protection
            sample_user = types.SimpleNamespace(id=101, display_name="관리자", name="admin", mention="<@101>", guild_permissions=discord.Permissions(administrator=True))
            sample_guild = types.SimpleNamespace(id=100, name="테스트서버", icon=None, get_channel=lambda _cid: None, get_role=lambda _rid: None)
            inter_guild = types.SimpleNamespace(user=sample_user, guild=sample_guild, guild_id=100, channel=None, channel_id=0, client=MagicMock(), message=None, data={})
            inter_dm = types.SimpleNamespace(user=sample_user, guild=None, guild_id=None, channel=None, channel_id=0, client=MagicMock(), message=None, data={})
            for cls in (tickets_cog.TicketPanelManagerView, tickets_cog.TicketPanelDeleteConfirmView):
                self.assertIsNotNone(core.reconstruct_safe_view(cls, inter_guild))
                self.assertIsNotNone(core.reconstruct_safe_view(cls, inter_dm))
            ok_del_def, _, _ = ticket_core.delete_ticket_panel(100, "default")
            self.assertFalse(ok_del_def)

            async def _run():
                # 6b) bot.py restart fallback routes custom panel_id
                test_bot = bot_mod.NorosiBot()
                inter_fb = types.SimpleNamespace(
                    data={"custom_id": f"norosi:TicketPanelView:open_ticket:{p2['id']}", "component_type": 2},
                    message=types.SimpleNamespace(id=1, embeds=[], components=[]),
                    user=sample_user,
                    guild=sample_guild,
                    guild_id=100,
                    channel=None,
                    response=types.SimpleNamespace(is_done=lambda: False, send_message=AsyncMock()),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                with patch.object(tickets_cog, "_handle_open_ticket_click", new=AsyncMock()) as mocked_open:
                    await test_bot.handle_persistent_button_fallback(inter_fb)
                    mocked_open.assert_awaited_once_with(inter_fb, panel_id=p2["id"])

                # 7) TicketPanelEditModal creates panel & live-edits posted V2 panel
                mgr_view = tickets_cog.TicketPanelManagerView(guild_id=100, author_id=101)
                mgr_view.message = types.SimpleNamespace(edit=AsyncMock())
                create_modal = tickets_cog.TicketPanelEditModal(guild_id=100, is_create=True, manager_view=mgr_view)
                create_modal.panel_name._value = "버그 제보"
                create_modal.panel_title._value = "🛠️ 버그 제보 센터"
                create_modal.panel_desc._value = "재현 방법을 적어주세요."
                create_modal.button_label._value = "🛠️ 버그 제보"
                inter_m = types.SimpleNamespace(
                    guild=sample_guild,
                    guild_id=100,
                    user=sample_user,
                    response=types.SimpleNamespace(is_done=lambda: False, defer=AsyncMock(), send_message=AsyncMock()),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                await create_modal.on_submit(inter_m)
                created_id = mgr_view.selected_panel_id
                self.assertNotIn(created_id, ("default", p2["id"], p3["id"]))
                self.assertEqual(ticket_core.get_ticket_panel(100, created_id)["name"], "버그 제보")

                ticket_core.update_ticket_panel(100, p2["id"], panel_channel_id=502, panel_message_id=602)
                v2_edit = AsyncMock()
                v2_msg = types.SimpleNamespace(id=602, flags=types.SimpleNamespace(is_components_v2=True), edit=v2_edit)
                ch502 = types.SimpleNamespace(id=502, fetch_message=AsyncMock(return_value=v2_msg))
                guild_live = types.SimpleNamespace(
                    id=100,
                    name="테스트서버",
                    icon=None,
                    get_channel=lambda cid: ch502 if cid == 502 else None,
                    get_role=lambda _rid: None,
                )
                edit_modal = tickets_cog.TicketPanelEditModal(guild_id=100, panel_id=p2["id"], is_create=False, manager_view=mgr_view)
                edit_modal.panel_name._value = "긴급 신고"
                edit_modal.panel_title._value = "🚨 긴급 신고 센터"
                edit_modal.panel_desc._value = "수정된 안내 문구"
                edit_modal.button_label._value = "🚨 긴급 접수"
                inter_edit = types.SimpleNamespace(
                    guild=guild_live,
                    guild_id=100,
                    user=sample_user,
                    response=types.SimpleNamespace(is_done=lambda: False, defer=AsyncMock(), send_message=AsyncMock()),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                await edit_modal.on_submit(inter_edit)
                updated_p2 = ticket_core.get_ticket_panel(100, p2["id"])
                self.assertEqual(updated_p2["name"], "긴급 신고")
                self.assertEqual(updated_p2["panel_title"], "🚨 긴급 신고 센터")
                self.assertEqual(updated_p2["button_label"], "🚨 긴급 접수")
                v2_edit.assert_awaited_once()
                edited_view = v2_edit.call_args.kwargs["view"]
                self.assertIsInstance(edited_view, tickets_cog.TicketPanelV2View)
                self.assertEqual(edited_view.btn_open_ticket.label, "🚨 긴급 접수")
                self.assertEqual(edited_view.btn_open_ticket.custom_id, f"norosi:TicketPanelView:open_ticket:{p2['id']}")

                # 8) Staff isolation & per-panel close transcript log channel
                rec_p2 = ticket_core.register_ticket(
                    100, 1002, 200, "유저", "신고합니다", "상세내용",
                    ticket_no=7, panel_id=p2["id"], panel_name="긴급 신고",
                )
                m_staff_def = types.SimpleNamespace(id=301, roles=[types.SimpleNamespace(id=701)], guild_permissions=discord.Permissions.none())
                m_staff_p2 = types.SimpleNamespace(id=302, roles=[types.SimpleNamespace(id=702)], guild_permissions=discord.Permissions.none())
                self.assertFalse(tickets_cog._is_ticket_staff(m_staff_def, 100, None, rec_p2))
                self.assertTrue(tickets_cog._is_ticket_staff(m_staff_p2, 100, None, rec_p2))
                self.assertTrue(tickets_cog._is_ticket_staff(m_staff_def, 100, None))
                self.assertTrue(tickets_cog._is_ticket_staff(m_staff_p2, 100, None))

                log902 = types.SimpleNamespace(id=902, send=AsyncMock())
                log901 = types.SimpleNamespace(id=901, send=AsyncMock())
                guild_close = types.SimpleNamespace(
                    id=100,
                    name="테스트서버",
                    filesize_limit=10 * 1024 * 1024,
                    get_channel=lambda cid: log902 if cid == 902 else (log901 if cid == 901 else None),
                    get_member=lambda _uid: None,
                )
                async def _empty_history(**_kw):
                    if False:
                        yield None
                ch_tkt = types.SimpleNamespace(id=1002, name="ticket-0007", history=_empty_history)
                actor = types.SimpleNamespace(id=302, display_name="신고담당", name="staff2", mention="<@302>", roles=[types.SimpleNamespace(id=702)], guild_permissions=discord.Permissions.none())
                ok_close, _, _, txt_file = await tickets_cog._perform_close_ticket(guild_close, ch_tkt, actor)
                self.assertTrue(ok_close)
                log902.send.assert_awaited_once()
                log901.send.assert_not_awaited()
                transcript_txt = txt_file.fp.read().decode("utf-8")
                self.assertIn("티켓 종류  : 긴급 신고", transcript_txt)

                # Deleting non-default panel preserves existing ticket records
                ok_del_p2, _, _ = ticket_core.delete_ticket_panel(100, p2["id"])
                self.assertTrue(ok_del_p2)
                self.assertIsNotNone(ticket_core.get_ticket(100, 1002))

                # 9) TicketStandaloneCog cleanup removes deleted channel/role across ALL panels
                st_cog = tickets_cog.TicketStandaloneCog(types.SimpleNamespace())
                await st_cog.on_guild_channel_delete(types.SimpleNamespace(id=503, guild=guild_close))
                await st_cog.on_guild_role_delete(types.SimpleNamespace(id=703, guild=guild_close))
                p3_after = ticket_core.get_ticket_panel(100, p3["id"])
                self.assertIsNone(p3_after["panel_channel_id"])
                self.assertIsNone(p3_after["staff_role_id"])
                self.assertEqual(ticket_core.get_ticket_panel(100, "default")["staff_role_id"], 701)

            import asyncio
            asyncio.run(_run())
        finally:
            cleanup()

    def test_attendance_v2_layout_collapsible_restore_mentions_and_fallback(self):
        """Verify attendance V2 layout, Collapsible italic stripping, V2 ranking restore,
        AllowedMentions.none(), 2-step sequential Collapsible+Overflow fallback, and user-installable commands."""
        import asyncio
        import datetime
        import json
        import time
        import types
        from unittest.mock import AsyncMock, MagicMock, patch

        import discord

        import core
        from cogs import dday

        cleanup = TestFishingBanners._setup_temp_env(self)
        orig_ov = core._V2_OVERFLOW_DISABLED_UNTIL
        orig_co = core._V2_COLLAPSIBLE_DISABLED_UNTIL
        try:
            core._V2_OVERFLOW_DISABLED_UNTIL = 0.0
            core._V2_COLLAPSIBLE_DISABLED_UNTIL = 0.0

            def _collect_types(nodes):
                out = []
                for n in (nodes or []):
                    if not isinstance(n, dict):
                        continue
                    out.append(n.get("type"))
                    if isinstance(n.get("components"), list):
                        out.extend(_collect_types(n["components"]))
                    if isinstance(n.get("accessory"), dict):
                        out.extend(_collect_types([n["accessory"]]))
                return out

            def _collect_colls(nodes):
                out = []
                for n in (nodes or []):
                    if not isinstance(n, dict):
                        continue
                    if n.get("type") == 24:
                        out.append(n)
                    if isinstance(n.get("components"), list):
                        out.extend(_collect_colls(n["components"]))
                return out

            def _collect_action_cids(nodes):
                out = []
                for n in (nodes or []):
                    if not isinstance(n, dict):
                        continue
                    if n.get("type") in (2, 26) and n.get("custom_id"):
                        out.append(str(n["custom_id"]))
                    if n.get("type") == 25:
                        for grp in (n.get("groups") or []):
                            out.extend(_collect_action_cids(grp.get("components") or []))
                    if isinstance(n.get("components"), list):
                        out.extend(_collect_action_cids(n["components"]))
                return out

            def _total_td_len(nodes):
                total = 0
                for n in (nodes or []):
                    if not isinstance(n, dict):
                        continue
                    if n.get("type") == 10:
                        total += len(str(n.get("content") or ""))
                    if n.get("type") == 24:
                        for it in (n.get("items") or []):
                            total += _total_td_len(it.get("components") or [])
                    if isinstance(n.get("components"), list):
                        total += _total_td_len(n["components"])
                return total

            async def _run():
                user = types.SimpleNamespace(
                    id=444001,
                    display_name="출석V2유저",
                    name="att_v2",
                    mention="<@444001>",
                    display_avatar=types.SimpleNamespace(url="https://cdn.discordapp.com/embed/avatars/0.png"),
                )
                guild = types.SimpleNamespace(
                    id=555001,
                    name="출석V2서버",
                    get_member=lambda _uid: None,
                )
                inter = types.SimpleNamespace(
                    user=user,
                    guild=guild,
                    guild_id=555001,
                    client=MagicMock(),
                    message=types.SimpleNamespace(id=1, flags=types.SimpleNamespace(ephemeral=False)),
                    response=types.SimpleNamespace(
                        is_done=lambda: True,
                        defer=AsyncMock(),
                        send_message=AsyncMock(),
                        edit_message=AsyncMock(),
                    ),
                    edit_original_response=AsyncMock(),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )

                # 1 & 2) Fresh and duplicate check-in V2 layouts
                emb_fresh, f_fresh, v_fresh = await dday.execute_and_build_attendance_response(inter, MagicMock())
                emb_dup, f_dup, v_dup = await dday.execute_and_build_attendance_response(inter, MagicMock())
                self.assertIsNone(f_fresh)
                self.assertIsNone(f_dup)

                for tag, emb, view in (("fresh", emb_fresh, v_fresh), ("dup", emb_dup, v_dup)):
                    kw = core.build_v2_send_kwargs(embed=emb, view=view, wait=True)
                    comps = kw["view"].to_components()
                    types_seen = _collect_types(comps)
                    self.assertIn(17, types_seen, f"{tag} missing Container")
                    self.assertIn(9, types_seen, f"{tag} missing Section")
                    self.assertIn(11, types_seen, f"{tag} missing Thumbnail")
                    sec_node = next(k for k in comps[0]["components"] if k.get("type") == 9)
                    self.assertEqual(sec_node["accessory"].get("size"), 2, f"{tag} thumbnail size must be 2")
                    self.assertTrue(core.has_v2_overflow_menu(comps), f"{tag} missing Overflow Menu")
                    colls = _collect_colls(comps)
                    self.assertEqual(len(colls), 1, f"{tag} should emit single Collapsible node")
                    self.assertEqual(len(colls[0]["items"]), 2, f"{tag} should collapse both calendar and goals")
                    cal_item, goal_item = colls[0]["items"][0], colls[0]["items"][1]
                    self.assertIn("출석 달력", cal_item["label"])
                    self.assertFalse(cal_item.get("expanded"), f"{tag} calendar must start collapsed")
                    self.assertIn("%", cal_item.get("description", ""))
                    self.assertNotIn("외 ", cal_item.get("description", ""))
                    self.assertNotIn("일   월", cal_item.get("description", ""))
                    cal_item_text = "\n".join(str(c.get("content") or "") for c in (cal_item.get("components") or []))
                    self.assertIn("-" * 34, cal_item_text)
                    self.assertIn("출석 목표", goal_item["label"])
                    self.assertFalse(goal_item.get("expanded"), f"{tag} goals must start collapsed")
                    self.assertNotIn("*(", goal_item.get("description", ""))
                    # Summary must stay visible outside Collapsible while calendar is folded
                    sec_texts = "\n".join(
                        str(sc.get("content") or "")
                        for sc in (sec_node.get("components") or [])
                        if isinstance(sc, dict) and sc.get("type") == 10
                    )
                    top_texts = "\n".join(
                        str(k.get("content") or "")
                        for k in comps[0]["components"]
                        if k.get("type") == 10
                    )
                    visible_texts = f"{sec_texts}\n{top_texts}"
                    self.assertNotIn("출석 달력", top_texts, f"{tag} calendar must be folded inside Collapsible")
                    self.assertIn("연속 출석", visible_texts, f"{tag} missing streak summary")
                    self.assertIn("누적 출석", visible_texts, f"{tag} missing total summary")
                    if tag == "fresh":
                        self.assertIn("오늘 `1`번째 출석", visible_texts)
                    # Plain attendance: no currency/RPG/unrelated feature clutter anywhere in embed or V2 JSON
                    emb_all_text = "\n".join([
                        emb.title or "",
                        emb.description or "",
                        getattr(emb.footer, "text", "") or "",
                        *[f"{f.name}\n{f.value}" for f in emb.fields],
                    ])
                    v2_json = json.dumps(comps, ensure_ascii=False)
                    for forbidden in ("💎", "크리스탈", "생활 활동", "동반 펫", "일일 루틴", "오늘목표", "내 농장", "주간추첨", "/설정", "🌌"):
                        self.assertNotIn(forbidden, emb_all_text, f"{tag} embed leaked forbidden term: {forbidden}")
                        self.assertNotIn(forbidden, v2_json, f"{tag} V2 JSON leaked forbidden term: {forbidden}")
                    self.assertLessEqual(core._count_v2_components(comps), 40)
                    self.assertLessEqual(_total_td_len(comps), 3950)
                    expected_cids = {str(ch.custom_id) for ch in view.walk_children() if isinstance(ch, discord.ui.Button)}
                    self.assertEqual(expected_cids, set(_collect_action_cids(comps)))

                # AttendanceQuickActionView contains ONLY pure attendance actions
                for attr in ("open_calendar", "open_guild_rank", "open_global_rank", "toggle_attendance_notify"):
                    self.assertTrue(hasattr(v_fresh, attr), f"Missing pure attendance control {attr}")
                for removed_attr in ("open_daily_routine", "open_todo_grass", "open_my_farm", "open_weekly_lottery", "open_quick_menu"):
                    self.assertFalse(hasattr(v_fresh, removed_attr), f"Non-attendance button {removed_attr} must be removed")

                # Notify toggle flips user attendance reminder pref cleanly
                before_notify = core.is_user_personal_notify_enabled(core.load_data(), user.id, "attendance")
                with patch.object(core, "safe_send_response", new=AsyncMock()) as mocked_notify_resp:
                    await v_fresh.toggle_attendance_notify.callback(inter)
                after_notify = core.is_user_personal_notify_enabled(core.load_data(), user.id, "attendance")
                self.assertEqual(after_notify, not before_notify)
                mocked_notify_resp.assert_awaited_once()
                # Toggle back to verify both directions
                with patch.object(core, "safe_send_response", new=AsyncMock()):
                    await v_fresh.toggle_attendance_notify.callback(inter)
                self.assertEqual(core.is_user_personal_notify_enabled(core.load_data(), user.id, "attendance"), before_notify)

                # Calendar view check & monospace grid integrity
                cal_info = core.build_monthly_attendance_calendar(555001, "출석V2서버", 444001, "출석V2유저")
                cal_lines = cal_info["calendar_text"].splitlines()
                self.assertEqual(cal_lines[1], "-" * 34)
                for row_line in cal_lines[2:]:
                    self.assertEqual(len(row_line), 34, f"Calendar row not 34 cols: {row_line!r}")
                cal_view = dday.AttendanceCalendarView(MagicMock(), user, cal_info, viewer=user)
                self.assertEqual(cal_view.check_now_btn.label, "✅ 오늘 출석 완료")
                cal_kw = core.build_v2_send_kwargs(embed=cal_view.build_embed(), view=cal_view, wait=True)
                cal_comps = cal_kw["view"].to_components()
                cal_json = json.dumps(cal_comps, ensure_ascii=False)
                for forbidden in ("💎", "크리스탈", "🌌"):
                    self.assertNotIn(forbidden, cal_json, f"Calendar V2 leaked {forbidden}")
                self.assertTrue(core.has_v2_overflow_menu(cal_comps))
                cal_sec = next(k for k in cal_comps[0]["components"] if k.get("type") == 9)
                self.assertEqual(cal_sec["accessory"].get("size"), 2)
                cal_colls = _collect_colls(cal_comps)
                self.assertEqual(len(cal_colls), 1)
                self.assertEqual(len(cal_colls[0]["items"]), 1, "AttendanceCalendarView should keep calendar expanded and fold only goals")
                self.assertIn("출석 목표", cal_colls[0]["items"][0]["label"])
                self.assertNotIn("*(", cal_colls[0]["items"][0].get("description", ""))
                self.assertLessEqual(core._count_v2_components(cal_comps), 40)
                self.assertLessEqual(_total_td_len(cal_comps), 3950)
                cal_expected_cids = {str(ch.custom_id) for ch in cal_view.walk_children() if isinstance(ch, discord.ui.Button)}
                self.assertEqual(cal_expected_cids, set(_collect_action_cids(cal_comps)))

                # Past-month browsing keeps checked_today accurate and returns fixed-width grid
                now_kst = datetime.datetime.now(core.KST)
                prev_y, prev_m = (now_kst.year - 1, 12) if now_kst.month == 1 else (now_kst.year, now_kst.month - 1)
                past_cal = core.build_monthly_attendance_calendar(
                    555001, "출석V2서버", 444001, "출석V2유저", year=prev_y, month=prev_m
                )
                self.assertFalse(past_cal["is_current_month"])
                self.assertTrue(past_cal["can_next"])
                self.assertTrue(past_cal["checked_today"], "Past month view must preserve today's checked_today state")
                self.assertEqual(past_cal["calendar_text"].splitlines()[1], "-" * 34)
                for row_line in past_cal["calendar_text"].splitlines()[2:]:
                    self.assertEqual(len(row_line), 34)

                # AttendanceCalendarView month navigation & _restore_from_message from pure V2 message
                with patch.object(core, "safe_edit_response", new=AsyncMock()) as mocked_cal_edit:
                    await cal_view.prev_month_btn.callback(inter)
                self.assertEqual((cal_view.year, cal_view.month), (prev_y, prev_m))
                self.assertFalse(cal_view.next_month_btn.disabled)
                self.assertFalse(cal_view.current_month_btn.disabled)
                mocked_cal_edit.assert_awaited_once()

                cal_view.bind_v2_payload(embeds=[cal_view.build_embed()])
                v2_cal_msg = types.SimpleNamespace(embeds=[], components=cal_view.to_components(), flags=types.SimpleNamespace(components_v2=True))
                inter_cal_restore = types.SimpleNamespace(user=user, guild=guild, guild_id=555001, client=MagicMock(), message=v2_cal_msg)
                cal_restored = dday.AttendanceCalendarView(MagicMock(), user, cal_info, viewer=user)
                cal_restored._restore_from_message(inter_cal_restore)
                self.assertEqual((cal_restored.year, cal_restored.month), (prev_y, prev_m))
                self.assertFalse(cal_restored.next_month_btn.disabled)

                with patch.object(core, "safe_edit_response", new=AsyncMock()):
                    await cal_view.next_month_btn.callback(inter)
                self.assertEqual((cal_view.year, cal_view.month), (now_kst.year, now_kst.month))
                self.assertTrue(cal_view.next_month_btn.disabled)

                await cal_view.prev_month_btn.callback(inter)
                with patch.object(core, "safe_edit_response", new=AsyncMock()):
                    await cal_view.current_month_btn.callback(inter)
                self.assertEqual((cal_view.year, cal_view.month), (now_kst.year, now_kst.month))

                # Different viewer can browse months but is blocked from check_now_btn
                other_viewer = types.SimpleNamespace(
                    id=444999,
                    display_name="조회자",
                    name="viewer",
                    mention="<@444999>",
                    display_avatar=types.SimpleNamespace(url="https://cdn.discordapp.com/embed/avatars/1.png"),
                )
                viewer_cal = dday.AttendanceCalendarView(MagicMock(), user, dict(cal_info, checked_today=False), viewer=other_viewer)
                self.assertTrue(viewer_cal.check_now_btn.disabled)
                inter_viewer = types.SimpleNamespace(
                    user=other_viewer,
                    guild=guild,
                    guild_id=555001,
                    client=types.SimpleNamespace(_hot_reload_in_progress=False),
                    message=types.SimpleNamespace(id=2, flags=types.SimpleNamespace(ephemeral=False)),
                    response=types.SimpleNamespace(is_done=lambda: False, defer=AsyncMock(), send_message=AsyncMock(), edit_message=AsyncMock()),
                    edit_original_response=AsyncMock(),
                    followup=types.SimpleNamespace(send=AsyncMock()),
                )
                self.assertTrue(await viewer_cal.interaction_check(inter_viewer))
                with patch.object(core, "safe_send_response", new=AsyncMock()) as mocked_block_check:
                    await viewer_cal.check_now_btn.callback(inter_viewer)
                mocked_block_check.assert_awaited_once()

                # 3) AttendanceCalendarView.check_now_btn uses safe_edit_response and updates label
                cal_unchecked = dict(cal_info, checked_today=False)
                cal_btn_view = dday.AttendanceCalendarView(MagicMock(), user, cal_unchecked, viewer=user)
                self.assertEqual(cal_btn_view.check_now_btn.label, "📅 오늘 출석체크")
                with (
                    patch.object(core, "safe_edit_response", new=AsyncMock()) as mocked_edit,
                    patch.object(core, "send_v2", new=AsyncMock()) as mocked_send,
                ):
                    await cal_btn_view.check_now_btn.callback(inter)
                self.assertTrue(cal_btn_view.check_now_btn.disabled)
                self.assertEqual(cal_btn_view.check_now_btn.label, "✅ 오늘 출석 완료")
                mocked_edit.assert_awaited_once()
                mocked_send.assert_awaited_once()

                # 4) AttendanceRankingView monthly sort, today badge, and _restore_from_message from pure V2 message
                today_s = core.get_today_str()
                yesterday_s = core.get_yesterday_str()
                rank_data = {
                    "guild_attendance": {
                        "555001": {
                            str(444000 + i): {
                                "total_days": 30 - i,
                                "streak": i + 1,
                                "max_streak": i + 1,
                                "last_date": today_s if i == 14 else yesterday_s,
                                "monthly_dates": [today_s] if i == 14 else [],
                                "user_name": f"멤버{i}",
                            }
                            for i in range(15)
                        }
                    },
                    "user_profiles": {
                        str(444000 + i): {
                            "attendance": {
                                "total_days": 30 - i,
                                "streak": i + 1,
                                "max_streak": i + 1,
                                "last_date": today_s if i == 14 else yesterday_s,
                                "user_name": f"멤버{i}",
                            }
                        }
                        for i in range(15)
                    },
                }
                rv0 = dday.AttendanceRankingView(inter, rank_data, initial_scope="global", initial_sort="streak")
                rv0.current_page = 1
                rv0.bind_v2_payload(embeds=[rv0.build_embed()])
                v2_rank_msg = types.SimpleNamespace(embeds=[], components=rv0.to_components(), flags=types.SimpleNamespace(components_v2=True))
                inter_restore = types.SimpleNamespace(user=user, guild=guild, guild_id=555001, client=MagicMock(), message=v2_rank_msg)
                rv_restored = dday.AttendanceRankingView(inter_restore, rank_data)
                rv_restored._restore_from_message(inter_restore)
                self.assertEqual(rv_restored.scope, "global")
                self.assertEqual(rv_restored.sort_by, "streak")
                self.assertEqual(rv_restored.current_page, 1)

                # Monthly sort button & restore
                rv_month = dday.AttendanceRankingView(inter, rank_data, initial_scope="guild", initial_sort="total")
                with patch.object(core, "safe_edit_response", new=AsyncMock()):
                    await rv_month.sort_monthly_btn.callback(inter)
                self.assertEqual(rv_month.sort_by, "monthly")
                rv_month_emb = rv_month.build_embed()
                self.assertIn("이번 달 출석일순", rv_month_emb.description or "")
                self.assertIn("✅", rv_month_emb.fields[0].value)
                rv_month.bind_v2_payload(embeds=[rv_month_emb])
                v2_month_msg = types.SimpleNamespace(embeds=[], components=rv_month.to_components(), flags=types.SimpleNamespace(components_v2=True))
                inter_month_restore = types.SimpleNamespace(user=user, guild=guild, guild_id=555001, client=MagicMock(), message=v2_month_msg)
                rv_month_restored = dday.AttendanceRankingView(inter_month_restore, rank_data)
                rv_month_restored._restore_from_message(inter_month_restore)
                self.assertEqual(rv_month_restored.sort_by, "monthly")

                # 5) AllowedMentions.none() on attendance_ranking_cmd, open_guild_rank, and open_global_rank
                cog = dday.DDayCog(MagicMock())
                with patch.object(core, "send_v2", new=AsyncMock()) as mocked_rank_send:
                    await cog.attendance_ranking_cmd.callback(cog, inter)
                    am1 = mocked_rank_send.await_args.kwargs.get("allowed_mentions")
                    self.assertIsNotNone(am1)
                    self.assertFalse(am1.users)
                    self.assertFalse(am1.roles)
                    self.assertFalse(am1.everyone)
                with patch.object(core, "send_v2", new=AsyncMock()) as mocked_qv_send:
                    await v_fresh.open_guild_rank.callback(inter)
                    am2 = mocked_qv_send.await_args.kwargs.get("allowed_mentions")
                    self.assertIsNotNone(am2)
                    self.assertFalse(am2.users)
                    self.assertFalse(am2.roles)
                    self.assertFalse(am2.everyone)
                with patch.object(core, "send_v2", new=AsyncMock()) as mocked_gl_send:
                    await v_fresh.open_global_rank.callback(inter)
                    am3 = mocked_gl_send.await_args.kwargs.get("allowed_mentions")
                    self.assertIsNotNone(am3)
                    self.assertFalse(am3.users)
                    self.assertFalse(am3.roles)
                    self.assertFalse(am3.everyone)

                # 6) 2-step sequential HTTP 400 fallback in send_v2 (type 24 -> type 25 -> success)
                class _Fake400(discord.HTTPException):
                    def __init__(self, msg):
                        Exception.__init__(self, msg)
                        self.status = 400
                        self.code = 50035
                        self.text = msg

                seq_view = dday.AttendanceQuickActionView(MagicMock(), user)
                expected_seq_cids = {str(ch.custom_id) for ch in seq_view.walk_children() if isinstance(ch, discord.ui.Button)}
                attempts = []

                async def _seq_send(**kw):
                    comps_now = kw["view"].to_components()
                    attempts.append(comps_now)
                    if len(attempts) == 1:
                        raise _Fake400("Invalid Form Body: unknown component type 24 collapsible")
                    if len(attempts) == 2:
                        raise _Fake400("Invalid Form Body: unknown component type 25 overflow")
                    return types.SimpleNamespace(id=777888)

                with patch.object(core, "sync_v2_overflow_view_store"):
                    await core.send_v2(types.SimpleNamespace(send=_seq_send), embed=emb_fresh, view=seq_view)
                self.assertEqual(len(attempts), 3)
                self.assertTrue(core.has_v2_collapsible(attempts[0]))
                self.assertTrue(core.has_v2_overflow_menu(attempts[0]))
                self.assertFalse(core.has_v2_collapsible(attempts[1]))
                self.assertTrue(core.has_v2_overflow_menu(attempts[1]))
                self.assertFalse(core.has_v2_collapsible(attempts[2]))
                self.assertFalse(core.has_v2_overflow_menu(attempts[2]))
                self.assertEqual(expected_seq_cids, set(_collect_action_cids(attempts[2])))
                self.assertGreater(core._V2_COLLAPSIBLE_DISABLED_UNTIL, time.monotonic())
                self.assertGreater(core._V2_OVERFLOW_DISABLED_UNTIL, time.monotonic())

                # 7) User-installable contexts on /출석체크, /출석달력, /출석랭킹
                for cmd_obj in (
                    dday.DDayCog.attendance_check_cmd,
                    dday.DDayCog.attendance_calendar_cmd,
                    dday.DDayCog.attendance_ranking_cmd,
                ):
                    self.assertTrue(cmd_obj.allowed_installs.user, f"{cmd_obj.name} should allow user install")
                    self.assertTrue(cmd_obj.allowed_contexts.dm_channel, f"{cmd_obj.name} should allow DM context")

            asyncio.run(_run())
        finally:
            core._V2_OVERFLOW_DISABLED_UNTIL = orig_ov
            core._V2_COLLAPSIBLE_DISABLED_UNTIL = orig_co
            cleanup()

    def test_ticket_panel_list_multi_registration_ephemeral_refresh_and_merge(self):
        """Verify ticket_panel_cmd auto-creates distinct panels instead of overwriting default,
        rolls back on send failure, TicketPanelEditModal refreshes ephemeral manager views,
        TicketPanelManagerView restores V2 selection and refreshes, and remote/local merge keeps all panels."""
        import asyncio
        import types
        from unittest.mock import AsyncMock, MagicMock, patch

        import discord

        import core
        import ticket_core
        from cogs import tickets as tickets_cog

        cleanup = TestFishingBanners._setup_temp_env(self)
        try:
            async def _run():
                cog = tickets_cog.TicketGroupCog(MagicMock())
                ch1 = types.SimpleNamespace(id=1111, name="일반문의", send=AsyncMock(return_value=types.SimpleNamespace(id=9001)))
                ch2 = types.SimpleNamespace(id=2222, name="신고제보", send=AsyncMock(return_value=types.SimpleNamespace(id=9002)))
                ch_forbid = types.SimpleNamespace(id=3333, name="권한없음", send=AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403, reason="Forbidden"), "Missing Access")))
                ch_map = {1111: ch1, 2222: ch2, 3333: ch_forbid}
                guild = types.SimpleNamespace(
                    id=777,
                    name="다중티켓서버",
                    icon=None,
                    get_channel=lambda cid: ch_map.get(int(cid)),
                    get_role=lambda _rid: None,
                )
                admin_user = types.SimpleNamespace(
                    id=101,
                    display_name="관리자",
                    name="admin",
                    mention="<@101>",
                    guild_permissions=discord.Permissions(administrator=True),
                )

                def _make_inter(ch):
                    return types.SimpleNamespace(
                        guild=guild,
                        guild_id=777,
                        channel=ch,
                        user=admin_user,
                        message=types.SimpleNamespace(id=5555, flags=types.SimpleNamespace(ephemeral=True)),
                        response=types.SimpleNamespace(is_done=lambda: False, defer=AsyncMock(), send_message=AsyncMock()),
                        edit_original_response=AsyncMock(),
                        followup=types.SimpleNamespace(send=AsyncMock()),
                    )

                # 1) First panel post (initial default with custom title updates default name)
                await cog.ticket_panel_cmd.callback(cog, _make_inter(ch1), 채널=ch1, 제목="일반 문의 센터", 설명="일반 안내", 버튼이름="📩 일반 문의")
                # 2) Second panel post with custom override on SAME channel auto-creates a new panel
                await cog.ticket_panel_cmd.callback(cog, _make_inter(ch1), 채널=ch1, 제목="신고 제보 센터", 설명="신고 안내", 버튼이름="🚨 신고 접수")
                # 3) Third panel post on DIFFERENT channel auto-creates another panel
                await cog.ticket_panel_cmd.callback(cog, _make_inter(ch2), 채널=ch2)

                panels = ticket_core.list_ticket_panels(777)
                self.assertEqual(len(panels), 3)
                names = [p["name"] for p in panels]
                self.assertIn("일반 문의 센터", names)
                self.assertIn("신고 제보 센터", names)
                sent_v1 = ch1.send.call_args_list[0].kwargs["view"]
                sent_v2 = ch1.send.call_args_list[1].kwargs["view"]
                sent_v3 = ch2.send.call_args_list[0].kwargs["view"]
                self.assertNotEqual(sent_v1.btn_open_ticket.custom_id, sent_v2.btn_open_ticket.custom_id)
                self.assertNotEqual(sent_v2.btn_open_ticket.custom_id, sent_v3.btn_open_ticket.custom_id)

                mgr_emb = tickets_cog._build_ticket_manager_embed(777, panels[0]["id"], guild)
                self.assertIn("일반 문의 센터", mgr_emb.description or "")
                self.assertIn("신고 제보 센터", mgr_emb.description or "")
                self.assertIn("3/20개", mgr_emb.title or "")

                # 4) Failed send rolls back auto-created panel so no ghost panel remains
                await cog.ticket_panel_cmd.callback(cog, _make_inter(ch_forbid), 채널=ch_forbid, 제목="실패 티켓")
                self.assertEqual(len(ticket_core.list_ticket_panels(777)), 3)

                # 5) TicketPanelEditModal refreshes ephemeral manager_view via safe_edit_response
                mgr_view = tickets_cog.TicketPanelManagerView(guild_id=777, author_id=101)
                mgr_view.message = types.SimpleNamespace(edit=AsyncMock())
                modal = tickets_cog.TicketPanelEditModal(guild_id=777, is_create=True, manager_view=mgr_view)
                modal.panel_name._value = "제휴 문의"
                modal.panel_title._value = "🤝 제휴 문의 센터"
                modal.panel_desc._value = "제휴 내용"
                modal.button_label._value = "🤝 제휴"
                inter_modal = _make_inter(ch1)
                with patch.object(core, "safe_edit_response", new=AsyncMock(return_value=types.SimpleNamespace(id=5555))) as mocked_mgr_edit:
                    await modal.on_submit(inter_modal)
                    mocked_mgr_edit.assert_awaited_once()
                self.assertEqual(len(ticket_core.list_ticket_panels(777)), 4)

                # 6) TicketPanelManagerView._restore_from_message restores non-default selected_panel_id from V2 msg
                second_id = panels[1]["id"]
                mgr_view.selected_panel_id = second_id
                mgr_view.refresh_options()
                mgr_view.bind_v2_payload(embeds=[tickets_cog._build_ticket_manager_embed(777, second_id, guild)])
                v2_mgr_msg = types.SimpleNamespace(embeds=[], components=mgr_view.to_components(), flags=types.SimpleNamespace(components_v2=True))
                inter_rest = types.SimpleNamespace(user=admin_user, guild=guild, guild_id=777, client=MagicMock(), message=v2_mgr_msg)
                restored_mgr = tickets_cog.TicketPanelManagerView(guild_id=777, author_id=101)
                restored_mgr._restore_from_message(inter_rest)
                self.assertEqual(restored_mgr.selected_panel_id, second_id)

                # btn_refresh_panels updates view options and calls safe_edit_response
                with patch.object(core, "safe_edit_response", new=AsyncMock()) as mocked_ref:
                    await restored_mgr.btn_refresh_panels.callback(inter_rest := _make_inter(ch1))
                    mocked_ref.assert_awaited_once()
                self.assertEqual(len(restored_mgr.panel_select.options), 4)

                # 7) _merge_remote_and_local_data preserves panels from both remote and local sides
                remote_data = {
                    "ticket_configs": {
                        "777": {
                            "updated_at": "2026-12-29 02:00:00",
                            "panels": {
                                "default": {"id": "default", "name": "기본", "updated_at": "2026-12-29 01:00:00"},
                                "p_remote": {"id": "p_remote", "name": "원격전용", "updated_at": "2026-12-29 02:00:00"},
                            },
                        }
                    }
                }
                local_data = {
                    "ticket_configs": {
                        "777": {
                            "updated_at": "2026-12-29 03:00:00",
                            "panels": {
                                "default": {"id": "default", "name": "기본수정", "updated_at": "2026-12-29 03:00:00"},
                                "p_local": {"id": "p_local", "name": "로컬전용", "updated_at": "2026-12-29 03:00:00"},
                            },
                        }
                    }
                }
                merged = core._merge_local_and_remote(local_data, remote_data)
                merged_panels = merged["ticket_configs"]["777"]["panels"]
                self.assertIn("default", merged_panels)
                self.assertIn("p_remote", merged_panels)
                self.assertIn("p_local", merged_panels)
                self.assertEqual(merged_panels["default"]["name"], "기본수정")

            asyncio.run(_run())
        finally:
            cleanup()

    def test_global_ux_cleanup_showcase_crash_compact_views_and_mentions(self):
        """Verify ShowcaseView(sc=..., ach=...) fix, 4-pillar help home, dashboard quick-jump dedup/gating,
        compact inline views without unnecessary overflow menus, and UpdateNoticeEditView btn_edit visibility."""
        import types
        import discord
        import bot as bot_mod
        import core
        import economy_core
        import routine_core
        from cogs import community, dashboard, dday, help as help_cog, logger as log_cog, routine, stats, tickets

        cleanup = TestFishingBanners._setup_temp_env(self)
        orig_ov = core._V2_OVERFLOW_DISABLED_UNTIL
        orig_co = core._V2_COLLAPSIBLE_DISABLED_UNTIL
        try:
            core._V2_OVERFLOW_DISABLED_UNTIL = 0.0
            core._V2_COLLAPSIBLE_DISABLED_UNTIL = 0.0

            def _collect_action_cids(nodes):
                out = set()
                for n in (nodes or []):
                    if not isinstance(n, dict):
                        continue
                    if n.get("type") == 2 and n.get("custom_id"):
                        out.add(str(n["custom_id"]))
                    if isinstance(n.get("components"), list):
                        out.update(_collect_action_cids(n["components"]))
                    if isinstance(n.get("accessory"), dict):
                        out.update(_collect_action_cids([n["accessory"]]))
                return out

            user = types.SimpleNamespace(
                id=991001,
                display_name="일반유저",
                name="normal_u",
                mention="<@991001>",
                guild_permissions=discord.Permissions(),
                display_avatar=types.SimpleNamespace(url="https://cdn.discordapp.com/embed/avatars/0.png"),
            )
            guild = types.SimpleNamespace(id=881001, name="클린UX서버", members=[], text_channels=[], roles=[])
            fake_bot = types.SimpleNamespace(user=types.SimpleNamespace(id=777001), cogs={})

            # 1) ShowcaseView accepts sc/ach kwargs without TypeError, keeps all 5 tabs inline, restores from V2
            sc = routine_core.build_showcase_data(guild.id, user.id, user.display_name)
            ach = economy_core.evaluate_user_achievements(core.load_data(), guild.id, user.id, user.display_name)
            sv = routine.ShowcaseView(user, guild.id, sc=sc, ach=ach)
            sv.tab = "sekai"
            sv.bind_v2_payload(embeds=[sv.build_embed()])
            sv_comps = sv.to_components()
            inline_cids = _collect_action_cids(sv_comps)
            for tab_attr in ("btn_summary", "btn_sekai", "btn_hoyoverse", "btn_life", "btn_badges"):
                btn = getattr(sv, tab_attr)
                self.assertIn(str(btn.custom_id), inline_cids, f"ShowcaseView tab {tab_attr} must stay inline")
            v2_sv_msg = types.SimpleNamespace(embeds=[], components=sv_comps, flags=types.SimpleNamespace(components_v2=True))
            sv_restored = routine.ShowcaseView(user, guild.id)
            sv_restored._restore_from_message(types.SimpleNamespace(message=v2_sv_msg))
            self.assertEqual(sv_restored.tab, "sekai")

            # 2) GuildHealthCheckView & OwnerBlacklistManageView keep all fields expanded
            self.assertEqual(dashboard.GuildHealthCheckView._v2_collapsible_mode, "none")
            self.assertEqual(dashboard.OwnerBlacklistManageView._v2_collapsible_mode, "none")

            # 3) MasterDashboardView Home Quick-Jump dedupes rankings, gates admin opts, preserves tail 4
            dash = dashboard.MasterDashboardView(bot=fake_bot, user=user, guild=guild, data=core.load_data())
            q_sel = next(c for c in dash.children if getattr(c, "custom_id", "") == "norosi:Settings:quick_jump_select")
            opt_vals = {o.value for o in q_sel.options}
            for dup_val in ("att_rank", "sekai_rank", "gi_rank", "hsr_rank", "fish_rank", "ol_rank", "eco_rank"):
                self.assertNotIn(dup_val, opt_vals, f"Duplicate ranking option {dup_val} should be removed")
            self.assertNotIn("admin_feature_toggle", opt_vals)
            self.assertNotIn("admin_dday", opt_vals)
            self.assertIn("ranking_hub", opt_vals)
            self.assertTrue({"invite", "terms", "data_delete", "sponsor"}.issubset(opt_vals))
            self.assertEqual(dashboard.MasterDashboardView._v2_collapsible_mode, "none")

            # 4) HelpCategoryView Home has 4 pillar fields and hides perm_owner_btn for non-owners
            help_home = help_cog.build_help_embed(category="all", page=0)
            self.assertEqual(len(help_home.fields), 4)
            hv = help_cog.HelpCategoryView(bot_instance=fake_bot, author=user)
            self.assertNotIn(hv.perm_owner_btn, hv.children)

            # 5) Compact <=4-button views emit NO Overflow Menu
            sample_emb = discord.Embed(title="테스트", description="설명")
            compact_views = [
                community.StickyDetailConfigView(user.id, guild, None, {}),
                tickets.TicketConfigRoleView(guild_id=guild.id, author_id=user.id),
                stats.ServerStatsDashboardView(guild=guild, data={}),
                routine.WeeklyMissionView(user, guild.id),
                dday.ReminderHubView(user),
                dashboard.HomeShortcutEditView(bot=fake_bot, user=user, guild=guild, data=core.load_data()),
                log_cog.AnnouncementPreviewView(user, guild, None, "제목", "본문"),
            ]
            for cv in compact_views:
                kw = core.build_v2_send_kwargs(embed=sample_emb, view=cv, wait=True)
                self.assertFalse(
                    core.has_v2_overflow_menu(kw["view"].to_components()),
                    f"{cv.__class__.__name__} should keep compact buttons inline without overflow menu",
                )

            # 6) UpdateNoticeEditView keeps btn_edit visible inline outside overflow
            notice_v = bot_mod.UpdateNoticeEditView(
                owner_id=user.id,
                scope_key="test",
                latest_sha="abcdef1",
                entries=[{"key": "abcdef1", "label": "test", "text": "body"}],
                merged_default_text="body",
                default_text="body",
                current_text="body",
            )
            notice_v.bind_v2_payload(content="미리보기")
            notice_inline = _collect_action_cids(notice_v.to_components())
            self.assertIn(str(notice_v.btn_edit.custom_id), notice_inline)
            self.assertIn(str(notice_v.btn_publish.custom_id), notice_inline)
        finally:
            core._V2_OVERFLOW_DISABLED_UNTIL = orig_ov
            core._V2_COLLAPSIBLE_DISABLED_UNTIL = orig_co
            cleanup()

    def test_ticket_close_standalone_slash_only_in_active_ticket_channels(self):
        import types
        from unittest.mock import AsyncMock
        import discord
        import core
        import ticket_core
        from cogs import tickets as tickets_cog

        cmd = tickets_cog.TicketStandaloneCog.ticket_close_standalone_cmd
        self.assertEqual(cmd.name, "티켓닫기")
        self.assertTrue(cmd.guild_only)

        cleanup = TestFishingBanners._setup_temp_env(self)
        try:
            async def _run():
                st_cog = tickets_cog.TicketStandaloneCog(types.SimpleNamespace())
                log_ch = types.SimpleNamespace(id=910, send=AsyncMock())
                guild = types.SimpleNamespace(
                    id=500,
                    name="테스트서버",
                    filesize_limit=10 * 1024 * 1024,
                    get_channel=lambda cid: log_ch if cid == 910 else None,
                    get_member=lambda _uid: None,
                )

                async def _empty_history(**_kw):
                    if False:
                        yield None

                def _make_inter(guild_obj, channel_obj, user_obj):
                    resp = types.SimpleNamespace(
                        is_done=lambda: False,
                        send_message=AsyncMock(),
                        defer=AsyncMock(),
                    )
                    return types.SimpleNamespace(
                        guild=guild_obj,
                        channel=channel_obj,
                        user=user_obj,
                        client=types.SimpleNamespace(),
                        response=resp,
                        followup=types.SimpleNamespace(send=AsyncMock()),
                    )

                opener = types.SimpleNamespace(
                    id=2001,
                    display_name="개설자",
                    name="opener",
                    mention="<@2001>",
                    roles=[],
                    guild_permissions=discord.Permissions.none(),
                )
                outsider = types.SimpleNamespace(
                    id=2002,
                    display_name="외부인",
                    name="outsider",
                    mention="<@2002>",
                    roles=[],
                    guild_permissions=discord.Permissions.none(),
                )

                ch_general = types.SimpleNamespace(id=3001, name="general", history=_empty_history)
                ch_open = types.SimpleNamespace(id=3002, name="ticket-0001", history=_empty_history)
                ch_closed = types.SimpleNamespace(id=3003, name="closed-0002", history=_empty_history)

                ticket_core.register_ticket(
                    500, ch_open.id, opener.id, opener.display_name, "문의 제목", "상세 내용", ticket_no=1
                )
                ticket_core.register_ticket(
                    500, ch_closed.id, opener.id, opener.display_name, "이전 문의", "상세 내용", ticket_no=2
                )
                ticket_core.close_ticket(500, ch_closed.id, opener.id, opener.display_name)

                # 1) DM / no guild -> ephemeral reject without defer
                inter_dm = _make_inter(None, None, opener)
                await cmd.callback(st_cog, inter_dm, 사유="테스트")
                inter_dm.response.defer.assert_not_awaited()
                inter_dm.response.send_message.assert_awaited_once()
                self.assertTrue(inter_dm.response.send_message.call_args.kwargs.get("ephemeral"))

                def _sent_text(call_args) -> str:
                    kw = call_args.kwargs
                    if kw.get("view") is not None:
                        return core.extract_message_text(
                            types.SimpleNamespace(embeds=[], components=kw["view"].to_components())
                        )
                    return str(kw.get("content") or (call_args.args[0] if call_args.args else ""))

                # 2) Non-ticket channel -> ephemeral reject without defer
                inter_gen = _make_inter(guild, ch_general, opener)
                await cmd.callback(st_cog, inter_gen)
                inter_gen.response.defer.assert_not_awaited()
                inter_gen.response.send_message.assert_awaited_once()
                self.assertTrue(inter_gen.response.send_message.call_args.kwargs.get("ephemeral"))
                self.assertIn("활성화된 티켓", _sent_text(inter_gen.response.send_message.call_args))

                # 3) Already-closed ticket channel -> ephemeral reject without defer
                inter_closed = _make_inter(guild, ch_closed, opener)
                await cmd.callback(st_cog, inter_closed)
                inter_closed.response.defer.assert_not_awaited()
                inter_closed.response.send_message.assert_awaited_once()
                self.assertTrue(inter_closed.response.send_message.call_args.kwargs.get("ephemeral"))
                self.assertIn("이미 종료", _sent_text(inter_closed.response.send_message.call_args))

                # 4) Unauthorized member in active ticket channel -> ephemeral reject without defer
                inter_out = _make_inter(guild, ch_open, outsider)
                await cmd.callback(st_cog, inter_out)
                inter_out.response.defer.assert_not_awaited()
                inter_out.response.send_message.assert_awaited_once()
                self.assertTrue(inter_out.response.send_message.call_args.kwargs.get("ephemeral"))

                # 5) Active ticket channel by opener with reason -> defers, closes, sends V2 summary + transcript
                inter_ok = _make_inter(guild, ch_open, opener)
                await cmd.callback(st_cog, inter_ok, 사유="상담 완료")
                inter_ok.response.defer.assert_awaited_once()
                inter_ok.followup.send.assert_awaited_once()
                fw_kw = inter_ok.followup.send.call_args.kwargs
                self.assertIsInstance(fw_kw.get("view"), tickets_cog.TicketCloseSummaryV2View)
                txt_file = fw_kw.get("file")
                self.assertIsNotNone(txt_file)
                transcript_txt = txt_file.fp.read().decode("utf-8")
                self.assertIn("종료 사유  : 상담 완료", transcript_txt)
                summary_txt = core.extract_message_text(
                    types.SimpleNamespace(embeds=[], components=fw_kw["view"].to_components())
                )
                self.assertIn("상담 완료", summary_txt)
                saved_rec = ticket_core.get_ticket(500, ch_open.id)
                self.assertEqual(saved_rec["status"], "closed")
                self.assertEqual(saved_rec["close_reason"], "상담 완료")

                # 6) Second call in the same channel -> blocked ephemerally without defer
                inter_again = _make_inter(guild, ch_open, opener)
                await cmd.callback(st_cog, inter_again)
                inter_again.response.defer.assert_not_awaited()
                inter_again.response.send_message.assert_awaited_once()
                self.assertTrue(inter_again.response.send_message.call_args.kwargs.get("ephemeral"))

            asyncio.run(_run())
        finally:
            cleanup()


if __name__ == "__main__":
    unittest.main()



