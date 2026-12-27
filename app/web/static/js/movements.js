/* Movement lists (also «Uncategorised movements» and «To be reassigned»): selecting the rows of
   the page. Movements screen: the manual form shows only the fields valid for the chosen type, edits a
   row in place, applies the sign of the type to the amounts, selects the rows to pair and
   fills the paired-transfer form. Plain DOM; values travel through form.value / setAttribute. */
(function () {
  "use strict";

  var base = document.body.getAttribute("data-base-path") || "";

  // Sign applied to the entered (positive) amount and units of each type; 0 = as typed.
  var SIGNS = {
    contribution: { amount: 1, units: 0 },
    withdrawal: { amount: -1, units: 0 },
    buy: { amount: -1, units: 1 },
    sell: { amount: 1, units: -1 },
    transfer_in: { amount: 1, units: 1 },
    transfer_out: { amount: -1, units: -1 },
    dividend: { amount: 1, units: 0 },
    interest: { amount: 1, units: 0 },
    fee: { amount: 0, units: 0 },
    tax: { amount: 0, units: 0 },
    adjustment: { amount: 0, units: 0 },
    split: { amount: 0, units: 0 }
  };

  function $(id) { return document.getElementById(id); }

  // ---------------------------------------------------------------- selection of the page
  // Only the rows on screen: a new page or filter brings new, unticked boxes.
  function boxes(form) {
    return Array.prototype.slice.call(document.querySelectorAll('input[type="checkbox"][name="ids[]"][form="' + form.id + '"]'));
  }

  function headerOf(form) {
    return document.querySelector('[data-select-page="' + form.id + '"]');
  }

  function count(form) {
    var all = boxes(form);
    var n = all.filter(function (box) { return box.checked; }).length;
    var header = headerOf(form);
    if (header) {
      header.checked = n > 0 && n === all.length;
      header.indeterminate = n > 0 && n < all.length;
    }
    var line = form.querySelector("[data-selection-count]");
    var text = n === 0 ? line.dataset.none : n === 1 ? line.dataset.one : line.dataset.many.replace("%(n)s", String(n));
    if (line.textContent !== text) { line.textContent = text; }
    var category = form.querySelector('select[name="category_id"]');
    var chosen = category.selectedIndex >= 0 && !(category.required && category.value === "");
    form.querySelectorAll("[data-needs-selection]").forEach(function (button) {
      button.disabled = n === 0 || (button.hasAttribute("data-needs-category") && !chosen);
    });
  }

  function selections() {
    document.querySelectorAll("form[data-selection]").forEach(function (form) {
      if (!form.dataset.ready) {
        form.dataset.ready = "1";
        var header = headerOf(form);
        if (header) { header.hidden = false; header.checked = false; }
        var category = form.querySelector("select[data-unchosen]");
        if (category) {
          // nothing chosen yet, which is not the same as «No category»
          category.selectedIndex = -1;
          if (window.CaudalPicker) { window.CaudalPicker.refresh(category); }
        }
      }
      count(form);
    });
  }

  document.addEventListener("change", function (ev) {
    var el = ev.target;
    if (!(el instanceof Element)) { return; }
    var page = el.getAttribute("data-select-page");
    if (page) {
      boxes($(page)).forEach(function (box) { box.checked = el.checked; });
    }
    var id = page || el.getAttribute("form") || (el.form && el.form.id);
    var form = id && $(id);
    if (form && form.hasAttribute("data-selection")) { count(form); }
  });
  // the mark travels in a field, as the form is sent as JSON; without JavaScript the list
  // has no header box and the buttons stay as they are
  document.addEventListener("click", function (ev) {
    var button = ev.target instanceof Element ? ev.target.closest("[data-mark]") : null;
    var field = button && button.form.querySelector("[data-mark-value]");
    if (field) {
      field.value = button.dataset.mark;
      field.disabled = button.dataset.mark === "";
    }
  });
  document.addEventListener("htmx:afterSettle", selections);
  selections();

  function signed(entry, sign) {
    // Applies the sign to a decimal written as text without converting it to a number.
    var v = window.caudal.decimalText(entry, String(entry.value || "").trim());
    if (v === "") { return ""; }
    var negative = v.charAt(0) === "-";
    var digits = v.replace(/^[+-]/, "");
    if (/^0*\.?0*$/.test(digits)) { return "0"; }
    if (sign === 0) { return (negative ? "-" : "") + digits; }
    return (sign < 0 ? "-" : "") + digits;
  }

  function plain(text, minDecimals) {
    // Shows a stored decimal ("123.4500") without the trailing zeros, keeping minDecimals places.
    var v = String(text || "");
    var dot = v.indexOf(".");
    if (dot === -1 || !/^[+-]?[0-9]*\.[0-9]+$/.test(v)) { return v; }
    var end = v.length;
    while (end > dot + 1 + minDecimals && v.charAt(end - 1) === "0") { end -= 1; }
    var out = v.slice(0, end);
    return out.charAt(out.length - 1) === "." ? out.slice(0, -1) : out;
  }

  var form = $("movement-form");
  if (form) {
    var typeSelect = $("mv-type");
    var mode = $("movement-form-mode");
    var resetButton = $("movement-form-reset");
    var createAction = form.getAttribute("action");

    var applyType = function () {
      var current = typeSelect.value;
      Array.prototype.forEach.call(form.querySelectorAll("[data-types]"), function (group) {
        var visible = group.getAttribute("data-types").split(" ").indexOf(current) !== -1;
        group.hidden = !visible;
        Array.prototype.forEach.call(group.querySelectorAll("input, select, textarea"), function (el) {
          el.disabled = !visible;
        });
      });
      $("mv-description").required = current === "adjustment";
      $("mv-instrument").required = ["buy", "sell", "dividend", "split"].indexOf(current) !== -1;
      $("mv-split-from").required = current === "split";
      $("mv-split-to").required = current === "split";
    };
    typeSelect.addEventListener("change", applyType);
    applyType();

    form.addEventListener("submit", function () {
      var rule = SIGNS[typeSelect.value] || { amount: 0, units: 0 };
      var amountEntry = $("mv-amount-entry");
      var unitsEntry = $("mv-units-entry");
      $("mv-amount").value = amountEntry.disabled ? "0" : signed(amountEntry, rule.amount);
      $("mv-units").value = unitsEntry.disabled ? "" : signed(unitsEntry, rule.units);
      $("mv-amount").disabled = $("mv-amount").value === "";
      $("mv-units").disabled = $("mv-units").value === "";
    });

    var MONEY = ["mv-fee", "mv-tax", "mv-cost", "mv-amount-base", "mv-transfer-value"];
    var fields = {
      "mv-account": "accountId", "mv-date": "tradeDate", "mv-instrument": "instrumentId",
      "mv-currency": "currency", "mv-price": "price", "mv-fee": "fee", "mv-tax": "tax",
      "mv-cost": "costOverride", "mv-transfer-value": "transferValue", "mv-split-from": "splitFrom", "mv-split-to": "splitTo",
      "mv-value-date": "valueDate", "mv-cash-account": "cashAccountId", "mv-amount-base": "amountBase",
      "mv-description": "description", "mv-counterparty": "counterparty"
    };

    // Fields that an applied match locks (SPEC 6.6.5). They stay in the form, so the whole body is
    // still sent; selects cannot be read-only, so a change is undone and the field is marked.
    var LOCKED = ["mv-account", "mv-type", "mv-date", "mv-amount-entry", "mv-currency", "mv-cash-account", "mv-transfer-value"];
    // A linked loan payment locks fewer fields: its date can still change (SPEC 5.13.7).
    var LOAN_LOCKED = ["mv-account", "mv-type", "mv-amount-entry", "mv-currency"];
    var lockedValues = {};
    var setLocked = function (kind) {
      $("movement-linked-note").hidden = kind !== "match";
      $("movement-loan-note").hidden = kind !== "loan";
      var wanted = kind === "match" ? LOCKED : (kind === "loan" ? LOAN_LOCKED : []);
      var note = kind === "loan" ? "movement-loan-note" : "movement-linked-note";
      LOCKED.forEach(function (id) {
        var el = $(id);
        if (!el) { return; }
        if (wanted.indexOf(id) !== -1) {
          lockedValues[id] = el.value;
          if (el.tagName === "SELECT") { el.setAttribute("aria-disabled", "true"); } else { el.readOnly = true; }
          el.classList.add("locked");
          el.setAttribute("aria-describedby", note);
        } else {
          delete lockedValues[id];
          if (el.tagName === "SELECT") { el.removeAttribute("aria-disabled"); } else { el.readOnly = false; }
          el.classList.remove("locked");
          el.removeAttribute("aria-describedby");
        }
      });
    };
    form.addEventListener("change", function (ev) {
      var el = ev.target;
      if (el && lockedValues.hasOwnProperty(el.id) && el.tagName === "SELECT") {
        el.value = lockedValues[el.id];
        applyType();
      }
    });

    var resetForm = function () {
      setLocked("");
      form.reset();
      $("movement-budget").hidden = true;
      $("mv-transfer-value").removeAttribute("data-send-null");
      form.setAttribute("action", createAction);
      $("mv-external-id").disabled = true;
      mode.textContent = mode.getAttribute("data-new");
      resetButton.hidden = true;
      applyType();
    };
    resetButton.addEventListener("click", resetForm);

    document.addEventListener("click", function (ev) {
      var button = ev.target instanceof Element ? ev.target.closest("[data-edit-movement]") : null;
      if (!button) { return; }
      var d = button.dataset;
      form.reset();
      typeSelect.value = d.type;
      applyType();
      Object.keys(fields).forEach(function (id) {
        var raw = d[fields[id]] || "";
        var el = $(id);
        var text = MONEY.indexOf(id) !== -1 || id === "mv-price" ? plain(raw, 2) : raw;
        el.value = el.hasAttribute("data-grouped") ? window.caudal.localDecimal(text) : text;
      });
      if (d.transferValue) {
        $("mv-transfer-value").setAttribute("data-send-null", "");
      } else {
        $("mv-transfer-value").removeAttribute("data-send-null");
      }
      var rule = SIGNS[d.type] || { amount: 0, units: 0 };
      var amount = plain(d.amount, 2);
      var units = plain(d.units || "", 0);
      $("mv-amount-entry").value = window.caudal.localDecimal(rule.amount === 0 ? amount : amount.replace(/^-/, ""));
      $("mv-units-entry").value = window.caudal.localDecimal(rule.units === 0 ? units : units.replace(/^-/, ""));
      var external = $("mv-external-id");
      external.value = d.externalId || "";
      external.disabled = external.value === "";
      form.setAttribute("action", base + "/movements/" + encodeURIComponent(d.id));
      mode.textContent = mode.getAttribute("data-edit").replace("%(id)s", d.id);
      resetButton.hidden = false;
      setLocked(d.linked === "1" ? "match" : (d.loanLinked === "1" ? "loan" : ""));
      // the month of the budget is saved apart: it does not change the movement itself
      $("movement-budget").hidden = false;
      $("mv-budget-month").value = d.budgetMonth || "";
      $("movement-budget-form").setAttribute("action", base + "/movements/" + encodeURIComponent(d.id) + "/budget-month");
      window.caudal.reveal($("movement-form-card"));
      $("movement-form-card").scrollIntoView();
      $("mv-type").focus();
    });
  }

  var transfer = $("transfer-form");
  if (transfer) {
    transfer.addEventListener("submit", function () {
      [["out", -1], ["in", 1]].forEach(function (leg) {
        var prefix = "tf-" + leg[0];
        var units = $(prefix + "-units-entry");
        var cash = $(prefix + "-amount-entry");
        $(prefix + "-units").value = signed(units, leg[1]);
        $(prefix + "-amount").value = signed(cash, leg[1]);
        $(prefix + "-units").disabled = $(prefix + "-units").value === "";
        $(prefix + "-amount").disabled = $(prefix + "-amount").value === "";
      });
    });
  }

  var pair = $("pair-form");
  if (pair) {
    pair.addEventListener("submit", function (ev) {
      var chosen = Array.prototype.filter.call(document.querySelectorAll('input[name="ids[]"]'), function (c) { return c.checked; });
      if (chosen.length !== 2) {
        ev.stopImmediatePropagation();
        ev.preventDefault();
        window.caudal.notify("error", window.caudal.t("pick_two"));
        return;
      }
      $("pair-first").value = chosen[0].value;
      $("pair-second").value = chosen[1].value;
    });
  }
})();
