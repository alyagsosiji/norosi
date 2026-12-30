"""
cogs/life.py - 방치형 · 생활 컨텐츠 확장 Cog (#6)
- 개인 농장 (/생활 농장): 4~6칸 밭 · 6종 씨앗 · 물주기 · 비료 · 수확 · 판매
- 서버 공동 농장 (/생활 공동농장): 길드 협동 Lv.1~10 · 무료 물주기 · 기부 · 일일 배당 · 공용 버프
- 펫 키우기 (/생활 펫, !펫): 6종 펫 입양 · 장착 · 간식/★1~2 생선 먹이기 · 놀아주기 · 패시브 버프
- 생선 요리 & 버프 (/생활 요리, /생활 버프): ★1~2 미잠금 생선 + 농작물 조리 · 낚시/출석 버프
"""

from __future__ import annotations

import asyncio
import datetime
import time
from typing import Any, Dict, List, Optional

import discord
from discord import app_commands
from discord.ext import commands

import core
import life_core


def _fmt_countdown(ready_at: float, now_ts: float) -> str:
    rem = int(ready_at - now_ts)
    if rem <= 0:
        return "✅ **수확 가능!**"
    mins, secs = divmod(rem, 60)
    if mins >= 60:
        hrs, m2 = divmod(mins, 60)
        return f"⏳ `{hrs}시간 {m2}분` 남음"
    return f"⏳ `{mins}분 {secs:02d}초` 남음"


def _empty_life_overview(user_name: str = "주민") -> Dict[str, Any]:
    """user=None 복원 시 DB에 더미 유저를 생성하지 않도록 반환하는 빈 생활 개요."""
    return {
        "user": {
            "name": user_name,
            "farm_level": 1,
            "plot_slots": 4,
            "plots": [],
            "seeds": {},
            "crops": {},
            "pets": {},
            "equipped_pet": None,
            "pet_food": 0,
            "dishes": {},
        },
        "guild_farm": {"level": 1, "exp": 0, "water_today": 0, "goal": 100},
        "gold": 0,
        "crystals": 0,
        "cookable_r1": 0,
        "cookable_r2": 0,
        "buffs": {
            "pet": None,
            "active_dishes": [],
            "summary_lines": [],
            "cooldown_reduce": 0.0,
            "rare_bonus": 0.0,
            "size_bonus": 0.0,
            "trophy_bonus": 0.0,
            "gold_bonus": 0.0,
            "attendance_total_bonus": 0,
        },
    }


def _add_life_tab_switcher(view: discord.ui.View, active_tab: str, guild_id: int, row: int = 4) -> None:
    """개인농장 · 공동농장 · 펫 · 요리 · 생활 허브 간 1클릭 즉시 전환 탭 바를 하단에 부착합니다."""
    tabs = [
        ("farm", "개인농장"),
        ("gfarm", "공동농장"),
        ("pet", "펫"),
        ("cook", "요리"),
        ("hub", "허브"),
    ]
    for key, label in tabs:
        is_cur = key == active_tab
        btn = discord.ui.Button(
            label=label,
            style=discord.ButtonStyle.success if is_cur else discord.ButtonStyle.secondary,
            disabled=is_cur,
            row=row,
            custom_id=f"norosi:{type(view).__name__}:tab_{key}",
        )

        async def _switch_tab(interaction: discord.Interaction, _key: str = key):
            owner_u = getattr(view, "user", None)
            if owner_u is not None and interaction.user.id != owner_u.id:
                await core.safe_send_response(
                    interaction,
                    "❌ 다른 유저의 생활 패널은 전환할 수 없습니다.",
                    ephemeral=True,
                )
                return
            await core.safe_defer(interaction)
            gid = interaction.guild_id or guild_id or 0
            ov = await asyncio.to_thread(
                life_core.get_life_overview, gid, interaction.user.id, interaction.user.display_name
            )
            if _key == "farm":
                nv: discord.ui.View = FarmView(interaction.user, gid, overview=ov)
            elif _key == "gfarm":
                nv = CommunityFarmView(interaction.user, interaction.guild, overview=ov)
            elif _key == "pet":
                nv = PetCareView(interaction.user, gid, overview=ov)
            elif _key == "hub":
                nv = LifeDashboardView(interaction.user, interaction.guild, overview=ov)
            else:
                nv = CookingView(interaction.user, gid, overview=ov)
            await core.safe_edit_response(interaction, embed=nv.build_embed(), view=nv)  # type: ignore[attr-defined]

        btn.callback = _switch_tab
        view.add_item(btn)


# ==========================================
# 1. 개인 농장 View
# ==========================================
class FarmSeedBuySelect(discord.ui.Select):
    def __init__(self, parent_view: "FarmView", empty_cnt: int = 1):
        self.parent_view = parent_view
        self.buy_qty = max(1, empty_cnt)
        opts: List[discord.SelectOption] = []
        for sid, sp in life_core.SEEDS.items():
            unit_price = sp["price_gold"] if sp["price_gold"] > 0 else sp["price_crystal"]
            unit_sym = "🪙" if sp["price_gold"] > 0 else "💎"
            total_s = f"{unit_price * self.buy_qty:,}{unit_sym}"
            cry_sell = f" + {sp['sell_crystal']:,}💎" if sp.get("sell_crystal", 0) > 0 else ""
            opts.append(discord.SelectOption(
                label=f"{sp['name']} 씨앗 ×{self.buy_qty}개 구매 ({total_s})"[:95],
                value=sid,
                description=f"{sp['growth_min']}분 성장 · 개당 판매 {sp['sell_gold']:,}🪙{cry_sell}"[:95],
                emoji=sp["emoji"],
            ))
        super().__init__(
            placeholder=f"🛒 씨앗 구매 (×{self.buy_qty}개)",
            min_values=1,
            max_values=1,
            options=opts,
            row=0,
            custom_id="norosi:FarmView:seed_buy_select",
        )

    async def callback(self, interaction: discord.Interaction):
        pv = self.parent_view
        if pv.user and interaction.user.id != pv.user.id:
            await core.safe_send_response(interaction, "❌ 본인 농장에서만 씨앗을 구매할 수 있습니다.", ephemeral=True)
            return
        lock = pv.get_action_lock()
        if lock.locked():
            await core.safe_send_response(interaction, "⏳ 이전 농장 작업을 처리 중입니다. 잠시만 기다려 주세요.", ephemeral=True)
            return
        async with lock:
            await core.safe_defer(interaction)
            sid = self.values[0]
            if sid not in life_core.SEEDS:
                await interaction.followup.send("❌ 알 수 없는 씨앗입니다.", ephemeral=True)
                return
            cur = "crystal" if life_core.SEEDS[sid]["price_gold"] <= 0 else "gold"
            ok, msg = await asyncio.to_thread(
                life_core.buy_seed, pv.guild_id, interaction.user.id, sid, self.buy_qty, cur, interaction.user.display_name
            )
            pv.status_msg = msg
            await pv.refresh()
            await core.safe_edit_response(interaction, embed=pv.build_embed(), view=pv)
            if not ok:
                await interaction.followup.send(msg, ephemeral=True)


class FarmPlantSelect(discord.ui.Select):
    def __init__(self, parent_view: "FarmView", seeds_owned: Dict[str, int]):
        self.parent_view = parent_view
        opts: List[discord.SelectOption] = []
        for sid, sp in life_core.SEEDS.items():
            cnt = int(seeds_owned.get(sid, 0) or 0)
            if cnt > 0:
                opts.append(discord.SelectOption(
                    label=f"🪴 {sp['name']} 빈 밭 일괄 심기 (보유 {cnt}개)"[:95],
                    value=sid,
                    description=f"성장 {sp['growth_min']}분"[:95],
                    emoji=sp["emoji"],
                ))
        if not opts:
            opts.append(discord.SelectOption(
                label="보유 중인 씨앗이 없습니다",
                value="__none__",
                description="씨앗을 구매하거나 자동구매+파종을 이용하세요",
                emoji="🌱",
            ))
        super().__init__(
            placeholder="🪴 빈 밭에 일괄 심을 보유 씨앗 선택...",
            min_values=1,
            max_values=1,
            options=opts[:25],
            row=1,
            custom_id="norosi:FarmView:seed_plant_select",
        )

    async def callback(self, interaction: discord.Interaction):
        pv = self.parent_view
        sid = self.values[0]
        if sid == "__none__":
            await core.safe_send_response(interaction, "🌱 보유 중인 씨앗이 없습니다.", ephemeral=True)
            return
        lock = pv.get_action_lock()
        if lock.locked():
            await core.safe_send_response(interaction, "⏳ 이전 농장 작업을 처리 중입니다. 잠시만 기다려 주세요.", ephemeral=True)
            return
        async with lock:
            await core.safe_defer(interaction)
            ok, msg = await asyncio.to_thread(
                life_core.plant_all_empty_plots, pv.guild_id, interaction.user.id, sid, interaction.user.display_name
            )
            pv.status_msg = msg
            await pv.refresh()
            await core.safe_edit_response(interaction, embed=pv.build_embed(), view=pv)
            if not ok:
                await interaction.followup.send(msg, ephemeral=True)


class FarmView(core.SafeView):
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    def __init__(self, user: Optional[discord.abc.User] = None, guild_id: int = 0, overview: Optional[Dict[str, Any]] = None):
        super().__init__(timeout=300)
        self.user = user
        self.guild_id = int(guild_id or 0)
        self.status_msg = ""
        if overview is not None:
            self.overview: Dict[str, Any] = overview
        elif user is None:
            self.overview = _empty_life_overview()
        else:
            self.overview = life_core.get_life_overview(self.guild_id, user.id, user.display_name)
        self._rebuild()

    async def refresh(self):
        uid = self.user.id if self.user else 0
        uname = self.user.display_name if self.user else "주민"
        self.overview = await asyncio.to_thread(life_core.get_life_overview, self.guild_id, uid, uname)
        self._rebuild()

    def _rebuild(self):
        self.clear_items()
        lu = self.overview["user"]
        empty_cnt = sum(1 for p in (lu.get("plots") or []) if not p.get("seed_id"))
        self.add_item(FarmSeedBuySelect(self, empty_cnt=max(1, empty_cnt)))
        self.add_item(FarmPlantSelect(self, lu.get("seeds") or {}))

        actions = [
            ("일괄관리", discord.ButtonStyle.success, 2, "quick_manage", self._on_quick_manage),
            ("씨앗심기", discord.ButtonStyle.success, 2, "auto_replant", self._on_auto_replant),
            ("물주기", discord.ButtonStyle.primary, 2, "water_all", self._on_water),
            ("비료주기", discord.ButtonStyle.secondary, 2, "fert_all", self._on_fertilize),
            ("수확하기", discord.ButtonStyle.secondary, 3, "harvest_all", self._on_harvest),
            ("작물판매", discord.ButtonStyle.primary, 3, "sell_all", self._on_sell),
            ("밭 확장", discord.ButtonStyle.secondary, 3, "expand", self._on_expand),
            ("새로고침", discord.ButtonStyle.secondary, 3, "refresh", self._on_refresh),
        ]
        for lbl, st, row, cid_sfx, cb in actions:
            btn = discord.ui.Button(label=lbl, style=st, row=row, custom_id=f"norosi:FarmView:{cid_sfx}")
            btn.callback = cb
            self.add_item(btn)
        _add_life_tab_switcher(self, "farm", self.guild_id, row=4)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(
                interaction, "❌ 본인 농장만 조작할 수 있습니다.", ephemeral=True
            )
            return False
        return True

    def build_embed(self) -> discord.Embed:
        ov = self.overview
        lu = ov["user"]
        now_ts = time.time()

        plot_lines = []
        ready_cnt = 0
        growing_cnt = 0
        empty_cnt = 0
        for idx, p in enumerate(lu.get("plots") or [], 1):
            sid = p.get("seed_id")
            if not sid or sid not in life_core.SEEDS:
                empty_cnt += 1
                plot_lines.append(f"`{idx}번 밭` 🟫 **비어 있음**")
            else:
                sp = life_core.SEEDS[sid]
                if float(p.get("ready_at", 0) or 0) <= now_ts:
                    ready_cnt += 1
                else:
                    growing_cnt += 1
                tags = []
                if p.get("watered"):
                    tags.append("💧물줌")
                if p.get("fertilized"):
                    tags.append("✨비료(+1)")
                tag_s = f" [{', '.join(tags)}]" if tags else ""
                plot_lines.append(f"`{idx}번 밭` {sp['emoji']} **{sp['name']}** — {_fmt_countdown(p['ready_at'], now_ts)}{tag_s}")

        seeds_owned = lu.get("seeds") or {}
        seed_txt = ", ".join(
            f"{life_core.SEEDS[k]['emoji']}{life_core.SEEDS[k]['name']}×{v}"
            for k, v in seeds_owned.items()
            if k in life_core.SEEDS
        ) or "없음"
        crops_owned = lu.get("crops") or {}
        crop_txt = ", ".join(
            f"{life_core.SEEDS[k]['emoji']}{life_core.SEEDS[k]['name']}×{v}"
            for k, v in crops_owned.items()
            if k in life_core.SEEDS
        ) or "없음"
        banner = f"\n> {self.status_msg}\n" if self.status_msg else ""

        return discord.Embed(
            title=f"🌾 {lu['name']}님의 개인 농장 (농장 Lv.{lu['farm_level']})",
            description=(
                f"• **🪙 낚시 골드:** **`{ov['gold']:,}🪙`**  ·  **💎 크리스탈:** **`{ov['crystals']:,}💎`**  ·  **밭 크기:** `{lu['plot_slots']}/6칸`\n"
                f"• **📊 밭 현황:** 🌾 수확 가능 `{ready_cnt}` · 🌱 성장 중 `{growing_cnt}` · 🟫 빈 밭 `{empty_cnt}`\n"
                f"• **🌱 보유 씨앗:** {seed_txt}\n"
                f"• **🧺 수확 작물:** {crop_txt}"
                f"{banner}\n\n"
                + "\n".join(plot_lines)
            )[:4096],
            color=0x84CC16,
            timestamp=datetime.datetime.now(core.KST),
        )

    async def _run_farm_action(self, interaction: discord.Interaction, runner):
        lock = self.get_action_lock()
        if lock.locked():
            await core.safe_send_response(interaction, "⏳ 이전 농장 작업을 처리 중입니다. 잠시만 기다려 주세요.", ephemeral=True)
            return
        async with lock:
            await core.safe_defer(interaction)
            ok, msg = await runner()
            self.status_msg = msg
            await self.refresh()
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
            if not ok:
                await interaction.followup.send(msg, ephemeral=True)

    async def _on_quick_manage(self, interaction: discord.Interaction):
        async def _act():
            h_ok, h_msg, _ = await asyncio.to_thread(life_core.harvest_plots, self.guild_id, interaction.user.id, interaction.user.display_name)
            w_ok, w_msg = await asyncio.to_thread(life_core.water_farm_plot, self.guild_id, interaction.user.id, None, interaction.user.display_name)
            parts = []
            if h_ok:
                parts.append(h_msg)
            if w_ok:
                parts.append(w_msg)
            return True, (" / ".join(parts) if parts else "ℹ️ 수확하거나 물을 줄 작물이 아직 없습니다.")
        await self._run_farm_action(interaction, _act)

    async def _on_water(self, interaction: discord.Interaction):
        await self._run_farm_action(
            interaction,
            lambda: asyncio.to_thread(life_core.water_farm_plot, self.guild_id, interaction.user.id, None, interaction.user.display_name),
        )

    async def _on_fertilize(self, interaction: discord.Interaction):
        await self._run_farm_action(
            interaction,
            lambda: asyncio.to_thread(life_core.fertilize_plot, self.guild_id, interaction.user.id, None, interaction.user.display_name),
        )

    async def _on_harvest(self, interaction: discord.Interaction):
        async def _act():
            ok, msg, _ = await asyncio.to_thread(life_core.harvest_plots, self.guild_id, interaction.user.id, interaction.user.display_name)
            return ok, msg
        await self._run_farm_action(interaction, _act)

    async def _on_sell(self, interaction: discord.Interaction):
        await self._run_farm_action(
            interaction,
            lambda: asyncio.to_thread(life_core.sell_crops, self.guild_id, interaction.user.id, "all", interaction.user.display_name),
        )

    async def _on_expand(self, interaction: discord.Interaction):
        await self._run_farm_action(
            interaction,
            lambda: asyncio.to_thread(life_core.expand_farm_plots, self.guild_id, interaction.user.id, interaction.user.display_name),
        )

    async def _on_auto_replant(self, interaction: discord.Interaction):
        await self._run_farm_action(
            interaction,
            lambda: asyncio.to_thread(
                life_core.auto_buy_and_plant_empty_plots,
                self.guild_id,
                interaction.user.id,
                None,
                interaction.user.display_name,
            ),
        )

    async def _on_refresh(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        self.status_msg = ""
        await self.refresh()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


# ==========================================
# 2. 서버 공동 농장 View
# ==========================================
class CommunityFarmView(core.SafeView):
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_overflow_menus = (
        {
            'row': 1,
            'groups': (
                ('🎁 배당·관리', ('btn_daily', 'btn_refresh')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'btn_daily': '공동 농장 일일 배당 보상을 수령합니다.',
        'btn_refresh': '공동 농장 현황을 새로고침합니다.',
    }
    _v2_collapsible_mode = "auto"
    _v2_hero_cta = ("btn_water",)
    def __init__(
        self,
        user: Optional[discord.abc.User] = None,
        guild: Optional[discord.Guild] = None,
        overview: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(timeout=300)
        self.user = user
        self.guild = guild
        self.guild_id = guild.id if guild else 0
        self.status_msg = ""
        self.overview: Dict[str, Any] = overview if overview is not None else life_core.get_life_overview(
            self.guild_id, user.id if user else 0, user.display_name if user else "주민"
        )
        _add_life_tab_switcher(self, "gfarm", self.guild_id, row=4)

    async def refresh(self):
        uid = self.user.id if self.user else 0
        uname = self.user.display_name if self.user else "주민"
        self.overview = await asyncio.to_thread(life_core.get_life_overview, self.guild_id, uid, uname)

    def build_embed(self) -> discord.Embed:
        gf = self.overview["guild_farm"]
        lvl = gf["level"]
        rem = gf["rem_exp"]
        need = gf["need_exp"]
        pct = min(100, int((rem / max(1, need)) * 100))
        filled = round(pct / 10)
        bar = "🟩" * filled + "⬜" * (10 - filled)

        rare_b = (lvl - 1) * 2
        gold_b = (lvl - 1) * 3
        att_b = lvl * 5 if gf.get("exp", 0) > 0 else 0

        today = core.get_today_str()
        u_key = str(self.user.id if self.user else 0)
        water_today = int((gf.get("water_log", {}).get(today) or {}).get(u_key, 0) or 0)
        claimed_today = bool((gf.get("daily_claimed", {}).get(today) or {}).get(u_key, False))

        contribs = sorted(
            [c for c in (gf.get("contributors") or {}).values() if isinstance(c, dict)],
            key=lambda x: -int(x.get("points", 0) or 0),
        )[:5]
        c_lines = [f"`{i}.` **{c.get('name', '주민')}** — `{c.get('points', 0):,} 기여 EXP`" for i, c in enumerate(contribs, 1)]
        c_val = "\n".join(c_lines) if c_lines else "*(기여 기록 없음)*"

        gname = self.guild.name if self.guild else "서버"
        banner = f"\n> {self.status_msg}\n" if self.status_msg else ""

        gf_ready = not (lvl <= 1 and gf.get("exp", 0) <= 0 and not gf.get("water_log"))
        div_txt = "✅ 수령 완료" if claimed_today else ("🎁 수령 가능" if gf_ready else "🔒 기여 필요")
        embed = discord.Embed(
            title=f"🌾 {gname} 서버 공동 농장 (Lv.{lvl}/10)",
            description=(
                f"• **성장도:** {bar} (`{rem}/{need} EXP` · 총 `{gf['exp']:,}`)\n"
                f"• **✨ 서버 공용 패시브 버프:** 낚시 희귀 `+{rare_b}%` · 판매골드 `+{gold_b}%` · 출석 `+{att_b}💎/일`\n"
                f"• **내 오늘 상태:** 무료 물주기 `{water_today}/3회` · 일일 수확 배당 `{div_txt}`\n"
                f"• **내 보유 재화:** 🪙 `{self.overview['gold']:,}🪙` · 💎 `{self.overview['crystals']:,}💎`"
                f"{banner}"
            )[:4096],
            color=0x22C55E,
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.add_field(name="🏆 공동 농장 기여도 TOP 5", value=c_val, inline=False)
        return embed

    async def _run_community_action(self, interaction: discord.Interaction, fn, *args):
        lock = self.get_action_lock()
        if lock.locked():
            await core.safe_send_response(interaction, "⏳ 이전 공동 농장 작업을 처리 중입니다. 잠시만 기다려 주세요.", ephemeral=True)
            return
        async with lock:
            await core.safe_defer(interaction)
            gid = self.guild_id or (interaction.guild_id or 0)
            if not self.guild_id and gid:
                self.guild_id = gid
                self.guild = self.guild or interaction.guild
            ok, msg = await asyncio.to_thread(fn, gid, *args)
            is_owner = (self.user is None) or (interaction.user.id == self.user.id)
            if is_owner:
                self.status_msg = msg
                await self.refresh()
                await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
                if not ok:
                    await interaction.followup.send(msg, ephemeral=True)
            else:
                # 다른 유저가 공동농장에 참여해도 원래 패널 주인의 상태는 오염시키지 않고 본인에게 에페메랄 안내 + 서버 현황 갱신
                await self.refresh()
                await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
                await interaction.followup.send(msg, ephemeral=True)

    @discord.ui.button(label="💧 물주기", style=discord.ButtonStyle.success, row=0)
    async def btn_water(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._run_community_action(
            interaction, life_core.contribute_community_farm, interaction.user.id, "water", interaction.user.display_name
        )

    @discord.ui.button(label="🪙 500G 기부", style=discord.ButtonStyle.primary, row=0)
    async def btn_gold(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._run_community_action(
            interaction, life_core.contribute_community_farm, interaction.user.id, "gold_donate", interaction.user.display_name
        )

    @discord.ui.button(label="💎 50개 기부", style=discord.ButtonStyle.primary, row=0)
    async def btn_crystal(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._run_community_action(
            interaction, life_core.contribute_community_farm, interaction.user.id, "crystal_donate", interaction.user.display_name
        )

    @discord.ui.button(label="🎁 일일 배당 수령", style=discord.ButtonStyle.secondary, row=1)
    async def btn_daily(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._run_community_action(
            interaction, life_core.claim_community_farm_daily, interaction.user.id, interaction.user.display_name
        )

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=1)
    async def btn_refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.status_msg = ""
        await self.refresh()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


# ==========================================
# 3. 펫 키우기 View
# ==========================================
class PetSelect(discord.ui.Select):
    def __init__(self, parent_view: "PetCareView", lu: Dict[str, Any]):
        self.parent_view = parent_view
        owned = lu.get("pets") or {}
        eq = lu.get("equipped_pet")
        opts: List[discord.SelectOption] = []
        for pid, pm in life_core.PETS.items():
            if pid == eq:
                st = f"✅ 동반중 Lv.{owned[pid]['level']}"
            elif pid in owned:
                st = f"📦 보유 Lv.{owned[pid]['level']} (장착)"
            else:
                unit = "💎" if pm["currency"] == "crystal" else "🪙"
                st = f"🛒 {pm['price']:,}{unit} 입양"
            opts.append(discord.SelectOption(
                label=f"{pm['name']} [{pm['rarity']}] ({st})"[:95],
                value=pid,
                description=pm["specialty"][:95],
                emoji=pm["emoji"],
                default=(pid == eq),
            ))
        super().__init__(
            placeholder="🐾 입양하거나 동반 장착할 펫 선택...",
            min_values=1,
            max_values=1,
            options=opts[:25],
            row=0,
            custom_id="norosi:PetCareView:pet_select",
        )

    async def callback(self, interaction: discord.Interaction):
        pv = self.parent_view
        lock = pv.get_action_lock()
        if lock.locked():
            await core.safe_send_response(interaction, "⏳ 이전 펫 작업을 처리 중입니다. 잠시만 기다려 주세요.", ephemeral=True)
            return
        async with lock:
            await core.safe_defer(interaction)
            pid = self.values[0]
            ok, msg = await asyncio.to_thread(
                life_core.adopt_pet, pv.guild_id, interaction.user.id, pid, interaction.user.display_name
            )
            pv.status_msg = msg
            await pv.refresh()
            await core.safe_edit_response(interaction, embed=pv.build_embed(), view=pv)
            if not ok:
                await interaction.followup.send(msg, ephemeral=True)


class PetCareView(core.SafeView):
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    def __init__(
        self,
        user: Optional[discord.abc.User] = None,
        guild_id: int = 0,
        overview: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(timeout=300)
        self.user = user
        self.guild_id = int(guild_id or 0)
        self.status_msg = ""
        if overview is not None:
            self.overview: Dict[str, Any] = overview
        elif user is None:
            self.overview = _empty_life_overview()
        else:
            self.overview = life_core.get_life_overview(self.guild_id, user.id, user.display_name)
        self._rebuild()

    async def refresh(self):
        uid = self.user.id if self.user else 0
        uname = self.user.display_name if self.user else "주민"
        self.overview = await asyncio.to_thread(life_core.get_life_overview, self.guild_id, uid, uname)
        self._rebuild()

    def _rebuild(self):
        self.clear_items()
        lu = self.overview["user"]
        self.add_item(PetSelect(self, lu))

        btns = [
            ("💖 일괄 돌보기", discord.ButtonStyle.success, 1, "quick_care", self._on_quick_care),
            ("🦴 간식(+35)", discord.ButtonStyle.primary, 1, "feed_food", self._on_feed_food),
            ("🐟 생선(★1~2)", discord.ButtonStyle.primary, 1, "feed_fish", self._on_feed_fish),
            ("🎾 놀아주기", discord.ButtonStyle.secondary, 1, "play", self._on_play),
            ("🛒 간식 5개 구매 (225🪙)", discord.ButtonStyle.secondary, 2, "buy_food", self._on_buy_food),
            ("🔄 새로고침", discord.ButtonStyle.secondary, 2, "refresh", self._on_refresh),
        ]
        for lbl, st, r, cid_s, cb in btns:
            b = discord.ui.Button(label=lbl, style=st, row=r, custom_id=f"norosi:PetCareView:{cid_s}")
            b.callback = cb
            self.add_item(b)
        _add_life_tab_switcher(self, "pet", self.guild_id, row=4)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인 펫만 관리할 수 있습니다.", ephemeral=True)
            return False
        return True

    def build_embed(self) -> discord.Embed:
        ov = self.overview
        lu = ov["user"]
        buffs = ov["buffs"]
        eq_pet = buffs.get("pet")
        cookable = ov.get("cookable_r1", 0) + ov.get("cookable_r2", 0)

        if eq_pet:
            eq_txt = (
                f"{eq_pet['emoji']} **{eq_pet['name']}** (`{eq_pet['rarity']}` · **Lv.{eq_pet['level']}/20** · 친밀도 `{eq_pet['intimacy']}`)\n"
                f"└ 패시브: 쿨타임 `-{eq_pet['cd_reduce']:.2f}초` · 희귀 `+{int(round(eq_pet['rare_bonus']*100))}%` · "
                f"골드 `+{int(round(eq_pet['gold_bonus']*100))}%` · 월척 `+{int(round(eq_pet['trophy_bonus']*100))}%` · 출석 `+{eq_pet['att_bonus']}💎`"
            )
        else:
            eq_txt = "*(동반 중인 펫이 없습니다)*"

        owned_lines = []
        for pid, pu in (lu.get("pets") or {}).items():
            pm = life_core.PETS.get(pid)
            if pm:
                mark = " ✅" if pid == lu.get("equipped_pet") else ""
                owned_lines.append(f"{pm['emoji']} **{pm['name']}** Lv.{pu['level']}{mark}")
        owned_str = " · ".join(owned_lines) if owned_lines else "없음"
        banner = f"\n> {self.status_msg}\n" if self.status_msg else ""

        return discord.Embed(
            title=f"🐾 {lu['name']}님의 펫 하우스 & 동반자 버프",
            description=(
                f"• **🪙 낚시 골드:** `{ov['gold']:,}🪙`  ·  **💎 크리스탈:** `{ov['crystals']:,}💎`\n"
                f"• **🦴 펫 간식:** `{lu['pet_food']:,}개`  ·  **🐟 먹이 가능 생선(★1~2 미잠금):** `{cookable:,}마리`\n"
                f"{banner}\n"
                f"**🌟 현재 동반 중인 펫**\n{eq_txt}\n\n"
                f"**📦 보유 펫 ({len(lu.get('pets') or {})}/{len(life_core.PETS)})**\n{owned_str}"
            )[:4096],
            color=0xEC4899,
            timestamp=datetime.datetime.now(core.KST),
        )

    async def _run_pet_action(self, interaction: discord.Interaction, fn, *args):
        lock = self.get_action_lock()
        if lock.locked():
            await core.safe_send_response(interaction, "⏳ 이전 펫 돌보기 작업을 처리 중입니다. 잠시만 기다려 주세요.", ephemeral=True)
            return
        async with lock:
            await core.safe_defer(interaction)
            ok, msg = await asyncio.to_thread(fn, *args)
            self.status_msg = msg
            await self.refresh()
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
            if not ok:
                await interaction.followup.send(msg, ephemeral=True)

    async def _on_quick_care(self, interaction: discord.Interaction):
        await self._run_pet_action(
            interaction, life_core.quick_care_pet, self.guild_id, interaction.user.id, interaction.user.display_name
        )

    async def _on_feed_food(self, interaction: discord.Interaction):
        await self._run_pet_action(
            interaction, life_core.feed_pet, self.guild_id, interaction.user.id, None, "pet_food", interaction.user.display_name
        )

    async def _on_feed_fish(self, interaction: discord.Interaction):
        await self._run_pet_action(
            interaction, life_core.feed_pet, self.guild_id, interaction.user.id, None, "fish", interaction.user.display_name
        )

    async def _on_play(self, interaction: discord.Interaction):
        await self._run_pet_action(
            interaction, life_core.play_pet, self.guild_id, interaction.user.id, None, interaction.user.display_name
        )

    async def _on_buy_food(self, interaction: discord.Interaction):
        await self._run_pet_action(
            interaction, life_core.buy_pet_food, self.guild_id, interaction.user.id, 5, interaction.user.display_name
        )

    async def _on_refresh(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        self.status_msg = ""
        await self.refresh()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


# ==========================================
# 4. 생선 요리 & 버프 View
# ==========================================
class CookRecipeSelect(discord.ui.Select):
    def __init__(self, parent_view: "CookingView"):
        self.parent_view = parent_view
        opts: List[discord.SelectOption] = []
        action_suffix = "조리+즉시취식" if parent_view.auto_eat else "조리(보관)"
        for rid, rec in life_core.RECIPES.items():
            ready = life_core.can_cook_recipe(parent_view.overview, rid)
            badge = "✅가능" if ready else "⏳재료확인"
            opts.append(discord.SelectOption(
                label=f"[{badge}] {rec['name']} ({action_suffix})"[:95],
                value=rid,
                description=rec["desc"][:95],
                emoji=rec["emoji"],
            ))
        super().__init__(
            placeholder=f"🍳 레시피 선택 ({action_suffix})...",
            min_values=1,
            max_values=1,
            options=opts[:25],
            row=0,
            custom_id="norosi:CookingView:cook_select",
        )

    async def callback(self, interaction: discord.Interaction):
        pv = self.parent_view
        lock = pv.get_action_lock()
        if lock.locked():
            await core.safe_send_response(interaction, "⏳ 이전 요리 작업을 처리 중입니다. 잠시만 기다려 주세요.", ephemeral=True)
            return
        async with lock:
            await core.safe_defer(interaction)
            rid = self.values[0]
            if pv.auto_eat:
                ok, msg = await asyncio.to_thread(
                    life_core.cook_and_consume_recipe, pv.guild_id, interaction.user.id, rid, interaction.user.display_name
                )
            else:
                ok, msg = await asyncio.to_thread(
                    life_core.cook_recipe, pv.guild_id, interaction.user.id, rid, 1, interaction.user.display_name
                )
            pv.status_msg = msg
            await pv.refresh()
            await core.safe_edit_response(interaction, embed=pv.build_embed(), view=pv)
            if not ok:
                await interaction.followup.send(msg, ephemeral=True)


class EatDishSelect(discord.ui.Select):
    def __init__(self, parent_view: "CookingView", dishes: Dict[str, int]):
        self.parent_view = parent_view
        opts: List[discord.SelectOption] = []
        for rid, cnt in dishes.items():
            rec = life_core.RECIPES.get(rid)
            if rec and cnt > 0:
                opts.append(discord.SelectOption(
                    label=f"🍽️ {rec['name']} 먹기 (보유 {cnt}개)"[:95],
                    value=rid,
                    description=rec["desc"][:95],
                    emoji=rec["emoji"],
                ))
        if not opts:
            opts.append(discord.SelectOption(
                label="보유 중인 요리가 없습니다",
                value="__none__",
                description="상단 레시피에서 먼저 조리하세요",
                emoji="🍽️",
            ))
        super().__init__(
            placeholder="🍽️ 먹어서 버프를 활성화할 완성 요리 선택...",
            min_values=1,
            max_values=1,
            options=opts[:25],
            row=1,
            custom_id="norosi:CookingView:eat_select",
        )

    async def callback(self, interaction: discord.Interaction):
        pv = self.parent_view
        rid = self.values[0]
        if rid == "__none__":
            await core.safe_send_response(interaction, "🍳 보유 중인 요리가 없습니다.", ephemeral=True)
            return
        lock = pv.get_action_lock()
        if lock.locked():
            await core.safe_send_response(interaction, "⏳ 이전 요리 작업을 처리 중입니다. 잠시만 기다려 주세요.", ephemeral=True)
            return
        async with lock:
            await core.safe_defer(interaction)
            ok, msg = await asyncio.to_thread(life_core.consume_dish, pv.guild_id, interaction.user.id, rid, interaction.user.display_name)
            pv.status_msg = msg
            await pv.refresh()
            await core.safe_edit_response(interaction, embed=pv.build_embed(), view=pv)
            if not ok:
                await interaction.followup.send(msg, ephemeral=True)


class CookingView(core.SafeView):
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_hero_cta = ("norosi:CookingView:toggle_auto_eat",)
    def __init__(
        self,
        user: Optional[discord.abc.User] = None,
        guild_id: int = 0,
        overview: Optional[Dict[str, Any]] = None,
        auto_eat: bool = False,
    ):
        super().__init__(timeout=300)
        self.user = user
        self.guild_id = int(guild_id or 0)
        self.status_msg = ""
        self.auto_eat = auto_eat
        if overview is not None:
            self.overview: Dict[str, Any] = overview
        elif user is None:
            self.overview = _empty_life_overview()
        else:
            self.overview = life_core.get_life_overview(self.guild_id, user.id, user.display_name)
        self._rebuild()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        if not msg:
            return
        for row in getattr(msg, "components", []) or []:
            for comp in getattr(row, "children", []) or []:
                cid = str(getattr(comp, "custom_id", "") or "")
                lbl = str(getattr(comp, "label", "") or "")
                if cid == "norosi:CookingView:toggle_auto_eat" or "즉시 취식:" in lbl or "보관 모드" in lbl:
                    self.auto_eat = ": ON" in lbl
        self._rebuild()

    async def refresh(self):
        uid = self.user.id if self.user else 0
        uname = self.user.display_name if self.user else "주민"
        self.overview = await asyncio.to_thread(life_core.get_life_overview, self.guild_id, uid, uname)
        self._rebuild()

    def _rebuild(self):
        self.clear_items()
        lu = self.overview["user"]
        self.add_item(CookRecipeSelect(self))
        self.add_item(EatDishSelect(self, lu.get("dishes") or {}))
        btn_auto = discord.ui.Button(
            label="⚡ 즉시 취식: ON" if self.auto_eat else "📦 조리 후 보관",
            style=discord.ButtonStyle.success if self.auto_eat else discord.ButtonStyle.primary,
            row=2,
            custom_id="norosi:CookingView:toggle_auto_eat",
        )
        btn_auto.callback = self._on_toggle_auto_eat
        self.add_item(btn_auto)
        btn_ref = discord.ui.Button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=2, custom_id="norosi:CookingView:refresh")
        btn_ref.callback = self._on_refresh
        self.add_item(btn_ref)
        _add_life_tab_switcher(self, "cook", self.guild_id, row=4)

    async def _on_toggle_auto_eat(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        self.auto_eat = not self.auto_eat
        self.status_msg = "⚡ 즉시 취식 모드 ON" if self.auto_eat else "📦 조리 후 보관 모드"
        self._rebuild()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인 주방만 이용할 수 있습니다.", ephemeral=True)
            return False
        return True

    def build_embed(self) -> discord.Embed:
        ov = self.overview
        lu = ov["user"]
        buffs = ov["buffs"]
        r1, r2 = ov.get("cookable_r1", 0), ov.get("cookable_r2", 0)
        crops_owned = lu.get("crops") or {}
        crop_txt = ", ".join(
            f"{life_core.SEEDS[k]['emoji']}{life_core.SEEDS[k]['name']}×{v}"
            for k, v in crops_owned.items()
            if k in life_core.SEEDS
        ) or "없음"
        dishes_owned = lu.get("dishes") or {}
        dish_txt = ", ".join(
            f"{life_core.RECIPES[k]['emoji']}{life_core.RECIPES[k]['name']}×{v}"
            for k, v in dishes_owned.items()
            if k in life_core.RECIPES
        ) or "없음"

        recipe_lines = [f"• {r['emoji']} **{r['name']}** — {r['desc']}" for r in life_core.RECIPES.values()]
        active_lines = buffs.get("summary_lines") or ["*(현재 적용 중인 생활·요리 버프가 없습니다)*"]
        banner = f"\n> {self.status_msg}\n" if self.status_msg else ""

        embed = discord.Embed(
            title=f"🍳 {lu['name']}님의 세카이 주방 & 통합 생활 버프",
            description=(
                f"• **🐟 요리 가능 물고기(미잠금):** ★1 `{r1}마리` · ★2 `{r2}마리` *(★3~★5·잠금 어종 보호)*\n"
                f"• **🌾 보유 농작물:** {crop_txt}\n"
                f"• **🍱 보관 중인 요리:** {dish_txt}"
                f"{banner}\n\n"
                "**📜 레시피 카탈로그**\n" + "\n".join(recipe_lines)
            )[:4096],
            color=0xF97316,
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.add_field(
            name="⚡ 현재 활성 통합 버프 (요리 + 펫 + 서버 공동 농장)",
            value="\n".join(f"• {ln}" for ln in active_lines)
            + f"\n└ **합산:** 쿨타임 `-{buffs['cooldown_reduce']:.2f}초` · 희귀 `+{int(round(buffs['rare_bonus']*100))}%` · "
            f"크기 `+{int(round(buffs['size_bonus']*100))}%` · 월척 `+{int(round(buffs['trophy_bonus']*100))}%` · "
            f"골드 `+{int(round(buffs['gold_bonus']*100))}%` · 출석 `+{buffs['attendance_total_bonus']}💎`",
            inline=False,
        )
        return embed

    async def _on_refresh(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        self.status_msg = ""
        await self.refresh()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


# ==========================================
# 5. 생활 통합 대시보드 View
# ==========================================
class LifeDashboardView(core.SafeView):
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_overflow_menus = (
        {
            'row': 0,
            'groups': (
                ('🧭 생활 메뉴', ('btn_pet', 'btn_cook', 'btn_refresh')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'btn_pet': '내 펫 돌보기 화면을 엽니다.',
        'btn_cook': '요리 및 버프 제작 화면을 엽니다.',
        'btn_refresh': '생활 대시보드를 새로고침합니다.',
    }
    _v2_hero_cta = ("btn_farm",)
    def __init__(
        self,
        user: Optional[discord.abc.User] = None,
        guild: Optional[discord.Guild] = None,
        overview: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(timeout=300)
        self.user = user
        self.guild = guild
        self.guild_id = guild.id if guild else 0
        if overview is not None:
            self.overview: Dict[str, Any] = overview
        elif user is None:
            self.overview = _empty_life_overview()
        else:
            self.overview = life_core.get_life_overview(self.guild_id, user.id, user.display_name)

    def build_embed(self) -> discord.Embed:
        ov = self.overview
        lu = ov["user"]
        gf = ov["guild_farm"]
        buffs = ov["buffs"]
        now_ts = time.time()

        ready_cnt = sum(1 for p in (lu.get("plots") or []) if p.get("seed_id") and p.get("ready_at", 0) <= now_ts)
        growing_cnt = sum(1 for p in (lu.get("plots") or []) if p.get("seed_id") and p.get("ready_at", 0) > now_ts)
        pet = buffs.get("pet")
        pet_str = f"{pet['emoji']} **{pet['name']} Lv.{pet['level']}**" if pet else "미장착"

        embed = discord.Embed(
            title=f"🌿 {lu['name']}님의 생활 컨텐츠 종합 허브",
            description=(
                f"• **💰 보유 재화:** 🪙 `{ov['gold']:,}🪙` · 💎 `{ov['crystals']:,}💎`\n"
                f"• **🌾 개인 농장 (Lv.{lu['farm_level']}):** 밭 `{lu['plot_slots']}칸` (수확 가능 `{ready_cnt}` · 성장중 `{growing_cnt}`)\n"
                f"• **🤝 서버 공동 농장 (Lv.{gf['level']}/10):** 공용 희귀 `+{(gf['level']-1)*2}%` · 골드 `+{(gf['level']-1)*3}%` · 출석 `+{gf['level']*5 if gf['exp']>0 else 0}💎`\n"
                f"• **🐾 동반 펫:** {pet_str} · 간식 `{lu['pet_food']}개`\n"
                f"• **🍳 요리 & 활성 버프:** 요리 `{sum((lu.get('dishes') or {}).values())}개` · 활성 버프 `{len(buffs.get('active_dishes') or [])}/3종`\n"
                f"• **⚡ 현재 통합 보정:** 쿨타임 `-{buffs['cooldown_reduce']:.2f}초` · 희귀 `+{int(round(buffs['rare_bonus']*100))}%` · 골드 `+{int(round(buffs['gold_bonus']*100))}%` · 출석 `+{buffs['attendance_total_bonus']}💎`"
            ),
            color=0x10B981,
            timestamp=datetime.datetime.now(core.KST),
        )
        return embed

    @discord.ui.button(label="🌾 개인 농장", style=discord.ButtonStyle.success, row=0)
    async def btn_farm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        gid = self.guild_id or (interaction.guild_id or 0)
        ov = await asyncio.to_thread(
            life_core.get_life_overview, gid, interaction.user.id, interaction.user.display_name
        )
        v = FarmView(interaction.user, gid, overview=ov)
        msg = await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)
        v.message = msg

    @discord.ui.button(label="🤝 공동 농장", style=discord.ButtonStyle.primary, row=0)
    async def btn_gfarm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        gid = interaction.guild.id if interaction.guild else (self.guild_id or (interaction.guild_id or 0))
        ov = await asyncio.to_thread(
            life_core.get_life_overview, gid, interaction.user.id, interaction.user.display_name
        )
        v = CommunityFarmView(interaction.user, interaction.guild, overview=ov)
        msg = await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)
        v.message = msg

    @discord.ui.button(label="🐾 펫", style=discord.ButtonStyle.primary, row=0)
    async def btn_pet(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        gid = self.guild_id or (interaction.guild_id or 0)
        ov = await asyncio.to_thread(
            life_core.get_life_overview, gid, interaction.user.id, interaction.user.display_name
        )
        v = PetCareView(interaction.user, gid, overview=ov)
        msg = await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)
        v.message = msg

    @discord.ui.button(label="🍳 요리 & 버프", style=discord.ButtonStyle.secondary, row=1)
    async def btn_cook(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        gid = self.guild_id or (interaction.guild_id or 0)
        ov = await asyncio.to_thread(
            life_core.get_life_overview, gid, interaction.user.id, interaction.user.display_name
        )
        v = CookingView(interaction.user, gid, overview=ov)
        msg = await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)
        v.message = msg

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=1)
    async def btn_refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        gid = self.guild_id or (interaction.guild_id or 0)
        self.guild_id = gid
        target = self.user or interaction.user
        self.overview = await asyncio.to_thread(
            life_core.get_life_overview, gid, target.id, target.display_name
        )
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


# ==========================================
# 6. Cog 등록 (/생활 그룹 + !단축어)
# ==========================================
class LifeGroupCog(commands.GroupCog, name="생활", description="🌾 개인 농장 · 서버 공동 농장 · 펫 키우기 · 생선 요리 & 낚시/출석 버프"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="대시보드", description="🌿 농장 · 공동농장 · 펫 · 요리 통합 생활 현황판을 엽니다.")
    async def life_dashboard(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        ov = await asyncio.to_thread(
            life_core.get_life_overview, interaction.guild_id or 0, interaction.user.id, interaction.user.display_name
        )
        view = LifeDashboardView(interaction.user, interaction.guild, overview=ov)
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        view.message = msg

    @app_commands.command(name="농장", description="🌾 나만의 개인 밭에 씨앗을 심고 물주기·비료·수확·판매를 진행합니다.")
    async def life_farm(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        gid = interaction.guild_id or 0
        ov = await asyncio.to_thread(
            life_core.get_life_overview, gid, interaction.user.id, interaction.user.display_name
        )
        view = FarmView(interaction.user, gid, overview=ov)
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        view.message = msg

    @app_commands.command(name="공동농장", description="🤝 서버 전체 유저와 함께 가꾸는 서버 공동 농장(Lv.1~10 · 일일 배당 · 공용 버프)을 엽니다.")
    async def life_guild_farm(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        ov = await asyncio.to_thread(
            life_core.get_life_overview, interaction.guild_id or 0, interaction.user.id, interaction.user.display_name
        )
        view = CommunityFarmView(interaction.user, interaction.guild, overview=ov)
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        view.message = msg

    @app_commands.command(name="펫", description="🐾 6종의 펫을 입양·육성하고 낚시 및 출석체크 패시브 버프를 받습니다.")
    async def life_pet(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        gid = interaction.guild_id or 0
        ov = await asyncio.to_thread(
            life_core.get_life_overview, gid, interaction.user.id, interaction.user.display_name
        )
        view = PetCareView(interaction.user, gid, overview=ov)
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        view.message = msg

    @app_commands.command(name="요리", description="🍳 미잠금 ★1~2 물고기와 농작물로 요리를 만들어 낚시/출석 버프를 얻습니다.")
    async def life_cook(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        gid = interaction.guild_id or 0
        ov = await asyncio.to_thread(
            life_core.get_life_overview, gid, interaction.user.id, interaction.user.display_name
        )
        view = CookingView(interaction.user, gid, overview=ov)
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        view.message = msg

    @app_commands.command(name="버프", description="⚡ 현재 나에게 적용 중인 펫 · 공동 농장 · 요리 통합 버프를 확인합니다.")
    async def life_buffs(self, interaction: discord.Interaction):
        await core.safe_defer(interaction, ephemeral=True)
        ov = await asyncio.to_thread(
            life_core.get_life_overview, interaction.guild_id or 0, interaction.user.id, interaction.user.display_name
        )
        buffs = ov["buffs"]
        lines = buffs.get("summary_lines") or ["*(현재 활성화된 생활 버프가 없습니다. 펫을 입양하거나 요리를 먹어보세요!)*"]
        embed = discord.Embed(
            title=f"⚡ {interaction.user.display_name}님의 실시간 생활 통합 버프",
            description="\n".join(f"• {ln}" for ln in lines)
            + f"\n\n**📊 합산 효과**\n"
            f"• 낚시 출조 쿨타임: **`-{buffs['cooldown_reduce']:.2f}초`**\n"
            f"• 희귀 어종 확률: **`+{int(round(buffs['rare_bonus']*100))}%`**  ·  체장/무게: **`+{int(round(buffs['size_bonus']*100))}%`**\n"
            f"• 월척 확률: **`+{int(round(buffs['trophy_bonus']*100))}%`**  ·  판매 골드: **`+{int(round(buffs['gold_bonus']*100))}%`**\n"
            f"• 출석체크 보너스: **`+{buffs['attendance_total_bonus']:,}💎`** *(펫+공동농장 `{buffs['attendance_passive_bonus']}💎` + 요리 `{buffs['attendance_dish_bonus']}💎`)*",
            color=0xF59E0B,
            timestamp=datetime.datetime.now(core.KST),
        )
        await core.send_v2(interaction.followup, embed=embed, ephemeral=True)


class LifeStandaloneCog(commands.Cog):
    """생활 보조 Cog"""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

async def setup(bot: commands.Bot):
    await bot.add_cog(LifeGroupCog(bot))
    await bot.add_cog(LifeStandaloneCog(bot))
