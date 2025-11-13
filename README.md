# Ecomlabs N-Gram Processor

A FastAPI application with a static Supabase-authenticated frontend that turns Amazon BackView Search Term Reports into richly formatted Excel workbooks. Authenticated users upload a report, the backend streams the file, verifies the Supabase JWT, runs n-gram analysis per campaign, and responds with a generated workbook.

## High-level architecture
- **Frontend (`GET /`)** – Static HTML + `static/js/auth.js`. The Supabase JS v2.45.4 UMD bundle handles Google OAuth (restricted to the `ecomlabs.ca` Workspace) and exposes `window.authorizedUpload()` to attach the Supabase access token to the upload form.
- **Authentication** – Supabase issues access tokens. The backend enforces verification with the Supabase JWT secret, expected issuer `https://iqkmygvncovwdxagewal.supabase.co/auth/v1`, and audience `authenticated`.
- **Backend (`POST /process`)** – FastAPI receives the uploaded report, enforces a 40 MiB size cap, parses the BackView Search Term Report header (row 9), cleans numeric columns, filters out ineligible campaigns, builds 1/2/3-gram tables, and renders an Excel workbook with campaign tabs plus a Summary tab.
- **Telemetry (optional)** – When `ENABLE_USAGE_LOGGING=1` and Supabase service credentials are provided, successful runs are inserted into the `usage_events` table through Supabase Python client calls.

### Request lifecycle
1. **Supabase sign-in** – The user signs in with Google. `auth.js` stores the session, toggles UI state, and dispatches `auth-state-change` events so the form enables uploads only when authenticated.
2. **Upload submission** – `authorizedUpload()` performs a `fetch` with the Supabase access token in the `Authorization: Bearer <JWT>` header. A 180 s timeout protects long uploads.
3. **JWT verification** – The backend depends on `SUPABASE_JWT_SECRET`. Requests fail with `RuntimeError("SUPABASE_JWT_SECRET not set")` if it is missing and return `401` on invalid tokens.
4. **Streaming ingest & guardrails** – Files are written to a temporary path in 2 MiB chunks. Anything above 40 MiB is rejected with `413 File too large` before parsing.
5. **Parsing & normalization** – The true header row is read at index 8 (row 9 in Excel). Column labels are normalized to `Query`, `Impression`, `Click`, `Spend`, `Order 14d`, `Sales 14d`, and `Campaign Name`. Currency/formatting characters are removed (supports `C$`, `CA$`, `$`, `€`, `£`, parentheses, commas, and spaces). Pure ASIN queries are dropped.
6. **Campaign filtering** – Campaigns containing `Ex.`, `SDI`, or `SDV` are skipped. Category values are derived from the campaign name prefix (left of the first `|`). Notes track truncated sheet names or empty tables.
7. **N-gram generation** – Tokenized queries produce Monogram, Bigram, and Trigram tables. CTR, CVR, CPC, and ACOS guard against divide-by-zero and default to 0.
8. **Workbook rendering** – Each campaign gets a worksheet with Monogram, Bigram, Trigram, and Search Term tables laid out horizontally. Tabs inherit deterministic colors based on category, a backlink to the Summary tab, and blank **NE/NP**/**Comments** columns. The Summary tab lists per-campaign counts, colored categories, hyperlinks, generated timestamp, app version, and aggregated notes.
9. **Response** – The workbook is streamed back with a UTF-8 filename derived from the campaign/category metadata.

## Environment variables
| Name | Required | Description |
| --- | --- | --- |
| `SUPABASE_JWT_SECRET` | ✅ | JWT secret from **Supabase → Settings → API → JWT Secret**. Required for `/process` to accept requests. |
| `ALLOWED_ORIGINS` | Optional | Comma-separated list overriding the defaults (`https://ngram.ecomlabs.ca`, `https://ngram-dev.onrender.com`, `https://ecomlabs-ngram.onrender.com`). |
| `ENABLE_USAGE_LOGGING` | Optional | Set to `1` to log usage events to Supabase. Requires `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE`. |
| `SUPABASE_URL` | Conditional | Supabase service URL for telemetry inserts when usage logging is enabled. |
| `SUPABASE_SERVICE_ROLE` | Conditional | Service-role key for telemetry inserts when usage logging is enabled. |

`/healthz` reports `{"ok": true, "version": "2025-10-05-summary-grouping"}`. Keep the version string in sync with `APP_VERSION` in `app/main.py` when deploying.

## API surface
- `GET /` – Static upload UI guarded by Supabase authentication.
- `HEAD /` – Lightweight status for uptime checks.
- `GET /healthz` – Returns service status and `APP_VERSION`.
- `POST /process` – Protected upload endpoint. Accepts `multipart/form-data` with field `file` (`.xlsx`, `.xls`, or `.csv`) and returns the generated Excel workbook (`application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`).

Example upload (replace `$TOKEN` with a Supabase access token):
```bash
token="$TOKEN"
curl -X POST \
  -H "Authorization: Bearer ${token}" \
  -F "file=@/path/to/search-term-report.xlsx" \
  https://your-service.onrender.com/process \
  --output ngram-report.xlsx
```

## Workbook details
- **Summary tab** – Hyperlinked campaign names, colored categories, counts for Search Terms/Monograms/Bigrams/Trigrams, generated timestamp, app version, and aggregated notes (empty tables, truncated sheet names, uncategorized campaigns, etc.).
- **Campaign tabs** – Campaign header, backlink to Summary, deterministic tab color by category, and four adjacent tables (Monogram, Bigram, Trigram, Search Term). Each table includes impressions, clicks, spend, orders, sales, CTR, CVR, CPC, ACOS, and empty **NE/NP**/**Comments** columns ready for analyst workflows.
- **Filters** – Drops ASIN-only queries, excludes `Ex.` (exact match) and Sponsored Display (`SDI`, `SDV`) campaigns, and enforces the 40 MiB upload limit.
- **Numeric sanitizer** – Strips currency symbols, thousands separators, and parentheses-wrapped negatives before converting to floats.

## Local development
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```
Visit http://localhost:8000/ to load the UI. The page expects `window.SUPABASE_URL` and `window.SUPABASE_ANON_KEY` to be injected into the HTML template before authentication will work.

## Running tests
```bash
pytest
```

## Deployment (Render example)
1. Push the repository to GitHub.
2. Create a new **Python** Web Service in Render.
3. Set the start command:
   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port $PORT
   ```
4. Configure environment variables:
   - Required: `SUPABASE_JWT_SECRET`
   - Optional: `ALLOWED_ORIGINS`
   - Telemetry: `ENABLE_USAGE_LOGGING=1`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE`
5. Deploy and optionally wire up a custom domain. Ensure allowed origins cover any external UI host you serve the static page from.

## Troubleshooting
- **`Parse error` responses** – Verify the upload is an Amazon BackView Search Term Report with the untouched metadata rows so the header remains on row 9.
- **Missing columns** – Confirm the report contains the required columns. Labels are normalized for common variants but must map to Query, Impressions, Clicks, Spend, Orders, Sales, and Campaign Name.
- **Numbers look zeroed** – Inspect the source file for unsupported characters in numeric cells. The sanitizer removes most currency symbols and separators but leaves dot decimals intact.
- **Authentication issues** – Ensure the Supabase project values embedded in the HTML match the active project and that `SUPABASE_JWT_SECRET` is set in the backend environment.
- **Large uploads** – Files above 40 MiB are rejected. Trim the report or regenerate it from Amazon Advertising with a smaller date range.
