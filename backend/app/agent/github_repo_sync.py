"""GitHub repository synchronization & diff path inference for Sutra Code Truth."""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.agent.codeowners import CodeOwnersRouter
from app.agent.knowledge_builder import KnowledgeBuilder
from app.agent.openbao_scanner import OpenBaoScanner
from app.agent.repo_scanner import iter_repo_files, warm_repo_cache
from app.ports.stores import CapabilityStore

_GITHUB_URL_RE = re.compile(
    r"^https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$"
)
_DIFF_FILE_RE = re.compile(r"^diff --git a/(\S+) b/(\S+)", re.MULTILINE)

# Sutra only ever reads upstream repositories (openbao/openbao and any repo a reviewer syncs).
# Anything that could write to a remote, or create local commits/tags that might later be
# pushed, is refused here so no code path can touch upstream code, CODEOWNERS or maintainers.
READ_ONLY_GIT_SUBCOMMANDS = frozenset({"clone", "fetch", "pull"})


# The one repository whose synced records are approved without review (the demo's source).
CANONICAL_DEMO_REPO = "openbao/openbao"


def _as_pending_fork_record(cap: dict[str, Any], repo_slug: str) -> dict[str, Any]:
    """Turn an OpenBao-shaped record from another repo into its own pending record.

    The id gets a per-repo prefix so a fork never overwrites the approved demo records.
    """
    safe = re.sub(r"[^a-z0-9]+", "-", repo_slug.lower()).strip("-")
    record = dict(cap)
    record["id"] = f"fork-{safe}-{cap['id']}"
    record["release_citation"] = f"{cap['release_citation']} ({repo_slug} sync, pending review)"
    record["trust_score"] = 0.5
    record["review_status"] = "pending"
    record["approved_by"] = None
    return record


class UpstreamWriteRefusedError(PermissionError):
    """Raised when code tries to run a git command that is not read-only."""


def git_subcommand(args: list[str]) -> str:
    """Return the git subcommand in args, skipping `-C <dir>` and other leading options."""
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "-C" or arg == "-c":
            i += 2
            continue
        if arg.startswith("-"):
            i += 1
            continue
        return arg
    return ""


def _checked_out_branch(repo_dir: Path) -> str | None:
    """Branch a clone has checked out, read from .git/HEAD (None if detached or unreadable)."""
    try:
        head = (repo_dir / ".git" / "HEAD").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    prefix = "ref: refs/heads/"
    if not head.startswith(prefix):
        return None
    branch = re.sub(r"[^A-Za-z0-9_./-]", "", head[len(prefix):])
    return branch or None


def assert_read_only_git(args: list[str]) -> None:
    sub = git_subcommand(args)
    if sub not in READ_ONLY_GIT_SUBCOMMANDS:
        raise UpstreamWriteRefusedError(
            f"git {sub or '(none)'} refused: Sutra only clones, fetches and pulls upstream repos"
        )

# Credential-shaped strings are masked before any repo text is indexed.
_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}\b"),
    re.compile(r"\b(?:sk|rk|pk)_(?:live|test)_[0-9A-Za-z]{8,}\b"),
    re.compile(r"\bgh[pousr]_[0-9A-Za-z]{20,}\b"),
    re.compile(r"\bxox[abprs]-[0-9A-Za-z-]{10,}\b"),
    re.compile(
        r"(?i)\b([a-z0-9_]*(?:secret|token|passw(?:or)?d|api[_-]?key)[a-z0-9_]*)"
        r"(\s*[:=]\s*)(['\"])[^'\"\n]{6,}\3"
    ),
)


def redact_secrets(text: str) -> str:
    """Mask credential-shaped values so a synced repo cannot leak them through search."""
    for pattern in _SECRET_PATTERNS:
        if pattern.groups >= 3:
            text = pattern.sub(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}[REDACTED]{m.group(3)}", text)
        else:
            text = pattern.sub("[REDACTED]", text)
    return text


_CONNECTOR_MAP = {
    "postgresql": ("pg-connector", "website/content/docs/secrets/databases/postgresql.mdx"),
    "oracle": ("oracle-connector", "website/content/docs/secrets/databases/oracle.mdx"),
    "mysql": ("mysql-connector", "website/content/docs/secrets/databases/mysql.mdx"),
    "cassandra": ("cassandra-connector", "website/content/docs/secrets/databases/cassandra.mdx"),
    "valkey": ("valkey-connector", "website/content/docs/secrets/databases/valkey.mdx"),
    "influxdb": ("influxdb-connector", "website/content/docs/secrets/databases/influxdb.mdx"),
    "ssh": ("ssh-connector", "website/content/docs/secrets/ssh/index.mdx"),
}


def validate_github_repo_url(repo_url: str) -> tuple[str, str]:
    """Validate and normalize a GitHub repository URL into (owner/repo, canonical_url)."""
    match = _GITHUB_URL_RE.match(repo_url.strip())
    if not match:
        raise ValueError(
            "Invalid GitHub repository URL. Must match https://github.com/<owner>/<repo>"
        )
    owner, repo = match.group(1), match.group(2)
    return f"{owner}/{repo}", f"https://github.com/{owner}/{repo}.git"


def infer_connector_and_paths(diff_text: str) -> tuple[str, str, str]:
    """Infer (connector, code_path, doc_path) from a unified git diff."""
    files = [m.group(2) for m in _DIFF_FILE_RE.finditer(diff_text)]
    if not files:
        return "pg-connector", "internal/builtin/database/postgresql/postgresql.go", "README.md"

    code_files = [
        f
        for f in files
        if not f.endswith((".md", ".mdx")) and "website/content/docs/" not in f
    ]
    doc_files = [
        f for f in files if f.endswith((".md", ".mdx")) or "website/content/docs/" in f
    ]

    code_path = code_files[0] if code_files else files[0]
    doc_path = doc_files[0] if doc_files else ""

    lowered = code_path.lower()
    for key, (connector_name, default_doc) in _CONNECTOR_MAP.items():
        if key in lowered:
            return connector_name, code_path, doc_path or default_doc

    first_segment = re.sub(r"[^a-z0-9]+", "-", code_path.split("/")[0].lower()).strip("-")
    connector = f"{first_segment or 'repo'}-connector"
    return connector, code_path, doc_path or "README.md"


class GitHubRepoSyncService:
    """Clones/syncs GitHub repositories and indexes code provenance into Sutra."""

    def __init__(
        self,
        *,
        store: CapabilityStore,
        knowledge_builder: KnowledgeBuilder,
        codeowners: CodeOwnersRouter,
        default_repo_dir: Path,
        cache_root: Path,
        default_repo_url: str = "https://github.com/openbao/openbao.git",
    ) -> None:
        self.store = store
        self.knowledge_builder = knowledge_builder
        self.codeowners = codeowners
        self.default_repo_dir = default_repo_dir
        self.cache_root = cache_root
        self.repo_url = default_repo_url
        self.repo_slug = "openbao/openbao"
        self.branch = "main"
        self.last_synced_at: str | None = None
        self.capabilities_count = 0
        self.synced_files_count = 0
        self.local_path = default_repo_dir
        self.codeowners_rules_count = len(codeowners.rules)

    def get_status(self, *, include_local_path: bool = False) -> dict[str, Any]:
        """Return repository sync status with role-safe local_path projection."""
        payload: dict[str, Any] = {
            "repo_slug": self.repo_slug,
            "repo_url": self.repo_url,
            "branch": self.branch,
            "last_synced_at": self.last_synced_at,
            "capabilities_count": self.capabilities_count,
            "codeowners_rules_count": len(self.codeowners.rules),
            "synced_files_count": self.synced_files_count,
            "webhook_endpoint": "/api/webhooks/github/pr",
        }
        if include_local_path:
            payload["local_path"] = str(self.local_path)
        return payload

    async def _run_git(self, args: list[str], *, timeout_sec: float = 20.0) -> tuple[int, str]:
        assert_read_only_git(args)
        try:
            proc = await asyncio.create_subprocess_exec(
                "git",
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError:
            return 127, "git is not installed on this server"
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            return 124, "git command timed out"
        output = (stdout or b"").decode("utf-8", errors="ignore") + (stderr or b"").decode(
            "utf-8", errors="ignore"
        )
        return proc.returncode or 0, output.strip()

    async def _sync_generic_repo(
        self, repo_slug: str, branch: str, target_dir: Path
    ) -> tuple[list[dict[str, Any]], int]:
        now = datetime.now(UTC).isoformat()
        # iter_repo_files never follows symlinks or leaves the clone, so a committed link to
        # /proc/self/environ or ../../.env cannot pull server files into the index.
        candidates = [
            p
            for p in iter_repo_files(target_dir)
            if p.suffix in {".py", ".ts", ".tsx", ".go", ".md", ".mdx"}
        ]
        root = target_dir.resolve()
        records: list[dict[str, Any]] = []
        for idx, file_path in enumerate(candidates[:60], start=1):
            rel = str(file_path.relative_to(root)).replace("\\", "/")
            slug = re.sub(r"[^a-z0-9]+", "-", file_path.stem.lower()).strip("-") or f"mod-{idx}"
            excerpt = ""
            with contextlib.suppress(OSError):
                excerpt = redact_secrets(
                    file_path.read_text(encoding="utf-8", errors="ignore")[:1500]
                )
            await self.knowledge_builder.vectors.upsert_document(
                f"repo:{repo_slug}:{rel}",
                f"{repo_slug} {branch} {rel}\n{excerpt}",
                {
                    "type": "repo_source",
                    # Raw source: search_knowledge returns it to developer roles only.
                    "dev_only": True,
                    "repo": repo_slug,
                    "branch": branch,
                    "file": rel,
                    "release_citation": f"{repo_slug} ({branch}) code sync, pending review",
                },
            )
            if idx <= 20:
                records.append(
                    {
                        "id": f"gh-{re.sub(r'[^a-z0-9]+', '-', repo_slug.lower())}-{idx}",
                        "product": repo_slug,
                        "product_version": branch,
                        "connector": f"{slug}-module",
                        "connector_version": branch,
                        "capability_key": "repo_code_truth",
                        "auth_mode": "verified_source",
                        "config_constraints_json": {"source_ext": file_path.suffix},
                        "status": "supported",
                        "release_citation": f"{repo_slug} ({branch}) code sync, pending review",
                        "code_provenance_json": {
                            "repo": repo_slug,
                            "file": rel,
                            "line": 1,
                            "symbol": file_path.stem,
                        },
                        # A file existing in a synced repo says nothing about what is supported:
                        # these records stay out of answers until a person approves them.
                        "trust_score": 0.5,
                        "review_status": "pending",
                        "approved_by": None,
                        "updated_at": now,
                    }
                )
        return records, len(candidates)

    async def sync_repo(
        self,
        *,
        repo_url: str,
        branch: str = "main",
        skip_network: bool = False,
        submitted_by: str = "system",
        source_role: str = "core_dev",
    ) -> dict[str, Any]:
        """Validate, sync/pull, and re-index a GitHub repository into Sutra.

        Records from an ad-hoc repo stay pending, and the sync puts one item in the
        security lead's review queue; approving it makes those records count.
        """
        repo_slug, canonical_url = validate_github_repo_url(repo_url)
        clean_branch = re.sub(r"[^A-Za-z0-9_./-]", "", branch.strip()) or "main"

        if repo_slug.lower() == CANONICAL_DEMO_REPO:
            target_dir = self.default_repo_dir
            if not skip_network and (target_dir / ".git").is_dir():
                await self._run_git(
                    ["-C", str(target_dir), "fetch", "--depth", "1", "origin"],
                    timeout_sec=15.0,
                )
        else:
            owner, repo = repo_slug.split("/", 1)
            target_dir = self.cache_root / f"{owner}__{repo}"
            if not skip_network:
                if (target_dir / ".git").is_dir():
                    await self._run_git(
                        ["-C", str(target_dir), "pull", "--ff-only"],
                        timeout_sec=30.0,
                    )
                else:
                    target_dir.parent.mkdir(parents=True, exist_ok=True)
                    rc, err = await self._run_git(
                        [
                            "clone",
                            "--config",
                            "core.symlinks=false",
                            "--depth",
                            "1",
                            "--branch",
                            clean_branch,
                            canonical_url,
                            str(target_dir),
                        ],
                        timeout_sec=30.0,
                    )
                    if rc != 0:
                        rc2, err2 = await self._run_git(
                            [
                                "clone",
                                "--config",
                                "core.symlinks=false",
                                "--depth",
                                "1",
                                canonical_url,
                                str(target_dir),
                            ],
                            timeout_sec=30.0,
                        )
                        if rc2 != 0:
                            raise ValueError(
                                f"Failed to clone {canonical_url}: {err2 or err}"
                            )

            # The console always asks for "main"; a repo whose default branch is "master"
            # is cloned on its default branch instead, so label records with what was read.
            clean_branch = _checked_out_branch(target_dir) or clean_branch

        scanner = OpenBaoScanner(target_dir)
        synced_files = 0
        if scanner.is_present():
            capabilities = scanner.build_capabilities()
            for cap in capabilities:
                prov = dict(cap.get("code_provenance_json") or {})
                prov["repo"] = repo_slug
                cap["code_provenance_json"] = prov
            if repo_slug.lower() != CANONICAL_DEMO_REPO:
                # A fork or copy of OpenBao under another name is someone's own code, not the
                # demo's source of truth: keep its records separate and waiting for review.
                capabilities = [_as_pending_fork_record(cap, repo_slug) for cap in capabilities]
            synced_files = len(scanner.discover_database_plugins()) + len(
                scanner.discover_ssh_files()
            ) + len(scanner.discover_doc_paths())
        else:
            capabilities, synced_files = await self._sync_generic_repo(
                repo_slug, clean_branch, target_dir
            )

        for cap in capabilities:
            await self.store.upsert_capability(cap)

        review_item_id = await self._queue_sync_review(
            repo_slug,
            clean_branch,
            [cap for cap in capabilities if cap.get("review_status") == "pending"],
            submitted_by=submitted_by,
            source_role=source_role,
        )

        codeowners_path = target_dir / "CODEOWNERS"
        if codeowners_path.is_file():
            self.codeowners.reload(codeowners_path)

        await self.knowledge_builder.index_approved_knowledge()
        # Read the repo into the scan cache now, off the event loop, so the first voice
        # question after a sync does not pay for the disk walk.
        await asyncio.to_thread(warm_repo_cache, target_dir)

        self.repo_slug = repo_slug
        self.repo_url = canonical_url
        self.branch = clean_branch
        self.last_synced_at = datetime.now(UTC).isoformat()
        self.capabilities_count = len(capabilities)
        self.synced_files_count = synced_files
        self.local_path = target_dir
        self.codeowners_rules_count = len(self.codeowners.rules)

        status = self.get_status(include_local_path=True)
        status["review_item_id"] = review_item_id
        return status

    async def _queue_sync_review(
        self,
        repo_slug: str,
        branch: str,
        pending: list[dict[str, Any]],
        *,
        submitted_by: str,
        source_role: str,
    ) -> str | None:
        """Put one review item for this sync in the security lead's queue.

        A repeat sync of the same repo and branch while an item still waits updates
        nothing new: the waiting item already covers those record ids.
        """
        if not pending:
            return None
        capability_ids = [cap["id"] for cap in pending]
        # Where each record lives, so approval can find it again (product and key differ
        # between a generic repo's records and an OpenBao fork's).
        lookups = sorted({(str(cap["product"]), str(cap["capability_key"])) for cap in pending})
        for item in await self.store.list_review_items(status="pending"):
            if item.get("item_type") != "repo_sync":
                continue
            raw = item.get("payload_json")
            payload = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
            if (
                payload.get("repo_slug") == repo_slug
                and payload.get("branch") == branch
                and set(capability_ids) <= set(payload.get("capability_ids") or [])
            ):
                return str(item["id"])
        return await self.store.enqueue_review_item(
            {
                "item_type": "repo_sync",
                "payload_json": {
                    "repo_slug": repo_slug,
                    "branch": branch,
                    "capability_ids": capability_ids,
                    "lookups": [list(pair) for pair in lookups],
                    "summary": (
                        f"Code sync of {repo_slug} ({branch}): {len(capability_ids)} records "
                        "would count as evidence in answers once approved."
                    ),
                },
                "submitted_by": submitted_by,
                "source_role": source_role,
                "trust_score": 0.5,
                "status": "pending",
            }
        )
