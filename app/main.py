from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import StreamingResponse, HTMLResponse
from starlette.middleware.cors import CORSMiddleware
import pandas as pd
import numpy as np
import io, re

app = FastAPI(title="Ecomlabs N-Gram Processor")

# CORS: restrict origins later to your domain if you add a frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["POST", "GET", "OPTIONS"],
    allow_headers=["*"],
)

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
    g = (pd.DataFrame(rows, columns=cols[:6]).groupby("N-gram", as_index=False).sum(numeric_only=True))
    g["CTR"]  = (g["Click"]/g["Impression"]).replace([np.inf,-np.inf],0).fillna(0)
    g["CVR"]  = (g["Order 14d"]/g["Click"]).replace([np.inf,-np.inf],0).fillna(0)
    g["CPC"]  = (g["Spend"]/g["Click"]).replace([np.inf,-np.inf],0).fillna(0)
    g["ACOS"] = (g["Spend"]/g["Sales 14d"]).replace([np.inf,-np.inf],0).fillna(0)
    # ROAS intentionally removed
    g["NE/NP"] = ""
    g["Comments"] = ""
    return g[cols].sort_values(["Sales 14d","Click"], ascending=[False, False]).reset_index(drop=True)

def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    mapping = {}
    for c in df.columns:
        cl = str(c).strip().lower()
        if cl in ["query","customer search term"]:
            mapping[c] = "Query"
        elif cl in ["impression","impressions"]:
            mapping[c] = "Impression"
        elif cl in ["click","clicks"]:
            mapping[c] = "Click"
        elif "spend" in cl:
            mapping[c] = "Spend"
        elif cl in ["order 14d","14 day total orders (#)","orders 14d"]:
            mapping[c] = "Order 14d"
        elif cl in ["sales 14d","14 day total sales (cad)","14 day total sales (usd)"]:
            mapping[c] = "Sales 14d"
        elif cl in ["campaign name","campaign"]:
            mapping[c] = "Campaign Name"
    df = df.rename(columns=mapping)
    return df

def read_backview(file_name: str, buf: bytes) -> pd.DataFrame:
    import io, pandas as pd, re

    # 1) Always read row 9 as the header (0-index -> header=8)
    if file_name.lower().endswith((".xlsx", ".xls")):
        df = pd.read_excel(io.BytesIO(buf), sheet_name=0, header=8)
    else:
        # CSV/TSV fallback (no metadata lines expected, but safe)
        df = pd.read_csv(io.BytesIO(buf))

    # 2) Normalize column names: trim, lower, squash spaces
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
        elif cl in {
            "order 14d","orders 14d","14 day total orders (#)","14 day total orders (#)",
            "14 day total orders", "total orders 14d"
        }:
            colmap[c] = "Order 14d"
        elif cl in {
            "sales 14d","14 day total sales","14 day total sales (cad)","14 day total sales (usd)",
            "14 day total sales (cad)", "14 day total sales (usd)"
        }:
            colmap[c] = "Sales 14d"
        elif cl in {"campaign name","campaign","campaignname"}:
            colmap[c] = "Campaign Name"

    df = df.rename(columns=colmap)

    needed = ["Query","Impression","Click","Spend","Order 14d","Sales 14d","Campaign Name"]
    missing = [c for c in needed if c not in df.columns]

    if missing:
        # Helpful debug: show what columns we DID see (first few) to spot mismatches
        seen = [str(x) for x in df.columns.tolist()]
        raise ValueError(f"Missing columns: {missing}. Saw columns: {seen[:12]}")

    # 3) Types and ASIN-only filter
    for c in ["Impression","Click","Spend","Order 14d","Sales 14d"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)

    df["Query"] = df["Query"].astype(str)
    ASIN_RE = re.compile(r"^[a-z0-9]{10}$", re.I)
    df = df[df["Query"].str.strip().str.lower().str.match(ASIN_RE) == False]

    return df[needed]

@app.get("/", response_class=HTMLResponse)
def home():
    return """
    <h2>Ecomlabs N-Gram Processor</h2>
    <p>POST a BackView Search Term export to <code>/process</code> to receive an Excel download.</p>
    <form action="/process" method="post" enctype="multipart/form-data">
      <input type="file" name="file" accept=".xlsx,.xls,.csv,.txt" required />
      <button type="submit">Generate</button>
    </form>
    """

@app.post("/process")
async def process(file: UploadFile = File(...)):
    # Parse
    content = await file.read()
    try:
        df = read_backview(file.filename, content)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Parse error: {e}")

    # Build workbook in-memory: sheet per campaign, Mono/Bi/Tri side-by-side
    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="xlsxwriter") as writer:
        # Group by Campaign, skipping Exact match (Ex.) and Display (SDI/SDV)
        def col_to_idx(col: str) -> int:
            n = 0
            for ch in col:
                n = n*26 + (ord(ch.upper())-64)
            return n-1

        for camp, sub in df.groupby("Campaign Name"):
            cname = str(camp)
            if any(x in cname for x in ["Ex.", "SDI", "SDV"]):
                continue

            sheet_name = (cname[:31] or "Campaign")
            # Raw data on the left for reference
            sub.to_excel(writer, sheet_name=sheet_name, index=False, startrow=0, startcol=0)
            ws = writer.sheets[sheet_name]

            # Build grams
            mono, bi, tri = build_ngram(sub,1), build_ngram(sub,2), build_ngram(sub,3)

            # Place side-by-side
            starts = {"Monogram": ("J", mono), "Bigram": ("V", bi), "Trigram": ("AH", tri)}
            for title, (col, dfx) in starts.items():
                c = col_to_idx(col)
                ws.write(0, c, title)
                dfx.to_excel(writer, sheet_name=sheet_name, index=False, startrow=1, startcol=c)

    out.seek(0)
    dl_name = re.sub(r"\.(xlsx|xls|csv|txt)$","", file.filename, flags=re.I) + "_ngrams.xlsx"
    return StreamingResponse(out, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f"attachment; filename={dl_name}"})
