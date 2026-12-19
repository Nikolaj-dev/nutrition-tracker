# Техническая спецификация проекта: Персональный трекер питания «Хроники выживания»

## Блок 1. Общая идея, бизнес-логика и ограничения проекта

### 1.1. Концепция
Персональное веб-приложение (PWA) для контроля питания, выпитой жидкости, веса и суточного баланса калорий (в интерфейсе калории называются **HP**).
* **Точка ввода:** стандартизированный JSON-файл (формат — Блок 5.1). Файл загружается во вкладке «Импорт» (выбор/перетаскивание файла или вставка текста) либо отправляется напрямую в `POST /api/entries/import`. Записи сразу пишутся в основную БД сервиса. Внешних чат-ботов, распознавания речи/фото и облачных дисков в проекте нет.
* **Ядро системы:** бэкенд хранит записи в основной БД, считает суточный баланс, коридор нормы, стрик и макросы, ведёт дневные зеркала в **отдельной резервной БД** и отдаёт REST API для мобильного фронтенда.

### 1.2. Ключевые ограничения и архитектурные правила
1. **Нулевая стоимость инфраструктуры:** никаких платных внешних API. Всё работает на двух PostgreSQL в Docker.
2. **Часовой пояс:** все расчёты дней, временных меток и недельных циклов ведутся в **Asia/Qyzylorda (UTC+5, Жезказган)**. Время без смещения считается временем UTC+5.
3. **Идемпотентность:** повторный импорт или восстановление не создаёт дубликатов. Ключ записи — `id` вида `YYYY-MM-DD_HH-MM-SS` или `YYYY-MM-DD_HH-MM-SS_N`. Если `id` в JSON не указан, сервис сначала ищет уже записанную запись с тем же `recorded_at`, `item_name`, `entry_type` и `calories` и обновляет её; если такой нет — выдаёт новый `id` по `recorded_at`. Так повторный импорт того же файла не создаёт дублей и без `id`.
4. **Неделимость недельного цикла:** зеркала группируются по 7-дневным неделям **с четверга по среду** (старт цикла: четверг, 17 декабря 2026 г.). Неделя, начавшаяся в одном месяце и закончившаяся в другом, относится к месяцу начала.
5. **Отказоустойчивость:** потеря основной БД не приводит к потере данных — при старте с пустой основной БД сервис сам восстанавливает её из резервной.
6. **Один пользователь:** вход по логину и паролю из `.env` (`AUTH_USERNAME`, `AUTH_PASSWORD`). После входа выдаётся подписанная httpOnly-cookie `nt_session` на `AUTH_SESSION_DAYS` дней (по умолчанию 30). Без неё все `/api/*`, кроме `/api/health` и `/api/auth/*`, отвечают 401. После 5 неверных попыток за 15 минут вход с этого IP блокируется (429). Смена пароля завершает все сессии. Пустой `AUTH_PASSWORD` отключает вход — только для локальной разработки.

---

## Блок 2. Резервная база данных

### 2.1. Конфигурация
* Отдельный контейнер `backup_db` (`postgres:16-alpine`) со своим volume `pg_backup_data`.
* Подключение — переменная `BACKUP_DATABASE_URL`. Схема создаётся бэкендом при старте (`create_all`), миграции не нужны.

### 2.2. Таблицы
1. **`daily_mirrors`** — дневные зеркала:
   * `day` (PK, date), `month_cluster` (`YYYY-MM`), `week_cluster` (`YYYY-MM-DD_to_YYYY-MM-DD`), `payload` (jsonb, формат Блока 5.2), `generated_at` (timestamptz).
2. **`backup_documents`** — служебные документы: `key` (`settings` | `presets`), `payload` (jsonb), `updated_at`.

### 2.3. Когда обновляется зеркало
* После каждого импорта JSON, ручного добавления/удаления записи, изменения воды, веса, целей и пресетов — для затронутых дней.
* Плановая полная пересборка всех зеркал каждые `SYNC_INTERVAL_HOURS` часов (по умолчанию 00:00, 08:00, 16:00 UTC+5) и по кнопке «Выгрузить бэкап сейчас».
* Дни без записей, воды и веса удаляются из зеркала.

---

## Блок 3. Бэкенд (Python / FastAPI)

### 3.1. Стек технологий
* Python 3.12+, FastAPI, Uvicorn, Pydantic v2.
* PostgreSQL 16 через SQLAlchemy 2.0 async + asyncpg, миграции основной БД — Alembic.
* APScheduler (`AsyncIOScheduler`) для плановых бэкапов.

### 3.2. Схема основной базы данных
1. **`user_settings`** (одна строка `id = 1`):
   * `daily_calorie_target` (int, 2200 — верхняя граница нормы / лимит)
   * `calorie_corridor_min` (int, 1900 — нижняя граница коридора нормы)
   * `maintenance_calories` (int, 2650)
   * `daily_water_target_ml` (int, 2100)
   * `protein_target_g` (130), `fat_target_g` (65), `carbs_target_g` (210), `fiber_target_g` (30)
   * `current_weight_kg` (float, обновляется по последнему замеру веса)
   * `updated_at`
2. **`nutrition_entries`**: `id` (PK), `recorded_at`, `consumed_date` (индекс), `entry_type` (`food` | `drink`), `item_name`, `amount_text`, `grams_est`, `calories`, `calories_dev` (оценочная погрешность ±ккал), `protein`, `fat`, `carbs`, `fiber`, `raw_json` (исходный объект), `created_at`.
3. **`water_logs`**: `day` (PK), `extra_ml` — вода, добавленная кнопками ±300 мл (помимо напитков).
4. **`weight_logs`**: `day` (PK), `weight_kg`.
5. **`presets`**: быстрые пресеты (название, тип, порция, граммы/мл, ккал, ±, Б/Ж/У/клетчатка).
6. **`sync_logs`**: `sync_type` (`json_import`, `manual_backup`, `scheduled_backup`, `backup_push`, `disaster_restore`), `status`, `items_processed`, `details`, `created_at`.

### 3.3. Правила расчёта
* **Жидкость дня** = сумма `grams_est` напитков + `water_logs.extra_ml`.
* **В норме** — день, где `calorie_corridor_min ≤ ккал ≤ daily_calorie_target`.
* **Стрик** — число дней подряд в норме, заканчивая выбранным днём. Уровень героя = `floor(стрик / 2) + 1`, ранг «Хранитель» со стрика 4, иначе «Путник». Ачивки — стрик 1, 2, 3, 4 дня.
* **Дефицит** — `daily_calorie_target − ккал`; эквивалент жира — 7700 ккал = 1 кг.

### 3.4. REST API
* `GET /api/dashboard/today?date=YYYY-MM-DD` — итоги дня: HP, ±, остаток, в норме ли, стрик, Б/Ж/У/клетчатка, жидкость (напитки + вода), цели и хронологический список записей.
* `GET /api/analytics/history?days=7|30` — точки по дням (ккал, ±, макросы, жидкость, `in_norm`, `in_deficit`) и сводка: среднее, дней в норме, накопленная ±, накопленный дефицит и жир, % дней в зелёной зоне.
* `GET /api/analytics/month?month=YYYY-MM` — ккал по дням месяца для календаря.
* `GET /api/settings`, `PATCH /api/settings` — цели и нормы.
* `POST /api/entries/import` — тело запроса: JSON из Блока 5.1 (объект, массив или `{"entries": [...]}`), UTF-8, до 5 МБ, до 500 записей. Валидация целиком: при любой ошибке ничего не пишется, в ответе — номер записи и поле.
* `POST /api/entries`, `DELETE /api/entries/{id}` — ручное добавление/удаление записи.
* `POST /api/water` `{date, delta_ml}` — изменить добавленную воду (не ниже 0), ответ — обновлённый дашборд.
* `GET /api/weights`, `PUT /api/weights/{date}` `{weight_kg}`, `DELETE /api/weights/{date}`.
* `GET/POST /api/presets`, `DELETE /api/presets/{id}`, `POST /api/presets/{id}/apply` `{date}` — добавить пресет в журнал выбранного дня.
* `POST /api/sync/now` — полная пересборка зеркал в резервной БД.
* `POST /api/sync/restore-all` — полное восстановление основной БД из резервной.
* `GET /api/sync/status` — последний импорт, последний бэкап, доступность резервной БД, число зеркал и записей, 5 последних операций.
* `GET /api/health` — проверка живости для Docker.
* `GET /api/auth/me` — `{enabled, authenticated}`; `POST /api/auth/login` `{username, password}` — ставит cookie сессии; `POST /api/auth/logout` — удаляет её.

---

## Блок 4. Фронтенд и мобильный UX (PWA)

### 4.1. Стек технологий
* React 18 + TypeScript + Vite, `vite-plugin-pwa` (манифест, иконки, `display: standalone`).
* Вёрстка и стили — по макету `the_base/chronicles_nutrition_tracker.html` (CSS-переменные, шрифты Cinzel + Inter), без UI-библиотек.

### 4.2. Визуальный стиль
* Тёмная «бронзовая» тема: фон `#0b0d11`, поверхности `#13171e` / `#161b23`, золото `#d9b26f`, вода `#4aa3ff`, белок `#c94a3d`, жир `#d49b3c`, углеводы `#4d8f66`, клетчатка `#55a69b`.
* Цвет HP: < 45% лимита — красный, < 75% — оранжевый, < 92% — жёлтый, иначе зелёный; превышение лимита — красный.
* Mobile-first, ширина до 440 px, нижняя панель из 5 вкладок.

### 4.3. Вкладки
1. **Журнал:** переключатель дат, бейдж стрика, карточка героя (LVL/ранг), HP-сфера с рунными кольцами, статус коридора нормы, линейная шкала HP с отметкой коридора и ±, блок гидратации с кнопками −300/+300 мл, 4 атрибута (белок, жир, углеводы, клетчатка) с целями, полоса ачивок, «Провизия дня» с удалением записей.
2. **Импорт** (заменяет чат): загрузка JSON-файлов (выбор/перетаскивание, несколько файлов), вставка JSON текстом, справка по формату, отчёт об импорте; форма целей и норм; блок резервной базы (записей, дней в зеркале, последний бэкап/импорт, кнопки «Выгрузить бэкап сейчас» и «Восстановить всю историю из резерва» с подтверждением, лог 5 операций).
3. **Аналитика:** 7/30 дней, карточки сводки, столбчатый график HP с линией лимита, график гидратации, календарь месяца, детали выбранного дня, ачивки.
4. **Вес:** запись замера на дату, графики «Календарный» (по реальным датам) и «Динамика» (равномерно), календарь замеров.
5. **Пресеты:** создание (название, HP, Б/Ж/У, мл для напитков), добавление в журнал выбранного дня одним нажатием, удаление.

---

## Блок 5. Форматы JSON и восстановление

### 5.1. Стандартный формат входящей записи
```json
{
  "id": "2026-12-17_00-17-05_1",
  "recorded_at": "2026-12-17T00:17:05+05:00",
  "consumed_date": "2026-12-17",
  "entry_type": "drink",
  "item_name": "Молоко 6%",
  "amount_text": "~50 мл",
  "grams_est": 50,
  "calories": 42,
  "calories_dev": 5,
  "protein": 1.4,
  "fat": 3.0,
  "carbs": 2.4,
  "fiber": 0
}
```
* Обязательные поля: `recorded_at`, `entry_type`, `item_name`, `calories`.
* Необязательные: `id` (выдаётся сервисом), `consumed_date` (по умолчанию — дата `recorded_at` в UTC+5), `amount_text`, `grams_est` (для напитков — мл), `calories_dev`, `protein`, `fat`, `carbs`, `fiber` (по умолчанию 0).
* Неизвестные поля игнорируются. Файл может содержать один объект, массив объектов или `{"entries": [...]}` — так же импортируется и дневное зеркало из Блока 5.2.

### 5.2. Формат дневного зеркала (`daily_mirrors.payload`)
```json
{
  "backup_version": "2.0",
  "generated_at": "2026-12-17T16:00:02+05:00",
  "date": "2026-12-17",
  "month_cluster": "2026-12",
  "week_cluster": "2026-12-17_to_2026-12-23",
  "targets": {
    "daily_calorie_target": 2200,
    "calorie_corridor_min": 1900,
    "maintenance_calories": 2650,
    "daily_water_target_ml": 2100,
    "protein_target_g": 130,
    "fat_target_g": 65,
    "carbs_target_g": 210,
    "fiber_target_g": 30
  },
  "summary": {
    "total_calories": 42,
    "total_calories_dev": 5,
    "total_protein": 1.4,
    "total_fat": 3.0,
    "total_carbs": 2.4,
    "total_fiber": 0,
    "drinks_ml": 50,
    "water_extra_ml": 300,
    "total_liquid_ml": 350,
    "deficit_vs_target": 2158,
    "deficit_vs_maintenance": 2608
  },
  "water_extra_ml": 300,
  "weight_kg": 94.6,
  "entries": [ { "...": "записи в формате 5.1 с заполненными id и consumed_date" } ]
}
```

### 5.3. Полное восстановление (`POST /api/sync/restore-all`)
1. Бэкенд читает все `daily_mirrors` в хронологическом порядке и документы `settings` / `presets`.
2. Если резервная БД пуста — операция прерывается, основная БД не трогается.
3. Иначе записи, вода и вес в основной БД удаляются и вставляются заново из зеркал (`ON CONFLICT (id) DO UPDATE`); пресеты заменяются; цели берутся из документа `settings`, а при его отсутствии — из самого свежего зеркала.
4. При старте бэкенда с пустой основной БД и непустой резервной восстановление запускается автоматически.

---

## Блок 6. Деплой и инфраструктура (Docker Compose)

### 6.1. Структура репозитория
```text
nutrition-tracker/
├── backend/
│   ├── app/
│   │   ├── api/            # Роуты FastAPI
│   │   ├── core/           # Конфиг, часовой пояс UTC+5, недельные кластеры
│   │   ├── db/             # Модели основной БД, сессии, модели резервной БД
│   │   ├── schemas/        # Pydantic-схемы (формат JSON)
│   │   ├── services/       # json_import, mirror (бэкап/restore), calculator, repository
│   │   └── main.py         # Точка входа и APScheduler
│   ├── alembic/            # Миграции основной БД
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/               # React PWA (Vite), Dockerfile: Node build -> Nginx
├── deploy/                 # Автодеплой на сервер: скрипт и systemd-таймер
├── the_base/               # Исходный HTML-макет и первоначальное ТЗ
├── .env.example
└── docker-compose.yml
```

### 6.2. `docker-compose.yml`
Поднимается одной командой `docker compose up -d --build`, 4 сервиса:
1. **`db`** — основная БД (`postgres:16-alpine`, volume `pg_data`, healthcheck `pg_isready`).
2. **`backup_db`** — резервная БД (`postgres:16-alpine`, volume `pg_backup_data`, healthcheck).
3. **`backend`** — при старте прогоняет `alembic upgrade head`, стартует после готовности обеих БД, healthcheck `/api/health`.
4. **`frontend`** (Nginx) — раздаёт статику PWA и проксирует `/api/*` на `backend:8000`, порт `8080` (адрес привязки — `FRONTEND_BIND`, по умолчанию `0.0.0.0`).
5. **`caddy`** — только в профиле `https` (`COMPOSE_PROFILES=https`): слушает 80/443, сам получает и продлевает сертификат Let's Encrypt для `SITE_DOMAIN`, перенаправляет HTTP на HTTPS и проксирует на `frontend`. Сертификаты хранятся в volume `caddy_data`.

У всех сервисов `restart: unless-stopped`, поэтому стек поднимается сам после перезагрузки сервера.

### 6.3. Переменные окружения (`.env`)
```env
TZ=Asia/Qyzylorda
DATABASE_URL=postgresql+asyncpg://nutrition_user:strong_password@db:5432/nutrition_db
BACKUP_DATABASE_URL=postgresql+asyncpg://backup_user:backup_password@backup_db:5432/nutrition_backups
SYNC_INTERVAL_HOURS=8
AUTH_USERNAME=admin
AUTH_PASSWORD=            # пусто — вход отключён
AUTH_SESSION_DAYS=30
AUTH_COOKIE_SECURE=false  # true, когда сайт работает по HTTPS
# Только на сервере:
COMPOSE_PROFILES=https
SITE_DOMAIN=155-212-173-226.sslip.io
FRONTEND_BIND=127.0.0.1
```

### 6.4. Автодеплой
Сервер сам подтягивает изменения из ветки `main`, входящие вебхуки и ключи в GitHub не нужны.
* Репозиторий лежит в `/opt/nutrition-tracker`, `.env` там же (права `600`, в git не попадает).
* Таймер `nutrition-autodeploy.timer` каждые 30 секунд запускает `/usr/local/bin/nutrition-autodeploy`: `git fetch`, и если `origin/main` новее последнего успешного деплоя — `git reset --hard` и `docker compose up -d --build`.
* Хеш успешно задеплоенного коммита хранится в `/var/lib/nutrition-autodeploy/deployed`; при ошибке сборки он не обновляется, и попытка повторится на следующем тике.
* Первичная установка: `sudo bash deploy/install.sh`. Логи: `journalctl -u nutrition-autodeploy -f`. Принудительный передеплой: `sudo nutrition-autodeploy --force`.
* После изменения файлов в `deploy/` нужно повторно запустить `deploy/install.sh` на сервере.
