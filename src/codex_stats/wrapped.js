// Keep the exported canvas untouched while the count settles into its final position.
let wrappedFrame = 0;
let wrappedScene;
let wrappedFade;
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
const wrappedOverlay = wrappedDialog.querySelector(".wrapped-motion");

function stopWrappedMotion() {
  cancelAnimationFrame(wrappedFrame);
  if (wrappedFade) {
    wrappedFade.onfinish = null;
    wrappedFade.cancel();
    wrappedFade = null;
  }
  wrappedOverlay.hidden = true;
}

// Fade the previous design over the newly rendered one, including rapid switches.
function switchWrappedPoster(update) {
  const ctx = wrappedOverlay.getContext("2d");
  const fade = ctx && !reducedMotion.matches && wrappedOverlay.animate;
  if (fade && wrappedOverlay.hidden) {
    ctx.drawImage(wrappedDialog.querySelector(".wrapped-poster"), 0, 0);
  }
  stopWrappedMotion();
  update();
  if (!fade) return;
  wrappedOverlay.hidden = false;
  wrappedFade = wrappedOverlay.animate([{opacity: 1}, {opacity: 0}], {duration: 260, easing: "ease-out"});
  wrappedFade.onfinish = () => { wrappedOverlay.hidden = true; };
}

function animateWrappedPoster(replay) {
  stopWrappedMotion();
  if (reducedMotion.matches || !wrappedScene) return;
  const { art, ink, accent, paper, total, x, y, font } = wrappedScene;
  const ctx = wrappedOverlay.getContext("2d");
  if (!ctx) return;
  // Count in the final unit so boundaries like 999K to 1M don't reflow the digits.
  const suffix = wrappedCompact.formatToParts(wrappedData.totalTokens).find(part => part.type === "compact")?.value || "";
  const target = Number(total.replace(suffix, "").replaceAll(",", ""));
  const precision = total.includes(".") ? 1 : 0;
  const digits = suffix && target < 10 ? 2 : suffix && target < 50 ? 1 : precision;
  const glow = ctx.createRadialGradient(600, 370, 0, 600, 370, 570);
  glow.addColorStop(0, accent + "22");
  glow.addColorStop(1, accent + "00");
  const caption = wrappedData.demo ? "FICTIONAL TOKENS / ALL TIME" : "ALL-TIME TOKENS";
  const smooth = value => {
    const t = Math.max(0, Math.min(1, value));
    return t * t * (3 - 2 * t);
  };
  const start = performance.now();
  const countMs = replay ? 900 : 1250;
  const easeOut = t => 1 - (1 - t) ** 2;
  const startDelay = replay ? 100 : 240;
  wrappedOverlay.hidden = false;
  if (replay && wrappedOverlay.animate) {
    wrappedFade = wrappedOverlay.animate([{opacity: 0}, {opacity: 1}], {duration: 200});
  }
  function draw(now) {
    const elapsed = Math.max(0, now - start - startDelay);
    const progress = Math.min(1, elapsed / countMs);
    const landing = elapsed - countMs - 180;
    const move = smooth(landing / 600);
    const reveal = smooth((landing - 420) / 400);
    if (reveal === 1 || reducedMotion.matches) {
      stopWrappedMotion();
      return;
    }
    // Delay the captions until the moving number has cleared their position.
    ctx.fillStyle = ink;
    ctx.fillRect(0, 0, 1200, 720);
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, 1200, 720);
    if (reveal > 0) {
      ctx.globalAlpha = reveal;
      ctx.drawImage(art, 0, 0);
    }
    ctx.globalAlpha = 1 - smooth(move * 3);
    ctx.font = "700 30px Menlo, Consolas, monospace";
    ctx.fillStyle = accent;
    ctx.textAlign = "center";
    ctx.fillText(caption, 600, 488);
    ctx.globalAlpha = 1;
    ctx.textAlign = "left";
    ctx.font = font;
    ctx.fillStyle = paper;
    const current = target * easeOut(progress);
    const value = current.toFixed(digits);
    const settled = progress === 1 && digits > precision ? smooth((elapsed - countMs) / 180) : 0;
    if (digits > precision && settled < 1) {
      // Retract temporary decimal places without snapping the unit sideways.
      const split = value.length - (digits - precision) - (precision ? 0 : 1);
      const main = value.slice(0, split);
      const tail = value.slice(split);
      const extra = ctx.measureText(tail).width * (1 - settled);
      const left = 600 - (ctx.measureText(main + suffix).width + extra) / 2;
      const decimal = left + ctx.measureText(main).width;
      ctx.fillText(main, left, 403);
      ctx.globalAlpha = 1 - settled;
      if (extra > 0) ctx.fillText(tail, decimal, 403, extra);
      ctx.globalAlpha = 1;
      ctx.fillText(suffix, decimal + extra, 403);
    } else {
      const text = progress === 1 ? total : value + suffix;
      const width = ctx.measureText(text).width;
      ctx.fillText(text, (600 - width / 2) * (1 - move) + x * move, 403 + (y - 403) * move);
    }
    wrappedFrame = requestAnimationFrame(draw);
  }
  draw(start);
}

function renderWrappedCard() {
  return new Promise((resolve) => {
    const canvas = wrappedDialog.querySelector(".wrapped-poster");
    const context = canvas.getContext("2d");
    if (!context) return resolve(null);
    const [ink, accent, cool, mid, warm] = palettes[paletteIndex];
    const paper = "#fff9ef";
    const mono = 'Menlo, Consolas, monospace';
    function box(x, y, w, h, color, radius = 0) {
      context.fillStyle = color;
      wrappedRoundRect(context, x, y, w, h, radius);
      context.fill();
    }
    function label(value, x, y, width, size, color = paper, weight = 700, family = wrappedFont) {
      context.fillStyle = color;
      context.fillText(fitWrappedText(context, value, width, size, weight, family), x, y);
    }
    // Each row of a glyph is a five-bit mask, top to bottom.
    function pixelTitle(x, y, width, color) {
      const letters = {
        A:[14,17,17,31,17,17,17], B:[30,17,17,30,17,17,30], C:[15,16,16,16,16,16,15],
        D:[30,17,17,17,17,17,30], E:[31,16,16,30,16,16,31], F:[31,16,16,30,16,16,16],
        G:[15,16,16,23,17,17,15], H:[17,17,17,31,17,17,17], I:[31,4,4,4,4,4,31],
        J:[7,2,2,2,2,18,12], K:[17,18,20,24,20,18,17], L:[16,16,16,16,16,16,31],
        M:[17,27,21,21,17,17,17], N:[17,25,21,19,17,17,17], O:[14,17,17,17,17,17,14],
        P:[30,17,17,30,16,16,16], Q:[14,17,17,17,21,18,13], R:[30,17,17,30,20,18,17],
        S:[15,16,16,14,1,1,30], T:[31,4,4,4,4,4,4], U:[17,17,17,17,17,17,14],
        V:[17,17,17,17,17,10,4], W:[17,17,17,21,21,21,10], X:[17,17,10,4,10,17,17],
        Y:[17,17,10,4,4,4,4], Z:[31,1,2,4,8,16,31]
      };
      const text = style.toUpperCase();
      const scale = Math.min(5, width / (6 * text.length - 1));
      const start = x - (6 * text.length - 1) * scale / 2;
      context.fillStyle = color;
      [...text].forEach((letter, i) => letters[letter]?.forEach((bits, row) => {
        for (let col = 0; col < 5; col++) {
          if (bits & (16 >> col)) {
            const left = start + (6 * i + col) * scale;
            context.fillRect(Math.round(left), y + row * 5, Math.round(left + scale) - Math.round(left), 5);
          }
        }
      }));
    }

    function header() {
      label(">_ codex-stats", 46, 63, 300, 31, accent, 800, mono);
      box(334, 29, 259, 45, cool + "25", 8);
      label("WRAPPED / " + wrappedData.generatedAt.slice(0, 4), 350, 60, 232, 25, paper, 700, mono);
    }

    function mark(name, x, y, size, color) {
      const icon = wrappedIcons[name];
      if (!icon) return;
      context.save();
      context.translate(x, y);
      context.scale(size / 24, size / 24);
      context.fillStyle = color;
      context.fill(new Path2D(icon), "evenodd");
      context.restore();
    }

    const total = wrappedCompact.format(wrappedData.totalTokens);
    const style = posterTitle;
    const hours = wrappedData.hourlyTokens;
    const high = Math.max(...hours);
    const peak = hours.indexOf(high);
    const peakLabel = (peak % 12 || 12) + (peak < 12 ? " AM" : " PM");
    const streak = wrappedData.longestStreakDays;
    const stats = [
      ["MODEL MIX", families.slice(0, 3).map(f => f.name + " " + tokenShare(f)).join(", ") || "—"],
      ["REQUESTS", wrappedNumber.format(wrappedData.requests)],
      ["BEST STREAK", streak ? streak + (streak === 1 ? " day" : " days") : "—"]
    ];
    box(0, 0, 1200, canvas.height, ink);
    const periods = ["midnight to 6 AM", "6 AM to noon", "noon to 6 PM", "6 PM to midnight"];
    const byPeriod = periods.map((_, i) =>
      hours.slice(i * 6, i * 6 + 6).reduce((sum, count) => sum + count, 0)
    );
    const measured = byPeriod.reduce((sum, count) => sum + count, 0);
    const busiest = byPeriod.indexOf(Math.max(...byPeriod));
    const insight = measured
      ? Math.round(100 * byPeriod[busiest] / measured) + "% of tokens from " + periods[busiest]
      : wrappedNumber.format(wrappedData.totalTokens) + " tokens";
    let totalPosition;
    function drawSkyline() {
      const sky = context.createLinearGradient(0, 0, 0, 490);
      sky.addColorStop(0, ink);
      sky.addColorStop(.45, ink);
      sky.addColorStop(.86, mid);
      sky.addColorStop(1, warm);
      box(0, 0, 1200, 490, sky);
      // Repeatable pixel details so the preview and each export agree.
      const noise = n => Math.abs(Math.sin(n * 78.233) * 43758.5453) % 1;
      for (let i = 1; i <= 110; i++) {
        const x = 615 + Math.floor(noise(i) * 585);
        const y = Math.floor(noise(i + 180) * 301);
        if (y >= 210 && y <= 270) continue;
        box(x, y, 3, 3, paper + "88");
        if (i % 9 === 0) {
          box(x - 6, y, 15, 3, cool);
          box(x, y - 6, 3, 15, cool);
        }
      }
      for (const [x, y] of [[662, 147], [1054, 93]]) {
        for (let n = 0; n < 14; n++) {
          context.globalAlpha = 1 - n / 14;
          box(x + n * 6, y - n * 3, 6, 3, cool);
        }
        context.globalAlpha = 1;
        box(x - 5, y, 12, 4, paper);
        box(x - 1, y - 4, 4, 12, paper);
      }
      // The terminal character carries the coding personality.
      const sprite = [
        "          aa          ",
        "          aa          ",
        "          cc          ",
        "    wwwwwwwwwwwwww    ",
        "   wwwwwwwwwwwwwwwc   ",
        "  wwwccccccccccccccc  ",
        "  wwciiiiiiiiiiiiiic  ",
        "  wciiiiiiiiiiiiiiic  ",
        " mmciiiaiiiiiiiiiiicm ",
        " mmciiiiaiiiiiiiiiicm ",
        " mmciiiiiaiiiiiiiiicm ",
        " mmciiiiaiiiiiiiiiicm ",
        " mmciiiaiiiaaaaaiiicm ",
        "  wciiiiiiiiiiiiiiic  ",
        "  wcciiiiiiiiiiiiicc  ",
        "   cccccccccccccccc   ",
        "    mmmmmmmmmmmmmm    ",
        "      cc      cc      ",
        "     ccc      ccc     "
      ];
      // The Regular keeps the classic terminal prompt.
      const faces = {
        "The Explorer": ["  a     a  ", " a a   a a ", "a   a a   a", "           ", "   a   a   ", "    aaa    "],
        "The Deep Diver": [" aaa   aaa ", "a   a a   a", "a a aaa a a", "a   a a   a", " aaa   aaa ", "     a     "],
        "The Conductor": ["    a      ", "    a   a  ", "a   a a a  ", "a a a a a a", "a a a a a a", "a a a a a a"],
        "The Archivist": [" aaa   aaa ", " a       a ", " a   a   a ", " a   a   a ", " a       a ", " aaa   aaa "],
        "The Trail Scout": [" a       a ", " a       a ", " a       a ", "           ", "   a   a   ", "    aaa    "]
      };
      faces[personalityName]?.forEach((line, i) => {
        sprite[i + 8] = " mmcii" + line.replaceAll(" ", "i") + "iicm ";
      });
      // Hat, visor, headphones, lamp, or scarf for the terminal sprite.
      const accessories = {
        "The Regular": [5, 0, ["   mmmmmmm", "  mwwmmmmmm", " mmmmmmmmmmm", "aaaaaaaammmm"]],
        "The Explorer": [2, 0, ["     wwwwwww", "    wwwwwwwww", "    mmmmmmmmm", "wwwwwwwwwwwwwwwww"]],
        "The Conductor": [0, 2, ["    aaaaaaaaaaaaa", "   aa           aa", "  aa             aa", " aa               aa", " aa               aa", "aaa               aaa", "ama               ama", "ama               ama", "ama               ama", "aaa               aaa"]],
        "The Deep Diver": [7, 1, ["  www  ", " waiaw ", " waiaw ", "  www  "]],
        "The Archivist": [4, 15, ["mmmmmmmmmmmmm", "ccmmmmmmmmmmm", "         mm", "         mw"]],
        "The Trail Scout": [7, 0, ["   aa", "  aaaa", " aa  aa", "aaaaaaaa"]]
      };
      const pixels = {a:accent, c:cool, w:paper, i:ink, m:mid};
      sprite.forEach((row, y) => [...row].forEach((key, x) => {
        if (pixels[key]) box(808 + x * 10, 24 + y * 10, 10, 10, pixels[key]);
      }));
      const [dx, dy, accessory] = accessories[personalityName] || [0, 0, []];
      accessory.forEach((line, row) => [...line].forEach((key, col) => {
        if (pixels[key]) box(808 + (dx + col) * 10, 24 + (dy + row) * 10, 10, 10, pixels[key]);
      }));
      pixelTitle(909, 223, 542, paper);
      header();
      context.font = "900 166px " + wrappedFont;
      const size = Math.min(166, 165 * 570 / context.measureText(total).width);
      totalPosition = { x: 34, y: 213, font: "900 " + size + "px " + wrappedFont };
      label(wrappedData.demo ? "FICTIONAL TOKENS / ALL TIME" : "TOKENS / ALL TIME", 48, 258, 565, 28, accent, 700, mono);

      // Each tower represents one hour, from midnight through 11 PM.
      for (let i = 0; i < 70; i++) {
        const height = Math.round(88 * noise(i + 1));
        box(i * 18, 490 - height, 19, height, ink + "44");
      }
      hours.forEach((tokens, i) => {
        const x = 50 + i * 46;
        const height = tokens ? Math.max(6, Math.round(145 * tokens / high)) : 0;
        const y = 490 - height;
        const color = !tokens ? cool : i === peak ? accent : i < 6 || i >= 18 ? cool : warm;
        if (height > 38 && height < 116 && i % 3 === 1) {
          box(x + 6, y - 13, 21, 10, ink);
          box(x + 13, y - 28, 3, 17, ink);
          box(x + 12, y - 30, 5, 5, paper);
        }
        box(x, y, 42, height, ink);
        box(x, y, 42, height, color + "38");
        box(x + 32, y, 10, height, ink + "99");
        box(x, y - 5, 42, 5, color);
        context.save();
        context.shadowBlur = 8;
        context.shadowColor = color;
        for (let row = 0; row * 11 + 10 < height; row++) {
          for (let col = 0; col < 3; col++) {
            const on = noise(i * 77 + row * 3 + col) > .32 || i === peak;
            box(x + 4 + col * 9, y + 5 + row * 11, 6, 5, on ? color : ink);
          }
        }
        context.restore();
        for (let r = 0; r < Math.min(5, height / 20); r++) {
          box(x + Math.round(noise(i + r) * 12), 491 + r * 3, 30 - 4 * r, 2, color + "55");
        }
        if (high && i === peak) {
          const center = Math.max(146, Math.min(1054, x + 21));
          box(x + 19, y - 23, 4, 18, accent);
          box(center - 106, y - 65, 212, 44, accent, 8);
          context.textAlign = "center";
          label(peakLabel + " PEAK", center, y - 34, 200, 26, ink, 800, mono);
          context.textAlign = "left";
        }
        if (i % 6 === 0) label(["12 AM", "6 AM", "12 PM", "6 PM"][i / 6], x, 534, 150, 24, paper, 600, mono);
      });
      label("TOKENS / HOUR", 961, 534, 211, 23, cool, 600, mono);
    }

    function drawClock() {
      // A 24-hour clock. Each ray starts at the same radius, with length
      // proportional to tokens. Midnight is at the top.
      context.save();
      context.translate(906, 265);
      const glow = context.createRadialGradient(0, 0, 65, 0, 0, 314);
      glow.addColorStop(0, mid + "57");
      glow.addColorStop(1, mid + "00");
      box(-314, -314, 628, 628, glow);
      context.textAlign = "center";
      const turn = Math.PI * 2;
      const spectrum = context.createLinearGradient(0, -224, 0, 224);
      spectrum.addColorStop(0, cool);
      spectrum.addColorStop(.52, mid);
      spectrum.addColorStop(1, warm);
      for (let i = 0; i < 96; i++) {
        context.save();
        context.rotate(i * turn / 96);
        box(-1, -226, 2, i % 4 ? 5 : 11, paper + (i % 4 ? "42" : "99"));
        context.restore();
      }
      hours.forEach((tokens, i) => {
        const angle = turn * i / 24 - Math.PI / 2;
        const end = 106 + (high ? 100 * tokens / high : 0);
        context.beginPath();
        context.arc(0, 0, end, angle - .114, angle + .114);
        context.arc(0, 0, 98, angle + .114, angle - .114, true);
        context.closePath();
        context.fillStyle = !tokens ? paper + "40" : i === peak ? accent : spectrum;
        context.fill();
        if (!(i % 6)) {
          label(String(i).padStart(2, "0"), 247 * Math.cos(angle), 247 * Math.sin(angle) + 8, 60, 24, paper, 600, mono);
        }
      });
      label(high ? peakLabel : "—", 0, 3, 162, 45, accent, 900);
      label(high ? "PEAK HOUR" : "NO DATA", 0, 40, 160, 22, paper, 700, mono);
      context.restore();

      header();
      pixelTitle(330, 119, 574, cool);
      context.font = "900 178px " + wrappedFont;
      const size = Math.min(178, 177 * 584 / context.measureText(total).width);
      totalPosition = { x: 36, y: 337, font: "900 " + size + "px " + wrappedFont };
      label(wrappedData.demo ? "FICTIONAL TOKENS / ALL TIME" : "TOKENS / ALL TIME", 50, 391, 570, 28, accent, 700, mono);
      label(insight, 49, 483, 590, 31, paper, 600);
    }

    if (layoutIndex === 0 && high) drawSkyline();
    else drawClock();
    const footer = context.createLinearGradient(0, 548, 0, 720);
    footer.addColorStop(0, cool + "14");
    footer.addColorStop(1, cool + "04");
    box(0, 548, 1200, 172, footer);
    box(44, 547, 1112, 2, cool + "50");
    stats.forEach(([title, value], i) => {
      const x = [46, 610, 900][i];
      const width = i === 0 ? 493 : 246;
      if (i) box(x - 36, 583, 2, 102, cool + "60");
      label(title, x, 599, width, 23, cool, 700, mono);
      if (i === 0 && families.length) {
        const [first, ...rest] = families.slice(0, 3);
        const top = first.name + " " + tokenShare(first);
        const offset = wrappedIcons[first.name] ? 58 : 0;
        const baseline = rest.length ? 648 : 668;
        mark(first.name, x, baseline - 37, 43, paper);
        context.font = "800 44px " + wrappedFont;
        const size = Math.min(44, 43 * (width - offset) / context.measureText(top).width);
        label(top, x + offset, baseline, width - offset, size, paper, 800);
        if (rest.length) {
          context.font = "600 25px " + wrappedFont;
          const rows = rest.map(f => f.name + " " + tokenShare(f));
          const length = rows.reduce((sum, text) => sum + context.measureText(text).width, 0);
          const fontSize = Math.min(25, 24 * (width - 90) / length);
          let left = x;
          rest.forEach((f, index) => {
            if (wrappedIcons[f.name]) {
              mark(f.name, left, 668, 24, index ? cool : warm);
              left += 31;
            }
            label(rows[index], left, 688, width, fontSize, paper, 600);
            left += context.measureText(rows[index]).width + 26;
          });
        }
        return;
      }
      context.font = "800 55px " + wrappedFont;
      const size = Math.min(55, 54 * width / context.measureText(value).width);
      label(value, x, 668, width, Math.max(26, size), i === 2 ? accent : paper, 800);
    });
    const art = document.createElement("canvas");
    art.width = canvas.width;
    art.height = canvas.height;
    art.getContext("2d").drawImage(canvas, 0, 0);
    wrappedScene = { art, ink, accent, paper, total, ...totalPosition };
    context.font = totalPosition.font;
    context.fillStyle = paper;
    context.fillText(total, totalPosition.x, totalPosition.y);
    canvas.setAttribute("aria-label", wrappedNumber.format(wrappedData.totalTokens) + " all-time tokens. " + posterTitle + ". " +
      stats.map(pair => pair.join(" ")).join(", ") +
      (high ? ". Peak token use at " + peakLabel : "") + (layoutIndex === 1 ? ". " + insight : ""));
    canvas.hidden = false;
    canvas.toBlob((blob) => resolve(blob), "image/png");
  });
}
