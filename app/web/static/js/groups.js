/* Securities transfers of several legs (SPEC 6.8): «Compose by hand» and the explicit
   confirmation of a doubtful proposal of the import preview. Sums are exact (BigInt over the
   decimal texts) and everything is written with textContent. */
(function () {
  "use strict";

  const MAX_LEGS = 12;
  const SCALE = 4;

  function t(key) { return window.caudal.t(key); }

  function scaled(text) {
    const found = /^(-?)(\d+)(?:\.(\d*))?$/.exec(String(text));
    if (!found) {
      return 0n;
    }
    const digits = BigInt(found[2] + (found[3] || "").padEnd(SCALE, "0").slice(0, SCALE));
    return found[1] ? -digits : digits;
  }

  function text(value) {
    const sign = value < 0n ? "-" : "";
    const digits = String(value < 0n ? -value : value).padStart(SCALE + 1, "0");
    return sign + digits.slice(0, -SCALE) + "." + digits.slice(-SCALE);
  }

  function money(value, currency) {
    return new Intl.NumberFormat(window.caudal.locale, { style: "currency", currency: currency })
      .format(Number(text(value))); // display only
  }

  function ticked(form) {
    return Array.prototype.slice.call(form.querySelectorAll("input[data-leg]:checked"));
  }

  // The sum, the difference and whether the group needs the explicit confirmation.
  function sum(form) {
    const chosen = ticked(form);
    const currency = form.dataset.currency;
    const single = scaled(form.dataset.value);
    let total = 0n;
    let declared = form.dataset.declared === "1";
    let same = true;
    chosen.forEach(function (box) {
      total += scaled(box.dataset.value);
      declared = declared && box.dataset.declared === "1";
      same = same && box.dataset.currency === currency;
    });
    const diff = total - single;
    const size = diff < 0n ? -diff : diff;
    const exact = declared && same && size <= 100n * BigInt(chosen.length);
    const out = form.querySelector("[data-compose-sum]");
    let line = t("compose_count").replace("%(n)s", String(chosen.length));
    if (chosen.length && same) {
      const pct = single > 0n ? Number((size * 1000000n) / single) / 10000 : 0;
      line += " " + t("compose_sum").replace("%(sum)s", money(total, currency))
        .replace("%(diff)s", money(diff, currency))
        .replace("%(pct)s", new Intl.NumberFormat(window.caudal.locale, { maximumFractionDigits: 2 }).format(pct) + " %");
    } else if (chosen.length) {
      line += " " + t("compose_currencies");
    }
    out.textContent = line;
    const ack = form.querySelector("[data-compose-ack]");
    ack.hidden = !chosen.length || exact;
    form.querySelectorAll("input[data-leg]").forEach(function (box) {
      box.disabled = !box.checked && chosen.length >= MAX_LEGS;
    });
    return { chosen: chosen, exact: exact };
  }

  function send(path, body) {
    return fetch(window.caudal.basePath + path, {
      method: "POST",
      headers: { "Accept": "application/json", "Content-Type": "application/json",
        "X-CSRF-Token": window.caudal.csrfToken() },
      body: JSON.stringify(body),
      credentials: "same-origin",
    }).then(function (response) {
      return response.json().then(function (data) {
        if (!response.ok) {
          throw new Error(data.error || "");
        }
        return data;
      });
    });
  }

  function failed(error) {
    window.caudal.notify("error", window.caudal.error(error.message));
  }

  function needsAck(box) {
    window.caudal.notify("error", window.caudal.error("E_GROUP_NEEDS_ACK"));
    box.focus();
  }

  document.addEventListener("change", function (event) {
    const target = event.target instanceof Element ? event.target : null;
    const form = target ? target.closest("form[data-compose]") : null;
    if (form && target.hasAttribute("data-leg")) {
      sum(form);
    }
  });

  document.addEventListener("submit", function (event) {
    const form = event.target;
    if (!(form instanceof HTMLFormElement) || !form.hasAttribute("data-compose")) {
      return;
    }
    event.preventDefault();
    const state = sum(form);
    if (!state.chosen.length) {
      window.caudal.notify("error", t("compose_none"));
      return;
    }
    const ack = form.querySelector("[data-ack]");
    if (!state.exact && !ack.checked) {
      needsAck(ack);
      return;
    }
    const key = form.dataset.shape + ":" + form.dataset.single + ":" +
      state.chosen.map(function (box) { return box.dataset.leg; }).join(",");
    const batch = form.dataset.batchId;
    let request;
    if (batch) {
      const body = { accept_group: [key], composed_group: [key] };
      if (!state.exact) {
        body.ack_group = [key];
      }
      request = send("/import/" + encodeURIComponent(batch) + "/resolve", body);
    } else {
      request = send("/transfers/groups/apply", { key: key, ack: state.exact ? 0 : 1 });
    }
    request.then(function () { window.location.reload(); }).catch(failed);
  });

  // The composition asked from a movement appears below the list: take the reader there.
  document.addEventListener("htmx:afterSwap", function (event) {
    const box = event.target;
    if (box instanceof Element && (box.id === "movement-compose" || box.id.indexOf("compose-") === 0)) {
      const first = box.querySelector("input[data-leg]");
      if (first) {
        first.focus();
      } else if (box.id === "movement-compose") {
        box.focus();
      }
    }
  });

  // Decisions on the group cards of the import preview. The key is the text the server wrote.
  document.addEventListener("click", function (event) {
    const button = event.target instanceof Element ? event.target.closest("[data-group]") : null;
    if (!button) {
      return;
    }
    const page = button.closest("[data-batch-id]");
    const field = button.getAttribute("data-group");
    const key = button.getAttribute("data-key");
    const body = {};
    body[field] = [key];
    const ack = button.closest(".match-item").querySelector("[data-ack]");
    if (field === "accept_group" && ack) {
      if (!ack.checked) {
        needsAck(ack);
        return;
      }
      body.ack_group = [key];
    }
    button.disabled = true;
    send("/import/" + encodeURIComponent(page.getAttribute("data-batch-id")) + "/resolve", body)
      .then(function () { window.location.reload(); })
      .catch(function (error) {
        button.disabled = false;
        failed(error);
      });
  });
})();
