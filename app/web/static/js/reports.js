/* Charts of the report and forecast screens. Each canvas[data-spec] names a JSON data block
   written by the server: {type, horizontal, stacked, labels, datasets: [{label, data, type,
   color, fill, dashed, hidden}]}. Amounts arrive as decimal strings and are only converted here,
   for drawing. Labels are set as chart text, never as HTML. */
(function () {
  "use strict";

  function number(value) {
    return value === null || value === undefined || value === "" ? null : Number(value);
  }

  function withAlpha(colour) {
    return /^#[0-9a-fA-F]{6}$/.test(colour) ? colour + "55" : colour;
  }

  // The optional ring of a bar report: one slice per category, same data. The palette repeats
  // after its last colour, so the second round is drawn lighter.
  function ringConfig(spec) {
    const charts = window.caudalChart;
    const palette = charts.palette();
    const colours = spec.labels.map(function (_label, i) {
      const colour = palette[i % palette.length];
      return i < palette.length ? colour : colour + "88";
    });
    return {
      type: "doughnut",
      data: {
        labels: spec.labels,
        datasets: [{
          label: spec.datasets[0].label,
          data: spec.datasets[0].data.map(number),
          backgroundColor: colours,
          borderColor: charts.css("--surface", "#ffffff"),
          borderWidth: 2,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        plugins: {
          legend: { position: "bottom", labels: { color: charts.css("--text", "#17202b") } },
          tooltip: {
            callbacks: {
              label: function (c) {
                return c.label + ": " + charts.money(c.parsed, spec.currency);
              },
            },
          },
        },
      },
    };
  }

  function render(canvas) {
    try {
      const spec = JSON.parse(
        document.getElementById(canvas.getAttribute("data-spec")).textContent);
      if (spec.labels.length) {
        const ring = canvas.getAttribute("data-view") === "doughnut";
        new window.Chart(canvas, ring ? ringConfig(spec) : config(spec));
      }
    } catch (_e) {
      window.caudalChart.status(canvas, window.caudal.t("chart_failed"));
    }
  }

  // A bar beyond the limits of the axis is cut at the edge: its real value is written on it.
  function edgeLabels(spec) {
    return {
      id: "edgeLabels",
      afterDatasetsDraw: function (chart) {
        const charts = window.caudalChart;
        const area = chart.chartArea;
        const context = chart.ctx;
        const format = charts.numberFormat({ maximumFractionDigits: 1 });
        chart.data.datasets.forEach(function (dataset, i) {
          if ((dataset.type || spec.type) !== "bar" || !chart.isDatasetVisible(i)) {
            return;
          }
          chart.getDatasetMeta(i).data.forEach(function (bar, j) {
            const value = dataset.data[j];
            if (value === null || (value >= spec.min && value <= spec.max)) {
              return;
            }
            const below = value < spec.min;
            const label = format.format(value) + " %";
            context.save();
            context.translate(bar.x, below ? area.bottom - 3 : area.top + 3);
            context.rotate(-Math.PI / 2);
            context.font = "600 11px sans-serif";
            context.textAlign = below ? "left" : "right";
            context.textBaseline = "middle";
            const width = context.measureText(label).width;
            context.fillStyle = charts.css("--surface", "#ffffff");
            context.fillRect(below ? -2 : -width - 2, -7, width + 4, 14);
            context.fillStyle = charts.css("--text", "#17202b");
            context.fillText(label, 0, 0);
            context.restore();
          });
        });
      },
    };
  }

  function config(spec) {
    const charts = window.caudalChart;
    const palette = charts.palette();
    const text = charts.css("--text", "#17202b");
    const grid = charts.css("--border", "#c9d1dc");
    const datasets = spec.datasets.map(function (d, i) {
      const colour = palette[(d.color === undefined ? i : d.color) % palette.length];
      const line = (d.type || spec.type) === "line";
      const out = {
        label: d.label,
        data: d.data.map(number),
        borderColor: d.hidden ? "transparent" : colour,
        backgroundColor: line ? (d.fill ? withAlpha(colour) : colour) : colour,
        borderWidth: line ? 2 : 0,
        pointRadius: line && !d.fill && !d.hidden ? 2 : 0,
        fill: d.fill === undefined ? false : d.fill,
        borderDash: d.dashed ? [6, 4] : [],
        spanGaps: false,
        order: line ? 1 : 2,
      };
      if (d.type) {
        out.type = d.type;
      }
      return out;
    });
    const valueAxis = {
      stacked: Boolean(spec.stacked),
      ticks: {
        color: text,
        callback: function (v) {
          return charts.numberFormat({ notation: "compact", maximumFractionDigits: 1 }).format(v);
        },
      },
      grid: { color: grid },
    };
    const limited = spec.min !== undefined && spec.max !== undefined;
    if (limited) {
      valueAxis.min = spec.min;
      valueAxis.max = spec.max;
    }
    const nameAxis = { stacked: Boolean(spec.stacked), ticks: { color: text }, grid: { color: grid } };
    return {
      type: spec.type,
      plugins: limited ? [edgeLabels(spec)] : [],
      data: { labels: spec.months ? spec.labels.map(charts.monthLabel) : spec.labels, datasets: datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        indexAxis: spec.horizontal ? "y" : "x",
        interaction: { mode: "index", intersect: false, axis: spec.horizontal ? "y" : "x" },
        scales: spec.horizontal ? { x: valueAxis, y: nameAxis } : { x: nameAxis, y: valueAxis },
        plugins: {
          legend: {
            labels: {
              color: text, usePointStyle: true, pointStyleWidth: 24,
              generateLabels: charts.legend(text).labels.generateLabels,
              filter: function (item) {
                return !spec.datasets[item.datasetIndex].hidden;
              },
            },
          },
          tooltip: {
            callbacks: {
              label: function (c) {
                const value = spec.horizontal ? c.parsed.x : c.parsed.y;
                return (c.dataset.label || "") + ": " + charts.money(value, spec.currency);
              },
            },
          },
        },
      },
    };
  }

  function draw(root) {
    if (!window.Chart || !window.caudalChart) {
      return;
    }
    (root || document).querySelectorAll("canvas[data-spec]").forEach(function (canvas) {
      if (!window.Chart.getChart(canvas)) {
        render(canvas);
      }
    });
    (root || document).querySelectorAll("[data-chart-views]").forEach(function (group) {
      group.hidden = false;
    });
  }

  document.addEventListener("click", function (event) {
    const button = event.target instanceof Element ?
      event.target.closest("button[data-chart-view]") : null;
    if (!button || !window.Chart || !window.caudalChart) {
      return;
    }
    const group = button.closest("[data-chart-views]");
    const canvas = document.getElementById(group.getAttribute("data-chart-views"));
    group.querySelectorAll("button[data-chart-view]").forEach(function (other) {
      other.setAttribute("aria-pressed", other === button ? "true" : "false");
    });
    const previous = window.Chart.getChart(canvas);
    if (previous) {
      previous.destroy();
    }
    canvas.setAttribute("data-view", button.getAttribute("data-chart-view"));
    render(canvas);
  });

  // Expands and collapses the subcategories of a two-level table (rows stay visible without JS).
  function setRows(button, open) {
    button.setAttribute("aria-expanded", open ? "true" : "false");
    const table = button.closest("table");
    if (table) {
      table.querySelectorAll('tr[data-parent="' + button.dataset.toggleRows + '"]').forEach(function (row) {
        row.hidden = !open;
      });
    }
  }

  function collapse(root) {
    (root || document).querySelectorAll("button[data-toggle-rows]").forEach(function (button) {
      button.hidden = false;
      setRows(button, button.getAttribute("aria-expanded") === "true");
    });
  }

  document.addEventListener("click", function (event) {
    const target = event.target instanceof Element ? event.target.closest("button[data-toggle-rows]") : null;
    if (target) {
      setRows(target, target.getAttribute("aria-expanded") !== "true");
    }
  });

  // Period type of the filter bar: show its boxes and drop the value of the previous type.
  const period = document.getElementById("rf-period");
  if (period) {
    period.addEventListener("change", function () {
      const kind = period.value;
      document.querySelectorAll("[data-period]").forEach(function (box) {
        box.hidden = box.getAttribute("data-period").split(" ").indexOf(kind) === -1;
      });
      const ref = document.getElementById("rf-ref");
      ref.value = "";
      ref.type = kind === "month" || kind === "last12" ? "month" : "text";
      if (kind !== "range") {
        document.getElementById("rf-from").value = "";
        document.getElementById("rf-to").value = "";
      }
    });
  }

  document.addEventListener("htmx:afterSettle", function () {
    draw(document);
    collapse(document);
  });

  draw(document);
  collapse(document);
})();
