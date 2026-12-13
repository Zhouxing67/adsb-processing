"""Static delivery boundary; domain/API code does not manage frontend assets."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from fastapi import FastAPI

FRONTEND_BUILD_HINT = "pnpm --dir frontend/workbench build"


class _AssetRefParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.script_refs: list[str] = []
        self.asset_refs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag == "script" and attr_map.get("src"):
            ref = (attr_map["src"] or "").strip()
            if ref:
                self.script_refs.append(ref)
                self.asset_refs.append(ref)
        elif tag == "link" and attr_map.get("href"):
            rel = (attr_map.get("rel") or "").lower()
            if "stylesheet" in rel or "modulepreload" in rel:
                ref = (attr_map["href"] or "").strip()
                if ref:
                    self.asset_refs.append(ref)


def frontend_dist_dir() -> Path:
    return Path(__file__).with_name("web_dist")


def _local_asset_relpath(raw_ref: str) -> str | None:
    parsed = urlsplit(raw_ref.strip())
    if parsed.scheme or parsed.netloc or not parsed.path:
        return None
    rel_path = parsed.path.lstrip("/")
    return rel_path or None


def validate_frontend_dist(directory: Path | None = None) -> tuple[bool, str]:
    """Verify web_dist/index.html is readable UTF-8, non-empty, and has valid local assets."""
    root = directory if directory is not None else frontend_dist_dir()
    if not root.is_dir():
        return False, f"缺少前端构建目录：{root.name}"
    index_file = root / "index.html"
    if not index_file.is_file():
        return False, "缺少前端入口文件：web_dist/index.html"
    try:
        html = index_file.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return False, "前端入口文件编码损坏：web_dist/index.html"
    except OSError as error:
        return False, f"无法读取 web_dist/index.html：{error}"

    if not html.strip():
        return False, "前端入口文件为空：web_dist/index.html"

    parser = _AssetRefParser()
    parser.feed(html)
    local_scripts = [p for ref in parser.script_refs if (p := _local_asset_relpath(ref))]
    if not local_scripts:
        return False, "前端入口文件缺少必要脚本引用：web_dist/index.html"

    root_resolved = root.resolve()
    missing: list[str] = []
    for raw_ref in parser.asset_refs:
        rel_path = _local_asset_relpath(raw_ref)
        if not rel_path:
            continue
        candidate = (root / rel_path).resolve()
        if not candidate.is_relative_to(root_resolved) or not candidate.is_file():
            missing.append(rel_path)

    if missing:
        sample = ", ".join(missing[:3])
        extra = f" 等 {len(missing)} 个文件" if len(missing) > 3 else ""
        return False, f"缺少前端构建资源：{sample}{extra}"
    return True, "web_dist"


def mount_frontend(app: FastAPI) -> None:
    from fastapi.responses import FileResponse, HTMLResponse
    from fastapi.staticfiles import StaticFiles

    directory = frontend_dist_dir()

    @app.get("/", include_in_schema=False)
    def frontend_index():
        if not (directory / "index.html").is_file():
            return HTMLResponse(
                "<h1>Workbench 前端尚未构建</h1>"
                "<p>请在项目根目录执行，然后重启服务：</p>"
                "<pre>pnpm --dir frontend/workbench install --frozen-lockfile\n"
                f"{FRONTEND_BUILD_HINT}</pre>",
                status_code=503,
                headers={"Cache-Control": "no-store"},
            )
        return FileResponse(directory / "index.html", headers={"Cache-Control": "no-store"})

    # Mounted after API routes: missing API endpoints still return JSON 404s.
    if directory.is_dir():
        app.mount("/", StaticFiles(directory=directory), name="workbench-frontend")
