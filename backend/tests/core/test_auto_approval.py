"""Which release a request approved by itself gets (core.auto_approval)."""

from audioarr.core.auto_approval import sure_match, waiting_message
from audioarr.core.packs import PACK_KEY
from audioarr.core.settings import PortalSettings
from audioarr.db.models import Release


def _release(
    guid: str, confidence: float, *, score: int = 50, rejected: bool = False, pack: bool = False
) -> Release:
    attributes: dict[str, object] = {"confidence": confidence}
    if pack:
        attributes[PACK_KEY] = {"series_id": 1, "positions": ["1", "2"]}
    return Release(
        guid=guid,
        attributes=attributes,
        rejections=["Format nicht im Profil"] if rejected else [],
        score=score,
        seeders=10,
    )


def _portal(min_match: int) -> PortalSettings:
    return PortalSettings(auto_approve_sure_match=True, auto_approve_min_match=min_match)


def _pick(releases: list[Release], min_match: int) -> str | None:
    match = sure_match(releases, _portal(min_match))
    return match.guid if match is not None else None


def test_only_hits_from_the_threshold_count() -> None:
    releases = [_release("a", 0.95), _release("b", 1.0, score=10)]

    assert _pick(releases, 100) == "b"
    # From 90 % on, the better scored of the sure hits, as in the usual search.
    assert _pick(releases, 90) == "a"


def test_below_90_percent_the_more_certain_hit_goes_first() -> None:
    releases = [_release("likely", 0.6, score=90), _release("more_likely", 0.8, score=20)]

    assert _pick(releases, 60) == "more_likely"
    assert _pick(releases, 85) is None
    # A sure hit still comes before every unsure one.
    assert _pick([*releases, _release("sure", 0.9, score=0)], 60) == "sure"


def test_rejected_hits_and_packs_never_count() -> None:
    releases = [_release("mp3", 1.0, rejected=True), _release("box", 1.0, pack=True)]

    assert _pick(releases, 50) is None
    assert waiting_message(releases, _portal(50)) == (
        "Wartet auf Freigabe durch einen Admin. Kein passendes Release gefunden."
    )


def test_the_waiting_message_names_the_best_hit() -> None:
    releases = [_release("a", 0.8), _release("b", 0.65)]

    assert waiting_message(releases, _portal(90)) == (
        "Wartet auf Freigabe durch einen Admin. Kein Treffer zu mindestens 90 % sicher "
        "(bester: 80 %)."
    )
