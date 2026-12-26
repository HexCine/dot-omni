<p align="center">
  <img src="assets/preview.png" alt="dot-omni — Локальный MCP-шлюз для ChatGPT Dots" width="100%" />
</p>

<h1 align="center">dot-omni</h1>

<p align="center">
  <strong>Сверхлёгкий локальный MCP и OpenAI-совместимый шлюз для OpenAI ChatGPT Dots.</strong><br />
  Подключайте личного ChatGPT Dot к Claude Desktop, Claude Code, Cursor, Windsurf, Codex, Orca, Cline, BB, OpenAI SDK или терминалу — <strong>за $0 API-кредитов</strong> и <strong>с 0 обязательных зависимостей</strong>.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/%D0%97%D0%B0%D0%B2%D0%B8%D1%81%D0%B8%D0%BC%D0%BE%D1%81%D1%82%D0%B8-0%20(stdlib)-3fb97a?style=flat-square" alt="0 зависимостей" />
  <img src="https://img.shields.io/badge/%D0%9E%D0%97%D0%A3%20%D0%B2%20%D0%BF%D1%80%D0%BE%D1%81%D1%82%D0%BE%D0%B5-~2%20%D0%9C%D0%91-e05a36?style=flat-square" alt="~2 МБ ОЗУ" />
  <img src="https://img.shields.io/badge/OpenAI%20API-%240-e6b44c?style=flat-square" alt="$0 API-кредитов" />
  <img src="https://img.shields.io/badge/%D0%9F%D1%80%D0%BE%D1%82%D0%BE%D0%BA%D0%BE%D0%BB-Official%20MCP%20Events-6366f1?style=flat-square" alt="Official MCP Events" />
  <img src="https://img.shields.io/badge/License-MIT-95a0b3?style=flat-square" alt="MIT License" />
</p>

<p align="center">
  <a href="README.md">English</a> · <strong>Русская версия</strong> · <a href="#настройка-за-1-минуту">Быстрый старт</a> · <a href="#полный-набор-инструментов">Инструменты</a> · <a href="SECURITY.md">Безопасность</a>
</p>

---

## Почему `dot-omni`?

- **Официальный MCP Events, а не парсинг браузера** — работает тихо в фоне без открытой вкладки браузера, без Playwright и без Electron.
- **Минимальная нагрузка (~2 МБ ОЗУ в простое)** — чистая стандартная библиотека Python 3.11+ и SQLite WAL, с автоочисткой старых бинарных вложений через 7 дней.
- **Защита лимитов «только Dot» (`dot_only_mode: true`)** — по умолчанию принудительно передаёт `pure_reasoning` и `quota_policy: "dot_only"`, чтобы Dot отвечал строго в рамках собственной разговорной квоты и не тратил общий лимит Codex / ChatGPT Work.
- **Настоящая мультимодальность** — передавайте скриншоты (`Ctrl+V` или `--clip`), фото, PDF (включая сканы!), `.docx`, `.xlsx`, `.pptx`, `.odt` и код прямо в нативное MCP-зрение Dot (`type: "image"`).
- **Настройка за 1 минуту** — интерактивный мастер, встроенный RU/EN дашборд с живой проверкой HTTPS-туннеля, автопрописка клиентов (`--write`) и автозапуск в ОС.

| Подход | ОЗУ в простое | ОЗУ под нагрузкой | Зависимости | Нужна вкладка браузера? |
|---|---:|---:|---|---|
| **dot-omni** (+ SSH-туннель) | **~2 МБ** | **~18 МБ** | **0** (Python 3.11+ stdlib) | Нет |
| Node / Electron / Playwright мосты | 250–600 МБ | 400–900 МБ | Node + Chromium | Часто да |
| Docker-шлюзы | 500+ МБ | 800+ МБ | Docker Engine + VM | Нет |

---

## Встроенный локальный дашборд (без CDN)

Откройте **`http://127.0.0.1:8765/`** — 4-шаговый визуальный чеклист настройки, кнопка живой проверки публичного URL, переключатель **RU / EN**, мультидиалог с ветками памяти (`Ctrl+V` для скриншотов и drag-and-drop файлов) и скачивание файлов-артефактов от Dot в 1 клик:

<p align="center">
  <img src="assets/dashboard-preview.png" alt="Встроенный дашборд dot-omni" width="100%" />
</p>

---

## Настройка за 1 минуту

### Шаг 1 — Скачайте и запустите мастер настройки
```powershell
# Windows (PowerShell):
git clone https://github.com/HexCine/dot-omni.git
cd dot-omni
.\install.ps1
```
```bash
# macOS / Linux:
git clone https://github.com/HexCine/dot-omni.git
cd dot-omni
bash install.sh
```
Мастер сам определит ОС, доступные туннели (**Serveo SSH**, **Tailscale Funnel**, **Cloudflare Quick Tunnel** или **OpenAI tunnel-client**) и установленные AI-клиенты, сгенерирует SSH-ключ для Serveo ($0 постоянный субдомен), включит `dot_only_mode: true` и выдаст готовую ссылку для ChatGPT.

### Шаг 2 — Запустите шлюз + туннель и откройте дашборд
```bash
python -m dot_omni start

# Опционально: автозапуск при каждом входе в систему (Windows / macOS / Linux)
python -m dot_omni autostart install
```

### Шаг 3 — Подключите в ChatGPT и подпишите Dot
1. Откройте **`http://127.0.0.1:8765/`** и нажмите **Проверить URL** (Шаг 2), чтобы убедиться, что публичный HTTPS-туннель доступен.
2. Нажмите **Скопировать URL**, затем в **ChatGPT → Плагины → Добавить → Добавить пользовательский сервер MCP**:
   - **Подключение:** `URL-адрес сервера` → вставьте `https://.../dot/mcp/<секрет>`
   - **Аутентификация:** `Без аутентификации` (`None`)
   - Нажмите **Создать** → **Подключить**.
3. Нажмите **Промпт подписки** в дашборде и один раз отправьте его своему Dot. Готово!

---

## Подключение к любому AI-клиенту одной командой

```bash
# Автоматически прописать конфиг (с резервной копией .bak):
python -m dot_omni connect claude-desktop --write
python -m dot_omni connect claude-code --write
python -m dot_omni connect cursor --write
python -m dot_omni connect windsurf --write
python -m dot_omni connect codex --write

# Вывести конфиги для Orca, Cline, BB, OpenAI SDK или всех сразу:
python -m dot_omni connect all
```

---

## Полный набор инструментов

### 10 клиентских MCP-инструментов (`/mcp` и `mcp-stdio`)
| Инструмент | Что делает |
|---|---|
| `dots_ask` | Запрос в Dot с памятью ветки (`thread_id`), `system_prompt`, файлами/скриншотами (`file_paths`, `attachments`), синхронно или асинхронно |
| `dots_second_opinion` | Независимое структурированное ревью (`architecture`, `security`, `ux`, `bugs`, `strategy`, `critique`) по коду, диффу, плану или скриншоту |
| `dots_batch_ask` | Параллельная отправка до 5 независимых задач в Dot с ожиданием всех ответов |
| `dots_reply` | Уточнение по существующему `request_id` — **с поддержкой новых скриншотов и файлов** |
| `dots_thread_history` | Список активных веток или полная история диалога по `thread_id` |
| `dots_get_files` | Получение и сохранение на диск файлов-артефактов, которые вернул Dot |
| `dots_search` | Быстрый поиск по локальной истории вопросов и ответов Dot |
| `dots_status` / `dots_list` / `dots_cancel` | Проверка прогресса, фильтрация задач по ветке/статусу, отмена |

### Нативные MCP Prompts (слэш-команды) и Resources
- **Prompts:** `ask-dot`, `dot-code-review`, `dot-ui-critique`, `dot-brainstorm`
- **Resources:** `dot-omni://status`, `dot-omni://tasks/recent`, `dot-omni://threads`, `dot-omni://tasks/{request_id}`

### Инструменты на стороне Dot (`/dot/mcp/<секрет>`)
- **Всегда доступны:** `dot_poll_tasks`, `dot_get_task`, `dot_get_attachment`, `dot_get_thread_history`, `dot_search_history`, `dot_progress`, `dot_save_artifact`, `dot_reply`.
- **Опциональный read-only доступ к папке проекта** (выключен по умолчанию; включается явно через `dot-omni workspace add ./project`): `dot_workspace_list`, `dot_workspace_read`, `dot_workspace_search` — позволяет Dot читать код внутри разрешённой папки даже в `pure_reasoning` (с жёсткой блокировкой `.env`, `*.key`, `*.pem`, секретов и выхода за пределы папки).

---

## Фишки CLI для ежедневной работы

```bash
# Отправить скриншот или текст прямо из буфера обмена ОС:
python -m dot_omni ask "Что не так с этим экраном?" --clip

# Прогнать git diff через независимое баг-ревью Dot:
git diff | python -m dot_omni ask --opinion bugs --stdin

# Интерактивный мультидиалог в терминале (/attach, /clip, /new, /history, /export):
python -m dot_omni chat --thread design-sprint

# Сохранить артефакты от Dot или экспортировать ветку в Markdown:
python -m dot_omni ask "Напиши чистый CHANGELOG" --save-dir ./out
python -m dot_omni export design-sprint --out notes.md

# Полная диагностика + живая проверка публичного HTTPS-туннеля:
python -m dot_omni doctor
```

<details>
<summary><strong>Архитектура, мультимодальность и пример OpenAI Python SDK</strong></summary>

```text
[Claude Desktop / Claude Code / Cursor / Windsurf / Codex / Orca / BB / CLI / OpenAI SDK]
          │  mcp-stdio  |  Streamable-HTTP /mcp  |  /v1/chat/completions  |  /api/messages
          ▼
    dot-omni (127.0.0.1:8765 · Python 3.11+ stdlib · SQLite WAL · ~2 МБ ОЗУ)
          │  /dot/mcp/<192-битный-секрет> (Official MCP Events + нативное зрение и файлы)
          ▼
    Бесплатный HTTPS-туннель (Serveo SSH / Tailscale Funnel / Cloudflare / OpenAI tunnel-client)
          ▼
    ChatGPT Dot (pure_reasoning по умолчанию · зрение · ответ через dot_reply)
```

- **Картинки (`PNG`, `JPEG`, `WebP`, `GIF`):** нативные MCP vision-блоки (`type: "image"`), при наличии `Pillow` тяжёлые 4K-скриншоты `> 1.2 МБ` автоматически сжимаются до чёткого `<= 1600px` JPEG.
- **Документы Office (`.docx`, `.xlsx`, `.pptx`, `.odt`):** чистый Python stdlib (0 зависимостей).
- **PDF:** `PyMuPDF` / `pypdf` извлекает текст и рендерит **сканы без текста** в картинки для зрения Dot.

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8765/v1", api_key="<api_key из ~/.dot-omni/config.json>")
resp = client.chat.completions.create(
    model="dot-reasoning",
    messages=[{"role": "user", "content": "Сделай разбор этой архитектуры в 5 пунктах"}],
)
print(resp.choices[0].message.content)
```

</details>

---

## Безопасность и тесты

- **Только `127.0.0.1`**, изоляция публичного туннеля (`403` на всех локальных маршрутах кроме `/dot/mcp/<192-битный-секрет>`), подписи Standard Webhooks **HMAC-SHA256**, защита от SSRF и CSRF, opt-in read-only песочница workspace. Подробнее — в [SECURITY.md](SECURITY.md).
- Запуск тестов:
  ```bash
  python -B -X utf8 -m unittest discover -s tests -v
  ```

## Лицензия

MIT — см. [LICENSE](LICENSE). Независимый open-source проект, не аффилированный с OpenAI.
