/* Portfolios (SPEC 16.4): the sum of the targets while they are typed, the numbers of the
   simulations in the form the server takes them, and the two line charts. Nothing is stored. */
(function () {
  "use strict";

  /* A percentage in hundredths, as an integer, so that 33.33 + 33.33 + 33.34 is exactly 100. */
  function hundredths(text) {
    const match = /^(\d{1,3})(?:[.,](\d{1,2}))?$/.exec(text.trim());
    return match ? Number(match[1]) * 100 + Number((match[2] || "").padEnd(2, "0")) : null;
  }

  function written(value) {
    const sign = value < 0 ? "-" : "";
    const abs = Math.abs(value);
    const text = sign + Math.floor(abs / 100) + "." + String(abs % 100).padStart(2, "0");
    return window.caudal.localDecimal(text);
  }

  function sum(box) {
    let total = 0;
    let filled = 0;
    let wrong = false;
    box.querySelectorAll("[data-pf-part]").forEach(function (input) {
      if (!input.value.trim()) {
        return;
      }
      filled += 1;
      const value = hundredths(input.value);
      if (value === null) {
        wrong = true;
      } else {
        total += value;
      }
    });
    const line = box.querySelector("[data-pf-total]");
    line.textContent = line.getAttribute("data-text")
      .replace("%(sum)s", written(total)).replace("%(left)s", written(10000 - total)).replace(/%%/g, "%");
    const form = box.closest("form");
    const fixed = form.querySelector('[name="kind"]');
    const applies = !fixed || fixed.value === "mix";
    const blocked = applies && filled > 0 && (wrong || total !== 10000);
    form.querySelector('button[type="submit"]').disabled = blocked;
  }

  function sums(root) {
    root.querySelectorAll("[data-pf-sum]").forEach(sum);
  }

  document.addEventListener("input", function (event) {
    const box = event.target instanceof Element ? event.target.closest("[data-pf-sum]") : null;
    if (box) {
      sum(box);
    }
  });
  document.addEventListener("change", function (event) {
    if (event.target instanceof Element && event.target.getAttribute("name") === "kind") {
      sums(event.target.closest("form"));
    }
  });
  sums(document);

  /* A value that is not valid inside «More options» is shown before the browser points at it. */
  document.addEventListener("invalid", function (event) {
    const details = event.target instanceof Element ? event.target.closest("details") : null;
    if (details) {
      details.open = true;
    }
  }, true);

  document.querySelectorAll("[data-pf-print]").forEach(function (button) {
    button.hidden = false;
    button.addEventListener("click", function () { window.print(); });
  });

  /* The amounts of the simulations go as a form, not as JSON: thousands and decimal comma. */
  document.addEventListener("htmx:configRequest", function (event) {
    const form = event.detail.elt;
    if (!form.hasAttribute || !form.hasAttribute("data-pf-sim")) {
      return;
    }
    form.querySelectorAll('input[inputmode="decimal"]').forEach(function (input) {
      event.detail.parameters[input.name] = window.caudal.decimalText(input, input.value.trim());
    });
  });

  function lines(data, keys) {
    const chart = window.caudalChart;
    const options = chart.baseOptions(data.currency);
    const colours = chart.palette();
    return {
      type: "line",
      data: {
        labels: data.points.map(function (p) { return chart.dateLabel(p.on); }),
        datasets: keys.map(function (key, i) {
          return {
            label: data[key[1]],
            data: data.points.map(function (p) { return p[key[0]] === null ? null : Number(p[key[0]]); }),
            borderColor: colours[i], backgroundColor: colours[i], borderDash: i ? [6, 4] : [],
            pointRadius: 0, borderWidth: 2, tension: 0.1
          };
        })
      },
      options: options,
      empty: data.points.length === 0
    };
  }

  window.caudalChart.register("pfPortfolio", function (data) {
    return lines(data, [["value", "value"], ["cost", "cost"]]);
  });
  window.caudalChart.register("pfComparison", function (data) {
    return lines(data, [["value", "portfolio"], ["reference", "reference"]]);
  });

  window.caudalChart.register("pfFalls", function (data) {
    return lines(data, [["fall", "label"]]);
  });

  const KINDS = { portfolio: "pfPortfolio", comparison: "pfComparison", falls: "pfFalls" };
  document.querySelectorAll("canvas[data-pf-chart]").forEach(function (canvas) {
    const kind = KINDS[canvas.getAttribute("data-pf-chart")];
    canvas.setAttribute("data-chart-kind", kind);
    const node = document.getElementById(canvas.getAttribute("data-pf-data"));
    window.caudalChart.draw(canvas, JSON.parse(node.textContent));
  });
})();
