import io
import re
import copy
import time
import uuid
import random
import asyncio
import datetime
import discord
from discord import app_commands
from discord.ext import commands
import core
from cogs.music import MusicLibraryPaginationView, PlaylistStudioView
from cogs.gacha import (
    GachaPullAgainView,
    MyInventoryView,
    DuplicateConvertConfirmView,
    CardPokedexView,
    EventForecastView,
    EventInfoView,
    CharacterCostumeWardrobeView,
    MasterRankView,
    SekaiLiveView
)
from cogs.stats import RecruitModal, SuggestionTypeSelectView
from cogs.help import build_help_embed, HelpCategoryView


# ==========================================
# 출석 완료 임베드 생성 헬퍼, 월간 출석 캘린더 뷰 & 바로가기 뷰
# ==========================================
def _build_attendance_card_candidates(quote_info: dict, max_candidates: int = 3) -> list[dict]:
    """출석체크 일러스트 조회용 카드 후보 목록을 생성 (동일 캐릭터 중복 에셋 제외, 대사 보유 카드 우선, 최대 max_candidates장)."""
    candidates: list[dict] = []
    seen_assets: set[str] = set()

    primary_card = quote_info.get("card") if isinstance(quote_info, dict) else None
    if isinstance(primary_card, dict):
        primary_asset = core._resolve_card_asset_name(primary_card)
        if primary_asset:
            seen_assets.add(primary_asset)
        candidates.append(primary_card)

    if len(candidates) >= max_candidates:
        return candidates

    char_id = (primary_card or {}).get("char_id") if isinstance(primary_card, dict) else None
    if char_id is None and isinstance(quote_info, dict):
        char_id = quote_info.get("char_id")

    if char_id is not None and core.PROSEKA_KR_CARDS:
        high_phrase: list[dict] = []
        low_phrase: list[dict] = []
        high_plain: list[dict] = []
        low_plain: list[dict] = []
        for c in core.PROSEKA_KR_CARDS:
            if not isinstance(c, dict) or c.get("char_id") != char_id:
                continue
            asset = core._resolve_card_asset_name(c)
            if not asset or asset in seen_assets:
                continue
            seen_assets.add(asset)
            try:
                star_num = int(c.get("star_num") or 1)
            except (TypeError, ValueError):
                star_num = 1
            gp = (c.get("gachaPhrase") or "").strip()
            has_phrase = bool(gp and gp != "-")
            if has_phrase and star_num >= 3:
                high_phrase.append(c)
            elif has_phrase:
                low_phrase.append(c)
            elif star_num >= 3:
                high_plain.append(c)
            else:
                low_plain.append(c)
        for bucket in (high_phrase, low_phrase, high_plain, low_plain):
            random.shuffle(bucket)
        for c in (*high_phrase, *low_phrase, *high_plain, *low_plain):
            candidates.append(c)
            if len(candidates) >= max_candidates:
                break

    return candidates


def _is_same_attendance_card(c1: dict | None, c2: dict | None) -> bool:
    if c1 is c2:
        return True
    if not isinstance(c1, dict) or not isinstance(c2, dict):
        return False
    if c1.get("id") is not None and c2.get("id") is not None:
        return str(c1.get("id")) == str(c2.get("id"))
    a1 = core._resolve_card_asset_name(c1)
    a2 = core._resolve_card_asset_name(c2)
    return bool(a1 and a2 and a1 == a2)


async def execute_and_build_attendance_response(interaction: discord.Interaction, bot_instance):
    guild_id = interaction.guild_id or 0
    guild_name = interaction.guild.name if interaction.guild else "개인 메시지(DM)"
    user_id = interaction.user.id
    user_name = interaction.user.display_name

    res = await asyncio.to_thread(core.process_user_attendance, guild_id, guild_name, user_id, user_name)
    cal_info = await asyncio.to_thread(core.build_monthly_attendance_calendar, guild_id, guild_name, user_id, user_name)

    guild_stats = res["guild_stats"]
    global_stats = res["global_stats"]
    oshi_name = res["oshi"]
    total_crystals = res.get("crystals", 0)
    gained_crystals = res.get("gained_crystals", 100)
    milestone_bonus = res.get("milestone_bonus", 0)
    my_sekai_bonus = res.get("my_sekai_bonus", 0)
    life_bonus = res.get("life_bonus", 0)
    life_bonus_reasons = res.get("life_bonus_reasons", [])
    newly_claimed = res.get("newly_claimed_milestones", [])
    quick_view = AttendanceQuickActionView(bot_instance, interaction.user)

    ms_summary_lines = []
    for m in cal_info.get("milestones", []):
        if m["achieved"]:
            ms_summary_lines.append(f"{m['emoji']} **{m['title']} (`{m['days']}일`)** — ✅ **`+{m['reward']:,}💎 수령 완료`**")
        else:
            ms_summary_lines.append(f"{m['emoji']} **{m['title']} (`{m['days']}일`)** — ⏳ `+{m['reward']:,}💎` *(남은 출석 `{m['remaining_days']}일`)*")

    # 현재 서버에서 오늘(00:00 이후) 이미 출석한 경우
    if res["already_checked"]:
        rem_time_str = core.get_time_until_midnight_str()
        bonus_notice = (
            f"\n🎉 **미수령 개근 마일스톤 보너스 `+{milestone_bonus:,}💎`가 추가 지급되었습니다!**"
            if milestone_bonus > 0 else ""
        )
        dup_embed = discord.Embed(
            title=f"⏳ {user_name}님, 오늘 [{guild_name}] 출석은 이미 완료되었습니다!",
            description=(
                "출석체크는 **각 서버별로 하루 1회(자정 `00:00` 초기화)** 진행할 수 있습니다.\n"
                "*(다른 디스코드 서버에서는 오늘 아직 출석하지 않았다면 추가로 출석 가능합니다!)*"
                f"{bonus_notice}\n\n"
                f"• **🏠 `{guild_name}` 서버 기록:** 누적 **`{guild_stats.get('total_days', 1):,}일`** · 연속 **`{guild_stats.get('streak', 1):,}일 🔥`**\n"
                f"• **🗓️ 이번 달(`{cal_info['month']}월`) 출석:** **`{cal_info['month_count']}/{cal_info['days_in_month']}일`** ({cal_info['month_rate']:.1f}%)\n"
                f"• **💎 보유 크리스탈:** **`{total_crystals:,}개`** (🏠 마이세카이 이자: `+{my_sekai_bonus}💎/일`) · **⏰ 자정까지:** `{rem_time_str}`"
            ),
            color=discord.Color.orange(),
            timestamp=datetime.datetime.now(core.KST)
        )
        dup_embed.set_thumbnail(url=interaction.user.display_avatar.url)
        dup_embed.add_field(
            name=f"🗓️ {cal_info['year']}년 {cal_info['month']}월 출석 캘린더 (🌟오늘 · ✅출석 · ·미출석)",
            value=f"```text\n{cal_info['calendar_text']}\n```",
            inline=False
        )
        dup_embed.add_field(
            name="🎁 이번 달 개근 보상 마일스톤",
            value="\n".join(ms_summary_lines),
            inline=False
        )
        dup_embed.set_footer(text="각 서버별 1일 1회 출석 가능 (매일 00:00 KST 초기화)")
        return dup_embed, None, quick_view

    # 현재 서버 오늘 첫 출석 성공 시
    preferred_card = None
    if oshi_name:
        oshi_char_id = next((cid for cid, info in core.CHARACTER_MAP.items() if info["name"] == oshi_name), None)
        if oshi_char_id:
            oshi_cos = core.get_user_equipped_costume(guild_id, user_id, oshi_char_id)
            if (
                oshi_cos
                and oshi_cos.get("card_id")
                and oshi_cos.get("card_id") > 0
                and oshi_cos.get("origin_char_id") == oshi_char_id
            ):
                preferred_card = next(
                    (c for c in core.PROSEKA_KR_CARDS if c.get("id") == oshi_cos["card_id"] and c.get("char_id") == oshi_char_id),
                    None,
                )

    quote_info = dict(core.get_random_proseka_quote(preferred_oshi=oshi_name, preferred_card=preferred_card))
    primary_card = quote_info.get("card") if isinstance(quote_info.get("card"), dict) else None

    # 일러스트를 먼저 확정하여, 1순위 카드 이미지 조회 실패로 대체 카드로 폴백되더라도
    # 대사·카드 출처·일러스트가 항상 100% 일치하도록 동기화합니다.
    candidates = _build_attendance_card_candidates(quote_info, max_candidates=3)
    selected_card: dict | None = None
    attached_file: discord.File | None = None
    verified_image_url: str | None = None

    for cand in candidates:
        img_bytes, filename = await asyncio.to_thread(core.fetch_proseka_card_image_bytes, cand, "auto")
        if img_bytes and filename:
            selected_card = cand
            attached_file = discord.File(io.BytesIO(img_bytes), filename=filename)
            break

    if selected_card is None:
        for cand in candidates:
            verified_url = core.get_verified_proseka_card_image_url(cand, "auto")
            if verified_url:
                selected_card = cand
                verified_image_url = verified_url
                break

    if selected_card is not None and not _is_same_attendance_card(primary_card, selected_card):
        if quote_info.get("quote_matches_card", primary_card is not None):
            quote_info = core.build_proseka_quote_from_card(selected_card)
        else:
            quote_info["card"] = selected_card

    is_oshi_match = bool(oshi_name and quote_info.get("char_name") == oshi_name)
    oshi_badge = " 💖 **[내 오시 등장!]**" if is_oshi_match else ""

    if selected_card is not None and quote_info.get("quote_matches_card") is False:
        source_line = (
            f"└ 🏷️ 대사 출처: `{quote_info['source']}` · "
            f"🖼️ 일러스트: `{core.format_proseka_card_source(selected_card)}`"
        )
    else:
        source_line = f"└ 🏷️ 출처: `{quote_info['source']}`"

    milestone_banner = ""
    if newly_claimed:
        m_titles = ", ".join(f"{m['emoji']}{m['title']}(+{m['reward']}💎)" for m in newly_claimed)
        milestone_banner = f"\n🎊 **개근 마일스톤 달성 축하 보너스:** **{m_titles}** 추가 지급!"
    if my_sekai_bonus > 0:
        milestone_banner += f"\n🏠 **마이세카이 미니 룸 이자 보너스:** **`+{my_sekai_bonus:,}💎`** 추가 지급!"
    if life_bonus > 0:
        l_reasons = ", ".join(life_bonus_reasons) if life_bonus_reasons else "동반 펫·공동농장·요리 버프"
        milestone_banner += f"\n🐾 **생활 컨텐츠(펫/공동농장/요리) 출석 보너스:** **`+{life_bonus:,}💎`** ({l_reasons})"

    embed = discord.Embed(
        title=f"🌟 {user_name}님, [{guild_name}] 오늘의 출석체크 완료! (+{gained_crystals:,} 💎)",
        description=(
            f"💬 **오늘의 세카이 메시지** — **{quote_info['char_name']}** ({quote_info['unit']}){oshi_badge}\n"
            f"> **\"{quote_info['quote']}\"**\n"
            f"{source_line}"
            f"{milestone_banner}"
        ),
        color=discord.Color.from_rgb(255, 105, 180) if is_oshi_match else discord.Color.from_rgb(0, 204, 221),
        timestamp=datetime.datetime.now(core.KST)
    )
    embed.set_thumbnail(url=interaction.user.display_avatar.url)
    embed.add_field(
        name=f"🏠 {guild_name} 서버 출석",
        value=f"누적 **`{guild_stats.get('total_days', 1):,}일`** · 연속 **`{guild_stats.get('streak', 1):,}일 🔥`**\n*(최고 연속 `{guild_stats.get('max_streak', 1):,}일`)*",
        inline=True
    )
    breakdown_parts = ["기본 100"]
    if my_sekai_bonus > 0:
        breakdown_parts.append(f"🏠{my_sekai_bonus}")
    if life_bonus > 0:
        breakdown_parts.append(f"🐾{life_bonus}")
    if milestone_bonus > 0:
        breakdown_parts.append(f"🎁{milestone_bonus}")
    sekai_sub = f" ({' + '.join(breakdown_parts)})" if len(breakdown_parts) > 1 else ""
    embed.add_field(
        name="💎 크리스탈 & 통합 기록",
        value=f"**`+{gained_crystals:,}개 획득!`**{sekai_sub}\n보유: **`{total_crystals:,}개`** · 통합 `{global_stats.get('total_days', 1):,}회`",
        inline=True
    )
    embed.add_field(
        name=f"🗓️ {cal_info['year']}년 {cal_info['month']}월 출석 캘린더 ({cal_info['month_count']}/{cal_info['days_in_month']}일 출석)",
        value=f"```text\n{cal_info['calendar_text']}\n```\n└ {cal_info['month_bar']}",
        inline=False
    )
    embed.add_field(
        name="🎁 이번 달 개근 보상 마일스톤 현황",
        value="\n".join(ms_summary_lines),
        inline=False
    )
    embed.set_footer(text="각 서버별 1일 1회 출석 가능 (매일 00:00 KST 초기화)")

    if attached_file is not None:
        embed.set_image(url=f"attachment://{attached_file.filename}")
        return embed, attached_file, quick_view

    if verified_image_url:
        embed.set_image(url=verified_image_url)

    return embed, None, quick_view


class AttendanceCalendarView(core.SafeView):
    _v2_overflow_menus = (
        {
            'row': 0,
            'groups': (
                ('🔗 출석 바로가기', ('rank_btn', 'pokedex_btn', 'refresh_cal_btn')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'rank_btn': '서버 및 전체 출석 랭킹 보드를 엽니다.',
        'pokedex_btn': '프로세카 카드 도감을 확인합니다.',
        'refresh_cal_btn': '출석 달력을 새로고침합니다.',
    }
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    """이번 달 출석 날짜 시각적 달력과 개근 보상 마일스톤(7/14/21/28일)을 보여주는 전용 뷰"""
    _v2_hero_cta = ("check_now_btn",)
    def __init__(self, bot_instance, user: discord.User, cal_info: dict):
        super().__init__(timeout=600)
        self.bot_instance = bot_instance
        self.user = user
        if not cal_info or "year" not in cal_info:
            uid = user.id if user else 0
            uname = getattr(user, "display_name", "유저")
            cal_info = core.build_monthly_attendance_calendar(0, "현재 서버", uid, uname)
        self.cal_info = cal_info
        self.check_now_btn.disabled = bool(cal_info.get("checked_today", False))
        if self.check_now_btn.disabled:
            self.check_now_btn.label = "✅ 오늘 출석 완료됨"

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if interaction.user.id != self.user.id:
            await core.safe_send_response(
                interaction,
                content="❌ 본인의 출석 캘린더만 조작할 수 있습니다.",
                ephemeral=True
            )
            return False
        return True

    def build_embed(self):
        if not self.cal_info or "year" not in self.cal_info:
            uid = self.user.id if self.user else 0
            uname = getattr(self.user, "display_name", "유저")
            self.cal_info = core.build_monthly_attendance_calendar(0, "현재 서버", uid, uname)
        c = self.cal_info
        guild_stats = c.get("guild_stats", {})
        ms_lines = []
        for m in c.get("milestones", []):
            if m["achieved"]:
                ms_lines.append(
                    f"{m['emoji']} **{m['days']}일 개근 ({m['title']})** ➔ 💎 **`+{m['reward']:,} 크리스탈`** ✅ **[달성 완료!]**"
                )
            else:
                ms_lines.append(
                    f"{m['emoji']} **{m['days']}일 개근 ({m['title']})** ➔ 💎 **`+{m['reward']:,} 크리스탈`** *(달성까지 `{m['remaining_days']}일` 남음)*"
                )

        today_s = core.get_today_str()
        yesterday_s = (datetime.datetime.now(core.KST).date() - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
        last_att_date = str(guild_stats.get("last_date") or "")
        eff_streak = int(guild_stats.get("streak", 0) or 0) if last_att_date in (today_s, yesterday_s) else 0

        embed = discord.Embed(
            title=f"🗓️ {self.user.display_name}님의 {c['year']}년 {c['month']}월 출석 캘린더 & 개근 마일스톤",
            description=(
                f"• **기준 서버:** `{c.get('guild_name', '현재 서버')}` (서버별 1일 1회 독립 출석)\n"
                f"• **이번 달 출석 달성률:** **`{c['month_count']}일 / {c['days_in_month']}일`** (연속 `{eff_streak}일 🔥` · 누적 `{guild_stats.get('total_days', 0)}일`)\n"
                f"└ {c['month_bar']}\n"
                f"• **💎 현재 보유 크리스탈:** **`{c.get('crystals', 0):,}개`**"
            ),
            color=discord.Color.from_rgb(0, 204, 221),
            timestamp=datetime.datetime.now(core.KST)
        )
        _avatar_url = getattr(getattr(self.user, "display_avatar", None), "url", None)
        if _avatar_url:
            embed.set_thumbnail(url=_avatar_url)
        embed.add_field(
            name=f"📅 {c['month']}월 출석 도장 달력 (🌟:오늘출석 · ✅:출석완료 · 📍:오늘미출석 · ·:미출석)",
            value=f"```text\n{c['calendar_text']}\n```",
            inline=False
        )
        embed.add_field(
            name="🎁 월간 개근 보상 마일스톤 (출석 달성 시 자동 지급)",
            value="\n".join(ms_lines),
            inline=False
        )
        embed.set_footer(text="매일 출석하여 이번 달 7일 / 14일 / 21일 / 28일 개근 보너스 크리스탈(최대 +3,800💎)을 모두 받아보세요!")
        return embed

    @discord.ui.button(label="📅 오늘 출석체크 하기", style=discord.ButtonStyle.primary, row=0)
    async def check_now_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        embed, file, view = await execute_and_build_attendance_response(interaction, self.bot_instance)
        guild_id = interaction.guild_id or 0
        guild_name = interaction.guild.name if interaction.guild else "개인 메시지(DM)"
        self.cal_info = await asyncio.to_thread(
            core.build_monthly_attendance_calendar,
            guild_id,
            guild_name,
            interaction.user.id,
            interaction.user.display_name
        )
        self.check_now_btn.disabled = True
        self.check_now_btn.label = "✅ 출석 완료"
        try:
            await core.edit_v2(interaction.message, embed=self.build_embed(), view=self)
        except Exception:
            pass
        if file:
            await core.send_v2(interaction.followup, embed=embed, file=file, view=view, wait=True)
        else:
            await core.send_v2(interaction.followup, embed=embed, view=view, wait=True)

    @discord.ui.button(label="🏆 출석랭킹", style=discord.ButtonStyle.secondary, row=0)
    async def rank_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        data = await asyncio.to_thread(core.load_data)
        init_scope = "guild" if interaction.guild else "global"
        view = AttendanceRankingView(interaction, data, initial_scope=init_scope, initial_sort="total")
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)

    @discord.ui.button(label="📖 카드도감", style=discord.ButtonStyle.success, row=1)
    async def pokedex_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        guild_id = interaction.guild_id or 0
        stats = await asyncio.to_thread(core.get_card_pokedex_stats, guild_id, interaction.user.id)
        view = CardPokedexView(interaction.user, stats, guild_id=guild_id)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=1)
    async def refresh_cal_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        guild_id = interaction.guild_id or 0
        guild_name = interaction.guild.name if interaction.guild else "개인 메시지(DM)"
        self.cal_info = await asyncio.to_thread(
            core.build_monthly_attendance_calendar,
            guild_id,
            guild_name,
            self.user.id,
            self.user.display_name,
        )
        self.check_now_btn.disabled = bool(self.cal_info.get("checked_today", False))
        self.check_now_btn.label = "✅ 출석 완료" if self.check_now_btn.disabled else "📅 오늘 출석체크"
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


class AttendanceQuickActionView(core.SafeView):
    """출석체크 결과 하단에서 바로 월간 캘린더, 일일 루틴, 출석 랭킹, 오늘목표, 카드도감, /설정으로 이동하는 버튼 뷰"""
    _v2_hero_cta = ("open_calendar",)
    _v2_overflow_menus = (
        {
            "groups": (
                ("📅 오늘·생활", ("open_todo_grass", "open_my_farm")),
                ("🎮 컨텐츠·설정", ("open_pokedex", "open_weekly_lottery", "open_quick_menu")),
            ),
            "row": 0,
        },
    )
    _v2_overflow_descriptions = {
        "open_todo_grass": "오늘 목표 체크리스트와 은하수 잔디 기록",
        "open_my_farm": "개인 농장 수확·파종 관리",
        "open_pokedex": "보유 카드 도감과 수집률 확인",
        "open_weekly_lottery": "주간 복권 응모 및 당첨 확인",
        "open_quick_menu": "봇 전체 설정·바로가기 메뉴(/설정)",
    }
    def __init__(self, bot_instance, user: discord.User):
        super().__init__(timeout=600)
        self.bot_instance = bot_instance
        self.user = user

    async def _check_feat(self, interaction: discord.Interaction, feat_key: str, label: str) -> bool:
        gid = interaction.guild_id or 0
        if gid and not core.is_guild_feature_enabled(gid, feat_key):
            await core.safe_send_response(
                interaction,
                f"⛔ 이 서버에서는 **{label}** 기능이 관리자에 의해 비활성화되어 있습니다.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="🗓️ 출석 캘린더", style=discord.ButtonStyle.primary, row=0)
    async def open_calendar(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_feat(interaction, "feat_attendance_cal", "월간 출석달력"):
            return
        await core.safe_defer(interaction)
        guild_id = interaction.guild_id or 0
        guild_name = interaction.guild.name if interaction.guild else "개인 메시지(DM)"
        cal_info = await asyncio.to_thread(
            core.build_monthly_attendance_calendar,
            guild_id,
            guild_name,
            interaction.user.id,
            interaction.user.display_name
        )
        view = AttendanceCalendarView(self.bot_instance, interaction.user, cal_info)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)

    @discord.ui.button(label="☀️ 일일 루틴", style=discord.ButtonStyle.success, row=0)
    async def open_daily_routine(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_feat(interaction, "feat_daily_routine", "오늘의 일일 루틴"):
            return
        await core.safe_defer(interaction)
        from cogs import routine as routine_cog
        gid = interaction.guild_id or 0
        view = routine_cog.DailyRoutineHubView(self.bot_instance or interaction.client, interaction.user, gid)
        await view.reload()
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        view.message = msg

    @discord.ui.button(label="🏆 출석랭킹", style=discord.ButtonStyle.secondary, row=0)
    async def open_guild_rank(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_feat(interaction, "feat_attendance_rank", "출석체크 랭킹"):
            return
        await core.safe_defer(interaction)
        data = await asyncio.to_thread(core.load_data)
        init_scope = "guild" if interaction.guild else "global"
        view = AttendanceRankingView(interaction, data, initial_scope=init_scope, initial_sort="total")
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)

    @discord.ui.button(label="🌱 오늘목표", style=discord.ButtonStyle.secondary, row=0)
    async def open_todo_grass(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_feat(interaction, "feat_todo_grass", "오늘목표 & 은하수잔디"):
            return
        await core.safe_defer(interaction)

        def _ensure_todo(fresh: dict) -> dict:
            profile = core.ensure_user_profile(fresh, interaction.user.id, interaction.user.display_name)
            core.ensure_user_todo_today(profile)
            return profile

        profile = await core.async_mutate_data(_ensure_todo)
        view = TodoTrackerView(interaction.user, profile)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)

    @discord.ui.button(label="📖 카드도감", style=discord.ButtonStyle.secondary, row=1)
    async def open_pokedex(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_feat(interaction, "feat_pokedex_hub", "카드 도감"):
            return
        await core.safe_defer(interaction)
        guild_id = interaction.guild_id or 0
        stats = await asyncio.to_thread(core.get_card_pokedex_stats, guild_id, interaction.user.id)
        view = CardPokedexView(interaction.user, stats, guild_id=guild_id)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)

    @discord.ui.button(label="🎟️ 주간추첨", style=discord.ButtonStyle.primary, row=1)
    async def open_weekly_lottery(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        import cogs.economy as econ_cog
        gid = interaction.guild_id or 0
        view = econ_cog.LotteryStudioView(interaction.user, gid)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)

    @discord.ui.button(label="🌾 내 농장", style=discord.ButtonStyle.success, row=1)
    async def open_my_farm(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_feat(interaction, "feat_life_farm", "개인 농장"):
            return
        await core.safe_defer(interaction)
        import cogs.life as life_cog
        gid = interaction.guild_id or 0
        view = life_cog.FarmView(interaction.user, gid)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)

    @discord.ui.button(label="⚙️ /설정", style=discord.ButtonStyle.secondary, row=1)
    async def open_quick_menu(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        try:
            from cogs import dashboard as dash_cog
            dash_view = dash_cog.MasterDashboardView(
                bot=self.bot_instance or interaction.client,
                user=interaction.user,
                guild=interaction.guild,
                data=data,
            )
            msg = await core.send_v2(interaction.followup, embed=dash_view.build_embed(), view=dash_view, ephemeral=True, wait=True)
            dash_view.message = msg
            return
        except Exception:
            pass
        menu_view = QuickMenuHubView(self.bot_instance, interaction.user, interaction.guild, data)
        msg = await core.send_v2(interaction.followup, embed=menu_view.build_embed(), view=menu_view, ephemeral=True, wait=True)
        menu_view.message = msg


# ==========================================
# 올인원 빠른 실행 리모컨 뷰 & 드롭다운 (레거시 !메뉴 호환)
# ==========================================
class CommandRemoteSelect(discord.ui.Select):
    """주요 기능을 1초 만에 바로 실행하는 리모컨 검색/선택 드롭다운"""
    def __init__(self, bot_instance, user: discord.User):
        self.bot_instance = bot_instance
        self.user = user
        options = [
            discord.SelectOption(label="📅 일일 출석체크 & 달력", value="attendance", description="자정 기준 하루 1회 출석하고 +100💎 및 월간 마일스톤 받기"),
            discord.SelectOption(label="🌱 오늘의 목표 & 잔디", value="todo", description="오늘의 To-Do 체크 및 7일 은하수 잔디 심기"),
            discord.SelectOption(label="🎰 프로세카 뽑기 (10회)", value="pull_10", description="프로세카 10회 연속 뽑기 (★3 이상 확정 / 시각별 유닛 픽업)"),
            discord.SelectOption(label="🌠 원신 기원 (10회)", value="genshin_10", description="원신 10회 기원 (캐릭터·신의 주조 무기·성유물 시각별 로테이션)"),
            discord.SelectOption(label="🚆 스타레일 워프 (10회)", value="hsr_10", description="붕괴: 스타레일 10회 워프 (캐릭터·광추·유물 시각별 로테이션)"),
            discord.SelectOption(label="🎣 세카이 낚시 출조 (호수·강·바다)", value="fishing_cast", description="실제 어종 낚시 · 수역 탐사 · 수족관 · 최대어 랭킹"),
            discord.SelectOption(label="🏆 낚시 랭킹 (대물 보드)", value="fishing_rank", description="서버 내 물고기 최대 크기(cm)·무게(kg) 순위 & 랭커 정보"),
            discord.SelectOption(label="📅 프로세카 미래시", value="forecast", description="프로세카 한섭 이벤트 미래시 달력 & 일섭 비교 상세 타임라인"),
            discord.SelectOption(label="🎶 실시간 이벤트 정보", value="event_info", description="한섭/일섭 실시간 이벤트 및 가챠 배너 정보"),
            discord.SelectOption(label="🎒 프로세카 카드 보관함", value="my_chars", description="뽑은 캐릭터 보관함 & 잠금(🔒) 관리"),
            discord.SelectOption(label="👗 캐릭터 3D 의상실", value="wardrobe", description="캐릭터 3D 의상 착용·어나더 컬러 및 타 캐릭터 의상 제작"),
            discord.SelectOption(label="⚔️ 세카이 라이브", value="sekai_live", description="5인 유닛 덱 & 3D 의상 시너지 세카이 라이브 + 스탬프 랠리"),
            discord.SelectOption(label="📖 프로세카 카드 도감", value="pokedex", description="캐릭터별 수집률(%) 및 미보유 카드 조회"),
            discord.SelectOption(label="🌟 내 통합 프로필", value="profile", description="오시 일러, 덱, 출석, 가챠 통계 프로필 카드"),
            discord.SelectOption(label="🏆 프로세카 가챠 랭킹", value="gacha_rank", description="도감 수집률 & ★4/생일 카드 최다 보유 랭킹"),
            discord.SelectOption(label="🎧 음악 지금 1곡 추천", value="music_now", description="현재 설정 조건으로 세카이 감성 음악 선곡"),
            discord.SelectOption(label="💿 플레이리스트 스튜디오", value="playlist", description="유튜브·스포티파이·사클 나만의 음악 플리 제작 및 공유"),
            discord.SelectOption(label="📋 D-Day 잔디 전광판", value="dday_list", description="등록된 모든 D-Day 전광판 진행 상황 확인"),
            discord.SelectOption(label="💑 파트너 스튜디오", value="partner", description="연인·친구 파트너 맺기 및 공동 D-Day 관리"),
            discord.SelectOption(label="🎂 멤버 생일 전광판 & 등록", value="birthday", description="멤버 생일 전광판 조회 및 내 생일 등록 (+500💎 축하)"),
            discord.SelectOption(label="⏰ 개인 알림 예약", value="reminder", description="개인 알림 예약 및 목록 관리"),
            discord.SelectOption(label="🎮 게임 파티·팀원 모집", value="recruit", description="프로세카·원신·스타레일 등 게임 파티/팀원 모집"),
            discord.SelectOption(label="🌤️ 실시간 기상청 날씨", value="weather", description="기상청/ECMWF 실시간 날씨·미세먼지·강수확률"),
            discord.SelectOption(label="🔤 실시간 끝말잇기", value="word_chain", description="표준 두음법칙 적용 끝말잇기 대결 (+80💎 · 일 3회)"),
            discord.SelectOption(label="❓ /도움말", value="help", description="norosi 봇 전체 명령어 카테고리별 상세 도움말"),
        ][:25]
        super().__init__(
            placeholder="🔍 리모컨 기능 선택...",
            min_values=1,
            max_values=1,
            options=options,
            row=0,
            custom_id="norosi:QuickMenuHubView:command_remote_select",
        )

    async def callback(self, interaction: discord.Interaction):
        val = self.values[0]
        if val == "recruit":
            if not interaction.guild:
                await core.safe_send_response(interaction, "❌ **파티·팀원 모집** 기능은 디스코드 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
                return
            await core.safe_send_modal(interaction, RecruitModal())
            return

        if val == "attendance":
            await core.safe_defer(interaction)
            embed, file, view = await execute_and_build_attendance_response(interaction, self.bot_instance)
            if file:
                await core.send_v2(interaction.followup, embed=embed, file=file, view=view, wait=True)
            else:
                await core.send_v2(interaction.followup, embed=embed, view=view, wait=True)
        elif val == "att_calendar":
            await core.safe_defer(interaction)
            guild_id = interaction.guild_id or 0
            guild_name = interaction.guild.name if interaction.guild else "개인 메시지(DM)"
            cal_info = await asyncio.to_thread(
                core.build_monthly_attendance_calendar,
                guild_id,
                guild_name,
                interaction.user.id,
                interaction.user.display_name
            )
            view = AttendanceCalendarView(self.bot_instance, interaction.user, cal_info)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        elif val == "att_rank":
            await core.safe_defer(interaction)
            data = await asyncio.to_thread(core.load_data)
            init_scope = "guild" if interaction.guild else "global"
            view = AttendanceRankingView(interaction, data, initial_scope=init_scope, initial_sort="total")
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        elif val == "todo":
            await core.safe_defer(interaction)

            def _ensure_todo(fresh: dict) -> dict:
                profile = core.ensure_user_profile(fresh, interaction.user.id, interaction.user.display_name)
                core.ensure_user_todo_today(profile)
                return profile

            profile = await core.async_mutate_data(_ensure_todo)
            view = TodoTrackerView(interaction.user, profile)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        elif val == "forecast":
            await core.safe_defer(interaction)
            now = datetime.datetime.now(core.KST)
            view = EventForecastView(interaction.user, now.year, now.month)
            embed = await asyncio.to_thread(view.build_embed)
            await core.send_v2(interaction.followup, embed=embed, view=view, wait=True)
        elif val in ("genshin_10", "genshin_wish"):
            import cogs.genshin as genshin_mod
            pv = genshin_mod.GenshinPullAgainView(interaction.user, banner_key="char1", skip_anim=False, practice=False, last_count=10)
            await pv._run_repull_with_cooldown(interaction, 10)
        elif val in ("hsr_10", "hsr_warp"):
            import cogs.hsr as hsr_mod
            wv = hsr_mod.HSRWarpAgainView(interaction.user, banner_key="char1", skip_anim=False, practice=False, last_count=10)
            await wv._run_rewarp_with_cooldown(interaction, 10)
        elif val == "event_info":
            await core.safe_defer(interaction)
            info = await asyncio.to_thread(core.fetch_live_event_and_gacha_info, "kr")
            ev = info.get("event")
            gachas = info.get("gachas", [])
            embed = discord.Embed(
                title=f"🎶 프로세카 {info['server_label']} 실시간 이벤트 & 가챠 알리미",
                color=discord.Color.from_rgb(0, 204, 221),
                timestamp=datetime.datetime.now(core.KST)
            )
            if ev:
                ev_name = ev.get("name", "제목 없음")
                ev_type = core.EVENT_TYPE_MAP.get(ev.get("eventType", ""), "🎵 이벤트")
                start_ms = ev.get("startAt", 0)
                end_ms = ev.get("aggregateAt") or ev.get("closedAt") or 0
                start_dt = datetime.datetime.fromtimestamp(start_ms / 1000, tz=core.KST).strftime("%Y-%m-%d %H:%M") if start_ms else "-"
                end_dt = datetime.datetime.fromtimestamp(end_ms / 1000, tz=core.KST).strftime("%Y-%m-%d %H:%M") if end_ms else "-"
                galaxy_bar = core.get_timestamp_galaxy_bar(start_ms, end_ms)
                embed.add_field(
                    name=f"🏆 [{info['event_status']}] {ev_name}",
                    value=f"• **종류:** {ev_type} (ID: `{ev.get('id')}`)\n• **기간:** `{start_dt}` ~ `{end_dt}` (KST)\n└ {galaxy_bar}",
                    inline=False
                )
            if gachas:
                g_lines = []
                for g in gachas[:5]:
                    g_name = g.get("name", "가챠")
                    g_end_ms = g.get("endAt", 0)
                    g_end_dt = datetime.datetime.fromtimestamp(g_end_ms / 1000, tz=core.KST).strftime("%m/%d %H:%M") if g_end_ms else "-"
                    g_lines.append(f"• **{g_name}** (종료: `{g_end_dt}`)")
                embed.add_field(name=f"🎰 현재 진행 중인 가챠 배너 ({len(gachas)}개)", value="\n".join(g_lines), inline=False)
            action_view = EventInfoView(self.bot_instance, interaction.user)
            await core.send_v2(interaction.followup, embed=embed, view=action_view, wait=True)
        elif val in ("pull_1", "pull_10"):
            count = 1 if val == "pull_1" else 10
            repull_view = GachaPullAgainView(interaction.user, guild_id=interaction.guild_id or 0)
            await repull_view._handle_repull(interaction, count, edit_in_place=False)
        elif val == "fishing_cast":
            fishing_cog = self.bot_instance.get_cog("낚시") or self.bot_instance.get_cog("FishingCog")
            if fishing_cog:
                await fishing_cog._open_cast_hub(interaction)
            else:
                await core.safe_send_response(interaction, "❌ 낚시 모듈이 로드되지 않았습니다.", ephemeral=True)
        elif val == "fishing_rank":
            await core.safe_defer(interaction)
            from cogs.fishing import FishingRankingView
            view = FishingRankingView(interaction.user, guild_id=interaction.guild_id or 0)
            msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
            view.message = msg
        elif val == "my_chars":
            await core.safe_defer(interaction)
            data = await asyncio.to_thread(core.load_data)
            u_key = str(interaction.user.id)
            user_cards_dict = core.safe_get_dict(data, "gacha_users", core.GLOBAL_GACHA_BUCKET, u_key, "cards")
            view = MyInventoryView(interaction.user, list(user_cards_dict.values()), items_per_page=10, guild_id=interaction.guild_id or 0)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        elif val == "pokedex":
            await core.safe_defer(interaction)
            guild_id = interaction.guild_id or 0
            stats = await asyncio.to_thread(core.get_card_pokedex_stats, guild_id, interaction.user.id)
            view = CardPokedexView(interaction.user, stats, guild_id=guild_id)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        elif val == "dup_convert":
            await core.safe_defer(interaction, ephemeral=True)
            guild_id = interaction.guild_id or 0
            preview = await asyncio.to_thread(core.preview_duplicate_cards, guild_id, interaction.user.id)
            view = DuplicateConvertConfirmView(guild_id, interaction.user, preview)
            await core.safe_send_response(interaction, embed=view.build_preview_embed(), view=view, ephemeral=True)
        elif val == "wardrobe":
            await core.safe_defer(interaction)
            view = CharacterCostumeWardrobeView(interaction.user, guild_id=interaction.guild_id or 0)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        elif val == "master_rank":
            await core.safe_defer(interaction)
            view = MasterRankView(interaction.user, guild_id=interaction.guild_id or 0)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        elif val == "sekai_live":
            await core.safe_defer(interaction)
            view = SekaiLiveView(interaction.user, guild_id=interaction.guild_id or 0)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        elif val == "profile":
            gacha_cog = self.bot_instance.get_cog("GachaCog")
            if gacha_cog:
                await gacha_cog.my_profile_cmd.callback(gacha_cog, interaction, None)
        elif val == "gacha_rank":
            gacha_cog = self.bot_instance.get_cog("GachaCog")
            if gacha_cog:
                await gacha_cog.gacha_ranking_cmd.callback(gacha_cog, interaction)
        elif val == "server_log":
            logger_cog = self.bot_instance.get_cog("LoggerCog")
            if logger_cog:
                await logger_cog.set_server_log_channel_cmd.callback(logger_cog, interaction, None, None)
        elif val == "music_now":
            await core.safe_defer(interaction)
            data = await asyncio.to_thread(core.load_data)
            prefs = core.as_dict(data.get("music_prefs")) or core.DEFAULT_CONFIG["music_prefs"]
            track_info, error = await core.get_recommended_music(prefs)
            if error or not track_info:
                await interaction.followup.send(f"❌ **음악 추천 실패:** {error}", ephemeral=True)
                return
            embed, view = self.bot_instance.build_music_embed_and_view(track_info, prefs, is_morning=False)
            await core.send_v2(interaction.followup, embed=embed, view=view, wait=True)
        elif val == "music_vault":
            music_cog = self.bot_instance.get_cog("MusicCog")
            if music_cog:
                await music_cog.my_music_library_cmd.callback(music_cog, interaction)
        elif val == "playlist":
            await core.safe_defer(interaction)
            data = await asyncio.to_thread(core.load_data)
            studio = PlaylistStudioView(interaction.user, interaction.user, data)
            await core.send_v2(interaction.followup, embed=studio.build_embed(), view=studio, wait=True)
        elif val == "dday_list":
            dday_cog = self.bot_instance.get_cog("DDayCog")
            if dday_cog:
                await dday_cog.list_dday.callback(dday_cog, interaction)
        elif val == "dday_past":
            dday_cog = self.bot_instance.get_cog("DDayCog")
            if dday_cog:
                await dday_cog.past_dday_cmd.callback(dday_cog, interaction)
        elif val == "birthday":
            await core.safe_defer(interaction)
            guild = interaction.guild

            def _load_bday_qs() -> dict:
                with core._DATA_LOCK:
                    d = core.load_data()
                    if guild is not None and core.maybe_migrate_legacy_birthdays_for_guild_in_data(d, guild) > 0:
                        core.save_data(d)
                    return d

            data = await asyncio.to_thread(_load_bday_qs)
            view = BirthdayBoardView(interaction.user, guild, data)
            embed, banner_file = await view.build_embed_and_banner()
            send_kw: dict = {"embed": embed, "view": view, "wait": True}
            if banner_file is not None:
                send_kw["file"] = banner_file
            await core.send_v2(interaction.followup, **send_kw)
        elif val == "reminder":
            await core.safe_defer(interaction, ephemeral=True)
            data = await asyncio.to_thread(core.load_data)
            view = ReminderHubView(interaction.user, interaction.channel_id, interaction.guild_id, data)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, ephemeral=True, wait=True)
        elif val == "weather":
            stats_cog = self.bot_instance.get_cog("StatsCog")
            if stats_cog:
                await stats_cog.accurate_weather_cmd.callback(stats_cog, interaction, "서울")
        elif val == "word_chain":
            stats_cog = self.bot_instance.get_cog("StatsCog")
            if stats_cog:
                await stats_cog.word_chain_game_cmd.callback(stats_cog, interaction, None, None)
        elif val == "roulette":
            stats_cog = self.bot_instance.get_cog("StatsCog")
            if stats_cog:
                await stats_cog.russian_roulette_cmd.callback(stats_cog, interaction, 1, 0)
        elif val == "user_info":
            stats_cog = self.bot_instance.get_cog("StatsCog")
            if stats_cog:
                await stats_cog.user_profile_info_cmd.callback(stats_cog, interaction, None)
        elif val == "server_stats":
            stats_cog = self.bot_instance.get_cog("StatsCog")
            if stats_cog:
                await stats_cog.server_stats_cmd.callback(stats_cog, interaction, None, None)
        elif val == "dday_secret":
            await core.safe_defer(interaction, ephemeral=True)
            data = await asyncio.to_thread(core.load_data)
            u_key = str(interaction.user.id)
            prof = core.ensure_user_profile(data, u_key, interaction.user.display_name)
            view = SecretDDayHubView(interaction.user, core.as_dict(prof.get("secret_ddays")))
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, ephemeral=True, wait=True)
        elif val == "partner":
            dday_cog = self.bot_instance.get_cog("DDayCog")
            if dday_cog:
                await dday_cog.partner_cmd.callback(dday_cog, interaction, None, None, None, None)
        elif val == "suggest":
            sugg_view = SuggestionTypeSelectView(self.bot_instance)
            await core.safe_send_response(interaction, embed=sugg_view.build_overview_embed(), view=sugg_view, ephemeral=True)
        elif val == "help":
            embed = build_help_embed("all")
            await core.safe_send_response(interaction, embed=embed, view=HelpCategoryView(bot_instance=self.bot_instance, author=interaction.user), ephemeral=True)
        else:
            await core.safe_send_response(interaction, content=f"💡 선택하신 기능(`/{val}`)은 채팅창에 직접 명령어를 입력하여 실행할 수 있습니다.", ephemeral=True)


class QuickMenuHubView(core.SafeView):
    """이전 빠른 메뉴 호환 래퍼 — 통합 설정 허브(/설정, MasterDashboardView)로 즉시 연결"""
    def __new__(cls, bot_instance=None, user: discord.User | discord.Member | None = None, guild: discord.Guild | None = None, data: dict | None = None, **kwargs):
        from cogs.dashboard import MasterDashboardView
        bot_obj = bot_instance or kwargs.get("bot")
        return MasterDashboardView(bot=bot_obj, user=user, guild=guild, data=data)


# ==========================================
# 은하수 잔디 심기 (To-Do 트래커) Modal & View 클래스
# ==========================================
class TodoAddModal(core.SafeModal, title="🌱 오늘의 새 목표 추가"):
    _modal_intro = "오늘 달성할 할 일을 등록하면 체크 완료 시 경험치와 보상을 받을 수 있습니다."
    _modal_field_descriptions = {
        "task_title": "구체적으로 실행할 목표 한 가지를 간단히 적어 주세요.",
    }
    task_title = discord.ui.TextInput(
        label="오늘 달성할 목표를 입력하세요",
        placeholder="예: 정처기 실기 기출 1회분 풀기, 알고리즘 2문제",
        required=True,
        max_length=80
    )

    def __init__(self, tracker_view):
        super().__init__()
        self.tracker_view = tracker_view

    async def on_submit(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        u_key = str(self.tracker_view.user.id)
        u_disp = self.tracker_view.user.display_name
        clean_title = self.task_title.value.strip()

        def _add_todo_task() -> tuple[bool, dict]:
            with core._DATA_LOCK:
                data = core.load_data()
                profile = core.ensure_user_profile(data, u_key, u_disp)
                todo = core.ensure_user_todo_today(profile)
                if len(todo["tasks"]) >= 15:
                    return False, profile
                todo["tasks"].append({"title": clean_title, "done": False})
                core.sync_todo_history_today(todo)
                core.save_data(data)
                return True, profile

        added, profile = await asyncio.to_thread(_add_todo_task)
        if not added:
            await interaction.followup.send("❌ 하루 목표는 최대 15개까지 등록할 수 있습니다.", ephemeral=True)
            return

        self.tracker_view.profile = profile
        self.tracker_view.update_select_options()
        await core.safe_edit_response(interaction, embed=self.tracker_view.build_embed(), view=self.tracker_view)


class TodoTrackerView(core.SafeView):
    """오늘의 목표 체크박스 전환 및 7일간의 은하수 잔디 시각화 뷰"""
    _v2_overflow_menus = (
        {
            'row': 1,
            'groups': (
                ('⚙️ 목표 관리', ('recurring_btn', 'clear_done_btn', 'refresh_todo_btn')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'recurring_btn': '매일 반복되는 루틴 목표를 관리합니다.',
        'clear_done_btn': '완료 처리된 목표 항목을 비웁니다.',
        'refresh_todo_btn': '오늘 목표 목록을 새로고침합니다.',
    }
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_hero_cta = ("add_task_btn",)
    def __init__(self, user: discord.User, profile: dict):
        super().__init__(timeout=600)
        self.user = user
        self.profile = profile
        self.update_select_options()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(
                interaction,
                "❌ 본인의 목표 보드만 조작할 수 있습니다.",
                ephemeral=True,
            )
            return False
        return True

    def update_select_options(self):
        todo = core.ensure_user_todo_today(self.profile)
        tasks_list = [t for t in (todo.get("tasks") or []) if isinstance(t, dict)]
        if not tasks_list:
            self.toggle_select.options = [discord.SelectOption(label="등록된 목표가 없습니다", value="NONE")]
            self.toggle_select.disabled = True
        else:
            opts = []
            for idx, t in enumerate(tasks_list[:25]):
                status_icon = "✅" if t.get("done") else "⬜"
                t_title = str(t.get("title") or t.get("text") or "목표")
                label = f"{idx + 1}. {t_title}"[:95]
                desc = "클릭하여 미완료로 변경" if t.get("done") else "클릭하여 완료(🌌) 체크!"
                opts.append(discord.SelectOption(label=label, value=str(idx), emoji=status_icon, description=desc))
            self.toggle_select.options = opts
            self.toggle_select.disabled = False

    def build_embed(self):
        todo = core.ensure_user_todo_today(self.profile)
        tasks_list = [t for t in (todo.get("tasks") or []) if isinstance(t, dict)]
        done_cnt = sum(1 for t in tasks_list if t.get("done"))
        tot_cnt = len(tasks_list)

        grass_bar, grass_details = core.get_todo_galaxy_grass(self.profile)

        if tot_cnt == 0:
            prog_bar = "🌠" + ("🌑" * 9) + " **0%** (목표를 추가해 보세요!)"
        elif done_cnt >= tot_cnt:
            prog_bar = "✨" * 10 + " **100% (오늘의 은하수 잔디 완성!)**"
        else:
            pct = int((done_cnt / tot_cnt) * 100)
            filled = min(9, pct // 10)
            prog_bar = ("🌌" * filled) + "🌠" + ("🌑" * max(0, 9 - filled)) + f" **{pct}%** (`{done_cnt}/{tot_cnt}` 완료)"

        embed = discord.Embed(
            title=f"🌱 {self.user.display_name}님의 은하수 잔디 & 오늘목표 트래커",
            description=f"• **기준 날짜:** `{core.get_today_str()}`\n└ {prog_bar}",
            color=discord.Color.from_rgb(0, 204, 221) if done_cnt < tot_cnt else discord.Color.from_rgb(255, 105, 180),
            timestamp=datetime.datetime.now(core.KST)
        )

        if not tasks_list:
            embed.add_field(
                name="📋 오늘의 목표 목록",
                value="등록된 목표가 없습니다.",
                inline=False
            )
        else:
            lines = []
            for idx, t in enumerate(tasks_list, start=1):
                t_title = str(t.get("title") or t.get("text") or "목표")
                rec_tag = " `🔁`" if t.get("recurring") else ""
                if t.get("done"):
                    lines.append(f"✅ ~~**{idx}. {t_title}**~~{rec_tag} *(완료!)*")
                else:
                    lines.append(f"⬜ **{idx}. {t_title}**{rec_tag}")
            embed.add_field(name=f"📋 오늘의 목표 ({done_cnt}/{tot_cnt})", value="\n".join(lines)[:1024], inline=False)

        embed.add_field(
            name="🌌 최근 7일 은하수 잔디 기록 (🟪: 하드코어 완주 · 🌌: 100% · 🌠: 진행중 · 🌑: 미달성)",
            value=f"{grass_bar}\n\n{grass_details}",
            inline=False
        )
        return embed

    @discord.ui.select(
        placeholder="☑️ 완료/취소할 오늘의 목표를 선택하세요...",
        row=0,
        options=[discord.SelectOption(label="목표 선택", value="NONE")]
    )
    async def toggle_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        if interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인의 목표 보드만 조작할 수 있습니다.", ephemeral=True)
            return

        val = select.values[0]
        if val == "NONE":
            await core.safe_defer(interaction)
            return

        await core.safe_defer(interaction)
        idx = int(val)
        u_key = str(self.user.id)
        u_disp = self.user.display_name

        def _toggle_todo() -> dict:
            with core._DATA_LOCK:
                data = core.load_data()
                profile = core.ensure_user_profile(data, u_key, u_disp)
                todo = core.ensure_user_todo_today(profile)
                if 0 <= idx < len(todo["tasks"]):
                    todo["tasks"][idx]["done"] = not todo["tasks"][idx].get("done", False)
                    core.sync_todo_history_today(todo)
                    core.save_data(data)
                return profile

        self.profile = await asyncio.to_thread(_toggle_todo)
        self.update_select_options()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="➕ 목표추가", style=discord.ButtonStyle.primary, row=1)
    async def add_task_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인의 목표 보드만 조작할 수 있습니다.", ephemeral=True)
            return
        await core.safe_send_modal(interaction, TodoAddModal(self))

    @discord.ui.button(label="🧹 완료비우기", style=discord.ButtonStyle.secondary, row=1)
    async def clear_done_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인의 목표 보드만 조작할 수 있습니다.", ephemeral=True)
            return

        await core.safe_defer(interaction)
        u_key = str(self.user.id)
        u_disp = self.user.display_name

        def _clear_done_todo() -> dict:
            with core._DATA_LOCK:
                data = core.load_data()
                profile = core.ensure_user_profile(data, u_key, u_disp)
                todo = core.ensure_user_todo_today(profile)
                orig_tasks = todo.get("tasks", [])
                remaining_tasks = [t for t in orig_tasks if not (isinstance(t, dict) and t.get("done"))]
                cleared_cnt = sum(1 for t in orig_tasks if isinstance(t, dict) and t.get("done"))
                todo["tasks"] = remaining_tasks
                core.sync_todo_history_today(todo, cleared_done_delta=cleared_cnt)
                core.save_data(data)
                return profile

        self.profile = await asyncio.to_thread(_clear_done_todo)
        self.update_select_options()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="✅ 전체완료", style=discord.ButtonStyle.success, row=1)
    async def complete_all_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인의 목표 보드만 조작할 수 있습니다.", ephemeral=True)
            return

        await core.safe_defer(interaction)
        u_key = str(self.user.id)
        u_disp = self.user.display_name

        def _complete_all_todo() -> tuple[bool, dict]:
            with core._DATA_LOCK:
                data = core.load_data()
                profile = core.ensure_user_profile(data, u_key, u_disp)
                todo = core.ensure_user_todo_today(profile)
                tasks_list = [t for t in todo.get("tasks", []) if isinstance(t, dict)]
                if not tasks_list:
                    return False, profile
                for t in tasks_list:
                    t["done"] = True
                core.sync_todo_history_today(todo)
                core.save_data(data)
                return True, profile

        has_tasks, profile = await asyncio.to_thread(_complete_all_todo)
        if not has_tasks:
            await interaction.followup.send("📭 완료 처리할 목표가 없습니다. 먼저 새 목표를 추가해 보세요!", ephemeral=True)
            return

        self.profile = profile
        self.update_select_options()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🔁 반복 루틴", style=discord.ButtonStyle.secondary, row=1)
    async def recurring_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인의 반복 루틴만 관리할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        rec = core.get_user_recurring_todos(data, interaction.user.id)
        rv = RecurringTodoManageView(interaction.user, rec, parent_todo_view=self, parent_message=interaction.message)
        await core.send_v2(interaction.followup, embed=rv.build_embed(), view=rv, ephemeral=True)

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=1)
    async def refresh_todo_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인의 목표 보드만 조작할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction)
        data = await asyncio.to_thread(core.load_data)
        u_key = str(self.user.id)
        self.profile = core.ensure_user_profile(data, u_key, self.user.display_name)
        core.ensure_user_todo_today(self.profile)
        self.update_select_options()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


class RecurringTodoAddModal(core.SafeModal, title="🔁 반복 할 일 루틴 등록"):
    _modal_intro = '매일 또는 지정 요일에 자동으로 반복 생성될 할 일 루틴을 등록합니다.'
    _modal_field_descriptions = {
        'task_input': '반복할 할 일 내용을 짧고 명확하게 입력하세요.',
        'schedule_radio': '루틴을 반복할 주기 옵션을 선택하세요.',
    }
    def __init__(self, manage_view: "RecurringTodoManageView"):
        super().__init__()
        self.manage_view = manage_view
        self.task_input = discord.ui.TextInput(
            placeholder="예: 영단어 30개 암기, 물 2L 마시기, 스트레칭 10분",
            required=True,
            max_length=80,
        )
        self.schedule_radio = discord.ui.RadioGroup(
            required=True,
            options=[
                discord.RadioGroupOption(label="📅 매일", value="daily", default=True),
                discord.RadioGroupOption(label="💼 평일 (월~금)", value="weekday"),
                discord.RadioGroupOption(label="🌿 주말 (토~일)", value="weekend"),
            ],
        )
        self.add_item(discord.ui.Label(text="반복할 목표 내용", component=self.task_input))
        self.add_item(discord.ui.Label(text="반복 주기", component=self.schedule_radio))

    async def on_submit(self, interaction: discord.Interaction):
        await core.safe_defer(interaction, ephemeral=True)
        sched = self.schedule_radio.value or "daily"
        if sched not in ("daily", "weekday", "weekend"):
            sched = "daily"
        ok, msg, new_rec = await asyncio.to_thread(
            core.add_user_recurring_todo, interaction.user.id, str(self.task_input.value or ""), sched, interaction.user.display_name
        )
        if ok:
            self.manage_view.recurring = new_rec
            self.manage_view._rebuild()
            await core.safe_edit_response(interaction, embed=self.manage_view.build_embed(), view=self.manage_view)
            await self.manage_view._refresh_parent_board()
        await interaction.followup.send(msg, ephemeral=True)


class RecurringTodoManageView(core.SafeView):
    """매일/평일/주말 자동 채우기 반복 할 일 관리 뷰"""

    def __init__(
        self,
        user: discord.abc.User | None = None,
        recurring: list[dict] | None = None,
        parent_todo_view: "TodoTrackerView | None" = None,
        parent_message: discord.Message | None = None,
    ):
        super().__init__(timeout=300)
        self.user = user
        if recurring is None and user is not None:
            self.recurring = core.get_user_recurring_todos(core.get_cached_data(), user.id)
        else:
            self.recurring = list(recurring or [])
        self.parent_todo_view = parent_todo_view
        self.parent_message = parent_message
        self._rebuild()

    async def _refresh_parent_board(self):
        if self.parent_todo_view is None or self.parent_message is None or self.user is None:
            return
        try:
            data = await asyncio.to_thread(core.load_data)
            self.parent_todo_view.profile = core.ensure_user_profile(data, str(self.user.id), self.user.display_name)
            core.ensure_user_todo_today(self.parent_todo_view.profile)
            self.parent_todo_view.update_select_options()
            await core.edit_v2(self.parent_message, embed=self.parent_todo_view.build_embed(), view=self.parent_todo_view)
        except Exception:
            pass

    def _rebuild(self):
        self.clear_items()
        if self.recurring:
            opts = [
                discord.SelectOption(
                    label=f"🗑️ {it['text'][:60]} ({core.RECURRING_TODO_SCHEDULES.get(it.get('schedule', 'daily'), '매일')})"[:95],
                    value=str(it.get("id", "")),
                )
                for it in self.recurring[:25]
            ]
            sel = discord.ui.Select(
                placeholder="🗑️ 삭제할 반복 루틴 선택...",
                options=opts,
                row=0,
                custom_id="norosi:RecurringTodoManageView:del_select",
            )

            async def _on_del(interaction: discord.Interaction):
                await core.safe_defer(interaction, ephemeral=True)
                ok, msg, new_rec = await asyncio.to_thread(core.remove_user_recurring_todo, interaction.user.id, sel.values[0])
                self.recurring = new_rec
                self._rebuild()
                await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
                if ok:
                    await self._refresh_parent_board()
                await interaction.followup.send(msg, ephemeral=True)

            sel.callback = _on_del
            self.add_item(sel)

        btn_add = discord.ui.Button(
            label="➕ 반복 루틴 추가",
            style=discord.ButtonStyle.success,
            row=1,
            custom_id="norosi:RecurringTodoManageView:add_btn",
        )

        async def _on_add(interaction: discord.Interaction):
            await core.safe_send_modal(interaction, RecurringTodoAddModal(self))

        btn_add.callback = _on_add
        self.add_item(btn_add)

    def build_embed(self) -> discord.Embed:
        if self.recurring:
            lines = [
                f"`{i}.` **{it['text']}** — `{core.RECURRING_TODO_SCHEDULES.get(it.get('schedule', 'daily'), '매일')}`"
                for i, it in enumerate(self.recurring, 1)
            ]
            body = "\n".join(lines)
        else:
            body = "*(등록된 반복 루틴이 없습니다.)*"
        return discord.Embed(
            title=f"🔁 {self.user.display_name}님의 오늘 목표 반복 루틴 ({len(self.recurring)}/12)",
            description=(
                "매일 · 평일 · 주말마다 오늘의 목표 목록에 자동으로 채워집니다.\n\n"
                f"{body}"
            )[:4096],
            color=0x10B981,
            timestamp=datetime.datetime.now(core.KST),
        )


class NotifyDndTimeModal(core.SafeModal, title="🌙 방해금지(DND) 시간 직접 입력"):
    _modal_intro = "설정한 시간대에는 개인 알림 DM이 발송되지 않아 편안하게 쉴 수 있습니다."
    _modal_field_descriptions = {
        "dnd_input": "시작시~종료시 형식(24시간제, 예: 23~07 또는 22:30~08:00)으로 입력하세요.",
    }
    dnd_input = discord.ui.TextInput(
        label="방해금지 시간대 (KST 기준 0~23시)",
        placeholder="예: 23~08 (밤 11시~오전 8시) 또는 OFF",
        default="23~08",
        required=True,
        max_length=20,
    )

    def __init__(self, parent_view: "PersonalNotifySettingsView"):
        super().__init__()
        self.parent_view = parent_view
        cur = parent_view.dnd if isinstance(parent_view.dnd, dict) else {}
        if cur.get("enabled"):
            s_h = int(cur.get("start_hour", 23))
            s_m = int(cur.get("start_minute", 0) or 0)
            e_h = int(cur.get("end_hour", 8))
            e_m = int(cur.get("end_minute", 0) or 0)
            self.dnd_input.default = f"{s_h:02d}:{s_m:02d}~{e_h:02d}:{e_m:02d}" if (s_m or e_m) else f"{s_h:02d}~{e_h:02d}"
        else:
            self.dnd_input.default = "OFF"

    async def on_submit(self, interaction: discord.Interaction):
        ok, parsed, msg = core.parse_dnd_window_text(str(self.dnd_input.value or ""))
        if not ok:
            await core.safe_send_response(interaction, f"❌ {msg}", ephemeral=True)
            return
        if parsed is None:
            updated_dnd = await asyncio.to_thread(
                core.set_user_notify_dnd, interaction.user.id, False, 23, 8, interaction.user.display_name
            )
        else:
            updated_dnd = await asyncio.to_thread(
                core.set_user_notify_dnd,
                interaction.user.id,
                True,
                int(parsed["start_hour"]),
                int(parsed["end_hour"]),
                interaction.user.display_name,
                start_minute=int(parsed.get("start_minute", 0) or 0),
                end_minute=int(parsed.get("end_minute", 0) or 0),
            )
        self.parent_view.dnd = updated_dnd
        self.parent_view._rebuild()
        try:
            await core.safe_edit_response(interaction, embed=self.parent_view.build_embed(), view=self.parent_view)
        except Exception:
            await core.safe_send_response(
                interaction,
                f"🌙 방해금지 시간이 **`{core.format_user_notify_dnd(updated_dnd)}`** 으로 저장되었습니다.",
                ephemeral=True,
            )


class PersonalNotifySettingsView(core.SafeView):
    """출석 · 농장 · 주간추첨 · 생일(당일/D-1) · 일정 · 배너 구독 · 방해금지 통합 개인 알림 설정 뷰"""
    _v2_hero_cta = ("dnd_cycle",)
    _v2_overflow_menus = (
        {
            "groups": (
                ("⚙️ 알림 도구", ("dnd_modal", "refresh")),
            ),
            "row": 1,
        },
    )
    _v2_overflow_descriptions = {
        "dnd_modal": "방해금지 시작/종료 시각(KST)을 직접 설정합니다",
        "refresh": "현재 개인 알림 설정을 다시 불러옵니다",
    }

    def __init__(
        self,
        user: discord.abc.User,
        prefs: dict[str, bool] | None = None,
        dnd: dict | None = None,
        banner_subs: list[str] | None = None,
    ):
        super().__init__(timeout=300)
        self.user = user
        cached = core.get_cached_data_ro()
        self.prefs = prefs if prefs is not None else core.get_user_personal_notify_prefs(cached, user.id)
        self.dnd = dnd if dnd is not None else core.get_user_notify_dnd(cached, user.id)
        self.banner_subs = list(banner_subs) if banner_subs is not None else core.get_user_banner_notify_subs(cached, user.id)
        self._rebuild()

    def _restore_from_message(self, interaction: discord.Interaction):
        if getattr(interaction, "user", None) is not None:
            self.user = interaction.user
        cached = core.get_cached_data_ro()
        uid = getattr(self.user, "id", 0) or 0
        self.prefs = core.get_user_personal_notify_prefs(cached, uid)
        self.dnd = core.get_user_notify_dnd(cached, uid)
        self.banner_subs = core.get_user_banner_notify_subs(cached, uid)
        self._rebuild()

    def _rebuild(self):
        self.clear_items()
        # Row 0 (4버튼) + Row 1 (3버튼): 개인 알림 7종 ON/OFF
        for idx, (k, meta) in enumerate(core.PERSONAL_NOTIFY_CATALOG.items()):
            default_val = bool(meta.get("default", True))
            on = bool(self.prefs.get(k, default_val))
            short_lbl = str(meta.get("short") or meta["label"].split(" ", 1)[-1])
            btn = discord.ui.Button(
                label=f"{'🟢' if on else '⚪'} {short_lbl}"[:40],
                style=discord.ButtonStyle.success if on else discord.ButtonStyle.secondary,
                row=0 if idx < 4 else 1,
                custom_id=f"norosi:PersonalNotifySettingsView:toggle_{k}",
            )

            async def _cb(interaction: discord.Interaction, key=k):
                if interaction.user.id != self.user.id:
                    await core.safe_send_response(interaction, "❌ 본인의 알림 설정만 변경할 수 있습니다.", ephemeral=True)
                    return
                await core.safe_defer(interaction, ephemeral=True)
                _, _, updated = await asyncio.to_thread(
                    core.toggle_user_personal_notify_pref, interaction.user.id, key, interaction.user.display_name
                )
                self.prefs = updated
                self._rebuild()
                await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

            btn.callback = _cb
            self.add_item(btn)

        # Row 2: 배너·픽업 시작 DM 다중 구독 선택
        sub_opts = [
            discord.SelectOption(
                label=meta["label"][:100],
                value=b_key,
                description=meta["desc"][:100],
                default=(b_key in self.banner_subs),
            )
            for b_key, meta in core.BANNER_NOTIFY_CATALOG.items()
        ]
        banner_sel = discord.ui.Select(
            placeholder="🎪 구독할 배너·픽업 알림 선택 (복수 선택 가능)...",
            min_values=0,
            max_values=len(sub_opts),
            options=sub_opts,
            row=2,
            custom_id="norosi:PersonalNotifySettingsView:banner_subs",
        )

        async def _on_banner_subs(interaction: discord.Interaction):
            if interaction.user.id != self.user.id:
                await core.safe_send_response(interaction, "❌ 본인의 알림 설정만 변경할 수 있습니다.", ephemeral=True)
                return
            await core.safe_defer(interaction, ephemeral=True)
            vals = list((interaction.data or {}).get("values") or []) if isinstance(interaction.data, dict) else []
            new_subs, updated_prefs = await asyncio.to_thread(
                core.set_user_banner_notify_subs, interaction.user.id, vals, interaction.user.display_name
            )
            self.banner_subs = new_subs
            self.prefs = updated_prefs
            self._rebuild()
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

        banner_sel.callback = _on_banner_subs
        self.add_item(banner_sel)

        # Row 3: 방해금지 프리셋 순환 + 시간 직접입력 + 새로고침
        dnd_on = bool(isinstance(self.dnd, dict) and self.dnd.get("enabled"))
        dnd_compact = core.format_user_notify_dnd(self.dnd, compact=True)
        dnd_lbl = f"🌙 {dnd_compact}시" if dnd_on else "🌙 방해금지 OFF"
        btn_dnd_cycle = discord.ui.Button(
            label=dnd_lbl[:40],
            style=discord.ButtonStyle.primary if dnd_on else discord.ButtonStyle.secondary,
            row=3,
            custom_id="norosi:PersonalNotifySettingsView:dnd_cycle",
        )

        async def _on_dnd_cycle(interaction: discord.Interaction):
            if interaction.user.id != self.user.id:
                await core.safe_send_response(interaction, "❌ 본인의 알림 설정만 변경할 수 있습니다.", ephemeral=True)
                return
            await core.safe_defer(interaction, ephemeral=True)
            cur = self.dnd if isinstance(self.dnd, dict) else {}
            cur_pair = (int(cur.get("start_hour", 23)), int(cur.get("end_hour", 8))) if cur.get("enabled") else None
            presets = core.NOTIFY_DND_PRESETS
            nxt_idx = (presets.index(cur_pair) + 1) % len(presets) if cur_pair in presets else 1
            nxt = presets[nxt_idx]
            if nxt is None:
                updated_dnd = await asyncio.to_thread(
                    core.set_user_notify_dnd, interaction.user.id, False, 23, 8, interaction.user.display_name
                )
            else:
                updated_dnd = await asyncio.to_thread(
                    core.set_user_notify_dnd, interaction.user.id, True, nxt[0], nxt[1], interaction.user.display_name
                )
            self.dnd = updated_dnd
            self._rebuild()
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

        btn_dnd_cycle.callback = _on_dnd_cycle
        self.add_item(btn_dnd_cycle)

        btn_dnd_modal = discord.ui.Button(
            label="⏰ 시간 설정",
            style=discord.ButtonStyle.secondary,
            row=3,
            custom_id="norosi:PersonalNotifySettingsView:dnd_modal",
        )

        async def _on_dnd_modal(interaction: discord.Interaction):
            if interaction.user.id != self.user.id:
                await core.safe_send_response(interaction, "❌ 본인의 알림 설정만 변경할 수 있습니다.", ephemeral=True)
                return
            await core.safe_send_modal(interaction, NotifyDndTimeModal(self))

        btn_dnd_modal.callback = _on_dnd_modal
        self.add_item(btn_dnd_modal)

        btn_refresh = discord.ui.Button(
            label="🔄 새로고침",
            style=discord.ButtonStyle.secondary,
            row=3,
            custom_id="norosi:PersonalNotifySettingsView:refresh",
        )

        async def _on_refresh(interaction: discord.Interaction):
            if interaction.user.id != self.user.id:
                await core.safe_send_response(interaction, "❌ 본인의 알림 설정만 변경할 수 있습니다.", ephemeral=True)
                return
            await core.safe_defer(interaction, ephemeral=True)
            fresh = await asyncio.to_thread(core.load_data)
            self.prefs = core.get_user_personal_notify_prefs(fresh, interaction.user.id)
            self.dnd = core.get_user_notify_dnd(fresh, interaction.user.id)
            self.banner_subs = core.get_user_banner_notify_subs(fresh, interaction.user.id)
            self._rebuild()
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

        btn_refresh.callback = _on_refresh
        self.add_item(btn_refresh)

    def build_embed(self) -> discord.Embed:
        lines = []
        for k, meta in core.PERSONAL_NOTIFY_CATALOG.items():
            default_val = bool(meta.get("default", True))
            on = bool(self.prefs.get(k, default_val))
            lines.append(f"• {meta['label']} — **`{'🟢 ON' if on else '⚪ OFF'}`**\n  └ *{meta['desc']}*")
        dnd_str = core.format_user_notify_dnd(self.dnd, compact=False)
        sub_names = [core.BANNER_NOTIFY_CATALOG[s]["label"] for s in self.banner_subs if s in core.BANNER_NOTIFY_CATALOG]
        sub_line = ", ".join(sub_names) if sub_names else "구독 중인 배너 없음 (아래 드롭다운에서 선택)"
        lines.append(
            f"\n🌙 **방해금지(DND) 시간대:** **`{dnd_str}`**\n"
            f"  └ *방해금지 시간 중 도착한 DM은 대기열에 보관되었다가 종료 직후 일괄 전달됩니다.*"
        )
        lines.append(f"🎪 **배너 구독 목록:** {sub_line}")
        return discord.Embed(
            title=f"🔔 {self.user.display_name}님의 개인 알림 설정 (DM)",
            description="\n".join(lines)[:4096],
            color=0x38BDF8,
            timestamp=datetime.datetime.now(core.KST),
        )


# ==========================================
# 출석 랭킹 (서버별 독립 랭킹 / 전체 서버 통합 랭킹 실시간 전환) UI 클래스
# ==========================================
class AttendanceRankingView(core.SafeView):
    """현재 서버 독립 출석 랭킹 & 전체 서버 통합 출석 랭킹 실시간 전환 및 페이징 뷰"""
    _v2_hero_cta = ("guild_scope_btn",)
    _v2_overflow_mode = "none"
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_collapsible_expand_first = True
    def __init__(self, interaction: discord.Interaction, data: dict, initial_scope: str = "guild", initial_sort: str = "total"):
        super().__init__(timeout=600)
        self.guild = interaction.guild
        self.caller = interaction.user
        self.data = data
        self.scope = initial_scope if self.guild else "global"
        self.sort_by = initial_sort
        self.current_page = 0
        self.items_per_page = 10
        self.entries = []
        self.refresh_entries()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        if not msg:
            return
        embeds = getattr(msg, "embeds", None) or []
        if embeds:
            title = str(getattr(embeds[0], "title", "") or "")
            desc = str(getattr(embeds[0], "description", "") or "")
            if "전체 서버 통합" in title:
                self.scope = "global"
            elif self.guild is not None:
                self.scope = "guild"
            if "연속 출석일순" in desc:
                self.sort_by = "streak"
            else:
                self.sort_by = "total"
        restored_page = 0
        for row_comp in (getattr(msg, "components", None) or []):
            for child in (getattr(row_comp, "children", None) or []):
                lbl = str(getattr(child, "label", "") or "")
                m = re.search(r"📄\s*(\d+)\s*/\s*(\d+)", lbl)
                if m:
                    restored_page = max(0, int(m.group(1)) - 1)
                    break
        self.refresh_entries()
        self.current_page = min(restored_page, self.max_page)
        self.update_buttons()

    def refresh_entries(self):
        today_str = core.get_today_str()
        yesterday_str = core.get_yesterday_str()
        raw_list = []

        def _live_name(uid_s: str, fallback: str) -> str:
            if self.guild and uid_s.isdigit() and hasattr(self.guild, "get_member"):
                mem = self.guild.get_member(int(uid_s))
                if mem is not None and getattr(mem, "display_name", None):
                    return str(mem.display_name)
            return fallback

        if self.scope == "guild" and self.guild:
            g_map = core.safe_get_dict(self.data, "guild_attendance", str(self.guild.id))
            for uid_str, info in g_map.items():
                if not isinstance(info, dict):
                    continue
                total_d = info.get("total_days", 0)
                last_d = info.get("last_date", "")
                # 오늘/어제 출석하지 않은 유저는 활성 연속 출석 0일로 처리 (최고 기록은 보존)
                eff_streak = info.get("streak", 0) if last_d in (today_str, yesterday_str) else 0
                max_s = max(info.get("max_streak", 0), eff_streak)
                if total_d > 0:
                    prof = core.safe_get_dict(self.data, "user_profiles", uid_str)
                    oshi_val = prof.get("oshi")
                    u_name = info.get("user_name") or core.as_dict(prof.get("attendance")).get("user_name") or f"User({uid_str[:4]})"
                    core.register_plain_mention_name(uid_str, _live_name(uid_str, u_name), "user")
                    raw_list.append({
                        "uid": uid_str,
                        "name": u_name,
                        "total": total_d,
                        "streak": eff_streak,
                        "max_streak": max_s,
                        "last_date": last_d,
                        "oshi": oshi_val
                    })
        else:
            for uid_str, p_info in core.safe_get_dict(self.data, "user_profiles").items():
                if not isinstance(p_info, dict):
                    continue
                att = core.as_dict(p_info.get("attendance"))
                total_d = att.get("total_days", 0)
                last_d = att.get("last_date", "")
                eff_streak = att.get("streak", 0) if last_d in (today_str, yesterday_str) else 0
                max_s = max(att.get("max_streak", 0), eff_streak)
                if total_d > 0:
                    u_name = att.get("user_name") or f"User({uid_str[:4]})"
                    core.register_plain_mention_name(uid_str, _live_name(uid_str, u_name), "user")
                    raw_list.append({
                        "uid": uid_str,
                        "name": u_name,
                        "total": total_d,
                        "streak": eff_streak,
                        "max_streak": max_s,
                        "last_date": last_d,
                        "oshi": p_info.get("oshi")
                    })

        if self.sort_by == "streak":
            raw_list.sort(key=lambda x: (-x["streak"], -x["max_streak"], -x["total"]))
        else:
            raw_list.sort(key=lambda x: (-x["total"], -x["streak"], -x["max_streak"]))

        self.entries = raw_list
        self.update_buttons()

    @property
    def max_page(self):
        if not self.entries:
            return 0
        return (len(self.entries) - 1) // self.items_per_page

    def update_buttons(self):
        self.guild_scope_btn.disabled = (self.guild is None)
        self.guild_scope_btn.style = discord.ButtonStyle.primary if self.scope == "guild" else discord.ButtonStyle.secondary
        self.global_scope_btn.style = discord.ButtonStyle.primary if self.scope == "global" else discord.ButtonStyle.secondary
        self.sort_total_btn.style = discord.ButtonStyle.success if self.sort_by == "total" else discord.ButtonStyle.secondary
        self.sort_streak_btn.style = discord.ButtonStyle.success if self.sort_by == "streak" else discord.ButtonStyle.secondary
        self.prev_page_btn.disabled = (self.current_page <= 0)
        self.page_indicator_btn.label = f"📄 {self.current_page + 1} / {self.max_page + 1}"
        self.next_page_btn.disabled = (self.current_page >= self.max_page)
        core.sync_page_number_buttons(
            self,
            current_page=self.current_page,
            total_pages=self.max_page + 1,
            row=2,
            on_select=self._on_page_num_selected,
            zero_indexed=True,
            max_buttons=5,
            active_style=discord.ButtonStyle.primary,
            custom_id_prefix="norosi:AttRank:p",
        )

    async def _on_page_num_selected(self, interaction: discord.Interaction, target_page: int):
        self.current_page = target_page
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    def build_embed(self):
        self.update_buttons()
        scope_title = f"🏠 {self.guild.name} 서버 출석 랭킹" if (self.scope == "guild" and self.guild) else "🌍 전체 서버 통합 출석 랭킹"
        sort_label = "📅 누적 출석일순" if self.sort_by == "total" else "🔥 연속 출석일순"

        embed = discord.Embed(
            title=f"🏆 {scope_title}",
            description=(
                f"• **정렬 기준:** `{sort_label}` (참여 유저: **{len(self.entries):,}명**)\n"
                f"• **출석 방식:** 각 서버별 1일 1회 독립 출석 (매일 자정 `00:00 KST` 초기화)"
            ),
            color=discord.Color.gold() if self.scope == "global" else discord.Color.from_rgb(0, 204, 221),
            timestamp=datetime.datetime.now(core.KST)
        )

        start_idx = self.current_page * self.items_per_page
        page_items = self.entries[start_idx:start_idx + self.items_per_page]

        if not page_items:
            embed.add_field(
                name="📭 아직 출석 기록이 없습니다",
                value="`/출석체크`로 첫 출석의 주인공이 되어보세요!",
                inline=False
            )
        else:
            medals = {1: "🥇", 2: "🥈", 3: "🥉"}
            lines = []
            for rank_idx, item in enumerate(page_items, start=start_idx + 1):
                rank_badge = medals.get(rank_idx, f"**{rank_idx}위.**")
                oshi_tag = f" · 💖 {item['oshi']}" if item.get("oshi") else ""
                user_display = f"<@{item['uid']}> (`{item['name']}`)" if self.scope == "global" else f"<@{item['uid']}>"
                lines.append(
                    f"{rank_badge} {user_display}{oshi_tag}\n"
                    f"   └ 📅 누적: **`{item['total']:,}일`** · 🔥 연속: **`{item['streak']:,}일`** (최고 `{item['max_streak']:,}일`)"
                )
            embed.add_field(
                name=f"📊 순위표 (페이지 {self.current_page + 1} / {self.max_page + 1})",
                value="\n\n".join(lines),
                inline=False
            )

        caller_uid = str(self.caller.id)
        my_rank = next((i + 1 for i, e in enumerate(self.entries) if e["uid"] == caller_uid), None)
        if my_rank:
            my_info = self.entries[my_rank - 1]
            embed.set_footer(
                text=f"나의 순위: {my_rank}위 / {len(self.entries)}명 (누적 {my_info['total']}일 • 연속 {my_info['streak']}일)"
            )
        else:
            embed.set_footer(text="나의 순위: 미등록")

        return embed

    @discord.ui.button(label="🏠 이 서버", style=discord.ButtonStyle.primary, row=0)
    async def guild_scope_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.data = core.get_cached_data()
        self.scope = "guild"
        self.current_page = 0
        self.refresh_entries()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🌍 전체서버", style=discord.ButtonStyle.secondary, row=0)
    async def global_scope_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.data = core.get_cached_data()
        self.scope = "global"
        self.current_page = 0
        self.refresh_entries()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="📅 누적순", style=discord.ButtonStyle.success, row=0)
    async def sort_total_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.data = core.get_cached_data()
        self.sort_by = "total"
        self.current_page = 0
        self.refresh_entries()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🔥 연속순", style=discord.ButtonStyle.secondary, row=0)
    async def sort_streak_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.data = core.get_cached_data()
        self.sort_by = "streak"
        self.current_page = 0
        self.refresh_entries()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="◀ 이전", style=discord.ButtonStyle.secondary, row=1)
    async def prev_page_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.current_page = max(0, self.current_page - 1)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="📄 1 / 1", style=discord.ButtonStyle.secondary, disabled=True, row=1)
    async def page_indicator_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)

    @discord.ui.button(label="다음 ▶", style=discord.ButtonStyle.secondary, row=1)
    async def next_page_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.current_page = min(self.max_page, self.current_page + 1)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


def _has_dday_manage_perm(interaction: discord.Interaction) -> bool:
    if not interaction.guild:
        return False
    if core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID:
        return True
    if isinstance(interaction.user, discord.Member):
        perms = interaction.user.guild_permissions
        return perms.administrator or perms.manage_guild or perms.manage_channels
    return False


# ==========================================
# D-Day 은하수 잔디 막대 그래프 대시보드 (/디데이목록) Modal & View
# ==========================================
class DDayQuickAddModal(core.SafeModal, title="📅 새 D-Day & 전광판 채널 등록"):
    _modal_intro = '새 D-Day 일정을 빠르게 등록하고 필요 시 전광판 채널을 생성합니다.'
    _modal_field_descriptions = {
        'd_name': '표시할 D-Day 일정 이름을 입력하세요.',
        'd_date': '목표 날짜를 YYYY-MM-DD 형식으로 입력하세요.',
        'd_emoji': '일정 앞에 표시할 이모지입니다. (선택)',
        'd_options': '반복·음력·D+1 등 추가 옵션을 입력하세요. (선택)',
        'd_make_channel': '체크하면 실시간 전광판 음성 채널을 생성합니다.',
    }
    def __init__(self, parent_view):
        super().__init__()
        self.board_view = parent_view
        self.d_name = discord.ui.TextInput(
            placeholder="예: 기말고사, 프로세카 애니버서리, 프로젝트 마감",
            required=True,
            max_length=50,
        )
        self.d_date = discord.ui.TextInput(
            placeholder="예: 2026-12-25",
            required=True,
            max_length=10,
        )
        self.d_emoji = discord.ui.TextInput(
            placeholder="예: 🌠, 🔥, 🎶, 🎯",
            required=False,
            default="🌠",
            max_length=5,
        )
        self.d_options = discord.ui.CheckboxGroup(
            required=False,
            options=[
                discord.CheckboxGroupOption(label="지나간 날짜 +1일 (D+1 기준)", value="plus_one"),
                discord.CheckboxGroupOption(label="매년 자동 반복", value="repeat"),
            ],
        )
        self.d_make_channel = discord.ui.Checkbox(default=True)
        self.add_item(discord.ui.Label(text="D-Day 일정 이름", component=self.d_name))
        self.add_item(discord.ui.Label(text="목표 날짜 (YYYY-MM-DD)", component=self.d_date))
        self.add_item(discord.ui.Label(text="대표 이모지 (선택)", component=self.d_emoji))
        self.add_item(discord.ui.Label(text="일정 계산 옵션 (선택)", component=self.d_options))
        self.add_item(discord.ui.Label(
            text="전광판 음성채널 자동 생성",
            description="체크 시 실시간 카운트다운 음성채널을 함께 만듭니다",
            component=self.d_make_channel,
        ))

    async def on_submit(self, interaction: discord.Interaction):
        name_val = self.d_name.value.strip()
        target_val = self.d_date.value.strip()
        emoji_val = (self.d_emoji.value.strip() or "🌠")
        opts = set(self.d_options.values or [])
        plus_one_val = "plus_one" in opts
        repeat_val = "repeat" in opts
        want_channel = bool(self.d_make_channel.value)

        try:
            datetime.datetime.strptime(target_val, "%Y-%m-%d")
        except ValueError:
            await core.safe_send_response(interaction, "❌ 날짜 형식은 `YYYY-MM-DD` (예: `2026-12-25`)로 입력해 주세요.", ephemeral=True)
            return

        is_owner = bool(core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID)
        has_ch_perm = bool(
            is_owner
            or (
                interaction.guild
                and isinstance(interaction.user, discord.Member)
                and (interaction.user.guild_permissions.administrator or interaction.user.guild_permissions.manage_channels)
            )
        )
        make_channel = want_channel and has_ch_perm and (interaction.guild is not None)

        bot_ref = getattr(self.board_view, "bot_instance", None) or interaction.client
        dday_cog = next((c for c in bot_ref.cogs.values() if hasattr(c, "_create_or_update_dday")), None) if bot_ref else None
        if dday_cog:
            if make_channel:
                pick_view = DDayCategoryPickView(
                    bot_instance=bot_ref,
                    user=interaction.user,
                    guild=interaction.guild,
                    pending_dday={
                        "name": name_val,
                        "date": target_val,
                        "emoji": emoji_val,
                        "repeat": repeat_val,
                        "plus_one": plus_one_val,
                    },
                    parent_view=self.board_view,
                    mode="create",
                )
                await core.safe_send_response(
                    interaction,
                    embed=pick_view.build_embed(),
                    view=pick_view,
                    ephemeral=True,
                )
                return

            await dday_cog._create_or_update_dday(
                interaction,
                이름=name_val,
                날짜=target_val,
                카테고리=None,
                이모지=emoji_val,
                시작일=None,
                매년반복=repeat_val,
                채널생성=False,
                플러스1=plus_one_val,
            )
            if want_channel and not has_ch_perm:
                await interaction.followup.send(
                    "ℹ️ 전광판 음성채널 자동 생성은 **채널 관리/관리자 권한**이 필요하여 일정만 등록되었습니다.",
                    ephemeral=True,
                )
            fresh_data = await asyncio.to_thread(core.load_data)
            self.board_view.data = fresh_data
            if hasattr(self.board_view, "refresh_components"):
                self.board_view.refresh_components()
            msg = getattr(self.board_view, "message", None)
            if msg:
                try:
                    await core.edit_v2(msg, embed=self.board_view.build_embed(), view=self.board_view)
                except Exception:
                    pass
            return

        start_val = min(core.get_today_str(), target_val)
        await core.safe_defer(interaction)

        def _upsert_dday(data: dict) -> dict:
            ddays_map = core.ensure_dict_path(data, "ddays")
            storage_key = core.resolve_dday_storage_key(ddays_map, name_val, interaction.guild_id)
            existing = core.as_dict(ddays_map.get(storage_key))
            ddays_map[storage_key] = {
                "display_name": name_val,
                "date": target_val,
                "repeat": repeat_val or existing.get("repeat", False),
                "plus_one": plus_one_val,
                "start_date": existing.get("start_date") or start_val,
                "emoji": emoji_val,
                "channel_id": existing.get("channel_id"),
                "category_id": existing.get("category_id"),
                "guild_id": interaction.guild_id or existing.get("guild_id"),
            }
            return data

        data = await core.async_mutate_data(_upsert_dday)
        self.board_view.data = data
        if hasattr(self.board_view, "refresh_components"):
            self.board_view.refresh_components()
        await core.safe_edit_response(interaction, embed=self.board_view.build_embed(), view=self.board_view)


class DDayCategoryPickView(core.SafeView):
    """D-Day 전광판 음성채널을 생성하거나 이동할 카테고리를 직접 선택하는 뷰"""
    _v2_hero_cta = ("use_default", "create_top")

    def __init__(
        self,
        bot_instance=None,
        user: discord.abc.User | None = None,
        guild: discord.Guild | None = None,
        pending_dday: dict | None = None,
        parent_view=None,
        mode: str = "create",
    ):
        super().__init__(timeout=600)
        self.bot_instance = bot_instance
        self.user = user
        self.guild = guild
        self.pending_dday = dict(pending_dday) if isinstance(pending_dday, dict) else {}
        self.parent_view = parent_view
        self.mode = mode if mode in ("create", "attach") else "create"
        self.default_category = self._resolve_default_category()
        self._build_components()

    def _resolve_default_category(self) -> discord.CategoryChannel | None:
        if not self.guild:
            return None
        try:
            data = core.get_cached_data_ro()
            default_cat_id = core.get_guild_setting(data, self.guild.id, "default_category_id")
            if default_cat_id:
                ch = self.guild.get_channel(int(default_cat_id))
                if isinstance(ch, discord.CategoryChannel):
                    return ch
        except Exception:
            pass
        return None

    def _build_components(self):
        self.clear_items()

        cat_sel = discord.ui.ChannelSelect(
            placeholder="📁 전광판 음성채널을 생성할 카테고리 선택...",
            channel_types=[discord.ChannelType.category],
            min_values=1,
            max_values=1,
            row=0,
            custom_id="norosi:DDayCategoryPick:cat_select",
        )
        cat_sel.callback = self._on_category_picked
        self.add_item(cat_sel)

        if self.default_category is not None:
            def_btn = discord.ui.Button(
                label=f"기본 카테고리 ({self.default_category.name[:16]})",
                emoji="⭐",
                style=discord.ButtonStyle.success,
                row=1,
                custom_id="norosi:DDayCategoryPick:use_default",
            )
            def_btn.callback = self._on_use_default_clicked
            self.add_item(def_btn)

        top_btn = discord.ui.Button(
            label="카테고리 없이 최상단",
            emoji="📂",
            style=discord.ButtonStyle.primary if self.default_category is None else discord.ButtonStyle.secondary,
            row=1,
            custom_id="norosi:DDayCategoryPick:no_category",
        )
        top_btn.callback = self._on_top_level_clicked
        self.add_item(top_btn)

        if self.mode == "create":
            no_ch_btn = discord.ui.Button(
                label="채널 없이 일정만",
                emoji="📝",
                style=discord.ButtonStyle.secondary,
                row=1,
                custom_id="norosi:DDayCategoryPick:no_channel",
            )
            no_ch_btn.callback = self._on_no_channel_clicked
            self.add_item(no_ch_btn)

        cancel_btn = discord.ui.Button(
            label="취소",
            emoji="❌",
            style=discord.ButtonStyle.danger,
            row=1,
            custom_id="norosi:DDayCategoryPick:cancel",
        )
        cancel_btn.callback = self._on_cancel_clicked
        self.add_item(cancel_btn)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(
                interaction,
                "❌ 본인만 이 D-Day 카테고리 선택 창을 조작할 수 있습니다.",
                ephemeral=True,
            )
            return False
        return True

    def build_embed(self) -> discord.Embed:
        info = self.pending_dday or {}
        name_val = str(info.get("name") or "D-Day 일정")
        date_val = str(info.get("date") or core.get_today_str())
        emoji_val = str(info.get("emoji") or "🌠")
        plus_one_val = bool(info.get("plus_one", False))
        try:
            _, dday_text = core.get_dday_info(date_val, plus_one=plus_one_val)
            ch_preview = core.format_dday_channel_name(name_val, date_val, emoji_val, plus_one=plus_one_val)
        except Exception:
            dday_text = "-"
            ch_preview = f"{emoji_val}ㅣ{name_val}"

        default_txt = f"📁 `{self.default_category.name}`" if self.default_category else "미지정"
        title_txt = (
            "📁 디데이 전광판 채널 생성 — 카테고리 선택"
            if self.mode == "create"
            else "📁 전광판 채널 생성 · 이동 — 카테고리 선택"
        )
        embed = discord.Embed(
            title=title_txt,
            description=(
                f"• **일정:** {emoji_val} **{name_val}** (`{date_val}` · `{dday_text}`)\n"
                f"• **전광판 채널명:** 🔊 `{ch_preview}`\n"
                f"• **서버 기본 카테고리:** {default_txt}"
            ),
            color=discord.Color.from_rgb(0, 204, 221),
            timestamp=datetime.datetime.now(core.KST),
        )
        return embed

    async def _refresh_parent_view(self):
        if self.parent_view is None:
            return
        try:
            fresh_data = await asyncio.to_thread(core.load_data)
            self.parent_view.data = fresh_data
            if hasattr(self.parent_view, "refresh_components"):
                self.parent_view.refresh_components()
            msg = getattr(self.parent_view, "message", None)
            if msg is not None:
                emb_builder = getattr(self.parent_view, "build_current_embed", None) or getattr(self.parent_view, "build_embed", None)
                if callable(emb_builder):
                    await core.edit_v2(msg, embed=emb_builder(), view=self.parent_view)
        except Exception:
            pass

    async def _finalize(
        self,
        interaction: discord.Interaction,
        chosen_category: discord.CategoryChannel | None,
        *,
        make_channel: bool = True,
        use_default_category: bool = False,
    ):
        if not self.pending_dday or not self.pending_dday.get("name"):
            await core.safe_edit_response(
                interaction,
                content="⏳ 만료된 카테고리 선택 창입니다. 다시 `[➕ 일정 등록]` 버튼을 눌러 진행해 주세요.",
                embed=None,
                view=None,
            )
            return

        await core.safe_defer(interaction)
        bot_ref = self.bot_instance or interaction.client

        if self.mode == "attach":
            if not interaction.guild:
                await core.safe_edit_response(interaction, content="❌ 서버 채널에서만 사용할 수 있습니다.", embed=None, view=None)
                return
            s_key = str(self.pending_dday.get("storage_key") or self.pending_dday.get("name"))
            data = await asyncio.to_thread(core.load_data)
            ddays_map = core.ensure_dict_path(data, "ddays")
            info = ddays_map.get(s_key)
            if not isinstance(info, dict):
                await core.safe_edit_response(interaction, content="❌ 해당 D-Day 일정을 찾을 수 없습니다.", embed=None, view=None)
                return

            disp_name = core.get_dday_display_name(s_key, info)
            date_str = str(info.get("date") or core.get_today_str())
            emoji = str(info.get("emoji") or "🌠")
            plus_one = bool(info.get("plus_one", False))
            new_ch_name = core.format_dday_channel_name(disp_name, date_str, emoji, plus_one=plus_one)

            target_cat = chosen_category
            if target_cat is None and use_default_category:
                target_cat = self.default_category

            existing_ch_id = info.get("channel_id")
            ch_obj = interaction.guild.get_channel(int(existing_ch_id)) if existing_ch_id else None
            try:
                if ch_obj:
                    await ch_obj.edit(name=new_ch_name, category=target_cat)
                    cat_note = f" (📁 `{target_cat.name}`)" if target_cat else " (최상단)"
                    action_desc = f"✅ **`{disp_name}`** 전광판 채널을 🔊 **`{ch_obj.name}`**{cat_note} 위치로 갱신/이동했습니다!"
                else:
                    overwrites = {
                        interaction.guild.default_role: discord.PermissionOverwrite(view_channel=True, connect=False),
                        interaction.guild.me: discord.PermissionOverwrite(view_channel=True, connect=True, manage_channels=True),
                    }
                    ch_obj = await interaction.guild.create_voice_channel(
                        name=new_ch_name,
                        category=target_cat,
                        overwrites=overwrites,
                        reason=f"디데이 '{disp_name}' 전광판 채널 생성",
                    )
                    cat_note = f" (📁 `{target_cat.name}`)" if target_cat else " (최상단)"
                    action_desc = f"✅ **`{disp_name}`** 전광판 채널 🔊 **`{ch_obj.name}`**{cat_note} 생성이 완료되었습니다!"
            except discord.Forbidden:
                await core.safe_edit_response(
                    interaction,
                    content="🚨 권한 부족: 봇에게 서버의 **'채널 관리'** 권한을 부여해 주세요.",
                    embed=None,
                    view=None,
                )
                return
            except Exception as e:
                await core.safe_edit_response(
                    interaction,
                    content=f"⚠️ 전광판 채널 처리 실패: `{e}`",
                    embed=None,
                    view=None,
                )
                return

            def _commit_attach():
                with core._DATA_LOCK:
                    d = core.load_data()
                    dm = core.ensure_dict_path(d, "ddays")
                    if s_key in dm and isinstance(dm[s_key], dict):
                        dm[s_key]["channel_id"] = ch_obj.id
                        dm[s_key]["guild_id"] = interaction.guild_id
                        dm[s_key]["category_id"] = target_cat.id if target_cat else None
                    core.save_data(d)

            await asyncio.to_thread(_commit_attach)
            await self._refresh_parent_view()
            done_embed = discord.Embed(
                title="✅ D-Day 전광판 채널 설정 완료",
                description=action_desc,
                color=discord.Color.green(),
                timestamp=datetime.datetime.now(core.KST),
            )
            await core.safe_edit_response(interaction, content=None, embed=done_embed, view=None)
            return

        # mode == "create"
        dday_cog = next((c for c in bot_ref.cogs.values() if hasattr(c, "_create_or_update_dday")), None) if bot_ref else None
        if not dday_cog:
            await core.safe_edit_response(interaction, content="❌ D-Day 모듈을 찾을 수 없습니다.", embed=None, view=None)
            return

        result_embed = await dday_cog._create_or_update_dday(
            interaction,
            이름=str(self.pending_dday["name"]),
            날짜=str(self.pending_dday["date"]),
            카테고리=chosen_category,
            이모지=str(self.pending_dday.get("emoji") or "🌠"),
            시작일=None,
            매년반복=bool(self.pending_dday.get("repeat", False)),
            채널생성=make_channel,
            플러스1=bool(self.pending_dday.get("plus_one", False)),
            use_default_category=use_default_category,
            return_embed_only=True,
        )
        await self._refresh_parent_view()
        if result_embed is not None:
            await core.safe_edit_response(interaction, content=None, embed=result_embed, view=None)
        else:
            await core.safe_edit_response(interaction, content="✅ 디데이 일정 설정이 완료되었습니다.", embed=None, view=None)

    async def _on_category_picked(self, interaction: discord.Interaction):
        raw_vals = (interaction.data or {}).get("values") or []
        cat_id = int(raw_vals[0]) if (raw_vals and str(raw_vals[0]).isdigit()) else None
        chosen_cat = None
        if cat_id and interaction.guild:
            chosen_cat = interaction.guild.get_channel(cat_id)
            if chosen_cat is None:
                try:
                    chosen_cat = await interaction.guild.fetch_channel(cat_id)
                except Exception:
                    chosen_cat = None
        if not isinstance(chosen_cat, discord.CategoryChannel):
            await core.safe_send_response(interaction, "❌ 선택한 카테고리를 찾을 수 없습니다.", ephemeral=True)
            return
        await self._finalize(interaction, chosen_cat, make_channel=True, use_default_category=False)

    async def _on_use_default_clicked(self, interaction: discord.Interaction):
        await self._finalize(interaction, self.default_category, make_channel=True, use_default_category=True)

    async def _on_top_level_clicked(self, interaction: discord.Interaction):
        await self._finalize(interaction, None, make_channel=True, use_default_category=False)

    async def _on_no_channel_clicked(self, interaction: discord.Interaction):
        await self._finalize(interaction, None, make_channel=False, use_default_category=False)

    async def _on_cancel_clicked(self, interaction: discord.Interaction):
        cancel_embed = discord.Embed(
            title="❌ D-Day 채널 생성 취소됨",
            description="디데이 등록/채널 생성이 취소되었습니다.",
            color=discord.Color.dark_grey(),
        )
        await core.safe_edit_response(interaction, content=None, embed=cancel_embed, view=None)


class DDayChannelSetupView(core.SafeView):
    _v2_overflow_menus = (
        {
            'row': 3,
            'groups': (
                ('⚙️ D-Day 관리', ('edit_dday', 'delete_dday', 'sync_names', 'open_board')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'edit_dday': '등록된 디데이 이름·날짜·옵션을 수정합니다.',
        'delete_dday': '선택한 디데이를 삭제합니다.',
        'sync_names': '연결된 디데이 음성 채널 이름을 갱신합니다.',
        'open_board': '디데이 전광판 보드를 엽니다.',
    }
    _v2_hero_cta = ("add_dday",)
    """
    서버 D-Day 전광판 음성채널 생성·이동, 기본 카테고리, 오전 9시 알림 채널을
    드롭다운으로 한 번에 설정하는 올인원 관리자 제어판
    """

    def __init__(self, bot_instance, user: discord.abc.User, guild: discord.Guild | None, data: dict | None = None):
        super().__init__(timeout=600)
        self.bot_instance = bot_instance
        self.user = user
        self.guild = guild
        self.data = data if isinstance(data, dict) else core.get_cached_data_ro()
        self.message = None
        self.refresh_components()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        is_owner = bool(core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID)
        has_perm = bool(
            is_owner
            or (
                interaction.guild
                and isinstance(interaction.user, discord.Member)
                and (interaction.user.guild_permissions.administrator or interaction.user.guild_permissions.manage_channels)
            )
        )
        if not has_perm:
            await core.safe_send_response(
                interaction,
                "❌ D-Day 채널·알림 설정은 **서버 관리자** 또는 **채널 관리** 권한이 필요합니다.",
                ephemeral=True,
            )
            return False
        return True

    def build_embed(self) -> discord.Embed:
        gid = self.guild.id if self.guild else 0
        alert_ch_id = core.get_guild_setting(self.data, gid, "dday_alert_channel_id")
        default_cat_id = core.get_guild_setting(self.data, gid, "default_category_id")

        alert_txt = "미지정"
        if alert_ch_id and self.guild:
            ch = self.guild.get_channel(int(alert_ch_id))
            alert_txt = ch.mention if ch else f"⚠️ 삭제된 채널 (`{alert_ch_id}`)"

        cat_txt = "미지정 *(서버 최상단에 생성)*"
        if default_cat_id and self.guild:
            cat = self.guild.get_channel(int(default_cat_id))
            cat_txt = f"📁 **{cat.name}**" if cat else f"⚠️ 삭제된 카테고리 (`{default_cat_id}`)"

        ddays = _filter_guild_ddays(self.data.get("ddays"), self.guild)
        lines = []
        for s_key, info in sorted(ddays.items(), key=lambda x: str(x[1].get("date", "9999-12-31")))[:15]:
            disp = core.get_dday_display_name(s_key, info)
            emoji = info.get("emoji", "🌠")
            date_s = info.get("date", "-")
            ch_id = info.get("channel_id")
            ch_obj = self.guild.get_channel(int(ch_id)) if (ch_id and self.guild) else None
            if ch_obj:
                cat_note = f" *(📁 {ch_obj.category.name})*" if ch_obj.category else ""
                ch_status = f"🔊 `{ch_obj.name}`{cat_note}"
            else:
                ch_status = "⚠️ 전광판 채널 미생성"
            lines.append(f"• {emoji} **{disp}** (`{date_s}`)\n　└ {ch_status}")

        dday_body = "\n".join(lines) if lines else "📭 등록된 D-Day가 없습니다."
        embed = discord.Embed(
            title="📺 D-Day 전광판 채널 · 카테고리 · 알림 설정",
            description=(
                f"• **📁 전광판 기본 카테고리:** {cat_txt}\n"
                f"• **🔔 오전 9시 알림 채널:** {alert_txt}\n"
                f"• **📅 이 서버 D-Day:** `{len(ddays)}개`"
            ),
            color=discord.Color.from_rgb(0, 204, 221),
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.add_field(name="📋 D-Day별 전광판 음성채널 현황", value=dday_body[:1024], inline=False)
        return embed

    def refresh_components(self):
        self.clear_items()

        # Row 0: 전광판 기본 카테고리 선택
        cat_sel = discord.ui.ChannelSelect(
            placeholder="📁 D-Day 전광판 기본 카테고리 선택...",
            channel_types=[discord.ChannelType.category],
            min_values=1,
            max_values=1,
            row=0,
            custom_id="norosi:DDayChannelSetup:cat_select",
        )
        cat_sel.callback = self._on_category_selected
        self.add_item(cat_sel)

        # Row 1: 오전 9시 D-Day 알림 텍스트 채널 선택
        alert_sel = discord.ui.ChannelSelect(
            placeholder="🔔 오전 9시 D-Day 브리핑 알림 채널 선택...",
            channel_types=[discord.ChannelType.text],
            min_values=1,
            max_values=1,
            row=1,
            custom_id="norosi:DDayChannelSetup:alert_select",
        )
        alert_sel.callback = self._on_alert_channel_selected
        self.add_item(alert_sel)

        # Row 2: 기존 D-Day에 전광판 음성채널 생성 또는 기본 카테고리로 이동
        ddays = _filter_guild_ddays(self.data.get("ddays"), self.guild)
        if ddays:
            opts = []
            for s_key, info in sorted(ddays.items(), key=lambda x: str(x[1].get("date", "9999-12-31")))[:25]:
                disp = core.get_dday_display_name(s_key, info)
                ch_id = info.get("channel_id")
                has_ch = bool(ch_id and self.guild and self.guild.get_channel(int(ch_id)))
                status_tag = "🔊 채널 이동/갱신" if has_ch else "➕ 전광판 채널 새로 생성"
                opts.append(
                    discord.SelectOption(
                        label=f"{disp[:70]} ({info.get('date', '')})"[:100],
                        value=s_key[:100],
                        description=status_tag[:100],
                    )
                )
            dday_sel = discord.ui.Select(
                placeholder="📺 기존 D-Day에 전광판 음성채널 생성 / 카테고리 이동...",
                min_values=1,
                max_values=1,
                options=opts,
                row=2,
                custom_id="norosi:DDayChannelSetup:dday_channel_attach",
            )
            dday_sel.callback = self._on_attach_dday_channel
            self.add_item(dday_sel)

        # Row 3: D-Day 등록 / 수정 / 삭제
        btn_add = discord.ui.Button(
            label="➕ 새 D-Day",
            style=discord.ButtonStyle.success,
            row=3,
            custom_id="norosi:DDayChannelSetup:add_dday",
        )
        btn_add.callback = self._on_add_clicked
        self.add_item(btn_add)

        btn_edit = discord.ui.Button(
            label="✏️ D-Day 수정",
            style=discord.ButtonStyle.primary,
            row=3,
            custom_id="norosi:DDayChannelSetup:edit_dday",
        )
        btn_edit.callback = self._on_edit_clicked
        self.add_item(btn_edit)

        btn_del = discord.ui.Button(
            label="🗑️ D-Day 삭제",
            style=discord.ButtonStyle.danger,
            row=3,
            custom_id="norosi:DDayChannelSetup:delete_dday",
        )
        btn_del.callback = self._on_delete_clicked
        self.add_item(btn_del)

        # Row 4: 채널명 갱신 / D-Day 보드 열기
        btn_sync = discord.ui.Button(
            label="🔄 채널명 갱신",
            style=discord.ButtonStyle.secondary,
            row=4,
            custom_id="norosi:DDayChannelSetup:sync_names",
        )
        btn_sync.callback = self._on_sync_clicked
        self.add_item(btn_sync)

        btn_board = discord.ui.Button(
            label="📋 D-Day 보드",
            style=discord.ButtonStyle.primary,
            row=4,
            custom_id="norosi:DDayChannelSetup:open_board",
        )
        btn_board.callback = self._on_open_board_clicked
        self.add_item(btn_board)

    async def _on_category_selected(self, interaction: discord.Interaction):
        vals = (interaction.data or {}).get("values") or []
        if not vals or not interaction.guild:
            await core.safe_defer(interaction, ephemeral=True)
            return
        cat_id = int(vals[0])
        cat = interaction.guild.get_channel(cat_id)
        if not isinstance(cat, discord.CategoryChannel):
            await core.safe_send_response(interaction, "❌ 선택한 카테고리를 찾을 수 없습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction)

        def _save():
            with core._DATA_LOCK:
                d = core.load_data()
                core.set_guild_setting(d, interaction.guild_id, "default_category_id", cat.id)
                core.save_data(d)
                return d

        self.data = await asyncio.to_thread(_save)
        self.refresh_components()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        await interaction.followup.send(
            f"✅ D-Day 전광판 기본 카테고리 지정 완료: 📁 **`{cat.name}`**",
            ephemeral=True,
        )

    async def _on_alert_channel_selected(self, interaction: discord.Interaction):
        vals = (interaction.data or {}).get("values") or []
        if not vals or not interaction.guild:
            await core.safe_defer(interaction, ephemeral=True)
            return
        ch_id = int(vals[0])
        ch = interaction.guild.get_channel(ch_id)
        if not isinstance(ch, discord.TextChannel):
            await core.safe_send_response(interaction, "❌ 선택한 텍스트 채널을 찾을 수 없습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction)

        def _save():
            with core._DATA_LOCK:
                d = core.load_data()
                core.set_guild_setting(d, interaction.guild_id, "dday_alert_channel_id", ch.id)
                core.save_data(d)
                return d

        self.data = await asyncio.to_thread(_save)
        self.refresh_components()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        await interaction.followup.send(
            f"✅ 매일 오전 9시 D-Day 브리핑 채널 지정 완료: {ch.mention}",
            ephemeral=True,
        )

    async def _on_attach_dday_channel(self, interaction: discord.Interaction):
        vals = (interaction.data or {}).get("values") or []
        if not vals or not interaction.guild:
            await core.safe_defer(interaction, ephemeral=True)
            return
        s_key = vals[0]
        await core.safe_defer(interaction, ephemeral=True)

        data = await asyncio.to_thread(core.load_data)
        ddays_map = core.ensure_dict_path(data, "ddays")
        info = ddays_map.get(s_key)
        if not isinstance(info, dict):
            await interaction.followup.send("❌ 해당 D-Day 일정을 찾을 수 없습니다.", ephemeral=True)
            return

        disp_name = core.get_dday_display_name(s_key, info)
        date_str = str(info.get("date") or core.get_today_str())
        emoji = str(info.get("emoji") or "🌠")
        plus_one = bool(info.get("plus_one", False))

        pick_view = DDayCategoryPickView(
            bot_instance=self.bot_instance or interaction.client,
            user=interaction.user,
            guild=interaction.guild,
            pending_dday={
                "storage_key": s_key,
                "name": disp_name,
                "date": date_str,
                "emoji": emoji,
                "plus_one": plus_one,
                "channel_id": info.get("channel_id"),
            },
            parent_view=self,
            mode="attach",
        )
        await core.send_v2(interaction.followup, embed=pick_view.build_embed(),
            view=pick_view,
            ephemeral=True,)

    async def _on_add_clicked(self, interaction: discord.Interaction):
        await core.safe_send_modal(interaction, DDayQuickAddModal(self))

    async def _on_sync_clicked(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        bot_ref = self.bot_instance or interaction.client
        dday_cog = next((c for c in bot_ref.cogs.values() if hasattr(c, "update_all_dday_channels")), None) if bot_ref else None
        if dday_cog:
            await dday_cog.update_all_dday_channels()
        self.data = await asyncio.to_thread(core.load_data)
        self.refresh_components()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        await interaction.followup.send("🔄 모든 D-Day 전광판 채널 이름을 최신 D-Day로 갱신했습니다!", ephemeral=True)

    async def _on_edit_clicked(self, interaction: discord.Interaction):
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        ddays = _filter_guild_ddays(data.get("ddays"), interaction.guild)
        if not ddays:
            await interaction.followup.send("📭 이 서버에 수정할 D-Day 일정이 없습니다.", ephemeral=True)
            return
        edit_view = DDayEditSelectView(
            ddays,
            self.bot_instance or interaction.client,
            guild=interaction.guild,
            parent_board_view=self,
        )
        await interaction.followup.send(
            "✏️ 이 서버에서 수정할 D-Day 일정을 아래 메뉴에서 선택하세요 (연결된 전광판 채널 이름도 자동 반영됩니다):",
            view=edit_view,
            ephemeral=True,
            wait=True,
        )

    async def _on_delete_clicked(self, interaction: discord.Interaction):
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        ddays = _filter_guild_ddays(data.get("ddays"), interaction.guild)
        if not ddays:
            await interaction.followup.send("📭 이 서버에 등록된 D-Day 일정이 없습니다.", ephemeral=True)
            return
        del_view = DDayDeleteView(
            ddays,
            self.bot_instance or interaction.client,
            guild=interaction.guild,
            parent_board_view=self,
        )
        await interaction.followup.send(
            "🗑️ 이 서버에서 삭제할 D-Day 일정을 선택하세요 (연결된 전광판 채널도 함께 삭제됩니다):",
            view=del_view,
            ephemeral=True,
            wait=True,
        )

    async def _on_open_board_clicked(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        data = await asyncio.to_thread(core.load_data)
        view = DDayListBoardView(self.bot_instance or interaction.client, interaction.user, data, guild=interaction.guild)
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        view.message = msg


class DDayListBoardView(core.SafeView):
    _v2_overflow_menus = (
        {
            'row': 0,
            'groups': (
                ('🛠️ 일정 관리', ('edit_dday_btn', 'delete_dday_btn', 'channel_setup_btn')),
                ('🔗 보기·이동', ('past_dday_btn', 'refresh_dday_btn', 'open_menu_btn')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'edit_dday_btn': '전광판에서 디데이를 바로 수정합니다.',
        'delete_dday_btn': '등록된 디데이 일정을 삭제합니다.',
        'channel_setup_btn': '디데이 채널 연동 및 알림을 설정합니다.',
        'past_dday_btn': '지난 디데이 일정을 확인합니다.',
        'refresh_dday_btn': '디데이 전광판을 새로고침합니다.',
        'open_menu_btn': '통합 /설정 메뉴를 엽니다.',
    }
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    """
    등록된 모든 D-Day 일정의 진행 상황을 남은 기간(diff)에 따라 색상이 동적으로 변하는
    '은하수 잔디 막대 그래프'로 시각화하는 인터랙티브 대시보드 뷰 (/디데이목록)
    """
    _v2_hero_cta = ("quick_add_dday_btn",)
    def __init__(self, bot_instance, user: discord.User, data: dict, guild: discord.Guild | None = None, initial_filter: str = "all"):
        super().__init__(timeout=600)
        self.bot_instance = bot_instance
        self.user = user
        self.data = data
        self.guild = guild
        self.message = None
        self.sort_mode = "diff"      # "diff" (남은 기간 임박순) | "percent" (진행률 높은순)
        self.filter_mode = initial_filter if initial_filter in ("all", "urgent", "past") else "all"
        self._sync_sort_styles()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        embeds = getattr(msg, "embeds", None) or []
        if embeds:
            title = str(getattr(embeds[0], "title", "") or "")
            footer = getattr(embeds[0], "footer", None)
            ft = str(getattr(footer, "text", "") or "")
            if "추억 보관소" in title:
                self.filter_mode = "past"
            elif "7일 이내 임박만" in ft:
                self.filter_mode = "urgent"
            else:
                self.filter_mode = "all"
            if "진행률 높은순" in ft:
                self.sort_mode = "percent"
            elif "남은 기간 임박순" in ft:
                self.sort_mode = "diff"
        self._sync_sort_styles()

    def build_embed(self):
        ddays = core.filter_guild_ddays(self.data.get("ddays"), self.guild, bot=self.bot_instance)
        summary = core.build_dday_grass_board_summary(ddays)
        all_items = summary["items"]
        counts = summary["counts"]

        upcoming = [it for it in all_items if it["diff"] >= 0]
        all_past = sorted([it for it in all_items if it["diff"] < 0], key=lambda x: x["diff"], reverse=True)
        recent_past = [it for it in all_past if -7 <= it["diff"] < 0]
        archived_past = [it for it in all_past if it["diff"] < -7]
        archived_count = len(archived_past)

        if self.filter_mode == "past":
            embed = discord.Embed(
                title="📦 추억 보관소 (지나간 D-Day 전체 목록)",
                description=f"목표일이 지나간 서버 D-Day 일정은 총 **`{len(all_past)}개`** 입니다.",
                color=discord.Color.dark_grey(),
                timestamp=datetime.datetime.now(core.KST)
            )
            past_lines = [
                f"• {it['emoji']} **{it['name']}** (`{it['date']}`) — **`{it['dday_text']}`** 경과"
                f"{' `(+1일 계산)`' if it.get('plus_one') else ''}{' 🔊' if it.get('channel_id') else ''}\n"
                f"  └ {it['grass_bar']} `100% 완료`"
                for it in all_past
            ]
            core.add_chunked_embed_fields(
                embed,
                base_name=f"🕰️ 지나간 D-Day 일정 ({len(all_past)}개)",
                lines=past_lines,
                empty_text="아직 지나간 디데이 일정이 없습니다.",
                separator="\n\n"
            )
            embed.set_footer(text=f"전체 지나간 D-Day: {len(all_past)}개 (최근 7일 이내 {len(recent_past)}개 · 7일 이상 경과 {archived_count}개)")
            return embed

        if self.filter_mode == "urgent":
            filtered_upcoming = [it for it in upcoming if it["diff"] <= 7]
        else:
            filtered_upcoming = list(upcoming)

        if self.sort_mode == "percent":
            filtered_upcoming.sort(key=lambda x: (-x["percent"], x["diff"]))
        else:
            filtered_upcoming.sort(key=lambda x: (x["diff"], -x["percent"]))

        min_diff = min((it["diff"] for it in upcoming), default=-1)
        theme_rgb = core.get_dday_color_theme(min_diff)["rgb"] if upcoming else (0, 204, 221)

        embed = discord.Embed(
            title="🌌 D-Day 은하수 잔디 보드",
            description=(
                "• **색상 범례:** `🟨 당일` · `🟥 임박(D-1~3)` · `🟧 주의(D-4~7)` · `🟦 순항(D-8~30)` · `🟩 여유(D-31+)`\n"
                f"• **일정 분포:** 당일 `{counts['dday']}개` · 임박 `{counts['urgent']}개` · 주의 `{counts['soon']}개` · 순항 `{counts['normal']}개` · 여유 `{counts['relaxed']}개` · 지나간 일정 `{len(all_past)}개`"
            ),
            color=discord.Color.from_rgb(*theme_rgb),
            timestamp=datetime.datetime.now(core.KST)
        )

        # 1) 상단 전체 일정 은하수 잔디 비교 막대 그래프 (한눈에 보는 멀티 바 차트)
        if filtered_upcoming:
            chart_lines = []
            for it in filtered_upcoming[:10]:
                short_name = it["name"][:10].ljust(10)
                d_label = it["dday_text"].rjust(6)
                pct_label = f"{it['percent']}%".rjust(4)
                chart_lines.append(f"{it['fill_block']} [{d_label}] {short_name} │ {it['grass_bar']} {pct_label}")
            embed.add_field(
                name=f"📊 전체 일정 은하수 잔디 막대 그래프 비교 ({'7일 이내 임박 필터' if self.filter_mode == 'urgent' else '전체 진행 일정'})",
                value="```text\n" + "\n".join(chart_lines) + "\n```",
                inline=False
            )

        # 2) 일정별 상세 은하수 잔디 카드 리스트
        detail_lines = []
        for it in filtered_upcoming:
            rep_tag = " 🔄" if it["repeat"] else ""
            ch_tag = " 🔊" if it["channel_id"] else ""
            detail_lines.append(
                f"• {it['emoji']} **{it['name']}**{rep_tag}{ch_tag} (`{it['start_date']}` → `{it['date']}`) — **`{it['dday_text']}`** · {it['badge']}\n"
                f"  └ {it['grass_bar']} **`{it['percent']}%`** *(경과 {it['passed_days']}일 / 총 {it['total_days']}일)*"
            )

        core.add_chunked_embed_fields(
            embed,
            base_name=f"🌠 진행 중인 D-Day 상세 ({len(filtered_upcoming)}개)",
            lines=detail_lines,
            empty_text="조건에 해당하는 예정된 D-Day 일정이 없습니다.",
            separator="\n\n"
        )

        if all_past and self.filter_mode == "all":
            shown_past = all_past[:10]
            past_lines = [
                f"• ~~{it['emoji']} {it['name']} ({it['date']})~~ — `{it['dday_text']}` 경과"
                f"{' `(+1일 계산)`' if it.get('plus_one') else ''}\n  └ {it['grass_bar']} `100% 완료`"
                for it in shown_past
            ]
            if len(all_past) > 10:
                past_lines.append(f"*(외 `{len(all_past) - 10}개`)*")
            core.add_chunked_embed_fields(
                embed,
                base_name=f"📦 지나간 D-Day 일정 ({len(all_past)}개)",
                lines=past_lines,
                separator="\n"
            )

        footer_parts = [
            f"정렬: {'남은 기간 임박순' if self.sort_mode == 'diff' else '진행률 높은순'}",
            f"필터: {'7일 이내 임박만' if self.filter_mode == 'urgent' else '전체 일정'}"
        ]
        embed.set_footer(text=" • ".join(footer_parts))
        return embed

    def _sync_sort_styles(self):
        self.sort_diff_btn.style = discord.ButtonStyle.primary if (self.sort_mode == "diff" and self.filter_mode != "past") else discord.ButtonStyle.secondary
        self.sort_pct_btn.style = discord.ButtonStyle.primary if (self.sort_mode == "percent" and self.filter_mode != "past") else discord.ButtonStyle.secondary
        self.toggle_urgent_btn.label = "🌈 전체보기" if self.filter_mode == "urgent" else "🔥 7일이내"
        self.past_dday_btn.style = discord.ButtonStyle.primary if self.filter_mode == "past" else discord.ButtonStyle.secondary
        self.past_dday_btn.label = "🌠 진행중" if self.filter_mode == "past" else "📦 지난일정"

    @discord.ui.button(label="📅 임박순", style=discord.ButtonStyle.primary, row=0)
    async def sort_diff_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.data = await asyncio.to_thread(core.load_data)
        self.sort_mode = "diff"
        if self.filter_mode == "past":
            self.filter_mode = "all"
        self._sync_sort_styles()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="📊 진행률", style=discord.ButtonStyle.secondary, row=0)
    async def sort_pct_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.data = await asyncio.to_thread(core.load_data)
        self.sort_mode = "percent"
        if self.filter_mode == "past":
            self.filter_mode = "all"
        self._sync_sort_styles()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🔥 7일이내", style=discord.ButtonStyle.danger, row=0)
    async def toggle_urgent_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.data = await asyncio.to_thread(core.load_data)
        self.filter_mode = "all" if self.filter_mode == "urgent" else "urgent"
        self._sync_sort_styles()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="📦 지난일정", style=discord.ButtonStyle.secondary, row=0)
    async def past_dday_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.data = await asyncio.to_thread(core.load_data)
        self.filter_mode = "all" if self.filter_mode == "past" else "past"
        self._sync_sort_styles()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=0)
    async def refresh_dday_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.data = await asyncio.to_thread(core.load_data)
        self._sync_sort_styles()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="➕ 일정 등록", style=discord.ButtonStyle.success, row=1)
    async def quick_add_dday_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, DDayQuickAddModal(self))

    @discord.ui.button(label="✏️ 수정", style=discord.ButtonStyle.primary, row=1)
    async def edit_dday_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 디데이 수정은 **서버 내 채널**에서만 실행할 수 있습니다.", ephemeral=True)
            return
        if not _has_dday_manage_perm(interaction):
            await core.safe_send_response(
                interaction,
                "❌ D-Day 일정 수정은 **서버 관리자** 또는 **채널/서버 관리 권한**이 필요합니다.",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        ddays = _filter_guild_ddays(data.get("ddays"), interaction.guild)
        if not ddays:
            await interaction.followup.send("📭 이 서버에 수정할 D-Day 일정이 없습니다.", ephemeral=True)
            return
        edit_view = DDayEditSelectView(
            ddays,
            self.bot_instance or interaction.client,
            guild=interaction.guild,
            parent_board_view=self,
        )
        await interaction.followup.send(
            "✏️ 이 서버에서 수정할 D-Day 일정을 아래 메뉴에서 선택하세요 (연결된 전광판 채널 이름도 자동 반영됩니다):",
            view=edit_view,
            ephemeral=True,
            wait=True,
        )

    @discord.ui.button(label="🗑️ 삭제", style=discord.ButtonStyle.danger, row=1)
    async def delete_dday_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 디데이 삭제는 **서버 내 채널**에서만 실행할 수 있습니다.", ephemeral=True)
            return
        is_owner = bool(core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID)
        if (not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.administrator) and not is_owner:
            await core.safe_send_response(interaction, "❌ 디데이 일정 삭제는 **서버 관리자**만 실행할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        ddays = _filter_guild_ddays(data.get("ddays"), interaction.guild)
        if not ddays:
            await interaction.followup.send("📭 이 서버에 등록된 D-Day 일정이 없습니다.", ephemeral=True)
            return
        del_view = DDayDeleteView(ddays, self.bot_instance, guild=interaction.guild, parent_board_view=self)
        await interaction.followup.send("🗑️ 이 서버에서 삭제할 D-Day 일정을 아래 메뉴에서 선택하세요 (연결된 전광판 채널도 함께 정리됩니다):", view=del_view, ephemeral=True, wait=True)

    @discord.ui.button(label="📺 채널·알림", style=discord.ButtonStyle.primary, row=2)
    async def channel_setup_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        is_owner = bool(core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID)
        has_perm = bool(
            is_owner
            or (
                interaction.guild
                and isinstance(interaction.user, discord.Member)
                and (interaction.user.guild_permissions.administrator or interaction.user.guild_permissions.manage_channels)
            )
        )
        if not has_perm:
            await core.safe_send_response(
                interaction,
                "❌ D-Day 채널·알림 설정은 **서버 관리자** 또는 **채널 관리** 권한이 필요합니다.",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        view = DDayChannelSetupView(self.bot_instance or interaction.client, interaction.user, interaction.guild, data)
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, ephemeral=True, wait=True)
        view.message = msg

    @discord.ui.button(label="⚙️ /설정", style=discord.ButtonStyle.secondary, row=2)
    async def open_menu_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        from cogs.dashboard import MasterDashboardView
        view = MasterDashboardView(self.bot_instance or interaction.client, interaction.user, interaction.guild, data)
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, ephemeral=True, wait=True)
        view.message = msg


# ==========================================
# 비밀 디데이 & 파트너 인터랙티브 모달/허브 뷰
# ==========================================
class SecretDDayAddModal(core.SafeModal, title="🔒 비밀 디데이 & 타임캡슐 등록"):
    _modal_intro = '본인만 볼 수 있는 비밀 디데이 또는 미래 타임캡슐을 등록합니다.'
    _modal_field_descriptions = {
        's_name': '비밀 디데이 또는 타임캡슐 제목을 입력하세요.',
        's_date': '목표/개봉 날짜를 YYYY-MM-DD 형식으로 입력하세요.',
        's_memo': '나중에 함께 확인할 비밀 메모를 입력하세요. (선택)',
        's_plus_one': '기념일을 1일째부터 셀 경우 옵션을 선택하세요.',
    }
    def __init__(self, hub_view, existing_name: str | None = None, existing_info: dict | None = None):
        super().__init__(title="✏️ 비밀 디데이 & 타임캡슐 수정" if existing_name else "🔒 비밀 디데이 & 타임캡슐 등록")
        self.hub_view = hub_view
        self.orig_name = existing_name
        info_d = existing_info if isinstance(existing_info, dict) else {}
        self.s_name = discord.ui.TextInput(
            placeholder="예: 자격증 합격 발표, 나만의 목표일",
            default=(existing_name[:50] if existing_name else None),
            required=True,
            max_length=50,
        )
        self.s_date = discord.ui.TextInput(
            placeholder="예: 2026-12-25",
            default=(str(info_d.get("date", ""))[:10] if info_d.get("date") else None),
            required=True,
            max_length=10,
        )
        self.s_memo = discord.ui.TextInput(
            style=discord.TextStyle.paragraph,
            placeholder="목표일 아침의 나에게 보낼 응원이나 다짐을 적어보세요!",
            default=(str(info_d["memo"])[:300] if info_d.get("memo") else None),
            required=False,
            max_length=300,
        )
        self.s_plus_one = discord.ui.Checkbox(default=bool(info_d.get("plus_one", False)))
        self.add_item(discord.ui.Label(text="비밀 디데이 이름", component=self.s_name))
        self.add_item(discord.ui.Label(text="목표 날짜 (YYYY-MM-DD)", component=self.s_date))
        self.add_item(discord.ui.Label(
            text="타임캡슐 메시지 (당일 오전 9시 DM 발송)",
            component=self.s_memo,
        ))
        self.add_item(discord.ui.Label(
            text="지나간 날짜 +1일 계산 (D+1 기준)",
            description="이미 지난 날짜인 경우 체크 시 +1일로 계산합니다",
            component=self.s_plus_one,
        ))

    async def on_submit(self, interaction: discord.Interaction):
        d_val = self.s_date.value.strip()
        try:
            datetime.datetime.strptime(d_val, "%Y-%m-%d")
        except ValueError:
            await core.safe_send_response(interaction, "❌ 날짜 형식은 `YYYY-MM-DD`로 입력해 주세요.", ephemeral=True)
            return

        plus_one_val = bool(self.s_plus_one.value)

        await core.safe_defer(interaction)
        u_key = str(self.hub_view.user.id)
        u_disp = self.hub_view.user.display_name
        today_str = core.get_today_str()
        s_name_clean = self.s_name.value.strip()
        s_memo_clean = self.s_memo.value.strip() if self.s_memo.value else ""

        def _do_add_secret():
            with core._DATA_LOCK:
                data = core.load_data()
                profile = core.ensure_user_profile(data, u_key, u_disp)
                s_ddays = core.ensure_dict_path(profile, "secret_ddays")
                prev_start = today_str
                if self.orig_name and self.orig_name in s_ddays:
                    prev_entry = s_ddays.get(self.orig_name)
                    if isinstance(prev_entry, dict) and prev_entry.get("start_date"):
                        prev_start = prev_entry["start_date"]
                    if self.orig_name != s_name_clean:
                        del s_ddays[self.orig_name]
                s_ddays[s_name_clean] = {
                    "date": d_val,
                    "memo": s_memo_clean,
                    "start_date": prev_start,
                    "plus_one": plus_one_val,
                    "notified_date": ""
                }
                core.save_data(data)
                return {k: dict(v) for k, v in s_ddays.items() if isinstance(v, dict)}

        self.hub_view.s_ddays = await asyncio.to_thread(_do_add_secret)
        self.hub_view.update_delete_select()
        await core.safe_edit_response(interaction, embed=self.hub_view.build_embed(), view=self.hub_view)


class SecretDDayHubView(core.SafeView):
    """/비밀디데이 명령어를 옵션 없이 쳐도 버튼과 모달로 추가/삭제할 수 있는 뷰"""
    def __init__(self, user: discord.User, s_ddays: dict):
        super().__init__(timeout=600)
        self.user = user
        self.s_ddays = {k: v for k, v in core.as_dict(s_ddays).items() if isinstance(v, dict)}
        self.update_delete_select()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(
                interaction,
                "❌ 본인의 비밀 디데이 보드만 조작할 수 있습니다.",
                ephemeral=True,
            )
            return False
        return True

    def update_delete_select(self):
        if not self.s_ddays:
            self.del_select.options = [discord.SelectOption(label="등록된 비밀 디데이가 없습니다", value="NONE")]
            self.del_select.disabled = True
            self.edit_select.options = [discord.SelectOption(label="등록된 비밀 디데이가 없습니다", value="NONE")]
            self.edit_select.disabled = True
        else:
            opts = []
            seen_vals = set()
            for s_name, s_info in sorted(self.s_ddays.items(), key=lambda x: x[1].get("date", "")):
                val = str(s_name)[:100]
                if not val or val in seen_vals:
                    continue
                seen_vals.add(val)
                opts.append(discord.SelectOption(
                    label=str(s_name)[:95],
                    value=val,
                    description=f"목표일: {s_info.get('date', '-')} | 선택 시 삭제",
                    emoji="🗑️"
                ))
                if len(opts) >= 25:
                    break
            if not opts:
                empty_opt = [discord.SelectOption(label="등록된 비밀 디데이가 없습니다", value="NONE")]
                self.del_select.options = empty_opt
                self.del_select.disabled = True
                self.edit_select.options = empty_opt
                self.edit_select.disabled = True
            else:
                self.del_select.options = opts
                self.del_select.disabled = False
                self.edit_select.options = [discord.SelectOption(label=o.label, value=o.value, description="선택 시 날짜·타임캡슐 메모 수정") for o in opts]
                self.edit_select.disabled = False

    def build_embed(self):
        embed = discord.Embed(
            title=f"🔒 {self.user.display_name}님의 비밀 디데이 & 타임캡슐",
            color=discord.Color.from_rgb(255, 105, 180),
            timestamp=datetime.datetime.now(core.KST)
        )
        if not self.s_ddays:
            embed.description = "📭 등록된 비밀 디데이가 없습니다."
        else:
            lines = []
            for s_name, s_info in sorted(self.s_ddays.items(), key=lambda x: x[1].get("date", "")):
                d_str = s_info.get("date", core.get_today_str())
                plus_one = bool(s_info.get("plus_one", False))
                diff, text = core.get_dday_info(d_str, plus_one=plus_one)
                plus_tag = " `(+1일)`" if (diff < 0 and plus_one) else ""
                bar_str = core.get_galaxy_progress_bar(s_info.get("start_date", core.get_today_str()), d_str)
                memo_preview = f"\n  └ 💌 타임캡슐: `{s_info['memo']}`" if s_info.get("memo") else ""
                lines.append(f"• **{s_name}** (`{d_str}`) — **`{text}`**{plus_tag}\n  └ {bar_str}{memo_preview}")
            embed.description = "\n\n".join(lines)[:4000]
        embed.set_footer(text="목표일 오전 9시 DM으로 타임캡슐이 발송됩니다.")
        return embed

    @discord.ui.button(label="➕ 비밀 디데이 & 타임캡슐 추가", style=discord.ButtonStyle.primary, row=0)
    async def add_secret_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인의 비밀 디데이 보드만 조작할 수 있습니다.", ephemeral=True)
            return
        await core.safe_send_modal(interaction, SecretDDayAddModal(self))

    @discord.ui.select(placeholder="✏️ 수정할 비밀 디데이를 선택하세요...", row=1, options=[discord.SelectOption(label="선택", value="NONE")])
    async def edit_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        if interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인의 비밀 디데이 보드만 조작할 수 있습니다.", ephemeral=True)
            return
        val = select.values[0]
        if val == "NONE":
            await core.safe_defer(interaction)
            return
        target_k = val if val in self.s_ddays else next((k for k in self.s_ddays if str(k)[:100] == val), None)
        if not target_k or target_k not in self.s_ddays:
            await core.safe_send_response(interaction, "❌ 선택한 일정을 찾을 수 없습니다.", ephemeral=True)
            return
        await core.safe_send_modal(interaction, SecretDDayAddModal(self, existing_name=target_k, existing_info=self.s_ddays[target_k]))

    @discord.ui.select(placeholder="🗑️ 삭제할 비밀 디데이를 선택하세요...", row=2, options=[discord.SelectOption(label="선택", value="NONE")])
    async def del_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        if interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인의 비밀 디데이 보드만 조작할 수 있습니다.", ephemeral=True)
            return
        val = select.values[0]
        if val == "NONE":
            await core.safe_defer(interaction)
            return
        await core.safe_defer(interaction)
        u_key = str(self.user.id)

        def _do_del_secret():
            with core._DATA_LOCK:
                data = core.load_data()
                profile = core.ensure_user_profile(data, u_key, self.user.display_name)
                s_ddays = core.ensure_dict_path(profile, "secret_ddays")
                target_k = val if val in s_ddays else next((k for k in s_ddays if str(k)[:100] == val), None)
                if target_k is not None and target_k in s_ddays:
                    del s_ddays[target_k]
                    core.save_data(data)
                return {k: dict(v) for k, v in s_ddays.items() if isinstance(v, dict)}

        self.s_ddays = await asyncio.to_thread(_do_del_secret)
        self.update_delete_select()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


class PartnerDDayAddModal(core.SafeModal, title="💖 파트너 공동 D-Day 추가"):
    _modal_intro = '연결된 파트너와 함께 공유할 공동 기념일 D-Day를 추가합니다.'
    _modal_field_descriptions = {
        'p_name': '파트너와 공유할 기념일 이름을 입력하세요.',
        'p_date': '기념일 날짜를 YYYY-MM-DD 형식으로 입력하세요.',
        'p_plus_one': '당일을 1일째로 계산할지 여부를 선택하세요.',
    }
    def __init__(self, hub_view):
        super().__init__()
        self.hub_view = hub_view
        self.p_name = discord.ui.TextInput(
            placeholder="예: 100일 기념일, 함께 여행 가는 날",
            required=True,
            max_length=50,
        )
        self.p_date = discord.ui.TextInput(
            placeholder="예: 2026-12-25",
            required=True,
            max_length=10,
        )
        self.p_plus_one = discord.ui.Checkbox(default=False)
        self.add_item(discord.ui.Label(text="공동 D-Day 일정 이름", component=self.p_name))
        self.add_item(discord.ui.Label(text="목표 날짜 (YYYY-MM-DD)", component=self.p_date))
        self.add_item(discord.ui.Label(
            text="지나간 날짜 +1일 계산 (D+1 기준)",
            description="이미 지난 날짜인 경우 체크 시 +1일로 계산합니다",
            component=self.p_plus_one,
        ))

    async def on_submit(self, interaction: discord.Interaction):
        d_val = self.p_date.value.strip()
        try:
            datetime.datetime.strptime(d_val, "%Y-%m-%d")
        except ValueError:
            await core.safe_send_response(interaction, "❌ 날짜 형식은 `YYYY-MM-DD`로 입력해 주세요.", ephemeral=True)
            return

        plus_one_val = bool(self.p_plus_one.value)

        await core.safe_defer(interaction)
        pair_key = core.get_partner_pair_key(self.hub_view.user.id, self.hub_view.partner_id)
        today_str = core.get_today_str()
        p_name_clean = self.p_name.value.strip()

        def _do_add_partner_dday():
            with core._DATA_LOCK:
                data = core.load_data()
                partners_map = core.ensure_dict_path(data, "partners")
                pair_obj = core.ensure_dict_path(partners_map, pair_key)
                if "since" not in pair_obj:
                    pair_obj["since"] = today_str
                p_ddays_map = core.ensure_dict_path(pair_obj, "ddays")
                p_ddays_map[p_name_clean] = {
                    "date": d_val,
                    "start_date": today_str,
                    "plus_one": plus_one_val,
                    "notified_date": ""
                }
                core.save_data(data)
                return data

        self.hub_view.data = await asyncio.to_thread(_do_add_partner_dday)
        self.hub_view.update_components()
        await core.safe_edit_response(interaction, embed=self.hub_view.build_embed(), view=self.hub_view)


class PartnerHubView(core.SafeView):
    """파트너 정보 확인, 공동 디데이 모달 추가/삭제, 공유 음악 보관함 열기를 한 곳에서 조작하는 뷰"""
    _v2_hero_cta = ("add_partner_dday_btn",)
    def __init__(self, user: discord.User, partner_id: str, data: dict):
        super().__init__(timeout=600)
        self.user = user
        self.partner_id = str(partner_id)
        self.data = data
        self.update_components()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        allowed_ids = {self.user.id} if self.user else set()
        if self.partner_id.isdigit():
            allowed_ids.add(int(self.partner_id))
        if allowed_ids and interaction.user.id not in allowed_ids:
            await core.safe_send_response(
                interaction,
                "❌ 파트너 본인들만 이 허브를 조작할 수 있습니다.",
                ephemeral=True,
            )
            return False
        return True

    def update_components(self):
        pair_key = core.get_partner_pair_key(self.user.id, self.partner_id)
        p_ddays = {k: v for k, v in core.safe_get_dict(self.data, "partners", pair_key, "ddays").items() if isinstance(v, dict)}
        if not p_ddays:
            self.del_dday_select.options = [discord.SelectOption(label="등록된 공동 D-Day가 없습니다", value="NONE")]
            self.del_dday_select.disabled = True
        else:
            opts = []
            seen_vals = set()
            for d_name, d_info in sorted(p_ddays.items(), key=lambda x: x[1].get("date", "")):
                val = str(d_name)[:100]
                if not val or val in seen_vals:
                    continue
                seen_vals.add(val)
                opts.append(discord.SelectOption(
                    label=str(d_name)[:95],
                    value=val,
                    description=f"목표일: {d_info.get('date', '-')} | 선택 시 삭제",
                    emoji="🗑️"
                ))
                if len(opts) >= 25:
                    break
            if not opts:
                self.del_dday_select.options = [discord.SelectOption(label="등록된 공동 D-Day가 없습니다", value="NONE")]
                self.del_dday_select.disabled = True
            else:
                self.del_dday_select.options = opts
                self.del_dday_select.disabled = False

    def build_embed(self):
        u_key = str(self.user.id)
        pair_key = core.get_partner_pair_key(u_key, self.partner_id)
        pair_info = core.safe_get_dict(self.data, "partners", pair_key) or {"ddays": {}, "since": core.get_today_str()}
        p_ddays = {k: v for k, v in core.as_dict(pair_info.get("ddays")).items() if isinstance(v, dict)}

        my_music_raw = core.safe_get_dict(self.data, "user_profiles", u_key).get("liked_music")
        partner_music_raw = core.safe_get_dict(self.data, "user_profiles", self.partner_id).get("liked_music")
        my_music = [m for m in (my_music_raw or []) if isinstance(m, dict)] if isinstance(my_music_raw, list) else []
        partner_music = [m for m in (partner_music_raw or []) if isinstance(m, dict)] if isinstance(partner_music_raw, list) else []
        combined_urls = {m.get("url") for m in (my_music + partner_music) if m.get("url")}

        embed = discord.Embed(
            title="💑 우리의 파트너 스페이스",
            description=(
                f"• **나의 파트너:** <@{self.partner_id}> (연결일: `{pair_info.get('since', '-')}`)\n"
                f"• **공유 음악 보관함 곡 수:** `{len(combined_urls):,}곡`"
            ),
            color=discord.Color.from_rgb(255, 105, 180),
            timestamp=datetime.datetime.now(core.KST)
        )

        lines = []
        for d_name, d_info in sorted(p_ddays.items(), key=lambda x: x[1].get("date", "")):
            d_str = d_info.get("date", core.get_today_str())
            plus_one = bool(d_info.get("plus_one", False))
            diff, d_text = core.get_dday_info(d_str, plus_one=plus_one)
            plus_tag = " `(+1일)`" if (diff < 0 and plus_one) else ""
            bar_str = core.get_galaxy_progress_bar(d_info.get("start_date", core.get_today_str()), d_str)
            lines.append(f"• **{d_name}** (`{d_str}`) — **`{d_text}`**{plus_tag}\n  └ {bar_str}")

        core.add_chunked_embed_fields(
            embed,
            base_name="📅 우리 둘만의 공동 D-Day",
            lines=lines,
            empty_text="등록된 공동 D-Day가 없습니다.",
            separator="\n\n"
        )

        embed.set_footer(text="목표일 오전 9시 축하 DM 발송")
        return embed

    @discord.ui.button(label="➕ 공동 D-Day 추가", style=discord.ButtonStyle.primary, row=0)
    async def add_partner_dday_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if str(interaction.user.id) not in (str(self.user.id), str(self.partner_id)):
            await core.safe_send_response(interaction, "❌ 파트너 당사자만 공동 D-Day를 추가할 수 있습니다.", ephemeral=True)
            return
        await core.safe_send_modal(interaction, PartnerDDayAddModal(self))

    @discord.ui.button(label="🎵 공유 음악 보관함 열기", style=discord.ButtonStyle.success, row=0)
    async def open_shared_music_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.data = await asyncio.to_thread(core.load_data)
        u_key = str(self.user.id)
        my_music_raw = core.safe_get_dict(self.data, "user_profiles", u_key).get("liked_music")
        partner_music_raw = core.safe_get_dict(self.data, "user_profiles", self.partner_id).get("liked_music")
        my_music = [m for m in (my_music_raw or []) if isinstance(m, dict)] if isinstance(my_music_raw, list) else []
        partner_music = [m for m in (partner_music_raw or []) if isinstance(m, dict)] if isinstance(partner_music_raw, list) else []

        seen_urls = set()
        shared_list = []
        for m in (my_music + partner_music):
            u = m.get("url")
            if u and u not in seen_urls:
                seen_urls.add(u)
                shared_list.append(m)

        view = MusicLibraryPaginationView("💑 우리만의 공유 음악 보관함", shared_list, items_per_page=5)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)

    @discord.ui.select(placeholder="🗑️ 삭제할 공동 D-Day 일정을 선택하세요...", row=1, options=[discord.SelectOption(label="선택", value="NONE")])
    async def del_dday_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        if str(interaction.user.id) not in (str(self.user.id), str(self.partner_id)):
            await core.safe_send_response(interaction, "❌ 파트너 당사자만 공동 D-Day를 삭제할 수 있습니다.", ephemeral=True)
            return
        val = select.values[0]
        if val == "NONE":
            await core.safe_defer(interaction)
            return
        await core.safe_defer(interaction)
        pair_key = core.get_partner_pair_key(self.user.id, self.partner_id)

        def _do_del_partner_dday():
            with core._DATA_LOCK:
                data = core.load_data()
                p_ddays = core.safe_get_dict(data, "partners", pair_key, "ddays")
                target_k = val if val in p_ddays else next((k for k in p_ddays if str(k)[:100] == val), None)
                if target_k is not None and target_k in p_ddays:
                    del p_ddays[target_k]
                    core.save_data(data)
                return data

        self.data = await asyncio.to_thread(_do_del_partner_dday)
        self.update_components()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


# ==========================================
# 파트너 수락 / 도움말 / 디데이 삭제 / 초기화 UI 클래스
# ==========================================
class PartnerAcceptView(core.SafeView):
    """짝꿍(파트너) 신청 수락/거절 인터랙티브 뷰"""
    _v2_hero_cta = ("accept_partner",)
    def __init__(self, requester: discord.User, target: discord.User):
        super().__init__(timeout=300)
        self.requester = requester
        self.target = target

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        if not msg:
            return
        orig_inter = getattr(msg, "interaction_metadata", None)
        orig_user = getattr(orig_inter, "user", None)
        if orig_user:
            self.requester = orig_user
        if msg.mentions:
            for m in msg.mentions:
                if not orig_user or m.id != orig_user.id:
                    self.target = m
                    break

    @discord.ui.button(label="💖 파트너 수락하기", style=discord.ButtonStyle.success, row=0)
    async def accept_partner(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.requester or not self.target:
            self._restore_from_message(interaction)
        if not self.target or interaction.user.id != self.target.id:
            await core.safe_send_response(interaction, "❌ 파트너 신청을 받은 당사자만 수락할 수 있습니다.", ephemeral=True)
            return

        if self.requester and self.requester.id == self.target.id:
            await core.safe_send_response(interaction, "❌ 본인에게는 파트너 수락을 할 수 없습니다.", ephemeral=True)
            return

        if not self.requester:
            await core.safe_send_response(interaction, "❌ 신청자 정보를 확인할 수 없습니다. 다시 신청해 주세요.", ephemeral=True)
            return

        await core.safe_defer(interaction)
        u1 = str(self.requester.id)
        u2 = str(self.target.id)
        r_name = self.requester.display_name
        t_name = self.target.display_name

        def _do_accept_partner():
            with core._DATA_LOCK:
                data = core.load_data()
                p1 = core.ensure_user_profile(data, u1, r_name)
                p2 = core.ensure_user_profile(data, u2, t_name)
                if p1.get("partner_id") and str(p1.get("partner_id")) != u2:
                    return False, "❌ 신청자가 이미 다른 유저와 파트너 상태입니다."
                if p2.get("partner_id") and str(p2.get("partner_id")) != u1:
                    return False, "❌ 이미 다른 유저와 파트너 상태입니다."
                p1["partner_id"] = u2
                p2["partner_id"] = u1
                pair_key = core.get_partner_pair_key(u1, u2)
                partners_map = core.ensure_dict_path(data, "partners")
                if pair_key not in partners_map or not isinstance(partners_map.get(pair_key), dict):
                    partners_map[pair_key] = {"ddays": {}, "since": core.get_today_str()}
                core.save_data(data)
                return True, ""

        ok, err_msg = await asyncio.to_thread(_do_accept_partner)
        if not ok:
            await interaction.followup.send(err_msg, ephemeral=True)
            return

        embed = discord.Embed(
            title="💑 새로운 파트너 탄생!",
            description=(
                f"🎉 {self.requester.mention}님과 {self.target.mention}님이 **파트너**가 되었습니다!\n\n"
                "• `/설정` (`👤 개인` ➔ `💑 파트너 스튜디오`)에서 두 사람만의 공동 D-Day와 공유 음악 보관함을 바로 열어보세요.\n"
                "• `/설정` (`👤 개인` ➔ `🎁 카드 선물`)로 파트너에게 보유 카드를 선물(50 크리스탈)할 수 있습니다."
            ),
            color=discord.Color.from_rgb(255, 105, 180),
            timestamp=datetime.datetime.now(core.KST)
        )
        await core.safe_edit_response(interaction, content=None, embed=embed, view=None)

    @discord.ui.button(label="거절", style=discord.ButtonStyle.secondary, row=0)
    async def decline_partner(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.requester or not self.target:
            self._restore_from_message(interaction)
        allowed_ids = {u.id for u in (self.target, self.requester) if u is not None}
        if allowed_ids and interaction.user.id not in allowed_ids:
            await core.safe_send_response(interaction, "❌ 당사자만 누를 수 있습니다.", ephemeral=True)
            return
        embed = discord.Embed(
            title="💔 파트너 신청 취소/거절됨",
            description="파트너 연결이 취소되었습니다.",
            color=discord.Color.dark_grey()
        )
        await core.safe_edit_response(interaction, content=None, embed=embed, view=None)


def _dday_belongs_to_guild(info: dict, guild: discord.Guild | None) -> bool:
    """해당 D-Day 항목이 지정된 서버(guild)에 속하는지 판별합니다."""
    return core.dday_belongs_to_guild(info, guild)


def _filter_guild_ddays(ddays: dict, guild: discord.Guild | None) -> dict:
    """전체 D-Day 맵에서 현재 서버(guild) 소속 항목만 필터링합니다."""
    return core.filter_guild_ddays(ddays, guild)


class DDayEditModal(core.SafeModal, title="✏️ D-Day 일정 수정"):
    """기존 D-Day 일정의 이름·목표일·시작일·이모지·반복/+1 옵션을 수정하고 연결된 전광판 채널을 즉시 동기화하는 모달"""
    _modal_intro = '기존 D-Day 일정의 이름·목표일·시작일·이모지·옵션을 수정합니다.'
    _modal_field_descriptions = {
        'd_name': '변경할 일정 이름을 입력하세요.',
        'd_date': '변경할 목표 날짜(YYYY-MM-DD)를 입력하세요.',
        'd_start_date': '진행률 계산용 시작 날짜(YYYY-MM-DD)입니다. (선택)',
        'd_emoji': '일정에 표시할 이모지를 입력하세요. (선택)',
        'd_options': '반복·음력·D+1 등 추가 옵션을 입력하세요. (선택)',
    }

    def __init__(
        self,
        storage_key: str,
        current_info: dict,
        bot_instance=None,
        guild: discord.Guild | None = None,
        parent_board_view=None,
    ):
        super().__init__()
        self.storage_key = str(storage_key)
        self.bot_instance = bot_instance
        self.guild = guild
        self.parent_board_view = parent_board_view

        info = core.as_dict(current_info)
        cur_name = core.get_dday_display_name(self.storage_key, info)
        cur_date = str(info.get("date") or "")
        cur_start = str(info.get("start_date") or "")
        cur_emoji = str(info.get("emoji") or "🌠")
        cur_plus_one = bool(info.get("plus_one", False))
        cur_repeat = bool(info.get("repeat", False))

        self.d_name = discord.ui.TextInput(
            default=cur_name[:50],
            placeholder="예: 기말고사, 프로젝트 마감",
            required=True,
            max_length=50,
        )
        self.d_date = discord.ui.TextInput(
            default=cur_date[:10],
            placeholder="예: 2026-12-25",
            required=True,
            max_length=10,
        )
        self.d_start_date = discord.ui.TextInput(
            default=cur_start[:10],
            placeholder="예: 2026-01-01 (비우면 기존 시작일 유지)",
            required=False,
            max_length=10,
        )
        self.d_emoji = discord.ui.TextInput(
            default=cur_emoji[:5],
            placeholder="예: 🌠, 🔥, 🎶, 🎯",
            required=False,
            max_length=5,
        )
        self.d_options = discord.ui.CheckboxGroup(
            required=False,
            options=[
                discord.CheckboxGroupOption(
                    label="지나간 날짜 +1일 (D+1 기준)",
                    value="plus_one",
                    default=cur_plus_one,
                ),
                discord.CheckboxGroupOption(
                    label="매년 자동 반복",
                    value="repeat",
                    default=cur_repeat,
                ),
            ],
        )
        self.add_item(discord.ui.Label(text="D-Day 일정 이름", component=self.d_name))
        self.add_item(discord.ui.Label(text="목표 날짜 (YYYY-MM-DD)", component=self.d_date))
        self.add_item(discord.ui.Label(
            text="시작일 (YYYY-MM-DD · 선택)",
            description="은하수 진행률 계산 기준일",
            component=self.d_start_date,
        ))
        self.add_item(discord.ui.Label(text="대표 이모지 (선택)", component=self.d_emoji))
        self.add_item(discord.ui.Label(text="일정 계산 옵션 (선택)", component=self.d_options))

    async def on_submit(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(
                interaction,
                "❌ 서버 D-Day 수정은 **서버 내 채널**에서만 실행할 수 있습니다.",
                ephemeral=True,
            )
            return
        if not _has_dday_manage_perm(interaction):
            await core.safe_send_response(
                interaction,
                "❌ D-Day 일정 수정은 **서버 관리자** 또는 **채널/서버 관리 권한**이 필요합니다.",
                ephemeral=True,
            )
            return

        name_val = self.d_name.value.strip()
        if not name_val:
            await core.safe_send_response(
                interaction,
                "❌ D-Day 일정 이름을 입력해 주세요.",
                ephemeral=True,
            )
            return

        target_val = self.d_date.value.strip()
        try:
            target_dt = datetime.datetime.strptime(target_val, "%Y-%m-%d").date()
        except ValueError:
            await core.safe_send_response(
                interaction,
                "❌ 목표 날짜 형식은 `YYYY-MM-DD` (예: `2026-12-25`)로 입력해 주세요.",
                ephemeral=True,
            )
            return

        start_raw = self.d_start_date.value.strip()
        if start_raw:
            try:
                datetime.datetime.strptime(start_raw, "%Y-%m-%d").date()
            except ValueError:
                await core.safe_send_response(
                    interaction,
                    "❌ 시작일 형식은 `YYYY-MM-DD` (예: `2026-01-01`)로 입력해 주세요.",
                    ephemeral=True,
                )
                return

        emoji_val = self.d_emoji.value.strip() or "🌠"
        opts = set(self.d_options.values or [])
        plus_one_val = "plus_one" in opts
        repeat_val = "repeat" in opts

        await core.safe_defer(interaction, ephemeral=True)

        target_guild = interaction.guild
        target_guild_id = interaction.guild_id

        def _apply_edit():
            with core._DATA_LOCK:
                data = core.load_data()
                ddays_map = core.ensure_dict_path(data, "ddays")

                resolved_key = self.storage_key
                if resolved_key not in ddays_map:
                    matched_key = next((k for k in ddays_map if str(k)[:100] == self.storage_key), None)
                    if matched_key is None:
                        return "not_found", None, None, None, None
                    resolved_key = matched_key

                old_info = core.as_dict(ddays_map.get(resolved_key))
                if not old_info or not _dday_belongs_to_guild(old_info, target_guild):
                    return "forbidden_guild", None, None, None, None

                old_disp = core.get_dday_display_name(resolved_key, old_info)
                if name_val != old_disp:
                    new_key = core.resolve_dday_storage_key(ddays_map, name_val, target_guild_id)
                    if (
                        new_key != resolved_key
                        and new_key in ddays_map
                        and isinstance(ddays_map.get(new_key), dict)
                        and _dday_belongs_to_guild(ddays_map[new_key], target_guild)
                    ):
                        return "collision", old_disp, None, None, None
                else:
                    new_key = resolved_key

                actual_start = start_raw or str(old_info.get("start_date") or "") or core.get_today_str()
                try:
                    start_dt = datetime.datetime.strptime(actual_start, "%Y-%m-%d").date()
                    if start_dt > target_dt:
                        actual_start = min(core.get_today_str(), target_val)
                except ValueError:
                    actual_start = min(core.get_today_str(), target_val)

                updated_payload = dict(old_info)
                updated_payload.update({
                    "display_name": name_val,
                    "date": target_val,
                    "start_date": actual_start,
                    "emoji": emoji_val,
                    "repeat": repeat_val,
                    "plus_one": plus_one_val,
                    "channel_id": old_info.get("channel_id"),
                    "category_id": old_info.get("category_id"),
                    "guild_id": target_guild_id or old_info.get("guild_id"),
                })

                if new_key != resolved_key:
                    del ddays_map[resolved_key]
                ddays_map[new_key] = updated_payload
                core.save_data(data)
                return "ok", old_disp, updated_payload, data, actual_start

        status, old_disp, updated_info, latest_data, actual_start = await asyncio.to_thread(_apply_edit)

        if status == "not_found":
            await interaction.followup.send("❌ 이미 삭제되었거나 찾을 수 없는 D-Day 일정입니다.", ephemeral=True)
            return
        if status == "forbidden_guild":
            await interaction.followup.send("❌ 다른 서버에 등록된 D-Day 일정은 수정할 수 없습니다.", ephemeral=True)
            return
        if status == "collision":
            await interaction.followup.send(
                f"❌ 이 서버에 이미 **`{name_val}`** 이름의 D-Day 일정이 있습니다. 다른 이름을 입력해 주세요.",
                ephemeral=True,
            )
            return

        ch_status_msg = "연결된 전광판 음성채널 없음"
        ch_id = updated_info.get("channel_id")
        if ch_id and target_guild:
            ch = target_guild.get_channel(int(ch_id))
            if not ch and hasattr(target_guild, "fetch_channel"):
                try:
                    ch = await target_guild.fetch_channel(int(ch_id))
                except Exception:
                    ch = None
            if ch and getattr(ch, "guild", target_guild) == target_guild:
                new_ch_name = core.format_dday_channel_name(name_val, target_val, emoji_val, plus_one=plus_one_val)
                if getattr(ch, "name", None) != new_ch_name:
                    try:
                        await ch.edit(name=new_ch_name, reason=f"디데이 '{name_val}' 수정에 따른 전광판 채널 갱신")
                        ch_status_msg = f"🔊 `{new_ch_name}` (자동 갱신됨)"
                    except discord.Forbidden:
                        ch_status_msg = "⚠️ 봇에 **채널 관리** 권한이 없어 음성채널 이름을 변경하지 못했습니다."
                    except Exception as e:
                        ch_status_msg = f"⚠️ 음성채널 이름 갱신 실패: {core.format_user_error(e, action='전광판 채널 수정')}"
                else:
                    ch_status_msg = f"🔊 `{new_ch_name}` (변경 없음)"
            else:
                ch_status_msg = f"⚠️ 연결된 채널(`{ch_id}`)을 찾을 수 없습니다."

        if self.parent_board_view is not None:
            self.parent_board_view.data = latest_data
            if hasattr(self.parent_board_view, "refresh_components"):
                self.parent_board_view.refresh_components()
            elif hasattr(self.parent_board_view, "_sync_sort_styles"):
                self.parent_board_view._sync_sort_styles()
            parent_msg = getattr(self.parent_board_view, "message", None)
            if parent_msg is not None:
                try:
                    await core.edit_v2(
                        parent_msg,
                        embed=self.parent_board_view.build_embed(),
                        view=self.parent_board_view,
                    )
                except Exception:
                    pass

        diff, dday_text = core.get_dday_info(target_val, plus_one=plus_one_val)
        bar_str = core.get_galaxy_progress_bar(actual_start, target_val)
        rename_line = f"• **이름 변경:** `{old_disp}` → **{name_val}**\n" if old_disp != name_val else f"• **일정 이름:** {emoji_val} **{name_val}**\n"
        opts_tags = []
        if repeat_val:
            opts_tags.append("매년 반복 🔄")
        if plus_one_val:
            opts_tags.append("지나간 날짜 +1일")
        opts_line = ", ".join(opts_tags) if opts_tags else "기본 설정"

        embed = discord.Embed(
            title="✏️ D-Day 일정 수정 완료",
            description=(
                f"{rename_line}"
                f"• **기간:** `{actual_start}` → `{target_val}` (**`{dday_text}`**)\n"
                f"• **옵션:** `{opts_line}`\n"
                f"• **전광판 채널:** {ch_status_msg}\n"
                f"└ {bar_str}"
            ),
            color=core.get_embed_color(diff),
            timestamp=datetime.datetime.now(core.KST),
        )
        await core.send_v2(interaction.followup, embed=embed, ephemeral=True)


class DDayEditSelect(discord.ui.Select):
    def __init__(self, ddays=None, bot_instance=None, guild: discord.Guild | None = None, parent_board_view=None):
        self.bot_instance = bot_instance
        self.guild = guild
        self.parent_board_view = parent_board_view
        options = []
        seen_vals = set()
        scoped_ddays = _filter_guild_ddays(ddays, guild) if guild is not None else {
            k: v for k, v in core.as_dict(ddays).items() if isinstance(v, dict)
        }
        sorted_ddays = sorted(scoped_ddays.items(), key=lambda x: str(x[1].get("date", "9999-12-31")))
        for name, info in sorted_ddays:
            val = str(name)[:100]
            if not val or val in seen_vals:
                continue
            seen_vals.add(val)
            display_name = core.get_dday_display_name(name, info)
            date_str = str(info.get("date") or "")
            dday_tag = ""
            if date_str:
                try:
                    _, dday_tag = core.get_dday_info(date_str, plus_one=bool(info.get("plus_one", False)))
                    dday_tag = f" ({dday_tag})"
                except Exception:
                    dday_tag = ""
            repeat_icon = "🔄반복 | " if info.get("repeat") else ""
            ch_icon = "🔊채널있음 | " if info.get("channel_id") else ""
            options.append(discord.SelectOption(
                label=str(display_name)[:100],
                value=val,
                description=(f"{ch_icon}{repeat_icon}목표일: {date_str}{dday_tag}" if date_str else "목표일 미지정")[:100],
            ))
            if len(options) >= 25:
                break
        if not options:
            options.append(discord.SelectOption(label="이 서버에 수정할 일정이 없습니다", value="NONE"))
        super().__init__(
            placeholder="✏️ 수정할 D-Day 일정을 선택하세요...",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="norosi:DDayEditSelectView:dday_edit_select",
        )

    async def callback(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 D-Day 수정은 **서버 내 채널**에서만 실행할 수 있습니다.", ephemeral=True)
            return
        if not _has_dday_manage_perm(interaction):
            await core.safe_send_response(interaction, "❌ D-Day 일정 수정은 **서버 관리자** 또는 **채널/서버 관리 권한**이 필요합니다.", ephemeral=True)
            return

        selected_key = self.values[0]
        if selected_key == "NONE":
            await core.safe_send_response(interaction, "📭 이 서버에 수정할 D-Day 일정이 없습니다.", ephemeral=True)
            return

        with core._DATA_LOCK:
            data = core.load_data()
            ddays_map = dict(core.as_dict(data.get("ddays")))
        resolved_key = selected_key
        if resolved_key not in ddays_map:
            matched_key = next((k for k in ddays_map if str(k)[:100] == selected_key), None)
            if matched_key is not None:
                resolved_key = matched_key
        if resolved_key not in ddays_map:
            await core.safe_send_response(interaction, "❌ 이미 삭제되었거나 찾을 수 없는 일정입니다.", ephemeral=True)
            return

        dday_info = core.as_dict(ddays_map.get(resolved_key))
        if not _dday_belongs_to_guild(dday_info, interaction.guild):
            await core.safe_send_response(interaction, "❌ 다른 서버에 등록된 D-Day 일정은 수정할 수 없습니다.", ephemeral=True)
            return

        await core.safe_send_modal(
            interaction,
            DDayEditModal(
                resolved_key,
                dday_info,
                bot_instance=self.bot_instance or interaction.client,
                guild=interaction.guild,
                parent_board_view=self.parent_board_view,
            ),
        )


class DDayEditSelectView(core.SafeView):
    def __init__(self, ddays=None, bot_instance=None, guild: discord.Guild | None = None, parent_board_view=None):
        super().__init__(timeout=120)
        self.add_item(DDayEditSelect(ddays, bot_instance, guild=guild, parent_board_view=parent_board_view))


class DDayDeleteSelect(discord.ui.Select):
    def __init__(self, ddays, bot_instance, guild: discord.Guild | None = None, parent_board_view=None):
        self.bot_instance = bot_instance
        self.guild = guild
        self.parent_board_view = parent_board_view
        options = []
        seen_vals = set()
        scoped_ddays = _filter_guild_ddays(ddays, guild) if guild is not None else {
            k: v for k, v in core.as_dict(ddays).items() if isinstance(v, dict)
        }
        sorted_ddays = sorted(scoped_ddays.items(), key=lambda x: x[1].get("date", "9999-12-31"))
        for name, info in sorted_ddays:
            val = str(name)[:100]
            if not val or val in seen_vals:
                continue
            seen_vals.add(val)
            display_name = core.get_dday_display_name(name, info)
            date_str = info.get("date", "")
            repeat_icon = "🔄 " if info.get("repeat") else ""
            ch_icon = "🔊채널있음 | " if info.get("channel_id") else ""
            options.append(discord.SelectOption(
                label=str(display_name)[:100],
                value=val,
                description=(f"{ch_icon}{repeat_icon}목표일: {date_str}" if date_str else "목표일 미지정")[:100]
            ))
            if len(options) >= 25:
                break
        if not options:
            options.append(discord.SelectOption(label="이 서버에 삭제할 일정이 없습니다", value="NONE"))
        super().__init__(
            placeholder="🗑️ 이 서버에서 삭제할 일정을 선택하세요 (연결된 채널도 함께 삭제됩니다)...",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="norosi:DDayDeleteView:dday_delete_select",
        )

    async def callback(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 디데이 삭제는 **서버 내 채널**에서만 실행할 수 있습니다.", ephemeral=True)
            return
        is_owner = bool(core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID)
        if (not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.administrator) and not is_owner:
            await core.safe_send_response(interaction, "❌ 디데이 일정 삭제는 **서버 관리자**만 실행할 수 있습니다.", ephemeral=True)
            return

        selected_name = self.values[0]
        if selected_name == "NONE":
            await core.safe_defer(interaction, ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        with core._DATA_LOCK:
            data = core.load_data()
            ddays_map = dict(core.as_dict(data.get("ddays")))
        if selected_name not in ddays_map:
            matched_key = next((k for k in ddays_map if str(k)[:100] == selected_name), None)
            if matched_key is not None:
                selected_name = matched_key
        if selected_name in ddays_map:
            dday_info = core.as_dict(ddays_map.get(selected_name))
            display_name = core.get_dday_display_name(selected_name, dday_info)
            target_guild = interaction.guild
            if not _dday_belongs_to_guild(dday_info, target_guild):
                await core.safe_edit_response(interaction, content="❌ 다른 서버에 등록된 D-Day 일정은 이 서버에서 삭제할 수 없습니다.",
                    embed=None,
                    view=None,
                )
                return

            ch_id = dday_info.get("channel_id")
            channel_deleted_msg = ""

            if ch_id:
                ch = self.bot_instance.get_channel(int(ch_id))
                if not ch and interaction.guild:
                    try:
                        ch = await interaction.guild.fetch_channel(int(ch_id))
                    except Exception:
                        ch = None
                if ch and (not interaction.guild or getattr(ch, "guild", None) == interaction.guild):
                    try:
                        await ch.delete(reason=f"디데이 '{display_name}' 삭제에 따른 자동 채널 삭제")
                        channel_deleted_msg = "\n• 연결된 디데이 전광판 채널도 함께 삭제되었습니다."
                    except discord.Forbidden:
                        channel_deleted_msg = "\n⚠️ 봇에게 '채널 관리' 권한이 없어 채널은 삭제하지 못했습니다."
                    except Exception:
                        pass

            def _do_remove_dday():
                with core._DATA_LOCK:
                    latest = core.load_data()
                    dmap = core.ensure_dict_path(latest, "ddays")
                    if selected_name in dmap:
                        del dmap[selected_name]
                        core.save_data(latest)
                    return latest

            latest_data = await asyncio.to_thread(_do_remove_dday)

            if self.parent_board_view is not None:
                self.parent_board_view.data = latest_data
                parent_msg = getattr(self.parent_board_view, "message", None)
                if parent_msg is not None:
                    try:
                        await core.edit_v2(parent_msg, embed=self.parent_board_view.build_embed(), view=self.parent_board_view)
                    except Exception:
                        pass

            embed = discord.Embed(
                title="🗑️ 디데이 및 채널 삭제 완료",
                description=f"**{display_name}** 일정이 데이터베이스에서 제거되었습니다.{channel_deleted_msg}",
                color=discord.Color.blue()
            )
            await core.safe_edit_response(interaction, content=None, embed=embed, view=None)
        else:
            await core.safe_edit_response(interaction, content="❌ 이미 삭제되었거나 찾을 수 없는 일정입니다.", embed=None, view=None)


class DDayDeleteView(core.SafeView):
    def __init__(self, ddays, bot_instance, guild: discord.Guild | None = None, parent_board_view=None):
        super().__init__(timeout=120)
        self.add_item(DDayDeleteSelect(ddays, bot_instance, guild=guild, parent_board_view=parent_board_view))


class ResetConfirmView(core.SafeView):
    _v2_hero_cta = ("confirm_reset",)

    def __init__(self, bot_instance):
        super().__init__(timeout=60)
        self.bot_instance = bot_instance

    @discord.ui.button(label="⚠️ 데이터·채널 초기화 실행", style=discord.ButtonStyle.danger, row=0)
    async def confirm_reset(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild or not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.administrator:
            await core.safe_send_response(interaction, "❌ 서버 관리자만 실행할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)

        def _snap_ddays():
            with core._DATA_LOCK:
                d = core.load_data()
                return copy.deepcopy(core.as_dict(d.get("ddays")))

        ddays_snap = await asyncio.to_thread(_snap_ddays)
        deleted_ch_count = 0
        guild_id = interaction.guild_id
        guild_channel_ids = {c.id for c in interaction.guild.channels} if interaction.guild else set()
        keys_to_remove = set()
        for name, info in ddays_snap.items():
            if not isinstance(info, dict):
                continue
            d_guild_id = info.get("guild_id")
            ch_id = info.get("channel_id")
            is_this_guild = False
            if d_guild_id and guild_id and d_guild_id == guild_id:
                is_this_guild = True
            elif ch_id and int(ch_id) in guild_channel_ids:
                is_this_guild = True
            elif not d_guild_id and not guild_id:
                is_this_guild = True

            if is_this_guild:
                keys_to_remove.add(name)
                if ch_id:
                    ch = self.bot_instance.get_channel(int(ch_id))
                    if ch:
                        try:
                            await ch.delete(reason="관리자 데이터 초기화 실행")
                            deleted_ch_count += 1
                        except Exception:
                            pass

        def _apply_guild_reset():
            with core._DATA_LOCK:
                latest = core.load_data()
                cur_ddays = core.as_dict(latest.get("ddays"))
                latest["ddays"] = {
                    k: v for k, v in cur_ddays.items()
                    if isinstance(v, dict)
                    and k not in keys_to_remove
                    and not (guild_id and v.get("guild_id") == guild_id)
                }
                if guild_id:
                    if isinstance(latest.get("guild_music_prefs"), dict):
                        latest["guild_music_prefs"].pop(str(guild_id), None)
                    if isinstance(latest.get("guild_settings"), dict):
                        latest["guild_settings"].pop(str(guild_id), None)
                else:
                    latest["music_prefs"] = copy.deepcopy(core.DEFAULT_CONFIG["music_prefs"])
                    latest["music_schedules"] = []
                core.save_data(latest)

        await asyncio.to_thread(_apply_guild_reset)
        embed = discord.Embed(
            title="🔄 D-Day 및 음악 설정 초기화 완료",
            description=(
                "현재 서버의 모든 **D-Day 일정**과 **알림/음악 설정**이 안전하게 초기화되었습니다.\n"
                f"• 함께 삭제된 디데이 채널 수: `{deleted_ch_count}개`\n"
                "• 🛡️ **안전 보호됨:** 타 서버의 D-Day 및 모든 유저의 **출석 기록, 크리스탈, 보유 캐릭터, 파트너 정보**는 안전하게 보존되었습니다."
            ),
            color=discord.Color.red()
        )
        await core.safe_edit_response(interaction, content=None, embed=embed, view=None)

    @discord.ui.button(label="취소", style=discord.ButtonStyle.secondary, row=0)
    async def cancel_reset(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed = discord.Embed(
            title="✅ 초기화 취소됨",
            description="데이터 초기화가 취소되어 기존 데이터가 안전하게 유지됩니다.",
            color=discord.Color.blue()
        )
        await core.safe_edit_response(interaction, content=None, embed=embed, view=None)


# ==========================================
# D-Day / 빠른 메뉴 / 서버별 출석 / 은하수 잔디 / 파트너 / 집중모드 / 도움말 Cog
# ==========================================
async def cleanup_active_study_sessions(bot: commands.Bot | None = None) -> int:
    """봇 종료·리로드 시 진행 중인 뽀모도로/하드코어 스터디 태스크를 중단하고 음소거된 멤버를 자동 복구합니다."""
    restored_cnt = 0
    for store in (core.ACTIVE_POMODORO_TASKS, core.ACTIVE_HARDCORE_STUDY_TASKS):
        for key in list(store.keys()):
            info = store.pop(key, None)
            if not isinstance(info, dict):
                continue
            task = info.get("task")
            if task is not None and not task.done():
                try:
                    task.cancel()
                except Exception:
                    pass
            vc = info.get("voice_channel")
            muted_ids = set(info.get("muted_member_ids") or [])
            if vc is not None and muted_ids:
                guild = getattr(vc, "guild", None)
                for mid in muted_ids:
                    member = guild.get_member(mid) if guild else None
                    if member and member.voice and getattr(member.voice, "mute", False):
                        try:
                            await member.edit(mute=False, reason="봇 재시작/종료로 인한 스터디 음소거 자동 해제")
                            restored_cnt += 1
                        except Exception:
                            pass
    return restored_cnt


class DDayCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_unload(self):
        try:
            await cleanup_active_study_sessions(self.bot)
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        ch_id = getattr(channel, "id", None)
        if not ch_id:
            return

        def _cleanup_deleted_dday_channel():
            with core._DATA_LOCK:
                d = core.load_data()
                ddays = core.as_dict(d.get("ddays"))
                changed = False
                for info in ddays.values():
                    if isinstance(info, dict) and info.get("channel_id") == ch_id:
                        info["channel_id"] = None
                        changed = True
                if changed:
                    core.save_data(d)

        try:
            await asyncio.to_thread(_cleanup_deleted_dday_channel)
        except Exception:
            pass

    async def _create_or_update_dday(
        self,
        interaction: discord.Interaction,
        이름: str,
        날짜: str,
        카테고리: discord.CategoryChannel = None,
        이모지: str = "🌠",
        시작일: str = None,
        매년반복: bool | None = False,
        채널생성: bool = True,
        플러스1: bool = False,
        use_default_category: bool = True,
        return_embed_only: bool = False,
    ):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 D-Day 관리 기능은 **서버 내 채널**에서만 사용할 수 있습니다.", ephemeral=True)
            return None
        try:
            target_dt = datetime.datetime.strptime(날짜, "%Y-%m-%d").date()
            if 시작일:
                datetime.datetime.strptime(시작일, "%Y-%m-%d")
        except ValueError:
            await core.safe_send_response(interaction, "❌ 날짜 형식은 `YYYY-MM-DD`로 입력해 주세요.", ephemeral=True)
            return None

        if 채널생성 and not _has_dday_manage_perm(interaction):
            await core.safe_send_response(
                interaction,
                "❌ 전광판 음성 채널 생성/수정은 **서버 관리자(`채널 관리`/`서버 관리`)** 권한이 필요합니다.",
                ephemeral=True,
            )
            return None

        await core.safe_defer(interaction)
        with core._DATA_LOCK:
            data = core.load_data()
            ddays_map = dict(core.as_dict(data.get("ddays")))
        storage_key = core.resolve_dday_storage_key(ddays_map, 이름, interaction.guild_id)
        existing_info = core.as_dict(ddays_map.get(storage_key))
        existing_ch_id = existing_info.get("channel_id")
        if existing_ch_id and not _has_dday_manage_perm(interaction):
            await core.safe_send_response(
                interaction,
                "❌ 기존 전광판 D-Day 일정 수정은 **서버 관리자(`채널 관리`/`서버 관리`)** 권한이 필요합니다.",
                ephemeral=True,
            )
            return None
        plus_one_val = bool(플러스1)
        repeat_val = bool(existing_info.get("repeat", False)) if 매년반복 is None else bool(매년반복)

        if 시작일:
            actual_start = 시작일
        elif existing_info.get("start_date"):
            actual_start = str(existing_info["start_date"])
        else:
            actual_start = core.get_today_str()

        try:
            start_dt = datetime.datetime.strptime(actual_start, "%Y-%m-%d").date()
            if start_dt > target_dt:
                actual_start = min(core.get_today_str(), 날짜)
        except ValueError:
            actual_start = min(core.get_today_str(), 날짜)

        target_category = 카테고리
        default_cat_id = core.get_guild_setting(data, interaction.guild_id, "default_category_id")
        if target_category is None and use_default_category and default_cat_id and interaction.guild:
            cand_cat = interaction.guild.get_channel(int(default_cat_id))
            if isinstance(cand_cat, discord.CategoryChannel):
                target_category = cand_cat

        created_channel = None
        channel_status_msg = "생성 안 함 (`채널생성: False`)"

        if 채널생성 and interaction.guild:
            new_ch_name = core.format_dday_channel_name(이름, 날짜, 이모지, plus_one=plus_one_val)

            if existing_ch_id:
                created_channel = interaction.guild.get_channel(int(existing_ch_id))
                if created_channel:
                    try:
                        if target_category is not None or not use_default_category:
                            await created_channel.edit(name=new_ch_name, category=target_category)
                            eff_cat = target_category
                        else:
                            await created_channel.edit(name=new_ch_name)
                            eff_cat = created_channel.category
                        cat_label = f" (카테고리: `{eff_cat.name}`)" if eff_cat else " (최상단)"
                        channel_status_msg = f"🔊 `{created_channel.name}`{cat_label} (기존 채널 갱신됨)"
                    except Exception as e:
                        channel_status_msg = f"⚠️ 기존 채널 수정 실패: {e}"

            if not created_channel:
                try:
                    overwrites = {
                        interaction.guild.default_role: discord.PermissionOverwrite(view_channel=True, connect=False),
                        interaction.guild.me: discord.PermissionOverwrite(view_channel=True, connect=True, manage_channels=True)
                    }
                    created_channel = await interaction.guild.create_voice_channel(
                        name=new_ch_name,
                        category=target_category,
                        overwrites=overwrites,
                        reason=f"디데이 '{이름}' 전광판 채널 자동 생성"
                    )
                    cat_label = f" (카테고리: `{target_category.name}`)" if target_category else " (최상단)"
                    channel_status_msg = f"🔊 `{created_channel.name}` 생성 완료{cat_label}"
                except discord.Forbidden:
                    channel_status_msg = "🚨 권한 부족: 봇에게 서버의 **'채널 관리'** 권한을 부여해 주세요."
                except Exception as e:
                    channel_status_msg = f"⚠️ 채널 생성 실패: {e}"

        saved_cat_id = (
            target_category.id
            if target_category is not None
            else (None if (채널생성 and not use_default_category) else existing_info.get("category_id"))
        )
        dday_payload = {
            "display_name": 이름,
            "date": 날짜,
            "repeat": repeat_val,
            "plus_one": plus_one_val,
            "start_date": actual_start,
            "emoji": 이모지,
            "channel_id": created_channel.id if created_channel else existing_ch_id,
            "category_id": saved_cat_id,
            "guild_id": interaction.guild_id or existing_info.get("guild_id"),
        }

        def _commit_dday():
            with core._DATA_LOCK:
                fresh = core.load_data()
                fresh_map = core.ensure_dict_path(fresh, "ddays")
                fresh_map[storage_key] = dday_payload
                core.save_data(fresh)

        await asyncio.to_thread(_commit_dday)

        diff, dday_text = core.get_dday_info(날짜, plus_one=plus_one_val)
        repeat_str = " (매년 반복 🔄)" if repeat_val else ""
        plus_one_line = ""
        if plus_one_val:
            if diff < 0:
                plus_one_line = f"\n• **지나간 날짜 +1일 계산:** ✅ 적용됨 (`D+{abs(diff)}` → **`{dday_text}`**)"
            else:
                plus_one_line = "\n• **지나간 날짜 +1일 계산:** ⏳ 예약됨 *(미래·당일 날짜에는 미적용, 날짜가 지난 후부터 +1 적용)*"
        bar_str = core.get_galaxy_progress_bar(actual_start, 날짜)

        embed = discord.Embed(
            title="✅ 디데이 일정 및 채널 설정 완료",
            description=(
                f"**{이름}**{repeat_str} 일정이 등록되었습니다!\n"
                f"• **기간:** `{actual_start}` → `{날짜}` (**`{dday_text}`**){plus_one_line}\n"
                f"• **전광판 채널:** {channel_status_msg}\n"
                f"└ {bar_str}"
            ),
            color=core.get_embed_color(diff)
        )
        if not return_embed_only:
            await core.send_v2(interaction.followup, embed=embed)
        return embed


    @app_commands.command(name="출석체크", description="자정(00:00) 기준 각 서버별로 하루 1회 출석체크를 진행하고 출석 달력 및 개근 보상(100~2000💎)을 받습니다.")
    async def attendance_check_cmd(self, interaction: discord.Interaction):
        if interaction.guild_id and not core.is_guild_feature_enabled(interaction.guild_id, "feat_attendance"):
            await core.safe_send_response(
                interaction,
                "⛔ **이 서버에서는 현재 오늘 출석체크 기능이 비활성화되어 있습니다.**\n"
                "-# 서버 관리자가 `/설정` → `고급` → `기능별 ON/OFF 제어`에서 다시 켤 수 있습니다.",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction)
        embed, file, view = await execute_and_build_attendance_response(interaction, self.bot)
        if file:
            await core.send_v2(interaction.followup, embed=embed, file=file, view=view, wait=True)
        else:
            await core.send_v2(interaction.followup, embed=embed, view=view, wait=True)

    @app_commands.command(name="출석달력", description="이번 달 출석한 날짜를 시각적 캘린더로 확인하고 개근 보상 마일스톤(7/14/21/28일) 현황을 조회합니다.")
    @app_commands.describe(유저="(선택) 다른 유저의 이번 달 서버 출석 캘린더를 확인합니다.")
    async def attendance_calendar_cmd(self, interaction: discord.Interaction, 유저: discord.User = None):
        await core.safe_defer(interaction)
        target_user = 유저 or interaction.user
        guild_id = interaction.guild_id or 0
        guild_name = interaction.guild.name if interaction.guild else "개인 메시지(DM)"
        cal_info = await asyncio.to_thread(
            core.build_monthly_attendance_calendar,
            guild_id,
            guild_name,
            target_user.id,
            target_user.display_name
        )
        view = AttendanceCalendarView(self.bot, target_user, cal_info)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)

    @app_commands.command(name="출석랭킹", description="현재 서버 또는 전체 서버의 출석체크 순위(누적 출석일 / 연속 출석일)를 확인합니다.")
    @app_commands.describe(
        범위="조회할 랭킹 범위를 선택하세요 (기본: 현재 서버 랭킹)",
        기준="정렬할 기준을 선택하세요 (기본: 누적 출석일순)"
    )
    @app_commands.choices(
        범위=[
            app_commands.Choice(name="🏠 현재 서버 출석 랭킹", value="guild"),
            app_commands.Choice(name="🌍 전체 서버 통합 출석 랭킹", value="global")
        ],
        기준=[
            app_commands.Choice(name="📅 누적 출석일 많은순", value="total"),
            app_commands.Choice(name="🔥 현재 연속 출석일 높은순", value="streak")
        ]
    )
    async def attendance_ranking_cmd(
        self,
        interaction: discord.Interaction,
        범위: app_commands.Choice[str] = None,
        기준: app_commands.Choice[str] = None
    ):
        await core.safe_defer(interaction)
        data = await asyncio.to_thread(core.load_data)
        init_scope = 범위.value if 범위 else ("guild" if interaction.guild else "global")
        init_sort = 기준.value if 기준 else "total"

        view = AttendanceRankingView(interaction, data, initial_scope=init_scope, initial_sort=init_sort)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)

    @app_commands.command(name="오늘목표", description="오늘의 할 일(To-Do)을 체크하고 최근 7일간의 은하수 잔디(🌌🌠🌑)를 심습니다.")
    @app_commands.describe(
        새목표="(선택) 바로 추가할 오늘의 목표 내용 (미입력 시 내 목표 보드와 잔디를 엽니다)"
    )
    async def todo_grass_cmd(self, interaction: discord.Interaction, 새목표: str = None):
        await core.safe_defer(interaction)
        u_key = str(interaction.user.id)
        u_disp = interaction.user.display_name
        clean_goal = 새목표.strip() if (새목표 and 새목표.strip()) else ""

        def _load_or_add_todo() -> dict:
            with core._DATA_LOCK:
                data = core.load_data()
                profile = core.ensure_user_profile(data, u_key, u_disp)
                todo = core.ensure_user_todo_today(profile)
                if clean_goal and len(todo["tasks"]) < 15:
                    todo["tasks"].append({"title": clean_goal, "done": False})
                    core.sync_todo_history_today(todo)
                core.save_data(data)
                return profile

        profile = await asyncio.to_thread(_load_or_add_todo)
        view = TodoTrackerView(interaction.user, profile)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)


    @app_commands.command(name="알림설정", description="오전 9시 D-Day 알림을 받을 텍스트 채널과 디데이 채널이 생성될 기본 카테고리를 설정합니다.")
    @app_commands.describe(
        알림채널="매일 오전 9시 D-Day 현황 알림을 받을 텍스트 채널을 선택하세요.",
        기본카테고리="(선택) 디데이 추가 시 전광판 채널이 만들어질 기본 카테고리를 선택하세요."
    )
    async def set_dday_alert_cmd(
        self,
        interaction: discord.Interaction,
        알림채널: discord.TextChannel,
        기본카테고리: discord.CategoryChannel = None
    ):
        if not _has_dday_manage_perm(interaction):
            await core.safe_send_response(
                interaction,
                "❌ 알림 채널 및 카테고리 설정은 **서버 관리자** 또는 **채널/서버 관리 권한**이 있는 멤버만 가능합니다.",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction)

        def _update_dday_alert(data: dict):
            core.set_guild_setting(data, interaction.guild_id, "dday_alert_channel_id", 알림채널.id)
            if 기본카테고리:
                core.set_guild_setting(data, interaction.guild_id, "default_category_id", 기본카테고리.id)
            return core.get_guild_setting(data, interaction.guild_id, "default_category_id")

        cat_id = await core.async_mutate_data(_update_dday_alert)
        cat_obj = interaction.guild.get_channel(int(cat_id)) if (cat_id and interaction.guild) else None
        cat_name = f"📁 `{cat_obj.name}`" if cat_obj else "미지정 (디데이 추가 시 개별 선택 가능)"

        embed = discord.Embed(
            title="🔔 D-Day 알림 및 기본 카테고리 설정 완료",
            description=(
                f"• **오전 9시 D-Day 알림 채널:** {알림채널.mention}\n"
                f"• **디데이 채널 기본 생성 카테고리:** {cat_name}"
            ),
            color=discord.Color.from_rgb(0, 204, 221)
        )
        await core.safe_send_response(interaction, embed=embed)

    @app_commands.command(name="디데이추가", description="새 D-Day 일정을 추가하고 선택한 카테고리에 디데이 전광판 채널을 생성합니다.")
    @app_commands.autocomplete(날짜=core.date_autocomplete, 시작일=core.date_autocomplete)
    @app_commands.describe(
        이름="일정 이름 (예: 시험, 여행, 기념일)",
        날짜="목표 날짜 (YYYY-MM-DD)",
        카테고리="(선택) 디데이 전광판 음성 채널을 생성할 카테고리를 선택하세요 (미선택 시 기본 카테고리 사용)",
        이모지="(선택) 채널 이름 맨 앞에 붙일 이모지 (기본값: 🌠)",
        시작일="(선택) 은하수 진행률 계산 시작일 (미입력 시 오늘부터 계산)",
        매년반복="(선택) 생일/기념일처럼 매년 반복되는 일정인가요? (기본값: False)",
        채널생성="(선택) 상단 전광판 음성 채널을 함께 생성할까요? (기본값: True)",
        플러스1="(선택) 날짜가 이미 지나간 경우 전용: +1일 계산 적용 (예: 시작 당일을 1일차로 계산, 기본값: False)"
    )
    async def add_dday(
        self,
        interaction: discord.Interaction,
        이름: str,
        날짜: str,
        카테고리: discord.CategoryChannel = None,
        이모지: str = "🌠",
        시작일: str = None,
        매년반복: bool = False,
        채널생성: bool = True,
        플러스1: bool = False,
    ):
        await self._create_or_update_dday(
            interaction,
            이름=이름,
            날짜=날짜,
            카테고리=카테고리,
            이모지=이모지,
            시작일=시작일,
            매년반복=매년반복,
            채널생성=채널생성,
            플러스1=플러스1,
        )

    @app_commands.command(name="전광판설정", description="특정 D-Day의 전광판 채널 이모지, 날짜, 카테고리를 변경하고 즉시 반영합니다.")
    @app_commands.autocomplete(날짜=core.date_autocomplete)
    @app_commands.describe(
        이름="전광판에 표시할 일정 이름",
        날짜="목표 날짜 (YYYY-MM-DD 형식)",
        카테고리="(선택) 전광판 채널을 이동시키거나 새로 만들 카테고리",
        이모지="맨 앞에 붙일 이모지 (기본값: 🌠)",
        플러스1="(선택) 날짜가 이미 지나간 경우 전용: +1일 계산 적용 (기본값: False)"
    )
    async def set_banner(
        self,
        interaction: discord.Interaction,
        이름: str,
        날짜: str,
        카테고리: discord.CategoryChannel = None,
        이모지: str = "🌠",
        플러스1: bool = False,
    ):
        await self._create_or_update_dday(
            interaction,
            이름=이름,
            날짜=날짜,
            카테고리=카테고리,
            이모지=이모지,
            시작일=None,
            매년반복=None,
            채널생성=True,
            플러스1=플러스1,
        )

    @app_commands.command(name="디데이목록", description="등록된 모든 D-Day 일정의 진행 상황을 남은 기간별 색상이 변하는 '은하수 잔디 막대 그래프'로 확인합니다.")
    async def list_dday(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 D-Day 목록은 **서버 내 채널**에서만 조회할 수 있습니다.", ephemeral=True)
            return
        if not interaction.response.is_done():
            await core.safe_defer(interaction)

        data = await asyncio.to_thread(core.load_data)
        view = DDayListBoardView(self.bot, interaction.user, data, guild=interaction.guild)
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        view.message = msg

    @app_commands.command(name="지나간디데이", description="목표일이 지나 추억 보관소로 이동된 지난 D-Day 일정들을 모아봅니다.")
    async def past_dday_cmd(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 지난 D-Day 보관소는 **서버 내 채널**에서만 조회할 수 있습니다.", ephemeral=True)
            return
        if not interaction.response.is_done():
            await core.safe_defer(interaction)

        data = await asyncio.to_thread(core.load_data)
        view = DDayListBoardView(self.bot, interaction.user, data, guild=interaction.guild, initial_filter="past")
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        view.message = msg

    @app_commands.command(name="비밀디데이", description="나만 볼 수 있는 비밀 디데이와 타임캡슐(목표일 오전 9시 DM 발송)을 관리합니다.")
    @app_commands.autocomplete(이름=core.secret_dday_name_autocomplete, 날짜=core.date_autocomplete)
    @app_commands.describe(
        동작="(선택) 미선택 시 버튼과 모달로 조작 가능한 비밀 디데이 보드를 엽니다.",
        이름="(추가/삭제 시) 비밀 디데이 일정 이름",
        날짜="(추가 시) 목표 날짜 (YYYY-MM-DD 형식)",
        타임캡슐메시지="(추가 시) D-Day 당일 오전 9시 개인 DM으로 함께 받을 나만의 메시지",
        플러스1="(추가 시·선택) 날짜가 이미 지나간 경우 전용: +1일 계산 적용 (기본값: False)"
    )
    @app_commands.choices(동작=[
        app_commands.Choice(name="🧭 비밀 디데이 인터랙티브 보드 열기", value="hub"),
        app_commands.Choice(name="➕ 비밀 디데이 & 타임캡슐 추가/수정", value="add"),
        app_commands.Choice(name="📋 내 비밀 디데이 목록 확인", value="list"),
        app_commands.Choice(name="🗑️ 내 비밀 디데이 삭제", value="delete")
    ])
    async def secret_dday_cmd(
        self,
        interaction: discord.Interaction,
        동작: app_commands.Choice[str] = None,
        이름: str = None,
        날짜: str = None,
        타임캡슐메시지: str = None,
        플러스1: bool = False,
    ):
        await core.safe_defer(interaction, ephemeral=True)
        u_key = str(interaction.user.id)
        u_disp = interaction.user.display_name
        mode = 동작.value if 동작 else ("add" if (이름 and 날짜) else "hub")

        if mode in ("hub", "list") or (mode == "add" and (not 이름 or not 날짜)):
            data = await asyncio.to_thread(core.load_data)
            profile = core.ensure_user_profile(data, u_key, u_disp)
            s_ddays = core.ensure_dict_path(profile, "secret_ddays")
            hub_view = SecretDDayHubView(interaction.user, s_ddays)
            if mode == "add":
                await core.send_v2(interaction.followup, "ℹ️ 아래 **`[➕ 비밀 디데이 & 타임캡슐 추가]`** 버튼을 눌러 간편하게 등록해 보세요!",
                    embed=hub_view.build_embed(),
                    view=hub_view,
                    ephemeral=True, wait=True)
            else:
                await core.send_v2(interaction.followup, embed=hub_view.build_embed(), view=hub_view, ephemeral=True, wait=True)
            return

        if mode == "add":
            try:
                datetime.datetime.strptime(날짜, "%Y-%m-%d")
            except ValueError:
                await interaction.followup.send("❌ 날짜 형식은 `YYYY-MM-DD`로 입력해 주세요.", ephemeral=True)
                return

            today_str = core.get_today_str()

            def _add_secret_cmd() -> dict:
                with core._DATA_LOCK:
                    data = core.load_data()
                    profile = core.ensure_user_profile(data, u_key, u_disp)
                    s_ddays = core.ensure_dict_path(profile, "secret_ddays")
                    s_ddays[이름] = {
                        "date": 날짜,
                        "memo": 타임캡슐메시지 or "",
                        "start_date": today_str,
                        "plus_one": bool(플러스1),
                        "notified_date": ""
                    }
                    core.save_data(data)
                    return {k: dict(v) for k, v in s_ddays.items() if isinstance(v, dict)}

            s_ddays = await asyncio.to_thread(_add_secret_cmd)
            hub_view = SecretDDayHubView(interaction.user, s_ddays)
            await core.send_v2(interaction.followup, embed=hub_view.build_embed(), view=hub_view, ephemeral=True, wait=True)

        elif mode == "delete":
            def _del_secret_cmd() -> tuple[bool, dict]:
                with core._DATA_LOCK:
                    data = core.load_data()
                    profile = core.ensure_user_profile(data, u_key, u_disp)
                    s_ddays = core.ensure_dict_path(profile, "secret_ddays")
                    if not 이름 or 이름 not in s_ddays:
                        return False, {k: dict(v) for k, v in s_ddays.items() if isinstance(v, dict)}
                    del s_ddays[이름]
                    core.save_data(data)
                    return True, {k: dict(v) for k, v in s_ddays.items() if isinstance(v, dict)}

            removed, s_ddays = await asyncio.to_thread(_del_secret_cmd)
            hub_view = SecretDDayHubView(interaction.user, s_ddays)
            if not removed:
                await core.send_v2(interaction.followup, "ℹ️ 아래 드롭다운에서 삭제할 비밀 디데이를 선택해 주세요.", embed=hub_view.build_embed(), view=hub_view, ephemeral=True, wait=True)
                return
            await core.send_v2(interaction.followup, f"🗑️ 비밀 디데이 **`{이름}`** 일정이 삭제되었습니다.", embed=hub_view.build_embed(), view=hub_view, ephemeral=True, wait=True)

    @app_commands.command(name="디데이삭제", description="드롭다운 메뉴에서 일정을 선택해 삭제합니다. (생성된 디데이 채널도 함께 삭제됩니다)")
    async def delete_dday(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 디데이 삭제는 **서버 내 채널**에서만 실행할 수 있습니다.", ephemeral=True)
            return
        is_owner = bool(core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID)
        if (not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.administrator) and not is_owner:
            await core.safe_send_response(interaction, "❌ 디데이 일정 삭제는 **서버 관리자**만 실행할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        ddays = _filter_guild_ddays(data.get("ddays"), interaction.guild)
        if not ddays:
            await core.safe_send_response(interaction, content="📭 이 서버에 삭제할 일정이 없습니다.", ephemeral=True)
            return
        view = DDayDeleteView(ddays, self.bot, guild=interaction.guild)
        await core.safe_send_response(interaction, content="아래 메뉴에서 이 서버의 삭제할 일정을 선택해 주세요. (연결된 전광판 채널도 자동으로 삭제됩니다)", view=view, ephemeral=True)

    @app_commands.command(name="파트너", description="연인·친구와 파트너를 맺어 공동 D-Day와 우리만의 공유 음악 보관함을 함께 사용합니다.")
    @app_commands.autocomplete(날짜=core.date_autocomplete)
    @app_commands.describe(
        동작="(선택) 미선택 시 파트너 스페이스 보드(또는 파트너 신청 안내)를 엽니다.",
        유저="(파트너 신청 시) 파트너를 맺을 디스코드 유저를 선택하세요.",
        이름="(공동 디데이 추가/삭제 시) 공동 D-Day 일정 이름",
        날짜="(공동 디데이 추가 시) 목표 날짜 (YYYY-MM-DD 형식)",
        플러스1="(공동 디데이 추가 시·선택) 날짜가 이미 지나간 경우 전용: +1일 계산 적용 (기본값: False)"
    )
    @app_commands.choices(동작=[
        app_commands.Choice(name="💑 파트너 스페이스 보드 열기", value="info"),
        app_commands.Choice(name="💌 파트너 신청하기", value="request"),
        app_commands.Choice(name="➕ 파트너 공동 D-Day 추가", value="add_dday"),
        app_commands.Choice(name="🗑️ 파트너 공동 D-Day 삭제", value="del_dday"),
        app_commands.Choice(name="🎵 우리만의 공유 음악 보관함 열기", value="music"),
        app_commands.Choice(name="💔 파트너 해제하기", value="break")
    ])
    async def partner_cmd(
        self,
        interaction: discord.Interaction,
        동작: app_commands.Choice[str] = None,
        유저: discord.User = None,
        이름: str = None,
        날짜: str = None,
        플러스1: bool = False,
    ):
        if not interaction.response.is_done():
            is_public_mode = (동작 and 동작.value in ("request", "music")) or (not 동작 and 유저 is not None)
            await core.safe_defer(interaction, ephemeral=not is_public_mode)

        u_key = str(interaction.user.id)
        data = await asyncio.to_thread(core.load_data)
        profile = core.ensure_user_profile(data, u_key, interaction.user.display_name)
        current_partner_id = profile.get("partner_id")

        if 동작:
            mode = 동작.value
        elif 유저 and not current_partner_id:
            mode = "request"
        elif 이름 and 날짜 and current_partner_id:
            mode = "add_dday"
        else:
            mode = "info"

        if mode == "request":
            if not 유저 or 유저.bot or 유저.id == interaction.user.id:
                await core.safe_send_response(interaction, content="❌ 파트너를 신청할 올바른 유저를 `유저` 옵션에 지정해 주세요.", ephemeral=True)
                return
            if current_partner_id:
                await core.safe_send_response(interaction, content=f"❌ 이미 <@{current_partner_id}>님과 파트너 상태입니다. 먼저 해제 후 신청해 주세요.", ephemeral=True)
                return

            target_partner_id = core.safe_get_dict(data, "user_profiles", str(유저.id)).get("partner_id")
            if target_partner_id:
                await core.safe_send_response(interaction, content="❌ 상대방이 이미 다른 유저와 파트너 상태입니다.", ephemeral=True)
                return

            embed = discord.Embed(
                title="💌 파트너(짝꿍) 신청 도착!",
                description=(
                    f"{유저.mention}님! {interaction.user.mention}님이 **파트너**를 신청했습니다.\n"
                    "수락하시면 두 분만의 **비공개 공동 D-Day**, **공유 음악 보관함**, **파트너 카드 선물(50 크리스탈)** 기능을 사용할 수 있습니다!"
                ),
                color=discord.Color.from_rgb(255, 105, 180)
            )
            await core.safe_send_response(interaction, content=유저.mention, embed=embed, view=PartnerAcceptView(interaction.user, 유저))

        elif mode == "info":
            if not current_partner_id:
                await core.safe_send_response(
                    interaction,
                    content="📭 현재 맺어진 파트너가 없습니다.\n`/설정` (`👤 개인` ➔ `💑 파트너 스튜디오`)에서 파트너를 맺어보세요!",
                    ephemeral=True
                )
                return
            hub_view = PartnerHubView(interaction.user, current_partner_id, data)
            await core.safe_send_response(interaction, embed=hub_view.build_embed(), view=hub_view, ephemeral=True)

        elif mode == "add_dday":
            if not current_partner_id:
                await core.safe_send_response(interaction, content="❌ 먼저 파트너를 맺어야 공동 D-Day를 등록할 수 있습니다.", ephemeral=True)
                return
            if not 이름 or not 날짜:
                hub_view = PartnerHubView(interaction.user, current_partner_id, data)
                await core.safe_send_response(
                    interaction,
                    content="ℹ️ 아래 **`[➕ 공동 D-Day 추가]`** 버튼을 눌러 간편하게 등록해 보세요!",
                    embed=hub_view.build_embed(),
                    view=hub_view,
                    ephemeral=True
                )
                return
            try:
                datetime.datetime.strptime(날짜, "%Y-%m-%d")
            except ValueError:
                await core.safe_send_response(interaction, content="❌ 날짜 형식은 `YYYY-MM-DD`로 입력해 주세요.", ephemeral=True)
                return

            def _add_partner_dday(fresh: dict):
                prof = core.ensure_user_profile(fresh, u_key, interaction.user.display_name)
                pid = prof.get("partner_id")
                if not pid:
                    return core.skip_save((False, "❌ 먼저 파트너를 맺어야 공동 D-Day를 등록할 수 있습니다."))
                pair_key = core.get_partner_pair_key(u_key, pid)
                partners_map = core.ensure_dict_path(fresh, "partners")
                pair_obj = core.ensure_dict_path(partners_map, pair_key)
                if "since" not in pair_obj:
                    pair_obj["since"] = core.get_today_str()
                p_ddays_map = core.ensure_dict_path(pair_obj, "ddays")

                today_str = core.get_today_str()
                p_ddays_map[이름] = {
                    "date": 날짜,
                    "start_date": today_str,
                    "plus_one": bool(플러스1),
                    "notified_date": ""
                }
                return True, (pid, fresh)

            ok, res_val = await core.async_mutate_data(_add_partner_dday)
            if not ok:
                await core.safe_send_response(interaction, content=res_val, ephemeral=True)
                return
            pid, fresh_data = res_val
            hub_view = PartnerHubView(interaction.user, pid, fresh_data)
            await core.safe_send_response(interaction, embed=hub_view.build_embed(), view=hub_view, ephemeral=True)

        elif mode == "del_dday":
            if not current_partner_id:
                await core.safe_send_response(interaction, content="❌ 연결된 파트너가 없습니다.", ephemeral=True)
                return
            if not 이름:
                hub_view = PartnerHubView(interaction.user, current_partner_id, data)
                await core.safe_send_response(interaction, content="ℹ️ 아래 드롭다운에서 삭제할 공동 D-Day를 선택해 주세요.", embed=hub_view.build_embed(), view=hub_view, ephemeral=True)
                return

            def _del_partner_dday(fresh: dict):
                prof = core.ensure_user_profile(fresh, u_key, interaction.user.display_name)
                pid = prof.get("partner_id")
                if not pid:
                    return core.skip_save(("no_partner", None, fresh))
                pair_key = core.get_partner_pair_key(u_key, pid)
                p_ddays = core.safe_get_dict(fresh, "partners", pair_key, "ddays")
                if 이름 not in p_ddays:
                    return core.skip_save(("not_found", pid, fresh))
                del p_ddays[이름]
                return "ok", pid, fresh

            status, pid, fresh_data = await core.async_mutate_data(_del_partner_dday)
            if status == "no_partner":
                await core.safe_send_response(interaction, content="❌ 연결된 파트너가 없습니다.", ephemeral=True)
                return
            hub_view = PartnerHubView(interaction.user, pid, fresh_data)
            if status == "not_found":
                await core.safe_send_response(interaction, content="ℹ️ 아래 드롭다운에서 삭제할 공동 D-Day를 선택해 주세요.", embed=hub_view.build_embed(), view=hub_view, ephemeral=True)
                return
            await core.safe_send_response(interaction, content=f"🗑️ 공동 D-Day **`{이름}`** 일정이 삭제되었습니다.", embed=hub_view.build_embed(), view=hub_view, ephemeral=True)

        elif mode == "music":
            if not current_partner_id:
                await core.safe_send_response(interaction, content="❌ 먼저 파트너를 맺어야 공유 음악 보관함을 열 수 있습니다.", ephemeral=True)
                return

            my_music_raw = core.safe_get_dict(data, "user_profiles", u_key).get("liked_music")
            partner_music_raw = core.safe_get_dict(data, "user_profiles", str(current_partner_id)).get("liked_music")
            my_music = [m for m in (my_music_raw or []) if isinstance(m, dict)] if isinstance(my_music_raw, list) else []
            partner_music = [m for m in (partner_music_raw or []) if isinstance(m, dict)] if isinstance(partner_music_raw, list) else []

            seen_urls = set()
            shared_list = []
            for m in (my_music + partner_music):
                u = m.get("url")
                if u and u not in seen_urls:
                    seen_urls.add(u)
                    shared_list.append(m)

            view = MusicLibraryPaginationView("💑 우리만의 공유 음악 보관함", shared_list, items_per_page=5)
            await core.safe_send_response(interaction, embed=view.build_embed(), view=view)

        elif mode == "break":
            if not current_partner_id:
                await core.safe_send_response(interaction, content="❌ 현재 연결된 파트너가 없습니다.", ephemeral=True)
                return

            def _break_partner(fresh: dict):
                u_profiles = core.ensure_dict_path(fresh, "user_profiles")
                my_prof = core.ensure_dict_path(u_profiles, u_key)
                pid = my_prof.get("partner_id") or current_partner_id
                if not pid:
                    return core.skip_save(None)
                my_prof["partner_id"] = None
                if isinstance(u_profiles.get(str(pid)), dict):
                    u_profiles[str(pid)]["partner_id"] = None
                return pid

            broken_pid = await core.async_mutate_data(_break_partner)
            if not broken_pid:
                await core.safe_send_response(interaction, content="❌ 현재 연결된 파트너가 없습니다.", ephemeral=True)
                return
            await core.safe_send_response(interaction, content=f"💔 <@{broken_pid}>님과의 파트너 관계가 해제되었습니다.", ephemeral=True)

    @app_commands.command(name="집중모드", description="뽀모도로 스터디 타이머(집중 시 음성채널 자동 음소거, 휴식 시 해제 및 힐링 곡 추천)를 실행합니다.")
    @app_commands.describe(
        동작="집중모드 타이머 시작 또는 중지를 선택하세요.",
        집중시간="(선택) 집중할 시간(분 단위, 기본값: 25분)",
        휴식시간="(선택) 휴식할 시간(분 단위, 기본값: 5분)",
        세트수="(선택) 반복할 세트 횟수 (기본값: 1세트)",
        음성채널="(선택) 자동 음소거를 적용할 음성 채널 (미선택 시 현재 접속 중인 음성 채널 자동 인식)"
    )
    @app_commands.choices(동작=[
        app_commands.Choice(name="🔥 집중모드 시작", value="start"),
        app_commands.Choice(name="⏹️ 집중모드 중지 (음소거 즉시 해제)", value="stop")
    ])
    async def pomodoro_cmd(
        self,
        interaction: discord.Interaction,
        동작: app_commands.Choice[str],
        집중시간: int = 25,
        휴식시간: int = 5,
        세트수: int = 1,
        음성채널: discord.VoiceChannel = None
    ):
        key = (interaction.guild_id or 0, interaction.user.id)

        if 동작.value == "stop":
            task_info = core.ACTIVE_POMODORO_TASKS.pop(key, None)
            if not task_info:
                await core.safe_send_response(interaction, "ℹ️ 현재 실행 중인 집중모드 타이머가 없습니다.", ephemeral=True)
                return
            task_info["task"].cancel()
            muted_ids = set(task_info.get("muted_member_ids", set()))
            guild = interaction.guild
            if guild:
                for m_id in muted_ids:
                    member = guild.get_member(m_id)
                    if member:
                        try:
                            await member.edit(mute=False, reason="집중모드 수동 중지")
                        except Exception:
                            pass
            await core.safe_send_response(interaction, "⏹️ **집중모드 타이머가 중지되었으며 음성 채널 음소거가 해제되었습니다!**")
            return

        if key in core.ACTIVE_POMODORO_TASKS:
            await core.safe_send_response(interaction, "⚠️ 이미 실행 중인 집중모드가 있습니다. 먼저 `중지`를 선택해 종료해 주세요.", ephemeral=True)
            return

        집중시간 = max(1, min(180, 집중시간))
        휴식시간 = max(1, min(60, 휴식시간))
        세트수 = max(1, min(10, 세트수))

        target_vc = 음성채널
        if not target_vc and isinstance(interaction.user, discord.Member) and interaction.user.voice:
            target_vc = interaction.user.voice.channel

        vc_label = f"🔊 `{target_vc.name}` (집중 시간 자동 음소거 적용)" if target_vc else "미지정 (텍스트 알림 및 휴식 음악 추천만 진행)"

        embed = discord.Embed(
            title="🍅 뽀모도로 집중모드 스터디 타이머 시작!",
            description=(
                f"• **신청자:** {interaction.user.mention}\n"
                f"• **구성:** 집중 `{집중시간}분` / 휴식 `{휴식시간}분` (총 `{세트수}세트`)\n"
                f"• **연동 음성 채널:** {vc_label}\n"
                f"└ 🌠🌑🌑🌑🌑🌑🌑🌑🌑🌑 **0% (집중 시작!)**"
            ),
            color=discord.Color.red(),
            timestamp=datetime.datetime.now(core.KST)
        )
        await core.safe_send_response(interaction, embed=embed)

        muted_member_ids: set[int] = set()
        can_mute_others = bool(
            isinstance(interaction.user, discord.Member)
            and (interaction.user.guild_permissions.administrator or interaction.user.guild_permissions.mute_members)
        )

        async def run_pomodoro_cycle():
            try:
                for cycle in range(1, 세트수 + 1):
                    muted_count = 0
                    if target_vc:
                        for member in target_vc.members:
                            if not member.bot and (can_mute_others or member.id == interaction.user.id):
                                try:
                                    await member.edit(mute=True, reason=f"뽀모도로 집중모드 {cycle}세트 시작")
                                    muted_member_ids.add(member.id)
                                    muted_count += 1
                                except Exception:
                                    pass

                    if cycle > 1 and interaction.channel:
                        start_embed = discord.Embed(
                            title=f"🔥 집중모드 {cycle}/{세트수}세트 시작! ({집중시간}분)",
                            description=(
                                f"{interaction.user.mention}님, 다시 집중할 시간입니다!\n"
                                f"• **음성 채널 자동 음소거:** `{muted_count}명 적용됨`\n"
                                f"└ 🌠🌑🌑🌑🌑🌑🌑🌑🌑🌑 **0%**"
                            ),
                            color=discord.Color.red(),
                            timestamp=datetime.datetime.now(core.KST)
                        )
                        try:
                            await core.send_v2(interaction.channel, embed=start_embed)
                        except Exception:
                            pass

                    await asyncio.sleep(집중시간 * 60)

                    guild = interaction.guild
                    if guild:
                        for m_id in list(muted_member_ids):
                            member = guild.get_member(m_id)
                            if member:
                                try:
                                    await member.edit(mute=False, reason=f"뽀모도로 휴식 시간 ({cycle}세트 완료)")
                                except Exception:
                                    pass
                    muted_member_ids.clear()

                    break_prefs = {"platform": "all", "genre": "lofi chill piano", "artist": None, "playlist_url": None}
                    track_info, _ = await core.get_recommended_music(break_prefs)

                    break_msg = (
                        f"🔔 **딩동댕! {interaction.user.mention}님, {cycle}/{세트수}세트 집중 시간({집중시간}분)이 끝났습니다!**\n"
                        f"✨✨✨✨✨✨✨✨✨✨ **100% 완료!** 이제 `{휴식시간}분` 동안 편하게 휴식하세요. (음성 채널 음소거 해제 완료)"
                    )

                    if interaction.channel:
                        try:
                            if track_info:
                                m_embed, m_view = self.bot.build_music_embed_and_view(
                                    track_info,
                                    break_prefs,
                                    custom_title=f"휴식 시간 힐링 추천 음악 ({cycle}세트 완료)"
                                )
                                await core.send_v2(interaction.channel, content=break_msg, embed=m_embed, view=m_view)
                            else:
                                await core.send_v2(interaction.channel, content=break_msg)
                        except Exception:
                            pass

                    if cycle < 세트수:
                        await asyncio.sleep(휴식시간 * 60)

                if interaction.channel:
                    finish_embed = discord.Embed(
                        title="🎉 뽀모도로 집중모드 전 세트 완주 성공!",
                        description=f"{interaction.user.mention}님, 목표하신 **`{세트수}세트`** 집중 스터디를 모두 마쳤습니다! 수고 많으셨어요! 👏",
                        color=discord.Color.from_rgb(0, 204, 221),
                        timestamp=datetime.datetime.now(core.KST)
                    )
                    try:
                        await core.send_v2(interaction.channel, embed=finish_embed)
                    except Exception:
                        pass
            except asyncio.CancelledError:
                pass
            finally:
                core.ACTIVE_POMODORO_TASKS.pop(key, None)
                guild = interaction.guild
                if guild and muted_member_ids:
                    for m_id in list(muted_member_ids):
                        member = guild.get_member(m_id)
                        if member:
                            try:
                                await member.edit(mute=False, reason="뽀모도로 종료")
                            except Exception:
                                pass
                    muted_member_ids.clear()

        task = core.spawn_background_task(run_pomodoro_cycle(), name=f"pomodoro:{key}")
        core.ACTIVE_POMODORO_TASKS[key] = {"task": task, "voice_channel": target_vc, "muted_member_ids": muted_member_ids}

    @app_commands.command(
        name="하드코어스터디",
        description="자격증 시험/AI 코딩 전용: 50분 집중/10분 휴식 음성 안내 사이클 및 은하수 보라잔디(🟪)와 대량 크리스탈 획득"
    )
    @app_commands.describe(
        동작="하드코어 스터디 타이머 시작, 중지, 또는 현재 진행 현황을 선택하세요.",
        목표="(선택) 공부할 자격증 시험 과목이나 코딩 작업 내용 (기본값: 정보처리기능사 실기 / AI 코딩)",
        목표시간="(선택) 목표 스터디 시간 (기본값: 100분 / 2세트)",
        음성채널="(선택) 음성 안내를 진행할 음성 채널 (미선택 시 현재 접속 중인 음성 채널 자동 감지)",
        음성안내="(선택) 봇이 음성 채널에 직접 입장하여 음성(TTS)으로 시작/휴식을 안내할지 여부 (기본: 예)",
        자동음소거="(선택) 50분 집중 시간 동안 음성 채널 참가자 마이크를 자동 음소거할지 여부 (기본: 예)"
    )
    @app_commands.choices(동작=[
        app_commands.Choice(name="🔥 하드코어 스터디 시작", value="start"),
        app_commands.Choice(name="⏹️ 스터디 중지 (음소거 즉시 해제)", value="stop"),
        app_commands.Choice(name="📊 나의 하드코어 스터디 현황 및 보라잔디 조회", value="status")
    ])
    @app_commands.choices(목표시간=[
        app_commands.Choice(name="⚡ 50분 (1세트 / 집중 50분 + 휴식 10분) — 보상 💎 250개", value=50),
        app_commands.Choice(name="🔥 100분 (2세트 / 집중 100분 + 휴식 20분) [추천] — 보상 💎 500개", value=100),
        app_commands.Choice(name="🚀 150분 (3세트 / 집중 150분 + 휴식 30분) — 보상 💎 750개", value=150),
        app_commands.Choice(name="👑 200분 (4세트 / 집중 200분 + 휴식 40분) — 보상 💎 900개 (일일 상한)", value=200),
        app_commands.Choice(name="🏆 250분 (5세트 / 집중 250분 + 휴식 50분) — 보상 💎 900개 (일일 상한)", value=250),
    ])
    async def hardcore_study_cmd(
        self,
        interaction: discord.Interaction,
        동작: app_commands.Choice[str],
        목표: str = "정보처리기능사 실기 / AI 코딩",
        목표시간: int = 100,
        음성채널: discord.VoiceChannel = None,
        음성안내: bool = True,
        자동음소거: bool = True
    ):
        key = (interaction.guild_id or 0, interaction.user.id)

        # 1. 현황 조회
        if 동작.value == "status":
            data = await asyncio.to_thread(core.load_data)
            u_key = str(interaction.user.id)
            profile = core.ensure_user_profile(data, u_key, interaction.user.display_name)
            stats = profile.setdefault("hardcore_study_stats", {"total_mins": 0, "total_sets": 0, "completed_days": 0})
            grass_bar, grass_details = core.get_todo_galaxy_grass(profile)

            task_info = core.ACTIVE_HARDCORE_STUDY_TASKS.get(key)
            status_desc = "현재 실행 중인 하드코어 스터디가 없습니다."
            if task_info:
                st = task_info.get("start_time", datetime.datetime.now(core.KST))
                elapsed_min = int((datetime.datetime.now(core.KST) - st).total_seconds() // 60)
                status_desc = (
                    f"🔥 **현재 스터디 진행 중!**\n"
                    f"• **진행 세트:** `{task_info.get('current_set', 1)}/{task_info.get('num_sets', 2)}세트`\n"
                    f"• **스터디 과목:** `{task_info.get('topic', '스터디')}`\n"
                    f"• **경과 시간:** 약 `{elapsed_min}분 경과`\n"
                    f"• **연동 채널:** `{getattr(task_info.get('voice_channel'), 'name', '미지정')}`"
                )

            embed = discord.Embed(
                title=f"📊 {interaction.user.display_name}님의 하드코어 스터디 & 은하수 보라잔디(🟪) 현황",
                description=status_desc,
                color=discord.Color.purple(),
                timestamp=datetime.datetime.now(core.KST)
            )
            embed.add_field(
                name="👑 하드코어 스터디 누적 완주 업적",
                value=(
                    f"• 🟪 **완주 일수:** 총 **`{stats.get('completed_days', 0):,}일`**\n"
                    f"• ⏱️ **누적 집중 시간:** 총 **`{stats.get('total_mins', 0):,}분`** (`{stats.get('total_sets', 0):,}세트`)\n"
                    f"• 💎 **현재 보유 크리스탈:** **`{profile.get('crystals', 0):,}개`**"
                ),
                inline=False
            )
            embed.add_field(
                name="🌱 최근 7일 은하수 잔디 (🟪: 하드코어 완주 · 🌌: 100% · 🌠: 진행중 · 🌑: 미달성)",
                value=f"{grass_bar}\n\n{grass_details}",
                inline=False
            )
            embed.set_footer(text="50분 집중 / 10분 휴식 완주 시 일일 잔디가 🟪(보라색)으로 기록되며 대량 크리스탈이 지급됩니다!")
            await core.safe_send_response(interaction, embed=embed)
            return

        # 2. 중지
        if 동작.value == "stop":
            task_info = core.ACTIVE_HARDCORE_STUDY_TASKS.pop(key, None)
            if not task_info:
                await core.safe_send_response(interaction, "ℹ️ 현재 실행 중인 하드코어 스터디 타이머가 없습니다.", ephemeral=True)
                return

            task_info["task"].cancel()
            muted_ids = set(task_info.get("muted_member_ids", set()))
            guild = interaction.guild
            if guild:
                for m_id in muted_ids:
                    member = guild.get_member(m_id)
                    if member:
                        try:
                            await member.edit(mute=False, reason="하드코어 스터디 수동 중지")
                        except Exception:
                            pass

            vc = task_info.get("voice_client")
            if vc and vc.is_connected():
                try:
                    await vc.disconnect()
                except Exception:
                    pass

            await core.safe_send_response(interaction, "⏹️ **하드코어 스터디가 중지되었으며 음성 채널 음소거가 해제되었습니다.**")
            return

        # 3. 시작
        if key in core.ACTIVE_HARDCORE_STUDY_TASKS or key in core.ACTIVE_POMODORO_TASKS:
            await core.safe_send_response(interaction, "⚠️ 이미 실행 중인 집중/스터디 모드가 있습니다. 먼저 `중지`를 선택해 종료해 주세요.", ephemeral=True)
            return

        target_vc = 음성채널
        if not target_vc and isinstance(interaction.user, discord.Member) and interaction.user.voice:
            target_vc = interaction.user.voice.channel

        num_sets = max(1, min(10, 목표시간 // 50))
        actual_study_mins = num_sets * 50
        reward_crystals = min(900, num_sets * 250)

        vc_status_str = f"🔊 `{target_vc.name}` (음성 안내 On · 자동 음소거 적용)" if target_vc else "미지정 (텍스트 알림 및 힐링 음악 안내)"

        embed = discord.Embed(
            title="🔥 [하드코어 스터디] 50분 집중 / 10분 휴식 사이클 시작!",
            description=(
                f"• 👤 **도전자:** {interaction.user.mention}\n"
                f"• 🎯 **스터디 목표:** `{목표}`\n"
                f"• ⏱️ **목표 시간:** 총 `{actual_study_mins}분` (`{num_sets}세트`)\n"
                f"• 🔊 **연동 음성 채널:** {vc_status_str}\n"
                f"• 🎁 **완주 보상:** 일일 은하수 **`🟪 보라색 잔디`** 심기 + 크리스탈 **`💎 +{reward_crystals:,}개`** (일일 최대 900💎)\n\n"
                f"└ 🟪🌑🌑🌑🌑🌑🌑🌑🌑🌑 **0% (1세트 50분 집중 시작!)**"
            ),
            color=discord.Color.purple(),
            timestamp=datetime.datetime.now(core.KST)
        )
        await core.safe_send_response(interaction, embed=embed)

        # 음성 연결 준비 (음악 재생 중인 세션 하이재킹 방지)
        voice_client = None
        if 음성안내 and target_vc and interaction.guild:
            try:
                vc_existing = interaction.guild.voice_client
                if vc_existing and vc_existing.is_connected():
                    if vc_existing.is_playing() or vc_existing.is_paused():
                        voice_client = None
                    else:
                        if vc_existing.channel != target_vc:
                            await vc_existing.move_to(target_vc)
                        voice_client = vc_existing
                else:
                    voice_client = await target_vc.connect(timeout=10.0, self_deaf=False, self_mute=False)
            except Exception as vc_err:
                print(f"⚠️ [하드코어 스터디 음성 연결 예외] {vc_err}", flush=True)

        muted_member_ids: set[int] = set()
        can_mute_others = bool(
            isinstance(interaction.user, discord.Member)
            and (interaction.user.guild_permissions.administrator or interaction.user.guild_permissions.mute_members)
        )

        info_dict = {
            "voice_channel": target_vc,
            "voice_client": voice_client,
            "start_time": datetime.datetime.now(core.KST),
            "num_sets": num_sets,
            "current_set": 1,
            "topic": 목표,
            "reward_crystals": reward_crystals,
            "muted_member_ids": muted_member_ids
        }

        async def run_hardcore_cycle():
            try:
                for cycle in range(1, num_sets + 1):
                    info_dict["current_set"] = cycle
                    muted_count = 0
                    if target_vc and 자동음소거:
                        for member in target_vc.members:
                            if not member.bot and (can_mute_others or member.id == interaction.user.id):
                                try:
                                    await member.edit(mute=True, reason=f"하드코어 스터디 {cycle}세트 집중 시작")
                                    muted_member_ids.add(member.id)
                                    muted_count += 1
                                except Exception:
                                    pass

                    # 1) 집중 시작 음성 안내 및 메시지
                    if voice_client and voice_client.is_connected() and 음성안내:
                        tts_text = f"하드코어 스터디 {cycle}세트 집중 시간을 시작합니다. 목표는 {목표}입니다. 50분 동안 집중해 주세요."
                        await core.play_tts_voice_alert(voice_client, tts_text)

                    if cycle > 1 and interaction.channel:
                        cycle_embed = discord.Embed(
                            title=f"🔥 [하드코어 스터디] {cycle}/{num_sets}세트 집중 시작! (50분)",
                            description=(
                                f"{interaction.user.mention}님, 다시 집중할 시간입니다!\n"
                                f"• 🎯 **목표:** `{목표}`\n"
                                f"• 🔇 **음성 자동 음소거:** `{muted_count}명 적용`\n"
                                f"└ 🟪🌑🌑🌑🌑🌑🌑🌑🌑🌑 **0%**"
                            ),
                            color=discord.Color.purple(),
                            timestamp=datetime.datetime.now(core.KST)
                        )
                        try:
                            await core.send_v2(interaction.channel, embed=cycle_embed)
                        except Exception:
                            pass

                    # 50분 집중 대기 (50 * 60초)
                    await asyncio.sleep(50 * 60)

                    # 2) 50분 집중 완료 및 10분 휴식 시작
                    unmuted_count = 0
                    if target_vc and 자동음소거:
                        guild = interaction.guild
                        if guild:
                            for m_id in list(muted_member_ids):
                                member = guild.get_member(m_id)
                                if member:
                                    try:
                                        await member.edit(mute=False, reason=f"하드코어 스터디 {cycle}세트 완료 휴식")
                                        unmuted_count += 1
                                    except Exception:
                                        pass
                        muted_member_ids.clear()

                    if voice_client and voice_client.is_connected() and 음성안내:
                        tts_break_text = "딩동댕! 50분 집중 시간이 끝났습니다. 음소거가 해제되었으니 10분간 편안하게 휴식을 취하세요."
                        await core.play_tts_voice_alert(voice_client, tts_break_text)

                    break_prefs = {"platform": "all", "genre": "lofi chill piano study", "artist": None, "playlist_url": None}
                    track_info, _ = await core.get_recommended_music(break_prefs)

                    unmute_note = f"음성 채널 음소거 해제 완료 ({unmuted_count}명) ☕" if unmuted_count > 0 else "음성 채널 음소거 해제 완료 ☕"
                    break_content = (
                        f"🔔 **딩동댕! {interaction.user.mention}님, {cycle}/{num_sets}세트 50분 집중이 끝났습니다!**\n"
                        f"✨✨✨✨✨✨✨✨✨✨ **100% 완료!** 이제 `10분` 동안 편안히 휴식하세요. ({unmute_note})"
                    )

                    if interaction.channel:
                        try:
                            if track_info and hasattr(self.bot, "build_music_embed_and_view"):
                                m_embed, m_view = self.bot.build_music_embed_and_view(
                                    track_info,
                                    break_prefs,
                                    custom_title=f"하드코어 스터디 휴식 힐링 음악 ({cycle}세트 완료)"
                                )
                                await core.send_v2(interaction.channel, content=break_content, embed=m_embed, view=m_view)
                            else:
                                await core.send_v2(interaction.channel, content=break_content)
                        except Exception:
                            pass

                    # 휴식 10분 대기 (마지막 세트 제외)
                    if cycle < num_sets:
                        await asyncio.sleep(10 * 60)

                # 3) 전 세트 완주 성공 처리!
                # 데이터베이스 업데이트: 은하수 보라잔디(🟪) 기록 + 일일 상한(900💎) 내 크리스탈 지급
                u_key = str(interaction.user.id)
                u_disp = interaction.user.display_name
                today_str = core.get_today_str()
                hardcore_daily_cap = 900

                def _record_hardcore_study():
                    with core._DATA_LOCK:
                        data = core.load_data()
                        profile = core.ensure_user_profile(data, u_key, u_disp)
                        todo = core.ensure_user_todo_today(profile)
                        history = core.ensure_dict_path(todo, "history")

                        today_rec = core.ensure_dict_path(history, today_str)
                        today_rec.setdefault("done", 0)
                        today_rec.setdefault("total", 0)
                        today_rec["hardcore_completed"] = True
                        today_rec["hardcore_mins"] = today_rec.get("hardcore_mins", 0) + actual_study_mins
                        today_rec["hardcore_topic"] = 목표

                        hc_log = profile.setdefault("hardcore_reward_log", {})
                        if hc_log.get("date") != today_str:
                            hc_log["date"] = today_str
                            hc_log["crystals"] = 0
                        used_today = int(hc_log.get("crystals", 0) or 0)
                        remaining_cap = max(0, hardcore_daily_cap - used_today)
                        actual_reward = min(reward_crystals, remaining_cap)
                        hc_log["crystals"] = used_today + actual_reward

                        profile["crystals"] = profile.get("crystals", 0) + actual_reward
                        stats = core.ensure_dict_path(profile, "hardcore_study_stats")
                        stats["total_mins"] = stats.get("total_mins", 0) + actual_study_mins
                        stats["total_sets"] = stats.get("total_sets", 0) + num_sets
                        stats["completed_days"] = stats.get("completed_days", 0) + 1

                        core.save_data(data)
                        return profile, actual_reward, hc_log["crystals"]

                profile, actual_reward, daily_used = await asyncio.to_thread(_record_hardcore_study)

                if voice_client and voice_client.is_connected() and 음성안내:
                    if actual_reward > 0:
                        tts_done_text = f"축하합니다! 목표하신 하드코어 스터디를 전 세트 완주하셨습니다! 일일 은하수 잔디에 보라색 스터디 잔디가 심어졌고, {actual_reward} 크리스탈이 지급되었습니다. 정말 수고 많으셨습니다!"
                    else:
                        tts_done_text = "축하합니다! 목표하신 하드코어 스터디를 전 세트 완주하셨습니다! 일일 은하수 잔디에 보라색 스터디 잔디가 심어졌습니다. 정말 수고 많으셨습니다!"
                    await core.play_tts_voice_alert(voice_client, tts_done_text)
                    await asyncio.sleep(2.0)
                    try:
                        await voice_client.disconnect()
                    except Exception:
                        pass

                grass_bar, _ = core.get_todo_galaxy_grass(profile)
                if actual_reward > 0:
                    reward_line = (
                        f"• 💎 **완주 보상:** 크리스탈 **`+{actual_reward:,}개`** 지급 완료! "
                        f"(오늘 `{daily_used:,}/{hardcore_daily_cap:,}💎` · 보유 `{profile['crystals']:,}개`)"
                    )
                else:
                    reward_line = (
                        f"• 💎 **완주 보상:** 오늘 스터디 크리스탈 한도(`{hardcore_daily_cap:,}💎`) 도달 — "
                        f"기록·보라잔디 정상 반영! (보유 `{profile['crystals']:,}개`)"
                    )

                finish_embed = discord.Embed(
                    title="👑 [하드코어 스터디] 전 세트 완주 성공! 은하수 보라잔디(🟪) 심기 완료",
                    description=(
                        f"🎉 {interaction.user.mention}님, 목표하신 **`{actual_study_mins}분`** (`{num_sets}세트`) 고강도 스터디를 완주하셨습니다!\n\n"
                        f"• 🎯 **완주 과목:** `{목표}`\n"
                        f"• 🟪 **일일 은하수 잔디:** 특별 **`🟪 보라색 잔디`** 등록 완료!\n"
                        f"{reward_line}\n"
                        f"• 🌱 **최근 7일 잔디:** {grass_bar}"
                    ),
                    color=discord.Color.from_rgb(155, 89, 182),
                    timestamp=datetime.datetime.now(core.KST)
                )

                if interaction.channel:
                    try:
                        view = TodoTrackerView(interaction.user, profile)
                        await core.send_v2(interaction.channel, embed=finish_embed, view=view)
                    except Exception:
                        try:
                            await core.send_v2(interaction.channel, embed=finish_embed)
                        except Exception:
                            pass

            except asyncio.CancelledError:
                pass
            finally:
                core.ACTIVE_HARDCORE_STUDY_TASKS.pop(key, None)
                guild = interaction.guild
                if guild and muted_member_ids:
                    for m_id in list(muted_member_ids):
                        member = guild.get_member(m_id)
                        if member:
                            try:
                                await member.edit(mute=False, reason="하드코어 스터디 종료")
                            except Exception:
                                pass
                    muted_member_ids.clear()

        task = core.spawn_background_task(run_hardcore_cycle(), name=f"hardcore_study:{key}")
        info_dict["task"] = task
        core.ACTIVE_HARDCORE_STUDY_TASKS[key] = info_dict

    @app_commands.command(name="데이터초기화", description="[관리자 전용] 데이터베이스에 저장된 모든 D-Day(채널 포함) 및 음악 설정을 초기화합니다.")
    @app_commands.default_permissions(administrator=True)
    async def reset_database_cmd(self, interaction: discord.Interaction):
        if not interaction.guild or not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.administrator:
            await core.safe_send_response(interaction, "❌ 이 명령어는 **서버 관리자**만 사용할 수 있습니다.", ephemeral=True)
            return

        view = ResetConfirmView(self.bot)
        await core.safe_send_response(
            interaction,
            "⚠️ **경고:** 정말로 모든 D-Day 목록(생성된 디데이 채널 포함)과 알림/음악 설정 데이터를 완전히 초기화하시겠습니까?\n"
            "*(이 작업은 되돌릴 수 없으며, 아래 빨간 버튼을 누르면 즉시 삭제 및 초기화됩니다.)*",
            view=view,
            ephemeral=True
        )

    # ==========================================
    # 카테고리 2 - 1: /생일등록 & 멤버 생일 전광판
    # ==========================================
    @app_commands.command(name="생일등록", description="내 생일을 등록해 당일 자정 축하 알림과 +500💎 보너스를 받고, 서버 멤버들의 다가오는 생일 전광판을 확인합니다.")
    @app_commands.describe(
        동작="(선택) 생일 등록/수정, 전광판 조회, 생일 삭제 선택",
        월="(선택) 생일 월 (1~12월)",
        일="(선택) 생일 일 (1~31일)",
        메모="(선택) 생일 한줄 소원이나 축하받고 싶은 한마디"
    )
    @app_commands.choices(동작=[
        app_commands.Choice(name="🎂 내 생일 등록/수정", value="register"),
        app_commands.Choice(name="📋 서버 생일 전광판 보기", value="list"),
        app_commands.Choice(name="🗑️ 내 생일 정보 삭제", value="delete")
    ])
    async def birthday_manage_cmd(
        self,
        interaction: discord.Interaction,
        동작: app_commands.Choice[str] = None,
        월: app_commands.Range[int, 1, 12] = None,
        일: app_commands.Range[int, 1, 31] = None,
        메모: str = None
    ):
        await core.safe_defer(interaction, ephemeral=False)
        guild = interaction.guild
        if guild is None:
            await interaction.followup.send("ℹ️ 생일 등록과 전광판은 **서버별**로 따로 관리됩니다. 등록하실 디스코드 서버 채널에서 사용해 주세요!", ephemeral=True)
            return

        action_val = 동작.value if 동작 else ("register" if (월 and 일) else "list")

        if action_val == "delete":
            def _del_bday() -> bool:
                with core._DATA_LOCK:
                    data = core.load_data()
                    ok = core.delete_guild_birthday_in_data(
                        data, guild.id, interaction.user.id, guild_name=guild.name
                    )
                    if ok:
                        core.save_data(data)
                    return ok

            deleted = await asyncio.to_thread(_del_bday)
            if deleted:
                try:
                    core.spawn_background_task(refresh_posted_birthday_boards(self.bot, guild_id=guild.id), name=f"bday_refresh:{guild.id}")
                except Exception:
                    pass
                await interaction.followup.send(
                    f"🗑️ **[{guild.name}]** 서버에 등록된 내 생일 정보가 삭제되었습니다. *(다른 서버 등록 정보는 그대로 유지됩니다)*",
                    ephemeral=True,
                )
            else:
                await interaction.followup.send(f"ℹ️ **[{guild.name}]** 서버에 등록된 생일 정보가 없습니다.", ephemeral=True)
            return

        if action_val == "register" and 월 is not None and 일 is not None:
            # 날짜 유효성 검증 (윤년 고려 2024년 기준)
            try:
                datetime.date(2024, 월, 일)
            except ValueError:
                await interaction.followup.send(f"❌ `{월}월 {일}일`은 존재하지 않는 날짜입니다. 올바른 날짜를 입력해 주세요!", ephemeral=True)
                return

            def _reg_bday() -> dict:
                with core._DATA_LOCK:
                    data = core.load_data()
                    core.set_guild_birthday_in_data(
                        data,
                        guild.id,
                        interaction.user.id,
                        interaction.user.display_name,
                        월,
                        일,
                        메모 or "",
                        guild_name=guild.name,
                    )
                    core.save_data(data)
                    return data

            data = await asyncio.to_thread(_reg_bday)
            try:
                core.spawn_background_task(refresh_posted_birthday_boards(self.bot, guild_id=guild.id), name=f"bday_refresh:{guild.id}")
            except Exception:
                pass
        else:
            def _load_bday() -> dict:
                with core._DATA_LOCK:
                    data = core.load_data()
                    if core.maybe_migrate_legacy_birthdays_for_guild_in_data(data, guild) > 0:
                        core.save_data(data)
                    return data

            data = await asyncio.to_thread(_load_bday)

        view = BirthdayBoardView(interaction.user, guild, data)
        embed, banner_file = await view.build_embed_and_banner()
        send_kw: dict = {"embed": embed, "view": view, "wait": True}
        if banner_file is not None:
            send_kw["file"] = banner_file
        await core.send_v2(interaction.followup, **send_kw)

    # ==========================================
    # 카테고리 4 - 1: /알림예약 (개인 맞춤형 스마트 알리미)
    # ==========================================
    async def _ac_reminder_time(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        presets = [
            ("⏱️ 10분 뒤", "10분 뒤"),
            ("⏱️ 30분 뒤", "30분 뒤"),
            ("⏰ 1시간 뒤", "1시간 뒤"),
            ("⏰ 3시간 뒤", "3시간 뒤"),
            ("🌙 오늘 21:00", "오늘 21:00"),
            ("🌅 내일 09:00", "내일 09:00"),
            ("🌆 내일 21:00", "내일 21:00"),
        ]
        choices: list[app_commands.Choice[str]] = []
        seen_vals: set[str] = set()
        raw = (current or "").strip()
        if raw:
            dt, parsed_msg = core.parse_natural_reminder_time(raw)
            if dt and parsed_msg:
                choices.append(app_commands.Choice(name=f"✅ {raw} ({parsed_msg})"[:100], value=raw[:100]))
                seen_vals.add(raw)
        raw_low = raw.lower()
        for label, val in presets:
            if val in seen_vals:
                continue
            dt, _ = core.parse_natural_reminder_time(val)
            if not dt:
                continue
            if not raw_low or raw_low in label.lower() or raw_low in val.lower():
                choices.append(app_commands.Choice(name=label[:100], value=val[:100]))
                seen_vals.add(val)
        return choices[:25]

    @app_commands.command(name="알림예약", description="'30분 뒤', '1시간 후', '15:30' 등 원하는 시각에 잊지 않도록 DM 및 채널 멘션으로 개인 알림을 보내드립니다.")
    @app_commands.describe(
        시간="(선택) 알림 받을 시간 (예: 30분 뒤, 1시간 20분 후, 15:30, 오후 8시, 미입력 시 예약 관리창 열기)",
        내용="(선택) 알림 받을 메모 내용 (예: 라면 불 끄기, 프로세카 협라 접속, 회의 참석)",
        방식="(선택) 알림 수신 방식 (DM+채널멘션 / 채널멘션만 / 개인DM만)"
    )
    @app_commands.choices(방식=[
        app_commands.Choice(name="📩 개인 DM + 현재 채널 멘션 (기본)", value="both"),
        app_commands.Choice(name="📢 현재 채널 멘션으로만 받기", value="channel"),
        app_commands.Choice(name="🔒 개인 DM으로만 조용히 받기", value="dm")
    ])
    @app_commands.autocomplete(시간=_ac_reminder_time)
    async def reminder_schedule_cmd(
        self,
        interaction: discord.Interaction,
        시간: str = None,
        내용: str = None,
        방식: app_commands.Choice[str] = None
    ):
        await core.safe_defer(interaction, ephemeral=True)

        if 시간 and 내용:
            target_dt, parsed_msg = core.parse_natural_reminder_time(시간)
            if not target_dt:
                await interaction.followup.send(f"❌ **시간 설정 오류:** {parsed_msg}", ephemeral=True)
                return

            rem_id = f"rem_{uuid.uuid4().hex[:8]}"
            mode_val = 방식.value if 방식 else "both"

            def _add_rem() -> dict:
                with core._DATA_LOCK:
                    data = core.load_data()
                    reminders = data.get("reminders")
                    if not isinstance(reminders, list):
                        reminders = []
                        data["reminders"] = reminders
                    reminders.append({
                        "id": rem_id,
                        "user_id": interaction.user.id,
                        "user_name": interaction.user.display_name,
                        "channel_id": interaction.channel_id or 0,
                        "guild_id": interaction.guild_id or 0,
                        "content": 내용.strip()[:200],
                        "trigger_ts": target_dt.timestamp(),
                        "trigger_str": target_dt.strftime("%Y-%m-%d %H:%M:%S KST"),
                        "mode": mode_val,
                        "created_at": core.get_now_datetime_str()
                    })
                    core.save_data(data)
                    return data

            data = await asyncio.to_thread(_add_rem)
        else:
            data = await asyncio.to_thread(core.load_data)

        view = ReminderHubView(interaction.user, interaction.channel_id, interaction.guild_id, data)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, ephemeral=True, wait=True)


# ==========================================
# 생일 등록 모달 & 전광판 뷰 (/생일등록)
# ==========================================
class BirthdayRegisterModal(core.SafeModal, title="🎂 이 서버 내 생일 등록/수정"):
    _modal_intro = '현재 서버의 생일 전광판과 자동 축하 알림에 표시될 생일을 등록합니다.'
    _modal_field_descriptions = {
        'mm_dd_input': '생일을 MM-DD 형식으로 입력하세요. (예: 08-31)',
        'memo_input': '생일 카드에 함께 표시할 한 줄 메모입니다. (선택)',
    }
    def __init__(
        self,
        board_view: "BirthdayBoardView | None" = None,
        existing_bday: dict | None = None,
        guild: discord.Guild | None = None,
        public_board_message: discord.Message | None = None,
    ):
        super().__init__()
        self.board_view = board_view
        self._guild = guild
        self._public_board_message = public_board_message
        default_mmdd = None
        default_memo = None
        if isinstance(existing_bday, dict):
            try:
                em = int(existing_bday.get("month", 0) or 0)
                ed = int(existing_bday.get("day", 0) or 0)
                if 1 <= em <= 12 and 1 <= ed <= 31:
                    default_mmdd = f"{em:02d}-{ed:02d}"
            except (TypeError, ValueError):
                pass
            prev_memo = str(existing_bday.get("memo") or "").strip()
            if prev_memo:
                default_memo = prev_memo[:60]

        self.mm_dd_input = discord.ui.TextInput(
            placeholder="예: 02-10, 08-31, 12-25",
            default=default_mmdd,
            required=True,
            max_length=5,
        )
        self.memo_input = discord.ui.TextInput(
            placeholder="예: 당일 자정에 축하해 주세요! 🎉",
            default=default_memo,
            required=False,
            max_length=60,
        )
        self.add_item(discord.ui.TextDisplay("🎂 생일은 **이 서버 전용**으로 등록됩니다. MM-DD 형식으로 입력해 주세요."))
        self.add_item(discord.ui.Label(
            text="생일 월-일 입력 (MM-DD)",
            description="예: 02-10, 08-31, 12-25",
            component=self.mm_dd_input,
        ))
        self.add_item(discord.ui.Label(
            text="이 서버 생일 한줄 소원 / 메모 (선택)",
            component=self.memo_input,
        ))

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild or self._guild or (self.board_view.guild if self.board_view is not None else None)
        if guild is None:
            await core.safe_send_response(
                interaction,
                "ℹ️ 생일은 서버별로 따로 등록됩니다. 서버 채널에서 다시 시도해 주세요!",
                ephemeral=True,
            )
            return

        raw = self.mm_dd_input.value.strip().replace("/", "-").replace(".", "-").replace(" ", "-")
        m = re.match(r"^(\d{1,2})-(\d{1,2})$", raw)
        if not m:
            await core.safe_send_response(interaction, "❌ 생일은 `MM-DD` 형식(예: `02-10`, `08-31`)으로 입력해 주세요!", ephemeral=True)
            return

        month, day = int(m.group(1)), int(m.group(2))
        try:
            datetime.date(2024, month, day)
        except ValueError:
            await core.safe_send_response(interaction, f"❌ `{month}월 {day}일`은 유효하지 않은 날짜입니다!", ephemeral=True)
            return

        is_public_board = self.board_view is None
        await core.safe_defer(interaction, ephemeral=is_public_board)

        def _save_modal_bday() -> dict:
            with core._DATA_LOCK:
                data = core.load_data()
                core.set_guild_birthday_in_data(
                    data,
                    guild.id,
                    interaction.user.id,
                    interaction.user.display_name,
                    month,
                    day,
                    (self.memo_input.value or "").strip(),
                    guild_name=guild.name,
                )
                core.save_data(data)
                return data

        data = await asyncio.to_thread(_save_modal_bday)
        edited_public_msg_id: int | None = None
        if self.board_view is not None:
            self.board_view.data = data
            self.board_view.guild = guild
            self.board_view.user = interaction.user
            self.board_view._sync_button_states()
            embed, banner_file = await self.board_view.build_embed_and_banner()
            edit_kw: dict = {"embed": embed, "view": self.board_view}
            if banner_file is not None:
                edit_kw["attachments"] = [banner_file]
            try:
                await core.safe_edit_response(interaction, **edit_kw)
            except Exception:
                if interaction.message:
                    try:
                        await core.edit_v2(interaction.message, **edit_kw)
                    except Exception:
                        pass
        else:
            target_msg = self._public_board_message or interaction.message
            if target_msg is not None and hasattr(target_msg, "edit"):
                try:
                    pub_view_builder = BirthdayBoardView(guild.me or interaction.user, guild, data)
                    pub_embed, pub_file = await pub_view_builder.build_embed_and_banner(public=True)
                    pub_kw: dict = {"embed": pub_embed, "view": PostedBirthdayBoardView()}
                    if pub_file is not None:
                        pub_kw["attachments"] = [pub_file]
                    await core.edit_v2(target_msg, **pub_kw)
                    edited_public_msg_id = getattr(target_msg, "id", None)
                except Exception:
                    pass
        try:
            client = getattr(interaction, "client", None)
            posts = core.as_dict(data.get("birthday_board_posts"))
            posted_rec = posts.get(str(guild.id)) if isinstance(posts.get(str(guild.id)), dict) else None
            posted_mid = int(posted_rec.get("message_id", 0) or 0) if posted_rec else 0
            if client is not None and (edited_public_msg_id is None or posted_mid != edited_public_msg_id):
                core.spawn_background_task(refresh_posted_birthday_boards(client, guild_id=guild.id), name=f"bday_refresh:{guild.id}")
        except Exception:
            pass
        try:
            await interaction.followup.send(
                f"✅ **[{guild.name}]** 서버에 **{interaction.user.display_name}** ({interaction.user.mention}) 님의 생일(`{month:02d}월 {day:02d}일`)이 저장되었습니다!",
                ephemeral=True,
            )
        except Exception:
            pass


def _build_birthday_banner_file_sync(
    summary: dict,
    *,
    focus_entry: dict | None = None,
) -> discord.File | None:
    """애니메이션 GIF 배너 바이트를 discord.File 객체로 감싸 반환합니다."""
    raw, fname = core.build_birthday_board_banner_gif_bytes(summary, focus_entry=focus_entry)
    if not raw or not fname:
        return None
    return discord.File(io.BytesIO(raw), filename=fname)


def _format_countdown_entry_line(idx: int, entry: dict) -> str:
    """생일 목록 한 줄을 실시간 카운트다운(<t:...:R>)과 긴급도 배지로 포맷팅합니다."""
    rem_days = int(entry.get("days_left", 0) or 0)
    target_ts = int(entry.get("target_ts", 0) or 0)
    if entry.get("is_today"):
        badge = f"🎉 **TODAY! 오늘 생일** · 파티 종료 <t:{target_ts}:R>"
    elif rem_days <= 7:
        badge = f"🔥 **`D-{rem_days}`** (<t:{target_ts}:R>)"
    elif rem_days <= 30:
        badge = f"✨ **`D-{rem_days}`** (<t:{target_ts}:R>)"
    else:
        badge = f"🎈 `D-{rem_days}` (<t:{target_ts}:R>)"
    memo = str(entry.get("memo") or "").strip()
    memo_part = f" — 💬 *\"{memo}\"*" if memo else ""
    if entry.get("user_id") and entry.get("user_name"):
        core.register_plain_mention_name(entry["user_id"], entry["user_name"], "user")
    return (
        f"**{idx}.** 🎂 **`{int(entry['month']):02d}월 {int(entry['day']):02d}일`** — "
        f"<@{entry['user_id']}> (`{entry.get('user_name', '멤버')}`) · {badge}{memo_part}"
    )


class BirthdayBoardView(core.SafeView):
    _v2_overflow_menus = (
        {
            'row': 0,
            'groups': (
                ('🎨 보드 관리', ('cycle_theme_btn', 'post_board_btn', 'refresh_bday_btn')),
                ('⚠️ 삭제', ('delete_bday_btn',)),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'cycle_theme_btn': '생일 보드 표시 테마를 전환합니다.',
        'post_board_btn': '현재 채널에 공개 생일 전광판을 게시합니다.',
        'refresh_bday_btn': '생일 보드 정보를 새로고침합니다.',
        'delete_bday_btn': '등록한 내 생일 정보를 삭제합니다.',
    }
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_hero_cta = ("register_bday_btn",)
    def __init__(self, user: discord.User | None, guild: discord.Guild | None, data: dict):
        super().__init__(timeout=300)
        self.user = user
        self.guild = guild
        self.data = data
        self._sync_button_states()

    def _get_guild_bday_map(self) -> dict[str, dict]:
        gid = getattr(self.guild, "id", None) if self.guild else None
        gname = getattr(self.guild, "name", None) if self.guild else None
        return core.get_guild_birthdays_map(self.data, gid, guild_name=gname)

    def _sync_button_states(self) -> None:
        """현재 유저의 이 서버 생일 등록 여부에 따라 등록/수정 버튼의 라벨과 색상을 직관적으로 맞춥니다."""
        my_bday = None
        if self.user is not None:
            my_bday = self._get_guild_bday_map().get(str(self.user.id))
        if hasattr(self, "register_bday_btn"):
            if my_bday:
                self.register_bday_btn.label = "✏️ 내 생일 수정"
                self.register_bday_btn.style = discord.ButtonStyle.primary
            else:
                self.register_bday_btn.label = "🎂 내 생일 등록"
                self.register_bday_btn.style = discord.ButtonStyle.success
            self.register_bday_btn.emoji = None

    def _days_until_birthday(self, month: int, day: int, today: datetime.date) -> int:
        try:
            this_year_bday = datetime.date(today.year, month, day)
        except ValueError:
            this_year_bday = datetime.date(today.year, 2, 28)
        if this_year_bday < today:
            try:
                next_bday = datetime.date(today.year + 1, month, day)
            except ValueError:
                next_bday = datetime.date(today.year + 1, 2, 28)
            return (next_bday - today).days
        return (this_year_bday - today).days

    def build_countdown_summary(
        self,
        *,
        public: bool = False,
        theme_override: str | None = None,
    ) -> dict:
        gid = getattr(self.guild, "id", None) if self.guild else None
        gname = getattr(self.guild, "name", None) if self.guild else "세카이 통합"
        member_filter = self.guild.get_member if self.guild is not None and hasattr(self.guild, "get_member") else None
        include_uid = None if public or self.user is None else getattr(self.user, "id", None)
        return core.compute_guild_birthday_countdowns(
            self.data,
            gid,
            guild_name=gname,
            member_filter=member_filter,
            include_user_id=include_uid,
            theme_override=theme_override,
        )

    def build_embed(
        self,
        public: bool = False,
        *,
        has_banner: bool = False,
        theme_override: str | None = None,
    ) -> discord.Embed:
        summary = self.build_countdown_summary(public=public, theme_override=theme_override)
        entries = summary["entries"]
        today_list = summary["today_list"]
        next_entry = summary["next_entry"]
        g_name = summary["guild_name"]
        theme_meta = summary["theme_meta"]
        divider = theme_meta.get("divider", "✨🎈🎂✨🎈🎂✨")

        if today_list:
            embed_rgb = (255, 198, 72) if summary["theme_key"] == "auto" else theme_meta["embed_rgb"]
        else:
            embed_rgb = theme_meta["embed_rgb"]

        if not public and self.user is not None:
            who_display = f"{self.user.mention} (`{self.user.display_name}`)"
            my_entry = next((e for e in entries if e["user_id"] == self.user.id), None)
            if my_entry:
                if my_entry["is_today"]:
                    my_dday_str = f"🎉 **오늘이 바로 생일입니다!** (파티 종료 <t:{my_entry['target_ts']}:R>)"
                else:
                    my_dday_str = f"`D-{my_entry['days_left']}일` · <t:{my_entry['target_ts']}:R>"
                my_status = f"✅ **`{my_entry['month']:02d}월 {my_entry['day']:02d}일`** ({my_dday_str})"
            else:
                my_status = "*(이 서버 미등록)*"
            my_line = f"👤 **이 서버 내 생일 ({who_display}):** {my_status}\n"
        else:
            my_line = ""

        if today_list:
            cel_names = ", ".join(f"<@{c['user_id']}>" for c in today_list)
            hero_banner = (
                f"✨🎊🎈🎉🎂🎉🎈🎊✨\n"
                f"🎉 **오늘의 주인공:** {cel_names} — 생일 진심으로 축하합니다! 🥳\n"
            )
        elif next_entry is not None:
            hero_banner = (
                f"{divider}\n"
                f"⏳ **다음 생일 주인공:** <@{next_entry['user_id']}> "
                f"(`{next_entry['month']:02d}월 {next_entry['day']:02d}일` · **`D-{next_entry['days_left']}`** · <t:{next_entry['target_ts']}:R>)\n"
            )
        else:
            hero_banner = f"{divider}\n"

        lines = [_format_countdown_entry_line(idx, e) for idx, e in enumerate(entries[:12], start=1)]
        list_str = "\n".join(lines) if lines else "이 서버에 등록된 생일이 아직 없습니다."

        footer_line = (
            "\n\n🔄 *매일 자정(KST) 및 등록·수정 시 자동 갱신 · 아래 `[🎂 내 생일 등록]` 또는 `[⏱️ 카운트다운]` 버튼을 눌러보세요!*"
            if public
            else ""
        )

        embed = discord.Embed(
            title=f"🎂 [{g_name}] 멤버 생일 전광판",
            description=(
                f"{hero_banner}"
                f"{my_line}"
                f"🎁 **당일 혜택:** 자정 자동 축하 & **`+500 💎`** 지급 *(연 1회 · 서버별 개별 등록)*\n\n"
                f"### 🎈 다가오는 생일 목록 ({len(entries)}명)\n{list_str}{footer_line}"
            ),
            color=discord.Color.from_rgb(*embed_rgb),
            timestamp=summary["now_kst"],
        )

        # 서버별 실시간 생일 카운트다운 컴포넌트 필드
        theme_disp = core.resolve_birthday_theme_display(summary)
        if today_list:
            t_first = today_list[0]
            rem_txt = core.format_birthday_remaining_time(t_first)
            cd_val = (
                f"🎉 **생일 파티 진행 중!** (`{len(today_list)}명`)\n"
                f"⏰ <t:{summary['party_end_ts']}:R> (`{rem_txt}`)\n"
                f"{t_first['progress_bar']} **`100%`**"
            )
        elif next_entry is not None:
            rem_txt = core.format_birthday_remaining_time(next_entry)
            cd_val = (
                f"🎯 <@{next_entry['user_id']}> (`{next_entry['month']:02d}/{next_entry['day']:02d}` · {next_entry['season_badge']})\n"
                f"⏰ 실시간 카운트다운: <t:{next_entry['target_ts']}:R>\n"
                f"🕒 **`D-{next_entry['days_left']}`** · `{rem_txt}`\n"
                f"{next_entry['progress_bar']} **`{next_entry['progress_pct']}%`**"
            )
        else:
            cd_val = (
                "⏳ 아직 카운트다운할 생일이 없습니다.\n"
                "아래 `[🎂 내 생일 등록]` 버튼으로 첫 생일을 등록해 주세요!"
            )

        embed.add_field(name=f"⏱️ [{g_name}] 실시간 카운트다운", value=cd_val, inline=True)
        embed.add_field(
            name="🎨 전광판 현황 & 애니메이션",
            value=(
                f"👥 등록 멤버: **`{summary['total_count']}명`**\n"
                f"📅 이번 달 생일: **`{summary['this_month_count']}명`**\n"
                f"🔥 30일 이내: **`{summary['within_30d_count']}명`**\n"
                f"✨ 현재 테마: **{theme_disp['effective_label']}**\n"
                f"-# 다음 테마: {theme_disp['next_label']}"
            ),
            inline=True,
        )

        if has_banner:
            embed.set_image(url="attachment://birthday_board_banner.gif")
        return embed

    async def build_embed_and_banner(
        self,
        *,
        public: bool = False,
        focus_entry: dict | None = None,
        theme_override: str | None = None,
    ) -> tuple[discord.Embed, discord.File | None]:
        summary = self.build_countdown_summary(public=public, theme_override=theme_override)
        banner_file = await asyncio.to_thread(
            _build_birthday_banner_file_sync,
            summary,
            focus_entry=focus_entry,
        )
        embed = self.build_embed(
            public=public,
            has_banner=(banner_file is not None),
            theme_override=theme_override,
        )
        return embed, banner_file

    @discord.ui.button(label="🎂 내 생일 등록", style=discord.ButtonStyle.success, row=0)
    async def register_bday_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild or self.guild
        if guild is None:
            await core.safe_send_response(
                interaction,
                "ℹ️ 생일은 서버별로 따로 등록됩니다. 서버 채널에서 이용해 주세요!",
                ephemeral=True,
            )
            return
        self.guild = guild
        existing = core.get_user_birthday_in_guild(
            self.data, guild.id, interaction.user.id, guild_name=guild.name
        )
        await core.safe_send_modal(interaction, BirthdayRegisterModal(self, existing_bday=existing))

    @discord.ui.button(label="🗑️ 내 생일 삭제", style=discord.ButtonStyle.danger, row=2)
    async def delete_bday_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild or self.guild
        if guild is None:
            await core.safe_send_response(
                interaction,
                "ℹ️ 생일은 서버별로 따로 관리됩니다. 서버 채널에서 이용해 주세요!",
                ephemeral=True,
            )
            return
        now_m = time.monotonic()
        arm_map = getattr(self, "_confirm_bday_del_until", None)
        if not isinstance(arm_map, dict):
            arm_map = {}
            self._confirm_bday_del_until = arm_map
        if now_m > float(arm_map.get(interaction.user.id, 0.0) or 0.0):
            arm_map[interaction.user.id] = now_m + 15.0
            await core.safe_send_response(
                interaction,
                f"⚠️ **[{guild.name}]** 서버에 등록된 **내 생일 정보**를 삭제합니다. 정말 삭제하시려면 **15초 이내에 `[🗑️ 내 생일 삭제]` 버튼을 한 번 더** 눌러주세요.",
                ephemeral=True,
            )
            return
        arm_map.pop(interaction.user.id, None)
        await core.safe_defer(interaction, ephemeral=True)
        self.user = interaction.user
        self.guild = guild

        def _del_board_bday() -> tuple[bool, dict]:
            with core._DATA_LOCK:
                data = core.load_data()
                ok = core.delete_guild_birthday_in_data(
                    data, guild.id, interaction.user.id, guild_name=guild.name
                )
                if ok:
                    core.save_data(data)
                return ok, data

        deleted, data = await asyncio.to_thread(_del_board_bday)
        if deleted:
            self.data = data
            self._sync_button_states()
            if interaction.message:
                try:
                    embed, banner_file = await self.build_embed_and_banner()
                    edit_kw: dict = {"embed": embed, "view": self}
                    if banner_file is not None:
                        edit_kw["attachments"] = [banner_file]
                    await core.edit_v2(interaction.message, **edit_kw)
                except Exception:
                    pass
            try:
                client = getattr(interaction, "client", None)
                if client is not None:
                    core.spawn_background_task(refresh_posted_birthday_boards(client, guild_id=guild.id), name=f"bday_refresh:{guild.id}")
            except Exception:
                pass
            await interaction.followup.send(
                f"🗑️ **[{guild.name}]** 서버에서 **{interaction.user.display_name}** ({interaction.user.mention}) 님의 생일 정보가 삭제되었습니다.",
                ephemeral=True,
            )
        else:
            await interaction.followup.send(
                f"ℹ️ **[{guild.name}]** 서버에 **{interaction.user.display_name}**님의 등록된 생일 정보가 없습니다.\n-# 등록하시려면 위 `[🎂 내 생일 등록]` 버튼을 눌러주세요!",
                ephemeral=True,
            )

    @discord.ui.button(label="⏱️ 카운트다운", style=discord.ButtonStyle.primary, row=0)
    async def open_countdown_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild or self.guild
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        cd_view = ServerBirthdayCountdownView(interaction.user, guild, data)
        cd_embed, cd_file = await cd_view.build_embed_and_banner()
        send_kw: dict = {"embed": cd_embed, "view": cd_view, "ephemeral": True}
        if cd_file is not None:
            send_kw["file"] = cd_file
        await core.send_v2(interaction.followup, **send_kw)

    @discord.ui.button(label="🎨 테마 전환", style=discord.ButtonStyle.secondary, row=1)
    async def cycle_theme_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild or self.guild
        if guild is None:
            await core.safe_send_response(
                interaction,
                "ℹ️ 테마 설정은 서버 채널에서 이용할 수 있습니다.",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction)

        def _cycle() -> tuple[str, dict]:
            with core._DATA_LOCK:
                d = core.load_data()
                new_t = core.cycle_guild_birthday_theme_in_data(d, guild.id)
                core.save_data(d)
                return new_t, d

        new_theme, data = await asyncio.to_thread(_cycle)
        self.data = data
        self.guild = guild
        self.user = interaction.user
        self._sync_button_states()
        embed, banner_file = await self.build_embed_and_banner()
        edit_kw: dict = {"embed": embed, "view": self}
        if banner_file is not None:
            edit_kw["attachments"] = [banner_file]
        await core.safe_edit_response(interaction, **edit_kw)
        try:
            client = getattr(interaction, "client", None)
            if client is not None:
                core.spawn_background_task(refresh_posted_birthday_boards(client, guild_id=guild.id), name=f"bday_refresh:{guild.id}")
        except Exception:
            pass
        t_label = core.BIRTHDAY_BOARD_THEMES.get(new_theme, {}).get("label", new_theme)
        try:
            await interaction.followup.send(
                f"🎨 **[{guild.name}]** 생일 전광판 애니메이션 테마가 **{t_label}** 효과로 변경되었습니다!",
                ephemeral=True,
            )
        except Exception:
            pass

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=1)
    async def refresh_bday_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        guild = interaction.guild or self.guild

        def _reload() -> dict:
            with core._DATA_LOCK:
                d = core.load_data()
                if guild is not None and core.maybe_migrate_legacy_birthdays_for_guild_in_data(d, guild) > 0:
                    core.save_data(d)
                return d

        self.data = await asyncio.to_thread(_reload)
        self.guild = guild
        self.user = interaction.user
        self._sync_button_states()
        embed, banner_file = await self.build_embed_and_banner()
        edit_kw: dict = {"embed": embed, "view": self}
        if banner_file is not None:
            edit_kw["attachments"] = [banner_file]
        await core.safe_edit_response(interaction, **edit_kw)

    @discord.ui.button(label="📌 채널 게시", style=discord.ButtonStyle.secondary, row=2)
    async def post_board_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        perms = getattr(interaction.user, "guild_permissions", None)
        if guild is None or not (perms and (perms.manage_guild or perms.administrator)):
            await core.safe_send_response(interaction, "❌ 서버 관리 권한이 있는 관리자만 전광판을 게시할 수 있습니다.", ephemeral=True)
            return
        channel = interaction.channel
        if channel is None or not hasattr(channel, "send"):
            await core.safe_send_response(interaction, "❌ 이 채널에는 게시할 수 없습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)

        def _load_for_post() -> dict:
            with core._DATA_LOCK:
                d = core.load_data()
                if core.maybe_migrate_legacy_birthdays_for_guild_in_data(d, guild) > 0:
                    core.save_data(d)
                return d

        data = await asyncio.to_thread(_load_for_post)
        board_builder = BirthdayBoardView(interaction.user, guild, data)
        embed, banner_file = await board_builder.build_embed_and_banner(public=True)
        send_kw: dict = {"embed": embed, "view": PostedBirthdayBoardView()}
        if banner_file is not None:
            send_kw["file"] = banner_file
        try:
            msg = await core.send_v2(channel, **send_kw)
        except Exception as e:
            await interaction.followup.send(f"❌ 게시 실패 (봇의 메시지 전송/임베드 권한 확인): {e}", ephemeral=True)
            return

        def _save_post() -> dict | None:
            with core._DATA_LOCK:
                d = core.load_data()
                posts = core.ensure_dict_path(d, "birthday_board_posts")
                old = posts.get(str(guild.id))
                posts[str(guild.id)] = {"channel_id": channel.id, "message_id": msg.id}
                core.save_data(d)
                return old if isinstance(old, dict) else None

        old = await asyncio.to_thread(_save_post)
        if old and int(old.get("message_id", 0) or 0) != msg.id:
            try:
                old_ch = guild.get_channel(int(old.get("channel_id", 0))) or await guild.fetch_channel(int(old.get("channel_id", 0)))
                old_msg = await old_ch.fetch_message(int(old.get("message_id", 0)))
                await old_msg.delete()
            except Exception:
                pass
        await interaction.followup.send(
            "✅ 이 서버 생일 전광판을 현재 채널에 게시했습니다. 멤버들이 전광판의 `[🎂 내 생일 등록]` · `[⏱️ 카운트다운]` 버튼을 바로 이용할 수 있으며, 매일 자정(KST) 및 변경 시 자동으로 갱신됩니다. (서버당 1개, 새로 게시하면 이전 게시물은 삭제)",
            ephemeral=True,
        )


class ServerBirthdayCountdownView(core.SafeView):
    """서버별 생일 카운트다운 전용 인터랙티브 컴포넌트 (멤버 선택 · 기간 필터 · 애니메이션 효과 미리보기)."""
    _v2_overflow_menus = (
        {
            'row': 1,
            'groups': (
                ('🎨 보기·도구', ('preview_theme_btn', 'refresh_cd_btn')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'preview_theme_btn': '카운트다운 효과 테마를 전환합니다.',
        'refresh_cd_btn': '생일 카운트다운을 새로고침합니다.',
    }
    _v2_hero_cta = ("focus_me_btn",)

    def __init__(
        self,
        user: discord.User | None = None,
        guild: discord.Guild | None = None,
        data: dict | None = None,
        *,
        filter_mode: str = "all",
        focus_user_id: int | None = None,
        preview_theme: str | None = None,
    ):
        super().__init__(timeout=300)
        self.user = user
        self.guild = guild
        self.data = data if isinstance(data, dict) else core.get_cached_data_ro()
        self.filter_mode = filter_mode if filter_mode in ("all", "month", "soon") else "all"
        self.focus_user_id = focus_user_id
        self.preview_theme = preview_theme
        self._sync_components()

    def _compute_summary(self) -> dict:
        gid = getattr(self.guild, "id", None) if self.guild else None
        gname = getattr(self.guild, "name", None) if self.guild else "세카이 통합"
        member_filter = self.guild.get_member if self.guild is not None and hasattr(self.guild, "get_member") else None
        include_uid = getattr(self.user, "id", None) if self.user is not None else None
        return core.compute_guild_birthday_countdowns(
            self.data,
            gid,
            guild_name=gname,
            member_filter=member_filter,
            include_user_id=include_uid,
            theme_override=self.preview_theme,
        )

    def _get_filtered_entries(self, summary: dict) -> list[dict]:
        entries = list(summary["entries"])
        today_month = summary["today_date"].month
        if self.filter_mode == "month":
            return [e for e in entries if e["month"] == today_month]
        if self.filter_mode == "soon":
            return [e for e in entries if e["days_left"] <= 30]
        return entries

    def _resolve_focus_entry(self, summary: dict) -> dict | None:
        entries = summary["entries"]
        if not entries:
            return None
        if self.focus_user_id is not None:
            for e in entries:
                if e["user_id"] == self.focus_user_id:
                    return e
        return entries[0]

    def _sync_components(self) -> None:
        summary = self._compute_summary()
        entries = summary["entries"]
        opts = [
            discord.SelectOption(
                label="👑 다음 생일 주인공 (자동 카운트다운)",
                value="auto",
                description="이 서버에서 가장 임박한 생일 카운트다운 표시",
                default=(self.focus_user_id is None),
            )
        ]
        for e in entries[:24]:
            uid_s = str(e["user_id"])
            tag = "TODAY!" if e["is_today"] else f"D-{e['days_left']}"
            opts.append(
                discord.SelectOption(
                    label=f"🎂 {e['user_name'][:32]} ({e['month']:02d}/{e['day']:02d})",
                    value=uid_s,
                    description=f"{tag} · {e['season_badge']} · 진행률 {e['progress_pct']}%",
                    default=(self.focus_user_id == e["user_id"]),
                )
            )
        if hasattr(self, "member_countdown_select"):
            self.member_countdown_select.options = opts
            self.member_countdown_select.disabled = False

        if hasattr(self, "filter_all_btn"):
            self.filter_all_btn.style = discord.ButtonStyle.primary if self.filter_mode == "all" else discord.ButtonStyle.secondary
        if hasattr(self, "filter_month_btn"):
            self.filter_month_btn.style = discord.ButtonStyle.primary if self.filter_mode == "month" else discord.ButtonStyle.secondary
        if hasattr(self, "filter_soon_btn"):
            self.filter_soon_btn.style = discord.ButtonStyle.primary if self.filter_mode == "soon" else discord.ButtonStyle.secondary

    def build_embed(self, *, has_banner: bool = False) -> discord.Embed:
        summary = self._compute_summary()
        focus = self._resolve_focus_entry(summary)
        filtered = self._get_filtered_entries(summary)
        g_name = summary["guild_name"]
        theme_meta = summary["theme_meta"]
        divider = theme_meta.get("divider", "✨🎈🎂✨🎈🎂✨")

        filter_titles = {
            "all": f"전체 목록 ({len(filtered)}명)",
            "month": f"이번 달 ({summary['today_date'].month}월) 생일 ({len(filtered)}명)",
            "soon": f"30일 이내 임박 생일 ({len(filtered)}명)",
        }

        theme_disp = core.resolve_birthday_theme_display(summary, focus_entry=focus)
        if focus is not None:
            rem_txt = core.format_birthday_remaining_time(focus)
            if focus["is_today"]:
                focus_block = (
                    f"{divider}\n"
                    f"🎉 **TODAY! 오늘 생일 주인공:** <@{focus['user_id']}> (`{focus['user_name']}`)\n"
                    f"📅 **생일:** `{focus['month']:02d}월 {focus['day']:02d}일` ({focus['season_badge']})\n"
                    f"⏰ **파티 종료(자정)까지:** <t:{summary['party_end_ts']}:R> (`{rem_txt}`)\n"
                    f"{focus['progress_bar']} **`100%`**"
                )
            else:
                focus_block = (
                    f"{divider}\n"
                    f"🎯 **포커스 카운트다운:** <@{focus['user_id']}> (`{focus['user_name']}`)\n"
                    f"📅 **생일:** `{focus['month']:02d}월 {focus['day']:02d}일` ({focus['season_badge']})\n"
                    f"⏰ **실시간 카운트다운:** <t:{focus['target_ts']}:R> · **`D-{focus['days_left']}`** (`{rem_txt}`)\n"
                    f"{focus['progress_bar']} **`{focus['progress_pct']}%`**"
                )
            if focus.get("memo"):
                focus_block += f"\n💬 **소원 메모:** *\"{focus['memo']}\"*"
        else:
            focus_block = (
                f"{divider}\n"
                "⏳ 이 서버에 등록된 생일이 아직 없습니다. 전광판의 `[🎂 내 생일 등록]` 버튼으로 첫 생일을 등록해 보세요!"
            )

        rows = [_format_countdown_entry_line(i, e) for i, e in enumerate(filtered[:10], start=1)]
        list_body = "\n".join(rows) if rows else "해당 조건에 맞는 서버 생일이 없습니다."

        embed = discord.Embed(
            title=f"⏱️ [{g_name}] 서버 생일 카운트다운",
            description=f"{focus_block}\n\n### 📋 {filter_titles[self.filter_mode]}\n{list_body}",
            color=discord.Color.from_rgb(*theme_meta["embed_rgb"]),
            timestamp=summary["now_kst"],
        )
        embed.add_field(
            name="🎨 현재 애니메이션 효과",
            value=(
                f"**{theme_disp['effective_label']}**\n"
                f"-# 하단 `[🎨 효과 전환]` 클릭 시 **{theme_disp['next_label']}** 미리보기 (총 4종)"
            ),
            inline=False,
        )
        if has_banner:
            embed.set_image(url="attachment://birthday_board_banner.gif")
        return embed

    async def build_embed_and_banner(self) -> tuple[discord.Embed, discord.File | None]:
        summary = self._compute_summary()
        focus = self._resolve_focus_entry(summary)
        banner_file = await asyncio.to_thread(
            _build_birthday_banner_file_sync,
            summary,
            focus_entry=focus,
        )
        embed = self.build_embed(has_banner=(banner_file is not None))
        return embed, banner_file

    async def _render_update(self, interaction: discord.Interaction) -> None:
        self._sync_components()
        embed, banner_file = await self.build_embed_and_banner()
        edit_kw: dict = {"embed": embed, "view": self}
        if banner_file is not None:
            edit_kw["attachments"] = [banner_file]
        await core.safe_edit_response(interaction, **edit_kw)

    @discord.ui.select(
        placeholder="🎂 카운트다운할 서버 멤버를 선택하세요",
        min_values=1,
        max_values=1,
        options=[discord.SelectOption(label="👑 다음 생일 주인공 (자동 카운트다운)", value="auto")],
        row=0,
    )
    async def member_countdown_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        await core.safe_defer(interaction)
        val = select.values[0] if select.values else "auto"
        if val == "auto":
            self.focus_user_id = None
        else:
            try:
                self.focus_user_id = int(val)
            except (TypeError, ValueError):
                self.focus_user_id = None
        await self._render_update(interaction)

    @discord.ui.button(label="📋 전체보기", style=discord.ButtonStyle.primary, row=1)
    async def filter_all_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.filter_mode = "all"
        await self._render_update(interaction)

    @discord.ui.button(label="📅 이번 달", style=discord.ButtonStyle.secondary, row=1)
    async def filter_month_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.filter_mode = "month"
        await self._render_update(interaction)

    @discord.ui.button(label="🔥 30일이내", style=discord.ButtonStyle.secondary, row=1)
    async def filter_soon_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.filter_mode = "soon"
        await self._render_update(interaction)

    @discord.ui.button(label="🎨 효과 전환", style=discord.ButtonStyle.secondary, row=2)
    async def preview_theme_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        summary = self._compute_summary()
        cur = summary["theme_key"]
        order = core.BIRTHDAY_BOARD_THEME_ORDER
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "confetti"
        self.preview_theme = nxt
        await self._render_update(interaction)

    @discord.ui.button(label="🎂 내 생일", style=discord.ButtonStyle.success, row=2)
    async def focus_me_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        summary = self._compute_summary()
        mine = next((e for e in summary["entries"] if e["user_id"] == interaction.user.id), None)
        if mine is None:
            await interaction.followup.send(
                f"ℹ️ **[{summary['guild_name']}]** 서버에 아직 내 생일이 등록되어 있지 않습니다. 전광판의 `[🎂 내 생일 등록]` 버튼으로 등록해 주세요!",
                ephemeral=True,
            )
            return
        self.focus_user_id = interaction.user.id
        await self._render_update(interaction)

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=2)
    async def refresh_cd_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.data = await asyncio.to_thread(core.load_data)
        await self._render_update(interaction)


class PostedBirthdayBoardView(core.SafeView):
    """채널에 상시 게시되어 자정마다 자동 갱신되는 공개 생일 전광판용 영구 버튼 뷰."""
    _v2_hero_cta = ('register_my_bday_btn',)
    _v2_overflow_menus = (
        {
            'row': 0,
            'groups': (
                ('🎨 보드 관리', ('cycle_theme_btn', 'refresh_public_board_btn')),
                ('⚠️ 삭제', ('delete_my_bday_btn',)),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'cycle_theme_btn': '게시된 생일 전광판 테마를 전환합니다.',
        'refresh_public_board_btn': '전광판 목록을 최신 상태로 갱신합니다.',
        'delete_my_bday_btn': '등록된 내 생일 정보를 삭제합니다.',
    }

    _REFRESH_COOLDOWN_SEC = 5.0
    _guild_refresh_ts: dict[int, float] = {}
    _confirm_bday_del_until: dict[tuple[int, int], float] = {}

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="🎂 내 생일 등록",
        style=discord.ButtonStyle.success,
        custom_id="norosi:PostedBirthdayBoardView:register_my_bday_btn",
        row=0,
    )
    async def register_my_bday_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if guild is None:
            await core.safe_send_response(
                interaction,
                "ℹ️ 생일은 서버별로 따로 등록됩니다. 서버 채널에서 이용해 주세요!",
                ephemeral=True,
            )
            return
        cached_data = core.get_cached_data_ro()
        existing = core.get_user_birthday_in_guild(
            cached_data, guild.id, interaction.user.id, guild_name=guild.name
        )
        if interaction.response.is_done():
            return
        await core.safe_send_modal(interaction, BirthdayRegisterModal(
                board_view=None,
                existing_bday=existing,
                guild=guild,
                public_board_message=interaction.message,
            )
        )

    @discord.ui.button(
        label="🗑️ 내 생일 삭제",
        style=discord.ButtonStyle.danger,
        custom_id="norosi:PostedBirthdayBoardView:delete_my_bday_btn",
        row=2,
    )
    async def delete_my_bday_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if guild is None:
            await core.safe_send_response(
                interaction,
                "ℹ️ 생일은 서버별로 따로 관리됩니다. 서버 채널에서 이용해 주세요!",
                ephemeral=True,
            )
            return
        now_m = time.monotonic()
        arm_map = self._confirm_bday_del_until
        arm_key = (guild.id, interaction.user.id)
        if now_m > float(arm_map.get(arm_key, 0.0) or 0.0):
            if len(arm_map) > 500:
                expired_keys = [k for k, ts_val in arm_map.items() if now_m > float(ts_val or 0.0)]
                for k in expired_keys:
                    arm_map.pop(k, None)
                if len(arm_map) > 500:
                    arm_map.pop(next(iter(arm_map)), None)
            arm_map[arm_key] = now_m + 15.0
            await core.safe_send_response(
                interaction,
                f"⚠️ **[{guild.name}]** 서버에 등록된 **내 생일 정보**를 삭제합니다. 정말 삭제하시려면 **15초 이내에 `[🗑️ 내 생일 삭제]` 버튼을 한 번 더** 눌러주세요.",
                ephemeral=True,
            )
            return
        arm_map.pop(arm_key, None)
        await core.safe_defer(interaction, ephemeral=True)

        def _del_public_bday() -> tuple[bool, dict]:
            with core._DATA_LOCK:
                data = core.load_data()
                ok = core.delete_guild_birthday_in_data(
                    data, guild.id, interaction.user.id, guild_name=guild.name
                )
                if ok:
                    core.save_data(data)
                return ok, data

        deleted, data = await asyncio.to_thread(_del_public_bday)
        if deleted:
            if interaction.message and hasattr(interaction.message, "edit"):
                try:
                    pub_builder = BirthdayBoardView(guild.me or interaction.user, guild, data)
                    pub_embed, pub_file = await pub_builder.build_embed_and_banner(public=True)
                    edit_kw: dict = {"embed": pub_embed, "view": PostedBirthdayBoardView()}
                    if pub_file is not None:
                        edit_kw["attachments"] = [pub_file]
                    await core.edit_v2(interaction.message, **edit_kw)
                except Exception:
                    pass
            await interaction.followup.send(
                f"🗑️ **[{guild.name}]** 서버에서 **{interaction.user.display_name}** ({interaction.user.mention}) 님의 생일 정보가 삭제되었습니다.",
                ephemeral=True,
            )
        else:
            await interaction.followup.send(
                f"ℹ️ **[{guild.name}]** 서버에 **{interaction.user.display_name}**님의 등록된 생일 정보가 없습니다.",
                ephemeral=True,
            )

    @discord.ui.button(
        label="🔄 새로고침",
        style=discord.ButtonStyle.secondary,
        custom_id="norosi:PostedBirthdayBoardView:refresh_public_board_btn",
        row=1,
    )
    async def refresh_public_board_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if guild is None:
            await core.safe_send_response(interaction, "ℹ️ 서버 채널에서 이용해 주세요.", ephemeral=True)
            return
        now_m = time.monotonic()
        last_ts = float(self._guild_refresh_ts.get(guild.id, 0.0) or 0.0)
        if now_m - last_ts < self._REFRESH_COOLDOWN_SEC:
            rem = max(1, int(self._REFRESH_COOLDOWN_SEC - (now_m - last_ts) + 0.99))
            await core.safe_send_response(
                interaction,
                f"⏳ 전광판은 이미 최신 상태입니다. ({rem}초 후 다시 새로고침 가능)",
                ephemeral=True,
            )
            return
        if len(self._guild_refresh_ts) > 500:
            expired_gids = [
                k for k, ts_val in self._guild_refresh_ts.items()
                if (now_m - float(ts_val or 0.0)) >= self._REFRESH_COOLDOWN_SEC
            ]
            for k in expired_gids:
                self._guild_refresh_ts.pop(k, None)
            if len(self._guild_refresh_ts) > 500:
                self._guild_refresh_ts.pop(next(iter(self._guild_refresh_ts)), None)
        self._guild_refresh_ts[guild.id] = now_m
        await core.safe_defer(interaction)

        def _reload() -> dict:
            with core._DATA_LOCK:
                d = core.load_data()
                if core.maybe_migrate_legacy_birthdays_for_guild_in_data(d, guild) > 0:
                    core.save_data(d)
                return d

        data = await asyncio.to_thread(_reload)
        pub_builder = BirthdayBoardView(guild.me or interaction.user, guild, data)
        pub_embed, pub_file = await pub_builder.build_embed_and_banner(public=True)
        edit_kw: dict = {"embed": pub_embed, "view": PostedBirthdayBoardView()}
        if pub_file is not None:
            edit_kw["attachments"] = [pub_file]
        await core.safe_edit_response(interaction, **edit_kw)

    @discord.ui.button(
        label="⏱️ 카운트다운",
        style=discord.ButtonStyle.primary,
        custom_id="norosi:PostedBirthdayBoardView:countdown_detail_btn",
        row=0,
    )
    async def countdown_detail_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if guild is None:
            await core.safe_send_response(interaction, "ℹ️ 서버 채널에서 이용해 주세요.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        cd_view = ServerBirthdayCountdownView(interaction.user, guild, data)
        cd_embed, cd_file = await cd_view.build_embed_and_banner()
        send_kw: dict = {"embed": cd_embed, "view": cd_view, "ephemeral": True}
        if cd_file is not None:
            send_kw["file"] = cd_file
        await core.send_v2(interaction.followup, **send_kw)

    @discord.ui.button(
        label="🎨 테마 전환",
        style=discord.ButtonStyle.secondary,
        custom_id="norosi:PostedBirthdayBoardView:cycle_theme_btn",
        row=1,
    )
    async def cycle_theme_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if guild is None:
            await core.safe_send_response(interaction, "ℹ️ 서버 채널에서 이용해 주세요.", ephemeral=True)
            return
        perms = getattr(interaction.user, "guild_permissions", None)
        if not (perms and (perms.manage_guild or perms.administrator)):
            await core.safe_send_response(
                interaction,
                "🎨 공개 전광판의 서버 기본 테마 변경은 관리자 권한이 필요합니다. 개인 미리보기는 `[⏱️ 카운트다운]` 버튼 안에서 자유롭게 전환해 볼 수 있어요!",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction)

        def _cycle_pub() -> tuple[str, dict]:
            with core._DATA_LOCK:
                d = core.load_data()
                new_t = core.cycle_guild_birthday_theme_in_data(d, guild.id)
                core.save_data(d)
                return new_t, d

        new_theme, data = await asyncio.to_thread(_cycle_pub)
        pub_builder = BirthdayBoardView(guild.me or interaction.user, guild, data)
        pub_embed, pub_file = await pub_builder.build_embed_and_banner(public=True)
        edit_kw: dict = {"embed": pub_embed, "view": PostedBirthdayBoardView()}
        if pub_file is not None:
            edit_kw["attachments"] = [pub_file]
        await core.safe_edit_response(interaction, **edit_kw)
        t_label = core.BIRTHDAY_BOARD_THEMES.get(new_theme, {}).get("label", new_theme)
        try:
            await interaction.followup.send(
                f"🎨 **[{guild.name}]** 공개 생일 전광판 테마가 **{t_label}** 애니메이션 효과로 전환되었습니다!",
                ephemeral=True,
            )
        except Exception:
            pass


async def refresh_posted_birthday_boards(bot, guild_id: int | None = None) -> int:
    """채널에 게시된 생일 전광판 메시지를 최신 상태와 애니메이션 배너로 갱신 (자정 스케줄러 및 서버 생일 변경 시 호출)."""
    data = await asyncio.to_thread(core.load_data)
    posts = core.as_dict(data.get("birthday_board_posts"))
    target_key = str(guild_id) if guild_id else None
    stale: list[str] = []
    updated = 0
    for g_key, rec in list(posts.items()):
        if target_key is not None and str(g_key) != target_key:
            continue
        try:
            guild = bot.get_guild(int(g_key))
            if guild is None or not isinstance(rec, dict):
                stale.append(g_key)
                continue
            ch_id = int(rec.get("channel_id", 0) or 0)
            channel = guild.get_channel(ch_id) or await guild.fetch_channel(ch_id)
            msg = await channel.fetch_message(int(rec.get("message_id", 0) or 0))
            board_builder = BirthdayBoardView(guild.me, guild, data)
            embed, banner_file = await board_builder.build_embed_and_banner(public=True)
            edit_kw: dict = {"embed": embed, "view": PostedBirthdayBoardView()}
            if banner_file is not None:
                edit_kw["attachments"] = [banner_file]
            await core.edit_v2(msg, **edit_kw)
            updated += 1
        except (discord.NotFound, discord.Forbidden):
            stale.append(g_key)
        except Exception as e:
            print(f"⚠️ [생일 전광판 갱신 실패] guild={g_key}: {e}", flush=True)
    if stale:
        def _drop():
            with core._DATA_LOCK:
                d = core.load_data()
                p = core.ensure_dict_path(d, "birthday_board_posts")
                for k in stale:
                    p.pop(k, None)
                core.save_data(d)
        await asyncio.to_thread(_drop)
    return updated


# ==========================================
# 개인 스마트 알리미 모달 & 허브 뷰 (/알림예약)
# ==========================================
class ReminderAddModal(core.SafeModal, title="⏰ 새 스마트 알림 예약"):
    _modal_intro = '지정한 시간 또는 경과 후 개인/채널 알림을 보내는 스마트 알림을 예약합니다.'
    _modal_field_descriptions = {
        'time_input': '예: 10분후, 2시간후, 내일 09:00, 2026-12-31 23:50',
        'content_input': '예약 시간에 받아볼 알림 문구를 입력하세요.',
        'mode_radio': 'DM 또는 현재 채널 등 알림 수신 방식을 선택하세요.',
    }
    def __init__(self, hub_view: "ReminderHubView"):
        super().__init__()
        self.hub_view = hub_view
        self.time_input = discord.ui.TextInput(
            placeholder="예: 30분 뒤, 1시간 20분 후, 15:30, 오후 8시",
            required=True,
            max_length=30,
        )
        self.content_input = discord.ui.TextInput(
            placeholder="예: 라면 불 끄기, 프로세카 협력 라이브, 약 챙겨 먹기",
            required=True,
            max_length=150,
        )
        self.mode_radio = discord.ui.RadioGroup(
            required=True,
            options=[
                discord.RadioGroupOption(label="🔔 채널 + DM 동시 알림 (기본)", value="both", default=True),
                discord.RadioGroupOption(label="🔒 개인 DM으로만 조용히 받기", value="dm"),
                discord.RadioGroupOption(label="📢 현재 채널 멘션으로만 받기", value="channel"),
            ],
        )
        self.add_item(discord.ui.Label(
            text="알림 받을 시간",
            description="예: 30분 뒤, 1시간 20분 후, 15:30, 오후 8시",
            component=self.time_input,
        ))
        self.add_item(discord.ui.Label(text="알림 내용 메모", component=self.content_input))
        self.add_item(discord.ui.Label(text="알림 수신 방식", component=self.mode_radio))

    async def on_submit(self, interaction: discord.Interaction):
        target_dt, parsed_msg = core.parse_natural_reminder_time(self.time_input.value)
        if not target_dt:
            await core.safe_send_response(interaction, f"❌ **시간 입력 오류:** {parsed_msg}", ephemeral=True)
            return

        await core.safe_defer(interaction, ephemeral=True)
        rem_id = f"rem_{uuid.uuid4().hex[:8]}"
        selected_mode = self.mode_radio.value or "both"
        if selected_mode not in ("both", "dm", "channel"):
            selected_mode = "both"

        def _add_modal_rem() -> tuple[dict | None, bool]:
            with core._DATA_LOCK:
                data = core.load_data()
                reminders = data.get("reminders")
                if not isinstance(reminders, list):
                    reminders = []
                    data["reminders"] = reminders
                user_pending = sum(
                    1 for r in reminders
                    if isinstance(r, dict) and r.get("user_id") == interaction.user.id
                )
                if user_pending >= 25:
                    return None, False
                reminders.append({
                    "id": rem_id,
                    "user_id": interaction.user.id,
                    "user_name": interaction.user.display_name,
                    "channel_id": interaction.channel_id or self.hub_view.channel_id or 0,
                    "guild_id": interaction.guild_id or self.hub_view.guild_id or 0,
                    "content": self.content_input.value.strip()[:200],
                    "trigger_ts": target_dt.timestamp(),
                    "trigger_str": target_dt.strftime("%Y-%m-%d %H:%M:%S KST"),
                    "mode": selected_mode,
                    "created_at": core.get_now_datetime_str()
                })
                core.save_data(data)
                return data, True

        data, added = await asyncio.to_thread(_add_modal_rem)
        if not added or data is None:
            await core.safe_send_response(
                interaction,
                "❌ 개인 알림은 동시에 최대 25개까지 예약할 수 있습니다. 완료되거나 불필요한 알림을 삭제한 뒤 다시 시도해 주세요.",
                ephemeral=True,
            )
            return
        self.hub_view.data = data
        self.hub_view.update_select()
        await core.safe_edit_response(interaction, embed=self.hub_view.build_embed(), view=self.hub_view)


class ReminderHubView(core.SafeView):
    _v2_overflow_menus = (
        {
            'row': 1,
            'groups': (
                ('⚙️ 알림 관리', ('notify_prefs_btn', 'refresh_rem_btn')),
                ('⚠️ 비우기', ('clear_all_btn',)),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'notify_prefs_btn': '개인 알림 수신 및 방해금지 설정을 엽니다.',
        'refresh_rem_btn': '예약된 알림 목록을 새로고침합니다.',
        'clear_all_btn': '등록된 모든 알림을 삭제합니다.',
    }
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_hero_cta = ("add_reminder_btn",)
    def __init__(
        self,
        user: discord.abc.User | None = None,
        channel_id: int | None = None,
        guild_id: int | None = None,
        data: dict | None = None,
    ):
        super().__init__(timeout=300)
        self.user = user
        self.channel_id = channel_id
        self.guild_id = guild_id
        self.data = data if isinstance(data, dict) else core.get_cached_data()
        self.update_select()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(
                interaction,
                "❌ 본인의 개인 알림 허브만 조작할 수 있습니다.",
                ephemeral=True,
            )
            return False
        if self.user is None:
            self.user = interaction.user
        return True

    def _get_user_reminders(self) -> list[dict]:
        if not self.user:
            return []
        all_rems = self.data.get("reminders", [])
        if not isinstance(all_rems, list):
            all_rems = []
        my_rems = [r for r in all_rems if isinstance(r, dict) and r.get("user_id") == self.user.id]
        my_rems.sort(key=lambda x: x.get("trigger_ts", 0))
        return my_rems

    def update_select(self):
        my_rems = self._get_user_reminders()
        if not my_rems:
            self.cancel_select.options = [discord.SelectOption(label="대기 중인 예약 알림이 없습니다", value="NONE")]
            self.cancel_select.disabled = True
            self.clear_all_btn.disabled = True
        else:
            opts = []
            for r in my_rems[:25]:
                label = f"[{r.get('trigger_str', '')[:16]}] {r.get('content', '')}"[:95]
                opts.append(discord.SelectOption(label=label, value=r.get("id", "NONE"), emoji="⏰"))
            self.cancel_select.options = opts
            self.cancel_select.disabled = False
            self.clear_all_btn.disabled = False

    def build_embed(self) -> discord.Embed:
        my_rems = self._get_user_reminders()
        now_ts = time.time()
        uname = self.user.display_name if self.user else "유저"

        lines = []
        for idx, r in enumerate(my_rems[:10], start=1):
            rem_sec = max(0, int(r.get("trigger_ts", now_ts) - now_ts))
            h, rem = divmod(rem_sec, 3600)
            m, s = divmod(rem, 60)
            left_str = f"{h}시간 {m}분 후" if h > 0 else (f"{m}분 {s}초 후" if m > 0 else f"{s}초 후")
            lines.append(
                f"**{idx}.** ⏰ **`{r.get('trigger_str', '-')}`** (`{left_str}`)\n"
                f"   └ 📝 내용: **{r.get('content', '')}**"
            )

        list_str = "\n\n".join(lines) if lines else "현재 예약된 개인 알림이 없습니다."

        embed = discord.Embed(
            title=f"⏰ {uname}님의 스마트 개인 알리미 관리 보드",
            description=(
                "상대 시간(`30분 뒤`, `2시간 후`) 또는 지정 시각(`15:30`, `오후 8시`)에 **개인 DM 및 채널 멘션**으로 알림을 발송합니다.\n\n"
                f"### 📋 대기 중인 내 예약 알림 ({len(my_rems)}개)\n{list_str}"
            ),
            color=discord.Color.from_rgb(0, 204, 221),
            timestamp=datetime.datetime.now(core.KST)
        )
        return embed

    @discord.ui.select(
        placeholder="🗑️ 취소(삭제)할 예약 알림을 선택하세요...",
        min_values=1,
        max_values=1,
        options=[discord.SelectOption(label="알림 없음", value="NONE")],
        row=0,
    )
    async def cancel_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        target_id = select.values[0]
        if target_id == "NONE":
            await core.safe_defer(interaction)
            return
        await core.safe_defer(interaction, ephemeral=True)

        def _cancel_rem() -> dict:
            with core._DATA_LOCK:
                data = core.load_data()
                before_list = data.get("reminders", [])
                if not isinstance(before_list, list):
                    before_list = []
                data["reminders"] = [r for r in before_list if isinstance(r, dict) and r.get("id") != target_id]
                core.save_data(data)
                return data

        data = await asyncio.to_thread(_cancel_rem)
        self.data = data
        self.update_select()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="➕ 알림 예약", style=discord.ButtonStyle.primary, row=1)
    async def add_reminder_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, ReminderAddModal(self))

    @discord.ui.button(label="🔔 알림 설정", style=discord.ButtonStyle.secondary, row=1)
    async def notify_prefs_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        prefs = core.get_user_personal_notify_prefs(data, interaction.user.id)
        nv = PersonalNotifySettingsView(interaction.user, prefs=prefs)
        await core.send_v2(interaction.followup, embed=nv.build_embed(), view=nv, ephemeral=True)

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=1)
    async def refresh_rem_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.data = await asyncio.to_thread(core.load_data)
        self.update_select()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🗑️ 전체 비우기", style=discord.ButtonStyle.danger, row=1)
    async def clear_all_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self.confirm_destructive_action(
            interaction,
            "clear_all_reminders",
            "⚠️ **대기 중인 내 모든 개인 예약 알림이 한 번에 삭제됩니다!**\n"
            "정말 비우시려면 **15초 이내에 `[🗑️ 전체 비우기]` 버튼을 한 번 더** 눌러주세요.",
        ):
            return
        await core.safe_defer(interaction)
        uid = interaction.user.id

        def _clear_mine() -> tuple[int, dict]:
            with core._DATA_LOCK:
                data = core.load_data()
                before_list = data.get("reminders", [])
                if not isinstance(before_list, list):
                    before_list = []
                kept = [r for r in before_list if not (isinstance(r, dict) and r.get("user_id") == uid)]
                removed_cnt = len(before_list) - len(kept)
                data["reminders"] = kept
                core.save_data(data)
                return removed_cnt, data

        removed_cnt, data = await asyncio.to_thread(_clear_mine)
        self.data = data
        self.update_select()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        await interaction.followup.send(f"🗑️ 대기 중이던 내 예약 알림 `{removed_cnt}건`을 모두 비웠습니다.", ephemeral=True)


async def setup(bot):
    await bot.add_cog(DDayCog(bot))

