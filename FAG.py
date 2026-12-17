import time
_SCRIPT_START = time.perf_counter()

import sys
import os
import re
import json
import html
import base64
import subprocess
import asyncio
from concurrent.futures import ThreadPoolExecutor
from email.mime.text import MIMEText
from urllib.parse import urlparse, parse_qs

diag_logs = []
stage_timings = []
has_warnings = False

def fmt_sec(sec):
    if sec >= 60:
        mins = int(sec // 60)
        rem = sec % 60
        return f"{sec:.2f} сек ({mins} мин {rem:.1f} сек)"
    return f"{sec:.2f} сек"

def log_diag(msg, is_warning=False):
    global has_warnings
    if is_warning:
        has_warnings = True
    print(msg)
    diag_logs.append(msg)

def run_cmd_with_log(cmd, desc):
    print(f"⚙️ {desc}...")
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 and "externally-managed-environment" in res.stderr:
        print("⚠️ Обнаружена защита системного Python (PEP 668). Повтор с --break-system-packages...")
        res = subprocess.run(cmd + ["--break-system-packages"], capture_output=True, text=True)
    return res

def ensure_packages(pkgs, desc="Устанавливаем недостающие Python-пакеты"):
    res = run_cmd_with_log([sys.executable, "-m", "pip", "install", *pkgs], desc)
    if res.returncode != 0:
        print("❌ Ошибка pip install:")
        if res.stdout:
            print(res.stdout.strip())
        if res.stderr:
            print(res.stderr.strip())
        raise RuntimeError(f"Не удалось установить: {', '.join(pkgs)}")
    print(f"✅ Установлено: {', '.join(pkgs)}")

# --- 1. БЫСТРЫЙ ИМПОРТ ТОЛЬКО ЛЁГКИХ БИБЛИОТЕК (БЕЗ PLAYWRIGHT) ---
_t_pkg0 = time.perf_counter()
print("🔍 Быстрая инициализация FAG...")
log_diag(f"🐍 Python: {sys.version.split()[0]} ({sys.executable})")

try:
    import ipywidgets as widgets
    from IPython.display import display, HTML, clear_output
    import nest_asyncio
    import requests
    from bs4 import BeautifulSoup
    log_diag("✅ Лёгкие библиотеки (ipywidgets, requests, bs4, nest_asyncio) уже готовы.")
except ImportError as e:
    log_diag(f"⚠️ Не найдена библиотека ({e.name}). Устанавливаем...", is_warning=True)
    ensure_packages(["ipywidgets", "nest_asyncio", "requests", "beautifulsoup4"])
    import ipywidgets as widgets
    from IPython.display import display, HTML, clear_output
    import nest_asyncio
    import requests
    from bs4 import BeautifulSoup

nest_asyncio.apply()
stage_timings.append(("Базовые библиотеки (импорт)", time.perf_counter() - _t_pkg0))

BASE_URL = "https://hdmn.cloud"
CONFIG_URL = "https://safeclick.email/faq/vpn/vpn-installation-and-configuration/third-party-applications/wireguard-for-windows/"
API_SERVERLIST_URL = "https://safeclick.email/api/serverlist.php?out=js&wg"
API_GET_CONFIG_URL = "https://safeclick.email/api/vpn_get_config_wg.php"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36"
}
GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.metadata",
]

HTML_EMAIL_TEMPLATE = """<div dir="ltr"><span style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:30px">Ваш тестовый код: __USER_CODE__</span><br style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"><br style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"><span style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px">С этим кодом вы можете протестировать наш VPN в течение 24 часов, а затем </span><a href="https://mysafe.email/order/vpn/?utm_source=clients&amp;utm_medium=email&amp;utm_campaign=demo-ru#5c6c4d6663899" rel="noreferrer noopener" style="font-family:&quot;Open Sans&quot;,sans-serif;text-decoration:none;font-size:14px" target="_blank" data-saferedirecturl="https://www.google.com/url?q=https://mysafe.email/order/vpn/?utm_source%3Dclients%26utm_medium%3Demail%26utm_campaign%3Ddemo-ru%235c6c4d6663899&amp;source=gmail&amp;ust=1797626187608000&amp;usg=AOvVaw0CXCZEWm6uZXIKQeYNIWSG">приобрести</a><span style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"> длительную подписку.</span><br style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"><br style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"><span style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:20px">Скачать наше приложение для:<br><a href="https://mysafe.email/vpn/windows/?utm_source=clients&amp;utm_medium=email&amp;utm_campaign=demo-ru#5c6c4d6663899" rel="noreferrer noopener" style="text-decoration:none" target="_blank" data-saferedirecturl="https://www.google.com/url?q=https://mysafe.email/vpn/windows/?utm_source%3Dclients%26utm_medium%3Demail%26utm_campaign%3Ddemo-ru%235c6c4d6663899&amp;source=gmail&amp;ust=1797626187608000&amp;usg=AOvVaw19SJncHsm7lc8fdKLc7fe2">Windows</a>, <a href="https://mysafe.email/vpn/android/?utm_source=clients&amp;utm_medium=email&amp;utm_campaign=demo-ru#5c6c4d6663899" rel="noreferrer noopener" style="text-decoration:none" target="_blank" data-saferedirecturl="https://www.google.com/url?q=https://mysafe.email/vpn/android/?utm_source%3Dclients%26utm_medium%3Demail%26utm_campaign%3Ddemo-ru%235c6c4d6663899&amp;source=gmail&amp;ust=1797626187608000&amp;usg=AOvVaw2jAqyeGDm0HjOoMqfr_c9O">Android</a>, Apple <a href="https://mysafe.email/vpn/mac/?utm_source=clients&amp;utm_medium=email&amp;utm_campaign=demo-ru#5c6c4d6663899" rel="noreferrer noopener" style="text-decoration:none" target="_blank" data-saferedirecturl="https://www.google.com/url?q=https://mysafe.email/vpn/mac/?utm_source%3Dclients%26utm_medium%3Demail%26utm_campaign%3Ddemo-ru%235c6c4d6663899&amp;source=gmail&amp;ust=1797626187608000&amp;usg=AOvVaw0nVcb3zp-3dCDKtNW_83R_">macOS</a> и <a href="https://mysafe.email/vpn/ios/?utm_source=clients&amp;utm_medium=email&amp;utm_campaign=demo-ru#5c6c4d6663899" rel="noreferrer noopener" style="text-decoration:none" target="_blank" data-saferedirecturl="https://www.google.com/url?q=https://mysafe.email/vpn/ios/?utm_source%3Dclients%26utm_medium%3Demail%26utm_campaign%3Ddemo-ru%235c6c4d6663899&amp;source=gmail&amp;ust=1797626187608000&amp;usg=AOvVaw36V6PIrpiVAE0D5SehtEj9">iOS</a>.</span><br style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"><br style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"><span style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px">Другое устройство?</span><br style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"><span style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px">Инструкции по подключения для </span><a href="https://mysafe.email/vpn/linux/?utm_source=clients&amp;utm_medium=email&amp;utm_campaign=demo-ru#5c6c4d6663899" rel="noreferrer noopener" style="font-family:&quot;Open Sans&quot;,sans-serif;text-decoration:none;font-size:14px" target="_blank" data-saferedirecturl="https://www.google.com/url?q=https://mysafe.email/vpn/linux/?utm_source%3Dclients%26utm_medium%3Demail%26utm_campaign%3Ddemo-ru%235c6c4d6663899&amp;source=gmail&amp;ust=1797626187608000&amp;usg=AOvVaw2YkvF7OeTzpLAgFJeB2rO5">Linux</a><span style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"> и </span><a href="https://mysafe.email/vpn/router/?utm_source=clients&amp;utm_medium=email&amp;utm_campaign=em-vpn-ru#5c6c4d6663899" rel="noreferrer noopener" style="font-family:&quot;Open Sans&quot;,sans-serif;text-decoration:none;font-size:14px" target="_blank" data-saferedirecturl="https://www.google.com/url?q=https://mysafe.email/vpn/router/?utm_source%3Dclients%26utm_medium%3Demail%26utm_campaign%3Dem-vpn-ru%235c6c4d6663899&amp;source=gmail&amp;ust=1797626187608000&amp;usg=AOvVaw1aq1PdfKvheM9XRj3uzNlJ">роутеров</a><span style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px">.</span><br style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"><br style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"><span style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px">Есть вопрос по нашим услугам? Скорее всего мы уже </span><a href="https://mysafe.email/faq/?utm_source=clients&amp;utm_medium=email&amp;utm_campaign=demo-ru#5c6c4d6663899" rel="noreferrer noopener" style="font-family:&quot;Open Sans&quot;,sans-serif;text-decoration:none;font-size:14px" target="_blank" data-saferedirecturl="https://www.google.com/url?q=https://mysafe.email/faq/?utm_source%3Dclients%26utm_medium%3Demail%26utm_campaign%3Ddemo-ru%235c6c4d6663899&amp;source=gmail&amp;ust=1797626187608000&amp;usg=AOvVaw13dh4_iQKb4e9CZo-msrlQ">ответили на него</a><span style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px">. Если это не так, напишите нам через </span><a href="https://mysafe.email/feedback/?utm_source=clients&amp;utm_medium=email&amp;utm_campaign=demo-ru#5c6c4d6663899" rel="noreferrer noopener" style="font-family:&quot;Open Sans&quot;,sans-serif;text-decoration:none;font-size:14px" target="_blank" data-saferedirecturl="https://www.google.com/url?q=https://mysafe.email/feedback/?utm_source%3Dclients%26utm_medium%3Demail%26utm_campaign%3Ddemo-ru%235c6c4d6663899&amp;source=gmail&amp;ust=1797626187608000&amp;usg=AOvVaw2FH_7VVbVRQGcGU1NZXxqT">обратную связь</a><span style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"> или в онлайн-чат на сайте.</span><br style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"><br style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"><span style="font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px;color:rgb(204,0,0)">Внимание!</span><span style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"> На наших серверах запрещены:</span><ul style="margin:0px;padding:0px;color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"><li style="margin:0px;padding:0px">Спам (включая спам по форумам, блогам и др.) и любая активность, которая может привести к блэклистингу IP-адреса (BlockList.de, SpamHaus, StopForumSpam, SpamCop и др.).</li><li style="margin:0px;padding:0px">Взлом сайтов и поиск их уязвимостей (включая sql-inj).</li><li style="margin:0px;padding:0px">Сканирование портов и уязвимостей, подбор паролей (брутфорс).</li><li style="margin:0px;padding:0px">Создание фишинг сайтов на любом порту.</li><li style="margin:0px;padding:0px">Распространение вредоносных программ (любым способом) и мошенничество.</li><li style="margin:0px;padding:0px">Нарушение законов страны, в которой располагается используемый вами сервер.</li></ul><span style="font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px;color:rgb(204,0,0)">Нарушая <a href="https://mysafe.email/docs/agreement/?utm_source=clients&amp;utm_medium=email&amp;utm_campaign=demo-ru#5c6c4d6663899" rel="noreferrer noopener" style="text-decoration:none" target="_blank" data-saferedirecturl="https://www.google.com/url?q=https://mysafe.email/docs/agreement/?utm_source%3Dclients%26utm_medium%3Demail%26utm_campaign%3Ddemo-ru%235c6c4d6663899&amp;source=gmail&amp;ust=1797626187608000&amp;usg=AOvVaw1DjUBEu9wcv_o8iZFmlgpm">правила сервиса</a>, вы несете полную личную, административную и уголовную ответственность за все действия и их последствия.</span><span style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"></span><br style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"><br style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"><span style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px">Благодарим за добросовестное использование сервиса и надеемся увидеть вас среди наших постоянных клиентов!</span><br style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"><br style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"><span style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px">--</span><br style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px"><span style="color:rgb(83,83,83);font-family:&quot;Open Sans&quot;,sans-serif;font-size:14px">С уважением, команда </span><a href="https://mysafe.email/vpn/?utm_source=clients&amp;utm_medium=email&amp;utm_campaign=demo-ru#5c6c4d6663899" rel="noreferrer noopener" style="font-family:&quot;Open Sans&quot;,sans-serif;text-decoration:none;font-size:14px" target="_blank" data-saferedirecturl="https://www.google.com/url?q=https://mysafe.email/vpn/?utm_source%3Dclients%26utm_medium%3Demail%26utm_campaign%3Ddemo-ru%235c6c4d6663899&amp;source=gmail&amp;ust=1797626187608000&amp;usg=AOvVaw2YK14z8ArFNtUWpVlA_-6r">hidemyname</a></div>"""

def get_event_loop_safe():
    try:
        return asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        return loop

# --- 2. ЛЁГКАЯ ПРОВЕРКА САЙТОВ ПРИ СТАРТЕ ---
def check_sites_preflight():
    t0 = time.perf_counter()
    results = []

    def _chk(name, url):
        try:
            r = requests.get(url, headers=HEADERS, timeout=6)
            if r.status_code == 200:
                return (f"✅ {name}: доступен (HTTP 200)", False)
            return (f"⚠️ {name}: вернул HTTP {r.status_code}", True)
        except Exception as e:
            return (f"❌ {name}: ошибка сети ({e})", True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_chk, "Шаг 1 (hdmn.cloud)", f"{BASE_URL}/ru/demo/")
        f2 = pool.submit(_chk, "Шаг 2 (safeclick.email API)", CONFIG_URL)
        results.append(f1.result())
        results.append(f2.result())

    for msg, warn in results:
        log_diag(msg, is_warning=warn)
    log_diag("⚡ Основной режим: быстрый HTTP API (без загрузки тяжёлого браузера).")
    stage_timings.append(("Проверка доступности сайтов (параллельно)", time.perf_counter() - t0))

# --- 3. ЧТЕНИЕ СЕКРЕТОВ COLAB И GMAIL API ---
_t_sec0 = time.perf_counter()
def get_colab_secret(name):
    try:
        from google.colab import userdata
        val = userdata.get(name)
        return val.strip() if val else None
    except Exception:
        return None

def parse_json_secret(raw, label):
    if not raw:
        return None, None
    cleaned = raw.strip().lstrip("\ufeff")
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    if cleaned.startswith("http://") or cleaned.startswith("https://"):
        return None, f"В {label} вставлена одноразовая ссылка localhost/?code=..., а должен быть JSON из зелёной рамки после входа!"
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, str):
            obj = json.loads(obj)
        if not isinstance(obj, dict):
            return None, f"Секрет {label} не JSON-объект (тип: {type(obj).__name__})"
        return obj, None
    except Exception as e:
        first_ch = repr(cleaned[:1]) if cleaned else "''"
        return None, f"Невалидный JSON в {label}: {e} (длина={len(cleaned)}, начинается с {first_ch})"

CLIENT_SECRET_RAW = get_colab_secret("GOOGLE_CLIENT_SECRET")
GMAIL_TOKEN_RAW = get_colab_secret("GOOGLE_GMAIL_TOKEN")
CLIENT_SECRET_CFG, CLIENT_SECRET_ERR = parse_json_secret(CLIENT_SECRET_RAW, "GOOGLE_CLIENT_SECRET")
GMAIL_TOKEN_CFG, GMAIL_TOKEN_ERR = parse_json_secret(GMAIL_TOKEN_RAW, "GOOGLE_GMAIL_TOKEN")

TOKEN_CACHE_PATH = "/tmp/fag_gmail_token.json"
active_oauth_flow = None
gmail_last_error = CLIENT_SECRET_ERR or GMAIL_TOKEN_ERR

if CLIENT_SECRET_CFG:
    log_diag("🔑 Секрет GOOGLE_CLIENT_SECRET валиден.")
elif CLIENT_SECRET_RAW:
    log_diag(f"❌ {CLIENT_SECRET_ERR}", is_warning=True)
else:
    log_diag("ℹ️ Секрет GOOGLE_CLIENT_SECRET не задан (отправка на Gmail отключена).")

if GMAIL_TOKEN_CFG:
    with open(TOKEN_CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(GMAIL_TOKEN_CFG, f)
    log_diag("🔑 Секрет GOOGLE_GMAIL_TOKEN валиден.")
elif GMAIL_TOKEN_RAW:
    log_diag(f"❌ {GMAIL_TOKEN_ERR}", is_warning=True)

stage_timings.append(("Чтение секретов Colab", time.perf_counter() - _t_sec0))

check_sites_preflight()

_t_ui0 = time.perf_counter()
clear_output(wait=True)

def ensure_google_libs():
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
        return Credentials, Request, InstalledAppFlow, build
    except ImportError:
        ensure_packages(["google-auth-oauthlib", "google-api-python-client"], "Устанавливаем библиотеки Google Gmail API")
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
        return Credentials, Request, InstalledAppFlow, build

def get_gmail_credentials():
    global gmail_last_error
    if not CLIENT_SECRET_CFG:
        return None
    Credentials, Request, _, _ = ensure_google_libs()
    if os.path.exists(TOKEN_CACHE_PATH):
        try:
            creds = Credentials.from_authorized_user_file(TOKEN_CACHE_PATH, GMAIL_SCOPES)
            if creds and creds.valid:
                gmail_last_error = None
                return creds
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
                with open(TOKEN_CACHE_PATH, "w", encoding="utf-8") as f:
                    f.write(creds.to_json())
                gmail_last_error = None
                return creds
            gmail_last_error = "В токене нет refresh_token или он недействителен."
        except Exception as err:
            gmail_last_error = f"Токен не подошёл/просрочен: {err}"
    return None

def send_code_to_own_gmail(code, log_fn=print):
    creds = get_gmail_credentials()
    if not creds:
        msg = f"⚠️ Gmail не авторизован ({gmail_last_error or 'нет токена'}). Нажми «🔐 Авторизовать Gmail»."
        log_fn(msg)
        return False, msg

    _, _, _, build = ensure_google_libs()
    service = build("gmail", "v1", credentials=creds)
    profile = service.users().getProfile(userId="me").execute()
    my_email = profile.get("emailAddress")

    safe_code = html.escape(code)
    subject = f"Ваш код: {code} *COLAB*"
    body_html = HTML_EMAIL_TEMPLATE.replace("__USER_CODE__", safe_code)

    msg = MIMEText(body_html, "html", "utf-8")
    msg["To"] = my_email
    msg["From"] = my_email
    msg["Subject"] = subject

    raw_msg = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
    service.users().messages().send(userId="me", body={"raw": raw_msg}).execute()
    ok_msg = f"✉️ Копия кода отправлена на твой Gmail ({my_email}) с темой «{subject}»!"
    log_fn(ok_msg)
    return True, ok_msg

# --- ВСПОМОГАТЕЛЬНЫЕ HTML-БЛОКИ (СВОРАЧИВАЕМЫЙ КОНФИГ И СВОРАЧИВАЕМЫЙ ЛОГ) ---

def make_status_banner_html(text, is_error=False):
    color = "#f38ba8" if is_error else "#a6e3a1"
    bg = "#311b1b" if is_error else "#1a2b22"
    return f"""
    <div style="background:{bg};border-left:4px solid {color};color:#cdd6f4;padding:8px 12px;border-radius:4px;font-family:sans-serif;font-size:13px;margin:6px 0;">
        {html.escape(text)}
    </div>
    """

def make_collapsible_config_html(config_text):
    match = re.search(r"\[Interface\][\s\S]*?\[Peer\][\s\S]*?(?=\n\n\n|\Z|</textarea>)", config_text)
    final_config = match.group(0).strip() if match else config_text.strip()
    final_config = re.sub(r"AllowedIPs\s*=.*", "AllowedIPs = 0.0.0.0/1, 128.0.0.0/1", final_config)

    return f"""
    <div class="fag-cfg-wrap" style="margin:8px 0;font-family:monospace;">
        <details style="background:#181825;border:1px solid #44475a;border-radius:6px;overflow:hidden;">
            <summary style="display:flex;justify-content:space-between;align-items:center;background:#282a36;padding:8px 12px;color:#f8f8f2;cursor:pointer;user-select:none;list-style:none;">
                <span style="font-size:13px;">▶ 🔒🔑 <b>ГОТОВЫЙ КОНФИГ</b> <span style="color:#a6adc8;font-size:11px;">(нажми, чтобы развернуть)</span></span>
                <button onclick="event.preventDefault(); event.stopPropagation(); navigator.clipboard.writeText(this.closest('.fag-cfg-wrap').querySelector('textarea').value); this.innerText='✅ Скопировано!';"
                        style="background:#50fa7b;color:#282a36;border:none;padding:5px 12px;border-radius:4px;font-weight:bold;cursor:pointer;font-size:12px;">
                    📋 Скопировать
                </button>
            </summary>
            <div style="padding:8px;background:#1e1e2e;">
                <textarea readonly rows="18" style="width:100%;box-sizing:border-box;background:#11111b;color:#a6adc8;border:1px solid #313244;border-radius:4px;padding:10px;font-family:monospace;font-size:12px;resize:vertical;">{html.escape(final_config)}</textarea>
            </div>
        </details>
    </div>
    """

def make_collapsible_log_html(logs_list, title_text="📋 Лог выполнения"):
    escaped = html.escape("\n".join(logs_list))
    return f"""
    <details style="background-color:#181825;border:1px solid #313244;border-radius:6px;padding:8px 12px;font-family:sans-serif;margin:6px 0;">
        <summary style="color:#a6adc8;font-size:12.5px;font-weight:bold;cursor:pointer;outline:none;user-select:none;">
            {html.escape(title_text)} <span style="font-weight:normal;font-size:11px;">(по умолчанию свёрнут — нажми, чтобы открыть)</span>
        </summary>
        <pre style="background-color:#11111b;color:#cdd6f4;padding:10px;border-radius:6px;border:1px solid #313244;font-size:11.5px;line-height:1.45;margin:8px 0 0 0;white-space:pre-wrap;max-height:280px;overflow-y:auto;font-family:monospace;">{escaped}</pre>
    </details>
    """

# --- ЦВЕТНОЙ ПРОГРЕСС-БАР ДЛЯ РЕЗЕРВНОГО СПОСОБА ---
def make_progress_html(pct, stage_text, elapsed_sec, est_total_sec):
    pct = max(0, min(100, int(pct)))
    total_blocks = 18
    filled = int(round(total_blocks * pct / 100))
    if 0 < pct < 100 and filled < total_blocks:
        bar_filled = "█" * filled
        bar_pulse = "▒"
        bar_empty = "░" * (total_blocks - filled - 1)
    else:
        bar_filled = "█" * filled
        bar_pulse = ""
        bar_empty = "░" * (total_blocks - filled)

    rem_sec = max(0, int(round(est_total_sec - elapsed_sec)))
    return f"""
    <div style="background:#181825;border:1px solid #313244;border-radius:6px;padding:10px 12px;margin:6px 0;font-family:monospace;font-size:12.5px;color:#cdd6f4;">
        <div style="margin-bottom:5px;color:#89b4fa;">⏳ {html.escape(stage_text)}</div>
        <div style="font-size:14px;letter-spacing:1px;">
            <span style="color:#a6e3a1;">{bar_filled}</span><span style="color:#f9e2af;">{bar_pulse}</span><span style="color:#45475a;">{bar_empty}</span>
            <span style="color:#cba6f7;font-weight:bold;margin-left:8px;">{pct}% / 100%</span>
            <span style="color:#a6adc8;font-size:12px;margin-left:6px;">(прошло: {elapsed_sec:.0f} сек. • примерное время: ~{est_total_sec:.0f} сек., осталось ~{rem_sec} сек.)</span>
        </div>
    </div>
    """

def run_popen_with_progress(cmd, progress_w, stage_label, t_start, pct_start, pct_end, est_stage_sec, est_total_sec):
    env = os.environ.copy()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    t_stage0 = time.perf_counter()
    while proc.poll() is None:
        dt_stage = time.perf_counter() - t_stage0
        frac = min(0.95, dt_stage / max(1.0, est_stage_sec))
        cur_pct = pct_start + (pct_end - pct_start) * frac
        progress_w.value = make_progress_html(cur_pct, stage_label, time.perf_counter() - t_start, est_total_sec)
        time.sleep(0.4)
    out, err = proc.communicate()
    if proc.returncode != 0 and "externally-managed-environment" in err:
        proc = subprocess.Popen(cmd + ["--break-system-packages"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        while proc.poll() is None:
            dt_stage = time.perf_counter() - t_stage0
            frac = min(0.95, dt_stage / max(1.0, est_stage_sec))
            cur_pct = pct_start + (pct_end - pct_start) * frac
            progress_w.value = make_progress_html(cur_pct, stage_label, time.perf_counter() - t_start, est_total_sec)
            time.sleep(0.4)
        out, err = proc.communicate()
    return proc.returncode, out, err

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

btn_gen_http = widgets.Button(description="⚡ Создать конфиг (Быстро)", button_style="success", icon="bolt", layout=widgets.Layout(width='220px'))
btn_fallback_pw = widgets.Button(description="🐢 Резервный способ (Браузер)", button_style="warning", layout=widgets.Layout(width='225px'))
btn_only_send_gmail = widgets.Button(
    description="✉️ Только отправить письмо",
    button_style="info",
    disabled=not bool(CLIENT_SECRET_CFG),
    layout=widgets.Layout(width='200px')
)

chk_send_gmail = widgets.Checkbox(
    value=bool(CLIENT_SECRET_CFG),
    description="Отправить письмо с кодом на свой Gmail (*COLAB*)",
    disabled=not bool(CLIENT_SECRET_CFG),
    indent=False,
    layout=widgets.Layout(width='auto')
)
output_step2 = widgets.Output(layout=widgets.Layout(margin='5px 0 0 0'))

# --- ВИДЖЕТЫ АВТОРИЗАЦИИ GMAIL ---
gmail_status_html = widgets.HTML()
btn_oauth_start = widgets.Button(description="🔐 Авторизовать Gmail", button_style="warning", layout=widgets.Layout(width='190px'))
oauth_code_input = widgets.Text(placeholder="Вставь свежую ссылку http://localhost/?code=...", layout=widgets.Layout(width='380px'))
btn_oauth_finish = widgets.Button(description="✅ Подтвердить вход", button_style="success", layout=widgets.Layout(width='160px'))
oauth_box = widgets.VBox([], layout=widgets.Layout(margin='6px 0 0 0'))
oauth_output = widgets.Output()

def refresh_gmail_ui():
    if CLIENT_SECRET_ERR:
        gmail_status_html.value = f"<span style='color:#f38ba8;font-size:12px;'>❌ {html.escape(CLIENT_SECRET_ERR)} — проверь секрет GOOGLE_CLIENT_SECRET.</span>"
        oauth_box.children = []
        return

    if not CLIENT_SECRET_CFG:
        gmail_status_html.value = "<span style='color:#a6adc8;font-size:12px;'>ℹ️ Gmail: секрет <code>GOOGLE_CLIENT_SECRET</code> не найден в Colab Secrets.</span>"
        oauth_box.children = []
        return

    creds = get_gmail_credentials()
    if creds:
        gmail_status_html.value = "<span style='color:#a6e3a1;font-size:12px;'>✅ Gmail авторизован и готов к отправке писем.</span>"
        oauth_box.children = []
    else:
        err_note = f" ({html.escape(gmail_last_error)})" if gmail_last_error else ""
        gmail_status_html.value = f"<span style='color:#f9e2af;font-size:12px;'>⚠️ Нужна авторизация Gmail{err_note}.</span>"
        oauth_box.children = [btn_oauth_start, oauth_output]

def on_oauth_start(b):
    global active_oauth_flow
    with oauth_output:
        oauth_output.clear_output()
        if not CLIENT_SECRET_CFG:
            print(f"❌ Секрет GOOGLE_CLIENT_SECRET невалиден: {CLIENT_SECRET_ERR}")
            return
        try:
            _, _, InstalledAppFlow, _ = ensure_google_libs()
            active_oauth_flow = InstalledAppFlow.from_client_config(CLIENT_SECRET_CFG, scopes=GMAIL_SCOPES)
            active_oauth_flow.redirect_uri = "http://localhost"
            auth_url, _ = active_oauth_flow.authorization_url(prompt="consent", access_type="offline")
            display(HTML(f"""
            <div style="background:#181825;border:1px solid #313244;padding:10px;border-radius:6px;font-size:12px;color:#cdd6f4;margin:4px 0;">
                1) Открой <b>эту новую</b> ссылку и войди в Google: <a href="{auth_url}" target="_blank" style="color:#89b4fa;font-weight:bold;">🔗 Авторизовать доступ к Gmail</a><br>
                2) После разрешения браузер перекинет на <code>http://localhost/?code=...</code> с ошибкой сайта — <b>это нормально</b>.<br>
                3) Скопируй всю ссылку из адресной строки, вставь в поле ниже и нажми «✅ Подтвердить вход» (<b>не</b> вставляй эту ссылку в Секреты!).
            </div>
            """))
            oauth_box.children = [oauth_output, widgets.HBox([oauth_code_input, btn_oauth_finish])]
        except Exception as err:
            print(f"❌ Ошибка подготовки OAuth: {err}")

def on_oauth_finish(b):
    global active_oauth_flow
    with oauth_output:
        oauth_output.clear_output()
        raw = oauth_code_input.value.strip()
        if not raw or not active_oauth_flow:
            print("❌ Сначала нажми «🔐 Авторизовать Gmail» и вставь свежую ссылку!")
            return
        try:
            m_url = re.search(r"https?://\S+", raw)
            if m_url:
                auth_code = parse_qs(urlparse(m_url.group(0)).query).get("code", [""])[0]
            else:
                auth_code = raw
            if not auth_code:
                print("❌ Не удалось найти параметр code= в ссылке.")
                return
            active_oauth_flow.fetch_token(code=auth_code)
            creds = active_oauth_flow.credentials
            token_json = creds.to_json()
            with open(TOKEN_CACHE_PATH, "w", encoding="utf-8") as f:
                f.write(token_json)

            gmail_status_html.value = "<span style='color:#a6e3a1;font-size:12px;'>✅ Gmail авторизован и готов к отправке писем.</span>"
            oauth_box.children = [oauth_output]

            display(HTML(f"""
            <div style="background:#181825;border:1px solid #a6e3a1;padding:12px;border-radius:6px;font-size:12px;color:#cdd6f4;margin-top:6px;">
                <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:8px;">
                    <b>✅ Токен получен! Теперь скопируй этот JSON (НЕ ссылку localhost!) в Секрет Colab:</b>
                    <div style="display:flex;gap:8px;">
                        <button onclick="navigator.clipboard.writeText('GOOGLE_GMAIL_TOKEN'); this.innerText='✅ Имя скопировано!';"
                                style="background:#89b4fa;color:#11111b;border:none;padding:5px 10px;border-radius:4px;font-weight:bold;cursor:pointer;font-size:11px;">
                            📋 Имя: GOOGLE_GMAIL_TOKEN
                        </button>
                        <button onclick="navigator.clipboard.writeText(document.getElementById('gmail_token_copy_area').value); this.innerText='✅ Токен скопирован!';"
                                style="background:#a6e3a1;color:#11111b;border:none;padding:5px 10px;border-radius:4px;font-weight:bold;cursor:pointer;font-size:11px;">
                            📋 Копировать JSON-токен
                        </button>
                    </div>
                </div>
                <textarea id="gmail_token_copy_area" readonly rows="3" style="width:100%;background:#11111b;color:#a6e3a1;border:1px solid #313244;padding:6px;border-radius:4px;font-family:monospace;font-size:11px;">{html.escape(token_json)}</textarea>
            </div>
            """))
        except Exception as err:
            print(f"❌ Ошибка авторизации OAuth: {err}")
            if "invalid_grant" in str(err).lower():
                print("💡 Ссылка http://localhost/?code=... одноразовая и действует ~10 минут. Нажми «🔐 Авторизовать Gmail» ещё раз и возьми свежую ссылку!")

btn_oauth_start.on_click(on_oauth_start)
btn_oauth_finish.on_click(on_oauth_finish)
refresh_gmail_ui()

# --- ОСНОВНАЯ ЛОГИКА ШАГА 1 ---

def send_email_request(b):
    with output_step1:
        output_step1.clear_output()
        email = email_input.value.strip()
        if not email:
            display(HTML(make_status_banner_html("📭 Введите почту!", is_error=True)))
            return

        logs = []
        status_w = widgets.HTML(make_status_banner_html("📨 Отправляем запрос на получение кода..."))
        display(status_w)

        t_s1_start = time.perf_counter()
        summary_text = ""
        is_err = False
        try:
            session = requests.Session()
            session.headers.update(HEADERS)
            url_demo = f"{BASE_URL}/ru/demo/"

            t_get = time.perf_counter()
            res_get = session.get(url_demo, timeout=10)
            dt_get = time.perf_counter() - t_get
            logs.append(f"GET {url_demo} -> HTTP {res_get.status_code} ({dt_get:.2f} сек)")

            if res_get.status_code == 200:
                url_success = f"{BASE_URL}/ru/demo/success/"
                t_post = time.perf_counter()
                res_post = session.post(
                    url_success,
                    data={"demo_mail": email},
                    headers={"Referer": url_demo},
                    timeout=10
                )
                dt_post = time.perf_counter() - t_post
                logs.append(f"POST {url_success} -> HTTP {res_post.status_code} ({dt_post:.2f} сек)")

                res_post.encoding = 'utf-8'
                html_resp = res_post.text

                if res_post.status_code == 200 and 'Ваш код выслан на почту' in html_resp:
                    summary_text = "✅ Ваш код уже в пути! Проверьте свой почтовый ящик."
                elif res_post.status_code == 200 and ('не подходит' in html_resp or 'одноразовые' in html_resp):
                    summary_text = "⚠️ Указанная почта не подходит для получения тестового периода."
                    is_err = True
                elif "запрошен ранее" in html_resp or "уже высылали" in html_resp:
                    summary_text = "📛 Код на эту почту уже запрашивался ранее!"
                    is_err = True
                else:
                    summary_text = "⛔ Сервер не подтвердил отправку. Возможно, почта в чёрном списке."
                    is_err = True
            else:
                summary_text = f"❌ Ошибка доступа к странице демо. Код ответа: {res_get.status_code}"
                is_err = True
        except requests.RequestException as e:
            summary_text = f"📵 Ошибка сети: {e}"
            is_err = True

        dt_total = time.perf_counter() - t_s1_start
        logs.append(summary_text)
        logs.append(f"⏱️ Итого Шаг 1: {dt_total:.2f} сек")

        status_w.value = make_status_banner_html(f"{summary_text} (⏱️ {dt_total:.2f} сек)", is_error=is_err)
        display(HTML(make_collapsible_log_html(logs, f"📋 Лог Шага 1 (⏱️ {dt_total:.2f} сек)")))

# --- ОСНОВНОЙ СПОСОБ ШАГА 2: БЫСТРЫЙ HTTP API (БЕЗ БРАУЗЕРА) ---

def _is_private_ip(ip):
    return (
        ip.startswith("10.")
        or ip.startswith("192.168.")
        or ip.startswith("127.")
        or bool(re.match(r"^172\.(1[6-9]|2\d|3[01])\.", ip))
    )

def _extract_public_ips(obj):
    s = json.dumps(obj, ensure_ascii=False) if not isinstance(obj, str) else obj
    return [ip for ip in re.findall(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", s) if not _is_private_ip(ip)]

def _find_wg_ips_recursive(obj):
    found = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).lower()
            if any(tag in kl for tag in ("wg", "wireguard", "amnezia")):
                for ip in _extract_public_ips(v):
                    if ip not in found:
                        found.append(ip)
            else:
                for ip in _find_wg_ips_recursive(v):
                    if ip not in found:
                        found.append(ip)
    elif isinstance(obj, list):
        for item in obj:
            for ip in _find_wg_ips_recursive(item):
                if ip not in found:
                    found.append(ip)
    return found

def _extract_server_candidates(serverlist_text, location_val):
    loc_low = location_val.lower()
    candidates = []
    debug_matches = []

    try:
        data = json.loads(serverlist_text)
        if isinstance(data, dict):
            items = list(data.values())
        elif isinstance(data, list):
            items = data
        else:
            items = []

        matched = [it for it in items if isinstance(it, dict) and loc_low in json.dumps(it, ensure_ascii=False).lower()]
        debug_matches = matched

        for it in matched:
            for ip in _find_wg_ips_recursive(it):
                if ip not in candidates:
                    candidates.append(ip)

        for it in matched:
            services = it.get("services")
            if isinstance(services, dict):
                for svc_name, svc_val in services.items():
                    if svc_name.lower() == "httpd":
                        continue
                    for ip in _extract_public_ips(svc_val):
                        if ip not in candidates:
                            candidates.append(ip)

        for it in matched:
            for ip in _extract_public_ips(it):
                if ip not in candidates:
                    candidates.append(ip)
    except Exception:
        pass

    if not candidates:
        for m in re.finditer(re.escape(location_val), serverlist_text, re.IGNORECASE):
            chunk = serverlist_text[max(0, m.start() - 120):min(len(serverlist_text), m.end() + 400)]
            for ip in _extract_public_ips(chunk):
                if ip not in candidates:
                    candidates.append(ip)

    return candidates, debug_matches

def _extract_awg_value(page_html, version_val):
    soup = BeautifulSoup(page_html, "html.parser")
    for sel in soup.find_all("select"):
        for opt in sel.find_all("option"):
            txt = opt.get_text().lower()
            if "amnezia" in txt and version_val.lower() in txt:
                val = (opt.get("value") or "").strip()
                if val:
                    return val
    return "4" if version_val == "2.0" else "2"

def _extract_config_from_api_response(resp_text):
    text = resp_text.strip()
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            for v in obj.values():
                if isinstance(v, str) and "[Interface]" in v:
                    text = v
                    break
        elif isinstance(obj, str) and "[Interface]" in obj:
            text = obj
    except Exception:
        pass

    text = text.replace("\\r\\n", "\n").replace("\\n", "\n")
    if "<textarea" in text.lower():
        soup = BeautifulSoup(text, "html.parser")
        ta = soup.find("textarea")
        if ta:
            text = ta.get_text()
    return text

def run_http_config_generation(code, version_val, location_val):
    t_all = time.perf_counter()
    step_times = []
    logs = []
    def log_s2(m):
        logs.append(m)

    status_w = widgets.HTML(make_status_banner_html("⚡ [Быстрый HTTP] Получаем конфиг..."))
    display(status_w)

    log_s2("⚡ [Быстрый HTTP] Получаем сессию, параметры и список серверов...")
    sess = requests.Session()
    sess.headers.update(HEADERS)
    api_headers = {
        "Referer": CONFIG_URL,
        "Origin": "https://safeclick.email",
        "Accept": "*/*",
    }

    config_text = ""
    chosen_ip = ""
    mail_note = ""
    is_err = False
    summary_text = ""

    try:
        t0 = time.perf_counter()
        r_page = sess.get(CONFIG_URL, timeout=10)
        r_page.encoding = "utf-8"
        step_times.append(("Открытие страницы (сессия)", time.perf_counter() - t0))

        t0 = time.perf_counter()
        r_srv = sess.post(API_SERVERLIST_URL, data={"code": code}, headers=api_headers, timeout=10)
        r_srv.encoding = r_srv.apparent_encoding or "utf-8"
        step_times.append(("Список серверов", time.perf_counter() - t0))

        if r_srv.status_code != 200:
            summary_text = f"❌ API списка серверов вернул HTTP {r_srv.status_code}"
            log_s2(f"{summary_text}: {r_srv.text[:250]}")
            is_err = True
        else:
            candidates, debug_matches = _extract_server_candidates(r_srv.text, location_val)
            if not candidates:
                summary_text = f"⚠️ Сервер «{location_val}» не найден в ответе API (возможно, неверный код)."
                log_s2(summary_text)
                log_s2(f"Ответ serverlist: {r_srv.text[:350]}")
                is_err = True
            else:
                awg_val = _extract_awg_value(r_page.text, version_val)
                t0 = time.perf_counter()
                last_err = ""

                for ip_cand in candidates[:10]:
                    chosen_ip = ip_cand
                    log_s2(f"⚙️ Пробуем сервер: {location_val} ({ip_cand}), Версия = {version_val} (awg={awg_val})...")
                    r_cfg = sess.post(
                        API_GET_CONFIG_URL,
                        data={"code": code, "server": ip_cand, "awg": awg_val},
                        headers=api_headers,
                        timeout=12
                    )
                    r_cfg.encoding = "utf-8"

                    if r_cfg.status_code == 200:
                        candidate_cfg = _extract_config_from_api_response(r_cfg.text)
                        if "[Interface]" in candidate_cfg and "[Peer]" in candidate_cfg:
                            config_text = candidate_cfg
                            break
                        last_err = f"HTTP 200 без конфига: {r_cfg.text[:250]}"
                    else:
                        last_err = f"HTTP {r_cfg.status_code}: {r_cfg.text[:250]}"
                        if "can't find server" in r_cfg.text.lower() or "not supported" in r_cfg.text.lower():
                            continue
                        break

                step_times.append(("Запрос конфига", time.perf_counter() - t0))

                if config_text:
                    log_s2(f"🔐 Конфигурация успешно получена (IP: {chosen_ip})!")
                    if chk_send_gmail.value and CLIENT_SECRET_CFG:
                        t0 = time.perf_counter()
                        try:
                            ok_m, m_msg = send_code_to_own_gmail(code, log_fn=log_s2)
                            mail_note = " • ✉️ Письмо отправлено" if ok_m else " • ⚠️ Письмо не отправлено"
                        except Exception as mail_err:
                            log_s2(f"⚠️ Не удалось отправить письмо на Gmail: {mail_err}")
                            mail_note = " • ⚠️ Ошибка Gmail"
                        step_times.append(("Отправка на Gmail", time.perf_counter() - t0))
                    summary_text = f"🔐 Конфиг получен ({location_val}: {chosen_ip}){mail_note}"
                else:
                    is_err = True
                    summary_text = f"❌ Не удалось получить конфиг ({last_err}). Попробуй «🐢 Резервный способ»."
                    log_s2(summary_text)
                    if debug_matches:
                        log_s2(f"🔎 Объект сервера: {json.dumps(debug_matches, ensure_ascii=False)[:900]}")

    except Exception as err:
        is_err = True
        summary_text = f"❌ Ошибка быстрого HTTP-способа: {err}"
        log_s2(summary_text)

    dt_total = time.perf_counter() - t_all
    timing_str = " • ".join(f"{k}: {v:.2f}с" for k, v in step_times)
    log_s2("")
    log_s2(f"⏱️ Тайминг Шага 2 (HTTP): {timing_str} | 🏁 Итого: {dt_total:.2f} сек")

    status_w.value = make_status_banner_html(f"{summary_text} • ⏱️ {dt_total:.2f} сек", is_error=is_err)
    if config_text:
        display(HTML(make_collapsible_config_html(config_text)))
    display(HTML(make_collapsible_log_html(logs, f"📋 Лог выполнения HTTP (⏱️ {dt_total:.2f} сек)")))

# --- РЕЗЕРВНЫЙ СПОСОБ ШАГА 2: PLAYWRIGHT С ЖИВЫМ ЦВЕТНЫМ ПРОГРЕСС-БАРОМ ---

def ensure_playwright_on_demand(progress_w, t_start, log_fn):
    t0 = time.perf_counter()
    need_pip = False
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        need_pip = True

    est_total = 48.0 if need_pip else 10.0

    if need_pip:
        log_fn("📦 Первый запуск: устанавливаем Playwright (pip)...")
        progress_w.value = make_progress_html(2, "Устанавливаем Playwright (pip)...", time.perf_counter() - t_start, est_total)
        rc, out, err = run_popen_with_progress(
            [sys.executable, "-m", "pip", "install", "playwright"],
            progress_w, "Устанавливаем пакет Playwright (pip)...",
            t_start, 2, 22, 13.0, est_total
        )
        if rc != 0:
            raise RuntimeError(f"Ошибка pip install playwright: {err}")
        log_fn("✅ Пакет playwright установлен.")
        from playwright.async_api import async_playwright

    async def _check():
        async with async_playwright() as p:
            b = await p.chromium.launch(headless=True)
            await b.close()

    loop = get_event_loop_safe()
    try:
        loop.run_until_complete(_check())
    except Exception:
        est_total = 48.0
        log_fn("⬇️ Скачиваем Chromium Headless Shell и системные зависимости...")
        progress_w.value = make_progress_html(24, "Скачиваем Chromium и системные зависимости...", time.perf_counter() - t_start, est_total)
        rc, out, err = run_popen_with_progress(
            [sys.executable, "-m", "playwright", "install", "chromium", "--only-shell", "--with-deps"],
            progress_w, "Скачиваем Chromium Headless Shell и библиотеки...",
            t_start, 24, 82, 27.0, est_total
        )
        if rc != 0:
            raise RuntimeError(f"Ошибка установки Chromium: {err}")
        log_fn("✅ Chromium и зависимости установлены.")

    return async_playwright, time.perf_counter() - t0, est_total

async def run_browser_automation(async_playwright, code, version_val, location_val, prep_sec, progress_w, t_all, est_total, logs):
    step_times = []
    def log_pw(m):
        logs.append(m)

    if prep_sec > 0.5:
        step_times.append(("Подготовка/установка Playwright", prep_sec))

    progress_w.value = make_progress_html(84, "Запускаем Headless Chromium...", time.perf_counter() - t_all, est_total)
    log_pw("🌐 Запускаем Headless Chromium...")
    t0 = time.perf_counter()

    config_text = ""
    summary_text = ""
    is_err = False
    mail_note = ""

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(user_agent=HEADERS["User-Agent"])
        page = await context.new_page()
        step_times.append(("Запуск браузера", time.perf_counter() - t0))

        debug_api_info = []
        async def on_response(resp):
            if "vpn_get_config_wg" in resp.url or "serverlist" in resp.url:
                req_data = resp.request.post_data or ""
                if code and code in req_data:
                    req_data = req_data.replace(code, "<CODE>")
                try:
                    body_txt = await resp.text()
                except Exception:
                    body_txt = ""
                debug_api_info.append(f"{resp.request.method} {resp.url} -> HTTP {resp.status} | data={req_data} | resp={body_txt[:140]}")
        page.on("response", on_response)

        try:
            progress_w.value = make_progress_html(87, "Загружаем страницу safeclick.email...", time.perf_counter() - t_all, est_total)
            log_pw("⏬ Загружаем страницу...")
            t0 = time.perf_counter()
            await page.goto(CONFIG_URL, wait_until="networkidle", timeout=30000)
            step_times.append(("Загрузка страницы", time.perf_counter() - t0))

            progress_w.value = make_progress_html(90, "Проверяем баннер cookie...", time.perf_counter() - t_all, est_total)
            t0 = time.perf_counter()
            accept_btn = page.locator("text=/accept all/i").first
            try:
                await accept_btn.wait_for(state="visible", timeout=1500)
                await accept_btn.click()
                await page.wait_for_timeout(700)
                log_pw("🍪 Баннер cookie принят.")
            except:
                log_pw("🔍 Баннер cookie не появился.")
            step_times.append(("Проверка cookie", time.perf_counter() - t0))

            progress_w.value = make_progress_html(93, "Раскрываем вкладку и вводим код...", time.perf_counter() - t_all, est_total)
            t0 = time.perf_counter()
            tab_accordion = page.locator("text=/Основной этап/i").first
            if await tab_accordion.count() > 0:
                await tab_accordion.click()
                await page.wait_for_timeout(500)
            step_times.append(("Раскрытие вкладки", time.perf_counter() - t0))

            t0 = time.perf_counter()
            input_field = page.locator("input[name='code'], input[placeholder*='Код доступа']").first
            if not await input_field.is_visible():
                await input_field.evaluate("(el, val) => { el.value = val; el.dispatchEvent(new Event('input')); }", code)
            else:
                await input_field.fill(code)

            btn_continue = page.locator("button:has-text('Продолжить'), input[value*='Продолжить'], a:has-text('Продолжить')").first
            if await btn_continue.count() > 0:
                await btn_continue.click(force=True)
            else:
                await input_field.press("Enter")

            await page.wait_for_timeout(500)
            step_times.append(("Ввод кода + раскрытие (0.5с)", time.perf_counter() - t0))

            progress_w.value = make_progress_html(96, f"Выбираем {version_val} / {location_val} и генерируем конфиг...", time.perf_counter() - t_all, est_total)
            t0 = time.perf_counter()
            selects = page.locator("select")
            if await selects.count() >= 2:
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
                    log_pw(f"⚙️ Выбрано: Версия = {version_val}, Сервер = {location_val}")
                except Exception as s_err:
                    log_pw(f"⚠️ Ошибка выпадающего списка: {s_err}")

            btn_create = page.locator("button:has-text('Создать'), input[value*='Создать']").first
            if await btn_create.count() > 0:
                await btn_create.click(force=True)

            textareas = page.locator("textarea")
            for _ in range(15):
                if await textareas.count() > 0:
                    txt = await textareas.first.input_value() or await textareas.first.inner_text()
                    if "[Interface]" in txt and "[Peer]" in txt:
                        config_text = txt
                        break
                await page.wait_for_timeout(300)

            if not config_text or "[Interface]" not in config_text:
                body_txt = await page.evaluate("() => document.body.innerText")
                if "[Interface]" in body_txt and "[Peer]" in body_txt:
                    config_text = body_txt
            step_times.append(("Выбор настроек и генерация", time.perf_counter() - t0))

            if config_text:
                log_pw("🔐 Конфигурация успешно получена!")
                if chk_send_gmail.value and CLIENT_SECRET_CFG:
                    t0 = time.perf_counter()
                    try:
                        ok_m, _ = send_code_to_own_gmail(code, log_fn=log_pw)
                        mail_note = " • ✉️ Письмо отправлено" if ok_m else " • ⚠️ Письмо не отправлено"
                    except Exception as mail_err:
                        log_pw(f"⚠️ Не удалось отправить письмо на Gmail: {mail_err}")
                        mail_note = " • ⚠️ Ошибка Gmail"
                    step_times.append(("Отправка на Gmail", time.perf_counter() - t0))
                summary_text = f"🔐 Конфиг получен через браузер ({location_val}){mail_note}"
            else:
                is_err = True
                summary_text = "🔍 Конфиг не найден на странице."
                log_pw(summary_text)

        except Exception as err:
            is_err = True
            summary_text = f"❌ Ошибка Playwright: {err}"
            log_pw(summary_text)
        finally:
            await browser.close()

    total_step2 = time.perf_counter() - t_all
    timing_str = " • ".join(f"{k}: {v:.2f}с" for k, v in step_times)
    log_pw("")
    log_pw(f"⏱️ Тайминг Шага 2 (Браузер): {timing_str} | 🏁 Итого: {total_step2:.2f} сек")

    if debug_api_info:
        log_pw("📡 Отладка API браузера:")
        for line in debug_api_info:
            log_pw(f"   • {line}")

    progress_w.value = make_status_banner_html(f"{summary_text} • ⏱️ {total_step2:.2f} сек", is_error=is_err)
    if config_text:
        display(HTML(make_collapsible_config_html(config_text)))
    display(HTML(make_collapsible_log_html(logs, f"📋 Лог выполнения Браузера (⏱️ {total_step2:.2f} сек)")))

# --- ОБРАБОТЧИКИ КНОПОК ---

def on_gen_http(b):
    with output_step2:
        output_step2.clear_output()
        code = code_input.value.strip()
        if not code:
            display(HTML(make_status_banner_html("❌ Введи код из письма!", is_error=True)))
            return
        run_http_config_generation(code, version_select.value, location_select.value)

def on_fallback_pw(b):
    with output_step2:
        output_step2.clear_output()
        code = code_input.value.strip()
        if not code:
            display(HTML(make_status_banner_html("❌ Введи код из письма!", is_error=True)))
            return
        t_start = time.perf_counter()
        logs = []
        progress_w = widgets.HTML(make_progress_html(0, "Инициализация резервного способа...", 0, 48))
        display(progress_w)
        try:
            async_playwright_fn, prep_sec, est_total = ensure_playwright_on_demand(progress_w, t_start, logs.append)
            loop = get_event_loop_safe()
            loop.run_until_complete(run_browser_automation(
                async_playwright_fn,
                code,
                version_select.value,
                location_select.value,
                prep_sec,
                progress_w,
                t_start,
                est_total,
                logs
            ))
        except Exception as err:
            logs.append(f"❌ Не удалось запустить резервный способ: {err}")
            progress_w.value = make_status_banner_html(f"❌ Ошибка резервного способа: {err}", is_error=True)
            display(HTML(make_collapsible_log_html(logs, "📋 Лог ошибки резервного способа")))

def on_only_send_gmail(b):
    with output_step2:
        output_step2.clear_output()
        code = code_input.value.strip()
        if not code:
            display(HTML(make_status_banner_html("❌ Введи код из письма в поле Шага 2!", is_error=True)))
            return
        logs = []
        t0 = time.perf_counter()
        try:
            ok, msg = send_code_to_own_gmail(code, log_fn=logs.append)
            dt = time.perf_counter() - t0
            logs.append(f"⏱️ Отправка заняла: {dt:.2f} сек")
            display(HTML(make_status_banner_html(f"{msg} (⏱️ {dt:.2f} сек)", is_error=not ok)))
            display(HTML(make_collapsible_log_html(logs, f"📋 Лог отправки Gmail (⏱️ {dt:.2f} сек)")))
        except Exception as mail_err:
            dt = time.perf_counter() - t0
            err_msg = f"❌ Ошибка отправки на Gmail: {mail_err}"
            logs.append(err_msg)
            display(HTML(make_status_banner_html(err_msg, is_error=True)))
            display(HTML(make_collapsible_log_html(logs, f"📋 Лог ошибки Gmail (⏱️ {dt:.2f} сек)")))

btn_send_email.on_click(send_email_request)
btn_gen_http.on_click(on_gen_http)
btn_fallback_pw.on_click(on_fallback_pw)
btn_only_send_gmail.on_click(on_only_send_gmail)

# --- СБОРКА ИНТЕРФЕЙСА И МОДАЛЬНОГО ОКНА СПРАВКИ ---

header_and_help_widget = widgets.HTML("""
<div style="background-color: #1e1e2e; padding: 15px; border-radius: 8px; font-family: sans-serif; margin-bottom: 10px; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap;">
    <div>
        <h2 style="color: #cba6f7; margin: 0 0 5px 0;">📨 FREE ACCESS GRABBER (FAG)</h2>
        <p style="color: #a6adc8; margin: 0; font-size: 13px;">Генератор конфигураций AmneziaWG (быстрый HTTP-режим + резервный браузер + копия в Gmail)</p>
    </div>
    <button onclick="document.getElementById('fag_help_modal').style.display='flex';"
            style="background: #313244; color: #89b4fa; border: 1px solid #89b4fa; padding: 8px 16px; border-radius: 6px; font-weight: bold; cursor: pointer; font-size: 13px; white-space: nowrap;">
        📖 Справка
    </button>
</div>

<div id="fag_help_modal"
     onclick="if(event.target === this) this.style.display='none';"
     style="display: none; position: fixed; inset: 0; background: rgba(11, 11, 18, 0.82); z-index: 9999; justify-content: center; align-items: center; padding: 16px; box-sizing: border-box; font-family: sans-serif;">
    <div style="background: #181825; border: 1px solid #89b4fa; border-radius: 10px; max-width: 760px; width: 100%; max-height: 92%; display: flex; flex-direction: column; box-shadow: 0 12px 36px rgba(0,0,0,0.65);">
        <div style="display: flex; justify-content: space-between; align-items: center; padding: 12px 16px; border-bottom: 1px solid #313244; background: #1e1e2e; border-radius: 10px 10px 0 0;">
            <b style="color: #89b4fa; font-size: 14px;">📖 Справка: настройка почты, Google Auth Platform и localhost</b>
            <button onclick="document.getElementById('fag_help_modal').style.display='none';"
                    style="background: #f38ba8; color: #11111b; border: none; padding: 5px 12px; border-radius: 5px; font-weight: bold; cursor: pointer; font-size: 12px;">
                ✖ Закрыть
            </button>
        </div>
        <div style="padding: 14px 18px; overflow-y: auto; color: #cdd6f4; font-size: 12.5px; line-height: 1.55;">
            <p style="margin-top:0;"><b>1. Зачем нужен скрипт?</b><br>
            Автоматизирует получение 24-часового тестового конфига <b>AmneziaWG</b>: на Шаге 1 запрашивает код на почту, на Шаге 2 собирает готовый конфиг (быстрым HTTP-способом за ~1.5 сек или через резервный браузер) и при желании отправляет резервную копию кода с инструкцией к тебе на Gmail с пометкой <code>*COLAB*</code>.</p>

            <p><b>2. Какая почта подходит?</b></p>
            <ul style="margin:4px 0 10px 0; padding-left:18px;">
                <li><b>Для Шага 1 (запрос тестового кода):</b> обычная почта (Gmail, Яндекс, Mail.ru и т.п.) либо временная почта <b>EmailOnDeck</b> (большинство других одноразовых сервисов сайт блокирует).</li>
                <li><b>Для отправки копий (Gmail API):</b> твой личный аккаунт Google (<code>@gmail.com</code> или Google Workspace), в котором настроен проект Google Cloud.</li>
            </ul>

            <p><b>3. Как создать <code>client_secret_...json</code> в новом Google Cloud Console (Google Auth Platform):</b></p>
            <ol style="margin:4px 0 10px 0; padding-left:18px;">
                <li>Открой <a href="https://console.cloud.google.com/" target="_blank" style="color:#89b4fa;">console.cloud.google.com</a> и создай проект (или выбери существующий).</li>
                <li>Перейди в <b>APIs &amp; Services → Library</b>, найди <b>Gmail API</b> и нажми <b>Enable</b>.</li>
                <li>Открой в левом меню <b>☰ → Google Auth platform</b> (разделы: <i>Overview, Branding, Audience, Clients, Data Access</i>) и нажми <b>Get Started</b>:
                    <ul style="margin:3px 0; padding-left:18px;">
                        <li><b>Быстрый вариант (Personal mode):</b> если мастер предлагает <i>Quick setup for personal use (Personal mode)</i> — выбирай его. Такой проект работает только для твоего аккаунта и не сбрасывает токен каждые 7 дней.</li>
                        <li><b>Стандартный вариант (Branding + Audience):</b> в <b>Branding</b> укажи любое <i>App name</i> и свой <i>User support email</i>; в <b>Audience</b> выбери <b>External</b> (пункт <i>Internal</i> есть только у корпоративных Google Workspace). В статусе <b>Testing</b> токен живёт ровно <b>7 дней</b> (и нужно добавить себя в <i>Test users</i>), поэтому нажми там же <b>Publish App</b> (статус <i>In production</i>) — проходить проверку Google для личного использования не нужно.</li>
                    </ul>
                </li>
                <li><i>(Опционально)</i> В <b>Google Auth platform → Data Access</b> можно добавить разрешения <code>gmail.send</code> и <code>gmail.metadata</code>.</li>
                <li>Перейди в <b>Google Auth platform → Clients → + Create client</b>, выбери <b>Application type: Desktop app</b> (Настольное приложение), введи имя и нажми <b>Create → Download JSON</b>.</li>
            </ol>

            <p><b>4. Секреты Colab и авторизация (⚠️ ВАЖНО ПРО <code>localhost</code>!):</b></p>
            <ol style="margin:4px 0 0 0; padding-left:18px;">
                <li>Слева в Colab нажми <b>🔑 (Секреты)</b> → добавь <code>GOOGLE_CLIENT_SECRET</code>, вставь внутрь <b>весь текст JSON</b> из скачанного файла (начинается с <code>{</code>) и включи тумблер доступа.</li>
                <li>Нажми в скрипте <b>«🔐 Авторизовать Gmail»</b> и перейди по сгенерированной ссылке. Если появится экран <i>«Приложение не проверено»</i> — нажми <b>«Дополнительно» → «Перейти на страницу ... (небезопасно)»</b> и разреши доступ.</li>
                <li style="background:#312418; border-left:3px solid #fab387; padding:8px 10px; margin:6px 0; border-radius:4px;">
                    <b>⚠️ ПРО <code>localhost</code> В КОНЦЕ АВТОРИЗАЦИИ — НЕ ПУТАЙ С ПОСТОЯННЫМ ТОКЕНОМ!</b><br>
                    • После подтверждения браузер перенаправит на адрес <code>http://localhost/?code=4/0A...&amp;scope=...</code> и напишет <b>«Не удаётся получить доступ к сайту»</b>. Это нормально — сервер работает в Colab, а не на твоём ПК.<br>
                    • Эта ссылка с <code>localhost/?code=...</code> — <b>ОДНОРАЗОВАЯ</b> (сгорает после 1-го использования или через ~10 минут)! <b>НЕ вставляй её в секрет <code>GOOGLE_GMAIL_TOKEN</code></b> (иначе будет ошибка <code>начинается с 'h'</code> или <code>invalid_grant</code>).<br>
                    • Вставь всю ссылку <code>http://localhost/?code=...</code> в <b>поле ввода прямо здесь в интерфейсе</b> и нажми <b>«✅ Подтвердить вход»</b>.
                </li>
                <li>После нажатия «Подтвердить вход» появится <b>зелёная плашка с кнопками копирования</b> и настоящим постоянным JSON-токеном (<code>{"token": ..., "refresh_token": ...}</code>). Вот <b>его</b> один раз скопируй в Секрет Colab под именем <code>GOOGLE_GMAIL_TOKEN</code> (и включи тумблер) — больше авторизовываться не придётся.</li>
            </ol>
        </div>
    </div>
</div>
""")

step1_box = widgets.VBox([
    widgets.HTML("<b>Шаг 1: Запрос тестового кода</b>"),
    widgets.HBox([email_input, btn_send_email]),
    output_step1
], layout=widgets.Layout(padding='10px', border='1px solid #313244', border_radius='6px', margin='0 0 10px 0'))

step2_box = widgets.VBox([
    widgets.HTML("<b>Шаг 2: Сборка конфига AmneziaWG и отправка на Gmail</b>"),
    widgets.HBox([code_input, version_select]),
    widgets.HBox([location_select, btn_gen_http]),
    widgets.HBox([btn_fallback_pw, btn_only_send_gmail]),
    chk_send_gmail,
    gmail_status_html,
    oauth_box,
    output_step2
], layout=widgets.Layout(padding='10px', border='1px solid #313244', border_radius='6px', margin='0 0 10px 0'))

warning_widget = widgets.HTML("""
<div style="background-color: #311b1b; border-left: 4px solid #f38ba8; padding: 10px 15px; border-radius: 4px; margin-top: 10px; font-family: sans-serif;">
    <b style="color: #f38ba8;">📌 Важно при завершении:</b>
    <ul style="color: #cdd6f4; margin: 5px 0 0 0; padding-left: 20px; font-size: 12px;">
        <li>Нажмите иконку корзины <b>🗑️</b> у ячейки.</li>
        <li>Выберите: <b>Среда выполнения 🡢 Отключиться от среды выполнения и удалить её</b>.</li>
    </ul>
</div>
""")

stage_timings.append(("Сборка интерфейса и проверка Gmail", time.perf_counter() - _t_ui0))
_total_sec = time.perf_counter() - _SCRIPT_START

diag_logs.append("")
diag_logs.append("─" * 44)
diag_logs.append("⏱️ ВРЕМЯ ЗАГРУЗКИ ПО ЭТАПАМ:")
for label, sec in stage_timings:
    diag_logs.append(f"  • {label}: {fmt_sec(sec)}")
diag_logs.append(f"🏁 ИТОГО общее время загрузки: {fmt_sec(_total_sec)}")

escaped_logs = html.escape("\n".join(diag_logs))
status_color = "#f9e2af" if has_warnings else "#a6e3a1"
diag_status_label = "⚠️ Есть предупреждения" if has_warnings else "✅ Ошибок не обнаружено"

diag_widget = widgets.HTML(f"""
<details style="background-color: #181825; border: 1px solid #313244; border-radius: 6px; padding: 10px 14px; font-family: sans-serif; margin-bottom: 10px;">
    <summary style="color: #cdd6f4; font-size: 13px; font-weight: bold; cursor: pointer; outline: none; user-select: none;">
        🛠️ Автопроверка и диагностика (<span style="color: {status_color};">{diag_status_label}</span> • ⏱️ {fmt_sec(_total_sec)})
    </summary>
    <pre style="background-color: #11111b; color: #cdd6f4; padding: 10px; border-radius: 6px; border: 1px solid #313244; font-size: 12px; line-height: 1.45; margin: 10px 0 0 0; white-space: pre-wrap; max-height: 300px; overflow-y: auto; font-family: monospace;">{escaped_logs}</pre>
</details>
""")

display(header_and_help_widget, diag_widget, step1_box, step2_box, warning_widget)
