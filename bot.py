#!/usr/bin/env python3
"""
WireGuard Telegram Bot
Простой и надежный бот для управления WireGuard VPN сервером
"""

import os
import sys
import json
import time
import pickle
import signal
import logging
import requests
import qrcode
import io
import subprocess
import re
from pathlib import Path
from dotenv import load_dotenv

# Загрузка переменных окружения
load_dotenv()

# Настройка логирования
log_level = os.getenv('LOG_LEVEL', 'INFO').upper()
logging.basicConfig(
    level=getattr(logging, log_level),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler('/var/log/wg-bot.log', mode='a')
    ]
)
logger = logging.getLogger(__name__)

# Конфигурация из переменных окружения
BOT_TOKEN = os.getenv('BOT_TOKEN')
PASSWORD = os.getenv('BOT_PASSWORD')
SERVER_IP = os.getenv('SERVER_IP')
SERVER_PORT = os.getenv('SERVER_PORT', '51821')
WIREGUARD_DIR = os.getenv('WIREGUARD_DIR', '/etc/wireguard')
INTERFACE_NAME = os.getenv('INTERFACE_NAME', 'wg1')
NETWORK_CIDR = os.getenv('NETWORK_CIDR', '10.10.77.0/24')
CLIENT_DNS = os.getenv('CLIENT_DNS', '8.8.8.8,1.1.1.1')
CLIENT_MTU = int(os.getenv('CLIENT_MTU', '1280'))
KEEPALIVE_INTERVAL = int(os.getenv('KEEPALIVE_INTERVAL', '25'))
MAX_PASSWORD_ATTEMPTS = int(os.getenv('MAX_PASSWORD_ATTEMPTS', '10'))

# Пути к файлам данных
AUTH_FILE = os.path.join(WIREGUARD_DIR, "authorized_users.pkl")
ATTEMPTS_FILE = os.path.join(WIREGUARD_DIR, "password_attempts.pkl")

# Глобальные переменные
password_attempts = {}
authorized_users = set()

def validate_config():
    """Проверить обязательные переменные окружения"""
    required_vars = {
        'BOT_TOKEN': BOT_TOKEN,
        'BOT_PASSWORD': PASSWORD,
        'SERVER_IP': SERVER_IP
    }
    
    missing_vars = [var for var, value in required_vars.items() if not value]
    
    if missing_vars:
        logger.error(f"Missing required environment variables: {', '.join(missing_vars)}")
        logger.error("Please check your .env file")
        sys.exit(1)
    
    # Создать директории если их нет
    os.makedirs(WIREGUARD_DIR, exist_ok=True)
    os.makedirs('/var/log', exist_ok=True)
    
    logger.info("Configuration validated successfully")

def load_data():
    """Загрузить данные из файлов"""
    global password_attempts, authorized_users
    
    try:
        if os.path.exists(AUTH_FILE):
            with open(AUTH_FILE, 'rb') as f:
                authorized_users = pickle.load(f)
                logger.info(f"Loaded {len(authorized_users)} authorized users")
        else:
            authorized_users = set()
            logger.info("No authorized users file found, starting fresh")
    except Exception as e:
        logger.error(f"Error loading authorized users: {e}")
        authorized_users = set()
    
    try:
        if os.path.exists(ATTEMPTS_FILE):
            with open(ATTEMPTS_FILE, 'rb') as f:
                password_attempts = pickle.load(f)
                logger.info(f"Loaded password attempts for {len(password_attempts)} users")
        else:
            password_attempts = {}
            logger.info("No password attempts file found, starting fresh")
    except Exception as e:
        logger.error(f"Error loading password attempts: {e}")
        password_attempts = {}

def save_data():
    """Сохранить данные в файлы"""
    try:
        with open(AUTH_FILE, 'wb') as f:
            pickle.dump(authorized_users, f)
        with open(ATTEMPTS_FILE, 'wb') as f:
            pickle.dump(password_attempts, f)
        logger.debug("Data saved successfully")
    except Exception as e:
        logger.error(f"Error saving data: {e}")

def send_message(chat_id, text, reply_markup=None):
    """Отправить сообщение в Telegram"""
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    data = {
        'chat_id': chat_id,
        'text': text,
        'parse_mode': 'HTML'
    }
    if reply_markup:
        data['reply_markup'] = json.dumps(reply_markup)
    
    try:
        response = requests.post(url, data=data, timeout=30)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.RequestException as e:
        logger.error(f"Error sending message to {chat_id}: {e}")
        return None

def send_document(chat_id, file_path, caption=""):
    """Отправить документ в Telegram"""
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendDocument"
    
    try:
        with open(file_path, 'rb') as file:
            files = {'document': file}
            data = {'chat_id': chat_id, 'caption': caption}
            
            response = requests.post(url, files=files, data=data, timeout=30)
            response.raise_for_status()
            return response.json()
    except Exception as e:
        logger.error(f"Error sending document to {chat_id}: {e}")
        return None

def send_photo(chat_id, photo_data, caption=""):
    """Отправить фото в Telegram"""
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    
    try:
        files = {'photo': ('qr.png', photo_data, 'image/png')}
        data = {'chat_id': chat_id, 'caption': caption}
        
        response = requests.post(url, files=files, data=data, timeout=30)
        response.raise_for_status()
        return response.json()
    except Exception as e:
        logger.error(f"Error sending photo to {chat_id}: {e}")
        return None

def get_existing_client_ids():
    """Получить список всех существующих ID клиентов из серверной конфигурации"""
    client_ids = set()
    server_config = os.path.join(WIREGUARD_DIR, f"{INTERFACE_NAME}.conf")
    
    try:
        with open(server_config, 'r') as f:
            content = f.read()
        
        # Извлекаем IP адреса из AllowedIPs
        network_base = NETWORK_CIDR.split('/')[0].rsplit('.', 1)[0]  # 10.10.77
        
        lines = content.split('\n')
        for line in lines:
            if line.strip().startswith('AllowedIPs') and network_base in line:
                ip_match = re.search(rf'{re.escape(network_base)}\.(\d+)/32', line)
                if ip_match:
                    ip_last_octet = int(ip_match.group(1))
                    if ip_last_octet > 1:  # исключаем серверные адреса
                        client_id = ip_last_octet - 1
                        client_ids.add(client_id)
        
        # Также проверяем файлы конфигураций клиентов
        for file in os.listdir(WIREGUARD_DIR):
            if file.startswith('client') and file.endswith('.conf'):
                match = re.search(r'client(\d+)\.conf', file)
                if match:
                    client_ids.add(int(match.group(1)))
                elif file == 'client.conf':
                    client_ids.add(1)
                    
    except Exception as e:
        logger.error(f"Error getting client IDs: {e}")
    
    return sorted(client_ids)

def get_next_available_id():
    """Получить следующий доступный ID для нового клиента"""
    used_ids = set(get_existing_client_ids())
    
    for i in range(1, 1001):
        if i not in used_ids:
            return i
    
    return None

def create_new_client():
    """Создать нового клиента с уникальным ID"""
    client_id = get_next_available_id()
    
    if client_id is None:
        logger.error("No available client IDs")
        return None
    
    try:
        # Получить публичный ключ сервера
        server_public_key_file = os.path.join(WIREGUARD_DIR, "publickey")
        with open(server_public_key_file, 'r') as f:
            server_public_key = f.read().strip()
    except Exception as e:
        logger.error(f"Error reading server public key: {e}")
        return None
    
    try:
        # Генерировать ключи для клиента
        private_key_file = os.path.join(WIREGUARD_DIR, f"client{client_id}_privatekey")
        public_key_file = os.path.join(WIREGUARD_DIR, f"client{client_id}_publickey")
        
        subprocess.run(['wg', 'genkey'], stdout=open(private_key_file, 'w'), check=True)
        subprocess.run(['wg', 'pubkey'], stdin=open(private_key_file, 'r'), 
                      stdout=open(public_key_file, 'w'), check=True)
        
        with open(private_key_file, 'r') as f:
            client_private_key = f.read().strip()
        with open(public_key_file, 'r') as f:
            client_public_key = f.read().strip()
        
        # IP адрес клиента
        network_base = NETWORK_CIDR.split('/')[0].rsplit('.', 1)[0]
        client_ip = f"{network_base}.{client_id + 1}"
        
        # Создать конфигурацию клиента
        dns_servers = CLIENT_DNS.replace(',', ', ')
        config_content = f"""[Interface]
PrivateKey = {client_private_key}
Address = {client_ip}/32
DNS = {dns_servers}
MTU = {CLIENT_MTU}

[Peer]
PublicKey = {server_public_key}
Endpoint = {SERVER_IP}:{SERVER_PORT}
AllowedIPs = 0.0.0.0/0
PersistentKeepalive = {KEEPALIVE_INTERVAL}"""
        
        client_config_file = os.path.join(WIREGUARD_DIR, f"client{client_id}.conf")
        with open(client_config_file, 'w') as f:
            f.write(config_content)
        
        # Добавить пира в серверную конфигурацию (проверяем что такого IP еще нет)
        server_config = os.path.join(WIREGUARD_DIR, f"{INTERFACE_NAME}.conf")
        peer_ip = f"{client_ip}/32"
        
        with open(server_config, 'r') as f:
            existing_config = f.read()
        
        if peer_ip not in existing_config:
            with open(server_config, 'a') as f:
                f.write(f"\n\n[Peer]\nPublicKey = {client_public_key}\nAllowedIPs = {peer_ip}\n")
            logger.info(f"Added peer {client_id} with IP {peer_ip}")
        else:
            logger.warning(f"IP {peer_ip} already exists in configuration")
        
        # Перезапустить WireGuard
        try:
            subprocess.run(['wg-quick', 'down', INTERFACE_NAME], capture_output=True)
            subprocess.run(['wg-quick', 'up', INTERFACE_NAME], capture_output=True, check=True)
            logger.info(f"WireGuard interface {INTERFACE_NAME} restarted")
        except subprocess.CalledProcessError as e:
            logger.error(f"Error restarting WireGuard: {e}")
        
        logger.info(f"Created new client with ID: {client_id}")
        return client_id
        
    except Exception as e:
        logger.error(f"Error creating client {client_id}: {e}")
        return None

def get_client_config(client_id):
    """Получить содержимое конфигурации клиента"""
    conf_file = os.path.join(WIREGUARD_DIR, f"client{client_id}.conf")
    try:
        with open(conf_file, 'r') as f:
            return f.read()
    except Exception as e:
        logger.error(f"Error reading client config {client_id}: {e}")
        return None

def get_client_info_from_config(client_id):
    """Получить информацию о клиенте из серверной конфигурации"""
    network_base = NETWORK_CIDR.split('/')[0].rsplit('.', 1)[0]
    
    info = {
        'id': client_id,
        'address': f'{network_base}.{client_id + 1}/32',
        'status': 'Неактивен'
    }
    
    # Проверить активность через wg show
    try:
        result = subprocess.run(['wg', 'show'], capture_output=True, text=True)
        if f"{network_base}.{client_id + 1}" in result.stdout:
            info['status'] = 'Подключен'
        else:
            info['status'] = 'Отключен'
    except Exception as e:
        logger.error(f"Error checking client status: {e}")
        info['status'] = 'Неизвестно'
    
    return info

def generate_qr(config_content):
    """Генерировать QR код для конфигурации"""
    try:
        qr = qrcode.QRCode(version=1, box_size=10, border=5)
        qr.add_data(config_content)
        qr.make(fit=True)
        
        img = qr.make_image(fill_color="black", back_color="white")
        img_buffer = io.BytesIO()
        img.save(img_buffer, format='PNG')
        img_buffer.seek(0)
        return img_buffer.getvalue()
    except Exception as e:
        logger.error(f"Error generating QR code: {e}")
        return None

def create_main_keyboard():
    """Создать основную клавиатуру"""
    return {
        'inline_keyboard': [
            [
                {'text': '📱 Получить конфигурацию', 'callback_data': 'get_config'}
            ],
            [
                {'text': '📋 Список всех конфигураций', 'callback_data': 'list_configs'},
                {'text': '📊 Статистика', 'callback_data': 'stats'}
            ]
        ]
    }

def create_config_list_keyboard(page=0, per_page=10):
    """Создать клавиатуру со списком конфигураций"""
    client_ids = get_existing_client_ids()
    total = len(client_ids)
    start = page * per_page
    end = min(start + per_page, total)
    
    keyboard = {'inline_keyboard': []}
    
    # Добавляем кнопки конфигураций для текущей страницы
    for i in range(start, end, 2):  # По 2 кнопки в ряд
        row = []
        for j in range(2):
            if i + j < end:
                client_id = client_ids[i + j]
                info = get_client_info_from_config(client_id)
                status_emoji = "🟢" if info and info['status'] == 'Подключен' else "🔴"
                row.append({
                    'text': f'{status_emoji} Client {client_id}',
                    'callback_data': f'show_config_{client_id}'
                })
        keyboard['inline_keyboard'].append(row)
    
    # Добавляем навигацию если нужно
    nav_row = []
    if page > 0:
        nav_row.append({'text': '⬅️ Назад', 'callback_data': f'list_page_{page-1}'})
    if end < total:
        nav_row.append({'text': 'Вперед ➡️', 'callback_data': f'list_page_{page+1}'})
    
    if nav_row:
        keyboard['inline_keyboard'].append(nav_row)
    
    # Кнопка возврата в главное меню
    keyboard['inline_keyboard'].append([
        {'text': '🏠 Главное меню', 'callback_data': 'main_menu'}
    ])
    
    return keyboard

def create_config_detail_keyboard(client_id):
    """Создать клавиатуру для детального просмотра конфигурации"""
    return {
        'inline_keyboard': [
            [
                {'text': '📄 Создать новую .conf', 'callback_data': f'download_config_{client_id}'},
                {'text': '📱 Новый QR код', 'callback_data': f'show_qr_{client_id}'}
            ],
            [
                {'text': '❌ Удалить пира', 'callback_data': f'delete_config_{client_id}'}
            ],
            [
                {'text': '⬅️ К списку', 'callback_data': 'list_configs'},
                {'text': '🏠 Главное меню', 'callback_data': 'main_menu'}
            ]
        ]
    }

def delete_client_config(client_id):
    """Удалить конфигурацию клиента"""
    try:
        # Удалить файлы клиента
        files_to_delete = [
            os.path.join(WIREGUARD_DIR, f"client{client_id}.conf"),
            os.path.join(WIREGUARD_DIR, f"client{client_id}_privatekey"),
            os.path.join(WIREGUARD_DIR, f"client{client_id}_publickey")
        ]
        
        for file_path in files_to_delete:
            if os.path.exists(file_path):
                os.remove(file_path)
                logger.info(f"Deleted file: {file_path}")
        
        # Удалить пира из серверной конфигурации
        remove_peer_from_server_config(client_id)
        
        # Перезапустить WireGuard
        try:
            subprocess.run(['wg-quick', 'down', INTERFACE_NAME], capture_output=True)
            subprocess.run(['wg-quick', 'up', INTERFACE_NAME], capture_output=True, check=True)
            logger.info(f"WireGuard interface {INTERFACE_NAME} restarted after deletion")
        except subprocess.CalledProcessError as e:
            logger.error(f"Error restarting WireGuard after deletion: {e}")
        
        logger.info(f"Successfully deleted client {client_id}")
        return True
        
    except Exception as e:
        logger.error(f"Error deleting client {client_id}: {e}")
        return False

def remove_peer_from_server_config(client_id):
    """Удалить пира из серверной конфигурации"""
    try:
        server_config = os.path.join(WIREGUARD_DIR, f"{INTERFACE_NAME}.conf")
        with open(server_config, 'r') as f:
            content = f.read()
        
        # Ищем и удаляем секцию пира
        lines = content.split('\n')
        new_lines = []
        skip_peer = False
        network_base = NETWORK_CIDR.split('/')[0].rsplit('.', 1)[0]
        peer_ip = f"{network_base}.{client_id + 1}/32"
        
        i = 0
        while i < len(lines):
            line = lines[i]
            
            if line.strip() == '[Peer]':
                # Начало секции пира, проверяем следующие строки
                peer_block = [line]
                j = i + 1
                
                # Собираем всю секцию пира
                while j < len(lines) and not lines[j].strip().startswith('['):
                    peer_block.append(lines[j])
                    j += 1
                
                # Проверяем есть ли наш IP в этой секции
                peer_text = '\n'.join(peer_block)
                if peer_ip not in peer_text:
                    # Это не наш пир, сохраняем
                    new_lines.extend(peer_block)
                else:
                    logger.info(f"Removed peer with IP {peer_ip}")
                
                i = j
            else:
                new_lines.append(line)
                i += 1
        
        # Записываем обновленную конфигурацию
        with open(server_config, 'w') as f:
            f.write('\n'.join(new_lines))
            
    except Exception as e:
        logger.error(f"Error removing peer from server config: {e}")

def notify_startup():
    """Уведомить авторизованных пользователей о запуске"""
    startup_message = f"🚀 <b>VPN Bot перезапущен!</b>\n\nСервер: {SERVER_IP}:{SERVER_PORT}\nВыберите действие:"
    
    for chat_id in authorized_users:
        try:
            send_message(chat_id, startup_message, create_main_keyboard())
            logger.info(f"Sent startup notification to {chat_id}")
        except Exception as e:
            logger.error(f"Error sending startup notification to {chat_id}: {e}")

def get_updates(offset=0):
    """Получить обновления от Telegram"""
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates"
    params = {'offset': offset, 'timeout': 30}
    
    try:
        response = requests.get(url, params=params, timeout=35)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.RequestException as e:
        logger.error(f"Error getting updates: {e}")
        return None

def handle_updates():
    """Основной цикл обработки обновлений"""
    offset = 0
    
    # Отправить уведомление о запуске
    notify_startup()
    logger.info(f"🤖 VPN Bot started! Server: {SERVER_IP}:{SERVER_PORT}")
    
    while True:
        try:
            data = get_updates(offset)
            
            if data and data.get('ok'):
                for update in data['result']:
                    offset = update['update_id'] + 1
                    process_update(update)
            else:
                logger.warning("Failed to get updates or empty response")
                time.sleep(5)
            
        except Exception as e:
            logger.error(f"Error in main loop: {e}")
            time.sleep(5)

def process_update(update):
    """Обработать обновление от Telegram"""
    try:
        if 'message' in update:
            process_message(update['message'])
        elif 'callback_query' in update:
            process_callback_query(update['callback_query'])
    except Exception as e:
        logger.error(f"Error processing update: {e}")

def process_message(message):
    """Обработать текстовое сообщение"""
    chat_id = message['chat']['id']
    text = message.get('text', '')
    user_info = f"{message.get('from', {}).get('username', 'unknown')} ({chat_id})"
    
    logger.info(f"Message from {user_info}: {text}")
    
    if chat_id not in authorized_users:
        if text == PASSWORD:
            authorized_users.add(chat_id)
            if chat_id in password_attempts:
                del password_attempts[chat_id]
            save_data()
            
            logger.info(f"User {user_info} authorized successfully")
            send_message(chat_id, "✅ <b>Добро пожаловать!</b>\n\nАвторизация сохранена.\nВыберите действие:", create_main_keyboard())
            
        elif text == '/start':
            send_message(chat_id, "🔐 <b>VPN Bot</b>\n\n🔑 Для доступа введите пароль:")
            
        else:
            attempts = password_attempts.get(chat_id, 0) + 1
            password_attempts[chat_id] = attempts
            save_data()
            
            logger.warning(f"Wrong password attempt {attempts} from {user_info}")
            
            if attempts >= MAX_PASSWORD_ATTEMPTS:
                send_message(chat_id, "❌ <b>Превышено количество попыток!</b>\n\nДоступ заблокирован.")
                logger.warning(f"User {user_info} blocked after {attempts} attempts")
                return
            
            remaining = MAX_PASSWORD_ATTEMPTS - attempts
            send_message(chat_id, f"❌ <b>Неправильный пароль!</b>\n\n🔑 Введите правильный пароль.\nОсталось попыток: <b>{remaining}</b>")
    else:
        if text == '/start':
            send_message(chat_id, f"🔐 <b>VPN Bot</b>\n\nВы уже авторизованы.\nСервер: {SERVER_IP}:{SERVER_PORT}\nВыберите действие:", create_main_keyboard())

def process_callback_query(callback):
    """Обработать callback query"""
    chat_id = callback['message']['chat']['id']
    data = callback['data']
    user_info = f"{callback.get('from', {}).get('username', 'unknown')} ({chat_id})"
    
    logger.info(f"Callback from {user_info}: {data}")
    
    if chat_id not in authorized_users:
        send_message(chat_id, "❌ Доступ запрещен! Введите пароль.")
        return
    
    try:
        if data == 'get_config':
            handle_get_config(chat_id)
        elif data == 'list_configs':
            handle_list_configs(chat_id)
        elif data.startswith('list_page_'):
            page = int(data.split('_')[2])
            handle_list_configs(chat_id, page)
        elif data.startswith('show_config_'):
            client_id = int(data.split('_')[2])
            handle_show_config(chat_id, client_id)
        elif data.startswith('download_config_'):
            client_id = int(data.split('_')[2])
            handle_download_config(chat_id, client_id)
        elif data.startswith('show_qr_'):
            client_id = int(data.split('_')[2])
            handle_show_qr(chat_id, client_id)
        elif data.startswith('delete_config_'):
            client_id = int(data.split('_')[2])
            handle_delete_config(chat_id, client_id)
        elif data == 'main_menu':
            send_message(chat_id, f"🏠 <b>Главное меню</b>\n\nСервер: {SERVER_IP}:{SERVER_PORT}\nВыберите действие:", create_main_keyboard())
        elif data == 'stats':
            handle_stats(chat_id)
            
    except Exception as e:
        logger.error(f"Error handling callback {data}: {e}")
        send_message(chat_id, "❌ <b>Произошла ошибка!</b>\n\nПопробуйте еще раз.", create_main_keyboard())

def handle_get_config(chat_id):
    """Обработать запрос получения конфигурации"""
    try:
        client_id = create_new_client()
        if client_id is None:
            send_message(chat_id, "❌ <b>Ошибка!</b>\n\nНе удалось создать конфигурацию.", create_main_keyboard())
            return
            
        config_content = get_client_config(client_id)
        if config_content is None:
            send_message(chat_id, "❌ <b>Ошибка!</b>\n\nКонфигурация не найдена.", create_main_keyboard())
            return
        
        # Отправить файл конфигурации
        conf_file = os.path.join(WIREGUARD_DIR, f"client{client_id}.conf")
        send_document(chat_id, conf_file, f"📱 Конфигурация client{client_id}")
        
        # Отправить QR код
        qr_data = generate_qr(config_content)
        if qr_data:
            send_photo(chat_id, qr_data, f"📱 QR код для client{client_id}")
        
        # Удалить временные файлы
        cleanup_temp_files(client_id)
        
        send_message(chat_id, "✅ <b>Конфигурация выдана!</b>\n\nВыберите действие:", create_main_keyboard())
        logger.info(f"Configuration {client_id} issued to user {chat_id}")
        
    except Exception as e:
        logger.error(f"Error in handle_get_config: {e}")
        send_message(chat_id, "❌ <b>Ошибка при создании конфигурации!</b>", create_main_keyboard())

def handle_list_configs(chat_id, page=0):
    """Обработать запрос списка конфигураций"""
    try:
        client_ids = get_existing_client_ids()
        if not client_ids:
            send_message(chat_id, "📋 <b>Список конфигураций</b>\n\n❌ Нет созданных конфигураций.", create_main_keyboard())
        else:
            page_text = f" (стр. {page + 1})" if page > 0 else ""
            send_message(chat_id, f"📋 <b>Список конфигураций</b>{page_text}\n\nВсего конфигураций: <b>{len(client_ids)}</b>\n\nВыберите конфигурацию для просмотра:", create_config_list_keyboard(page))
    except Exception as e:
        logger.error(f"Error in handle_list_configs: {e}")
        send_message(chat_id, "❌ Ошибка при получении списка конфигураций!", create_main_keyboard())

def handle_show_config(chat_id, client_id):
    """Обработать запрос детального просмотра конфигурации"""
    try:
        info = get_client_info_from_config(client_id)
        
        status_emoji = "🟢" if info['status'] == 'Подключен' else "🔴"
        message_text = f"📱 <b>Конфигурация Client {client_id}</b>\n\n"
        message_text += f"🏷 ID: <code>{client_id}</code>\n"
        message_text += f"🌐 IP: <code>{info['address']}</code>\n"
        message_text += f"{status_emoji} Статус: <b>{info['status']}</b>"
        
        send_message(chat_id, message_text, create_config_detail_keyboard(client_id))
    except Exception as e:
        logger.error(f"Error in handle_show_config: {e}")
        send_message(chat_id, "❌ Ошибка при просмотре конфигурации!", create_main_keyboard())

def handle_download_config(chat_id, client_id):
    """Обработать запрос скачивания конфигурации"""
    try:
        new_client_id = create_new_client()
        if new_client_id:
            conf_file = os.path.join(WIREGUARD_DIR, f"client{new_client_id}.conf")
            send_document(chat_id, conf_file, f"📄 Новая конфигурация client{new_client_id}")
            cleanup_temp_files(new_client_id)
        else:
            send_message(chat_id, "❌ Ошибка при создании конфигурации!")
    except Exception as e:
        logger.error(f"Error in handle_download_config: {e}")
        send_message(chat_id, "❌ Ошибка при создании конфигурации!")

def handle_show_qr(chat_id, client_id):
    """Обработать запрос показа QR кода"""
    try:
        new_client_id = create_new_client()
        if new_client_id:
            config_content = get_client_config(new_client_id)
            if config_content:
                qr_data = generate_qr(config_content)
                if qr_data:
                    send_photo(chat_id, qr_data, f"📱 QR код для нового client{new_client_id}")
            cleanup_temp_files(new_client_id)
        else:
            send_message(chat_id, "❌ Ошибка при создании конфигурации!")
    except Exception as e:
        logger.error(f"Error in handle_show_qr: {e}")
        send_message(chat_id, "❌ Ошибка при создании QR кода!")

def handle_delete_config(chat_id, client_id):
    """Обработать запрос удаления конфигурации"""
    try:
        if delete_client_config(client_id):
            send_message(chat_id, f"✅ <b>Конфигурация client{client_id} удалена!</b>\n\nВыберите действие:", create_main_keyboard())
        else:
            send_message(chat_id, f"❌ <b>Ошибка при удалении конфигурации client{client_id}!</b>")
    except Exception as e:
        logger.error(f"Error in handle_delete_config: {e}")
        send_message(chat_id, "❌ Ошибка при удалении конфигурации!")

def handle_stats(chat_id):
    """Обработать запрос статистики"""
    try:
        client_ids = get_existing_client_ids()
        connected_count = 0
        
        for client_id in client_ids:
            info = get_client_info_from_config(client_id)
            if info and info['status'] == 'Подключен':
                connected_count += 1
        
        stats_text = f"📊 <b>Статистика VPN сервера</b>\n\n"
        stats_text += f"🖥 Сервер: <code>{SERVER_IP}:{SERVER_PORT}</code>\n"
        stats_text += f"🔗 Интерфейс: <code>{INTERFACE_NAME}</code>\n"
        stats_text += f"🌐 Сеть: <code>{NETWORK_CIDR}</code>\n\n"
        stats_text += f"📋 Всего конфигураций: <b>{len(client_ids)}</b>\n"
        stats_text += f"🟢 Подключенных: <b>{connected_count}</b>\n"
        stats_text += f"🔴 Отключенных: <b>{len(client_ids) - connected_count}</b>\n"
        stats_text += f"👥 Авторизованных пользователей: <b>{len(authorized_users)}</b>"
        
        send_message(chat_id, stats_text, create_main_keyboard())
    except Exception as e:
        logger.error(f"Error in handle_stats: {e}")
        send_message(chat_id, "❌ Ошибка при получении статистики!", create_main_keyboard())

def cleanup_temp_files(client_id):
    """Очистить временные файлы клиента"""
    try:
        temp_files = [
            os.path.join(WIREGUARD_DIR, f"client{client_id}.conf"),
            os.path.join(WIREGUARD_DIR, f"client{client_id}_privatekey"),
            os.path.join(WIREGUARD_DIR, f"client{client_id}_publickey")
        ]
        
        for file_path in temp_files:
            if os.path.exists(file_path):
                os.remove(file_path)
                logger.debug(f"Removed temp file: {file_path}")
    except Exception as e:
        logger.error(f"Error cleaning up temp files for client {client_id}: {e}")

def signal_handler(signum, frame):
    """Обработчик сигналов для корректного завершения"""
    logger.info(f"Received signal {signum}, shutting down bot...")
    save_data()
    sys.exit(0)

def main():
    """Главная функция"""
    # Настройка обработчиков сигналов
    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)
    
    try:
        # Проверка конфигурации
        validate_config()
        
        # Загрузка данных
        load_data()
        
        # Запуск бота
        handle_updates()
        
    except KeyboardInterrupt:
        logger.info("Bot stopped by user")
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        sys.exit(1)
    finally:
        save_data()

if __name__ == "__main__":
    main()
