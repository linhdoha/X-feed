const test = require("node:test");
const assert = require("node:assert/strict");
const { postingActivity, speedPoints } = require("./telemetry");

test("activity counts only retained timestamps through now and groups in local calendar days", () => {
  const now = new Date(2026, 5, 15, 12);
  const jobs = [
    { postedAt: new Date(2026, 5, 15, 9).getTime() },
    { postedAt: new Date(2026, 5, 15, 10).getTime() },
    { postedAt: new Date(2026, 5, 14, 23).getTime() },
    { postedAt: new Date(2026, 0, 1).getTime() },
    { postedAt: now.getTime() + 1 },
    { postedAt: null },
    { postedAt: "invalid" },
  ];
  const activity = postingActivity(jobs, now);
  assert.equal(activity.total, 4);
  assert.equal(activity.days.length, 28);
  assert.equal(activity.days[27].count, 2);
  assert.equal(activity.days[26].count, 1);
  assert.equal(postingActivity(jobs.slice(1), now).days[27].count, 1);
});

test("speed graph ignores invalid samples and uses measured elapsed time", () => {
  assert.deepEqual(speedPoints([]), { points: "", max: 0, latest: null, count: 0 });
  assert.equal(speedPoints([{ time: 100, bytesPerSecond: 50 }]).count, 1);
  const result = speedPoints([
    { time: 100, bytesPerSecond: 100 },
    { time: 200, bytesPerSecond: 200 },
    { time: 300, bytesPerSecond: -1 },
    { time: 500, bytesPerSecond: 0 },
  ]);
  assert.equal(result.latest, 0);
  assert.equal(result.count, 3);
  assert.equal(result.points, "3.0,36.0 76.5,5.0 297.0,67.0");
});
