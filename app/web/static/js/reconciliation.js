/* Reconciliation screens: names of accounts and instruments, and the three resolutions. */
(function () {
  "use strict";
  const C = window.CaudalUI;
  if (!C) {
    return;
  }

  function nameThem(selector, attr, loader, label) {
    const nodes = document.querySelectorAll(selector);
    if (nodes.length === 0) {
      return;
    }
    loader()
      .then(function (list) {
        const byId = {};
        list.forEach(function (item) {
          byId[item.id] = label(item);
        });
        nodes.forEach(function (node) {
          const name = byId[node.dataset[attr]];
          if (name) {
            node.textContent = name;
          }
        });
      })
      .catch(function () {
        /* names stay as #id */
      });
  }

  nameThem("[data-account-id]", "accountId", C.accounts, function (a) {
    return (a.institution ? a.institution + " - " : "") + a.name;
  });
  nameThem("[data-instrument-id]", "instrumentId", C.instruments, function (i) {
    return i.name;
  });

  const page = document.querySelector('[data-page="reconciliation-detail"]');
  if (!page) {
    return;
  }
  function resolve(kind) {
    return function (button) {
      C.guarded(button, async function () {
        await C.api("/reconciliation/" + page.dataset.snapshotId + "/" + kind, { method: "POST" });
        window.location.reload();
      });
    };
  }
  C.actions["recon-adjust"] = resolve("adjust");
  C.actions["recon-review"] = resolve("review");
  C.actions["recon-opening"] = resolve("opening");
})();
