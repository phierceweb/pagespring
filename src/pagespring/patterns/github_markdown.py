"""github_markdown: a repo's ``.md`` and ``.mdx`` files from the git-trees API, scoped by a tree or
blob URL, ordered by a root ``documentation.md`` TOC or by path, MDX reduced to markdown."""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import quote, urljoin, urlparse

from pw_foundation.log import get_logger
from pw_foundation.utils.hashing import content_hash
from pw_foundation.utils.slugify import slugify

from pagespring import http, raw_io
from pagespring.base import AcquireResult
from pagespring.liveness import CrawlProgress
from pagespring.patterns._gitbook import lead_with_front_matter_title
from pagespring.patterns._md_code import outside_code
from pagespring.patterns._md_hidden import strip_hidden_blocks
from pagespring.patterns._mdx import mdx_to_markdown
from pagespring.patterns._ordering import natural_key as _natural_key
from pagespring.patterns._site import raw_stem

log = get_logger(__name__)

_API = "https://api.github.com"
_RAW = "https://raw.githubusercontent.com"
_MAX_FILES = 2000  # safety cap so an unscoped huge repo can't fan out forever
_EXTENSIONS = (".md", ".mdx")
# Never content; documentation.md doubles as the TOC source.
_META = {"documentation", "license", "contributing", "changelog"}
# A directory's own index page, read before its siblings.
_INDEX = {"readme", "index"}
_LINK_RE = re.compile(r"\]\(([^)]+)\)")
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_MD_IMAGE_RE = re.compile(r"(!\[[^\]]*\]\()([^)\s]+)")
_INLINE_IMG_RE = re.compile(r"""(<img\b[^>]*?\bsrc=["'])([^"']+)""", re.IGNORECASE)
_SOURCE_RE = re.compile(r"<!-- source: (\S+) -->")


def _parse_repo(url: str) -> tuple[str, str, str | None, str]:
    """(owner, repo, branch|None, subdir) from a github.com URL."""
    parts = [p for p in urlparse(url).path.split("/") if p]
    owner, repo = parts[0], parts[1]
    branch, subdir = None, ""
    if len(parts) >= 4 and parts[2] in ("tree", "blob"):
        branch, rest = parts[3], "/".join(parts[4:])
        # A tree URL names the directory to crawl; a blob names one file, so its
        # parent directory is the scope.
        subdir = rest if parts[2] == "tree" else rest.rpartition("/")[0]
    return owner, repo, branch, subdir


def _default_branch(owner: str, repo: str) -> str:
    _f, body = http.fetch_text(f"{_API}/repos/{owner}/{repo}")
    return str(json.loads(body).get("default_branch", "main"))


def _list_md(owner: str, repo: str, branch: str, subdir: str) -> tuple[dict[str, str], bool]:
    """All .md/.mdx blobs under subdir (recursive) -> ({path: raw URL}, tree_truncated)."""
    _f, body = http.fetch_text(f"{_API}/repos/{owner}/{repo}/git/trees/{branch}?recursive=1")
    data = json.loads(body)
    prefix = (subdir.rstrip("/") + "/") if subdir else ""
    out: dict[str, str] = {}
    for node in data.get("tree", []):
        path = node.get("path", "")
        if (
            node.get("type") == "blob"
            and path.lower().endswith(_EXTENSIONS)
            and path.startswith(prefix)
        ):
            # The key stays the real path; only the fetch URL is encoded, or a
            # space or non-ASCII name raises InvalidURL and the file is dropped.
            out[path] = f"{_RAW}/{owner}/{repo}/{quote(branch)}/{quote(path)}"
    # GitHub's own signal: the tree listing itself was cut short, so files are
    # missing before any cap of ours applies.
    tree_truncated = bool(data.get("truncated"))
    if tree_truncated:
        log.warning("github_markdown.tree_truncated", repo=f"{owner}/{repo}")
    return out, tree_truncated


def _stem(path: str) -> str:
    """The file name, lowercased, without its extension."""
    return path.rsplit("/", 1)[-1].rpartition(".")[0].lower()


def _is_meta(path: str) -> bool:
    """Repo meta, not content. README only at the root — below it, a README is the
    directory's own index page."""
    stem = _stem(path)
    return stem in _META or (stem == "readme" and "/" not in path)


def _reading_key(path: str) -> tuple[tuple[object, ...], ...]:
    """Natural order per path segment, a directory's README or index ahead of its siblings."""
    *dirs, name = path.split("/")
    first = () if _stem(name) in _INDEX else _natural_key(Path(name))
    return (*(_natural_key(Path(seg)) for seg in dirs), first)


def _ordered_content(md: dict[str, str]) -> list[str]:
    """Content paths in TOC order (via a root documentation.md if present, e.g.
    Laravel) else by path; meta excluded."""
    ordered: list[str] = []
    if "documentation.md" in md:
        try:
            _f, toc = http.fetch_text(md["documentation.md"])
        except Exception:
            toc = ""
        for target in _LINK_RE.findall(toc):
            seg = target.split("#")[0].split("?")[0].rstrip("/").rsplit("/", 1)[-1]
            name = re.sub(r"\.md$", "", seg) + ".md"
            if name in md and not _is_meta(name) and name not in ordered:
                ordered.append(name)
    rest = sorted((p for p in md if p not in ordered and not _is_meta(p)), key=_reading_key)
    return ordered + rest


def _copy_of(path: str, body: str, staged: dict[str, str]) -> str | None:
    """The staged page ``body`` is byte-identical to, else None after recording it as staged."""
    digest = content_hash(body)
    if digest in staged:
        return staged[digest]
    staged[digest] = path
    return None


def _resolve_images(md: str, source_url: str) -> str:
    """Relative image refs resolved against the page's raw URL, outside code; a ref with a
    scheme, an anchor or a leading ``/`` is left alone."""

    def absolute(m: re.Match[str]) -> str:
        lead, target = m.group(1, 2)
        if _SCHEME_RE.match(target) or target.startswith(("/", "#")):
            return f"{lead}{target}"
        return f"{lead}{urljoin(source_url, target)}"

    return outside_code(
        md, lambda text: _INLINE_IMG_RE.sub(absolute, _MD_IMAGE_RE.sub(absolute, text))
    )


def _page_markdown(page: Path) -> tuple[str, int]:
    """The page as staged, and how many hidden blocks left it."""
    text = raw_io.read_page(page)
    mdx = raw_io.logical_name(page).endswith(".mdx")
    md = lead_with_front_matter_title(mdx_to_markdown(text) if mdx else text)
    source = _SOURCE_RE.search(text)
    if source:
        md = _resolve_images(md, source.group(1))
    if mdx:
        return md, 0
    # Last: CommonMark knows no front matter, so it can pair an opener there with a later closer.
    md, removed, refused = strip_hidden_blocks(md)
    if refused:
        log.info("github_markdown.hidden_kept", page=raw_io.logical_name(page), reasons=refused)
    return md, removed


class GitHubMarkdownPattern:
    name = "github_markdown"
    single_fetch = False
    opt_in = False

    def match(self, url: str) -> bool:
        p = urlparse(url)
        if p.netloc.lower() not in ("github.com", "www.github.com"):
            return False
        parts = [s for s in p.path.split("/") if s]
        # Release assets, raw files and source archives are single files their own
        # pattern ingests; claiming them here would crawl the repo's markdown instead.
        if len(parts) == 2:
            return True
        if len(parts) >= 4 and parts[2] == "tree":
            return True
        return len(parts) >= 5 and parts[2] == "blob" and parts[-1].lower().endswith(_EXTENSIONS)

    def acquire(self, url: str, workdir: Path) -> AcquireResult:
        owner, repo, branch, subdir = _parse_repo(url)
        branch = branch or _default_branch(owner, repo)
        md, tree_truncated = _list_md(owner, repo, branch, subdir)
        order = _ordered_content(md)
        cap = http.page_cap(_MAX_FILES)
        truncated = len(order) > cap or tree_truncated
        if len(order) > cap:
            log.warning("github_markdown.capped", found=len(order), cap=cap)
            order = order[:cap]

        raw_dir = workdir / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        saved = 0
        lost = 0
        staged: dict[str, str] = {}
        progress = CrawlProgress("github_markdown")
        for i, path in enumerate(order):
            progress.report(staged=saved, lost=lost)
            try:
                _f, body = http.fetch_text(md[path])
            except Exception as exc:
                lost += 1
                log.warning("github_markdown.fetch_error", file=path, error=str(exc))
            else:
                if (original := _copy_of(path, body, staged)) is not None:
                    log.info("github_markdown.duplicate_page", file=path, of=original)
                else:
                    # Any case of the extension is listed; normalize matches a lowercase one.
                    base, _dot, ext = path.rpartition(".")
                    raw_io.write_page(
                        raw_dir,
                        f"{i:04d}-{raw_stem(base)}.{ext.lower()}",
                        f"<!-- source: {md[path]} -->\n\n{body}\n",
                    )
                    saved += 1
            http.polite_sleep()

        # A last segment alone collides: "docs" for every repo that keeps its manual
        # there, "guide" for both locales of docs/<lang>/guide.
        scope = subdir.strip("/").replace("/", "-")
        slug_base = f"{owner}-{repo}-{scope}" if scope else f"{owner}-{repo}"
        slug = slugify(slug_base) or "docs"
        log.info(
            "github_markdown.acquire",
            repo=f"{owner}/{repo}",
            branch=branch,
            pages=saved,
            slug=slug,
            truncated=truncated,
            lost=lost,
        )
        return AcquireResult(
            raw_dir=raw_dir,
            kind="markdown",
            slug=slug,
            pages=saved,
            truncated=truncated,
            lost=lost,
        )

    def normalize(self, acq: AcquireResult, workdir: Path) -> Path:
        found = [p for ext in _EXTENSIONS for p in raw_io.pages(acq.raw_dir, f"*{ext}")]
        pages = sorted(found, key=raw_io.logical_name)
        parts = [_page_markdown(p) for p in pages]
        out = workdir / f"{acq.slug}.md"
        out.write_text("\n\n---\n\n".join(md for md, _removed in parts), encoding="utf-8")
        log.info(
            "github_markdown.normalize",
            slug=acq.slug,
            out=str(out),
            pages=len(parts),
            hidden_removed=sum(removed for _md, removed in parts),
        )
        return out
