# AGENTS.md — Ngram Dev Context

This repository powers the **Ecomlabs N-Gram Processor**.

## Overview
- **Frontend:** Static HTML + `static/js/auth.js` for Supabase Auth (Google Workspace restricted).
- **Backend:** `app/main.py` (FastAPI) deployed on Render.
- **Auth:** Supabase Google OAuth (project `iqkmygvncovwdxagewal`). `/process` enforces Supabase JWT verification with `HTTPBearer`.
- **Primary Goal:** Process Amazon Search Term reports into campaign-level n-gram Excel workbooks with per-campaign Summary tabs.
- **Usage telemetry:** Optional Supabase service-role writes to the `usage_events` table when `ENABLE_USAGE_LOGGING=1`.

## Branches
- `main`: Production
- `test`: Dev/test environment

## Coding Conventions
- Use Supabase v2 SDK for authentication.
- Use PKCE flow for Google OAuth.
- Use `console.debug` for auth events.
- Avoid framework dependencies — vanilla JS + FastAPI only.

## Documentation reminders
- Keep README instructions aligned with `APP_VERSION`, allowed origins, and Supabase configuration in `app/main.py`, `static/js/auth.js`, and the `/profiles` assets (`static/profiles.html`, `static/profiles.js`).
- Call out required environment variables:
  - `SUPABASE_JWT_SECRET` (required for auth)
  - `SUPABASE_URL` and `SUPABASE_ANON_KEY` (required for the upload UI and client profile manager)
  - `ALLOWED_ORIGINS` (optional override of defaults)
  - `ENABLE_USAGE_LOGGING` (opt-in flag)
  - `SUPABASE_SERVICE_ROLE` (required only when logging is enabled)
- Document the Supabase `client_profiles` table schema and permissions expectations when touching README/Docs.
- Highlight the `brand_variations` chips added to the client profile manager and ensure the Supabase schema includes the matching `text[]` column when updating docs.
- When describing workbook output, mention that the Search Term sheet now includes an `LLM` column styled with the navy tag header.
