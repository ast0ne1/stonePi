(function () {
  function askConfirm(opts) {
    var sheet = document.querySelector("[data-confirm-sheet]");
    if (!sheet) {
      return Promise.resolve(window.confirm(opts.title || "Continue?"));
    }
    return new Promise(function (resolve) {
      var titleEl = sheet.querySelector("[data-confirm-title]");
      var bodyEl = sheet.querySelector("[data-confirm-body]");
      var okBtn = sheet.querySelector("[data-confirm-ok]");
      var cancelBtn = sheet.querySelector("[data-confirm-cancel]");
      if (titleEl) titleEl.textContent = opts.title || "Continue?";
      if (bodyEl) {
        bodyEl.hidden = !opts.body;
        bodyEl.textContent = opts.body || "";
      }
      if (okBtn) okBtn.textContent = opts.okLabel || "OK";

      function finish(value) {
        sheet.hidden = true;
        sheet.classList.remove("is-open");
        document.documentElement.classList.remove("sheet-open");
        document.body.classList.remove("sheet-open");
        sheet.removeEventListener("click", onBackdrop);
        if (okBtn) okBtn.removeEventListener("click", onOk);
        if (cancelBtn) cancelBtn.removeEventListener("click", onCancel);
        document.removeEventListener("keydown", onKey);
        resolve(value);
      }
      function onOk() {
        finish(true);
      }
      function onCancel() {
        finish(false);
      }
      function onBackdrop(event) {
        if (event.target === sheet) finish(false);
      }
      function onKey(event) {
        if (event.key === "Escape") finish(false);
      }

      sheet.addEventListener("click", onBackdrop);
      if (okBtn) okBtn.addEventListener("click", onOk);
      if (cancelBtn) cancelBtn.addEventListener("click", onCancel);
      document.addEventListener("keydown", onKey);
      if (sheet.parentElement !== document.body) {
        document.body.appendChild(sheet);
      }
      sheet.hidden = false;
      sheet.classList.add("is-open");
      document.documentElement.classList.add("sheet-open");
      document.body.classList.add("sheet-open");
      if (okBtn) okBtn.focus();
    });
  }

  function mountSheetsToBody() {
    document.querySelectorAll(".sheet").forEach(function (sheet) {
      if (sheet.parentElement !== document.body) {
        document.body.appendChild(sheet);
      }
    });
  }

  mountSheetsToBody();

  // While a backup has the apps paused: wait for it, then go back to the Dashboard
  // (waiting page) or reload (Recover home, empty target).
  var backupWait = document.querySelector("[data-backup-wait]");
  if (backupWait) {
    var backupTimer = setInterval(function () {
      fetch("backup-status", { cache: "no-store" })
        .then(function (res) {
          if (!res.ok) throw new Error("status " + res.status);
          return res.json();
        })
        .then(function (body) {
          var bar = backupWait.querySelector("[data-backup-bar]");
          if (bar) {
            var done = body.running === false;
            var percent = done ? 100 : body.percent || 0;
            var step = backupWait.querySelector("[data-backup-step]");
            var label = done ? "Done" : body.step || "";
            bar.setAttribute("aria-valuenow", percent);
            bar.querySelector("[data-backup-fill]").style.width = percent + "%";
            if (step.textContent !== label) step.textContent = label;
          }
          if (body.running !== false) return;
          clearInterval(backupTimer);
          var target = backupWait.getAttribute("data-backup-wait") || "./";
          // Let the bar reach the end before leaving.
          setTimeout(function () { location.replace(target); }, bar ? 700 : 0);
        })
        .catch(function () {});
    }, 2000);
  }

  // ⋯ menus on service rows: one open at a time, closed by a tap outside or Esc.
  function closeRowMenus(except) {
    document.querySelectorAll("details.row-menu[open]").forEach(function (menu) {
      if (menu !== except) menu.removeAttribute("open");
    });
  }
  document.addEventListener("click", function (event) {
    closeRowMenus(event.target.closest ? event.target.closest("details.row-menu") : null);
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") closeRowMenus(null);
  });

  document.querySelectorAll("select[data-autosubmit]").forEach(function (select) {
    select.addEventListener("change", function () {
      select.form.submit();
    });
  });

  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (form.dataset.confirmBusy === "1") return;
      event.preventDefault();
      var submitter = event.submitter;
      askConfirm({
        title: form.dataset.confirm || "Continue?",
        body: form.dataset.confirmDetail || "",
        okLabel: form.dataset.confirmOk || "OK",
      }).then(function (ok) {
        if (!ok) return;
        form.dataset.confirmBusy = "1";
        // Native submit() omits the clicked button's name/value — preserve op=…
        if (submitter && submitter.name) {
          var existing = form.querySelector(
            'input[type="hidden"][data-confirm-submitter="' + submitter.name + '"]'
          );
          if (existing) existing.remove();
          var hidden = document.createElement("input");
          hidden.type = "hidden";
          hidden.name = submitter.name;
          hidden.value = submitter.value;
          hidden.setAttribute("data-confirm-submitter", submitter.name);
          form.appendChild(hidden);
        }
        HTMLFormElement.prototype.submit.call(form);
      });
    });
  });
})();
