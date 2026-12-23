const liveMount = document.querySelector("[data-canvas-mount][data-live]");
const preferences = JSON.parse(liveMount?.dataset.preferences || "{}");
try {
  for (const [key,value] of Object.entries(preferences)) localStorage.setItem(key,value);
  if (preferences["codex-stats-theme"]) document.documentElement.dataset.theme = preferences["codex-stats-theme"];
} catch {}
let pendingSave = Promise.resolve();
window.savePreference = (key, value) => {
  localStorage.setItem(key,value);
  if (!liveMount || preferences[key] === value) return;
  preferences[key] = value;
  pendingSave = pendingSave.then(async () => {
    const result = await fetch("preferences", {method:"PUT",headers:{"X-Canvas":"preferences"},
      body:JSON.stringify(preferences),keepalive:true});
    if (!result.ok) throw Error();
  }).catch(()=>setFeedback("Preferences saved in this browser only."));
};
