const showInsights = (() => {
  const theme = document.querySelector("[data-theme-switch]");
  const root = document.documentElement;
  const dark = () => root.dataset.theme === "dark";
  theme.setAttribute("aria-pressed", String(dark()));
  theme.addEventListener("click", () => {
    root.dataset.theme = dark() ? "light" : "dark";
    theme.setAttribute("aria-pressed", String(dark()));
    try { window.savePreference("codex-stats-theme", root.dataset.theme); } catch {}
  });

  const number = new Intl.NumberFormat("en-US");
  const usd = new Intl.NumberFormat("en-US", {style:"currency", currency:"USD"});
  function element(tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  }

  function buildCalendar(panel) {
    const activity = JSON.parse(panel.dataset.activity);
    const grid = panel.querySelector(".year-grid");
    const output = panel.querySelector("output");
    const end = Date.parse(panel.dataset.today);
    const cells = [];
    let streak = 0, longest = 0, column = 0;
    // Date keys already represent local days. Walk them in UTC to avoid DST gaps.
    for (let i = 0; i < 365; i++) {
      const date = new Date(end - (364-i)*86400000);
      const [count,tokens] = activity[date.toISOString().slice(0,10)] || [0,0];
      const weekday = (date.getUTCDay()+6)%7;
      if (!i || !weekday) column++;
      if (date.getUTCDate() === 1 && column <= 51) {
        const month = element("span", date.toLocaleDateString("en-US", {timeZone:"UTC",month:"short"}));
        month.style.gridArea = "1 / " + column;
        grid.append(month);
      }
      streak = count ? streak+1 : 0;
      longest = Math.max(longest,streak);
      const label = date.toLocaleDateString("en-US", {timeZone:"UTC",dateStyle:"medium"});
      const cell = element("button","");
      cell.type = "button";
      cell.tabIndex = -1;
      cell.style.gridArea = `${weekday+2} / ${column}`;
      cell.dataset.level = Math.min(4, Math.ceil(Math.log2(count+1)));
      cell.setAttribute("aria-label", `${label} · ${number.format(count)} session${count === 1 ? "" : "s"} · ${number.format(tokens)} tokens`);
      function inspect() { output.textContent = cell.getAttribute("aria-label"); }
      function select() {
        grid.querySelector('[tabindex="0"]')?.setAttribute("tabindex","-1");
        cell.tabIndex = 0;
        inspect();
      }
      cell.addEventListener("focus",select);
      cell.addEventListener("click",select);
      cell.addEventListener("mouseenter",inspect);
      cell.addEventListener("keydown",event => {
        const step = {ArrowLeft:-7,ArrowRight:7,ArrowUp:-1,ArrowDown:1,Home:-i,End:364-i}[event.key];
        if (step === undefined) return;
        event.preventDefault();
        cells[i+step]?.focus();
      });
      grid.append(cell);
      cells.push(cell);
    }
    grid.addEventListener("mouseleave", () => {
      output.textContent = grid.querySelector('[tabindex="0"]').getAttribute("aria-label");
    });
    cells.at(-1).click();
    const viewport = panel.querySelector(".year-scroll");
    const resize = new ResizeObserver(() => {
      if (viewport.clientWidth && !grid.contains(document.activeElement)) viewport.scrollLeft = grid.scrollWidth;
    });
    resize.observe(viewport);
    for (const [value,label] of [[Object.keys(activity).length,"Active days"],[streak,"Current streak"],[longest,"Best streak"]]) {
      const stat = element("span",label);
      stat.prepend(element("strong",value));
      panel.querySelector(".streaks").append(stat);
    }
  }

  function buildBudget(panel) {
    const input = panel.querySelector("input");
    const track = panel.querySelector(".budget-track");
    const output = panel.querySelector("output");
    const estimate = Number(panel.dataset.estimate);
    const spent = Number(panel.dataset.spent);
    const scope = panel.closest("[data-personal]").dataset.personal;
    const links = [];
    for (const section of document.querySelectorAll(".window")) {
      if (section.dataset.scope !== scope) continue;
      const link = element("button","");
      link.className = "forecast-link";
      link.onclick = () => {
        panel.scrollIntoView({block:"center"});
        input.focus({preventScroll:true});
      };
      section.querySelector(".readouts")?.after(link);
      links.push(link);
    }
    function update() {
      const limit = input.valueAsNumber;
      track.hidden = !(limit > 0 && input.validity.valid);
      panel.classList.toggle("warning",!track.hidden && estimate > limit);
      for (const link of links) {
        link.hidden = track.hidden || estimate <= limit;
        if (!link.hidden) link.textContent = "Monthly forecast · " + usd.format(estimate-limit) + " over budget ↘";
      }
      if (track.hidden) {
        output.textContent = input.validity.valid ? "" : "Enter a positive dollar amount in cents or dollars.";
        return;
      }
      track.firstElementChild.style.width = Math.min(100,spent/limit*100)+"%";
      output.textContent = spent > limit ? `Already ${usd.format(spent-limit)} over budget`
        : estimate > limit ? `Projected ${usd.format(estimate-limit)} over budget`
        : `${usd.format(limit-estimate)} left at month end`;
    }
    input.addEventListener("input",update);
    update();
  }

  function buildComparison(panel) {
    const rows = JSON.parse(panel.dataset.compare);
    const selects = [...panel.querySelectorAll("select")];
    const values = panel.querySelector(".compare-values");
    function draw() {
      const pair = selects.map(select => rows[select.selectedIndex]);
      values.replaceChildren();
      for (const [label,key] of [
        ["Estimated cost","cost"],["Tokens","tokens"],["Requests","requests"],["Sessions","sessions"],
        ["Editing sessions","editing"],["Files touched","files"],["Lines changed","lines"],["Cost / 1k lines","per_thousand"]
      ]) {
        const row = element("div","");
        row.className = "pair";
        row.append(element("span",label));
        const max = Math.max(...pair.map(project => project[key]),0);
        for (const project of pair) {
          const value = project[key];
          const formatter = ["cost","per_thousand"].includes(key) ? usd : number;
          const item = element("div",value == null ? "—" : formatter.format(value));
          item.style.setProperty("--width",(max ? value/max*100 : 0)+"%");
          row.append(item);
        }
        values.append(row);
      }
      if (pair.some(p => p.partial)) values.append(element("p","Some agents in this comparison do not report edits. Edit counts are partial."));
    }
    let previous = [0,1];
    selects.forEach((select,index) => {
      rows.forEach((row,i) => select.add(new Option(row.name,i,i===index,i===index)));
      select.addEventListener("change", () => {
        const other = selects[1-index];
        if (other.selectedIndex === select.selectedIndex) other.selectedIndex = previous[index];
        previous = selects.map(item => item.selectedIndex);
        draw();
      });
    });
    draw();
  }

  return function () {
    if (activeView !== "summary") return;
    for (const group of document.querySelectorAll("[data-personal]")) {
      group.hidden = group.dataset.personal !== activeScope;
      if (group.hidden || group.dataset.ready) continue;
      buildCalendar(group.querySelector(".calendar"));
      const budget = group.querySelector(".forecast");
      if (budget) buildBudget(budget);
      group.dataset.ready = "true";
    }
    const comparison = activeSection()?.querySelector("[data-compare]");
    if (comparison && !comparison.querySelector("option")) buildComparison(comparison);
  };
})();
