import copy
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

import discord

import community_core
import core
import fishing_core
import other_life_core
from cogs import community as community_cog
from cogs import roles as roles_cog


class _FakeRole:
    def __init__(
        self,
        role_id: int,
        name: str,
        position: int,
        *,
        permissions: discord.Permissions | None = None,
        is_default: bool = False,
        managed: bool = False,
    ):
        self.id = role_id
        self.name = name
        self.position = position
        self.permissions = permissions if permissions is not None else discord.Permissions.none()
        self._is_default = is_default
        self.managed = managed
        self.mention = f"<@&{role_id}>"

    def is_default(self) -> bool:
        return self._is_default

    def __lt__(self, other: object) -> bool:
        return self.position < getattr(other, "position", 0)

    def __ge__(self, other: object) -> bool:
        return self.position >= getattr(other, "position", 0)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _FakeRole) and self.id == other.id

    def __hash__(self) -> int:
        return hash(self.id)


class RoleSecurityAndRewardCapsTests(unittest.IsolatedAsyncioTestCase):
    def test_has_dangerous_role_permissions(self):
        for flag in community_core.DANGEROUS_AUTO_ROLE_PERMISSIONS:
            role = _FakeRole(1, flag, 1, permissions=discord.Permissions(**{flag: True}))
            self.assertTrue(
                community_core.has_dangerous_role_permissions(role),
                f"Expected {flag} to be flagged as dangerous",
            )

        safe_role = _FakeRole(
            2,
            "member",
            1,
            permissions=discord.Permissions(send_messages=True, read_messages=True),
        )
        self.assertFalse(community_core.has_dangerous_role_permissions(safe_role))
        self.assertFalse(community_core.has_dangerous_role_permissions(_FakeRole(3, "empty", 1)))
        self.assertFalse(community_core.has_dangerous_role_permissions(SimpleNamespace(permissions=None)))
        # Unconfigured MagicMock attributes are truthy mocks, not exact True booleans.
        self.assertFalse(community_core.has_dangerous_role_permissions(MagicMock()))

    async def test_welcome_auto_role_select_blocks_escalation_and_dangerous_roles(self):
        mem_db: dict = {}

        def _load():
            return copy.deepcopy(mem_db)

        def _save(d):
            mem_db.clear()
            mem_db.update(copy.deepcopy(d))

        bot_top = _FakeRole(99, "BotTop", 20)
        mod_top = _FakeRole(10, "ModTop", 5)
        higher_safe = _FakeRole(11, "HigherSafe", 10, permissions=discord.Permissions.none())
        danger_mod = _FakeRole(12, "RoleManager", 3, permissions=discord.Permissions(manage_roles=True))
        danger_admin = _FakeRole(13, "AdminLow", 2, permissions=discord.Permissions(administrator=True))
        danger_guild = _FakeRole(14, "GuildMgr", 2, permissions=discord.Permissions(manage_guild=True))
        safe_role = _FakeRole(15, "Newbie", 3, permissions=discord.Permissions(send_messages=True))

        guild = SimpleNamespace(id=1001, owner_id=999, me=SimpleNamespace(top_role=bot_top))
        moderator = SimpleNamespace(
            id=101,
            guild=guild,
            top_role=mod_top,
            guild_permissions=discord.Permissions(manage_roles=True),
        )
        owner = SimpleNamespace(
            id=999,
            guild=guild,
            top_role=mod_top,
            guild_permissions=discord.Permissions(administrator=True),
        )

        def _make_interaction(user):
            return SimpleNamespace(
                user=user,
                guild=guild,
                followup=SimpleNamespace(send=AsyncMock()),
            )

        sel = community_cog.WelcomeAutoRoleSelect()
        fake_view = SimpleNamespace(cfg={}, build_embed=lambda: discord.Embed(title="ok"))

        with (
            patch.object(core, "BOT_OWNER_ID", 0),
            patch.object(core, "load_data", side_effect=_load),
            patch.object(core, "save_data", side_effect=_save),
            patch.object(core, "safe_send_response", new_callable=AsyncMock) as mock_send,
            patch.object(core, "safe_defer", new_callable=AsyncMock),
            patch.object(core, "safe_edit_response", new_callable=AsyncMock),
            patch.object(type(sel), "view", new_callable=PropertyMock, return_value=fake_view),
        ):
            # 1) Higher role than moderator -> blocked
            with patch.object(type(sel), "values", new_callable=PropertyMock, return_value=[higher_safe]):
                await sel.callback(_make_interaction(moderator))
            self.assertNotIn("welcome_configs", mem_db)
            self.assertIn("최고 역할보다 높거나 같아", mock_send.await_args.args[1])

            # 2) Lower role with manage_roles / administrator -> blocked
            with patch.object(type(sel), "values", new_callable=PropertyMock, return_value=[danger_mod, danger_admin]):
                await sel.callback(_make_interaction(moderator))
            self.assertNotIn("welcome_configs", mem_db)
            self.assertIn("관리자·관리 권한", mock_send.await_args.args[1])

            # 3) Guild owner still blocked from auto-granting manage_guild role
            with patch.object(type(sel), "values", new_callable=PropertyMock, return_value=[danger_guild]):
                await sel.callback(_make_interaction(owner))
            self.assertNotIn("welcome_configs", mem_db)
            self.assertIn("관리자·관리 권한", mock_send.await_args.args[1])

            # 4) Safe role below moderator & bot -> persisted
            inter_ok = _make_interaction(moderator)
            with patch.object(type(sel), "values", new_callable=PropertyMock, return_value=[safe_role]):
                await sel.callback(inter_ok)
            self.assertEqual(mem_db["welcome_configs"]["1001"]["auto_role_ids"], [15])
            inter_ok.followup.send.assert_awaited()

    async def test_auto_role_multi_select_blocks_dangerous_non_admin_roles(self):
        mem_db: dict = {}

        def _load():
            return copy.deepcopy(mem_db)

        def _save(d):
            mem_db.clear()
            mem_db.update(copy.deepcopy(d))

        bot_top = _FakeRole(99, "BotTop", 20)
        bot_member = SimpleNamespace(
            top_role=bot_top,
            guild_permissions=discord.Permissions(manage_roles=True),
        )
        guild = SimpleNamespace(id=2002, owner_id=999, owner=None, me=bot_member)
        owner = MagicMock(spec=discord.Member)
        owner.id = 999
        owner.guild = guild
        owner.top_role = _FakeRole(50, "OwnerTop", 30)
        owner.guild_permissions = discord.Permissions(administrator=True)
        guild.owner = owner
        dangerous_role = _FakeRole(21, "ModRolesOnly", 5, permissions=discord.Permissions(manage_roles=True))
        safe_role = _FakeRole(22, "Citizen", 5, permissions=discord.Permissions(read_messages=True))

        sel = roles_cog.AutoRoleMultiSelect()
        fake_view = SimpleNamespace(
            guild=guild,
            cfg={},
            _sync_components=lambda: None,
            build_embed=lambda: discord.Embed(title="ok"),
        )
        inter = SimpleNamespace(
            user=owner,
            guild=guild,
            client=SimpleNamespace(user=SimpleNamespace(id=777)),
            followup=SimpleNamespace(send=AsyncMock()),
        )

        with (
            patch.object(core, "BOT_OWNER_ID", 0),
            patch.object(core, "load_data", side_effect=_load),
            patch.object(core, "save_data", side_effect=_save),
            patch.object(roles_cog, "_safe_get_bot_member", new_callable=AsyncMock, return_value=bot_member),
            patch.object(core, "safe_send_response", new_callable=AsyncMock) as mock_send,
            patch.object(core, "safe_defer", new_callable=AsyncMock),
            patch.object(core, "safe_edit_response", new_callable=AsyncMock),
            patch.object(type(sel), "view", new_callable=PropertyMock, return_value=fake_view),
        ):
            with patch.object(type(sel), "values", new_callable=PropertyMock, return_value=[dangerous_role]):
                await sel.callback(inter)
            self.assertNotIn("welcome_configs", mem_db)
            self.assertIn("관리/위험 권한 포함", mock_send.await_args.args[1])

            with patch.object(type(sel), "values", new_callable=PropertyMock, return_value=[safe_role]):
                await sel.callback(inter)
            self.assertEqual(mem_db["welcome_configs"]["2002"]["auto_role_ids"], [22])

    async def test_runtime_auto_role_and_raid_quarantine_skip_dangerous_roles(self):
        cog = object.__new__(community_cog.CommunityCog)
        bot_top = _FakeRole(99, "BotTop", 20)
        me = SimpleNamespace(
            top_role=bot_top,
            guild_permissions=discord.Permissions(manage_roles=True, moderate_members=True),
        )

        admin_role = _FakeRole(31, "BadAdmin", 5, permissions=discord.Permissions(administrator=True))
        mod_role = _FakeRole(32, "BadMod", 5, permissions=discord.Permissions(manage_roles=True))
        safe_role = _FakeRole(33, "SafeMember", 5, permissions=discord.Permissions.none())
        role_map = {r.id: r for r in (admin_role, mod_role, safe_role)}

        guild = SimpleNamespace(id=3003, owner_id=999, me=me, get_role=lambda rid: role_map.get(rid))
        member = SimpleNamespace(
            id=555,
            bot=False,
            guild=guild,
            top_role=_FakeRole(1, "Newbie", 1),
            roles=[],
            add_roles=AsyncMock(),
            remove_roles=AsyncMock(),
            timeout=AsyncMock(),
        )

        added = await cog._apply_member_auto_roles(
            member,
            {"auto_role_enabled": True, "auto_role_ids": [31, 32, 33]},
        )
        self.assertEqual(added, [safe_role])
        member.add_roles.assert_awaited_once_with(safe_role, reason="신규 멤버 입장 자동 역할 부여")

        member.add_roles.reset_mock()
        action_res = await cog._apply_raid_action(
            member,
            {"action": "quarantine", "quarantine_role_id": 32, "timeout_min": 60},
            "raid test",
        )
        member.add_roles.assert_not_awaited()
        member.timeout.assert_awaited_once()
        self.assertEqual(action_res, "타임아웃(60분)")

        # Also ensure default/managed quarantine roles fall back to timeout
        default_q = _FakeRole(34, "@everyone", 0, is_default=True)
        managed_q = _FakeRole(35, "BotManaged", 4, managed=True)
        role_map[34] = default_q
        role_map[35] = managed_q
        for qid in (34, 35):
            member.timeout.reset_mock()
            res = await cog._apply_raid_action(
                member,
                {"action": "quarantine", "quarantine_role_id": qid, "timeout_min": 30},
                "raid fallback",
            )
            member.add_roles.assert_not_awaited()
            member.timeout.assert_awaited_once()
            self.assertEqual(res, "타임아웃(30분)")

    def test_other_life_cross_guild_daily_cap_first_unlock_and_season_challenges(self):
        mem_db: dict = {}

        def _load():
            return copy.deepcopy(mem_db)

        def _save(d):
            mem_db.clear()
            mem_db.update(copy.deepcopy(d))

        def _get_ro():
            return copy.deepcopy(mem_db)

        end_keys = list(other_life_core.ENDINGS.keys())[:3]
        e1, e2, e3 = end_keys
        uid = "88888"

        def _make_active_life():
            return {
                "life_uid": "t1",
                "name": "테스트인물",
                "origin_id": "orphanage",
                "career": "artist",
                "specialty": "none",
                "age": 80,
                "beat": 18,
                "chronicle": [],
                "finished": False,
                "stats": {"intellect": 50, "passion": 50, "empathy": 50, "grit": 50, "wealth": 50},
            }

        def _fake_resolve(eid: str, base_crystal: int):
            meta = dict(other_life_core.ENDINGS[eid])
            meta["base_crystal"] = base_crystal
            return eid, {"meta": meta, "score": 500, "epilogue": "ep"}

        with (
            patch.object(core, "load_data", side_effect=_load),
            patch.object(core, "save_data", side_effect=_save),
            patch.object(core, "get_cached_data_ro", side_effect=_get_ro),
            patch.object(core, "get_today_str", return_value="2026-12-28"),
        ):
            # Guild 1: E1 first unlock -> base + 80
            u1 = other_life_core.ensure_other_life_user(mem_db, 1001, uid, "유저")
            u1["active_life"] = _make_active_life()
            with patch.object(other_life_core, "_resolve_ending", return_value=_fake_resolve(e1, 100)):
                other_life_core._finalize_ending(mem_db, u1, uid, "유저")
            self.assertEqual(u1["active_life"]["crystal_awarded"], 180)
            self.assertTrue(u1["active_life"]["is_first_unlock"])

            # Guild 2: same E1 -> NO duplicate +80 bonus (base only)
            u2 = other_life_core.ensure_other_life_user(mem_db, 1002, uid, "유저")
            u2["active_life"] = _make_active_life()
            with patch.object(other_life_core, "_resolve_ending", return_value=_fake_resolve(e1, 100)):
                other_life_core._finalize_ending(mem_db, u2, uid, "유저")
            self.assertEqual(u2["active_life"]["crystal_awarded"], 100)
            self.assertTrue(u2["active_life"]["is_first_unlock"])

            # Guild 3: E2 -> 3rd daily reward overall (base + 80)
            u3 = other_life_core.ensure_other_life_user(mem_db, 1003, uid, "유저")
            u3["active_life"] = _make_active_life()
            with patch.object(other_life_core, "_resolve_ending", return_value=_fake_resolve(e2, 100)):
                other_life_core._finalize_ending(mem_db, u3, uid, "유저")
            self.assertEqual(u3["active_life"]["crystal_awarded"], 180)

            # Guild 4: E3 -> 4th ending same day across guilds -> capped at 0
            u4 = other_life_core.ensure_other_life_user(mem_db, 1004, uid, "유저")
            u4["active_life"] = _make_active_life()
            with patch.object(other_life_core, "_resolve_ending", return_value=_fake_resolve(e3, 100)):
                other_life_core._finalize_ending(mem_db, u4, uid, "유저")
            self.assertEqual(u4["active_life"]["crystal_awarded"], 0)
            self.assertEqual(mem_db["user_profiles"][uid]["crystals"], 460)

            # Cross-guild season challenge claim cap (sc_lives_3 = +200 crystals)
            mem_db["other_life_users"]["1001"][uid]["lives_completed"] = 3
            mem_db["other_life_users"]["1002"][uid]["lives_completed"] = 3
            ok1, _msg1, gain1 = other_life_core.claim_season_challenges(1001, uid, "유저")
            self.assertTrue(ok1)
            self.assertEqual(gain1, 200)

            st2 = other_life_core.get_season_challenge_status(1002, uid, "유저")
            sc3_row = next(r for r in st2["challenges"] if r["id"] == "sc_lives_3")
            self.assertTrue(sc3_row["claimed"])
            self.assertFalse(sc3_row["claimable"])
            self.assertGreaterEqual(st2["claimed_count"], 1)

            ok2, _msg2, gain2 = other_life_core.claim_season_challenges(1002, uid, "유저")
            self.assertFalse(ok2)
            self.assertEqual(gain2, 0)
            self.assertEqual(mem_db["user_profiles"][uid]["crystals"], 660)

    def test_fishing_weekend_tournament_global_once_per_weekend_cap(self):
        data: dict = {}
        uid = "77777"

        def _make_tourney(tourney_id: str, guild_id: int) -> dict:
            return {
                "id": tourney_id,
                "title": "주말 정규 낚시 토너먼트",
                "guild_id": guild_id,
                "mode": "seasonal_pts",
                "habitat": "all",
                "season_id": "winter",
                "is_auto_weekend": True,
                "settled": False,
                "participants": {
                    uid: {
                        "user_id": uid,
                        "user_name": "어부",
                        "max_cm": 55.0,
                        "score_cm": 55.0,
                        "max_kg": 4.2,
                        "total_kg": 4.2,
                        "seasonal_pts": 120,
                        "catch_count": 1,
                        "seasonal_catches": 1,
                        "best_fish_name": "붕어",
                        "best_fish_emoji": "🐟",
                        "best_fish_rarity": 3,
                    }
                },
            }

        with patch.object(core, "get_today_str", return_value="2026-12-26"):
            settled1 = fishing_core._settle_tournament_unlocked(
                data, 1001, _make_tourney("weekend_2026-12-26", 1001)
            )
            r1 = settled1["final_rankings"][0]
            self.assertGreater(r1["reward_gold"], 0)
            self.assertGreater(r1["reward_crystals"], 0)
            self.assertEqual(r1["reward_trophy"], 1)
            self.assertEqual(data["fishing_users"][core.GLOBAL_GACHA_BUCKET][uid]["tournament_wins"], 1)
            cry_after_1 = data["user_profiles"][uid]["crystals"]

            # Same weekend in another guild -> blocked
            settled2 = fishing_core._settle_tournament_unlocked(
                data, 1002, _make_tourney("weekend_2026-12-26", 1002)
            )
            r2 = settled2["final_rankings"][0]
            self.assertEqual(r2["reward_gold"], 0)
            self.assertEqual(r2["reward_crystals"], 0)
            self.assertEqual(r2["reward_trophy"], 0)
            self.assertIn("이번 주말 대회 보상 수령 완료", r2["badge"])
            self.assertEqual(data["fishing_users"][core.GLOBAL_GACHA_BUCKET][uid]["tournament_wins"], 1)
            self.assertEqual(data["user_profiles"][uid]["crystals"], cry_after_1)

        # Next weekend -> eligible again
        with patch.object(core, "get_today_str", return_value="2027-01-02"):
            settled3 = fishing_core._settle_tournament_unlocked(
                data, 1002, _make_tourney("weekend_2027-01-02", 1002)
            )
            r3 = settled3["final_rankings"][0]
            self.assertEqual(r3["reward_trophy"], 1)
            self.assertEqual(data["fishing_users"][core.GLOBAL_GACHA_BUCKET][uid]["tournament_wins"], 2)
            self.assertGreater(data["user_profiles"][uid]["crystals"], cry_after_1)


if __name__ == "__main__":
    unittest.main()
