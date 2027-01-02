<p align="center">
  <img src="assets/preview.png" alt="dot-omni — Локальный MCP-шлюз для ChatGPT Dots" width="100%" />
</p>

<h1 align="center">dot-omni</h1>

<p align="center">
  <strong>Сверхлёгкий локальный MCP и OpenAI-совместимый шлюз для OpenAI ChatGPT Dots.</strong><br />
  Подключайте личного ChatGPT Dot к Claude Desktop, Claude Code, Cursor, Windsurf, Codex, Orca, Cline, BB, OpenAI SDK или терминалу — <strong>за $0 API-кредитов</strong> и <strong>с 0 обязательных зависимостей</strong>.
</p>

<p align="center">
  <a href="https://github.com/HexCine/dot-omni/releases/latest"><img src="https://img.shields.io/badge/Release-v0.4.2-f2efe9?style=flat-square" alt="Release v0.4.2" /></a>
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/%D0%97%D0%B0%D0%B2%D0%B8%D1%81%D0%B8%D0%BC%D0%BE%D1%81%D1%82%D0%B8-0%20(stdlib)-3fb97a?style=flat-square" alt="0 зависимостей" />
  <img src="https://img.shields.io/badge/%D0%9E%D0%97%D0%A3%20%D0%B2%20%D0%BF%D1%80%D0%BE%D1%81%D1%82%D0%BE%D0%B5-~2%20%D0%9C%D0%91-e05a36?style=flat-square" alt="~2 МБ ОЗУ" />
  <img src="https://img.shields.io/badge/OpenAI%20API-%240-e6b44c?style=flat-square" alt="$0 API-кредитов" />
  <img src="https://img.shields.io/badge/%D0%A2%D0%B5%D1%81%D1%82%D1%8B-22%2F22%20OK-3fb97a?style=flat-square" alt="22/22 тестов" />
  <img src="https://img.shields.io/badge/License-MIT-95a0b3?style=flat-square" alt="MIT License" />
  <a href="https://glama.ai/mcp/servers/HexCine/dot-omni"><img src="https://glama.ai/mcp/servers/HexCine/dot-omni/badges/score.svg" alt="Карточка dot-omni на Glama" /></a>
</p>

<p align="center">
  <a href="README.md">English</a> · <strong>Русская версия</strong> · <a href="#настройка-за-1-минуту">Быстрый старт</a> · <a href="#полный-набор-инструментов">Инструменты</a> · <a href="#стек-технологий-и-языки">Стек и языки</a> · <a href="#частые-вопросы">FAQ</a> · <a href="SECURITY.md">Безопасность</a>
</p>

---

## Почему `dot-omni`?

- **Официальный MCP Events, а не парсинг браузера** — работает тихо в фоне без открытой вкладки браузера, без Playwright и без Electron.
- **Минимальная нагрузка (~2 МБ ОЗУ в простое)** — чистая стандартная библиотека Python 3.11+ и SQLite WAL, с автоочисткой старых бинарных вложений через 7 дней.
- **Защита лимитов «только Dot» (`dot_only_mode: true`)** — по умолчанию принудительно передаёт `pure_reasoning` и `quota_policy: "dot_only"`, чтобы Dot отвечал строго в рамках собственной разговорной квоты и не тратил общий лимит Codex / ChatGPT Work.
- **Настоящая мультимодальность** — передавайте скриншоты (`Ctrl+V` или `--clip`), фото, PDF (включая сканы!), `.docx`, `.xlsx`, `.pptx`, `.odt` и код прямо в нативное MCP-зрение Dot (`type: "image"`).
- **Настройка за 1 минуту и дружит с VPN / TUN из коробки** — интерактивный мастер, встроенный RU/EN дашборд с живой проверкой HTTPS-туннеля, работа из коробки с **Fake-IP TUN** (sing-box / Clash / Nekoray / Mihomo) и системным прокси ОС, автопрописка клиентов (`--write`) и автозапуск в ОС.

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
```bash
# Или установка напрямую через pip (0 сторонних пакетов):
pip install git+https://github.com/HexCine/dot-omni.git
dot-omni setup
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

### Шаг 4 — Опционально: научить Dot самому читать локальные папки (read-only, $0 квоты Work/Codex)
Чтобы Dot сам смотрел твои заметки, код, скриншоты, PDF и Office-файлы и **не просил присылать всё вручную**:
1. Открой **`http://127.0.0.1:8765/`** → карточка **4. База и Workspace** → вставь путь к папке и нажми **`+ Add`** (или в терминале: `python -m dot_omni workspace add ./my-project`).
2. **Только один раз** после добавления самой первой папки: открой **ChatGPT → Настройки плагинов → `dot-omni`** и нажми **Обновить инструменты** — ChatGPT подхватит `dot_workspace_list`, `dot_workspace_read` и `dot_workspace_search`.
3. Готово! Все следующие папки подключаются и отключаются **на лету — без перезапуска `dot-omni` и без повторного обновления в ChatGPT**. Секреты (`.env*`, ключи, `config.json`, базы `.sqlite*`/`.db`, бинарники) всегда жёстко заблокированы.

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
- **Всегда доступны:** `dot_poll_tasks`, `dot_get_task`, `dot_get_attachment`, `dot_list_threads`, `dot_get_thread_history`, `dot_search_history`, `dot_progress`, `dot_save_artifact`, `dot_reply`.
- **Опциональный read-only доступ к локальным папкам** (выключен по умолчанию; подключается на лету без перезапуска в Дашборде или через `dot-omni workspace add ./project`): `dot_workspace_list` (дерево папок + `max_depth` + `glob`), `dot_workspace_read` (постраничное чтение текста до 8 МБ + нативное зрение для картинок + PDF/Office), `dot_workspace_search` (`glob` + поиск по файлам до 2 МБ) — позволяет Dot самостоятельно смотреть файлы и скриншоты даже в `pure_reasoning` без траты лимита Work/Codex (с жёсткой блокировкой `.env`, `*.key`, `*.pem`, секретов, БД, бинарников и выхода за пределы папки).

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

## Стек технологий и языки

Весь код `dot-omni` намеренно компактный (~11 модулей, ~2 200 строк) и **не требует ни одной сторонней библиотеки**, поэтому любой разработчик может полностью проаудировать исходники за 10 минут перед запуском:

| Слой | Язык / стандарт | Роль в `dot-omni` |
|---|---|---|
| **Ядро шлюза и MCP-движок** | **Python 3.11+ (только stdlib, 99.2%)** | `http.server.ThreadingHTTPServer`, `hmac`/`hashlib` (Standard Webhooks HMAC-SHA256), `ipaddress`/`ssl`/`socket` (SSRF-фильтрация публичных IP), `zipfile` + `xml.etree` (парсинг Office без зависимостей), офлайн-тесты `unittest` |
| **Локальное хранилище** | **SQL (SQLite WAL)** | Встроенная локальная БД (`~/.dot-omni/dot_omni.sqlite3`) для задач, веток, подписок и автоочистки старых вложений через 7 дней |
| **Веб-дашборд** | **HTML5, CSS3, Vanilla JavaScript** | Автономный UI без CDN и сборщиков строго на `127.0.0.1` с переключением RU/EN, вставкой скриншотов `Ctrl+V`, живым тестом туннеля и CSRF-nonce |
| **Установщики и автозапуск** | **PowerShell, Bash, Batch** | Установка в 1 команду (`install.ps1`, `install.sh`, `Start-dot-omni.cmd`) + нативный автозапуск ОС (Планировщик Windows / LaunchAgent / `systemd`) |
| **Протоколы и API** | **JSON-RPC 2.0, MCP Events, OpenAI HTTP/SSE** | Официальный OpenAI MCP Events (`/dot/mcp/<секрет>`), клиентский MCP (`/mcp`, `mcp-stdio`) и OpenAI `/v1/chat/completions` |

*Опциональные ускорители (подхватываются автоматически, если стоят в системе, но не обязательны):* `Pillow` (сжимает 4K-скриншоты >1.2 МБ в чёткий JPEG `<=1600px`) и `PyMuPDF` / `pypdf` (извлечение текста PDF и рендер сканов для зрения Dot).

---

## Частые вопросы

<details>
<summary><strong>Это парсинг браузера или «серый» обход?</strong></summary>
Нет. <code>dot-omni</code> не трогает вкладки браузера, cookies или DOM сайта ChatGPT. Он реализует официальный протокол <strong>OpenAI MCP Events</strong> (<code>events/list</code>, <code>events/subscribe</code>, <code>events/unsubscribe</code>, Standard Webhooks HMAC-SHA256) через встроенные пользовательские MCP-плагины ChatGPT.
</details>

<details>
<summary><strong>Тратятся ли платные кредиты OpenAI API или общий лимит Codex / ChatGPT Work?</strong></summary>
Платный OpenAI API-ключ не нужен и никогда не вызывается (<strong>$0 за API</strong>). По умолчанию включён <code>dot_only_mode: true</code>, который передаёт <code>pure_reasoning</code> и <code>quota_policy: "dot_only"</code>, чтобы Dot отвечал строго внутри своей разговорной квоты.
</details>

<details>
<summary><strong>Не открывает ли туннель мой компьютер наружу?</strong></summary>
Нет. Сервер слушает строго loopback (<code>127.0.0.1</code>). Снаружи через туннель принимается <strong>только</strong> секретный путь <code>POST /dot/mcp/&lt;192-битный-токен&gt;</code> — все локальные маршруты (<code>/</code>, <code>/health</code>, <code>/mcp</code>, <code>/api/*</code>, <code>/v1/*</code>, <code>/dashboard/*</code> и обычный <code>/dot/mcp</code>) возвращают <code>403 Forbidden</code>. Доступ к локальным папкам выключен по умолчанию (<code>workspace_roots: []</code>).
</details>

<details>
<summary><strong>Сколько живёт подписка Dot и как её продлевать?</strong></summary>
По умолчанию 7 дней (настраивается через <code>ttlMs</code>). Дашборд и <code>dot-omni doctor</code> показывают остаток часов и заранее предупреждают, когда остаётся &lt;24 часов — продление занимает 1 клик.
</details>

<details>
<summary><strong>В ChatGPT пишет «Не удалось обновить приложение» или туннель отдаёт HTTP 502?</strong></summary>
Открой <code>http://127.0.0.1:8765/</code> и нажми <strong>Проверить URL</strong> в шаге 2:
<ul>
  <li>Если используется <strong>Serveo</strong> и процесс был принудительно убит, Serveo может держать старый субдомен занятым 5–15 минут (<code>remote port forwarding failed for listen port 80</code>). <code>dot-omni</code> сам переподключается с мягкой паузой — дождись зелёного <code>OK</code> в шаге 2 и снова нажми <strong>Обновить инструменты</strong> в ChatGPT.</li>
  <li>Чтобы этого не происходило при перезапуске, всегда останавливай шлюз штатной командой <code>python -m dot_omni stop</code> — она корректно закрывает SSH-туннель перед выходом.</li>
  <li>Для полностью постоянного HTTPS-адреса без таймаутов Serveo выбери <strong>Tailscale Funnel</strong> в <code>dot-omni setup</code>.</li>
</ul>
</details>

<details>
<summary><strong>Dot всё ещё просит вручную присылать файлы или историю прошлых чатов?</strong></summary>
Проверь 3 вещи: (1) в шаге 4 дашборда добавлена хотя бы одна папка (или через <code>dot-omni workspace add &lt;путь&gt;</code>), (2) после подключения первой папки ты один раз нажал <strong>Обновить инструменты</strong> в ChatGPT → Плагины → <code>dot-omni</code>, (3) ты отправил Dot обновлённый <strong>Промпт подписки</strong> из дашборда (он объясняет Dot, что локальные read-only MCP-инструменты не тратят общий лимит Work/Codex).
</details>

---

## Безопасность, вклад и тесты

- **Безопасность:** подробная модель угроз и защиты — в [SECURITY.md](SECURITY.md).
- **История версий и участие:** [CHANGELOG.md](CHANGELOG.md) и [CONTRIBUTING.md](CONTRIBUTING.md).
- **Запуск тестов (0 зависимостей):**
  ```bash
  python -B -X utf8 -m unittest discover -s tests -v
  ```

## Лицензия

MIT — см. [LICENSE](LICENSE). Автор: [HexCine](https://github.com/HexCine). Независимый open-source проект, не аффилированный с OpenAI.
