#!/bin/bash
# ──────────────────────────────────────────────────────────────
# Скрипт запуска греческого бота
# ──────────────────────────────────────────────────────────────

echo "🇬🇷 Греческий бот A2 — установка и запуск"
echo "─────────────────────────────────────────"

# Проверка Python
if ! command -v python3 &> /dev/null; then
    echo "❌ Python3 не найден. Установите Python 3.10+"
    exit 1
fi

echo "✅ Python найден: $(python3 --version)"

# Установка зависимостей
echo ""
echo "📦 Устанавливаю зависимости..."
pip3 install -r requirements.txt --quiet

echo "✅ Зависимости установлены"

# Запрос токена если не задан
if [ -z "$BOT_TOKEN" ]; then
    echo ""
    echo "🔑 Введите токен вашего бота от @BotFather:"
    read -r BOT_TOKEN
    export BOT_TOKEN
fi

echo ""
echo "🚀 Запускаю бота..."
echo "─────────────────────────────────────────"
echo "Нажмите Ctrl+C чтобы остановить"
echo ""

python3 bot.py
