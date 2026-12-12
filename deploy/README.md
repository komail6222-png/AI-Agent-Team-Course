# Hosting preparation

The active course pilot plan is [Render and Oracle Cloud](render-oracle.md).

Any workspace reachable by other people must run with [accounts and per-user projects](accounts.md)
(`AUTH_MODE=accounts`).

The [Netlify hosted pilot](netlify-hosting.md) uses Netlify instead of Render as the HTTPS front door,
with accounts (`setup.sh --accounts`), signed-proxy-only access and an Azure for Students or Oracle server.

## Previous Azure student pilot evaluation

For a no-subscription course option, see the [private GitHub Codespaces setup](codespaces.md).
A Codespace runs independently for each signed-in student. Its controller and preview remain
on private forwarded ports. The shared deployment described below remains a separate target.

On 29 November 2026 the active Azure for Students subscription showed USD 100 available
and an Owner role. Azure created the empty `rg-ai-agent-team-pilot` resource group in
UAE North. This region is a candidate for hosting. Availability, quotas and costs for the
compute services need to be verified separately in the subscription. The resource group has
no student-facing URL.

The approved spending boundary is the existing student credit, with no paid subscription upgrade.
For the first shared pilot, plan on a 48-hour deployment and deallocate compute at the end. At the
UAE North public rates checked on 30 November, a B4ms instance for 48 hours is about USD 9.60, two
Standard static IPv4 addresses are USD 0.48 for that period, and an E10 Standard SSD is about
USD 0.76 for 48 hours, before disk transactions and egress. Confirm the account SKU, regional
quota, actual network configuration and retirement of remaining billable resources before launch.
These are planning figures from the [Azure retail API](https://learn.microsoft.com/en-us/rest/api/cost-management/retail-prices/azure-retail-prices).

Cloudflare can front an existing host. Its [stable Tunnel](https://developers.cloudflare.com/tunnel/get-started/)
uses a domain connected to Cloudflare. A [Quick Tunnel](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)
issued a temporary hostname for a synthetic health endpoint. The external probe did not reach the
endpoint in this environment. The test tunnel was stopped. The course link needs a stable HTTPS hostname.

The [Azure retail prices API](https://learn.microsoft.com/en-us/rest/api/cost-management/retail-prices/azure-retail-prices)
listed UAE North Linux on-demand compute at USD 0.20/hour for `Standard_B4ms` and USD 0.212/hour
for `Standard_D4as_v5` on 29 November. At 730 hours, compute alone would be about USD 146 and
USD 155 respectively. These are estimates for example VM sizes. Disk, networking, database,
isolated execution and model inference need their own estimates. Review a time-limited pilot
or an on-demand architecture before spending student credit.

Migration `0005` adds a project ownership table. The controller can receive an authenticated
owner resolver from a trusted identity integration. Requests without a verified owner are
rejected in this mode. A project, its historical runs, downloads and individual files are
scoped to the same owner. Historical local projects retain their local scope. The local
launcher's default mode has no identity resolver. For a local MySQL checkout upgraded from
an earlier commit, apply `uv run --locked python -m alembic upgrade head` before restarting.

Use university Microsoft Entra sign-in for the pilot. Validate the tenant and immutable
account identity at the hosting boundary and permit the intended student audience. Verify
that a direct request cannot supply trusted identity headers or bypass the platform sign-in.
The current controller integration is exercised by a test resolver. It still needs the
Azure sign-in connection and a hosted two-account test.

The hosted design needs separate HTTPS controller and preview origins, reviewed cookie,
origin and content-security rules, and explicit allowed hosts. Authenticated mode currently
keeps local preview routes closed until a separate hosted preview is ready. Keep the local
listeners on loopback.

Generated code must remain non-root, network-free and resource-bounded. Azure Container Apps
[custom container sessions](https://learn.microsoft.com/en-us/azure/container-apps/sessions-custom-container)
are a candidate for a dedicated execution service. A trial must verify the actual job and
preview constraints with egress disabled, a private runner API and only the verified source
files for each run. The controller must stay outside the execution sandbox and have no host
Docker socket access.

A single-VM pilot can use the Unix-socket worker with separate Linux service accounts. Run
`python -m scripts.start_sandbox_worker --socket /run/ai-agent-worker/worker.sock` as the Docker
worker account. Give only that worker Docker access. Create the socket directory with worker
ownership, a group shared with the controller and mode `0750`. Set `SANDBOX_WORKER_SOCKET` to
the same absolute path in the controller's environment. The worker accepts only bounded
Quality and preview jobs. It materializes source in temporary scratch directories and invokes
the existing restricted Docker runtime. An unavailable worker blocks execution.

The hosting phase also requires verified MySQL/artifact backups and restore exercises,
per-user resource/attempt quotas, bounded queues, abuse controls and acceptance tests
in the actual hosting environment. A localhost success is not hosted verification.
Local GPU inference cannot run while the owner's computer is off; hosting inference
needs an available dedicated machine or a separately authorized cloud provider/budget.

The hosted pilot remains gated on verified sign-in, isolated execution and preview, durable
storage and a bounded inference configuration. Confirm the estimate and intended duration
before allocating billable resources. `GET /api/studio` still reports `public_ready: false`.
