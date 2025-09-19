#!/bin/bash
#
# WireGuard Setup Script
# Настройка WireGuard сервера для Telegram бота
#

set -e

# Цвета для вывода
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Функции для вывода
info() { echo -e "${BLUE}[INFO]${NC} $1"; }
warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }
error() { echo -e "${RED}[ERROR]${NC} $1"; }
success() { echo -e "${GREEN}[SUCCESS]${NC} $1"; }

# Проверка прав root
if [[ $EUID -ne 0 ]]; then
   error "Этот скрипт должен быть запущен от имени root"
   exit 1
fi

# Загрузка переменных окружения
if [[ ! -f ".env" ]]; then
    error "Файл .env не найден! Скопируйте env.example в .env и настройте его."
    exit 1
fi

source .env

# Проверка обязательных переменных
if [[ -z "$SERVER_IP" || -z "$INTERFACE_NAME" || -z "$NETWORK_CIDR" ]]; then
    error "Не все обязательные переменные настроены в .env"
    exit 1
fi

info "Настройка WireGuard сервера..."
info "Сервер: $SERVER_IP:$SERVER_PORT"
info "Интерфейс: $INTERFACE_NAME"
info "Сеть: $NETWORK_CIDR"

# Установка WireGuard если не установлен
if ! command -v wg &> /dev/null; then
    info "Установка WireGuard..."
    apt update
    apt install -y wireguard wireguard-tools
fi

# Включение IP forwarding
info "Включение IP forwarding..."
echo 'net.ipv4.ip_forward=1' >> /etc/sysctl.conf
echo 'net.ipv6.conf.all.forwarding=1' >> /etc/sysctl.conf
sysctl -p

# Создание директории WireGuard
mkdir -p "$WIREGUARD_DIR"
cd "$WIREGUARD_DIR"

# Генерация ключей сервера если их нет
if [[ ! -f "privatekey" || ! -f "publickey" ]]; then
    info "Генерация ключей сервера..."
    wg genkey | tee privatekey | wg pubkey > publickey
    chmod 600 privatekey
    chmod 644 publickey
    success "Ключи сервера созданы"
else
    info "Ключи сервера уже существуют"
fi

# Определение сетевого интерфейса
NETWORK_INTERFACE=$(ip route | grep default | awk '{print $5}' | head -n1)
if [[ -z "$NETWORK_INTERFACE" ]]; then
    NETWORK_INTERFACE="eth0"
    warn "Не удалось определить сетевой интерфейс, используется $NETWORK_INTERFACE"
fi

# Извлечение базового IP и маски из NETWORK_CIDR
NETWORK_BASE=$(echo "$NETWORK_CIDR" | cut -d'/' -f1 | cut -d'.' -f1-3)
NETWORK_MASK=$(echo "$NETWORK_CIDR" | cut -d'/' -f2)
SERVER_INTERNAL_IP="${NETWORK_BASE}.1"

# Создание конфигурации сервера
info "Создание конфигурации сервера $INTERFACE_NAME..."
cat > "${INTERFACE_NAME}.conf" << EOF
[Interface]
PrivateKey = $(cat privatekey)
Address = ${SERVER_INTERNAL_IP}/${NETWORK_MASK}
ListenPort = $SERVER_PORT
PostUp = iptables -A FORWARD -i %i -j ACCEPT; iptables -A FORWARD -o %i -j ACCEPT; iptables -t nat -A POSTROUTING -o $NETWORK_INTERFACE -j MASQUERADE
PostDown = iptables -D FORWARD -i %i -j ACCEPT; iptables -D FORWARD -o %i -j ACCEPT; iptables -t nat -D POSTROUTING -o $NETWORK_INTERFACE -j MASQUERADE

EOF

success "Конфигурация сервера создана: ${WIREGUARD_DIR}/${INTERFACE_NAME}.conf"

# Включение и запуск WireGuard
info "Запуск WireGuard интерфейса $INTERFACE_NAME..."
systemctl enable wg-quick@${INTERFACE_NAME}

# Остановка если уже запущен
if systemctl is-active --quiet wg-quick@${INTERFACE_NAME}; then
    systemctl stop wg-quick@${INTERFACE_NAME}
fi

# Запуск
systemctl start wg-quick@${INTERFACE_NAME}

# Проверка статуса
if systemctl is-active --quiet wg-quick@${INTERFACE_NAME}; then
    success "WireGuard интерфейс $INTERFACE_NAME запущен успешно"
else
    error "Ошибка запуска WireGuard интерфейса $INTERFACE_NAME"
    systemctl status wg-quick@${INTERFACE_NAME}
    exit 1
fi

# Проверка интерфейса
if wg show "$INTERFACE_NAME" &> /dev/null; then
    success "WireGuard интерфейс $INTERFACE_NAME работает корректно"
    wg show "$INTERFACE_NAME"
else
    error "WireGuard интерфейс $INTERFACE_NAME не отвечает"
    exit 1
fi

# Настройка файрвола (если ufw установлен)
if command -v ufw &> /dev/null; then
    info "Настройка UFW файрвола..."
    ufw allow "$SERVER_PORT/udp" comment "WireGuard $INTERFACE_NAME"
    
    # Включение NAT в ufw
    if ! grep -q "# START WIREGUARD RULES" /etc/ufw/before.rules; then
        info "Добавление правил NAT в UFW..."
        sed -i '1i# START WIREGUARD RULES' /etc/ufw/before.rules
        sed -i "2i# NAT table rules" /etc/ufw/before.rules
        sed -i "3i*nat" /etc/ufw/before.rules
        sed -i "4i:POSTROUTING ACCEPT [0:0]" /etc/ufw/before.rules
        sed -i "5i# Allow traffic from WireGuard clients" /etc/ufw/before.rules
        sed -i "6i-A POSTROUTING -s $NETWORK_CIDR -o $NETWORK_INTERFACE -j MASQUERADE" /etc/ufw/before.rules
        sed -i "7iCOMMIT" /etc/ufw/before.rules
        sed -i "8i# END WIREGUARD RULES" /etc/ufw/before.rules
        sed -i "9i" /etc/ufw/before.rules
        
        success "Правила NAT добавлены в UFW"
    fi
fi

# Вывод информации о сервере
info "Информация о WireGuard сервере:"
echo "  Публичный ключ сервера: $(cat publickey)"
echo "  Внешний IP: $SERVER_IP"
echo "  Порт: $SERVER_PORT"
echo "  Внутренний IP: $SERVER_INTERNAL_IP/$NETWORK_MASK"
echo "  Интерфейс: $INTERFACE_NAME"
echo "  Сеть клиентов: $NETWORK_CIDR"

success "Настройка WireGuard завершена успешно!"
