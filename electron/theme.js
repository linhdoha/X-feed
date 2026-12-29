(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.ClipRelayTheme = factory();
})(globalThis, function () {
  const choices = new Set(["system", "dark", "light", "slate", "aurora", "rose", "forest", "signal"]);
  return function initializeTheme({ element, inputs, media, storage, reportError }) {
    let selected = "dark";
    try {
      const saved = storage.getItem("cliprelay-theme");
      if (choices.has(saved)) selected = saved;
    } catch {
      reportError("Không đọc được lựa chọn giao diện đã lưu.");
    }
    function apply() {
      element.dataset.theme = selected === "system" ? (media.matches ? "light" : "dark") : selected;
      for (const input of inputs) input.checked = input.value === selected;
    }
    apply();
    for (const input of inputs) {
      input.addEventListener("change", () => {
        if (!input.checked || !choices.has(input.value)) return;
        selected = input.value;
        apply();
        try {
          storage.setItem("cliprelay-theme", selected);
          reportError("");
        } catch {
          reportError("Không lưu được lựa chọn giao diện.");
        }
      });
    }
    media.addEventListener("change", () => { if (selected === "system") apply(); });
  };
});
