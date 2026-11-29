"""Read-only, path-safe access to the local artifacts root for the D05 screen.

Contract (guide §17, T18):
- Paths stored in DB/manifests/quarantine are *relative* to ARTIFACTS_DIR (e.g. "raw/source=forecast/...").
- Two separate roots: production ARTIFACTS_DIR (e.g. /data) and test ARTIFACTS_DIR whose last folder is
  "test" (e.g. /data/test). Inside either root only raw/, quarantine/, manifests/ are readable, so the
  production screen can never reach the test/ subtree and the test screen can never climb into production.
- No absolute paths, no "..", no NUL, no symlink that resolves outside the root.
- Files are opened read-only and size-capped. Nothing here writes.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

MAX_READ_BYTES = 5 * 1024 * 1024

_ALLOWED = ("raw", "quarantine", "manifests")
PREFIXES = {"production": _ALLOWED, "test": _ALLOWED}

_SECRET_KEY = re.compile(r"(pass(word)?|secret|token|api[_-]?key|authorization|cookie|credential)", re.I)


class ArtifactAccessError(Exception):
    """Raised before any read when a path violates the artifacts contract."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


@dataclass(frozen=True)
class ArtifactsRoot:
    root: Path
    run_mode: str  # "production" | "test"

    @classmethod
    def from_env(cls) -> "ArtifactsRoot":
        mode = os.environ.get("RUN_MODE", "production").strip().lower()
        root = os.environ.get("ARTIFACTS_DIR", "").strip()
        if not root:
            raise ArtifactAccessError("config_missing", "ARTIFACTS_DIR is not set")
        return cls.create(root, mode)

    @classmethod
    def create(cls, root: str | os.PathLike, run_mode: str) -> "ArtifactsRoot":
        if run_mode not in PREFIXES:
            raise ArtifactAccessError("bad_run_mode", f"RUN_MODE must be production or test, got {run_mode!r}")
        resolved = Path(root).resolve(strict=True)
        if not resolved.is_dir():
            raise ArtifactAccessError("root_not_dir", "ARTIFACTS_DIR is not a directory")
        is_test_root = resolved.name == "test"
        if run_mode == "test" and not is_test_root:
            raise ArtifactAccessError("mode_mismatch", "RUN_MODE=test requires ARTIFACTS_DIR ending in /test")
        if run_mode == "production" and is_test_root:
            raise ArtifactAccessError("mode_mismatch", "RUN_MODE=production cannot use a test artifacts root")
        return cls(resolved, run_mode)

    # ---- path checks -------------------------------------------------
    def resolve(self, rel_path: str) -> Path:
        if not isinstance(rel_path, str) or not rel_path:
            raise ArtifactAccessError("empty_path", "path is empty")
        if "\x00" in rel_path or "\\" in rel_path:
            raise ArtifactAccessError("bad_characters", "NUL or backslash in path")
        p = PurePosixPath(rel_path)
        if p.is_absolute():
            raise ArtifactAccessError("absolute_path", "absolute paths are not allowed")
        if any(part in ("..", "") for part in p.parts):
            raise ArtifactAccessError("traversal", "'..' is not allowed")
        if p.parts[0] not in PREFIXES[self.run_mode]:
            raise ArtifactAccessError(
                "mode_mismatch",
                f"{self.run_mode} mode may read only {PREFIXES[self.run_mode]}, got {p.parts[0]!r}",
            )
        candidate = self.root.joinpath(*p.parts)
        try:
            real = candidate.resolve(strict=True)
        except FileNotFoundError:
            raise ArtifactAccessError("not_found", f"{rel_path} does not exist") from None
        if not real.is_relative_to(self.root):
            raise ArtifactAccessError("outside_root", "path resolves outside ARTIFACTS_DIR (symlink?)")
        # the resolved file must still sit under the allowed prefix (a symlink inside raw/ must not point into test/)
        if real.relative_to(self.root).parts[0] not in PREFIXES[self.run_mode]:
            raise ArtifactAccessError("mode_mismatch", "path resolves into a prefix not allowed for this mode")
        if not real.is_file():
            raise ArtifactAccessError("not_file", f"{rel_path} is not a regular file")
        return real

    def read_bytes(self, rel_path: str) -> bytes:
        real = self.resolve(rel_path)
        size = real.stat().st_size
        if size > MAX_READ_BYTES:
            raise ArtifactAccessError("too_large", f"{size} bytes > {MAX_READ_BYTES}")
        with open(real, "rb") as fh:  # read-only
            return fh.read()

    def read_json(self, rel_path: str):
        return json.loads(self.read_bytes(rel_path))

    def sibling(self, rel_path: str, name: str) -> str:
        """Relative path of a file in the same attempt directory (request.json, response-meta.json)."""
        if "/" in name or name in ("..", "."):
            raise ArtifactAccessError("traversal", "bad sibling name")
        return str(PurePosixPath(rel_path).parent / name)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def resolve_json_pointer(doc, pointer: str):
    """RFC 6901. Raises KeyError/IndexError/ValueError on a pointer that does not resolve."""
    if pointer == "":
        return doc
    if not pointer.startswith("/"):
        raise ValueError(f"pointer must start with '/': {pointer!r}")
    cur = doc
    for raw_token in pointer[1:].split("/"):
        token = raw_token.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, list):
            if not token.isdigit() or (len(token) > 1 and token.startswith("0")):
                raise ValueError(f"bad array index {token!r}")
            cur = cur[int(token)]
        elif isinstance(cur, dict):
            cur = cur[token]
        else:
            raise KeyError(token)
    return cur


_SECRET_VALUE_PATTERNS = (
    (re.compile(r"(?i)\b([A-Za-z_]*(?:password|passwd|secret|token|api[_-]?key))\s*[=:]\s*('[^']*'|\"[^\"]*\"|\S+)"), r"\1=***"),
    (re.compile(r"(?i)\b(postgres(?:ql)?|https?)://([^:/@\s]+):([^@\s]+)@"), r"\1://\2:***@"),
    (re.compile(r"/(?:Users|home)/[^/\s'\"]+"), "~"),
)


def sanitize_text(text, artifacts_root=None) -> str:
    """Mask passwords/DSN credentials and local absolute paths before anything is shown or exported."""
    s = str(text)
    if artifacts_root:
        s = s.replace(str(artifacts_root), "<ARTIFACTS_DIR>")
    for pattern, repl in _SECRET_VALUE_PATTERNS:
        s = pattern.sub(repl, s)
    return s


def redact(obj):
    """Mask secret-looking keys before anything reaches UI, logs, trace.json or the appendix."""
    if isinstance(obj, dict):
        return {k: ("***redacted***" if _SECRET_KEY.search(str(k)) else redact(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    if isinstance(obj, str):
        return sanitize_text(obj)
    return obj
