/* Categories and rules: tree edits, ordered rules, rule test and the bulk application job. */
(function () {
  "use strict";
  const C = window.CaudalUI;
  if (!C) {
    return;
  }
  const $ = function (id) {
    return document.getElementById(id);
  };

  function messages() {
    const tpl = $("tpl-rules-msgs");
    const map = {};
    if (tpl) {
      tpl.content.querySelectorAll("[data-k]").forEach(function (n) {
        map[n.dataset.k] = n.textContent;
      });
    }
    return map;
  }
  const msg = messages();

  function fmt(text, values) {
    return text.replace(/%\((\w+)\)s/g, function (_m, key) {
      return String(values[key]);
    });
  }

  // ------------------------------------------------------------------ names and lazy selects
  C.nameCategories(document).catch(function () {
    /* the ids stay */
  });
  const accountNodes = document.querySelectorAll("[data-account-id]");
  if (accountNodes.length) {
    C.accounts()
      .then(function (list) {
        const byId = {};
        list.forEach(function (a) {
          byId[a.id] = a.name;
        });
        accountNodes.forEach(function (n) {
          if (byId[n.dataset.accountId]) {
            n.textContent = byId[n.dataset.accountId];
          }
        });
      })
      .catch(function () {
        /* the ids stay */
      });
  }
  document.querySelectorAll("select[data-lazy]").forEach(function (select) {
    const kind = select.dataset.lazy;
    const load = kind === "accounts" ? C.accounts() : C.categories();
    load
      .then(function (list) {
        list.forEach(function (item) {
          if (item.archived) {
            return;
          }
          const opt = document.createElement("option");
          opt.value = String(item.id);
          opt.textContent = kind === "accounts" ? item.name : item.label;
          opt.disabled = kind === "categories" && !item.assignable;
          select.appendChild(opt);
        });
        if (select.dataset.preselect) {
          select.value = select.dataset.preselect;
        }
      })
      .catch(C.fail);
  });
  if ($("rule-form") && $("rule-form").hasAttribute("data-proposal")) {
    // opened from a movement: the proposal is in the form, the category is the user's choice
    window.caudal.reveal($("rule-form-card"));
    $("rule-form-card").scrollIntoView();
    $("rule-category").focus();
  }

  // ------------------------------------------------------------------ category tree
  // Sends the form. The original name of a renamed category, or almost the name of another one, is
  // refused once, saying which one it is; pressing again with the same name goes ahead.
  async function sendCategory(form, path, body, nameField) {
    const chosen = JSON.stringify([body.name, body.parent_id || null, body.kind || null]);
    if (form.dataset.confirmedName === chosen) {
      body.allow_factory_name = true;
      if (path === "/categories") {
        body.allow_similar = true;
      }
    }
    try {
      await C.api(path, { json: body });
    } catch (err) {
      const similar = err.code === "E_CATEGORY_SIMILAR";
      if (!similar && err.code !== "E_CATEGORY_FACTORY_NAME") {
        throw err;
      }
      const current = similar ? await labelOf(err.data.detail.category_id) : renamedAs(body.name);
      form.dataset.confirmedName = chosen;
      nameField.setAttribute("aria-invalid", "true");
      C.notify(fmt(similar ? categoryMsg.similar : categoryMsg.factory_name, { name: body.name, current: current }), "warning");
      return;
    }
    window.location.reload();
  }

  const categoryMsg = {};
  if ($("tpl-category-msgs")) {
    $("tpl-category-msgs").content.querySelectorAll("[data-k]").forEach(function (n) {
      categoryMsg[n.dataset.k] = n.textContent;
    });
  }

  function folded(text) {
    return text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/\s+/g, " ").trim().toLowerCase();
  }

  async function labelOf(id) {
    const found = (await C.categories()).find(function (c) {
      return c.id === id;
    });
    return found ? found.label : "";
  }

  function renamedAs(name) {
    const found = Array.prototype.filter.call(document.querySelectorAll("[data-factory-names]"), function (n) {
      return JSON.parse(n.dataset.factoryNames).some(function (x) {
        return folded(x) === folded(name);
      });
    })[0];
    return found ? found.textContent.trim() : "";
  }

  // The first subcategory of a category that has something asks what to do with it (SPEC 16.2.2):
  // "new", "other", "later", or null when the user gives up.
  function askFirst(parentId, childName) {
    const dialog = $("first-child");
    const what = JSON.parse(dialog.dataset.firstChild)[String(parentId)];
    if (!what) {
      return Promise.resolve("later");
    }
    $("first-child-what").textContent = what;
    const first = dialog.querySelector('button[value="new"]');
    first.textContent = fmt(first.dataset.label, { name: childName.trim() });
    return new Promise(function (resolve) {
      dialog.returnValue = "";
      dialog.addEventListener("close", function () {
        resolve(dialog.returnValue || null);
      }, { once: true });
      dialog.showModal();
    });
  }
  if ($("first-child")) {
    $("first-child").addEventListener("click", function (event) {
      const button = event.target.closest("button");
      if (button) {
        $("first-child").close(button.value);
      }
    });
  }

  C.submits["category-create"] = function (form) {
    C.guarded(form.querySelector("button[type=submit]"), async function () {
      const parent = $("nc-parent").value;
      const body = { name: $("nc-name").value };
      if (parent) {
        body.parent_id = Number(parent);
      } else {
        body.kind = $("nc-kind").value;
      }
      if (parent) {
        body.existing = await askFirst(body.parent_id, body.name);
        if (body.existing === null) {
          return;
        }
      }
      await sendCategory(form, "/categories", body, $("nc-name"));
    });
  };

  C.submits["category-save"] = function (form) {
    C.guarded(form.querySelector("button[type=submit]"), async function () {
      const body = {
        name: form.querySelector('[data-role="name"]').value,
        sort_order: Number(form.querySelector('[data-role="sort_order"]').value || 0),
      };
      const parent = form.querySelector('[data-role="parent"]');
      if (parent && !parent.options[parent.selectedIndex].defaultSelected) {
        body.parent_id = parent.value ? Number(parent.value) : null;
        if (body.parent_id) {
          body.existing = await askFirst(body.parent_id, body.name);
          if (body.existing === null) {
            return;
          }
        }
      }
      await sendCategory(form, "/categories/" + form.dataset.id, body, form.querySelector('[data-role="name"]'));
    });
  };

  C.actions["archive-category"] = function (button) {
    C.guarded(button, async function () {
      const body = { archived: button.dataset.archived === "true" };
      if (!body.archived && button.dataset.parent) {
        body.existing = await askFirst(button.dataset.parent, button.dataset.name);
        if (body.existing === null) {
          return;
        }
      }
      await C.api("/categories/" + button.dataset.id + "/archive", { json: body });
      window.location.reload();
    });
  };

  // ------------------------------------------------------------------ rules
  const page = document.querySelector('[data-page="rules"]');
  if (!page) {
    return;
  }

  function ruleRows() {
    return Array.prototype.slice.call(page.querySelectorAll("tr[data-rule]"));
  }

  function ruleOf(id) {
    const row = page.querySelector('tr[data-rule-id="' + id + '"]');
    return row ? JSON.parse(row.dataset.rule) : null;
  }

  function bodyOf(rule, changes) {
    const body = {
      field: rule.field,
      op: rule.op,
      value: rule.value,
      sign: rule.sign,
      category_id: rule.category_id,
      priority: rule.priority,
      active: rule.active,
    };
    if (rule.account_id) {
      body.account_id = rule.account_id;
    }
    return Object.assign(body, changes || {});
  }

  function move(button, delta) {
    C.guarded(button, async function () {
      const ids = ruleRows().map(function (row) {
        return Number(row.dataset.ruleId);
      });
      const at = ids.indexOf(Number(button.dataset.id));
      const to = at + delta;
      if (at < 0 || to < 0 || to >= ids.length) {
        return;
      }
      ids.splice(to, 0, ids.splice(at, 1)[0]);
      await C.api("/categories/rules/reorder", { json: { ids: ids } });
      window.location.reload();
    });
  }
  C.actions["rule-up"] = function (button) {
    move(button, -1);
  };
  C.actions["rule-down"] = function (button) {
    move(button, 1);
  };

  C.actions["rule-toggle"] = function (button) {
    const rule = ruleOf(button.dataset.id);
    C.guarded(button, async function () {
      await C.api("/categories/rules/" + rule.id, { json: bodyOf(rule, { active: !rule.active }) });
      window.location.reload();
    });
  };

  C.actions["rule-delete"] = function (button) {
    if (button.dataset.armed !== "1") {
      button.dataset.armed = "1";
      C.notify(msg.confirm_delete, "info");
      return;
    }
    C.guarded(button, async function () {
      await C.api("/categories/rules/" + button.dataset.id + "/delete", { method: "POST" });
      window.location.reload();
    });
  };

  // The category of a rule being edited, also one that is no longer offered (archived, or with
  // subcategories now): it stays selected, so the rule can be saved or turned off as it is.
  async function chooseCategory(id) {
    const select = $("rule-category");
    const value = id === null ? "" : String(id);
    select.value = value;
    if (select.value !== value) {
      const found = (await C.api("/categories?archived=true")).categories.filter(function (c) {
        return c.id === id;
      })[0];
      if (found) {
        select.appendChild(C.el("option", { value: value, text: found.full_name }));
        select.value = value;
      }
    }
    if (select.selectedIndex >= 0) {
      select.options[select.selectedIndex].disabled = false;
    }
    if (window.CaudalPicker) {
      window.CaudalPicker.refresh(select);
    }
  }

  function fillForm(rule) {
    $("rule-form").dataset.id = rule ? String(rule.id) : "";
    $("rule-field").value = rule ? rule.field : "description";
    $("rule-op").value = rule ? rule.op : "contains";
    $("rule-value").value = rule ? rule.value : "";
    $("rule-sign").value = rule ? rule.sign : "any";
    $("rule-account").value = rule && rule.account_id ? String(rule.account_id) : "";
    chooseCategory(rule ? rule.category_id : null).catch(C.fail);
    $("rule-active").checked = rule ? rule.active : true;
    $("rule-test-result").textContent = "";
  }

  C.actions["rule-edit"] = function (button) {
    fillForm(ruleOf(button.dataset.id));
    window.caudal.reveal($("rule-form-card"));
    $("rule-form-card").scrollIntoView();
    $("rule-value").focus();
  };
  C.actions["rule-reset"] = function () {
    fillForm(null);
  };

  function formRule() {
    const rule = {
      field: $("rule-field").value,
      op: $("rule-op").value,
      value: $("rule-value").value,
      sign: $("rule-sign").value,
      category_id: Number($("rule-category").value || 0),
      active: $("rule-active").checked,
    };
    if ($("rule-account").value) {
      rule.account_id = Number($("rule-account").value);
    }
    return rule;
  }

  // True when the form holds exactly the saved rule `id` (the block application uses saved rules).
  function unchanged(id, rule) {
    const saved = id ? ruleOf(id) : null;
    if (!saved) {
      return false;
    }
    return (
      saved.field === rule.field &&
      saved.op === rule.op &&
      normalize(saved.value) === normalize(rule.value) &&
      saved.sign === rule.sign &&
      Number(saved.account_id || 0) === Number(rule.account_id || 0) &&
      Number(saved.category_id) === rule.category_id &&
      Boolean(saved.active) === rule.active
    );
  }

  C.submits["rule-save"] = function (form) {
    C.guarded(form.querySelector("button[type=submit]"), async function () {
      const id = form.dataset.id;
      const body = formRule();
      if (id) {
        const current = ruleOf(id);
        body.priority = current.priority;
        await C.api("/categories/rules/" + id, { json: body });
      } else {
        await C.api("/categories/rules", { json: body });
      }
      window.location.reload();
    });
  };

  // The same normalization the server applies to rule texts (NFC, spaces, case).
  function normalize(text) {
    return String(text)
      .normalize("NFC")
      .replace(/\ufeff/g, "")
      .replace(/[\u00a0\u202f\u2007]/g, " ")
      .split(/\s+/)
      .filter(Boolean)
      .join(" ")
      .toLowerCase()
      .normalize("NFC");
  }

  function fits(rule, movement, value) {
    if (rule.account_id && Number(rule.account_id) !== movement.account_id) {
      return false;
    }
    const amount = Number(movement.amount); // display-only comparison of the sign
    if (rule.sign === "positive" && !(amount > 0)) {
      return false;
    }
    if (rule.sign === "negative" && !(amount < 0)) {
      return false;
    }
    const raw = movement[rule.field];
    if (raw === null || raw === undefined) {
      return false;
    }
    const text = normalize(raw);
    if (rule.op === "equals") {
      return text === value;
    }
    if (rule.op === "starts_with") {
      return text.indexOf(value) === 0;
    }
    return text.indexOf(value) >= 0;
  }

  C.actions["rule-test"] = function (button) {
    const rule = formRule();
    const value = normalize(rule.value);
    if (!value) {
      $("rule-value").focus();
      return;
    }
    C.guarded(button, async function () {
      let matched = 0;
      let checked = 0;
      // How the matches stand for the block application, which only fills categorizable
      // movements without category and never touches a manual assignment (SPEC 5.10).
      const kinds = { free: 0, assigned: 0, manual: 0, outside: 0 };
      for (let pageNo = 1; pageNo <= 10; pageNo += 1) {
        const data = await C.api("/movements?page=" + pageNo);
        data.items.forEach(function (movement) {
          checked += 1;
          if (fits(rule, movement, value)) {
            matched += 1;
            if (!movement.categorizable) {
              kinds.outside += 1;
            } else if (movement.category_source === "manual") {
              kinds.manual += 1;
            } else if (movement.category_id !== null && movement.category_id !== undefined) {
              kinds.assigned += 1;
            } else {
              kinds.free += 1;
            }
          }
        });
        if (data.items.length < data.page_size || pageNo * data.page_size >= data.total) {
          break;
        }
      }
      const out = $("rule-test-result");
      out.replaceChildren(C.el("span", { text: fmt(msg.test, { n: matched, t: checked }) }));
      if (matched > 0) {
        const ul = C.el("ul", {});
        ul.appendChild(C.el("li", { text: fmt(msg.test_free, { n: kinds.free }) }));
        if (kinds.assigned) {
          ul.appendChild(C.el("li", { text: fmt(msg.test_assigned, { n: kinds.assigned }) }));
        }
        if (kinds.manual) {
          ul.appendChild(C.el("li", { text: fmt(msg.test_manual, { n: kinds.manual }) }));
        }
        if (kinds.outside) {
          ul.appendChild(C.el("li", { text: fmt(msg.test_outside, { n: kinds.outside }) }));
        }
        out.appendChild(ul);
      }
      if (!unchanged($("rule-form").dataset.id, rule)) {
        out.appendChild(C.el("p", { text: msg.test_unsaved }));
      }
    });
  };

  // ------------------------------------------------------------------ bulk application
  let pending = null; // options and fingerprint of the last preview

  C.submits["bulk-preview"] = function () {
    C.guarded($("bulk-preview-btn"), async function () {
      const body = { only_uncategorized: $("bulk-only").checked };
      if ($("bulk-from").value) {
        body.date_from = $("bulk-from").value;
      }
      if ($("bulk-to").value) {
        body.date_to = $("bulk-to").value;
      }
      const preview = await C.api("/categories/rules/apply/preview", { json: body });
      pending = Object.assign({}, body, { fingerprint: preview.fingerprint });
      const names = {};
      (await C.categories()).forEach(function (c) {
        names[String(c.id)] = c.label;
      });
      $("bulk-summary").textContent = fmt(msg.summary, { changes: preview.changes, scanned: preview.scanned });
      if (preview.changes === 0 && body.only_uncategorized) {
        $("bulk-summary").appendChild(C.el("span", { text: " " + msg.bulk_none }));
      }
      const ul = $("bulk-categories");
      ul.replaceChildren();
      Object.keys(preview.by_category).forEach(function (key) {
        const label = key === "" ? msg.removed : names[key] || "#" + key;
        ul.appendChild(C.el("li", { text: label + ": " + preview.by_category[key] }));
      });
      $("bulk-confirm-btn").disabled = preview.changes === 0;
      $("bulk-preview").hidden = false;
    });
  };

  function poll(jobId) {
    const out = $("bulk-status");
    window.setTimeout(function () {
      C.api("/categories/rules/apply/status/" + encodeURIComponent(jobId))
        .then(function (job) {
          if (job.state === "done") {
            out.textContent = fmt(msg.job_done, { changed: job.changed, scanned: job.scanned });
            $("bulk-preview").hidden = true;
            return;
          }
          if (job.state === "failed") {
            out.textContent = C.ui("failed_job") + " (" + (job.error || "E_INTERNAL") + ")";
            return;
          }
          out.textContent = job.state === "running" ? C.ui("job_running") : C.ui("job_queued");
          poll(jobId);
        })
        .catch(function (err) {
          C.fail(err);
        });
    }, 2000);
  }

  C.actions["bulk-confirm"] = function (button) {
    if (!pending) {
      return;
    }
    C.guarded(button, async function () {
      const job = await C.api("/categories/rules/apply/confirm", { json: pending });
      $("bulk-status").textContent = C.ui("job_queued");
      poll(job.job_id);
    });
  };
})();
