(function () {
  "use strict";

  const KEYS = Object.freeze({
    accessToken: "finpilot.accessToken",
    refreshToken: "finpilot.refreshToken",
    user: "finpilot.user",
  });

  const API_BASE_URL = String(window.FINPILOT_API_BASE_URL || "").replace(/\/$/, "");
  let refreshPromise = null;

  function getSessionValue(key) {
    try { return window.sessionStorage.getItem(key); } catch (_error) { return null; }
  }

  function setSessionValue(key, value) {
    try {
      if (value === null || value === undefined || value === "") window.sessionStorage.removeItem(key);
      else window.sessionStorage.setItem(key, String(value));
    } catch (_error) {
      throw new Error("This browser session does not allow session storage. Enable it to sign in.");
    }
  }

  const session = {
    getAccessToken: function () { return getSessionValue(KEYS.accessToken); },
    getRefreshToken: function () { return getSessionValue(KEYS.refreshToken); },
    setAccessToken: function (token) { setSessionValue(KEYS.accessToken, token); },
    setTokens: function (accessToken, refreshToken) {
      setSessionValue(KEYS.accessToken, accessToken);
      setSessionValue(KEYS.refreshToken, refreshToken);
    },
    getUser: function () {
      const raw = getSessionValue(KEYS.user);
      if (!raw) return null;
      try { return JSON.parse(raw); } catch (_error) { return null; }
    },
    setUser: function (user) { setSessionValue(KEYS.user, JSON.stringify(user || {})); },
    clear: function () {
      setSessionValue(KEYS.accessToken, null);
      setSessionValue(KEYS.refreshToken, null);
      setSessionValue(KEYS.user, null);
    },
  };

  class ApiError extends Error {
    constructor(message, status, payload) {
      super(message);
      this.name = "ApiError";
      this.status = status;
      this.payload = payload;
    }
  }

  async function readJson(response) {
    const body = await response.text();
    if (!body) return null;
    try { return JSON.parse(body); } catch (_error) { return { message: body.slice(0, 300) }; }
  }

  function getErrorMessage(payload, fallback) {
    if (!payload || typeof payload !== "object") return fallback;
    const base = typeof payload.message === "string"
      ? payload.message
      : (typeof payload.detail === "string" ? payload.detail : fallback);
    if (Array.isArray(payload.errors) && payload.errors.length) {
      const details = payload.errors.map(function (item) {
        if (!item || typeof item !== "object") return "";
        const message = typeof item.message === "string" ? item.message : "";
        const field = typeof item.field === "string" ? item.field : "";
        return field ? field + ": " + message : message;
      }).filter(Boolean);
      if (details.length) return base + " " + details.join("; ");
    }
    return base;
  }

  async function refreshAccessToken() {
    const refreshToken = session.getRefreshToken();
    if (!refreshToken) return false;
    if (refreshPromise) return refreshPromise;

    refreshPromise = (async function () {
      try {
        const response = await fetch(API_BASE_URL + "/api/v1/auth/refresh", {
          method: "POST",
          headers: { "Content-Type": "application/json", "Accept": "application/json" },
          body: JSON.stringify({ refresh_token: refreshToken }),
          credentials: "same-origin",
        });
        const payload = await readJson(response);
        const data = payload && payload.data;
        if (!response.ok || !data || typeof data.access_token !== "string") return false;
        session.setAccessToken(data.access_token);
        return true;
      } catch (_error) {
        return false;
      } finally {
        refreshPromise = null;
      }
    })();
    return refreshPromise;
  }

  function requestHeaders(settings, accept) {
    const headers = new Headers(settings.headers || {});
    headers.set("Accept", accept || "application/json");
    if (settings.auth && session.getAccessToken()) {
      headers.set("Authorization", "Bearer " + session.getAccessToken());
    }
    return headers;
  }

  async function handleUnauthorized(response, path, settings) {
    if (response.status !== 401 || !settings.auth || !settings.retryAuth || path === "/api/v1/auth/refresh") {
      return false;
    }
    const refreshed = await refreshAccessToken();
    if (refreshed) return true;
    session.clear();
    window.dispatchEvent(new CustomEvent("finpilot:session-expired"));
    return false;
  }

  async function request(path, options) {
    const settings = Object.assign({ method: "GET", auth: true, retryAuth: true }, options || {});
    const method = String(settings.method || "GET").toUpperCase();
    const headers = requestHeaders(settings, "application/json");
    let body = settings.body;
    const isFormData = typeof FormData !== "undefined" && body instanceof FormData;
    if (body !== undefined && body !== null && !isFormData && typeof body !== "string") {
      headers.set("Content-Type", "application/json");
      body = JSON.stringify(body);
    }

    let response = await fetch(API_BASE_URL + path, {
      method: method,
      headers: headers,
      body: body,
      credentials: "same-origin",
      cache: "no-store",
    });
    if (await handleUnauthorized(response, path, settings)) {
      return request(path, Object.assign({}, settings, { retryAuth: false }));
    }

    const payload = await readJson(response);
    if (!response.ok) throw new ApiError(getErrorMessage(payload, "The request could not be completed."), response.status, payload);
    if (payload && payload.success === false) throw new ApiError(getErrorMessage(payload, "The request could not be completed."), response.status, payload);
    return payload && Object.prototype.hasOwnProperty.call(payload, "data") ? payload.data : payload;
  }

  async function requestBlob(path, options) {
    const settings = Object.assign({ method: "GET", auth: true, retryAuth: true }, options || {});
    const headers = requestHeaders(settings, "application/pdf, image/png, image/jpeg, */*");
    let response = await fetch(API_BASE_URL + path, {
      method: String(settings.method || "GET").toUpperCase(),
      headers: headers,
      credentials: "same-origin",
      cache: "no-store",
    });
    if (await handleUnauthorized(response, path, settings)) {
      return requestBlob(path, Object.assign({}, settings, { retryAuth: false }));
    }
    if (!response.ok) {
      const payload = await readJson(response);
      throw new ApiError(getErrorMessage(payload, "The document preview could not be loaded."), response.status, payload);
    }
    return {
      blob: await response.blob(),
      contentType: response.headers.get("content-type") || "application/octet-stream",
    };
  }

  window.FinPilotApi = Object.freeze({
    request: request,
    requestBlob: requestBlob,
    session: session,
    ApiError: ApiError,
  });
})();
