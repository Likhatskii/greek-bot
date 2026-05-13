import os
import asyncio
import random
import json
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes, ConversationHandler
)
from database import Database
from words import WORDS
from tts import get_audio
from srs import SRS

# ──────────────────────────────────────────────
# States
# ──────────────────────────────────────────────
ONBOARD_LEVEL, ONBOARD_TIME, ONBOARD_DATE = range(3)

TOKEN = os.environ.get("BOT_TOKEN", "YOUR_TOKEN_HERE")

db = Database("greek_bot.db")
srs = SRS()

# ──────────────────────────────────────────────
# HELPERS
# ──────────────────────────────────────────────

def main_menu_keyboard():
    return ReplyKeyboardMarkup([
        ["📚 Учить новые слова", "🔄 Повторение"],
        ["📝 Тест (4 варианта)", "✍️ Диктант"],
        ["📊 Мой прогресс", "⚙️ Настройки"],
    ], resize_keyboard=True)


def words_per_day(time_choice: str) -> int:
    mapping = {"5 мин": 5, "15 мин": 10, "30 мин": 20, "1 час": 40}
    return mapping.get(time_choice, 10)


# ──────────────────────────────────────────────
# /start → ONBOARDING
# ──────────────────────────────────────────────

async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if db.user_exists(uid):
        await update.message.reply_text(
            "👋 С возвращением! Выбери, что хочешь делать:",
            reply_markup=main_menu_keyboard()
        )
        return ConversationHandler.END

    await update.message.reply_text(
        "🇬🇷 *Привет! Я помогу тебе выучить 1000 греческих слов для экзамена A2.*\n\n"
        "Сначала несколько вопросов, чтобы подобрать программу под тебя.",
        parse_mode="Markdown"
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔰 Полный ноль", callback_data="level_zero")],
        [InlineKeyboardButton("🔤 Знаю алфавит и базу", callback_data="level_basic")],
        [InlineKeyboardButton("📖 Небольшой словарный запас", callback_data="level_some")],
        [InlineKeyboardButton("💬 Читаю, но слов мало", callback_data="level_medium")],
    ])
    await update.message.reply_text("*1️⃣ Какой у тебя уровень греческого?*", parse_mode="Markdown", reply_markup=kb)
    return ONBOARD_LEVEL


async def onboard_level(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    ctx.user_data["level"] = q.data.replace("level_", "")

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("⚡ 5 минут", callback_data="time_5 мин")],
        [InlineKeyboardButton("☕ 15 минут", callback_data="time_15 мин")],
        [InlineKeyboardButton("🎯 30 минут", callback_data="time_30 мин")],
        [InlineKeyboardButton("🔥 1 час", callback_data="time_1 час")],
    ])
    await q.edit_message_text("*2️⃣ Сколько времени в день готов тратить на изучение?*", parse_mode="Markdown", reply_markup=kb)
    return ONBOARD_TIME


async def onboard_time(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    time_choice = q.data.replace("time_", "")
    ctx.user_data["time"] = time_choice

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🗓 1 месяц", callback_data="date_30")],
        [InlineKeyboardButton("🗓 3 месяца", callback_data="date_90")],
        [InlineKeyboardButton("🗓 6 месяцев", callback_data="date_180")],
        [InlineKeyboardButton("✏️ Своё количество месяцев", callback_data="date_custom")],
        [InlineKeyboardButton("∞ Без дедлайна", callback_data="date_0")],
    ])
    await q.edit_message_text("*3️⃣ Когда у тебя экзамен (или планируешь сдать)?*", parse_mode="Markdown", reply_markup=kb)
    return ONBOARD_DATE


async def onboard_date_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Handle custom days text input"""
    if not ctx.user_data.get("awaiting_custom_days"):
        return ONBOARD_DATE
    try:
        months = int(update.message.text.strip())
        if months < 1 or months > 24:
            await update.message.reply_text("⚠️ Введи число от 1 до 24 месяцев.")
            return ONBOARD_DATE
        days = months * 30
        ctx.user_data["awaiting_custom_days"] = False
        ctx.user_data["deadline_days"] = days
        await finish_onboarding(update.message, ctx, days)
    except ValueError:
        await update.message.reply_text("⚠️ Пожалуйста, введи только число. Например: `8`", parse_mode="Markdown")
    return ConversationHandler.END


async def onboard_date(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if q.data == "date_custom":
        ctx.user_data["awaiting_custom_days"] = True
        await q.edit_message_text(
            "✏️ *Введи количество месяцев до экзамена*\n\n"
            "Например: `8` или `18`",
            parse_mode="Markdown"
        )
        return ONBOARD_DATE
    days = int(q.data.replace("date_", ""))
    ctx.user_data["deadline_days"] = days

    uid = update.effective_user.id
    await finish_onboarding(q.message, ctx, days)
    return ConversationHandler.END


async def finish_onboarding(message, ctx, days):
    uid = message.chat.id
    level = ctx.user_data["level"]
    time_choice = ctx.user_data["time"]
    wpd = words_per_day(time_choice)

    db.create_user(uid, level, time_choice, wpd, days)
    db.init_user_words(uid, WORDS)

    total = len(WORDS)
    if days > 0:
        needed = max(wpd, total // days + 1)
        plan_msg = f"📅 До экзамена {days} дней → нужно ~{needed} слов/день"
    else:
        plan_msg = f"📅 Без дедлайна → учим {wpd} слов/день в своём темпе"

    await message.reply_text(
        f"✅ *Отлично! Программа составлена:*\n\n"
        f"📚 Всего слов: {total}\n"
        f"⏱ Время: {time_choice}/день → {wpd} слов/день\n"
        f"{plan_msg}\n\n"
        f"Удачи на экзамене! 🍀",
        parse_mode="Markdown"
    )
    await asyncio.sleep(1)
    await message.reply_text("Выбери, с чего начнём:", reply_markup=main_menu_keyboard())


# ──────────────────────────────────────────────
# LEARN NEW WORDS
# ──────────────────────────────────────────────

async def learn_new(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    wpd = db.get_words_per_day(uid)
    words = db.get_new_words(uid, wpd)

    if not words:
        await update.message.reply_text(
            "🎉 На сегодня все новые слова изучены!\n"
            "Попробуй *Повторение* или *Тест*.",
            parse_mode="Markdown",
            reply_markup=main_menu_keyboard()
        )
        return

    ctx.user_data["learn_queue"] = words
    ctx.user_data["learn_index"] = 0
    await show_learn_card(update, ctx)


async def show_learn_card(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    # Can be called with Update or Message object
    msg = update.message if hasattr(update, 'message') else update
    uid = msg.chat.id
    queue = ctx.user_data.get("learn_queue", [])
    idx = ctx.user_data.get("learn_index", 0)

    if idx >= len(queue):
        count = len(queue)
        db.mark_words_learned(uid, [w["greek"] for w in queue])
        await msg.reply_text(
            f"✅ *Отлично! Изучено {count} новых слов!*\n\n"
            f"Теперь закрепи их в *Повторении* или *Тесте*.",
            parse_mode="Markdown",
            reply_markup=main_menu_keyboard()
        )
        return

    word = queue[idx]
    greek = word["greek"]
    russian = word["russian"]
    category = word.get("category", "")

    cat_emoji = {"noun": "📦", "adjective": "🎨", "verb": "⚡", "adverb": "💨"}.get(category, "📝")

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔊 Слушать произношение", callback_data=f"tts_{greek}")],
        [InlineKeyboardButton("➡️ Следующее слово", callback_data="learn_next")],
    ])

    progress = f"{idx + 1}/{len(queue)}"
    await msg.reply_text(
        f"{cat_emoji} *{progress}*\n\n"
        f"🇬🇷 *{greek}*\n"
        f"🇷🇺 {russian}",
        parse_mode="Markdown",
        reply_markup=kb
    )


async def learn_next_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    ctx.user_data["learn_index"] = ctx.user_data.get("learn_index", 0) + 1
    await show_learn_card(q.message, ctx)


# ──────────────────────────────────────────────
# TTS — Audio pronunciation
# ──────────────────────────────────────────────

async def tts_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer("🔊 Загружаю произношение...")
    greek_word = q.data.replace("tts_", "")
    audio_path = await get_audio(greek_word)
    if audio_path:
        with open(audio_path, "rb") as f:
            await q.message.reply_voice(f, caption=f"🔊 *{greek_word}*", parse_mode="Markdown")
    else:
        await q.message.reply_text(f"❌ Не удалось загрузить аудио для *{greek_word}*", parse_mode="Markdown")


# ──────────────────────────────────────────────
# REVIEW (Spaced Repetition)
# ──────────────────────────────────────────────

async def review(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    words = db.get_due_words(uid, limit=20)

    if not words:
        await update.message.reply_text(
            "✨ Нет слов для повторения прямо сейчас!\n"
            "Изучи новые слова или попробуй тест.",
            reply_markup=main_menu_keyboard()
        )
        return

    ctx.user_data["review_queue"] = words
    ctx.user_data["review_index"] = 0
    ctx.user_data["review_correct"] = 0
    await show_review_card(update, ctx)


async def show_review_card(update, ctx: ContextTypes.DEFAULT_TYPE):
    queue = ctx.user_data["review_queue"]
    idx = ctx.user_data["review_index"]

    if idx >= len(queue):
        correct = ctx.user_data["review_correct"]
        total = len(queue)
        pct = int(correct / total * 100)
        emoji = "🏆" if pct >= 80 else "👍" if pct >= 60 else "💪"
        msg = update if hasattr(update, 'reply_text') else update.message
        await msg.reply_text(
            f"{emoji} *Повторение завершено!*\n\n"
            f"✅ Правильно: {correct}/{total} ({pct}%)\n\n"
            f"{'Отличный результат! 🌟' if pct >= 80 else 'Продолжай практиковаться! 💪'}",
            parse_mode="Markdown",
            reply_markup=main_menu_keyboard()
        )
        return

    word = queue[idx]
    greek = word["greek"]

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("👁 Показать перевод", callback_data=f"reveal_{greek}")],
        [InlineKeyboardButton("🔊 Произношение", callback_data=f"tts_{greek}")],
    ])
    progress = f"{idx + 1}/{len(queue)}"
    msg = update if hasattr(update, 'reply_text') else update.message
    await msg.reply_text(
        f"🔄 *Повторение {progress}*\n\n"
        f"🇬🇷 *{greek}*\n\n"
        f"_Вспомни перевод, затем нажми «Показать»_",
        parse_mode="Markdown",
        reply_markup=kb
    )


async def reveal_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    greek = q.data.replace("reveal_", "")
    word = next((w for w in ctx.user_data.get("review_queue", []) if w["greek"] == greek), None)
    if not word:
        return

    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("😕 Не помнил", callback_data=f"rate_0_{greek}"),
            InlineKeyboardButton("🤔 С трудом", callback_data=f"rate_3_{greek}"),
            InlineKeyboardButton("😊 Легко!", callback_data=f"rate_5_{greek}"),
        ]
    ])
    await q.edit_message_text(
        f"🔄 *Повторение*\n\n"
        f"🇬🇷 *{greek}*\n"
        f"🇷🇺 {word['russian']}\n\n"
        f"*Как ты вспомнил?*",
        parse_mode="Markdown",
        reply_markup=kb
    )


async def rate_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    parts = q.data.split("_", 2)
    rating = int(parts[1])
    greek = parts[2]

    uid = update.effective_user.id
    db.update_srs(uid, greek, rating)

    if rating >= 3:
        ctx.user_data["review_correct"] = ctx.user_data.get("review_correct", 0) + 1

    ctx.user_data["review_index"] = ctx.user_data.get("review_index", 0) + 1
    await q.message.reply_text("👇")
    await show_review_card(q.message, ctx)


# ──────────────────────────────────────────────
# QUIZ (4 choices)
# ──────────────────────────────────────────────

async def quiz(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    words = db.get_learned_words(uid, limit=100)

    if len(words) < 4:
        await update.message.reply_text(
            "📚 Сначала изучи хотя бы 4 слова!\nНажми *Учить новые слова*.",
            parse_mode="Markdown",
            reply_markup=main_menu_keyboard()
        )
        return

    ctx.user_data["quiz_words"] = random.sample(words, min(10, len(words)))
    ctx.user_data["quiz_index"] = 0
    ctx.user_data["quiz_correct"] = 0
    ctx.user_data["all_words"] = words
    await show_quiz_question(update, ctx)


async def show_quiz_question(update, ctx: ContextTypes.DEFAULT_TYPE):
    queue = ctx.user_data["quiz_words"]
    idx = ctx.user_data["quiz_index"]

    if idx >= len(queue):
        correct = ctx.user_data["quiz_correct"]
        total = len(queue)
        pct = int(correct / total * 100)
        emoji = "🏆" if pct >= 80 else "👍" if pct >= 60 else "💪"
        msg = update if hasattr(update, 'reply_text') else update.message
        await msg.reply_text(
            f"{emoji} *Тест завершён!*\n\n"
            f"✅ {correct}/{total} правильно ({pct}%)\n\n"
            f"{'Превосходно! 🌟' if pct >= 80 else 'Хорошая работа! Продолжай! 💪'}",
            parse_mode="Markdown",
            reply_markup=main_menu_keyboard()
        )
        return

    word = queue[idx]
    correct_answer = word["russian"]
    all_words = ctx.user_data["all_words"]
    wrong = random.sample([w["russian"] for w in all_words if w["russian"] != correct_answer], 3)
    options = wrong + [correct_answer]
    random.shuffle(options)

    ctx.user_data["quiz_correct_answer"] = correct_answer
    ctx.user_data["quiz_current_greek"] = word["greek"]

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(opt, callback_data=f"quiz_{opt}")] for opt in options
    ])
    progress = f"{idx + 1}/{len(queue)}"
    msg = update if hasattr(update, 'reply_text') else update.message
    await msg.reply_text(
        f"📝 *Тест {progress}*\n\n"
        f"🇬🇷 *{word['greek']}*\n\n"
        f"Выбери правильный перевод:",
        parse_mode="Markdown",
        reply_markup=kb
    )


async def quiz_answer_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    chosen = q.data.replace("quiz_", "")
    correct = ctx.user_data.get("quiz_correct_answer", "")
    greek = ctx.user_data.get("quiz_current_greek", "")

    if chosen == correct:
        ctx.user_data["quiz_correct"] = ctx.user_data.get("quiz_correct", 0) + 1
        await q.answer("✅ Правильно!")
        await q.edit_message_text(
            f"✅ *Правильно!*\n\n🇬🇷 *{greek}* = {correct}",
            parse_mode="Markdown"
        )
    else:
        await q.answer("❌ Неправильно!")
        await q.edit_message_text(
            f"❌ *Неправильно*\n\n"
            f"🇬🇷 *{greek}* = {correct}\n"
            f"_Ты выбрал: {chosen}_",
            parse_mode="Markdown"
        )

    ctx.user_data["quiz_index"] = ctx.user_data.get("quiz_index", 0) + 1
    await asyncio.sleep(1)
    await show_quiz_question(q.message, ctx)


# ──────────────────────────────────────────────
# DICTATION
# ──────────────────────────────────────────────

async def dictation(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    words = db.get_learned_words(uid, limit=50)

    if len(words) < 2:
        await update.message.reply_text(
            "📚 Сначала изучи хотя бы несколько слов!",
            reply_markup=main_menu_keyboard()
        )
        return

    word = random.choice(words)
    ctx.user_data["dictation_word"] = word
    ctx.user_data["dictation_mode"] = True

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔊 Слушать слово", callback_data=f"tts_{word['greek']}")],
        [InlineKeyboardButton("💡 Подсказка", callback_data=f"hint_{word['greek']}")],
        [InlineKeyboardButton("⏭ Пропустить", callback_data="dict_skip")],
    ])
    await update.message.reply_text(
        f"✍️ *Диктант*\n\n"
        f"🇷🇺 *{word['russian']}*\n\n"
        f"Напиши это слово по-гречески:",
        parse_mode="Markdown",
        reply_markup=kb
    )


async def hint_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    greek = q.data.replace("hint_", "")
    hint = greek[0] + "_ " * (len(greek) - 1)
    await q.message.reply_text(f"💡 Подсказка: *{hint}*", parse_mode="Markdown")


async def dict_skip_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    word = ctx.user_data.get("dictation_word", {})
    ctx.user_data["dictation_mode"] = False
    await q.message.reply_text(
        f"⏭ Правильный ответ: *{word.get('greek', '')}*",
        parse_mode="Markdown",
        reply_markup=main_menu_keyboard()
    )


async def handle_dictation_answer(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not ctx.user_data.get("dictation_mode"):
        return

    word = ctx.user_data.get("dictation_word", {})
    user_answer = update.message.text.strip()
    correct = word.get("greek", "")

    if user_answer.lower() == correct.lower():
        ctx.user_data["dictation_mode"] = False
        db.update_srs(update.effective_user.id, correct, 5)
        await update.message.reply_text(
            f"✅ *Правильно! Отлично!*\n🇬🇷 {correct}",
            parse_mode="Markdown",
            reply_markup=main_menu_keyboard()
        )
    else:
        # Check similarity
        matches = sum(a == b for a, b in zip(user_answer, correct))
        similarity = matches / max(len(correct), 1)
        if similarity > 0.7:
            await update.message.reply_text(
                f"🤏 *Почти! Проверь внимательно.*\n"
                f"Правильно: *{correct}*",
                parse_mode="Markdown"
            )
        else:
            await update.message.reply_text(
                f"❌ *Неправильно*\n"
                f"Правильно: *{correct}*\nТы написал: _{user_answer}_\n\nПопробуй ещё раз или нажми ⏭",
                parse_mode="Markdown"
            )


# ──────────────────────────────────────────────
# PROGRESS
# ──────────────────────────────────────────────

async def progress(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    stats = db.get_stats(uid)
    total = len(WORDS)
    learned = stats["learned"]
    streak = stats["streak"]
    due = stats["due_today"]

    bar_len = 20
    filled = int(bar_len * learned / total)
    bar = "█" * filled + "░" * (bar_len - filled)
    pct = int(learned / total * 100)

    await update.message.reply_text(
        f"📊 *Твой прогресс*\n\n"
        f"📚 Изучено: {learned}/{total} слов\n"
        f"[{bar}] {pct}%\n\n"
        f"🔥 Серия дней: {streak}\n"
        f"🔄 Нужно повторить: {due} слов\n\n"
        f"{'🏆 Ты уже на финишной прямой!' if pct >= 80 else '💪 Продолжай, у тебя отлично получается!'}",
        parse_mode="Markdown",
        reply_markup=main_menu_keyboard()
    )


# ──────────────────────────────────────────────
# SETTINGS
# ──────────────────────────────────────────────

async def settings(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    info = db.get_user_settings(uid)
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("⏱ Изменить время занятий", callback_data="set_time")],
        [InlineKeyboardButton("🔄 Сбросить прогресс", callback_data="set_reset")],
    ])
    await update.message.reply_text(
        f"⚙️ *Настройки*\n\n"
        f"⏱ Время в день: {info.get('time_choice', '?')}\n"
        f"📖 Слов в день: {info.get('words_per_day', '?')}\n"
        f"🎓 Уровень: {info.get('level', '?')}",
        parse_mode="Markdown",
        reply_markup=kb
    )


async def set_time_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("⚡ 5 мин", callback_data="newtime_5 мин")],
        [InlineKeyboardButton("☕ 15 мин", callback_data="newtime_15 мин")],
        [InlineKeyboardButton("🎯 30 мин", callback_data="newtime_30 мин")],
        [InlineKeyboardButton("🔥 1 час", callback_data="newtime_1 час")],
    ])
    await q.edit_message_text("Выбери новое время занятий:", reply_markup=kb)


async def newtime_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    time_choice = q.data.replace("newtime_", "")
    wpd = words_per_day(time_choice)
    db.update_settings(update.effective_user.id, time_choice, wpd)
    await q.edit_message_text(
        f"✅ Обновлено! Теперь {wpd} слов/день ({time_choice})"
    )


async def reset_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Да, сбросить", callback_data="confirm_reset"),
            InlineKeyboardButton("❌ Отмена", callback_data="cancel_reset"),
        ]
    ])
    await q.edit_message_text("⚠️ *Сбросить весь прогресс?* Это действие необратимо!", parse_mode="Markdown", reply_markup=kb)


async def confirm_reset_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    db.reset_progress(update.effective_user.id, WORDS)
    await q.edit_message_text("✅ Прогресс сброшен. Начинаем заново!")


async def cancel_reset_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    await q.edit_message_text("❌ Сброс отменён.")


# ──────────────────────────────────────────────
# TEXT ROUTER
# ──────────────────────────────────────────────

async def text_router(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = update.message.text

    if ctx.user_data.get("dictation_mode"):
        await handle_dictation_answer(update, ctx)
        return

    routes = {
        "📚 Учить новые слова": learn_new,
        "🔄 Повторение": review,
        "📝 Тест (4 варианта)": quiz,
        "✍️ Диктант": dictation,
        "📊 Мой прогресс": progress,
        "⚙️ Настройки": settings,
    }
    handler = routes.get(text)
    if handler:
        await handler(update, ctx)
    else:
        await update.message.reply_text(
            "Используй кнопки меню 👇",
            reply_markup=main_menu_keyboard()
        )


# ──────────────────────────────────────────────
# MAIN
# ──────────────────────────────────────────────

def main():
    import asyncio
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

    app = Application.builder().token(TOKEN).build()

    conv = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            ONBOARD_LEVEL: [CallbackQueryHandler(onboard_level, pattern="^level_")],
            ONBOARD_TIME: [CallbackQueryHandler(onboard_time, pattern="^time_")],
            ONBOARD_DATE: [
                CallbackQueryHandler(onboard_date, pattern="^date_"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, onboard_date_text),
            ],
        },
        fallbacks=[CommandHandler("start", start)],
    )

    app.add_handler(conv)
    app.add_handler(CallbackQueryHandler(tts_callback, pattern="^tts_"))
    app.add_handler(CallbackQueryHandler(learn_next_cb, pattern="^learn_next$"))
    app.add_handler(CallbackQueryHandler(reveal_cb, pattern="^reveal_"))
    app.add_handler(CallbackQueryHandler(rate_cb, pattern="^rate_"))
    app.add_handler(CallbackQueryHandler(quiz_answer_cb, pattern="^quiz_"))
    app.add_handler(CallbackQueryHandler(hint_cb, pattern="^hint_"))
    app.add_handler(CallbackQueryHandler(dict_skip_cb, pattern="^dict_skip$"))
    app.add_handler(CallbackQueryHandler(set_time_cb, pattern="^set_time$"))
    app.add_handler(CallbackQueryHandler(newtime_cb, pattern="^newtime_"))
    app.add_handler(CallbackQueryHandler(reset_cb, pattern="^set_reset$"))
    app.add_handler(CallbackQueryHandler(confirm_reset_cb, pattern="^confirm_reset$"))
    app.add_handler(CallbackQueryHandler(cancel_reset_cb, pattern="^cancel_reset$"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_router))

    print("🤖 Бот запущен!")
    app.run_polling()


if __name__ == "__main__":
    main()
