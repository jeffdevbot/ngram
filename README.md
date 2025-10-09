# Ecomlabs N-Gram Processor (Render)

Upload a BackView Search Term report (.xlsx/.xls/.csv) and get back an Excel with per-campaign **Monogram / Bigram / Trigram** tables.

- **ASIN-only queries removed**
- **Exact match** campaigns (contain `Ex.`) **skipped**
- **Display** campaigns (contain `SDI` or `SDV`) **skipped**
- KPIs: CTR, CVR, CPC, ACOS (ROAS removed)
- Additional **Search Term** table with **Monogram / Bigram / Trigram** lookup columns that drive the NE/NP formulas
- Extra editable columns at end of each table: **NE/NP**, **Comments** — NE/NP cells auto-populate from those lookup columns; update the lookup inputs to drive the formulas

## Deploy on Render (no Docker)
1. Push this repo to GitHub.
2. In Render → **New Web Service**.
   - Repository: this repo
   - Runtime: **Python**
   - Build Command: *(leave blank)*
   - Start Command:
     ```
     uvicorn app.main:app --host 0.0.0.0 --port $PORT
     ```
3. Click **Create Web Service**. You’ll get a URL like `https://your-service.onrender.com`.
4. Open the URL → upload page is at `/` with a drag-and-drop uploader, loading overlay, and toast confirmation (upload button also responds to Enter/Space); you can still POST directly to `/process` from any frontend.
5. (Optional) Add a custom domain, or protect with Render Access Controls.

## Local run
```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
