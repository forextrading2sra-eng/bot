from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

JOURNAL_HTML = r"""<!doctype html>
<html lang="am">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Forex Journal</title>
<style>
  body{margin:0;background:#0e1116;color:#e6edf3;font-family:system-ui,sans-serif}
  .wrap{max-width:1040px;margin:0 auto;padding:14px}
  .stats{display:grid;grid-template-columns:repeat(5,1fr);gap:8px;margin-bottom:12px}
  @media(max-width:700px){.stats{grid-template-columns:repeat(2,1fr)}}
  .card{background:#161b22;border:1px solid #28313e;border-radius:10px;padding:12px;margin-bottom:12px;overflow-x:auto}
  .big{font-size:19px;font-weight:700;margin-top:4px}
  .lbl{font-size:12px;color:#9fb0c3}
  .row{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-bottom:8px}
  @media(max-width:650px){.row{grid-template-columns:1fr 1fr}}
  input,select,textarea,button{background:#1b222c;color:#e6edf3;border:1px solid #303947;padding:8px;border-radius:8px;font-size:13px;width:100%;box-sizing:border-box}
  button.save{background:#238636;border-color:#2ea043;font-weight:700;cursor:pointer}
  button.sec{background:#1f6feb;border-color:#388bfd;font-weight:700;cursor:pointer}
  button.del{background:#3a1619;border-color:#d94848;padding:4px 8px;width:auto;cursor:pointer}
  .chk{display:flex;align-items:center;gap:6px;font-size:13px}
  .chk input{width:auto}
  table{width:100%;border-collapse:collapse;font-size:13px}
  th,td{padding:8px 6px;border-bottom:1px solid #232b36;text-align:left;vertical-align:middle}
  .win{color:#3fb950;font-weight:700}
  .loss{color:#f85149;font-weight:700}
  .thumb{width:46px;height:32px;object-fit:cover;border-radius:5px;cursor:pointer;border:1px solid #303947}
  .modal{display:none;position:fixed;inset:0;background:rgba(0,0,0,.82);align-items:center;justify-content:center;padding:14px}
  .modal img{max-width:95vw;max-height:88vh;border-radius:8px}
</style>
</head>
<body>
<div class="wrap">
  <h2 style="margin:0 0 10px">Forex Journal</h2>
  <div class="stats">
    <div class="card" style="margin:0"><div class="lbl">Trades</div><div id="st-n" class="big">0</div></div>
    <div class="card" style="margin:0"><div class="lbl">Win Rate</div><div id="st-wr" class="big">0%</div></div>
    <div class="card" style="margin:0"><div class="lbl">Total R</div><div id="st-r" class="big">0R</div></div>
    <div class="card" style="margin:0"><div class="lbl">Net $</div><div id="st-p" class="big">$0</div></div>
    <div class="card" style="margin:0"><div class="lbl">Profit Factor</div><div id="st-pf" class="big">-</div></div>
  </div>
  <div class="card">
    <div class="row">
      <input id="pair" value="EUR/USD" placeholder="Pair">
      <select id="side"><option value="Buy">Buy</option><option value="Sell">Sell</option></select>
      <select id="res"><option value="Win">Win</option><option value="Loss">Loss</option><option value="BE">BE</option></select>
      <select id="sess"><option value="London">London</option><option value="NY">NY</option><option value="Asia">Asia</option></select>
    </div>
    <div class="row">
      <input id="entry" placeholder="Entry">
      <input id="sl" placeholder="SL">
      <input id="tp" placeholder="TP">
      <input id="lot" type="number" step="0.01" value="0.10" placeholder="Lot">
    </div>
    <div class="row">
      <input id="rmult" type="number" step="0.1" value="1" placeholder="R (+2 / -1)">
      <input id="pnl" type="number" step="0.01" value="0" placeholder="PnL ($)">
      <input id="setup" placeholder="Setup (Breakout...)">
      <select id="mood">
        <option value="Plan">በእቅድ (Plan)</option>
        <option value="FOMO">FOMO</option>
        <option value="Revenge">Revenge</option>
        <option value="Early">ቀድሜ ወጣሁ</option>
        <option value="News">በዜና ገባሁ</option>
      </select>
    </div>
    <div class="row" style="grid-template-columns:1fr 1fr 1fr">
      <label class="chk"><input id="followed" type="checkbox" checked>እቅድ ተከተልኩ</label>
      <input id="photo-in" type="file" accept="image/*" onchange="pickPhoto(this)">
      <button class="save" onclick="addTrade()">መዝግብ</button>
    </div>
    <div id="photo-st" class="lbl" style="margin-bottom:6px"></div>
    <textarea id="note" rows="2" placeholder="ለምን ገባህ? ምን ተማርክ?"></textarea>
  </div>
  <div class="card">
    <div class="row" style="grid-template-columns:1fr 1fr 1fr">
      <input id="f-pair" placeholder="Pair ፈልግ..." oninput="draw()">
      <select id="f-res" onchange="draw()">
        <option value="">ሁሉም</option>
        <option value="Win">Win</option>
        <option value="Loss">Loss</option>
        <option value="BE">BE</option>
      </select>
      <button class="sec" onclick="exportCsv()">CSV አውርድ</button>
    </div>
    <table>
      <thead><tr><th>ቀን</th><th>Pair</th><th>Session</th><th>ውጤት</th><th>R</th><th>$</th><th>Setup</th><th>ፎቶ</th><th>ማስታወሻ</th><th></th></tr></thead>
      <tbody id="rows"></tbody>
    </table>
  </div>
</div>
<div id="pic-mod" class="modal" onclick="this.style.display='none'">
  <img id="pic-full" alt="chart">
</div>
<script>
let ITEMS = [];
let PHOTO_DATA = "";
function pickPhoto(inp){
  const f = inp.files && inp.files[0];
  if(!f){ PHOTO_DATA = ""; document.getElementById("photo-st").textContent = ""; return; }
  const img = new Image();
  img.onload = () => {
    const scale = Math.min(1, 900 / img.width);
    const c = document.createElement("canvas");
    c.width = Math.round(img.width * scale);
    c.height = Math.round(img.height * scale);
    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    PHOTO_DATA = c.toDataURL("image/jpeg", 0.72);
    document.getElementById("photo-st").textContent = "ፎቶ ዝግጁ ነው (" + Math.round(PHOTO_DATA.length / 1024) + " KB)";
  };
  img.src = URL.createObjectURL(f);
}
function showPic(idx){
  if(!ITEMS[idx] || !ITEMS[idx].photo) return;
  document.getElementById("pic-full").src = ITEMS[idx].photo;
  document.getElementById("pic-mod").style.display = "flex";
}
async function load(){
  const r = await fetch("/api/journal");
  const d = await r.json();
  ITEMS = d.items || [];
  draw();
}
async function addTrade(){
  const res = document.getElementById("res").value;
  let rVal = Number(document.getElementById("rmult").value || 0);
  let pVal = Number(document.getElementById("pnl").value || 0);
  if(res === "Loss" && rVal > 0) rVal = -rVal;
  if(res === "Loss" && pVal > 0) pVal = -pVal;
  if(res === "BE"){ rVal = 0; pVal = 0; }
  const body = {
    pair: document.getElementById("pair").value.trim().toUpperCase() || "EUR/USD",
    side: document.getElementById("side").value,
    session: document.getElementById("sess").value,
    entry: document.getElementById("entry").value.trim(),
    sl: document.getElementById("sl").value.trim(),
    tp: document.getElementById("tp").value.trim(),
    lot: document.getElementById("lot").value.trim(),
    result: res, r_mult: rVal, pnl: pVal,
    setup: document.getElementById("setup").value.trim(),
    followed: document.getElementById("followed").checked,
    mood: document.getElementById("mood").value,
    note: document.getElementById("note").value.trim(),
    photo: PHOTO_DATA
  };
  await fetch("/api/journal", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body)
  });
  PHOTO_DATA = "";
  document.getElementById("photo-in").value = "";
  document.getElementById("photo-st").textContent = "";
  document.getElementById("note").value = "";
  load();
}
async function delTrade(id){
  await fetch("/api/journal/" + id, {method: "DELETE"});
  load();
}
function filtered(){
  const fp = document.getElementById("f-pair").value.trim().toUpperCase();
  const fr = document.getElementById("f-res").value;
  return ITEMS.filter(x => (!fp || x.pair.includes(fp)) && (!fr || x.result === fr));
}
function exportCsv(){
  const head = ["date","pair","side","session","entry","sl","tp","lot","result","r","pnl","setup","followed","mood","note"];
  const lines = [head.join(",")].concat(filtered().map(x => [
    x.created_at.slice(0,10), x.pair, x.side, x.session, x.entry, x.sl, x.tp, x.lot,
    x.result, x.r_mult, x.pnl, x.setup, x.followed, x.mood, x.note
  ].map(v => '"' + String(v ?? "").replace(/"/g, '""') + '"').join(",")));
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([lines.join("\n")], {type: "text/csv"}));
  a.download = "forex-journal.csv";
  a.click();
}
function draw(){
  const list = filtered();
  const wins = list.filter(x => x.result === "Win").length;
  const totR = list.reduce((s, x) => s + Number(x.r_mult || 0), 0);
  const netP = list.reduce((s, x) => s + Number(x.pnl || 0), 0);
  const gWin = list.filter(x => x.pnl > 0).reduce((s, x) => s + Number(x.pnl), 0);
  const gLos = Math.abs(list.filter(x => x.pnl < 0).reduce((s, x) => s + Number(x.pnl), 0));
  document.getElementById("st-n").textContent = String(list.length);
  document.getElementById("st-wr").textContent = list.length ? Math.round((wins / list.length) * 100) + "%" : "0%";
  document.getElementById("st-r").textContent = (totR > 0 ? "+" : "") + totR.toFixed(1) + "R";
  document.getElementById("st-p").textContent = (netP >= 0 ? "$" : "-$") + Math.abs(netP).toFixed(2);
  document.getElementById("st-pf").textContent = gLos > 0 ? (gWin / gLos).toFixed(2) : (gWin > 0 ? "∞" : "-");
  document.getElementById("rows").innerHTML = list.map(x => {
    const cls = x.result === "Win" ? "win" : (x.result === "Loss" ? "loss" : "");
    const rTxt = (x.r_mult > 0 ? "+" : "") + Number(x.r_mult).toFixed(1) + "R";
    const idx = ITEMS.indexOf(x);
    const pic = x.photo ? "<img class='thumb' src='" + x.photo + "' onclick='showPic(" + idx + ")'>" : "-";
    return "<tr><td>" + x.created_at.slice(0, 10) + "</td><td><strong>" + x.pair + "</strong> " + x.side + "</td><td>" +
      x.session + "</td><td class='" + cls + "'>" + x.result + "</td><td>" + rTxt + "</td><td>" +
      Number(x.pnl).toFixed(2) + "</td><td>" + (x.setup || x.mood) + "</td><td>" + pic + "</td><td>" +
      x.note + "</td><td><button class='del' onclick='delTrade(" + x.id + ")'>×</button></td></tr>";
  }).join("") || "<tr><td colspan='10'>ምንም መዝገብ የለም</td></tr>";
}
load();
</script>
</body>
</html>
"""
class TradeIn(BaseModel):
    pair: str
    side: str
    session: str = "London"
    entry: str = ""
    sl: str = ""
    tp: str = ""
    lot: str = ""
    result: str
    r_mult: float = 0.0
    pnl: float = 0.0
    setup: str = ""
    followed: bool = True
    mood: str = "Plan"
    note: str = ""
    photo: str = ""


def make_journal_router(db_fn):
    router = APIRouter()

    def ensure_table():
        with db_fn() as con:
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS journal (
                    id SERIAL PRIMARY KEY,
                    pair TEXT NOT NULL,
                    side TEXT NOT NULL,
                    entry TEXT NOT NULL DEFAULT '',
                    sl TEXT NOT NULL DEFAULT '',
                    tp TEXT NOT NULL DEFAULT '',
                    result TEXT NOT NULL,
                    r_mult DOUBLE PRECISION NOT NULL DEFAULT 0,
                    mood TEXT NOT NULL DEFAULT 'Plan',
                    note TEXT NOT NULL DEFAULT '',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                ALTER TABLE journal ADD COLUMN IF NOT EXISTS session TEXT NOT NULL DEFAULT 'London';
                ALTER TABLE journal ADD COLUMN IF NOT EXISTS lot TEXT NOT NULL DEFAULT '';
                ALTER TABLE journal ADD COLUMN IF NOT EXISTS pnl DOUBLE PRECISION NOT NULL DEFAULT 0;
                ALTER TABLE journal ADD COLUMN IF NOT EXISTS setup TEXT NOT NULL DEFAULT '';
                ALTER TABLE journal ADD COLUMN IF NOT EXISTS followed BOOLEAN NOT NULL DEFAULT TRUE;
                ALTER TABLE journal ADD COLUMN IF NOT EXISTS photo TEXT NOT NULL DEFAULT '';
                """
            )

    @router.get("/journal", response_class=HTMLResponse)
    def journal_page():
        return JOURNAL_HTML

    @router.get("/api/journal")
    def list_trades():
        ensure_table()
        with db_fn() as con:
            rows = con.execute(
                """
                SELECT id, pair, side, session, entry, sl, tp, lot, result, r_mult, pnl,
                       setup, followed, mood, note, photo, created_at
                FROM journal ORDER BY id DESC LIMIT 120
                """
            ).fetchall()
        for r in rows:
            r["created_at"] = r["created_at"].isoformat()
        return {"items": rows}

    @router.post("/api/journal")
    def create_trade(item: TradeIn):
        ensure_table()
        if item.side not in ("Buy", "Sell") or item.result not in ("Win", "Loss", "BE"):
            raise HTTPException(status_code=400, detail="bad value")
        photo = item.photo if item.photo.startswith("data:image/") and len(item.photo) <= 450_000 else ""
        with db_fn() as con:
            row = con.execute(
                """
                INSERT INTO journal (pair, side, session, entry, sl, tp, lot, result, r_mult, pnl, setup, followed, mood, note, photo)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    item.pair[:20], item.side, item.session[:16], item.entry[:30], item.sl[:30], item.tp[:30],
                    item.lot[:16], item.result, item.r_mult, item.pnl, item.setup[:40], item.followed,
                    item.mood[:30], item.note[:500], photo,
                ),
            ).fetchone()
        return {"id": row["id"]}

    @router.delete("/api/journal/{trade_id}")
    def delete_trade(trade_id: int):
        ensure_table()
        with db_fn() as con:
            con.execute("DELETE FROM journal WHERE id = %s", (trade_id,))
        return {"ok": True}

    return router
