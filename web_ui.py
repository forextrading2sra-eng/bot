HTML_PAGE = """<!doctype html>
<html lang="am">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pain Zone</title>
<style>
  body{margin:0;background:#0e1116;color:#e6edf3;font-family:system-ui,sans-serif}
  .wrap{max-width:1100px;margin:0 auto;padding:14px}
  .breaking{display:none;background:#3a1619;border:1px solid #d94848;padding:10px 12px;border-radius:8px;margin-bottom:12px}
  .top{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between;margin-bottom:12px}
  .left,.controls{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
  button,select,textarea{background:#1b222c;color:#e6edf3;border:1px solid #303947;padding:7px 10px;border-radius:8px;font-size:13px}
  button{cursor:pointer}
  button.on{background:#d94848;border-color:#d94848;font-weight:700}
  button.ai{background:#238636;border-color:#2ea043;font-weight:700}
  .grid{display:grid;grid-template-columns:220px 1fr;gap:12px}
  @media(max-width:760px){.grid{grid-template-columns:1fr}}
  .card{background:#161b22;border:1px solid #28313e;border-radius:10px;padding:12px;overflow-x:auto}
  table{width:100%;border-collapse:collapse;font-size:13px}
  th,td{padding:8px 6px;border-bottom:1px solid #232b36;text-align:left;vertical-align:top}
  .rate-row{display:flex;justify-content:space-between;padding:6px 0;border-bottom:1px solid #232b36;font-size:13px}
  .folder{background:#e3b341;color:#111;border:none;border-radius:6px;padding:4px 8px;font-weight:700}
  .note{color:#9fb0c3;font-size:12px;margin-top:4px}
  .modal{display:none;position:fixed;inset:0;background:rgba(0,0,0,.7);align-items:center;justify-content:center;padding:16px}
  .modal .box{background:#161b22;border:1px solid #394659;border-radius:10px;max-width:520px;width:100%;padding:16px}
  .ans{margin-top:10px;line-height:1.5;font-size:14px;white-space:pre-line}
  textarea{width:100%;box-sizing:border-box;min-height:74px;margin-top:6px}
  a{color:#79c0ff}
</style>
</head>
<body>
<div class="wrap">
  <div id="brk" class="breaking"></div>
  <div class="top">
    <div class="left">
      <button class="ai" onclick="openAi()">AI</button>
      <strong>PAIN ZONE</strong>
    </div>
    <div class="controls">
      <button id="t-cal" class="on" onclick="setTab('calendar')"></button>
      <button id="t-sp" onclick="setTab('speeches')"></button>
      <select id="tz" onchange="setTz(this.value)"></select>
      <button id="lang-btn" onclick="toggleLang()"></button>
    </div>
  </div>
  <div class="grid">
    <aside class="card">
      <div id="rates-h" style="font-weight:700;margin-bottom:8px"></div>
      <div id="rates"></div>
    </aside>
    <main class="card">
      <table>
        <thead>
          <tr>
            <th id="h-time"></th>
            <th id="h-cur"></th>
            <th id="h-ev"></th>
            <th id="h-prev"></th>
            <th id="h-fore"></th>
            <th id="h-act"></th>
            <th></th>
          </tr>
        </thead>
        <tbody id="rows"></tbody>
      </table>
    </main>
  </div>
</div>

<div id="mod" class="modal" onclick="if(event.target===this)this.style.display='none'">
  <div class="box">
    <h3 id="m-title" style="margin:0 0 8px"></h3>
    <div id="m-body" class="ans"></div>
    <div style="margin-top:12px;text-align:right">
      <button id="m-close" onclick="document.getElementById('mod').style.display='none'"></button>
    </div>
  </div>
</div>

<div id="ai-mod" class="modal" onclick="if(event.target===this)this.style.display='none'">
  <div class="box">
    <h3 id="ai-title" style="margin:0 0 6px"></h3>
    <textarea id="ai-q"></textarea>
    <div style="margin-top:8px;display:flex;gap:8px;justify-content:flex-end">
      <button id="ai-send" class="ai" onclick="askAi()"></button>
      <button id="ai-close" onclick="document.getElementById('ai-mod').style.display='none'"></button>
    </div>
    <div id="ai-ans" class="ans"></div>
  </div>
</div>
<script>
const TXT = {
  am: {
    cal: "Calendar ዜናዎች", sp: "ንግግሮች", rates: "Interest Rates",
    time: "ሰዓት", cur: "ገንዘብ", ev: "ዜና",
    prev: "ያለፈው", fore: "የሚጠበቀው", act: "የሆነው",
    brk: "ዋና ዜና:", empty: "ምንም የለም", close: "ዝጋ",
    open: "ምንጩን ክፈት", lang: "EN",
    aiTitle: "ስለ ዜና ጠይቅ",
    aiPh: "ምሳሌ: የEUR ዜና ከተጠበቀው በላይ ቢወጣ ምን ይፈጠራል?",
    send: "ላክ", loading: "እየመለሰ ነው..."
  },
  en: {
    cal: "Calendar", sp: "Speeches", rates: "Interest Rates",
    time: "Time", cur: "Currency", ev: "Event",
    prev: "Previous", fore: "Forecast", act: "Actual",
    brk: "Breaking:", empty: "No items", close: "Close",
    open: "Open official source", lang: "አማ",
    aiTitle: "Ask about news",
    aiPh: "Example: What if EUR news beats forecast?",
    send: "Send", loading: "Thinking..."
  }
};
let LANG = localStorage.getItem("pz_lang") || "am";
let TZ = localStorage.getItem("pz_tz") || Intl.DateTimeFormat().resolvedOptions().timeZone || "America/New_York";
let TAB = "calendar";
let DATA = {events: [], rates: [], breaking: null};

function fillTz(){
  const sel = document.getElementById("tz");
  const zones = Intl.supportedValuesOf ? Intl.supportedValuesOf("timeZone") : ["America/New_York","Africa/Addis_Ababa","Europe/London","UTC"];
  sel.innerHTML = zones.map(z => "<option value='" + z + "'>" + z + "</option>").join("");
  sel.value = zones.includes(TZ) ? TZ : "America/New_York";
}
function fmt(iso){
  return new Intl.DateTimeFormat("en-US", {
    timeZone: TZ, weekday: "short", month: "short", day: "numeric",
    hour: "numeric", minute: "2-digit"
  }).format(new Date(iso));
}
function setTab(t){ TAB = t; draw(); }
function setTz(z){ TZ = z; localStorage.setItem("pz_tz", z); draw(); }
function toggleLang(){ LANG = LANG === "am" ? "en" : "am"; localStorage.setItem("pz_lang", LANG); draw(); }
function visible(){ return DATA.events.filter(e => TAB === "speeches" ? e.is_speech : !e.is_speech); }

function openFolder(i){
  const e = visible()[i];
  if(!e) return;
  const L = TXT[LANG];
  document.getElementById("m-title").textContent = e.currency + " — " + e.title;
  document.getElementById("m-body").innerHTML =
    (e.headline ? "<p><strong>" + e.headline + "</strong></p>" : "") +
    "<p><a href='" + e.source_url + "' target='_blank' rel='noopener'>" + L.open + "</a></p>";
  document.getElementById("mod").style.display = "flex";
}
function openAi(){
  const L = TXT[LANG];
  document.getElementById("ai-title").textContent = L.aiTitle;
  document.getElementById("ai-q").placeholder = L.aiPh;
  document.getElementById("ai-send").textContent = L.send;
  document.getElementById("ai-close").textContent = L.close;
  document.getElementById("ai-mod").style.display = "flex";
}
async function askAi(){
  const q = document.getElementById("ai-q").value.trim();
  if(!q) return;
  const L = TXT[LANG];
  document.getElementById("ai-ans").textContent = L.loading;
  try{
    const r = await fetch("/api/ai-ask", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({q: q, lang: LANG})
    });
    const d = await r.json();
    document.getElementById("ai-ans").textContent = d.text;
  }catch(_){
    document.getElementById("ai-ans").textContent = L.empty;
  }
}
function draw(){
  const L = TXT[LANG];
  document.getElementById("t-cal").textContent = L.cal;
  document.getElementById("t-sp").textContent = L.sp;
  document.getElementById("t-cal").className = TAB === "calendar" ? "on" : "";
  document.getElementById("t-sp").className = TAB === "speeches" ? "on" : "";
  document.getElementById("lang-btn").textContent = L.lang;
  document.getElementById("rates-h").textContent = L.rates;
  document.getElementById("h-time").textContent = L.time;
  document.getElementById("h-cur").textContent = L.cur;
  document.getElementById("h-ev").textContent = L.ev;
  document.getElementById("h-prev").textContent = L.prev;
  document.getElementById("h-fore").textContent = L.fore;
  document.getElementById("h-act").textContent = L.act;
  document.getElementById("m-close").textContent = L.close;

  const brk = document.getElementById("brk");
  if(DATA.breaking){
    brk.style.display = "block";
    brk.innerHTML = "<strong>" + L.brk + "</strong> " + DATA.breaking.currency + " — " + DATA.breaking.title + " (" + DATA.breaking.actual + ")";
  } else {
    brk.style.display = "none";
  }
  document.getElementById("rates").innerHTML = DATA.rates.map(r =>
    "<div class='rate-row'><span>" + r.bank + " (" + r.cur + ")</span><strong>" + r.rate + "</strong></div>"
  ).join("");
  const list = visible();
  document.getElementById("rows").innerHTML = list.length ? list.map((e, i) => {
    const dot = e.impact === "High" ? "🔴" : "🟠";
    const btn = e.source_url ? "<button class='folder' onclick='openFolder(" + i + ")'>📁</button>" : "";
    return "<tr><td>" + fmt(e.utc_time) + "</td><td>" + dot + " " + e.currency + "</td><td><strong>" + e.title + "</strong>" +
      (e.headline ? "<div class='note'>" + e.headline + "</div>" : "") +
      "</td><td>" + e.previous + "</td><td>" + e.forecast + "</td><td><strong>" + (e.actual || "-") + "</strong></td><td>" + btn + "</td></tr>";
  }).join("") : "<tr><td colspan='7'>" + L.empty + "</td></tr>";
}
async function load(){
  const r = await fetch("/api/board");
  DATA = await r.json();
  draw();
}
fillTz();
draw();
load();
setInterval(load, 60000);
</script>
</body>
</html>
"""
