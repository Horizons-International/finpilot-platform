(function () {
  "use strict";

  const api = window.FinPilotApi;

  function decodeJwtPayload(token) {
    // This only reads the session ID so the UI can request session revocation.
    // The backend remains responsible for validating the JWT signature and claims.
    try {
      const parts = String(token || "").split(".");
      if (parts.length !== 3) return null;
      const encoded = parts[1].replace(/-/g, "+").replace(/_/g, "/");
      const padded = encoded.padEnd(Math.ceil(encoded.length / 4) * 4, "=");
      const binary = window.atob(padded);
      const bytes = Uint8Array.from(binary, function (character) { return character.charCodeAt(0); });
      return JSON.parse(new TextDecoder().decode(bytes));
    } catch (_error) {
      return null;
    }
  }

  async function login(credentials) {
    const result = await api.request("/api/v1/auth/login", {
      method: "POST",
      auth: false,
      retryAuth: false,
      body: credentials,
    });

    if (!result || !result.access_token || !result.refresh_token || !result.user) {
      throw new Error("The API returned an unexpected login response.");
    }

    api.session.setTokens(result.access_token, result.refresh_token);
    api.session.setUser(result.user);
    return result.user;
  }

  async function getCurrentUser() {
    return api.request("/api/v1/me");
  }

  async function getProfile() {
    return api.request("/api/v1/profile");
  }

  async function logout() {
    const accessToken = api.session.getAccessToken();
    const payload = decodeJwtPayload(accessToken);
    const sessionId = payload && typeof payload.sid === "string" ? payload.sid : null;

    try {
      if (sessionId && accessToken) {
        await api.request("/api/v1/security/sessions/" + encodeURIComponent(sessionId) + "/revoke", {
          method: "POST",
          body: null,
        });
      }
    } catch (_error) {
      // Clear the browser's credentials even when the server cannot be reached.
    } finally {
      api.session.clear();
    }
  }

  window.FinPilotAuth = Object.freeze({
    login: login,
    getCurrentUser: getCurrentUser,
    getProfile: getProfile,
    logout: logout,
    hasSession: function () { return Boolean(api.session.getAccessToken()); },
    getStoredUser: function () { return api.session.getUser(); },
  });
})();
