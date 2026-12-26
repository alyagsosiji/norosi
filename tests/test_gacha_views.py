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

    def test_proseka_gacha_v2_illust_toggle_restore_and_limits(self):
        def _count_td_chars(node) -> int:
            if isinstance(node, list):
                return sum(_count_td_chars(it) for it in node)
            if isinstance(node, dict):
                t = node.get("type")
                total = len(node.get("content", "")) if t == 10 and isinstance(node.get("content"), str) else 0
                if t == 24:
                    for it in node.get("items") or []:
                        if isinstance(it, dict):
                            total += _count_td_chars(it.get("components") or [])
                    return total
                if isinstance(node.get("accessory"), dict):
                    total += _count_td_chars(node["accessory"])
                if isinstance(node.get("components"), list):
                    total += _count_td_chars(node["components"])
                return total
            return 0

        async def _run():
            user = _make_fake_user(777, "V2Tester")
            guild = MagicMock(spec=discord.Guild)
            guild.id = 9001
            guild.name = "V2Guild"
            guild.members = [user]

            r4_cards = [c for c in core.PROSEKA_KR_CARDS if c.get("rarity_type") == "rarity_4"]
            r2_cards = [c for c in core.PROSEKA_KR_CARDS if c.get("rarity_type") == "rarity_2"]
            rb_cards = [c for c in core.PROSEKA_KR_CARDS if c.get("rarity_type") == "rarity_birthday"]
            self.assertTrue(r4_cards and r2_cards)
            c4 = dict(r4_cards[0])

            fake_png = b"\x89PNG\r\n\x1a\n" + b"0" * 64
            with (
                patch.object(core, "fetch_proseka_card_image_bytes", side_effect=lambda c, m="normal": (fake_png, f"card_{c.get('id')}_{m}.png")),
                patch.object(core, "build_dual_proseka_card_image_bytes", side_effect=lambda c: (fake_png, f"dual_{c.get('id')}.png")),
                patch.object(core, "build_10pull_grid_image_bytes", return_value=(fake_png, "grid_10.png")),
            ):
                # 1) SimpleCardIllustToggleView: in-session and reconstructed V2 toggling (normal -> after_training -> dual)
                s_emb = discord.Embed(
                    title=f"🌟 ★4 🌸 [특훈 전] [{c4['prefix']}] {c4['char_name']}",
                    description=f"도감 ID `{c4['id']}`",
                )
                s_emb.set_image(url=core.get_proseka_card_image_url(c4, "normal"))
                sv = proseka_cog.SimpleCardIllustToggleView(c4, initial_mode="normal", target_user=user)
                sv.bind_v2_payload(embeds=[s_emb])
                v2_sv_msg = types.SimpleNamespace(
                    id=10101,
                    embeds=[],
                    content="",
                    attachments=[],
                    flags=discord.MessageFlags(components_v2=True),
                    components=sv.to_components(),
                    interaction_metadata=types.SimpleNamespace(user=user),
                )

                # Verify media URL recovery on V2 compat embed
                compat_sv = core.reconstruct_compat_embed_from_v2(v2_sv_msg)
                self.assertIsNotNone(compat_sv)
                self.assertEqual(compat_sv.image.url, core.get_proseka_card_image_url(c4, "normal"))

                # In-session click -> after_training
                sv_edits = []
                sv_inter = _make_fake_interaction(user, guild=guild, msg=v2_sv_msg)
                sv_inter.response.is_done = MagicMock(return_value=True)
                sv_inter.edit_original_response = AsyncMock(side_effect=lambda **kw: sv_edits.append(kw))
                await sv._switch_mode(sv_inter, "after_training")
                self.assertTrue(sv_edits)
                edited_emb = sv_edits[-1]["view"]._v2_payload["embeds"][0]
                self.assertIn("✨ [특훈 후]", edited_emb.title)
                self.assertIn("card_toggle_after_training_", edited_emb.image.url)

                # Reconstructed after restart (no card, no _v2_payload) -> dual
                sv_re = core.reconstruct_safe_view(proseka_cog.SimpleCardIllustToggleView, _make_fake_interaction(user, guild=guild, msg=v2_sv_msg))
                self.assertIsNotNone(sv_re)
                self.assertEqual(sv_re.card.get("id"), c4["id"])
                sv_re_edits = []
                sv_re_inter = _make_fake_interaction(user, guild=guild, msg=v2_sv_msg)
                sv_re_inter.response.is_done = MagicMock(return_value=True)
                sv_re_inter.edit_original_response = AsyncMock(side_effect=lambda **kw: sv_re_edits.append(kw))
                await sv_re._switch_mode(sv_re_inter, "dual")
                self.assertTrue(sv_re_edits)
                re_view = sv_re_edits[-1]["view"]
                re_emb = re_view._v2_payload["embeds"][0]
                self.assertIn("🖼️ [특훈 전·후]", re_emb.title)
                re_media = re_view._v2_payload.get("media_items") or []
                if re_media:
                    self.assertEqual(len(re_media), 2)
                    self.assertIn("card_toggle_dual_n_", re_media[0]["url"])
                    self.assertIn("card_toggle_dual_t_", re_media[1]["url"])
                else:
                    self.assertIn("card_toggle_dual_", re_emb.image.url)

                # 2) ProsekaProfileView V2 toggle (inherits SimpleCardIllustToggleView)
                prof_v = proseka_cog.ProsekaProfileView(c4, target_user=user, guild_id=guild.id)
                prof_emb = discord.Embed(
                    title=f"🌟 ★4 🌸 [특훈 전] [{c4['prefix']}] {c4['char_name']}",
                    description=f"도감 ID `{c4['id']}`",
                )
                prof_emb.set_image(url=core.get_proseka_card_image_url(c4, "normal"))
                prof_v.bind_v2_payload(embeds=[prof_emb])
                v2_prof_msg = types.SimpleNamespace(
                    id=10102,
                    embeds=[],
                    content="",
                    attachments=[],
                    flags=discord.MessageFlags(components_v2=True),
                    components=prof_v.to_components(),
                    interaction_metadata=types.SimpleNamespace(user=user),
                )
                prof_re = core.reconstruct_safe_view(proseka_cog.ProsekaProfileView, _make_fake_interaction(user, guild=guild, msg=v2_prof_msg))
                self.assertIsNotNone(prof_re)
                prof_edits = []
                prof_inter = _make_fake_interaction(user, guild=guild, msg=v2_prof_msg)
                prof_inter.response.is_done = MagicMock(return_value=True)
                prof_inter.edit_original_response = AsyncMock(side_effect=lambda **kw: prof_edits.append(kw))
                await prof_re._switch_mode(prof_inter, "after_training")
                self.assertTrue(prof_edits)
                self.assertIn("✨ [특훈 후]", prof_edits[-1]["view"]._v2_payload["embeds"][0].title)

                # 3) Reconstructed V2 GachaPullAgainView (no _v2_payload) preserves content on build_v2_edit_kwargs and toggle_skip_anim
                pickup_cfg = dict(core.DEFAULT_CONFIG["gacha_pickup"])
                pity = {"badges": 50, "ceiling_cost": 200, "select_tickets": 1, "bonus_gauge": 50}
                drawn_10 = [dict(c) for c in r2_cards[:9]] + [dict(c4)]
                gv = proseka_cog.GachaPullAgainView(user, banner_type="normal", skip_anim=False, show_3star_illust=True, guild_id=guild.id, pity_info=pity)
                gv.bind_pull_result(drawn_10, pickup_cfg=pickup_cfg, pull_count=10, banner_type="normal")
                g_embeds, g_files, _, _ = await proseka_cog._build_gacha_result_payload(drawn_10, pickup_cfg, 10, user, banner_type="normal", pity_info=pity, show_3star_illust=True)
                gv.bind_v2_payload(embeds=g_embeds, content=None, file_filenames=[fn for _, fn in g_files])
                v2_g_msg = types.SimpleNamespace(
                    id=10103,
                    embeds=[],
                    content="",
                    attachments=[types.SimpleNamespace(filename=fn) for _, fn in g_files],
                    flags=discord.MessageFlags(components_v2=True),
                    components=gv.to_components(),
                    interaction_metadata=types.SimpleNamespace(user=user),
                )
                gv_fresh = proseka_cog.GachaPullAgainView(user, banner_type="normal", skip_anim=False, show_3star_illust=True, guild_id=guild.id, pity_info=pity)
                self.assertIsNone(getattr(gv_fresh, "_v2_payload", None))
                edit_kw = core.build_v2_edit_kwargs(view=gv_fresh, existing_msg=v2_g_msg)
                preserved_txt = core.extract_message_text(types.SimpleNamespace(embeds=[], components=edit_kw["view"].to_components()))
                self.assertNotEqual(preserved_txt.strip(), "·")
                self.assertIn("10연차", preserved_txt)

                gv_re = core.reconstruct_safe_view(proseka_cog.GachaPullAgainView, _make_fake_interaction(user, guild=guild, msg=v2_g_msg))
                self.assertIsNotNone(gv_re)
                self.assertIsNone(getattr(gv_re, "_v2_payload", None))
                skip_edits = []
                skip_inter = _make_fake_interaction(user, guild=guild, msg=v2_g_msg)
                skip_inter.response.is_done = MagicMock(return_value=True)
                skip_inter.edit_original_response = AsyncMock(side_effect=lambda **kw: skip_edits.append(kw))
                with patch.object(core, "set_user_ui_pref"):
                    await gv_re.toggle_skip_anim.callback(skip_inter)
                self.assertTrue(skip_edits)
                self.assertTrue(gv_re.skip_anim)
                self.assertEqual(len(skip_edits[-1]["view"]._v2_payload["embeds"]), len(g_embeds))

                # 4) GachaPullAgainView emits no type 24 Collapsible and respects <=40 nodes & <=3950 total TextDisplay chars
                long_r4 = sorted(
                    r4_cards,
                    key=lambda c: len(str(c.get("gachaPhrase", ""))) + len(str(c.get("prefix", ""))),
                    reverse=True,
                )
                long_pickup = {
                    "banner_type": "normal",
                    "characters": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
                    "units": list(core.UNIT_ORDER),
                    "cards": [c["id"] for c in long_r4[:10]],
                }
                worst_cases = [
                    ([dict(r2_cards[0])], 1),
                    ([dict(c, is_pickup=True, is_new=True, bonus_trigger="100pt") for c in long_r4[:10]], 10),
                ]
                if rb_cards:
                    worst_cases.append(([dict(rb_cards[0])] + [dict(c, is_new=True) for c in long_r4[:9]], 10))
                for drawn_case, p_cnt in worst_cases:
                    wv = proseka_cog.GachaPullAgainView(user, banner_type="normal", skip_anim=True, show_3star_illust=True, guild_id=guild.id, pity_info=pity)
                    wv.bind_pull_result(drawn_case, pickup_cfg=long_pickup, pull_count=p_cnt, banner_type="normal")
                    w_embs, w_files, _, _ = await proseka_cog._build_gacha_result_payload(drawn_case, long_pickup, p_cnt, user, banner_type="normal", pity_info=pity, show_3star_illust=True)
                    wv.bind_v2_payload(embeds=w_embs, content=None, file_filenames=[fn for _, fn in w_files])
                    w_comps = wv.to_components()
                    self.assertFalse(core.has_v2_collapsible(w_comps))
                    self.assertLessEqual(core._count_v2_components(w_comps), 40)
                    self.assertLessEqual(_count_td_chars(w_comps), 3950)

                # 5) _compact_v2_components enforces <=3950 total TextDisplay chars across multiple containers & type-24
                oversized = [
                    {"type": 17, "accent_color": 0x5865F2, "spoiler": False, "components": [{"type": 10, "content": "가" * 1800}]},
                    {"type": 17, "accent_color": 0x5865F2, "spoiler": False, "components": [{"type": 10, "content": "나" * 1800}]},
                    {"type": 17, "accent_color": 0x5865F2, "spoiler": False, "components": [{"type": 24, "items": [{"label": "상세", "expanded": False, "components": [{"type": 10, "content": "다" * 1800}]}]}]},
                ]
                compacted = core._compact_v2_components(oversized, max_total=40)
                self.assertLessEqual(_count_td_chars(compacted), 3950)
                self.assertLessEqual(core._count_v2_components(compacted), 40)

                # 6) _is_v2_collapsible_rejection_error catches Discord's exact type-24 value error without tripping on unrelated 400s
                resp_400 = types.SimpleNamespace(status=400, reason="Bad Request")
                type_err = discord.HTTPException(resp_400, {"code": 50035, "message": "In components.0.components.1.type: Value must be one of {1, 2, 3}"})
                other_err = discord.HTTPException(resp_400, {"code": 50035, "message": "Invalid Form Body: attachment missing"})
                self.assertTrue(core._is_v2_collapsible_rejection_error(type_err))
                self.assertFalse(core._is_v2_collapsible_rejection_error(other_err))

                # 7) proseka_pull_cmd_error uses format_user_error, records runtime errors, and formats HTTPException cleanly
                cog = proseka_cog.GachaCog(bot=MagicMock())
                err_inter = _make_fake_interaction(user, guild=guild)
                runtime_err = RuntimeError("internal_secret_trace_xyz_999")
                with (
                    patch.object(core, "safe_send_response", new=AsyncMock()) as mock_resp,
                    patch.object(core, "record_runtime_error") as mock_rec,
                    patch("traceback.print_exc"),
                    patch("builtins.print"),
                ):
                    await cog.proseka_pull_cmd_error(err_inter, runtime_err)
                mock_rec.assert_called_once_with("proseka_pull_cmd", runtime_err)
                sent_msg = str(mock_resp.await_args.args[1])
                self.assertEqual(sent_msg, core.format_user_error(runtime_err, action="프로세카 뽑기"))
                self.assertNotIn("❌ 뽑기 처리 중 오류가 발생했습니다:", sent_msg)
                self.assertIn("프로세카 뽑기", sent_msg)

                with (
                    patch.object(core, "safe_send_response", new=AsyncMock()) as mock_resp_http,
                    patch.object(core, "record_runtime_error") as mock_rec_http,
                    patch("traceback.print_exc"),
                    patch("builtins.print"),
                ):
                    await cog.proseka_pull_cmd_error(err_inter, type_err)
                mock_rec_http.assert_not_called()
                http_msg = str(mock_resp_http.await_args.args[1])
                self.assertNotIn("components.0.components.1.type", http_msg)
                self.assertIn("프로세카 뽑기", http_msg)

        asyncio.run(_run())

    def test_proseka_dual_dangling_attachment_webhook_viewstore_and_file_rewind(self):
        import io

        async def _run():
            user = _make_fake_user(888, "DualTester")
            c4 = next(dict(c) for c in core.PROSEKA_KR_CARDS if c.get("rarity_type") == "rarity_4")
            fake_png = b"\x89PNG\r\n\x1a\n" + b"0" * 32

            # 1) Dual-mode dangling attachment regression
            sv = proseka_cog.SimpleCardIllustToggleView(c4, initial_mode="after_training", target_user=user)
            stale_emb = discord.Embed(
                title=f"🌟 ★4 ✨ [특훈 후] [{c4['prefix']}] {c4['char_name']}",
                description=f"도감 ID `{c4['id']}`",
            )
            stale_emb.set_image(url="attachment://card_toggle_after_training_res001.png")
            sv.bind_v2_payload(embeds=[stale_emb], file_filenames=["card_toggle_after_training_res001.png"])

            captured = []
            inter = _make_fake_interaction(
                user,
                msg=types.SimpleNamespace(
                    id=20201,
                    embeds=[],
                    content="",
                    attachments=[],
                    flags=discord.MessageFlags(components_v2=True),
                    components=sv.to_components(),
                ),
            )
            inter._norosi_expired_10062 = False
            inter.response.is_done = MagicMock(return_value=True)
            inter.edit_original_response = AsyncMock(side_effect=lambda **kw: captured.append(kw))

            with patch.object(
                core,
                "fetch_proseka_card_image_bytes",
                side_effect=lambda c, m="normal": (fake_png, f"{c.get('assetbundleName', 'c')}_{m}.png"),
            ):
                await sv._switch_mode(inter, "dual")

            self.assertTrue(captured)
            edited_view = captured[-1]["view"]
            uploaded_names = [f.filename for f in captured[-1]["attachments"]]
            self.assertEqual(len(uploaded_names), 2)
            mgs = [k for k in edited_view.to_components()[0]["components"] if k.get("type") == 12]
            urls = [it["media"]["url"] for mg in mgs for it in mg["items"]]
            self.assertEqual(len(urls), 2)
            self.assertTrue(all(u.startswith("attachment://") and u[len("attachment://"):] in uploaded_names for u in urls))
            self.assertNotIn("attachment://card_toggle_after_training_res001.png", urls)

            # 2) _WebhookState ViewStore overflow sync regression
            fake_vs = types.SimpleNamespace(_views={}, _synced_message_views={})
            parent_conn_state = types.SimpleNamespace(_view_store=fake_vs)
            webhook_state = types.SimpleNamespace(_parent=parent_conn_state)
            sent_msg = types.SimpleNamespace(id=30301, _state=webhook_state)
            fake_followup = types.SimpleNamespace(send=AsyncMock(return_value=sent_msg))

            gv = proseka_cog.GachaPullAgainView(user, banner_type="normal", skip_anim=True, guild_id=100, pity_info={"badges": 0})
            await core.send_v2(fake_followup, embeds=[discord.Embed(title="결과", description="테스트")], view=gv, wait=True)
            self.assertIs(fake_vs._synced_message_views.get(30301), gv)
            self.assertIn((26, "norosi:GachaPullAgainView:open_inventory"), fake_vs._views.get(30301, {}))

            # 3) _rewind_v2_file_buffers re-stubs discord.File.fp.close after MultipartParameters.__exit__
            f_obj = discord.File(io.BytesIO(b"abc"), filename="x.png")
            f_obj.close()  # simulates MultipartParameters.__exit__ restoring fp.close
            core._rewind_v2_file_buffers({"files": [f_obj]})
            f_obj.fp.close()  # simulates aiohttp closing fp on retry
            self.assertFalse(f_obj.fp.closed)
            self.assertEqual(f_obj.fp.read(), b"abc")

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
