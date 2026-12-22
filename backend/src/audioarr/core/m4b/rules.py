"""Whether and how a book is merged into one M4B (AP-074).

- One file: nothing to merge.
- Only AAC (M4A, M4B, MP4): joined without encoding again (``codec=copy``), if the profile asks
  for M4B (``convert_to_m4b``). No loss of quality.
- Anything else (MP3, FLAC, Opus, mixed): only with ``mp3_policy = convert`` or when a person
  allows it for this book, because the audio is encoded again (AAC).

The encoder options are the ones Audiobookshelf's own page would preset for these files.
"""

from collections.abc import Sequence
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from audioarr.db.models.enums import Mp3Policy
from audioarr.integrations.library.base import EncodeOptions, LibraryAudioFile

BITRATE_STEPS = (32, 64, 128, 192)
"""kbit/s Audiobookshelf offers. The source's average is rounded up to the next one."""
DEFAULT_BITRATE = 128


class MergeMode(StrEnum):
    COPY = "copy"
    """AAC joined as it is."""
    ENCODE = "encode"
    """Encoded again to AAC: smaller or equal quality, never better."""


class ProfileRules(BaseModel):
    model_config = ConfigDict(frozen=True)

    convert_to_m4b: bool = True
    mp3_policy: Mp3Policy = Mp3Policy.KEEP


class Decision(BaseModel):
    model_config = ConfigDict(frozen=True)

    merge: bool
    mode: MergeMode | None = None
    options: EncodeOptions | None = None
    reason: str
    """German, for the UI."""


def is_aac(file: LibraryAudioFile) -> bool:
    return (file.codec or "").lower() == "aac"


def _bitrate(files: Sequence[LibraryAudioFile]) -> str:
    known = [file.bitrate for file in files if file.bitrate]
    if not known:
        return f"{DEFAULT_BITRATE}k"
    average = sum(known) / len(known) / 1000
    step = next((step for step in BITRATE_STEPS if step >= average), BITRATE_STEPS[-1])
    return f"{step}k"


def _channels(files: Sequence[LibraryAudioFile]) -> int:
    known = [file.channels for file in files if file.channels]
    return max(1, min(2, max(known))) if known else 2


def decide(
    files: Sequence[LibraryAudioFile], rules: ProfileRules, *, allow_reencode: bool = False
) -> Decision:
    if not files:
        return Decision(merge=False, reason="Audiobookshelf zeigt keine Audiodateien")
    if len(files) == 1:
        kind = files[0].extension.upper() or "Datei"
        return Decision(merge=False, reason=f"Nur eine Datei ({kind}), nichts zusammenzufügen")
    options = EncodeOptions(codec="aac", bitrate=_bitrate(files), channels=_channels(files))
    if all(is_aac(file) for file in files):
        if not rules.convert_to_m4b and not allow_reencode:
            return Decision(merge=False, reason="Das Profil lässt die Dateien einzeln")
        return Decision(
            merge=True,
            mode=MergeMode.COPY,
            options=options.model_copy(update={"codec": "copy"}),
            reason=f"{len(files)} AAC-Dateien werden ohne Neukodierung zusammengefügt",
        )
    codecs = sorted({(file.codec or "?").upper() for file in files})
    if rules.mp3_policy is not Mp3Policy.CONVERT and not allow_reencode:
        return Decision(
            merge=False,
            reason=f"{'/'.join(codecs)}: Umwandeln kodiert neu, das Profil erlaubt es nicht",
        )
    return Decision(
        merge=True,
        mode=MergeMode.ENCODE,
        options=options,
        reason=f"{len(files)} Dateien ({'/'.join(codecs)}) werden nach AAC {options.bitrate} "
        "umgewandelt",
    )


def estimated_size(files: Sequence[LibraryAudioFile], decision: Decision) -> int:
    """Bytes the merged file will need, roughly."""
    total = sum(file.size or 0 for file in files)
    if decision.mode is MergeMode.ENCODE and decision.options is not None:
        duration = sum(file.duration or 0 for file in files)
        kbits = int(decision.options.bitrate.rstrip("k") or DEFAULT_BITRATE)
        encoded = int(duration * kbits * 1000 / 8)
        return encoded if encoded > 0 else total
    return total
