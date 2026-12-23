// A single observer keeps hidden windows cheap and redraws the visible plot at its actual width.
const dateLabel = (day) => new Date(day + "T00:00:00").toLocaleDateString("en-US", {month:"short", day:"numeric"});
const compact = new Intl.NumberFormat("en-US", {notation:"compact", maximumSignificantDigits:3});
const money = new Intl.NumberFormat("en-US", {style:"currency", currency:"USD", maximumFractionDigits:4});
const plotObserver = new ResizeObserver(entries => {
  for (const {target, contentRect} of entries) {
    if (contentRect.width) drawTrend(target);
  }
});

function drawTrend(plot) {
  const panel = plot.closest(".trend");
  const points = JSON.parse(panel.dataset.series);
  const select = panel.querySelector("select");
  const cost = select.value === "estimated_cost_usd";
  const values = points.map(p => p[select.value]);
  const last = values.length - 1;
  const bars = panel.querySelector(".chart-types button:last-child").getAttribute("aria-pressed") === "true";
  const width = plot.clientWidth, height = plot.clientHeight;
  const left = cost ? 64 : 51, right = width - 23, bottom = height - 32;
  const max = Math.max(...values) || 1;
  const magnitude = 10 ** Math.floor(Math.log10(max / 4));
  const step = Math.max(cost ? 0.0001 : 1, Math.ceil(max / 4 / magnitude) * magnitude);
  const space = (right - left) / (bars || !last ? last + 1 : last);
  const x = i => left + (i + (bars || !last ? 0.5 : 0)) * space;
  const y = v => bottom - v / (step * 4) * (bottom - 18);
  const format = n => cost ? money.format(n) : n.toLocaleString("en-US");
  const id = "wash-" + windows.indexOf(panel.closest(".window"));
  let svg = `<defs><linearGradient id="${id}" x2="0" y2="1">
    <stop stop-color="#5967ff" stop-opacity=".29"/><stop offset="1" stop-color="#5967ff" stop-opacity=".02"/>
    </linearGradient></defs>`;
  for (let i = 0; i <= 4; i++) {
    const v = step * i;
    svg += `<path d="M${left} ${y(v)}H${right}" stroke="#dce2ef" stroke-dasharray="4 4"/>
      <text x="${left-10}" y="${y(v)+4}" text-anchor="end">${cost ? "$" : ""}${compact.format(v)}</text>`;
  }
  const ticks = Math.max(1, Math.floor((right-left) / 68));
  const labels = new Set(Array.from({length:ticks+1}, (_, i) => Math.round(last*i/ticks)));
  for (const i of labels) {
    svg += `<text x="${x(i)}" y="${height-6}" text-anchor="middle">${dateLabel(points[i].day)}</text>`;
  }
  if (bars) {
    const w = Math.min(48, space * .64);
    values.forEach((v,i) => {
      svg += `<rect x="${x(i)-w/2}" y="${y(v)}" width="${w}" height="${bottom-y(v)}" rx="${Math.min(4,w/4)}" fill="currentColor"/>`;
    });
  } else {
    let line = `M${x(0)} ${y(values[0])}`;
    // Horizontal handles keep the curve between recorded values, even next to zero days.
    for (let i = 1; i <= last; i++) {
      line += ` C${x(i-1)+space*.38} ${y(values[i-1])}, ${x(i)-space*.38} ${y(values[i])}, ${x(i)} ${y(values[i])}`;
    }
    svg += `<path d="${line} V${bottom} H${left}Z" fill="url(#${id})"/>
      <path d="${line}" fill="none" stroke="currentColor" stroke-width="3"/>`;
    if (last < 14) values.forEach((v,i) => {
      svg += `<circle cx="${x(i)}" cy="${y(v)}" r="4.5" stroke="currentColor" stroke-width="2.5" fill="white"/>`;
    });
  }
  plot.querySelector("svg").innerHTML = svg + '<g visibility="hidden"><path stroke="currentColor" stroke-dasharray="4 3"/><circle r="6" fill="currentColor" stroke="white" stroke-width="2"/></g>';
  const tip = plot.querySelector("output");
  const guide = plot.querySelector("g");
  const peak = values.indexOf(Math.max(...values));
  const range = last ? `${dateLabel(points[0].day)} – ${dateLabel(points[last].day)}` : points[0].day;
  panel.querySelector(".chart-foot span").textContent = range + (last ? `   ·   Peak ${format(values[peak])} on ${dateLabel(points[peak].day)}` : "");
  plot.setAttribute("aria-valuemin", "0");
  plot.setAttribute("aria-valuemax", last);
  plot.setAttribute("aria-label", "Daily " + select.selectedOptions[0].textContent);
  let index = peak;
  function inspect(i) {
    index = Math.min(last, Math.max(0, i));
    const text = `${points[index].day}  ·  ${format(values[index])}`;
    plot.setAttribute("aria-valuenow", index);
    plot.setAttribute("aria-valuetext", text);
    tip.textContent = text;
    tip.hidden = false;
    tip.style.left = Math.max(0, Math.min(width-tip.offsetWidth, x(index)-tip.offsetWidth/2))+"px";
    tip.style.top = Math.max(-13, y(values[index])-47)+"px";
    guide.setAttribute("visibility","visible");
    guide.querySelector("path").setAttribute("d", `M${x(index)} 10V${bottom}`);
    const dot = guide.querySelector("circle");
    dot.setAttribute("cx", x(index));
    dot.setAttribute("cy", y(values[index]));
  }
  function hide() {
    guide.setAttribute("visibility","hidden");
    tip.hidden = true;
  }
  plot.onpointermove = plot.onpointerdown = e => inspect(Math.round((e.clientX-plot.getBoundingClientRect().left-x(0))/space));
  plot.onpointerleave = plot.onblur = hide;
  plot.onfocus = () => inspect(index);
  plot.onkeydown = e => {
    const keys = {ArrowLeft:index-1, ArrowRight:index+1, Home:0, End:last};
    if (Object.hasOwn(keys, e.key)) {
      e.preventDefault();
      inspect(keys[e.key]);
    }
    if (e.key === "Escape") hide();
  };
  inspect(peak);
  hide();
}

for (const panel of document.querySelectorAll(".trend")) {
  const plot = panel.querySelector(".plot");
  plotObserver.observe(plot);
  panel.addEventListener("stats-redraw", () => { if (plot.clientWidth) drawTrend(plot); });
  panel.querySelector("select").onchange = () => drawTrend(plot);
  const types = panel.querySelectorAll(".chart-types button");
  for (const button of types) button.onclick = () => {
    for (const type of types) type.setAttribute("aria-pressed", type === button);
    drawTrend(plot);
  };
  panel.querySelector("[data-csv]").onclick = () => {
    const rows = JSON.parse(panel.dataset.series).map(p => [p.day,p.total_tokens,p.requests,p.estimated_cost_usd].join(","));
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([["date,tokens,requests,estimated_cost_usd",...rows].join("\r\n")],{type:"text/csv"}));
    link.download = `codex-stats-${activeSectionId()}-daily.csv`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };
}
for (const button of document.querySelectorAll("[data-open-projects]")) {
  button.onclick = () => {
    setActiveView("stats");
    const project = activeSection().querySelector(".project-tab-button");
    project?.focus({preventScroll:true});
    project?.closest(".panel").scrollIntoView();
  };
}

// Use the same session snapshot as Canvas, without mounting the graph.
let requestVersion = 0;
async function updateRequests(query) {
  const version = ++requestVersion;
  const panel = document.getElementById("request-index");
  panel.hidden = true;
  if (activeView !== "stats") return;
  let snapshot = canvasSnapshot;
  if (typeof snapshot === "string") {
    try {
      canvasLoading ??= unpackCanvas(snapshot);
      snapshot = await canvasLoading;
    } catch { return; }
    if (version !== requestVersion) return;
  }
  const start = new Date(snapshot.generated_at);
  start.setHours(0,0,0,0);
  start.setDate(start.getDate() - ({day:0, week:6, month:29}[activeWindow] ?? 0));
  const sessions = snapshot.sessions.filter(s =>
    s.request_times?.length && (activeScope === "overview" || s.source === activeScope) &&
    (activeWindow === "all" || Date.parse(s.created_at) >= start.getTime()));
  if (!sessions.length) return;
  panel.hidden = false;
  const body = panel.querySelector("tbody");
  const more = panel.querySelector("button");
  function* matches() {
    for (const s of sessions) {
      for (let i = s.request_times.length - 1; i >= 0; i--) {
        const stamp = s.request_times[i];
        const cells = ["#" + (i+1), stamp === null ? "Unknown" : new Date(stamp*1000).toLocaleString(),
          s.project_name, s.source_label, s.model || "Unknown", s.id];
        if (!query || cells.join(" ").toLowerCase().includes(query)) yield cells;
      }
    }
  }
  const rows = matches();
  function append() {
    for (let n = 0; n < 50; n++) {
      const {value,done} = rows.next();
      if (done) {
        more.hidden = true;
        if (!body.rows.length) body.insertRow().insertCell().textContent = "No matching requests";
        break;
      }
      const row = body.insertRow();
      for (const cell of value) row.insertCell().textContent = cell;
    }
  }
  body.replaceChildren();
  more.hidden = false;
  more.onclick = append;
  panel.ontoggle = () => { if (panel.open && !body.rows.length) append(); };
  if (panel.open) append();
}
