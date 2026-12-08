#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Быстрые проверки проекта без запуска бота (stdlib only).

Smoke checks for the project without starting the bot (stdlib only):
  * every .py file parses;
  * RU/EN translation keys are in parity and every t("...") key exists;
  * manifest.json matches version.txt, manifest_files.txt and real hashes;
  * webapp.html has RU/EN parity and all data-i18n keys;
  * no leftover currency_rate conversion;
  * feature invariants: authenticated thumbnails, no base64 in the state,
    atomic pre-flight storage, new panel blocks;
  * shell scripts pass `sh -n` when a shell is available.

Запуск / run:  python3 smoke_test.py
"""
import ast
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
PY_FILES = ("printer_tg_bot.py", "fetch.py", "gen_manifest.py", "smoke_test.py")
errors = []
checks = 0


def ok(name):
    global checks
    checks += 1
    print("  ok   %s" % name)


def fail(name, detail):
    errors.append("%s: %s" % (name, detail))
    print("  FAIL %s: %s" % (name, detail))


def read(path):
    with io.open(os.path.join(BASE, path), encoding="utf-8") as f:
        return f.read()


def check_python():
    for name in PY_FILES:
        try:
            ast.parse(read(name))
            ok("parse %s" % name)
        except Exception as e:
            fail("parse %s" % name, e)


def check_i18n():
    tree = ast.parse(read("printer_tg_bot.py"))
    lang = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(tg, ast.Name) and tg.id == "LANG" for tg in node.targets):
            lang = ast.literal_eval(node.value)
            break
    if not isinstance(lang, dict) or "ru" not in lang or "en" not in lang:
        fail("i18n", "LANG dictionary not found")
        return
    ru, en = set(lang["ru"]), set(lang["en"])
    if ru == en:
        ok("i18n parity (%d keys)" % len(ru))
    else:
        fail("i18n parity", "ru-only %s, en-only %s"
             % (sorted(ru - en)[:5], sorted(en - ru)[:5]))

    used = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in ("t", "plural") and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)):
            used.add(node.args[0].value)
    missing = sorted(k for k in used if k not in ru or k not in en)
    if missing:
        fail("i18n used keys", "missing: %s" % missing[:10])
    else:
        ok("i18n used keys (%d)" % len(used))


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_manifest():
    try:
        with io.open(os.path.join(BASE, "manifest.json"), encoding="utf-8") as f:
            manifest = json.load(f)
        version = read("version.txt").strip()
    except Exception as e:
        fail("manifest", e)
        return
    if manifest.get("version") != version:
        fail("manifest version", "%r != version.txt %r" % (manifest.get("version"), version))
    else:
        ok("manifest version %s" % version)

    expected = None
    try:
        names = [ln.strip() for ln in read("manifest_files.txt").splitlines()
                 if ln.strip() and not ln.strip().startswith("#")]
        expected = list(dict.fromkeys(names))
    except OSError:
        pass
    files = manifest.get("files") or {}
    if expected and sorted(files) != sorted(expected):
        fail("manifest file list", "%s != manifest_files.txt %s"
             % (sorted(files), sorted(expected)))
    else:
        ok("manifest file list")

    bad = []
    for name, meta in files.items():
        path = os.path.join(BASE, name)
        if not os.path.isfile(path):
            bad.append("%s missing" % name)
            continue
        if os.path.getsize(path) != int(meta.get("size") or 0):
            bad.append("%s size" % name)
        if sha256_of(path) != meta.get("sha256"):
            bad.append("%s sha256" % name)
    if bad:
        fail("manifest hashes", ", ".join(bad) + " (run: python gen_manifest.py)")
    else:
        ok("manifest hashes (%d files)" % len(files))


def check_webapp():
    html = read("webapp.html")
    m = re.search(r"<script>(.*)</script>", html, re.S)
    script = m.group(1) if m else ""
    ru_m = re.search(r"ru:\s*\{(.*?)\n\s*\},\n\s*en:", script, re.S)
    en_m = re.search(r"en:\s*\{(.*?)\n\s*\}\n\s*\}", script, re.S)
    if not (ru_m and en_m):
        fail("webapp i18n", "I18N dictionaries not found")
        return
    kr = set(re.findall(r'"([a-z0-9_]+)"\s*:', ru_m.group(1)))
    ke = set(re.findall(r'"([a-z0-9_]+)"\s*:', en_m.group(1)))
    if kr == ke:
        ok("webapp i18n parity (%d keys)" % len(kr))
    else:
        fail("webapp i18n parity", "ru-only %s, en-only %s"
             % (sorted(kr - ke)[:5], sorted(ke - kr)[:5]))
    used = set(re.findall(r'data-i18n="([^"]+)"', html))
    missing = sorted(used - kr - ke)
    if missing:
        fail("webapp data-i18n", "missing: %s" % missing[:10])
    else:
        ok("webapp data-i18n (%d)" % len(used))


def check_currency():
    py = read("printer_tg_bot.py")
    if re.search(r"def currency_rate\(", py):
        fail("currency_rate", "conversion helper is still defined")
    else:
        ok("no currency conversion helper")
    if "currency_rate" in read("webapp.html"):
        fail("webapp currency_rate", "stale field in the panel")
    else:
        ok("no currency_rate in webapp")
    if "authQuery" in read("webapp.html"):
        fail("webapp auth", "key still passed in the URL")
    else:
        ok("panel auth uses headers")
    if "#key=%s" in py and "readApiKey" in read("webapp.html"):
        ok("panel key uses URL fragment")
    else:
        fail("panel key", "expected #key= in the menu URL and readApiKey() in the panel")
    # Смена валюты должна применяться сразу: сохранение настроек сбрасывает
    # кэш панели, а панель перезапрашивает состояние с fresh=1.
    # A currency change must apply at once: saving settings invalidates the
    # panel cache and the panel re-reads the state with fresh=1.
    html = read("webapp.html")
    if "_invalidate_panel_cache()" in py and "?fresh=1" in html and "loadState(true)" in html:
        ok("currency change bypasses the panel cache")
    else:
        fail("currency change", "expected cache invalidation and a fresh state reload")
    # Валюта хранится локально: выбор не откатывается даже без ответа сервера.
    # The currency is stored locally: the choice survives a missing server reply.
    if "function currentCurrency" in html and "localStorage.setItem(CURRENCY_KEY" in html:
        ok("currency is stored locally")
    else:
        fail("currency storage", "expected currentCurrency() and localStorage persistence")
    # Ошибки HTTP больше не выглядят как успех.
    # HTTP errors no longer look like success.
    if "async function apiFetch" in html and "r.status" in html:
        ok("api checks HTTP status")
    else:
        fail("api status", "expected apiFetch() to inspect r.ok/r.status")
    # Учёт катушек — только config.ini, переключателя в панели нет.
    # Spool tracking is config.ini only; the panel has no switch.
    if "spool-toggle" not in html and "spool_tracking" in read("config.ini"):
        ok("spool tracking is config-only")
    else:
        fail("spool tracking", "expected no #spool-toggle in the panel and a config.ini option")
    # Модалка катушки: подписи, режим взвешивания, палитра и inline-подтверждение.
    # Spool modal: labels, weigh mode, palette and inline confirmation.
    if ("spool_bad_weight" in html and "data-i18n-ph" in html
            and "confirm_short" in html and "spool_edit_title" in html):
        ok("spool modal: labels, weigh mode, inline confirm")
    else:
        fail("spool modal", "expected labels, data-i18n-ph, confirm_short and edit title")
    if '"palette": _palette_payload()' in py:
        ok("spool palette in payload")
    else:
        fail("spool palette", "expected palette in the panel payload")


def check_features():
    py = read("printer_tg_bot.py")
    html = read("webapp.html")
    # Превью модели отдаётся только авторизованным клиентам.
    # Model thumbnails are served only to authenticated clients.
    block = re.search(r'elif path == "/api/thumb":(.*?)\n\s*elif ', py, re.S)
    if block and "_check_auth" in block.group(1):
        ok("thumb endpoint requires auth")
    else:
        fail("thumb endpoint", "missing or unauthenticated")
    # В состоянии не должно быть base64-картинок (память OpenWrt).
    # The state must not contain base64 images (OpenWrt memory).
    if re.search(r"^\s*(import base64|from base64 import)|base64\.", py, re.M):
        fail("no base64 in backend", "base64 used; thumbnails must stay out of the state")
    else:
        ok("no base64 in backend")
    # Результат pre-flight пишется атомарно.
    # Pre-flight results are stored atomically.
    if re.search(r"def preflight_and_notify\(.*?mutate_state", py, re.S):
        ok("preflight uses mutate_state")
    else:
        fail("preflight state", "mutate_state not used")
    # Ключевые поля снимка панели.
    # Key panel payload fields.
    missing = [name for name in ('"job": job', '"archive":', '"maintenance_forecast":')
               if name not in py]
    if missing:
        fail("payload fields", ", ".join(missing))
    else:
        ok("payload fields (job, archive, forecast)")
    # Новые блоки интерфейса и их ключи локализации.
    # New UI blocks and their localization keys.
    absent = [el_id for el_id, key in (
        ("job-card", "job_title"), ("archive-list", "archive_title"),
        ("eff-list", "eff_title"), ("maint_forecast", "maint_forecast"))
        if el_id not in html or key not in html]
    if absent:
        fail("webapp new blocks", ", ".join(absent))
    else:
        ok("webapp new blocks (job, archive, efficiency, forecast)")
    # Карточка «Текущая печать» не дублирует стоимость: остаётся одна строка
    # «потрачено из плана», без отдельной строки про амортизацию.
    # The current-print card must not duplicate cost: keep the single
    # "spent of planned" line and drop the separate depreciation line.
    if "job_depr" in html or "job-depr" in html:
        fail("current print cost not duplicated", "depr line still present")
    else:
        ok("current print shows a single cost line")
    # Причина паузы и отчёт о возобновлении печати.
    # Pause reason and the resume report.
    pause_need = ("def get_pause_reason", "pause_started_at", "print_resumed", "pause_lasted")
    pause_absent = [name for name in pause_need if name not in py]
    if pause_absent:
        fail("pause reason / resume", ", ".join(pause_absent))
    else:
        ok("pause reason + resume notification")
    # Клик по столбцу графика: по дням отдаются модели, метры и стоимость.
    # Bar-chart click: per-day jobs, meters and cost are provided.
    chart_need_py = ("d_jobs", "days_jobs", "days_meters", "days_cost")
    chart_need_html = ("chart-info", "onChartClick", "chart_day_info")
    chart_absent = [n for n in chart_need_py if n not in py] + [n for n in chart_need_html if n not in html]
    if chart_absent:
        fail("daily chart details", ", ".join(chart_absent))
    else:
        ok("daily chart details (jobs, meters, cost on click)")
    # Камера: собственный таймер, пауза при скрытой странице, серверный кэш кадра.
    # Camera: own timer, paused when hidden, server-side frame cache.
    cam_absent = [n for n in ("_get_cam_frame", "CAM_FRAME_TTL", "_cam_cache") if n not in py]
    cam_absent += [n for n in ("CAM_INTERVAL_MS", "camActive", "visibilitychange") if n not in html]
    if cam_absent:
        fail("camera timer / frame cache", ", ".join(cam_absent))
    else:
        ok("camera timer + frame cache")
    # Склад: кнопка «Добавить» в шапке карточки и поиск по катушкам.
    # Inventory: the add button lives in the card header and search is available.
    inv_absent = [n for n in ("spool-search", "spoolQuery", "spool_not_found") if n not in html]
    if inv_absent:
        fail("inventory search / header add", ", ".join(inv_absent))
    else:
        ok("inventory search + header add button")
    # Архив: карточка модели с превью через /api/model (без 3D-вьюера).
    # Archive: model card with a preview via /api/model (no 3D viewer).
    arch_absent = [n for n in ("_handle_model", '"/api/model"', "get_file_meta_cached") if n not in py]
    arch_absent += [n for n in ("model-modal", "openModelCard", "data-archive-index") if n not in html]
    if arch_absent:
        fail("archive model card", ", ".join(arch_absent))
    else:
        ok("archive model card (preview via /api/model)")
    # 1.7.9: числовые хелперы, отсутствие модальных окон, слоты, отмена, валюта.
    # 1.7.9: numeric helpers, no modal popups, slots, cancel accounting, currency.
    missing = [n for n in ("def _as_int", "def _as_float") if n not in py]
    if missing:
        fail("numeric helpers", ", ".join(missing))
    else:
        ok("numeric helpers defined (_as_int/_as_float)")
    if re.search(r"tg\.showAlert|window\.alert|(?<![.\w])alert\(", html):
        fail("no modal popups", "alert/showAlert still present in the panel")
    else:
        ok("no modal popups (toast only)")
    slot_absent = [n for n in ("slot-modal", "openSlotModal", "assignSlotAuto", "slot-search") if n not in html]
    slot_absent += [n for n in ("spool_auto_btn", "slot_reset_done", "_handle_slot_assign") if n not in py]
    if slot_absent:
        fail("CFS slot reassignment", ", ".join(slot_absent))
    else:
        ok("CFS slot reassignment (panel + bot, auto reset)")
    if ("def calc_costs(meta, duration_sec=0, used_mm=0, allow_estimate=True)" in py
            and "allow_estimate=False" in py
            and "def record_material_usage(meta, used_mm, fname=\"\", allow_estimate=True)" in py):
        ok("cancel/error uses actual usage only")
    else:
        fail("cancel accounting", "expected the allow_estimate flag in calc_costs/record_material_usage")
    if ('DEFAULT_CURRENCY = "RUB"' in py and "ui_prefs.json" in py
            and "def load_ui_prefs" in py and "def save_ui_prefs" in py):
        ok("currency defaults to RUB + ui_prefs persistence")
    else:
        fail("currency persistence", "expected RUB default and ui_prefs.json")
    # 1.7.10: отмена не считается браком; отдельного сброса брака больше нет.
    # 1.7.10: a cancel is not waste; the separate waste reset is gone.
    leftover = [n for n in ("_handle_waste_reset", "/resetwaste", "/api/waste/reset",
                            "btn-reset-waste", "resetWaste")
                if n in py or n in html]
    if leftover:
        fail("no waste reset leftovers", ", ".join(leftover))
    else:
        ok("waste reset controls removed (bot + panel)")
    waste_ok = (re.search(r'if state == "error":\s*\n\s*record_waste\(', py)
                and re.search(r'if status == "error":\s*\n\s*record_waste\(', py)
                and "cancel_used" in py)
    if waste_ok:
        ok("cancel is not counted as waste (error only)")
    else:
        fail("cancel vs waste", "record_waste must run only for state/status == error")
    # 1.7.11: статистика — брак в сводке, проценты доната, порядок и ResizeObserver.
    # 1.7.11: stats — waste row, donut %, card order and ResizeObserver.
    b20 = [n for n in ("stats_waste", "donutState", "setupChartResize",
                       "ResizeObserver", "eff_scope", "eff_none") if n not in html]
    if b20:
        fail("stats improvements", ", ".join(b20))
    elif html.index('id="bar-chart"') > html.index('id="donut-chart"'):
        fail("stats order", "daily chart should come before the material donut")
    else:
        ok("stats: waste row, donut %, order, resize observer")
    # 1.7.12: карточка печати отделена от камеры, есть полный экран,
    # подтверждение «Стоп» и состояние света в снимке.
    # 1.7.12: the print card is split from the camera, fullscreen, stop confirm
    # and the light state in the payload.
    b18 = [n for n in ("print_progress_title", "btn-cam-full", "toggleCamFull",
                       "confirm_stop", "applyLightState") if n not in html]
    if '"light_on": bool(st.get("light_on", False))' not in py:
        b18.append('payload light_on')
    if b18:
        fail("printer card split / fullscreen / stop confirm", ", ".join(b18))
    else:
        ok("printer: split cards, fullscreen, stop confirm, light state")
    # 1.7.13: склад — без дубля активной катушки, CFS скрывается,
    # бейдж слота и тач-цели не меньше 44 px.
    # 1.7.13: inventory — no duplicate active spool, CFS hidden,
    # slot badge and 44 px touch targets.
    b19 = [n for n in ("cfs-card", "active-spool-card", "slot-badge", "slotBySpool")
           if n not in html]
    if "min-height: 44px" not in html:
        b19.append("44px touch targets")
    if b19:
        fail("inventory polish", ", ".join(b19))
    else:
        ok("inventory: no duplicate, CFS hidden, slot badge, 44px targets")
    # 1.7.13: настройки — разделы, автосохранение по change, полоса прогресса.
    # 1.7.13: settings — sections, autosave on change, update progress bar.
    b21 = [n for n in ("section-title", "settings_sec_app", "update-bar",
                       "setUpdateProgress", "UPDATE_STAGE_PCT") if n not in html]
    if "el.addEventListener('change', () => {" not in html:
        b21.append("autosave on change")
    if b21:
        fail("settings improvements", ", ".join(b21))
    else:
        ok("settings: sections, autosave on change, update progress")
    # 1.7.14: слот показывает уточнённую катушку, привязка живёт по spool_id и
    # снимается, когда сенсор CFS меняет цвет (катушку заменили);
    # архив не оценивает расход и различает статусы.
    # 1.7.14: the slot shows the assigned spool; the binding lives by spool_id
    # and resets when the CFS sensor colour changes (the spool was swapped);
    # the archive never estimates usage and splits statuses.
    b22 = []
    if "cfs_note" not in py or "cfs_note" not in html:
        b22.append("cfs_note")
    if "def _slot_override_stale" not in py or "prune_stale_slot_overrides" not in py:
        b22.append("stale slot override reset")
    if "calc_costs(meta, dur, used_mm, allow_estimate=False)" not in py:
        b22.append("archive cost estimate")
    b22 += [n for n in ("archiveIcon", "archive_current", "archive_rows") if n not in html and n not in py]
    if b22:
        fail("cfs/archive fixes", ", ".join(b22))
    else:
        ok("cfs shows assigned spool, archive statuses split")
    # 1.7.15: цвет катушки синхронизирован с названием; журнал брака
    # позволяет отменить только последнюю запись.
    # 1.7.15: the spool colour is synced with its name; the waste log allows
    # undoing the last entry only.
    b23 = []
    if "def hex_from_color_name" not in py:
        b23.append("hex_from_color_name")
    if 'hex_from_color_name(sp.get("name") or "")' not in py:
        b23.append("state migration for hex")
    if "def _handle_waste_undo" not in py or '"/api/waste/undo"' not in py:
        b23.append("waste undo endpoint")
    b23 += [n for n in ("undoWaste", "waste_undo", "waste_undo_empty",
                        "guessColorByName(sp.name") if n not in html]
    if b23:
        fail("spool colour / waste undo", ", ".join(b23))
    else:
        ok("spool colour sync + waste undo")
    # 1.7.16: цвет для CSS нормализуется: в состоянии hex без «#», в слотах с ним.
    # 1.7.16: CSS colours are normalized: state hex has no "#", slot hex does.
    if "function cssHex(" not in html or "cssHex(s.hex)" not in html:
        fail("css colour normalization", "cssHex helper is missing or unused")
    else:
        ok("css colour normalization (state hex without #)")


def check_slot_override():
    """Уточнение слота снимается только когда сенсор CFS сменил цвет.
    A slot refinement is dropped only when the CFS sensor colour changed."""
    tree = ast.parse(read("printer_tg_bot.py"))
    wanted = {"_norm_hex", "_slot_override_stale"}
    fns = [node for node in tree.body
           if isinstance(node, ast.FunctionDef) and node.name in wanted]
    if len(fns) != 2:
        fail("slot override staleness", "helper functions not found")
        return
    module = ast.Module(body=fns, type_ignores=[])
    namespace = {}
    exec(compile(module, "printer_tg_bot.py", "exec"), namespace)
    stale = namespace["_slot_override_stale"]
    cases = [
        ({"hex": "1a1a1a"}, "1a1a1a", False),    # sensor unchanged -> keep
        ({"hex": "#1A1A1A"}, "1a1a1a", False),   # formatting only -> keep
        ({"hex": "1a1a1a"}, "ff0000", True),     # new colour -> reset
        ({"hex": ""}, "ff0000", False),          # legacy, no snapshot -> keep
        ({}, "ff0000", False),                   # legacy -> keep
        ({"hex": "1a1a1a"}, "", False),          # no current sensor -> keep
    ]
    bad = [(ov, cur) for ov, cur, exp in cases if stale(ov, cur) != exp]
    if bad:
        fail("slot override staleness", "wrong result for %s" % bad)
    else:
        ok("slot override resets on sensor colour change")


def check_low_filament_notify():
    """Уведомление о низком пластике: настраиваемый порог, кнопки, i18n.
    Low-filament notification: configurable threshold, buttons, i18n."""
    py = read("printer_tg_bot.py")
    html = read("webapp.html")
    missing = [n for n in ("def check_low_filament", "lf_refill_", "lf_new_",
                           "filament_low_g", '"low_filament_warned"')
               if n not in py]
    if "check_low_filament()" not in py:
        missing.append("check_low_filament call")
    missing += [n for n in ("inp-low-filament", "filament_low") if n not in html]
    # Мини-апп: кнопка клонирования катушки и индикатор низкого остатка.
    # Mini app: spool clone button and low-remainder indicator.
    missing += [n for n in ("cloneSpool", "isLowSpool", "low-badge") if n not in html]
    # Ключи уведомления должны быть и в RU, и в EN.
    # The notification keys must exist in both RU and EN.
    for key in ("low_filament_title", "low_filament_slot", "low_filament_single",
                "lf_btn_refill", "lf_btn_new", "lf_refill_prompt",
                "lf_new_prompt", "lf_refilled"):
        if py.count('"%s"' % key) < 2:
            missing.append("i18n %s" % key)
    for key in ("spool_clone", "low_badge"):
        if html.count('"%s"' % key) < 2:
            missing.append("webapp i18n %s" % key)
    if missing:
        fail("low-filament notification", ", ".join(missing))
    else:
        ok("low-filament notification (threshold + buttons)")


def check_line_endings():
    """Shell-скрипты должны быть в LF: CRLF ломает `case ... in` в busybox sh.
    Shell scripts must use LF: CRLF breaks `case ... in` in busybox sh."""
    for name in ("install.sh", "uninstall.sh"):
        try:
            with open(os.path.join(BASE, name), "rb") as f:
                data = f.read()
        except OSError:
            fail("line endings %s" % name, "missing file")
            continue
        if b"\r\n" in data:
            fail("line endings %s" % name,
                 "CRLF found; busybox sh fails on `case ... in`")
        else:
            ok("LF endings %s" % name)


def check_paths():
    """OTA не должен принимать выход за пределы каталога установки.
    OTA must never accept paths outside the install directory."""
    good = ("webapp.html", "core/state.py", "a/b/c.py")
    bad = ("../x", "/etc/passwd", "a/../../b", ".hidden/x", "", "a//b", "a/b/c/d/e.py")
    try:
        import fetch
        for name in good:
            if fetch._safe_name(name) != name:
                raise AssertionError("fetch rejected %r" % name)
        for name in bad:
            try:
                fetch._safe_name(name)
            except RuntimeError:
                continue
            raise AssertionError("fetch accepted %r" % name)
        ok("fetch safe paths")
    except Exception as e:
        fail("fetch safe paths", e)

    tree = ast.parse(read("printer_tg_bot.py"))
    fn = next((node for node in tree.body
               if isinstance(node, ast.FunctionDef) and node.name == "_safe_relpath"), None)
    if fn is None:
        fail("bot safe paths", "_safe_relpath not found")
        return
    module = ast.Module(body=[fn], type_ignores=[])
    namespace = {"re": re}
    exec(compile(module, "printer_tg_bot.py", "exec"), namespace)
    safe = namespace["_safe_relpath"]
    problems = [name for name in good if safe(name) != name]
    problems += [name for name in bad if safe(name) is not None]
    if problems:
        fail("bot safe paths", "wrong result for %s" % problems)
    else:
        ok("bot safe paths")


def check_shell():
    sh = shutil.which("sh")
    if not sh:
        print("  skip sh -n (no sh on this system)")
        return
    for name in ("install.sh", "uninstall.sh"):
        proc = subprocess.run([sh, "-n", os.path.join(BASE, name)],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if proc.returncode == 0:
            ok("sh -n %s" % name)
        else:
            fail("sh -n %s" % name, proc.stdout.decode("utf-8", "ignore").strip())


def main():
    print("Smoke test: %s" % BASE)
    check_python()
    check_i18n()
    check_manifest()
    check_webapp()
    check_currency()
    check_features()
    check_slot_override()
    check_low_filament_notify()
    check_paths()
    check_line_endings()
    check_shell()
    print("")
    if errors:
        print("FAILED: %d check(s), %d error(s)" % (checks, len(errors)))
        for item in errors:
            print("  - %s" % item)
        return 1
    print("OK: %d check(s) passed" % checks)
    return 0


if __name__ == "__main__":
    sys.exit(main())
