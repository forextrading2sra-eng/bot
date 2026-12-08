import os
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import psycopg
from fastapi import FastAPI, HTTPException, Request
from psycopg.rows import dict_row

EAT = ZoneInfo("Africa/Addis_Ababa")
BOT_TOKEN = os.environ["BOT_TOKEN"]
DATABASE_URL = os.environ["DATABASE_URL"]
CRON_SECRET = os.environ["CRON_SECRET"]
FEED_URL = os.getenv(
    "FF_FEED_URL",
        "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
)
TG_API = f"https://api.telegram.org/bot{BOT_TOKEN}"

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
                theme TEXT NOT NULL DEFAULT 'general',
                notified BOOLEAN NOT NULL DEFAULT FALSE
            );
            CREATE TABLE IF NOT EXISTS subscribers (
                chat_id BIGINT PRIMARY KEY
            );
            """
        )

@app.on_event("startup")
def on_startup():
    init_db()

def detect_theme(title: str) -> str:
    t = title.lower()
    if any(k in t for k in ("cpi", "pce", "inflation", "ppi")):
        return "inflation"
    if any(k in t for k in ("nfp", "non-farm", "payroll", "unemployment", "jobless", "employment")):
        return "jobs"
    if any(k in t for k in ("fed", "fomc", "interest rate", "rate statement", "powell", "ecb", "boe", "boj", "snb", "rba", "rbnz", "boc")):
        return "central_bank"
    if any(k in t for k in ("gdp", "retail sales", "pmi", "ism", "trade balance")):
        return "growth"
    return "general"

def theme_label(theme: str) -> str:
    return {
        "inflation": "የዋጋ ግሽበት",
        "jobs": "የስራ ገበያ",
        "central_bank": "ማዕከላዊ ባንክ / ወለድ",
        "growth": "የኢኮኖሚ እድገት / ፍላጎት",
        "general": "አጠቃላይ ኢኮኖሚ",
    }.get(theme, "አጠቃላይ ኢኮኖሚ")

def to_num(val: str):
    if not val or val in ("-", ""):
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", val.replace(",", ""))
    if not m:
        return None
    n = float(m.group(0))
    up = val.strip().upper()
    if up.endswith("K"):
        n *= 1_000
    elif up.endswith("M"):
        n *= 1_000_000
    elif up.endswith("B"):
        n *= 1_000_000_000
    return n

def compare_result(title: str, actual: str, forecast: str, currency: str) -> str:
    a, f = to_num(actual), to_num(forecast)
    if a is None:
        return "ውጤቱ ገና አልወጣም (ወይም ንግግር/መግለጫ ነው)።"
    if f is None:
        return f"ውጤቱ {actual} ሆኖ ወጥቷል፤ ግምት ስላልነበረ ቀጥታ ማነጻጸር አይቻልም።"
    if a == f:
        return f"ከተገመተው ጋር እኩል ({actual} vs {forecast}) → ብዙ ጊዜ ፈጣን ግርግር ብቻ እንጂ ረጅም አቅጣጫ አይሰጥም።"

    inverse = any(k in title.lower() for k in ("unemployment", "jobless"))
    strong = (a < f) if inverse else (a > f)
    diff_word = "ከተገመተው በላይ" if a > f else "ከተገመተው በታች"
    if strong:
        return f"{diff_word} ({actual} vs {forecast}) → ለ {currency} ጠንካራ ሊሆን ይችላል።"
    return f"{diff_word} ({actual} vs {forecast}) → ለ {currency} ደካማ ሊሆን ይችላል።"
def pair_hint(currency: str) -> str:
    hints = {
        "USD": "EURUSD, GBPUSD, XAUUSD (ወርቅ), USDJPY",
        "EUR": "EURUSD, EURJPY, EURGBP",
        "GBP": "GBPUSD, EURGBP, GBPJPY",
        "JPY": "USDJPY, EURJPY, GBPJPY",
        "CAD": "USDCAD",
        "AUD": "AUDUSD",
        "NZD": "NZDUSD",
        "CHF": "USDCHF",
    }
    return hints.get(currency, currency)

def menu():
    return {
        "inline_keyboard": [
            [
                {"text": "የዛሬ ዜናዎች", "callback_data": "today"},
                {"text": "የሳምንቱ ዜናዎች", "callback_data": "week"},
            ],
            [
                {"text": "ሚሞሪ (ትናንት)", "callback_data": "mem_y"},
                {"text": "ሚሞሪ (ሳምንት)", "callback_data": "mem_w"},
            ],
            [
                {"text": "ያለፈ + ዛሬ አያይዝ", "callback_data": "link_all"},
                {"text": "ግምታዊ", "callback_data": "guess"},
            ],
        ]
    }

async def tg_send(chat_id: int, text: str):
    async with httpx.AsyncClient(timeout=15) as client:
        await client.post(
            f"{TG_API}/sendMessage",
            json={"chat_id": chat_id, "text": text[:4000], "reply_markup": menu()},
        )

async def tg_edit(chat_id: int, message_id: int, text: str):
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.post(
            f"{TG_API}/editMessageText",
            json={
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text[:4000],
                "reply_markup": menu(),
            },
        )
        if r.status_code != 200:
            await tg_send(chat_id, text)

LAST_SYNC = None

async def sync_calendar(force: bool = False) -> list[dict]:
    global LAST_SYNC
    now = datetime.now(EAT)
    if not force and LAST_SYNC and (now - LAST_SYNC) < timedelta(minutes=10):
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

    newly_released = []
    with db() as con:
        for e in items:
            impact = e.get("impact", "")
            if impact not in ("High", "Medium"):
                continue
            currency = (e.get("country") or "").upper()
            title = e.get("title") or ""
            dt = datetime.fromisoformat(e["date"]).astimezone(EAT)
            forecast = (e.get("forecast") or "").strip() or "-"
            previous = (e.get("previous") or "").strip() or "-"
            actual = (e.get("actual") or "").strip()
            eid = f"{currency}|{title}|{dt.isoformat()}"

            row = con.execute(
                """
                INSERT INTO events (id, title, currency, impact, event_time, forecast, previous, actual, theme)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    impact = EXCLUDED.impact,
                    forecast = EXCLUDED.forecast,
                    previous = EXCLUDED.previous,
                    actual = CASE WHEN EXCLUDED.actual <> '' THEN EXCLUDED.actual ELSE events.actual END
                RETURNING id, title, currency, impact, event_time, forecast, previous, actual, theme, notified
                """,
                (eid, title, currency, impact, dt, forecast, previous, actual, detect_theme(title)),
            ).fetchone()

            if row["actual"] and not row["notified"] and row["impact"] == "High":
                newly_released.append(row)
                con.execute("UPDATE events SET notified = TRUE WHERE id = %s", (row["id"],))
    return newly_released
    
    with db() as con:
        for e in items:
            impact = e.get("impact", "")
            if impact not in ("High", "Medium"):
                continue
            currency = (e.get("country") or "").upper()
            title = e.get("title") or ""
            dt = datetime.fromisoformat(e["date"]).astimezone(EAT)
            forecast = (e.get("forecast") or "").strip() or "-"
            previous = (e.get("previous") or "").strip() or "-"
            actual = (e.get("actual") or "").strip()
            eid = f"{currency}|{title}|{dt.isoformat()}"

            row = con.execute(
                """
                INSERT INTO events (id, title, currency, impact, event_time, forecast, previous, actual, theme)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    impact = EXCLUDED.impact,
                    forecast = EXCLUDED.forecast,
                    previous = EXCLUDED.previous,
                    actual = CASE WHEN EXCLUDED.actual <> '' THEN EXCLUDED.actual ELSE events.actual END
                RETURNING id, title, currency, impact, event_time, forecast, previous, actual, theme, notified
                """,
                (eid, title, currency, impact, dt, forecast, previous, actual, detect_theme(title)),
            ).fetchone()

            if row["actual"] and not row["notified"] and row["impact"] == "High":
                newly_released.append(row)
                con.execute("UPDATE events SET notified = TRUE WHERE id = %s", (row["id"],))
    return newly_released

def fmt_time(dt: datetime) -> str:
    return dt.astimezone(EAT).strftime("%a %b %d • %H:%M EAT")

def memory_context(currency: str, exclude_id: str) -> str:
    since = datetime.now(EAT) - timedelta(days=21)
    with db() as con:
        rows = con.execute(
            """
            SELECT title, actual, forecast
            FROM events
            WHERE currency = %s AND id <> %s AND actual <> '' AND event_time >= %s
            ORDER BY event_time DESC
            LIMIT 2
            """,
            (currency, exclude_id, since),
        ).fetchall()
    if not rows:
        return "ያለፈ ሚሞሪ ገና የለም።"
    parts = [f"{r['title']}: {r['actual']} (ግምት {r['forecast']})" for r in rows]
    return " | ".join(parts)
def build_today() -> str:
    now = datetime.now(EAT)
    s = now.replace(hour=0, minute=0, second=0, microsecond=0)
    with db() as con:
        rows = con.execute(
            "SELECT * FROM events WHERE event_time >= %s AND event_time < %s ORDER BY event_time ASC LIMIT 12",
            (s, s + timedelta(days=1)),
        ).fetchall()
    if not rows:
        return "ዛሬ High/Medium ዜና የለም።"
    out = ["የዛሬ ዜናዎች (EAT):"]
    for r in rows:
        tag = "🔴" if r["impact"] == "High" else "🟠"
        out.append(
            f"\n{tag} {r['currency']} — {r['title']} ({theme_label(r['theme'])})\n"
            f"ሰዓት: {fmt_time(r['event_time'])}\n"
            f"ያለፈው: {r['previous']} | ግምት: {r['forecast']} | ውጤት: {r['actual'] or 'ገና'}\n"
            f"ትንተና: {compare_result(r['title'], r['actual'], r['forecast'], r['currency'])}\n"
            f"Pairs: {pair_hint(r['currency'])}"
        )
    return "\n".join(out)

def build_week() -> str:
    now = datetime.now(EAT)
    s = now.replace(hour=0, minute=0, second=0, microsecond=0)
    with db() as con:
        rows = con.execute(
            "SELECT * FROM events WHERE event_time >= %s AND event_time < %s AND impact = 'High' ORDER BY event_time ASC LIMIT 15",
            (s, s + timedelta(days=7)),
        ).fetchall()
    if not rows:
        return "በዚህ ሳምንት High-impact ዜና አልተገኘም።"
    out = ["የሳምንቱ ዋና (High) ዜናዎች:"]
    for r in rows:
        out.append(
            f"\n🔴 {r['currency']} — {r['title']} ({theme_label(r['theme'])})\n"
            f"{fmt_time(r['event_time'])} | ግምት: {r['forecast']}"
        )
    return "\n".join(out)

def build_memory(days: int, label: str) -> str:
    now = datetime.now(EAT)
    end = now.replace(hour=0, minute=0, second=0, microsecond=0) if days == 1 else now
    start = end - timedelta(days=days)
    with db() as con:
        rows = con.execute(
            "SELECT * FROM events WHERE event_time >= %s AND event_time < %s AND actual <> '' ORDER BY event_time DESC LIMIT 10",
            (start, end),
        ).fetchall()
    if not rows:
        return f"በ{label} ሚሞሪ ውስጥ የወጣ ውጤት ገና የለም።"
    out = [f"ሚሞሪ ({label}):"]
    for r in rows:
        out.append(
            f"\n• {r['currency']} — {r['title']}\n"
            f"ያለፈው: {r['previous']} | ግምት: {r['forecast']} | ውጤት: {r['actual']}\n"
            f"ማብራሪያ: {compare_result(r['title'], r['actual'], r['forecast'], r['currency'])}"
        )
    return "\n".join(out)

def build_link_all() -> str:
    since = datetime.now(EAT) - timedelta(days=30)
    with db() as con:
        past = con.execute(
            "SELECT * FROM events WHERE impact = 'High' AND actual <> '' AND event_time >= %s ORDER BY event_time DESC LIMIT 6",
            (since,),
        ).fetchall()
        upcoming = con.execute(
            "SELECT * FROM events WHERE impact = 'High' AND event_time >= %s ORDER BY event_time ASC LIMIT 3",
            (datetime.now(EAT),),
        ).fetchall()

    if not past and not upcoming:
        return "ሚሞሪ ገና ባዶ ነው። ዜናዎች ሲወጡ ያለፈውን ከአዲሱ ጋር አያይዤ እነግርሃለሁ።"

    out = ["ያለፈው ሚሞሪ + የሚመጣው ዜና:"]
    for r in past:
        out.append(
            f"\n• {r['currency']} — {r['title']} ({theme_label(r['theme'])})\n"
            f"ውጤት: {r['actual']} | ግምት: {r['forecast']} | ያለፈው: {r['previous']}\n"
            f"{compare_result(r['title'], r['actual'], r['forecast'], r['currency'])}"
        )
    if upcoming:
        out.append("\nቀጥሎ የሚጠበቅ:")
        for r in upcoming:
            out.append(
                f"🔴 {r['currency']} — {r['title']} ({fmt_time(r['event_time'])}) | ግምት: {r['forecast']}"
            )
    return "\n".join(out)

def build_guess() -> str:
    now = datetime.now(EAT)
    with db() as con:
        nxt = con.execute(
            "SELECT * FROM events WHERE event_time >= %s AND impact = 'High' ORDER BY event_time ASC LIMIT 3",
            (now,),
        ).fetchall()
    if not nxt:
        return "በቅርብ የሚመጣ High-impact ዜና አልተገኘም።"
    out = ["ግምታዊ (እርግጠኛ አይደለም — የትምህርት መረጃ ብቻ):"]
    for r in nxt:
        out.append(
            f"\n🔴 {r['currency']} — {r['title']} ({fmt_time(r['event_time'])})\n"
            f"• ከግምት ({r['forecast']}) በላይ ከወጣ → {r['currency']} ሊጠነክር ይችላል።\n"
            f"• ከግምት ({r['forecast']}) በታች ከወጣ → {r['currency']} ሊዳከም ይችላል።\n"
            f"• ያለፈ ሚሞሪ: {memory_context(r['currency'], r['id'])}\n"
            f"• Pairs: {pair_hint(r['currency'])}"
        )
    return "\n".join(out)

@app.post("/webhook")
async def webhook(req: Request):
    data = await req.json()
    if "message" in data:
        chat_id = data["message"]["chat"]["id"]
        with db() as con:
            con.execute(
                "INSERT INTO subscribers (chat_id) VALUES (%s) ON CONFLICT DO NOTHING",
                (chat_id,),
            )
        await sync_calendar()
        await tg_send(chat_id, "ዝግጁ ነኝ። High ዜና ሲወጣ ራሴ እልካለሁ፤ ወይም ቁልፍ ንካ፦")
        return {"ok": True}

    if "callback_query" in data:
        cq = data["callback_query"]
        chat_id = cq["message"]["chat"]["id"]
        msg_id = cq["message"]["message_id"]
        action = cq["data"]
        await sync_calendar()

        if action == "today":
            txt = build_today()
        elif action == "week":
            txt = build_week()
        elif action == "mem_y":
            txt = build_memory(1, "ትናንት")
        elif action == "mem_w":
            txt = build_memory(7, "ሳምንት")
        elif action == "link_all":
            txt = build_link_all()
        else:
            txt = build_guess()

        await tg_edit(chat_id, msg_id, txt)
    return {"ok": True}

@app.get("/tick")
async def tick(secret: str = ""):
    if secret != CRON_SECRET:
        raise HTTPException(status_code=403, detail="bad secret")
    released = await sync_calendar()
    if not released:
        return {"sent": 0}
    with db() as con:
        subs = [r["chat_id"] for r in con.execute("SELECT chat_id FROM subscribers").fetchall()]
    for r in released:
        msg = (
            f"🚨 High ዜና ወጣ: {r['currency']} — {r['title']}\n"
            f"ምድብ: {theme_label(r['theme'])}\n"
            f"ያለፈው: {r['previous']} | ግምት: {r['forecast']} | ውጤት: {r['actual']}\n"
            f"ትንተና: {compare_result(r['title'], r['actual'], r['forecast'], r['currency'])}\n"
            f"ያለፈ ሚሞሪ: {memory_context(r['currency'], r['id'])}\n"
            f"Pairs: {pair_hint(r['currency'])}"
        )
        for cid in subs:
            await tg_send(cid, msg)
    return {"sent": len(released) * len(subs)}

@app.get("/")
def health():
    return {"status": "ok"}
