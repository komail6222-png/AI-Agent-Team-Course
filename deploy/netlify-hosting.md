# Netlify hosted pilot (Azure for Students or Oracle Cloud server)

This pilot gives the workspace a public HTTPS address on Netlify so the instructor can try the project
at any time. Netlify hosts static files and JavaScript/Go functions only; it cannot run the Python
controller, MySQL or Docker. Both Netlify sites are therefore signed proxies to one always-on Ubuntu
server: an Azure for Students VM (credit-funded, no card) or an Oracle Cloud Always Free instance.

```
Browser ──HTTPS──> <workspace>.netlify.app ──signed proxy──> api.<IP>.sslip.io (Caddy) ──> 127.0.0.1:8000 controller
Browser ──HTTPS──> <preview>.netlify.app   ──signed proxy──> preview.<IP>.sslip.io (Caddy) ──> 127.0.0.1:8002 preview gateway
                         controller ──Unix socket──> Docker worker ──> restricted sandbox containers
                         controller ──loopback──> MySQL (Docker)      controller ──HTTPS──> Gemini API
```

## AI provider

Small free or credit-funded servers run `qwen3.5:9b` too slowly for an instructor session: a single
Planning call on two CPU cores can approach the 600-second Ollama timeout. The hosted pilot therefore
defaults to the Gemini API free tier through the existing OpenAI-compatible adapter:

- `OPENAI_BASE_URL` accepts only the reviewed Gemini endpoint (or empty for OpenAI). Calls are recorded
  in the ledger as provider `gemini` with the exact model id.
- `LIVE_CALL_LIMIT` (150 by default) bounds all hosted calls across accounts. The free tier has its own
  daily limits, visible in Google AI Studio. No payment method is attached, so no charges accrue.
- Free-tier data terms differ from paid terms: use sample data only.
- `--provider ollama` keeps local inference on the server when it is powerful enough.

## Controls

- **Sign-in.** `app.hosted` adds team password accounts (salted scrypt) and a signed, `Secure`,
  `HttpOnly`, `SameSite=Lax` session cookie. Each account becomes an owner key, so the existing
  ownership scope separates projects, runs, files, downloads and previews between accounts. Five failed
  attempts lock an account name for fifteen minutes. Removing an account or changing its password ends
  its sessions.
- **Open access (optional).** `--open-access` (`HOSTED_OPEN_ACCESS=true`) removes sign-in for an
  instructor link: anyone with the URL shares one workspace and sees every project in it. The proxy
  signature, the global call limit and the Docker controls still apply. Use sample data only.
- **Proxy-only access.** Both Netlify sites sign every proxied request (`x-nf-sign`, HS256). The
  controller and preview gateway refuse requests without a valid signature, so the server address
  cannot be used to bypass Netlify. The shared secret is `NETLIFY_PROXY_SECRET`.
- **Separate preview origin.** Previews use their own Netlify site and never share workspace cookies.
  Preview sessions are unguessable capability URLs; the controller also checks the session owner. The
  CSP lets only the workspace frame the preview.
- **Execution.** Unchanged: generated code runs only through the restricted Docker worker on a Unix
  socket, non-root, without network and with bounded resources. The controller has no Docker access and
  the worker never receives database, session, proxy or API secrets.

## Limits to state honestly

- Netlify ends proxied requests after 26 seconds. Workflow steps run in the background and are polled,
  so normal use is unaffected; a long single request can time out.
- Azure credit is finite: stop or delete the VM after the assessment. Oracle may reclaim idle compute.
- There are no per-account quotas yet; the global call limit is the bound.
- `GET /api/studio` still reports `public_ready: false`: the hosted acceptance checks are the evidence.

## Setup

1. **Server.** Ubuntu 24.04 LTS, x86-64 or ARM64, at least 2 vCPU and 4 GB RAM (the script adds swap
   below 6 GB). Allow inbound TCP 22, 80 and 443 (Azure network security group or Oracle security list).
   Use SSH key authentication.
2. **Code.** Clone the repository to `/opt/ai-agent-team` (a read-only deploy key works for the private
   repository) and check out the hosting branch.
3. **Secrets.** Generate the proxy secret with `openssl rand -hex 32`. Store it, and the Gemini API key
   from AI Studio, in root-only files on the server. Put the same proxy secret in both Netlify sites as
   `NETLIFY_PROXY_SECRET` (scope including Runtime).
4. **Provision.** As root:

   ```bash
   sudo bash deploy/server/setup.sh --public-ip <IP> \
     --workspace-origin https://<workspace>.netlify.app \
     --preview-origin https://<preview>.netlify.app \
     --proxy-secret-file /root/netlify-proxy-secret \
     --provider gemini --model <model id> --api-key-file /root/gemini-api-key
   ```

   It installs Docker, Caddy and uv/Python 3.13, starts MySQL on loopback, applies migrations, builds
   the sandbox image, creates the worker and controller services, and opens 80/443 in the host firewall
   when the image blocks them (Oracle). Re-running it keeps generated secrets.
5. **Netlify.** Replace `SERVER_PUBLIC_IP` in `deploy/netlify/workspace/netlify.toml` and
   `deploy/netlify/preview/netlify.toml`. Create two sites from this repository with base directories
   `deploy/netlify/workspace` and `deploy/netlify/preview`.
6. **Accounts.** For each person, including the instructor:

   ```bash
   sudo -u aat bash -c 'cd /opt/ai-agent-team && .venv/bin/python -m scripts.hosted_accounts \
     --file /var/lib/ai-agent-team/accounts.json add <name> --generate'
   ```

   Give each generated password to its owner privately. Sign out at `/logout`.

## Hosted acceptance

Record the URL, commit, provider and model, run ID and timings for each check.

1. A direct request to `https://api.<IP>.sslip.io/login` returns 403.
2. Signing in with a wrong password fails; the right one opens the workspace.
3. Submit a fresh brief, approve requirements and design, observe Development and Quality, open the
   preview and download the ZIP.
4. A second account sees none of the first account's projects, files, downloads or previews.
5. After `sudo systemctl restart aat-controller`, the saved project and its files remain.
