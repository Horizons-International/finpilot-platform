(function () {
  "use strict";

  function buildVerificationLink() {
    const link = document.createElement("a");
    link.className = "sidebar-link";
    link.href = "/verification";

    const icon = document.createElement("span");
    icon.className = "nav-glyph";
    icon.setAttribute("aria-hidden", "true");
    icon.textContent = "✓";

    const label = document.createElement("span");
    label.textContent = "Verification";

    link.append(icon, label);
    return link;
  }

  function enableVerificationNavigation(nav) {
    let link = nav.querySelector('a.sidebar-link[href="/verification"]');

    if (!link) {
      const placeholder = Array.from(nav.querySelectorAll(".sidebar-link.disabled"))
        .find(function (item) {
          return item.textContent.trim().toLowerCase().includes("verification");
        });

      if (placeholder) {
        link = buildVerificationLink();
        const existingIcon = placeholder.querySelector(".nav-glyph");
        if (existingIcon) link.replaceChild(existingIcon.cloneNode(true), link.firstChild);
        placeholder.replaceWith(link);
      } else {
        const customersLink = nav.querySelector('a.sidebar-link[href="/customers"]');
        const overviewLink = nav.querySelector('a.sidebar-link[href="/dashboard"]');
        const anchor = customersLink || overviewLink;
        if (!anchor) return;

        link = buildVerificationLink();
        anchor.insertAdjacentElement("afterend", link);
      }
    }

    const isVerificationPage = window.location.pathname.replace(/\/+$/, "") === "/verification";
    link.classList.toggle("active", isVerificationPage);
    if (isVerificationPage) {
      link.setAttribute("aria-current", "page");
    } else {
      link.removeAttribute("aria-current");
    }
  }

  function initializeNavigation() {
    document.querySelectorAll("nav.sidebar-nav").forEach(enableVerificationNavigation);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initializeNavigation, { once: true });
  } else {
    initializeNavigation();
  }
})();
