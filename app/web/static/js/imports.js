/* Import screens: upload, profile proposals, decisions of the preview, confirm, discard, revert. */
(function () {
  "use strict";
  const C = window.CaudalUI;
  if (!C) {
    return;
  }

  // ---------------------------------------------------------------- lazy selects
  function fillAccounts(select) {
    return C.accounts().then(function (list) {
      list.forEach(function (a) {
        const opt = document.createElement("option");
        opt.value = String(a.id);
        opt.textContent = (a.institution ? a.institution + " - " : "") + a.name + " (" + a.currency + ")";
        select.appendChild(opt);
      });
    });
  }

  function fillInstruments(select) {
    return C.instruments().then(function (list) {
      list.forEach(function (i) {
        const opt = document.createElement("option");
        opt.value = "id:" + i.id;
        opt.textContent = i.name + (i.isin ? " (" + i.isin + ")" : i.ticker ? " (" + i.ticker + ")" : "");
        select.appendChild(opt);
      });
    });
  }

  function fillCategories(select) {
    return C.categories().then(function (list) {
      list.forEach(function (c) {
        if (c.archived) {
          return;
        }
        const opt = document.createElement("option");
        opt.value = String(c.id);
        opt.textContent = c.label;
        opt.disabled = !c.assignable;
        select.appendChild(opt);
      });
    });
  }

  function lazySelects() {
    const loaders = { accounts: fillAccounts, instruments: fillInstruments, categories: fillCategories };
    document.querySelectorAll("select[data-lazy]").forEach(function (select) {
      const load = loaders[select.dataset.lazy];
      if (load && !select.dataset.loaded) {
        select.dataset.loaded = "1";
        load(select).catch(C.fail);
      }
    });
  }

  // ---------------------------------------------------------------- step 1: upload
  const form = document.getElementById("import-upload");

  function showProposals(list) {
    const box = document.getElementById("import-proposals");
    const ul = document.getElementById("import-proposal-list");
    const tpl = document.getElementById("tpl-proposal");
    ul.replaceChildren();
    const adaptTpl = document.getElementById("tpl-proposal-adapt");
    list.forEach(function (p) {
      const li = (p.adapt ? adaptTpl : tpl).content.firstElementChild.cloneNode(true);
      li.querySelector(".proposal-name").textContent = p.name + " (" + p.kind + ")";
      li.querySelector("button").dataset.profileId = String(p.profile_id);
      ul.appendChild(li);
    });
    box.hidden = false;
    const first = ul.querySelector("button");
    if (first) {
      first.focus();
    }
  }

  C.submits["import-upload"] = function (f) {
    const button = document.getElementById("import-submit");
    C.guarded(button, async function () {
      C.notify(C.ui("reading"), "info");
      const data = new FormData(f);
      if (!data.get("profile_id")) {
        data.delete("profile_id");
      }
      document.getElementById("import-adapt").hidden = true;
      let result;
      try {
        result = await C.api("/import/upload", { form: data });
      } catch (err) {
        if (err && err.code === "E_FILE_PROFILE_TYPE" && data.get("profile_id")) {
          const box = document.getElementById("import-adapt");
          document.getElementById("import-adapt-button").dataset.profileId = String(data.get("profile_id"));
          box.hidden = false;
          C.notify("", "info");
          return;
        }
        throw err;
      }
      if (result.proposals) {
        if (result.proposals.length === 0) {
          C.notify(C.ui("no_profile", "No verified profile fits this file."), "error");
        } else {
          C.notify("", "info");
        }
        showProposals(result.proposals);
        return;
      }
      C.goto("/import/" + result.batch_id + "?rows_offset=0");
    });
  };

  // A copy of a profile of another file type (IMPORT_PROFILES § 17 ter): it is unverified, so
  // its verification screen comes next, with a trial preview of this same kind of file.
  C.actions["adapt-profile"] = function (button) {
    C.guarded(button, async function () {
      const data = new FormData();
      data.set("file", document.getElementById("import-file").files[0]);
      const result = await C.api("/profiles/" + button.dataset.profileId + "/adapt", { form: data });
      C.goto("/profiles/" + result.id + "/verify");
    });
  };

  C.actions["use-profile"] = function (button) {
    document.getElementById("import-profile").value = button.dataset.profileId;
    form.requestSubmit();
  };

  C.actions.rollback = function (button) {
    C.guarded(button, async function () {
      await C.api("/import/" + button.dataset.batchId + "/rollback", { method: "POST" });
      if (button.dataset.after === "import") {
        C.goto("/import");
      } else {
        window.location.reload();
      }
    });
  };

  // ---------------------------------------------------------------- step 2: decisions
  const page = document.querySelector('[data-page="import-batch"]');

  function parse(text) {
    try {
      return JSON.parse(text);
    } catch (_e) {
      return null;
    }
  }

  function collect() {
    const body = {
      account_aliases: {},
      instrument_aliases: [],
      discard_instruments: [],
      accepted_transfer_pairs: [],
      revoked_transfer_pairs: [],
      category_overrides: [],
      acknowledge_dedupe: false,
    };
    page.querySelectorAll('[data-decision="account-alias"]').forEach(function (s) {
      if (s.value) {
        body.account_aliases[s.dataset.ref] = Number(s.value);
      }
    });
    page.querySelectorAll('[data-decision="instrument-alias"]').forEach(function (box) {
      const key = parse(box.dataset.key);
      const target = box.querySelector('[data-role="target"]').value;
      if (!key || !target) {
        return;
      }
      if (target === "discard") {
        body.discard_instruments.push(key);
      } else if (target === "new") {
        const val = function (role) {
          return box.querySelector('[data-role="' + role + '"]').value;
        };
        const created = {
          name: val("name"),
          currency: val("currency").toUpperCase(),
          kind: val("kind"),
          asset_class: val("asset_class"),
        };
        ["isin", "ticker", "other_code"].forEach(function (k) {
          if (key[k]) {
            created[k] = key[k];
          }
        });
        body.instrument_aliases.push({ key: key, new: created });
      } else if (target.indexOf("id:") === 0) {
        body.instrument_aliases.push({ key: key, instrument_id: Number(target.slice(3)) });
      }
    });
    page.querySelectorAll('[data-decision="pair"]').forEach(function (box) {
      const pair = parse(box.dataset.pair);
      const was = box.dataset.initial === "1";
      if (pair && box.checked && !was) {
        body.accepted_transfer_pairs.push(pair);
      } else if (pair && !box.checked && was) {
        body.revoked_transfer_pairs.push(pair);
      }
    });
    page.querySelectorAll('[data-decision="category"]').forEach(function (s) {
      const ref = parse(s.dataset.ref);
      if (!ref || !s.value) {
        return;
      }
      body.category_overrides.push({ ref: ref, category_id: s.value === "none" ? null : Number(s.value) });
    });
    const ack = document.getElementById("ack-dedupe");
    body.acknowledge_dedupe = Boolean(ack && ack.checked);
    const move = document.getElementById("move-opening");
    if (move) {
      body.move_opening = move.checked;
    }
    return body;
  }

  // Decisions about transfers and internal charges (SPEC 6.6.3). The key is the text the server
  // wrote ("<kind>:<side>:<side>"); it is sent back untouched. Every button also sends the
  // pending decisions of the page, so nothing chosen above is lost by the reload.
  function matchDecision(button, field, all) {
    C.guarded(button, async function () {
      const body = collect();
      if (all) {
        body.accept_all_matches = true;
      } else {
        body[field] = [button.dataset.key];
      }
      await C.api("/import/" + page.dataset.batchId + "/resolve", { json: body });
      window.location.reload();
    });
  }

  C.actions["match-accept"] = function (button) {
    matchDecision(button, "accept_match", false);
  };
  C.actions["match-dismiss"] = function (button) {
    matchDecision(button, "dismiss_match", false);
  };
  C.actions["match-revoke"] = function (button) {
    matchDecision(button, "revoke_match", false);
  };
  C.actions["match-accept-all"] = function (button) {
    matchDecision(button, "", true);
  };

  // Possible duplicates (SPEC 6.6.9). "All" sends only the pairs this page shows undecided.
  function possibleDecision(button, keys) {
    C.guarded(button, async function () {
      const body = collect();
      body[button.dataset.field] = keys;
      await C.api("/import/" + page.dataset.batchId + "/resolve", { json: body });
      window.location.reload();
    });
  }

  C.actions.possible = function (button) {
    possibleDecision(button, [button.dataset.key]);
  };
  C.actions["possible-all"] = function (button) {
    const items = document.querySelectorAll("#import-possible [data-undecided]");
    possibleDecision(
      button,
      Array.from(items, function (li) {
        return li.dataset.possible;
      }),
    );
  };

  C.actions["apply-decisions"] = function (button) {
    C.guarded(button, async function () {
      await C.api("/import/" + page.dataset.batchId + "/resolve", { json: collect() });
      window.location.reload();
    });
  };

  C.actions.confirm = function (button) {
    C.guarded(button, async function () {
      if (page.dataset.gridPending) {
        return;
      }
      const body = { expected_sha256: button.dataset.sha };
      // The File tab keeps the newest version on the page; otherwise the one of the preview.
      const version = page.dataset.gridVersion || button.dataset.gridVersion;
      if (version) {
        body.grid_version = Number(version);
      }
      await C.api("/import/" + page.dataset.batchId + "/confirm", { json: body });
      C.goto("/import/" + page.dataset.batchId);
    });
  };

  C.actions.discard = function (button) {
    C.guarded(button, async function () {
      await C.api("/import/" + page.dataset.batchId + "/discard", { method: "POST" });
      C.goto("/import");
    });
  };

  C.actions["add-type-rule"] = function (button) {
    // The text goes in the URL fragment: it never reaches the server (privacy of file contents).
    C.goto("/profiles/" + button.dataset.profileId + "#add-type=" + encodeURIComponent(button.dataset.text));
  };

  function enhance() {
    if (!page) {
      return;
    }
    page.querySelectorAll('[data-decision="instrument-alias"]').forEach(function (box) {
      if (box.dataset.bound) {
        return;
      }
      box.dataset.bound = "1";
      const target = box.querySelector('[data-role="target"]');
      const fields = box.querySelector(".new-instrument");
      target.addEventListener("change", function () {
        fields.hidden = target.value !== "new";
      });
    });
    C.nameCategories(page).catch(function () {
      /* names stay as #id when the list cannot be loaded */
    });
  }

  // Account ids in the anticipated reconciliation become the account names.
  function nameAccounts() {
    const nodes = document.querySelectorAll("[data-account-id]");
    if (nodes.length === 0) {
      return;
    }
    C.accounts()
      .then(function (list) {
        const byId = {};
        list.forEach(function (a) {
          byId[a.id] = (a.institution ? a.institution + " - " : "") + a.name;
        });
        nodes.forEach(function (node) {
          if (byId[node.dataset.accountId]) {
            node.textContent = byId[node.dataset.accountId];
          }
        });
      })
      .catch(function () {
        /* names stay as #id */
      });
  }

  // Instrument ids in the matches of the preview become the instrument names.
  function nameInstruments() {
    const nodes = document.querySelectorAll("[data-instrument-id]");
    if (nodes.length === 0) {
      return;
    }
    C.instruments()
      .then(function (list) {
        const byId = {};
        list.forEach(function (i) {
          byId[i.id] = i.name;
        });
        nodes.forEach(function (node) {
          if (byId[node.dataset.instrumentId]) {
            node.textContent = byId[node.dataset.instrumentId];
          }
        });
      })
      .catch(function () {
        /* names stay as #id */
      });
  }

  function enhanceAll() {
    enhance();
    nameAccounts();
    nameInstruments();
    lazySelects();
  }

  enhanceAll();
  // The "File" tab reloads the summary after each applied edit (event caudal:preview-changed).
  document.body.addEventListener("htmx:afterSettle", enhanceAll);
})();
