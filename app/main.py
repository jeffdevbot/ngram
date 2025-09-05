from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import StreamingResponse, HTMLResponse
from starlette.middleware.cors import CORSMiddleware
import pandas as pd
import numpy as np
import io, re

app = FastAPI(title="Ecomlabs N-Gram Processor")

# CORS (tighten later if you lock to your domain)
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

    cols = ["N-gram","Impression","Click","Spend","Order 14d","Sales 14d",
            "CTR","CVR","CPC","ACOS","NE/NP","Comments"]
    if not rows:
        return pd.DataFrame(columns=cols)

    g = pd.DataFrame(rows, columns=cols[:6]).groupby("N-gram", as_index=False).sum(numeric_only=True)
    g["CTR"]  = (g["Click"]/g["Impression"]).replace([np.inf, -np.inf], 0).fillna(0)
    g["CVR"]  = (g["Order 14d"]/g["Click"]).replace([np.inf, -np.inf], 0).fillna(0)
    g["CPC"]  = (g["Spend"]/g["Click"]).replace([np.inf, -np.inf], 0).fillna(0)
    g["ACOS"] = (g["Spend"]/g["Sales 14d"]).replace([np.inf, -np.inf], 0).fillna(0)
    g["NE/NP"] = ""
    g["Comments"] = ""
    return g[cols].sort_values(["Sales 14d", "Click"], ascending=[False, False]).reset_index(drop=True)

def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    mapping = {}
    for c in df.columns:
        cl = str(c).strip().lower()
        if cl in ["query","customer search term","search term"]:
            mapping[c] = "Query"
        elif cl in ["impression","impressions"]:
            mapping[c] = "Impression"
        elif cl in ["click","clicks"]:
            mapping[c] = "Click"
        elif "spend" in cl:
            mapping[c] = "Spend"
        elif cl in ["order 14d","orders 14d","14 day total orders (#)","14 day total orders"]:
            mapping[c] = "Order 14d"
        elif cl in ["sales 14d","14 day total sales","14 day total sales (cad)","14 day total sales (usd)"]:
            mapping[c] = "Sales 14d"
        elif cl in ["campaign name","campaign","campaignname"]:
            mapping[c] = "Campaign Name"
    return df.rename(columns=mapping)

def read_backview(file_name: str, buf: bytes) -> pd.DataFrame:
    # For BackView Excel: metadata rows 1–8; real header row is row 9 (0-index header=8)
    if file_name.lower().endswith((".xlsx", ".xls")):
        df = pd.read_excel(io.BytesIO(buf), sheet_name=0, header=8)
    else:
        df = pd.read_csv(io.BytesIO(buf))

    df = normalize_columns(df)

    needed = ["Query","Impression","Click","Spend","Order 14d","Sales 14d","Campaign Name"]
    missing = [c for c in needed if c not in df.columns]
    if missing:
        seen = [str(x) for x in df.columns.tolist()]
        raise ValueError(f"Missing columns: {missing}. Saw columns: {seen[:12]}")

    # types & ASIN-only filter
    for c in ["Impression","Click","Spend","Order 14d","Sales 14d"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
    df["Query"] = df["Query"].astype(str)
    df = df[~df["Query"].str.strip().str.lower().str.match(ASIN_RE)]

    return df[needed]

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

        # ---- helpers for pretty tables ----
        def write_pretty_table(ws, start_col: int, title: str, df_table: pd.DataFrame) -> int:
            """
            Write a titled, styled table starting at start_col.
            Returns next starting column AFTER leaving one blank spacer column.
            """
            wb = writer.book

            # formats
            fmt_title = wb.add_format({"bold": True, "underline": True, "font_size": 12})
            fmt_header = wb.add_format({"bold": True, "bg_color": "#E6E6E6"})
            fmt_last2_header = wb.add_format({"bold": True, "bg_color": "#D9D9D9"})
            fmt_money = wb.add_format({"num_format": "$#,##0.00"})
            fmt_int = wb.add_format({"num_format": "0"})
            fmt_pct = wb.add_format({"num_format": "0.00%"})
            fmt_text = wb.add_format({"num_format": "@"})

            # title
            ws.write(0, start_col, title, fmt_title)

            # write data
            df_table.to_excel(writer, sheet_name=ws.get_name(), index=False,
                              startrow=1, startcol=start_col)

            # set widths & formats
            cols = df_table.columns.tolist()
            ws.set_column(start_col, start_col, 26)  # first col (N-gram / Search Term)
            for j, colname in enumerate(cols, start=start_col):
                cn = colname.lower()
                if cn in ("impression", "click", "order 14d"):
                    ws.set_column(j, j, 11, fmt_int)
                elif cn in ("spend", "sales 14d", "cpc"):
                    ws.set_column(j, j, 12, fmt_money if cn in ("spend","sales 14d") else fmt_money)
                elif cn in ("ctr", "cvr", "acos"):
                    ws.set_column(j, j, 10, fmt_pct)
                elif cn == "ne/np":
                    ws.set_column(j, j, 8, fmt_text)
                elif cn == "comments":
                    ws.set_column(j, j, 24)
                else:
                    ws.set_column(j, j, 26 if j == start_col else 12)

            # style headers
            header_row = 1
            for j, colname in enumerate(cols, start=start_col):
                is_last_two = (j >= start_col + len(cols) - 2)
                ws.write(header_row, j, colname, fmt_last2_header if is_last_two else fmt_header)

            # freeze panes & autofilter
            ws.freeze_panes(2, start_col)
            last_col = start_col + len(cols) - 1
            ws.autofilter(header_row, start_col, header_row, last_col)

            # next start col with one blank spacer
            return last_col + 2

        # ---- main loop per campaign ----
        for camp, sub in df.groupby("Campaign Name"):
            cname = str(camp)
            if any(x in cname for x in ["Ex.", "SDI", "SDV"]):
                continue

            sheet_name = cname[:31] or "Campaign"

            # build grams
            mono = build_ngram(sub, 1)
            bi   = build_ngram(sub, 2)
            tri  = build_ngram(sub, 3)

            # create sheet object
            # (workaround: write empty frame to create sheet, then style)
            pd.DataFrame().to_excel(writer, sheet_name=sheet_name, index=False)
            ws = writer.sheets[sheet_name]

            # order: Monogram → Bigram → Trigram → Search Term
            start = 0
            start = write_pretty_table(ws, start, "Monogram", mono)
            start = write_pretty_table(ws, start, "Bigram", bi)
            start = write_pretty_table(ws, start, "Trigram", tri)

            raw = sub.rename(columns={"Query": "Search Term"})[
                ["Search Term", "Impression", "Click", "Spend", "Order 14d", "Sales 14d", "Campaign Name"]
            ]
            start = write_pretty_table(ws, start, "Search Term", raw)

            ws.set_zoom(110)

    out.seek(0)
    dl_name = re.sub(r"\.(xlsx|xls|csv|txt)$", "", file.filename, flags=re.I) + "_ngrams.xlsx"
    return StreamingResponse(
        out,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={dl_name}"}
    )
