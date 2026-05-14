"""
Telegram-бот для оформления задач разработки в стандартный формат.
Принимает свободный текст, через Claude API возвращает оформленный пункт списка работ.
Хранит список в SQLite, отдельно для каждого пользователя.
"""

import logging
import os
import re
import sqlite3
from contextlib import contextmanager

from anthropic import Anthropic
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from prompts import SYSTEM_PROMPT

# ───── Конфиг ─────
load_dotenv()
TELEGRAM_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]
ALLOWED_USER_IDS = {
    int(x) for x in os.environ.get("ALLOWED_USER_IDS", "").split(",") if x.strip()
}
DB_PATH = os.environ.get("DB_PATH", "tasks.db")
MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-4-6")

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

claude = Anthropic(api_key=ANTHROPIC_API_KEY)


# ───── База данных ─────
def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                position INTEGER NOT NULL,
                content TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_user_pos ON tasks(user_id, position)"
        )


@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def add_task(user_id: int, content: str) -> int:
    with db() as conn:
        max_pos = conn.execute(
            "SELECT COALESCE(MAX(position), 0) FROM tasks WHERE user_id = ?", (user_id,)
        ).fetchone()[0]
        new_pos = max_pos + 1
        conn.execute(
            "INSERT INTO tasks (user_id, position, content) VALUES (?, ?, ?)",
            (user_id, new_pos, content),
        )
        return new_pos


def list_tasks(user_id: int):
    with db() as conn:
        return conn.execute(
            "SELECT position, content FROM tasks WHERE user_id = ? ORDER BY position",
            (user_id,),
        ).fetchall()


def delete_task(user_id: int, position: int) -> bool:
    with db() as conn:
        cur = conn.execute(
            "DELETE FROM tasks WHERE user_id = ? AND position = ?", (user_id, position)
        )
        if cur.rowcount == 0:
            return False
        # Перенумеровать оставшиеся
        conn.execute(
            "UPDATE tasks SET position = position - 1 "
            "WHERE user_id = ? AND position > ?",
            (user_id, position),
        )
        return True


def update_task(user_id: int, position: int, content: str) -> bool:
    with db() as conn:
        cur = conn.execute(
            "UPDATE tasks SET content = ? WHERE user_id = ? AND position = ?",
            (content, user_id, position),
        )
        return cur.rowcount > 0


def clear_tasks(user_id: int):
    with db() as conn:
        conn.execute("DELETE FROM tasks WHERE user_id = ?", (user_id,))


# ───── Claude ─────
def format_task(text: str) -> str:
    msg = claude.messages.create(
        model=MODEL,
        max_tokens=1024,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": text}],
    )
    return msg.content[0].text.strip()


# ───── Утилиты ─────
HEADING_RE = re.compile(r"^\*\*([^*\n]+)\*\*")


def number_heading(text: str, n: int) -> str:
    """Подставить номер в заголовок пункта."""
    if HEADING_RE.match(text):
        return HEADING_RE.sub(f"**{n}. \\1**", text, count=1)
    return f"**{n}.** {text}"


def is_allowed(user_id: int) -> bool:
    return not ALLOWED_USER_IDS or user_id in ALLOWED_USER_IDS


async def deny_if_not_allowed(update: Update) -> bool:
    if not is_allowed(update.effective_user.id):
        await update.message.reply_text(
            f"Доступ запрещён. Ваш ID: {update.effective_user.id}"
        )
        return True
    return False


# ───── Хэндлеры ─────
async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if await deny_if_not_allowed(update):
        return
    await update.message.reply_text(
        "Привет! Отправь описание задачи — оформлю её в стандартный пункт "
        "списка работ и сохраню.\n\n"
        "Команды:\n"
        "/list — краткий список (только заголовки)\n"
        "/export — весь список целиком (для копирования)\n"
        "/edit N <новый текст> — переоформить пункт N\n"
        "/delete N — удалить пункт N (остальные перенумеруются)\n"
        "/clear — очистить весь список"
    )


async def list_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if await deny_if_not_allowed(update):
        return
    items = list_tasks(update.effective_user.id)
    if not items:
        await update.message.reply_text("Список пуст.")
        return
    lines = []
    for row in items:
        first_line = row["content"].split("\n")[0]
        lines.append(number_heading(first_line, row["position"]))
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def export_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if await deny_if_not_allowed(update):
        return
    items = list_tasks(update.effective_user.id)
    if not items:
        await update.message.reply_text("Список пуст.")
        return
    parts = [number_heading(row["content"], row["position"]) for row in items]

    # Telegram-лимит 4096 символов — режем на чанки по разделителям
    chunks = []
    current = ""
    for part in parts:
        if current and len(current) + len(part) + 2 > 4000:
            chunks.append(current)
            current = part
        else:
            current = f"{current}\n\n{part}" if current else part
    if current:
        chunks.append(current)

    for chunk in chunks:
        await update.message.reply_text(chunk, parse_mode="Markdown")


async def delete_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if await deny_if_not_allowed(update):
        return
    if not ctx.args or not ctx.args[0].isdigit():
        await update.message.reply_text("Использование: /delete N")
        return
    n = int(ctx.args[0])
    if delete_task(update.effective_user.id, n):
        await update.message.reply_text(f"Пункт {n} удалён, остальные перенумерованы.")
    else:
        await update.message.reply_text(f"Пункт {n} не найден.")


async def edit_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if await deny_if_not_allowed(update):
        return
    if len(ctx.args) < 2 or not ctx.args[0].isdigit():
        await update.message.reply_text("Использование: /edit N <новый текст задачи>")
        return
    n = int(ctx.args[0])
    new_text = " ".join(ctx.args[1:])

    items = list_tasks(update.effective_user.id)
    if not any(row["position"] == n for row in items):
        await update.message.reply_text(f"Пункт {n} не найден.")
        return

    await update.message.reply_chat_action(action="typing")
    try:
        formatted = format_task(new_text)
    except Exception as e:
        logger.exception("Claude API error")
        await update.message.reply_text(f"Ошибка API: {e}")
        return

    update_task(update.effective_user.id, n, formatted)
    await update.message.reply_text(number_heading(formatted, n), parse_mode="Markdown")


async def clear_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if await deny_if_not_allowed(update):
        return
    clear_tasks(update.effective_user.id)
    await update.message.reply_text("Список очищен.")


async def handle_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if await deny_if_not_allowed(update):
        return
    text = update.message.text
    await update.message.reply_chat_action(action="typing")
    try:
        formatted = format_task(text)
    except Exception as e:
        logger.exception("Claude API error")
        await update.message.reply_text(f"Ошибка обработки: {e}")
        return

    pos = add_task(update.effective_user.id, formatted)
    await update.message.reply_text(
        number_heading(formatted, pos), parse_mode="Markdown"
    )


def main():
    init_db()
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", start))
    app.add_handler(CommandHandler("list", list_cmd))
    app.add_handler(CommandHandler("export", export_cmd))
    app.add_handler(CommandHandler("delete", delete_cmd))
    app.add_handler(CommandHandler("edit", edit_cmd))
    app.add_handler(CommandHandler("clear", clear_cmd))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    logger.info("Bot starting (model=%s)…", MODEL)
    app.run_polling()


if __name__ == "__main__":
    main()
