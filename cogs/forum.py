"""
cogs/forum.py - 스레드 기반 포럼 게시판 Cog (Discord Components V2)
Discord 기본 포럼 채널의 고질적 버그 없이 일반 텍스트 채널 + 공개 스레드로
완벽한 포럼 게시판(태그·추천·해결됨·고정·잠금·수정·검색·필터·패널 하단 유지)을 제공합니다.

진입 경로:
- /설정 ➔ ⚙️ 고급 1p ➔ 💬 스레드 포럼 (관리자 통합 스튜디오)
- 채널에 게시된 영구 포럼 패널의 [📝 새 게시글 작성] · [📋 글 목록 · 검색] · [🔄 새로고침] · [⚙️ 게시판 관리]
- 스레드 내부 고정 카드의 [👍 추천] · [✅ 해결됨] · [✏️ 수정] · [🏷️ 태그] · [⋯ 관리]
- 프리픽스 명령어: !포럼, !포럼글쓰기
"""

from __future__ import annotations

import asyncio
import datetime
import io
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import discord
from discord.ext import commands

import core
import forum_core


# 동시 게시글 작성 중복 방지 / 게시판 패널 동시 갱신 직렬화 락
_FORUM_POST_INFLIGHT: set[Tuple[int, str, int]] = set()
_BOARD_PANEL_LOCKS: Dict[Tuple[int, str], asyncio.Lock] = {}
# 포럼 전용 모드 안내 도배 방지 (채널별 마지막 안내 시각)
_FORUM_ONLY_NOTICE_TS: Dict[int, float] = {}


def _get_board_panel_lock(guild_id: int, board_id: str) -> asyncio.Lock:
    key = (int(guild_id or 0), forum_core.normalize_board_id(board_id))
    lock = _BOARD_PANEL_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _BOARD_PANEL_LOCKS[key] = lock
    return lock


def _is_guild_admin(user: Any, bot: Any = None) -> bool:
    try:
        if bot is not None and core.is_owner_id(getattr(user, "id", 0)):
            return True
    except Exception:
        pass
    perms = getattr(user, "guild_permissions", None)
    if perms is not None and (getattr(perms, "administrator", False) or getattr(perms, "manage_guild", False)):
        return True
    return False


def _is_board_mod(user: Any, board: Optional[dict], bot: Any = None) -> bool:
    if _is_guild_admin(user, bot):
        return True
    perms = getattr(user, "guild_permissions", None)
    if perms is not None and getattr(perms, "manage_threads", False):
        return True
    if board and board.get("mod_role_id"):
        mod_rid = int(board["mod_role_id"])
        for r in (getattr(user, "roles", None) or []):
            if getattr(r, "id", None) == mod_rid:
                return True
    return False


def _can_user_create_post(user: Any, board: Optional[dict], bot: Any = None) -> Tuple[bool, str]:
    if not board:
        return False, "❌ 이 스레드 포럼 게시판 정보를 찾을 수 없습니다."
    if _is_board_mod(user, board, bot):
        return True, ""
    post_rid = board.get("post_role_id")
    if post_rid:
        has_role = any(getattr(r, "id", None) == int(post_rid) for r in (getattr(user, "roles", None) or []))
        if not has_role:
            return False, f"🔒 이 포럼은 <@&{int(post_rid)}> 역할 보유자만 게시글을 작성할 수 있습니다."
    return True, ""


def _check_channel_forum_permissions(channel: Any, guild: Any) -> Tuple[bool, str]:
    if channel is None or guild is None:
        return False, "❌ 대상 텍스트 채널을 찾을 수 없습니다."
    if not isinstance(channel, discord.TextChannel):
        return False, "❌ 스레드 포럼은 일반 **텍스트 채널**에서만 사용할 수 있습니다."
    me = getattr(guild, "me", None)
    if me is None or not hasattr(channel, "permissions_for"):
        return True, ""
    perms = channel.permissions_for(me)
    missing: List[str] = []
    if not getattr(perms, "view_channel", True):
        missing.append("채널 보기")
    if not getattr(perms, "send_messages", True):
        missing.append("메시지 보내기")
    if not getattr(perms, "embed_links", True):
        missing.append("링크 첨부")
    if not getattr(perms, "create_public_threads", True):
        missing.append("공개 스레드 만들기")
    if not getattr(perms, "send_messages_in_threads", True):
        missing.append("스레드에서 메시지 보내기")
    if missing:
        return (
            False,
            f"🚨 봇에게 <#{channel.id}> 채널 권한이 부족합니다: **`{', '.join(missing)}`**\n"
            "-# 채널 권한 설정에서 위 권한을 허용한 뒤 다시 시도해 주세요.",
        )
    return True, ""


# ==============================================================================
# 1. 영구 Custom ID 빌더 & 컴포넌트 렌더러
# ==============================================================================

def make_board_custom_id(action: str, board_id: str) -> str:
    return f"norosi:ForumBoardPanelV2View:{action}:{forum_core.normalize_board_id(board_id)}"[:100]


def make_post_custom_id(action: str, thread_id: int | str) -> str:
    return f"norosi:ForumPostControlV2View:{action}:{int(thread_id or 0)}"[:100]


def _format_post_summary_line(post: dict, board: dict) -> str:
    st_icon = "✅" if post.get("status") == "solved" else ("🔒" if post.get("locked") else "💬")
    pin_icon = "📌 " if post.get("pinned") else ""
    tags = forum_core.resolve_post_tags(board, post.get("tag_ids") or [])
    tag_badge = f"[{tags[0]['emoji']} {tags[0]['name']}] " if tags else ""
    title = str(post.get("title") or f"게시글 #{post.get('post_no', 1)}")
    if len(title) > 42:
        title = title[:41] + "…"
    up_cnt = len(post.get("upvoters") or [])
    rep_cnt = int(post.get("reply_count", 0) or 0)
    tid = int(post.get("thread_id", 0) or 0)
    return f"{pin_icon}{st_icon} {tag_badge}**{title}** — <#{tid}> (`👍 {up_cnt}` · `💬 {rep_cnt}`)"


def _build_starter_card_embed(post: dict, board: dict, guild: Optional[discord.Guild] = None) -> discord.Embed:
    """부모 채널에 남는 스레드 시작 카드(Embed)를 생성합니다."""
    is_solved = post.get("status") == "solved"
    is_locked = bool(post.get("locked"))
    color = discord.Color.green() if is_solved else (discord.Color.dark_grey() if is_locked else discord.Color.blurple())
    status_txt = "✅ 해결됨" if is_solved else ("🔒 잠김" if is_locked else "🟢 진행 중")
    pin_prefix = "📌 " if post.get("pinned") else ""
    post_no = int(post.get("post_no", 1) or 1)
    title = f"{pin_prefix}#{post_no} {post.get('title', '')}"[:256]

    body = str(post.get("body") or "").strip()
    preview = body if len(body) <= 220 else (body[:217].rstrip() + "…")
    tag_str = forum_core.format_tag_badges(board, post.get("tag_ids") or [])

    embed = discord.Embed(
        title=title,
        description=f"{tag_str} · **{status_txt}**\n\n{preview}" if preview else f"{tag_str} · **{status_txt}**",
        color=color,
    )
    author_id = int(post.get("author_id", 0) or 0)
    author_name = str(post.get("author_name") or "알 수 없음")
    up_cnt = len(post.get("upvoters") or [])
    rep_cnt = int(post.get("reply_count", 0) or 0)
    embed.set_footer(text=f"작성자: {author_name} · 👍 {up_cnt} · 💬 {rep_cnt} · 아래 스레드에서 대화를 이어가세요")
    if guild is not None and author_id:
        mem = guild.get_member(author_id) if hasattr(guild, "get_member") else None
        if mem is not None and getattr(mem, "display_avatar", None):
            try:
                embed.set_author(name=mem.display_name, icon_url=mem.display_avatar.url)
            except Exception:
                pass
    return embed


class ForumBoardPanelV2View(core.SafeLayoutView):
    """일반 텍스트 채널에 게시되는 영구 스레드 포럼 보드 패널 (Discord Components V2)"""

    def __init__(
        self,
        board: Optional[dict] = None,
        *,
        guild_name: Optional[str] = None,
        stats: Optional[dict] = None,
        pinned_posts: Optional[Sequence[dict]] = None,
        recent_posts: Optional[Sequence[dict]] = None,
        thumbnail_url: Optional[str] = None,
    ):
        b = board if isinstance(board, dict) else {}
        self.board_id = forum_core.normalize_board_id(b.get("id"))
        eff_title = forum_core.sanitize_board_title(b.get("title"), fallback="💬 스레드 포럼 게시판")
        eff_desc = forum_core.sanitize_board_desc(b.get("description"))
        guidelines = forum_core.sanitize_board_guidelines(b.get("guidelines"))
        btn_label = forum_core.sanitize_button_label(b.get("button_label"))
        tags = list(b.get("tags") or [])
        st = stats or {"total": 0, "open": 0, "solved": 0, "pinned": 0}

        header_lines = [f"## {eff_title}", eff_desc]
        board_coll_rules: List[dict] = []
        fold_guidelines = bool(guidelines) and (len(guidelines) >= 100 or guidelines.count("\n") >= 3)
        if guidelines and not fold_guidelines:
            header_lines.append(f"\n> 📋 **작성 가이드라인**\n> {guidelines.replace(chr(10), chr(10) + '> ')}")
        if tags:
            tag_preview = " ".join(f"`{t.get('emoji', '🏷️')} {t.get('name', '')}`" for t in tags[:10])
            if len(tags) > 10:
                tag_preview += f" 외 {len(tags) - 10}개"
            req_note = " (필수 선택)" if b.get("require_tag") else ""
            header_lines.append(f"\n🏷️ **태그{req_note}:** {tag_preview}")

        container_items: List[discord.ui.Item] = []
        header_md = "\n".join(header_lines)[:3800]
        if thumbnail_url:
            container_items.append(discord.ui.Section(
                discord.ui.TextDisplay(header_md),
                accessory=discord.ui.Thumbnail(thumbnail_url),
            ))
        else:
            container_items.append(discord.ui.TextDisplay(header_md))

        if fold_guidelines:
            guide_md = f"> 📋 **작성 가이드라인**\n> {guidelines.replace(chr(10), chr(10) + '> ')}"[:1800]
            container_items.append(discord.ui.TextDisplay(guide_md))
            board_coll_rules.append({
                "match_content": guide_md,
                "items": [{
                    "label": "📋 게시판 작성 가이드라인",
                    "description": core.summarize_v2_collapsible_description(guidelines, max_len=80),
                    "expanded": False,
                    "components": [{"type": 10, "content": guide_md}],
                }],
            })

        container_items.append(discord.ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small))

        # 고정글 및 최근 게시글 요약 인덱스
        index_lines: List[str] = []
        pins = list(pinned_posts or [])[:5]
        recents = [p for p in (recent_posts or []) if not p.get("pinned")][:5]
        pin_lines = [_format_post_summary_line(p, b) for p in pins]
        recent_lines = [_format_post_summary_line(p, b) for p in recents]
        if pin_lines:
            index_lines.append("### 📌 상단 고정 게시글")
            index_lines.extend(pin_lines)
        if recent_lines:
            index_lines.append("### 🆕 최근 게시글")
            index_lines.extend(recent_lines)
        if not index_lines:
            index_lines.append("-# 아직 등록된 게시글이 없습니다. 아래 **새 게시글 작성** 버튼으로 첫 글을 올려 보세요!")

        index_md = "\n".join(index_lines)[:3500]
        container_items.append(discord.ui.TextDisplay(index_md))
        if (pin_lines and recent_lines) or len(recent_lines) >= 5:
            idx_items: List[dict] = []
            if pin_lines:
                p_body = "\n".join(pin_lines)[:1600]
                idx_items.append({
                    "label": f"📌 상단 고정 게시글 ({len(pin_lines)}건)",
                    "description": core.summarize_v2_collapsible_description(p_body, max_len=80),
                    "expanded": True,
                    "components": [{"type": 10, "content": p_body}],
                })
            if recent_lines:
                r_body = "\n".join(recent_lines)[:1600]
                idx_items.append({
                    "label": f"🆕 최근 게시글 ({len(recent_lines)}건)",
                    "description": core.summarize_v2_collapsible_description(r_body, max_len=80),
                    "expanded": False,
                    "components": [{"type": 10, "content": r_body}],
                })
            if idx_items:
                board_coll_rules.append({"match_content": index_md, "items": idx_items})
        container_items.append(discord.ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small))

        meta_parts = [
            f"📊 전체 {st.get('total', 0)}건",
            f"진행 중 {st.get('open', 0)}건",
            f"해결됨 {st.get('solved', 0)}건",
        ]
        if b.get("forum_only_mode"):
            meta_parts.append("포럼 전용 모드")
        container_items.append(discord.ui.TextDisplay(
            f"-# 💬 {guild_name or '서버'} · {' · '.join(meta_parts)}"
        ))

        self.btn_create = discord.ui.Button(
            label=btn_label,
            style=discord.ButtonStyle.primary,
            custom_id=make_board_custom_id("create", self.board_id),
        )
        self.btn_browse = discord.ui.Button(
            label="📋 글 목록 · 검색",
            style=discord.ButtonStyle.secondary,
            custom_id=make_board_custom_id("browse", self.board_id),
        )
        self.btn_refresh = discord.ui.Button(
            label="🔄 새로고침",
            style=discord.ButtonStyle.secondary,
            custom_id=make_board_custom_id("refresh", self.board_id),
        )
        self.btn_manage = discord.ui.Button(
            label="⚙️ 관리",
            style=discord.ButtonStyle.secondary,
            custom_id=make_board_custom_id("manage", self.board_id),
        )

        async def _cb_create(inter: discord.Interaction):
            await _handle_board_create_click(inter, self.board_id)

        async def _cb_browse(inter: discord.Interaction):
            await _handle_board_browse_click(inter, self.board_id)

        async def _cb_refresh(inter: discord.Interaction):
            await _handle_board_refresh_click(inter, self.board_id)

        async def _cb_manage(inter: discord.Interaction):
            await _handle_board_manage_click(inter, self.board_id)

        self.btn_create.callback = _cb_create
        self.btn_browse.callback = _cb_browse
        self.btn_refresh.callback = _cb_refresh
        self.btn_manage.callback = _cb_manage

        container_items.append(discord.ui.ActionRow(self.btn_create, self.btn_browse))
        container_items.append(discord.ui.ActionRow(self.btn_refresh, self.btn_manage))

        super().__init__(timeout=None)
        if board_coll_rules:
            self._v2_layout_collapsibles = board_coll_rules
        self.add_item(discord.ui.Container(*container_items, accent_color=0x5865F2))


class ForumPostControlV2View(core.SafeLayoutView):
    """스레드 내부 상단에 고정되는 게시글 본문 + 영구 제어 패널 (Discord Components V2)"""

    def __init__(
        self,
        post: Optional[dict] = None,
        board: Optional[dict] = None,
        *,
        author_avatar_url: Optional[str] = None,
    ):
        p = post if isinstance(post, dict) else {}
        b = board if isinstance(board, dict) else {}
        self.thread_id = int(p.get("thread_id", 0) or 0)
        self.board_id = forum_core.normalize_board_id(p.get("board_id") or b.get("id"))
        post_no = int(p.get("post_no", 1) or 1)
        is_solved = p.get("status") == "solved"
        is_pinned = bool(p.get("pinned"))
        is_locked = bool(p.get("locked"))
        up_cnt = len(p.get("upvoters") or [])

        badges: List[str] = []
        if is_pinned:
            badges.append("📌 고정")
        badges.append("✅ 해결됨" if is_solved else "🟢 진행 중")
        if is_locked:
            badges.append("🔒 잠김")
        tag_line = forum_core.format_tag_badges(b, p.get("tag_ids") or [])

        title_txt = str(p.get("title") or f"게시글 #{post_no}")
        body_txt = str(p.get("body") or "(내용 없음)").strip()
        if len(body_txt) > 3200:
            body_txt = body_txt[:3197] + "…"

        author_id = int(p.get("author_id", 0) or 0)
        author_disp = f"<@{author_id}>" if author_id else str(p.get("author_name") or "알 수 없음")
        created_at = str(p.get("created_at") or "")
        updated_at = str(p.get("updated_at") or "")
        time_note = f"작성: {created_at}" if created_at else ""
        if updated_at and created_at and updated_at != created_at:
            time_note += f" · 수정: {updated_at}"

        header_md = f"## #{post_no} {title_txt}\n{' · '.join(badges)} | {tag_line}\n-# 작성자: {author_disp}" + (
            f" · {time_note}" if time_note else ""
        )

        container_items: List[discord.ui.Item] = []
        if author_avatar_url:
            container_items.append(discord.ui.Section(
                discord.ui.TextDisplay(header_md[:3800]),
                accessory=discord.ui.Thumbnail(author_avatar_url),
            ))
        else:
            container_items.append(discord.ui.TextDisplay(header_md[:3800]))

        container_items.append(discord.ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small))
        container_items.append(discord.ui.TextDisplay(body_txt))
        post_coll_rules: List[dict] = []
        if len(body_txt) >= 360:
            lead_intro, body_secs = core._split_v2_description_sections(body_txt)
            if len(body_secs) >= 2:
                sec_items = [
                    {
                        "label": core.strip_v2_collapsible_plain_text(sn, max_len=100, strip_trailing_colon=True) or f"섹션 {i + 1}",
                        "description": core.summarize_v2_collapsible_description(sv, max_len=80),
                        "expanded": (i == 0 and not lead_intro),
                        "components": [{"type": 10, "content": sv[:1600]}],
                    }
                    for i, (sn, sv) in enumerate(body_secs[:10])
                    if sv
                ]
                if sec_items:
                    post_coll_rules.append({
                        "match_content": body_txt,
                        "lead_content": lead_intro,
                        "items": sec_items,
                    })

        att_urls = list(p.get("attachment_urls") or [])
        if att_urls:
            att_lines = [f"📎 첨부 {idx + 1}: {u}" for idx, u in enumerate(att_urls[:4])]
            att_md = "\n".join(att_lines)[:1000]
            container_items.append(discord.ui.TextDisplay(att_md))
            if len(att_lines) >= 2:
                post_coll_rules.append({
                    "match_content": att_md,
                    "items": [{
                        "label": f"📎 첨부 링크 ({len(att_lines)}개)",
                        "description": core.summarize_v2_collapsible_description(att_md, max_len=80),
                        "expanded": False,
                        "components": [{"type": 10, "content": att_md}],
                    }],
                })

        container_items.append(discord.ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small))
        board_name = str(b.get("name") or "스레드 포럼")
        container_items.append(discord.ui.TextDisplay(
            f"-# 💬 {board_name} · 👍 추천 {up_cnt} · 작성자 및 관리자는 아래 버튼으로 수정·해결·태그·잠금을 관리할 수 있습니다."
        ))

        self.btn_upvote = discord.ui.Button(
            label=f"👍 추천 {up_cnt}",
            style=discord.ButtonStyle.primary if up_cnt > 0 else discord.ButtonStyle.secondary,
            custom_id=make_post_custom_id("upvote", self.thread_id),
        )
        self.btn_solve = discord.ui.Button(
            label="🔓 다시 열기" if is_solved else "✅ 해결됨",
            style=discord.ButtonStyle.secondary if is_solved else discord.ButtonStyle.success,
            custom_id=make_post_custom_id("solve", self.thread_id),
        )
        self.btn_edit = discord.ui.Button(
            label="✏️ 수정",
            style=discord.ButtonStyle.secondary,
            custom_id=make_post_custom_id("edit", self.thread_id),
        )
        self.btn_tags = discord.ui.Button(
            label="🏷️ 태그",
            style=discord.ButtonStyle.secondary,
            custom_id=make_post_custom_id("tags", self.thread_id),
        )
        self.btn_more = discord.ui.Button(
            label="⚙️ 관리",
            style=discord.ButtonStyle.secondary,
            custom_id=make_post_custom_id("more", self.thread_id),
        )

        async def _cb_up(inter: discord.Interaction):
            await _handle_post_upvote_click(inter, self.thread_id)

        async def _cb_solve(inter: discord.Interaction):
            await _handle_post_solve_click(inter, self.thread_id)

        async def _cb_edit(inter: discord.Interaction):
            await _handle_post_edit_click(inter, self.thread_id)

        async def _cb_tags(inter: discord.Interaction):
            await _handle_post_tags_click(inter, self.thread_id)

        async def _cb_more(inter: discord.Interaction):
            await _handle_post_more_click(inter, self.thread_id)

        self.btn_upvote.callback = _cb_up
        self.btn_solve.callback = _cb_solve
        self.btn_edit.callback = _cb_edit
        self.btn_tags.callback = _cb_tags
        self.btn_more.callback = _cb_more

        container_items.append(discord.ui.ActionRow(self.btn_upvote, self.btn_solve))
        container_items.append(discord.ui.ActionRow(self.btn_edit, self.btn_tags, self.btn_more))

        accent = 0x57F287 if is_solved else (0x607D8B if is_locked else 0x5865F2)
        super().__init__(timeout=None)
        if post_coll_rules:
            self._v2_layout_collapsibles = post_coll_rules
        self.add_item(discord.ui.Container(*container_items, accent_color=accent))


# ==============================================================================
# 2. 패널 & 게시글 카드 실시간 동기화 헬퍼
# ==============================================================================

async def publish_or_refresh_board_panel(
    guild: discord.Guild,
    board_id: str,
    *,
    reposition: bool = False,
) -> Tuple[bool, str]:
    """포럼 게시판의 영구 패널 메시지를 게시하거나 최신 게시글 현황으로 갱신합니다."""
    if guild is None:
        return False, "❌ 서버 정보를 찾을 수 없습니다."
    lock = _get_board_panel_lock(guild.id, board_id)
    async with lock:
        board = await asyncio.to_thread(forum_core.get_board, guild.id, board_id)
        if not board:
            return False, "❌ 게시판 설정을 찾을 수 없습니다."
        ch_id = board.get("channel_id")
        channel = guild.get_channel(int(ch_id)) if ch_id else None
        ok_perm, err_perm = _check_channel_forum_permissions(channel, guild)
        if not ok_perm:
            return False, err_perm

        all_posts = await asyncio.to_thread(forum_core.list_posts, guild.id, board_id=board["id"])
        stats = await asyncio.to_thread(forum_core.get_board_stats, guild.id, board["id"])
        pinned = forum_core.filter_and_sort_posts(all_posts, board_id=board["id"], status="pinned", sort_by="latest")[:5]
        recent = forum_core.filter_and_sort_posts(all_posts, board_id=board["id"], status="all", sort_by="latest")
        thumb_url = None
        try:
            if getattr(guild, "icon", None):
                thumb_url = guild.icon.url
        except Exception:
            pass

        panel_view = ForumBoardPanelV2View(
            board,
            guild_name=getattr(guild, "name", "서버"),
            stats=stats,
            pinned_posts=pinned,
            recent_posts=recent,
            thumbnail_url=thumb_url,
        )

        old_mid = board.get("panel_message_id")
        if old_mid and not reposition:
            try:
                old_msg = await channel.fetch_message(int(old_mid))
                await core.edit_v2(old_msg, view=panel_view, allowed_mentions=discord.AllowedMentions.none())
                return True, f"✅ <#{channel.id}> 포럼 패널을 최신 상태로 갱신했습니다."
            except discord.NotFound:
                old_mid = None
            except discord.Forbidden:
                return False, f"🚨 <#{channel.id}> 패널 메시지를 수정할 권한이 부족합니다."
            except Exception:
                old_mid = None

        try:
            new_msg = await core.send_v2(channel, view=panel_view, allowed_mentions=discord.AllowedMentions.none())
        except discord.Forbidden:
            return False, f"🚨 <#{channel.id}> 채널에 포럼 패널을 보낼 권한이 부족합니다."
        except Exception as e:
            return False, f"⚠️ 포럼 패널 게시 중 오류가 발생했습니다: `{e}`"

        await asyncio.to_thread(
            forum_core.update_board,
            guild.id,
            board["id"],
            panel_message_id=new_msg.id,
        )
        if old_mid and int(old_mid) != int(new_msg.id):
            try:
                prev_msg = await channel.fetch_message(int(old_mid))
                await prev_msg.delete()
            except Exception:
                pass
        return True, f"✅ <#{channel.id}> 채널에 스레드 포럼 패널을 게시했습니다."


async def sync_post_displays(
    guild: discord.Guild,
    post: dict,
    board: Optional[dict] = None,
    *,
    update_thread_name: bool = False,
    refresh_board_panel: bool = True,
) -> None:
    """스레드 내부 헤더 카드, 부모 채널 시작 카드, 스레드 제목, 게시판 패널을 일괄 동기화합니다."""
    if guild is None or not post:
        return
    if board is None:
        board = await asyncio.to_thread(forum_core.get_board, guild.id, post.get("board_id"))
    if board is None:
        return

    tid = int(post.get("thread_id", 0) or 0)
    thread = guild.get_thread(tid) if hasattr(guild, "get_thread") else None
    if thread is None and hasattr(guild, "fetch_channel"):
        try:
            fetched = await guild.fetch_channel(tid)
            if isinstance(fetched, discord.Thread):
                thread = fetched
        except Exception:
            thread = None

    # 1. 스레드 제목 동기화
    if update_thread_name and thread is not None:
        desired_name = forum_core.build_thread_name(post, board)
        if getattr(thread, "name", "") != desired_name:
            try:
                if getattr(thread, "archived", False):
                    await thread.edit(archived=False)
                await thread.edit(name=desired_name)
            except Exception:
                pass

    # 2. 스레드 내부 고정 헤더 카드 갱신
    header_mid = post.get("header_message_id")
    if thread is not None and header_mid:
        avatar_url = None
        try:
            mem = guild.get_member(int(post.get("author_id", 0) or 0))
            if mem is not None and getattr(mem, "display_avatar", None):
                avatar_url = mem.display_avatar.url
        except Exception:
            pass
        post_view = ForumPostControlV2View(post, board, author_avatar_url=avatar_url)
        try:
            h_msg = await thread.fetch_message(int(header_mid))
            await core.edit_v2(h_msg, view=post_view, allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            pass

    # 3. 부모 채널 시작 카드 갱신
    starter_mid = post.get("starter_message_id")
    parent_cid = post.get("channel_id") or board.get("channel_id")
    if starter_mid and parent_cid:
        parent_ch = guild.get_channel(int(parent_cid))
        if parent_ch is not None and hasattr(parent_ch, "fetch_message"):
            try:
                s_msg = await parent_ch.fetch_message(int(starter_mid))
                await core.edit_v2(
                    s_msg,
                    embed=_build_starter_card_embed(post, board, guild),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except Exception:
                pass

    # 4. 게시판 패널 최신화 (in-place)
    if refresh_board_panel:
        try:
            await publish_or_refresh_board_panel(guild, board["id"], reposition=False)
        except Exception:
            pass


# ==============================================================================
# 3. 게시글 작성·수정 모달 & 태그 선택 뷰
# ==============================================================================

class ForumCreatePostModal(core.SafeModal, title="📝 새 포럼 게시글 작성"):
    _modal_intro = "제목과 본문을 입력하면 전용 스레드 게시글이 즉시 생성됩니다."
    _modal_field_descriptions = {
        "tag_select": "게시글 성격에 맞는 분류 태그를 최대 3개까지 선택하세요.",
        "post_title": "핵심 내용이 한눈에 드러나는 게시글 제목을 입력하세요.",
        "post_body": "질문·정보·건의 내용을 자세히 작성해 주세요.",
        "attachments_upload": "스크린샷·이미지·자료를 최대 4개까지 첨부할 수 있습니다. (선택)",
    }

    def __init__(self, board: dict, *, is_mod: bool = False):
        super().__init__()
        self.board_id = forum_core.normalize_board_id(board.get("id"))
        self.board_snapshot = dict(board)
        self.is_mod = bool(is_mod)

        avail_tags = [
            t for t in (board.get("tags") or [])
            if isinstance(t, dict) and (self.is_mod or not t.get("mod_only"))
        ][:25]
        self.tag_select: Optional[discord.ui.Select] = None
        if avail_tags:
            opts = [
                discord.SelectOption(
                    label=str(t.get("name") or "태그")[:100],
                    value=str(t.get("id") or "")[:100],
                    emoji=str(t.get("emoji") or "🏷️") if len(str(t.get("emoji") or "")) <= 8 else None,
                    description=("관리자 전용 태그" if t.get("mod_only") else "게시글 분류 태그")[:100],
                )
                for t in avail_tags
            ]
            max_v = min(forum_core.MAX_TAGS_PER_POST, len(opts))
            self.tag_select = discord.ui.Select(
                placeholder="태그 선택 (최대 3개)" if not board.get("require_tag") else "태그를 1개 이상 선택해 주세요",
                min_values=1 if board.get("require_tag") else 0,
                max_values=max_v,
                required=bool(board.get("require_tag")),
                options=opts,
            )
            self.add_item(discord.ui.Label(
                text="게시글 태그" + (" (필수)" if board.get("require_tag") else " (선택)"),
                description="최대 3개까지 태그를 선택할 수 있습니다.",
                component=self.tag_select,
            ))

        self.post_title = discord.ui.TextInput(
            placeholder="핵심 내용을 한눈에 알 수 있는 제목 (최대 80자)",
            required=True,
            max_length=80,
        )
        self.post_body = discord.ui.TextInput(
            style=discord.TextStyle.paragraph,
            placeholder="질문·공유·건의 내용을 자세히 적어 주세요. (최대 3500자)",
            required=True,
            max_length=3500,
        )
        self.attachments_upload = discord.ui.FileUpload(
            required=False,
            max_values=4,
        )
        self.add_item(discord.ui.Label(text="게시글 제목", component=self.post_title))
        self.add_item(discord.ui.Label(text="본문 내용", component=self.post_body))
        self.add_item(discord.ui.Label(
            text="이미지 / 파일 첨부 (선택)",
            description="스크린샷·이미지·자료를 최대 4개까지 바로 첨부할 수 있어요",
            component=self.attachments_upload,
        ))

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 게시글을 작성할 수 있습니다.", ephemeral=True)
            return

        inflight_key = (int(guild.id), self.board_id, int(interaction.user.id))
        if inflight_key in _FORUM_POST_INFLIGHT:
            await core.safe_send_response(interaction, "⏳ 이전 게시글을 생성하고 있습니다. 잠시만 기다려 주세요!", ephemeral=True)
            return
        _FORUM_POST_INFLIGHT.add(inflight_key)
        try:
            await core.safe_defer(interaction, ephemeral=True, thinking=True)
            board = await asyncio.to_thread(forum_core.get_board, guild.id, self.board_id)
            if not board:
                await interaction.followup.send("❌ 이 스레드 포럼 게시판은 삭제되었거나 존재하지 않습니다.", ephemeral=True)
                return

            is_mod = _is_board_mod(interaction.user, board, interaction.client)
            can_post, deny_msg = _can_user_create_post(interaction.user, board, interaction.client)
            if not can_post:
                await interaction.followup.send(deny_msg, ephemeral=True)
                return

            if not is_mod:
                cd_ok, remain = forum_core.check_post_cooldown(
                    guild.id, board["id"], interaction.user.id, int(board.get("cooldown_seconds", 30) or 0)
                )
                if not cd_ok:
                    await interaction.followup.send(
                        f"⏳ 도배 방지를 위해 **`{remain}초`** 후에 다시 게시글을 작성할 수 있습니다.",
                        ephemeral=True,
                    )
                    return

            title = forum_core.sanitize_post_title(self.post_title.value)
            body = forum_core.sanitize_post_body(self.post_body.value)
            if not title:
                await interaction.followup.send("❌ 게시글 제목을 입력해 주세요.", ephemeral=True)
                return
            if not body:
                await interaction.followup.send("❌ 게시글 본문을 입력해 주세요.", ephemeral=True)
                return

            # 태그 검증 (관리자 전용 태그 무단 사용 차단)
            allowed_tag_ids = {
                str(t.get("id"))
                for t in (board.get("tags") or [])
                if isinstance(t, dict) and (is_mod or not t.get("mod_only"))
            }
            selected_tags: List[str] = []
            if self.tag_select is not None:
                for tv in (self.tag_select.values or []):
                    ts = str(tv or "").strip()
                    if ts in allowed_tag_ids and ts not in selected_tags:
                        selected_tags.append(ts)
            selected_tags = selected_tags[: forum_core.MAX_TAGS_PER_POST]
            if board.get("require_tag") and allowed_tag_ids and not selected_tags:
                await interaction.followup.send("❌ 이 게시판은 태그를 1개 이상 필수로 선택해야 합니다.", ephemeral=True)
                return

            parent_ch = guild.get_channel(int(board["channel_id"])) if board.get("channel_id") else None
            ok_perm, err_perm = _check_channel_forum_permissions(parent_ch, guild)
            if not ok_perm:
                await interaction.followup.send(err_perm, ephemeral=True)
                return

            post_no = await asyncio.to_thread(forum_core.reserve_next_post_number, guild.id, board["id"])
            draft_post = {
                "thread_id": 0,
                "board_id": board["id"],
                "channel_id": parent_ch.id,
                "post_no": post_no,
                "author_id": interaction.user.id,
                "author_name": getattr(interaction.user, "display_name", str(interaction.user)),
                "title": title,
                "body": body,
                "tag_ids": selected_tags,
                "status": "open",
                "pinned": False,
                "locked": False,
                "archived": False,
                "upvoters": [],
                "reply_count": 0,
            }
            thread_name = forum_core.build_thread_name(draft_post, board)

            starter_msg = None
            thread = None
            try:
                starter_msg = await core.send_v2(
                    parent_ch,
                    embed=_build_starter_card_embed(draft_post, board, guild),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                last_err: Optional[Exception] = None
                for dur in forum_core.archive_duration_fallback_chain(int(board.get("auto_archive_minutes", 1440) or 1440)):
                    try:
                        thread = await starter_msg.create_thread(
                            name=thread_name,
                            auto_archive_duration=dur,
                            reason=f"스레드 포럼 #{post_no} 작성 ({interaction.user})",
                        )
                        last_err = None
                        break
                    except discord.HTTPException as http_err:
                        last_err = http_err
                        if getattr(http_err, "status", 0) == 400:
                            continue
                        raise
                if thread is None and last_err is not None:
                    raise last_err
            except discord.Forbidden:
                if starter_msg is not None:
                    try:
                        await starter_msg.delete()
                    except Exception:
                        pass
                await asyncio.to_thread(forum_core.rollback_post_number, guild.id, board["id"], post_no)
                await interaction.followup.send(
                    "🚨 봇에게 공개 스레드 생성 권한(`공개 스레드 만들기`)이 부족합니다. 관리자에게 문의해 주세요.",
                    ephemeral=True,
                )
                return
            except Exception as e:
                if starter_msg is not None:
                    try:
                        await starter_msg.delete()
                    except Exception:
                        pass
                await asyncio.to_thread(forum_core.rollback_post_number, guild.id, board["id"], post_no)
                await interaction.followup.send(f"⚠️ 게시글 스레드 생성 중 오류가 발생했습니다: `{e}`", ephemeral=True)
                return

            # 슬로우모드 적용 (실패해도 게시글 생성은 계속 진행)
            slowmode = int(board.get("slowmode_seconds", 0) or 0)
            if slowmode > 0:
                try:
                    await thread.edit(slowmode_delay=slowmode)
                except Exception:
                    pass

            # 작성자 스레드 합류
            try:
                if hasattr(thread, "add_user"):
                    await thread.add_user(interaction.user)
            except Exception:
                pass

            # 첨부파일 안전 변환
            uploaded_files: List[discord.File] = []
            att_urls: List[str] = []
            max_bytes = int(getattr(guild, "filesize_limit", 8 * 1024 * 1024) or (8 * 1024 * 1024))
            for att in list(getattr(self.attachments_upload, "values", None) or [])[:4]:
                try:
                    if int(getattr(att, "size", 0) or 0) <= max_bytes and hasattr(att, "to_file"):
                        uploaded_files.append(await att.to_file(spoiler=bool(getattr(att, "is_spoiler", lambda: False)())))
                    elif getattr(att, "url", None):
                        att_urls.append(str(att.url))
                except Exception:
                    if getattr(att, "url", None):
                        att_urls.append(str(att.url))

            now_s = datetime.datetime.now(core.KST).strftime("%Y-%m-%d %H:%M:%S")
            draft_post["thread_id"] = thread.id
            draft_post["starter_message_id"] = starter_msg.id
            draft_post["attachment_urls"] = att_urls
            draft_post["created_at"] = now_s
            draft_post["updated_at"] = now_s

            avatar_url = None
            try:
                if getattr(interaction.user, "display_avatar", None):
                    avatar_url = interaction.user.display_avatar.url
            except Exception:
                pass

            post_view = ForumPostControlV2View(draft_post, board, author_avatar_url=avatar_url)
            header_msg = await core.send_v2(thread, view=post_view, allowed_mentions=discord.AllowedMentions.none())
            if uploaded_files:
                try:
                    await thread.send(
                        content=f"📎 **첨부 파일 ({len(uploaded_files)}개)**",
                        files=uploaded_files,
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                except Exception:
                    pass
            try:
                await header_msg.pin(reason="스레드 포럼 본문 상단 고정")
            except Exception:
                pass

            await asyncio.to_thread(
                forum_core.create_post_record,
                guild.id,
                thread_id=thread.id,
                board_id=board["id"],
                channel_id=parent_ch.id,
                post_no=post_no,
                author_id=interaction.user.id,
                author_name=getattr(interaction.user, "display_name", str(interaction.user)),
                title=title,
                body=body,
                tag_ids=selected_tags,
                starter_message_id=starter_msg.id,
                header_message_id=header_msg.id,
                attachment_urls=att_urls,
            )
            forum_core.mark_post_cooldown(guild.id, board["id"], interaction.user.id)

            # 포럼 패널 하단 자동 유지 또는 제자리 갱신
            try:
                await publish_or_refresh_board_panel(
                    guild,
                    board["id"],
                    reposition=bool(board.get("keep_panel_at_bottom", True)),
                )
            except Exception:
                pass

            await interaction.followup.send(
                f"✅ **#{post_no} {title}** 게시글이 생성되었습니다!\n👉 바로가기: <#{thread.id}>",
                ephemeral=True,
            )
        finally:
            _FORUM_POST_INFLIGHT.discard(inflight_key)


class ForumEditPostModal(core.SafeModal, title="✏️ 포럼 게시글 수정"):
    _modal_intro = "게시글 제목과 본문을 수정하면 스레드 제목·카드·게시판 목록이 함께 갱신됩니다."
    _modal_field_descriptions = {
        "post_title": "수정할 게시글 제목을 입력하세요. (최대 80자)",
        "post_body": "수정할 게시글 본문 내용을 입력하세요. (최대 3500자)",
    }

    def __init__(self, post: dict):
        super().__init__()
        self.thread_id = int(post.get("thread_id", 0) or 0)
        self.post_title = discord.ui.TextInput(
            placeholder="수정할 제목 (최대 80자)",
            default=str(post.get("title") or "")[:80],
            required=True,
            max_length=80,
        )
        self.post_body = discord.ui.TextInput(
            style=discord.TextStyle.paragraph,
            placeholder="수정할 본문 내용 (최대 3500자)",
            default=str(post.get("body") or "")[:3500],
            required=True,
            max_length=3500,
        )
        self.add_item(discord.ui.Label(text="게시글 제목", component=self.post_title))
        self.add_item(discord.ui.Label(text="본문 내용", component=self.post_body))

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild:
            await core.safe_send_response(interaction, "❌ 서버 정보를 확인할 수 없습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        post = await asyncio.to_thread(forum_core.get_post, guild.id, self.thread_id)
        if not post or post.get("status") == "deleted":
            await interaction.followup.send("❌ 수정할 게시글을 찾을 수 없습니다.", ephemeral=True)
            return
        board = await asyncio.to_thread(forum_core.get_board, guild.id, post["board_id"])
        is_mod = _is_board_mod(interaction.user, board, interaction.client)
        if not forum_core.can_manage_post(interaction.user.id, post, is_mod=is_mod):
            await interaction.followup.send("❌ 게시글 작성자 또는 포럼 관리자만 수정할 수 있습니다.", ephemeral=True)
            return

        new_title = forum_core.sanitize_post_title(self.post_title.value)
        new_body = forum_core.sanitize_post_body(self.post_body.value)
        if not new_title or not new_body:
            await interaction.followup.send("❌ 제목과 본문은 비워둘 수 없습니다.", ephemeral=True)
            return

        updated = await asyncio.to_thread(
            forum_core.update_post,
            guild.id,
            self.thread_id,
            title=new_title,
            body=new_body,
        )
        if not updated:
            await interaction.followup.send("⚠️ 게시글 저장에 실패했습니다.", ephemeral=True)
            return
        await sync_post_displays(guild, updated, board, update_thread_name=True, refresh_board_panel=True)
        await interaction.followup.send("✅ 게시글 제목과 본문을 수정했습니다.", ephemeral=True)


class ForumEditTagsView(core.SafeView):
    _v2_hero_cta = ("btn_clear_tags",)
    _v2_overflow_mode = "none"

    def __init__(self, post: Optional[dict] = None, board: Optional[dict] = None, *, is_mod: bool = False):
        super().__init__(timeout=180)
        p_d = post if isinstance(post, dict) else {}
        b_d = board if isinstance(board, dict) else {}
        self.thread_id = int(p_d.get("thread_id", 0) or 0)
        self.board_id = str(b_d.get("id") or "")
        self.is_mod = bool(is_mod)
        cur_tags = set(p_d.get("tag_ids") or [])
        avail_tags = [
            t for t in (b_d.get("tags") or [])
            if isinstance(t, dict) and (self.is_mod or not t.get("mod_only"))
        ][:25]
        opts = [
            discord.SelectOption(
                label=str(t.get("name") or "태그")[:100],
                value=str(t.get("id") or "")[:100],
                emoji=str(t.get("emoji") or "🏷️") if len(str(t.get("emoji") or "")) <= 8 else None,
                default=str(t.get("id")) in cur_tags,
            )
            for t in avail_tags
        ]
        if opts:
            sel = discord.ui.Select(
                placeholder="적용할 태그를 선택하세요 (최대 3개)",
                min_values=1 if b_d.get("require_tag") else 0,
                max_values=min(forum_core.MAX_TAGS_PER_POST, len(opts)),
                options=opts,
                row=0,
            )

            async def _on_select(inter: discord.Interaction):
                await core.safe_defer(inter, ephemeral=True)
                p = await asyncio.to_thread(forum_core.get_post, inter.guild.id, self.thread_id)
                b = await asyncio.to_thread(forum_core.get_board, inter.guild.id, self.board_id)
                if not p or not b:
                    await inter.followup.send("❌ 게시글 또는 게시판 정보를 찾을 수 없습니다.", ephemeral=True)
                    return
                mod_now = _is_board_mod(inter.user, b, inter.client)
                if not forum_core.can_manage_post(inter.user.id, p, is_mod=mod_now):
                    await inter.followup.send("❌ 작성자 또는 포럼 관리자만 태그를 변경할 수 있습니다.", ephemeral=True)
                    return
                # 관리자가 아닌 경우 기존 mod_only 태그는 유지하고 일반 태그만 교체
                keep_mod_tags = []
                if not mod_now:
                    mod_ids = {str(t["id"]) for t in (b.get("tags") or []) if t.get("mod_only")}
                    keep_mod_tags = [tid for tid in (p.get("tag_ids") or []) if tid in mod_ids]
                new_tags = list(dict.fromkeys(keep_mod_tags + list(sel.values or [])))[: forum_core.MAX_TAGS_PER_POST]
                updated = await asyncio.to_thread(forum_core.update_post, inter.guild.id, self.thread_id, tag_ids=new_tags)
                if updated:
                    await sync_post_displays(inter.guild, updated, b, update_thread_name=True, refresh_board_panel=True)
                await inter.followup.send(
                    f"✅ 태그를 {forum_core.format_tag_badges(b, new_tags)}(으)로 변경했습니다.",
                    ephemeral=True,
                )

            sel.callback = _on_select
            self.add_item(sel)

        if not b_d.get("require_tag"):
            btn = discord.ui.Button(
                label="🧹 태그 모두 해제",
                style=discord.ButtonStyle.secondary,
                custom_id="btn_clear_tags",
                row=1,
            )

            async def _on_clear(inter: discord.Interaction):
                await core.safe_defer(inter, ephemeral=True)
                p = await asyncio.to_thread(forum_core.get_post, inter.guild.id, self.thread_id)
                b = await asyncio.to_thread(forum_core.get_board, inter.guild.id, self.board_id)
                if not p or not b:
                    await inter.followup.send("❌ 게시글 정보를 찾을 수 없습니다.", ephemeral=True)
                    return
                mod_now = _is_board_mod(inter.user, b, inter.client)
                if not forum_core.can_manage_post(inter.user.id, p, is_mod=mod_now):
                    await inter.followup.send("❌ 작성자 또는 포럼 관리자만 태그를 해제할 수 있습니다.", ephemeral=True)
                    return
                updated = await asyncio.to_thread(forum_core.update_post, inter.guild.id, self.thread_id, tag_ids=[])
                if updated:
                    await sync_post_displays(inter.guild, updated, b, update_thread_name=True, refresh_board_panel=True)
                await inter.followup.send("✅ 게시글 태그를 모두 해제했습니다.", ephemeral=True)

            btn.callback = _on_clear
            self.add_item(btn)


class ForumPostDeleteConfirmView(core.SafeView):
    _v2_hero_cta = ("btn_confirm_delete",)
    _v2_overflow_mode = "none"

    def __init__(self, thread_id: int = 0, board_id: str = ""):
        super().__init__(timeout=60)
        self.thread_id = int(thread_id or 0)
        self.board_id = str(board_id or "")

    @discord.ui.button(label="🗑️ 영구 삭제 확인", style=discord.ButtonStyle.danger, row=0)
    async def btn_confirm_delete(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if not guild:
            return
        await core.safe_defer(interaction, ephemeral=True)
        post = await asyncio.to_thread(forum_core.get_post, guild.id, self.thread_id)
        board = await asyncio.to_thread(forum_core.get_board, guild.id, self.board_id)
        if not post:
            await interaction.followup.send("ℹ️ 이미 삭제된 게시글입니다.", ephemeral=True)
            return
        is_mod = _is_board_mod(interaction.user, board, interaction.client)
        if not forum_core.can_manage_post(interaction.user.id, post, is_mod=is_mod):
            await interaction.followup.send("❌ 작성자 또는 포럼 관리자만 삭제할 수 있습니다.", ephemeral=True)
            return

        await asyncio.to_thread(forum_core.delete_post_record, guild.id, self.thread_id)
        # 부모 채널 시작 카드 삭제
        starter_mid = post.get("starter_message_id")
        parent_cid = post.get("channel_id") or (board.get("channel_id") if board else None)
        if starter_mid and parent_cid:
            pch = guild.get_channel(int(parent_cid))
            if pch is not None and hasattr(pch, "fetch_message"):
                try:
                    sm = await pch.fetch_message(int(starter_mid))
                    await sm.delete()
                except Exception:
                    pass
        # 게시판 패널 갱신
        if board:
            try:
                await publish_or_refresh_board_panel(guild, board["id"], reposition=False)
            except Exception:
                pass
        # 먼저 응답 후 스레드 삭제
        try:
            await interaction.followup.send("🗑️ 게시글과 스레드를 삭제했습니다.", ephemeral=True)
        except Exception:
            pass
        thread = guild.get_thread(self.thread_id) if hasattr(guild, "get_thread") else None
        if thread is not None:
            try:
                await thread.delete(reason=f"포럼 게시글 삭제 ({interaction.user})")
            except Exception:
                try:
                    await thread.edit(archived=True, locked=True)
                except Exception:
                    pass

    @discord.ui.button(label="✖️ 취소", style=discord.ButtonStyle.secondary, row=0)
    async def btn_cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_response(interaction, "ℹ️ 게시글 삭제를 취소했습니다.", ephemeral=True)


class ForumPostMoreView(core.SafeView):
    """스레드 게시글 추가 관리 메뉴 (상단 고정 · 스레드 잠금 · 보관 · 삭제)"""
    _v2_hero_cta = ("btn_toggle_pin",)
    _v2_overflow_mode = "none"

    def __init__(self, post: Optional[dict] = None, board: Optional[dict] = None, *, is_mod: bool = False):
        super().__init__(timeout=180)
        p_d = post if isinstance(post, dict) else {}
        b_d = board if isinstance(board, dict) else {}
        self.thread_id = int(p_d.get("thread_id", 0) or 0)
        self.board_id = str(b_d.get("id") or "")
        self.is_mod = bool(is_mod)
        if not self.is_mod:
            self.btn_toggle_pin.disabled = True
        self.btn_toggle_pin.label = "📌 고정 해제" if p_d.get("pinned") else "📌 상단 고정"
        self.btn_toggle_lock.label = "🔓 잠금 해제" if p_d.get("locked") else "🔒 스레드 잠금"
        self.btn_toggle_archive.label = "📂 보관 해제" if p_d.get("archived") else "📦 스레드 보관"

    @discord.ui.button(label="📌 상단 고정", style=discord.ButtonStyle.primary, row=0)
    async def btn_toggle_pin(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if not guild:
            return
        await core.safe_defer(interaction, ephemeral=True)
        board = await asyncio.to_thread(forum_core.get_board, guild.id, self.board_id)
        if not _is_board_mod(interaction.user, board, interaction.client):
            await interaction.followup.send("❌ 상단 고정은 포럼 관리자만 설정할 수 있습니다.", ephemeral=True)
            return
        ok, msg, _pinned, updated = await asyncio.to_thread(forum_core.toggle_post_pinned, guild.id, self.thread_id)
        if ok and updated:
            await sync_post_displays(guild, updated, board, update_thread_name=False, refresh_board_panel=True)
        await interaction.followup.send(msg, ephemeral=True)

    @discord.ui.button(label="🔒 스레드 잠금", style=discord.ButtonStyle.secondary, row=0)
    async def btn_toggle_lock(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if not guild:
            return
        await core.safe_defer(interaction, ephemeral=True)
        post = await asyncio.to_thread(forum_core.get_post, guild.id, self.thread_id)
        board = await asyncio.to_thread(forum_core.get_board, guild.id, self.board_id)
        if not post:
            await interaction.followup.send("❌ 게시글을 찾을 수 없습니다.", ephemeral=True)
            return
        is_mod = _is_board_mod(interaction.user, board, interaction.client)
        if not forum_core.can_manage_post(interaction.user.id, post, is_mod=is_mod):
            await interaction.followup.send("❌ 작성자 또는 포럼 관리자만 잠글 수 있습니다.", ephemeral=True)
            return
        want_lock = not bool(post.get("locked"))
        thread = guild.get_thread(self.thread_id) if hasattr(guild, "get_thread") else None
        if thread is not None:
            try:
                if getattr(thread, "archived", False):
                    await thread.edit(archived=False)
                await thread.edit(locked=want_lock)
            except discord.Forbidden:
                await interaction.followup.send("🚨 봇에게 `스레드 관리` 권한이 없어 잠금을 변경할 수 없습니다.", ephemeral=True)
                return
            except Exception as e:
                await interaction.followup.send(f"⚠️ 스레드 잠금 변경 중 오류: `{e}`", ephemeral=True)
                return
        updated = await asyncio.to_thread(forum_core.update_post, guild.id, self.thread_id, locked=want_lock)
        if updated:
            await sync_post_displays(guild, updated, board, update_thread_name=False, refresh_board_panel=True)
        await interaction.followup.send(
            "🔒 스레드를 잠갔습니다. (관리자 외 새 댓글 작성 불가)" if want_lock else "🔓 스레드 잠금을 해제했습니다.",
            ephemeral=True,
        )

    @discord.ui.button(label="📦 스레드 보관", style=discord.ButtonStyle.secondary, row=1)
    async def btn_toggle_archive(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if not guild:
            return
        await core.safe_defer(interaction, ephemeral=True)
        post = await asyncio.to_thread(forum_core.get_post, guild.id, self.thread_id)
        board = await asyncio.to_thread(forum_core.get_board, guild.id, self.board_id)
        if not post:
            await interaction.followup.send("❌ 게시글을 찾을 수 없습니다.", ephemeral=True)
            return
        is_mod = _is_board_mod(interaction.user, board, interaction.client)
        if not forum_core.can_manage_post(interaction.user.id, post, is_mod=is_mod):
            await interaction.followup.send("❌ 작성자 또는 포럼 관리자만 보관할 수 있습니다.", ephemeral=True)
            return
        want_arch = not bool(post.get("archived"))
        updated = await asyncio.to_thread(forum_core.update_post, guild.id, self.thread_id, archived=want_arch)
        if updated:
            await sync_post_displays(guild, updated, board, update_thread_name=False, refresh_board_panel=True)
        await interaction.followup.send(
            "📦 스레드를 보관 처리했습니다." if want_arch else "📂 스레드 보관을 해제했습니다.",
            ephemeral=True,
        )
        thread = guild.get_thread(self.thread_id) if hasattr(guild, "get_thread") else None
        if thread is not None:
            try:
                await thread.edit(archived=want_arch)
            except Exception:
                pass

    @discord.ui.button(label="🗑️ 게시글 삭제", style=discord.ButtonStyle.danger, row=1)
    async def btn_delete_post(self, interaction: discord.Interaction, button: discord.ui.Button):
        confirm_view = ForumPostDeleteConfirmView(self.thread_id, self.board_id)
        await core.safe_send_response(
            interaction,
            "⚠️ **정말 이 게시글과 스레드를 영구 삭제할까요?**\n삭제 후에는 복구할 수 없습니다.",
            view=confirm_view,
            ephemeral=True,
        )


# ==============================================================================
# 4. 인터랙티브 게시글 브라우저 (태그 필터 · 상태 · 정렬 · 검색 · 페이지네이션)
# ==============================================================================

class ForumSearchModal(core.SafeModal, title="🔍 포럼 게시글 검색"):
    _modal_intro = "제목·본문·작성자 또는 글 번호(#12)로 게시글을 빠르게 찾을 수 있습니다."
    _modal_field_descriptions = {
        "keyword": "검색할 키워드 또는 글 번호를 입력하세요. 비우면 검색 필터가 해제됩니다.",
    }

    def __init__(self, browser_view: "ForumPostBrowserView"):
        super().__init__()
        self.browser_view = browser_view
        self.keyword = discord.ui.TextInput(
            placeholder="제목·본문·작성자 또는 글 번호(#12) 입력 (비우면 검색 해제)",
            default=(browser_view.query or "")[:60],
            required=False,
            max_length=60,
        )
        self.add_item(discord.ui.Label(text="검색 키워드", component=self.keyword))

    async def on_submit(self, interaction: discord.Interaction):
        await core.safe_defer(interaction, ephemeral=True)
        self.browser_view.query = (self.keyword.value or "").strip()
        self.browser_view.page = 0
        await self.browser_view.update_message(interaction)


class ForumPostBrowserView(core.SafeView):
    """태그/상태/정렬/키워드 검색을 지원하는 인터랙티브 포럼 게시글 탐색기"""
    _v2_hero_cta = ("btn_new_post",)
    _v2_overflow_mode = "none"
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1

    def __init__(self, guild: Optional[discord.Guild] = None, board: Optional[dict] = None, *, per_page: int = 8):
        super().__init__(timeout=300)
        self.guild = guild
        self.board = dict(board) if isinstance(board, dict) else {}
        self.board_id = str(self.board.get("id") or "")
        self.tag_filter: str = "__all__"
        self.status_filter: str = "all"
        self.sort_by: str = "latest"
        self.query: str = ""
        self.page: int = 0
        self.per_page = per_page
        self._rebuild_items()

    def _get_filtered_posts(self) -> List[Dict[str, Any]]:
        if not self.guild or not self.board_id:
            return []
        posts = forum_core.list_posts(self.guild.id, board_id=self.board_id)
        return forum_core.filter_and_sort_posts(
            posts,
            board_id=self.board_id,
            tag_id=self.tag_filter,
            status=self.status_filter,
            query=self.query,
            sort_by=self.sort_by,
        )

    def build_embed(self) -> discord.Embed:
        filtered = self._get_filtered_posts()
        total = len(filtered)
        max_page = max(0, (total - 1) // self.per_page)
        self.page = max(0, min(self.page, max_page))
        chunk = filtered[self.page * self.per_page : (self.page + 1) * self.per_page]

        st_label = {"all": "전체", "open": "진행 중", "solved": "해결됨", "pinned": "상단 고정"}.get(self.status_filter, "전체")
        sort_label = {"latest": "최신순", "active": "최근활동순", "upvotes": "추천순", "replies": "댓글순"}.get(self.sort_by, "최신순")
        tag_label = "전체 태그"
        if self.tag_filter != "__all__":
            for t in (self.board.get("tags") or []):
                if t.get("id") == self.tag_filter:
                    tag_label = f"{t.get('emoji', '🏷️')} {t.get('name', '')}"
                    break
        filter_bar = f"🏷️ `{tag_label}` · 📌 `{st_label}` · ↕️ `{sort_label}`"
        if self.query:
            filter_bar += f" · 🔍 `{self.query}`"

        lines = [filter_bar, ""]
        if chunk:
            for p in chunk:
                lines.append(_format_post_summary_line(p, self.board))
        else:
            lines.append("-# 조건에 맞는 게시글이 없습니다. 필터를 변경하거나 새 게시글을 작성해 보세요!")

        embed = discord.Embed(
            title=f"📋 {self.board.get('name', '포럼')} 게시글 목록 ({total}건)",
            description="\n".join(lines)[:4000],
            color=discord.Color.blurple(),
        )
        embed.set_footer(text=f"페이지 {self.page + 1} / {max_page + 1} · 링크(<#스레드>)를 누르면 해당 글로 바로 이동합니다")
        return embed

    def _rebuild_items(self) -> None:
        self.clear_items()
        # Row 0: 태그 필터 Select
        tag_opts = [discord.SelectOption(label="전체 태그 보기", value="__all__", emoji="🌐", default=self.tag_filter == "__all__")]
        for t in (self.board.get("tags") or [])[:24]:
            tag_opts.append(discord.SelectOption(
                label=str(t.get("name") or "태그")[:100],
                value=str(t.get("id") or "")[:100],
                emoji=str(t.get("emoji") or "🏷️") if len(str(t.get("emoji") or "")) <= 8 else None,
                default=self.tag_filter == str(t.get("id")),
            ))
        tag_sel = discord.ui.Select(placeholder="🏷️ 태그 필터 선택", options=tag_opts, row=0)

        async def _on_tag(inter: discord.Interaction):
            self.tag_filter = tag_sel.values[0]
            self.page = 0
            await self.update_message(inter)

        tag_sel.callback = _on_tag
        self.add_item(tag_sel)

        # Row 1: 상태 / 정렬 선택 Select
        mode_opts = [
            discord.SelectOption(label="전체 상태 · 최신순", value="all|latest", emoji="🕒", default=(self.status_filter, self.sort_by) == ("all", "latest")),
            discord.SelectOption(label="전체 상태 · 최근 활동순", value="all|active", emoji="🔥", default=(self.status_filter, self.sort_by) == ("all", "active")),
            discord.SelectOption(label="전체 상태 · 추천(👍) 많은순", value="all|upvotes", emoji="👍", default=(self.status_filter, self.sort_by) == ("all", "upvotes")),
            discord.SelectOption(label="전체 상태 · 댓글(💬) 많은순", value="all|replies", emoji="💬", default=(self.status_filter, self.sort_by) == ("all", "replies")),
            discord.SelectOption(label="진행 중(미해결) 글만 보기", value="open|latest", emoji="🟢", default=self.status_filter == "open"),
            discord.SelectOption(label="해결됨(완료) 글만 보기", value="solved|latest", emoji="✅", default=self.status_filter == "solved"),
            discord.SelectOption(label="상단 고정 글만 보기", value="pinned|latest", emoji="📌", default=self.status_filter == "pinned"),
        ]
        mode_sel = discord.ui.Select(placeholder="📊 상태 · 정렬 기준 선택", options=mode_opts, row=1)

        async def _on_mode(inter: discord.Interaction):
            st_v, sort_v = mode_sel.values[0].split("|", 1)
            self.status_filter = st_v
            self.sort_by = sort_v
            self.page = 0
            await self.update_message(inter)

        mode_sel.callback = _on_mode
        self.add_item(mode_sel)

        # Row 2: 페이지네이션
        filtered = self._get_filtered_posts()
        max_page = max(0, (len(filtered) - 1) // self.per_page)
        btn_prev = discord.ui.Button(label="◀ 이전", style=discord.ButtonStyle.secondary, disabled=self.page <= 0, row=2)
        btn_page = discord.ui.Button(label=f"{self.page + 1}/{max_page + 1}", style=discord.ButtonStyle.secondary, disabled=True, row=2)
        btn_next = discord.ui.Button(label="다음 ▶", style=discord.ButtonStyle.secondary, disabled=self.page >= max_page, row=2)

        async def _on_prev(inter: discord.Interaction):
            self.page = max(0, self.page - 1)
            await self.update_message(inter)

        async def _on_next(inter: discord.Interaction):
            self.page += 1
            await self.update_message(inter)

        btn_prev.callback = _on_prev
        btn_next.callback = _on_next
        self.add_item(btn_prev)
        self.add_item(btn_page)
        self.add_item(btn_next)

        # Row 3: 핵심 액션
        btn_new = discord.ui.Button(label="📝 새 글 작성", style=discord.ButtonStyle.primary, custom_id="btn_new_post", row=3)
        btn_search = discord.ui.Button(label="🔍 검색", style=discord.ButtonStyle.secondary, row=3)
        btn_reset = discord.ui.Button(label="🔄 초기화", style=discord.ButtonStyle.secondary, row=3)

        async def _on_new(inter: discord.Interaction):
            await _handle_board_create_click(inter, self.board_id)

        async def _on_search(inter: discord.Interaction):
            await core.safe_send_modal(inter, ForumSearchModal(self))

        async def _on_reset(inter: discord.Interaction):
            self.tag_filter = "__all__"
            self.status_filter = "all"
            self.sort_by = "latest"
            self.query = ""
            self.page = 0
            await self.update_message(inter)

        btn_new.callback = _on_new
        btn_search.callback = _on_search
        btn_reset.callback = _on_reset
        self.add_item(btn_new)
        self.add_item(btn_search)
        self.add_item(btn_reset)

    async def update_message(self, interaction: discord.Interaction) -> None:
        fresh_board = await asyncio.to_thread(forum_core.get_board, self.guild.id, self.board_id)
        if fresh_board:
            self.board = fresh_board
        self._rebuild_items()
        embed = self.build_embed()
        if not interaction.response.is_done():
            await core.safe_edit_response(interaction, embed=embed, view=self)
        elif self.message is not None:
            try:
                await core.edit_v2(self.message, embed=embed, view=self)
            except Exception:
                await core.send_v2(interaction.followup, embed=embed, view=self, ephemeral=True)
        else:
            await core.send_v2(interaction.followup, embed=embed, view=self, ephemeral=True)


# ==============================================================================
# 5. 관리자 스레드 포럼 스튜디오 (생성 · 패널 게시 · 태그 · 권한 · 옵션 · 삭제)
# ==============================================================================

class ForumCreateBoardModal(core.SafeModal, title="➕ 새 스레드 포럼 게시판 만들기"):
    _modal_intro = "선택한 일반 텍스트 채널에 스레드 기반 포럼 게시판을 생성합니다."
    _modal_field_descriptions = {
        "board_name": "스튜디오와 목록에 표시될 게시판 이름입니다. (최대 40자)",
        "board_title": "채널 포럼 패널 상단에 크게 표시될 제목입니다.",
        "board_desc": "유저에게 포럼 용도를 안내할 소개 문구입니다. (선택)",
        "board_guidelines": "글 작성 시 지켜야 할 규칙이나 양식을 안내합니다. (선택)",
    }

    def __init__(self, studio_view: "ForumBoardStudioView", channel_id: int, channel_name: str):
        super().__init__()
        self.studio_view = studio_view
        self.channel_id = int(channel_id)
        self.board_name = discord.ui.TextInput(
            placeholder="예: 자유 포럼, 질문 & 답변, 버그 제보",
            default=channel_name[:40],
            required=True,
            max_length=40,
        )
        self.board_title = discord.ui.TextInput(
            placeholder="패널 상단 제목 (예: 💬 자유 스레드 포럼)",
            default=f"💬 {channel_name}"[:120],
            required=True,
            max_length=120,
        )
        self.board_desc = discord.ui.TextInput(
            style=discord.TextStyle.paragraph,
            placeholder="유저에게 보여줄 포럼 소개 문구",
            default="아래 버튼을 눌러 스레드 게시글을 작성해 보세요. 태그·추천·해결됨·검색을 모두 지원합니다.",
            required=False,
            max_length=1000,
        )
        self.board_guidelines = discord.ui.TextInput(
            style=discord.TextStyle.paragraph,
            placeholder="선택: 게시글 작성 시 지켜야 할 가이드라인 (비워두면 표시 안 함)",
            required=False,
            max_length=800,
        )
        self.add_item(discord.ui.Label(text="게시판 이름", component=self.board_name))
        self.add_item(discord.ui.Label(text="패널 제목", component=self.board_title))
        self.add_item(discord.ui.Label(text="안내 문구", component=self.board_desc))
        self.add_item(discord.ui.Label(text="작성 가이드라인 (선택)", component=self.board_guidelines))

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild or not _is_guild_admin(interaction.user, interaction.client):
            await core.safe_send_response(interaction, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        ok, msg, created = await asyncio.to_thread(
            forum_core.create_board,
            guild.id,
            name=self.board_name.value,
            channel_id=self.channel_id,
            title=self.board_title.value,
            description=self.board_desc.value,
            guidelines=self.board_guidelines.value,
        )
        if not ok or not created:
            await interaction.followup.send(msg, ephemeral=True)
            return
        _pub_ok, pub_msg = await publish_or_refresh_board_panel(guild, created["id"], reposition=False)
        self.studio_view.selected_board_id = created["id"]
        await self.studio_view.sync_studio_message(guild)
        await interaction.followup.send(f"{msg}\n{pub_msg}", ephemeral=True)


class ForumEditBoardModal(core.SafeModal, title="✏️ 포럼 게시판 정보 수정"):
    _modal_intro = "게시판 이름·패널 제목·안내 문구·글쓰기 버튼 이름을 실시간으로 수정합니다."
    _modal_field_descriptions = {
        "board_name": "게시판 식별 및 관리 목록에 표시될 이름입니다.",
        "board_title": "포럼 패널 상단에 표시될 제목입니다.",
        "board_desc": "포럼 패널 본문에 표시될 안내 문구입니다.",
        "board_guidelines": "게시글 작성 가이드라인 안내 문구입니다. (선택)",
        "button_label": "포럼 패널의 새 글 작성 버튼에 표시될 문구입니다.",
    }

    def __init__(self, studio_view: "ForumBoardStudioView", board: dict):
        super().__init__()
        self.studio_view = studio_view
        self.board_id = board["id"]
        self.board_name = discord.ui.TextInput(default=str(board.get("name") or "")[:40], required=True, max_length=40)
        self.board_title = discord.ui.TextInput(default=str(board.get("title") or "")[:120], required=True, max_length=120)
        self.board_desc = discord.ui.TextInput(
            style=discord.TextStyle.paragraph,
            default=str(board.get("description") or "")[:1500],
            required=False,
            max_length=1500,
        )
        self.board_guidelines = discord.ui.TextInput(
            style=discord.TextStyle.paragraph,
            default=str(board.get("guidelines") or "")[:1000],
            required=False,
            max_length=1000,
        )
        self.button_label = discord.ui.TextInput(
            default=str(board.get("button_label") or forum_core.DEFAULT_BUTTON_LABEL)[:80],
            required=False,
            max_length=80,
        )
        self.add_item(discord.ui.Label(text="게시판 이름", component=self.board_name))
        self.add_item(discord.ui.Label(text="패널 제목", component=self.board_title))
        self.add_item(discord.ui.Label(text="안내 문구", component=self.board_desc))
        self.add_item(discord.ui.Label(text="가이드라인 (선택)", component=self.board_guidelines))
        self.add_item(discord.ui.Label(text="글쓰기 버튼 이름", component=self.button_label))

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild or not _is_guild_admin(interaction.user, interaction.client):
            await core.safe_send_response(interaction, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        updated = await asyncio.to_thread(
            forum_core.update_board,
            guild.id,
            self.board_id,
            name=self.board_name.value,
            title=self.board_title.value,
            description=self.board_desc.value,
            guidelines=self.board_guidelines.value,
            button_label=self.button_label.value,
        )
        if not updated:
            await interaction.followup.send("❌ 게시판 정보를 찾을 수 없습니다.", ephemeral=True)
            return
        if updated.get("panel_message_id"):
            await publish_or_refresh_board_panel(guild, self.board_id, reposition=False)
        await self.studio_view.sync_studio_message(guild)
        await interaction.followup.send("✅ 포럼 게시판 제목·안내·버튼 이름을 저장하고 패널에 반영했습니다.", ephemeral=True)


class ForumCooldownSlowmodeModal(core.SafeModal, title="⏱️ 쿨다운 · 슬로우모드 설정"):
    _modal_intro = "게시글 도배 방지 쿨다운과 스레드 내부 댓글 슬로우모드를 초 단위로 설정합니다."
    _modal_field_descriptions = {
        "cooldown_sec": "유저가 연속으로 글을 작성할 수 없는 대기 시간(0~3600초)입니다.",
        "slowmode_sec": "새로 생성되는 게시글 스레드에 적용할 슬로우모드(0~21600초)입니다.",
    }

    def __init__(self, studio_view: "ForumBoardStudioView", board: dict):
        super().__init__()
        self.studio_view = studio_view
        self.board_id = board["id"]
        self.cooldown_sec = discord.ui.TextInput(
            placeholder="0 ~ 3600 (초, 기본 30초, 0=제한 없음)",
            default=str(int(board.get("cooldown_seconds", 30) or 0)),
            required=True,
            max_length=5,
        )
        self.slowmode_sec = discord.ui.TextInput(
            placeholder="0 ~ 21600 (스레드 댓글 슬로우모드 초, 기본 0)",
            default=str(int(board.get("slowmode_seconds", 0) or 0)),
            required=True,
            max_length=5,
        )
        self.add_item(discord.ui.Label(text="게시글 작성 쿨다운 (초)", component=self.cooldown_sec))
        self.add_item(discord.ui.Label(text="스레드 댓글 슬로우모드 (초)", component=self.slowmode_sec))

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild or not _is_guild_admin(interaction.user, interaction.client):
            await core.safe_send_response(interaction, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
            return
        try:
            cd = max(0, min(3600, int((self.cooldown_sec.value or "0").strip())))
            sm = max(0, min(21600, int((self.slowmode_sec.value or "0").strip())))
        except ValueError:
            await core.safe_send_response(interaction, "❌ 숫자로 입력해 주세요. (예: 30, 0)", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        await asyncio.to_thread(
            forum_core.update_board,
            guild.id,
            self.board_id,
            cooldown_seconds=cd,
            slowmode_seconds=sm,
        )
        await self.studio_view.sync_studio_message(guild)
        await interaction.followup.send(
            f"✅ 작성 쿨다운 `{cd}초`, 스레드 슬로우모드 `{sm}초`로 저장했습니다.",
            ephemeral=True,
        )


class ForumAddTagModal(core.SafeModal, title="🏷️ 새 포럼 태그 추가"):
    _modal_intro = "게시글 분류와 검색에 사용할 새 포럼 태그를 추가합니다."
    _modal_field_descriptions = {
        "tag_name": "태그 목록과 게시글 배지에 표시될 이름입니다. (최대 20자)",
        "tag_emoji": "태그 앞에 표시할 이모지입니다. 비우면 🏷️가 적용됩니다.",
        "mod_only": "관리자만 부여할 수 있는 전용 태그면 '예'를 입력하세요.",
    }

    def __init__(self, tag_view: "ForumTagManageView", board_id: str):
        super().__init__()
        self.tag_view = tag_view
        self.board_id = board_id
        self.tag_name = discord.ui.TextInput(placeholder="예: 질문, 공략, 버그제보 (최대 20자)", required=True, max_length=20)
        self.tag_emoji = discord.ui.TextInput(placeholder="예: ❓, 💡, 🐛 (비우면 🏷️)", default="🏷️", required=False, max_length=32)
        self.mod_only = discord.ui.TextInput(placeholder="관리자 전용 태그면 '예' 입력 (일반 태그면 비움)", required=False, max_length=10)
        self.add_item(discord.ui.Label(text="태그 이름", component=self.tag_name))
        self.add_item(discord.ui.Label(text="이모지 (선택)", component=self.tag_emoji))
        self.add_item(discord.ui.Label(text="관리자 전용 여부 (선택)", component=self.mod_only))

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild or not _is_guild_admin(interaction.user, interaction.client):
            await core.safe_send_response(interaction, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        raw_mod = (self.mod_only.value or "").strip().lower()
        is_mod_only = raw_mod in ("예", "y", "yes", "true", "on", "1", "관리자", "관리자전용")
        ok, msg, updated = await asyncio.to_thread(
            forum_core.add_board_tag,
            guild.id,
            self.board_id,
            name=self.tag_name.value,
            emoji=self.tag_emoji.value or "🏷️",
            mod_only=is_mod_only,
        )
        if ok and updated:
            if updated.get("panel_message_id"):
                await publish_or_refresh_board_panel(guild, self.board_id, reposition=False)
            await self.tag_view.sync_view(guild)
        await interaction.followup.send(msg, ephemeral=True)


class ForumTagManageView(core.SafeView):
    _v2_hero_cta = ("btn_add_tag",)
    _v2_overflow_mode = "none"
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1

    def __init__(
        self,
        guild: Optional[discord.Guild] = None,
        board: Optional[dict] = None,
        forum_studio: Optional["ForumBoardStudioView"] = None,
    ):
        super().__init__(timeout=300)
        self.guild = guild
        self.board = dict(board) if isinstance(board, dict) else {}
        self.board_id = str(self.board.get("id") or "")
        self.studio_view = forum_studio
        self._rebuild_items()

    def build_embed(self) -> discord.Embed:
        tags = list(self.board.get("tags") or [])
        lines = [
            f"등록된 태그: **`{len(tags)} / {forum_core.MAX_TAGS_PER_BOARD}개`**",
            "",
        ]
        if tags:
            for t in tags:
                lock_badge = " 🔒(관리자 전용)" if t.get("mod_only") else ""
                lines.append(f"• {t.get('emoji', '🏷️')} **`{t.get('name', '')}`**{lock_badge}")
        else:
            lines.append("-# 등록된 태그가 없습니다. 아래 버튼으로 태그를 추가하거나 프리셋을 적용하세요.")
        return discord.Embed(
            title=f"🏷️ {self.board.get('name', '포럼')} 태그 관리",
            description="\n".join(lines),
            color=discord.Color.blurple(),
        )

    def _rebuild_items(self) -> None:
        self.clear_items()
        tags = list(self.board.get("tags") or [])
        if tags:
            del_sel = discord.ui.Select(
                placeholder="🗑️ 삭제할 태그 선택...",
                options=[
                    discord.SelectOption(
                        label=f"{t.get('name', '')}"[:100],
                        value=str(t.get("id") or "")[:100],
                        emoji=str(t.get("emoji") or "🏷️") if len(str(t.get("emoji") or "")) <= 8 else None,
                        description=("관리자 전용" if t.get("mod_only") else "일반 태그")[:100],
                    )
                    for t in tags[:25]
                ],
                row=0,
            )

            async def _on_del(inter: discord.Interaction):
                if not _is_guild_admin(inter.user, inter.client):
                    await core.safe_send_response(inter, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
                    return
                await core.safe_defer(inter, ephemeral=True)
                ok, msg, updated = await asyncio.to_thread(
                    forum_core.remove_board_tag, self.guild.id, self.board_id, del_sel.values[0]
                )
                if ok and updated:
                    if updated.get("panel_message_id"):
                        await publish_or_refresh_board_panel(self.guild, self.board_id, reposition=False)
                    await self.sync_view(self.guild)
                await inter.followup.send(msg, ephemeral=True)

            del_sel.callback = _on_del
            self.add_item(del_sel)

        preset_sel = discord.ui.Select(
            placeholder="✨ 추천 태그 프리셋 원클릭 적용...",
            options=[
                discord.SelectOption(label=lbl[:100], value=k)
                for k, (lbl, _items) in forum_core.TAG_PRESETS.items()
            ],
            row=1,
        )

        async def _on_preset(inter: discord.Interaction):
            if not _is_guild_admin(inter.user, inter.client):
                await core.safe_send_response(inter, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
                return
            await core.safe_defer(inter, ephemeral=True)
            ok, msg, updated = await asyncio.to_thread(
                forum_core.apply_tag_preset, self.guild.id, self.board_id, preset_sel.values[0]
            )
            if ok and updated:
                if updated.get("panel_message_id"):
                    await publish_or_refresh_board_panel(self.guild, self.board_id, reposition=False)
                await self.sync_view(self.guild)
            await inter.followup.send(msg, ephemeral=True)

        preset_sel.callback = _on_preset
        self.add_item(preset_sel)

        btn_add = discord.ui.Button(
            label="➕ 새 태그 추가",
            style=discord.ButtonStyle.primary,
            custom_id="btn_add_tag",
            disabled=len(tags) >= forum_core.MAX_TAGS_PER_BOARD,
            row=2,
        )

        async def _on_add(inter: discord.Interaction):
            if not _is_guild_admin(inter.user, inter.client):
                await core.safe_send_response(inter, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
                return
            await core.safe_send_modal(inter, ForumAddTagModal(self, self.board_id))

        btn_add.callback = _on_add
        self.add_item(btn_add)

    async def sync_view(self, guild: discord.Guild) -> None:
        fresh = await asyncio.to_thread(forum_core.get_board, guild.id, self.board_id)
        if fresh:
            self.board = fresh
        self._rebuild_items()
        if self.message is not None:
            try:
                await core.edit_v2(self.message, embed=self.build_embed(), view=self)
            except Exception:
                pass
        if self.studio_view is not None:
            await self.studio_view.sync_studio_message(guild)


class ForumChannelPickView(core.SafeView):
    """새 포럼을 설치할 텍스트 채널 선택기"""
    _v2_hero_cta = ()
    _v2_overflow_mode = "none"

    def __init__(self, forum_studio: Optional["ForumBoardStudioView"] = None):
        super().__init__(timeout=180)
        self.studio_view = forum_studio
        ch_sel = discord.ui.ChannelSelect(
            placeholder="💬 스레드 포럼을 설치할 일반 텍스트 채널을 선택하세요",
            channel_types=[discord.ChannelType.text],
            min_values=1,
            max_values=1,
            row=0,
        )

        async def _on_pick(inter: discord.Interaction):
            if not _is_guild_admin(inter.user, inter.client):
                await core.safe_send_response(inter, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
                return
            ch = ch_sel.values[0]
            real_ch = inter.guild.get_channel(ch.id) if inter.guild else ch
            ok_p, err_p = _check_channel_forum_permissions(real_ch, inter.guild)
            if not ok_p:
                await core.safe_send_response(inter, err_p, ephemeral=True)
                return
            await core.safe_send_modal(
                inter,
                ForumCreateBoardModal(self.studio_view, ch.id, getattr(real_ch, "name", "포럼")),
            )

        ch_sel.callback = _on_pick
        self.add_item(ch_sel)


class ForumRoleConfigView(core.SafeView):
    """포럼 관리자 역할 및 글쓰기 허용 역할 설정기"""
    _v2_hero_cta = ("btn_clear_roles",)
    _v2_overflow_mode = "none"

    def __init__(
        self,
        guild: Optional[discord.Guild] = None,
        board: Optional[dict] = None,
        forum_studio: Optional["ForumBoardStudioView"] = None,
    ):
        super().__init__(timeout=180)
        self.guild = guild
        b_d = board if isinstance(board, dict) else {}
        self.board_id = str(b_d.get("id") or "")
        self.studio_view = forum_studio

        mod_sel = discord.ui.RoleSelect(
            placeholder="🛡️ 포럼 관리자 역할 선택 (게시글 고정·잠금·삭제 권한)",
            min_values=0,
            max_values=1,
            row=0,
        )
        post_sel = discord.ui.RoleSelect(
            placeholder="✍️ 글쓰기 허용 역할 선택 (비우면 모든 멤버 작성 가능)",
            min_values=0,
            max_values=1,
            row=1,
        )

        async def _on_mod(inter: discord.Interaction):
            if not _is_guild_admin(inter.user, inter.client):
                await core.safe_send_response(inter, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
                return
            guild = self.guild or inter.guild
            if not guild:
                return
            await core.safe_defer(inter, ephemeral=True)
            rid = mod_sel.values[0].id if mod_sel.values else None
            await asyncio.to_thread(forum_core.update_board, guild.id, self.board_id, mod_role_id=rid)
            if self.studio_view is not None:
                await self.studio_view.sync_studio_message(guild)
            await inter.followup.send(
                f"✅ 포럼 관리자 역할을 <@&{rid}>(으)로 설정했습니다." if rid else "✅ 포럼 관리자 역할을 해제했습니다.",
                ephemeral=True,
            )

        async def _on_post(inter: discord.Interaction):
            if not _is_guild_admin(inter.user, inter.client):
                await core.safe_send_response(inter, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
                return
            guild = self.guild or inter.guild
            if not guild:
                return
            await core.safe_defer(inter, ephemeral=True)
            rid = post_sel.values[0].id if post_sel.values else None
            await asyncio.to_thread(forum_core.update_board, guild.id, self.board_id, post_role_id=rid)
            if self.studio_view is not None:
                await self.studio_view.sync_studio_message(guild)
            await inter.followup.send(
                f"✅ 글쓰기 허용 역할을 <@&{rid}>(으)로 제한했습니다." if rid else "✅ 모든 멤버가 글을 쓸 수 있도록 제한을 해제했습니다.",
                ephemeral=True,
            )

        mod_sel.callback = _on_mod
        post_sel.callback = _on_post
        self.add_item(mod_sel)
        self.add_item(post_sel)

        btn_clear = discord.ui.Button(label="🔓 역할 제한 모두 초기화", style=discord.ButtonStyle.secondary, custom_id="btn_clear_roles", row=2)

        async def _on_clear(inter: discord.Interaction):
            if not _is_guild_admin(inter.user, inter.client):
                await core.safe_send_response(inter, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
                return
            guild = self.guild or inter.guild
            if not guild:
                return
            await core.safe_defer(inter, ephemeral=True)
            await asyncio.to_thread(forum_core.update_board, guild.id, self.board_id, mod_role_id=None, post_role_id=None)
            if self.studio_view is not None:
                await self.studio_view.sync_studio_message(guild)
            await inter.followup.send("✅ 포럼 관리자·글쓰기 역할 제한을 모두 초기화했습니다.", ephemeral=True)

        btn_clear.callback = _on_clear
        self.add_item(btn_clear)


class ForumBoardDeleteConfirmView(core.SafeView):
    _v2_hero_cta = ("btn_confirm_board_del",)
    _v2_overflow_mode = "none"

    def __init__(self, board_id: str = "", forum_studio: Optional["ForumBoardStudioView"] = None):
        super().__init__(timeout=60)
        self.board_id = str(board_id or "")
        self.studio_view = forum_studio

    @discord.ui.button(label="🗑️ 게시판 설정 삭제", style=discord.ButtonStyle.danger, row=0)
    async def btn_confirm_board_del(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if not guild or not _is_guild_admin(interaction.user, interaction.client):
            await core.safe_send_response(interaction, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        ok, msg, removed = await asyncio.to_thread(forum_core.delete_board, guild.id, self.board_id)
        if ok and removed and removed.get("channel_id") and removed.get("panel_message_id"):
            ch = guild.get_channel(int(removed["channel_id"]))
            if ch is not None and hasattr(ch, "fetch_message"):
                try:
                    pm = await ch.fetch_message(int(removed["panel_message_id"]))
                    await pm.delete()
                except Exception:
                    pass
        if self.studio_view is not None:
            self.studio_view.selected_board_id = None
            await self.studio_view.sync_studio_message(guild)
        await interaction.followup.send(msg, ephemeral=True)

    @discord.ui.button(label="✖️ 취소", style=discord.ButtonStyle.secondary, row=0)
    async def btn_cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_response(interaction, "ℹ️ 게시판 삭제를 취소했습니다.", ephemeral=True)


class ForumBoardStudioView(core.SafeView):
    """서버 관리자용 스레드 포럼 통합 스튜디오"""
    _v2_hero_cta = ("btn_new_board", "btn_publish_panel")
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_overflow_menus = (
        {
            "row": 2,
            "groups": (
                ("⚙️ 동작 옵션 전환", ("btn_toggle_req_tag", "btn_toggle_bottom", "btn_toggle_forum_only", "btn_cycle_archive")),
                ("🛡️ 역할 · 제한 · 삭제", ("btn_roles", "btn_cooldown", "btn_delete_board")),
            ),
        },
    )
    _v2_overflow_descriptions = {
        "btn_toggle_req_tag": "게시글 작성 시 태그 선택 필수 여부를 전환합니다.",
        "btn_toggle_bottom": "새 글 작성 시 포럼 패널을 채널 맨 아래로 자동 유지합니다.",
        "btn_toggle_forum_only": "부모 채널의 일반 채팅을 안내 후 정리하는 포럼 전용 모드를 전환합니다.",
        "btn_cycle_archive": "스레드 자동 보관 시간(1시간/1일/3일/7일)을 순환 변경합니다.",
        "btn_roles": "포럼 관리자 역할 및 글쓰기 허용 역할을 지정합니다.",
        "btn_cooldown": "게시글 작성 쿨다운과 스레드 슬로우모드를 설정합니다.",
        "btn_delete_board": "선택된 포럼 게시판 설정을 삭제합니다 (기존 스레드는 유지).",
    }

    def __init__(self, guild: Optional[discord.Guild] = None, *, initial_board_id: Optional[str] = None):
        super().__init__(timeout=300)
        self.guild = guild
        self.selected_board_id: Optional[str] = initial_board_id
        self._rebuild_items()

    def _resolve_boards(self) -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]]]:
        if not self.guild:
            self.selected_board_id = None
            return [], None
        boards = forum_core.list_boards(self.guild.id)
        if not boards:
            self.selected_board_id = None
            return [], None
        cur = next((b for b in boards if b["id"] == self.selected_board_id), None)
        if cur is None:
            cur = boards[0]
            self.selected_board_id = cur["id"]
        return boards, cur

    def build_embed(self) -> discord.Embed:
        boards, cur = self._resolve_boards()
        embed = discord.Embed(
            title="💬 스레드 포럼 통합 스튜디오",
            description=(
                "Discord 기본 포럼의 버그 없이 **일반 텍스트 채널 + 공개 스레드**로 완벽한 포럼을 운영합니다.\n"
                f"등록된 게시판: **`{len(boards)} / {forum_core.MAX_BOARDS_PER_GUILD}개`**"
            ),
            color=discord.Color.blurple(),
        )
        if cur is None:
            embed.add_field(
                name="🚀 시작하기",
                value="아래 **➕ 새 포럼 게시판** 버튼을 눌러 원하는 일반 텍스트 채널에 스레드 포럼을 바로 설치해 보세요!",
                inline=False,
            )
            return embed

        stats = forum_core.get_board_stats(self.guild.id, cur["id"])
        ch_txt = f"<#{cur['channel_id']}>" if cur.get("channel_id") else "미지정"
        panel_txt = "🟢 게시됨" if cur.get("panel_message_id") else "⚪ 미게시"
        tags_txt = " ".join(f"`{t.get('emoji', '🏷️')} {t.get('name', '')}`" for t in (cur.get("tags") or [])[:8]) or "없음"
        if len(cur.get("tags") or []) > 8:
            tags_txt += f" 외 {len(cur['tags']) - 8}개"
        mod_txt = f"<@&{cur['mod_role_id']}>" if cur.get("mod_role_id") else "서버 관리자"
        post_txt = f"<@&{cur['post_role_id']}>" if cur.get("post_role_id") else "전체 멤버"

        embed.add_field(
            name=f"📌 선택된 게시판: {cur['name']}",
            value=(
                f"• **채널:** {ch_txt} · **패널:** {panel_txt}\n"
                f"• **게시글 현황:** 전체 `{stats['total']}건` (진행 `{stats['open']}` · 해결 `{stats['solved']}` · 고정 `{stats['pinned']}`)\n"
                f"• **태그 ({len(cur.get('tags') or [])}개):** {tags_txt}"
            ),
            inline=False,
        )
        embed.add_field(
            name="⚙️ 상세 옵션",
            value=(
                f"• 태그 필수: **{'ON' if cur.get('require_tag') else 'OFF'}** · "
                f"패널 하단 유지: **{'ON' if cur.get('keep_panel_at_bottom') else 'OFF'}** · "
                f"포럼 전용 모드: **{'ON' if cur.get('forum_only_mode') else 'OFF'}**\n"
                f"• 자동 보관: **`{forum_core.format_archive_minutes_kr(cur.get('auto_archive_minutes', 1440))}`** · "
                f"쿨다운: **`{cur.get('cooldown_seconds', 30)}초`** · 슬로우모드: **`{cur.get('slowmode_seconds', 0)}초`**\n"
                f"• 관리자 역할: {mod_txt} · 글쓰기 허용: {post_txt}"
            ),
            inline=False,
        )
        return embed

    def _rebuild_items(self) -> None:
        self.clear_items()
        boards, cur = self._resolve_boards()
        if boards:
            sel = discord.ui.Select(
                placeholder="📋 관리할 스레드 포럼 게시판 선택...",
                options=[
                    discord.SelectOption(
                        label=str(b.get("name") or b["id"])[:100],
                        value=b["id"],
                        emoji="💬",
                        description=(f"채널 ID {b.get('channel_id') or '-'} · 태그 {len(b.get('tags') or [])}개")[:100],
                        default=(cur is not None and b["id"] == cur["id"]),
                    )
                    for b in boards[:25]
                ],
                row=0,
            )

            async def _on_select(inter: discord.Interaction):
                self.selected_board_id = sel.values[0]
                self._rebuild_items()
                await core.safe_edit_response(inter, embed=self.build_embed(), view=self)

            sel.callback = _on_select
            self.add_item(sel)

        # Row 1: 핵심 버튼 (모바일 323px 안전 폭)
        btn_new = discord.ui.Button(
            label="➕ 새포럼",
            style=discord.ButtonStyle.success,
            custom_id="btn_new_board",
            disabled=len(boards) >= forum_core.MAX_BOARDS_PER_GUILD,
            row=1,
        )
        btn_pub = discord.ui.Button(
            label="📢 게시",
            style=discord.ButtonStyle.primary,
            custom_id="btn_publish_panel",
            disabled=cur is None,
            row=1,
        )
        btn_edit = discord.ui.Button(
            label="✏️ 안내",
            style=discord.ButtonStyle.secondary,
            custom_id="btn_edit_board",
            disabled=cur is None,
            row=1,
        )
        btn_tags = discord.ui.Button(
            label="🏷️ 태그",
            style=discord.ButtonStyle.secondary,
            custom_id="btn_manage_tags",
            disabled=cur is None,
            row=1,
        )

        # Row 2 & 3: 세부 옵션 버튼 (모바일 313px / 243px 안전 폭 + V2 Overflow Menu)
        btn_req_tag = discord.ui.Button(
            label="🏷️ 필수",
            style=discord.ButtonStyle.secondary,
            custom_id="btn_toggle_req_tag",
            disabled=cur is None,
            row=2,
        )
        btn_bottom = discord.ui.Button(
            label="⬇️ 하단",
            style=discord.ButtonStyle.secondary,
            custom_id="btn_toggle_bottom",
            disabled=cur is None,
            row=2,
        )
        btn_fonly = discord.ui.Button(
            label="🔒 전용",
            style=discord.ButtonStyle.secondary,
            custom_id="btn_toggle_forum_only",
            disabled=cur is None,
            row=2,
        )
        btn_arch = discord.ui.Button(
            label="📦 보관",
            style=discord.ButtonStyle.secondary,
            custom_id="btn_cycle_archive",
            disabled=cur is None,
            row=2,
        )
        btn_roles = discord.ui.Button(
            label="🛡️ 권한",
            style=discord.ButtonStyle.secondary,
            custom_id="btn_roles",
            disabled=cur is None,
            row=3,
        )
        btn_cd = discord.ui.Button(
            label="⏱️ 쿨다운",
            style=discord.ButtonStyle.secondary,
            custom_id="btn_cooldown",
            disabled=cur is None,
            row=3,
        )
        btn_del = discord.ui.Button(
            label="🗑️ 삭제",
            style=discord.ButtonStyle.danger,
            custom_id="btn_delete_board",
            disabled=cur is None,
            row=3,
        )

        async def _cb_new(inter: discord.Interaction):
            if not _is_guild_admin(inter.user, inter.client):
                await core.safe_send_response(inter, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
                return
            v = ForumChannelPickView(self)
            await core.safe_send_response(inter, "💬 새 스레드 포럼을 설치할 일반 텍스트 채널을 선택해 주세요.", view=v, ephemeral=True)

        async def _cb_pub(inter: discord.Interaction):
            if not _is_guild_admin(inter.user, inter.client):
                await core.safe_send_response(inter, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
                return
            if not self.selected_board_id:
                return
            await core.safe_defer(inter, ephemeral=True)
            _ok, msg = await publish_or_refresh_board_panel(self.guild, self.selected_board_id, reposition=False)
            await self.sync_studio_message(self.guild)
            await inter.followup.send(msg, ephemeral=True)

        async def _cb_edit(inter: discord.Interaction):
            if not _is_guild_admin(inter.user, inter.client):
                await core.safe_send_response(inter, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
                return
            b = await asyncio.to_thread(forum_core.get_board, self.guild.id, self.selected_board_id)
            if not b:
                await core.safe_send_response(inter, "❌ 게시판을 찾을 수 없습니다.", ephemeral=True)
                return
            await core.safe_send_modal(inter, ForumEditBoardModal(self, b))

        async def _cb_tags(inter: discord.Interaction):
            if not _is_guild_admin(inter.user, inter.client):
                await core.safe_send_response(inter, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
                return
            await core.safe_defer(inter, ephemeral=True)
            b = await asyncio.to_thread(forum_core.get_board, self.guild.id, self.selected_board_id)
            if not b:
                await inter.followup.send("❌ 게시판을 찾을 수 없습니다.", ephemeral=True)
                return
            tv = ForumTagManageView(self.guild, b, self)
            m = await core.send_v2(inter.followup, embed=tv.build_embed(), view=tv, ephemeral=True, wait=True)
            tv.message = m

        async def _toggle_bool(inter: discord.Interaction, field: str, label_kr: str):
            if not _is_guild_admin(inter.user, inter.client):
                await core.safe_send_response(inter, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
                return
            await core.safe_defer(inter, ephemeral=True)
            b = await asyncio.to_thread(forum_core.get_board, self.guild.id, self.selected_board_id)
            if not b:
                await inter.followup.send("❌ 게시판을 찾을 수 없습니다.", ephemeral=True)
                return
            nv = not bool(b.get(field, False))
            updated = await asyncio.to_thread(forum_core.update_board, self.guild.id, b["id"], **{field: nv})
            if updated and updated.get("panel_message_id"):
                await publish_or_refresh_board_panel(self.guild, b["id"], reposition=False)
            await self.sync_studio_message(self.guild)
            await inter.followup.send(f"✅ **{label_kr}** 옵션을 **`{'ON' if nv else 'OFF'}`**(으)로 변경했습니다.", ephemeral=True)

        async def _cb_req_tag(inter: discord.Interaction):
            await _toggle_bool(inter, "require_tag", "태그 필수 선택")

        async def _cb_bottom(inter: discord.Interaction):
            await _toggle_bool(inter, "keep_panel_at_bottom", "패널 하단 자동 유지")

        async def _cb_fonly(inter: discord.Interaction):
            await _toggle_bool(inter, "forum_only_mode", "포럼 전용 모드(일반 채팅 자동 정리)")

        async def _cb_arch(inter: discord.Interaction):
            if not _is_guild_admin(inter.user, inter.client):
                await core.safe_send_response(inter, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
                return
            await core.safe_defer(inter, ephemeral=True)
            b = await asyncio.to_thread(forum_core.get_board, self.guild.id, self.selected_board_id)
            if not b:
                return
            cur_m = forum_core.normalize_archive_minutes(b.get("auto_archive_minutes", 1440))
            vals = forum_core.VALID_ARCHIVE_MINUTES
            nxt_m = vals[(vals.index(cur_m) + 1) % len(vals)]
            await asyncio.to_thread(forum_core.update_board, self.guild.id, b["id"], auto_archive_minutes=nxt_m)
            await self.sync_studio_message(self.guild)
            await inter.followup.send(
                f"✅ 스레드 자동 보관 시간을 **`{forum_core.format_archive_minutes_kr(nxt_m)}`**(으)로 변경했습니다.\n"
                "-# 서버 부스트 레벨이 부족한 경우 스레드 생성 시 자동으로 가능한 최대 기간으로 안전 적용됩니다.",
                ephemeral=True,
            )

        async def _cb_roles(inter: discord.Interaction):
            if not _is_guild_admin(inter.user, inter.client):
                await core.safe_send_response(inter, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
                return
            b = await asyncio.to_thread(forum_core.get_board, self.guild.id, self.selected_board_id)
            if not b:
                await core.safe_send_response(inter, "❌ 게시판을 찾을 수 없습니다.", ephemeral=True)
                return
            rv = ForumRoleConfigView(self.guild, b, self)
            await core.safe_send_response(inter, "🛡️ 포럼 관리자 역할 및 글쓰기 허용 역할을 선택하세요.", view=rv, ephemeral=True)

        async def _cb_cd(inter: discord.Interaction):
            if not _is_guild_admin(inter.user, inter.client):
                await core.safe_send_response(inter, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
                return
            b = await asyncio.to_thread(forum_core.get_board, self.guild.id, self.selected_board_id)
            if not b:
                return
            await core.safe_send_modal(inter, ForumCooldownSlowmodeModal(self, b))

        async def _cb_del(inter: discord.Interaction):
            if not _is_guild_admin(inter.user, inter.client):
                await core.safe_send_response(inter, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
                return
            if not self.selected_board_id:
                return
            cv = ForumBoardDeleteConfirmView(self.selected_board_id, self)
            await core.safe_send_response(
                inter,
                "⚠️ **선택한 스레드 포럼 게시판 설정을 삭제할까요?**\n기존에 생성된 Discord 스레드들은 삭제되지 않고 그대로 보존됩니다.",
                view=cv,
                ephemeral=True,
            )

        btn_new.callback = _cb_new
        btn_pub.callback = _cb_pub
        btn_edit.callback = _cb_edit
        btn_tags.callback = _cb_tags
        btn_req_tag.callback = _cb_req_tag
        btn_bottom.callback = _cb_bottom
        btn_fonly.callback = _cb_fonly
        btn_arch.callback = _cb_arch
        btn_roles.callback = _cb_roles
        btn_cd.callback = _cb_cd
        btn_del.callback = _cb_del

        for item in (btn_new, btn_pub, btn_edit, btn_tags, btn_req_tag, btn_bottom, btn_fonly, btn_arch, btn_roles, btn_cd, btn_del):
            self.add_item(item)

    async def sync_studio_message(self, guild: discord.Guild) -> None:
        self.guild = guild
        self._rebuild_items()
        if self.message is not None:
            try:
                await core.edit_v2(self.message, embed=self.build_embed(), view=self)
            except Exception:
                pass


# ==============================================================================
# 6. 영구 버튼 클릭 핸들러 & 봇 재시작 폴백 디스패처
# ==============================================================================

async def _handle_board_create_click(interaction: discord.Interaction, board_id: str) -> None:
    guild = interaction.guild
    if not guild:
        await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
        return
    board = await asyncio.to_thread(forum_core.get_board, guild.id, board_id)
    if not board and interaction.channel_id:
        board = await asyncio.to_thread(forum_core.get_board_by_channel, guild.id, interaction.channel_id)
    if not board:
        await core.safe_send_response(interaction, "❌ 연결된 스레드 포럼 게시판을 찾을 수 없습니다.", ephemeral=True)
        return
    can_post, deny_msg = _can_user_create_post(interaction.user, board, interaction.client)
    if not can_post:
        await core.safe_send_response(interaction, deny_msg, ephemeral=True)
        return
    is_mod = _is_board_mod(interaction.user, board, interaction.client)
    if not is_mod:
        cd_ok, remain = forum_core.check_post_cooldown(
            guild.id, board["id"], interaction.user.id, int(board.get("cooldown_seconds", 30) or 0)
        )
        if not cd_ok:
            await core.safe_send_response(
                interaction,
                f"⏳ 도배 방지를 위해 **`{remain}초`** 후에 다시 게시글을 작성할 수 있습니다.",
                ephemeral=True,
            )
            return
    await core.safe_send_modal(interaction, ForumCreatePostModal(board, is_mod=is_mod))


async def _handle_board_browse_click(interaction: discord.Interaction, board_id: str) -> None:
    guild = interaction.guild
    if not guild:
        await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
        return
    await core.safe_defer(interaction, ephemeral=True)
    board = await asyncio.to_thread(forum_core.get_board, guild.id, board_id)
    if not board and interaction.channel_id:
        board = await asyncio.to_thread(forum_core.get_board_by_channel, guild.id, interaction.channel_id)
    if not board:
        await interaction.followup.send("❌ 연결된 스레드 포럼 게시판을 찾을 수 없습니다.", ephemeral=True)
        return
    bv = ForumPostBrowserView(guild, board)
    msg = await core.send_v2(interaction.followup, embed=bv.build_embed(), view=bv, ephemeral=True, wait=True)
    bv.message = msg


async def _handle_board_refresh_click(interaction: discord.Interaction, board_id: str) -> None:
    guild = interaction.guild
    if not guild:
        return
    await core.safe_defer(interaction, ephemeral=True)
    board = await asyncio.to_thread(forum_core.get_board, guild.id, board_id)
    if not board and interaction.channel_id:
        board = await asyncio.to_thread(forum_core.get_board_by_channel, guild.id, interaction.channel_id)
    if not board:
        await interaction.followup.send("❌ 연결된 스레드 포럼 게시판을 찾을 수 없습니다.", ephemeral=True)
        return
    _ok, msg = await publish_or_refresh_board_panel(guild, board["id"], reposition=False)
    await interaction.followup.send(msg, ephemeral=True)


async def _handle_board_manage_click(interaction: discord.Interaction, board_id: str) -> None:
    guild = interaction.guild
    if not guild:
        return
    if not _is_guild_admin(interaction.user, interaction.client):
        await core.safe_send_response(interaction, "❌ 게시판 관리는 **서버 관리자**만 열 수 있습니다.", ephemeral=True)
        return
    await open_forum_studio(interaction, initial_board_id=board_id)


async def _handle_post_upvote_click(interaction: discord.Interaction, thread_id: int) -> None:
    guild = interaction.guild
    if not guild:
        return
    tid = int(thread_id or interaction.channel_id or 0)
    await core.safe_defer(interaction, ephemeral=True)
    ok, added, cnt, updated = await asyncio.to_thread(
        forum_core.toggle_post_upvote, guild.id, tid, interaction.user.id
    )
    if not ok or not updated:
        await interaction.followup.send("❌ 추천할 게시글을 찾을 수 없습니다.", ephemeral=True)
        return
    await sync_post_displays(guild, updated, update_thread_name=False, refresh_board_panel=True)
    await interaction.followup.send(
        f"👍 게시글을 추천했습니다! (현재 추천 **`{cnt}`**)" if added else f"↩️ 추천을 취소했습니다. (현재 추천 **`{cnt}`**)",
        ephemeral=True,
    )


async def _handle_post_solve_click(interaction: discord.Interaction, thread_id: int) -> None:
    guild = interaction.guild
    if not guild:
        return
    tid = int(thread_id or interaction.channel_id or 0)
    await core.safe_defer(interaction, ephemeral=True)
    post = await asyncio.to_thread(forum_core.get_post, guild.id, tid)
    if not post or post.get("status") == "deleted":
        await interaction.followup.send("❌ 게시글 정보를 찾을 수 없습니다.", ephemeral=True)
        return
    board = await asyncio.to_thread(forum_core.get_board, guild.id, post["board_id"])
    is_mod = _is_board_mod(interaction.user, board, interaction.client)
    if not forum_core.can_manage_post(interaction.user.id, post, is_mod=is_mod):
        await interaction.followup.send("❌ 게시글 작성자 또는 포럼 관리자만 상태를 변경할 수 있습니다.", ephemeral=True)
        return
    ok, new_status, updated = await asyncio.to_thread(forum_core.toggle_post_solved, guild.id, tid)
    if not ok or not updated:
        await interaction.followup.send("⚠️ 상태 변경에 실패했습니다.", ephemeral=True)
        return
    await sync_post_displays(guild, updated, board, update_thread_name=True, refresh_board_panel=True)
    await interaction.followup.send(
        "✅ 게시글을 **해결됨** 상태로 표시했습니다." if new_status == "solved" else "🔓 게시글을 다시 **진행 중**으로 열었습니다.",
        ephemeral=True,
    )


async def _handle_post_edit_click(interaction: discord.Interaction, thread_id: int) -> None:
    guild = interaction.guild
    if not guild:
        return
    tid = int(thread_id or interaction.channel_id or 0)
    post = await asyncio.to_thread(forum_core.get_post, guild.id, tid)
    if not post or post.get("status") == "deleted":
        await core.safe_send_response(interaction, "❌ 수정할 게시글 정보를 찾을 수 없습니다.", ephemeral=True)
        return
    board = await asyncio.to_thread(forum_core.get_board, guild.id, post["board_id"])
    is_mod = _is_board_mod(interaction.user, board, interaction.client)
    if not forum_core.can_manage_post(interaction.user.id, post, is_mod=is_mod):
        await core.safe_send_response(interaction, "❌ 게시글 작성자 또는 포럼 관리자만 수정할 수 있습니다.", ephemeral=True)
        return
    await core.safe_send_modal(interaction, ForumEditPostModal(post))


async def _handle_post_tags_click(interaction: discord.Interaction, thread_id: int) -> None:
    guild = interaction.guild
    if not guild:
        return
    tid = int(thread_id or interaction.channel_id or 0)
    await core.safe_defer(interaction, ephemeral=True)
    post = await asyncio.to_thread(forum_core.get_post, guild.id, tid)
    if not post or post.get("status") == "deleted":
        await interaction.followup.send("❌ 게시글 정보를 찾을 수 없습니다.", ephemeral=True)
        return
    board = await asyncio.to_thread(forum_core.get_board, guild.id, post["board_id"])
    if not board or not (board.get("tags") or []):
        await interaction.followup.send("ℹ️ 이 게시판에 등록된 태그가 없습니다.", ephemeral=True)
        return
    is_mod = _is_board_mod(interaction.user, board, interaction.client)
    if not forum_core.can_manage_post(interaction.user.id, post, is_mod=is_mod):
        await interaction.followup.send("❌ 게시글 작성자 또는 포럼 관리자만 태그를 변경할 수 있습니다.", ephemeral=True)
        return
    tv = ForumEditTagsView(post, board, is_mod=is_mod)
    await core.send_v2(
        interaction.followup,
        "🏷️ 이 게시글에 적용할 태그를 선택해 주세요.",
        view=tv,
        ephemeral=True,
        wait=True,
    )


async def _handle_post_more_click(interaction: discord.Interaction, thread_id: int) -> None:
    guild = interaction.guild
    if not guild:
        return
    tid = int(thread_id or interaction.channel_id or 0)
    await core.safe_defer(interaction, ephemeral=True)
    post = await asyncio.to_thread(forum_core.get_post, guild.id, tid)
    if not post or post.get("status") == "deleted":
        await interaction.followup.send("❌ 게시글 정보를 찾을 수 없습니다.", ephemeral=True)
        return
    board = await asyncio.to_thread(forum_core.get_board, guild.id, post["board_id"])
    if not board:
        await interaction.followup.send("❌ 게시판 정보를 찾을 수 없습니다.", ephemeral=True)
        return
    is_mod = _is_board_mod(interaction.user, board, interaction.client)
    if not forum_core.can_manage_post(interaction.user.id, post, is_mod=is_mod):
        await interaction.followup.send("❌ 게시글 작성자 또는 포럼 관리자만 관리 메뉴를 열 수 있습니다.", ephemeral=True)
        return
    mv = ForumPostMoreView(post, board, is_mod=is_mod)
    await core.send_v2(
        interaction.followup,
        f"⚙️ **#{post.get('post_no', 1)} {post.get('title', '')}** 관리 메뉴",
        view=mv,
        ephemeral=True,
        wait=True,
    )


async def handle_forum_persistent_component(interaction: discord.Interaction, custom_id: str) -> bool:
    """봇 재시작/재배포 후에도 영구 포럼 패널·게시글 버튼을 즉시 복구 실행하는 폴백 핸들러입니다."""
    cid = str(custom_id or "").strip()
    if cid.startswith("norosi:ForumBoardPanelV2View:"):
        parts = cid.split(":", 3)
        action = parts[2] if len(parts) >= 3 else ""
        bid = parts[3] if len(parts) >= 4 else forum_core.DEFAULT_BOARD_ID
        if action == "create":
            await _handle_board_create_click(interaction, bid)
            return True
        if action == "browse":
            await _handle_board_browse_click(interaction, bid)
            return True
        if action == "refresh":
            await _handle_board_refresh_click(interaction, bid)
            return True
        if action == "manage":
            await _handle_board_manage_click(interaction, bid)
            return True
        return False

    if cid.startswith("norosi:ForumPostControlV2View:"):
        parts = cid.split(":", 3)
        action = parts[2] if len(parts) >= 3 else ""
        tid_raw = parts[3] if len(parts) >= 4 else "0"
        tid = int(tid_raw) if tid_raw.isdigit() else int(interaction.channel_id or 0)
        if action == "upvote":
            await _handle_post_upvote_click(interaction, tid)
            return True
        if action == "solve":
            await _handle_post_solve_click(interaction, tid)
            return True
        if action == "edit":
            await _handle_post_edit_click(interaction, tid)
            return True
        if action == "tags":
            await _handle_post_tags_click(interaction, tid)
            return True
        if action == "more":
            await _handle_post_more_click(interaction, tid)
            return True
        return False

    return False


async def open_forum_studio(interaction: discord.Interaction, *, initial_board_id: Optional[str] = None) -> None:
    """/설정 대시보드 및 관리 버튼에서 호출하는 스레드 포럼 통합 스튜디오 진입점입니다."""
    guild = interaction.guild
    if not guild:
        await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
        return
    if not _is_guild_admin(interaction.user, interaction.client):
        await core.safe_send_response(interaction, "❌ **서버 관리자** 권한이 필요합니다.", ephemeral=True)
        return
    if not interaction.response.is_done():
        await core.safe_defer(interaction, ephemeral=True)
    studio = ForumBoardStudioView(guild, initial_board_id=initial_board_id)
    msg = await core.send_v2(interaction.followup, embed=studio.build_embed(), view=studio, ephemeral=True, wait=True)
    studio.message = msg


# ==============================================================================
# 7. ForumCog (리스너 + 프리픽스 명령어)
# ==============================================================================

class ForumQuickWriteView(core.SafeView):
    _v2_hero_cta = ("btn_open_write_modal",)
    _v2_overflow_mode = "none"

    def __init__(self, board_id: str = "", board_name: str = "포럼"):
        super().__init__(timeout=120)
        self.board_id = str(board_id or "")
        self.board_name = str(board_name or "포럼")

    @discord.ui.button(label="📝 새 게시글 작성", style=discord.ButtonStyle.primary, row=0)
    async def btn_open_write_modal(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _handle_board_create_click(interaction, self.board_id)

    @discord.ui.button(label="📋 글 목록 · 검색", style=discord.ButtonStyle.secondary, row=0)
    async def btn_open_browser(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _handle_board_browse_click(interaction, self.board_id)


class ForumCog(commands.Cog):
    """스레드 기반 포럼 게시판 Cog"""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(name="포럼", aliases=["스레드포럼", "forum"])
    async def prefix_forum_cmd(self, ctx: commands.Context):
        if not ctx.guild:
            await core.send_v2(ctx, content="❌ 서버 채널에서만 사용할 수 있습니다.")
            return
        board = await asyncio.to_thread(forum_core.get_board_by_channel, ctx.guild.id, ctx.channel.id)
        if board:
            bv = ForumPostBrowserView(ctx.guild, board)
            msg = await core.send_v2(ctx, embed=bv.build_embed(), view=bv)
            bv.message = msg
            return
        if _is_guild_admin(ctx.author, self.bot):
            studio = ForumBoardStudioView(ctx.guild)
            msg = await core.send_v2(ctx, embed=studio.build_embed(), view=studio)
            studio.message = msg
            return
        boards = await asyncio.to_thread(forum_core.list_boards, ctx.guild.id)
        if not boards:
            await core.send_v2(ctx, content="ℹ️ 이 서버에는 아직 개설된 스레드 포럼 게시판이 없습니다. 관리자가 `/설정`에서 설치할 수 있습니다.")
            return
        lines = [f"• **{b['name']}** — <#{b['channel_id']}>" for b in boards if b.get("channel_id")]
        embed = discord.Embed(
            title="💬 서버 스레드 포럼 목록",
            description="\n".join(lines) or "개설된 포럼이 없습니다.",
            color=discord.Color.blurple(),
        )
        await core.send_v2(ctx, embed=embed)

    @commands.command(name="포럼글쓰기", aliases=["글쓰기"])
    async def prefix_forum_write_cmd(self, ctx: commands.Context):
        if not ctx.guild:
            return
        board = await asyncio.to_thread(forum_core.get_board_by_channel, ctx.guild.id, ctx.channel.id)
        if not board:
            await core.send_v2(ctx, content="ℹ️ 이 채널은 스레드 포럼 게시판으로 설정되어 있지 않습니다.", delete_after=8)
            return
        v = ForumQuickWriteView(board["id"], board["name"])
        await core.send_v2(ctx, content=f"💬 **{board['name']}** — 아래 버튼을 눌러 새 게시글을 작성하세요.", view=v)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.guild is None or getattr(message.author, "bot", False) or getattr(message, "webhook_id", None):
            return
        ch = message.channel
        # 1. 등록된 포럼 스레드 내부 댓글 수 및 최근 활동 갱신
        if isinstance(ch, discord.Thread):
            post = forum_core.get_post(message.guild.id, ch.id)
            if post and post.get("status") != "deleted":
                await asyncio.to_thread(forum_core.record_thread_reply, message.guild.id, ch.id)
            return

        # 2. 부모 채널에서 포럼 전용 모드(forum_only_mode) 활성 시 일반 채팅 안내 후 정리
        if isinstance(ch, discord.TextChannel):
            # 스레드 생성 시스템 메시지는 건드리지 않음
            if getattr(message, "type", discord.MessageType.default) not in (
                discord.MessageType.default,
                discord.MessageType.reply,
            ):
                return
            board = forum_core.get_board_by_channel(message.guild.id, ch.id)
            if not board or not board.get("forum_only_mode"):
                return
            if _is_board_mod(message.author, board, self.bot):
                return
            # !포럼 / !포럼글쓰기 명령어는 허용
            content_stripped = (message.content or "").strip()
            if content_stripped.startswith(("!포럼", "!스레드포럼", "!글쓰기", "!forum")):
                return
            try:
                await message.delete()
            except Exception:
                return
            now = time.monotonic()
            if now - _FORUM_ONLY_NOTICE_TS.get(ch.id, 0.0) >= 8.0:
                _FORUM_ONLY_NOTICE_TS[ch.id] = now
                try:
                    await ch.send(
                        f"💬 {message.author.mention} 이 채널은 **스레드 포럼 전용**입니다. 하단 패널의 **`{board.get('button_label', forum_core.DEFAULT_BUTTON_LABEL)}`** 버튼을 눌러 게시글을 작성해 주세요!",
                        delete_after=6,
                        allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False),
                    )
                except Exception:
                    pass

    @commands.Cog.listener()
    async def on_thread_update(self, before: discord.Thread, after: discord.Thread):
        if after.guild is None:
            return
        post = forum_core.get_post(after.guild.id, after.id)
        if not post or post.get("status") == "deleted":
            return
        changed: Dict[str, Any] = {}
        if bool(post.get("locked")) != bool(after.locked):
            changed["locked"] = bool(after.locked)
        if bool(post.get("archived")) != bool(after.archived):
            changed["archived"] = bool(after.archived)
        if changed:
            updated = await asyncio.to_thread(forum_core.update_post, after.guild.id, after.id, **changed)
            if updated:
                try:
                    await sync_post_displays(after.guild, updated, update_thread_name=False, refresh_board_panel=True)
                except Exception:
                    pass

    @commands.Cog.listener()
    async def on_raw_thread_delete(self, payload: discord.RawThreadDeleteEvent):
        gid = getattr(payload, "guild_id", None)
        tid = getattr(payload, "thread_id", None)
        if not gid or not tid:
            return
        post = forum_core.get_post(gid, tid)
        if not post or post.get("status") == "deleted":
            return
        await asyncio.to_thread(forum_core.delete_post_record, gid, tid)
        guild = self.bot.get_guild(int(gid))
        if guild is not None:
            try:
                await publish_or_refresh_board_panel(guild, post["board_id"], reposition=False)
            except Exception:
                pass


async def setup(bot: commands.Bot):
    await bot.add_cog(ForumCog(bot))
