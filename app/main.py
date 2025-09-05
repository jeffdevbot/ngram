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

# Health check for Render uptime pings
@app.get("/healthz")
def healthz():
    return {"ok": True}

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
        # empty but with columns (so headers render)
        return pd.DataFrame(columns=cols)

    g = pd.DataFrame(rows, columns=cols[:6]).groupby("N-gram", as_index=False).sum(numeric_only=True)

    # KPIs
    g["CTR"]  = (g["Click"] / g["Impression"]).replace([np.inf, -np.inf], 0).fillna(0)          # as fraction (e.g., 0.1234)
    g["CVR"]  = (g["Order 14d"] / g["Click"]).replace([np.inf, -np.inf], 0).fillna(0)          # as fraction
    g["CPC"]  = (g["Spend"] / g["Click"]).replace([np.inf, -np.inf], 0).fillna(0)              # as number
    g["ACOS"] = (g["Spend"] / g["Sales 14d"]).replace([np.inf, -np.inf], 0).fillna(0)          # as fraction

    # Final columns + empty note fields
    g["NE/NP"] = ""
    g["Comments"] = ""

    g = g[cols].sort_values(["Sales 14d", "Click"], ascending=[False, False]).reset_index(drop=True)
    return g

def read_backview(file_name: str, buf: bytes) -> pd.DataFrame:
    # Most BackView exports: the real header row is row 9 (0-index => header=8)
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

    # Coerce numerics
    for c in ["Impression","Click","Spend","Order 14d","Sales 14d"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)

    # Remove ASIN-only queries
    df["Query"] = df["Query"].astype(str)
    df = df[df["Query"].str.strip().str.lower().str.match(ASIN_RE) == False]

    return df[needed]

def make_unique_sheet_name(name: str, used_lower: set) -> str:
    """Sanitize, trim to 31 chars, and ensure uniqueness (case-insensitive)."""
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
        <div class="file-input-wrapper">
          <label for="file-upload" class="file-upload-label">Choose File</label>
          <span id="file-name">No file selected</span>
          <input type="file" id="file-upload" name="file" accept=".xlsx, .xls, .csv" required hidden>
        </div>
        <button type="submit" class="btn-primary">Generate Report</button>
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
    const toast = document.getElementById('toast');

    fileUpload.addEventListener('change', () => {
      fileNameDisplay.textContent = fileUpload.files.length ? fileUpload.files[0].name : 'No file selected';
    });

    let submitted = false;
    uploadForm.addEventListener('submit', () => {
      if (fileUpload.files.length > 0) {
        submitted = true;
        mainContent.style.display = 'none';
        loadingOverlay.style.display = 'flex';
      }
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
  </script>
</body>
</html>
    """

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
        two_dec_fmt  = book.add_format({"num_format":"0.00"})  # for CPC (truncate/round to 2 dp)

        def write_pretty_table(ws, start_col: int, title: str, dfx: pd.DataFrame) -> int:
            """
            Writes a titled table. Leaves one empty spacer row between title and headers,
            and one empty spacer column before the next block.
            Layout:
            row 0  -> title
            row 1  -> blank spacer (NEW)
            row 2  -> headers
            row 3+ -> body
            """
            # Title
            ws.write(0, start_col, title, title_fmt)

            # Headers at row 2
            cols = list(dfx.columns)
            for j, col in enumerate(cols):
                fmt = grey_hdr_fmt if col in ("NE/NP","Comments") else header_fmt
                ws.write(2, start_col + j, col, fmt)

            # Body starts at row 3
            for i, row in enumerate(dfx.itertuples(index=False), start=3):
                for j, val in enumerate(row):
                    col_name = cols[j]
                    # Percent formats for CTR/CVR/ACOS; 2-decimal for CPC
                    if col_name in ("CTR","CVR","ACOS"):
                        ws.write_number(i, start_col + j, float(val or 0), pct_fmt)
                    elif col_name == "CPC":
                        ws.write_number(i, start_col + j, float(val or 0), two_dec_fmt)
                    else:
                        # Let xlsxwriter pick numeric/text automatically
                        ws.write(i, start_col + j, val)

            # Return next block start (include one empty spacer column)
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
            raw  = sub.rename(columns={"Query":"Search Term"})[
                ["Search Term","Impression","Click","Spend","Order 14d","Sales 14d","Campaign Name"]
            ]

            col = 0
            col = write_pretty_table(ws, col, "Monogram", mono)
            col = write_pretty_table(ws, col, "Bigram", bi)
            col = write_pretty_table(ws, col, "Trigram", tri)
            col = write_pretty_table(ws, col, "Search Term", raw)

            ws.set_zoom(110)  # optional comfort

    out.seek(0)
    dl_name = re.sub(r"\.(xlsx|xls|csv|txt)$","", file.filename, flags=re.I) + "_ngrams.xlsx"
    return StreamingResponse(
        out,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={dl_name}"}
    )
