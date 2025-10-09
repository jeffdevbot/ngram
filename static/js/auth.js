// auth.js — handles Supabase auth and attaches JWT to uploads
const sb = window.supabase.createClient(window.SUPABASE_URL, window.SUPABASE_ANON_KEY);

const elUser = document.getElementById("auth-user");
const btnLogin = document.getElementById("btn-login");
const btnLogout = document.getElementById("btn-logout");

// Helper: update UI by session
async function refreshAuthUI() {
  const { data: { session } } = await sb.auth.getSession();
  if (session?.user) {
    elUser.textContent = session.user.email;
    btnLogin.style.display = "none";
    btnLogout.style.display = "inline-block";
    document.body.classList.add("auth-ok");
  } else {
    elUser.textContent = "";
    btnLogin.style.display = "inline-block";
    btnLogout.style.display = "none";
    document.body.classList.remove("auth-ok");
  }
  document.dispatchEvent(new CustomEvent("auth-state-change", { detail: { session } }));
}

// Sign in with Google (redirect back to current origin)
btnLogin.addEventListener("click", async () => {
  await sb.auth.signInWithOAuth({
    provider: "google",
    options: { redirectTo: window.location.origin }
  });
});

// Sign out
btnLogout.addEventListener("click", async () => {
  await sb.auth.signOut();
  await refreshAuthUI();
});

// On page load + on state change
refreshAuthUI();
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
