import sys
import os
import re
import html
import subprocess
import asyncio

# Временный буфер логов для панели диагностики
diag_logs = []
has_warnings = False

def log_diag(msg, is_warning=False):
    global has_warnings
    if is_warning:
        has_warnings = True
    print(msg)
    diag_logs.append(msg)

def run_cmd_with_log(cmd, desc):
    log_diag(f"⚙️ {desc}...")
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        if "externally-managed-environment" in res.stderr:
            log_diag("⚠️ Обнаружена защита системного Python (PEP 668). Повтор с --break-system-packages...", is_warning=True)
            res = subprocess.run(cmd + ["--break-system-packages"], capture_output=True, text=True)
    return res

def ensure_packages():
    pkgs = ["ipywidgets", "playwright", "nest_asyncio", "requests"]
    res = run_cmd_with_log(
        [sys.executable, "-m", "pip", "install", *pkgs],
        "Устанавливаем недостающие Python-пакеты"
    )
    if res.returncode != 0:
        log_diag("❌ Ошибка pip install:", is_warning=True)
        if res.stdout:
            log_diag(res.stdout.strip(), is_warning=True)
        if res.stderr:
            log_diag(res.stderr.strip(), is_warning=True)
        raise RuntimeError("Не удалось установить Python-зависимости через pip")
    log_diag("✅ Python-пакеты успешно установлены.")

def ensure_playwright_browser():
    res = run_cmd_with_log(
        [sys.executable, "-m", "playwright", "install", "chromium", "--with-deps"],
        "Устанавливаем Chromium и системные зависимости Playwright"
    )
    if res.returncode != 0:
        log_diag("❌ Ошибка установки Chromium:", is_warning=True)
        if res.stdout:
            log_diag(res.stdout.strip(), is_warning=True)
        if res.stderr:
            log_diag(res.stderr.strip(), is_warning=True)
        raise RuntimeError("Не удалось установить Chromium для Playwright")
    log_diag("✅ Chromium и зависимости установлены.")

# --- 1. ПРОВЕРКА И ИМПОРТ БИБЛИОТЕК ---
print("🔍 Запуск автопроверки окружения...")
log_diag(f"🐍 Python: {sys.version.split()[0]} ({sys.executable})")

try:
    import ipywidgets as widgets
    from IPython.display import display, HTML, clear_output
    import nest_asyncio
    import requests
    from playwright.async_api import async_playwright
    log_diag("✅ Все Python-библиотеки уже установлены.")
except ImportError as e:
    log_diag(f"⚠️ Не найдена библиотека ({e.name}). Запускаем автоустановку...", is_warning=True)
    ensure_packages()
    import ipywidgets as widgets
    from IPython.display import display, HTML, clear_output
    import nest_asyncio
    import requests
    from playwright.async_api import async_playwright

nest_asyncio.apply()

BASE_URL = "https://hdmn.cloud"
CONFIG_URL = "https://safeclick.email/faq/vpn/vpn-installation-and-configuration/third-party-applications/wireguard-for-windows/"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36"
}

def get_event_loop_safe():
    try:
        return asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        return loop

# --- 2. АВТОПРОВЕРКА ОШИБОК ДО ЗАГРУЗКИ ОСНОВНОЙ ЛОГИКИ ---
async def _test_chromium_launch():
    async with async_playwright() as p:
        exe_path = p.chromium.executable_path
        if not os.path.exists(exe_path):
            return False, f"Файл браузера не найден: {exe_path}"
        browser = await p.chromium.launch(headless=True)
        await browser.close()
        return True, f"Headless Chromium работает исправно ({exe_path})"

def run_preflight_checks():
    log_diag("🌐 Проверяем работоспособность Headless Chromium...")
    loop = get_event_loop_safe()
    ok = False
    info = ""
    try:
        ok, info = loop.run_until_complete(_test_chromium_launch())
    except Exception as err:
        ok, info = False, str(err)

    if not ok:
        log_diag(f"⚠️ Проблема с Chromium: {info}", is_warning=True)
        ensure_playwright_browser()
        try:
            ok, info = loop.run_until_complete(_test_chromium_launch())
        except Exception as err:
            ok, info = False, str(err)

    if ok:
        log_diag(f"✅ {info}")
    else:
        log_diag(f"❌ Chromium не прошёл проверку: {info}", is_warning=True)

    # Проверка доступности сайтов
    for name, url in [("Шаг 1 (hdmn.cloud)", f"{BASE_URL}/ru/demo/"), ("Шаг 2 (safeclick.email)", CONFIG_URL)]:
        try:
            r = requests.get(url, headers=HEADERS, timeout=8)
            if r.status_code == 200:
                log_diag(f"✅ {name}: доступен (HTTP 200)")
            else:
                log_diag(f"⚠️ {name}: вернул статус HTTP {r.status_code}", is_warning=True)
        except Exception as net_err:
            log_diag(f"❌ {name}: ошибка сети ({net_err})", is_warning=True)

run_preflight_checks()

# Скрываем вывод автопроверки и загружаем чистый интерфейс со свёрнутой панелью
clear_output(wait=True)

# --- ИНТЕРФЕЙС ---

email_input = widgets.Text(placeholder="ваша почта", layout=widgets.Layout(width='280px'))
btn_send_email = widgets.Button(description="📤 Запросить код", button_style="primary", icon="paper-plane", layout=widgets.Layout(width='180px'))
output_step1 = widgets.Output(layout=widgets.Layout(margin='5px 0 0 0'))

code_input = widgets.Text(placeholder="Вставь код из письма", layout=widgets.Layout(width='280px'))
version_select = widgets.Dropdown(
    options=[
        ("AmneziaWG 2.0 (рекомендуется)", "2.0"),
        ("AmneziaWG 1.0", "1.0")
    ],
    value="2.0",
    layout=widgets.Layout(width='280px')
)
location_select = widgets.Dropdown(
    options=[
        ("Hungary, Budapest DEMO (рекомендуется)", "Hungary"),
        ("Belgium, Brussels DEMO", "Belgium"),
        ("Greece, Thessaloniki DEMO", "Greece"),
        ("Latvia, Riga DEMO", "Latvia"),
        ("Netherlands, Amsterdam DEMO", "Netherlands"),
        ("Slovenia, Ljubljana DEMO", "Slovenia"),
        ("United Kingdom, London DEMO", "United Kingdom")
    ],
    value="Hungary",
    layout=widgets.Layout(width='280px')
)
btn_gen_config = widgets.Button(description="🔏 Создать конфиг", button_style="success", icon="key", layout=widgets.Layout(width='180px'))
output_step2 = widgets.Output(layout=widgets.Layout(margin='5px 0 0 0'))

# --- ОСНОВНАЯ ЛОГИКА ---

def send_email_request(b):
    with output_step1:
        output_step1.clear_output()
        email = email_input.value.strip()
        if not email:
            print("📭 Введите почту!")
            return
        
        print("📨 Отправляем запрос на получение кода...")
        try:
            session = requests.Session()
            session.headers.update(HEADERS)
            
            url_demo = f"{BASE_URL}/ru/demo/"
            res_get = session.get(url_demo, timeout=10)
            
            if res_get.status_code == 200:
                url_success = f"{BASE_URL}/ru/demo/success/"
                res_post = session.post(
                    url_success, 
                    data={"demo_mail": email},
                    headers={"Referer": url_demo},
                    timeout=10
                )
                res_post.encoding = 'utf-8'
                html_resp = res_post.text

                if res_post.status_code == 200 and 'Ваш код выслан на почту' in html_resp:
                    print("✅ Ваш код уже в пути! Проверьте свой почтовый ящик.")
                elif res_post.status_code == 200 and ('не подходит' in html_resp or 'одноразовые' in html_resp):
                    print("⚠️ Указанная почта не подходит для получения тестового периода.")
                elif "запрошен ранее" in html_resp or "уже высылали" in html_resp:
                    print("📛 Код на эту почту уже запрашивался ранее!")
                else:
                    print("⛔ Сервер не подтвердил отправку. Возможно, почта в чёрном списке.")
            else:
                print(f"❌ Ошибка доступа к странице демо. Код ответа: {res_get.status_code}")

        except requests.RequestException as e:
            print(f"📵 Ошибка сети: {e}")

async def run_browser_automation(code, version_val, location_val):
    print("🌐 Запускаем Headless Chromium...")
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(user_agent=HEADERS["User-Agent"])
        page = await context.new_page()

        try:
            print("⏬ Загружаем страницу...")
            await page.goto(CONFIG_URL, wait_until="networkidle", timeout=30000)

            # --- БЛОК ОБРАБОТКИ COOKIE ---
            print("🍪 Проверяем наличие баннера с cookie...")
            accept_btn = page.locator("text=/accept all/i").first
            try:
                await accept_btn.wait_for(state="visible", timeout=3000)
                print("🔹 Баннер найден! Нажимаем 'Accept All'...")
                await accept_btn.click()
                await page.wait_for_timeout(1000) 
            except:
                print("🔍 Баннер не появился, продолжаем работу...")

            print("🔓 Раскрываем вкладку «Основной этап»...")
            tab_accordion = page.locator("text=/Основной этап/i").first
            if await tab_accordion.count() > 0:
                await tab_accordion.click()
                await page.wait_for_timeout(1000)

            print("🪪 Вводим код...")
            input_field = page.locator("input[name='code'], input[placeholder*='Код доступа']").first
            if not await input_field.is_visible():
                await input_field.evaluate("(el, val) => { el.value = val; el.dispatchEvent(new Event('input')); }", code)
            else:
                await input_field.fill(code)

            print("🔹 Нажимаем «Продолжить»...")
            btn_continue = page.locator("button:has-text('Продолжить'), input[value*='Продолжить'], a:has-text('Продолжить')").first
            if await btn_continue.count() > 0:
                await btn_continue.click(force=True)
            else:
                await input_field.press("Enter")

            print("⏳ Ожидаем прохождения проверки (5 сек)...")
            await page.wait_for_timeout(5000)

            selects = page.locator("select")
            if await selects.count() >= 2:
                print(f"⚙️ Выбираем настройки: Версия = {version_val}, Сервер = {location_val}...")
                try:
                    s1 = selects.nth(0)
                    s2 = selects.nth(1)

                    opts1 = await s1.locator("option").all_inner_texts()
                    for idx, text in enumerate(opts1):
                        if version_val.lower() in text.lower():
                            await s1.select_option(index=idx)
                            break

                    opts2 = await s2.locator("option").all_inner_texts()
                    for idx, text in enumerate(opts2):
                        if location_val.lower() in text.lower():
                            await s2.select_option(index=idx)
                            break
                except Exception as s_err:
                    print(f"⚠️ Ошибка выпадающего списка: {s_err}")

            print("🔏 Генерируем конфиг...")
            btn_create = page.locator("button:has-text('Создать'), input[value*='Создать']").first
            if await btn_create.count() > 0:
                await btn_create.click(force=True)
                await page.wait_for_timeout(4000)

            config_text = ""
            textareas = page.locator("textarea")
            if await textareas.count() > 0:
                config_text = await textareas.first.input_value() or await textareas.first.inner_text()

            if not config_text or "[Interface]" not in config_text:
                config_text = await page.evaluate("() => document.body.innerText")

            if "[Interface]" in config_text and "[Peer]" in config_text:
                match = re.search(r"\[Interface\][\s\S]*?\[Peer\][\s\S]*?(?=\n\n\n|\Z|</textarea>)", config_text)
                final_config = match.group(0).strip() if match else config_text.strip()
                final_config = re.sub(r"AllowedIPs\s*=.*", "AllowedIPs = 0.0.0.0/1, 128.0.0.0/1", final_config)

                print("🔐 Конфигурация успешно получена!")
                
                html_code = f"""
                <div style="margin-top: 15px; font-family: monospace;">
                    <div style="display: flex; justify-content: space-between; align-items: center; background: #282a36; padding: 8px 12px; border-radius: 6px 6px 0 0; color: #f8f8f2;">
                        <b>🔒🔑 ГОТОВЫЙ КОНФИГ:</b>
                        <button onclick="navigator.clipboard.writeText(document.getElementById('config_text_area').value); this.innerText='✅ Скопировано!';" 
                                style="background: #50fa7b; color: #282a36; border: none; padding: 5px 12px; border-radius: 4px; font-weight: bold; cursor: pointer;">
                            📋 Скопировать
                        </button>
                    </div>
                    <textarea id="config_text_area" rows="18" style="width: 100%; background: #1e1e2e; color: #a6adc8; border: 1px solid #44475a; border-radius: 0 0 6px 6px; padding: 10px; font-family: monospace; resize: vertical;">{final_config}</textarea>
                </div>
                """
                display(HTML(html_code))

            else:
                print("🔍 Конфиг не найден на странице.")

        except Exception as err:
            print(f"❌ Ошибка Playwright: {err}")
        finally:
            await browser.close()

def generate_config_request(b):
    with output_step2:
        output_step2.clear_output()
        code = code_input.value.strip()
        if not code:
            print("❌ Введи код из письма!")
            return

        loop = get_event_loop_safe()
        loop.run_until_complete(run_browser_automation(
            code, 
            version_select.value, 
            location_select.value
        ))

btn_send_email.on_click(send_email_request)
btn_gen_config.on_click(generate_config_request)

# --- СБОРКА ИНТЕРФЕЙСА ---

header_widget = widgets.HTML("""
<div style="background-color: #1e1e2e; padding: 15px; border-radius: 8px; font-family: sans-serif; margin-bottom: 10px;">
    <h2 style="color: #cba6f7; margin: 0 0 5px 0;">📨 FREE ACCESS GRABBER (FAG)</h2>
    <p style="color: #a6adc8; margin: 0; font-size: 13px;">А так же: генератор конфигураций AmneziaWG</p>
</div>
""")

step1_box = widgets.VBox([
    widgets.HTML("<b>Шаг 1: Запрос тестового кода</b>"),
    widgets.HBox([email_input, btn_send_email]),
    output_step1
], layout=widgets.Layout(padding='10px', border='1px solid #313244', border_radius='6px', margin='0 0 10px 0'))

step2_box = widgets.VBox([
    widgets.HTML("<b>Шаг 2: Сборка конфига AmneziaWG</b>"),
    widgets.HBox([code_input, version_select]),
    widgets.HBox([location_select, btn_gen_config]),
    output_step2
], layout=widgets.Layout(padding='10px', border='1px solid #313244', border_radius='6px', margin='0 0 10px 0'))

# Тёмная сворачиваемая панель диагностики (по умолчанию свёрнута)
escaped_logs = html.escape("\n".join(diag_logs))
status_color = "#f9e2af" if has_warnings else "#a6e3a1"
diag_status_label = "⚠️ Есть предупреждения" if has_warnings else "✅ Ошибок не обнаружено"

diag_widget = widgets.HTML(f"""
<details style="background-color: #181825; border: 1px solid #313244; border-radius: 6px; padding: 10px 14px; font-family: sans-serif; margin-bottom: 10px;">
    <summary style="color: #cdd6f4; font-size: 13px; font-weight: bold; cursor: pointer; outline: none; user-select: none;">
        🛠️ Автопроверка и диагностика (<span style="color: {status_color};">{diag_status_label}</span>)
    </summary>
    <pre style="background-color: #11111b; color: #cdd6f4; padding: 10px; border-radius: 6px; border: 1px solid #313244; font-size: 12px; line-height: 1.45; margin: 10px 0 0 0; white-space: pre-wrap; max-height: 260px; overflow-y: auto; font-family: monospace;">{escaped_logs}</pre>
</details>
""")

warning_widget = widgets.HTML("""
<div style="background-color: #311b1b; border-left: 4px solid #f38ba8; padding: 10px 15px; border-radius: 4px; margin-top: 10px; font-family: sans-serif;">
    <b style="color: #f38ba8;">📌 Важно при завершении:</b>
    <ul style="color: #cdd6f4; margin: 5px 0 0 0; padding-left: 20px; font-size: 12px;">
        <li>Нажмите иконку корзины <b>🗑️</b> у ячейки.</li>
        <li>Выберите: <b>Среда выполнения 🡢 Отключиться от среды выполнения и удалить её</b>.</li>
    </ul>
</div>
""")

display(header_widget, diag_widget, step1_box, step2_box, warning_widget)
