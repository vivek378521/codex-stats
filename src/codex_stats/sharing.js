// Render card previews only while the share dialog is open.
(() => {
  const preview = exportMenu.querySelector("img");
  let revision = 0;
  async function show(key) {
    const current = ++revision;
    const raw = dashboardAssets[activeSectionId()]?.[key];
    if (!raw) return;
    try {
      const svg = await inflateAsset(raw);
      if (current !== revision || !exportMenu.open) return;
      preview.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
      preview.hidden = false;
    } catch {
      preview.hidden = true;
    }
  }
  document.querySelector('[data-action="toggle-export"]').onclick = () => {
    preview.hidden = true;
    exportMenu.showModal();
    exportMenu.scrollTop = 0;
    show("summary-card");
  };
  for (const item of exportMenu.querySelectorAll("[data-jpg]")) {
    const update = () => show(item.dataset.jpg);
    item.onfocus = update;
    item.onmouseenter = update;
  }
  exportMenu.addEventListener("click", event => {
    if (event.target.closest("button") || event.target === exportMenu) exportMenu.close();
  }, true);
})();
