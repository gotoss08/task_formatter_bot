# CRM Tasks Bot

Telegram-бот, который превращает свободное описание задачи в стандартный пункт списка работ для разработки 1С:CRM. Накапливает список, поддерживает редактирование и выгрузку.

## Команды

- Любой текст → бот вернёт оформленный пункт и сохранит его
- `/list` — краткий список (только заголовки)
- `/export` — весь список целиком, готовый к копированию
- `/edit N <новый текст>` — переоформить пункт N
- `/delete N` — удалить пункт N (остальные перенумеруются)
- `/clear` — очистить весь список

## Подготовка

### 1. Создать Telegram-бота
- Написать [@BotFather](https://t.me/BotFather), команда `/newbot`
- Получить токен вида `1234567890:ABC...`

### 2. Получить свой Telegram ID
- Написать [@userinfobot](https://t.me/userinfobot)
- Записать число вида `123456789`

### 3. Получить API-ключ Anthropic
- Зайти на [console.anthropic.com](https://console.anthropic.com)
- Settings → API Keys → Create Key
- Пополнить баланс минимум на $5 (Plans & Billing)
- Подписка Claude Pro **не покрывает** API — это отдельная оплата

### 4. Настроить переменные
```bash
cp .env.example .env
# Открыть .env и заполнить TELEGRAM_BOT_TOKEN, ANTHROPIC_API_KEY, ALLOWED_USER_IDS
```

## Локальный запуск

```bash
pip install -r requirements.txt
python bot.py
```

Бот работает в режиме polling — никаких внешних webhook'ов настраивать не нужно.

## Деплой на сервер

### Вариант А: VPS (всегда онлайн)

```bash
# На сервере
git clone <ваш репозиторий> crm_tasks_bot
cd task_formatter_bot
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
nano .env  # заполнить значения
```

Создать systemd-сервис `/etc/systemd/system/crm-tasks-bot.service`:
```ini
[Unit]
Description=CRM Tasks Telegram Bot
After=network.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/crm_tasks_bot
ExecStart=/home/ubuntu/crm_tasks_bot/venv/bin/python bot.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable crm-tasks-bot
sudo systemctl start crm-tasks-bot
sudo systemctl status crm-tasks-bot
```

### Вариант Б: Railway / Render (бесплатный тариф)

1. Залить код в GitHub
2. На [railway.app](https://railway.app) или [render.com](https://render.com) → New Project → Deploy from GitHub
3. Команда запуска: `python bot.py`
4. Добавить переменные окружения из `.env`
5. SQLite-файл при деплое не сохранится между перезапусками — для постоянного хранения подключить volume или внешнюю БД

## Стоимость

Один пункт ≈ 800 input токенов (системный промпт) + ~300 output токенов.

| Модель | Input ($/MTok) | Output ($/MTok) | Цена за пункт |
|---|---|---|---|
| Sonnet 4.6 | $3 | $15 | ~$0.007 (≈0.6 ₽) |
| Haiku 4.5 | $1 | $5 | ~$0.002 (≈0.2 ₽) |

На $5 пополнения хватит на ~700 пунктов с Sonnet или ~2500 с Haiku. Можно подключить кэширование промпта — снизит стоимость ещё в ~10 раз для повторных запросов в течение часа.

## Кастомизация стиля

Стиль оформления задаётся в `prompts.py` — можно править примеры и правила, бот сразу подхватит.
