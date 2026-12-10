HTML_PAGE = """<!doctype html>
<html lang="am">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pain Zone</title>
<style>
  body{margin:0;background:#0e1116;color:#e6edf3;font-family:system-ui,sans-serif}
  .wrap{max-width:1120px;margin:0 auto;padding:14px}
  .breaking{display:none;background:#3a1619;border:1px solid #d94848;padding:10px 12px;border-radius:8px;margin-bottom:12px}
  .top{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between;margin-bottom:12px}
  .left,.controls{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
  button,select,input,textarea{background:#1b222c;color:#e6edf3;border:1px solid #303947;padding:7px 10px;border-radius:8px;font-size:13px}
  button{cursor:pointer}
  button.on{background:#d94848;border-color:#d94848;font-weight:700}
  button.ai{background:#238636;border-color:#2ea043;font-weight:700}
  .grid{display:grid;grid-template-columns:205px 1fr;gap:12px;align-items:start}
  @media(max-width:760px){.grid{grid-template-columns:1fr}}
  .side{display:flex;flex-direction:column;gap:10px}
  .card{background:#161b22;border:1px solid #28313e;border-radius:10px;padding:10px;overflow-x:auto}
  .sec{font-weight:700;font-size:12px;margin-bottom:6px}
  .rng{display:flex;flex-direction:column;gap:5px}
  .rng button{text-align:left;padding:6px 8px;font-size:12px}
  .cb-row,.leg-row{display:flex;align-items:center;justify-content:space-between;padding:4px 0;border-bottom:1px solid #232b36;font-size:12px}
  .cb-cur{color:#9fb0c3;font-weight:600}
  table{width:100%;border-collapse:collapse;font-size:13px}
  th,td{padding:8px 6px;border-bottom:1px solid #232b36;text-align:left;vertical-align:top}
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
      <select id="tz" onchange="setOffset(this.value)"></select>
      <button id="lang-btn" onclick="nextLang()"></button>
    </div>
  </div>
  <div class="grid">
    <aside class="side">
      <div class="card">
        <div id="up-h" class="sec"></div>
        <div id="up-body" class="note" style="margin-top:0"></div>
      </div>
      <div class="card">
        <input id="q" style="width:100%;box-sizing:border-box;margin-bottom:8px" oninput="setQuery(this.value)">
        <div class="rng">
          <button id="r-today" onclick="setRange('today')"></button>
          <button id="r-yest" onclick="setRange('yesterday')"></button>
          <button id="r-week" class="on" onclick="setRange('week')"></button>
        </div>
      </div>
      <div class="card">
        <div id="leg-h" class="sec"></div>
        <div class="leg-row"><span>🔴</span><span id="leg-hi"></span></div>
        <div class="leg-row" style="border-bottom:none"><span>🟠</span><span id="leg-md"></span></div>
      </div>
      <div class="card">
        <div id="rates-h" class="sec"></div>
        <div id="rates"></div>
      </div>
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
const FLAGS = {
  AUD:"🇦🇺", USD:"🇺🇸", GBP:"🇬🇧", NZD:"🇳🇿",
  CAD:"🇨🇦", EUR:"🇪🇺", JPY:"🇯🇵", CHF:"🇨🇭"
};
const ORDER = ["AUD","USD","GBP","NZD","CAD","EUR","JPY","CHF"];
const LANGS = ["am","en","ar"];
const TXT = {
  am: {
    cal: "Calendar ዜናዎች", sp: "ንግግሮች", rates: "Central Bank Rates",
    up: "ቀጣይ ዜና", search: "ዜና ፈልግ...",
    today: "ዛሬ", yest: "ትናንት", week: "ይህ ሳምንት",
    leg: "Impact Legend", hi: "ከፍተኛ", md: "መካከለኛ",
    cur: "ገንዘብ", ev: "ዜና", prev: "ያለፈው", fore: "የሚጠበቀው", act: "የሆነው",
    brk: "ዋና ዜና:", empty: "ምንም የለም", close: "ዝጋ",
    open: "ምንጩን ክፈት", next: "EN",
    aiTitle: "ስለ ዜና ጠይቅ",
    aiPh: "ምሳሌ: የEUR ዜና ከተጠበቀው በላይ ቢወጣ ምን ይፈጠራል?",
    send: "ላክ", loading: "እየመለሰ ነው..."
  },
  en: {
    cal: "Calendar", sp: "Speeches", rates: "Central Bank Rates",
    up: "Up Next", search: "Search events...",
    today: "Today", yest: "Yesterday", week: "This Week",
    leg: "Impact Legend", hi: "High Impact", md: "Medium Impact",
    cur: "Currency", ev: "Event", prev: "Previous", fore: "Forecast", act: "Actual",
    brk: "Breaking:", empty: "No items", close: "Close",
    open: "Open official source", next: "عربي",
    aiTitle: "Ask about news",
    aiPh: "Example: What if EUR news beats forecast?",
    send: "Send", loading: "Thinking..."
  },
  ar: {
    cal: "الأخبار", sp: "الخطابات", rates: "Central Bank Rates",
    up: "القادم", search: "ابحث...",
    today: "اليوم", yest: "أمس", week: "هذا الأسبوع",
    leg: "مستوى التأثير", hi: "تأثير مرتفع", md: "تأثير متوسط",
    cur: "العملة", ev: "الخبر", prev: "السابق", fore: "المتوقع", act: "الفعلي",
    brk: "عاجل:", empty: "لا توجد بيانات", close: "إغلاق",
    open: "فتح المصدر الرسمي", next: "አማ",
    aiTitle: "اسأل عن الأخبار",
    aiPh: "مثال: ماذا يحدث إذا جاء خبر اليورو أعلى من المتوقع؟",
    send: "إرسال", loading: "جارٍ الرد..."
  }
};
let LANG = localStorage.getItem("pz_lang") || "am";
if(!TXT[LANG]) LANG = "am";
const localOff = -Math.round(new Date().getTimezoneOffset() / 60);
let OFF = Number(localStorage.getItem("pz_off") ?? localOff);
let TAB = "calendar";
let RANGE = "week";
let Q = "";
let DATA = {events: [], rates: [], breaking: null};

function labelOff(n){ return n === 0 ? "UTC" : "UTC" + (n > 0 ? "+" + n : n); }
function fillTz(){
  const sel = document.getElementById("tz");
  let opts = "";
  for(let i = -12; i <= 14; i++){
    opts += "<option value='" + i + "'>" + labelOff(i) + "</option>";
  }
  sel.innerHTML = opts;
  sel.value = String(OFF);
}
function dayKey(ms){
  return new Date(ms + OFF * 3600000).toISOString().slice(0, 10);
}
function clockNow(){
  const d = new Date(Date.now() + OFF * 3600000);
  const hh = String(d.getUTCHours()).padStart(2, "0");
  const mm = String(d.getUTCMinutes()).padStart(2, "0");
  return hh + ":" + mm + " (" + labelOff(OFF) + ")";
}
function fmt(iso){
  const d = new Date(new Date(iso).getTime() + OFF * 3600000);
  return new Intl.DateTimeFormat("en-US", {
    timeZone: "UTC", weekday: "short", month: "short", day: "numeric",
    hour: "numeric", minute: "2-digit"
  }).format(d);
}
function setTab(t){ TAB = t; draw(); }
function setRange(r){ RANGE = r; draw(); }
function setQuery(v){ Q = v.trim().toLowerCase(); draw(); }
function setOffset(v){ OFF = Number(v); localStorage.setItem("pz_off", String(OFF)); draw(); }
function nextLang(){
  LANG = LANGS[(LANGS.indexOf(LANG) + 1) % LANGS.length];
  localStorage.setItem("pz_lang", LANG);
  draw();
}
function visible(){
  const today = dayKey(Date.now());
  const yest = dayKey(Date.now() - 86400000);
  return DATA.events.filter(e => {
    if(TAB === "speeches" ? !e.is_speech : e.is_speech) return false;
    const dk = dayKey(new Date(e.utc_time).getTime());
    if(RANGE === "today" && dk !== today) return false;
    if(RANGE === "yesterday" && dk !== yest) return false;
    if(Q && !(e.currency + " " + e.title).toLowerCase().includes(Q)) return false;
    return true;
  });
}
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
  document.documentElement.dir = LANG === "ar" ? "rtl" : "ltr";
  document.getElementById("t-cal").textContent = L.cal;
  document.getElementById("t-sp").textContent = L.sp;
  document.getElementById("t-cal").className = TAB === "calendar" ? "on" : "";
  document.getElementById("t-sp").className = TAB === "speeches" ? "on" : "";
  document.getElementById("lang-btn").textContent = L.next;
  document.getElementById("up-h").textContent = L.up;
  document.getElementById("q").placeholder = L.search;
  document.getElementById("r-today").textContent = L.today;
  document.getElementById("r-yest").textContent = L.yest;
  document.getElementById("r-week").textContent = L.week;
  document.getElementById("r-today").className = RANGE === "today" ? "on" : "";
  document.getElementById("r-yest").className = RANGE === "yesterday" ? "on" : "";
  document.getElementById("r-week").className = RANGE === "week" ? "on" : "";
  document.getElementById("leg-h").textContent = L.leg;
  document.getElementById("leg-hi").textContent = L.hi;
  document.getElementById("leg-md").textContent = L.md;
  document.getElementById("rates-h").textContent = L.rates;
  document.getElementById("h-time").textContent = clockNow();
  document.getElementById("h-cur").textContent = L.cur;
  document.getElementById("h-ev").textContent = L.ev;
  document.getElementById("h-prev").textContent = L.prev;
  document.getElementById("h-fore").textContent = L.fore;
  document.getElementById("h-act").textContent = L.act;
  document.getElementById("m-close").textContent = L.close;

  const nextEv = DATA.events.find(e => new Date(e.utc_time).getTime() > Date.now());
  document.getElementById("up-body").textContent = nextEv
    ? nextEv.currency + " — " + nextEv.title + " (" + fmt(nextEv.utc_time) + ")"
    : L.empty;

  const brk = document.getElementById("brk");
  if(DATA.breaking){
    brk.style.display = "block";
    brk.innerHTML = "<strong>" + L.brk + "</strong> " + DATA.breaking.currency + " — " + DATA.breaking.title + " (" + DATA.breaking.actual + ")";
  } else {
    brk.style.display = "none";
  }
  const byCur = Object.fromEntries(DATA.rates.map(r => [r.cur, r.rate]));
  document.getElementById("rates").innerHTML = ORDER.map(c =>
    "<div class='cb-row'><span>" + (FLAGS[c] || "") + " <strong>" + (byCur[c] || "-") + "</strong></span><span class='cb-cur'>" + c + "</span></div>"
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
setInterval(() => { document.getElementById("h-time").textContent = clockNow(); }, 15000);
</script>
</body>
</html>
"""
