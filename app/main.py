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
    # ROAS intentionally omitted
    g["NE/NP"] = ""
    g["Comments"] = ""
    return g[cols].sort_values(["Sales 14d","Click"], ascending=[False, False]).reset_index(drop=True)

def read_backview(file_name: str, buf: bytes) -> pd.DataFrame:
    # BackView: rows 1–8 are metadata; real header is row 9 (0-index -> header=8)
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
    df = df[df["Query"].str.strip().str.lower().str.match(ASIN_RE) == False]

    return df[needed]

def make_unique_sheet_name(name: str, used_lower: set) -> str:
    """
    Sanitize, truncate to 31 chars, and ensure uniqueness (case-insensitive).
    Append ' (2)', ' (3)', ... if needed, staying within 31 chars.
    """
    # Replace invalid Excel chars: : \ / ? * [ ]
    name = re.sub(r'[:\\\/\?\*\[\]]', ' ', str(name))
    # Trim whitespace and collapse spaces/pipes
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
    <h2>Ecomlabs N-Gram Processor</h2>
    <p>Upload a BackView Search Term export to receive an Excel with per-campaign Monogram / Bigram / Trigram tables.</p>
    <form action="/process" method="post" enctype="multipart/form-data">
      <input type="file" name="file" accept=".xlsx,.xls,.csv,.txt" required />
      <button type="submit">Generate</button>
    </form>
    <p style="font-size:12px;color:#666">Note: Exact match (Ex.) and Display (SDI/SDV) campaigns are skipped. ASIN-only queries removed.</p>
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

        # Formats
        header_fmt = book.add_format({"bg_color":"#FFCC99","bold":False,"border":1})  # orange headers
        grey_fmt   = book.add_format({"bg_color":"#F2F2F2","bold":True,"border":1})   # NE/NP & Comments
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

            ws.set_zoom(110)  # no freeze panes per your request

    out.seek(0)
    dl_name = re.sub(r"\.(xlsx|xls|csv|txt)$","", file.filename, flags=re.I) + "_ngrams.xlsx"
    return StreamingResponse(
        out,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={dl_name}"}
    )
