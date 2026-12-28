/* System > Backup: starts the work, shows how it goes and, for a restoration, sends the file in
   pieces (the Supervisor of Home Assistant takes at most 16 MiB in one request) and waits for the
   restart. Without this script the same forms work with page reloads. The passwords are never
   kept: they are only read from their fields when they are sent. */
(function () {
  "use strict";

  var c = window.caudal;
  var page = document.querySelector('[data-page^="backup-"]');
  if (!c || !page) { return; }
  var RETRIES = 4;

  function byId(id) { return document.getElementById(id); }
  function pause(ms) { return new Promise(function (done) { window.setTimeout(done, ms); }); }

  function focusTitle(section) {
    var title = section && section.querySelector("h2[tabindex]");
    if (title) { title.focus(); }
  }

  function call(path, options) {
    var headers = Object.assign({ "Accept": "application/json", "X-CSRF-Token": c.csrfToken() }, options && options.headers);
    return window.fetch(c.basePath + path, Object.assign({ credentials: "same-origin", redirect: "error", cache: "no-store" }, options, { headers: headers }))
      .then(function (r) {
        return r.text().then(function (text) {
          var data = {};
          try { data = JSON.parse(text) || {}; } catch (e) { /* an answer of the proxy */ }
          return { status: r.status, ok: r.ok, data: data };
        });
      });
  }

  function post(path, body) {
    return call(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  }

  function text(problem) {
    var out = c.error(problem.error, problem);
    ["version", "here"].forEach(function (key) {
      if (problem[key]) { out = out.replace("%(" + key + ")s", problem[key]); }
    });
    return problem.error === "E_BACKUP_THROTTLED" && problem.retry_after ? out + " (" + problem.retry_after + " s)" : out;
  }

  function showError(form, message) {
    var box = form.querySelector(".form-error");
    box.textContent = message;
    box.hidden = false;
    box.setAttribute("tabindex", "-1");
    box.focus();
  }

  // The refusal of a request, as an error with the text to show; false if the page is left.
  function refused(answer) {
    if (answer.status === 401) { c.navigate("/login?next=" + encodeURIComponent("/backup/restore")); return false; }
    return text(answer.data);
  }

  // Ask how the work goes until it ends; the state it ends with.
  function finished() {
    var failures = 0;
    return pause(700).then(function ask() {
      return call("/backup/status.json").then(function (r) {
        if (!r.ok) { throw r; }
        failures = 0;
        return r.data.working ? pause(1000).then(ask) : r.data;
      }, function (error) { // the network: it may come back
        failures += 1;
        if (failures > 30) { throw error; }
        return pause(1000).then(ask);
      });
    });
  }

  var focused = page.querySelector("[data-focus]");
  if (focused && !focused.closest("[hidden]")) { focused.focus(); }

  /* ------------------------------------------------------------------ making a copy */
  function creating(form) {
    var card = byId("backup-new");
    var working = byId("backup-working");
    if (card) { card.hidden = true; }
    working.hidden = false;
    focusTitle(working);
    finished().then(function (state) {
      if (!state.error || !form) { c.navigate("/backup" + (state.error ? "?sent=true" : "")); return; }
      working.hidden = true;
      card.hidden = false;
      showError(form, text(state.error));
    }, function () { c.navigate("/backup"); });
  }

  if (page.getAttribute("data-page") === "backup-create") {
    var form = byId("backup-form");
    if (page.getAttribute("data-working")) { creating(null); }
    if (!form) { return; }
    var show = byId("backup-show");
    show.parentNode.hidden = false;
    show.addEventListener("change", function () {
      ["backup-password", "backup-password-again"].forEach(function (id) { byId(id).type = show.checked ? "text" : "password"; });
    });
    form.addEventListener("caudal:done", function (ev) {
      ev.preventDefault();
      creating(form);
    });
    return;
  }

  /* ------------------------------------------------------------------ restoring */
  var steps = byId("restore-steps");

  function step(number) {
    if (!steps) { return; }
    Array.prototype.forEach.call(steps.querySelectorAll("li"), function (li, i) {
      if (i === number - 1) { li.setAttribute("aria-current", "step"); } else { li.removeAttribute("aria-current"); }
    });
  }

  // The process starts again. With users of its own, the ones of the copy have to sign in (401);
  // otherwise the state says how it ended, with another boot.
  function placing() {
    var card = byId("restore-placing");
    var before = page.getAttribute("data-boot");
    var end = Date.now() + 30 * 60 * 1000;
    var review = byId("restore-confirm");
    if (review) { review.hidden = true; }
    card.hidden = false;
    focusTitle(card);
    function done() {
      card.hidden = true;
      steps.hidden = true;
      byId("restore-done").hidden = false;
      focusTitle(byId("restore-done"));
    }
    function ask() {
      if (Date.now() > end) { c.navigate("/backup/restore"); return undefined; }
      return call("/backup/status.json").then(function (r) {
        if (r.status === 401) { done(); return undefined; }
        if (r.ok && r.data.boot !== before) {
          if (r.data.outcome === "placed") { done(); } else { c.navigate("/backup/restore"); }
          return undefined;
        }
        if (r.ok && !r.data.working) { c.navigate("/backup/restore?sent=true"); return undefined; } // refused before restarting
        return pause(1500).then(ask);
      }, function () { return pause(1500).then(ask); });
    }
    pause(1500).then(ask);
  }

  function checking(upload) {
    finished().then(function (state) {
      if (!state.error || !upload) { c.navigate("/backup/restore" + (state.error ? "?sent=true" : "")); return; }
      upload.failed(text(state.error));
    }, function () { c.navigate("/backup/restore"); });
  }

  var upload = byId("restore-upload");
  if (upload) { fileStep(upload); }
  var confirmation = byId("restore-confirm");
  if (confirmation) { reviewStep(confirmation); }
  if (page.getAttribute("data-working") === "check") { checking(null); }
  if (page.getAttribute("data-working") === "restore") { placing(); }

  function fileStep(form) {
    var chunk = parseInt(page.getAttribute("data-chunk"), 10);
    var card = byId("restore-file");
    var working = byId("restore-checking");
    var bar = working.querySelector("progress");
    var input = byId("restore-input");
    var password = byId("restore-password");
    var sent = null; // { file, token }: another password does not need the file again

    function failed(message) {
      working.hidden = true;
      card.hidden = false;
      showError(form, message);
    }

    function piece(token, file, number) {
      var tries = 0;
      function send() {
        var data = new FormData();
        data.append("upload", token);
        data.append("number", String(number));
        data.append("file", file.slice(number * chunk, (number + 1) * chunk), "copy");
        return call("/backup/restore/chunk", { method: "POST", body: data }).then(function (r) {
          if (r.ok) { return r; }
          // an answer that is not of Caudal comes from the proxy: the same piece again
          return !r.data.error && ++tries < RETRIES ? pause(1000 * tries).then(send) : Promise.reject(r);
        }, function (error) {
          return ++tries < RETRIES ? pause(1000 * tries).then(send) : Promise.reject(error);
        });
      }
      return send();
    }

    function pieces(token, file) {
      var total = Math.ceil(file.size / chunk);
      function next(number) {
        if (number === total) { return Promise.resolve(); }
        return piece(token, file, number).then(function () {
          bar.value = Math.round(100 * (number + 1) / total);
          return next(number + 1);
        });
      }
      bar.value = 0;
      return next(0);
    }

    function send(file) {
      if (sent && sent.file === file) { return Promise.resolve(sent.token); }
      sent = null;
      return post("/backup/restore/start", { size: file.size }).then(function (r) {
        if (!r.ok) { throw r; }
        return pieces(r.data.upload, file).then(function () {
          sent = { file: file, token: r.data.upload };
          return r.data.upload;
        });
      });
    }

    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      c.clearFormError(form);
      var file = input.files && input.files[0];
      if (!file || !file.size) { showError(form, page.getAttribute("data-choose")); return; }
      card.hidden = true;
      working.hidden = false;
      focusTitle(working);
      send(file).then(function (token) {
        bar.removeAttribute("value"); // from here on nobody knows how long
        return post("/backup/restore/check", { upload: token, password: password.value.trim() });
      }).then(function (r) {
        if (!r.ok) { throw r; }
        checking({ failed: failed });
      }).catch(function (r) {
        if (!r || r.status === undefined) { failed(c.error("")); return; }
        if (r.data.error === "E_BACKUP_EXPIRED") { sent = null; }
        var message = refused(r);
        if (message) { failed(message); }
      });
    });
  }

  function reviewStep(form) {
    var review = byId("restore-review");
    var last = byId("restore-last");
    var word = byId("restore-word");
    var button = byId("restore-do");
    var both = byId("restore-both");

    function show(number, focus) {
      review.hidden = number !== 2;
      last.hidden = number !== 3;
      step(number);
      if (focus) { focusTitle(number === 2 ? review : last); }
    }
    function typed() {
      var value = word.value.trim().toUpperCase();
      button.disabled = value !== word.getAttribute("data-word").toUpperCase() && value !== "RESTORE" && value !== "RESTAURAR";
    }

    byId("restore-next").hidden = false;
    byId("restore-back").hidden = false;
    byId("restore-next").addEventListener("click", function () { show(3, true); });
    byId("restore-back").addEventListener("click", function () { show(2, true); });
    word.addEventListener("input", typed);
    typed();
    // Back from typing the password again: the answer was already given.
    var answered = /[?&]both=/.test(window.location.search);
    if (!page.getAttribute("data-working")) { show(answered || !last.querySelector(".form-error").hidden ? 3 : 2, true); }
    form.addEventListener("submit", function (ev) {
      if (button.disabled || last.hidden) { ev.preventDefault(); ev.stopImmediatePropagation(); return; }
      // The address keeps the answer if the password has to be typed again.
      window.history.replaceState(null, "", c.basePath + "/backup/restore?both=" + String(Boolean(both && both.checked)));
    }, true);
    form.addEventListener("caudal:done", function (ev) {
      ev.preventDefault();
      placing();
    });
  }
})();
