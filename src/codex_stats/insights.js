const arrange = document.querySelector("#arrange");
try { arrange.value = localStorage.getItem("summary-layout") || "standard"; } catch {}
document.body.dataset.layout = arrange.value;
arrange.onchange=()=>{
  document.body.dataset.layout = arrange.value;
  try { window.savePreference("summary-layout",arrange.value); } catch {}
  window.dispatchEvent(new Event("resize"));
};
const refresh = document.querySelector("#refresh-report");
if (document.querySelector("[data-canvas-mount][data-live]")) {
  refresh.hidden = false;
  refresh.onclick = async () => {
    refresh.disabled = true;
    refresh.textContent = "Updating…";
    try {
      const response = await fetch("refresh", {method:"POST", headers:{"X-Canvas":"refresh"}});
      if (!response.ok) throw Error();
      location.reload();
    } catch {
      refresh.disabled = false;
      refresh.textContent = "Refresh failed · retry";
    }
  };
}
// The desktop shell has live agents and projects immediately. Only switch
// documents when the user requests a report, never while they are working.
const reportActions = ["[data-settings]", '[data-action="open-wrapped"]', '[data-action="toggle-export"]'];
const notice = document.querySelector(".report-loading");
if (notice) {
  const message = notice.querySelector('[role="status"]');
  const title = notice.querySelector("h1");
  window.addEventListener("canvas-health", ({detail}) => {
    if (detail.indexed && !notice.classList.contains("failed")) {
      message.textContent = detail.indexed.toLocaleString() +
        (detail.indexed === 1 ? " session indexed" : " sessions indexed") + " · Calculating usage and costs…";
    }
  });
  const retry = document.createElement("button");
  retry.className = "action-button";
  retry.textContent = "Retry";
  let ready = false;
  let action = "";
  function showReport() {
    const workspace = ["canvas", "projects"].includes(document.body.dataset.view);
    notice.hidden = workspace && !action;
    notice.classList.toggle("compact", workspace);
    document.querySelector("main").hidden = !workspace;
    if (!notice.hidden && ready) {
      if (action) sessionStorage.setItem("report-action", action);
      location.replace(location.pathname);
    }
  }
  window.addEventListener("stats-view", () => { action = ""; showReport(); });
  document.addEventListener("click", event => {
    const selector = reportActions.find(item => event.target.closest(item));
    if (!selector) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    action = selector;
    showReport();
  }, true);
  async function prepare() {
    notice.classList.remove("failed");
    retry.remove();
    title.textContent = "Preparing insights";
    message.textContent = "Reading local session history…";
    try {
      const response = await fetch("refresh", {method:"POST",
        headers:{"X-Canvas":"refresh", "X-Initial-Report":"1"}});
      if (response.status === 409) return setTimeout(prepare, 1000);
      if (!response.ok) throw Error();
      ready = true;
      showReport();
    } catch {
      notice.classList.add("failed");
      title.textContent = "Insights couldn’t load";
      message.textContent = "You can keep working in Agents or try again.";
      notice.querySelector(".loading-head").append(retry);
    }
  }
  retry.onclick = prepare;
  showReport();
  prepare();
} else if (document.querySelector("[data-canvas-mount][data-live]")) {
  const action = sessionStorage.getItem("report-action");
  sessionStorage.removeItem("report-action");
  if (reportActions.includes(action))
    document.querySelector(action)?.click();
}
const open = document.querySelector("[data-insights]");
if (!facts.rows) {
  document.querySelector("[data-share-card]").remove();
  open.remove();
  return;
}
const dialog = document.createElement("dialog");
dialog.id = "insights";
dialog.setAttribute("aria-labelledby","insights-title");
dialog.innerHTML = `
  <header><h2 id="insights-title">Usage insights</h2><button id="dismiss">Close</button></header>
  <div class="choices">
    <select aria-label="Insight period" id="period">
      <option value="1">Today</option><option value="yesterday">Yesterday</option>
      <option value="thisWeek">This week</option><option value="lastWeek">Last week</option>
      <option value="7" selected>Last 7 days</option>
      <option value="30">Last 30 days</option><option value="year">Year to date</option>
      <option value="all">All time</option>
    </select>
    <select id="workspace" aria-label="Compare within project"><option value="">All projects</option></select>
    <select id="group" aria-label="Compare by"><option value="source">By agent</option><option value="model">By model</option></select>
  </div>
  <div id="findings" aria-live="polite"></div>
  <div class="choices">
    <select aria-label="Card theme" id="palette"><option value="#131a34">Midnight</option><option value="#124b43">Forest</option><option value="#502954">Plum</option></select>
    <button id="present">Present privately</button><button id="save-card">Save PNG</button><button id="save-badge">Save badge</button>
  </div>
  <small>Cards and badges include totals for the selected period and project. Names, paths and prompts are omitted.</small>
  <canvas width="1200" height="630" aria-label="Private report card"></canvas>
  <div id="private-live" hidden></div>
`;
document.body.append(dialog);
const find = id => dialog.querySelector("#"+id);
const period = find("period"), workspace = find("workspace"), group = find("group");
const findings = find("findings"), card = dialog.querySelector("canvas");
facts.projects.forEach((label,i) => workspace.add(new Option(label,i)));
const amount = n => "$"+(n/1e6).toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:2});
const ratio = (a,b) => b ? (100*a/b).toFixed(1)+"%" : "—";
const count = n => n.toLocaleString("en-US");
const keys = ["sessions","tokens","editing","calls","errors","input","cached","cost","missing","editCost"];
function total(rows) {
  const result = Object.fromEntries(keys.map(k=>[k,0]));
  for (const row of rows) for (const k of keys) result[k] += row[k] || 0;
  return result;
}
function grouped(rows, key) {
  const groups = new Map();
  for (const row of rows) {
    if (!groups.has(row[key])) groups.set(row[key],[]);
    groups.get(row[key]).push(row);
  }
  return Array.from(groups,([label,items])=>[label,total(items)]);
}
function add(tag, text, parent=findings) {
  const node = document.createElement(tag);
  node.textContent = text;
  parent.append(node);
  return node;
}
const day = 86400000;
const today = Date.parse(facts.today);
const iso = time => new Date(time).toISOString().slice(0,10);
let animation;
function draw(stats,daily) {
  const days = daily.length;
  cancelAnimationFrame(animation);
  const ctx = card.getContext("2d");
  const start = performance.now();
  function frame(time) {
    const progress = Math.max(0,Math.min(1,(time-start)/850));
    ctx.fillStyle = find("palette").value;
    ctx.fillRect(0,0,1200,630);
    function label(text,x,y,size,color="white") {
      ctx.fillStyle=color;
      ctx.font="bold "+size+"px system-ui";
      ctx.fillText(text,x,y,1050);
    }
    label("Agenting Desk    /    "+period.selectedOptions[0].text+"    /    "+facts.today,70,92,31,"#9beddf");
    label(count(stats.tokens),64,280,106);
    label("tokens",70,340,34);
    ctx.fillStyle="#9beddf";
    const months = Array(12).fill(0);
    for (const [date,row] of daily) months[Number(date.slice(5,7))-1] += row.tokens;
    if (period.value==="year") {
      const peak = Math.max(1,...months);
      months.forEach((tokens,i) => {
        const height = 130*tokens/peak*Math.min(1,Math.max(0,2*progress-i/12));
        ctx.fillRect(70+88*i,485-height,70,height);
        label("JFMAMJJASOND"[i],95+88*i,514,19);
        ctx.fillStyle="#9beddf";
      });
    } else {
      ctx.fillRect(70,380,1060,4);
      label(count(stats.sessions)+" sessions    ·    "+days+" active days",70,454,41);
    }
    const price = stats.missing ? "Incomplete pricing" : amount(stats.cost)+" estimated";
    label((period.value==="year" ? count(stats.sessions)+" sessions · "+days+" active days · " : "")+price,70,570,34,"#9beddf");
    if (progress<1) animation=requestAnimationFrame(frame);
  }
  frame(start+850);
  draw.finish=()=>{cancelAnimationFrame(animation);frame(start+850);};
  if (period.value==="year" && !matchMedia("(prefers-reduced-motion: reduce)").matches)
    animation=requestAnimationFrame(frame);
}
function render() {
  const range = period.value;
  const monday = today - ((new Date(today).getUTCDay()+6)%7)*day;
  const until = range==="yesterday" ? iso(today-day) : range==="lastWeek" ? iso(monday-day) : facts.today;
  const since = range==="yesterday" ? until : range==="thisWeek" ? iso(monday) :
    range==="lastWeek" ? iso(monday-7*day) : range==="year" ? facts.today.slice(0,4)+"-01-01" : range==="all" ? "" : iso(today-(Number(range)-1)*day);
  const rows = facts.rows.filter(r=>r.day>=since && r.day<=until && (!workspace.value || r.project===Number(workspace.value)));
  const stats = total(rows), daily = grouped(rows,"day");
  findings.replaceChildren();
  draw(stats,daily);
  for (const id of ["save-card","save-badge","present"]) find(id).disabled = !rows.length;
  if (!rows.length) {
    add("p","No sessions started in this period. Try a longer range or another project.");
    return;
  }
  add("h3",count(stats.sessions)+" sessions · "+count(stats.tokens)+" tokens");
  if (["1","7","30"].includes(range)) {
    const prior = total(facts.rows.filter(r=>r.day>=iso(Date.parse(since)-Number(range)*day)
      && r.day<since && (!workspace.value || r.project===Number(workspace.value))));
    if (prior.editing && stats.editing && prior.editCost && !stats.missing && !prior.missing) {
      const delta = (stats.editCost/stats.editing)/(prior.editCost/prior.editing)-1;
      add("p","Spend per editing session "+(Math.abs(delta)<.005 ? "was steady" :
        (delta>0?"rose ":"fell ")+Math.abs(100*delta).toFixed(1)+"%")+" compared with the preceding "+range+" day"+(range==="1"?"":"s")+
        " ("+amount(prior.editCost/prior.editing)+" → "+amount(stats.editCost/stats.editing)+").");
    }
  }
  if (stats.missing) add("p",stats.missing+" sessions lack a specific rate. Set model rates in config.toml to complete the comparison.");
  if (stats.errors) add("p",stats.errors+" of "+stats.calls+" tool calls failed. Check the Tools panel for recurring failures before retrying.");
  const peak = rows.reduce((a,b)=>(a.maxEdits||0)>(b.maxEdits||0)?a:b);
  if (peak.maxEdits>=10) add("p",peak.source+" edited one file "+peak.maxEdits+" times on "+peak.day+". Review the diff for repeated rewrites.");
  if (facts.limit && !workspace.value) {
    const month = total(facts.rows.filter(r=>r.day.startsWith(facts.today.slice(0,7)) && r.day<=facts.today));
    const [year,m,d] = facts.today.split("-").map(Number);
    const projected = month.cost/d*new Date(Date.UTC(year,m,0)).getUTCDate();
    add("p",month.missing ? "Monthly forecast unavailable because pricing is incomplete." :
      "Calendar month · "+amount(month.cost)+" spent of "+amount(facts.limit*1e6)+". At this daily average, projected spend is "+amount(projected)+".");
  }
  const wrap = add("div","");
  wrap.className="compare-scroll";
  const table = add("table","",wrap);
  const header = table.createTHead().insertRow();
  for (const h of [group.value==="source"?"Agent":"Model","Sessions","Cost","Per editing session","Cache reuse","Tool errors"]) add("th",h,header);
  const body = table.createTBody();
  for (const [name,s] of grouped(rows,group.value).sort((a,b)=>b[1].sessions-a[1].sessions)) {
    const tr = body.insertRow();
    for (const value of [name,s.sessions,s.missing?"—":amount(s.cost),s.editing&&!s.missing?amount(s.editCost/s.editing):"—",ratio(s.cached,s.input),ratio(s.errors,s.calls)])
      add("td",value,tr).dataset.label = header.cells[tr.cells.length-1].textContent;
  }
  add("small","Based on session start dates and recorded events. Task complexity varies. — indicates missing data or no denominator. Built-in rates dated "+facts.rates+".");
  const trend = daily.filter(([,s])=>s.input).slice(-30);
  if (trend.length) {
    add("h3","Cache reuse · "+ratio(stats.cached,stats.input));
    const chart = add("div","");
    chart.className="cache-bars";
    for (const [date,s] of trend) {
      const bar = add("span","",chart);
      bar.style.height = Math.max(2,100*s.cached/s.input)+"%";
      bar.title = date+" · "+ratio(s.cached,s.input);
    }
    add("small",trend[0][0]+" – "+trend.at(-1)[0]+" · Last "+trend.length+" days with cache data");
    if (trend.length>1 && trend.at(-1)[1].cached/trend.at(-1)[1].input < trend[0][1].cached/trend[0][1].input-.15)
      add("p","Cache reuse fell by more than 15 percentage points between these dates. Compare models and check for changes in repeated context.");
  }
  const milestone = [10000,1000,500,100,50,10].find(n=>stats.sessions>=n);
  if (milestone) add("p","Milestone reached · "+count(milestone)+" sessions in this selection");
  find("save-badge").onclick=()=>{
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="276" height="28"><rect width="276" height="28" rx="5" fill="#131a34"/><text x="138" y="19" text-anchor="middle" font-family="sans-serif" font-size="13" fill="white">Agenting Desk · ${count(stats.tokens)} tokens</text></svg>`;
    download(new Blob([svg],{type:"image/svg+xml"}),"agenting-desk.svg");
  };
}
function download(blob,name) {
  const link = document.createElement("a");
  link.download=name;
  link.href=URL.createObjectURL(blob);
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),30000);
}
find("save-card").onclick=()=>{
  draw.finish();
  card.toBlob(blob=>download(blob,"agenting-desk.png"));
};
dialog.onchange=render;
open.onclick=()=>{
  period.value = ({day:"1",week:"7",month:"30",all:"all"})[document.querySelector("[data-window-button].is-active")?.dataset.windowButton] || "7";
  render();
  dialog.showModal();
  dialog.scrollTop = 0;
};
document.querySelector("[data-share-card]").onclick=()=>{
  open.click();
  find("save-card").focus();
};
find("dismiss").onclick=()=>dialog.close();
find("present").onclick=()=>{
  dialog.classList.add("private");
  dialog.scrollTop=0;
  if (period.value==="year") render();
  document.body.classList.add("presenting");
  find("dismiss").textContent="End presentation";
  find("dismiss").focus();
};
window.addEventListener("canvas-health", event => {
  const live = find("private-live");
  const {working,waiting} = event.detail;
  live.hidden = false;
  live.textContent = "All projects · "+working+" active · "+waiting+" waiting for input";
});
dialog.onclose=()=>{
  dialog.classList.remove("private");
  document.body.classList.remove("presenting");
  find("dismiss").textContent="Close";
};
