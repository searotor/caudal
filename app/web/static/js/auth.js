/* Sign-in, setup and password screens: password strength indicator (ASVS 2.1.8) and the
   "must change password" redirect. Everything runs in the browser; nothing is sent anywhere. */
(function () {
  "use strict";

  var c = window.caudal;
  var COMMON = ["password", "passw0rd", "qwerty", "letmein", "welcome", "admin", "iloveyou", "monkey",
    "dragon", "123456", "abcdef", "contrasena", "contraseña", "secreto", "caudal"];

  function estimate(text) {
    // A rough guess of the guessing effort in bits: length times the size of the alphabet in use,
    // discounted for repeated characters, runs and common words. The server decides what is valid.
    if (!text) { return 0; }
    var pool = 0;
    if (/[a-z]/.test(text)) { pool += 26; }
    if (/[A-Z]/.test(text)) { pool += 26; }
    if (/[0-9]/.test(text)) { pool += 10; }
    if (/[^A-Za-z0-9]/.test(text)) { pool += 32; }
    var distinct = {};
    for (var i = 0; i < text.length; i++) { distinct[text.charAt(i)] = true; }
    var unique = Object.keys(distinct).length;
    var effective = Math.min(text.length, unique * 2);
    var bits = effective * Math.log(Math.max(pool, 2)) / Math.LN2;
    var lower = text.toLowerCase();
    COMMON.forEach(function (w) { if (lower.indexOf(w) !== -1) { bits -= w.length * 4; } });
    if (/(.)\1{3,}/.test(text)) { bits -= 12; }
    if (text.length < 12) { bits = Math.min(bits, 30); }
    return Math.max(bits, 0);
  }

  function score(bits) {
    if (bits < 28) { return 0; }
    if (bits < 45) { return 1; }
    if (bits < 60) { return 2; }
    if (bits < 80) { return 3; }
    return 4;
  }

  Array.prototype.forEach.call(document.querySelectorAll("input[data-strength]"), function (input) {
    var box = document.querySelector('[data-strength-box="' + input.getAttribute("data-strength") + '"]');
    if (!box) { return; }
    var meter = box.querySelector("meter");
    var label = box.querySelector("p");
    label.textContent = c.t("password_hint");
    input.addEventListener("input", function () {
      var s = input.value ? score(estimate(input.value)) : 0;
      meter.value = s;
      label.textContent = input.value ? c.t("strength_" + s) : c.t("password_hint");
    });
  });

  // The repeated password is only a typing check: it has no name, so it is never submitted.
  Array.prototype.forEach.call(document.querySelectorAll("input[data-match]"), function (input) {
    var other = document.getElementById(input.getAttribute("data-match"));
    var form = input.form;
    function check() {
      input.setCustomValidity(other && input.value !== other.value ? c.t("mismatch") : "");
    }
    input.addEventListener("input", check);
    if (other) { other.addEventListener("input", check); }
    if (form) { form.addEventListener("submit", check, true); }
  });

  // Show-password control (ASVS 2.1.12): a native checkbox added under each password field (the
  // one-time setup token, autocomplete="off", has none). It toggles the field type only while
  // checked and is undone before the form is sent and when the page is hidden.
  Array.prototype.forEach.call(document.querySelectorAll('input[type="password"]'), function (input) {
    if (input.getAttribute("autocomplete") === "off" || !input.id) { return; }
    var wrap = document.createElement("label");
    wrap.className = "show-password";
    var box = document.createElement("input");
    box.type = "checkbox";
    box.setAttribute("aria-controls", input.id);
    wrap.appendChild(box);
    wrap.appendChild(document.createTextNode(" " + c.t("show_password")));
    var anchor = input.parentNode;
    anchor.appendChild(wrap);
    function apply() { input.type = box.checked ? "text" : "password"; }
    function hide() { box.checked = false; apply(); }
    box.addEventListener("change", apply);
    if (input.form) { input.form.addEventListener("submit", hide, true); }
    window.addEventListener("pagehide", hide);
  });

  document.addEventListener("caudal:done", function (ev) {
    var data = ev.detail && ev.detail.data;
    if (data && data.must_change_password) {
      ev.preventDefault();
      c.navigate("/me/password");
    }
  });
})();
