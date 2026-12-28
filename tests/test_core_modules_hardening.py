import asyncio
import json
import os
import stat
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import chat_archive_core  # noqa: E402
import core  # noqa: E402
import economy_core  # noqa: E402
import ticket_core  # noqa: E402


class TestCoreModulesHardening(unittest.TestCase):
    def _with_temp_core_db(self):
        class _Ctx:
            def __enter__(ctx_self):
                core.flush_and_wait_persist(timeout=3.0)
                ctx_self._tmp = tempfile.TemporaryDirectory(prefix="norosi_hardening_")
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

    def test_daily_mission_pass_recognizes_routine_state_completion(self):
        today = core.get_today_str()
        data = core.normalize_data(
            {
                "user_profiles": {
                    "777": {
                        "crystals": 100,
                        "routine_state": {"last_daily_bonus_date": today},
                    }
                }
            }
        )
        stats = economy_core.collect_user_unified_stats(data, 10, 777, "루틴유저")
        missions = {m["key"]: m for m in stats["daily_mission_pass"]["missions"]}
        self.assertTrue(missions["todo"]["done"])

    def test_lottery_draw_does_not_leak_announce_channels_into_cache_or_history(self):
        with self._with_temp_core_db():
            economy_core.set_lottery_announce_channel(1001, 9001)
            ok, _, _ = economy_core.buy_lottery_tickets(555, "추첨유저", 1, [1, 2, 3, 4])
            self.assertTrue(ok)

            result = economy_core.execute_lottery_draw(triggered_by="test", winning_override=[17, 18, 19, 20])
            self.assertIn("announce_channels", result)
            self.assertEqual(result["announce_channels"], {"1001": 9001})

            lot = core._DATA_CACHE["lottery_state"]
            last_draw = lot["last_draw"]
            hist_top = lot["history"][0]
            self.assertNotIn("announce_channels", last_draw)
            self.assertNotIn("announce_channels", hist_top)
            self.assertIsNot(result, last_draw)
            self.assertIsNot(result, hist_top)
            self.assertIsNot(last_draw, hist_top)

    def test_profile_card_avatar_download_ssrf_and_size_cap(self):
        with self._with_temp_core_db():
            fake_avatar = types.SimpleNamespace(
                url="http://127.0.0.1/private.png",
                read=AsyncMock(side_effect=RuntimeError("asset read failed")),
            )
            fake_user = types.SimpleNamespace(id=321, display_name="아바타유저", display_avatar=fake_avatar)

            # Unsafe URL must never instantiate ClientSession
            with (
                patch.object(core, "is_safe_external_url", return_value=False) as mock_safe,
                patch.object(economy_core.aiohttp, "ClientSession") as mock_session_cls,
            ):
                _stats, png_buf = asyncio.run(economy_core.build_unified_profile_card_bytes(fake_user, 10))
            mock_safe.assert_called_once_with("http://127.0.0.1/private.png")
            mock_session_cls.assert_not_called()
            self.assertIsNotNone(png_buf)

            # Safe URL must disable redirects and reject >5 MiB without calling content.read()
            fake_content = MagicMock()
            fake_content.read = AsyncMock(return_value=b"")

            class _OversizedResp:
                status = 200
                content_length = 6 * 1024 * 1024
                content = fake_content

                async def __aenter__(self):
                    return self

                async def __aexit__(self, exc_type, exc, tb):
                    return False

            seen_kwargs = {}

            class _FakeSession:
                async def __aenter__(self):
                    return self

                async def __aexit__(self, exc_type, exc, tb):
                    return False

                def get(self, url, **kwargs):
                    seen_kwargs["url"] = url
                    seen_kwargs.update(kwargs)
                    return _OversizedResp()

            safe_avatar = types.SimpleNamespace(
                url="https://cdn.discordapp.com/avatars/321/abc.png",
                read=AsyncMock(side_effect=RuntimeError("asset read failed")),
            )
            safe_user = types.SimpleNamespace(id=321, display_name="아바타유저", display_avatar=safe_avatar)
            with (
                patch.object(core, "is_safe_external_url", return_value=True),
                patch.object(economy_core.aiohttp, "ClientSession", return_value=_FakeSession()),
            ):
                _stats2, png_buf2 = asyncio.run(economy_core.build_unified_profile_card_bytes(safe_user, 10))
            self.assertEqual(seen_kwargs.get("url"), "https://cdn.discordapp.com/avatars/321/abc.png")
            self.assertIs(seen_kwargs.get("allow_redirects"), False)
            fake_content.read.assert_not_awaited()
            self.assertIsNotNone(png_buf2)

    def test_ticket_transcript_redaction_max_bytes_and_claim_deepcopy(self):
        prev_wh = os.environ.get("GITHUB_WEBHOOK_SECRET")
        try:
            os.environ["GITHUB_WEBHOOK_SECRET"] = "ticket_secret_value_999"
            ticket_rec = {
                "ticket_no": 12,
                "guild_id": 100,
                "subject": "보안 테스트",
                "opener_name": "테스터",
                "opener_id": 42,
                "details": "https://user:superpass@example.com/private?token=abc",
            }
            messages = [
                {
                    "created_at": "2026-12-28 12:00:00",
                    "author": "테스터",
                    "content": "시크릿 누출 ticket_secret_value_999 확인",
                    "attachments": [],
                    "embeds_count": 0,
                }
            ]
            _fn, buf = ticket_core.format_ticket_transcript(ticket_rec, "테스트서버", messages)
            txt = buf.getvalue().decode("utf-8")
            self.assertNotIn("ticket_secret_value_999", txt)
            self.assertNotIn("superpass", txt)

            _fn2, capped_buf = ticket_core.format_ticket_transcript(ticket_rec, "테스트서버", messages, max_bytes=40)
            capped_bytes = capped_buf.getvalue()
            self.assertLessEqual(len(capped_bytes), 40)
            capped_bytes.decode("utf-8")

            with self._with_temp_core_db():
                cfg = ticket_core.update_ticket_config(100, max_per_user="invalid")
                self.assertEqual(cfg["max_per_user"], 2)

                ticket_core.register_ticket(100, 200, 42, "테스터", "닫힌 티켓", "내용", ticket_no=1)
                closed_ok, _, _ = ticket_core.close_ticket(100, 200, 99, "관리자")
                self.assertTrue(closed_ok)

                ok, _, returned_rec = ticket_core.claim_ticket(100, 200, 99, "관리자")
                self.assertFalse(ok)
                self.assertIsInstance(returned_rec, dict)
                returned_rec["subject"] = "MUTATED_BY_CALLER"
                cached_rec = core._DATA_CACHE["tickets"]["100"]["200"]
                self.assertEqual(cached_rec["subject"], "닫힌 티켓")
        finally:
            if prev_wh is None:
                os.environ.pop("GITHUB_WEBHOOK_SECRET", None)
            else:
                os.environ["GITHUB_WEBHOOK_SECRET"] = prev_wh

    def test_chat_archive_wal_permissions_atomic_purge_json_redaction_and_truncation(self):
        with tempfile.TemporaryDirectory(prefix="norosi_arch_") as tmpdir:
            db_path = os.path.join(tmpdir, "chat_archive.sqlite3")
            now_ts = int(time.time())
            chat_archive_core.record_message(
                guild_id=10,
                channel_id=20,
                channel_name="general",
                message_id=1001,
                author_id=77,
                author_name="alice",
                author_display_name="Alice",
                content="hello archive",
                attachments=["https://user:attpass123@example.com/file.png"],
                created_at=now_ts - 86400 * 10,
                db_path=db_path,
            )
            chat_archive_core.record_message(
                guild_id=10,
                channel_id=20,
                channel_name="general",
                message_id=1002,
                author_id=77,
                author_name="alice",
                author_display_name="Alice",
                content="recent message",
                created_at=now_ts,
                db_path=db_path,
            )

            for p in (db_path, f"{db_path}-wal", f"{db_path}-shm"):
                if os.path.exists(p):
                    self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)

            pruned = chat_archive_core.prune_guild_archive(10, retention_days=5, max_messages=500, db_path=db_path)
            self.assertEqual(pruned, 1)

            msgs = chat_archive_core.query_archived_messages(10, 20, db_path=db_path)
            self.assertEqual(len(msgs), 1)
            self.assertEqual(msgs[0]["message_id"], 1002)

            purged = chat_archive_core.purge_guild_archive(10, db_path=db_path)
            self.assertEqual(purged, 1)
            stats = chat_archive_core.get_guild_archive_stats(10, db_path=db_path)
            self.assertEqual(stats["total_messages"], 0)
            self.assertEqual(stats["total_channels"], 0)

            # JSON attachment secret redaction
            raw_json = chat_archive_core.format_transcript_json(
                "G",
                "general",
                20,
                [
                    {
                        "message_id": 1,
                        "author_id": 77,
                        "author_name": "alice",
                        "author_display_name": "Alice",
                        "content": "ok",
                        "attachments": ["https://user:attpass123@example.com/secret.png"],
                        "created_at": now_ts,
                    }
                ],
            )
            self.assertNotIn("attpass123", raw_json.decode("utf-8"))

            # JSON list empty fallback resets message_count to 0
            oversized_payload = {
                "message_count": 1,
                "messages": [{"content": "A" * 5000}],
            }
            trimmed_json = chat_archive_core._truncate_json_list_payload(oversized_payload, "messages", max_bytes=4096)
            parsed = json.loads(trimmed_json.decode("utf-8"))
            self.assertEqual(parsed["messages"], [])
            self.assertEqual(parsed["message_count"], 0)
            self.assertTrue(parsed["truncated"])

            # _truncate_utf8 strictly caps limit_bytes even when smaller than suffix length
            short_cut = chat_archive_core._truncate_utf8(b"x" * 200, limit_bytes=20)
            self.assertLessEqual(len(short_cut), 20)
            short_cut.decode("utf-8")


if __name__ == "__main__":
    unittest.main()
