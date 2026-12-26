/* User administration: shows the initial password of a new or reset user once. */
(function () {
  "use strict";

  document.addEventListener("caudal:done", function (ev) {
    var data = ev.detail && ev.detail.data;
    var box = document.getElementById("initial-password");
    if (!data || !data.initial_password || !box) { return; }
    ev.preventDefault();
    document.getElementById("initial-password-value").textContent = data.initial_password;
    box.hidden = false;
    box.setAttribute("tabindex", "-1");
    box.focus();
  });
})();
