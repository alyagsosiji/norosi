import os
import re
import gc
import sys
import stat
import time
import io
import copy
import math
import json
import shutil
import random
import platform
import threading
import importlib.metadata
try:
    import resource
except ImportError:
    resource = None
import datetime
import asyncio
import discord
from discord import app_commands
from discord.ext import commands, tasks
from typing import Any, Optional, List
import core
import rank_core


def build_user_profile_embed(
    interaction: discord.Interaction,
    target: discord.abc.User,
    data: dict,
    *,
    live_msg_bonus: int = 0,
) -> discord.Embed:
    """멤버의 디스코드 기본 정보·역할·권한·norosi 활동 지표를 안전하게 조립합니다."""
    now_kst = datetime.datetime.now(core.KST)
    raw_created = getattr(target, "created_at", None)
    created_kst = raw_created.astimezone(core.KST) if isinstance(raw_created, datetime.datetime) else now_kst
    created_days = max(0, (now_kst.date() - created_kst.date()).days)
    created_str = f"`{created_kst.strftime('%Y-%m-%d %H:%M')}` (`D+{created_days:,}일`)"

    joined_str = "정보 없음 (DM 또는 서버 미소속)"
    join_rank_str = "-"
    roles_str = "역할 없음"
    top_role_name = "없음"
    boost_str = "미사용"
    perm_badges: list[str] = []

    if interaction.guild and isinstance(target, discord.Member):
        if isinstance(getattr(target, "joined_at", None), datetime.datetime):
            joined_kst = target.joined_at.astimezone(core.KST)
            joined_days = max(0, (now_kst.date() - joined_kst.date()).days)
            joined_str = f"`{joined_kst.strftime('%Y-%m-%d %H:%M')}` (`D+{joined_days:,}일`)"

            sorted_members = sorted(
                [m for m in interaction.guild.members if isinstance(getattr(m, "joined_at", None), datetime.datetime)],
                key=lambda m: m.joined_at,
            )
            rank_idx = next((i for i, m in enumerate(sorted_members, 1) if m.id == target.id), None)
            if rank_idx is not None:
                join_rank_str = f"**`#{rank_idx:,}번째`** / 총 `{interaction.guild.member_count or len(sorted_members):,}명`"
            else:
                join_rank_str = f"총 `{interaction.guild.member_count or 1:,}명` 중"

        member_roles = [r for r in reversed(getattr(target, "roles", []) or []) if getattr(r, "name", "") != "@everyone"]
        if member_roles:
            top_role_name = core.truncate_text(str(member_roles[0].name), 32)
            shown_roles = [r.mention for r in member_roles[:12]]
            rem_cnt = len(member_roles) - len(shown_roles)
            roles_str = (" ".join(shown_roles) + (f" 외 `{rem_cnt}개`" if rem_cnt > 0 else ""))[:1024]

        if isinstance(getattr(target, "premium_since", None), datetime.datetime):
            b_kst = target.premium_since.astimezone(core.KST)
            boost_str = f"💎 부스트 중 (`{b_kst.strftime('%Y-%m-%d')}~`)"

        perms = target.guild_permissions
        if interaction.guild.owner_id == target.id:
            perm_badges.append("👑 서버 소유자")
        elif perms.administrator:
            perm_badges.append("🛡️ 서버 관리자")
        else:
            if perms.manage_guild:
                perm_badges.append("⚙️ 서버 관리")
            if perms.manage_channels:
                perm_badges.append("📢 채널 관리")
            if perms.manage_messages:
                perm_badges.append("🧹 메시지 관리")
            if perms.ban_members or perms.kick_members:
                perm_badges.append("🔨 멤버 추방/차단")

    perm_summary = ", ".join(perm_badges) if perm_badges else "일반 멤버"

    u_key = str(target.id)
    g_key = str(interaction.guild_id or 0)
    profile = core.safe_get_dict(data, "user_profiles", u_key)
    try:
        crystals = max(0, int(profile.get("crystals", 0) or 0))
    except (TypeError, ValueError):
        crystals = 0
    oshi_name = profile.get("oshi") or "미설정"
    partner_id = profile.get("partner_id")
    partner_str = f"<@{partner_id}>" if partner_id else "없음"

    guild_att = core.safe_get_dict(data, "guild_attendance", g_key, u_key)
    try:
        att_total = max(0, int(guild_att.get("total_days", 0) or 0))
        att_streak = max(0, int(guild_att.get("streak", 0) or 0))
    except (TypeError, ValueError):
        att_total, att_streak = 0, 0

    gacha_cards = core.safe_get_dict(data, "gacha_users", core.GLOBAL_GACHA_BUCKET, u_key, "cards")
    unique_cards = len(gacha_cards)
    star4_cards = sum(
        1 for c in gacha_cards.values()
        if isinstance(c, dict)
        and (c.get("rarity_type") in ("rarity_4", "rarity_birthday") or int(c.get("star_num", 1) or 1) >= 4)
    )

    raw_msg_cnt = core.safe_get_dict(data, "server_stats", g_key, "active_users").get(u_key, 0)
    try:
        msg_count = max(0, int(raw_msg_cnt or 0)) + max(0, int(live_msg_bonus or 0))
    except (TypeError, ValueError):
        msg_count = max(0, int(live_msg_bonus or 0))

    guild_obj = getattr(interaction, "guild", None)
    bday_gid = getattr(guild_obj, "id", None) if guild_obj else getattr(interaction, "guild_id", None)
    bday_gname = getattr(guild_obj, "name", None) if guild_obj else None
    bday_info = core.get_user_birthday_in_guild(data, bday_gid, u_key, guild_name=bday_gname)
    bday_str = "미등록 (`/설정` ➔ `👤 개인 3p` ➔ `💑 생일·파트너`)"
    if isinstance(bday_info, dict) and "month" in bday_info and "day" in bday_info:
        try:
            bm = int(bday_info["month"])
            bd = int(bday_info["day"])
            if 1 <= bm <= 12 and 1 <= bd <= 31:
                bday_str = f"`{bm:02d}월 {bd:02d}일` 🎂"
        except (TypeError, ValueError):
            pass

    t_color = getattr(target, "color", None)
    embed_color = t_color if isinstance(t_color, discord.Colour) and t_color != discord.Color.default() else discord.Color.from_rgb(0, 204, 221)
    bot_badge = " 🤖 [BOT]" if getattr(target, "bot", False) else ""

    embed = discord.Embed(
        title=f"🪪 {target.display_name}{bot_badge}님의 상세 멤버 프로필",
        description=(
            f"👤 **유저 멘션:** {target.mention} (`{target.name}`)\n"
            f"🆔 **고유 ID:** `{target.id}` · **권한 등급:** `{perm_summary}`"
        ),
        color=embed_color,
        timestamp=now_kst,
    )
    disp_av = getattr(target, "display_avatar", None)
    if disp_av and getattr(disp_av, "url", None):
        embed.set_thumbnail(url=disp_av.url)

    embed.add_field(
        name="📅 계정 및 서버 가입 이력",
        value=(
            f"• **디스코드 가입일:** {created_str}\n"
            f"• **현재 서버 입장일:** {joined_str}\n"
            f"• **서버 입장 순번:** {join_rank_str}\n"
            f"• **서버 부스트:** {boost_str}"
        ),
        inline=False,
    )
    embed.add_field(
        name=f"🛡️ 보유 역할 정보 (대표: {top_role_name})",
        value=roles_str,
        inline=False,
    )
    embed.add_field(
        name="🌟 세카이 & 서버 활동 지표",
        value=(
            f"• **서버 출석:** 누적 `{att_total:,}일` (연속 `{att_streak:,}일 🔥`)\n"
            f"• **보유 크리스탈:** `💎 {crystals:,}개` · **채팅 활동:** `{msg_count:,}회`\n"
            f"• **수집 캐릭터:** 총 `{unique_cards:,}종` (★4·생일 `{star4_cards:,}종`)\n"
            f"• **내 오시:** `{oshi_name}` · **파트너:** {partner_str} · **생일:** {bday_str}"
        ),
        inline=False,
    )
    embed.set_footer(text=f"요청자: {interaction.user.display_name} · 하단 메뉴로 다른 멤버 전환 및 게임별 프로필 바로가기 지원")
    return embed


class UserProfileInspectView(core.SafeView):
    _v2_overflow_menus = (
        {
            'row': 1,
            'groups': (
                ('🎮 게임·생활 프로필', ('sekai', 'genshin', 'hsr', 'fishing')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'sekai': '해당 멤버의 프로세카 프로필을 엽니다.',
        'genshin': '해당 멤버의 원신 프로필을 엽니다.',
        'hsr': '해당 멤버의 스타레일 프로필을 엽니다.',
        'fishing': '해당 멤버의 낚시 프로필을 엽니다.',
    }
    _v2_hero_cta = ("btn_png_card",)
    def __init__(self, author_id: int = 0, target_user: Optional[discord.abc.User] = None):
        super().__init__(timeout=600)
        self.author_id = author_id
        self.target_user = target_user

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        embeds = getattr(msg, "embeds", None) or []
        if not embeds:
            return
        desc = str(getattr(embeds[0], "description", "") or "")
        m_id = re.search(r"고유 ID:\*\*\s*`(\d+)`", desc)
        if m_id:
            uid = int(m_id.group(1))
            guild = getattr(interaction, "guild", None)
            client = getattr(interaction, "client", None)
            found = (guild.get_member(uid) if guild else None) or (client.get_user(uid) if client else None)
            if found is not None:
                self.target_user = found

    def _resolve_target(self, interaction: discord.Interaction) -> discord.abc.User:
        if self.target_user is not None:
            return self.target_user
        msg = getattr(interaction, "message", None)
        embeds = getattr(msg, "embeds", None) or []
        if embeds:
            desc = str(getattr(embeds[0], "description", "") or "")
            m_id = re.search(r"고유 ID:\*\*\s*`(\d+)`", desc)
            if m_id:
                uid = int(m_id.group(1))
                found = (interaction.guild.get_member(uid) if interaction.guild else None) or interaction.client.get_user(uid)
                if found:
                    self.target_user = found
                    return found
        return interaction.user

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.author_id and interaction.user.id != self.author_id:
            await core.safe_send_response(
                interaction,
                "❌ 명령어를 실행한 본인만 이 프로필 조회 메뉴를 조작할 수 있습니다.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.select(
        cls=discord.ui.UserSelect,
        placeholder="🪪 다른 서버 멤버의 상세 프로필로 전환하기...",
        min_values=1,
        max_values=1,
        row=0,
        custom_id="norosi:UserProfileInspectView:select_member",
    )
    async def select_member(self, sel_inter: discord.Interaction, select: discord.ui.UserSelect):
        try:
            if not select.values:
                await core.safe_send_response(sel_inter, "❌ 조회할 멤버를 선택해 주세요.", ephemeral=True)
                return
            picked = select.values[0]
            if isinstance(picked, (str, int)):
                uid = int(picked) if str(picked).isdigit() else 0
                picked = (sel_inter.guild.get_member(uid) if sel_inter.guild and uid else None) or (
                    sel_inter.client.get_user(uid) if uid else None
                ) or sel_inter.user
            elif sel_inter.guild and not isinstance(picked, discord.Member):
                picked = sel_inter.guild.get_member(picked.id) or picked

            await core.safe_defer(sel_inter)
            self.target_user = picked
            data = await asyncio.to_thread(core.load_data)
            stats_cog = sel_inter.client.get_cog("StatsCog")
            live_bonus = 0
            if stats_cog and hasattr(stats_cog, "_get_live_user_msg_bonus"):
                live_bonus = stats_cog._get_live_user_msg_bonus(sel_inter.guild_id or 0, picked.id)
            embed = build_user_profile_embed(sel_inter, picked, data, live_msg_bonus=live_bonus)
            await core.safe_edit_response(sel_inter, embed=embed, view=self)
        except Exception as e:
            await core.safe_send_response(sel_inter, core.format_user_error(e, action="멤버 프로필 조회"), ephemeral=True)

    @discord.ui.button(label="🪪 통합 카드", style=discord.ButtonStyle.primary, row=1, custom_id="norosi:UserProfileInspectView:png_card")
    async def btn_png_card(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            await core.safe_defer(interaction)
            from cogs import economy
            target = self._resolve_target(interaction)
            await economy._send_profile_card(interaction.followup.send, target, interaction.guild_id or 0)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="통합 프로필 카드 조회"), ephemeral=True)

    @discord.ui.button(label="🎸 프세카", style=discord.ButtonStyle.secondary, row=1, custom_id="norosi:UserProfileInspectView:sekai")
    async def btn_sekai_prof(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            gacha_cog = interaction.client.get_cog("GachaCog")
            target = self._resolve_target(interaction)
            if gacha_cog and hasattr(gacha_cog, "my_profile_cmd"):
                await gacha_cog.my_profile_cmd.callback(gacha_cog, interaction, target)
            else:
                await core.safe_send_response(interaction, "❌ 프로세카 모듈을 찾을 수 없습니다.", ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="프로세카 프로필 조회"), ephemeral=True)

    @discord.ui.button(label="🌠 원신", style=discord.ButtonStyle.secondary, row=1, custom_id="norosi:UserProfileInspectView:genshin")
    async def btn_gi_prof(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            gi_cog = interaction.client.get_cog("GenshinCog")
            target = self._resolve_target(interaction)
            if gi_cog and hasattr(gi_cog, "profile_cmd"):
                await gi_cog.profile_cmd.callback(gi_cog, interaction, 대상=target, 대표캐릭터=None, 상태문구=None)
            else:
                await core.safe_send_response(interaction, "❌ 원신 모듈을 찾을 수 없습니다.", ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="원신 프로필 조회"), ephemeral=True)

    @discord.ui.button(label="🚄 스타레일", style=discord.ButtonStyle.secondary, row=1, custom_id="norosi:UserProfileInspectView:hsr")
    async def btn_hsr_prof(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            hsr_cog = interaction.client.get_cog("HSRCog")
            target = self._resolve_target(interaction)
            if hsr_cog and hasattr(hsr_cog, "profile_cmd"):
                await hsr_cog.profile_cmd.callback(hsr_cog, interaction, 대상=target, 대표캐릭터=None, 상태문구=None)
            else:
                await core.safe_send_response(interaction, "❌ 스타레일 모듈을 찾을 수 없습니다.", ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="스타레일 프로필 조회"), ephemeral=True)

    @discord.ui.button(label="🎣 낚시", style=discord.ButtonStyle.secondary, row=1, custom_id="norosi:UserProfileInspectView:fishing")
    async def btn_fish_prof(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            fish_cog = interaction.client.get_cog("낚시") or interaction.client.get_cog("FishingCog")
            target = self._resolve_target(interaction)
            if fish_cog and hasattr(fish_cog, "fishing_profile_cmd"):
                await fish_cog.fishing_profile_cmd.callback(fish_cog, interaction, 유저=target)
            else:
                await core.safe_send_response(interaction, "❌ 낚시 모듈을 찾을 수 없습니다.", ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="낚시 프로필 조회"), ephemeral=True)


_STAFF_ROLE_PERM_ATTRS = (
    "administrator",
    "manage_guild",
    "manage_channels",
    "manage_roles",
    "manage_messages",
    "kick_members",
    "ban_members",
    "moderate_members",
    "view_audit_log",
    "manage_webhooks",
    "manage_threads",
    "move_members",
    "mute_members",
    "deafen_members",
    "manage_nicknames",
    "manage_events",
    "manage_expressions",
)


def _is_staff_or_privileged_role(role: discord.Role) -> bool:
    """관리·운영·봇 연동 등 일반 이용자 역할이 아닌 권한 역할인지 판별합니다."""
    if getattr(role, "managed", False):
        return True
    perms = getattr(role, "permissions", None)
    if perms is None:
        return True
    return any(bool(getattr(perms, attr, False)) for attr in _STAFF_ROLE_PERM_ATTRS)


def is_channel_public_for_stats(channel, guild: Optional[discord.Guild] = None) -> bool:
    """일반 이용자에게 공개된 채널(또는 공개 채널 내 공개 스레드)인지 판별합니다.

    - 관리자 전용·스태프 전용·1:1 비공개 티켓·비공개 임시음성방·비공개 스레드는 False를 반환합니다.
    - 인증 역할 게이트 서버(@everyone 기본 view_channel=False이고 채널별 명시적 거부가 없는 경우)는
      비관리자 일반 역할이 채널을 볼 수 있을 때만 공개 채널로 인정합니다.
    """
    if channel is None:
        return False
    guild = guild or getattr(channel, "guild", None)
    if guild is None:
        return False

    # 비공개 스레드(private_thread)는 부모 채널 공개 여부와 무관하게 즉시 제외
    if getattr(channel, "type", None) == discord.ChannelType.private_thread:
        return False
    is_priv_fn = getattr(channel, "is_private", None)
    if callable(is_priv_fn):
        try:
            if is_priv_fn():
                return False
        except Exception:
            return False

    # 스레드(공개 스레드·포럼 포스트 등)는 부모 채널 권한을 상속하므로 부모 채널 기준으로 판정
    is_thread = isinstance(channel, discord.Thread) or (
        hasattr(channel, "parent_id") and not hasattr(channel, "overwrites_for")
    )
    if is_thread:
        parent = getattr(channel, "parent", None)
        if parent is None:
            parent_id = getattr(channel, "parent_id", None)
            get_ch_fn = getattr(guild, "get_channel", None)
            if parent_id is not None and callable(get_ch_fn):
                try:
                    parent = get_ch_fn(int(parent_id))
                except Exception:
                    parent = None
        if parent is None:
            return False
        target = parent
    else:
        target = channel

    default_role = getattr(guild, "default_role", None)
    perms_fn = getattr(target, "permissions_for", None)
    if default_role is None or not callable(perms_fn):
        return False

    try:
        ev_perms = perms_fn(default_role)
    except Exception:
        return False

    if bool(getattr(ev_perms, "view_channel", False)):
        return True

    # 인증 역할 게이트 서버 예외:
    # 서버 전역 @everyone 기본 view_channel=False이고 해당 채널에서 @everyone view_channel을 명시 거부하지 않았을 때만
    # 비관리자 일반 역할 중 view_channel=True가 있는지 확인
    ev_base_perms = getattr(default_role, "permissions", None)
    ev_base_can_view = bool(getattr(ev_base_perms, "view_channel", True))
    if ev_base_can_view:
        return False

    ow_fn = getattr(target, "overwrites_for", None)
    if callable(ow_fn):
        try:
            ev_ow = ow_fn(default_role)
        except Exception:
            return False
        if getattr(ev_ow, "view_channel", None) is False:
            return False

    for role in (getattr(guild, "roles", None) or []):
        if role == default_role:
            continue
        is_def_fn = getattr(role, "is_default", None)
        if callable(is_def_fn):
            try:
                if is_def_fn():
                    continue
            except Exception:
                pass
        if _is_staff_or_privileged_role(role):
            continue
        r_base_perms = getattr(role, "permissions", None)
        if not bool(getattr(r_base_perms, "view_channel", False)):
            continue
        try:
            if bool(getattr(perms_fn(role), "view_channel", False)):
                return True
        except Exception:
            continue

    return False


def _resolve_guild_channel(guild: discord.Guild, ch_id: str):
    """저장된 채널 ID 문자열로 길드 내 채널/카테고리/스레드 객체를 안전하게 조회합니다."""
    if not guild:
        return None
    try:
        cid = int(ch_id)
    except (TypeError, ValueError):
        return None

    for getter_name in ("get_channel_or_thread", "get_channel", "get_thread"):
        getter = getattr(guild, getter_name, None)
        if callable(getter):
            try:
                found = getter(cid)
                if found is not None:
                    return found
            except Exception:
                pass

    for list_attr in ("channels", "text_channels", "voice_channels", "stage_channels", "forums", "categories", "threads"):
        for ch in (getattr(guild, list_attr, None) or []):
            if getattr(ch, "id", None) == cid:
                return ch
    return None


def get_stats_excluded_channel_ids(data: Optional[dict], guild_id: int | str | None) -> set[str]:
    """해당 서버에서 관리자가 서버 통계 비공개(집계 제외)로 지정한 채널 ID 집합을 반환합니다."""
    if not isinstance(data, dict) or guild_id is None:
        return set()
    s_stats = core.safe_get_dict(data, "server_stats", str(guild_id))
    raw = s_stats.get("excluded_channels")
    if not isinstance(raw, (list, tuple, set)):
        return set()
    return {str(x).strip() for x in raw if str(x).strip().isdigit()}


def set_stats_excluded_channel_ids(data: dict, guild_id: int | str, channel_ids) -> list[str]:
    """서버 통계 비공개(집계 제외) 채널 ID 목록을 정규화해 저장하고 정렬된 리스트를 반환합니다."""
    s_stats = core.ensure_dict_path(data, "server_stats", str(guild_id))
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in (channel_ids or []):
        cid = str(getattr(item, "id", item) or "").strip()
        if cid.isdigit() and cid not in seen:
            seen.add(cid)
            cleaned.append(cid)
    cleaned.sort()
    s_stats["excluded_channels"] = cleaned
    return cleaned


def is_channel_excluded_for_stats(
    channel,
    data: Optional[dict] = None,
    guild: Optional[discord.Guild] = None,
    *,
    excluded_ids: Optional[set[str]] = None,
) -> bool:
    """
    서버 통계 집계에서 수동으로 비공개(집계 제외) 지정된 채널인지 판별합니다.
    기본값(지정 채널 없음)은 False이며, 서버의 모든 채널을 집계합니다.
    카테고리 또는 부모 채널이 제외 목록에 있으면 하위 채널·스레드도 함께 제외됩니다.
    """
    if channel is None:
        return False
    g = guild or getattr(channel, "guild", None)
    if excluded_ids is None:
        gid = getattr(g, "id", None)
        excluded_ids = get_stats_excluded_channel_ids(data, gid)
    if not excluded_ids:
        return False

    ch_id = getattr(channel, "id", None)
    if ch_id is not None and str(ch_id) in excluded_ids:
        return True

    cat_id = getattr(channel, "category_id", None)
    if cat_id is not None and str(cat_id) in excluded_ids:
        return True

    parent_id = getattr(channel, "parent_id", None)
    if parent_id is not None and str(parent_id) in excluded_ids:
        return True

    parent = getattr(channel, "parent", None)
    if parent is None and parent_id is not None and g is not None:
        parent = _resolve_guild_channel(g, str(parent_id))
    if parent is not None:
        p_id = getattr(parent, "id", None)
        if p_id is not None and str(p_id) in excluded_ids:
            return True
        p_cat_id = getattr(parent, "category_id", None)
        if p_cat_id is not None and str(p_cat_id) in excluded_ids:
            return True

    return False


def _is_stats_admin(user) -> bool:
    """서버 통계 비공개(집계 제외) 채널 설정 권한(서버 관리 권한 또는 봇 소유자)을 확인합니다."""
    if user is None:
        return False
    if core.is_bot_owner_id(getattr(user, "id", None)):
        return True
    perms = getattr(user, "guild_permissions", None)
    return bool(getattr(perms, "administrator", False) or getattr(perms, "manage_guild", False))


def _build_excluded_channel_defaults(guild: Optional[discord.Guild], excluded_ids: set[str]) -> list:
    """현재 서버에 존재하는 제외 채널 ID만 추려 ChannelSelect default_values(최대 25개)로 변환합니다."""
    if not guild or not excluded_ids:
        return []
    defaults = []
    select_default_cls = getattr(discord, "SelectDefaultValue", None)
    select_default_type = getattr(discord, "SelectDefaultValueType", None)
    for cid in sorted(excluded_ids):
        if len(defaults) >= 25:
            break
        if _resolve_guild_channel(guild, cid) is None:
            continue
        try:
            cid_int = int(cid)
        except (TypeError, ValueError):
            continue
        if select_default_cls is not None and select_default_type is not None and hasattr(select_default_type, "channel"):
            defaults.append(select_default_cls(id=cid_int, type=select_default_type.channel))
        elif hasattr(discord, "Object"):
            defaults.append(discord.Object(id=cid_int))
    return defaults


def build_server_stats_embed(
    guild: discord.Guild,
    data: dict,
    timeframe: str = "daily",
    mode: str = "summary",
    *,
    is_admin: bool = True,
) -> discord.Embed:
    """디스코드 길드의 실제 데이터(실시간 멤버, 음성 채널, 출석 현황, 봇 서비스 사용량, 채널별 메시지)를 기반으로 통계를 생성합니다. 관리자가 드롭다운으로 비공개(집계 제외) 지정한 채널만 제외하고 기본적으로 전체 채널을 집계합니다."""
    if not guild:
        embed = discord.Embed(
            title="📊 서버 활성도 통계 안내",
            description="❌ **서버 통계** 기능(`/설정`)은 디스코드 서버(길드) 채널 내에서만 사용할 수 있습니다.",
            color=discord.Color.red()
        )
        return embed

    g_key = str(guild.id)
    g_name = guild.name
    now_kst = datetime.datetime.now(core.KST)
    today_str = core.get_today_str()
    excluded_ids = get_stats_excluded_channel_ids(data, g_key)

    # 1. 실제 서버 기본 제원 (유저 vs 봇 비율 분리)
    g_members = getattr(guild, "members", None) or []
    member_count = getattr(guild, "member_count", 0) or len(g_members) or 1
    if g_members:
        bots_count = sum(1 for m in g_members if getattr(m, "bot", False))
        humans_count = max(0, member_count - bots_count)
        human_pct = round((humans_count / max(1, member_count)) * 100, 1)
        bot_pct = round((bots_count / max(1, member_count)) * 100, 1)
        members_desc = f"`{member_count:,}명` (👤 유저 `{humans_count:,}명` `{human_pct}%` · 🤖 봇 `{bots_count:,}개` `{bot_pct}%`)"
    else:
        bots_count = 0
        humans_count = member_count
        members_desc = f"`{member_count:,}명` (👤 유저 `{humans_count:,}명` · 🤖 봇 `0개`)"

    included_text_chs = [
        ch for ch in (getattr(guild, "text_channels", None) or [])
        if not is_channel_excluded_for_stats(ch, guild=guild, excluded_ids=excluded_ids)
    ]
    included_voice_chs = [
        vc for vc in (
            list(getattr(guild, "voice_channels", None) or [])
            + list(getattr(guild, "stage_channels", None) or [])
        )
        if not is_channel_excluded_for_stats(vc, guild=guild, excluded_ids=excluded_ids)
    ]
    roles_cnt = max(0, len(getattr(guild, "roles", None) or []) - 1)
    boost_cnt = getattr(guild, "premium_subscription_count", 0) or 0
    boost_lvl = getattr(guild, "premium_tier", 0) or 0
    created_at = getattr(guild, "created_at", None)
    created_str = created_at.astimezone(core.KST).strftime("%Y-%m-%d") if created_at else "-"

    # 2. 실시간 음성 채널 접속 인원 (유저 vs 봇 구분 · 비공개 지정 채널만 제외)
    active_voice_chs = [vc for vc in included_voice_chs if hasattr(vc, "members") and len(vc.members) > 0]
    active_voice_humans = sum(sum(1 for m in vc.members if not getattr(m, "bot", False)) for vc in active_voice_chs)
    active_voice_bots = sum(sum(1 for m in vc.members if getattr(m, "bot", False)) for vc in active_voice_chs)
    active_voice_users = active_voice_humans + active_voice_bots
    if active_voice_chs:
        vc_active_str = (
            f"🔊 현재 `{len(active_voice_chs)}개` 채널 · 총 `{active_voice_users:,}명` "
            f"(👤 유저 `{active_voice_humans:,}명` · 🤖 봇 `{active_voice_bots:,}개`)"
        )
        vc_ch_parts = []
        for vc in active_voice_chs[:3]:
            vh = sum(1 for m in vc.members if not getattr(m, "bot", False))
            vb = sum(1 for m in vc.members if getattr(m, "bot", False))
            vc_nm = core.format_channel_display_name(vc); vc_ch_parts.append(f"`#{vc_nm}` (👤{vh} · 🤖{vb})" if vb > 0 else f"`#{vc_nm}` (👤{vh}명)")
        vc_ch_names = ", ".join(vc_ch_parts)
    else:
        vc_active_str = "🔇 현재 음성 채널 통화 멤버 없음 (`👤 0명` · `🤖 0개`)"
        vc_ch_names = "통화 중인 채널 없음"

    # 3. 실제 서버 출석체크 참여 현황 (봇 제외한 실제 유저 수 기준 출석률)
    guild_att = core.safe_get_dict(data, "guild_attendance", g_key)
    total_att_registered = len(guild_att)
    today_att_count = sum(1 for u in guild_att.values() if isinstance(u, dict) and u.get("last_date") == today_str)
    att_denom = max(1, humans_count)
    att_rate = min(100.0, round((today_att_count / att_denom) * 100, 1))
    streak_7_count = sum(1 for u in guild_att.values() if isinstance(u, dict) and u.get("streak", 0) >= 7)

    # 서버 출석 연속 1위 유저
    streak_leader_str = "기록 대기 중"
    if guild_att:
        top_u = max((v for v in guild_att.values() if isinstance(v, dict)), key=lambda x: x.get("streak", 0), default=None)
        if top_u and top_u.get("streak", 0) > 0:
            streak_leader_str = f"`{top_u.get('user_name', '유저')}` (연속 `{top_u.get('streak', 0)}일` 🔥)"

    # 4. 실제 norosi 봇 서비스 활용 지표 (D-Day, 프로세카 가챠 수집)
    ddays_cnt = len(core.filter_guild_ddays(data.get("ddays"), guild))
    g_gacha_all = core.safe_get_dict(data, "gacha_users", core.GLOBAL_GACHA_BUCKET)
    guild_member_ids = {str(m.id) for m in getattr(guild, "members", []) if not getattr(m, "bot", False)}
    if guild_member_ids:
        g_gacha_users = {uid: u for uid, u in g_gacha_all.items() if str(uid) in guild_member_ids and isinstance(u, dict)}
    else:
        g_gacha_users = {uid: u for uid, u in g_gacha_all.items() if isinstance(u, dict)}
    gacha_users_cnt = len(g_gacha_users)
    total_cards_cnt = sum(len(core.as_dict(u.get("cards"))) for u in g_gacha_users.values())

    # 5. 실제 메시지 수량 및 채널별 집계 (기본 전체 집계 · 관리자가 비공개 지정한 채널만 제외)
    s_stats = core.safe_get_dict(data, "server_stats", g_key)
    is_daily = (timeframe == "daily")
    title_time = "일간 (오늘 00:00~현재)" if is_daily else "주간 (최근 7일 누적)"
    now_kst_stats = datetime.datetime.now(core.KST)
    today_str = now_kst_stats.strftime("%Y-%m-%d")
    current_week_key = now_kst_stats.strftime("%Y-W%W")
    is_today_fresh = (str(s_stats.get("today_date") or "") == today_str)
    _wk = str(s_stats.get("week_key") or "")
    is_week_fresh = (not _wk) or (_wk == current_week_key)

    channel_msgs = core.as_dict(s_stats.get("channel_msgs")) if is_today_fresh else {}
    included_channel_entries = []
    excluded_channel_msgs_cnt = 0
    for ch_id, c in channel_msgs.items():
        if not isinstance(c, dict):
            continue
        try:
            c_cnt = max(0, int(c.get("count", 0) or 0))
        except (TypeError, ValueError):
            c_cnt = 0
        if c_cnt <= 0:
            continue
        ch_id_str = str(ch_id)
        ch_obj = _resolve_guild_channel(guild, ch_id_str)
        if ch_id_str in excluded_ids or (
            ch_obj is not None and is_channel_excluded_for_stats(ch_obj, guild=guild, excluded_ids=excluded_ids)
        ):
            excluded_channel_msgs_cnt += c_cnt
        else:
            ch_name = f"#{core.format_channel_display_name(ch_obj)}" if getattr(ch_obj, "name", None) else c.get("name", "#채널")
            included_channel_entries.append({"name": ch_name, "count": c_cnt})

    try:
        today_msgs = (
            max(0, int(s_stats.get("today_msgs", 0) or 0) - excluded_channel_msgs_cnt)
            if is_today_fresh
            else 0
        )
    except (TypeError, ValueError):
        today_msgs = 0
    try:
        weekly_msgs = (
            max(0, int(s_stats.get("weekly_msgs", 0) or 0) - excluded_channel_msgs_cnt)
            if is_week_fresh
            else 0
        )
    except (TypeError, ValueError):
        weekly_msgs = 0
    try:
        total_msgs = max(0, int(s_stats.get("total_msgs", 0) or 0) - excluded_channel_msgs_cnt)
    except (TypeError, ValueError):
        total_msgs = 0
    tot_msgs = today_msgs if is_daily else weekly_msgs

    today_bot_msgs = s_stats.get("today_bot_msgs", 0) if is_today_fresh else 0
    weekly_bot_msgs = s_stats.get("weekly_bot_msgs", 0) if is_week_fresh else 0
    total_bot_msgs = s_stats.get("total_bot_msgs", 0)
    tot_bot_msgs = today_bot_msgs if is_daily else weekly_bot_msgs

    sorted_channels = sorted(
        included_channel_entries,
        key=lambda x: x.get("count", 0),
        reverse=True,
    )

    if sorted_channels:
        sum_ch_cnt = sum(c["count"] for c in sorted_channels)
        tot_denom = max(1, tot_msgs, sum_ch_cnt)
        display_channels = []
        for c in sorted_channels[:3]:
            c_cnt = c["count"]
            pct = round((c_cnt / tot_denom) * 100, 1)
            display_channels.append({"name": c["name"], "count": c_cnt, "percent": pct})
    else:
        display_channels = []
        for ch in included_text_chs[:3]:
            display_channels.append({"name": f"#{core.format_channel_display_name(ch)}", "count": 0, "percent": 0.0})
        if not display_channels:
            display_channels.append({"name": "#채널없음", "count": 0, "percent": 0.0})

    # 6. 시간대별 활동 분포 (실제 수집 데이터 - 유저 채팅 기준)
    hourly_msgs = s_stats.get("hourly_msgs", {}) if is_today_fresh else {}
    h_0_6 = sum(hourly_msgs.get(str(h), 0) for h in range(0, 6))
    h_6_12 = sum(hourly_msgs.get(str(h), 0) for h in range(6, 12))
    h_12_18 = sum(hourly_msgs.get(str(h), 0) for h in range(12, 18))
    h_18_24 = sum(hourly_msgs.get(str(h), 0) for h in range(18, 24))
    h_total = h_0_6 + h_6_12 + h_12_18 + h_18_24

    def make_bar(pct: float, length: int = 10) -> str:
        filled = min(length, max(0, int(round((pct / 100) * length))))
        return "█" * filled + "░" * (length - filled)

    if h_total > 0:
        p_0_6 = round((h_0_6 / h_total) * 100, 1)
        p_6_12 = round((h_6_12 / h_total) * 100, 1)
        p_12_18 = round((h_12_18 / h_total) * 100, 1)
        p_18_24 = round((h_18_24 / h_total) * 100, 1)
        periods = [
            ("00시 ~ 06시 (심야)", p_0_6, h_0_6),
            ("06시 ~ 12시 (오전)", p_6_12, h_6_12),
            ("12시 ~ 18시 (오후)", p_12_18, h_12_18),
            ("18시 ~ 24시 (저녁/야간)", p_18_24, h_18_24)
        ]
        peak_period = max(periods, key=lambda x: x[1])
        peak_str = f"`{peak_period[0]}` (`[{make_bar(peak_period[1])}] {peak_period[1]}%` Peak · `{peak_period[2]:,}개`)"
    else:
        p_0_6 = p_6_12 = p_12_18 = p_18_24 = 0.0
        peak_str = "`실시간 메시지 수집 대기 중`"

    # 메시지 표시 문자열 (유저 vs 봇 분리 표기)
    if tot_msgs > 0 or tot_bot_msgs > 0:
        msg_val_str = (
            f"👤 유저 `{tot_msgs:,}개` · 🤖 봇 `{tot_bot_msgs:,}개` "
            f"*(누적 👤 `{total_msgs:,}` · 🤖 `{total_bot_msgs:,}`)*"
        )
    else:
        msg_val_str = "`👤 0개 · 🤖 0개` *(실시간 채팅 수집 대기 중)*"

    if is_admin:
        footer_text = (
            f"🔒 비공개(집계 제외) 지정 채널 {len(excluded_ids)}개 제외 중 · 아래 드롭다운에서 변경 가능"
            if excluded_ids
            else "📊 전체 채널 집계 중 · 아래 드롭다운에서 비공개(집계 제외) 채널을 따로 지정할 수 있습니다."
        )
    else:
        footer_text = (
            f"🔒 비공개(집계 제외) 채널 {len(excluded_ids)}개 제외 중 · 실시간 서버 통계"
            if excluded_ids
            else "📊 서버 전체 채널 실시간 통계 집계 중"
        )

    if mode == "summary":
        top_ch_desc = (
            f"`{display_channels[0]['name']}` (`{display_channels[0]['count']:,}개` / `{display_channels[0]['percent']}%`)"
            if sorted_channels else f"`{display_channels[0]['name']}` *(메시지 대기 중)*"
        )

        embed = discord.Embed(
            title=f"📊 [{g_name}] {title_time} 서버 실제 활성도 요약 보드",
            description=(
                f"🏠 **서버 멤버:** {members_desc}\n"
                f"📢 **채널 현황:** 텍스트 `{len(included_text_chs)}개` · 음성 `{len(included_voice_chs)}개` · 역할 `{roles_cnt}개` (부스트 `Lv.{boost_lvl} / {boost_cnt}개`)\n"
                f"📅 **기준 일시:** `{now_kst.strftime('%Y-%m-%d %H:%M KST')}`\n\n"
                f"💬 **채팅 메시지량:** {msg_val_str}\n"
                f"🔊 **음성채널 실시간 현황:** {vc_active_str}\n"
                f"📅 **오늘 출석 참여율:** `{att_rate}%` (`{today_att_count:,}` / 👤 유저 `{humans_count:,}명` · 누적 등록 `{total_att_registered:,}명`)\n\n"
                f"🏆 **최다 활성 채널 1위 (유저 기준):** {top_ch_desc}\n"
                f"🔥 **최고 활성 시간대 (유저 기준):** {peak_str}\n\n"
                f"🤖 **서버 내 봇 기능 활용:** D-Day `{ddays_cnt}개` · 가챠 수집가 `{gacha_users_cnt}명` (카드 `{total_cards_cnt:,}장` 보유)"
            ),
            color=discord.Color.from_rgb(0, 204, 221),
            timestamp=now_kst
        )
        embed.set_footer(text=footer_text)
        return embed
    else:
        # Detailed Mode Embed
        ch_lines = []
        for idx, ch in enumerate(display_channels, start=1):
            if sorted_channels:
                ch_lines.append(f"**{idx}위.** `{ch['name']}` — `{ch['count']:,}개` (`{ch['percent']}%`)")
            else:
                ch_lines.append(f"• `{ch['name']}` — `대기 중`")

        graph_lines = [
            f"00시 ~ 06시: [{make_bar(p_0_6)}] {p_0_6:4.1f}% ({h_0_6:,}개) (새벽 심야)",
            f"06시 ~ 12시: [{make_bar(p_6_12)}] {p_6_12:4.1f}% ({h_6_12:,}개) (오전 등교/출근)",
            f"12시 ~ 18시: [{make_bar(p_12_18)}] {p_12_18:4.1f}% ({h_12_18:,}개) (오후 활동)",
            f"18시 ~ 24시: [{make_bar(p_18_24)}] {p_18_24:4.1f}% ({h_18_24:,}개) (저녁/야간 핫타임)"
        ]

        embed = discord.Embed(
            title=f"📜 [{g_name}] {title_time} 서버 심층 활성도 상세 리포트",
            description=(
                f"🏠 **서버 총원:** {members_desc} · **개설일:** `{created_str}`\n"
                f"📢 **채널 구성:** 텍스트 `{len(included_text_chs)}개` · 음성 `{len(included_voice_chs)}개` · 역할 `{roles_cnt}개`\n"
                f"💎 **서버 부스트:** `레벨 {boost_lvl}` (`{boost_cnt}개` 부스트 활성)\n\n"
                f"💬 **1. 채팅량 (유저 vs 봇) & 채널별 점유율:**\n"
                f"• 기간 채팅량: {msg_val_str}\n" + "\n".join(ch_lines) + "\n\n"
                f"🔊 **2. 음성 세션 실시간 데이터:**\n"
                f"• 실시간 통화 인원: 총 `{active_voice_users:,}명` (👤 유저 `{active_voice_humans:,}명` · 🤖 봇 `{active_voice_bots:,}개`)\n"
                f"• 통화 진행 채널: {vc_ch_names}\n\n"
                f"📅 **3. 출석 마일스톤 참여 현황 (유저 기준):**\n"
                f"• 오늘 출석률: `{att_rate}%` (`{today_att_count:,}` / 👤 `{humans_count:,}명` 완료)\n"
                f"• 연속 출석 7일 이상 보유 유저: `{streak_7_count:,}명`\n"
                f"• 서버 최장 연속 출석자: {streak_leader_str}\n\n"
                f"🔥 **4. 24시간대별 실제 유저 채팅 분포 타임라인:**\n" + "\n".join([f"`{g}`" for g in graph_lines]) + "\n\n"
                f"🤖 **5. norosi 서비스 연동 현황:**\n"
                f"• 서버 전용 D-Day 일정: `{ddays_cnt}개`\n"
                f"• 프로세카 가챠 이용 유저: `{gacha_users_cnt}명` (총 `{total_cards_cnt:,}장` 보유)"
            ),
            color=discord.Color.gold(),
            timestamp=now_kst
        )
        embed.set_footer(text=footer_text)
        return embed


class ServerStatsExcludedChannelsSelect(discord.ui.ChannelSelect):
    def __init__(self, guild: Optional[discord.Guild] = None, excluded_ids: Optional[set[str]] = None):
        excl_set = set(excluded_ids or ())
        placeholder = (
            f"🔒 비공개(집계 제외) 채널 설정 ({len(excl_set)}개 제외 중 · 관리자)"
            if excl_set
            else "🔒 비공개(집계 제외) 채널 선택 (현재 없음 · 관리자)"
        )
        defaults = _build_excluded_channel_defaults(guild, excl_set)
        kwargs = {
            "placeholder": placeholder,
            "channel_types": [
                discord.ChannelType.text,
                discord.ChannelType.voice,
                discord.ChannelType.forum,
                discord.ChannelType.news,
                discord.ChannelType.stage_voice,
                discord.ChannelType.category,
            ],
            "min_values": 0,
            "max_values": 25,
            "row": 1,
            "custom_id": "norosi:ServerStatsDashboardView:excluded_channels_select",
        }
        if defaults:
            kwargs["default_values"] = defaults
        try:
            super().__init__(**kwargs)
        except TypeError:
            kwargs.pop("default_values", None)
            super().__init__(**kwargs)

    async def callback(self, interaction: discord.Interaction):
        view = self.view
        if not isinstance(view, ServerStatsDashboardView):
            await core.safe_send_response(
                interaction,
                "❌ 통계 대시보드 상태를 불러오지 못했습니다. `/서버통계`를 다시 열어주세요.",
                ephemeral=True,
            )
            return
        await view._handle_excluded_channels_update(interaction, list(getattr(self, "values", None) or []))


class ServerStatsDashboardView(core.SafeView):
    _v2_overflow_mode = "none"
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_hero_cta = ('toggle_mode_btn',)
    _ADMIN_COMPONENT_IDS = {
        "norosi:ServerStatsDashboardView:excluded_channels_select",
        "norosi:ServerStatsDashboardView:clear_excluded_btn",
    }

    def __init__(
        self,
        guild: Optional[discord.Guild] = None,
        data: Optional[dict] = None,
        timeframe: str = "daily",
        mode: str = "summary",
        user: Optional[discord.User] = None,
    ):
        super().__init__(timeout=600)
        self.guild = guild
        self.data = data if isinstance(data, dict) else {}
        self.timeframe = "weekly" if timeframe == "weekly" else "daily"
        self.mode = "detailed" if mode == "detailed" else "summary"
        self.user = user
        self._viewer_is_admin: Optional[bool] = None
        self.excluded_select: Optional[ServerStatsExcludedChannelsSelect] = None
        if self._can_manage_exclusions():
            initial_excl = get_stats_excluded_channel_ids(self.data, getattr(self.guild, "id", None))
            self.excluded_select = ServerStatsExcludedChannelsSelect(self.guild, initial_excl)
            self.add_item(self.excluded_select)
        else:
            # 일반 유저에게는 제외채널 드롭다운 및 초기화 버튼을 아예 노출하지 않음
            if getattr(self, "clear_excluded_btn", None) in self.children:
                self.remove_item(self.clear_excluded_btn)
        self._update_button_styles()

    def _can_manage_exclusions(self) -> bool:
        """서버 관리자(또는 재기동 복원용 user=None 초기 상태)에게만 제외채널 대시보드 컨트롤을 노출합니다."""
        if self._viewer_is_admin is not None:
            return self._viewer_is_admin
        if self.user is None:
            return True
        return _is_stats_admin(self.user)

    def _restore_from_message(self, interaction: discord.Interaction):
        if self.guild is None and getattr(interaction, "guild", None) is not None:
            self.guild = interaction.guild
        if not self.data:
            self.data = core.get_cached_data_ro()
        inter_user = getattr(interaction, "user", None)
        if inter_user is not None:
            self._viewer_is_admin = _is_stats_admin(inter_user)
        if not self._can_manage_exclusions():
            if getattr(self, "excluded_select", None) is not None and self.excluded_select in self.children:
                self.remove_item(self.excluded_select)
            self.excluded_select = None
            if getattr(self, "clear_excluded_btn", None) in self.children:
                self.remove_item(self.clear_excluded_btn)
        msg = getattr(interaction, "message", None)
        if msg:
            for row in getattr(msg, "components", []) or []:
                for comp in getattr(row, "children", []) or []:
                    lbl = getattr(comp, "label", "") or ""
                    if "요약 보기" in lbl:
                        self.mode = "detailed"
                    elif "상세 리포트" in lbl:
                        self.mode = "summary"
                    elif "일간 통계" in lbl:
                        self.timeframe = "weekly"
                    elif "주간 통계" in lbl:
                        self.timeframe = "daily"
        self._update_button_styles()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.guild is None and getattr(interaction, "guild", None) is not None:
            self.guild = interaction.guild
        raw_data = getattr(interaction, "data", None)
        cid = str(raw_data.get("custom_id") or "") if isinstance(raw_data, dict) else ""
        if cid in self._ADMIN_COMPONENT_IDS:
            if not _is_stats_admin(getattr(interaction, "user", None)):
                await core.safe_send_response(
                    interaction,
                    "❌ 비공개(집계 제외) 채널 설정은 **서버 관리자** (`서버 관리` 권한)만 변경할 수 있습니다.",
                    ephemeral=True,
                )
                return False
            return True
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 대시보드를 연 당사자만 조작할 수 있습니다.", ephemeral=True)
            return False
        return True

    def build_embed(self) -> discord.Embed:
        return build_server_stats_embed(
            self.guild,
            self.data,
            self.timeframe,
            self.mode,
            is_admin=self._can_manage_exclusions(),
        )

    def _update_button_styles(self):
        self.toggle_mode_btn.label = "📊 요약 보기" if self.mode == "detailed" else "📜 상세 리포트"
        self.toggle_time_btn.label = "📅 주간 통계" if self.timeframe == "daily" else "📅 일간 통계"
        excl_ids = get_stats_excluded_channel_ids(self.data, getattr(self.guild, "id", None))
        if getattr(self, "excluded_select", None) is not None:
            self.excluded_select.placeholder = (
                f"🔒 비공개(집계 제외) 채널 설정 ({len(excl_ids)}개 제외 중 · 관리자)"
                if excl_ids
                else "🔒 비공개(집계 제외) 채널 선택 (현재 없음 · 관리자)"
            )
            defaults = _build_excluded_channel_defaults(self.guild, excl_ids)
            try:
                self.excluded_select.default_values = defaults
            except Exception:
                pass
        if getattr(self, "clear_excluded_btn", None) is not None and self.clear_excluded_btn in self.children:
            self.clear_excluded_btn.disabled = (len(excl_ids) == 0)

    async def _handle_excluded_channels_update(self, interaction: discord.Interaction, selected_channels: list):
        if not _is_stats_admin(getattr(interaction, "user", None)):
            await core.safe_send_response(
                interaction,
                "❌ 비공개(집계 제외) 채널 설정은 **서버 관리자** (`서버 관리` 권한)만 변경할 수 있습니다.",
                ephemeral=True,
            )
            return
        guild = self.guild or getattr(interaction, "guild", None)
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버 정보를 확인할 수 없습니다.", ephemeral=True)
            return
        self.guild = guild
        await core.safe_defer(interaction)

        stats_cog = next((c for c in getattr(getattr(interaction, "client", None), "cogs", {}).values() if hasattr(c, "_flush_msg_stats")), None)
        if stats_cog:
            await stats_cog._flush_msg_stats()

        def _save_excluded():
            with core._DATA_LOCK:
                d = core.load_data()
                saved_ids = set_stats_excluded_channel_ids(d, guild.id, selected_channels)
                core.save_data(d)
                return d, saved_ids

        self.data, saved_ids = await asyncio.to_thread(_save_excluded)
        self._update_button_styles()
        embed = self.build_embed()
        await core.safe_edit_response(interaction, embed=embed, view=self)

        if saved_ids:
            preview = ", ".join(f"<#{cid}>" for cid in saved_ids[:10])
            extra = f" 외 `{len(saved_ids) - 10}개`" if len(saved_ids) > 10 else ""
            notice = (
                f"🔒 **비공개(집계 제외) 채널 {len(saved_ids)}개**가 적용되었습니다.\n"
                f"• 제외 대상: {preview}{extra}\n"
                f"• 지정된 채널(카테고리 지정 시 하위 채널·스레드 포함)은 서버 통계 집계에서 제외됩니다."
            )
        else:
            notice = "🔓 **비공개(집계 제외) 채널 지정이 해제**되었습니다. 이제 서버의 **모든 채널**이 통계에 집계됩니다."
        await core.safe_send_response(interaction, notice, ephemeral=True)

    @discord.ui.button(label="📜 상세 리포트", style=discord.ButtonStyle.primary, row=0)
    async def toggle_mode_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.mode = "summary" if self.mode == "detailed" else "detailed"
        self._update_button_styles()
        embed = self.build_embed()
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="📅 주간 통계", style=discord.ButtonStyle.secondary, row=0)
    async def toggle_time_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.timeframe = "weekly" if self.timeframe == "daily" else "daily"
        self._update_button_styles()
        embed = self.build_embed()
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="🔄 데이터 새로고침", style=discord.ButtonStyle.success, row=0)
    async def refresh_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        stats_cog = next((c for c in getattr(getattr(interaction, "client", None), "cogs", {}).values() if hasattr(c, "_flush_msg_stats")), None)
        if stats_cog:
            await stats_cog._flush_msg_stats()
        self.data = await asyncio.to_thread(core.load_data)
        self._update_button_styles()
        embed = self.build_embed()
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(
        label="🔓 제외 채널 초기화",
        style=discord.ButtonStyle.secondary,
        row=2,
        custom_id="norosi:ServerStatsDashboardView:clear_excluded_btn",
    )
    async def clear_excluded_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._handle_excluded_channels_update(interaction, [])


# ==========================================
# 🏆 채팅 · 음성 활동 랭크 (/랭크) 임베드 & 뷰
# ==========================================
RANK_LEADERBOARD_PER_PAGE = 8


def _format_rank_excluded_summary(guild: Optional[discord.Guild], excluded_ids: set[str], max_show: int = 8) -> str:
    if not excluded_ids:
        return "없음 (서버 전체 채널·카테고리 집계 중)"
    sorted_ids = sorted(excluded_ids, key=lambda x: int(x) if str(x).isdigit() else 0)
    labels: list[str] = []
    for cid in sorted_ids[:max_show]:
        ch = None
        if guild is not None and str(cid).isdigit():
            try:
                ch = guild.get_channel(int(cid))
            except Exception:
                ch = None
        if ch is not None:
            ch_type = getattr(ch, "type", None)
            if ch_type == discord.ChannelType.category:
                labels.append(f"📁 {getattr(ch, 'name', cid)}")
            else:
                labels.append(f"<#{cid}>")
        else:
            labels.append(f"<#{cid}>")
    extra = f" 외 `{len(sorted_ids) - max_show}개`" if len(sorted_ids) > max_show else ""
    return ", ".join(labels) + extra


def build_user_rank_embed(
    guild: Optional[discord.Guild],
    data: dict,
    target: Optional[discord.abc.User],
    *,
    live_chat_map: Optional[dict] = None,
    live_voice_map: Optional[dict] = None,
    has_card_image: bool = False,
    is_admin: bool = False,
    summary: Optional[dict] = None,
    card_filename: str = "rank_card.png",
) -> discord.Embed:
    """특정 멤버의 종합·채팅·음성 활동 랭크 대시보드 임베드(랭크 카드 포함)를 생성합니다."""
    guild_name = getattr(guild, "name", None) or "현재 서버"
    guild_id = getattr(guild, "id", 0) or 0
    t_id = getattr(target, "id", 0) or 0
    t_name = getattr(target, "display_name", None) or getattr(target, "name", None) or "멤버"

    if not (isinstance(summary, dict) and "total_info" in summary and "chat_info" in summary and "voice_info" in summary):
        summary = rank_core.get_user_rank_summary(
            data,
            guild_id,
            t_id,
            display_name=t_name,
            live_chat_map=live_chat_map,
            live_voice_map=live_voice_map,
        )
    total_info = summary["total_info"]
    chat_info = summary["chat_info"]
    voice_info = summary["voice_info"]

    t_rank = summary.get("total_rank")
    c_rank = summary.get("chat_rank")
    v_rank = summary.get("voice_rank")
    t_users = summary.get("total_ranked_users", 0)
    c_users = summary.get("chat_ranked_users", 0)
    v_users = summary.get("voice_ranked_users", 0)

    total_rank_txt = f"`#{t_rank:,}위` / `{t_users:,}명`" if t_rank else "순위권 외"

    voice_dur_txt = rank_core.format_voice_duration(summary["voice_seconds"])
    live_v = int(summary.get("live_voice_seconds", 0) or 0)
    live_badge = " · 🟢 통화 중" if live_v > 0 else ""

    tier_rgb = rank_core.get_rank_tier_color(total_info["level"])
    excl_ids = rank_core.get_rank_excluded_channel_ids(data, guild_id)
    excl_chip = f" · 🔒 제외 `{len(excl_ids)}개`" if excl_ids else ""

    if has_card_image:
        embed = discord.Embed(
            title=f"🪪 {t_name} 님의 활동 랭크",
            description=(
                f"{total_info['tier_label']} · **Lv.{total_info['level']}** · 🏆 종합 {total_rank_txt}"
                f"{live_badge}{excl_chip}"
            ),
            color=discord.Color.from_rgb(*tier_rgb),
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.set_image(url=f"attachment://{card_filename}")
    else:
        rem_xp = max(0, int(total_info["next_xp"]) - int(total_info["cur_xp"]))
        embed = discord.Embed(
            title=f"🪪 {t_name} 님의 활동 랭크",
            description=(
                f"🎖️ **종합 등급:** {total_info['tier_label']} · **Lv.{total_info['level']}** · 🏆 {total_rank_txt}\n"
                f"`{total_info['progress_bar']}` `{total_info['cur_xp']:,} / {total_info['next_xp']:,} XP` (`{total_info['pct']:.1f}%`)\n"
                f"✨ **누적 총 경험치:** `{summary['total_xp']:,} XP` · 다음 레벨까지 `{rem_xp:,} XP`"
            ),
            color=discord.Color.from_rgb(*tier_rgb),
            timestamp=datetime.datetime.now(core.KST),
        )
        avatar = getattr(target, "display_avatar", None)
        if avatar is not None and getattr(avatar, "url", None):
            embed.set_thumbnail(url=avatar.url)

        chat_rank_full = f"`#{c_rank:,}위` / `{c_users:,}명`" if c_rank else "미집계"
        voice_rank_full = f"`#{v_rank:,}위` / `{v_users:,}명`" if v_rank else "미집계"
        embed.add_field(
            name="💬 채팅 랭크",
            value=(
                f"• **유효 채팅:** `{summary['chat_count']:,}회` ({chat_rank_full})\n"
                f"• **레벨:** {chat_info['tier_emoji']} **Lv.{chat_info['level']}** · `{summary['chat_xp']:,} XP`\n"
                f"• `{chat_info['progress_bar']}` `{chat_info['pct']:.1f}%`"
            ),
            inline=True,
        )
        embed.add_field(
            name=f"🔊 음성 랭크{live_badge}",
            value=(
                f"• **음성 시간:** `{voice_dur_txt}` ({voice_rank_full})\n"
                f"• **레벨:** {voice_info['tier_emoji']} **Lv.{voice_info['level']}** · `{summary['voice_xp']:,} XP`\n"
                f"• `{voice_info['progress_bar']}` `{voice_info['pct']:.1f}%`"
            ),
            inline=True,
        )
        excl_summary = _format_rank_excluded_summary(guild, excl_ids, max_show=5)
        embed.add_field(
            name="🛡️ 집계 기준 · 도배 방지",
            value=(
                f"• **채팅:** `{int(rank_core.CHAT_COOLDOWN_SEC)}초` 쿨다운 · `{int(rank_core.CHAT_DUPLICATE_WINDOW_SEC)}초` 중복·단문자·반복 차단\n"
                f"• **음성:** 분당 `{rank_core.VOICE_XP_PER_MINUTE} XP` (AFK·봇·5초 미만 제외) · 제외 `{len(excl_ids)}개`: {excl_summary}"
            ),
            inline=False,
        )

    guild_icon = getattr(getattr(guild, "icon", None), "url", None)
    if guild_icon:
        embed.set_author(name=f"{guild_name} · 활동 랭크 대시보드", icon_url=guild_icon)
    else:
        embed.set_author(name=f"{guild_name} · 활동 랭크 대시보드")

    footer_tail = " · ⚙️ 제외채널 설정 (관리자)" if is_admin else ""
    embed.set_footer(text=f"ID {t_id} · 하단 버튼으로 종합·채팅·음성 순위표 전환{footer_tail}")
    return embed


def _escape_rank_display_name(name: str, max_len: int = 16) -> str:
    """순위표 닉네임의 개행·제어문자 제거, 길이 축약 및 디스코드 마크다운 이스케이프 처리."""
    cleaned = re.sub(r"[\r\n\t]+", " ", str(name or "멤버")).strip()
    cleaned = core.truncate_text(cleaned or "멤버", max_len)
    for ch in ("\\", "*", "_", "`", "~", "|"):
        cleaned = cleaned.replace(ch, f"\\{ch}")
    return cleaned


def build_rank_leaderboard_embed(
    guild: Optional[discord.Guild],
    data: dict,
    *,
    board_type: str = "total",
    page: int = 0,
    viewer_id: int = 0,
    viewer_is_self: bool = True,
    viewer_name: Optional[str] = None,
    live_chat_map: Optional[dict] = None,
    live_voice_map: Optional[dict] = None,
    is_admin: bool = False,
) -> tuple[discord.Embed, int, int]:
    """서버 종합/채팅/음성 순위표 임베드를 생성하고 (embed, safe_page, total_pages)를 반환합니다."""
    guild_name = getattr(guild, "name", None) or "현재 서버"
    guild_id = getattr(guild, "id", 0) or 0
    sort_key = board_type if board_type in ("total", "chat", "voice") else "total"

    ranked = rank_core.compute_guild_rankings(
        data,
        guild_id,
        live_chat_map=live_chat_map,
        live_voice_map=live_voice_map,
        sort_by=sort_key,
    )

    total_pages = max(1, (len(ranked) + RANK_LEADERBOARD_PER_PAGE - 1) // RANK_LEADERBOARD_PER_PAGE)
    safe_page = max(0, min(int(page), total_pages - 1))
    start_idx = safe_page * RANK_LEADERBOARD_PER_PAGE
    chunk = ranked[start_idx : start_idx + RANK_LEADERBOARD_PER_PAGE]

    meta = {
        "total": ("🏆 종합 활동 랭크 순위", discord.Color.from_rgb(250, 204, 21), "채팅 XP + 음성 XP 합산 기준"),
        "chat": ("💬 채팅 활동 랭크 순위", discord.Color.from_rgb(56, 189, 248), "도배 방지 통과 유효 채팅 기준"),
        "voice": ("🔊 음성 활동 랭크 순위", discord.Color.from_rgb(52, 211, 153), "음성·스테이지 누적 시간 기준"),
    }[sort_key]

    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    podium_lines: list[str] = []
    rest_lines: list[str] = []
    self_tag = " `나`" if viewer_is_self else " `조회`"
    for i, entry in enumerate(chunk, start=start_idx + 1):
        uid = entry["user_id"]
        display = entry["name"]
        if guild is not None and uid.isdigit():
            mem = guild.get_member(int(uid))
            if mem is not None:
                display = mem.display_name
        safe_name = _escape_rank_display_name(display, 16)
        badge = medals.get(i, f"`{i:02d}`")
        me_mark = self_tag if viewer_id and uid == str(viewer_id) else ""
        voice_dur = rank_core.format_voice_duration(entry["voice_seconds"])

        if sort_key == "chat":
            c_lv = entry["chat_info"]
            line = (
                f"{badge} **{safe_name}**{me_mark} — 💬 **{entry['chat_count']:,}회** · {c_lv['tier_emoji']} Lv.{c_lv['level']}\n"
                f"-# ✨ {entry['chat_xp']:,} XP · 다음 레벨 {c_lv['pct']:.0f}%"
            )
        elif sort_key == "voice":
            v_lv = entry["voice_info"]
            live_dot = " 🟢" if entry.get("live_voice_seconds", 0) > 0 else ""
            line = (
                f"{badge} **{safe_name}**{live_dot}{me_mark} — 🔊 **{voice_dur}** · {v_lv['tier_emoji']} Lv.{v_lv['level']}\n"
                f"-# ✨ {entry['voice_xp']:,} XP · 다음 레벨 {v_lv['pct']:.0f}%"
            )
        else:
            t_lv = entry["total_info"]
            line = (
                f"{badge} **{safe_name}**{me_mark} — {t_lv['tier_emoji']} **Lv.{t_lv['level']}** · **{entry['total_xp']:,} XP**\n"
                f"-# 💬 {entry['chat_count']:,}회 · 🔊 {voice_dur}"
            )

        if i <= 3:
            podium_lines.append(line)
        else:
            rest_lines.append(line)

    sections: list[str] = []
    if podium_lines:
        sections.append("**🏅 TOP 3**\n" + "\n\n".join(podium_lines))
    if rest_lines:
        header = "**📋 전체 순위**\n" if podium_lines else ""
        sections.append(header + "\n".join(rest_lines))
    if sections:
        body = "\n\n".join(sections)
    else:
        body = "✨ 아직 집계된 활동 기록이 없습니다. 채팅을 나누거나 음성 채널에 참여해 첫 랭커가 되어 보세요!"

    embed = discord.Embed(
        title=f"{meta[0]}",
        description=f"📌 {meta[2]} · 👥 참여 **{len(ranked):,}명**\n\n{body}",
        color=meta[1],
        timestamp=datetime.datetime.now(core.KST),
    )
    guild_icon = getattr(getattr(guild, "icon", None), "url", None)
    if guild_icon:
        embed.set_author(name=f"{guild_name} · 활동 랭크 순위표", icon_url=guild_icon)
    else:
        embed.set_author(name=f"{guild_name} · 활동 랭크 순위표")

    if viewer_id:
        my_idx = next((idx for idx, e in enumerate(ranked) if e["user_id"] == str(viewer_id)), None)
        if my_idx is not None:
            my_row = ranked[my_idx]
            r_num = my_row["total_rank"] if sort_key == "total" else (my_row["chat_rank"] if sort_key == "chat" else my_row["voice_rank"])
            top_pct = (r_num / len(ranked) * 100.0) if ranked else 100.0
            pct_txt = f"상위 {top_pct:.0f}%" if top_pct >= 1.0 else "상위 1%"
            gap_txt = ""
            if my_idx > 0:
                prev_row = ranked[my_idx - 1]
                if sort_key == "chat":
                    gap = max(1, int(prev_row["chat_xp"]) - int(my_row["chat_xp"]))
                    gap_txt = f" · ⬆️ 앞 순위까지 `{gap:,} XP`"
                elif sort_key == "voice":
                    gap_s = max(1, int(prev_row["voice_seconds"]) - int(my_row["voice_seconds"]))
                    gap_txt = f" · ⬆️ 앞 순위까지 `{rank_core.format_voice_duration(gap_s)}`"
                else:
                    gap = max(1, int(prev_row["total_xp"]) - int(my_row["total_xp"]))
                    gap_txt = f" · ⬆️ 앞 순위까지 `{gap:,} XP`"
            rank_field_title = (
                "📍 내 현재 순위"
                if viewer_is_self
                else f"📍 {core.truncate_text(viewer_name or my_row['name'], 18)} 님의 현재 순위"
            )
            embed.add_field(
                name=rank_field_title,
                value=(
                    f"**#{r_num:,}위** / {len(ranked):,}명 ({pct_txt}){gap_txt}\n"
                    f"-# 💬 {my_row['chat_count']:,}회 · 🔊 {rank_core.format_voice_duration(my_row['voice_seconds'])} · ✨ {my_row['total_xp']:,} XP"
                ),
                inline=False,
            )

    excl_ids = rank_core.get_rank_excluded_channel_ids(data, guild_id)
    excl_note = f" · 제외 {len(excl_ids)}개" if (excl_ids or is_admin) else ""
    embed.set_footer(
        text=f"ID {viewer_id} · 페이지 {safe_page + 1} / {total_pages} · 도배 방지 적용{excl_note}"
    )
    return embed, safe_page, total_pages


def build_rank_settings_embed(guild: Optional[discord.Guild], data: dict) -> discord.Embed:
    """관리자 전용 랭크 집계 제외 채널·카테고리 설정 임베드를 생성합니다."""
    guild_name = getattr(guild, "name", None) or "현재 서버"
    guild_id = getattr(guild, "id", 0) or 0
    excl_ids = rank_core.get_rank_excluded_channel_ids(data, guild_id)

    cat_count = 0
    ch_count = 0
    for cid in excl_ids:
        ch_obj = None
        if guild is not None and str(cid).isdigit():
            try:
                ch_obj = guild.get_channel(int(cid))
            except Exception:
                ch_obj = None
        if ch_obj is not None and getattr(ch_obj, "type", None) == discord.ChannelType.category:
            cat_count += 1
        else:
            ch_count += 1

    excl_summary = _format_rank_excluded_summary(guild, excl_ids, max_show=15)

    embed = discord.Embed(
        title="⚙️ 채팅·음성 랭크 제외 채널 설정",
        description=(
            "🛡️ **서버 관리자 전용 대시보드**\n"
            "아래 드롭다운에서 **랭크 집계에서 제외할 채널 또는 카테고리**를 최대 25개까지 선택하세요.\n"
            "• 📁 **카테고리 선택 시** 하위 텍스트·음성·포럼·스레드가 모두 자동 제외됩니다.\n"
            "• 🔓 드롭다운에서 해제하거나 **제외 초기화**를 누르면 전체 채널이 다시 집계됩니다."
        ),
        color=discord.Color.from_rgb(99, 102, 241),
        timestamp=datetime.datetime.now(core.KST),
    )
    guild_icon = getattr(getattr(guild, "icon", None), "url", None)
    if guild_icon:
        embed.set_author(name=f"{guild_name} · 관리자 제외 설정", icon_url=guild_icon)
    else:
        embed.set_author(name=f"{guild_name} · 관리자 제외 설정")

    embed.add_field(
        name=f"🔒 현재 집계 제외 대상 (총 {len(excl_ids)}개 · 카테고리 {cat_count} · 채널 {ch_count})",
        value=excl_summary,
        inline=False,
    )
    embed.add_field(
        name="🛡️ 자동 적용 중인 도배 방지 · 음성 기준",
        value=(
            f"• **채팅:** `{int(rank_core.CHAT_COOLDOWN_SEC)}초` 쿨다운 · `{int(rank_core.CHAT_DUPLICATE_WINDOW_SEC)}초` 중복 문구·단문자·반복 차단 (`15~25 XP`)\n"
            f"• **음성:** 음성·스테이지 참여 분당 `{rank_core.VOICE_XP_PER_MINUTE} XP` (봇·AFK·5초 미만 입장 제외)"
        ),
        inline=False,
    )
    embed.set_footer(text="드롭다운 선택 즉시 저장 · 이 설정 메뉴는 서버 관리자에게만 표시됩니다")
    return embed


def _build_rank_excluded_channel_defaults(guild: Optional[discord.Guild], excluded_ids: set[str]) -> list:
    if not excluded_ids:
        return []
    defaults = []
    for cid in sorted(excluded_ids, key=lambda x: int(x) if str(x).isdigit() else 0)[:25]:
        if not str(cid).isdigit():
            continue
        ch_id = int(cid)
        ch_obj = None
        if guild is not None:
            try:
                ch_obj = guild.get_channel(ch_id)
            except Exception:
                ch_obj = None
        if ch_obj is not None:
            defaults.append(ch_obj)
        else:
            sdv = getattr(discord, "SelectDefaultValue", None)
            sdv_type = getattr(discord, "SelectDefaultValueType", None)
            if sdv is not None and sdv_type is not None:
                try:
                    defaults.append(sdv(id=ch_id, type=sdv_type.channel))
                except Exception:
                    pass
    return defaults


class ActivityRankExcludedChannelsSelect(discord.ui.ChannelSelect):
    """관리자 전용: 랭크 집계에서 제외할 채널 및 카테고리 다중 선택 드롭다운"""

    def __init__(self, guild: Optional[discord.Guild] = None, excluded_ids: Optional[set[str]] = None):
        excl = set(excluded_ids or set())
        placeholder = (
            f"🔒 랭크 집계 제외 채널·카테고리 선택 ({len(excl)}개 제외 중)"
            if excl
            else "🔒 랭크 집계 제외할 채널·카테고리 선택 (현재 없음 · 관리자)"
        )
        channel_types = [
            discord.ChannelType.text,
            discord.ChannelType.voice,
            discord.ChannelType.forum,
            discord.ChannelType.news,
            discord.ChannelType.stage_voice,
            discord.ChannelType.category,
        ]
        defaults = _build_rank_excluded_channel_defaults(guild, excl)
        kwargs = {
            "placeholder": placeholder,
            "channel_types": channel_types,
            "min_values": 0,
            "max_values": 25,
            "row": 1,
            "custom_id": "norosi:ActivityRankView:excluded_channels_select",
        }
        if defaults:
            kwargs["default_values"] = defaults
        try:
            super().__init__(**kwargs)
        except TypeError:
            kwargs.pop("default_values", None)
            super().__init__(**kwargs)

    async def callback(self, interaction: discord.Interaction):
        view = self.view
        if not isinstance(view, ActivityRankView):
            await core.safe_send_response(
                interaction,
                "❌ 랭크 패널 상태를 불러오지 못했습니다. `/랭크`를 다시 실행해 주세요.",
                ephemeral=True,
            )
            return
        await view._handle_excluded_channels_update(interaction, list(getattr(self, "values", None) or []))


class ActivityRankView(core.SafeView):
    _v2_overflow_menus = (
        {
            'row': 0,
            'groups': (
                ('⚙️ 랭킹 관리', ('mode_settings', 'clear_excluded_btn')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'mode_settings': '활동 랭킹 제외 채널을 설정합니다.',
        'clear_excluded_btn': '제외 채널 목록을 초기화합니다.',
    }
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_hero_cta = ("norosi:ActivityRankView:mode_profile",)
    _ADMIN_COMPONENT_IDS = {
        "norosi:ActivityRankView:mode_settings",
        "norosi:ActivityRankView:excluded_channels_select",
        "norosi:ActivityRankView:clear_excluded_btn",
    }

    def __init__(
        self,
        guild: Optional[discord.Guild] = None,
        data: Optional[dict] = None,
        target_user: Optional[discord.abc.User] = None,
        mode: str = "profile",
        page: int = 0,
        user: Optional[discord.abc.User] = None,
        live_chat_map: Optional[dict] = None,
        live_voice_map: Optional[dict] = None,
    ):
        super().__init__(timeout=600)
        self.guild = guild
        self.data = data if isinstance(data, dict) else {}
        self.target_user = target_user or user
        self.user = user
        self._viewer_is_admin: Optional[bool] = None
        self.mode = mode if mode in ("profile", "total", "chat", "voice", "settings") else "profile"
        if self.mode == "settings" and not self._is_admin_viewer():
            self.mode = "profile"
        self.page = max(0, int(page or 0))
        self.total_pages = 1
        self.live_chat_map = dict(live_chat_map or {})
        self.live_voice_map = dict(live_voice_map or {})
        self._rebuild_items()

    def _is_admin_viewer(self) -> bool:
        """서버 관리자(또는 재기동 복원용 user=None 초기 상태)에게만 제외채널 설정 UI를 노출합니다."""
        if self._viewer_is_admin is not None:
            return self._viewer_is_admin
        if self.user is None:
            return True
        return _is_stats_admin(self.user)

    def _restore_from_message(self, interaction: discord.Interaction):
        if self.guild is None and getattr(interaction, "guild", None) is not None:
            self.guild = interaction.guild
        if not self.data:
            self.data = core.get_cached_data_ro()
        inter_user = getattr(interaction, "user", None)
        if inter_user is not None:
            self._viewer_is_admin = _is_stats_admin(inter_user)
        if self.target_user is None:
            self.target_user = inter_user
        msg = getattr(interaction, "message", None)
        embeds = getattr(msg, "embeds", None) or []
        if embeds:
            title = str(getattr(embeds[0], "title", "") or "")
            desc = str(getattr(embeds[0], "description", "") or "")
            footer_obj = getattr(embeds[0], "footer", None)
            footer = str(getattr(footer_obj, "text", "") or "")
            if "종합 활동 랭크" in title:
                self.mode = "total"
            elif "채팅 활동 랭크" in title:
                self.mode = "chat"
            elif "음성 활동 랭크" in title:
                self.mode = "voice"
            elif "제외 채널 설정" in title:
                self.mode = "settings"
            else:
                self.mode = "profile"
            m_id = re.search(r"(?:^|\s)ID\s+(\d+)", footer) or re.search(r"고유 ID:\*\*\s*`(\d+)`", desc)
            if m_id and self.guild is not None:
                uid = int(m_id.group(1))
                found = self.guild.get_member(uid)
                if found is not None:
                    self.target_user = found
            m_pg = re.search(r"페이지\s*(\d+)\s*/\s*(\d+)", footer)
            if m_pg:
                self.page = max(0, int(m_pg.group(1)) - 1)
                self.total_pages = max(1, int(m_pg.group(2)))
        self._rebuild_items()

    def _refresh_live_maps_from_client(self, client: Any) -> None:
        if not client or not self.guild:
            return
        stats_cog = next((c for c in getattr(client, "cogs", {}).values() if hasattr(c, "_get_live_rank_maps")), None)
        if stats_cog:
            lc, lv = stats_cog._get_live_rank_maps(self.guild.id)
            self.live_chat_map = lc
            self.live_voice_map = lv

    def build_embed(
        self,
        *,
        has_card_image: bool = False,
        summary: Optional[dict] = None,
        card_filename: str = "rank_card.png",
    ) -> discord.Embed:
        is_admin = self._is_admin_viewer()
        if self.mode == "settings":
            self.total_pages = 1
            return build_rank_settings_embed(self.guild, self.data)
        if self.mode in ("total", "chat", "voice"):
            target_obj = self.target_user or self.user
            viewer_id = getattr(target_obj, "id", 0) or 0
            cmd_uid = getattr(self.user, "id", 0) or 0
            viewer_is_self = (not cmd_uid) or (viewer_id == cmd_uid)
            viewer_name = getattr(target_obj, "display_name", None) or getattr(target_obj, "name", None)
            emb, safe_pg, total_pgs = build_rank_leaderboard_embed(
                self.guild,
                self.data,
                board_type=self.mode,
                page=self.page,
                viewer_id=viewer_id,
                viewer_is_self=viewer_is_self,
                viewer_name=viewer_name,
                live_chat_map=self.live_chat_map,
                live_voice_map=self.live_voice_map,
                is_admin=is_admin,
            )
            self.page = safe_pg
            self.total_pages = total_pgs
            return emb
        self.total_pages = 1
        return build_user_rank_embed(
            self.guild,
            self.data,
            self.target_user or self.user,
            live_chat_map=self.live_chat_map,
            live_voice_map=self.live_voice_map,
            has_card_image=has_card_image,
            is_admin=is_admin,
            summary=summary,
            card_filename=card_filename,
        )

    async def build_embed_and_files(self, *, cache_bust: bool = False) -> tuple[discord.Embed, list[discord.File]]:
        """현재 모드에 맞는 임베드와 첨부 파일(profile 모드 시 PNG 랭크 카드)을 생성합니다."""
        if self.mode != "profile":
            return self.build_embed(has_card_image=False), []

        card_summary = None
        png_buf = None
        try:
            card_summary, png_buf = await rank_core.build_activity_rank_card_bytes(
                self.guild,
                self.data,
                self.target_user or self.user,
                live_chat_map=self.live_chat_map,
                live_voice_map=self.live_voice_map,
            )
        except Exception as e:
            print(f"⚠️ [stats] 랭크 카드 이미지 생성 실패 (임베드 폴백): {e}", flush=True)
            card_summary = None
            png_buf = None

        has_card = png_buf is not None
        if has_card and cache_bust:
            t_uid = getattr(self.target_user or self.user, "id", 0) or 0
            nonce = int(datetime.datetime.now(core.KST).timestamp() * 1000) % 1_000_000
            card_filename = f"rank_card_{t_uid}_{nonce}.png"
        else:
            card_filename = "rank_card.png"

        valid_summary = (
            card_summary
            if isinstance(card_summary, dict) and "total_info" in card_summary
            else None
        )
        embed = self.build_embed(
            has_card_image=has_card,
            summary=valid_summary,
            card_filename=card_filename,
        )
        files = [discord.File(fp=png_buf, filename=card_filename)] if has_card else []
        return embed, files

    def _rebuild_items(self):
        self.clear_items()
        is_admin = self._is_admin_viewer()
        if self.mode == "settings" and not is_admin:
            self.mode = "profile"
        excl_ids = rank_core.get_rank_excluded_channel_ids(self.data, getattr(self.guild, "id", None))

        # Row 0: 핵심 보기 탭 4종 (모바일 1줄 333.5px <= 350px)
        tab_specs = [
            ("profile", "🪪 랭크카드", "norosi:ActivityRankView:mode_profile"),
            ("total", "🏆 종합", "norosi:ActivityRankView:mode_total"),
            ("chat", "💬 채팅", "norosi:ActivityRankView:mode_chat"),
            ("voice", "🔊 음성", "norosi:ActivityRankView:mode_voice"),
        ]
        for tab_key, label, cid in tab_specs:
            btn = discord.ui.Button(
                label=label,
                style=discord.ButtonStyle.primary if self.mode == tab_key else discord.ButtonStyle.secondary,
                row=0,
                custom_id=cid,
            )

            async def _tab_cb(inter: discord.Interaction, _k: str = tab_key):
                await self._switch_mode(inter, _k)

            btn.callback = _tab_cb
            self.add_item(btn)

        if self.mode == "settings" and is_admin:
            # Row 1: 제외 채널/카테고리 드롭다운 (관리자 전용)
            self.add_item(ActivityRankExcludedChannelsSelect(self.guild, excl_ids))
            # Row 2: 초기화 + 새로고침
            btn_clear = discord.ui.Button(
                label="🔓 제외 초기화",
                style=discord.ButtonStyle.danger if excl_ids else discord.ButtonStyle.secondary,
                disabled=(len(excl_ids) == 0),
                row=2,
                custom_id="norosi:ActivityRankView:clear_excluded_btn",
            )
            btn_clear.callback = self._on_clear_excluded
            self.add_item(btn_clear)

            btn_ref = discord.ui.Button(
                label="🔄 갱신",
                style=discord.ButtonStyle.success,
                row=2,
                custom_id="norosi:ActivityRankView:refresh_btn",
            )
            btn_ref.callback = self._on_refresh
            self.add_item(btn_ref)
        elif self.mode in ("total", "chat", "voice"):
            # Row 1: 페이지네이션 + 갱신 (+ 관리자 전용 제외채널 버튼)
            btn_prev = discord.ui.Button(
                label="◀ 이전",
                style=discord.ButtonStyle.secondary,
                disabled=(self.page <= 0),
                row=1,
                custom_id="norosi:ActivityRankView:prev_page",
            )
            btn_prev.callback = self._on_prev_page
            self.add_item(btn_prev)

            btn_next = discord.ui.Button(
                label="▶ 다음",
                style=discord.ButtonStyle.secondary,
                disabled=(self.page >= max(0, self.total_pages - 1)),
                row=1,
                custom_id="norosi:ActivityRankView:next_page",
            )
            btn_next.callback = self._on_next_page
            self.add_item(btn_next)

            btn_ref = discord.ui.Button(
                label="🔄 갱신",
                style=discord.ButtonStyle.success,
                row=1,
                custom_id="norosi:ActivityRankView:refresh_btn",
            )
            btn_ref.callback = self._on_refresh
            self.add_item(btn_ref)

            if is_admin:
                btn_cfg = discord.ui.Button(
                    label="⚙️ 제외채널",
                    style=discord.ButtonStyle.secondary,
                    row=1,
                    custom_id="norosi:ActivityRankView:mode_settings",
                )
                btn_cfg.callback = self._on_open_settings
                self.add_item(btn_cfg)
        else:
            # profile 모드 Row 1: 새로고침 (+ 관리자 전용 제외채널 설정 버튼)
            btn_ref = discord.ui.Button(
                label="🔄 새로고침",
                style=discord.ButtonStyle.success,
                row=1,
                custom_id="norosi:ActivityRankView:refresh_btn",
            )
            btn_ref.callback = self._on_refresh
            self.add_item(btn_ref)

            if is_admin:
                btn_cfg = discord.ui.Button(
                    label="⚙️ 제외채널 설정",
                    style=discord.ButtonStyle.secondary,
                    row=1,
                    custom_id="norosi:ActivityRankView:mode_settings",
                )
                btn_cfg.callback = self._on_open_settings
                self.add_item(btn_cfg)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.guild is None and getattr(interaction, "guild", None) is not None:
            self.guild = interaction.guild
        raw_data = getattr(interaction, "data", None)
        cid = str(raw_data.get("custom_id") or "") if isinstance(raw_data, dict) else ""
        if cid in self._ADMIN_COMPONENT_IDS:
            if not _is_stats_admin(getattr(interaction, "user", None)):
                await core.safe_send_response(
                    interaction,
                    "❌ 랭크 집계 제외 채널·카테고리 설정은 **서버 관리자** (`서버 관리` 권한)만 사용할 수 있습니다.",
                    ephemeral=True,
                )
                return False
            return True
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(
                interaction,
                "❌ `/랭크`를 실행한 본인만 조작할 수 있습니다. 본인 순위는 `/랭크`를 직접 입력해 주세요!",
                ephemeral=True,
            )
            return False
        return True

    async def _sync_and_render(self, interaction: discord.Interaction, *, flush: bool = False) -> None:
        if flush or self.mode == "profile":
            await core.safe_defer(interaction)
        if flush:
            stats_cog = next(
                (c for c in getattr(getattr(interaction, "client", None), "cogs", {}).values() if hasattr(c, "_flush_rank_stats")),
                None,
            )
            if stats_cog:
                await stats_cog._flush_rank_stats(settle_live=True, guild_id=getattr(self.guild, "id", None))
            self.data = await asyncio.to_thread(core.load_data)
        self._refresh_live_maps_from_client(getattr(interaction, "client", None))
        embed, files = await self.build_embed_and_files(cache_bust=True)
        self._rebuild_items()
        if files:
            try:
                await core.safe_edit_response(
                    interaction,
                    embed=embed,
                    attachments=files,
                    view=self,
                    raise_on_error=True,
                )
            except Exception as edit_err:
                print(f"⚠️ [stats] 랭크 카드 첨부 편집 실패 (임베드 폴백): {edit_err}", flush=True)
                fallback_embed = self.build_embed(has_card_image=False)
                await core.safe_edit_response(interaction, embed=fallback_embed, attachments=[], view=self)
        else:
            await core.safe_edit_response(interaction, embed=embed, attachments=[], view=self)

    async def _switch_mode(self, interaction: discord.Interaction, new_mode: str) -> None:
        self.mode = new_mode
        self.page = 0
        await self._sync_and_render(interaction, flush=False)

    async def _on_open_settings(self, interaction: discord.Interaction) -> None:
        if not _is_stats_admin(getattr(interaction, "user", None)):
            await core.safe_send_response(
                interaction,
                "❌ 랭크 집계 제외 채널·카테고리 설정은 **서버 관리자** (`서버 관리` 권한)만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return
        self.mode = "settings"
        await self._sync_and_render(interaction, flush=False)

    async def _on_prev_page(self, interaction: discord.Interaction) -> None:
        self.page = max(0, self.page - 1)
        await self._sync_and_render(interaction, flush=False)

    async def _on_next_page(self, interaction: discord.Interaction) -> None:
        self.page = min(max(0, self.total_pages - 1), self.page + 1)
        await self._sync_and_render(interaction, flush=False)

    async def _on_refresh(self, interaction: discord.Interaction) -> None:
        await core.safe_defer(interaction)
        await self._sync_and_render(interaction, flush=True)

    async def _on_clear_excluded(self, interaction: discord.Interaction) -> None:
        await self._handle_excluded_channels_update(interaction, [])

    async def _handle_excluded_channels_update(self, interaction: discord.Interaction, selected_channels: list) -> None:
        if not _is_stats_admin(getattr(interaction, "user", None)):
            await core.safe_send_response(
                interaction,
                "❌ 랭크 집계 제외 채널·카테고리 설정은 **서버 관리자** (`서버 관리` 권한)만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return
        guild = self.guild or getattr(interaction, "guild", None)
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버 정보를 확인할 수 없습니다.", ephemeral=True)
            return
        self.guild = guild
        await core.safe_defer(interaction)

        stats_cog = next(
            (c for c in getattr(getattr(interaction, "client", None), "cogs", {}).values() if hasattr(c, "_flush_rank_stats")),
            None,
        )
        if stats_cog:
            await stats_cog._flush_rank_stats(settle_live=True, guild_id=guild.id)

        def _save_excluded():
            with core._DATA_LOCK:
                d = core.load_data()
                saved_ids = rank_core.set_rank_excluded_channel_ids(d, guild.id, selected_channels)
                core.save_data(d)
                return d, saved_ids

        self.data, saved_ids = await asyncio.to_thread(_save_excluded)
        if stats_cog and hasattr(stats_cog, "_reconcile_guild_voice_exclusions"):
            await stats_cog._reconcile_guild_voice_exclusions(guild, self.data)
            self.data = await asyncio.to_thread(core.load_data)

        self._refresh_live_maps_from_client(getattr(interaction, "client", None))
        embed, files = await self.build_embed_and_files(cache_bust=True)
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=embed, attachments=files, view=self)

        if saved_ids:
            excl_preview = _format_rank_excluded_summary(guild, set(saved_ids), max_show=10)
            notice = (
                f"🔒 **랭크 집계 제외 대상 {len(saved_ids)}개**가 저장되었습니다.\n"
                f"• 제외 대상: {excl_preview}\n"
                f"• 지정된 채널 및 카테고리(하위 텍스트·음성·포럼·스레드 포함)는 채팅·음성 랭크 집계에서 제외됩니다."
            )
        else:
            notice = "🔓 **랭크 집계 제외 설정이 초기화**되었습니다. 이제 서버의 모든 일반 채널·카테고리가 집계됩니다."
        await core.safe_send_response(interaction, notice, ephemeral=True)


# ==========================================
# /모집 게임별 스타일 맵핑
# ==========================================
GAME_EMOJIS = {
    "프로세카": ("🎵", discord.Color.from_rgb(0, 204, 221)),
    "리그 오브 레전드": ("⚔️", discord.Color.from_rgb(10, 50, 90)),
    "롤": ("⚔️", discord.Color.from_rgb(10, 50, 90)),
    "발로란트": ("🎯", discord.Color.from_rgb(253, 69, 86)),
    "오버워치": ("🛡️", discord.Color.from_rgb(249, 158, 26)),
    "배틀그라운드": ("🪂", discord.Color.from_rgb(242, 169, 0)),
    "배그": ("🪂", discord.Color.from_rgb(242, 169, 0)),
    "전략적 팀 전투": ("♟️", discord.Color.from_rgb(33, 150, 243)),
    "tft": ("♟️", discord.Color.from_rgb(33, 150, 243)),
    "롤토체스": ("♟️", discord.Color.from_rgb(33, 150, 243)),
    "원신": ("✨", discord.Color.from_rgb(238, 119, 34)),
    "스타레일": ("🌠", discord.Color.from_rgb(120, 80, 220)),
    "스팀": ("🎮", discord.Color.from_rgb(27, 40, 56)),
    "마인크래프트": ("⛏️", discord.Color.from_rgb(90, 150, 60)),
    "수다": ("☕", discord.Color.from_rgb(180, 140, 100)),
    "화공": ("📺", discord.Color.from_rgb(150, 100, 200)),
}


class RecruitEditModal(core.SafeModal, title="✏️ 파티 모집 정보 수정"):
    _modal_intro = '진행 중인 파티/팀원 모집 카드의 내용을 수정합니다.'
    _modal_field_descriptions = {
        'game_input': '모집할 게임 또는 활동명을 입력하세요.',
        'capacity_select': '목표 모집 인원수를 선택하세요.',
        'goal_input': '목표 콘텐츠 또는 티어 조건을 입력하세요. (선택)',
        'departure_input': '출발 예정 시간을 입력하세요. (선택)',
        'memo_input': '참가자에게 전할 추가 안내 문구입니다. (선택)',
    }
    def __init__(self, lobby_view: "RecruitLobbyView"):
        super().__init__()
        self.lobby_view = lobby_view
        cur_cap = int(lobby_view.capacity or 5)
        cap_choices = sorted({2, 3, 4, 5, 6, 8, 10, 12, 16, 20, max(2, min(20, cur_cap))})
        self.game_input = discord.ui.TextInput(
            placeholder="예: 프로세카, 롤, 발로란트, 스팀 협동 등",
            default=(lobby_view.game or "")[:40],
            min_length=1,
            max_length=40,
            required=True,
        )
        self.capacity_select = discord.ui.Select(
            required=True,
            options=[
                discord.SelectOption(label=f"{n}명", value=str(n), default=(n == cur_cap))
                for n in cap_choices
            ],
        )
        self.goal_input = discord.ui.TextInput(
            placeholder="예: 즐겜/친목, 랭크 승급, 협력 라이브 S랭크 등",
            default=(lobby_view.goal or "")[:60],
            min_length=1,
            max_length=60,
            required=True,
        )
        self.departure_input = discord.ui.TextInput(
            placeholder="예: 지금 바로 출발 / 10분 뒤 / 22:00",
            default=(lobby_view.departure_time or "")[:50],
            required=False,
            max_length=50,
        )
        memo_default = (
            f"방코드: {lobby_view.room_code}\n{lobby_view.memo or ''}".strip()
            if lobby_view.room_code else (lobby_view.memo or "")
        )[:300]
        self.memo_input = discord.ui.TextInput(
            placeholder="예: 룸코드 12345 / 디코 마이크 필수",
            style=discord.TextStyle.paragraph,
            default=memo_default,
            required=False,
            max_length=300,
        )
        self.add_item(discord.ui.Label(text="게임 종목", component=self.game_input))
        self.add_item(discord.ui.Label(text="모집 총 인원수 (방장 포함)", component=self.capacity_select))
        self.add_item(discord.ui.Label(text="파티 목표 / 모드", component=self.goal_input))
        self.add_item(discord.ui.Label(text="출발 예정 시간 (선택)", component=self.departure_input))
        self.add_item(discord.ui.Label(text="방 번호 / 룸 코드 및 안내 메모 (선택)", component=self.memo_input))

    async def on_submit(self, interaction: discord.Interaction):
        lv = self.lobby_view
        try:
            raw_cap = int(self.capacity_select.values[0] if self.capacity_select.values else lv.capacity)
        except (TypeError, ValueError):
            raw_cap = lv.capacity
        new_cap = max(len(lv.members), 2, min(20, raw_cap))

        lv.game = self.game_input.value.strip() or lv.game
        lv.capacity = new_cap
        lv.goal = self.goal_input.value.strip() or lv.goal
        lv.departure_time = self.departure_input.value.strip() if self.departure_input.value and self.departure_input.value.strip() else None

        raw_memo = (self.memo_input.value or "").strip()
        if raw_memo:
            lines = raw_memo.splitlines()
            first_line = lines[0].strip()
            if first_line.startswith("방코드:"):
                parsed_code = first_line.split(":", 1)[1].strip()
                lv.room_code = parsed_code or None
                rest_memo = "\n".join(lines[1:]).strip()
                lv.memo = rest_memo or None
            else:
                lv.room_code = None
                lv.memo = raw_memo
        else:
            lv.room_code = None
            lv.memo = None

        if lv.status not in ("departed", "cancelled"):
            lv.status = "ready" if len(lv.members) >= lv.capacity else "recruiting"
        lv._sync_buttons()
        await core.safe_edit_response(interaction, embed=lv.build_embed(), view=lv)


class RecruitLobbyView(core.SafeView):
    _v2_hero_cta = ('join_btn',)
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_overflow_menus = (
        {
            'row': 0,
            'groups': (
                ('📣 모집 관리', ('edit_btn', 'ping_members_btn', 'leave_btn')),
                ('⚠️ 취소', ('cancel_btn',)),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'edit_btn': '파티 모집 조건과 안내를 수정합니다.',
        'ping_members_btn': '참가 중인 파티원을 호출합니다.',
        'leave_btn': '현재 파티 모집에서 나갑니다.',
        'cancel_btn': '파티 모집을 취소하고 마감합니다.',
    }
    def __init__(
        self,
        host: Optional[discord.Member] = None,
        game: str = "프로세카",
        capacity: int = 5,
        goal: str = "자유 멀티",
        room_code: Optional[str] = None,
        departure_time: Optional[str] = None,
        memo: Optional[str] = None
    ):
        super().__init__(timeout=7200)
        self.host = host
        self.game = str(game if isinstance(game, str) and game else "프로세카")
        try:
            cap_val = int(capacity or 5)
        except Exception:
            cap_val = 5
        self.capacity = max(2, min(20, cap_val))
        self.goal = str(goal or "자유 멀티")
        self.room_code = room_code
        self.departure_time = departure_time
        self.memo = memo
        self.members: List[discord.Member] = [host] if host else []
        self.status = "recruiting"
        self.message: Optional[discord.Message] = None
        self._lock = asyncio.Lock()
        self._sync_buttons()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        if not msg or not msg.embeds:
            return
        emb = msg.embeds[0]
        title = emb.title or ""
        m_title = re.search(r"\[(.+?)\]", title)
        if m_title:
            self.game = m_title.group(1)
        desc = emb.description or ""
        m_cap = re.search(r"\((\d+)/(\d+)명\)", title) or re.search(r"\((\d+)/(\d+)명\)", desc)
        if m_cap:
            self.capacity = max(2, min(20, int(m_cap.group(2))))
        m_goal = re.search(r"파티 목표:\*\*\s*`([^`]+)`", desc)
        if m_goal:
            self.goal = m_goal.group(1)
        m_dep = re.search(r"출발 예정:\*\*\s*`([^`]+)`", desc)
        if m_dep and m_dep.group(1) != "인원 충원 즉시 출발":
            self.departure_time = m_dep.group(1)
        m_room = re.search(r"룸 코드:\*\*\s*`([^`]+)`", desc)
        if m_room:
            self.room_code = m_room.group(1)
        if interaction.guild:
            uid_matches = re.findall(r"`슬롯\s*\d+`.*?<@!?(\d+)>", desc)
            restored_members = []
            for uid_s in uid_matches:
                mem = interaction.guild.get_member(int(uid_s))
                if mem and mem not in restored_members:
                    restored_members.append(mem)
            if restored_members:
                self.members = restored_members
                self.host = restored_members[0]
        self._sync_buttons()

    def _sync_buttons(self):
        if self.status in ("departed", "cancelled"):
            for item in self.children:
                item.disabled = True
            return

        is_full = len(self.members) >= self.capacity
        self.join_btn.disabled = is_full
        self.join_btn.label = "✅ 정원 마감" if is_full else "🖐️ 파티 참가"
        self.join_btn.style = discord.ButtonStyle.secondary if is_full else discord.ButtonStyle.success
        self.leave_btn.disabled = False
        self.edit_btn.disabled = False
        self.depart_btn.disabled = False
        self.cancel_btn.disabled = False

    def _get_game_style(self):
        clean_g = self.game.lower()
        for k, v in GAME_EMOJIS.items():
            if k.lower() in clean_g:
                return v
        return ("🎮", discord.Color.from_rgb(88, 101, 242))

    def build_embed(self) -> discord.Embed:
        emoji, color = self._get_game_style()
        curr_cnt = len(self.members)
        is_full = (curr_cnt >= self.capacity)
        now_kst = datetime.datetime.now(core.KST)

        if self.status == "departed":
            status_badge = "🚀 **[출발 완료]** 게임이 시작되었습니다!"
            title_text = f"{emoji} [{self.game}] 파티가 출발했습니다!"
            embed_color = discord.Color.dark_gray()
        elif self.status == "cancelled":
            status_badge = "🛑 **[모집 취소]** 모집이 중단되었습니다."
            title_text = f"✖️ [{self.game}] 파티 모집이 취소되었습니다."
            embed_color = discord.Color.red()
        elif is_full or self.status == "ready":
            status_badge = "🎉 **[모집 완료]** 모든 파티원이 모였습니다! 출발 준비 완료!"
            title_text = f"🎉 [{self.game}] 모집 완료! ({curr_cnt}/{self.capacity}명)"
            embed_color = discord.Color.green()
        else:
            status_badge = f"🔥 **[모집 진행 중]** 참가자를 기다리고 있습니다! (`{self.capacity - curr_cnt}명` 남음)"
            title_text = f"{emoji} [{self.game}] 파티원 모집 중! ({curr_cnt}/{self.capacity}명)"
            embed_color = color

        filled_blocks = min(10, max(0, int((curr_cnt / self.capacity) * 10)))
        gauge_str = ("🟩" * filled_blocks) + ("⬜" * (10 - filled_blocks))
        pct = int((curr_cnt / self.capacity) * 100)

        slot_lines = []
        for i in range(self.capacity):
            slot_num = i + 1
            if i < len(self.members):
                mem = self.members[i]
                if i == 0:
                    slot_lines.append(f"`슬롯 {slot_num:02d}` 👑 {mem.mention} `({mem.display_name})` **[방장]**")
                else:
                    slot_lines.append(f"`슬롯 {slot_num:02d}` 👤 {mem.mention} `({mem.display_name})`")
            else:
                slot_lines.append(f"`슬롯 {slot_num:02d}` 🔲 *( 빈자리 대기 중... )*")
        slots_str = "\n".join(slot_lines)

        info_lines = [
            f"• 🎯 **파티 목표:** `{self.goal}`",
            f"• ⏰ **출발 예정:** `{self.departure_time or '인원 충원 즉시 출발'}`",
        ]
        if self.room_code:
            info_lines.append(f"• 🔑 **방 번호 / 룸 코드:** `{self.room_code}`")
        if self.memo:
            info_lines.append(f"• 📝 **안내 / 메모:** {self.memo}")

        info_str = "\n".join(info_lines)

        desc = (
            f"{status_badge}\n\n"
            f"📊 **모집 현황:** `{gauge_str}` **{pct}%** (`{curr_cnt}/{self.capacity}명`)\n\n"
            f"📋 **파티 상세 정보:**\n"
            f"{info_str}\n\n"
            f"👥 **참가 파티원 명단:**\n"
            f"{slots_str}"
        )

        embed = discord.Embed(
            title=title_text,
            description=desc,
            color=embed_color,
            timestamp=now_kst
        )

        host_name = self.host.display_name if self.host else "방장"
        host_avatar = getattr(getattr(self.host, "display_avatar", None), "url", None)
        embed.set_author(
            name=f"{host_name} 님의 파티 모집",
            icon_url=host_avatar
        )

        host_guild = getattr(self.host, "guild", None) if self.host else None
        if host_guild and getattr(host_guild, "icon", None):
            embed.set_thumbnail(url=host_guild.icon.url)

        embed.set_footer(
            text=f"norosi Party Matcher  ·  모집장: {host_name}",
            icon_url=host_avatar
        )
        return embed

    @discord.ui.button(label="🖐️ 파티 참가", style=discord.ButtonStyle.success, row=0)
    async def join_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        async with self._lock:
            if not self.host:
                self.host = interaction.user
            if self.status in ("departed", "cancelled"):
                await core.safe_send_response(interaction, content="❌ 이미 종료되거나 취소된 모집입니다.", ephemeral=True)
                return

            if any(m.id == interaction.user.id for m in self.members):
                await core.safe_send_response(interaction, content="❌ 이미 파티에 참가 중입니다!", ephemeral=True)
                return

            if len(self.members) >= self.capacity:
                await core.safe_send_response(interaction, content="❌ 이미 파티 정원이 가득 찼습니다!", ephemeral=True)
                return

            self.members.append(interaction.user)
            is_full = (len(self.members) >= self.capacity)
            if is_full:
                self.status = "ready"

            self._sync_buttons()
            embed = self.build_embed()
            await core.safe_defer(interaction)
            await core.safe_edit_response(interaction, embed=embed, view=self)

            if is_full:
                mention_str = " ".join(m.mention for m in self.members)
                pings_msg = (
                    f"🎉 **[{self.game}] 파티 모집 완료!** {mention_str}\n"
                    f"👉 총 `{self.capacity}명`의 파티원이 모두 모였습니다! 게임에 입장하여 즐겨주세요!"
                )
                if self.room_code:
                    pings_msg += f"\n🔑 **방 번호:** `{self.room_code}`"
                await interaction.followup.send(pings_msg)

    @discord.ui.button(label="🚀 지금 출발", style=discord.ButtonStyle.primary, row=0)
    async def depart_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        async with self._lock:
            if self.status in ("departed", "cancelled"):
                await core.safe_send_response(interaction, content="❌ 이미 종료되거나 취소된 모집입니다.", ephemeral=True)
                return
            if self.host and interaction.user.id != self.host.id:
                await core.safe_send_response(interaction, content="❌ 방장만 출발시킬 수 있습니다.", ephemeral=True)
                return

            self.status = "departed"
            self._sync_buttons()

            embed = self.build_embed()
            await core.safe_defer(interaction)
            await core.safe_edit_response(interaction, embed=embed, view=self)

            mention_str = " ".join(m.mention for m in self.members)
            depart_msg = (
                f"🚀 **[{self.game}] 파티가 출발했습니다!** {mention_str}\n"
                f"👉 목표: `{self.goal}` · 모두 즐거운 플레이 되세요!"
            )
            if self.room_code:
                depart_msg += f"\n🔑 **방 번호:** `{self.room_code}`"
            await interaction.followup.send(depart_msg)

    @discord.ui.button(label="🏃 나가기", style=discord.ButtonStyle.secondary, row=1)
    async def leave_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        async with self._lock:
            if self.status in ("departed", "cancelled"):
                await core.safe_send_response(interaction, content="❌ 이미 종료되거나 취소된 모집입니다.", ephemeral=True)
                return

            if self.host and interaction.user.id == self.host.id:
                await core.safe_send_response(interaction, content="❌ 방장은 파티를 나갈 수 없습니다. 모집을 중단하려면 `[모집 취소]`를 눌러주세요.", ephemeral=True)
                return

            if not any(m.id == interaction.user.id for m in self.members):
                await core.safe_send_response(interaction, content="❌ 현재 파티에 참가하고 있지 않습니다.", ephemeral=True)
                return

            self.members = [m for m in self.members if m.id != interaction.user.id]
            if self.status == "ready":
                self.status = "recruiting"

            self._sync_buttons()
            embed = self.build_embed()
            await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="✏️ 모집 수정", style=discord.ButtonStyle.secondary, row=1)
    async def edit_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.status in ("departed", "cancelled"):
            await core.safe_send_response(interaction, content="❌ 이미 종료되거나 취소된 모집입니다.", ephemeral=True)
            return

        is_admin = interaction.user.guild_permissions.administrator if interaction.guild else False
        if self.host and interaction.user.id != self.host.id and not is_admin:
            await core.safe_send_response(interaction, content="❌ 방장 또는 서버 관리자만 모집 정보를 수정할 수 있습니다.", ephemeral=True)
            return

        await core.safe_send_modal(interaction, RecruitEditModal(self))

    @discord.ui.button(label="📣 파티원 호출", style=discord.ButtonStyle.primary, row=1)
    async def ping_members_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.status in ("departed", "cancelled"):
            await core.safe_send_response(interaction, content="❌ 이미 종료된 모집입니다.", ephemeral=True)
            return
        if self.host and interaction.user.id != self.host.id:
            await core.safe_send_response(interaction, content="❌ 방장만 파티원을 호출할 수 있습니다.", ephemeral=True)
            return
        now_m = time.monotonic()
        if now_m - getattr(self, "_last_ping_mono", 0.0) < 90.0:
            await core.safe_send_response(interaction, content="⏳ 파티원 호출은 90초에 한 번만 보낼 수 있습니다.", ephemeral=True)
            return
        others = [m for m in self.members if m.id != interaction.user.id]
        if not others:
            await core.safe_send_response(interaction, content="ℹ️ 아직 호출할 다른 참가 파티원이 없습니다.", ephemeral=True)
            return
        self._last_ping_mono = now_m
        mentions = " ".join(m.mention for m in others)
        room_part = f" · 🔑 방 번호: `{self.room_code}`" if self.room_code else ""
        await core.safe_send_response(
            interaction,
            content=f"📣 **[{self.game}] 방장 호출!** {mentions}{room_part}",
            allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False),
        )

    @discord.ui.button(label="✖️ 모집 취소", style=discord.ButtonStyle.danger, row=1)
    async def cancel_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        async with self._lock:
            if self.status in ("departed", "cancelled"):
                await core.safe_send_response(interaction, content="❌ 이미 종료되거나 취소된 모집입니다.", ephemeral=True)
                return
            is_admin = interaction.user.guild_permissions.administrator if interaction.guild else False
            if self.host and interaction.user.id != self.host.id and not is_admin:
                await core.safe_send_response(interaction, content="❌ 방장 또는 서버 관리자만 취소할 수 있습니다.", ephemeral=True)
                return
            if not await self.confirm_destructive_action(
                interaction,
                "cancel_recruit",
                "⚠️ **진행 중인 파티 모집을 취소합니다!**\n"
                "정말 취소하시려면 **15초 이내에 `[✖️ 모집 취소]` 버튼을 한 번 더** 눌러주세요.",
            ):
                return

            self.status = "cancelled"
            self._sync_buttons()

            embed = self.build_embed()
            await core.safe_edit_response(interaction, embed=embed, view=self)


# ==========================================
# /모집 직접 작성 팝업 모달 (선택 목록 없이 자유 작성)
# ==========================================
_RECRUIT_VOICE_LABELS: dict[str, str] = {
    "free": "🎧 음성채팅 자유",
    "required": "🎙️ 마이크 필수",
    "none": "🔇 마이크 X · 채팅 위주",
}


class RecruitModal(core.SafeModal, title="🎮 파티 / 팀원 모집 작성"):
    _modal_intro = '새 파티/팀원 모집 카드를 작성해 현재 채널에 게시합니다.'
    _modal_field_descriptions = {
        'game_input': '모집할 게임 또는 활동명을 입력하세요.',
        'capacity_select': '목표 모집 인원수를 선택하세요.',
        'goal_input': '목표 콘텐츠 또는 조건을 입력하세요. (선택)',
        'voice_radio': '음성 채팅 사용 여부를 선택하세요.',
        'memo_input': '참가자에게 전할 추가 메모입니다. (선택)',
    }
    def __init__(self):
        super().__init__()
        self.game_input = discord.ui.TextInput(
            placeholder="예: 프로세카, 롤, 발로란트, 스팀 협동, 마인크래프트 등",
            min_length=1,
            max_length=40,
            required=True,
        )
        self.capacity_select = discord.ui.Select(
            required=True,
            options=[
                discord.SelectOption(label=f"{n}명", value=str(n), default=(n == 5))
                for n in (2, 3, 4, 5, 6, 8, 10, 12, 16, 20)
            ],
        )
        self.goal_input = discord.ui.TextInput(
            placeholder="예: 즐겜/친목, 랭크 티어 승급, 협력 라이브 S랭크, 풀콤작 등",
            default="즐겜 / 친목",
            min_length=1,
            max_length=60,
            required=True,
        )
        self.voice_radio = discord.ui.RadioGroup(
            required=True,
            options=[
                discord.RadioGroupOption(label="🎧 음성채팅 자유", value="free", default=True),
                discord.RadioGroupOption(label="🎙️ 마이크 필수", value="required"),
                discord.RadioGroupOption(label="🔇 마이크 X · 채팅 위주", value="none"),
            ],
        )
        self.memo_input = discord.ui.TextInput(
            placeholder="예: 지금 바로 출발 / 룸코드 12345 / 편하게 오세요",
            style=discord.TextStyle.paragraph,
            required=False,
            max_length=300,
        )
        self.add_item(discord.ui.Label(text="게임 종목", component=self.game_input))
        self.add_item(discord.ui.Label(text="모집 총 인원수 (방장 포함)", component=self.capacity_select))
        self.add_item(discord.ui.Label(text="파티 목표 / 모드", component=self.goal_input))
        self.add_item(discord.ui.Label(text="음성 채팅 여부", component=self.voice_radio))
        self.add_item(discord.ui.Label(text="출발 시간 · 룸코드 · 메모 (선택)", component=self.memo_input))

    async def on_submit(self, interaction: discord.Interaction):
        raw_cap = self.capacity_select.values[0] if self.capacity_select.values else "5"
        try:
            capacity = max(2, min(20, int(raw_cap)))
        except (TypeError, ValueError):
            capacity = 5

        game_val = self.game_input.value.strip() or "게임"
        goal_val = self.goal_input.value.strip() or "즐겜 / 친목"
        voice_key = self.voice_radio.value or "free"
        voice_lbl = _RECRUIT_VOICE_LABELS.get(voice_key, "")
        raw_memo = (self.memo_input.value or "").strip()
        memo_parts = [p for p in (voice_lbl, raw_memo) if p]
        memo_val = " | ".join(memo_parts) if memo_parts else None

        view = RecruitLobbyView(
            host=interaction.user,
            game=game_val,
            capacity=capacity,
            goal=goal_val,
            room_code=None,
            departure_time=None,
            memo=memo_val,
        )
        msg_obj = await core.safe_send_response(interaction, embed=view.build_embed(), view=view)
        try:
            view.message = msg_obj or await interaction.original_response()
        except Exception:
            pass


SPONSOR_URL = "https://github.com/sponsors/alyagsosiji"


def build_sponsor_embed(bot_user: Optional[discord.abc.User] = None) -> discord.Embed:
    """팀 봉화 (소유주 : 아시) GitHub Sponsors 후원 및 비기능 치장 혜택·법적 고지 임베드"""
    supporters = core.list_all_supporters()
    public_cnt = sum(1 for s in supporters if s.get("hall_of_fame_public", True))
    embed = discord.Embed(
        title="💖 팀 봉화 (norosi) 후원 및 운영 안내",
        description=(
            "후원은 **팀 봉화 (소유주 : 아시)** 에게 전달되며 24/7 서버 호스팅과 안정적 운영에 전액 사용됩니다.\n\n"
            "• **후원 대상:** `팀 봉화 (소유주 : 아시)`\n"
            "• **후원 용도:** 24/7 클라우드 서버 호스팅 · 데이터베이스 유지비 · 신규 기능 개발\n"
            f"• **공식 후원 페이지:** {SPONSOR_URL}\n"
            f"• **현재 함께하는 공식 서포터:** **`{len(supporters):,}명`** *(하단 `[🏆 명예 서포터 전당]` 탭에서 `{public_cnt:,}명` 조회 가능)*\n\n"
            "**🎀 후원 감사 전용 치장(Cosmetic) 기념 혜택 (밸런스 영향 0%)**\n"
            "• **전용 칭호:** 💖 **`[봉화 후원자]`** / 💝 **`[봉화 로얄 서포터]`** / 🌟 **`[세카이 명예 후원자]`** 및 커스텀 칭호\n"
            "• **프로필 카드(`PNG`) 전용 테마 4종:** `💖 로즈골드 프리미엄` · `🌌 오로라 퍼플 네온` · `🌸 세카이 민트 홀로그램` · `🌙 미드나잇 로얄 골드`\n"
            "• **전용 배지 & 명예의 전당:** 💖 **`봉화 후원자`** 엠블럼 및 `/후원` 명예 서포터 전당 한 줄 응원 메시지 등재\n\n"
            "**⚖️ 건전 후원 및 법률 준수 고지 (필독)**\n"
            "• 본 후원은 100% 자발적인 비영리 개발 후원이며, **인게임 재화(크리스탈·골드) 지급이나 뽑기 확률 상승 등 게임 밸런스에 영향을 주는 기능적 혜택을 일절 제공하지 않습니다.**\n"
            "• 후원 결제 취소 및 환불은 GitHub Sponsors 공식 결제 정책에 따라 언제든 처리하실 수 있습니다."
        ),
        color=discord.Color.from_rgb(244, 114, 182),
        timestamp=datetime.datetime.now(core.KST),
    )
    if bot_user and getattr(bot_user, "display_avatar", None):
        embed.set_thumbnail(url=bot_user.display_avatar.url)
    embed.set_footer(text="팀 봉화 (소유주 : 아시) • 순수 자발적 후원 (재화/확률 혜택 없음) • 하단 버튼으로 명예 서포터 전당을 확인하세요")
    return embed


def build_sponsor_hall_of_fame_embed(bot_user: Optional[discord.abc.User] = None, page: int = 0) -> discord.Embed:
    """/후원 내 [🏆 명예 서포터 전당] 탭 임베드 (공개 동의한 후원자 리스트 및 한 줄 응원 메시지)"""
    all_sup = core.list_all_supporters()
    public_sup = [s for s in all_sup if s.get("hall_of_fame_public", True) and not s.get("is_expired", False)]
    hidden_cnt = max(0, len(all_sup) - len(public_sup))

    per_page = 10
    total_pages = max(1, (len(public_sup) + per_page - 1) // per_page)
    cur_p = max(0, min(page, total_pages - 1))
    items = public_sup[cur_p * per_page : (cur_p + 1) * per_page]

    embed = discord.Embed(
        title="🏆 팀 봉화 (norosi) 명예 서포터 전당 (Hall of Fame)",
        description=(
            "24/7 서버 호스팅과 안정적인 봇 운영을 응원해주시는 **공식 서포터** 분들의 명예 전당입니다.\n"
            "*(서포터 본인은 하단 `[✍️ 내 전당 메시지·공개 설정]` 버튼으로 한 줄 응원 메시지나 익명/비공개 여부를 언제든 변경할 수 있습니다)*"
        ),
        color=discord.Color.from_rgb(251, 191, 36),
        timestamp=datetime.datetime.now(core.KST),
    )
    if items:
        lines = []
        for idx, s in enumerate(items, start=cur_p * per_page + 1):
            t_lbl = s.get("tier_label", "💖 Tier 1 · 공식 서포터")
            d_title = s.get("display_title", "💖 [봉화 후원자]")
            u_name = s.get("user_name", "익명 서포터")
            msg = s.get("hall_of_fame_msg") or "봉화(norosi)의 24/7 안정 운영을 응원합니다!"
            since_s = s.get("since") or "-"
            lines.append(
                f"**`#{idx:02d}`** {s.get('tier_emoji', '💖')} **{u_name}** — **`{d_title}`** *({t_lbl} · 📅 `{since_s}`)*\n"
                f"　└ 💬 *\"{msg}\"*"
            )
        embed.add_field(
            name=f"🌟 등재된 공식 서포터 ({len(public_sup)}명 공개 · 비공개 {hidden_cnt}명 · {cur_p + 1}/{total_pages}p)",
            value="\n".join(lines)[:1024],
            inline=False,
        )
    else:
        embed.add_field(
            name="🌟 등재된 공식 서포터",
            value="아직 공개 등재된 서포터가 없습니다. 첫 명예 서포터가 되어 한 줄 응원 메시지를 남겨보세요!",
            inline=False,
        )

    if bot_user and getattr(bot_user, "display_avatar", None):
        embed.set_thumbnail(url=bot_user.display_avatar.url)
    embed.set_footer(text="후원자 전용 혜택은 100% 프로필 치장(칭호·배지·카드 테마·명예 전당)으로만 구성됩니다.")
    return embed


class SupporterHallOfFameModal(core.SafeModal, title="✍️ 명예 서포터 전당 메시지 & 공개 설정"):
    _modal_intro = '후원자 명예의 전당에 표시할 한마디 메시지와 공개 여부를 설정합니다.'
    _modal_field_descriptions = {
        'public_checkbox': '체크 시 명예의 전당에 닉네임과 메시지를 공개합니다.',
        'msg_input': '전당에 남길 감사/응원 메시지를 입력하세요. (선택)',
    }
    def __init__(self, sponsor_view: "SponsorView", cur_status: dict):
        super().__init__()
        self.sponsor_view = sponsor_view
        self.public_checkbox = discord.ui.Checkbox(default=bool(cur_status.get("hall_of_fame_public", True)))
        self.msg_input = discord.ui.TextInput(
            placeholder="예: 세카이와 함께하는 봉화 봇 항상 응원합니다! ('초기화' 입력 시 기본 문구)",
            default=(str(cur_status["hall_of_fame_msg"])[:60] if cur_status.get("hall_of_fame_msg") else None),
            required=False,
            max_length=60,
        )
        self.add_item(discord.ui.Label(
            text="명예 서포터 전당 공개 등재",
            description="체크 해제 시 전당 리스트에서 이름이 숨겨집니다",
            component=self.public_checkbox,
        ))
        self.add_item(discord.ui.Label(text="명예의 전당 한 줄 응원 메시지 (최대 60자)", component=self.msg_input))

    async def on_submit(self, interaction: discord.Interaction):
        st = await asyncio.to_thread(core.get_user_supporter_status, interaction.user.id)
        if not st.get("is_supporter"):
            await core.safe_send_response(
                interaction,
                "💖 명예 서포터 전당 메시지는 등록된 **후원자** 만 설정할 수 있습니다.",
                ephemeral=True,
            )
            return
        is_pub = bool(self.public_checkbox.value)
        raw_msg = (self.msg_input.value or "").strip()
        updated = await asyncio.to_thread(
            core.set_supporter_hall_of_fame_pref,
            interaction.user.id,
            is_pub,
            raw_msg,
        )
        self.sponsor_view.mode = "hof"
        embed = await asyncio.to_thread(build_sponsor_hall_of_fame_embed, interaction.client.user, self.sponsor_view.page)
        self.sponsor_view._sync_buttons()
        await core.safe_edit_response(interaction, embed=embed, view=self.sponsor_view)
        pub_txt = "🟢 공개 등재" if updated.get("hall_of_fame_public", True) else "🔒 비공개(숨김)"
        await core.safe_send_response(
            interaction,
            f"✅ 명예 서포터 전당 설정이 업데이트되었습니다! (**상태:** `{pub_txt}` · **메시지:** `{updated.get('hall_of_fame_msg') or '기본 응원 문구'}`)",
            ephemeral=True,
        )


class SponsorView(core.SafeView):
    _v2_overflow_menus = (
        {
            'row': 0,
            'groups': (
                ('🔗 후원·약관 링크', ('GitHub Sponsors', '이용약관')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'GitHub Sponsors': 'GitHub Sponsors 후원 페이지로 이동합니다.',
        '이용약관': '이용약관 및 개인정보처리방침 문서로 이동합니다.',
    }
    _v2_collapsible_mode = "accordion"
    """GitHub Sponsors 후원 페이지 바로가기 및 명예 서포터 전당(Hall of Fame) 탭 뷰"""
    _v2_hero_cta = ("btn_tab_info",)

    def __init__(self, bot_user_id: Optional[int] = None, mode: str = "info"):
        super().__init__(timeout=300)
        self.bot_user_id = bot_user_id
        self.mode = "hof" if mode == "hof" else "info"
        self.page = 0
        self.add_item(
            discord.ui.Button(
                label="GitHub Sponsors로 후원하기",
                emoji="💖",
                style=discord.ButtonStyle.link,
                url=SPONSOR_URL,
                row=0,
            )
        )
        self.add_item(
            discord.ui.Button(
                label="📜 이용약관 & 개인정보처리방침",
                style=discord.ButtonStyle.link,
                url=core.TERMS_PRIVACY_DOC_URL,
                row=0,
            )
        )
        self._sync_buttons()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        if not msg:
            return
        for row in getattr(msg, "components", []) or []:
            for comp in getattr(row, "children", []) or []:
                lbl = getattr(comp, "label", "") or ""
                st = getattr(comp, "style", None)
                if "명예 서포터 전당" in lbl and st == discord.ButtonStyle.success:
                    self.mode = "hof"
                elif "후원 안내" in lbl and st == discord.ButtonStyle.primary:
                    self.mode = "info"
        self._sync_buttons()

    def _sync_buttons(self):
        self.btn_tab_info.style = discord.ButtonStyle.primary if self.mode == "info" else discord.ButtonStyle.secondary
        self.btn_tab_hof.style = discord.ButtonStyle.success if self.mode == "hof" else discord.ButtonStyle.secondary

    @discord.ui.button(label="💖 후원 안내", style=discord.ButtonStyle.primary, row=1)
    async def btn_tab_info(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.mode = "info"
        self._sync_buttons()
        embed = await asyncio.to_thread(build_sponsor_embed, interaction.client.user)
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="🏆 명예 서포터 전당", style=discord.ButtonStyle.secondary, row=1)
    async def btn_tab_hof(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.mode = "hof"
        self._sync_buttons()
        embed = await asyncio.to_thread(build_sponsor_hall_of_fame_embed, interaction.client.user, self.page)
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="✍️ 내 전당 메시지·공개 설정", style=discord.ButtonStyle.secondary, row=1)
    async def btn_edit_hof_msg(self, interaction: discord.Interaction, button: discord.ui.Button):
        st = core.get_user_supporter_status(interaction.user.id)
        if not st.get("is_supporter"):
            await core.safe_send_response(
                interaction,
                "💖 **명예 서포터 전당 메시지 설정** 은 현재 활성 후원자만 이용할 수 있습니다.\n"
                "후원 후 봇 소유자(`팀 봉화`)가 후원자 등록을 완료하면 전용 칭호·카드 테마·전당 메시지를 자유롭게 꾸밀 수 있습니다!",
                ephemeral=True,
            )
            return
        await core.safe_send_modal(interaction, SupporterHallOfFameModal(self, st))


async def _send_supporter_welcome_dm(bot, user_id: int, status: dict) -> bool:
    """봇 주인이 후원자 등급·칭호·배지를 부여했을 때 대상 유저에게 자동으로 축하 및 치장 혜택 사용법 안내 DM을 발송합니다."""
    if not bot or not user_id:
        return False
    try:
        user_obj = bot.get_user(int(user_id)) or await bot.fetch_user(int(user_id))
        if not user_obj:
            return False
        exp_txt = f"`{status.get('expires_at')}` ({status.get('expiry_badge', '')})" if status.get("expires_at") else "`♾️ 무기한 (영구 기념)`"
        dm_embed = discord.Embed(
            title="💖 [팀 봉화 · norosi] 공식 후원자 치장 혜택 지급 안내",
            description=(
                f"안녕하세요, **{status.get('user_name', user_obj.display_name)}** 님!\n"
                "**팀 봉화 (norosi)** 의 24/7 안정적인 호스팅과 운영을 후원해주셔서 진심으로 감사드립니다. 🙇‍♂️\n\n"
                "**🎁 지급된 후원자 전용 치장(Cosmetic) 혜택 요약**\n"
                f"• **부여 등급 (Tier):** **`{status.get('tier_label', '💖 Tier 1 · 공식 서포터')}`**\n"
                f"• **전용 장착 칭호:** **`{status.get('display_title', '💖 [봉화 후원자]')}`**\n"
                f"• **프로필 전용 배지:** 🎖️ **`{status.get('display_badge', '💖 봉화 후원자')}`**\n"
                f"• **유효 기간:** {exp_txt}\n\n"
                "**✨ 후원자 전용 치장 기능 200% 활용 가이드**\n"
                "1️⃣ **프로필 카드(`PNG`) 전용 테마 4종 변경:** `/설정` (`👤 개인 1p` ➔ `🪪 통합 PNG 프로필카드` 또는 `🏷️ 칭호 상점 & 배지`)에서 `💖 로즈골드 프리미엄`, `🌌 오로라 퍼플 네온`, `🌸 세카이 민트 홀로그램`, `🌙 미드나잇 로얄 골드` 테마를 자유롭게 선택하세요!\n"
                "2️⃣ **명예 서포터 전당 한 줄 메시지 등록:** `/후원` ➔ **`[✍️ 내 전당 메시지·공개 설정]`** 버튼에서 응원 한마디와 공개/비공개 여부를 설정할 수 있습니다."
            ),
            color=discord.Color.from_rgb(244, 114, 182),
            timestamp=datetime.datetime.now(core.KST),
        )
        dm_embed.set_footer(text="팀 봉화 (소유주 : 아시) • 모든 후원 혜택은 밸런스에 영향을 주지 않는 100% 치장 전용입니다.")
        await core.send_v2(user_obj, embed=dm_embed)
        return True
    except Exception:
        return False


async def _is_stats_bot_owner(bot, user: Optional[discord.abc.User]) -> bool:
    """후원자 칭호/배지 관리 권한 검증: 오직 봇 주인(소유자)만 True 반환"""
    if user is None:
        return False
    uid = int(getattr(user, "id", 0) or 0)
    if core.BOT_OWNER_ID and uid == int(core.BOT_OWNER_ID):
        return True
    checker = getattr(bot, "is_bot_owner_user", None)
    if callable(checker):
        try:
            return bool(await checker(user))
        except Exception:
            pass
    is_owner_fn = getattr(bot, "is_owner", None)
    if callable(is_owner_fn):
        try:
            return bool(await is_owner_fn(user))
        except Exception:
            pass
    return False


class SupporterCustomModal(core.SafeModal, title="💖 [봇주인] 후원자 칭호·배지·만료일 설정"):
    _modal_intro = '[봇주 전용] 후원자의 전용 칭호·배지·이모지·메모를 커스텀 설정합니다.'
    _modal_field_descriptions = {
        "target_id_input": "후원 혜택을 부여할 대상 이용자의 Discord 유저 ID입니다.",
        "custom_title_input": "프로필과 명예의 전당에 표시할 전용 칭호입니다.",
        "custom_title_emoji_input": "칭호 앞에 붙일 대표 이모지입니다. (선택)",
        "custom_badge_input": "프로필 카드에 표시될 전용 후원 배지 텍스트입니다.",
        "note_input": "만료일(YYYY-MM-DD 또는 영구) 및 관리자 메모를 입력하세요.",
    }
    target_id_input = discord.ui.TextInput(
        label="대상 유저 Discord ID (숫자)",
        placeholder="예: 123456789012345678",
        required=True,
        max_length=30,
    )
    custom_title_input = discord.ui.TextInput(
        label="커스텀 후원 칭호명 (비우면 기본 프리셋 사용)",
        placeholder="예: [봉화 명예 후원자] (초기화하려면 '초기화' 입력)",
        required=False,
        max_length=40,
    )
    custom_title_emoji_input = discord.ui.TextInput(
        label="커스텀 칭호 이모지 (선택)",
        placeholder="예: 💖, 💝, 🌟",
        required=False,
        max_length=10,
    )
    custom_badge_input = discord.ui.TextInput(
        label="커스텀 프로필 배지명 및 이모지 (선택)",
        placeholder="예: 💝|봉화 로얄 서포터 ('이모지|이름' 또는 '초기화')",
        required=False,
        max_length=45,
    )
    note_input = discord.ui.TextInput(
        label="만료일(YYYY-MM-DD/+30d) 및 메모 ('만료일|메모' 형식 가능)",
        placeholder="예: 2027-01-31|GitHub Sponsors $5 (또는 '+30d|월간후원', '무기한|영구')",
        required=False,
        max_length=110,
    )

    def __init__(self, parent_view: "SupporterManageView"):
        super().__init__()
        self.parent_view = parent_view
        if parent_view.target_user_id:
            self.target_id_input.default = str(parent_view.target_user_id)
            try:
                cur_st = core.get_user_supporter_status(parent_view.target_user_id)
                exp_s = cur_st.get("expires_at") or ""
                memo_s = cur_st.get("note") or ""
                if exp_s and memo_s:
                    self.note_input.default = f"{exp_s}|{memo_s}"[:110]
                elif exp_s:
                    self.note_input.default = exp_s
                elif memo_s:
                    self.note_input.default = memo_s[:110]
            except Exception:
                pass

    async def on_submit(self, interaction: discord.Interaction):
        if not await _is_stats_bot_owner(self.parent_view.bot, interaction.user):
            await core.safe_send_response(
                interaction,
                "❌ **권한 거부:** `!후원자-관리` 기능은 **👑 봇 주인(소유자)** 만 접근할 수 있습니다.",
                ephemeral=True,
            )
            return

        raw_id = (self.target_id_input.value or "").strip()
        digits = "".join(ch for ch in raw_id if ch.isdigit())
        if not digits:
            await core.safe_send_response(interaction, "❌ 올바른 Discord 유저 ID(숫자)를 입력해주세요.", ephemeral=True)
            return
        uid = int(digits)
        self.parent_view.target_user_id = uid
        _u_obj = interaction.client.get_user(uid) if interaction.client else None
        self.parent_view.target_user_name = (_u_obj.display_name if _u_obj else "")

        raw_title = (self.custom_title_input.value or "").strip()
        raw_t_emoji = (self.custom_title_emoji_input.value or "").strip()
        raw_badge = (self.custom_badge_input.value or "").strip()
        raw_note_exp = (self.note_input.value or "").strip()

        c_title = "" if raw_title in ("초기화", "기본", "reset") else (raw_title if raw_title else None)
        c_t_emoji = "" if raw_title in ("초기화", "기본", "reset") else (raw_t_emoji if raw_t_emoji else None)

        c_b_name = None
        c_b_emoji = None
        if raw_badge in ("초기화", "기본", "reset"):
            c_b_name = ""
            c_b_emoji = ""
        elif raw_badge:
            if "|" in raw_badge:
                b_em, b_nm = raw_badge.split("|", 1)
                c_b_emoji = b_em.strip()
                c_b_name = b_nm.strip()
            else:
                c_b_name = raw_badge

        parsed_exp: Optional[str] = None
        parsed_note: Optional[str] = None
        if raw_note_exp:
            if "|" in raw_note_exp:
                exp_part, note_part = raw_note_exp.split("|", 1)
                parsed_exp = exp_part.strip()
                parsed_note = note_part.strip()
            elif (
                raw_note_exp.startswith("+")
                or raw_note_exp in ("영구", "무기한", "초기화", "reset")
                or (len(raw_note_exp) >= 8 and raw_note_exp[:4].isdigit() and "-" in raw_note_exp)
            ):
                parsed_exp = raw_note_exp
            else:
                parsed_note = raw_note_exp

        st = await asyncio.to_thread(
            core.manage_supporter_perks,
            uid,
            action="grant_all",
            title_id=self.parent_view.selected_title_id,
            custom_title=c_title,
            custom_emoji=c_t_emoji,
            custom_badge_name=c_b_name,
            custom_badge_emoji=c_b_emoji,
            note=parsed_note,
            expires_at=parsed_exp,
            equip_now=True,
        )
        dm_ok = await _send_supporter_welcome_dm(self.parent_view.bot, uid, st)
        dm_tag = " (💌 축하·안내 DM 발송 완료)" if dm_ok else " (ℹ️ DM 비활성 유저)"
        await self.parent_view.refresh_message(
            interaction,
            notice=f"✅ **`{uid}`** 유저에게 후원자 전용 칭호·배지 및 커스텀 설정을 적용했습니다!{dm_tag}",
        )


class SupporterSearchFilterModal(core.SafeModal, title="🔎 후원자 키워드 검색 & 만료일 빠른 변경"):
    _modal_intro = "후원자 닉네임·유저 ID·칭호로 목록을 검색하거나 만료일을 빠르게 수정할 수 있습니다."
    _modal_field_descriptions = {
        "search_input": "검색할 키워드 또는 유저 ID (비우면 전체 표시)",
        "expiry_input": "선택한 후원자의 새 만료일(YYYY-MM-DD / 영구, 선택)",
    }
    search_input = discord.ui.TextInput(
        label="후원자 검색어 (닉네임/ID/칭호/메모 · 비우면 전체)",
        placeholder="예: 아시, 로얄, 123456 (전체 보기는 비워두세요)",
        required=False,
        max_length=50,
    )
    expiry_input = discord.ui.TextInput(
        label="[선택된 대상] 만료일 변경 (YYYY-MM-DD / +30d / 무기한)",
        placeholder="선택된 유저의 만료일만 빠르게 변경할 때 입력 (예: +30d, 2027-03-01, 무기한)",
        required=False,
        max_length=25,
    )

    def __init__(self, parent_view: "SupporterManageView"):
        super().__init__()
        self.parent_view = parent_view
        if parent_view.search_query:
            self.search_input.default = parent_view.search_query

    async def on_submit(self, interaction: discord.Interaction):
        if not await _is_stats_bot_owner(self.parent_view.bot, interaction.user):
            await core.safe_send_response(interaction, "❌ **권한 거부:** 봇 주인만 접근할 수 있습니다.", ephemeral=True)
            return
        q = (self.search_input.value or "").strip()
        exp_val = (self.expiry_input.value or "").strip()
        self.parent_view.search_query = q
        self.parent_view.page = 0
        notes = []
        if q:
            notes.append(f"🔎 검색어 **`{q}`** 필터 적용")
        else:
            notes.append("🔎 검색어 필터 해제 (전체 표시)")
        if exp_val and self.parent_view.target_user_id:
            st = await asyncio.to_thread(
                core.manage_supporter_perks,
                self.parent_view.target_user_id,
                action="grant_all",
                title_id=self.parent_view.selected_title_id,
                expires_at=exp_val,
                equip_now=False,
            )
            notes.append(f"📅 <@{self.parent_view.target_user_id}> 만료일 ➔ **`{st.get('expires_at') or '무기한'}`** ({st.get('expiry_badge')})")
        await self.parent_view.refresh_message(interaction, notice=" ｜ ".join(notes))


class SupporterManageView(core.SafeView):
    """👑 [봇 주인 전용] 후원자 데이터베이스 기반 등급·칭호·배지·만료일 대시보드 뷰"""
    _v2_hero_cta = ('btn_grant_all',)
    _v2_overflow_menus = (
        {
            'row': 3,
            'groups': (
                ('🛠️ 개별 관리', ('btn_grant_title', 'btn_toggle_badge', 'btn_open_custom_modal', 'btn_open_search_modal', 'btn_filter_tier')),
                ('⚠️ 회수', ('btn_revoke_title', 'btn_revoke_all')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'btn_grant_title': '선택한 후원자에게 칭호를 부여합니다.',
        'btn_toggle_badge': '후원자 배지 표시를 전환합니다.',
        'btn_open_custom_modal': '유저 ID를 직접 입력해 관리합니다.',
        'btn_open_search_modal': '후원자 목록을 키워드로 검색합니다.',
        'btn_filter_tier': '표시할 후원 등급 필터를 순환합니다.',
        'btn_revoke_title': '선택한 후원자의 칭호를 회수합니다.',
        'btn_revoke_all': '선택한 후원자의 모든 혜택을 회수합니다.',
    }
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1

    TIER_FILTER_CYCLE = ("ALL", "supporter_star", "supporter_gold", "supporter", "EXPIRING")
    TIER_FILTER_LABELS = {
        "ALL": "🌐 전체 등급",
        "supporter_star": "🌟 Tier 3 (명예)",
        "supporter_gold": "💝 Tier 2 (로얄)",
        "supporter": "💖 Tier 1 (공식)",
        "EXPIRING": "⚠️ 만료임박·만료",
    }

    def __init__(self, bot, owner_id: int, target_user_id: Optional[int] = None, target_user_name: str = ""):
        super().__init__(timeout=600)
        self.bot = bot
        self.owner_id = owner_id
        self.target_user_id: Optional[int] = target_user_id
        self.target_user_name: str = target_user_name
        self.selected_title_id: str = "supporter"
        self.tier_filter: str = "ALL"
        self.search_query: str = ""
        self.page: int = 0
        self.per_page: int = 8
        self._sync_components()

    def _get_filtered_supporters(self, all_supporters: list[dict]) -> list[dict]:
        pool = all_supporters
        if self.tier_filter == "EXPIRING":
            pool = [s for s in pool if s.get("is_expiring_soon") or s.get("is_expired")]
        elif self.tier_filter != "ALL":
            pool = [s for s in pool if s.get("tier_key") == self.tier_filter]
        if self.search_query:
            q_low = self.search_query.lower()
            pool = [
                s for s in pool
                if q_low in str(s.get("user_id", "")).lower()
                or q_low in str(s.get("user_name", "")).lower()
                or q_low in str(s.get("display_title", "")).lower()
                or q_low in str(s.get("note", "")).lower()
            ]
        return pool

    def _sync_components(self, all_supporters: Optional[list[dict]] = None):
        if all_supporters is None:
            try:
                all_supporters = core.list_all_supporters()
            except Exception:
                all_supporters = []

        for opt in self.title_preset_select.options:
            opt.default = (opt.value == self.selected_title_id)

        filtered = self._get_filtered_supporters(all_supporters)
        total_pages = max(1, (len(filtered) + self.per_page - 1) // self.per_page)
        if self.page >= total_pages:
            self.page = max(0, total_pages - 1)

        self.btn_prev_page.disabled = (self.page <= 0)
        self.btn_next_page.disabled = (self.page >= total_pages - 1)
        short_filter = {
            "ALL": "전체",
            "supporter_star": "T3",
            "supporter_gold": "T2",
            "supporter": "T1",
            "EXPIRING": "만료",
        }.get(self.tier_filter, "전체")
        self.btn_filter_tier.label = "검색중" if self.search_query else short_filter

        # 후원자 DB 빠른 선택 드롭다운 구성 (최대 25명)
        db_options: list[discord.SelectOption] = []
        source_list = filtered if filtered else all_supporters
        for idx, s in enumerate(source_list[:25], 1):
            uid_s = str(s.get("user_id") or "")
            if not uid_s:
                continue
            u_name = str(s.get("user_name") or f"User({uid_s})")
            t_code = str(s.get("tier_code") or "T1")
            t_name = str(s.get("tier_name") or "공식 서포터")
            d_title = str(s.get("display_title") or "💖 [봉화 후원자]")
            exp_b = str(s.get("expiry_badge") or "♾️ 무기한")
            lbl = f"{idx:02d}. [{t_code} {t_name}] {u_name} ({exp_b})"[:100]
            desc = f"칭호: {d_title} · ID: {uid_s}"[:100]
            db_options.append(
                discord.SelectOption(
                    label=lbl,
                    value=uid_s,
                    description=desc,
                    emoji=s.get("tier_emoji") or "💖",
                    default=(self.target_user_id is not None and str(self.target_user_id) == uid_s),
                )
            )
        if not db_options:
            db_options.append(
                discord.SelectOption(
                    label="현재 등록된 후원자가 없습니다",
                    value="NONE",
                    description="상단 유저 검색 또는 [✍️ 직접입력]으로 첫 후원자를 등록하세요",
                    emoji="ℹ️",
                )
            )
        self.supporter_db_select.options = db_options[:25]

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not await _is_stats_bot_owner(self.bot, interaction.user):
            await core.safe_send_response(
                interaction,
                "❌ **접근 제한:** 후원자 칭호·배지 대시보드는 **👑 봇 주인(소유자)** 만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return False
        return True

    def build_embed(self, notice: str = "") -> discord.Embed:
        data = core.get_cached_data_ro()
        supporters = core.list_all_supporters(data)
        self._sync_components(supporters)

        total_cnt = len(supporters)
        t3_cnt = sum(1 for s in supporters if s.get("tier_key") == "supporter_star")
        t2_cnt = sum(1 for s in supporters if s.get("tier_key") == "supporter_gold")
        t1_cnt = sum(1 for s in supporters if s.get("tier_key") == "supporter")
        badge_cnt = sum(1 for s in supporters if s.get("has_badge"))
        custom_cnt = sum(1 for s in supporters if s.get("custom_title") or s.get("custom_badge_name"))
        expiring_cnt = sum(1 for s in supporters if s.get("is_expiring_soon") or s.get("is_expired"))

        embed = discord.Embed(
            title="👑 [봇 주인 전용] 후원자 등급 & 칭호 통합 대시보드",
            description=(
                "실시간 후원자 데이터베이스(`user_profiles`)를 기반으로 **후원자별 등급(Tier) · 장착 칭호 · 프로필 배지 · 구독 만료일(D-Day)** 을 통합 관리합니다.\n"
                "*(혜택 부여 시 대상 유저에게 축하 및 치장 테마 가이드 DM이 자동 발송됩니다)*"
            ),
            color=discord.Color.from_rgb(255, 105, 180),
        )
        if notice:
            embed.add_field(name="📢 처리 결과", value=notice, inline=False)

        # 1. 대시보드 KPI 요약 현황판
        embed.add_field(
            name="📊 후원자 데이터베이스 등급·칭호·만료 현황판",
            value=(
                f"• **총 등록 후원자:** **`{total_cnt:,}명`** (🎖️ 배지 활성 `{badge_cnt:,}명` · ✨ 커스텀 `{custom_cnt:,}명` · ⚠️ 만료임박/만료 `{expiring_cnt:,}명`)\n"
                f"• **등급별 분포:** 🌟 **Tier 3 명예** `{t3_cnt}명` ｜ 💝 **Tier 2 로얄** `{t2_cnt}명` ｜ 💖 **Tier 1 공식** `{t1_cnt}명`"
            ),
            inline=False,
        )

        # 2. 현재 선택된 대상 유저 상세 카드
        if self.target_user_id:
            status = core.get_user_supporter_status(self.target_user_id, data=data)
            preset_str = ", ".join(f"`{lbl}`" for lbl in status["owned_preset_labels"]) if status["owned_preset_labels"] else "`없음`"
            custom_t = (
                f"**`{status['custom_emoji'] or status['tier_emoji']} [{status['custom_title']}]`**"
                if status["custom_title"]
                else "`미설정 (기본 등급 프리셋 칭호 사용)`"
            )
            exp_detail = f"`{status['expires_at']}` (**{status['expiry_badge']}**)" if status.get("expires_at") else f"**{status.get('expiry_badge', '♾️ 무기한')}**"
            hof_state = "🟢 공개" if status.get("hall_of_fame_public", True) else "🔒 비공개"
            embed.add_field(
                name=f"🎯 선택된 관리 대상: {status['user_name']} (`{self.target_user_id}`)",
                value=(
                    f"• **유저 멘션:** <@{self.target_user_id}> ｜ **자격:** {'💖 **활성 후원자**' if status['is_supporter'] else '⚪ **일반 유저**'} ｜ **전당:** `{hof_state}`\n"
                    f"• **후원자 등급 (Tier):** **`{status['tier_label']}`** ｜ **카드 테마:** `{status.get('profile_theme', 'rosegold')}`\n"
                    f"• **현재 표시 칭호:** **`{status['display_title']}`** *(장착 ID: `{status['equipped_title']}`)*\n"
                    f"• **보유 등급 칭호:** {preset_str}\n"
                    f"• **커스텀 칭호 / 전용 배지:** {custom_t} ｜ 🎖️ **`{status['display_badge']}`**\n"
                    f"• **등록일 / 만료일 / 메모:** 📅 `{status['since'] or '-'}` ➔ {exp_detail} ｜ 📝 `{status['note'] or '-'}`"
                ),
                inline=False,
            )
        else:
            embed.add_field(
                name="🎯 선택된 관리 대상",
                value="아래 **`📋 후원자 DB 리스트 선택`** 또는 **`👤 서버 유저 검색`** 드롭다운에서 조회·편집할 유저를 선택하세요.",
                inline=False,
            )

        # 3. 후원자 등급 & 칭호 대시보드 리스트 (필터 & 검색어 & 페이지네이션)
        filtered = self._get_filtered_supporters(supporters)
        total_pages = max(1, (len(filtered) + self.per_page - 1) // self.per_page)
        start_idx = self.page * self.per_page
        page_items = filtered[start_idx : start_idx + self.per_page]
        filter_title = self.TIER_FILTER_LABELS.get(self.tier_filter, "🌐 전체 등급")
        if self.search_query:
            filter_title += f" · 검색: '{self.search_query}'"

        if page_items:
            rows = []
            for offset, s in enumerate(page_items, start=start_idx + 1):
                uid = s["user_id"]
                u_name = s["user_name"]
                tier_lbl = s["tier_label"]
                disp_title = s["display_title"]
                badge_info = f"🎖️`{s['display_badge']}`" if s["has_badge"] else "⚪`배지OFF`"
                exp_badge = s.get("expiry_badge", "♾️ 무기한")
                custom_tag = " ✨`커스텀`" if s["custom_title"] else ""
                memo_tag = f"\n　└ 📝 *{s['note']}* (`📅 {s['since']}` · `{exp_badge}`)" if s["note"] else f" · `📅 {s['since']}` · `{exp_badge}`"
                sel_mark = "👉 " if (self.target_user_id and str(self.target_user_id) == str(uid)) else ""
                rows.append(
                    f"{sel_mark}**`#{offset:02d}`** <@{uid}> (**{u_name}** · `{uid}`)\n"
                    f"　├ **등급:** **`{tier_lbl}`** ｜ **칭호:** **`{disp_title}`**{custom_tag}\n"
                    f"　└ **배지:** {badge_info}{memo_tag}"
                )
            list_text = "\n".join(rows)
            if len(list_text) > 1020:
                list_text = list_text[:1015] + "\n..."
            embed.add_field(
                name=f"📋 후원자 등급 & 칭호 리스트 — {filter_title} ({len(filtered)}명 · {self.page + 1}/{total_pages}p)",
                value=list_text,
                inline=False,
            )
        else:
            empty_msg = (
                "현재 후원자 데이터베이스에 등록된 후원자가 없습니다."
                if total_cnt == 0
                else f"선택한 조건(**{filter_title}**)에 해당하는 후원자가 없습니다. `🔍 필터` 또는 `🔎 검색·만료일` 버튼을 눌러 초기화하세요."
            )
            embed.add_field(
                name=f"📋 후원자 등급 & 칭호 리스트 — {filter_title} (0명)",
                value=empty_msg,
                inline=False,
            )

        embed.add_field(
            name="🧭 버튼 안내",
            value=core.build_button_guide(
                ("일괄부여", "선택한 프리셋 등급·칭호·배지 한번에 지급"),
                ("칭호", "등급·칭호만 변경"),
                ("배지", "프로필 후원 배지 ON/OFF"),
                ("ID입력", "유저 ID·커스텀 칭호·만료일 직접 입력"),
                ("검색", "이름·ID 검색 및 필터"),
            ),
            inline=False,
        )
        embed.set_footer(text="🔒 [봇 주인 전용 대시보드] 드롭다운에서 후원자를 선택하면 등급·칭호·배지·만료일을 즉시 변경할 수 있습니다.")
        return embed

    async def refresh_message(self, interaction: discord.Interaction, notice: str = ""):
        if not interaction.response.is_done():
            await core.safe_defer(interaction)
        embed = await asyncio.to_thread(self.build_embed, notice)
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.select(
        cls=discord.ui.UserSelect,
        placeholder="👤 [신규/검색] 서버 내 디스코드 유저를 검색해 대상 지정...",
        min_values=1,
        max_values=1,
        row=0,
    )
    async def select_target_user(self, interaction: discord.Interaction, select: discord.ui.UserSelect):
        picked = select.values[0]
        self.target_user_id = int(picked.id)
        self.target_user_name = getattr(picked, "display_name", "") or ""
        await self.refresh_message(interaction, notice=f"🎯 관리 대상 유저가 **{picked.display_name}** (`{picked.id}`) 님으로 선택되었습니다.")

    @discord.ui.select(
        placeholder="📋 [후원자 DB 리스트] 등록된 후원자를 선택해 등급·칭호 상세 관리...",
        row=1,
        options=[
            discord.SelectOption(label="후원자 DB 로딩 중...", value="NONE"),
        ],
    )
    async def supporter_db_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        val = select.values[0]
        if val == "NONE" or not val.isdigit():
            await core.safe_send_response(interaction, "ℹ️ 아직 등록된 후원자가 없습니다. 상단 유저 검색 또는 ID 입력 모달로 등록해주세요.", ephemeral=True)
            return
        self.target_user_id = int(val)
        st = await asyncio.to_thread(core.get_user_supporter_status, self.target_user_id)
        self.target_user_name = str(st.get("user_name") or "")
        if st.get("tier_key") in core.SUPPORTER_TITLE_KEYS:
            self.selected_title_id = st["tier_key"]
        await self.refresh_message(
            interaction,
            notice=f"📋 후원자 리스트에서 **{st['user_name']}** (`{self.target_user_id}`) — **`{st['tier_label']}`** 님을 불러왔습니다.",
        )

    @discord.ui.select(
        placeholder="🏷️ 부여/변경할 후원자 등급(Tier) & 전용 칭호 프리셋 선택...",
        row=2,
        options=[
            discord.SelectOption(
                label="💖 [Tier 1 · 공식 서포터] 💖 [봉화 후원자]",
                value="supporter",
                description="Tier 1 공식 서포터 등급 및 [봉화 후원자] 전용 칭호",
                default=True,
            ),
            discord.SelectOption(
                label="💝 [Tier 2 · 로얄 서포터] 💝 [봉화 로얄 서포터]",
                value="supporter_gold",
                description="Tier 2 로얄 서포터 등급 및 [봉화 로얄 서포터] 전용 칭호 (하위 칭호 포함)",
            ),
            discord.SelectOption(
                label="🌟 [Tier 3 · 명예 후원자] 🌟 [세카이 명예 후원자]",
                value="supporter_star",
                description="Tier 3 명예 후원자 등급 및 [세카이 명예 후원자] 전용 칭호 (전 등급 칭호 포함)",
            ),
        ],
    )
    async def title_preset_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        self.selected_title_id = select.values[0]
        t_meta = core.SUPPORTER_TIER_META.get(self.selected_title_id, core.SUPPORTER_TIER_META["supporter"])
        await self.refresh_message(
            interaction,
            notice=f"🏷️ 부여할 등급·칭호 프리셋을 **`{t_meta['tier_label']}`** (`{t_meta['full_title']}`) 항목으로 선택했습니다.",
        )

    @discord.ui.button(label="일괄부여", style=discord.ButtonStyle.success, row=3)
    async def btn_grant_all(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.target_user_id:
            await core.safe_send_response(interaction, "❌ 먼저 관리할 대상 유저를 선택하거나 ID를 입력해주세요.", ephemeral=True)
            return
        await core.safe_defer(interaction)
        st = await asyncio.to_thread(
            core.manage_supporter_perks,
            self.target_user_id,
            user_name=self.target_user_name,
            action="grant_all",
            title_id=self.selected_title_id,
            equip_now=True,
        )
        dm_ok = await _send_supporter_welcome_dm(self.bot, self.target_user_id, st)
        dm_tag = " *(💌 축하·안내 DM 발송 완료)*" if dm_ok else ""
        await self.refresh_message(
            interaction,
            notice=f"✅ <@{self.target_user_id}> 님에게 **`{st['tier_label']}`** 등급과 **`{st['display_title']}`** 칭호 및 프로필 배지를 일괄 부여했습니다!{dm_tag}",
        )

    @discord.ui.button(label="칭호", style=discord.ButtonStyle.primary, row=3)
    async def btn_grant_title(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.target_user_id:
            await core.safe_send_response(interaction, "❌ 먼저 관리할 대상 유저를 선택하거나 ID를 입력해주세요.", ephemeral=True)
            return
        await core.safe_defer(interaction)
        st = await asyncio.to_thread(
            core.manage_supporter_perks,
            self.target_user_id,
            user_name=self.target_user_name,
            action="grant_title",
            title_id=self.selected_title_id,
            equip_now=True,
        )
        dm_ok = await _send_supporter_welcome_dm(self.bot, self.target_user_id, st)
        dm_tag = " *(💌 안내 DM 발송 완료)*" if dm_ok else ""
        await self.refresh_message(
            interaction,
            notice=f"🏷️ <@{self.target_user_id}> 님의 등급·칭호를 **`{st['tier_label']}`** (`{st['display_title']}`) 항목으로 변경했습니다!{dm_tag}",
        )

    @discord.ui.button(label="배지", style=discord.ButtonStyle.secondary, row=3)
    async def btn_toggle_badge(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.target_user_id:
            await core.safe_send_response(interaction, "❌ 먼저 관리할 대상 유저를 선택하거나 ID를 입력해주세요.", ephemeral=True)
            return
        await core.safe_defer(interaction)
        st = await asyncio.to_thread(
            core.manage_supporter_perks,
            self.target_user_id,
            action="toggle_badge",
        )
        state_str = f"ON (`{st['display_badge']}`)" if st["has_badge"] else "OFF (배지 숨김/회수)"
        await self.refresh_message(
            interaction,
            notice=f"🎖️ <@{self.target_user_id}> 님의 후원자 전용 배지 상태를 **{state_str}** 상태로 변경했습니다.",
        )

    @discord.ui.button(label="ID입력", style=discord.ButtonStyle.primary, row=3)
    async def btn_open_custom_modal(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, SupporterCustomModal(self))

    @discord.ui.button(label="검색", style=discord.ButtonStyle.secondary, row=3)
    async def btn_open_search_modal(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, SupporterSearchFilterModal(self))

    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary, row=4)
    async def btn_prev_page(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = max(0, self.page - 1)
        await self.refresh_message(interaction)

    @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary, row=4)
    async def btn_next_page(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page += 1
        await self.refresh_message(interaction)

    @discord.ui.button(label="전체", style=discord.ButtonStyle.secondary, row=4)
    async def btn_filter_tier(self, interaction: discord.Interaction, button: discord.ui.Button):
        cur_idx = self.TIER_FILTER_CYCLE.index(self.tier_filter) if self.tier_filter in self.TIER_FILTER_CYCLE else 0
        self.tier_filter = self.TIER_FILTER_CYCLE[(cur_idx + 1) % len(self.TIER_FILTER_CYCLE)]
        self.page = 0
        f_lbl = self.TIER_FILTER_LABELS.get(self.tier_filter, "🌐 전체 등급")
        await self.refresh_message(interaction, notice=f"🔍 대시보드 리스트 필터가 **{f_lbl}** 기준으로 변경되었습니다.")

    @discord.ui.button(label="칭호회수", style=discord.ButtonStyle.secondary, row=4)
    async def btn_revoke_title(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.target_user_id:
            await core.safe_send_response(interaction, "❌ 먼저 관리할 대상 유저를 선택하거나 ID를 입력해주세요.", ephemeral=True)
            return
        await core.safe_defer(interaction)
        await asyncio.to_thread(
            core.manage_supporter_perks,
            self.target_user_id,
            action="revoke_title",
        )
        await self.refresh_message(
            interaction,
            notice=f"🗑️ <@{self.target_user_id}> 님의 후원자 전용 칭호를 회수하고 기본 칭호로 초기화했습니다.",
        )

    @discord.ui.button(label="전체회수", style=discord.ButtonStyle.danger, row=4)
    async def btn_revoke_all(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.target_user_id:
            await core.safe_send_response(interaction, "❌ 먼저 관리할 대상 유저를 선택하거나 ID를 입력해주세요.", ephemeral=True)
            return
        if not await self.confirm_destructive_action(
            interaction,
            f"revoke_supporter:{self.target_user_id}",
            f"⚠️ **<@{self.target_user_id}> 님의 모든 후원자 칭호·배지 및 자격을 회수합니다!**\n"
            "정말 회수하시려면 **15초 이내에 `[전체회수]` 버튼을 한 번 더** 눌러주세요.",
        ):
            return
        await core.safe_defer(interaction)
        await asyncio.to_thread(
            core.manage_supporter_perks,
            self.target_user_id,
            action="revoke_all",
        )
        await self.refresh_message(
            interaction,
            notice=f"🚫 <@{self.target_user_id}> 님의 모든 후원자 전용 칭호·배지 및 후원자 자격을 회수했습니다.",
        )


def build_invite_embed(
    bot_user: Optional[discord.abc.User] = None,
    app_id: Optional[int] = None,
) -> discord.Embed:
    bot_id = app_id or getattr(bot_user, "id", None)
    inv_url = core.get_bot_invite_url(bot_id)
    embed = discord.Embed(
        title="🤖 norosi (봉화) 봇 서버 초대 & 공식 서포트 안내",
        description=(
            "어떤 디스코드 서버에서든 **norosi**를 초대해 서버 관리·커뮤니티 자동화·3대 가챠 · 타인의 삶 시뮬레이터·낚시/농장 라이프를 무료로 이용하실 수 있습니다.\n\n"
            "• **🚀 빠른 시작:** 서버 초대 후 채팅창에 **`/설정`** 또는 **`/도움말`** 입력\n"
            "• **🛡️ 안전한 기본 설정:** 감사 로그·고정 메시지·환영 배너·레이드 방어 등 서버 자동화 기능은 초대 시 **기본 OFF** 상태이므로 기존 서버 채널을 어지럽히지 않습니다.\n"
            "• **🎛️ 모듈별 ON/OFF:** 서버 관리자는 `/설정` ➔ `⚙️ 고급 1p` ➔ `🎛️ 서버 기능 ON/OFF`에서 원하는 기능만 켜거나 끌 수 있습니다.\n"
            f"• **🔗 봇 초대 링크:** [여기를 클릭해 내 서버에 초대하기]({inv_url})\n"
            f"• **🏠 공식 서포트 & 문의:** [공식 이슈·서포트 센터]({core.SUPPORT_SERVER_URL}) 또는 `/건의`"
        ),
        color=discord.Color.from_rgb(56, 189, 248),
        timestamp=datetime.datetime.now(core.KST),
    )
    if bot_user and getattr(bot_user, "display_avatar", None):
        embed.set_thumbnail(url=bot_user.display_avatar.url)
    embed.set_footer(text="norosi Public Bot • /약관 및 /데이터삭제 완벽 지원")
    return embed


class InviteHubView(core.SafeView):
    _v2_hero_cta = ("norosi 봇 초대",)
    def __init__(self, bot_user: Optional[discord.abc.User | int] = None):
        super().__init__(timeout=300)
        bot_id = bot_user if isinstance(bot_user, int) else getattr(bot_user, "id", None)
        self.add_item(
            discord.ui.Button(
                label="norosi 봇 초대",
                emoji="🤖",
                style=discord.ButtonStyle.link,
                url=core.get_bot_invite_url(bot_id),
                row=0,
            )
        )
        self.add_item(
            discord.ui.Button(
                label="서포트·문의",
                emoji="🏠",
                style=discord.ButtonStyle.link,
                url=core.SUPPORT_SERVER_URL,
                row=0,
            )
        )
        self.add_item(
            discord.ui.Button(
                label="후원하기",
                emoji="💖",
                style=discord.ButtonStyle.link,
                url=SPONSOR_URL,
                row=0,
            )
        )


class TermsPrivacyView(core.SafeView):
    _v2_hero_cta = ('btn_tos',)
    _v2_overflow_menus = (
        {
            'row': 0,
            'groups': (
                ('🔗 공식 전문 (노션)', ('이용약관 전문', '개인정보처리방침 전문')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        '이용약관 전문': '이용약관 전체 문서를 외부 브라우저에서 엽니다.',
        '개인정보처리방침 전문': '개인정보처리방침 전문을 외부 브라우저에서 엽니다.',
    }
    _v2_collapsible_mode = "accordion"
    """/약관 4대 법률·컴플라이언스 탭 뷰 (이용약관 / 개인정보처리방침 / 저작권·면책 / 건전운영·사행성방지)"""

    def __init__(self, tab: str = "tos"):
        super().__init__(timeout=300)
        self.tab = tab
        self.add_item(
            discord.ui.Button(
                label="📄 이용약관 전문 (노션)",
                style=discord.ButtonStyle.link,
                url=core.TERMS_PRIVACY_DOC_URL,
                row=1,
            )
        )
        self.add_item(
            discord.ui.Button(
                label="🔒 개인정보처리방침 전문 (노션)",
                style=discord.ButtonStyle.link,
                url=core.PRIVACY_POLICY_DOC_URL,
                row=1,
            )
        )
        self._sync_styles()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        embeds = getattr(msg, "embeds", None) or []
        if embeds:
            title = str(getattr(embeds[0], "title", "") or "")
            if "개인정보" in title:
                self.tab = "privacy"
            elif "저작권" in title:
                self.tab = "ip"
            elif "건전" in title:
                self.tab = "fair"
            else:
                self.tab = "tos"
        self._sync_styles()

    def _sync_styles(self):
        self.btn_tos.style = discord.ButtonStyle.primary if self.tab == "tos" else discord.ButtonStyle.secondary
        self.btn_privacy.style = discord.ButtonStyle.primary if self.tab == "privacy" else discord.ButtonStyle.secondary
        self.btn_ip.style = discord.ButtonStyle.primary if self.tab == "ip" else discord.ButtonStyle.secondary
        self.btn_fair.style = discord.ButtonStyle.primary if self.tab == "fair" else discord.ButtonStyle.secondary

    def build_embed(self) -> discord.Embed:
        self._sync_styles()
        if self.tab == "privacy":
            title = "🔒 개인정보 처리방침 및 데이터 자기결정권 안내 (2026-12-10 개정)"
            desc = (
                "**1. 수집·저장하는 데이터 항목 (최소 수집 원칙)**\n"
                "• **필수 식별자:** 디스코드 유저 ID, 서버(Guild) ID, 채널 ID, 표시 닉네임\n"
                "• **개인 이용 데이터:** 출석부·생일·파트너·개인 알림·애청곡, 무료 활동 포인트(크리스탈·골드), 프로세카·원신·스타레일·낚시(가방·수족관·도감)·농장·펫·타인의 삶 진행 데이터\n"
                "• **서버 관리·통계:** 서버 설정값(기능별 ON/OFF, 역할·티켓·D-Day) 및 서버 채팅·음성 활동 통계(관리자가 `/서버통계` 드롭다운에서 비공개·집계 제외 채널을 개별 지정 가능)\n"
                "• **건의사항(`/건의`):** 익명 선택 시 유저 ID·닉네임 미수집(회신용 이메일 필수) / 계정 공개 선택 시 ID·닉네임 및 회신용 이메일(미작성 시 봇 DM 수신 허용 필요) 포함 접수 후 **6개월** 보관\n"
                "• **민감정보 미수집:** 실명, 전화번호, 주민등록번호, 비밀번호, 금융·결제정보 및 일반 이용 시 이메일 주소는 수집하지 않습니다 (`/건의` 회신용으로 직접 입력한 이메일은 답변 처리 목적으로만 사용).\n\n"
                "**2. 메시지 콘텐츠(Message Content Intent) 처리 원칙**\n"
                "• 일반 채팅 원문은 별도 DB에 영구 저장하지 않으며, 서버 관리자가 명시적으로 켠(기본 OFF 옵트인) **감사 로그·링크 보정·이모지 업스케일·고정 메시지** 동작 시에만 실시간으로 처리합니다.\n"
                "• 감사 로그·티켓 아카이브·웹훅 대리 전송을 활성화한 서버 관리자는 서버 내 멤버에게 운영 사실을 사전 고지할 책임이 있습니다.\n\n"
                "**3. 외부 연동 및 즉시 삭제권 (`Right to Erasure`)**\n"
                "• **외부 API 연동:** Firebase(클라우드 DB 백업), 공개 팬 DB, 기상청/Open-Meteo, YouTube/Spotify/SoundCloud 외부 링크 연동 외 영리 목적 제3자 판매 없음\n"
                "• **즉시 파기:** 개인 기록은 **`/데이터삭제`**, 서버 설정·통계는 관리자 전용 **`/서버데이터삭제`** 명령어로 즉시 영구 파기할 수 있습니다."
            )
            color = 0x10B981
        elif self.tab == "ip":
            title = "⚖️ 저작권 · 상표권 · 비공식 팬 콘텐츠 면책 고지"
            desc = (
                "**1. 비공식 무료 팬 시뮬레이터 면책 조항**\n"
                "• 본 봇의 프로젝트 세카이, 원신, 붕괴: 스타레일 시뮬레이터 및 메타데이터는 **원저작사(SEGA, Colorful Palette, Crypton Future Media, COGNOSPHERE/HoYoverse)와 제휴·승인받지 않은 비공식 무료 팬 도구**입니다.\n"
                "• 모든 캐릭터·일러스트·음원·명칭의 지식재산권은 각 원저작권자에게 있으며, 권리자 요청(DMCA/Takedown) 시 지체 없이 수정·삭제합니다.\n\n"
                "**2. 자발적 후원 및 비영리 무료 원칙**\n"
                "• 모든 시뮬레이터·미니게임은 100% 무료 활동 포인트로만 운영되며 유료 재화 판매·과금 상품이 없습니다.\n"
                "• 자발적 후원(`/후원`, GitHub Sponsors)은 서버 유지비 보전 목적이며, 순수 장식 칭호·배지 외 재화·확률 우대 등 대가성 특혜는 일절 제공되지 않습니다.\n\n"
                "**3. 음악 스트리밍 · 어종/기상 데이터 · 오픈소스 고지**\n"
                "• 음악·라디오 기능은 공식 스트리밍 플랫폼 외부 링크 연결 및 공개 라디오 중계이며 음원 파일을 복제·저장하지 않습니다.\n"
                "• 낚시 어종 DB 및 실시간 기상 데이터는 오락·편의용 참고 정보이므로 실제 항해·어업 안전이나 수산물 식용·독성 판별 근거로 사용하지 마세요. (소스 코드 라이선스: GNU AGPL-3.0)"
            )
            color = 0xF59E0B
        elif self.tab == "fair":
            title = "🛡️ 건전 게임 운영 정책 (사행성 · 현금거래 RMT 금지)"
            desc = (
                "**1. 사행성·도박 제로(Zero) 원칙 및 배너 투명성**\n"
                "• `norosi`는 관련 법령 및 Discord Developer Policy를 준수하여 **판돈을 걸고 우연에 의해 재화를 잃거나 따는 도박·베팅 기능을 운영하지 않습니다.**\n"
                "• 주사위 대결, 1:1 낚시 대결, 러시안룰렛은 판돈 없는 100% 무료 친선 모드이며, 주간 행운 추첨도 재화 차감 없는 무료 출석 이벤트입니다.\n"
                "• 3대 가챠 픽업 및 낚시 글로벌 출조 배너 역시 전 서버 무료 콘텐츠 균형·순환 이벤트로 운영됩니다.\n\n"
                "**2. 환금성 및 현금 거래(RMT) 엄격 금지**\n"
                "• 봇 내 포인트(크리스탈, 골드)와 카드·물고기 등 모든 수집품은 현실 금전 가치가 없으며 현금·기프티콘 환전이 불가합니다.\n"
                "• 크리스탈 송금, 카드 교환, 물고기 선물 등을 현금 또는 외부 대가와 결부해 거래(RMT)하는 행위는 금지되며 적발 시 데이터 영구 초기화 및 차단됩니다."
            )
            color = 0xEF4444
        else:
            title = "📜 norosi (봉화) 서비스 이용약관 (2026-12-10 개정)"
            desc = (
                "**제1조 (목적 및 적용 범위)**\n"
                "본 약관은 Team. 봉화(소유주: 아시)가 제공하는 디스코드 멀티 유틸리티 봇 `norosi`의 이용 조건, 권한 체계, 이용자·서버 관리자의 권리·의무를 규정합니다.\n\n"
                "**제2조 (제공 서비스 및 권한 구분)**\n"
                "• **주요 기능:** 출석·일정·통계(공개 채널 기준), 서버 관리·자동화(기본 OFF 6종 옵트인 및 기능별 ON/OFF 제어), 음악·라디오, 5대 무료 시뮬레이션(프로세카·원신·스타레일·통합 낚시 글로벌 배너·타인의 삶·농장/펫)\n"
                "• **권한 경계:** 서버 관리 기능은 서버 관리자에게, 3대 가챠·낚시 글로벌 배너·백업·터미널·블랙리스트는 **봇 주인 전용**으로 분리됩니다.\n\n"
                "**제3조 (금지 행위 및 이용 제한)**\n"
                "• Discord ToS 및 커뮤니티 가이드라인 위반, 매크로·자동화 스팸, 레이트 리밋 유발, 버그·권한 우회 악용, 현금거래(RMT), 비방·허위 건의 시 계정 또는 서버 단위 이용이 제한될 수 있습니다.\n\n"
                "**제4조 (서비스 변경·무보증 면책)**\n"
                "• 본 서비스는 무료 오픈소스(GNU AGPL-3.0) 기반 현 상태 그대로(AS-IS) 제공되며, 외부 API 장애·점검 또는 운영상 필요에 따라 기능이 변경·중단될 수 있습니다.\n"
                "• 전문 및 상세 방침은 아래 **`[🔒 개인정보]`** · **`[⚖️ 저작권]`** · **`[🛡️ 건전운영]`** 버튼과 노션 전문 링크에서 확인하세요."
            )
            color = 0x38BDF8

        embed = discord.Embed(
            title=title,
            description=desc,
            color=color,
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.set_footer(text="norosi Legal & Privacy Center (개정: 2026-12-10) • /데이터삭제 · /서버데이터삭제")
        return embed

    @discord.ui.button(label="📜 이용약관", style=discord.ButtonStyle.primary, row=0)
    async def btn_tos(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.tab = "tos"
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🔒 개인정보", style=discord.ButtonStyle.secondary, row=0)
    async def btn_privacy(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.tab = "privacy"
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="⚖️ 저작권", style=discord.ButtonStyle.secondary, row=0)
    async def btn_ip(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.tab = "ip"
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🛡️ 건전운영", style=discord.ButtonStyle.secondary, row=0)
    async def btn_fair(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        self.tab = "fair"
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


class UserDataDeleteView(core.SafeView):
    """/데이터삭제 2단계 본인 데이터 영구 파기 확인 뷰"""
    _v2_hero_cta = ("btn_confirm_delete",)

    def __init__(self, user: Optional[discord.abc.User] = None):
        super().__init__(timeout=120)
        self.user = user

    def build_embed(self) -> discord.Embed:
        u_disp = getattr(self.user, "display_name", "이용자") if self.user else "이용자"
        u_id = getattr(self.user, "id", "-") if self.user else "-"
        return discord.Embed(
            title="⚠️ 내 모든 개인 데이터 영구 파기 확인",
            description=(
                f"**{u_disp}** (`{u_id}`)님, 아래 **`[⚠️ 내 데이터 영구 삭제]`** 버튼을 누르시면 다음 데이터가 즉시 영구 파기되며 **복구할 수 없습니다.**\n\n"
                "• 통합 프로필 · 출석 기록 · 크리스탈(CR) 및 골드(G)\n"
                "• 프로세카 · 원신 · 스타레일 보관함 및 덱 데이터\n"
                "• 낚시 가방 · 수족관 · 어류 도감 · 농장 · 동반 펫 · 타인의 삶 엔딩\n"
                "• 생일 등록 정보 · 파트너 연결 · 개인 알림 예약"
            ),
            color=discord.Color.red(),
            timestamp=datetime.datetime.now(core.KST),
        )

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인만 자신의 데이터를 삭제할 수 있습니다.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="⚠️ 내 데이터 영구 삭제", style=discord.ButtonStyle.danger, row=0)
    async def btn_confirm_delete(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        stats_cog = interaction.client.get_cog("StatsCog") if getattr(interaction, "client", None) else None
        if stats_cog and hasattr(stats_cog, "purge_user_buffers"):
            await stats_cog.purge_user_buffers(interaction.user.id)
        res = await asyncio.to_thread(core.delete_all_user_data, interaction.user.id)
        for child in self.children:
            if hasattr(child, "disabled"):
                child.disabled = True
        removed_txt = ", ".join(f"`{s}`" for s in res["removed_sections"]) if res["removed_sections"] else "`저장된 개인 데이터 없음`"
        embed = discord.Embed(
            title="🗑️ 개인 데이터 영구 파기 완료",
            description=(
                f"**{interaction.user.display_name}** (`{interaction.user.id}`)님의 모든 개인 데이터가 데이터베이스에서 즉시 영구 삭제되었습니다.\n\n"
                f"• **삭제된 항목:** {removed_txt}\n"
                f"• **처리 시각:** `{res['deleted_at']} KST`\n\n"
                "향후 봇의 명령어를 다시 사용하시면 초기화된 새 프로필로 다시 시작하실 수 있습니다."
            ),
            color=discord.Color.green(),
            timestamp=datetime.datetime.now(core.KST),
        )
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="취소", style=discord.ButtonStyle.secondary, row=0)
    async def btn_cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        for child in self.children:
            if hasattr(child, "disabled"):
                child.disabled = True
        embed = discord.Embed(
            title="✅ 데이터 삭제가 취소되었습니다",
            description="회원님의 프로필과 수집 데이터가 안전하게 유지됩니다.",
            color=discord.Color.blue(),
        )
        await core.safe_edit_response(interaction, embed=embed, view=self)


class GuildDataDeleteView(core.SafeView):
    """/서버데이터삭제 서버 관리자 전용 서버 데이터 영구 파기 확인 뷰"""
    _v2_hero_cta = ("btn_confirm_guild_delete",)

    def __init__(self, user: Optional[discord.abc.User] = None, guild_id: int = 0, guild_name: str = "서버"):
        super().__init__(timeout=120)
        self.user = user
        self.guild_id = int(guild_id or 0)
        self.guild_name = guild_name

    def build_embed(self) -> discord.Embed:
        return discord.Embed(
            title=f"⚠️ [{self.guild_name}] 서버 데이터 영구 파기 확인",
            description=(
                "아래 **`[⚠️ 서버 데이터 영구 삭제]`** 버튼을 누르시면 현재 서버의 모든 설정 데이터가 즉시 파기되며 **복구할 수 없습니다.**\n\n"
                "• 감사 로그 설정 · 서버 채팅/음성 통계 · 서버 출석부\n"
                "• 자동 고정 메시지 · 환영/작별 배너 · 1:1 문의 티켓 · 역할 지급 패널\n"
                "• 서버 공동 농장 · 임시 음성방 · 예약 이벤트 · 카운트다운 · 기능 ON/OFF 설정"
            ),
            color=discord.Color.red(),
            timestamp=datetime.datetime.now(core.KST),
        )

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not interaction.guild or not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.administrator:
            await core.safe_send_response(interaction, "❌ 서버 데이터 파기는 **서버 관리자(Administrator)** 만 실행할 수 있습니다.", ephemeral=True)
            return False
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 명령어를 실행한 관리자 본인만 승인할 수 있습니다.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="⚠️ 서버 데이터 영구 삭제", style=discord.ButtonStyle.danger, row=0)
    async def btn_confirm_guild_delete(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        gid = self.guild_id or (interaction.guild.id if interaction.guild else 0)
        stats_cog = interaction.client.get_cog("StatsCog") if getattr(interaction, "client", None) else None
        if stats_cog and hasattr(stats_cog, "purge_guild_buffers"):
            await stats_cog.purge_guild_buffers(gid)
        res = await asyncio.to_thread(core.delete_all_guild_data, gid)
        for child in self.children:
            if hasattr(child, "disabled"):
                child.disabled = True
        removed_txt = ", ".join(f"`{s}`" for s in res["removed_sections"]) if res["removed_sections"] else "`저장된 서버 설정 데이터 없음`"
        embed = discord.Embed(
            title="🗑️ 서버 설정·로그·통계 데이터 영구 파기 완료",
            description=(
                f"**{self.guild_name}** (`{gid}`) 서버의 모든 설정 및 통계 데이터가 즉시 영구 삭제되었습니다.\n\n"
                f"• **삭제된 항목:** {removed_txt}\n"
                f"• **처리 시각:** `{res['deleted_at']} KST`"
            ),
            color=discord.Color.green(),
            timestamp=datetime.datetime.now(core.KST),
        )
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="취소", style=discord.ButtonStyle.secondary, row=0)
    async def btn_cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        for child in self.children:
            if hasattr(child, "disabled"):
                child.disabled = True
        embed = discord.Embed(
            title="✅ 서버 데이터 삭제가 취소되었습니다",
            description="서버의 설정 및 통계 데이터가 그대로 유지됩니다.",
            color=discord.Color.blue(),
        )
        await core.safe_edit_response(interaction, embed=embed, view=self)


class BotStatusRefreshView(core.SafeView):
    _v2_overflow_menus = (
        {
            'row': 0,
            'groups': (
                ('🛠️ 시스템 점검', ('btn_gc_collect', 'btn_check_version')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'btn_gc_collect': '메모리 가비지 컬렉션을 즉시 수행합니다.',
        'btn_check_version': '원격 저장소와 봇 버전을 비교합니다.',
    }
    _v2_collapsible_mode = "accordion"
    """봇 주인 전용 /봇상태 실시간 새로고침 · 상세/요약 전환 · 메모리 정리 뷰"""
    _v2_hero_cta = ("btn_refresh",)

    def __init__(self, stats_cog: "StatsCog | None" = None, owner_id: int = 0, mode: str = "detailed"):
        super().__init__(timeout=300)
        self.stats_cog = stats_cog
        self.owner_id = owner_id
        self.mode = "summary" if mode == "summary" else "detailed"
        self._sync_mode_buttons()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        if not msg:
            return
        embeds = getattr(msg, "embeds", None) or []
        if embeds and "요약" in str(getattr(embeds[0], "title", "") or ""):
            self.mode = "summary"
        else:
            for row_comp in (getattr(msg, "components", None) or []):
                for child in (getattr(row_comp, "children", None) or []):
                    if "요약" in str(getattr(child, "label", "") or "") and getattr(child, "disabled", False):
                        self.mode = "summary"
                        break
        self._sync_mode_buttons()

    def _sync_mode_buttons(self) -> None:
        is_summary = self.mode == "summary"
        self.btn_mode_detailed.style = discord.ButtonStyle.secondary if is_summary else discord.ButtonStyle.success
        self.btn_mode_detailed.disabled = not is_summary
        self.btn_mode_summary.style = discord.ButtonStyle.success if is_summary else discord.ButtonStyle.secondary
        self.btn_mode_summary.disabled = is_summary

    def _resolve_cog(self, interaction: discord.Interaction) -> "StatsCog | None":
        if self.stats_cog is not None:
            return self.stats_cog
        bot_ref = interaction.client
        if bot_ref and hasattr(bot_ref, "get_cog"):
            cog = bot_ref.get_cog("StatsCog")
            if isinstance(cog, StatsCog):
                self.stats_cog = cog
                return cog
        return None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        bot_ref = (self.stats_cog.bot if self.stats_cog else None) or interaction.client
        is_owner = False
        if bot_ref and hasattr(bot_ref, "is_bot_owner_user"):
            try:
                is_owner = await bot_ref.is_bot_owner_user(interaction.user)
            except Exception:
                is_owner = False
        if not is_owner or (self.owner_id and interaction.user.id != self.owner_id):
            await core.safe_send_response(
                interaction,
                "🚨 **권한 부족:** 봇 상태 진단은 **👑 봇 주인(소유자)** 만 조작할 수 있습니다.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="📋 상세", style=discord.ButtonStyle.success, row=0)
    async def btn_mode_detailed(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        cog = self._resolve_cog(interaction)
        if not cog:
            await interaction.followup.send("❌ 상태 진단 모듈을 찾을 수 없습니다.", ephemeral=True)
            return
        self.mode = "detailed"
        self._sync_mode_buttons()
        embed = await cog._build_bot_status_embed(interaction.user.display_name, mode=self.mode)
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="⚡ 요약", style=discord.ButtonStyle.secondary, row=0)
    async def btn_mode_summary(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        cog = self._resolve_cog(interaction)
        if not cog:
            await interaction.followup.send("❌ 상태 진단 모듈을 찾을 수 없습니다.", ephemeral=True)
            return
        self.mode = "summary"
        self._sync_mode_buttons()
        embed = await cog._build_bot_status_embed(interaction.user.display_name, mode=self.mode)
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.primary, row=0)
    async def btn_refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        cog = self._resolve_cog(interaction)
        if not cog:
            await interaction.followup.send("❌ 상태 진단 모듈을 찾을 수 없습니다.", ephemeral=True)
            return
        self._sync_mode_buttons()
        embed = await cog._build_bot_status_embed(interaction.user.display_name, mode=self.mode)
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="🧹 GC 정리", style=discord.ButtonStyle.secondary, row=0)
    async def btn_gc_collect(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        collected = await asyncio.to_thread(gc.collect)
        cog = self._resolve_cog(interaction)
        if not cog:
            await interaction.followup.send("❌ 상태 진단 모듈을 찾을 수 없습니다.", ephemeral=True)
            return
        self._sync_mode_buttons()
        embed = await cog._build_bot_status_embed(interaction.user.display_name, mode=self.mode)
        embed.set_footer(text=f"🧹 GC 정리 완료 ({collected:,}개 객체 회수) • 요청자: {interaction.user.display_name}")
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="🔖 버전비교", style=discord.ButtonStyle.secondary, row=0)
    async def btn_check_version(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        import bot as _bot_mod
        v_embed, v_info = await _bot_mod.build_git_version_embed_and_info()
        v_view = _bot_mod.OwnerVersionUpdateView(has_pending=(v_info.get("behind_cnt", 0) > 0))
        await core.send_v2(interaction.followup, embed=v_embed, view=v_view, ephemeral=True)


class StatsCog(commands.Cog):
    """서버 활성도 및 채널/음성/출석 통계 요약 및 상세 대시보드 Cog"""

    def __init__(self, bot):
        self.bot = bot
        self._msg_buffer: dict[tuple[str, str], dict] = {}
        self._msg_save_counter = 0
        self._stats_flush_lock = asyncio.Lock()
        self._rank_spam_tracker = rank_core.ChatAntiSpamTracker()
        self._rank_voice_tracker = rank_core.VoiceSessionTracker()
        self._rank_buffer: dict[str, dict[str, dict]] = {}
        self._rank_save_counter = 0
        self._rank_flush_lock = asyncio.Lock()
        self._voice_seeded_guilds: set[str] = set()

    async def cog_load(self):
        if not self._periodic_rank_flush.is_running():
            self._periodic_rank_flush.start()

    async def cog_unload(self):
        if self._periodic_rank_flush.is_running():
            self._periodic_rank_flush.cancel()
        try:
            await self._flush_msg_stats()
        except Exception:
            pass
        try:
            await self._flush_rank_stats(settle_live=True, keep_active=False)
        except Exception:
            pass

    @tasks.loop(minutes=5)
    async def _periodic_rank_flush(self):
        try:
            await self._flush_rank_stats(settle_live=True, keep_active=True)
        except Exception as e:
            print(f"⚠️ [주기적 랭크 플러시 실패] {e}", flush=True)

    @_periodic_rank_flush.before_loop
    async def _before_periodic_rank_flush(self):
        if hasattr(self.bot, "wait_until_ready"):
            await self.bot.wait_until_ready()

    def _ensure_guild_voice_seeded(self, guild: Optional[discord.Guild], data: Optional[dict] = None) -> None:
        if guild is None:
            return
        g_key = str(getattr(guild, "id", ""))
        if not g_key or g_key in self._voice_seeded_guilds:
            return
        self._voice_seeded_guilds.add(g_key)
        d = data if isinstance(data, dict) else core.get_cached_data_ro()
        self._rank_voice_tracker.seed_guild_voice_members(guild, data=d)

    def _queue_rank_delta(
        self,
        guild_id: int | str,
        user_id: int | str,
        *,
        name: str = "",
        chat_count: int = 0,
        chat_xp: int = 0,
        voice_seconds: int = 0,
        now_str: str = "",
    ) -> None:
        g_key = str(guild_id)
        u_key = str(user_id)
        g_buf = self._rank_buffer.setdefault(g_key, {})
        row = g_buf.get(u_key)
        if row is None:
            row = {
                "name": name or f"User-{u_key}",
                "chat_count": 0,
                "chat_xp": 0,
                "voice_seconds": 0,
                "last_chat_at": "",
                "last_voice_at": "",
            }
            g_buf[u_key] = row
        if name:
            row["name"] = name
        if chat_count > 0 or chat_xp > 0:
            row["chat_count"] += max(0, int(chat_count))
            row["chat_xp"] += max(0, int(chat_xp))
            if now_str:
                row["last_chat_at"] = now_str
        if voice_seconds > 0:
            row["voice_seconds"] += max(0, int(voice_seconds))
            if now_str:
                row["last_voice_at"] = now_str

    def _get_live_rank_maps(self, guild_id: int | str) -> tuple[dict, dict]:
        g_key = str(guild_id)
        live_chat: dict[str, tuple[str, int, int]] = {}
        for u_key, row in (self._rank_buffer.get(g_key) or {}).items():
            c_cnt = int(row.get("chat_count", 0) or 0)
            c_xp = int(row.get("chat_xp", 0) or 0)
            if c_cnt > 0 or c_xp > 0:
                live_chat[u_key] = (str(row.get("name") or f"User-{u_key}"), c_cnt, c_xp)

        live_voice = self._rank_voice_tracker.get_guild_live_voice_map(g_key)
        for u_key, row in (self._rank_buffer.get(g_key) or {}).items():
            v_sec = int(row.get("voice_seconds", 0) or 0)
            if v_sec > 0:
                prev_name, prev_sec = live_voice.get(u_key, (str(row.get("name") or f"User-{u_key}"), 0))
                live_voice[u_key] = (str(row.get("name") or prev_name), prev_sec + v_sec)
        return live_chat, live_voice

    async def _reconcile_guild_voice_exclusions(self, guild: discord.Guild, data: dict) -> None:
        settled = self._rank_voice_tracker.prune_excluded_sessions(guild, data=data)
        self._rank_voice_tracker.seed_guild_voice_members(guild, data=data)
        if settled:
            now_str = datetime.datetime.now(core.KST).strftime("%Y-%m-%d %H:%M:%S")
            for u_key, (u_name, sec) in settled.items():
                self._queue_rank_delta(guild.id, u_key, name=u_name, voice_seconds=sec, now_str=now_str)
            await self._flush_rank_stats(settle_live=False)

    async def purge_user_buffers(self, user_id: int | str) -> None:
        u_key = str(user_id)
        async with self._stats_flush_lock:
            for bucket in self._msg_buffer.values():
                users_map = bucket.get("users")
                if isinstance(users_map, dict):
                    users_map.pop(u_key, None)
        async with self._rank_flush_lock:
            for g_buf in self._rank_buffer.values():
                if isinstance(g_buf, dict):
                    g_buf.pop(u_key, None)
            self._rank_spam_tracker.clear_user(u_key)
            self._rank_voice_tracker.clear_user(u_key)

    async def purge_guild_buffers(self, guild_id: int | str) -> None:
        g_key = str(guild_id)
        async with self._stats_flush_lock:
            for k in [k for k in self._msg_buffer if str(k[0]) == g_key]:
                self._msg_buffer.pop(k, None)
        async with self._rank_flush_lock:
            self._rank_buffer.pop(g_key, None)
            self._rank_spam_tracker.clear_guild(g_key)
            self._rank_voice_tracker.clear_guild(g_key)

    async def _flush_rank_stats(
        self,
        *,
        settle_live: bool = False,
        guild_id: Optional[int | str] = None,
        keep_active: bool = True,
    ) -> None:
        async with self._rank_flush_lock:
            now_str = datetime.datetime.now(core.KST).strftime("%Y-%m-%d %H:%M:%S")
            if settle_live:
                settled_all = self._rank_voice_tracker.settle_all_active(
                    guild_id=guild_id,
                    keep_active=keep_active,
                )
                for g_k, u_map in settled_all.items():
                    for u_k, (u_name, sec) in u_map.items():
                        self._queue_rank_delta(g_k, u_k, name=u_name, voice_seconds=sec, now_str=now_str)

            if not self._rank_buffer:
                return
            pending = self._rank_buffer
            self._rank_buffer = {}
            self._rank_save_counter = 0

            def _apply_ranks() -> None:
                with core._DATA_LOCK:
                    data = core.load_data()
                    all_ranks = core.ensure_dict_path(data, "activity_ranks")
                    for g_key, u_deltas in pending.items():
                        g_cfg = all_ranks.get(g_key)
                        if not isinstance(g_cfg, dict):
                            g_cfg = {"excluded_channels": [], "users": {}}
                            all_ranks[g_key] = g_cfg
                        users_map = core.ensure_dict_path(g_cfg, "users")
                        for u_key, d_row in u_deltas.items():
                            cur = users_map.get(u_key)
                            if not isinstance(cur, dict):
                                cur = {
                                    "name": d_row.get("name") or f"User-{u_key}",
                                    "chat_count": 0,
                                    "chat_xp": 0,
                                    "voice_seconds": 0,
                                    "voice_xp": 0,
                                    "last_chat_at": "",
                                    "last_voice_at": "",
                                }
                                users_map[u_key] = cur
                            if d_row.get("name"):
                                cur["name"] = str(d_row["name"])
                            if d_row.get("chat_count", 0):
                                cur["chat_count"] = max(0, int(cur.get("chat_count", 0) or 0)) + int(d_row["chat_count"])
                            if d_row.get("chat_xp", 0):
                                cur["chat_xp"] = max(0, int(cur.get("chat_xp", 0) or 0)) + int(d_row["chat_xp"])
                            if d_row.get("voice_seconds", 0):
                                cur["voice_seconds"] = max(0, int(cur.get("voice_seconds", 0) or 0)) + int(d_row["voice_seconds"])
                            cur["voice_xp"] = rank_core.voice_xp_from_seconds(int(cur.get("voice_seconds", 0) or 0))
                            if d_row.get("last_chat_at"):
                                cur["last_chat_at"] = str(d_row["last_chat_at"])
                            if d_row.get("last_voice_at"):
                                cur["last_voice_at"] = str(d_row["last_voice_at"])
                    core.save_data(data)

            try:
                await asyncio.to_thread(_apply_ranks)
            except Exception:
                # I/O 실패 시 유실 방지를 위해 pending 델타를 버퍼에 복원
                for g_key, u_deltas in pending.items():
                    for u_key, d_row in u_deltas.items():
                        self._queue_rank_delta(
                            g_key,
                            u_key,
                            name=str(d_row.get("name") or ""),
                            chat_count=int(d_row.get("chat_count", 0) or 0),
                            chat_xp=int(d_row.get("chat_xp", 0) or 0),
                            voice_seconds=int(d_row.get("voice_seconds", 0) or 0),
                            now_str=str(d_row.get("last_voice_at") or d_row.get("last_chat_at") or ""),
                        )
                raise

    async def _flush_msg_stats(self):
        if not self._msg_buffer:
            return
        async with self._stats_flush_lock:
            if not self._msg_buffer:
                return
            pending = self._msg_buffer
            self._msg_buffer = {}
            self._msg_save_counter = 0

            def _apply_stats() -> None:
                week_key = datetime.datetime.now(core.KST).strftime("%Y-W%W")
                with core._DATA_LOCK:
                    data = core.load_data()
                    s_stats = core.ensure_dict_path(data, "server_stats")
                    for (g_key, today_str), bucket in pending.items():
                        if not isinstance(s_stats.get(g_key), dict):
                            s_stats[g_key] = {
                                "today_date": today_str,
                                "today_msgs": 0,
                                "weekly_msgs": 0,
                                "total_msgs": 0,
                                "today_bot_msgs": 0,
                                "weekly_bot_msgs": 0,
                                "total_bot_msgs": 0,
                                "channel_msgs": {},
                                "hourly_msgs": {},
                                "active_users": {}
                            }
                        g_stat = s_stats[g_key]

                        # 자정이 지난 경우 오늘 일간 카운트 갱신 (일간 채널 점유율 100% 초과 방지)
                        if g_stat.get("today_date") != today_str:
                            g_stat["today_date"] = today_str
                            g_stat["today_msgs"] = 0
                            g_stat["today_bot_msgs"] = 0
                            g_stat["channel_msgs"] = {}
                            g_stat["hourly_msgs"] = {}

                        if g_stat.get("week_key") != week_key:
                            g_stat["week_key"] = week_key
                            g_stat["weekly_msgs"] = 0
                            g_stat["weekly_bot_msgs"] = 0

                        cnt = bucket.get("count", 0)
                        if cnt:
                            g_stat["today_msgs"] = g_stat.get("today_msgs", 0) + cnt
                            g_stat["weekly_msgs"] = g_stat.get("weekly_msgs", 0) + cnt
                            g_stat["total_msgs"] = g_stat.get("total_msgs", 0) + cnt

                        bot_cnt = bucket.get("bot_count", 0)
                        if bot_cnt:
                            g_stat["today_bot_msgs"] = g_stat.get("today_bot_msgs", 0) + bot_cnt
                            g_stat["weekly_bot_msgs"] = g_stat.get("weekly_bot_msgs", 0) + bot_cnt
                            g_stat["total_bot_msgs"] = g_stat.get("total_bot_msgs", 0) + bot_cnt

                        ch_map = core.ensure_dict_path(g_stat, "channel_msgs")
                        for ch_id, ch_info in bucket["channels"].items():
                            if not isinstance(ch_map.get(ch_id), dict):
                                ch_map[ch_id] = {"name": ch_info[0], "count": 0}
                            ch_entry = ch_map[ch_id]
                            ch_entry["name"] = ch_info[0]
                            ch_entry["count"] = ch_entry.get("count", 0) + ch_info[1]

                        h_map = core.ensure_dict_path(g_stat, "hourly_msgs")
                        for h_str, h_cnt in bucket["hours"].items():
                            h_map[h_str] = h_map.get(h_str, 0) + h_cnt

                        u_map = core.ensure_dict_path(g_stat, "active_users")
                        lcd_map = core.ensure_dict_path(g_stat, "last_chat_dates")
                        for u_id, u_cnt in bucket["users"].items():
                            u_map[u_id] = u_map.get(u_id, 0) + u_cnt
                            lcd_map[u_id] = today_str
                    core.save_data(data)

            try:
                await asyncio.to_thread(_apply_stats)
            except Exception:
                # I/O 실패 시 유실 방지를 위해 pending 버퍼를 복원
                for buf_key, bucket in pending.items():
                    cur_b = self._msg_buffer.get(buf_key)
                    if cur_b is None:
                        self._msg_buffer[buf_key] = bucket
                    else:
                        cur_b["count"] = int(cur_b.get("count", 0) or 0) + int(bucket.get("count", 0) or 0)
                        cur_b["bot_count"] = int(cur_b.get("bot_count", 0) or 0) + int(bucket.get("bot_count", 0) or 0)
                        for cid, (cname, ccnt) in (bucket.get("channels") or {}).items():
                            prev_ch = cur_b.setdefault("channels", {}).get(cid)
                            if prev_ch is None:
                                cur_b["channels"][cid] = [cname, ccnt]
                            else:
                                cur_b["channels"][cid] = [cname, int(prev_ch[1]) + int(ccnt)]
                        for hk, hcnt in (bucket.get("hours") or {}).items():
                            cur_b.setdefault("hours", {})[hk] = int(cur_b["hours"].get(hk, 0) or 0) + int(hcnt)
                        for uk, ucnt in (bucket.get("users") or {}).items():
                            cur_b.setdefault("users", {})[uk] = int(cur_b["users"].get(uk, 0) or 0) + int(ucnt)
                raise

    @commands.Cog.listener()
    async def on_ready(self):
        """봇 기동 시 이미 음성 채널에 참여 중인 멤버를 랭크 추적에 자동 등록합니다."""
        cached_data = core.get_cached_data_ro()
        for g in list(getattr(self.bot, "guilds", None) or []):
            self._ensure_guild_voice_seeded(g, cached_data)

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ):
        """서버 내 음성·스테이지 채널 참여 시간을 실시간 추적·정산합니다 (봇·AFK·음소거·솔로·제외 채널/카테고리 자동 제외)."""
        guild = getattr(member, "guild", None)
        if not guild or getattr(member, "bot", False):
            return
        before_ch = getattr(before, "channel", None)
        after_ch = getattr(after, "channel", None)
        same_ch = (getattr(before_ch, "id", None) == getattr(after_ch, "id", None))
        if same_ch:
            deaf_changed = (
                bool(getattr(before, "self_deaf", False)) != bool(getattr(after, "self_deaf", False))
                or bool(getattr(before, "deaf", False)) != bool(getattr(after, "deaf", False))
            )
            if not deaf_changed:
                return
        cached_data = core.get_cached_data_ro()
        self._ensure_guild_voice_seeded(guild, cached_data)
        now_str = datetime.datetime.now(core.KST).strftime("%Y-%m-%d %H:%M:%S")
        any_settled = False

        settled = self._rank_voice_tracker.handle_voice_state_update(
            guild,
            member,
            before_ch,
            after_ch,
            data=cached_data,
            after_state=after,
        )
        if settled > 0:
            self._queue_rank_delta(
                guild.id,
                member.id,
                name=getattr(member, "display_name", None) or getattr(member, "name", ""),
                voice_seconds=settled,
                now_str=now_str,
            )
            any_settled = True

        # 채널 이동/입퇴장 시 남아있거나 함께 있는 멤버들의 solo 상태 변화도 즉시 정산/재개
        reconcile_channels = []
        if before_ch is not None:
            reconcile_channels.append(before_ch)
        if after_ch is not None and getattr(after_ch, "id", None) != getattr(before_ch, "id", None):
            reconcile_channels.append(after_ch)
        for ch_obj in reconcile_channels:
            rec_map = self._rank_voice_tracker.reconcile_channel_members(guild, ch_obj, data=cached_data)
            for u_k, (u_nm, sec) in rec_map.items():
                self._queue_rank_delta(guild.id, u_k, name=u_nm, voice_seconds=sec, now_str=now_str)
                any_settled = True

        if any_settled:
            await self._flush_rank_stats(settle_live=False)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        """서버의 실제 채팅 활동량(서버 통계)과 도배 방지 기반 채팅 랭크를 각각 독립된 제외 설정으로 실시간 집계합니다."""
        if not message.guild:
            return
        cached_data = core.get_cached_data_ro()
        g_key = str(message.guild.id)
        now_kst = datetime.datetime.now(core.KST)
        today_str = now_kst.strftime("%Y-%m-%d")

        # 1) 채팅 랭크 집계 (봇/웹훅 제외 · 랭크 전용 제외 채널/카테고리 체크 · 도배 방지 적용)
        if not (message.author.bot or message.webhook_id is not None):
            if not rank_core.is_channel_excluded_for_rank(message.channel, data=cached_data, guild=message.guild):
                has_media = bool(getattr(message, "attachments", None) or getattr(message, "stickers", None))
                ok, _reason, gained_xp = self._rank_spam_tracker.check_and_record(
                    g_key,
                    message.author.id,
                    getattr(message, "content", "") or "",
                    has_attachment=has_media,
                )
                if ok and gained_xp > 0:
                    self._queue_rank_delta(
                        g_key,
                        message.author.id,
                        name=getattr(message.author, "display_name", None) or getattr(message.author, "name", ""),
                        chat_count=1,
                        chat_xp=gained_xp,
                        now_str=now_kst.strftime("%Y-%m-%d %H:%M:%S"),
                    )
                    self._rank_save_counter += 1
                    if self._rank_save_counter >= 10:
                        await self._flush_rank_stats(settle_live=False)

        # 2) 서버 통계 집계 (서버 통계 전용 비공개 채널 제외 설정 적용)
        if is_channel_excluded_for_stats(message.channel, data=cached_data, guild=message.guild):
            return

        key = (g_key, today_str)
        bucket = self._msg_buffer.get(key)
        if bucket is None:
            bucket = {"count": 0, "bot_count": 0, "channels": {}, "hours": {}, "users": {}}
            self._msg_buffer[key] = bucket

        if message.author.bot or message.webhook_id is not None:
            bucket["bot_count"] += 1
        else:
            ch_id = str(message.channel.id)
            ch_name = f"#{core.format_channel_display_name(message.channel)}" if hasattr(message.channel, "name") else "#채널"
            hour_str = str(now_kst.hour)
            bucket["count"] += 1
            ch_entry = bucket["channels"].get(ch_id)
            if ch_entry is None:
                bucket["channels"][ch_id] = [ch_name, 1]
            else:
                ch_entry[0] = ch_name
                ch_entry[1] += 1
            bucket["hours"][hour_str] = bucket["hours"].get(hour_str, 0) + 1
            u_id = str(message.author.id)
            bucket["users"][u_id] = bucket["users"].get(u_id, 0) + 1

        # 채팅마다 동기식 I/O를 배제하고 25메시지마다 원자적 배치 저장하여 병목 및 덮어쓰기 방지
        self._msg_save_counter += 1
        if self._msg_save_counter >= 25:
            await self._flush_msg_stats()

    @app_commands.command(
        name="랭크",
        description="내 채팅 횟수·음성 시간·종합/채팅/음성 랭크 순위를 확인하고, 관리자는 집계 제외 채널/카테고리를 설정합니다.",
    )
    @app_commands.describe(
        멤버="(선택) 랭크를 조회할 서버 멤버 (미입력 시 본인 조회)",
        보기="(선택) 바로 열 화면 (내 랭크 / 종합·채팅·음성 순위 / 제외 채널 설정)",
    )
    @app_commands.choices(
        보기=[
            app_commands.Choice(name="🪪 내 랭크 카드", value="profile"),
            app_commands.Choice(name="🏆 종합 순위표", value="total"),
            app_commands.Choice(name="💬 채팅 순위표", value="chat"),
            app_commands.Choice(name="🔊 음성 순위표", value="voice"),
            app_commands.Choice(name="⚙️ 제외 채널·카테고리 설정 (관리자)", value="settings"),
        ]
    )
    async def activity_rank_cmd(
        self,
        interaction: discord.Interaction,
        멤버: Optional[discord.Member] = None,
        보기: Optional[app_commands.Choice[str]] = None,
    ):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ `/랭크`는 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return

        mode = 보기.value if 보기 else "profile"
        if mode == "settings" and not _is_stats_admin(getattr(interaction, "user", None)):
            await core.safe_send_response(
                interaction,
                "❌ 랭크 집계 제외 채널·카테고리 설정은 **서버 관리자** (`서버 관리` 권한)만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return

        await core.safe_defer(interaction, ephemeral=(mode == "settings"))
        self._ensure_guild_voice_seeded(interaction.guild)
        await self._flush_rank_stats(settle_live=True, guild_id=interaction.guild.id)
        data = await asyncio.to_thread(core.load_data)

        target = 멤버 or interaction.user
        live_chat, live_voice = self._get_live_rank_maps(interaction.guild.id)
        view = ActivityRankView(
            guild=interaction.guild,
            data=data,
            target_user=target,
            mode=mode,
            page=0,
            user=interaction.user,
            live_chat_map=live_chat,
            live_voice_map=live_voice,
        )
        embed, files = await view.build_embed_and_files()
        view._rebuild_items()
        sent_msg = None
        if files:
            try:
                sent_msg = await core.send_v2(interaction.followup, embed=embed, files=files, view=view, wait=True)
            except Exception as send_err:
                print(f"⚠️ [stats] 랭크 카드 첨부 전송 실패 (임베드 폴백): {send_err}", flush=True)
                fallback_embed = view.build_embed(has_card_image=False)
                sent_msg = await core.send_v2(interaction.followup, embed=fallback_embed, view=view, wait=True)
        else:
            sent_msg = await core.send_v2(interaction.followup, embed=embed, view=view, wait=True)
        if sent_msg is not None:
            view.message = sent_msg

    @app_commands.command(name="서버통계", description="서버의 일일/주간 채팅량, 채널별 점유율, 음성 실시간 현황, 출석률 대시보드를 출력하고 비공개(집계 제외) 채널을 설정합니다.")
    @app_commands.describe(
        기간="(선택) 분석할 기간 범위 (일간/주간)",
        상세보기="(선택) 리포트 출력 모드 (요약 보드/상세 리포트)"
    )
    @app_commands.choices(
        기간=[
            app_commands.Choice(name="📅 일간 (오늘 00:00~현재)", value="daily"),
            app_commands.Choice(name="📅 주간 (최근 7일 누적)", value="weekly")
        ],
        상세보기=[
            app_commands.Choice(name="📊 한눈에 보는 요약 보드", value="summary"),
            app_commands.Choice(name="📜 심층 분석 상세 리포트", value="detailed")
        ]
    )
    async def server_stats_cmd(
        self,
        interaction: discord.Interaction,
        기간: app_commands.Choice[str] = None,
        상세보기: app_commands.Choice[str] = None
    ):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 이 명령어는 디스코드 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=False)
        await self._flush_msg_stats()
        data = await asyncio.to_thread(core.load_data)

        tf = 기간.value if 기간 else "daily"
        mode = 상세보기.value if 상세보기 else "summary"

        view = ServerStatsDashboardView(interaction.guild, data, tf, mode, user=interaction.user)
        embed = view.build_embed()
        await core.send_v2(interaction.followup, embed=embed, view=view, wait=True)

    @staticmethod
    def _collect_host_metrics_sync() -> dict:
        """블로킹 파일/OS 지표 수집을 워커 스레드에서 안전하게 수행 (시크릿·민감정보 절대 미포함)."""
        t0 = time.perf_counter()
        data = core.load_data()
        data_io_ms = round((time.perf_counter() - t0) * 1000, 2)

        # 프로세스 실시간 RSS(VmRSS) 및 피크(VmHWM) — Linux /proc/self/status 우선
        rss_mb = 0.0
        hwm_mb = 0.0
        try:
            if os.path.exists("/proc/self/status"):
                with open("/proc/self/status", "r", encoding="utf-8", errors="ignore") as fp:
                    for ln in fp:
                        if ln.startswith("VmRSS:"):
                            rss_mb = round(int(ln.split()[1]) / 1024, 2)
                        elif ln.startswith("VmHWM:"):
                            hwm_mb = round(int(ln.split()[1]) / 1024, 2)
        except Exception:
            pass

        cpu_user_s = 0.0
        cpu_sys_s = 0.0
        try:
            if resource:
                ru = resource.getrusage(resource.RUSAGE_SELF)
                cpu_user_s = round(ru.ru_utime, 1)
                cpu_sys_s = round(ru.ru_stime, 1)
                if hwm_mb <= 0:
                    hwm_mb = round(ru.ru_maxrss / (1024 * 1024), 2) if sys.platform == "darwin" else round(ru.ru_maxrss / 1024, 2)
                if rss_mb <= 0:
                    rss_mb = hwm_mb
        except Exception:
            pass

        # 호스트 전체 메모리 (/proc/meminfo)
        host_mem_total_gb = host_mem_used_gb = host_mem_pct = 0.0
        try:
            if os.path.exists("/proc/meminfo"):
                meminfo = {}
                with open("/proc/meminfo", "r", encoding="utf-8", errors="ignore") as fp:
                    for ln in fp:
                        parts = ln.split()
                        if len(parts) >= 2:
                            meminfo[parts[0].rstrip(":")] = int(parts[1])
                total_kb = meminfo.get("MemTotal", 0)
                avail_kb = meminfo.get("MemAvailable", meminfo.get("MemFree", 0))
                if total_kb > 0:
                    used_kb = max(0, total_kb - avail_kb)
                    host_mem_total_gb = round(total_kb / (1024 * 1024), 2)
                    host_mem_used_gb = round(used_kb / (1024 * 1024), 2)
                    host_mem_pct = round((used_kb / total_kb) * 100, 1)
        except Exception:
            pass

        # 디스크 용량
        try:
            disk = shutil.disk_usage(".")
            disk_total_gb = round(disk.total / (1024 ** 3), 1)
            disk_used_gb = round(disk.used / (1024 ** 3), 2)
            disk_free_gb = round(disk.free / (1024 ** 3), 1)
            disk_pct = round((disk.used / disk.total) * 100, 1) if disk.total else 0.0
        except Exception:
            disk_total_gb = disk_used_gb = disk_free_gb = disk_pct = 0.0

        # CPU 로드 & 코어
        cpu_cores = os.cpu_count() or 1
        try:
            la = os.getloadavg()
            load_str = f"{la[0]:.2f} / {la[1]:.2f} / {la[2]:.2f}"
        except Exception:
            load_str = "지원 안 됨"

        # DB 파일 크기 & 권한(0600 보안 상태)
        db_size_kb = 0.0
        db_perm_str = "미생성"
        db_perm_ok = False
        try:
            st = os.stat(core.DATA_FILE)
            db_size_kb = round(st.st_size / 1024, 1)
            mode_oct = stat.S_IMODE(st.st_mode)
            db_perm_str = f"{mode_oct:04o}"
            db_perm_ok = (mode_oct & 0o077) == 0
        except Exception:
            pass

        # DB/캐시 카운트 요약
        profiles_cnt = len(core.as_dict(data.get("user_profiles")))
        ddays_cnt = len(core.as_dict(data.get("ddays")))
        reminders_cnt = len(data.get("reminders") or [])
        schedules_cnt = len(data.get("music_schedules") or [])
        proseka_cards_cnt = len(getattr(core, "PROSEKA_KR_CARDS", []) or [])
        proseka_costumes_cnt = len(getattr(core, "PROSEKA_KR_COSTUMES", {}) or {})

        emote_cache_cnt = 0
        try:
            from cogs import emoji_upscale
            emote_cache_cnt = len(getattr(emoji_upscale.GLOBAL_EMOTE_CACHE, "_store", {}))
        except Exception:
            pass

        # 주요 라이브러리 버전
        def _pkg_ver(name: str) -> str:
            try:
                return importlib.metadata.version(name)
            except Exception:
                return "-"

        return {
            "data_io_ms": data_io_ms,
            "rss_mb": rss_mb,
            "hwm_mb": hwm_mb,
            "cpu_user_s": cpu_user_s,
            "cpu_sys_s": cpu_sys_s,
            "host_mem_total_gb": host_mem_total_gb,
            "host_mem_used_gb": host_mem_used_gb,
            "host_mem_pct": host_mem_pct,
            "disk_total_gb": disk_total_gb,
            "disk_used_gb": disk_used_gb,
            "disk_free_gb": disk_free_gb,
            "disk_pct": disk_pct,
            "cpu_cores": cpu_cores,
            "load_str": load_str,
            "db_size_kb": db_size_kb,
            "db_perm_str": db_perm_str,
            "db_perm_ok": db_perm_ok,
            "profiles_cnt": profiles_cnt,
            "ddays_cnt": ddays_cnt,
            "reminders_cnt": reminders_cnt,
            "schedules_cnt": schedules_cnt,
            "proseka_cards_cnt": proseka_cards_cnt,
            "proseka_costumes_cnt": proseka_costumes_cnt,
            "emote_cache_cnt": emote_cache_cnt,
            "ver_aiohttp": _pkg_ver("aiohttp"),
            "ver_nacl": _pkg_ver("PyNaCl"),
            "ver_davey": _pkg_ver("davey"),
            "ver_ytdlp": _pkg_ver("yt-dlp"),
            "has_orjson": bool(getattr(discord.utils, "HAS_ORJSON", False)),
            "firebase_active": bool(core.get_firebase_endpoint()),
            "firebase_auth_mode": core.get_firebase_auth_mode(),
            "webhook_secret_set": bool((os.getenv("GITHUB_WEBHOOK_SECRET") or "").strip()),
            "signing_key_set": bool((os.getenv("SIGNING_KEY") or os.getenv("EMOTE_CDN_SIGNING_KEY") or "").strip()),
        }

    async def _build_detailed_bot_status_embed(self, requester_name: str) -> discord.Embed:
        # 1. 이벤트 루프 스케줄링 지연(Event Loop Lag) 측정
        t_loop = time.perf_counter()
        await asyncio.sleep(0)
        loop_lag_ms = round((time.perf_counter() - t_loop) * 1000, 2)

        # 2. 워커 스레드에서 호스트/DB 지표 수집
        m = await asyncio.to_thread(self._collect_host_metrics_sync)

        # 3. Discord REST API 왕복 지연 실측 (경량 /gateway 조회)
        rest_ping_ms: Optional[float] = None
        try:
            t_rest = time.perf_counter()
            await self.bot.http.request(discord.http.Route("GET", "/gateway"))
            rest_ping_ms = round((time.perf_counter() - t_rest) * 1000, 1)
        except Exception:
            rest_ping_ms = None

        # 4. WebSocket 핑 및 등급
        ws_raw = self.bot.latency
        ws_latency = round(ws_raw * 1000, 1) if math.isfinite(ws_raw) and ws_raw >= 0 else -1.0
        if ws_latency < 0:
            ws_badge = "⚪ 측정 중"
            embed_color = discord.Color.light_grey()
        elif ws_latency < 80:
            ws_badge = "🟢 최상"
            embed_color = discord.Color.from_rgb(46, 204, 113)
        elif ws_latency < 180:
            ws_badge = "🟡 양호"
            embed_color = discord.Color.from_rgb(0, 204, 221)
        elif ws_latency < 300:
            ws_badge = "🟠 보통"
            embed_color = discord.Color.gold()
        else:
            ws_badge = "🔴 지연"
            embed_color = discord.Color.red()

        rest_str = f"`{rest_ping_ms}ms`" if rest_ping_ms is not None else "`측정 불가`"

        # 5. 이벤트 루프 / 커넥터 / JSON 최적화 엔진 정보
        running_loop = asyncio.get_running_loop()
        loop_engine = "uvloop ⚡" if "uvloop" in type(running_loop).__module__.lower() else "asyncio"
        json_engine = "orjson ⚡" if m["has_orjson"] else "stdlib json"
        conn = getattr(getattr(self.bot, "http", None), "connector", None)
        conn_family = getattr(conn, "_family", 0)
        conn_label = "IPv4+DNS캐시 ⚡" if conn_family == 2 else "기본(Dual)"

        # 6. 업타임 & 런타임 카운트
        bot_start = getattr(self.bot, "start_time", None)
        if isinstance(bot_start, datetime.datetime):
            uptime_td = datetime.datetime.now(core.KST) - bot_start
            up_days = uptime_td.days
            up_hours, rem_s = divmod(uptime_td.seconds, 3600)
            up_mins, up_secs = divmod(rem_s, 60)
            uptime_str = f"{up_days}일 {up_hours}시간 {up_mins}분 {up_secs}초"
            start_str = bot_start.strftime("%Y-%m-%d %H:%M:%S KST")
        else:
            uptime_str = "측정 중"
            start_str = "-"

        guilds_cnt = len(self.bot.guilds)
        users_cnt = sum(g.member_count or 0 for g in self.bot.guilds)
        channels_cnt = sum(len(g.channels) for g in self.bot.guilds)
        vc_cnt = len(getattr(self.bot, "voice_clients", []) or [])
        cogs_cnt = len(self.bot.cogs)
        exts_cnt = len(self.bot.extensions)
        slash_cnt = len(self.bot.tree.get_commands())
        active_tasks = len(asyncio.all_tasks())
        active_threads = threading.active_count()
        gc_counts = gc.get_count()

        # 백그라운드 루프 헬스 체크
        loop_names = (
            "midnight_tasks",
            "morning_music_alert",
            "morning_text_alert",
            "custom_music_schedules_loop",
            "terminal_log_dispatch_loop",
        )
        running_loops = 0
        total_loops = 0
        for attr in loop_names:
            lp = getattr(self.bot, attr, None)
            if lp is not None:
                total_loops += 1
                if lp.is_running():
                    running_loops += 1

        def _make_bar(pct: float, length: int = 10) -> str:
            filled = min(length, max(0, int(round((pct / 100) * length))))
            return "█" * filled + "░" * (length - filled)

        disk_bar = _make_bar(m["disk_pct"])
        host_mem_line = (
            f"• **호스트 RAM:** `{m['host_mem_used_gb']}GB` / `{m['host_mem_total_gb']}GB` (`{m['host_mem_pct']}%`)\n"
            f"  └ `[{_make_bar(m['host_mem_pct'])}]`\n"
            if m["host_mem_total_gb"] > 0
            else ""
        )

        # 보안 가드 상태 (시크릿 값은 절대 표시하지 않음)
        am_safe = getattr(getattr(self.bot, "allowed_mentions", None), "everyone", True) is False
        web_started = bool(getattr(self.bot, "_web_started", False))
        sec_lines = (
            f"• **DB 권한(`0600`):** `{'✅ 안전' if m['db_perm_ok'] else '⚠️ 점검'} ({m['db_perm_str']})`\n"
            f"• **@everyone 차단:** `{'✅ ON' if am_safe else '⚠️ OFF'}` · **웹서버:** `{'✅ 가동' if web_started else '⏹️ 꺼짐'}`\n"
            f"• **웹훅 서명키:** `{'✅ 설정됨' if m['webhook_secret_set'] else '🔒 미설정(차단)'}`\n"
            f"• **CDN 서명키:** `{'✅ 설정됨' if m['signing_key_set'] else '➖ 미설정'}`"
        )

        embed = discord.Embed(
            title="🖥️ norosi 봇 정밀 시스템 & 네트워크 상태 진단",
            description=(
                "**[👑 봇 주인 전용]** 게이트웨이·REST·이벤트 루프·호스트 자원·캐시·보안 상태를 실시간 진단합니다."
            ),
            color=embed_color,
            timestamp=datetime.datetime.now(core.KST),
        )

        embed.add_field(
            name="📡 네트워크 & 지연 시간",
            value=(
                f"• **WebSocket 핑:** `{ws_latency}ms` ({ws_badge})\n"
                f"• **REST API 핑:** {rest_str}\n"
                f"• **이벤트 루프 지연:** `{loop_lag_ms}ms`\n"
                f"• **메모리 DB I/O:** `{m['data_io_ms']}ms`\n"
                f"• **가속 엔진:** `{loop_engine}` · `{json_engine}`\n"
                f"• **커넥터:** `{conn_label}`"
            ),
            inline=True,
        )

        embed.add_field(
            name="⚙️ 호스트 & 프로세스 자원",
            value=(
                f"• **프로세스 RAM:** `{m['rss_mb']}MB` *(피크 `{m['hwm_mb']}MB`)*\n"
                f"{host_mem_line}"
                f"• **CPU ({m['cpu_cores']}코어):** 로드 `{m['load_str']}`\n"
                f"• **CPU 누적:** `user {m['cpu_user_s']}s` / `sys {m['cpu_sys_s']}s`\n"
                f"• **디스크:** `{m['disk_used_gb']}GB` / `{m['disk_total_gb']}GB` (`{m['disk_pct']}%`)\n"
                f"  └ `[{disk_bar}]` *(여유 `{m['disk_free_gb']}GB`)*"
            ),
            inline=True,
        )

        embed.add_field(
            name="🌐 디스코드 & 런타임",
            value=(
                f"• **길드 / 멤버:** `{guilds_cnt:,}서버` · `{users_cnt:,}명` · `{channels_cnt:,}채널`\n"
                f"• **음성 연결:** `{vc_cnt}개 채널` · **슬래시:** `{slash_cnt}개`\n"
                f"• **Cogs / 확장:** `{cogs_cnt}개` / `{exts_cnt}개`\n"
                f"• **스케줄러 루프:** `{running_loops}/{total_loops}` 정상 가동\n"
                f"• **동시성:** 태스크 `{active_tasks}` · 스레드 `{active_threads}` · GC `{gc_counts}`"
            ),
            inline=False,
        )

        fb_label = f"Firebase 동기화 · {m['firebase_auth_mode']}" if m.get("firebase_auth_mode") else ("Firebase 동기화" if m["firebase_active"] else "로컬 전용")
        embed.add_field(
            name="🗄️ 데이터 & 캐시 현황",
            value=(
                f"• **로컬 DB:** `{m['db_size_kb']} KB` (`{fb_label}`)\n"
                f"• **유저 / 디데이:** `{m['profiles_cnt']:,}명` · `{m['ddays_cnt']:,}건`\n"
                f"• **알림 / 음악예약:** `{m['reminders_cnt']:,}건` · `{m['schedules_cnt']:,}건`\n"
                f"• **캐시:** 카드 `{m['proseka_cards_cnt']:,}` · 의상 `{m['proseka_costumes_cnt']:,}` · CDN `{m['emote_cache_cnt']:,}`"
            ),
            inline=True,
        )

        embed.add_field(
            name="🛡️ 보안 가드 상태",
            value=sec_lines,
            inline=True,
        )

        embed.add_field(
            name="⏱️ 업타임 & 라이브러리 버전",
            value=(
                f"• **반영 버전:** `{await asyncio.to_thread(self._get_head_sha_safe)}` · **업타임:** `{uptime_str}` (기동 `{start_str}`)\n"
                f"• **환경:** `Python {platform.python_version()}` (`{platform.system()} {platform.release()[:14]}`)\n"
                f"• **패키지:** `discord.py {discord.__version__}` · `aiohttp {m['ver_aiohttp']}` · `yt-dlp {m['ver_ytdlp']}` · `davey {m['ver_davey']}`"
            ),
            inline=False,
        )

        sched_block = self._build_scheduler_and_backup_diagnostics()
        embed.add_field(
            name="🩺 자동 알림 스케줄러 & 로컬 DB 백업 진단",
            value=sched_block,
            inline=False,
        )

        guild_block, log_block = self._build_guild_and_log_diagnostics(detailed=True)
        embed.add_field(
            name=f"🏰 접속 서버 목록 ({guilds_cnt:,}개 서버 · 인원순)",
            value=guild_block,
            inline=False,
        )
        embed.add_field(
            name="📜 실시간 로그 연동 현황 & 최근 시스템 로그",
            value=log_block,
            inline=False,
        )

        embed.set_footer(text=f"요청자: {requester_name}")
        return embed

    @staticmethod
    def _get_head_sha_safe() -> str:
        try:
            import bot as _bot_mod
            return _bot_mod.get_local_head_short_sha()
        except Exception:
            return "unknown"

    def _build_scheduler_and_backup_diagnostics(self) -> str:
        """백그라운드 자동 알림 스케줄러 가동 여부와 로컬 DB 롤링 백업(.bak) 상태를 요약합니다."""
        loop_checks: list[tuple[str, object]] = [
            ("자정 디데이", getattr(self.bot, "midnight_tasks", None)),
            ("아침 음악", getattr(self.bot, "morning_music_alert", None)),
            ("예약 알림", getattr(self.bot, "custom_music_schedules_loop", None)),
            ("아침 문구", getattr(self.bot, "morning_text_alert", None)),
        ]
        comm_cog = self.bot.get_cog("CommunityCog")
        if comm_cog is not None:
            loop_checks.append(("카운트다운", getattr(comm_cog, "countdown_timer_loop", None)))
            loop_checks.append(("이벤트 알림", getattr(comm_cog, "event_reminder_loop", None)))
        music_cog = self.bot.get_cog("MusicCog") or self.bot.get_cog("음악")
        if music_cog is not None:
            loop_checks.append(("24/7 음악", getattr(music_cog, "_voice_247_watchdog", None)))

        running_cnt = 0
        stopped_names: list[str] = []
        for label, lp in loop_checks:
            is_run = bool(lp is not None and hasattr(lp, "is_running") and lp.is_running())
            if is_run:
                running_cnt += 1
            else:
                stopped_names.append(label)
        sched_line = (
            f"• **스케줄러:** `정상 가동 {running_cnt}/{len(loop_checks)}종`"
            if not stopped_names
            else f"• **스케줄러:** `가동 {running_cnt}/{len(loop_checks)}종` ⚠️ 중단: `{', '.join(stopped_names)}`"
        )

        # 로컬 DB 및 최근 롤링 백업(.bak.1~.3) 상태 점검
        bak_files = [f"{core.DATA_FILE}.bak.{i}" for i in (1, 2, 3) if os.path.isfile(f"{core.DATA_FILE}.bak.{i}")]
        if bak_files:
            newest = bak_files[0]
            try:
                st = os.stat(newest)
                ts_str = datetime.datetime.fromtimestamp(st.st_mtime, tz=core.KST).strftime("%m/%d %H:%M")
                kb = st.st_size / 1024.0
                bak_line = f"• **로컬 백업:** `{len(bak_files)}세대 보유` · 최신 `{ts_str} KST` (`{kb:.1f} KB`)"
            except Exception:
                bak_line = f"• **로컬 백업:** `{len(bak_files)}세대 보유`"
        else:
            bak_line = "• **로컬 백업:** `대기 중 (다음 자동 저장 시 생성)`"
        return f"{sched_line}\n{bak_line}"

    def _build_guild_and_log_diagnostics(self, detailed: bool = True) -> tuple[str, str]:
        """접속 중인 서버 목록(이름·ID·인원·채널·음성·감사/터미널 로그 연동 상태)과 최근 시스템 로그 텍스트를 생성합니다."""
        data = core.get_cached_data_ro()
        s_logs = core.as_dict(data.get("server_logs"))
        settings_d = core.as_dict(data.get("settings"))
        t_chs = core.as_dict(settings_d.get("terminal_log_channels"))
        t_modes = core.as_dict(settings_d.get("terminal_log_modes"))
        vc_guild_ids = {
            getattr(getattr(vc, "guild", None), "id", None)
            for vc in (getattr(self.bot, "voice_clients", []) or [])
            if getattr(vc, "is_connected", lambda: False)()
        }

        guilds = sorted(list(getattr(self.bot, "guilds", []) or []), key=lambda g: -(getattr(g, "member_count", 0) or 0))
        if not guilds:
            guild_block = "• 현재 접속 중인 디스코드 서버가 없습니다."
        else:
            limit = 10 if detailed else 5
            g_lines = []
            for idx, g in enumerate(guilds[:limit], start=1):
                gk = str(g.id)
                g_name = (getattr(g, "name", None) or f"Guild-{gk}")[:26]
                m_cnt = getattr(g, "member_count", 0) or 0
                ch_cnt = len(getattr(g, "channels", []) or [])
                scfg = core.as_dict(s_logs.get(gk))
                cat_chs = [v for v in core.as_dict(scfg.get("channels")).values() if v]
                if scfg.get("enabled") and (scfg.get("channel_id") or cat_chs):
                    if scfg.get("channel_id") and cat_chs:
                        audit_tag = f"감사:ON(<#{scfg['channel_id']}>+개별{len(cat_chs)}ch)"
                    elif scfg.get("channel_id"):
                        audit_tag = f"감사:ON(<#{scfg['channel_id']}>)"
                    else:
                        audit_tag = f"감사:ON(개별{len(cat_chs)}ch)"
                else:
                    audit_tag = "감사:OFF"
                t_cid = t_chs.get(gk)
                if t_cid:
                    t_mode = "⚡요약" if t_modes.get(gk) == "summary" else "📋상세"
                    term_tag = f" · 터미널:{t_mode}(<#{t_cid}>)"
                else:
                    term_tag = ""
                vc_tag = " · 🔊음성" if g.id in vc_guild_ids else ""
                if detailed:
                    g_lines.append(
                        f"`{idx:02d}.` **{g_name}** (`{gk}`) — `{m_cnt:,}명` · `{ch_cnt}채널` · {audit_tag}{term_tag}{vc_tag}"
                    )
                else:
                    g_lines.append(f"`{idx:02d}.` **{g_name}** (`{m_cnt:,}명`) · {audit_tag}{term_tag}{vc_tag}")
            if len(guilds) > limit:
                g_lines.append(f"*(…외 `{len(guilds) - limit}개` 서버 더 있음)*")
            guild_block = "\n".join(g_lines)[:1020]

        recent_buf = list(getattr(self.bot, "recent_terminal_logs", []) or [])
        if not recent_buf:
            try:
                import bot as _bot_mod
                recent_buf = list(getattr(_bot_mod, "RECENT_TERMINAL_LOG_LINES", []) or [])
            except Exception:
                recent_buf = []

        active_audit_cnt = sum(
            1 for v in s_logs.values() if isinstance(v, dict) and v.get("enabled") and v.get("channel_id")
        )
        active_term_cnt = sum(1 for v in t_chs.values() if v)
        q_ref = getattr(self.bot, "terminal_log_queue", None)
        q_raw = q_ref.qsize() if q_ref is not None and hasattr(q_ref, "qsize") else 0
        q_size = q_raw if isinstance(q_raw, int) else 0
        header = f"• **연동 현황:** 감사로그 `{active_audit_cnt}서버` · 터미널로그 `{active_term_cnt}서버` · 전송 대기큐 `{q_size}건`"

        if recent_buf:
            tail_n = 8 if detailed else 3
            raw_tail = "\n".join(recent_buf[-tail_n:])
            if not detailed and hasattr(self.bot, "summarize_terminal_log_text"):
                try:
                    raw_tail = self.bot.summarize_terminal_log_text(raw_tail) or raw_tail
                except Exception:
                    pass
            clean_tail = core.redact_secrets(raw_tail).replace("```", "ʼʼʼ")[-780:]
            log_block = f"{header}\n```log\n{clean_tail}\n```"
        else:
            log_block = f"{header}\n```log\n[시스템 로그 버퍼 대기 중 — 최근 출력된 경고/오류 로그 없음]\n```"
        return guild_block[:1024], log_block[:1024]

    async def _build_summary_bot_status_embed(self, requester_name: str) -> discord.Embed:
        t_loop = time.perf_counter()
        await asyncio.sleep(0)
        loop_lag_ms = round((time.perf_counter() - t_loop) * 1000, 2)
        m = await asyncio.to_thread(self._collect_host_metrics_sync)

        ws_raw = self.bot.latency
        ws_latency = round(ws_raw * 1000, 1) if math.isfinite(ws_raw) and ws_raw >= 0 else -1.0
        if ws_latency < 0:
            ws_badge = "⚪ 측정 중"
            embed_color = discord.Color.light_grey()
        elif ws_latency < 80:
            ws_badge = "🟢 최상"
            embed_color = discord.Color.from_rgb(46, 204, 113)
        elif ws_latency < 180:
            ws_badge = "🟡 양호"
            embed_color = discord.Color.from_rgb(0, 204, 221)
        elif ws_latency < 300:
            ws_badge = "🟠 보통"
            embed_color = discord.Color.gold()
        else:
            ws_badge = "🔴 지연"
            embed_color = discord.Color.red()

        bot_start = getattr(self.bot, "start_time", None)
        if isinstance(bot_start, datetime.datetime):
            uptime_td = datetime.datetime.now(core.KST) - bot_start
            up_hours, rem_s = divmod(uptime_td.seconds, 3600)
            up_mins, _ = divmod(rem_s, 60)
            uptime_str = f"{uptime_td.days}일 {up_hours}시간 {up_mins}분"
        else:
            uptime_str = "측정 중"

        loop_names = (
            "midnight_tasks",
            "morning_music_alert",
            "morning_text_alert",
            "custom_music_schedules_loop",
            "terminal_log_dispatch_loop",
        )
        running_loops = 0
        total_loops = 0
        for attr in loop_names:
            lp = getattr(self.bot, attr, None)
            if lp is not None:
                total_loops += 1
                if lp.is_running():
                    running_loops += 1

        guilds_cnt = len(self.bot.guilds)
        users_cnt = sum(g.member_count or 0 for g in self.bot.guilds)
        vc_cnt = len(getattr(self.bot, "voice_clients", []) or [])
        host_mem_part = f" · 호스트 `{m['host_mem_pct']}%`" if m["host_mem_total_gb"] > 0 else ""
        sec_ok = m["db_perm_ok"] and (getattr(getattr(self.bot, "allowed_mentions", None), "everyone", True) is False)

        summary_lines = [
            f"📡 **핑 / 루프:** WS `{ws_latency}ms` ({ws_badge}) · 루프 `{loop_lag_ms}ms` · DB `{m['data_io_ms']}ms`",
            f"⚙️ **자원 요약:** 프로세스 RAM `{m['rss_mb']}MB`{host_mem_part} · CPU `{m['load_str']}` · 디스크 `{m['disk_pct']}%`",
            f"🌐 **연결 / 루프:** `{guilds_cnt:,}서버` (`{users_cnt:,}명`) · 음성 `{vc_cnt}개` · 스케줄러 `{running_loops}/{total_loops}`",
            f"⏱️ **버전 / 업타임:** `{await asyncio.to_thread(self._get_head_sha_safe)}` · `{uptime_str}` · DB `{m['db_size_kb']}KB` · 보안 가드 `{'✅ 정상' if sec_ok else '⚠️ 점검 필요'}`",
        ]

        embed = discord.Embed(
            title="⚡ norosi 봇 시스템 상태 요약",
            description="\n".join(summary_lines),
            color=embed_color,
            timestamp=datetime.datetime.now(core.KST),
        )
        guild_block, log_block = self._build_guild_and_log_diagnostics(detailed=False)
        embed.add_field(
            name=f"🏰 접속 서버 ({guilds_cnt:,}개)",
            value=guild_block,
            inline=False,
        )
        embed.add_field(
            name="📜 로그 현황 & 최근 로그 요약",
            value=log_block,
            inline=False,
        )
        embed.set_footer(text=f"요청자: {requester_name}")
        return embed

    async def _build_bot_status_embed(self, requester_name: str, mode: str = "detailed") -> discord.Embed:
        if mode == "summary":
            return await self._build_summary_bot_status_embed(requester_name)
        return await self._build_detailed_bot_status_embed(requester_name)

    @app_commands.command(name="봇상태", description="[봇 주인 전용] norosi 봇의 호스트 시스템 리소스(RAM, CPU, 디스크, 핑, 업타임, 보안) 상태를 진단합니다.")
    @app_commands.describe(버전="출력 버전 선택 (상세 정밀 진단 / 핵심 지표 요약)")
    @app_commands.choices(버전=[
        app_commands.Choice(name="📋 상세 버전 (전체 정밀 진단)", value="detailed"),
        app_commands.Choice(name="⚡ 요약 버전 (핵심 지표 요약)", value="summary"),
    ])
    @app_commands.default_permissions(administrator=True)
    async def host_system_stats_cmd(
        self,
        interaction: discord.Interaction,
        버전: Optional[app_commands.Choice[str]] = None,
    ):
        # 봇 주인(소유자) 전용 권한 안전 검증
        if not await self.bot.is_bot_owner_user(interaction.user):
            await core.safe_send_response(
                interaction,
                content="🚨 **권한 부족:** 봇 상태(호스트 시스템 리소스) 조회는 **👑 봇 주인(소유자)** 만 실행할 수 있습니다.",
                ephemeral=True
            )
            return

        await core.safe_defer(interaction, ephemeral=True)
        selected_mode = "summary" if (버전 and 버전.value == "summary") else "detailed"
        embed = await self._build_bot_status_embed(interaction.user.display_name, mode=selected_mode)
        view = BotStatusRefreshView(self, interaction.user.id, mode=selected_mode)
        await core.send_v2(interaction.followup, embed=embed, view=view, ephemeral=True)

    @commands.command(name="봇상태")
    async def prefix_bot_status(self, ctx: commands.Context, mode_arg: Optional[str] = None):
        """[봇 주인 전용] !봇상태 [상세|요약] — 호스트 시스템 리소스·접속 서버 목록·최근 로그 상태를 진단합니다."""
        if not await self.bot.is_bot_owner_user(ctx.author):
            await core.send_v2(ctx, content="❌ 이 명령어는 **👑 봇 주인(소유자)** 만 사용할 수 있습니다.", delete_after=5)
            return
        norm = (mode_arg or "").strip().lower()
        selected_mode = "summary" if norm in ("요약", "간단", "간략", "summary", "short", "compact", "s") else "detailed"
        embed = await self._build_bot_status_embed(ctx.author.display_name, mode=selected_mode)
        view = BotStatusRefreshView(self, ctx.author.id, mode=selected_mode)
        await core.send_v2(ctx, embed=embed, view=view)

    @core.user_installable_command
    @app_commands.command(name="후원", description="💖 팀 봉화 (소유주 : 아시) 후원 안내 및 후원자 전용 치장 혜택·법적 고지를 확인합니다.")
    async def sponsor_cmd(self, interaction: discord.Interaction):
        embed = build_sponsor_embed(self.bot.user)
        view = SponsorView()
        await core.safe_send_response(interaction, embed=embed, view=view, ephemeral=False)

    @app_commands.command(
        name="후원자-관리",
        description="👑 [봇 주인 전용] 후원자 전용 칭호 및 프로필 배지를 부여·커스텀·회수하고 명단을 관리합니다.",
    )
    @app_commands.describe(
        유저="관리할 대상 유저 (선택 시 즉시 해당 유저 상태 조회 및 조치)",
        작업="즉시 실행할 작업 (생략 시 대화형 관리 패널 오픈)",
        칭호프리셋="부여할 후원자 전용 칭호 프리셋",
        커스텀칭호="프로필에 표시할 커스텀 후원 칭호명 (선택)",
        커스텀배지="프로필에 표시할 커스텀 후원 배지명 (선택)",
        메모="후원 티어 또는 감사 메모 기록 (선택)",
    )
    @app_commands.choices(
        작업=[
            app_commands.Choice(name="🎛️ 관리 패널 열기 (조회 및 버튼 조작)", value="panel"),
            app_commands.Choice(name="💖 칭호 + 배지 일괄 부여", value="grant_all"),
            app_commands.Choice(name="🏷️ 후원자 전용 칭호만 부여", value="grant_title"),
            app_commands.Choice(name="🎖️ 후원자 전용 배지만 부여", value="grant_badge"),
            app_commands.Choice(name="🔄 후원자 전용 배지 ON/OFF 토글", value="toggle_badge"),
            app_commands.Choice(name="🗑️ 후원자 전용 칭호 회수", value="revoke_title"),
            app_commands.Choice(name="🗑️ 후원자 전용 배지 회수", value="revoke_badge"),
            app_commands.Choice(name="🚫 후원자 칭호·배지·자격 전체 회수", value="revoke_all"),
        ],
        칭호프리셋=[
            app_commands.Choice(name="💖 [봉화 후원자] (기본 서포터)", value="supporter"),
            app_commands.Choice(name="💝 [봉화 로얄 서포터] (골드 서포터)", value="supporter_gold"),
            app_commands.Choice(name="🌟 [세카이 명예 후원자] (명예 서포터)", value="supporter_star"),
        ],
    )
    async def supporter_manage_cmd(
        self,
        interaction: discord.Interaction,
        유저: Optional[discord.User] = None,
        작업: Optional[str] = "panel",
        칭호프리셋: Optional[str] = "supporter",
        커스텀칭호: Optional[str] = None,
        커스텀배지: Optional[str] = None,
        메모: Optional[str] = None,
    ):
        # 봇 주인 권한 엄격 체크
        if not await _is_stats_bot_owner(self.bot, interaction.user):
            await core.safe_send_response(
                interaction,
                "❌ **권한 거부:** `!후원자-관리` 명령어는 **👑 봇 주인(소유자)** 만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return

        await core.safe_defer(interaction, ephemeral=True)
        target_uid = int(유저.id) if 유저 else None
        preset_id = 칭호프리셋 if 칭호프리셋 in core.SUPPORTER_TITLE_KEYS else "supporter"
        action_key = (작업 or "panel").strip()

        notice_msg = ""
        if target_uid and (action_key != "panel" or 커스텀칭호 or 커스텀배지 or 메모):
            eff_action = "grant_all" if action_key == "panel" else action_key
            await asyncio.to_thread(
                core.manage_supporter_perks,
                target_uid,
                user_name=getattr(유저, "display_name", "") or "",
                action=eff_action,
                title_id=preset_id,
                custom_title=커스텀칭호,
                custom_badge_name=커스텀배지,
                note=메모,
                equip_now=True,
            )
            notice_msg = f"✅ <@{target_uid}> (`{target_uid}`) 님에 대한 **`{eff_action}`** 작업이 적용되었습니다."
        elif action_key != "panel" and not target_uid:
            notice_msg = "⚠️ 즉시 작업을 실행하려면 `유저`를 함께 지정하거나 아래 대시보드에서 대상 유저를 선택해주세요."

        view = SupporterManageView(self.bot, interaction.user.id, target_user_id=target_uid)
        view.selected_title_id = preset_id
        view._sync_components()
        embed = await asyncio.to_thread(view.build_embed, notice_msg)
        await core.safe_send_response(interaction, embed=embed, view=view, ephemeral=True)

    @commands.command(name="후원자-관리", aliases=["후원자관리"])
    async def prefix_supporter_manage(
        self,
        ctx: commands.Context,
        target: Optional[discord.User] = None,
        action: Optional[str] = "panel",
    ):
        """👑 [봇 주인 전용] 후원자 등급 및 칭호·배지 대시보드 패널을 엽니다."""
        if not await _is_stats_bot_owner(self.bot, ctx.author):
            await core.send_v2(ctx, content="❌ 이 명령어는 **👑 봇 주인(소유자)** 만 사용할 수 있습니다.", delete_after=5)
            return
        target_uid = int(target.id) if target else None
        notice_msg = ""
        norm_act = (action or "panel").strip().lower()
        act_map = {
            "부여": "grant_all",
            "grant": "grant_all",
            "grant_all": "grant_all",
            "칭호": "grant_title",
            "grant_title": "grant_title",
            "배지": "grant_badge",
            "grant_badge": "grant_badge",
            "토글": "toggle_badge",
            "toggle": "toggle_badge",
            "회수": "revoke_all",
            "삭제": "revoke_all",
            "revoke": "revoke_all",
            "revoke_all": "revoke_all",
        }
        if target_uid and norm_act in act_map:
            mapped = act_map[norm_act]
            await asyncio.to_thread(
                core.manage_supporter_perks,
                target_uid,
                user_name=getattr(target, "display_name", "") or "",
                action=mapped,
                equip_now=True,
            )
            notice_msg = f"✅ <@{target_uid}> (`{target_uid}`) 님에 대한 **`{mapped}`** 처리가 완료되었습니다."
        view = SupporterManageView(self.bot, ctx.author.id, target_user_id=target_uid)
        embed = await asyncio.to_thread(view.build_embed, notice_msg)
        await core.send_v2(ctx, embed=embed, view=view)

    @core.user_installable_command
    @app_commands.command(name="초대", description="🤖 norosi 봇 초대 링크와 서포트 서버 안내를 확인합니다.")
    async def invite_cmd(self, interaction: discord.Interaction):
        embed = build_invite_embed(self.bot.user)
        view = InviteHubView(self.bot.user)
        await core.safe_send_response(interaction, embed=embed, view=view, ephemeral=False)

    @core.user_installable_command
    @app_commands.command(name="약관", description="📜 서비스 이용약관·개인정보 처리방침·저작권·운영 정책을 확인합니다.")
    async def terms_privacy_cmd(self, interaction: discord.Interaction):
        view = TermsPrivacyView(tab="tos")
        await core.safe_send_response(interaction, embed=view.build_embed(), view=view, ephemeral=False)

    @core.user_installable_command
    @app_commands.command(name="데이터삭제", description="🗑️ 봇에 저장된 내 모든 개인 데이터를 영구 삭제합니다.")
    async def delete_my_data_cmd(self, interaction: discord.Interaction):
        view = UserDataDeleteView(interaction.user)
        await core.safe_send_response(interaction, embed=view.build_embed(), view=view, ephemeral=True)

    @app_commands.command(name="서버데이터삭제", description="🗑️ [관리자 전용] 현재 서버의 모든 설정·로그·통계 데이터를 영구 삭제합니다.")
    @app_commands.default_permissions(administrator=True)
    async def delete_guild_data_cmd(self, interaction: discord.Interaction):
        if not interaction.guild or not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.administrator:
            await core.safe_send_response(interaction, "❌ 이 명령어는 **서버 관리자(Administrator)** 만 실행할 수 있습니다.", ephemeral=True)
            return
        view = GuildDataDeleteView(interaction.user, interaction.guild.id, interaction.guild.name)
        await core.safe_send_response(interaction, embed=view.build_embed(), view=view, ephemeral=True)

    def _get_live_user_msg_bonus(self, guild_id: int, user_id: int) -> int:
        """아직 디스크에 플러시되지 않은 인메모리 메시지 버퍼 카운트를 실시간 합산"""
        g_key = str(guild_id or 0)
        u_key = str(user_id or 0)
        total = 0
        for (bg_key, _), bucket in list(self._msg_buffer.items()):
            if bg_key == g_key and isinstance(bucket, dict):
                users_map = bucket.get("users")
                if isinstance(users_map, dict):
                    try:
                        total += int(users_map.get(u_key, 0) or 0)
                    except (TypeError, ValueError):
                        pass
        return total

    # ==========================================
    # 카테고리 5 - 4: /유저정보 (멤버 상세 프로필 조회기)
    # ==========================================
    @app_commands.command(name="유저정보", description="멤버의 가입일, 입장 순번, 보유 역할, 활동량을 조회합니다.")
    @app_commands.describe(유저="조회할 서버 멤버 (미지정 시 본인)")
    async def user_profile_info_cmd(
        self,
        interaction: discord.Interaction,
        유저: discord.Member = None
    ):
        await core.safe_defer(interaction, ephemeral=False)
        target = 유저 or interaction.user
        if interaction.guild and not isinstance(target, discord.Member):
            target = interaction.guild.get_member(target.id) or target
        data = await asyncio.to_thread(core.load_data)
        live_bonus = self._get_live_user_msg_bonus(interaction.guild_id or 0, target.id)
        embed = build_user_profile_embed(interaction, target, data, live_msg_bonus=live_bonus)
        await core.send_v2(interaction.followup, embed=embed,
            view=UserProfileInspectView(interaction.user.id, target_user=target),
            wait=True,)

    # ==========================================
    # 카테고리 4 - 2: /날씨 (실시간 기상 & 미세먼지 & 시간별 강수 예보)
    # ==========================================
    @core.user_installable_command
    @app_commands.command(name="날씨", description="지역별 실시간 기온, 체감온도, 미세먼지, 시간별 강수확률을 조회합니다.")
    @app_commands.describe(지역="조회할 지역 이름 (예: 서울, 강남, 부산, 제주, 도쿄)")
    async def accurate_weather_cmd(
        self,
        interaction: discord.Interaction,
        지역: str = "서울"
    ):
        await core.safe_defer(interaction, ephemeral=False)
        w_info, err = await asyncio.to_thread(core.fetch_accurate_weather_sync, 지역)
        if err or not w_info:
            await interaction.followup.send(f"❌ **날씨 조회 실패:** {err}", ephemeral=True)
            return

        view = WeatherRefreshView(지역, w_info, user=interaction.user)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)

    # ==========================================
    # 카테고리 1 - 2: /끝말잇기 (실시간 끝말잇기 배틀 — 두음법칙 완벽 적용)
    # ==========================================
    @app_commands.command(name="끝말잇기", description="두음법칙이 적용되는 끝말잇기 대결을 시작합니다.")
    @app_commands.describe(
        상대유저="함께 대결할 서버 멤버 (비우면 봇과 1:1 대결)",
        시작단어="첫 시작 단어 (2글자 이상 한글 명사)"
    )
    async def word_chain_game_cmd(
        self,
        interaction: discord.Interaction,
        상대유저: discord.Member = None,
        시작단어: str = None
    ):
        if 상대유저 and (상대유저.bot or 상대유저.id == interaction.user.id):
            await core.safe_send_response(
                interaction,
                content="ℹ️ 봇과 대결하려면 `상대유저` 옵션을 비워두시고, 유저와 대결하려면 본인이 아닌 다른 멤버를 지정해 주세요!",
                ephemeral=True
            )
            return

        await core.safe_defer(interaction, ephemeral=False)
        first_word = (시작단어 or "").strip()
        if not first_word or not (2 <= len(first_word) <= 10) or not all("가" <= ch <= "힣" for ch in first_word):
            first_word = random.choice(["세카이", "음악", "별자리", "피아노", "출석", "콘서트", "하늘", "무지개", "기차", "바다"])

        view = WordChainGameView(interaction.user, 상대유저, first_word)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)

    # ==========================================
    # 카테고리 1 - 3: /러시안룰렛
    # ==========================================
    @app_commands.command(name="러시안룰렛", description="6연발 리볼버 벌칙 파티 게임입니다.")
    @app_commands.describe(
        실탄수="장전할 탄환 개수 (1~5발, 기본 1발)",
    )
    async def russian_roulette_cmd(
        self,
        interaction: discord.Interaction,
        실탄수: app_commands.Range[int, 1, 5] = 1,
        참가비: int = 0,
    ):
        await core.safe_defer(interaction, ephemeral=False)
        view = RussianRouletteView(interaction.user, bullets=실탄수, bet_crystals=0)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)

    # ==========================================
    # 카테고리 1 - 1: /건의
    # ==========================================
    @core.user_installable_command
    @app_commands.command(name="건의", description="📬 버그 제보·기능 제안·개선 의견을 전달합니다 (본인 이메일 필수 / 미작성 시 봇 DM 수신 허용 필요).")
    @app_commands.describe(
        분류="건의 분류 선택 (버그 제보 / 기능 제안 / UI·편의성 / 기타)",
        유형="접수 방식 선택 (익명 건의 시 회신용 이메일 필수 · 계정 공개 시 봇 DM 답장 가능)",
        이메일="답변 받을 본인 이메일 주소 (계정 공개 시 'DM' 입력 가능 — 봇 DM 수신 허용 필요)",
        제목="건의 제목 (일부만 입력해도 작성 창에 자동 채워집니다)",
        내용="상세 건의 내용 (분류·이메일·제목·내용 입력 시 즉시 접수)",
        첨부파일="참고 이미지 또는 미디어 파일"
    )
    @app_commands.choices(
        분류=[
            app_commands.Choice(name="🐛 버그 제보 (오류·오작동 신고)", value="bug"),
            app_commands.Choice(name="💡 기능 제안 (신규 기능 아이디어)", value="feature"),
            app_commands.Choice(name="🎨 UI·편의성 개선 의견", value="ux"),
            app_commands.Choice(name="💬 기타 문의·피드백", value="other"),
        ],
        유형=[
            app_commands.Choice(name="📢 계정 공개 건의 (이메일 · 봇 DM 답장 지원)", value="public"),
            app_commands.Choice(name="🔒 익명 건의 (본인 이메일 필수 · ID 미수집)", value="anonymous"),
        ],
    )
    async def suggestion_cmd(
        self,
        interaction: discord.Interaction,
        분류: Optional[app_commands.Choice[str]] = None,
        유형: Optional[app_commands.Choice[str]] = None,
        이메일: Optional[str] = None,
        제목: Optional[str] = None,
        내용: Optional[str] = None,
        첨부파일: Optional[discord.Attachment] = None,
    ):
        attach_url = 첨부파일.url if 첨부파일 else None
        attach_name = 첨부파일.filename if 첨부파일 else None
        cat_key = (분류.value if isinstance(분류, app_commands.Choice) else 분류) or "feature"
        if cat_key not in SUGGESTION_CATEGORIES:
            cat_key = "feature"

        # 1. 제목·내용·이메일(또는 DM)이 모두 제공된 경우 검증 후 즉시 접수
        if 제목 and 내용 and 이메일 is not None:
            is_anon = (유형.value == "anonymous") if isinstance(유형, app_commands.Choice) else (유형 == "anonymous")
            ok_c, reply_method, norm_email, err_msg = _validate_suggestion_contact(이메일, is_anonymous=is_anon)
            if not ok_c:
                await core.safe_send_response(interaction, err_msg, ephemeral=True)
                return

            allowed_rate, rate_msg = await asyncio.to_thread(
                _check_and_consume_suggestion_rate,
                int(interaction.user.id),
                interaction.user.display_name,
                consume=True,
            )
            if not allowed_rate:
                await core.safe_send_response(interaction, rate_msg, ephemeral=True)
                return

            await core.safe_defer(interaction, ephemeral=True)
            entry = await save_and_notify_suggestion(
                self.bot,
                interaction.user,
                interaction.guild,
                제목,
                내용,
                is_anon,
                attachment_url=attach_url,
                attachment_name=attach_name,
                category=cat_key,
                reply_email=norm_email,
                reply_method=reply_method,
            )
            embed = build_suggestion_result_embed(entry)
            await core.send_v2(interaction.followup, embed=embed, ephemeral=True)
            return

        # 2. 유형·제목·내용·이메일 중 하나라도 입력되었으면 작성 창을 바로 열어(기존 입력 자동 채움) 편의성 극대화
        if 유형 or 제목 or 내용 or (이메일 is not None):
            is_anon = (유형.value == "anonymous") if isinstance(유형, app_commands.Choice) else (유형 == "anonymous")
            await core.safe_send_modal(interaction, SuggestionSubmitModal(
                    self.bot,
                    is_anonymous=is_anon,
                    initial_title=제목 or "",
                    initial_content=내용 or "",
                    initial_email=이메일 or "",
                    category=cat_key,
                    attachment_url=attach_url,
                    attachment_name=attach_name,
                )
            )
            return

        # 3. 기본 실행 시 분류 선택 드롭다운 + 이메일/봇DM 필수 안내 + [공개 건의 작성]/[익명 건의 작성] 패널 표시
        view = SuggestionTypeSelectView(
            self.bot,
            attachment_url=attach_url,
            attachment_name=attach_name,
            category=cat_key,
        )
        embed = view.build_overview_embed()
        await core.safe_send_response(interaction, embed=embed, view=view, ephemeral=True)

    # ==========================================
    # 카테고리 5 - 4: /서버백업 [봇주인 전용]
    # ==========================================
    @app_commands.command(name="서버백업", description="[봇주인 전용] 현재 디스코드 서버의 채널/역할/카테고리 구조 또는 봇 DB 전체를 JSON 파일로 백업합니다.")
    @app_commands.describe(모드="백업 대상 선택 (현재 서버 구조 백업 / 봇 전체 DB 데이터 백업)")
    @app_commands.choices(모드=[
        app_commands.Choice(name="🏰 현재 서버 구조 백업 (채널/역할/카테고리 JSON)", value="guild"),
        app_commands.Choice(name="💾 전체 봇 DB 백업 (ddays_data.json)", value="db")
    ])
    async def server_backup_cmd(
        self,
        interaction: discord.Interaction,
        모드: app_commands.Choice[str] = None
    ):
        await core.safe_defer(interaction, ephemeral=True)
        is_owner = (interaction.user.id == core.BOT_OWNER_ID) or (await self.bot.is_bot_owner_user(interaction.user) if hasattr(self.bot, 'is_bot_owner_user') else False)
        if not is_owner:
            await interaction.followup.send(
                "❌ **권한 부족:** **서버 백업** 기능(`/설정`)은 봇 소유자(Bot Owner)만 실행할 수 있습니다.",
                ephemeral=True
            )
            return

        choice_mode = 모드.value if 모드 else "guild"
        now_kst = datetime.datetime.now(core.KST)
        ts_str = now_kst.strftime("%Y%m%d_%H%M%S")

        if choice_mode == "guild":
            if not interaction.guild:
                await interaction.followup.send("❌ 이 명령어는 디스코드 서버(길드) 채널 내에서만 실행할 수 있습니다.", ephemeral=True)
                return

            guild = interaction.guild
            backup_data = {
                "backup_version": "1.0",
                "backup_type": "guild_structure",
                "timestamp": now_kst.strftime("%Y-%m-%d %H:%M:%S KST"),
                "server": {
                    "id": guild.id,
                    "name": guild.name,
                    "owner_id": guild.owner_id,
                    "created_at": guild.created_at.strftime("%Y-%m-%d %H:%M:%S UTC"),
                    "member_count": guild.member_count,
                    "premium_tier": getattr(guild, "premium_tier", 0),
                    "premium_subscription_count": getattr(guild, "premium_subscription_count", 0),
                    "preferred_locale": str(guild.preferred_locale),
                    "icon_url": str(guild.icon.url) if guild.icon else None
                },
                "roles": [],
                "categories": [],
                "channels": [],
                "emojis": [
                    {"id": e.id, "name": e.name, "animated": e.animated, "url": str(e.url)}
                    for e in guild.emojis
                ]
            }

            for r in guild.roles:
                if r.is_default():
                    continue
                backup_data["roles"].append({
                    "id": r.id,
                    "name": r.name,
                    "color": str(r.color),
                    "hoist": r.hoist,
                    "position": r.position,
                    "permissions": [perm for perm, val in r.permissions if val],
                    "mentionable": r.mentionable
                })

            for cat in guild.categories:
                backup_data["categories"].append({
                    "id": cat.id,
                    "name": cat.name,
                    "position": cat.position
                })

            for ch in guild.channels:
                if isinstance(ch, discord.CategoryChannel):
                    continue
                ch_info = {
                    "id": ch.id,
                    "name": core.format_channel_display_name(ch),
                    "type": str(ch.type),
                    "position": ch.position,
                    "category": ch.category.name if ch.category else None,
                    "category_id": ch.category.id if ch.category else None
                }
                if hasattr(ch, "topic"):
                    ch_info["topic"] = ch.topic
                if hasattr(ch, "slowmode_delay"):
                    ch_info["slowmode_delay"] = ch.slowmode_delay
                if hasattr(ch, "bitrate"):
                    ch_info["bitrate"] = ch.bitrate
                if hasattr(ch, "user_limit"):
                    ch_info["user_limit"] = ch.user_limit
                backup_data["channels"].append(ch_info)

            json_bytes = json.dumps(backup_data, ensure_ascii=False, indent=2).encode("utf-8")
            fp = io.BytesIO(json_bytes)
            filename = core.sanitize_attachment_filename(f"guild_backup_{guild.id}_{ts_str}.json")
            file = discord.File(fp, filename=filename)

            embed = discord.Embed(
                title=f"🏰 [{guild.name}] 서버 구조 백업 완료",
                description=(
                    f"서버의 역할, 카테고리, 채널 및 설정 데이터를 JSON 파일로 추출했습니다.\n\n"
                    f"• **백업 생성 시각:** `{backup_data['timestamp']}`\n"
                    f"• **역할(Roles) 수:** `{len(backup_data['roles'])}개`\n"
                    f"• **카테고리 수:** `{len(backup_data['categories'])}개`\n"
                    f"• **채널 수:** `{len(backup_data['channels'])}개`\n"
                    f"• **커스텀 이모지 수:** `{len(backup_data['emojis'])}개`\n"
                    f"• **백업 파일 크기:** `{len(json_bytes) / 1024:.2f} KB`"
                ),
                color=discord.Color.from_rgb(0, 204, 221),
                timestamp=now_kst
            )
            await core.send_v2(interaction.followup, embed=embed, file=file, ephemeral=True)

        else:
            # 봇 DB 전체 백업 (락 보호 스냅샷 + 워커 스레드 직렬화)
            def _dump_db_backup():
                with core._DATA_LOCK:
                    clean_db_local = copy.deepcopy(core.load_data())
                if isinstance(clean_db_local.get("settings"), dict) and "emote_cdn_signing_key" in clean_db_local["settings"]:
                    clean_db_local["settings"].pop("emote_cdn_signing_key", None)
                jb = json.dumps(clean_db_local, ensure_ascii=False, indent=2).encode("utf-8")
                return (
                    jb,
                    len(core.as_dict(clean_db_local.get("user_profiles"))),
                    len(core.as_dict(clean_db_local.get("ddays"))),
                    sum(len(core.as_dict(u)) for u in core.as_dict(clean_db_local.get("gacha_users")).values()),
                    len(clean_db_local.get("suggestions") or []),
                )

            json_bytes, prof_cnt, dday_cnt, gacha_cnt, sug_cnt = await asyncio.to_thread(_dump_db_backup)
            fp = io.BytesIO(json_bytes)
            filename = core.sanitize_attachment_filename(f"norosi_db_backup_{ts_str}.json")
            file = discord.File(fp, filename=filename)

            embed = discord.Embed(
                title="💾 전체 데이터베이스 백업 완료",
                description=(
                    "봇 데이터베이스를 JSON 파일로 추출했습니다.\n\n"
                    f"• **백업 생성 시각:** `{now_kst.strftime('%Y-%m-%d %H:%M:%S KST')}`\n"
                    f"• **유저 프로필 수:** `{prof_cnt}개`\n"
                    f"• **D-Day 일정 수:** `{dday_cnt}개`\n"
                    f"• **가챠 보유 유저:** `{gacha_cnt}명`\n"
                    f"• **접수된 건의 수:** `{sug_cnt}건`\n"
                    f"• **백업 파일 크기:** `{len(json_bytes) / 1024:.2f} KB`"
                ),
                color=discord.Color.green(),
                timestamp=now_kst
            )
            await core.send_v2(interaction.followup, embed=embed, file=file, ephemeral=True)

    # ==========================================
    # /모집: 프로세카 및 모든 게임 올인원 파티 모집 (직접 작성 모달 & 자유 입력)
    # ==========================================
    @app_commands.command(name="모집", description="프로세카 협력 라이브뿐 아니라 롤, 발로란트, 스팀 등 모든 게임의 파티/팀원을 모집합니다.")
    @app_commands.describe(
        게임="(선택) 모집할 게임 이름 (입력하지 않으면 직접 작성할 수 있는 모달 창이 열립니다)",
        인원수="(선택) 모집할 총 인원수 (방장 포함 2~20명, 기본: 5명)",
        목표="(선택) 파티 목표 (예: 즐겜, 랭크 승급, 이벤트 파밍 등 자유 작성)",
        방번호="(선택) 게임 룸 코드, 비밀번호, 또는 음성 채널 링크",
        시간="(선택) 출발 예정 시간 (예: 지금 바로, 10분 뒤, 22:00)",
        메모="(선택) 파티 조건이나 전할 말"
    )
    async def recruit_cmd(
        self,
        interaction: discord.Interaction,
        게임: Optional[str] = None,
        인원수: Optional[app_commands.Range[int, 2, 20]] = None,
        목표: Optional[str] = None,
        방번호: Optional[str] = None,
        시간: Optional[str] = None,
        메모: Optional[str] = None
    ):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 이 명령어는 디스코드 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return

        # 옵션 없이 /모집 만 실행한 경우 -> 직접 작성할 수 있는 팝업 창(Modal) 띄우기
        if not 게임:
            await core.safe_send_modal(interaction, RecruitModal())
            return

        # 슬래시 옵션에 직접 텍스트로 작성하여 실행한 경우
        cap = 인원수 if 인원수 is not None else 5
        g_goal = 목표.strip() if 목표 else "즐겜 / 친목"
        view = RecruitLobbyView(
            host=interaction.user,
            game=게임.strip(),
            capacity=cap,
            goal=g_goal,
            room_code=방번호.strip() if 방번호 else None,
            departure_time=시간.strip() if 시간 else None,
            memo=메모.strip() if 메모 else None
        )
        msg_obj = await core.safe_send_response(interaction, embed=view.build_embed(), view=view)
        try:
            view.message = msg_obj or await interaction.original_response()
        except Exception:
            pass


# ==========================================
# 실시간 날씨 새로고침 뷰
# ==========================================
class WeatherRefreshView(core.SafeView):
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_hero_cta = ("refresh_weather_btn",)
    def __init__(self, query: str, weather_info: dict, user: Optional[discord.User] = None):
        super().__init__(timeout=300)
        self.query = query
        self.w = weather_info
        self.user = user

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        embeds = getattr(msg, "embeds", None) or []
        if embeds:
            title = str(getattr(embeds[0], "title", "") or "")
            m = re.search(r"\[([^\[\]]+?)\]\s*실시간 기상", title)
            if m and m.group(1).strip():
                self.query = m.group(1).strip()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 날씨를 조회한 당사자만 새로고침할 수 있습니다.", ephemeral=True)
            return False
        return True

    def build_embed(self) -> discord.Embed:
        w = self.w or {}
        now_kst = datetime.datetime.now(core.KST)

        hourly_lines = []
        for h in w.get("hourly", []):
            hourly_lines.append(f"`{h.get('time', '-')}` {h.get('emoji', '☀️')} **{h.get('temp', 0.0):.1f}°C** (강수 `{h.get('pop', 0)}%`)")
        hourly_str = "  |  ".join(hourly_lines) if hourly_lines else "예보 데이터 갱신 중"

        embed = discord.Embed(
            title=f"{w.get('weather_emoji', '🌤️')} [{w.get('location', self.query or '서울')}] 실시간 기상 & 대기질 리포트",
            description=(
                f"📍 **관측 좌표:** `위도 {w.get('lat', '-')}, 경도 {w.get('lon', '-')}` · 🕒 **기준:** `{now_kst.strftime('%Y-%m-%d %H:%M KST')}`\n\n"
                f"### 🌡️ 현재 기온: **`{w.get('temp', 0.0):.1f}°C`** ({w.get('weather_desc', '맑음')})\n"
                f"• **체감 온도:** **`{w.get('feels_like', 0.0):.1f}°C`**  |  **오늘 최저/최고:** `{w.get('min_temp', 0.0):.1f}°C` / `{w.get('max_temp', 0.0):.1f}°C`\n"
                f"• **상대 습도:** `{w.get('humidity', 0)}%`  |  **풍속:** `{w.get('wind', 0)} km/h`  |  **기압:** `{w.get('pressure', 1013.0):.0f} hPa`"
            ),
            color=discord.Color.from_rgb(0, 204, 221),
            timestamp=now_kst
        )

        embed.add_field(
            name="☔ 강수 확률 & 자외선 & 일출/일몰",
            value=(
                f"• **오늘 최대 강수확률:** **`{w.get('pop_max', 0)}%`** (현재 강수량 `{w.get('precip', 0)}mm`)\n"
                f"• **자외선 지수(UV):** `{w.get('uv_max', 0.0):.1f}`  |  🌅 **일출/일몰:** `{w.get('sunrise', '-')}` / `{w.get('sunset', '-')}`"
            ),
            inline=False
        )

        embed.add_field(
            name="😷 실시간 미세먼지 & 대기질 (환경부 기준)",
            value=(
                f"• **미세먼지 (PM10):** {w.get('pm10_grade', '좋음')}\n"
                f"• **초미세먼지 (PM2.5):** {w.get('pm25_grade', '좋음')}"
            ),
            inline=False
        )

        embed.add_field(
            name="⏱️ 향후 시간대별 기온 & 강수 예보",
            value=hourly_str,
            inline=False
        )

        embed.add_field(
            name="📅 내일 날씨 미리보기 & 생활 가이드",
            value=(
                f"• **내일 예보:** {w.get('tmr_desc', '맑음')} (`{w.get('tmr_min', 0.0):.1f}°C ~ {w.get('tmr_max', 0.0):.1f}°C` · 강수확률 `{w.get('tmr_pop', 0)}%`)\n"
                f"• {w.get('umbrella_tip', '쾌적한 날씨입니다.')}\n"
                f"• **추천 옷차림:** {w.get('outfit_tip', '가벼운 외출복')}"
            ),
            inline=False
        )

        embed.set_footer(text="기상청(KMA) & ECMWF 실시간 연동")
        return embed

    @discord.ui.button(label="🔄 날씨 새로고침", style=discord.ButtonStyle.primary, row=0)
    async def refresh_weather_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        new_w, err = await asyncio.to_thread(core.fetch_accurate_weather_sync, self.query or "서울")
        if not err and new_w:
            self.w = new_w
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🌏 다른 지역 검색", style=discord.ButtonStyle.secondary, row=0)
    async def search_region_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, WeatherRegionSearchModal(self))


class WeatherRegionSearchModal(core.SafeModal, title="🌏 실시간 기상 & 미세먼지 지역 검색"):
    _modal_intro = "국내 시·군·구 또는 해외 주요 도시 이름을 입력하면 실시간 날씨와 미세먼지 카드를 보여드립니다."
    _modal_field_descriptions = {
        "region_input": "예: 서울 강남구, 부산 해운대, 제주, 도쿄, 오사카",
    }
    region_input = discord.ui.TextInput(
        label="조회할 도시·시·군·구·동 이름 입력",
        placeholder="예: 서울, 강남, 부산, 수원, 대전, 대구, 인천, 제주, 도쿄, 오사카",
        required=True,
        max_length=40,
    )

    def __init__(self, weather_view: WeatherRefreshView):
        super().__init__()
        self.weather_view = weather_view
        self.region_input.default = weather_view.query or "서울"

    async def on_submit(self, interaction: discord.Interaction):
        q = self.region_input.value.strip() or "서울"
        await core.safe_defer(interaction)
        new_w, err = await asyncio.to_thread(core.fetch_accurate_weather_sync, q)
        if err or not new_w:
            await interaction.followup.send(f"❌ **날씨 조회 실패:** {err}", ephemeral=True)
            return
        self.weather_view.query = q
        self.weather_view.w = new_w
        await core.safe_edit_response(interaction, embed=self.weather_view.build_embed(), view=self.weather_view)


# ==========================================
# 끝말잇기 모달 & 게임 뷰 (두음법칙 완벽 지원)
# ==========================================
class WordChainInputModal(core.SafeModal, title="✏️ 끝말잇기 단어 입력"):
    _modal_intro = "제시된 글자로 시작하는 2글자 이상 표준 국어 단어를 입력해 주세요. 두음법칙이 자동 적용됩니다."
    _modal_field_descriptions = {
        "word_input": "이미 사용한 단어나 한 글자 단어는 제출할 수 없습니다.",
    }
    def __init__(self, game_view: "WordChainGameView"):
        super().__init__()
        self.game_view = game_view
        valid_chars = core.get_dueum_chars((game_view.current_word or "세카이")[-1])
        char_hint = " 또는 ".join([f"'{c}'" for c in valid_chars])
        particle = core.josa(valid_chars[-1], "으로/로") if valid_chars else "로"
        self.word_input = discord.ui.TextInput(
            label=f"{char_hint}{particle} 시작하는 단어 입력 (2글자 이상)"[:45],
            placeholder="두음법칙 자동 적용! (예: 사과 -> 과일)",
            required=True,
            min_length=2,
            max_length=15,
        )
        self.add_item(self.word_input)

    async def on_submit(self, interaction: discord.Interaction):
        await self.game_view.process_turn(interaction, self.word_input.value.strip())


class WordChainGameView(core.SafeView):
    _v2_hero_cta = ("input_btn",)
    def __init__(self, host_user: discord.User, opponent: discord.Member | None, start_word: str = "세카이"):
        super().__init__(timeout=300)
        start_word = start_word or "세카이"
        self.host_user = host_user
        self.opponent = opponent  # None이면 세카이 AI 봇과 1:1 대결
        self.current_word = start_word
        self.used_words = {start_word}
        self.chain_history = [f"🏁 `{start_word}`"]
        self.turn_user = host_user
        self.rally_count = 0
        self.finished = False
        self.status_notice = ""

    def build_embed(self) -> discord.Embed:
        last_char = self.current_word[-1]
        valid_starts = core.get_dueum_chars(last_char)
        dueum_str = " 또는 ".join([f"**`{c}`**" for c in valid_starts])

        mode_str = f"⚔️ **{self.host_user.display_name}** vs **{self.opponent.display_name}**" if self.opponent else f"🤖 **{self.host_user.display_name}** vs **노로시 봇 (7랠리 돌파 시 +80💎 · 일 3회)**"
        recent_chain = " ➔ ".join(self.chain_history[-8:])
        notice_line = f"\n\n💡 **진행 상황:** {self.status_notice}" if self.status_notice else ""

        embed = discord.Embed(
            title="🔤 실시간 스피드 끝말잇기 배틀 (표준 두음법칙 적용)",
            description=(
                f"🎮 **대결 모드:** {mode_str}\n"
                f"🔥 **현재 랠리:** `{self.rally_count}회` 연속 성공\n\n"
                f"### 🎯 현재 제시어: **`{self.current_word}`**\n"
                f"👉 이어갈 첫 글자: {dueum_str} 시작 2글자 이상 단어\n\n"
                f"📜 **단어 체인 기록:**\n{recent_chain}"
                f"{notice_line}"
            ),
            color=discord.Color.gold() if self.finished else discord.Color.from_rgb(0, 204, 221),
            timestamp=datetime.datetime.now(core.KST)
        )
        turn_label = "게임 종료" if self.finished else f"현재 차례: {self.turn_user.display_name}"
        embed.set_footer(text=f"{turn_label} • 이미 사용한 단어는 재사용할 수 없습니다.")
        return embed

    async def process_turn(self, interaction: discord.Interaction, word: str):
        lock = self.get_action_lock()
        async with lock:
            if self.finished:
                await core.safe_send_response(interaction, content="ℹ️ 이미 종료된 게임입니다.", ephemeral=True)
                return

            if interaction.user.id != self.turn_user.id:
                await core.safe_send_response(interaction, content=f"⏳ 지금은 **{self.turn_user.display_name}**님의 차례입니다!", ephemeral=True)
                return

            clean_w = word.strip()
            if len(clean_w) < 2 or not all("가" <= ch <= "힣" for ch in clean_w):
                await core.safe_send_response(interaction, content="❌ **2글자 이상의 순수 한글 단어**만 입력할 수 있습니다!", ephemeral=True)
                return

            if not core.is_valid_word_chain_word(clean_w):
                await core.safe_send_response(
                    interaction,
                    content=f"❌ **`{clean_w}`** 단어는 사전에 등재되지 않은 단어입니다! (실제 표준 명사를 입력해 주세요)",
                    ephemeral=True
                )
                return

            valid_starts = core.get_dueum_chars(self.current_word[-1])
            if clean_w[0] not in valid_starts:
                dueum_hint = " 또는 ".join([f"'{c}'" for c in valid_starts])
                await core.safe_send_response(
                    interaction,
                    content=f"❌ `{self.current_word}` 다음에 이어질 **{dueum_hint}** 시작 단어를 입력해 주세요!",
                    ephemeral=True
                )
                return

            if clean_w in self.used_words:
                await core.safe_send_response(interaction, content=f"❌ **`{clean_w}`** 단어는 이번 게임에서 이미 사용된 단어입니다!", ephemeral=True)
                return

            await core.safe_defer(interaction)
            self.used_words.add(clean_w)
            self.current_word = clean_w
            self.rally_count += 1
            self.chain_history.append(f"👤 `{clean_w}`")

            def _grant_wordchain_crystals(uid: int, uname: str, amount: int) -> tuple[int, int, int, int]:
                """일일 끝말잇기 크리스탈 보상 지급 (1일 최대 3회 제한, 초과 시 게임은 계속 가능)"""
                today_s = core.get_today_str()
                daily_cap = 3
                with core._DATA_LOCK:
                    data = core.load_data()
                    prof = core.ensure_user_profile(data, str(uid), uname)
                    wc_log = prof.setdefault("wordchain_reward_log", {"date": today_s, "count": 0})
                    if not isinstance(wc_log, dict) or wc_log.get("date") != today_s:
                        wc_log = {"date": today_s, "count": 0}
                        prof["wordchain_reward_log"] = wc_log
                    used = int(wc_log.get("count", 0) or 0)
                    if used >= daily_cap:
                        return 0, int(prof.get("crystals", 0) or 0), used, daily_cap
                    wc_log["count"] = used + 1
                    prof["crystals"] = int(prof.get("crystals", 0) or 0) + amount
                    core.save_data(data)
                    return amount, int(prof["crystals"]), used + 1, daily_cap

            # 1) 봇과의 1:1 대결 모드
            if self.opponent is None:
                if self.rally_count >= 7:
                    self.finished = True
                    self.input_btn.disabled = True
                    self.surrender_btn.disabled = True
                    gained, new_bal, used_cnt, cap_cnt = await asyncio.to_thread(
                        _grant_wordchain_crystals, self.host_user.id, self.host_user.display_name, 80
                    )
                    rew_note = (
                        f"**`+{gained} 💎`** 지급 완료 (오늘 `{used_cnt}/{cap_cnt}회` · 보유: `{new_bal:,}💎`)"
                        if gained > 0
                        else f"오늘 끝말잇기 보상 한도(`{cap_cnt}회/일`) 도달 — 연습 승리로 기록되었습니다!"
                    )
                    self.status_notice = f"🎊 **축하합니다!** 7랠리를 모두 돌파하여 **{self.host_user.display_name}**님이 승리했습니다! ({rew_note})"
                    await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
                    return

                bot_word = core.pick_bot_word(clean_w[-1], self.used_words)
                if not bot_word:
                    self.finished = True
                    self.input_btn.disabled = True
                    self.surrender_btn.disabled = True
                    gained, new_bal, used_cnt, cap_cnt = await asyncio.to_thread(
                        _grant_wordchain_crystals, self.host_user.id, self.host_user.display_name, 80
                    )
                    rew_note = (
                        f"**`+{gained} 💎`** 지급 완료 (오늘 `{used_cnt}/{cap_cnt}회` · 보유: `{new_bal:,}💎`)"
                        if gained > 0
                        else f"오늘 보상 한도(`{cap_cnt}회/일`) 도달 — 완벽 승리로 기록!"
                    )
                    self.status_notice = f"🏆 봇이 `{clean_w[-1]}` 시작 단어를 찾지 못해 기권했습니다! **{self.host_user.display_name}**님 완벽 승리! ({rew_note})"
                    await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
                    return

                self.used_words.add(bot_word)
                self.current_word = bot_word
                self.chain_history.append(f"🤖 `{bot_word}`")
                self.status_notice = f"🤖 노로시 봇의 응수: **`{bot_word}`**! ({7 - self.rally_count}번 더 성공하면 승리 보너스 `+80💎`!)"
                await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
            else:
                # 2) 유저 간 1:1 턴제 대결 모드
                self.turn_user = self.opponent if self.turn_user.id == self.host_user.id else self.host_user
                self.status_notice = f"✅ `{clean_w}` 통과! 이제 {self.turn_user.mention}님이 이어갈 차례입니다!"
                await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="✏️ 단어 입력", style=discord.ButtonStyle.primary, row=0)
    async def input_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.finished:
            await core.safe_send_response(interaction, content="ℹ️ 이미 종료된 게임입니다.", ephemeral=True)
            return
        if interaction.user.id != self.turn_user.id:
            await core.safe_send_response(interaction, content=f"⏳ 지금은 **{self.turn_user.display_name}**님의 차례입니다!", ephemeral=True)
            return
        await core.safe_send_modal(interaction, WordChainInputModal(self))

    @discord.ui.button(label="🏳️ 기권", style=discord.ButtonStyle.danger, row=0)
    async def surrender_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.finished:
            await core.safe_send_response(interaction, "ℹ️ 이미 종료된 게임입니다.", ephemeral=True)
            return
        allowed_ids = {self.host_user.id}
        if self.opponent:
            allowed_ids.add(self.opponent.id)
        if interaction.user.id not in allowed_ids:
            await core.safe_send_response(interaction, content="❌ 대결 참가자만 기권할 수 있습니다.", ephemeral=True)
            return

        await core.safe_defer(interaction)
        async with self.get_action_lock():
            if self.finished:
                return
            self.finished = True
            self.input_btn.disabled = True
            self.surrender_btn.disabled = True

        if self.opponent:
            winner = self.opponent if interaction.user.id == self.host_user.id else self.host_user
            if self.rally_count >= 5:
                def _grant_surrender_bonus() -> tuple[int, int, int]:
                    today_s = core.get_today_str()
                    daily_cap = 3
                    with core._DATA_LOCK:
                        data = core.load_data()
                        prof = core.ensure_user_profile(data, str(winner.id), winner.display_name)
                        wc_log = prof.setdefault("wordchain_reward_log", {"date": today_s, "count": 0})
                        if not isinstance(wc_log, dict) or wc_log.get("date") != today_s:
                            wc_log = {"date": today_s, "count": 0}
                            prof["wordchain_reward_log"] = wc_log
                        used = int(wc_log.get("count", 0) or 0)
                        if used >= daily_cap:
                            return 0, used, daily_cap
                        wc_log["count"] = used + 1
                        prof["crystals"] = int(prof.get("crystals", 0) or 0) + 60
                        core.save_data(data)
                        return 60, used + 1, daily_cap

                gained, used_cnt, cap_cnt = await asyncio.to_thread(_grant_surrender_bonus)
                rew_txt = (
                    f"승리 보상 **`+{gained} 💎`** 지급 (오늘 `{used_cnt}/{cap_cnt}회`)"
                    if gained > 0
                    else f"오늘 끝말잇기 보상 한도(`{cap_cnt}회/일`) 도달"
                )
                self.status_notice = f"🏳️ **{interaction.user.display_name}**님이 기권하여 **{winner.display_name}**님이 승리했습니다! ({rew_txt})"
            else:
                self.status_notice = f"🏳️ **{interaction.user.display_name}**님이 기권하여 **{winner.display_name}**님이 승리했습니다! (5랠리 미만 기권으로 크리스탈 보상은 지급되지 않습니다)"
        else:
            self.status_notice = f"🏳️ **{interaction.user.display_name}**님이 아쉽게 기권하셨습니다. (총 `{self.rally_count}`랠리 달성)"

        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="⚙️ 맞춤 설정", style=discord.ButtonStyle.secondary, row=0)
    async def custom_setup_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, WordChainCustomSetupModal(self))


class WordChainCustomSetupModal(core.SafeModal, title="⚙️ 끝말잇기 맞춤 설정 (유저대결 / 시작단어)"):
    _modal_intro = '끝말잇기 대결 상대 유저와 첫 시작 단어를 직접 지정합니다.'
    _modal_field_descriptions = {
        'opp_select': '대결할 상대 멤버를 선택하세요. 비우면 AI/자유 대결입니다.',
        'word_input': '게임을 시작할 첫 단어를 입력하세요. (선택)',
    }
    def __init__(self, game_view: Optional[WordChainGameView] = None):
        super().__init__()
        self.game_view = game_view
        self.opp_select = discord.ui.UserSelect(
            required=False,
            max_values=1,
            placeholder="비워두면 세카이 AI 봇과 1:1 대결",
        )
        self.word_input = discord.ui.TextInput(
            placeholder="예: 세카이, 별자리, 음악 (비워두면 랜덤 제시)",
            required=False,
            max_length=15,
        )
        self.add_item(discord.ui.Label(text="대결할 상대 멤버 (선택)", component=self.opp_select))
        self.add_item(discord.ui.Label(text="첫 시작 단어 (2글자 이상 한글 표준 명사)", component=self.word_input))

    async def on_submit(self, interaction: discord.Interaction):
        sel_users = list(self.opp_select.values or [])
        w_raw = (self.word_input.value or "").strip()

        target_member = None
        if sel_users and interaction.guild:
            u_obj = sel_users[0]
            target_member = u_obj if isinstance(u_obj, discord.Member) else interaction.guild.get_member(int(u_obj.id))
            if target_member is None:
                await core.safe_send_response(interaction, "❌ 서버에서 선택한 멤버를 찾을 수 없습니다.", ephemeral=True)
                return
            if getattr(target_member, "bot", False):
                await core.safe_send_response(interaction, "❌ 봇 계정은 상대로 선택할 수 없습니다. (비워두면 세카이 AI 봇과 대결합니다)", ephemeral=True)
                return
            if target_member.id == interaction.user.id:
                await core.safe_send_response(interaction, "❌ 자기 자신과는 대결할 수 없습니다! (비워두면 AI 봇과 대결합니다)", ephemeral=True)
                return

        if w_raw:
            if len(w_raw) < 2 or not all("가" <= ch <= "힣" for ch in w_raw):
                await core.safe_send_response(interaction, "❌ 시작 단어는 **2글자 이상의 순수 한글 단어**여야 합니다.", ephemeral=True)
                return
            if not core.is_valid_word_chain_word(w_raw):
                await core.safe_send_response(interaction, f"❌ **`{w_raw}`** 단어는 사전에 등재되지 않은 단어입니다.", ephemeral=True)
                return
            start_w = w_raw
        else:
            start_w = random.choice(["세카이", "음악", "별자리", "피아노", "출석", "콘서트", "하늘", "무지개", "기차", "바다"])

        gv = self.game_view
        can_replace = (
            gv is None
            or gv.finished
            or (gv.host_user and gv.host_user.id == interaction.user.id and gv.rally_count == 0)
        )
        new_view = WordChainGameView(interaction.user, target_member, start_w)
        if can_replace:
            await core.safe_defer(interaction)
            await core.safe_edit_response(interaction, embed=new_view.build_embed(), view=new_view)
        else:
            await core.safe_send_response(interaction, embed=new_view.build_embed(), view=new_view)


# ==========================================
# 러시안룰렛 6연발 생존 게임 뷰
# ==========================================
ROULETTE_PENALTIES = [
    "🎭 다음 채팅 3줄을 오시 캐릭터 말투로 작성하기!",
    "🍜 오늘 가장 먼저 인사하는 서버원에게 따뜻한 칭찬 한마디 건네기!",
    "🎵 지금 듣고 있는 노래나 최애곡 하나를 채팅방에 공유하기!",
    "🌟 디데이 전광판이나 오늘 목표 1개 달성 인증하기!",
    "💬 프로필 상태메시지를 10분 동안 '러시안룰렛 당첨자💥'로 바꾸기!"
]


class RussianRouletteView(core.SafeView):
    _v2_hero_cta = ("pull_trigger_btn",)
    def __init__(self, host_user: discord.User, bullets: int = 1, bet_crystals: int = 0):
        super().__init__(timeout=300)
        self.host_user = host_user
        self.bullets = max(1, min(5, int(bullets or 1)))
        self.bet_crystals = 0
        self.chambers = [True] * self.bullets + [False] * (6 - self.bullets)
        random.shuffle(self.chambers)
        self.current_idx = 0
        self.survivor_streak = 0
        self.last_survivor_user: Optional[discord.User] = None
        self.pot_crystals = 0
        self.participants = []
        self.finished = False
        self._lock = asyncio.Lock()
        self.last_log = "🔫 6연발 실린더가 회전하며 장전되었습니다. 누구나 돌아가며 방아쇠를 당겨보세요! (무료 벌칙 서바이벌)"

    def _cylinder_visual(self) -> str:
        icons = []
        for i in range(6):
            if i < self.current_idx:
                icons.append("💨")
            elif i == self.current_idx and self.finished and self.chambers[i]:
                icons.append("💥")
            else:
                icons.append("⚪")
        return " [ " + " · ".join(icons) + " ] "

    def build_embed(self) -> discord.Embed:
        rem_slots = 6 - self.current_idx
        danger_pct = round((self.bullets / max(1, rem_slots)) * 100, 1) if not self.finished else 0.0

        embed = discord.Embed(
            title="🔫 노로시 러시안룰렛",
            description=(
                f"🎯 **장전 탄환:** `6발 중 {self.bullets}발` (현재 격발 확률: **`{danger_pct}%`**)\n"
                f"🔥 **연속 생존 기록:** **`{self.survivor_streak}연속 생존`** · **참가자:** `{len(self.participants)}명`\n\n"
                f"### 🔄 실린더 상태: `{self._cylinder_visual()}`\n\n"
                f"📢 **상황 중계:**\n> {self.last_log}"
            ),
            color=discord.Color.red() if self.finished else discord.Color.from_rgb(0, 204, 221),
            timestamp=datetime.datetime.now(core.KST)
        )
        embed.set_footer(text=f"개설자: {self.host_user.display_name}")
        return embed

    @discord.ui.button(label="🔫 방아쇠 당기기", style=discord.ButtonStyle.danger, row=0)
    async def pull_trigger_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.finished:
            await core.safe_send_response(interaction, content="ℹ️ 이미 종료된 게임입니다.", ephemeral=True)
            return

        await core.safe_defer(interaction)
        async with self._lock:
            if self.finished:
                return
            is_bullet = self.chambers[self.current_idx]

            if is_bullet:
                self.finished = True
                self.last_survivor_user = None
                self.pull_trigger_btn.disabled = True
                self.spin_btn.disabled = True
                penalty = random.choice(ROULETTE_PENALTIES)
                self.last_log = (
                    f"💥 **빵야!! ({self.current_idx + 1}번째 약실 격발!)**\n"
                    f"> 😱 당첨자: {interaction.user.mention}님이 당첨되었습니다!\n"
                    f"> 🎲 **오늘의 미니 벌칙:** `{penalty}`"
                )
            else:
                self.current_idx += 1
                self.survivor_streak += 1
                self.last_survivor_user = interaction.user
                if interaction.user.display_name not in self.participants:
                    self.participants.append(interaction.user.display_name)

                rem_slots = 6 - self.current_idx
                if rem_slots <= self.bullets:
                    self.finished = True
                    self.pull_trigger_btn.disabled = True
                    self.spin_btn.disabled = True
                    self.last_log = (
                        f"💨 **찰칵! ({self.current_idx}번째 약실 생존!)**\n"
                        f"🎊 **퍼펙트 서바이벌!** 빈 약실을 모두 찾아내어 {interaction.user.mention}님과 참가자 전원이 무사히 생존했습니다!"
                    )
                else:
                    self.last_log = (
                        f"💨 **찰칵! ({self.current_idx}번째 약실은 빈 약실이었습니다!)**\n"
                        f"> 😮‍💨 {interaction.user.mention}님 생존 성공! (현재 `{self.survivor_streak}연속` 생존 중)"
                    )
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🔄 실린더 돌리기", style=discord.ButtonStyle.secondary, row=0)
    async def spin_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.finished:
            await core.safe_send_response(interaction, content="ℹ️ 이미 종료된 게임입니다.", ephemeral=True)
            return
        await core.safe_defer(interaction)
        async with self._lock:
            if self.finished:
                return
            random.shuffle(self.chambers)
            self.current_idx = 0
            self.survivor_streak = 0
            self.last_survivor_user = None
            self.spin_btn.disabled = True
            self.last_log = f"🔄 {interaction.user.mention}님이 리볼버 실린더를 힘껏 돌려 약실 위치를 다시 섞었습니다!"
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="⚙️ 탄환 수 변경", style=discord.ButtonStyle.secondary, row=0)
    async def custom_roulette_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, RouletteCustomSetupModal(self))


class RouletteCustomSetupModal(core.SafeModal, title="🔫 러시안룰렛 탄환 수 설정"):
    _modal_intro = '러시안룰렛 실탄 수를 선택해 긴장감 있는 게임을 시작합니다.'
    _modal_field_descriptions = {
        'bullets_radio': '약실(6칸)에 장전할 탄환 개수를 선택하세요.',
    }
    def __init__(self, parent_view: Optional[RussianRouletteView] = None):
        super().__init__()
        self.parent_view = parent_view
        self.bullets_radio = discord.ui.RadioGroup(
            required=True,
            options=[
                discord.RadioGroupOption(label="1발 (생존율 83.3%)", value="1", default=True),
                discord.RadioGroupOption(label="2발 (생존율 66.7%)", value="2"),
                discord.RadioGroupOption(label="3발 (생존율 50.0%)", value="3"),
                discord.RadioGroupOption(label="4발 (생존율 33.3%)", value="4"),
                discord.RadioGroupOption(label="5발 (생존율 16.7%)", value="5"),
            ],
        )
        self.add_item(discord.ui.Label(text="장전할 탄환 개수", component=self.bullets_radio))

    async def on_submit(self, interaction: discord.Interaction):
        try:
            b_cnt = max(1, min(5, int(self.bullets_radio.value or 1)))
        except (TypeError, ValueError):
            await core.safe_send_response(interaction, "❌ 탄환 수(1~5)는 숫자로만 선택해 주세요.", ephemeral=True)
            return

        await core.safe_defer(interaction)
        new_view = RussianRouletteView(interaction.user, bullets=b_cnt, bet_crystals=0)
        pv = self.parent_view
        can_replace = pv is None or pv.finished or pv.current_idx == 0
        if can_replace:
            await core.safe_edit_response(interaction, embed=new_view.build_embed(), view=new_view)
        else:
            await core.send_v2(interaction.followup, embed=new_view.build_embed(), view=new_view)


# ==========================================
# /건의 관련 약관 · 연락처 검증 · 모달 & 뷰
# ==========================================
SUGGESTION_CATEGORIES: dict[str, dict[str, str]] = {
    "bug": {"label": "버그 제보", "emoji": "🐛", "desc": "오류·오작동·버튼/명령어 문제 신고"},
    "feature": {"label": "기능 제안", "emoji": "💡", "desc": "새로운 기능·콘텐츠·배너 아이디어"},
    "ux": {"label": "UI·편의성 개선", "emoji": "🎨", "desc": "화면 구성·문구·조작감 개선 의견"},
    "other": {"label": "기타 문의·피드백", "emoji": "💬", "desc": "운영 관련 기타 의견 및 문의"},
}

_SUGGESTION_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,24}$")
_SUGGESTION_DM_KEYWORDS = {"dm", "디엠", "봇디엠", "봇 dm", "디엠수신", "디엠으로", "dm수신", "dm으로"}

SUGGESTION_TERMS_SUMMARY = (
    "📜 **[norosi 건의 및 피드백 처리 이용약관]**\n"
    "1. **수집 및 이용 목적**: 서비스 품질 향상, 버그 해결, 신규 기능 검토 및 **건의 답변 회신**\n"
    "2. **수집 항목 및 회신 수단**:\n"
    "   • **익명 건의**: 건의 번호, 분류, 제목, 내용, **회신용 본인 이메일(필수)**, 접수 일시 (*유저 ID·닉네임 미수집*)\n"
    "   • **계정 공개**: 건의 번호, 분류, 제목, 내용, **회신용 본인 이메일**(또는 `DM` 선택 시 봇 DM 수신 허용 필요), 유저 ID·닉네임, 접수 일시\n"
    "3. **답장 수신 안내**: 본인 이메일을 적지 않는 경우(`DM` 입력) **봇의 다이렉트 메시지(DM)를 받을 수 있어야** 답장을 드릴 수 있습니다.\n"
    "4. **금지 행위 · 보관**: 모욕·비방, 허위사실, 스팸 반복 전송 시 이용이 제한될 수 있으며 접수일로부터 **6개월** 보관 후 파기됩니다."
)


def _validate_suggestion_contact(
    raw_contact: Optional[str],
    *,
    is_anonymous: bool,
) -> tuple[bool, str, str, str]:
    """
    건의 회신용 이메일(필수) 또는 계정 공개 건의 시 'DM' 키워드를 검증합니다.
    반환값: (유효여부, reply_method['email'|'dm'], normalized_email, 오류메시지)
    """
    raw = str(raw_contact or "").strip()
    if _SUGGESTION_EMAIL_RE.match(raw) and len(raw) <= 120:
        return True, "email", raw, ""
    if raw.lower() in _SUGGESTION_DM_KEYWORDS:
        if is_anonymous:
            return (
                False,
                "",
                "",
                "❌ **본인 이메일 주소를 입력해 주세요.**\n"
                "• **익명 건의**는 디스코드 ID를 저장하지 않으므로 **봇 DM으로 답장을 보낼 수 없습니다.**\n"
                "• 답장을 받으시려면 **본인 이메일 주소**를 입력하시거나, 이메일 대신 봇 DM 답장을 원하시면 **📢 계정 공개 건의**를 선택해 주세요. *(봇 DM 수신 허용 필수)*",
            )
        return True, "dm", "", ""
    if is_anonymous:
        return (
            False,
            "",
            "",
            "❌ **올바른 본인 이메일 주소(`example@email.com`)를 입력해 주세요.**\n"
            "• 익명 건의는 디스코드 ID를 수집하지 않아 봇 DM 답장이 불가하며, 회신을 위해 **본인 이메일 작성**이 필수입니다.",
        )
    return (
        False,
        "",
        "",
        "❌ **올바른 본인 이메일 주소(`example@email.com`)를 입력해 주세요.**\n"
        "• 이메일 작성이 어려운 경우 `DM` 또는 `디엠`을 입력할 수 있으며, 이 경우 **봇의 DM을 받을 수 있도록 설정되어 있어야 답장을 받으실 수 있습니다.**",
    )


def _check_and_consume_suggestion_rate(
    uid_int: int,
    display_name: str = "",
    *,
    consume: bool = False,
) -> tuple[bool, str]:
    """건의사항 도배 방지(3분 쿨타임 · 일일 최대 5건) 확인 및 선택적 차감."""
    now_kst = datetime.datetime.now(core.KST)
    today_prefix = now_kst.strftime("%Y-%m-%d")
    now_ts = time.time()
    is_owner = bool(core.BOT_OWNER_ID and uid_int == int(core.BOT_OWNER_ID))

    with core._DATA_LOCK:
        d = core.load_data() if consume else core.get_cached_data_ro()
        u_prof = (
            core.ensure_user_profile(d, str(uid_int), display_name or f"User({uid_int})")
            if consume
            else core.safe_get_dict(d, "user_profiles", str(uid_int))
        )
        if not is_owner:
            last_sugg_ts = float(u_prof.get("last_suggestion_ts", 0) or 0)
            if now_ts - last_sugg_ts < 180:
                rem_sec = max(1, int(180 - (now_ts - last_sugg_ts)))
                return False, f"⏳ 건의사항 도배 방지를 위해 **`{rem_sec}초`** 후에 다시 제출할 수 있습니다."
            if u_prof.get("last_suggestion_date") == today_prefix and int(u_prof.get("daily_suggestion_count", 0) or 0) >= 5:
                return False, "⚠️ 건의사항은 하루 최대 **5건**까지만 접수할 수 있습니다. 추가 문의는 공식 서포트 서버(`/초대`)를 이용해 주세요."

        if consume:
            u_prof["last_suggestion_ts"] = now_ts
            if u_prof.get("last_suggestion_date") == today_prefix:
                u_prof["daily_suggestion_count"] = int(u_prof.get("daily_suggestion_count", 0) or 0) + 1
            else:
                u_prof["last_suggestion_date"] = today_prefix
                u_prof["daily_suggestion_count"] = 1
            core.save_data(d)
    return True, ""


class SuggestionOwnerReplyModal(core.SafeModal):
    _modal_intro = "작성한 답변은 건의자 개인 DM으로 깔끔한 안내 카드 형태로 전달됩니다."
    _modal_field_descriptions = {
        "reply_body": "이용자가 이해하기 쉽게 처리 결과나 안내 사항을 적어 주세요.",
    }
    def __init__(self, reply_view: "SuggestionOwnerReplyView"):
        super().__init__(title=f"💬 건의 답변 전송 ({reply_view.sugg_id})"[:45])
        self.reply_view = reply_view
        self.reply_body = discord.ui.TextInput(
            label="답변 내용 (유저 봇 DM으로 전송됩니다)",
            style=discord.TextStyle.paragraph,
            placeholder="건의해 주신 이용자에게 보낼 답변 내용을 작성해 주세요.",
            min_length=2,
            max_length=1500,
            required=True,
        )
        self.add_item(self.reply_body)

    async def on_submit(self, interaction: discord.Interaction):
        if not await core.is_bot_owner_interaction(interaction):
            await core.safe_send_response(interaction, "⛔ 봇 주인만 답장을 보낼 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        uid = int(self.reply_view.target_user_id or 0)
        if not uid:
            await interaction.followup.send("❌ 익명 건의이거나 대상 유저 ID를 복원할 수 없어 봇 DM으로 답장할 수 없습니다.", ephemeral=True)
            return
        client = interaction.client
        target_user = client.get_user(uid)
        if target_user is None:
            try:
                target_user = await client.fetch_user(uid)
            except Exception:
                target_user = None
        if target_user is None:
            await interaction.followup.send(f"❌ 대상 유저(`{uid}`)를 찾을 수 없습니다.", ephemeral=True)
            return

        now_kst = datetime.datetime.now(core.KST)
        reply_txt = str(self.reply_body.value or "").strip()[:1500]
        reply_emb = discord.Embed(
            title=f"📬 [norosi 건의 답변 도착] {self.reply_view.sugg_id}",
            description=(
                f"• **원래 건의 제목:** `{self.reply_view.sugg_title or '건의사항'}`\n\n"
                f"**개발진 답변:**\n{reply_txt}"
            )[:4096],
            color=0x10B981,
            timestamp=now_kst,
        )
        reply_emb.set_footer(text="추가 문의는 /건의 또는 공식 서포트 서버(/초대)를 이용해 주세요.")
        try:
            await core.send_v2(target_user, embed=reply_emb)
        except discord.Forbidden:
            email_hint = f"\n• **작성된 회신 이메일:** `{self.reply_view.reply_email}`" if self.reply_view.reply_email else ""
            await interaction.followup.send(
                f"❌ **{getattr(target_user, 'display_name', uid)}**님이 봇 DM 수신을 차단(또는 서버 DM 비허용)하여 DM 발송에 실패했습니다.{email_hint}",
                ephemeral=True,
            )
            return
        except Exception as e:
            await interaction.followup.send(core.format_user_error(e, action="️ DM 답장 전송"), ephemeral=True)
            return

        s_id = self.reply_view.sugg_id

        def _mark_replied():
            with core._DATA_LOCK:
                d = core.load_data()
                for item in (d.get("suggestions") or []):
                    if isinstance(item, dict) and str(item.get("id", "")) == s_id:
                        item["status"] = "답변 완료"
                        item["replied_at"] = now_kst.strftime("%Y-%m-%d %H:%M:%S KST")
                        break
                core.save_data(d)

        if s_id:
            await asyncio.to_thread(_mark_replied)

        await interaction.followup.send(
            f"✅ **{getattr(target_user, 'display_name', uid)}** (`{uid}`)님에게 `{s_id}` 건의 답변을 봇 DM으로 전송했습니다!",
            ephemeral=True,
        )


class SuggestionOwnerReplyView(core.SafeView):
    """봇 주인에게 전달된 건의 알림 DM에서 즉시 답장을 보낼 수 있는 영구 뷰"""

    def __init__(
        self,
        sugg_id: str = "",
        target_user_id: int = 0,
        sugg_title: str = "",
        reply_email: str = "",
    ):
        super().__init__(timeout=None)
        self.sugg_id = str(sugg_id or "")
        self.target_user_id = int(target_user_id or 0)
        self.sugg_title = str(sugg_title or "")
        self.reply_email = str(reply_email or "")

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        embeds = getattr(msg, "embeds", None) or []
        if not embeds:
            return
        emb = embeds[0]
        title = str(getattr(emb, "title", "") or "")
        m_id = re.search(r"(SUGG-[\w-]+)", title)
        if m_id:
            self.sugg_id = m_id.group(1)
        desc = str(getattr(emb, "description", "") or "")
        m_t = re.search(r"\*\*제목:\*\*\s*(.+)", desc)
        if m_t:
            self.sugg_title = m_t.group(1).strip()[:100]
        for fld in (getattr(emb, "fields", None) or []):
            fname = str(getattr(fld, "name", "") or "")
            fval = str(getattr(fld, "value", "") or "")
            if "보낸 사람" in fname:
                mu = re.search(r"`(\d{15,22})`", fval)
                if mu:
                    self.target_user_id = int(mu.group(1))
            elif "회신" in fname:
                me = re.search(r"`([^`\s]+@[^`\s]+)`", fval)
                if me:
                    self.reply_email = me.group(1)

    @discord.ui.button(label="봇 DM으로 답장 보내기", style=discord.ButtonStyle.primary, emoji="💬", row=0, custom_id="norosi:SuggestionOwnerReplyView:reply")
    async def reply_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await core.is_bot_owner_interaction(interaction):
            await core.safe_send_response(interaction, "⛔ 봇 주인만 답장을 보낼 수 있습니다.", ephemeral=True)
            return
        if not self.target_user_id:
            await core.safe_send_response(
                interaction,
                "ℹ️ 익명 건의이거나 유저 ID가 없어 봇 DM으로 답장할 수 없습니다. 작성된 회신 이메일로 답변해 주세요.",
                ephemeral=True,
            )
            return
        await core.safe_send_modal(interaction, SuggestionOwnerReplyModal(self))


async def save_and_notify_suggestion(
    bot,
    user: discord.User | discord.Member,
    guild: discord.Guild,
    title: str,
    content: str,
    is_anonymous: bool,
    attachment_url: str = None,
    attachment_name: str = None,
    category: str = "other",
    reply_email: str = "",
    reply_method: str = "email",
) -> dict:
    now_kst = datetime.datetime.now(core.KST)
    cat_key = category if category in SUGGESTION_CATEGORIES else "other"
    cat_meta = SUGGESTION_CATEGORIES[cat_key]
    clean_email = (reply_email or "").strip()[:120] or None
    eff_reply_method = "dm" if (reply_method == "dm" and not is_anonymous and not clean_email) else "email"

    def _save_suggestion_atomic() -> tuple[str, dict]:
        with core._DATA_LOCK:
            data = core.load_data()
            suggestions = data.setdefault("suggestions", [])
            sugg_id = f"SUGG-{now_kst.strftime('%Y%m%d')}-{len(suggestions) + 1:04d}"
            entry = {
                "id": sugg_id,
                "category": cat_key,
                "is_anonymous": is_anonymous,
                "user_id": 0 if is_anonymous else user.id,
                "user_name": "익명의 세카이 멤버" if is_anonymous else user.display_name,
                "guild_id": guild.id if guild else 0,
                "guild_name": guild.name if guild else "개인 DM",
                "title": title.strip()[:100],
                "content": content.strip()[:1500],
                "reply_email": clean_email,
                "reply_method": eff_reply_method,
                "attachment_url": (attachment_url or "").strip() or None,
                "attachment_name": (attachment_name or "첨부 파일").strip(),
                "created_at": now_kst.strftime("%Y-%m-%d %H:%M:%S KST"),
                "status": "접수 완료",
            }
            suggestions.append(entry)
            core.save_data(data)
            return sugg_id, entry

    sugg_id, entry = await asyncio.to_thread(_save_suggestion_atomic)

    # 봇 개발자(BOT_OWNER_ID)에게 DM 알림 전송 시도
    if core.BOT_OWNER_ID:
        try:
            owner = bot.get_user(core.BOT_OWNER_ID)
            if not owner:
                owner = await bot.fetch_user(core.BOT_OWNER_ID)
            if owner:
                owner_embed = discord.Embed(
                    title=f"📬 [새로운 건의사항 도착] {sugg_id}",
                    description=f"**분류:** {cat_meta['emoji']} {cat_meta['label']}\n**제목:** {entry['title']}\n\n**내용:**\n```{entry['content']}```",
                    color=discord.Color.from_rgb(0, 204, 221),
                    timestamp=now_kst,
                )
                owner_embed.add_field(
                    name="보낸 사람",
                    value="🔒 익명 (비공개 보호)" if is_anonymous else f"👤 {user.mention} (`{user.id}`)",
                    inline=True,
                )
                owner_embed.add_field(name="접수 서버", value=f"🏰 {entry['guild_name']}", inline=True)
                owner_embed.add_field(name="접수 일시", value=f"🕒 `{entry['created_at']}`", inline=True)
                contact_val = (
                    f"📧 `{clean_email}`"
                    if clean_email
                    else "💬 봇 DM 회신 요청 (유저 DM 수신 허용 필요)"
                )
                owner_embed.add_field(name="회신 연락처", value=contact_val, inline=False)

                if entry.get("attachment_url"):
                    owner_embed.add_field(
                        name="📎 첨부 미디어 파일",
                        value=f"[{entry['attachment_name']}]({entry['attachment_url']})",
                        inline=False,
                    )
                    url_lower = entry["attachment_url"].lower()
                    if any(ext in url_lower for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif")):
                        owner_embed.set_image(url=entry["attachment_url"])

                reply_view = (
                    SuggestionOwnerReplyView(
                        sugg_id=sugg_id,
                        target_user_id=user.id,
                        sugg_title=entry["title"],
                        reply_email=clean_email or "",
                    )
                    if (not is_anonymous and getattr(user, "id", 0))
                    else None
                )
                await core.send_v2(owner, embed=owner_embed, view=reply_view)
        except Exception as e:
            print(f"ℹ️ 봇 소유자 건의 알림 DM 전송 생략: {e}", flush=True)

    return entry


def build_suggestion_result_embed(entry: dict) -> discord.Embed:
    is_anon = entry["is_anonymous"]
    cat_meta = SUGGESTION_CATEGORIES.get(str(entry.get("category") or "other"), SUGGESTION_CATEGORIES["other"])
    reply_email = entry.get("reply_email")
    if reply_email:
        contact_line = f"📧 **회신 이메일:** `{reply_email}` *(필요 시 이메일 또는 봇 DM으로 회신됩니다)*"
    else:
        contact_line = "💬 **회신 수단:** 봇 DM 회신 — ⚠️ **봇의 DM을 받을 수 있어야 답장을 받으실 수 있습니다!**"

    embed = discord.Embed(
        title=f"✅ 건의사항이 접수되었습니다. ({entry['id']})",
        description=(
            f"🗂️ **건의 분류:** {cat_meta['emoji']} `{cat_meta['label']}`\n"
            f"📌 **건의 제목:** `{entry['title']}`\n"
            f"🔒 **공개 유형:** {'🔒 익명 건의 (정보 비공개)' if is_anon else '📢 계정 공개 건의'}\n"
            f"{contact_line}\n"
            f"🕒 **접수 시각:** `{entry['created_at']}`\n\n"
            f"**접수된 내용 요약:**\n> {entry['content'][:250]}{'...' if len(entry['content']) > 250 else ''}\n\n"
            f"{SUGGESTION_TERMS_SUMMARY}"
        ),
        color=discord.Color.green(),
        timestamp=datetime.datetime.now(core.KST),
    )

    if entry.get("attachment_url"):
        embed.add_field(
            name="📎 첨부 미디어",
            value=f"[{entry['attachment_name']}]({entry['attachment_url']})",
            inline=False,
        )
        url_lower = entry["attachment_url"].lower()
        if any(ext in url_lower for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif")):
            embed.set_image(url=entry["attachment_url"])

    return embed


class SuggestionResultV2View(core.SafeLayoutView):
    """Discord Components V2 건의 접수 영수증 카드"""

    def __init__(self, entry: Optional[dict[str, Any]] = None):
        rec = entry if isinstance(entry, dict) else {}
        cat_key = str(rec.get("category") or "feature")
        cat_meta = SUGGESTION_CATEGORIES.get(cat_key, SUGGESTION_CATEGORIES["feature"])
        mode_lbl = "익명" if rec.get("is_anonymous", True) else "계정 공개"
        reply_method = rec.get("reply_method") or ("dm" if not rec.get("is_anonymous", True) and not rec.get("reply_email") else "email")
        reply_txt = "봇 개인 DM" if reply_method == "dm" else f"이메일 (`{rec.get('reply_email') or '-'}`)"
        sugg_id = rec.get("id") or "-"
        sugg_title = str(rec.get("title") or "건의")[:100]
        sugg_body = str(rec.get("content") or "-")[:1000]

        summary_md = f"**내용 요약**\n>>> {sugg_body}"
        items: List[discord.ui.Item] = [
            discord.ui.TextDisplay(
                f"## {cat_meta.get('emoji', '📝')} 건의 접수 완료 — {sugg_title}\n"
                f"• **접수 번호:** `{sugg_id}`\n"
                f"• **유형 · 공개:** {cat_meta.get('label', '건의')} · `{mode_lbl}`\n"
                f"• **회신 방식:** {reply_txt}"
            ),
            discord.ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small),
            discord.ui.TextDisplay(summary_md),
        ]
        sugg_coll_rules: List[dict] = []
        if len(sugg_body) >= 320 or sugg_body.count("\n") >= 7:
            sugg_coll_rules.append({
                "match_content": summary_md,
                "items": [{
                    "label": "📝 건의 내용 요약",
                    "description": core.summarize_v2_collapsible_description(sugg_body, max_len=80),
                    "expanded": False,
                    "components": [{"type": 10, "content": summary_md}],
                }],
            })
        media_url = rec.get("attachment_url")
        att_name = str(rec.get("attachment_name") or "첨부 파일")
        if isinstance(media_url, str) and media_url.startswith("https://"):
            from urllib.parse import urlparse
            url_path = urlparse(media_url).path.lower()
            media_exts = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".mov", ".webm")
            if url_path.endswith(media_exts) or att_name.lower().endswith(media_exts):
                items.append(discord.ui.MediaGallery(discord.MediaGalleryItem(media_url)))
            else:
                items.append(discord.ui.TextDisplay(f"📎 **첨부 파일:** [{att_name}]({media_url})"))
        items.append(discord.ui.TextDisplay("-# 운영진이 확인 후 안내해 드릴게요. 소중한 의견 감사합니다!"))

        super().__init__(timeout=None)
        if sugg_coll_rules:
            self._v2_layout_collapsibles = sugg_coll_rules
        self.add_item(discord.ui.Container(*items, accent_color=0x38BDF8))


class SuggestionSubmitModal(core.SafeModal):
    _modal_intro = '건의사항이나 버그 제보를 작성해 개발팀에 안전하게 전달합니다.'
    _modal_field_descriptions = {
        'sugg_title': '건의 또는 버그 제보의 핵심 제목을 입력하세요.',
        'sugg_email': '답변이 필요한 경우 연락처를 입력하세요. (선택)',
        'sugg_content': '재현 방법이나 개선 아이디어를 자세히 작성해 주세요.',
        'sugg_file_upload': '스크린샷이나 로그 파일을 첨부할 수 있습니다. (선택)',
        'sugg_media_url': '참고 이미지 또는 영상 URL을 입력할 수 있습니다. (선택)',
    }
    def __init__(
        self,
        bot,
        is_anonymous: bool = True,
        initial_title: str = "",
        initial_content: str = "",
        initial_email: str = "",
        category: str = "feature",
        attachment_url: str = None,
        attachment_name: str = None,
    ):
        self.category = category if category in SUGGESTION_CATEGORIES else "feature"
        cat_meta = SUGGESTION_CATEGORIES[self.category]
        mode_str = "익명" if is_anonymous else "계정 공개"
        super().__init__(title=f"📝 {cat_meta['label']} ({mode_str})"[:45])
        self.bot = bot
        self.is_anonymous = is_anonymous
        self.attachment_url = attachment_url
        self.attachment_name = attachment_name

        self.sugg_title = discord.ui.TextInput(
            placeholder="예: 음악 추천 기능에 J-POP / 보컬로이드 태그 추가",
            default=(initial_title or "")[:80],
            min_length=2,
            max_length=80,
            required=True,
        )
        if is_anonymous:
            email_label = "회신받을 본인 이메일 (필수)"
            email_desc = "익명 건의는 이메일을 적어야 답장을 받을 수 있어요"
            email_ph = "예: name@email.com"
        else:
            email_label = "회신받을 이메일 · DM 시 'DM' (필수)"
            email_desc = "메일 주소 또는 'DM' 입력 (봇 DM 수신 허용 필수)"
            email_ph = "예: name@email.com 또는 DM"
        self.sugg_email = discord.ui.TextInput(
            placeholder=email_ph,
            default=(initial_email or "")[:120],
            min_length=2,
            max_length=120,
            required=True,
        )
        self.sugg_content = discord.ui.TextInput(
            style=discord.TextStyle.paragraph,
            placeholder="건의 사항이나 버그 내용을 입력해 주세요.",
            default=(initial_content or "")[:1500],
            min_length=5,
            max_length=1500,
            required=True,
        )
        self.sugg_file_upload = discord.ui.FileUpload(
            required=False,
            max_values=1,
        )
        self.sugg_media_url = discord.ui.TextInput(
            placeholder="예: https://cdn.discordapp.com/...",
            default=attachment_url or "",
            required=False,
            max_length=500,
        )
        self.add_item(discord.ui.Label(text="건의 제목", component=self.sugg_title))
        self.add_item(discord.ui.Label(
            text=email_label,
            description=email_desc,
            component=self.sugg_email,
        ))
        self.add_item(discord.ui.Label(text="상세 건의 내용", component=self.sugg_content))
        self.add_item(discord.ui.Label(
            text="참고 이미지 / 파일 첨부 (선택)",
            description="스크린샷을 바로 업로드할 수 있어요",
            component=self.sugg_file_upload,
        ))
        self.add_item(discord.ui.Label(text="또는 참고 이미지 URL (선택)", component=self.sugg_media_url))

    async def on_submit(self, interaction: discord.Interaction):
        await core.safe_defer(interaction, ephemeral=True)
        ok_c, reply_method, norm_email, err_msg = _validate_suggestion_contact(
            self.sugg_email.value,
            is_anonymous=self.is_anonymous,
        )
        if not ok_c:
            await interaction.followup.send(err_msg, ephemeral=True)
            return

        uid_int = int(interaction.user.id)
        allowed_rate, rate_msg = await asyncio.to_thread(
            _check_and_consume_suggestion_rate,
            uid_int,
            interaction.user.display_name,
            consume=False,
        )
        if not allowed_rate:
            await interaction.followup.send(rate_msg, ephemeral=True)
            return

        uploaded_atts = list(self.sugg_file_upload.values or [])
        final_media_url = self.attachment_url
        final_media_name = self.attachment_name
        if uploaded_atts:
            att = uploaded_atts[0]
            final_media_url = getattr(att, "url", None)
            final_media_name = getattr(att, "filename", None) or "첨부 이미지"
        else:
            raw_media = (self.sugg_media_url.value or "").strip()
            if not final_media_url and raw_media:
                from urllib.parse import urlparse
                parsed = urlparse(raw_media)
                host = (parsed.hostname or "").lower()
                trusted_hosts = (
                    "cdn.discordapp.com",
                    "media.discordapp.net",
                    "i.imgur.com",
                    "imgur.com",
                    "github.com",
                    "raw.githubusercontent.com",
                )
                if parsed.scheme != "https" or not any(host == th or host.endswith("." + th) for th in trusted_hosts):
                    await interaction.followup.send(
                        "🔒 보안상 외부 이미지 링크는 **Discord(`cdn.discordapp.com`), Imgur(`i.imgur.com`), GitHub** 의 `https://` 링크만 첨부할 수 있습니다.",
                        ephemeral=True,
                    )
                    return
                final_media_url = raw_media
            final_media_name = final_media_name or ("첨부 이미지" if final_media_url else None)

        allowed_consume, consume_msg = await asyncio.to_thread(
            _check_and_consume_suggestion_rate,
            uid_int,
            interaction.user.display_name,
            consume=True,
        )
        if not allowed_consume:
            await interaction.followup.send(consume_msg, ephemeral=True)
            return

        entry = await save_and_notify_suggestion(
            self.bot,
            interaction.user,
            interaction.guild,
            self.sugg_title.value,
            self.sugg_content.value,
            self.is_anonymous,
            attachment_url=final_media_url,
            attachment_name=final_media_name,
            category=self.category,
            reply_email=norm_email,
            reply_method=reply_method,
        )
        await core.send_v2(interaction.followup, view=SuggestionResultV2View(entry), ephemeral=True, wait=True)


class SuggestionTypeSelectView(core.SafeView):
    _v2_hero_cta = ("public_btn",)
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    def __init__(
        self,
        bot=None,
        attachment_url: str = None,
        attachment_name: str = None,
        category: str = "feature",
    ):
        super().__init__(timeout=600)
        self.bot = bot
        self.attachment_url = attachment_url
        self.attachment_name = attachment_name
        self.category = category if category in SUGGESTION_CATEGORIES else "feature"
        self._sync_category_options()

        self.add_item(discord.ui.Button(
            label="📜 이용약관",
            style=discord.ButtonStyle.link,
            url=core.TERMS_PRIVACY_DOC_URL,
            row=1,
        ))
        self.add_item(discord.ui.Button(
            label="🔒 개인정보",
            style=discord.ButtonStyle.link,
            url=core.PRIVACY_POLICY_DOC_URL,
            row=1,
        ))

    def _sync_category_options(self):
        opts = [
            discord.SelectOption(
                label=meta["label"],
                value=cat_k,
                description=meta["desc"],
                emoji=meta["emoji"],
                default=(cat_k == self.category),
            )
            for cat_k, meta in SUGGESTION_CATEGORIES.items()
        ]
        self.category_select.options = opts

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        embeds = getattr(msg, "embeds", None) or []
        if embeds:
            desc = str(getattr(embeds[0], "description", "") or "")
            for cat_k, meta in SUGGESTION_CATEGORIES.items():
                if meta["label"] in desc:
                    self.category = cat_k
                    break
        self._sync_category_options()

    def build_overview_embed(self) -> discord.Embed:
        cat_meta = SUGGESTION_CATEGORIES.get(self.category, SUGGESTION_CATEGORIES["feature"])
        desc_lines = [
            f"📌 **선택된 분류:** {cat_meta['emoji']} **{cat_meta['label']}** *({cat_meta['desc']})*",
            "원하시는 분류와 건의 방식을 선택해 바로 작성해 주세요. *(단독 명령어 `/건의` 도 지원)*",
            "",
        ]
        if self.attachment_name:
            desc_lines.extend([
                f"📎 **미리 첨부된 미디어:** `{self.attachment_name}` (건의 작성 시 함께 전송됩니다)",
                "",
            ])
        desc_lines.extend([
            "### 📮 회신 연락처 및 봇 DM 안내 (필독)",
            "• 건의 시 답변을 전달해 드리기 위해 **본인 이메일 작성**이 필수입니다.",
            "• 이메일을 작성하지 않는 경우(계정 공개 건의에서 `DM` 입력)에는 **봇의 DM을 받을 수 있도록 허용되어 있어야 답장을 드릴 수 있습니다.**",
            "",
            "### 📢 공개 건의 작성 *(이메일 또는 봇 DM 선택 가능)*",
            "• 닉네임과 디스코드 ID가 함께 접수되며, **이메일** 또는 **봇 DM**(DM 허용 필요)으로 답장을 받으실 수 있습니다.",
            "",
            "### 🔒 익명 건의 작성 *(본인 이메일 작성 필수)*",
            "• 디스코드 ID·닉네임을 일체 저장하지 않아 봇 DM 답장이 불가하므로 **본인 이메일**을 반드시 작성해 주세요.",
            "",
            SUGGESTION_TERMS_SUMMARY,
        ])

        embed = discord.Embed(
            title="📝 norosi 봇 건의 및 피드백 센터",
            description="\n".join(desc_lines),
            color=discord.Color.from_rgb(0, 204, 221),
            timestamp=datetime.datetime.now(core.KST),
        )
        if self.attachment_url and any(ext in self.attachment_url.lower() for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif")):
            embed.set_thumbnail(url=self.attachment_url)
        return embed

    @discord.ui.select(
        placeholder="🗂️ 건의 분류를 선택하세요...",
        row=0,
        options=[discord.SelectOption(label="기능 제안", value="feature", emoji="💡")],
    )
    async def category_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        await core.safe_defer(interaction)
        picked = select.values[0] if select.values else "feature"
        if picked in SUGGESTION_CATEGORIES:
            self.category = picked
        self._sync_category_options()
        await core.safe_edit_response(interaction, embed=self.build_overview_embed(), view=self)

    @discord.ui.button(label="공개 건의", style=discord.ButtonStyle.primary, emoji="📢", row=1)
    async def public_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, SuggestionSubmitModal(
                self.bot or interaction.client,
                is_anonymous=False,
                category=self.category,
                attachment_url=self.attachment_url,
                attachment_name=self.attachment_name,
            )
        )

    @discord.ui.button(label="익명 건의", style=discord.ButtonStyle.secondary, emoji="🔒", row=1)
    async def anon_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, SuggestionSubmitModal(
                self.bot or interaction.client,
                is_anonymous=True,
                category=self.category,
                attachment_url=self.attachment_url,
                attachment_name=self.attachment_name,
            )
        )


async def setup(bot):
    await bot.add_cog(StatsCog(bot))
