# Render and Oracle Cloud course pilot

The pilot uses Render for the student-facing HTTPS address and one Oracle Cloud Ampere A1 Flex
Ubuntu ARM64 instance for the controller, Ollama, MySQL, artifact storage and Docker worker.
Use a fresh database and artifact directory for the pilot. Existing local projects stay local.

## Provisioning and verification

1. Confirm capacity for `VM.Standard.A1.Flex` in the Oracle account's home region. Select an
   Always Free–eligible Ubuntu image and confirm the 2 OCPU and 12 GB allocation. Keep the account
   on the free tier. Verify available disk space and the test sandbox image on ARM64 before starting inference.
2. Install the locked Python dependencies. Start MySQL on loopback with durable storage and apply
   migrations. Run Ollama on loopback. Keep the controller and Docker worker in separate Linux service
   accounts and use the existing Unix-socket boundary. Verify backup and restore for state and artifacts.
3. Put the Render gateway in front of the controller over authenticated, certificate-validated transport.
   Restrict the Oracle ingress and reject any direct request that can bypass the gateway. The gateway
   must discard client-supplied identity headers. Use verified, project-scoped sessions and per-user
   workload limits before accepting student jobs. Keep MySQL, Ollama and the Docker socket private.
4. Serve generated previews on a separate HTTPS origin. Verify preview authorization, isolation from
   controller cookies and endpoints, and denial of cross-user access. Keep hosted previews disabled
   until these checks pass. Keep test and preview execution non-root, network-free and resource-bounded.
5. From outside the campus project workstation, submit a fresh brief, approve both Planning outputs,
   observe Development and Quality, open the isolated preview and download the ZIP. Verify the saved
   project and its files after a Render restart. Use a second session to test the ownership boundary.
   Record the URL, commit, model, run ID, latency and executed checks before sharing the link.

## Status on 1 December 2026

- Render dashboard sign-in succeeded. The selected workspace showed zero deployed services.
- Oracle Cloud required sign-in. Instance capacity, provisioning and network access are pending.
- The public registry manifests for the pinned MySQL 8.4 and Python 3.13 base images both list
  `linux/arm64`. The actual sandbox build and Ollama throughput on the A1 instance remain unverified.
- The controller still reports `public_ready: false`. There is no verified student-facing runtime URL.

Render Free may sleep after 15 idle minutes and discards local files when restarting. Oracle may
reclaim idle Always Free compute. Timing and uninterrupted availability are acceptance risks for the pilot.
See [Render Free limits](https://render.com/docs/free) and
[Oracle Always Free limits](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm).
