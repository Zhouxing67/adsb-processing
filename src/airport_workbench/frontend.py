"""Static delivery boundary; domain/API code does not manage frontend assets."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

FRONTEND_BUILD_HINT = "pnpm --dir frontend/workbench build"


class _AssetRefParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.refs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag == "script" and attr_map.get("src"):
            self.refs.append(attr_map["src"] or "")
        elif tag == "link" and attr_map.get("href"):
            rel = (attr_map.get("rel") or "").lower()
            if "stylesheet" in rel or "modulepreload" in rel:
                self.refs.append(attr_map["href"] or "")


def frontend_dist_dir() -> Path:
    return Path(__file__).with_name("web_dist")


def validate_frontend_dist(directory: Path | None = None) -> tuple[bool, str]:
    """Verify web_dist/index.html and all referenced local JS/CSS assets exist."""
    root = directory if directory is not None else frontend_dist_dir()
    if not root.is_dir():
        return False, f"缺少前端构建目录：{root.name}"
    index_file = root / "index.html"
    if not index_file.is_file():
        return False, "缺少前端入口文件：web_dist/index.html"
    try:
        html = index_file.read_text(encoding="utf-8")
    except OSError as error:
        return False, f"无法读取 web_dist/index.html：{error}"

    parser = _AssetRefParser()
    parser.feed(html)
    root_resolved = root.resolve()
    missing: list[str] = []
    for raw_ref in parser.refs:
        parsed = urlsplit(raw_ref.strip())
        if parsed.scheme or parsed.netloc or not parsed.path:
            continue
        rel_path = parsed.path.lstrip("/")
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
