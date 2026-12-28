/* Assets, loans and indices screens: show only the fields that apply, client-side tabs of the
   loan page and the candidates of an index search. Values go to the page with textContent and
   form properties only, never as HTML. */
(function () {
  "use strict";

  function control(form, name) {
    return form.querySelector('[name="' + name + '"]');
  }

  // Disabled controls are not sent, so a hidden field never reaches the server.
  function toggle(node, show) {
    node.hidden = !show;
    node.querySelectorAll("input, select").forEach(function (input) {
      input.disabled = !show;
    });
  }

  function has(node, attr, value) {
    return (node.getAttribute(attr) || "").split(" ").indexOf(value) !== -1;
  }

  function syncAsset(form, propose) {
    const assetClass = control(form, "asset_class").value;
    const subtype = control(form, "subtype");
    let first = null;
    Array.prototype.forEach.call(subtype.options, function (option) {
      const fits = has(option, "data-classes", assetClass);
      option.hidden = !fits;
      option.disabled = !fits;
      first = first || (fits ? option.value : null);
    });
    if (subtype.selectedOptions.length === 0 || subtype.selectedOptions[0].disabled) {
      subtype.value = first;
    }
    const model = control(form, "model");
    if (propose && form.getAttribute("data-propose") === "1") {
      const series = control(form, "series_id");
      if (assetClass === "real_estate") {
        model.value = series && series.options.length > 1 ? "index" : "none";
      } else if (assetClass === "vehicle" && subtype.value !== "boat") {
        model.value = "age_table";
      } else {
        model.value = "fixed_rate";
      }
    }
    form.querySelectorAll("[data-model]").forEach(function (node) {
      toggle(node, node.getAttribute("data-model") === model.value);
    });
  }

  function syncLoan(form) {
    const system = control(form, "system").value;
    const rateType = control(form, "rate_type");
    const dayCount = control(form, "day_count");
    const frequency = control(form, "frequency");
    // The US systems are monthly 30/360; the fixed one has a fixed rate, the ARM a mixed one.
    if (system === "us_fixed" || system === "us_arm") {
      frequency.value = "monthly";
      dayCount.value = "30_360";
      rateType.value = system === "us_arm" ? "mixed" : "fixed";
    }
    form.querySelectorAll("[data-rate], [data-system]").forEach(function (node) {
      let show = true;
      if (node.hasAttribute("data-rate")) {
        show = has(node, "data-rate", rateType.value);
      }
      if (node.hasAttribute("data-system")) {
        show = show && node.getAttribute("data-system") === system;
      }
      if (node.hasAttribute("data-not-system")) {
        show = show && node.getAttribute("data-not-system") !== system;
      }
      toggle(node, show);
    });
  }

  function syncEvent(form) {
    const kind = control(form, "kind").value;
    form.querySelectorAll("[data-event]").forEach(function (node) {
      toggle(node, has(node, "data-event", kind));
    });
    const day = eventDays.get(form);
    const known = kind === "prepayment" && day && day.date === control(form, "on_date").value;
    // Between two payments, and unless it repays the whole loan, the bank chooses when to charge
    // the interest up to the date.
    const amount = control(form, "amount");
    const all = known && Number(window.caudal.decimalText(amount, amount.value.trim())) === Number(day.outstanding);
    toggle(form.querySelector("[data-event-interest]"), Boolean(known && !day.on_payment_date && !all));
    form.querySelector("[data-event-outstanding]").disabled = !(known && Number(day.outstanding) > 0);
  }

  const eventDays = new WeakMap(); // form -> what is owed on its date

  function askDay(form) {
    const day = control(form, "on_date").value;
    if (!/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(day)) {
      return;
    }
    fetch(window.caudal.basePath + "/loans/" + encodeURIComponent(form.getAttribute("data-loan-id")) +
      "/events/day.json?date=" + day, { headers: { "Accept": "application/json" }, credentials: "same-origin" })
      .then(function (response) { return response.ok ? response.json() : null; })
      .then(function (data) {
        if (data && control(form, "on_date").value === data.date) {
          eventDays.set(form, data);
          syncEvent(form);
        }
      }).catch(function () { /* the form still works without it */ });
  }

  document.addEventListener("click", function (event) {
    const button = event.target instanceof Element ? event.target.closest("[data-event-outstanding]") : null;
    if (button) {
      const form = button.closest("form");
      const amount = control(form, "amount");
      amount.value = window.caudal.localDecimal(eventDays.get(form).outstanding);
      amount.dispatchEvent(new Event("change", { bubbles: true }));
    }
  });

  function syncAll() {
    document.querySelectorAll("form.wealth-asset-form").forEach(function (form) { syncAsset(form, true); });
    document.querySelectorAll("form.wealth-loan-form").forEach(syncLoan);
    document.querySelectorAll("form.wealth-event-form").forEach(syncEvent);
  }

  document.addEventListener("change", function (event) {
    const target = event.target instanceof Element ? event.target : null;
    const form = target ? target.closest("form") : null;
    if (!form) {
      return;
    }
    if (form.classList.contains("wealth-asset-form")) {
      syncAsset(form, target.name === "asset_class" || target.name === "subtype");
    } else if (form.classList.contains("wealth-loan-form")) {
      if (target.name === "first_payment_on") {
        proposeMonthEnd(form, target.value);
      }
      syncLoan(form);
    } else if (form.classList.contains("wealth-event-form")) {
      if (target.name === "on_date") {
        askDay(form);
      }
      syncEvent(form);
    }
  });
  syncAll();

  // a first payment on the last day of a month proposes "every payment on the last day"
  function proposeMonthEnd(form, value) {
    const box = form.querySelector('input[name="month_end"]');
    const parts = /^([0-9]{4})-([0-9]{2})-([0-9]{2})$/.exec(value || "");
    if (!box || !parts) {
      return;
    }
    const last = new Date(Date.UTC(Number(parts[1]), Number(parts[2]), 0)).getUTCDate();
    box.checked = Number(parts[3]) === last;
  }

  /* ---------------------------------------------------------------- previews before saving */
  // The preview routes write nothing. Everything they answer is written with textContent.
  const sent = new WeakMap(); // only the answer to the last request of a panel is shown

  function node(tag, text, cls) {
    const el = document.createElement(tag);
    el.textContent = text;
    if (cls) {
      el.className = cls;
    }
    return el;
  }

  function t(key) { return window.caudal.t(key); }

  function amount(value, currency) {
    return value === null || value === undefined ? "-" : window.caudalChart.money(value, currency);
  }

  function percent(value) {
    if (value === null || value === undefined) {
      return "-";
    }
    // display only: the figures are decimal strings everywhere else
    return new Intl.NumberFormat(window.caudal.locale, { minimumFractionDigits: 2, maximumFractionDigits: 4 })
      .format(Number(value)) + " %";
  }

  function day(value) { return value ? window.caudalChart.dateLabel(value) : "-"; }

  function signed(value, text) { return Number(value) > 0 ? "+" + text : text; }

  function facts(rows) {
    const list = node("dl", "", "facts");
    rows.forEach(function (row) {
      list.appendChild(node("dt", row[0]));
      list.appendChild(node("dd", row[1]));
    });
    return list;
  }

  const CAPS = { floor: "cap_floor", ceiling: "cap_ceiling", initial_cap: "cap_initial",
    periodic_cap: "cap_periodic", lifetime_cap: "cap_lifetime" };

  const RENDER = {
    loan: function (d, ccy) {
      const first = d.first || {};
      return [facts([
        [t("pv_first_due"), day(first.due)],
        [t("pv_first_payment"), amount(first.payment, ccy)],
        [t("pv_first_interest"), amount(first.interest, ccy)],
        [t("pv_first_principal"), amount(first.principal, ccy)],
        [t("pv_payments"), String(d.installments)],
        [t("pv_last_due"), day(d.last_due)],
        [t("pv_total_interest"), amount(d.total_interest, ccy)],
        [t("pv_total_payments"), amount(d.total_payments, ccy)]
      ])];
    },
    rate: function (d, ccy) {
      const out = [facts([
        [t("pv_rate"), percent(d.rate_pct)],
        [t("pv_raw_rate"), percent(d.raw_rate_pct)],
        [t("pv_payment_before"), amount(d.payment_before, ccy)],
        [t("pv_payment_after"), amount(d.payment_after, ccy)],
        [t("pv_interest_before"), amount(d.total_interest_before, ccy)],
        [t("pv_interest_after"), amount(d.total_interest_after, ccy)]
      ])];
      (d.caps_applied || []).forEach(function (cap) {
        out.push(node("p", t(CAPS[cap] || cap), "help"));
      });
      return out;
    },
    event: function (d, ccy) {
      const before = d.before || {};
      const after = d.after || {};
      const diff = d.diff || {};
      return prepayment(d.prepayment, ccy).concat([facts([
        [t("pv_interest_diff"), signed(diff.interest, amount(diff.interest, ccy))],
        [t("pv_term_diff"), signed(diff.installments, String(diff.installments))],
        [t("pv_months_diff"), signed(diff.months, String(diff.months))],
        [t("pv_payment_diff"), signed(diff.payment, amount(diff.payment, ccy))],
        [t("pv_payment_before"), amount(before.payment, ccy)],
        [t("pv_payment_after"), amount(after.payment, ccy)],
        [t("pv_last_due_before"), day(before.last_due)],
        [t("pv_last_due_after"), day(after.last_due)],
        [t("pv_interest_left_before"), amount(before.interest_remaining, ccy)],
        [t("pv_interest_left_after"), amount(after.interest_remaining, ccy)]
      ])]);
    }
  };

  // What an early repayment costs on its day and in the next payment.
  function prepayment(p, ccy) {
    if (!p) {
      return [];
    }
    const rows = [[t("pv_reduced"), amount(p.principal, ccy)]];
    if (!p.on_payment_date) {
      rows.push([t("pv_accrued"), amount(p.accrued, ccy)]);
    }
    rows.push([t("pv_fee"), amount(p.fee, ccy)], [t("pv_charge"), amount(p.charge, ccy)]);
    if (p.next) {
      rows.push([t("pv_next_payment"), amount(p.next.payment, ccy) + " (" + day(p.next.due) + ")"]);
      const parts = p.on_payment_date ? null : p.next.parts;
      rows.push([t("pv_next_interest"), amount(p.next.interest, ccy) + (parts && Number(parts[0]) !== 0 ?
        " = " + amount(parts[0], ccy) + " + " + amount(parts[1], ccy) : "")]);
    }
    const out = [facts(rows)];
    if (p.cancels) {
      out.unshift(node("p", t("pv_cancels"), "help"));
    } else if (p.next && !p.on_payment_date && p.next.parts && Number(p.next.parts[0]) !== 0) {
      out.push(node("p", t("pv_parts"), "help"));
    }
    return out;
  }

  function previewPath(kind, loanId) {
    if (kind === "loan") {
      return "/loans/preview";
    }
    return "/loans/" + encodeURIComponent(loanId) + (kind === "rate" ? "/rates/preview" : "/events/preview");
  }

  function preview(box, asked) {
    const form = box.closest("form");
    const out = box.querySelector("[data-preview-out]");
    if (!form.checkValidity()) {
      out.replaceChildren();
      if (asked) {
        form.reportValidity();
      }
      return;
    }
    const kind = box.getAttribute("data-preview");
    const body = window.caudal.formData(form);
    delete body.csrf_token;
    if (kind === "loan" && box.hasAttribute("data-loan-id")) {
      body.loan_id = box.getAttribute("data-loan-id");
    }
    const turn = (sent.get(box) || 0) + 1;
    sent.set(box, turn);
    post(previewPath(kind, box.getAttribute("data-loan-id")), body).then(function (data) {
      if (sent.get(box) !== turn) {
        return;
      }
      const parts = [node("p", t("pv_title"), "preview-title")];
      RENDER[kind](data, data.currency || box.getAttribute("data-currency")).forEach(function (part) {
        parts.push(part);
      });
      (data.warnings || []).forEach(function (code) {
        parts.push(node("p", window.caudal.error(code), "alert alert-warning"));
      });
      if ((data.link_conflicts || []).length) {
        parts.push(node("p", window.caudal.error("E_LOAN_LINK_CONFLICT"), "alert alert-warning"));
      }
      out.replaceChildren.apply(out, parts);
    }).catch(function (error) {
      if (sent.get(box) === turn) {
        out.replaceChildren(node("p", window.caudal.error(error.message, error.answer), "alert alert-error"));
      }
    });
  }

  document.addEventListener("click", function (event) {
    const button = event.target instanceof Element ? event.target.closest("[data-preview-run]") : null;
    if (button) {
      preview(button.closest("[data-preview]"), true);
    }
  });

  // Recalculated when a field changes, once the form is complete.
  document.addEventListener("change", function (event) {
    const form = event.target instanceof Element ? event.target.closest("form") : null;
    const box = form ? form.querySelector("[data-preview]") : null;
    if (box) {
      preview(box, false);
    }
  });

  /* ---------------------------------------------------------------- movements of an event */
  const chooser = document.querySelector("form[data-event-sum]");
  if (chooser) {
    const cents = function (text) { return Math.round(Math.abs(Number(text)) * 100); };
    // of an expense, what was given back is taken off
    const paid = chooser.hasAttribute("data-net") ?
      function (text) { return -Math.round(Number(text) * 100); } : cents;
    const addUp = function () {
      let sum = 0;
      const marked = chooser.querySelectorAll("input[data-amount]:checked");
      marked.forEach(function (box) { sum += paid(box.getAttribute("data-amount")); });
      const rest = cents(chooser.getAttribute("data-event-sum")) - sum;
      const currency = chooser.getAttribute("data-currency");
      chooser.querySelector("[data-sum-marked]").textContent = amount((sum / 100).toFixed(2), currency);
      chooser.querySelector("[data-sum-rest]").textContent = amount((Math.abs(rest) / 100).toFixed(2), currency);
      chooser.querySelector("[data-sum-missing]").hidden = rest < 0;
      chooser.querySelector("[data-sum-over]").hidden = rest >= 0;
      chooser.querySelector('button[type="submit"]').disabled = marked.length === 0;
    };
    chooser.addEventListener("change", addUp);
    addUp();
  }

  // What a change of the loan did besides being saved is told before the page is loaded again.
  document.addEventListener("caudal:done", function (event) {
    const form = event.detail.form;
    const codes = event.detail.data && event.detail.data.warnings;
    if (!codes || !codes.length || !form.matches(".wealth-event-form, .wealth-loan-form")) {
      return;
    }
    event.preventDefault();
    const told = node("div", "", "alert alert-warning");
    told.setAttribute("role", "alert");
    told.tabIndex = -1;
    codes.forEach(function (code) { told.appendChild(node("p", window.caudal.error(code))); });
    const button = node("button", t("open_expenses"), "btn btn-secondary");
    button.type = "button";
    button.addEventListener("click", function () {
      window.location.hash = "#tab-costs";
      window.location.reload();
    });
    told.appendChild(button);
    form.replaceChildren(told);
    told.focus();
  });

  /* ---------------------------------------------------------------- tabs */
  const tabs = document.querySelector("[data-tabs]");
  if (tabs) {
    const links = Array.prototype.slice.call(tabs.querySelectorAll('a[href^="#"]'));
    const select = function () {
      let id = window.location.hash.slice(1);
      if (!links.some(function (a) { return a.hash === "#" + id; })) {
        id = links[0].hash.slice(1);
      }
      links.forEach(function (a) {
        const on = a.hash === "#" + id;
        if (on) {
          a.setAttribute("aria-current", "page");
        } else {
          a.removeAttribute("aria-current");
        }
        document.getElementById(a.hash.slice(1)).hidden = !on;
      });
    };
    window.addEventListener("hashchange", select);
    select();
  }

  /* ---------------------------------------------------------------- index search */
  const search = document.getElementById("index-search");
  const results = document.getElementById("index-results");

  function cell(row, tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    row.appendChild(node);
    return node;
  }

  function showCandidates(source, list) {
    results.replaceChildren();
    if (!list.length) {
      const empty = document.createElement("p");
      empty.className = "empty";
      empty.textContent = window.caudal.t("no_series");
      results.appendChild(empty);
      return;
    }
    const table = document.createElement("table");
    table.className = "data";
    const head = table.createTHead().insertRow();
    ["series_name", "series_code", "series_last", "series_action"].forEach(function (key) {
      cell(head, "th", window.caudal.t(key)).setAttribute("scope", "col");
    });
    const body = table.createTBody();
    list.forEach(function (c) {
      const row = body.insertRow();
      cell(row, "th", c.name).setAttribute("scope", "row");
      cell(row, "td", c.code);
      cell(row, "td", c.last_value === undefined || c.last_value === null ? "-" :
        c.last_value + " (" + window.caudalChart.dateLabel(c.last_on || c.last_date || "") + ")");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn btn-primary btn-sm";
      button.textContent = window.caudal.t("confirm_series");
      button.setAttribute("data-source", source);
      button.setAttribute("data-code", c.code);
      cell(row, "td", "").appendChild(button);
    });
    const wrap = document.createElement("div");
    wrap.className = "table-wrap";
    wrap.tabIndex = 0;
    wrap.appendChild(table);
    results.appendChild(wrap);
  }

  function post(path, payload) {
    return fetch(window.caudal.basePath + path, {
      method: "POST",
      headers: { "Accept": "application/json", "Content-Type": "application/json",
        "X-CSRF-Token": window.caudal.csrfToken() },
      body: JSON.stringify(payload),
      credentials: "same-origin",
    }).then(function (response) {
      return response.json().then(function (data) {
        if (!response.ok) {
          const failed = new Error(data.error || "");
          failed.answer = data;
          throw failed;
        }
        return data;
      });
    });
  }

  if (search && results) {
    search.addEventListener("submit", function (event) {
      event.preventDefault();
      const source = control(search, "source").value;
      post("/indices/search", { source: source, q: control(search, "q").value })
        .then(function (data) { showCandidates(source, data.candidates || data.items || []); })
        .catch(function (error) { window.caudal.notify("error", window.caudal.error(error.message)); });
    });
    results.addEventListener("click", function (event) {
      const button = event.target instanceof Element ? event.target.closest("button[data-code]") : null;
      if (!button) {
        return;
      }
      post("/indices/confirm", { source: button.getAttribute("data-source"), code: button.getAttribute("data-code") })
        .then(function (data) { window.caudal.navigate("/indices/" + encodeURIComponent(String(data.id))); })
        .catch(function (error) { window.caudal.notify("error", window.caudal.error(error.message)); });
    });
  }
})();
