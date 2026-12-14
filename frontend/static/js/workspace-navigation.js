(function () {
  "use strict";

  function currentRole() {
    try {
      const raw = window.sessionStorage.getItem("finpilot.user");
      const user = raw ? JSON.parse(raw) : null;
      return String(user && user.role || "").toUpperCase().replace(/[^A-Z]/g, "");
    } catch (_error) {
      return "";
    }
  }

  function isAdministrator() {
    return currentRole() === "ADMINISTRATOR";
  }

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
    if (isVerificationPage) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }

  function buildSettingsLink(nav) {
    const link = document.createElement("a");
    link.href = "/settings";
    const isCompactVerificationNav = nav.classList.contains("vfy-nav");
    if (isCompactVerificationNav) {
      const icon = document.createElement("span");
      icon.className = "vfy-nav-icon";
      icon.setAttribute("aria-hidden", "true");
      icon.textContent = "⚙";
      link.append(icon, document.createTextNode(" Settings"));
    } else {
      link.className = "sidebar-link";
      const icon = document.createElement("span");
      icon.className = "nav-glyph";
      icon.setAttribute("aria-hidden", "true");
      icon.textContent = "⚙";
      const label = document.createElement("span");
      label.textContent = "System settings";
      link.append(icon, label);
    }
    link.dataset.adminNavigation = "true";
    return link;
  }

  function enableSettingsNavigation(nav) {
    let link = nav.querySelector('a[href="/settings"]');
    if (!isAdministrator()) {
      if (link) link.remove();
      return;
    }
    if (!link) {
      link = buildSettingsLink(nav);
      const accountLink = nav.querySelector('a[href="/account"]');
      if (!accountLink) return;
      accountLink.insertAdjacentElement("afterend", link);
    }
    const isSettingsPage = window.location.pathname.replace(/\/+$/, "") === "/settings";
    link.classList.toggle("active", isSettingsPage);
    if (isSettingsPage) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }

  function initializeNavigation() {
    document.querySelectorAll("nav.sidebar-nav").forEach(function (nav) {
      enableVerificationNavigation(nav);
      enableSettingsNavigation(nav);
    });
    document.querySelectorAll("nav.vfy-nav").forEach(enableSettingsNavigation);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initializeNavigation, { once: true });
  } else {
    initializeNavigation();
  }
})();
