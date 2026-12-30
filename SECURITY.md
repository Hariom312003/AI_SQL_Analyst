# Security Policy

## Supported Versions

Only the latest release version of `AI_SQL_Analyst` is actively supported with security patches.

| Version | Supported          |
| ------- | ------------------ |
| 1.0.x   | :white_check_mark: |
| < 1.0.0 | :x:                |

## Scope

The single-user app (`app.py`, `backend/api`) has no authentication and must not hold private data.
The rest of this section is about the multi-tenant platform (`backend/saas`).

## Platform controls

| Area | Control |
| --- | --- |
| Passwords | Argon2id; 10 characters minimum; the same work is done for unknown emails |
| Password reset | Single-use link, 30 minutes, only its hash stored; built from `PUBLIC_URL`, never from request headers; ends all sessions |
| Sessions | 15-minute access token held in memory; single-use refresh token in an httpOnly, SameSite=Strict cookie; reuse revokes the chain |
| Authorisation | Membership and role are read from the database on every request; another organisation's ids return 404 |
| Tenant data | One schema and one login role per organisation; questions run on a connection logged in as that role |
| Generated SQL | Parsed; single read-only statement; known tables and columns; function allow-list; no schema names or recursion; read-only transaction, timeout and row limit |
| Cache | Keys contain the organisation id and data versions |
| Uploads | Size, row and column limits; the raw file is deleted after processing |
| Exports | Cells that a spreadsheet would read as formulas are escaped |
| Abuse | Per-address limits on sign-in and registration, per-user limits elsewhere |
| Production | Refuses to start with a default secret, insecure cookie, fake model or wildcard CORS |

Tests for these are in `tests/saas/test_security.py`.

## Known limitations

- Email addresses are not verified, and there is no multi-factor sign-in.
- Reloading the page at the exact moment a session is being renewed can sign you out, because each refresh
  token works once.
- Rate limiting lets requests through if Redis is down.
- An upload's body is received (up to the size limit) before the sign-in check runs.
- A database role can see the *names* of other roles through PostgreSQL's catalogue if the validator were bypassed, not their data.
- Tenant role passwords are derived from `SECRET_KEY`; after changing it, restart and run `python -m backend.saas.admin reprovision`.
- Control-plane tables are separated by application code, not row-level security.
- Question text and result rows are stored, and are sent to the configured model provider (column samples too). Use Ollama to keep data on your own servers.
- TLS is not terminated by the Compose stack; put it behind HTTPS.
- `pip-audit` on 30 Dec 2026 reported advisories in the transitive packages `orjson` and `pillow` with no fixed version listed.
- No external penetration test or independent review has been done.

## Reporting a Vulnerability

We take security seriously. If you discover any security vulnerability in this project (such as SQL injection risks or credential exposure), please do NOT report it via public Git issues.

Instead, please report it privately by emailing:
**`hariom312003@gmail.com`**

Please include:
- A description of the vulnerability.
- Steps to reproduce or a proof of concept.
- Potential impact.

We will acknowledge receipt of your report within 48 hours and work with you to patch the issue before making it public.
