"""The cover for an import: Audible in full resolution, iTunes as a fallback."""

import pytest

from audioarr.core.covers import FoundCover, apple_urls, audible_urls, find_cover
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.library.base import LibrarySearchHit

from ..importer.test_images import jpeg, png

AUDIBLE = "https://m.media-amazon.com/images/I/51abcDEF+gL._SL1024_.jpg"
ORIGINAL = "https://m.media-amazon.com/images/I/51abcDEF+gL.jpg"
APPLE = "https://is1-ssl.mzstatic.com/image/thumb/Music/v4/e7/f9/rm_image.jpg/600x600bb.jpg"
APPLE_LARGE = "https://is1-ssl.mzstatic.com/image/thumb/Music/v4/e7/f9/rm_image.jpg/3000x3000bb.jpg"


def test_audible_links_ask_for_the_original_first() -> None:
    assert audible_urls(AUDIBLE) == [ORIGINAL, AUDIBLE]
    assert audible_urls(ORIGINAL) == [ORIGINAL]
    assert audible_urls("https://covers.test/x._SL500_.jpg") == [
        "https://covers.test/x._SL500_.jpg"
    ]


def test_apple_links_ask_for_3000_pixels_first() -> None:
    assert apple_urls(APPLE) == [APPLE_LARGE, APPLE]
    assert apple_urls("https://example.test/cover.jpg") == ["https://example.test/cover.jpg"]


class Web:
    def __init__(self, images: dict[str, bytes]) -> None:
        self.images = images
        self.asked: list[str] = []

    async def fetch(self, url: str) -> bytes | None:
        self.asked.append(url)
        return self.images.get(url)


class Search:
    def __init__(self, hits: list[LibrarySearchHit], *, fail: bool = False) -> None:
        self.hits = hits
        self.fail = fail
        self.asked: list[tuple[str, str | None]] = []

    async def __call__(self, title: str, author: str | None) -> list[LibrarySearchHit]:
        self.asked.append((title, author))
        if self.fail:
            raise IntegrationError("Audiobookshelf: connection refused")
        return self.hits


HIT = LibrarySearchHit(
    title="Die Jagd beginnt: Das Rad der Zeit 2 (Ungekürzt)", author="Robert Jordan", cover=APPLE
)


async def _find(
    web: Web, search: Search | None = None, url: str | None = AUDIBLE
) -> FoundCover | None:
    return await find_cover(
        title="Die Jagd beginnt",
        authors=["Robert Jordan"],
        cover_url=url,
        fetch=web.fetch,
        search=search,
    )


async def test_the_original_from_audible() -> None:
    web = Web({ORIGINAL: jpeg(2400, 2400), AUDIBLE: jpeg(1024, 1024)})
    search = Search([HIT])

    found = await _find(web, search)

    assert found is not None
    assert (found.source, found.width, found.height) == ("Audible", 2400, 2400)
    assert web.asked == [ORIGINAL]
    assert search.asked == []


async def test_the_catalog_size_if_the_original_fails() -> None:
    web = Web({AUDIBLE: jpeg(1024, 1024)})

    found = await _find(web, Search([HIT]))

    assert found is not None and (found.source, found.width) == ("Audible", 1024)
    assert web.asked == [ORIGINAL, AUDIBLE]


async def test_itunes_if_audible_has_no_good_cover() -> None:
    web = Web({ORIGINAL: jpeg(300, 300), APPLE: png(600, 600)})
    search = Search(
        [
            LibrarySearchHit(title="Die Jagd beginnt", author="Anna Andere", cover=APPLE_LARGE),
            HIT,
        ]
    )

    found = await _find(web, search)

    assert found is not None and (found.source, found.width) == ("iTunes", 600)
    assert search.asked == [("Die Jagd beginnt", "Robert Jordan")]
    # The hit by another author is left out; Apple's large size fails, the given one works.
    assert web.asked == [ORIGINAL, APPLE_LARGE, APPLE]


async def test_the_larger_cover_wins() -> None:
    web = Web({ORIGINAL: jpeg(800, 800), APPLE_LARGE: png(400, 400)})

    found = await _find(web, Search([HIT]))

    assert found is not None and (found.source, found.width) == ("Audible", 800)


@pytest.mark.parametrize("search", [None, Search([], fail=True), Search([HIT])])
async def test_without_any_cover(search: Search | None) -> None:
    assert await _find(Web({}), search) is None


async def test_without_audible_and_without_audiobookshelf() -> None:
    web = Web({})
    assert await _find(web, None, url=None) is None
    assert web.asked == []


async def test_something_that_is_no_image_is_no_cover() -> None:
    web = Web({ORIGINAL: b"<html>Not found</html>", AUDIBLE: jpeg(1024, 1024)})

    found = await _find(web)

    assert found is not None and found.width == 1024
