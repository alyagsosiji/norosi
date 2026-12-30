"""
cogs/routine.py — 통합 일일 루틴 · 주간 미션 · 크리스탈⇄골드 환전소 ·
파트너 농장 시너지 · 통합 수집품 쇼케이스 · 즉석 미니 대전(주사위/초성퀴즈) UI Cog
"""

from __future__ import annotations

import asyncio
import datetime
import random
from typing import Any, Dict, Optional, Tuple

import discord
from discord.ext import commands

import core
import economy_core
import fishing_core
import life_core
import routine_core


def _progress_bar(done: int, total: int, width: int = 8) -> str:
    if total <= 0:
        return "⬜" * width + " 0%"
    ratio = max(0.0, min(1.0, done / total))
    filled = int(round(ratio * width))
    pct = int(round(ratio * 100))
    return ("🟩" * filled) + ("⬜" * (width - filled)) + f" **{pct}%**"


# ==========================================
# 1. ☀️ 오늘의 일일 루틴 통합 허브
# ==========================================
class DailyRoutineHubView(core.SafeView):
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_overflow_menus = (
        {
            'row': 0,
            'groups': (
                ('🧭 생활·미션 이동', ('btn_farm', 'btn_quest', 'btn_weekly', 'btn_weekly_lottery', 'btn_exchange', 'btn_todo', 'btn_partner_water', 'btn_showcase', 'btn_notify_prefs')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'btn_farm': '내 개인 농장 화면으로 이동합니다.',
        'btn_quest': '오늘의 낚시 의뢰를 확인합니다.',
        'btn_weekly': '주간 미션 현황을 엽니다.',
        'btn_weekly_lottery': '주간 무료 추첨 스튜디오를 엽니다.',
        'btn_exchange': '재화 환전소로 이동합니다.',
        'btn_todo': '오늘 목표 체크리스트를 엽니다.',
        'btn_partner_water': '파트너 농장에 물을 줍니다.',
        'btn_showcase': '내 쇼케이스 화면을 엽니다.',
        'btn_notify_prefs': '개인 알림 설정을 엽니다.',
    }
    _v2_hero_cta = ("btn_bulk_claim", "btn_attend")
    def __init__(
        self,
        bot: Optional[commands.Bot] = None,
        user: Optional[discord.abc.User] = None,
        guild_id: int = 0,
        status: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(timeout=300)
        self.bot = bot
        self.user = user
        self.guild_id = int(guild_id or 0)
        self.status_msg = ""
        if status is not None:
            self.status = status
        elif user is None:
            self.status = {
                "today": core.get_today_str(),
                "user_name": "유저",
                "crystals": 0,
                "gold": 0,
                "items": [],
                "completed_cnt": 0,
                "total_cnt": 0,
                "bonus_claimed": False,
                "bonus_eligible": False,
                "partner_id": None,
                "partner_watered": False,
            }
        else:
            self.status = routine_core.get_daily_routine_status(
                self.guild_id,
                user.id,
                user.display_name,
            )

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not self.guild_id and interaction.guild_id:
            self.guild_id = interaction.guild_id
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인의 일일 루틴 보드만 조작할 수 있습니다.", ephemeral=True)
            return False
        if not self.user:
            self.user = interaction.user
        return True

    async def reload(self):
        uid = self.user.id if self.user else 0
        uname = self.user.display_name if self.user else "유저"
        self.status = await asyncio.to_thread(routine_core.get_daily_routine_status, self.guild_id, uid, uname)

    def build_embed(self) -> discord.Embed:
        st = self.status
        done_cnt = st["completed_cnt"]
        tot_cnt = st["total_cnt"]
        bar = _progress_bar(done_cnt, tot_cnt, 8)

        lines = []
        for it in st["items"]:
            icon = "✅" if it["done"] else ("🎁" if it.get("claimable") else "⬜")
            lines.append(f"{icon} {it['emoji']} **{it['name']}**\n└ {it['detail']}")

        if st["bonus_claimed"]:
            bonus_line = f"🏆 **일일 완주 보너스 (`{routine_core.DAILY_ROUTINE_MIN_COMPLETE}개+`):** ✅ 오늘 수령 완료!"
        elif st["bonus_eligible"]:
            bonus_line = (
                f"🎁 **일일 완주 보너스 수령 가능!** "
                f"(`+{routine_core.DAILY_ROUTINE_BONUS_CRYSTALS}💎` · `+{routine_core.DAILY_ROUTINE_BONUS_GOLD}🪙`)"
            )
        else:
            rem = max(0, routine_core.DAILY_ROUTINE_MIN_COMPLETE - done_cnt)
            bonus_line = (
                f"⏳ **일일 완주 보너스:** `{rem}개` 더 완료 시 "
                f"`+{routine_core.DAILY_ROUTINE_BONUS_CRYSTALS}💎` + `+{routine_core.DAILY_ROUTINE_BONUS_GOLD}🪙`"
            )

        banner = f"\n> {self.status_msg}\n" if self.status_msg else ""

        embed = discord.Embed(
            title=f"☀️ {st['user_name']}님의 오늘의 일일 루틴 ({st['today']})",
            description=(
                f"• **보유 재화:** 💎 **`{st['crystals']:,}`**  ·  🪙 **`{st['gold']:,}`**\n"
                f"• **오늘 진행률:** `{done_cnt}/{tot_cnt}`  {bar}\n"
                f"• {bonus_line}"
                f"{banner}\n\n"
                + "\n".join(lines)
            )[:4096],
            color=0xF59E0B if done_cnt < routine_core.DAILY_ROUTINE_MIN_COMPLETE else 0x10B981,
            timestamp=datetime.datetime.now(core.KST),
        )
        return embed

    @discord.ui.button(label="🎁 일괄수령", style=discord.ButtonStyle.success, row=0)
    async def btn_bulk_claim(self, interaction: discord.Interaction, button: discord.ui.Button):
        lock = self.get_action_lock()
        if lock.locked():
            await core.safe_send_response(interaction, "⏳ 일괄 수령을 처리 중입니다. 잠시만 기다려 주세요.", ephemeral=True)
            return
        async with lock:
            await core.safe_defer(interaction)
            ok, logs = await asyncio.to_thread(
                routine_core.bulk_claim_daily_rewards,
                self.guild_id,
                interaction.user.id,
                interaction.user.display_name,
            )
            self.status_msg = " / ".join(logs[:2]) if ok else logs[0]
            await self.reload()
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
            await interaction.followup.send("\n".join(logs), ephemeral=True)

    @discord.ui.button(label="📅 출석체크", style=discord.ButtonStyle.primary, row=0)
    async def btn_attend(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        from cogs import dday
        embed, file, view = await dday.execute_and_build_attendance_response(interaction, self.bot or interaction.client)
        await self.reload()
        try:
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        except Exception:
            pass
        if file:
            await core.send_v2(interaction.followup, embed=embed, file=file, view=view, wait=True)
        else:
            await core.send_v2(interaction.followup, embed=embed, view=view, wait=True)

    @discord.ui.button(label="🎟️ 주간추첨", style=discord.ButtonStyle.success, row=3)
    async def btn_weekly_lottery(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        from cogs import economy
        import economy_core
        ov = await asyncio.to_thread(economy_core.get_lottery_overview, interaction.user.id)
        v = economy.LotteryStudioView(interaction.user, self.guild_id, overview=ov)
        await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)

    @discord.ui.button(label="🌾 내 농장", style=discord.ButtonStyle.secondary, row=1)
    async def btn_farm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        from cogs import life
        ov = await asyncio.to_thread(life_core.get_life_overview, self.guild_id, interaction.user.id, interaction.user.display_name)
        v = life.FarmView(interaction.user, self.guild_id, overview=ov)
        msg = await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)
        v.message = msg

    @discord.ui.button(label="🎣 낚시의뢰", style=discord.ButtonStyle.secondary, row=1)
    async def btn_quest(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        from cogs import fishing
        summary = await asyncio.to_thread(fishing_core.get_user_fishing_summary, self.guild_id, interaction.user.id, interaction.user.display_name)
        v = fishing.FishingQuestView(interaction.user, self.guild_id, summary=summary)
        await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)

    @discord.ui.button(label="🎯 주간미션", style=discord.ButtonStyle.primary, row=1)
    async def btn_weekly(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        st = await asyncio.to_thread(
            routine_core.get_weekly_mission_status, self.guild_id, interaction.user.id, interaction.user.display_name
        )
        v = WeeklyMissionView(interaction.user, self.guild_id, state=st)
        await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)

    @discord.ui.button(label="💱 환전소", style=discord.ButtonStyle.primary, row=2)
    async def btn_exchange(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        st = await asyncio.to_thread(
            routine_core.get_exchange_state, self.guild_id, interaction.user.id, interaction.user.display_name
        )
        v = CurrencyExchangeView(interaction.user, self.guild_id, state=st)
        await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)

    @discord.ui.button(label="🌱 오늘목표", style=discord.ButtonStyle.secondary, row=2)
    async def btn_todo(self, interaction: discord.Interaction, button: discord.ui.Button):
        gid = self.guild_id or (interaction.guild_id or 0)
        if gid and not core.is_guild_feature_enabled(gid, "feat_todo_grass"):
            await core.safe_send_response(
                interaction,
                "⛔ 이 서버에서 **오늘목표 & 은하수잔디** 기능이 비활성화되어 있습니다.",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction)
        from cogs import dday

        def _ensure_todo(fresh: dict) -> dict:
            profile = core.ensure_user_profile(fresh, interaction.user.id, interaction.user.display_name)
            core.ensure_user_todo_today(profile)
            return profile

        profile = await core.async_mutate_data(_ensure_todo)
        v = dday.TodoTrackerView(interaction.user, profile)
        await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)

    @discord.ui.button(label="💑 파트너물주기", style=discord.ButtonStyle.secondary, row=2)
    async def btn_partner_water(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        ok, msg = await asyncio.to_thread(
            routine_core.water_partner_farm, self.guild_id, interaction.user.id, interaction.user.display_name
        )
        self.status_msg = "💑 파트너 농장 물주기 완료!" if ok else msg
        await self.reload()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        await interaction.followup.send(msg, ephemeral=not ok)

    @discord.ui.button(label="🏆 쇼케이스", style=discord.ButtonStyle.secondary, row=3)
    async def btn_showcase(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        def _load_sc():
            sc = routine_core.build_showcase_data(self.guild_id, interaction.user.id, interaction.user.display_name)
            ach = economy_core.evaluate_user_achievements(core.get_cached_data_ro(), self.guild_id, interaction.user.id, interaction.user.display_name)
            return sc, ach
        sc, ach = await asyncio.to_thread(_load_sc)
        v = ShowcaseView(interaction.user, self.guild_id, sc=sc, ach=ach)
        await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)

    @discord.ui.button(label="🔔 알림", style=discord.ButtonStyle.secondary, row=3)
    async def btn_notify_prefs(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        from cogs import dday
        data = await asyncio.to_thread(core.load_data)
        prefs = core.get_user_personal_notify_prefs(data, interaction.user.id)
        nv = dday.PersonalNotifySettingsView(interaction.user, prefs=prefs)
        await core.send_v2(interaction.followup, embed=nv.build_embed(), view=nv, ephemeral=True)

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=0)
    async def btn_refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.status_msg = ""
        await self.reload()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


# ==========================================
# 2. 💱 크리스탈 ⇄ 낚시 골드 환전소
# ==========================================
class CurrencyExchangeView(core.SafeView):
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_overflow_menus = (
        {
            'row': 0,
            'groups': (
                ('🧭 바로가기', ('btn_goto_daily', 'btn_goto_weekly')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'btn_goto_daily': '일일 루틴 허브로 이동합니다.',
        'btn_goto_weekly': '주간 미션 화면으로 이동합니다.',
    }
    _v2_hero_cta = ("btn_g2c",)
    def __init__(
        self,
        user: Optional[discord.abc.User] = None,
        guild_id: int = 0,
        state: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(timeout=300)
        self.user = user
        self.guild_id = int(guild_id or 0)
        self.status_msg = ""
        if state is not None:
            self.state = state
        elif user is None:
            self.state = {
                "crystals": 0,
                "gold": 0,
                "g2c_used": 0,
                "c2g_used": 0,
                "limit": routine_core.EXCHANGE_DAILY_LIMIT,
            }
        else:
            self.state = routine_core.get_exchange_state(
                self.guild_id, user.id, user.display_name
            )

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not self.guild_id and interaction.guild_id:
            self.guild_id = interaction.guild_id
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인의 환전소 창만 조작할 수 있습니다.", ephemeral=True)
            return False
        if not self.user:
            self.user = interaction.user
        return True

    async def reload(self):
        uid = self.user.id if self.user else 0
        uname = self.user.display_name if self.user else "유저"
        self.state = await asyncio.to_thread(routine_core.get_exchange_state, self.guild_id, uid, uname)

    def build_embed(self) -> discord.Embed:
        st = self.state
        banner = f"\n> {self.status_msg}\n" if self.status_msg else ""
        embed = discord.Embed(
            title="💱 크리스탈 ⇄ 낚시 골드 일일 환전소",
            description=(
                f"• **현재 보유:** 💎 **`{st['crystals']:,}`**  ·  🪙 **`{st['gold']:,}`**\n\n"
                f"1️⃣ **골드 ➔ 크리스탈:** `{routine_core.EXCHANGE_GOLD_TO_CRYSTAL_COST:,}🪙` ➔ **`+{routine_core.EXCHANGE_GOLD_TO_CRYSTAL_GAIN:,}💎`**\n"
                f"   └ 오늘 사용: `{st['g2c_used']} / {st['limit']}회`\n"
                f"2️⃣ **크리스탈 ➔ 골드:** `{routine_core.EXCHANGE_CRYSTAL_TO_GOLD_COST:,}💎` ➔ **`+{routine_core.EXCHANGE_CRYSTAL_TO_GOLD_GAIN:,}🪙`**\n"
                f"   └ 오늘 사용: `{st['c2g_used']} / {st['limit']}회`"
                f"{banner}"
            ),
            color=0x38BDF8,
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.set_footer(text=f"기준일: {st['today']} (KST 자정 초기화)")
        return embed

    @discord.ui.button(label="🪙 500 → 💎 100", style=discord.ButtonStyle.success, row=0)
    async def btn_g2c(self, interaction: discord.Interaction, button: discord.ui.Button):
        lock = self.get_action_lock()
        if lock.locked():
            await core.safe_send_response(interaction, "⏳ 이전 환전 요청을 처리 중입니다. 잠시만 기다려 주세요.", ephemeral=True)
            return
        async with lock:
            await core.safe_defer(interaction)
            ok, msg = await asyncio.to_thread(
                routine_core.exchange_currency, self.guild_id, interaction.user.id, "gold_to_crystal", interaction.user.display_name
            )
            self.status_msg = msg
            await self.reload()
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
            if not ok:
                await interaction.followup.send(msg, ephemeral=True)

    @discord.ui.button(label="💎 100 → 🪙 450", style=discord.ButtonStyle.primary, row=0)
    async def btn_c2g(self, interaction: discord.Interaction, button: discord.ui.Button):
        lock = self.get_action_lock()
        if lock.locked():
            await core.safe_send_response(interaction, "⏳ 이전 환전 요청을 처리 중입니다. 잠시만 기다려 주세요.", ephemeral=True)
            return
        async with lock:
            await core.safe_defer(interaction)
            ok, msg = await asyncio.to_thread(
                routine_core.exchange_currency, self.guild_id, interaction.user.id, "crystal_to_gold", interaction.user.display_name
            )
            self.status_msg = msg
            await self.reload()
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
            if not ok:
                await interaction.followup.send(msg, ephemeral=True)

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=0)
    async def btn_refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.status_msg = ""
        await self.reload()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="☀️ 일일 루틴", style=discord.ButtonStyle.secondary, row=1)
    async def btn_goto_daily(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        st = await asyncio.to_thread(
            routine_core.get_daily_routine_status, self.guild_id, interaction.user.id, interaction.user.display_name
        )
        v = DailyRoutineHubView(interaction.client, interaction.user, self.guild_id, status=st)
        edited = await core.safe_edit_response(interaction, embed=v.build_embed(), view=v)
        if edited is None and interaction.message is None:
            await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)

    @discord.ui.button(label="🎯 주간 미션", style=discord.ButtonStyle.secondary, row=1)
    async def btn_goto_weekly(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        st = await asyncio.to_thread(
            routine_core.get_weekly_mission_status, self.guild_id, interaction.user.id, interaction.user.display_name
        )
        v = WeeklyMissionView(interaction.user, self.guild_id, state=st)
        edited = await core.safe_edit_response(interaction, embed=v.build_embed(), view=v)
        if edited is None and interaction.message is None:
            await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)


# ==========================================
# 3. 🎯 통합 주간 미션 뷰
# ==========================================
class WeeklyMissionView(core.SafeView):
    _v2_overflow_mode = "none"
    _v2_hero_cta = ("btn_claim",)
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    def __init__(
        self,
        user: Optional[discord.abc.User] = None,
        guild_id: int = 0,
        state: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(timeout=300)
        self.user = user
        self.guild_id = int(guild_id or 0)
        self.status_msg = ""
        if state is not None:
            self.state = state
        elif user is None:
            self.state = {
                "week_key": routine_core.get_kst_week_key(),
                "user_name": "유저",
                "crystals": 0,
                "gold": 0,
                "missions": [],
                "claimable_cnt": 0,
                "done_cnt": 0,
            }
        else:
            self.state = routine_core.get_weekly_mission_status(
                self.guild_id, user.id, user.display_name
            )

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not self.guild_id and interaction.guild_id:
            self.guild_id = interaction.guild_id
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인의 주간 미션 보드만 조작할 수 있습니다.", ephemeral=True)
            return False
        if not self.user:
            self.user = interaction.user
        return True

    async def reload(self):
        uid = self.user.id if self.user else 0
        uname = self.user.display_name if self.user else "유저"
        self.state = await asyncio.to_thread(routine_core.get_weekly_mission_status, self.guild_id, uid, uname)

    def build_embed(self) -> discord.Embed:
        st = self.state
        lines = []
        for m in st["missions"]:
            if m["claimed"]:
                badge = "✅ 수령 완료"
            elif m["claimable"]:
                badge = "🎁 **완료! 수령 가능**"
            else:
                badge = f"`{m['current']}/{m['target']}`"
            r_parts = []
            if m["crystals"]:
                r_parts.append(f"`+{m['crystals']:,}💎`")
            if m["gold"]:
                r_parts.append(f"`+{m['gold']:,}🪙`")
            lines.append(f"{m['emoji']} **{m['title']}** — {badge}\n└ 보상: {' · '.join(r_parts)}")

        banner = f"\n> {self.status_msg}\n" if self.status_msg else ""
        embed = discord.Embed(
            title=f"🎯 {st['user_name']}님의 통합 주간 미션 ({st['week_key']})",
            description=(
                f"• **보유 재화:** 💎 **`{st['crystals']:,}`**  ·  🪙 **`{st['gold']:,}`**\n"
                f"• **달성 현황:** `{st['done_cnt']}/{len(st['missions'])}`  {_progress_bar(st['done_cnt'], len(st['missions']), 8)}"
                f"{banner}\n\n"
                + "\n".join(lines)
            )[:4096],
            color=0x8B5CF6,
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.set_footer(text="매주 월요일 00:00 (KST) 자동 초기화")
        return embed

    @discord.ui.button(label="🎁 일괄 수령", style=discord.ButtonStyle.success, row=0)
    async def btn_claim(self, interaction: discord.Interaction, button: discord.ui.Button):
        lock = self.get_action_lock()
        if lock.locked():
            await core.safe_send_response(interaction, "⏳ 주간 미션 보상을 수령 중입니다. 잠시만 기다려 주세요.", ephemeral=True)
            return
        async with lock:
            await core.safe_defer(interaction)
            ok, msg = await asyncio.to_thread(
                routine_core.claim_weekly_missions, self.guild_id, interaction.user.id, interaction.user.display_name
            )
            self.status_msg = "🎉 주간 미션 보상을 수령했습니다!" if ok else msg
            await self.reload()
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
            await interaction.followup.send(msg, ephemeral=not ok)

    @discord.ui.button(label="☀️ 일일 루틴", style=discord.ButtonStyle.primary, row=0)
    async def btn_daily(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        v = DailyRoutineHubView(interaction.client, interaction.user, self.guild_id)
        edited = await core.safe_edit_response(interaction, embed=v.build_embed(), view=v)
        if edited is None and interaction.message is None:
            await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)

    @discord.ui.button(label="💱 환전소", style=discord.ButtonStyle.secondary, row=0)
    async def btn_goto_ex(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        v = CurrencyExchangeView(interaction.user, self.guild_id)
        edited = await core.safe_edit_response(interaction, embed=v.build_embed(), view=v)
        if edited is None and interaction.message is None:
            await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=0)
    async def btn_refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.status_msg = ""
        await self.reload()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


# ==========================================
# 4. 🏆 통합 수집품 쇼케이스 뷰
# ==========================================
class ShowcaseView(core.SafeView):
    _v2_hero_cta = ("btn_summary",)
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_overflow_menus = (
        {
            'row': 1,
            'groups': (
                ('🧭 도구·이동', ('btn_refresh', 'btn_sc_daily')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'btn_refresh': '쇼케이스 정보를 새로고침합니다.',
        'btn_sc_daily': '일일 루틴 허브로 이동합니다.',
    }
    def __init__(
        self,
        user: Optional[discord.abc.User] = None,
        guild_id: int = 0,
        tab: str = "summary",
        sc: Optional[Dict[str, Any]] = None,
        ach: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(timeout=300)
        self.user = user
        self.guild_id = int(guild_id or 0)
        self.tab = tab
        uid = user.id if user else 0
        uname = user.display_name if user else "유저"
        self.sc = sc if isinstance(sc, dict) else routine_core.build_showcase_data(self.guild_id, uid, uname)
        self.ach = ach if isinstance(ach, dict) else economy_core.evaluate_user_achievements(core.get_cached_data_ro(), self.guild_id, uid, uname)
        self._sync_tab_styles()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        desc = core.extract_message_text(msg) if msg else ""
        if not desc and msg:
            embeds = getattr(msg, "embeds", None) or []
            if embeds:
                desc = str(getattr(embeds[0], "description", "") or "")
        if desc:
            if "업적 달성도:" in desc:
                self.tab = "badges"
            elif "편성된 5인 유닛 덱" in desc:
                self.tab = "sekai"
            elif "원신:" in desc and "스타레일:" in desc:
                self.tab = "hoyoverse"
            elif "수족관 대표 대물" in desc:
                self.tab = "life"
            else:
                self.tab = "summary"
        self._sync_tab_styles()

    def _sync_tab_styles(self):
        self.btn_summary.style = discord.ButtonStyle.primary if self.tab == "summary" else discord.ButtonStyle.secondary
        self.btn_sekai.style = discord.ButtonStyle.primary if self.tab == "sekai" else discord.ButtonStyle.secondary
        self.btn_hoyoverse.style = discord.ButtonStyle.primary if self.tab == "hoyoverse" else discord.ButtonStyle.secondary
        self.btn_life.style = discord.ButtonStyle.primary if self.tab == "life" else discord.ButtonStyle.secondary
        self.btn_badges.style = discord.ButtonStyle.primary if self.tab == "badges" else discord.ButtonStyle.secondary

    async def reload(self):
        uid = self.user.id if self.user else 0
        uname = self.user.display_name if self.user else "유저"

        def _load_all():
            sc = routine_core.build_showcase_data(self.guild_id, uid, uname)
            ach = economy_core.evaluate_user_achievements(core.load_data(), self.guild_id, uid, uname)
            return sc, ach

        self.sc, self.ach = await asyncio.to_thread(_load_all)

    def build_embed(self) -> discord.Embed:
        self._sync_tab_styles()
        sc = self.sc
        ach = self.ach
        embed = discord.Embed(
            title=f"🏆 {sc['user_name']}님의 통합 수집품 & 업적 쇼케이스",
            color=0xEC4899,
            timestamp=datetime.datetime.now(core.KST),
        )
        _avatar_url = getattr(getattr(self.user, "display_avatar", None), "url", None)
        if _avatar_url:
            embed.set_thumbnail(url=_avatar_url)

        if self.tab == "badges":
            unlocked = ach.get("unlocked") or []
            locked = ach.get("locked") or []
            pct = ach.get("completion_pct", 0.0)
            filled = min(10, max(0, int(round(pct / 10))))
            bar = "█" * filled + "░" * (10 - filled)
            u_lines = [
                f"• {b['emoji']} **{b['name']}** — *{b['desc']}*"
                for b in unlocked
            ] or ["*(해금된 업적 뱃지가 없습니다)*"]
            l_lines = [
                f"• 🔒 **{b['name']}** (`{b['current']:,}/{b['target']:,}`) — *{b['desc']}*"
                for b in locked[:8]
            ] or ["🎉 **모든 업적 뱃지를 100% 달성했습니다!**"]
            embed.description = (
                f"🏅 **업적 달성도:** `{ach['unlocked_count']}/{ach['total_count']}` (`{pct}%`)  `[{bar}]`\n\n"
                "**✨ 해금 완료 뱃지**\n" + "\n".join(u_lines) + "\n\n"
                "**🎯 도전 중인 업적**\n" + "\n".join(l_lines)
            )[:4096]
        elif self.tab == "sekai":
            deck_lines = [
                f"`{i}.` **{c.get('rarity_label', '★')} [{c.get('prefix', '-')}] {c.get('char_name', '-')}** "
                f"(`Lv.{c.get('level', 1)}` · `✦MR.{c.get('master_rank', 0)}` · `⚔️{core.get_card_power(c):,}`)"
                for i, c in enumerate(sc["sekai_deck"], 1)
            ] or ["*(편성된 5인 덱이 없습니다)*"]
            top_lines = [
                f"• **{c.get('rarity_label', '★')} [{c.get('prefix', '-')}] {c.get('char_name', '-')}** (`⚔️{core.get_card_power(c):,}`)"
                for c in sc["sekai_top3"]
            ] or ["*(보유 카드 없음)*"]
            embed.description = (
                f"💖 **대표 오시:** `{sc['oshi']}`  ·  📚 **보유 카드:** `{sc['sekai_total']:,}종`\n"
                f"⚔️ **5인 덱 종합력:** **`{sc['sekai_deck_power']:,}`**\n\n"
                "**🎴 편성된 5인 유닛 덱**\n" + "\n".join(deck_lines) + "\n\n"
                "**🌟 내 최강 카드 TOP 3**\n" + "\n".join(top_lines)
            )[:4096]
        elif self.tab == "hoyoverse":
            gi_lines = [
                f"`{i}.` `★{c.get('rank', 5)}` **{c.get('name', '-')}** (`Lv.{c.get('level', 1)}` · `{c.get('constellation', 0)}돌`)"
                for i, c in enumerate(sc["gi_party"], 1)
            ] or ["*(편성된 원신 파티 없음)*"]
            hsr_lines = [
                f"`{i}.` `★{c.get('rank', 5)}` **{c.get('name', '-')}** (`Lv.{c.get('level', 1)}` · `성혼 {c.get('eidolon', 0)}`)"
                for i, c in enumerate(sc["hsr_party"], 1)
            ] or ["*(편성된 스타레일 편대 없음)*"]
            embed.description = (
                f"🌠 **원신:** 총 `{sc['gi_total']}종` (★5 `{sc['gi_r5']}종`)\n" + "\n".join(gi_lines) + "\n\n"
                f"🚄 **스타레일:** 총 `{sc['hsr_total']}종` (★5 `{sc['hsr_r5']}종`)\n" + "\n".join(hsr_lines)
            )[:4096]
        elif self.tab == "life":
            tank_lines = [
                f"`{i}.` {f.get('emoji', '🐟')} **★{f.get('rarity', 1)} {f.get('name', '어종')}** — `{float(f.get('length_cm', 0) or 0):.1f}cm`"
                for i, f in enumerate(sc["tank_top3"], 1)
            ] or ["*(전시 중인 대물이 없습니다)*"]
            embed.description = (
                f"🐠 **수족관 대표 대물 TOP 3** *(시간당 `+{sc['tank_hourly']:,}🪙`)*\n" + "\n".join(tank_lines) + "\n\n"
                f"📖 **낚시 어류 도감:** `{sc['fish_dex']:,}종`\n"
                f"👶 **타인의 삶:** 해금 엔딩 `{sc['ol_endings']:,}종` · 최고 점수 **`{sc['ol_best']:,}점`**"
            )[:4096]
        else:
            badge_strip = ach.get("badge_strip") or "없음"
            embed.description = (
                f"💖 **대표 오시:** `{sc['oshi']}`  ·  💎 **`{sc['crystals']:,}`**  ·  🪙 **`{sc['gold']:,}`**\n"
                f"🏅 **업적 뱃지 ({ach['unlocked_count']}/{ach['total_count']}):** {badge_strip}\n\n"
                f"• 🎤 **프로세카:** 보유 `{sc['sekai_total']:,}종` · 5인 덱 종합력 **`{sc['sekai_deck_power']:,}`**\n"
                f"• 🌠 **원신:** 보유 `{sc['gi_total']:,}종` (★5 `{sc['gi_r5']}종`) · 파티 `{len(sc['gi_party'])}/4`\n"
                f"• 🚄 **스타레일:** 보유 `{sc['hsr_total']:,}종` (★5 `{sc['hsr_r5']}종`) · 편대 `{len(sc['hsr_party'])}/4`\n"
                f"• 🐠 **낚시 & 수족관:** 도감 `{sc['fish_dex']:,}종` · 수족관 수익 `+{sc['tank_hourly']:,}🪙/h`\n"
                f"• 👶 **타인의 삶:** 엔딩 `{sc['ol_endings']:,}종` · 최고 점수 `{sc['ol_best']:,}점`"
            )[:4096]

        return embed

    @discord.ui.button(label="🌟 종합", style=discord.ButtonStyle.primary, row=0)
    async def btn_summary(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.tab = "summary"
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🎤 프세카 덱", style=discord.ButtonStyle.secondary, row=0)
    async def btn_sekai(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.tab = "sekai"
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🌠 원신·스타", style=discord.ButtonStyle.secondary, row=0)
    async def btn_hoyoverse(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.tab = "hoyoverse"
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🐠 수족관·삶", style=discord.ButtonStyle.secondary, row=1)
    async def btn_life(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.tab = "life"
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🏅 업적·뱃지", style=discord.ButtonStyle.secondary, row=1)
    async def btn_badges(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.tab = "badges"
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="☀️ 일일 루틴", style=discord.ButtonStyle.primary, row=1)
    async def btn_sc_daily(self, interaction: discord.Interaction, button: discord.ui.Button):
        is_bystander = bool(self.user and interaction.user.id != self.user.id)
        if is_bystander:
            await core.safe_defer(interaction, ephemeral=True)
            v = DailyRoutineHubView(interaction.client, interaction.user, self.guild_id)
            await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, ephemeral=True, wait=True)
            return
        await core.safe_defer(interaction)
        v = DailyRoutineHubView(interaction.client, interaction.user, self.guild_id)
        edited = await core.safe_edit_response(interaction, embed=v.build_embed(), view=v)
        if edited is None and interaction.message is None:
            await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=1)
    async def btn_refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        await self.reload()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


# ==========================================
# 5. 🎲 채널 즉석 미니 대전 (주사위 대결 & 초성 퀴즈)
# ==========================================
class DiceDuelView(core.SafeView):
    _v2_hero_cta = ("btn_roll",)
    def __init__(self, host: Optional[discord.abc.User] = None, bet: int = 0):
        super().__init__(timeout=300)
        self.host = host
        self.bet = 0
        self.rolls: Dict[int, Tuple[str, int, int]] = {}
        self.escrowed: Dict[int, Tuple[str, int]] = {}
        self.finished = False
        self.result_summary = ""
        self._lock = asyncio.Lock()

    def build_embed(self) -> discord.Embed:
        host_name = self.host.display_name if self.host else "방장"
        if self.rolls:
            sorted_r = sorted(self.rolls.items(), key=lambda kv: -(kv[1][1] + kv[1][2]))
            lines = [
                f"• **{name}** — 🎲 `{d1}` + `{d2}` = **`{d1 + d2}점`**"
                for _, (name, d1, d2) in sorted_r
            ]
            body = "\n".join(lines)
        else:
            body = "*(아직 참가자가 없습니다)*"

        res_block = f"\n\n{self.result_summary}" if self.result_summary else ""
        embed = discord.Embed(
            title="🎲 하이로우 주사위 대결",
            description=(
                f"• **개설자:** `{host_name}`  ·  **참가 인원:** `{len(self.rolls)}/6명`\n\n"
                f"{body}{res_block}"
            )[:4096],
            color=0x22C55E if self.finished else 0x6366F1,
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.set_footer(text="2d6 합계 최고점 승리")
        return embed

    @discord.ui.button(label="🎲 주사위 굴리기", style=discord.ButtonStyle.success, row=0)
    async def btn_roll(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        async with self._lock:
            if self.finished:
                await interaction.followup.send("🏁 이미 종료된 대결입니다.", ephemeral=True)
                return
            if interaction.user.id in self.rolls:
                await interaction.followup.send("🎲 이미 주사위를 굴렸습니다.", ephemeral=True)
                return
            if len(self.rolls) >= 6:
                await interaction.followup.send("⚠️ 최대 6명까지 참가할 수 있습니다.", ephemeral=True)
                return

            d1, d2 = random.randint(1, 6), random.randint(1, 6)
            self.rolls[interaction.user.id] = (interaction.user.display_name, d1, d2)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🏁 결과 정산", style=discord.ButtonStyle.primary, row=0)
    async def btn_settle(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.host and interaction.user.id != self.host.id:
            await core.safe_send_response(interaction, "❌ 결과 정산은 방장만 실행할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction)
        async with self._lock:
            if self.finished:
                await interaction.followup.send("🏁 이미 정산 완료된 대결입니다.", ephemeral=True)
                return
            if len(self.rolls) < 2:
                await interaction.followup.send("⚠️ 최소 2명 이상 참가해야 정산할 수 있습니다!", ephemeral=True)
                return

            res = await asyncio.to_thread(routine_core.settle_dice_duel, self.rolls, 0, False)
            self.finished = True
            for item in self.children:
                if isinstance(item, discord.ui.Button):
                    item.disabled = True

            winners = res.get("winners") or []
            win_names = ", ".join(f"**{w[1]}** (`{w[4]}점`)" for w in winners)
            self.result_summary = f"🏆 **승자:** {win_names} — 축하합니다!"
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="❌ 대결 취소", style=discord.ButtonStyle.danger, row=0)
    async def btn_cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.host and interaction.user.id != self.host.id:
            await core.safe_send_response(interaction, "❌ 대결 취소는 방장만 할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction)
        async with self._lock:
            if self.finished:
                await interaction.followup.send("🏁 이미 종료된 대결입니다.", ephemeral=True)
                return
            self.finished = True
            self.result_summary = "🛑 방장이 대결을 취소했습니다."
            for item in self.children:
                if isinstance(item, discord.ui.Button):
                    item.disabled = True
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


class ChosungAnswerModal(core.SafeModal, title="🔤 초성 퀴즈 정답 제출"):
    _modal_intro = "제시된 초성과 힌트에 맞는 정답 단어를 입력해 주세요. 맞히면 크리스탈 보상을 획득합니다."
    _modal_field_descriptions = {
        "answer_input": "띄어쓰기 여부와 관계없이 정답 한글 단어를 입력해 주세요.",
    }
    answer_input = discord.ui.TextInput(
        label="정답 단어를 입력하세요 (띄어쓰기 무관)",
        placeholder="예: 하츠네 미쿠",
        max_length=40,
        required=True,
    )

    def __init__(self, parent_view: "ChosungQuizView"):
        super().__init__()
        self.parent_view = parent_view

    async def on_submit(self, interaction: discord.Interaction):
        await self.parent_view.handle_guess(interaction, str(self.answer_input.value or "").strip())


class ChosungQuizView(core.SafeView):
    _v2_hero_cta = ("btn_answer",)
    def __init__(self, host: Optional[discord.abc.User] = None):
        super().__init__(timeout=300)
        self.host = host
        self.used_answers: set = set()
        self.question = routine_core.pick_chosung_question(self.used_answers)
        self.used_answers.add(self.question["answer"])
        self.hint_level = 0
        self.solved = False
        self.last_log = ""
        self.round_num = 1
        self._lock = asyncio.Lock()

    def _is_host_or_admin(self, interaction: discord.Interaction) -> bool:
        if not self.host or interaction.user.id == self.host.id:
            return True
        if isinstance(interaction.user, discord.Member):
            perms = interaction.user.guild_permissions
            if perms.administrator or perms.manage_guild or perms.manage_messages:
                return True
        return False

    def build_embed(self) -> discord.Embed:
        q = self.question
        hints = [f"• **카테고리:** `{q['category']}` · **글자 수:** `{q['length']}글자`"]
        if self.hint_level >= 1:
            ans = q["answer"]
            hints.append(f"• **💡 힌트:** 첫 글자 **`{ans[0]}`**" + (f" · 마지막 글자 **`{ans[-1]}`**" if self.hint_level >= 2 and len(ans) > 1 else ""))

        log_block = f"\n\n{self.last_log}" if self.last_log else ""
        embed = discord.Embed(
            title=f"🔤 실시간 초성 퀴즈 — #{self.round_num}번 문제",
            description=(
                f"## `{q['chosung']}`\n"
                + "\n".join(hints)
                + f"{log_block}"
            ),
            color=0x10B981 if self.solved else 0x0EA5E9,
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.set_footer(text=f"정답 보상: +{routine_core.CHOSUNG_REWARD_CRYSTALS}💎 (일일 최대 {routine_core.CHOSUNG_DAILY_REWARD_CAP}회)")
        return embed

    async def handle_guess(self, interaction: discord.Interaction, guess: str):
        if self.solved:
            await core.safe_send_response(interaction, "✅ 이미 정답이 나온 문제입니다.", ephemeral=True)
            return

        norm_guess = guess.replace(" ", "").lower()
        norm_ans = self.question["answer"].replace(" ", "").lower()
        if norm_guess != norm_ans:
            await core.safe_send_response(interaction, f"❌ **`{guess}`** — 오답입니다! 다시 도전해 보세요.", ephemeral=True)
            return

        await core.safe_defer(interaction)
        async with self._lock:
            if self.solved:
                await interaction.followup.send("✅ 간발의 차로 이미 다른 분이 정답을 맞혔습니다!", ephemeral=True)
                return
            if guess.replace(" ", "").lower() != self.question["answer"].replace(" ", "").lower():
                await interaction.followup.send(f"❌ **`{guess}`** — 오답입니다!", ephemeral=True)
                return
            self.solved = True
            paid, amt, today_cnt = await asyncio.to_thread(
                routine_core.grant_chosung_reward, interaction.user.id, interaction.user.display_name
            )
            reward_txt = f" (`+{amt}💎`, 오늘 `{today_cnt}/{routine_core.CHOSUNG_DAILY_REWARD_CAP}회`)" if paid else " *(오늘 보상 한도 도달 — 명예 정답!)*"
            self.last_log = f"🎉 **{interaction.user.display_name}**님 정답! ➔ **`{self.question['answer']}`**{reward_txt}"
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="✏️ 정답 입력", style=discord.ButtonStyle.success, row=0)
    async def btn_answer(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.solved:
            await core.safe_send_response(interaction, "✅ 이미 맞힌 문제입니다.", ephemeral=True)
            return
        await core.safe_send_modal(interaction, ChosungAnswerModal(self))

    @discord.ui.button(label="💡 힌트 보기", style=discord.ButtonStyle.primary, row=0)
    async def btn_hint(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.hint_level = min(2, self.hint_level + 1)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="⏭️ 다음 문제", style=discord.ButtonStyle.secondary, row=0)
    async def btn_next(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.solved and not self._is_host_or_admin(interaction):
            await core.safe_send_response(
                interaction,
                "❌ 아직 풀리지 않은 문제 넘기기는 **개설자** 또는 **서버 관리자**만 가능합니다!",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction)
        async with self._lock:
            prev_ans = self.question["answer"]
            was_solved = self.solved
            self.round_num += 1
            if len(self.used_answers) >= len(routine_core.CHOSUNG_WORDS):
                self.used_answers = {prev_ans}
            self.question = routine_core.pick_chosung_question(self.used_answers)
            self.used_answers.add(self.question["answer"])
            self.hint_level = 0
            self.solved = False
            self.last_log = "" if was_solved else f"ℹ️ 이전 문제 정답: **`{prev_ans}`**"
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🛑 퀴즈 종료", style=discord.ButtonStyle.danger, row=0)
    async def btn_stop(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._is_host_or_admin(interaction):
            await core.safe_send_response(
                interaction,
                "❌ 퀴즈 종료는 **개설자** 또는 **서버 관리자**만 실행할 수 있습니다!",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction)
        async with self._lock:
            self.solved = True
            self.last_log = f"🛑 초성 퀴즈가 종료되었습니다. *(마지막 정답: **`{self.question['answer']}`**)*"
            for item in self.children:
                if isinstance(item, discord.ui.Button):
                    item.disabled = True
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


class OXQuizView(core.SafeView):
    """채널 멤버 누구나 참여하는 실시간 OX 퀴즈"""
    _v2_hero_cta = ("btn_o",)

    def __init__(self, host: discord.abc.User):
        super().__init__(timeout=300)
        self.host = host
        self.used: set[int] = set()
        self.round_num = 1
        self.q = routine_core.pick_ox_question(self.used)
        self.used.add(self.q["idx"])
        self.votes: Dict[int, Tuple[str, bool]] = {}
        self.revealed = False

    def build_embed(self) -> discord.Embed:
        o_cnt = sum(1 for _, v in self.votes.values() if v)
        x_cnt = sum(1 for _, v in self.votes.values() if not v)
        if self.revealed:
            ans_str = "⭕ O (맞다)" if self.q["answer"] else "❌ X (틀리다)"
            winners = [nm for _, (nm, v) in self.votes.items() if v == self.q["answer"]]
            w_txt = ", ".join(f"**{n}**" for n in winners[:12]) if winners else "정답자 없음"
            tail = (
                f"\n\n✅ **정답:** **`{ans_str}`**\n"
                f"💡 *{self.q['explain']}*\n"
                f"🎉 **정답자 ({len(winners)}명):** {w_txt}"
            )
            color = 0x10B981
        else:
            tail = f"\n\n📊 현재 투표 현황: ⭕ `{o_cnt}명`  ·  ❌ `{x_cnt}명`"
            color = 0x38BDF8
        return discord.Embed(
            title=f"⭕ 실시간 OX 퀴즈 — #{self.round_num}번 문제",
            description=f"### Q. {self.q['question']}{tail}",
            color=color,
            timestamp=datetime.datetime.now(core.KST),
        )

    @discord.ui.button(label="⭕ O (맞다)", style=discord.ButtonStyle.success, row=0)
    async def btn_o(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.revealed:
            return await core.safe_send_response(interaction, "✅ 이미 정답이 공개되었습니다.", ephemeral=True)
        await core.safe_defer(interaction)
        self.votes[interaction.user.id] = (interaction.user.display_name, True)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="❌ X (틀리다)", style=discord.ButtonStyle.danger, row=0)
    async def btn_x(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.revealed:
            return await core.safe_send_response(interaction, "✅ 이미 정답이 공개되었습니다.", ephemeral=True)
        await core.safe_defer(interaction)
        self.votes[interaction.user.id] = (interaction.user.display_name, False)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🔍 정답 공개", style=discord.ButtonStyle.primary, row=0)
    async def btn_reveal(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.host and interaction.user.id != self.host.id:
            return await core.safe_send_response(interaction, "❌ 개설자만 정답을 공개할 수 있습니다.", ephemeral=True)
        await core.safe_defer(interaction)
        self.revealed = True
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="⏭️ 다음 문제", style=discord.ButtonStyle.secondary, row=0)
    async def btn_next(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.host and interaction.user.id != self.host.id and not self.revealed:
            return await core.safe_send_response(interaction, "❌ 아직 정답 공개 전입니다. 개설자만 넘길 수 있어요!", ephemeral=True)
        await core.safe_defer(interaction)
        self.round_num += 1
        if len(self.used) >= len(routine_core.OX_QUIZ_BANK):
            self.used = {self.q["idx"]}
        self.q = routine_core.pick_ox_question(self.used)
        self.used.add(self.q["idx"])
        self.votes.clear()
        self.revealed = False
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


class BaseballGuessModal(core.SafeModal, title="⚾ 숫자 야구 추측 입력"):
    _modal_intro = "서로 다른 숫자를 추측해 입력하면 스트라이크·볼 판정을 즉시 알려드립니다."
    _modal_field_descriptions = {
        "guess_input": "중복 없는 3자리 또는 4자리 숫자를 입력하세요. (예: 482)",
    }
    guess_input = discord.ui.TextInput(
        label="중복 없는 숫자 입력",
        placeholder="예: 123 (3자리) 또는 1234 (4자리)",
        required=True,
        max_length=4,
    )

    def __init__(self, game_view: "NumberBaseballView"):
        super().__init__()
        self.game_view = game_view

    async def on_submit(self, interaction: discord.Interaction):
        await self.game_view.handle_guess(interaction, str(self.guess_input.value or "").strip())


class NumberBaseballView(core.SafeView):
    """채널 멤버가 함께 추리하는 숫자 야구 (3자리/4자리)"""
    _v2_hero_cta = ("btn_guess",)

    def __init__(self, host: discord.abc.User, digits: int = 3):
        super().__init__(timeout=300)
        self.host = host
        self.digits = 3 if digits <= 3 else 4
        self.secret = routine_core.generate_baseball_secret(self.digits)
        self.history: list[str] = []
        self.finished = False
        self.winner_line = ""
        self._lock = asyncio.Lock()

    def build_embed(self) -> discord.Embed:
        hist_txt = "\n".join(self.history[-10:]) if self.history else "*(아직 시도 기록이 없습니다)*"
        banner = f"\n\n{self.winner_line}" if self.winner_line else ""
        return discord.Embed(
            title=f"⚾ 실시간 숫자 야구 ({self.digits}자리 · 중복 없음)",
            description=f"시도 횟수: **`{len(self.history)}회`**\n\n{hist_txt}{banner}",
            color=0x10B981 if self.finished else 0xF59E0B,
            timestamp=datetime.datetime.now(core.KST),
        )

    async def handle_guess(self, interaction: discord.Interaction, guess: str):
        async with self._lock:
            if self.finished:
                return await core.safe_send_response(interaction, "✅ 이미 종료된 게임입니다.", ephemeral=True)
            ok, res_txt, strikes, _ = routine_core.evaluate_baseball_guess(self.secret, guess)
            if not ok:
                return await core.safe_send_response(interaction, res_txt, ephemeral=True)
            await core.safe_defer(interaction)
            self.history.append(f"`#{len(self.history) + 1}` **{interaction.user.display_name}**: `{guess}` ➔ {res_txt}")
            if strikes == self.digits:
                self.finished = True
                self.winner_line = f"🎉 **{interaction.user.display_name}**님이 **`{len(self.history)}회`** 만에 정답 **`{self.secret}`** 홈런!"
            embed = self.build_embed()
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="⚾ 숫자 입력", style=discord.ButtonStyle.success, row=0)
    async def btn_guess(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.finished:
            return await core.safe_send_response(interaction, "✅ 이미 종료된 게임입니다.", ephemeral=True)
        await core.safe_send_modal(interaction, BaseballGuessModal(self))

    @discord.ui.button(label="🔄 새 게임 (3자리)", style=discord.ButtonStyle.primary, row=0)
    async def btn_new3(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.finished and self.host and interaction.user.id != self.host.id:
            return await core.safe_send_response(interaction, "❌ 진행 중인 게임은 개설자만 초기화할 수 있습니다!", ephemeral=True)
        async with self._lock:
            await core.safe_defer(interaction)
            self.digits = 3
            self.secret = routine_core.generate_baseball_secret(3)
            self.history.clear()
            self.finished = False
            self.winner_line = ""
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🔥 새 게임 (4자리)", style=discord.ButtonStyle.secondary, row=0)
    async def btn_new4(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.finished and self.host and interaction.user.id != self.host.id:
            return await core.safe_send_response(interaction, "❌ 진행 중인 게임은 개설자만 초기화할 수 있습니다!", ephemeral=True)
        async with self._lock:
            await core.safe_defer(interaction)
            self.digits = 4
            self.secret = routine_core.generate_baseball_secret(4)
            self.history.clear()
            self.finished = False
            self.winner_line = ""
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


class LiarGameView(core.SafeView):
    """3~10명 파티용 라이어 게임 (에페메럴 역할/제시어 확인 + 라이어 공개)"""
    _v2_hero_cta = ("btn_join",)
    _v2_overflow_menus = (
        {
            "row": 0,
            "groups": (
                ("🎭 진행·관리", ("btn_reveal", "btn_reset_lobby")),
            ),
        },
    )
    _v2_overflow_descriptions = {
        "btn_reveal": "라이어 정체와 제시어를 공개합니다.",
        "btn_reset_lobby": "현재 게임을 초기화하고 새로 모집합니다.",
    }

    def __init__(self, host: discord.abc.User):
        super().__init__(timeout=600)
        self.host = host
        self.players: Dict[int, str] = {host.id: host.display_name}
        self.started = False
        self.revealed = False
        self.category = ""
        self.word = ""
        self.liar_id = 0
        self._lock = asyncio.Lock()

    def build_embed(self) -> discord.Embed:
        p_list = ", ".join(f"**{nm}**" for nm in self.players.values())
        if not self.started:
            desc = (
                f"• **참가자 ({len(self.players)}/10명):** {p_list}\n"
                "• 최소 3명 참가 시 게임을 시작할 수 있습니다."
            )
            color = 0x6366F1
        elif not self.revealed:
            desc = (
                f"• **주제 카테고리:** **`{self.category}`**\n"
                f"• **참가자 ({len(self.players)}명):** {p_list}"
            )
            color = 0xF59E0B
        else:
            liar_name = self.players.get(self.liar_id, "알 수 없음")
            desc = (
                f"• **주제 카테고리:** `{self.category}`\n"
                f"• **정답 제시어:** **`{self.word}`**\n"
                f"• **🎭 라이어:** **`{liar_name}`**"
            )
            color = 0xEF4444
        return discord.Embed(
            title="🎭 채널 파티 라이어 게임",
            description=desc,
            color=color,
            timestamp=datetime.datetime.now(core.KST),
        )

    @discord.ui.button(label="🙋 참가·취소", style=discord.ButtonStyle.success, row=0)
    async def btn_join(self, interaction: discord.Interaction, button: discord.ui.Button):
        async with self._lock:
            if self.started:
                return await core.safe_send_response(interaction, "⚠️ 이미 게임이 진행 중입니다.", ephemeral=True)
            await core.safe_defer(interaction)
            uid = interaction.user.id
            if uid in self.players:
                if uid == self.host.id:
                    await interaction.followup.send("ℹ️ 개설자는 참가를 취소할 수 없습니다.", ephemeral=True)
                    return
                self.players.pop(uid, None)
            else:
                if len(self.players) >= 10:
                    await interaction.followup.send("⚠️ 최대 10명까지만 참가할 수 있습니다.", ephemeral=True)
                    return
                self.players[uid] = interaction.user.display_name
            embed = self.build_embed()
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="🎬 시작", style=discord.ButtonStyle.primary, row=0)
    async def btn_start(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.host.id:
            return await core.safe_send_response(interaction, "❌ 개설자만 게임을 시작할 수 있습니다.", ephemeral=True)
        if self.started and not self.revealed:
            return await core.safe_send_response(interaction, "⚠️ 이미 라운드가 진행 중입니다.", ephemeral=True)
        if len(self.players) < 3:
            return await core.safe_send_response(interaction, "❌ 최소 **3명 이상** 모여야 라이어 게임을 시작할 수 있습니다!", ephemeral=True)
        async with self._lock:
            await core.safe_defer(interaction)
            self.category, self.word = routine_core.pick_liar_round()
            self.liar_id = random.choice(list(self.players.keys()))
            self.started = True
            self.revealed = False
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🔐 역할확인", style=discord.ButtonStyle.secondary, row=0)
    async def btn_peek(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.started:
            return await core.safe_send_response(interaction, "⏳ 아직 게임이 시작되지 않았습니다.", ephemeral=True)
        if interaction.user.id not in self.players:
            return await core.safe_send_response(interaction, "❌ 이번 라운드 참가자만 역할을 확인할 수 있습니다.", ephemeral=True)
        if interaction.user.id == self.liar_id:
            role_embed = discord.Embed(
                title="🎭 비밀 역할 확인 (눌러서 공개)",
                description=(
                    f"**당신은 라이어(LIAR)입니다!**\n"
                    f"• 주제: **`{self.category}`**\n"
                    f"• 제시어를 모르는 척 자연스럽게 대화에 섞여 보세요!"
                ),
                color=discord.Color.red(),
            )
        else:
            role_embed = discord.Embed(
                title="🕵️ 비밀 역할 확인 (눌러서 공개)",
                description=(
                    f"**당신은 시민입니다!**\n"
                    f"• 주제: **`{self.category}`**\n"
                    f"• 제시어: **`{self.word}`**\n"
                    f"• 라이어가 눈치채지 못하게 설명하며 라이어를 찾아내세요!"
                ),
                color=discord.Color.teal(),
            )
        await core.safe_send_response(interaction, embed=role_embed, ephemeral=True, spoiler=True)

    @discord.ui.button(label="🎭 공개", style=discord.ButtonStyle.danger, row=0)
    async def btn_reveal(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.host.id:
            return await core.safe_send_response(interaction, "❌ 개설자만 라이어를 공개할 수 있습니다.", ephemeral=True)
        if not self.started:
            return await core.safe_send_response(interaction, "⏳ 먼저 게임을 시작해 주세요.", ephemeral=True)
        await core.safe_defer(interaction)
        self.revealed = True
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🔄 새 모집", style=discord.ButtonStyle.secondary, row=0)
    async def btn_reset_lobby(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.host.id:
            return await core.safe_send_response(interaction, "❌ 개설자만 새 라운드 모집으로 전환할 수 있습니다.", ephemeral=True)
        async with self._lock:
            await core.safe_defer(interaction)
            self.started = False
            self.revealed = False
            self.category = ""
            self.word = ""
            self.liar_id = 0
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


class BingoGameView(core.SafeView):
    """3x3(1~9) 멀티플레이 스피드 빙고 게임 (2줄 먼저 완성 시 승리)"""
    _v2_hero_cta = ("btn_join", "btn_draw")

    def __init__(self, host: discord.abc.User):
        super().__init__(timeout=600)
        self.host = host
        self.size = 3
        self.target_lines = 2
        self.boards: Dict[int, Tuple[str, list[int]]] = {
            host.id: (host.display_name, routine_core.generate_bingo_board(3))
        }
        self.called: list[int] = []
        self.winners: list[str] = []
        self._lock = asyncio.Lock()

    def _format_board(self, board: list[int]) -> str:
        called_set = set(self.called)
        rows = []
        for r in range(self.size):
            cells = []
            for c in range(self.size):
                num = board[r * self.size + c]
                cells.append(f"[{num:2d}✓]" if num in called_set else f" {num:2d}  ")
            rows.append(" ".join(cells))
        return "```\n" + "\n".join(rows) + "\n```"

    def build_embed(self) -> discord.Embed:
        called_set = set(self.called)
        called_str = ", ".join(f"`{n}`" for n in self.called) if self.called else "아직 추첨 전"
        ranks = []
        for _uid, (nm, brd) in self.boards.items():
            ln = routine_core.count_bingo_lines(brd, called_set, self.size)
            ranks.append((ln, nm))
        ranks.sort(key=lambda x: -x[0])
        rank_lines = [f"• **{nm}** — `{ln}줄`" for ln, nm in ranks[:10]]
        win_txt = f"\n\n🎉 **빙고 우승 ({self.target_lines}줄 달성):** " + ", ".join(f"**{w}**" for w in self.winners) if self.winners else ""
        return discord.Embed(
            title=f"🎯 3×3 빙고 ({len(self.boards)}/20명 · {self.target_lines}줄 승리)",
            description=(
                f"• **호출된 숫자 ({len(self.called)}/9):** {called_str}\n\n"
                + "\n".join(rank_lines)
                + win_txt
            ),
            color=0x10B981 if self.winners else 0x0EA5E9,
            timestamp=datetime.datetime.now(core.KST),
        )

    @discord.ui.button(label="🎟️ 빙고판 참가", style=discord.ButtonStyle.success, row=0)
    async def btn_join(self, interaction: discord.Interaction, button: discord.ui.Button):
        async with self._lock:
            uid = interaction.user.id
            if uid in self.boards:
                _, brd = self.boards[uid]
                return await core.safe_send_response(
                    interaction, f"📋 **내 3×3 빙고판**\n{self._format_board(brd)}", ephemeral=True
                )
            if self.called:
                return await core.safe_send_response(interaction, "⚠️ 이미 숫자 추첨이 시작된 판입니다!", ephemeral=True)
            if len(self.boards) >= 20:
                return await core.safe_send_response(interaction, "⚠️ 최대 20명까지만 참가할 수 있습니다.", ephemeral=True)
            await core.safe_defer(interaction)
            brd = routine_core.generate_bingo_board(self.size)
            self.boards[uid] = (interaction.user.display_name, brd)
            embed = self.build_embed()
        await core.safe_edit_response(interaction, embed=embed, view=self)
        await interaction.followup.send(f"🎟️ 빙고 참가 완료! 내 3×3 빙고판:\n{self._format_board(brd)}", ephemeral=True)

    @discord.ui.button(label="📋 내 빙고판 보기", style=discord.ButtonStyle.secondary, row=0)
    async def btn_my_board(self, interaction: discord.Interaction, button: discord.ui.Button):
        uid = interaction.user.id
        if uid not in self.boards:
            return await core.safe_send_response(interaction, "ℹ️ 아직 빙고판에 참가하지 않았습니다.", ephemeral=True)
        _, brd = self.boards[uid]
        ln = routine_core.count_bingo_lines(brd, set(self.called), self.size)
        await core.safe_send_response(
            interaction, f"📋 **내 3×3 빙고판 (현재 `{ln}줄` 완성)**\n{self._format_board(brd)}", ephemeral=True
        )

    @discord.ui.button(label="🎲 다음 숫자 뽑기", style=discord.ButtonStyle.primary, row=0)
    async def btn_draw(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.host.id:
            return await core.safe_send_response(interaction, "❌ 개설자만 숫자를 뽑을 수 있습니다.", ephemeral=True)
        async with self._lock:
            if self.winners:
                return await core.safe_send_response(interaction, "✅ 이미 우승자가 결정되었습니다!", ephemeral=True)
            rem = [n for n in range(1, self.size * self.size + 1) if n not in self.called]
            if not rem:
                return await core.safe_send_response(interaction, "ℹ️ 모든 숫자가 호출되었습니다.", ephemeral=True)
            await core.safe_defer(interaction)
            picked = random.choice(rem)
            self.called.append(picked)
            called_set = set(self.called)
            for _, (nm, brd) in self.boards.items():
                if routine_core.count_bingo_lines(brd, called_set, self.size) >= self.target_lines and nm not in self.winners:
                    self.winners.append(nm)
            if self.winners or len(self.called) >= self.size * self.size:
                button.disabled = True
            embed = self.build_embed()
        await core.safe_edit_response(interaction, embed=embed, view=self)


class MiniBattleHubView(core.SafeView):
    _v2_hero_cta = ("btn_dice_free",)
    _v2_overflow_mode = "none"
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    def __init__(self, user: Optional[discord.abc.User] = None):
        super().__init__(timeout=300)
        self.user = user

    def build_embed(self) -> discord.Embed:
        embed = discord.Embed(
            title="🎲 채널 즉석 미니 대전",
            description=(
                "• **주사위 대결:** 2~6명 2d6 최고점 승리\n"
                "• **초성 퀴즈:** 프로세카·원신·스타레일·음식·상식 (`+30💎`/문제)\n"
                "• **OX 퀴즈:** O/X 투표 및 해설\n"
                "• **숫자 야구:** 3자리·4자리 숫자 추리\n"
                "• **라이어 게임:** 3~10명 제시어·라이어 찾기\n"
                "• **스피드 빙고:** 3×3 2줄 완성 대결"
            ),
            color=0x6366F1,
            timestamp=datetime.datetime.now(core.KST),
        )
        return embed

    @discord.ui.button(label="🎲 주사위 대결", style=discord.ButtonStyle.success, row=0)
    async def btn_dice_free(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        v = DiceDuelView(interaction.user, bet=0)
        await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)

    @discord.ui.button(label="🔤 초성 퀴즈", style=discord.ButtonStyle.primary, row=0)
    async def btn_chosung(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        v = ChosungQuizView(interaction.user)
        await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)

    @discord.ui.button(label="⭕ OX 퀴즈", style=discord.ButtonStyle.primary, row=0)
    async def btn_ox(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        v = OXQuizView(interaction.user)
        await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)

    @discord.ui.button(label="⚾ 숫자 야구", style=discord.ButtonStyle.secondary, row=1)
    async def btn_baseball(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        v = NumberBaseballView(interaction.user, digits=3)
        await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)

    @discord.ui.button(label="🎭 라이어 게임", style=discord.ButtonStyle.secondary, row=1)
    async def btn_liar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        v = LiarGameView(interaction.user)
        await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)

    @discord.ui.button(label="🎯 스피드 빙고", style=discord.ButtonStyle.secondary, row=1)
    async def btn_bingo(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        v = BingoGameView(interaction.user)
        await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)


# ==========================================
# Cog 등록 & 채팅창 빠른 실행 단축어
# ==========================================
class RoutineCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

async def setup(bot: commands.Bot):
    await bot.add_cog(RoutineCog(bot))

