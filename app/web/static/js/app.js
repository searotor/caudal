/* Caudal common bootstrap. No eval, no inline handlers, nothing stored in the browser
   (no localStorage, no sessionStorage, no cookies written from here).

   Contract for page scripts:
   - Forms with the attribute data-json-form are submitted as JSON (or multipart when they hold
     a file input) with the CSRF header; see submitJsonForm below.
   - window.caudalChart(canvas, url, options) draws a chart; window.caudalChart.register(kind,
     builder) adds a kind; canvases with data-chart-url / data-chart-json start by themselves.
   - window.caudal = { t(key), error(code), notify(kind, text), basePath, locale, navigate(path) }.
   Alpine components are registered on the "alpine:init" event (Alpine starts last). */
(function () {
  "use strict";

  var body = document.body;
  var basePath = body.getAttribute("data-base-path") || "";
  var locale = body.getAttribute("data-locale") || "en";

  var i18n = { errors: {}, fields: {}, ui: {} };
  try {
    var holder = document.getElementById("i18n-data");
    if (holder) { i18n = JSON.parse(holder.textContent || "{}"); }
  } catch (e) { /* the page keeps working with English fallbacks */ }

  function t(key) { return (i18n.ui && i18n.ui[key]) || key; }

  function fieldLabel(key) { return (i18n.fields && i18n.fields[key]) || key; }

  // `answer` is what the server said besides the code: some codes have a text for a reason, or a
  // number to show.
  function errorText(code, answer) {
    var known = i18n.errors && ((answer && i18n.errors[code + ":" + errorReason(answer)]) || i18n.errors[code]);
    if (known) { return answer && answer.maximum ? known.replace("%(maximum)s", localDecimal(answer.maximum)) : known; }
    return t("generic_error") + (code ? " (" + code + ")" : "");
  }

  function errorReason(answer) {
    var links = Array.isArray(answer.links) ? answer.links : [];
    if (links.length && links.every(function (x) { return x.kind === "disbursement" && x.seq === 0; })) { return "initial"; }
    return (answer.detail && answer.detail.reason) || "";
  }

  function csrfToken() {
    var raw = body.getAttribute("hx-headers");
    try { return JSON.parse(raw)["X-CSRF-Token"] || ""; } catch (e) { return ""; }
  }

  function stripBase(path) {
    return basePath && path.indexOf(basePath) === 0 ? path.slice(basePath.length) || "/" : path;
  }

  function navigate(path) {
    // Same-origin relative paths only: no "//", no "/\\" (browsers read it as "//"), no
    // backslash anywhere and no control characters.
    if (typeof path !== "string" || path.charAt(0) !== "/" || path.indexOf("//") === 0 ||
        path.indexOf("\\") !== -1 || /[\u0000-\u001f\u007f]/.test(path)) { return; }
    window.location.assign(basePath + path);
  }

  function notify(kind, text) {
    var box = document.getElementById("messages");
    if (!box) { return; }
    var item = document.createElement("div");
    item.className = "message message-" + kind;
    if (kind === "error") { item.setAttribute("role", "alert"); }
    var p = document.createElement("p");
    p.textContent = text;
    item.appendChild(p);
    box.appendChild(item);
    window.setTimeout(function () { if (item.parentNode) { item.parentNode.removeChild(item); } },
      kind === "error" ? 12000 : 5000);
  }

  window.caudal = { t: t, error: errorText, field: fieldLabel, notify: notify, basePath: basePath, locale: locale,
    navigate: navigate, csrfToken: csrfToken,
    formData: function (form) { return formToObject(form); }, decimalText: decimalText,
    localDecimal: localDecimal, clearFormError: clearFormError, markFields: markFields };

  /* "New ..." buttons: a create form stays hidden until its button is pressed. The button has
     data-reveal-toggle and aria-controls=<panel id>; the panel has data-reveal-panel; a
     data-reveal-close button inside closes it and gives the focus back to the opener. */
  var FIRST_CONTROL = 'input:not([type="hidden"]):not([type="checkbox"]):not([type="radio"]), select, textarea';
  function revealToggles(panel) {
    return document.querySelectorAll('[data-reveal-toggle][aria-controls="' + panel.id + '"]');
  }
  function openPanel(panel, focus) {
    panel.hidden = false;
    Array.prototype.forEach.call(revealToggles(panel), function (b) { b.setAttribute("aria-expanded", "true"); });
    if (focus) {
      var first = panel.querySelector(FIRST_CONTROL);
      if (first) { first.focus(); }
    }
  }
  function closePanel(panel) {
    panel.hidden = true;
    var togglers = revealToggles(panel);
    Array.prototype.forEach.call(togglers, function (b) { b.setAttribute("aria-expanded", "false"); });
    if (togglers.length) { togglers[0].focus(); }
  }
  function panelOf(node) {
    return node && node.closest ? node.closest("[data-reveal-panel]") : null;
  }
  window.caudal.reveal = function (node) {
    var panel = panelOf(node);
    if (panel && panel.hidden) { openPanel(panel, false); }
  };
  document.addEventListener("click", function (ev) {
    var target = ev.target instanceof Element ? ev.target : null;
    if (!target) { return; }
    var toggle = target.closest("[data-reveal-toggle]");
    if (toggle) {
      var panel = document.getElementById(toggle.getAttribute("aria-controls") || "");
      if (!panel) { return; }
      if (panel.hidden) { openPanel(panel, true); } else { closePanel(panel); }
      return;
    }
    var close = target.closest("[data-reveal-close]");
    if (close) {
      var owner = panelOf(close);
      if (owner) { closePanel(owner); }
    }
  });
  var hashId = window.location.hash.slice(1);
  if (/^[A-Za-z0-9_-]{1,64}$/.test(hashId)) {
    var hashed = document.getElementById(hashId);
    if (hashed) { window.caudal.reveal(hashed); }
  }

  /* ------------------------------------------------------------------ errors */
  function handleCommonError(status, code) {
    if (code === "E_REAUTH_REQUIRED") {
      navigate("/reauth?next=" + encodeURIComponent(stripBase(window.location.pathname) + window.location.search));
      return true;
    }
    if (code === "E_PASSWORD_CHANGE_REQUIRED") { navigate("/me/password"); return true; }
    if (status === 401 && code === "E_AUTH_REQUIRED") {
      navigate("/login?next=" + encodeURIComponent(stripBase(window.location.pathname)));
      return true;
    }
    return false;
  }

  function parseError(text) {
    try { var j = JSON.parse(text); return j && typeof j === "object" ? j : {}; } catch (e) { return {}; }
  }

  /* ------------------------------------------------------------------ JSON forms */
  function setPath(target, path, value) {
    // "holders.0.holder_id" -> target.holders[0].holder_id
    var keys = path.split(".");
    var node = target;
    for (var i = 0; i < keys.length - 1; i++) {
      var next = /^\d+$/.test(keys[i + 1]);
      var key = /^\d+$/.test(keys[i]) ? parseInt(keys[i], 10) : keys[i];
      if (node[key] === undefined) { node[key] = next ? [] : {}; }
      node = node[key];
    }
    var last = keys[keys.length - 1];
    node[/^\d+$/.test(last) ? parseInt(last, 10) : last] = value;
  }

  function compact(value) {
    // Drops the holes of sparse arrays and the empty rows of repeated groups.
    if (Array.isArray(value)) {
      return value.filter(function (v) { return v !== undefined && v !== null; })
        .map(compact).filter(function (v) { return !(typeof v === "object" && v !== null && Object.keys(v).length === 0); });
    }
    if (value && typeof value === "object") {
      var out = {};
      Object.keys(value).forEach(function (k) { out[k] = compact(value[k]); });
      return out;
    }
    return value;
  }

  function formToObject(form) {
    var data = {};
    Array.prototype.forEach.call(form.elements, function (el) {
      if (!el.name || el.disabled) { return; }
      var type = (el.type || "").toLowerCase();
      if (type === "submit" || type === "button" || type === "file" || type === "reset") { return; }
      var name = el.name;
      var isList = name.slice(-2) === "[]";
      if (isList) { name = name.slice(0, -2); }
      if (type === "checkbox" && el.hasAttribute("data-bool")) {
        setPath(data, name, el.checked); return;
      }
      if (type === "checkbox" || type === "radio") {
        if (!el.checked) { return; }
      }
      var value;
      if (el.tagName === "SELECT" && el.multiple) {
        value = Array.prototype.filter.call(el.options, function (o) { return o.selected; })
          .map(function (o) { return o.value; });
        if (!value.length) { return; }
        setPath(data, name, value); return;
      }
      value = typeof el.value === "string" ? el.value.trim() : el.value;
      if (value === "" ) {
        if (el.hasAttribute("data-send-null")) { setPath(data, name, null); } // clear a stored value
        return;
      }
      // A text field for a decimal number also accepts the decimal comma.
      if (type === "text" && el.getAttribute("inputmode") === "decimal") { value = decimalText(el, value); }
      if (isList) {
        var cur = data[name];
        if (!Array.isArray(cur)) { cur = []; }
        cur.push(value);
        data[name] = cur;
      } else {
        setPath(data, name, value);
      }
    });
    var lists = form.getAttribute("data-empty-lists");
    if (lists) {
      lists.split(" ").forEach(function (key) { if (data[key] === undefined) { data[key] = []; } });
    }
    return compact(data);
  }

  /* Numbers typed by the user. The server takes "1234.56" only. A field marked data-grouped (an
     amount, a price, units) also takes the thousands the way the pages write them: "1.234,56" in
     Spanish, "1,234.56" in English. Otherwise "1.234" typed in Spanish would be stored as one and a
     bit. A first group of zero ("0.001") is never a thousands group. Percentages are not marked. */
  var english = locale.slice(0, 2) === "en";

  function decimalText(el, value) {
    var grouped = english ? /^[+-]?[1-9]\d{0,2}(,\d{3})+(\.\d+)?$/ : /^[+-]?[1-9]\d{0,2}(\.\d{3})+(,\d+)?$/;
    if (el.hasAttribute("data-grouped") && grouped.test(value)) { value = value.split(english ? "," : ".").join(""); }
    return value.replace(",", ".");
  }

  // A stored value ("12.500") as a data-grouped field has to hold it, so that reading it back
  // gives the same number: in Spanish with a decimal comma.
  function localDecimal(value) {
    var text = String(value === null || value === undefined ? "" : value);
    return !english && /^[+-]?\d+\.\d+$/.test(text) ? text.replace(".", ",") : text;
  }

  // Values written by the server arrive with a decimal point. Each field is converted once.
  function localizeFields(root) {
    Array.prototype.forEach.call(root.querySelectorAll("input[data-grouped]:not([data-localized])"), function (el) {
      el.setAttribute("data-localized", "");
      if (el.defaultValue) { el.defaultValue = localDecimal(el.defaultValue); }
    });
  }
  localizeFields(document);
  document.addEventListener("htmx:afterSwap", function () { localizeFields(document); });

  // Marks the fields a server error names; a field may stand for a hidden one (data-error-field).
  function markFields(form, names) {
    if (!Array.isArray(names)) { return; }
    names.forEach(function (name) {
      var base = String(name).split(".")[0];
      var shown = Array.prototype.filter.call(form.querySelectorAll("[data-error-field]"), function (node) {
        return node.getAttribute("data-error-field") === String(name);
      })[0];
      var el = shown || form.elements[name] || form.elements[base] || form.elements[base + "[]"];
      if (el && el.setAttribute) { el.setAttribute("aria-invalid", "true"); }
    });
  }

  function showFormError(form, status, payload) {
    var box = form.querySelector(".form-error");
    var text = errorText(payload.error, payload);
    if (payload.error === "E_LOGIN_THROTTLED" && payload.retry_after) {
      text += " (" + payload.retry_after + " s)";
    }
    Array.prototype.forEach.call(form.querySelectorAll("[aria-invalid]"), function (el) { el.removeAttribute("aria-invalid"); });
    markFields(form, payload.fields);
    window.caudal.reveal(form);
    if (box) {
      box.textContent = text;
      if (Array.isArray(payload.problems)) { // what is wrong, one line each (already translated)
        var list = document.createElement("ul");
        payload.problems.forEach(function (problem) {
          var item = document.createElement("li");
          item.textContent = problem;
          list.appendChild(item);
        });
        box.appendChild(list);
      }
      box.hidden = false;
      box.setAttribute("tabindex", "-1");
      box.focus();
    } else {
      notify("error", text);
    }
  }

  function clearFormError(form) {
    var box = form.querySelector(".form-error");
    if (box) { box.hidden = true; box.textContent = ""; }
    Array.prototype.forEach.call(form.querySelectorAll("[aria-invalid]"), function (el) { el.removeAttribute("aria-invalid"); });
  }

  var savedTimers = new WeakMap();
  function hideSaved(status) {
    status.textContent = "";
    status.classList.remove("is-visible");
  }
  function showSaved(form, status) {
    status.textContent = status.getAttribute("data-saved-text") || t("saved");
    status.classList.add("is-visible");
    window.clearTimeout(savedTimers.get(status));
    savedTimers.set(status, window.setTimeout(function () { hideSaved(status); }, 6000));
    var clear = function () { hideSaved(status); form.removeEventListener("input", clear); form.removeEventListener("change", clear); };
    form.addEventListener("input", clear);
    form.addEventListener("change", clear);
  }

  function afterSuccess(form, data) {
    var evt = new CustomEvent("caudal:done", { bubbles: true, cancelable: true, detail: { data: data, form: form } });
    if (!form.dispatchEvent(evt)) { return; }
    var target = form.getAttribute("data-redirect") || "reload";
    if (target === "reload") { window.location.reload(); return; }
    if (target === "none") {
      var status = form.querySelector(".form-status");
      if (status) { showSaved(form, status); } else { notify("success", t("saved")); }
      return;
    }
    if (target === "next") {
      var next = form.querySelector('input[name="next"]');
      navigate(next && next.value ? next.value : "/");
      return;
    }
    if (target.indexOf("{id}") !== -1) {
      var id = data && data.id !== undefined ? data.id : (data && data.ids ? data.ids[0] : "");
      navigate(target.replace("{id}", encodeURIComponent(String(id))));
      return;
    }
    navigate(target);
  }

  function submitJsonForm(form, submitter) {
    if (form.getAttribute("data-confirm") && !window.confirm(form.getAttribute("data-confirm"))) { return; }
    clearFormError(form);
    var action = (submitter && submitter.getAttribute("formaction")) || form.getAttribute("action");
    var hasFile = form.querySelector('input[type="file"]') !== null;
    var headers = { "Accept": "application/json", "X-CSRF-Token": csrfToken() };
    var payload;
    if (hasFile) {
      payload = new FormData(form);
    } else {
      headers["Content-Type"] = "application/json";
      var object = formToObject(form);
      var omit = submitter && submitter.getAttribute("data-omit");
      if (omit) { omit.split(" ").forEach(function (k) { delete object[k]; }); }
      payload = JSON.stringify(object);
    }
    var buttons = form.querySelectorAll('button[type="submit"], input[type="submit"]');
    Array.prototype.forEach.call(buttons, function (b) { b.disabled = true; });
    var download = form.hasAttribute("data-download");
    fetch(action, { method: "POST", headers: headers, body: payload, credentials: "same-origin" })
      .then(function (resp) {
        if (download && resp.ok) {
          var disposition = resp.headers.get("Content-Disposition") || "";
          var match = /filename="([A-Za-z0-9._-]{1,80})"/.exec(disposition);
          return resp.blob().then(function (blob) {
            var url = URL.createObjectURL(blob);
            var link = document.createElement("a");
            link.href = url;
            link.download = match ? match[1] : "caudal-export";
            document.body.appendChild(link);
            link.click();
            document.body.removeChild(link);
            window.setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
            return { status: resp.status, ok: true, text: "{\"downloaded\":true}" };
          });
        }
        return resp.text().then(function (text) { return { status: resp.status, ok: resp.ok, text: text }; });
      })
      .then(function (res) {
        var json = parseError(res.text);
        if (res.ok) {
          if (download) { notify("success", t("downloaded")); return; }
          afterSuccess(form, json);
          return;
        }
        if (handleCommonError(res.status, json.error)) { return; }
        showFormError(form, res.status, json);
      })
      .catch(function () { showFormError(form, 0, { error: "" }); })
      .then(function () { Array.prototype.forEach.call(buttons, function (b) { b.disabled = false; }); });
  }

  document.addEventListener("submit", function (ev) {
    var form = ev.target;
    if (!(form instanceof HTMLFormElement) || !form.hasAttribute("data-json-form")) { return; }
    ev.preventDefault();
    if (typeof form.checkValidity === "function" && !form.checkValidity()) {
      form.reportValidity();
      return;
    }
    submitJsonForm(form, ev.submitter || null);
  });

  /* ------------------------------------------------------------------ GET filters */
  // Empty filter controls are not sent (the API rejects "id=" for a number or a date).
  document.addEventListener("submit", function (ev) {
    var form = ev.target;
    if (!(form instanceof HTMLFormElement) || !form.hasAttribute("data-clean-get")) { return; }
    var emptied = [];
    Array.prototype.forEach.call(form.elements, function (el) {
      if (el.name && !el.disabled && el.type !== "checkbox" && el.type !== "submit" && el.value === "") {
        el.disabled = true; emptied.push(el);
      }
    });
    window.setTimeout(function () { emptied.forEach(function (el) { el.disabled = false; }); }, 0);
  }, true);

  /* ------------------------------------------------------------------ htmx */
  document.addEventListener("DOMContentLoaded", function () {
    // A history miss reloads the full page: the server answers fragments to HX-Request.
    if (window.htmx) { window.htmx.config.refreshOnHistoryMiss = true; }
  });
  document.addEventListener("htmx:configRequest", function (ev) {
    var elt = ev.detail.elt;
    if (elt && elt.hasAttribute && elt.hasAttribute("data-clean-get")) {
      Object.keys(ev.detail.parameters).forEach(function (k) {
        if (ev.detail.parameters[k] === "") { delete ev.detail.parameters[k]; }
      });
    }
  });
  document.addEventListener("htmx:responseError", function (ev) {
    var xhr = ev.detail.xhr;
    var json = parseError(xhr.responseText || "");
    if (handleCommonError(xhr.status, json.error)) { return; }
    notify("error", errorText(json.error));
  });
  document.addEventListener("htmx:sendError", function () { notify("error", errorText("")); });

  /* "?" buttons: show or hide the help text of a field (data-help-toggle, aria-controls). */
  document.addEventListener("click", function (ev) {
    var btn = ev.target instanceof Element ? ev.target.closest("[data-help-toggle]") : null;
    if (!btn) { return; }
    var panel = document.getElementById(btn.getAttribute("aria-controls") || "");
    if (!panel) { return; }
    var isOpen = btn.getAttribute("aria-expanded") === "true";
    btn.setAttribute("aria-expanded", isOpen ? "false" : "true");
    panel.hidden = isOpen;
  });

  /* ------------------------------------------------------------------ Alpine */
  document.addEventListener("alpine:init", function () {
    window.Alpine.data("navMenu", function () {
      return {
        open: false,
        toggle: function () { this.open = !this.open; },
        close: function () { this.open = false; },
        get expanded() { return this.open ? "true" : "false"; }
      };
    });
    // One collapsible group of the side menu; data-open="true" on the element opens it at start.
    window.Alpine.data("navGroup", function () {
      return {
        shown: false,
        init: function () { this.shown = this.$el.getAttribute("data-open") === "true"; },
        toggle: function () { this.shown = !this.shown; },
        get expanded() { return this.shown ? "true" : "false"; },
        get collapsed() { return !this.shown; }
      };
    });
  });

  /* ------------------------------------------------------------------ charts */
  var builders = {};
  var PALETTE_LIGHT = ["#0b5cad", "#c2410c", "#0f766e", "#7c3aed", "#b45309", "#be185d", "#4d7c0f", "#475569", "#0e7490", "#a21caf"];
  var PALETTE_DARK = ["#5ca8f2", "#ff9a62", "#4fd1c5", "#b69cff", "#f2c14e", "#ff8fc2", "#9fd356", "#b4c0d0", "#5fd0f0", "#e08af0"];
  function palette() {
    var dark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
    return dark ? PALETTE_DARK : PALETTE_LIGHT;
  }

  function css(name, fallback) {
    var v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  }

  // Thousands are always grouped, also in four digits ("2.061,56" in Spanish).
  function numberFormat(options) { return new Intl.NumberFormat(locale, Object.assign({ useGrouping: "always" }, options)); }

  // "2026-11" (or an ISO date) as "nov 2026"; any other text stays as it is.
  function monthLabel(iso) {
    var m = /^(\d{4})-(\d{2})(-\d{2})?$/.exec(String(iso));
    if (!m) { return String(iso); }
    var day = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, 1));
    return new Intl.DateTimeFormat(locale, { month: "short", year: "numeric", timeZone: "UTC" }).format(day);
  }

  // Legend entries shaped like what they name: a line (solid or dashed) or a box.
  function legendLabels(chart) {
    return window.Chart.defaults.plugins.legend.labels.generateLabels(chart).map(function (item) {
      var dataset = chart.data.datasets[item.datasetIndex];
      var kind = dataset && (dataset.type || chart.config.type);
      if (kind === "line") {
        item.pointStyle = "line";
        item.strokeStyle = dataset.borderColor;
        item.lineWidth = 3;
        item.lineDash = dataset.borderDash || [];
      } else if (kind === "bar") {
        item.pointStyle = "rect";
        item.lineWidth = 0;
      }
      return item;
    });
  }

  function legend(color) {
    return { labels: { color: color, usePointStyle: true, pointStyleWidth: 24, generateLabels: legendLabels } };
  }

  function dateLabel(iso) {
    var p = String(iso).split("-");
    if (p.length !== 3) { return String(iso); }
    return locale === "es" ? p[2] + "/" + p[1] + "/" + p[0] : iso;
  }

  function money(value, currency) {
    var n = Number(value);
    var opts = { maximumFractionDigits: 2 };
    if (currency && /^[A-Z]{3}$/.test(currency)) { opts.style = "currency"; opts.currency = currency; }
    return numberFormat(opts).format(n);
  }

  function baseOptions(currency) {
    var text = css("--text", "#17202b");
    var grid = css("--border", "#c9d1dc");
    return {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: legend(text),
        tooltip: { callbacks: { label: function (c) {
          return (c.dataset.label || "") + ": " + money(c.parsed.y !== undefined ? c.parsed.y : c.parsed, currency);
        } } }
      },
      scales: {
        x: { ticks: { color: text, maxTicksLimit: 8, autoSkip: true, autoSkipPadding: 16, maxRotation: 0 }, grid: { color: grid } },
        y: { ticks: { color: text, callback: function (v) { return numberFormat({ notation: "compact", maximumFractionDigits: 1 }).format(v); } }, grid: { color: grid } }
      }
    };
  }

  builders.networth = function (data) {
    var points = data.points || [];
    var opts = baseOptions(data.currency);
    return {
      type: "line",
      data: {
        labels: points.map(function (p) { return dateLabel(p.on); }),
        datasets: [
          { label: t("net_worth"), data: points.map(function (p) { return Number(p.value); }),
            borderColor: css("--accent", "#0b5cad"), backgroundColor: css("--accent", "#0b5cad"), pointRadius: 0, borderWidth: 2, tension: 0.1 },
          { label: t("contributed"), data: points.map(function (p) { return Number(p.contributed); }),
            borderColor: css("--muted", "#4b5868"), backgroundColor: css("--muted", "#4b5868"), pointRadius: 0, borderWidth: 2, borderDash: [6, 4], tension: 0.1 }
        ]
      },
      options: opts,
      empty: points.length === 0
    };
  };

  builders.price = function (data) {
    var points = data.points || [];
    var labels = points.map(function (p) { return p.on; });
    var opts = baseOptions(data.currency);
    function snap(on) {
      for (var i = 0; i < labels.length; i++) { if (labels[i] >= on) { return i; } }
      return -1;
    }
    var buys = [];
    var sells = [];
    (data.markers || []).forEach(function (mk) {
      var idx = snap(mk.on);
      if (idx < 0) { return; }
      (mk.kind === "sell" ? sells : buys).push({ x: idx, y: Number(mk.price) });
    });
    var shown = labels.map(dateLabel);
    var datasets = [
      { label: t("price"), data: points.map(function (p) { return Number(p.value); }),
        borderColor: css("--accent", "#0b5cad"), pointRadius: 0, borderWidth: 2, tension: 0.1, order: 2 }
    ];
    if (buys.length) {
      datasets.push({ type: "scatter", label: data.buy_label || t("buy"), data: buys, parsing: false,
        backgroundColor: css("--pos", "#0f6b32"), pointStyle: "triangle", pointRadius: 6, order: 1 });
    }
    if (sells.length) {
      datasets.push({ type: "scatter", label: data.sell_label || t("sell"), data: sells, parsing: false,
        backgroundColor: css("--neg", "#a31616"), pointStyle: "rectRot", pointRadius: 6, order: 1 });
    }
    opts.scales.x.type = "linear";
    opts.scales.x.ticks.callback = function (v) { return shown[Math.round(v)] || ""; };
    // without this the last date is always drawn, on top of the one before it
    opts.scales.x.ticks.includeBounds = false;
    opts.scales.x.min = 0;
    opts.scales.x.max = Math.max(labels.length - 1, 1);
    datasets[0].data = points.map(function (p, i) { return { x: i, y: Number(p.value) }; });
    datasets[0].parsing = false;
    opts.plugins.tooltip.callbacks.title = function (items) { return items.length ? shown[Math.round(items[0].parsed.x)] || "" : ""; };
    return { type: "line", data: { datasets: datasets }, options: opts, empty: points.length === 0 };
  };

  builders.doughnut = function (data) {
    var labels = data.labels || [];
    var values = (data.values || []).map(Number);
    var text = css("--text", "#17202b");
    return {
      type: "doughnut",
      data: { labels: labels, datasets: [{ data: values, backgroundColor: labels.map(function (_l, i) { var p = palette(); return p[i % p.length]; }),
        borderColor: css("--surface", "#fff"), borderWidth: 2 }] },
      options: {
        responsive: true, maintainAspectRatio: false, animation: false,
        plugins: {
          legend: { position: "bottom", labels: { color: text } },
          tooltip: { callbacks: { label: function (c) { return c.label + ": " + money(c.parsed, data.currency); } } }
        }
      },
      empty: values.length === 0 || values.every(function (v) { return v <= 0; })
    };
  };

  // A lighter fill of a CSS colour. Alpha can only be appended to hexadecimal: any other form
  // (rgb(), a name) gives an empty bar, told apart by its outline.
  function faded(colour) {
    var hex = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(colour);
    if (!hex) { return "transparent"; }
    return "#" + (hex[1].length === 3 ? hex[1].replace(/./g, "$&$&") : hex[1]) + "55";
  }

  // Savings per month; the month in course is lighter, outlined and labelled.
  builders.savingsTrend = function (data) {
    var points = data.points || [];
    var opts = baseOptions(data.currency);
    var colours = points.map(function (p) {
      return Number(p.value) < 0 ? css("--neg", "#a31616") : css("--accent", "#0b5cad");
    });
    opts.plugins.legend = { display: false };
    opts.plugins.tooltip.callbacks.afterBody = function (items) {
      var point = items.length ? points[items[0].dataIndex] : null;
      return point && point.note ? point.note : "";
    };
    opts.scales.x.ticks.autoSkip = false;
    opts.scales.x.ticks.maxRotation = 90;
    return {
      type: "bar",
      data: {
        // a month whose savings may still change is marked with * and says why on hover
        labels: points.map(function (p) {
          var label = p.note ? p.label + " *" : p.label;
          return p.partial ? [label, data.partial] : label;
        }),
        datasets: [{ label: "", data: points.map(function (p) { return Number(p.value); }),
          backgroundColor: points.map(function (p, i) { return p.partial ? faded(colours[i]) : colours[i]; }),
          borderColor: colours, borderWidth: 2 }]
      },
      options: opts,
      empty: points.length === 0
    };
  };

  // Screens of assets, loans and net worth (SPEC 10.3). Lines differ by dash as well as colour.
  function lines(labels, series, currency, percent) {
    var opts = baseOptions(currency);
    if (percent) {
      opts.plugins.tooltip.callbacks.label = function (c) {
        return (c.dataset.label || "") + ": " + numberFormat({ maximumFractionDigits: 2 }).format(c.parsed.y) + " %";
      };
    }
    var dashes = [[], [6, 4], [2, 3]];
    return {
      type: "line",
      data: {
        labels: labels,
        datasets: series.map(function (s, i) {
          var colour = palette()[i];
          return { label: s.label, data: s.data, borderColor: colour, backgroundColor: colour,
            pointRadius: 0, borderWidth: 2, borderDash: dashes[i % dashes.length], tension: 0.1 };
        })
      },
      options: opts,
      empty: labels.length === 0
    };
  }

  function column(points, key) {
    return points.map(function (p) { return p[key] === null || p[key] === undefined ? null : Number(p[key]); });
  }

  function dates(points) { return points.map(function (p) { return dateLabel(p.date); }); }

  builders.assetSeries = function (data) {
    var points = data.points || [];
    return lines(dates(points), [
      { label: t("value"), data: column(points, "value") },
      { label: t("debt"), data: column(points, "debt") },
      { label: t("equity"), data: column(points, "equity") }
    ], data.currency);
  };

  builders.assetLtv = function (data) {
    var points = (data.points || []).filter(function (p) { return Number(p.value) > 0; });
    return lines(dates(points), [{ label: t("ltv"), data: points.map(function (p) {
      return Number(p.debt) / Number(p.value) * 100; // display only
    }) }], null, true);
  };

  builders.loanBalance = function (data) {
    var rows = data.installments || [];
    return lines(rows.map(function (r) { return dateLabel(r.due); }),
      [{ label: t("outstanding"), data: column(rows, "balance_after") }], data.currency);
  };

  builders.netWorthDebts = function (data) {
    var points = data.points || [];
    return lines(dates(points), [
      { label: t("assets_total"), data: column(points, "assets") },
      { label: t("debts"), data: column(points, "debts") },
      { label: t("net_worth"), data: column(points, "net") }
    ], data.currency);
  };

  function status(canvas, text) {
    var box = canvas.closest(".chart-box");
    var p = box ? box.querySelector(".chart-status") : null;
    if (!p) { return; }
    p.textContent = text || "";
    p.hidden = !text;
  }

  function draw(canvas, data) {
    var kind = canvas.getAttribute("data-chart-kind") || "networth";
    var builder = builders[kind];
    var previous = window.Chart.getChart(canvas);
    if (previous) { previous.destroy(); }
    if (!builder) { status(canvas, t("chart_failed")); return null; }
    var config = builder(data, canvas);
    if (config.empty) { status(canvas, t("chart_empty")); return null; }
    status(canvas, "");
    return new window.Chart(canvas, config);
  }

  function caudalChart(canvas, url, options) {
    var settings = options || {};
    return fetch(url, { headers: { "Accept": "application/json" }, credentials: "same-origin" })
      .then(function (resp) {
        if (!resp.ok) { throw new Error("status"); }
        return resp.json();
      })
      .then(function (data) { return settings.build ? settings.build(data) : draw(canvas, data); })
      .catch(function () { status(canvas, t("chart_failed")); return null; });
  }
  caudalChart.register = function (kind, builder) { builders[kind] = builder; };
  caudalChart.palette = palette;
  caudalChart.money = money;
  caudalChart.numberFormat = numberFormat;
  caudalChart.monthLabel = monthLabel;
  caudalChart.legend = legend;
  caudalChart.baseOptions = baseOptions;
  caudalChart.css = css;
  caudalChart.dateLabel = dateLabel;
  caudalChart.status = status;
  caudalChart.draw = draw;
  window.caudalChart = caudalChart;

  function initCharts(root) {
    if (!window.Chart) { return; }
    Array.prototype.forEach.call((root || document).querySelectorAll("canvas[data-chart-kind]"), function (canvas) {
      if (canvas.getAttribute("data-chart-ready")) { return; }
      canvas.setAttribute("data-chart-ready", "1");
      var url = canvas.getAttribute("data-chart-url");
      var inline = canvas.getAttribute("data-chart-json");
      if (url) {
        caudalChart(canvas, url);
      } else if (inline) {
        var node = document.getElementById(inline);
        try { draw(canvas, JSON.parse(node ? node.textContent || "{}" : "{}")); } catch (e) { status(canvas, t("chart_failed")); }
      }
    });
  }

  document.addEventListener("click", function (ev) {
    var btn = ev.target instanceof Element ? ev.target.closest("[data-chart-range]") : null;
    if (!btn) { return; }
    var canvas = document.getElementById(btn.getAttribute("data-chart-target") || "");
    if (!canvas) { return; }
    var url = new URL(canvas.getAttribute("data-chart-url") || "", window.location.origin);
    url.searchParams.set("range", btn.getAttribute("data-chart-range"));
    Array.prototype.forEach.call(document.querySelectorAll('[data-chart-target="' + canvas.id + '"]'), function (b) {
      b.setAttribute("aria-pressed", b === btn ? "true" : "false");
    });
    caudalChart(canvas, url.pathname + url.search);
  });

  function markDefaultRanges() {
    Array.prototype.forEach.call(document.querySelectorAll("[data-chart-range]"), function (b) {
      var canvas = document.getElementById(b.getAttribute("data-chart-target") || "");
      var current = canvas && /[?&]range=([a-z0-9]+)/.exec(canvas.getAttribute("data-chart-url") || "");
      var wanted = current ? current[1] : "1y";
      b.setAttribute("aria-pressed", b.getAttribute("data-chart-range") === wanted ? "true" : "false");
    });
  }

  function start() { markDefaultRanges(); initCharts(document); }
  if (document.readyState === "loading") { document.addEventListener("DOMContentLoaded", start); } else { start(); }
  document.addEventListener("htmx:afterSettle", function (ev) { initCharts(ev.target instanceof Element ? ev.target : document); });
})();
