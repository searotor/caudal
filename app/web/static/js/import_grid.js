/*
 * "File" tab of the import preview (SPEC 6.7, 10.2): an editable view of the rows the reader found.
 *
 * Every text that comes from the file is written with textContent; no HTML string is ever built.
 * Nothing is kept in the browser: pending operations and the undo stack live in memory only.
 *
 * Rows created by operations that are not sent yet are named by a local token ("t1", "t2"...);
 * the token becomes "+k" in the request that creates the row and the real key afterwards.
 */
(function () {
  "use strict";

  const C = window.CaudalUI;
  if (!C) {
    return;
  }

  const PAGE_SIZE = 200;
  const MAX_DOM_ROWS = 1000;
  const UNDO_LIMIT = 100;
  const AUTO_MS = 3000;
  const BUSY_RETRY_MS = 5000;
  const CELL_MAX = 500;
  const REQUEST_MAX_BYTES = 4 * 1024 * 1024;
  const HISTORY_MAX_BYTES = 32 * 1024 * 1024;
  const BIDI = /[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/;

  // Same rule as app/imports/grid.py copy_guard (SPEC 6.7.7). The leading blanks are those
  // Python's lstrip() removes. After them, "-" goes unprefixed only if the rest is a number.
  const LEADING_BLANKS = /^[\t-\r\x1c- \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/;
  const NEGATIVE_NUMBER = /^-(?:[0-9]|[.,][0-9])[0-9.,]*$/;

  function copyGuard(text) {
    const first = text.charAt(0);
    const body = text.replace(LEADING_BLANKS, "");
    const head = body.charAt(0);
    const control = first !== "" && "\t\r\n".indexOf(first) >= 0;
    const formula = head !== "" && "=+@".indexOf(head) >= 0;
    if (control || formula || (head === "-" && !NEGATIVE_NUMBER.test(body))) {
      return "'" + text;
    }
    return text;
  }

  function byteSize(value) {
    return new TextEncoder().encode(JSON.stringify(value)).length;
  }

  function tsvField(text) {
    const value = copyGuard(text);
    return /[\t\r\n"]/.test(value) ? '"' + value.replace(/"/g, '""') + '"' : value;
  }

  function isTable(text) {
    return /[\t\r\n]/.test(text.replace(/(\r\n|\r|\n)$/, ""));
  }

  function columnName(n) {
    let out = "";
    let i = n;
    while (i > 0) {
      out = String.fromCharCode(65 + ((i - 1) % 26)) + out;
      i = Math.floor((i - 1) / 26);
    }
    return out;
  }

  // Control characters as symbols, direction characters as visible code points.
  function paintText(node, text) {
    let plain = "";
    Array.from(text).forEach(function (ch) {
      const code = ch.codePointAt(0);
      if (BIDI.test(ch)) {
        node.appendChild(document.createTextNode(plain));
        plain = "";
        const mark = document.createElement("span");
        mark.className = "bidi-char";
        mark.textContent = "U+" + code.toString(16).toUpperCase().padStart(4, "0");
        node.appendChild(mark);
      } else if (code < 32) {
        plain += String.fromCodePoint(0x2400 + code);
      } else if (code === 127) {
        plain += "\u2421";
      } else if (code >= 128 && code < 160) {
        plain += "\ufffd";
      } else {
        plain += ch;
      }
    });
    node.appendChild(document.createTextNode(plain));
  }

  function span(className, text) {
    const node = document.createElement("span");
    node.className = className;
    node.textContent = text;
    return node;
  }

  class Grid {
    constructor(root) {
      this.root = root;
      this.config = JSON.parse(root.querySelector("script.grid-config").textContent || "{}");
      this.texts = this.config.texts || {};
      this.page = root.closest('[data-page="import-batch"]');
      this.version = this.config.version;
      this.sheets = this.config.sheets || [];
      this.fieldColumns = this.config.field_columns || {};
      this.sheet = this.sheets.length ? this.sheets[0].index : 1;
      this.offset = 0;
      this.total = 0;
      this.rows = [];
      this.pending = [];
      this.pendingRedo = [];
      this.sending = [];
      this.undoStack = [];
      this.redoStack = [];
      this.marks = new Map();
      this.active = { row: 0, col: 1 };
      this.anchor = null;
      this.tokens = 0;
      this.inFlight = false;
      this.blocked = false;
      this.suspended = false;
      this.timer = null;
      this.editing = null;
      this.loadSeq = 0;
      this.mobile = window.matchMedia("(max-width: 39.99rem)");
      this.table = this.q("table.grid-table");
      this.editorInput = this.q(".grid-editor input");
      if (this.page) {
        this.page.dataset.gridVersion = String(this.version);
      }
      this.bind();
    }

    q(selector) {
      return this.root.querySelector(selector);
    }

    t(key, values) {
      let text = this.texts[key] || key;
      Object.keys(values || {}).forEach(function (name) {
        text = text.split("{" + name + "}").join(String(values[name]));
      });
      return text;
    }

    message(code, given) {
      return given || (this.config.errors || {})[code] || code;
    }

    // ------------------------------------------------------------------ events
    bind() {
      const self = this;
      this.root.addEventListener("click", function (event) {
        const button = event.target.closest("[data-grid]");
        if (button && !button.disabled) {
          self.command(button.dataset.grid);
          return;
        }
        const jump = event.target.closest("[data-jump-row]");
        if (jump) {
          event.preventDefault();
          self.goTo(Number(jump.dataset.jumpSheet), Number(jump.dataset.jumpRow), jump.dataset.jumpCol);
        }
      });
      // On the document, so that F8 and the shortcuts work before the grid has the focus.
      this.onKeyDown = function (event) {
        if (self.root.offsetParent !== null) {
          self.onKey(event);
        }
      };
      document.addEventListener("keydown", this.onKeyDown);
      this.root.addEventListener("input", function () {
        self.schedule();
      });
      this.table.addEventListener("click", function (event) {
        const cell = event.target.closest("td.grid-cell");
        if (cell && !(self.editing && self.editing.cell === cell)) {
          self.select(Number(cell.parentNode.dataset.index), Number(cell.dataset.col), event.shiftKey);
          if (self.mobile.matches) {
            self.openEditor();
          }
        }
      });
      this.table.addEventListener("dblclick", function (event) {
        if (event.target.closest("td.grid-cell") && !self.mobile.matches) {
          self.startEdit(null);
        }
      });
      this.table.addEventListener("copy", function (event) {
        self.onCopy(event);
      });
      this.table.addEventListener("paste", function (event) {
        self.onPaste(event);
      });
      this.editorInput.addEventListener("paste", function (event) {
        const text = event.clipboardData.getData("text/plain");
        if (isTable(text)) {
          event.preventDefault();
          self.pasteTable(text);
        }
      });
      this.q("#grid-sheet").addEventListener("change", function (event) {
        self.sheet = Number(event.target.value);
        self.active = { row: 0, col: 1 };
        self.anchor = null;
        self.load(0);
      });
      this.q("#grid-problems").addEventListener("change", function () {
        self.active = { row: 0, col: self.active.col };
        self.anchor = null;
        self.load(0);
      });
      this.q("#grid-auto").addEventListener("change", function () {
        self.schedule();
      });
      const dialog = this.q("dialog.grid-find");
      dialog.addEventListener("close", function () {
        if (dialog.returnValue === "replace") {
          self.replaceAll();
        }
        dialog.returnValue = "";
      });
      this.onUnload = function (event) {
        if (document.contains(self.root) && (self.pending.length || self.sending.length || self.editChanged())) {
          event.preventDefault();
          event.returnValue = "";
        }
      };
      window.addEventListener("beforeunload", this.onUnload);
      this.onSwap = function () {
        self.lockConfirm();
      };
      document.body.addEventListener("htmx:afterSettle", this.onSwap);
    }

    destroy() {
      window.clearTimeout(this.timer);
      document.removeEventListener("keydown", this.onKeyDown);
      window.removeEventListener("beforeunload", this.onUnload);
      document.body.removeEventListener("htmx:afterSettle", this.onSwap);
    }

    command(name) {
      const commands = {
        undo: () => this.undo(),
        redo: () => this.redo(),
        apply: () => this.apply(true),
        "insert-before": () => this.insert("before"),
        "insert-after": () => this.insert("after"),
        append: () => this.append(),
        "delete-rows": () => this.deleteRows(),
        find: () => this.openFind(),
        "next-problem": () => this.problem(1),
        "previous-problem": () => this.problem(-1),
        "load-more": () => this.loadMore(),
        "load-previous": () => this.loadPrevious(),
        "editor-save": () => this.saveEditor(),
        "editor-cancel": () => this.openEditor(),
        reload: () => {
          this.pending = [];
          this.sending = [];
          window.location.reload();
        },
      };
      if (commands[name]) {
        commands[name]();
      }
    }

    onKey(event) {
      const mod = event.ctrlKey || event.metaKey;
      const target = event.target;
      if (target.closest("dialog")) {
        return;
      }
      this.schedule();
      if (!this.root.contains(target) && target !== document.body && !target.matches("main")) {
        return;
      }
      if (mod && event.key === "Enter") {
        event.preventDefault();
        if (this.editing) {
          this.commitEdit();
        }
        this.apply(true);
        return;
      }
      if (event.key === "F8") {
        event.preventDefault();
        this.commitEdit();
        this.problem(event.shiftKey ? -1 : 1);
        return;
      }
      if (this.editing && target === this.editing.input) {
        if (event.key === "Enter") {
          event.preventDefault();
          this.commitEdit();
          this.move(1, 0, false);
        } else if (event.key === "Tab") {
          event.preventDefault();
          this.commitEdit();
          this.move(0, event.shiftKey ? -1 : 1, false);
        } else if (event.key === "Escape") {
          event.preventDefault();
          this.cancelEdit();
        }
        return;
      }
      if (target === this.editorInput) {
        if (event.key === "Enter") {
          event.preventDefault();
          this.saveEditor();
        }
        return;
      }
      if (target.matches("input, select, textarea")) {
        return;
      }
      const key = event.key.toLowerCase();
      if (mod && (key === "z" || key === "y")) {
        event.preventDefault();
        if (key === "y" || event.shiftKey) {
          this.redo();
        } else {
          this.undo();
        }
        return;
      }
      if (!target.matches("td.grid-cell")) {
        return;
      }
      const last = this.rows.length - 1;
      const cols = this.columns();
      const moves = {
        ArrowUp: [this.active.row - 1, this.active.col],
        ArrowDown: [this.active.row + 1, this.active.col],
        ArrowLeft: [this.active.row, this.active.col - 1],
        ArrowRight: [this.active.row, this.active.col + 1],
        Home: [mod ? 0 : this.active.row, 1],
        End: [mod ? last : this.active.row, cols],
        PageUp: [this.active.row - 20, this.active.col],
        PageDown: [this.active.row + 20, this.active.col],
      };
      if (moves[event.key]) {
        event.preventDefault();
        if (event.key === "PageDown" && moves[event.key][0] > last && this.hasMore()) {
          this.loadMore().then(() => this.select(moves[event.key][0], this.active.col, false, true));
          return;
        }
        this.select(moves[event.key][0], moves[event.key][1], event.shiftKey, true);
      } else if (event.key === "Enter" || event.key === "F2") {
        event.preventDefault();
        this.startEdit(null);
      } else if (event.key === "Delete" || event.key === "Backspace") {
        event.preventDefault();
        this.clearSelection();
      } else if (event.key.length === 1 && !mod) {
        event.preventDefault();
        this.startEdit(event.key);
      }
    }

    onCopy(event) {
      if (this.editing || !this.rows.length) {
        return;
      }
      const box = this.selection();
      const lines = [];
      for (let r = box.top; r <= box.bottom; r += 1) {
        const line = [];
        for (let c = box.left; c <= box.right; c += 1) {
          line.push(tsvField(this.rows[r].cells[c - 1] ? this.rows[r].cells[c - 1].t : ""));
        }
        lines.push(line.join("\t"));
      }
      event.clipboardData.setData("text/plain", lines.join("\n"));
      event.preventDefault();
    }

    onPaste(event) {
      if (this.editing) {
        return;
      }
      event.preventDefault();
      const text = event.clipboardData.getData("text/plain");
      if (isTable(text)) {
        this.pasteTable(text);
      } else if (this.rows[this.active.row]) {
        this.setCells([[this.active.row, this.active.col, text.replace(/(\r\n|\r|\n)$/, "").slice(0, CELL_MAX)]]);
      }
    }

    // ------------------------------------------------------------------ loading
    // With `around` (a row key) the server answers with the page that holds that row.
    fetchPage(offset, problems, around) {
      return C.api(
        "/import/" + this.config.batch_id + "/grid.json?sheet=" + this.sheet + "&offset=" + offset +
          "&limit=" + PAGE_SIZE + "&problems=" + (problems ? 1 : 0) + (around ? "&around=" + around : "")
      );
    }

    filtering() {
      return this.q("#grid-problems").checked;
    }

    adopt(data) {
      this.version = data.version;
      this.total = data.total;
      this.sheets = data.sheets || this.sheets;
      this.counts = data.counts;
      this.hint = data.profile_hint;
      if (data.field_columns) {
        this.fieldColumns = data.field_columns;
      }
      if (this.page) {
        this.page.dataset.gridVersion = String(this.version);
      }
    }

    async load(offset, count, around) {
      const seq = (this.loadSeq += 1);
      const filter = this.filtering();
      let rows = [];
      let start = offset;
      try {
        const wanted = Math.min(Math.max(count || PAGE_SIZE, PAGE_SIZE), MAX_DOM_ROWS);
        let data = null;
        do {
          data = await this.fetchPage(start + rows.length, filter, rows.length ? null : around);
          if (!rows.length) {
            start = data.offset;
          }
          rows = rows.concat(data.rows);
        } while (data.rows.length === PAGE_SIZE && rows.length < wanted);
        if (seq !== this.loadSeq) {
          return;
        }
        this.adopt(data);
      } catch (err) {
        this.showError(this.t("load_failed") + " " + C.errorText(err), false);
        return;
      }
      this.offset = start;
      this.rows = rows;
      this.render();
    }

    hasMore() {
      return this.offset + this.rows.length < this.total;
    }

    async loadMore() {
      const data = await this.fetchPage(this.offset + this.rows.length, this.filtering()).catch(C.fail);
      if (!data) {
        return;
      }
      this.adopt(data);
      this.rows = this.rows.concat(data.rows);
      const excess = this.rows.length - MAX_DOM_ROWS;
      if (excess > 0) {
        this.rows.splice(0, excess);
        this.offset += excess;
        this.active.row = Math.max(0, this.active.row - excess);
        this.anchor = null;
      }
      this.render();
    }

    async loadPrevious() {
      const start = Math.max(0, this.offset - PAGE_SIZE);
      const added = this.offset - start;
      const data = await this.fetchPage(start, this.filtering()).catch(C.fail);
      if (!data) {
        return;
      }
      this.adopt(data);
      this.rows = data.rows.slice(0, added).concat(this.rows).slice(0, MAX_DOM_ROWS);
      this.offset = start;
      this.active.row = Math.min(this.rows.length - 1, this.active.row + added);
      this.anchor = null;
      this.render();
    }

    // ------------------------------------------------------------------ drawing
    // The server writes an inserted row as "+k"; "+" alone is a row not sent yet.
    rowLabel(label) {
      const inserted = /^\+(\d+)$/.exec(String(label));
      return inserted ? this.t("new_row", { n: inserted[1] }) : String(label);
    }

    columns() {
      const sheet = this.sheets.find((s) => s.index === this.sheet);
      let n = sheet ? sheet.columns : 1;
      this.rows.forEach(function (row) {
        n = Math.max(n, row.cells.length);
      });
      return Math.max(n, 1);
    }

    fieldsOf(col) {
      const fields = this.fieldColumns[this.sheet] || this.fieldColumns[String(this.sheet)] || {};
      return Object.keys(fields)
        .filter((name) => [].concat(fields[name]).indexOf(col) >= 0)
        .map((name) => (this.config.fields || {})[name] || name);
    }

    // The loaded rows with the pending operations on top.
    view() {
      const list = this.rows.map(function (row) {
        return Object.assign({}, row, {
          cells: row.cells.slice(),
          pendingCells: new Set(),
          pendingNew: false,
          pendingDeleted: false,
        });
      });
      const at = (ref) => list.findIndex((row) => row.key === ref);
      const blank = (token) => ({
        key: token, label: "+", origin: "inserted", edited: false, status: "ok", last_diff: null,
        cells: [], issues: [], pendingCells: new Set(), pendingNew: true, pendingDeleted: false,
      });
      this.sending.concat(this.pending).forEach((op) => {
        if (op.sheet !== this.sheet) {
          return;
        }
        if (op.op === "set_cells") {
          op.cells.forEach(function (c) {
            const row = list[at(c[0])];
            if (row) {
              const before = row.cells[c[1] - 1] || { t: "" };
              while (row.cells.length < c[1]) {
                row.cells.push({ t: "" });
              }
              row.cells[c[1] - 1] = { t: c[2] === null ? before.t : c[2] };
              row.pendingCells.add(c[1]);
            }
          });
        } else if (op.op === "insert_rows") {
          const ref = op.before !== undefined ? op.before : op.after;
          const index = at(ref);
          if (index >= 0) {
            list.splice(index + (op.after !== undefined ? 1 : 0), 0, ...op.tokens.map(blank));
          }
        } else if (op.op === "append_rows") {
          if (!this.filtering() && this.offset + this.rows.length >= this.total) {
            list.push(...op.tokens.map(blank));
          }
        } else if (op.op === "delete_rows") {
          op.rows.forEach(function (ref) {
            const row = list[at(ref)];
            if (row) {
              row.pendingDeleted = true;
            }
          });
        }
      });
      return list;
    }

    render() {
      const focused = this.table.contains(document.activeElement);
      this.editing = null;
      const list = this.view();
      // Indexes of this.rows and of the table must agree, so the drawn list is the working one.
      this.drawn = list;
      const cols = this.columns();
      const head = document.createElement("tr");
      head.setAttribute("role", "row");
      head.setAttribute("aria-rowindex", "1");
      const corner = document.createElement("th");
      corner.setAttribute("role", "columnheader");
      corner.scope = "col";
      corner.textContent = this.t("row");
      head.appendChild(corner);
      for (let c = 1; c <= cols; c += 1) {
        const th = document.createElement("th");
        th.setAttribute("role", "columnheader");
        th.scope = "col";
        th.textContent = columnName(c);
        this.fieldsOf(c).forEach(function (name) {
          th.appendChild(span("grid-field", name));
        });
        head.appendChild(th);
      }
      this.table.tHead.replaceChildren(head);
      this.table.setAttribute("aria-rowcount", String(this.total + 1));
      this.table.setAttribute("aria-colcount", String(cols + 1));

      const body = document.createDocumentFragment();
      list.forEach((row, index) => {
        this.renderRow(body, row, index, cols);
      });
      this.table.tBodies[0].replaceChildren(body);
      this.select(this.active.row, this.active.col, Boolean(this.anchor), focused);
      this.q(".grid-more").hidden = !this.hasMore();
      this.q(".grid-previous-rows").hidden = this.offset === 0;
      this.renderChrome();
    }

    renderRow(body, row, index, cols) {
      const tr = document.createElement("tr");
      const rowIndex = String(this.offset + index + 2);
      tr.setAttribute("role", "row");
      tr.setAttribute("aria-rowindex", rowIndex);
      tr.dataset.index = String(index);
      tr.dataset.key = String(row.key);
      tr.className = "row-" + row.status + (row.pendingDeleted ? " row-deleted" : "");

      const th = document.createElement("th");
      th.scope = "row";
      th.setAttribute("role", "rowheader");
      th.textContent = this.rowLabel(row.label);
      const tag = (text) => th.appendChild(span("row-tag", text));
      if (row.status === "duplicate") {
        tag(this.t("duplicate"));
      } else if (row.status === "outside" || row.status === "ignored" || row.status === "skipped") {
        tag(this.t("status_" + row.status));
      }
      const mark = this.marks.get(this.sheet + ":" + row.key) || row.last_diff;
      if (mark) {
        tag(this.t("diff_" + mark));
      }
      if (row.pendingNew) {
        tag(this.t("pending"));
      }
      if (row.pendingDeleted) {
        tag(this.t("deleted_pending"));
      }
      tr.appendChild(th);

      const issueId = "grid-issue-" + this.sheet + "-" + row.key;
      const errorCols = new Set();
      (row.issues || []).forEach(function (issue) {
        if (issue.severity === "error") {
          (issue.columns || []).forEach((c) => errorCols.add(c));
        }
      });
      for (let c = 1; c <= cols; c += 1) {
        const cell = row.cells[c - 1] || { t: "" };
        const td = document.createElement("td");
        td.setAttribute("role", "gridcell");
        td.setAttribute("aria-colindex", String(c + 1));
        td.tabIndex = -1;
        td.dataset.col = String(c);
        td.className = "grid-cell";
        const text = span("cell-text", "");
        paintText(text, cell.t || "");
        td.appendChild(text);
        if (cell.k && cell.k !== "s") {
          const type = span("cell-type", this.t("kind_" + cell.k));
          td.appendChild(type);
        }
        if (cell.b) {
          td.appendChild(span("sr-only", " " + this.t("bidi")));
        }
        if (row.pendingCells.has(c)) {
          td.classList.add("cell-pending");
          td.appendChild(span("cell-mark", "\u25cf " + this.t("pending")));
        } else if (cell.e) {
          td.classList.add("cell-edited");
          const edited = span("cell-mark", "\u270e");
          edited.setAttribute("aria-hidden", "true");
          td.appendChild(edited);
          td.appendChild(span("sr-only", " " + this.t("edited")));
        }
        if (errorCols.has(c)) {
          td.classList.add("cell-error");
          td.setAttribute("aria-invalid", "true");
        }
        if ((row.issues || []).length && (errorCols.has(c) || c === 1)) {
          td.setAttribute("aria-describedby", issueId);
        }
        tr.appendChild(td);
      }
      body.appendChild(tr);

      if ((row.issues || []).length) {
        const line = document.createElement("tr");
        const hasError = row.issues.some((i) => i.severity === "error");
        line.className = "grid-issue" + (hasError ? " has-error" : "");
        line.setAttribute("role", "row");
        line.setAttribute("aria-rowindex", rowIndex);
        const td = document.createElement("td");
        td.setAttribute("role", "gridcell");
        td.colSpan = cols + 1;
        td.id = issueId;
        row.issues.forEach((issue) => {
          const p = document.createElement("div");
          const icon = span("", issue.severity === "error" ? "\u2716 " : "\u26a0 ");
          icon.setAttribute("aria-hidden", "true");
          p.appendChild(icon);
          const field = issue.field ? (this.config.fields || {})[issue.field] || issue.field : "";
          p.appendChild(document.createTextNode(
            this.t(issue.severity === "error" ? "error" : "warning") + (field ? " (" + field + ")" : "") + ": " +
              this.message(issue.code, issue.message) + " [" + issue.code + "]"
          ));
          td.appendChild(p);
        });
        line.appendChild(td);
        body.appendChild(line);
      }
    }

    renderChrome() {
      const counts = this.counts || {};
      this.q(".grid-counts").textContent = this.t("counts", {
        errors: counts.errors || 0, warnings: counts.warnings || 0, edited: counts.edited || 0,
        inserted: counts.inserted || 0, deleted: counts.deleted || 0,
      });
      const select = this.q("#grid-sheet");
      this.q(".grid-sheet").hidden = this.sheets.length < 2;
      C.fillSelect(select, this.sheets, (s) => s.index, (s) => s.name || this.t("sheet_of", { n: s.index }), false);
      select.value = String(this.sheet);
      const hint = this.q(".grid-hint");
      hint.hidden = !this.hint;
      if (this.hint) {
        this.q(".grid-hint-text").textContent = this.t("hint", {
          field: (this.config.fields || {})[this.hint.field] || this.hint.field || "-",
          message: this.message(this.hint.code, this.hint.message),
        });
      }
      this.renderButtons();
    }

    renderButtons() {
      const n = this.pending.length;
      const apply = this.q(".grid-apply");
      apply.textContent = this.inFlight ? this.t("applying") : n ? this.t("apply_n", { n: n }) : this.t("apply");
      apply.disabled = this.inFlight || this.blocked || n === 0;
      this.q('[data-grid="undo"]').disabled = this.blocked || !(n || (this.undoStack.length && !this.inFlight));
      this.q('[data-grid="redo"]').disabled =
        this.blocked || !(this.pendingRedo.length || (this.redoStack.length && !this.inFlight && !n));
      this.lockConfirm();
    }

    // Confirm stays disabled while there are operations that have not reached the server.
    lockConfirm() {
      if (!this.page) {
        return;
      }
      const busy = this.pending.length > 0 || this.sending.length > 0;
      if (busy) {
        this.page.dataset.gridPending = "1";
      } else {
        delete this.page.dataset.gridPending;
      }
      const button = this.page.querySelector('[data-action="confirm"]');
      if (button) {
        if (busy && !button.disabled) {
          button.disabled = true;
          button.dataset.gridLocked = "1";
        } else if (!busy && button.dataset.gridLocked) {
          button.disabled = false;
          delete button.dataset.gridLocked;
        }
        button.dataset.gridVersion = String(this.version);
      }
      const note = this.page.querySelector(".confirm-pending");
      if (note) {
        note.hidden = !busy;
      }
    }

    // ------------------------------------------------------------------ selection and editing
    cellAt(row, col) {
      return this.table.tBodies[0].querySelector('tr[data-index="' + row + '"] td[data-col="' + col + '"]');
    }

    select(row, col, extend, focus) {
      const count = (this.drawn || []).length;
      if (!count) {
        return;
      }
      const next = {
        row: Math.max(0, Math.min(count - 1, row)),
        col: Math.max(1, Math.min(this.columns(), col)),
      };
      if (!extend) {
        this.anchor = null;
      } else if (!this.anchor) {
        this.anchor = this.active;
      }
      this.active = next;
      this.table.querySelectorAll('td[tabindex="0"]').forEach(function (td) {
        td.tabIndex = -1;
      });
      this.table.querySelectorAll(".cell-selected").forEach(function (td) {
        td.classList.remove("cell-selected");
        td.removeAttribute("aria-selected");
      });
      const box = this.selection();
      for (let r = box.top; r <= box.bottom; r += 1) {
        for (let c = box.left; c <= box.right; c += 1) {
          const td = this.cellAt(r, c);
          if (td) {
            td.classList.add("cell-selected");
            td.setAttribute("aria-selected", "true");
          }
        }
      }
      const cell = this.cellAt(next.row, next.col);
      if (cell) {
        cell.tabIndex = 0;
        if (focus) {
          cell.focus({ preventScroll: true });
          cell.scrollIntoView({ block: "nearest", inline: "nearest" });
        }
      }
      if (this.mobile.matches && !this.q(".grid-editor").hidden) {
        this.openEditor();
      }
    }

    selection() {
      const a = this.anchor || this.active;
      const b = this.active;
      return {
        top: Math.min(a.row, b.row), bottom: Math.max(a.row, b.row),
        left: Math.min(a.col, b.col), right: Math.max(a.col, b.col),
      };
    }

    rawText(row, col) {
      const cell = this.drawn[row] && this.drawn[row].cells[col - 1];
      return cell ? cell.t || "" : "";
    }

    editable() {
      return !this.blocked && this.drawn && this.drawn[this.active.row] && !this.drawn[this.active.row].pendingDeleted;
    }

    startEdit(typed) {
      if (!this.editable() || this.editing) {
        return;
      }
      if (this.mobile.matches) {
        this.openEditor();
        this.editorInput.focus();
        return;
      }
      const cell = this.cellAt(this.active.row, this.active.col);
      const original = this.rawText(this.active.row, this.active.col);
      const input = document.createElement("input");
      input.type = "text";
      input.maxLength = CELL_MAX;
      input.autocomplete = "off";
      input.value = typed === null ? original : typed;
      input.setAttribute("aria-label", this.cellName(this.active.row, this.active.col));
      const saved = Array.from(cell.childNodes);
      cell.replaceChildren(input);
      this.editing = { cell: cell, input: input, saved: saved, original: original, row: this.active.row, col: this.active.col };
      input.addEventListener("blur", () => this.commitEdit(true));
      input.focus();
      input.setSelectionRange(input.value.length, input.value.length);
    }

    cellName(row, col) {
      return this.t("cell_of", { col: columnName(col), row: this.rowLabel(this.drawn[row].label) });
    }

    editChanged() {
      return Boolean(this.editing && this.editing.input.value !== this.editing.original);
    }

    cancelEdit() {
      const edit = this.editing;
      if (!edit) {
        return;
      }
      this.editing = null;
      edit.cell.replaceChildren(...edit.saved);
      edit.cell.focus();
    }

    commitEdit(fromBlur) {
      const edit = this.editing;
      if (!edit) {
        return;
      }
      const value = edit.input.value;
      this.editing = null;
      edit.cell.replaceChildren(...edit.saved);
      if (value !== edit.original) {
        this.setCells([[edit.row, edit.col, value]]);
      }
      if (!fromBlur) {
        this.select(edit.row, edit.col, false, true);
      }
    }

    openEditor() {
      const panel = this.q(".grid-editor");
      if (!this.mobile.matches || !this.editable()) {
        panel.hidden = true;
        return;
      }
      panel.hidden = false;
      this.q(".grid-editor-label").textContent = this.cellName(this.active.row, this.active.col);
      this.editorInput.value = this.rawText(this.active.row, this.active.col);
      this.editorTarget = { row: this.active.row, col: this.active.col };
    }

    saveEditor() {
      const target = this.editorTarget;
      if (!target || !this.drawn[target.row]) {
        return;
      }
      if (this.editorInput.value !== this.rawText(target.row, target.col)) {
        this.setCells([[target.row, target.col, this.editorInput.value]]);
      }
    }

    // ------------------------------------------------------------------ operations
    move(dr, dc, extend) {
      this.select(this.active.row + dr, this.active.col + dc, extend, true);
    }

    // Adds an operation the user made. Those the server alone can compute are sent at once.
    queue(op, now) {
      if (this.blocked) {
        return;
      }
      this.pending.push(op);
      this.pendingRedo = [];
      this.redoStack = [];
      this.suspended = false;
      this.hideError();
      this.render();
      if (now) {
        this.apply(true);
      } else {
        this.schedule();
      }
    }

    setCells(changes) {
      const cells = changes
        .filter((c) => this.drawn[c[0]])
        .map((c) => [this.drawn[c[0]].key, c[1], c[2]]);
      if (cells.length) {
        this.queue({ op: "set_cells", sheet: this.sheet, cells: cells });
      }
    }

    clearSelection() {
      const box = this.selection();
      const changes = [];
      for (let r = box.top; r <= box.bottom; r += 1) {
        for (let c = box.left; c <= box.right; c += 1) {
          if (this.rawText(r, c) !== "" && !this.drawn[r].pendingDeleted) {
            changes.push([r, c, ""]);
          }
        }
      }
      if (changes.length) {
        this.setCells(changes);
      }
    }

    pasteTable(text) {
      const row = this.drawn && this.drawn[this.active.row];
      if (row) {
        this.queue({ op: "paste", sheet: this.sheet, row: row.key, col: this.active.col, text: text }, true);
      }
    }

    newTokens(n) {
      return Array.from({ length: n }, () => "t" + (this.tokens += 1));
    }

    insert(where) {
      const row = this.drawn && this.drawn[this.active.row];
      if (!row) {
        return;
      }
      const op = { op: "insert_rows", sheet: this.sheet, count: 1, tokens: this.newTokens(1) };
      op[where] = row.key;
      this.queue(op);
      this.select(this.active.row + (where === "after" ? 1 : 0), this.active.col, false, true);
    }

    append() {
      const input = this.q(".grid-add-count");
      const count = Number(input.value);
      if (!Number.isInteger(count) || count < 1 || count > 1000) {
        input.setAttribute("aria-invalid", "true");
        input.focus();
        return;
      }
      input.removeAttribute("aria-invalid");
      this.queue({ op: "append_rows", sheet: this.sheet, count: count, tokens: this.newTokens(count) });
    }

    deleteRows() {
      if (!this.drawn || !this.drawn.length) {
        return;
      }
      const box = this.selection();
      const rows = this.drawn.slice(box.top, box.bottom + 1).filter((r) => !r.pendingDeleted).map((r) => r.key);
      if (!rows.length) {
        return;
      }
      const key = rows.length === 1 ? "delete_confirm_one" : "delete_confirm_many";
      if (!window.confirm(this.t(key, { n: rows.length }))) {
        return;
      }
      this.queue({ op: "delete_rows", sheet: this.sheet, rows: rows });
      this.q(".grid-editor").hidden = true;
      this.select(this.active.row, this.active.col, false, true);
    }

    openFind() {
      const select = this.q("#grid-find-column");
      const chosen = select.value;
      const items = [{ v: "", l: this.t("all_columns") }];
      for (let c = 1; c <= this.columns(); c += 1) {
        items.push({ v: String(c), l: [columnName(c)].concat(this.fieldsOf(c)).join(" - ") });
      }
      C.fillSelect(select, items, (i) => i.v, (i) => i.l, false);
      select.value = chosen;
      this.q("dialog.grid-find").showModal();
      this.q("#grid-find-text").focus();
    }

    replaceAll() {
      const find = this.q("#grid-find-text").value;
      if (!find) {
        return;
      }
      const col = this.q("#grid-find-column").value;
      this.queue({
        op: "replace", sheet: this.sheet, col: col ? Number(col) : null, find: find,
        replace: this.q("#grid-replace-text").value,
      }, true);
    }

    schedule() {
      window.clearTimeout(this.timer);
      if (!this.pending.length || this.suspended || this.blocked || !this.q("#grid-auto").checked) {
        return;
      }
      this.timer = window.setTimeout(() => {
        const input = this.mobile.matches && document.activeElement === this.editorInput;
        if (this.editing || input) {
          this.schedule();
        } else {
          this.apply(false);
        }
      }, AUTO_MS);
    }

    // The operations of one request, with the local row tokens written as "+k".
    wire(ops) {
      const local = new Map();
      const ref = (value) => (typeof value === "string" && value.charAt(0) === "t" ? "+" + local.get(value) : value);
      return ops.map(function (op) {
        const out = Object.assign({}, op);
        delete out.tokens;
        if (out.cells) {
          out.cells = out.cells.map((c) => [ref(c[0]), c[1], c[2]]);
        }
        if (out.rows) {
          out.rows = out.rows.map(ref);
        }
        ["row", "before", "after"].forEach(function (name) {
          if (out[name] !== undefined) {
            out[name] = ref(out[name]);
          }
        });
        (op.tokens || []).forEach((token) => local.set(token, local.size + 1));
        return out;
      });
    }

    // Tokens of the rows just created become their real keys in the operations still waiting.
    resolveTokens(sent, created) {
      const keys = new Map();
      let k = 0;
      sent.forEach(function (op) {
        (op.tokens || []).forEach(function (token) {
          if (created[k]) {
            keys.set(token, created[k][1]);
          }
          k += 1;
        });
      });
      const ref = (value) => (keys.has(value) ? keys.get(value) : value);
      this.pending.forEach(function (op) {
        if (op.cells) {
          op.cells = op.cells.map((c) => [ref(c[0]), c[1], c[2]]);
        }
        if (op.rows) {
          op.rows = op.rows.map(ref);
        }
        ["row", "before", "after"].forEach(function (name) {
          if (op[name] !== undefined) {
            op[name] = ref(op[name]);
          }
        });
      });
    }

    post(ops) {
      return C.api("/import/" + this.config.batch_id + "/grid/edits", { json: { version: this.version, ops: ops } });
    }

    // Sends an edit request; a busy reader is retried once after five seconds.
    async request(ops) {
      try {
        return await this.post(ops);
      } catch (err) {
        if (err.code !== "E_READER_BUSY" && err.code !== "E_GRID_BUSY") {
          throw err;
        }
        await new Promise((resolve) => window.setTimeout(resolve, BUSY_RETRY_MS));
        return this.post(ops);
      }
    }

    async apply(byHand) {
      window.clearTimeout(this.timer);
      if (this.inFlight || this.blocked || !this.pending.length || (!byHand && this.suspended)) {
        return;
      }
      // A paste may create rows the browser cannot count, so it closes its request.
      const paste = this.pending.findIndex((op) => op.op === "paste");
      this.sending = this.pending.splice(0, paste >= 0 ? paste + 1 : this.pending.length);
      this.pendingRedo = [];
      this.inFlight = true;
      this.hideError();
      this.renderButtons();
      let result;
      try {
        result = await this.request(this.wire(this.sending));
      } catch (err) {
        this.pending = this.sending.concat(this.pending);
        this.sending = [];
        this.inFlight = false;
        this.suspended = true;
        this.failed(err);
        return;
      }
      this.resolveTokens(this.sending, result.created || []);
      this.sending = [];
      if (result.changed) {
        this.remember(result);
      }
      await this.applied(result);
      if (this.pending.length) {
        this.schedule();
      }
    }

    // The history is bounded by entries and by size; without both lists a request cannot be undone,
    // and then neither can the ones before it.
    remember(result) {
      if (!result.undo || !result.redo) {
        this.undoStack = [];
        return;
      }
      const entry = { undo: result.undo, redo: result.redo };
      entry.size = byteSize(entry);
      this.undoStack.push(entry);
      let total = this.undoStack.concat(this.redoStack).reduce((sum, e) => sum + e.size, 0);
      while (this.undoStack.length && (this.undoStack.length > UNDO_LIMIT || total > HISTORY_MAX_BYTES)) {
        total -= this.undoStack.shift().size;
      }
    }

    async applied(result) {
      this.version = result.version;
      if (this.page) {
        this.page.dataset.gridVersion = String(this.version);
      }
      if (result.changed) {
        this.showDiff(result);
      } else {
        C.notify(this.t("no_changes"), "info");
      }
      const focused = this.table.contains(document.activeElement) || this.editing;
      await this.load(this.offset, this.rows.length);
      this.inFlight = false;
      this.renderButtons();
      if (focused) {
        this.select(this.active.row, this.active.col, false, true);
      }
      if (result.decisions_dropped) {
        C.notify(this.message("W_DECISION_DROPPED"), "info");
      }
      if (result.changed) {
        document.body.dispatchEvent(new CustomEvent("caudal:preview-changed", { bubbles: true }));
      }
    }

    async undo() {
      if (this.blocked) {
        return;
      }
      if (this.pending.length) {
        this.pendingRedo.push(this.pending.pop());
        this.render();
        this.schedule();
        return;
      }
      await this.replay(this.undoStack, this.redoStack, "undo");
    }

    async redo() {
      if (this.blocked) {
        return;
      }
      if (this.pendingRedo.length) {
        this.pending.push(this.pendingRedo.pop());
        this.render();
        this.schedule();
        return;
      }
      if (!this.pending.length) {
        await this.replay(this.redoStack, this.undoStack, "redo");
      }
    }

    async replay(from, to, direction) {
      if (this.inFlight || !from.length) {
        return;
      }
      const entry = from[from.length - 1];
      // A request over the server's body limit would be refused: say so and forget that history.
      if (byteSize({ version: this.version, ops: entry[direction] }) > REQUEST_MAX_BYTES) {
        from.length = 0;
        this.failed({ code: "E_GRID_LIMIT", data: { detail: "body" } });
        return;
      }
      this.inFlight = true;
      this.hideError();
      this.renderButtons();
      let result;
      try {
        result = await this.request(entry[direction]);
      } catch (err) {
        this.inFlight = false;
        if (err.code === "E_GRID_LIMIT") {
          from.length = 0; // it would be refused again, and older entries depend on it
        }
        this.failed(err);
        return;
      }
      from.pop();
      to.push(entry);
      await this.applied(result);
    }

    // ------------------------------------------------------------------ errors and diff
    showError(text, reload) {
      this.q(".grid-error").hidden = false;
      this.q(".grid-error-text").textContent = text;
      this.q(".grid-reload").hidden = !reload;
    }

    hideError() {
      if (!this.blocked) {
        this.q(".grid-error").hidden = true;
      }
    }

    failed(err) {
      const data = err.data || {};
      let text = C.errorText(err);
      let reload = false;
      if (err.code === "E_GRID_STALE") {
        this.blocked = true;
        this.pending = [];
        this.pendingRedo = [];
        this.undoStack = [];
        this.redoStack = [];
        text = this.t("stale") + " (" + err.code + ")";
        reload = true;
      } else if (err.code === "E_PREVIEW_STALE" || err.code === "E_GRID_NOT_EDITABLE") {
        this.blocked = true;
        reload = true;
      } else if (err.code === "E_FILE_READER_KILLED") {
        text = this.t("reader_killed") + " (" + err.code + ")";
      } else if (err.code.indexOf("E_GRID_") === 0) {
        const detail = data.detail || data.reason || data.limit;
        if (typeof detail === "string" && this.texts["limit_" + detail]) {
          text += " " + this.t("limit_" + detail);
        }
        if (Number.isInteger(data.op_index)) {
          text += " " + this.t("op_at", { n: data.op_index + 1 });
        }
      }
      this.render();
      this.showError(text, reload);
    }

    plural(key, n) {
      return this.t(key + (n === 1 ? "_one" : "_many"), { n: n });
    }

    showDiff(result) {
      const diff = result.diff || {};
      const omitted = diff.omitted || {};
      const groups = ["fixed", "persisting", "new", "removed"];
      const parts = [];
      this.marks = new Map();
      const panel = this.q(".grid-diff");
      panel.hidden = false;
      groups.forEach((name) => {
        const entries = diff[name] || [];
        const count = entries.length + (omitted[name] || 0);
        const box = panel.querySelector('[data-group="' + name + '"]');
        box.hidden = count === 0;
        box.querySelector(".grid-diff-count").textContent = String(count);
        const list = box.querySelector("ul");
        list.replaceChildren();
        entries.forEach((entry) => {
          if (entry.key !== null && name !== "removed") {
            this.marks.set(entry.sheet + ":" + entry.key, name);
          }
          list.appendChild(this.diffEntry(name, entry));
        });
        const more = box.querySelector(".grid-diff-more");
        more.hidden = !omitted[name];
        more.textContent = omitted[name] ? this.t("more", { n: omitted[name] }) : "";
        if (count) {
          parts.push(this.plural(name, count));
        }
      });
      let summary = parts.length ? parts.join(", ") : this.t("no_errors_changed");
      if (result.can_commit) {
        summary += ". " + this.t("can_commit");
      }
      panel.querySelector(".grid-diff-summary").textContent = summary;
    }

    diffEntry(group, entry) {
      const li = document.createElement("li");
      const field = entry.field ? (this.config.fields || {})[entry.field] || entry.field : "";
      let where = this.t("whole_file");
      if (entry.key !== null) {
        where = this.t("row_link", { row: this.rowLabel(entry.label) });
      }
      let text = (field ? field + ": " : "") + this.message(entry.code, entry.message) + " [" + entry.code + "]";
      if (entry.changed && entry.new_code) {
        text += " " + this.t("now", { message: this.message(entry.new_code) });
      }
      if (entry.key !== null && group !== "removed") {
        const link = document.createElement("a");
        link.href = "#r-" + entry.sheet + "-" + entry.key;
        link.dataset.jumpSheet = String(entry.sheet);
        link.dataset.jumpRow = String(entry.key);
        link.dataset.jumpCol = String((entry.columns || [])[0] || 1);
        link.textContent = where;
        li.appendChild(link);
      } else {
        li.appendChild(span("", where));
      }
      li.appendChild(document.createTextNode(". " + text));
      return li;
    }

    // ------------------------------------------------------------------ moving to a row
    focusKey(key, col) {
      const index = (this.drawn || []).findIndex((row) => row.key === key);
      if (index < 0) {
        return false;
      }
      this.select(index, col || this.active.col, false, true);
      return true;
    }

    // Loads the page holding the row (sheet, key) and focuses it.
    async goTo(sheet, key, col) {
      const column = Number(col) || 1;
      if (sheet === this.sheet && this.focusKey(key, column)) {
        return;
      }
      this.sheet = sheet;
      this.anchor = null;
      this.q("#grid-problems").checked = false;
      await this.load(0, PAGE_SIZE, key);
      this.focusKey(key, column);
    }

    // First (or last, going back) row with a problem that satisfies the test.
    async findProblem(test, direction) {
      let best = null;
      for (let offset = 0; ; offset += PAGE_SIZE) {
        const data = await this.fetchPage(offset, true).catch(() => null);
        if (!data) {
          return best;
        }
        const hits = data.rows.filter(test);
        if (hits.length) {
          best = direction > 0 ? hits[0] : hits[hits.length - 1];
          if (direction > 0) {
            return best;
          }
        }
        if (offset + data.rows.length >= data.total || !data.rows.length) {
          return best;
        }
      }
    }

    async problem(direction) {
      const rows = this.drawn || [];
      const current = this.table.contains(document.activeElement) ? this.active.row : direction > 0 ? -1 : rows.length;
      for (let i = current + direction; i >= 0 && i < rows.length; i += direction) {
        if ((rows[i].issues || []).length) {
          this.focusProblem(rows[i].key);
          return;
        }
      }
      // Nothing more among the loaded rows: ask for the next one, then wrap around.
      const edge = rows.length ? this.offset + (direction > 0 ? rows.length : 1) : 0;
      let found = null;
      if (!this.filtering()) {
        found = await this.findProblem((r) => (direction > 0 ? r.ordinal > edge : r.ordinal < edge), direction);
      }
      if (!found) {
        found = await this.findProblem(() => true, direction);
      }
      if (!found) {
        C.notify(this.t("no_problem"), "info");
        return;
      }
      if (!this.focusKey(found.key)) {
        await this.load(this.filtering() ? 0 : Math.floor((found.ordinal - 1) / PAGE_SIZE) * PAGE_SIZE);
      }
      this.focusProblem(found.key);
    }

    focusProblem(key) {
      const row = (this.drawn || []).find((r) => r.key === key);
      const error = row && (row.issues || []).find((i) => i.severity === "error" && (i.columns || []).length);
      this.focusKey(key, error ? error.columns[0] : 1);
    }

    start() {
      const match = /^#r-(\d{1,2})-(\d{1,7})$/.exec(window.location.hash);
      if (match) {
        return this.goTo(Number(match[1]), Number(match[2]));
      }
      return this.load(0).then(() => this.select(0, 1, false, false));
    }
  }

  let current = null;

  // ------------------------------------------------------------------ tabs "Summary" / "File"
  function showTab(name) {
    document.querySelectorAll("[data-tab-panel]").forEach(function (panel) {
      panel.hidden = panel.dataset.tabPanel !== name;
    });
    document.querySelectorAll("a[data-tab]").forEach(function (link) {
      if (link.dataset.tab === name) {
        link.setAttribute("aria-current", "page");
        // Keep the address on the tab shown, so a reload (after a decision in the summary,
        // for instance) comes back to the same tab and not to the one the page was opened on.
        if (link.href && link.href !== window.location.href) {
          window.history.replaceState(window.history.state, "", link.href);
        }
      } else {
        link.removeAttribute("aria-current");
      }
    });
  }

  // Switching is local only when the grid is already on the page. Otherwise the link is followed:
  // the server renders the grid with its configuration block (htmx would drop a <script>).
  function gridOnPage() {
    return current !== null && document.contains(current.root);
  }

  document.addEventListener("click", function (event) {
    if (!(event.target instanceof Element) || event.ctrlKey || event.metaKey || event.shiftKey) {
      return;
    }
    const tab = event.target.closest("a[data-tab]");
    if (tab) {
      if (gridOnPage() && document.querySelector('[data-tab-panel="' + tab.dataset.tab + '"]')) {
        event.preventDefault();
        showTab(tab.dataset.tab);
      }
      return;
    }
    const goto = event.target.closest("a[data-goto-row]");
    if (goto && gridOnPage()) {
      event.preventDefault();
      showTab("file");
      current.goTo(Number(goto.dataset.gotoSheet), Number(goto.dataset.gotoRow));
    }
  });

  // The reloaded summary comes back visible: keep the tab the user is on.
  document.addEventListener("htmx:afterSettle", function () {
    const chosen = document.querySelector('a[data-tab][aria-current="page"]');
    if (chosen && document.querySelector('[data-tab-panel="' + chosen.dataset.tab + '"]')) {
      showTab(chosen.dataset.tab);
    }
  });

  document.addEventListener("alpine:init", function () {
    window.Alpine.data("importGrid", function () {
      let grid = null;
      return {
        init() {
          grid = new Grid(this.$el);
          current = grid;
          grid.start();
        },
        destroy() {
          if (grid) {
            grid.destroy();
          }
        },
      };
    });
  });

  window.CaudalGrid = { copyGuard: copyGuard, tsvField: tsvField };
})();
