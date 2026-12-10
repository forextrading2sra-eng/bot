import json
import os
import time
from collections import defaultdict, deque

import requests
from fastapi import Body, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse

HERE = os.path.dirname(os.path.abspath(__file__))
app = FastAPI()

KEY = os.environ.get("GEMINI_API_KEY", "")
MODELS = [m.strip() for m in os.environ.get(
    "GEMINI_MODELS", "gemini-3.8-flash,gemini-3.5-flash-lite").split(",") if m.strip()]
HITS = defaultdict(deque)


def limited(ip, n=4, per=60):
    now = time.time()
    q = HITS[ip]
    while q and now - q[0] > per:
        q.popleft()
    if len(q) >= n:
        return True
    q.append(now)
    return False


@app.get("/")
def home():
    p = os.path.join(HERE, "index.html")
    if os.path.exists(p):
        return FileResponse(p)
    return PlainTextResponse(
        "index.html not found. Files here: " + ", ".join(sorted(os.listdir(HERE))),
        status_code=404)


@app.get("/health")
def health():
    return PlainTextResponse("ok")


@app.post("/api/ai")
def ai(request: Request, d: dict = Body(default={})):
    ip = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (
        request.client.host if request.client else "x")
    if limited(ip):
        return JSONResponse({"error": "rate"}, status_code=429)
    trades = d.get("trades")
    if not KEY or not isinstance(trades, list) or not trades or len(trades) > 60:
        return JSONResponse({"error": "bad"}, status_code=400)
    lang = "Amharic" if d.get("lang") == "am" else "English"
    prompt = (
        f"You are a trading-journal coach. Reply in {lang}. Using the stats and trades below, give: "
        "1) a 3-line summary, 2) top 3 strengths, 3) top 3 weaknesses or mistake patterns "
        "(look at emotions, sessions, pairs, mistakes), 4) 3 concrete rules for next week. "
        "Be specific, honest and short. Educational only, never financial advice.\n"
        f"Stats: {json.dumps(d.get('stats') or {}, ensure_ascii=False)[:1000]}\n"
        f"Trades JSON: {json.dumps(trades, ensure_ascii=False)[:20000]}"
    )
    body = {"contents": [{"parts": [{"text": prompt}]}]}
    for m in MODELS:
        try:
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                headers={"x-goog-api-key": KEY}, json=body, timeout=40)
            if r.ok:
                parts = r.json()["candidates"][0]["content"]["parts"]
                text = "".join(p.get("text", "") for p in parts).strip()
                if text:
                    return {"text": text, "model": m}
        except Exception:
            pass
    return JSONResponse({"error": "unavailable"}, status_code=503)
