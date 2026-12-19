# Frontend design-system rules

These rules supplement the repository root `AGENTS.md` for this directory and all descendants.

## Read before changing UI

- Read [the workbench design specification](../../docs/workbench/workbench-design-system.md). It defines state semantics, overlays, tables, controls, map labels, verification, and exception policy.
- Find the relevant token in `src/styles/index.css`, public primitive in `src/components/ui/`, and domain presentation in `src/domain/` before implementing a visual change.
- Keep business behavior intact unless the user explicitly requests a behavior change. Visual cleanup must not rewrite selection, retention, requests, shortcuts, navigation, map picking, numbering preview, or N-toggle behavior.

## Required implementation path

- Reuse public components and semantic props. If an API is missing, extend the public primitive and migrate affected callers; do not fork a page-specific version.
- Items declare `workbench-state-item`, `data-current`, and `data-highlighted`. Controls declare `active`, native `disabled`, and accessible state where appropriate. Checked, retained, and on-map are not current-row states.
- Use `StatusBadge` with domain status presentations; `IconActionButton` for icon-only actions, with `inline` for inline geometry; `InlineEditTrigger` for editable table cells.
- Tables declare column `kind` and `actionSlots`; use the shared header, container, footer, and action-cell primitives. Use 0 slots for tables without actions.
- Use shared filter/layout/surface components, segmented items, and popover padding props. Do not override public role geometry, typography, colors, shadows, or state overlays from feature code. Ordinary layout widths, flex/grid, truncation and outer spacing remain local responsibilities.
- Map labels consume the shared CSS resolver and layout; subscribe to style changes rather than resolving computed styles every frame. CSSOM-only edits must explicitly invalidate the shared cache.
- Change public variables/contracts, their documentation, affected consumers and relevant checks together. Do not duplicate palettes, status maps, table sizing formulas or theme caches.

## Acceptance and exceptions

- Run `design:check`, `lint`, `test:unit`, `build`, and `test:design` through `pnpm --dir frontend/workbench` from the repository root. Run the root architecture test using the existing virtual environment; add relevant business browser tests when interactions may be affected.
- `design:check` is also included in unit tests. Do not weaken assertions, disable rules, use dynamic props to conceal violations, or move code out of scope to pass it.
- Temporary exceptions live only in [design-exceptions.json](design-exceptions.json). They need an exact rule/file/anchor, reason, owner, dates and removal condition; at most 90 days. Expired, unused and ambiguous entries fail CI. Fix or extend the public API first; document any necessary exception in the change description.
- Preserve existing in-progress changes. Report checks actually run and any remaining limitations. A locally passing workflow is not evidence that GitHub branch protection is enabled.
