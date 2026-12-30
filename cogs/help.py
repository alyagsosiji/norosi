"""
cogs/help.py - norosi bot help: 통합 설정(/설정) 반영 & 권한별(일반·관리자·봇주인) 가독성 최적화 가이드
"""

import asyncio
import math
import re
import datetime
import discord
from discord.ext import commands
from discord import app_commands
from typing import Optional, List, Dict, Any
import core

HELP_PER_PAGE = 5

TERMS_URL = "https://app.notion.com/p/40f0518d0603809ea4bde601d93fbffb?source=copy_link"
PRIVACY_URL = "https://app.notion.com/p/40f0518d06038048b0c6ea1052ce23e7?source=copy_link"
SUPPORT_SERVER_URL = "https://discord.gg/6utpaS7s52"

PERM_BADGE_MAP = {
    "user": "👤 일반 이용자",
    "admin": "🛡️ 서버 관리자",
    "owner": "👑 봇 주인",
}

PERM_SHORT_BADGE = {
    "user": "[👤일반]",
    "admin": "[🛡️관리자]",
    "owner": "[👑봇주인]",
}

# ==========================================
# 전체 슬래시 명령어 & 통합 설정(/설정) 완벽 카탈로그 (13대 카테고리 분류)
# ==========================================
COMMAND_CATALOG: List[Dict[str, Any]] = [
    # 0. ⚙️ 통합 설정 & 봇 관리 (admin)
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "/설정",
        "perm": "user",
        "settings_path": "⚙️ /설정 홈 (일반·고급·미니게임·개인)",
        "desc": "대시보드와 메뉴를 하나로 통합한 컴포넌트 V2 스타일 올인원 설정 허브! [🌐 일반 · ⚙️ 고급 · 🎮 미니게임 · 👤 개인] 4대 분류, 개인 커스텀 즐겨찾기 단축바, [⬅️ 뒤로가기], 15페이지 통합 페이지네이션으로 93개 전 기능을 누락 없이 제어합니다.",
        "params": "카테고리: [홈/일반/고급/미니게임/개인(선택)]",
        "example": "/설정",
        "source": "cogs/dashboard.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "/도움말",
        "perm": "user",
        "settings_path": "🏠 /설정 홈 > 📖 통합 도움말",
        "desc": "전체 명령어 및 `/설정` 구조의 카테고리별·권한별(👤일반 / 🛡️관리자 / 👑봇주인) 상세 가이드 열람",
        "params": "카테고리: [카테고리(선택)] 검색: [검색어(선택)]",
        "example": "/도움말 카테고리:admin",
        "source": "cogs/help.py",
    },
    {
        "category": "games",
        "cat_label": "🎲 미니게임 & 파티 모집 & 날씨",
        "name": "아침·점심·저녁 추천",
        "perm": "user",
        "settings_path": "👤 개인 3p > 🍽️ 아침·점심·저녁 추천",
        "desc": "한국에서 쉽게 먹을 수 있는 메뉴를 아침·점심·저녁별로 직전 메뉴 중복 없이 랜덤 추천합니다.",
        "params": "없음 (/설정 버튼 실행)",
        "example": "/설정 검색:식사추천",
        "source": "cogs/dashboard.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "서버 기능 ON/OFF 제어판",
        "perm": "admin",
        "settings_path": "⚙️ 고급 1p > 🎛️ 서버 기능 ON/OFF",
        "desc": "[서버 관리자] 13개 모듈 단위 및 79개 세부 기능 단위로 서버에서 사용할 봇 기능을 원클릭 ON/OFF 토글 (비활성화된 기능은 버튼에 [OFF] 표시 및 클릭 시 안내 전송, 봇주인 전용 기능 제외)",
        "params": "모듈 전체 ON/OFF · 개별 세부 기능 ON/OFF · 기본값 복원",
        "example": "/설정 ➔ ⚙️ 고급 1p ➔ 🎛️ 서버 기능 ON/OFF",
        "source": "cogs/dashboard.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "/로그채널설정",
        "perm": "admin",
        "settings_path": "⚙️ 고급 2p > 📜 실시간 감사로그",
        "desc": "[서버 관리자] 7대 카테고리(Mod/Admin·Channels·Messages·Members·Voice·Roles·Server)별 전용 수신 채널·ON/OFF·제외채널(로그 감지 제외)·35개 세부 감지 항목 설정 (전용 웹훅 `무로시` 발송 · 봇에 `웹훅 관리` 권한 필요, 실행자·상세 사유·삭제된 원본 내용 자동 복원, 봇 메시지 삭제 자동 제외)",
        "params": "채널: [#채널] 카테고리: [카테고리(선택)] 상태: [활성화/비활성화]",
        "example": "/로그채널설정 채널:#서버-로그 카테고리:messages 상태:활성화",
        "source": "cogs/logger.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "/채팅내역",
        "perm": "admin",
        "settings_path": "⚙️ 고급 2p > 🗃️ 채팅 내역 아카이브",
        "desc": "[서버 관리자 전용] ① 살아 있는 채널 실시간 추출 ② SQLite 아카이브 저장 및 **삭제된 채널 목록 선택·자동완성** 추출 ③ 채널 삭제 시 자동 대화록 백업 ④ 기존 감사로그 V1/V2 역추출 (`전체 TXT` / **`채팅기록만 TXT`** / `JSON`, 본인 비공개 전송)",
        "params": "모드: [허브/실시간/아카이브/감사로그역추출] 채널/삭제된채널id(자동완성)/형식(txt·chat_only·json)/개수/기간일수/유저/키워드",
        "example": "/채팅내역 모드:아카이브 삭제된채널id:123456789012345678 형식:chat_only",
        "source": "cogs/logger.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "/공지발송",
        "perm": "admin",
        "settings_path": "⚙️ 고급 1p > 📢 스마트 공지발송",
        "desc": "[서버 관리자] 추천 템플릿(점검·이벤트·수칙·보상), 6대 테마 컬러, 멘션 전환, 사전 미리보기를 지원하는 공지 스튜디오",
        "params": "채널/중요도/멘션/테마색상/제목/내용/배너이미지 (미입력 시 스튜디오 오픈)",
        "example": "/공지발송",
        "source": "cogs/logger.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "/자동역할",
        "perm": "admin",
        "settings_path": "⚙️ 고급 1p > ✨ 자동 역할 지급",
        "desc": "[서버 관리자] 신규 멤버 입장 시 자동 역할 부여(최대 10개) 설정 · ON/OFF · 타역할 부여 시 전체 또는 지정 1개 역할 자동 회수·무역할 시 재지급 · 봇 포함 토글 · 기존 멤버 일괄 지급",
        "params": "없음 (설정 패널 자동 실행)",
        "example": "/자동역할",
        "source": "cogs/roles.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "/역할전체지급",
        "perm": "admin",
        "settings_path": "⚙️ 고급 1p > 🎭 역할 관리·전체지급",
        "desc": "[서버 관리자] 서버 전체 멤버(일반 멤버만/봇 포함/봇만)에게 지정한 역할을 일괄 지급 (실행 전 인원 확인·중지 지원)",
        "params": "역할: [@역할] 대상: [일반 멤버만/전체/봇만(선택)]",
        "example": "/역할전체지급 역할:@멤버 대상:일반 멤버만 (봇 제외)",
        "source": "cogs/roles.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "/역할전체제거",
        "perm": "admin",
        "settings_path": "⚙️ 고급 1p > 🎭 역할 관리·전체지급",
        "desc": "[서버 관리자] 서버 전체 멤버(일반 멤버만/봇 포함/봇만)에게서 지정한 역할을 일괄 제거 (실행 전 인원 확인·중지 지원)",
        "params": "역할: [@역할] 대상: [일반 멤버만/전체/봇만(선택)]",
        "example": "/역할전체제거 역할:@임시역할",
        "source": "cogs/roles.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "/역할일괄관리",
        "perm": "admin",
        "settings_path": "⚙️ 고급 1p > 🎭 역할 관리·전체지급",
        "desc": "[서버 관리자] 드롭다운으로 역할을 골라 대상 인원을 확인하고 역할 전체 지급/전체 제거를 실행하는 대화형 대시보드",
        "params": "없음 (대화형 패널 자동 실행)",
        "example": "/역할일괄관리",
        "source": "cogs/roles.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "/반응역할",
        "perm": "admin",
        "settings_path": "⚙️ 고급 1p > 🎭 역할 관리·전체지급",
        "desc": "[서버 관리자] 이모지 반응 역할 및 버튼형 역할 패널 제작·목록 조회·해제 통합 스튜디오",
        "params": "없음 (스튜디오 패널 자동 실행)",
        "example": "/반응역할",
        "source": "cogs/roles.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "/역할버튼제작",
        "perm": "admin",
        "settings_path": "⚙️ 고급 1p > 🎭 역할 관리·전체지급",
        "desc": "[서버 관리자] 팝업 모달창에서 제목, 본문, 버튼 이름과 이모지를 직접 입력해 깔끔한 역할 버튼 패널 발행",
        "params": "채널: [#채널(선택)]",
        "example": "/역할버튼제작 채널:#역할선택",
        "source": "cogs/roles.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "/역할버튼생성",
        "perm": "admin",
        "settings_path": "⚙️ 고급 1p > 🎭 역할 관리·전체지급",
        "desc": "[서버 관리자] 슬래시 옵션으로 제목·본문·역할·버튼이모지를 지정해 역할 버튼 패널 즉시 발행",
        "params": "제목: [제목] 본문: [본문] 역할: [@역할] 버튼이름: [이름] 버튼이모지: [이모지]",
        "example": "/역할버튼생성 제목:주민등록 본문:버튼을 눌러주세요 역할:@주민",
        "source": "cogs/roles.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "/이모지업스케일",
        "perm": "admin",
        "settings_path": "⚙️ 고급 2p > 🔍 이모지 업스케일",
        "desc": "[서버 관리자] 순수 커스텀 이모지(1~3개) 또는 커스텀 이모지 1개+채팅 전송 시 채팅 내역 표기 + 160x160 Lanczos3 WebP 자동 확대 ON/OFF",
        "params": "동작: [켜기(ON)/끄기(OFF)/상태확인(선택)]",
        "example": "/이모지업스케일 동작:🟢 켜기 (ON)",
        "source": "cogs/emoji_upscale.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "/메시지삭제",
        "perm": "admin",
        "settings_path": "⚙️ 고급 3p > 🧹 채널 메시지청소",
        "desc": "[서버 관리자] 채널 메시지를 조건별(유저, 봇, 미디어, 키워드)로 최대 1,000개 일괄 청소",
        "params": "개수: [1~1000] 유저: [@유저] 봇만: [True/False] 미디어만: [True/False] 키워드: [단어]",
        "example": "/메시지삭제 개수:30 봇만:True",
        "source": "cogs/logger.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "/비활성유저조회",
        "perm": "admin",
        "settings_path": "⚙️ 고급 3p > 👻 비활성 멤버감사",
        "desc": "[서버 관리자] 지정 기준일(7~90일) 동안 활동이 없는 멤버 조회 및 TXT 명단 다운로드",
        "params": "기준일수: [7일/14일/30일/60일/90일(기본: 30일)]",
        "example": "/비활성유저조회 기준일수:30",
        "source": "cogs/logger.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "/깃허브연동",
        "perm": "owner",
        "settings_path": "⚙️ 고급 4p > 🖥️ [봇주인] 터미널·GitHub",
        "desc": "[봇 주인 전용] 채널에 GitHub 커밋 푸시 및 Actions 배포 완료 알림 연동",
        "params": "채널: [#채널(선택)] 역할멘션: [@역할(선택)] 연동해제: [True/False(선택)]",
        "example": "/설정 > 고급 > [봇주인] GitHub 배포알림",
        "source": "cogs/logger.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "/터미널로그채널",
        "perm": "owner",
        "settings_path": "⚙️ 고급 4p > 🖥️ [봇주인] 터미널·GitHub",
        "desc": "[봇 주인 전용] 호스트 서버 실시간 콘솔(시스템) 로그를 상세 버전 또는 요약 버전으로 전송할 채널 지정·전환·해제",
        "params": "채널: [#채널(선택)] 버전: [상세/요약]",
        "example": "/설정 ➔ ⚙️ 고급 4p",
        "source": "bot.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "/서버백업",
        "perm": "owner",
        "settings_path": "⚙️ 고급 4p > 💾 [봇주인] 백업 & 동기화",
        "desc": "[봇 주인 전용] 현재 서버 구조 또는 전체 봇 DB를 JSON 파일로 안전하게 백업 및 일별 압축 스냅샷 관리",
        "params": "모드: [현재서버구조/전체DB] (!백업 생성/목록/복원)",
        "example": "/설정 ➔ ⚙️ 고급 4p ➔ 💾 [봇주인] 백업 & 동기화",
        "source": "cogs/stats.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "/서버자가진단",
        "perm": "admin",
        "settings_path": "⚙️ 고급 3p > ⚠️ 서버 데이터초기화 > 🩺 서버 설정·권한 자가진단",
        "desc": "[서버 관리자] 봇의 핵심 권한 9종, 역할 계층 순서, 8대 서버 자동화(로그·고정메시지·티켓·환영배너·임시음성방·레이드방어·D-Day·모닝음악) 채널 상태를 원클릭 스캔",
        "params": "없음 (/설정 ➔ ⚙️ 고급 3p ➔ ⚠️ 서버 데이터초기화 ➔ 🩺 서버 설정·권한 자가진단)",
        "example": "/설정 ➔ ⚙️ 고급 3p ➔ ⚠️ 서버 데이터초기화",
        "source": "cogs/dashboard.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "!운영리포트",
        "perm": "owner",
        "settings_path": "⚙️ 고급 4p > 💾 [봇주인] 백업 & 동기화 > 🛠️ 통합 운영 콘솔",
        "desc": "[봇 주인 전용] 7일 사용량·오류 TOP 5 영구 리포트, 글로벌 점검 모드(!점검), 일별 압축 DB 스냅샷(!백업), 유저 재화 지급·차감 통합 콘솔",
        "params": "!운영리포트 / !점검 [켜기|끄기] / !백업 [생성|목록|복원]",
        "example": "!운영리포트",
        "source": "bot.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "!도움말",
        "perm": "owner",
        "settings_path": "!도움말 (별칭: !주인도움말, !봇주도움말, !명령어)",
        "desc": "[봇 주인 전용] !로 사용할 수 있는 전체 봇 주인 명령어(운영·점검·백업·버전·업데이트·동기화·업뎃공지·후원자·블랙리스트)의 상세 사용 방식·예시 및 빠른 실행 매뉴얼",
        "params": "검색어: [운영/점검/백업/버전/업데이트/sync/공지/후원/차단(선택)]",
        "example": "!도움말 / !도움말 점검 / !도움말 업뎃공지",
        "source": "bot.py",
    },

    # 1. 🎮 출석 & 프로세카 가챠 (cards)
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/출석체크",
        "perm": "user",
        "settings_path": "🌐 일반 1p > 📅 오늘 출석체크 (또는 /출석체크)",
        "desc": "자정(00:00) 기준 서버별 하루 1회 출석체크, 출석 순서·기록 및 월간 달력 확인",
        "params": "없음",
        "example": "/출석체크",
        "source": "cogs/dday.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/출석달력",
        "perm": "user",
        "settings_path": "🌐 일반 1p > 🗓️ 월간 출석달력",
        "desc": "월별 출석 달력(최근 12개월 조회) 및 출석 목표 현황 확인",
        "params": "유저: [@유저(선택)]",
        "example": "/출석달력",
        "source": "cogs/dday.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/출석랭킹",
        "perm": "user",
        "settings_path": "🌐 일반 1p > 🏆 출석체크 랭킹",
        "desc": "현재 서버 또는 전체 서버의 출석 순위(누적·연속·이번 달) 보드",
        "params": "범위: [서버/전체] 기준: [누적/연속/이번 달]",
        "example": "/출석랭킹 범위:서버 기준:연속",
        "source": "cogs/dday.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/프로세카등록",
        "perm": "user",
        "settings_path": "🎮 미니게임 1p > 🔮 가챠등록·천장·셀렉트 > 📝 프로세카 가챠 등록",
        "desc": "프로세카 가챠 사전 등록 및 26인 ★1 기본 카드 전체를 내 보관함에 즉시 기본 지급 (등록 후 가챠 가능)",
        "params": "없음",
        "example": "/프로세카등록",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/프로세카뽑기",
        "perm": "user",
        "settings_path": "🎮 미니게임 1p > 🌈 프로세카 10회 뽑기",
        "desc": "프로세카 한섭 뽑기 (사전등록 필수 · ★1 미출현 · 특훈 전/후 전환 · 💫 3성일러 ON/OFF 및 연출 스킵 개인 저장)",
        "params": "횟수: [1회/10회] 배너: [일반/페스/생일(봇주인 전용)] 연출: [표시/스킵] 모드: [일반/연습/운명/생일무료]",
        "example": "/프로세카뽑기 횟수:10회 뽑기",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/천장교환",
        "perm": "user",
        "settings_path": "🎮 미니게임 1p > 🔮 가챠등록·천장·셀렉트 > 🏅 200배지 천장 교환소",
        "desc": "뽑기당 +1 적립되는 가챠 배지 200개로 원하는 ★4 / 🎀생일 카드를 확정 교환 (기본 특훈 전 표시 & 특훈 전·후 버튼 전환)",
        "params": "없음",
        "example": "/천장교환",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/셀렉트리스트",
        "perm": "user",
        "settings_path": "🎮 미니게임 1p > 🔮 가챠등록·천장·셀렉트 > 🎟️ 셀렉트 리스트 가챠 (티켓)",
        "desc": "봇주 지급 특수 티켓 1장으로 원하는 ★4 카드 10장을 직접 선택해 최소 1장 확정 10연차 실행",
        "params": "없음",
        "example": "/셀렉트리스트",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/캐릭터랭크",
        "perm": "user",
        "settings_path": "🎮 미니게임 1p > 🔮 가챠등록·천장·셀렉트 > 🚩 캐릭터 랭크 & 칭호 깃발",
        "desc": "26인 프로세카 캐릭터 랭크(캐랭) 조회, 랭크업 보상(💎) 수령 및 Rank 5~65 칭호 깃발 프로필 장착",
        "params": "캐릭터: [캐릭터명(선택)]",
        "example": "/캐릭터랭크 캐릭터:하츠네 미쿠",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/내캐릭터",
        "perm": "user",
        "settings_path": "👤 개인 2p > 🎒 프로세카 보관함",
        "desc": "보유 카드 보관함 조회·검색, ★3·★4 기본 특훈 전 표시 & 특훈 전/후 버튼 전환, ★3 우선 정렬, ✦MR 확인, 🔒잠금 관리",
        "params": "유저: [@유저(선택)] 캐릭터: [캐릭터명(선택)] 검색어: [키워드(선택)]",
        "example": "/내캐릭터 캐릭터:요이사키 카나데",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/카드도감",
        "perm": "user",
        "settings_path": "🎮 미니게임 4p > 📖 통합 도감 & 확률표 (또는 홈 드롭다운)",
        "desc": "캐릭터별 수집률(%)과 ★1~★4·생일 미보유/보유 카드를 확인하고 특훈 전(기본)·특훈 후 일러스트 전환",
        "params": "유저: [@유저(선택)] 초기탭: [수집률/미보유카드/보유카드(선택)]",
        "example": "/카드도감 초기탭:미보유 카드",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/카드강화",
        "perm": "user",
        "settings_path": "👤 개인 2p > 🎴 5인 덱 & 카드강화",
        "desc": "크리스탈을 소모하여 보유 카드 레벨과 종합력 상승 (MAX 달성 시 보너스 💎 지급)",
        "params": "카드선택: [보유카드] 강화단계: [+1레벨/+10레벨/MAX]",
        "example": "/카드강화 카드선택:101 강화단계:MAX",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/마스터랭크",
        "perm": "user",
        "settings_path": "🎮 미니게임 1p > 🏆 마스터 랭크 돌파",
        "desc": "중복 카드 1장(0💎) 또는 크리스탈로 마스터 랭크(✦0~5) 돌파 (MR.2 어나더 컬러 · 한정 3D 의상 카드 한정 헤어 해금 & 특훈 전·후 전환)",
        "params": "카드선택: [보유카드(선택)]",
        "example": "/마스터랭크",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/라이브",
        "perm": "user",
        "settings_path": "🎮 미니게임 1p > ⚔️ 세카이 라이브",
        "desc": "5인 유닛 덱·속성·유닛·3D 의상 시너지 세카이 라이브 플레이 (전체 플레이어 랭크 상승 · 1일 3회 보상 & 7회 스탬프 +300💎)",
        "params": "곡: [세카이 라이브 곡 선택(선택)]",
        "example": "/라이브",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/중복카드변환",
        "perm": "user",
        "settings_path": "👤 개인 2p > 💎 중복카드 선택·일괄환전",
        "desc": "2장 이상 중복 보유 카드(원본 및 🔒잠금 제외) 중 원하는 카드만 다중 선택하거나 전체 일괄로 성급별 크리스탈 환전",
        "params": "없음",
        "example": "/중복카드변환",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/카드교환",
        "perm": "user",
        "settings_path": "👤 개인 2p > 🎴 5인 덱 & 카드강화",
        "desc": "크리스탈 100개를 사용하여 다른 유저와 보유 카드를 1:1 실시간 교환 (특훈 전·후 미리보기 지원)",
        "params": "상대유저: [@유저] 내카드: [카드(선택)] 상대카드: [카드(선택)]",
        "example": "/카드교환 상대유저:@친구",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/카드선물",
        "perm": "user",
        "settings_path": "👤 개인 2p > 🎴 5인 덱 & 카드강화",
        "desc": "크리스탈 50개를 사용하여 파트너에게 보유 카드 선물 (특훈 전·후 일러스트 전환 지원)",
        "params": "내카드: [카드] 메시지: [축하메시지(선택)]",
        "example": "/카드선물 내카드:101 메시지:선물이야!",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/마이세카이",
        "perm": "user",
        "settings_path": "🎮 미니게임 1p > 🏠 마이세카이 미니룸",
        "desc": "나만의 미니 룸 테마·세카이 가구 배치, 오시 액자(특훈 전·후 전환) 및 매일 출석 추가 크리스탈 이자 획득",
        "params": "유저: [@유저(선택)]",
        "example": "/마이세카이",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/의상",
        "perm": "user",
        "settings_path": "🎮 미니게임 1p > 👗 3D 의상실 & 헤어",
        "desc": "캐릭터별 3D 의상 착용, 어나더 컬러 3종(✦MR.2)·특훈 전/후 일러스트 전환 및 가챠 의상 제작",
        "params": "캐릭터: [캐릭터이름(선택)]",
        "example": "/의상 캐릭터:호시노 이치카",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/덱편성",
        "perm": "user",
        "settings_path": "👤 개인 2p > 🎴 5인 덱 & 카드강화",
        "desc": "보유 카드 중 최대 5장을 골라 리더와 멤버로 5인 유닛 덱 편성 및 총 종합력 계산 (리더 특훈 전·후 전환)",
        "params": "리더: [카드] 멤버2~5: [카드 4장(선택)]",
        "example": "/덱편성 리더:101",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/오시설정",
        "perm": "user",
        "settings_path": "👤 개인 1p > 💖 최애(오시) 설정",
        "desc": "내 프로필 카드에 대표로 표시될 최애(오시) 캐릭터 설정",
        "params": "캐릭터: [26인 캐릭터 선택]",
        "example": "/오시설정 캐릭터:요이사키 카나데",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/내프로필",
        "perm": "user",
        "settings_path": "👤 개인 1p > 🎸 프로세카 내 프로필",
        "desc": "오시 일러스트(특훈 전·후 전환), 마이세카이, 5인 덱(✦MR), 라이브·전체 랭크, 출석, 크리스탈, 가챠 통계 조회",
        "params": "유저: [@유저(선택)]",
        "example": "/내프로필",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/가챠랭킹",
        "perm": "user",
        "settings_path": "🎮 미니게임 4p > 🏆 통합 랭킹 보드 (또는 홈 드롭다운)",
        "desc": "전 서버 통합 도감 수집률·★4 보유 순위 및 단일 10연차 명예의 전당·최근 ★4 획득 로그 조회",
        "params": "없음",
        "example": "/가챠랭킹",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/프로세카확률목록",
        "perm": "user",
        "settings_path": "🎮 미니게임 4p > 📖 통합 도감 & 확률표 (또는 홈 드롭다운)",
        "desc": "한국 서버 배너별(🌟일반·🎊페스·🎂생일) 상세 확률 및 픽업 카드 명단 조회",
        "params": "배너: [일반/페스/생일(봇주인 전용)]",
        "example": "/프로세카확률목록",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/픽업설정",
        "perm": "owner",
        "settings_path": "⚙️ 고급 4p > 🎯 [봇주인] 프로세카 픽업",
        "desc": "[봇 주인 전용] 현재 한섭 진행 중 이벤트에 맞춰 픽업 자동 연동 또는 전역 배너·유닛·캐릭터·한정 여부 직접 설정",
        "params": "모드: [이벤트 자동맞춤/초기화] 유닛/캐릭터/한정포함/배너",
        "example": "/픽업설정 모드:🎯 현재 한섭 이벤트에 자동 맞추기 (실시간 DB)",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/셀렉트티켓지급",
        "perm": "owner",
        "settings_path": "⚙️ 고급 4p > 🎯 [봇주인] 프로세카 픽업 > 🎟️ 셀렉트 티켓 지급·관리",
        "desc": "[봇 주인 전용] 특정 유저에게 셀렉트 리스트 가챠 특수 티켓을 지급·회수하거나 보유자 관리 패널을 엽니다",
        "params": "유저: [@유저(선택)] 수량: [정수(기본 1)] 사유: [메모(선택)]",
        "example": "/셀렉트티켓지급 유저:@멤버 수량:1 사유:이벤트 우승 보상",
        "source": "cogs/gacha.py",
    },
    {
        "category": "cards",
        "cat_label": "🎮 출석 & 프로세카 가챠",
        "name": "/서버캐릭터초기화",
        "perm": "owner",
        "settings_path": "⚙️ 고급 3p > ⚠️ 서버 데이터초기화",
        "desc": "[봇 주인 전용] 전 서버 통합 프로세카 캐릭터 보관함·명예의 전당 초기화",
        "params": "없음",
        "example": "/서버캐릭터초기화",
        "source": "cogs/gacha.py",
    },

    # 2. 🌠 원신 기원 & 도감 & 상점 (genshin)
    {
        "category": "genshin",
        "cat_label": "🌠 원신 (기원·도감·상점)",
        "name": "/원신 기원",
        "perm": "user",
        "settings_path": "🎮 미니게임 2p > 🌠 원신 10회 기원",
        "desc": "원신 5대 배너(캐릭터①·②/신의주조 무기/성유물 비경/상시) 기원! KST 2시간 시각별 픽업 로테이션·별빛 포착 지원",
        "params": "배너: [캐릭터①/②/신의주조/성유물비경/상시] 횟수: [10회/1회]",
        "example": "/원신 기원 배너:🏺 성유물 비경 기원 횟수:10회 기원",
        "source": "cogs/genshin.py",
    },
    {
        "category": "genshin",
        "cat_label": "🌠 원신 (기원·도감·상점)",
        "name": "/원신 운명의궤도",
        "perm": "user",
        "settings_path": "🎮 미니게임 2p > 🧭 원신 배너·무기·성유물",
        "desc": "신의 주조(무기 이벤트 기원) 신의 궤도 목표 5성 무기를 지정하여 운명 포인트 1/1 확정 보장 설정",
        "params": "버튼 UI로 픽업 무기 선택/해제",
        "example": "/원신 운명의궤도",
        "source": "cogs/genshin.py",
    },
    {
        "category": "genshin",
        "cat_label": "🌠 원신 (기원·도감·상점)",
        "name": "/원신 보관함",
        "perm": "user",
        "settings_path": "👤 개인 2p > 🌠 원신 보관함 & 파티",
        "desc": "보유 캐릭터(C0~C6)·무기(R1~R5)·성유물(5부위 주옵/부옵 감정) 필터 조회, 잠금🔒, Lv.1~90 육성",
        "params": "필터: [전체/캐릭터/무기/성유물/★5/★4/잠금]",
        "example": "/원신 보관함",
        "source": "cogs/genshin.py",
    },
    {
        "category": "genshin",
        "cat_label": "🌠 원신 (기원·도감·상점)",
        "name": "/원신 도감",
        "perm": "user",
        "settings_path": "🎮 미니게임 4p > 📖 통합 도감 & 확률표 (또는 홈 드롭다운)",
        "desc": "원신 전체 캐릭터·무기·성유물 세트 도감 수집률 및 미보유 목록 열람",
        "params": "탭: [보유/미보유/전체] 분류: [전체/캐릭터/무기/성유물]",
        "example": "/원신 도감",
        "source": "cogs/genshin.py",
    },
    {
        "category": "genshin",
        "cat_label": "🌠 원신 (기원·도감·상점)",
        "name": "/원신 상점",
        "perm": "user",
        "settings_path": "🎮 미니게임 2p > 🧚 원신 페이몬 상점",
        "desc": "페이몬의 상점! 스타라이트 월간 ★4 캐릭터·무기 & 스타더스트 인연·영웅의 경험 교환",
        "params": "없음 (드롭다운 교환)",
        "example": "/원신 상점",
        "source": "cogs/genshin.py",
    },
    {
        "category": "genshin",
        "cat_label": "🌠 원신 (기원·도감·상점)",
        "name": "/원신 파티편성",
        "perm": "user",
        "settings_path": "👤 개인 2p > 🌠 원신 보관함 & 파티",
        "desc": "보유 캐릭터 4인으로 파티를 구성하고 원소 공명 및 전투력 계산",
        "params": "슬롯1~4: [보유캐릭터 자동완성(선택)]",
        "example": "/원신 파티편성",
        "source": "cogs/genshin.py",
    },
    {
        "category": "genshin",
        "cat_label": "🌠 원신 (기원·도감·상점)",
        "name": "/원신 프로필",
        "perm": "user",
        "settings_path": "👤 개인 2p > 🌠 원신 보관함 & 파티",
        "desc": "여행자 쇼케이스 카드(대표 캐릭터·상태문구 설정, 기원 천장 스택, 주력 캐릭터) 조회",
        "params": "대상: [@유저] 대표캐릭터: [선택] 상태문구: [선택]",
        "example": "/원신 프로필",
        "source": "cogs/genshin.py",
    },
    {
        "category": "genshin",
        "cat_label": "🌠 원신 (기원·도감·상점)",
        "name": "/원신 확률",
        "perm": "user",
        "settings_path": "🎮 미니게임 4p > 📖 통합 도감 & 확률표 (또는 홈 드롭다운)",
        "desc": "현재 시각(KST) 기준 원신 5대 배너 픽업 정보와 천장/별빛 포착/신의 궤도 확률표 확인",
        "params": "배너: [캐릭터①/②/무기/성유물/상시]",
        "example": "/원신 확률",
        "source": "cogs/genshin.py",
    },
    {
        "category": "genshin",
        "cat_label": "🌠 원신 (기원·도감·상점)",
        "name": "/원신 랭킹",
        "perm": "user",
        "settings_path": "🎮 미니게임 4p > 🏆 통합 랭킹 보드 (또는 홈 드롭다운)",
        "desc": "전 서버 통합 원신 수집 랭킹, 10연 명예의 전당(최다 ★5·저스택), 최근 ★5 획득 속보 조회",
        "params": "없음",
        "example": "/원신 랭킹",
        "source": "cogs/genshin.py",
    },
    {
        "category": "genshin",
        "cat_label": "🌠 원신 (기원·도감·상점)",
        "name": "/원신 픽업설정",
        "perm": "owner",
        "settings_path": "⚙️ 고급 4p > 🌠 [봇주인] 원신 픽업",
        "desc": "[봇 주인 전용] 원신 기원 픽업을 KST 시각별 자동 로테이션·프리셋 또는 수동 지정으로 변경",
        "params": "프리셋/캐릭터1·2/사성1~3/무기1·2/성유물1·2",
        "example": "/원신 픽업설정 프리셋:⏰ KST 시각별 자동 로테이션",
        "source": "cogs/genshin.py",
    },
    {
        "category": "genshin",
        "cat_label": "🌠 원신 (기원·도감·상점)",
        "name": "/원신 서버초기화",
        "perm": "owner",
        "settings_path": "⚙️ 고급 3p > ⚠️ 서버 데이터초기화",
        "desc": "[봇 주인 전용] 전 서버 통합 원신 기원/보관함 데이터 초기화",
        "params": "없음",
        "example": "/원신 서버초기화",
        "source": "cogs/genshin.py",
    },

    # 3. 🚄 붕괴: 스타레일 워프 & 아카이브 & 상점 (hsr)
    {
        "category": "hsr",
        "cat_label": "🚄 스타레일 (워프·상점·편대)",
        "name": "/스타레일 워프",
        "perm": "user",
        "settings_path": "🎮 미니게임 2p > 🚆 스타레일 10회 워프",
        "desc": "스타레일 5대 배너(캐릭터①·②/광추 75:25/터널유물·장신구/상시) 워프! KST 2시간 시각별 픽업 로테이션 지원",
        "params": "배너: [캐릭터①/②/광추/유물/상시] 횟수: [10회/1회]",
        "example": "/스타레일 워프 배너:🏺 터널 유물 & 차원 장신구 워프 횟수:10회 워프",
        "source": "cogs/hsr.py",
    },
    {
        "category": "hsr",
        "cat_label": "🚄 스타레일 (워프·상점·편대)",
        "name": "/스타레일 상시300선택",
        "perm": "user",
        "settings_path": "🎮 미니게임 2p > 🎁 스타레일 배너·광추·유물",
        "desc": "뭇별의 워프(상시) 누적 300회 달성 시 상시 5성 캐릭터 7명 중 1명 확정 초대",
        "params": "드롭다운으로 상시 5성 직접 선택",
        "example": "/스타레일 상시300선택",
        "source": "cogs/hsr.py",
    },
    {
        "category": "hsr",
        "cat_label": "🚄 스타레일 (워프·상점·편대)",
        "name": "/스타레일 보관함",
        "perm": "user",
        "settings_path": "👤 개인 2p > 🚄 스타레일 보관함·편대",
        "desc": "보유 캐릭터(E0~E6)·광추(S1~S5)·유물(6부위 주옵/부옵 감정) 필터 조회, 잠금🔒, Lv.1~80 육성",
        "params": "필터: [전체/캐릭터/광추/유물/★5/★4/잠금]",
        "example": "/스타레일 보관함",
        "source": "cogs/hsr.py",
    },
    {
        "category": "hsr",
        "cat_label": "🚄 스타레일 (워프·상점·편대)",
        "name": "/스타레일 도감",
        "perm": "user",
        "settings_path": "🎮 미니게임 4p > 📖 통합 도감 & 확률표 (또는 홈 드롭다운)",
        "desc": "스타레일 전체 캐릭터·광추·유물/장신구 세트 아카이브 수집률 및 보유/미보유 확인",
        "params": "탭: [보유/미보유/전체] 분류: [전체/캐릭터/광추/유물]",
        "example": "/스타레일 도감",
        "source": "cogs/hsr.py",
    },
    {
        "category": "hsr",
        "cat_label": "🚄 스타레일 (워프·상점·편대)",
        "name": "/스타레일 상점",
        "perm": "user",
        "settings_path": "🎮 미니게임 2p > 🛍️ 스타레일 상점",
        "desc": "스타라이트 교환(600 스타라이트 상시 5성 광추·월간 ★4), 헤르타 상점(채권 5성 광추), 꺼지지 않은 잔화 티켓 교환",
        "params": "탭 & 드롭다운 교환",
        "example": "/스타레일 상점",
        "source": "cogs/hsr.py",
    },
    {
        "category": "hsr",
        "cat_label": "🚄 스타레일 (워프·상점·편대)",
        "name": "/스타레일 파티편성",
        "perm": "user",
        "settings_path": "👤 개인 2p > 🚄 스타레일 보관함·편대",
        "desc": "4인 개척 편대를 구성하고 딜러·서포터·생존 밸런스 및 약점 격파 시너지 분석",
        "params": "슬롯1~4: [보유캐릭터 자동완성(선택)]",
        "example": "/스타레일 파티편성",
        "source": "cogs/hsr.py",
    },
    {
        "category": "hsr",
        "cat_label": "🚄 스타레일 (워프·상점·편대)",
        "name": "/스타레일 프로필",
        "perm": "user",
        "settings_path": "👤 개인 2p > 🚄 스타레일 보관함·편대",
        "desc": "개척자 쇼케이스 카드(대표 캐릭터·상태문구 설정, 워프 스택 및 300회 진행률, 편대 전투력) 조회",
        "params": "대상: [@유저] 대표캐릭터: [선택] 상태문구: [선택]",
        "example": "/스타레일 프로필",
        "source": "cogs/hsr.py",
    },
    {
        "category": "hsr",
        "cat_label": "🚄 스타레일 (워프·상점·편대)",
        "name": "/스타레일 확률",
        "perm": "user",
        "settings_path": "🎮 미니게임 4p > 📖 통합 도감 & 확률표 (또는 홈 드롭다운)",
        "desc": "현재 시각(KST) 기준 스타레일 5대 배너 픽업 정보 및 캐릭터 50/50 · 광추 75/25 확률표 확인",
        "params": "배너: [캐릭터①/②/광추/유물/상시]",
        "example": "/스타레일 확률",
        "source": "cogs/hsr.py",
    },
    {
        "category": "hsr",
        "cat_label": "🚄 스타레일 (워프·상점·편대)",
        "name": "/스타레일 랭킹",
        "perm": "user",
        "settings_path": "🎮 미니게임 4p > 🏆 통합 랭킹 보드 (또는 홈 드롭다운)",
        "desc": "전 서버 통합 스타레일 수집 랭킹 · 10연 워프 명예의 전당 · 최근 ★5 도약 속보 조회",
        "params": "없음",
        "example": "/스타레일 랭킹",
        "source": "cogs/hsr.py",
    },
    {
        "category": "hsr",
        "cat_label": "🚄 스타레일 (워프·상점·편대)",
        "name": "/스타레일 픽업설정",
        "perm": "owner",
        "settings_path": "⚙️ 고급 4p > 🚄 [봇주인] 스타레일 픽업",
        "desc": "[봇 주인 전용] 스타레일 이벤트 워프 픽업을 KST 시각별 자동 로테이션·프리셋 또는 수동 지정으로 변경",
        "params": "프리셋/캐릭터1·2/사성1~3/광추1·2/유물1·2",
        "example": "/스타레일 픽업설정 프리셋:⏰ KST 시각별 자동 로테이션",
        "source": "cogs/hsr.py",
    },
    {
        "category": "hsr",
        "cat_label": "🚄 스타레일 (워프·상점·편대)",
        "name": "/스타레일 서버초기화",
        "perm": "owner",
        "settings_path": "⚙️ 고급 3p > ⚠️ 서버 데이터초기화",
        "desc": "[봇 주인 전용] 전 서버 통합 스타레일 워프/보관함 데이터 초기화",
        "params": "없음",
        "example": "/스타레일 서버초기화",
        "source": "cogs/hsr.py",
    },

    # 4. 🎣 통합 낚시 & 대회 (fishing)
    {
        "category": "fishing",
        "cat_label": "🎣 통합 낚시 (호수·강·바다)",
        "name": "/낚시 출조",
        "perm": "user",
        "settings_path": "🎮 미니게임 3p > 🎣 낚시 출조 (3대수역)",
        "desc": "🏞️호수·🌊강·⚓바다·해금 특수터(빙하/산호/마리아나) 36,700+종 입질 미니게임 · 글로벌 출조 배너 · 변이 · 금관/은관 · 연속 콤보!",
        "params": "장소: [호수/강/바다/특수터 3종] 미끼: [떡밥~황금·특제생미끼·대물집어제] 빠른모드: [예/아니오]",
        "example": "/낚시 출조 장소:바다 미끼:메탈 지그 루어",
        "source": "cogs/fishing.py",
    },
    {
        "category": "fishing",
        "cat_label": "🎣 통합 낚시 (호수·강·바다)",
        "name": "/낚시 배너",
        "perm": "user",
        "settings_path": "🎮 미니게임 3p > 🎣 낚시 출조 (3대수역) > 🎪 배너",
        "desc": "현재 전 서버에 적용 중인 낚시터 글로벌 출조 배너 및 배너별 효과·균형 확인 (변경은 봇 주인 전용)",
        "params": "없음",
        "example": "/낚시 배너",
        "source": "cogs/fishing.py",
    },
    {
        "category": "fishing",
        "cat_label": "🎣 통합 낚시 (호수·강·바다)",
        "name": "/낚시 배너설정",
        "perm": "owner",
        "settings_path": "⚙️ 고급 4p > 🎣 [봇주인] 낚시 배너",
        "desc": "[봇 주인 전용] 전 서버 낚시터 글로벌 배너를 KST 2시간 자동 로테이션 또는 고정 배너(일반·전천후·성급UP·대물변이)로 변경",
        "params": "배너: [자동로테이션/일반/전천후/성급UP/대물변이]",
        "example": "/낚시 배너설정 배너:⏰ KST 2시간 자동 로테이션",
        "source": "cogs/fishing.py",
    },
    {
        "category": "fishing",
        "cat_label": "🎣 통합 낚시 (호수·강·바다)",
        "name": "/낚시 가방",
        "perm": "user",
        "settings_path": "👤 개인 2p > 👜 낚시 가방 & 퀘스트",
        "desc": "물고기 보관함 필터·잠금·실시간 시세 판매·스마트 정리(★1~2판매/중복정리/미끼제작/선물) 및 수족관 전시",
        "params": "장소: [전체/호수/강/바다] 성급: [전체/★1~★5]",
        "example": "/낚시 가방 장소:바다",
        "source": "cogs/fishing.py",
    },
    {
        "category": "fishing",
        "cat_label": "🎣 통합 낚시 (호수·강·바다)",
        "name": "/낚시 도감",
        "perm": "user",
        "settings_path": "🎮 미니게임 4p > 📖 통합 도감 & 확률표 (또는 홈 드롭다운)",
        "desc": "호수·강·바다별 어종 수집률(%), 🏆 최대 금관 / 🥈 최소 은관 / 변이 수집 현황 및 자동완성 검색",
        "params": "탭: [호수/강/바다/보유/미보유] 어종검색: [자동완성 물고기명]",
        "example": "/낚시 도감 어종검색:태평양 참다랑어",
        "source": "cogs/fishing.py",
    },
    {
        "category": "fishing",
        "cat_label": "🎣 통합 낚시 (호수·강·바다)",
        "name": "/낚시 수족관",
        "perm": "user",
        "settings_path": "🎮 미니게임 3p > 🐠 내 프라이빗 수족관",
        "desc": "수족관(최대 20칸) 이미지 감상 · 수조 테마 · 먹이주기(+35% 수익 & 전시어 성장) · 패시브 골드 수확",
        "params": "유저: [@유저(선택)]",
        "example": "/낚시 수족관",
        "source": "cogs/fishing.py",
    },
    {
        "category": "fishing",
        "cat_label": "🎣 통합 낚시 (호수·강·바다)",
        "name": "/낚시 상점",
        "perm": "user",
        "settings_path": "🎮 미니게임 3p > 🛒 낚시 장비·미끼상점",
        "desc": "낚싯대 6티어·릴 5티어·그물 5티어·특급 미끼·장비강화(+1~+10)·미끼제작·수조테마·가방/수족관 확장",
        "params": "분류: [낚싯대/릴/그물/미끼/장비강화/미끼제작/수조테마/수족관확장/가방확장]",
        "example": "/낚시 상점 분류:낚싯대",
        "source": "cogs/fishing.py",
    },
    {
        "category": "fishing",
        "cat_label": "🎣 통합 낚시 (호수·강·바다)",
        "name": "/낚시 시세",
        "perm": "user",
        "settings_path": "👤 개인 2p > 👜 낚시 가방 & 퀘스트 > 📈 실시간 어시장 시세",
        "desc": "3시간 KST 주기로 변동되는 서식지·성급 시세와 오늘의 특가 매입 어종(최대 ×2.05) 확인 및 특가어 즉시 판매",
        "params": "없음",
        "example": "/낚시 시세",
        "source": "cogs/fishing.py",
    },
    {
        "category": "fishing",
        "cat_label": "🎣 통합 낚시 (호수·강·바다)",
        "name": "/낚시 레이드",
        "perm": "user",
        "settings_path": "👤 개인 2p > 👜 낚시 가방 & 퀘스트 > 🐙 협동 보스 레이드",
        "desc": "서버원 합동으로 거대 대어 보스(크라켄·메갈로돈·리바이어던·황금 용잉어)를 토벌하고 골드·크리스탈·특급 미끼 보상 획득",
        "params": "없음",
        "example": "/낚시 레이드",
        "source": "cogs/fishing.py",
    },
    {
        "category": "fishing",
        "cat_label": "🎣 통합 낚시 (호수·강·바다)",
        "name": "/낚시 공방",
        "perm": "user",
        "settings_path": "👤 개인 2p > 👜 낚시 가방 & 퀘스트 > 🔨 강화·미끼 공방",
        "desc": "장비 강화(+1~+10 · 파괴/하락 없음 + 천장 보정), 소형어(★1~2) 분해 특제 생미끼/집어제 제작, 수조 테마 관리",
        "params": "탭: [장비강화/미끼제작/수조테마]",
        "example": "/낚시 공방 탭:장비강화",
        "source": "cogs/fishing.py",
    },
    {
        "category": "fishing",
        "cat_label": "🎣 통합 낚시 (호수·강·바다)",
        "name": "/낚시 대결",
        "perm": "user",
        "settings_path": "👤 개인 2p > 👜 낚시 가방 & 퀘스트 > ⚔️ 1:1 대물 낚시 대결",
        "desc": "채널에서 다른 멤버와 즉석 1:1 3라운드 대물 낚시 무료 친선 승부 (재화 베팅 없음)",
        "params": "상대: [@멤버]",
        "example": "/설정 ➔ 👤 개인 2p ➔ 👜 낚시 가방 & 퀘스트 ➔ ⚔️ 1:1 대물 낚시 대결",
        "source": "cogs/fishing.py",
    },
    {
        "category": "fishing",
        "cat_label": "🎣 통합 낚시 (호수·강·바다)",
        "name": "/낚시 선물",
        "perm": "user",
        "settings_path": "👤 개인 2p > 👜 낚시 가방 & 퀘스트 > 👜 내 물고기 가방 ([🎁 선택선물])",
        "desc": "내 낚시 가방에 있는 미잠금 물고기를 같은 서버의 다른 멤버에게 안전하게 선물(전달)",
        "params": "유저: [@멤버]",
        "example": "/설정 ➔ 👤 개인 2p ➔ 👜 낚시 가방 & 퀘스트 ➔ 👜 내 물고기 가방",
        "source": "cogs/fishing.py",
    },
    {
        "category": "fishing",
        "cat_label": "🎣 통합 낚시 (호수·강·바다)",
        "name": "/낚시 랭킹",
        "perm": "user",
        "settings_path": "🎮 미니게임 4p > 🏆 통합 랭킹 보드 (또는 홈 드롭다운)",
        "desc": "전 서버 통합 최대 길이(cm) · 최대 무게(kg) · 도감 수집왕 순위표 & 랭커 상세 조회",
        "params": "기준: [최대길이/최대무게/도감] 장소: [전체/호수/강/바다]",
        "example": "/낚시 랭킹 기준:최대길이",
        "source": "cogs/fishing.py",
    },
    {
        "category": "fishing",
        "cat_label": "🎣 통합 낚시 (호수·강·바다)",
        "name": "/낚시 퀘스트",
        "perm": "user",
        "settings_path": "👤 개인 2p > 👜 낚시 가방 & 퀘스트",
        "desc": "매일 KST 00:00 갱신되는 일일 낚시 의뢰 3종 완료 시 낚시 골드(🪙) + 크리스탈(💎) 보상 수령",
        "params": "없음",
        "example": "/낚시 퀘스트",
        "source": "cogs/fishing.py",
    },
    {
        "category": "fishing",
        "cat_label": "🎣 통합 낚시 (호수·강·바다)",
        "name": "/낚시 프로필",
        "perm": "user",
        "settings_path": "👤 개인 2p > 👜 낚시 가방 & 퀘스트",
        "desc": "낚시꾼 레벨·장비 강화·금관/변이·최고 콤보·보물·레이드·1:1 대결 전적·도감 수집률 종합 라이선스 조회",
        "params": "유저: [@멤버(선택)]",
        "example": "/낚시 프로필",
        "source": "cogs/fishing.py",
    },
    {
        "category": "fishing",
        "cat_label": "🎣 통합 낚시 (호수·강·바다)",
        "name": "/낚시 환경",
        "perm": "user",
        "settings_path": "👤 개인 2p > 👜 낚시 가방 & 퀘스트",
        "desc": "현재 KST 낮/밤·피딩타임·날씨·실시간 어시장 시세·서버 보스 레이드 현황 및 추천 대물 예보",
        "params": "없음",
        "example": "/낚시 환경",
        "source": "cogs/fishing.py",
    },
    {
        "category": "fishing",
        "cat_label": "🎣 통합 낚시 (호수·강·바다)",
        "name": "/낚시 대회",
        "perm": "user",
        "settings_path": "🎮 미니게임 3p > 🏅 주말·제철 낚시대회",
        "desc": "주말 낚시 대회 & 계절 한정 어종(+25%🪙·1.5배 점수) 토너먼트 실시간 순위표 조회 및 개최·정산",
        "params": "동작: [현황/개최/정산(선택)] 종목: [최장어/총중량/제철포인트(선택)]",
        "example": "/낚시 대회",
        "source": "cogs/fishing.py",
    },

    # 5. 💳 통합 경제 & 프로필카드 & 칭호 (economy)
    {
        "category": "economy",
        "cat_label": "💳 통합 경제 & 프로필카드",
        "name": "/프로필카드",
        "perm": "user",
        "settings_path": "👤 개인 1p > 🪪 통합 PNG 프로필카드",
        "desc": "프로세카·원신·스타레일·낚시·생활·칭호·배지를 한 장에 담은 통합 프로필 카드 발급",
        "params": "유저: [@멤버(선택)]",
        "example": "/프로필카드",
        "source": "cogs/economy.py",
    },
    {
        "category": "economy",
        "cat_label": "💳 통합 경제 & 프로필카드",
        "name": "/경제 송금",
        "perm": "user",
        "settings_path": "👤 개인 1p > 💸 크리스탈 송금",
        "desc": "다른 서버 멤버에게 크리스탈(💎)을 안전하게 송금합니다 (5% 세금 차감 · 일일 최대 5,000💎 한도)",
        "params": "상대: [@멤버] 금액: [10~5000💎]",
        "example": "/경제 송금 상대:@친구 금액:500",
        "source": "cogs/economy.py",
    },
    {
        "category": "economy",
        "cat_label": "💳 통합 경제 & 프로필카드",
        "name": "/경제 칭호",
        "perm": "user",
        "settings_path": "👤 개인 1p > 🏷️ 칭호 상점 & 배지",
        "desc": "크리스탈·낚시골드로 특별 칭호를 구매·장착하고, 자동 해금된 업적 배지 쇼케이스를 관리합니다",
        "params": "없음 (상점 & 장착 뷰 오픈)",
        "example": "/경제 칭호",
        "source": "cogs/economy.py",
    },
    {
        "category": "economy",
        "cat_label": "💳 통합 경제 & 프로필카드",
        "name": "/경제 랭킹",
        "perm": "user",
        "settings_path": "🎮 미니게임 4p > 🏆 통합 랭킹 보드 (또는 홈 드롭다운)",
        "desc": "전 서버 통합 크리스탈 · 낚시 골드 · 통합 순자산(Net Worth) 부자 랭킹을 확인합니다",
        "params": "없음",
        "example": "/경제 랭킹",
        "source": "cogs/economy.py",
    },

    # 6. 🌾 농장 & 공동농장 & 펫 & 요리 (life)
    {
        "category": "life",
        "cat_label": "🌾 생활 (농장·공동농장·펫·요리)",
        "name": "/생활 대시보드",
        "perm": "user",
        "settings_path": "🎮 미니게임 3p > 🌿 생활 통합 대시보드",
        "desc": "개인 농장 · 서버 공동농장 · 펫 · 요리 및 현재 적용 중인 패시브 버프를 한눈에 관리하는 통합 현황판",
        "params": "없음",
        "example": "/생활 대시보드",
        "source": "cogs/life.py",
    },
    {
        "category": "life",
        "cat_label": "🌾 생활 (농장·공동농장·펫·요리)",
        "name": "/생활 농장",
        "perm": "user",
        "settings_path": "🎮 미니게임 3p > 🌾 농장·공동농장·펫·요리",
        "desc": "나만의 개인 밭에 작물 씨앗을 심고 물주기·비료주기·수확·판매를 진행합니다",
        "params": "없음",
        "example": "/생활 농장",
        "source": "cogs/life.py",
    },
    {
        "category": "life",
        "cat_label": "🌾 생활 (농장·공동농장·펫·요리)",
        "name": "/생활 공동농장",
        "perm": "user",
        "settings_path": "🎮 미니게임 3p > 🌾 농장·공동농장·펫·요리",
        "desc": "서버 전체 유저와 함께 가꾸는 서버 공동 농장(Lv.1~10 · 일일 배당금 · 전 서버원 버프)을 엽니다",
        "params": "없음",
        "example": "/생활 공동농장",
        "source": "cogs/life.py",
    },
    {
        "category": "life",
        "cat_label": "🌾 생활 (농장·공동농장·펫·요리)",
        "name": "/생활 펫",
        "perm": "user",
        "settings_path": "🎮 미니게임 3p > 🌾 농장·공동농장·펫·요리",
        "desc": "6종의 귀여운 펫을 입양·먹이주기·교감하며 낚시 출조 쿨타임·희귀·크기·골드 및 출석체크 보너스 버프를 받습니다",
        "params": "없음",
        "example": "/생활 펫",
        "source": "cogs/life.py",
    },
    {
        "category": "life",
        "cat_label": "🌾 생활 (농장·공동농장·펫·요리)",
        "name": "/생활 요리",
        "perm": "user",
        "settings_path": "🎮 미니게임 3p > 🌾 농장·공동농장·펫·요리",
        "desc": "낚시로 잡은 미잠금 ★1~2 물고기와 수확한 농작물로 요리를 만들어 강력한 버프를 획득합니다",
        "params": "없음",
        "example": "/생활 요리",
        "source": "cogs/life.py",
    },

    # 7. 👶 타인의 삶 — 인생 시뮬레이션 (other_life)
    {
        "category": "other_life",
        "cat_label": "👶 타인의 삶 (인생 시뮬레이션)",
        "name": "/타인의삶 플레이",
        "perm": "user",
        "settings_path": "🎮 미니게임 4p > 👶 타인의 삶 플레이",
        "desc": "0세 탄생부터 황혼까지 매 턴 선택지로 운명을 개척하는 1,000종 멀티 엔딩 인생 시뮬레이션 RPG",
        "params": "이름: [주인공 이름(선택)]",
        "example": "/타인의삶 플레이",
        "source": "cogs/other_life.py",
    },
    {
        "category": "other_life",
        "cat_label": "👶 타인의 삶 (인생 시뮬레이션)",
        "name": "/타인의삶 도감",
        "perm": "user",
        "settings_path": "🎮 미니게임 4p > 📜 타인의 삶 엔딩도감",
        "desc": "해금한 1,000종 멀티 엔딩 도감(등급 필터·검색·수집률)과 내가 살아온 역대 생애 전기 아카이브 열람",
        "params": "유저: [@멤버(선택)]",
        "example": "/타인의삶 도감",
        "source": "cogs/other_life.py",
    },
    {
        "category": "other_life",
        "cat_label": "👶 타인의 삶 (인생 시뮬레이션)",
        "name": "/타인의삶 랭킹",
        "perm": "user",
        "settings_path": "🎮 미니게임 4p > 🏆 통합 랭킹 보드 (또는 홈 드롭다운)",
        "desc": "서버 유저들의 타인의 삶 엔딩 수집률 · 최고 인생 점수 명예의 전당을 확인합니다",
        "params": "없음",
        "example": "/타인의삶 랭킹",
        "source": "cogs/other_life.py",
    },

    # 8. 🎫 1:1 티켓 & 임시음성방 & 커뮤니티 방어 (tickets)
    {
        "category": "tickets",
        "cat_label": "🎫 티켓 & 임시음성방 & 보안",
        "name": "/티켓 관리",
        "perm": "admin",
        "settings_path": "⚙️ 고급 1p > 🎫 1:1 문의티켓 설정",
        "desc": "[서버 관리자] 서버에 여러 개의 문의 티켓 종류(최대 20개)를 추가·선택·수정·삭제하고, 게시된 패널을 실시간 갱신합니다",
        "params": "없음 (드롭다운·버튼 제어판)",
        "example": "/티켓 관리",
        "source": "cogs/tickets.py",
    },
    {
        "category": "tickets",
        "cat_label": "🎫 티켓 & 임시음성방 & 보안",
        "name": "/티켓 설정",
        "perm": "admin",
        "settings_path": "⚙️ 고급 1p > 🎫 1:1 문의티켓 설정",
        "desc": "[서버 관리자] 지정한 티켓 종류별 카테고리, 담당자 역할, 로그 채널, 생성 방식(채널/스레드), 인당 최대수, 패널 버튼 이름 설정",
        "params": "카테고리/담당역할/로그채널/생성방식/인당최대수/버튼이름/티켓",
        "example": "/티켓 설정",
        "source": "cogs/tickets.py",
    },
    {
        "category": "tickets",
        "cat_label": "🎫 티켓 & 임시음성방 & 보안",
        "name": "/티켓 패널생성",
        "perm": "admin",
        "settings_path": "⚙️ 고급 1p > 🎫 1:1 문의티켓 설정",
        "desc": "[서버 관리자] 유저가 버튼을 눌러 즉시 1:1 비밀 문의방을 열 수 있는 영구 안내 패널 발행 (다중 티켓 종류·버튼 이름 커스텀 지원)",
        "params": "채널: [#채널(선택)] 제목: [선택] 설명: [선택] 버튼이름: [선택] 티켓: [선택]",
        "example": "/티켓 패널생성 채널:#문의하기",
        "source": "cogs/tickets.py",
    },
    {
        "category": "tickets",
        "cat_label": "🎫 티켓 & 임시음성방 & 보안",
        "name": "/티켓닫기",
        "perm": "user",
        "settings_path": "⚙️ 고급 1p > 🎫 1:1 문의티켓 설정",
        "desc": "활성화된(진행 중인) 1:1 문의 티켓 채널에서만 실행 가능하며, 티켓을 종료하고 UTF-8 `.txt` 대화 기록을 보존합니다 (상담자·담당자 모두 닫기 가능 / 삭제·다시열기·멤버추가·제거·목록은 담당자 전용)",
        "params": "사유: [종료 사유(선택)]",
        "example": "/티켓닫기",
        "source": "cogs/tickets.py",
    },
    {
        "category": "tickets",
        "cat_label": "🎫 티켓 & 임시음성방 & 보안",
        "name": "/티켓 삭제",
        "perm": "admin",
        "settings_path": "⚙️ 고급 1p > 🎫 1:1 문의티켓 설정",
        "desc": "[티켓 담당자 전용] 문의 티켓 채널을 대화록 자동 백업 후 완전히 삭제합니다 (`다시열기`, `멤버추가`, `멤버제거`, `목록` 관리 역시 티켓 담당자 전용)",
        "params": "없음",
        "example": "/티켓 삭제",
        "source": "cogs/tickets.py",
    },
    {
        "category": "tickets",
        "cat_label": "🎫 티켓 & 임시음성방 & 보안",
        "name": "스레드 포럼 설정",
        "perm": "admin",
        "settings_path": "⚙️ 고급 1p > 💬 스레드 포럼 설정",
        "desc": "[서버 관리자] 일반 텍스트 채널을 스레드 기반 포럼 게시판으로 운영합니다. 태그(프리셋·관리자 전용), 이미지/파일 첨부(최대 4개), 추천(👍), 해결 완료(✅), 상단 고정(📌), 검색·정렬, 포럼 전용 모드, 글쓰기 쿨타임·슬로우모드를 지원합니다",
        "params": "없음 (스튜디오 제어판 / `!포럼`)",
        "example": "/설정 ➔ ⚙️ 고급 1p ➔ 💬 스레드 포럼 설정",
        "source": "cogs/forum.py",
    },
    {
        "category": "tickets",
        "cat_label": "🎫 티켓 & 임시음성방 & 보안",
        "name": "!포럼 / !포럼글쓰기",
        "perm": "user",
        "settings_path": "⚙️ 고급 1p > 💬 스레드 포럼 설정",
        "desc": "포럼 게시판이 연결된 채널에서 글 목록·검색·필터·정렬을 열거나(`!포럼`), 즉시 새 스레드 게시글 작성 창을 엽니다(`!포럼글쓰기`). 채널 하단 패널 버튼으로도 언제든 이용할 수 있습니다",
        "params": "없음 (관리자는 `!포럼 설정`으로 스튜디오 즉시 실행)",
        "example": "!포럼",
        "source": "cogs/forum.py",
    },
    {
        "category": "tickets",
        "cat_label": "🎫 티켓 & 임시음성방 & 보안",
        "name": "/임시음성방",
        "perm": "user",
        "settings_path": "🌐 일반 2p > 🎛️ 내 임시음성방 리모컨 / ⚙️ 고급 2p > 🔊 임시음성방 설정",
        "desc": "방장·멤버는 내 임시 음성방 리모컨 호출, [서버 관리자]는 카테고리·생성기 채널을 지정해 입장 시 개인 음성방이 자동 생성·삭제되는 Join-to-Create 설정",
        "params": "메뉴: [리모컨호출(일반)/관리자설정(서버 관리자 전용)]",
        "example": "/설정 ➔ ⚙️ 고급 2p ➔ 🔊 임시음성방 설정",
        "source": "cogs/community.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "환영/작별 배너 설정",
        "perm": "admin",
        "settings_path": "⚙️ 고급 3p > 👋 환영/작별 배너 설정",
        "desc": "[서버 관리자] 신규 멤버 입장·퇴장 시 고해상도 PNG 환영/작별 배너 카드 자동 발송, 다중 자동 역할 부여(최대 10개), 임베드 제목 커스텀·숨김 및 카드 이미지 안 환영/작별 멘트·색상 개별 편집 (미리보기 테스트 지원)",
        "params": "채널/임베드제목(숨김 가능)/본문문구/카드문구/배너색상/자동역할",
        "example": "/설정 ➔ ⚙️ 고급 3p ➔ 👋 환영/작별 배너 설정",
        "source": "cogs/community.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "실시간 카운트다운 스튜디오",
        "perm": "admin",
        "settings_path": "⚙️ 고급 1p > ⏳ 실시간 카운트다운",
        "desc": "[서버 관리자] 시험·방송·내전·이벤트 시작 시각에 맞춘 실시간 카운트다운 타이머 임베드 발행 (멤버 [🔔 시작 알림 받기] 구독, 관리자 [+10분 연장/취소], 종료 시 자동 시작 알림 발송)",
        "params": "제목/시간(30분·2시간·21:00·내일 20:00 등)/채널/종료멘션",
        "example": "/설정 ➔ ⚙️ 고급 1p ➔ ⏳ 실시간 카운트다운",
        "source": "cogs/community.py",
    },
    {
        "category": "tickets",
        "cat_label": "🎫 티켓 & 임시음성방 & 보안",
        "name": "/고정메시지 설정",
        "perm": "admin",
        "settings_path": "⚙️ 고급 2p > 📌 자동 고정메시지",
        "desc": "[서버 관리자] 채널 하단에 항상 유지되는 자동 고정 메시지 설정 (전용 웹훅 `무로시` 발송 · 봇에 `웹훅 관리` 권한 필요, 임베드 박스 ON / 일반 텍스트 OFF 실시간 전환 · 제목 생략 가능 · 메시지 개수/마지막 채팅 몇 초 뒤/복합 방식 · 색상 실시간 반영)",
        "params": "임베드: [사용/안씀] 방식: [개수/대기초/복합] 간격: [1~100개] 대기초: [0~600초] 색상: [6종]",
        "example": "/고정메시지 설정",
        "source": "cogs/community.py",
    },
    {
        "category": "tickets",
        "cat_label": "🎫 티켓 & 임시음성방 & 보안",
        "name": "/링크미리보기 설정",
        "perm": "admin",
        "settings_path": "⚙️ 고급 2p > 🔗 SNS 링크보정 설정",
        "desc": "[서버 관리자] X(트위터)·인스타·틱톡·픽시브 미리보기 보정 및 추적 태그(utm 등) 자동 제거 설정",
        "params": "없음 (설정 뷰 오픈)",
        "example": "/링크미리보기 설정",
        "source": "cogs/community.py",
    },
    {
        "category": "tickets",
        "cat_label": "🎫 티켓 & 임시음성방 & 보안",
        "name": "/비상모드 설정",
        "perm": "admin",
        "settings_path": "⚙️ 고급 2p > 🚨 레이드 비상방어",
        "desc": "[서버 관리자] 단시간 대량 입장(Raid) 자동 감지 임계치, 신규 계정 기준일, 자동 초대 중지 및 격리/타임아웃 설정",
        "params": "없음 (방어 설정 뷰 오픈)",
        "example": "/비상모드 설정",
        "source": "cogs/community.py",
    },
    {
        "category": "tickets",
        "cat_label": "🎫 티켓 & 임시음성방 & 보안",
        "name": "/릴레이소설 시작",
        "perm": "user",
        "settings_path": "🌐 일반 3p > ✍️ 협동 릴레이소설",
        "desc": "채널 멤버들이 한 줄씩 이어 쓰는 협동 릴레이 소설 개설 (블라인드/전체공개 모드 지원)",
        "params": "제목: [제목] 첫문장: [첫 줄] 목표턴: [3~30턴] 공개모드: [블라인드/전체공개]",
        "example": "/릴레이소설 시작 제목:세카이의 밤 첫문장:자정이 되자 휴대폰 화면이 빛났다.",
        "source": "cogs/community.py",
    },

    # 9. 📅 D-Day & 생일 & 라이프 (dday)
    {
        "category": "dday",
        "cat_label": "📅 D-Day & 생일 & 라이프",
        "name": "/생일등록",
        "perm": "user",
        "settings_path": "👤 개인 3p > 💑 내 생일 & 파트너",
        "desc": "내 생일을 등록해 당일 자정 축하 알림과 +500💎 보너스를 받고 서버 멤버 생일 전광판 확인",
        "params": "동작: [등록/전광판/삭제] 월: [1~12] 일: [1~31] 메모: [생일소원]",
        "example": "/생일등록 동작:register 월:2 일:10 메모:축하해주세요!",
        "source": "cogs/dday.py",
    },
    {
        "category": "dday",
        "cat_label": "📅 D-Day & 생일 & 라이프",
        "name": "/디데이목록",
        "perm": "user",
        "settings_path": "🌐 일반 1p > 📋 D-Day 전광판",
        "desc": "등록된 모든 D-Day 일정의 진행 상황을 은하수 잔디 막대 그래프로 확인 (`[📦 지나간 D-Day]` 추억 보관소 포함)",
        "params": "없음",
        "example": "/설정 ➔ 🌐 일반 1p",
        "source": "cogs/dday.py",
    },
    {
        "category": "dday",
        "cat_label": "📅 D-Day & 생일 & 라이프",
        "name": "/디데이추가",
        "perm": "admin",
        "settings_path": "⚙️ 고급 3p > 📅 D-Day & 채널 설정 (또는 홈 드롭다운)",
        "desc": "[서버 관리자] 새 서버 D-Day 일정을 추가하고 선택한 카테고리에 음성 전광판 채널 자동 생성 (전광판 설정 및 D-Day 수정·삭제 지원)",
        "params": "이름: [제목] 날짜: [YYYY-MM-DD] 카테고리: [채널위치(선택)] 이모지: [아이콘(선택)]",
        "example": "/디데이추가 이름:수능 날짜:2026-11-19",
        "source": "cogs/dday.py",
    },
    {
        "category": "dday",
        "cat_label": "📅 D-Day & 생일 & 라이프",
        "name": "/비밀디데이",
        "perm": "user",
        "settings_path": "👤 개인 3p > 🔒 나만의 비밀 D-Day",
        "desc": "나만 볼 수 있는 비밀 D-Day 및 타임캡슐(목표일 오전 9시 개인 DM 전송) 관리",
        "params": "동작: [비밀보드/추가/목록/삭제] 이름: [제목] 날짜: [YYYY-MM-DD]",
        "example": "/비밀디데이 동작:추가 이름:자격증시험 날짜:2026-11-25",
        "source": "cogs/dday.py",
    },
    {
        "category": "dday",
        "cat_label": "📅 D-Day & 생일 & 라이프",
        "name": "/파트너",
        "perm": "user",
        "settings_path": "👤 개인 3p > 💑 내 생일 & 파트너",
        "desc": "연인·친구와 파트너를 맺어 공동 D-Day와 둘만의 공유 음악 보관함 관리",
        "params": "동작: [보드열기/신청/공동디데이추가/삭제/공유음악/해제] 유저: [@파트너]",
        "example": "/파트너 동작:보드열기",
        "source": "cogs/dday.py",
    },
    {
        "category": "dday",
        "cat_label": "📅 D-Day & 생일 & 라이프",
        "name": "/집중모드",
        "perm": "user",
        "settings_path": "👤 개인 3p > ⏳ 뽀모도로 집중모드",
        "desc": "뽀모도로 스터디 타이머 (집중 시간과 휴식 시간 사이클 안내 및 집중 보상 지급)",
        "params": "동작: [시작/중지] 집중시간: [분] 휴식시간: [분] 세트수: [횟수]",
        "example": "/집중모드 동작:시작 집중시간:25 휴식시간:5 세트수:4",
        "source": "cogs/dday.py",
    },
    {
        "category": "dday",
        "cat_label": "📅 D-Day & 생일 & 라이프",
        "name": "/하드코어스터디",
        "perm": "user",
        "settings_path": "👤 개인 3p > 🔥 하드코어 스터디",
        "desc": "자격증/코딩 전용 50분 집중 · 10분 휴식 사이클 및 은하수 보라잔디(🟪)와 대량 크리스탈 획득",
        "params": "동작: [시작/중지/현황] 목표: [과목/내용] 목표시간: [50~250분]",
        "example": "/하드코어스터디 동작:시작 목표:코딩테스트 목표시간:100",
        "source": "cogs/dday.py",
    },
    {
        "category": "dday",
        "cat_label": "📅 D-Day & 생일 & 라이프",
        "name": "/오늘목표",
        "perm": "user",
        "settings_path": "👤 개인 3p > 🌱 오늘목표 & 은하수잔디",
        "desc": "오늘의 할 일(To-Do) 목록을 관리하고 최근 7일간의 은하수 잔디(🌌🌠🌑) 달성",
        "params": "새목표: [할일내용(선택)]",
        "example": "/오늘목표 새목표:프로세카 5판 플레이",
        "source": "cogs/dday.py",
    },
    {
        "category": "dday",
        "cat_label": "📅 D-Day & 생일 & 라이프",
        "name": "/미래시",
        "perm": "user",
        "settings_path": "🌐 일반 1p > 🔭 프로세카 미래시·이벤트",
        "desc": "프로세카 한국 서버의 다가오는 이벤트 미래시 일정과 상세 타임라인 카드 확인 (한섭·일섭 실시간 이벤트 조회 포함)",
        "params": "년도: [2026] 월: [1~12월]",
        "example": "/미래시 년도:2026 월:11",
        "source": "cogs/gacha.py",
    },
    {
        "category": "dday",
        "cat_label": "📅 D-Day & 생일 & 라이프",
        "name": "/알림설정",
        "perm": "admin",
        "settings_path": "⚙️ 고급 3p > 📅 D-Day & 채널 설정 (또는 홈 드롭다운)",
        "desc": "[서버 관리자] 매일 오전 9시 D-Day 브리핑 알림을 받을 텍스트 채널과 기본 카테고리 설정",
        "params": "알림채널: [#채널] 기본카테고리: [카테고리]",
        "example": "/알림설정 알림채널:#디데이알림",
        "source": "cogs/dday.py",
    },

    # 10. 🎲 미니게임 & 파티 모집 (games)
    {
        "category": "games",
        "cat_label": "🎲 미니게임 & 파티 모집",
        "name": "/모집",
        "perm": "user",
        "settings_path": "🌐 일반 3p > 🎮 게임 파티모집",
        "desc": "프로세카 협력 라이브, 롤, 발로란트, 스팀 등 모든 게임 파티원 실시간 모집 (팝업 모달 지원, 풀방 시 전원 자동 멘션)",
        "params": "옵션 없이 실행 시 모달 팝업, 또는 게임/인원수/목표/방번호 지정",
        "example": "/모집",
        "source": "cogs/stats.py",
    },
    {
        "category": "games",
        "cat_label": "🎲 미니게임 & 파티 모집",
        "name": "/끝말잇기",
        "perm": "user",
        "settings_path": "🎮 미니게임 4p > 🔤 실시간 끝말잇기",
        "desc": "표준 두음법칙이 완벽 적용되는 실시간 끝말잇기 배틀! (봇 1:1 또는 유저 대결, 승리 시 +80💎 · 일 3회)",
        "params": "상대유저: [@멤버(선택)] 시작단어: [첫단어(선택)]",
        "example": "/끝말잇기 시작단어:세카이",
        "source": "cogs/stats.py",
    },
    {
        "category": "games",
        "cat_label": "🎲 미니게임 & 파티 모집",
        "name": "/러시안룰렛",
        "perm": "user",
        "settings_path": "🎮 미니게임 4p > 🔫 스릴 러시안룰렛",
        "desc": "6연발 리볼버에 실탄을 장전하고 방아쇠를 당기는 100% 무료 벌칙 서바이벌 파티 게임 (재화 베팅 없음)",
        "params": "실탄수: [1~5발(선택)]",
        "example": "/러시안룰렛 실탄수:1",
        "source": "cogs/stats.py",
    },
    {
        "category": "games",
        "cat_label": "🎲 미니게임 & 파티 모집",
        "name": "/날씨",
        "perm": "user",
        "settings_path": "🌐 일반 3p > 🌤️ 실시간 날씨",
        "desc": "기상청(KMA)/ECMWF 실시간 관측 기온, 체감온도, 미세먼지(PM10/PM2.5), 강수확률 및 우산 가이드",
        "params": "지역: [도시/시/군/구 이름]",
        "example": "/날씨 지역:서울",
        "source": "cogs/stats.py",
    },
    {
        "category": "games",
        "cat_label": "🎲 미니게임 & 파티 모집",
        "name": "/알림예약",
        "perm": "user",
        "settings_path": "👤 개인 3p > ⏰ 개인 스마트 알림예약",
        "desc": "'30분 뒤', '1시간 후', '15:30' 등 자연어로 예약하면 정확한 시각에 DM 및 채널 멘션으로 알림 발송",
        "params": "시간: [자연어/시각] 내용: [알림메모] 방식: [DM+채널/채널만/DM만]",
        "example": "/알림예약 시간:30분 뒤 내용:라면 불 끄기",
        "source": "cogs/dday.py",
    },

    # 11. 📊 서버/유저 통계 & 건의 (stats)
    {
        "category": "stats",
        "cat_label": "📊 서버/유저 통계 & 건의",
        "name": "/유저정보",
        "perm": "user",
        "settings_path": "👤 개인 1p > 📊 내 디스코드 정보",
        "desc": "멤버의 디스코드 가입일, 서버 입장 순번(#N번째), 보유 역할, 출석/크리스탈/채팅량 상세 분석",
        "params": "유저: [@멤버(선택)]",
        "example": "/유저정보",
        "source": "cogs/stats.py",
    },
    {
        "category": "stats",
        "cat_label": "📊 서버/유저 통계 & 건의",
        "name": "/서버통계",
        "perm": "user",
        "settings_path": "🌐 일반 3p > 📊 실시간 서버통계",
        "desc": "서버의 일일/주간 채팅량, Top3 활성 채널, 실시간 음성 통화 인원, 출석률 및 시간대별 분포 (기본 전체 집계 · 관리자가 드롭다운으로 비공개 채널 제외 설정 가능)",
        "params": "기간: [일간/주간] 상세보기: [요약/상세]",
        "example": "/서버통계",
        "source": "cogs/stats.py",
    },
    {
        "category": "stats",
        "cat_label": "📊 서버/유저 통계 & 건의",
        "name": "/랭크",
        "perm": "user",
        "settings_path": "🌐 일반 3p > 🏆 채팅·음성 랭크 (또는 /랭크)",
        "desc": "내 채팅 횟수(도배 방지 적용)·음성 참여 시간·종합/채팅/음성 랭크 순위를 한눈에 확인하고, 서버 관리자는 집계에서 제외할 채널·카테고리를 드롭다운으로 지정할 수 있습니다.",
        "params": "멤버: [@멤버(선택)] 보기: [내 랭크/종합·채팅·음성 순위/제외 채널 설정(관리자)]",
        "example": "/랭크",
        "source": "cogs/stats.py",
    },
    {
        "category": "stats",
        "cat_label": "📊 서버/유저 통계 & 건의",
        "name": "/건의",
        "perm": "user",
        "settings_path": "🌐 일반 3p > 📬 봇 건의 & 피드백 (또는 /건의)",
        "desc": "개발진/운영진에게 버그 제보·기능 제안·개선 의견 접수 (분류 선택 · 본인 이메일 필수 / 미작성 시 계정 공개 + 봇 DM 수신 허용 필요)",
        "params": "분류: [버그/기능제안/편의성/기타(선택)] 유형: [계정공개/익명(선택)] 이메일: [회신이메일] 제목·내용·첨부파일(선택)",
        "example": "/건의",
        "source": "cogs/stats.py",
    },
    {
        "category": "stats",
        "cat_label": "📊 서버/유저 통계 & 건의",
        "name": "/후원",
        "perm": "user",
        "settings_path": "🏠 홈 빠른 실행 > 💖 팀 봉화 후원하기 (또는 /후원)",
        "desc": "24시간 봇 서버 호스팅 유지를 위한 순수 자발적 후원 및 전용 치장 칭호/배지 안내 (재화·확률 혜택 없음)",
        "params": "없음",
        "example": "/후원",
        "source": "cogs/stats.py",
    },
    {
        "category": "stats",
        "cat_label": "📊 서버/유저 통계 & 건의",
        "name": "/초대",
        "perm": "user",
        "settings_path": "🏠 홈 빠른 실행 > 🤖 봇 초대 & 서포트 서버 (또는 /초대)",
        "desc": "다른 디스코드 서버로 norosi 봇을 초대하는 공식 링크 및 최소 권한 안내, 서포트 서버 접속",
        "params": "없음",
        "example": "/초대",
        "source": "cogs/stats.py",
    },
    {
        "category": "stats",
        "cat_label": "📊 서버/유저 통계 & 건의",
        "name": "/약관",
        "perm": "user",
        "settings_path": "🏠 홈 빠른 실행 > 📜 이용약관 · 개인정보 처리방침 (또는 /약관)",
        "desc": "이용약관, 개인정보 처리방침, 비공식 팬 시뮬레이터 저작권 면책, 사행성·현금거래(RMT) 금지 정책 열람",
        "params": "없음",
        "example": "/약관",
        "source": "cogs/stats.py",
    },
    {
        "category": "stats",
        "cat_label": "📊 서버/유저 통계 & 건의",
        "name": "/데이터삭제",
        "perm": "user",
        "settings_path": "🏠 홈 빠른 실행 > 🗑️ 내 데이터 영구 삭제 (또는 /데이터삭제)",
        "desc": "봇에 저장된 내 모든 프로필·출석·가챠·낚시·농장 데이터를 영구 삭제",
        "params": "없음",
        "example": "/데이터삭제",
        "source": "cogs/stats.py",
    },
    {
        "category": "stats",
        "cat_label": "📊 서버/유저 통계 & 건의",
        "name": "/서버데이터삭제",
        "perm": "admin",
        "settings_path": "⚙️ 고급 3p > ⚠️ 서버 데이터초기화 > 🗑️ 서버 전체 데이터 영구 파기 (또는 /서버데이터삭제)",
        "desc": "[서버 관리자] 현재 서버의 모든 설정·로그·티켓·디데이·공동농장·통계 데이터를 영구 삭제 (전 서버 통합 가챠·낚시 기록은 유지)",
        "params": "없음",
        "example": "/서버데이터삭제",
        "source": "cogs/stats.py",
    },
    {
        "category": "stats",
        "cat_label": "📊 서버/유저 통계 & 건의",
        "name": "/봇상태",
        "perm": "owner",
        "settings_path": "⚙️ 고급 4p > 🤖 [봇주인] 봇 상태 진단",
        "desc": "[봇 주인 전용] 호스트 리소스·핑·보안·접속 서버 목록·최근 시스템 로그·현재 커밋 버전을 상세/요약 버전으로 진단 (`!봇상태` 지원)",
        "params": "버전: [상세/요약(선택)] (뷰 내 상세/요약 전환 버튼 제공)",
        "example": "/봇상태 버전:요약",
        "source": "cogs/stats.py",
    },
    {
        "category": "stats",
        "cat_label": "📊 서버/유저 통계 & 건의",
        "name": "!후원자-관리",
        "perm": "owner",
        "settings_path": "⚙️ 고급 4p > 💾 [봇주인] 백업 & 동기화 > 💖 후원자 칭호·배지 관리 (또는 !후원자-관리)",
        "desc": "[봇 주인 전용] 후원자 전용 칭호(프리셋 3종 및 커스텀 칭호)와 프로필 배지를 부여·토글·회수하고 후원자 명단을 관리",
        "params": "대상유저(선택), 동작(부여/칭호/배지/토글/회수)",
        "example": "!후원자-관리",
        "source": "cogs/stats.py",
    },

    # 12. 🎵 음악 & 플레이리스트 (music)
    {
        "category": "music",
        "cat_label": "🎵 음악 & 플레이리스트",
        "name": "/플레이리스트",
        "perm": "user",
        "settings_path": "🌐 일반 2p > 💿 플리 스튜디오",
        "desc": "유튜브·스포티파이·사운드클라우드 기반 나만의 플레이리스트 제작, 음성채널 순차 자동재생·리모컨 및 24/7 상주 모드(봇주 전용)",
        "params": "동작: [스튜디오/음성자동재생/음성리모컨/24/7상주(봇주)/음성정지/곡추가/새플리/공유]",
        "example": "/플레이리스트",
        "source": "cogs/music.py",
    },
    {
        "category": "music",
        "cat_label": "🎵 음악 & 플레이리스트",
        "name": "/플리재생",
        "perm": "user",
        "settings_path": "🌐 일반 2p > 💿 플리 스튜디오",
        "desc": "내 음성채널에서 플레이리스트를 지정 순번부터 즉시 자동재생 (배속·헤드셋 제어 지원)",
        "params": "플리선택: [선택] 시작순번: [숫자(기본: 1)]",
        "example": "/설정 ➔ 🌐 일반 2p",
        "source": "cogs/music.py",
    },
    {
        "category": "music",
        "cat_label": "🎵 음악 & 플레이리스트",
        "name": "/플리곡추가",
        "perm": "user",
        "settings_path": "🌐 일반 2p > 💿 플리 스튜디오",
        "desc": "내 플레이리스트에 곡(제목 또는 링크)을 빠르게 추가 (플레이리스트 목록·가져오기·곡 삭제 지원)",
        "params": "곡: [제목/링크] 아티스트: [선택] 플리선택: [선택]",
        "example": "/설정 ➔ 🌐 일반 2p",
        "source": "cogs/music.py",
    },
    {
        "category": "music",
        "cat_label": "🎵 음악 & 플레이리스트",
        "name": "/음악지금추천",
        "perm": "user",
        "settings_path": "🌐 일반 2p > 🎧 지금 음악추천",
        "desc": "현재 시간과 감성에 어울리는 프로세카/보컬로이드 노래를 즉시 추천 (내 음악 보관함 하트 저장 지원)",
        "params": "없음",
        "example": "/설정 ➔ 🌐 일반 2p",
        "source": "cogs/music.py",
    },
    {
        "category": "music",
        "cat_label": "🎵 음악 & 플레이리스트",
        "name": "/음악추천설정",
        "perm": "admin",
        "settings_path": "⚙️ 고급 3p > 🌅 음악 스케줄러 설정",
        "desc": "[서버 관리자] 매일 오전 7시 모닝 음악 추천 채널 및 맞춤형 정기 음악 알람 설정",
        "params": "채널: [#채널] 플랫폼: [유튜브/스포티파이/사운드클라우드/랜덤]",
        "example": "/설정 ➔ ⚙️ 고급 3p",
        "source": "cogs/music.py",
    },
    {
        "category": "life",
        "cat_label": "🌾 생활 · 낚시 · 농장",
        "name": "/일일루틴",
        "perm": "user",
        "settings_path": "👤 개인 4p > ☀️ 오늘의 일일 루틴",
        "desc": "출석·낚시 의뢰·개인 농장·공동농장 배당·운명뽑기·목표를 한 화면에서 확인하고 가능 보상을 일괄 수령 (+완주 보너스 · 개인 알림 설정)",
        "params": "없음 (원클릭 일괄 수령 지원)",
        "example": "/설정 ➔ 👤 개인 4p",
        "source": "cogs/routine.py",
    },
    {
        "category": "life",
        "cat_label": "🌾 생활 · 낚시 · 농장",
        "name": "/주간미션",
        "perm": "user",
        "settings_path": "👤 개인 4p > 🎯 통합 주간 미션",
        "desc": "매주 월요일(KST) 초기화되는 주간 출석·낚시·농장·도감 미션 및 3개 이상 달성 주간 완주 보너스 수령",
        "params": "없음",
        "example": "/설정 ➔ 👤 개인 4p",
        "source": "cogs/routine.py",
    },
    {
        "category": "economy",
        "cat_label": "💰 통합 경제 & 프로필",
        "name": "/환전소",
        "perm": "user",
        "settings_path": "👤 개인 4p > 💱 골드⇄크리스탈 환전",
        "desc": "낚시 골드(500🪙➔100💎)와 크리스탈(100💎➔450🪙)을 방향별 일일 3회 한도로 안전 환전",
        "params": "없음",
        "example": "/설정 ➔ 👤 개인 4p",
        "source": "cogs/routine.py",
    },
    {
        "category": "economy",
        "cat_label": "💰 통합 경제 & 프로필",
        "name": "🎟️ 주간 무료 행운 추첨",
        "perm": "user",
        "settings_path": "👤 개인 4p > ☀️ 오늘의 일일 루틴 (또는 👤 개인 1p > 🏷️ 칭호 상점 & 배지)",
        "desc": "매주 월요일 자정(KST) 추첨되는 100% 무료 번호 추첨! 무료 응모권 발급 · 당첨 시 크리스탈 지급 및 DM 알림 지원",
        "params": "일일 루틴·칭호 상점·출석체크 하단 [🎟️ 주간 무료 추첨] 버튼 (100% 무료)",
        "example": "/설정 ➔ 👤 개인 4p",
        "source": "cogs/economy.py",
    },
    {
        "category": "economy",
        "cat_label": "💰 통합 경제 & 프로필",
        "name": "📊 3대 가챠 성적표 & 🎨 카드 커스텀",
        "perm": "user",
        "settings_path": "👤 개인 1p > 🪪 통합 PNG 프로필카드",
        "desc": "프로세카·원신·스타레일 통합 가챠 통계·운 등급(SS~D) 조회 및 프로필 카드 그라데이션·HEX 색상·대표 게임 순서 커스터마이징",
        "params": "프로필 카드 하단 [📊 가챠 성적표] · [🎨 카드 커스텀] 버튼",
        "example": "/설정 ➔ 👤 개인 1p",
        "source": "cogs/economy.py",
    },
    {
        "category": "economy",
        "cat_label": "💰 통합 경제 & 프로필",
        "name": "/쇼케이스",
        "perm": "user",
        "settings_path": "👤 개인 4p > 🏆 내 수집품 쇼케이스",
        "desc": "프로세카 5인 덱 · 원신/스타레일 파티 · 수족관 대표 대물 · 타인의 삶을 한 번에 자랑하는 통합 쇼케이스",
        "params": "없음",
        "example": "/설정 ➔ 👤 개인 4p",
        "source": "cogs/routine.py",
    },
    {
        "category": "life",
        "cat_label": "🌾 생활 · 낚시 · 농장",
        "name": "/파트너농장물주기",
        "perm": "user",
        "settings_path": "👤 개인 4p > 💑 파트너 농장 물주기",
        "desc": "등록된 파트너의 개인 농장에 대신 물을 주고 양쪽 모두 일일 우정 보너스(+50💎 · +100🪙) 획득",
        "params": "없음",
        "example": "/설정 ➔ 👤 개인 4p",
        "source": "cogs/routine.py",
    },
    {
        "category": "other_life",
        "cat_label": "🎲 미니게임 & 타인의 삶",
        "name": "/즉석미니대전",
        "perm": "user",
        "settings_path": "👤 개인 4p > 🎲 즉석 미니 대전",
        "desc": "채널 멤버들과 바로 즐기는 6종 파티 미니게임: 친선 주사위 · 72종 초성 퀴즈(+30💎) · OX 퀴즈 · 숫자 야구 · 라이어 게임 · 스피드 빙고",
        "params": "없음",
        "example": "/설정 ➔ 👤 개인 4p",
        "source": "cogs/routine.py",
    },
    {
        "category": "dday",
        "cat_label": "📅 디데이 & 일정 · 출석",
        "name": "🔁 반복 할 일 루틴 & 🔔 개인 알림 설정",
        "perm": "user",
        "settings_path": "👤 개인 3p > 🌱 오늘목표 & 은하수잔디 (및 ⏰ 개인 스마트 알림예약)",
        "desc": "매일·평일·주말 자동 등록되는 반복 할 일 루틴과 출석·농장·추첨·생일·디데이 개인 DM 알림 통합 ON/OFF 설정",
        "params": "오늘 목표의 [🔁 반복 루틴] · 리마인더/일일루틴의 [🔔 개인 알림 설정]",
        "example": "/설정 ➔ 👤 개인 3p",
        "source": "cogs/dday.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "⭐ 즐겨찾기 단축바",
        "perm": "user",
        "settings_path": "🏠 /설정 홈 드롭다운 > ⭐ 홈 즐겨찾기 단축바 편집",
        "desc": "자주 쓰는 기능 최대 5개를 골라 `/설정` 홈 단축 버튼으로 설정",
        "params": "없음",
        "example": "/설정 홈 드롭다운",
        "source": "cogs/dashboard.py",
    },
    {
        "category": "music",
        "cat_label": "🎵 음악 & 플레이리스트",
        "name": "📻 무드 라디오",
        "perm": "user",
        "settings_path": "🌐 일반 2p > 📻 무드 음성 라디오",
        "desc": "로파이·프세카·새벽감성·시티팝·게임OST·카페피아노 음성 라디오 스트리밍",
        "params": "분위기: [로파이/프세카/새벽감성/시티팝/게임OST/카페피아노(선택)]",
        "example": "/설정 ➔ 🌐 일반 2p",
        "source": "cogs/music.py",
    },
    {
        "category": "games",
        "cat_label": "🎲 미니게임 & 파티 모집 & 유틸",
        "name": "🗓️ 예약 이벤트",
        "perm": "user",
        "settings_path": "🌐 일반 3p > 🗓️ 예약 이벤트 RSVP",
        "desc": "참가·보류·불참 버튼 집계, 정원 초과 시 대기열 자동 승격, 시작 15분 전 자동 리마인드 예약 이벤트 신청표",
        "params": "없음",
        "example": "/설정 ➔ 🌐 일반 3p",
        "source": "cogs/community.py",
    },
    {
        "category": "admin",
        "cat_label": "⚙️ 통합 설정 & 서버 관리",
        "name": "통합 기능 검색",
        "perm": "user",
        "settings_path": "🏠 홈 빠른 실행 > 🔍 통합 기능 검색 (키워드 점프)",
        "desc": "키워드로 `/설정` 내 일치 기능을 찾아 버튼으로 바로 실행",
        "params": "키워드: [디데이/낚시/라디오/티켓 등]",
        "example": "/설정 홈 드롭다운 > 🔍 통합 기능 검색",
        "source": "cogs/dashboard.py",
    },
    {
        "category": "economy",
        "cat_label": "💳 통합 경제 & 프로필카드 & 칭호",
        "name": "내 업적 & 뱃지",
        "perm": "user",
        "settings_path": "🏠 홈 빠른 실행 > 🏅 내 업적 & 뱃지 (또는 👤 개인 4p > 쇼케이스)",
        "desc": "출석·가챠·낚시·농장·인생·경제 등 13종 크로스 기능 업적 달성 현황 및 자동 해금 배지 확인",
        "params": "없음",
        "example": "/설정 홈 드롭다운 > 🏅 내 업적 & 뱃지",
        "source": "cogs/dashboard.py",
    },
]

CATEGORY_META = [
    ("admin", "⚙️ 통합 설정 & 서버 관리", "`/설정`, 기능검색, 즐겨찾기, 감사로그, 공지, 반응역할, 업스케일, 백업"),
    ("cards", "🎮 출석 & 프로세카 가챠", "출석체크, 프로세카등록(★1지급), 프로세카뽑기, 마스터랭크, 라이브(전체랭크), 마이세카이, 의상, 덱편성"),
    ("genshin", "🌠 원신 기원 & 도감 & 상점", "원신 기원, 운명의궤도, 보관함, 상점, 파티편성"),
    ("hsr", "🚄 스타레일 워프 & 편대 & 상점", "스타레일 워프, 상시300선택, 보관함, 상점, 파티편성"),
    ("fishing", "🎣 낚시 & 대회", "낚시 출조, 대회, 가방, 수족관, 상점, 퀘스트"),
    ("economy", "💳 경제 · 프로필 · 업적", "프로필카드, 송금, 칭호, 랭킹, 환전소, 쇼케이스, 13종 업적"),
    ("life", "🌾 생활 (농장·펫·요리·루틴)", "생활 대시보드, 개인/공동농장, 펫, 요리, 일일루틴, 주간미션"),
    ("other_life", "👶 타인의 삶", "인생 플레이, 엔딩 도감, 랭킹, 미니대전"),
    ("tickets", "🎫 1:1 티켓 & 음성방 & 보안", "1:1 티켓, 임시음성방, 자동고정글, SNS 링크보정, 레이드 방어"),
    ("dday", "📅 D-Day & 생일 & 스터디", "D-Day 채널·전광판·9시알림, 생일, 파트너, 비밀디데이, 목표·집중"),
    ("games", "🎲 미니게임 & 파티·예약이벤트", "파티모집, 예약이벤트(RSVP), 끝말잇기, 러시안룰렛, 날씨, 알림예약"),
    ("stats", "📊 통계 & 랭크 & 건의 & 봇상태", "유저정보, 서버통계, `/랭크`(채팅·음성 순위), 건의, `/후원`, 봇상태"),
    ("music", "🎵 음악 & 플리 & 무드라디오", "플레이리스트, 무드라디오, 음성재생, 모닝음악, 맞춤 음악알람"),
]

CATEGORY_DROPDOWN_OPTIONS = [
    ("all", "전체 요약 & /설정 홈", "4대 설정 분류·13대 카테고리 요약", "🌐"),
    ("admin", "통합 설정 & 서버 관리", "/설정·로그·공지·반응역할·업스케일", "⚙️"),
    ("cards", "출석 & 프로세카 가챠", "출석·가챠·마스터랭크·라이브·마이세카이", "🎮"),
    ("genshin", "원신 기원·도감·상점", "기원·운명의궤도·보관함·상점·파티", "🌠"),
    ("hsr", "스타레일 워프·편대", "워프·상시300·보관함·상점·편대", "🚄"),
    ("fishing", "낚시 & 대회", "출조·대회·가방·수족관·상점", "🎣"),
    ("economy", "경제 & 프로필", "프로필카드·송금·칭호·랭킹", "💳"),
    ("life", "생활 (농장·펫·요리)", "대시보드·농장·공동농장·펫·요리", "🌾"),
    ("other_life", "타인의 삶", "인생 시뮬·도감·랭킹", "👶"),
    ("tickets", "티켓 & 음성방 & 보안", "1:1티켓·임시음성방·고정·비상모드", "🎫"),
    ("dday", "D-Day & 생일 & 스터디", "디데이·생일·파트너·집중·스터디", "📅"),
    ("games", "미니게임 & 모집 & 유틸", "모집·끝말잇기·룰렛·날씨·알림예약", "🎲"),
    ("stats", "통계 & 랭크 & 건의 & 봇상태", "유저정보·서버통계·랭크·건의·봇상태", "📊"),
    ("music", "음악 & 플레이리스트", "플레이리스트·음성재생·자동추천", "🎵"),
]


_CORE_SLASH_DISPLAY_SET = frozenset({
    "/설정", "/도움말", "/출석체크", "/랭크", "/티켓닫기", "/건의", "/후원", "/초대", "/약관", "/데이터삭제", "/서버데이터삭제"
})
_RE_HELP_PERM_PREFIX = re.compile(r"^\[(?:서버\s*관리자|봇\s*주인(?:\s*전용)?)\]\s*")


_HELP_SYNONYM_MAP: Dict[str, tuple[str, ...]] = {
    "밥": ("식사", "아침", "점심", "저녁", "추천"),
    "식사": ("아침", "점심", "저녁", "추천"),
    "점메추": ("식사", "점심", "추천"),
    "저메추": ("식사", "저녁", "추천"),
    "메뉴": ("식사", "추천"),
    "프세카": ("프로세카", "세카이", "가챠"),
    "pjsk": ("프로세카", "세카이"),
    "붕스": ("스타레일", "워프"),
    "hsr": ("스타레일", "워프"),
    "출첵": ("출석", "출석체크", "달력"),
    "어항": ("수족관", "낚시"),
    "청소": ("메시지청소", "삭제"),
    "최애": ("오시", "프로필"),
    "브금": ("음악", "플리", "라디오"),
    "노래": ("음악", "플리", "라디오"),
    "공부": ("뽀모도로", "스터디", "목표"),
    "문의": ("티켓", "건의"),
    "디데이": ("d-day", "전광판"),
    "순위": ("랭킹",),
    "제외채널": ("감사로그", "제외", "로그"),
    "제외": ("감사로그", "제외채널"),
}


def _filter_catalog(category: str = "all", search_kw: str = "", perm_filter: str = "all") -> List[Dict[str, Any]]:
    filtered = COMMAND_CATALOG
    if category != "all":
        filtered = [c for c in filtered if c["category"] == category]
    if perm_filter in ("user", "admin", "owner"):
        filtered = [c for c in filtered if c.get("perm", "user") == perm_filter]
    if search_kw.strip():
        kw = search_kw.strip().lower()
        kw_compact = kw.replace(" ", "")
        variants = {kw}
        for syn in _HELP_SYNONYM_MAP.get(kw, ()):
            variants.add(syn.lower())
        if kw_compact != kw:
            for syn in _HELP_SYNONYM_MAP.get(kw_compact, ()):
                variants.add(syn.lower())
        out = []
        for c in filtered:
            blob = f"{c['name']} {c['desc']} {c['example']} {c['cat_label']} {c.get('settings_path', '')}".lower()
            blob_compact = blob.replace(" ", "")
            if any((v in blob) or (v.replace(" ", "") and v.replace(" ", "") in blob_compact) for v in variants):
                out.append(c)
        filtered = out
    return filtered


def build_help_embed(
    category: str = "all",
    search_kw: str = "",
    page: int = 0,
    perm_filter: str = "all",
) -> discord.Embed:
    """
    가독성을 극대화한 norosi 통합 도움말 임베드 빌더.
    - `/설정` (일반·고급·미니게임·개인) 구조 안내 및 권한 등급(👤일반 / 🛡️관리자 / 👑봇주인) 명확 구분
    """
    total_cmds = len(COMMAND_CATALOG)
    user_cnt = sum(1 for c in COMMAND_CATALOG if c.get("perm") == "user")
    admin_cnt = sum(1 for c in COMMAND_CATALOG if c.get("perm") == "admin")
    owner_cnt = sum(1 for c in COMMAND_CATALOG if c.get("perm") == "owner")

    header_links = (
        f"📜 **[이용약관]({TERMS_URL})**  ·  "
        f"🔒 **[개인정보처리방침]({PRIVACY_URL})**  ·  "
        f"💬 **[공식 서포트 서버]({SUPPORT_SERVER_URL})**"
    )

    # 1. 전체 요약 홈 보드 (category=='all' & page==0 & 검색/권한필터 없음)
    if category == "all" and not search_kw.strip() and perm_filter == "all" and page == 0:
        desc_lines = [
            header_links,
            "",
            "### ⚙️ 핵심 명령어 11종: `/설정` · `/출석체크` · `/랭크` · `/티켓닫기` · `/도움말` · `/건의` · `/초대` · `/후원` · `/약관` · `/데이터삭제` · `/서버데이터삭제`",
            "> 그 외 기능은 `/설정`에서 바로 실행할 수 있습니다.",
            f"• **`👤 일반` ({user_cnt}종)** — 출석 · 가챠 · 낚시 · 농장 · 음악 · 내 보관함",
            f"• **`🛡️ 관리자` ({admin_cnt}종)** — 역할 · 공지 · 티켓 · **D-Day 채널** · 보안 · 로그",
            f"• **`👑 봇주인` ({owner_cnt}종)** — 픽업 · GitHub 알림 · 봇 진단 · DB 백업",
        ]
        embed = discord.Embed(
            title="📖 norosi 도움말",
            description="\n".join(desc_lines),
            color=discord.Color.from_rgb(88, 101, 242),
            timestamp=datetime.datetime.now(core.KST),
        )

        _PILLAR_GROUPS = (
            ("🌐 일반 기능", ("dday", "music", "stats", "games")),
            ("⚙️ 서버 관리 · 고급", ("admin", "tickets")),
            ("🎮 미니게임 · 수집", ("cards", "genshin", "hsr", "fishing", "life", "other_life")),
            ("👤 개인 · 경제", ("economy",)),
        )
        cat_meta_map = {k: (t, s) for k, t, s in CATEGORY_META}
        for pillar_title, cat_keys in _PILLAR_GROUPS:
            p_lines = []
            p_total = 0
            for ck in cat_keys:
                if ck not in cat_meta_map:
                    continue
                ct, cs = cat_meta_map[ck]
                c_cnt = sum(1 for c in COMMAND_CATALOG if c["category"] == ck)
                p_total += c_cnt
                p_lines.append(f"• **{ct}** (`{c_cnt}`) — {cs}")
            embed.add_field(
                name=f"{pillar_title} ({p_total})",
                value="\n".join(p_lines)[:1024],
                inline=False,
            )

        embed.set_footer(text=f"총 {total_cmds}종 기능")
        return embed

    # 2. 상세 카드 보기 (카테고리 / 권한 필터 / 검색어 / 페이지 이동)
    filtered = _filter_catalog(category=category, search_kw=search_kw, perm_filter=perm_filter)

    if not filtered:
        embed = discord.Embed(
            title="🔍 도움말 검색 결과 없음",
            description=(
                f"⚠️ 조건(검색어: `{search_kw or '없음'}` · 권한: `{PERM_BADGE_MAP.get(perm_filter, '전체')}`)과 일치하는 기능이 없습니다.\n"
                "💡 **추천 검색어:** `디데이`, `전광판`, `라디오`, `낚시`, `티켓`, `이모지`, `후원`, `업적`"
            ),
            color=discord.Color.orange(),
            timestamp=datetime.datetime.now(core.KST),
        )
        return embed

    per_page = HELP_PER_PAGE
    total_pages = max(1, math.ceil(len(filtered) / per_page))

    is_all_unfiltered = (category == "all" and not search_kw.strip() and perm_filter == "all" and page > 0)
    eff_page = (page - 1) if is_all_unfiltered else page
    eff_page = max(0, min(eff_page, total_pages - 1))

    start_i = eff_page * per_page
    page_items = filtered[start_i : start_i + per_page]

    cat_header = "🌟 전체 기능 상세" if category == "all" else page_items[0]["cat_label"]
    perm_header = "전체" if perm_filter == "all" else PERM_BADGE_MAP.get(perm_filter, "전체")
    kw_tag = f"  ·  🔍 `{search_kw.strip()}`" if search_kw.strip() else ""
    display_curr_page = eff_page + 1

    embed = discord.Embed(
        title=f"📖 norosi 도움말 — {cat_header}",
        description=f"🔐 **{perm_header}**{kw_tag}  ·  총 `{len(filtered)}종`",
        color=discord.Color.from_rgb(0, 204, 221),
        timestamp=datetime.datetime.now(core.KST),
    )

    for item in page_items:
        perm_key = item.get("perm", "user")
        perm_tag = "" if perm_key == "user" else f" `{PERM_SHORT_BADGE.get(perm_key, '').strip('[]')}`"
        settings_loc = str(item.get("settings_path") or "⚙️ /설정 허브").replace("`", "")
        cmd_label = item["name"] if item["name"] in _CORE_SLASH_DISPLAY_SET else item["name"].lstrip("/")
        desc_clean = _RE_HELP_PERM_PREFIX.sub("", str(item.get("desc") or "")).strip()
        params_str = str(item.get("params") or "").strip().replace("`", "")
        param_line = f"\n　• 옵션: `{params_str}`" if params_str and params_str != "없음" else ""
        embed.add_field(
            name=f"🔹 {cmd_label}{perm_tag}",
            value=f"{desc_clean}\n　└ 📍 **`{settings_loc}`**{param_line}",
            inline=False,
        )

    embed.set_footer(text=f"{display_curr_page}/{total_pages}p (총 {len(filtered)}개)")
    return embed


class HelpSearchModal(core.SafeModal, title="🔍 도움말 검색"):
    _modal_intro = "찾고 싶은 명령어나 기능 키워드를 입력하면 관련 도움말과 사용법을 바로 보여드립니다."
    _modal_field_descriptions = {
        "keyword": "예: 랭크, 출석, 낚시, 음악, 디데이, 티켓 등",
    }
    keyword = discord.ui.TextInput(
        label="검색어 (기능 이름·설명·경로)",
        placeholder="예: 디데이, 전광판, 라디오, 낚시, 티켓, 업적, 후원",
        required=False,
        max_length=40,
    )

    def __init__(self, parent_view: "HelpCategoryView"):
        super().__init__()
        self.parent_view = parent_view
        if parent_view.search_kw:
            self.keyword.default = parent_view.search_kw[:40]

    async def on_submit(self, interaction: discord.Interaction):
        self.parent_view.search_kw = (self.keyword.value or "").strip()
        self.parent_view.page = 0
        self.parent_view.update_buttons()
        embed = build_help_embed(
            self.parent_view.category,
            self.parent_view.search_kw,
            self.parent_view.page,
            self.parent_view.perm_filter,
        )
        await core.safe_edit_response(interaction, embed=embed, view=self.parent_view)


class HelpCategorySelect(discord.ui.Select):
    """13대 카테고리 선택 드롭다운"""
    def __init__(self, parent_view: "HelpCategoryView"):
        self.parent_view = parent_view
        super().__init__(
            placeholder="📂 카테고리 선택...",
            min_values=1,
            max_values=1,
            options=self._build_options(parent_view.category),
            row=0,
            custom_id="norosi:HelpCategoryView:category_select",
        )

    def _build_options(self, current_cat: str):
        opts = []
        for val, label, desc, emoji in CATEGORY_DROPDOWN_OPTIONS:
            opts.append(
                discord.SelectOption(
                    label=label[:100],
                    value=val,
                    description=desc[:100],
                    emoji=emoji,
                    default=(val == current_cat),
                )
            )
        return opts

    def refresh_options(self):
        self.options = self._build_options(self.parent_view.category)

    async def callback(self, interaction: discord.Interaction):
        self.parent_view.category = self.values[0]
        self.parent_view.search_kw = ""
        self.parent_view.page = 0
        self.refresh_options()
        self.parent_view.update_buttons()
        embed = build_help_embed(
            self.parent_view.category,
            self.parent_view.search_kw,
            self.parent_view.page,
            self.parent_view.perm_filter,
        )
        await core.safe_edit_response(interaction, embed=embed, view=self.parent_view)


def _parse_settings_path_to_tab_page(settings_path: str) -> tuple[str, int]:
    """COMMAND_CATALOG의 settings_path(예: '👤 개인 4p > ...')를 (/설정 카테고리, 0-based 페이지)로 변환합니다."""
    raw = str(settings_path or "").strip()
    if not raw or raw.startswith("🏠") or "/설정 홈" in raw:
        return "home", 0
    prefix_head = raw.split(">", 1)[0]
    cat_map = [
        ("🌐 일반", "general"),
        ("⚙️ 고급", "advanced"),
        ("🎮 미니게임", "minigame"),
        ("👤 개인", "personal"),
        ("일반", "general"),
        ("고급", "advanced"),
        ("미니게임", "minigame"),
        ("개인", "personal"),
    ]
    matched_cat = "home"
    for ko_kw, cat_val in cat_map:
        if ko_kw in prefix_head:
            matched_cat = cat_val
            break
    if matched_cat == "home":
        return "home", 0
    pages = re.findall(r"(\d+)\s*p", prefix_head, flags=re.IGNORECASE)
    page_idx = max(0, int(pages[-1]) - 1) if pages else 0
    return matched_cat, page_idx


class HelpPageQuickOpenSelect(discord.ui.Select):
    """현재 도움말 페이지에 표시된 항목의 /설정 위치로 1클릭 점프하는 드롭다운"""

    def __init__(self, parent_view: "HelpCategoryView", page_items: list[dict]):
        self.parent_view = parent_view
        self._items = page_items[:25]
        opts: list[discord.SelectOption] = []
        for idx, it in enumerate(self._items):
            nm = str(it.get("name") or "기능").lstrip("/")
            spath = str(it.get("settings_path") or "/설정 홈").replace("`", "")
            opts.append(
                discord.SelectOption(
                    label=f"{nm} — 바로 열기"[:95],
                    value=str(idx),
                    description=f"📍 {spath}"[:95],
                    emoji="⚡",
                )
            )
        super().__init__(
            placeholder="⚡ /설정으로 바로 열기...",
            min_values=1,
            max_values=1,
            options=opts,
            row=4,
            custom_id="norosi:HelpCategoryView:page_quick_open",
        )

    async def callback(self, interaction: discord.Interaction):
        raw_idx = self.values[0]
        if not raw_idx.isdigit() or not (0 <= int(raw_idx) < len(self._items)):
            await core.safe_defer(interaction)
            return
        item = self._items[int(raw_idx)]
        target_cat, target_page = _parse_settings_path_to_tab_page(item.get("settings_path", ""))
        await core.safe_defer(interaction, ephemeral=True)
        bot_ref = self.parent_view.bot_instance or interaction.client
        data = await asyncio.to_thread(core.load_data)
        from cogs.dashboard import MasterDashboardView
        view = MasterDashboardView(bot_ref, interaction.user, interaction.guild, data, initial_tab=target_cat)
        if target_cat != "home":
            pages = view._pages_cache.get(target_cat, [])
            if pages:
                view.current_page = max(0, min(target_page, len(pages) - 1))
                view.refresh_components()
        msg = await core.send_v2(interaction.followup, embed=view.build_current_embed(), view=view, ephemeral=True, wait=True)
        view.message = msg


class HelpCategoryView(core.SafeView):
    """페이지네이션(◀/▶), 권한별 필터(일반/관리자/봇주인), 키워드 검색, 통합 설정(/설정) 바로가기를 지원하는 도움말 뷰"""
    _v2_overflow_menus = (
        {
            'row': 2,
            'groups': (
                ('🧭 빠른 이동', ('home_summary_btn', 'open_quick_menu_btn')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'home_summary_btn': '도움말 첫 요약 화면으로 돌아갑니다.',
        'open_quick_menu_btn': '통합 /설정 메뉴를 엽니다.',
    }
    _v2_hero_cta = ("search_btn",)
    _v2_collapsible_mode = "accordion"
    def __init__(
        self,
        bot_instance=None,
        category: str = "all",
        search_kw: str = "",
        author=None,
        perm_filter: str = "all",
    ):
        super().__init__(timeout=600)
        self.bot_instance = bot_instance
        self.category = category
        self.search_kw = search_kw
        self.author = author
        self.perm_filter = perm_filter
        self.page = 0
        self.quick_open_select: Optional[HelpPageQuickOpenSelect] = None
        self.category_select = HelpCategorySelect(self)
        self.add_item(self.category_select)
        if self.author is not None and not core.is_bot_owner_id(getattr(self.author, "id", 0)):
            try:
                self.remove_item(self.perm_owner_btn)
            except Exception:
                pass
        self.update_buttons()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.author and interaction.user.id != self.author.id:
            await core.safe_send_response(
                interaction,
                content="❌ 도움말을 호출한 본인만 버튼을 조작할 수 있습니다. (`/도움말` 또는 `/설정`을 입력해 보세요!)",
                ephemeral=True,
            )
            return False
        return True

    def _get_filtered(self):
        return _filter_catalog(
            category=self.category,
            search_kw=self.search_kw,
            perm_filter=self.perm_filter,
        )

    def _get_current_page_items(self) -> list[dict]:
        is_all_home_capable = (self.category == "all" and not self.search_kw.strip() and self.perm_filter == "all")
        if is_all_home_capable and self.page == 0:
            return []
        filtered = self._get_filtered()
        if not filtered:
            return []
        total_pages = max(1, math.ceil(len(filtered) / HELP_PER_PAGE))
        eff_page = (self.page - 1) if (is_all_home_capable and self.page > 0) else self.page
        eff_page = max(0, min(eff_page, total_pages - 1))
        start_i = eff_page * HELP_PER_PAGE
        return filtered[start_i : start_i + HELP_PER_PAGE]

    def _total_pages(self) -> int:
        filtered = self._get_filtered()
        return max(1, math.ceil(len(filtered) / HELP_PER_PAGE))

    def _max_page(self) -> int:
        if self.category == "all" and not self.search_kw.strip() and self.perm_filter == "all":
            return math.ceil(len(COMMAND_CATALOG) / HELP_PER_PAGE)
        return max(0, math.ceil(len(self._get_filtered()) / HELP_PER_PAGE) - 1)

    def _restore_from_message(self, interaction: discord.Interaction):
        """봇 재시작 후 메시지 컴포넌트(카테고리·권한 필터·페이지 표시)에서 상태를 복원합니다."""
        msg = getattr(interaction, "message", None)
        if not msg:
            return
        perm_map = {
            self.perm_all_btn.label: "all",
            self.perm_user_btn.label: "user",
            self.perm_admin_btn.label: "admin",
            self.perm_owner_btn.label: "owner",
            "👥 전체": "all",
            "👤 일반": "user",
            "🛡️ 관리자": "admin",
            "👑 봇주인": "owner",
        }
        indicator = ""
        try:
            for row in msg.components:
                for comp in getattr(row, "children", []) or []:
                    opts = getattr(comp, "options", None)
                    if opts:
                        for o in opts:
                            if getattr(o, "default", False) and o.value in {opt.value for opt in self.category_select.options}:
                                self.category = o.value
                    label = getattr(comp, "label", None) or ""
                    if label in perm_map and getattr(comp, "style", None) == discord.ButtonStyle.primary:
                        self.perm_filter = perm_map[label]
                    if (
                        label.startswith("🏠 ")
                        or label.startswith("📄 ")
                        or label.startswith("홈 ")
                        or re.match(r"^\d+\s*/\s*\d+$", label.strip())
                    ):
                        indicator = label
        except Exception:
            return
        embeds = getattr(msg, "embeds", None) or []
        if embeds and getattr(embeds[0], "description", None):
            desc = embeds[0].description
            m_kw = re.search(r"🔍\s*`([^`]+)`", desc) or re.search(r"검색어:\s*`([^`]+)`", desc)
            if m_kw and m_kw.group(1) != "없음":
                self.search_kw = m_kw.group(1)
        is_all_home_capable = (self.category == "all" and not self.search_kw.strip() and self.perm_filter == "all")
        m = re.search(r"(\d+)\s*/\s*\d+", indicator)
        if indicator.startswith(("🏠", "홈")):
            self.page = 0
        elif m:
            n = int(m.group(1))
            self.page = n if is_all_home_capable else max(0, n - 1)
        self.page = max(0, min(self.page, self._max_page()))
        try:
            self.category_select.refresh_options()
        except Exception:
            pass
        self.update_buttons()

    def update_buttons(self):
        max_p = self._max_page()
        total_p = self._total_pages()
        is_all_home_capable = (self.category == "all" and not self.search_kw.strip() and self.perm_filter == "all")

        # 권한 필터 버튼 하이라이트
        self.perm_all_btn.style = discord.ButtonStyle.primary if self.perm_filter == "all" else discord.ButtonStyle.secondary
        self.perm_user_btn.style = discord.ButtonStyle.primary if self.perm_filter == "user" else discord.ButtonStyle.secondary
        self.perm_admin_btn.style = discord.ButtonStyle.primary if self.perm_filter == "admin" else discord.ButtonStyle.secondary
        self.perm_owner_btn.style = discord.ButtonStyle.primary if self.perm_filter == "owner" else discord.ButtonStyle.secondary
        self.search_btn.style = discord.ButtonStyle.primary if self.search_kw.strip() else discord.ButtonStyle.secondary

        if is_all_home_capable:
            if self.page == 0:
                self.prev_page_btn.disabled = True
                self.next_page_btn.disabled = False
                self.page_indicator_btn.label = f"홈 {total_p}p"
            else:
                self.prev_page_btn.disabled = False
                self.next_page_btn.disabled = (self.page >= max_p)
                self.page_indicator_btn.label = f"{self.page}/{total_p}"
        else:
            self.prev_page_btn.disabled = (self.page <= 0)
            self.next_page_btn.disabled = (self.page >= max_p)
            self.page_indicator_btn.label = f"{self.page + 1}/{total_p}"

        # Row 3: 슬라이딩 페이지 번호 바로 이동 버튼 (최대 5개)
        core.sync_page_number_buttons(
            self,
            current_page=self.page,
            total_pages=total_p,
            row=3,
            on_select=self._on_page_num_selected,
            zero_indexed=(not is_all_home_capable),
            max_buttons=5,
            active_style=discord.ButtonStyle.primary,
            custom_id_prefix="norosi:Help:p",
        )

        # Row 4: 현재 페이지 항목 /설정 해당 페이지로 1클릭 바로 열기 드롭다운
        if self.quick_open_select is not None:
            try:
                self.remove_item(self.quick_open_select)
            except Exception:
                pass
            self.quick_open_select = None
        page_items = self._get_current_page_items()
        if page_items:
            self.quick_open_select = HelpPageQuickOpenSelect(self, page_items)
            self.add_item(self.quick_open_select)

    async def _on_page_num_selected(self, interaction: discord.Interaction, target_page: int):
        self.page = target_page
        self.update_buttons()
        embed = build_help_embed(self.category, self.search_kw, self.page, self.perm_filter)
        await core.safe_edit_response(interaction, embed=embed, view=self)

    # Row 1: 권한 등급별 원클릭 필터 + 키워드 검색 모달
    @discord.ui.button(label="전체", style=discord.ButtonStyle.primary, row=1)
    async def perm_all_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.perm_filter = "all"
        self.page = 0 if (self.category != "all" or self.search_kw.strip()) else 1
        self.update_buttons()
        embed = build_help_embed(self.category, self.search_kw, self.page, self.perm_filter)
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="일반", style=discord.ButtonStyle.secondary, row=1)
    async def perm_user_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.perm_filter = "user"
        self.page = 0
        self.update_buttons()
        embed = build_help_embed(self.category, self.search_kw, self.page, self.perm_filter)
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="관리자", style=discord.ButtonStyle.secondary, row=1)
    async def perm_admin_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.perm_filter = "admin"
        self.page = 0
        self.update_buttons()
        embed = build_help_embed(self.category, self.search_kw, self.page, self.perm_filter)
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="봇주인", style=discord.ButtonStyle.secondary, row=1)
    async def perm_owner_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.perm_filter = "owner"
        self.page = 0
        self.update_buttons()
        embed = build_help_embed(self.category, self.search_kw, self.page, self.perm_filter)
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="검색", style=discord.ButtonStyle.secondary, row=1)
    async def search_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, HelpSearchModal(self))

    # Row 2: 페이지네이션 & 통합 설정(/설정) 바로가기
    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary, row=2)
    async def prev_page_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = max(0, self.page - 1)
        self.update_buttons()
        embed = build_help_embed(self.category, self.search_kw, self.page, self.perm_filter)
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="1/1", style=discord.ButtonStyle.secondary, disabled=True, row=2)
    async def page_indicator_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)

    @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary, row=2)
    async def next_page_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        max_p = self._max_page()
        self.page = min(max_p, self.page + 1)
        self.update_buttons()
        embed = build_help_embed(self.category, self.search_kw, self.page, self.perm_filter)
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="처음으로", style=discord.ButtonStyle.primary, row=2)
    async def home_summary_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.category = "all"
        self.search_kw = ""
        self.perm_filter = "all"
        self.page = 0
        self.category_select.refresh_options()
        self.update_buttons()
        embed = build_help_embed("all", "", 0, "all")
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="설정메뉴", style=discord.ButtonStyle.success, row=2)
    async def open_quick_menu_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        bot_ref = self.bot_instance or interaction.client
        data = await asyncio.to_thread(core.load_data)
        from cogs.dashboard import MasterDashboardView
        view = MasterDashboardView(bot_ref, interaction.user, interaction.guild, data)
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, ephemeral=True, wait=True)
        view.message = msg


class HelpCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def _ac_help_search(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> List[app_commands.Choice[str]]:
        kw = (current or "").strip()
        items = _filter_catalog(category="all", search_kw=kw) if kw else COMMAND_CATALOG[:25]
        choices: List[app_commands.Choice[str]] = []
        seen_vals: set[str] = set()
        for c in items:
            val = str(c.get("name") or "").strip()[:100]
            if not val or val in seen_vals:
                continue
            badge = PERM_SHORT_BADGE.get(c.get("perm", "user"), "[👤일반]")
            desc = str(c.get("desc") or "").strip().replace("\n", " ")[:45]
            label = f"{badge} {val} — {desc}"[:100] if desc else f"{badge} {val}"[:100]
            choices.append(app_commands.Choice(name=label, value=val))
            seen_vals.add(val)
            if len(choices) >= 25:
                break
        return choices[:25]

    @core.user_installable_command
    @app_commands.command(
        name="도움말",
        description="📖 norosi 기능 및 /설정 카테고리·권한별 도움말",
    )
    @app_commands.rename(category="카테고리", search="검색")
    @app_commands.describe(
        category="열람할 카테고리 선택",
        search="검색할 기능 이름 또는 키워드",
    )
    @app_commands.choices(
        category=[
            app_commands.Choice(name="🌟 전체 요약 (홈)", value="all"),
            app_commands.Choice(name="⚙️ 통합 설정 & 서버 관리", value="admin"),
            app_commands.Choice(name="🎮 출석 & 프로세카 가챠", value="cards"),
            app_commands.Choice(name="🌠 원신 기원 & 도감 & 상점", value="genshin"),
            app_commands.Choice(name="🚄 스타레일 워프 & 도감 & 상점", value="hsr"),
            app_commands.Choice(name="🎣 낚시 & 대회", value="fishing"),
            app_commands.Choice(name="💳 경제 & 프로필카드 & 칭호", value="economy"),
            app_commands.Choice(name="🌾 농장 & 공동농장 & 펫 & 요리", value="life"),
            app_commands.Choice(name="👶 타인의 삶", value="other_life"),
            app_commands.Choice(name="🎫 티켓 & 임시음성방 & 보안", value="tickets"),
            app_commands.Choice(name="📅 D-Day & 생일 & 스터디", value="dday"),
            app_commands.Choice(name="🎲 미니게임 & 파티 모집 & 날씨", value="games"),
            app_commands.Choice(name="📊 통계 & 건의 & 봇상태", value="stats"),
            app_commands.Choice(name="🎵 음악 & 플레이리스트", value="music"),
        ]
    )
    @app_commands.autocomplete(search=_ac_help_search)
    async def help_cmd(
        self,
        interaction: discord.Interaction,
        category: Optional[app_commands.Choice[str]] = None,
        search: Optional[str] = "",
    ):
        await core.safe_defer(interaction, ephemeral=True)
        cat_val = category.value if category else "all"
        embed = build_help_embed(category=cat_val, search_kw=search or "", page=0, perm_filter="all")
        view = HelpCategoryView(
            bot_instance=self.bot,
            category=cat_val,
            search_kw=search or "",
            author=interaction.user,
            perm_filter="all",
        )
        msg = await core.send_v2(interaction.followup, embed=embed, view=view, ephemeral=True, wait=True)
        view.message = msg

async def setup(bot: commands.Bot):
    bot.remove_command("help")
    await bot.add_cog(HelpCog(bot))
