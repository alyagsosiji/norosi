#!/usr/bin/env bash
# ==============================================================================
# norosi 디스코드 봇 - Google Cloud Platform (GCP e2-micro) 원클릭 자동 배포 스크립트
# OS 지원: Ubuntu 22.04 LTS / Ubuntu 24.04 LTS (x86_64)
# ==============================================================================

set -e

echo "🚀 [1/6] norosi 디스코드 봇 GCP 무료 인스턴스 자동 설정을 시작합니다..."

CURRENT_USER=$(whoami)
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "📂 설치 경로: $APP_DIR"
echo "👤 실행 유저: $CURRENT_USER"

# ------------------------------------------------------------------------------
# 1. 2GB 스왑(Swap) 메모리 설정 (컨테이너 환경에서는 자동 건너뜀)
# ------------------------------------------------------------------------------
echo "🧠 [2/6] 가상 스왑(Swap) 메모리를 점검합니다..."
if [ ! -f /swapfile ] && [ -d /run/systemd/system ]; then
    if (sudo fallocate -l 2G /swapfile || sudo dd if=/dev/zero of=/swapfile bs=1M count=2048) 2>/dev/null; then
        sudo chmod 600 /swapfile
        sudo mkswap /swapfile 2>/dev/null && sudo swapon /swapfile 2>/dev/null || true
        grep -q '^/swapfile ' /etc/fstab 2>/dev/null || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
        echo "✅ 2GB 스왑 메모리 생성 및 활성화 완료!"
    else
        echo "ℹ️ 컨테이너 환경이므로 스왑 생성을 건너뜁니다."
    fi
else
    echo "ℹ️ 스왑 설정을 건너뜁니다."
fi

# ------------------------------------------------------------------------------
# 2. 필수 시스템 패키지 설치
# ------------------------------------------------------------------------------
echo "📦 [3/6] 필수 시스템 패키지(Python3, venv, pip, git, ffmpeg)를 설치합니다..."
sudo apt update -y || true
sudo apt install -y python3 python3-pip python3-venv git curl ffmpeg fonts-nanum || true

# ------------------------------------------------------------------------------
# 3. Python 가상환경(venv) 구성 및 패키지 설치
# ------------------------------------------------------------------------------
echo "🐍 [4/6] Python 가상환경을 구축하고 requirements.txt를 설치합니다..."
cd "$APP_DIR"

if [ ! -d "venv" ] && [ ! -d ".venv" ]; then
    python3 -m venv venv
fi

if [ -d ".venv" ]; then
    VENV_PY="$APP_DIR/.venv/bin/python3"
    source .venv/bin/activate
else
    VENV_PY="$APP_DIR/venv/bin/python3"
    source venv/bin/activate
fi
pip install --upgrade pip
pip install -r requirements.txt
pip install -U yt-dlp --quiet || true

# ------------------------------------------------------------------------------
# 4. .env 환경설정 파일 확인
# ------------------------------------------------------------------------------
echo "🔑 [5/6] 환경 변수(.env) 파일을 점검합니다..."
if [ ! -f "$APP_DIR/.env" ]; then
    if [ -f "$APP_DIR/.env.example" ]; then
        cp "$APP_DIR/.env.example" "$APP_DIR/.env"
        chmod 600 "$APP_DIR/.env" || true
        echo "⚠️  새로운 .env 파일이 생성되었습니다! (경로: $APP_DIR/.env)"
        echo "👉 나중에 'nano $APP_DIR/.env' 명령어로 디스코드 봇 토큰을 꼭 입력해주세요."
    elif [ -f "$APP_DIR/deploy/.env.example" ]; then
        cp "$APP_DIR/deploy/.env.example" "$APP_DIR/.env"
        chmod 600 "$APP_DIR/.env" || true
        echo "⚠️  새로운 .env 파일이 생성되었습니다! (경로: $APP_DIR/.env)"
        echo "👉 나중에 'nano $APP_DIR/.env' 명령어로 디스코드 봇 토큰을 꼭 입력해주세요."
    elif [ -f "$APP_DIR/deploy/.env.example.txt" ]; then
        cp "$APP_DIR/deploy/.env.example.txt" "$APP_DIR/.env"
        chmod 600 "$APP_DIR/.env" || true
        echo "⚠️  새로운 .env 파일이 생성되었습니다! (경로: $APP_DIR/.env)"
        echo "👉 나중에 'nano $APP_DIR/.env' 명령어로 디스코드 봇 토큰을 꼭 입력해주세요."
    fi
else
    echo "✅ 기존 .env 파일이 확인되었습니다."
fi

# ------------------------------------------------------------------------------
# 5. 24시간 무중단 백그라운드 서비스/데몬 등록
# ------------------------------------------------------------------------------
echo "⚙️ [6/6] 24/7 상시 가동 서비스를 시작합니다..."

if [ -d /run/systemd/system ]; then
    SERVICE_FILE="/etc/systemd/system/norosi.service"
    sudo bash -c "cat > $SERVICE_FILE" <<EOF
[Unit]
Description=norosi Discord Bot (24/7 Service)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$CURRENT_USER
WorkingDirectory=$APP_DIR
EnvironmentFile=-$APP_DIR/.env
UMask=0077
ExecStart=$VENV_PY -u $APP_DIR/bot.py
Restart=always
RestartSec=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF
    sudo systemctl daemon-reload
    sudo systemctl enable norosi.service
    if grep -qE '^DISCORD_TOKEN=.+' "$APP_DIR/.env" 2>/dev/null && ! grep -qE '^DISCORD_TOKEN=(여기에_|your_|CHANGE_ME|""|\x27\x27|$)' "$APP_DIR/.env" 2>/dev/null; then
        sudo systemctl restart norosi.service
        echo "✅ systemd 서비스 등록 및 자동 시작 완료!"
    else
        echo "ℹ️ .env에 유효한 DISCORD_TOKEN이 아직 설정되지 않아 서비스 자동 시작을 보류했습니다."
        echo "👉 'nano $APP_DIR/.env'로 토큰을 입력한 뒤 'sudo systemctl start norosi.service'를 실행하세요."
    fi
else
    bash "$APP_DIR/deploy/update_bot.sh"
fi

echo ""
echo "=============================================================================="
echo "🎉 norosi 디스코드 봇 24/7 백그라운드 설정이 완료되었습니다!"
echo "=============================================================================="
echo "📌 유용한 관리 명령어:"
echo "  • 원클릭 업데이트 및 재시작: bash deploy/update_bot.sh"
echo "  • 실시간 로그 보기         : tail -f $APP_DIR/bot.log"
echo "  • 환경변수 수정            : nano $APP_DIR/.env"
echo "=============================================================================="

