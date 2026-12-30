import asyncio
import copy
import os
import shutil
import subprocess
import types
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from multidict import CIMultiDict

import bot as bot_mod
import core
import routine_core
import ticket_core
from cogs import tickets as tickets_cog


def _make_member(user_id: int, *, role_ids=(), admin: bool = False, name: str = "User") -> MagicMock:
    m = MagicMock(spec=discord.Member)
    m.id = user_id
    m.name = name
    m.display_name = name
    m.roles = [types.SimpleNamespace(id=rid) for rid in role_ids]
    m.guild_permissions = discord.Permissions(administrator=admin)
    return m


def _make_guild(guild_id: int = 1001, name: str = "테스트서버") -> MagicMock:
    g = MagicMock(spec=discord.Guild)
    g.id = guild_id
    g.name = name
    return g


class TestTicketDashboardRoutineSecurity(unittest.TestCase):
    def test_ticket_list_cmd_isolates_tickets_by_panel_staff_role(self):
        store: dict = {}

        def _load():
            return copy.deepcopy(store)

        def _save(d):
            store.clear()
            store.update(copy.deepcopy(d))

        async def _run():
            with (
                patch.object(core, "load_data", side_effect=_load),
                patch.object(core, "save_data", side_effect=_save),
                patch.object(core, "get_cached_data_ro", side_effect=lambda: store),
                patch.object(core, "BOT_OWNER_ID", 0),
                patch.object(core, "safe_defer", new=AsyncMock()),
                patch.object(core, "send_v2", new=AsyncMock()) as mock_send_v2,
            ):
                ticket_core.update_ticket_config(1001, "default", staff_role_id=111)
                ok, _, p_secret = ticket_core.create_ticket_panel(
                    1001,
                    name="비공개 신고",
                    staff_role_id=222,
                )
                self.assertTrue(ok and p_secret is not None)

                ticket_core.register_ticket(
                    1001,
                    5001,
                    9001,
                    "유저A",
                    "기본문의제목",
                    "내용",
                    ticket_no=1,
                    panel_id="default",
                    panel_name="기본 1:1 문의",
                )
                ticket_core.register_ticket(
                    1001,
                    5002,
                    9002,
                    "유저B",
                    "비밀신고제목",
                    "비밀내용",
                    ticket_no=2,
                    panel_id=p_secret["id"],
                    panel_name="비공개 신고",
                )

                cog = tickets_cog.TicketGroupCog(types.SimpleNamespace())
                guild = _make_guild(1001)

                staff_111 = _make_member(3001, role_ids=(111,), admin=False, name="기본담당")
                inter_staff = MagicMock(spec=discord.Interaction)
                inter_staff.guild = guild
                inter_staff.user = staff_111
                inter_staff.followup = MagicMock()
                await cog.ticket_list_cmd.callback(cog, inter_staff, None)
                staff_embed = mock_send_v2.await_args.kwargs["embed"]
                self.assertIn("기본문의제목", staff_embed.description)
                self.assertNotIn("비밀신고제목", staff_embed.description)
                self.assertNotIn("5002", staff_embed.description)

                admin_u = _make_member(3002, role_ids=(), admin=True, name="관리자")
                inter_admin = MagicMock(spec=discord.Interaction)
                inter_admin.guild = guild
                inter_admin.user = admin_u
                inter_admin.followup = MagicMock()
                await cog.ticket_list_cmd.callback(cog, inter_admin, None)
                admin_embed = mock_send_v2.await_args.kwargs["embed"]
                self.assertIn("기본문의제목", admin_embed.description)
                self.assertIn("비밀신고제목", admin_embed.description)

        asyncio.run(_run())

    def test_deleted_non_default_panel_does_not_inherit_default_staff_or_overwrite_default(self):
        store: dict = {}

        def _load():
            return copy.deepcopy(store)

        def _save(d):
            store.clear()
            store.update(copy.deepcopy(d))

        with (
            patch.object(core, "load_data", side_effect=_load),
            patch.object(core, "save_data", side_effect=_save),
            patch.object(core, "get_cached_data_ro", side_effect=lambda: store),
            patch.object(core, "BOT_OWNER_ID", 0),
        ):
            ticket_core.update_ticket_config(
                1001,
                "default",
                staff_role_id=111,
                button_label="기본 버튼",
            )
            ok, _, p_priv = ticket_core.create_ticket_panel(
                1001,
                name="관리자 전용",
                staff_role_id=None,
            )
            self.assertTrue(ok and p_priv is not None)
            rec_priv = ticket_core.register_ticket(
                1001,
                6001,
                9003,
                "제보자",
                "비공개 이슈",
                "상세",
                ticket_no=3,
                panel_id=p_priv["id"],
                panel_name="관리자 전용",
            )
            del_ok, _, _ = ticket_core.delete_ticket_panel(1001, p_priv["id"])
            self.assertTrue(del_ok)

            default_staff = _make_member(4001, role_ids=(111,), admin=False)
            admin_user = _make_member(4002, role_ids=(), admin=True)
            claimer_user = _make_member(4003, role_ids=(), admin=False)

            self.assertFalse(tickets_cog._is_ticket_staff(default_staff, 1001, None, rec_priv))
            self.assertTrue(tickets_cog._is_ticket_staff(admin_user, 1001, None, rec_priv))
            self.assertTrue(
                tickets_cog._is_ticket_staff(
                    claimer_user,
                    1001,
                    None,
                    {**rec_priv, "claimed_by": claimer_user.id},
                )
            )

            upd = ticket_core.update_ticket_panel(1001, p_priv["id"], button_label="덮어쓰기")
            self.assertIsNone(upd)
            self.assertEqual(ticket_core.get_ticket_panel(1001, "default")["button_label"], "기본 버튼")

    def test_ticket_modals_recheck_admin_and_delete_confirm_rechecks_staff(self):
        async def _run():
            guild = _make_guild(1001)
            non_admin = _make_member(5001, role_ids=(), admin=False)
            inter = MagicMock(spec=discord.Interaction)
            inter.guild = guild
            inter.user = non_admin
            inter.client = types.SimpleNamespace()
            inter.channel = types.SimpleNamespace(id=7001)

            with (
                patch.object(core, "BOT_OWNER_ID", 0),
                patch.object(core, "safe_send_response", new=AsyncMock()) as mock_resp,
                patch.object(ticket_core, "update_ticket_config") as mock_upd,
                patch.object(ticket_core, "update_ticket_panel") as mock_upd_panel,
                patch.object(ticket_core, "create_ticket_panel") as mock_create,
                patch.object(ticket_core, "get_ticket", return_value={"ticket_no": 1, "panel_id": "default", "opener_id": 9999}),
                patch.object(ticket_core, "get_ticket_config", return_value={"id": "default", "staff_role_id": 999}),
            ):
                btn_modal = tickets_cog.TicketButtonLabelModal(guild_id=1001, panel_id="default")
                await btn_modal.on_submit(inter)
                self.assertEqual(mock_upd.call_count, 0)
                self.assertTrue(mock_resp.await_count >= 1)

                edit_modal = tickets_cog.TicketPanelEditModal(guild_id=1001, panel_id="default", is_create=True)
                await edit_modal.on_submit(inter)
                self.assertEqual(mock_create.call_count, 0)
                self.assertEqual(mock_upd_panel.call_count, 0)

                # Former staff member who still matches requester_id (or requester_id=0) must be blocked
                confirm_same = tickets_cog.TicketDeleteConfirmView(guild_id=1001, channel_id=7001, requester_id=non_admin.id, ticket_no=1)
                self.assertFalse(await confirm_same.interaction_check(inter))
                confirm_zero = tickets_cog.TicketDeleteConfirmView(guild_id=1001, channel_id=7001, requester_id=0, ticket_no=1)
                self.assertFalse(await confirm_zero.interaction_check(inter))

        asyncio.run(_run())

    def test_loopback_proxy_bypass_and_github_url_hardening(self):
        is_lb = bot_mod.NorosiBot._is_loopback_request
        self.assertFalse(is_lb(types.SimpleNamespace(headers={"X-Forwarded-For": "127.0.0.1, 203.0.113.5"}, remote="127.0.0.1")))
        self.assertFalse(is_lb(types.SimpleNamespace(headers={"x-forwarded-for": "127.0.0.1, 198.51.100.7"}, remote="127.0.0.1")))
        self.assertFalse(is_lb(types.SimpleNamespace(headers={"True-Client-IP": "203.0.113.5"}, remote="127.0.0.1")))
        self.assertFalse(is_lb(types.SimpleNamespace(headers={"Forwarded": "for=127.0.0.1"}, remote="127.0.0.1")))
        dup_hdrs = CIMultiDict([("X-Forwarded-For", "127.0.0.1"), ("X-Forwarded-For", "203.0.113.5")])
        self.assertFalse(is_lb(types.SimpleNamespace(headers=dup_hdrs, remote="127.0.0.1")))

        self.assertTrue(is_lb(types.SimpleNamespace(headers={}, remote="127.0.0.1")))
        self.assertTrue(is_lb(types.SimpleNamespace(headers={"X-Forwarded-For": "127.0.0.1, ::1"}, remote="127.0.0.1")))

        fake_bot = bot_mod.NorosiBot.__new__(bot_mod.NorosiBot)
        fake_bot._check_web_rate_limit = lambda *a, **kw: True

        async def _run_api():
            with patch.dict(os.environ, {"OWNER_DASHBOARD_TOKEN": "", "OWNER_DASHBOARD_ALLOW_OPEN": ""}):
                req = types.SimpleNamespace(headers={"X-Forwarded-For": "127.0.0.1, 203.0.113.5"}, remote="127.0.0.1")
                resp = await fake_bot.handle_owner_dashboard_api(req)
                self.assertEqual(resp.status, 403)

        asyncio.run(_run_api())

        san = bot_mod.NorosiBot._sanitize_github_url
        self.assertEqual(san("https://user:pass@github.com/a/b"), "https://github.com")
        self.assertEqual(san("https://github.com:8443/a/b"), "https://github.com")
        self.assertEqual(san("https://github.com/alyagsosiji/norosi"), "https://github.com/alyagsosiji/norosi")
        self.assertEqual(san("https://github.com:443/alyagsosiji/norosi"), "https://github.com:443/alyagsosiji/norosi")

        node_bin = shutil.which("node")
        self.assertIsNotNone(node_bin)
        js_code = r"""
const assert = require("assert");
const mod = require("./preview_server.cjs");
assert.strictEqual(mod.isLoopbackRequest({ headers: { "x-forwarded-for": "127.0.0.1, 203.0.113.5" }, socket: { remoteAddress: "127.0.0.1" } }), false);
assert.strictEqual(mod.isLoopbackRequest({ headers: { "x-forwarded-for": ["127.0.0.1", "203.0.113.5"] }, socket: { remoteAddress: "127.0.0.1" } }), false);
assert.strictEqual(mod.isLoopbackRequest({ headers: { "true-client-ip": "203.0.113.5" }, socket: { remoteAddress: "127.0.0.1" } }), false);
assert.strictEqual(mod.isLoopbackRequest({ headers: { "forwarded": "for=127.0.0.1" }, socket: { remoteAddress: "127.0.0.1" } }), false);
assert.strictEqual(mod.isLoopbackRequest({ headers: {}, socket: { remoteAddress: "127.0.0.1" } }), true);
console.log("OK");
"""
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        proc = subprocess.run(
            [node_bin, "-e", js_code],
            cwd=repo_root,
            capture_output=True,
            text=True,
            env={"PATH": os.environ.get("PATH", "")},
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=f"node stderr={proc.stderr}")

    def test_water_partner_farm_requires_mutual_link_and_daily_receive_cap(self):
        store: dict = {
            "user_profiles": {
                "100": {"name": "A", "crystals": 0, "partner_id": "200"},
                "200": {"name": "B", "crystals": 0, "partner_id": None},
                "300": {"name": "C", "crystals": 0, "partner_id": None},
            }
        }

        def _load():
            return copy.deepcopy(store)

        def _save(d):
            store.clear()
            store.update(copy.deepcopy(d))

        with (
            patch.object(core, "load_data", side_effect=_load),
            patch.object(core, "save_data", side_effect=_save),
        ):
            # Case 1: One-sided link blocked with zero rewards
            ok_one_sided, msg_one_sided = routine_core.water_partner_farm(1, 100, "A")
            self.assertFalse(ok_one_sided)
            self.assertIn("상호 파트너", msg_one_sided)
            self.assertEqual(store["user_profiles"]["100"]["crystals"], 0)
            self.assertEqual(store["user_profiles"]["200"]["crystals"], 0)

            # Case 2: Mutual link A <-> B grants rewards to both
            store["user_profiles"]["200"]["partner_id"] = "100"
            ok_ab, msg_ab = routine_core.water_partner_farm(1, 100, "A")
            self.assertTrue(ok_ab)
            self.assertEqual(store["user_profiles"]["100"]["crystals"], routine_core.PARTNER_WATER_BONUS_CRYSTALS)
            self.assertEqual(store["user_profiles"]["200"]["crystals"], routine_core.PARTNER_WATER_BONUS_CRYSTALS)
            self.assertIn("모두 우정 보너스", msg_ab)

            # Case 3: B re-pairs mutually with C same day; C gets bonus, B does NOT get duplicate bonus
            store["user_profiles"]["100"]["partner_id"] = None
            store["user_profiles"]["200"]["partner_id"] = "300"
            store["user_profiles"]["300"]["partner_id"] = "200"
            ok_cb, msg_cb = routine_core.water_partner_farm(1, 300, "C")
            self.assertTrue(ok_cb)
            self.assertEqual(store["user_profiles"]["300"]["crystals"], routine_core.PARTNER_WATER_BONUS_CRYSTALS)
            self.assertEqual(store["user_profiles"]["200"]["crystals"], routine_core.PARTNER_WATER_BONUS_CRYSTALS)
            self.assertIn("한도에 도달", msg_cb)


if __name__ == "__main__":
    unittest.main()
