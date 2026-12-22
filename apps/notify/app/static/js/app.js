const THEME_KEY = "stonepi-theme";
const LEGACY_THEME_KEYS = ["newscast-theme", "fileserve-theme", "eventtrakr-theme"];

function readCookie(name) {
  const match = document.cookie.match(
    new RegExp("(?:^|; )" + name.replace(/([.$?*|{}()[\]\\/+^])/g, "\\$1") + "=([^;]*)")
  );
  return match ? decodeURIComponent(match[1]) : null;
}

function writeCookie(name, value) {
  document.cookie =
    name + "=" + encodeURIComponent(value) + "; Path=/; SameSite=Lax; Max-Age=31536000";
}

function persistPref(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch (_err) {
    /* private mode */
  }
  writeCookie(key, value);
}

function readShared(shared, legacy, fallback) {
  let value = readCookie(shared) || localStorage.getItem(shared);
  if (!value) {
    for (const key of legacy) {
      value = readCookie(key) || localStorage.getItem(key);
      if (value) break;
    }
  }
  if (value) {
    persistPref(shared, value);
    return value;
  }
  return fallback;
}

function resolvedTheme(pref) {
  if (pref === "light" || pref === "dark") return pref;
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}


function applyTheme(pref) {
  const theme = resolvedTheme(pref);
  document.documentElement.dataset.theme = theme;
  document.documentElement.dataset.themePref = pref;
  document.documentElement.style.colorScheme = theme;
  const meta = document.querySelector("[data-theme-color]");
  var color = getComputedStyle(document.documentElement).getPropertyValue("--theme-meta").trim();
    if (meta && color) meta.setAttribute("content", color);
}

applyTheme(readShared(THEME_KEY, LEGACY_THEME_KEYS, "system"));
window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
  if (readShared(THEME_KEY, LEGACY_THEME_KEYS, "system") === "system") applyTheme("system");
});

function mountSheetsToBody() {
  document.querySelectorAll(".sheet").forEach((sheet) => {
    if (sheet.parentElement !== document.body) {
      document.body.appendChild(sheet);
    }
  });
}

function askConfirm({ title, body, okLabel }) {
  const sheet = document.querySelector("[data-confirm-sheet]");
  if (!sheet) return Promise.resolve(window.confirm(title));
  return new Promise((resolve) => {
    const titleEl = sheet.querySelector("[data-confirm-title]");
    const bodyEl = sheet.querySelector("[data-confirm-body]");
    const okBtn = sheet.querySelector("[data-confirm-ok]");
    const cancelBtn = sheet.querySelector("[data-confirm-cancel]");
    if (titleEl) titleEl.textContent = title;
    if (bodyEl) {
      bodyEl.hidden = !body;
      bodyEl.textContent = body || "";
    }
    if (okBtn) okBtn.textContent = okLabel || "Continue";
    const finish = (value) => {
      sheet.hidden = true;
      sheet.classList.remove("is-open");
      if (!document.querySelector(".sheet.is-open")) {
        document.documentElement.classList.remove("sheet-open");
        document.body.classList.remove("sheet-open");
      }
      sheet.removeEventListener("click", onBackdrop);
      okBtn?.removeEventListener("click", onOk);
      cancelBtn?.removeEventListener("click", onCancel);
      document.removeEventListener("keydown", onKey);
      resolve(value);
    };
    const onOk = () => finish(true);
    const onCancel = () => finish(false);
    const onBackdrop = (event) => {
      if (event.target === sheet) finish(false);
    };
    const onKey = (event) => {
      if (event.key === "Escape") finish(false);
    };
    sheet.addEventListener("click", onBackdrop);
    okBtn?.addEventListener("click", onOk);
    cancelBtn?.addEventListener("click", onCancel);
    document.addEventListener("keydown", onKey);
    if (sheet.parentElement !== document.body) {
      document.body.appendChild(sheet);
    }
    sheet.hidden = false;
    sheet.classList.add("is-open");
    document.documentElement.classList.add("sheet-open");
    document.body.classList.add("sheet-open");
    okBtn?.focus();
  });
}

// Unsaved-changes guard for editors. Links and forms on the page ask with the styled sheet;
// reload, closing the tab and the browser's Back button can only use the browser's own
// prompt (pages can't style it). `scope`: the editor's own forms, which save rather than leave.
function guardLeave(isDirty, { body, scope } = {}) {
  let leaving = false;
  const ask = () =>
    askConfirm({ title: "Leave without saving?", body: body || "Your changes aren't saved.", okLabel: "Leave" });
  document.addEventListener(
    "click",
    (event) => {
      const link = event.target.closest?.("a[href]");
      if (!link || leaving || event.defaultPrevented || event.button !== 0) return;
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || link.hasAttribute("download")) return;
      if (link.target && link.target !== "_self") return;
      const url = new URL(link.href, window.location.href);
      if (!/^https?:$/.test(url.protocol)) return;
      if (url.pathname === window.location.pathname && url.search === window.location.search && url.hash) return;
      if (!isDirty()) return;
      event.preventDefault();
      ask().then((ok) => {
        if (!ok) return;
        leaving = true;
        window.location.href = url.href;
      });
    },
    true,
  );
  document.addEventListener(
    "submit",
    (event) => {
      const form = event.target;
      if (leaving || event.defaultPrevented || (scope && scope.contains(form)) || !isDirty()) return;
      event.preventDefault();
      const submitter = event.submitter; // keeps the clicked button's name/value
      ask().then((ok) => {
        if (!ok) return;
        leaving = true;
        if (typeof form.requestSubmit === "function") form.requestSubmit(submitter || undefined);
        else form.submit();
      });
    },
    true,
  );
  window.addEventListener("beforeunload", (event) => {
    if (leaving || !isDirty()) return;
    event.preventDefault();
    event.returnValue = "";
  });
}

// data-confirm goes on the form (every submit asks) or on one button (only that button asks).
document.querySelectorAll("form").forEach((form) => {
  if (!form.dataset.confirm && !form.querySelector("button[data-confirm]")) return;
  form.addEventListener("submit", (event) => {
    if (form.dataset.confirmPassed === "1") {
      delete form.dataset.confirmPassed;
      return;
    }
    const submitter = event.submitter; // keeps the clicked button's name/value
    const source = submitter?.dataset.confirm ? submitter : form;
    if (!source.dataset.confirm) return;
    event.preventDefault();
    askConfirm({
      title: source.dataset.confirm,
      body: source.dataset.confirmDetail || "",
      okLabel: source.dataset.confirmOk || "Continue",
    }).then((ok) => {
      if (!ok) return;
      form.dataset.confirmPassed = "1";
      if (typeof form.requestSubmit === "function") form.requestSubmit(submitter || undefined);
      else form.submit();
    });
  });
});

function openSheetEl(sheet) {
  if (!sheet) return;
  if (sheet.parentElement !== document.body) {
    document.body.appendChild(sheet);
  }
  sheet.hidden = false;
  sheet.classList.add("is-open");
  document.documentElement.classList.add("sheet-open");
  document.body.classList.add("sheet-open");
}

function closeSheetEl(sheet) {
  if (!sheet) return;
  sheet.hidden = true;
  sheet.classList.remove("is-open");
  if (!document.querySelector(".sheet.is-open")) {
    document.documentElement.classList.remove("sheet-open");
    document.body.classList.remove("sheet-open");
  }
}

document.querySelectorAll("[data-open-sheet]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const name = btn.getAttribute("data-open-sheet") || "";
    const sheet = document.querySelector(`[data-sheet="${name}"]`);
    openSheetEl(sheet);
  });
});

document.querySelectorAll("[data-sheet]").forEach((sheet) => {
  sheet.querySelectorAll("[data-close-sheet]").forEach((closeBtn) => {
    closeBtn.addEventListener("click", () => closeSheetEl(sheet));
  });
  sheet.addEventListener("click", (event) => {
    if (event.target === sheet) closeSheetEl(sheet);
  });
});

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  document.querySelectorAll("[data-sheet].is-open").forEach((sheet) => closeSheetEl(sheet));
});

mountSheetsToBody();

function resetScroll() {
  const main = document.querySelector(".main");
  if (main) main.scrollTop = 0;
  window.scrollTo(0, 0);
}

const settingsRoot = document.querySelector("[data-settings-tabs]");
if (settingsRoot) {
  const settingsChips = settingsRoot.querySelectorAll("[data-settings-tab]");
  const settingsLede = document.querySelector("[data-settings-lede]");
  const settingsTitle = document.querySelector("[data-settings-title]");
  const settingsBack = document.querySelector("[data-settings-hub-back]");
  const hubList = settingsRoot.querySelector("[data-settings-hub-list]");
  const sectionEl = settingsRoot.querySelector("[data-settings-section]");
  const hubLede = settingsRoot.dataset.settingsHubLede || "";

  function readJson(selector, fallback) {
    const node = settingsRoot.querySelector(selector);
    if (!node?.textContent) return fallback;
    try {
      return JSON.parse(node.textContent);
    } catch (_err) {
      return fallback;
    }
  }

  const ledesByTab = readJson("[data-settings-ledes-json]", {});
  const labelsByTab = readJson("[data-settings-labels-json]", {});

  function showSettingsTab(tab, { hub = false } = {}) {
    const next = [...settingsChips].some((chip) => chip.dataset.settingsTab === tab)
      ? tab
      : settingsChips[0]?.dataset.settingsTab || "destinations";
    const onHub = Boolean(hub);
    settingsRoot.classList.toggle("is-hub", onHub);
    settingsRoot.dataset.settingsHub = onHub ? "true" : "false";
    settingsRoot.dataset.settingsActiveTab = next;
    if (hubList) hubList.hidden = !onHub;
    if (sectionEl) sectionEl.hidden = onHub;
    if (settingsBack) settingsBack.hidden = onHub;

    settingsChips.forEach((chip) => {
      const on = chip.dataset.settingsTab === next;
      chip.classList.toggle("is-active", on);
      chip.setAttribute("aria-selected", on ? "true" : "false");
    });
    settingsRoot.querySelectorAll("[data-settings-panel]").forEach((panel) => {
      panel.hidden = onHub || panel.dataset.settingsPanel !== next;
    });
    if (settingsTitle) settingsTitle.textContent = onHub ? "Displays & Notifications" : labelsByTab[next] || next;
    if (settingsLede) settingsLede.textContent = onHub ? hubLede : ledesByTab[next] || "";

    const url = new URL(window.location.href);
    if (onHub) url.searchParams.delete("tab");
    else url.searchParams.set("tab", next);
    window.history.replaceState(null, "", url);
    resetScroll();
  }

  const openTab = (tab) => (event) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    showSettingsTab(tab);
  };
  settingsChips.forEach((chip) => chip.addEventListener("click", openTab(chip.dataset.settingsTab)));
  settingsRoot.querySelectorAll("[data-settings-hub-row]").forEach((row) => {
    row.addEventListener("click", openTab(row.dataset.settingsHubRow));
  });
  if (settingsBack) {
    settingsBack.addEventListener("click", (event) => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      showSettingsTab(settingsRoot.dataset.settingsActiveTab || "destinations", { hub: true });
    });
  }
  showSettingsTab(settingsRoot.dataset.settingsActiveTab || "destinations", {
    hub: settingsRoot.dataset.settingsHub === "true",
  });
}
