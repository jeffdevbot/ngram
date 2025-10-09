# AGENTS.md — Ngram Dev Context

This repository powers the **Ecomlabs N-Gram Processor**.

## Overview
- **Frontend:** Static HTML + `static/js/auth.js` for Supabase Auth (Google Workspace restricted).
- **Backend:** `app/main.py` (FastAPI) deployed on Render.
- **Auth:** Supabase Google OAuth (project `iqkmygvncovwdxagewal`). `/process` enforces Supabase JWT verification with `HTTPBearer`.
- **Primary Goal:** Process Amazon Search Term reports into campaign-level n-gram Excel workbooks with per-campaign Summary tabs.

## Branches
- `main`: Production
- `test`: Dev/test environment

## Coding Conventions
- Use Supabase v2 SDK for authentication.
- Use PKCE flow for Google OAuth.
- Use `console.debug` for auth events.
- Avoid framework dependencies — vanilla JS + FastAPI only.

## Documentation reminders
- Keep README instructions aligned with `APP_VERSION`, allowed origins, and Supabase configuration in `app/main.py` and `static/js/auth.js`.
- Call out required environment variables (`SUPABASE_JWT_SECRET`, optional `ALLOWED_ORIGINS`).
