"""Live repository scanner with Layer 1 ACL projection for code and doc evidence."""

from __future__ import annotations

import re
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
_SKIP_FILENAMES = frozenset({"CHANGELOG.md", "CODEOWNERS"})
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
    name = path.name.lower()
    return name.startswith("test_") or name.endswith(
        ("_test.go", ".test.ts", ".test.tsx", ".test.js", ".spec.ts", ".spec.js")
    )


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
        else:
            if re.search(rf"(?<![a-z0-9]){re.escape(variant)}(?![a-z0-9])", lowered_text):
                return True
    return False


def _find_best_line(lines: list[str], terms: list[str]) -> tuple[int, str, list[str]]:
    best_line_num = 1
    best_excerpt = ""
    best_hits: list[str] = []
    best_score = -1

    for idx, raw_line in enumerate(lines, start=1):
        low_line = raw_line.lower()
        hits = [t for t in terms if _term_in_text(t, low_line)]
        if len(hits) > best_score:
            best_score = len(hits)
            best_line_num = idx
            best_excerpt = raw_line.strip()[:160]
            best_hits = hits
    return best_line_num, best_excerpt, best_hits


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
    """Scan synced repository code and docs for real evidence matching query/product/auth."""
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

    for path in sorted(repo_dir.rglob("*")):
        if not path.is_file():
            continue
        if any(part in _SKIP_DIRS for part in path.parts):
            continue
        if path.name in _SKIP_FILENAMES or _is_test_file(path):
            continue
        ext = path.suffix.lower()
        rel_posix = path.relative_to(repo_dir).as_posix()
        is_doc = _is_doc_file(rel_posix, ext)
        if not is_doc and ext not in _CODE_EXTS:
            continue
        try:
            if path.stat().st_size > _MAX_FILE_BYTES:
                continue
            content = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        files_scanned += 1
        combined_lower = f"{rel_posix.lower()}\n{content.lower()}"

        if req_product_terms and not all(
            _term_in_text(term, combined_lower) for term in req_product_terms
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
            "matched_terms": line_hits or matched_terms,
        }
        score = len(matched_terms) + extra_score
        if is_doc:
            doc_candidates.append((score, entry))
        else:
            code_candidates.append((score, entry))

    code_candidates.sort(key=lambda item: item[0], reverse=True)
    doc_candidates.sort(key=lambda item: item[0], reverse=True)

    # If a specific non-default auth_mode was given alongside a product, and neither
    # auth_mode nor query matched beyond the bare product name, still require auth_mode
    # match if any auth_terms were supplied and the product itself is unverified/unmatched
    # for that auth_mode.
    if auth_terms:
        has_auth_hit = any(
            any(t in auth_terms for t in item[1]["matched_terms"])
            or any(_term_in_text(t, item[1]["excerpt"].lower()) for t in auth_terms)
            for item in [*code_candidates, *doc_candidates]
        )
        if not has_auth_hit and req_product_terms:
            # Check full content of matched files for auth_terms before discarding
            confirmed_auth = False
            for _, entry in [*code_candidates, *doc_candidates]:
                fpath = repo_dir / entry["file"]
                if fpath.is_file():
                    txt = fpath.read_text(encoding="utf-8", errors="ignore").lower()
                    if any(_term_in_text(t, txt) for t in auth_terms):
                        confirmed_auth = True
                        break
            if not confirmed_auth:
                code_candidates = []
                doc_candidates = []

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
        "search_terms": scan["search_terms"],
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
