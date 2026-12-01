# Security model

| Control | Implementation |
|---|---|
| Passwords | Argon2id (`argon2-cffi`), minimum 12 characters, rehash on parameter upgrade, constant-time path for unknown users |
| 2FA | TOTP (RFC 6238, Google Authenticator-compatible), ±1 step tolerance, replay protection (each 30 s step usable once) |
| Sessions | HS256 JWT in an `httpOnly`, `Secure`, `SameSite=strict` cookie; 60-minute lifetime |
| Brute force | Lockout after 5 failures for 15 min; login rate-limited per IP; global API rate limit |
| Step-up auth | Fresh TOTP code required to release the kill switch, clear halts, change mode, change limits, add or delete credentials |
| Roles | `admin` (control) and `viewer` (read-only) |
| Secrets at rest | Exchange API keys and TOTP seeds encrypted with Fernet (`LL_MASTER_KEYS`); `rotate-secrets` CLI for key rotation |
| Secret exposure | Secrets only come from env vars; never returned by the API (4-char hint only), never logged, never sent to the frontend or any model |
| Audit | Logins, failures, kill switch, halts, mode, limit changes (with previous values), credential changes, scanner runs |
| Network | Caddy TLS + HSTS + CSP; `/metrics` blocked publicly; Grafana bound to localhost; optional API IP allowlist |
| Exchange keys | Use read-only keys for monitoring; trade keys must have **withdrawals disabled** and be IP-restricted at the exchange |
| Dependencies | Pinned versions; run `pip-audit -r backend/requirements.txt` and `npm audit` in CI |
| Untrusted text | News and social text (Phase 3+) is treated as data. It never reaches tools, secrets or risk controls |

## Operational checklist
- `.env` is `chmod 600` and never committed. Keep an offline copy of `LL_MASTER_KEYS`.
- Rotate: add the new key first (`NEW,OLD`), restart, run `python -m app.cli rotate-secrets`, then remove `OLD`.
- SSH keys only; firewall allows 22 (restricted), 80 and 443.
- Encrypt and copy backups off the host. Test a restore at least monthly.
