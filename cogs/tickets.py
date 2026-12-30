"""
cogs/tickets.py - 서버 1:1 비공개 문의 티켓 시스템 Cog
- /티켓 설정 [Admin]: 패널 채널 · 담당자 역할 · 카테고리 · 트랜스크립트 로그 채널 · 방식(channel/thread) · 1인당 최대 수
- /티켓 패널생성 [Admin]: 영구 지속 버튼 패널 발행 (봇 재시작 후에도 동작)
- /티켓닫기 (활성 티켓 채널 전용) · /티켓 멤버추가 · /티켓 멤버제거 · /티켓 목록
- 티켓 종료 시 UTF-8 .txt 전체 대화 기록(트랜스크립트) 자동 생성 · 로그 채널 아카이브 · 개설자 DM 발송
"""

from __future__ import annotations

import asyncio
import datetime
import io
import re
import unicodedata
from typing import Any, Dict, List, Optional

import discord
from discord import app_commands
from discord.ext import commands

import core
import ticket_core


_CLEAR_ROLE_KEYWORDS = {"__clear__", "해제", "초기화", "없음", "제거", "clear", "none", "reset", "null"}


_INVISIBLE_FILLERS = {"\u3164", "\u115f", "\u1160", "\uffa0", "\u2800", "\u00a0", "\u3000"}
_SEPARATING_DOTS = {"\u318d", "\u119e"}


def _clean_role_invisible(text: str) -> str:
    """유니코드 호환 정규화(NFKC) + 제로너비/공백필러(ㅤ 등)/제어문자/선행 '@' 제거."""
    s = unicodedata.normalize("NFKC", str(text or ""))
    out = []
    for ch in s:
        if ch in _INVISIBLE_FILLERS:
            out.append(" ")
            continue
        cat = unicodedata.category(ch)
        # Cf: 포맷문자(\u200b 등), Cc: 제어문자, Mn: 결합부호(variation selector 등)
        if cat in ("Cf", "Cc", "Mn"):
            continue
        out.append(ch)
    cleaned = re.sub(r"\s+", " ", "".join(out)).strip()
    while cleaned.startswith("@") or cleaned.startswith("＠"):
        cleaned = cleaned[1:].strip()
    return cleaned


def _strip_role_specials(text: str) -> str:
    """특수문자·이모지·공백필러·구분선·공백을 제거하고 핵심 문자(한글/영문/숫자)만 추출합니다."""
    s = unicodedata.normalize("NFKC", str(text or ""))
    out = []
    for ch in s:
        if ch in _INVISIBLE_FILLERS or ch in _SEPARATING_DOTS:
            continue
        cat = unicodedata.category(ch)
        if cat and cat[0] in ("L", "N"):
            out.append(ch.lower())
    return "".join(out)


def _list_guild_assignable_roles(guild: Any) -> List[Any]:
    if guild is None:
        return []
    gid = getattr(guild, "id", None)
    roles = []
    for r in (getattr(guild, "roles", None) or []):
        try:
            if getattr(r, "is_default", None) and r.is_default():
                continue
        except Exception:
            pass
        if gid is not None and getattr(r, "id", None) == gid:
            continue
        roles.append(r)
    roles.sort(key=lambda r: (-int(getattr(r, "position", 0) or 0), str(getattr(r, "name", ""))))
    return roles


async def _fetch_guild_roles_safe(guild: Any) -> List[Any]:
    roles = _list_guild_assignable_roles(guild)
    if roles or guild is None or not hasattr(guild, "fetch_roles"):
        return roles
    try:
        fetched = await guild.fetch_roles()
        gid = getattr(guild, "id", None)
        res = [
            r for r in fetched
            if not (getattr(r, "is_default", None) and r.is_default()) and getattr(r, "id", None) != gid
        ]
        res.sort(key=lambda r: (-int(getattr(r, "position", 0) or 0), str(getattr(r, "name", ""))))
        return res
    except Exception:
        return roles


async def _resolve_guild_role(guild: Any, raw_query: str) -> Optional[Any]:
    """<@&ID>, 숫자 ID, 특수문자/이모지/제로너비 문자가 포함된 역할명 모두 정확하게 매칭."""
    if guild is None:
        return None
    raw = str(raw_query or "").strip()
    if not raw:
        return None

    # 1. 멘션 <@&123456> 또는 숫자 ID 직접 조회
    m_mention = re.fullmatch(r"\s*<@&(\d+)>\s*", raw)
    rid_str = m_mention.group(1) if m_mention else (raw if re.fullmatch(r"\d{5,25}", raw) else None)
    if rid_str:
        rid = int(rid_str)
        if rid != getattr(guild, "id", -1):
            role = guild.get_role(rid) if hasattr(guild, "get_role") else None
            if role is not None:
                return role
            for r in await _fetch_guild_roles_safe(guild):
                if getattr(r, "id", None) == rid:
                    return r

    roles = _list_guild_assignable_roles(guild)
    if not roles:
        roles = await _fetch_guild_roles_safe(guild)
    if not roles:
        return None

    raw_no_at = raw.lstrip("@＠").strip()
    # 2. 원본 정확 일치
    for r in roles:
        rn = str(getattr(r, "name", ""))
        if rn == raw or (raw_no_at and rn == raw_no_at):
            return r

    clean_q = _clean_role_invisible(raw).lower()
    # 3. 유니코드 정규화 + 보이지 않는 문자 제거 후 대소문자 무시 정확 일치
    if clean_q:
        for r in roles:
            if _clean_role_invisible(getattr(r, "name", "")).lower() == clean_q:
                return r

    strip_q = _strip_role_specials(raw)
    # 4. 특수문자·공백 제거 후 핵심 문자 정확 일치 (예: "담당자" -> "『★ 담당자 ★』")
    if strip_q:
        for r in roles:
            if _strip_role_specials(getattr(r, "name", "")) == strip_q:
                return r

    # 5. 부분 일치 (가장 짧고 밀접한 이름 우선)
    candidates = []
    for r in roles:
        r_name = str(getattr(r, "name", ""))
        r_clean = _clean_role_invisible(r_name).lower()
        r_strip = _strip_role_specials(r_name)
        if clean_q and clean_q in r_clean:
            candidates.append((0, len(r_clean), r))
        elif strip_q and strip_q in r_strip:
            candidates.append((1, len(r_strip), r))
    if candidates:
        candidates.sort(key=lambda item: (item[0], item[1], -int(getattr(item[2], "position", 0) or 0)))
        return candidates[0][2]
    return None


async def _staff_role_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice[str]]:
    guild = interaction.guild
    roles = _list_guild_assignable_roles(guild)
    q_raw = str(current or "").strip()
    q_clean = _clean_role_invisible(q_raw).lower()
    q_strip = _strip_role_specials(q_raw)

    choices: List[app_commands.Choice[str]] = []
    if not q_clean or any(k in q_clean for k in ("해제", "초기", "없음", "clear", "none")):
        choices.append(app_commands.Choice(name="🔓 담당자 역할 해제 (서버 관리자 전용)", value="__CLEAR__"))

    scored = []
    for r in roles:
        r_name = str(getattr(r, "name", ""))
        r_id = str(getattr(r, "id", ""))
        r_clean = _clean_role_invisible(r_name).lower()
        r_strip = _strip_role_specials(r_name)

        if not q_raw:
            score = (0, -int(getattr(r, "position", 0) or 0))
        elif r_clean == q_clean or (q_strip and r_strip == q_strip) or r_id == q_raw:
            score = (0, len(r_name))
        elif q_clean and q_clean in r_clean:
            score = (1, len(r_name))
        elif q_strip and q_strip in r_strip:
            score = (2, len(r_name))
        elif q_raw.isdigit() and q_raw in r_id:
            score = (3, len(r_name))
        else:
            continue
        scored.append((score, r))

    scored.sort(key=lambda it: (it[0], -int(getattr(it[1], "position", 0) or 0)))
    for _, r in scored:
        if len(choices) >= 25:
            break
        mem_cnt = len(getattr(r, "members", None) or [])
        label = f"🛡️ {str(getattr(r, 'name', '역할'))[:78]} ({mem_cnt}명)"[:100]
        choices.append(app_commands.Choice(name=label, value=str(getattr(r, "id", ""))))
    return choices[:25]


def make_ticket_panel_custom_id(panel_id: Optional[str] = None) -> str:
    """티켓 패널 열기 버튼의 결정론적 custom_id를 반환합니다 (기본 패널은 레거시 ID 유지)."""
    norm_id = ticket_core.normalize_panel_id(panel_id)
    if norm_id == ticket_core.DEFAULT_TICKET_PANEL_ID:
        return "norosi:TicketPanelView:open_ticket"
    return f"norosi:TicketPanelView:open_ticket:{norm_id}"


async def _ticket_panel_autocomplete(
    interaction: discord.Interaction,
    current: str,
) -> List[app_commands.Choice[str]]:
    guild = interaction.guild
    if not guild:
        return []
    q = str(current or "").strip().lower()
    panels = ticket_core.list_ticket_panels(guild.id)
    choices: List[app_commands.Choice[str]] = []
    for p in panels:
        pid = str(p.get("id") or ticket_core.DEFAULT_TICKET_PANEL_ID)
        pname = str(p.get("name") or ticket_core.DEFAULT_TICKET_PANEL_NAME)
        ptitle = str(p.get("panel_title") or "")
        if q and q not in pname.lower() and q not in ptitle.lower() and q not in pid.lower():
            continue
        status_tag = "게시됨" if (p.get("panel_channel_id") and p.get("panel_message_id")) else "미게시"
        label = f"🎫 {pname[:75]} ({status_tag})"[:100]
        choices.append(app_commands.Choice(name=label, value=pid))
        if len(choices) >= 25:
            break
    return choices


def _is_ticket_admin(member: Any, bot: Any) -> bool:
    if member is None:
        return False
    perms = getattr(member, "guild_permissions", None)
    if perms and (getattr(perms, "administrator", False) or getattr(perms, "manage_guild", False) or getattr(perms, "manage_channels", False)):
        return True
    if core.BOT_OWNER_ID and getattr(member, "id", 0) == core.BOT_OWNER_ID:
        return True
    return False


def _is_ticket_staff(
    member: Any,
    guild_id: int,
    bot: Any,
    ticket_rec: Optional[Dict[str, Any]] = None,
    panel_id: Optional[str] = None,
) -> bool:
    if _is_ticket_admin(member, bot):
        return True
    uid = getattr(member, "id", 0)
    if ticket_rec and uid and int(ticket_rec.get("claimed_by") or 0) == int(uid):
        return True
    if member is None:
        return False
    target_rids: List[int] = []
    eff_pid = panel_id if panel_id is not None else (ticket_rec.get("panel_id") if isinstance(ticket_rec, dict) else None)
    if eff_pid is not None:
        norm_pid = ticket_core.normalize_panel_id(eff_pid)
        if norm_pid == ticket_core.DEFAULT_TICKET_PANEL_ID or ticket_core.ticket_panel_exists(guild_id, norm_pid):
            cfg = ticket_core.get_ticket_config(guild_id, panel_id=norm_pid)
            sr = cfg.get("staff_role_id")
            if sr:
                try:
                    target_rids.append(int(sr))
                except (TypeError, ValueError):
                    pass
    else:
        target_rids = ticket_core.get_all_staff_role_ids(guild_id)
    if not target_rids:
        return False
    roles = getattr(member, "roles", None) or []
    member_rids = {getattr(r, "id", 0) for r in roles}
    return any(rid in member_rids for rid in target_rids)


async def _sync_posted_ticket_panel_message(guild: Any, cfg: Dict[str, Any]) -> bool:
    """이미 게시된 티켓 패널 메시지(V1/V2)를 최신 설정 내용으로 즉시 갱신합니다."""
    if not guild or not isinstance(cfg, dict):
        return False
    panel_ch_id = cfg.get("panel_channel_id")
    panel_msg_id = cfg.get("panel_message_id")
    if not (panel_ch_id and panel_msg_id and hasattr(guild, "get_channel")):
        return False
    panel_ch = guild.get_channel(int(panel_ch_id))
    if not (panel_ch and hasattr(panel_ch, "fetch_message")):
        return False
    try:
        panel_msg = await panel_ch.fetch_message(int(panel_msg_id))
        panel_id = cfg.get("id")
        btn_label = str(cfg.get("button_label") or ticket_core.DEFAULT_TICKET_BUTTON_LABEL)
        if core.is_v2_message(panel_msg):
            g_icon_url = getattr(getattr(guild, "icon", None), "url", None)
            await core.edit_v2(panel_msg, view=TicketPanelV2View(
                title=cfg.get("panel_title"),
                description=cfg.get("panel_desc"),
                button_label=btn_label,
                guild_name=getattr(guild, "name", None),
                max_per_user=int(cfg.get("max_per_user", 2) or 2),
                thumbnail_url=g_icon_url,
                panel_id=panel_id,
                panel_name=cfg.get("name"),
            ))
        else:
            v1_view = TicketPanelView(button_label=btn_label, panel_id=panel_id)
            if getattr(panel_msg, "embeds", None):
                v1_emb = discord.Embed(
                    title=str(cfg.get("panel_title") or ticket_core.DEFAULT_TICKET_CONFIG["panel_title"])[:256],
                    description=str(cfg.get("panel_desc") or ticket_core.DEFAULT_TICKET_CONFIG["panel_desc"])[:4096],
                    color=0x5865F2,
                )
                await panel_msg.edit(embed=v1_emb, view=v1_view)
            else:
                await panel_msg.edit(view=v1_view)
        return True
    except Exception:
        return False


def _format_staff_role_display(staff_rid: Any, guild: Optional[discord.Guild] = None) -> str:
    if staff_rid:
        s_role_obj = guild.get_role(int(staff_rid)) if (guild and hasattr(guild, "get_role")) else None
        if s_role_obj is not None:
            safe_rname = str(getattr(s_role_obj, "name", "")).replace("`", "")
            return f"<@&{staff_rid}> (`{safe_rname}`)"
        return f"<@&{staff_rid}> (`ID: {staff_rid}`)"
    return "미지정 (서버 관리자 전용)"


def _build_ticket_config_embed(cfg: Dict[str, Any], guild: Optional[discord.Guild] = None) -> discord.Embed:
    p_name = str(cfg.get("name") or ticket_core.DEFAULT_TICKET_PANEL_NAME).replace("`", "")
    p_title = str(cfg.get("panel_title") or ticket_core.DEFAULT_TICKET_CONFIG["panel_title"]).replace("`", "")
    raw_desc = str(cfg.get("panel_desc") or "").strip().replace("\n", " ")
    desc_preview = (raw_desc[:120] + "…") if len(raw_desc) > 120 else (raw_desc or "-")
    if cfg.get("panel_channel_id"):
        p_ch = f"<#{cfg['panel_channel_id']}>" + (" *(📌 게시됨)*" if cfg.get("panel_message_id") else "")
    else:
        p_ch = "미지정"
    s_role = _format_staff_role_display(cfg.get("staff_role_id"), guild)
    cat_ch = f"<#{cfg['category_id']}>" if cfg.get("category_id") else "없음"
    l_ch = f"<#{cfg['log_channel_id']}>" if cfg.get("log_channel_id") else "미지정"
    btn_label_safe = str(cfg.get("button_label") or ticket_core.DEFAULT_TICKET_BUTTON_LABEL).replace("`", "")
    return discord.Embed(
        title=f"⚙️ 1:1 티켓 설정 — {p_name}",
        description=(
            f"• **티켓 이름:** `{p_name}` (`{cfg.get('id', ticket_core.DEFAULT_TICKET_PANEL_ID)}`)\n"
            f"• **패널 제목:** `{p_title}`\n"
            f"• **안내 미리보기:** {desc_preview}\n"
            f"• **패널 채널:** {p_ch}\n"
            f"• **담당자 역할:** {s_role}\n"
            f"• **카테고리:** {cat_ch}\n"
            f"• **로그 채널:** {l_ch}\n"
            f"• **패널 버튼 이름:** `{btn_label_safe}`\n"
            f"• **생성 방식:** `{'비공개 채널' if cfg['mode'] == 'channel' else '비공개 스레드'}`\n"
            f"• **동시 오픈 상한:** `{cfg['max_per_user']}개` · **서버 누적 발행:** `{cfg['counter']}건`"
        )[:4096],
        color=0x38BDF8,
        timestamp=datetime.datetime.now(core.KST),
    )


def _build_ticket_manager_embed(
    guild_id: int,
    selected_panel_id: Optional[str] = None,
    guild: Optional[discord.Guild] = None,
) -> discord.Embed:
    panels = ticket_core.list_ticket_panels(guild_id)
    sel_id = ticket_core.normalize_panel_id(selected_panel_id)
    selected = next((p for p in panels if p.get("id") == sel_id), panels[0])
    sel_id = str(selected.get("id") or ticket_core.DEFAULT_TICKET_PANEL_ID)

    lines: List[str] = []
    for idx, p in enumerate(panels, start=1):
        pid = str(p.get("id") or ticket_core.DEFAULT_TICKET_PANEL_ID)
        mark = "▶️" if pid == sel_id else "▫️"
        pname = str(p.get("name") or ticket_core.DEFAULT_TICKET_PANEL_NAME).replace("`", "")
        if p.get("panel_channel_id") and p.get("panel_message_id"):
            ch_txt = f"<#{p['panel_channel_id']}> (게시됨)"
        elif p.get("panel_channel_id"):
            ch_txt = f"<#{p['panel_channel_id']}> (미게시)"
        else:
            ch_txt = "채널 미지정"
        mode_txt = "스레드" if p.get("mode") == "thread" else "채널"
        role_txt = f"<@&{p['staff_role_id']}>" if p.get("staff_role_id") else "관리자"
        lines.append(
            f"{mark} **`#{idx}` {pname}** — {ch_txt} · {role_txt} · `{mode_txt}` · 최대 `{p.get('max_per_user', 2)}개`"
        )

    sel_name = str(selected.get("name") or ticket_core.DEFAULT_TICKET_PANEL_NAME).replace("`", "")
    sel_title = str(selected.get("panel_title") or ticket_core.DEFAULT_TICKET_CONFIG["panel_title"]).replace("`", "")
    sel_btn = str(selected.get("button_label") or ticket_core.DEFAULT_TICKET_BUTTON_LABEL).replace("`", "")
    sel_desc_raw = str(selected.get("panel_desc") or "").strip().replace("\n", " ")
    sel_desc = (sel_desc_raw[:120] + "…") if len(sel_desc_raw) > 120 else (sel_desc_raw or "-")
    sel_ch = (
        f"<#{selected['panel_channel_id']}>" + (" *(📌 게시됨)*" if selected.get("panel_message_id") else " *(미게시)*")
        if selected.get("panel_channel_id")
        else "미지정"
    )
    sel_cat = f"<#{selected['category_id']}>" if selected.get("category_id") else "없음"
    sel_log = f"<#{selected['log_channel_id']}>" if selected.get("log_channel_id") else "미지정"
    sel_role = _format_staff_role_display(selected.get("staff_role_id"), guild)

    embed = discord.Embed(
        title=f"🗂️ 다중 1:1 문의 티켓 관리 ({len(panels)}/{ticket_core.MAX_TICKET_PANELS_PER_GUILD}개)",
        description=(
            "아래 드롭다운에서 티켓 종류를 선택한 뒤 추가·내용 수정·역할/채널 설정·패널 게시·삭제를 진행하세요.\n"
            "게시된 패널을 수정하면 기존 메시지도 실시간으로 함께 갱신됩니다.\n\n"
            "**등록된 티켓 목록**\n"
            + "\n".join(lines)
        )[:4096],
        color=0x5865F2,
        timestamp=datetime.datetime.now(core.KST),
    )
    embed.add_field(
        name=f"▶️ 선택된 티켓: {sel_name}",
        value=(
            f"• **제목:** `{sel_title}`\n"
            f"• **안내:** {sel_desc}\n"
            f"• **버튼:** `{sel_btn}`\n"
            f"• **패널 채널:** {sel_ch} · **방식:** `{'비공개 스레드' if selected.get('mode') == 'thread' else '비공개 채널'}`\n"
            f"• **담당자:** {sel_role}\n"
            f"• **카테고리:** {sel_cat} · **로그:** {sel_log}\n"
            f"• **동시 오픈 상한:** `{selected.get('max_per_user', 2)}개` · **서버 누적:** `{selected.get('counter', 0)}건`"
        )[:1024],
        inline=False,
    )
    return embed


_TICKET_OPEN_INFLIGHT: set[tuple[int, int]] = set()
_TICKET_CLOSE_INFLIGHT: set[int] = set()
_TICKET_DELETE_INFLIGHT: set[int] = set()


def _ticket_max_transcript_bytes(guild: Any) -> int:
    limit = int(getattr(guild, "filesize_limit", 10 * 1024 * 1024) or 10 * 1024 * 1024)
    return max(1024 * 1024, limit - 64 * 1024)


async def _refresh_ticket_welcome_message(
    guild: Any,
    channel: Any,
    rec: Dict[str, Any],
    cfg: Dict[str, Any],
    *,
    interaction: Optional[discord.Interaction] = None,
    view: Any = None,
) -> None:
    """티켓 환영 메시지의 상태 배지·담당자 표시를 최신 rec 기준으로 갱신합니다."""
    if not guild or not isinstance(rec, dict):
        return
    opener_m = await _resolve_member_for_ticket(guild, int(rec.get("opener_id", 0) or 0))
    opener_av = getattr(getattr(opener_m, "display_avatar", None), "url", None) if opener_m else None
    v2_view = TicketWelcomeV2View(
        rec,
        cfg,
        category_label=str(rec.get("category_label") or ""),
        opener_avatar_url=opener_av,
        staff_ping_text=str(rec.get("staff_ping_text") or ""),
        image_filenames=rec.get("image_filenames") or [],
        file_filenames=rec.get("file_filenames") or [],
    )
    msg_id = int(rec.get("message_id") or 0)
    inter_msg = getattr(interaction, "message", None) if interaction is not None else None
    # 인터랙션이 환영 카드 자체에서 발생한 경우 바로 수정
    if inter_msg is not None and (msg_id == 0 or getattr(inter_msg, "id", 0) == msg_id):
        is_v2_msg = bool(core.is_layout_view(view) or core.is_v2_message(inter_msg))
        try:
            if is_v2_msg:
                await core.safe_edit_response(interaction, view=v2_view)
            else:
                await core.safe_edit_response(interaction, embed=_build_ticket_welcome_embed(rec, cfg), view=view)
            return
        except Exception:
            pass
    # 저장된 message_id로 채널에서 환영 메시지를 찾아 갱신
    if msg_id and channel is not None and hasattr(channel, "fetch_message"):
        try:
            target_msg = await channel.fetch_message(msg_id)
            if core.is_v2_message(target_msg):
                await core.edit_v2(target_msg, view=v2_view)
            else:
                await target_msg.edit(embed=_build_ticket_welcome_embed(rec, cfg))
        except Exception:
            pass


async def _resolve_member_for_ticket(guild: Any, user_id: int) -> Any:
    if not guild or not user_id:
        return None
    mem = guild.get_member(int(user_id)) if hasattr(guild, "get_member") else None
    if mem is not None:
        return mem
    if hasattr(guild, "fetch_member"):
        try:
            return await guild.fetch_member(int(user_id))
        except Exception:
            return None
    return None


async def _set_ticket_member_send(channel: Any, member: Any, can_send: bool) -> None:
    if not channel or not member or not hasattr(channel, "set_permissions"):
        return
    if hasattr(channel, "overwrites_for"):
        try:
            ow = channel.overwrites_for(member)
            ow.view_channel = True
            ow.read_message_history = True
            ow.send_messages = can_send
            await channel.set_permissions(member, overwrite=ow)
            return
        except Exception:
            pass
    await channel.set_permissions(member, view_channel=True, send_messages=can_send, read_message_history=True)


def _build_ticket_welcome_embed(rec: Dict[str, Any], cfg: Dict[str, Any]) -> discord.Embed:
    tno = int(rec.get("ticket_no", 0) or 0)
    status = rec.get("status", "open")
    status_badge = "🟢 **진행 중**" if status == "open" else "🔒 **종료됨**"
    claimed_txt = f"<@{rec['claimed_by']}> (`{rec.get('claimed_name', '')}`)" if rec.get("claimed_by") else "⏳ *대기 중*"
    staff_txt = f"<@&{cfg['staff_role_id']}>" if cfg.get("staff_role_id") else "서버 관리자"
    panel_name = str(rec.get("panel_name") or "").replace("`", "").strip()
    panel_line = f"• **티켓 종류:** `{panel_name}`\n" if panel_name else ""

    embed = discord.Embed(
        title=f"🎫 1:1 문의 티켓 #{tno:04d} — {rec.get('subject', '문의')}",
        description=(
            f"<@{rec.get('opener_id')}>님의 문의가 접수되었습니다. ({staff_txt})\n\n"
            f"• **상태:** {status_badge}\n"
            f"{panel_line}"
            f"• **요청자:** <@{rec.get('opener_id')}> (`{rec.get('opener_name', '-')}`)\n"
            f"• **담당자:** {claimed_txt}\n"
            f"• **개설 시각:** `{rec.get('created_at', '-')}`\n\n"
            f"**📝 문의 내용**\n>>> {rec.get('details', '-')}"
        )[:4096],
        color=0x22C55E if status == "open" else 0x64748B,
        timestamp=datetime.datetime.now(core.KST),
    )
    embed.set_footer(text=f"Ticket #{tno:04d}" + (f" · {panel_name}" if panel_name else ""))
    return embed


async def _collect_channel_messages_with_meta(channel: Any, limit: int = 2000) -> tuple[List[Any], bool]:
    msgs: List[Any] = []
    truncated = False
    if channel is None or not hasattr(channel, "history"):
        return msgs, truncated
    try:
        async for m in channel.history(limit=limit + 1, oldest_first=True):
            if len(msgs) >= limit:
                truncated = True
                break
            msgs.append(m)
    except Exception as e:
        print(f"⚠️ [티켓 트랜스크립트 수집 예외] {e}", flush=True)
    return msgs, truncated


async def _collect_channel_messages(channel: Any, limit: int = 2000) -> List[Any]:
    msgs, _ = await _collect_channel_messages_with_meta(channel, limit=limit)
    return msgs


def _validate_active_ticket_close_access(
    guild: Optional[discord.Guild],
    channel: Any,
    actor: Any,
    client: Any = None,
) -> tuple[bool, str, Optional[Dict[str, Any]]]:
    if not guild or not channel:
        return False, "❌ 티켓이 활성화된 서버 채널에서만 사용할 수 있습니다.", None
    rec = ticket_core.get_ticket(guild.id, getattr(channel, "id", 0))
    if not rec:
        return (
            False,
            "❌ 현재 채널에는 활성화된 티켓이 없습니다.\n-# 진행 중인 문의 티켓 채널에서만 `/티켓닫기`를 사용할 수 있습니다.",
            None,
        )
    if str(rec.get("status") or "").lower() != "open":
        return (
            False,
            "ℹ️ 이 채널의 티켓은 이미 종료되었습니다.\n-# 활성화된(진행 중인) 티켓 채널에서만 닫을 수 있습니다.",
            rec,
        )
    opener_id = int(rec.get("opener_id", 0) or 0)
    is_opener = getattr(actor, "id", 0) == opener_id
    is_staff = _is_ticket_staff(actor, guild.id, client, rec)
    if not (is_opener or is_staff):
        return False, "❌ 티켓 개설자 또는 담당자만 닫을 수 있습니다.", rec
    return True, "", rec


async def _perform_close_ticket(
    guild: Optional[discord.Guild],
    channel: Any,
    actor: Any,
    *,
    reason: Optional[str] = None,
) -> tuple[bool, str, Optional[discord.Embed], Optional[discord.File]]:
    guild_id = guild.id if guild else 0
    channel_id = getattr(channel, "id", 0)
    rec_check = ticket_core.get_ticket(guild_id, channel_id)
    if not rec_check:
        return False, "❌ 이 채널은 등록된 문의 티켓 채널이 아닙니다.", None, None
    if rec_check.get("status") == "closed":
        return False, "ℹ️ 이미 닫힌 티켓입니다.", None, None

    opener_id = int(rec_check.get("opener_id", 0) or 0)
    is_opener = getattr(actor, "id", 0) == opener_id
    is_staff = _is_ticket_staff(actor, guild_id, None, rec_check)
    if not (is_opener or is_staff):
        return False, "❌ 티켓 개설자 또는 담당자만 닫을 수 있습니다.", None, None

    msgs, truncated = await _collect_channel_messages_with_meta(channel, limit=2000)
    ok, msg, closed_rec = await asyncio.to_thread(
        ticket_core.close_ticket,
        guild_id,
        channel_id,
        getattr(actor, "id", 0),
        getattr(actor, "display_name", None) or getattr(actor, "name", "관리자"),
        reason,
    )
    if not ok or not closed_rec:
        return False, msg, None, None

    guild_name = getattr(guild, "name", "서버") if guild else "서버"
    max_bytes = _ticket_max_transcript_bytes(guild)
    filename, txt_buf = await asyncio.to_thread(
        ticket_core.format_ticket_transcript,
        closed_rec,
        guild_name,
        msgs,
        truncated=truncated,
        max_bytes=max_bytes,
    )
    raw_bytes = txt_buf.getvalue()

    # 1. 로그 채널에 트랜스크립트 .txt 업로드 (해당 티켓 패널 설정 우선)
    cfg = ticket_core.get_ticket_config(guild_id, panel_id=closed_rec.get("panel_id"))
    log_cid = cfg.get("log_channel_id")
    tno = int(closed_rec.get("ticket_no", 0) or 0)
    panel_name = str(closed_rec.get("panel_name") or "").replace("`", "").strip()
    panel_line = f"• **티켓 종류:** `{panel_name}`\n" if panel_name else ""
    reason_safe = str(closed_rec.get("close_reason") or "").replace("`", "").strip()
    reason_line = f"• **종료 사유:** `{reason_safe}`\n" if reason_safe else ""
    archive_embed = discord.Embed(
        title=f"📄 티켓 #{tno:04d} 종료 & 대화록",
        description=(
            f"{panel_line}"
            f"• **제목:** `{closed_rec.get('subject', '-')}`\n"
            f"• **개설자:** <@{opener_id}> (`{closed_rec.get('opener_name', '-')}`)\n"
            f"• **담당자:** {closed_rec.get('claimed_name') or '미지정'}\n"
            f"• **종료자:** {getattr(actor, 'display_name', '-')} (`{closed_rec.get('closed_at', '-')}`)\n"
            f"{reason_line}"
            f"• **보존 메시지:** `{len(msgs)}개`" + (" *(상한 초과 생략 포함)*" if truncated else "")
        ),
        color=0x64748B,
        timestamp=datetime.datetime.now(core.KST),
    )
    if guild and log_cid and hasattr(guild, "get_channel"):
        log_ch = guild.get_channel(int(log_cid))
        if log_ch and hasattr(log_ch, "send"):
            try:
                await core.send_v2(log_ch, embed=archive_embed,
                    file=discord.File(io.BytesIO(raw_bytes), filename=filename),)
            except Exception as le:
                print(f"⚠️ [티켓 로그 채널 전송 실패] {le}", flush=True)

    # 2. 개설자 DM 사본 발송 시도 (차단/미허용 시 무시)
    if guild and opener_id:
        opener_member = await _resolve_member_for_ticket(guild, opener_id)
        if opener_member and hasattr(opener_member, "send"):
            try:
                await opener_member.send(
                    content=f"🔒 `{guild_name}` 문의 티켓 `#{tno:04d}` 상담이 종료되었습니다. 대화록 사본을 첨부합니다.",
                    file=discord.File(io.BytesIO(raw_bytes), filename=filename),
                )
            except Exception:
                pass

    # 3. 채널 잠금 및 이름 변경 (스레드 모드는 종료 요약/대화록 발송 후 호출부에서 잠금·아카이브 처리)
    try:
        if not isinstance(channel, discord.Thread) and hasattr(channel, "set_permissions") and guild:
            if opener_id:
                op_m = await _resolve_member_for_ticket(guild, opener_id)
                if op_m:
                    await _set_ticket_member_send(channel, op_m, False)
            for mid in closed_rec.get("members") or []:
                m_obj = await _resolve_member_for_ticket(guild, int(mid))
                if m_obj:
                    await _set_ticket_member_send(channel, m_obj, False)
            if hasattr(channel, "edit"):
                cur_name = getattr(channel, "name", "")
                if not cur_name.startswith("closed-"):
                    try:
                        await asyncio.wait_for(
                            channel.edit(name=f"closed-{tno:04d}", reason=f"티켓 #{tno:04d} 종료"),
                            timeout=3.0,
                        )
                    except (asyncio.TimeoutError, Exception):
                        pass
    except Exception as perm_err:
        print(f"ℹ️ [티켓 채널 잠금 예외] {perm_err}", flush=True)

    # 4. 환영 카드 상태 배지 갱신
    await _refresh_ticket_welcome_message(guild, channel, closed_rec, cfg)

    close_embed = discord.Embed(
        title=f"🔒 티켓 #{tno:04d} 상담 종료",
        description=(
            f"• **처리자:** {getattr(actor, 'mention', getattr(actor, 'display_name', '-'))}\n"
            f"{reason_line}"
            f"• **대화록:** `{filename}` (`{len(msgs)}개` 메시지)"
        ),
        color=0xEF4444,
        timestamp=datetime.datetime.now(core.KST),
    )
    return True, msg, close_embed, discord.File(io.BytesIO(raw_bytes), filename=filename)


async def _finalize_thread_close(channel, ticket_no: int = 0):
    """스레드 모드 티켓의 종료 요약 메시지 발송 이후에 잠금·보관 처리를 수행합니다."""
    if isinstance(channel, discord.Thread):
        try:
            await channel.edit(locked=True, archived=True, reason=f"티켓 #{int(ticket_no or 0):04d} 종료")
        except Exception:
            pass


async def _backup_open_ticket_before_delete(guild, channel, rec: dict, actor):
    """열려 있는 티켓을 바로 삭제할 때도 로그 채널이 설정되어 있으면 UTF-8 대화록을 자동 백업합니다."""
    if not guild or not channel or not isinstance(rec, dict):
        return
    if str(rec.get("status", "open")) != "open":
        return
    cfg = ticket_core.get_ticket_config(guild.id, panel_id=rec.get("panel_id"))
    log_ch_id = int(cfg.get("log_channel_id", 0) or 0)
    if not log_ch_id or not hasattr(guild, "get_channel"):
        return
    log_ch = guild.get_channel(log_ch_id)
    if not log_ch or not hasattr(log_ch, "send"):
        return
    try:
        msgs, truncated = await _collect_channel_messages_with_meta(channel, limit=2000)
        filename, txt_buf = await asyncio.to_thread(
            ticket_core.format_ticket_transcript,
            rec,
            getattr(guild, "name", "서버"),
            msgs,
            truncated=truncated,
            max_bytes=_ticket_max_transcript_bytes(guild),
        )
        tno = int(rec.get("ticket_no", 0) or 0)
        opener_id = int(rec.get("opener_id", 0) or 0)
        subj = str(rec.get("subject") or "일반 문의").replace("`", "")[:80]
        log_embed = discord.Embed(
            title=f"🗑️ 티켓 #{tno:04d} 삭제 전 자동 대화록 백업",
            description=(
                f"• **개설자:** <@{opener_id}> (`{rec.get('opener_name', '-')}`)\n"
                f"• **삭제 담당자:** {getattr(actor, 'mention', getattr(actor, 'display_name', '-'))}\n"
                f"• **제목:** `{subj}` · **메시지:** `{len(msgs)}개`"
            ),
            color=0xEF4444,
            timestamp=datetime.datetime.now(core.KST),
        )
        await core.send_v2(log_ch, embed=log_embed, file=discord.File(io.BytesIO(txt_buf.getvalue()), filename=filename))
    except Exception:
        pass


# ==========================================
# 모달: 티켓 생성 & 멤버 추가 (Discord 신형 컴포넌트)
# ==========================================
_TICKET_CATEGORIES: List[tuple[str, str]] = [
    ("general", "💬 일반 문의"),
    ("report", "🚨 신고 · 제보"),
    ("suggestion", "💡 건의 · 피드백"),
    ("bug", "🛠️ 오류 · 권한 문의"),
    ("other", "📌 기타 문의"),
]
_TICKET_CATEGORY_LABEL_MAP: Dict[str, str] = dict(_TICKET_CATEGORIES)
_TICKET_IMAGE_EXTS: tuple[str, ...] = (".png", ".jpg", ".jpeg", ".webp", ".gif")
_TICKET_MAX_UPLOAD_BYTES = core.DISCORD_DEFAULT_UPLOAD_LIMIT_BYTES


async def _handle_open_ticket_click(
    interaction: discord.Interaction,
    panel_id: Optional[str] = None,
) -> None:
    if not interaction.guild:
        await core.safe_send_response(interaction, "❌ 서버 채널에서만 티켓을 열 수 있습니다.", ephemeral=True)
        return
    allowed, err_msg, cfg = ticket_core.can_open_ticket(
        interaction.guild.id,
        interaction.user.id,
        panel_id=panel_id,
    )
    if not allowed:
        await core.safe_send_response(interaction, err_msg, ephemeral=True)
        return
    await core.safe_send_modal(
        interaction,
        TicketCreateModal(
            panel_id=cfg.get("id"),
            panel_name=str(cfg.get("name") or ""),
        ),
    )


async def _handle_ticket_claim(interaction: discord.Interaction, view: Any) -> None:
    if not interaction.guild or not interaction.channel:
        await core.safe_send_response(interaction, "❌ 서버 티켓 채널에서만 사용할 수 있습니다.", ephemeral=True)
        return
    rec_cur = ticket_core.get_ticket(interaction.guild.id, interaction.channel.id)
    if not _is_ticket_staff(interaction.user, interaction.guild.id, interaction.client, rec_cur):
        await core.safe_send_response(
            interaction,
            "❌ 티켓 담당자만 사용할 수 있습니다.",
            ephemeral=True,
        )
        return
    await core.safe_defer(interaction)
    ok, msg, rec = await asyncio.to_thread(
        ticket_core.claim_ticket,
        interaction.guild.id,
        interaction.channel.id,
        interaction.user.id,
        interaction.user.display_name,
    )
    if ok and rec:
        cfg = ticket_core.get_ticket_config(interaction.guild.id, panel_id=rec.get("panel_id"))
        await _refresh_ticket_welcome_message(
            interaction.guild,
            interaction.channel,
            rec,
            cfg,
            interaction=interaction,
            view=view,
        )
    await interaction.followup.send(msg)


async def _handle_ticket_add_member(interaction: discord.Interaction) -> None:
    if not interaction.guild or not interaction.channel:
        await core.safe_send_response(interaction, "❌ 서버 티켓 채널에서만 사용할 수 있습니다.", ephemeral=True)
        return
    rec = ticket_core.get_ticket(interaction.guild.id, interaction.channel.id)
    if not _is_ticket_staff(interaction.user, interaction.guild.id, interaction.client, rec):
        await core.safe_send_response(
            interaction,
            "❌ 티켓 담당자만 사용할 수 있습니다.",
            ephemeral=True,
        )
        return
    await core.safe_send_modal(interaction, TicketMemberModal())


async def _execute_ticket_close_interaction(
    interaction: discord.Interaction,
    *,
    reason: Optional[str] = None,
    close_btn: Any = None,
) -> None:
    ok_pre, err_pre, rec_before = _validate_active_ticket_close_access(
        interaction.guild,
        interaction.channel,
        interaction.user,
        getattr(interaction, "client", None),
    )
    if not ok_pre:
        await core.safe_send_response(interaction, err_pre, ephemeral=True)
        return
    cid = int(getattr(interaction.channel, "id", 0) or 0)
    if cid in _TICKET_CLOSE_INFLIGHT:
        await core.safe_send_response(interaction, "⏳ 이미 티켓 종료를 처리 중입니다. 잠시만 기다려 주세요!", ephemeral=True)
        return
    _TICKET_CLOSE_INFLIGHT.add(cid)
    try:
        if close_btn is not None and hasattr(close_btn, "disabled"):
            close_btn.disabled = True
        await core.safe_defer(interaction)
        ok, msg, close_embed, txt_file = await _perform_close_ticket(
            interaction.guild,
            interaction.channel,
            interaction.user,
            reason=reason,
        )
        if not ok:
            if close_btn is not None and hasattr(close_btn, "disabled"):
                close_btn.disabled = False
            await interaction.followup.send(msg, ephemeral=True)
            return
        try:
            if close_embed and txt_file:
                close_v2 = TicketCloseSummaryV2View(close_embed, getattr(txt_file, "filename", None))
                await core.send_v2(interaction.followup, view=close_v2, file=txt_file, wait=True)
            else:
                await interaction.followup.send(msg)
        except Exception as send_err:
            print(f"⚠️ [티켓 종료 요약 전송 실패] {send_err}", flush=True)
            try:
                await interaction.followup.send(msg)
            except Exception:
                pass
        finally:
            await _finalize_thread_close(interaction.channel, int((rec_before or {}).get("ticket_no", 0) or 0))
    finally:
        _TICKET_CLOSE_INFLIGHT.discard(cid)


async def _handle_ticket_close(interaction: discord.Interaction, view: Any) -> None:
    close_btn = getattr(view, "btn_close", None)
    await _execute_ticket_close_interaction(interaction, close_btn=close_btn)


async def _handle_ticket_reopen(interaction: discord.Interaction) -> None:
    if not interaction.guild or not interaction.channel:
        await core.safe_send_response(interaction, "❌ 서버 티켓 채널에서만 사용할 수 있습니다.", ephemeral=True)
        return
    rec_cur = ticket_core.get_ticket(interaction.guild.id, interaction.channel.id)
    if not _is_ticket_staff(interaction.user, interaction.guild.id, interaction.client, rec_cur):
        await core.safe_send_response(
            interaction,
            "❌ 티켓 담당자만 사용할 수 있습니다.",
            ephemeral=True,
        )
        return
    await core.safe_defer(interaction)
    ok, msg, rec = await asyncio.to_thread(ticket_core.reopen_ticket, interaction.guild.id, interaction.channel.id)
    if ok and rec:
        try:
            ch = interaction.channel
            if isinstance(ch, discord.Thread):
                await ch.edit(archived=False, locked=False, reason="티켓 재개")
            elif hasattr(ch, "set_permissions"):
                op_m = await _resolve_member_for_ticket(interaction.guild, int(rec.get("opener_id", 0) or 0))
                if op_m:
                    await _set_ticket_member_send(ch, op_m, True)
                for mid in rec.get("members") or []:
                    m_obj = await _resolve_member_for_ticket(interaction.guild, int(mid))
                    if m_obj:
                        await _set_ticket_member_send(ch, m_obj, True)
                if hasattr(ch, "edit"):
                    try:
                        await asyncio.wait_for(
                            ch.edit(name=f"ticket-{int(rec.get('ticket_no', 0)):04d}", reason="티켓 재개"),
                            timeout=3.0,
                        )
                    except (asyncio.TimeoutError, Exception):
                        pass
        except Exception:
            pass
        cfg = ticket_core.get_ticket_config(interaction.guild.id, panel_id=rec.get("panel_id"))
        await _refresh_ticket_welcome_message(interaction.guild, interaction.channel, rec, cfg)
    await interaction.followup.send(msg)


async def _handle_ticket_export_txt(interaction: discord.Interaction) -> None:
    if not interaction.guild or not interaction.channel:
        await core.safe_send_response(interaction, "❌ 서버 티켓 채널에서만 사용할 수 있습니다.", ephemeral=True)
        return
    rec = ticket_core.get_ticket(interaction.guild.id, interaction.channel.id)
    if not rec:
        await core.safe_send_response(interaction, "❌ 등록된 문의 티켓이 아닙니다.", ephemeral=True)
        return
    if not _is_ticket_staff(interaction.user, interaction.guild.id, interaction.client, rec):
        await core.safe_send_response(
            interaction,
            "❌ 티켓 담당자만 사용할 수 있습니다.",
            ephemeral=True,
        )
        return
    await core.safe_defer(interaction, ephemeral=True)
    msgs, truncated = await _collect_channel_messages_with_meta(interaction.channel, limit=2000)
    filename, txt_buf = await asyncio.to_thread(
        ticket_core.format_ticket_transcript,
        rec,
        interaction.guild.name,
        msgs,
        truncated=truncated,
        max_bytes=_ticket_max_transcript_bytes(interaction.guild),
    )
    try:
        await interaction.followup.send(
            content=f"📄 티켓 대화록 (`{len(msgs)}개` 메시지" + (", 상한 초과 생략 포함" if truncated else "") + ")",
            file=discord.File(io.BytesIO(txt_buf.getvalue()), filename=filename),
            ephemeral=True,
        )
    except Exception as send_err:
        await interaction.followup.send(
            content=f"⚠️ 대화록 파일 전송 중 오류가 발생했습니다: `{send_err}`",
            ephemeral=True,
        )


async def _handle_ticket_delete(interaction: discord.Interaction) -> None:
    if not interaction.guild or not interaction.channel:
        await core.safe_send_response(interaction, "❌ 서버 티켓 채널에서만 사용할 수 있습니다.", ephemeral=True)
        return
    rec_cur = ticket_core.get_ticket(interaction.guild.id, interaction.channel.id)
    if not _is_ticket_staff(interaction.user, interaction.guild.id, interaction.client, rec_cur):
        await core.safe_send_response(
            interaction,
            "❌ 티켓 담당자만 사용할 수 있습니다.",
            ephemeral=True,
        )
        return
    if not rec_cur:
        await core.safe_send_response(interaction, "❌ 등록된 티켓을 찾을 수 없습니다.", ephemeral=True)
        return
    t_no = int(rec_cur.get("ticket_no", 0))
    confirm_view = TicketDeleteConfirmView(
        guild_id=interaction.guild.id,
        channel_id=interaction.channel.id,
        requester_id=interaction.user.id,
        ticket_no=t_no,
    )
    await core.safe_send_response(
        interaction,
        (
            f"⚠️ **티켓 `#{t_no:04d}` 채널을 영구 삭제하시겠습니까?**\n"
            "-# 대화록 보관이 필요하면 먼저 **`[📄 대화록 저장]`** 또는 **`[🔒 티켓 닫기]`** 버튼을 눌러주세요."
        ),
        view=confirm_view,
        ephemeral=True,
    )


class TicketCreateModal(core.SafeModal, title="📩 1:1 비공개 문의 티켓 작성"):
    _modal_intro = '운영진과 1:1로 대화할 비공개 문의 티켓의 유형과 내용을 작성합니다.'
    _modal_field_descriptions = {
        'category_select': '문의 성격에 맞는 카테고리를 선택하세요.',
        'subject': '문의 내용을 한눈에 알 수 있는 제목을 입력하세요.',
        'details': '구체적인 상황과 요청 사항을 자세히 작성해 주세요.',
        'attachments_upload': '스크린샷 등 증빙 파일을 첨부할 수 있습니다. (선택)',
    }
    def __init__(self, panel_id: Optional[str] = None, panel_name: str = ""):
        super().__init__()
        self.panel_id = ticket_core.normalize_panel_id(panel_id)
        self.panel_name = str(panel_name or "").strip()
        if self.panel_name and self.panel_id != ticket_core.DEFAULT_TICKET_PANEL_ID:
            self.title = f"📩 {self.panel_name[:30]} 작성"[:45]
        self.category_select = discord.ui.Select(
            required=True,
            options=[
                discord.SelectOption(label=lbl, value=val, default=(val == "general"))
                for val, lbl in _TICKET_CATEGORIES
            ],
        )
        self.subject = discord.ui.TextInput(
            placeholder="예: 역할 오류 문의 / 이벤트 제보 / 1:1 상담 요청",
            required=True,
            max_length=80,
        )
        self.details = discord.ui.TextInput(
            style=discord.TextStyle.paragraph,
            placeholder="운영진에게 전달할 구체적인 상황이나 내용을 입력해 주세요.",
            required=True,
            max_length=1000,
        )
        self.attachments_upload = discord.ui.FileUpload(
            required=False,
            max_values=3,
        )
        self.add_item(discord.ui.Label(
            text="문의 유형",
            description="가장 가까운 문의 카테고리를 선택해 주세요",
            component=self.category_select,
        ))
        self.add_item(discord.ui.Label(text="문의 제목", component=self.subject))
        self.add_item(discord.ui.Label(text="상세 내용", component=self.details))
        self.add_item(discord.ui.Label(
            text="참고 이미지 / 파일 첨부 (선택)",
            description="스크린샷·증거 파일을 최대 3개까지 바로 첨부할 수 있어요",
            component=self.attachments_upload,
        ))

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 티켓을 열 수 있습니다.", ephemeral=True)
            return

        inflight_key = (int(guild.id), int(interaction.user.id))
        if inflight_key in _TICKET_OPEN_INFLIGHT:
            await core.safe_send_response(interaction, "⏳ 이전 티켓 생성 요청을 처리 중입니다. 잠시만 기다려 주세요!", ephemeral=True)
            return
        _TICKET_OPEN_INFLIGHT.add(inflight_key)
        try:
            await core.safe_defer(interaction, ephemeral=True, thinking=True)
            allowed, err_msg, cfg = await asyncio.to_thread(
                ticket_core.can_open_ticket, guild.id, interaction.user.id, self.panel_id
            )
            if not allowed:
                await interaction.followup.send(err_msg, ephemeral=True)
                return

            eff_panel_id = str(cfg.get("id") or self.panel_id)
            eff_panel_name = str(cfg.get("name") or self.panel_name or "").strip()
            ticket_no = await asyncio.to_thread(ticket_core.reserve_next_ticket_number, guild.id)
            safe_user = re.sub(r"[^a-zA-Z0-9가-힣_-]", "", (interaction.user.name or "user"))[:12] or "user"
            ch_name = f"ticket-{ticket_no:04d}-{safe_user}".lower()

            staff_rid = cfg.get("staff_role_id")
            staff_role = guild.get_role(int(staff_rid)) if (staff_rid and hasattr(guild, "get_role")) else None

            created_ch = None
            actual_mode = cfg.get("mode", "channel")
            try:
                if actual_mode == "thread":
                    parent_ch = None
                    if cfg.get("panel_channel_id") and hasattr(guild, "get_channel"):
                        parent_ch = guild.get_channel(int(cfg["panel_channel_id"]))
                    if parent_ch is None:
                        parent_ch = interaction.channel
                    if parent_ch is not None and hasattr(parent_ch, "create_thread"):
                        created_ch = await parent_ch.create_thread(
                            name=f"ticket-{ticket_no:04d}",
                            type=discord.ChannelType.private_thread,
                            invitable=False,
                            reason=f"티켓 #{ticket_no:04d} 생성 ({interaction.user})",
                        )
                        if hasattr(created_ch, "add_user"):
                            await created_ch.add_user(interaction.user)
                            if staff_role is not None:
                                added_staff = 0
                                for m in (getattr(staff_role, "members", None) or []):
                                    if added_staff >= 25:
                                        break
                                    if getattr(m, "bot", False) or getattr(m, "id", None) == interaction.user.id:
                                        continue
                                    try:
                                        await created_ch.add_user(m)
                                        added_staff += 1
                                    except Exception:
                                        continue
                else:
                    if hasattr(guild, "create_text_channel"):
                        is_opener_staff = _is_ticket_staff(
                            interaction.user, guild.id, interaction.client, panel_id=eff_panel_id
                        )
                        opener_ow = discord.PermissionOverwrite(
                            view_channel=True,
                            send_messages=True,
                            read_message_history=True,
                            attach_files=True,
                            embed_links=True,
                        )
                        if not is_opener_staff:
                            opener_ow.manage_channels = False
                            opener_ow.manage_roles = False
                            opener_ow.manage_messages = False
                        overwrites: Dict[Any, discord.PermissionOverwrite] = {
                            guild.default_role: discord.PermissionOverwrite(view_channel=False),
                            interaction.user: opener_ow,
                        }
                        if getattr(guild, "me", None):
                            overwrites[guild.me] = discord.PermissionOverwrite(
                                view_channel=True,
                                send_messages=True,
                                manage_channels=True,
                                manage_messages=True,
                                read_message_history=True,
                                attach_files=True,
                            )
                        if staff_role is not None:
                            overwrites[staff_role] = discord.PermissionOverwrite(
                                view_channel=True,
                                send_messages=True,
                                read_message_history=True,
                                manage_messages=True,
                                attach_files=True,
                            )
                        cat_obj = None
                        if cfg.get("category_id") and hasattr(guild, "get_channel"):
                            maybe_cat = guild.get_channel(int(cfg["category_id"]))
                            if isinstance(maybe_cat, discord.CategoryChannel):
                                cat_obj = maybe_cat
                        topic_prefix = f"[{eff_panel_name}] " if eff_panel_name and eff_panel_id != ticket_core.DEFAULT_TICKET_PANEL_ID else ""
                        created_ch = await guild.create_text_channel(
                            name=ch_name,
                            category=cat_obj,
                            overwrites=overwrites,
                            topic=f"{topic_prefix}norosi 1:1 티켓 #{ticket_no:04d} | 개설자: {interaction.user} ({interaction.user.id})"[:1024],
                            reason=f"티켓 #{ticket_no:04d} 생성 ({interaction.user})",
                        )
            except discord.Forbidden:
                await asyncio.to_thread(ticket_core.rollback_ticket_number, guild.id, ticket_no)
                await interaction.followup.send(
                    "🚨 봇에게 채널/스레드 생성 및 권한 설정 권한(`채널 관리`)이 부족합니다. 서버 관리자에게 권한을 확인해 주세요.",
                    ephemeral=True,
                )
                return
            except Exception as e:
                await asyncio.to_thread(ticket_core.rollback_ticket_number, guild.id, ticket_no)
                await interaction.followup.send(f"⚠️ 티켓 채널 생성 중 오류가 발생했습니다: `{e}`", ephemeral=True)
                return

            if created_ch is None:
                await asyncio.to_thread(ticket_core.rollback_ticket_number, guild.id, ticket_no)
                await interaction.followup.send("⚠️ 이 환경에서는 티켓 채널을 생성할 수 없습니다.", ephemeral=True)
                return

            sel_cat_val = (self.category_select.values[0] if self.category_select.values else "general")
            cat_label = _TICKET_CATEGORY_LABEL_MAP.get(sel_cat_val, "💬 일반 문의")
            raw_subj = (self.subject.value or "문의").strip()
            full_subj = f"[{cat_label.split(' ', 1)[-1]}] {raw_subj}"[:120]

            uploaded_files: List[discord.File] = []
            image_filenames: List[str] = []
            file_filenames: List[str] = []
            for idx, att in enumerate(list(self.attachments_upload.values or [])[:3]):
                try:
                    att_size = int(getattr(att, "size", 0) or 0)
                    if att_size > _TICKET_MAX_UPLOAD_BYTES:
                        continue
                    safe_fn = core.sanitize_attachment_filename(getattr(att, "filename", "") or f"file_{idx + 1}")
                    unique_fn = f"t{ticket_no:04d}_{idx + 1}_{safe_fn}"
                    f_obj = await att.to_file(filename=unique_fn)
                    uploaded_files.append(f_obj)
                    if unique_fn.lower().endswith(_TICKET_IMAGE_EXTS):
                        image_filenames.append(unique_fn)
                    else:
                        file_filenames.append(unique_fn)
                except Exception:
                    continue

            ping_txt = f"{interaction.user.mention}" + (f" {staff_role.mention}" if staff_role else "")
            rec = await asyncio.to_thread(
                ticket_core.register_ticket,
                guild.id,
                created_ch.id,
                interaction.user.id,
                interaction.user.display_name,
                full_subj,
                self.details.value,
                ticket_no=ticket_no,
                mode=actual_mode,
                category_label=cat_label,
                staff_ping_text=ping_txt,
                image_filenames=image_filenames,
                file_filenames=file_filenames,
                panel_id=eff_panel_id,
                panel_name=eff_panel_name,
            )
            opener_av = getattr(getattr(interaction.user, "display_avatar", None), "url", None)
            welcome_v2 = TicketWelcomeV2View(
                rec,
                cfg,
                category_label=cat_label,
                opener_avatar_url=opener_av,
                staff_ping_text=ping_txt,
                image_filenames=image_filenames,
                file_filenames=file_filenames,
            )
            try:
                send_kw: Dict[str, Any] = {"view": welcome_v2}
                if uploaded_files:
                    send_kw["files"] = uploaded_files
                sent_welcome = await core.send_v2(created_ch, **send_kw)
                welcome_v2.message = sent_welcome
                sent_mid = getattr(sent_welcome, "id", None)
                if sent_mid:
                    await asyncio.to_thread(
                        ticket_core.update_ticket_message_id, guild.id, created_ch.id, int(sent_mid)
                    )
            except Exception as se:
                print(f"⚠️ [티켓 환영 메시지 전송 예외] {se}", flush=True)

            attach_note = f" (첨부파일 `{len(uploaded_files)}개` 포함)" if uploaded_files else ""
            await interaction.followup.send(
                f"✅ **1:1 비공개 티켓 `#{ticket_no:04d}` 개설 완료!**{attach_note} ➔ <#{created_ch.id}>",
                ephemeral=True,
            )
        finally:
            _TICKET_OPEN_INFLIGHT.discard(inflight_key)


class TicketMemberModal(core.SafeModal, title="👥 티켓에 멤버 초대"):
    _modal_intro = '현재 비공개 티켓 채널에 초대할 서버 멤버를 선택합니다.'
    _modal_field_descriptions = {
        'member_select': '초대할 서버 멤버를 최대 5명까지 선택하세요.',
    }
    def __init__(self):
        super().__init__()
        self.member_select = discord.ui.UserSelect(
            required=True,
            min_values=1,
            max_values=5,
            placeholder="초대할 멤버를 선택하세요",
        )
        self.add_item(discord.ui.TextDisplay("현재 비공개 티켓 채널에 초대할 서버 멤버를 최대 5명까지 선택해 주세요."))
        self.add_item(discord.ui.Label(
            text="초대할 멤버 선택",
            description="닉네임으로 검색해 바로 초대할 수 있어요",
            component=self.member_select,
        ))

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        channel = interaction.channel
        if not guild or not channel:
            await core.safe_send_response(interaction, "❌ 서버 티켓 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return

        rec = ticket_core.get_ticket(guild.id, channel.id)
        if not rec:
            await core.safe_send_response(interaction, "❌ 이 채널은 등록된 티켓 채널이 아닙니다.", ephemeral=True)
            return
        if not _is_ticket_staff(interaction.user, guild.id, interaction.client, rec):
            await core.safe_send_response(
                interaction,
                "❌ 티켓 담당자만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return

        selected = list(self.member_select.values or [])
        if not selected:
            await core.safe_send_response(interaction, "❌ 초대할 멤버를 선택해 주세요.", ephemeral=True)
            return

        await core.safe_defer(interaction, ephemeral=True, thinking=True)
        added_mentions: List[str] = []
        failed_notes: List[str] = []
        for u_obj in selected:
            member = u_obj if isinstance(u_obj, discord.Member) else (
                guild.get_member(int(u_obj.id)) if hasattr(guild, "get_member") else None
            )
            if member is None:
                failed_notes.append(f"`{getattr(u_obj, 'display_name', u_obj.id)}` (서버 미참여)")
                continue
            ok, msg = await asyncio.to_thread(ticket_core.add_ticket_member, guild.id, channel.id, member.id)
            if not ok:
                failed_notes.append(f"{member.mention}: {msg}")
                continue
            try:
                if isinstance(channel, discord.Thread) and hasattr(channel, "add_user"):
                    await channel.add_user(member)
                elif hasattr(channel, "set_permissions"):
                    await channel.set_permissions(
                        member,
                        view_channel=True,
                        send_messages=True,
                        read_message_history=True,
                        attach_files=True,
                        manage_channels=False,
                        manage_messages=False,
                    )
            except Exception:
                pass
            added_mentions.append(member.mention)

        lines = []
        if added_mentions:
            lines.append(f"✅ {', '.join(added_mentions)}님을 현재 티켓에 초대했습니다.")
        if failed_notes:
            lines.append("⚠️ 처리되지 않은 항목:\n" + "\n".join(f"• {n}" for n in failed_notes))
        await interaction.followup.send("\n".join(lines) or "ℹ️ 초대할 대상이 없습니다.", ephemeral=True)


class TicketButtonLabelModal(core.SafeModal, title="✏️ 티켓 패널 버튼 이름 설정"):
    _modal_intro = '티켓 패널에 표시될 열기 버튼 이름을 원하는 문구로 변경합니다.'
    _modal_field_descriptions = {
        'button_label': '최대 80자까지 입력하세요. 비우면 기본 이름으로 복원됩니다.',
    }
    def __init__(
        self,
        guild_id: int = 0,
        current_label: str = "",
        config_view: Optional["TicketConfigRoleView"] = None,
        panel_id: Optional[str] = None,
    ):
        super().__init__()
        self.guild_id = int(guild_id or 0)
        self.config_view = config_view
        resolved_pid = panel_id if panel_id is not None else getattr(config_view, "panel_id", None)
        self.panel_id = ticket_core.normalize_panel_id(resolved_pid)
        self.button_label = discord.ui.TextInput(
            placeholder="비우면 기본 이름으로 복원 (예: 🎫 1:1 문의하기)",
            default=(current_label or "")[:80],
            required=False,
            max_length=80,
        )
        self.add_item(discord.ui.TextDisplay("티켓 패널에 표시될 버튼 이름을 입력하세요. 비워두면 기본 이름으로 복원됩니다."))
        self.add_item(discord.ui.Label(
            text="티켓 열기 버튼 이름 (최대 80자)",
            component=self.button_label,
        ))

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        gid = self.guild_id or (guild.id if guild else 0)
        if not gid:
            await core.safe_send_response(interaction, "❌ 서버 정보를 확인할 수 없습니다.", ephemeral=True)
            return
        if not _is_ticket_admin(interaction.user, getattr(interaction, "client", None)):
            await core.safe_send_response(interaction, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        raw_label = (self.button_label.value or "").strip()
        cfg = await asyncio.to_thread(
            ticket_core.update_ticket_config, gid, self.panel_id, button_label=raw_label
        )
        if not cfg:
            await interaction.followup.send("⚠️ 이 티켓 설정은 이미 삭제되었습니다. `/티켓 관리`에서 최신 목록을 확인해 주세요.", ephemeral=True)
            return
        new_label = cfg["button_label"]

        panel_updated = await _sync_posted_ticket_panel_message(guild, cfg)

        if self.config_view is not None and getattr(self.config_view, "message", None) is not None:
            try:
                embed = _build_ticket_config_embed(cfg, guild)
                await core.edit_v2(self.config_view.message, embed=embed, view=self.config_view)
            except Exception:
                pass
        if self.config_view is not None and hasattr(self.config_view, "_sync_manager_view"):
            try:
                await self.config_view._sync_manager_view(guild)
            except Exception:
                pass

        safe_label = new_label.replace("`", "")
        sync_note = (
            "\n• 기존에 게시된 티켓 패널 버튼에도 즉시 반영했습니다."
            if panel_updated
            else "\n• 새로 패널을 생성하면 변경된 버튼 이름이 적용됩니다."
        )
        await interaction.followup.send(
            f"✅ 티켓 패널 버튼 이름을 **`{safe_label}`**(으)로 저장했습니다.{sync_note}",
            ephemeral=True,
        )


class TicketPanelEditModal(core.SafeModal, title="✏️ 문의 티켓 설정 수정"):
    _modal_intro = '문의 티켓의 이름, 패널 제목·안내 문구·열기 버튼 이름을 추가하거나 수정합니다.'
    _modal_field_descriptions = {
        'panel_name': '관리자 목록에 표시할 티켓 종류 이름입니다. (예: 일반 문의, 신고 제보)',
        'panel_title': '패널 카드 상단에 표시할 제목입니다.',
        'panel_desc': '유저에게 보여줄 문의 안내 문구를 입력하세요.',
        'button_label': '티켓 열기 버튼 이름입니다. 비우면 기본값이 사용됩니다.',
    }

    def __init__(
        self,
        guild_id: int = 0,
        panel_id: Optional[str] = None,
        *,
        is_create: bool = False,
        manager_view: Optional["TicketPanelManagerView"] = None,
        config_view: Optional["TicketConfigRoleView"] = None,
    ):
        super().__init__()
        self.guild_id = int(guild_id or 0)
        self.is_create = bool(is_create)
        self.panel_id = ticket_core.normalize_panel_id(panel_id)
        self.manager_view = manager_view
        self.config_view = config_view
        self.title = "➕ 새 문의 티켓 설정 추가" if self.is_create else "✏️ 문의 티켓 설정 수정"

        cur_cfg = {}
        if not self.is_create and self.guild_id:
            cur_cfg = ticket_core.get_ticket_panel(self.guild_id, self.panel_id)

        self.panel_name = discord.ui.TextInput(
            placeholder="예: 신고 제보 / 제휴 문의 / 버그 제보",
            default="" if self.is_create else str(cur_cfg.get("name") or "")[:40],
            required=True,
            max_length=40,
        )
        self.panel_title = discord.ui.TextInput(
            placeholder="예: 🚨 신고 & 제보 1:1 비공개 센터",
            default="" if self.is_create else str(cur_cfg.get("panel_title") or "")[:120],
            required=True,
            max_length=120,
        )
        self.panel_desc = discord.ui.TextInput(
            style=discord.TextStyle.paragraph,
            placeholder="예: 증거 스크린샷과 상황을 함께 작성해 주시면 운영진이 빠르게 확인합니다.",
            default="" if self.is_create else str(cur_cfg.get("panel_desc") or "")[:1000],
            required=False,
            max_length=1000,
        )
        self.button_label = discord.ui.TextInput(
            placeholder="비우면 기본 이름 사용 (예: 🚨 신고 접수하기)",
            default="" if self.is_create else str(cur_cfg.get("button_label") or "")[:80],
            required=False,
            max_length=80,
        )
        self.add_item(discord.ui.Label(text="티켓 종류 이름", component=self.panel_name))
        self.add_item(discord.ui.Label(text="패널 제목", component=self.panel_title))
        self.add_item(discord.ui.Label(text="패널 안내 문구 (선택)", component=self.panel_desc))
        self.add_item(discord.ui.Label(text="열기 버튼 이름 (선택)", component=self.button_label))

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        gid = self.guild_id or (guild.id if guild else 0)
        if not gid:
            await core.safe_send_response(interaction, "❌ 서버 정보를 확인할 수 없습니다.", ephemeral=True)
            return
        if not _is_ticket_admin(interaction.user, getattr(interaction, "client", None)):
            await core.safe_send_response(interaction, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        raw_name = (self.panel_name.value or "").strip()
        raw_title = (self.panel_title.value or "").strip()
        raw_desc = (self.panel_desc.value or "").strip()
        raw_btn = (self.button_label.value or "").strip()

        if self.is_create:
            ok, msg, created = await asyncio.to_thread(
                ticket_core.create_ticket_panel,
                gid,
                name=raw_name,
                panel_title=raw_title or raw_name,
                panel_desc=raw_desc or None,
                button_label=raw_btn or None,
            )
            if not ok or not created:
                await interaction.followup.send(msg, ephemeral=True)
                return
            if self.manager_view is not None:
                self.manager_view.selected_panel_id = str(created.get("id") or ticket_core.DEFAULT_TICKET_PANEL_ID)
                self.manager_view.refresh_options()
                m_emb = _build_ticket_manager_embed(gid, self.manager_view.selected_panel_id, guild)
                updated_mgr = False
                if getattr(interaction, "message", None) is not None and hasattr(interaction, "edit_original_response"):
                    try:
                        res_edit = await core.safe_edit_response(interaction, embed=m_emb, view=self.manager_view)
                        updated_mgr = res_edit is not None
                    except Exception:
                        updated_mgr = False
                if not updated_mgr and getattr(self.manager_view, "message", None) is not None:
                    try:
                        await core.edit_v2(self.manager_view.message, embed=m_emb, view=self.manager_view)
                    except Exception:
                        pass
            safe_name = str(created.get("name") or raw_name).replace("`", "")
            await interaction.followup.send(
                f"✅ **`{safe_name}`** 티켓 설정을 새로 추가했습니다.\n"
                "• **`[⚙️ 역할·채널]`** 메뉴에서 담당자·카테고리·로그 채널을 지정한 뒤 **`[📌 패널 게시]`** 버튼을 눌러 주세요.",
                ephemeral=True,
            )
            return

        cfg = await asyncio.to_thread(
            ticket_core.update_ticket_panel,
            gid,
            self.panel_id,
            name=raw_name,
            panel_title=raw_title or raw_name,
            panel_desc=raw_desc or None,
            button_label=raw_btn,
        )
        if not cfg:
            await interaction.followup.send("⚠️ 이 티켓 설정은 이미 삭제되었습니다. `/티켓 관리`에서 최신 목록을 확인해 주세요.", ephemeral=True)
            return
        panel_updated = await _sync_posted_ticket_panel_message(guild, cfg)

        if self.config_view is not None and getattr(self.config_view, "message", None) is not None:
            try:
                c_emb = _build_ticket_config_embed(cfg, guild)
                await core.edit_v2(self.config_view.message, embed=c_emb, view=self.config_view)
            except Exception:
                pass
        if self.manager_view is not None:
            self.manager_view.refresh_options()
            m_emb = _build_ticket_manager_embed(gid, self.manager_view.selected_panel_id, guild)
            updated_mgr = False
            if getattr(interaction, "message", None) is not None and hasattr(interaction, "edit_original_response"):
                try:
                    res_edit = await core.safe_edit_response(interaction, embed=m_emb, view=self.manager_view)
                    updated_mgr = res_edit is not None
                except Exception:
                    updated_mgr = False
            if not updated_mgr and getattr(self.manager_view, "message", None) is not None:
                try:
                    await core.edit_v2(self.manager_view.message, embed=m_emb, view=self.manager_view)
                except Exception:
                    pass
        elif self.config_view is not None and hasattr(self.config_view, "_sync_manager_view"):
            try:
                await self.config_view._sync_manager_view(guild)
            except Exception:
                pass

        safe_name = str(cfg.get("name") or raw_name).replace("`", "")
        sync_note = (
            "\n• 이미 게시된 패널 메시지에도 즉시 반영했습니다."
            if panel_updated
            else "\n• **`[📌 패널 게시]`** 버튼으로 채널에 패널을 게시하면 변경 사항이 표시됩니다."
        )
        await interaction.followup.send(
            f"✅ **`{safe_name}`** 티켓 설정을 수정했습니다.{sync_note}",
            ephemeral=True,
        )


# ==========================================
# 영구 지속 View: 티켓 열기 패널 & 티켓 제어 버튼 (V1 호환 + V2 LayoutView)
# ==========================================
class TicketPanelView(core.SafeView):
    def __init__(self, button_label: Optional[str] = None, panel_id: Optional[str] = None):
        super().__init__(timeout=None)
        self.panel_id = ticket_core.normalize_panel_id(panel_id)
        if hasattr(self, "btn_open_ticket"):
            self.btn_open_ticket.label = ticket_core.sanitize_ticket_button_label(button_label)
            self.btn_open_ticket.custom_id = make_ticket_panel_custom_id(self.panel_id)

    @discord.ui.button(
        label=ticket_core.DEFAULT_TICKET_BUTTON_LABEL,
        style=discord.ButtonStyle.primary,
        custom_id="norosi:TicketPanelView:open_ticket",
        row=0,
    )
    async def btn_open_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _handle_open_ticket_click(interaction, panel_id=self.panel_id)


class TicketPanelV2View(core.SafeLayoutView):
    """Discord Components V2 티켓 열기 패널"""

    def __init__(
        self,
        title: Optional[str] = None,
        description: Optional[str] = None,
        button_label: Optional[str] = None,
        guild_name: Optional[str] = None,
        max_per_user: int = 2,
        thumbnail_url: Optional[str] = None,
        panel_id: Optional[str] = None,
        panel_name: Optional[str] = None,
    ):
        self.panel_id = ticket_core.normalize_panel_id(panel_id)
        eff_title = (title or "🎫 1:1 비공개 문의 & 건의 티켓 센터").strip()[:120]
        eff_desc = (
            description or "아래 버튼을 누르면 운영진과 본인만 볼 수 있는 비공개 티켓이 열립니다."
        ).strip()[:1500]
        self.btn_open_ticket = discord.ui.Button(
            label=ticket_core.sanitize_ticket_button_label(button_label),
            style=discord.ButtonStyle.primary,
            custom_id=make_ticket_panel_custom_id(self.panel_id),
        )

        async def _open_cb(interaction: discord.Interaction):
            await _handle_open_ticket_click(interaction, panel_id=self.panel_id)

        self.btn_open_ticket.callback = _open_cb

        coll_rules: List[dict] = []
        lead_intro, desc_secs = core._split_v2_description_sections(eff_desc)
        use_sec_fold = len(desc_secs) >= 2
        use_long_fold = (not use_sec_fold) and (len(eff_desc) >= 260 or eff_desc.count("\n") >= 6)
        if use_sec_fold:
            header_md = f"## {eff_title}" + (f"\n{lead_intro}" if lead_intro else "")
        elif use_long_fold:
            header_md = f"## {eff_title}"
        else:
            header_md = f"## {eff_title}\n{eff_desc}"

        container_items: List[discord.ui.Item] = []
        if thumbnail_url:
            container_items.append(discord.ui.Section(
                discord.ui.TextDisplay(header_md),
                accessory=discord.ui.Thumbnail(thumbnail_url),
            ))
        else:
            container_items.append(discord.ui.TextDisplay(header_md))
        if use_sec_fold:
            detail_md = "\n\n".join(f"### {sn}\n{sv}" for sn, sv in desc_secs[:10])[:2400]
            container_items.append(discord.ui.TextDisplay(detail_md))
            coll_rules.append({
                "match_content": detail_md,
                "items": [
                    {
                        "label": core.strip_v2_collapsible_plain_text(sn, max_len=100, strip_trailing_colon=True) or f"안내 {i + 1}",
                        "description": core.summarize_v2_collapsible_description(sv, max_len=80),
                        "expanded": (i == 0 and not lead_intro),
                        "components": [{"type": 10, "content": sv[:1600]}],
                    }
                    for i, (sn, sv) in enumerate(desc_secs[:10])
                    if sv
                ],
            })
        elif use_long_fold:
            container_items.append(discord.ui.TextDisplay(eff_desc))
            coll_rules.append({
                "match_content": eff_desc,
                "items": [{
                    "label": "📋 티켓 이용 안내",
                    "description": core.summarize_v2_collapsible_description(eff_desc, max_len=80),
                    "expanded": False,
                    "components": [{"type": 10, "content": eff_desc}],
                }],
            })
        container_items.append(discord.ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small))
        p_name_clean = str(panel_name or "").strip()
        p_suffix = (
            f" · {p_name_clean}"
            if p_name_clean and self.panel_id != ticket_core.DEFAULT_TICKET_PANEL_ID
            else ""
        )
        container_items.append(discord.ui.TextDisplay(
            f"-# 🎫 {guild_name or '서버'}{p_suffix} · 1인당 동시 오픈 최대 {max_per_user}개"
        ))
        container_items.append(discord.ui.ActionRow(self.btn_open_ticket))

        super().__init__(timeout=None)
        if coll_rules:
            self._v2_layout_collapsibles = coll_rules
        self.add_item(discord.ui.Container(*container_items, accent_color=0x5865F2))


class TicketControlView(core.SafeView):
    _v2_hero_cta = ("btn_claim",)
    _v2_overflow_menus = (
        {
            "row": 0,
            "groups": (
                ("🛠️ 티켓 관리", ("btn_add_member", "btn_export_txt")),
                ("⚠️ 위험 작업", ("btn_delete",)),
            ),
        },
    )
    _v2_overflow_descriptions = {
        "btn_add_member": "이 티켓 채널에 멤버를 초대합니다.",
        "btn_export_txt": "현재까지의 대화 기록을 파일로 저장합니다.",
        "btn_delete": "티켓 채널을 영구적으로 삭제합니다.",
    }
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="🙋 담당자 접수",
        style=discord.ButtonStyle.primary,
        custom_id="norosi:TicketControlView:btn_claim",
        row=0,
    )
    async def btn_claim(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _handle_ticket_claim(interaction, self)

    @discord.ui.button(
        label="👥 멤버 추가",
        style=discord.ButtonStyle.secondary,
        custom_id="norosi:TicketControlView:btn_add_member",
        row=0,
    )
    async def btn_add_member(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _handle_ticket_add_member(interaction)

    @discord.ui.button(
        label="🔒 티켓 닫기",
        style=discord.ButtonStyle.danger,
        custom_id="norosi:TicketControlView:btn_close",
        row=0,
    )
    async def btn_close(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _handle_ticket_close(interaction, self)

    @discord.ui.button(
        label="🔓 다시 열기",
        style=discord.ButtonStyle.success,
        custom_id="norosi:TicketControlView:btn_reopen",
        row=1,
    )
    async def btn_reopen(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _handle_ticket_reopen(interaction)

    @discord.ui.button(
        label="📄 대화록 저장",
        style=discord.ButtonStyle.primary,
        custom_id="norosi:TicketControlView:btn_export_txt",
        row=1,
    )
    async def btn_export_txt(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _handle_ticket_export_txt(interaction)

    @discord.ui.button(
        label="🗑️ 티켓 삭제",
        style=discord.ButtonStyle.danger,
        custom_id="norosi:TicketControlView:btn_delete",
        row=1,
    )
    async def btn_delete(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _handle_ticket_delete(interaction)


class TicketWelcomeV2View(core.SafeLayoutView):
    """Discord Components V2 티켓 접수 환영 카드 & 제어판"""
    _v2_overflow_menus = (
        {
            'row': 0,
            'groups': (
                ('🛠️ 티켓 관리', ('btn_add_member', 'btn_export_txt')),
                ('⚠️ 위험 작업', ('btn_delete',)),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'btn_add_member': '이 티켓 채널에 멤버를 초대합니다.',
        'btn_export_txt': '현재까지의 대화 기록을 파일로 저장합니다.',
        'btn_delete': '티켓 채널을 영구적으로 삭제합니다.',
    }

    def __init__(
        self,
        rec: Optional[Dict[str, Any]] = None,
        cfg: Optional[Dict[str, Any]] = None,
        *,
        category_label: str = "",
        opener_avatar_url: Optional[str] = None,
        staff_ping_text: str = "",
        image_filenames: Optional[List[str]] = None,
        file_filenames: Optional[List[str]] = None,
    ):
        rec_d = rec if isinstance(rec, dict) else {}
        cfg_d = cfg if isinstance(cfg, dict) else {}
        eff_category_label = category_label or str(rec_d.get("category_label") or "")
        eff_staff_ping_text = staff_ping_text or str(rec_d.get("staff_ping_text") or "")
        eff_image_filenames = image_filenames if image_filenames is not None else (rec_d.get("image_filenames") or [])
        eff_file_filenames = file_filenames if file_filenames is not None else (rec_d.get("file_filenames") or [])
        tno = int(rec_d.get("ticket_no", 0) or 0)
        status = rec_d.get("status", "open")
        status_badge = "🟢 **진행 중**" if status == "open" else "🔒 **종료됨**"
        claimed_txt = (
            f"<@{rec_d['claimed_by']}> (`{rec_d.get('claimed_name', '')}`)"
            if rec_d.get("claimed_by") else "⏳ *대기 중*"
        )
        staff_txt = f"<@&{cfg_d['staff_role_id']}>" if cfg_d.get("staff_role_id") else "서버 관리자"
        opener_id = rec_d.get("opener_id")
        opener_txt = f"<@{opener_id}> (`{rec_d.get('opener_name', '-')}`)" if opener_id else "`-`"
        panel_name = str(rec_d.get("panel_name") or "").replace("`", "").strip()
        panel_line = f"• **티켓 종류:** `{panel_name}`\n" if panel_name else ""
        cat_line = f"• **유형:** {eff_category_label}\n" if eff_category_label else ""
        header_text = (
            f"## 🎫 1:1 문의 티켓 #{tno:04d} — {str(rec_d.get('subject') or '문의')[:80]}\n"
            f"{opener_txt}님의 문의가 접수되었습니다. ({staff_txt})\n"
            f"• **상태:** {status_badge}\n"
            f"{panel_line}"
            f"{cat_line}"
            f"• **담당자:** {claimed_txt}\n"
            f"• **개설 시각:** `{rec_d.get('created_at', '-')}`"
        )
        details_txt = str(rec_d.get("details") or "-")[:1500]

        items: List[discord.ui.Item] = []
        if eff_staff_ping_text:
            items.append(discord.ui.TextDisplay(eff_staff_ping_text))
        if opener_avatar_url:
            items.append(discord.ui.Section(
                discord.ui.TextDisplay(header_text),
                accessory=discord.ui.Thumbnail(opener_avatar_url),
            ))
        else:
            items.append(discord.ui.TextDisplay(header_text))
        items.append(discord.ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small))
        details_md = f"**📝 문의 내용**\n>>> {details_txt}"
        items.append(discord.ui.TextDisplay(details_md))
        welcome_coll_rules: List[dict] = []
        if len(details_txt) >= 320 or details_txt.count("\n") >= 7:
            welcome_coll_rules.append({
                "match_content": details_md,
                "items": [{
                    "label": "📝 문의 내용 상세",
                    "description": core.summarize_v2_collapsible_description(details_txt, max_len=80),
                    "expanded": False,
                    "components": [{"type": 10, "content": details_md}],
                }],
            })

        img_fns = [fn for fn in (eff_image_filenames or []) if fn][:10]
        if img_fns:
            items.append(discord.ui.MediaGallery(*(discord.MediaGalleryItem(f"attachment://{fn}") for fn in img_fns)))
        for fn in [f for f in (eff_file_filenames or []) if f][:3]:
            items.append(discord.ui.File(f"attachment://{fn}"))

        self.btn_claim = discord.ui.Button(
            label="🙋 담당자 접수",
            style=discord.ButtonStyle.primary,
            custom_id="norosi:TicketControlView:btn_claim",
        )
        self.btn_add_member = discord.ui.Button(
            label="👥 멤버 추가",
            style=discord.ButtonStyle.secondary,
            custom_id="norosi:TicketControlView:btn_add_member",
        )
        self.btn_close = discord.ui.Button(
            label="🔒 티켓 닫기",
            style=discord.ButtonStyle.danger,
            custom_id="norosi:TicketControlView:btn_close",
        )
        self.btn_reopen = discord.ui.Button(
            label="🔓 다시 열기",
            style=discord.ButtonStyle.success,
            custom_id="norosi:TicketControlView:btn_reopen",
        )
        self.btn_export_txt = discord.ui.Button(
            label="📄 대화록 저장",
            style=discord.ButtonStyle.primary,
            custom_id="norosi:TicketControlView:btn_export_txt",
        )
        self.btn_delete = discord.ui.Button(
            label="🗑️ 티켓 삭제",
            style=discord.ButtonStyle.danger,
            custom_id="norosi:TicketControlView:btn_delete",
        )

        async def _claim_cb(interaction: discord.Interaction):
            await _handle_ticket_claim(interaction, self)

        async def _add_cb(interaction: discord.Interaction):
            await _handle_ticket_add_member(interaction)

        async def _close_cb(interaction: discord.Interaction):
            await _handle_ticket_close(interaction, self)

        async def _reopen_cb(interaction: discord.Interaction):
            await _handle_ticket_reopen(interaction)

        async def _export_cb(interaction: discord.Interaction):
            await _handle_ticket_export_txt(interaction)

        async def _delete_cb(interaction: discord.Interaction):
            await _handle_ticket_delete(interaction)

        self.btn_claim.callback = _claim_cb
        self.btn_add_member.callback = _add_cb
        self.btn_close.callback = _close_cb
        self.btn_reopen.callback = _reopen_cb
        self.btn_export_txt.callback = _export_cb
        self.btn_delete.callback = _delete_cb

        items.append(discord.ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small))
        items.append(discord.ui.ActionRow(self.btn_claim, self.btn_add_member, self.btn_close))
        items.append(discord.ui.ActionRow(self.btn_reopen, self.btn_export_txt, self.btn_delete))

        super().__init__(timeout=None)
        if welcome_coll_rules:
            self._v2_layout_collapsibles = welcome_coll_rules
        accent = 0x22C55E if status == "open" else 0x64748B
        self.add_item(discord.ui.Container(*items, accent_color=accent))


class TicketCloseSummaryV2View(core.SafeLayoutView):
    """Discord Components V2 티켓 종료 요약 및 대화록 인라인 파일 카드"""

    def __init__(
        self,
        close_embed: Optional[discord.Embed] = None,
        transcript_filename: Optional[str] = None,
    ):
        title_txt = str(getattr(close_embed, "title", None) or "🔒 티켓 종료 및 대화록 저장 완료")
        desc_txt = str(getattr(close_embed, "description", None) or "티켓이 종료되었습니다.")
        close_coll_rules: List[dict] = []
        if len(desc_txt) >= 320 or desc_txt.count("\n") >= 7:
            body_md = desc_txt[:2200]
            items: List[discord.ui.Item] = [
                discord.ui.TextDisplay(f"## {title_txt}"[:250]),
                discord.ui.TextDisplay(body_md),
            ]
            close_coll_rules.append({
                "match_content": body_md,
                "items": [{
                    "label": "📋 티켓 종료 요약 상세",
                    "description": core.summarize_v2_collapsible_description(body_md, max_len=80),
                    "expanded": False,
                    "components": [{"type": 10, "content": body_md[:1600]}],
                }],
            })
        else:
            items = [
                discord.ui.TextDisplay(f"## {title_txt}\n{desc_txt}"[:2500]),
            ]
        if transcript_filename:
            items.append(discord.ui.File(f"attachment://{transcript_filename}"))

        btn_reopen = discord.ui.Button(
            label="🔓 다시 열기",
            style=discord.ButtonStyle.success,
            custom_id="norosi:TicketControlView:btn_reopen",
        )
        btn_delete = discord.ui.Button(
            label="🗑️ 티켓 삭제",
            style=discord.ButtonStyle.danger,
            custom_id="norosi:TicketControlView:btn_delete",
        )

        async def _reopen_cb(interaction: discord.Interaction):
            await _handle_ticket_reopen(interaction)

        async def _delete_cb(interaction: discord.Interaction):
            await _handle_ticket_delete(interaction)

        btn_reopen.callback = _reopen_cb
        btn_delete.callback = _delete_cb

        items.append(discord.ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small))
        items.append(discord.ui.ActionRow(btn_reopen, btn_delete))

        super().__init__(timeout=None)
        if close_coll_rules:
            self._v2_layout_collapsibles = close_coll_rules
        self.add_item(discord.ui.Container(*items, accent_color=0xEF4444))


class TicketDeleteConfirmView(core.SafeView):
    """티켓 영구 삭제 전 담당자 2단계 확인 뷰"""
    _v2_hero_cta = ("btn_confirm_delete",)

    def __init__(self, guild_id: int = 0, channel_id: int = 0, requester_id: int = 0, ticket_no: int = 0):
        super().__init__(timeout=45)
        self.guild_id = int(guild_id or 0)
        self.channel_id = int(channel_id or 0)
        self.requester_id = int(requester_id or 0)
        self.ticket_no = int(ticket_no or 0)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.requester_id and interaction.user.id != self.requester_id:
            await core.safe_send_response(interaction, "❌ 삭제를 요청한 담당자 본인만 확인할 수 있습니다.", ephemeral=True)
            return False
        gid = self.guild_id or (interaction.guild.id if interaction.guild else 0)
        cid = int(self.channel_id or (interaction.channel.id if interaction.channel else 0) or 0)
        rec = ticket_core.get_ticket(gid, cid) if (gid and cid) else None
        if not _is_ticket_staff(interaction.user, gid, getattr(interaction, "client", None), rec):
            await core.safe_send_response(interaction, "❌ 티켓 담당자만 삭제를 확인할 수 있습니다.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="🗑️ 예, 영구 삭제합니다", style=discord.ButtonStyle.danger, row=0)
    async def btn_confirm_delete(self, interaction: discord.Interaction, button: discord.ui.Button):
        gid = self.guild_id or (interaction.guild.id if interaction.guild else 0)
        cid = int(self.channel_id or (interaction.channel.id if interaction.channel else 0) or 0)
        if cid in _TICKET_DELETE_INFLIGHT:
            await core.safe_send_response(interaction, "⏳ 이미 티켓 삭제를 처리 중입니다. 잠시만 기다려 주세요!", ephemeral=True)
            return
        _TICKET_DELETE_INFLIGHT.add(cid)
        button.disabled = True
        try:
            await core.safe_defer(interaction, ephemeral=True)
            rec_before = ticket_core.get_ticket(gid, cid)
            if not rec_before:
                await core.safe_edit_response(interaction, content="❌ 이미 삭제되었거나 등록되지 않은 티켓입니다.", view=None)
                return
            if interaction.guild and interaction.channel:
                await _backup_open_ticket_before_delete(interaction.guild, interaction.channel, rec_before, interaction.user)
            ch_deleted = True
            if interaction.channel and hasattr(interaction.channel, "delete"):
                try:
                    await interaction.channel.delete(reason=f"티켓 삭제 ({interaction.user})")
                except discord.NotFound:
                    ch_deleted = True
                except discord.Forbidden:
                    ch_deleted = False
                    await core.safe_edit_response(
                        interaction,
                        content="🚨 봇에게 **`채널 관리`** 권한이 없어 티켓 채널을 삭제하지 못했습니다. 권한을 확인한 뒤 다시 시도해 주세요.",
                        view=None,
                    )
                    return
                except Exception as del_err:
                    ch_deleted = False
                    await core.safe_edit_response(
                        interaction,
                        content=f"⚠️ 티켓 채널 삭제 중 오류가 발생했습니다: `{del_err}`",
                        view=None,
                    )
                    return
            if ch_deleted:
                removed = await asyncio.to_thread(ticket_core.delete_ticket_record, gid, cid)
                tno_show = int((removed or rec_before).get("ticket_no", self.ticket_no))
                try:
                    await core.safe_edit_response(
                        interaction,
                        content=f"🗑️ 티켓 `#{tno_show:04d}` 채널을 삭제했습니다.",
                        view=None,
                    )
                except Exception:
                    pass
        finally:
            _TICKET_DELETE_INFLIGHT.discard(cid)

    @discord.ui.button(label="취소", style=discord.ButtonStyle.secondary, row=0)
    async def btn_cancel_delete(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_edit_response(interaction, content="✅ 티켓 삭제가 취소되었습니다.", view=None)


class TicketPanelDeleteConfirmView(core.SafeView):
    """비기본 티켓 설정 삭제 전 2단계 확인 뷰"""
    _v2_hero_cta = ("btn_confirm_delete",)

    def __init__(
        self,
        guild_id: int = 0,
        author_id: int = 0,
        panel_id: str = "",
        panel_name: str = "",
        manager_view: Optional["TicketPanelManagerView"] = None,
    ):
        super().__init__(timeout=45)
        self.guild_id = int(guild_id or 0)
        self.author_id = int(author_id or 0)
        self.panel_id = ticket_core.normalize_panel_id(panel_id)
        self.panel_name = str(panel_name or "")
        self.manager_view = manager_view

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.author_id and interaction.user.id != self.author_id:
            await core.safe_send_response(interaction, "❌ 삭제를 요청한 관리자만 확인할 수 있습니다.", ephemeral=True)
            return False
        if not _is_ticket_admin(interaction.user, interaction.client):
            await core.safe_send_response(interaction, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="🗑️ 예, 설정 삭제", style=discord.ButtonStyle.danger, row=0)
    async def btn_confirm_delete(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        gid = self.guild_id or (guild.id if guild else 0)
        if not gid:
            await core.safe_send_response(interaction, "❌ 서버 정보를 확인할 수 없습니다.", ephemeral=True)
            return
        button.disabled = True
        await core.safe_defer(interaction, ephemeral=True)
        ok, msg, _ = await asyncio.to_thread(ticket_core.delete_ticket_panel, gid, self.panel_id)
        if ok and self.manager_view is not None:
            self.manager_view.selected_panel_id = ticket_core.DEFAULT_TICKET_PANEL_ID
            self.manager_view.refresh_options()
            if getattr(self.manager_view, "message", None) is not None:
                try:
                    m_emb = _build_ticket_manager_embed(gid, self.manager_view.selected_panel_id, guild)
                    await core.edit_v2(self.manager_view.message, embed=m_emb, view=self.manager_view)
                except Exception:
                    pass
        suffix = "\n-# 이미 열려 있는 기존 티켓 채널·기록은 삭제되지 않고 유지됩니다." if ok else ""
        await core.safe_edit_response(interaction, content=f"{msg}{suffix}", view=None)

    @discord.ui.button(label="취소", style=discord.ButtonStyle.secondary, row=0)
    async def btn_cancel_delete(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_edit_response(interaction, content="✅ 티켓 설정 삭제가 취소되었습니다.", view=None)


class TicketPanelManagerView(core.SafeView):
    """서버별 다중 1:1 문의 티켓 추가·선택·수정·설정·게시·삭제 통합 허브"""
    _v2_hero_cta = ("btn_post_panel",)
    _v2_overflow_mode = "none"

    def __init__(
        self,
        guild_id: int = 0,
        author_id: int = 0,
        selected_panel_id: Optional[str] = None,
    ):
        super().__init__(timeout=300)
        self.guild_id = int(guild_id or 0)
        self.author_id = int(author_id or 0)
        self.selected_panel_id = ticket_core.normalize_panel_id(selected_panel_id)
        self.panel_select = discord.ui.Select(
            placeholder="🗂️ 관리할 티켓 종류 선택...",
            min_values=1,
            max_values=1,
            custom_id="norosi:TicketPanelManagerView:panel_select",
            row=0,
            options=[
                discord.SelectOption(
                    label=ticket_core.DEFAULT_TICKET_PANEL_NAME,
                    value=ticket_core.DEFAULT_TICKET_PANEL_ID,
                    default=True,
                )
            ],
        )
        self.panel_select.callback = self._on_panel_select
        self.add_item(self.panel_select)
        self.refresh_options()

    def refresh_options(self) -> None:
        panels = ticket_core.list_ticket_panels(self.guild_id)
        valid_ids = {str(p.get("id") or ticket_core.DEFAULT_TICKET_PANEL_ID) for p in panels}
        if self.selected_panel_id not in valid_ids:
            self.selected_panel_id = str(panels[0].get("id") or ticket_core.DEFAULT_TICKET_PANEL_ID)
        opts: List[discord.SelectOption] = []
        for idx, p in enumerate(panels[:25], start=1):
            pid = str(p.get("id") or ticket_core.DEFAULT_TICKET_PANEL_ID)
            pname = str(p.get("name") or ticket_core.DEFAULT_TICKET_PANEL_NAME)
            posted = "게시됨" if (p.get("panel_channel_id") and p.get("panel_message_id")) else "미게시"
            mode_kr = "스레드" if p.get("mode") == "thread" else "채널"
            opts.append(discord.SelectOption(
                label=f"#{idx} {pname}"[:100],
                value=pid,
                description=f"{posted} · {mode_kr} · 최대 {p.get('max_per_user', 2)}개"[:100],
                emoji="🎫",
                default=(pid == self.selected_panel_id),
            ))
        if not opts:
            opts = [discord.SelectOption(
                label=ticket_core.DEFAULT_TICKET_PANEL_NAME,
                value=ticket_core.DEFAULT_TICKET_PANEL_ID,
                emoji="🎫",
                default=True,
            )]
        self.panel_select.options = opts
        if hasattr(self, "btn_delete_panel"):
            self.btn_delete_panel.disabled = (self.selected_panel_id == ticket_core.DEFAULT_TICKET_PANEL_ID)

    def _restore_from_message(self, interaction: discord.Interaction) -> None:
        msg = getattr(interaction, "message", None)
        if not msg:
            self.refresh_options()
            return
        restored_id: Optional[str] = None
        rows = core.flatten_v2_action_rows(msg) or (getattr(msg, "components", None) or [])
        for row_comp in rows:
            for child in (getattr(row_comp, "children", None) or []):
                cid = str(getattr(child, "custom_id", "") or "")
                if cid == "norosi:TicketPanelManagerView:panel_select" or getattr(child, "options", None):
                    for opt in (getattr(child, "options", None) or []):
                        if getattr(opt, "default", False) and getattr(opt, "value", None):
                            restored_id = str(opt.value)
                            break
                if restored_id:
                    break
            if restored_id:
                break
        if not restored_id:
            msg_text = core.extract_message_text(msg)
            m = re.search(r"▶️\s*선택된 티켓:\s*(.+)", msg_text)
            if m:
                target_name = m.group(1).strip()
                for p in ticket_core.list_ticket_panels(self.guild_id):
                    if str(p.get("name") or "").replace("`", "").strip() == target_name:
                        restored_id = str(p.get("id") or ticket_core.DEFAULT_TICKET_PANEL_ID)
                        break
        if restored_id:
            self.selected_panel_id = ticket_core.normalize_panel_id(restored_id)
        self.refresh_options()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.author_id and interaction.user.id != self.author_id:
            await core.safe_send_response(interaction, "❌ 관리 패널을 연 관리자만 조작할 수 있습니다.", ephemeral=True)
            return False
        if not _is_ticket_admin(interaction.user, interaction.client):
            await core.safe_send_response(interaction, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
            return False
        return True

    async def _on_panel_select(self, interaction: discord.Interaction):
        guild = interaction.guild
        gid = self.guild_id or (guild.id if guild else 0)
        if not gid or not self.panel_select.values:
            await core.safe_send_response(interaction, "❌ 티켓 설정을 확인할 수 없습니다.", ephemeral=True)
            return
        self.guild_id = gid
        self.selected_panel_id = ticket_core.normalize_panel_id(self.panel_select.values[0])
        self.refresh_options()
        await core.safe_defer(interaction, ephemeral=True)
        embed = _build_ticket_manager_embed(gid, self.selected_panel_id, guild)
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="➕ 새 티켓 추가", style=discord.ButtonStyle.success, row=1)
    async def btn_create_panel(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        gid = self.guild_id or (guild.id if guild else 0)
        if not gid:
            await core.safe_send_response(interaction, "❌ 서버 정보를 확인할 수 없습니다.", ephemeral=True)
            return
        self.guild_id = gid
        await core.safe_send_modal(
            interaction,
            TicketPanelEditModal(guild_id=gid, is_create=True, manager_view=self),
        )

    @discord.ui.button(label="✏️ 내용 수정", style=discord.ButtonStyle.primary, row=1)
    async def btn_edit_panel(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        gid = self.guild_id or (guild.id if guild else 0)
        if not gid:
            await core.safe_send_response(interaction, "❌ 서버 정보를 확인할 수 없습니다.", ephemeral=True)
            return
        self.guild_id = gid
        if (
            self.selected_panel_id != ticket_core.DEFAULT_TICKET_PANEL_ID
            and not ticket_core.ticket_panel_exists(gid, self.selected_panel_id)
        ):
            self.refresh_options()
            await core.safe_send_response(
                interaction,
                "⚠️ 선택한 티켓 설정이 이미 삭제되었습니다. `/티켓 관리` 목록을 새로고침해 주세요.",
                ephemeral=True,
            )
            return
        await core.safe_send_modal(
            interaction,
            TicketPanelEditModal(
                guild_id=gid,
                panel_id=self.selected_panel_id,
                is_create=False,
                manager_view=self,
            ),
        )

    @discord.ui.button(label="⚙️ 역할·채널", style=discord.ButtonStyle.primary, row=2)
    async def btn_config_panel(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        gid = self.guild_id or (guild.id if guild else 0)
        if not gid:
            await core.safe_send_response(interaction, "❌ 서버 정보를 확인할 수 없습니다.", ephemeral=True)
            return
        self.guild_id = gid
        if (
            self.selected_panel_id != ticket_core.DEFAULT_TICKET_PANEL_ID
            and not ticket_core.ticket_panel_exists(gid, self.selected_panel_id)
        ):
            self.refresh_options()
            await core.safe_send_response(
                interaction,
                "⚠️ 선택한 티켓 설정이 이미 삭제되었습니다. `/티켓 관리` 목록을 새로고침해 주세요.",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction, ephemeral=True)
        cfg = ticket_core.get_ticket_panel(gid, self.selected_panel_id)
        cfg_view = TicketConfigRoleView(
            guild_id=gid,
            author_id=self.author_id or interaction.user.id,
            panel_id=cfg["id"],
            manager_view=self,
        )
        embed = _build_ticket_config_embed(cfg, guild)
        sent_msg = await core.send_v2(interaction.followup, embed=embed, view=cfg_view, ephemeral=True, wait=True)
        cfg_view.message = sent_msg

    @discord.ui.button(label="📌 패널 게시", style=discord.ButtonStyle.success, row=2)
    async def btn_post_panel(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        gid = self.guild_id or (guild.id if guild else 0)
        if not gid or not guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 패널을 게시할 수 있습니다.", ephemeral=True)
            return
        self.guild_id = gid
        if (
            self.selected_panel_id != ticket_core.DEFAULT_TICKET_PANEL_ID
            and not ticket_core.ticket_panel_exists(gid, self.selected_panel_id)
        ):
            self.refresh_options()
            await core.safe_send_response(
                interaction,
                "⚠️ 선택한 티켓 설정이 이미 삭제되었습니다. `/티켓 관리` 목록을 새로고침해 주세요.",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction, ephemeral=True)
        cfg = ticket_core.get_ticket_panel(gid, self.selected_panel_id)
        target_ch = (
            guild.get_channel(int(cfg["panel_channel_id"]))
            if (cfg.get("panel_channel_id") and hasattr(guild, "get_channel"))
            else None
        ) or interaction.channel
        if target_ch is None or not hasattr(target_ch, "send"):
            await interaction.followup.send("❌ 패널을 게시할 텍스트 채널을 찾을 수 없습니다.", ephemeral=True)
            return
        g_icon_url = getattr(getattr(guild, "icon", None), "url", None)
        p_view = TicketPanelV2View(
            title=cfg["panel_title"],
            description=cfg["panel_desc"],
            button_label=cfg["button_label"],
            guild_name=guild.name,
            max_per_user=int(cfg.get("max_per_user", 2) or 2),
            thumbnail_url=g_icon_url,
            panel_id=cfg["id"],
            panel_name=cfg.get("name"),
        )
        try:
            sent_panel = await core.send_v2(target_ch, view=p_view)
        except discord.Forbidden:
            await interaction.followup.send(
                f"🚨 <#{target_ch.id}> 채널에 티켓 패널을 보낼 권한(`메시지 보내기` / `임베드 링크`)이 없습니다.",
                ephemeral=True,
            )
            return
        except Exception as send_err:
            await interaction.followup.send(f"⚠️ 티켓 패널 전송 중 오류가 발생했습니다: `{send_err}`", ephemeral=True)
            return
        p_view.message = sent_panel
        await asyncio.to_thread(
            ticket_core.update_ticket_panel,
            gid,
            cfg["id"],
            panel_channel_id=target_ch.id,
            panel_message_id=getattr(sent_panel, "id", None),
        )
        self.refresh_options()
        m_emb = _build_ticket_manager_embed(gid, self.selected_panel_id, guild)
        updated_mgr = False
        if getattr(interaction, "message", None) is not None and hasattr(interaction, "edit_original_response"):
            try:
                res_edit = await core.safe_edit_response(interaction, embed=m_emb, view=self)
                updated_mgr = res_edit is not None
            except Exception:
                updated_mgr = False
        if not updated_mgr and getattr(self, "message", None) is not None:
            try:
                await core.edit_v2(self.message, embed=m_emb, view=self)
            except Exception:
                pass
        safe_name = str(cfg.get("name") or ticket_core.DEFAULT_TICKET_PANEL_NAME).replace("`", "")
        await interaction.followup.send(
            f"✅ <#{target_ch.id}> 채널에 **`{safe_name}`** 티켓 패널을 게시했습니다.",
            ephemeral=True,
        )

    @discord.ui.button(label="🗑️ 삭제", style=discord.ButtonStyle.danger, row=2)
    async def btn_delete_panel(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        gid = self.guild_id or (guild.id if guild else 0)
        if not gid:
            await core.safe_send_response(interaction, "❌ 서버 정보를 확인할 수 없습니다.", ephemeral=True)
            return
        if self.selected_panel_id == ticket_core.DEFAULT_TICKET_PANEL_ID:
            await core.safe_send_response(
                interaction,
                "⚠️ 기본 티켓 설정은 삭제할 수 없습니다. **`[✏️ 내용 수정]`** 버튼으로 수정해 주세요.",
                ephemeral=True,
            )
            return
        cfg = ticket_core.get_ticket_panel(gid, self.selected_panel_id)
        safe_name = str(cfg.get("name") or self.selected_panel_id).replace("`", "")
        confirm_view = TicketPanelDeleteConfirmView(
            guild_id=gid,
            author_id=self.author_id or interaction.user.id,
            panel_id=self.selected_panel_id,
            panel_name=safe_name,
            manager_view=self,
        )
        await core.safe_send_response(
            interaction,
            (
                f"⚠️ **`{safe_name}`** 티켓 설정을 삭제하시겠습니까?\n"
                "-# 기존에 열려 있는 티켓 채널과 대화 기록은 그대로 유지됩니다."
            ),
            view=confirm_view,
            ephemeral=True,
        )

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=3)
    async def btn_refresh_panels(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        gid = self.guild_id or (guild.id if guild else 0)
        if not gid:
            await core.safe_send_response(interaction, "❌ 서버 정보를 확인할 수 없습니다.", ephemeral=True)
            return
        self.guild_id = gid
        self.refresh_options()
        await core.safe_defer(interaction, ephemeral=True)
        embed = _build_ticket_manager_embed(gid, self.selected_panel_id, guild)
        await core.safe_edit_response(interaction, embed=embed, view=self)


class TicketConfigRoleView(core.SafeView):
    _v2_overflow_mode = "none"
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_hero_cta = ("btn_edit_button_label",)
    """특수문자·이모지 포함 역할 및 카테고리·로그채널·패널채널·방식·최대티켓수·버튼이름을 1클릭으로 설정하는 통합 티켓 설정 뷰"""
    def __init__(
        self,
        guild_id: int = 0,
        author_id: int = 0,
        panel_id: Optional[str] = None,
        manager_view: Optional["TicketPanelManagerView"] = None,
    ):
        super().__init__(timeout=300)
        self.guild_id = int(guild_id or 0)
        self.author_id = int(author_id or 0)
        self.panel_id = ticket_core.normalize_panel_id(panel_id)
        self.manager_view = manager_view

    async def _sync_manager_view(self, guild: Any) -> None:
        if self.manager_view is None:
            return
        self.manager_view.refresh_options()
        if getattr(self.manager_view, "message", None) is not None and self.guild_id:
            try:
                m_emb = _build_ticket_manager_embed(self.guild_id, self.manager_view.selected_panel_id, guild)
                await core.edit_v2(self.manager_view.message, embed=m_emb, view=self.manager_view)
            except Exception:
                pass

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.author_id and interaction.user.id != self.author_id:
            await core.safe_send_response(interaction, "❌ 설정 패널을 연 관리자만 조작할 수 있습니다.", ephemeral=True)
            return False
        if not _is_ticket_admin(interaction.user, interaction.client):
            await core.safe_send_response(interaction, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
            return False
        gid = self.guild_id or (interaction.guild.id if interaction.guild else 0)
        if (
            gid
            and self.panel_id != ticket_core.DEFAULT_TICKET_PANEL_ID
            and not ticket_core.ticket_panel_exists(gid, self.panel_id)
        ):
            await core.safe_send_response(
                interaction,
                "⚠️ 이 티켓 설정은 이미 삭제되었습니다. `/티켓 관리`에서 최신 목록을 다시 열어 주세요.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.select(
        cls=discord.ui.RoleSelect,
        placeholder="🛡️ 담당자 역할 선택...",
        min_values=1,
        max_values=1,
        row=0,
    )
    async def role_select(self, interaction: discord.Interaction, select: discord.ui.RoleSelect):
        guild = interaction.guild
        gid = self.guild_id or (guild.id if guild else 0)
        if not gid or not select.values:
            await core.safe_send_response(interaction, "❌ 서버 역할을 확인할 수 없습니다.", ephemeral=True)
            return
        picked_role = select.values[0]
        if (guild and getattr(picked_role, "id", None) == guild.id) or (getattr(picked_role, "is_default", None) and picked_role.is_default()):
            await core.safe_send_response(interaction, "❌ `@everyone` 기본 역할은 담당자 역할로 지정할 수 없습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        cfg = await asyncio.to_thread(
            ticket_core.update_ticket_config, gid, self.panel_id, staff_role_id=picked_role.id
        )
        if not cfg:
            await core.safe_edit_response(
                interaction,
                content="⚠️ 이 티켓 설정은 이미 삭제되었습니다. `/티켓 관리`에서 최신 목록을 다시 열어 주세요.",
                view=None,
            )
            return
        await self._sync_manager_view(guild)
        embed = _build_ticket_config_embed(cfg, guild)
        await core.safe_edit_response(interaction, content=f"✅ 담당자 역할을 {picked_role.mention} 로 설정했습니다.", embed=embed, view=self)

    @discord.ui.select(
        cls=discord.ui.ChannelSelect,
        channel_types=[discord.ChannelType.category],
        placeholder="📁 티켓 카테고리 선택...",
        min_values=1,
        max_values=1,
        row=1,
    )
    async def category_select(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        guild = interaction.guild
        gid = self.guild_id or (guild.id if guild else 0)
        if not gid or not select.values:
            await core.safe_send_response(interaction, "❌ 카테고리를 확인할 수 없습니다.", ephemeral=True)
            return
        picked_cat = select.values[0]
        await core.safe_defer(interaction, ephemeral=True)
        cfg = await asyncio.to_thread(
            ticket_core.update_ticket_config, gid, self.panel_id, category_id=picked_cat.id
        )
        if not cfg:
            await core.safe_edit_response(
                interaction,
                content="⚠️ 이 티켓 설정은 이미 삭제되었습니다. `/티켓 관리`에서 최신 목록을 다시 열어 주세요.",
                view=None,
            )
            return
        await self._sync_manager_view(guild)
        embed = _build_ticket_config_embed(cfg, guild)
        await core.safe_edit_response(interaction, content=f"✅ 티켓 생성 카테고리를 **{picked_cat.name}** 로 설정했습니다.", embed=embed, view=self)

    @discord.ui.select(
        cls=discord.ui.ChannelSelect,
        channel_types=[discord.ChannelType.text],
        placeholder="📜 대화록 백업 채널 선택...",
        min_values=1,
        max_values=1,
        row=2,
    )
    async def log_channel_select(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        guild = interaction.guild
        gid = self.guild_id or (guild.id if guild else 0)
        if not gid or not select.values:
            await core.safe_send_response(interaction, "❌ 채널을 확인할 수 없습니다.", ephemeral=True)
            return
        picked_ch = select.values[0]
        await core.safe_defer(interaction, ephemeral=True)
        cfg = await asyncio.to_thread(
            ticket_core.update_ticket_config, gid, self.panel_id, log_channel_id=picked_ch.id
        )
        if not cfg:
            await core.safe_edit_response(
                interaction,
                content="⚠️ 이 티켓 설정은 이미 삭제되었습니다. `/티켓 관리`에서 최신 목록을 다시 열어 주세요.",
                view=None,
            )
            return
        await self._sync_manager_view(guild)
        embed = _build_ticket_config_embed(cfg, guild)
        await core.safe_edit_response(interaction, content=f"✅ 티켓 로그 채널을 <#{picked_ch.id}> 로 설정했습니다.", embed=embed, view=self)

    @discord.ui.select(
        cls=discord.ui.ChannelSelect,
        channel_types=[discord.ChannelType.text],
        placeholder="🎫 패널 게시 채널 선택...",
        min_values=1,
        max_values=1,
        row=3,
    )
    async def panel_channel_select(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        guild = interaction.guild
        gid = self.guild_id or (guild.id if guild else 0)
        if not gid or not select.values:
            await core.safe_send_response(interaction, "❌ 채널을 확인할 수 없습니다.", ephemeral=True)
            return
        picked_ch = select.values[0]
        await core.safe_defer(interaction, ephemeral=True)
        cfg = await asyncio.to_thread(
            ticket_core.update_ticket_config, gid, self.panel_id, panel_channel_id=picked_ch.id
        )
        if not cfg:
            await core.safe_edit_response(
                interaction,
                content="⚠️ 이 티켓 설정은 이미 삭제되었습니다. `/티켓 관리`에서 최신 목록을 다시 열어 주세요.",
                view=None,
            )
            return
        await self._sync_manager_view(guild)
        embed = _build_ticket_config_embed(cfg, guild)
        await core.safe_edit_response(interaction, content=f"✅ 패널 게시 채널을 <#{picked_ch.id}> 로 설정했습니다.", embed=embed, view=self)

    @discord.ui.button(label="🔓 해제", style=discord.ButtonStyle.danger, row=4)
    async def btn_clear_staff_role(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        gid = self.guild_id or (guild.id if guild else 0)
        if not gid:
            await core.safe_send_response(interaction, "❌ 서버 정보를 확인할 수 없습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        cfg = await asyncio.to_thread(
            ticket_core.update_ticket_config, gid, self.panel_id, staff_role_id=None
        )
        if not cfg:
            await core.safe_edit_response(
                interaction,
                content="⚠️ 이 티켓 설정은 이미 삭제되었습니다. `/티켓 관리`에서 최신 목록을 다시 열어 주세요.",
                view=None,
            )
            return
        await self._sync_manager_view(guild)
        embed = _build_ticket_config_embed(cfg, guild)
        await core.safe_edit_response(interaction, content="🔓 담당자 역할 지정을 해제했습니다.", embed=embed, view=self)

    @discord.ui.button(label="📁 방식", style=discord.ButtonStyle.primary, row=4)
    async def btn_toggle_mode(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        gid = self.guild_id or (guild.id if guild else 0)
        if not gid:
            await core.safe_send_response(interaction, "❌ 서버 정보를 확인할 수 없습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        cur_cfg = await asyncio.to_thread(ticket_core.get_ticket_config, gid, None, self.panel_id)
        next_mode = "thread" if str(cur_cfg.get("mode", "channel")) == "channel" else "channel"
        cfg = await asyncio.to_thread(
            ticket_core.update_ticket_config, gid, self.panel_id, mode=next_mode
        )
        if not cfg:
            await core.safe_edit_response(
                interaction,
                content="⚠️ 이 티켓 설정은 이미 삭제되었습니다. `/티켓 관리`에서 최신 목록을 다시 열어 주세요.",
                view=None,
            )
            return
        await self._sync_manager_view(guild)
        embed = _build_ticket_config_embed(cfg, guild)
        mode_kr = "🧵 비공개 스레드" if next_mode == "thread" else "📁 비공개 텍스트 채널"
        await core.safe_edit_response(interaction, content=f"✅ 티켓 생성 방식을 **{mode_kr}** 로 전환했습니다.", embed=embed, view=self)

    @discord.ui.button(label="🔢 최대", style=discord.ButtonStyle.secondary, row=4)
    async def btn_cycle_max_tickets(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        gid = self.guild_id or (guild.id if guild else 0)
        if not gid:
            await core.safe_send_response(interaction, "❌ 서버 정보를 확인할 수 없습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        cur_cfg = await asyncio.to_thread(ticket_core.get_ticket_config, gid, None, self.panel_id)
        cur_max = int(cur_cfg.get("max_per_user", 1) or 1)
        next_max = (cur_max % 5) + 1
        cfg = await asyncio.to_thread(
            ticket_core.update_ticket_config, gid, self.panel_id, max_per_user=next_max
        )
        if not cfg:
            await core.safe_edit_response(
                interaction,
                content="⚠️ 이 티켓 설정은 이미 삭제되었습니다. `/티켓 관리`에서 최신 목록을 다시 열어 주세요.",
                view=None,
            )
            return
        await _sync_posted_ticket_panel_message(guild, cfg)
        await self._sync_manager_view(guild)
        embed = _build_ticket_config_embed(cfg, guild)
        await core.safe_edit_response(interaction, content=f"✅ 1인당 동시 오픈 최대 티켓 수를 `{next_max}개`로 변경했습니다.", embed=embed, view=self)

    @discord.ui.button(label="✏️ 버튼이름", style=discord.ButtonStyle.primary, row=4)
    async def btn_edit_button_label(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        gid = self.guild_id or (guild.id if guild else 0)
        if not gid:
            await core.safe_send_response(interaction, "❌ 서버 정보를 확인할 수 없습니다.", ephemeral=True)
            return
        cur_cfg = ticket_core.get_ticket_config(gid, panel_id=self.panel_id)
        await core.safe_send_modal(interaction, TicketButtonLabelModal(
                guild_id=gid,
                current_label=cur_cfg.get("button_label") or ticket_core.DEFAULT_TICKET_BUTTON_LABEL,
                config_view=self,
                panel_id=self.panel_id,
            )
        )



# ==========================================
# Slash Command GroupCog (/티켓)
# ==========================================
class TicketGroupCog(commands.GroupCog, name="티켓", description="🎫 1:1 비공개 문의 티켓 설정 · 패널 생성 · 대화록 관리"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="관리", description="[관리자] 여러 개의 1:1 문의 티켓 설정을 추가·선택·수정·삭제합니다.")
    async def ticket_manage_cmd(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        if not _is_ticket_admin(interaction.user, self.bot):
            await core.safe_send_response(interaction, "❌ **서버 관리자** 전용 기능입니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        view = TicketPanelManagerView(guild_id=interaction.guild.id, author_id=interaction.user.id)
        embed = _build_ticket_manager_embed(interaction.guild.id, view.selected_panel_id, interaction.guild)
        sent_msg = await core.send_v2(interaction.followup, embed=embed, view=view, ephemeral=True, wait=True)
        view.message = sent_msg

    @app_commands.command(name="설정", description="[관리자] 1:1 티켓 채널·담당자 역할·로그 채널·방식·최대 오픈 수·버튼 이름을 설정합니다.")
    @app_commands.describe(
        패널채널="문의 패널을 게시할 채널",
        담당자역할="모든 티켓을 열람·접수할 역할 (@멘션·ID·역할명 또는 해제 입력)",
        카테고리="비공개 티켓 채널이 생성될 카테고리",
        로그채널="티켓 종료 시 대화록(.txt)을 백업할 채널",
        방식="티켓 생성 방식",
        최대티켓수="유저 1명당 최대 동시 오픈 수 (1~5)",
        버튼이름="티켓 패널 열기 버튼 이름 (최대 80자 · 비우면 유지)",
        티켓="설정할 티켓 종류 (비우면 기본 티켓)",
    )
    @app_commands.autocomplete(담당자역할=_staff_role_autocomplete, 티켓=_ticket_panel_autocomplete)
    @app_commands.choices(방식=[
        app_commands.Choice(name="📁 비공개 텍스트 채널 (권장)", value="channel"),
        app_commands.Choice(name="🧵 비공개 스레드", value="thread"),
    ])
    async def ticket_config_cmd(
        self,
        interaction: discord.Interaction,
        패널채널: Optional[discord.TextChannel] = None,
        담당자역할: Optional[str] = None,
        카테고리: Optional[discord.CategoryChannel] = None,
        로그채널: Optional[discord.TextChannel] = None,
        방식: Optional[app_commands.Choice[str]] = None,
        최대티켓수: Optional[app_commands.Range[int, 1, 5]] = None,
        버튼이름: Optional[str] = None,
        티켓: Optional[str] = None,
    ):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 설정할 수 있습니다.", ephemeral=True)
            return
        if not _is_ticket_admin(interaction.user, self.bot):
            await core.safe_send_response(interaction, "❌ **서버 관리자** 전용 기능입니다.", ephemeral=True)
            return

        await core.safe_defer(interaction, ephemeral=True)
        panel_is_explicit = 티켓 is not None and str(티켓).strip() != ""
        panel_id = ticket_core.normalize_panel_id(티켓)
        if (
            panel_is_explicit
            and panel_id != ticket_core.DEFAULT_TICKET_PANEL_ID
            and not ticket_core.ticket_panel_exists(interaction.guild.id, panel_id)
        ):
            await interaction.followup.send(
                "❌ 지정한 티켓 설정을 찾을 수 없습니다. `/티켓 관리`에서 등록된 티켓을 확인해 주세요.",
                ephemeral=True,
            )
            return
        updates: Dict[str, Any] = {}
        warn_msg: Optional[str] = None
        if 패널채널 is not None:
            updates["panel_channel_id"] = 패널채널.id
        if 담당자역할 is not None:
            q_role = str(담당자역할).strip()
            if q_role.lower() in _CLEAR_ROLE_KEYWORDS:
                updates["staff_role_id"] = None
            else:
                resolved_role = await _resolve_guild_role(interaction.guild, q_role)
                if resolved_role is None:
                    safe_q = q_role.replace("`", "")[:60]
                    warn_msg = (
                        f"⚠️ `{safe_q}` 역할을 찾지 못했습니다.\n"
                        "👉 아래 역할 선택 드롭다운에서 직접 지정해 주세요."
                    )
                else:
                    updates["staff_role_id"] = resolved_role.id
        if 카테고리 is not None:
            updates["category_id"] = 카테고리.id
        if 로그채널 is not None:
            updates["log_channel_id"] = 로그채널.id
        if 방식 is not None:
            updates["mode"] = 방식.value
        if 최대티켓수 is not None:
            updates["max_per_user"] = int(최대티켓수)
        if 버튼이름 is not None:
            updates["button_label"] = ticket_core.sanitize_ticket_button_label(버튼이름)

        if updates:
            cfg = await asyncio.to_thread(
                ticket_core.update_ticket_config, interaction.guild.id, panel_id, **updates
            )
            if not cfg:
                await interaction.followup.send(
                    "❌ 지정한 티켓 설정을 찾을 수 없습니다. `/티켓 관리`에서 등록된 티켓을 확인해 주세요.",
                    ephemeral=True,
                )
                return
            if "button_label" in updates or "max_per_user" in updates:
                await _sync_posted_ticket_panel_message(interaction.guild, cfg)
        else:
            cfg = ticket_core.get_ticket_config(interaction.guild.id, panel_id=panel_id)
        embed = _build_ticket_config_embed(cfg, interaction.guild)
        view = TicketConfigRoleView(
            guild_id=interaction.guild.id,
            author_id=interaction.user.id,
            panel_id=cfg["id"],
        )
        sent_msg = await core.send_v2(interaction.followup, content=warn_msg, embed=embed, view=view, ephemeral=True, wait=True)
        view.message = sent_msg

    @app_commands.command(name="패널생성", description="[관리자] 1:1 문의 티켓 패널을 지정 채널에 생성합니다.")
    @app_commands.describe(
        채널="패널을 게시할 채널",
        제목="패널 임베드 제목",
        설명="패널 안내 문구",
        버튼이름="티켓 열기 버튼 이름 (최대 80자 · 비우면 설정값 사용)",
        티켓="게시할 티켓 종류 (비우면 기본 티켓)",
    )
    @app_commands.autocomplete(티켓=_ticket_panel_autocomplete)
    async def ticket_panel_cmd(
        self,
        interaction: discord.Interaction,
        채널: Optional[discord.TextChannel] = None,
        제목: Optional[str] = None,
        설명: Optional[str] = None,
        버튼이름: Optional[str] = None,
        티켓: Optional[str] = None,
    ):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        if not _is_ticket_admin(interaction.user, self.bot):
            await core.safe_send_response(interaction, "❌ **서버 관리자**만 티켓 패널을 생성할 수 있습니다.", ephemeral=True)
            return

        await core.safe_defer(interaction, ephemeral=True)
        panel_is_explicit = 티켓 is not None and str(티켓).strip() != ""
        panel_id = ticket_core.normalize_panel_id(티켓)
        if (
            panel_is_explicit
            and panel_id != ticket_core.DEFAULT_TICKET_PANEL_ID
            and not ticket_core.ticket_panel_exists(interaction.guild.id, panel_id)
        ):
            await interaction.followup.send(
                "❌ 지정한 티켓 설정을 찾을 수 없습니다. `/티켓 관리`에서 등록된 티켓을 확인해 주세요.",
                ephemeral=True,
            )
            return
        cfg = ticket_core.get_ticket_config(interaction.guild.id, panel_id=panel_id)
        target_ch = 채널 or (interaction.guild.get_channel(int(cfg["panel_channel_id"])) if cfg.get("panel_channel_id") else None) or interaction.channel
        if target_ch is None or not hasattr(target_ch, "send"):
            await interaction.followup.send("❌ 패널을 게시할 텍스트 채널을 찾을 수 없습니다.", ephemeral=True)
            return

        has_custom_override = bool(
            (제목 and 제목.strip())
            or (설명 and 설명.strip())
            or (버튼이름 is not None and 버튼이름.strip())
        )
        eff_title = 제목.strip()[:120] if (제목 and 제목.strip()) else cfg["panel_title"]
        eff_desc = 설명.strip()[:1500] if (설명 and 설명.strip()) else cfg["panel_desc"]
        eff_btn_label = (
            ticket_core.sanitize_ticket_button_label(버튼이름)
            if (버튼이름 is not None and 버튼이름.strip())
            else cfg["button_label"]
        )

        is_different_channel = bool(
            cfg.get("panel_channel_id")
            and target_ch
            and int(cfg["panel_channel_id"]) != int(target_ch.id)
        )
        created_panel_id: Optional[str] = None
        if (
            not panel_is_explicit
            and cfg.get("id") == ticket_core.DEFAULT_TICKET_PANEL_ID
            and cfg.get("panel_message_id")
            and (has_custom_override or is_different_channel)
        ):
            ok_create, create_msg, created_cfg = await asyncio.to_thread(
                ticket_core.create_ticket_panel,
                interaction.guild.id,
                name=ticket_core.sanitize_ticket_panel_name(eff_title, fallback="새 티켓"),
                panel_title=eff_title,
                panel_desc=eff_desc,
                button_label=eff_btn_label,
                panel_channel_id=target_ch.id,
                staff_role_id=cfg.get("staff_role_id"),
                category_id=cfg.get("category_id"),
                log_channel_id=cfg.get("log_channel_id"),
                mode=cfg.get("mode", "channel"),
                max_per_user=int(cfg.get("max_per_user", 2) or 2),
            )
            if not ok_create or not created_cfg:
                await interaction.followup.send(create_msg, ephemeral=True)
                return
            cfg = created_cfg
            created_panel_id = str(created_cfg["id"])

        g_icon_url = getattr(getattr(interaction.guild, "icon", None), "url", None)
        view = TicketPanelV2View(
            title=eff_title,
            description=eff_desc,
            button_label=eff_btn_label,
            guild_name=interaction.guild.name,
            max_per_user=int(cfg.get("max_per_user", 2) or 2),
            thumbnail_url=g_icon_url,
            panel_id=cfg["id"],
            panel_name=cfg.get("name"),
        )
        try:
            msg = await core.send_v2(target_ch, view=view)
        except discord.Forbidden:
            if created_panel_id:
                await asyncio.to_thread(ticket_core.delete_ticket_panel, interaction.guild.id, created_panel_id)
            await interaction.followup.send(
                f"🚨 <#{target_ch.id}> 채널에 티켓 패널을 보낼 권한(`메시지 보내기` / `임베드 링크`)이 없습니다.",
                ephemeral=True,
            )
            return
        except Exception as send_err:
            if created_panel_id:
                await asyncio.to_thread(ticket_core.delete_ticket_panel, interaction.guild.id, created_panel_id)
            await interaction.followup.send(f"⚠️ 티켓 패널 전송 중 오류가 발생했습니다: `{send_err}`", ephemeral=True)
            return
        view.message = msg

        updates: Dict[str, Any] = {
            "panel_channel_id": target_ch.id,
            "panel_message_id": getattr(msg, "id", None),
        }
        if not created_panel_id:
            if 제목 and 제목.strip():
                updates["panel_title"] = eff_title
                if (
                    not panel_is_explicit
                    and cfg.get("id") == ticket_core.DEFAULT_TICKET_PANEL_ID
                    and not cfg.get("panel_message_id")
                    and str(cfg.get("name") or "") == ticket_core.DEFAULT_TICKET_PANEL_NAME
                ):
                    updates["name"] = ticket_core.sanitize_ticket_panel_name(
                        eff_title,
                        fallback=ticket_core.DEFAULT_TICKET_PANEL_NAME,
                    )
            if 설명 and 설명.strip():
                updates["panel_desc"] = eff_desc
            if 버튼이름 is not None and 버튼이름.strip():
                updates["button_label"] = eff_btn_label
        updated_cfg = await asyncio.to_thread(ticket_core.update_ticket_config, interaction.guild.id, cfg["id"], **updates)
        p_label = str((updated_cfg or cfg).get("name") or ticket_core.DEFAULT_TICKET_PANEL_NAME).replace("`", "")
        new_note = " *(새 티켓 설정으로 자동 등록됨)*" if created_panel_id else ""
        await interaction.followup.send(
            f"✅ <#{target_ch.id}> 채널에 **`{p_label}`** 티켓 패널을 생성했습니다.{new_note} (버튼: `{eff_btn_label.replace('`', '')}`)",
            ephemeral=True,
        )

    @app_commands.command(name="닫기", description="[상담자/담당자] 현재 티켓을 종료하고 대화록(.txt)을 저장합니다.")
    @app_commands.describe(사유="티켓 종료 사유 (선택)")
    async def ticket_close_cmd(self, interaction: discord.Interaction, 사유: Optional[str] = None):
        await _execute_ticket_close_interaction(interaction, reason=사유)

    @app_commands.command(name="삭제", description="[담당자] 현재 문의 티켓 채널을 영구 삭제합니다.")
    async def ticket_delete_cmd(self, interaction: discord.Interaction):
        if not interaction.guild or not interaction.channel:
            await core.safe_send_response(interaction, "❌ 서버 티켓 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        rec_cur = ticket_core.get_ticket(interaction.guild.id, interaction.channel.id)
        if not _is_ticket_staff(interaction.user, interaction.guild.id, self.bot, rec_cur):
            await core.safe_send_response(
                interaction,
                "❌ 티켓 담당자만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return
        if not rec_cur:
            await core.safe_send_response(interaction, "❌ 이 채널은 등록된 문의 티켓 채널이 아닙니다.", ephemeral=True)
            return
        cid = int(getattr(interaction.channel, "id", 0) or 0)
        if cid in _TICKET_DELETE_INFLIGHT:
            await core.safe_send_response(interaction, "⏳ 이미 티켓 삭제를 처리 중입니다. 잠시만 기다려 주세요!", ephemeral=True)
            return
        _TICKET_DELETE_INFLIGHT.add(cid)
        try:
            await core.safe_defer(interaction, ephemeral=True)
            await _backup_open_ticket_before_delete(interaction.guild, interaction.channel, rec_cur, interaction.user)
            if hasattr(interaction.channel, "delete"):
                try:
                    await interaction.channel.delete(reason=f"티켓 삭제 ({interaction.user})")
                except discord.NotFound:
                    pass
                except discord.Forbidden:
                    await interaction.followup.send(
                        "🚨 봇에게 **`채널 관리`** 권한이 없어 티켓 채널을 삭제하지 못했습니다.",
                        ephemeral=True,
                    )
                    return
                except Exception as del_err:
                    await interaction.followup.send(f"⚠️ 티켓 채널 삭제 중 오류가 발생했습니다: `{del_err}`", ephemeral=True)
                    return
            removed = await asyncio.to_thread(ticket_core.delete_ticket_record, interaction.guild.id, interaction.channel.id)
            tno_show = int((removed or rec_cur).get("ticket_no", 0))
            try:
                await interaction.followup.send(f"🗑️ 티켓 `#{tno_show:04d}` 채널을 삭제했습니다.", ephemeral=True)
            except Exception:
                pass
        finally:
            _TICKET_DELETE_INFLIGHT.discard(cid)

    @app_commands.command(name="다시열기", description="[담당자] 닫힌 문의 티켓을 다시 엽니다.")
    async def ticket_reopen_cmd(self, interaction: discord.Interaction):
        if not interaction.guild or not interaction.channel:
            await core.safe_send_response(interaction, "❌ 서버 티켓 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        rec_cur = ticket_core.get_ticket(interaction.guild.id, interaction.channel.id)
        if not _is_ticket_staff(interaction.user, interaction.guild.id, self.bot, rec_cur):
            await core.safe_send_response(
                interaction,
                "❌ 티켓 담당자만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction)
        ok, msg, rec = await asyncio.to_thread(ticket_core.reopen_ticket, interaction.guild.id, interaction.channel.id)
        if ok and rec:
            try:
                ch = interaction.channel
                if isinstance(ch, discord.Thread):
                    await ch.edit(archived=False, locked=False, reason="티켓 재개")
                elif hasattr(ch, "set_permissions"):
                    op_m = await _resolve_member_for_ticket(interaction.guild, int(rec.get("opener_id", 0) or 0))
                    if op_m:
                        await _set_ticket_member_send(ch, op_m, True)
                    for mid in rec.get("members") or []:
                        m_obj = await _resolve_member_for_ticket(interaction.guild, int(mid))
                        if m_obj:
                            await _set_ticket_member_send(ch, m_obj, True)
                    if hasattr(ch, "edit"):
                        try:
                            await asyncio.wait_for(
                                ch.edit(name=f"ticket-{int(rec.get('ticket_no', 0)):04d}", reason="티켓 재개"),
                                timeout=3.0,
                            )
                        except (asyncio.TimeoutError, Exception):
                            pass
            except Exception:
                pass
            cfg = ticket_core.get_ticket_config(interaction.guild.id, panel_id=rec.get("panel_id"))
            await _refresh_ticket_welcome_message(interaction.guild, interaction.channel, rec, cfg)
        await interaction.followup.send(msg)

    @app_commands.command(name="멤버추가", description="[담당자] 현재 티켓 채널에 서버 멤버를 초대합니다.")
    @app_commands.describe(멤버="티켓에 초대할 서버 멤버")
    async def ticket_add_member_cmd(self, interaction: discord.Interaction, 멤버: discord.Member):
        if not interaction.guild or not interaction.channel:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        rec_cur = ticket_core.get_ticket(interaction.guild.id, interaction.channel.id)
        if not _is_ticket_staff(interaction.user, interaction.guild.id, self.bot, rec_cur):
            await core.safe_send_response(
                interaction,
                "❌ 티켓 담당자만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction)
        ok, msg = await asyncio.to_thread(ticket_core.add_ticket_member, interaction.guild.id, interaction.channel.id, 멤버.id)
        if ok:
            try:
                if isinstance(interaction.channel, discord.Thread):
                    await interaction.channel.add_user(멤버)
                elif hasattr(interaction.channel, "set_permissions"):
                    await interaction.channel.set_permissions(멤버, view_channel=True, send_messages=True, read_message_history=True, manage_channels=False, manage_messages=False)
            except Exception:
                pass
        await interaction.followup.send(msg)

    @app_commands.command(name="멤버제거", description="[담당자] 현재 티켓 채널에서 추가된 멤버를 제외합니다.")
    @app_commands.describe(멤버="티켓에서 제외할 서버 멤버")
    async def ticket_remove_member_cmd(self, interaction: discord.Interaction, 멤버: discord.Member):
        if not interaction.guild or not interaction.channel:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        rec_cur = ticket_core.get_ticket(interaction.guild.id, interaction.channel.id)
        if not _is_ticket_staff(interaction.user, interaction.guild.id, self.bot, rec_cur):
            await core.safe_send_response(
                interaction,
                "❌ 티켓 담당자만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction)
        ok, msg = await asyncio.to_thread(ticket_core.remove_ticket_member, interaction.guild.id, interaction.channel.id, 멤버.id)
        if ok:
            try:
                if isinstance(interaction.channel, discord.Thread):
                    await interaction.channel.remove_user(멤버)
                elif hasattr(interaction.channel, "set_permissions"):
                    await interaction.channel.set_permissions(멤버, overwrite=None)
            except Exception:
                pass
        await interaction.followup.send(msg)

    @app_commands.command(name="목록", description="[담당자] 서버의 문의 티켓 목록을 확인합니다.")
    @app_commands.describe(상태="조회할 티켓 상태 필터")
    @app_commands.choices(상태=[
        app_commands.Choice(name="전체 티켓", value="all"),
        app_commands.Choice(name="🟢 진행 중", value="open"),
        app_commands.Choice(name="🔒 종료됨", value="closed"),
    ])
    async def ticket_list_cmd(self, interaction: discord.Interaction, 상태: Optional[app_commands.Choice[str]] = None):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        if not _is_ticket_staff(interaction.user, interaction.guild.id, self.bot):
            await core.safe_send_response(
                interaction,
                "❌ 티켓 담당자만 열람할 수 있습니다.",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction, ephemeral=True)
        flt = 상태.value if 상태 else "all"
        rows = await asyncio.to_thread(ticket_core.list_guild_tickets, interaction.guild.id, flt)
        if not _is_ticket_admin(interaction.user, self.bot):
            rows = [
                r for r in rows
                if _is_ticket_staff(interaction.user, interaction.guild.id, self.bot, r)
            ]
        if not rows:
            await interaction.followup.send("📭 조건에 해당하는 문의 티켓이 없습니다.", ephemeral=True)
            return
        lines = []
        for r in rows[:20]:
            st_em = "🟢" if r.get("status") == "open" else "🔒"
            cl = f" · 담당: {r['claimed_name']}" if r.get("claimed_name") else ""
            p_tag = f"[{str(r['panel_name']).replace('`', '')}] " if r.get("panel_name") else ""
            lines.append(
                f"{st_em} **`#{int(r['ticket_no']):04d}`** <#{r['channel_id']}> — {p_tag}`{r.get('subject', '-')}` "
                f"(<@{r['opener_id']}>{cl})"
            )
        embed = discord.Embed(
            title=f"🎫 {interaction.guild.name} 티켓 현황 ({len(rows)}건)",
            description="\n".join(lines)[:4096],
            color=0x38BDF8,
            timestamp=datetime.datetime.now(core.KST),
        )
        await core.send_v2(interaction.followup, embed=embed, ephemeral=True)


class TicketStandaloneCog(commands.Cog):
    """티켓 보조 Cog (/티켓닫기 독립 슬래시 명령어 및 유령 티켓 자동 정리)"""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.guild_only()
    @app_commands.command(
        name="티켓닫기",
        description="🔒 [티켓 채널 전용] 현재 활성화된 1:1 문의 티켓을 종료하고 대화록(.txt)을 저장합니다.",
    )
    @app_commands.describe(사유="티켓 종료 사유 (선택)")
    async def ticket_close_standalone_cmd(
        self,
        interaction: discord.Interaction,
        사유: Optional[str] = None,
    ):
        await _execute_ticket_close_interaction(interaction, reason=사유)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        guild = getattr(channel, "guild", None)
        if not guild:
            return
        guild_id = guild.id
        ch_id = channel.id

        def _clean_ticket_channel():
            ticket_core.delete_ticket_record(guild_id, ch_id)
            for p_cfg in ticket_core.list_ticket_panels(guild_id):
                pid = str(p_cfg.get("id") or ticket_core.DEFAULT_TICKET_PANEL_ID)
                updates: Dict[str, Any] = {}
                if int(p_cfg.get("panel_channel_id") or 0) == ch_id:
                    updates["panel_channel_id"] = None
                    updates["panel_message_id"] = None
                if int(p_cfg.get("category_id") or 0) == ch_id:
                    updates["category_id"] = None
                if int(p_cfg.get("log_channel_id") or 0) == ch_id:
                    updates["log_channel_id"] = None
                if updates:
                    ticket_core.update_ticket_panel(guild_id, pid, **updates)

        await asyncio.to_thread(_clean_ticket_channel)

    @commands.Cog.listener()
    async def on_raw_thread_delete(self, payload: discord.RawThreadDeleteEvent):
        guild_id = getattr(payload, "guild_id", None)
        thread_id = getattr(payload, "thread_id", None)
        if not guild_id or not thread_id:
            return
        await asyncio.to_thread(ticket_core.delete_ticket_record, int(guild_id), int(thread_id))

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        guild = getattr(role, "guild", None)
        if not guild:
            return
        guild_id = guild.id
        role_id = role.id

        def _clean_ticket_role():
            for p_cfg in ticket_core.list_ticket_panels(guild_id):
                if int(p_cfg.get("staff_role_id") or 0) == role_id:
                    pid = str(p_cfg.get("id") or ticket_core.DEFAULT_TICKET_PANEL_ID)
                    ticket_core.update_ticket_panel(guild_id, pid, staff_role_id=None)

        await asyncio.to_thread(_clean_ticket_role)


async def setup(bot: commands.Bot):
    await bot.add_cog(TicketGroupCog(bot))
    await bot.add_cog(TicketStandaloneCog(bot))

