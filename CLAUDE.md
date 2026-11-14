# The Puppeteer's Workshop — Gadget Lab Journal

The laboratory's local AI **video pipeline**: motion transfer, character swap,
voice cloning, and the instruments the Mad Scientist built around them. This is
the workshop that animated the town crier's bell (the protectorate's 193 KB
VP9 WebM) and where every future lab video asset gets made.

**Read [`runbook.md`](runbook.md) before touching anything** — it is the
operating manual: the pipeline map, model inventory, hard-won constraints, and
the incident write-ups (including the double WSL VM death of 2026-07-09 that
shaped the VRAM choreography).

## The blueprint / workshop-floor split

This repo tracks only the instruments (~100 KB). The machines they operate are
installed on the workshop floor and are **never tracked**:

| On the floor (gitignored) | What it is |
|---|---|
| `Wan2GP/` (~93 GB) | deepbeepmeep/Wan2GP clone + venv + Wan 2.2 / SCAIL-2 / OmniVoice weights |
| `ComfyUI/` (~30 GB) | ComfyUI clone + venv + Flux 2 Klein 9B GGUF stack |
| `MMAudio/` (~10 GB) | hkchengrex/MMAudio clone + venv — **the Foley Booth**: text-to-audio + video-synchronized audio (weights CC-BY-NC, internal tooling only — see runbook) |
| `ffmpeg-shared/` | BtbN FFmpeg 7.1 shared libs — torchcodec's substrate (sudo-free) |
| `footage/` | personal media — start images, driving video, casting archive |

**The canonical working bench is `~/code/video-lab`** — the only checkout with
the machines installed. The lab's submodule at `gadgets/puppeteers-workshop`
is the blueprint copy for the manifest.

**Where work lands.** It used to read *"do the work on the bench, push, then
bump the lab's ref"*, and that stopped being true when `main` was protected:
a change now lands as a PR from **whichever checkout it was written in** — the
bench or the blueprint — merged with a MERGE COMMIT (Decision 025; see The
merge path below). The bench's standing duty is
therefore to **pull, not to push first**: `git -C ~/code/video-lab pull
--ff-only` before a bench session, so the machines are driven by current
instruments. A stale bench branches from a stale base and builds against
whatever dependency versions it last saw — it sat eight commits behind and one
`ui-inputs` major back when enhancement report #00009 caught it (P2-8).

## The instruments

| Instrument | Location | What it does |
|---|---|---|
| **The Prompter's Box** | `prompter-box/` (`./workshop` → :7900 in its own window; `./workshop --shortcut` makes the desktop icon; `./start-prompter.sh` runs it in the foreground — see runbook §The door in) | The unified console — forge cues (voice pick from the Ollama shelf), paint in the Face Shop (headless ComfyUI, painter pick from the storeroom — or EDIT a still you brought yourself: since 2026-08-23 the footage shelf carries a **bring-a-still hatch** + drop zone in every room that picks from it, `POST /api/footage/upload`, base64-in-JSON through the same stage door, bytes-sniffed and never overwriting; and every stamped mount carries **Download ↓** + **Copy image** + **Delete** (the bin, `POST /api/take/discard`, confirm-gated, Kiln/pack rooms refused) acts, same day), animate on the Stage (headless `wgp.py --process` with a performer playbill enumerated from the weights on the floor — i2v 14B, t2v 5B, SCAIL-2 motion transfer, Krea 2 stills — each with a LoRA wardrobe off its family shelf plus steps/guidance knobs), score in the Foley Booth (headless MMAudio t2a/v2a — a Stage take is one click from its soundtrack), cast paintings into footage, all with fail-closed VRAM choreography. **The front is the Proscenium** (#00063, 2026-07-21): a Vue 3 + UnoCSS + Vite **TypeScript** app in `prompter-box/front/` (TS crossing 2026-07-22 at the investor's cue — strict `vue-tsc`, Mezzanine-grade tsconfig; supersedes #00063 §1A's plain-JS-by-design, a port-parity choice now spent) that builds into `prompter-box/static/` (committed bundle — the bench pulls, never builds); `server.py` stays stdlib and never noticed. **The layout is the Prompt Book** (#00064, 2026-07-22, investor-ruled from a 3-variant Artisan/Illusionist audition in `front/auditions/`): the active room performs on a lit folio page (the `.folio-page` scope remaps the semantic aliases so rooms invert to ink-on-paper with zero room-file edits — the `--ui-*` atom map is re-declared there because var()s in custom properties bake at `:root`), the eleven rooms hang as ring-binder thumb-tabs in four wings down the stage-right rail (the active tab dog-ears into the page), and the Callboard types itself as the footlight ledger along the bottom lip — LIVE by value, no pulse, same heartbeat and evict contract. Log wells stay dark: tipped-in photographs on the folio. Front containment: `cd prompter-box/front && npm run lint && npm run typecheck && npx vitest run && npm run check:dist` (drift guard: a stale committed bundle fails; `npm run build` type-checks before it bundles). Never edit `static/` by hand — `vite build` empties it |
| **The Promptsmith** | `prompt-forge/promptsmith.py` | Generation-prompt forge on local Ollama models — `qwen3:14b` text, `qwen3-vl:8b` with `--image` (reads the stillness inventory off the actual pixels) |
| **The Framewright** | `crop-tool/croptool.py` | Exact-resolution cropper with Wan presets — resolution discipline is the whole game in motion transfer |
| **The Keymaster** | `prompter-box/keymaster.py` | Topology-aware background keying for illustrated takes — only border-connected regions (or `--min-island` pockets) are keyed, so a scroll face can never be eaten the way plain colorkey ate the TC-0057 wax seals; outputs multiply-ready VP9 WebM. The one instrument excused from the stdlib rule (numpy + Pillow + scipy — run it with a machine venv's python; see the runbook) |
| **The Kiln Room** | `prompter-box/kiln.py` + `turntable.py` + `night_shift.py` + `stagehands.py` | The prop-firing spine (experiment log #00062): a subject phrase becomes a keyed, despilled, +6px-cropped hide and a Hunyuan3D GLB in one chain, with the Turntable's silhouette/voxel/island checks catching shredded thin structures and auto-refiring once at 224/0.4; every firing parks `pending` on the **Curing Rack** (nothing reaches `pack-queue/` without a thumb on Approve) and the **Night Shift** works a persisted call sheet overnight through the SAME `clear_the_set` guard (`stagehands.py` — the guard family extracted from server.py, one definition for every station). qwen3-vl grounds each firing and writes its Canister label. Turntable renders headless via pyrender+EGL; the shared guard rule stands unweakened. Containment: `python -m pytest prompter-box/tests/` (fixture-driven, no GPU; run with the ComfyUI venv python — see `prompter-box/requirements.txt`). Bench graft landed 2026-07-19 and the live end-to-end gate is witnessed: the omafiets shredded at 128, auto-refired to a QA-passing 224/0.4 mesh, cleared the real `pack-props.mjs` round-trip, and a 3-row Night Shift (one K=2) parked 4 labeled candidates unattended. Verify server changes live via `verify-sideport.py` on :7901 — never the investor's :7900 booth. Every candidate mounts on the **Potter's Wheel** (`front/src/lib/potters-wheel.ts`, wrapped by `PottersWheel.vue`) — a live drag-to-orbit GLB viewer, lit by a camera-riding over-the-shoulder key so no angle is ever dark: the firing bench mounts fresh pieces directly; on the Rack a click spotlights ONE candidate in an enlarged Canisters-style card above the grid (only the piece on the wheel turns — the shelf keeps a slow 4-second strip turn), and the whole booth runs one column capped at **1400px** on large monitors (every tab, one width — `front/src/App.vue` `.deck-inner`, which `auditions/DESIGN-SPEC.md` also names; the "1680px" this row carried until 2026-08-23 was drift against the code). Kiln settings carry knob-notes (octree = carving grid, threshold = voxel skin cut, seed = paint+mesh dice). Approved pairs surface in-booth on **the Prop Shelf** (`/api/shelf/list` reads pack-queue/ back as the Workshop's own prop library, married to each firing's record — consumers like the town sketches' `pack-props.mjs` come to the shelf, not the reverse), and the Rack carries a third verdict: **Discard** breaks a pending firing for good behind the break-pit confirm dialog (`rack_discard` — pending only, approved/superseded stay as the audit trail). three.js is an npm dep of the front (pinned 0.177, a lazy chunk — the vendor dir retired with the single-file era at the #00063 cutover). The keyer measures the ground against a **quadratic gradient surface** (the furniture law, 2026-08-02 — Krea RAW grounds are gradients a flat median refused), and two graduated furniture-law instruments ride alongside, each speaking BOTH key families (green default, magenta per the character key law — a green-skinned or green-glowing subject dissolves on green and fires on magenta; the mean-orc arc, 2026-08-13, brought the magenta family home with the i2v dominance rescue): `key-back.py` (one still plate → keyed hide, `[green|magenta]` arg) and `cut-stances.py` (the Bull's stance cutter: stillest-per-beat, foot-centroid registration, union crop, same family arg) — see runbook §The Kiln's furniture laws. |
| **The Pinboard** | `prompter-box/pins.py` | Named, replayable recipes pinned from proven takes (idea #08's mutation, PR #14): recipes are born from working results and promoted BOTTOM-UP — a take that earned its keep gets its settings pinned and named from the Canisters (or a firing from the Curing Rack), and the pin becomes a **Formula** select that prefills a kiln firing, a Night Shift row, or a Stage cue. The Canisters record what WAS done; a pin marks what SHOULD be repeated — same store, two intents. Persisted beside the call sheet as `pinned-recipes.json` (hand-editable, diffable, atomically written, bench data the blueprint never tracks). |

## Dedicated room flows — character refinement first (2026-10-08)

**App lifetime (2026-11-14, investor correction).** Closing the last Workshop
window now cancels active work and stops the booth's owned processes, including
the ComfyUI service it starts. This supersedes the earlier keep-running policy.
Each app holds a server-written `/api/booth/window` event stream; a three-second
last-window grace preserves refresh/reconnect and other open windows. Hidden or
minimized windows keep their streams. Desktop starts allow 60 seconds for the
first window to connect, then clean up a failed/abandoned opening.
`prompter-box/floor.py` supervises the booth in a dedicated process group;
ComfyUI, Stage/Foley and helper subprocesses inherit that group. It retains the
exited booth's PID until TERM/KILL cleanup ends, and holds a floor lock so a
reopening cannot reuse a worker being stopped. It never kills by process name
or stops independently launched services. The idle-only `./workshop --stop`
contract remains; closing the app window is an explicit cancellation. Saved
recipes, completed takes and the Night Shift cursor remain on disk, with the
existing unfinished-row resume policy on the next opening. Tests in
`test_floor.py`, the real HTTP suite and `useWorkshopWindow.spec.ts` cover the
lifetime without models; native acceptance remains a separate receipt.
The local verification also runs the rebuilt UI against a real event-stream
booth and disposable TERM-resistant worker: refresh, two-window retention and
last-window cleanup pass. Current containment receipts: 313 Python / 157
frontend tests, frontend lint/typecheck/build and 12 existing browser flow
groups. These do not prove real generation cancellation or native GPU cleanup.
Terminal HUP/QUIT follow the same shutdown path as INT/TERM. A second direct
start reports its floor-lock wait and refuses after ten seconds. After KILL
the guardian retains the lock and reserved PID until the workers actually
exit; a stuck driver cannot silently admit a replacement floor.

**Startup and machine nameplates (2026-11-14).** `prompter-box/machines.py`
starts/reuses loopback ComfyUI when the booth opens, and the front retries
on entry. Its supervised service retains its own startup lock, so a slow start
cannot be duplicated by reopening the booth. Startup reserves the idle floor
through readiness or a known exit, waits for active work, and defers saved
Night Shift resumption until ComfyUI answers. The normal Stage remains
headless per take; the Callboard distinguishes an installed performer from
a dark/missing engine and a full UI holding the stage. **Machines & versions**
shows installed versions/revisions, local changes, service failures and a
retry; an explicit update check reads the official upstream default branches
without changing engines or weights. See runbook §The door in for lifecycle
and check limits. Tests in `test_machines.py`, the HTTP door suite and
`MachineRoom.spec.ts` cover these paths without engines, models or upstream
traffic. The existing Python/frontend/Sentinel gate set is unchanged.

All eleven tabs now carry their own task journey, defined in
`prompter-box/front/src/lib/room-flows.ts` and rendered by `RoomFlow.vue`. The numbered
steps navigate to real controls and open their settings drawers; they never
submit a cue or force a reader through a wizard. The Prompt Book's right
rail, keyboard tab pattern and bottom Callboard remain the shell.

- **Face Shop:** explicit Create / Refine modes; character + change brief;
  optional keep-unchanged guidance; equally sized source/result frames and
  original comparison; a revision strip with direct refine, download and
  animate acts. The browser keeps up to 40 working versions, the original,
  draft and pending ComfyUI job ID in local storage. Reload observes the same
  job rather than submitting another. A missing queue/history job settles as
  lost; the visible Abandon act releases a dark or still-running painting
  without dropping earlier versions, and late poll replies cannot restore it.
  Re-clicking the sitter preserves lineage; starting a new character asks
  before clearing it, including characters arriving from other rooms. An
  incoming character waits for a pending painting to settle or be abandoned
  and for Face Shop to be visible before asking for replacement,
  preserving the old source and cue until replacement is approved. The full
  archive remains The Canisters.
  A cue edited while a handoff waits is retained unless the handoff carries
  an explicit new cue from the Forge.
- **Forge:** editable cue cards and a character-aware return from the Face
  Shop's brief helper. **Stage:** task-first playbill (animate, text video,
  motion transfer, advanced still painter), with technical settings in a
  drawer. Stage stills can return directly to Face Shop for refinement.
- **Foley:** sound-effect / video-score choice, reel validation and replay
  of proven cue + seed pins. Face pins restore painter, dimensions and seed
  as well as the prompt; pins still originate from working results.
- **Kiln / Rack / Shelf:** firing journey, next candidate after a verdict,
  approved-prop search and paired mesh/painting downloads. **Night Shift:**
  explicit variants / subject-list entry (newlines or semicolons), kiln only,
  with a door to the Rack. **Canisters:** direct character refinement while
  preserving the Light Table's no-scroll-on-mount law. Its flow sits inside
  the measured shelf head. The Pinboard sits alongside the print on the
  shelf (below it in narrow layouts); recipe naming opens a dialog. Media
  reserves the actual wrapped action height from the panel's normal position,
  so scrolling or adding pins cannot change the print's height budget. Acts
  stay above the footlight ledger in the witnessed 1000px-high windows. The
  media has a 120px minimum; shorter windows or taller captions can require
  scrolling the folio to reach every act.
- **Understage:** the two native consoles are labelled Advanced and lead
  back to Canisters; their first-entry iframe behaviour is retained.

Casting and uploads now publish complete files exclusively through one
atomic shelf helper. Same-name results from different painters cannot
replace each other or an existing character; identical casts reuse their
copy, with ordinary 0644 shelf permissions. Refinement shelves a sitter
without selecting Stage's lead; explicit animation keeps its existing cue.
Painter handoffs restore non-model settings even when the roster is dark,
with a retry for the painter list. Each new recipe replaces any deferred
painter request. All model execution and fail-closed GPU
guards retain their contracts.

**Verification:** fixture tests and the dev-only browser witness are separate
from live generation. Run `node front/scripts/witness-flows.mjs` from
`prompter-box/` after building: it serves the actual static bundle through
Playwright fixtures, sweeps eleven tabs at 1440/1000, exercises comparison,
refinement, refresh, hidden-tab completion, queued-cue preservation, archive
handoff, twelve-pin shelves, deep-scroll mounting,
recipe naming and subject-list entry, and writes its
screenshots in a unique directory under the system temp directory.
`WORKSHOP_WITNESS_OUT` selects an explicit receipt directory. `WORKSHOP_BROWSER` selects an
installed Chromium; optional `WORKSHOP_REFERENCE` / `WORKSHOP_RESULT` supply
local WebP portraits. It starts no booth and runs no GPU jobs. Current
source receipts and the PR own exact test counts. This flow arc has not
replaced the investor's :7900 bench. The earlier #00063 / #00064 baseline
walkthrough and the new live-refinement acceptance remain distinct receipts.

## Containment — the Sentinel, the lock on `main`, and how a change lands

The blueprint gates itself. **`.github/workflows/sentinel.yml`** (armed
2026-07-31, PR #5, after Librarian audit #00003 found the Workshop was the one
PUBLIC lab repo with no CI at all) runs on every push to `main` and every PR
against it, in two jobs:

| Job | What it guards | The gate set |
|---|---|---|
| **proscenium** | the front — `prompter-box/front/` (Vue 3 + strict TS) | `npm ci`, then `npm run lint` (oxlint), `npm run typecheck` (`vue-tsc --noEmit`), `npx vitest run`, `npm run check:dist` (rebuilds and fails on a stale committed `static/` bundle) |
| **kiln-room** | the Kiln Room's Python spine, the booth's HTTP layer, and the `workshop` launcher (real bash runs against a stand-in booth on a free port: start, reuse, stranger on the port, crash at start, the launch lock, `--stop`'s refusals) and the booth's curtain (a close refused while any cue is mid-preparation, and no cue taken once closing) | `pip install numpy pillow scipy trimesh pytest`, then `python -m pytest prompter-box/tests/` — fixture-driven, no GPU, pyrender deliberately absent (`turntable.py` lazy-imports it only on the real EGL path, which this suite never takes) |

**No job fires the machines.** A green Sentinel means the blueprint is sound,
not that the bench can perform — that stays the live-fire gate's job.

`npm run test:coverage` is an instrument, not a gate — no threshold fails a
build. It reports the **whole** `src/` tree (`coverage.include` in
`vitest.config.ts`), so a room nobody has specced reads zero instead of going
missing from the table. Read the number as a map of what is unwatched; the
84% it used to print was a subset of the files a spec happened to import.

This repo is one of the four PUBLIC lab repos, so the 2026-06-16 Sentinel
quota freeze does not touch it: **these runs actually happen, and their red is
real.** Locally the same gates are `cd prompter-box/front && npm run lint &&
npm run typecheck && npx vitest run && npm run check:dist` and
`python -m pytest prompter-box/tests/` (ComfyUI venv python — see
`prompter-box/requirements.txt`).

### The merge path

**`main` is branch-PROTECTED (a direct push is refused with GH006).** A change
lands like this, and never any other way:

1. Branch in the checkout you are working from, off the `origin/main` tip —
   fetch and confirm first. The bench at `~/code/video-lab` and the lab's
   submodule copy drift apart; whichever one you cut from, verify ITS baseline.
2. Run every gate above locally. The Sentinel will run them again, but a red
   PR costs a round trip.
3. Push the branch and open a PR (`gh pr create --head <branch>`).
4. **The investor's merge is the authorization** — a MERGE COMMIT (Decision
   025, 2026-08-08: squash and rebase are disabled repo-side, so the wrong
   button does not exist). The PR branch tip stays an ancestor of `main`
   forever — a parent gitlink pointed at it can never dangle, and the old
   squash-era re-point RITUAL (with its silent orphaned-gitlink window) is
   retired. If a merge is ever refused with "Merge commits are not allowed,"
   the culprit is `required_linear_history` in branch protection — read the
   decision file before touching settings.
5. The parent still syncs its gitlink to the `main` tip afterwards as an
   ordinary `sync(workshop): ...` commit — bookkeeping now, not rescue.

When a session changes **what** gates this repo, this section is part of that
change — not follow-up. The journal turns with the gates.

## Conventions

- Stdlib-only Python for the instruments — no venvs of our own; the machines
  carry their own. (The Keymaster is the standing exception: its topology maths
  need numpy + Pillow + scipy, borrowed from a machine venv's python. The Kiln
  Room extends the same exception: `kiln.py`/`turntable.py` add trimesh +
  pyrender for mesh QA — declared in `prompter-box/requirements.txt`, installed
  into the ComfyUI venv, run with that venv's python.) The Proscenium keeps the
  rule at RUNTIME: Node/npm in `prompter-box/front/` are development-time only —
  the committed `static/` bundle is what the stdlib server serves; the bench
  pulls, never builds.
- Commit scope: `workshop` (see the lab's Commit Doctrine).
- Gadget containment protocols apply: the Prompter's Box carries the
  `prefers-reduced-motion` floor in both halves the lab's protocol asks for.
  The CSS surface is a `@media (prefers-reduced-motion: reduce)` preflight in
  `prompter-box/front/uno.config.ts` (~line 199) — the single-page CSS it used
  to live in was struck at the #00063 cutover. The animated surfaces each
  consult `matchMedia` renderer-side, because a JS-driven loop never sees the
  CSS: `PottersWheel.vue` (the wheel's idle turn), `ShelfRoom.vue` (the shelf
  strip) and `RackRoom.vue` (the 500 ms rack cadence, frozen at frame 0).
- The GPU is a one-performance stage: anything that loads a model goes through
  the Prompter's Box guard (`clear_the_set()`) or checks `nvidia-smi` first.
  Never weaken the guard to best-effort — see runbook §The Stagehands' Guard.
