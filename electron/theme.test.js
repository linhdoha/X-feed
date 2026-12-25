const test = require("node:test");
const assert = require("node:assert/strict");
const initializeTheme = require("./theme");

function setup(saved = null, isLight = false, failSave = false) {
  const element = { dataset: {} };
  const select = { value: "", addEventListener(_name, fn) { this.change = fn; } };
  const media = { matches: isLight, addEventListener(_name, fn) { this.change = fn; } };
  const values = new Map(saved ? [["cliprelay-theme", saved]] : []);
  const errors = [];
  const storage = {
    getItem: (key) => values.get(key),
    setItem: (key, value) => {
      if (failSave) throw new Error("storage unavailable");
      values.set(key, value);
    },
  };
  initializeTheme({ element, select, media, storage, reportError: (message) => errors.push(message) });
  return { element, select, media, values, errors };
}

test("saved theme is applied and changing it persists", () => {
  const ui = setup("slate");
  assert.equal(ui.element.dataset.theme, "slate");
  ui.select.value = "light";
  ui.select.change();
  assert.equal(ui.element.dataset.theme, "light");
  assert.equal(ui.values.get("cliprelay-theme"), "light");
});

test("system theme follows OS changes and rejects invalid stored values", () => {
  const ui = setup("system", false);
  assert.equal(ui.element.dataset.theme, "dark");
  ui.media.matches = true;
  ui.media.change();
  assert.equal(ui.element.dataset.theme, "light");
  assert.equal(setup("unknown").element.dataset.theme, "dark");
});

test("a failed theme save is reported instead of silently ignored", () => {
  const ui = setup(null, false, true);
  ui.select.value = "slate";
  ui.select.change();
  assert.equal(ui.element.dataset.theme, "slate");
  assert.match(ui.errors[0], /Không lưu được/);
});
