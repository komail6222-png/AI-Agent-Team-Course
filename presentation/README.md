# Defense presentation

An interactive HTML deck for the CSC 305 project defense. It has 16 slides, takes 12–15 minutes, and works offline.

## Open it

Open `index.html` in Chrome or Edge. Double-clicking the file works. If the browser blocks something, serve the folder:

```powershell
python -m http.server 8090 --bind 127.0.0.1 --directory presentation
```

Then open `http://127.0.0.1:8090`.

| Key | Action |
| --- | --- |
| → / Space / Page Down | Next slide (works with a presentation clicker) |
| ← / Page Up | Previous slide |
| F | Full screen |
| S | Speaker view in a second window: notes, next slide, timer |
| N | Notes at the bottom of this window (for rehearsal only) |

The title slide, slide 3 and slide 9 contain live 3D scenes (Three.js, bundled in `vendor/scenes.js`, no internet needed). You can drag the container on slide 9 to turn it. On a computer without WebGL the deck falls back to the flat versions of those slides.

Use the mouse for the buttons on each slide. They replay recorded results and make no AI or network
requests. `AI_Agent_Team_Defense.pdf` is the backup, with each interactive slide shown in a finished state.

## Running order

| # | Slide | Presenter | Time | What to click |
| --- | --- | --- | --- | --- |
| 1 | AI Agent Team | Kamel | 0:30 | — |
| 2 | The problem | Kamel | 0:45 | — |
| 3 | How it works | Kamel | 1:15 | Run the pipeline, then Approve plan v4 |
| 4 | Five roles, three agents | Hashem | 0:45 | Proposal: five agents, then SPMP: three agents |
| 5 | Planning and traceability | Hashem | 1:00 | Two or three requirements |
| 6 | The approval gate | Mohammed | 1:00 | Both boxes, then Edit a requirement |
| 7 | Development | Ali | 0:50 | Each provider |
| 8 | Quality and repairs | Bandar | 1:00 | A defect that persists, then Run Quality |
| 9 | The Docker sandbox | Mohammed | 0:50 | Two or three attempts |
| 10 | Architecture | Ali | 0:50 | Preview gateway, Docker sandbox |
| 11 | State and recovery | Mohammed | 0:45 | Start a run, then Restart the server now |
| 12 | Accounts and hosting | Ali | 0:45 | Open the other account's project |
| 13 | The real system | Bandar | 1:00 | Each screenshot tab |
| 14 | Evidence | Bandar | 0:50 | One or two cases |
| 15 | Limits and next steps | Hashem | 0:45 | — |
| 16 | Thank you | Kamel | — | Questions |

Total speaking time is about 13 minutes. Each slide's speaker notes are in the speaker view (S).

| Presenter | Slides | Speaking time |
| --- | --- | --- |
| Kamel | 1, 2, 3, 16 (opening and closing) | about 2:50 |
| Hashem | 4, 5, 15 | about 2:30 |
| Ali | 7, 10, 12 | about 2:25 |
| Bandar | 8, 13, 14 | about 2:50 |
| Mohammed | 6, 9, 11 | about 2:35 |

## Sources for the figures

- DeadlineDesk Live v4: run `5d9f3d4e-8217-4810-a924-73b77e23446c`, plan digest `07f8b47f…`, 10 Docker checks,
  0 repairs, 13 Chromium checks, local `qwen3.5:9b`, no paid requests. See `docs/closeout.md`.
- Requirements REQ-01 to REQ-09 and acceptance cases DD-01 to DD-08: the approved plan and `docs/closeout.md`.
- Sandbox limits, repair limit and state machine: `docs/srs.md` and `docs/architecture.md`.
- Accounts and hosting: `deploy/accounts.md` and `docs/closeout.md`.
- Screenshots in `assets/` were taken from the local workspace and its isolated preview on 5 December 2026.
  The sample cards on the board are the team's own tasks, entered in a temporary preview session.

## Editing the 3D scenes

The scene source is `src/scenes.js`. To rebuild `vendor/scenes.js` after a change, install
`three@0.170.0` and `esbuild@0.24.0` in any scratch folder, then run from the repository root:

```powershell
npx esbuild presentation/src/scenes.js --bundle --minify --format=iife --global-name=AATScenes --target=chrome110 --legal-comments=eof --outfile=presentation/vendor/scenes.js
```

## ClubHub IAU version

`index-clubhub.html` is the same deck built around a second demo project, **ClubHub IAU** (student club events
and registrations). It shares `deck.css`, `deck.js` and `vendor/`, reads its facts from `clubhub-data.js`, and
uses the screenshots in `assets/clubhub/`. Its PDF backup is `AI_Agent_Team_Defense_ClubHub.pdf`.

It has 19 slides: the same deck plus an agenda (slide 2), the server-rules slide (15) and a conclusion (18).
Total speaking time is about 14.5 minutes.

| Fact | Value |
| --- | --- |
| Project and run | `b62473c6-0e5a-4085-8cf9-a209df54e246`, run `0eb9f05a-2846-4a88-85f5-e21816d4cb5d` |
| Approved plan | version 3, digest `4cc12afb…`, 14 requirements, engineering demo approval |
| Model and attempts | local `qwen3.5:9b`; 8 attempts (6 Planning, including 2 designs rejected by trace validation; 1 Development; 1 Quality); no paid requests |
| Quality | 12 of 12 Docker checks, 0 repairs, 10 source files |
| Browser | `scripts.ui_idea_delivery_smoke` passed; both rules refused bad input with the server messages shown on slide 14 |

### ClubHub running order

| # | Slide | Presenter | Time | What to click |
| --- | --- | --- | --- | --- |
| 1 | AI Agent Team | Kamel | 0:30 | — |
| 2 | Agenda | Kamel | 0:15 | — |
| 3 | The problem | Kamel | 0:45 | — |
| 4 | How it works | Kamel | 1:15 | Run the pipeline, then Approve plan v3 |
| 5 | Five roles, three agents | Hashem | 0:45 | Proposal, then SPMP |
| 6 | Planning and traceability | Hashem | 1:00 | REQ-04 and REQ-05 |
| 7 | The approval gate | Mohammed | 1:00 | Both boxes, then Edit a requirement |
| 8 | Development | Ali | 0:50 | Each provider |
| 9 | Quality and repairs | Bandar | 1:00 | A defect that persists, then Run Quality |
| 10 | The Docker sandbox | Mohammed | 0:50 | Two or three attempts |
| 11 | Architecture | Ali | 0:50 | Preview gateway, Docker sandbox |
| 12 | State and recovery | Mohammed | 0:45 | Start a run, then Restart the server now |
| 13 | Accounts and hosting | Ali | 0:45 | Open the other account's project |
| 14 | The real system | Bandar | 1:00 | Each screenshot tab |
| 15 | Rules the server enforces | Hashem | 0:50 | Both rule buttons |
| 16 | Evidence | Bandar | 0:50 | CH-03 and CH-04 |
| 17 | Limits and next steps | Hashem | 0:45 | — |
| 18 | Conclusion | Ali | 0:30 | — |
| 19 | Thank you | Kamel | — | Questions |

| Presenter | Slides | Speaking time |
| --- | --- | --- |
| Kamel | 1, 2, 3, 4, 19 | about 3:05 |
| Hashem | 5, 6, 15, 17 | about 3:20 |
| Ali | 8, 11, 13, 18 | about 2:55 |
| Bandar | 9, 14, 16 | about 2:50 |
| Mohammed | 7, 10, 12 | about 2:35 |

Planning v1 produced no accepted plan. The Planning revision (v2) was accepted; v3 corrected the wording of the
acceptance criteria with the direct requirements editor, which makes no model call.
