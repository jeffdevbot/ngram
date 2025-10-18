// auth.js — handles Supabase auth and attaches JWT to uploads
if (!window.supabase) {
  throw new Error("Supabase library not loaded. Ensure it is included before auth.js");
}

const sb = window.supabase.createClient(window.SUPABASE_URL, window.SUPABASE_ANON_KEY);
window.sb = sb;

const elUser = document.getElementById("auth-user");
const btnLogin = document.getElementById("btn-login");
const btnLogout = document.getElementById("btn-logout");

let currentSession = null;
let syncSessionPromise = null;
let toastHideTimer;

const BRAND_ENDPOINT_RE = /\/(process|classify)(?:$|[/?#])/;

function getSelectedBrandIdentifier() {
  const provider = window.__getSelectedBrandId;
  if (typeof provider !== "function") return null;
  const raw = provider();
  if (raw === undefined || raw === null || raw === "") return null;
  const numeric = Number(raw);
  return Number.isFinite(numeric) ? numeric : raw;
}

function showToast(message) {
  const toast = document.getElementById("toast");
  if (toast) {
    toast.textContent = message;
    toast.classList.add("show");
    if (toastHideTimer) clearTimeout(toastHideTimer);
    toastHideTimer = setTimeout(() => toast.classList.remove("show"), 3000);
  } else {
    alert(message);
  }
}

function applySession(session) {
  const previousToken = currentSession?.access_token;
  const previousAuthed = !!currentSession?.user;

  currentSession = session ?? null;
  const authed = !!currentSession?.user;

  if (elUser) {
    elUser.textContent = authed ? currentSession.user.email : "";
  }
  if (btnLogin) {
    btnLogin.style.display = authed ? "none" : "inline-block";
  }
  if (btnLogout) {
    btnLogout.style.display = authed ? "inline-block" : "none";
  }

  const main = document.getElementById("main-content");
  const signin = document.getElementById("signin-screen");
  if (main) main.style.display = authed ? "block" : "none";
  if (signin) signin.style.display = authed ? "none" : "grid";

  document.body.classList.toggle("auth-ok", authed);

  if (previousToken !== currentSession?.access_token || previousAuthed !== authed) {
    document.dispatchEvent(new CustomEvent("auth-state-change", { detail: { session: currentSession, authed } }));
  }
}

async function syncSession() {
  if (syncSessionPromise) {
    return syncSessionPromise;
  }

  syncSessionPromise = sb.auth.getSession()
    .then(({ data: { session } }) => {
      applySession(session);
      return session ?? null;
    })
    .catch((err) => {
      console.error("Failed to fetch auth session", err);
      applySession(null);
      return null;
    })
    .finally(() => {
      syncSessionPromise = null;
    });

  return syncSessionPromise;
}

function clearAuthUrl() {
  const cleanUrl = `${window.location.origin}${window.location.pathname}`;
  if (window.location.search || window.location.hash) {
    window.history.replaceState({}, document.title, cleanUrl);
  }
}

if (btnLogin) {
  btnLogin.addEventListener("click", async () => {
    await sb.auth.signInWithOAuth({
      provider: "google",
      options: { redirectTo: window.location.origin }
    });
  });
}

const btnLoginMain = document.getElementById("btn-login-main");
if (btnLoginMain && btnLogin) {
  btnLoginMain.addEventListener("click", () => btnLogin.click());
}

if (btnLogout) {
  btnLogout.addEventListener("click", async () => {
    if (btnLogout.disabled) return;

    btnLogout.disabled = true;
    btnLogout.setAttribute("aria-busy", "true");

    try {
      const { error: localError } = await sb.auth.signOut({ scope: "local" });
      if (localError) throw localError;

      // Best-effort global sign-out to revoke refresh tokens on other devices.
      sb.auth.signOut({ scope: "global" }).catch((err) => {
        console.warn("Global sign-out failed", err);
      });

      applySession(null);
      clearAuthUrl();
      showToast("Signed out");
    } catch (error) {
      console.error("Sign-out failed", error);
      showToast(error?.message || "Failed to sign out. Please try again.");
      await syncSession();
    } finally {
      btnLogout.disabled = false;
      btnLogout.removeAttribute("aria-busy");
    }
  });
}

async function handleOAuthRedirect() {
  const url = new URL(window.location.href);
  const code = url.searchParams.get("code");
  const error = url.searchParams.get("error_description");

  if (error) {
    console.error("OAuth error:", error);
    alert(`Sign-in failed: ${error}`);
    history.replaceState({}, document.title, `${url.origin}${url.pathname}`);
    await syncSession();
    return;
  }

  if (!code) {
    await syncSession();
    return;
  }

  const { error: exchangeError } = await sb.auth.exchangeCodeForSession({ code });
  if (exchangeError) {
    console.error("Failed to exchange auth code:", exchangeError);
    alert(`Sign-in failed: ${exchangeError.message || exchangeError}`);
    history.replaceState({}, document.title, `${url.origin}${url.pathname}`);
    await syncSession();
    return;
  }

  url.searchParams.delete("code");
  url.searchParams.delete("state");
  url.hash = "";
  history.replaceState({}, document.title, `${url.origin}${url.pathname}${url.search}`);

  await syncSession();
}

sb.auth.onAuthStateChange((_evt, session) => applySession(session));

async function authorizedUpload(url, formData, options = {}) {
  const { timeoutMs = 120000, includeBrand = true, brandPayloadKey = "payload" } = options;

  const session = currentSession ?? (await syncSession());
  const token = session?.access_token;
  if (!token) throw new Error("Not authenticated");

  if (
    includeBrand !== false &&
    typeof FormData !== "undefined" &&
    formData instanceof FormData &&
    BRAND_ENDPOINT_RE.test(url)
  ) {
    const brandId = getSelectedBrandIdentifier();
    if (brandId !== null && brandId !== undefined) {
      let payload = {};
      if (formData.has(brandPayloadKey)) {
        const existing = formData.get(brandPayloadKey);
        if (typeof existing === "string" && existing.trim()) {
          try {
            payload = JSON.parse(existing);
          } catch (err) {
            console.warn("Invalid JSON payload provided to authorizedUpload; overwriting with brand_id.", err);
          }
        }
      }
      if (payload.brand_id === undefined || payload.brand_id === null) {
        payload.brand_id = brandId;
      }
      formData.set(brandPayloadKey, JSON.stringify(payload));
    }
  }

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);

  let res;
  try {
    res = await fetch(url, {
      method: "POST",
      headers: { "Authorization": `Bearer ${token}` },
      body: formData,
      signal: controller.signal,
    });
  } catch (err) {
    if (err.name === "AbortError") {
      throw new Error("Upload timed out. Please try again.");
    }
    throw err;
  } finally {
    clearTimeout(timeout);
  }

  if (!res.ok) {
    const msg = await res.text();
    throw new Error(`Upload failed: ${res.status} ${msg}`);
  }
  return res;
}

window.authorizedUpload = authorizedUpload;

async function authorizedJsonPost(url, payload = {}, options = {}) {
  const { timeoutMs = 120000, includeBrand = true } = options;

  const session = currentSession ?? (await syncSession());
  const token = session?.access_token;
  if (!token) throw new Error("Not authenticated");

  const bodyPayload = { ...(payload || {}) };
  if (includeBrand !== false && BRAND_ENDPOINT_RE.test(url)) {
    const brandId = getSelectedBrandIdentifier();
    if (brandId !== null && brandId !== undefined && bodyPayload.brand_id == null) {
      bodyPayload.brand_id = brandId;
    }
  }

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);

  let res;
  try {
    res = await fetch(url, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(bodyPayload),
      signal: controller.signal,
    });
  } catch (err) {
    if (err.name === "AbortError") {
      throw new Error("Request timed out. Please try again.");
    }
    throw err;
  } finally {
    clearTimeout(timeout);
  }

  if (!res.ok) {
    const msg = await res.text();
    throw new Error(`Request failed: ${res.status} ${msg}`);
  }

  return res;
}

window.authorizedJsonPost = authorizedJsonPost;

handleOAuthRedirect().catch((err) => {
  console.error("Unexpected auth init error", err);
  syncSession();
});
