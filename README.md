# PC Monitor Server

Telegram을 통한 PC 상태 모니터링 및 원격 제어 서버

## 기능

- 📊 PC 상태 실시간 모니터링
- 🔔 PC 꺼짐 알림 (2분 타임아웃)
- ⚡ 원격 종료/재시작
- 🌐 WOL (Wake on LAN)

## Telegram 명령어

| 명령어 | 설명 |
|--------|------|
| `/status` | PC 상태 확인 |
| `/wol` | PC 켜기 |
| `/shutdown` | PC 끄기 |
| `/restart` | PC 재시작 |
| `/log` | 이벤트 로그 |
| `/help` | 도움말 |

## 환경변수

| 변수 | 설명 |
|------|------|
| `BOT_TOKEN` | Telegram 봇 토큰 |
| `CHAT_ID` | Telegram Chat ID |
| `PC_MAC_ADDRESS` | PC MAC 주소 |
| `ROUTER_PUBLIC_IP` | 공유기 공인 IP (선택) |
