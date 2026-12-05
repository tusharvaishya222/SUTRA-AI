"""GitHub CODEOWNERS parser, glob matcher, and role-safe owner router."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.auth import UserContext

CONNECTOR_PATH_ALIASES: dict[str, str] = {
    "pg-connector": "internal/builtin/database/postgresql/postgresql.go",
    "postgresql": "internal/builtin/database/postgresql/postgresql.go",
    "mysql-connector": "internal/builtin/database/mysql/mysql.go",
    "mysql": "internal/builtin/database/mysql/mysql.go",
    "cassandra-connector": "internal/builtin/database/cassandra/cassandra.go",
    "cassandra": "internal/builtin/database/cassandra/cassandra.go",
    "valkey-connector": "internal/builtin/database/valkey/valkey.go",
    "valkey": "internal/builtin/database/valkey/valkey.go",
    "influxdb-connector": "internal/builtin/database/influxdb/influxdb.go",
    "influxdb": "internal/builtin/database/influxdb/influxdb.go",
    "ssh-connector": "internal/builtin/logical/ssh/backend.go",
    "ssh-otp-connector": "internal/builtin/logical/ssh/secret_otp.go",
    "k8s-connector": "internal/builtin/logical/kubernetes/backend.go",
    "oracle-connector": "internal/builtin/database/oracle/oracle.go",
}


@dataclass(frozen=True)
class CodeOwnersRule:
    pattern: str
    owners: tuple[str, ...]
    regex: re.Pattern[str]


def _compile_codeowners_pattern(pattern: str) -> re.Pattern[str]:
    anchored = pattern.startswith("/")
    norm = pattern.lstrip("/")
    dir_only = norm.endswith("/")

    # Convert GitHub CODEOWNERS glob syntax to regex
    i = 0
    parts: list[str] = ["^" if anchored else "(?:^|/)"]
    while i < len(norm):
        if norm[i : i + 2] == "**":
            if i + 2 < len(norm) and norm[i + 2] == "/":
                parts.append("(?:.*/)?")
                i += 3
                continue
            parts.append(".*")
            i += 2
            continue
        ch = norm[i]
        if ch == "*":
            parts.append("[^/]*")
        elif ch == "?":
            parts.append("[^/]")
        else:
            parts.append(re.escape(ch))
        i += 1

    if dir_only:
        parts.append(".*$")
    elif pattern == "*":
        return re.compile(r"^.*$")
    else:
        parts.append("(?:$|/.*$)")

    return re.compile("".join(parts))


class CodeOwnersRouter:
    """Parses GitHub CODEOWNERS rules with last-match-wins semantics."""

    def __init__(self, codeowners_path: Path) -> None:
        self.codeowners_path = codeowners_path
        self.rules: list[CodeOwnersRule] = self._load_rules(codeowners_path)

    def reload(self, codeowners_path: Path | None = None) -> None:
        """Reload CODEOWNERS rules from disk after a repository sync."""
        if codeowners_path is not None:
            self.codeowners_path = codeowners_path
        self.rules = self._load_rules(self.codeowners_path)

    def _load_rules(self, path: Path) -> list[CodeOwnersRule]:
        if not path.is_file():
            return [
                CodeOwnersRule(
                    pattern="*",
                    owners=("@openbao/openbao-org-maintainers",),
                    regex=re.compile(r"^.*$"),
                )
            ]

        rules: list[CodeOwnersRule] = []
        for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            tokens = line.split()
            if len(tokens) < 2:
                continue
            pattern = tokens[0]
            owners = tuple(tok for tok in tokens[1:] if tok.startswith("@"))
            if not owners:
                continue
            rules.append(
                CodeOwnersRule(
                    pattern=pattern,
                    owners=owners,
                    regex=_compile_codeowners_pattern(pattern),
                )
            )
        return rules

    def resolve(self, connector_or_path: str) -> dict[str, Any]:
        key = connector_or_path.strip()
        resolved_path = CONNECTOR_PATH_ALIASES.get(key.lower(), key).lstrip("/")
        matched: CodeOwnersRule | None = None
        for rule in self.rules:
            if rule.regex.search(resolved_path):
                matched = rule

        if matched is None:
            owners = ["@openbao/openbao-org-maintainers"]
            matched_rule = "*"
        else:
            owners = list(matched.owners)
            matched_rule = matched.pattern

        return {
            "owners": owners,
            "primary_owner": owners[-1],
            "matched_rule": matched_rule,
            "resolved_path": resolved_path,
        }

    def resolve_for_role(
        self, connector_or_path: str, user_ctx: UserContext
    ) -> dict[str, Any]:
        """Resolve owner handle, stripping raw internal repo paths for non-dev roles."""
        full = self.resolve(connector_or_path)
        if user_ctx.can_view_code_provenance:
            return full
        return {
            "owners": full["owners"],
            "primary_owner": full["primary_owner"],
            "routing_note": "Routed via verified CODEOWNERS maintainer mapping.",
        }
