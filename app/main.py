import json
import logging
import os
import hashlib
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, UploadFile, File, HTTPException, Depends, Form, Request
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError
from starlette.middleware.cors import CORSMiddleware
from supabase import create_client
import pandas as pd
import numpy as np
import io, re
import time, tempfile, gc
import unicodedata
from typing import Dict, Optional, Iterable

from .profiles import get_profile
# psutil is preferred for RSS; fall back to resource if unavailable
try:
    import psutil  # added to requirements.txt
    _HAS_PSUTIL = True
except Exception:
    psutil = None
    _HAS_PSUTIL = False
    import resource

APP_VERSION = "2025-10-05-summary-grouping"

app = FastAPI(title="Ecomlabs N-Gram Processor")
MAX_UPLOAD_MB = 40  # hard cap for incoming files

SUPABASE_JWT_SECRET = os.getenv("SUPABASE_JWT_SECRET")  # from Supabase Settings → API → JWT secret
SUPABASE_JWT_AUDIENCE = "authenticated"
SUPABASE_ISS = "https://iqkmygvncovwdxagewal.supabase.co/auth/v1"
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_SERVICE_ROLE = os.getenv("SUPABASE_SERVICE_ROLE")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY")
ENABLE_USAGE_LOGGING = os.getenv("ENABLE_USAGE_LOGGING", "0") == "1"
_supabase = (
    create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE)
    if ENABLE_USAGE_LOGGING and SUPABASE_URL and SUPABASE_SERVICE_ROLE
    else None
)

STATIC_DIR = Path("static")
PROFILES_TEMPLATE = (STATIC_DIR / "profiles.html").read_text(encoding="utf-8")


def _inject_supabase_config(html: str) -> str:
    return (
        html.replace("{{SUPABASE_URL}}", SUPABASE_URL or "")
        .replace("{{SUPABASE_ANON_KEY}}", SUPABASE_ANON_KEY or "")
    )


def log_usage_async(payload: dict):
    try:
        if _supabase and ENABLE_USAGE_LOGGING:
            _supabase.table("usage_events").insert(payload).execute()
    except Exception as e:
        print(f"[usage_log] failed: {e}")

auth_scheme = HTTPBearer(auto_error=True)


def verify_supabase_jwt(token: str):
    if not SUPABASE_JWT_SECRET:
        raise RuntimeError("SUPABASE_JWT_SECRET not set")
    try:
        payload = jwt.decode(
            token,
            SUPABASE_JWT_SECRET,
            algorithms=["HS256"],
            audience=SUPABASE_JWT_AUDIENCE,
            options={"verify_iss": True},
            issuer=SUPABASE_ISS,
        )
        return payload
    except JWTError as e:
        raise HTTPException(status_code=401, detail=f"Invalid token: {str(e)}")


def require_user(
    request: Request, creds: HTTPAuthorizationCredentials = Depends(auth_scheme)
):
    token = creds.credentials
    payload = verify_supabase_jwt(token)
    request.state.user = payload
    request.state.access_token = token
    return payload


# ── CORS ───────────────────────────────────────────────────────────────────────
DEFAULT_ALLOWED = ",".join([
    "https://ngram.ecomlabs.ca",
    "https://ngram-dev.onrender.com",
    "https://ecomlabs-ngram.onrender.com",
])
ALLOWED_ORIGINS = [
    origin.strip() for origin in os.getenv("ALLOWED_ORIGINS", DEFAULT_ALLOWED).split(",") if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["POST", "GET", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "*"],
)

# ── Memory logging middleware ────────────────────────────────────────────────
logger = logging.getLogger(__name__)


def _rss_mb():
    if _HAS_PSUTIL:
        return psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)
    # ru_maxrss is KB on Linux; convert to MB
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


@app.middleware("http")
async def mem_logging(request, call_next):
    t0 = time.time()
    m0 = _rss_mb()
    try:
        response = await call_next(request)
        return response
    finally:
        m1 = _rss_mb()
        dt = time.time() - t0
        logger.info(
            f"[MEM] path={request.url.path} rss_start_mb={m0:.1f} rss_end_mb={m1:.1f} "
            f"delta_mb={m1 - m0:.1f} dur_s={dt:.2f}"
        )

# ── Static & health check ──────────────────────────────────────────────────────
app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/healthz")
def healthz():
    return {"ok": True, "version": APP_VERSION}

# ── Regex helpers ──────────────────────────────────────────────────────────────
ASIN_RE  = re.compile(r"^[a-z0-9]{10}$", re.I)
TOKEN_RE = re.compile(r"[^a-z0-9\s]+", re.I)
_MATCH_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
_MATCH_SPACE_RE = re.compile(r"\s+")
TAG_COLUMNS = ["Irrelevant", "Brand", "Competitor", "LLM"]
NAVY_TAG_COLUMNS = {"Irrelevant", "Brand", "Competitor", "LLM"}

def clean_query_str(q: str) -> str:
    q = str(q).strip().lower()
    q = TOKEN_RE.sub(" ", q)
    return re.sub(r"\s+", " ", q).strip()


def _normalize_for_matching(text: str) -> str:
    if text is None:
        return ""
    norm = unicodedata.normalize("NFKC", str(text))
    norm = norm.lower()
    norm = _MATCH_PUNCT_RE.sub(" ", norm)
    norm = _MATCH_SPACE_RE.sub(" ", norm)
    return norm.strip()


def _build_phrase_pattern(values: list[str]) -> Optional[re.Pattern]:
    seen: set[str] = set()
    parts: list[str] = []
    for value in values:
        normalized = _normalize_for_matching(value)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        tokens = normalized.split(" ")
        if not tokens:
            continue
        phrase = r"\s+".join(re.escape(tok) for tok in tokens)
        parts.append(rf"(?:^|\s){phrase}(?:\s|$)")
    if not parts:
        return None
    combined = "|".join(f"(?:{p})" for p in parts)
    return re.compile(combined)


def _append_search_term_tags(
    raw_df: pd.DataFrame,
    pattern_map: Dict[str, Optional[re.Pattern]],
) -> tuple[pd.DataFrame, Dict[str, int]]:
    counts = {"Irrelevant": 0, "Brand": 0, "Competitor": 0}

    if raw_df.empty:
        for column in TAG_COLUMNS:
            raw_df[column] = ""
        ordered = _order_search_term_columns(raw_df.columns)
        return raw_df.loc[:, ordered], counts

    normalized = raw_df["Search Term"].map(_normalize_for_matching)
    for column in ("Irrelevant", "Brand", "Competitor"):
        pattern = pattern_map.get(column)
        if pattern is None:
            mask = pd.Series(False, index=raw_df.index)
        else:
            mask = normalized.str.contains(pattern, regex=True, na=False)
        raw_df[column] = np.where(mask, "Y", "")
        counts[column] = int(mask.sum())

    raw_df["LLM"] = ""

    ordered = _order_search_term_columns(raw_df.columns)
    return raw_df.loc[:, ordered], counts


def _order_search_term_columns(columns: Iterable[str]) -> list[str]:
    """Return the desired Search Term column order."""
    non_tag = [
        col
        for col in columns
        if col not in TAG_COLUMNS and col not in ("NE/NP", "Comments")
    ]
    ordered = list(non_tag)
    ordered.extend(TAG_COLUMNS)
    for trailing in ("NE/NP", "Comments"):
        if trailing in columns:
            ordered.append(trailing)
    return ordered

# ── Numeric sanitizer (currency/format agnostic, dot-decimal only) ────────────
NUMERIC_COLS = ["Impression","Click","Spend","Order 14d","Sales 14d"]

def clean_numeric(col: pd.Series) -> pd.Series:
    s = col.astype(str)

    # Convert (1,234.56) or (C$12.00) to negative: -(1,234.56)
    s = s.str.replace(r"\(([^)]*)\)", r"-\1", regex=True)

    # Remove spaces and commas (thousands separators)
    s = s.str.replace(",", "", regex=False).str.replace(" ", "", regex=False)

    # Keep only digits, dot, and minus; drops any currency letters/symbols (€, £, $, C, CA, etc.)
    s = s.str.replace(r"[^\d\.\-]", "", regex=True)

    return pd.to_numeric(s, errors="coerce").fillna(0.0)

# ── Vectorized n-gram builder (no iterrows) ────────────────────────────────────
def build_ngram(df: pd.DataFrame, n: int) -> pd.DataFrame:
    cols_out = ["N-gram","Impression","Click","Spend","Order 14d","Sales 14d",
                "CTR","CVR","CPC","ACOS","NE/NP","Comments"]
    if df.empty:
        return pd.DataFrame(columns=cols_out)

    work = df[["Query","Impression","Click","Spend","Order 14d","Sales 14d"]].copy()
    work["__tokens"] = work["Query"].map(clean_query_str).str.split()

    def row_ngrams(tokens):
        L = len(tokens)
        if L < n:
            return []
        return [" ".join(tokens[i:i+n]) for i in range(L - n + 1)]

    work["N-gram"] = work["__tokens"].apply(row_ngrams)
    work = work.loc[
        work["N-gram"].str.len() > 0,
        ["N-gram","Impression","Click","Spend","Order 14d","Sales 14d"],
    ]
    work = work.explode("N-gram", ignore_index=True)

    g = work.groupby("N-gram", as_index=False).sum(numeric_only=True)
    g["CTR"]  = (g["Click"]/g["Impression"]).replace([np.inf,-np.inf],0).fillna(0)
    g["CVR"]  = (g["Order 14d"]/g["Click"]).replace([np.inf,-np.inf],0).fillna(0)
    g["CPC"]  = (g["Spend"]/g["Click"]).replace([np.inf,-np.inf],0).fillna(0)
    g["ACOS"] = (g["Spend"]/g["Sales 14d"]).replace([np.inf,-np.inf],0).fillna(0)
    g["NE/NP"] = ""
    g["Comments"] = ""
    return g[cols_out].sort_values(["Sales 14d","Click"], ascending=[False, False]).reset_index(drop=True)

# ── Input parsing ───────────────────────────────────────────────────────────────
def read_backview(file_name: str, buf: bytes) -> pd.DataFrame:
    # Reports have metadata rows; real header is row 9 (0-index -> header=8)
    if file_name.lower().endswith((".xlsx", ".xls")):
        df = pd.read_excel(io.BytesIO(buf), sheet_name=0, header=8)
    else:
        df = pd.read_csv(io.BytesIO(buf))

    def norm(s: str) -> str:
        return re.sub(r"\s+", " ", str(s).strip().lower())

    colmap = {}
    for c in df.columns:
        cl = norm(c)
        if cl in {"customer search term","query","search term","customer_search_term"}:
            colmap[c] = "Query"
        elif cl in {"impression","impressions"}:
            colmap[c] = "Impression"
        elif cl in {"click","clicks"}:
            colmap[c] = "Click"
        elif "spend" in cl:
            colmap[c] = "Spend"
        elif cl in {"order 14d","orders 14d","14 day total orders (#)","14 day total orders","total orders 14d"}:
            colmap[c] = "Order 14d"
        elif cl in {"sales 14d","14 day total sales","14 day total sales (cad)","14 day total sales (usd)"}:
            colmap[c] = "Sales 14d"
        elif cl in {"campaign name","campaign","campaignname"}:
            colmap[c] = "Campaign Name"

    df = df.rename(columns=colmap)

    needed = ["Query","Impression","Click","Spend","Order 14d","Sales 14d","Campaign Name"]
    missing = [c for c in needed if c not in df.columns]
    if missing:
        seen = [str(x) for x in df.columns.tolist()]
        raise ValueError(f"Missing columns: {missing}. Saw columns: {seen[:12]}")

    # Sanitize numeric fields (handles C$, €, £, $, parentheses, commas)
    for c in NUMERIC_COLS:
        df[c] = clean_numeric(df[c])

    df["Query"] = df["Query"].astype(str)
    # Remove ASIN-only queries
    df = df[df["Query"].str.strip().str.lower().str.match(ASIN_RE) == False]

    return df[needed]


def read_backview_path(path: str, original_name: str) -> pd.DataFrame:
    # Reports have metadata rows; real header is row 9 (0-index -> header=8)
    name = original_name.lower()
    if name.endswith((".xlsx", ".xls")):
        df = pd.read_excel(path, sheet_name=0, header=8)
    else:
        df = pd.read_csv(path)

    def norm(s: str) -> str:
        return re.sub(r"\s+", " ", str(s).strip().lower())

    colmap = {}
    for c in df.columns:
        cl = norm(c)
        if cl in {"customer search term", "query", "search term", "customer_search_term"}:
            colmap[c] = "Query"
        elif cl in {"impression", "impressions"}:
            colmap[c] = "Impression"
        elif cl in {"click", "clicks"}:
            colmap[c] = "Click"
        elif "spend" in cl:
            colmap[c] = "Spend"
        elif cl in {"order 14d", "orders 14d", "14 day total orders (#)", "14 day total orders", "total orders 14d"}:
            colmap[c] = "Order 14d"
        elif cl in {"sales 14d", "14 day total sales", "14 day total sales (cad)", "14 day total sales (usd)"}:
            colmap[c] = "Sales 14d"
        elif cl in {"campaign name", "campaign", "campaignname"}:
            colmap[c] = "Campaign Name"

    df = df.rename(columns=colmap)

    needed = ["Query", "Impression", "Click", "Spend", "Order 14d", "Sales 14d", "Campaign Name"]
    missing = [c for c in needed if c not in df.columns]
    if missing:
        seen = [str(x) for x in df.columns.tolist()]
        raise ValueError(f"Missing columns: {missing}. Saw columns: {seen[:12]}")

    for c in NUMERIC_COLS:
        df[c] = clean_numeric(df[c])

    df["Query"] = df["Query"].astype(str)
    df = df[df["Query"].str.strip().str.lower().str.match(ASIN_RE) == False]

    return df[needed]

def make_unique_sheet_name(name: str, used_lower: set) -> str:
    """Sanitize, 31-char cap, ensure case-insensitive uniqueness by suffixing."""
    name = re.sub(r'[:\\\/\?\*\[\]]', ' ', str(name))
    name = re.sub(r'\s+', ' ', name).strip() or "Sheet"
    base = name[:31]
    cand = base
    i = 2
    while cand.lower() in used_lower:
        suffix = f" ({i})"
        cand = (base[:31-len(suffix)] + suffix)[:31]
        i += 1
    used_lower.add(cand.lower())
    return cand


def derive_category(campaign_name: str) -> tuple[str, str, list[str]]:
    """Returns (category_raw, category_key, notes)."""
    notes: list[str] = []
    s = str(campaign_name)
    parts = s.split("|", 1)
    if len(parts) == 1:
        notes.append("No `|` detected—category derived from full name.")
        left = s.strip()
    else:
        left = parts[0].strip()
    if " - " in left:
        category_raw = left.rsplit(" - ", 1)[-1].strip()
    else:
        notes.append("Used left chunk as category (no spaced hyphen).")
        category_raw = left.strip()
    category_key = re.sub(r"\s+", " ", category_raw).strip().lower()
    if not category_key:
        notes.append("Category empty; assigned '(uncategorized)'.")
        category_raw = "(uncategorized)"
        category_key = "(uncategorized)"
    return category_raw, category_key, notes


PALETTE = [
    "#4C78A8", "#F58518", "#54A24B", "#EECA3B", "#B279A2", "#FF9DA6", "#9D755D", "#2978B5", "#8F8F8F", "#A0CBE8",
    "#FFBE7D", "#59A14F", "#F2CF5B", "#B6992D", "#AF7AA1", "#FF9DA7", "#D3D3D3", "#76B7B2", "#E15759", "#F28E2B",
]


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _is_dark(hex_color: str) -> bool:
    # Perceived luminance (ITU-R BT.601)
    r, g, b = _hex_to_rgb(hex_color)
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    return luma < 140  # threshold for deciding white vs black text


def color_for_category(category_key: str) -> str:
    """Deterministically pick a tab color from PALETTE for a given category key."""
    h = hashlib.md5(category_key.encode("utf-8")).hexdigest()
    idx = int(h[:8], 16) % len(PALETTE)
    return PALETTE[idx]

# ── UI ─────────────────────────────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
def home():
    html = r"""
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0"/>
  <title>Ecomlabs N-Gram Processor</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="/static/style.css">
</head>
<body>
  <div id="auth-bar" style="
  position: fixed; top: 12px; right: 12px; z-index: 1000;
  display: flex; gap: 8px; align-items: center;">
    <span id="auth-user" style="font-size: 14px; color: #555"></span>
    <button id="btn-login" type="button">Sign in with Google</button>
    <button id="btn-logout" type="button" style="display:none;">Sign out</button>
  </div>
  <section id="signin-screen" style="
  min-height: 60vh; display: grid; place-items: center; padding: 24px;">
    <div class="card" style="max-width:640px;">
      <header>
        <h1>Sign in</h1>
        <p>This tool is for <strong>Ecomlabs employees</strong> only. Please sign in with your Google Workspace account to continue.</p>
      </header>
      <div style="display:flex; gap:12px; justify-content:flex-start;">
        <button id="btn-login-main" type="button" class="btn-primary">Sign in with Google</button>
      </div>
    </div>
  </section>
  <main class="container" id="main-content" style="display:none;">
    <div class="card">
      <header>
        <h1>N-Gram Processor</h1>
        <p>Upload your Search Term Report to generate an Excel file with Monogram, Bigram, and Trigram analysis for each campaign.</p>
        <p class="aux-link"><a href="/profiles">Open Client Profile Manager</a></p>
      </header>

      <form id="upload-form" action="/process" method="post" enctype="multipart/form-data">
        <div class="upload-field">
          <label for="brand-select">Client Profile <span aria-hidden="true">*</span></label>
          <select id="brand-select" name="brand_id" required disabled>
            <option value="">Select a client profile</option>
          </select>
          <p class="field-hint" id="brand-select-hint">Client profiles are managed from the Client Profile Manager.</p>
        </div>
        <input type="file" id="file-upload" name="file" accept=".xlsx, .xls, .csv" required hidden>
        <div id="drop-zone" class="drop-zone" role="button" tabindex="0"
             aria-label="Drop file here or press Enter to choose a file">
          <div class="dz-inner">
            <strong>Drag & drop</strong> your Search Term Report here<br/>
            <span class="dz-hint">or click to choose a file</span>
            <div class="dz-types">(.xlsx, .xls, .csv)</div>
          </div>
        </div>
        <div id="file-name" class="file-chosen">No file selected</div>
        <button id="submit-btn" type="submit" class="btn-primary" disabled>Upload &amp; Process</button>
      </form>
    </div>

    <footer class="footer-logo">
      <div class="text-logo" aria-label="Ecomlabs">Ecom<span>labs</span></div>
    </footer>
  </main>

  <div id="loading-overlay" role="status" aria-live="polite">
    <div class="loader">
      <div class="block"></div><div class="block"></div><div class="block"></div>
      <div class="block"></div><div class="block"></div>
    </div>
    <p class="loading-text">Analyzing N-Grams…</p>
  </div>

  <div id="toast" class="toast" aria-live="polite">Download started</div>

  <!-- ✅ Load Supabase JS v2 from CDN -->
  <script src="https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2"></script>

  <!-- ✅ Inject environment variables -->
  <script>
    window.SUPABASE_URL = __SUPABASE_URL__;
    window.SUPABASE_ANON_KEY = __SUPABASE_ANON_KEY__;
  </script>

  <!-- ✅ Load auth and page logic AFTER Supabase -->
  <script src="/auth.js"></script>

  <script>
    (function() {
      const uploadForm      = document.getElementById('upload-form');
      const mainContent     = document.getElementById('main-content');
      const loadingOverlay  = document.getElementById('loading-overlay');
      const fileUpload      = document.getElementById('file-upload');
      const fileNameDisplay = document.getElementById('file-name');
      const dropZone        = document.getElementById('drop-zone');
      const submitBtn       = document.getElementById('submit-btn');
      const toastEl         = document.getElementById('toast');
      const brandSelect     = document.getElementById('brand-select');

      let toastTimer = null;
      let brandLoadPromise = null;

      const isAuthed = () => document.body.classList.contains('auth-ok');

      function showToastMessage(message) {
        if (!toastEl) {
          alert(message);
          return;
        }
        toastEl.textContent = message;
        toastEl.classList.add('show');
        if (toastTimer) clearTimeout(toastTimer);
        toastTimer = setTimeout(() => toastEl.classList.remove('show'), 3000);
      }

      function escapeHtml(value) {
        return String(value ?? '')
          .replace(/&/g, '&amp;')
          .replace(/</g, '&lt;')
          .replace(/>/g, '&gt;')
          .replace(/"/g, '&quot;')
          .replace(/'/g, '&#39;');
      }

      function getSelectedBrandId() {
        if (!brandSelect) return '';
        return (brandSelect.value || '').trim();
      }

      window.__getSelectedBrandId = getSelectedBrandId;

      function resetBrandSelect() {
        if (!brandSelect) return;
        brandSelect.innerHTML = '<option value="">Select a client profile</option>';
        brandSelect.value = '';
        brandSelect.disabled = true;
      }

      function updateFileUI() {
        const hasFile = fileUpload.files && fileUpload.files.length > 0;
        fileNameDisplay.textContent = hasFile ? fileUpload.files[0].name : 'No file selected';
      }

      function updateSubmitState() {
        const hasFile = fileUpload.files && fileUpload.files.length > 0;
        const hasBrand = !!getSelectedBrandId();
        submitBtn.disabled = !hasFile || !isAuthed() || !hasBrand;
      }

      async function loadBrandOptions(force = false) {
        if (!brandSelect || !window.sb) return;
        if (!isAuthed()) {
          resetBrandSelect();
          updateSubmitState();
          return;
        }
        if (brandLoadPromise && !force) return brandLoadPromise;

        brandSelect.disabled = true;
        brandSelect.innerHTML = '<option value="">Loading client profiles…</option>';

        const query = window.sb
          .from('client_profiles')
          .select('id, brand_name')
          .order('brand_name', { ascending: true });

        brandLoadPromise = query;

        try {
          const { data, error } = await query;
          if (error) throw error;
          const rows = Array.isArray(data) ? data : [];
          const previous = getSelectedBrandId();

          brandSelect.innerHTML = '<option value="">Select a client profile</option>' +
            rows
              .map((row) => {
                const idValue = row && row.id !== undefined && row.id !== null ? row.id : "";
                const nameValue = row && row.brand_name !== undefined && row.brand_name !== null ? row.brand_name : "";
                const id = escapeHtml(String(idValue));
                const name = escapeHtml(String(nameValue));
                return `<option value="${id}">${name}</option>`;
              })
              .join('');

          if (previous && rows.some((row) => String(row.id) === previous)) {
            brandSelect.value = previous;
          } else {
            brandSelect.value = '';
          }

          brandSelect.disabled = false;

          if (!rows.length) {
            showToastMessage('No client profiles found. Create one in the Client Profile Manager.');
          }
        } catch (err) {
          console.error('Failed to load client profiles', err);
          brandSelect.innerHTML = '<option value="">Select a client profile</option>';
          brandSelect.disabled = false;
          showToastMessage('Failed to load client profiles. Please try again.');
        } finally {
          brandLoadPromise = null;
          updateSubmitState();
        }
      }

      if (fileUpload) {
        fileUpload.addEventListener('change', () => {
          updateFileUI();
          updateSubmitState();
        });
      }

      if (brandSelect) {
        brandSelect.addEventListener('change', updateSubmitState);
      }

      document.addEventListener('auth-state-change', (event) => {
        updateSubmitState();
        if (event?.detail?.authed) {
          loadBrandOptions(true);
          if (brandSelect) brandSelect.disabled = false;
        } else {
          resetBrandSelect();
        }
      });

      if (uploadForm) {
        uploadForm.addEventListener('submit', async (e) => {
          e.preventDefault();
          if (!fileUpload.files.length) { updateFileUI(); updateSubmitState(); return; }
          if (!isAuthed()) { alert('Please sign in to upload.'); return; }

          const brandId = getSelectedBrandId();
          if (!brandId) {
            showToastMessage('Please select a client profile before uploading.');
            if (brandSelect) brandSelect.focus();
            return;
          }

          mainContent.style.display = 'none';
          loadingOverlay.style.display = 'flex';

          const formData = new FormData();
          formData.append('file', fileUpload.files[0]);
          formData.append('brand_id', brandId);

          try {
            const res = await window.authorizedUpload('/process', formData, { timeoutMs: 180000, includeBrand: true });
            const blob = await res.blob();
            const disposition = res.headers.get('Content-Disposition') || '';
            const match = disposition.match(/filename\*=UTF-8''([^;]+)|filename="?([^";]+)"?/i);
            const rawName = match ? (match[1] || match[2]) : 'ngrams.xlsx';
            const filename = decodeURIComponent((rawName || 'ngrams.xlsx').replace(/\"/g, ''));

            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = filename;
            document.body.appendChild(a);
            a.click();
            a.remove();
            URL.revokeObjectURL(url);

            showToastMessage('Download started');
          } catch (err) {
            console.error(err);
            alert(err?.message || 'Upload failed');
          } finally {
            loadingOverlay.style.display = 'none';
            mainContent.style.display = 'block';
          }
        });
      }

      const allowed = ['.xlsx','.xls','.csv'];
      const isAllowed = (name) => allowed.some(ext => name.toLowerCase().endsWith(ext));
      const preventDefaults = (e) => { e.preventDefault(); e.stopPropagation(); };

      if (dropZone) {
        ['dragover','drop'].forEach(evt => window.addEventListener(evt, preventDefaults, false));
        ['dragenter','dragover','dragleave','drop'].forEach(evt => dropZone.addEventListener(evt, preventDefaults, false));

        const highlight   = () => dropZone.classList.add('dragover');
        const unhighlight = () => dropZone.classList.remove('dragover');

        dropZone.addEventListener('dragover', (e) => { if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy'; highlight(); });
        dropZone.addEventListener('dragenter', highlight);
        ['dragleave','drop','blur'].forEach(evt => dropZone.addEventListener(evt, unhighlight));

        dropZone.addEventListener('click', () => fileUpload.click());
        dropZone.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') fileUpload.click(); });

        dropZone.addEventListener('drop', (e) => {
          const dt = e.dataTransfer;
          if (!dt || !dt.files || !dt.files.length) return;
          const f = dt.files[0];
          if (!isAllowed(f.name)) { alert('Unsupported file type. Please use .xlsx, .xls, or .csv'); return; }

          try {
            const dataTransfer = new DataTransfer();
            dataTransfer.items.add(f);
            fileUpload.files = dataTransfer.files;
          } catch {
            fileNameDisplay.textContent = f.name;
          }
          updateFileUI();
          updateSubmitState();
        });
      }

      updateFileUI();
      updateSubmitState();

      if (isAuthed()) {
        if (brandSelect) brandSelect.disabled = false;
        loadBrandOptions();
      } else {
        resetBrandSelect();
      }
    })();
  </script>

</body>
</html>
    """

    return (
        html.replace("__SUPABASE_URL__", json.dumps(SUPABASE_URL or ""))
        .replace("__SUPABASE_ANON_KEY__", json.dumps(SUPABASE_ANON_KEY or ""))
    )


@app.head("/")
def home_head():
    return HTMLResponse(status_code=200)


@app.get("/profiles", response_class=HTMLResponse)
def profiles_page():
    return _inject_supabase_config(PROFILES_TEMPLATE)


@app.get("/auth.js")
def auth_js():
    return FileResponse(STATIC_DIR / "js" / "auth.js")


@app.get("/profiles.js")
def profiles_js():
    return FileResponse(STATIC_DIR / "profiles.js")

# ── Processing ─────────────────────────────────────────────────────────────────
START_ROW = 3  # leave an extra blank line before tables

@app.post("/process")
async def process_report(
    request: Request,
    file: UploadFile = File(...),
    payload: str = Form(None),
    brand_id_form: str = Form("", alias="brand_id"),
    user=Depends(require_user),
):
    # 'user' is the decoded JWT payload; you can read user['email'] if needed.
    # Stream upload to disk in chunks with a size cap
    brand_id_value = (brand_id_form or "").strip()
    if payload:
        try:
            payload_data = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="Invalid payload.") from exc
        if isinstance(payload_data, dict) and payload_data.get("brand_id") is not None:
            brand_id_value = str(payload_data.get("brand_id")).strip()

    if not brand_id_value:
        raise HTTPException(status_code=400, detail="Please select a client profile.")

    access_token = getattr(request.state, "access_token", None)
    if not access_token:
        raise HTTPException(status_code=401, detail="Invalid or missing token.")

    try:
        profile = await get_profile(str(brand_id_value), access_token=access_token)
    except HTTPException as exc:
        raise exc
    except Exception as exc:  # pragma: no cover - defensive guard
        raise HTTPException(status_code=503, detail="supabase_unavailable") from exc

    total = 0
    CHUNK = 1024 * 1024 * 2  # 2 MB
    with tempfile.NamedTemporaryFile(delete=False) as tmp:
        tmp_path = tmp.name
        while True:
            chunk = await file.read(CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_UPLOAD_MB * 1024 * 1024:
                await file.close()
                tmp.close()
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
                raise HTTPException(status_code=413, detail="File too large")
            tmp.write(chunk)
    await file.close()
    try:
        df = read_backview_path(tmp_path, file.filename)
    except Exception as e:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise HTTPException(status_code=400, detail=f"Parse error: {e}")
    # delete the uploaded temp file now that it's parsed
    try:
        os.unlink(tmp_path)
    except OSError:
        pass

    brand_terms = [profile.name] if profile.name else []
    pattern_map = {
        "Irrelevant": _build_phrase_pattern(profile.auto_negate_terms),
        "Brand": _build_phrase_pattern(brand_terms),
        "Competitor": _build_phrase_pattern(profile.competitor_brands),
    }

    tag_totals = {"Irrelevant": 0, "Brand": 0, "Competitor": 0}

    campaign_items = []
    for camp, sub in df.groupby("Campaign Name"):
        cname = str(camp)
        if any(x in cname for x in ["Ex.", "SDI", "SDV"]):
            continue

        category_raw, category_key, cat_notes = derive_category(cname)

        mono = build_ngram(sub, 1)
        bi = build_ngram(sub, 2)
        tri = build_ngram(sub, 3)

        raw = sub.rename(columns={"Query": "Search Term"})[
            ["Search Term", "Impression", "Click", "Spend", "Order 14d", "Sales 14d"]
        ].copy()

        raw["NE/NP"] = ""
        raw["Comments"] = ""
        raw = raw[
            [
                "Search Term",
                "Impression",
                "Click",
                "Spend",
                "Order 14d",
                "Sales 14d",
                "NE/NP",
                "Comments",
            ]
        ]

        raw, counts = _append_search_term_tags(raw, pattern_map)
        for key, value in counts.items():
            tag_totals[key] += value

        notes = list(cat_notes)
        if mono.empty:
            notes.append("Monogram table has no rows.")
        if bi.empty:
            notes.append("Bigram table has no rows.")
        if tri.empty:
            notes.append("Trigram table has no rows.")
        if raw.empty:
            notes.append("Search Term table has no rows.")

        campaign_items.append(
            {
                "campaign_name": cname,
                "category_raw": category_raw,
                "category_key": category_key,
                "mono": mono,
                "bi": bi,
                "tri": tri,
                "raw": raw,
                "notes": notes,
            }
        )

    logger.info(
        "[tagging] client=%s competitor=%d brand=%d irrelevant=%d",
        brand_id_value,
        tag_totals["Competitor"],
        tag_totals["Brand"],
        tag_totals["Irrelevant"],
    )

    if not campaign_items:
        raise HTTPException(status_code=400, detail="No eligible campaigns after filters (Ex./SD*).")

    campaign_items.sort(key=lambda x: (x["category_key"], x["campaign_name"].lower()))

    preview_used = set()
    for item in campaign_items:
        raw_name = item["campaign_name"]
        sanitized = re.sub(r'[:\\\/\?\*\[\]]', ' ', str(raw_name))
        sanitized = re.sub(r"\s+", " ", sanitized).strip() or "Sheet"
        base = sanitized[:31]
        assigned = make_unique_sheet_name(raw_name, preview_used)
        if len(sanitized) > len(base) and "Sheet name truncated to ≤31 chars." not in item["notes"]:
            item["notes"].append("Sheet name truncated to ≤31 chars.")
        if re.search(r'[:\\\/\?\*\[\]]', str(raw_name)) and "Invalid characters stripped from sheet name." not in item["notes"]:
            item["notes"].append("Invalid characters stripped from sheet name.")
        if assigned.lower() != base.lower() and "De-duplicated with suffix." not in item["notes"]:
            item["notes"].append("De-duplicated with suffix.")
        item["sheet_name"] = assigned

    # Build workbook to a temp file on disk
    with tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx") as out_tmp:
        out_path = out_tmp.name
    with pd.ExcelWriter(
        out_path,
        engine="xlsxwriter",
    ) as writer:
        book = writer.book

        # Formats
        header_fmt = book.add_format({"bg_color": "#FFCC99", "bold": False, "border": 1})
        navy_tag_hdr_fmt = book.add_format(
            {"bg_color": "#0B3D91", "bold": False, "border": 1, "font_color": "#FFFFFF"}
        )
        grey_hdr_fmt = book.add_format({"bg_color": "#F2F2F2", "bold": True, "border": 1})
        title_fmt = book.add_format({"bold": True, "underline": True, "bottom": 2, "bottom_color": "#0077CC"})
        pct_fmt = book.add_format({"num_format": "0.00%"})
        two_dec_fmt = book.add_format({"num_format": "0.00"})
        bold_fmt = book.add_format({"bold": True})
        wrap_fmt = book.add_format({"text_wrap": True})
        back_fmt = book.add_format({"color": "#666666", "italic": True, "underline": 1})

        def write_pretty_table(ws, start_col: int, title: str, dfx: pd.DataFrame) -> tuple[int, int]:
            ws.write(START_ROW + 0, start_col, title, title_fmt)
            cols = list(dfx.columns)
            for j, col in enumerate(cols):
                if col in NAVY_TAG_COLUMNS:
                    fmt = navy_tag_hdr_fmt
                elif col in ("NE/NP", "Comments"):
                    fmt = grey_hdr_fmt
                else:
                    fmt = header_fmt
                ws.write(START_ROW + 2, start_col + j, col, fmt)
            for i, row in enumerate(dfx.itertuples(index=False), start=START_ROW + 3):
                for j, val in enumerate(row):
                    col_name = cols[j]
                    if col_name in ("CTR", "CVR", "ACOS"):
                        ws.write_number(i, start_col + j, float(val or 0), pct_fmt)
                    elif col_name == "CPC":
                        ws.write_number(i, start_col + j, float(val or 0), two_dec_fmt)
                    else:
                        ws.write(i, start_col + j, val)
            data_first_excel_row = (START_ROW + 3) + 1
            return start_col + len(cols) + 1, data_first_excel_row

        summary_ws = book.add_worksheet("Summary")
        writer.sheets["Summary"] = summary_ws

        # Freeze top row + first 2 columns (keeps headers + key fields on screen)
        summary_ws.freeze_panes(1, 2)

        # Column titles (renamed)
        sum_headers = [
            "Campaign",
            "Category",
            "Search Terms",
            "Monograms",
            "Bigrams",
            "Trigrams",
            "Notes / Warnings",
        ]

        # Header formatting (bold, borders)
        hdr_fmt = book.add_format({"bold": True, "bg_color": "#F2F2F2", "border": 1, "align": "left", "valign": "vcenter"})
        for j, h in enumerate(sum_headers):
            summary_ws.write(0, j, h, hdr_fmt)

        # Base formats for body cells
        text_left = book.add_format({"border": 1, "align": "left", "valign": "top"})
        text_left_wrap = book.add_format({"border": 1, "align": "left", "valign": "top", "text_wrap": True})
        count_center = book.add_format({"border": 1, "align": "center", "valign": "vcenter"})
        link_fmt_center = book.add_format({"border": 1, "align": "left", "valign": "vcenter", "color": "blue", "underline": 1})
        zebra_fmt = book.add_format({"bg_color": "#FAFAFA"})

        # Set readable column widths
        # A: Campaign, B: Category, C–F counts, G: Notes
        summary_ws.set_column("A:A", 60)  # Campaign (hyperlink)
        summary_ws.set_column("B:B", 28)  # Category (colored)
        summary_ws.set_column("C:F", 13)  # counts
        summary_ws.set_column("G:G", 60)  # Notes / Warnings

        # Optional: small run info top-right (above table)
        runinfo_fmt = book.add_format({"italic": True, "font_color": "#666666"})
        summary_ws.write(0, 9, f"Generated: {datetime.now():%Y-%m-%d %H:%M}", runinfo_fmt)
        summary_ws.write(1, 9, f"Version: {APP_VERSION}", runinfo_fmt)

        row = 1
        sheet_name_map: dict[str, str] = {}

        # Precompute colors per category
        cat_color: dict[str, str] = {}
        for item in campaign_items:
            cat_color[item["category_key"]] = color_for_category(item["category_key"])

        # Write rows
        for item in campaign_items:
            cname = item["campaign_name"]
            cat_raw = item["category_raw"]
            color_hex = cat_color[item["category_key"]]
            # Pick white/black text for contrast
            font_color = "#FFFFFF" if _is_dark(color_hex) else "#000000"
            cat_fmt = book.add_format({"border": 1, "align": "left", "valign": "vcenter", "bg_color": color_hex, "font_color": font_color, "bold": True})

            # A: Campaign (temporary plain text; hyperlink applied later)
            summary_ws.write(row, 0, cname, text_left)
            # B: Category (colored cell)
            summary_ws.write(row, 1, cat_raw, cat_fmt)
            # C–F: counts
            summary_ws.write_number(row, 2, len(item["raw"]), count_center)
            summary_ws.write_number(row, 3, len(item["mono"]), count_center)
            summary_ws.write_number(row, 4, len(item["bi"]), count_center)
            summary_ws.write_number(row, 5, len(item["tri"]), count_center)
            # G: Notes (wrap)
            notes_text = "; ".join(item["notes"]) if item["notes"] else ""
            summary_ws.write(row, 6, notes_text, text_left_wrap)

            sheet_name_map[cname] = item["sheet_name"]
            row += 1

        for item in campaign_items:
            sheet_name = item["sheet_name"]
            ws = book.add_worksheet(sheet_name)
            writer.sheets[sheet_name] = ws
            ws.set_tab_color(cat_color[item["category_key"]])

            ws.write(0, 0, "Campaign:", bold_fmt)
            ws.write(0, 1, item["campaign_name"], wrap_fmt)
            ws.write_url(1, 0, "internal:'Summary'!A1", back_fmt, "← Back to Summary")
            ws.set_row(0, 24)
            ws.set_column(1, 1, 60)

            col = 0
            col, _ = write_pretty_table(ws, col, "Monogram", item["mono"])
            mono_start_col = 0

            col, _ = write_pretty_table(ws, col, "Bigram", item["bi"])
            bigram_start_col = 13

            col, _ = write_pretty_table(ws, col, "Trigram", item["tri"])
            trigram_start_col = 26

            col, _ = write_pretty_table(ws, col, "Search Term", item["raw"])

            placeholder_start = col + 1
            ws.write(START_ROW + 2, placeholder_start + 0, "Monogram", bold_fmt)
            ws.write(START_ROW + 2, placeholder_start + 1, "Bigram", bold_fmt)
            ws.write(START_ROW + 2, placeholder_start + 2, "Trigram", bold_fmt)

            first_data_excel_row = START_ROW + 4
            for r_i in range(len(item["mono"])):
                excel_row = first_data_excel_row + r_i
                ws.write_formula(
                    (START_ROW + 3) + r_i,
                    mono_start_col + 10,
                    f"=IF(ISNUMBER(MATCH(A{excel_row},AX:AX,0)),\"NP\",\"\")",
                )
            for r_i in range(len(item["bi"])):
                excel_row = first_data_excel_row + r_i
                ws.write_formula(
                    (START_ROW + 3) + r_i,
                    bigram_start_col + 10,
                    f"=IF(ISNUMBER(MATCH(N{excel_row},AY:AY,0)),\"NP\",\"\")",
                )
            for r_i in range(len(item["tri"])):
                excel_row = first_data_excel_row + r_i
                ws.write_formula(
                    (START_ROW + 3) + r_i,
                    trigram_start_col + 10,
                    f"=IF(ISNUMBER(MATCH(AA{excel_row},AZ:AZ,0)),\"NP\",\"\")",
                )

            ws.set_zoom(110)

        # Add hyperlinks + zebra striping + autofilter
        last_data_row = row - 1
        r = 1
        for item in campaign_items:
            sname = sheet_name_map[item["campaign_name"]]
            summary_ws.write_url(r, 0, f"internal:'{sname}'!A1", link_fmt_center, item["campaign_name"])
            if r % 2 == 0:
                summary_ws.set_row(r, None, zebra_fmt)
            r += 1

    summary_ws.autofilter(0, 0, last_data_row, len(sum_headers) - 1)

    dl_name = re.sub(r"\.(xlsx|xls|csv|txt)$", "", file.filename, flags=re.I) + "_ngrams.xlsx"
    # cleanup large objects before returning
    del df, campaign_items
    gc.collect()
    return FileResponse(
        out_path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=dl_name,
    )


@app.get("/auth/me")
def me(user=Depends(require_user)):
    return {"user": {"sub": user.get("sub"), "email": user.get("email")}}
