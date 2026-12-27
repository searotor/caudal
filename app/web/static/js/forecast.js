/* Planned item forms: show only the fields that apply and load a row into the edit form.
   Values are set on form controls, never as HTML. */
(function () {
  "use strict";

  function control(form, name) {
    return form.querySelector('[name="' + name + '"]');
  }

  function disableAll(node, off) {
    node.hidden = off;
    node.querySelectorAll("input").forEach(function (input) {
      input.disabled = off; // disabled controls are not sent
    });
  }

  function sync(form) {
    const variable = control(form, "amount_kind").value === "variable";
    form.querySelectorAll("[data-variable]").forEach(function (node) {
      disableAll(node, !variable);
    });
    const months = form.querySelector("[data-months]");
    disableAll(months, control(form, "recurrence").value !== "months");
    const direction = control(form, "direction").value;
    const category = control(form, "category_id");
    Array.prototype.forEach.call(category.options, function (option) {
      const wrong = Boolean(option.dataset.kind) && option.dataset.kind !== direction;
      option.hidden = wrong;
      if (wrong && option.selected) {
        category.value = "";
      }
      // a category with subcategories cannot be chosen; the one an old item has stays, so the
      // server can ask for a subcategory instead of the item losing its category
      option.disabled = wrong || (option.hasAttribute("data-group") && !option.selected);
    });
    const replaces = control(form, "replaces");
    if (replaces) {
      Array.prototype.forEach.call(replaces.options, function (option) {
        const wrong = Boolean(option.dataset.kind) && option.dataset.kind !== direction;
        option.hidden = wrong || (option.value === "keep" && !option.selected);
        option.disabled = wrong;
        if (wrong && option.selected) {
          replaces.value = "";
        }
      });
    }
    if (window.CaudalPicker) {
      window.CaudalPicker.refresh(category);
    }
  }

  document.querySelectorAll("form.item-form").forEach(sync);
  document.addEventListener("change", function (event) {
    const form = event.target instanceof Element ? event.target.closest("form.item-form") : null;
    if (form) {
      sync(form);
    }
  });
  document.addEventListener("htmx:afterSettle", function () {
    document.querySelectorAll("form.item-form").forEach(sync);
  });

  const form = document.getElementById("item-form");
  if (!form) {
    return;
  }
  const createAction = form.getAttribute("action");
  const mode = document.getElementById("item-form-mode");

  function set(name, value) {
    const node = control(form, name);
    if (node) {
      const text = value === null || value === undefined ? "" : String(value);
      node.value = node.hasAttribute("data-grouped") ? window.caudal.localDecimal(text) : text;
    }
  }

  document.addEventListener("click", function (event) {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) {
      return;
    }
    const button = target.closest("[data-item-edit]");
    if (button) {
      const item = JSON.parse(button.getAttribute("data-item-edit"));
      form.reset();
      ["direction", "name", "amount_kind", "amount", "amount_min", "amount_max", "currency", "category_id",
        "account_id", "holder_id", "first_due", "recurrence", "until", "replaces"].forEach(function (name) {
        set(name, item[name]);
      });
      form.querySelectorAll('[name="months[]"]').forEach(function (box) {
        box.checked = item.months.indexOf(Number(box.value)) !== -1;
      });
      control(form, "active").checked = item.active;
      form.setAttribute("action", createAction + "/" + encodeURIComponent(String(item.id)));
      mode.textContent = mode.getAttribute("data-edit");
      window.caudal.reveal(form);
      sync(form);
      form.scrollIntoView();
      control(form, "name").focus();
    } else if (target.closest('[data-reveal-toggle][aria-controls="item-panel"], #item-panel [data-reveal-close]')) {
      form.reset();
      form.setAttribute("action", createAction);
      mode.textContent = mode.getAttribute("data-new");
      sync(form);
    }
  });
})();
