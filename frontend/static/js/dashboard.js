(function () {
  "use strict";

  const byId = function (id) { return document.getElementById(id); };

  function setText(id, value) {
    const element = byId(id);
    if (element) element.textContent = value === null || value === undefined || value === "" ? "—" : String(value);
  }

  function displayUser(user) {
    const fullName = [user.first_name, user.last_name].filter(Boolean).join(" ").trim() || user.email || "FinPilot user";
    const initials = fullName.split(/\s+/).filter(Boolean).slice(0, 2).map(function (part) { return part.charAt(0); }).join("").toUpperCase();

    setText("user-name", fullName);
    setText("user-role", user.role || "User");
    setText("user-avatar", initials || "F");
    setText("account-name", fullName);
    setText("account-email", user.email);
    setText("account-role", user.role);
    setText("account-id", user.id);
    setText("connection-status", "API session active");
    setText("authentication-status", "Authenticated");
    setText("api-status", "Connected");
  }

  async function initialize() {
    if (!window.FinPilotAuth.hasSession()) {
      window.location.replace("/");
      return;
    }

    try {
      const user = await window.FinPilotAuth.getCurrentUser();
      if (!user || !user.id) throw new Error("The API returned an unexpected user profile.");
      displayUser(user);
    } catch (error) {
      if (error && error.status === 401) {
        window.location.replace("/");
        return;
      }
      setText("connection-status", "API unavailable");
      setText("api-status", "Connection failed");
      byId("api-status").classList.add("pending");
      const alert = byId("dashboard-alert");
      alert.textContent = error && error.message ? error.message : "Could not verify the signed-in user with the API.";
      alert.classList.remove("d-none");
    }
  }

  byId("logout-button").addEventListener("click", async function () {
    const button = byId("logout-button");
    button.disabled = true;
    button.textContent = "Signing out…";
    await window.FinPilotAuth.logout();
    window.location.replace("/");
  });

  window.addEventListener("finpilot:session-expired", function () {
    window.location.replace("/");
  });

  initialize();
})();
