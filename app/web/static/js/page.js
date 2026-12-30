/*
 * Shared helpers of the data-entry screens (imports, profiles, catalog, reconciliation, cashflow,
 * categories, planned expenses, prices, first steps). Plain DOM code: no eval, no HTML strings
 * built from data, nothing is kept in the browser. Everything that comes from the server or from
 * a file is written with textContent / setAttribute.
 *
 * Contract with the templates:
 *   - the CSRF token is read from the hx-headers attribute of <body> (set by base.html);
 *   - [data-action="name"] elements dispatch a click to Caudal.actions[name](element, event);
 *   - form[data-submit="name"] dispatch a submit to Caudal.submits[name](form, event);
 *   - messages and error texts come from the #i18n-data JSON of base.html.
 */
(function () {
  "use strict";

  const body = document.body;
  const base = body.dataset.basePath || "";
  let i18n = { errors: {}, ui: {} };
  const dataNode = document.getElementById("i18n-data");
  if (dataNode) {
    try {
      i18n = JSON.parse(dataNode.textContent || "{}");
    } catch (_e) {
      i18n = { errors: {}, ui: {} };
    }
  }

  // Texts of the screens in this folder set (errors of imports, profiles, prices...), merged in.
  const pageNode = document.getElementById("page-i18n");
  if (pageNode) {
    try {
      const extra = JSON.parse(pageNode.textContent || "{}");
      i18n.errors = Object.assign({}, i18n.errors, extra.errors || {});
      i18n.ui = Object.assign({}, i18n.ui, extra.ui || {});
    } catch (_e) {
      /* keep the base texts */
    }
  }

  function csrf() {
    try {
      return JSON.parse(body.getAttribute("hx-headers") || "{}")["X-CSRF-Token"] || "";
    } catch (_e) {
      return "";
    }
  }

  class ApiFailure extends Error {
    constructor(status, code, cid, data) {
      super(code || "E_INTERNAL");
      this.status = status;
      this.code = code || "E_INTERNAL";
      this.cid = cid || "";
      this.data = data || null;
    }
  }

  async function api(path, options) {
    const o = options || {};
    const method = o.method || (o.json !== undefined || o.form ? "POST" : "GET");
    const headers = { Accept: "application/json" };
    let payload;
    if (method !== "GET") {
      headers["X-CSRF-Token"] = csrf();
      if (o.form) {
        payload = o.form;
      } else {
        headers["Content-Type"] = "application/json";
        payload = JSON.stringify(o.json === undefined ? {} : o.json);
      }
    }
    const response = await fetch(base + path, {
      method: method,
      headers: headers,
      body: payload,
      credentials: "same-origin",
    });
    if (o.blob && response.ok) {
      return response.blob();
    }
    let data = null;
    if ((response.headers.get("content-type") || "").indexOf("json") >= 0) {
      data = await response.json().catch(function () {
        return null;
      });
    }
    if (!response.ok) {
      if (data && data.error === "E_REAUTH_REQUIRED") {
        window.location.assign(base + "/reauth?next=" + encodeURIComponent(window.location.pathname));
      }
      throw new ApiFailure(response.status, data && data.error, data && data.cid, data);
    }
    return data;
  }

  function errorText(err) {
    const code = err && err.code ? err.code : "E_INTERNAL";
    const text = (i18n.errors || {})[code] || (i18n.ui || {}).generic_error || code;
    return text + " (" + code + (err && err.cid ? ", " + err.cid : "") + ")";
  }

  // The message alone, for the toast: the code and the reference go in a line of their own.
  function errorMessage(err) {
    const code = err && err.code ? err.code : "E_INTERNAL";
    return (i18n.errors || {})[code] || (i18n.ui || {}).generic_error || code;
  }

  function errorDetails(err) {
    const code = err && err.code ? err.code : "E_INTERNAL";
    return code + (err && err.cid ? " · " + err.cid : "");
  }

  function ui(key, fallback) {
    return (i18n.ui || {})[key] || fallback || key;
  }

  function messages() {
    return document.getElementById("messages");
  }

  function notify(text, kind, details) {
    const box = messages();
    if (!box) {
      return;
    }
    if (!text) {
      box.replaceChildren();
      return;
    }
    const item = document.createElement("div");
    item.className = "message message-" + (kind || "info");
    if (kind === "error") {
      item.setAttribute("role", "alert");
    }
    const p = document.createElement("p");
    p.textContent = text;
    item.appendChild(p);
    if (details) {
      const line = document.createElement("p");
      line.className = "message-details";
      line.appendChild(document.createTextNode(ui("technical_details", "Technical details") + ": "));
      const codeEl = document.createElement("code");
      codeEl.textContent = details;
      line.appendChild(codeEl);
      if (navigator.clipboard) {
        const copy = document.createElement("button");
        copy.type = "button";
        copy.className = "btn btn-secondary btn-sm";
        copy.textContent = ui("copy", "Copy");
        copy.addEventListener("click", function () {
          navigator.clipboard.writeText(details).then(function () {
            copy.textContent = ui("copied", "Copied");
          }, function () {});
        });
        line.appendChild(copy);
      }
      item.appendChild(line);
    }
    const close = document.createElement("button");
    close.type = "button";
    close.className = "message-close";
    close.setAttribute("aria-label", ui("close", "Close"));
    close.textContent = "\u00d7";
    close.addEventListener("click", function () {
      item.remove();
    });
    item.appendChild(close);
    box.replaceChildren(item);
  }

  function fail(err) {
    notify(errorMessage(err), "error", errorDetails(err));
  }

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (key) {
      if (key === "text") {
        node.textContent = attrs[key];
      } else {
        node.setAttribute(key, attrs[key]);
      }
    });
    (children || []).forEach(function (child) {
      node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
    });
    return node;
  }

  const cacheStore = {};
  function cached(key, loader) {
    if (!cacheStore[key]) {
      cacheStore[key] = loader();
    }
    return cacheStore[key];
  }

  // Lists used by the selects of several screens (viewer level routes).
  function categories() {
    return cached("categories", function () {
      return api("/categories").then(function (d) {
        return (d.categories || []).map(function (c) {
          return Object.assign({}, c, { label: c.full_name });
        });
      });
    });
  }

  function accounts() {
    return cached("accounts", function () {
      return api("/accounts").then(function (d) {
        return d.accounts || [];
      });
    });
  }

  function instruments() {
    return cached("instruments", function () {
      return api("/instruments").then(function (d) {
        return d.instruments || [];
      });
    });
  }

  function fillSelect(select, items, valueOf, labelOf, keepFirst) {
    const first = keepFirst ? select.options[0] : null;
    select.replaceChildren();
    if (first) {
      select.appendChild(first);
    }
    items.forEach(function (item) {
      const opt = document.createElement("option");
      opt.value = String(valueOf(item));
      opt.textContent = labelOf(item);
      select.appendChild(opt);
    });
  }

  // Replaces the text of every [data-category-id] node with the category name.
  function nameCategories(scope) {
    return categories().then(function (list) {
      const byId = {};
      list.forEach(function (c) {
        byId[c.id] = c.label;
      });
      (scope || document).querySelectorAll("[data-category-id]").forEach(function (node) {
        const name = byId[node.dataset.categoryId];
        if (name) {
          node.textContent = name;
        }
      });
      return list;
    });
  }

  const actions = {};
  const submits = {};

  document.addEventListener("click", function (event) {
    const target = event.target instanceof Element ? event.target.closest("[data-action]") : null;
    if (!target || !actions[target.dataset.action]) {
      return;
    }
    if (target.disabled) {
      return;
    }
    actions[target.dataset.action](target, event);
  });

  document.addEventListener("submit", function (event) {
    const form = event.target;
    if (!(form instanceof HTMLFormElement) || !form.dataset.submit || !submits[form.dataset.submit]) {
      return;
    }
    event.preventDefault();
    submits[form.dataset.submit](form, event);
  });

  function busy(button, on) {
    if (button) {
      button.disabled = on;
      if (on) {
        button.setAttribute("aria-busy", "true");
      } else {
        button.removeAttribute("aria-busy");
      }
    }
  }

  // Runs an async task keeping a button disabled and reporting any failure.
  // The fields of the form that a refused request names are marked (by name, id or data-role).
  function markFields(form, names) {
    form.querySelectorAll("[aria-invalid]").forEach(function (node) {
      node.removeAttribute("aria-invalid");
    });
    (Array.isArray(names) ? names : []).forEach(function (name) {
      const key = String(name).split(".")[0];
      Array.prototype.forEach.call(form.elements, function (node) {
        if (node.name === key || node.dataset.role === key) {
          node.setAttribute("aria-invalid", "true");
        }
      });
    });
  }

  async function guarded(button, task) {
    busy(button, true);
    try {
      return await task();
    } catch (err) {
      fail(err);
      if (button && button.form) {
        markFields(button.form, err && err.data && err.data.fields);
      }
      return undefined;
    } finally {
      busy(button, false);
    }
  }

  function goto(path) {
    if (typeof path !== "string" || path.charAt(0) !== "/" || path.indexOf("//") === 0 ||
        path.indexOf("\\") !== -1 || /[\u0000-\u001f\u007f]/.test(path)) {
      return;
    }
    window.location.assign(base + path);
  }

  const money = new Intl.NumberFormat(document.documentElement.lang || undefined, {
    useGrouping: "always",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  function formatAmount(text) {
    const n = Number(text); // display only: amounts are Decimal strings everywhere else
    return Number.isFinite(n) ? money.format(n) : String(text);
  }

  // "Download prices now" (templates/prices/_refresh.html): every instrument, or the one in
  // data-instrument-id. The summary is written in the element named by data-result.
  const PROVIDER_NAMES = { yahoo: "Yahoo Finance", eodhd: "EODHD" };
  function providerName(id) {
    return id === "ecb" ? ui("provider_ecb", id) : PROVIDER_NAMES[id] || id;
  }

  function refreshSummary(report) {
    const lines = [];
    const fetched = Object.values(report.fetched || {}).reduce(function (a, b) {
      return a + b;
    }, 0);
    if (report.skipped) {
      lines.push(ui("refresh_off"));
      return lines;
    }
    if (!report.instruments && !fetched) {
      lines.push(ui("refresh_nothing"));
    } else if (fetched) {
      lines.push(ui("refresh_done").replace("{n}", String(fetched)));
    } else {
      const failed = Object.keys(report.failures || {}).length > 0;
      if (!report.asked) {
        lines.push(ui("refresh_none_asked"));
      } else if (!failed) {
        lines.push(ui("refresh_none_new"));
      }
    }
    if (report.flagged_for_review) {
      lines.push(ui("refresh_review").replace("{n}", String(report.flagged_for_review)));
    }
    const failures = Object.keys(report.failures || {});
    if (failures.length) {
      lines.push(
        ui("refresh_failed") +
          " " +
          failures
            .map(function (p) {
              return providerName(p) + ": " + errorText({ code: report.failures[p] });
            })
            .join("; ")
      );
    }
    const reasons = { disabled: "refresh_off_provider", waiting: "refresh_waiting", kept: "refresh_kept" };
    const notAsked = report.not_asked || {};
    Object.keys(reasons).forEach(function (why) {
      const names = Object.keys(notAsked).filter(function (p) {
        return notAsked[p] === why;
      });
      if (names.length) {
        lines.push(ui(reasons[why]) + " " + names.map(providerName).join(", "));
      }
    });
    const budget = report.budget_exhausted || [];
    if (budget.length) {
      lines.push(ui("refresh_budget") + " " + budget.map(providerName).join(", "));
    }
    return lines;
  }

  actions["prices-refresh"] = function (button) {
    guarded(button, async function () {
      const target = document.getElementById(button.dataset.result || "refresh-result");
      if (target) {
        target.textContent = "";
      }
      const id = button.dataset.instrumentId;
      const body = id ? { instrument_id: Number(id) } : {};
      if (button.dataset.history === "true") {
        body.history = true;
      }
      const report = await api("/prices/refresh", { json: body });
      if (!target) {
        return;
      }
      refreshSummary(report || {}).forEach(function (line) {
        target.appendChild(el("p", { text: line }));
      });
      const fetched = Object.values((report && report.fetched) || {}).some(function (n) {
        return n > 0;
      });
      if (fetched || (report && report.flagged_for_review)) {
        const again = el("button", { type: "button", class: "btn btn-secondary btn-sm", text: ui("refresh_reload") });
        again.addEventListener("click", function () {
          window.location.reload();
        });
        target.appendChild(again);
      }
    });
  };

  window.CaudalUI = Object.assign(window.CaudalUI || {}, {
    base: base,
    api: api,
    ApiFailure: ApiFailure,
    errorText: errorText,
    ui: ui,
    notify: notify,
    fail: fail,
    el: el,
    categories: categories,
    accounts: accounts,
    instruments: instruments,
    fillSelect: fillSelect,
    nameCategories: nameCategories,
    actions: actions,
    submits: submits,
    guarded: guarded,
    goto: goto,
    formatAmount: formatAmount,
  });
})();
