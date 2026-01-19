#!/usr/bin/env python3
"""
PC Monitor Server for Render
Telegram Bot + WOL + 상태 모니터링
"""

import os
import json
import time
import sqlite3
import threading
import logging
import socket
from datetime import datetime
from flask import Flask, request, jsonify
import requests

# ============================================
# 환경변수에서 설정 읽기
# ============================================
BOT_TOKEN = os.environ.get('BOT_TOKEN', '')
CHAT_ID = os.environ.get('CHAT_ID', '')
PC_MAC_ADDRESS = os.environ.get('PC_MAC_ADDRESS', '00:00:00:00:00:00')
ROUTER_PUBLIC_IP = os.environ.get('ROUTER_PUBLIC_IP', '')
WOL_PORT = int(os.environ.get('WOL_PORT', '9'))

HEARTBEAT_TIMEOUT = 120  # 2분
CHECK_INTERVAL = 30  # 30초

# ============================================
# Flask 앱
# ============================================
app = Flask(__name__)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s'
)
logger = logging.getLogger(__name__)

# ============================================
# 데이터베이스 (SQLite)
# ============================================
DB_PATH = '/tmp/pc_monitor.db'

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS pc_status (
            id INTEGER PRIMARY KEY,
            last_heartbeat TEXT,
            is_online INTEGER DEFAULT 0,
            cpu_usage REAL,
            memory_usage TEXT,
            ip_address TEXT
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS commands (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            command TEXT,
            created_at TEXT,
            executed INTEGER DEFAULT 0
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event TEXT,
            timestamp TEXT
        )
    ''')
    c.execute('SELECT COUNT(*) FROM pc_status')
    if c.fetchone()[0] == 0:
        c.execute('INSERT INTO pc_status (id, is_online) VALUES (1, 0)')
    conn.commit()
    conn.close()

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

# ============================================
# Telegram 함수
# ============================================
def send_telegram(text, parse_mode='Markdown'):
    if not BOT_TOKEN or not CHAT_ID:
        logger.warning("BOT_TOKEN 또는 CHAT_ID가 설정되지 않음")
        return None
    try:
        url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
        payload = {
            'chat_id': CHAT_ID,
            'text': text,
            'parse_mode': parse_mode
        }
        response = requests.post(url, json=payload, timeout=10)
        return response.json()
    except Exception as e:
        logger.error(f"텔레그램 전송 실패: {e}")
        return None

def log_event(event):
    conn = get_db()
    c = conn.cursor()
    c.execute('INSERT INTO logs (event, timestamp) VALUES (?, ?)',
              (event, datetime.now().isoformat()))
    conn.commit()
    conn.close()
    logger.info(event)

# ============================================
# WOL 함수
# ============================================
def send_wol(mac_address, ip_address="255.255.255.255", port=9):
    try:
        mac = mac_address.replace(':', '').replace('-', '').upper()
        if len(mac) != 12:
            raise ValueError("잘못된 MAC 주소")
        
        mac_bytes = bytes.fromhex(mac)
        magic_packet = b'\xff' * 6 + mac_bytes * 16
        
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(magic_packet, (ip_address, port))
        sock.close()
        
        logger.info(f"WOL 전송: {mac_address} -> {ip_address}:{port}")
        return True
    except Exception as e:
        logger.error(f"WOL 실패: {e}")
        raise

# ============================================
# API 엔드포인트
# ============================================
@app.route('/')
def home():
    return jsonify({
        'status': 'ok',
        'service': 'PC Monitor Server',
        'timestamp': datetime.now().isoformat()
    })

@app.route('/health')
def health():
    return jsonify({'status': 'ok'})

@app.route('/heartbeat', methods=['POST'])
def heartbeat():
    try:
        data = request.json or {}
        
        conn = get_db()
        c = conn.cursor()
        
        c.execute('SELECT is_online FROM pc_status WHERE id = 1')
        row = c.fetchone()
        was_online = row['is_online'] if row else 0
        
        c.execute('''
            UPDATE pc_status SET
                last_heartbeat = ?,
                is_online = 1,
                cpu_usage = ?,
                memory_usage = ?,
                ip_address = ?
            WHERE id = 1
        ''', (
            datetime.now().isoformat(),
            data.get('cpu', 0),
            data.get('memory', ''),
            data.get('ip', request.remote_addr)
        ))
        conn.commit()
        
        if not was_online:
            send_telegram("🟢 *PC가 켜졌습니다!*")
            log_event("PC 온라인")
        
        # 대기 중인 명령 확인
        c.execute('SELECT id, command FROM commands WHERE executed = 0 ORDER BY id LIMIT 1')
        cmd = c.fetchone()
        
        response = {'status': 'ok', 'command': None}
        
        if cmd:
            response['command'] = cmd['command']
            c.execute('UPDATE commands SET executed = 1 WHERE id = ?', (cmd['id'],))
            conn.commit()
            log_event(f"명령 전달: {cmd['command']}")
        
        conn.close()
        return jsonify(response)
        
    except Exception as e:
        logger.error(f"Heartbeat 오류: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/shutdown-complete', methods=['POST'])
def shutdown_complete():
    send_telegram("🔴 *PC가 종료됩니다.*")
    log_event("PC 종료 알림")
    
    conn = get_db()
    c = conn.cursor()
    c.execute('UPDATE pc_status SET is_online = 0 WHERE id = 1')
    conn.commit()
    conn.close()
    
    return jsonify({'status': 'ok'})

# ============================================
# Telegram 명령어 처리
# ============================================
def handle_command(command):
    if command in ['/status', '/s']:
        conn = get_db()
        c = conn.cursor()
        c.execute('SELECT * FROM pc_status WHERE id = 1')
        row = c.fetchone()
        conn.close()
        
        if row and row['is_online']:
            last_hb = datetime.fromisoformat(row['last_heartbeat'])
            elapsed = datetime.now() - last_hb
            elapsed_str = f"{int(elapsed.total_seconds())}초 전"
            
            cpu = row['cpu_usage'] or 0
            memory = row['memory_usage'] or '알 수 없음'
            ip = row['ip_address'] or '알 수 없음'
            
            msg = f"""🟢 *PC 온라인*

⏰ 마지막 응답: {elapsed_str}
💻 CPU: {cpu:.1f}%
🧠 메모리: {memory}
🌐 IP: {ip}"""
        else:
            msg = "🔴 *PC 오프라인*"
            if row and row['last_heartbeat']:
                last_hb = datetime.fromisoformat(row['last_heartbeat'])
                msg += f"\n\n마지막 온라인: {last_hb.strftime('%Y-%m-%d %H:%M:%S')}"
        
        send_telegram(msg)
    
    elif command in ['/shutdown', '/off']:
        conn = get_db()
        c = conn.cursor()
        c.execute('SELECT is_online FROM pc_status WHERE id = 1')
        row = c.fetchone()
        
        if row and row['is_online']:
            c.execute('INSERT INTO commands (command, created_at) VALUES (?, ?)',
                      ('shutdown', datetime.now().isoformat()))
            conn.commit()
            send_telegram("⚠️ *종료 명령 전송됨*\n\nPC가 곧 종료됩니다.")
            log_event("종료 명령 등록")
        else:
            send_telegram("⚠️ PC가 이미 오프라인입니다.")
        
        conn.close()
    
    elif command in ['/wol', '/wake', '/on']:
        try:
            send_wol(PC_MAC_ADDRESS, "255.255.255.255", WOL_PORT)
            
            if ROUTER_PUBLIC_IP:
                send_wol(PC_MAC_ADDRESS, ROUTER_PUBLIC_IP, WOL_PORT)
                msg = f"""📤 *WOL 패킷 전송 완료*

MAC: `{PC_MAC_ADDRESS}`
대상: `{ROUTER_PUBLIC_IP}:{WOL_PORT}`

PC가 켜지는 데 30초~1분 걸릴 수 있습니다.

💡 작동하지 않으면 ipTIME 앱 WOL 사용"""
            else:
                msg = f"""📤 *WOL 패킷 전송*

MAC: `{PC_MAC_ADDRESS}`

⚠️ 서버와 PC가 다른 네트워크라 WOL이 작동하지 않을 수 있습니다.

💡 *대안:* ipTIME 앱의 원격 WOL 기능 사용"""
            
            send_telegram(msg)
            log_event(f"WOL 전송: {PC_MAC_ADDRESS}")
            
        except Exception as e:
            send_telegram(f"❌ WOL 실패: {e}")
    
    elif command in ['/restart', '/reboot']:
        conn = get_db()
        c = conn.cursor()
        c.execute('SELECT is_online FROM pc_status WHERE id = 1')
        row = c.fetchone()
        
        if row and row['is_online']:
            c.execute('INSERT INTO commands (command, created_at) VALUES (?, ?)',
                      ('restart', datetime.now().isoformat()))
            conn.commit()
            send_telegram("🔄 *재시작 명령 전송됨*")
            log_event("재시작 명령 등록")
        else:
            send_telegram("⚠️ PC가 오프라인입니다.")
        
        conn.close()
    
    elif command == '/log':
        conn = get_db()
        c = conn.cursor()
        c.execute('SELECT event, timestamp FROM logs ORDER BY id DESC LIMIT 10')
        rows = c.fetchall()
        conn.close()
        
        if rows:
            msg = "📋 *최근 이벤트*\n\n"
            for row in rows:
                ts = datetime.fromisoformat(row['timestamp']).strftime('%m/%d %H:%M')
                msg += f"• `{ts}` {row['event']}\n"
        else:
            msg = "로그가 없습니다."
        
        send_telegram(msg)
    
    elif command in ['/help', '/h', '/start']:
        msg = """🤖 *PC Monitor 명령어*

📊 *상태 확인*
`/status` `/s` - PC 상태 확인

⚡ *전원 제어*
`/wol` `/wake` `/on` - PC 켜기
`/shutdown` `/off` - PC 끄기
`/restart` `/reboot` - PC 재시작

📋 *기타*
`/log` - 최근 이벤트
`/help` - 도움말"""
        send_telegram(msg)
    
    else:
        send_telegram("❓ 알 수 없는 명령어\n`/help` 로 확인하세요.")

# ============================================
# 백그라운드 작업
# ============================================
def check_offline():
    while True:
        try:
            conn = get_db()
            c = conn.cursor()
            c.execute('SELECT is_online, last_heartbeat FROM pc_status WHERE id = 1')
            row = c.fetchone()
            
            if row and row['is_online'] and row['last_heartbeat']:
                last_hb = datetime.fromisoformat(row['last_heartbeat'])
                elapsed = (datetime.now() - last_hb).total_seconds()
                
                if elapsed > HEARTBEAT_TIMEOUT:
                    c.execute('UPDATE pc_status SET is_online = 0 WHERE id = 1')
                    conn.commit()
                    send_telegram(f"🔴 *PC 오프라인 감지*\n\n{int(elapsed)}초간 응답 없음")
                    log_event("PC 오프라인 (타임아웃)")
            
            conn.close()
        except Exception as e:
            logger.error(f"오프라인 체크 오류: {e}")
        
        time.sleep(CHECK_INTERVAL)

def poll_telegram():
    if not BOT_TOKEN or not CHAT_ID:
        logger.warning("Telegram 설정 없음 - polling 건너뜀")
        return
    
    last_update_id = 0
    logger.info("Telegram Polling 시작")
    
    while True:
        try:
            url = f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates"
            params = {
                'offset': last_update_id + 1,
                'timeout': 30,
                'allowed_updates': ['message']
            }
            
            response = requests.get(url, params=params, timeout=35)
            data = response.json()
            
            if data.get('ok'):
                for update in data.get('result', []):
                    last_update_id = update['update_id']
                    
                    if 'message' in update:
                        message = update['message']
                        chat_id = str(message.get('chat', {}).get('id', ''))
                        text = message.get('text', '').strip()
                        
                        if chat_id != CHAT_ID:
                            continue
                        
                        if text.startswith('/'):
                            cmd = text.split()[0].lower()
                            handle_command(cmd)
                            
        except requests.exceptions.Timeout:
            continue
        except Exception as e:
            logger.error(f"Polling 오류: {e}")
            time.sleep(5)

# ============================================
# 메인
# ============================================
init_db()

# 백그라운드 스레드
offline_thread = threading.Thread(target=check_offline, daemon=True)
offline_thread.start()

telegram_thread = threading.Thread(target=poll_telegram, daemon=True)
telegram_thread.start()

if __name__ == '__main__':
    logger.info("PC Monitor 서버 시작")
    if BOT_TOKEN and CHAT_ID:
        send_telegram("🚀 *PC Monitor 서버 시작*\n\n`/help` 로 명령어 확인")
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 5000)))
