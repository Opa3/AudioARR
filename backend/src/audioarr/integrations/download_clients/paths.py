"""Translate paths between the download client's view and AudioARR's view.

Normally every container mounts the media folder at the same place, so no translation is
needed and both functions return the path unchanged. Mappings are for the special cases, for
example a download client that sees ``/downloads`` where AudioARR sees
``/data/downloads/torrents``.

Everything here is pure: no file system access, POSIX paths only.
"""

from collections.abc import Iterable, Sequence

from pydantic import BaseModel, ConfigDict


class PathMapping(BaseModel):
    model_config = ConfigDict(frozen=True)

    remote: str
    """Folder as the download client sees it."""
    local: str
    """The same folder as AudioARR sees it."""


def to_local_path(path: str, mappings: Sequence[PathMapping] = ()) -> str:
    """Turn a path reported by the download client into the path AudioARR has to use."""
    return _swap_prefix(path, ((mapping.remote, mapping.local) for mapping in mappings))


def to_remote_path(path: str, mappings: Sequence[PathMapping] = ()) -> str:
    """Turn a path of AudioARR into the path the download client has to be told."""
    return _swap_prefix(path, ((mapping.local, mapping.remote) for mapping in mappings))


def _swap_prefix(path: str, pairs: Iterable[tuple[str, str]]) -> str:
    """Replace the longest matching prefix. Prefixes only match whole path segments."""
    normalized = _normalize(path)
    best: tuple[str, str] | None = None
    for source, target in pairs:
        source = _normalize(source)
        if not source or not _is_inside(normalized, source):
            continue
        if best is None or len(source) > len(best[0]):
            best = (source, _normalize(target))
    if best is None:
        return path

    source, target = best
    rest = normalized[len(source) :].lstrip("/")
    if not rest:
        return target
    return f"{target.rstrip('/')}/{rest}"


def is_inside(path: str, folder: str) -> bool:
    """Whether ``path`` is ``folder`` or lies in it. Compares whole path segments."""
    path, folder = _normalize(path), _normalize(folder)
    return bool(folder) and _is_inside(path, folder)


def _is_inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def _normalize(path: str) -> str:
    """Collapse repeated slashes and drop a trailing one. Does not resolve ``..``."""
    if not path:
        return ""
    collapsed = "/".join(part for part in path.split("/") if part)
    return f"/{collapsed}" if path.startswith("/") else collapsed
