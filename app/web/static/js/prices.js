/* Price sources panel of an instrument: search at a provider, confirm, manual price, review. */
(function () {
  "use strict";
  const C = window.CaudalUI;
  const page = document.querySelector('[data-page="prices"]');
  if (!C || !page) {
    return;
  }
  const iid = page.dataset.instrumentId;
  const $ = function (id) {
    return document.getElementById(id);
  };
  const tpl = $("tpl-prices-msgs");
  const msg = function (key) {
    return tpl.content.querySelector('[data-k="' + key + '"]').textContent;
  };
  let instrumentCurrency = null;
  try {
    instrumentCurrency = JSON.parse($("price-instrument").textContent).currency;
  } catch (_e) {
    instrumentCurrency = null;
  }

  function reload() {
    window.location.reload();
  }

  function sourceCall(provider, changes) {
    return C.api("/prices/" + iid + "/sources", { json: Object.assign({ provider: provider }, changes) });
  }

  C.actions["source-toggle"] = function (button) {
    C.guarded(button, async function () {
      await sourceCall(button.dataset.provider, { enabled: button.dataset.enabled === "true" });
      reload();
    });
  };

  C.actions["source-priority"] = function (button) {
    C.guarded(button, async function () {
      await sourceCall(button.dataset.provider, { priority: Number(button.dataset.priority) });
      reload();
    });
  };

  C.actions["source-remove"] = function (button) {
    if (button.dataset.armed !== "1") {
      button.dataset.armed = "1";
      C.notify(msg("remove_again"), "info");
      return;
    }
    C.guarded(button, async function () {
      await sourceCall(button.dataset.provider, { remove: true });
      reload();
    });
  };

  function showCandidates(provider, list) {
    const box = $("source-candidates");
    const body = box.querySelector("tbody");
    body.replaceChildren();
    if (list.length === 0) {
      C.notify(C.ui("no_candidates"), "info");
    }
    list.forEach(function (c) {
      const mismatch = c.currency && instrumentCurrency && c.currency !== instrumentCurrency;
      const button = C.el("button", { type: "button", class: "btn btn-primary btn-sm", text: msg("confirm") });
      button.dataset.action = "source-confirm";
      button.dataset.provider = provider;
      button.dataset.symbol = c.provider_symbol;
      if (mismatch) {
        button.disabled = true;
        button.setAttribute("title", msg("mismatch"));
      }
      const last = c.last_price ? C.formatAmount(c.last_price.price) + " " + c.last_price.currency + " (" + c.last_price.on + ")" : msg("no_price");
      body.appendChild(
        C.el("tr", {}, [
          C.el("td", {}, [C.el("code", { text: c.provider_symbol })]),
          C.el("td", { text: (c.name || "") + (c.exchange ? " - " + c.exchange : "") }),
          C.el("td", { text: c.currency || "" }),
          C.el("td", { text: last }),
          C.el("td", {}, [button]),
        ])
      );
    });
    box.hidden = false;
  }

  C.submits["source-resolve"] = function () {
    const provider = $("source-provider").value;
    C.guarded($("source-resolve-btn"), async function () {
      const result = await C.api("/prices/" + iid + "/resolve", { json: { provider: provider } });
      showCandidates(provider, result.candidates || []);
    });
  };

  C.actions["source-confirm"] = function (button) {
    C.guarded(button, async function () {
      await C.api("/prices/" + iid + "/sources/confirm", {
        json: { provider: button.dataset.provider, symbol: button.dataset.symbol },
      });
      reload();
    });
  };

  C.submits["price-manual"] = function (form) {
    C.guarded(form.querySelector("button[type=submit]"), async function () {
      await C.api("/prices/manual", {
        json: { instrument_id: Number(iid), on: $("mp-date").value, price: window.caudal.decimalText($("mp-price"), $("mp-price").value.trim()) },
      });
      reload();
    });
  };

  // Past prices from a file (SPEC 16.4.9): the preview, or the profiles that could read it.
  function showProfiles(found) {
    const kind = ["verified", "unverified", "offered"].find(function (k) {
      return found[k].length > 0;
    });
    const shown = { verified: "several" }[kind] || kind || "none";
    const box = $("ph-result");
    box.querySelectorAll("[data-when]").forEach(function (node) {
      node.hidden = node.dataset.when !== shown;
    });
    const list = $("ph-list");
    list.replaceChildren();
    (kind ? found[kind] : []).forEach(function (p) {
      const button = C.el("button", {
        type: "button",
        class: "btn btn-secondary btn-sm",
        text: $("tpl-ph").content.querySelector('[data-k="' + kind + '"]').textContent,
      });
      button.dataset.action = "price-history-" + kind;
      button.dataset.profileId = p.profile_id ? String(p.profile_id) : "";
      button.dataset.ref = p.ref || "";
      button.dataset.sha = p.sha256;
      list.appendChild(C.el("li", {}, [C.el("span", { text: p.name + " " }), button]));
    });
    box.hidden = false;
    box.focus();
  }

  function loadHistory(button, profileId) {
    C.guarded(button, async function () {
      const data = new FormData(document.querySelector('[data-submit="price-history"]'));
      if (profileId) {
        data.set("profile_id", profileId);
      }
      const result = await C.api("/prices/" + iid + "/history", { form: data });
      if (result.batch_id) {
        C.goto("/import/" + result.batch_id + "?rows_offset=0");
        return;
      }
      showProfiles(result);
    });
  }

  C.submits["price-history"] = function () {
    loadHistory($("ph-submit"), "");
  };
  C.actions["price-history-verified"] = function (button) {
    loadHistory(button, button.dataset.profileId);
  };
  C.actions["price-history-unverified"] = function (button) {
    C.goto("/profiles/" + button.dataset.profileId + "/verify");
  };
  C.actions["price-history-offered"] = function (button) {
    C.guarded(button, async function () {
      const added = await C.api("/profiles/catalog/add", {
        json: { ref: button.dataset.ref, sha256: button.dataset.sha },
      });
      C.goto("/profiles/" + added.profile_id + "/verify");
    });
  };

  const watch = $("watch-toggle");
  if (watch) {
    watch.addEventListener("change", function () {
      C.guarded(watch, async function () {
        await C.api("/instruments/" + iid + "/watch", { json: { watch: watch.checked } });
      });
    });
  }

  C.actions["price-accept"] = function (button) {
    C.guarded(button, async function () {
      var body = button.dataset.through ? { through: button.dataset.through } : {};
      await C.api("/prices/review/" + button.dataset.id + "/accept", { json: body });
      reload();
    });
  };

  C.actions["price-reject"] = function (button) {
    C.guarded(button, async function () {
      await C.api("/prices/review/" + button.dataset.id + "/reject", { method: "POST" });
      reload();
    });
  };
})();
