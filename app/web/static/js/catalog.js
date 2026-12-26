/* Community profile catalog: add a profile (always as not verified) and show the key diff. */
(function () {
  "use strict";
  const C = window.CaudalUI;
  const page = document.querySelector('[data-page="catalog"]');
  if (!C || !page) {
    return;
  }
  const msgs = document.getElementById("tpl-catalog-msgs").content;
  const msg = function (key) {
    return msgs.querySelector('[data-k="' + key + '"]').textContent;
  };

  function verifyLink(id) {
    const a = document.createElement("a");
    a.className = "btn btn-secondary btn-sm";
    a.href = C.base + "/profiles/" + id + "/verify";
    a.textContent = msg("verify");
    return a;
  }

  C.actions["catalog-add"] = function (button) {
    C.guarded(button, async function () {
      const result = await C.api("/profiles/catalog/add", {
        json: { ref: button.dataset.ref, sha256: button.dataset.sha },
      });
      const box = button.parentElement.querySelector(".add-result");
      box.replaceChildren();
      button.hidden = true; // this version is added now
      box.setAttribute("tabindex", "-1");
      box.focus(); // the focused button is gone
      if (!result.created) {
        box.appendChild(C.el("p", { text: msg("same") }));
        return;
      }
      box.appendChild(C.el("p", { text: result.diff ? msg("newer") : msg("created") }));
      if (result.diff) {
        ["added", "removed", "changed"].forEach(function (kind) {
          const keys = result.diff[kind] || [];
          if (keys.length) {
            box.appendChild(C.el("p", { text: msg(kind) + ": " + keys.join(", ") }));
          }
        });
      }
      box.appendChild(verifyLink(result.profile_id));
    });
  };

  C.actions["catalog-check"] = function (button) {
    C.guarded(button, async function () {
      await C.api("/profiles/catalog/check", { json: {} });
      window.location.reload();
    });
  };

  C.actions["catalog-clear"] = function (button) {
    C.guarded(button, async function () {
      await C.api("/profiles/catalog/clear", { json: {} });
      window.location.reload();
    });
  };
})();
