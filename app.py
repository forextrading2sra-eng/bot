import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import httpx
import psycopg
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from psycopg.rows import dict_row

from web_ui import HTML_PAGE

BOT_TOKEN = os.environ["BOT_TOKEN"]
DATABASE_URL = os.environ["DATABASE_URL"]
CRON_SECRET = os.environ["CRON_SECRET"]
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
WEB_URL = os.getenv("WEB_URL", "").rstrip("/")
SUPPORT_BOT_USERNAME = os.getenv("SUPPORT_BOT_USERNAME", "").lstrip("@")
SUPPORT_BOT_TOKEN = os.getenv("SUPPORT_BOT_TOKEN", "").strip()
ADMIN_CHAT_ID = int(os.getenv("ADMIN_CHAT_ID", "0") or "0")
FEED_URL = os.getenv(
    "FF_FEED_URL",
    "https://" + "nfs.faireconomy.media" + "/ff_calendar_thisweek.json",
)
TG_API = "https://" + "api.telegram.org" + f"/bot{BOT_TOKEN}"

LAST_SYNC = None
RSS_CACHE = {}

BANK_RSS = {
    "USD": "https://" + "www.federalreserve.gov" + "/feeds/press_monetary.xml",
    "EUR": "https://" + "www.ecb.europa.eu" + "/rss/press.html",
    "GBP": "https://" + "www.bankofengland.co.uk" + "/rss/speeches",
}

BANK_PAGE = {
    "USD": "https://" + "www.federalreserve.gov" + "/newsevents/speeches.htm",
    "EUR": "https://" + "www.ecb.europa.eu" + "/press/key/html/index.en.html",
    "GBP": "https://" + "www.bankofengland.co.uk" + "/news/speeches",
    "JPY": "https://" + "www.boj.or.jp" + "/en/about/press/index.htm",
    "CAD": "https://" + "www.bankofcanada.ca" + "/press/speeches/",
    "AUD": "https://" + "www.rba.gov.au" + "/speeches/",
    "NZD": "https://" + "www.rbnz.govt.nz" + "/news-and-events/speeches",
    "CHF": "https://" + "www.snb.ch" + "/en/publications/communication/speeches",
}

DEFAULT_RATES = [
    ("USD", "Fed", "3.75%"),
    ("EUR", "ECB", "2.65%"),
    ("GBP", "BOE", "4.00%"),
    ("JPY", "BOJ", "0.50%"),
    ("CAD", "BOC", "2.75%"),
    ("AUD", "RBA", "4.85%"),
    ("NZD", "RBNZ", "3.00%"),
    ("CHF", "SNB", "0.00%"),
]

RATE_EVENTS = {
    "USD": ("Fed", ("federal funds rate",)),
    "EUR": ("ECB", ("main refinancing rate", "deposit facility rate")),
    "GBP": ("BOE", ("official bank rate",)),
    "JPY": ("BOJ", ("boj policy rate",)),
    "CAD": ("BOC", ("overnight rate",)),
    "AUD": ("RBA", ("cash rate",)),
    "NZD": ("RBNZ", ("official cash rate",)),
    "CHF": ("SNB", ("snb policy rate",)),
}

app = FastAPI()


def db():
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def init_db():
    with db() as con:
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS events (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                currency TEXT NOT NULL,
                impact TEXT NOT NULL,
                event_time TIMESTAMPTZ NOT NULL,
                forecast TEXT NOT NULL DEFAULT '-',
                previous TEXT NOT NULL DEFAULT '-',
                actual TEXT NOT NULL DEFAULT '',
                notified BOOLEAN NOT NULL DEFAULT FALSE,
                warned BOOLEAN NOT NULL DEFAULT FALSE
            );
            ALTER TABLE events ADD COLUMN IF NOT EXISTS warned BOOLEAN NOT NULL DEFAULT FALSE;
            CREATE TABLE IF NOT EXISTS subscribers (
                chat_id BIGINT PRIMARY KEY
            );
            CREATE TABLE IF NOT EXISTS rates (
                cur TEXT PRIMARY KEY,
                bank TEXT NOT NULL,
                rate TEXT NOT NULL,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        for cur, bank, rate in DEFAULT_RATES:
            con.execute(
                """
                INSERT INTO rates (cur, bank, rate) VALUES (%s, %s, %s)
                ON CONFLICT (cur) DO UPDATE
                SET rate = CASE WHEN rates.rate = '-' THEN EXCLUDED.rate ELSE rates.rate END
                """,
                (cur, bank, rate),
            )


@app.on_event("startup")
def on_startup():
    init_db()


def is_speech(title: str) -> bool:
    t = title.lower()
    return any(k in t for k in ("speaks", "speech", "press conference", "testifies", "remarks"))


def maybe_update_rate(con, currency: str, title: str, impact: str, actual: str):
    if impact != "High" or not actual or "%" not in actual:
        return
    cfg = RATE_EVENTS.get(currency)
    if not cfg:
        return
    bank, keys = cfg
    tl = title.lower()
    if not any(k in tl for k in keys):
        return
    clean = actual.strip()
    if not re.fullmatch(r"\d+(?:\.\d+)?%(?:-\d+(?:\.\d+)?%)?", clean):
        return
    con.execute(
        """
        INSERT INTO rates (cur, bank, rate, updated_at)
        VALUES (%s, %s, %s, NOW())
        ON CONFLICT (cur) DO UPDATE SET rate = EXCLUDED.rate, updated_at = NOW()
        """,
        (currency, bank, clean),
    )


def pick_source(cur: str, title: str, speech: bool) -> str:
    tl = title.lower()
    if cur == "USD" and not speech:
        if any(k in tl for k in ("cpi", "ppi", "payroll", "nfp", "unemployment", "jobless")):
            return "https://" + "www.bls.gov" + "/newsroom/"
        if any(k in tl for k in ("gdp", "pce", "personal income", "trade")):
            return "https://" + "www.bea.gov" + "/news/current-releases"
    return BANK_PAGE.get(cur, "")


async def get_bank_headline(cur: str) -> str:
    url = BANK_RSS.get(cur)
    if not url:
        return ""
    now = datetime.now(timezone.utc)
    cached = RSS_CACHE.get(cur)
    if cached and (now - cached[0]) < timedelta(minutes=20):
        return cached[1]
    title = ""
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
            r = await client.get(url, headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code == 200:
                root = ET.fromstring(r.text)
                el = root.find(".//item/title")
                if el is not None and el.text:
                    title = el.text.strip()
    except Exception:
        title = ""
    RSS_CACHE[cur] = (now, title)
    return title


async def tg_send(chat_id: int, text: str, markup=None):
    body = {"chat_id": chat_id, "text": text[:4000]}
    if markup:
        body["reply_markup"] = markup
    async with httpx.AsyncClient(timeout=15) as client:
        await client.post(f"{TG_API}/sendMessage", json=body)


async def sync_calendar(force: bool = False) -> list[dict]:
    global LAST_SYNC
    now = datetime.now(timezone.utc)
    if not force and LAST_SYNC and (now - LAST_SYNC) < timedelta(minutes=2):
        return []
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.get(FEED_URL, headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code == 429:
                LAST_SYNC = now
                return []
            r.raise_for_status()
            items = r.json()
        LAST_SYNC = now
    except Exception:
        return []

    released = []
    with db() as con:
        for e in items:
            impact = e.get("impact", "")
            if impact not in ("High", "Medium"):
                continue
            currency = (e.get("country") or "").upper()
            title = e.get("title") or ""
            dt = datetime.fromisoformat(e["date"]).astimezone(timezone.utc)
            forecast = (e.get("forecast") or "").strip() or "-"
            previous = (e.get("previous") or "").strip() or "-"
            actual = (e.get("actual") or "").strip()
            eid = f"{currency}|{title}|{dt.isoformat()}"
            row = con.execute(
                """
                INSERT INTO events (id, title, currency, impact, event_time, forecast, previous, actual)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    impact = EXCLUDED.impact,
                    forecast = EXCLUDED.forecast,
                    previous = EXCLUDED.previous,
                    actual = CASE WHEN EXCLUDED.actual <> '' THEN EXCLUDED.actual ELSE events.actual END
                RETURNING id, title, currency, impact, event_time, forecast, previous, actual, notified
                """,
                           (eid, title, currency, impact, dt, forecast, previous, actual),
            ).fetchone()
            maybe_update_rate(con, currency, title, impact, row["actual"])
            if row["actual"] and not row["notified"] and row["impact"] == "High":
                released.append(row)
                con.execute("UPDATE events SET notified = TRUE WHERE id = %s", (row["id"],))
    return released


@app.get("/board", response_class=HTMLResponse)
def board_page():
    return HTML_PAGE


@app.get("/api/board")
async def board_api():
    await sync_calendar()
    now = datetime.now(timezone.utc)
    with db() as con:
        rows = con.execute(
            "SELECT * FROM events WHERE event_time >= %s AND event_time < %s ORDER BY event_time ASC LIMIT 250",
            (now - timedelta(days=30), now + timedelta(days=7)),
        ).fetchall()
        rates = con.execute("SELECT cur, bank, rate FROM rates ORDER BY cur ASC").fetchall()

    out = []
    breaking = None
    for r in rows:
        sp = is_speech(r["title"])
        headline = await get_bank_headline(r["currency"]) if sp else ""
        item = {
            "currency": r["currency"],
            "title": r["title"],
            "impact": r["impact"],
            "utc_time": r["event_time"].astimezone(timezone.utc).isoformat(),
            "previous": r["previous"],
            "forecast": r["forecast"],
            "actual": r["actual"],
            "is_speech": sp,
            "headline": headline,
            "source_url": pick_source(r["currency"], r["title"], sp),
        }
        out.append(item)
        if r["impact"] == "High" and r["actual"]:
            breaking = item
    return {"events": out, "rates": rates, "breaking": breaking}


@app.get("/api/news")
async def news_api():
    items = []
    for cur, url in BANK_RSS.items():
        try:
            async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
                r = await client.get(url, headers={"User-Agent": "Mozilla/5.0"})
                if r.status_code != 200:
                    continue
            root = ET.fromstring(r.text)
            for it in root.findall(".//item")[:5]:
                t = (it.findtext("title") or "").strip()
                lk = (it.findtext("link") or BANK_PAGE.get(cur, "")).strip()
                if t:
                    items.append({"cur": cur, "title": t, "url": lk})
        except Exception:
            continue
    return {"items": items}


@app.post("/api/ai-ask")
async def ai_ask(req: Request):
    body = await req.json()
    q = (body.get("q") or "").strip()[:400]
    raw_lang = body.get("lang")
    lang = raw_lang if raw_lang in ("am", "en", "ar") else "am"
    tails = {
        "am": "ይህ ግምት ብቻ ነው — ትክክለኛ ነገር አይደለም።",
        "en": "This is only a rough idea — not a guarantee.",
        "ar": "هذا تقدير تقريبي فقط — وليس أمراً مضموناً.",
    }
    tail = tails[lang]
    if not q:
        return {"text": tail}
    if not GEMINI_API_KEY:
        fallbacks = {
            "am": "ቁጥሩ ከሚጠበቀው በላይ ሲሆን ያ ገንዘብ ብዙ ጊዜ ሊጠነክር ይችላል፤ ሲያንስ ደግሞ ሊዳከም ይችላል። ዋጋ ግን በሁለቱም አቅጣጫ ሊዘል ይችላል።",
            "en": "When data beats forecast, that currency often strengthens first; when it misses, it often weakens. Both directions can still spike.",
            "ar": "عندما يأتي الرقم أعلى من المتوقع قد تقوى العملة أولاً، وعندما يأتي أقل قد تضعف. ومع ذلك قد يتحرك السعر في الاتجاهين.",
        }
        return {"text": f"{fallbacks[lang]}\n\n{tail}"}

    lang_rule = {
        "am": "በቀላል አማርኛ መልስ",
        "en": "Answer in simple English",
        "ar": "أجب بعربية بسيطة",
    }[lang]
    prompt = (
        f"{lang_rule} in 3 short lines for a beginner forex trader. "
        "Explain what the news is and what could happen. Do not give Buy or Sell advice.\n\n"
        f"Question: {q}"
    )
    host = "generativelanguage" + ".googleapis.com"
    url = f"https://{host}/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
    txt = ""
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(url, json={"contents": [{"parts": [{"text": prompt}]}]})
            if r.status_code == 200:
                txt = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception:
        txt = ""
    return {"text": f"{txt}\n\n{tail}" if txt else tail}


@app.post("/webhook")
async def webhook(req: Request):
    data = await req.json()
    msg = data.get("message")
    if not msg:
        return {"ok": True}
    chat_id = msg["chat"]["id"]
    with db() as con:
        con.execute(
            "INSERT INTO subscribers (chat_id) VALUES (%s) ON CONFLICT DO NOTHING",
            (chat_id,),
        )
    kb = []
    if WEB_URL:
        kb.append([{"text": "Pain Zone Web ክፈት", "url": f"{WEB_URL}/board"}])
    if SUPPORT_BOT_USERNAME:
        kb.append([{"text": "Support Team", "url": "https://" + "t.me" + f"/{SUPPORT_BOT_USERNAME}"}])
    welcome = (
        "እንኳን ወደ Pain Zone በደህና መጡ።\n"
        "ገበያው ስሜት አይሰማውም — ቁጥሩን ሳታይ ዘለህ አትግባ።\n"
        "ከታች ያለውን Web ክፈትና ቀን፣ ሰዓት እና 3ቱን አምዶች እይ።"
    )
    await tg_send(chat_id, welcome, {"inline_keyboard": kb} if kb else None)
    return {"ok": True}


@app.post("/support-webhook")
async def support_webhook(req: Request):
    if not SUPPORT_BOT_TOKEN:
        return {"ok": True}
    sup_api = "https://" + "api.telegram.org" + f"/bot{SUPPORT_BOT_TOKEN}"
    data = await req.json()
    msg = data.get("message")
    if not msg:
        return {"ok": True}
    cid = msg["chat"]["id"]
    txt = (msg.get("text") or "").strip()
    async with httpx.AsyncClient(timeout=15) as client:
        if txt == "/start":
            await client.post(
                f"{sup_api}/sendMessage",
                json={
                    "chat_id": cid,
                    "text": "Welcome to the Pain Zone Support Team. Write your message here.",
                },
            )
            return {"ok": True}
        if cid == ADMIN_CHAT_ID and msg.get("reply_to_message"):
            src = msg["reply_to_message"].get("text") or ""
            m = re.search(r"ID:(\d+)", src)
            if m and txt:
                await client.post(
                    f"{sup_api}/sendMessage",
                    json={"chat_id": int(m.group(1)), "text": txt},
                )
            return {"ok": True}
        if ADMIN_CHAT_ID and txt:
            user = msg.get("from", {}).get("username") or "user"
            await client.post(
                f"{sup_api}/sendMessage",
                json={"chat_id": ADMIN_CHAT_ID, "text": f"ID:{cid} (@{user})\n{txt}"},
            )
            await client.post(
                f"{sup_api}/sendMessage",
                json={"chat_id": cid, "text": "Received. Our team will reply here."},
            )
    return {"ok": True}


@app.get("/tick")
async def tick(secret: str = ""):
    if secret != CRON_SECRET:
        raise HTTPException(status_code=403, detail="bad secret")
    await sync_calendar()
    now = datetime.now(timezone.utc)
    with db() as con:
        subs = [r["chat_id"] for r in con.execute("SELECT chat_id FROM subscribers").fetchall()]
        upcoming = con.execute(
            """
            SELECT id, currency, title FROM events
            WHERE impact = 'High' AND warned = FALSE
              AND event_time > %s AND event_time <= %s
            """,
            (now, now + timedelta(minutes=6)),
        ).fetchall()
        for u in upcoming:
            con.execute("UPDATE events SET warned = TRUE WHERE id = %s", (u["id"],))
    for u in upcoming:
        note = f"⏰ ዜና ሊወጣ 5 ደቂቃ ቀረው — ባላንስህን ጠብቅ።\n{u['currency']} — {u['title']}"
        for cid in subs:
            await tg_send(cid, note)
    return {"warned": len(upcoming) * len(subs)}


@app.get("/")
def health():
    return {"status": "ok"}
 
