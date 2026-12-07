"""Proseka · 원신 · 스타레일 뷰 복원, 액션 락, 비동기 캐시 읽기 회귀 테스트."""
from __future__ import annotations

import asyncio
import types
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord

import core
import genshin_core
import hsr_core
from cogs import gacha as proseka_cog
from cogs import genshin as genshin_cog
from cogs import hsr as hsr_cog


def _make_fake_user(uid: int = 1001, name: str = "TestUser") -> MagicMock:
    u = MagicMock(spec=discord.Member)
    u.id = uid
    u.name = name
    u.display_name = name
    u.bot = False
    u.mention = f"<@{uid}>"
    u.display_avatar = MagicMock(url="https://cdn.discordapp.com/embed/avatars/0.png")
    return u


def _make_fake_interaction(user: MagicMock, guild: MagicMock | None = None, msg: MagicMock | None = None, data: dict | None = None) -> MagicMock:
    inter = MagicMock(spec=discord.Interaction)
    inter.user = user
    inter.guild = guild
    inter.guild_id = guild.id if guild else 2002
    inter.channel = MagicMock()
    inter.channel.id = 3003
    inter.channel_id = 3003
    inter.client = MagicMock()
    inter.message = msg
    inter.data = data if data is not None else {}
    inter.response = MagicMock()
    inter.response.is_done = MagicMock(return_value=False)
    inter.response.defer = AsyncMock()
    inter.response.send_message = AsyncMock()
    inter.response.edit_message = AsyncMock()
    inter.followup = MagicMock()
    inter.followup.send = AsyncMock()
    return inter


class TestGachaDomainViews(unittest.TestCase):
    def setUp(self):
        with core._DATA_LOCK:
            self._prev_cache = core._DATA_CACHE
            core._DATA_CACHE = core.normalize_data({})

    def tearDown(self):
        with core._DATA_LOCK:
            core._DATA_CACHE = self._prev_cache

    def test_genshin_views_restore_and_action_locks(self):
        async def _run():
            alice = _make_fake_user(111, "Alice")
            requester = _make_fake_user(222, "Requester")
            guild = MagicMock(spec=discord.Guild)
            guild.id = 777
            guild.members = [alice, requester]

            with core._DATA_LOCK:
                d = core.get_cached_data()
                u_data = genshin_core.ensure_genshin_user(d, guild.id, requester.id)
                chars, _ = genshin_core.load_genshin_kr_db()
                if chars:
                    c = dict(chars[0])
                    c["item_key"] = f"char:{c['id']}"
                    c["kind"] = "char"
                    c["constellation"] = 0
                    c["level"] = 1
                    c["rarity_label"] = "★5" if int(c.get("rank", 5)) == 5 else "★4"
                    u_data["items"][c["item_key"]] = c
                genshin_core.ensure_genshin_user(d, guild.id, alice.id)

            prof_msg = MagicMock()
            prof_msg.embeds = [MagicMock(title="🪪 Alice님의 원신 여행자 프로필")]
            prof_msg.components = []
            prof_inter = _make_fake_interaction(requester, guild=guild, msg=prof_msg)

            v_prof = core.reconstruct_safe_view(genshin_cog.GenshinProfileView, prof_inter)
            self.assertIsNotNone(v_prof)
            self.assertEqual(v_prof.target_user.id, alice.id)
            self.assertEqual(v_prof.guild_id, guild.id)

            v_fate = core.reconstruct_safe_view(genshin_cog.GenshinFatePathView, _make_fake_interaction(requester, guild=guild, msg=MagicMock(embeds=[], components=[])))
            v_shop = core.reconstruct_safe_view(genshin_cog.GenshinShopView, _make_fake_interaction(requester, guild=guild, msg=MagicMock(embeds=[], components=[])))
            v_party = core.reconstruct_safe_view(genshin_cog.GenshinPartyView, _make_fake_interaction(requester, guild=guild, msg=MagicMock(embeds=[], components=[])))

            for v in (v_fate, v_shop, v_party, v_prof):
                self.assertIsNotNone(v)
                self.assertIsInstance(v.to_components(), list)
                if hasattr(v, "build_embed"):
                    self.assertIsInstance(v.build_embed(), discord.Embed)

            with patch.object(core, "safe_send_response", new=AsyncMock()) as mock_send:
                for view, coro_fn in [
                    (v_fate, lambda i: v_fate._select(i, "NONE")),
                    (v_shop, lambda i: v_shop._on_buy(i)),
                    (v_party, lambda i: v_party._on_auto(i)),
                    (v_prof, lambda i: v_prof.refresh_btn.callback(i)),
                ]:
                    busy_inter = _make_fake_interaction(requester, guild=guild, data={"values": ["glitter_intertwined"]})
                    async with view.get_action_lock():
                        await coro_fn(busy_inter)
                    self.assertTrue(mock_send.await_count >= 1)
                    last_args = mock_send.await_args
                    self.assertIn("잠시 후", str(last_args.args[1]))

        asyncio.run(_run())

    def test_hsr_views_restore_and_action_locks(self):
        async def _run():
            bob = _make_fake_user(333, "Bob")
            requester = _make_fake_user(444, "Trailblazer")
            guild = MagicMock(spec=discord.Guild)
            guild.id = 888
            guild.members = [bob, requester]

            with core._DATA_LOCK:
                d = core.get_cached_data()
                u_data = hsr_core.ensure_hsr_user(d, guild.id, requester.id)
                chars, _ = hsr_core.load_hsr_kr_db()
                if chars:
                    c = dict(chars[0])
                    c["item_key"] = f"char:{c['id']}"
                    c["kind"] = "char"
                    c["eidolon"] = 0
                    c["level"] = 1
                    c["rarity_label"] = "★5" if int(c.get("rank", 5)) == 5 else "★4"
                    u_data["items"][c["item_key"]] = c
                hsr_core.ensure_hsr_user(d, guild.id, bob.id)

            shop_tab_btn = types.SimpleNamespace(
                custom_id="norosi:HSRShopView:tab_herta",
                style=discord.ButtonStyle.primary,
            )
            shop_msg = MagicMock()
            shop_msg.embeds = []
            shop_msg.components = [types.SimpleNamespace(children=[shop_tab_btn])]
            v_shop = core.reconstruct_safe_view(
                hsr_cog.HSRShopView,
                _make_fake_interaction(requester, guild=guild, msg=shop_msg),
            )
            self.assertEqual(v_shop.shop_tab, "herta")

            prof_msg = MagicMock()
            prof_msg.embeds = [MagicMock(title="🪪 Bob님의 스타레일 개척자 프로필")]
            prof_msg.components = []
            v_prof = core.reconstruct_safe_view(
                hsr_cog.HSRProfileView,
                _make_fake_interaction(requester, guild=guild, msg=prof_msg),
            )
            self.assertEqual(v_prof.target_user.id, bob.id)

            v_300 = core.reconstruct_safe_view(hsr_cog.HSRStandard300View, _make_fake_interaction(requester, guild=guild, msg=MagicMock(embeds=[], components=[])))
            v_party = core.reconstruct_safe_view(hsr_cog.HSRPartyView, _make_fake_interaction(requester, guild=guild, msg=MagicMock(embeds=[], components=[])))

            for v in (v_300, v_shop, v_party, v_prof):
                self.assertIsNotNone(v)
                self.assertIsInstance(v.to_components(), list)
                if hasattr(v, "build_embed"):
                    self.assertIsInstance(v.build_embed(), discord.Embed)

            with patch.object(core, "safe_send_response", new=AsyncMock()) as mock_send:
                for view, coro_fn in [
                    (v_300, lambda i: v_300._on_pick(i)),
                    (v_shop, lambda i: v_shop._on_buy(i)),
                    (v_party, lambda i: v_party._on_auto(i)),
                    (v_prof, lambda i: v_prof.refresh_btn.callback(i)),
                ]:
                    busy_inter = _make_fake_interaction(requester, guild=guild, data={"values": ["herta_superimposer"]})
                    async with view.get_action_lock():
                        await coro_fn(busy_inter)
                    self.assertTrue(mock_send.await_count >= 1)
                    last_args = mock_send.await_args
                    self.assertIn("잠시 후", str(last_args.args[1]))

        asyncio.run(_run())

    def test_proseka_views_use_cache_without_load_data(self):
        user = _make_fake_user(555, "MikuFan")
        with core._DATA_LOCK:
            d = core.get_cached_data()
            prof = core.ensure_user_profile(d, user.id, user.display_name)
            prof["crystals"] = 6000
            cards = core.PROSEKA_KR_CARDS[:2]
            g_cards = core.ensure_dict_path(d, "gacha_users", core.GLOBAL_GACHA_BUCKET, str(user.id), "cards")
            for c in cards:
                entry = dict(c)
                entry["count"] = 2
                entry["level"] = 50
                g_cards[str(c["id"])] = entry

        with patch.object(core, "load_data", side_effect=AssertionError("UI view called blocking core.load_data()")):
            async def _run():
                for view_cls in (
                    proseka_cog.GachaCeilingExchangeView,
                    proseka_cog.SelectListGachaView,
                    proseka_cog.CharacterRankView,
                    proseka_cog.MasterRankView,
                ):
                    v = view_cls(user=user, guild_id=1) if "guild_id" in view_cls.__init__.__code__.co_varnames else view_cls(user=user)
                    if hasattr(v, "build_embed_and_file"):
                        emb, _file = await v.build_embed_and_file()
                    else:
                        emb = v.build_embed()
                    self.assertIsInstance(emb, discord.Embed)

            asyncio.run(_run())

    def test_proseka_fallback_db_lookup_and_restore_disambiguation(self):
        user = _make_fake_user(666, "FallbackTester")
        orig_cards = core.PROSEKA_KR_CARDS
        try:
            fallback_cards = core.build_fallback_proseka_cards()
            core.PROSEKA_KR_CARDS = fallback_cards
            core._rebuild_proseka_card_index()

            char1_cards = [dict(c) for c in fallback_cards if c.get("char_id") == 1]
            self.assertEqual(len(char1_cards), 7)
            expected_ids = [c["id"] for c in char1_cards]
            self.assertEqual(expected_ids, [1, 2, 3, 4, 5, 6, 7])

            # All 7 fallback cards of char 1 share (char_name, prefix); embed parser must disambiguate every rarity & limit_label
            pickup_cfg = dict(core.DEFAULT_CONFIG["gacha_pickup"])
            embed, _ = proseka_cog.build_gacha_pull_embed(char1_cards, pickup_cfg, 7, user=user, banner_type="normal")
            parsed = proseka_cog._parse_drawn_cards_from_gacha_embed(embed, pickup_cfg=pickup_cfg, banner_type="normal")
            self.assertEqual([c["id"] for c in parsed], expected_ids)

            # GachaCeilingExchangeView embed fallback (no card_select default) must distinguish 페스한정 / 생일한정
            for target_card in (char1_cards[2], char1_cards[3]):
                ceil_v = proseka_cog.GachaCeilingExchangeView(user=user, guild_id=1)
                ceil_v.unit_filter = "ALL"
                ceil_v._reload_state()
                ceil_v.selected_card_id = str(target_card["id"])
                ceil_emb = ceil_v.build_embed()
                filter_comp = types.SimpleNamespace(
                    custom_id="norosi:GachaCeilingExchangeView:filter_select",
                    options=[types.SimpleNamespace(value="ALL", default=True)],
                )
                ceil_msg = types.SimpleNamespace(
                    embeds=[ceil_emb],
                    components=[types.SimpleNamespace(children=[filter_comp])],
                )
                ceil_r = proseka_cog.GachaCeilingExchangeView(user=user, guild_id=1)
                ceil_r._restore_from_message(_make_fake_interaction(user, msg=ceil_msg))
                self.assertEqual(ceil_r.selected_card_id, str(target_card["id"]))

            # SelectListGachaView embed restore must distinguish 통상 / 한정 / 페스한정 ★4 cards of the same character
            sel_v = proseka_cog.SelectListGachaView(user=user, guild_id=1)
            sel_v.selected_ids = [str(char1_cards[0]["id"]), str(char1_cards[1]["id"]), str(char1_cards[2]["id"])]
            sel_emb = sel_v.build_embed()
            sel_msg = types.SimpleNamespace(embeds=[sel_emb], components=[])
            sel_r = proseka_cog.SelectListGachaView(user=user, guild_id=1)
            sel_r._restore_from_message(_make_fake_interaction(user, msg=sel_msg))
            self.assertEqual(sel_r.selected_ids, sel_v.selected_ids)
        finally:
            core.PROSEKA_KR_CARDS = orig_cards
            core._rebuild_proseka_card_index()


if __name__ == "__main__":
    unittest.main()
