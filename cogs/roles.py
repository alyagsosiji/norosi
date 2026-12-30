"""
norosi Bot - 이모지 반응 역할 (Reaction Roles) 종합 관리 Cog
- 서버 관리자 전용 대화형 스튜디오 패널
- 한 번에 발행하는 슬래시 커맨드 (/반응역할생성, /반응역할추가, /반응역할목록, /반응역할삭제)
- 유니코드 및 커스텀 이모지 완벽 지원, 봇 자동 리액션 추가
- 다중 선택(multiple) 및 단일 선택(unique) 모드 지원
- 봇 역할 서열(Hierarchy) 및 관리 권한 엄격 사전 검증
- 메시지/역할 삭제 시 DB 자동 동기화 및 정리
- 이모지 반응 + 상호작용 버튼(Button) 하이브리드 지원
"""

import asyncio
import datetime
import re
import time
from typing import Any, Literal, Optional

import discord
from discord import app_commands
from discord.ext import commands

import community_core
import core


def _is_admin_user(user: discord.abc.User, guild: Optional[discord.Guild], bot: commands.Bot) -> bool:
    """서버 관리자, 역할 관리 권한자 또는 봇 소유자인지 확인"""
    if not guild or not isinstance(user, discord.Member):
        return False
    if user.guild_permissions.administrator or user.guild_permissions.manage_roles:
        return True
    if core.BOT_OWNER_ID and user.id == core.BOT_OWNER_ID:
        return True
    return False


def _rr_emoji_key(entry_or_id: Any, emoji_name: str = "", emoji_disp: str = "") -> str:
    """커스텀 이모지 ID 또는 변형 선택자(\ufe0f)를 제거한 유니코드 이모지 키를 반환합니다."""
    if isinstance(entry_or_id, dict):
        eid = entry_or_id.get("emoji_id")
        ename = str(entry_or_id.get("emoji_name") or "")
        edisp = str(entry_or_id.get("emoji") or "")
    else:
        eid = entry_or_id
        ename = str(emoji_name or "")
        edisp = str(emoji_disp or "")
    if eid:
        return f"id:{int(eid)}"
    raw = (edisp or ename).strip().replace("\ufe0f", "")
    return f"u:{raw}" if raw else ""


def _rr_trigger_mode_label(trigger_mode: str) -> str:
    tm = str(trigger_mode or "both").lower()
    if tm == "button":
        return "🔘 버튼만"
    if tm == "emoji":
        return "😀 이모지만"
    return "🔀 버튼 + 이모지"


def _save_rr_entry_locked(**kwargs) -> None:
    with core._DATA_LOCK:
        data = core.load_data()
        core.save_reaction_role_entry(data=data, **kwargs)
        core.save_data(data)


def _remove_rr_entry_locked(message_id: int, guild_id: int) -> bool:
    with core._DATA_LOCK:
        data = core.load_data()
        rr_map = core.as_dict(data.get("reaction_roles"))
        entry = rr_map.get(str(message_id))
        if not isinstance(entry, dict):
            return False
        if int(entry.get("guild_id", 0) or 0) != int(guild_id):
            return False
        ok = core.remove_reaction_role_entry(data, message_id)
        if ok:
            core.save_data(data)
        return ok


def _check_caller_role_hierarchy(
    user: discord.abc.User,
    target_role: discord.Role,
    is_bot_owner: bool = False,
    context: str = "반응역할",
) -> tuple[bool, str]:
    """호출자가 본인보다 높거나 같은 서열의 역할 또는 관리자 권한 역할을 지정하여 권한 상승하는 것을 차단"""
    if not isinstance(user, discord.Member):
        return False, "❌ 서버 멤버만 역할을 설정할 수 있습니다."
    if is_bot_owner or user == user.guild.owner:
        return True, "OK"
    if target_role.permissions.administrator and not user.guild_permissions.administrator:
        return (
            False,
            f"❌ 관리자(Administrator) 권한이 포함된 역할(`{target_role.name}`)은 서버 관리자만 {context}로 지정할 수 있습니다.",
        )
    if target_role >= user.top_role:
        return (
            False,
            f"❌ 본인의 최고 역할(`{user.top_role.name}`)보다 높거나 같은 서열의 역할(`{target_role.name}`)은 {context}로 설정할 수 없습니다.",
        )
    return True, "OK"


async def _safe_get_bot_member(guild: Optional[discord.Guild], bot_user: Optional[discord.abc.User]) -> Optional[discord.Member]:
    """길드 내 봇 멤버 객체를 캐시 우선으로 조회하며, API fetch 실패 시 예외 대신 None을 반환합니다."""
    if not guild:
        return None
    if guild.me is not None:
        return guild.me
    uid = getattr(bot_user, "id", None)
    if not uid:
        return None
    try:
        return await guild.fetch_member(uid)
    except Exception:
        return None


def _build_reaction_role_embed(
    title: str,
    description: str,
    roles_list: list[dict],
    mode: str = "multiple",
    guild: Optional[discord.Guild] = None,
    show_role_list: Optional[bool] = None,
    color: Optional[discord.Color] = None
) -> discord.Embed:
    """반응역할 안내 임베드를 예쁘고 깔끔하게 빌드 (첨부 사진 스타일 완벽 지원)"""
    # 디스코드 다크 테마/블러플 배경에 어울리는 색상 (기본 다크 슬레이트 0x2b2d31 또는 블러플)
    embed_color = color or discord.Color.from_rgb(43, 45, 49)

    # 사용자가 제목에 직접 넣은 이모지/포맷을 100% 보존 (접두사 임의 추가 방지)
    clean_title = (title or "역할 선택 안내").strip()

    embed = discord.Embed(
        title=clean_title,
        description=description or "아래 버튼을 눌러 원하는 역할을 획득하거나 해제하세요!",
        color=embed_color,
        timestamp=datetime.datetime.now(core.KST)
    )

    # 사용자가 직접 본문(description)을 상세하게 작성한 경우(첨부 사진 스타일),
    # 불필요한 역할 목록 필드를 표시하지 않고 깔끔하게 본문만 노출
    should_show_list = show_role_list
    if should_show_list is None:
        # 본문이 없거나 아주 짧을 때만 보조 목록 필드 출력
        should_show_list = not description or len(description.strip()) < 15

    if should_show_list and roles_list:
        lines = []
        for r_entry in roles_list:
            emoji_disp = r_entry.get("button_emoji") or r_entry.get("emoji", "✨")
            role_id = r_entry.get("role_id")
            role_name = r_entry.get("button_label") or r_entry.get("role_name", "역할")
            desc = r_entry.get("description", "").strip()

            role_mention = f"<@&{role_id}>" if role_id else f"`@{role_name}`"
            desc_part = f" — *{desc}*" if desc else ""
            lines.append(f"{emoji_disp} **:** {role_mention}{desc_part}")

        embed.add_field(
            name=f"📋 역할 배정 목록 ({len(roles_list)}개)",
            value="\n".join(lines)[:1024],
            inline=False
        )

    return embed


# ==========================================
# 🔘 하이브리드 영구 버튼 View (이모지 외 버튼 클릭으로도 수령 지원)
# ==========================================
class PersistentRoleButton(discord.ui.Button):
    def __init__(
        self,
        role_id: int,
        label: str = "역할",
        emoji_str: Optional[str] = None,
        style: discord.ButtonStyle = discord.ButtonStyle.primary,
        custom_id: Optional[str] = None
    ):
        clean_label = (label or "역할").strip()[:80]

        # 유니코드 및 커스텀 이모지 완벽 지원
        button_emoji = None
        if emoji_str:
            e_obj, _, _ = core.parse_emoji_for_reaction(emoji_str)
            if isinstance(e_obj, (discord.PartialEmoji, discord.Emoji)):
                button_emoji = e_obj
            elif isinstance(e_obj, str) and e_obj.strip():
                button_emoji = e_obj.strip()

        btn_cid = custom_id or f"rr_btn_{role_id}"
        super().__init__(
            label=clean_label,
            style=style,
            emoji=button_emoji,
            custom_id=btn_cid
        )
        self.role_id = int(role_id)

    async def callback(self, interaction: discord.Interaction):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return

        guild = interaction.guild
        if not core.is_guild_feature_enabled(guild.id, "feat_admin_roles"):
            await core.safe_send_response(
                interaction,
                "⛔ 현재 서버 관리자에 의해 **역할버튼 & 반응역할** 기능이 비활성화되어 있습니다.",
                ephemeral=True,
            )
            return

        # 삭제되거나 수정된 패널의 잔류 버튼 악용 차단
        data = core.get_cached_data_ro()
        mid_s = str(interaction.message.id) if interaction.message else ""
        panel_cfg = core.safe_get_dict(data, "reaction_roles", mid_s)
        panel_roles = panel_cfg.get("roles") if isinstance(panel_cfg, dict) else None
        if not panel_cfg or not isinstance(panel_roles, list) or not any(
            int(r.get("role_id", 0) or 0) == self.role_id for r in panel_roles if isinstance(r, dict)
        ):
            await core.safe_send_response(
                interaction,
                "❌ 삭제되었거나 수정된 역할 패널의 버튼입니다. 최신 패널을 이용해 주세요.",
                ephemeral=True,
            )
            return

        if str(panel_cfg.get("trigger_mode") or "both").lower() == "emoji":
            await core.safe_send_response(
                interaction,
                "❌ 이모지 전용 패널입니다. 메시지의 이모지 반응을 클릭해 주세요.",
                ephemeral=True,
            )
            return

        member = interaction.user
        role = guild.get_role(self.role_id)
        if not role:
            await core.safe_send_response(interaction, "❌ 대상 역할을 찾을 수 없습니다 (삭제되었거나 변경됨).", ephemeral=True)
            return

        # 봇 권한 검사
        bot_member = await _safe_get_bot_member(guild, interaction.client.user)
        if not bot_member:
            await core.safe_send_response(interaction, "❌ 봇 멤버 정보를 조회하지 못했습니다. 잠시 후 다시 시도해 주세요.", ephemeral=True)
            return
        can_assign, reason = core.check_role_assignable(bot_member, role)
        if not can_assign:
            await core.safe_send_response(interaction, reason, ephemeral=True)
            return

        is_unique_mode = panel_cfg.get("mode") == "unique"
        await core.safe_defer(interaction, ephemeral=True)

        # 역할 토글 (있으면 제거, 없으면 지급)
        if role in member.roles:
            try:
                await member.remove_roles(role, reason="반응역할 버튼 조작으로 회수")
                await core.safe_send_response(interaction, f"➖ **{role.name}** 역할이 해제되었습니다.", ephemeral=True)
            except discord.Forbidden:
                await core.safe_send_response(interaction, "🚨 봇에게 역할을 회수할 권한이 없습니다.", ephemeral=True)
            except discord.HTTPException as e:
                await core.safe_send_response(interaction, core.format_user_error(e, action="역할 해제"), ephemeral=True)
        else:
            try:
                await member.add_roles(role, reason="반응역할 버튼 조작으로 지급")
            except discord.Forbidden:
                await core.safe_send_response(interaction, "🚨 봇에게 역할을 지급할 권한이 없습니다.", ephemeral=True)
                return
            except discord.HTTPException as e:
                await core.safe_send_response(interaction, core.format_user_error(e, action="역할 지급"), ephemeral=True)
                return

            # 단일 선택 모드일 때 새 역할 지급 성공 후 동일 패널 내 다른 역할들 자동 회수
            if is_unique_mode:
                other_role_ids = [
                    int(r["role_id"]) for r in panel_roles
                    if isinstance(r, dict) and int(r.get("role_id", 0) or 0) != self.role_id
                ]
                roles_to_remove = [
                    r for r in member.roles
                    if r.id in other_role_ids and core.check_role_assignable(bot_member, r)[0]
                ]
                if roles_to_remove:
                    try:
                        await member.remove_roles(*roles_to_remove, reason="단일 선택 모드: 다른 역할 선택으로 자동 회수")
                    except Exception:
                        pass

            await core.safe_send_response(interaction, f"✅ **{role.name}** 역할이 지급되었습니다!", ephemeral=True)


class PersistentReactionRoleView(core.SafeView):
    """메시지 하단에 표시되는 역할 토글 버튼 뷰"""
    def __init__(self, roles_list: Optional[list[dict]] = None):
        super().__init__(timeout=None)
        roles_list = roles_list or []
        style_map = {
            "primary": discord.ButtonStyle.primary,
            "blurple": discord.ButtonStyle.primary,
            "파랑": discord.ButtonStyle.primary,
            "보라": discord.ButtonStyle.primary,
            "secondary": discord.ButtonStyle.secondary,
            "grey": discord.ButtonStyle.secondary,
            "gray": discord.ButtonStyle.secondary,
            "회색": discord.ButtonStyle.secondary,
            "success": discord.ButtonStyle.success,
            "green": discord.ButtonStyle.success,
            "초록": discord.ButtonStyle.success,
            "danger": discord.ButtonStyle.danger,
            "red": discord.ButtonStyle.danger,
            "빨강": discord.ButtonStyle.danger,
        }
        seen_role_ids: set[int] = set()
        for r_entry in roles_list[:25]:
            rid = r_entry.get("role_id")
            if not rid:
                continue
            rid_int = int(rid)
            if rid_int in seen_role_ids:
                continue
            seen_role_ids.add(rid_int)
            btn_label = r_entry.get("button_label") or r_entry.get("role_name") or "역할"
            btn_emoji = r_entry.get("button_emoji") or r_entry.get("emoji")
            style_val = str(r_entry.get("style", "primary")).lower()
            btn_style = style_map.get(style_val, discord.ButtonStyle.primary)

            self.add_item(PersistentRoleButton(
                role_id=rid_int,
                label=btn_label,
                emoji_str=btn_emoji,
                style=btn_style,
                custom_id=f"rr_btn_{rid_int}"
            ))


class ReactionRolePanelV2View(core.SafeLayoutView):
    """Discord Components V2 반응역할 패널 (PersistentRoleButton custom_id 100% 호환)"""

    def __init__(
        self,
        roles_list: Optional[list[dict]] = None,
        *,
        title: str = "📢 역할 선택 안내",
        description: str = "",
        mode: str = "multiple",
        guild_name: str = "",
        guild_icon_url: Optional[str] = None,
        show_role_list: bool = True,
        show_buttons: bool = True,
    ):
        r_list = list(roles_list or [])
        style_map = {
            "primary": discord.ButtonStyle.primary,
            "blurple": discord.ButtonStyle.primary,
            "파랑": discord.ButtonStyle.primary,
            "보라": discord.ButtonStyle.primary,
            "secondary": discord.ButtonStyle.secondary,
            "grey": discord.ButtonStyle.secondary,
            "gray": discord.ButtonStyle.secondary,
            "회색": discord.ButtonStyle.secondary,
            "success": discord.ButtonStyle.success,
            "green": discord.ButtonStyle.success,
            "초록": discord.ButtonStyle.success,
            "danger": discord.ButtonStyle.danger,
            "red": discord.ButtonStyle.danger,
            "빨강": discord.ButtonStyle.danger,
        }
        header_md = f"## {str(title or '📢 역할 선택 안내')[:120]}"
        if description:
            header_md += f"\n{str(description)[:1400]}"

        items: list[discord.ui.Item] = []
        if guild_icon_url:
            items.append(discord.ui.Section(
                discord.ui.TextDisplay(header_md),
                accessory=discord.ui.Thumbnail(str(guild_icon_url)),
            ))
        else:
            items.append(discord.ui.TextDisplay(header_md))

        self._collapsible_role_legend: Optional[tuple[str, str]] = None
        if show_role_list and r_list:
            role_lines = []
            for r_entry in r_list[:25]:
                rid = r_entry.get("role_id")
                em = r_entry.get("button_emoji") or r_entry.get("emoji") or ("🔘" if show_buttons else "•")
                b_lbl = str(r_entry.get("button_label") or "").strip()
                r_name = str(r_entry.get("role_name") or "").strip()
                lbl_part = f" `[{b_lbl}]`" if (show_buttons and b_lbl and b_lbl != r_name) else ""
                desc = f" — {r_entry['description']}" if r_entry.get("description") else ""
                if rid:
                    role_lines.append(f"{em}{lbl_part} <@&{rid}>{desc}")
            if role_lines:
                legend_text = "\n".join(role_lines)[:1500]
                if len(r_list) > 6:
                    self._collapsible_role_legend = (f"🎭 역할 목록 안내 ({len(r_list)}개)", legend_text)
                items.append(discord.ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small))
                items.append(discord.ui.TextDisplay(legend_text))

        mode_txt = "단일 선택 (1개만 보유)" if mode == "unique" else "자유 다중 선택"
        footer_parts = [p for p in (guild_name, f"모드: {mode_txt}") if p]
        items.append(discord.ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small))
        items.append(discord.ui.TextDisplay(f"-# 🎭 {' · '.join(footer_parts)}"))

        if show_buttons:
            btns: list[PersistentRoleButton] = []
            seen_role_ids: set[int] = set()
            for r_entry in r_list[:25]:
                rid = r_entry.get("role_id")
                if not rid:
                    continue
                rid_int = int(rid)
                if rid_int in seen_role_ids:
                    continue
                seen_role_ids.add(rid_int)
                btn_label = r_entry.get("button_label") or r_entry.get("role_name") or "역할"
                btn_emoji = r_entry.get("button_emoji") or r_entry.get("emoji")
                style_val = str(r_entry.get("style", "primary")).lower()
                btn_style = style_map.get(style_val, discord.ButtonStyle.primary)
                btns.append(PersistentRoleButton(
                    role_id=rid_int,
                    label=btn_label,
                    emoji_str=btn_emoji,
                    style=btn_style,
                    custom_id=f"rr_btn_{rid_int}",
                ))
            for i in range(0, len(btns), 5):
                items.append(discord.ui.ActionRow(*btns[i : i + 5]))

        super().__init__(timeout=None)
        self.add_item(discord.ui.Container(*items, accent_color=0x5865F2))

    def to_components(self) -> list[dict]:
        comps = super().to_components()
        col_info = getattr(self, "_collapsible_role_legend", None)
        if not col_info or not core._is_v2_collapsible_enabled() or getattr(self, "_v2_collapsible_disabled", False):
            return comps
        summary_txt, legend_txt = col_info
        for node in comps:
            if isinstance(node, dict) and node.get("type") == 17 and isinstance(node.get("components"), list):
                new_kids = []
                for kid in node["components"]:
                    if isinstance(kid, dict) and kid.get("type") == 10 and kid.get("content") == legend_txt:
                        coll = core.build_v2_collapsible([{
                            "label": summary_txt,
                            "expanded": False,
                            "components": [kid],
                        }])
                        new_kids.append(coll if coll is not None else kid)
                    else:
                        new_kids.append(kid)
                node["components"] = new_kids
                break
        return comps


# ==========================================
# 🎛️ 관리자용 대화형 스튜디오 UI & 모달들
# ==========================================
class ReactionRolePanelModal(core.SafeModal, title="➕ 새 역할 패널 생성"):
    _modal_intro = '서버 멤버가 버튼 또는 이모지로 역할을 선택할 수 있는 패널을 생성합니다.'
    _modal_field_descriptions = {
        'p_title': '역할 패널 상단 제목을 입력하세요.',
        'p_desc': '역할 선택 안내 문구를 입력하세요.',
        'p_mode': '단일 선택(unique) 또는 다중 선택(multiple) 모드를 고르세요.',
        'p_trigger': '멤버가 역할을 받을 방식(버튼만 / 버튼+이모지 / 이모지만)을 선택하세요.',
    }
    def __init__(self, studio_view: "ReactionRoleStudioView"):
        super().__init__()
        self.studio_view = studio_view
        self.p_title = discord.ui.TextInput(
            placeholder="예: 📢 공지 알림 및 게임 역할 선택",
            default="📢 공지 알림 및 게임 역할 선택",
            max_length=100,
        )
        self.p_desc = discord.ui.TextInput(
            placeholder="예: 아래 버튼 또는 이모지를 눌러 원하는 역할을 받으세요!",
            default="아래 버튼 또는 이모지를 눌러 원하는 역할을 선택하세요!",
            style=discord.TextStyle.paragraph,
            max_length=500,
        )
        self.p_mode = discord.ui.RadioGroup(
            required=True,
            options=[
                discord.RadioGroupOption(label="✅ 자유 다중 선택 (여러 역할 보유 가능)", value="multiple", default=True),
                discord.RadioGroupOption(label="1️⃣ 단일 선택 (하나의 역할만 선택)", value="unique"),
            ],
        )
        self.p_trigger = discord.ui.RadioGroup(
            required=True,
            options=[
                discord.RadioGroupOption(label="🔘 버튼만 사용 (이모지 없이도 가능)", value="button", default=True),
                discord.RadioGroupOption(label="🔀 버튼 + 이모지 모두 사용", value="both"),
                discord.RadioGroupOption(label="😀 이모지 반응만 사용 (버튼 없음)", value="emoji"),
            ],
        )
        self.add_item(discord.ui.Label(text="역할 패널 제목", component=self.p_title))
        self.add_item(discord.ui.Label(text="안내 메시지 설명 문구", component=self.p_desc))
        self.add_item(discord.ui.Label(text="역할 선택 모드", component=self.p_mode))
        self.add_item(discord.ui.Label(text="역할 수령 방식", component=self.p_trigger))

    async def on_submit(self, interaction: discord.Interaction):
        mode_val = "unique" if self.p_mode.value == "unique" else "multiple"
        raw_trigger = str(self.p_trigger.value or "").lower()
        trigger_val = raw_trigger if raw_trigger in ("button", "emoji", "both") else "button"
        builder_view = ReactionRoleBuilderView(
            studio_view=self.studio_view,
            title=self.p_title.value.strip() or "역할 패널",
            description=self.p_desc.value.strip(),
            mode=mode_val,
            trigger_mode=trigger_val,
        )
        embed = builder_view.build_builder_embed()
        await core.safe_send_response(interaction, embed=embed, view=builder_view, ephemeral=True)


class AddRoleMappingModal(core.SafeModal, title="➕ 역할 및 버튼/이모지 매핑 추가"):
    _modal_intro = '역할 패널에 추가할 역할과 버튼 이름·색상·이모지를 설정합니다. (버튼만 방식은 이모지 생략 가능)'
    _modal_field_descriptions = {
        'm_role': '클릭 시 지급/회수할 서버 역할을 선택하세요.',
        'm_btn_label': '버튼에 표시할 텍스트입니다. 비우면 역할 이름을 사용합니다.',
        'm_emoji': '버튼/리액션 이모지입니다. (버튼만 방식에서는 생략 가능 · 이모지만 방식에서는 필수)',
        'm_style': '버튼 색상 스타일을 선택하세요.',
        'm_desc': '패널 목록에 함께 표시할 짧은 역할 설명입니다. (선택)',
    }
    def __init__(self, builder_view: "ReactionRoleBuilderView"):
        super().__init__()
        self.builder_view = builder_view
        self.m_role = discord.ui.RoleSelect(
            required=True,
            min_values=1,
            max_values=1,
            placeholder="지급할 서버 역할을 선택하세요",
        )
        self.m_btn_label = discord.ui.TextInput(
            placeholder="비워두면 역할 이름 사용",
            required=False,
            max_length=50,
        )
        self.m_emoji = discord.ui.TextInput(
            placeholder="예: 📢 또는 <:emoji:12345678>",
            required=False,
            max_length=100,
        )
        self.m_style = discord.ui.Select(
            required=True,
            options=[
                discord.SelectOption(label="🟣 보라 (Primary)", value="primary", default=True),
                discord.SelectOption(label="🟢 초록 (Success)", value="success"),
                discord.SelectOption(label="⚫ 회색 (Secondary)", value="secondary"),
                discord.SelectOption(label="🔴 빨강 (Danger)", value="danger"),
            ],
        )
        self.m_desc = discord.ui.TextInput(
            placeholder="예: 서버 공지 알림 역할",
            required=False,
            max_length=100,
        )
        self.add_item(discord.ui.Label(text="지급할 역할 선택", component=self.m_role))
        self.add_item(discord.ui.Label(text="버튼 이름 (비우면 역할 이름 사용)", component=self.m_btn_label))
        self.add_item(discord.ui.Label(text="버튼 / 리액션 이모지 (선택)", component=self.m_emoji))
        self.add_item(discord.ui.Label(text="버튼 색상", component=self.m_style))
        self.add_item(discord.ui.Label(text="역할 설명 (선택)", component=self.m_desc))

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버에서만 실행 가능합니다.", ephemeral=True)
            return

        sel_roles = list(self.m_role.values or [])
        target_role: Optional[discord.Role] = None
        if sel_roles:
            r_obj = sel_roles[0]
            target_role = r_obj if isinstance(r_obj, discord.Role) else guild.get_role(int(r_obj.id))

        if not target_role:
            await core.safe_send_response(
                interaction,
                "❌ 선택한 역할을 서버에서 찾을 수 없습니다. 다시 선택해 주세요.",
                ephemeral=True
            )
            return

        # 봇 권한 서열 검사 및 호출자 역할 서열 검사 (권한 상승 방어)
        if not _is_admin_user(interaction.user, guild, interaction.client):
            await core.safe_send_response(interaction, "❌ 서버 관리자 또는 역할 관리 권한이 필요합니다.", ephemeral=True)
            return
        is_owner = bool(core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID)
        ok_hier, hier_reason = _check_caller_role_hierarchy(interaction.user, target_role, is_bot_owner=is_owner)
        if not ok_hier:
            await core.safe_send_response(interaction, hier_reason, ephemeral=True)
            return

        bot_member = await _safe_get_bot_member(guild, interaction.client.user)
        if not bot_member:
            await core.safe_send_response(interaction, "❌ 봇 멤버 정보를 조회하지 못했습니다. 잠시 후 다시 시도해 주세요.", ephemeral=True)
            return
        can_assign, reason = core.check_role_assignable(bot_member, target_role)
        if not can_assign:
            await core.safe_send_response(interaction, reason, ephemeral=True)
            return

        # 이모지 파싱 (이모지만 방식에서는 필수, 버튼만/하이브리드는 선택)
        trigger_mode = str(getattr(self.builder_view, "trigger_mode", "both") or "both").lower()
        emoji_input = (self.m_emoji.value or "").strip()
        if trigger_mode == "emoji" and not emoji_input:
            await core.safe_send_response(
                interaction,
                "❌ '이모지만' 방식에서는 리액션에 사용할 이모지를 입력해야 합니다.\n"
                "-# 이모지 없이 버튼으로 추가하려면 빌더에서 방식을 **`🔘 버튼만`** 으로 바꿔주세요.",
                ephemeral=True,
            )
            return
        emoji_obj, emoji_disp, emoji_id = None, "", None
        if emoji_input:
            emoji_obj, emoji_disp, emoji_id = core.parse_emoji_for_reaction(emoji_input, guild)
            if not emoji_obj:
                await core.safe_send_response(
                    interaction,
                    "❌ 올바른 이모지를 입력해 주세요. (예: `📢` 또는 `<:emoji:12345678>` · 이모지 없이 만들려면 칸을 비워두세요)",
                    ephemeral=True,
                )
                return

        # 중복 검사
        if any(r["role_id"] == target_role.id for r in self.builder_view.roles_list):
            await core.safe_send_response(interaction, f"⚠️ 이미 목록에 등록된 역할입니다: `{target_role.name}`", ephemeral=True)
            return
        new_emoji_name = emoji_obj.name if hasattr(emoji_obj, "name") else str(emoji_obj or "")
        new_emoji_key = _rr_emoji_key(emoji_id, new_emoji_name, emoji_disp)
        if new_emoji_key and any(_rr_emoji_key(r) == new_emoji_key for r in self.builder_view.roles_list):
            await core.safe_send_response(interaction, f"⚠️ 이미 사용 중인 이모지입니다: {emoji_disp}", ephemeral=True)
            return

        btn_label = (self.m_btn_label.value or "").strip() or target_role.name
        btn_style = (self.m_style.values[0] if self.m_style.values else "primary")

        self.builder_view.roles_list.append({
            "emoji": emoji_disp,
            "emoji_name": emoji_obj.name if hasattr(emoji_obj, "name") else str(emoji_obj or ""),
            "emoji_id": emoji_id,
            "button_emoji": emoji_disp,
            "button_label": btn_label,
            "style": btn_style,
            "role_id": target_role.id,
            "role_name": target_role.name,
            "description": (self.m_desc.value or "").strip()
        })

        try:
            await core.safe_edit_response(interaction, 
                embed=self.builder_view.build_builder_embed(),
                view=self.builder_view
            )
        except Exception:
            if getattr(self.builder_view, "message", None):
                try:
                    await core.edit_v2(self.builder_view.message, embed=self.builder_view.build_builder_embed(),
                        view=self.builder_view)
                except Exception:
                    pass
            await core.safe_send_response(
                interaction,
                f"✅ 역할 **`{target_role.name}`** 항목을 빌더에 추가했습니다!",
                ephemeral=True,
            )


class QuickRoleButtonModal(core.SafeModal, title="🚀 간편 역할 버튼 패널 생성"):
    _modal_intro = '역할 하나를 즉시 지급할 수 있는 간편 버튼 패널을 한 번에 생성합니다.'
    _modal_field_descriptions = {
        'm_title': '간편 역할 패널 제목을 입력하세요.',
        'm_desc': '패널 본문 안내 문구를 입력하세요.',
        'm_role': '버튼 클릭 시 부여할 서버 역할을 선택하세요.',
        'm_btn_label': '버튼 표시 이름입니다. 비우면 역할 이름을 사용합니다.',
        'm_emoji': '버튼에 표시할 이모지입니다. (선택)',
    }
    def __init__(self, target_channel: Optional[discord.TextChannel] = None):
        super().__init__()
        self.target_channel = target_channel
        self.m_title = discord.ui.TextInput(
            placeholder="예: 📢 공지 알림 & 멤버 역할 안내",
            default="📢 역할 선택 안내",
            max_length=100,
        )
        self.m_desc = discord.ui.TextInput(
            placeholder="안내 문구를 입력하세요",
            default="아래 버튼을 눌러 원하는 역할을 받거나 해제할 수 있습니다.",
            style=discord.TextStyle.paragraph,
            max_length=1500,
        )
        self.m_role = discord.ui.RoleSelect(
            required=True,
            min_values=1,
            max_values=1,
            placeholder="지급할 서버 역할을 선택하세요",
        )
        self.m_btn_label = discord.ui.TextInput(
            placeholder="비워두면 역할 이름 사용",
            required=False,
            max_length=50,
        )
        self.m_emoji = discord.ui.TextInput(
            placeholder="예: 📢 또는 <:emoji:12345678>",
            required=False,
            max_length=100,
        )
        self.add_item(discord.ui.Label(text="패널 제목", component=self.m_title))
        self.add_item(discord.ui.Label(text="본문 내용 (줄바꿈 가능)", component=self.m_desc))
        self.add_item(discord.ui.Label(text="지급할 역할 선택", component=self.m_role))
        self.add_item(discord.ui.Label(text="버튼 이름 (선택)", component=self.m_btn_label))
        self.add_item(discord.ui.Label(text="버튼 이모지 (선택)", component=self.m_emoji))

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버에서만 실행 가능합니다.", ephemeral=True)
            return

        out_channel = self.target_channel or interaction.channel
        if not isinstance(out_channel, discord.TextChannel):
            await core.safe_send_response(interaction, "❌ 텍스트 채널에서만 패널을 발행할 수 있습니다.", ephemeral=True)
            return

        sel_roles = list(self.m_role.values or [])
        target_role: Optional[discord.Role] = None
        if sel_roles:
            r_obj = sel_roles[0]
            target_role = r_obj if isinstance(r_obj, discord.Role) else guild.get_role(int(r_obj.id))

        if not target_role:
            await core.safe_send_response(
                interaction,
                "❌ 선택한 역할을 찾을 수 없습니다. 다시 선택해 주세요.",
                ephemeral=True
            )
            return

        # 봇 권한 서열 검사 및 호출자 역할 서열 검사 (권한 상승 방어)
        if not _is_admin_user(interaction.user, guild, interaction.client):
            await core.safe_send_response(interaction, "❌ 서버 관리자 또는 역할 관리 권한이 필요합니다.", ephemeral=True)
            return
        is_owner = bool(core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID)
        ok_hier, hier_reason = _check_caller_role_hierarchy(interaction.user, target_role, is_bot_owner=is_owner)
        if not ok_hier:
            await core.safe_send_response(interaction, hier_reason, ephemeral=True)
            return

        await core.safe_defer(interaction, ephemeral=True)
        bot_member = await _safe_get_bot_member(guild, interaction.client.user)
        if not bot_member:
            await core.safe_send_response(interaction, "❌ 봇 멤버 정보를 조회하지 못했습니다. 잠시 후 다시 시도해 주세요.", ephemeral=True)
            return
        can_assign, reason = core.check_role_assignable(bot_member, target_role)
        if not can_assign:
            await core.safe_send_response(interaction, reason, ephemeral=True)
            return

        # 이모지 파싱
        emoji_input = (self.m_emoji.value or "").strip()
        emoji_obj, emoji_disp, emoji_id = None, "", None
        if emoji_input:
            emoji_obj, emoji_disp, emoji_id = core.parse_emoji_for_reaction(emoji_input, guild)
            if not emoji_obj:
                await core.safe_send_response(
                    interaction,
                    "❌ 올바른 이모지를 입력해 주세요. (예: `📢` 또는 `<:emoji:12345678>` · 이모지 없이 만들려면 칸을 비워두세요)",
                    ephemeral=True,
                )
                return

        btn_label = (self.m_btn_label.value or "").strip() or target_role.name

        roles_list = [{
            "emoji": emoji_disp,
            "emoji_name": emoji_obj.name if hasattr(emoji_obj, "name") else str(emoji_obj or ""),
            "emoji_id": emoji_id,
            "button_emoji": emoji_disp,
            "button_label": btn_label,
            "style": "primary",
            "role_id": target_role.id,
            "role_name": target_role.name,
            "description": ""
        }]

        g_icon_url = getattr(getattr(guild, "icon", None), "url", None)
        v2_panel = ReactionRolePanelV2View(
            roles_list,
            title=self.m_title.value.strip(),
            description=self.m_desc.value.strip(),
            mode="multiple",
            guild_name=guild.name,
            guild_icon_url=g_icon_url,
            show_role_list=False,
        )

        try:
            panel_msg = await core.send_v2(out_channel, view=v2_panel)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="메시지 발행"), ephemeral=True)
            return

        # DB 저장 (리액션 추가 중 실패/재시작 시에도 매핑 유실 방지)
        await asyncio.to_thread(
            _save_rr_entry_locked,
            message_id=panel_msg.id,
            guild_id=guild.id,
            channel_id=out_channel.id,
            roles=roles_list,
            title=self.m_title.value.strip(),
            description=self.m_desc.value.strip(),
            mode="multiple",
            creator_id=interaction.user.id,
            trigger_mode="both" if emoji_obj else "button",
            show_role_list=False,
        )

        # 이모지가 입력된 경우 리액션도 추가
        if emoji_obj:
            try:
                await panel_msg.add_reaction(emoji_obj)
            except Exception:
                pass

        await core.safe_send_response(
            interaction,
            (
                f"✅ **역할 버튼 패널을 발행했습니다.**\n\n"
                f"• **게시 채널:** {out_channel.mention}\n"
                f"• **역할:** {target_role.mention}\n"
                f"• **버튼 라벨:** `{btn_label}`\n"
                f"• **메시지 링크:** [👉 발행된 메시지 바로가기]({panel_msg.jump_url})"
            ),
            ephemeral=True
        )


class ReactionRoleBuilderView(core.SafeView):
    """역할(버튼·이모지·하이브리드) 매핑을 추가하고 최종 발행하는 빌더 뷰"""
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_hero_cta = ("publish_btn",)
    def __init__(
        self,
        studio_view: "ReactionRoleStudioView",
        title: str,
        description: str,
        mode: str,
        trigger_mode: str = "both",
    ):
        super().__init__(timeout=600)
        self.studio_view = studio_view
        self.title = title
        self.description = description
        self.mode = mode
        tm = str(trigger_mode or "both").lower()
        self.trigger_mode = tm if tm in ("button", "emoji", "both") else "both"
        self.roles_list: list[dict] = []
        self.target_channel: Optional[discord.TextChannel] = None
        self._sync_trigger_button_label()

    def _sync_trigger_button_label(self) -> None:
        if self.trigger_mode == "button":
            self.toggle_trigger_btn.label = "🔘 버튼만"
        elif self.trigger_mode == "emoji":
            self.toggle_trigger_btn.label = "😀 이모지만"
        else:
            self.toggle_trigger_btn.label = "🔀 버튼+이모지"

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not _is_admin_user(interaction.user, interaction.guild, interaction.client):
            await core.safe_send_response(interaction, "❌ 관리자 또는 역할 관리 권한이 있는 멤버만 반응역할 빌더를 조작할 수 있습니다.", ephemeral=True)
            return False
        return True

    def build_builder_embed(self) -> discord.Embed:
        embed = discord.Embed(
            title="🛠️ 역할 패널 제작 스튜디오",
            description=(
                f"• **패널 제목:** `{self.title}`\n"
                f"• **안내 문구:** {self.description}\n"
                f"• **선택 모드:** `{'단일 선택' if self.mode == 'unique' else '다중 선택'}`\n"
                f"• **수령 방식:** `{_rr_trigger_mode_label(self.trigger_mode)}`\n"
                f"• **발행 대상 채널:** {self.target_channel.mention if self.target_channel else '*(미선택)*'}"
            ),
            color=discord.Color.blue()
        )

        if self.roles_list:
            lines = []
            for idx, r in enumerate(self.roles_list, start=1):
                desc_p = f" ({r['description']})" if r.get('description') else ""
                b_lbl = str(r.get("button_label") or r.get("role_name") or "역할").strip()
                if self.trigger_mode == "emoji":
                    em_disp = r.get("emoji") or "⚠️ 이모지 미지정"
                    lines.append(f"`#{idx}` {em_disp} ➔ <@&{r['role_id']}> (`{r['role_name']}`){desc_p}")
                else:
                    em_disp = r.get("button_emoji") or r.get("emoji") or "🔘"
                    lines.append(f"`#{idx}` {em_disp} `[{b_lbl}]` ➔ <@&{r['role_id']}> (`{r['role_name']}`){desc_p}")
            val_txt = "\n".join(lines)
            if len(val_txt) > 1020:
                val_txt = val_txt[:1017] + "..."
            embed.add_field(name=f"📋 등록된 역할 매핑 ({len(self.roles_list)}개)", value=val_txt, inline=False)
        else:
            embed.add_field(name="📋 등록된 역할 매핑", value="*(등록된 역할 매핑이 없습니다)*", inline=False)

        return embed

    @discord.ui.select(
        cls=discord.ui.ChannelSelect,
        placeholder="📢 패널을 발행할 텍스트 채널을 선택하세요...",
        channel_types=[discord.ChannelType.text, discord.ChannelType.news],
        row=0
    )
    async def channel_select(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        ch = select.values[0]
        if isinstance(ch, discord.TextChannel):
            self.target_channel = ch
        else:
            self.target_channel = interaction.guild.get_channel(ch.id) if interaction.guild else None

        await core.safe_edit_response(interaction, embed=self.build_builder_embed(), view=self)

    @discord.ui.button(label="➕ 역할 추가", style=discord.ButtonStyle.primary, row=1)
    async def add_role_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if len(self.roles_list) >= 20:
            await core.safe_send_response(interaction, "❌ 하나의 패널에는 최대 20개까지만 역할을 등록할 수 있습니다.", ephemeral=True)
            return
        await core.safe_send_modal(interaction, AddRoleMappingModal(self))

    @discord.ui.button(label="🔀 버튼+이모지", style=discord.ButtonStyle.secondary, row=1)
    async def toggle_trigger_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        order = ("button", "both", "emoji")
        cur_idx = order.index(self.trigger_mode) if self.trigger_mode in order else 1
        self.trigger_mode = order[(cur_idx + 1) % len(order)]
        self._sync_trigger_button_label()
        await core.safe_edit_response(interaction, embed=self.build_builder_embed(), view=self)

    @discord.ui.button(label="🧹 매핑 삭제", style=discord.ButtonStyle.secondary, row=1)
    async def pop_role_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.roles_list:
            await core.safe_send_response(interaction, "ℹ️ 삭제할 매핑이 없습니다.", ephemeral=True)
            return
        self.roles_list.pop()
        await core.safe_edit_response(interaction, 
            embed=self.build_builder_embed(),
            view=self
        )

    @discord.ui.button(label="🚀 패널 발행", style=discord.ButtonStyle.success, row=1)
    async def publish_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버에서만 실행할 수 있습니다.", ephemeral=True)
            return

        if not self.target_channel:
            self.target_channel = interaction.channel if isinstance(interaction.channel, discord.TextChannel) else None

        if not self.target_channel:
            await core.safe_send_response(interaction, "❌ 패널을 발행할 텍스트 채널을 먼저 선택해 주세요.", ephemeral=True)
            return

        if not self.roles_list:
            await core.safe_send_response(interaction, "❌ 최소 1개 이상의 역할 매핑을 추가해야 발행할 수 있습니다.", ephemeral=True)
            return

        if self.trigger_mode == "emoji":
            missing_emoji = [r.get("role_name") or str(r.get("role_id")) for r in self.roles_list if not str(r.get("emoji") or "").strip()]
            if missing_emoji:
                names = ", ".join(missing_emoji[:5])
                await core.safe_send_response(
                    interaction,
                    f"❌ '이모지만' 방식에서는 모든 매핑에 이모지가 필요합니다. (미지정: `{names}`)\n"
                    "-# 방식을 **`🔘 버튼만`** 으로 바꾸거나 해당 역할을 삭제 후 이모지와 함께 다시 추가해 주세요.",
                    ephemeral=True,
                )
                return

        await core.safe_defer(interaction, ephemeral=True)

        # 봇 권한 검증 (이모지 리액션이 필요한 경우에만 반응 추가 권한 확인)
        bot_member = await _safe_get_bot_member(guild, interaction.client.user)
        if not bot_member:
            await core.safe_send_response(interaction, "❌ 봇 멤버 정보를 조회하지 못했습니다. 잠시 후 다시 시도해 주세요.", ephemeral=True)
            return
        ch_perms = self.target_channel.permissions_for(bot_member)
        need_reactions = (self.trigger_mode in ("emoji", "both")) and any(str(r.get("emoji") or "").strip() for r in self.roles_list)
        if not ch_perms.send_messages or not ch_perms.embed_links or (need_reactions and not ch_perms.add_reactions):
            req_list = "**'메시지 보내기'**, **'링크 첨부(임베드)'**"
            if need_reactions:
                req_list += ", **'반응 추가하기'**"
            await core.safe_send_response(
                interaction,
                f"🚨 봇에게 {self.target_channel.mention} 채널에서 {req_list} 권한이 부족합니다.",
                ephemeral=True,
            )
            return

        # 1. Components V2 안내 패널 생성
        g_icon_url = getattr(getattr(guild, "icon", None), "url", None)
        v2_panel = ReactionRolePanelV2View(
            self.roles_list,
            title=self.title,
            description=self.description,
            mode=self.mode,
            guild_name=guild.name,
            guild_icon_url=g_icon_url,
            show_role_list=True,
            show_buttons=(self.trigger_mode != "emoji"),
        )

        try:
            panel_msg = await core.send_v2(self.target_channel, view=v2_panel)
        except Exception as e:
            await core.safe_send_response(interaction, f"❌ 메시지 발행 실패: `{e}`", ephemeral=True)
            return

        # 2. DB에 먼저 안전하게 저장 (리액션 추가 중 실패/재시작 시에도 매핑 유실 방지)
        await asyncio.to_thread(
            _save_rr_entry_locked,
            message_id=panel_msg.id,
            guild_id=guild.id,
            channel_id=self.target_channel.id,
            roles=self.roles_list,
            title=self.title,
            description=self.description,
            mode=self.mode,
            creator_id=interaction.user.id,
            trigger_mode=self.trigger_mode,
            show_role_list=True,
        )

        # 3. 이모지 반응이 활성화된 방식에서만 자동 리액션 추가
        failed_emojis = []
        if self.trigger_mode in ("emoji", "both"):
            for r_entry in self.roles_list:
                emoji_input = str(r_entry.get("emoji") or "").strip()
                if not emoji_input:
                    continue
                emoji_obj, _, _ = core.parse_emoji_for_reaction(emoji_input, guild)
                try:
                    if emoji_obj:
                        await panel_msg.add_reaction(emoji_obj)
                        await asyncio.sleep(0.3)  # 디스코드 속도 제한(Rate Limit) 방어 딜레이
                except Exception as e:
                    failed_emojis.append(f"{emoji_input}: {e}")

        jump_url = panel_msg.jump_url
        warn_msg = f"\n⚠️ 일부 이모지 반응 실패: `{', '.join(failed_emojis)}`" if failed_emojis else ""

        await core.safe_edit_response(interaction, content=(
                f"🎉 **역할 패널이 성공적으로 발행되었습니다!**\n\n"
                f"• **게시 채널:** {self.target_channel.mention}\n"
                f"• **수령 방식:** `{_rr_trigger_mode_label(self.trigger_mode)}`\n"
                f"• **등록된 역할:** 총 `{len(self.roles_list)}개`\n"
                f"• **메시지 링크:** [👉 발행된 메시지 바로가기]({jump_url}){warn_msg}"
            ),
            embed=None,
            view=None
        )


class AttachExistingMessageModal(core.SafeModal, title="🔗 기존 메시지에 역할 매핑 추가"):
    _modal_intro = '이미 전송된 메시지에 버튼, 이모지 또는 둘 다로 역할 매핑을 추가합니다.'
    _modal_field_descriptions = {
        'msg_link_or_id': '대상 메시지 링크 또는 숫자 메시지 ID를 입력하세요.',
        'role_select': '버튼/이모지 클릭 시 지급할 서버 역할을 선택하세요.',
        'attach_mode': '봇 패널은 직접 버튼을 추가하고, 다른 사람 메시지는 답장 버튼 패널로 연결합니다.',
        'r_btn_label': '버튼에 표시할 이름입니다. 비우면 역할 이름을 사용합니다. (선택)',
        'r_emoji': '이모지입니다. (버튼만 추가 시 비워도 됩니다)',
    }
    def __init__(self, studio_view: "ReactionRoleStudioView"):
        super().__init__()
        self.studio_view = studio_view
        self.msg_link_or_id = discord.ui.TextInput(
            placeholder="예: https://discord.com/channels/... 또는 1234567890",
            max_length=150,
            required=True,
        )
        self.role_select = discord.ui.RoleSelect(
            placeholder="지급할 역할을 선택하세요",
            min_values=1,
            max_values=1,
            required=True,
        )
        self.attach_mode = discord.ui.RadioGroup(
            required=True,
            options=[
                discord.RadioGroupOption(label="🔘 버튼으로 추가 (봇 패널 직접 · 타 메시지는 답장)", value="button", default=True),
                discord.RadioGroupOption(label="😀 이모지 반응으로 추가", value="emoji"),
                discord.RadioGroupOption(label="🔀 버튼 + 이모지 모두 추가", value="both"),
            ],
        )
        self.r_btn_label = discord.ui.TextInput(
            placeholder="비워두면 역할 이름 사용",
            required=False,
            max_length=50,
        )
        self.r_emoji = discord.ui.TextInput(
            placeholder="예: 🎮 또는 <:custom:123456> (버튼만 추가 시 생략 가능)",
            max_length=100,
            required=False,
        )
        self.add_item(discord.ui.Label(text="기존 메시지 링크 또는 메시지 ID", component=self.msg_link_or_id))
        self.add_item(discord.ui.Label(text="지급할 역할 선택", component=self.role_select))
        self.add_item(discord.ui.Label(text="연결 방식", component=self.attach_mode))
        self.add_item(discord.ui.Label(text="버튼 이름 (선택 · 비우면 역할 이름)", component=self.r_btn_label))
        self.add_item(discord.ui.Label(text="이모지 (버튼만 추가 시 비워도 됨)", component=self.r_emoji))

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버에서만 실행 가능합니다.", ephemeral=True)
            return

        if not _is_admin_user(interaction.user, guild, interaction.client):
            await core.safe_send_response(interaction, "❌ 서버 관리자 또는 역할 관리 권한이 필요합니다.", ephemeral=True)
            return

        raw_msg_input = self.msg_link_or_id.value.strip()
        channel_id = None
        message_id = None

        # URL 파싱: https://discord.com/channels/guild_id/channel_id/message_id
        m_url = re.search(r"discord\.com/channels/\d+/(\d+)/(\d+)", raw_msg_input)
        if m_url:
            channel_id = int(m_url.group(1))
            message_id = int(m_url.group(2))
        elif raw_msg_input.isdigit():
            message_id = int(raw_msg_input)
            channel_id = interaction.channel_id
        else:
            await core.safe_send_response(interaction, "❌ 올바른 메시지 링크 또는 ID를 입력해 주세요.", ephemeral=True)
            return

        await core.safe_defer(interaction, ephemeral=True)
        channel = guild.get_channel(channel_id)
        if channel is None:
            try:
                channel = await guild.fetch_channel(channel_id)
            except Exception:
                channel = None
        if not isinstance(channel, discord.TextChannel):
            await core.safe_send_response(interaction, "❌ 이 서버의 텍스트 채널 메시지만 지정할 수 있습니다. 링크와 채널 권한을 확인해 주세요.", ephemeral=True)
            return

        try:
            target_msg = await channel.fetch_message(message_id)
        except Exception:
            await core.safe_send_response(interaction, "❌ 메시지를 찾을 수 없습니다. 링크와 채널 권한을 확인해 주세요.", ephemeral=True)
            return

        # 역할 선택기에서 역할 조회
        selected_role = self.role_select.values[0] if self.role_select.values else None
        target_role = guild.get_role(selected_role.id) if selected_role is not None else None
        if target_role is None and isinstance(selected_role, discord.Role):
            target_role = selected_role

        if not target_role:
            await core.safe_send_response(interaction, "❌ 선택한 역할을 찾을 수 없습니다.", ephemeral=True)
            return

        is_owner = bool(core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID)
        ok_hier, hier_reason = _check_caller_role_hierarchy(interaction.user, target_role, is_bot_owner=is_owner)
        if not ok_hier:
            await core.safe_send_response(interaction, hier_reason, ephemeral=True)
            return

        bot_member = await _safe_get_bot_member(guild, interaction.client.user)
        if not bot_member:
            await core.safe_send_response(interaction, "❌ 봇 멤버 정보를 조회하지 못했습니다. 잠시 후 다시 시도해 주세요.", ephemeral=True)
            return
        can_assign, reason = core.check_role_assignable(bot_member, target_role)
        if not can_assign:
            await core.safe_send_response(interaction, reason, ephemeral=True)
            return

        emoji_input = (self.r_emoji.value or "").strip()
        raw_mode = str(self.attach_mode.value or "").lower()
        if raw_mode in ("button", "emoji", "both"):
            attach_mode = raw_mode
        else:
            attach_mode = "emoji" if emoji_input else "button"

        if attach_mode in ("emoji", "both") and not emoji_input:
            await core.safe_send_response(
                interaction,
                "❌ 이모지 연결 방식에서는 사용할 이모지를 입력해야 합니다.\n"
                "-# 이모지 없이 연결하려면 연결 방식을 **`🔘 버튼으로 추가`** 로 선택해 주세요.",
                ephemeral=True,
            )
            return

        emoji_obj, emoji_disp, emoji_id = None, "", None
        if emoji_input:
            emoji_obj, emoji_disp, emoji_id = core.parse_emoji_for_reaction(emoji_input, guild)
            if not emoji_obj:
                await core.safe_send_response(interaction, "❌ 올바른 이모지를 입력해 주세요.", ephemeral=True)
                return

        btn_label = (self.r_btn_label.value or "").strip() or target_role.name
        mid_str = str(message_id)
        emoji_name = emoji_obj.name if hasattr(emoji_obj, "name") else str(emoji_obj or "")

        # ------------------------------------------------------------------
        # Path 1: 이모지 반응만 추가
        # ------------------------------------------------------------------
        if attach_mode == "emoji":
            role_payload = {
                "emoji": emoji_disp,
                "emoji_name": emoji_name,
                "emoji_id": emoji_id,
                "role_id": target_role.id,
                "role_name": target_role.name,
                "description": "",
            }

            def _attach_emoji_locked() -> tuple[bool, int]:
                with core._DATA_LOCK:
                    data = core.load_data()
                    rr_map = core.ensure_dict_path(data, "reaction_roles")
                    if mid_str not in rr_map:
                        rr_map[mid_str] = {
                            "guild_id": guild.id,
                            "channel_id": channel.id,
                            "title": "기존 메시지 반응 역할",
                            "description": "",
                            "mode": "multiple",
                            "trigger_mode": "emoji",
                            "roles": [],
                            "created_at": core.get_today_str(),
                            "creator_id": interaction.user.id,
                        }
                    cfg_local = rr_map[mid_str]
                    if int(cfg_local.get("guild_id", guild.id) or guild.id) != guild.id:
                        return False, -1
                    if any(int(r.get("role_id", 0) or 0) == target_role.id for r in cfg_local["roles"]):
                        return False, len(cfg_local["roles"])
                    new_ekey = _rr_emoji_key(role_payload)
                    if new_ekey and any(_rr_emoji_key(r) == new_ekey for r in cfg_local["roles"]):
                        return False, -2
                    if str(cfg_local.get("trigger_mode") or "both").lower() == "button":
                        cfg_local["trigger_mode"] = "both"
                    cfg_local["roles"].append(role_payload)
                    core.save_data(data)
                    return True, len(cfg_local["roles"])

            attached_ok, total_roles_cnt = await asyncio.to_thread(_attach_emoji_locked)
            if not attached_ok:
                if total_roles_cnt == -1:
                    await core.safe_send_response(interaction, "❌ 다른 서버에 등록된 반응역할 메시지는 수정할 수 없습니다.", ephemeral=True)
                elif total_roles_cnt == -2:
                    await core.safe_send_response(interaction, f"⚠️ 이미 해당 메시지에 바인딩된 이모지입니다: {emoji_disp}", ephemeral=True)
                else:
                    await core.safe_send_response(interaction, f"⚠️ 이미 해당 메시지에 바인딩된 역할입니다: `{target_role.name}`", ephemeral=True)
                return

            try:
                await target_msg.add_reaction(emoji_obj)
            except Exception as e:
                await core.safe_send_response(interaction, f"⚠️ DB에는 등록되었으나 메시지에 이모지 추가 실패: `{e}`", ephemeral=True)
                return

            await core.safe_send_response(
                interaction,
                (
                    f"✅ **기존 메시지에 반응역할을 추가했습니다.**\n\n"
                    f"• **메시지:** [👉 바로가기]({target_msg.jump_url})\n"
                    f"• **연결 방식:** `{_rr_trigger_mode_label('emoji')}`\n"
                    f"• **추가된 이모지:** {emoji_disp}\n"
                    f"• **지급 역할:** {target_role.mention} (`{target_role.name}`)\n"
                    f"• **총 등록 역할 수:** `{total_roles_cnt}개`"
                ),
                ephemeral=True,
            )
            return

        # ------------------------------------------------------------------
        # Path 2 / Path 3: 버튼만 또는 버튼 + 이모지 추가
        # ------------------------------------------------------------------
        bot_id = getattr(getattr(interaction.client, "user", None), "id", None)
        target_author_id = getattr(getattr(target_msg, "author", None), "id", None)
        is_bot_msg = bool(bot_id and target_author_id and int(target_author_id) == int(bot_id))
        _v2_comp_types = (
            getattr(discord.ComponentType, "container", 17),
            getattr(discord.ComponentType, "text_display", 10),
            getattr(discord.ComponentType, "section", 9),
            17, 10, 9,
        )
        is_v2_msg = core.is_v2_message(target_msg) or (
            not bool(getattr(target_msg, "content", None) or getattr(target_msg, "embeds", None))
            and any(getattr(c, "type", None) in _v2_comp_types for c in (getattr(target_msg, "components", None) or []))
        )
        g_icon_url = getattr(getattr(guild, "icon", None), "url", None)

        data_snap = await asyncio.to_thread(core.load_data)
        rr_snap = core.safe_get_dict(data_snap, "reaction_roles")
        existing_cfg_raw = rr_snap.get(mid_str)
        already_in_rr_map = isinstance(existing_cfg_raw, dict)
        cfg_snap = dict(existing_cfg_raw) if already_in_rr_map else {}
        if already_in_rr_map and int(cfg_snap.get("guild_id", guild.id) or guild.id) != guild.id:
            await core.safe_send_response(interaction, "❌ 다른 서버에 등록된 반응역할 메시지는 수정할 수 없습니다.", ephemeral=True)
            return

        role_btn_payload = {
            "emoji": emoji_disp if attach_mode == "both" else "",
            "emoji_name": emoji_name if attach_mode == "both" else "",
            "emoji_id": emoji_id if attach_mode == "both" else None,
            "button_emoji": emoji_disp,
            "button_label": btn_label,
            "style": "primary",
            "role_id": target_role.id,
            "role_name": target_role.name,
            "description": "",
        }

        # Path 2: 봇이 보낸 V1 메시지 또는 DB에 등록된 봇 V2 패널 -> 원본 메시지 직접 편집
        if is_bot_msg and (not is_v2_msg or already_in_rr_map):
            existing_roles = [dict(r) for r in (cfg_snap.get("roles") or []) if isinstance(r, dict)]
            panel_title = str(cfg_snap.get("title") or "🎭 역할 선택")
            panel_desc = str(cfg_snap.get("description") or "")
            panel_mode = str(cfg_snap.get("mode") or "multiple")
            show_list = cfg_snap.get("show_role_list")
            if show_list is None:
                show_list = bool(not panel_desc or len(panel_desc.strip()) < 15)

            if any(int(r.get("role_id", 0) or 0) == target_role.id for r in existing_roles):
                has_v2_container = any(
                    getattr(c, "type", None) in (getattr(discord.ComponentType, "container", 17), 17)
                    for c in (getattr(target_msg, "components", None) or [])
                )
                if is_v2_msg and already_in_rr_map and not has_v2_container:
                    v2_repair = ReactionRolePanelV2View(
                        existing_roles,
                        title=panel_title,
                        description=panel_desc,
                        mode=panel_mode,
                        guild_name=guild.name,
                        guild_icon_url=g_icon_url,
                        show_role_list=bool(show_list),
                        show_buttons=True,
                    )
                    try:
                        await core.edit_v2(target_msg, view=v2_repair)
                    except Exception as e:
                        await core.safe_send_response(interaction, f"⚠️ 역할 패널 UI 복구에 실패했습니다: `{e}`", ephemeral=True)
                        return
                    if hasattr(interaction.client, "add_view"):
                        try:
                            interaction.client.add_view(PersistentReactionRoleView(existing_roles), message_id=target_msg.id)
                        except Exception:
                            pass
                    await core.safe_send_response(
                        interaction,
                        (
                            f"✅ **사라졌던 역할 패널 카드 UI를 원래 내용으로 복구했습니다.**\n"
                            f"• **메시지:** [👉 바로가기]({target_msg.jump_url})\n"
                            f"• **등록 역할 수:** `{len(existing_roles)}개`"
                        ),
                        ephemeral=True,
                    )
                    return
                await core.safe_send_response(interaction, f"⚠️ 이미 해당 메시지에 바인딩된 역할입니다: `{target_role.name}`", ephemeral=True)
                return
            if attach_mode == "both":
                new_ekey = _rr_emoji_key(role_btn_payload)
                if new_ekey and any(_rr_emoji_key(r) == new_ekey for r in existing_roles):
                    await core.safe_send_response(interaction, f"⚠️ 이미 해당 메시지에 바인딩된 이모지입니다: {emoji_disp}", ephemeral=True)
                    return
            if len(existing_roles) >= 25:
                await core.safe_send_response(interaction, "❌ 하나의 메시지에는 최대 25개의 버튼까지만 추가할 수 있습니다.", ephemeral=True)
                return

            updated_roles = existing_roles + [role_btn_payload]
            prev_tm = str(cfg_snap.get("trigger_mode") or "both").lower() if already_in_rr_map else "button"
            new_tm = "both" if (attach_mode == "both" or prev_tm in ("emoji", "both")) else "button"

            try:
                if is_v2_msg:
                    v2_panel = ReactionRolePanelV2View(
                        updated_roles,
                        title=panel_title,
                        description=panel_desc,
                        mode=panel_mode,
                        guild_name=guild.name,
                        guild_icon_url=g_icon_url,
                        show_role_list=bool(show_list),
                        show_buttons=True,
                    )
                    await core.edit_v2(target_msg, view=v2_panel)
                else:
                    await target_msg.edit(view=PersistentReactionRoleView(updated_roles))
            except Exception as e:
                await core.safe_send_response(interaction, f"⚠️ 메시지에 버튼을 추가하지 못했습니다: `{e}`", ephemeral=True)
                return

            def _commit_inplace_locked() -> tuple[bool, int]:
                with core._DATA_LOCK:
                    data = core.load_data()
                    rr_map = core.ensure_dict_path(data, "reaction_roles")
                    if mid_str not in rr_map:
                        rr_map[mid_str] = {
                            "guild_id": guild.id,
                            "channel_id": channel.id,
                            "title": panel_title,
                            "description": panel_desc,
                            "mode": panel_mode if panel_mode in ("multiple", "unique") else "multiple",
                            "trigger_mode": new_tm,
                            "show_role_list": bool(show_list),
                            "roles": [],
                            "created_at": core.get_today_str(),
                            "creator_id": interaction.user.id,
                        }
                    cfg_local = rr_map[mid_str]
                    if int(cfg_local.get("guild_id", guild.id) or guild.id) != guild.id:
                        return False, -1
                    cur_roles = cfg_local.setdefault("roles", [])
                    if any(int(r.get("role_id", 0) or 0) == target_role.id for r in cur_roles):
                        return False, -3
                    if attach_mode == "both":
                        nek = _rr_emoji_key(role_btn_payload)
                        if nek and any(_rr_emoji_key(r) == nek for r in cur_roles):
                            return False, -2
                    if len(cur_roles) >= 25:
                        return False, -4
                    cur_roles.append(role_btn_payload)
                    cfg_local["trigger_mode"] = "both" if (
                        attach_mode == "both" or str(cfg_local.get("trigger_mode") or "both").lower() in ("emoji", "both")
                    ) else "button"
                    core.save_data(data)
                    return True, len(cur_roles)

            ok_save, total_roles_cnt = await asyncio.to_thread(_commit_inplace_locked)
            if not ok_save:
                if total_roles_cnt == -2:
                    await core.safe_send_response(interaction, f"⚠️ 이미 해당 메시지에 바인딩된 이모지입니다: {emoji_disp}", ephemeral=True)
                elif total_roles_cnt == -3:
                    await core.safe_send_response(interaction, f"⚠️ 이미 해당 메시지에 바인딩된 역할입니다: `{target_role.name}`", ephemeral=True)
                elif total_roles_cnt == -4:
                    await core.safe_send_response(interaction, "❌ 하나의 메시지에는 최대 25개의 버튼까지만 추가할 수 있습니다.", ephemeral=True)
                else:
                    await core.safe_send_response(interaction, "❌ 다른 서버에 등록된 반응역할 메시지는 수정할 수 없습니다.", ephemeral=True)
                return

            if hasattr(interaction.client, "add_view"):
                try:
                    interaction.client.add_view(PersistentReactionRoleView(updated_roles), message_id=target_msg.id)
                except Exception:
                    pass

            warn_txt = ""
            if attach_mode == "both" and emoji_obj:
                try:
                    await target_msg.add_reaction(emoji_obj)
                except Exception as e:
                    warn_txt = f"\n⚠️ 이모지 반응 추가 실패: `{e}`"

            em_line = f"• **이모지:** {emoji_disp}\n" if emoji_disp else ""
            await core.safe_send_response(
                interaction,
                (
                    f"✅ **기존 메시지에 역할 버튼을 직접 추가했습니다.**\n\n"
                    f"• **메시지:** [👉 바로가기]({target_msg.jump_url})\n"
                    f"• **연결 방식:** `{_rr_trigger_mode_label(new_tm)}`\n"
                    f"• **버튼 이름:** `{btn_label}`\n"
                    f"{em_line}"
                    f"• **지급 역할:** {target_role.mention} (`{target_role.name}`)\n"
                    f"• **총 등록 역할 수:** `{total_roles_cnt}개`{warn_txt}"
                ),
                ephemeral=True,
            )
            return

        # Path 3: 다른 유저의 메시지 (또는 미등록 V2 메시지) -> 답장 버튼 패널 생성/재사용 편집
        if attach_mode == "both" and already_in_rr_map:
            src_roles = cfg_snap.get("roles") or []
            if any(int(r.get("role_id", 0) or 0) == target_role.id for r in src_roles if isinstance(r, dict)):
                await core.safe_send_response(interaction, f"⚠️ 이미 원본 메시지에 바인딩된 역할입니다: `{target_role.name}`", ephemeral=True)
                return
            nek = _rr_emoji_key(role_btn_payload)
            if nek and any(_rr_emoji_key(r) == nek for r in src_roles if isinstance(r, dict)):
                await core.safe_send_response(interaction, f"⚠️ 이미 원본 메시지에 바인딩된 이모지입니다: {emoji_disp}", ephemeral=True)
                return

        linked_reply_mid: Optional[int] = None
        if already_in_rr_map and cfg_snap.get("button_reply_message_id"):
            try:
                linked_reply_mid = int(cfg_snap["button_reply_message_id"])
            except (TypeError, ValueError):
                linked_reply_mid = None
        if not linked_reply_mid:
            for cand_mid_s, cand_cfg in rr_snap.items():
                if not isinstance(cand_cfg, dict):
                    continue
                if (
                    int(cand_cfg.get("guild_id", 0) or 0) == guild.id
                    and int(cand_cfg.get("channel_id", 0) or 0) == channel.id
                    and int(cand_cfg.get("source_message_id", 0) or 0) == message_id
                    and str(cand_mid_s).isdigit()
                ):
                    linked_reply_mid = int(cand_mid_s)
                    break

        existing_reply_msg = None
        if linked_reply_mid:
            try:
                existing_reply_msg = await channel.fetch_message(linked_reply_mid)
            except Exception:
                existing_reply_msg = None

        btn_only_payload = {
            "emoji": "",
            "emoji_name": "",
            "emoji_id": None,
            "button_emoji": emoji_disp,
            "button_label": btn_label,
            "style": "primary",
            "role_id": target_role.id,
            "role_name": target_role.name,
            "description": "",
        }

        reused_reply = False
        reply_roles_final: list[dict] = []
        if existing_reply_msg is not None and str(existing_reply_msg.id) in rr_snap:
            reply_cfg = dict(rr_snap.get(str(existing_reply_msg.id)) or {})
            reply_roles = [dict(r) for r in (reply_cfg.get("roles") or []) if isinstance(r, dict)]
            if any(int(r.get("role_id", 0) or 0) == target_role.id for r in reply_roles):
                await core.safe_send_response(interaction, f"⚠️ 이미 연결된 버튼 패널에 등록된 역할입니다: `{target_role.name}`", ephemeral=True)
                return
            if len(reply_roles) >= 25:
                await core.safe_send_response(interaction, "❌ 연결된 버튼 패널에는 최대 25개까지만 버튼을 추가할 수 있습니다.", ephemeral=True)
                return
            reply_roles_final = reply_roles + [btn_only_payload]
            v2_reply = ReactionRolePanelV2View(
                reply_roles_final,
                title=str(reply_cfg.get("title") or "🎭 역할 선택"),
                description=str(reply_cfg.get("description") or ""),
                mode=str(reply_cfg.get("mode") or "multiple"),
                guild_name=guild.name,
                guild_icon_url=g_icon_url,
                show_role_list=False,
                show_buttons=True,
            )
            try:
                await core.edit_v2(existing_reply_msg, view=v2_reply)
            except Exception as e:
                await core.safe_send_response(interaction, f"⚠️ 기존 답장 버튼 패널 수정 실패: `{e}`", ephemeral=True)
                return
            btn_msg = existing_reply_msg
            reused_reply = True
        else:
            reply_roles_final = [btn_only_payload]
            v2_reply = ReactionRolePanelV2View(
                reply_roles_final,
                title="🎭 역할 선택",
                description="",
                mode="multiple",
                guild_name=guild.name,
                guild_icon_url=g_icon_url,
                show_role_list=False,
                show_buttons=True,
            )
            try:
                btn_msg = await core.send_v2(channel, view=v2_reply, reference=target_msg, mention_author=False)
            except Exception as e:
                await core.safe_send_response(interaction, core.format_user_error(e, action="답장 버튼 패널 전송"), ephemeral=True)
                return

        reply_mid_str = str(btn_msg.id)

        def _commit_reply_and_source_locked() -> int:
            with core._DATA_LOCK:
                data = core.load_data()
                rr_map = core.ensure_dict_path(data, "reaction_roles")
                if reused_reply and reply_mid_str in rr_map and isinstance(rr_map[reply_mid_str], dict):
                    r_cfg = rr_map[reply_mid_str]
                    r_roles = r_cfg.setdefault("roles", [])
                    if not any(int(r.get("role_id", 0) or 0) == target_role.id for r in r_roles):
                        r_roles.append(btn_only_payload)
                    r_cfg["trigger_mode"] = "button"
                    r_cfg["source_message_id"] = int(message_id)
                    total_btn_cnt = len(r_roles)
                else:
                    core.save_reaction_role_entry(
                        data=data,
                        message_id=btn_msg.id,
                        guild_id=guild.id,
                        channel_id=channel.id,
                        roles=[btn_only_payload],
                        title="🎭 역할 선택",
                        description="",
                        mode="multiple",
                        creator_id=interaction.user.id,
                        trigger_mode="button",
                        show_role_list=False,
                        source_message_id=message_id,
                    )
                    total_btn_cnt = 1

                if attach_mode == "both":
                    if mid_str not in rr_map or not isinstance(rr_map[mid_str], dict):
                        rr_map[mid_str] = {
                            "guild_id": guild.id,
                            "channel_id": channel.id,
                            "title": "기존 메시지 반응 역할",
                            "description": "",
                            "mode": "multiple",
                            "trigger_mode": "emoji",
                            "roles": [],
                            "created_at": core.get_today_str(),
                            "creator_id": interaction.user.id,
                        }
                    src_cfg = rr_map[mid_str]
                    src_cfg["button_reply_message_id"] = int(btn_msg.id)
                    s_roles = src_cfg.setdefault("roles", [])
                    emoji_role_entry = {
                        "emoji": emoji_disp,
                        "emoji_name": emoji_name,
                        "emoji_id": emoji_id,
                        "role_id": target_role.id,
                        "role_name": target_role.name,
                        "description": "",
                    }
                    nek_s = _rr_emoji_key(emoji_role_entry)
                    if not any(int(r.get("role_id", 0) or 0) == target_role.id for r in s_roles) and (
                        not nek_s or not any(_rr_emoji_key(r) == nek_s for r in s_roles)
                    ):
                        s_roles.append(emoji_role_entry)
                elif mid_str in rr_map and isinstance(rr_map[mid_str], dict):
                    rr_map[mid_str]["button_reply_message_id"] = int(btn_msg.id)

                core.save_data(data)
                return total_btn_cnt

        total_btn_cnt = await asyncio.to_thread(_commit_reply_and_source_locked)
        if hasattr(interaction.client, "add_view"):
            try:
                interaction.client.add_view(PersistentReactionRoleView(reply_roles_final), message_id=btn_msg.id)
            except Exception:
                pass

        warn_txt = ""
        if attach_mode == "both" and emoji_obj:
            try:
                await target_msg.add_reaction(emoji_obj)
            except Exception as e:
                warn_txt = f"\n⚠️ 원본 메시지 이모지 반응 추가 실패: `{e}`"

        action_note = (
            "기존 답장 버튼 패널에 새 버튼을 이어서 추가했습니다."
            if reused_reply
            else "Discord 정책상 다른 사람의 메시지는 직접 수정할 수 없어, 답장 형태로 역할 버튼 패널을 연결했습니다. (같은 메시지에 추가 연결하면 이 패널에 버튼이 이어서 붙습니다.)"
        )
        em_line = f"• **이모지:** {emoji_disp}\n" if (attach_mode == "both" and emoji_disp) else ""
        await core.safe_send_response(
            interaction,
            (
                f"✅ **{action_note}**\n\n"
                f"• **원본 메시지:** [👉 바로가기]({target_msg.jump_url})\n"
                f"• **버튼 패널:** [👉 바로가기]({getattr(btn_msg, 'jump_url', target_msg.jump_url)})\n"
                f"• **연결 방식:** `{_rr_trigger_mode_label(attach_mode)}`\n"
                f"• **버튼 이름:** `{btn_label}`\n"
                f"{em_line}"
                f"• **지급 역할:** {target_role.mention} (`{target_role.name}`)\n"
                f"• **패널 버튼 수:** `{total_btn_cnt}개`{warn_txt}"
            ),
            ephemeral=True,
        )


class ReactionRoleListView(core.SafeView):
    _v2_hero_cta = ("cleanup_dead_btn",)
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    """현재 서버에 등록된 반응역할 목록 열람 및 삭제 지원 뷰"""
    def __init__(self, guild_id: int = 0, entries: Optional[list[tuple[str, dict]]] = None):
        super().__init__(timeout=300)
        self.guild_id = int(guild_id or 0)
        self.entries = list(entries) if entries is not None else []
        self.page = 0
        self.page_size = 5
        self._update_components()

    def _restore_from_message(self, interaction: discord.Interaction):
        if not self.guild_id and interaction.guild_id:
            self.guild_id = interaction.guild_id
        if not self.entries and self.guild_id:
            self.entries = list(core.get_guild_reaction_roles(core.get_cached_data_ro(), self.guild_id).items())
        msg = getattr(interaction, "message", None)
        restored_page = 0
        if msg:
            found_comp = False
            rows = core.flatten_v2_action_rows(msg) or (getattr(msg, "components", None) or [])
            for row_comp in rows:
                for child in (getattr(row_comp, "children", None) or []):
                    lbl = str(getattr(child, "label", "") or "")
                    m = re.search(r"📄\s*(\d+)\s*/\s*(\d+)", lbl)
                    if m:
                        restored_page = max(0, int(m.group(1)) - 1)
                        found_comp = True
                        break
                if found_comp:
                    break
            if not found_comp:
                msg_text = core.extract_message_text(msg)
                mf = re.search(r"`#(\d+)`", msg_text)
                if mf:
                    restored_page = max(0, (int(mf.group(1)) - 1) // self.page_size)
        self.page = max(0, min(self.max_page, restored_page))
        self._update_components()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not _is_admin_user(interaction.user, interaction.guild, interaction.client):
            await core.safe_send_response(interaction, "❌ 관리자 또는 역할 관리 권한이 있는 멤버만 반응역할 목록을 관리할 수 있습니다.", ephemeral=True)
            return False
        return True

    @property
    def max_page(self) -> int:
        return max(0, (len(self.entries) - 1) // self.page_size)

    def _update_components(self):
        self.prev_btn.disabled = (self.page <= 0)
        self.next_btn.disabled = (self.page >= self.max_page)
        self.page_indicator.label = f"📄 {self.page + 1} / {self.max_page + 1}"

        # 삭제 드롭다운 옵션 갱신
        start = self.page * self.page_size
        chunk = self.entries[start:start + self.page_size]
        if not chunk:
            self.delete_select.options = [discord.SelectOption(label="등록된 반응역할 없음", value="NONE")]
            self.delete_select.disabled = True
        else:
            opts = []
            for mid, cfg in chunk:
                r_cnt = len(cfg.get("roles", []))
                opts.append(discord.SelectOption(
                    label=f"{cfg.get('title', '반응역할')} ({r_cnt}개 역할)"[:95],
                    value=mid,
                    description=f"ID: {mid} | 채널: {cfg.get('channel_id')}"[:95],
                    emoji="🗑️"
                ))
            self.delete_select.options = opts
            self.delete_select.disabled = False

        core.sync_page_number_buttons(
            self,
            current_page=self.page,
            total_pages=self.max_page + 1,
            row=2,
            on_select=self._on_page_num_selected,
            zero_indexed=True,
            max_buttons=5,
            active_style=discord.ButtonStyle.primary,
            custom_id_prefix="norosi:RRoleList:p",
        )

    async def _on_page_num_selected(self, interaction: discord.Interaction, target_page: int):
        self.page = max(0, min(target_page, self.max_page))
        self._update_components()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    def build_embed(self) -> discord.Embed:
        embed = discord.Embed(
            title="📋 서버 등록 반응역할 목록",
            description=f"활성화된 반응역할 총 **`{len(self.entries)}개`**",
            color=discord.Color.teal()
        )

        if not self.entries:
            embed.description = "📭 현재 서버에 등록된 반응역할이 없습니다."
            return embed

        start = self.page * self.page_size
        chunk = self.entries[start:start + self.page_size]

        for idx, (mid, cfg) in enumerate(chunk, start=start + 1):
            ch_id = cfg.get("channel_id")
            roles_p = []
            for r in cfg.get("roles", []):
                em_p = r.get("button_emoji") or r.get("emoji")
                if em_p:
                    roles_p.append(f"{em_p} <@&{r['role_id']}>")
                else:
                    b_lbl = str(r.get("button_label") or r.get("role_name") or "버튼").replace("`", "")
                    roles_p.append(f"🔘 `{b_lbl}` <@&{r['role_id']}>")
            roles_text = " • ".join(roles_p) if roles_p else "*(역할 없음)*"

            jump_link = f"https://discord.com/channels/{self.guild_id}/{ch_id}/{mid}"
            tm_lbl = _rr_trigger_mode_label(cfg.get("trigger_mode", "both"))
            mode_lbl = "단일 선택" if cfg.get("mode") == "unique" else "다중 선택"
            field_val = (
                f"• **채널:** <#{ch_id}> ([🔗 메시지 바로가기]({jump_link}))\n"
                f"• **방식:** `{tm_lbl}` · **모드:** `{mode_lbl}`\n"
                f"• **배정 역할:** {roles_text}\n"
                f"• **등록일:** `{cfg.get('created_at', '-')}`"
            )
            if len(field_val) > 1020:
                field_val = field_val[:1017] + "..."
            embed.add_field(
                name=f"`#{idx:02d}` 🎭 {cfg.get('title', '반응역할')} (메시지 ID: `{mid}`)"[:256],
                value=field_val,
                inline=False
            )

        return embed

    @discord.ui.select(placeholder="🗑️ 등록 해제할 반응역할 메시지를 선택하세요...", row=0, options=[discord.SelectOption(label="없음", value="NONE")])
    async def delete_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        val = select.values[0]
        if val == "NONE":
            await core.safe_defer(interaction)
            return

        await core.safe_defer(interaction, ephemeral=True)
        gid = interaction.guild.id if interaction.guild else self.guild_id
        ok = await asyncio.to_thread(_remove_rr_entry_locked, int(val), gid)
        if ok:
            self.entries = [e for e in self.entries if e[0] != val]
            self.page = min(self.page, self.max_page)
            self._update_components()
            await core.safe_edit_response(interaction, content=f"✅ 메시지 ID `{val}`의 반응역할 등록을 해제했습니다.",
                embed=self.build_embed(),
                view=self
            )
        else:
            await core.safe_send_response(interaction, "ℹ️ 이미 삭제되었거나 이 서버에서 찾을 수 없는 반응역할입니다.", ephemeral=True)

    @discord.ui.button(label="◀ 이전", style=discord.ButtonStyle.secondary, row=1)
    async def prev_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = max(0, self.page - 1)
        self._update_components()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="📄 1 / 1", style=discord.ButtonStyle.secondary, disabled=True, row=1)
    async def page_indicator(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)

    @discord.ui.button(label="다음 ▶", style=discord.ButtonStyle.secondary, row=1)
    async def next_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = min(self.max_page, self.page + 1)
        self._update_components()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🧹 죽은 연결 정리", style=discord.ButtonStyle.danger, row=1)
    async def cleanup_dead_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild or not _is_admin_user(interaction.user, interaction.guild, interaction.client):
            await core.safe_send_response(interaction, "❌ 서버 관리자 또는 역할 관리 권한이 필요합니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        dead_mids: list[str] = []
        for mid, cfg in list(self.entries):
            ch_id = cfg.get("channel_id")
            if not ch_id:
                dead_mids.append(str(mid))
                continue
            ch_id_int = int(ch_id)
            ch = (
                interaction.guild.get_channel_or_thread(ch_id_int)
                if hasattr(interaction.guild, "get_channel_or_thread")
                else interaction.guild.get_channel(ch_id_int)
            )
            if ch is None:
                try:
                    ch = await interaction.guild.fetch_channel(ch_id_int)
                except discord.NotFound:
                    dead_mids.append(str(mid))
                    continue
                except Exception:
                    continue
            try:
                await ch.fetch_message(int(mid))
            except discord.NotFound:
                dead_mids.append(str(mid))
            except Exception:
                pass

        if not dead_mids:
            await core.safe_send_response(interaction, "✅ 모든 반응역할 메시지가 유효합니다. 정리할 항목이 없습니다.", ephemeral=True)
            return

        def _prune_dead():
            with core._DATA_LOCK:
                d = core.load_data()
                removed_cnt = 0
                for dm in dead_mids:
                    if core.remove_reaction_role_entry(d, int(dm)):
                        removed_cnt += 1
                if removed_cnt:
                    core.save_data(d)
                return removed_cnt

        cnt = await asyncio.to_thread(_prune_dead)
        dead_set = set(dead_mids)
        self.entries = [e for e in self.entries if str(e[0]) not in dead_set]
        self.page = min(self.page, self.max_page)
        self._update_components()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        await core.safe_send_response(interaction, f"🧹 삭제된 채널·메시지 반응역할 `{cnt}건`을 정리했습니다.", ephemeral=True)


class ReactionRoleStudioView(core.SafeView):
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_hero_cta = ("quick_button_panel_btn",)
    _v2_overflow_menus = (
        {
            "row": 0,
            "groups": (
                ("⚙️ 역할 관리 도구", ("check_perms_btn", "open_auto_role_btn", "open_bulk_role_btn", "refresh_btn")),
            ),
        },
    )
    _v2_overflow_descriptions = {
        "check_perms_btn": "봇의 역할 관리 권한 상태를 점검합니다.",
        "open_auto_role_btn": "신규 멤버 자동 역할 부여를 설정합니다.",
        "open_bulk_role_btn": "서버 전체 멤버에게 역할을 지급·제거합니다.",
        "refresh_btn": "현재 스튜디오 상태를 새로고침합니다.",
    }
    """서버 관리자용 반응역할 종합 메인 스튜디오 뷰"""
    def __init__(self, guild: Optional[discord.Guild] = None, author: Optional[discord.Member] = None):
        super().__init__(timeout=600)
        self.guild = guild
        self.author = author

    def _restore_from_message(self, interaction: discord.Interaction):
        self.guild = self.guild or interaction.guild

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not _is_admin_user(interaction.user, interaction.guild, interaction.client):
            await core.safe_send_response(interaction, "❌ 관리자 또는 역할 관리 권한이 있는 멤버만 반응역할 스튜디오를 조작할 수 있습니다.", ephemeral=True)
            return False
        return True

    def build_dashboard_embed(self) -> discord.Embed:
        data = core.get_cached_data_ro()
        gid = self.guild.id if self.guild else 0
        gname = self.guild.name if self.guild else "서버"
        guild_rr = core.get_guild_reaction_roles(data, gid) if gid else {}
        total_panels = len(guild_rr)
        total_roles = sum(len(c.get("roles", [])) for c in guild_rr.values())
        w_cfg = community_core.get_welcome_config(data, gid) if gid else {}
        ar_ids = w_cfg.get("auto_role_ids") or []
        ar_state = "🟢 ON" if (w_cfg.get("auto_role_enabled", True) and ar_ids) else ("🔴 OFF" if ar_ids else "⚪ 미설정")

        return discord.Embed(
            title="🎭 역할 관리 & 반응 역할 스튜디오",
            description=(
                f"📊 **{gname}** 현황\n"
                f"• 활성 반응역할 패널: **`{total_panels}개`** · 배정 역할: **`{total_roles}개`**\n"
                f"• 신규 입장 자동 역할: **{ar_state}** (`{len(ar_ids)}개`)\n"
                f"• 아래 버튼으로 반응역할, 신규 입장 자동 역할, 역할 전체 지급/제거를 바로 설정할 수 있습니다."
            ),
            color=discord.Color.from_rgb(114, 137, 218),
            timestamp=datetime.datetime.now(core.KST)
        )

    @discord.ui.button(label="🚀 간편 역할 버튼 패널", style=discord.ButtonStyle.primary, row=0)
    async def quick_button_panel_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, QuickRoleButtonModal())

    @discord.ui.button(label="➕ 새 패널 발행", style=discord.ButtonStyle.success, row=0)
    async def create_panel_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, ReactionRolePanelModal(self))

    @discord.ui.button(label="🔗 기존 메시지에 연결", style=discord.ButtonStyle.secondary, row=0)
    async def attach_existing_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, AttachExistingMessageModal(self))

    @discord.ui.button(label="📋 등록 목록 & 관리", style=discord.ButtonStyle.secondary, row=1)
    async def list_panels_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        guild = self.guild or interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버 정보를 확인할 수 없습니다.", ephemeral=True)
            return
        data = await asyncio.to_thread(core.load_data)
        guild_rr = core.get_guild_reaction_roles(data, guild.id)
        entries = list(guild_rr.items())
        list_view = ReactionRoleListView(guild.id, entries)
        await core.safe_send_response(interaction, embed=list_view.build_embed(), view=list_view, ephemeral=True)

    @discord.ui.button(label="🛡️ 봇 권한 상태 점검", style=discord.ButtonStyle.secondary, row=1)
    async def check_perms_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        guild = self.guild or interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버 정보를 확인할 수 없습니다.", ephemeral=True)
            return
        bot_member = await _safe_get_bot_member(guild, interaction.client.user)
        if not bot_member:
            await core.safe_send_response(interaction, "❌ 봇 멤버 정보를 조회하지 못했습니다. 잠시 후 다시 시도해 주세요.", ephemeral=True)
            return
        has_manage_roles = bot_member.guild_permissions.manage_roles
        top_role = bot_member.top_role

        status_icon = "✅ 정상" if has_manage_roles else "🚨 역할 관리 권한 필요"
        desc = (
            f"• **'역할 관리' 권한:** {status_icon}\n"
            f"• **봇의 최고 역할:** {getattr(top_role, 'mention', '@everyone')} (`{getattr(top_role, 'name', '@everyone')}` / 서열 `{getattr(top_role, 'position', 0)}`)"
        )
        if not has_manage_roles:
            desc += (
                "\n\n💡 **확인 사항:**\n"
                "1. 서버 설정 → [역할]에서 봇 역할이 부여할 역할보다 위에 있어야 합니다.\n"
                "2. 봇에게 '메시지에 반응 추가하기' 및 '외부 이모지 사용' 권한이 필요합니다."
            )

        embed = discord.Embed(
            title="🛡️ 봇 역할 관리 권한 진단",
            description=desc,
            color=discord.Color.green() if has_manage_roles else discord.Color.red()
        )
        await core.safe_send_response(interaction, embed=embed, ephemeral=True)

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=1)
    async def refresh_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.guild and interaction.guild:
            self.guild = interaction.guild
        await core.safe_edit_response(interaction, embed=self.build_dashboard_embed(), view=self)

    @discord.ui.button(label="✨ 자동 역할 설정", style=discord.ButtonStyle.success, row=2)
    async def open_auto_role_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = self.guild or interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        cfg = community_core.get_welcome_config(data, guild.id)
        ar_view = AutoRoleConfigView(interaction.user.id, guild, cfg)
        await core.safe_send_response(interaction, embed=ar_view.build_embed(), view=ar_view, ephemeral=True)

    @discord.ui.button(label="👥 역할 전체 지급·제거", style=discord.ButtonStyle.primary, row=2)
    async def open_bulk_role_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = self.guild or interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        await _ensure_guild_members(guild)
        bulk_view = BulkRoleManageView(guild=guild, author=interaction.user)
        await core.safe_send_response(interaction, embed=bulk_view.build_embed(), view=bulk_view, ephemeral=True)


# ==========================================
# 👥 역할 전체 지급 / 전체 제거 엔진 & 자동 역할 지급 패널
# ==========================================
BULK_ROLE_SCOPE_ORDER: tuple[str, ...] = ("humans", "all", "bots")
BULK_ROLE_SCOPE_META: dict[str, tuple[str, str]] = {
    "humans": ("👤 일반 멤버만 (봇 제외)", "일반 멤버"),
    "all": ("🌐 전체 멤버 (봇 포함)", "전체 멤버"),
    "bots": ("🤖 봇만", "봇"),
}
BULK_ROLE_CHOICE_TO_SCOPE: dict[str, str] = {
    "일반 멤버만 (봇 제외)": "humans",
    "전체 (봇 포함)": "all",
    "봇만": "bots",
}
_ACTIVE_BULK_ROLE_JOBS: dict[int, dict] = {}


def format_bulk_role_scope_label(target_scope: str) -> str:
    return BULK_ROLE_SCOPE_META.get(target_scope, BULK_ROLE_SCOPE_META["humans"])[0]


def filter_bulk_role_targets(
    members: list,
    role: discord.Role,
    action: str,
    target_scope: str = "humans",
) -> tuple[list, int, int]:
    """
    서버 멤버 목록에서 일괄 역할 지급/제거 대상 멤버를 선별합니다.
    반환값: (실제_작업_대상_멤버_목록, 이미_보유_또는_미보유_건너뜀_수, 대상_범위_제외_수)
    """
    scope = target_scope if target_scope in BULK_ROLE_SCOPE_META else "humans"
    act = "remove" if str(action).lower() == "remove" else "add"
    target_rid = int(getattr(role, "id", 0) or 0)

    targets: list = []
    skipped_already = 0
    skipped_scope = 0

    for member in members or []:
        is_bot = bool(getattr(member, "bot", False))
        if scope == "humans" and is_bot:
            skipped_scope += 1
            continue
        if scope == "bots" and not is_bot:
            skipped_scope += 1
            continue

        m_roles = getattr(member, "roles", None) or []
        has_role = any(int(getattr(r, "id", 0) or 0) == target_rid for r in m_roles)
        if act == "add":
            if has_role:
                skipped_already += 1
            else:
                targets.append(member)
        else:
            if has_role:
                targets.append(member)
            else:
                skipped_already += 1

    return targets, skipped_already, skipped_scope


def cancel_bulk_role_job(guild_id: int) -> bool:
    job = _ACTIVE_BULK_ROLE_JOBS.get(int(guild_id))
    if not job:
        return False
    job["cancelled"] = True
    return True


def _make_bulk_progress_bar(done: int, total: int, width: int = 12) -> str:
    if total <= 0:
        return "█" * width + " `100%`"
    ratio = max(0.0, min(1.0, done / total))
    filled = int(round(ratio * width))
    pct = int(round(ratio * 100))
    return f"{'█' * filled}{'░' * (width - filled)} `{pct}%`"


async def _ensure_guild_members(guild: Optional[discord.Guild]) -> list:
    if not guild:
        return []
    try:
        if not getattr(guild, "chunked", True) and hasattr(guild, "chunk"):
            await guild.chunk(cache=True)
    except Exception:
        pass
    return list(getattr(guild, "members", None) or [])


async def _validate_bulk_role_permission(
    guild: Optional[discord.Guild],
    actor: discord.abc.User,
    bot_user: Optional[discord.abc.User],
    role: discord.Role,
    *,
    context: str = "역할 일괄 관리",
) -> tuple[bool, str]:
    if not guild:
        return False, "❌ 서버 채널에서만 사용할 수 있습니다."
    is_owner = bool(core.BOT_OWNER_ID and getattr(actor, "id", 0) == core.BOT_OWNER_ID)
    ok_hier, hier_msg = _check_caller_role_hierarchy(actor, role, is_bot_owner=is_owner, context=context)
    if not ok_hier:
        return False, hier_msg
    bot_member = await _safe_get_bot_member(guild, bot_user)
    if not bot_member:
        return False, "❌ 봇 멤버 정보를 조회하지 못했습니다. 잠시 후 다시 시도해 주세요."
    can_assign, bot_reason = core.check_role_assignable(bot_member, role)
    if not can_assign:
        return False, f"⚠️ `{role.name}` 검증 실패: {bot_reason}"
    return True, "OK"


class BulkRoleProgressView(core.SafeView):
    """진행 중인 역할 전체 지급/제거 작업을 중지할 수 있는 컨트롤 뷰"""

    def __init__(self, guild_id: int = 0, author_id: int = 0):
        super().__init__(timeout=900)
        self.guild_id = int(guild_id or 0)
        self.author_id = int(author_id or 0)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if interaction.user.id == self.author_id:
            return True
        if interaction.guild and isinstance(interaction.user, discord.Member):
            if interaction.user.guild_permissions.administrator or interaction.user.guild_permissions.manage_roles:
                return True
        if core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID:
            return True
        await core.safe_send_response(interaction, "❌ 작업을 시작한 관리자 또는 역할 관리 권한자만 중지할 수 있습니다.", ephemeral=True)
        return False

    @discord.ui.button(label="🛑 작업 중지", style=discord.ButtonStyle.danger, row=0)
    async def stop_job_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        gid = self.guild_id or (interaction.guild.id if interaction.guild else 0)
        if cancel_bulk_role_job(gid):
            button.disabled = True
            button.label = "🛑 중지 요청됨..."
            await core.safe_edit_response(interaction, view=self)
            await core.safe_send_response(interaction, "🛑 진행 중인 역할 일괄 작업에 중지 요청을 보냈습니다.", ephemeral=True)
        else:
            button.disabled = True
            await core.safe_edit_response(interaction, view=self)
            await core.safe_send_response(interaction, "ℹ️ 이미 완료되었거나 진행 중인 작업이 없습니다.", ephemeral=True)


async def _execute_bulk_role_job(
    interaction: discord.Interaction,
    *,
    guild: discord.Guild,
    actor: discord.abc.User,
    roles_list: list[discord.Role],
    action: str,
    target_scope: str = "humans",
    delay_sec: float = 0.35,
    edit_original: bool = True,
    only_roleless: bool = False,
    roleless_only_ids: Optional[set[int]] = None,
) -> dict:
    """서버 멤버 전체를 대상으로 역할을 일괄 지급하거나 일괄 제거합니다."""
    act = "remove" if str(action).lower() == "remove" else "add"
    act_title = "역할 전체 제거" if act == "remove" else ("무역할 멤버 자동 역할 지급" if only_roleless else "역할 전체 지급")
    act_emoji = "🗑️" if act == "remove" else "✅"
    scope_label = format_bulk_role_scope_label(target_scope)

    valid_roles: list[discord.Role] = []
    seen_rids: set[int] = set()
    for r in roles_list or []:
        if not r or r.id in seen_rids:
            continue
        ok, err_msg = await _validate_bulk_role_permission(
            guild, actor, getattr(interaction.client, "user", None), r, context=act_title
        )
        if not ok:
            if edit_original:
                await core.safe_edit_response(interaction, content=err_msg, embed=None, view=None)
            else:
                await core.safe_send_response(interaction, err_msg, ephemeral=True)
            return {"ok": False, "error": err_msg, "success": 0, "skipped": 0, "failed": 0, "cancelled": False}
        seen_rids.add(r.id)
        valid_roles.append(r)

    if not valid_roles:
        msg = "❌ 처리할 유효한 역할이 없습니다."
        if edit_original:
            await core.safe_edit_response(interaction, content=msg, embed=None, view=None)
        else:
            await core.safe_send_response(interaction, msg, ephemeral=True)
        return {"ok": False, "error": msg, "success": 0, "skipped": 0, "failed": 0, "cancelled": False}

    if guild.id in _ACTIVE_BULK_ROLE_JOBS:
        msg = "⏳ 이 서버에서 이미 역할 일괄 작업이 진행 중입니다. 완료되거나 중지된 후 다시 시도해 주세요."
        if edit_original:
            await core.safe_edit_response(interaction, content=msg, embed=None, view=None)
        else:
            await core.safe_send_response(interaction, msg, ephemeral=True)
        return {"ok": False, "error": msg, "success": 0, "skipped": 0, "failed": 0, "cancelled": False}

    job_state = {
        "guild_id": guild.id,
        "author_id": getattr(actor, "id", 0),
        "action": act,
        "cancelled": False,
        "started_at": time.monotonic(),
    }
    _ACTIVE_BULK_ROLE_JOBS[guild.id] = job_state

    try:
        members = await _ensure_guild_members(guild)
        work_items: list[tuple[discord.Member, list[discord.Role]]] = []
        skipped_already = 0
        skipped_scope = 0
        valid_id_set = {r.id for r in valid_roles}
        if not only_roleless:
            roleless_set: set[int] = set()
        elif roleless_only_ids is not None:
            roleless_set = {int(rid) for rid in roleless_only_ids if str(rid or "").isdigit()}
        else:
            roleless_set = set(valid_id_set)
        ignored_for_roleless = valid_id_set | roleless_set

        def _has_other_normal_role(member_obj: discord.Member) -> bool:
            return any(
                (not getattr(r, "is_default", lambda: False)())
                and (not getattr(r, "managed", False))
                and (int(getattr(r, "id", 0) or 0) not in ignored_for_roleless)
                for r in (getattr(member_obj, "roles", None) or [])
            )

        if len(valid_roles) == 1:
            single_role = valid_roles[0]
            targets, skipped_already, skipped_scope = filter_bulk_role_targets(
                members, single_role, act, target_scope=target_scope
            )
            if only_roleless and act == "add" and single_role.id in roleless_set:
                filtered_targets: list[discord.Member] = []
                for m in targets:
                    if _has_other_normal_role(m):
                        skipped_already += 1
                    else:
                        filtered_targets.append(m)
                targets = filtered_targets
            work_items = [(m, [single_role]) for m in targets]
        else:
            scope = target_scope if target_scope in BULK_ROLE_SCOPE_META else "humans"
            for m in members:
                is_bot = bool(getattr(m, "bot", False))
                if scope == "humans" and is_bot:
                    skipped_scope += 1
                    continue
                if scope == "bots" and not is_bot:
                    skipped_scope += 1
                    continue
                has_other = bool(only_roleless and act == "add" and _has_other_normal_role(m))
                m_rids = {int(getattr(r, "id", 0) or 0) for r in (getattr(m, "roles", None) or [])}
                delta = [
                    r
                    for r in valid_roles
                    if (
                        r.id in m_rids
                        if act == "remove"
                        else (r.id not in m_rids and not (has_other and r.id in roleless_set))
                    )
                ]
                if delta:
                    work_items.append((m, delta))
                else:
                    skipped_already += 1

        roles_disp = ", ".join(r.mention for r in valid_roles)
        skip_label = "미보유(건너뜀)" if act == "remove" else "이미 보유(건너뜀)"

        if not work_items:
            empty_embed = discord.Embed(
                title=f"ℹ️ {act_title} — 처리할 대상이 없습니다",
                description=(
                    f"• **대상 역할:** {roles_disp}\n"
                    f"• **적용 범위:** {scope_label}\n"
                    f"• **{skip_label}:** `{skipped_already:,}명`\n"
                    f"• **범위 외 제외:** `{skipped_scope:,}명`"
                ),
                color=discord.Color.light_grey(),
                timestamp=datetime.datetime.now(core.KST),
            )
            if edit_original:
                await core.safe_edit_response(interaction, content=None, embed=empty_embed, view=None)
            else:
                await core.safe_send_response(interaction, embed=empty_embed, ephemeral=True)
            return {
                "ok": True,
                "success": 0,
                "skipped": skipped_already,
                "skipped_scope": skipped_scope,
                "failed": 0,
                "cancelled": False,
            }

        total_targets = len(work_items)
        success_cnt = 0
        failed_cnt = 0
        failed_samples: list[str] = []
        aborted_forbidden = False
        progress_view = BulkRoleProgressView(guild_id=guild.id, author_id=getattr(actor, "id", 0))

        def _build_progress_embed(done_cnt: int, finished: bool = False) -> discord.Embed:
            elapsed = max(0.0, time.monotonic() - job_state["started_at"])
            is_cancelled = bool(job_state.get("cancelled"))
            if finished:
                if aborted_forbidden:
                    title = f"🚨 {act_title} 중단 (권한 부족)"
                    color = discord.Color.red()
                elif is_cancelled:
                    title = f"🛑 {act_title} 중지됨"
                    color = discord.Color.orange()
                elif failed_cnt > 0 and success_cnt == 0:
                    title = f"⚠️ {act_title} 완료 (일부 실패)"
                    color = discord.Color.red()
                else:
                    title = f"{act_emoji} {act_title} 완료"
                    color = discord.Color.green() if act == "add" else discord.Color.from_rgb(237, 66, 69)
            else:
                title = f"⏳ {act_title} 진행 중..."
                color = discord.Color.blurple()

            lines = [
                f"• **대상 역할:** {roles_disp}",
                f"• **적용 범위:** {scope_label}",
                f"• **진행률:** {_make_bulk_progress_bar(done_cnt, total_targets)} (`{done_cnt:,} / {total_targets:,}명`)",
                f"• **성공:** `{success_cnt:,}명` · **{skip_label}:** `{skipped_already:,}명` · **실패:** `{failed_cnt:,}명`",
            ]
            if skipped_scope > 0:
                lines.append(f"• **범위 외 제외:** `{skipped_scope:,}명`")
            if aborted_forbidden:
                lines.append("• **중단 사유:** 봇에 `역할 관리` 권한이 없거나 역할 계층이 낮아 즉시 중단했습니다.")
            if finished:
                actor_disp = getattr(actor, "mention", None) or str(actor)
                lines.append(f"• **소요 시간:** `{elapsed:.1f}초` · **실행자:** {actor_disp}")
            if failed_samples:
                lines.append(f"• **실패 예시:** {', '.join(failed_samples[:5])}")
            return discord.Embed(
                title=title,
                description="\n".join(lines),
                color=color,
                timestamp=datetime.datetime.now(core.KST),
            )

        progress_msg = None
        if edit_original:
            await core.safe_edit_response(interaction, content=None, embed=_build_progress_embed(0, finished=False), view=progress_view)
        else:
            progress_msg = await core.send_v2(
                interaction.followup,
                embed=_build_progress_embed(0, finished=False),
                view=progress_view,
                ephemeral=True,
                wait=True,
            )

        last_update_ts = time.monotonic()
        reason_txt = f"{act_title} (실행자: {getattr(actor, 'display_name', getattr(actor, 'name', '관리자'))})"

        for idx, (member, delta_roles) in enumerate(work_items, start=1):
            if job_state.get("cancelled"):
                break
            try:
                if act == "remove":
                    await member.remove_roles(*delta_roles, reason=reason_txt)
                else:
                    await member.add_roles(*delta_roles, reason=reason_txt)
                success_cnt += 1
            except discord.Forbidden:
                failed_cnt += 1
                if len(failed_samples) < 5:
                    failed_samples.append(f"`{getattr(member, 'display_name', getattr(member, 'name', member.id))}`")
                aborted_forbidden = True
                break
            except Exception:
                failed_cnt += 1
                if len(failed_samples) < 5:
                    failed_samples.append(f"`{getattr(member, 'display_name', getattr(member, 'name', member.id))}`")

            now_ts = time.monotonic()
            if idx < total_targets and (idx % 10 == 0 or (now_ts - last_update_ts) >= 2.5):
                last_update_ts = now_ts
                try:
                    if edit_original:
                        await core.safe_edit_response(interaction, embed=_build_progress_embed(idx, finished=False), view=progress_view)
                    elif progress_msg is not None:
                        await core.edit_v2(progress_msg, embed=_build_progress_embed(idx, finished=False), view=progress_view)
                except Exception:
                    pass

            if delay_sec > 0 and idx < total_targets and not job_state.get("cancelled"):
                await asyncio.sleep(delay_sec)

        done_final = success_cnt + failed_cnt
        final_embed = _build_progress_embed(done_final, finished=True)
        if edit_original:
            await core.safe_edit_response(interaction, content=None, embed=final_embed, view=None)
        elif progress_msg is not None:
            await core.edit_v2(progress_msg, content=None, embed=final_embed, view=None)
        else:
            await core.send_v2(interaction.followup, embed=final_embed, ephemeral=True)
        return {
            "ok": not aborted_forbidden,
            "success": success_cnt,
            "skipped": skipped_already,
            "skipped_scope": skipped_scope,
            "failed": failed_cnt,
            "cancelled": bool(job_state.get("cancelled")),
        }
    finally:
        _ACTIVE_BULK_ROLE_JOBS.pop(guild.id, None)


class BulkRoleConfirmView(core.SafeView):
    """/역할전체지급 · /역할전체제거 실행 전 인원 미리보기 및 확인 뷰"""
    _v2_hero_cta = ("confirm_btn",)

    def __init__(
        self,
        guild: Optional[discord.Guild] = None,
        author: Optional[discord.abc.User] = None,
        role: Optional[discord.Role] = None,
        action: str = "add",
        target_scope: str = "humans",
    ):
        super().__init__(timeout=300)
        self.guild = guild
        self.author = author
        self.role = role
        self.action = "remove" if str(action).lower() == "remove" else "add"
        self.target_scope = target_scope if target_scope in BULK_ROLE_SCOPE_META else "humans"
        self._sync_buttons()

    def _restore_from_message(self, interaction: discord.Interaction):
        self.guild = self.guild or interaction.guild
        text = core.extract_message_text(getattr(interaction, "message", None))
        if "역할 전체 제거" in text:
            self.action = "remove"
        m_scope = re.search(r"적용\s*대상[^\n]*", text)
        scope_text = m_scope.group(0) if m_scope else text
        if "전체 멤버" in scope_text:
            self.target_scope = "all"
        elif "봇만" in scope_text:
            self.target_scope = "bots"
        else:
            self.target_scope = "humans"
        if self.role is None and self.guild:
            m_role = re.search(r"<@&(\d+)>", text)
            if m_role:
                self.role = self.guild.get_role(int(m_role.group(1)))
        self._sync_buttons()

    def _sync_buttons(self):
        if self.action == "remove":
            self.confirm_btn.label = "🗑️ 역할 전체 제거 실행"
            self.confirm_btn.style = discord.ButtonStyle.danger
        else:
            self.confirm_btn.label = "✅ 역할 전체 지급 실행"
            self.confirm_btn.style = discord.ButtonStyle.success
        scope_short = BULK_ROLE_SCOPE_META[self.target_scope][1]
        self.scope_btn.label = f"🎯 대상: {scope_short}"

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.author and interaction.user.id != self.author.id:
            await core.safe_send_response(interaction, "❌ 명령어를 실행한 관리자만 조작할 수 있습니다.", ephemeral=True)
            return False
        return True

    def build_embed(self) -> discord.Embed:
        act_title = "역할 전체 제거" if self.action == "remove" else "역할 전체 지급"
        scope_label = format_bulk_role_scope_label(self.target_scope)
        role_disp = self.role.mention if self.role else "`미선택`"
        members = list(getattr(self.guild, "members", None) or []) if self.guild else []
        if self.role and members:
            targets, skipped_already, skipped_scope = filter_bulk_role_targets(
                members, self.role, self.action, target_scope=self.target_scope
            )
        else:
            targets, skipped_already, skipped_scope = [], 0, 0

        skip_label = "미보유로 건너뜀" if self.action == "remove" else "이미 보유로 건너뜀"
        action_verb = "제거될" if self.action == "remove" else "지급될"
        color = discord.Color.from_rgb(237, 66, 69) if self.action == "remove" else discord.Color.from_rgb(87, 242, 135)

        return discord.Embed(
            title=f"{'🗑️' if self.action == 'remove' else '👥'} {act_title} 실행 전 확인",
            description=(
                f"• **선택 역할:** {role_disp}\n"
                f"• **적용 대상:** {scope_label}\n"
                f"• **실제 {action_verb} 인원:** **`{len(targets):,}명`**\n"
                f"• **{skip_label}:** `{skipped_already:,}명` · **범위 외 제외:** `{skipped_scope:,}명`\n\n"
                f"⚠️ 실행 버튼을 누르면 대상 멤버에게 즉시 **{act_title}**이 시작됩니다. (진행 중 언제든 중지 가능)"
            ),
            color=color,
            timestamp=datetime.datetime.now(core.KST),
        )

    @discord.ui.button(label="✅ 역할 전체 지급 실행", style=discord.ButtonStyle.success, row=0)
    async def confirm_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = self.guild or interaction.guild
        if not guild or not self.role:
            await core.safe_send_response(interaction, "❌ 대상 서버 또는 역할 정보가 없습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction)
        await _execute_bulk_role_job(
            interaction,
            guild=guild,
            actor=interaction.user,
            roles_list=[self.role],
            action=self.action,
            target_scope=self.target_scope,
            edit_original=True,
        )

    @discord.ui.button(label="🎯 대상: 일반 멤버", style=discord.ButtonStyle.secondary, row=0)
    async def scope_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        idx = BULK_ROLE_SCOPE_ORDER.index(self.target_scope)
        self.target_scope = BULK_ROLE_SCOPE_ORDER[(idx + 1) % len(BULK_ROLE_SCOPE_ORDER)]
        self._sync_buttons()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="❌ 취소", style=discord.ButtonStyle.secondary, row=0)
    async def cancel_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_edit_response(
            interaction,
            content="❌ 역할 일괄 작업을 취소했습니다.",
            embed=None,
            view=None,
        )


class BulkRoleRoleSelect(discord.ui.RoleSelect):
    def __init__(self):
        super().__init__(
            placeholder="🎯 전체 지급 또는 전체 제거할 역할을 선택하세요...",
            min_values=1,
            max_values=1,
            row=0,
        )

    async def callback(self, interaction: discord.Interaction):
        view: BulkRoleManageView = self.view  # type: ignore
        guild = view.guild or interaction.guild
        if not guild or not self.values:
            await core.safe_send_response(interaction, "❌ 역할을 확인할 수 없습니다.", ephemeral=True)
            return
        role = self.values[0]
        ok, err_msg = await _validate_bulk_role_permission(
            guild, interaction.user, getattr(interaction.client, "user", None), role, context="역할 일괄 관리"
        )
        if not ok:
            await core.safe_send_response(interaction, err_msg, ephemeral=True)
            return
        view.guild = guild
        view.selected_role_id = role.id
        view._sync_components()
        await core.safe_edit_response(interaction, embed=view.build_embed(), view=view)


class BulkRoleManageView(core.SafeView):
    _v2_overflow_menus = (
        {
            'row': 1,
            'groups': (
                ('⚙️ 작업 관리', ('scope_toggle_btn',)),
                ('⚠️ 중지', ('stop_active_btn',)),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'scope_toggle_btn': '일괄 지급·제거 대상 범위를 전환합니다.',
        'stop_active_btn': '진행 중인 대량 역할 작업을 중지합니다.',
    }
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_hero_cta = ("bulk_add_btn",)
    """서버 관리자용 역할 전체 지급 & 전체 제거 대화형 관리 패널"""

    def __init__(
        self,
        guild: Optional[discord.Guild] = None,
        author: Optional[discord.abc.User] = None,
        selected_role_id: Optional[int] = None,
        target_scope: str = "humans",
    ):
        super().__init__(timeout=600)
        self.guild = guild
        self.author = author
        self.selected_role_id = int(selected_role_id) if selected_role_id else None
        self.target_scope = target_scope if target_scope in BULK_ROLE_SCOPE_META else "humans"
        self.add_item(BulkRoleRoleSelect())
        self._sync_components()

    def _restore_from_message(self, interaction: discord.Interaction):
        self.guild = self.guild or interaction.guild
        text = core.extract_message_text(getattr(interaction, "message", None))
        m_scope = re.search(r"적용\s*대상[^\n]*", text)
        scope_text = m_scope.group(0) if m_scope else text
        if "전체 멤버" in scope_text:
            self.target_scope = "all"
        elif "봇만" in scope_text:
            self.target_scope = "bots"
        else:
            self.target_scope = "humans"
        if self.selected_role_id is None:
            m_role = re.search(r"<@&(\d+)>", text)
            if m_role:
                self.selected_role_id = int(m_role.group(1))
        self._sync_components()

    def _get_selected_role(self) -> Optional[discord.Role]:
        if not self.guild or not self.selected_role_id:
            return None
        return self.guild.get_role(self.selected_role_id)

    def _sync_components(self):
        has_role = self._get_selected_role() is not None
        gid = self.guild.id if self.guild else 0
        is_running = gid in _ACTIVE_BULK_ROLE_JOBS
        self.bulk_add_btn.disabled = (not has_role) or is_running
        self.bulk_remove_btn.disabled = (not has_role) or is_running
        scope_short = BULK_ROLE_SCOPE_META[self.target_scope][1]
        self.scope_toggle_btn.label = f"🎯 대상: {scope_short}"
        self.stop_active_btn.disabled = not is_running

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.author and interaction.user.id != self.author.id:
            await core.safe_send_response(interaction, "❌ 패널을 연 관리자만 조작할 수 있습니다.", ephemeral=True)
            return False
        if interaction.guild and isinstance(interaction.user, discord.Member):
            if (
                interaction.user.guild_permissions.administrator
                or interaction.user.guild_permissions.manage_roles
                or (core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID)
            ):
                return True
        if core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID:
            return True
        await core.safe_send_response(interaction, "❌ 서버 관리자 또는 '역할 관리' 권한이 필요합니다.", ephemeral=True)
        return False

    def build_embed(self) -> discord.Embed:
        gname = self.guild.name if self.guild else "서버"
        gid = self.guild.id if self.guild else 0
        role = self._get_selected_role()
        scope_label = format_bulk_role_scope_label(self.target_scope)
        members = list(getattr(self.guild, "members", None) or []) if self.guild else []
        humans_cnt = sum(1 for m in members if not getattr(m, "bot", False))
        bots_cnt = len(members) - humans_cnt

        lines = [
            f"• **서버 인원 현황:** 전체 `{len(members):,}명` *(일반 `{humans_cnt:,}명` · 봇 `{bots_cnt:,}명`)*",
            f"• **적용 대상 범위:** **{scope_label}**",
        ]

        if gid in _ACTIVE_BULK_ROLE_JOBS:
            lines.append("• **상태:** ⏳ 현재 역할 일괄 작업이 진행 중입니다. 아래 `🛑 작업 중지`로 중단할 수 있습니다.")

        if role:
            add_targets, add_skip, _ = filter_bulk_role_targets(members, role, "add", target_scope=self.target_scope)
            rem_targets, rem_skip, _ = filter_bulk_role_targets(members, role, "remove", target_scope=self.target_scope)
            lines.extend([
                "",
                f"🎯 **선택된 역할:** {role.mention} (`{role.name}`)",
                f"• **✅ 전체 지급 시:** `{len(add_targets):,}명`에게 새로 지급 *(이미 보유 `{add_skip:,}명` 건너뜀)*",
                f"• **🗑️ 전체 제거 시:** `{len(rem_targets):,}명`에게서 역할 제거 *(미보유 `{rem_skip:,}명` 건너뜀)*",
            ])
        else:
            lines.extend([
                "",
                "👇 **아래 드롭다운에서 역할을 선택하면 지급/제거 대상 인원이 자동으로 계산됩니다.**",
            ])

        btn_guide = core.build_button_guide(
            ("역할 전체 지급", "미보유 멤버 전원에게 일괄 지급 (2회 확인)"),
            ("역할 전체 제거", "보유 멤버 전원에서 일괄 제거 (2회 확인)"),
            ("대상 전환", "일반 멤버만 ➔ 전체(봇 포함) ➔ 봇만 순환"),
        )
        lines.append(f"\n{btn_guide}")

        return discord.Embed(
            title=f"👥 [{gname}] 역할 전체 지급 / 전체 제거",
            description="\n".join(lines),
            color=discord.Color.from_rgb(88, 101, 242),
            timestamp=datetime.datetime.now(core.KST),
        )

    @discord.ui.button(label="✅ 역할 전체 지급", style=discord.ButtonStyle.success, row=1)
    async def bulk_add_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = self.guild or interaction.guild
        if guild:
            self.guild = guild
        role = self._get_selected_role()
        if not guild or not role:
            await core.safe_send_response(interaction, "⚠️ 먼저 위 드롭다운에서 역할을 선택해 주세요!", ephemeral=True)
            return
        if not await self.confirm_destructive_action(
            interaction,
            f"bulk_role_add:{guild.id}:{role.id}:{self.target_scope}",
            f"⚠️ `@{role.name}` 역할을 **{format_bulk_role_scope_label(self.target_scope)}** 전원에게 일괄 지급합니다.\n정말 실행하시려면 15초 이내에 **역할 전체 지급** 버튼을 한 번 더 눌러주세요.",
        ):
            return
        await core.safe_defer(interaction, ephemeral=True)
        await _execute_bulk_role_job(
            interaction,
            guild=guild,
            actor=interaction.user,
            roles_list=[role],
            action="add",
            target_scope=self.target_scope,
            edit_original=False,
        )

    @discord.ui.button(label="🗑️ 역할 전체 제거", style=discord.ButtonStyle.danger, row=1)
    async def bulk_remove_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = self.guild or interaction.guild
        if guild:
            self.guild = guild
        role = self._get_selected_role()
        if not guild or not role:
            await core.safe_send_response(interaction, "⚠️ 먼저 위 드롭다운에서 역할을 선택해 주세요!", ephemeral=True)
            return
        if not await self.confirm_destructive_action(
            interaction,
            f"bulk_role_remove:{guild.id}:{role.id}:{self.target_scope}",
            f"⚠️ `@{role.name}` 역할을 **{format_bulk_role_scope_label(self.target_scope)}** 전원에서 일괄 제거합니다.\n정말 실행하시려면 15초 이내에 **역할 전체 제거** 버튼을 한 번 더 눌러주세요.",
        ):
            return
        await core.safe_defer(interaction, ephemeral=True)
        await _execute_bulk_role_job(
            interaction,
            guild=guild,
            actor=interaction.user,
            roles_list=[role],
            action="remove",
            target_scope=self.target_scope,
            edit_original=False,
        )

    @discord.ui.button(label="🎯 대상: 일반 멤버", style=discord.ButtonStyle.secondary, row=1)
    async def scope_toggle_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.guild = self.guild or interaction.guild
        idx = BULK_ROLE_SCOPE_ORDER.index(self.target_scope)
        self.target_scope = BULK_ROLE_SCOPE_ORDER[(idx + 1) % len(BULK_ROLE_SCOPE_ORDER)]
        self._sync_components()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=2)
    async def refresh_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.guild = self.guild or interaction.guild
        if self.guild:
            await _ensure_guild_members(self.guild)
        self._sync_components()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🛑 진행 중 작업 중지", style=discord.ButtonStyle.danger, row=2)
    async def stop_active_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        gid = self.guild.id if self.guild else (interaction.guild.id if interaction.guild else 0)
        if cancel_bulk_role_job(gid):
            self._sync_components()
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
            await core.safe_send_response(interaction, "🛑 진행 중인 역할 일괄 작업 중지를 요청했습니다.", ephemeral=True)
        else:
            self._sync_components()
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
            await core.safe_send_response(interaction, "ℹ️ 현재 진행 중인 작업이 없습니다.", ephemeral=True)


class AutoRoleMultiSelect(discord.ui.RoleSelect):
    def __init__(self):
        super().__init__(
            placeholder="✨ 신규 입장 시 자동 지급할 역할 선택 (최대 10개 · 재선택 시 해제)",
            min_values=1,
            max_values=10,
            row=0,
        )

    async def callback(self, interaction: discord.Interaction):
        view: AutoRoleConfigView = self.view  # type: ignore
        guild = view.guild or interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        bot_member = await _safe_get_bot_member(guild, getattr(interaction.client, "user", None))
        is_owner = bool(core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID)

        valid_ids: list[int] = []
        blocked_msgs: list[str] = []
        for role in self.values:
            ok_hier, hier_msg = _check_caller_role_hierarchy(
                interaction.user, role, is_bot_owner=is_owner, context="자동 역할"
            )
            if not ok_hier:
                blocked_msgs.append(f"`@{role.name}` (본인 권한 초과)")
                continue
            if community_core.has_dangerous_role_permissions(role):
                blocked_msgs.append(f"`@{role.name}` (관리/위험 권한 포함)")
                continue
            if bot_member:
                can_assign, bot_reason = core.check_role_assignable(bot_member, role)
                if not can_assign:
                    blocked_msgs.append(f"`@{role.name}` ({bot_reason})")
                    continue
            elif role.is_default() or role.managed:
                blocked_msgs.append(f"`@{role.name}` (부여 불가 역할)")
                continue
            valid_ids.append(role.id)

        if not valid_ids:
            detail = "\n• ".join(blocked_msgs[:5]) if blocked_msgs else "선택한 역할을 부여할 수 없습니다."
            await core.safe_send_response(
                interaction,
                f"❌ 자동 역할로 등록할 수 없는 역할입니다.\n• {detail}",
                ephemeral=True,
            )
            return

        await core.safe_defer(interaction)
        gid = guild.id

        def _save():
            with core._DATA_LOCK:
                d = core.load_data()
                cfg = community_core.get_welcome_config(d, gid)
                all_ids, added, removed = community_core.update_welcome_auto_roles(cfg, valid_ids)
                if added and not cfg.get("auto_role_enabled", True):
                    cfg["auto_role_enabled"] = True
                saved = community_core.save_welcome_config(d, gid, cfg)
                core.save_data(d)
                return saved, all_ids, added, removed

        saved, _all_ids, added, removed = await asyncio.to_thread(_save)
        view.guild = guild
        view.cfg = saved
        view._sync_components()
        await core.safe_edit_response(interaction, embed=view.build_embed(), view=view)

        notices: list[str] = []
        if added:
            notices.append(f"✅ 자동 역할 추가: {', '.join(f'<@&{rid}>' for rid in added)}")
        if removed:
            notices.append(f"🗑️ 자동 역할 해제: {', '.join(f'<@&{rid}>' for rid in removed)}")
        if blocked_msgs:
            notices.append(f"⚠️ 제외된 역할: {', '.join(blocked_msgs[:4])}")
        if notices:
            await core.safe_send_response(interaction, "\n".join(notices), ephemeral=True)


class AutoRoleRevokeTargetSelect(discord.ui.RoleSelect):
    def __init__(self):
        super().__init__(
            placeholder="🎯 타역할 시 회수할 역할 1개 지정 (재선택 시 전체 회수로 전환)",
            min_values=1,
            max_values=1,
            row=4,
            custom_id="norosi:AutoRoleConfigView:revoke_role_select",
        )

    async def callback(self, interaction: discord.Interaction):
        view: AutoRoleConfigView = self.view  # type: ignore
        guild = view.guild or interaction.guild
        if not guild or not self.values:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        role = self.values[0]
        bot_member = await _safe_get_bot_member(guild, getattr(interaction.client, "user", None))
        is_owner = bool(core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID)

        ok_hier, hier_msg = _check_caller_role_hierarchy(
            interaction.user, role, is_bot_owner=is_owner, context="자동 회수 역할"
        )
        if not ok_hier:
            await core.safe_send_response(interaction, hier_msg, ephemeral=True)
            return
        if community_core.has_dangerous_role_permissions(role):
            await core.safe_send_response(
                interaction,
                f"❌ `{role.name}` 역할은 관리/위험 권한이 포함되어 자동 회수 역할로 지정할 수 없습니다.",
                ephemeral=True,
            )
            return
        if bot_member:
            can_assign, bot_reason = core.check_role_assignable(bot_member, role)
            if not can_assign:
                await core.safe_send_response(
                    interaction,
                    f"❌ `{role.name}` 역할은 자동 회수 역할로 지정할 수 없습니다. ({bot_reason})",
                    ephemeral=True,
                )
                return
        elif role.is_default() or role.managed:
            await core.safe_send_response(
                interaction,
                f"❌ `{role.name}` 역할은 부여/회수할 수 없는 기본 또는 관리 역할입니다.",
                ephemeral=True,
            )
            return

        await core.safe_defer(interaction)
        gid = guild.id

        def _save():
            with core._DATA_LOCK:
                d = core.load_data()
                cfg = community_core.get_welcome_config(d, gid)
                cleared = False
                auto_added = False
                at_cap = False
                if int(cfg.get("auto_role_revoke_role_id") or 0) == role.id:
                    cfg["auto_role_revoke_role_id"] = None
                    cleared = True
                else:
                    cfg["auto_role_revoke_role_id"] = role.id
                    cfg["auto_role_revoke_on_other_role"] = True
                    r_ids = list(cfg.get("auto_role_ids") or [])
                    if role.id not in r_ids:
                        if len(r_ids) < 10:
                            r_ids.append(role.id)
                            cfg["auto_role_ids"] = r_ids
                            cfg["auto_role_id"] = r_ids[0]
                            cfg["auto_role_enabled"] = True
                            auto_added = True
                        else:
                            at_cap = True
                saved = community_core.save_welcome_config(d, gid, cfg)
                core.save_data(d)
                return saved, cleared, auto_added, at_cap

        saved, cleared, auto_added, at_cap = await asyncio.to_thread(_save)
        view.guild = guild
        view.cfg = saved
        view._sync_components()
        await core.safe_edit_response(interaction, embed=view.build_embed(), view=view)

        if cleared:
            await core.safe_send_response(
                interaction,
                "🔄 지정 회수 역할을 해제했습니다. 이제 다른 역할 부여 시 **등록된 자동 역할 전체** 회수 모드로 전환됩니다.",
                ephemeral=True,
            )
        else:
            msg_lines = [f"🎯 다른 역할 부여 시 <@&{role.id}> 역할 **1개만 회수** 되도록 지정하고 기능을 켰습니다."]
            if auto_added:
                msg_lines.append(f"• 자동 지급 목록에도 <@&{role.id}> 역할을 함께 추가했습니다.")
            elif at_cap:
                msg_lines.append("• 자동 지급 목록이 이미 최대(10개)라 회수 대상으로만 등록했습니다. (신규 입장 지급도 원하시면 기존 역할을 1개 해제 후 추가하세요.)")
            await core.safe_send_response(interaction, "\n".join(msg_lines), ephemeral=True)


class AutoRoleConfigView(core.SafeView):
    _v2_overflow_menus = (
        {
            'row': 1,
            'groups': (
                ('🔗 연동·관리', ('toggle_bots_btn', 'open_bulk_btn', 'open_welcome_btn', 'refresh_btn')),
                ('⚠️ 초기화', ('clear_all_btn',)),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'toggle_bots_btn': '봇 계정에 자동 역할을 부여할지 전환합니다.',
        'open_bulk_btn': '전체 멤버 역할 지급·제거 화면을 엽니다.',
        'open_welcome_btn': '환영 배너 설정 화면으로 이동합니다.',
        'refresh_btn': '자동 역할 설정을 새로고침합니다.',
        'clear_all_btn': '자동 부여 역할 목록을 모두 해제합니다.',
    }
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_hero_cta = ("toggle_enabled_btn",)
    """서버 관리자용 신규 멤버 입장 자동 역할 지급 전용 설정 뷰"""

    def __init__(
        self,
        author_id: int = 0,
        guild: Optional[discord.Guild] = None,
        cfg: Optional[dict] = None,
    ):
        super().__init__(timeout=600)
        self.author_id = int(author_id or 0)
        self.guild = guild
        if isinstance(cfg, dict):
            self.cfg = dict(cfg)
        elif guild is not None:
            self.cfg = community_core.get_welcome_config(core.get_cached_data_ro(), guild.id)
        else:
            self.cfg = {}
        self.add_item(AutoRoleMultiSelect())
        self.add_item(AutoRoleRevokeTargetSelect())
        self._sync_components()

    def _restore_from_message(self, interaction: discord.Interaction):
        self.guild = self.guild or interaction.guild
        if self.guild is not None:
            self.cfg = community_core.get_welcome_config(core.get_cached_data_ro(), self.guild.id)
        self._sync_components()

    def _get_role_ids(self) -> list[int]:
        raw_ids = self.cfg.get("auto_role_ids")
        if isinstance(raw_ids, list) and raw_ids:
            return [int(r) for r in raw_ids if str(r or "").isdigit()]
        single = self.cfg.get("auto_role_id")
        return [int(single)] if str(single or "").isdigit() else []

    def _get_revoke_role_id(self) -> Optional[int]:
        raw = self.cfg.get("auto_role_revoke_role_id")
        if str(raw or "").isdigit() and int(raw) > 0:
            return int(raw)
        return None

    def _sync_components(self):
        enabled = bool(self.cfg.get("auto_role_enabled", True))
        include_bots = bool(self.cfg.get("auto_role_include_bots", False))
        revoke_on_other = bool(self.cfg.get("auto_role_revoke_on_other_role", False))
        has_roles = bool(self._get_role_ids())
        has_revoke_role = bool(self._get_revoke_role_id())

        self.toggle_enabled_btn.label = "🟢 자동 지급: ON" if enabled else "🔴 자동 지급: OFF"
        self.toggle_enabled_btn.style = discord.ButtonStyle.success if enabled else discord.ButtonStyle.secondary
        self.toggle_bots_btn.label = "🤖 봇도 지급: ON" if include_bots else "👤 일반 멤버만"
        self.toggle_bots_btn.style = discord.ButtonStyle.primary if include_bots else discord.ButtonStyle.secondary
        self.toggle_revoke_on_other_btn.label = "🔄 타역할 회수: ON" if revoke_on_other else "🔄 타역할 회수: OFF"
        self.toggle_revoke_on_other_btn.style = discord.ButtonStyle.success if revoke_on_other else discord.ButtonStyle.secondary
        self.backfill_all_btn.label = "👥 무역할 멤버 지급" if revoke_on_other else "👥 기존 멤버 전체 지급"
        self.backfill_all_btn.disabled = not has_roles
        self.clear_all_btn.disabled = not (has_roles or has_revoke_role)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.author_id and interaction.user.id != self.author_id:
            await core.safe_send_response(interaction, "❌ 설정 패널을 연 관리자만 조작할 수 있습니다.", ephemeral=True)
            return False
        if interaction.guild and isinstance(interaction.user, discord.Member):
            if (
                interaction.user.guild_permissions.administrator
                or interaction.user.guild_permissions.manage_roles
                or (core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID)
            ):
                return True
        if core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID:
            return True
        await core.safe_send_response(interaction, "❌ 서버 관리자 또는 '역할 관리' 권한이 필요합니다.", ephemeral=True)
        return False

    def build_embed(self) -> discord.Embed:
        gname = self.guild.name if self.guild else "서버"
        enabled = bool(self.cfg.get("auto_role_enabled", True))
        include_bots = bool(self.cfg.get("auto_role_include_bots", False))
        revoke_on_other = bool(self.cfg.get("auto_role_revoke_on_other_role", False))
        role_ids = self._get_role_ids()
        revoke_role_id = self._get_revoke_role_id()

        bot_me = getattr(self.guild, "me", None) if self.guild else None
        bot_top = getattr(bot_me, "top_role", None) if bot_me else None
        bot_can_manage = bool(getattr(getattr(bot_me, "guild_permissions", None), "manage_roles", False)) if bot_me else True

        role_lines: list[str] = []
        warnings: list[str] = []
        for rid in role_ids:
            rev_tag = " *(🔄 타역할 시 회수 대상)*" if (revoke_role_id and rid == revoke_role_id) else ""
            r_obj = self.guild.get_role(rid) if self.guild else None
            if r_obj is None:
                role_lines.append(f"• 🔴 삭제된 역할 (`{rid}`){rev_tag}")
                warnings.append(f"역할 ID `{rid}`가 서버에서 삭제되었습니다.")
            elif bot_top and int(getattr(r_obj, "position", 0) or 0) >= int(getattr(bot_top, "position", 0) or 0):
                role_lines.append(f"• ⚠️ {r_obj.mention} *(봇 역할보다 서열이 높아 지급 불가)*{rev_tag}")
                warnings.append(f"`@{r_obj.name}` 역할이 봇의 최고 역할보다 높습니다.")
            else:
                role_lines.append(f"• ✅ {r_obj.mention}{rev_tag}")

        roles_block = "\n".join(role_lines) if role_lines else "• *(등록된 자동 역할이 없습니다 — 아래 드롭다운에서 역할을 선택하세요)*"
        status_str = "🟢 **활성 (ON)**" if (enabled and role_ids) else ("🔴 **일시 중지 (OFF)**" if role_ids else "⚪ **역할 미지정**")
        if revoke_on_other:
            if revoke_role_id:
                rev_extra = " *(지정 전용 — 자동 지급 목록 미포함)*" if revoke_role_id not in role_ids else ""
                revoke_str = f"🟢 **ON** — 다른 역할 보유 시 <@&{revoke_role_id}> 역할만 회수 · 무역할 시 재지급{rev_extra}"
            else:
                revoke_str = "🟢 **ON** — 다른 역할 보유 시 등록된 자동 역할 전체 회수 · 무역할 시 재지급"
        elif revoke_role_id:
            revoke_str = f"⚪ **OFF** — 입장 시 1회만 지급 *(지정된 회수 역할: <@&{revoke_role_id}>)*"
        else:
            revoke_str = "⚪ **OFF** — 입장 시 1회만 지급"
        perm_str = "✅ 정상 (`역할 관리` 권한 보유)" if bot_can_manage else "🚨 **봇에 `역할 관리` 권한이 없어 지급할 수 없습니다!**"

        desc_parts = [
            f"• **자동 역할 지급 상태:** {status_str}",
            f"• **입장 적용 대상:** {'🤖 **전체 (봇 포함)**' if include_bots else '👤 **일반 멤버만 (봇 제외)**'}",
            f"• **타역할 부여 시 회수 · 무역할 시 재지급:** {revoke_str}",
            f"• **봇 권한 상태:** {perm_str}",
            "",
            f"✨ **등록된 자동 지급 역할 (`{len(role_ids)} / 10개`)**",
            roles_block,
        ]
        if warnings:
            desc_parts.append("\n⚠️ **주의:** " + " / ".join(warnings[:3]))

        btn_guide = core.build_button_guide(
            ("역할 선택", "추가 등록 (이미 등록된 1개 재선택 시 해제)"),
            ("회수 역할 1개 지정", "다른 역할 부여 시 회수할 역할 1개만 지정 (재선택 시 전체 회수)"),
            ("자동 지급 ON/OFF", "설정을 유지한 채 자동 지급만 켜기/끄기"),
            ("타역할 회수", "다른 역할 받으면 자동 회수 · 아무 역할 없으면 다시 지급"),
            ("기존 멤버 전체 지급", "이미 서버에 있는 멤버에게도 지금 바로 지급"),
        )
        desc_parts.append(f"\n{btn_guide}")

        return discord.Embed(
            title=f"✨ [{gname}] 신규 멤버 자동 역할 지급 설정",
            description="\n".join(desc_parts),
            color=discord.Color.from_rgb(87, 242, 135) if (enabled and role_ids) else discord.Color.from_rgb(114, 137, 218),
            timestamp=datetime.datetime.now(core.KST),
        )

    @discord.ui.button(label="🟢 자동 지급: ON", style=discord.ButtonStyle.success, row=1)
    async def toggle_enabled_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = self.guild or interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        self.guild = guild
        await core.safe_defer(interaction)
        gid = guild.id

        def _toggle():
            with core._DATA_LOCK:
                d = core.load_data()
                cfg = community_core.get_welcome_config(d, gid)
                cfg["auto_role_enabled"] = not bool(cfg.get("auto_role_enabled", True))
                saved = community_core.save_welcome_config(d, gid, cfg)
                core.save_data(d)
                return saved

        self.cfg = await asyncio.to_thread(_toggle)
        self._sync_components()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="👤 일반 멤버만", style=discord.ButtonStyle.secondary, row=1)
    async def toggle_bots_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = self.guild or interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        self.guild = guild
        await core.safe_defer(interaction)
        gid = guild.id

        def _toggle():
            with core._DATA_LOCK:
                d = core.load_data()
                cfg = community_core.get_welcome_config(d, gid)
                cfg["auto_role_include_bots"] = not bool(cfg.get("auto_role_include_bots", False))
                saved = community_core.save_welcome_config(d, gid, cfg)
                core.save_data(d)
                return saved

        self.cfg = await asyncio.to_thread(_toggle)
        self._sync_components()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🔄 타역할 회수: OFF", style=discord.ButtonStyle.secondary, row=2)
    async def toggle_revoke_on_other_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = self.guild or interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        self.guild = guild
        await core.safe_defer(interaction)
        gid = guild.id

        def _toggle():
            with core._DATA_LOCK:
                d = core.load_data()
                cfg = community_core.get_welcome_config(d, gid)
                cfg["auto_role_revoke_on_other_role"] = not bool(cfg.get("auto_role_revoke_on_other_role", False))
                saved = community_core.save_welcome_config(d, gid, cfg)
                core.save_data(d)
                return saved

        self.cfg = await asyncio.to_thread(_toggle)
        self._sync_components()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="👥 기존 멤버 전체 지급", style=discord.ButtonStyle.primary, row=2)
    async def backfill_all_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = self.guild or interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        self.guild = guild
        role_ids = self._get_role_ids()
        roles_objs = [guild.get_role(rid) for rid in role_ids]
        roles_objs = [r for r in roles_objs if r is not None]
        if not roles_objs:
            await core.safe_send_response(interaction, "⚠️ 먼저 자동 지급할 역할을 1개 이상 선택해 주세요!", ephemeral=True)
            return
        scope = "all" if self.cfg.get("auto_role_include_bots") else "humans"
        only_roleless = bool(self.cfg.get("auto_role_revoke_on_other_role", False))
        rev_id = self._get_revoke_role_id()
        roleless_only_ids = {rev_id} if (only_roleless and rev_id) else None
        role_names = ", ".join(f"`@{r.name}`" for r in roles_objs[:5])
        if len(roles_objs) > 5:
            role_names += f" 외 {len(roles_objs) - 5}개"
        btn_name = "무역할 멤버 지급" if only_roleless else "기존 멤버 전체 지급"
        if only_roleless and rev_id:
            rev_obj = guild.get_role(rev_id)
            rev_disp = f"`@{rev_obj.name}`" if rev_obj else f"`{rev_id}`"
            confirm_desc = (
                f"등록된 자동 역할({role_names}) 중 지정 회수 역할({rev_disp})은 다른 역할이 없는 "
                f"기존 **{format_bulk_role_scope_label(scope)}** 대상에게만 지급하고, 나머지 자동 역할은 대상 전원에게 일괄 지급합니다."
            )
        elif only_roleless:
            confirm_desc = (
                f"등록된 자동 역할({role_names})을 다른 역할이 없는 기존 **{format_bulk_role_scope_label(scope)}** 대상에게만 일괄 지급합니다."
            )
        else:
            confirm_desc = (
                f"등록된 자동 역할({role_names})을 기존 **{format_bulk_role_scope_label(scope)}** 전원에게 일괄 지급합니다."
            )
        if not await self.confirm_destructive_action(
            interaction,
            f"auto_role_backfill:{guild.id}",
            f"⚠️ {confirm_desc}\n정말 실행하시려면 15초 이내에 **{btn_name}** 버튼을 한 번 더 눌러주세요.",
        ):
            return
        await core.safe_defer(interaction, ephemeral=True)
        await _execute_bulk_role_job(
            interaction,
            guild=guild,
            actor=interaction.user,
            roles_list=roles_objs,
            action="add",
            target_scope=scope,
            edit_original=False,
            only_roleless=only_roleless,
            roleless_only_ids=roleless_only_ids,
        )

    @discord.ui.button(label="🗑️ 전체 해제", style=discord.ButtonStyle.danger, row=1)
    async def clear_all_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = self.guild or interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        self.guild = guild
        if not await self.confirm_destructive_action(
            interaction,
            f"auto_role_clear:{guild.id}",
            "⚠️ 등록된 입장 자동 지급 역할을 모두 해제합니다.\n정말 해제하시려면 15초 이내에 **전체 해제** 버튼을 한 번 더 눌러주세요.",
        ):
            return
        await core.safe_defer(interaction)
        gid = guild.id

        def _clear():
            with core._DATA_LOCK:
                d = core.load_data()
                cfg = community_core.get_welcome_config(d, gid)
                community_core.clear_welcome_auto_roles(cfg)
                saved = community_core.save_welcome_config(d, gid, cfg)
                core.save_data(d)
                return saved

        self.cfg = await asyncio.to_thread(_clear)
        self._sync_components()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=3)
    async def refresh_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = self.guild or interaction.guild
        if guild:
            self.guild = guild
            data = await asyncio.to_thread(core.load_data)
            self.cfg = community_core.get_welcome_config(data, guild.id)
        self._sync_components()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="👥 역할 전체 지급·제거", style=discord.ButtonStyle.secondary, row=3)
    async def open_bulk_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = self.guild or interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        await _ensure_guild_members(guild)
        b_view = BulkRoleManageView(guild=guild, author=interaction.user)
        await core.safe_send_response(interaction, embed=b_view.build_embed(), view=b_view, ephemeral=True)

    @discord.ui.button(label="👋 환영 배너 설정", style=discord.ButtonStyle.secondary, row=3)
    async def open_welcome_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = self.guild or interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        from cogs import community as community_cog
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        cfg = community_core.get_welcome_config(data, guild.id)
        w_view = community_cog.WelcomeConfigView(interaction.user.id, guild, cfg)
        await core.safe_send_response(interaction, embed=w_view.build_embed(), view=w_view, ephemeral=True)



# ==========================================
# 🚀 Roles Cog 메인 클래스
# ==========================================
class Roles(commands.Cog, name="역할"):
    """서버 관리자용 이모지 반응 역할 (Reaction Roles) 관리 모듈"""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # ----------------------------------------------------
    # 관리자 명령어
    # ----------------------------------------------------
    @app_commands.command(name="반응역할", description="[관리자 전용] 이모지 반응 역할 생성·조회·삭제 스튜디오를 엽니다.")
    async def slash_reaction_role_studio(self, interaction: discord.Interaction):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return

        if not _is_admin_user(interaction.user, interaction.guild, self.bot):
            await core.safe_send_response(
                interaction,
                "❌ 이 명령어는 **서버 관리자** 또는 **'역할 관리' 권한**을 보유한 멤버만 실행할 수 있습니다.",
                ephemeral=True
            )
            return

        studio = ReactionRoleStudioView(interaction.guild, interaction.user)
        await core.safe_send_response(interaction, embed=studio.build_dashboard_embed(), view=studio, ephemeral=True)

    # ----------------------------------------------------
    # 자동 역할 지급 & 역할 전체 지급/제거 명령어
    # ----------------------------------------------------
    @app_commands.command(name="자동역할", description="[관리자 전용] 신규 멤버 입장 시 자동으로 지급할 역할을 설정합니다.")
    async def slash_auto_role_config(self, interaction: discord.Interaction):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        if not _is_admin_user(interaction.user, interaction.guild, self.bot):
            await core.safe_send_response(
                interaction,
                "❌ 이 명령어는 **서버 관리자** 또는 **'역할 관리' 권한**을 보유한 멤버만 실행할 수 있습니다.",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        cfg = community_core.get_welcome_config(data, interaction.guild.id)
        ar_view = AutoRoleConfigView(interaction.user.id, interaction.guild, cfg)
        await core.safe_send_response(interaction, embed=ar_view.build_embed(), view=ar_view, ephemeral=True)

    @app_commands.command(name="역할일괄관리", description="[관리자 전용] 역할 전체 지급 및 전체 제거 대시보드를 엽니다.")
    async def slash_bulk_role_manage(self, interaction: discord.Interaction):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        if not _is_admin_user(interaction.user, interaction.guild, self.bot):
            await core.safe_send_response(
                interaction,
                "❌ 이 명령어는 **서버 관리자** 또는 **'역할 관리' 권한**을 보유한 멤버만 실행할 수 있습니다.",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction, ephemeral=True)
        await _ensure_guild_members(interaction.guild)
        bulk_view = BulkRoleManageView(guild=interaction.guild, author=interaction.user)
        await core.safe_send_response(interaction, embed=bulk_view.build_embed(), view=bulk_view, ephemeral=True)

    @app_commands.command(name="역할전체지급", description="[관리자 전용] 서버 전체 멤버에게 지정한 역할을 일괄 지급합니다.")
    @app_commands.describe(
        역할="전체 멤버에게 지급할 역할",
        대상="역할을 지급할 멤버 범위 (기본: 일반 멤버만)",
    )
    async def slash_bulk_role_add(
        self,
        interaction: discord.Interaction,
        역할: discord.Role,
        대상: Literal["일반 멤버만 (봇 제외)", "전체 (봇 포함)", "봇만"] = "일반 멤버만 (봇 제외)",
    ):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        if not _is_admin_user(interaction.user, interaction.guild, self.bot):
            await core.safe_send_response(
                interaction,
                "❌ 이 명령어는 **서버 관리자** 또는 **'역할 관리' 권한**을 보유한 멤버만 실행할 수 있습니다.",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction, ephemeral=True)
        ok, err_msg = await _validate_bulk_role_permission(
            interaction.guild, interaction.user, getattr(self.bot, "user", None), 역할, context="역할 전체 지급"
        )
        if not ok:
            await core.safe_edit_response(interaction, content=err_msg)
            return
        await _ensure_guild_members(interaction.guild)
        scope = BULK_ROLE_CHOICE_TO_SCOPE.get(대상, "humans")
        confirm_view = BulkRoleConfirmView(
            guild=interaction.guild,
            author=interaction.user,
            role=역할,
            action="add",
            target_scope=scope,
        )
        await core.safe_edit_response(interaction, embed=confirm_view.build_embed(), view=confirm_view)

    @app_commands.command(name="역할전체제거", description="[관리자 전용] 서버 전체 멤버에게서 지정한 역할을 일괄 제거합니다.")
    @app_commands.describe(
        역할="전체 멤버에게서 제거할 역할",
        대상="역할을 제거할 멤버 범위 (기본: 일반 멤버만)",
    )
    async def slash_bulk_role_remove(
        self,
        interaction: discord.Interaction,
        역할: discord.Role,
        대상: Literal["일반 멤버만 (봇 제외)", "전체 (봇 포함)", "봇만"] = "일반 멤버만 (봇 제외)",
    ):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        if not _is_admin_user(interaction.user, interaction.guild, self.bot):
            await core.safe_send_response(
                interaction,
                "❌ 이 명령어는 **서버 관리자** 또는 **'역할 관리' 권한**을 보유한 멤버만 실행할 수 있습니다.",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction, ephemeral=True)
        ok, err_msg = await _validate_bulk_role_permission(
            interaction.guild, interaction.user, getattr(self.bot, "user", None), 역할, context="역할 전체 제거"
        )
        if not ok:
            await core.safe_edit_response(interaction, content=err_msg)
            return
        await _ensure_guild_members(interaction.guild)
        scope = BULK_ROLE_CHOICE_TO_SCOPE.get(대상, "humans")
        confirm_view = BulkRoleConfirmView(
            guild=interaction.guild,
            author=interaction.user,
            role=역할,
            action="remove",
            target_scope=scope,
        )
        await core.safe_edit_response(interaction, embed=confirm_view.build_embed(), view=confirm_view)

    # ----------------------------------------------------
    # 간편 역할 버튼 패널 생성 (/역할버튼제작, /역할버튼생성)
    # ----------------------------------------------------
    @app_commands.command(name="역할버튼제작", description="[관리자 전용] 제목, 본문, 버튼 이름과 이모지를 입력해 역할 버튼을 발행합니다.")
    @app_commands.describe(채널="패널을 발행할 채널")
    async def slash_create_role_button_modal(
        self,
        interaction: discord.Interaction,
        채널: Optional[discord.TextChannel] = None
    ):
        """[관리자 전용] 간편 역할 버튼 패널을 모달로 제작"""
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return

        if not _is_admin_user(interaction.user, interaction.guild, self.bot):
            await core.safe_send_response(
                interaction,
                "❌ 이 명령어는 **서버 관리자** 또는 **'역할 관리' 권한**을 보유한 멤버만 실행할 수 있습니다.",
                ephemeral=True
            )
            return

        target_ch = 채널 or interaction.channel
        await core.safe_send_modal(interaction, QuickRoleButtonModal(target_channel=target_ch))

    @app_commands.command(name="역할버튼생성", description="[관리자 전용] 제목, 본문, 버튼 이름과 이모지를 지정해 역할 버튼 패널을 발행합니다.")
    @app_commands.describe(
        제목="패널 제목 (예: 📢 공지 알림 역할 안내)",
        본문="패널 본문 안내 문구",
        역할="버튼 클릭 시 지급/회수할 역할",
        버튼이름="버튼에 표시될 이름 (비워두면 역할 이름)",
        버튼이모지="버튼에 붙일 이모지",
        버튼색상="버튼 색상 (기본: 보라)",
        채널="패널을 게시할 채널 (기본: 현재 채널)",
        단일선택="다른 버튼 클릭 시 이전 역할 자동 해제 여부 (기본: 아니오)",
        역할2="두 번째 역할",
        버튼이름2="두 번째 버튼 이름",
        버튼이모지2="두 번째 버튼 이모지",
        버튼색상2="두 번째 버튼 색상 (기본: 보라)",
        역할3="세 번째 역할",
        버튼이름3="세 번째 버튼 이름",
        버튼이모지3="세 번째 버튼 이모지",
        버튼색상3="세 번째 버튼 색상 (기본: 보라)"
    )
    @app_commands.choices(
        버튼색상=[
            app_commands.Choice(name="🟣 보라색", value="보라"),
            app_commands.Choice(name="🟢 초록색", value="초록"),
            app_commands.Choice(name="⚪ 회색", value="회색"),
            app_commands.Choice(name="🔴 빨간색", value="빨강")
        ],
        버튼색상2=[
            app_commands.Choice(name="🟣 보라색", value="보라"),
            app_commands.Choice(name="🟢 초록색", value="초록"),
            app_commands.Choice(name="⚪ 회색", value="회색"),
            app_commands.Choice(name="🔴 빨간색", value="빨강")
        ],
        버튼색상3=[
            app_commands.Choice(name="🟣 보라색", value="보라"),
            app_commands.Choice(name="🟢 초록색", value="초록"),
            app_commands.Choice(name="⚪ 회색", value="회색"),
            app_commands.Choice(name="🔴 빨간색", value="빨강")
        ]
    )
    async def slash_create_custom_role_button(
        self,
        interaction: discord.Interaction,
        제목: str,
        본문: str,
        역할: discord.Role,
        버튼이름: Optional[str] = None,
        버튼이모지: Optional[str] = None,
        버튼색상: Optional[str] = "보라",
        채널: Optional[discord.TextChannel] = None,
        단일선택: bool = False,
        역할2: Optional[discord.Role] = None,
        버튼이름2: Optional[str] = None,
        버튼이모지2: Optional[str] = None,
        버튼색상2: Optional[str] = "보라",
        역할3: Optional[discord.Role] = None,
        버튼이름3: Optional[str] = None,
        버튼이모지3: Optional[str] = None,
        버튼색상3: Optional[str] = "보라"
    ):
        guild = interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버에서만 사용 가능합니다.", ephemeral=True)
            return

        if not _is_admin_user(interaction.user, guild, self.bot):
            await core.safe_send_response(
                interaction,
                "❌ 이 명령어는 **서버 관리자** 또는 **'역할 관리' 권한**을 보유한 멤버만 실행할 수 있습니다.",
                ephemeral=True
            )
            return

        await core.safe_defer(interaction, ephemeral=True)

        target_ch = 채널 or interaction.channel
        if not isinstance(target_ch, discord.TextChannel):
            await core.safe_edit_response(interaction, content="❌ 텍스트 채널에서만 패널을 발행할 수 있습니다.")
            return

        bot_member = await _safe_get_bot_member(guild, interaction.client.user)
        if not bot_member:
            await core.safe_send_response(interaction, "❌ 봇 멤버 정보를 조회하지 못했습니다. 잠시 후 다시 시도해 주세요.", ephemeral=True)
            return

        items = [
            (역할, 버튼이름, 버튼이모지, 버튼색상),
            (역할2, 버튼이름2, 버튼이모지2, 버튼색상2),
            (역할3, 버튼이름3, 버튼이모지3, 버튼색상3),
        ]

        roles_list = []
        seen_rids: set[int] = set()
        seen_emojis: set[str] = set()
        is_owner = bool(core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID)
        for r_obj, b_label, b_emo, b_style in items:
            if not r_obj or r_obj.id in seen_rids:
                continue
            ok_hier, hier_reason = _check_caller_role_hierarchy(interaction.user, r_obj, is_bot_owner=is_owner)
            if not ok_hier:
                await core.safe_edit_response(interaction, content=hier_reason)
                return
            can_assign, reason = core.check_role_assignable(bot_member, r_obj)
            if not can_assign:
                await core.safe_edit_response(interaction, content=f"⚠️ `{r_obj.name}` 검증 실패: {reason}")
                return

            emoji_obj, emoji_disp, emoji_id = None, "", None
            if b_emo:
                emoji_obj, emoji_disp, emoji_id = core.parse_emoji_for_reaction(b_emo, guild)
                if not emoji_obj:
                    await core.safe_edit_response(
                        interaction,
                        content=f"⚠️ `{b_emo}` 이모지를 인식하지 못했습니다. 올바른 유니코드/커스텀 이모지를 입력하거나 칸을 비워주세요.",
                    )
                    return
                e_name_tmp = emoji_obj.name if hasattr(emoji_obj, "name") else str(emoji_obj or "")
                ekey = _rr_emoji_key(emoji_id, e_name_tmp, emoji_disp)
                if ekey and ekey in seen_emojis:
                    await core.safe_edit_response(interaction, content=f"⚠️ 중복된 이모지({emoji_disp})는 하나의 패널에 중복 등록할 수 없습니다.")
                    return
                if ekey:
                    seen_emojis.add(ekey)

            seen_rids.add(r_obj.id)

            clean_label = (b_label or "").strip() or r_obj.name

            roles_list.append({
                "emoji": emoji_disp,
                "emoji_name": emoji_obj.name if hasattr(emoji_obj, "name") else str(emoji_obj or ""),
                "emoji_id": emoji_id,
                "button_emoji": emoji_disp,
                "button_label": clean_label,
                "style": b_style or "보라",
                "role_id": r_obj.id,
                "role_name": r_obj.name,
                "description": ""
            })

        if not roles_list:
            await core.safe_edit_response(interaction, content="❌ 유효한 역할이 지정되지 않았습니다.")
            return

        mode_val = "unique" if 단일선택 else "multiple"
        g_icon_url = getattr(getattr(guild, "icon", None), "url", None)
        v2_panel = ReactionRolePanelV2View(
            roles_list,
            title=제목,
            description=본문,
            mode=mode_val,
            guild_name=guild.name,
            guild_icon_url=g_icon_url,
            show_role_list=False,
        )

        try:
            panel_msg = await core.send_v2(target_ch, view=v2_panel)
        except Exception as e:
            await core.safe_edit_response(interaction, content=f"❌ 메시지 발행 실패: `{e}`")
            return

        # DB 저장 (리액션 추가 중 실패/재시작 시에도 매핑 유실 방지)
        await asyncio.to_thread(
            _save_rr_entry_locked,
            message_id=panel_msg.id,
            guild_id=guild.id,
            channel_id=target_ch.id,
            roles=roles_list,
            title=제목,
            description=본문,
            mode=mode_val,
            creator_id=interaction.user.id,
            trigger_mode="both" if any(r.get("emoji") for r in roles_list) else "button",
            show_role_list=False,
        )

        # 이모지가 지정된 경우 리액션 추가
        for r_entry in roles_list:
            if r_entry.get("emoji"):
                e_obj, _, _ = core.parse_emoji_for_reaction(r_entry["emoji"], guild)
                try:
                    if e_obj:
                        await panel_msg.add_reaction(e_obj)
                        await asyncio.sleep(0.3)
                except Exception:
                    pass

        await core.safe_edit_response(interaction, content=(
                f"✅ **역할 버튼 패널을 발행했습니다.**\n"
                f"• 채널: {target_ch.mention}\n"
                f"• 배정 역할 수: `{len(roles_list)}개`\n"
                f"• 바로가기: [👉 메시지로 이동]({panel_msg.jump_url})"
            )
        )

    # ----------------------------------------------------
    # 단축 생성 명령어 (/반응역할생성)
    # ----------------------------------------------------
    @app_commands.command(name="반응역할생성", description="[관리자 전용] 지정 채널에 새 반응역할 안내 패널을 발행합니다.")
    @app_commands.describe(
        채널="반응역할 패널을 게시할 텍스트 채널",
        제목="패널의 제목 (예: 공지 알림 및 게임 역할 선택)",
        설명="패널의 안내 문구",
        단일선택="하나의 역할만 선택 가능하게 할지 여부 (기본: 아니오)",
        역할1="첫 번째로 지급할 역할",
        이모지1="첫 번째 역할의 클릭 이모지 (예: 📢 또는 🔥)",
        버튼이름1="첫 번째 버튼 이름 (비워두면 역할 이름)",
        역할2="두 번째 역할",
        이모지2="두 번째 이모지",
        버튼이름2="두 번째 버튼 이름",
        역할3="세 번째 역할",
        이모지3="세 번째 이모지",
        역할4="네 번째 역할",
        이모지4="네 번째 이모지",
        역할5="다섯 번째 역할",
        이모지5="다섯 번째 이모지"
    )
    async def slash_create_reaction_role(
        self,
        interaction: discord.Interaction,
        채널: discord.TextChannel,
        제목: str,
        역할1: discord.Role,
        이모지1: str,
        설명: str = "아래 이모지를 클릭하여 원하는 역할을 자유롭게 받으세요!",
        단일선택: bool = False,
        버튼이름1: Optional[str] = None,
        역할2: Optional[discord.Role] = None,
        이모지2: Optional[str] = None,
        버튼이름2: Optional[str] = None,
        역할3: Optional[discord.Role] = None,
        이모지3: Optional[str] = None,
        역할4: Optional[discord.Role] = None,
        이모지4: Optional[str] = None,
        역할5: Optional[discord.Role] = None,
        이모지5: Optional[str] = None
    ):
        guild = interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버에서만 사용 가능합니다.", ephemeral=True)
            return

        if not _is_admin_user(interaction.user, guild, self.bot):
            await core.safe_send_response(
                interaction,
                "❌ 이 명령어는 **서버 관리자** 또는 **'역할 관리' 권한**을 보유한 멤버만 실행할 수 있습니다.",
                ephemeral=True
            )
            return

        await core.safe_defer(interaction, ephemeral=True)

        bot_member = await _safe_get_bot_member(guild, interaction.client.user)
        if not bot_member:
            await core.safe_send_response(interaction, "❌ 봇 멤버 정보를 조회하지 못했습니다. 잠시 후 다시 시도해 주세요.", ephemeral=True)
            return
        pairs = [
            (역할1, 이모지1, 버튼이름1),
            (역할2, 이모지2, 버튼이름2),
            (역할3, 이모지3, None),
            (역할4, 이모지4, None),
            (역할5, 이모지5, None)
        ]

        roles_list = []
        seen_rids: set[int] = set()
        seen_emojis: set[str] = set()
        is_owner = bool(core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID)
        for r_obj, e_str, b_lbl in pairs:
            if not r_obj or not e_str or r_obj.id in seen_rids:
                continue
            ok_hier, hier_reason = _check_caller_role_hierarchy(interaction.user, r_obj, is_bot_owner=is_owner)
            if not ok_hier:
                await core.safe_edit_response(interaction, content=hier_reason)
                return
            can_assign, reason = core.check_role_assignable(bot_member, r_obj)
            if not can_assign:
                await core.safe_edit_response(interaction, content=f"⚠️ `{r_obj.name}` 검증 실패: {reason}")
                return
            e_obj, e_disp, e_id = core.parse_emoji_for_reaction(e_str, guild)
            if not e_obj:
                await core.safe_edit_response(interaction, content=f"⚠️ `{e_str}` 이모지를 인식하지 못했습니다.")
                return
            e_name_tmp = e_obj.name if hasattr(e_obj, "name") else str(e_obj)
            ekey = _rr_emoji_key(e_id, e_name_tmp, e_disp)
            if ekey and ekey in seen_emojis:
                await core.safe_edit_response(interaction, content=f"⚠️ 중복된 이모지({e_disp})는 하나의 패널에 중복 등록할 수 없습니다.")
                return
            if ekey:
                seen_emojis.add(ekey)
            seen_rids.add(r_obj.id)
            roles_list.append({
                "emoji": e_disp,
                "emoji_name": e_name_tmp,
                "emoji_id": e_id,
                "button_emoji": e_disp,
                "button_label": (b_lbl or "").strip() or r_obj.name,
                "style": "primary",
                "role_id": r_obj.id,
                "role_name": r_obj.name,
                "description": ""
            })

        if not roles_list:
            await core.safe_edit_response(interaction, content="❌ 유효한 역할과 이모지 쌍이 없습니다.")
            return

        mode_val = "unique" if 단일선택 else "multiple"
        g_icon_url = getattr(getattr(guild, "icon", None), "url", None)
        v2_panel = ReactionRolePanelV2View(
            roles_list,
            title=제목,
            description=설명,
            mode=mode_val,
            guild_name=guild.name,
            guild_icon_url=g_icon_url,
            show_role_list=True,
        )

        try:
            panel_msg = await core.send_v2(채널, view=v2_panel)
        except Exception as e:
            await core.safe_edit_response(interaction, content=f"❌ 메시지 발행 실패: `{e}`")
            return

        await asyncio.to_thread(
            _save_rr_entry_locked,
            message_id=panel_msg.id,
            guild_id=guild.id,
            channel_id=채널.id,
            roles=roles_list,
            title=제목,
            description=설명,
            mode=mode_val,
            creator_id=interaction.user.id,
        )

        for r_entry in roles_list:
            e_obj, _, _ = core.parse_emoji_for_reaction(r_entry["emoji"], guild)
            try:
                if e_obj:
                    await panel_msg.add_reaction(e_obj)
                    await asyncio.sleep(0.3)
            except Exception:
                pass

        await core.safe_edit_response(interaction, content=(
                f"✅ **반응역할 패널을 발행했습니다.**\n"
                f"• 채널: {채널.mention}\n"
                f"• 배정 역할 수: `{len(roles_list)}개`\n"
                f"• 바로가기: [👉 메시지로 이동]({panel_msg.jump_url})"
            )
        )

    # ----------------------------------------------------
    # 단축 목록 및 삭제 명령어 (/반응역할목록, /반응역할삭제)
    # ----------------------------------------------------
    @app_commands.command(name="반응역할목록", description="[관리자 전용] 현재 서버에 등록된 반응역할 전체 목록을 조회합니다.")
    async def slash_list_reaction_roles(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버에서만 실행 가능합니다.", ephemeral=True)
            return

        if not _is_admin_user(interaction.user, interaction.guild, self.bot):
            await core.safe_send_response(
                interaction,
                "❌ 이 명령어는 **서버 관리자** 또는 **'역할 관리' 권한**을 보유한 멤버만 실행할 수 있습니다.",
                ephemeral=True
            )
            return

        data = await asyncio.to_thread(core.load_data)
        guild_rr = core.get_guild_reaction_roles(data, interaction.guild.id)
        entries = list(guild_rr.items())
        list_view = ReactionRoleListView(interaction.guild.id, entries)
        await core.safe_send_response(interaction, embed=list_view.build_embed(), view=list_view, ephemeral=True)

    @app_commands.command(name="반응역할삭제", description="[관리자 전용] 메시지 링크 또는 ID를 지정하여 반응역할 설정을 삭제합니다.")
    @app_commands.describe(메시지링크_또는_id="삭제할 반응역할 메시지의 링크 또는 ID")
    async def slash_delete_reaction_role(self, interaction: discord.Interaction, 메시지링크_또는_id: str):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버에서만 실행 가능합니다.", ephemeral=True)
            return

        if not _is_admin_user(interaction.user, interaction.guild, self.bot):
            await core.safe_send_response(
                interaction,
                "❌ 이 명령어는 **서버 관리자** 또는 **'역할 관리' 권한**을 보유한 멤버만 실행할 수 있습니다.",
                ephemeral=True
            )
            return

        raw = 메시지링크_또는_id.strip()
        m_id = None
        m_url = re.search(r"discord\.com/channels/\d+/\d+/(\d+)", raw)
        if m_url:
            m_id = int(m_url.group(1))
        elif raw.isdigit():
            m_id = int(raw)

        if not m_id:
            await core.safe_send_response(interaction, "❌ 올바른 메시지 링크 또는 ID를 입력해 주세요.", ephemeral=True)
            return

        await core.safe_defer(interaction, ephemeral=True)
        ok = await asyncio.to_thread(_remove_rr_entry_locked, m_id, interaction.guild.id)
        if ok:
            await core.safe_edit_response(interaction, content=f"✅ 메시지 ID `{m_id}`의 반응역할 등록을 해제했습니다.")
        else:
            await core.safe_edit_response(interaction, content="ℹ️ 현재 서버에 등록되어 있지 않거나 이미 삭제된 반응역할 메시지입니다.")

    # ====================================================
    # 🎧 핵심 이벤트 리스너: on_raw_reaction_add
    # ====================================================
    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        # 1. 봇 본인의 리액션 무시
        if not self.bot.user or payload.user_id == self.bot.user.id:
            return

        # 2. DM 무시
        if not payload.guild_id:
            return

        guild = self.bot.get_guild(payload.guild_id)
        if not guild:
            return

        data = core.get_cached_data_ro()
        if not core.is_guild_feature_enabled(guild.id, "feat_admin_roles", data):
            return
        rr_map = core.safe_get_dict(data, "reaction_roles")
        mid_str = str(payload.message_id)

        if mid_str not in rr_map:
            return

        config = rr_map[mid_str]
        if str(config.get("trigger_mode") or "both").lower() == "button":
            return
        roles_list = config.get("roles", [])

        # 3. 매칭되는 역할 찾기
        target_role_info = None
        for r_entry in roles_list:
            if core.match_payload_emoji(payload.emoji, r_entry):
                target_role_info = r_entry
                break

        if not target_role_info:
            return

        role_id = target_role_info.get("role_id")
        target_role = guild.get_role(role_id)
        if not target_role:
            return

        # 4. 멤버 객체 안전하게 획득
        member = payload.member
        if not member:
            member = guild.get_member(payload.user_id)
        if not member:
            try:
                member = await guild.fetch_member(payload.user_id)
            except Exception:
                return
        if getattr(member, "bot", False):
            return

        # 봇 권한 서열 검사
        bot_member = await _safe_get_bot_member(guild, self.bot.user)
        if not bot_member:
            return
        can_assign, _ = core.check_role_assignable(bot_member, target_role)
        if not can_assign:
            return

        # 5. 대상 역할 먼저 부여 (단일 선택 모드에서 순간 무역할 상태로 인한 자동역할 재지급 방지)
        if target_role not in member.roles:
            try:
                await member.add_roles(target_role, reason=f"이모지 반응역할 자동 지급 ({target_role_info.get('emoji')})")
            except discord.Forbidden:
                print(f"⚠️ [반응역할 오류] 봇에게 {target_role.name} 역할을 부여할 권한이 없습니다.", flush=True)
                return
            except Exception as e:
                print(f"⚠️ [반응역할 예외]: {e}", flush=True)
                return

        # 6. 단일 선택 모드 (unique) 처리: 새 역할 지급 성공 후 이전 역할 및 반응 정리
        if config.get("mode") == "unique":
            other_role_ids = [r["role_id"] for r in roles_list if r["role_id"] != role_id]
            roles_to_remove = [
                r for r in member.roles
                if r.id in other_role_ids and core.check_role_assignable(bot_member, r)[0]
            ]
            removed_role_ids = {r.id for r in roles_to_remove}
            if roles_to_remove:
                try:
                    await member.remove_roles(*roles_to_remove, reason="반응역할 단일선택 모드: 이전 역할 교체")
                except Exception:
                    pass

            # 멤버가 실제로 보유했던 이전 역할의 반응 이모지만 제거 (불필요한 API 폭주 방지)
            if removed_role_ids:
                try:
                    ch_obj = guild.get_channel(payload.channel_id) or await guild.fetch_channel(payload.channel_id)
                    if ch_obj and hasattr(ch_obj, "fetch_message"):
                        orig_msg = await ch_obj.fetch_message(payload.message_id)
                        for r_entry in roles_list:
                            if r_entry["role_id"] in removed_role_ids:
                                for rx in orig_msg.reactions:
                                    if core.match_payload_emoji(rx.emoji, r_entry):
                                        try:
                                            await orig_msg.remove_reaction(rx.emoji, member)
                                        except Exception:
                                            pass
                except Exception:
                    pass

    # ====================================================
    # 🎧 핵심 이벤트 리스너: on_raw_reaction_remove
    # ====================================================
    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent):
        # 1. 봇 본인의 리액션 무시
        if not self.bot.user or payload.user_id == self.bot.user.id:
            return

        # 2. DM 무시
        if not payload.guild_id:
            return

        guild = self.bot.get_guild(payload.guild_id)
        if not guild:
            return

        data = core.get_cached_data_ro()
        if not core.is_guild_feature_enabled(guild.id, "feat_admin_roles", data):
            return
        rr_map = core.safe_get_dict(data, "reaction_roles")
        mid_str = str(payload.message_id)

        if mid_str not in rr_map:
            return

        config = rr_map[mid_str]
        if str(config.get("trigger_mode") or "both").lower() == "button":
            return
        roles_list = config.get("roles", [])

        # 3. 매칭되는 역할 찾기
        target_role_info = None
        for r_entry in roles_list:
            if core.match_payload_emoji(payload.emoji, r_entry):
                target_role_info = r_entry
                break

        if not target_role_info:
            return

        role_id = target_role_info.get("role_id")
        target_role = guild.get_role(role_id)
        if not target_role:
            return

        # 4. 멤버 객체 안전하게 획득 (reaction_remove 시 payload.member는 항상 None임!)
        member = guild.get_member(payload.user_id)
        if not member:
            try:
                member = await guild.fetch_member(payload.user_id)
            except Exception:
                return
        if getattr(member, "bot", False):
            return

        bot_member = await _safe_get_bot_member(guild, self.bot.user)
        if not bot_member or not core.check_role_assignable(bot_member, target_role)[0]:
            return

        # 5. 대상 역할 회수
        if target_role in member.roles:
            try:
                await member.remove_roles(target_role, reason=f"이모지 반응 취소에 따른 역할 회수 ({target_role_info.get('emoji')})")
            except discord.Forbidden:
                print(f"⚠️ [반응역할 오류] 봇에게 {target_role.name} 역할을 회수할 권한이 없습니다.", flush=True)
            except Exception as e:
                print(f"⚠️ [반응역할 예외]: {e}", flush=True)

    # ====================================================
    # 🎧 메시지 삭제 시 DB 자동 정리
    # ====================================================
    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent):
        mid_str = str(payload.message_id)
        data = core.get_cached_data_ro()
        if mid_str in core.safe_get_dict(data, "reaction_roles"):
            async def _bg_clean():
                def _do_clean() -> bool:
                    with core._DATA_LOCK:
                        d = core.load_data()
                        if core.remove_reaction_role_entry(d, payload.message_id):
                            core.save_data(d)
                            return True
                        return False

                try:
                    if await asyncio.to_thread(_do_clean):
                        print(f"🧹 [반응역할 자동정리] 메시지({payload.message_id}) 삭제 감지 -> DB 정리 완료", flush=True)
                except Exception as ex:
                    print(f"⚠️ [반응역할 정리 예외]: {ex}", flush=True)
            core.spawn_background_task(_bg_clean(), name=f"rr_clean_msg_{payload.message_id}")

    # ====================================================
    # 🎧 서버 역할 삭제 시 매핑 자동 정리
    # ====================================================
    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        guild_id = role.guild.id
        data = core.get_cached_data_ro()
        rr_map = core.safe_get_dict(data, "reaction_roles")

        has_changed = False
        for _mid, cfg in list(rr_map.items()):
            if not isinstance(cfg, dict):
                continue
            if int(cfg.get("guild_id", 0)) == guild_id:
                roles_arr = [r for r in (cfg.get("roles") or []) if isinstance(r, dict)]
                if any(r.get("role_id") == role.id for r in roles_arr):
                    has_changed = True
                    break

        if has_changed:
            async def _bg_save_role_del():
                def _do_role_del() -> None:
                    with core._DATA_LOCK:
                        d = core.load_data()
                        for _mid, cfg in list(core.safe_get_dict(d, "reaction_roles").items()):
                            if not isinstance(cfg, dict):
                                continue
                            if int(cfg.get("guild_id", 0)) == guild_id:
                                roles_arr = [r for r in (cfg.get("roles") or []) if isinstance(r, dict)]
                                cfg["roles"] = [r for r in roles_arr if r.get("role_id") != role.id]
                        core.save_data(d)

                try:
                    await asyncio.to_thread(_do_role_del)
                    print(f"🧹 [반응역할 자동정리] 역할({role.name}) 삭제 감지 -> 매핑 정리 완료", flush=True)
                except Exception as ex:
                    print(f"⚠️ [반응역할 정리 예외]: {ex}", flush=True)
            core.spawn_background_task(_bg_save_role_del(), name=f"rr_clean_role_{role.id}")


async def setup(bot: commands.Bot):
    await bot.add_cog(Roles(bot))
