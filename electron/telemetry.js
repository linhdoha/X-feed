(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.VeyraTelemetry = factory();
})(globalThis, function () {
  function localDay(date) {
    return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
  }

  function postingActivity(jobs, now = new Date()) {
    const days = [];
    for (let offset = 27; offset >= 0; offset--) {
      const date = new Date(now.getFullYear(), now.getMonth(), now.getDate() - offset);
      days.push({ key: localDay(date), date, count: 0 });
    }
    const byDay = new Map(days.map((day) => [day.key, day]));
    let total = 0;
    for (const job of jobs) {
      if (typeof job.postedAt !== "number" || !Number.isFinite(job.postedAt) || job.postedAt <= 0 || job.postedAt > now.getTime()) continue;
      const date = new Date(job.postedAt);
      if (Number.isNaN(date.getTime())) continue;
      total++;
      const day = byDay.get(localDay(date));
      if (day) day.count++;
    }
    return { days, total };
  }

  function speedPoints(samples) {
    const valid = samples.filter((sample) =>
      Number.isFinite(sample.time) && Number.isFinite(sample.bytesPerSecond) && sample.bytesPerSecond >= 0);
    if (!valid.length) return { points: "", max: 0, latest: null, count: 0 };
    const max = Math.max(...valid.map((sample) => sample.bytesPerSecond), 1);
    const start = valid[0].time;
    const span = Math.max(valid[valid.length - 1].time - start, 1);
    const points = valid.map((sample) =>
      `${((sample.time - start) / span * 294 + 3).toFixed(1)},${(67 - sample.bytesPerSecond / max * 62).toFixed(1)}`).join(" ");
    return { points, max, latest: valid[valid.length - 1].bytesPerSecond, count: valid.length };
  }

  return { postingActivity, speedPoints };
});
