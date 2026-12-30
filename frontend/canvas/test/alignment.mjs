import assert from "node:assert/strict";

export async function checkIcon(page, name) {
  const button = page.getByRole("button", {name, exact:true});
  await button.waitFor();
  const {width, height, x, y} = await button.evaluate(el => {
    const box = el.getBoundingClientRect();
    const glyph = el.querySelector("svg").getBoundingClientRect();
    return {
      width: box.width, height: box.height,
      x: glyph.x + glyph.width / 2 - box.x - box.width / 2,
      y: glyph.y + glyph.height / 2 - box.y - box.height / 2,
    };
  });
  assert(Math.abs(width - height) < 1, name + " should be square: " + width + " × " + height);
  assert(Math.abs(x) < 1 && Math.abs(y) < 1, name + " offset: " + [x,y]);
}
