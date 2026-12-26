/* Portfolio Performance and price CSV screens: upload, mapping of the preview and confirm.
 * Discard (and the confirm of a price file) come from imports.js. */
(function () {
  "use strict";
  const C = window.CaudalUI;
  if (!C) {
    return;
  }

  C.submits["file-upload"] = function (form) {
    const button = form.querySelector('button[type="submit"]');
    C.guarded(button, async function () {
      C.notify(C.ui("reading"), "info");
      // the action attribute already carries the ingress prefix, which C.api adds again
      const path = form.getAttribute("action").slice(C.base.length);
      const result = await C.api(path, { form: new FormData(form) });
      C.goto("/import/" + result.batch_id);
    });
  };

  const page = document.querySelector('[data-page="import-batch"]');
  if (!page) {
    return;
  }

  function part(box, role) {
    return box.querySelector('[data-role="' + role + '"]');
  }

  function value(box, role) {
    return part(box, role).value.trim();
  }

  // Each security offers the instruments of its own currency; the matched one is selected.
  const options = document.getElementById("pp-instrument-options");
  page.querySelectorAll("[data-pp-security]").forEach(function (box) {
    const target = part(box, "target");
    options.content.querySelectorAll("option").forEach(function (option) {
      if (option.dataset.currency === box.dataset.currency) {
        target.appendChild(option.cloneNode(true));
      }
    });
    if (box.dataset.match) {
      target.value = box.dataset.match;
    }
    target.addEventListener("change", function () {
      part(box, "new-fields").hidden = target.value !== "new";
    });
  });

  page.querySelectorAll("[data-pp-account]").forEach(function (box) {
    const select = part(box, "institution");
    select.addEventListener("change", function () {
      part(box, "new-institution").hidden = select.value !== "new";
    });
  });

  C.actions["pp-deliveries-all"] = function (button) {
    page.querySelectorAll("[data-pp-delivery]").forEach(function (select) {
      select.value = button.dataset.kind;
    });
  };

  // What is left blank is left out: the server answers with the code of what is missing.
  function mapping() {
    const body = { pp_accounts: {}, pp_securities: {}, pp_deliveries: [] };
    page.querySelectorAll("[data-pp-account]").forEach(function (box) {
      const institution = value(box, "institution");
      const name = value(box, "institution-name");
      if (!institution || (institution === "new" && !name)) {
        return;
      }
      const account = { account_type: value(box, "type"), holders: {} };
      if (institution === "new") {
        account.new_institution = name;
      } else {
        account.institution_id = Number(institution);
      }
      box.querySelectorAll("[data-holder]").forEach(function (input) {
        const share = input.value.trim().replace(",", ".");
        if (share) {
          account.holders[input.dataset.holder] = share;
        }
      });
      body.pp_accounts[box.dataset.ppAccount] = account;
    });
    page.querySelectorAll("[data-pp-security]").forEach(function (box) {
      const target = value(box, "target");
      if (!target) {
        return;
      }
      if (target !== "new") {
        body.pp_securities[box.dataset.ppSecurity] = Number(target);
        return;
      }
      const created = {
        name: value(box, "name"),
        currency: box.dataset.currency,
        kind: value(box, "kind"),
        asset_class: value(box, "asset_class"),
      };
      if (box.dataset.isin) {
        created.isin = box.dataset.isin;
      }
      if (box.dataset.ticker) {
        created.ticker = box.dataset.ticker;
      }
      body.pp_securities[box.dataset.ppSecurity] = created;
    });
    page.querySelectorAll("[data-pp-delivery]").forEach(function (select) {
      if (select.value) {
        const ref = { sheet: Number(select.dataset.sheet), row: Number(select.dataset.ppDelivery) };
        body.pp_deliveries.push([ref, select.value]);
      }
    });
    return body;
  }

  C.actions["pp-confirm"] = function (button) {
    C.guarded(button, async function () {
      const body = mapping();
      body.expected_sha256 = button.dataset.sha;
      await C.api("/import/" + page.dataset.batchId + "/confirm", { json: body });
      C.goto("/import/" + page.dataset.batchId);
    });
  };
})();
