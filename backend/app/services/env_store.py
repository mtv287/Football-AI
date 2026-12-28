"""Safe allowlisted writer for optional API keys persisted in local ``backend/.env``.

Security invariants:
- Only ``FAI_FOOTBALL_DATA_API_KEY`` and ``FAI_THESPORTSDB_API_KEY`` can be modified.
- Rejects symlinks, dangling symlinks, and Windows NTFS reparse points/junctions on both
  the target file and its parent directory.
- Validates strict ASCII key charsets (no whitespace, quotes, newlines, or control chars).
- Writes atomically via temp file + ``os.replace`` while preserving unrelated lines.
- Never logs, returns, or exports secret values into ``os.environ`` (preventing leakage to
  spawned CV/ffprobe worker subprocesses).
"""

from __future__ import annotations

import os
import re
import stat
import tempfile
import threading
from pathlib import Path
from typing import Final

from app.config import REPO_ROOT, get_settings

FOOTBALL_DATA_KEY_ENV: Final = "FAI_FOOTBALL_DATA_API_KEY"
THESPORTSDB_KEY_ENV: Final = "FAI_THESPORTSDB_API_KEY"
DEFAULT_THESPORTSDB_KEY: Final = "123"

_ALLOWED_ENV_PATTERNS: Final[dict[str, re.Pattern[str]]] = {
    FOOTBALL_DATA_KEY_ENV: re.compile(r"^[A-Za-z0-9_-]{1,128}\Z", re.ASCII),
    THESPORTSDB_KEY_ENV: re.compile(r"^[A-Za-z0-9_-]{1,64}\Z", re.ASCII),
}
_KEY_LINE_PATTERNS: Final[dict[str, re.Pattern[str]]] = {
    key: re.compile(rf"^(?:export\s+)?{re.escape(key)}\s*=") for key in _ALLOWED_ENV_PATTERNS
}
_FILE_ATTRIBUTE_REPARSE_POINT: Final = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
_UNSET: Final = object()


class EnvStoreError(ValueError):
    """Raised when an API key value or target .env path fails validation."""


def validate_api_key_value(env_name: str, raw_value: str) -> str:
    """Validate an allowlisted API key value strictly without echoing it in error text."""
    pattern = _ALLOWED_ENV_PATTERNS.get(env_name)
    if pattern is None:
        raise EnvStoreError("Disallowed environment variable name.")
    cleaned = raw_value.strip()
    if not cleaned:
        raise EnvStoreError(f"{env_name} must not be empty; use clear to remove it.")
    if not pattern.match(cleaned):
        raise EnvStoreError(
            f"{env_name} contains disallowed characters or exceeds the maximum length "
            "(allowed: ASCII letters, digits, '_', '-')."
        )
    return cleaned


def _is_reparse_or_symlink(path: Path) -> bool:
    """Return True if ``path`` is a symlink (including dangling) or Windows junction/reparse."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    if stat.S_ISLNK(info.st_mode):
        return True
    attrs = getattr(info, "st_file_attributes", 0)
    if attrs & _FILE_ATTRIBUTE_REPARSE_POINT:
        return True
    return False


class EnvKeyStore:
    """Thread-safe atomic updater for allowlisted football-data API keys in ``backend/.env``."""

    def __init__(self, env_path: Path | None = None) -> None:
        self._env_path = env_path if env_path is not None else (REPO_ROOT / "backend" / ".env")
        self._lock = threading.Lock()

    @property
    def env_path(self) -> Path:
        return self._env_path

    def _check_safe_path(self) -> None:
        parent = self._env_path.parent
        if _is_reparse_or_symlink(parent):
            raise EnvStoreError("Refused symlinked or junctioned .env parent directory.")
        if _is_reparse_or_symlink(self._env_path):
            raise EnvStoreError("Refused symlinked or junctioned .env file.")
        if self._env_path.exists() and not self._env_path.is_file():
            raise EnvStoreError("Refused non-regular .env path.")

    def update_keys(
        self,
        *,
        football_data_api_key: str | object | None = _UNSET,
        thesportsdb_api_key: str | object | None = _UNSET,
    ) -> dict[str, bool]:
        """Atomically update or remove allowlisted keys in ``.env``.

        Returns a non-secret status map: ``{env_name: True if set else False if cleared}``.
        """
        pending: dict[str, str | None] = {}
        if football_data_api_key is not _UNSET:
            if football_data_api_key is None:
                pending[FOOTBALL_DATA_KEY_ENV] = None
            elif isinstance(football_data_api_key, str):
                pending[FOOTBALL_DATA_KEY_ENV] = validate_api_key_value(
                    FOOTBALL_DATA_KEY_ENV, football_data_api_key
                )
            else:
                raise EnvStoreError("Invalid football_data_api_key type.")

        if thesportsdb_api_key is not _UNSET:
            if thesportsdb_api_key is None:
                pending[THESPORTSDB_KEY_ENV] = None
            elif isinstance(thesportsdb_api_key, str):
                pending[THESPORTSDB_KEY_ENV] = validate_api_key_value(
                    THESPORTSDB_KEY_ENV, thesportsdb_api_key
                )
            else:
                raise EnvStoreError("Invalid thesportsdb_api_key type.")

        if not pending:
            return {}

        with self._lock:
            self._check_safe_path()
            existing_lines: list[str] = []
            if self._env_path.exists():
                # utf-8-sig strips any leading BOM so `KEY=...` on line 1 always matches.
                raw = self._env_path.read_text(encoding="utf-8-sig")
                existing_lines = raw.splitlines()

            out_lines: list[str] = []
            seen: set[str] = set()
            for line in existing_lines:
                stripped = line.lstrip()
                matched_key: str | None = None
                for key in pending:
                    if _KEY_LINE_PATTERNS[key].match(stripped):
                        matched_key = key
                        break
                if matched_key is None:
                    out_lines.append(line)
                    continue
                if matched_key in seen:
                    continue
                seen.add(matched_key)
                new_val = pending[matched_key]
                if new_val is not None:
                    out_lines.append(f"{matched_key}={new_val}")

            for key, new_val in pending.items():
                if key not in seen and new_val is not None:
                    out_lines.append(f"{key}={new_val}")

            self._env_path.parent.mkdir(parents=True, exist_ok=True)
            content = ("\n".join(out_lines) + "\n") if out_lines else ""
            tmp_path: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    newline="\n",
                    dir=self._env_path.parent,
                    prefix=".env.tmp.",
                    delete=False,
                ) as tmp:
                    tmp_path = Path(tmp.name)
                    tmp.write(content)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                os.replace(tmp_path, self._env_path)
                tmp_path = None
            finally:
                if tmp_path is not None:
                    try:
                        tmp_path.unlink(missing_ok=True)
                    except OSError:
                        pass

            # Remove stale env overrides if present so cleared/updated .env takes effect cleanly,
            # without copying raw secrets into os.environ (which worker subprocesses inherit).
            for key in pending:
                os.environ.pop(key, None)
            get_settings.cache_clear()

        return {key: (val is not None) for key, val in pending.items()}
