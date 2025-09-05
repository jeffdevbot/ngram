from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import StreamingResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.cors import CORSMiddleware
import pandas as pd
import numpy as np
import io, re

app = FastAPI(title="Ecomlabs N-Gram Processor")

# CORS (tighten later to your domain)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["POST", "GET", "OPTIONS"],
    allow_headers=["*"],
)

# Serve /static (for style.css)
app.mount("/static", StaticFiles(directory="static"), name="static")

ASIN_RE = re.compile(r"^[a-z0-9]{10}$", re.I)
TOKEN_RE = re.compile(r"[^a-z0-9\s]+", re.I)

def clean_query(q: str) -> str:
    q = str(q).strip().lower()
    q = TOKEN_RE.sub(" ", q)
    q = re.sub(r"\s+", " ", q).strip()
    return q

def ngrams(tokens, n):
    return [" ".join(tokens[i:i+n]) for i in range(len(tokens)-n+1)]

def build_ngram(df: pd.DataFrame, n: int) -> pd.DataFrame:
    rows = []
    for _, r in df.iterrows():
        toks = clean_query(r["Query"]).split()
        if len(toks) < n:
            continue
        for ng in ngrams(toks, n):
            rows.append([ng, r["Impression"], r["Click"], r["Spend"], r["Order 14d"], r["Sales 14d"]])
    cols = ["N-gram","Impression","Click","Spend","Order 14d","Sales 14d","CTR","CVR","CPC","ACOS","NE/NP","Comments"]
    if not rows:
        return pd.DataFrame(columns=cols)
    g = pd.DataFrame(rows, columns=cols[:6]).groupby("N-gram", as_index=False).sum(numeric_only=True)
    g["CTR"]  = (g["Click"]/g["Impression"]).replace([np.inf,-np.inf],0).fillna(0)
    g["CVR"]  = (g["Order 14d"]/g["Click"]).replace([np.inf,-np.inf],0).fillna(0)
    g["CPC"]  = (g["Spend"]/g["Click"]).replace([np.inf,-np.inf],0).fillna(0)
    g["ACOS"] = (g["Spend"]/g["Sales 14d"]).replace([np.inf,-np.inf],0).fillna(0)
    g["NE/NP"] = ""
    g["Comments"] = ""
    return g[cols].sort_values(["Sales 14d","Click"], ascending=[False, False]).reset_index(drop=True)

def read_backview(file_name: str, buf: bytes) -> pd.DataFrame:
    # Reports often have metadata rows; real header is row 9 (0-index => header=8)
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
    """
    Sanitize, truncate to 31 chars, ensure uniqueness (case-insensitive).
    Append ' (2)', ' (3)', … if needed within 31 chars.
    """
    name = re.sub(r'[:\\\/\?\*\[\]]', ' ', str(name))
    name = re.sub(r'\s+', ' ', name).strip()
    if not name:
        name = "Sheet"
    base = name[:31]
    cand = base
    i = 2
    while cand.lower() in used_lower:
        suffix = f" ({i})"
        cand = (base[:31-len(suffix)] + suffix)[:31]
        i += 1
    used_lower.add(cand.lower())
    return cand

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

      <form id="upload-form">
        <div class="file-input-wrapper">
          <label for="file-upload" class="file-upload-label">Choose File</label>
          <span id="file-name">No file selected</span>
          <input type="file" id="file-upload" name="file" accept=".xlsx,.xls,.csv,.txt" required hidden>
        </div>
        <button type="submit" class="btn-primary">Generate Report</button>
      </form>

      <!-- Success toast -->
      <div id="toast" class="toast" role="status" aria-live="polite">
        <span class="toast-text">✅ N-gram workbook generated and downloaded.</span>
        <button id="toast-close" class="toast-close" aria-label="Dismiss">×</button>
      </div>

      <!-- Error box -->
      <div id="error" class="error" role="alert" aria-live="assertive" hidden></div>
    </div>

    <footer class="footer-logo">
      <img src="https://assets-global.website-files.com/65e6416c3629e47229094a3e/65e6416c3629e47229094ac5_ecomlabs-logo-blue-p-500.png" alt="Ecomlabs Logo">
    </footer>
  </main>

  <div id="loading-overlay" aria-hidden="true">
    <div class="loader">
      <div class="block"></div><div class="block"></div><div class="block"></div><div class="block"></div><div class="block"></div>
    </div>
    <p class="loading-text">Analyzing N-grams…</p>
  </div>

  <script>
    const uploadForm = document.getElementById('upload-form');
    const loadingOverlay = document.getElementById('loading-overlay');
    const fileUpload = document.getElementById('file-upload');
    const fileNameDisplay = document.getElementById('file-name');
    const toast = document.getElementById('toast');
    const toastClose = document.getElementById('toast-close');
    const errorBox = document.getElementById('error');

    fileUpload.addEventListener('change', () => {
      fileNameDisplay.textContent = fileUpload.files.length ? fileUpload.files[0].name : 'No file selected';
    });

    toastClose.addEventListener('click', () => {
      toast.classList.remove('show');
    });

    function showLoader(show) {
      loadingOverlay.style.display = show ? 'flex' : 'none';
      loadingOverlay.setAttribute('aria-hidden', show ? 'false' : 'true');
    }

    function showError(msg) {
      if (!msg) { errorBox.hidden = true; errorBox.textContent=''; return; }
      errorBox.textContent = msg;
      errorBox.hidden = false;
      toast.classList.remove('show');
    }

    function showSuccess() {
      showError('');
      toast.classList.add('show');
      setTimeout(() => toast.classList.remove('show'), 5000);
    }

    // Submit using fetch + blob to allow success toast and error handling
    uploadForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (!fileUpload.files.length) return;

      showError('');
      showLoader(true);

      try {
        const fd = new FormData();
        fd.append('file', fileUpload.files[0]);

        const res = await fetch('/process', { method: 'POST', body: fd });
        if (!res.ok) {
          let msg = 'Server error while generating the workbook.';
          try {
            const data = await res.json();
            if (data && data.detail) msg = data.detail;
          } catch (_) {}
          throw new Error(msg);
        }

        const blob = await res.blob();
        let filename = 'ngrams.xlsx';
        const cd = res.headers.get('Content-Disposition') || '';
        const m = cd.match(/filename="?([^"]+)"?/i);
        if (m && m[1]) filename = m[1];

        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url; a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);

        showSuccess();
      } catch (err) {
        showError(err.message || String(err));
      } finally {
        showLoader(false);
      }
    });
  </script>
</body>
</html>
    """

@app.post("/process")
async def process(file: UploadFile = File(...)):
    content = await file.read()
    try:
        df = read_backview(file.filename, content)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Parse error: {e}")

    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="xlsxwriter") as writer:
        book = writer.book

        # Header/title formats
        header_fmt = book.add_format({"bg_color":"#FFCC99","bold":False,"border":1})  # table headers
        grey_fmt   = book.add_format({"bg_color":"#F2F2F2","bold":True,"border":1})   # NE/NP & Comments headers
        title_fmt  = book.add_format({"bold":True,"underline":True,"bottom":2,"bottom_color":"#0077CC"})

        def write_pretty_table(ws, start_col, title, dfx):
            # Title
            ws.write(0, start_col, title, title_fmt)
            # Headers
            cols = list(dfx.columns)
            for j, col in enumerate(cols):
                fmt = grey_fmt if col in ("NE/NP","Comments") else header_fmt
                ws.write(1, start_col + j, col, fmt)
            # Body
            for i, row in enumerate(dfx.itertuples(index=False), start=2):
                for j, val in enumerate(row):
                    ws.write(i, start_col + j, val)
            # Next block start (with one empty spacer column)
            return start_col + len(cols) + 1

        used_lower = set()

        for camp, sub in df.groupby("Campaign Name"):
            cname = str(camp)
            # Skip Exact & Display per your rule
            if any(x in cname for x in ["Ex.", "SDI", "SDV"]):
                continue

            sheet_name = make_unique_sheet_name(cname, used_lower)
            ws = book.add_worksheet(sheet_name)
            writer.sheets[sheet_name] = ws

            # Build tables in order: Monogram → Bigram → Trigram → Search Term
            mono = build_ngram(sub, 1)
            bi   = build_ngram(sub, 2)
            tri  = build_ngram(sub, 3)
            raw  = sub.rename(columns={"Query":"Search Term"})[
                ["Search Term","Impression","Click","Spend","Order 14d","Sales 14d","Campaign Name"]
            ]

            col = 0
            col = write_pretty_table(ws, col, "Monogram", mono)
            col = write_pretty_table(ws, col, "Bigram", bi)
            col = write_pretty_table(ws, col, "Trigram", tri)
            col = write_pretty_table(ws, col, "Search Term", raw)

            ws.set_zoom(110)  # no freeze panes (users can set their own)

    out.seek(0)
    dl_name = re.sub(r"\.(xlsx|xls|csv|txt)$","", file.filename, flags=re.I) + "_ngrams.xlsx"
    return StreamingResponse(
        out,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={dl_name}"}
    )
