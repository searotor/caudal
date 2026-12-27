/* Category picker (SPEC 16.2.4) over every <select data-category-picker>: the select stays the
   control that is sent. One panel serves the whole page; the tree is read once from
   GET /categories. What is offered are the options of the select, so each screen limits them
   there. Plain DOM, nothing built from HTML strings, nothing kept in the browser. */
(function () {
  "use strict";
  if (window.CaudalPicker) {
    return;
  }
  const base = document.body.getAttribute("data-base-path") || "";
  const KINDS = ["expense", "income", "internal"];
  const SENSES = { expense: "expense", negative: "expense", income: "income", positive: "income" };
  const MOST_USED = 5;

  let texts = {};
  const node = document.querySelector("[data-picker-texts]");
  if (node) {
    texts = JSON.parse(node.getAttribute("data-picker-texts"));
  }

  let tree = null; // promise of the categories, in the order of the tree
  let ui = null; // the panel, built at the first opening
  let current = null; // {select, trigger, cats} of the open panel
  let drill = 0; // id of the category whose subcategories are shown
  let all = false; // also the kinds of the other sense
  let items = []; // {element, run} of the options shown
  let active = 0;

  function load() {
    if (!tree) {
      tree = fetch(base + "/categories?archived=true", {
        headers: { Accept: "application/json" },
        credentials: "same-origin",
      })
        .then(function (response) {
          if (!response.ok) {
            throw new Error(String(response.status));
          }
          return response.json();
        })
        .then(function (data) {
          return data.categories;
        });
      tree.catch(function () {
        tree = null;
      });
    }
    return tree;
  }

  function make(tag, className, text) {
    const element = document.createElement(tag);
    if (className) {
      element.className = className;
    }
    if (text !== undefined) {
      element.textContent = text;
    }
    return element;
  }

  // Lower case without accents; as long as the composed text, so a match keeps its place.
  function fold(text) {
    return text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  }

  // ------------------------------------------------------------------ the field

  function chosen(select) {
    const option = select.options[select.selectedIndex];
    return option && !(option.value === "" && select.required) ? option : null;
  }

  function refresh(select) {
    const trigger = select.pickerTrigger;
    if (!trigger) {
      return;
    }
    const option = chosen(select);
    const text = option ? option.textContent.trim() : texts.choose;
    trigger.firstChild.textContent = text;
    trigger.classList.toggle("none", !option || option.value === "" || option.value === "none");
    trigger.disabled = select.disabled;
    trigger.setAttribute("aria-label", trigger.dataset.label + ": " + text);
    if (select.getAttribute("aria-invalid") === "true") {
      trigger.setAttribute("aria-invalid", "true");
    } else {
      trigger.removeAttribute("aria-invalid");
    }
  }

  function enhance(select) {
    select.setAttribute("data-picker-on", "");
    select.classList.add("picker-source");
    select.tabIndex = -1;
    select.setAttribute("aria-hidden", "true");
    const trigger = make("button", "picker-trigger");
    trigger.type = "button";
    trigger.id = select.id + "-picker";
    trigger.setAttribute("aria-haspopup", "dialog");
    trigger.setAttribute("aria-expanded", "false");
    trigger.appendChild(make("span"));
    const label = document.querySelector('label[for="' + select.id + '"]');
    trigger.dataset.label = label ? label.textContent.replace("*", "").trim() : texts.title;
    if (label) {
      label.htmlFor = trigger.id;
    }
    select.after(trigger);
    select.pickerTrigger = trigger;
    trigger.addEventListener("click", function () {
      if (current && current.trigger === trigger) {
        shut(true);
      } else {
        open(select, trigger);
      }
    });
    select.addEventListener("change", function () {
      select.removeAttribute("aria-invalid");
      refresh(select);
    });
    // the browser cannot show its message on a control out of sight
    select.addEventListener("invalid", function (event) {
      event.preventDefault();
      select.setAttribute("aria-invalid", "true");
      refresh(select);
      trigger.focus();
    });
    new MutationObserver(function () {
      refresh(select);
    }).observe(select, { childList: true, subtree: true, attributes: true, attributeFilter: ["aria-invalid", "disabled", "selected"] });
    refresh(select);
  }

  function enhanceAll() {
    document.querySelectorAll("select[data-category-picker]:not([data-picker-on])").forEach(enhance);
    if (document.querySelector("select[data-picker-on]")) {
      load(); // ahead of the first opening
    }
  }

  // ------------------------------------------------------------------ the panel

  function build() {
    const shade = make("div", "picker-shade");
    shade.hidden = true;
    const panel = make("div", "picker-panel");
    panel.hidden = true;
    panel.tabIndex = -1;
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-label", texts.title);
    const top = make("div", "picker-top");
    const input = make("input");
    input.type = "text";
    input.id = "picker-search";
    input.autocomplete = "off";
    input.spellcheck = false;
    input.placeholder = texts.search;
    [["role", "combobox"], ["aria-expanded", "true"], ["aria-controls", "picker-list"], ["aria-autocomplete", "list"], ["aria-label", texts.search], ["autocapitalize", "none"]].forEach(function (pair) {
      input.setAttribute(pair[0], pair[1]);
    });
    const close = make("button", "picker-close", texts.close);
    close.type = "button";
    top.append(input, close);
    const list = make("div", "picker-list");
    list.id = "picker-list";
    list.setAttribute("role", "listbox");
    list.setAttribute("aria-label", texts.list);
    const empty = make("p", "picker-empty");
    empty.setAttribute("role", "status");
    panel.append(top, list, empty);
    const live = make("p", "sr-only");
    live.setAttribute("role", "status");
    document.body.append(shade, panel, live);
    input.addEventListener("input", draw);
    close.addEventListener("click", function () {
      shut(true);
    });
    shade.addEventListener("click", function () {
      shut(true);
    });
    panel.addEventListener("keydown", keys);
    // a click on an option leaves the focus where it was, so typing still searches
    list.addEventListener("mousedown", function (event) {
      event.preventDefault();
    });
    ui = { shade: shade, panel: panel, input: input, list: list, empty: empty, live: live, close: close };
  }

  function senseOf(select) {
    if (select.dataset.sense) {
      return select.dataset.sense;
    }
    const from = select.dataset.senseFrom || "";
    if (from === "selection" && select.form) {
      const found = new Set();
      document.querySelectorAll('input[data-sense][form="' + select.form.id + '"]:checked').forEach(function (box) {
        found.add(box.dataset.sense);
      });
      return found.size === 1 ? Array.from(found)[0] : "";
    }
    if (from.indexOf("field:") === 0) {
      const field = document.getElementById(from.slice(6));
      return (field && SENSES[field.value]) || "";
    }
    return "";
  }

  // The categories the select offers, in the order of the tree.
  function offered(select, categories) {
    const options = new Map();
    Array.prototype.forEach.call(select.options, function (option) {
      if (/^[0-9]+$/.test(option.value) && !option.hidden) {
        options.set(Number(option.value), option);
      }
    });
    const found = categories.filter(function (c) {
      return options.has(c.id);
    });
    const kids = new Map();
    found.forEach(function (c) {
      if (options.has(c.parent_id)) {
        kids.set(c.parent_id, (kids.get(c.parent_id) || []).concat([c]));
      }
    });
    return found.map(function (c) {
      return {
        id: c.id,
        parent: options.has(c.parent_id) ? c.parent_id : 0,
        kind: c.kind,
        name: options.has(c.parent_id) ? c.name : c.parent_id ? c.full_name : c.name,
        full: c.full_name,
        uses: c.recent_uses,
        kids: kids.get(c.id) || [],
        choose: !options.get(c.id).disabled && !kids.has(c.id),
      };
    });
  }

  function open(select, trigger) {
    if (!ui) {
      build();
    }
    shut(false);
    const wanted = { select: select, trigger: trigger, cats: [] };
    current = wanted;
    load().then(
      function (categories) {
        if (current !== wanted || !select.isConnected) {
          return;
        }
        wanted.cats = offered(select, categories);
        const start = Number(select.dataset.pickerStart || 0);
        drill = wanted.cats.some(function (c) {
          return c.id === start && c.kids.length;
        }) ? start : 0;
        all = false;
        ui.input.value = "";
        trigger.setAttribute("aria-expanded", "true");
        ui.panel.hidden = false;
        ui.shade.hidden = window.innerWidth > 600;
        // placed before it is drawn: drawing scrolls the list, never the page
        place();
        draw();
        // on touch the keyboard waits until the search box is touched
        const fine = window.matchMedia("(pointer: fine)").matches;
        (fine ? ui.input : ui.panel).focus({ preventScroll: true });
      },
      function () {
        current = null;
        ui.live.textContent = texts.failed;
        if (window.caudal) {
          window.caudal.notify("error", texts.failed);
        }
      }
    );
  }

  function shut(focus) {
    if (!current) {
      return;
    }
    const trigger = current.trigger;
    current = null;
    trigger.setAttribute("aria-expanded", "false");
    ui.panel.hidden = true;
    ui.shade.hidden = true;
    if (focus && trigger.isConnected) {
      trigger.focus({ preventScroll: true });
    }
  }

  function place() {
    if (!current || ui.panel.hidden) {
      return;
    }
    const style = ui.panel.style;
    const view = window.visualViewport;
    const height = view ? view.height : window.innerHeight;
    const offset = view ? view.offsetTop : 0;
    if (window.innerWidth <= 600) {
      const sheet = Math.min(height - 24, 560);
      style.height = sheet + "px";
      style.top = offset + height - sheet + "px";
      style.left = "0";
      return;
    }
    const box = current.trigger.getBoundingClientRect();
    const below = window.innerHeight - box.bottom - 14;
    const above = box.top - 14;
    const up = below < 300 && above > below;
    const tall = Math.min(440, Math.max(200, up ? above : below));
    const width = document.documentElement.clientWidth;
    style.height = tall + "px";
    style.left = Math.max(12, Math.min(box.left, width - ui.panel.offsetWidth - 12)) + window.scrollX + "px";
    style.top = (up ? box.top - tall - 6 : box.bottom + 6) + window.scrollY + "px";
  }

  // ------------------------------------------------------------------ the list

  function choose(value) {
    const select = current.select;
    const trigger = current.trigger;
    shut(false);
    select.value = value;
    select.dispatchEvent(new Event("input", { bubbles: true }));
    select.dispatchEvent(new Event("change", { bubbles: true }));
    refresh(select);
    ui.live.textContent = trigger.firstChild.textContent;
    trigger.focus({ preventScroll: true });
  }

  function add(group, text, run, how) {
    const element = make("div", "picker-option" + (how.kind ? " " + how.kind : ""));
    element.setAttribute("role", "option");
    element.id = "picker-option-" + items.length;
    const name = make("b");
    const at = how.query ? fold(text).indexOf(how.query) : -1;
    if (at >= 0) {
      const end = at + how.query.length;
      name.append(text.slice(0, at), make("mark", "", text.slice(at, end)), text.slice(end));
    } else {
      name.textContent = text;
    }
    if (how.kind === "back") {
      element.appendChild(make("i", "picker-go"));
    }
    element.appendChild(name);
    if (how.count) {
      element.append(make("small", "", String(how.count)), make("i", "picker-go"));
    }
    const selected = how.value !== undefined && how.value === (chosen(current.select) || {}).value;
    element.classList.toggle("selected", selected);
    element.setAttribute("aria-selected", selected ? "true" : "false");
    const index = items.length;
    element.addEventListener("click", run);
    element.addEventListener("pointermove", function (event) {
      if (event.pointerType === "mouse" && active !== index) {
        active = index;
        mark(false);
      }
    });
    items.push({ element: element, run: run });
    group.appendChild(element);
  }

  function group(heading) {
    const element = make("div");
    element.setAttribute("role", "group");
    if (heading) {
      const title = make("div", "picker-group", heading);
      title.setAttribute("role", "presentation");
      element.setAttribute("aria-label", heading);
      element.appendChild(title);
    }
    ui.list.appendChild(element);
    return element;
  }

  function leaf(into, category, text, query) {
    const value = String(category.id);
    add(into, text, function () {
      choose(value);
    }, { value: value, query: query });
  }

  function go(id) {
    return function () {
      drill = id;
      ui.input.value = "";
      draw();
    };
  }

  function search(query, sense) {
    const found = current.cats.filter(function (c) {
      return c.choose && fold(c.full).indexOf(query) >= 0;
    });
    const first = found.filter(function (c) {
      return !sense || c.kind === sense;
    });
    if (first.length) {
      const into = group();
      first.forEach(function (c) {
        leaf(into, c, c.full, query);
      });
      return;
    }
    KINDS.forEach(function (kind) {
      const same = found.filter(function (c) {
        return c.kind === kind;
      });
      if (same.length) {
        const into = group(texts[kind]);
        same.forEach(function (c) {
          leaf(into, c, c.full, query);
        });
      }
    });
    if (!found.length) {
      ui.empty.textContent = texts.empty;
    }
  }

  function root(sense) {
    const cats = current.cats;
    const shown = KINDS.filter(function (kind) {
      return cats.some(function (c) {
        return c.kind === kind;
      });
    });
    const first = sense && shown.indexOf(sense) >= 0 ? sense : "";
    const kinds = !first ? shown : all ? [first].concat(shown.filter(function (k) { return k !== first; })) : [first];
    const leaves = cats.filter(function (c) {
      return c.choose && kinds.indexOf(c.kind) >= 0;
    });
    const used = leaves
      .filter(function (c) {
        return c.uses > 0;
      })
      .sort(function (a, b) {
        return b.uses - a.uses;
      })
      .slice(0, MOST_USED);
    if (used.length && leaves.length > MOST_USED) {
      const into = group(texts.most);
      used.forEach(function (c) {
        leaf(into, c, c.full);
      });
    }
    kinds.forEach(function (kind) {
      const into = group(texts[kind]);
      cats.forEach(function (c) {
        if (c.parent || c.kind !== kind) {
          return;
        }
        if (c.kids.length) {
          add(into, c.name, go(c.id), { count: c.kids.length });
        } else if (c.choose) {
          leaf(into, c, c.name);
        }
      });
    });
    const last = group();
    if (kinds.length < shown.length) {
      add(last, first === "income" ? texts.more_income : texts.more_expense, function () {
        all = true;
        draw();
      }, { kind: "more" });
    }
    Array.prototype.forEach.call(current.select.options, function (option) {
      if (option.hidden || (option.value !== "" && option.value !== "none")) {
        return;
      }
      const placeholder = option.value === "" && current.select.required;
      if (placeholder && current.select.value === "") {
        return;
      }
      const removes = placeholder || option.value === "none" || current.select.hasAttribute("data-blank-removes");
      add(last, placeholder ? texts.clear : option.textContent.trim(), function () {
        choose(option.value);
      }, { kind: "clear" + (removes ? " removes" : ""), value: placeholder ? undefined : option.value });
    });
  }

  function draw() {
    const query = fold(ui.input.value.trim());
    const sense = senseOf(current.select);
    items = [];
    ui.list.replaceChildren();
    ui.empty.textContent = "";
    const parent = drill && current.cats.filter(function (c) {
      return c.id === drill;
    })[0];
    if (query) {
      search(query, sense);
    } else if (parent) {
      const into = group();
      add(into, parent.name, go(0), { kind: "back" });
      parent.kids.forEach(function (child) {
        const found = current.cats.filter(function (c) {
          return c.id === child.id;
        })[0];
        if (found.choose) {
          leaf(into, found, found.name);
        }
      });
    } else {
      root(sense);
    }
    ui.list.scrollTop = 0;
    active = parent && !query && items.length > 1 ? 1 : 0;
    mark(true);
  }

  function mark(scroll) {
    items.forEach(function (item, index) {
      item.element.classList.toggle("on", index === active);
    });
    const item = items[active];
    if (!item) {
      ui.input.removeAttribute("aria-activedescendant");
      return;
    }
    ui.input.setAttribute("aria-activedescendant", item.element.id);
    if (scroll) {
      const row = item.element.getBoundingClientRect();
      const view = ui.list.getBoundingClientRect();
      if (row.top < view.top) {
        ui.list.scrollTop -= view.top - row.top;
      } else if (row.bottom > view.bottom) {
        ui.list.scrollTop += row.bottom - view.bottom;
      }
    }
  }

  function keys(event) {
    const count = items.length;
    const key = event.key;
    if (key === "Escape" || key === "Tab") {
      event.stopPropagation();
      shut(true);
    } else if (key === "ArrowDown" || key === "ArrowUp") {
      active = count ? (active + (key === "ArrowDown" ? 1 : count - 1)) % count : 0;
      mark(true);
    } else if (key === "Home" || key === "End") {
      active = key === "Home" ? 0 : Math.max(0, count - 1);
      mark(true);
    } else if (key === "Enter" && event.target !== ui.close) {
      if (items[active]) {
        items[active].run();
      }
    } else if (key === "Backspace" && !ui.input.value && (drill || all)) {
      drill = 0;
      all = false;
      draw();
    } else {
      return;
    }
    event.preventDefault();
  }

  // ------------------------------------------------------------------ page events

  document.addEventListener("pointerdown", function (event) {
    if (current && !ui.panel.contains(event.target) && !current.trigger.contains(event.target)) {
      shut(false);
    }
  });
  window.addEventListener("resize", place);
  document.addEventListener("scroll", function (event) {
    if (current && event.target !== ui.list && window.innerWidth > 600) {
      place();
    }
  }, true);
  if (window.visualViewport) {
    window.visualViewport.addEventListener("resize", place);
    window.visualViewport.addEventListener("scroll", place);
  }
  document.addEventListener("htmx:afterSettle", function () {
    if (current && !current.trigger.isConnected) {
      shut(false);
    }
    enhanceAll();
  });
  document.addEventListener("reset", function (event) {
    const form = event.target;
    window.setTimeout(function () {
      form.querySelectorAll("select[data-picker-on]").forEach(refresh);
    }, 0);
  });

  window.CaudalPicker = { refresh: refresh };
  enhanceAll();
})();
