# Project Agent Rules

## Domain Ownership and PEK

PEK is a source of business knowledge. Project rules can evolve beyond the historical implementation. Apply the following guidance per workflow or rule, including its input selection and downstream use. See [domain architecture](docs/surface-enrichment/domain-architecture.md).

- **Porting.** For new ports or unresolved historical behavior, trace the applicable entry point, preprocessing, callers and final decision in `src/PEK_202407_12_portable/`. Cite the original file and function or lines for the rule. Keep differing workflows separate. Prefer direct ports with thin adapters. Verify representative decisions, reasons and boundaries on equivalent inputs. The archive is read-only and must never be a runtime or test dependency.
- **Acceptance.** Reuse existing domain documentation, regression cases and frozen evidence. Record the scope, expected behavior, relevant evidence and any agreed differences or gaps. A completed port alone does not establish acceptance for every rule. If a historical question remains open, identify the affected rule and continue independent work.
- **Project-owned rules.** Once a workflow has an accepted project contract, use that contract, tests and operational evidence. Routine work needs no fresh archive review. Revisit the source only for historical reproduction or an unresolved question about its behavior. Project-owned rules may replace historical heuristics when evidence supports the change.
- **Refactoring and optimization.** Preserve observable project behavior. Check the affected inputs, units, missing values, order, tie-breaking, candidate pools, fallback decisions, reasons and grades. Keep diagnostics, sample tiers, admission and publication distinct. Add focused tests for uncovered boundaries as each module changes. Compare individual outcomes, distinguish input or geometry differences, and disclose verification gaps. No repository-wide fidelity audit is required.
- **Business changes.** Separate intentional behavior changes from structural edits. Document the current rule, proposed change, rationale, affected population and validation results. Obtain user agreement for changes to business semantics or scope unless already authorized. This includes new filters in readers, SQL or adapters, changing a flag into a veto, and correcting suspected historical defects. No extra approval is needed solely because an accepted rule differs from PEK.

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

The root application owns src/adsb_cli and src/airport_workbench. Data preparation lives in projects/adsb-processing/src/adsb_processing and must never import the root applications. Import its domains as adsb_processing.<domain>.

All changes must preserve the 4-layer unidirectional architecture (enforced by `tests/test_architecture.py`):

- **L0 Infrastructure (`db`, `config`, `utils`)**: Generic connection/config/utility helpers only; no business domain or web framework imports.
- **L1 Core Domain (`airport_surface`, `flight`, `path_map`, `route_library`)**:
  - `airport_surface` and `path_map` are pure domain/algorithm packages and must never import `fastapi`, `psycopg`, `duckdb`, or `airport_workbench`.
  - Keep path-intrinsic topology logic on `path_map.Path` (`od`, `trim_runway_edges`, `closed_loop`/`reversals`, `to_record`) and reuse it from `matcher`, `batch`, and `route_library`; do not duplicate runway-interface/endpoint parsing in callers, and keep `Path` decoupled from `Flight` and cross-path caches.
  - `flight` and `route_library` depend on `db` only (never import each other).
- **Surface enrichment (`surface_enrichment`)**:
  - Keep physical matching and route import in `match_pipeline`. Surface enrichment may use the matching pipeline, which must remain independent of enrichment.
  - Keep `flight.timing` algorithms independent of readers and stores. Share event and persistence row types via `flight.timing.models`.
  - Production builds and writeback must not import diagnostics or rehearsals. Keep pure airport geometry in `airport_surface` as it is extracted. Keep cross-domain assembly and elevation in `surface_enrichment.shared`, turnaround screening in `turnaround.screening` and runway checks in `recovery.evidence`.
- **PEK algorithm isolation (`pek_legacy`)**:
  - Keep direct ports and private feature engineering in `projects/adsb-processing/src/adsb_processing/pek_legacy/<domain>/`. Keep project-owned contracts and domain rules in the appropriate L1 package. Migrate a legacy implementation only when its project contract and regression evidence are clear. Preserve dependency boundaries and keep behavioral improvements separate from relocation. Never import the portable archive.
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

- **Zero-error baseline**: Keep `ty check src projects/adsb-processing/src` (configured via `[tool.ty.src]` in `pyproject.toml`) and `ruff check` clean on touched Python modules.
- **Name instead of nest**: When a type grows beyond two levels of nesting, extract a Python 3.12+ `type Alias = ...`, `dataclass`, or `TypedDict` instead of writing deeply nested generic types.
- **Avoid type gymnastics**: Do not write convoluted type-level metaprogramming just to satisfy the checker; at dynamic boundaries (e.g. `pandas`, `networkx`, or untyped third-party stubs), isolate with an explicit local annotation, `cast`, or small `Protocol` rather than disabling checks globally.
- **Transparent signatures**: Do not use decorators that implicitly add or mutate public function parameters; declare parameters explicitly and share lock/validation boilerplate via context managers so IDE completion and static analysis stay aligned.
- **Narrow before ignoring**: For `T | None` or union types, prefer explicit narrowing (`if x is None`, `isinstance(...)`, or `assert` for proven invariants) over `# type: ignore`.
