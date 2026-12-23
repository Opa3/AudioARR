"""Whether the folder for e-books can be used."""

import posixpath
from collections.abc import Iterable

from audioarr.integrations.download_clients.paths import is_inside


def folder_problem(folder: str, library_root: str, download_folders: Iterable[str]) -> str | None:
    """Why e-books cannot be filed into ``folder`` (German, for the UI), ``None`` if they can.

    It must be a folder of its own. In the audiobook library an e-book would later stop the
    import of the audiobook ("folder is not empty"), and in a download folder it would look
    like a download. ``download_folders``: the category folders as AudioARR sees them.
    """
    if not folder.strip():
        return "Es ist kein Ordner für E-Books eingetragen"
    if not folder.startswith("/"):
        return "Der Ordner für E-Books braucht einen vollständigen Pfad, zum Beispiel /data/ebooks"
    path = posixpath.normpath(folder)
    if path == "/":
        return "Der Ordner für E-Books darf nicht das Wurzelverzeichnis sein"
    for other, name in [(library_root, "der Hörbuch-Bibliothek")] + [
        (download, "dem Download-Ordner") for download in download_folders
    ]:
        if other.strip() and (
            is_inside(path, posixpath.normpath(other)) or is_inside(posixpath.normpath(other), path)
        ):
            return (
                f"Der Ordner für E-Books muss getrennt von {name} liegen "
                f"({posixpath.normpath(other)})"
            )
    return None
