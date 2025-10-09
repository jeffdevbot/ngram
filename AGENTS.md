# AGENTS.md — Ngram Dev Context

This repository powers the **Ecomlabs N-Gram Processor**.

## Overview
- **Frontend:** Static HTML + `auth.js` for Supabase Auth.
- **Backend:** `main.py` (FastAPI) deployed on Render.
- **Auth:** Supabase Google OAuth (restricted to ecomlabs.ca Workspace).
- **Primary Goal:** Process Amazon Search Term reports into campaign-level n-gram Excel workbooks.

## Branches
- `main`: Production
- `test`: Dev/test environment

## Coding Conventions
- Use Supabase v2 SDK for authentication.
- Use PKCE flow for Google OAuth.
- Use `console.debug` for auth events.
- Avoid framework dependencies — vanilla JS + FastAPI only.
