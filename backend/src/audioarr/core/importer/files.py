"""Which files of a download may be imported: by extension and by content.

The rule from the concept: audio, images and companion files are allowed. A download with an
executable, an archive or an unfinished file is not imported automatically. The content check
catches executables that carry a harmless extension ("cover.jpg" that is a Windows program).
"""

import re
from pathlib import PurePosixPath

from audioarr.core.importer.models import FileKind, ImageType
from audioarr.core.library.scanner import AUDIO_EXTENSIONS

HEADER_BYTES = 1024
"""How much of every file is read to recognise its content."""

COVER_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp"})

COMPANION_EXTENSIONS = frozenset(
    {
        ".accurip",
        ".azw",
        ".azw3",
        ".bmp",
        ".cue",
        ".doc",
        ".docx",
        ".epub",
        ".ffp",
        ".gif",
        ".htm",
        ".html",
        ".json",
        ".log",
        ".lrc",
        ".m3u",
        ".m3u8",
        ".md",
        ".md5",
        ".mobi",
        ".nfo",
        ".odt",
        ".opf",
        ".pdf",
        ".pls",
        ".rtf",
        ".sfv",
        ".sha1",
        ".sha256",
        ".srt",
        ".tif",
        ".tiff",
        ".txt",
        ".xml",
    }
)

EXECUTABLE_EXTENSIONS = frozenset(
    {
        ".apk",
        ".app",
        ".bash",
        ".bat",
        ".bin",
        ".cmd",
        ".com",
        ".command",
        ".cpl",
        ".csh",
        ".deb",
        ".dll",
        ".elf",
        ".exe",
        ".hta",
        ".inf",
        ".ipa",
        ".jar",
        ".js",
        ".jse",
        ".ksh",
        ".lnk",
        ".msc",
        ".msi",
        ".msp",
        ".out",
        ".php",
        ".pif",
        ".pl",
        ".ps1",
        ".psm1",
        ".py",
        ".pyc",
        ".rb",
        ".reg",
        ".rpm",
        ".run",
        ".scf",
        ".scr",
        ".sh",
        ".sys",
        ".url",
        ".vb",
        ".vbe",
        ".vbs",
        ".ws",
        ".wsf",
        ".wsh",
        ".zsh",
    }
)

ARCHIVE_EXTENSIONS = frozenset(
    {
        ".7z",
        ".bz2",
        ".cab",
        ".dmg",
        ".gz",
        ".img",
        ".iso",
        ".rar",
        ".tar",
        ".tgz",
        ".xz",
        ".zip",
        ".zst",
    }
)
_SPLIT_ARCHIVE = re.compile(r"\.(?:r\d{2}|z\d{2}|\d{3})$", re.IGNORECASE)

INCOMPLETE_EXTENSIONS = frozenset({".!qb", ".part", ".partial", ".crdownload"})

IGNORED_NAMES = frozenset({"thumbs.db", "desktop.ini", "ehthumbs.db"})
IGNORED_FOLDERS = frozenset({"__macosx", "@eadir", "#recycle", "$recycle.bin"})
"""Folders created by operating systems and NAS software. Not walked."""

_MACH_O = (
    b"\xfe\xed\xfa\xce",
    b"\xfe\xed\xfa\xcf",
    b"\xce\xfa\xed\xfe",
    b"\xcf\xfa\xed\xfe",
    b"\xca\xfe\xba\xbe",
)


def extension(name: str) -> str:
    return PurePosixPath(name).suffix.lower()


def is_ignored_name(name: str) -> bool:
    return name.startswith(".") or name.lower() in IGNORED_NAMES


def is_ignored_folder(name: str) -> bool:
    return name.startswith(".") or name.lower() in IGNORED_FOLDERS


def looks_executable(header: bytes) -> bool:
    """Recognise programs and scripts by their first bytes, whatever the extension says."""
    if header.startswith((b"\x7fELF", b"#!", *_MACH_O)):
        return True
    if header.startswith(b"MZ") and len(header) >= 0x40:
        # Windows programs: the DOS header points to the "PE" signature.
        offset = int.from_bytes(header[0x3C:0x40], "little")
        return header[offset : offset + 4] == b"PE\0\0"
    return False


def image_type(header: bytes) -> ImageType | None:
    if header.startswith(b"\xff\xd8\xff"):
        return ImageType.JPEG
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return ImageType.PNG
    if header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return ImageType.WEBP
    return None


def classify(name: str, header: bytes) -> FileKind:
    """Kind of a regular file, from its name and its first bytes (``HEADER_BYTES``)."""
    if is_ignored_name(name):
        return FileKind.IGNORED
    suffix = extension(name)
    if suffix in EXECUTABLE_EXTENSIONS or looks_executable(header):
        return FileKind.EXECUTABLE
    if suffix in INCOMPLETE_EXTENSIONS:
        return FileKind.INCOMPLETE
    if suffix in ARCHIVE_EXTENSIONS or _SPLIT_ARCHIVE.search(name):
        return FileKind.ARCHIVE
    if suffix in AUDIO_EXTENSIONS:
        return FileKind.AUDIO
    if suffix in COVER_EXTENSIONS:
        return FileKind.IMAGE
    if suffix in COMPANION_EXTENSIONS:
        return FileKind.COMPANION
    return FileKind.UNKNOWN
