"""
version_info.py — norosi 봇 GitHub 커밋 기준 버전 변경 기록 (봇 주인 전용 `!버전` 열람용)

새 업데이트 커밋을 올릴 때마다 VERSION_HISTORY 맨 앞에 항목을 추가해 무엇이 추가·수정·보안 강화되었는지 기록합니다.
각 항목의 `commit` 필드가 비어 있거나 "HEAD"이면 런타임에 실제 Git 커밋 해시를 자동으로 매칭합니다.
"""

from __future__ import annotations
from typing import Any

VERSION_HISTORY: list[dict[str, Any]] = [
    {
        "commit": "HEAD",
        "date": "2026-12-28",
        "title": "전 영역 보안·안정성·Components V2·감사로그·게임/음악·웹·배포 일괄 개선",
        "user_notes": {
            "fixed": [
                "프로세카 `/카드교환`·`/내프로필`·마이세카이 드롭다운 조회 오류 및 프로필카드 타인 전환 오류를 수정했어요.",
                "감사로그·채팅 아카이브 카테고리 제외, 모바일 잘림, 스레드 고정메시지 유실, 티켓 접수 시 첨부 소실, 일괄 역할 진행률 덮어쓰기 오류를 해결했어요.",
                "봇 재시작 후 버튼/탭 상태 복원, 24/7 음악 오너 잠금 우회, 낚시·원신·스타레일 재화 악용 및 투두 잔디 초기화 문제를 바로잡았어요.",
            ],
            "improved": [
                "봇 주인 웹 대시보드 보안(로컬 외 토큰 필수·경로 비노출·레이트 리밋)과 모바일 스티키 헤더·접근성·오프라인 폴링 제어를 강화했어요.",
                "이벤트루프 블로킹(동기 HTTP/DB 조회)을 백그라운드 스레드로 분리하고, 핫리로드·메모리 캐시·DB 병합 안정성을 전반적으로 높였어요.",
                "도움말·대시보드 검색 동의어·모바일 버튼 배치를 다듬고 약관/개인정보처리방침을 채팅 아카이브 기능에 맞게 최신화했어요.",
            ],
        },
        "security": [
            "bot.py/core.py: 오너 웹 대시보드 비로컬 무인증 차단(403), 스냅샷 절대경로 제거, GitHub URL/SSRF(CGNAT) 검증 강화, chat_archive.sqlite3 0600 권한 및 LIKE 이스케이프",
            "deploy/fix_ssh_key.sh & setup_deploy_key.sh: sudoers journalctl NOEXEC + visudo 검증 적용, GitHub Deploy Key / Actions SSH 키 경로 분리",
        ],
        "fixed": [
            "core.py/bot.py: send_webhook_v2 V1 폴백 clear_v2_payload, flatten_v2_action_rows type 25·ButtonStyle 복원, reconstruct_compat_embed_from_v2 필드 중복 제거, Modal Color Picker 기본값 우선순위, _merge_local_and_remote 9개 키 누락 보완, 핫리로드 안정화",
            "cogs/logger.py/roles.py/tickets.py/stats.py/dashboard.py/help.py: 카테고리 제외·아카이브 누락·감사로그 블록인용·일괄역할 진행률·티켓 첨부 보존·음성 XP 방어·권한 일치",
            "cogs/gacha.py/genshin.py/hsr.py/economy.py/fishing.py/life.py/routine.py/other_life.py/community.py/dday.py/music.py/emoji_upscale.py: DB 키 오타·재화 복사·웹훅 충돌·24/7 잠금·FFmpeg 누수·동기 블로킹 일괄 수정",
        ],
        "improved": [
            "web/index.html/styles.css/app.js & preview_server.cjs: 모바일 overflow-x: clip, 스냅샷 파일명 표시, 401 폴링 중지/로그아웃/접근성 보강",
            "docs/PRIVACY_POLICY.md, docs/TERMS_OF_SERVICE.md, README.md: 채팅 아카이브 고지 및 최신 기능·구성 반영",
        ],
    },
    {
        "commit": "5fc3442",
        "date": "2026-12-23",
        "title": "모바일·태블릿 반응형 웹 인터페이스 개선 및 봇 주인 웹 대시보드 UI 추가",
        "user_notes": {
            "added": [
                "모바일·태블릿·데스크톱 모두에서 깔끔하게 작동하는 **봇 주인 전용 웹 대시보드**(`/dashboard`)를 새롭게 추가했어요.",
                "**실시간 봇 상태**(연결 상태·게이트웨이 핑·연속 가동 시간·음성 연결·모듈 로드·점검 모드·최신 스냅샷), **명령어 사용량 분석**(최근 7일 호출/활성 유저 추이 차트·인기 명령어 TOP 10 필터·통합 가챠/경제 지표), **서버 참여 현황**(검색·정렬·페이지네이션·ID 원클릭 복사), **오류 로그 및 엔드포인트**를 한 화면에서 바로 확인할 수 있어요.",
                "`OWNER_DASHBOARD_TOKEN` 환경변수가 설정된 환경에서는 Bearer/헤더 토큰 인증으로 안전하게 보호되며, 브라우저 세션 단위로 인증 상태를 유지해요.",
            ],
            "improved": [
                "태블릿·모바일 환경에서 사이드바가 부드러운 슬라이드 드로어로 전환되고, 서버 표가 터치 친화적인 카드 목록으로 자동 재배치되며, 모든 입력·버튼 터치 영역을 44px 이상으로 넉넉하게 맞췄어요.",
                "라이트/다크 테마 전환과 자동 갱신 주기 설정(15초/30초/1분/수동)을 지원하고, `Emote CDN` 안내 페이지(`/cdn`)도 모바일·태블릿 반응형 레이아웃으로 함께 다듬었어요.",
                "기존 헬스체크 프로브는 텍스트 응답을 그대로 유지하고, 브라우저 접속 시에만 웹 대시보드를 바로 표시하도록 호환성을 지켰어요.",
            ],
        },
        "added": [
            "core.py: build_owner_web_dashboard_payload() 추가(7일 시계열·인기 명령어·서버 전체 참여 현황·실시간 런타임 상태·오류 마스킹) 및 redact_secrets() OWNER_DASHBOARD_TOKEN 마스킹 추가",
            "bot.py: /dashboard, /assets/web/{filename}(화이트리스트), /api/owner/dashboard(hmac.compare_digest 토큰 인증) 라우트 추가 및 handle_health_check Accept 협상 지원",
            "web/index.html / web/styles.css / web/app.js: Vanilla HTML/CSS/JS 기반 반응형(<=1023px 드로어, <=639px 카드 리플로우) 봇 주인 대시보드 UI 구현(XSS 방어 DOM API 사용)",
            "tests/test_core_invariants.py: test_owner_web_dashboard_api_auth_and_responsive_assets 회귀 테스트 추가",
        ],
        "improved": [
            "preview_server.cjs: 웹 대시보드 정적 자산 및 /api/owner/dashboard 프리뷰 엔드포인트 제공",
            "cogs/emoji_upscale.py: EMOTE_CDN_INDEX_HTML 모바일·태블릿 반응형 스타일 개선 및 /dashboard 이동 링크 추가",
        ],
    },
    {
        "commit": "8e6d995",
        "date": "2026-12-23",
        "title": "전 패널·메시지 100% Discord Components V2 전면 전환 및 인라인 UX 업그레이드",
        "user_notes": {
            "added": [
                "기존에 구형 임베드로 표시되던 **모든 인터랙티브 패널과 안내 카드**(전체 192개 뷰·470여 전송/수정 지점)를 **Discord Components V2** 컨테이너 레이아웃으로 100% 전환했어요.",
                "**파티 모집(`/모집`)** 카드 상단에 **`🖐️ 파티 참가`** 버튼을, **서버 생일 게시판** 상단에 **`🎂 내 생일 등록`** 버튼을 본문 바로 옆 인라인 **`Section` 버튼**으로 배치해 한눈에 찾고 바로 누를 수 있어요.",
            ],
            "improved": [
                "모든 카드에 `Container`·`Section`·`Thumbnail`·`MediaGallery`·`File`·`Separator`가 일관되게 적용되고, 40개 컴포넌트·3,900자 한도를 자동으로 축약·보호해 모바일과 PC 모두에서 깨짐 없이 깔끔하게 표시돼요.",
                "봇 재시작이나 업데이트 뒤에도 기존 V1 메시지와 새 V2 메시지 모두에서 페이지·필터·탭 상태가 자동 복원되며, `무로시` 감사 로그·고정 메시지 웹훅은 기존대로 안정적으로 분리 전송돼요.",
                "구형 메시지를 V2로 수정할 때 이전 임베드/본문을 자동 정리하고, 최신 디스코드 `components_v2` 플래그 규격을 정확히 준수하도록 다듬었어요.",
            ],
        },
        "added": [
            "core.py: is_v2_message(), _is_valid_v2_media_url(), _count_v2_components(), _compact_v2_components(), build_v2_components_from_payload(), _V2EmbedCardView, build_v2_layout_from_embeds(), build_v2_send_kwargs(), build_v2_edit_kwargs(), send_v2(), edit_v2()",
            "core.py: SafeView.bind_v2_payload()/clear_v2_payload()/has_components_v2()/V2 to_components(), reconstruct_compat_embed_from_v2(), flatten_v2_action_rows(), _V2CompatMessageProxy, _V2CompatInteractionProxy, wrap_v2_compat_interaction()",
            "cogs/stats.py / cogs/dday.py: RecruitLobbyView·PostedBirthdayBoardView _build_v2_custom_components()로 핵심 CTA 버튼 Section+Button 액세서리 승격",
        ],
        "improved": [
            "bot.py 및 18개 Cog 전체: 비-웹훅 embed 전송/수정 470곳(및 생일 전광판 dict 언패킹 갱신 2곳) core.send_v2()/core.edit_v2()/core.safe_edit_response()/core.build_v2_send_kwargs() 전환",
            "core.py: safe_send_response/safe_edit_response 기본 V2 직렬화, 재사용 SafeView 페이로드 재바인딩 우선순위 보정, AsyncMock callable 분기 보정, reconstruct_safe_view/_auto_restore_view_state V2 호환 프록시 연결",
            "cogs/tickets.py: flags.components_v2 기준 core.is_v2_message() 통일",
            "tests/test_core_invariants.py: 기존 V1 embed 단언 9건 V2 규격 갱신 + 40-컴포넌트/3900자 스트레스 테스트·전 SafeView(150+종) V2 직렬화·V2 상태 복원·V1→V2 수정 전환·인라인 Section+Button UX 회귀 테스트 추가",
        ],
    },
    {
        "commit": "f54e58e",
        "date": "2026-12-23",
        "title": "전 기능 Discord 최신 컴포넌트(Components V2 · 신형 모달 91종) 전면 최신화",
        "user_notes": {
            "added": [
                "**1:1 문의 티켓(패널·접수 환영·종료 대화록)**, **반응 역할 패널**, **공지사항**, **건의 접수 영수증** 전반에 **Components V2**(`Container`·`Section`·`Thumbnail`·`MediaGallery`·`File`·`Separator`) 레이아웃을 적용했어요.",
                "봇의 모든 입력 모달 **91종 전체**를 신형 모달(`Label` 규격)로 전환했고, 그중 핵심 모달 **39종**은 드롭다운 `Select`·유저/역할/채널 선택기·`RadioGroup`·`Checkbox`·`CheckboxGroup`·`FileUpload` 등 네이티브 위젯으로 전면 재설계했어요.",
                "티켓 문의·건의 작성·공지 편집·봇 배너 변경에서 **파일·이미지 직접 업로드**, 감사 로그 설정에서 **7대 카테고리 체크박스 일괄 선택**, 반응 역할·티켓 멤버·블랙리스트·재화 조정에서 **유저/역할/채널 선택기**, 낚시 대회·카드 강화·반복 할 일·플레이리스트·하드코어 스터디에서 **라디오·드롭다운·체크박스 선택**을 한 창에서 바로 쓸 수 있어요.",
            ],
            "improved": [
                "기존에 이미 구형 방식으로 게시된 티켓 패널·종료 메시지·반응 역할 패널도 그대로 호환되며, 티켓 버튼 이름 수정 시 기존/신형 형식을 자동 감지해 안전하게 갱신해요.",
                "티켓 종료 요약 카드에 `.txt` 대화록이 인라인 파일 컴포넌트로 바로 표시되고, 공지 배너 이미지와 건의 첨부 이미지도 깔끔한 미디어 갤러리로 보여줘요.",
                "신형 모달로 전환되면서 모든 입력창이 구형 행 묶음 대신 최신 `Label` 구조로 통일돼 모바일과 PC 모두에서 가독성과 조작 편의성이 좋아졌어요.",
            ],
        },
        "added": [
            "core.py: is_layout_view(), SafeLayoutView(discord.ui.LayoutView), extract_message_text(), build_v2_layout_from_embed() 추가, SafeModal.to_components() 구형 ActionRow→Label 자동 승격 및 V2 send/edit/복구 호환",
            "cogs/tickets.py: TicketPanelV2View, TicketWelcomeV2View, TicketCloseSummaryV2View(인라인 File) 추가 및 ticket_close_cmd 연동(기존 V1 뷰·custom_id 호환 유지)",
            "cogs/roles.py: ReactionRolePanelV2View 추가 및 빌더·빠른버튼·슬래시 발행 4곳 V2 전환",
            "cogs/logger.py: AnnouncementV2View(MediaGallery) 추가 및 공지 미리보기 발송 연동",
            "cogs/stats.py: SuggestionResultV2View 추가 및 SuggestionSubmitModal FileUpload 연동",
            "scripts/ci_check.py: Label(text/description) 및 RadioGroupOption/CheckboxGroupOption 길이 AST 검사 추가",
            "tests/test_core_invariants.py: test_discord_components_v2_and_modern_modals 전수 직렬화(39종 시맨틱 모달 + V2 뷰 6종 + 헬퍼 + 자동 승격 + on_submit 6종) 회귀 테스트 확장",
        ],
        "improved": [
            "bot.py: handle_persistent_button_fallback walk_children() 순회 지원, OwnerCurrencyAdjustModal(UserSelect)·OwnerGuildManageModal(Select) 전환",
            "cogs/tickets.py: TicketCreateModal(Select+FileUpload)·TicketMemberModal(UserSelect)·TicketButtonLabelModal(TextDisplay+Label) 전환",
            "cogs/dashboard.py: DashboardMessagePurgeModal·DashboardTicketCustomPanelModal·DashboardTicketMemberModal·BotBannerModal·DashboardDDayAddModal·OwnerBlacklistModal·DashboardHardcoreStudyModal·DashboardInactiveAuditModal·DashboardMorningMusicPrefsModal·DashboardSekaiOwnerPickupModal·CardEnhanceQuickModal 전환",
            "cogs/dday.py: DDayQuickAddModal·BirthdayRegisterModal·ReminderAddModal·RecurringTodoAddModal·SecretDDayAddModal·PartnerDDayAddModal 전환",
            "cogs/stats.py: RecruitModal·RecruitEditModal·SuggestionSubmitModal·SupporterHallOfFameModal·WordChainCustomSetupModal·RouletteCustomSetupModal 전환",
            "cogs/roles.py: ReactionRolePanelModal·AddRoleMappingModal·QuickRoleButtonModal·AttachExistingMessageModal 전환",
            "cogs/logger.py / cogs/music.py / cogs/fishing.py / cogs/community.py: ServerLogConfigModal·AnnouncementEditModal·PlaylistCreateEditModal·PlaylistAddTrackModal·PlaylistImportUrlModal·FishingTournamentStartModal·StickyConfigModal 전환",
        ],
    },
    {
        "commit": "3600747",
        "date": "2026-12-22",
        "title": "출석체크 일부 카드 일러스트 오류 해결",
        "user_notes": {
            "fixed": [
                "출석체크 시 일부 카드에서 **일러스트가 깨지거나 보이지 않던 문제**를 해결했어요 (특훈 전 이미지가 없는 특별·극장판 카드 등은 자동으로 특훈 후 일러스트로 대체 표시).",
                "기본 폴백 카드 경로에 존재하지 않는 에셋 번호가 들어가던 문제를 캐릭터별 실제 카드 기준으로 바로잡고, `kr`/`en`/`tc`/`member_small` 경로 폴백과 응답 시간 상한을 추가했어요.",
                "첫 카드 이미지 불러오기에 실패하면 같은 캐릭터의 다른 카드로 자동 재시도하고, 모든 시도가 실패하면 깨진 이미지 링크를 붙이지 않도록 개선했어요.",
            ],
            "improved": [
                "기존과 동일하게 특훈 전 일러스트가 있는 카드는 **특훈 전**을 기본으로 보여주고, 비교 이미지 생성 시에는 특훈 전·후가 중복되지 않도록 엄격 모드로 분리했어요.",
            ],
        },
        "fixed": [
            "core.py: _FALLBACK_CHAR_ASSET_NOS 및 _get_fallback_card_asset_name() 추가(26명 실존 초기 assetbundleName 반영), build_fallback_proseka_cards() 및 _resolve_card_asset_name() 교체",
            "core.py: fetch_proseka_card_image_bytes() auto/normal 모드 특훈 후 폴백·auto_normal 캐시 분리·다중 CDN(kr _rip/member_small/en/tc) 2패스 우선순위·8초 예산 적용, get_verified_proseka_card_image_url() 추가 및 get_proseka_card_image_url() 연동, build_dual_proseka_card_image_bytes() strict 모드 적용, get_random_proseka_quote() 빈 카드 폴백",
            "cogs/dday.py: _build_attendance_card_candidates() 추가 및 execute_and_build_attendance_response() 동일 캐릭터 최대 3장 재시도·미검증 깨진 CDN URL 부착 차단",
            "tests/test_core_invariants.py: test_attendance_card_illustration_fallback_and_retry 회귀 테스트 추가",
        ],
    },
    {
        "commit": "71a9f0c",
        "date": "2026-12-22",
        "title": "자동 고정 메시지 전용 웹훅 '무로시' 전송 전환",
        "user_notes": {
            "added": [
                "**자동 고정 메시지**도 서버 감사 로그와 동일하게 전용 웹훅 **무로시** 명의로 분리 전송되도록 바꿨어요 (무로시 256px 프로필 사진 네이티브 업로드 적용 · 채팅 목록과 프로필 창 모두 동일 표시).",
            ],
            "improved": [
                "같은 채널의 **무로시** 감사 로그 웹훅이 이미 있으면 자동으로 재사용하고, 색상·임베드 변경이나 기존 고정 메시지 삭제도 웹훅을 우선 사용해 깔끔하게 처리해요.",
                "`/설정` 자동 고정메시지 패널, 서버 권한 진단, 도움말에서 **무로시** 전용 웹훅 전송 상태와 `웹훅 관리` 권한 필요 안내를 바로 확인할 수 있어요.",
            ],
            "fixed": [
                "`웹훅 관리` 권한이 없거나 전송에 실패할 때 **봇 기본 계정으로 대체 전송하지 않고**, 자동 갱신 시 채널당 **1회 권한 안내 임베드**만 표시하며 기존 고정 메시지는 안전하게 유지해요.",
            ],
        },
        "added": [
            "cogs/community.py: STICKY_WEBHOOK_NAME('무로시'), 웹훅 캐시/락/권한안내/아바타 캐시, _clean_sticky_webhook_avatar_url(), _resolve_sticky_bot_avatar_asset(), _fetch_sticky_bot_avatar_bytes(), _can_use_sticky_webhook(), _get_or_create_sticky_webhook(), _send_sticky_via_webhook(), _edit_sticky_message(), _delete_sticky_message(), on_webhooks_update 리스너",
            "tests/test_core_invariants.py: test_sticky_message_murosi_webhook_delivery_edit_delete_and_perm_notice 회귀 테스트 추가",
        ],
        "fixed": [
            "cogs/community.py: _build_sticky_payload(for_edit=True) Universal embeds payload, StickyConfigModal/sticky_set_cmd 선전송 후 기존 메시지 삭제, _execute_sticky_repost 웹훅 전용 전송·1회 권한 안내, StickyDetailConfigView 상태 표시·웹훅 수정/삭제, cog_unload 및 on_guild_channel_delete 캐시 정리",
            "cogs/dashboard.py / cogs/help.py / README.md: 자동 고정메시지 헬스체크 need_webhooks=True 전환 및 무로시 전용 웹훅·웹훅 관리 권한 안내 반영",
        ],
    },
    {
        "commit": "f9031f6",
        "date": "2026-12-21",
        "title": "문의 티켓 버튼 이름 설정 · 랭크 순위표 가독성 개편 · 전방위 안정성·보안 개선",
        "user_notes": {
            "added": [
                "**1:1 문의 티켓** 설정과 패널 생성에서 **티켓 열기 버튼 이름**을 자유롭게 바꿀 수 있어요 (`/티켓 설정`, `/티켓 패널생성`, `/설정` ➔ **1:1 문의티켓 설정** ➔ `✏️ 버튼이름`).",
                "버튼 이름을 바꾸면 이미 설치된 문의 패널 버튼에도 **실시간으로 반영**돼요.",
            ],
            "improved": [
                "**채팅·음성 활동 랭크 순위표**(`/랭크`) 가독성을 크게 높였어요: `🏅 TOP 3` 시상대 구획, `04`번 이하 정렬된 목록, 특수문자 이스케이프, 상위 백분율 표시, 최고 레벨(`Lv.999`) 전용 문구를 적용했어요.",
                "`/설정` 홈 빠른 이동 드롭다운에서 핵심 안내 항목(초대·약관·데이터삭제·후원)이 항상 유지되도록 개선했어요.",
                "도움말과 공식 안내 문서의 핵심 명령어(10종)·세부 기능(78종)·감사 로그 웹훅 권한 안내를 최신 상태로 맞췄어요.",
            ],
            "fixed": [
                "**보안·권한 보호 강화:** 영구 버튼 콜백 권한 검증 실패 시 안전하게 차단하고, DM 환경의 D-Day 관리 우회, 삭제된 반응역할 버튼 실행, 낚시 이중 채집 및 타인 수족관 조작, 타인의 삶 도전과제 타인 조작 등을 막았어요.",
                "**데이터 안정성·동시성 개선:** 로컬 저장 파일 원자적 교체와 종료 시 안전 플러시(`SIGTERM`/`SIGINT` 포함), 가챠·낚시·생활·타인의 삶 스레드 안전 스냅샷 처리, 원신·스타레일 DB 동기화 실패 시 5분 백오프를 적용했어요.",
                "**성능·신뢰성 개선:** 자동 고정 메시지 채팅별 디스크 저장 제거, 일일 루틴·쇼케이스·프로필 카드·타인의 삶 랭킹에서 타인의 공개 화면 덮어쓰기 방지, 일일 통계 날짜 변경 초기화 및 데이터 삭제 시 인메모리 버퍼 정리를 반영했어요.",
            ],
        },
        "added": [
            "ticket_core.py / cogs/tickets.py / cogs/dashboard.py: DEFAULT_TICKET_BUTTON_LABEL, sanitize_ticket_button_label(), panel_message_id/button_label/updated_at, TicketButtonLabelModal 실시간 패널 편집, /티켓 설정·패널생성 버튼이름 옵션",
            "cogs/stats.py: StatsCog.purge_user_buffers(), StatsCog.purge_guild_buffers(), _escape_rank_display_name()",
            "core.py: _DISK_IO_LOCK, _write_json_atomic(), flush_and_wait_persist()",
            "cogs/fishing.py: _REDEEMED_PULL_MSG_IDS 이중 채집 차단 가드",
        ],
        "fixed": [
            "cogs/stats.py / rank_core.py: 순위표 TOP 3·정렬·백분율 개편, Lv.999 MAX 표기, 일일 통계 날짜 리셋, 삭제 뷰 타임아웃 수정, 백업 스레드 오프로딩",
            "core.py / bot.py / deploy/update_bot.sh / .github/workflows/deploy.yml: _RequestsCompat json shadowing/data 지원, 프로세카 인덱스 원자적 교체, SIGTERM/SIGINT 그레이스풀 셧다운, 영구 버튼 fail-closed, 핫리로드 rank_core 추가 및 상태 보존",
            "cogs/dday.py / cogs/roles.py / cogs/music.py / cogs/logger.py / cogs/community.py / cogs/routine.py / cogs/economy.py / cogs/emoji_upscale.py / cogs/dashboard.py: 권한·DM·임베드 길이·락·버퍼·성능 감사 일괄 개선",
            "cogs/fishing.py / fishing_core.py / genshin_core.py / hsr_core.py / cogs/genshin.py / cogs/hsr.py / cogs/gacha.py / cogs/life.py / cogs/other_life.py / other_life_core.py: 게임·가챠 동시성 스냅샷, 동기화 백오프, cross-user 조작 차단, SafeView 더미 유저 생성 방지",
            "cogs/help.py / README.md / docs/PRIVACY_POLICY.md / docs/TERMS_OF_SERVICE.md: 명령어·기능 수·통계 정책·감사 로그 웹훅 안내 최신화",
        ],
    },
    {
        "commit": "21c3057",
        "date": "2026-12-20",
        "title": "감사 로그 웹훅 '무로시' 프로필 사진 채팅 목록 미표시 수정",
        "user_notes": {
            "fixed": [
                "감사 로그 웹훅 **무로시**를 클릭했을 때만 프로필 사진이 보이고 채팅 목록에서는 안 보이던 문제를 해결했어요.",
                "웹훅 자체에 **무로시** PNG 프로필 사진을 업로드한 경우 메시지 전송 시 중복 `avatar_url` 덮어쓰기를 생략해 채팅 목록과 프로필 창 모두에서 동일하게 표시되도록 수정했어요.",
            ],
        },
        "added": [
            "cogs/logger.py: _LOG_WEBHOOK_HAS_UPLOADED_AVATAR 추적 집합 추가 및 _fetch_bot_avatar_bytes() 256px PNG 변환(Asset.replace) 적용",
        ],
        "fixed": [
            "cogs/logger.py: _get_or_create_log_webhook()에서 업로드/기존 아바타 보유 웹훅 ID 기록, _ServerLogChannelDispatcher.send()에서 네이티브 아바타 보유 시 avatar_url 생략(NotFound 재시도 포함) 및 캐시 무효화 정리",
            "tests/test_core_invariants.py: test_logger_webhook_app_delivery_retry_and_fallback PNG replace·avatar_url 생략·업로드 불가 URL 폴백·캐시 해제 검증 보강",
        ],
    },
    {
        "commit": "d4db894",
        "date": "2026-12-20",
        "title": "감사 로그 웹훅 '무로시' 고정·프로필 연동 및 1회 권한 안내 전환",
        "user_notes": {
            "improved": [
                "서버 감사 로그 전용 웹훅 이름과 프로필 사진을 **무로시** 이름과 **무로시(봇) 프로필 사진**으로 고정해 표시되도록 변경했어요.",
                "웹훅 권한이 없거나 전송에 실패할 때 **봇 기본 계정으로 롤백 전송하지 않도록** 차단하고, 해당 채널에 **1회 권한 안내 임베드**만 표시하도록 바꿨어요.",
                "`/설정` 감사 로그 설정 화면과 테스트 발송 결과에서도 **무로시** 전용 웹훅 기준 상태 및 권한 안내를 명확히 보여줘요.",
            ],
        },
        "added": [
            "cogs/logger.py: _LEGACY_LOG_WEBHOOK_NAMES, _LOG_WEBHOOK_PERM_NOTICED_CHANNELS, _LOG_WEBHOOK_AVATAR_BYTES_CACHE, _clean_log_webhook_avatar_url(), _resolve_bot_avatar_asset(), _fetch_bot_avatar_bytes() 추가 및 기존 '서버 감사 로그' 웹훅 자동 업그레이드 지원",
        ],
        "fixed": [
            "cogs/logger.py: SERVER_LOG_WEBHOOK_NAME을 '무로시'로 변경, _ServerLogChannelDispatcher 봇 기본 전송 폴백 제거 및 채널당 1회 권한 안내 임베드 전송(emit_perm_notice 옵션, 성공 시 플래그 초기화), ServerLogHubView 상태·테스트 문구 갱신",
            "tests/test_core_invariants.py: test_logger_webhook_app_delivery_retry_and_fallback 및 test_logger_forced_voice_state_moderator_attribution_and_race_retry 웹훅 전용 검증 보강",
        ],
    },
    {
        "commit": "0200e00",
        "date": "2026-12-20",
        "title": "서버 감사 로그 전용 웹훅 앱 분리 전송 지원",
        "user_notes": {
            "improved": [
                "이모지 업스케일과 동일하게 모든 **서버 감사 로그**가 봇 본계정 대신 채널별 **전용 웹훅 앱** (`서버 감사 로그`) 명의로 분리 전송되도록 개선했어요.",
                "로그 전송 시 봇 이름·아바타 대신 **서버 이름·아이콘**을 사용하며, `/설정` 감사 로그 패널과 테스트 발송 결과에서 웹훅 분리 전송 여부와 권한 안내를 바로 확인할 수 있어요.",
                "웹훅이 삭제되거나 권한이 없는 경우에도 자동으로 재생성·폴백하여 감사 로그 누락을 방지해요.",
            ],
        },
        "added": [
            "cogs/logger.py: SERVER_LOG_WEBHOOK_NAME, _sanitize_log_webhook_username(), build_server_log_webhook_identity(), _resolve_webhook_target_channel(), _can_use_log_webhook(), _reset_send_files(), _get_or_create_log_webhook() 및 on_webhooks_update·cog_unload 캐시 정리 추가",
            "tests/test_core_invariants.py: test_logger_webhook_app_delivery_retry_and_fallback 회귀 테스트 추가",
        ],
        "fixed": [
            "cogs/logger.py: _ServerLogChannelDispatcher 웹훅 우선 전송(content=None 미전달, NotFound 시 재생성·파일 rewind 재시도, 실패·권한부족 시 채널 폴백) 및 ServerLogHubView 전송 방식 표시·테스트 결과 분기 연동",
        ],
    },
    {
        "commit": "5c65fea",
        "date": "2026-12-19",
        "title": "채널 메시지 청소 최대 개수 1,000개로 확장",
        "user_notes": {
            "improved": [
                "`/메시지삭제` 및 `/설정` 메시지 청소에서 한 번에 검사·삭제할 수 있는 메시지 수를 **최대 100개에서 1,000개**로 늘렸어요.",
            ],
        },
        "fixed": [
            "cogs/logger.py: purge_messages_cmd 개수 Range 1~1000, cogs/dashboard.py: DashboardMessagePurgeModal 1~1000 검증, cogs/help.py 안내 문구 갱신",
        ],
    },
    {
        "commit": "8c0f955",
        "date": "2026-12-17",
        "title": "게시 생일 전광판·지속 버튼 핫리로드 중복 응답(40060) 오류 해결",
        "user_notes": {
            "fixed": [
                "`!업데이트` 실시간 반영 이후 게시된 **생일 전광판**에서 **`내 생일 등록`** 버튼을 누를 때 모달 응답이 두 번 전송되며 `40060 (Interaction has already been acknowledged)` 오류가 나던 현상을 해결했어요.",
                "모듈 리로드 후 전역 지속 뷰(`PostedBirthdayBoardView`)와 메시지별 뷰를 최신 버전으로 즉시 교체하고, 이미 응답이 시작된 버튼 클릭에 대한 이중 콜백 실행 차단 가드를 보강했어요.",
            ],
        },
        "added": [
            "bot.py: NorosiBot.refresh_views_after_reload() 추가 및 모든 reload_extension 경로(!업데이트·콘솔 reload·리로드 버튼·!sync 리로드) 연동",
            "tests/test_core_invariants.py: test_persistent_view_hot_reload_refresh_and_no_double_ack_40060 회귀 테스트 추가",
        ],
        "fixed": [
            "bot.py: is_component_handled_by_view_store() 구버전 View 정리 시 이중 디스패치(40060) 차단을 위해 True 반환, on_interaction() 동기 검사 우선 실행, handle_persistent_button_fallback() is_done() 가드 및 40060 무음 처리",
            "cogs/dday.py: PostedBirthdayBoardView.register_my_bday_btn 모달 전송 직전 interaction.response.is_done() 방어 가드 추가",
        ],
    },
    {
        "commit": "8204f03",
        "date": "2026-12-17",
        "title": "서버 감사 로그 음성 강제 조치 실행 관리자 추적 및 정확도 강화",
        "user_notes": {
            "improved": [
                "서버 감사 로그에서 **서버 강제 마이크 음소거**, **강제 헤드셋 음소거**, **스테이지 발언권 강제 전환**, **음성 채널 이동·연결 끊기**가 발생했을 때 조치를 실행한 **관리자 정보와 사유**를 훨씬 정확하게 함께 표시하도록 개선했어요.",
                "채널 이동과 동시에 강제 음소거가 적용되거나 디스코드 감사 로그 전달이 잠시 지연되는 상황에서도 실행 관리자가 누락되거나 다른 관리자로 잘못 표시되지 않도록 보강했어요.",
            ],
            "fixed": [
                "감사 로그에 실행자·대상 정보가 캐시되지 않았을 때 시스템으로 오표기되거나, 최근 내역을 재사용해 다른 관리자가 표시되던 문제를 해결했어요.",
            ],
        },
        "added": [
            "cogs/logger.py: _recent_audit_entries·_consumed_audit_entry_ids·_audit_entry_events 기반 게이트웨이 감사 로그 상관 캐시 및 _extract_audit_after_map·_record_recent_audit_entry·_consume_audit_entry·_format_audit_actor·_audit_entry_matches 헬퍼 추가",
            "tests/test_core_invariants.py: test_logger_forced_voice_state_moderator_attribution_and_race_retry 회귀 테스트 추가",
        ],
        "fixed": [
            "cogs/logger.py: on_voice_state_update에서 채널 이동 동시 강제 음소거, 스테이지 suppress, 권한 안내 및 지연 재시도 대기·소비를 적용하고 on_audit_log_entry_create·on_member_update·format_audit_log_diff 실행자/타임아웃 식별 정밀화",
        ],
    },
    {
        "commit": "95a4740",
        "date": "2026-12-15",
        "title": "서버별 생일 분리·전광판 테마/GIF 배너·영구 버튼 및 모바일 버튼 UX 다듬기",
        "user_notes": {
            "added": [
                "이제 `/생일등록`, 생일 전광판, 멤버 프로필 카드가 **서버별로 독립 동작**하여 참여 중인 서버마다 서로 다른 생일과 소원 메모를 등록·관리할 수 있어요.",
                "생일 전광판에 **움직이는 GIF 축하 배너**와 서버별 선택 가능한 **전광판 테마 4종**(`자동 축제` · `네온 파티` · `오로라 야경` · `벚꽃 파스텔`) 및 실시간 **서버 생일 카운트다운** 화면을 추가했어요.",
            ],
            "improved": [
                "기존에 등록된 생일 정보는 **하은이 놀이터** 서버로 자동 이관되며, 여러 서버에 생일을 등록해 두어도 자정 생일 축하 보너스(`+500 💎`)와 개인 축하·D-1 DM 알림은 중복 없이 1회만 전달돼요.",
                "채널에 게시해 둔 생일 전광판에서도 내 생일 등록·수정·삭제와 새로고침 버튼을 바로 누를 수 있도록 영구 인터랙션 지원을 추가했어요.",
                "이모지와 글자가 좁게 붙어 있던 전 기능 버튼 라벨을 깔끔한 여백·단어형으로 정리하고 모바일 한 줄 자동 분할(`<=310px`)과 친절한 안내 문구로 다듬었어요.",
            ],
            "fixed": [
                "프로세카 3D 의상실 화면에서 라벨 정리 이후 특훈 전·후 및 착용 모델 상태 복원이 어긋나던 문제를 수정했어요.",
            ],
        },
        "added": [
            "core.py / bot.py / cogs/dday.py / cogs/dashboard.py / cogs/stats.py: guild_birthdays 서버별 생일 저장소 및 하은이 놀이터 자동 이관, 연간 1회 보너스·DM 중복 방지 적용",
            "cogs/dday.py / core.py: PostedBirthdayBoardView 영구 버튼·상호작용 지원, BIRTHDAY_BOARD_THEMES(4종) & GIF 배너 생성·순수 한국어 잔여시간 표기 및 ServerBirthdayCountdownView 추가",
        ],
        "fixed": [
            "core.py / cogs/*: SafeView._reflow_mobile_component_rows(max_row_px=310.0) 균형 분할, 전 코그 버튼 이모지 밀착/중복 라벨 일괄 정리 및 안내 문구 개선",
            "cogs/gacha.py: CharacterCostumeWardrobeView._restore_from_message 공백 정규화 및 '특훈전'/'특훈후'/'착용'/'원본' 라벨 복원 보강",
            "tests/test_core_invariants.py: 생일 테마·모바일 UX 회귀 테스트의 뷰 생성자 및 기대 라벨 불일치 수정",
        ],
    },
    {
        "commit": "94f3a6b",
        "date": "2026-12-15",
        "title": "개인 알림 방해금지·배너 구독·생일 D-1, `/설정` 최근 사용 기능, 봇주 원격 콘솔 채널 및 모바일 UI 전면 최적화",
        "user_notes": {
            "added": [
                "개인 알림에 **방해금지 시간대(KST)** 와 해제 시각 이후 자동 지연 발송, **생일 전날(D-1) 사전 알림**, **글로벌 배너·픽업 시작 구독 알림**을 추가했어요.",
                "`/설정` 홈 화면에 내가 방금 쓴 기능을 최대 5개까지 기억해 주는 **최근 사용 기능** 빠른 이동 목록과 요약 줄을 추가했어요.",
                "봇 주인이 지정한 채널에 일반 채팅으로 봇 상태·배너·유저·DB 조회와 원격 제어를 바로 실행할 수 있는 **봇주 전용 원격 콘솔 채널** 연동 기능을 추가했어요 (`!콘솔연동` / `!콘솔해제` 또는 `/설정` ➔ 고급 4p ➔ 터미널).",
            ],
            "improved": [
                "프로세카·낚시·생활·음악·타인의 삶·루틴·후원·티켓·원신 등 모든 기능 화면의 버튼 길이를 스마트폰(Android) 기준으로 다듬고, `/설정` 카테고리 3×2 버튼 폭을 균일하게 통일해 어색하게 잘리던 표현을 없앴어요.",
            ],
            "fixed": [
                "모바일 화면에서 5버튼 줄이 한 줄 폭을 넘겨 `...` 로 잘리거나 칸이 어긋나 보이던 현상을 공통 컴포넌트 자동 행 리플로우와 전역 버튼 폭 정밀 보정으로 해결했어요.",
            ],
        },
        "added": [
            "core.py / cogs/dday.py / bot.py: 개인 알림 방해금지 시간대(KST) + pending_notify_dms 지연 큐, birthday_d1 사전 알림, BANNER_NOTIFY_CATALOG 구독 및 _collect_banner_change_dms 자동 감지 추가",
            "core.py / cogs/dashboard.py: recent_dashboard_cbs(최대 5개) MRU 기록, quick_jump_select recent:<cb> 우선 배치(권한·비활성 필터 적용), 홈 임베드 최근 사용 요약 표시 추가",
            "bot.py / core.py / cogs/dashboard.py: owner_console_channels 연동·해제(!콘솔연동/!콘솔해제 및 터미널 패널), BOT_OWNER_ID 전용 채팅 콘솔 명령 처리(비밀 마스킹·멘션 차단·길드 탈퇴 자동 정리) 추가",
        ],
        "fixed": [
            "core.py / cogs/*: SafeView._reflow_mobile_component_rows 자동 행 분할(children/custom_id 불변) 및 186개 전 SafeView <=385px 모바일 실측 맞춤 + GenshinFatePathView 행 분리",
            "cogs/dashboard.py: _COMPACT_BTN_LABEL_OVERRIDES 균일 4글자/3글자 폭 정렬 및 어색한 축약 라벨 제거",
            "tests/test_core_invariants.py: 전 SafeView <=385px·자동 리플로우·/설정 균일 폭 및 #6·#7·원격 콘솔 회귀 테스트 추가",
        ],
    },
    {
        "commit": "9a1845a",
        "date": "2026-12-14",
        "title": "모바일(Android) 버튼 글자 잘림(`...`)·줄바꿈 전역 해결 및 `/설정` 가로폭 최적화",
        "user_notes": {
            "improved": [
                "`/설정` 홈 즐겨찾기, 1~4p 카테고리 기능 버튼, 하단 전환 바(`ON/OFF`), 세부 제어판, 기능 검색, ON/OFF 제어판, 즐겨찾기 편집 화면이 스마트폰 화면에서도 한 줄에 잘리거나 다음 줄로 밀리지 않도록 깔끔하게 정리했어요.",
                "공유 플레이리스트(`SharedPlaylistView`)·플리 스튜디오(`PlaylistStudioView`) 상단 버튼의 중복 이모지를 제거하고 길이를 다듬었어요.",
            ],
            "fixed": [
                "안드로이드 디스코드에서 버튼의 별도 이모지 속성 때문에 짧은 글자도 `서...`·`역...`·`미...`처럼 말줄임 처리되던 현상을 공통 UI 컴포넌트(`SafeView`)에서 인라인 통합 방식으로 근본 수정했어요.",
            ],
        },
        "fixed": [
            "core.py: SafeView._fold_unicode_button_emoji 및 to_components() 오버라이드 추가 — 커스텀 서버 이모지를 제외한 모든 버튼의 별도 emoji= 슬롯을 label로 인라인 통합(custom_id 보존)해 Android 조기 생략(...) 버그 제거",
            "cogs/dashboard.py: HOME_SHORTCUT_CATALOG, _COMPACT_BTN_LABEL_OVERRIDES(12/8유닛 엄격 적용), 홈 Row 1·카테고리 Row 2(5버튼 한 줄)·Row 4·OFF 상태(🚫 전환)·GuildFeatureToggleView·HomeShortcutEditView·DashboardSearchResultView 전 화면 모바일 <=385px 맞춤 보정",
            "cogs/music.py: SharedPlaylistView·PlaylistStudioView Row 0 플랫폼 버튼 중복 이모지 제거 및 버튼 폭 축약",
            "tests/test_core_invariants.py: 모바일 실측 기준(<=385px) 대시보드·토글·검색·편집 뷰 및 SafeView._fold_unicode_button_emoji·186개 전 SafeView 회귀 테스트 보강",
        ],
    },
    {
        "commit": "61aadb2",
        "date": "2026-12-13",
        "title": "전 기능 버튼 영구복원·가로폭(≤560px) 정합성 개선 및 채널 게시 생일 전광판 자정 갱신",
        "user_notes": {
            "added": [
                "서버 관리자가 생일 전광판을 채널에 게시하면 매일 자정(KST)마다 자동으로 최신 생일 목록과 D-Day가 갱신되는 **`📌 채널 게시`** 버튼을 추가했어요.",
            ],
            "improved": [
                "프로필 카드, 중복 카드 변환소, 3D 의상실, 캐릭터 랭크, 원신·스타레일 기원·상점·랭킹, 농장·펫 돌보기, 임시 음성방·환영/작별·카운트다운, 후원·약관·건의 및 봇 주인 콘솔까지 전 기능 UI의 버튼 길이를 한 줄에 잘리지 않게 다듬고 안내 문구의 버튼명도 모두 일치시켰어요.",
                "`/설정` 홈 즐겨찾기와 세부 메뉴에서 서버 관리자가 꺼둔 기능(OFF)을 표시할 때도 버튼 줄이 넘치지 않도록 정리했어요.",
            ],
            "fixed": [
                "봇 재시작·업데이트 이후 **감사 로그(`ServerLogHubView`)** 개요 화면에서 버튼을 눌렀을 때 첫 카테고리로 잘못 복원되던 오류와 **`MoodRadioView`** 셔플 상태 복원 누락, **`AnnouncementPreviewView`** 멘션 모드 복원 누락을 수정했어요.",
                "검색 결과 창(`DashboardSearchResultView`), 개인 알림 설정(`PersonalNotifySettingsView`), 원신·스타레일 랭킹·확률표 뷰에 고유 식별자(`custom_id`)를 보강해 봇 재시작 후에도 버튼이 안정적으로 동작하도록 고쳤어요.",
            ],
        },
        "fixed": [
            "cogs/logger.py: ServerLogHubView._restore_from_message가 focus_cat만 판별해 개요 화면 복원 실패 해결 및 전 버튼 custom_id·라벨 축약, AnnouncementPreviewView 멘션 모드 복원·custom_id·라벨 축약, _scan_inactive_members joined_at 타입 가드 추가",
            "cogs/music.py, cogs/dday.py, cogs/dashboard.py: MoodRadioView 셔플 복원 조건 및 Row 2 라벨 보정, BirthdayBoardView(public=True) 채널 게시 및 self.user=None 가드, PersonalNotifySettingsView custom_id 부여, 대시보드 홈 Row 1 및 서브모드 OFF-state 폭 초과·검색뷰 custom_id 보정",
            "bot.py, cogs/gacha.py, cogs/life.py, cogs/genshin.py, cogs/hsr.py, cogs/stats.py, cogs/community.py, cogs/economy.py, cogs/fishing.py: >560px 버튼 행 축약 및 _restore_from_message 호환·구 버튼명 안내 문구 일괄 일치",
            "tests/test_core_invariants.py: 186개 전 SafeView 가로폭(<=560px)·영구 복원 라운드트립 및 대시보드 ALL-OFF 회귀 테스트 추가",
        ],
    },
    {
        "commit": "6aa1698",
        "date": "2026-12-13",
        "title": "`/출석체크` 단독 슬래시 명령어 승격 (핵심 9종) 및 서버 기능 토글(`feat_attendance`) 연동",
        "user_notes": {
            "added": [
                "이제 `/설정`에 들어가지 않아도 채팅창에서 바로 **`/출석체크`** 슬래시 명령어를 사용할 수 있어요 (핵심 슬래시 9종 편입).",
                "낚시 가방·상점·수족관·랭킹·도감 보상·어시장 시세·배너·보스 레이드 화면에 **`↩️ 낚시터로 돌아가기`** 버튼을, 타인의 삶 도전과제 화면에 **`🎮 이야기로 돌아가기`** 버튼을, 농장·펫·요리 하단 탭에 **`🏠 허브`** 버튼을 추가했어요.",
                "`/출석체크` 완료 화면에 **`☀️ 일일 루틴`**, 일일 루틴 허브에 **`🌱 오늘목표`**, 통합 자산 랭킹에 **`💱 환전소`** 바로가기 버튼을 추가했어요.",
            ],
            "improved": [
                "`/설정` 기능 검색이 **`출첵`, `가챠`, `bgm`, `어항`, `타인의인생`, `버그`** 같은 줄임말·영문·띄어쓰기 생략 검색어까지 정확도 순으로 찾아주도록 강화하고, `/설정` 홈 요약에 보유 낚시 골드와 미출석 안내를 함께 표시했어요.",
                "일일 루틴·주간 미션·환전소·쇼케이스 화면 간 이동이 새 메시지를 쌓지 않고 현재 화면에서 바로 전환되도록 다듬고, 통합 자산 랭킹 탭 전환과 낚시·원신·스타레일·타인의 삶·루틴 조회를 비차단 캐시 기반으로 최적화했어요.",
                "`/출석체크` 완료 후 **`⚙️ /설정`** 버튼이 구 메뉴 대신 최신 통합 `/설정` 허브를 바로 열도록 개선하고, 서버에서 끈 모듈은 빠른 버튼에서도 깔끔하게 안내해요.",
                "서버 관리자가 `/설정` → `고급` → `기능별 ON/OFF 제어`에서 출석체크를 끈 경우 단독 `/출석체크` 명령어도 서버 설정에 맞춰 안내·차단되도록 일원화했어요.",
                "`타인의 삶` 명칭을 게임 화면·도감·랭킹·도전과제·쇼케이스·봇 초대 안내 전반에 걸쳐 통일하고, 하드코어 스터디 휴식 안내에 음소거 해제 인원 표시를 추가했어요.",
            ],
            "fixed": [
                "`/출석체크` 완료 화면에서 **`☀️ 일일 루틴`** 버튼 호출 시 인자 순서 불일치로 오류가 나던 문제와, 서버 기능 프리셋 **보안·관리 강화형**의 레이드 비상방어 키 불일치 오류를 수정했어요.",
            ],
        },
        "fixed": [
            "bot.py, deploy/force_resync.py, cogs/help.py, README.md: prune_slash_tree_to_core 허용 목록에 '출석체크' 추가 및 핵심 슬래시 9종 동기화·안내 일원화",
            "cogs/dday.py: AttendanceQuickActionView의 DailyRoutineHubView 인자 순서 버그 수정, /설정 최신화·☀️ 일일 루틴·모듈 토글 가드 추가, 하드코어 스터디 unmuted_count 반영",
            "cogs/dashboard.py, cogs/help.py: search_dashboard_features 동의어·공백무시·라벨 우선 관련도 정렬 강화, 홈 요약 골드·미출석 힌트 추가 및 반복 정규식 사전 컴파일",
            "cogs/fishing.py, fishing_core.py: 8종 낚시 서브뷰에 ↩️ 낚시터로 돌아가기 추가 및 get_fishing_pokedex_milestone_status 비차단 캐시 최적화",
            "cogs/life.py, cogs/routine.py, cogs/economy.py: 생활 하단 탭 🏠 허브 추가, 루틴·환전소·주간미션·쇼케이스 인플레이스 전환 및 수족관·삶 명칭 통일, 자산 랭킹 즉시 탭 전환 및 💱 환전소 추가",
            "core.py, genshin_core.py, hsr_core.py, other_life_core.py, routine_core.py: 8종 읽기 전용 조회 함수 비차단 캐시 전환·단일 패스 집계·중복 로드 제거 및 반복 정규식 사전 컴파일",
            ".gitignore, deploy/setup_gcp.sh, .env.example, README.md, bot.py, package.json: .ci_venv/node_modules/dist 무시 규칙 추가 및 최신화",
        ],
    },
    {
        "commit": "4de4912",
        "date": "2026-12-10",
        "title": "`/건의` 단독 슬래시 명령어 승격 · 분류 선택 · 본인 이메일 필수 및 봇 DM 답장 안내 강화",
        "user_notes": {
            "added": [
                "이제 `/설정` 내부뿐 아니라 채팅창에서 바로 **`/건의`** 슬래시 명령어를 사용할 수 있어요 (핵심 슬래시 8종 편입).",
                "`/건의` 실행 시 분류 선택 드롭다운(`🐛 버그 제보` · `💡 기능 제안` · `🎨 UI·편의성` · `💬 기타`)과 즉시 입력 자동 채움을 지원해요.",
                "봇 주인이 공개 건의에 대해 봇 DM으로 바로 답변을 보낼 수 있는 원클릭 답장 버튼을 추가했어요.",
            ],
            "improved": [
                "답장 전달을 위해 **본인 이메일 작성**을 필수로 적용하고, 미작성(`DM` 입력, 계정 공개 전용) 시 **봇의 DM을 받을 수 있도록 허용되어 있어야 답장을 드릴 수 있다**는 안내를 명확히 표시했어요.",
            ],
        },
        "fixed": [
            "bot.py, deploy/force_resync.py, cogs/help.py, README.md: prune_slash_tree_to_core 허용 목록에 '건의' 추가 및 핵심 슬래시 8종 동기화·안내 일원화",
            "cogs/stats.py: /건의 분류·이메일·자동채움 모달 개선, _validate_suggestion_contact 이메일/DM 검증, _check_and_consume_suggestion_rate 공용 도배방지, SuggestionOwnerReplyView + _restore_from_message 추가",
            "cogs/stats.py, docs/PRIVACY_POLICY.md: /건의 회신용 이메일 수집·보관·파기 고지 최신화",
        ],
    },
    {
        "commit": "1c9504e",
        "date": "2026-12-10",
        "title": "낚시 배너 동기화·대시보드 콜백·17종 뷰 상태 복원 및 이용약관·개인정보처리방침 개정",
        "user_notes": {
            "fixed": [
                "낚시 출조 창에서 배너 전환 직후 찌를 던졌을 때 입질 대기·입질 화면에 이전 배너가 표시되던 문제와, 입질 도중 배너 창 조작 시 `[🎣 지금 당기기!]` 버튼이 덮어써지던 문제를 수정했어요.",
                "비공개(에페메랄) `/설정` → `낚시 배너` 화면에서 배너를 바꿀 때 본문 안내가 즉시 갱신되지 않던 문제를 해결했어요.",
                "수족관·낚시 프로필·토너먼트·출석랭킹·D-Day 보드·가챠 성적표·부자랭킹·음악 보관함·날씨·프로필 조회·반응역할·약관 등 17종 화면이 봇 재시작 이후에도 페이지·탭·조회 대상을 잃지 않도록 복원 기능을 추가했어요.",
            ],
            "improved": [
                "글로벌 낚시 배너 자동 로테이션 시 다음 예정 배너를 예고하고, `/낚시 환경` 및 `5대 게임 도감·확률표 허브`에서도 현재 낚시 배너 상태를 바로 볼 수 있도록 개선했어요.",
                "이용약관·개인정보처리방침(`/약관`, `docs/TERMS_OF_SERVICE.md`, `docs/PRIVACY_POLICY.md`, `README.md`)을 공개 채널 통계·기본 OFF 옵트인·낚시 글로벌 배너·즉시 데이터 삭제권 기준으로 2026-12-10 최신화했어요.",
            ],
        },
        "fixed": [
            "cogs/fishing.py: FishingCastView.btn_cast summary/banner_id 최신 배너 동기화 및 FishingBannerView._sync_parent_cast_view 입질(waiting_bite/biting) 중 덮어쓰기 가드",
            "cogs/dashboard.py: _apply_owner_fishing_banner 에페메랄 edit_original_response 즉시 갱신 및 _get_sub_mode_definition 배너 3중 호출 제거·다음 로테이션 예고",
            "cogs/fishing.py, fishing_core.py, cogs/dashboard.py: get_fishing_banner_rotation_context next_banner_id 추가, /낚시 환경 글로벌 배너/전천후 연동, pokedex_hub 낚시 배너 버튼 추가, 미사용 selected_banner 기록 중단",
            "core.py: 미등록 대시보드 콜백 5종(_sub_owner_ops_console·snapshot_hub·maintenance_toggle, _sub_admin_health_check, _sub_fishing_banner_status) 명시 등록",
            "10개 코그 17개 상태 보유 SafeView _restore_from_message 구현 및 logger._scan_inactive_members 공용화",
            "cogs/stats.py, core.py, docs/TERMS_OF_SERVICE.md, docs/PRIVACY_POLICY.md, README.md: 2026-12-10 이용약관·개인정보처리방침 전면 최신화 및 노션 개인정보처리방침 링크 추가",
        ],
    },
    {
        "commit": "a6ac512",
        "date": "2026-12-09",
        "title": "낚시터 글로벌 배너 4종 & 봇 주인 전용 배너설정·KST 자동 로테이션 추가",
        "user_notes": {
            "added": [
                "전 서버에 공통 적용되는 낚시터 출조 배너 4종을 추가했어요 (`/낚시 배너` 및 낚시터 `[🎪 배너]` 버튼으로 현재 배너·효과 확인).",
                "**[봇 주인 전용]** `/낚시 배너설정` 및 `/설정` → `⚙️ 고급 4p` → `🎣 [봇주인] 낚시 배너`에서 `KST 2시간 자동 로테이션` 또는 고정 배너(일반 · 전천후 · 성급UP · 대물·변이)를 전환할 수 있어요.",
                "**🌈 전천후 기상 배너:** KST 날씨·낮밤 제약을 해제해 모든 날씨와 시간대의 어종이 고르게 출현하고 미보유 도감 재추첨 확률이 높아지는 대신, 판매가 10% 감소 및 체장·날씨 보물 보너스가 조정돼요.",
                "**⭐ 성급 확률 UP 배너:** 희귀 계수와 ★4·★5 출현 비중이 크게 오르는 대신, 판매가 22% 감소·변이율 25% 감소·쿨타임 +1초 트레이드오프가 적용돼요.",
                "**👑 대물·변이 특화 배너:** 체장·월척/금관·변이(황금/알비노/심해) 및 보물상자 인양률이 오르는 대신, 고성급 비중과 EXP가 소폭 낮아지고 쿨타임 +0.5초가 적용돼요.",
            ],
            "improved": [
                "출조 대시보드, 포획 결과 임베드, 포획 카드, 도움말에서도 현재 적용 중인 글로벌 낚시 배너와 로테이션 남은 시간을 바로 확인할 수 있어요.",
            ],
        },
        "added": [
            "core.py: DEFAULT_CONFIG['fishing_banner'], normalize_data/Firebase 병합 및 OWNER_IMMUNE_CALLBACK_NAMES에 봇주인 낚시 배너 콜백 6종 등록",
            "fishing_core.py: FISHING_BANNERS 4종, KST 2시간 로테이션(get_fishing_banner_rotation_context), resolve_effective_fishing_banner, set_global_fishing_banner, get_active_fishing_banner_id 신설 및 쿨타임·포획·도감·변이·보물·카드 푸터 연동",
            "cogs/fishing.py: FishingBannerView(봇주인 전용 5버튼 제어 + 일반유저 열람/시세) · /낚시 배너설정 · /낚시 배너(열람) 및 FishingCastView 대시보드·포획 임베드 연동",
            "cogs/dashboard.py: ⚙️ 고급 4p '[봇주인] 낚시 배너' 허브(owner_fishing_banner) 신설 및 7~8개 항목 4열 배치 지원",
            "bot.py, cogs/help.py, tests/test_core_invariants.py: 이전 메시지 시세 버튼 호환 폴백, 도움말 갱신 및 글로벌 배너·비소유자 차단·대시보드 허브·뷰 재구성 단위 테스트 보강",
        ],
    },
    {
        "commit": "4d669a2",
        "date": "2026-12-08",
        "title": "전 기능 UI 문구·안내 사족 일괄 정리 및 보안·오류 응답 개선",
        "user_notes": {
            "improved": [
                "설정 허브, 도움말, 가챠·낚시·생활·타인의 삶·음악·티켓·역할·커뮤니티·통계·프로필 카드 등 전 기능 화면과 명령어 설명에서 불필요한 중복 문구, 버튼 반복 안내 푸터, 과장된 수식어와 개발 용어를 덜어내어 한눈에 핵심 정보만 보이도록 다듬었어요.",
                "공지 기본 템플릿과 각종 만료·권한·상태 알림 문구를 깔끔하고 중립적인 안내로 정비했어요.",
            ],
            "fixed": [
                "`/레이드 상태` 조회 시 상태와 최근 조치 필드가 두 번씩 중복 출력되던 문제를 수정했어요.",
                "일반 이용자에게 내부 오류 상세나 서버 설정 경로, 웹훅·업데이트 관련 내부 정보가 노출되지 않도록 오류 및 알림 응답을 정비했고, 일부 안내에 남아 있던 실제 버튼명·폐기 명령어 불일치를 바로잡았어요.",
            ],
        },
        "fixed": [
            "cogs/community.py: raid_status_cmd 중복 필드 출력 제거 (RaidDefenseConfigView.build_embed 재사용 및 미사용 rate 변수 제거)",
            "cogs/logger.py: _execute_github_webhook 푸터 웹훅 URL 노출 제거, build_announcement_embed 강제 문구 제거(구분선 유지로 _restore_from_message 호환), ANNOUNCEMENT_TEMPLATES 중립화",
            "cogs/music.py: ensure_connected 및 오디오 진단의 서버 경로·pip 명령어 노출 제거, 미사용 has_nacl_flag/nacl_ver 정리, 불일치 버튼 인용('[🛠️ 나도 플리 만들기]') 및 /설정 안내 제거",
            "bot.py: 일반 유저 오류 응답의 raw 예외 문자열 제거, GitHub 웹훅 !업데이트 대기 문구 제거, 운영/도움말의 폐기 명령어(/프로세카뽑기·/낚시 출조) 및 불일치 버튼명 정정, DM 푸터 간소화",
            "전 코그 및 core.py·ticket_core.py: 불필요한 버튼 나열 푸터·중복 설명·개발/AI/PNG/무료·친선 수식어·/설정 경로 사족 정리 (기존 _restore_from_message·인바리언트·면책 고지 유지)",
        ],
    },
    {
        "commit": "fa7f7fe",
        "date": "2026-12-07",
        "title": "프로세카 가챠 💫 3성일러·버튼 오류 수정 및 전 봇 동시성·뷰 안정성·CI 전면 고도화",
        "user_notes": {
            "fixed": [
                "프로세카 가챠 결과 화면에서 `💫 3성일러: OFF`를 선택해도 ★4가 없는 10연차나 ★3 단차에서 3성 일러스트가 계속 표시되던 문제와, 봇 재시작 이후 `💫 3성일러`·특훈 전환 버튼이 임베드를 갱신하지 못하던 문제를 해결했어요.",
                "`/설정`과 `/메뉴`에서 프로세카 뽑기를 실행했을 때 기존 설정/메뉴 창을 덮어쓰지 않고 새 가챠 결과 메시지로 전송되도록 수정했어요.",
                "천장 교환소·셀렉트 리스트·중복 카드 변환·보관함(`★3 우선` 정렬)·캐릭터 랭크·의상실·마스터 랭크·세카이 라이브·마이세카이·확률표 화면의 재시작 복원 누락과 연타 중복 실행, 교환/운명 뽑기 만료 가드 및 덱·모달 타임아웃 오류를 일괄 수정했어요.",
                "원신(신의 궤도·페이몬 상점·파티·프로필)과 스타레일(상시 300회·상점·편대·프로필) 화면에도 재시작 복원과 연타 방지 잠금을 적용했어요.",
            ],
            "improved": [
                "음악 플레이리스트·디데이·파트너·프로세카 덱·원신/스타레일 파티·GitHub 웹훅 설정 등 50곳의 데이터 저장 경로를 원자적 락(`core.async_mutate_data`)으로 통합해 동시 클릭 시 데이터 덮어쓰기와 레이스 컨디션을 원천 차단했어요.",
                "대시보드·가챠·루틴·통계 등의 UI 렌더링에서 동기 데이터 로드를 인메모리 캐시 읽기로 전환해 화면 응답 속도와 봇 반응성을 높였어요.",
            ],
        },
        "fixed": [
            "cogs/gacha.py: _build_gacha_result_payload 강제 스포트라이트 fallback 제거(show_3star_illust=False 시 ★3 개별 일러스트 및 단차 ★3 이미지 숨김), GachaPullAgainView._has_awakenable_result 정합화 및 _restore_from_message 전면 복원(카드 목록·3성일러/스킵·배너·천장·전/후/동시 일러스트), 토글·일러스트 전환·재뽑기·생일 단차 액션 락 및 _render_result_illust dual/attachments 정리",
            "cogs/gacha.py: GachaCeilingExchangeView·SelectListGachaView·CharacterRankView·RerollSimulatorView·SekaiLiveView·MySekaiHubView _restore_from_message 구현, DuplicateConvertConfirmView/SimpleCardIllustToggleView/CharacterCostumeWardrobeView/MasterRankView/MyInventoryView(star3_first)/ProsekaRatePaginationView 복원·액션락 보완, CardTradeAcceptView·InteractiveCardTradeStudioView·DestinyRerollView·CardIllustToggleView·AllGachaResetConfirmView·proseka_register_cmd 가드/락/defer 개선",
            "cogs/dashboard.py, cogs/dday.py: _act_sekai_pull_10/_act_sekai_pull_1 및 QuickLaunchSelect pull edit_in_place=False 전환, _act_sekai_register·dup_convert safe_defer 선행, 모달/덱 뷰 None 가드·캐시 읽기·_DATA_LOCK 보호",
            "core.py: mutate_data / async_mutate_data / skip_save 원자적 데이터 변경 헬퍼 신설 및 reconstruct_safe_view · flush_pending_saves 예외 관측성 강화",
            "cogs/music.py, cogs/dday.py, cogs/gacha.py, cogs/genshin.py, cogs/hsr.py, cogs/logger.py, cogs/dashboard.py: 잠금 없는 to_thread(core.save_data) 50곳 전체를 core.async_mutate_data로 마이그레이션",
            "cogs/genshin.py, cogs/hsr.py: GenshinFatePathView·GenshinShopView·GenshinPartyView·GenshinProfileView 및 HSRStandard300View·HSRShopView·HSRPartyView·HSRProfileView _restore_from_message·get_action_lock()·캐시 상태 헬퍼 적용",
            "8개 코그 동기 UI 메서드(build_embed/_build/_reload_state/_refresh/__init__)의 블로킹 core.load_data() 호출을 캐시 읽기(get_cached_data_ro / 락 보호 헬퍼)로 전환",
            "bot.py: _safe_refresh_component_state 및 interaction_check 예외 런타임 에러 기록 추가",
            "CI/테스트 확장: deploy.yml ruff 규칙 확장(F841,F541,B007,B009,B010,RUF019), scripts/ci_check.py [CI 5/5] SAFE_VIEW_REGISTRY 전수 재구성 검사 추가, tests/test_gacha_views.py · tests/test_concurrency_and_ci.py · tests/test_core_invariants.py 도메인 테스트 확장",
        ],
    },
    {
        "commit": "6876863",
        "date": "2026-12-06",
        "title": "서버통계 비공개·관리자 전용 채널 집계 제외",
        "user_notes": {
            "improved": [
                "`/서버통계` 및 설정의 실시간 서버통계에서 일반 이용자에게 공개되지 않는 채널(관리자 전용·스태프 전용·문의 티켓·비공개 임시음성방·비공개 스레드 등)은 메시지 집계와 채널 수·Top3·음성 통화 현황에서 모두 제외되도록 개선했어요.",
            ],
        },
        "fixed": [
            "cogs/stats.py: is_channel_public_for_stats 헬퍼 신설 (일반 역할/인증 게이트 역할·스태프 권한 역할·비공개 스레드·부모 채널 상속 판별) 및 StatsCog.on_message·build_server_stats_embed 비공개 채널 제외",
            "cogs/dashboard.py, cogs/help.py: 서버통계 새로고침/호출 시 버퍼 플러시 및 공개 채널 기준 안내 문구 동기화",
        ],
    },
    {
        "commit": "74a416c",
        "date": "2026-12-06",
        "title": "안내 수치·권한·랭킹 문구·버튼 안정성 일괄 개선",
        "user_notes": {
            "improved": [
                "중복 카드 변환, 타인의 삶 초회 엔딩 보너스, 하드코어 스터디 목표시간 보상, 파트너 농장 물주기 혜택 안내를 실제 지급 수치와 정확히 일치하도록 고쳤어요.",
                "프로세카·원신·스타레일·낚시·경제 랭킹 화면 및 도움말 안내를 전 서버 통합 기준에 맞게 정비했어요.",
                "도움말의 설정 경로 안내를 실제 설정 메뉴 이름과 모두 일치시켰고, 임시음성방·서버 자가진단·서버 데이터 삭제 안내도 실제 동작에 맞게 바로잡았어요.",
                "개인 데이터 영구 삭제 시 3대 가챠 명예의 전당·획득 로그와 낚시 신기록에 남아 있던 기록까지 깔끔하게 함께 지워지도록 개선했어요.",
            ],
            "fixed": [
                "서버 설정 초기화 메뉴에서 전 서버 통합 가챠 보관함 초기화가 일반 관리자 권한으로 잘못 열리던 문제를 봇 주인 전용 권한과 명확한 경고 안내로 바로잡았어요.",
                "프로세카 사전등록 버튼, 후원자 관리 화면 새로고침, 음성 플레이어 리모컨, 문의 티켓·고정메시지·릴레이소설 입력창 열기에서 드물게 발생할 수 있던 응답 지연과 오류를 고쳤어요.",
                "프로필 사진이 비어 있거나 재시작 직후 복원된 화면에서 발생할 수 있던 오류를 방어했어요.",
            ],
        },
        "fixed": [
            "core.preview_duplicate_cards 단가 라벨/기본값 동기화, core.delete_all_user_data 3대 가챠 명예의 전당·낚시 신기록 정리 보완",
            "하드코어스터디 선택지 보상, 타인의 삶 +80💎 보너스, 파트너 농장 물주기 +50💎·+100🪙, 설정 홈 2p(임시음성방 리모컨), bot.py 명령어명, help.py settings_path·권한·설명 100% 정합화",
            "ProsekaRegisterView.register_btn/SupporterManageView.refresh_message/VoicePlayerControlView.build_embed 및 모달 전 동기 캐시 조회, admin_reset 봇 주인 권한 분리, display_avatar None 가드",
        ],
    },
    {
        "commit": "7816e78",
        "date": "2026-12-06",
        "title": "프로세카 가챠 돌아가기 버튼 오류 수정",
        "user_notes": {
            "fixed": [
                "프로세카 보관함·도감·중복변환·천장교환·셀렉트·캐릭터 랭크·마스터 랭크·의상실·세카이 라이브·카드 상세 화면에서 `↩️ 가챠로 돌아가기` 버튼을 눌렀을 때 오류가 나던 문제를 고쳤어요.",
                "프로세카 가챠 대기 화면에서 컬러풀 페스티벌·생일 배너 색상이 정상적으로 표시되도록 수정했어요.",
                "중복 카드 변환 창에서 다른 사람이 돌아가기 버튼을 눌러 화면을 바꿀 수 있던 문제와, 카드 상세 화면에서 잠금 전환 시 이전 화면이 잠시 깜빡이던 문제를 고쳤어요.",
            ],
        },
        "fixed": [
            "return_to_proseka_gacha_view core.BANNER_CONFIGS['emoji'] KeyError 및 color_rgb 키/첨부 이미지 정리 수정",
            "GachaPullAgainView 생일 무료 단차 버튼 복구 및 _switch_result_illust HTTPException 첨부 정리",
            "DuplicateConvertConfirmView._check_owner 가드 보강, CardIllustToggleView 동일 메시지 잠금 깜빡임 방지 및 보관함 귀환 대상 복원",
        ],
    },
    {
        "commit": "18ff3cc",
        "date": "2026-12-05",
        "title": "버튼 오류 · 화면 전환 타임아웃 충돌 · 재시작 복원 일괄 수정",
        "user_notes": {
            "fixed": [
                "프로세카 프로필, 랭킹, 보관함, 카드 도감, 낚시 대결·선물, 음악 공유 플레이리스트·스튜디오 등 주요 화면에서 봇 재시작 직후에도 이전 탭과 페이지·필터 상태가 그대로 이어지도록 복원했어요.",
                "같은 메시지 안에서 다른 화면으로 전환한 뒤 시간이 지나면 이전 화면이 만료되며 현재 버튼까지 비활성화되던 충돌 문제를 고쳤어요.",
                "다른 사람의 프로세카 보관함·카드 도감을 구경할 때 일러스트 상세 보기에서 뒤로 돌아가기 버튼이 막히지 않고, 내 가챠 화면으로 안전하게 돌아가도록 고쳤어요.",
                "원신·스타레일 보관함 검색 필터, 도움말 검색 결과 페이지, 서버 통계·후원 대시보드, 서버 보안 진단, 봇 운영 콘솔·백업 복원 버튼 등 각 메뉴의 버튼·입력창 오류를 수정했어요.",
            ],
        },
        "fixed": [
            "core.SafeView/bot.attach_view_to_message 화면 전환 _norosi_superseded 타임아웃 차단, SafeView.on_error record_runtime_error 인자 수정, safe_send_response 오류 핸들러 정상화",
            "OwnerMaintenanceModal/OwnerCurrencyAdjustModal/OwnerGuildManageModal SafeModal 통일, OwnerSnapshotManageView.btn_restore_selected self.confirm_destructive_action 수정, GuildHealthCheckView 비동기 defer 통일",
            "ProsekaProfileView custom_id 분리, MyInventoryView/CardPokedexView viewer_id 및 back_to_inventory_btn/back_to_gacha_btn 권한·귀환 보강, GachaRankingView/CharacterRankView/FishingCastView/FishingDuelView/FishingGiftView/SharedPlaylistView/PlaylistStudioView/HelpCategoryView/Genshin/HSR/ServerStats/SponsorView 복원·연타·방어 보강",
        ],
    },
    {
        "commit": "b261380",
        "date": "2026-12-03",
        "title": "봇 운영 콘솔 · 일별 자동 스냅샷 · 점검 모드 · 서버 권한 자가진단 도입 및 전 기능 버튼 오류 수정",
        "user_notes": {
            "added": [
                "서버 관리자가 `/설정` ➔ `⚙️ 고급` ➔ `🎛️ 서버 기능 ON/OFF`(`🩺 서버 권한·설정 진단`)에서 봇 핵심 권한 9종과 역할 계층 순서, 8대 자동화 채널 연결 상태를 한 번에 점검할 수 있어요.",
                "봇 점검이나 실시간 업데이트 반영 중에 일반 사용자의 명령어·버튼 클릭 시 데이터 충돌 없이 점검 사유와 예상 완료 시각을 안내하는 점검 보호 모드가 추가되었어요.",
            ],
            "improved": [
                "7일 기능별 사용량·활성 유저·최근 오류 TOP 5 기록이 봇 재시작 후에도 사라지지 않고 영구 보존되며, 매일 자정 최근 10일 치 압축 DB 스냅샷(`.json.gz`)이 자동 백업되고 원클릭 복원을 지원해요.",
                "봇 주인 전용 통합 운영 콘솔(`!운영리포트` 및 `/설정 ➔ 고급 4p ➔ 백업 & 동기화`)에서 점검 모드 전환, DB 스냅샷 생성·다운로드·복원, 유저 재화 지급·차감, 참여 서버 및 차단 관리를 버튼으로 제어할 수 있어요.",
                "터미널 로그 중 치명적인 예외(Traceback) 발생 시 60초 쿨다운이 적용된 긴급 오류 요약 알림 임베드를 별도로 전송해 즉시 원인을 파악할 수 있어요.",
            ],
            "fixed": [
                "설정 화면의 봇 배너 변경과 동기화·업데이트 버튼이 실제 봇에 적용되지 않던 문제를 고쳤어요.",
                "자동 고정메시지 상세 설정에서 선택 메뉴가 잠겨 눌리지 않던 문제를 고쳤어요.",
                "낚시 직후 바로 판매 버튼이 잠금해 둔 물고기까지 팔던 문제를 고쳤어요.",
                "후원자 관리에서 대상을 바꾼 뒤 혜택을 주면 이전 사람 이름이 기록되던 문제를 고쳤어요.",
                "검색 결과 창에서 설정 메뉴로 들어가면 원래 설정 화면이 꼬이던 문제를 고쳤어요.",
                "봇 재시작 후 도움말·낚시 가방·도감·타인의 인생 도감 페이지가 엉뚱하게 열리던 문제를 고쳤어요.",
                "재시작 후 반복 할 일 관리, 낚시 대결 상대 선택, 반응 역할 편집, 개인 알림 설정, 서버 통계·후원 탭 버튼이 오작동하던 문제를 고쳤어요.",
                "모집 수정 창과 건의 작성 창이 긴 내용 때문에 열리지 않던 문제, 모집에서 방코드 줄을 지워도 남던 문제를 고쳤어요.",
                "끝말잇기 기권 버튼이 종료 후 응답 없이 실패하거나 동시에 눌려 꼬이던 문제를 고쳤어요.",
                "서버 공지 미리보기에서 전체 멘션이 울리지 않던 문제와 봇 주인의 로그 설정 권한 확인 오류를 고쳤어요.",
                "스타레일 워프 결과 화면에 파티 편성·도감 바로가기 버튼이 빠졌던 문제를 고치고, 봇 재시작 후 로그 상세 설정·이벤트 허브·미래시 달력·원신/스타레일 도감·무드 라디오·요리 화면의 선택 상태가 풀리던 문제를 고쳤어요.",
            ],
        },
        "fixed": [
            "ops_metrics 영구 보존 및 recent_errors 상세 추적, create_daily_db_snapshot/restore_db_from_snapshot 일별 압축 스냅샷, get_maintenance_mode/set_maintenance_mode 점검 가드, build_critical_error_alert_embed 긴급 예외 임베드, OwnerOpsConsoleView/GuildHealthCheckView 추가",
            "bot.py __main__ 모듈 별칭 등록, StickyDetailConfigView select 활성화, sell_fish_by_uid 잠금 검사/skip_locked, reconstruct_safe_view 및 다중 Select 복원 정합성 강화",
        ],
    },
    {
        "commit": "764b977",
        "date": "2026-12-03",
        "title": "가챠·원신·스타레일 버튼 오류 수정",
        "user_notes": {
            "fixed": [
                "프로세카 프로필에서 덱 편성 버튼을 누르면 오류가 나던 문제를 고쳤어요.",
                "천장 교환소·셀렉트 가챠·캐릭터 랭크 창에서 차단된 사용자도 조작할 수 있던 문제를 고쳤어요.",
                "원신·스타레일 다시 뽑기를 연타하면 응답 없이 실패하던 문제를 고치고, 처리 중 안내를 보여 드려요.",
                "봇 재시작 후 원신·스타레일 보관함 페이지와 아이템 상세 버튼이 제대로 복원되도록 고쳤어요.",
            ],
        },
        "fixed": [
            "open_deck_btn SekaiDeckManageView 사용, interaction_check 결과 반영, 재뽑기 락 선검사, 인벤토리 footer 페이지 복원, ItemDetailView _build 호출",
        ],
    },
    {
        "commit": "9ed3f09",
        "date": "2026-12-03",
        "title": "가챠(프로세카·원신·스타레일) 데이터 전 서버 통합",
        "user_notes": {
            "improved": [
                "가챠 보관함·천장·재화·명예의 전당이 이제 서버마다 따로가 아니라 모든 서버에서 하나로 공유돼요. 어느 서버에서 뽑아도 같은 기록이 이어져요.",
                "기존에 서버별로 나뉘어 있던 카드·아이템·뽑기 횟수·재화는 자동으로 합산되고, 천장은 가장 높은 값으로, 확정 상태는 하나라도 있으면 유지돼요.",
                "서버 데이터를 삭제해도 통합 가챠 기록은 보존되며, 가챠 전체 초기화는 봇 주인만 할 수 있도록 바뀌었어요.",
            ],
        },
        "fixed": [
            "gacha_users/genshin_users/hsr_users 및 명예의 전당을 GLOBAL_GACHA_BUCKET 으로 통합, normalize_data 에서 레거시 서버별 버킷 자동 병합",
        ],
    },
    {
        "commit": "3689e36",
        "date": "2026-12-02",
        "title": "전 재화(크리스탈·골드·순자산) 경제 밸런스 전면 개편 — 무한 파밍 차단 · 환율 정합화 · 성장 곡선 정상화",
        "user_notes": {
            "fixed": [
                "무제한 크리스탈 인플레이션의 원인이던 중복 카드 환전에 일일 한도(하루 최대 `600💎` · 초과 카드는 소모되지 않고 보관함에 그대로 유지)와 끝말잇기 일일 보상 한도(승리 `+80💎` / 유저 대결 `+60💎` · 하루 3회, 초과 시에도 연습 플레이 무제한)를 도입했어요.",
                "여러 서버에서 같은 날 출석할 때 전역 크리스탈과 패시브 이자가 서버 수만큼 중복 지급되던 불균형을 바로잡아, 첫 출석에 전액 지급되고 타 서버 추가 출석에는 소정의 활동 보너스(`+20💎`, 일 2회)와 서버별 연속 출석 기록이 정상 적립되도록 개선했어요.",
                "개인 농장 씨앗의 크리스탈 구매가를 공식 환전소 시세(`1💎 ≈ 5🪙`)에 맞게 정렬해 환전 우회 차익거래를 막고, 마력 비료(`200🪙/칸`)를 이용한 크리스탈 열매 무한 복사 악용을 차단하는 한편, 크리스탈 열매 1개 수확 시에도 원금이 보전되도록(`120💎` 투자 → `85💎 + 200🪙`) 보상을 다듬었어요.",
                "주간 무료 행운 추첨에서 1등 미당첨 시 이월 잭팟이 늘어나지 않던 문제를 고쳐, 응모가 있는 회차에서 미당첨 시 `+200💎`씩 최대 `3,000💎`까지 정상 이월되도록 개선했어요.",
            ],
            "improved": [
                "낚시 가방 첫 확장 비용(`35,000🪙` → `12,000🪙`) 등 가방 4단계 비용을 중수 구간에 맞게 대폭 완화하고, 수족관 슬롯 확장과 먹이(`300🪙`)·공동농장 일일 배당 상한(최대 `1,500🪙 · 60💎`)·생활 펫 등급별 출석 보너스 위계·마이세카이 가구 이자 회수 곡선(풀세팅 `+150💎/일`)을 균형 있게 정비했어요.",
                "순자산 랭킹 및 프로필 카드의 골드 환산 비율을 공식 환전소 매입가(`0.20`, 즉 `5🪙 = 1💎`)와 일치시켜 환전만으로 순자산이 부풀려지던 모순을 없앴고, 하드코어 스터디 완주 보상도 세트당 `250💎`(일일 상한 `900💎`)으로 건전하게 조정했어요.",
            ],
        },
        "fixed": [
            "`core.py` / `cogs/gacha.py`: `DUPLICATE_CRYSTAL_RATES` 조정 및 `DUPLICATE_CONVERT_DAILY_CRYSTAL_CAP=600` 일일 상한 도입(미변환 초과 카드 안전 보존), `process_user_attendance` 다중 서버 전역 크리스탈 중복 수령 방지(`last_reward_date` + 타 서버 `+20💎` 최대 2회), `MY_SEKAI_THEMES`/`MY_SEKAI_FURNITURE` 패시브 이자 정상화",
            "`life_core.py` / `cogs/life.py`: `SEEDS` 크리스탈가·수익 곡선·`crystal_berry` 원금 보전 및 `fertilize_plot`(`200🪙`, 크리스탈 열매 보너스 35% 확률) 복사 악용 차단, `PETS` 등급별 출석 보너스·가격 위계 정렬, 공동농장 기부 EXP 정합화 및 일일 배당 상한(`min(1500, ...)` / `min(60, ...)`) 적용",
            "`fishing_core.py` / `cogs/fishing.py`: `BAG_UPGRADE_STEPS` 4단계 성장 곡선 완화(`12k/38k/120k/350k`), `get_tank_expand_cost` 단일 헬퍼화(`1,000 + (slots-4)*900`) 및 `TANK_FEED_COST=300` 조정",
            "`economy_core.py` / `cogs/economy.py`: 순자산 골드 환산 계수 `0.25`→`0.20`(공식 환전소 매입가 일치), 무료 주간 추첨 1등 미당첨 시 `+200💎`(최대 `3,000💎`) 이월 복구",
            "`other_life_core.py` / `cogs/stats.py` / `cogs/dday.py` / `cogs/help.py` / `cogs/dashboard.py`: 끝말잇기 일일 3회 한도(`+80💎`/`+60💎`), 하드코어 스터디 `250💎/세트`(일일 `900💎` 상한), 타인의 삶 초회 엔딩 보너스 `+80💎` 조정",
        ],
    },
    {
        "commit": "fe03137",
        "date": "2026-12-02",
        "title": "통합 프로필 카드 · 프세카 커스텀 명함 · 칭호 스튜디오 내용 오류 및 렌더링 정합성 전면 개선",
        "user_notes": {
            "fixed": [
                "프로필 카드에서 원신 누적 기원·스타레일 누적 워프 횟수에 성유물 비경·유물 터널 파밍 횟수까지 합산되어 가챠 성적표와 숫자가 다르게 보이던 오류를 일치시켰어요.",
                "프로세카 카드 수 표기를 보유 종류 기준(`★4 N종 · 생일 M종`)으로 통일하고 통합 프로필 카드 본문에도 생일 카드 수를 함께 표시하며, 타인의 삶 표기(`타인의 인생`·`다른삶 N회` → `타인의 삶`·`N종`)와 공동농장 미개설(`Lv.0` → `미개설`), 낚시 대표 대물(`수족관` → `낚시 대표 대물`) 안내를 모두 바로잡았어요.",
                "오늘의 일일 미션 통합 패스 배지가 `오늘의 · 오늘`처럼 잘려 나오던 표기를 `출석 · 목표·루틴 · 가챠·라이브 · 낚시·생활`로 교정하고, 칭호 스튜디오에서 업적 해금 전용 낚시 칭호가 `🔒 0💎`으로 잘못 보이던 오류도 `🏆 업적 해금 전용`으로 수정했어요.",
                "PNG 프로필 카드에서 업적 배지가 많을 때 `+N` 초과 개수가 빠지거나 틀리던 오류, 어두운 커스텀 HEX 배경색에서 칭호 글씨가 어둡게 묻히던 가독성 문제, 하단 테마 표기에 커스텀 HEX가 반영되지 않던 문제, 프세카 커스텀 명함 하단 푸터가 테두리 선에 겹쳐 잘리던 레이아웃 오류를 모두 해결했어요.",
            ],
        },
        "fixed": [
            "`economy_core.py`: `collect_user_unified_stats` 원신/스타레일 누적 뽑기에서 `artifact_pulls`/`relic_pulls` 제외(가챠 성적표 일치), 레거시 ★4 판별 보정, `SHOWCASE_MODES['fishing']`·`showcase_summary` 낚시 도감 기준 명칭 및 천단위 쉼표·기록없음 처리, `mission_items` 전용 `short` 라벨 추가, `PROFILE_PRIMARY_GAMES['other_life']` `타인의 삶` 통일",
            "`economy_core.py`: `render_unified_profile_card_png`·`render_proseka_custom_profile_png` `_contrast_text_rgba` 자동 명도 대비 적용, 업적 배지 `+N` 초과 수 정확한 계산 및 표시, `★4/생일` 단위 `종` 통일, 공동농장 `Lv.0`→`미개설`, 패널 타이틀·배지 겹침 방지, 커스텀 HEX 푸터 표기 반영, 커스텀 명함 하단 푸터 테두리 겹침(`y=517`) 및 플레이스홀더 중앙 정렬 교정",
            "`cogs/economy.py`: `build_profile_card_embed` 생일 카드 수·커스텀 HEX·파트너 멘션·공동농장 미개설·`타인의 삶 N종`·일일 패스 `short` 칩 반영, `TitleStudioView` `unlock_only` 칭호 `🏆 업적 해금 전용` 표기 및 커스텀 명함 미리보기 `custom_bg_rgb` 적용",
        ],
    },
    {
        "commit": "0e4c8d9",
        "date": "2026-12-02",
        "title": "전 분야 프로필 조회 오류 전면 수정 & 멤버 전환·크로스 바로가기·커스텀 자동 갱신 UX 대폭 개선",
        "user_notes": {
            "fixed": [
                "상세 멤버 프로필(`/유저정보`)에서 대표 역할 제목에 `<@&숫자>` 코드가 그대로 보이던 표시 오류, 역할이 많을 때 1024자 초과로 전송이 실패하던 문제, 생일 데이터 형식 오류, 실시간 채팅 횟수 미반영, 멤버 전환 시 새 메시지가 계속 쌓이던 불편을 모두 고쳤어요.",
                "원신·스타레일 프로필 조회 시 3초 응답 지연으로 오류가 나던 문제와 대표 캐릭터 이미지가 없을 때 빈 주소로 전송이 실패하던 오류를 해결하고, 없는 캐릭터 이름을 입력했을 때 조용히 무시되지 않고 안내 메시지를 보여 주도록 개선했어요.",
                "여러 서버에서 프로세카를 함께 즐길 때 서버별 5인 덱이 0이나 미편성으로 보이던 오류를 바로잡아, 덱 저장과 프로필 카드·상세 프로필·세카이 라이브가 모두 현재 서버 덱을 정확하게 불러오도록 수정했어요.",
                "낚시 프로필의 특수 낚시터 조회 오류와 하루 요약·버튼 연동에서 낚시 모듈을 찾지 못하던 오류를 해결하고, 프로세카 커스텀 명함(PNG)에도 직접 설정한 배경 HEX 색상이 정상 반영되도록 고쳤어요.",
            ],
            "added": [
                "통합 PNG 프로필 카드 · 상세 멤버 프로필 · 프로세카 · 원신 · 스타레일 · 낚시 프로필 **모든 프로필 화면에 멤버 선택 드롭다운**을 추가해, 메시지 안에서 바로 다른 서버 멤버의 프로필로 전환해 볼 수 있어요.",
                "상세 멤버 프로필 하단에 **통합 PNG 카드 · 프세카 · 원신 · 스타레일 · 낚시 프로필 원클릭 바로가기 버튼**을 추가해 한 번에 원하는 게임 프로필로 이동할 수 있어요.",
                "통합 프로필 카드의 `🎨 카드 커스텀`에서 배경 색상이나 대표 게임을 바꾸면 열려 있던 PNG 프로필 카드가 **자동으로 즉시 새로고침**되도록 편의성을 높였고, 원신·스타레일 프로필 화면에서도 바로 대표 캐릭터와 상태 문구(최대 80자)를 편집하고 보관함·파티 편성으로 이동할 수 있어요.",
            ],
        },
        "fixed": [
            "`cogs/stats.py`: `build_user_profile_embed` 분리 — Embed 필드 제목 `<@&role_id>` 원문 노출 제거(`role.name`), `roles_str` 1024자 방어, 문자열 생일 포맷 안전 파싱, `rarity_birthday` 합산, 인메모리 `_msg_buffer` 실시간 채팅 수 합산(`_get_live_user_msg_bonus`), `UserProfileInspectView` 빈 선택 방어 및 인플레이스 갱신 전환",
            "`core.py` / `economy_core.py` / `cogs/gacha.py` / `cogs/dashboard.py`: 프로세카 5인 덱 저장 시 전역 `profile['deck']`과 서버별 `gacha_users[guild][user]['deck']` 동시 기록 및 조회 시 서버별 유효 덱 우선·문자열 ID 정규화 적용",
            "`cogs/genshin.py` / `cogs/hsr.py` / `cogs/dashboard.py`: `profile_cmd`에 `safe_defer` 및 `_DATA_LOCK` 쓰기 보호 적용, 빈 썸네일 URL 방어(아바타 폴백), 미보유 캐릭터 입력 시 명확한 안내 반환 및 상태 문구 모달 `max_length=80` 통일",
            "`cogs/economy.py` / `cogs/gacha.py`: `pjsk_cuff_btn` / `custom_profile_btn`에 `custom_bg_rgb` 반영 및 예외 처리 보강, `ProfileCardCustomView` 커스텀 변경 시 부모 PNG 프로필 카드 자동 새로고침 연동",
            "`cogs/fishing.py` / `cogs/dday.py`: `SPECIAL_SPOTS` 키 누락 방어 및 `get_cog('낚시')` Cog 이름 불일치 수정",
        ],
        "added": [
            "`cogs/economy.py` / `cogs/stats.py` / `cogs/gacha.py` / `cogs/genshin.py` / `cogs/hsr.py` / `cogs/fishing.py`: 전 프로필 뷰(`ProfileCardView`, `UserProfileInspectView`, `ProsekaProfileView`, `GenshinProfileView`, `HSRProfileView`, `FishingProfileView`)에 인플레이스 멤버 전환 `UserSelect` 및 원클릭 크로스 프로필·편집·보관함·파티/덱 바로가기 버튼 탑재",
        ],
    },
    {
        "commit": "81b5e27",
        "date": "2026-12-02",
        "title": "전 영역 내용·공식 용어·설명 불일치 오류 일괄 교정 (원신·스타레일 공식 한국어 명칭 · 프로세카 악곡 레벨/BPM · 낚시·생활·타인의 삶 설명 정합성 · 도움말/검색 경로 및 README 정비)",
        "user_notes": {
            "fixed": [
                "원신과 붕괴: 스타레일의 공식 한국어 용어를 실제 게임 표기에 맞게 바로잡았어요. (원신: 별빛 포착·신의 궤도·운명 포인트·앰버 / 스타레일: 세월의 응고·꺼지지 않는 스타라이트·꺼지지 않은 잔화 및 월별 4성 상점 순환 일정)",
                "프로세카 라이브 10곡의 마스터 난이도 레벨과 BPM 수치를 실제 채보 기준으로 교정하고, 초성 퀴즈 출제 단어의 오타와 분류 오류도 정비했어요.",
                "낚시 장비·릴 유예시간(1.25초)·강화 효과·피딩타임·겨울 제철 어종(감성돔)·번개 대회 시간(10분~24시간)·보스 기본 보상·월척 기준(82%) 등 실제 동작과 다르게 적혀 있던 안내 문구를 모두 일치시켰어요.",
                "생활 농장(마력 비료 명칭·최소 3분 유지 안내)·서버 공동농장 배당 표시·펫 능력 설명·부동소수점 퍼센트 표기 오류와 타인의 삶 엔딩 해금 힌트·진로명·맞춤법/조사 오류를 깔끔하게 수정했어요.",
                "도움말의 `/설정` 메뉴 경로 오류(주간 무료 추첨·3대 가챠 성적표·반복 할 일·생활·원신/스타레일 등)를 실제 버튼 위치에 맞게 고치고, `/설정 검색:주간추첨` 등 키워드 검색이 바로 잡히도록 보강했어요.",
            ],
        },
        "fixed": [
            "`genshin_core.py` / `cogs/genshin.py` / `core.py` / `cogs/dashboard.py` / `cogs/help.py` / `routine_core.py`: 원신 공식 한국어 용어(`별빛 포착`, `신의 궤도`, `운명 포인트`, `앰버`) 전면 통일",
            "`hsr_core.py` / `cogs/hsr.py` / `cogs/dashboard.py` / `cogs/help.py`: 스타레일 광추 워프(`세월의 응고`), 재화명(`꺼지지 않는 스타라이트`, `꺼지지 않은 잔화`) 통일 및 6개월 상점 4성 로테이션(`HSR_STARLIGHT_CHAR_ROTATION`) 공식 일정 교정",
            "`core.py`: `PROSEKA_LIVE_SONGS` 10곡 MASTER 레벨·BPM 실제 채보 수치 교정",
            "`fishing_core.py` / `cogs/fishing.py` / `fish_species_db.json.gz`: 토너먼트 로드·릴 유예 1.25초·강화 효과·피딩타임·갑오징어 중복어·보스 토벌 문구/기본 보상·월척 0.82 통일·겨울 감성돔·번개 대회 10~1,440분·그물 강화 표시 분리",
            "`life_core.py` / `cogs/life.py` / `other_life_core.py` / `other_life_endings.py` / `other_life_narratives.py` / `cogs/other_life.py` / `routine_core.py` / `cogs/music.py`: 펫/비료/공동농장/주간미션/엔딩 힌트·진로명·맞춤법·조사·반올림 및 `/설정` 안내 경로 교정",
            "`cogs/help.py` / `cogs/dashboard.py` / `README.md`: `/설정` 메뉴 경로 전수 정합화, `주간추첨`/`성적표`/`반복` 검색 색인 보강, `README.md` 오타(`무로시`) 및 미구현 제작 문구 제거",
        ],
    },
    {
        "commit": "e69a7b4",
        "date": "2026-12-02",
        "title": "전 기능 정밀 점검 & 기능·개념 오류 40여 건 일괄 해결 (개인 알림 5종 실동작 연동 · 반복 할 일·보라잔디 복구 · 농장 비료 밸런스 · 생활 출석 보너스 · 가챠 성적표·낚시 칭호 · 파티게임·카운트다운·보안 강화)",
        "user_notes": {
            "fixed": [
                "개인 DM 알림 설정(출석 리마인드·농장 수확·주간 추첨 당첨·생일·디데이/리마인더) 5종이 실제 알림 발송과 모두 연동되도록 연결해 끄기(OFF) 설정이 즉시 반영되고, 농장 수확 완료·저녁 출석 리마인드·주간 추첨 당첨 DM도 실제로 도착해요.",
                "오늘 목표의 반복 루틴이 제목 없이 표시되던 오류와 하드코어 스터디 보라잔디(🟪)가 같은 날 지워지던 오류를 수정하고, 반복 루틴 추가 시 지워 둔 오늘 항목이 다시 살아나지 않도록 개선했어요.",
                "생활 컨텐츠의 펫·서버 공동농장·파르페 요리 출석 보너스가 실제 일일 출석 보상에 정상 반영되도록 연결하고, 개인 농장 마력 비료가 즉시 무한 반복 수확에 악용되던 문제를 남은 성장 시간 50% 단축(최소 3분 유지)으로 바로잡았어요.",
                "3대 가챠 성적표에서 가챠 배지·캐릭터 천장 수치가 0으로 표시되던 오류와 성유물·유물 파밍이 ★5 확률을 깎던 오류를 수정하고, 낚시 도감 완성으로 얻은 시즌 칭호를 프로필 칭호 상점에서 직접 장착할 수 있게 연결했어요.",
                "실시간 카운트다운에서 '오후 9시'나 '내일 9시'를 9시간 뒤로 오인하던 시간 계산 오류, 스레드 티켓 닫기 순서 오류, 2월 29일 윤일 생일 미발송 오류, 비활성 유저 조회 기준 오류, 파티 미니게임(OX·숫자야구·라이어·빙고) 진행 중 초기화·중복 클릭 오류를 모두 해결했어요.",
                "집중모드·하드코어 스터디 중지 시 봇이 음소거하지 않은 멤버까지 해제되던 권한 오류, 24시간 상주 음악방 가로채기, 타 서버 반응역할 삭제 권한 누락 등 보안·안정성 취약점도 함께 차단했어요.",
            ],
        },
        "fixed": [
            "`bot.py` / `core.py`: 개인 알림 설정 5종(`attendance`·`farm`·`lottery`·`birthday`·`dday`) 전수 연동 및 `personal_notify_loop` 추가, 윤일(2/29) 생일 처리, `on_guild_join` 중복 덮어쓰기 해소, 재연결 시 웹서버 복구, `_persist_worker` 백업 로테이션, 텔레메트리 정확도 및 `!업뎃공지` 일괄·채널·수정 파싱 개선",
            "`core.py` / `cogs/dday.py`: 반복 할 일 `'title'` 스키마 통일 및 부모 보드 갱신, 하드코어 보라잔디(`hardcore_completed`) 병합 보존, 출석 시 `life_core.consume_attendance_life_bonus` 적용, 스터디 중지 무차별 음소거 해제 취약점 제거, 리마인더 UUID 발급",
            "`life_core.py` / `economy_core.py` / `fishing_core.py` / `genshin_core.py` / `hsr_core.py` / `cogs/economy.py` / `cogs/gacha.py` / `cogs/life.py`: 비료 무한 파밍 악용 차단, 가챠 성적표 천장·배지·성유물/유물·운세 등급 교정, 낚시 도감 칭호 `TITLES` 장착 연동, 수족관 0골드 타이머 초기화 방지, 그물 미보유 강화 차단, 카드 교환 더블클릭 락",
            "`routine_core.py` / `cogs/routine.py` / `community_core.py` / `cogs/community.py` / `cogs/music.py` / `cogs/tickets.py` / `cogs/roles.py` / `cogs/logger.py` / `cogs/stats.py` / `cogs/help.py` / `cogs/dashboard.py`: 일일·주간 루틴 키 교정, OX 19번 팩트 교정 및 파티 게임 락/리매치 보강, 카운트다운 한국어 시각 파서 수정, 스레드 티켓 닫기·재개·삭제 백업, 반응역할 타 서버 삭제 차단 및 `_DATA_LOCK` 적용, `/비활성유저조회` 날짜 기반 개선, 도움말 경로·검색 복구 정규식 수정",
        ],
    },
    {
        "commit": "2dfd324",
        "date": "2026-12-02",
        "title": "대규모 기능 업데이트: 3대 가챠 성적표 · 낚시 도감 완성 보상 · 타인의 삶 도전과제/시드 공유 · 파티 미니게임 4종 · 개인 알림 설정 · 프로필 카드 커스텀 · 반복 할 일 루틴 · 일괄 업뎃공지 & 운영 리포트",
        "user_notes": {
            "added": [
                "프로필 카드에 **`📊 가챠 성적표`**(프로세카·원신·스타레일 누적 뽑기·실측 확률·평균 천장·운세 등급·최다 중복)와 **`🎨 카드 커스텀`**(배경 색상 프리셋/HEX 직접 입력 · 좌상단 대표 게임 우선순위 선택)을 추가했어요.",
                "낚시 의뢰 화면에 **`🏆 도감 완성 보상`** 기능을 추가해 전체·호수·강·바다 도감 수집 단계마다 크리스탈·골드와 전용 시즌 칭호를 일괄 수령할 수 있어요.",
                "타인의 삶에 친구와 같은 초기 조건으로 겨루는 **`🌱 시드 공유 시작`** 기능과 출신·진로 조합 **`🏅 시즌 도전과제`** 보상 수령 기능을 추가했어요.",
                "채널 즉석 미니 대전 허브에 **`⭕ OX 퀴즈`**, **`⚾ 숫자 야구`**, **`🎭 라이어 게임`**, **`🎯 스피드 빙고`** 파티 게임 4종을 새로 추가했어요.",
                "일일 루틴·알림 예약 화면에 **`🔔 개인 알림 설정`**(출석·농장·주간추첨·생일·리마인더 DM ON/OFF)을 추가하고, 오늘 목표 화면에 매일·평일·주말 자동 채우기 **`🔁 반복 루틴`** 기능을 추가했어요.",
                "봇 주인 전용으로 서버별 공지 채널 지정(`!업뎃공지 채널`)·일괄 공지 발송(`!업뎃공지 일괄`)과 7일 사용량·경제·가챠 **`!운영리포트`** 명령어를 추가했어요.",
            ],
        },
        "added": [
            "`economy_core.py` / `cogs/economy.py`: `build_gacha_report_stats`, `GachaReportView`(3대 가챠 성적표), `set_profile_card_custom`, `ProfileCardCustomView`(배경 HEX·프리셋·대표 게임 우선순위)",
            "`fishing_core.py` / `cogs/fishing.py`: `FISHING_POKEDEX_MILESTONES`, `claim_fishing_pokedex_milestones`, `FishingPokedexMilestoneView`(수역별·전체 도감 완성 보상 & 시즌 칭호)",
            "`other_life_core.py` / `cogs/other_life.py`: `start_new_life(seed_code=...)` 결정적 시드 공유 모드(`OtherLifeSeedModal`) 및 `SEASON_CHALLENGES`(`OtherLifeSeasonChallengeView`)",
            "`routine_core.py` / `cogs/routine.py`: 파티 미니게임 4종(`OXQuizView`, `NumberBaseballView`, `LiarGameView`, `BingoGameView`) 및 `MiniBattleHubView` 통합",
            "`core.py` / `cogs/dday.py` / `cogs/routine.py`: `PERSONAL_NOTIFY_CATALOG`(`PersonalNotifySettingsView`) 및 `RECURRING_TODO_SCHEDULES`(`RecurringTodoManageView`, `ensure_user_todo_today` 자동 주입)",
            "`core.py` / `bot.py`: 서버별 `!업뎃공지 채널`/`!업뎃공지 일괄`(`UpdateNoticeEditView.btn_bulk_send`) 및 7일 사용량·오류·경제/가챠 `!운영리포트`(`build_owner_ops_report`)",
        ],
    },
    {
        "commit": "4414c15",
        "date": "2026-12-02",
        "title": "전 파일 버그·콘텐츠 오류 전수 수정: 반응역할 API 예외 방어 · 삭제된 슬래시 안내 문구 전면 교정 · 버튼/선택메뉴 중복 이모지 15종 제거 · 부팅 비동기 I/O 및 코드 품질 정비",
        "user_notes": {
            "fixed": [
                "반응역할 기존 메시지 연결 시 다른 서버 링크나 삭제된 채널을 입력해도 오류로 멈추지 않고 친절하게 안내하도록 수정하고, 봇 권한 조회 과정의 일시적 네트워크 오류 방어를 보강했어요.",
                "일일 미션 패스, 낚시 출조 화면, 셀렉트 티켓, 후원자 안내, 초대·약관, 티켓 도움말 등 곳곳에 남아 있던 예전 슬래시 명령어 안내를 현재 `/설정` 메뉴 경로와 실제 명령어에 맞게 전부 교정했어요.",
                "역할 스튜디오, 동기화 패널, 덱 자동 편성, 미래시 달력, 타인의 삶 선택 메뉴 등 15곳에서 이모지가 두 번 겹쳐 보이던 화면 표시 오류를 깔끔하게 수정했어요.",
                "비활성화된 기능을 즉시 켜기(`ON`) 버튼으로 켤 때 3초 시간 초과가 나지 않도록 응답 처리를 보강하고, 봇 시작 시 파일 점검이 메인 작업을 막지 않도록 개선했어요.",
            ],
        },
        "fixed": [
            "`cogs/roles.py` (`_safe_get_bot_member`, `AttachExistingMessageModal`): `fetch_channel` / `fetch_member` 미처리 예외 10곳 안전 방어 및 `ReactionRoleStudioView` 중복 이모지 버튼 6종 수정",
            "`bot.py` / `economy_core.py` / `cogs/fishing.py` / `cogs/gacha.py` / `cogs/stats.py` / `cogs/help.py` / `README.md`: 제거된 구 슬래시 명령어 안내 문구(`/봇배너`, `/출석`, `/루틴`, `/프세카뽑기`, `/낚시`, `/셀렉트리스트`, `/경제`, `/프로필카드`, `/건의`, `/후원자-관리`, `/티켓`, `/프로세카등록`, `/봇상태`) 및 문서 파일명(`fish_species_db.json.gz`) 전면 현행화",
            "`bot.py` / `cogs/dashboard.py` / `cogs/gacha.py` / `cogs/other_life.py`: 버튼·드롭다운 중복 이모지(`label`+`emoji` 동시 지정) 9종 추가 수정 및 `DisabledFeaturePromptView._on_enable_only` 조기 `safe_defer` 적용",
            "`bot.py` / `core.py` / `economy_core.py` / `cogs/logger.py` / `cogs/dday.py` / `cogs/genshin.py` / `other_life_narratives.py`: `setup_hook` 파일 점검 `asyncio.to_thread` 오프로드 및 `ruff` 정적 경고(`F841`, `B009`, `B010`, `RUF019`, `F541` 75건) 전면 해소",
        ],
    },
    {
        "commit": "0b8782f",
        "date": "2026-12-02",
        "title": "전 기능 UX·안정성 대거 보강: 고위험 버튼 10종 2단계 확인 · 재화/게임 연타 방지 락 확대 · 응답 민감정보 자동 마스킹 · 원신/스타레일 도감 검색 · 조기 응답 처리 강화",
        "user_notes": {
            "added": [
                "실수로 누르기 쉬운 **플레이리스트 삭제/검색 결과 일괄 삭제**, **리마인더 전체 삭제**, **낚시 대회 즉시 정산**, **고정메시지 해제**, **입장 자동역할 해제**, **카운트다운 취소**, **모집 취소**, **서포터 전체 회수**, **깃허브 알림 끄기** 버튼에 15초 2단계 확인 절차를 추가했어요.",
                "원신 · 스타레일 도감 화면에도 **`🔍 도감 검색`** 버튼을 추가해 캐릭터·무기·광추·성유물/유물을 이름으로 바로 찾을 수 있어요.",
            ],
            "fixed": [
                "환전소·주간 추첨·일일 루틴 일괄 수령·주간 미션 수령·개인 농장·공동 농장·펫 돌보기·타인의 삶 버튼에 연타 방지 잠금을 확대해 빠르게 눌러도 중복 처리되지 않아요.",
                "일일 루틴에서 주간 추첨을 열 때 서버 정보가 누락되던 문제를 수정하고, 리마인더 전체 삭제·서포터 관리·가챠 설정·음악 보관함 불러오기 등 시간이 걸리는 버튼에서 3초 만료 오류가 나지 않도록 응답 처리를 보강했어요.",
                "프로세카 카드 보관함에서 필터 결과가 없을 때 전체 보기로 되돌리는 안내 문구를 추가하고, 봇 도움말·초대 카드의 안내 문구를 최신 기능 구성에 맞게 다듬었어요.",
                "봇의 모든 안내·오류 응답에서 토큰이나 민감 정보가 실수로 노출되지 않도록 자동 가림 처리를 강화했어요.",
            ],
        },
        "added": [
            "`core.py` (`SafeView.confirm_destructive_action`, `SafeView.get_action_lock`): 공용 15초 2단계 확인 및 연타 방지 락 헬퍼 도입",
            "`cogs/music.py` / `cogs/dday.py` / `cogs/fishing.py` / `cogs/logger.py` / `cogs/community.py` / `cogs/stats.py`: 파괴적 버튼 10종에 2단계 확인 절차 일괄 적용",
            "`cogs/genshin.py` (`GenshinPokedexSearchModal`), `cogs/hsr.py` (`HSRPokedexSearchModal`): 원신·스타레일 도감 키워드 이름 검색 및 검색 해제 버튼 추가",
        ],
        "fixed": [
            "`core.py` (`safe_send_response`, `safe_edit_response`): 모든 문자열 응답 본문에 `redact_secrets` 자동 마스킹 적용",
            "`cogs/routine.py` / `cogs/life.py` / `cogs/economy.py` / `cogs/other_life.py`: 일괄 수령·환전·추첨·농장·공동농장·펫·타인의 삶 버튼 `get_action_lock` 연타 방지 확대 및 `LotteryStudioView` `guild_id` 전달 누락 수정",
            "`cogs/dday.py` / `cogs/logger.py` / `cogs/stats.py` / `cogs/gacha.py` / `cogs/genshin.py` / `cogs/hsr.py` / `cogs/music.py`: `to_thread` 전 조기 `safe_defer` 보강 및 보관함 0건 필터 복귀 안내 추가",
            "`cogs/help.py` / `cogs/stats.py`: `130+ 기능` -> `90+ 기능`, `4대 팬 시뮬레이터` -> `3대 가챠 · 타인의 인생 시뮬레이터` 안내 문구 현행화",
        ],
    },
    {
        "commit": "e91c550",
        "date": "2026-12-02",
        "title": "이용자 편의성 업그레이드: 출석 후 일일 루틴 바로가기 · 원신/스타레일 보관함 이름 검색 · 기능 검색 인기 키워드 버튼 · 크리스탈 획득 안내 통일",
        "user_notes": {
            "added": [
                "출석체크 완료 화면에 **`🎟️ 주간추첨`**, **`🌾 내 농장`** 바로가기 버튼을 추가해 출석 후 일일 루틴을 한 번에 이어서 진행할 수 있게 되었어요.",
                "원신 · 스타레일 보관함에 **`🔍 이름 검색`** 버튼을 추가해 캐릭터·무기·광추·성유물/유물을 이름으로 바로 찾을 수 있어요.",
                "`/설정` 기능 검색에서 결과가 없을 때 인기 키워드(`출석`, `낚시`, `프로세카`, `티켓`, `날씨`) 원클릭 추천 버튼을 제공해요.",
            ],
            "fixed": [
                "마이세카이 테마·가구 구매 시 크리스탈이 부족하면 무료 획득 경로(출석체크·오늘의 목표·낚시·주간 추첨)를 함께 안내하도록 통일했어요.",
                "`/설정` 기능 검색 안내의 기능 개수 표기를 실제 구성(`90+ 기능`)에 맞게 정리했어요.",
            ],
        },
        "added": [
            "`cogs/dday.py` (`AttendanceQuickActionView`): 출석 결과 하단에 `🎟️ 주간추첨` · `🌾 내 농장` 바로가기 버튼 추가",
            "`cogs/genshin.py` (`GenshinInventorySearchModal`), `cogs/hsr.py` (`HSRInventorySearchModal`): 원신·스타레일 보관함 키워드 이름 검색 및 검색 해제 버튼 추가",
            "`cogs/dashboard.py` (`DashboardFeatureSearchResultView`): 검색 결과 0건 시 원클릭 인기 키워드 5종 버튼 추가",
        ],
        "fixed": [
            "`cogs/gacha.py`: 마이세카이 테마·가구 구매 크리스탈 부족 메시지에 무료 획득처 안내 추가",
            "`cogs/dashboard.py`: `130+ 기능` 잔여 표기를 `90+ 기능`으로 통일",
        ],
    },
    {
        "commit": "6b9f255",
        "date": "2026-12-02",
        "title": "이용자 경험(UX) 마감 개선: 무응답 버튼 오류 배너 제거 · 음악 실패 메시지 비공개 전환 · 임시음성방 초기화 2단계 확인 · 공지 편집기 발송 채널 표시",
        "user_notes": {
            "fixed": [
                "일부 설정·커뮤니티 버튼에서 안내 없이 종료되어 '이 상호작용에 실패했습니다' 배너가 뜨던 구간을 친절한 안내 메시지로 모두 정리했어요.",
                "음악 추천 실패나 음성채널 연결 실패 메시지가 채팅방에 공개로 남지 않고 본인에게만 보이도록 다듬었어요.",
                "임시음성방 자동생성 채널 목록 초기화 버튼에 2단계 확인 절차를 추가하고, 오디오 진단 경로 및 원신·스타레일 가챠 대기 안내 문구를 더 자연스럽게 개선했어요.",
                "`!업뎃공지 수정` 화면 상단에 현재 발송 대상 채널명(`#채널명`)을 함께 표시해 잘못된 채널에 발송하는 실수를 예방했어요.",
            ],
        },
        "fixed": [
            "`cogs/community.py` / `cogs/dashboard.py`: 17개 버튼의 무응답 `if not interaction.guild: return`을 에페메럴 안내 응답으로 교정 + `clear_generators_btn` 권한 안내 및 15초 2단계 확인 추가",
            "`cogs/music.py`: 음악 추천·음성채널 연결 실패 응답에 `ephemeral=True` 적용 및 오디오 진단 안내 경로(`🛠️ 관리자`) 명시",
            "`cogs/genshin.py` / `cogs/hsr.py`: 가챠 연출 인트로 푸터 대기 문구 자연화",
            "`bot.py` (`UpdateNoticeEditView`): 공지 편집 창 헤더에 발송 대상 채널명(`#채널명`) 표시",
        ],
    },
    {
        "commit": "2530977",
        "date": "2026-12-01",
        "title": "!업뎃공지 버전별 선택·수정·개별 발송 지원 추가",
        "user_notes": {
            "added": [
                "`!업뎃공지 수정` 화면에서 드롭다운으로 원하는 버전을 골라 버전별로 공지 문구를 수정하거나 바로 발송할 수 있게 되었어요.",
                "`!업뎃공지 <커밋해시>` / `!업뎃공지 수정 <커밋해시>`로 특정 버전의 공지만 바로 불러오거나 편집할 수 있어요.",
            ],
        },
        "added": [
            "`bot.py` (`UpdateNoticeVersionSelect`, `_save_version_custom_notice_sync`, `update_notice_command`): 버전별 커스텀 공지 저장·초기화·드롭다운 선택 및 개별 버전 발송 지원",
        ],
    },
    {
        "commit": "f00ac32",
        "date": "2026-12-01",
        "title": "!업뎃공지 수정 기능 추가 (봇 주인 전용 모달 편집·즉시 발송·인라인 저장·기본 문구 초기화)",
        "user_notes": {
            "added": [
                "`!업뎃공지 수정` 명령어로 봇 주인이 공지 문구를 직접 편집·미리보기하고 바로 발송하거나 기본 문구로 초기화할 수 있게 되었어요.",
            ],
        },
        "added": [
            "`bot.py` (`UpdateNoticeEditModal`, `UpdateNoticeEditView`, `update_notice_command`): `!업뎃공지 수정`(모달 편집 + 즉시 발송), `!업뎃공지 수정 <내용>`(인라인 저장), `!업뎃공지 초기화` 지원 추가",
        ],
    },
    {
        "commit": "d40c851",
        "date": "2026-12-01",
        "title": "상호작용 UX·안정성 고도화: 고위험 버튼 2단계 확인 · 연타 방지 락 · View/Modal 오류 마스킹 통일 · 프로필 조회 소유자 보호",
        "user_notes": {
            "added": [
                "실수로 누르기 쉬운 **티켓 영구 삭제**, **낚시 미잠금 전체판매**, **카운트다운 전체 취소**, **수동 비상잠금**, **내 생일 삭제** 버튼에 2단계 확인 절차를 추가했어요.",
            ],
            "fixed": [
                "농장 씨앗 구매·프로필 테마 변경·타인의 삶 선택지 버튼을 빠르게 연타할 때 중복 처리되지 않도록 보호 장치를 추가했어요.",
                "카운트다운 전체 취소 후 화면 갱신 오류를 수정하고, 버튼·모달 오류 안내 문구를 더 안전하고 깔끔하게 통일했어요.",
                "다른 사람의 프로필 조회 메뉴 드롭다운을 본인이 아닌 다른 멤버가 조작하지 못하도록 보호했어요.",
            ],
        },
        "added": [
            "`cogs/tickets.py` (`TicketDeleteConfirmView`): 티켓 채널 영구 삭제 전 담당자 2단계 확인 뷰 추가",
            "`cogs/fishing.py` / `cogs/community.py` / `cogs/dday.py`: `미잠금 전체판매`, `카운트다운 전체 취소`, `수동 비상잠금`, `내 생일 삭제` 버튼 15초 2단계 확인 추가",
            "`cogs/life.py` / `cogs/economy.py` / `cogs/other_life.py`: 뷰 단위 `_action_lock` 연타 방지 락 추가",
        ],
        "fixed": [
            "`core.py` (`SafeView.on_error`, `SafeModal.on_error`): 권한/만료/429 오류 분류 통일 및 `redact_secrets` 민감정보 마스킹 적용",
            "`cogs/community.py` (`cancel_all_btn`): `safe_defer(interaction)`로 교정해 취소 후 패널 갱신 정상화",
            "`cogs/stats.py` (`UserProfileInspectView`): `interaction_check` 추가해 명령어 실행 본인만 조작하도록 보호",
        ],
    },
    {
        "commit": "90901a9",
        "date": "2026-12-01",
        "title": "!업뎃공지 미공지 이력 자동 누적 기능 추가 (이전 공지 흔적이 없거나 여러 업데이트가 쌓인 경우 통합 안내)",
        "user_notes": {
            "added": [
                "`!업뎃공지` 실행 시 해당 서버에 이전 공지 기록이 없거나 여러 업데이트가 쌓여 있으면, 놓친 이전 변경 사항까지 한 번에 묶어서 안내하도록 개선했어요.",
            ],
        },
        "added": [
            "`bot.py` (`select_unannounced_update_entries`, `update_notice_command`): 서버별 마지막 공지 커밋 SHA를 기록해, 공지 이력이 없거나 미공지 업데이트가 누적된 경우 이전 변경 사항을 자동으로 통합 출력",
        ],
        "fixed": [
            "`bot.py` (`build_user_update_notice_text`): 여러 업데이트 통합 안내 시 중복 항목 자동 제거",
        ],
    },
    {
        "commit": "b811462",
        "date": "2026-12-01",
        "title": "성능·품질 마감 업그레이드: 공용 HTTP 커넥션 풀링 · 3초 타임아웃 방어 · 메모리/린트 정리 · 핵심 기능 단위 테스트 확장",
        "user_notes": {
            "fixed": [
                "날씨·음악 추천·원신·스타레일·서버 저장 등 외부 요청에 공용 연결 풀링을 적용해 전반적인 응답 속도를 높였어요.",
                "링크 미리보기 삭제 버튼과 반응역할 권한 점검 버튼이 네트워크 지연 시에도 타임아웃되지 않도록 보강했어요.",
                "커뮤니티·이모지 확대 모듈의 장기 메모리 정리와 코드 품질·자동 테스트 범위를 확대했어요.",
            ],
        },
        "added": [
            "`core.py` (`_PooledRequestsProxy`): `core`·`genshin_core`·`hsr_core` 공용 스레드별 `requests.Session` 커넥션 풀링 적용",
            "`tests/test_core_invariants.py`: 공용 HTTP 풀링·커뮤니티 링크 보정·티켓·농장·타인의 삶 단위 테스트 추가 (총 13개)",
        ],
        "fixed": [
            "`cogs/community.py` (`LinkCleanupView.delete_btn`), `cogs/roles.py` (`check_perms_btn`): 네트워크 조회 전 `safe_defer(ephemeral=True)` 선행 호출로 3초 타임아웃 방지",
            "`cogs/community.py` (`cog_unload`), `cogs/emoji_upscale.py` (`cog_unload`): 언로드 시 락·타임스탬프·`_CDN_SEMAPHORES` 캐시 정리",
            "`bot.py` / `core.py` / `cogs/fishing.py` / `cogs/roles.py` / `economy_core.py` / `fishing_core.py`: `ruff B007` 미사용 루프 변수 19건 전수 정리",
        ],
    },
    {
        "commit": "98066c5",
        "date": "2026-12-01",
        "title": "전 기능 품질·안정성 종합 업그레이드: 스케줄러 예외 방어 · 종료/재시작 안전 정리 · 스터디 음소거 자동 해제 · 공용 HTTP 세션 · /봇상태 진단 보강",
        "user_notes": {
            "added": [
                "`/봇상태` 진단 화면에서 자동 알림 스케줄러 가동 현황과 로컬 DB 자동 백업 상태를 한눈에 확인할 수 있게 되었어요.",
            ],
            "fixed": [
                "자정 디데이·아침 음악·예약 알림·24/7 음악 워치독에 예외 방어를 적용해 일시적인 오류로 알림이 멈추지 않도록 강화했어요.",
                "봇이 업데이트나 재시작될 때 최근 서버 활동 통계가 유실되지 않고, 진행 중이던 뽀모도로·하드코어 스터디 참가자의 음성 음소거도 자동으로 해제되도록 개선했어요.",
                "삭제된 디데이 전광판 채널이 자동 정리되고, 디데이 권한 오류가 다른 서버 알림 채널로 잘못 전송되지 않도록 분리했어요.",
                "명령어 입력 오류 안내를 더 이해하기 쉬운 한국어로 정리하고, SNS 링크 미리보기·이모지 확대·장기 메모리 관리를 최적화했어요.",
            ],
        },
        "added": [
            "`cogs/stats.py` (`_build_scheduler_and_backup_diagnostics`): `/봇상태`에 백그라운드 스케줄러 7종 가동 여부 및 로컬 DB `.bak` 백업 진단 추가",
            "`bot.py` (`execute_github_update`): `!업데이트` 시 `requirements.txt` 변경 감지되면 `pip install -r requirements.txt` 자동 실행",
            "`cogs/dday.py` (`cleanup_active_study_sessions`, `on_guild_channel_delete`): 종료·리로드 시 스터디 음소거 자동 복구 및 삭제된 디데이 채널 자동 정리",
            "`cogs/music.py` (`cleanup_guild_voice_player`): 서버 퇴장 시 `_VOICE_PLAYERS` 메모리 정리",
        ],
        "fixed": [
            "`bot.py` / `cogs/music.py`: `midnight_tasks`, `morning_music_alert`, `custom_music_schedules_loop`, `morning_text_alert`, `_voice_247_watchdog`에 `.error` 핸들러 및 예외 방어 추가",
            "`bot.py` (`prepare_for_shutdown_or_restart`): 종료·재시작 직전 통계 버퍼 플러시·스터디 음소거 복구·SNS HTTP 세션 종료·내장 웹 서버 `cleanup()`·DB 저장 일괄 실행",
            "`bot.py` (`update_all_dday_channels`, `on_app_command_error`, `on_command_error`): 디데이 권한 오류 서버별 격리 및 오류 메시지 한국어화·민감정보 마스킹",
            "`sns_embed_core.py` / `cogs/emoji_upscale.py`: SNS 미리보기 공용 `aiohttp.ClientSession` 재사용 및 이모지 확대 `_CDN_SHARED_SESSION` 언로드 정리",
            "`cogs/stats.py` / `cogs/fishing.py` / `cogs/community.py` / `cogs/logger.py` / `.gitignore`: `cog_unload` 통계·낚시 태스크 정리, 장기 캐시 상한 추가, `.bak.*`/`.tmp` 무시 등록",
        ],
    },
    {
        "commit": "df81739",
        "date": "2026-12-01",
        "title": "운영 안정성 보강: DB 손상 자동 백업 복구 · 안전 종료 데이터 플러시 · 빈 음성채널 유휴 퇴장 · yt-dlp 타임아웃 · 이모지 공유 세션 재사용",
        "user_notes": {
            "fixed": [
                "서버 재시작이나 예기치 않은 종료 시에도 최근 활동 데이터가 유실되지 않도록 자동 저장·백업 복구 시스템을 강화했어요.",
                "음악 재생이 끝난 뒤 음성채널에 멤버가 모두 나가면 24/7 모드가 꺼진 서버에서 봇이 자동으로 퇴장하도록 개선했어요.",
                "외부 음악 링크 불러오기와 커스텀 이모지 확대 처리 속도와 안정성을 높였어요.",
            ],
        },
        "added": [
            "`core.py` (`_load_local_file_safely`): 로컬 DB 손상 시 `.bak.1`~`.bak.3` 롤링 백업에서 자동 복구하는 폴백 추가",
            "`bot.py` (`NorosiBot.close`): 봇 종료(`SIGTERM`/`SIGINT`/`systemctl restart`) 시 `core.flush_pending_saves()` 자동 실행",
        ],
        "fixed": [
            "`cogs/music.py` (`on_voice_state_update`): 24/7 모드가 꺼진 서버에서 재생 종료·대기 상태로 빈 음성채널에 남아 있던 경우에도 5초 후 자동 퇴장하도록 보완",
            "`core.py` (`fetch_soundcloud_track_sync`, `fetch_youtube_track_sync`): `yt-dlp` 추출 옵션에 `socket_timeout: 12` 추가",
            "`cogs/emoji_upscale.py`: 아바타 다운로드 및 URL 검증 헬퍼가 매 호출마다 새 `aiohttp.ClientSession`을 생성하던 구조를 공유 세션(`_get_cdn_shared_session`) 재사용으로 개선",
        ],
    },
    {
        "commit": "a48ea9e",
        "date": "2026-12-01",
        "title": "!업뎃공지 메시지에 디스코드 마크다운 문법(## 제목 · ### 소제목 · - 목록 · > 인용구 · -# 서브텍스트) 적용",
        "user_notes": {
            "added": [
                "`/설정` ➔ `👤 개인 2p` ➔ `👜 낚시 가방 & 퀘스트`에서 친구와 무료로 겨루는 **1:1 대물 낚시 대결**을 바로 시작할 수 있게 되었어요.",
                "오늘의 일일 루틴 화면에 **주간 무료 행운 추첨** 바로가기 버튼이 추가되었어요.",
            ],
            "fixed": [
                "프로세카 ★4 카드 결과 하단에 성급이 잘못 표시되던 오류와 생일 배너 제목·카드 통계 중복 집계 오류를 수정했어요.",
                "프로세카 미래시 일정의 유닛·블룸 페스·테마곡 정보를 실제 공식 일정에 맞게 정확히 교정했어요.",
                "스타레일 `/설정` 광추 10연차 버튼이 캐릭터 워프로 실행되던 오류와 배너 명칭을 바로잡았어요.",
                "`/데이터삭제` 및 `/서버데이터삭제` 실행 시 낚시·농장·타인의 삶 기록까지 빠짐없이 정리되도록 보강했어요.",
            ],
            "changed": [
                "음성 오디오 진단 기능은 서버 관리자 전용 메뉴로 옮기고, 일반 음악 페이지에 **내 임시음성방 리모컨**을 바로 배치했어요.",
                "36,700종 낚시 어종 DB를 압축 최적화하고 서버 데이터 자동 백업 시스템을 추가해 전반적인 속도와 안정성을 높였어요.",
            ],
        },
        "changed": [
            "`bot.py` (`build_user_update_notice_text`): `!업뎃공지` 출력에 디스코드 네이티브 마크다운 문법(`##` 제목, `###` 섹션, `-` 불릿 목록, `>` 인용구, `-#` 서브텍스트)을 적용해 가독성 향상",
        ],
    },
    {
        "commit": "f635007",
        "date": "2026-12-01",
        "title": "이용자용 업데이트 공지(!업뎃공지) 추가 · 로컬 DB 자동 롤링 백업 · 멀티서버 초기화 격리 · 어종 DB gzip 압축(23MB→1.7MB) · CI 단위 테스트 연동",
        "user_notes": {
            "added": [
                "`/설정` ➔ `👤 개인 2p` ➔ `👜 낚시 가방 & 퀘스트`에서 친구와 무료로 겨루는 **1:1 대물 낚시 대결**을 바로 시작할 수 있게 되었어요.",
                "오늘의 일일 루틴 화면에 **주간 무료 행운 추첨** 바로가기 버튼이 추가되었어요.",
            ],
            "fixed": [
                "프로세카 ★4 카드 결과 하단에 성급이 잘못 표시되던 오류와 생일 배너 제목·카드 통계 중복 집계 오류를 수정했어요.",
                "프로세카 미래시 일정의 유닛·블룸 페스·테마곡 정보를 실제 공식 일정에 맞게 정확히 교정했어요.",
                "스타레일 `/설정` 광추 10연차 버튼이 캐릭터 워프로 실행되던 오류와 배너 명칭을 바로잡았어요.",
                "`/데이터삭제` 및 `/서버데이터삭제` 실행 시 낚시·농장·타인의 삶 기록까지 빠짐없이 정리되도록 보강했어요.",
            ],
            "changed": [
                "음성 오디오 진단 기능은 서버 관리자 전용 메뉴로 옮기고, 일반 음악 페이지에 **내 임시음성방 리모컨**을 바로 배치했어요.",
                "36,700종 낚시 어종 DB를 압축 최적화하고 서버 데이터 자동 백업 시스템을 추가해 전반적인 속도와 안정성을 높였어요.",
            ],
        },
        "added": [
            "`bot.py` (`!업뎃공지`, `build_user_update_notice_text`): 봇 주인이 `!업뎃공지 [개수]` 입력 시 최근 업데이트 내용을 일반 이용자가 이해하기 쉬운 평문 공지 메시지로 즉시 출력하는 명령어 추가 (`version_info.py` `user_notes` 우선 사용 + 기술 용어 자동 정제 폴백)",
            "`core.py` (`_rotate_local_data_backup`): 로컬 DB 저장 시 10분 주기로 직전 정상본을 `.bak.1`~`.bak.3`로 자동 롤링 백업하여 장애 시 복구 안전성 강화",
            "`.github/workflows/deploy.yml`: GitHub Actions CI 검증 단계에 `python -m unittest discover -s tests -v` 자동 실행 연동",
        ],
        "fixed": [
            "`core.py`, `cogs/dday.py` (`reset_dday_and_music_data`, `ResetConfirmView`): `guild_id` 지정 시 현재 서버의 D-Day·음악 설정만 격리 초기화하도록 멀티서버 안전성 보강",
        ],
        "changed": [
            "`fishing_core.py`, `fish_species_db.json.gz`: 23MB 어종 JSON을 `1.7MB` gzip(`.json.gz`)으로 압축 전환(92% 용량 절감) 및 `.json.gz`/`.json` 양쪽 호환 로더 적용",
        ],
    },
    {
        "commit": "0168a4c",
        "date": "2026-12-01",
        "title": "전반 구조·안정성·운영 개선: 데이터 삭제 누락 복구 · 낚시 대결·블랙리스트 UI 추가 · 오디오 진단 관리자 제한 · 메모리 캐시 상한 및 단위 테스트 구축",
        "user_notes": {
            "added": [
                "`/설정` 낚시 메뉴에서 멤버를 골라 바로 **1:1 대물 낚시 대결**을 신청할 수 있어요.",
                "일일 루틴 화면에서 **주간 무료 행운 추첨**으로 바로 이동할 수 있는 버튼이 생겼어요.",
            ],
            "fixed": [
                "`/데이터삭제`와 `/서버데이터삭제`에서 낚시·농장·타인의 삶 데이터가 누락 없이 모두 삭제되도록 개선했어요.",
                "장시간 운영 시 메모리가 쌓이지 않도록 내부 캐시를 최적화했어요.",
            ],
            "changed": [
                "일반 음악 메뉴에 **내 임시음성방 리모컨**을 배치하고, 오디오 진단 기능은 서버 관리자 전용으로 옮겼어요.",
            ],
        },
        "added": [
            "`cogs/dashboard.py` (`FishingDuelTargetSelectView`, `_sub_fishing_duel`): `/설정` (`👤 개인 2p` ➔ `👜 낚시 가방 & 퀘스트`)에 **`⚔️ 1:1 대물 낚시 대결 (무료 친선)`** 버튼 및 상대 멤버 선택 UI를 추가하여 프루닝으로 도달 불가하던 낚시 대결 기능 복구",
            "`cogs/dashboard.py` (`OwnerBlacklistManageView`, `OwnerBlacklistModal`, `_sub_owner_blacklist_manage`): `/설정` (`⚙️ 고급 4p` ➔ `💾 백업 & 동기화`)에 봇 주인 전용 **`🚫 유저·서버 차단 관리 (블랙리스트)`** 인터랙티브 제어판 추가",
            "`cogs/routine.py` (`DailyRoutineHubView`): 중복 배치돼 있던 출석 버튼을 정리하고 **`🎟️ 주간 무료 추첨`** 바로가기 버튼 추가",
            "`tests/test_core_invariants.py`: 프로세카 희귀도/미래시, 경제 통계, 유저·서버 영구 삭제, 배너 키 정합성을 검증하는 무네트워크 자동화 단위 테스트 구축",
        ],
        "fixed": [
            "`core.py` (`delete_all_user_data`, `delete_all_guild_data`): `/데이터삭제` 시 길드별 중첩 저장되는 낚시(`fishing_users`)·생활(`life_users`)·타인의 삶(`other_life_users`) 및 레거시 `user_todos`가 삭제되지 않던 누락 수정, 및 `/서버데이터삭제` 시 `fishing_*`, `*_hall_of_fame`, `life_users`, `other_life_users`, `github_webhook_configs`까지 완전 파기되도록 보강",
            "`core.py`, `.env.example`, `deploy/.env.example.txt`: Spotify 환경변수 `SPOTIPY_CLIENT_*` / `SPOTIFY_CLIENT_*` 양쪽 호환 지원 및 `FIREBASE_CREDENTIALS`, `YTDLP_COOKIES_FILE` 템플릿 보완",
            "`fishing_core.py`, `economy_core.py`, `genshin_core.py`, `hsr_core.py`, `cogs/emoji_upscale.py`: 24/7 장기 운영 시 무한 증가하던 쿨타임·PIL 배경·아바타 상태 전역 캐시(`FISHING_CAST_COOLDOWN`, `_BOSS_ATTACK_LAST`, `_PROFILE_BG_CACHE`, `_GENSHIN_*_BG_CACHE`, `_HSR_*_BG_CACHE`, `_WEBHOOK_UPLOADED_AVATAR_STATE`)에 만료 정리 및 최대 크기 상한 적용",
        ],
        "changed": [
            "`cogs/dashboard.py`, `core.py`, `cogs/help.py`, `README.md`: `440Hz 음성 오디오 진단`을 일반 유저 화면(`일반 2p`)에서 서버 관리자 전용(`⚙️ 고급 3p` ➔ `🌅 음악 스케줄러`)으로 이동·권한 검증 추가하고 `일반 2p`에 `🎛️ 내 임시음성방 리모컨` 배치, 미사용 데드 콜백(`_act_admin_role_list`, `_sub_owner_term_bind`) 및 불필요한 `package.json` 제거, `/도움말` 낚시 경로 및 `/설정` 이용 안내 현행화",
        ],
    },
    {
        "commit": "0cf568b",
        "date": "2026-12-01",
        "title": "실제 데이터·구현과 안내·표기 불일치 전수 해결 (프로세카 가챠 ★5 오표기·미래시 17개 이벤트·생일 중복집계·스타레일 광추 워프 키 오류 등)",
        "user_notes": {
            "fixed": [
                "프로세카 ★4 카드 결과 하단에 ★5로 잘못 표시되던 오류와 생일 배너 결과 제목 오류를 수정했어요.",
                "프로세카 미래시 이벤트 17종의 유닛·블룸 페스 여부·테마곡을 실제 공식 일정에 맞게 교정했어요.",
                "프로세카 생일 카드가 ★4 보유 수에 중복 집계되던 통계 오류를 바로잡았어요.",
                "스타레일 `/설정` 광추 10연차 버튼이 캐릭터 워프로 실행되던 오류와 배너명을 수정했어요.",
            ],
            "changed": [
                "프로세카 3D 의상실 라이브 시너지 안내, 세카이 라이브 7회 스탬프 표기 및 각종 안내 문구를 실제 기능과 일치하도록 정리했어요.",
            ],
        },
        "fixed": [
            "`cogs/gacha.py` (`_build_gacha_result_payload`): 내부 정렬용 `star_num=5`를 그대로 출력해 모든 ★4 카드 푸터에 `★5`가 표시되던 치명 오표기를 `core.get_card_rarity_short_label(c)`로 수정하여 `★4` 및 `🎂 생일 한정`이 정확히 표시되도록 복구",
            "`core.py` (`BUILTIN_FORECAST_EVENTS`): 프로세카 내장 미래시 17개 이벤트(`id=184~201`)의 잘못된 유닛 배정(15건), 누락된 블룸 페스 플래그(`id=200` `is_fes=True`), 임의 작성된 테마곡을 실제 일섭 공식 데이터 기준으로 전량 교정 및 속성 아이콘 정규화",
            "`economy_core.py` (`collect_user_unified_stats`), `cogs/gacha.py` (`my_profile_cmd`), `cogs/dashboard.py`: 프로세카 `🎀생일` 카드가 `sekai_star4`에 중복 집계되던 통계 오류 수정 및 5인 덱 조회 경로를 `prof.get('deck') or g_user.get('deck')`로 통일",
            "`cogs/dashboard.py` (`hsr_banner_hub`): `/설정` 스타레일 광추 10연차 버튼이 존재하지 않는 키 `'lightcone'`을 전달해 캐릭터 워프 ①(`char1`)로 폴백 실행되던 실제 버그를 `'lc'`로 수정하고, 배너 명칭을 실제 DB(`빛의 자취`, `뭇별의 워프`)와 일치화",
            "`cogs/gacha.py` (`build_gacha_pull_embed`, `set_pickup_cmd`, `CharacterCostumeWardrobeView`): 생일 배너에서 일반 ★4만 등장해도 `생일 카드 등장!`이 출력되던 제목 오류 수정, 페스·생일 배너의 한정 자동 포함 및 생일 80% 배분 규칙 정확 반영, 3D 의상실 한정 헤어(한정 카드 한정) 및 라이브 시너지(`+5%` 기본 / 어나더 컬러 `+10%`) 안내 교정",
        ],
        "changed": [
            "`core.py`, `cogs/gacha.py`, `cogs/dashboard.py`: 프로세카 배너(`★4·생일 3.0%` · `6.0%` · `3.5%`) 및 50pt/100pt 보너스 게이지(`★4·생일`) 표기 통일, 세카이 라이브 `7일 스탬프` -> `7회 스탬프` 정정, `/중복카드변환` 다중 선택 안내 반영 및 구버전 `/설정` 버튼·카테고리 안내 경로 24건 최신화",
            "`cogs/dashboard.py`, `cogs/help.py`, `bot.py`, `deploy/force_resync.py`, `economy_core.py`, `cogs/emoji_upscale.py`, `README.md`: 감사 로그 세부 항목(`36개` -> `35개`), 크로스 기능 업적(`12종` -> `13종`), 핵심 슬래시 명령어(`3종/6종` -> `7종`), 가챠 분류(`4대 가챠` -> `3대 가챠`), `/링크미리보기 설정` 명령어명, `주간 무료 행운 추첨`, `SHA-256 ETag`, 프로세카 한섭 실시간 이벤트 자동 연동 설명 등 전 모듈 수치·명칭 정합성 통일",
        ],
    },
    {
        "commit": "a31b03a",
        "date": "2026-12-01",
        "title": "전 기능·상호작용 종합 전수 점검: 치명 런타임 크래시 9건 수정 · safe_edit_response 초기화/embeds 복구 · 즐겨찾기 27종 전체 선택 및 문구 정합성 통일",
        "fixed": [
            "`core.py` (`safe_edit_response`): `embeds` 키워드 미지원으로 프로세카 가챠 결과·보관함의 `[🌸 특훈 전]`, `[✨ 특훈 후]`, `[🖼️ 전·후 동시]`, `[💫 3성일러 ON/OFF]`, `[🔓 카드 잠금]` 버튼 클릭 시 즉시 `TypeError` 크래시가 발생하던 버그 수정, 및 `discord.utils.MISSING` 센티널 도입으로 `view=None`/`embed=None`/`content=None` 전달 시 버튼·임베드·본문이 실제로 정상 제거되도록 전 코그 40+ 호출처 일괄 복구",
            "`cogs/dashboard.py`, `cogs/stats.py`: `/설정`의 `[🤖 봇 초대]`, `[📜 약관·개인정보]`, `[🗑️ 데이터 삭제]`, `[🗑️ 서버 전체 데이터 영구 파기]`, `[👥 티켓 멤버 추가/제거]`, `[🎭 반응역할 목록(폴백)]` 클릭 시 발생하던 인자 불일치·미존재 속성/메서드(`build_embed`, `_get_guild_ticket_cfg`) 런타임 크래시 6건 전면 수정 및 서버 데이터 파기 관리자 권한 검증 강화",
            "`cogs/economy.py` (`ProfileCardView.title_shop_btn`): `/프로필카드` 하단 `[🏷️ 칭호·배지 상점]` 버튼 클릭 시 잘못된 함수 시그니처 호출로 발생하던 `TypeError` 크래시 수정",
            "`bot.py`, `core.py` (`!후원자등록`, `!후원자해제`, `set_user_supporter_status`): 필수 인자 누락으로 발생하던 `TypeError` 크래시 수정 및 하위 호환 안전 처리 추가",
            "`cogs/dashboard.py` (`HomeShortcutEditView`): 즐겨찾기 단축바 카탈로그(27종)가 디스코드 드롭다운 25개 제한으로 잘려 `🔍 기능 검색`·`🏅 업적 뱃지`를 선택할 수 없던 문제를 2단 드롭다운(합산 최대 5개)으로 개편하여 27종 전체 선택 복구",
            "`cogs/gacha.py` (`CardIllustToggleView`): 동일 행에 중복 배치돼 있던 마스터 랭크 버튼(`🏆 MR 돌파` / `🏆 마스터 랭크`) 1개로 통합 및 봇 재시작 후 `🖼️ 전·후 동시` 모드 복원 누락 수정",
            "`cogs/stats.py` (`SupporterManageView`), `core.py` (`GUILD_FEATURE_CATALOG`, `SYSTEM_ALWAYS_ON_CALLBACK_NAMES`): `SupporterManageView.interaction_check`의 `super().interaction_check()` 누락 보완, `_sub_ticket_delete_current` 기능 토글 매핑 추가 및 법적 안내·데이터 삭제 콜백 항상 활성 보호",
        ],
        "changed": [
            "`cogs/help.py`, `cogs/dashboard.py`, `cogs/economy.py`, `bot.py`, `README.md`, `core.py`, `fishing_core.py`, `cogs/fishing.py`, `cogs/music.py`: 서버 기능 ON/OFF 제어판 수치(`13개 모듈 / 77개 세부 기능`), 핵심 슬래시 7종 안내, `!후원자-관리` 진입 경로, `중복카드 선택·일괄환전` 표기, 잔존 `복권/잭팟` 문구(`주간 무료 행운 추첨`) 및 부자연스러운 조사(`을(를)`, `이(가)`, `은(는)`, `(으)로`) 전량 정비",
        ],
    },
    {
        "commit": "b45271e",
        "date": "2026-12-01",
        "title": "티켓 권한 안내 문구 Discord Markdown 볼드 렌더링 오류 수정 및 GitHub Actions CI 통과 복구",
        "fixed": [
            "`cogs/tickets.py`, `cogs/dashboard.py`: CommonMark 볼드 닫힘 규칙(`BOLD_CLOSE_FLANK`) 위반으로 디스코드에서 `**` 기호가 그대로 노출되고 GitHub Actions CI(`scripts/ci_check.py`)가 실패하던 티켓 권한 안내 문구 13곳을 정상 렌더링되도록 수정",
        ],
    },
    {
        "commit": "4f1a3bf",
        "date": "2026-11-30",
        "title": "퍼블릭 봇 & 후원 운영 법적 컴플라이언스 개편 · 통합 PNG 프로필 카드 전면 리뉴얼 · 전 기능 가독성 개선 · 서버 기능 ON/OFF 제어판 · 7대 감사로그 & 고정메시지 임베드 토글 · SHA-256 보안 강화",
        "added": [
            "`core.py`, `cogs/stats.py`, `economy_core.py`, `bot.py`: **퍼블릭 멀티서버 배포 및 합법 후원 운영을 위한 필수 명령어(`/초대`, `/후원`, `/약관`, `/데이터삭제`, `/서버데이터삭제`) 및 후원자 전용 치장 보상(`💖 [봉화 후원자]` 칭호 · `💖 봉화 후원자` 로즈골드 배지) 추가** — 4탭 인터랙티브 약관 뷰(`이용약관`, `개인정보 처리방침`, `저작권·팬 시뮬레이터 면책`, `건전 운영·RMT 금지`), 개인/서버 데이터 원클릭 영구 파기(잊힐 권리 보장), 신규 서버 초대 온보딩 가이드(`on_guild_join`) 및 봇주인 전용 후원자/블랙리스트 관리 명령어(`!후원자등록`, `!후원자해제`, `!차단유저`, `!차단서버`) 탑재",
            "`economy_core.py` & `cogs/economy.py` (`render_unified_profile_card_png`, `collect_user_unified_stats`, `ProfileCardView`): **`/프로필카드` 통합 PNG 프로필 카드(1120×780) 전면 리뉴얼 및 하단 원클릭 액션 바(`🔄 카드 새로고침`, `🏷️ 칭호·배지 상점`, `💖 최애(오시) 설정`, `🎸 프세카 상세 프로필`, `🏆 수집품 쇼케이스`) 추가** — 종합 티어 랭크(`RANK S+`~`C`), 벡터 크리스탈(`CR`)·골드(`G`) 아이콘 및 순자산·칭호 요약 바, 파트너(`♥ 파트너`)·오시(`★ 최애`) 칩, 업적 달성 프로그레스 바 & 라운드 배지 칩, 프로세카·원신·스타레일·낚시·생활 통계 실시간 연동",
            "`core.py` & `cogs/dashboard.py` (`GuildFeatureToggleView`): `/설정` ➔ `⚙️ 고급 1p`에 서버 관리자 전용 **`[🎛️ 서버 기능 ON/OFF]`** 통합 제어판 추가 — 16개 모듈 단위 및 84개 세부 기능 단위로 개별 ON/OFF 토글 지원(기본 OFF 서버 자동화 7종 제외 전체 기본 ON, 비활성화된 버튼 `[OFF]` 표시 및 클릭 안내 전송, 👑 봇주인 전용 기능 변경 불가 보호)",
            "`cogs/logger.py` & `core.py`: **7대 카테고리(`Mod/Admin`, `Channels`, `Messages`, `Members`, `Voice`, `Roles`, `Server`)별 전용 로그 채널 지정 · 카테고리별 ON/OFF · 36개 세부 감지 항목 개별 ON/OFF 상세 설정** 지원 및 최신 디스코드 감사 로그 전면 반영",
            "`community_core.py` & `cogs/community.py` (`StickyDetailConfigView`, `StickyConfigModal`, `sticky_set_cmd`): 자동 고정 메시지(Sticky)를 **컬러 임베드 박스(`🪪 임베드: ON`)** 로 보낼지 **일반 채팅 텍스트(`📝 임베드: OFF (일반채팅)`)** 로 보낼지 선택·실시간 전환할 수 있는 기능 추가",
        ],
        "changed": [
            "**사행성(베팅·복권) 완전 제거 및 100% 무료 친선/응모 모드 전환 (`economy_core.py`, `cogs/economy.py`, `cogs/stats.py`, `routine_core.py`, `cogs/routine.py`, `fishing_core.py`, `cogs/fishing.py`)**: 게임산업법 사행성 우려 방지를 위해 주간 유료 복권(100💎)을 **100% 무료 주간 행운 추첨(회차당 최대 5장 무료 응모)** 으로 전환하고, `/러시안룰렛`·`/낚시 대결`·`주사위 대결`의 재화(크리스탈/골드) 판돈 베팅을 전면 폐지하여 100% 무료 친선/벌칙 서바이벌 모드로 개편",
            "**비공식 무료 팬 시뮬레이터 면책 & 현금거래(RMT) 원천 차단 (`core.py`, `cogs/gacha.py`, `cogs/genshin.py`, `cogs/hsr.py`, `cogs/music.py`)**: 모든 가챠·음원 추천 임베드에 원저작사 비제휴·비영리 면책 고지(`FAN_SIMULATOR_DISCLAIMER`, `MUSIC_COPYRIGHT_DISCLAIMER`)를 명시하고, `/경제 송금`에 발신자·수신자 양방향 일일 한도(`5,000 CR`)와 수수료 전액 소각(Burn) 및 현금거래 금지 경고(`ANTI_RMT_WARNING`)를 적용",
            "**전체 18개 기능 모듈(`cogs/*.py`) 및 `/설정` 대시보드 가독성 전면 개선**: 모든 기능의 확률·쿨타임·수치·규칙·옵션 데이터는 100% 보존하면서, `/설정` 홈 화면의 4대 카테고리 페이지별 불릿 구조화, 카테고리 페이지의 1줄 압축 레이아웃, 3단계 세부 제어판의 2열 요약 배치 및 중복 권한 태그·불필요한 구분선·반복 푸터를 일괄 정리",
            "`cogs/logger.py`: 기존의 상세/요약 모드 구분을 없애고 표준 서버 로그 양식으로 일원화하며, **봇/웹훅 메시지 삭제는 서버 로그에서 자동 제외**하고 멤버 공지 권고 안내를 추가",
            "`cogs/help.py`, `package.json`, `README.md`: `/설정` 빠른 페이지 이동 버튼(`1p`~`4p`), 퍼블릭 필수 명령어(`/초대`, `/후원`, `/약관`, `/데이터삭제`, `/서버데이터삭제`), 서버 기능 ON/OFF 제어판 등 실제 UI와 안내 문서 최신화 및 Trust 보안 검증 배지 추가",
        ],
        "fixed": [
            "`core.py` & `cogs/dashboard.py` (`MasterDashboardView`, `GuildFeatureToggleView`, `reconstruct_safe_view`, `_auto_restore_view_state`): `/설정` 대시보드의 빠른 페이지 이동 버튼(`1p`~`4p`), 16개 모듈 카운트 동기화, 재시작·핫리로드 후 모든 `SafeView`의 메시지 기반 상태 복원(`_restore_from_message` 및 범용 페이지/드롭다운 자동 복원 폴백)과 `super().interaction_check` 호출 무결성 보장",
            "`cogs/*.py` & `core.py` (`safe_edit_response`, `SafeModal`): 전체 코그의 `interaction.edit_original_response` 직접 호출(170곳)을 **`core.safe_edit_response`** 로 일원화하여 15분 웹훅 토큰 만료 및 `10062 Unknown Interaction` 발생 시에도 채널 메시지 직접 수정으로 안전하게 폴백하고, 모든 모달을 `core.SafeModal`로 통일",
            "`bot.py` (`OwnerVersionChangelogView`) & `core.py` (`_prune_suppressed_delete_logs`): `!버전` 변경 기록 열람 시 `version_info.py`의 `fixed`(`🔧 버그 수정 및 안정화`) 항목 표시 지원 및 삭제 로그 억제 캐시 즉시 정리(GC) 적용",
        ],
        "security": [
            "`core.py` & `bot.py`: 글로벌 슬래시 인터랙션 및 모든 `SafeView` 버튼/드롭다운에 유저·서버 블랙리스트 차단 가드(`is_user_blacklisted`, `is_guild_blacklisted`) 적용 및 외부 서버에서의 봇 주인 전용 민감 명령어·VM 터미널 로그 완전 격리",
            "`cogs/emoji_upscale.py`, `fishing_core.py`, `scripts/build_fish_db.py`: 약한 해시 알고리즘(`SHA-1`, `MD5`) 호출을 모두 **`hashlib.sha256`** 으로 교체하여 SAST 암호화 보안 기준 준수",
        ],
    },
    {
        "commit": "18b121b",
        "date": "2026-11-27",
        "title": "환영·작별 임베드 제목 커스텀·숨김(삭제) 및 카드 이미지 안 환영·작별 멘트 개별 편집 지원",
        "added": [
            "`community_core.py` (`get_welcome_config`, `save_welcome_config`, `render_welcome_banner_png`, `normalize_welcome_embed_title`) & `cogs/community.py` (`WelcomeTemplateModal`, `WelcomeBannerCardModal`, `WelcomeConfigView`, `_build_welcome_or_goodbye_embed`): 환영·작별 카드의 **임베드 제목(`welcome_title`, `goodbye_title`)을 자유롭게 변경하거나 비움/`없음` 입력 시 제목을 아예 지울 수 있도록** 지원하고, **PNG 카드 이미지 안의 환영 멘트·배지(`welcome_card_subtitle`, `welcome_card_badge`)와 작별 멘트·배지(`goodbye_card_subtitle`, `goodbye_card_badge`)를 둘 다 개별 수정**할 수 있도록 업그레이드",
        ],
    },
    {
        "commit": "66b41be",
        "date": "2026-11-27",
        "title": "!업데이트 및 !현재버전 결과 화면 하단에 [🔁 전체 재시작] 원클릭 버튼 추가",
        "added": [
            "`bot.py` (`OwnerVersionUpdateView`, `apply_github_updates_command`): `!업데이트` 완료 메시지 및 `!현재버전` 화면 하단에 **`[🔄 모듈 다시 불러오기]`**, **`[🔄 버전 새로고침]`**, **`[🔁 전체 재시작]`** 버튼을 부착하여 언제든 원클릭으로 데이터 안전 저장(`flush_pending_saves`) 후 봇 프로세스 전체를 깔끔하게 재기동(`os.execv`)할 수 있도록 개선",
        ],
    },
    {
        "commit": "d3cf84e",
        "date": "2026-11-27",
        "title": "모바일 드롭다운 라벨 최적화 및 !업데이트 핫리로드 시 기존 열린 창 즉시 최신화",
        "fixed": [
            "`cogs/gacha.py` (`MasterRankView`, `MyInventoryView`, `CardPokedexView`, `DuplicateConvertConfirmView`, `CardTradeView`) & `core.py` (`owned_card_autocomplete`, `target_user_card_autocomplete`): 드롭다운 첫 줄(`label`) 앞쪽에 붙던 `👗[MR.5]`, `★★★★`, `[✨보유(N장)]`, `(N·MR5)` 등 긴 접두사·접미사 때문에 모바일 디스코드 화면 폭(약 25~28자)에서 뒷부분 이름(`카미시로 루이 [feat. 한교동]` ➔ `... [feat. 한교`)이 잘려 보이던 문제를 해결하기 위해, 첫 줄 라벨을 **`★2 카미시로 루이 [feat. 한교동]`** (22~27자 이내)으로 간결화하고 마스터 랭크·보유 장수·3D 의상·한정 여부는 모두 둘째 줄 설명(`description`)으로 이동",
            "`bot.py` (`execute_github_update`, `is_component_handled_by_view_store`): `!업데이트`로 모듈을 핫리로드한 뒤에도 기존에 열어 두었던 메시지(마스터 랭크, 보관함 등)가 메모리의 구버전 View 인스턴스를 계속 실행하던 문제를 해결하여, 핫리로드 즉시 구버전 View 인스턴스를 정리하고 기존 창에서 버튼·드롭다운을 누르는 즉시 최신 코드의 UI로 자동 교체되도록 개선 (또한 GitHub 롤백 후 `ahead_cnt > 0` 상태에서도 `origin/master`로 즉시 동기화되도록 보강)",
        ],
    },
    {
        "commit": "41eb239",
        "date": "2026-11-27",
        "title": "Discord 10062 Unknown Interaction 경고 로그 스팸 차단 및 자동 메시지 폴백 보강",
        "fixed": [
            "`core.py` (`safe_defer`, `safe_send_response`, `safe_edit_response`, `reconstruct_safe_view`): 디스코드 게이트웨이·네트워크 지연으로 3초 인터랙션 토큰이 만료(`404 Not Found / 10062: Unknown interaction`)되었을 때 경고 로그 스팸을 남기지 않고 만료 플래그(`_norosi_expired_10062`)를 기록한 뒤, 후속 `safe_edit_response` / `safe_send_response`에서 실패할 인터랙션 웹훅 호출을 건너뛰고 즉시 채널 메시지 직접 수정(`message.edit`) 또는 채널 전송으로 폴백하도록 개선",
            "`cogs/gacha.py` (`DuplicateConvertConfirmView`): 변환 완료 시 `edit_original_response` 직접 호출 대신 `core.safe_edit_response`를 경유하도록 통일하고, 재시작 후 뷰 복원(`reconstruct_safe_view`) 시에도 `preview_duplicate_cards` 데이터를 즉시 복구하도록 보강",
        ],
    },
    {
        "commit": "0a5ba57",
        "date": "2026-11-27",
        "title": "프로세카 중복 카드 변환 다중 선택·프리셋 일괄 선택 지원 및 산리오 콜라보·카드명 잘림 완벽 해결",
        "added": [
            "`core.py` (`preview_duplicate_cards`, `execute_duplicate_card_conversion`) & `cogs/gacha.py` (`DuplicateConvertConfirmView`): 중복 카드 변환소에서 **원하는 카드만 여러 개 동시에 다중 선택(`card_multi_select`)** 하거나 **필터·프리셋(`★1~2만`, `★1~3만`, `✦MR.5 MAX만`, `유닛별`)**, **`[☑️ 현재 페이지 전체선택]`**, **`[✨ 전체 일괄선택]`**, **`[💎 선택 카드 변환]`**, **`[🚀 전체 일괄 변환]`** 기능으로 자유롭게 변환할 수 있도록 업그레이드",
        ],
        "fixed": [
            "`cogs/gacha.py` (`MasterRankView`, `MyInventoryView`, `GachaCeilingExchangeView`, `SelectListGachaView`, `DuplicateConvertConfirmView`): 산리오 콜라보 등 카드 칭호(`feat. 한교동` ➔ `feat. 한교`)와 캐릭터 이름이 `[:6]`/`[:8]`/`[:30]` 슬라이싱으로 줄임말처럼 잘리던 문제를 전수 해결하여 최대 100자까지 전체 표기되도록 개선",
        ],
    },
    {
        "commit": "d498599",
        "date": "2026-11-27",
        "title": "프로세카 드롭다운 캐릭터 이름 전체 표시 및 잘림 방지",
        "changed": [
            "`cogs/gacha.py` (`MasterRankView`, `MyInventoryView`, `CardTradeView`, `EncyclopediaView`, `WardrobeView`): 캐릭터·카드 선택 드롭다운에서 성을 생략(`.split()[-1]`)하거나 짧은 글자 수(`[:26]`, `[:32]`, `[:34]`, `[:36]`)로 잘라내던 처리를 제거하고, **풀네임(`요이사키 카나데`, `호시노 이치카` 등)을 앞쪽에 배치하여 최대 100자까지 온전히 표시**되도록 개선",
        ],
    },
    {
        "commit": "3ec1429",
        "date": "2026-11-27",
        "title": "프로세카 마스터 랭크 MAX 카드 앞장 우선 정렬 · 앞장/뒷장 바로가기 버튼 추가",
        "changed": [
            "`cogs/gacha.py` (`MasterRankView`): 마스터 랭크 `MAX(✦MR.5)` 달성 시 카드가 목록 맨 뒤(뒷장)로 밀려나지 않고 **마스터 랭크 높은 순(`✦MR.5 ➔ MR.0`)으로 맨 앞장**에 위치하도록 정렬 기준 개선",
            "`cogs/gacha.py` (`MasterRankView`): 하단 페이지 이동 바에 **`[⏮️ 앞장]`** 과 **`[뒷장 ⏭️]`** 원클릭 이동 버튼 추가 (`[⏮️ 앞장] [◀ 이전] [📄 현재/전체] [다음 ▶] [뒷장 ⏭️]`)",
        ],
    },
    {
        "commit": "648a3ef",
        "date": "2026-11-27",
        "title": "웹훅 아바타 자동 복구 시 채팅 두 개 생겼다 사라지는 깜빡임 현상 완벽 해결",
        "fixed": [
            "`cogs/emoji_upscale.py` (`send_webhook_with_verified_avatar`, `prewarm_webhook_avatar_cache`, `_sync_webhook_avatar_in_place`): Discord 웹훅이 `avatar_url`을 드롭(`meta_dropped(avatar=None)`)할 때 새 웹훅 메시지를 먼저 또 보내고 기존 메시지를 삭제하던 사후 재전송 방식을 제거하고, 항상 **단 1회만 전송**하며 백그라운드에서 조용히 `direct_upload` 전략 전환 및 웹훅 아바타 동기화를 수행하도록 개선 (채팅이 두 개로 보였다가 하나로 사라지는 깜빡임 및 경고 로그 스팸 원천 차단)",
        ],
    },
    {
        "commit": "82da301",
        "date": "2026-11-26",
        "title": "프로세카 전역 픽업 배너 설정 영구 보존 · 봇주인 전용 권한 통일 · 수동 픽업 개선",
        "fixed": [
            "`core.py` (`_merge_local_and_remote` & `DEFAULT_CONFIG`): 로컬↔Firebase 병합 대상에 `gacha_pickup`(`updated_at` 타임스탬프 기준)을 추가하여 봇주인이 설정한 프로세카 전역 픽업 배너(`normal`/`fes`/`birthday`), 이벤트 연동, 유닛·캐릭터 픽업이 원격 DB 병합 시 초기화되던 현상 해결",
            "`cogs/gacha.py`: 가챠 결과창(`GachaPullAgainView`), 리세마라 연습창(`RerollSimulatorView`), 확률표(`ProsekaRatePaginationView`)의 배너 드롭다운을 **봇주인 전용 전역 배너 변경**으로 통일하여 드롭다운 변경 시에도 `gacha_pickup['banner_type']`에 즉시 영구 저장되고 재뽑기 시 이전 뷰의 배너 상태로 되돌아가지 않도록 수정",
            "`core.py` & `cogs/dashboard.py`: 수동 픽업 모달(`DashboardSekaiOwnerPickupModal`)에서 캐릭터 약칭(`카나데` ➔ `요이사키 카나데`) 및 다중 캐릭터(`카나데, 마후유`) 자동 매칭을 지원하고, 유닛/캐릭터를 비운 채 배너만 변경할 때 기존 이벤트·유닛·캐릭터 픽업이 증발하지 않고 유지되도록 개선",
        ],
        "added": [
            "`/설정` (`⚙️ 고급 4p` ➔ `🎯 [봇주인] 프로세카 글로벌 픽업 제어판`): 페스/생일 배너에서 일반 배너로 기존 픽업을 유지한 채 즉시 돌아올 수 있는 **`[🌟 일반 픽업 배너 (★4 3%)]`** 원클릭 버튼 추가",
        ],
        "security": [
            "`cogs/gacha.py` & `cogs/dashboard.py`: 프로세카 픽업 및 배너 변경·선택의 모든 경로(`set_pickup_cmd`, `DashboardSekaiOwnerPickupModal`, `GachaPullAgainView.banner_select`, `RerollSimulatorView.sim_banner_select`, `ProsekaRatePaginationView.banner_select`, `proseka_rate_list_cmd`)를 **봇주인(Bot Owner) 전용**으로 엄격히 제한",
        ],
    },
    {
        "commit": "8db19a9",
        "date": "2026-11-26",
        "title": "다중 자동역할 지급 · Firebase 즉시동기화 · 채널/역할 삭제 자동정리 등 11대 기능·안정성 업그레이드",
        "added": [
            "`👋 환영/작별 배너 설정`: 신규 멤버 입장 시 **여러 개의 역할(최대 10개) 동시 자동 지급** 지원, `[🚪 작별 카드 미리보기]` 버튼 및 한글/영문 색상 프리셋(`블루·그린·골드·핑크·퍼플·레드·민트·하늘·주황`) 입력 지원",
            "`⏳ 카운트다운 스튜디오 & 카드`: 스튜디오 내 **개별 타이머 선택 관리(`+10분 연장` / `즉시 취소`) 드롭다운**, 카운트다운 카드 **`[👥 알림 대기 명단]` 버튼** 및 **시각적 진행률 게이지 바(`████░░░░░░ 40%`)** 추가",
            "`🔊 임시 음성방`: 등록된 자동생성(트리거) 채널 **개별 제거 드롭다운**, **봇 필수 권한(`채널 관리` · `멤버 이동`) 실시간 진단**, 방장 퇴장 시 남은 멤버에게 **`[👑 방장 인계받기]` 안내 자동 발송** 추가",
            "`/설정` (`⚙️ 고급 4p` ➔ `💾 백업 & 동기화`): **`[🔥 Firebase 연결점검 & 즉시동기화]`** 원클릭 진단·푸시 버튼 추가",
        ],
        "changed": [
            "`/설정` 통합 기능 검색(`search_dashboard_features`): 3단계 세부 제어판(`sub_mode` 24종, 약 150개 하위 버튼)까지 검색 범위 확장",
            "`cogs/community.py` & `cogs/tickets.py`: 디스코드에서 채널·카테고리·스레드·역할 직접 삭제 시 1:1 티켓, 임시음성방, 고정메시지, 카운트다운, 릴레이소설, 환영/작별, 비상방어 DB 유령 설정 자동 정리(`on_guild_channel_delete` / `on_raw_thread_delete` / `on_guild_role_delete`)",
            "`core.py` & `community_core.py`: 로컬↔Firebase 병합 시 최신 수정 시각(`updated_at`) 우선 보존 및 종료 후 7일이 경과한 카운트다운·예약 이벤트 자동 청소(GC), 고정메시지 목록 조회 시 삭제된 채널 유령 데이터 자동 정리 적용",
        ],
    },
    {
        "commit": "5c6263a",
        "date": "2026-11-26",
        "title": "전 기능 UI 상호작용 · 영구 버튼 복구 · 핫리로드 무결성 전면 점검 및 수정",
        "changed": [
            "`core.py` & `bot.py`: 154개 전체 `SafeView`의 890여 개 버튼·드롭다운 전수 검증 — 단축 별칭 10종(`Help`, `AttRank`, `DDayChannelSetup`, `ProsekaRate`, `GenshinInv`, `HSRInv` 등) 및 커뮤니티 뷰 5종(`TempVoiceControlView`, `CountdownCardView`, `RelayNovelView`, `RaidAlertControlView`, `LinkCleanupView`)의 재시작 후 버튼 복구 100% 보장",
            "`bot.py`: `!업데이트` 핫리로드 시 14개 전체 코어 모듈 갱신, `core` 리로드 시 `SAFE_VIEW_REGISTRY` 보존, `cogs.dashboard` 최후순위 리로드 및 프로세스 재기동(`os.execv`) 직전 로컬·Firebase 대기 데이터 즉시 플러시 적용",
            "`cogs/community.py`: 임시 음성방 잠금·숨김 시 현재 방 안에 접속 중인 멤버들의 음성·채팅 권한이 차단되지 않도록 보호하고, 방장 인계 시 이전 방장의 채널 관리 권한을 회수하도록 개선",
            "`cogs/community.py`: 카운트다운 스튜디오에서 `[🛑 진행 중 타이머 전체 취소]` 실행 시 채널에 게시된 카운트다운 카드 메시지도 즉시 `[취소됨]` 상태로 갱신·비활성화되도록 개선",
            "`cogs/dashboard.py` & `bot.py`: `/설정` 통합 검색 결과 뷰(`DashboardSearchResultView`), 카운트다운 스튜디오(`CountdownStudioView`), `!버전` 변경기록 뷰(`OwnerVersionChangelogView`)의 메시지 기반 상태 복원(`_restore_from_message`) 보강",
        ],
    },
    {
        "commit": "176bf3d",
        "date": "2026-11-26",
        "title": "서버 관리자 기능 3종 추가·강화 (환영/작별 배너 · 임시음성방 카테고리 지정 · 실시간 카운트다운)",
        "added": [
            "`👋 환영/작별 배너 설정` (`/설정` ➔ `⚙️ 고급 3p`): 신규 멤버 입장·퇴장 시 800×260 PNG 배너 카드 자동 생성·발송, 입장 자동 역할 부여, 문구·색상 커스텀 및 실시간 미리보기 테스트 추가",
            "`⏳ 실시간 카운트다운 스튜디오` (`/설정` ➔ `⚙️ 고급 1p`): 내전·방송·시험·이벤트용 실시간 카운트다운 임베드 발행 (`10분/30분/1시간/2시간` 프리셋 및 시각 지정, 멤버 `[🔔 시작 알림 받기]` 구독, 관리자 `[+10분 연장]` · `[취소]`, 종료 시각 자동 알림)",
            "`🔊 임시음성방 설정` (`/설정` ➔ `⚙️ 고급 2p`): 카테고리 지정 드롭다운(`1️⃣`), 지정 카테고리에 자동생성 채널 개설 버튼, `[📁 새 카테고리+자동채널 생성]` 모달 및 다중 트리거 채널 지원 추가",
        ],
        "changed": [
            "임시 음성방의 카테고리 지정 및 자동생성 채널 추가·초기화 권한을 **서버 관리자(Administrator)** 전용으로 제한하고, 임시방 생성 시 지정 카테고리를 최우선 적용",
        ],
    },
    {
        "commit": "f37d0aa",
        "date": "2026-11-26",
        "title": "Firebase 공식 서비스 계정(OAuth2) 인증 지원 · 종료 시 원격 즉시 동기화",
        "added": [
            "외부 패키지 설치 없이 Google 서비스 계정 비공개 키(`FIREBASE_CREDENTIALS`)로 OAuth2 토큰을 자동 발급·갱신하는 Firebase 공식 인증 지원",
            "`.gitignore`에 Firebase 서비스 계정 키 패턴(`firebase-key.json`, `*-firebase-adminsdk-*.json`) 추가",
            "`!봇상태`에 Firebase 인증 방식(`서비스 계정` / `시크릿`) 표시 추가",
        ],
        "changed": [
            "봇 종료/재시작(`!업데이트 재시작`) 시 로컬뿐 아니라 Firebase에도 마지막 변경사항을 즉시 동기화하도록 보강",
            "Firebase 읽기/쓰기 타임아웃을 `5초` ➔ `15초`로 여유화하고 `norosi-default-rtdb` URL 차단 조건 제거",
        ],
    },
    {
        "commit": "a0f2c1f",
        "date": "2026-11-26",
        "title": "/설정 홈 하단 오늘 출석하기 버튼 제거",
        "changed": [
            "`/설정` 홈 화면 맨 아래에 표시되던 `[📅 오늘 출석하기]` 원클릭 버튼 제거",
        ],
    },
    {
        "commit": "ab995e0",
        "date": "2026-11-26",
        "title": "보안 6종 전면 강화 · 가독성/편의성 9종 마무리 · !버전 변경기록 시스템 도입",
        "added": [
            "봇 주인 전용 `!버전 [커밋ID]` 명령어 및 `version_info.py` 커밋별 상세 변경 기록 뷰(페이지 탐색 지원) 추가",
            "`/설정` 홈 화면에서 미출석 시 `[📅 오늘 출석하기]` 원클릭 버튼 자동 표시",
            "`❤️ 내 애청곡 보관함`에 `[▶️ 음성방 전체 재생]` 버튼 및 현재 페이지 곡 삭제 드롭다운 추가",
            "`🎮 게임 파티 모집` 보드에 방장 전용 `[📣 파티원 호출]` 알림 버튼 추가",
            "`🎂 멤버 생일 전광판` 상단에 오늘 생일 / 다음 가장 가까운 생일 주인공 하이라이트 배너 추가",
        ],
        "changed": [
            "`/도움말` 슬래시 옵션 이름을 `카테고리` · `검색` 한국어로 통일",
            "모바일 화면 줄바꿈 깨짐 방지를 위해 전체 파일의 가로 구분선을 16자(`━━━━━━━━━━━━━━━━`)로 통일",
            "열람·선택·검색 뷰 20여 종의 만료 시간을 `180초` ➔ `600초(10분)`로 연장",
            "`/설정` 카테고리·검색 결과 화면의 중복 페이지 표기 및 불필요한 버튼 반복 푸터 정리",
        ],
        "security": [
            "`sns_embed_core.py`: 매 리다이렉트 홉마다 공인 IP 재검증을 수행해 `302 Redirect` 경유 SSRF 우회 원천 차단",
            "`core.py` & `cogs/stats.py`: DB 내 `emote_cdn_signing_key` 및 URL 인증정보 로그 마스킹 + 전체 DB 백업 JSON에서 서명키 제외",
            "`bot.py`: 내장 웹서버 본문 `2MB` 상한(`413`) 및 `X-Content-Type-Options` · `X-Frame-Options` 보안 헤더 미들웨어 적용",
            "`core.py`: Pillow `Image.MAX_IMAGE_PIXELS = 25,000,000` 상한으로 초고해상도 이미지 압축 폭탄(OOM) 차단 및 첨부 파일명 정규화",
        ],
    },
    {
        "commit": "bac6f09",
        "date": "2026-11-26",
        "title": "전 기능 편의성·기능성 대폭 강화 및 전체 한국어 문구 자연스럽게 다듬기",
        "added": [
            "`!현재버전` 화면 내 `[🚀 지금 업데이트 반영]` 원클릭 버튼 및 `!봇상태` 내 `[🔖 버전 비교]` 버튼 연동",
            "프로세카(`스킵`·`3성일러`) / 원신(`스킵`) / 스타레일(`스킵`) 개인 설정 프로필 자동 저장",
            "원신·스타레일 가챠 결과에 `[⚔️ 파티 편성]` · `[📖 도감]` 바로가기 추가",
            "프로세카 보관함 카드 상세 뷰에 `[⚡ MAX 레벨 강화]` · `[🏆 MR 돌파]` 즉시 연동 추가",
            "낚시 포획 직후 `[🔒 잠금]` 원클릭 보호 버튼 및 `[📜 퀘스트]` 바로가기 추가",
            "일일 루틴 `[📅 즉시 출석체크]` 및 주간미션·환전소·쇼케이스·복권·칭호상점 양방향 이동 버튼 추가",
            "무드 라디오 `[⏭️ 다음 곡]` · `[📻 24/7 상주]`, 티켓 `[📄 대화록 저장]`, 예약이벤트 `[📣 참가자 호출]`, 비밀 D-Day 수정, 반응역할 죽은 연결 정리, 홈 단축바 숨기기 추가",
        ],
        "changed": [
            "22개 파일 전반의 어색한 기계식 조사(`을(를)`, `이(가)`, `(으)로` 49곳)를 자연스러운 한국어 문장으로 전면 교정",
            "미사용 구 슬래시 안내 문구를 실제 `/설정` 경로로 교체 및 `/도움말`·`README.md` 최신화",
        ],
    },
    {
        "commit": "07319b1",
        "date": "2026-11-26",
        "title": "봇 주인 전용 !봇상태 명령어 추가",
        "added": [
            "봇 주인만 사용할 수 있는 `!봇상태 [상세|요약]` 명령어 추가 (접속 서버 목록 · 최근 시스템 로그 · 자원 진단)",
        ],
        "changed": [],
    },
    {
        "commit": "1c7a302",
        "date": "2026-11-26",
        "title": "프로세카 가챠 💫 3성일러 ON/OFF 전환 버튼 추가",
        "added": [
            "프로세카 가챠 결과 화면에 연출 스킵과 동일한 방식의 `[💫 3성일러: OFF/ON]` 토글 버튼 추가 (기본 OFF, ON 시 ★3 ➔ ★4 순 표시)",
        ],
        "changed": [],
    },
    {
        "commit": "c9ceacb",
        "date": "2026-11-26",
        "title": "!업데이트 · !현재버전 수동 배포 체계 전환 및 불필요한 ! 명령어 정리",
        "added": [
            "봇 주인 전용 `!업데이트`(누적 GitHub 커밋 일괄 반영) 및 `!현재버전`(현재 반영 커밋 vs GitHub 최신 커밋 강조 비교) 추가",
        ],
        "changed": [
            "GitHub push 시 자동 원격 재시작 배포를 끄고 수동 `!업데이트` 반영 방식으로 전환",
            "일반 코그의 모든 `!` 단축어 및 `!터미널로그`·`!봇배너` 제거",
        ],
    },
    {
        "commit": "01c2a21",
        "date": "2026-11-26",
        "title": "감사/시스템 로그 상세·요약 2버전 완성 및 자동 고정메시지 상세 설정",
        "added": [
            "자동 고정 메시지 상세 설정 패널(갱신 방식 · N개 메시지 이후 · 마지막 메시지 N초 뒤 · 색상 · 제목 생략 가능) 추가",
            "봇 상태 진단에 접속 서버 목록 및 실시간 로그 연동 현황·최근 로그 표시 추가",
        ],
        "changed": [
            "서버 감사 로그 기본값을 요약 모드로 설정하고, 요약 모드에서도 발생 내역이 누락 없이 모두 표시되도록 개선",
            "로그 및 임베드 전반의 불필요한 모드 꼬리표와 중복 안내 푸터 제거",
        ],
    },
]
