import os
import re
import xml.etree.ElementTree as ET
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
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
FEED_URL = os.getenv(
    "FF_FEED_URL",
    "https://" + "nfs.faireconomy.media" + "/ff_calendar_thisweek.json",
)
FXS_RSS = os.getenv("FXS_RSS_URL", "https://" + "www.fxstreet.com" + "/rss/news")
TG_API = "https://" + "api.telegram.org" + f"/bot{BOT_TOKEN}"

LAST_SYNC = None
LAST_RSS = None
RSS_CACHE = []
AI_CACHE = {}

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
    "US30": ("US30", ["USD"]),
    "NAS100": ("NAS100", ["USD"]),
    "SPX500": ("SPX500", ["USD"]),
    "STOCKS": ("US Stocks", ["USD"]),
    "GER40": ("GER40", ["EUR"]),
    "UK100": ("UK100", ["GBP"]),
}

CUR_WORDS = {
    "USD": ("fed", "powell", "fomc", "dollar", "usd", "us "),
    "EUR": ("ecb", "lagarde", "euro", "eur", "eurozone"),
    "GBP": ("boe", "bailey", "pound", "sterling", "gbp", "uk "),
    "JPY": ("boj", "ueda", "yen", "jpy", "japan"),
    "CAD": ("boc", "macklem", "loonie", "cad", "canada"),
    "AUD": ("rba", "bullock", "aussie", "aud", "australia"),
    "NZD": ("rbnz", "kiwi", "nzd", "new zealand"),
    "CHF": ("snb", "schlegel", "franc", "chf", "swiss"),
}

BANK_FEEDS = {
    "USD": "https://federalreserve.gov",
    "EUR": "https://europa.eu",
    "GBP": "https://bankofengland.co.uk",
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
def gnews_url(query: str) -> str:
    q = query.replace(" ", "+")
    return f"https://google.com{q}+when:2d&hl=en-US&gl=US&ceid=US:en"


async def read_rss(url: str) -> list[str]:
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
            r = await client.get(url, headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code != 200:
                return []
        root = ET.fromstring(r.text)
        return [el.text.strip() for el in root.findall(".//item/title") if el.text][:15]
    except Exception:
        return []


def find_match(currency: str) -> str:
    keys = CUR_WORDS.get(currency, (currency.lower(),))
    for h in RSS_CACHE:
        hl = h.lower()
        if any(k in hl for k in keys):
            return h
    return ""


async def ai_summary(headline: str, currency: str) -> str:
    if not GEMINI_API_KEY:
        return ""
    url = (
        "https://googleapis.com"
        f"gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
    )
    prompt = (
        f"ይህን የ{currency} ዜና ርዕስ በ1-2 ቀላል አማርኛ መስመር አብራራ። "
        "ያልተጻፈ ነገር አትጨምር። የግብይት ምክር አትስጥ።\n\nርዕስ: " + headline
    )
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(url, json={"contents": [{"parts": [{"text": prompt}]}]})
            if r.status_code != 200:
                return ""
            return r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception:
        return ""


async def fetch_news() -> list[str]:
    global LAST_RSS, RSS_CACHE
    now = datetime.now(EAT)
    if LAST_RSS and (now - LAST_RSS) < timedelta(minutes=15):
        return RSS_CACHE
    titles = await read_rss(FXS_RSS)
    if len(titles) < 3:
        for url in BANK_FEEDS.values():
            titles.extend(await read_rss(url))
        titles.extend(await read_rss(gnews_url("Fed OR ECB OR BOE speech interest rate")))
    RSS_CACHE = titles
    for cur in CUR_WORDS:
        hit = find_match(cur)
        if hit and hit not in AI_CACHE:
            txt = await ai_summary(hit, cur)
            if txt:
                AI_CACHE[hit] = txt
    LAST_RSS = now
    return RSS_CACHE


def gist_from_title(headline: str, currency: str) -> str:
    t = headline.lower()
    if any(w in t for w in ("hike", "higher for longer", "hawkish", "tighten")):
        return f"ዋና ሐሳብ: ወለድ ቶሎ አይቀንስም → {currency} ሊጠነክር ይችላል።"
    if any(w in t for w in ("cut", "dovish", "ease", "lower rate")):
        return f"ዋና ሐሳብ: ወለድ መቀነስ ተነስቷል → {currency} ሊዳከም ይችላል።"
    if any(w in t for w in ("hold", "steady", "unchanged", "wait", "data")):
        return "ዋና ሐሳብ: ገና እየጠበቁ ነው — ቀጣዩ ቁጥር ይወስናል።"
    return "ዋና ሐሳብ: ግልጽ የወለድ ቃል አልታየም።"


def speech_note(currency: str, event_time: datetime) -> str:
    now = datetime.now(EAT)
    if now < event_time:
        return "ንግግር ነው — ገና አልጀመረም።"
    if now < event_time + timedelta(minutes=45):
        return "ንግግር ላይ ሊሆን ይችላል — ዋጋ በድንገት ሊዘል ይችላል።"
    hit = find_match(currency)
    if hit:
        body = AI_CACHE.get(hit) or gist_from_title(hit, currency)
        return f"{body}\nርዕስ: {hit}"
    return "ንግግሩ አልቋል፤ ዋና ሐሳቡ ገና አልተገኘም።"


def simple_explain(title: str, actual: str, forecast: str, currency: str, event_time: datetime) -> str:
    if is_speech(title):
        return speech_note(currency, event_time)
    if not (actual or "").strip():
        return "ውጤቱ ገና አልወጣም።"
    a, f = to_num(actual), to_num(forecast)
    if a is None:
        return f"ውጤቱ {actual} ነው።"
    if f is None:
        return f"ውጤቱ {actual} ነው (ቀድሞ ግምት አልነበረም)።"
    if a == f:
        return "ከተጠበቀው ጋር እኩል ነው — ብዙ ጊዜ ትልቅ ለውጥ አያመጣም።"
    if event_score(title, actual, forecast) > 0:
        return f"ከተጠበቀው ተሻለ → {currency} ሊጠነክር ይችላል።"
    return f"ከተጠበቀው ቀነሰ → {currency} ሊዳከም ይችላል።"
def menu():
    return {
        "inline_keyboard": [
            [
                {"text": "የዛሬ ዜናዎች", "callback_data": "today"},
                {"text": "የሳምንቱ ዜናዎች", "callback_data": "week"},
            ],
            [
                {"text": "Pairs", "callback_data": "pairs"},
                {"text": "ሳምንታዊ ትንተና", "callback_data": "wk_menu"},
            ],
            [
                {"text": "Indices/Stocks", "callback_data": "idx_menu"},
                {"text": "አነጻጽር", "callback_data": "cmp_menu"},
            ],
            [
                {"text": "ሚሞሪ (ትናንት)", "callback_data": "mem_y"},
                {"text": "ሚሞሪ (ሳምንት)", "callback_data": "mem_w"},
            ],
        ]
    }


def pairs_menu(prefix: str = "pair"):
    return {
        "inline_keyboard": [
            [
                {"text": "EUR/USD", "callback_data": f"{prefix}:EURUSD"},
                {"text": "GBP/USD", "callback_data": f"{prefix}:GBPUSD"},
                {"text": "USD/JPY", "callback_data": f"{prefix}:USDJPY"},
            ],
            [
                {"text": "XAU/USD", "callback_data": f"{prefix}:XAUUSD"},
                {"text": "USD/CAD", "callback_data": f"{prefix}:USDCAD"},
                {"text": "AUD/USD", "callback_data": f"{prefix}:AUDUSD"},
            ],
            [
                {"text": "NZD/USD", "callback_data": f"{prefix}:NZDUSD"},
                {"text": "USD/CHF", "callback_data": f"{prefix}:USDCHF"},
            ],
            [
                {"text": "EUR/JPY", "callback_data": f"{prefix}:EURJPY"},
                {"text": "GBP/JPY", "callback_data": f"{prefix}:GBPJPY"},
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
    res = r["actual"] if r["actual"] else "ገና አልወጣም"
    return (
        f"{tag} {r['currency']} — {r['title']}\n"
        f"ሰዓት: {fmt_time(r['event_time'])}\n"
        f"ያለፈው: {r['previous']} | ግምት: {r['forecast']} | ውጤት: {res}\n"
        f"{simple_explain(r['title'], r['actual'], r['forecast'], r['currency'], r['event_time'])}"
    )


def join_blocks(head: str, rows: list[dict]) -> str:
    return head + "\n\n" + "\n\n".join(fmt_row(r) for r in rows)


def build_today() -> str:
    s = datetime.now(EAT).replace(hour=0, minute=0, second=0, microsecond=0)
    with db() as con:
        rows = con.execute(
            "SELECT * FROM events WHERE event_time >= %s AND event_time < %s ORDER BY event_time ASC LIMIT 7",
            (s, s + timedelta(days=1)),
        ).fetchall()
    return join_blocks("የዛሬ ዜናዎች", rows) if rows else "ዛሬ ዋና ዜና የለም።"


def build_week() -> str:
    s = datetime.now(EAT).replace(hour=0, minute=0, second=0, microsecond=0)
    with db() as con:
        rows = con.execute(
            "SELECT * FROM events WHERE event_time >= %s AND event_time < %s AND impact = 'High' ORDER BY event_time ASC LIMIT 10",
            (s, s + timedelta(days=7)),
        ).fetchall()
    if not rows:
        return "በዚህ ሳምንት ዋና ዜና የለም።"
    return "የሳምንቱ ዋና ዜናዎች\n\n" + "\n\n".join(
        f"🔴 {r['currency']} — {r['title']}\n{fmt_time(r['event_time'])} | ግምት: {r['forecast']}"
        for r in rows
    )


def build_pair(pair: str) -> str:
    base, quote = PAIRS[pair]
    curs = [quote] if base == "XAU" else [base, quote]
    now = datetime.now(EAT)
    with db() as con:
        rows = con.execute(
            "SELECT * FROM events WHERE currency = ANY(%s) AND event_time >= %s AND event_time < %s ORDER BY event_time ASC LIMIT 7",
            (curs, now - timedelta(days=2), now + timedelta(days=5)),
        ).fetchall()
    return join_blocks(f"{base}/{quote} ዜናዎች", rows) if rows else f"ለ {base}/{quote} ዜና የለም።"

def build_index(key: str) -> str:
    label, curs = INDICES[key]
    now = datetime.now(EAT)
    with db() as con:
        rows = con.execute(
            "SELECT * FROM events WHERE currency = ANY(%s) AND event_time >= %s AND event_time < %s ORDER BY event_time ASC LIMIT 7",
            (curs, now - timedelta(days=2), now + timedelta(days=5)),
        ).fetchall()
    return join_blocks(f"{label} (አጠቃላይ የኢኮኖሚ ዜና)", rows) if rows else f"ለ {label} ዜና የለም።"


def cur_history(cur: str) -> tuple[int, list[dict]]:
    since = datetime.now(EAT) - timedelta(days=14)
    with db() as con:
        rows = con.execute(
            "SELECT * FROM events WHERE currency = %s AND actual <> '' AND event_time >= %s ORDER BY event_time DESC LIMIT 5",
            (cur, since),
        ).fetchall()
    return sum(event_score(r["title"], r["actual"], r["forecast"]) for r in rows), rows


def build_weekly_pair(pair: str) -> str:
    base, quote = PAIRS[pair]
    sq, rq = cur_history(quote)
    if base == "XAU":
        if sq > 0:
            lean = "USD ጠንካራ ስለሆነ ወርቅ ጫና ሊያይ ይችላል።"
        elif sq < 0:
            lean = "USD ደካማ ስለሆነ ወርቅ ድጋፍ ሊያገኝ ይችላል።"
        else:
            lean = "ግልጽ አቅጣጫ የለም።"
        lines = "\n".join(
            f"• {r['title']}: {r['actual']} (ግምት {r['forecast']})" for r in rq[:4]
        ) or "• የወጣ ውጤት ገና የለም"
        return f"ሳምንታዊ ትንተና — XAU/USD\n\nUSD (14 ቀናት • ነጥብ {sq:+d})\n{lines}\n\nዝንባሌ: {lean}\n(ለመረጃ ብቻ)"

    sb, rb = cur_history(base)
    diff = sb - sq
    if diff > 0:
        lean = f"{base} ስለበለጠ ወደ ላይ ሊያዘነብል ይችላል።"
    elif diff < 0:
        lean = f"{quote} ስለበለጠ ወደ ታች ሊያዘነብል ይችላል።"
    else:
        lean = "ሁለቱም ተመጣጣኝ ናቸው።"
    b_txt = "\n".join(
        f"• {r['title']}: {r['actual']} (ግምት {r['forecast']})" for r in rb[:3]
    ) or "• የወጣ ውጤት ገና የለም"
    q_txt = "\n".join(
        f"• {r['title']}: {r['actual']} (ግምት {r['forecast']})" for r in rq[:3]
    ) or "• የወጣ ውጤት ገና የለም"
    return f"ሳምንታዊ ትንተና — {base}/{quote}\n\n{base} (ነጥብ {sb:+d})\n{b_txt}\n\n{quote} (ነጥብ {sq:+d})\n{q_txt}\n\nዝንባሌ: {lean}\n(ለመረጃ ብቻ)"


def build_compare(c1: str, c2: str) -> str:
    s1, r1 = cur_history(c1)
    s2, r2 = cur_history(c2)
    if not r1 and not r2:
        return f"{c1} እና {c2}: የወጣ ውጤት ገና የለም።"
    if s1 > s2:
        verdict = f"{c1} ጠንካራ ይመስላል።"
    elif s2 > s1:
        verdict = f"{c2} ጠንካራ ይመስላል።"
    else:
        verdict = "ሁለቱም ተመጣጣኝ ናቸው።"
    return f"{c1} ከ {c2}\n\n{c1}: ነጥብ {s1:+d}\n{c2}: ነጥብ {s2:+d}\n\nማጠቃለያ: {verdict}"


def build_memory(days: int, label: str) -> str:
    now = datetime.now(EAT)
    end = now.replace(hour=0, minute=0, second=0, microsecond=0) if days == 1 else now
    start = end - timedelta(days=days)
    with db() as con:
        rows = con.execute(
            "SELECT * FROM events WHERE event_time >= %s AND event_time < %s AND (actual <> '' OR title ILIKE '%%speaks%%' OR title ILIKE '%%press conference%%') ORDER BY event_time DESC LIMIT 7",
            (start, end),
        ).fetchall()
    return join_blocks(f"ያለፉ ውጤቶች ({label})", rows) if rows else f"በ{label} የወጣ ውጤት የለም።"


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
        await fetch_news()
        await tg_send(chat_id, "ዝግጁ ነኝ። ከታች ያለውን ምረጥ፦")
        return {"ok": True}

    if "callback_query" in data:
        cq = data["callback_query"]
        chat_id = cq["message"]["chat"]["id"]
        msg_id = cq["message"]["message_id"]
        act = cq["data"]
        await sync_calendar()
        await fetch_news()

        if act == "home":
            await tg_edit(chat_id, msg_id, "ዋና ምናሌ፦", menu())
        elif act == "pairs":
            await tg_edit(chat_id, msg_id, "Pair ምረጥ፦", pairs_menu("pair"))
        elif act == "wk_menu":
            await tg_edit(chat_id, msg_id, "ለሳምንታዊ ትንተና Pair ምረጥ፦", pairs_menu("wk"))
        elif act == "idx_menu":
            await tg_edit(chat_id, msg_id, "Index ወይም Stocks ምረጥ፦", idx_menu())
        elif act == "cmp_menu":
            await tg_edit(chat_id, msg_id, "የትኞቹን ታነጻጽራለህ?", cmp_menu())
        elif act.startswith("pair:"):
            await tg_edit(chat_id, msg_id, build_pair(act.split(":", 1)[1]), pairs_menu("pair"))
        elif act.startswith("wk:"):
            await tg_edit(chat_id, msg_id, build_weekly_pair(act.split(":", 1)[1]), pairs_menu("wk"))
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
        else:
            await tg_edit(chat_id, msg_id, build_memory(7, "ሳምንት"))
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
        msg = "🚨 ዋና ዜና ወጣ\n\n" + fmt_row(r)
        for cid in subs:
            await tg_send(cid, msg)
    return {"sent": len(released) * len(subs)}


@app.get("/")
def health():
    return {"status": "ok"}

