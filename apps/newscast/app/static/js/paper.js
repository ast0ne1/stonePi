// Front page (F25): back-issue picker and Print (A4 / A3).
(function () {
  "use strict";
  const root = document.querySelector("[data-front-page]");
  if (!root) return;

  function prefixed(path) {
    const prefix = (document.documentElement.dataset.stonepiPrefix || "").replace(/\/$/, "");
    if (!prefix || !path.startsWith("/") || path.startsWith(prefix + "/")) return path;
    return prefix + path;
  }

  const issue = document.querySelector("[data-fp-issue]");
  if (issue) {
    issue.addEventListener("change", () => {
      if (issue.value) window.location.href = prefixed(issue.value);
    });
  }

  // A photo that fails to load leaves no empty frame behind.
  document.querySelectorAll("[data-fp-photo]").forEach((img) => {
    const drop = () => {
      const wrap = img.closest("[data-fp-photo-wrap]");
      (wrap || img).remove();
    };
    if (img.complete && img.naturalWidth === 0) drop();
    else img.addEventListener("error", drop, { once: true });
  });

  // @page can't be switched by a class, so Print writes the page size (and the footer
  // with the page number, where the browser supports page margin boxes) just before printing.
  function cssString(text) {
    return '"' + String(text).replace(/\\/g, "\\\\").replace(/"/g, '\\"') + '"';
  }
  let pageStyle = null;
  function setPage(size) {
    const html = document.documentElement;
    html.classList.remove("fp-print-a4", "fp-print-a3");
    html.classList.add(size === "A3" ? "fp-print-a3" : "fp-print-a4");
    if (!pageStyle) {
      pageStyle = document.createElement("style");
      pageStyle.setAttribute("data-fp-page", "");
      document.head.appendChild(pageStyle);
    }
    const foot = `${root.dataset.fpTitle || "NewsCast"} · ${root.dataset.fpDate || ""} · Page `;
    pageStyle.textContent =
      `@page { size: ${size === "A3" ? "A3" : "A4"} portrait; margin: 12mm; ` +
      `@bottom-center { content: ${cssString(foot)} counter(page); font-size: 7pt; color: #444; } }`;
    // Chrome/Edge 131+ draw the footer on every page; elsewhere (Safari) the in-page line at
    // the end of the paper stands in for it.
    const chrome = navigator.userAgent.match(/Chrome\/(\d+)/);
    const marginBoxes = Boolean(chrome && Number(chrome[1]) >= 131);
    root.querySelector(".fp-print-foot")?.toggleAttribute("hidden", marginBoxes);
  }

  document.querySelectorAll("[data-fp-print]").forEach((button) => {
    button.addEventListener("click", () => {
      setPage(button.getAttribute("data-fp-print") || "A4");
      const sheet = button.closest(".sheet");
      if (sheet) {
        sheet.hidden = true;
        sheet.classList.remove("is-open");
        document.documentElement.classList.remove("sheet-open");
        document.body.classList.remove("sheet-open");
      }
      // Let the sheet close and the layout settle before the print dialog takes a snapshot.
      window.setTimeout(() => window.print(), 60);
    });
  });
  // Ctrl+P without the button still prints a sensible A4 page.
  window.addEventListener("beforeprint", () => {
    if (!document.documentElement.matches(".fp-print-a4, .fp-print-a3")) setPage("A4");
  });
})();
