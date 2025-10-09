// auth.js — handles Supabase auth and attaches JWT to uploads
const sb = window.supabase.createClient(window.SUPABASE_URL, window.SUPABASE_ANON_KEY);

const elUser = document.getElementById("auth-user");
const btnLogin = document.getElementById("btn-login");
const btnLogout = document.getElementById("btn-logout");

let toastHideTimer;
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

// Helper: update UI by session
async function refreshAuthUI() {
  const { data: { session } } = await sb.auth.getSession();
  const authed = !!session?.user;

  // toggle auth bar labels/buttons
  elUser.textContent = authed ? session.user.email : "";
  btnLogin.style.display  = authed ? "none" : "inline-block";
  btnLogout.style.display = authed ? "inline-block" : "none";

  // gate main UI vs sign-in screen
  const main = document.getElementById("main-content");
  const signin = document.getElementById("signin-screen");
  if (main)   main.style.display   = authed ? "block" : "none";
  if (signin) signin.style.display = authed ? "none"  : "grid";

  document.body.classList.toggle("auth-ok", authed);

  // let other scripts react (e.g., enabling submit)
  document.dispatchEvent(new CustomEvent("auth-state-change", { detail: { session } }));
}

// Sign in with Google (redirect to current origin)
btnLogin.addEventListener("click", async () => {
  await sb.auth.signInWithOAuth({
    provider: "google",
    options: { redirectTo: window.location.origin }
  });
});

// Also wire the big button on the sign-in screen if present
const btnLoginMain = document.getElementById("btn-login-main");
if (btnLoginMain) {
  btnLoginMain.addEventListener("click", () => btnLogin.click());
}

// Sign out (clean UI + URL on success)
btnLogout.addEventListener("click", async () => {
  const { error } = await sb.auth.signOut();
  if (error) {
    showToast(error.message || "Failed to sign out. Please try again.");
    return;
  }

  await refreshAuthUI();

  const cleanUrl = `${window.location.origin}${window.location.pathname}`;
  if (window.location.search || window.location.hash) {
    window.history.replaceState({}, document.title, cleanUrl);
  }
});

// Handle OAuth redirects before refreshing UI state
async function handleOAuthRedirect() {
  const url = new URL(window.location.href);
  const code = url.searchParams.get("code");
  const error = url.searchParams.get("error_description");

  if (error) {
    console.error("OAuth error:", error);
    alert(`Sign-in failed: ${error}`);
    history.replaceState({}, document.title, `${url.origin}${url.pathname}`);
    await refreshAuthUI();
    return;
  }

  if (!code) {
    await refreshAuthUI();
    return;
  }

  const { error: exchangeError } = await sb.auth.exchangeCodeForSession({ code });
  if (exchangeError) {
    console.error("Failed to exchange auth code:", exchangeError);
    alert(`Sign-in failed: ${exchangeError.message || exchangeError}`);
    history.replaceState({}, document.title, `${url.origin}${url.pathname}`);
    await refreshAuthUI();
    return;
  }

  url.searchParams.delete("code");
  url.searchParams.delete("state");
  url.hash = "";
  history.replaceState({}, document.title, `${url.origin}${url.pathname}${url.search}`);

  await refreshAuthUI();
}

// On page load + on state change
handleOAuthRedirect().catch((err) => {
  console.error("Unexpected auth init error", err);
  refreshAuthUI();
});
sb.auth.onAuthStateChange((_evt, _session) => refreshAuthUI());

// ---- Attach Authorization header to your upload fetch ----
// Wrap your existing upload submission so it includes the bearer token.
async function authorizedUpload(url, formData) {
  const { data: { session } } = await sb.auth.getSession();
  const token = session?.access_token;
  if (!token) throw new Error("Not authenticated");
  const res = await fetch(url, {
    method: "POST",
    headers: { "Authorization": `Bearer ${token}` },
    body: formData
  });
  if (!res.ok) {
    const msg = await res.text();
    throw new Error(`Upload failed: ${res.status} ${msg}`);
  }
  return res;
}

// Expose for your existing code to use
window.authorizedUpload = authorizedUpload;
