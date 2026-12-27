/* Income and expenses, month detail and savings screens: charts and the category table. */
(function () {
  "use strict";
  const C = window.CaudalUI;
  if (!C) {
    return;
  }

  // Green, red, blue, purple, amber and slate, from the theme of the other charts: the colours
  // of the style sheet and the palette of app.js, each with its light and dark values.
  function colours() {
    const charts = window.caudalChart;
    const palette = charts.palette();
    return [charts.css("--pos", "#0f6b32"), charts.css("--neg", "#a31616"), charts.css("--accent", "#0b5cad"),
      palette[3], palette[4], palette[7]];
  }

  function messages(templateId) {
    const tpl = document.getElementById(templateId);
    const map = {};
    if (tpl) {
      tpl.content.querySelectorAll("[data-k]").forEach(function (n) {
        map[n.dataset.k] = n.textContent;
      });
    }
    return map;
  }

  function status(id, text) {
    const node = document.getElementById(id);
    if (node) {
      node.textContent = text;
      node.hidden = !text;
    }
  }

  function chart(canvas, config, currency) {
    if (!window.Chart) {
      return null;
    }
    const options = window.caudalChart.baseOptions(currency);
    options.scales.x.ticks.maxTicksLimit = 12;
    if (config.stacked) {
      options.scales.x.stacked = true;
      options.scales.y.stacked = true;
    }
    return new window.Chart(canvas, { type: config.type, data: config.data, options: options });
  }

  function fetchJson(url) {
    return fetch(url, { headers: { Accept: "application/json" }, credentials: "same-origin" }).then(function (r) {
      if (!r.ok) {
        throw new Error("http " + r.status);
      }
      return r.json();
    });
  }

  function num(text) {
    return Number(text); // display only
  }

  // ------------------------------------------------------------------ account filter
  document.querySelectorAll("select[data-lazy='accounts']").forEach(function (select) {
    C.accounts()
      .then(function (list) {
        list.forEach(function (a) {
          const opt = document.createElement("option");
          opt.value = String(a.id);
          opt.textContent = (a.institution ? a.institution + " - " : "") + a.name;
          select.appendChild(opt);
        });
        select.value = select.dataset.selected || "";
      })
      .catch(C.fail);
  });

  C.submits["cashflow-month"] = function (form) {
    const value = form.querySelector("input[type=month]").value;
    if (/^\d{4}-\d{2}$/.test(value)) {
      const account = document.getElementById("cf-account");
      const query = [];
      if (account && account.value) {
        query.push("account_id=" + encodeURIComponent(account.value));
      }
      const page = document.querySelector("[data-page='cashflow']");
      if (page && page.dataset.xo) {
        query.push("xo=1");
      }
      C.goto("/cashflow/" + value + (query.length ? "?" + query.join("&") : ""));
    }
  };

  // ------------------------------------------------------------------ 12-month chart
  function movingAverage(values, window) {
    return values.map(function (_v, i) {
      if (i + 1 < window) {
        return null;
      }
      let sum = 0;
      for (let k = i - window + 1; k <= i; k += 1) {
        sum += values[k];
      }
      return sum / window;
    });
  }

  const cf = document.getElementById("cashflow-chart");
  if (cf) {
    const msg = messages("tpl-cashflow-msgs");
    fetchJson(cf.dataset.url)
      .then(function (data) {
        const months = data.months;
        const savings = months.map(function (m) {
          return num(m.savings);
        });
        const ma3 = movingAverage(savings, 3);
        const ma12 = movingAverage(savings, 12);
        const from = Math.max(0, months.length - 12);
        const cut = function (a) {
          return a.slice(from);
        };
        const palette = colours();
        chart(cf, {
          type: "bar",
          data: {
            labels: cut(months).map(function (m) {
              return window.caudalChart.monthLabel(m.month.slice(0, 7));
            }),
            datasets: [
              { label: msg.income, data: cut(months.map(function (m) { return num(m.income); })), backgroundColor: palette[0], order: 2 },
              { label: msg.expense, data: cut(months.map(function (m) { return num(m.expense); })), backgroundColor: palette[1], order: 2 },
              { label: msg.savings, data: cut(savings), backgroundColor: palette[2], order: 2 },
              { type: "line", label: msg.ma3, data: cut(ma3), borderColor: palette[3], backgroundColor: palette[3], pointRadius: 2, spanGaps: false, order: 1 },
              { type: "line", label: msg.ma12, data: cut(ma12), borderColor: palette[4], backgroundColor: palette[4], borderDash: [6, 4], pointRadius: 2, spanGaps: false, order: 1 },
            ],
          },
        });
      })
      .catch(function () {
        status("cashflow-chart-status", msg.failed);
      });
  }

  // ------------------------------------------------------------------ month: category table
  const monthData = document.getElementById("month-data");
  if (monthData) {
    const msg = messages("tpl-month-msgs");
    const data = JSON.parse(monthData.textContent);
    const body = document.getElementById("category-rows");

    function money(text) {
      return C.formatAmount(text);
    }

    C.categories()
      .then(function (list) {
        const byId = {};
        list.forEach(function (c) {
          byId[String(c.id)] = c;
        });
        const groups = {}; // top-level id (or "") -> {own, planned, children: {id: {...}}}
        function group(topId) {
          if (!groups[topId]) {
            groups[topId] = { own: 0, planned: 0, hasOwn: false, children: {} };
          }
          return groups[topId];
        }
        function add(map, key, bucket) {
          Object.keys(map || {}).forEach(function (id) {
            const amount = num(map[id]);
            const cat = byId[id];
            if (id === "") {
              const g = group("");
              g.own += bucket === "expense" ? amount : 0;
              g.hasOwn = true;
              return;
            }
            const topId = cat && cat.parent_id ? String(cat.parent_id) : id;
            const g = group(topId);
            if (cat && cat.parent_id) {
              const child = g.children[id] || { spent: 0, planned: 0 };
              child[bucket === "expense" ? "spent" : "planned"] += amount;
              g.children[id] = child;
            } else {
              g[bucket === "expense" ? "own" : "planned"] += amount;
              g.hasOwn = true;
            }
          });
        }
        add(data.expense, "", "expense");
        add(data.planned, "", "planned");

        const rows = [];
        Object.keys(groups).forEach(function (topId) {
          const g = groups[topId];
          const kids = Object.keys(g.children);
          let spent = g.own;
          let planned = g.planned;
          kids.forEach(function (k) {
            spent += g.children[k].spent;
            planned += g.children[k].planned;
          });
          rows.push({ id: topId, name: topId === "" ? msg.uncategorized : (byId[topId] ? byId[topId].name : "#" + topId), spent: spent, planned: planned, kids: kids, group: g });
        });
        rows.sort(function (a, b) {
          return b.spent - a.spent;
        });
        body.replaceChildren();
        if (rows.length === 0) {
          const tr = C.el("tr", {}, [C.el("td", { colspan: "3", class: "muted", text: msg.none })]);
          body.appendChild(tr);
          return;
        }
        rows.forEach(function (r) {
          const first = C.el("td");
          const tr = C.el("tr", { class: "tree-parent" }, [first]);
          if (r.kids.length) {
            const button = C.el("button", {
              type: "button",
              class: "btn btn-link tree-toggle",
              "aria-expanded": "false",
              "aria-label": msg.expand + " " + r.name,
              text: r.name,
            });
            first.appendChild(button);
            const children = [];
            r.kids.forEach(function (k) {
              const c = r.group.children[k];
              const ctr = C.el("tr", { class: "tree-child", hidden: "" }, [
                C.el("td", { class: "indent", text: byId[k] ? byId[k].name : "#" + k }),
                C.el("td", { class: "num", text: money(String(c.spent)) }),
                C.el("td", { class: "num", text: money(String(c.planned)) }),
              ]);
              children.push(ctr);
            });
            button.addEventListener("click", function () {
              const open = button.getAttribute("aria-expanded") === "true";
              button.setAttribute("aria-expanded", open ? "false" : "true");
              button.setAttribute("aria-label", (open ? msg.expand : msg.collapse) + " " + r.name);
              children.forEach(function (row) {
                row.hidden = open;
              });
            });
            tr.appendChild(C.el("td", { class: "num", text: money(String(r.spent)) }));
            tr.appendChild(C.el("td", { class: "num", text: money(String(r.planned)) }));
            body.appendChild(tr);
            children.forEach(function (row) {
              body.appendChild(row);
            });
          } else {
            first.textContent = r.name;
            tr.appendChild(C.el("td", { class: "num", text: money(String(r.spent)) }));
            tr.appendChild(C.el("td", { class: "num", text: money(String(r.planned)) }));
            body.appendChild(tr);
          }
        });
      })
      .catch(C.fail);
  }

  // ------------------------------------------------------------------ savings page
  const bridge = document.getElementById("bridge-chart");
  if (bridge) {
    const msg = messages("tpl-savings-msgs");
    fetchJson(bridge.dataset.url)
      .then(function (data) {
        const months = data.months;
        const series = function (key) {
          return months.map(function (m) {
            return num(m[key]);
          });
        };
        const palette = colours();
        chart(bridge, {
          type: "bar",
          stacked: true,
          data: {
            labels: months.map(function (m) {
              return window.caudalChart.monthLabel(m.month.slice(0, 7));
            }),
            datasets: [
              { label: msg.savings, data: series("savings"), backgroundColor: palette[2] },
              { label: msg.returns, data: series("returns"), backgroundColor: palette[0] },
              { label: msg.other, data: series("other"), backgroundColor: palette[4] },
            ],
          },
        });
        const total = document.getElementById("bridge-total");
        if (data.total && total) {
          total.querySelectorAll("[data-total]").forEach(function (dd) {
            dd.textContent = C.formatAmount(data.total[dd.dataset.total]);
          });
          total.hidden = false;
        }
      })
      .catch(function () {
        status("bridge-status", msg.failed);
      });
  }

  const projection = document.getElementById("projection-chart");
  if (projection) {
    const msg = messages("tpl-savings-msgs");
    try {
      const pj = JSON.parse(document.getElementById("projection-data").textContent);
      const points = pj.points || [];
      const palette = colours();
      chart(projection, {
        type: "line",
        data: {
          labels: points.map(function (p) {
            return window.caudalChart.monthLabel(p.month.slice(0, 7));
          }),
          datasets: [
            { label: msg.assumed, data: points.map(function (p) { return num(p.value); }), borderColor: palette[0], backgroundColor: palette[0], pointRadius: 0 },
            { label: msg.zero, data: points.map(function (p) { return num(p.value_zero_return); }), borderColor: palette[5], backgroundColor: palette[5], borderDash: [6, 4], pointRadius: 0 },
          ],
        },
      });
    } catch (_e) {
      status("projection-status", msg.failed);
    }
  }
})();
