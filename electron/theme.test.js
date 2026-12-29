const test = require("node:test");
const assert = require("node:assert/strict");
const initializeTheme = require("./theme");

function setup(saved = null, isLight = false, failSave = false) {
  const element = { dataset: {} };
  const inputs = ["system", "dark", "light", "slate", "aurora", "rose", "forest", "signal"].map((value) => ({
    value, checked: false, addEventListener(_name, fn) { this.change = fn; },
  }));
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
  initializeTheme({ element, inputs, media, storage, reportError: (message) => errors.push(message) });
  return { element, inputs, media, values, errors };
}

test("saved theme is applied and changing it persists", () => {
  const ui = setup("slate");
  assert.equal(ui.element.dataset.theme, "slate");
  assert.equal(ui.inputs.find((input) => input.value === "slate").checked, true);
  const light = ui.inputs.find((input) => input.value === "light");
  light.checked = true;
  light.change();
  assert.equal(ui.element.dataset.theme, "light");
  assert.deepEqual(ui.inputs.filter((input) => input.checked).map((input) => input.value), ["light"]);
  assert.equal(ui.values.get("cliprelay-theme"), "light");
});

test("additional themes can be loaded and persisted", () => {
  for (const theme of ["aurora", "rose", "forest"]) {
    const ui = setup(theme);
    assert.equal(ui.element.dataset.theme, theme);
    assert.equal(ui.inputs.find((input) => input.value === theme).checked, true);

    const nextTheme = ui.inputs.find((input) => input.value !== theme && input.value !== "system");
    nextTheme.checked = true;
    nextTheme.change();
    assert.equal(ui.element.dataset.theme, nextTheme.value);
    assert.equal(ui.values.get("cliprelay-theme"), nextTheme.value);
  }
});

test("signal theme can be selected and restored", () => {
  const ui = setup("dark");
  const signal = ui.inputs.find((input) => input.value === "signal");
  signal.checked = true;
  signal.change();
  assert.equal(ui.element.dataset.theme, "signal");
  assert.equal(ui.values.get("cliprelay-theme"), "signal");
  assert.equal(setup(ui.values.get("cliprelay-theme")).element.dataset.theme, "signal");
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
  const slate = ui.inputs.find((input) => input.value === "slate");
  slate.checked = true;
  slate.change();
  assert.equal(ui.element.dataset.theme, "slate");
  assert.match(ui.errors[0], /Could not save/);
});
