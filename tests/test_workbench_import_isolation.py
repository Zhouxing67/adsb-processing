"""Check real cold imports, including transitive package initialization."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "entry, forbidden",
    [
        (
            "adsb_processing.config",
            (
                "adsb_processing.airport_surface",
                "adsb_processing.path_map",
                "adsb_processing.flight",
                "adsb_cli",
                "airport_workbench",
            ),
        ),
        (
            "airport_workbench.graph.application",
            (
                "airport_workbench.flights",
                "airport_workbench.routes",
                "adsb_processing.match_pipeline",
                "adsb_processing.flight",
                "adsb_processing.path_map",
            ),
        ),
        (
            "airport_workbench.graph.server",
            (
                "airport_workbench.flights",
                "airport_workbench.routes",
                "adsb_processing.match_pipeline",
                "adsb_processing.flight",
                "adsb_processing.path_map",
            ),
        ),
        ("airport_workbench.flights.application", ("airport_workbench.graph",)),
        ("airport_workbench.flights.server", ("airport_workbench.graph",)),
    ],
)
def test_workflow_entry_imports_only_its_own_modules(
    entry: str, forbidden: tuple[str, ...]
) -> None:
    script = f"""
import importlib
import importlib.abc
import sys

forbidden = {forbidden!r}
class WorkflowImportGuard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if any(fullname == prefix or fullname.startswith(prefix + '.') for prefix in forbidden):
            raise AssertionError('Cross-workflow import: ' + fullname)
        return None
sys.meta_path.insert(0, WorkflowImportGuard())
importlib.import_module({entry!r})
assert not any(
    name == prefix or name.startswith(prefix + '.')
    for name in sys.modules for prefix in forbidden
)
"""
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("workflow", ["graph", "flight"])
def test_cli_startup_and_application_lifespan_are_isolated(workflow: str) -> None:
    forbidden = ("airport_workbench.graph",) if workflow == "flight" else (
        "airport_workbench.flights", "airport_workbench.routes",
        "adsb_processing.flight", "adsb_processing.path_map", "adsb_processing.match_pipeline",
    )
    script = r"""
import importlib.abc
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if any(fullname == prefix or fullname.startswith(prefix + '.') for prefix in forbidden):
            raise AssertionError('Cross-workflow import: ' + fullname)
sys.meta_path.insert(0, Guard())
from adsb_cli import app
from typer.testing import CliRunner
from fastapi.testclient import TestClient
import networkx as nx
from pyproj import Proj
from shapely.geometry import LineString
from adsb_processing.airport_surface import AirportGraph

graph = nx.MultiGraph()
graph.add_node('1', pos=(116.0, 40.0))
graph.add_node('2', pos=(116.001, 40.001))
graph.add_edge('1', '2', geometry=LineString([(116.0, 40.0), (116.001, 40.001)]))
airport = AirportGraph(graph, Proj('EPSG:32650'))
served = []
def serve(application, **kwargs):
    with TestClient(application) as client:
        state = client.get('/api/state')
        assert state.status_code == 200, state.text
        assert state.json()['flight_mode'] == (workflow == 'flight')
        paths = client.get('/openapi.json').json()['paths']
        assert ('/api/update-edge' in paths) == (workflow == 'graph')
        assert ('/api/flights' in paths) == (workflow == 'flight')
    served.append(True)

with TemporaryDirectory() as directory:
    target = Path(directory) / 'graph.json'
    target.write_text('{}')
    if workflow == 'graph':
        from adsb_cli import workbench
        from airport_workbench.graph import server
        workbench.load_graph = lambda path: airport
        server.serve_app = serve
        result = CliRunner().invoke(
            app, ['workbench', 'edit', '--graph', str(target), '--no-browser'])
    else:
        sys.path.insert(0, str(Path('tests').resolve()))
        from datetime import datetime, timezone
        from flight_builders import make_flight
        from flight_database_fixture import create_flight_database
        import adsb_processing.flight.database as flight_db
        from adsb_cli import settings as cli_settings
        from adsb_cli import workbench
        from airport_workbench.flights import server
        database = create_flight_database([make_flight('one', [(116.0, 40.0), (116.001, 40.001)],
            start_time=datetime(2024, 1, 1, tzinfo=timezone.utc), step_seconds=60)])
        workbench.load_graph = lambda path: airport
        flight_db.open_flight_database = lambda config: database
        cli_settings.load_settings = lambda: SimpleNamespace(
            database=None, graph_path=target, matching=None,
            batch=SimpleNamespace(output_dir=Path(directory)),
            workbench=SimpleNamespace(host='127.0.0.1', port=8765, open_browser=False,
                display_timezone='UTC', match_workers=1))
        server.serve_app = serve
        result = CliRunner().invoke(app, ['workbench', '--no-browser'])
    assert result.exit_code == 0, (result.output, repr(result.exception))
assert served == [True]
assert not any(name == prefix or name.startswith(prefix + '.')
    for name in sys.modules for prefix in forbidden)
"""
    result = subprocess.run(
        [sys.executable, "-c", f"workflow = {workflow!r}\nforbidden = {forbidden!r}\n" + script],
        cwd=ROOT, capture_output=True, text=True, timeout=50,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_cli_root_help_does_not_load_workflow_implementations() -> None:
    result = subprocess.run(
        [sys.executable, "-c", """
import sys
from adsb_cli import app
from typer.testing import CliRunner
result = CliRunner().invoke(app, ['--help'])
assert result.exit_code == 0, result.output
for name in ('workbench', 'match', 'graph', 'surface'):
    assert name in result.output
    assert 'adsb_cli.' + name not in sys.modules
assert not any(name.startswith('airport_workbench') for name in sys.modules)
assert not any(name == prefix or name.startswith(prefix + '.')
    for name in sys.modules for prefix in (
        'adsb_processing.flight', 'adsb_processing.path_map', 'adsb_processing.match_pipeline',
            'adsb_processing.surface_enrichment', 'pandas', 'lightgbm'
    ))
"""], cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_cli_surface_help_does_not_load_heavy_dependencies() -> None:
    result = subprocess.run(
        [sys.executable, "-c", """
import sys
from adsb_cli import app
from typer.testing import CliRunner
runner = CliRunner()
commands = (
    ['surface', '--help'],
    ['surface', 'audit', '--help'],
    ['surface', 'status', '--help'],
)
for argv in commands:
    res = runner.invoke(app, argv)
    assert res.exit_code == 0, res.output
assert not any(name == prefix or name.startswith(prefix + '.')
    for name in sys.modules for prefix in (
        'adsb_processing.airport_surface', 'adsb_processing.db', 'adsb_processing.flight',
            'adsb_processing.path_map', 'adsb_processing.surface_enrichment',
            'adsb_processing.pek_legacy',
        'pandas', 'lightgbm'
    ))
"""], cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("prefix", ["", "w", "g", "m", "s", "--"])
def test_cli_root_completion_uses_metadata_only(prefix: str) -> None:
    script = f"prefix = {prefix!r}\n" + """
import importlib.abc
import sys

class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        prefixes = ('adsb_cli.workbench', 'adsb_cli.graph', 'adsb_cli.match', 'adsb_cli.surface',
            'airport_workbench',
            'adsb_processing.flight', 'adsb_processing.path_map',
            'adsb_processing.match_pipeline', 'adsb_processing.surface_enrichment', 'pandas',
            'lightgbm')
        if any(fullname == item or fullname.startswith(item + '.') for item in prefixes):
            raise AssertionError('Completion imported workflow: ' + fullname)
sys.meta_path.insert(0, Guard())
import typer
from adsb_cli import app
from adsb_cli.commands import WORKFLOW_HELP
command = typer.main.get_command(app)
ctx = command.make_context('adsb', [], resilient_parsing=True)
results = command.shell_complete(ctx, prefix)
if prefix == '--':
    assert '--help' in [item.value for item in results]
else:
    expected = [name for name in WORKFLOW_HELP if name.startswith(prefix)]
    assert [item.value for item in results] == expected
    assert all(item.help for item in results)
"""
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_cli_nested_completion_loads_only_the_selected_workflow() -> None:
    result = subprocess.run(
        [sys.executable, "-c", """
import sys
import typer
from adsb_cli import app
command = typer.main.get_command(app)
ctx = command.make_context('adsb', [], resilient_parsing=True)
name, graph_cmd, args = command.resolve_command(ctx, ['graph'])
assert name == 'graph'
subctx = graph_cmd.make_context(name, args, parent=ctx, resilient_parsing=True)
assert {'build', 'export-od'} <= {item.value for item in graph_cmd.shell_complete(subctx, '')}
assert 'adsb_cli.graph' in sys.modules
assert not any(
    name == prefix or name.startswith(prefix + '.')
    for name in sys.modules
    for prefix in (
        'adsb_cli.workbench', 'adsb_cli.match', 'adsb_processing.flight',
            'adsb_processing.path_map', 'adsb_processing.match_pipeline'
    )
)
"""], cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
