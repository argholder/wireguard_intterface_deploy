#!/bin/bash
#
# WireGuard Telegram Bot - Автоустановка
# Простая установка и настройка VPN бота
#

set -e

# Цвета для вывода
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
PURPLE='\033[0;35m'
NC='\033[0m' # No Color

# Функции для вывода
info() { echo -e "${BLUE}[INFO]${NC} $1"; }
warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }
error() { echo -e "${RED}[ERROR]${NC} $1"; }
success() { echo -e "${GREEN}[SUCCESS]${NC} $1"; }
header() { echo -e "${PURPLE}=== $1 ===${NC}"; }

# ASCII лого
show_logo() {
    echo -e "${PURPLE}"
    cat << "EOF"
 __      __   _            ____        _   
 \ \    / /  (_)          |  _ \      | |  
  \ \  / / _  _ _ __ ___   | |_) | ___ | |_ 
   \ \/ / | || | '__/ _ \  |  _ < / _ \| __|
    \  /  | || | | |  __/  | |_) | (_) | |_ 
     \/   |_||_|_|  \___|  |____/ \___/ \__|
                                           
    WireGuard Telegram Bot - Установка
EOF
    echo -e "${NC}"
}

# Проверка прав root
check_root() {
    if [[ $EUID -ne 0 ]]; then
        error "Этот скрипт должен быть запущен от имени root"
        echo "Используйте: sudo ./install.sh"
        exit 1
    fi
}

# Проверка операционной системы
check_os() {
    if [[ ! -f /etc/os-release ]]; then
        error "Не удалось определить операционную систему"
        exit 1
    fi
    
    source /etc/os-release
    
    if [[ "$ID" == "ubuntu" || "$ID" == "debian" ]]; then
        info "Обнаружена ОС: $PRETTY_NAME"
    else
        warn "Обнаружена неподдерживаемая ОС: $PRETTY_NAME"
        warn "Скрипт протестирован только на Ubuntu/Debian"
        read -p "Продолжить установку? (y/N): " -n 1 -r
        echo
        if [[ ! $REPLY =~ ^[Yy]$ ]]; then
            exit 1
        fi
    fi
}

# Проверка файла .env
check_env_file() {
    if [[ ! -f ".env" ]]; then
        error "Файл .env не найден!"
        info "Скопируйте env.example в .env и настройте его:"
        echo "  cp env.example .env"
        echo "  nano .env"
        exit 1
    fi
    
    # Загрузка переменных
    source .env
    
    # Проверка обязательных переменных
    local required_vars=("BOT_TOKEN" "BOT_PASSWORD" "SERVER_IP")
    local missing_vars=()
    
    for var in "${required_vars[@]}"; do
        if [[ -z "${!var}" || "${!var}" == *"your_"* ]]; then
            missing_vars+=("$var")
        fi
    done
    
    if [[ ${#missing_vars[@]} -gt 0 ]]; then
        error "Не настроены обязательные переменные в .env:"
        for var in "${missing_vars[@]}"; do
            echo "  - $var"
        done
        echo
        info "Отредактируйте файл .env и запустите установку заново"
        exit 1
    fi
    
    success "Файл .env настроен корректно"
}

# Установка зависимостей
install_dependencies() {
    header "Установка зависимостей"
    
    info "Обновление списка пакетов..."
    apt update
    
    info "Установка необходимых пакетов..."
    apt install -y \
        python3 \
        python3-pip \
        python3-venv \
        wireguard \
        wireguard-tools \
        curl \
        wget \
        iptables \
        systemctl
    
    success "Зависимости установлены"
}

# Установка Python зависимостей
install_python_deps() {
    header "Установка Python зависимостей"
    
    info "Установка pip пакетов..."
    pip3 install --upgrade pip
    pip3 install \
        requests \
        qrcode[pil] \
        python-dotenv
    
    success "Python зависимости установлены"
}

# Настройка системы
setup_system() {
    header "Настройка системы"
    
    # IP forwarding
    info "Включение IP forwarding..."
    if ! grep -q "net.ipv4.ip_forward=1" /etc/sysctl.conf; then
        echo "net.ipv4.ip_forward=1" >> /etc/sysctl.conf
    fi
    if ! grep -q "net.ipv6.conf.all.forwarding=1" /etc/sysctl.conf; then
        echo "net.ipv6.conf.all.forwarding=1" >> /etc/sysctl.conf
    fi
    sysctl -p >/dev/null 2>&1
    
    # Создание директорий
    info "Создание директорий..."
    mkdir -p /opt/wireguard-telegram-bot
    mkdir -p /var/log
    
    success "Система настроена"
}

# Копирование файлов
copy_files() {
    header "Копирование файлов"
    
    info "Копирование бота в /opt/wireguard-telegram-bot..."
    cp bot.py /opt/wireguard-telegram-bot/
    cp .env /opt/wireguard-telegram-bot/
    chmod +x /opt/wireguard-telegram-bot/bot.py
    
    success "Файлы скопированы"
}

# Настройка WireGuard
setup_wireguard() {
    header "Настройка WireGuard"
    
    info "Запуск скрипта настройки WireGuard..."
    cd "$(dirname "$0")"
    chmod +x scripts/setup_wg.sh
    ./scripts/setup_wg.sh
    
    success "WireGuard настроен"
}

# Установка systemd сервиса
install_systemd_service() {
    header "Установка systemd сервиса"
    
    info "Копирование файла сервиса..."
    cp systemd/wg-bot.service /etc/systemd/system/
    
    info "Перезагрузка systemd..."
    systemctl daemon-reload
    
    info "Включение автозапуска..."
    systemctl enable wg-bot
    
    success "Systemd сервис установлен"
}

# Запуск бота
start_bot() {
    header "Запуск бота"
    
    info "Запуск WireGuard Telegram Bot..."
    systemctl start wg-bot
    
    # Проверка статуса
    sleep 3
    if systemctl is-active --quiet wg-bot; then
        success "Бот запущен успешно!"
    else
        error "Ошибка запуска бота"
        echo
        info "Проверьте логи для диагностики:"
        echo "  journalctl -u wg-bot -f"
        exit 1
    fi
}

# Показ информации после установки
show_completion_info() {
    header "Установка завершена!"
    
    source .env
    
    echo
    success "WireGuard Telegram Bot успешно установлен и запущен!"
    echo
    info "Информация о сервере:"
    echo "  🖥  Сервер: $SERVER_IP:${SERVER_PORT:-51821}"
    echo "  🔗  Интерфейс: ${INTERFACE_NAME:-wg1}"
    echo "  🌐  Сеть: ${NETWORK_CIDR:-10.10.77.0/24}"
    echo
    info "Управление ботом:"
    echo "  Статус:      systemctl status wg-bot"
    echo "  Логи:        journalctl -u wg-bot -f"
    echo "  Перезапуск:  systemctl restart wg-bot"
    echo "  Остановка:   systemctl stop wg-bot"
    echo
    info "Как использовать:"
    echo "  1. Найдите вашего бота в Telegram"
    echo "  2. Отправьте команду /start"
    echo "  3. Введите пароль из .env файла"
    echo "  4. Используйте кнопки для управления VPN"
    echo
    warn "ВАЖНО: Сохраните ваш BOT_TOKEN и BOT_PASSWORD в безопасном месте!"
    echo
}

# Главная функция
main() {
    clear
    show_logo
    
    check_root
    check_os
    check_env_file
    
    echo
    info "Начинаем установку WireGuard Telegram Bot..."
    echo
    
    install_dependencies
    install_python_deps
    setup_system
    copy_files
    setup_wireguard
    install_systemd_service
    start_bot
    
    echo
    show_completion_info
}

# Обработка ошибок
trap 'echo; error "Установка прервана"; exit 1' ERR

# Запуск установки
main "$@"
