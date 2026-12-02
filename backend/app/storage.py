"""Storage interface. Local disk now; S3 etc. later by implementing the same Protocol."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from app.config import PROJECT_ROOT, default_config


class Storage(Protocol):
    def save(self, key: str, data: bytes) -> str: ...
    def read(self, key: str) -> bytes: ...
    def exists(self, key: str) -> bool: ...
    def delete(self, key: str) -> None: ...


class LocalDiskStorage:
    def __init__(self, root: str | Path):
        root = Path(root)
        self.root = root if root.is_absolute() else PROJECT_ROOT / root
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root.resolve() not in p.parents:
            raise ValueError("storage key escapes root")
        return p

    def save(self, key: str, data: bytes) -> str:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return key

    def read(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


def get_storage(cfg: dict | None = None) -> Storage:
    cfg = cfg or default_config()
    if cfg["storage"]["backend"] != "local":
        raise NotImplementedError("only local storage is implemented in the POC")
    return LocalDiskStorage(cfg["storage"]["root"])
