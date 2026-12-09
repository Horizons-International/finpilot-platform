(function () {
  "use strict";

  const byId = function (id) { return document.getElementById(id); };

  function setText(id, value) {
    const element = byId(id);
    if (element) {
      element.textContent = value === null || value === undefined || value === ""
        ? "—"
        : String(value);
    }
  }

  function displayUser(user, profile, storedUser) {
    const firstName = profile.first_name || user.first_name || "";
    const lastName = profile.last_name || user.last_name || "";
    const fullName = [firstName, lastName].filter(Boolean).join(" ").trim()
      || profile.email || user.email || "FinPilot user";
    const initials = fullName.split(/\s+/).filter(Boolean).slice(0, 2)
      .map(function (part) { return part.charAt(0); }).join("").toUpperCase() || "F";
    const role = profile.role || user.role || storedUser.role || "User";
    const status = profile.status || storedUser.status || "Unknown";

    setText("user-name", fullName);
    setText("user-role", String(role).replace(/_/g, " "));
    setText("user-avatar", initials);
    setText("account-profile-avatar", initials);
    setText("profile-full-name", fullName);
    setText("profile-email", profile.email || user.email);
    setText("profile-first-name", firstName);
    setText("profile-last-name", lastName);
    setText("profile-email-address", profile.email || user.email);
    setText("profile-phone", profile.phone_number);
    setText("profile-role", String(role).replace(/_/g, " "));
    setText("profile-account-status", String(status).replace(/_/g, " "));
    setText("profile-id", profile.id || user.id);
    setText("profile-tenant-code", storedUser.tenant_code);
    setText("profile-tenant-id", storedUser.tenant_id);
    setText("profile-status", String(status).replace(/_/g, " "));
    setText("account-connection", "Account loaded");
  }

  async function initialize() {
    if (!window.FinPilotAuth || !window.FinPilotAuth.hasSession()) {
      window.location.replace("/");
      return;
    }

    const logoutButton = byId("logout-button");
    logoutButton.addEventListener("click", async function () {
      logoutButton.disabled = true;
      logoutButton.textContent = "Signing out…";
      await window.FinPilotAuth.logout();
      window.location.replace("/");
    });

    window.addEventListener("finpilot:session-expired", function () {
      window.location.replace("/");
    });

    try {
      const user = await window.FinPilotAuth.getCurrentUser();
      // /api/v1/profile returns the current user's phone number and account status;
      // /api/v1/me remains the authoritative identity/authorization check.
      const profile = await window.FinPilotAuth.getProfile();
      if (!user || !user.id || !profile || !profile.id) {
        throw new Error("The API returned an incomplete user profile.");
      }
      displayUser(user, profile, window.FinPilotAuth.getStoredUser() || {});
    } catch (error) {
      if (error && error.status === 401) {
        window.location.replace("/");
        return;
      }
      setText("account-connection", "Unable to load account");
      const alert = byId("account-alert");
      alert.textContent = error && error.message
        ? error.message
        : "Could not retrieve your account information.";
      alert.classList.remove("d-none");
    }
  }

  initialize();
})();
