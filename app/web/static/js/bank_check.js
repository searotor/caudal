/* "Accept all the units Caudal calculates" on the check page of an account. What the user typed
   travels with the request and is kept; the figures on screen travel so that the server refuses
   when Caudal no longer computes them. */
(function () {
  "use strict";
  const C = window.CaudalUI;
  if (!C) {
    return;
  }

  // As the form sends them.
  function typed(input) {
    return window.caudal.decimalText(input, input.value.trim());
  }

  C.actions["check-accept"] = function (button) {
    const form = button.closest("form");
    if (!form || !form.reportValidity()) {
      return;
    }
    window.caudal.clearFormError(form); // one notice at a time
    const body = { as_of: form.elements.namedItem("as_of").value, shown: {}, units: {} };
    const cash = form.elements.namedItem("cash");
    if (cash && typed(cash)) {
      body.cash = typed(cash);
    }
    form.querySelectorAll("input[data-computed]").forEach(function (input) {
      const key = input.name.slice("units.".length);
      body.shown[key] = input.dataset.computed;
      if (typed(input)) {
        body.units[key] = typed(input);
      }
    });
    C.guarded(button, async function () {
      let done;
      try {
        done = await C.api("/accounts/" + button.dataset.account + "/check/accept", { json: body });
      } catch (error) {
        window.caudal.markFields(form, error.data && error.data.fields); // the message says "highlighted"
        throw error;
      }
      C.goto("/reconciliation/" + encodeURIComponent(String(done.id)));
    });
  };
})();
