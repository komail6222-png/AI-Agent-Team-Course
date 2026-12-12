# AI Agent Team
## Multi-Agent System for Automated Software Development

CSC 305 · Imam Abdulrahman Bin Faisal University · Semester 1, 2026/2027

Planning prepares requirements and a design for human approval. Development builds the prototype.
Quality runs isolated tests, reports defects for up to two repair cycles, and prepares the final guides
after acceptance tests pass. The browser workspace displays the plan, agent activity, test evidence,
and downloadable files.

This course snapshot contains source, migrations, tests, Docker setup and dependency pins. It is based
on the team development branch at revision `2394ea9f60e7a96626e649021bb46aefcecfd4b1`.

## Final project submission

- **Presentation:** open [`presentation/index-clubhub.html`](presentation/index-clubhub.html) in Chrome or Edge
  (offline, interactive), or see [`presentation/AI_Agent_Team_Defense_ClubHub.pdf`](presentation/AI_Agent_Team_Defense_ClubHub.pdf).
  The [presenter guide](presentation/README.md) lists the running order.
- **Demonstration project:** ClubHub IAU, planned, built and tested by the three agents with a local model
  (12 of 12 Docker acceptance checks, no repairs).
  Watch the 91-second [demo video] (with audio)(demo/ClubHub_IAU_Demo.mp4).
- **Hosted pilot:** sign-in and per-account projects are described in [deploy/accounts.md](deploy/accounts.md).

## Run in the browser

[Open or resume the workspace in GitHub Codespaces](https://codespaces.new/komail6222-png/AI-Agent-Team-Course?quickstart=1).
GitHub sign-in creates a separate private workspace for each student. See the [account requirements and first-start steps](deploy/codespaces.md).

## Setup and Run

For a first look on macOS, Linux or Windows with Python and uv installed, run from the project folder:

```sh
uv sync --locked
uv run python -m scripts.start_project --demo --open
```

The demo saves its projects under `.local/demo` and uses the fixed task-tracker mock. You can enter an idea, inspect Planning and review approvals. Executing generated code still requires the Docker sandbox image. To use real AI and MySQL, follow the setup below and omit `--demo`.

To generate from your own brief with local AI, run Ollama locally with cloud disabled, install the configured model (`qwen3.5:9b` by default; run `ollama pull qwen3.5:9b` once on each computer, because model files are not stored in Git), then start `uv run python -m scripts.start_project --local-ai --open`. Close the demo server first. This mode uses separate SQLite preview storage and a default limit of 30 local model attempts. Review the generated plan and approve it before building.

On the already-configured Windows computer, the project is installed in its repository and `.venv`. Start it from the repository terminal with:

```powershell
uv run python -m scripts.start_project --open
```

This convenience launcher reuses a running workspace, starts the configured local services when needed, and opens the browser. It preserves `.env`, database records and existing files, uses one worker, and sends no AI requests. It does not install missing dependencies or replace the detailed setup below. A Git commit identifies a stable code version; it is not a backup of ignored configuration, MySQL data or generated artifacts.

From the repository root, with Python 3.11–3.13, uv, Git and a Linux Docker engine available:

```powershell
uv sync --locked
uv run python scripts/configure_local.py --docker-backend native
uv run python -m scripts.docker compose up -d --wait mysql
uv run python -m scripts.docker build -t ai-agent-team-sandbox:1 sandbox
uv run python -m alembic upgrade head
uv run python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --workers 1
```

Open **http://127.0.0.1:8000**. The configuration helper creates an ignored `.env` with random local database passwords and mock mode. It refuses to overwrite an existing file. Alternatively, copy `.env.example` and replace its placeholders locally.

Interactive previews use a separate loopback origin at **127.0.0.1:8002**, started by the main server. It exposes no controller/provider/database endpoints. Only hash-verified reviewed general-application/storefront assets permit JavaScript; CSP and browser origin isolation block external/controller access. Port conflicts fail explicitly. Python still runs only in network-free non-root Docker. Interactive sessions last one hour/240 backend requests; assets do not consume that allowance. Existing collection previews retain ten-minute/forty-request limits. Closing a preview resets temporary data. Migration **0004** retains old projects with their collection profile; approved artifacts are not upgraded silently.

After **View generated website**, choose **Open full website** for the generated application in its own tab. The embedded frame remains available for inspection. Browser checks exercise real backend interactions in the full-page view; frame loading and isolation are checked separately. Controller network reads retry a transient connection failure once; mutations are never automatically retried.

**Current Windows workspace:** Docker Engine is installed in the existing Ubuntu WSL distribution. `.env` already selects `DOCKER_BACKEND=wsl`; skip the configuration helper. If its daemon is stopped, run `wsl -d Ubuntu -u root -e /usr/sbin/service docker start`. The absolute service path avoids WSL PATH lookup failures observed during restart. The other commands remain the same. For a fresh WSL configuration, use `--docker-backend wsl`. The Docker helper selects a CLI; it does not install Docker.

Use one application process and one workflow worker. The app is for localhost use and has no production authentication. Windows commands use `python -m` entry points to accommodate the local application-control policy. Do not delete the MySQL volume to troubleshoot startup.

## Architecture and verification

See [Architecture](docs/architecture.md). Python 3.13.15 was tested. Run the isolated suite using
`uv run --locked python -m scripts.checks --mysql --docker` after setting up MySQL and Docker.
The suite uses its own `agent_team_test` database. The repository integrity script is intended for the
team checkout containing the original course documents.
