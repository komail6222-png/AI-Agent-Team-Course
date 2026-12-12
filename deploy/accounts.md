# Accounts and per-user projects

`AUTH_MODE=accounts` turns the workspace into a signed-in, multi-user site. Use it for any workspace reachable
by someone other than its owner, including the course pilot behind Netlify. The default `AUTH_MODE=none` keeps
the single-user loopback workspace unchanged.

## What it enforces

- **Sign-in before anything.** Without a valid session, `/` redirects to `/login` and every API returns 401.
  Only the sign-in page, its static files and `/api/auth/*` are public. API documentation is disabled.
- **Private projects.** Each account has a random owner key. Projects, runs, files, ZIP downloads, archive and
  delete actions, provider usage and preview sessions are scoped to it. Another account receives 404.
- **Passwords.** scrypt with a per-password salt (standard library). 10–128 characters, not containing the
  username. Plain passwords are never stored or logged.
- **Sessions.** Random 256-bit token in an `HttpOnly`, `SameSite=Strict` cookie, `Secure` when
  `SESSION_COOKIE_SECURE=true`. The database stores only the token's SHA-256. Sign-out deletes the session.
  Sessions expire after `SESSION_HOURS`.
- **Abuse limits.** Five failed sign-ins per username or 20 per client within 15 minutes cause a temporary
  lockout. Five registrations per client per hour. Cross-origin changes, including sign-in, are refused.
- **Registration.** `invite` (default) requires `REGISTRATION_CODE`; share it only with the class. `closed`
  lets only the administrator create accounts. Avoid `open` on a public link.
- **Fair use.** `USER_CALL_LIMIT` AI attempts per account (in addition to the global `LIVE_CALL_LIMIT` or
  `LOCAL_CALL_LIMIT`), `USER_ACTIVE_PROJECTS` running projects at a time, and `USER_PROJECT_LIMIT` stored
  projects. Each account holds at most one preview; opening another replaces it.
- **Headers.** `X-Frame-Options: DENY`, CSP, `nosniff`, `Referrer-Policy`, `Permissions-Policy` and HSTS when
  the cookie is secure.

## Enable it on the Netlify pilot server

The pilot server is provisioned by `deploy/server/setup.sh` ([Netlify hosted pilot](netlify-hosting.md)).
On the server, update the checkout to this branch and re-run the script with the same arguments, replacing
`--open-access` (if used) with `--accounts`:

```bash
cd /opt/ai-agent-team && sudo -u aat git pull
sudo bash deploy/server/setup.sh --public-ip <IP> \
  --workspace-origin https://ai-agent-team-iau.netlify.app \
  --preview-origin https://ai-agent-team-iau-preview.netlify.app \
  --proxy-secret-file /root/netlify-proxy-secret \
  --provider gemini --model <model id> --api-key-file /root/gemini-api-key \
  --accounts
```

The script applies migration `0006`, keeps existing secrets and data, generates a class invitation code once,
and sets `AUTH_MODE=accounts`, `REGISTRATION=invite`, `SESSION_COOKIE_SECURE=true`,
`TRUST_PROXY_HEADERS=true` (the client address comes from Netlify's `x-nf-client-connection-ip`) and
`USER_CALL_LIMIT` (`--user-call-limit`, default 20). The Netlify proxy signature still guards every request.
It prints the commands to read the invitation code privately, create the administrator account and give it
the existing unowned projects (`scripts.manage_users create <name>` and `assign-unowned <name>`).

Other administrator commands: `list`, `reset-password <user>`, `disable <user>`, `enable <user>`. Passwords
are typed at a hidden prompt.

Verify from a private browser window: `/` shows the sign-in page, `/api/projects` returns 401, two accounts
cannot see each other's projects, and sign-out returns to the sign-in page.

For another single-server deployment, set the same variables in the server environment (never in Git), plus
`PUBLIC_WORKSPACE_ORIGIN` and `PUBLIC_PREVIEW_ORIGIN`, run `alembic upgrade head` and restart.

The preview site keeps capability URLs (random session keys that expire within an hour) on its own origin.
It never receives the workspace cookie and cannot call the workspace API.

Remaining limits: no email verification or self-service password reset (the administrator resets
passwords), and rate limits are kept in memory for the single controller process.
