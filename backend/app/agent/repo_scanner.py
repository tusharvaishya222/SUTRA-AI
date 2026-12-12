"""Live repository scanner with Layer 1 ACL projection for code and doc evidence."""

from __future__ import annotations

import asyncio
import copy
import os
import re
from collections import OrderedDict
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.core.auth import UserContext
from app.core.dlp import scan_and_sanitize

_SKIP_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "__pycache__",
        "dist",
        "build",
        ".next",
        ".pytest_cache",
        ".ruff_cache",
    }
)
_CODE_EXTS = frozenset(
    {
        ".go",
        ".py",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".java",
        ".rs",
        ".yaml",
        ".yml",
        ".json",
        ".toml",
        ".sql",
        ".sh",
    }
)
_DOC_EXTS = frozenset({".md", ".mdx", ".txt", ".rst"})
# Folders that hold test doubles, CI config or marketing pages: a keyword hit there is not
# evidence that the product supports something (e.g. OpenBao's mockv4.go, nightly CI matrices,
# blog posts and the docs sidebar all mention MongoDB without any MongoDB support).
_SKIP_DIR_PARTS = frozenset(
    {
        ".github",
        ".circleci",
        ".gitlab",
        "testdata",
        "test-fixtures",
        "mocks",
        "__mocks__",
        "fakes",
        "blog",
        "news",
        "community",
        "ecosystem",
    }
)
_SKIP_FILENAMES = frozenset(
    {"CHANGELOG.md", "CODEOWNERS", "sidebars.ts", "sidebars.js", "sidebars.json"}
)
_MAX_FILE_BYTES = 256 * 1024

_STOPWORDS = frozenset(
    {
        "kya",
        "hai",
        "hain",
        "pe",
        "par",
        "me",
        "mein",
        "se",
        "ko",
        "ka",
        "ki",
        "ke",
        "chalega",
        "chalta",
        "milega",
        "karta",
        "karo",
        "karun",
        "batao",
        "ruko",
        "haan",
        "nahi",
        "saath",
        "liye",
        "hoga",
        "the",
        "for",
        "and",
        "with",
        "does",
        "can",
        "is",
        "in",
        "on",
        "of",
        "to",
        "or",
        "an",
        "as",
        "by",
        "from",
        "support",
        "supported",
        "rotation",
        "rotate",
        "password",
        "openbao",
        "unverified",
        "target",
        "default",
        "unknown",
        "check",
        "field",
        "note",
        "workaround",
        "work",
        "works",
        "working",
        "how",
        "what",
        "where",
        "when",
        "why",
        "which",
        "about",
        "please",
        "explain",
        "tell",
        "show",
        "enable",
        "enabled",
        "use",
        "using",
        "have",
        "has",
        "will",
        "would",
        "could",
        "should",
    }
)

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_.-]{1,}")
_BARE_VERSION_RE = re.compile(r"^v?\d+(?:\.\d+)*[a-z]?$", re.IGNORECASE)
_IGNORED_PRODUCT_PHRASES = frozenset({"unverified target", "unknown", ""})

_PRODUCT_TERM_ALIASES: dict[str, tuple[str, ...]] = {
    "postgresql": ("postgresql", "postgres"),
    "influxdb": ("influxdb", "influx"),
    "mongodb": ("mongodb", "mongo"),
    "cockroachdb": ("cockroachdb", "cockroach"),
    "yugabytedb": ("yugabytedb", "yugabyte"),
}


def _is_test_file(path: Path) -> bool:
    """Tests and test doubles (mock*/fake* files) are never evidence of product support."""
    name = path.name.lower()
    stem = path.stem.lower()
    if name.startswith("test_") or name.endswith(
        ("_test.go", ".test.ts", ".test.tsx", ".test.js", ".spec.ts", ".spec.js")
    ):
        return True
    return (
        stem.startswith(("mock", "fake"))
        or stem.endswith(("_mock", "_mocks", "_fake"))
        or "_mock_" in stem
    )


def iter_repo_files(repo_dir: Path) -> Iterator[Path]:
    """Yield regular files under repo_dir without following symlinks or leaving the repo.

    A synced repo is untrusted: a committed symlink such as ``notes.md -> /proc/self/environ``
    must never be read, so symlinked files and directories are skipped and every path is
    checked to resolve inside the repo root.
    """
    root = repo_dir.resolve()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in _SKIP_DIRS
            and d not in _SKIP_DIR_PARTS
            and not (Path(dirpath) / d).is_symlink()
        )
        for fname in sorted(filenames):
            path = Path(dirpath) / fname
            if path.is_symlink() or not path.is_file():
                continue
            try:
                if not path.resolve().is_relative_to(root):
                    continue
            except OSError:
                continue
            yield path


def _is_doc_file(rel_posix: str, ext: str) -> bool:
    return ext in _DOC_EXTS or "website/content/docs/" in rel_posix


def _extract_terms(text: str) -> list[str]:
    """Extract meaningful lowercase tokens excluding stopwords and bare version numbers."""
    if not text:
        return []
    terms: list[str] = []
    seen: set[str] = set()
    for match in _TOKEN_RE.findall(text.lower()):
        tok = match.strip("._-")
        if len(tok) < 2:
            continue
        if tok in _STOPWORDS or _BARE_VERSION_RE.match(tok):
            continue
        if tok not in seen:
            seen.add(tok)
            terms.append(tok)
    return terms


def _product_required_terms(product: str | None) -> list[str]:
    """Return normalized core product tokens, ignoring bare versions and placeholder names."""
    if not product:
        return []
    cleaned = product.strip().lower()
    if cleaned in _IGNORED_PRODUCT_PHRASES:
        return []
    return _extract_terms(cleaned)


def _term_variants(term: str) -> tuple[str, ...]:
    variants = list(_PRODUCT_TERM_ALIASES.get(term, (term,)))
    if "_" in term or "-" in term:
        alt = term.replace("_", "-") if "_" in term else term.replace("-", "_")
        if alt not in variants:
            variants.append(alt)
    return tuple(variants)


def _term_in_text(term: str, lowered_text: str) -> bool:
    for variant in _term_variants(term):
        if "-" in variant or "_" in variant or "." in variant:
            if variant in lowered_text:
                return True
        elif variant in lowered_text and _word_pattern(variant).search(lowered_text):
            return True
    return False


@lru_cache(maxsize=512)
def _word_pattern(variant: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![a-z0-9]){re.escape(variant)}(?![a-z0-9])")


_BOILERPLATE_PREFIXES = ("import ", "package ", "from ", "//", "#", "/*", "*", "\"", "'")


def _find_best_line(lines: list[str], terms: list[str]) -> tuple[int, str, list[str]]:
    terms = list(dict.fromkeys(terms))
    best_line_num = 1
    best_excerpt = ""
    best_hits: list[str] = []
    best_score = -1.0

    for idx, raw_line in enumerate(lines, start=1):
        low_line = raw_line.lower()
        hits = [t for t in terms if _term_in_text(t, low_line)]
        if not hits:
            continue
        score = float(len(hits))
        if low_line.strip().startswith(_BOILERPLATE_PREFIXES):
            score -= 0.5
        if score > best_score:
            best_score = score
            best_line_num = idx
            best_excerpt = raw_line.strip()[:160]
            best_hits = hits
    return best_line_num, best_excerpt, best_hits


_SCAN_CACHE: OrderedDict[tuple[Any, ...], dict[str, Any]] = OrderedDict()
_SCAN_CACHE_MAX = 128
_MAX_FILES_SCANNED = 20_000


def _repo_stamp(repo_dir: Path) -> int:
    """A cheap change marker: git updates .git/index or FETCH_HEAD on every sync."""
    stamp = 0
    for marker in (repo_dir / ".git" / "index", repo_dir / ".git" / "FETCH_HEAD", repo_dir):
        try:
            stamp = max(stamp, marker.stat().st_mtime_ns)
        except OSError:
            continue
    return stamp


_CorpusEntry = tuple[str, bool, str, str]  # (rel_posix, is_doc, content, rel+content lowered)
_CORPUS_CACHE: dict[str, tuple[int, list[_CorpusEntry]]] = {}


def _load_corpus(root: Path) -> list[_CorpusEntry]:
    """Read the scannable files once per repo state (OpenBao: ~3,700 files, ~15 MB)."""
    stamp = _repo_stamp(root)
    cached = _CORPUS_CACHE.get(str(root))
    if cached is not None and cached[0] == stamp:
        return cached[1]
    corpus: list[_CorpusEntry] = []
    for path in iter_repo_files(root):
        if len(corpus) >= _MAX_FILES_SCANNED:
            break
        if path.name in _SKIP_FILENAMES or _is_test_file(path):
            continue
        ext = path.suffix.lower()
        rel_posix = path.relative_to(root).as_posix()
        is_doc = _is_doc_file(rel_posix, ext)
        if not is_doc and ext not in _CODE_EXTS:
            continue
        try:
            if path.stat().st_size > _MAX_FILE_BYTES:
                continue
            content = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        corpus.append((rel_posix, is_doc, content, f"{rel_posix.lower()}\n{content.lower()}"))
    _CORPUS_CACHE[str(root)] = (stamp, corpus)
    return corpus


def warm_repo_cache(repo_dir: Path) -> int:
    """Pre-load the corpus (call off the event loop after a sync) so the first question is fast."""
    if not repo_dir.is_dir():
        return 0
    return len(_load_corpus(repo_dir.resolve()))


def scan_repository(
    repo_dir: Path,
    repo_slug: str,
    query: str = "",
    *,
    product: str | None = None,
    capability: str | None = None,
    auth_mode: str | None = None,
    max_matches: int = 8,
) -> dict[str, Any]:
    """Scan synced repository code and docs for evidence matching query/product/auth.

    Results are cached per repo state, so repeated questions in a call do not re-walk the tree.
    """
    key = (
        str(repo_dir),
        repo_slug,
        query,
        product,
        capability,
        auth_mode,
        max_matches,
        _repo_stamp(repo_dir),
    )
    cached = _SCAN_CACHE.get(key)
    if cached is not None:
        _SCAN_CACHE.move_to_end(key)
        return copy.deepcopy(cached)
    result = _scan_repository_uncached(
        repo_dir,
        repo_slug,
        query,
        product=product,
        capability=capability,
        auth_mode=auth_mode,
        max_matches=max_matches,
    )
    _SCAN_CACHE[key] = copy.deepcopy(result)
    while len(_SCAN_CACHE) > _SCAN_CACHE_MAX:
        _SCAN_CACHE.popitem(last=False)
    return result


async def scan_repository_async(repo_dir: Path, repo_slug: str, **kwargs: Any) -> dict[str, Any]:
    """Run the (blocking, file-walking) scan off the event loop so live sessions don't stall."""
    return await asyncio.to_thread(scan_repository, repo_dir, repo_slug, **kwargs)


def _scan_repository_uncached(
    repo_dir: Path,
    repo_slug: str,
    query: str = "",
    *,
    product: str | None = None,
    capability: str | None = None,
    auth_mode: str | None = None,
    max_matches: int = 8,
) -> dict[str, Any]:
    if not repo_dir.is_dir():
        return {
            "repo_slug": repo_slug,
            "repo_present": False,
            "files_scanned": 0,
            "search_terms": [],
            "evidence_found": False,
            "code_matches": [],
            "doc_matches": [],
            "code_match_count": 0,
            "doc_match_count": 0,
        }

    req_product_terms = _product_required_terms(product)
    auth_terms = _extract_terms(auth_mode or "")
    cap_terms = _extract_terms((capability or "").replace("_", " "))
    query_terms = _extract_terms(query)

    all_search_terms: list[str] = []
    for t in [*req_product_terms, *auth_terms, *cap_terms, *query_terms]:
        if t not in all_search_terms:
            all_search_terms.append(t)

    if not all_search_terms:
        return {
            "repo_slug": repo_slug,
            "repo_present": True,
            "files_scanned": 0,
            "search_terms": [],
            "evidence_found": False,
            "code_matches": [],
            "doc_matches": [],
            "code_match_count": 0,
            "doc_match_count": 0,
        }

    files_scanned = 0
    code_candidates: list[tuple[int, dict[str, Any]]] = []
    doc_candidates: list[tuple[int, dict[str, Any]]] = []

    for rel_posix, is_doc, content, combined_lower in _load_corpus(repo_dir.resolve()):
        files_scanned += 1

        if req_product_terms and not all(
            _term_in_text(term, combined_lower) for term in req_product_terms
        ):
            continue

        # A specific auth mode must appear in the same file as the product; a product
        # named in one file and the auth mode in another proves nothing.
        if auth_terms and req_product_terms and not any(
            _term_in_text(t, combined_lower) for t in auth_terms
        ):
            continue

        matched_terms = [t for t in all_search_terms if _term_in_text(t, combined_lower)]
        if not matched_terms:
            continue

        # When a specific auth_mode was requested alongside a known product (e.g.
        # "PostgreSQL 16" + "kerberos_fips"), require either auth_terms or non-product
        # query_terms to be substantiated in at least one file, unless auth_terms is empty.
        extra_score = 0
        if auth_terms and any(_term_in_text(t, combined_lower) for t in auth_terms):
            extra_score += 3
        if req_product_terms and all(_term_in_text(t, rel_posix.lower()) for t in req_product_terms):
            extra_score += 2

        lines = content.splitlines()
        line_num, excerpt, line_hits = _find_best_line(
            lines, [*auth_terms, *req_product_terms, *matched_terms]
        )
        if not excerpt:
            excerpt = rel_posix
        entry = {
            "file": rel_posix,
            "line": line_num,
            "file_line": f"{rel_posix}:{line_num}",
            "excerpt": excerpt,
            "matched_terms": list(dict.fromkeys(line_hits or matched_terms)),
        }
        score = len(matched_terms) + extra_score
        if is_doc:
            doc_candidates.append((score, entry))
        else:
            code_candidates.append((score, entry))

    code_candidates.sort(key=lambda item: item[0], reverse=True)
    doc_candidates.sort(key=lambda item: item[0], reverse=True)

    code_matches = [entry for _, entry in code_candidates[:max_matches]]
    doc_matches = [entry for _, entry in doc_candidates[:max_matches]]
    total_code_hits = len(code_candidates)
    total_doc_hits = len(doc_candidates)

    return {
        "repo_slug": repo_slug,
        "repo_present": True,
        "files_scanned": files_scanned,
        "search_terms": all_search_terms,
        "evidence_found": bool(code_matches or doc_matches),
        "code_matches": code_matches,
        "doc_matches": doc_matches,
        "code_match_count": total_code_hits,
        "doc_match_count": total_doc_hits,
    }


def project_repo_scan(scan: dict[str, Any], user_ctx: UserContext) -> dict[str, Any]:
    """Project repo scan results for the caller's role (no file paths/code for non-devs)."""
    terms_union: list[str] = []
    for m in [*scan.get("code_matches", []), *scan.get("doc_matches", [])]:
        for t in m.get("matched_terms", []):
            safe_t = scan_and_sanitize(str(t), user_ctx).sanitized_text
            if safe_t and safe_t not in terms_union:
                terms_union.append(safe_t)

    citations: list[str] = []
    if scan.get("evidence_found"):
        citations.append(
            f"{scan['repo_slug']} repo scan "
            f"({scan['code_match_count']} code, {scan['doc_match_count']} doc matches)"
        )

    projected: dict[str, Any] = {
        "repo_slug": scan["repo_slug"],
        "repo_present": scan["repo_present"],
        "files_scanned": scan["files_scanned"],
        "search_terms": [
            scan_and_sanitize(str(t), user_ctx).sanitized_text for t in scan["search_terms"]
        ],
        "evidence_found": scan["evidence_found"],
        "code_match_count": scan["code_match_count"],
        "doc_match_count": scan["doc_match_count"],
        "matched_terms": terms_union,
        "citations": citations,
    }
    if user_ctx.can_view_code_provenance:
        projected["code_matches"] = list(scan.get("code_matches", []))
        projected["doc_matches"] = list(scan.get("doc_matches", []))
    return projected
