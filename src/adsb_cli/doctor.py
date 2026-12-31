"""Read-only environment diagnostics for the ADS-B workbench (`adsb doctor`)."""

from __future__ import annotations

import errno
import importlib.util
import json
import re
import socket
import sys
import tomllib
import unicodedata
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

import typer

from .commands import WORKFLOW_HELP

if TYPE_CHECKING:
    from .settings import ApplicationSettings

doctor_app = typer.Typer(help=WORKFLOW_HELP["doctor"])

type CheckStatus = Literal["pass", "fail", "skip"]

_RUNTIME_MODULES = (
    "numpy",
    "scipy",
    "networkx",
    "shapely",
    "pyproj",
    "fastapi",
    "uvicorn",
    "pydantic_settings",
    "psycopg",
    "sqlalchemy",
    "typer",
    "loky",
)

_REQUIRED_TABLES: dict[str, tuple[str, ...]] = {
    "flights": ("flight_pk", "movement", "flight_id", "stand", "runway", "od_review"),
    "adsb_observations": (
        "observation_id",
        "flight_pk",
        "ts",
        "rk",
        "longitude",
        "latitude",
        "deleted",
    ),
    "flight_match_results": (
        "graph_id",
        "movement",
        "flight_id",
        "status",
        "phase1_succeeded",
        "phase2_succeeded",
        "diagnostics",
        "route_id",
    ),
    "route_library": ("route_id", "graph_id", "movement", "stand_ref", "runway_ref"),
    "issues": ("issue_id", "movement", "flight_id"),
}

_DSN_CRED_RE = re.compile(r"(postgres(?:ql)?(?:\+\w+)?://)([^\n\r/]+)@", re.IGNORECASE)
_PWD_SINGLE_QUOTED_RE = re.compile(r"(password\s*=\s*)'(?:\\.|''|[^'])*'", re.IGNORECASE)
_PWD_DOUBLE_QUOTED_RE = re.compile(r'(password\s*=\s*)"(?:\\.|""|[^"])*"', re.IGNORECASE)
_PWD_UNQUOTED_RE = re.compile(r"(password\s*=\s*)([^\s&;,'\"]+)", re.IGNORECASE)

_STATUS_TAG: dict[CheckStatus, str] = {
    "pass": "[通过]",
    "fail": "[失败]",
    "skip": "[跳过]",
}


@dataclass(frozen=True, slots=True)
class CheckResult:
    name: str
    status: CheckStatus
    detail: str
    hint: str = ""


def redact_secrets(message: str) -> str:
    """Remove credentials from PostgreSQL DSNs or libpq connection error text."""
    cleaned = _DSN_CRED_RE.sub(r"\1***@", message)
    cleaned = _PWD_SINGLE_QUOTED_RE.sub(r"\1'***'", cleaned)
    cleaned = _PWD_DOUBLE_QUOTED_RE.sub(r'\1"***"', cleaned)
    return _PWD_UNQUOTED_RE.sub(r"\1***", cleaned)


def summarize_db_error(error: Exception) -> str:
    """Return a safe, credential-free summary for database connection/query failures."""
    orig = getattr(error, "orig", None)
    sqlstate = str(getattr(orig, "sqlstate", "") or "")
    text_lower = redact_secrets(str(error)).lower()

    if sqlstate == "28P01" or "password authentication failed" in text_lower:
        return "数据库认证失败（用户名或密码错误）"
    if sqlstate == "3D000" or ("database" in text_lower and "does not exist" in text_lower):
        return "目标数据库不存在"
    if (
        sqlstate == "42P01"
        or "undefinedtable" in text_lower
        or ("relation" in text_lower and "does not exist" in text_lower)
        or "不存在" in text_lower
    ):
        return "缺少必要数据表"
    if sqlstate == "42703" or "undefinedcolumn" in text_lower:
        return "数据表缺少必要字段"
    if "timeout" in text_lower or "timed out" in text_lower:
        return "数据库连接超时"
    if (
        "connection refused" in text_lower
        or "could not connect" in text_lower
        or "failed to resolve" in text_lower
        or "name or service not known" in text_lower
        or "cannot assign requested address" in text_lower
    ):
        return "无法连接到 PostgreSQL 服务"
    cause_name = type(orig or error).__name__
    return f"数据库连接或查询失败（{cause_name}）"


def format_config_error(error: Exception) -> tuple[str, str]:
    """Return a concise, credential-safe (detail, hint) pair for configuration errors."""
    if isinstance(error, tomllib.TOMLDecodeError):
        return (
            f"config.local.toml 语法错误：{redact_secrets(str(error))}",
            "请检查 config.local.toml 的 TOML 语法（引号、方括号与键值格式）。",
        )
    if hasattr(error, "errors") and callable(error.errors):
        raw_errors = error.errors()
        if isinstance(raw_errors, list):
            parts: list[str] = []
            for item in raw_errors:
                if not isinstance(item, dict):
                    continue
                loc = ".".join(str(segment) for segment in item.get("loc", ())) or "config"
                msg = redact_secrets(str(item.get("msg", "配置无效")))
                parts.append(f"{loc}: {msg}")
            if parts:
                summary = "；".join(parts[:3])
                if len(parts) > 3:
                    summary += f" 等 {len(parts)} 项"
                return summary, "请对照 config.example.toml 修正 config.local.toml 中的异常字段。"
    raw = str(error)
    if "Missing config.local.toml" in raw:
        return (
            "缺少 config.local.toml",
            "请复制 config.example.toml 为 config.local.toml，并填写 [database].dsn。",
        )
    return redact_secrets(raw), "请检查 config.local.toml 配置。"


def _missing_runtime_modules() -> list[str]:
    return [name for name in _RUNTIME_MODULES if importlib.util.find_spec(name) is None]


def check_python() -> CheckResult:
    version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    if not ((3, 13) <= sys.version_info[:2] < (3, 14)):
        return CheckResult(
            "Python",
            "fail",
            f"{version}（需要 >=3.13,<3.14）",
            "请使用 Python 3.13 并重新执行 uv sync。",
        )
    missing = _missing_runtime_modules()
    if missing:
        return CheckResult(
            "Python",
            "fail",
            f"{version}，缺少依赖：{', '.join(missing)}",
            "请在项目根目录执行 uv sync 安装运行依赖。",
        )
    return CheckResult("Python", "pass", f"{version} ({sys.executable})")


def check_config() -> tuple[CheckResult, ApplicationSettings | None]:
    try:
        from adsb_processing.db import normalize_postgres_dsn

        from .settings import load_settings
    except ImportError as error:
        return CheckResult("配置", "skip", f"缺少运行依赖（{error.name or error}）"), None

    try:
        settings = load_settings()
        normalize_postgres_dsn(settings.database.dsn)
    except (OSError, TypeError, ValueError, tomllib.TOMLDecodeError) as error:
        detail, hint = format_config_error(error)
        return CheckResult("配置", "fail", detail, hint), None
    return CheckResult("配置", "pass", "config.local.toml"), settings


def check_graph(settings: ApplicationSettings | None) -> CheckResult:
    if settings is None:
        return CheckResult("机场图", "skip", "配置加载失败")
    path = settings.graph_path
    if not path.is_file():
        return CheckResult(
            "机场图",
            "fail",
            f"未找到文件：{path}",
            "请检查 config.local.toml 中的 graph_path 是否指向有效的机场图 JSON。",
        )
    try:
        from adsb_processing.airport_surface import load_graph
    except ImportError as error:
        return CheckResult("机场图", "skip", f"缺少运行依赖（{error.name or error}）")

    try:
        airport_graph = load_graph(path)
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as error:
        return CheckResult(
            "机场图",
            "fail",
            f"无法加载 {path.name}：{error}",
            "请确认机场图 JSON 完整未损坏，或使用已知正常的图文件。",
        )
    airport = airport_graph.metadata.airport or path.stem
    nodes = airport_graph.graph.number_of_nodes()
    edges = airport_graph.graph.number_of_edges()
    return CheckResult("机场图", "pass", f"{airport}（{nodes} 节点，{edges} 边）")


def _safe_db_target(dsn: str) -> str:
    try:
        from sqlalchemy.engine import make_url

        from adsb_processing.db import normalize_postgres_dsn

        url = make_url(normalize_postgres_dsn(dsn))
        host = url.host or "127.0.0.1"
        port = url.port or 5432
        database = url.database or ""
        return f"{host}:{port}/{database}" if database else f"{host}:{port}"
    except Exception:
        return "PostgreSQL"


def _open_postgres_connection(dsn: str, *, connect_timeout: int):
    from adsb_processing.db import PostgresConnection

    return PostgresConnection(dsn, connect_timeout=connect_timeout)


def check_database(settings: ApplicationSettings | None) -> tuple[CheckResult, CheckResult]:
    if settings is None:
        return (
            CheckResult("PostgreSQL", "skip", "配置加载失败"),
            CheckResult("数据表", "skip", "配置加载失败"),
        )
    try:
        from sqlalchemy import text
    except ImportError as error:
        reason = f"缺少运行依赖（{error.name or error}）"
        return (
            CheckResult("PostgreSQL", "skip", reason),
            CheckResult("数据表", "skip", reason),
        )

    target = _safe_db_target(settings.database.dsn)
    connection = None
    try:
        connection = _open_postgres_connection(settings.database.dsn, connect_timeout=5)
        with connection.session() as session:
            rows = session.execute(
                text(
                    "SELECT table_name, column_name "
                    "FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = ANY(:tables)"
                ),
                {"tables": list(_REQUIRED_TABLES)},
            ).fetchall()
    except ImportError as error:
        reason = f"缺少运行依赖（{error.name or error}）"
        return (
            CheckResult("PostgreSQL", "skip", reason),
            CheckResult("数据表", "skip", reason),
        )
    except Exception as error:
        summary = summarize_db_error(error)
        return (
            CheckResult(
                "PostgreSQL",
                "fail",
                f"无法连接 {target}（{summary}）",
                "请检查 PostgreSQL 服务是否已启动，以及 config.local.toml 中的 [database].dsn。",
            ),
            CheckResult("数据表", "skip", "数据库连接失败"),
        )
    finally:
        if connection is not None:
            connection.close()

    existing: dict[str, set[str]] = {}
    for table_name, column_name in rows:
        existing.setdefault(str(table_name), set()).add(str(column_name))

    missing_tables = [t for t in _REQUIRED_TABLES if t not in existing]
    missing_columns: list[str] = []
    for table, required_cols in _REQUIRED_TABLES.items():
        if table in existing:
            absent = [col for col in required_cols if col not in existing[table]]
            if absent:
                missing_columns.append(f"{table}({', '.join(absent)})")

    if missing_tables or missing_columns:
        issues: list[str] = []
        if missing_tables:
            issues.append(f"缺少表：{', '.join(missing_tables)}")
        if missing_columns:
            issues.append(f"缺少字段：{', '.join(missing_columns)}")
        return (
            CheckResult("PostgreSQL", "pass", target),
            CheckResult(
                "数据表",
                "fail",
                "；".join(issues),
                "请在目标数据库执行 sql/schema/create_core_tables.sql 初始化或补齐核心表。",
            ),
        )
    return (
        CheckResult("PostgreSQL", "pass", target),
        CheckResult("数据表", "pass", "核心表完整"),
    )


def check_frontend() -> CheckResult:
    from airport_workbench.frontend import FRONTEND_BUILD_HINT, validate_frontend_dist

    ok, detail = validate_frontend_dist()
    if ok:
        return CheckResult("前端", "pass", detail)
    return CheckResult("前端", "fail", detail, f"请在项目根目录执行：{FRONTEND_BUILD_HINT}")


def check_port(settings: ApplicationSettings | None) -> CheckResult:
    if settings is None:
        return CheckResult("端口", "skip", "配置加载失败")
    host = settings.workbench.host
    port = settings.workbench.port
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return CheckResult(
            "端口",
            "fail",
            f"无法解析地址 {host}:{port}",
            "请检查 config.local.toml 中的 [workbench].host 配置。",
        )
    family, socktype, proto, _, sockaddr = infos[0]
    with socket.socket(family, socktype, proto) as sock:
        try:
            sock.bind(sockaddr)
        except OSError as error:
            if error.errno in {errno.EADDRINUSE, 10048, 10013}:
                return CheckResult(
                    "端口",
                    "fail",
                    f"{host}:{port} 已被占用",
                    "请关闭占用端口的程序，或在 config.local.toml 中修改 [workbench].port。",
                )
            return CheckResult(
                "端口",
                "fail",
                f"无法绑定 {host}:{port}（{error.strerror or error}）",
                "请检查 config.local.toml 中的 [workbench].host 与 port 配置。",
            )
    return CheckResult("端口", "pass", f"{host}:{port}")


def collect_doctor_results() -> list[CheckResult]:
    py_res = check_python()
    cfg_res, settings = check_config()
    graph_res = check_graph(settings)
    db_res, tables_res = check_database(settings)
    fe_res = check_frontend()
    port_res = check_port(settings)
    return [py_res, cfg_res, graph_res, db_res, tables_res, fe_res, port_res]


def _pad_label(label: str, width: int = 12) -> str:
    display_width = sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in label)
    return label + " " * max(1, width - display_width)


def run_doctor() -> int:
    results = collect_doctor_results()
    typer.echo("ADS-B Workbench\n")
    for item in results:
        tag = _STATUS_TAG[item.status]
        typer.echo(f"{tag} {_pad_label(item.name)}{item.detail}")

    failures = [item for item in results if item.status == "fail"]
    typer.echo("")
    if not failures:
        typer.echo("环境正常，可启动工作台。")
        return 0

    for item in failures:
        if item.hint:
            typer.echo(f"- {item.name}：{item.hint}")
    return 1


@doctor_app.callback(invoke_without_command=True)
def doctor_command() -> None:
    """Check Python, config, airport graph, PostgreSQL, frontend build, and port."""
    raise typer.Exit(code=run_doctor())
