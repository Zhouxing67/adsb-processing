# Workbench frontend

Vite bundles the React, TypeScript, and deck.gl frontend. FastAPI provides the
API and serves the production build.

## Build and run

Run these commands from the repository root:

```powershell
pnpm --dir frontend/workbench install --frozen-lockfile
pnpm --dir frontend/workbench build
```

The build writes `src/airport_workbench/web_dist`. Both Python workbenches serve
this directory at `/`. A missing build returns HTTP 503 with build instructions.

| Mode | Backend command | Browser behavior |
|---|---|---|
| Airport graph editor | `uv run adsb surface edit` | Loads map and editing tools. Flight tabs and flight requests are absent. |
| Flight workbench | `uv run adsb match workbench` | Loads flight catalogue, map comparisons, and observation details. The graph is read-only. |

Configure the flight backend in `config.local.toml` as described in the
[matching quickstart guide](../../docs/guides/quickstart_matching.md). For frontend development, start
the desired Python backend first, then run `pnpm --dir frontend/workbench dev`.
The Vite proxy forwards `/api` to port 8765. If the backend listens elsewhere,
adjust the proxy target in `vite.config.ts` for that development session.

## Module boundaries

The frontend has one React root and one startup path. Startup reads
`GET /api/state` and composes the interface for the current backend mode. React
owns the complete document below `#root`; deck.gl is isolated behind `MapView`
and never owns application state.

| Module | Responsibility |
|---|---|
| `app/App.tsx` | Application composition, graph tools, topology, feature details, and mode navigation. |
| `app/useWorkspaceLayout.ts` | Workspace, rail, main-view and split-view transitions. |
| `state/workbench/` | Root startup and unload lifecycle helpers. |
| `state/editor/` | Selector-based editor tool, feature selection, focus, panels and unsaved state. |
| `state/routes/` | Route inspection panels and their mutual-exclusion rules. |
| `state/map/` | Focused Zustand map collections, observation location, shared transitions and named map actions. |
| `state/flights/` and `state/notifications/` | Match selection, optional session storage and status notifications. |
| `api/client.ts` and `api/types.ts` | Typed access to the unchanged FastAPI contract and uniform error handling. |
| `api/workbenchQueries.ts` | Query definitions for the workbench snapshot and match issue collection. |
| `api/useWorkbenchQueries.ts` | Focused server-data subscriptions, including cluster and issue selections. |
| `features/graph-editor/useGraphCommands.ts` | Graph mutations, revision synchronization and conflict handling. |
| `features/map/MapView.tsx` | deck.gl viewport lifecycle and graph rendering; traffic and preview layers live in dedicated hooks. |
| `features/flights/FlightPanel.tsx`, `FlightRow.tsx`, `useFlightPanelController.ts` | Catalogue composition, row presentation and catalogue workflows respectively. |
| `features/routes/` | Route-library filtering, coverage review, anomaly review, and batch actions. |
| `domain/properties.ts` and `domain/geometry.ts` | Shared editable-field validation and geometry calculations. |
| `styles/*.css` | Design tokens, legacy visual vocabulary, and React layout overrides. |

Features must not import `app/`. Shared `state/` modules must not import features
or application composition; these boundaries are checked by architecture tests.
There is no all-purpose workbench context or compatibility hook. Components
subscribe to individual Zustand fields and the queries they need. Named actions
coordinate editor selection, navigation, route inspection and map updates without
making consumers subscribe to unrelated state. Architecture tests prohibit broad
store subscriptions and enforce a 500-line limit for every TSX component; the
oversized-component allowlist is empty. Graph commands belong to the graph
feature. deck.gl viewport instances and layer refs stay isolated inside map hooks.

Server snapshots belong to TanStack Query. Workbench state has an infinite stale
time because graph commands explicitly refresh it. Other queries default to a
30-second stale time; revision-keyed diagnostics may opt into infinite freshness.
Queries do not automatically retry or refetch on focus by default. Matching
progress polls while active; map geometry has its own bounded loading and retry
lifecycle, which continues after task completion.

Supporting flights use the ordinary flight catalogue query with a fixed `route_id`,
shared flight cells, sorting and pagination, without filter controls. The sidebar
uses its own page/sort state; comparison selection stays keyed by flight and survives
page/sort changes. Automatic comparison uses an independent first-page catalogue
query sorted by start time descending with a page size of five. There is no separate
supporting-flight API, cache namespace or ordering rule.

Graph commands are serialized per QueryClient. Each command reads the current
cached revision and waits for a fresh `/api/state` before releasing the command
lock. Preview confirmations keep their explicit preview revision. A 409 cancels
the active selection/preview and refreshes state. If refresh fails, the snapshot
remains stale so another command must reload it before editing.

| Mutation | Query refresh / invalidation |
|---|---|
| Graph edit, undo, save | Workbench state, awaited before the next command |
| Match completion | Flight catalogues and details; geometry retries independently |
| Stand update | Flight catalogues and the changed flight's details |
| Match issue update | Replace issue collection; invalidate flight catalogues and routes |
| Route review / import | Route queries |

Flight details are keyed by flight, observation page and field mode. Session
restoration remains a workflow hook: it reads optional browser storage, validates
saved keys through Query, then restores map entries without replacing user edits.

Shared workflows live in focused hooks rather than duplicated panel controllers:

- `features/map/mapEntries.ts` and `useMapEntries.ts` share geometry queries and
  entry construction, preserving each caller's trajectory/path visibility.
- `useMapBatchLoader.ts` serves lists and inspection panels. It uses chunked batch geometry
  requests, keeps successful entries when others fail, and reports actual
  loaded/failed counts. More than 50 entries require confirmation, rather than
  silently truncating the selection. Cancellation stops further scheduling and
  prevents late results from reaching the map; shared Query reads retain their
  own cache lifetime.
- `useMatchIssueMutation.ts` shares add/remove issue mutations, cache replacement
  and invalidation across the catalogue and map sidebar.
- `features/shared/useFilteredSelection.ts` shares cross-page selection. Queries
  are keyed by filters and the catalogue's Query snapshot; newer intent, changed
  filters and unmounting invalidate older selection requests. Feature-specific
  filter and selectable-row rules stay in their controllers.
- `usePageRecovery.ts` validates pagination bounds before recovering an invalid
  page. Map tooltips share HTML escaping in `mapFormatting.ts`.

## API contract generation

API contract ownership is moving to Pydantic request and response models.
FastAPI exports separate OpenAPI documents for graph-editing and flight modes,
because each runtime mode deliberately exposes a different route set. New or
changed API shapes must originate in Pydantic rather than in frontend types.

Regenerate the committed OpenAPI documents and TypeScript declarations after
changing an API model or route:

```powershell
pnpm --dir frontend/workbench contracts:generate
```

Generated files under `openapi/` and `src/api/generated/` must be committed and
must not be edited by hand. Check for contract drift with:

```powershell
pnpm --dir frontend/workbench contracts:check
```

`src/api/types.ts` remains a temporary compatibility layer while endpoints are
migrated to generated schemas; existing untyped response shapes remain visible
as `unknown` until their Pydantic response DTO is introduced.

## Regression checks

Build the frontend before running the browser suite:

```powershell
pnpm --dir frontend/workbench test:unit
pnpm --dir frontend/workbench test:state
pnpm --dir frontend/workbench test:browser
```

Unit tests cover editable property validation, geometry, graph-command revision
and conflict handling, cache isolation, bounded asynchronous loading, independent
client-state transitions, panel exclusivity and page-step ownership. They
use Node.js with native TypeScript type stripping.

`test:state` starts a temporary Vite server on port 8893 and uses mocked APIs in
a browser harness. It exercises production hooks under StrictMode, including
out-of-order detail responses, observation queries, geometry retries after
match completion, React subscription isolation, filtered-selection races, and
large/partially failed/cancelled map batches. It requires no database or Python
backend.

The full `test:browser` suite uses the project Python environment to start
isolated graph and flight fixtures on
ports 8891 and 8892, with headless Edge on Windows. They cover mode separation,
editing and undo, flight filters, selection, matching, and map/detail navigation.
Failed runs retain traces in the ignored
`frontend/workbench/test-results` directory.

## Design-system governance

UI changes follow [the design specification](../../docs/workbench/workbench-design-system.md)
and [frontend agent rules](AGENTS.md). Public tokens, primitives and state contracts
are the default implementation path; temporary deviations belong in
[the checked exception registry](design-exceptions.json).

Run `pnpm --dir frontend/workbench design:check` and
`pnpm --dir frontend/workbench test:design` from the repository root alongside
lint, unit tests, build and architecture checks. The
[Design system gate](../../.github/workflows/design-system.yml) runs these checks
on PRs and pushes. Repository administrators must mark this job as required in
branch protection to block merges; committing the workflow does not set that
remote policy.

Batch additions to the map use the flight and route batch geometry endpoints in chunks.
The shared loader preserves partial successes, reports progress, and discards cancelled results.
Single-item map actions continue to use the individual geometry loaders.

Flight catalogues and the supporting sidebar share `useFlightCatalogue`: page failures
retain the successful page through a passive Query observer, and selecting the failed
page retries its read. Only successful query parameters are retained outside Query; changing
filters, route, page size or sort prevents fallback to a different query scope.
Flight rows and retained-detail summaries render issue flags from catalogue projections;
issue mutations invalidate both catalogue and detail queries. Comparison labels use the
flight number carried by both individual and compact geometry responses, so selecting
older flights does not depend on the latest-five catalogue query.
