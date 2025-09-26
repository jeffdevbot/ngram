from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import StreamingResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.cors import CORSMiddleware
import pandas as pd
import numpy as np
import io, re

app = FastAPI(title="Ecomlabs N-Gram Processor")

# ── CORS (tighten for prod; keep Render URL while testing) ──────────────────────
ALLOWED_ORIGINS = [
    "https://ngram.ecomlabs.ca",
    "https://ecomlabs-ngram.onrender.com",
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["POST", "GET", "OPTIONS"],
    allow_headers=["*"],
)

# ── Static & health check ──────────────────────────────────────────────────────
app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/healthz")
def healthz():
    return {"ok": True}

# ── Regex helpers ──────────────────────────────────────────────────────────────
ASIN_RE  = re.compile(r"^[a-z0-9]{10}$", re.I)
TOKEN_RE = re.compile(r"[^a-z0-9\s]+", re.I)

def clean_query_str(q: str) -> str:
    q = str(q).strip().lower()
    q = TOKEN_RE.sub(" ", q)
    return re.sub(r"\s+", " ", q).strip()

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

    for c in ["Impression","Click","Spend","Order 14d","Sales 14d"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)

    df["Query"] = df["Query"].astype(str)
    # Remove ASIN-only queries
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

# ── UI ─────────────────────────────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
def home():
    return """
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
  <main class="container" id="main-content">
    <div class="card">
      <header>
        <h1>N-Gram Processor</h1>
        <p>Upload your Search Term Report to generate an Excel file with Monogram, Bigram, and Trigram analysis for each campaign.</p>
      </header>

      <form id="upload-form" action="/process" method="post" enctype="multipart/form-data">
        <!-- Hidden file input (used by click on drop zone) -->
        <input type="file" id="file-upload" name="file" accept=".xlsx, .xls, .csv" required hidden>

        <!-- Drag & Drop Zone (also opens file dialog on click/Enter/Space) -->
        <div id="drop-zone" class="drop-zone" role="button" tabindex="0"
             aria-label="Drop file here or press Enter to choose a file">
          <div class="dz-inner">
            <strong>Drag & drop</strong> your Search Term Report here<br/>
            <span class="dz-hint">or click to choose a file</span>
            <div class="dz-types">(.xlsx, .xls, .csv)</div>
          </div>
        </div>

        <!-- Selected filename -->
        <div id="file-name" class="file-chosen">No file selected</div>

        <button id="submit-btn" type="submit" class="btn-primary" disabled>Generate Report</button>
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

  <script>
    const uploadForm = document.getElementById('upload-form');
    const mainContent = document.getElementById('main-content');
    const loadingOverlay = document.getElementById('loading-overlay');
    const fileUpload = document.getElementById('file-upload');
    const fileNameDisplay = document.getElementById('file-name');
    const dropZone = document.getElementById('drop-zone');
    const submitBtn = document.getElementById('submit-btn');
    const toast = document.getElementById('toast');

    // Enable submit when a file is present
    function updateUIForFile() {
      const hasFile = fileUpload.files && fileUpload.files.length > 0;
      fileNameDisplay.textContent = hasFile ? fileUpload.files[0].name : 'No file selected';
      submitBtn.disabled = !hasFile;
    }

    fileUpload.addEventListener('change', updateUIForFile);

    // Show loading overlay on submit (only when a file is selected)
    let submitted = false;
    uploadForm.addEventListener('submit', (e) => {
      if (!fileUpload.files.length) {
        e.preventDefault();
        dropZone.focus();
        return;
      }
      submitted = true;
      mainContent.style.display = 'none';
      loadingOverlay.style.display = 'flex';
    });

    window.addEventListener('focus', () => {
      if (submitted) {
        loadingOverlay.style.display = 'none';
        mainContent.style.display = 'block';
        toast.classList.add('show');
        setTimeout(() => toast.classList.remove('show'), 3000);
        submitted = false;
      }
    });

    // --- Drag & Drop ---
    const allowed = ['.xlsx','.xls','.csv'];
    const isAllowed = (name) => allowed.some(ext => name.toLowerCase().endsWith(ext));

    const preventDefaults = (e) => { e.preventDefault(); e.stopPropagation(); };
    // Prevent the browser from opening the file if dropped outside the zone
    ['dragover','drop'].forEach(evt =>
      window.addEventListener(evt, preventDefaults, false)
    );

    ['dragenter','dragover','dragleave','drop'].forEach(evt =>
      dropZone.addEventListener(evt, preventDefaults, false)
    );

    const highlight = () => dropZone.classList.add('dragover');
    const unhighlight = () => dropZone.classList.remove('dragover');

    dropZone.addEventListener('dragover', (e) => {
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
      highlight();
    });
    dropZone.addEventListener('dragenter', highlight);
    ['dragleave','drop','blur'].forEach(evt =>
      dropZone.addEventListener(evt, unhighlight)
    );

    dropZone.addEventListener('click', () => fileUpload.click());
    dropZone.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') fileUpload.click();
    });

    dropZone.addEventListener('drop', (e) => {
      const dt = e.dataTransfer;
      if (!dt || !dt.files || !dt.files.length) return;
      const f = dt.files[0];
      if (!isAllowed(f.name)) {
        alert('Unsupported file type. Please use .xlsx, .xls, or .csv');
        return;
      }
      const dataTransfer = new DataTransfer();
      dataTransfer.items.add(f);
      fileUpload.files = dataTransfer.files;
      updateUIForFile(); // Do NOT auto-submit; user will click the button
    });
  </script>
</body>
</html>
    """

# ── Processing ─────────────────────────────────────────────────────────────────
@app.post("/process")
async def process(file: UploadFile = File(...)):
    # Parse
    content = await file.read()
    try:
        df = read_backview(file.filename, content)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Parse error: {e}")

    # Build workbook in-memory
    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="xlsxwriter") as writer:
        book = writer.book

        # Formats
        header_fmt   = book.add_format({"bg_color":"#FFCC99","bold":False,"border":1})
        grey_hdr_fmt = book.add_format({"bg_color":"#F2F2F2","bold":True,"border":1})
        title_fmt    = book.add_format({"bold":True,"underline":True,"bottom":2,"bottom_color":"#0077CC"})
        pct_fmt      = book.add_format({"num_format":"0.00%"})
        two_dec_fmt  = book.add_format({"num_format":"0.00"})  # CPC to 2 dp

        def write_pretty_table(ws, start_col: int, title: str, dfx: pd.DataFrame) -> int:
            """
            Writes a titled table. Leaves one empty spacer row under title,
            and one empty spacer column before the next block.

            Layout:
              row 0 -> title
              row 1 -> blank spacer
              row 2 -> headers
              row 3+-> data
            """
            ws.write(0, start_col, title, title_fmt)

            cols = list(dfx.columns)
            for j, col in enumerate(cols):
                fmt = grey_hdr_fmt if col in ("NE/NP","Comments") else header_fmt
                ws.write(2, start_col + j, col, fmt)

            # Body starts at row 3
            for i, row in enumerate(dfx.itertuples(index=False), start=3):
                for j, val in enumerate(row):
                    col_name = cols[j]
                    if col_name in ("CTR","CVR","ACOS"):
                        ws.write_number(i, start_col + j, float(val or 0), pct_fmt)
                    elif col_name == "CPC":
                        ws.write_number(i, start_col + j, float(val or 0), two_dec_fmt)
                    else:
                        ws.write(i, start_col + j, val)

            # spacer column between tables
            return start_col + len(cols) + 1

        used_lower = set()

        for camp, sub in df.groupby("Campaign Name"):
            cname = str(camp)
            # Skip Exact match + Display campaigns
            if any(x in cname for x in ["Ex.", "SDI", "SDV"]):
                continue

            sheet_name = make_unique_sheet_name(cname, used_lower)
            ws = book.add_worksheet(sheet_name)
            writer.sheets[sheet_name] = ws

            # Build tables in order: Monogram → Bigram → Trigram → Search Term
            mono = build_ngram(sub, 1)
            bi   = build_ngram(sub, 2)
            tri  = build_ngram(sub, 3)

            # Search Term table: remove "Campaign Name"; add NE/NP + Comments
            raw = sub.rename(columns={"Query": "Search Term"})[
                ["Search Term","Impression","Click","Spend","Order 14d","Sales 14d"]
            ].copy()
            raw["NE/NP"] = ""
            raw["Comments"] = ""

            col = 0
            col = write_pretty_table(ws, col, "Monogram", mono)
            col = write_pretty_table(ws, col, "Bigram", bi)
            col = write_pretty_table(ws, col, "Trigram", tri)
            col = write_pretty_table(ws, col, "Search Term", raw)

            # After Search Term table, leave one blank column and add headings
            spacer_col = col + 1
            bold_fmt = book.add_format({"bold": True})
            ws.write(2, spacer_col, "Monogram", bold_fmt)
            ws.write(2, spacer_col + 1, "Bigram", bold_fmt)
            ws.write(2, spacer_col + 2, "Trigram", bold_fmt)

            ws.set_zoom(110)  # comfort; users can adjust as needed

    out.seek(0)
    dl_name = re.sub(r"\.(xlsx|xls|csv|txt)$","", file.filename, flags=re.I) + "_ngrams.xlsx"
    return StreamingResponse(
        out,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={dl_name}"}
    )
