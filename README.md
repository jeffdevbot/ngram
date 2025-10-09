# Ecomlabs N-Gram Processor (FastAPI)

A FastAPI service that accepts BackView Search Term Reports, verifies Supabase-authenticated uploads, and produces Excel workbooks with n-gram analysis per campaign.

## Authentication
- Google OAuth is handled by Supabase (hosted project: `iqkmygvncovwdxagewal`).
- Only members of the `ecomlabs.ca` Google Workspace can sign in.
- The bundled UI (`GET /`) loads Supabase v2 UMD, exchanges the PKCE code for a session, and sends the access token in the `Authorization: Bearer <JWT>` header via `authorizedUpload()`.
- Backend validation depends on:
  - `SUPABASE_JWT_SECRET` – copy from **Supabase → Settings → API → JWT Secret**.
  - `SUPABASE_JWT_AUDIENCE` – defaults to `authenticated`.
  - `SUPABASE_ISS` – defaults to `https://iqkmygvncovwdxagewal.supabase.co/auth/v1`.

If the secret is missing, `/process` requests raise `RuntimeError("SUPABASE_JWT_SECRET not set")`.

## Input expectations
- Upload a **BackView Search Term Report** (`.xlsx`, `.xls`, or `.csv`).
- The report contains metadata rows; the app reads the **header at row 9** (1-indexed, FastAPI uses `header=8`).
- Required columns: `Customer Search Term`, `Impressions`, `Clicks`, `Spend`, `Order 14d`, `Sales 14d`, and `Campaign Name` (accepts common variations; casing/spacing is normalized).

## Output overview
For every eligible campaign, the generated workbook includes four side-by-side tables:
1. **Monogram** (single-token n-grams)
2. **Bigram** (two-token n-grams)
3. **Trigram** (three-token n-grams)
4. **Search Term** (original queries with editable NE/NP and Comments columns)

Each table contains impressions, clicks, spend, orders, sales, CTR, CVR, CPC, ACOS, and blank **NE/NP**/**Comments** columns with lookup placeholders for analyst workflows.
Each campaign appears on its own Excel sheet where the Monogram, Bigram, Trigram, and Search Term tables are laid out horizontally.

```
CTR = Clicks / Impressions
CVR = Orders / Clicks
CPC = Spend / Clicks
ACOS = Spend / Sales
```

ROAS has been intentionally removed.

## Filters applied automatically
- **ASIN-only removal:** queries that are exactly 10-character ASINs are dropped before n-gram generation.
- **Exact match skip:** campaigns whose names contain `Ex.` are not added to the workbook.
- **Sponsored Display skip:** campaigns containing `SDI` or `SDV` are skipped (Display campaigns).

## Numeric sanitizer
The numeric sanitizer strips currency symbols and formatting before converting to floats. It supports:
- **Currencies:** `C$`, `CA$`, `$`, `€`, `£`, and other alphabetic currency indicators.
- **Thousands separators:** commas and spaces are removed automatically.
- **Negative values in parentheses:** values like `(C$1,234.50)` become `-1234.50`.

## API reference
### `POST /process`
- **Description:** Accepts a BackView Search Term Report and returns an Excel workbook (`application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`).
- **Auth:** Requires `Authorization: Bearer <Supabase access token>` issued to an authenticated Supabase user.
- **Request:** `multipart/form-data` with a `file` field.
- **Response:** Streaming binary Excel file with campaign tabs.

Example request:
```bash
# Replace with an access token from Supabase (e.g., via `sb.auth.getSession()` in devtools)
TOKEN="<supabase-access-token>"

curl -X POST \
  -H "Authorization: Bearer ${TOKEN}" \
  -F "file=@/path/to/search-term-report.xlsx" \
  https://your-service.onrender.com/process \
  --output ngram-report.xlsx
```

### `GET /`
- **Description:** Returns the HTML upload interface with drag-and-drop support, Supabase configuration, and the `static/js/auth.js` helper that guards uploads behind Google sign-in.

### `GET /healthz`
- **Description:** Health check endpoint that returns service status and version.

Example command (local server):
```bash
curl -s http://localhost:8000/healthz | python -m json.tool
```

Example response:
```json
{
  "ok": true,
  "version": "2025-10-05-summary-grouping"
}
```

### CORS & versioning
- Allowed origins default to `https://ngram.ecomlabs.ca`, `https://ngram-dev.onrender.com`, and `https://ecomlabs-ngram.onrender.com`. Extend by setting `ALLOWED_ORIGINS` (comma-separated) in the environment.
- Current application version string: `2025-10-05-summary-grouping` (reported in `/healthz`).

## Deployment on Render (no Docker)
1. Push this repository to GitHub.
2. In Render, choose **New Web Service**.
   - Runtime: **Python**
   - Build Command: *(leave blank)*
   - Start Command:
     ```bash
     uvicorn app.main:app --host 0.0.0.0 --port $PORT
     ```
3. Deploy.
   - Upload UI: `/`
   - API endpoints: `/process`, `/healthz`
4. Add `SUPABASE_JWT_SECRET` (required) and optional `ALLOWED_ORIGINS` environment variables in Render.
5. Optionally configure a custom domain or Render Access Controls.

## Local development
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

## Troubleshooting
- **Header errors:** Confirm the report is a BackView Search Term Report export and that the true header row is present at row 9. Extra rows above the header must remain for the parser to align correctly.
- **Parse errors about missing columns:** Ensure the uploaded file contains the required columns (campaign name, impressions, clicks, spend, orders, sales, and query/search term). Column labels can vary, but they must map to those fields.
- **Currency/number issues:** If you see zeros where data is expected, check that numeric cells contain dot-decimal values; the sanitizer strips unsupported characters but leaves decimals intact.

## Running the web UI elsewhere
To serve the static upload UI from another host, enable cross-origin requests from that host by extending the `ALLOWED_ORIGINS` list via environment variable and ensure the Supabase project URL/key snippet is available to the page.

## Auth helper (`static/js/auth.js`)
- Uses Supabase JS v2.45.4 UMD bundle and the PKCE OAuth flow.
- Dispatches a custom `auth-state-change` event so the upload form can react to sign-in status.
- Persists the current session, handles global and local sign-out, and exposes `window.authorizedUpload()` that attaches the Supabase access token to form submissions.

