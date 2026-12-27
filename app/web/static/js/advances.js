/* Movements screen: «Assign to an advance» sends the rows ticked in the page to an advance that
   exists or to a new one. The list is replaced by HTMX, so the listeners are on the document. */
(function () {
  "use strict";

  var base = document.body.getAttribute("data-base-path") || "";

  function form() { return document.getElementById("advance-form"); }

  function chosen() {
    return Array.prototype.slice.call(
      document.querySelectorAll('input[type="checkbox"][name="ids[]"][form="bulk-form"]:checked'));
  }

  // A new advance needs a name; one that exists has it already.
  function show() {
    var f = form();
    if (!f) { return; }
    var select = f.querySelector("[data-advance-choice]");
    var isNew = !select || select.value === "";
    var fields = f.querySelector("[data-advance-new]");
    fields.hidden = !isNew;
    fields.querySelectorAll("input").forEach(function (el) { el.disabled = !isNew; });
    f.setAttribute("action", base + "/advances" + (isNew ? "" : "/" + encodeURIComponent(select.value) + "/items"));
  }

  document.addEventListener("change", function (ev) {
    if (ev.target instanceof Element && ev.target.hasAttribute("data-advance-choice")) { show(); }
  });

  // before the handler that sends the form as JSON
  document.addEventListener("submit", function (ev) {
    var f = ev.target;
    if (f !== form()) { return; }
    f.querySelectorAll("[data-advance-id]").forEach(function (el) { el.remove(); });
    var rows = chosen();
    if (!rows.length) {
      ev.preventDefault();
      ev.stopImmediatePropagation();
      window.caudal.notify("error", f.getAttribute("data-none"));
      return;
    }
    rows.forEach(function (box, i) {
      var el = document.createElement("input");
      el.type = "hidden";
      el.name = "ids." + i;
      el.value = box.value;
      el.setAttribute("data-advance-id", "");
      f.appendChild(el);
    });
  }, true);

  document.addEventListener("htmx:afterSettle", show);
  show();
})();
