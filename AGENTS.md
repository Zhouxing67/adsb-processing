# Project Agent Rules

## PEK Business Logic Fidelity

These rules apply to all work that ports, adapts, refactors or optimizes PEK behavior, including upstream data selection and downstream use of algorithm results.

- **Use the original PEK execution path as the business baseline.** Trace the relevant entry point, callers, preprocessing and final decision in `src/PEK_202407_12_portable/`. Cite the original file and function or line range for each rule changed. Existing project code, tests, roadmaps and audit findings do not authorize deviations. If original workflows differ, identify the applicable workflow and keep their rules separate.
- **Prefer direct ports with thin adapters.** Preserve the original decision code and private feature engineering in `src/pek_legacy/<domain>/`. Isolate file I/O, global state and environment dependencies. Keep project data access, geometry conversion, orchestration and persistence outside the port. If a direct port is infeasible, document why and verify equivalent behavior. Follow the isolation rules below. The portable archive is a read-only reference and must never become a runtime or test dependency.
- **Preserve decision semantics end to end.** Keep inputs, units, missing-value handling, comparison operators, thresholds, weights, candidate pools, grouping, ordering, tie-breaking, fallback order and confidence grades faithful to PEK. Keep sample tiers, diagnostic flags, admission, rejection and publication decisions distinct. Never turn a quality flag into a veto or add a filter in SQL, adapters or callers that changes the eligible population without explicit user approval.
- **Require explicit user approval for business deviations.** This includes stricter safeguards, relaxed criteria and fixes for suspected PEK defects. Record the original source and behavior, proposed change, reason, expected impact and user decision in the relevant domain documentation. If the source is ambiguous or unavailable, flag the unresolved decision and continue independent work. Do not invent a default or silently adopt an existing project deviation.
- **Verify against PEK behavior on equivalent inputs.** Use focused regression cases with expected results derived from the original implementation or frozen evidence. Check individual decisions, rejection reasons and boundary cases where applicable. Aggregate counts alone cannot establish equivalence. Distinguish differences in input data or graph geometry from algorithm changes. Report any unverified behavior.

## Running Tests (Windows / Sandbox)

- Do **not** run `uv run pytest` inside the sandbox. `uv run` may attempt network checks, environment syncing, or external cache access that can stall in a restricted sandbox.
- Always invoke the virtual environment directly to run tests:
  - Single or targeted tests (preferred after focused edits):
    `.venv\Scripts\python.exe -m pytest -q tests/<test_file>.py`
  - Full test suite:
    `.venv\Scripts\python.exe -m pytest -q`
  - If `uv` is explicitly required, pass `--offline --no-sync`:
    `uv run --offline --no-sync pytest -q`
- Do **not** start long-running servers (such as `uvicorn` or `tests/browser_fixture.py`) inside a normal test command without terminating them in the same command; leftover child processes keep stdout/stderr pipes open and cause the agent to wait indefinitely.
- `pytest-timeout` is configured in `pyproject.toml` (`timeout = 60`). If a specific test legitimately needs more time, override it explicitly with `--timeout=<seconds>` rather than disabling timeouts globally.
- If a PowerShell test command finishes execution on Windows but appears to hang waiting for EOF, retry via `cmd /c .venv\Scripts\python.exe -m pytest -q ...`.

## Architecture Boundaries & Development Paradigms

All changes must preserve the 4-layer unidirectional architecture (enforced by `tests/test_architecture.py`):

- **L0 Infrastructure (`db`, `config`, `utils`)**: Generic connection/config/utility helpers only; no business domain or web framework imports.
- **L1 Core Domain (`airport_surface`, `flight`, `path_map`, `route_library`)**:
  - `airport_surface` and `path_map` are pure domain/algorithm packages and must never import `fastapi`, `psycopg`, `duckdb`, or `airport_workbench`.
  - Keep path-intrinsic topology logic on `path_map.Path` (`od`, `trim_runway_edges`, `closed_loop`/`reversals`, `to_record`) and reuse it from `matcher`, `batch`, and `route_library`; do not duplicate runway-interface/endpoint parsing in callers, and keep `Path` decoupled from `Flight` and cross-path caches.
  - `flight` and `route_library` depend on `db` only (never import each other).
- **Surface enrichment (`surface_enrichment`)**:
  - Keep physical matching and route import in `match_pipeline`. Surface enrichment may use the matching pipeline, which must remain independent of enrichment.
  - Keep `flight.timing` algorithms independent of readers and stores. Share event and persistence row types via `flight.timing.models`.
  - Production builds and writeback must not import diagnostics or rehearsals. Share geometry and elevation via `surface_enrichment.shared`, turnaround screening via `turnaround.screening` and runway checks via `recovery.evidence`.
- **PEK algorithm isolation (`pek_legacy`)**:
  - Put directly ported implementations and their private feature engineering under `src/pek_legacy/<domain>/`. Keep project-owned contracts and independently implemented domain rules in L1. Never import the portable archive.
  - L1 must not import `pek_legacy`. Only the designated `surface_enrichment` adapters may call it (`timing/prediction.py`, `turnaround/adapter.py`, `reference/adapter.py` and `inference/adapter.py`). Register new adapters in `tests/test_architecture.py`. Scripts call project entry points.
  - Keep database access, transaction handling and persistence in project code. The algorithm package takes in-memory values only. Keep pandas frames and model imports internal. Preserve behavior with regression tests when replacing an implementation.
- **L2 Application / Workbench (`airport_workbench`)**:
  - Organize by domain subpackages (`shared/`, `graph/`, `routes/`, `flights/`) with top-level thin wiring (`app.py`, `server.py`, `frontend.py`, `__init__.py`).
  - Preserve unidirectional subpackage boundaries (enforced by `tests/test_architecture.py`): `shared` ← `graph`, `shared` ← `routes` ← `flights`; keep `graph` isolated from `flights`/`routes`, and keep `routes` decoupled from `FlightWorkbench`.
  - Any backend API/DTO change must regenerate `frontend/workbench/openapi/*.json` and `frontend/workbench/src/api/generated/*.ts`.
- **L3 Frontend (`frontend/workbench/src/`)**:
  - Layering: `components/ui/` ← `domain/` (shared palettes/labels/geometry) ← `api/` (sole `fetch` & generated types) ← `features/<domain>/` ← `app/`.
  - Never call `fetch()` directly outside `src/api/client.ts`; never duplicate color palettes or status label maps across components.
  - Keep `pnpm --dir frontend/workbench lint` clean; React hooks must satisfy `rules-of-hooks` and `exhaustive-deps` without blanket disables.
  - Keep workspace layout, rail, and split-view state transitions in `app/useWorkspaceLayout.ts`; keep draggable main-view tab rendering in `features/layout/WorkspaceFooter.tsx`.
  - New server-state queries must use TanStack Query with centralized query keys; do not add manual `useEffect + api.*` loading state or version-counter refresh actions.
  - Keep high-frequency shared client state in focused Zustand stores with selector-based subscriptions; do not add it back to `WorkbenchContext` or duplicate `mapLayerCollection.ts` transition logic.
  - UI changes must also follow [frontend agent rules](frontend/workbench/AGENTS.md) and [the workbench design specification](docs/workbench/workbench-design-system.md); run the design contract and browser gates, and register only exact, expiring exceptions.
  - **Shadcn & Design-System Discipline** (enforced by `tests/test_architecture.py`):
    - Always compose UI from `src/components/ui/` primitives (`Button`, `Table`, `Card`, `Label`, `Alert`, `Toggle`, `Empty`, `Spinner`, etc.) and `workbench-shell.tsx` (`ViewHeader`, `FilterBar`, `DataTableContainer`, `PaginationFooter`, `PopoverFooter`, `InlineEditTrigger`, `IconActionButton`); never hand-roll raw `<table>`, `<label>`, `<input>`, `<select>`, `<textarea>`, or `<button>` in `app/` or `features/`.
    - Every data-table view must use `ViewHeader`, `DataTableContainer`, and `PaginationFooter` (never wrap `<Table>` in Radix `ScrollArea`).
    - Use semantic CSS tokens (`bg-primary`, `bg-muted`, `bg-accent`, `text-accent-amber`, `text-accent-teal`, `text-foreground`, `border-border`) from `src/styles/index.css` (Slate + 3-color semantic accents: cobalt `#1d5fa7`, amber `#c86428`, teal `#147a6e`); never introduce off-theme `zinc-*`/`gray-*`/`violet-*` classes or fragmented arbitrary font sizes (`text-[10px]`/`text-[12px]`/`text-[14px]`).
    - Use `InlineEditTrigger` for inline-editable table cells and `IconActionButton` for icon-only actions (enforcing `aria-label` + shadcn `Tooltip`).
  - **UI Copywriting Discipline (Restrained, Minimalist Style)**:
    - Keep all frontend UI text concise, restrained, and austere; let layout, icons, and visual hierarchy communicate functionality rather than explaining it in prose.
    - Never add parenthetical over-explanations (e.g. `无底图（精细编辑）` → `无底图`), redundant legend prefixes (`虚线＝原始轨迹` → `原始轨迹`), marketing/hype phrasing (`一键驳回` → `全部驳回`), or multi-line instructional subtitles inside menus, popovers, and tooltips.
    - Avoid centered-dot-separated UI copy such as `010 · 路径推断`. Show independent values in separate fields or badges, and express related facts or instructions in natural language.
    - Keep tooltips to a crisp action label plus optional shortcut (e.g. `通过 (V)`), and keep empty states and status messages short and factual.
    - Preserve hard factual data (counts, physical thresholds/units, keyboard shortcuts) and brief factual consequence statements in destructive confirmation dialogs.
  - Keep individual `.tsx` components at ≤ 500 non-blank source lines; temporary exceptions live in `OVERSIZED_FRONTEND_COMPONENT_ALLOWLIST` and must be removed as each component is split.
- **Database DDL Single Source of Truth**:
  - All PostgreSQL `CREATE TABLE` / `CREATE INDEX` / schema DDL lives exclusively in `sql/schema/`.
  - Python repositories and scripts perform CRUD/DML only (fail fast if a table is missing; tests apply `sql/schema/create_core_tables.sql` via `flight_database_fixture.apply_core_schema()`).
  - Never access private `._database` attributes from outside repository classes.

## Python Type Annotation Conventions

- **Zero-error baseline**: Keep `ty check src` (configured via `[tool.ty.src]` in `pyproject.toml`) and `ruff check` clean on touched Python modules.
- **Name instead of nest**: When a type grows beyond two levels of nesting, extract a Python 3.12+ `type Alias = ...`, `dataclass`, or `TypedDict` instead of writing deeply nested generic types.
- **Avoid type gymnastics**: Do not write convoluted type-level metaprogramming just to satisfy the checker; at dynamic boundaries (e.g. `pandas`, `networkx`, or untyped third-party stubs), isolate with an explicit local annotation, `cast`, or small `Protocol` rather than disabling checks globally.
- **Transparent signatures**: Do not use decorators that implicitly add or mutate public function parameters; declare parameters explicitly and share lock/validation boilerplate via context managers so IDE completion and static analysis stay aligned.
- **Narrow before ignoring**: For `T | None` or union types, prefer explicit narrowing (`if x is None`, `isinstance(...)`, or `assert` for proven invariants) over `# type: ignore`.
