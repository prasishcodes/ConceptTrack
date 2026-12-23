// Draws the page's chart from the JSON the server put in #chart-data. The same figures are in a table below it.
(function () {
  const source = document.getElementById("chart-data");
  const canvas = document.getElementById("chart");
  if (!source || !canvas) return;
  if (!window.Chart) {
    canvas.parentElement.hidden = true; // Chart.js comes from a CDN, so offline the table has to do
    return;
  }
  const data = JSON.parse(source.textContent);
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  Chart.defaults.font.family = css("--mono");
  Chart.defaults.font.size = 12;
  Chart.defaults.color = css("--text-3");
  Chart.defaults.animation = matchMedia("(prefers-reduced-motion: reduce)").matches ? false : { duration: 300 };
  const percent = { min: 0, max: 100, border: { display: false }, grid: { color: css("--line") } };
  const plain = { grid: { display: false }, border: { color: css("--line") } };

  const kinds = {
    index: () => ({
      type: "bar",
      data: {
        labels: data.labels,
        datasets: [{ label: "Confusion Index", data: data.values, backgroundColor: data.bands.map((b) => css("--" + b)), barThickness: 16, borderRadius: 3 }],
      },
      options: { indexAxis: "y", scales: { x: percent, y: plain }, plugins: { legend: { display: false } } },
    }),
    effects: () => ({
      type: "bar",
      data: {
        labels: data.labels,
        datasets: [
          { label: "Before", data: data.before, backgroundColor: css("--none"), maxBarThickness: 28, borderRadius: 3 },
          { label: "After", data: data.after, backgroundColor: css("--accent"), maxBarThickness: 28, borderRadius: 3 },
        ],
      },
      options: { scales: { y: percent, x: plain }, plugins: { legend: { align: "start", labels: { boxWidth: 12 } } } },
    }),
    history: () => {
      const day = (t) => new Date(t).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
      const marks = (kind) => data.events.filter((e) => e.kind === kind).map((e) => ({ x: e.x, y: 4, text: e.text }));
      const mark = (label, kind, color, pointStyle) => ({
        label, type: "scatter", data: marks(kind), pointStyle, radius: 6, hoverRadius: 7, backgroundColor: color, borderColor: color,
      });
      return {
        type: "line",
        data: {
          datasets: [
            { label: "Score", data: data.points, borderColor: css("--accent"), backgroundColor: css("--accent"), borderWidth: 2, pointRadius: 4, clip: false },
            mark("Intervention", "Intervention", css("--text"), "triangle"),
            mark("Misconception flagged", "Misconception flagged", css("--high"), "rectRot"),
          ],
        },
        options: {
          scales: { y: percent, x: { ...plain, type: "linear", grace: "4%", ticks: { callback: day, maxTicksLimit: 8 } } },
          plugins: {
            legend: { align: "start", labels: { usePointStyle: true, boxHeight: 6, padding: 16 } },
            tooltip: { callbacks: { title: (i) => day(i[0].parsed.x), label: (i) => i.raw.text || i.parsed.y + "%" } },
          },
        },
      };
    },
  };
  const config = kinds[canvas.dataset.kind]();
  config.options.maintainAspectRatio = false;
  new Chart(canvas, config);
})();
