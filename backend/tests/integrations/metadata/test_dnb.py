"""The search of the German National Library against a simulated SRU endpoint."""

import httpx
import pytest

from audioarr.core.types import Language
from audioarr.integrations.base import IntegrationResponseError
from audioarr.integrations.metadata.dnb import DnbClient

pytestmark = pytest.mark.integration

ENVELOPE = """<?xml version="1.0" encoding="UTF-8"?>
<searchRetrieveResponse xmlns="http://www.loc.gov/zing/srw/">
<version>1.1</version><numberOfRecords>{count}</numberOfRecords>
<records>{records}</records>
</searchRetrieveResponse>"""

DIAGNOSTICS = """<?xml version="1.0" encoding="UTF-8"?>
<searchRetrieveResponse xmlns="http://www.loc.gov/zing/srw/">
<version>1.1</version>
<diagnostics><diagnostic xmlns="http://www.loc.gov/zing/srw/diagnostic/">
<uri>info:srw/diagnostic/1/10</uri><message>Query syntax error</message>
</diagnostic></diagnostics>
</searchRetrieveResponse>"""


def field(tag: str, *subfields: tuple[str, str]) -> str:
    inner = "".join(f'<subfield code="{code}">{value}</subfield>' for code, value in subfields)
    return f'<datafield tag="{tag}" ind1=" " ind2=" ">{inner}</datafield>'


def record(*fields: str, kind: str = "a") -> str:
    return (
        "<record><recordData>"
        '<record xmlns="http://www.loc.gov/MARC21/slim" type="Bibliographic">'
        f"<leader>00000n{kind}m a2200000 c 4500</leader>"
        f"{''.join(fields)}</record></recordData></record>"
    )


def answer(*records: str) -> str:
    return ENVELOPE.format(count=len(records), records="".join(records))


NEW_PRINT = record(
    field("020", ("a", "9780000000019")),
    field("041", ("a", "ger"), ("h", "eng")),
    field("100", ("a", "Vale, Tamsin"), ("4", "aut")),
    field("245", ("a", "Aschenklingen"), ("b", "Roman"), ("c", "Tamsin Vale")),
    field("264", ("b", "Nordlicht Verlag"), ("c", "02/2020")),
    field("700", ("a", "Muster, Kim"), ("4", "trl")),
    field("800", ("a", "Vale, Tamsin"), ("t", "\x98Die\x9c Asche-Saga"), ("v", "Band 1")),
)
OLD_EBOOK = record(
    field("020", ("a", "9780000000002")),
    field("041", ("a", "ger")),
    field("100", ("a", "Vale, Tamsin")),
    field("245", ("a", "Aschenklingen"), ("b", "Roman")),
    field("264", ("b", "Nordlicht E-Books"), ("c", "2011")),
)
FRENCH = record(
    field("041", ("a", "fre")),
    field("100", ("a", "Vale, Tamsin")),
    field("245", ("a", "Lames de cendre")),
)
SHEET_MUSIC = record(
    field("041", ("a", "ger")),
    field("100", ("a", "Vale, Tamsin")),
    field("245", ("a", "Aschenklingen")),
    kind="c",
)


def client(body: str, seen: list[httpx.Request] | None = None) -> DnbClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(200, text=body, headers={"content-type": "text/xml"})

    return DnbClient(transport=httpx.MockTransport(handler))


async def test_every_word_of_the_query_is_asked_for() -> None:
    seen: list[httpx.Request] = []

    await client(answer(), seen).search('Vale\'s "Ash" and Harbor, Band 2!')

    [request] = seen
    assert request.url.host == "services.dnb.de"
    assert request.url.params["query"] == "Vale and Ash and Harbor and Band and 2"
    assert request.url.params["recordSchema"] == "MARC21-xml"


async def test_a_query_without_a_word_asks_nothing() -> None:
    seen: list[httpx.Request] = []

    assert await client(answer(), seen).search(" - ! ") == []
    assert seen == []


async def test_editions_of_a_work_are_one_hit() -> None:
    [hit] = await client(answer(OLD_EBOOK, FRENCH, SHEET_MUSIC, NEW_PRINT)).search("Aschen")

    assert hit.source == "dnb"
    assert (hit.title, hit.subtitle, hit.authors) == ("Aschenklingen", None, ["Tamsin Vale"])
    assert (hit.series, hit.position) == ("Die Asche-Saga", "1")
    assert (hit.language, hit.year) == (Language.DE, 2020)
    assert (hit.isbn, hit.publisher, hit.cover_url) == ("9780000000019", "Nordlicht Verlag", None)


async def test_a_language_narrows_the_hits() -> None:
    assert await client(answer(NEW_PRINT)).search("Aschen", language=Language.EN) == []


@pytest.mark.parametrize(
    "body",
    [
        DIAGNOSTICS,
        "<searchRetrieveResponse>",
        '<!DOCTYPE x [<!ENTITY a "a">]><searchRetrieveResponse/>',
    ],
)
async def test_an_answer_that_is_none_is_an_error(body: str) -> None:
    with pytest.raises(IntegrationResponseError):
        await client(body).search("Aschen")
