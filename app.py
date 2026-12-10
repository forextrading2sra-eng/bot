import os

import httpx
import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from psycopg.rows import dict_row

from journal import make_journal_router

BOT_TOKEN = os.environ["BOT_TOKEN"]
DATABASE_URL = os.environ["DATABASE_URL"]
WEB_URL = os.getenv("WEB_URL", "").rstrip("/")
TG_API = "https://" + "api.telegram.org" + f"/bot{BOT_TOKEN}"

app = FastAPI()


def db():
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


app.include_router(make_journal_router(db))


@app.get("/")
def home():
    return RedirectResponse("/journal")


@app.post("/webhook")
async def webhook(req: Request):
    data = await req.json()
    msg = data.get("message")
    if not msg:
        return {"ok": True}
    chat_id = msg["chat"]["id"]
    kb = [[{"text": "Forex Journal ክፈት", "url": f"{WEB_URL}/journal"}]] if WEB_URL else []
    body = {"chat_id": chat_id, "text": "Trade ከመግባትህና ከወጣህ በኋላ እዚህ መዝግብ።"}
    if kb:
        body["reply_markup"] = {"inline_keyboard": kb}
    async with httpx.AsyncClient(timeout=15) as client:
        await client.post(f"{TG_API}/sendMessage", json=body)
    return {"ok": True}
