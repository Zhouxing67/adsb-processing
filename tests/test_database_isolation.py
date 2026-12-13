"""The destructive test fixture must reject the configured workbench database."""

from contextlib import nullcontext
from types import SimpleNamespace

import psycopg
import pytest

from tests import flight_database_fixture as fixture


@pytest.mark.parametrize("cluster", [1, 2, None])
def test_same_database_name_requires_distinct_clusters(tmp_path, monkeypatch, cluster):
    monkeypatch.setattr(fixture, "REPO_ROOT", tmp_path)
    (tmp_path / "config.local.toml").write_text(
        "[database]\ndsn = 'postgresql+psycopg://u:SECRET@localhost:55432/adsb_test'\n"
    )
    test = SimpleNamespace(info=SimpleNamespace(dbname="adsb_test"))
    live = SimpleNamespace(info=SimpleNamespace(dbname="adsb_test"))
    connections = iter([test, live])
    monkeypatch.setattr(psycopg, "connect", lambda *a, **kw: nullcontext(next(connections)))

    def identity(conn):
        if cluster is None:
            raise psycopg.OperationalError("SECRET")
        return 1 if conn is test else cluster

    monkeypatch.setattr(fixture, "_cluster_id", identity)
    if cluster == 2:
        fixture._check_test_target(next(connections))
        return
    monkeypatch.setattr(fixture, "apply_core_schema", lambda _: pytest.fail("unsafe schema write"))
    with pytest.raises(RuntimeError, match="隔离|拒绝") as exc:
        fixture.reset_test_database("postgresql://localhost:5432/adsb_test")
    assert "SECRET" not in str(exc.value)


def test_distinct_database_does_not_require_live_server(tmp_path, monkeypatch):
    monkeypatch.setattr(fixture, "REPO_ROOT", tmp_path)
    (tmp_path / "config.local.toml").write_text("[database]\ndsn='postgresql://localhost/live'")
    monkeypatch.setattr(psycopg, "connect", lambda *a, **kw: pytest.fail("unexpected connection"))
    fixture._check_test_target(SimpleNamespace(info=SimpleNamespace(dbname="adsb_test")))
