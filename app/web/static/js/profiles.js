/* Profile screens: list, editor, verification, export and the creation wizard. */
(function () {
  "use strict";
  const C = window.CaudalUI;
  if (!C) {
    return;
  }
  const el = C.el;

  function readHash(prefix) {
    const hash = window.location.hash || "";
    if (hash.indexOf("#" + prefix + "=") !== 0) {
      return null;
    }
    try {
      return decodeURIComponent(hash.slice(prefix.length + 2));
    } catch (_e) {
      return null;
    }
  }

  // ------------------------------------------------------------------ YAML text helpers
  // The profile text is YAML written by Caudal (sorted keys, lists at the key's indent). The
  // rule is added textually; the server validates the result strictly when it is saved or tested.
  function insertTypeRule(yaml, op, text, type) {
    const item = ["  - " + op + ": " + JSON.stringify(text), "    type: " + type];
    const lines = yaml.replace(/\s+$/, "").split("\n");
    const start = lines.findIndex(function (l) {
      return /^types:/.test(l);
    });
    if (start < 0) {
      return lines.concat(["types:", "  rules:"], item).join("\n") + "\n";
    }
    if (!/^types:\s*$/.test(lines[start])) {
      return null; // flow style or inline value: the user edits it by hand
    }
    let end = lines.length;
    for (let i = start + 1; i < lines.length; i += 1) {
      if (lines[i] !== "" && !/^\s/.test(lines[i])) {
        end = i;
        break;
      }
    }
    let rules = -1;
    for (let i = start + 1; i < end; i += 1) {
      if (/^ {2}rules:/.test(lines[i])) {
        rules = i;
        break;
      }
    }
    if (rules < 0) {
      lines.splice(end, 0, "  rules:", ...item);
    } else if (/^ {2}rules:\s*\[\]\s*$/.test(lines[rules])) {
      lines.splice(rules, 1, "  rules:", ...item);
    } else if (/^ {2}rules:\s*$/.test(lines[rules])) {
      let j = rules + 1;
      while (j < end && (/^ {2}- /.test(lines[j]) || /^ {4}/.test(lines[j]))) {
        j += 1;
      }
      lines.splice(j, 0, ...item);
    } else {
      return null;
    }
    return lines.join("\n") + "\n";
  }

  function download(blob, name) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(function () {
      URL.revokeObjectURL(url);
    }, 1000);
  }

  function fillAccounts() {
    document.querySelectorAll("select[data-lazy='accounts']").forEach(function (select) {
      C.accounts()
        .then(function (list) {
          list.forEach(function (a) {
            const opt = document.createElement("option");
            opt.value = String(a.id);
            opt.textContent = (a.institution ? a.institution + " - " : "") + a.name + " (" + a.currency + ")";
            select.appendChild(opt);
          });
        })
        .catch(C.fail);
    });
  }

  function dl(container, pairs) {
    container.replaceChildren();
    pairs.forEach(function (pair) {
      container.appendChild(el("dt", { text: pair[0] }));
      container.appendChild(el("dd", { text: String(pair[1]) }));
    });
  }

  // "Readable sentence (Field label) [CODE]": the code stays for support.
  function issueText(i) {
    const known = window.caudal.error(i.code);
    return known + (i.field ? " (" + window.caudal.field(i.field) + ")" : "") + " [" + i.code + "]";
  }

  function listInto(ul, items, render) {
    ul.replaceChildren();
    items.forEach(function (item) {
      ul.appendChild(el("li", { text: render(item) }));
    });
  }

  // ------------------------------------------------------------------ list
  C.actions["archive-profile"] = function (button) {
    C.guarded(button, async function () {
      await C.api("/profiles/" + button.dataset.id + "/archive", {
        json: { archived: button.dataset.archived === "true" },
      });
      window.location.reload();
    });
  };

  C.submits["profile-import"] = function (form) {
    C.guarded(form.querySelector("button[type=submit]"), async function () {
      const result = await C.api("/profiles/import", { form: new FormData(form) });
      C.goto("/profiles/" + result.id + "/verify");
    });
  };

  // ------------------------------------------------------------------ editor
  const detail = document.querySelector('[data-page="profile-detail"]');
  const area = document.getElementById("profile-yaml");

  C.submits["profile-save"] = function (form) {
    C.guarded(form.querySelector("button[type=submit]"), async function () {
      await C.api("/profiles/" + detail.dataset.profileId, { json: { yaml: area.value } });
      window.location.reload();
    });
  };

  C.submits["profile-add-type"] = function () {
    const next = insertTypeRule(
      area.value,
      document.getElementById("tr-op").value,
      document.getElementById("tr-text").value,
      document.getElementById("tr-type").value
    );
    if (next === null) {
      C.notify(C.ui("edit_by_hand", "The types section has a style that cannot be edited here. Edit it in the text."), "error");
      return;
    }
    area.value = next;
    document.getElementById("tr-text").value = "";
    C.notify(C.ui("rule_added", "Rule added to the text. Save to keep it."), "success");
  };

  function testBody(yaml, file) {
    const data = new FormData();
    data.append("yaml", yaml);
    data.append("file", file);
    return data;
  }

  function showTest(box, result) {
    box.hidden = false;
    box.replaceChildren();
    const msgs = document.getElementById("tpl-wiz-msgs");
    const label = function (key, fallback) {
      const node = msgs ? msgs.content.querySelector('[data-k="' + CSS.escape(key) + '"]') : null;
      return node ? node.textContent : fallback;
    };
    const facts = el("dl", { class: "facts" });
    dl(facts, [
      [label("rows", "Rows read"), result.rows],
      [label("ignored", "Rows ignored"), result.ignored],
      [label("errors", "Rows with errors"), result.errors],
    ]);
    box.appendChild(facts);
    if (result.unknown_type_texts && result.unknown_type_texts.length) {
      box.appendChild(el("h4", { text: label("unknown", "Type texts without a rule") }));
      const ul = el("ul");
      listInto(ul, result.unknown_type_texts, function (t) {
        return t;
      });
      box.appendChild(ul);
    }
    if (result.issues && result.issues.length) {
      box.appendChild(el("h4", { text: label("issues", "Errors and warnings") }));
      const ul = el("ul");
      listInto(ul, result.issues.slice(0, 50), function (i) {
        return label("row", "row") + " " + (i.ref ? i.ref.row : "?") + ": " + issueText(i);
      });
      box.appendChild(ul);
    }
  }

  C.submits["profile-test"] = function (form) {
    const file = document.getElementById("test-file").files[0];
    if (!file) {
      return;
    }
    C.guarded(form.querySelector("button[type=submit]"), async function () {
      const result = await C.api("/profiles/test", { form: testBody(area.value, file) });
      showTest(document.getElementById("test-result"), result);
    });
  };

  C.actions["export-profile"] = function (button) {
    C.guarded(button, async function () {
      try {
        const blob = await C.api("/profiles/" + button.dataset.id + "/export", {
          json: { confirm_personal: button.dataset.confirm === "1" },
          blob: true,
        });
        download(blob, "caudal-profile.yaml");
        document.getElementById("export-confirm").hidden = true;
      } catch (err) {
        if (err.code === "E_EXPORT_NEEDS_CONFIRMATION") {
          document.getElementById("export-confirm").hidden = false;
        }
        throw err;
      }
    });
  };

  if (detail) {
    const text = readHash("add-type");
    if (text !== null) {
      const field = document.getElementById("tr-text");
      field.value = text.slice(0, 100);
      document.getElementById("profile-type-rule").scrollIntoView();
      document.getElementById("tr-type").focus();
    }
  }

  // ------------------------------------------------------------------ verification
  const verify = document.querySelector('[data-page="profile-verify"]');
  let trialBatch = null;

  C.submits["profile-trial"] = function (form) {
    C.guarded(document.getElementById("trial-submit"), async function () {
      const data = new FormData(form);
      data.set("profile_id", verify.dataset.profileId);
      data.set("trial", "true");
      ["account_id", "as_of"].forEach(function (k) {
        if (!data.get(k)) {
          data.delete(k);
        }
      });
      const preview = await C.api("/import/upload", { form: data });
      trialBatch = preview.batch_id;
      document.getElementById("trial-result").hidden = false;
      const labels = trialLabels();
      const counts = preview.counts || {};
      dl(document.getElementById("trial-counts"), Object.keys(counts).map(function (k) {
        return [labels.counts[k] || k, counts[k]];
      }));
      listInto(document.getElementById("trial-types"), preview.type_mapping || [], function (p) {
        return p[0] + " \u2192 " + (labels.types[p[1]] || p[1]);
      });
      unknownInto(preview.unknown_type_texts || [], labels);
      listInto(document.getElementById("trial-issues"), (preview.issues || []).slice(0, 100), function (i) {
        return i.ref.row + ": " + issueText(i);
      });
      document.getElementById("mark-verified").disabled = (counts.error || 0) > 0;
    });
  };

  function trialLabels() {
    const node = document.getElementById("trial-labels");
    try {
      const parsed = JSON.parse(node ? node.textContent : "{}");
      return { counts: parsed.counts || {}, types: parsed.types || {} };
    } catch (_e) {
      return { counts: {}, types: {} };
    }
  }

  // Each type text without a rule, with a choice of movement type (empty: leave it).
  function unknownInto(texts, labels) {
    const ul = document.getElementById("trial-unknown");
    ul.replaceChildren();
    texts.forEach(function (text, i) {
      const id = "trial-unknown-" + i;
      const select = el("select", { id: id, "data-text": text });
      select.appendChild(el("option", { value: "", text: "\u2014" }));
      Object.keys(labels.types).forEach(function (key) {
        select.appendChild(el("option", { value: key, text: labels.types[key] }));
      });
      const li = el("li", { class: "field field-inline" });
      li.appendChild(el("label", { for: id, text: text }));
      li.appendChild(select);
      ul.appendChild(li);
    });
    document.getElementById("trial-unknown-help").hidden = texts.length === 0;
    document.getElementById("trial-rules-actions").hidden = texts.length === 0;
  }

  C.actions["add-type-rules"] = function (button) {
    const rules = [];
    document.querySelectorAll("#trial-unknown select").forEach(function (select) {
      if (select.value) {
        rules.push({ text: select.dataset.text, type: select.value });
      }
    });
    if (!rules.length) {
      return;
    }
    C.guarded(button, async function () {
      const result = await C.api("/profiles/" + verify.dataset.profileId + "/type-rules", {
        json: { rules: rules, revision: Number(verify.dataset.revision) },
      });
      verify.dataset.revision = String(result.revision);
      const form = document.querySelector('[data-submit="profile-trial"]');
      if (form && document.getElementById("trial-file").files.length) {
        C.submits["profile-trial"](form); // the trial again, with the new rules
      }
    });
  };

  C.actions["mark-verified"] = function (button) {
    if (trialBatch === null) {
      return;
    }
    C.guarded(button, async function () {
      await C.api("/profiles/" + verify.dataset.profileId + "/verify", {
        json: { preview_batch_id: trialBatch },
      });
      try {
        await C.api("/import/" + trialBatch + "/discard", { method: "POST" });
      } catch (_e) {
        /* the trial batch expires by itself */
      }
      C.goto("/profiles");
    });
  };

  // ------------------------------------------------------------------ wizard
  const wizard = document.querySelector('[data-page="profile-wizard"]');
  if (wizard) {
    const state = {
      file: null,
      step: 1,
      sheet: 1,
      obs: null,
      mapping: {}, // column index (1-based) -> field name
      rules: [],
    };
    const $ = function (id) {
      return document.getElementById(id);
    };
    const msgs = $("tpl-wiz-msgs").content;
    const msg = function (key) {
      return msgs.querySelector('[data-k="' + CSS.escape(key) + '"]').textContent;
    };

    function show(step, focus) {
      state.step = step;
      wizard.querySelectorAll(".wiz-step").forEach(function (s) {
        s.hidden = Number(s.dataset.step) !== step;
      });
      wizard.querySelectorAll("[data-step-label]").forEach(function (li) {
        if (Number(li.dataset.stepLabel) === step) {
          li.setAttribute("aria-current", "step");
        } else {
          li.removeAttribute("aria-current");
        }
      });
      const heading = wizard.querySelector('.wiz-step[data-step="' + step + '"] h2');
      if (heading && focus !== false) {
        heading.setAttribute("tabindex", "-1");
        heading.focus();
      }
    }

    // ``keepHeader``: read the sheet with the header the user chose instead of detecting it.
    async function analyze(sheet, keepHeader) {
      const data = new FormData();
      data.append("file", state.file);
      data.append("kind", $("wiz-kind").value);
      data.append("sheet", String(sheet));
      if (keepHeader && $("wiz-noheader").checked) {
        data.append("header_rows", "0");
      } else if (keepHeader) {
        data.append("header_row", String(Number($("wiz-headerrow").value || 1)));
        data.append("header_rows", $("wiz-headerrows").value);
      }
      if ($("wiz-delimiter").value) {
        data.append("delimiter", $("wiz-delimiter").value);
      }
      if ($("wiz-encoding").value) {
        data.append("encoding", $("wiz-encoding").value);
      }
      state.obs = await C.api("/profiles/new", { form: data });
      state.sheet = sheet;
    }

    function renderSheets() {
      const select = $("wiz-sheet");
      select.replaceChildren();
      state.obs.sheets.forEach(function (s, i) {
        const opt = document.createElement("option");
        opt.value = String(i + 1);
        opt.textContent = s.name + " (" + s.rows + " " + msg("sheet_rows") + ")";
        select.appendChild(opt);
      });
      select.value = String(state.sheet);
      const p = state.obs.proposal;
      $("wiz-filetype").textContent = p.file_type;
      $("wiz-csv-options").hidden = p.file_type !== "csv";
      if (p.file_type === "csv") {
        // preselect what the analysis read the file with: the profile then states it explicitly
        if (p.delimiter) {
          $("wiz-delimiter").value = p.delimiter;
        }
        if (p.encoding) {
          $("wiz-encoding").value = p.encoding;
        }
      }
      $("wiz-cash-options").hidden = $("wiz-kind").value !== "cash";
      $("wiz-delimiter-hint").hidden = !p.delimiter_hint;
      if (p.header_row) {
        $("wiz-headerrow").value = String(p.header_row);
        $("wiz-headerrows").value = String(p.header_rows);
        $("wiz-noheader").checked = false;
      } else {
        $("wiz-noheader").checked = true;
      }
      // formats proposed by the analysis
      (p.date_formats || []).slice(0, 4).forEach(function (f, i) {
        $("wiz-date-" + (i + 1)).value = f;
      });
      if (p.decimal) {
        $("wiz-decimal").value = p.decimal;
      }
      if (p.thousands) {
        $("wiz-thousands").value = p.thousands;
      }
      if (p.month_names) {
        $("wiz-monthnames").value = p.month_names;
      }
      $("wiz-neg-leading").checked = (p.negative || []).indexOf("leading_minus") >= 0;
      $("wiz-neg-trailing").checked = (p.negative || []).indexOf("trailing_minus") >= 0;
      $("wiz-neg-paren").checked = (p.negative || []).indexOf("parentheses") >= 0;
    }

    function fieldHelp(key) {
      const node = $("tpl-wiz-fieldhelp").content.querySelector('[data-k="' + CSS.escape(key) + '"]');
      return node ? node.textContent : "";
    }

    // The name of a field as the selector writes it.
    function fieldName(key) {
      const option = $("tpl-wiz-field").content.querySelector('option[value="' + CSS.escape(key) + '"]');
      return option ? option.textContent : key;
    }

    function renderColumns() {
      const body = $("wiz-columns").querySelector("tbody");
      const tpl = $("tpl-wiz-field");
      body.replaceChildren();
      const kinds = { date: msg("date"), number: msg("number"), text: msg("text") };
      state.obs.proposal.columns.forEach(function (c) {
        const select = tpl.content.firstElementChild.cloneNode(true);
        select.id = "wiz-col-" + c.index;
        select.dataset.index = String(c.index);
        select.value = state.mapping[c.index] || "";
        select.setAttribute("aria-label", String(c.index) + " " + (c.header || msg("unnamed")));
        const helpId = "wiz-help-" + c.index;
        select.setAttribute("aria-describedby", helpId);
        const helpBtn = el("button", {
          type: "button", class: "help-btn", "aria-expanded": "false", "aria-controls": helpId,
          "aria-label": fieldHelp("_label").replace("{0}", function () { return c.header || msg("unnamed"); }), text: "?",
        });
        helpBtn.setAttribute("data-help-toggle", "");
        const helpText = el("p", { class: "help help-tip", id: helpId, text: fieldHelp(select.value || "_none") });
        helpText.hidden = true;
        select.addEventListener("change", function () {
          if (select.value) {
            state.mapping[c.index] = select.value;
          } else {
            delete state.mapping[c.index];
          }
          helpText.textContent = fieldHelp(select.value || "_none");
        });
        const cell = el("td", {}, [el("div", { class: "wiz-field" }, [select, helpBtn]), helpText]);
        const tr = el("tr", {}, [
          el("td", { class: "num col-wide", text: String(c.index) }),
          el("td", { text: c.header || msg("unnamed") }),
          el("td", { class: "col-wide", text: kinds[c.data_type] || c.data_type }),
          el("td", { class: "col-wide", text: (c.suggested_fields || []).map(fieldName).join(", ") }),
          cell,
        ]);
        body.appendChild(tr);
      });
    }

    function renderRules() {
      const ul = $("wiz-type-rules");
      ul.replaceChildren();
      state.rules.forEach(function (r, i) {
        const button = el("button", { type: "button", class: "btn btn-secondary btn-sm", text: msg("remove") });
        button.addEventListener("click", function () {
          state.rules.splice(i, 1);
          renderRules();
        });
        ul.appendChild(el("li", {}, [msg("rule_" + r.op) + " ", el("code", { text: r.text }), " -> " + r.type + " ", button]));
      });
    }

    function buildProfile() {
      const p = state.obs.proposal;
      const kind = $("wiz-kind").value;
      const profile = { schema: 1, name: $("wiz-name").value.trim() || "Profile", kind: kind };
      const description = $("wiz-description").value.trim();
      if (description) {
        profile.description = description;
      }
      const file = { type: p.file_type };
      if (p.file_type === "csv") {
        if ($("wiz-delimiter").value) {
          file.delimiter = $("wiz-delimiter").value;
        }
        if ($("wiz-encoding").value) {
          file.encoding = $("wiz-encoding").value;
        }
      } else {
        file.sheets = { index: state.sheet };
      }
      profile.file = file;
      const columns = {};
      const headers = [];
      // same limits as the schema: longer names or a later repetition are located by position
      const locator = function (c) {
        if (!c.header || c.header.length > 256 || c.occurrence > 10) {
          return { index: c.index };
        }
        return c.occurrence ? { header: c.header, occurrence: c.occurrence } : { header: c.header };
      };
      p.columns.forEach(function (c) {
        const field = state.mapping[c.index];
        if (!field) {
          return;
        }
        columns[field] = locator(c);
        if (columns[field].header && c.header.length <= 200 && headers.indexOf(c.header) < 0 && headers.length < 30) {
          headers.push(c.header);
        }
      });
      profile.columns = columns;
      if (headers.length) {
        profile.match = { headers: headers };
      }
      if ($("wiz-noheader").checked) {
        profile.table = { header: "none" };
      } else {
        profile.table = {
          header: { row: Number($("wiz-headerrow").value || 1), rows: Number($("wiz-headerrows").value || 1) },
        };
      }
      profile.table.order = $("wiz-order").value || "unknown";
      if (kind === "cash" && columns.balance && profile.table.order !== "unknown" && $("wiz-opening").value === "from_first_row") {
        profile.cash = { opening_balance: "from_first_row" };
      }
      const dates = [];
      for (let n = 1; n <= 4; n += 1) {
        const v = $("wiz-date-" + n).value.trim();
        if (v && dates.indexOf(v) < 0) {
          dates.push(v);
        }
      }
      const negative = [];
      if ($("wiz-neg-leading").checked) {
        negative.push("leading_minus");
      }
      if ($("wiz-neg-trailing").checked) {
        negative.push("trailing_minus");
      }
      if ($("wiz-neg-paren").checked) {
        negative.push("parentheses");
      }
      const formats = {
        decimal: $("wiz-decimal").value,
        thousands: $("wiz-thousands").value,
        month_names: $("wiz-monthnames").value,
        negative: negative.length ? negative : ["leading_minus"],
      };
      if (dates.length) {
        formats.date = dates;
      }
      profile.formats = formats;
      if (columns.amount || columns.debit || columns.credit) {
        profile.amount = { mode: columns.debit && columns.credit ? "debit_credit" : $("wiz-amount").value };
      }
      const types = {};
      if (state.rules.length) {
        types.rules = state.rules.map(function (r) {
          const rule = { type: r.type };
          rule[r.op] = r.text;
          return rule;
        });
      }
      if ($("wiz-otherwise").value !== "error" || state.rules.length) {
        types.otherwise = $("wiz-otherwise").value;
      }
      if (Object.keys(types).length) {
        profile.types = types;
      }
      return profile;
    }

    function rebuild() {
      $("wiz-yaml").value = JSON.stringify(buildProfile(), null, 2) + "\n";
    }

    function next() {
      if (state.step === 4 && Object.keys(state.mapping).length === 0) {
        C.notify(msg("mapped_none"), "error");
        return;
      }
      if (state.step === 5) {
        const t = state.obs.proposal.columns.some(function (c) {
          return state.mapping[c.index] === "debit";
        });
        if (t) {
          $("wiz-amount").value = "debit_credit";
        }
      }
      if (state.step === 6) {
        rebuild();
      }
      if (state.step < 7) {
        C.notify("", "info");
        show(state.step + 1);
      }
    }

    C.actions["wiz-next"] = next;
    C.actions["wiz-back"] = function () {
      if (state.step > 1) {
        show(state.step - 1);
      }
    };

    C.submits["wiz-analyze"] = function () {
      const file = $("wiz-file").files[0];
      if (!file) {
        return;
      }
      state.file = file;
      $("wiz-delimiter").value = ""; // a new file: detect again
      $("wiz-encoding").value = "";
      C.guarded($("wiz-analyze"), async function () {
        await analyze(1);
        state.mapping = {};
        renderSheets();
        renderColumns();
        show(2);
      });
    };

    $("wiz-sheet").addEventListener("change", function () {
      C.guarded(null, async function () {
        await analyze(Number($("wiz-sheet").value));
        state.mapping = {};
        renderSheets();
        renderColumns();
      });
    });

    // A new delimiter or encoding changes how the file is split: read it again, keeping the
    // column mapping when the number of columns is the same.
    ["wiz-delimiter", "wiz-encoding"].forEach(function (id) {
      $(id).addEventListener("change", function () {
        C.guarded(null, async function () {
          const before = state.obs ? state.obs.proposal.columns.length : -1;
          await analyze(state.sheet);
          if (state.obs.proposal.columns.length !== before) {
            state.mapping = {};
          }
          renderSheets();
          renderColumns();
        });
      });
    });

    async function reheader() {
      await analyze(state.sheet, true);
      renderSheets();
      renderColumns();
    }

    C.actions["wiz-reanalyze"] = function (button) {
      C.guarded(button, reheader);
    };

    // The column names depend on the header rows: read them again as soon as they change.
    ["wiz-headerrow", "wiz-headerrows", "wiz-noheader"].forEach(function (id) {
      $(id).addEventListener("change", function () {
        C.guarded(null, reheader);
      });
    });

    C.actions["wiz-add-rule"] = function () {
      const text = $("wiz-tr-text").value.trim();
      if (!text) {
        $("wiz-tr-text").focus();
        return;
      }
      state.rules.push({ op: $("wiz-tr-op").value, text: text, type: $("wiz-tr-type").value });
      $("wiz-tr-text").value = "";
      renderRules();
    };

    C.actions["wiz-rebuild"] = rebuild;

    C.actions["wiz-test"] = function (button) {
      C.guarded(button, async function () {
        const result = await C.api("/profiles/test", { form: testBody($("wiz-yaml").value, state.file) });
        showTest($("wiz-result"), result);
      });
    };

    C.submits["wiz-save"] = function (form) {
      C.guarded(form.querySelector("button[type=submit]"), async function () {
        let text = $("wiz-yaml").value;
        try {
          const draft = JSON.parse(text); // the text is still the JSON built by the steps
          draft.name = $("wiz-name").value.trim();
          const description = $("wiz-description").value.trim();
          if (description) {
            draft.description = description;
          }
          text = JSON.stringify(draft, null, 2) + "\n";
        } catch (_e) {
          /* edited as YAML: it goes as it is */
        }
        const result = await C.api("/profiles", { json: { yaml: text } });
        C.goto("/profiles/" + result.id + "/verify");
      });
    };

    renderRules();
    show(1, false);
  }

  fillAccounts();
})();
