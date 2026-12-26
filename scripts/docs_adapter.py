#!/usr/bin/env python3
"""Docs adapter layer for herdr-dev-os (Phase 2).

- ``RepoMarkdownDocsAdapter``: Markdown files under ``<repo>/<docs.dir>``.
- ``PlanePagesDocsAdapter``: Plane pages via ``planecli`` with clean fallback to Markdown.

``ctx`` is duck-typed (``ProjectContext``) to avoid a circular import with ``devos_lib.py``.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

KIND_DIRS = {
    "rfc": "rfcs",
    "adr": "adrs",
    "retro": "retros",
    "spec": "specs",
    "doc": ".",
}
_DIR_TO_KIND = {v: k for k, v in KIND_DIRS.items() if v != "."}


@dataclass
class DocRecord:
    id: str
    title: str
    kind: str  # "rfc" | "adr" | "retro" | "spec" | "doc"
    path_or_url: str
    provider: str
    issue_id: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class DocsAdapter(ABC):
    provider: str = ""

    @abstractmethod
    def connection_info(self) -> dict[str, Any]: ...

    @abstractmethod
    def publish(
        self,
        *,
        title: str,
        content: str,
        kind: str = "doc",
        slug: str = "",
        issue_id: str = "",
    ) -> DocRecord: ...

    @abstractmethod
    def read(self, ref: str) -> str | None: ...

    @abstractmethod
    def list_docs(self, *, kind: str = "") -> list[DocRecord]: ...


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _docs_config(ctx: Any) -> dict[str, Any]:
    cfg = getattr(ctx, "config", None)
    if isinstance(cfg, dict):
        docs = cfg.get("docs")
        if isinstance(docs, dict):
            return docs
    return {}


def _slugify(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(raw or "").strip().lower()).strip("-")
    return slug or "doc"


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _norm_kind(kind: str) -> str:
    k = str(kind or "doc").strip().lower()
    return k if k in KIND_DIRS else "doc"


def _split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    try:
        import yaml  # type: ignore[import-untyped]

        fm = yaml.safe_load(parts[1]) or {}
    except Exception:
        fm = {}
    if not isinstance(fm, dict):
        fm = {}
    return fm, parts[2].lstrip("\n")


def _render_frontmatter(meta: dict[str, str]) -> str:
    lines = ["---"]
    for key, val in meta.items():
        # JSON string quoting is valid YAML and safe for any text.
        lines.append(f"{key}: {json.dumps(str(val), ensure_ascii=False)}")
    lines.append("---")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Repo Markdown
# ---------------------------------------------------------------------------


class RepoMarkdownDocsAdapter(DocsAdapter):
    provider = "repo-markdown"

    def __init__(self, ctx: Any) -> None:
        self.ctx = ctx

    @property
    def repo_root(self) -> Path:
        root = getattr(self.ctx, "repo_root", None)
        if not root:
            raise RuntimeError("repo-markdown docs adapter requer um projeto (repo_root ausente).")
        return Path(root)

    @property
    def docs_dir(self) -> Path:
        rel = str(_docs_config(self.ctx).get("dir") or "docs").strip() or "docs"
        p = Path(rel)
        return p if p.is_absolute() else self.repo_root / p

    def connection_info(self) -> dict[str, Any]:
        root = getattr(self.ctx, "repo_root", None)
        return {
            "provider": self.provider,
            "repo_root": str(root) if root else "",
            "docs_dir": str(self.docs_dir) if root else "",
        }

    def _rel(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.repo_root.resolve()).as_posix()
        except ValueError:
            return str(path)

    def publish(
        self,
        *,
        title: str,
        content: str,
        kind: str = "doc",
        slug: str = "",
        issue_id: str = "",
    ) -> DocRecord:
        kind = _norm_kind(kind)
        issue_id = (issue_id or "").strip()
        base = _slugify(slug or title)
        if issue_id:
            prefix = _slugify(issue_id)
            if base != prefix and not base.startswith(prefix + "-"):
                base = f"{prefix}-{base}"
        target_dir = self.docs_dir / KIND_DIRS[kind]
        target_dir.mkdir(parents=True, exist_ok=True)
        path = target_dir / f"{base}.md"
        updated_at = _now_iso()

        meta = {"title": title, "kind": kind}
        if issue_id:
            meta["issue_id"] = issue_id
        meta["updated_at"] = updated_at
        body = content if content.endswith("\n") else content + "\n"
        path.write_text(_render_frontmatter(meta) + "\n" + body, encoding="utf-8")

        return DocRecord(
            id=base,
            title=title,
            kind=kind,
            path_or_url=self._rel(path),
            provider=self.provider,
            issue_id=issue_id,
            updated_at=updated_at,
        )

    def _iter_md(self) -> list[Path]:
        root = self.docs_dir
        if not root.is_dir():
            return []
        out: list[Path] = []
        for p in sorted(root.rglob("*.md")):
            rel_parts = p.relative_to(root).parts
            if any(part.startswith(".") for part in rel_parts):
                continue
            out.append(p)
        return out

    def _record_for(self, path: Path) -> DocRecord:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            text = ""
        fm, body = _split_frontmatter(text)
        title = str(fm.get("title") or "").strip()
        if not title:
            m = re.search(r"^#\s+(.+?)\s*$", body, flags=re.MULTILINE)
            title = m.group(1).strip() if m else path.stem
        kind = str(fm.get("kind") or "").strip().lower()
        if kind not in KIND_DIRS:
            rel_parts = path.relative_to(self.docs_dir).parts
            kind = _DIR_TO_KIND.get(rel_parts[0], "doc") if len(rel_parts) > 1 else "doc"
        updated = str(fm.get("updated_at") or "").strip()
        if not updated:
            try:
                ts = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
                updated = ts.replace(microsecond=0).isoformat().replace("+00:00", "Z")
            except OSError:
                updated = ""
        return DocRecord(
            id=path.stem,
            title=title,
            kind=kind,
            path_or_url=self._rel(path),
            provider=self.provider,
            issue_id=str(fm.get("issue_id") or "").strip(),
            updated_at=updated,
        )

    def list_docs(self, *, kind: str = "") -> list[DocRecord]:
        wanted = str(kind or "").strip().lower()
        records = [self._record_for(p) for p in self._iter_md()]
        if wanted:
            records = [r for r in records if r.kind == wanted]
        return records

    def read(self, ref: str) -> str | None:
        ref = str(ref or "").strip()
        if not ref:
            return None
        names = [ref] if ref.endswith(".md") else [ref, ref + ".md"]
        candidates: list[Path] = []
        for name in names:
            p = Path(name)
            if p.is_absolute():
                candidates.append(p)
            else:
                candidates.append(self.repo_root / p)
                candidates.append(self.docs_dir / p)
        for cand in candidates:
            if cand.is_file():
                try:
                    return cand.read_text(encoding="utf-8")
                except OSError:
                    return None
        # id / slug lookup
        slug = ref[:-3] if ref.endswith(".md") else ref
        for p in self._iter_md():
            if p.stem == slug or p.stem == _slugify(slug):
                try:
                    return p.read_text(encoding="utf-8")
                except OSError:
                    return None
        return None


# ---------------------------------------------------------------------------
# Plane pages
# ---------------------------------------------------------------------------


class PlanePagesDocsAdapter(DocsAdapter):
    provider = "plane-pages"
    # planecli exposes pages as ``document`` (alias of "pages"); try ``page`` for forward compat.
    _SUBCOMMANDS = ("document", "page")

    def __init__(self, ctx: Any, fallback_to_markdown: bool | None = None) -> None:
        self.ctx = ctx
        if fallback_to_markdown is None:
            fallback_to_markdown = bool(_docs_config(ctx).get("fallback_to_markdown", True))
        self.fallback_to_markdown = fallback_to_markdown
        self._tracker: Any = None
        self._fallback: RepoMarkdownDocsAdapter | None = None

    @property
    def tracker(self) -> Any:
        if self._tracker is None:
            try:
                from tracker_adapter import PlaneTrackerAdapter
            except ImportError:  # pragma: no cover - package-style import
                from scripts.tracker_adapter import PlaneTrackerAdapter  # type: ignore[no-redef]
            self._tracker = PlaneTrackerAdapter(self.ctx)
        return self._tracker

    @property
    def fallback(self) -> RepoMarkdownDocsAdapter:
        if self._fallback is None:
            self._fallback = RepoMarkdownDocsAdapter(self.ctx)
        return self._fallback

    def connection_info(self) -> dict[str, Any]:
        info = dict(self.tracker.connection_info())
        info["provider"] = self.provider
        info["fallback_to_markdown"] = self.fallback_to_markdown
        return info

    # -- planecli plumbing -----------------------------------------------------
    def _page(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        if not shutil.which("planecli"):
            return subprocess.CompletedProcess(args, 127, "", "planecli não encontrado no PATH")
        env = self.tracker.build_cli_env()
        last: subprocess.CompletedProcess[str] | None = None
        for sub in self._SUBCOMMANDS:
            try:
                r = subprocess.run(
                    ["planecli", "--no-cache", sub, *args],
                    capture_output=True,
                    text=True,
                    check=False,
                    env=env,
                    timeout=30,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                return subprocess.CompletedProcess(args, 126, "", str(exc))
            if r.returncode == 0:
                return r
            last = r
            if "unknown command" not in f"{r.stderr}{r.stdout}".lower():
                break
        assert last is not None
        return last

    def _fail(self, action: str, detail: str) -> None:
        detail = (detail or "").strip().replace("\n", " ")[:200] or "erro desconhecido"
        if not self.fallback_to_markdown:
            raise RuntimeError(
                f"Plane Pages indisponível ao {action}: {detail} "
                "(docs.fallback_to_markdown=false; nenhum fallback aplicado)."
            )
        print(
            f"[aviso] Plane Pages indisponível ao {action} ({detail}); "
            "usando fallback repo-markdown.",
            file=sys.stderr,
        )

    def _project(self) -> str:
        return str(self.tracker.project or "").strip()

    # -- API -------------------------------------------------------------------
    def publish(
        self,
        *,
        title: str,
        content: str,
        kind: str = "doc",
        slug: str = "",
        issue_id: str = "",
    ) -> DocRecord:
        kind = _norm_kind(kind)
        args = ["create", "--title", title, "--content", content, "--json"]
        project = self._project()
        if project:
            args += ["-p", project]
        r = self._page(args)
        if r.returncode != 0:
            self._fail("publicar", (r.stderr or r.stdout))
            return self.fallback.publish(
                title=title, content=content, kind=kind, slug=slug, issue_id=issue_id
            )
        try:
            data = json.loads(r.stdout)
        except Exception:
            data = {}
        if not isinstance(data, dict):
            data = {}
        doc_id = str(data.get("id") or "").strip()
        url = str(data.get("url") or "").strip()
        if not url:
            info = self.tracker.connection_info()
            base, ws = info.get("base_url", ""), info.get("workspace", "")
            url = f"{base}/{ws}/pages/{doc_id}" if (base and ws and doc_id) else doc_id
        return DocRecord(
            id=doc_id or _slugify(slug or title),
            title=title,
            kind=kind,
            path_or_url=url,
            provider=self.provider,
            issue_id=(issue_id or "").strip(),
            updated_at=str(data.get("updated_at") or _now_iso()),
        )

    def read(self, ref: str) -> str | None:
        ref = str(ref or "").strip()
        if not ref:
            return None
        local = self.fallback.read(ref) if getattr(self.ctx, "repo_root", None) else None
        args = ["show", ref, "--json"]
        project = self._project()
        if project:
            args += ["-p", project]
        r = self._page(args)
        if r.returncode != 0:
            if local is not None:
                return local
            self._fail("ler", (r.stderr or r.stdout))
            return self.fallback.read(ref)
        try:
            data = json.loads(r.stdout)
        except Exception:
            return (r.stdout or "").strip() or None
        if isinstance(data, dict):
            for key in ("content", "description_html", "description_stripped", "description", "body"):
                if data.get(key):
                    return str(data[key])
        return (r.stdout or "").strip() or None

    def list_docs(self, *, kind: str = "") -> list[DocRecord]:
        wanted = str(kind or "").strip().lower()
        args = ["ls", "--json"]
        project = self._project()
        if project:
            args += ["-p", project]
        r = self._page(args)
        if r.returncode != 0:
            self._fail("listar", (r.stderr or r.stdout))
            return self.fallback.list_docs(kind=wanted)
        try:
            data = json.loads(r.stdout)
        except Exception:
            data = []
        if isinstance(data, dict) and isinstance(data.get("results"), list):
            data = data["results"]
        records: list[DocRecord] = []
        info = self.tracker.connection_info()
        for item in data if isinstance(data, list) else []:
            if not isinstance(item, dict):
                continue
            title = str(item.get("name") or item.get("title") or "").strip()
            doc_id = str(item.get("id") or "").strip()
            first = title.lower().split(" ", 1)[0].strip(":-[]") if title else ""
            rec_kind = first if first in KIND_DIRS else "doc"
            if wanted and rec_kind != wanted:
                continue
            base, ws = info.get("base_url", ""), info.get("workspace", "")
            url = str(item.get("url") or "") or (
                f"{base}/{ws}/pages/{doc_id}" if (base and ws and doc_id) else doc_id
            )
            records.append(
                DocRecord(
                    id=doc_id,
                    title=title,
                    kind=rec_kind,
                    path_or_url=url,
                    provider=self.provider,
                    updated_at=str(item.get("updated_at") or ""),
                )
            )
        return records


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------


def get_docs_adapter(ctx: Any, provider_override: str = "") -> DocsAdapter:
    config_docs = _docs_config(ctx)
    provider = str(provider_override or config_docs.get("provider") or "repo-markdown").strip().lower()
    if provider in ("repo-markdown", "markdown"):
        return RepoMarkdownDocsAdapter(ctx)
    if provider in ("plane-pages", "plane"):
        return PlanePagesDocsAdapter(ctx)
    if provider == "confluence":
        raise NotImplementedError(
            "Docs provider 'confluence' está planejado para a Fase 4 (v0.4.0) do ROADMAP. "
            "Provedores ativos hoje: repo-markdown, plane-pages."
        )
    raise ValueError(
        f"Docs provider desconhecido: '{provider}'. Provedores ativos hoje: repo-markdown, plane-pages."
    )


__all__ = [
    "DocRecord",
    "DocsAdapter",
    "PlanePagesDocsAdapter",
    "RepoMarkdownDocsAdapter",
    "get_docs_adapter",
]
