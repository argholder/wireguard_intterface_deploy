# WireGuard Telegram Bot

Простой и надежный Telegram бот для управления WireGuard VPN сервером.

## 🚀 Быстрая установка

```bash
# 1. Клонировать репозиторий
git clone <your-repo-url>
cd wireguard-telegram-bot

# 2. Настроить переменные окружения
cp .env.example .env
nano .env  # указать BOT_TOKEN, BOT_PASSWORD и SERVER_IP

# 3. Запустить автоустановку
sudo ./install.sh

# 4. Проверить что всё работает
sudo systemctl status wg-bot
sudo journalctl -u wg-bot -f
```

## ⚙️ Настройка

### Создание Telegram бота
1. Напишите [@BotFather](https://t.me/BotFather)
2. Создайте нового бота: `/newbot`
3. Скопируйте токен в `.env`

### Настройка .env файла
```bash
# Telegram бот
BOT_TOKEN=your_bot_token_here
BOT_PASSWORD=your_secure_password

# Сервер
SERVER_IP=your_server_ip
SERVER_PORT=51821

# WireGuard
WIREGUARD_DIR=/etc/wireguard
INTERFACE_NAME=wg1
NETWORK_CIDR=10.10.77.0/24
```

## 🔧 Возможности бота

- 📱 **Получить конфигурацию** - автоматическое создание нового клиента
- 📋 **Список конфигураций** - просмотр всех клиентов и их статус
- 📊 **Статистика** - информация о сервере и подключениях
- 🔐 **Авторизация по паролю** - безопасный доступ
- 🗑️ **Удаление клиентов** - управление конфигурациями

## 📁 Структура проекта

```
wireguard-telegram-bot/
├── README.md              # Этот файл
├── install.sh             # Скрипт автоустановки
├── bot.py                 # Основной код бота
├── .env.example           # Пример настроек
├── systemd/
│   └── wg-bot.service     # Systemd сервис
└── scripts/
    └── setup_wg.sh        # Настройка WireGuard
```

## 🔄 Управление сервисом

```bash
# Запуск/остановка
sudo systemctl start wg-bot
sudo systemctl stop wg-bot
sudo systemctl restart wg-bot

# Автозапуск
sudo systemctl enable wg-bot
sudo systemctl disable wg-bot

# Логи
sudo journalctl -u wg-bot -f        # в реальном времени
sudo journalctl -u wg-bot --since today  # за сегодня
```

## 🛠️ Требования

- Ubuntu/Debian сервер
- WireGuard установлен
- Python 3.6+
- Root доступ для настройки iptables/systemd

## 📞 Использование

1. Найдите бота в Telegram
2. Отправьте `/start`
3. Введите пароль из `.env`
4. Используйте кнопки для управления VPN

## 🔐 Безопасность

- Пароль для доступа к боту
- Блокировка после 10 неправильных попыток
- Сохранение авторизованных пользователей
- Логирование всех действий

## 🐛 Отладка

```bash
# Проверить статус WireGuard
sudo wg show

# Проверить конфигурацию
sudo wg-quick strip wg1

# Проверить правила iptables
sudo iptables -L FORWARD -v -n

# Проверить логи бота
sudo journalctl -u wg-bot --since "1 hour ago"
```

## 📄 Лицензия

MIT License
