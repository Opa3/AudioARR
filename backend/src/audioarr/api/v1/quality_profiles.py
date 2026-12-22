"""Quality profiles: which releases may fulfil a wish (AP-043)."""

from collections.abc import Iterable
from typing import Annotated, Self

from fastapi import APIRouter, HTTPException, status
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.api.deps import SessionDep
from audioarr.core.types import EditionKind, Language
from audioarr.db.models import AudioFormat, Mp3Policy, QualityProfile

router = APIRouter()

ProfileName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class QualityProfileFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preferred_language: Language | None = None
    prefer_unabridged: bool = True
    allow_abridged: bool = False
    preferred_kind: EditionKind | None = None
    formats: list[AudioFormat] = Field(
        default_factory=lambda: [AudioFormat.M4B, AudioFormat.M4A, AudioFormat.MP3], min_length=1
    )
    """Accepted formats, best first. Formats that are not listed are rejected."""
    min_bitrate_kbps: int | None = Field(default=None, ge=8, le=1536)
    mp3_policy: Mp3Policy = Mp3Policy.KEEP
    convert_to_m4b: bool = True
    allow_upgrades: bool = False
    upgrade_until_format: AudioFormat | None = None
    """Cutoff of the upgrades: a book in this format or one further up in ``formats`` is good
    enough. ``None``: only the first format is."""
    upgrade_until_bitrate_kbps: int | None = Field(default=None, ge=8, le=1536)
    """Cutoff of the upgrades: a book below this bitrate is replaced by one that reaches it.
    ``None``: ``min_bitrate_kbps`` is the limit."""

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if len(set(self.formats)) != len(self.formats):
            raise ValueError("formats must not repeat")
        if self.mp3_policy is Mp3Policy.REJECT and AudioFormat.MP3 in self.formats:
            raise ValueError("mp3_policy 'reject' contradicts mp3 in formats")
        if self.upgrade_until_format is not None and self.upgrade_until_format not in self.formats:
            raise ValueError("upgrade_until_format must be one of formats")
        return self


class QualityProfileCreate(QualityProfileFields):
    name: ProfileName
    is_default: bool = False


class QualityProfileUpdate(BaseModel):
    """Only the given fields change."""

    model_config = ConfigDict(extra="forbid")

    name: ProfileName | None = None
    is_default: bool | None = None
    preferred_language: Language | None = None
    prefer_unabridged: bool | None = None
    allow_abridged: bool | None = None
    preferred_kind: EditionKind | None = None
    formats: list[AudioFormat] | None = Field(default=None, min_length=1)
    min_bitrate_kbps: int | None = Field(default=None, ge=8, le=1536)
    mp3_policy: Mp3Policy | None = None
    convert_to_m4b: bool | None = None
    allow_upgrades: bool | None = None
    upgrade_until_format: AudioFormat | None = None
    upgrade_until_bitrate_kbps: int | None = Field(default=None, ge=8, le=1536)


class QualityProfileOut(QualityProfileFields):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    is_default: bool


_NULLABLE = frozenset(
    {
        "preferred_language",
        "preferred_kind",
        "min_bitrate_kbps",
        "upgrade_until_format",
        "upgrade_until_bitrate_kbps",
    }
)


async def _get(session: AsyncSession, profile_id: int) -> QualityProfile:
    profile = await session.get(QualityProfile, profile_id)
    if profile is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"Qualitätsprofil {profile_id} gibt es nicht"
        )
    return profile


def _apply(profile: QualityProfile, fields: QualityProfileFields, names: Iterable[str]) -> None:
    for name in names:
        value = getattr(fields, name)
        if name == "formats":
            value = [fmt.value for fmt in value]
        setattr(profile, name, value)


async def _make_default(session: AsyncSession, profile: QualityProfile) -> None:
    await session.execute(
        update(QualityProfile).where(QualityProfile.id != profile.id).values(is_default=False)
    )
    profile.is_default = True


async def _commit(session: AsyncSession) -> None:
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Ein Qualitätsprofil mit diesem Namen gibt es schon"
        ) from None


@router.get("")
async def list_profiles(session: SessionDep) -> list[QualityProfileOut]:
    profiles = await session.scalars(select(QualityProfile).order_by(QualityProfile.name))
    return [QualityProfileOut.model_validate(profile) for profile in profiles]


@router.get("/{profile_id}")
async def get_profile(profile_id: int, session: SessionDep) -> QualityProfileOut:
    return QualityProfileOut.model_validate(await _get(session, profile_id))


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_profile(body: QualityProfileCreate, session: SessionDep) -> QualityProfileOut:
    profile = QualityProfile(name=body.name)
    _apply(profile, body, QualityProfileFields.model_fields.keys())
    session.add(profile)
    await _commit(session)
    if body.is_default:
        await _make_default(session, profile)
        await _commit(session)
    return QualityProfileOut.model_validate(profile)


@router.patch("/{profile_id}")
async def update_profile(
    profile_id: int, body: QualityProfileUpdate, session: SessionDep
) -> QualityProfileOut:
    profile = await _get(session, profile_id)
    changes = body.model_dump(exclude_unset=True, mode="json")
    for name, value in list(changes.items()):
        if value is None and name not in _NULLABLE:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"{name} darf nicht leer sein"
            )
    is_default = changes.pop("is_default", None)
    if is_default is False and profile.is_default:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Ein anderes Profil zum Standard machen, nicht dieses abwählen",
        )
    if "name" in changes:
        profile.name = changes.pop("name")
    # Validate the profile as a whole, so a change cannot contradict a stored field.
    current = QualityProfileFields.model_validate(profile, from_attributes=True).model_dump()
    cutoff = profile.upgrade_until_format
    if (
        cutoff is not None
        and "upgrade_until_format" not in changes
        and cutoff.value not in changes.get("formats", [cutoff.value])
    ):
        # The cutoff format left the list: the first format is the cutoff again.
        changes["upgrade_until_format"] = None
    try:
        merged = QualityProfileFields.model_validate({**current, **changes})
    except ValidationError as exc:
        reasons = "; ".join(error["msg"] for error in exc.errors())
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, reasons) from None
    _apply(profile, merged, changes.keys())
    if is_default:
        await _make_default(session, profile)
    await _commit(session)
    return QualityProfileOut.model_validate(profile)


@router.delete("/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_profile(profile_id: int, session: SessionDep) -> None:
    """Wishes with this profile fall back to the default profile."""
    profile = await _get(session, profile_id)
    if profile.is_default:
        raise HTTPException(status.HTTP_409_CONFLICT, "Das Standardprofil lässt sich nicht löschen")
    remaining = await session.scalar(select(func.count()).select_from(QualityProfile))
    if (remaining or 0) <= 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "Das letzte Profil lässt sich nicht löschen")
    await session.delete(profile)
    await session.commit()
