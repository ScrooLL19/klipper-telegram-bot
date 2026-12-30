# AGENTS.md — klipper-telegram-bot

## Что это
- Telegram-бот + Telegram Mini App для Klipper/Moonraker (Creality K2 Plus/Combo + CFS). Живёт на самом принтере: OpenWrt/busybox, Linux.
- Только stdlib Python 3: без pip и сторонних библиотек, на принтере нет curl/wget (`fetch.py` — чистый python-загрузчик). Новые зависимости не добавлять.
- Комментарии и docstrings в коде — двуязычные RU/EN, UTF-8.

## Структура
- `printer_tg_bot.py` (~250 KB, single file) — бот, HTTP-сервер Mini App и цикл мониторинга. Внутри размечен секциями `# ==== N. ... ====` (1. конфиг … 11. web-сервер `WebAppHandler` … 12. основной цикл).
- `webapp.html` — single-page UI Mini App, переводы через `data-i18n`.
- `config.ini` — дефолты; на принтере пользователем НЕ перезаписывается обновлениями. `secrets.ini`, `printer_state.json`, `ui_prefs.json` — пользовательские данные, вне git и вне OTA-манифеста.
- `install.sh` / `uninstall.sh` — установка/удаление на принтере (POSIX sh, строго LF).
- Вне git (локальные инструменты, не коммитить): `smoke_test.py`, `gen_manifest.py`, `backlog.txt`, `.roo/`.

## Проверка и релиз (порядок критичен)
1. `python -m py_compile printer_tg_bot.py fetch.py gen_manifest.py smoke_test.py`
2. `python smoke_test.py` — ждать `OK: N check(s) passed`. Проверяет: паритет i18n, хеши манифеста, LF, инварианты фич.
3. Релиз: поднять `version.txt` (semver, **только вверх**) И строку `VERSION = "..."` в `printer_tg_bot.py` синхронно. Забыть `VERSION` = бесконечный OTA-цикл «доступно обновление».
4. Сначала LF-файлы, потом `python gen_manifest.py` — хеши считаются по байтам рабочей копии; CRLF-манифест = sha256-несовпадение и откат у пользователя.
5. Снова `python smoke_test.py` → `git add -A && git commit -m "release: vX.Y.Z — ..." && git push origin main`.
6. Обновление на принтере делает ПОЛЬЗОВАТЕЛЬ из панели (OTA) или командой `/update`. SSH к принтеру из среды агента РАБОТАЕТ по ключу `~/.ssh/lops_pi` (`root@192.168.0.76`); деплой файлов — `scp -O` (на OpenWrt нет sftp-server), рестарт службы — `/etc/init.d/printer_tg_bot restart`. Предпочитай OTA; прямой деплой — для отладки/аварий.

## OTA
- Обновляемые файлы — только `printer_tg_bot.py` и `webapp.html`; единый список в `manifest_files.txt` (править только его).
- Понизить версию нельзя: откат = `git revert` + публикация новой версии ВЫШЕ сломанной с прежним кодом.

## Переводы строк (машина — Windows)
- `.gitattributes` держит LF; правки могут вернуть CRLF → проверять `git ls-files --eol`.
- Никогда не «нормализовать» одной строкой `open(f,'wb').write(open(f,'rb').read())` — `wb` усекает файл до чтения. Сначала прочитать в переменную, потом писать.
- Никогда не делать массовые замены в `printer_tg_bot.py` через PowerShell `Get-Content | -replace | Set-Content` — файл склеивается в одну строку. Правки — только edit-инструментом.

## Инварианты кода
- Любое «прочитать → изменить → записать» состояние — только через `mutate_state()`; прямой `load_state() → правка → save_state()` теряет данные между потоками (цикл мониторинга + Mini App).
- i18n: каждый ключ `t()`/`plural()` обязан быть в `LANG["ru"]` и `LANG["en"]`; в `webapp.html` — паритет `data-i18n`. Ломай паритет — упадёт smoke_test.
- Прокси: `http_proxy`/`https_proxy` — только для Telegram. Бот принудительно ставит `no_proxy` для `127.0.0.1/localhost/::1/trycloudflare.com`; `cloudflared` запускается без прокси-переменных (иначе Cloudflare Error 1033).
- Именованный туннель: `[cloudflare] token` (secrets.ini) + `[advanced] tunnel_url` (config.ini) → стабильный URL. Флаги `--no-autoupdate`/`--protocol` ставятся ДО субкоманды `run` (после — cloudflared падает). Реальный домен пользователя в git не коммитить — в документации только `panel.example.com`.
- Ключ панели (`[webapp] secret` в secrets.ini) генерируется один раз и переживает рестарты/OTA; не возвращать генерацию на каждый старт.
- Валюта (RUB/USD/EUR) — только подпись, суммы не пересчитываются.
- `secrets.ini` не коммитить и не выводить token ни в логи, ни в ответы.

## Ссылки
- Полная процедура выкатки/отката и накопленные «грабли»: `.roo/skills/deploy-printer-bot/SKILL.md`. Новый найденный нюанс разработки — дописать в раздел «Грабли и решения» этого файла (обязательно, по правилам репо).
- Задачи на будущее: `backlog.txt` (вне git, читается).
