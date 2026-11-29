# Public website preparation

The user selected a public website as a later target on 26 October 2026. The current
workspace is a local web application. `GET /api/studio` exposes release readiness as
`public_ready: false`; installing skills does not make a public service production-ready.

The next release phase must introduce authenticated access, per-user project/artifact
ownership and server-side authorization. The current trusted single local operator
does not establish a multi-user security boundary. Access to keys, configuration,
project history, generated files and preview capabilities must be scoped explicitly.

The hosted design needs separate HTTPS controller and preview origins, reviewed
cookie/origin/CSRF/CSP rules and explicit allowed hosts. Current loopback ports 8000
and 8002 stay unchanged. Do not bind them to a public interface or replace the
origin restrictions simply to obtain a public URL.

Generated code must remain non-root, network-free and resource-bounded. A public
controller must not receive unrestricted access to the host Docker socket. Use a
dedicated sandbox worker/execution boundary with narrowly scoped jobs and artifacts;
that design and deployment target are not implemented by this milestone.

The hosting phase also requires verified MySQL/artifact backups and restore exercises,
per-user resource/attempt quotas, bounded queues, abuse controls and acceptance tests
in the actual hosting environment. A localhost success is not hosted verification.
Local GPU inference cannot run while the owner's computer is off; hosting inference
needs an available dedicated machine or a separately authorized cloud provider/budget.

No public deployment, domain change, cloud AI activation, Docker socket exposure or
paid infrastructure purchase is performed by this preparation milestone.
