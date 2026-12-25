(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.ClipRelayTheme = factory();
})(globalThis, function () {
  const choices = new Set(["system", "dark", "light", "slate"]);
  return function initializeTheme({ element, select, media, storage, reportError }) {
    let selected = "dark";
    try {
      const saved = storage.getItem("cliprelay-theme");
      if (choices.has(saved)) selected = saved;
    } catch {
      reportError("Không đọc được lựa chọn giao diện đã lưu.");
    }
    function apply() {
      element.dataset.theme = selected === "system" ? (media.matches ? "light" : "dark") : selected;
      select.value = selected;
    }
    apply();
    select.addEventListener("change", () => {
      if (!choices.has(select.value)) return;
      selected = select.value;
      apply();
      try {
        storage.setItem("cliprelay-theme", selected);
        reportError("");
      } catch {
        reportError("Không lưu được lựa chọn giao diện.");
      }
    });
    media.addEventListener("change", () => { if (selected === "system") apply(); });
  };
});
