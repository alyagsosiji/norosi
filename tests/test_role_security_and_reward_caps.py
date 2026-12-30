import asyncio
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

    async def test_auto_role_revoke_on_other_role_and_reassign_when_roleless(self):
        mem_db: dict = {}

        def _load():
            return copy.deepcopy(mem_db)

        def _save(d):
            mem_db.clear()
            mem_db.update(copy.deepcopy(d))

        role_everyone = _FakeRole(1, "@everyone", 0, is_default=True)
        role_bot_top = _FakeRole(99, "BotTop", 50)
        role_auto1 = _FakeRole(10, "신입1", 5)
        role_auto2 = _FakeRole(11, "신입2", 6)
        role_other_x = _FakeRole(20, "정회원", 7)
        role_other_y = _FakeRole(21, "이벤트", 8)
        role_managed = _FakeRole(30, "서버부스트", 9, managed=True)
        role_danger = _FakeRole(40, "위험역할", 4, permissions=discord.Permissions(manage_roles=True))

        roles_map = {
            r.id: r
            for r in (
                role_everyone,
                role_bot_top,
                role_auto1,
                role_auto2,
                role_other_x,
                role_other_y,
                role_managed,
                role_danger,
            )
        }
        bot_me = SimpleNamespace(
            top_role=role_bot_top,
            guild_permissions=discord.Permissions(manage_roles=True),
        )
        guild = SimpleNamespace(
            id=3001,
            name="테스트서버",
            me=bot_me,
            get_role=lambda rid: roles_map.get(int(rid)),
        )

        class _MutableMember:
            def __init__(self, uid: int, roles: list, *, bot: bool = False, pending: bool = False):
                self.id = uid
                self.name = f"u{uid}"
                self.display_name = f"u{uid}"
                self.bot = bot
                self.pending = pending
                self.guild = guild
                self.roles = list(roles)
                self.add_calls: list[list] = []
                self.remove_calls: list[list] = []

            async def add_roles(self, *to_add, reason=None):
                self.add_calls.append(list(to_add))
                for r in to_add:
                    if r not in self.roles:
                        self.roles.append(r)

            async def remove_roles(self, *to_rem, reason=None):
                self.remove_calls.append(list(to_rem))
                self.roles = [r for r in self.roles if r not in to_rem]

        cog = community_cog.CommunityCog(MagicMock())

        with (
            patch.object(core, "load_data", side_effect=_load),
            patch.object(core, "save_data", side_effect=_save),
            patch.object(core, "get_cached_data_ro", side_effect=_load),
        ):
            # Default is False
            d0 = core.load_data()
            cfg0 = community_core.get_welcome_config(d0, guild.id)
            self.assertFalse(cfg0["auto_role_revoke_on_other_role"])

            # Save auto-roles with toggle OFF -> on_member_update is no-op
            cfg0["auto_role_enabled"] = True
            cfg0["auto_role_ids"] = [role_auto1.id, role_auto2.id]
            cfg0["auto_role_revoke_on_other_role"] = False
            community_core.save_welcome_config(d0, guild.id, cfg0)
            core.save_data(d0)

            m_off_b = _MutableMember(501, [role_everyone, role_auto1, role_auto2])
            m_off_a = _MutableMember(501, [role_everyone, role_auto1, role_auto2, role_other_x])
            await cog.on_member_update(m_off_b, m_off_a)
            self.assertEqual(m_off_a.remove_calls, [])
            self.assertEqual(m_off_a.add_calls, [])

            # Enable auto_role_revoke_on_other_role
            d1 = core.load_data()
            cfg1 = community_core.get_welcome_config(d1, guild.id)
            cfg1["auto_role_revoke_on_other_role"] = True
            community_core.save_welcome_config(d1, guild.id, cfg1)
            core.save_data(d1)
            self.assertTrue(community_core.get_welcome_config(core.load_data(), guild.id)["auto_role_revoke_on_other_role"])

            # Join with no other role -> gets [R1, R2]
            m_join = _MutableMember(502, [role_everyone])
            await cog._apply_member_auto_roles(m_join)
            self.assertEqual(m_join.add_calls, [[role_auto1, role_auto2]])

            # Join already holding another role -> gets nothing
            m_join_other = _MutableMember(503, [role_everyone, role_other_x])
            await cog._apply_member_auto_roles(m_join_other)
            self.assertEqual(m_join_other.add_calls, [])

            # Receive RoleX -> auto roles revoked
            m_b1 = _MutableMember(504, [role_everyone, role_auto1, role_auto2])
            m_a1 = _MutableMember(504, [role_everyone, role_auto1, role_auto2, role_other_x])
            await cog.on_member_update(m_b1, m_a1)
            self.assertEqual(m_a1.remove_calls, [[role_auto1, role_auto2]])
            self.assertNotIn(role_auto1, m_a1.roles)
            self.assertNotIn(role_auto2, m_a1.roles)

            # Follow-up update after removal -> no-op
            m_a1_prev = _MutableMember(504, [role_everyone, role_auto1, role_auto2, role_other_x])
            m_a1_now = _MutableMember(504, [role_everyone, role_other_x])
            await cog.on_member_update(m_a1_prev, m_a1_now)
            self.assertEqual(m_a1_now.add_calls, [])
            self.assertEqual(m_a1_now.remove_calls, [])

            # Add RoleY and remove RoleY while keeping RoleX -> no-op
            m_b2 = _MutableMember(504, [role_everyone, role_other_x, role_other_y])
            m_a2 = _MutableMember(504, [role_everyone, role_other_x])
            await cog.on_member_update(m_b2, m_a2)
            self.assertEqual(m_a2.add_calls, [])
            self.assertEqual(m_a2.remove_calls, [])

            # Lose RoleX (only @everyone left) -> re-assign [R1, R2]
            m_b3 = _MutableMember(504, [role_everyone, role_other_x])
            m_a3 = _MutableMember(504, [role_everyone])
            await cog.on_member_update(m_b3, m_a3)
            self.assertEqual(m_a3.add_calls, [[role_auto1, role_auto2]])

            # Follow-up update after re-assign -> no-op (no infinite loop)
            m_b4 = _MutableMember(504, [role_everyone])
            m_a4 = _MutableMember(504, [role_everyone, role_auto1, role_auto2])
            await cog.on_member_update(m_b4, m_a4)
            self.assertEqual(m_a4.add_calls, [])
            self.assertEqual(m_a4.remove_calls, [])

            # Managed role does NOT count as "other role"
            m_b_mg = _MutableMember(505, [role_everyone])
            m_a_mg = _MutableMember(505, [role_everyone, role_managed])
            await cog.on_member_update(m_b_mg, m_a_mg)
            self.assertEqual(m_a_mg.add_calls, [[role_auto1, role_auto2]])
            m_b_mg2 = _MutableMember(505, [role_everyone, role_auto1, role_auto2])
            m_a_mg2 = _MutableMember(505, [role_everyone, role_auto1, role_auto2, role_managed])
            await cog.on_member_update(m_b_mg2, m_a_mg2)
            self.assertEqual(m_a_mg2.remove_calls, [])

            # pending=True skipped; screening completion triggers assignment
            m_pend_join = _MutableMember(506, [role_everyone], pending=True)
            await cog._apply_member_auto_roles(m_pend_join)
            self.assertEqual(m_pend_join.add_calls, [])
            m_pend_b = _MutableMember(506, [role_everyone], pending=True)
            m_pend_a = _MutableMember(506, [role_everyone], pending=False)
            await cog.on_member_update(m_pend_b, m_pend_a)
            self.assertEqual(m_pend_a.add_calls, [[role_auto1, role_auto2]])

            # Bot member respects auto_role_include_bots
            m_bot_b = _MutableMember(507, [role_everyone, role_other_x], bot=True)
            m_bot_a = _MutableMember(507, [role_everyone], bot=True)
            await cog.on_member_update(m_bot_b, m_bot_a)
            self.assertEqual(m_bot_a.add_calls, [])

            d2 = core.load_data()
            cfg2 = community_core.get_welcome_config(d2, guild.id)
            cfg2["auto_role_include_bots"] = True
            community_core.save_welcome_config(d2, guild.id, cfg2)
            core.save_data(d2)
            m_bot_a2 = _MutableMember(507, [role_everyone], bot=True)
            await cog.on_member_update(m_bot_b, m_bot_a2)
            self.assertEqual(m_bot_a2.add_calls, [[role_auto1, role_auto2]])

            # Security invariant: dangerous auto-role is never re-assigned when roleless,
            # while revoking an already-held dangerous auto-role still works.
            d3 = core.load_data()
            cfg3 = community_core.get_welcome_config(d3, guild.id)
            cfg3["auto_role_ids"] = [role_auto1.id, role_danger.id]
            community_core.save_welcome_config(d3, guild.id, cfg3)
            core.save_data(d3)

            m_sec_add_b = _MutableMember(508, [role_everyone, role_other_x])
            m_sec_add_a = _MutableMember(508, [role_everyone])
            await cog.on_member_update(m_sec_add_b, m_sec_add_a)
            self.assertEqual(m_sec_add_a.add_calls, [[role_auto1]])
            self.assertNotIn(role_danger, m_sec_add_a.roles)

            m_sec_rem_b = _MutableMember(509, [role_everyone, role_auto1, role_danger])
            m_sec_rem_a = _MutableMember(509, [role_everyone, role_auto1, role_danger, role_other_x])
            await cog.on_member_update(m_sec_rem_b, m_sec_rem_a)
            self.assertEqual(m_sec_rem_a.remove_calls, [[role_auto1, role_danger]])

    async def test_auto_role_config_view_revoke_toggle_and_roleless_backfill(self):
        mem_db: dict = {}

        def _load():
            return copy.deepcopy(mem_db)

        def _save(d):
            mem_db.clear()
            mem_db.update(copy.deepcopy(d))

        role_everyone = _FakeRole(1, "@everyone", 0, is_default=True)
        role_bot_top = _FakeRole(99, "BotTop", 50)
        role_admin_top = _FakeRole(98, "AdminTop", 40, permissions=discord.Permissions(administrator=True))
        role_auto = _FakeRole(10, "신입", 5)
        role_other = _FakeRole(20, "정회원", 6)
        role_managed = _FakeRole(30, "부스터", 7, managed=True)

        class _BackfillMember:
            def __init__(self, uid: int, name: str, roles: list, *, bot: bool = False):
                self.id = uid
                self.name = name
                self.display_name = name
                self.bot = bot
                self.roles = list(roles)
                self.top_role = roles[-1]
                self.guild_permissions = discord.Permissions.none()
                self.add_calls: list[list] = []

            async def add_roles(self, *to_add, reason=None):
                self.add_calls.append(list(to_add))
                for r in to_add:
                    if r not in self.roles:
                        self.roles.append(r)

        m_roleless = _BackfillMember(1, "무역할", [role_everyone])
        m_managed_only = _BackfillMember(2, "부스터만", [role_everyone, role_managed])
        m_has_other = _BackfillMember(3, "정회원", [role_everyone, role_other])
        m_has_auto = _BackfillMember(4, "이미신입", [role_everyone, role_auto])
        m_bot = _BackfillMember(5, "봇", [role_everyone], bot=True)

        bot_me = SimpleNamespace(
            id=999,
            top_role=role_bot_top,
            guild_permissions=discord.Permissions(manage_roles=True),
        )
        guild = SimpleNamespace(
            id=4001,
            name="뷰테스트서버",
            owner_id=777,
            me=bot_me,
            members=[m_roleless, m_managed_only, m_has_other, m_has_auto, m_bot],
            chunked=True,
            get_member=lambda uid: bot_me if uid == 999 else None,
            get_role=lambda rid: {1: role_everyone, 10: role_auto, 20: role_other, 30: role_managed}.get(int(rid)),
        )
        admin_user = MagicMock(spec=discord.Member)
        admin_user.id = 777
        admin_user.top_role = role_admin_top
        admin_user.guild_permissions = discord.Permissions(administrator=True, manage_roles=True)
        admin_user.guild = guild
        guild.owner = admin_user

        with (
            patch.object(core, "load_data", side_effect=_load),
            patch.object(core, "save_data", side_effect=_save),
            patch.object(core, "get_cached_data_ro", side_effect=_load),
            patch.object(core, "safe_defer", new=AsyncMock()),
            patch.object(core, "safe_edit_response", new=AsyncMock()) as mock_edit,
            patch.object(core, "safe_send_response", new=AsyncMock()),
        ):
            d = core.load_data()
            cfg = community_core.get_welcome_config(d, guild.id)
            cfg["auto_role_enabled"] = True
            cfg["auto_role_ids"] = [role_auto.id]
            community_core.save_welcome_config(d, guild.id, cfg)
            core.save_data(d)

            ar_view = roles_cog.AutoRoleConfigView(admin_user.id, guild, cfg)
            self.assertEqual(ar_view.toggle_revoke_on_other_btn.label, "🔄 타역할 회수: OFF")
            self.assertEqual(ar_view.backfill_all_btn.label, "👥 기존 멤버 전체 지급")

            inter_toggle = SimpleNamespace(
                guild=guild,
                user=admin_user,
                client=SimpleNamespace(user=SimpleNamespace(id=999)),
                response=SimpleNamespace(is_done=lambda: False),
                followup=SimpleNamespace(send=AsyncMock()),
            )
            await ar_view.toggle_revoke_on_other_btn.callback(inter_toggle)
            self.assertTrue(community_core.get_welcome_config(core.load_data(), guild.id)["auto_role_revoke_on_other_role"])
            self.assertEqual(ar_view.toggle_revoke_on_other_btn.label, "🔄 타역할 회수: ON")
            self.assertEqual(ar_view.toggle_revoke_on_other_btn.style, discord.ButtonStyle.success)
            self.assertEqual(ar_view.backfill_all_btn.label, "👥 무역할 멤버 지급")
            self.assertIn("타역할 부여 시 회수", ar_view.build_embed().description)
            self.assertIn("자동 회수", ar_view.build_embed().description)
            mock_edit.assert_awaited()

            # Roleless backfill assigns ONLY to members with no other normal roles
            inter_job = SimpleNamespace(
                guild=guild,
                user=admin_user,
                client=SimpleNamespace(user=SimpleNamespace(id=999)),
                response=SimpleNamespace(is_done=lambda: True),
                followup=SimpleNamespace(send=AsyncMock()),
            )
            res = await roles_cog._execute_bulk_role_job(
                inter_job,
                guild=guild,
                actor=admin_user,
                roles_list=[role_auto],
                action="add",
                target_scope="humans",
                delay_sec=0.0,
                edit_original=False,
                only_roleless=True,
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["success"], 2)  # m_roleless + m_managed_only
            self.assertEqual(res["skipped"], 2)  # m_has_other + m_has_auto
            self.assertIn(role_auto, m_roleless.roles)
            self.assertIn(role_auto, m_managed_only.roles)
            self.assertNotIn(role_auto, m_has_other.roles)
            self.assertNotIn(role_auto, m_bot.roles)

    async def test_bulk_role_and_auto_role_two_step_confirm_actions(self):
        mem_db: dict = {}

        def _load():
            return copy.deepcopy(mem_db)

        def _save(d):
            mem_db.clear()
            mem_db.update(copy.deepcopy(d))

        role_bot_top = _FakeRole(99, "BotTop", 50)
        role_admin_top = _FakeRole(98, "AdminTop", 40, permissions=discord.Permissions(administrator=True))
        role_target = _FakeRole(10, "일반", 5)

        bot_me = SimpleNamespace(
            id=999,
            top_role=role_bot_top,
            guild_permissions=discord.Permissions(manage_roles=True),
        )
        guild = SimpleNamespace(
            id=5001,
            name="확인테스트서버",
            owner_id=777,
            me=bot_me,
            members=[],
            chunked=True,
            get_member=lambda uid: bot_me if uid == 999 else None,
            get_role=lambda rid: role_target if int(rid) == role_target.id else None,
        )
        admin_user = MagicMock(spec=discord.Member)
        admin_user.id = 777
        admin_user.top_role = role_admin_top
        admin_user.guild_permissions = discord.Permissions(administrator=True, manage_roles=True)
        admin_user.guild = guild
        guild.owner = admin_user

        inter = SimpleNamespace(
            guild=guild,
            user=admin_user,
            client=SimpleNamespace(user=SimpleNamespace(id=999)),
            response=SimpleNamespace(is_done=lambda: False),
            followup=SimpleNamespace(send=AsyncMock()),
        )

        with (
            patch.object(core, "load_data", side_effect=_load),
            patch.object(core, "save_data", side_effect=_save),
            patch.object(core, "get_cached_data_ro", side_effect=_load),
            patch.object(core, "safe_defer", new=AsyncMock()),
            patch.object(core, "safe_edit_response", new=AsyncMock()),
            patch.object(core, "safe_send_response", new=AsyncMock()) as mock_send,
            patch.object(roles_cog, "_execute_bulk_role_job", new=AsyncMock(return_value={"ok": True})) as mock_job,
        ):
            d = core.load_data()
            cfg = community_core.get_welcome_config(d, guild.id)
            cfg["auto_role_enabled"] = True
            cfg["auto_role_ids"] = [role_target.id]
            community_core.save_welcome_config(d, guild.id, cfg)
            core.save_data(d)

            bm_view = roles_cog.BulkRoleManageView(guild=guild, author=admin_user, selected_role_id=role_target.id)
            await bm_view.bulk_add_btn.callback(inter)
            self.assertEqual(mock_job.await_count, 0)
            self.assertIn("15초 이내에", mock_send.call_args.args[1])
            await bm_view.bulk_add_btn.callback(inter)
            self.assertEqual(mock_job.await_count, 1)
            self.assertEqual(mock_job.call_args.kwargs["action"], "add")

            mock_job.reset_mock()
            await bm_view.bulk_remove_btn.callback(inter)
            self.assertEqual(mock_job.await_count, 0)
            self.assertIn("15초 이내에", mock_send.call_args.args[1])
            await bm_view.bulk_remove_btn.callback(inter)
            self.assertEqual(mock_job.await_count, 1)
            self.assertEqual(mock_job.call_args.kwargs["action"], "remove")

            ar_view = roles_cog.AutoRoleConfigView(admin_user.id, guild, cfg)
            mock_job.reset_mock()
            await ar_view.backfill_all_btn.callback(inter)
            self.assertEqual(mock_job.await_count, 0)
            self.assertIn("15초 이내에", mock_send.call_args.args[1])
            await ar_view.backfill_all_btn.callback(inter)
            self.assertEqual(mock_job.await_count, 1)

            await ar_view.clear_all_btn.callback(inter)
            self.assertEqual(community_core.get_welcome_config(core.load_data(), guild.id)["auto_role_ids"], [role_target.id])
            await ar_view.clear_all_btn.callback(inter)
            self.assertEqual(community_core.get_welcome_config(core.load_data(), guild.id)["auto_role_ids"], [])

    def test_role_views_restore_from_message_and_v2_container(self):
        role_target = _FakeRole(202, "정회원", 5)
        guild = SimpleNamespace(
            id=6001,
            name="복원테스트서버",
            get_role=lambda rid: role_target if int(rid) == 202 else None,
        )
        fake_db = {
            "welcome_configs": {
                "6001": {
                    "auto_role_enabled": True,
                    "auto_role_ids": [202],
                    "auto_role_revoke_on_other_role": True,
                }
            },
            "reaction_roles": {
                str(1000 + i): {
                    "guild_id": 6001,
                    "channel_id": 777,
                    "title": f"패널 {i}",
                    "mode": "multiple",
                    "roles": [{"emoji": "📢", "role_id": 202, "role_name": "정회원"}],
                }
                for i in range(12)
            },
        }
        with patch.object(core, "get_cached_data_ro", return_value=fake_db):
            # AutoRoleConfigView hydrates cfg from cache in __init__ and _restore_from_message
            ar_direct = roles_cog.AutoRoleConfigView(author_id=1, guild=guild)
            self.assertEqual(ar_direct._get_role_ids(), [202])
            self.assertFalse(ar_direct.backfill_all_btn.disabled)

            ar_empty = roles_cog.AutoRoleConfigView()
            ar_empty._restore_from_message(SimpleNamespace(guild=guild, message=None))
            self.assertIs(ar_empty.guild, guild)
            self.assertEqual(ar_empty._get_role_ids(), [202])
            self.assertEqual(ar_empty.backfill_all_btn.label, "👥 무역할 멤버 지급")

            # BulkRoleManageView restores role and scope from message embed/V2 text
            bm_msg = SimpleNamespace(
                content="",
                embeds=[discord.Embed(
                    title="👥 [복원테스트서버] 역할 전체 지급 / 전체 제거",
                    description=(
                        "• **적용 대상 범위:** **🤖 봇만**\n"
                        "🎯 **선택된 역할:** <@&202> (`정회원`)"
                    ),
                )],
                components=[],
            )
            bm_view = roles_cog.BulkRoleManageView()
            bm_view._restore_from_message(SimpleNamespace(guild=guild, message=bm_msg))
            self.assertEqual(bm_view.selected_role_id, 202)
            self.assertEqual(bm_view.target_scope, "bots")
            self.assertFalse(bm_view.bulk_add_btn.disabled)

            # BulkRoleConfirmView restores action, scope, and role from message embed/V2 text
            bc_msg = SimpleNamespace(
                content="",
                embeds=[discord.Embed(
                    title="🗑️ 역할 전체 제거 실행 전 확인",
                    description=(
                        "• **선택 역할:** <@&202>\n"
                        "• **적용 대상:** 🌐 전체 멤버 (봇 포함)"
                    ),
                )],
                components=[],
            )
            bc_view = roles_cog.BulkRoleConfirmView()
            bc_view._restore_from_message(SimpleNamespace(guild=guild, message=bc_msg))
            self.assertEqual(bc_view.action, "remove")
            self.assertEqual(bc_view.target_scope, "all")
            self.assertIs(bc_view.role, role_target)

            # ReactionRoleListView restores page from V2 Container -> ActionRow button
            v2_row = SimpleNamespace(
                type=discord.ComponentType.action_row,
                children=[SimpleNamespace(type=discord.ComponentType.button, custom_id="norosi:RRoleList:page_indicator", label="📄 2 / 3")],
            )
            v2_container = SimpleNamespace(type=discord.ComponentType.container, children=[v2_row])
            rr_msg = SimpleNamespace(content="", embeds=[], components=[v2_container])
            rr_view = roles_cog.ReactionRoleListView()
            rr_view._restore_from_message(SimpleNamespace(guild_id=6001, message=rr_msg))
            self.assertEqual(rr_view.guild_id, 6001)
            self.assertEqual(len(rr_view.entries), 12)
            self.assertEqual(rr_view.page, 1)

            # ReactionRoleStudioView restores guild
            st_view = roles_cog.ReactionRoleStudioView()
            st_view._restore_from_message(SimpleNamespace(guild=guild))
            self.assertIs(st_view.guild, guild)

    def test_parse_emoji_for_reaction_validation(self):
        guild_emoji = SimpleNamespace(id=123456789012345678, name="customfire")
        guild_emoji.__str__ = lambda self=guild_emoji: "<:customfire:123456789012345678>"
        guild = SimpleNamespace(emojis=[guild_emoji])

        for valid in ("📢", "❤️", "❤", "1️⃣", "👍🏽", "🇺🇸", "<:test:123456789012345678>", "<a:anim:123456789012345678>", "123456789012345678", ":customfire:"):
            obj, disp, _eid = core.parse_emoji_for_reaction(valid, guild)
            self.assertIsNotNone(obj, f"Expected valid emoji: {valid!r}")
            self.assertTrue(disp, f"Expected display string for: {valid!r}")

        for invalid in ("", "공지", "not_an_emoji", ":unknown:", "123", "🔔 알림", "ABC"):
            obj, disp, eid = core.parse_emoji_for_reaction(invalid, guild)
            self.assertIsNone(obj, f"Expected invalid emoji rejected: {invalid!r}")
            self.assertEqual(disp, "")
            self.assertIsNone(eid)

    def test_match_payload_emoji_str_vs_variation_selector_and_custom(self):
        heart_entry = {"emoji": "❤️", "emoji_name": "❤️", "emoji_id": None}
        custom_entry = {"emoji": "<:heart:555555555555555555>", "emoji_name": "heart", "emoji_id": 555555555555555555}
        unicode_fire = {"emoji": "🔥", "emoji_name": "fire", "emoji_id": None}

        # Variation selector normalization & plain str support
        self.assertTrue(core.match_payload_emoji("❤", heart_entry))
        self.assertTrue(core.match_payload_emoji("❤️", heart_entry))
        self.assertTrue(core.match_payload_emoji(discord.PartialEmoji(name="❤"), heart_entry))
        self.assertFalse(core.match_payload_emoji("❤", custom_entry))

        # Custom vs Unicode never collide even with same name
        self.assertFalse(core.match_payload_emoji(discord.PartialEmoji(name="fire", id=999999999999999999), unicode_fire))
        self.assertTrue(core.match_payload_emoji(discord.PartialEmoji(name="other_name", id=555555555555555555), custom_entry))
        self.assertFalse(core.match_payload_emoji(discord.PartialEmoji(name="heart", id=111111111111111111), custom_entry))

    async def test_persistent_role_button_and_reaction_add_unique_mode_order_and_http_error(self):
        role_bot_top = _FakeRole(99, "BotTop", 50)
        role_a = _FakeRole(11, "A", 5)
        role_b = _FakeRole(12, "B", 6)

        ops: list[tuple[str, list[int]]] = []

        class _Member:
            def __init__(self, roles):
                self.id = 321
                self.bot = False
                self.roles = list(roles)

            async def add_roles(self, *to_add, reason=None):
                ops.append(("add", [r.id for r in to_add]))
                for r in to_add:
                    if r not in self.roles:
                        self.roles.append(r)

            async def remove_roles(self, *to_rem, reason=None):
                ops.append(("remove", [r.id for r in to_rem]))
                for r in to_rem:
                    if r in self.roles:
                        self.roles.remove(r)

        bot_me = SimpleNamespace(
            id=999,
            top_role=role_bot_top,
            guild_permissions=discord.Permissions(manage_roles=True),
        )
        member = _Member([role_a])
        # Force isinstance(interaction.user, discord.Member) check using discord.Member spec wrapper
        member_mock = MagicMock(spec=discord.Member)
        member_mock.id = member.id
        member_mock.bot = False
        member_mock.roles = member.roles
        member_mock.add_roles = AsyncMock(side_effect=member.add_roles)
        member_mock.remove_roles = AsyncMock(side_effect=member.remove_roles)

        removed_reactions: list[str] = []

        class _OrigMsg:
            def __init__(self):
                self.reactions = [SimpleNamespace(emoji="❤")]

            async def remove_reaction(self, emoji, _user):
                removed_reactions.append(emoji)

        fake_ch = SimpleNamespace(fetch_message=AsyncMock(return_value=_OrigMsg()))
        guild = SimpleNamespace(
            id=7001,
            me=bot_me,
            get_role=lambda rid: {11: role_a, 12: role_b}.get(int(rid)),
            get_member=lambda uid: bot_me if uid == 999 else member_mock,
            get_channel=lambda cid: fake_ch if cid == 55 else None,
        )
        db = {
            "reaction_roles": {
                "8001": {
                    "guild_id": 7001,
                    "channel_id": 55,
                    "mode": "unique",
                    "roles": [
                        {"role_id": 11, "role_name": "A", "emoji": "❤️", "emoji_name": "❤️", "emoji_id": None},
                        {"role_id": 12, "role_name": "B", "emoji": "🔥", "emoji_name": "🔥", "emoji_id": None},
                    ],
                }
            }
        }

        with (
            patch.object(core, "get_cached_data_ro", return_value=db),
            patch.object(core, "is_guild_feature_enabled", return_value=True),
            patch.object(core, "safe_defer", new=AsyncMock()),
            patch.object(core, "safe_send_response", new=AsyncMock()) as mock_send,
        ):
            # 1) PersistentRoleButton unique mode adds B BEFORE removing A
            btn = roles_cog.PersistentRoleButton(role_id=12, label="B")
            inter = SimpleNamespace(
                guild=guild,
                user=member_mock,
                message=SimpleNamespace(id=8001),
                client=SimpleNamespace(user=SimpleNamespace(id=999)),
                response=SimpleNamespace(is_done=lambda: False),
            )
            await btn.callback(inter)
            self.assertEqual(ops, [("add", [12]), ("remove", [11])])

            # 2) PersistentRoleButton catches HTTPException gracefully
            ops.clear()
            err_resp = SimpleNamespace(status=500, reason="Server Error")
            member_mock.add_roles = AsyncMock(side_effect=discord.HTTPException(err_resp, "boom"))
            member_mock.roles.remove(role_b)
            await btn.callback(inter)
            self.assertTrue(mock_send.called)

            # 3) on_raw_reaction_add unique mode adds B BEFORE removing A and removes str Unicode reaction
            ops.clear()
            member_mock.roles[:] = [role_a]
            member_mock.add_roles = AsyncMock(side_effect=member.add_roles)
            cog = roles_cog.Roles(SimpleNamespace(user=SimpleNamespace(id=999), get_guild=lambda gid: guild))
            payload_add = SimpleNamespace(
                user_id=321,
                guild_id=7001,
                channel_id=55,
                message_id=8001,
                emoji=discord.PartialEmoji(name="🔥"),
                member=member_mock,
            )
            await cog.on_raw_reaction_add(payload_add)
            self.assertEqual(ops, [("add", [12]), ("remove", [11])])
            self.assertEqual(removed_reactions, ["❤"])

            # 4) on_raw_reaction_remove skips removal when bot lacks assignability
            ops.clear()
            bot_me_no_perm = SimpleNamespace(
                id=999,
                top_role=role_bot_top,
                guild_permissions=discord.Permissions.none(),
            )
            guild.me = bot_me_no_perm
            payload_rem = SimpleNamespace(
                user_id=321,
                guild_id=7001,
                channel_id=55,
                message_id=8001,
                emoji=discord.PartialEmoji(name="🔥"),
            )
            await cog.on_raw_reaction_remove(payload_rem)
            self.assertEqual(ops, [])

    async def test_attach_modal_and_builder_preserve_parent_and_publish_via_send_v2(self):
        role_bot_top = _FakeRole(99, "BotTop", 50)
        role_admin_top = _FakeRole(98, "AdminTop", 40, permissions=discord.Permissions(administrator=True))
        role_target = _FakeRole(10, "알림", 5)
        bot_me = SimpleNamespace(
            id=999,
            top_role=role_bot_top,
            guild_permissions=discord.Permissions(manage_roles=True),
        )
        perms_missing = SimpleNamespace(send_messages=False, add_reactions=True, embed_links=True)
        perms_ok = SimpleNamespace(send_messages=True, add_reactions=True, embed_links=True)
        target_ch = MagicMock(spec=discord.TextChannel)
        target_ch.id = 333
        target_ch.mention = "<#333>"
        target_ch.permissions_for = MagicMock(return_value=perms_missing)
        guild = SimpleNamespace(
            id=8001,
            name="발행테스트서버",
            owner_id=777,
            me=bot_me,
            icon=None,
            emojis=[],
            get_role=lambda rid: role_target if int(rid) == 10 else None,
            get_channel=lambda cid: target_ch if int(cid) == 333 else None,
            get_member=lambda uid: bot_me if uid == 999 else None,
        )
        admin_user = MagicMock(spec=discord.Member)
        admin_user.id = 777
        admin_user.top_role = role_admin_top
        admin_user.guild_permissions = discord.Permissions(administrator=True, manage_roles=True)
        admin_user.guild = guild
        guild.owner = admin_user

        studio = roles_cog.ReactionRoleStudioView(guild, admin_user)
        builder = roles_cog.ReactionRoleBuilderView(studio, "테스트", "설명", "multiple")
        builder.target_channel = target_ch
        builder.roles_list.append({
            "emoji": "📢",
            "emoji_name": "📢",
            "emoji_id": None,
            "button_emoji": "📢",
            "button_label": "알림",
            "style": "primary",
            "role_id": role_target.id,
            "role_name": role_target.name,
            "description": "",
        })
        inter = SimpleNamespace(
            guild=guild,
            channel=target_ch,
            channel_id=333,
            user=admin_user,
            client=SimpleNamespace(user=SimpleNamespace(id=999)),
            response=SimpleNamespace(is_done=lambda: False),
        )

        sent_msg = SimpleNamespace(id=9090, jump_url="https://discord.com/channels/8001/333/9090", add_reaction=AsyncMock())
        with (
            patch.object(core, "safe_defer", new=AsyncMock()),
            patch.object(core, "safe_send_response", new=AsyncMock()) as mock_send,
            patch.object(core, "safe_edit_response", new=AsyncMock()) as mock_edit,
            patch.object(core, "send_v2", new=AsyncMock(return_value=sent_msg)) as mock_send_v2,
            patch.object(roles_cog, "_save_rr_entry_locked"),
            patch.object(asyncio, "sleep", new=AsyncMock()),
        ):
            # Missing permissions notifies via safe_send_response, NOT safe_edit_response
            await builder.publish_btn.callback(inter)
            mock_send.assert_awaited()
            mock_edit.assert_not_awaited()

            # Valid permissions publishes via core.send_v2
            target_ch.permissions_for = MagicMock(return_value=perms_ok)
            await builder.publish_btn.callback(inter)
            mock_send_v2.assert_awaited_once()

            # AttachExistingMessageModal replies via safe_send_response instead of overwriting Studio
            mock_send.reset_mock()
            mock_edit.reset_mock()
            attach_target = SimpleNamespace(jump_url="https://discord.com/channels/8001/333/444", add_reaction=AsyncMock())
            target_ch.fetch_message = AsyncMock(return_value=attach_target)
            modal = roles_cog.AttachExistingMessageModal(studio)
            modal.msg_link_or_id._value = "444"
            modal.attach_mode._value = "emoji"
            modal.r_emoji._value = "📢"
            modal.r_btn_label._value = "알림 버튼"
            with (
                patch.object(roles_cog.discord.ui.RoleSelect, "values", new_callable=PropertyMock, return_value=[role_target]),
                patch.object(core, "load_data", return_value={}),
                patch.object(core, "save_data"),
            ):
                await modal.on_submit(inter)
            mock_send.assert_awaited()
            mock_edit.assert_not_awaited()

    async def test_community_on_member_update_screening_grants_normal_auto_roles(self):
        role_everyone = _FakeRole(1, "@everyone", 0, is_default=True)
        role_auto = _FakeRole(10, "신입", 5)
        role_bot_top = _FakeRole(99, "BotTop", 50)
        bot_me = SimpleNamespace(
            id=999,
            top_role=role_bot_top,
            guild_permissions=discord.Permissions(manage_roles=True),
        )
        guild = SimpleNamespace(
            id=9001,
            me=bot_me,
            get_role=lambda rid: role_auto if int(rid) == 10 else None,
        )
        db = {
            "welcome_configs": {
                "9001": {
                    "auto_role_enabled": True,
                    "auto_role_ids": [10],
                    "auto_role_include_bots": False,
                    "auto_role_revoke_on_other_role": False,
                }
            }
        }
        cog = community_cog.CommunityCog(SimpleNamespace(user=SimpleNamespace(id=999)))
        before = SimpleNamespace(guild=guild, id=42, bot=False, pending=True, roles=[role_everyone])
        after = SimpleNamespace(
            guild=guild,
            id=42,
            bot=False,
            pending=False,
            roles=[role_everyone],
            add_roles=AsyncMock(),
        )
        with patch.object(core, "get_cached_data_ro", return_value=db):
            await cog.on_member_update(before, after)
        after.add_roles.assert_awaited_once_with(role_auto, reason="신규 멤버 입장 자동 역할 부여")

    async def test_single_auto_role_revoke_target_plan_runtime_ui_and_backfill(self):
        mem_db: dict = {}

        def _load():
            return copy.deepcopy(mem_db)

        def _save(d):
            mem_db.clear()
            mem_db.update(copy.deepcopy(d))

        role_everyone = _FakeRole(1, "@everyone", 0, is_default=True)
        role_bot_top = _FakeRole(99, "BotTop", 50)
        role_admin_top = _FakeRole(98, "AdminTop", 40, permissions=discord.Permissions(administrator=True))
        role_perm = _FakeRole(10, "기본멤버", 5)
        role_rev = _FakeRole(11, "신입", 6)
        role_other = _FakeRole(20, "정회원", 7)
        role_danger = _FakeRole(30, "권한역할", 8, permissions=discord.Permissions(manage_roles=True))

        role_map = {
            1: role_everyone,
            10: role_perm,
            11: role_rev,
            20: role_other,
            30: role_danger,
        }

        # 1) Pure planner checks with revoke_role_id set
        lookup = lambda rid: role_map.get(int(rid))
        # Permanent auto-role does NOT trigger revoking role_rev
        self.assertEqual(
            community_core.compute_auto_role_sync_plan(
                [role_everyone, role_perm, role_rev],
                [role_perm.id, role_rev.id],
                lookup,
                role_bot_top,
                revoke_role_id=role_rev.id,
            ),
            ("noop", []),
        )
        # Other role added -> ONLY role_rev is removed; role_perm stays
        self.assertEqual(
            community_core.compute_auto_role_sync_plan(
                [role_everyone, role_perm, role_rev, role_other],
                [role_perm.id, role_rev.id],
                lookup,
                role_bot_top,
                revoke_role_id=role_rev.id,
            ),
            ("remove", [role_rev]),
        )
        # Other role lost (only permanent role remains) -> ONLY role_rev is re-added
        self.assertEqual(
            community_core.compute_auto_role_sync_plan(
                [role_everyone, role_perm],
                [role_perm.id, role_rev.id],
                lookup,
                role_bot_top,
                revoke_role_id=role_rev.id,
            ),
            ("add", [role_rev]),
        )
        # Completely roleless -> ONLY role_rev is re-added by sync plan
        self.assertEqual(
            community_core.compute_auto_role_sync_plan(
                [role_everyone],
                [role_perm.id, role_rev.id],
                lookup,
                role_bot_top,
                revoke_role_id=role_rev.id,
            ),
            ("add", [role_rev]),
        )
        # Holding only role_rev (no role_perm) -> noop
        self.assertEqual(
            community_core.compute_auto_role_sync_plan(
                [role_everyone, role_rev],
                [role_perm.id, role_rev.id],
                lookup,
                role_bot_top,
                revoke_role_id=role_rev.id,
            ),
            ("noop", []),
        )

        # 2) Runtime CommunityCog checks + role delete cleanup
        class _MutableMember:
            def __init__(self, uid: int, name: str, roles: list, *, bot: bool = False):
                self.id = uid
                self.name = name
                self.display_name = name
                self.bot = bot
                self.pending = False
                self.roles = list(roles)
                self.top_role = roles[-1]
                self.guild_permissions = discord.Permissions.none()
                self.guild = None
                self.add_calls: list[list] = []
                self.remove_calls: list[list] = []

            async def add_roles(self, *to_add, reason=None):
                self.add_calls.append(list(to_add))
                for r in to_add:
                    if r not in self.roles:
                        self.roles.append(r)

            async def remove_roles(self, *to_rem, reason=None):
                self.remove_calls.append(list(to_rem))
                for r in to_rem:
                    if r in self.roles:
                        self.roles.remove(r)

        bot_me = SimpleNamespace(
            id=999,
            top_role=role_bot_top,
            guild_permissions=discord.Permissions(manage_roles=True),
        )
        m_roleless = _MutableMember(1, "무역할", [role_everyone])
        m_has_other = _MutableMember(2, "정회원", [role_everyone, role_other])
        guild = SimpleNamespace(
            id=9101,
            name="단일회수서버",
            owner_id=777,
            me=bot_me,
            members=[m_roleless, m_has_other],
            chunked=True,
            get_member=lambda uid: bot_me if uid == 999 else None,
            get_role=lookup,
        )
        m_roleless.guild = guild
        m_has_other.guild = guild

        admin_user = MagicMock(spec=discord.Member)
        admin_user.id = 777
        admin_user.top_role = role_admin_top
        admin_user.guild_permissions = discord.Permissions(administrator=True, manage_roles=True)
        admin_user.guild = guild
        guild.owner = admin_user

        with (
            patch.object(core, "load_data", side_effect=_load),
            patch.object(core, "save_data", side_effect=_save),
            patch.object(core, "get_cached_data_ro", side_effect=_load),
            patch.object(core, "safe_defer", new=AsyncMock()),
            patch.object(core, "safe_edit_response", new=AsyncMock()),
            patch.object(core, "safe_send_response", new=AsyncMock()) as mock_send,
        ):
            # Zero-arg AutoRoleConfigView serializes cleanly with AutoRoleRevokeTargetSelect on row=4
            empty_view = roles_cog.AutoRoleConfigView()
            self.assertTrue(empty_view.to_components())
            rev_sel_items = [c for c in empty_view.children if isinstance(c, roles_cog.AutoRoleRevokeTargetSelect)]
            self.assertEqual(len(rev_sel_items), 1)
            self.assertEqual(rev_sel_items[0].row, 4)

            d = core.load_data()
            cfg = community_core.get_welcome_config(d, guild.id)
            cfg["auto_role_enabled"] = True
            cfg["auto_role_ids"] = [role_perm.id]
            cfg["auto_role_revoke_on_other_role"] = False
            community_core.save_welcome_config(d, guild.id, cfg)
            core.save_data(d)

            ar_view = roles_cog.AutoRoleConfigView(admin_user.id, guild, cfg)
            rev_sel = [c for c in ar_view.children if isinstance(c, roles_cog.AutoRoleRevokeTargetSelect)][0]
            inter = SimpleNamespace(
                guild=guild,
                user=admin_user,
                client=SimpleNamespace(user=SimpleNamespace(id=999)),
                response=SimpleNamespace(is_done=lambda: False),
            )

            # Dangerous role blocked
            with patch.object(roles_cog.discord.ui.RoleSelect, "values", new_callable=PropertyMock, return_value=[role_danger]):
                await rev_sel.callback(inter)
            self.assertIsNone(community_core.get_welcome_config(core.load_data(), guild.id)["auto_role_revoke_role_id"])
            self.assertTrue(mock_send.called)

            # Valid role designated -> enables revoke_on_other and auto-adds to auto_role_ids
            mock_send.reset_mock()
            with patch.object(roles_cog.discord.ui.RoleSelect, "values", new_callable=PropertyMock, return_value=[role_rev]):
                await rev_sel.callback(inter)
            saved_cfg = community_core.get_welcome_config(core.load_data(), guild.id)
            self.assertEqual(saved_cfg["auto_role_revoke_role_id"], role_rev.id)
            self.assertTrue(saved_cfg["auto_role_revoke_on_other_role"])
            self.assertEqual(saved_cfg["auto_role_ids"], [role_perm.id, role_rev.id])
            embed_desc = ar_view.build_embed().description
            self.assertIn(f"<@&{role_rev.id}> 역할만 회수", embed_desc)
            self.assertIn("타역할 시 회수 대상", embed_desc)

            # Runtime join & update checks
            comm_cog = community_cog.CommunityCog(SimpleNamespace(user=SimpleNamespace(id=999)))
            m_join_empty = _MutableMember(101, "신규무역할", [role_everyone])
            m_join_empty.guild = guild
            await comm_cog._apply_member_auto_roles(m_join_empty)
            self.assertIn(role_perm, m_join_empty.roles)
            self.assertIn(role_rev, m_join_empty.roles)

            m_join_other = _MutableMember(102, "신규타역할", [role_everyone, role_other])
            m_join_other.guild = guild
            await comm_cog._apply_member_auto_roles(m_join_other)
            self.assertIn(role_perm, m_join_other.roles)
            self.assertNotIn(role_rev, m_join_other.roles)

            # Gaining other role revokes ONLY role_rev (role_perm remains)
            m_gain_b = _MutableMember(103, "기존", [role_everyone, role_perm, role_rev])
            m_gain_a = _MutableMember(103, "기존", [role_everyone, role_perm, role_rev, role_other])
            m_gain_a.guild = guild
            await comm_cog.on_member_update(m_gain_b, m_gain_a)
            self.assertEqual(m_gain_a.remove_calls, [[role_rev]])
            self.assertIn(role_perm, m_gain_a.roles)
            self.assertNotIn(role_rev, m_gain_a.roles)

            # Losing other role re-assigns ONLY role_rev
            m_lose_b = _MutableMember(104, "회귀", [role_everyone, role_perm, role_other])
            m_lose_a = _MutableMember(104, "회귀", [role_everyone, role_perm])
            m_lose_a.guild = guild
            await comm_cog.on_member_update(m_lose_b, m_lose_a)
            self.assertEqual(m_lose_a.add_calls, [[role_rev]])
            self.assertIn(role_rev, m_lose_a.roles)

            # Backfill with roleless_only_ids={role_rev.id} gives both to roleless and ONLY role_perm to member with role_other
            inter_job = SimpleNamespace(
                guild=guild,
                user=admin_user,
                client=SimpleNamespace(user=SimpleNamespace(id=999)),
                response=SimpleNamespace(is_done=lambda: True),
                followup=SimpleNamespace(send=AsyncMock()),
            )
            res = await roles_cog._execute_bulk_role_job(
                inter_job,
                guild=guild,
                actor=admin_user,
                roles_list=[role_perm, role_rev],
                action="add",
                target_scope="humans",
                delay_sec=0.0,
                edit_original=False,
                only_roleless=True,
                roleless_only_ids={role_rev.id},
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["success"], 2)
            self.assertIn(role_perm, m_roleless.roles)
            self.assertIn(role_rev, m_roleless.roles)
            self.assertIn(role_perm, m_has_other.roles)
            self.assertNotIn(role_rev, m_has_other.roles)

            # Re-selecting same role toggles auto_role_revoke_role_id back to None
            with patch.object(roles_cog.discord.ui.RoleSelect, "values", new_callable=PropertyMock, return_value=[role_rev]):
                await rev_sel.callback(inter)
            self.assertIsNone(community_core.get_welcome_config(core.load_data(), guild.id)["auto_role_revoke_role_id"])

            # Deleting role_rev clears auto_role_revoke_role_id and removes it from auto_role_ids
            with patch.object(roles_cog.discord.ui.RoleSelect, "values", new_callable=PropertyMock, return_value=[role_rev]):
                await rev_sel.callback(inter)
            self.assertEqual(community_core.get_welcome_config(core.load_data(), guild.id)["auto_role_revoke_role_id"], role_rev.id)
            deleted_role_evt = SimpleNamespace(id=role_rev.id, guild=guild)
            await comm_cog.on_guild_role_delete(deleted_role_evt)
            after_del_cfg = community_core.get_welcome_config(core.load_data(), guild.id)
            self.assertIsNone(after_del_cfg["auto_role_revoke_role_id"])
            self.assertNotIn(role_rev.id, after_del_cfg["auto_role_ids"])

    async def test_role_mapping_button_only_emoji_only_and_attach_existing_buttons(self):
        def _collect_btn_cids(nodes):
            out = set()
            for n in (nodes or []):
                if not isinstance(n, dict):
                    continue
                if n.get("type") == 2 and n.get("custom_id"):
                    out.add(str(n["custom_id"]))
                if isinstance(n.get("components"), list):
                    out.update(_collect_btn_cids(n["components"]))
                if isinstance(n.get("accessory"), dict):
                    out.update(_collect_btn_cids([n["accessory"]]))
            return out

        role_admin_top = _FakeRole(99, "AdminTop", 100)
        role_bot_top = _FakeRole(98, "BotTop", 90)
        role_a = _FakeRole(11, "공지알림", 10)
        role_b = _FakeRole(12, "게임알림", 10)
        role_c = _FakeRole(13, "이벤트알림", 10)
        roles_by_id = {11: role_a, 12: role_b, 13: role_c, 98: role_bot_top, 99: role_admin_top}

        perms_no_react = discord.Permissions(send_messages=True, embed_links=True, add_reactions=False)
        perms_with_react = discord.Permissions(send_messages=True, embed_links=True, add_reactions=True)
        target_ch = MagicMock(spec=discord.TextChannel)
        target_ch.id = 555
        target_ch.mention = "<#555>"
        target_ch.permissions_for = MagicMock(return_value=perms_no_react)

        bot_me = SimpleNamespace(
            id=999,
            top_role=role_bot_top,
            guild_permissions=discord.Permissions(manage_roles=True),
        )
        member_user = MagicMock(spec=discord.Member)
        member_user.id = 888
        member_user.bot = False
        member_user.roles = []
        member_user.add_roles = AsyncMock()
        member_user.remove_roles = AsyncMock()

        guild = SimpleNamespace(
            id=7007,
            name="버튼역할서버",
            icon=None,
            emojis=[],
            me=bot_me,
            get_role=lambda rid: roles_by_id.get(int(rid)),
            get_channel=lambda cid: target_ch if int(cid) == 555 else None,
            get_member=lambda uid: bot_me if uid == 999 else (member_user if uid == 888 else None),
        )
        admin_user = MagicMock(spec=discord.Member)
        admin_user.id = 777
        admin_user.top_role = role_admin_top
        admin_user.guild_permissions = discord.Permissions(administrator=True, manage_roles=True)
        admin_user.guild = guild
        guild.owner = admin_user

        fake_client = SimpleNamespace(user=SimpleNamespace(id=999), get_guild=lambda gid: guild if gid == 7007 else None, add_view=MagicMock())
        inter = SimpleNamespace(
            guild=guild,
            channel=target_ch,
            channel_id=555,
            user=admin_user,
            client=fake_client,
            response=SimpleNamespace(is_done=lambda: False),
        )

        db: dict = {}

        def _load():
            return db

        def _save(d):
            if d is not db:
                db.clear()
                db.update(d)

        studio = roles_cog.ReactionRoleStudioView(guild, admin_user)
        builder = roles_cog.ReactionRoleBuilderView(studio, "알림 설정", "버튼으로 선택", "multiple", trigger_mode="button")
        builder.target_channel = target_ch

        with (
            patch.object(core, "safe_defer", new=AsyncMock()),
            patch.object(core, "safe_send_response", new=AsyncMock()) as mock_send,
            patch.object(core, "safe_edit_response", new=AsyncMock()),
            patch.object(core, "load_data", side_effect=_load),
            patch.object(core, "get_cached_data_ro", side_effect=_load),
            patch.object(core, "save_data", side_effect=_save),
            patch.object(asyncio, "sleep", new=AsyncMock()),
        ):
            # 1) button-only builder accepts mapping with NO emoji
            add_modal = roles_cog.AddRoleMappingModal(builder)
            add_modal.m_btn_label._value = "공지 받기"
            add_modal.m_emoji._value = ""
            add_modal.m_desc._value = "중요 공지"
            with (
                patch.object(roles_cog.discord.ui.RoleSelect, "values", new_callable=PropertyMock, return_value=[role_a]),
                patch.object(roles_cog.discord.ui.Select, "values", new_callable=PropertyMock, return_value=["primary"]),
            ):
                await add_modal.on_submit(inter)
            self.assertEqual(len(builder.roles_list), 1)
            self.assertEqual(builder.roles_list[0]["emoji"], "")
            self.assertIn("버튼만", builder.build_builder_embed().description)
            self.assertIn("[공지 받기]", builder.build_builder_embed().fields[0].value)

            # Publish succeeds WITHOUT add_reactions permission and skips add_reaction
            sent_btn_panel = SimpleNamespace(
                id=10001,
                jump_url="https://discord.com/channels/7007/555/10001",
                add_reaction=AsyncMock(),
            )
            with patch.object(core, "send_v2", new=AsyncMock(return_value=sent_btn_panel)) as mock_send_v2:
                await builder.publish_btn.callback(inter)
            mock_send_v2.assert_awaited_once()
            pub_view = mock_send_v2.call_args.kwargs["view"]
            self.assertIsInstance(pub_view, roles_cog.ReactionRolePanelV2View)
            self.assertIn(f"rr_btn_{role_a.id}", _collect_btn_cids(pub_view.to_components()))
            sent_btn_panel.add_reaction.assert_not_awaited()
            self.assertEqual(db["reaction_roles"]["10001"]["trigger_mode"], "button")

            # on_raw_reaction_add ignores stray reactions on button-only panel
            rr_cog = roles_cog.Roles(fake_client)
            payload = SimpleNamespace(
                guild_id=7007,
                channel_id=555,
                message_id=10001,
                user_id=888,
                member=member_user,
                emoji=SimpleNamespace(id=None, name="📢"),
            )
            await rr_cog.on_raw_reaction_add(payload)
            member_user.add_roles.assert_not_awaited()

            # 2) toggle_trigger_btn cycles button -> both -> emoji -> button
            self.assertEqual(builder.trigger_mode, "button")
            await builder.toggle_trigger_btn.callback(inter)
            self.assertEqual(builder.trigger_mode, "both")
            self.assertEqual(builder.toggle_trigger_btn.label, "🔀 버튼+이모지")
            await builder.toggle_trigger_btn.callback(inter)
            self.assertEqual(builder.trigger_mode, "emoji")
            self.assertEqual(builder.toggle_trigger_btn.label, "😀 이모지만")
            await builder.toggle_trigger_btn.callback(inter)
            self.assertEqual(builder.trigger_mode, "button")
            self.assertEqual(builder.toggle_trigger_btn.label, "🔘 버튼만")

            # 3) emoji-only builder rejects empty emoji; with emoji publishes NO buttons and blocks button clicks
            emoji_builder = roles_cog.ReactionRoleBuilderView(studio, "이모지 전용", "반응 클릭", "multiple", trigger_mode="emoji")
            emoji_builder.target_channel = target_ch
            mock_send.reset_mock()
            add_no_emo = roles_cog.AddRoleMappingModal(emoji_builder)
            add_no_emo.m_btn_label._value = ""
            add_no_emo.m_emoji._value = ""
            add_no_emo.m_desc._value = ""
            with (
                patch.object(roles_cog.discord.ui.RoleSelect, "values", new_callable=PropertyMock, return_value=[role_a]),
                patch.object(roles_cog.discord.ui.Select, "values", new_callable=PropertyMock, return_value=["primary"]),
            ):
                await add_no_emo.on_submit(inter)
            self.assertEqual(len(emoji_builder.roles_list), 0)
            mock_send.assert_awaited()

            add_with_emo = roles_cog.AddRoleMappingModal(emoji_builder)
            add_with_emo.m_btn_label._value = ""
            add_with_emo.m_emoji._value = "📢"
            add_with_emo.m_desc._value = ""
            with (
                patch.object(roles_cog.discord.ui.RoleSelect, "values", new_callable=PropertyMock, return_value=[role_a]),
                patch.object(roles_cog.discord.ui.Select, "values", new_callable=PropertyMock, return_value=["primary"]),
            ):
                await add_with_emo.on_submit(inter)
            self.assertEqual(len(emoji_builder.roles_list), 1)
            target_ch.permissions_for = MagicMock(return_value=perms_with_react)
            sent_emo_panel = SimpleNamespace(
                id=10002,
                jump_url="https://discord.com/channels/7007/555/10002",
                add_reaction=AsyncMock(),
            )
            with patch.object(core, "send_v2", new=AsyncMock(return_value=sent_emo_panel)) as mock_send_v2:
                await emoji_builder.publish_btn.callback(inter)
            emo_view = mock_send_v2.call_args.kwargs["view"]
            self.assertEqual(_collect_btn_cids(emo_view.to_components()), set())
            sent_emo_panel.add_reaction.assert_awaited_once()
            self.assertEqual(db["reaction_roles"]["10002"]["trigger_mode"], "emoji")

            mock_send.reset_mock()
            btn_probe = roles_cog.PersistentRoleButton(role_id=role_a.id, label="공지")
            inter_btn = SimpleNamespace(
                guild=guild,
                user=member_user,
                client=fake_client,
                message=SimpleNamespace(id=10002),
                response=SimpleNamespace(is_done=lambda: False),
            )
            await btn_probe.callback(inter_btn)
            self.assertIn("이모지 전용", mock_send.call_args.args[1])

            # 4) AttachExistingMessageModal (button, no emoji) edits existing bot V2 panel in-place using real MessageFlags
            bot_v2_msg = SimpleNamespace(
                id=10001,
                author=SimpleNamespace(id=999),
                flags=discord.MessageFlags(components_v2=True),
                content="",
                embeds=[],
                components=[SimpleNamespace(type=discord.ComponentType.container)],
                jump_url="https://discord.com/channels/7007/555/10001",
                edit=AsyncMock(),
                add_reaction=AsyncMock(),
            )
            target_ch.fetch_message = AsyncMock(return_value=bot_v2_msg)
            attach_bot = roles_cog.AttachExistingMessageModal(studio)
            attach_bot.msg_link_or_id._value = "10001"
            attach_bot.attach_mode._value = "button"
            attach_bot.r_btn_label._value = "게임 받기"
            attach_bot.r_emoji._value = ""
            with patch.object(roles_cog.discord.ui.RoleSelect, "values", new_callable=PropertyMock, return_value=[role_b]):
                await attach_bot.on_submit(inter)
            bot_v2_msg.edit.assert_awaited_once()
            edited_v2 = bot_v2_msg.edit.call_args.kwargs["view"]
            self.assertIsInstance(edited_v2, roles_cog.ReactionRolePanelV2View)
            edited_txt = core.extract_message_text(SimpleNamespace(embeds=[], components=edited_v2.to_components()))
            self.assertIn("알림 설정", edited_txt)
            self.assertIn("버튼으로 선택", edited_txt)
            cids_after = _collect_btn_cids(edited_v2.to_components())
            self.assertIn(f"rr_btn_{role_a.id}", cids_after)
            self.assertIn(f"rr_btn_{role_b.id}", cids_after)
            bot_v2_msg.add_reaction.assert_not_awaited()
            self.assertEqual(len(db["reaction_roles"]["10001"]["roles"]), 2)

            # 4b) Damaged V2 panel recovery: bot V2 message missing container + already-bound role restores full panel UI
            damaged_v2_msg = SimpleNamespace(
                id=10001,
                author=SimpleNamespace(id=999),
                flags=discord.MessageFlags(components_v2=True),
                content="",
                embeds=[],
                components=[],
                jump_url="https://discord.com/channels/7007/555/10001",
                edit=AsyncMock(),
                add_reaction=AsyncMock(),
            )
            target_ch.fetch_message = AsyncMock(return_value=damaged_v2_msg)
            attach_repair = roles_cog.AttachExistingMessageModal(studio)
            attach_repair.msg_link_or_id._value = "10001"
            attach_repair.attach_mode._value = "button"
            attach_repair.r_btn_label._value = ""
            attach_repair.r_emoji._value = ""
            with patch.object(roles_cog.discord.ui.RoleSelect, "values", new_callable=PropertyMock, return_value=[role_a]):
                await attach_repair.on_submit(inter)
            damaged_v2_msg.edit.assert_awaited_once()
            repaired_v2 = damaged_v2_msg.edit.call_args.kwargs["view"]
            self.assertIsInstance(repaired_v2, roles_cog.ReactionRolePanelV2View)
            repaired_txt = core.extract_message_text(SimpleNamespace(embeds=[], components=repaired_v2.to_components()))
            self.assertIn("알림 설정", repaired_txt)
            self.assertIn("버튼으로 선택", repaired_txt)
            repaired_cids = _collect_btn_cids(repaired_v2.to_components())
            self.assertIn(f"rr_btn_{role_a.id}", repaired_cids)
            self.assertIn(f"rr_btn_{role_b.id}", repaired_cids)
            self.assertEqual(len(db["reaction_roles"]["10001"]["roles"]), 2)

            # 4c) Unregistered bot V2 message is NOT overwritten; attaches reply button panel instead
            unreg_bot_v2_msg = SimpleNamespace(
                id=30001,
                author=SimpleNamespace(id=999),
                flags=discord.MessageFlags(components_v2=True),
                content="",
                embeds=[],
                components=[SimpleNamespace(type=discord.ComponentType.container)],
                jump_url="https://discord.com/channels/7007/555/30001",
                edit=AsyncMock(),
                add_reaction=AsyncMock(),
            )
            unreg_reply_msg = SimpleNamespace(
                id=30099,
                jump_url="https://discord.com/channels/7007/555/30099",
                edit=AsyncMock(),
            )
            target_ch.fetch_message = AsyncMock(return_value=unreg_bot_v2_msg)
            attach_unreg = roles_cog.AttachExistingMessageModal(studio)
            attach_unreg.msg_link_or_id._value = "30001"
            attach_unreg.attach_mode._value = "button"
            attach_unreg.r_btn_label._value = "안내 버튼"
            attach_unreg.r_emoji._value = ""
            with (
                patch.object(roles_cog.discord.ui.RoleSelect, "values", new_callable=PropertyMock, return_value=[role_a]),
                patch.object(core, "send_v2", new=AsyncMock(return_value=unreg_reply_msg)) as mock_unreg_reply,
            ):
                await attach_unreg.on_submit(inter)
            unreg_bot_v2_msg.edit.assert_not_awaited()
            mock_unreg_reply.assert_awaited_once()
            self.assertIs(mock_unreg_reply.call_args.kwargs.get("reference"), unreg_bot_v2_msg)

            # 5) AttachExistingMessageModal (button, no emoji) on human message creates reply panel, then reuses it
            human_msg = SimpleNamespace(
                id=20001,
                author=SimpleNamespace(id=12345),
                flags=discord.MessageFlags(),
                jump_url="https://discord.com/channels/7007/555/20001",
                edit=AsyncMock(),
                add_reaction=AsyncMock(),
            )
            reply_panel_msg = SimpleNamespace(
                id=20099,
                jump_url="https://discord.com/channels/7007/555/20099",
                edit=AsyncMock(),
            )

            async def _fetch_msg(mid):
                if int(mid) == 20001:
                    return human_msg
                if int(mid) == 20099:
                    return reply_panel_msg
                raise AssertionError(f"unexpected mid {mid}")

            target_ch.fetch_message = AsyncMock(side_effect=_fetch_msg)
            attach_h1 = roles_cog.AttachExistingMessageModal(studio)
            attach_h1.msg_link_or_id._value = "20001"
            attach_h1.attach_mode._value = "button"
            attach_h1.r_btn_label._value = "공지 버튼"
            attach_h1.r_emoji._value = ""
            with (
                patch.object(roles_cog.discord.ui.RoleSelect, "values", new_callable=PropertyMock, return_value=[role_a]),
                patch.object(core, "send_v2", new=AsyncMock(return_value=reply_panel_msg)) as mock_reply_send,
            ):
                await attach_h1.on_submit(inter)
            mock_reply_send.assert_awaited_once()
            self.assertIs(mock_reply_send.call_args.kwargs.get("reference"), human_msg)
            self.assertFalse(mock_reply_send.call_args.kwargs.get("mention_author"))
            self.assertEqual(db["reaction_roles"]["20099"]["source_message_id"], 20001)
            self.assertEqual(db["reaction_roles"]["20099"]["trigger_mode"], "button")

            # Attach 2nd button to SAME human message -> edits reply panel in-place (no duplicate reply!)
            attach_h2 = roles_cog.AttachExistingMessageModal(studio)
            attach_h2.msg_link_or_id._value = "20001"
            attach_h2.attach_mode._value = "button"
            attach_h2.r_btn_label._value = "이벤트 버튼"
            attach_h2.r_emoji._value = ""
            with (
                patch.object(roles_cog.discord.ui.RoleSelect, "values", new_callable=PropertyMock, return_value=[role_c]),
                patch.object(core, "send_v2", new=AsyncMock()) as mock_reply_send2,
            ):
                await attach_h2.on_submit(inter)
            mock_reply_send2.assert_not_awaited()
            reply_panel_msg.edit.assert_awaited_once()
            reused_cids = _collect_btn_cids(reply_panel_msg.edit.call_args.kwargs["view"].to_components())
            self.assertIn(f"rr_btn_{role_a.id}", reused_cids)
            self.assertIn(f"rr_btn_{role_c.id}", reused_cids)
            self.assertEqual(len(db["reaction_roles"]["20099"]["roles"]), 2)


if __name__ == "__main__":
    unittest.main()
