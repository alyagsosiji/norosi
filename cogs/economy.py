"""
cogs/economy.py - 통합 경제 & 커스터마이징 Cog (#2)
- 통합 프로필 카드 PNG (/프로필카드, /경제 프로필카드)
- 칭호 상점 & 업적 배지 (/경제 칭호)
- 크리스탈 송금 & 세금 (/경제 송금)
- 통합 자산 랭킹 (/경제 랭킹)
"""

from __future__ import annotations

import asyncio
import datetime
from typing import Any, Dict, List, Optional

import discord
from discord import app_commands
from discord.ext import commands

import core
import economy_core


def build_profile_card_embed(stats: Dict[str, Any], target_user: Any = None) -> discord.Embed:
    title_info = stats["title"]
    badges = stats.get("badges") or []
    badge_str = " ".join(f"{b['emoji']} `{b['name']}`" for b in badges) if badges else "*(아직 획득한 업적 배지가 없습니다)*"
    tier_rank = stats.get("tier_rank", "C")
    net_worth = stats.get("net_worth", stats.get("crystals", 0))
    partner_name = stats.get("partner_name") or "솔로"
    owned_titles_cnt = len(stats.get("owned_titles") or ["newbie"])
    total_titles_cnt = len(economy_core.TITLES)

    theme_meta = stats.get("profile_theme_meta") or economy_core.PROFILE_THEMES["default"]
    showcase_summary = stats.get("showcase_summary") or "🎤 프세카 대표 쇼케이스"
    mp = stats.get("daily_mission_pass") or {}

    sek = stats["sekai"]
    gen = stats["genshin"]
    hsr = stats["hsr"]
    fl = stats["fishing_life"]

    art_txt = (
        f"`{gen['best_art']['name']}` ({gen['best_art']['grade']}, CV `{gen['best_art']['cv']}`)"
        if gen.get("best_art") else "미보유"
    )
    rel_txt = (
        f"`{hsr['best_relic']['name']}` ({hsr['best_relic']['grade']}, RV `{hsr['best_relic']['rv']}`)"
        if hsr.get("best_relic") else "미보유"
    )
    best_fish_txt = (
        f"`{fl['best_fish_name']}` (`{fl['best_fish_cm']:.1f}cm`)"
        if fl.get("best_fish_cm", 0) > 0 else "기록 없음"
    )

    gen_guar = "확정" if gen.get("guaranteed_char") else "반천장"
    hsr_guar = "확정" if hsr.get("guaranteed_char") else "반천장"
    embed_rgb = (
        stats.get("custom_bg_rgb")
        or (theme_meta.get("rgb", title_info.get("rgb", (56, 189, 248))) if stats.get("profile_theme", "default") != "default" else title_info.get("rgb", (56, 189, 248)))
    )
    partner_id = str(stats.get("partner_id") or "").strip()
    partner_disp = f"<@{partner_id}>" if partner_id.isdigit() else f"`{partner_name}`"
    custom_hex = str(stats.get("custom_bg_hex") or "").strip()
    theme_disp = f"{theme_meta['emoji']} **`{theme_meta['name']}`**" + (f" (`{custom_hex}`)" if custom_hex else "")
    gf_lvl_val = int(fl.get("guild_farm_level", 0) or 0)
    gf_disp = f"Lv.{gf_lvl_val}" if gf_lvl_val > 0 else "미개설"

    embed = discord.Embed(
        title=f"{title_info['emoji']} {title_info['tag']} {stats['user_name']}님의 통합 프로필 카드  ·  🏆 RANK {tier_rank}",
        description=(
            f"• **💎 크리스탈:** **`{stats['crystals']:,}💎`**  ·  **🪙 골드:** **`{stats['fish_gold']:,}G`**  ·  **💰 순자산:** **`{net_worth:,}💎`**\n"
            f"• **📅 출석:** 누적 **`{stats['att_total']:,}일`** · 연속 **`{stats['att_streak']:,}일 🔥`** (최고 `{stats['att_max_streak']:,}일`)  ·  **💞 파트너:** {partner_disp}\n"
            f"• **🎨 카드 테마:** {theme_disp}  ·  **🖼️ 대표 전시:** {showcase_summary}\n"
            f"• **🏅 업적 배지 ({len(badges)}/{len(economy_core.BADGE_CATALOG)}) · 칭호 ({owned_titles_cnt}/{total_titles_cnt}):** {badge_str}"
        ),
        color=discord.Color.from_rgb(*embed_rgb),
        timestamp=datetime.datetime.now(core.KST),
    )
    embed.add_field(
        name="🎶 프로세카 / 🌠 원신 / 🚄 스타레일",
        value=(
            f"• **프로세카 (Rank.{sek.get('player_rank', 1)}):** 뽑기 `{sek.get('total_pulls', 0):,}회` · 도감 `{sek['unique_cards']:,}/{sek.get('total_db_cards', 0):,}종({sek.get('collect_pct', 0):.1f}%)` · ★4 `{sek['star4_count']}종` · 생일 `{sek.get('bday_count', 0)}종` · 오시 `{sek['oshi']}` · 덱 `{sek['deck_power']:,}`\n"
            f"• **원신:** 기원 `{gen['total_pulls']:,}회` · ★5 `{gen['star5_count']}종` · 스택 `캐릭 {gen.get('pity_char', 0)}/90({gen_guar}) · 무기 {gen.get('pity_weapon', 0)}/80` · 성유물 {art_txt}\n"
            f"• **스타레일:** 워프 `{hsr['total_pulls']:,}회` · ★5 `{hsr['star5_count']}종` · 스택 `캐릭 {hsr.get('pity_char', 0)}/90({hsr_guar}) · 광추 {hsr.get('pity_lc', 0)}/80` · 상시 `{min(300, hsr.get('standard_pulls', 0))}/300` · 유물 {rel_txt}"
        ),
        inline=False,
    )
    embed.add_field(
        name="🎣 낚시 & 🌾 생활 라이프",
        value=(
            f"• **낚시 Lv.{fl['level']}:** `{fl['catches']:,}마리` · 도감 `{fl['dex_owned']:,}/{fl['dex_total']:,}종` · 최장 {best_fish_txt} · 장비 `{fl['rod_name']}`\n"
            f"• **생활 & 루틴:** 펫 `{fl['pet_label']}` · 개인농장 `Lv.{fl['farm_level']}` · 공동농장 `{gf_disp}` · 오늘목표 `{fl.get('todo_total_done', 0):,}건` · 타인의 삶 `{fl.get('other_life_endings', 0):,}종`"
        ),
        inline=False,
    )
    if mp and isinstance(mp.get("missions"), list):
        m_chips = " · ".join(
            f"{'✅' if m['done'] else '⬜'} `{m.get('short') or m['label'].split(' ')[0]}`"
            for m in mp["missions"]
        )
        if mp.get("claimed_today"):
            pass_status = "✅ **오늘 패스 보상 수령 완료**"
        elif mp.get("can_claim"):
            pass_status = f"🎁 **보상 수령 가능 (`+{mp.get('reward_crystals', 150)}💎` + 스탬프)**"
        else:
            pass_status = f"⏳ **진행 중 (`{mp.get('completed_count', 0)}/4` 완료 · 3개 이상 달성 시 보상)**"
        embed.add_field(
            name=f"🎫 오늘의 일일 미션 통합 패스 (누적 스탬프: {mp.get('stamp_total', 0)}개)",
            value=f"• {m_chips}\n• 상태: {pass_status}",
            inline=False,
        )
    if stats.get("newly_unlocked_titles"):
        un_txt = ", ".join(
            f"{economy_core.TITLES[t]['emoji']} {economy_core.TITLES[t]['name']}"
            for t in stats["newly_unlocked_titles"]
            if t in economy_core.TITLES
        )
        if un_txt:
            embed.add_field(name="🎉 새 업적 칭호 자동 해금!", value=un_txt, inline=False)

    return embed


class ProfileCardView(core.SafeView):
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    """통합 PNG 프로필 카드 하단 빠른 액션 뷰"""
    _v2_hero_cta = ("daily_pass_btn", "refresh_btn")
    _v2_overflow_menus = (
        {
            "row": 0,
            "groups": (
                ("🎨 프로필 꾸미기", ("titles", "oshi", "card_custom", "cycle_showcase")),
                ("🎤 프로세카", ("sekai_prof", "pjsk_cuff")),
            ),
        },
    )
    _v2_overflow_descriptions = {
        "titles": "칭호·테마 상점을 엽니다.",
        "oshi": "대표 오시 캐릭터를 설정합니다.",
        "card_custom": "프로필 카드 배경을 꾸밉니다.",
        "cycle_showcase": "대표 쇼케이스 카드를 전환합니다.",
        "sekai_prof": "프로세카 상세 프로필을 엽니다.",
        "pjsk_cuff": "프로세카 명함 카드를 생성합니다.",
    }

    def __init__(self, user: Optional[discord.abc.User] = None, guild_id: int = 0):
        super().__init__(timeout=None)
        self.user = user
        self.guild_id = guild_id

    async def _render_and_edit_card(self, interaction: discord.Interaction, target: discord.abc.User):
        gid = self.guild_id or (interaction.guild.id if interaction.guild else 0)
        stats, png_buf = await economy_core.build_unified_profile_card_bytes(target, guild_id=gid)
        embed = build_profile_card_embed(stats, target)
        if png_buf is not None:
            file = discord.File(fp=png_buf, filename="profile_card.png")
            embed.set_image(url="attachment://profile_card.png")
            await core.safe_edit_response(interaction, embed=embed, attachments=[file], view=self)
        else:
            await core.safe_edit_response(interaction, embed=embed, attachments=[], view=self)

    @discord.ui.button(
        label="🔄 새로고침",
        style=discord.ButtonStyle.primary,
        row=0,
        custom_id="norosi:ProfileCardView:refresh",
    )
    async def refresh_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            await core.safe_defer(interaction)
            target = self.user or interaction.user
            await self._render_and_edit_card(interaction, target)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="프로필 카드 새로고침"), ephemeral=True)

    @discord.ui.button(
        label="🏷️ 칭호·테마",
        style=discord.ButtonStyle.success,
        row=0,
        custom_id="norosi:ProfileCardView:titles",
    )
    async def title_shop_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            await core.safe_defer(interaction)
            gid = interaction.guild.id if interaction.guild else self.guild_id
            stats = await asyncio.to_thread(
                economy_core.get_title_shop_state,
                gid,
                interaction.user.id,
                interaction.user.display_name,
            )
            view = TitleStudioView(interaction.user, gid, stats=stats)
            embed = view.build_embed()
            await core.send_v2(interaction.followup, embed=embed, view=view)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="칭호·테마 스튜디오를 여는"), ephemeral=True)

    @discord.ui.button(
        label="💖 오시설정",
        style=discord.ButtonStyle.secondary,
        row=0,
        custom_id="norosi:ProfileCardView:oshi",
    )
    async def oshi_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            from cogs.dashboard import OshiQuickSelectView
            uid_str = str(interaction.user.id)
            u_data = core.safe_get_dict(core.get_cached_data_ro(), "user_profiles", uid_str)
            cur_oshi = u_data.get("oshi") or "미설정"
            embed = discord.Embed(
                title="💖 내 최애(오시) 캐릭터 빠른 설정",
                description=(
                    f"현재 설정된 최애 캐릭터: **`{cur_oshi}`**"
                ),
                color=0xF472B6,
            )
            await core.safe_send_response(
                interaction,
                embed=embed,
                view=OshiQuickSelectView(interaction.user),
                ephemeral=True,
            )
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="최애(오시) 설정 화면을 여는"), ephemeral=True)

    @discord.ui.button(
        label="🎸 프세카",
        style=discord.ButtonStyle.secondary,
        row=1,
        custom_id="norosi:ProfileCardView:sekai_prof",
    )
    async def sekai_prof_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            gacha_cog = interaction.client.get_cog("GachaCog")
            target = self.user or interaction.user
            if gacha_cog and hasattr(gacha_cog, "my_profile_cmd"):
                await gacha_cog.my_profile_cmd.callback(gacha_cog, interaction, target)
            else:
                await core.safe_send_response(interaction, "❌ 프로세카 모듈을 불러올 수 없습니다.", ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="프로세카 프로필 조회"), ephemeral=True)

    @discord.ui.button(
        label="🏆 쇼케이스",
        style=discord.ButtonStyle.secondary,
        row=1,
        custom_id="norosi:ProfileCardView:showcase",
    )
    async def showcase_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            await core.safe_defer(interaction)
            from cogs import routine
            target = self.user or interaction.user
            gid = self.guild_id or (interaction.guild.id if interaction.guild else 0)
            view = routine.ShowcaseView(target, gid)
            embed = view.build_embed()
            await core.send_v2(interaction.followup, embed=embed, view=view)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="수집품 쇼케이스 조회"), ephemeral=True)

    @discord.ui.button(
        label="🎁 일일패스 보상",
        style=discord.ButtonStyle.success,
        row=2,
        custom_id="norosi:ProfileCardView:daily_pass",
    )
    async def daily_pass_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            await core.safe_defer(interaction)
            gid = self.guild_id or (interaction.guild.id if interaction.guild else 0)
            ok, msg, _ = await asyncio.to_thread(
                economy_core.claim_daily_mission_pass_reward,
                gid,
                interaction.user.id,
                interaction.user.display_name,
            )
            if ok and (self.user is None or self.user.id == interaction.user.id):
                await self._render_and_edit_card(interaction, interaction.user)
            await interaction.followup.send(msg, ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="일일미션 패스 보상 수령"), ephemeral=True)

    @discord.ui.button(
        label="🪪 프세카명함",
        style=discord.ButtonStyle.primary,
        row=1,
        custom_id="norosi:ProfileCardView:pjsk_cuff",
    )
    async def pjsk_cuff_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            await core.safe_defer(interaction)
            target = self.user or interaction.user
            gid = self.guild_id or (interaction.guild.id if interaction.guild else 0)
            stats, png_buf = await economy_core.build_proseka_custom_profile_bytes(target, guild_id=gid)
            sek = stats.get("sekai") or {}
            t_info = stats.get("title") or {}
            accent_rgb = stats.get("custom_bg_rgb") or stats.get("profile_theme_meta", {}).get("rgb", (56, 189, 248))
            cuff_embed = discord.Embed(
                title=f"🪪 {t_info.get('emoji', '🎤')} {stats.get('user_name', '유저')}님의 프로세카 커스텀 명함",
                description=(
                    f"• **최애(오시):** **`{sek.get('oshi', '미설정')}`**  ·  **플레이어 랭크:** **`Rank.{sek.get('player_rank', 1)}`**\n"
                    f"• **5인 유닛 덱 종합력:** **`⚔️ {sek.get('deck_power', 0):,}`**  ·  **도감 수집률:** **`{sek.get('collect_pct', 0):.1f}%`** (`{sek.get('unique_cards', 0)}종`)\n"
                    f"• **캐랭 칭호 깃발:** `{sek.get('rank_flag_line') or '미장착'}`"
                ),
                color=discord.Color.from_rgb(*accent_rgb),
                timestamp=datetime.datetime.now(core.KST),
            )
            if png_buf is not None:
                file = discord.File(fp=png_buf, filename="proseka_custom_profile.png")
                cuff_embed.set_image(url="attachment://proseka_custom_profile.png")
                await core.send_v2(interaction.followup, embed=cuff_embed, file=file)
            else:
                await core.send_v2(interaction.followup, embed=cuff_embed)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="프로세카 커스텀 명함 생성"), ephemeral=True)

    @discord.ui.button(
        label="🖼️ 대표카드 전환",
        style=discord.ButtonStyle.secondary,
        row=3,
        custom_id="norosi:ProfileCardView:cycle_showcase",
    )
    async def cycle_showcase_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            if self.user and interaction.user.id != self.user.id:
                await core.safe_send_response(interaction, "❌ 본인의 프로필 대표 쇼케이스만 전환할 수 있습니다.", ephemeral=True)
                return
            await core.safe_defer(interaction)
            gid = self.guild_id or (interaction.guild.id if interaction.guild else 0)
            _, msg = await asyncio.to_thread(
                economy_core.cycle_user_showcase_mode,
                gid,
                interaction.user.id,
                None,
                interaction.user.display_name,
            )
            await self._render_and_edit_card(interaction, interaction.user)
            await interaction.followup.send(msg, ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="대표 쇼케이스 전환"), ephemeral=True)

    @discord.ui.button(
        label="📊 가챠 성적표",
        style=discord.ButtonStyle.secondary,
        row=2,
        custom_id="norosi:ProfileCardView:gacha_report",
    )
    async def gacha_report_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            await core.safe_defer(interaction, ephemeral=True)
            target = self.user or interaction.user
            gid = self.guild_id or (interaction.guild.id if interaction.guild else 0)
            data = await asyncio.to_thread(core.load_data)
            report = economy_core.build_gacha_report_stats(data, gid, target.id, target.display_name)
            rv = GachaReportView(target, gid, report=report)
            await core.send_v2(interaction.followup, embed=rv.build_embed(), view=rv, ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="가챠 성적표 조회"), ephemeral=True)

    @discord.ui.button(
        label="🎨 배경 커스텀",
        style=discord.ButtonStyle.secondary,
        row=3,
        custom_id="norosi:ProfileCardView:card_custom",
    )
    async def card_custom_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            if self.user and interaction.user.id != self.user.id:
                await core.safe_send_response(interaction, "❌ 본인의 프로필 카드만 커스텀할 수 있습니다.", ephemeral=True)
                return
            await core.safe_defer(interaction, ephemeral=True)
            gid = self.guild_id or (interaction.guild.id if interaction.guild else 0)
            data = await asyncio.to_thread(core.load_data)
            u_prof = core.safe_get_dict(data, "user_profiles", str(interaction.user.id))
            cv = ProfileCardCustomView(
                interaction.user,
                gid,
                cur_hex=str(u_prof.get("profile_custom_bg_hex") or ""),
                cur_game=str(u_prof.get("profile_primary_game") or "sekai"),
                parent_card_view=self,
                parent_message=interaction.message,
            )
            await core.send_v2(interaction.followup, embed=cv.build_embed(), view=cv, ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="카드 커스텀 화면을 여는"), ephemeral=True)

    @discord.ui.select(
        cls=discord.ui.UserSelect,
        placeholder="👤 다른 멤버의 프로필 카드로 전환...",
        min_values=1,
        max_values=1,
        row=4,
        custom_id="norosi:ProfileCardView:switch_member",
    )
    async def switch_member_select(self, interaction: discord.Interaction, select: discord.ui.UserSelect):
        try:
            if not select.values:
                await core.safe_send_response(interaction, "❌ 조회할 멤버를 선택해 주세요.", ephemeral=True)
                return
            picked = select.values[0]
            if isinstance(picked, (str, int)):
                uid = int(picked) if str(picked).isdigit() else 0
                picked = (interaction.guild.get_member(uid) if interaction.guild and uid else None) or (
                    interaction.client.get_user(uid) if uid else None
                ) or interaction.user
            elif interaction.guild and not isinstance(picked, discord.Member):
                picked = interaction.guild.get_member(picked.id) or picked
            is_bystander = bool(self.user and interaction.user.id != self.user.id)
            if is_bystander:
                await core.safe_defer(interaction, ephemeral=True)
                gid = self.guild_id or (interaction.guild.id if interaction.guild else 0)
                await _send_profile_card(interaction.followup.send, picked, gid, ephemeral=True)
                return
            await core.safe_defer(interaction)
            self.user = picked
            if not self.guild_id and interaction.guild:
                self.guild_id = interaction.guild.id
            await self._render_and_edit_card(interaction, picked)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="멤버 프로필 카드 전환"), ephemeral=True)


class GachaReportView(core.SafeView):
    """프로세카 · 원신 · 스타레일 3대 가챠 통합 통계 리포트 (내 가챠 성적표)"""
    _v2_hero_cta = ("btn_sum",)
    _v2_overflow_mode = "none"

    def __init__(
        self,
        user: Optional[discord.abc.User] = None,
        guild_id: int = 0,
        report: Optional[Dict[str, Any]] = None,
        tab: str = "summary",
    ):
        super().__init__(timeout=300)
        self.user = user
        self.guild_id = int(guild_id or 0)
        self.report = report or (
            economy_core.build_gacha_report_stats(core.get_cached_data_ro(), self.guild_id, user.id, user.display_name)
            if user is not None else None
        )
        self.tab = tab
        self._sync_styles()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        embeds = getattr(msg, "embeds", None) or []
        if embeds:
            title = str(getattr(embeds[0], "title", "") or "")
            if "프로세카 가챠 성적표" in title:
                self.tab = "sekai"
            elif "원신 기원 성적표" in title:
                self.tab = "genshin"
            elif "스타레일 워프 성적표" in title:
                self.tab = "hsr"
            else:
                self.tab = "summary"
        self._sync_styles()

    async def _ensure_report(self, interaction: discord.Interaction):
        if self.user is None:
            self.user = interaction.user
        if not self.guild_id:
            self.guild_id = interaction.guild_id or 0
        if self.report is None:
            data = await asyncio.to_thread(core.load_data)
            self.report = economy_core.build_gacha_report_stats(
                data, self.guild_id, self.user.id, self.user.display_name
            )

    def _sync_styles(self):
        for item in self.children:
            if isinstance(item, discord.ui.Button) and getattr(item, "custom_id", ""):
                key = item.custom_id.split(":")[-1]
                item.style = discord.ButtonStyle.primary if key == self.tab else discord.ButtonStyle.secondary

    def build_embed(self) -> discord.Embed:
        r = self.report or economy_core.build_gacha_report_stats(core.get_cached_data_ro(), self.guild_id, 0, "유저")
        if self.tab == "summary":
            s, g, h = r["sekai"], r["genshin"], r["hsr"]
            desc = (
                f"• **종합 운세 등급:** **`{r['overall_grade']}`**\n"
                f"  └ *{r['overall_comment']}*\n"
                f"• **3대 가챠 누적 뽑기:** **`{r['total_pulls']:,}회`**\n\n"
                f"🎤 **프로세카:** `{s['pulls']:,}회` · ★4/생일 `{s['top_copies']:,}장` (`{s['rate']:.2f}%`) · `{s['grade']}`\n"
                f"🌠 **원신:** `{g['pulls']:,}회` · ★5 `{g['top_copies']:,}회` (`{g['rate']:.2f}%`) · `{g['grade']}`\n"
                f"🚄 **스타레일:** `{h['pulls']:,}회` · ★5 `{h['top_copies']:,}회` (`{h['rate']:.2f}%`) · `{h['grade']}`"
            )
            color = 0x38BDF8
            title = f"📊 {r['user_name']}님의 3대 가챠 통합 성적표"
        else:
            meta = {
                "sekai": ("🎤 프로세카 가챠 성적표", "★4·생일", 0x38BDF8, f"가챠 배지 `{r['sekai']['pity_badges']:,}/200`"),
                "genshin": ("🌠 원신 기원 성적표", "★5", 0xFACC15, f"캐릭터 천장 `{r['genshin']['pity_cur']}/90`"),
                "hsr": ("🚄 스타레일 워프 성적표", "★5", 0xA78BFA, f"캐릭터 천장 `{r['hsr']['pity_cur']}/90`"),
            }[self.tab]
            g_st = r[self.tab]
            dup_txt = f"**{g_st['most_dup'][0]}** (`{g_st['most_dup'][1]}장/회`)" if g_st.get("most_dup") else "기록 없음"
            avg_txt = f"`{g_st['avg_pity']:.1f}회`당 1회" if g_st["avg_pity"] > 0 else "측정 대기"
            desc = (
                f"• **운세 등급:** **`{g_st['grade']}`** — *{g_st['comment']}*\n"
                f"• **누적 뽑기:** **`{g_st['pulls']:,}회`**  ·  **{meta[1]} 획득:** **`{g_st['top_copies']:,}회`** *(고유 `{g_st['top_unique']:,}종`)*\n"
                f"• **실측 출현율:** **`{g_st['rate']:.2f}%`**  ·  **평균 천장:** {avg_txt}\n"
                f"• **현재 천장 현황:** {meta[3]}\n"
                f"• **최다 중복 획득:** {dup_txt}"
            )
            color = meta[2]
            title = f"{meta[0]} — {r['user_name']}"
        return discord.Embed(title=title, description=desc, color=color, timestamp=datetime.datetime.now(core.KST))

    @discord.ui.button(label="📊 종합", style=discord.ButtonStyle.primary, row=0, custom_id="norosi:GachaReportView:summary")
    async def btn_sum(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        await self._ensure_report(interaction)
        self.tab = "summary"
        self._sync_styles()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🎤 프로세카", style=discord.ButtonStyle.secondary, row=0, custom_id="norosi:GachaReportView:sekai")
    async def btn_sek(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        await self._ensure_report(interaction)
        self.tab = "sekai"
        self._sync_styles()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🌠 원신", style=discord.ButtonStyle.secondary, row=0, custom_id="norosi:GachaReportView:genshin")
    async def btn_gen(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        await self._ensure_report(interaction)
        self.tab = "genshin"
        self._sync_styles()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🚄 스타레일", style=discord.ButtonStyle.secondary, row=0, custom_id="norosi:GachaReportView:hsr")
    async def btn_hsr(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        await self._ensure_report(interaction)
        self.tab = "hsr"
        self._sync_styles()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


class ProfileCustomHexModal(core.SafeModal, title="🎨 프로필 카드 배경 HEX 색상 입력"):
    _modal_intro = "나만의 프로필 카드 테마 색상을 HEX 코드로 직접 지정할 수 있습니다."
    _modal_field_descriptions = {
        "hex_input": "#을 포함한 6자리 색상 코드를 입력하세요. (예: #FF6B9D, #38BDF8)",
    }
    _modal_color_pickers = {
        "hex_input": {"required": False},
    }
    hex_input = discord.ui.TextInput(
        label="6자리 HEX 색상 코드 (비우면 자동 색상)",
        placeholder="예: #FF7EB6 또는 38BDF8",
        required=False,
        max_length=10,
    )

    def __init__(self, custom_view: "ProfileCardCustomView"):
        super().__init__()
        self.custom_view = custom_view
        if custom_view.cur_hex:
            self.hex_input.default = custom_view.cur_hex[:10]

    async def on_submit(self, interaction: discord.Interaction):
        await core.safe_defer(interaction, ephemeral=True)
        raw = self.extract_color_picker_hex(interaction, self.hex_input) or str(self.hex_input.value or "").strip()
        ok, msg = await asyncio.to_thread(
            economy_core.set_profile_card_custom,
            interaction.user.id,
            bg_hex=raw,
            user_name=interaction.user.display_name,
        )
        if not ok:
            await interaction.followup.send(msg, ephemeral=True)
            return
        self.custom_view.cur_hex = f"#{raw.lstrip('#').upper()}" if raw else ""
        self.custom_view._rebuild()
        await core.safe_edit_response(interaction, embed=self.custom_view.build_embed(), view=self.custom_view)
        refreshed = await self.custom_view._refresh_parent_card(interaction.user)
        suffix = "" if refreshed else "\n💡 프로필 카드에서 `[🔄 새로고침]`을 누르면 반영됩니다."
        await interaction.followup.send(msg + suffix, ephemeral=True)


class ProfileCardCustomView(core.SafeView):
    """프로필 카드 PNG 배경 색상(프리셋·HEX) 및 대표 게임 우선순위 커스텀 뷰"""
    _v2_hero_cta = ("직접 HEX 색상 입력",)

    def __init__(
        self,
        user: discord.abc.User,
        guild_id: int = 0,
        cur_hex: str = "",
        cur_game: str = "sekai",
        parent_card_view: Optional[ProfileCardView] = None,
        parent_message: Optional[discord.Message] = None,
    ):
        super().__init__(timeout=300)
        self.user = user
        self.guild_id = int(guild_id or 0)
        self.cur_hex = cur_hex
        self.cur_game = cur_game if cur_game in economy_core.PROFILE_PRIMARY_GAMES else "sekai"
        self.parent_card_view = parent_card_view
        self.parent_message = parent_message
        self._rebuild()

    async def _refresh_parent_card(self, target_user: discord.abc.User) -> bool:
        """커스텀 변경 직후 원래 통합 PNG 프로필 카드 메시지를 자동 갱신"""
        if self.parent_message is None:
            return False
        try:
            stats, png_buf = await economy_core.build_unified_profile_card_bytes(
                target_user, guild_id=self.guild_id
            )
            embed = build_profile_card_embed(stats, target_user)
            if png_buf is not None:
                file = discord.File(fp=png_buf, filename="profile_card.png")
                embed.set_image(url="attachment://profile_card.png")
                await core.edit_v2(self.parent_message, embed=embed, attachments=[file], view=self.parent_card_view)
            else:
                await core.edit_v2(self.parent_message, embed=embed, view=self.parent_card_view)
            return True
        except Exception:
            return False

    def _rebuild(self):
        self.clear_items()
        grad_opts = [
            discord.SelectOption(
                label=meta["label"][:95],
                value=k,
                default=(meta["hex"].upper() == self.cur_hex.upper()),
            )
            for k, meta in economy_core.PROFILE_CUSTOM_GRADIENTS.items()
        ]
        sel_grad = discord.ui.Select(placeholder="🎨 배경 그라데이션 프리셋 선택...", options=grad_opts, row=0)

        async def _on_grad(interaction: discord.Interaction):
            await core.safe_defer(interaction, ephemeral=True)
            if not sel_grad.values:
                await interaction.followup.send("❌ 배경 프리셋을 선택해 주세요.", ephemeral=True)
                return
            chosen_key = sel_grad.values[0]
            new_hex = economy_core.PROFILE_CUSTOM_GRADIENTS[chosen_key]["hex"]
            ok, msg = await asyncio.to_thread(
                economy_core.set_profile_card_custom,
                interaction.user.id,
                bg_hex=new_hex,
                user_name=interaction.user.display_name,
            )
            if ok:
                self.cur_hex = new_hex
                self._rebuild()
                await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
                await self._refresh_parent_card(interaction.user)
            await interaction.followup.send(msg, ephemeral=True)

        sel_grad.callback = _on_grad
        self.add_item(sel_grad)

        game_opts = [
            discord.SelectOption(
                label=meta["label"][:95],
                value=k,
                default=(k == self.cur_game),
            )
            for k, meta in economy_core.PROFILE_PRIMARY_GAMES.items()
        ]
        sel_game = discord.ui.Select(placeholder="⭐ 프로필 카드 좌상단 대표 게임 선택...", options=game_opts, row=1)

        async def _on_game(interaction: discord.Interaction):
            await core.safe_defer(interaction, ephemeral=True)
            if not sel_game.values:
                await interaction.followup.send("❌ 대표 게임을 선택해 주세요.", ephemeral=True)
                return
            chosen_g = sel_game.values[0]
            ok, msg = await asyncio.to_thread(
                economy_core.set_profile_card_custom,
                interaction.user.id,
                primary_game=chosen_g,
                user_name=interaction.user.display_name,
            )
            if ok:
                self.cur_game = chosen_g
                self._rebuild()
                await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
                await self._refresh_parent_card(interaction.user)
            await interaction.followup.send(msg, ephemeral=True)

        sel_game.callback = _on_game
        self.add_item(sel_game)

        btn_hex = discord.ui.Button(label="✏️ 직접 HEX 색상 입력", style=discord.ButtonStyle.primary, row=2)

        async def _on_hex(interaction: discord.Interaction):
            await core.safe_send_modal(interaction, ProfileCustomHexModal(self))

        btn_hex.callback = _on_hex
        self.add_item(btn_hex)

        btn_reset = discord.ui.Button(label="🔄 기본값 초기화", style=discord.ButtonStyle.secondary, row=2)

        async def _on_reset(interaction: discord.Interaction):
            await core.safe_defer(interaction, ephemeral=True)
            ok, msg = await asyncio.to_thread(
                economy_core.set_profile_card_custom,
                interaction.user.id,
                bg_hex="",
                primary_game="sekai",
                user_name=interaction.user.display_name,
            )
            if ok:
                self.cur_hex = ""
                self.cur_game = "sekai"
                self._rebuild()
                await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
                await self._refresh_parent_card(interaction.user)
            await interaction.followup.send(msg, ephemeral=True)

        btn_reset.callback = _on_reset
        self.add_item(btn_reset)

    def build_embed(self) -> discord.Embed:
        rgb = economy_core.parse_hex_color(self.cur_hex) if self.cur_hex else (56, 189, 248)
        g_lbl = economy_core.PROFILE_PRIMARY_GAMES.get(self.cur_game, {}).get("label", "프로세카")
        return discord.Embed(
            title="🎨 프로필 카드 커스텀 설정",
            description=(
                f"• **배경 그라데이션 색상:** **`{self.cur_hex or '테마/칭호 자동'}`**\n"
                f"• **좌상단 대표 게임 패널:** **`{g_lbl}`**"
            ),
            color=discord.Color.from_rgb(*(rgb or (56, 189, 248))),
            timestamp=datetime.datetime.now(core.KST),
        )


async def _send_profile_card(
    target_send,
    target_user: Any,
    guild_id: int,
    *,
    is_interaction: bool = True,
    ephemeral: bool = False,
):
    stats, png_buf = await economy_core.build_unified_profile_card_bytes(target_user, guild_id=guild_id)
    embed = build_profile_card_embed(stats, target_user)
    view = ProfileCardView(user=target_user, guild_id=guild_id)

    send_kw: Dict[str, Any] = {}
    if is_interaction and ephemeral:
        send_kw["ephemeral"] = True

    if png_buf is not None:
        file = discord.File(fp=png_buf, filename="profile_card.png")
        embed.set_image(url="attachment://profile_card.png")
        await core.send_v2(target_send, embed=embed, file=file, view=view, **send_kw)
    else:
        _avatar_url = getattr(getattr(target_user, "display_avatar", None), "url", None)
        if _avatar_url:
            embed.set_thumbnail(url=_avatar_url)
        await core.send_v2(target_send, embed=embed, view=view, **send_kw)


# ==========================================
# 1. 칭호 & 배지 & 커스텀 프로필 테마 스튜디오 뷰
# ==========================================
class TitleShopSelect(discord.ui.Select):
    def __init__(self, parent_view: "TitleStudioView", stats: Dict[str, Any]):
        self.parent_view = parent_view
        owned = set(stats.get("owned_titles") or ["newbie"])
        equipped_id = stats.get("title", {}).get("id", "newbie")
        opts: List[discord.SelectOption] = []
        for tid, tm in economy_core.TITLES.items():
            if tid == equipped_id:
                status = "✅ 장착중"
            elif tid in owned:
                status = "📦 보유(장착하기)"
            elif tm.get("supporter_only"):
                status = "💖 후원자 전용 치장"
            elif tm.get("unlock_only"):
                status = "🏆 업적 해금 전용"
            else:
                status = f"🛒 {tm['price']:,}💎"
            opts.append(discord.SelectOption(
                label=f"{tm['name']} ({status})"[:95],
                value=tid,
                description=tm["unlock_hint"][:95],
                emoji=tm["emoji"],
                default=(tid == equipped_id),
            ))
        super().__init__(
            placeholder="🏷️ 구매하거나 장착할 칭호를 선택하세요...",
            min_values=1,
            max_values=1,
            options=opts[:25],
            row=0,
            custom_id="norosi:TitleStudioView:title_select",
        )

    async def callback(self, interaction: discord.Interaction):
        pv = self.parent_view
        if pv.user and interaction.user.id != pv.user.id:
            await core.safe_send_response(interaction, "❌ 본인만 칭호를 변경/구매할 수 있습니다.", ephemeral=True)
            return
        if pv.user is None:
            pv.user = interaction.user
        pv.guild_id = pv.guild_id or (interaction.guild_id or 0)
        lock = pv.get_action_lock()
        if lock.locked():
            await core.safe_send_response(interaction, "⏳ 이전 칭호 변경을 처리 중입니다. 잠시만 기다려 주세요.", ephemeral=True)
            return
        async with lock:
            await core.safe_defer(interaction)
            tid = self.values[0]
            ok, msg = await asyncio.to_thread(
                economy_core.buy_or_equip_title,
                pv.guild_id,
                interaction.user.id,
                tid,
                interaction.user.display_name,
            )
            pv.status_msg = msg
            await pv.refresh()
            await core.safe_edit_response(interaction, embed=pv.build_embed(), view=pv)
            if not ok:
                await interaction.followup.send(msg, ephemeral=True)


class ProfileThemeSelect(discord.ui.Select):
    """후원자 전용 커스텀 프로필 카드(PNG) 테마 & 프레임 선택 드롭다운"""

    def __init__(self, parent_view: "TitleStudioView", stats: Dict[str, Any]):
        self.parent_view = parent_view
        cur_theme = str(stats.get("profile_theme") or "default")
        is_sup = bool(stats.get("is_supporter", False))
        opts: List[discord.SelectOption] = []
        for th_id, th_meta in economy_core.PROFILE_THEMES.items():
            if th_id == cur_theme:
                st_txt = "✅ 적용중"
            elif not th_meta.get("supporter_only") or is_sup:
                st_txt = "🎨 선택 가능"
            else:
                st_txt = "💖 후원자 전용 테마"
            opts.append(
                discord.SelectOption(
                    label=f"{th_meta['name']} ({st_txt})"[:95],
                    value=th_id,
                    description=th_meta["desc"][:95],
                    emoji=th_meta["emoji"],
                    default=(th_id == cur_theme),
                )
            )
        super().__init__(
            placeholder="🎨 프로필 카드 테마 선택...",
            min_values=1,
            max_values=1,
            options=opts[:25],
            row=1,
            custom_id="norosi:TitleStudioView:theme_select",
        )

    async def callback(self, interaction: discord.Interaction):
        pv = self.parent_view
        if pv.user and interaction.user.id != pv.user.id:
            await core.safe_send_response(interaction, "❌ 본인만 프로필 테마를 변경할 수 있습니다.", ephemeral=True)
            return
        if pv.user is None:
            pv.user = interaction.user
        pv.guild_id = pv.guild_id or (interaction.guild_id or 0)
        lock = getattr(pv, "_action_lock", None)
        if lock is None:
            lock = asyncio.Lock()
            pv._action_lock = lock
        if lock.locked():
            await core.safe_send_response(interaction, "⏳ 이전 요청을 처리 중입니다. 잠시만 기다려 주세요.", ephemeral=True)
            return
        async with lock:
            await core.safe_defer(interaction)
            th_id = self.values[0]
            ok, msg = await asyncio.to_thread(
                economy_core.set_user_profile_theme,
                pv.guild_id,
                interaction.user.id,
                th_id,
                interaction.user.display_name,
            )
            pv.status_msg = msg
            await pv.refresh()
            await core.safe_edit_response(interaction, embed=pv.build_embed(), view=pv)
            if not ok:
                await interaction.followup.send(msg, ephemeral=True)


class TitleStudioView(core.SafeView):
    _v2_overflow_menus = (
        {
            'row': 2,
            'groups': (
                ('🔗 카드·이동', ('preview_cuff', 'open_lottery', 'refresh')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'preview_cuff': '프로세카 명함 카드를 미리 봅니다.',
        'open_lottery': '주간 복권 추첨 스튜디오로 이동합니다.',
        'refresh': '칭호 스튜디오 정보를 새로고침합니다.',
    }
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_hero_cta = ("norosi:TitleStudioView:preview_card",)
    def __init__(self, user: Optional[discord.abc.User] = None, guild_id: int = 0, stats: Optional[Dict[str, Any]] = None):
        super().__init__(timeout=300)
        self.user = user
        self.guild_id = int(guild_id or 0)
        self.status_msg = ""
        self._action_lock = asyncio.Lock()
        if stats and "title" in stats:
            self.stats: Dict[str, Any] = stats
        else:
            self.stats = economy_core.get_title_shop_state(
                self.guild_id,
                user.id if user else 0,
                user.display_name if user else "유저",
            )
        self._rebuild()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(
                interaction,
                "❌ 본인이 연 칭호·배지 스튜디오만 조작할 수 있습니다.",
                ephemeral=True,
            )
            return False
        return True

    async def refresh(self):
        uid = self.user.id if self.user else 0
        uname = self.user.display_name if self.user else "유저"
        self.stats = await asyncio.to_thread(economy_core.get_title_shop_state, self.guild_id, uid, uname)
        self._rebuild()

    def _rebuild(self):
        self.clear_items()
        self.add_item(TitleShopSelect(self, self.stats))
        self.add_item(ProfileThemeSelect(self, self.stats))
        btn_card = discord.ui.Button(
            label="🪪 프로필 미리보기",
            style=discord.ButtonStyle.primary,
            row=2,
            custom_id="norosi:TitleStudioView:preview_card",
        )
        btn_card.callback = self._on_preview_card
        self.add_item(btn_card)

        btn_cuff = discord.ui.Button(
            label="🎤 프세카 명함",
            style=discord.ButtonStyle.primary,
            row=2,
            custom_id="norosi:TitleStudioView:preview_cuff",
        )
        btn_cuff.callback = self._on_preview_cuff
        self.add_item(btn_cuff)

        btn_lotto = discord.ui.Button(
            label="🎟️ 주간 추첨",
            style=discord.ButtonStyle.success,
            row=2,
            custom_id="norosi:TitleStudioView:open_lottery",
        )
        btn_lotto.callback = self._on_open_lottery
        self.add_item(btn_lotto)

        btn_ref = discord.ui.Button(
            label="🔄 새로고침",
            style=discord.ButtonStyle.secondary,
            row=2,
            custom_id="norosi:TitleStudioView:refresh",
        )
        btn_ref.callback = self._on_refresh
        self.add_item(btn_ref)

    async def _on_preview_card(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        target = self.user or interaction.user
        gid = self.guild_id or (interaction.guild_id or 0)
        await _send_profile_card(interaction.followup.send, target, gid, is_interaction=True)

    async def _on_preview_cuff(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        target = self.user or interaction.user
        gid = self.guild_id or (interaction.guild_id or 0)
        stats, png_buf = await economy_core.build_proseka_custom_profile_bytes(target, guild_id=gid)
        sek = stats.get("sekai") or {}
        accent_rgb = stats.get("custom_bg_rgb") or stats.get("profile_theme_meta", {}).get("rgb", (56, 189, 248))
        cuff_embed = discord.Embed(
            title=f"🪪 {stats.get('user_name', '유저')}님의 프로세카 커스텀 명함",
            description=(
                f"• **최애(오시):** **`{sek.get('oshi', '미설정')}`**  ·  **플레이어 랭크:** **`Rank.{sek.get('player_rank', 1)}`**\n"
                f"• **5인 유닛 덱 종합력:** **`⚔️ {sek.get('deck_power', 0):,}`**  ·  **도감 수집률:** **`{sek.get('collect_pct', 0):.1f}%`**"
            ),
            color=discord.Color.from_rgb(*accent_rgb),
            timestamp=datetime.datetime.now(core.KST),
        )
        if png_buf is not None:
            file = discord.File(fp=png_buf, filename="proseka_custom_profile.png")
            cuff_embed.set_image(url="attachment://proseka_custom_profile.png")
            await core.send_v2(interaction.followup, embed=cuff_embed, file=file)
        else:
            await core.send_v2(interaction.followup, embed=cuff_embed)

    async def _on_open_lottery(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        target = self.user or interaction.user
        gid = self.guild_id or (interaction.guild_id or 0)
        ov = await asyncio.to_thread(economy_core.get_lottery_overview, target.id)
        lot_view = LotteryStudioView(target, gid, overview=ov)
        msg = await core.send_v2(interaction.followup, embed=lot_view.build_embed(), view=lot_view, wait=True)
        lot_view.message = msg

    async def _on_refresh(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        self.status_msg = ""
        await self.refresh()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    def build_embed(self) -> discord.Embed:
        if not self.stats or "title" not in self.stats:
            self.stats = economy_core.get_title_shop_state(
                self.guild_id,
                self.user.id if self.user else 0,
                self.user.display_name if self.user else "유저",
            )
        st = self.stats
        cur = st["title"]
        theme_meta = st.get("profile_theme_meta") or economy_core.PROFILE_THEMES["default"]
        owned = set(st.get("owned_titles") or ["newbie"])
        lines = []
        for tid, tm in economy_core.TITLES.items():
            if tid == cur["id"]:
                badge = "✅ **[장착중]**"
            elif tid in owned:
                badge = "🔓 **보유중**"
            elif tm.get("supporter_only"):
                badge = "💖 **후원 감사 치장**"
            elif tm.get("unlock_only"):
                badge = "🏆 **업적 해금 전용**"
            else:
                badge = f"🔒 `{tm['price']:,}💎`"
            lines.append(f"• {tm['emoji']} **`{tm['tag']}`** — {badge}\n  └ *{tm['unlock_hint']}*")

        badges = st.get("badges") or []
        badge_line = "  ".join(f"{b['emoji']} `{b['name']}`" for b in badges) if badges else "*(아직 해금된 배지 없음)*"
        banner = f"\n\n> {self.status_msg}" if self.status_msg else ""

        embed = discord.Embed(
            title=f"🏷️ {st['user_name']}님의 칭호 상점 · 프로필 테마 & 배지 쇼케이스",
            description=(
                f"• **현재 장착 칭호:** {cur['emoji']} **`{cur['tag']}`**  ·  **보유 크리스탈:** **`{st['crystals']:,}💎`**\n"
                f"• **적용된 카드 테마:** {theme_meta['emoji']} **`{theme_meta['name']}`**\n"
                f"• **보유 배지 ({len(badges)}/{len(economy_core.BADGE_CATALOG)}):** {badge_line}"
                f"{banner}\n\n"
                + "\n".join(lines)
            )[:4096],
            color=discord.Color.from_rgb(*(st.get("custom_bg_rgb") or theme_meta.get("rgb", cur.get("rgb", (56, 189, 248))))),
            timestamp=datetime.datetime.now(core.KST),
        )
        return embed


# ==========================================
# 2-A. 주간 행운 추첨 스튜디오 뷰
# ==========================================
class LotteryManualPickModal(core.SafeModal, title="🔢 주간 추첨 번호 선택 (1~20 중 4개)"):
    _modal_intro = "1부터 20 사이의 중복 없는 숫자 4개를 골라 주간 행운 복권에 응모합니다."
    _modal_field_descriptions = {
        "nums_input": "띄어쓰기 또는 쉼표로 숫자 4개를 입력하세요. (예: 3 7 14 19)",
    }
    nums_input = discord.ui.TextInput(
        label="1~20 사이의 중복 없는 숫자 4개 입력",
        placeholder="예: 3 7 12 19 (공백 또는 쉼표로 구분)",
        required=True,
        max_length=25,
    )

    def __init__(self, studio_view: "LotteryStudioView"):
        super().__init__()
        self.studio_view = studio_view

    async def on_submit(self, interaction: discord.Interaction):
        import re
        raw_parts = [p for p in re.split(r"[\s,]+", (self.nums_input.value or "").strip()) if p]
        try:
            picks = [int(x) for x in raw_parts]
        except ValueError:
            await core.safe_send_response(
                interaction,
                "❌ 숫자만 입력해 주세요! (예: `3 7 12 19`)",
                ephemeral=True,
            )
            return

        await core.safe_defer(interaction)
        ok, msg, _ = await asyncio.to_thread(
            economy_core.buy_lottery_tickets,
            interaction.user.id,
            interaction.user.display_name,
            1,
            picks,
        )
        if not ok:
            await interaction.followup.send(msg, ephemeral=True)
            return
        self.studio_view.status_msg = msg
        self.studio_view.overview = await asyncio.to_thread(economy_core.get_lottery_overview, interaction.user.id)
        await core.safe_edit_response(interaction, embed=self.studio_view.build_embed(), view=self.studio_view)


class LotteryStudioView(core.SafeView):
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_hero_cta = ("btn_auto_1",)
    _v2_overflow_menus = (
        {
            "row": 0,
            "groups": (
                ("🛠️ 추첨 관리·이동", ("btn_set_announce_ch", "btn_open_exchange", "btn_open_titles", "btn_refresh_lotto")),
            ),
        },
    )
    _v2_overflow_descriptions = {
        "btn_set_announce_ch": "복권 당첨 발표 채널을 이 채널로 설정합니다.",
        "btn_open_exchange": "재화 환전소로 이동합니다.",
        "btn_open_titles": "칭호 상점으로 이동합니다.",
        "btn_refresh_lotto": "현재 회차 응모 현황을 새로고침합니다.",
    }
    def __init__(
        self,
        user: Optional[discord.abc.User] = None,
        guild_id: int = 0,
        overview: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(timeout=300)
        self.user = user
        self.guild_id = int(guild_id or 0)
        self.overview = overview or economy_core.get_lottery_overview(user.id if user else 0)
        self.status_msg = ""

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인의 추첨 창구만 조작할 수 있습니다.", ephemeral=True)
            return False
        if self.user is None:
            self.user = interaction.user
        return True

    def build_embed(self) -> discord.Embed:
        ov = self.overview or economy_core.get_lottery_overview(self.user.id if self.user else 0)
        my_tickets = ov.get("my_tickets") or []
        total_pot = max(1000, int(ov.get("jackpot", 1000)))
        uname = self.user.display_name if self.user else "유저"

        my_lines = [
            f"• `#{t['ticket_id']}` — **`[ {', '.join(str(n) for n in (t.get('numbers') or []))} ]`**"
            for t in my_tickets[:10]
        ] or ["*(이번 회차 응모권이 없습니다)*"]

        last_draw = ov.get("last_draw")
        if isinstance(last_draw, dict) and last_draw.get("winning_numbers"):
            w_str = ", ".join(str(n) for n in last_draw["winning_numbers"])
            last_txt = (
                f"제 `{last_draw.get('round', '-')}`회차 당첨번호 **`[ {w_str} ]`** "
                f"(1등 `{last_draw.get('rank1_count', 0)}명` · 2등 `{last_draw.get('rank2_count', 0)}명` · 3등 `{last_draw.get('rank3_count', 0)}명`)"
            )
        else:
            last_txt = "*(추첨 기록 없음 — 매주 월요일 00:00 KST 자동 추첨)*"

        notice = f"\n\n{self.status_msg}" if self.status_msg else ""
        embed = discord.Embed(
            title=f"🎟️ 제 {ov.get('round', 1)}회차 주간 행운 추첨",
            description=(
                f"• **🎁 1등 행운 보너스:** **`{total_pot:,}💎`** *(무료 응모 · 회차당 최대 {economy_core.LOTTERY_MAX_TICKETS_PER_ROUND}장)*\n"
                f"• **🎟️ 전체 응모 티켓:** `{ov.get('total_tickets', 0):,}장`  ·  **내 보유 크리스탈:** **`{ov.get('crystals', 0):,}💎`**\n"
                f"• **🏆 당첨 기준 (1~{economy_core.LOTTERY_POOL_MAX_NUM} 중 {economy_core.LOTTERY_PICK_COUNT}개 일치):** "
                f"4개 일치 **1등(+{total_pot:,}💎+칭호)** · 3개 **2등(+500💎+칭호)** · 2개 **3등(+120💎)**"
                f"{notice}"
            )[:4096],
            color=discord.Color.gold(),
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.add_field(
            name=f"🎫 {uname}님의 응모권 ({len(my_tickets)}/{economy_core.LOTTERY_MAX_TICKETS_PER_ROUND}장)",
            value="\n".join(my_lines)[:1024],
            inline=False,
        )
        embed.add_field(name="📜 직전 회차 추첨 결과", value=last_txt[:1024], inline=False)
        return embed

    @discord.ui.button(label="🎲 1장 응모", style=discord.ButtonStyle.success, row=0)
    async def btn_auto_1(self, interaction: discord.Interaction, button: discord.ui.Button):
        lock = self.get_action_lock()
        if lock.locked():
            await core.safe_send_response(interaction, "⏳ 이전 추첨 응모를 처리 중입니다. 잠시만 기다려 주세요.", ephemeral=True)
            return
        async with lock:
            await core.safe_defer(interaction)
            ok, msg, _ = await asyncio.to_thread(
                economy_core.buy_lottery_tickets, interaction.user.id, interaction.user.display_name, 1, None
            )
            if not ok:
                await interaction.followup.send(msg, ephemeral=True)
                return
            self.status_msg = msg
            self.overview = await asyncio.to_thread(economy_core.get_lottery_overview, interaction.user.id)
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🎲 5장 일괄 응모", style=discord.ButtonStyle.primary, row=0)
    async def btn_auto_5(self, interaction: discord.Interaction, button: discord.ui.Button):
        lock = self.get_action_lock()
        if lock.locked():
            await core.safe_send_response(interaction, "⏳ 이전 추첨 응모를 처리 중입니다. 잠시만 기다려 주세요.", ephemeral=True)
            return
        async with lock:
            await core.safe_defer(interaction)
            ok, msg, _ = await asyncio.to_thread(
                economy_core.buy_lottery_tickets, interaction.user.id, interaction.user.display_name, 5, None
            )
            if not ok:
                await interaction.followup.send(msg, ephemeral=True)
                return
            self.status_msg = msg
            self.overview = await asyncio.to_thread(economy_core.get_lottery_overview, interaction.user.id)
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🔢 수동 번호 응모", style=discord.ButtonStyle.secondary, row=0)
    async def btn_manual(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, LotteryManualPickModal(self))

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=1)
    async def btn_refresh_lotto(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.status_msg = ""
        self.overview = await asyncio.to_thread(economy_core.get_lottery_overview, interaction.user.id)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="📢 이 채널에 발표 설정", style=discord.ButtonStyle.secondary, row=1)
    async def btn_set_announce_ch(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild or not isinstance(interaction.user, discord.Member) or not (
            interaction.user.guild_permissions.administrator or interaction.user.guild_permissions.manage_guild
        ):
            await core.safe_send_response(interaction, "❌ 추첨 발표 채널 지정은 **서버 관리자**만 설정할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        await asyncio.to_thread(economy_core.set_lottery_announce_channel, interaction.guild.id, interaction.channel_id)
        await interaction.followup.send(
            f"✅ 주간 행운 추첨 결과 발표 채널이 <#{interaction.channel_id}>로 설정되었습니다.",
            ephemeral=True,
        )

    @discord.ui.button(label="💱 환전소", style=discord.ButtonStyle.primary, row=1)
    async def btn_open_exchange(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        from cogs import routine
        v = routine.CurrencyExchangeView(interaction.user, self.guild_id or interaction.guild_id or 0)
        await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)

    @discord.ui.button(label="🏷️ 칭호 상점", style=discord.ButtonStyle.secondary, row=1)
    async def btn_open_titles(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        gid = self.guild_id or interaction.guild_id or 0
        st = await asyncio.to_thread(economy_core.get_title_shop_state, gid, interaction.user.id, interaction.user.display_name)
        v = TitleStudioView(interaction.user, gid, stats=st)
        await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, wait=True)


# ==========================================
# 2. 통합 자산 랭킹 뷰
# ==========================================
class EconomyLeaderboardView(core.SafeView):
    _v2_overflow_menus = (
        {
            'row': 0,
            'groups': (
                ('🔗 바로가기', ('btn_open_exchange', 'btn_refresh')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'btn_open_exchange': '재화 환전소로 이동합니다.',
        'btn_refresh': '경제 순위표를 새로고침합니다.',
    }
    _v2_hero_cta = ('btn_net',)
    def __init__(self, user: Optional[discord.abc.User] = None, guild_id: int = 0, mode: str = "net_worth", lb: Optional[Dict[str, Any]] = None):
        super().__init__(timeout=300)
        self.user = user
        self.guild_id = int(guild_id or 0)
        self.mode = mode
        self.lb = lb if lb is not None else economy_core.get_economy_leaderboard(self.guild_id)
        self._sync_tab_styles()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        embeds = getattr(msg, "embeds", None) or []
        if embeds:
            title = str(getattr(embeds[0], "title", "") or "")
            if "크리스탈 랭킹" in title:
                self.mode = "crystal"
            elif "골드 랭킹" in title:
                self.mode = "gold"
            else:
                self.mode = "net_worth"
        self._sync_tab_styles()

    def _sync_tab_styles(self):
        self.btn_net.style = discord.ButtonStyle.primary if self.mode == "net_worth" else discord.ButtonStyle.secondary
        self.btn_cry.style = discord.ButtonStyle.primary if self.mode == "crystal" else discord.ButtonStyle.secondary
        self.btn_gold.style = discord.ButtonStyle.primary if self.mode == "gold" else discord.ButtonStyle.secondary

    def build_embed(self) -> discord.Embed:
        self._sync_tab_styles()
        medals = ["🥇", "🥈", "🥉"]
        if self.mode == "crystal":
            title = "💎 통합 크리스탈 랭킹 TOP 15"
            rows = self.lb["by_crystal"]
        elif self.mode == "gold":
            title = "🪙 통합 낚시·생활 골드 랭킹 TOP 15"
            rows = self.lb["by_gold"]
        else:
            title = "🏦 통합 순자산 랭킹 TOP 15 (💎 + 🪙×0.20)"
            rows = self.lb["by_total"]

        my_uid = str(self.user.id) if self.user else ""
        my_rank = None
        for idx, r in enumerate(rows, 1):
            if my_uid and str(r.get("user_id", "")) == my_uid:
                my_rank = idx
                break

        lines = []
        for idx, r in enumerate(rows[:15]):
            m = medals[idx] if idx < 3 else f"`{idx + 1:2d}.`"
            me_tag = " 👈" if (my_uid and str(r.get("user_id", "")) == my_uid) else ""
            lines.append(
                f"{m} {r['title_emoji']} **`{r['title_tag']}` {r['user_name']}**{me_tag} — "
                f"💎 `{r['crystals']:,}` · 🪙 `{r['fish_gold']:,}` *(총 `{r['net_worth']:,}` · 출석 `{r['att_days']}일`)*"
            )
        desc = "\n".join(lines) if lines else "*(아직 집계된 자산 데이터가 없습니다.)*"
        embed = discord.Embed(
            title=title,
            description=desc[:4096],
            color=0x38BDF8,
            timestamp=datetime.datetime.now(core.KST),
        )
        rank_hint = f"📍 내 순위: #{my_rank}위  ·  " if my_rank else ""
        if rank_hint.strip():
            embed.set_footer(text=rank_hint.strip(" •·"))
        return embed

    @discord.ui.button(label="🏦 순자산순", style=discord.ButtonStyle.primary, row=0)
    async def btn_net(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.guild_id = self.guild_id or (interaction.guild_id or 0)
        self.mode = "net_worth"
        if not self.lb:
            self.lb = await asyncio.to_thread(economy_core.get_economy_leaderboard, self.guild_id)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="💎 크리스탈", style=discord.ButtonStyle.secondary, row=0)
    async def btn_cry(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.guild_id = self.guild_id or (interaction.guild_id or 0)
        self.mode = "crystal"
        if not self.lb:
            self.lb = await asyncio.to_thread(economy_core.get_economy_leaderboard, self.guild_id)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🪙 골드순", style=discord.ButtonStyle.secondary, row=0)
    async def btn_gold(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.guild_id = self.guild_id or (interaction.guild_id or 0)
        self.mode = "gold"
        if not self.lb:
            self.lb = await asyncio.to_thread(economy_core.get_economy_leaderboard, self.guild_id)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=0)
    async def btn_refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.guild_id = self.guild_id or (interaction.guild_id or 0)
        self.lb = await asyncio.to_thread(economy_core.get_economy_leaderboard, self.guild_id)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="💱 환전소", style=discord.ButtonStyle.success, row=0)
    async def btn_open_exchange(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        from cogs import routine
        gid = self.guild_id or (interaction.guild_id or 0)
        v = routine.CurrencyExchangeView(interaction.user, gid)
        await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, ephemeral=True, wait=True)


# ==========================================
# 3. Cog 등록 (/프로필카드 & /경제 그룹)
# ==========================================
class ProfileCardStandaloneCog(commands.Cog):
    """단독 슬래시 /프로필카드 Cog"""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @core.user_installable_command
    @app_commands.command(name="프로필카드", description="🪪 프로세카·원신·스타레일·낚시·생활·칭호·배지 프로필 카드를 생성합니다.")
    @app_commands.describe(유저="조회할 서버 멤버 또는 유저 (미입력 시 본인)")
    async def profile_card_slash(self, interaction: discord.Interaction, 유저: Optional[discord.User] = None):
        await core.safe_defer(interaction)
        target = 유저 or interaction.user
        if interaction.guild is not None and not isinstance(target, discord.Member):
            target = interaction.guild.get_member(target.id) or target
        guild_id = interaction.guild_id or 0
        await _send_profile_card(interaction.followup.send, target, guild_id)

class EconomyGroupCog(commands.GroupCog, name="경제", description="💳 프로필 카드 · 크리스탈 송금 · 칭호 상점 · 주간 추첨 · 자산 랭킹"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="프로필카드", description="🪪 게임·출석·칭호·배지 통합 프로필 카드를 발급합니다.")
    @app_commands.describe(유저="조회할 서버 멤버 (미입력 시 본인)")
    async def eco_profile_card(self, interaction: discord.Interaction, 유저: Optional[discord.Member] = None):
        await core.safe_defer(interaction)
        target = 유저 or interaction.user
        await _send_profile_card(interaction.followup.send, target, interaction.guild_id or 0)

    @app_commands.command(name="송금", description="💸 다른 멤버에게 크리스탈을 송금합니다 (5% 세금 · 일일 최대 5,000💎).")
    @app_commands.describe(상대="크리스탈을 받을 서버 멤버", 금액="송금할 크리스탈 금액 (10 ~ 5,000)")
    async def eco_transfer(
        self,
        interaction: discord.Interaction,
        상대: discord.Member,
        금액: app_commands.Range[int, 10, 5000],
    ):
        if 상대.bot:
            await core.safe_send_response(interaction, "❌ 봇 계정에게는 크리스탈을 송금할 수 없습니다.", ephemeral=True)
            return
        if 상대.id == interaction.user.id:
            await core.safe_send_response(interaction, "❌ 자기 자신에게는 크리스탈을 송금할 수 없습니다.", ephemeral=True)
            return
        ok, msg, details = await asyncio.to_thread(
            economy_core.transfer_crystals,
            interaction.user.id,
            interaction.user.display_name,
            상대.id,
            상대.display_name,
            int(금액),
            bool(상대.bot),
        )
        if not ok:
            await core.safe_send_response(interaction, msg, ephemeral=True)
            return
        await core.safe_defer(interaction)
        embed = discord.Embed(
            title="💸 크리스탈 송금 영수증",
            description=msg,
            color=discord.Color.green(),
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.set_footer(text="수수료 5% · 일일 한도 5,000💎")
        await core.send_v2(interaction.followup, embed=embed)

    @app_commands.command(name="칭호", description="🏷️ 칭호 상점 및 배지 쇼케이스를 엽니다.")
    async def eco_titles(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        stats = await asyncio.to_thread(
            economy_core.get_title_shop_state,
            interaction.guild_id or 0,
            interaction.user.id,
            interaction.user.display_name,
        )
        view = TitleStudioView(interaction.user, interaction.guild_id or 0, stats=stats)
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        view.message = msg

    @app_commands.command(name="복권", description="🎟️ 매주 월요일 추첨되는 주간 행운 추첨에 응모하고 결과를 확인합니다.")
    async def eco_lottery(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        ov = await asyncio.to_thread(economy_core.get_lottery_overview, interaction.user.id)
        view = LotteryStudioView(interaction.user, interaction.guild_id or 0, overview=ov)
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        view.message = msg

    @app_commands.command(name="랭킹", description="🏦 전 서버 통합 크리스탈 · 낚시 골드 · 통합 순자산 랭킹을 확인합니다.")
    async def eco_ranking(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        guild_id = interaction.guild_id or 0
        lb = await asyncio.to_thread(economy_core.get_economy_leaderboard, guild_id)
        view = EconomyLeaderboardView(interaction.user, guild_id, "net_worth", lb=lb)
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        view.message = msg


async def setup(bot: commands.Bot):
    await bot.add_cog(ProfileCardStandaloneCog(bot))
    await bot.add_cog(EconomyGroupCog(bot))
