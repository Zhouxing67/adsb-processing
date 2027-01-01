"""Architecture fitness tests enforcing package boundaries and coding paradigms."""

from __future__ import annotations

import ast
import re
import sys
import tomllib
from collections.abc import Iterator
from importlib.util import resolve_name
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "src"
CORE_SRC = ROOT / "projects" / "adsb-processing" / "src"
CORE_DIR = CORE_SRC / "adsb_processing"
RESEARCH_SRC = ROOT / "packages" / "research-data" / "src"
TAXI_SRC = ROOT / "projects" / "taxi-prediction" / "src"
SCRIPTS_DIR = ROOT / "scripts"
FRONTEND_SRC = ROOT / "frontend" / "workbench" / "src"
PEK_ARCHIVES = {"PEK_202407_12_portable", "PEK202407-12"}

ALLOWED_PACKAGE_DEPS: dict[str, set[str]] = {
    "utils": set(),
    "db": set(),
    "config": set(),
    "airport_surface": {"utils"},
    "flight": {"db", "utils"},
    "path_map": {"airport_surface", "flight", "utils"},
    "route_library": {"airport_surface", "db", "path_map"},
    "pek_legacy": {"flight"},
    "match_pipeline": {"airport_surface", "flight", "path_map", "route_library"},
    "research_export": {"airport_surface", "db", "flight"},
    "surface_enrichment": {
        "utils",
        "airport_surface",
        "db",
        "flight",
        "match_pipeline",
        "path_map",
        "pek_legacy",
        "route_library",
    },
    "airport_workbench": {
        "airport_surface",
        "db",
        "flight",
        "match_pipeline",
        "path_map",
        "route_library",
        "utils",
    },
    "adsb_cli": {
        "research_export",
        "airport_surface",
        "airport_workbench",
        "config",
        "db",
        "flight",
        "match_pipeline",
        "path_map",
        "route_library",
        "surface_enrichment",
        "utils",
    },
}

PURE_DOMAIN_PACKAGES = {"airport_surface", "path_map", "pek_legacy"}
FORBIDDEN_IN_PURE_DOMAIN = {"fastapi", "starlette", "uvicorn", "duckdb", "psycopg", "sqlalchemy"}

MAX_FRONTEND_COMPONENT_LINES = 500
OVERSIZED_FRONTEND_COMPONENT_ALLOWLIST: set[str] = set()


def _source_root(path: Path) -> Path:
    if path.is_relative_to(TAXI_SRC):
        return TAXI_SRC
    if path.is_relative_to(RESEARCH_SRC):
        return RESEARCH_SRC
    if path.is_relative_to(CORE_SRC):
        return CORE_SRC
    return SRC_DIR if path.is_relative_to(SRC_DIR) else ROOT


def _logical_name(module: str) -> str:
    return module.removeprefix("adsb_processing.")


def _module_imports(path: Path) -> set[str]:
    """Resolve relative imports and keep the domain visible below the core namespace."""
    package = ".".join(path.parent.relative_to(_source_root(path)).parts)
    imports: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = resolve_name("." * node.level + (node.module or ""), package)
            imports.add(module)
            imports.update(f"{module}.{alias.name}" for alias in node.names)
    return {_logical_name(name) for name in imports}


def _imported_top_modules(path: Path) -> set[str]:
    return {name.split(".")[0] for name in _module_imports(path)}


def _packages(root: Path) -> set[str]:
    return {
        path.name for path in root.iterdir()
        if path.is_dir() and not path.name.startswith("_")
        and path.name not in PEK_ARCHIVES and any(path.rglob("*.py"))
    }


def _business_files(*, scripts: bool = True) -> Iterator[Path]:
    roots = (CORE_DIR, SRC_DIR, SCRIPTS_DIR) if scripts else (CORE_DIR, SRC_DIR)
    for root in roots:
        for path in root.rglob("*.py"):
            if path.relative_to(root).parts[0] not in PEK_ARCHIVES:
                yield path


def test_research_data_is_standalone():
    assert _packages(RESEARCH_SRC) == {"research_data"}
    allowed = sys.stdlib_module_names | {"research_data", "pyarrow"}
    for path in RESEARCH_SRC.rglob("*.py"):
        unexpected = _imported_top_modules(path) - allowed
        assert not unexpected, (path, unexpected)

    project = tomllib.loads((RESEARCH_SRC.parent / "pyproject.toml").read_text("utf-8"))
    dependencies = project["project"]["dependencies"]
    names = {re.split(r"[ ;<>=!~\[]", dep, maxsplit=1)[0] for dep in dependencies}
    assert names == {"pyarrow", "tzdata"}


def test_taxi_prediction_is_standalone():
    assert _packages(TAXI_SRC) == {"taxi_prediction"}
    allowed = sys.stdlib_module_names | {"taxi_prediction", "research_data", "pandas", "lightgbm"}
    for path in TAXI_SRC.rglob("*.py"):
        unexpected = _imported_top_modules(path) - allowed
        assert not unexpected, (path, unexpected)
    project = tomllib.loads((TAXI_SRC.parent / "pyproject.toml").read_text("utf-8"))
    assert set(project["tool"]["uv"]["sources"]) == {"research-data"}
    dependencies = project["project"]["dependencies"]
    names = {re.split(r"[ ;<>=!~\[]", dep, maxsplit=1)[0] for dep in dependencies}
    assert names == {"research-data", "pandas", "lightgbm"}


def test_no_legacy_top_level_imports():
    legacy = _packages(CORE_DIR) | {"cli"}
    for path in _business_files():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                names = {node.module.split(".")[0]}
            else:
                continue
            assert not names & legacy, (path, node.lineno, names & legacy)


def test_python_package_dependencies_are_acyclic_and_layered():
    apps = {"adsb_cli", "airport_workbench"}
    assert _packages(SRC_DIR) == apps
    assert _packages(CORE_SRC) == {"adsb_processing"}
    core = _packages(CORE_DIR)
    assert not core & apps
    packages = core | apps
    assert packages == set(ALLOWED_PACKAGE_DEPS), (
        f"Update ALLOWED_PACKAGE_DEPS for packages: {sorted(packages)}"
    )

    graph: dict[str, set[str]] = {pkg: set() for pkg in packages}
    violations: list[str] = []
    for py_file in _business_files(scripts=False):
        rel = py_file.relative_to(CORE_DIR if py_file.is_relative_to(CORE_DIR) else SRC_DIR)
        imported = _imported_top_modules(py_file)
        assert not imported & (PEK_ARCHIVES | {"taxi_prediction"}), rel
        if py_file.is_relative_to(CORE_DIR):
            if rel.parts[0] != "research_export":
                assert "research_data" not in imported, rel
            assert not imported & (apps | {"scripts", "fastapi", "uvicorn", "typer"}), rel
        if len(rel.parts) < 2:
            continue
        owner = rel.parts[0]
        if owner not in packages:
            continue
        if "pek_legacy" in imported and owner != "pek_legacy":
            if rel.as_posix() not in {
                "surface_enrichment/timing/prediction.py",
                "surface_enrichment/turnaround/adapter.py",
                "surface_enrichment/reference/adapter.py",
                "surface_enrichment/inference/adapter.py",
            }:
                violations.append(f"{rel} bypasses the PEK adapters")
        for target in imported & packages:
            if target == owner:
                continue
            graph[owner].add(target)
            if target not in ALLOWED_PACKAGE_DEPS[owner]:
                violations.append(f"{rel.as_posix()} imports forbidden package {target!r}")
        if owner in PURE_DOMAIN_PACKAGES:
            bad = imported & FORBIDDEN_IN_PURE_DOMAIN
            if bad:
                violations.append(f"{rel.as_posix()} imports web/db modules {sorted(bad)}")

    assert not violations, "Package boundary violations:\n" + "\n".join(violations)

    # Verify DAG (no cycles) via DFS
    visiting: set[str] = set()
    visited: set[str] = set()

    def dfs(node: str, trail: list[str]) -> None:
        visiting.add(node)
        for nxt in sorted(graph[node]):
            if nxt in visiting:
                raise AssertionError(f"Circular package dependency: {' -> '.join([*trail, nxt])}")
            if nxt not in visited:
                dfs(nxt, [*trail, nxt])
        visiting.remove(node)
        visited.add(node)

    for pkg in sorted(packages):
        if pkg not in visited:
            dfs(pkg, [pkg])


def test_pipeline_and_legacy_import_boundaries():
    """Orchestration uses connection abstractions. Algorithms use only in-memory types."""
    allowed = {
        "surface_enrichment": {
            "db": {"ConnectionProvider"},
            "db.connection": {"TransactionConnection"},
        },
        "pek_legacy": {
            "flight.timing.resolution": {"Estimates"},
            "flight.timing.models": {
                "Bin",
                "GroundPoint",
                "Proxy",
                "TimeFlight",
                "missing",
                "EventEstimate",
                "RunwayTimePoint",
            },
            "flight.turnaround": {"BlockEvidence", "Event", "XY"},
        },
    }
    for package, modules in allowed.items():
        root = "flight" if package == "pek_legacy" else "db"
        for path in (CORE_DIR / package).rglob("*.py"):
            parent = ".".join(path.parent.relative_to(CORE_SRC).parts)
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    assert all(_logical_name(n.name).split(".")[0] != root for n in node.names), (
                        path
                    )
                elif isinstance(node, ast.ImportFrom):
                    module = resolve_name("." * node.level + (node.module or ""), parent)
                    names = {n.name for n in node.names}
                    if module == "adsb_processing":
                        assert root not in names, path
                    module = _logical_name(module)
                    if module.split(".")[0] == root:
                        assert names <= modules.get(module, set()), (path, module, names)


def test_enrichment_production_code_does_not_import_diagnostics():
    diagnostics = {
        "surface_enrichment.timing.audit",
        "surface_enrichment.turnaround.preview",
        "surface_enrichment.recovery.runway",
        "surface_enrichment.recovery.rehearsal",
        "surface_enrichment.inference.evaluation",
    }
    for path in (CORE_DIR / "surface_enrichment").rglob("*.py"):
        module = ".".join(path.relative_to(CORE_DIR).with_suffix("").parts)
        if module not in diagnostics:
            assert not _module_imports(path) & diagnostics, path
    for name in ("build.py", "recover.py", "status.py"):
        path = SRC_DIR / "adsb_cli" / "surface" / name
        assert not _module_imports(path) & diagnostics, path
    for path in (SRC_DIR / "adsb_cli").rglob("*.py"):
        assert "scripts" not in _imported_top_modules(path), path
    for path in SCRIPTS_DIR.glob("*.py"):
        if path.name.startswith(("build_", "apply_")):
            assert not _module_imports(path) & diagnostics, path


def test_timing_algorithms_are_independent_of_persistence():
    for path in (CORE_DIR / "flight" / "timing").rglob("*.py"):
        if path.name not in {"reader.py", "store.py"}:
            imports = _module_imports(path)
            assert not imports & {"flight.timing.store", "flight.timing.reader"}, path
            assert not _imported_top_modules(path) & (FORBIDDEN_IN_PURE_DOMAIN | {"db"}), path


def test_scripts_use_the_project_adapter():
    for path in SCRIPTS_DIR.rglob("*.py"):
        assert not _imported_top_modules(path) & {"pek_legacy", *PEK_ARCHIVES}, path


ALLOWED_WORKBENCH_SUBPACKAGE_DEPS: dict[str, set[str]] = {
    "shared": set(),
    "graph": {"shared"},
    "routes": {"shared"},
    "flights": {"shared", "routes"},
}


def test_airport_workbench_subpackage_boundaries():
    """Enforce unidirectional subpackage dependencies inside src/airport_workbench/."""
    wb_dir = SRC_DIR / "airport_workbench"
    subpackages = {
        path.name
        for path in wb_dir.iterdir()
        if path.is_dir() and not path.name.startswith("_") and path.name != "web_dist"
    }
    assert subpackages == set(ALLOWED_WORKBENCH_SUBPACKAGE_DEPS), (
        f"Update ALLOWED_WORKBENCH_SUBPACKAGE_DEPS for subpackages: {sorted(subpackages)}"
    )

    violations: list[str] = []
    for py_file in wb_dir.rglob("*.py"):
        rel = py_file.relative_to(wb_dir)
        if len(rel.parts) < 2:
            continue
        owner = rel.parts[0]
        if owner not in subpackages:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            target: str | None = None
            if isinstance(node, ast.ImportFrom):
                if node.level == 2 and node.module:
                    target = node.module.split(".")[0]
                elif (
                    node.level == 0 and node.module and node.module.startswith("airport_workbench.")
                ):
                    parts = node.module.split(".")
                    if len(parts) >= 2:
                        target = parts[1]
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("airport_workbench."):
                        parts = alias.name.split(".")
                        if len(parts) >= 2:
                            target = parts[1]
            if target in subpackages and target != owner:
                if target not in ALLOWED_WORKBENCH_SUBPACKAGE_DEPS[owner]:
                    violations.append(
                        f"airport_workbench/{rel.as_posix()} imports forbidden "
                        f"subpackage {target!r}"
                    )
    assert not violations, "airport_workbench subpackage boundary violations:\n" + "\n".join(
        violations
    )


def test_no_ddl_create_table_in_python_source():
    """Enforce Paradigm 1: all PostgreSQL table DDL lives in sql/schema/, Python only does CRUD."""
    pattern = re.compile(r"\bCREATE\s+(?:OR\s+REPLACE\s+)?TABLE\b", re.IGNORECASE)
    offenders: list[str] = []
    for py_file in _business_files():
        if py_file.name == "export_workbench_openapi.py":
            continue
        text = py_file.read_text(encoding="utf-8")
        if pattern.search(text):
            offenders.append(py_file.relative_to(ROOT).as_posix())
    assert not offenders, (
        "DDL CREATE TABLE must live in sql/schema/ only, not Python:\n" + "\n".join(offenders)
    )


def test_no_private_database_attribute_penetration():
    """Callers outside flight/ and route_library/ must not reach into ._database."""
    offenders: list[str] = []
    for py_file in _business_files():
        rel = py_file.relative_to(ROOT).as_posix()
        if py_file.is_relative_to(CORE_DIR) and py_file.relative_to(CORE_DIR).parts[0] in {
            "flight",
            "route_library",
        }:
            continue
        if "._database" in py_file.read_text(encoding="utf-8"):
            offenders.append(rel)
    assert not offenders, "Private ._database access outside repositories:\n" + "\n".join(offenders)


def test_frontend_components_never_call_raw_fetch():
    """All frontend HTTP calls must go through src/api/client.ts."""
    offenders: list[str] = []
    fetch_call = re.compile(r"\bfetch\s*\(")
    for ts_file in FRONTEND_SRC.rglob("*.ts*"):
        rel = ts_file.relative_to(FRONTEND_SRC).as_posix()
        if rel == "api/client.ts" or rel.startswith("api/generated/"):
            continue
        if fetch_call.search(ts_file.read_text(encoding="utf-8")):
            offenders.append(rel)
    assert not offenders, "Direct fetch() outside src/api/client.ts:\n" + "\n".join(offenders)


def test_frontend_features_and_shared_state_do_not_depend_on_app():
    """Application composition sits above features and shared client state."""
    imports = re.compile(r"(?:\bfrom\s*|\bimport\s*\(\s*)['\"]([^'\"]+)['\"]")
    forbidden = {
        "features": {"app"},
        "state": {"app", "features"},
        "api": {"app", "features", "state"},
        "domain": {"api", "app", "features", "state"},
    }
    offenders: list[str] = []
    for ts_file in FRONTEND_SRC.rglob("*.ts*"):
        rel = ts_file.relative_to(FRONTEND_SRC)
        blocked = forbidden.get(rel.parts[0], set())
        for specifier in imports.findall(ts_file.read_text(encoding="utf-8")):
            if specifier.startswith("@/"):
                target = FRONTEND_SRC / specifier[2:]
            elif specifier.startswith("."):
                target = (ts_file.parent / specifier).resolve()
            else:
                continue
            target_rel = target.relative_to(FRONTEND_SRC)
            if target_rel.parts[0] in blocked:
                offenders.append(f"{rel.as_posix()} -> {specifier}")
    assert not offenders, "Frontend dependency direction violated:\n" + "\n".join(offenders)


def test_frontend_client_state_subscriptions_are_explicit():
    """Do not rebuild the all-purpose workbench context or subscribe to entire stores."""
    broad_subscription = re.compile(
        r"\b(?:useWorkbench|useWorkbenchUi)\s*\("
        r"|\buse(?:Editor|Navigation|RouteInspection|Observation|MapLayer|MatchSelection|Status)Store\s*\(\s*\)"
    )
    offenders: list[str] = []
    for ts_file in FRONTEND_SRC.rglob("*.ts*"):
        if broad_subscription.search(ts_file.read_text(encoding="utf-8")):
            offenders.append(ts_file.relative_to(FRONTEND_SRC).as_posix())
    assert not offenders, "Broad frontend state subscription:\n" + "\n".join(offenders)


def test_frontend_components_stay_focused():
    """Keep TSX components within 500 non-blank source lines, except known split targets."""
    oversized: list[str] = []
    stale_allowlist: list[str] = []

    for tsx_file in FRONTEND_SRC.rglob("*.tsx"):
        rel = tsx_file.relative_to(FRONTEND_SRC).as_posix()
        line_count = sum(
            bool(line.strip()) for line in tsx_file.read_text(encoding="utf-8").splitlines()
        )
        if line_count > MAX_FRONTEND_COMPONENT_LINES:
            if rel not in OVERSIZED_FRONTEND_COMPONENT_ALLOWLIST:
                oversized.append(f"{rel}: {line_count} lines")
        elif rel in OVERSIZED_FRONTEND_COMPONENT_ALLOWLIST:
            stale_allowlist.append(f"{rel}: {line_count} lines")

    assert not oversized, (
        f"Frontend components must not exceed {MAX_FRONTEND_COMPONENT_LINES} non-blank lines:\n"
        + "\n".join(oversized)
    )
    assert not stale_allowlist, (
        "Remove components at or below the limit from "
        "OVERSIZED_FRONTEND_COMPONENT_ALLOWLIST:\n" + "\n".join(stale_allowlist)
    )


def test_frontend_palettes_live_only_in_domain_palette():
    """Color palettes must have a single source of truth in src/domain/palette.ts."""
    offenders: list[str] = []
    for ts_file in FRONTEND_SRC.rglob("*.ts*"):
        rel = ts_file.relative_to(FRONTEND_SRC).as_posix()
        if rel == "domain/palette.ts" or rel.startswith("api/generated/"):
            continue
        text = ts_file.read_text(encoding="utf-8")
        if "#0072B2" in text or "#7C3AED" in text:
            offenders.append(rel)
    assert not offenders, (
        "Duplicated palette hex codes outside src/domain/palette.ts:\n" + "\n".join(offenders)
    )


def test_frontend_uses_shadcn_primitives_not_raw_html():
    """App and feature components must use src/components/ui/ primitives instead of raw HTML."""
    forbidden_tags = ("button", "table", "label", "input", "select", "textarea")
    tag_pattern = re.compile(r"<(" + "|".join(forbidden_tags) + r")\b")
    icon_button = re.compile(r'<Button\b(?:(?!</?Button\b)[\s\S])*?\bsize="icon(?:-xs|-sm)?"')
    offenders: list[str] = []

    for tsx_file in FRONTEND_SRC.rglob("*.tsx"):
        rel = tsx_file.relative_to(FRONTEND_SRC).as_posix()
        if rel.startswith("components/ui/"):
            continue
        text = tsx_file.read_text(encoding="utf-8")
        bad_tags = sorted(set(tag_pattern.findall(text)))
        if bad_tags:
            offenders.append(f"{rel}: raw HTML tag(s) {bad_tags}")
        if icon_button.search(text):
            offenders.append(f"{rel}: use IconActionButton for icon-only buttons")

    assert not offenders, "Non-shadcn raw HTML controls found:\n" + "\n".join(offenders)


def test_frontend_respects_slate_tokens_and_typography():
    """Prevent off-theme gray/accent color classes and fragmented arbitrary font sizes."""
    off_theme_colors = re.compile(
        r"\b(?:bg|text|border|ring)-(?:zinc|gray|neutral|stone|violet|purple)(?:-\d+)?(?:/\d+)?"
    )
    bad_font_sizes = re.compile(r"\btext-\[(?:10|12|14)px\]")
    offenders: list[str] = []

    for tsx_file in FRONTEND_SRC.rglob("*.tsx"):
        rel = tsx_file.relative_to(FRONTEND_SRC).as_posix()
        text = tsx_file.read_text(encoding="utf-8")
        bad_colors = sorted(set(off_theme_colors.findall(text)))
        if bad_colors:
            offenders.append(f"{rel}: off-theme color classes {bad_colors}")
        bad_sizes = sorted(set(bad_font_sizes.findall(text)))
        if bad_sizes:
            offenders.append(f"{rel}: fragmented font sizes {bad_sizes}")

    assert not offenders, "Design token / typography drift detected:\n" + "\n".join(offenders)


def test_frontend_table_views_share_workbench_shell():
    """Every feature view rendering a data <Table> must use the shared workbench-shell layout."""
    required_shell_parts = ("ViewHeader", "DataTableContainer", "PaginationFooter")
    offenders: list[str] = []

    for tsx_file in (FRONTEND_SRC / "features").rglob("*.tsx"):
        rel = tsx_file.relative_to(FRONTEND_SRC).as_posix()
        text = tsx_file.read_text(encoding="utf-8")
        if not re.search(r"<Table(?:\s|>)", text):
            continue
        missing = [part for part in required_shell_parts if part not in text]
        if missing:
            offenders.append(f"{rel}: missing workbench-shell primitive(s) {missing}")

    assert not offenders, "Table view shell inconsistency:\n" + "\n".join(offenders)


def test_frontend_global_keyboard_shortcuts_are_centralized():
    """TanStack Hotkeys owns global keydown listeners."""
    global_keydown = re.compile(r"\b(?:window|document)\.addEventListener\s*\(\s*['\"]keydown['\"]")
    offenders: list[str] = []

    for ts_file in FRONTEND_SRC.rglob("*.ts*"):
        rel = ts_file.relative_to(FRONTEND_SRC).as_posix()
        if global_keydown.search(ts_file.read_text(encoding="utf-8")):
            offenders.append(rel)

    assert not offenders, "Direct global keydown listener outside TanStack Hotkeys:\n" + "\n".join(
        offenders
    )


def test_workbench_workflow_frontend_boundaries():
    """Shared browsing and workflow assembly must not initialize the other workflow."""
    groups = {
        "surface": list((FRONTEND_SRC / "features" / "surface").glob("*.tsx")),
        "shared shell": [
            FRONTEND_SRC / "app" / name
            for name in (
                "WorkspaceShell.tsx",
                "MapWorkspacePane.tsx",
                "useSurfaceWorkspace.ts",
                "SurfaceInspector.tsx",
                "useTopologySession.ts",
                "useStandFocusActions.ts",
                "useWorkspaceLayout.ts",
            )
        ],
        "graph workflow": [
            FRONTEND_SRC / "app" / name
            for name in (
                "GraphWorkspace.tsx",
                "GraphMapPane.tsx",
                "GraphRightRail.tsx",
            )
        ],
        "flight workflow": [
            FRONTEND_SRC / "app" / name
            for name in (
                "FlightWorkspace.tsx",
                "FlightMapPane.tsx",
            )
        ],
    }
    forbidden = {
        "surface": ("features/graph-editor/", "state/editor/", "state/flights/", "state/routes/"),
        "shared shell": (
            "features/graph-editor/",
            "features/flights/",
            "features/routes/",
            "state/editor/",
            "state/flights/",
            "state/routes/",
        ),
        "graph workflow": (
            "features/flights/",
            "features/routes/",
            "state/flights/",
            "state/routes/",
        ),
        "flight workflow": ("features/graph-editor/", "state/editor/"),
    }
    violations = []
    for group, files in groups.items():
        for path in files:
            for specifier in re.findall(
                r"from\s+['\"]([^'\"]+)['\"]", path.read_text(encoding="utf-8")
            ):
                resolved = (
                    (
                        FRONTEND_SRC / specifier[2:]
                        if specifier.startswith("@/")
                        else path.parent / specifier
                    )
                    .resolve()
                    .as_posix()
                )
                if any(part in resolved for part in forbidden[group]):
                    violations.append(f"{path.name}: {specifier}")
    assert not violations, "Workflow boundary violations:\n" + "\n".join(violations)


def test_business_code_only_uses_local_stand_and_runway():
    """Only the lowest DB table mapping may reference org/dst stand or runway columns."""
    forbidden = re.compile(
        r"\b(org_runway|dst_runway|org_stand|dst_stand|dep_stand_position|arr_stand_position)\b"
    )
    allowed = {"flight/tables.py"}
    offenders: list[str] = []
    for py_file in _business_files(scripts=False):
        rel = py_file.relative_to(
            CORE_DIR if py_file.is_relative_to(CORE_DIR) else SRC_DIR
        ).as_posix()
        if rel in allowed or rel.split("/", 1)[0] in PEK_ARCHIVES:
            continue
        matches = sorted(set(forbidden.findall(py_file.read_text(encoding="utf-8"))))
        if matches:
            offenders.append(f"{rel}: {matches}")
    assert not offenders, (
        "Business code must only access local stand/runway (never org/dst columns):\n"
        + "\n".join(offenders)
    )
