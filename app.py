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
LAST_SYNC = None

PAIRS = {
    "EURUSD": ("EUR", "USD"),
    "GBPUSD": ("GBP", "USD"),
    "USDJPY": ("USD", "JPY"),
    "XAUUSD": ("XAU", "USD"),
    "USDCAD": ("USD", "CAD"),
    "AUDUSD": ("AUD", "USD"),
    "NZDUSD": ("NZD", "USD"),
    "USDCHF": ("USD", "CHF"),
    "EURJPY": ("EUR", "JPY"),
    "GBPJPY": ("GBP", "JPY"),
}

INDICES = {
    "US30": ("US30 (Dow)", ["USD"]),
    "NAS100": ("NAS100 (Tech)", ["USD"]),
    "SPX500": ("SPX500 (S&P)", ["USD"]),
    "STOCKS": ("US Stocks (Macro)", ["USD"]),
    "GER40": ("GER40 (DAX)", ["EUR"]),
    "UK100": ("UK100 (FTSE)", ["GBP"]),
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

def is_speech(title: str) -> bool:
    t = title.lower()
    return any(k in t for k in ("speaks", "speech", "press conference", "testifies", "remarks"))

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

def event_score(title: str, actual: str, forecast: str) -> int:
    a, f = to_num(actual), to_num(forecast)
    if a is None or f is None or a == f:
        return 0
    inverse = any(k in title.lower() for k in ("unemployment", "jobless"))
    strong = (a < f) if inverse else (a > f)
    return 1 if strong else -1
def speech_note(title: str, currency: str, event_time: datetime) -> str:
    now = datetime.now(EAT)
    if now < event_time:
        return "ንግግር ነው — ገና አልጀመረም።"
    if now < event_time + timedelta(minutes=45):
        return "ንግግር በሂደት ላይ ሊሆን ይችላል — ድንገተኛ spike ይጠንቀቁ።"
    return (
        f"ንግግሩ አልቋል። ርዕስ: {title}። "
        f"ይህ feed የንግግሩን ቃል ስለማይሰጥ ውሳኔ አልተረጋገጠም፤ "
        f"የ{currency} ወለድ መያዝ/መጨመር ከተነሳ {currency} ሊጠነክር፣ Stocks/Indices ግን ጫና ሊያዩ ይችላሉ።"
    )

def equity_note(theme: str, sc: int) -> str:
    if sc == 0:
        return ""
    if theme in ("inflation", "central_bank"):
        return " | Stocks/Indices: ጫና ሊኖር ይችላል" if sc > 0 else " | Stocks/Indices: ድጋፍ ሊኖር ይችላል"
    if theme in ("growth", "jobs"):
        return " | Stocks/Indices: እድገት ድጋፍ (ግን የወለድ ፍራቻ እይ)" if sc > 0 else " | Stocks/Indices: የመቀዛቀዝ ስጋት"
    return ""

def compare_result(title: str, actual: str, forecast: str, currency: str, event_time: datetime) -> str:
    if is_speech(title):
        return speech_note(title, currency, event_time)
    if not (actual or "").strip():
        return "ውጤቱ ገና ነው።"
    a, f = to_num(actual), to_num(forecast)
    if a is None:
        return f"ውጤቱ {actual} ነው።"
    if f is None:
        return f"ውጤቱ {actual} ነው (ግምት አልነበረም)።"
    if a == f:
        return f"ከግምት ጋር እኩል ({actual} vs {forecast}) → ረጅም አቅጣጫ አይሰጥም።"
    sc = event_score(title, actual, forecast)
    diff_word = "ከግምት በላይ" if a > f else "ከግምት በታች"
    side = f"ለ {currency} ጠንካራ" if sc > 0 else f"ለ {currency} ደካማ"
    return f"{diff_word} ({actual} vs {forecast}) → {side} ሊሆን ይችላል{equity_note(detect_theme(title), sc)}።"

def menu():
    return {
        "inline_keyboard": [
            [
                {"text": "የዛሬ ዜናዎች", "callback_data": "today"},
                {"text": "የሳምንቱ ዜናዎች", "callback_data": "week"},
            ],
            [
                {"text": "Pairs", "callback_data": "pairs"},
                {"text": "Indices/Stocks", "callback_data": "idx_menu"},
            ],
            [
                {"text": "አነጻጽር", "callback_data": "cmp_menu"},
                {"text": "ግምታዊ", "callback_data": "guess"},
            ],
            [
                {"text": "ሚሞሪ (ትናንት)", "callback_data": "mem_y"},
                {"text": "ሚሞሪ (ሳምንት)", "callback_data": "mem_w"},
            ],
        ]
    }

def pairs_menu():
    return {
        "inline_keyboard": [
            [
                {"text": "EUR/USD", "callback_data": "pair:EURUSD"},
                {"text": "GBP/USD", "callback_data": "pair:GBPUSD"},
                {"text": "USD/JPY", "callback_data": "pair:USDJPY"},
            ],
            [
                {"text": "XAU/USD", "callback_data": "pair:XAUUSD"},
                {"text": "USD/CAD", "callback_data": "pair:USDCAD"},
                {"text": "AUD/USD", "callback_data": "pair:AUDUSD"},
            ],
            [
                {"text": "NZD/USD", "callback_data": "pair:NZDUSD"},
                {"text": "USD/CHF", "callback_data": "pair:USDCHF"},
            ],
            [
                {"text": "EUR/JPY", "callback_data": "pair:EURJPY"},
                {"text": "GBP/JPY", "callback_data": "pair:GBPJPY"},
            ],
            [{"text": "← ዋና ምናሌ", "callback_data": "home"}],
        ]
    }

def idx_menu():
    return {
        "inline_keyboard": [
            [
                {"text": "US30", "callback_data": "idx:US30"},
                {"text": "NAS100", "callback_data": "idx:NAS100"},
                {"text": "SPX500", "callback_data": "idx:SPX500"},
            ],
            [
                {"text": "US Stocks", "callback_data": "idx:STOCKS"},
                {"text": "GER40", "callback_data": "idx:GER40"},
                {"text": "UK100", "callback_data": "idx:UK100"},
            ],
            [{"text": "← ዋና ምናሌ", "callback_data": "home"}],
        ]
    }

def cmp_menu():
    return {
        "inline_keyboard": [
            [
                {"text": "USD vs EUR", "callback_data": "cmp:USD:EUR"},
                {"text": "USD vs GBP", "callback_data": "cmp:USD:GBP"},
            ],
            [
                {"text": "USD vs JPY", "callback_data": "cmp:USD:JPY"},
                {"text": "EUR vs GBP", "callback_data": "cmp:EUR:GBP"},
            ],
            [
                {"text": "AUD vs NZD", "callback_data": "cmp:AUD:NZD"},
                {"text": "USD vs CAD", "callback_data": "cmp:USD:CAD"},
            ],
            [{"text": "← ዋና ምናሌ", "callback_data": "home"}],
        ]
    }

async def tg_send(chat_id: int, text: str, markup=None):
    async with httpx.AsyncClient(timeout=15) as client:
        await client.post(
            f"{TG_API}/sendMessage",
            json={"chat_id": chat_id, "text": text[:4000], "reply_markup": markup or menu()},
        )

async def tg_edit(chat_id: int, message_id: int, text: str, markup=None):
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.post(
            f"{TG_API}/editMessageText",
            json={
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text[:4000],
                "reply_markup": markup or menu(),
            },
        )
        if r.status_code != 200:
            await tg_send(chat_id, text, markup or menu())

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

    released = []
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
                released.append(row)
                con.execute("UPDATE events SET notified = TRUE WHERE id = %s", (row["id"],))
    return released

def fmt_time(dt: datetime) -> str:
    return dt.astimezone(EAT).strftime("%a %b %d • %H:%M EAT")
def fmt_row(r: dict) -> str:
    tag = "🔴" if r["impact"] == "High" else "🟠"
    res = r["actual"] if r["actual"] else "ውጤቱ ገና ነው"
    return (
        f"\n{tag} {r['currency']} — {r['title']}\n"
        f"{fmt_time(r['event_time'])} | ያለፈው: {r['previous']} | ግምት: {r['forecast']} | ውጤት: {res}\n"
        f"{compare_result(r['title'], r['actual'], r['forecast'], r['currency'], r['event_time'])}"
    )

def build_today() -> str:
    s = datetime.now(EAT).replace(hour=0, minute=0, second=0, microsecond=0)
    with db() as con:
        rows = con.execute(
            "SELECT * FROM events WHERE event_time >= %s AND event_time < %s ORDER BY event_time ASC LIMIT 8",
            (s, s + timedelta(days=1)),
        ).fetchall()
    if not rows:
        return "ዛሬ High/Medium ዜና የለም። 'Pairs' ወይም 'Indices/Stocks' ንካ።"
    return "የዛሬ ዜናዎች:" + "".join(fmt_row(r) for r in rows)

def build_week() -> str:
    s = datetime.now(EAT).replace(hour=0, minute=0, second=0, microsecond=0)
    with db() as con:
        rows = con.execute(
            "SELECT * FROM events WHERE event_time >= %s AND event_time < %s AND impact = 'High' ORDER BY event_time ASC LIMIT 10",
            (s, s + timedelta(days=7)),
        ).fetchall()
    if not rows:
        return "በዚህ ሳምንት High ዜና አልተገኘም።"
    out = ["የሳምንቱ ዋና (High) ዜናዎች:"]
    for r in rows:
        out.append(f"\n🔴 {r['currency']} — {r['title']} ({fmt_time(r['event_time'])}) | ግምት: {r['forecast']}")
    return "\n".join(out)

def build_pair(pair: str) -> str:
    base, quote = PAIRS[pair]
    curs = [quote] if base == "XAU" else [base, quote]
    now = datetime.now(EAT)
    with db() as con:
        rows = con.execute(
            "SELECT * FROM events WHERE currency = ANY(%s) AND event_time >= %s AND event_time < %s ORDER BY event_time ASC LIMIT 8",
            (curs, now - timedelta(days=2), now + timedelta(days=5)),
        ).fetchall()
    if not rows:
        return f"ለ {base}/{quote} ዜና አልተገኘም።"
    return f"{base}/{quote} ዜናዎች:" + "".join(fmt_row(r) for r in rows)

def build_index(key: str) -> str:
    label, curs = INDICES[key]
    now = datetime.now(EAT)
    with db() as con:
        rows = con.execute(
            "SELECT * FROM events WHERE currency = ANY(%s) AND event_time >= %s AND event_time < %s ORDER BY event_time ASC LIMIT 8",
            (curs, now - timedelta(days=2), now + timedelta(days=5)),
        ).fetchall()
    if not rows:
        return f"ለ {label} ዜና አልተገኘም።"
    note = "\nማስታወሻ: የኩባንያ earnings ሳይሆን macro ዜና ነው።"
    return f"{label}:" + note + "".join(fmt_row(r) for r in rows)

def cur_score(cur: str) -> tuple[int, int]:
    since = datetime.now(EAT) - timedelta(days=7)
    with db() as con:
        rows = con.execute(
            "SELECT title, actual, forecast FROM events WHERE currency = %s AND actual <> '' AND event_time >= %s",
            (cur, since),
        ).fetchall()
    return sum(event_score(r["title"], r["actual"], r["forecast"]) for r in rows), len(rows)

def build_compare(c1: str, c2: str) -> str:
    s1, n1 = cur_score(c1)
    s2, n2 = cur_score(c2)
    if n1 == 0 and n2 == 0:
        return f"{c1} vs {c2}: ባለፉት 7 ቀናት የወጣ ውጤት ገና የለም።"
    if s1 > s2:
        verdict = f"በቅርብ ዜና {c1} ከ {c2} ይልቅ ጠንካራ ይመስላል።"
    elif s2 > s1:
        verdict = f"በቅርብ ዜና {c2} ከ {c1} ይልቅ ጠንካራ ይመስላል።"
    else:
        verdict = f"{c1} እና {c2} ተመጣጣኝ ናቸው — ቀጣዩን High ዜና ጠብቅ።"
    return (
        f"{c1} vs {c2} (7 ቀናት):\n"
        f"• {c1}: ነጥብ {s1:+d} ({n1} ውጤቶች)\n"
        f"• {c2}: ነጥብ {s2:+d} ({n2} ውጤቶች)\n"
        f"ድምዳሜ: {verdict}"
    )

def build_memory(days: int, label: str) -> str:
    now = datetime.now(EAT)
    end = now.replace(hour=0, minute=0, second=0, microsecond=0) if days == 1 else now
    start = end - timedelta(days=days)
    with db() as con:
        rows = con.execute(
            "SELECT * FROM events WHERE event_time >= %s AND event_time < %s AND (actual <> '' OR title ILIKE '%%speaks%%' OR title ILIKE '%%press conference%%') ORDER BY event_time DESC LIMIT 8",
            (start, end),
        ).fetchall()
    if not rows:
        return f"በ{label} ሚሞሪ ውስጥ የወጣ ውጤት ገና የለም።"
    return f"ሚሞሪ ({label}):" + "".join(fmt_row(r) for r in rows)

def build_guess() -> str:
    now = datetime.now(EAT)
    with db() as con:
        nxt = con.execute(
            "SELECT * FROM events WHERE event_time >= %s AND impact = 'High' ORDER BY event_time ASC LIMIT 3",
            (now,),
        ).fetchall()
    if not nxt:
        return "በቅርብ የሚመጣ High ዜና የለም።"
    out = ["ግምታዊ (እርግጠኛ አይደለም):"]
    for r in nxt:
        out.append(
            f"\n🔴 {r['currency']} — {r['title']} ({fmt_time(r['event_time'])})\n"
            f"• ከግምት ({r['forecast']}) በላይ → {r['currency']} ሊጠነክር ይችላል።\n"
            f"• ከግምት ({r['forecast']}) በታች → {r['currency']} ሊዳከም ይችላል።"
        )
    return "\n".join(out)

@app.post("/webhook")
async def webhook(req: Request):
    data = await req.json()
    if "message" in data:
        chat_id = data["message"]["chat"]["id"]
        with db() as con:
            con.execute("INSERT INTO subscribers (chat_id) VALUES (%s) ON CONFLICT DO NOTHING", (chat_id,))
        await sync_calendar()
        await tg_send(chat_id, "ዝግጁ ነኝ። Pairs፣ Indices/Stocks፣ ወይም አነጻጽር ምረጥ፦")
        return {"ok": True}

    if "callback_query" in data:
        cq = data["callback_query"]
        chat_id = cq["message"]["chat"]["id"]
        msg_id = cq["message"]["message_id"]
        act = cq["data"]
        await sync_calendar()

        if act == "home":
            await tg_edit(chat_id, msg_id, "ዋና ምናሌ፦", menu())
        elif act == "pairs":
            await tg_edit(chat_id, msg_id, "Pair ምረጥ፦", pairs_menu())
        elif act == "idx_menu":
            await tg_edit(chat_id, msg_id, "Index ወይም Stocks ምረጥ፦", idx_menu())
        elif act == "cmp_menu":
            await tg_edit(chat_id, msg_id, "የትኞቹን ታነጻጽራለህ?", cmp_menu())
        elif act.startswith("pair:"):
            await tg_edit(chat_id, msg_id, build_pair(act.split(":", 1)[1]), pairs_menu())
        elif act.startswith("idx:"):
            await tg_edit(chat_id, msg_id, build_index(act.split(":", 1)[1]), idx_menu())
        elif act.startswith("cmp:"):
            _, c1, c2 = act.split(":")
            await tg_edit(chat_id, msg_id, build_compare(c1, c2), cmp_menu())
        elif act == "today":
            await tg_edit(chat_id, msg_id, build_today())
        elif act == "week":
            await tg_edit(chat_id, msg_id, build_week())
        elif act == "mem_y":
            await tg_edit(chat_id, msg_id, build_memory(1, "ትናንት"))
        elif act == "mem_w":
            await tg_edit(chat_id, msg_id, build_memory(7, "ሳምንት"))
        else:
            await tg_edit(chat_id, msg_id, build_guess())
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
        msg = "🚨 High ዜና ወጣ:" + fmt_row(r)
        for cid in subs:
            await tg_send(cid, msg)
    return {"sent": len(released) * len(subs)}

@app.get("/")
def health():
    return {"status": "ok"}
