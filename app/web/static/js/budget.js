/* Budget of the month (SPEC 16.3.14): the panel of a category, the amounts of a normal month and
   the water that spills. Plain DOM code. The figures shown while an amount moves are only a
   preview: what is sent is the amount, and the server computes the month again. Nothing that comes
   from the data is written as HTML; sizes are attributes of an SVG. */
(function () {
  "use strict";

  var locale = document.body.getAttribute("data-locale") || "en";
  var whole = new Intl.NumberFormat(locale, { maximumFractionDigits: 0, useGrouping: "always" });
  var texts = {};
  var node = document.getElementById("budget-i18n");
  if (node) { try { texts = JSON.parse(node.textContent || "{}"); } catch (_e) { texts = {}; } }

  function each(root, selector, fn) { Array.prototype.forEach.call(root.querySelectorAll(selector), fn); }

  function say(key, values) {
    return String(texts[key] || key).replace(/\{(\w+)\}/g, function (all, name) {
      return values && values[name] !== undefined ? values[name] : all;
    });
  }

  function money(value, symbol) {
    var n = Math.round(value);
    return (n < 0 ? "−" : "") + whole.format(Math.abs(n)) + " " + symbol;
  }

  /* What the server sent is kept to the cent until the amount is touched. */
  function read(input) {
    var text = window.caudal.decimalText(input, input.value.trim());
    if (text === "") { return 0; }
    var value = Number(text);
    return Number.isFinite(value) && value >= 0 ? value : null;
  }

  function write(value) { return Number(value.toFixed(2)); }

  /* An amount with its hidden exact value, its field and its slider. */
  function amount(root, changed) {
    var exact = root.querySelector("[data-exact]");
    var field = root.querySelector("[data-amount]");
    var slider = root.querySelector("[data-slider]");
    var value = Number(exact ? exact.value : 0);
    function set(next, from) {
      value = Math.max(0, write(next));
      exact.value = String(value);
      each(root, 'input[type="hidden"][disabled]', function (el) { el.disabled = false; });
      if (from !== "field") { field.value = window.caudal.localDecimal(String(value)); }
      if (from !== "slider") { slider.value = String(value); }
      field.removeAttribute("aria-invalid");
      changed();
    }
    if (field) {
      field.addEventListener("input", function () {
        var next = read(field);
        if (next === null) {
          field.setAttribute("aria-invalid", "true");
          exact.value = field.value; // the server says what is wrong with it
          return;
        }
        set(next, "field");
      });
      slider.addEventListener("input", function () { set(Number(slider.value), "slider"); });
    }
    return { get: function () { return value; }, set: set };
  }

  /* ------------------------------------------------------------------ one line of the month */

  function worst(plan, pace) { return plan < 0 ? Math.min(plan, pace) : pace; }

  function panel(root) {
    var d = root.dataset;
    var symbol = d.symbol;
    var plan = Number(d.plan);
    var pace = Number(d.pace);
    var was = Number(d.was);
    var spent = Number(d.spent);
    var one = d.kind === "one_off";
    var sign = d.direction === "income" ? -1 : 1;
    var effect = root.querySelector("[data-effect]");
    var history = root.querySelector("[data-history]");
    var chosen = root.querySelector("[data-exact]") ? amount(root, show) : null;

    function result(value) {
      var change = (was - value) * sign; // more saved
      if (!one) { return plan + change; }
      return worst(plan + change, pace + Math.max(was, spent) - Math.max(value, spent));
    }

    function over(value) {
      var n = 0;
      each(history, "rect[data-value]", function (bar) { if (Number(bar.dataset.value) > value) { n += 1; } });
      var with_ = { amount: money(value, symbol), n: String(n) };
      return say(n === 0 ? "none_over" : n === 1 ? "one_over" : "some_over", with_);
    }

    function show() {
      var value = chosen ? chosen.get() : was;
      if (effect) {
        var change = (was - value) * sign;
        var saving = result(value);
        var moved = Math.abs(change) >= 0.005;
        var yearly = !one && d.when === "current";
        var title;
        var line;
        if (!one && !moved) {
          title = say("month_saving", { amount: money(saving, symbol) });
          line = history && d.direction === "expense" ? over(value) : say("move");
        } else if (saving < 0) {
          title = say("out", { amount: money(-saving, symbol) });
          line = say(one ? "spent_over" : "plan_over");
        } else {
          title = say((change > 0 ? "more" : "less") + (yearly ? "_month" : ""), { amount: money(Math.abs(change), symbol) });
          line = say(yearly ? "year" : "month_saving", { year: money(Math.abs(change) * 12, symbol), amount: money(saving, symbol) });
        }
        effect.firstElementChild.textContent = title;
        effect.lastElementChild.textContent = line;
        effect.classList.toggle("is-bad", saving < 0 && (one || moved));
        effect.classList.toggle("is-good", !one && moved && saving >= 0 && change > 0);
      }
      if (history) {
        var area = Number(history.dataset.area);
        var y = area - Math.min(1, value / Number(history.dataset.top)) * area;
        var line_ = history.querySelector("[data-line]");
        line_.setAttribute("y1", y.toFixed(1));
        line_.setAttribute("y2", y.toFixed(1));
        each(history, "rect[data-value]", function (bar) {
          bar.classList.toggle("is-saved", !!chosen && sign > 0 && Number(bar.dataset.value) > value);
        });
      }
    }

    each(root, "[data-step]", function (button) {
      button.addEventListener("click", function () { chosen.set(chosen.get() + Number(button.dataset.step)); });
    });
    each(root, "[data-set]", function (button) {
      button.addEventListener("click", function () { chosen.set(Number(button.dataset.set)); });
    });
    var month = root.querySelector("[data-panel-month]");
    if (month) { // the page of the month where the item is
      month.addEventListener("change", function () {
        root.querySelector("form").setAttribute("data-redirect", "/budget/" + month.value);
      });
    }
    show();
  }

  var dialog = document.getElementById("budget-panel");
  if (dialog) {
    var opener = null;
    document.addEventListener("click", function (ev) {
      var link = ev.target.closest ? ev.target.closest('[hx-target="#budget-panel"]') : null;
      if (link) { opener = link; }
    });
    document.addEventListener("htmx:afterSwap", function (ev) {
      if (ev.target !== dialog) { return; }
      var root = dialog.querySelector("[data-budget-panel]");
      if (!root) { return; }
      panel(root);
      if (!dialog.open) { dialog.showModal(); }
      dialog.scrollTop = 0;
    });
    dialog.addEventListener("click", function (ev) {
      if (ev.target === dialog || (ev.target.closest && ev.target.closest("[data-close-panel]"))) { dialog.close(); }
    });
    dialog.addEventListener("close", function () { if (opener) { opener.focus(); } });
  }
  each(document, "main [data-budget-panel]", function (root) { if (!dialog || !dialog.contains(root)) { panel(root); } });

  /* ------------------------------------------------------------------ the amounts of a normal month */

  function drawFlow(svg, income, expense, label) {
    var top = Math.max(income, expense, 1);
    var share = function (v) { return (Math.max(0, v) / top * 100).toFixed(2) + "%"; };
    var spent = Math.min(income, expense);
    var short_ = expense > income;
    var part = function (name) { return svg.querySelector('[data-part="' + name + '"]'); };
    part("spent").setAttribute("width", share(spent));
    part("saved").setAttribute("x", share(spent));
    part("saved").setAttribute("width", short_ ? "0" : share(income - spent));
    part("out").setAttribute("x", share(spent));
    part("out").setAttribute("width", short_ ? share(expense - spent) : "0");
    var limit = svg.querySelector(".limit");
    limit.toggleAttribute("hidden", !short_);
    var at = income / top * 100;
    each(limit, "line", function (el) { el.setAttribute("x1", share(income)); el.setAttribute("x2", share(income)); });
    each(limit, "text", function (el) {
      el.setAttribute("x", share(income));
      el.setAttribute("dx", at >= 45 ? "-7" : "7");
      el.setAttribute("text-anchor", at >= 45 ? "end" : "start");
      el.textContent = label;
    });
  }

  each(document, "[data-adjust]", function (page) {
    var symbol = page.dataset.symbol;
    var total = page.querySelector("[data-total]");
    var detail = page.querySelector("[data-total-line]");
    var svg = page.querySelector(".budget-flow");
    var rows = [];

    function sum(group) {
      return rows.reduce(function (t, r) { return t + (group(r) ? r.value.get() : 0); }, 0);
    }

    function show() {
      var income = sum(function (r) { return r.group === "income"; });
      var expense = sum(function (r) { return r.group !== "income"; });
      var saving = income - expense;
      var values = { income: money(income, symbol), expense: money(expense, symbol), year: money(Math.abs(saving) * 12, symbol) };
      total.textContent = say(saving < 0 ? "total_short" : "total_saves", { amount: money(Math.abs(saving), symbol) });
      detail.textContent = say(saving < 0 ? "total_short_line" : "total_saves_line", values);
      svg.setAttribute("aria-label", detail.textContent);
      drawFlow(svg, income, expense, say("income_is", { amount: money(income, symbol) }));
    }

    each(page, "[data-row]", function (el) {
      rows.push({ group: el.dataset.group, usual: Number(el.dataset.usual), value: amount(el, show) });
    });
    show();

    var goal = page.querySelector("[data-goal]");
    if (!goal) { return; }
    function spread() {
      var wanted = read(goal);
      if (wanted === null || goal.value.trim() === "") { goal.focus(); return; }
      var income = sum(function (r) { return r.group === "income"; });
      var fixed = sum(function (r) { return r.group === "fixed" || r.group === "rest"; });
      var daily = sum(function (r) { return r.group === "daily"; });
      var room = income - wanted - fixed;
      if (room < 0) { window.caudal.notify("info", say("goal_impossible")); }
      var factor = daily > 0 ? Math.max(0, room) / daily : 0;
      rows.forEach(function (r) { if (r.group === "daily") { r.value.set(Math.floor(r.value.get() * factor)); } });
    }
    page.querySelector("[data-spread]").addEventListener("click", spread);
    goal.addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); spread(); } });
    page.querySelector("[data-usual-all]").addEventListener("click", function () {
      rows.forEach(function (r) { if (r.group === "daily") { r.value.set(r.usual); } });
    });
  });

  /* ------------------------------------------------------------------ the water that spills */

  function shape(name, attributes, parent) {
    // the glasses are drawn by the page: the namespace is theirs
    var el = document.createElementNS(document.querySelector("svg").namespaceURI, name);
    Object.keys(attributes).forEach(function (k) { el.setAttribute(k, String(attributes[k])); });
    if (parent) { parent.appendChild(el); }
    return el;
  }

  // It bulges over the rim, runs down the walls and pools at the base, as far as the excess goes.
  function pour(tile) {
    var W = tile.offsetWidth;
    var H = tile.offsetHeight;
    if (!W || !H) { return; }
    var r = Math.min(1, Number(tile.dataset.excess) || 0);
    var X = 24;
    var Y = 16;
    var R = X + W;
    var B = Y + H;
    function f(n) { return Number(n).toFixed(1); }
    // thin film above, heavier drop at the tip; at the base it follows the corner into the pool
    function run(x, d, len, w) {
      var y = Y + len;
      function k(a, b) { return f(x + d * a) + " " + f(b); }
      if (y > B - 26) {
        return "M" + k(-6, Y - 3) + "C" + k(w * 0.6, Y - 5) + " " + k(w, Y + 1) + " " + k(w * 0.8, Y + 16) +
          "C" + k(w * 0.5, Y + H * 0.3) + " " + k(w * 0.95, Y + H * 0.45) + " " + k(w * 0.6, Y + H * 0.62) +
          "C" + k(w * 0.45, Y + H * 0.8) + " " + k(w * 0.6, B - 14) + " " + k(w + 1, B - 5) +
          "C" + k(w + 2, B - 1) + " " + k(w + 3, B) + " " + k(w + 3, B + 2) + "L" + k(-22, B + 4) + "L" + k(-18, B - 1) +
          "C" + k(-6, B - 1) + " " + k(-1, B - 7) + " " + k(-1, B - 19) + "L" + k(-1, Y + 6) + "Z";
      }
      return "M" + k(-6, Y - 3) + "C" + k(w * 0.6, Y - 5) + " " + k(w, Y + 1) + " " + k(w * 0.75, Y + 13) +
        "C" + k(w * 0.35, Y + len * 0.45) + " " + k(w * 0.4, Y + len * 0.62) + " " + k(w * 0.55, y - 13) +
        "C" + k(w * 1.05, y - 6) + " " + k(w * 1.05, y + 3) + " " + k(w * 0.3, y + 3) +
        "C" + k(-1, y + 3) + " " + k(-1.5, y - 3) + " " + k(-1, y - 12) + "L" + k(-1, Y + 6) + "Z";
    }
    var lip = "M" + (X - 1) + " " + (Y + 5) + "C" + (X - 6) + " " + (Y + 1) + " " + (X - 4) + " " + (Y - 4) + " " + (X + 5) + " " + (Y - 5) +
      "C" + f(X + W * 0.3) + " " + (Y - 8) + " " + f(X + W * 0.66) + " " + (Y - 7.4) + " " + (R - 5) + " " + (Y - 5) +
      "C" + (R + 4) + " " + (Y - 4) + " " + (R + 6) + " " + (Y + 1) + " " + (R + 1) + " " + (Y + 5) +
      "C" + f(X + W * 0.8) + " " + (Y + 1.5) + " " + f(X + W * 0.25) + " " + (Y + 2) + " " + (X - 1) + " " + (Y + 5) + "Z";
    var left = 24 + r * (H - 24);
    var right = 15 + r * r * (H - 12);
    var q = 5 + r * 8;
    var full = Y + left > B - 26;
    var pool = "M" + f(X - q) + " " + (B + 2) + "C" + f(X - q + 2) + " " + (B - 3) + " " + (X + 6) + " " + (B - 5) + " " + f(X + W * 0.25) + " " + (B - 4) +
      "L" + f(X + W * 0.8) + " " + (B - 4) + "C" + (R - 4) + " " + (B - 5) + " " + f(R + q * 0.5) + " " + (B - 3) + " " + f(R + q * 0.6) + " " + (B + 1) +
      "C" + f(R + q * 0.6) + " " + (B + 6) + " " + f(X + W * 0.86) + " " + (B + 5) + " " + f(X + W * 0.74) + " " + (B + 7) +
      "C" + f(X + W * 0.6) + " " + (B + 10) + " " + f(X + W * 0.44) + " " + (B + 6) + " " + f(X + W * 0.3) + " " + (B + 8.5) +
      "C" + f(X + W * 0.14) + " " + (B + 11) + " " + f(X - q - 2) + " " + (B + 9) + " " + f(X - q) + " " + (B + 2) + "Z";
    var wet = r > 0.12;

    function layer(name) {
      return shape("svg", { "class": "budget-spill " + name, width: W + 48, height: H + 38, viewBox: "0 0 " + (W + 48) + " " + (H + 38), "aria-hidden": "true", focusable: "false" });
    }
    each(tile, ".budget-spill", function (old) { old.parentNode.removeChild(old); });
    if (wet) {
      var under = layer("budget-pool");
      shape("ellipse", { "class": "shadow", cx: f(X + W / 2), cy: B + 8, rx: f(W / 2 + q * 0.7), ry: 4 }, under);
      if (!full) { shape("path", { "class": "drop", d: pool }, shape("g", { filter: "url(#budget-wet)" }, under)); }
      tile.insertBefore(under, tile.firstChild);
    }
    var over = layer("");
    var group = shape("g", { filter: "url(#budget-wet)" }, over);
    shape("path", { "class": "drop", d: lip }, group);
    if (full) { shape("path", { "class": "drop", d: pool }, group); }
    shape("path", { "class": "drop", d: run(X, -1, left, 6) }, group);
    shape("path", { "class": "drop", d: run(R, 1, right, 5.5) }, group);
    if (wet && left < H - 26) { shape("ellipse", { "class": "drop", cx: f(X - 3), cy: f(Y + left + 15), rx: 1.7, ry: 2.4 }, group); }
    if (wet) {
      shape("ellipse", { "class": "run", cx: f(X - 2.6), cy: Y + 10, rx: 1.5, ry: 4 }, over);
      over.style.setProperty("--run", f(left - 22) + "px");
    }
    tile.querySelector(".budget-water").insertAdjacentElement("afterend", over);
  }

  var spilled = document.querySelectorAll(".budget-tile.is-spilled");
  if (spilled.length) {
    if (window.ResizeObserver) {
      var seen = new ResizeObserver(function (entries) { entries.forEach(function (e) { pour(e.target); }); });
      Array.prototype.forEach.call(spilled, function (tile) { seen.observe(tile); });
    } else {
      Array.prototype.forEach.call(spilled, pour);
    }
  }
})();
