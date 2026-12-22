"""Table test for the release name parser.

Each row is a release name and exactly the fields the parser must read from it. Fields that
are not listed must stay empty, so a row also proves that nothing is invented.

The names follow the shapes found in practice: titles as Prowlarr builds them for MyAnonamouse
(``Title by Author [LANG / TYPE]``), folder names as uploaders choose them, and scene names.
They contain no user names, passkeys or tracker ids. When a real name is parsed wrongly, add
a new row with the same shape but invented authors and titles, then fix the parser. Do not
copy names from a real download folder or library into this file.
"""

import pytest

from audioarr.core.releases import AudioFormat, ForeignMedia, ParsedRelease, parse_release_name
from audioarr.core.types import EditionKind, Language

CASES: list[tuple[str, dict[str, object]]] = [
    # --- Prowlarr titles for MyAnonamouse ---------------------------------------------------
    (
        "Project Hail Mary by Andy Weir [ENG / M4B]",
        {
            "title": "Project Hail Mary",
            "authors": ("Andy Weir",),
            "format": "m4b",
            "language": "en",
            "language_code": "en",
        },
    ),
    (
        "Der Schwarm by Frank Schätzing [GER / MP3] [VIP]",
        {
            "title": "Der Schwarm",
            "authors": ("Frank Schätzing",),
            "format": "mp3",
            "language": "de",
            "language_code": "de",
        },
    ),
    (
        "Good Omens by Terry Pratchett, Neil Gaiman [ENG / M4B]",
        {
            "title": "Good Omens",
            "authors": ("Terry Pratchett", "Neil Gaiman"),
            "format": "m4b",
            "language": "en",
            "language_code": "en",
        },
    ),
    (
        # A title that is a number must not be read as a year.
        "1984 by George Orwell [ENG / M4B]",
        {
            "title": "1984",
            "authors": ("George Orwell",),
            "format": "m4b",
            "language": "en",
            "language_code": "en",
        },
    ),
    (
        # "by" inside the title: the last one names the author.
        "Stand by Me by Stephen King [ENG / MP3]",
        {
            "title": "Stand by Me",
            "authors": ("Stephen King",),
            "format": "mp3",
            "language": "en",
            "language_code": "en",
        },
    ),
    (
        # A language word in the title is not a language tag.
        "The English Patient by Michael Ondaatje [ENG / M4B]",
        {
            "title": "The English Patient",
            "authors": ("Michael Ondaatje",),
            "format": "m4b",
            "language": "en",
            "language_code": "en",
        },
    ),
    (
        # A dash in the title stays part of the title when the author follows "by".
        "Die Tribute von Panem 1 - Tödliche Spiele by Suzanne Collins [GER / M4B]",
        {
            "title": "Die Tribute von Panem 1 - Tödliche Spiele",
            "authors": ("Suzanne Collins",),
            "format": "m4b",
            "language": "de",
            "language_code": "de",
        },
    ),
    (
        "Harry Potter und der Stein der Weisen (Ungekürzt) by J.K. Rowling [GER / M4B]",
        {
            "title": "Harry Potter und der Stein der Weisen",
            "authors": ("J.K. Rowling",),
            "format": "m4b",
            "language": "de",
            "language_code": "de",
            "abridged": False,
        },
    ),
    (
        # A language AudioARR does not manage: the code is kept, ``language`` stays empty.
        "Le Petit Prince by Antoine de Saint-Exupéry [FRE / MP3]",
        {
            "title": "Le Petit Prince",
            "authors": ("Antoine de Saint-Exupéry",),
            "format": "mp3",
            "language_code": "fr",
        },
    ),
    (
        "The Hobbit (Dramatized) by J. R. R. Tolkien [ENG / MP3]",
        {
            "title": "The Hobbit",
            "authors": ("J. R. R. Tolkien",),
            "format": "mp3",
            "language": "en",
            "language_code": "en",
            "edition_kind": "audio_drama",
        },
    ),
    (
        # No author on the tracker: Prowlarr sends the bare title.
        "Die Känguru-Chroniken [GER / M4B]",
        {
            "title": "Die Känguru-Chroniken",
            "format": "m4b",
            "language": "de",
            "language_code": "de",
        },
    ),
    # --- Folder names -----------------------------------------------------------------------
    ("Andy Weir - Project Hail Mary", {"title": "Project Hail Mary", "authors": ("Andy Weir",)}),
    ("George Orwell - 1984", {"title": "1984", "authors": ("George Orwell",)}),
    ("Blade Runner 2049", {"title": "Blade Runner 2049"}),
    (
        "Agatha Christie - Death by Drowning",
        {"title": "Death by Drowning", "authors": ("Agatha Christie",)},
    ),
    (
        "Brandon Sanderson - The Stormlight Archive 01 - The Way of Kings (Unabridged)"
        " [B003ZWFO7E]",
        {
            "title": "The Way of Kings",
            "authors": ("Brandon Sanderson",),
            "series": "The Stormlight Archive",
            "series_position": "1",
            "abridged": False,
            "asin": "B003ZWFO7E",
        },
    ),
    (
        "Frank Schätzing - Der Schwarm (ungekürzt) [2004] [64kbps] [M4B]",
        {
            "title": "Der Schwarm",
            "authors": ("Frank Schätzing",),
            "format": "m4b",
            "bitrate_kbps": 64,
            "abridged": False,
            "year": 2004,
        },
    ),
    (
        "Sebastian Fitzek - Der Insasse - gelesen von Simon Jäger (2018) MP3 128kbps",
        {
            "title": "Der Insasse",
            "authors": ("Sebastian Fitzek",),
            "narrators": ("Simon Jäger",),
            "format": "mp3",
            "bitrate_kbps": 128,
            "year": 2018,
        },
    ),
    (
        "Terry Pratchett - Discworld 08 - Guards! Guards! (read by Nigel Planer) [MP3 64k]",
        {
            "title": "Guards! Guards!",
            "authors": ("Terry Pratchett",),
            "narrators": ("Nigel Planer",),
            "series": "Discworld",
            "series_position": "8",
            "format": "mp3",
            "bitrate_kbps": 64,
        },
    ),
    (
        # "ES" is a title here, not Spanish.
        "Stephen King - ES [Ungekürzte Lesung] 128 kbit/s",
        {
            "title": "ES",
            "authors": ("Stephen King",),
            "bitrate_kbps": 128,
            "abridged": False,
            "edition_kind": "reading",
        },
    ),
    (
        "Rowling, J.K. - Harry Potter and the Philosopher's Stone (Narrated by Stephen Fry)"
        " [Unabridged] [FLAC]",
        {
            "title": "Harry Potter and the Philosopher's Stone",
            "authors": ("J.K. Rowling",),
            "narrators": ("Stephen Fry",),
            "format": "flac",
            "abridged": False,
        },
    ),
    (
        "Terry Pratchett & Neil Gaiman - Good Omens (Full Cast Audio Drama) 2019",
        {
            "title": "Good Omens",
            "authors": ("Terry Pratchett", "Neil Gaiman"),
            "year": 2019,
            "edition_kind": "audio_drama",
        },
    ),
    (
        "Walter Moers - Die Stadt der Träumenden Bücher"
        " (Autorisierte Lesefassung, Sprecher: Dirk Bach)",
        {
            "title": "Die Stadt der Träumenden Bücher",
            "authors": ("Walter Moers",),
            "narrators": ("Dirk Bach",),
            "abridged": True,
            "edition_kind": "reading",
        },
    ),
    (
        "Marc-Uwe Kling - Die Känguru-Chroniken (Live und ungekürzt) 2009 OPUS 48k",
        {
            "title": "Die Känguru-Chroniken",
            "authors": ("Marc-Uwe Kling",),
            "format": "opus",
            "bitrate_kbps": 48,
            "abridged": False,
            "year": 2009,
        },
    ),
    (
        "Andreas Eschbach - Das Jesus-Video [German] [Abridged]",
        {
            "title": "Das Jesus-Video",
            "authors": ("Andreas Eschbach",),
            "language": "de",
            "language_code": "de",
            "abridged": True,
        },
    ),
    (
        # Audio drama series: series, episode number, title, no author.
        "Die drei ??? - 200 - Feuriges Auge (Hörspiel)",
        {
            "title": "Feuriges Auge",
            "series": "Die drei ???",
            "series_position": "200",
            "edition_kind": "audio_drama",
        },
    ),
    (
        # En dashes instead of hyphens.
        "Michael Ende \u2013 Momo \u2013 Hörspiel",
        {"title": "Momo", "authors": ("Michael Ende",), "edition_kind": "audio_drama"},
    ),
    (
        # Unknown parentheses stay in the title instead of being guessed at.
        "Dan Brown - Origin (Dan Brown) 2017",
        {"title": "Origin (Dan Brown)", "authors": ("Dan Brown",), "year": 2017},
    ),
    # --- Audible style names with ASIN ------------------------------------------------------
    ("Dune [B002V1OF70]", {"title": "Dune", "asin": "B002V1OF70"}),
    (
        "Die Gefährten (Der Herr der Ringe, Band 1) {B0D5W3K2QX}.m4b",
        {
            "title": "Die Gefährten",
            "series": "Der Herr der Ringe",
            "series_position": "1",
            "format": "m4b",
            "asin": "B0D5W3K2QX",
        },
    ),
    (
        "Brandon Sanderson - Edgedancer (The Stormlight Archive #2.5) [Unabridged] [64 kbps]",
        {
            "title": "Edgedancer",
            "authors": ("Brandon Sanderson",),
            "series": "The Stormlight Archive",
            "series_position": "2.5",
            "bitrate_kbps": 64,
            "abridged": False,
        },
    ),
    # --- Scene names ------------------------------------------------------------------------
    (
        "Stephen_King-Es-Ungekuerzt-DE-AUDIOBOOK-WEB-2017-GRP",
        {
            "title": "Es",
            "authors": ("Stephen King",),
            "language": "de",
            "language_code": "de",
            "abridged": False,
            "year": 2017,
        },
    ),
    (
        "Sebastian.Fitzek.-.Das.Paket.2016.GERMAN.AUDIOBOOK.MP3-GROUP",
        {
            "title": "Das Paket",
            "authors": ("Sebastian Fitzek",),
            "format": "mp3",
            "language": "de",
            "language_code": "de",
            "year": 2016,
        },
    ),
    (
        # No tags, so the last part is a title and not a release group.
        "Terry_Pratchett-Scheibenwelt_08-Wachen",
        {
            "title": "Wachen",
            "authors": ("Terry Pratchett",),
            "series": "Scheibenwelt",
            "series_position": "8",
        },
    ),
    # --- More folder names in the shapes uploaders use ---------------------------------------
    # Invented names: number prefixes, "Title - Series 4", scene names, Audible style with ASIN.
    ("00 Early Frost", {"title": "Early Frost", "series_position": "0"}),
    ("001_und der Wunder-Kakadu", {"title": "und der Wunder-Kakadu", "series_position": "1"}),
    (
        "01 Stormcaller [GA]",
        {"title": "Stormcaller", "series_position": "1", "edition_kind": "audio_drama"},
    ),
    (
        "5 Pale Harbors - Song of Seven",
        {"title": "Pale Harbors", "series": "Song of Seven", "series_position": "5"},
    ),
    (
        "A Garden of Salt and Lanterns - Nora K. Vale",
        {"title": "A Garden of Salt and Lanterns", "authors": ("Nora K. Vale",)},
    ),
    (
        "A Quiet Boy's Guide to Trouble (A Quiet Boy\u2019s Guide to Trouble, Book 1).m4b",
        {
            "title": "A Quiet Boy's Guide to Trouble",
            "series": "A Quiet Boy\u2019s Guide to Trouble",
            "series_position": "1",
            "format": "m4b",
        },
    ),
    ("A Rangers Oath - Mara Fielding", {"title": "A Rangers Oath", "authors": ("Mara Fielding",)}),
    (
        "Tomasz.Zielinski.Der.erste.Schwur.2017.M4B.AAC.LC.m4b",
        {
            "title": "Der erste Schwur",
            "authors": ("Tomasz Zielinski",),
            "format": "m4b",
            "year": 2017,
        },
    ),
    (
        "As Cold as Stone - Lena Marsh.mp3",
        {"title": "As Cold as Stone", "authors": ("Lena Marsh",), "format": "mp3"},
    ),
    (
        "Staub zu Staub - Blue Harbor 4",
        {"title": "Staub zu Staub", "series": "Blue Harbor", "series_position": "4"},
    ),
    (
        "Vandermeer, Tobias - The Final Answer (1956) narrated by Paul Archer (2009) [Unabridged]",
        {
            "title": "The Final Answer",
            "authors": ("Tobias Vandermeer",),
            "narrators": ("Paul Archer",),
            "abridged": False,
            "year": 1956,
        },
    ),
    (
        "Greywind's Omen - Mara Fielding (M4B)",
        {"title": "Greywind's Omen", "authors": ("Mara Fielding",), "format": "m4b"},
    ),
    (
        "Jonas Falk - Ketten der Stille (Nebelwacht 6)",
        {
            "title": "Ketten der Stille",
            "authors": ("Jonas Falk",),
            "series": "Nebelwacht",
            "series_position": "6",
        },
    ),
    (
        "Jonas Falk - Die Nebelmeer-Chroniken 10 - Der Schlüssel der Morgenröte",
        {
            "title": "Der Schlüssel der Morgenröte",
            "authors": ("Jonas Falk",),
            "series": "Die Nebelmeer-Chroniken",
            "series_position": "10",
        },
    ),
    (
        "Jonas Falk - Aventra (Unabridged, M4B, Monolithic, German)",
        {
            "title": "Aventra",
            "authors": ("Jonas Falk",),
            "format": "m4b",
            "language": "de",
            "language_code": "de",
            "abridged": False,
        },
    ),
    (
        "Jonas Falk - Shores of the Dimwater (126k M4B)",
        {
            "title": "Shores of the Dimwater",
            "authors": ("Jonas Falk",),
            "format": "m4b",
            "bitrate_kbps": 126,
        },
    ),
    (
        "Jonas.Falk.Halcyon.2023.M4B.AAC.LC.m4b",
        {"title": "Halcyon", "authors": ("Jonas Falk",), "format": "m4b", "year": 2023},
    ),
    (
        "Jonas_Falk_-_Nebelwacht_07_-_Eisen_der_Riesen",
        {
            "title": "Eisen der Riesen",
            "authors": ("Jonas Falk",),
            "series": "Nebelwacht",
            "series_position": "7",
        },
    ),
    (
        "Keepers of the Oath\ua789 Wildlands\ua789 Storm on the Hills, Book 2",
        {
            "title": "Keepers of the Oath",
            "series": "Wildlands: Storm on the Hills",
            "series_position": "2",
        },
    ),
    (
        "Mend'd Kettle Road by Peter Halloway",
        {"title": "Mend'd Kettle Road", "authors": ("Peter Halloway",)},
    ),
    ("Das Otter-Manifest-Live und ungekürzt", {"title": "Das Otter-Manifest", "abridged": False}),
    (
        "Das Siegel der Vorzeit - The Warden Prequel 3 [B0EXAMPLE2].m4b",
        {
            "title": "Das Siegel der Vorzeit",
            "series": "The Warden Prequel",
            "series_position": "3",
            "format": "m4b",
            "asin": "B0EXAMPLE2",
        },
    ),
    (
        "Das stille Haus - Die vier 78.m4b",
        {
            "title": "Das stille Haus",
            "series": "Die vier",
            "series_position": "78",
            "format": "m4b",
        },
    ),
    (
        "Die Vier Spürnasen - Folge 236 - Im Bann Des Wasserwolfs",
        {
            "title": "Im Bann Des Wasserwolfs",
            "series": "Die Vier Spürnasen",
            "series_position": "236",
        },
    ),
    (
        "Die vier Spürnasen 006 Und Der Flüsternde Leuchtturm",
        {
            "title": "Und Der Flüsternde Leuchtturm",
            "series": "Die vier Spürnasen",
            "series_position": "6",
        },
    ),
    (
        "Die vier Spürnasen 220 - Der Turm der Schatten",
        {
            "title": "Der Turm der Schatten",
            "series": "Die vier Spürnasen",
            "series_position": "220",
        },
    ),
    (
        "Die vier und der weisse Hund [Neuaufnahme].m4b",
        {"title": "Die vier und der weisse Hund", "format": "m4b"},
    ),
    (
        "Die_Vier_Spürnasen-233_Die_Stunde_Der_Nebel-320",
        {
            "title": "Die Stunde Der Nebel",
            "series": "Die Vier Spürnasen",
            "series_position": "233",
            "bitrate_kbps": 320,
        },
    ),
    (
        "Mara Fielding - Rise of the Tribes - 5.4 The Burning Comet",
        {
            "title": "The Burning Comet",
            "authors": ("Mara Fielding",),
            "series": "Rise of the Tribes",
            "series_position": "5.4",
        },
    ),
    (
        "Mara Fielding - Beyond the Old Rangers, Book 1",
        {"title": "Beyond the Old Rangers", "authors": ("Mara Fielding",), "series_position": "1"},
    ),
    (
        "Mara Fielding - Rangers Super Edition 07 - Greywind's Gale",
        {
            "title": "Greywind's Gale",
            "authors": ("Mara Fielding",),
            "series": "Rangers Super Edition",
            "series_position": "7",
        },
    ),
    (
        "Onward the Citadel (The Citadel Series Prequels, Book 2).m4b",
        {
            "title": "Onward the Citadel",
            "series": "The Citadel Series Prequels",
            "series_position": "2",
            "format": "m4b",
        },
    ),
    ("Hale, Martin - The Rhinoceros", {"title": "The Rhinoceros", "authors": ("Martin Hale",)}),
    (
        "Riskante Treue\ua789 Die Wächter von Arden 2_B00EXAMPL1",
        {
            "title": "Riskante Treue",
            "series": "Die Wächter von Arden",
            "series_position": "2",
            "asin": "B00EXAMPL1",
        },
    ),
    (
        "Lena Marsh \u2013 A Quiet Boy's Guide to Trouble 02 \u2013 Quiet Boy, Loud Night",
        {
            "title": "Quiet Boy, Loud Night",
            "authors": ("Lena Marsh",),
            "series": "A Quiet Boy's Guide to Trouble",
            "series_position": "2",
        },
    ),
    (
        "Tower of Ash and Rain by Nora K. Vale.m4a",
        {"title": "Tower of Ash and Rain", "authors": ("Nora K. Vale",), "format": "m4a"},
    ),
    (
        "In the Unlikely Hour (Unabridged).m4b",
        {"title": "In the Unlikely Hour", "format": "m4b", "abridged": False},
    ),
    (
        "Peter  Halloway   Theft at the IGB",
        {"title": "Theft at the IGB", "authors": ("Peter Halloway",)},
    ),
    (
        "Tobias_Vandermeer-Die_Leuchtfeuer_Trilogie_1-Leuchtfeuer-Audiobook-WEB-MP3-DE-2022-GRP",
        {
            "title": "Leuchtfeuer",
            "authors": ("Tobias Vandermeer",),
            "series": "Die Leuchtfeuer Trilogie",
            "series_position": "1",
            "format": "mp3",
            "language": "de",
            "language_code": "de",
            "year": 2022,
        },
    ),
    (
        "Owen Blackwood - The Last Oath 1 - Klingenzeit",
        {
            "title": "Klingenzeit",
            "authors": ("Owen Blackwood",),
            "series": "The Last Oath",
            "series_position": "1",
        },
    ),
    (
        "Katrin_Berger_-_Nachtläufer_-_Band_02_-_Riskante_Freundschaft",
        {
            "title": "Riskante Freundschaft",
            "authors": ("Katrin Berger",),
            "series": "Nachtläufer",
            "series_position": "2",
        },
    ),
    (
        "Scheideweg der Krähen_ The Warden, Band 6 [B0EXAMPLE3].m4b",
        {
            "title": "Scheideweg der Krähen",
            "series": "The Warden",
            "series_position": "6",
            "format": "m4b",
            "asin": "B0EXAMPLE3",
        },
    ),
    (
        "Jan-Ole Kern - Die Otter-Apokryphen Live und ungekürzt",
        {"title": "Die Otter-Apokryphen", "authors": ("Jan-Ole Kern",), "abridged": False},
    ),
    (
        "ClarityLand\ua789 Helle Edition_B00EXAMPL2",
        {"title": "ClarityLand: Helle Edition", "asin": "B00EXAMPL2"},
    ),
    (
        "Lena.Marsh.Ninth.Gate.2023.M4B.AAC.LC.m4b",
        {"title": "Ninth Gate", "authors": ("Lena Marsh",), "format": "m4b", "year": 2023},
    ),
    (
        "Lena_Marsh-Glutgezeichnet_03-Jade_Storm-Audiobook-WEB-AAC-DE-2025-GRP.m4b",
        {
            "title": "Jade Storm",
            "authors": ("Lena Marsh",),
            "series": "Glutgezeichnet",
            "series_position": "3",
            "format": "m4b",
            "language": "de",
            "language_code": "de",
            "year": 2025,
        },
    ),
    (
        "Tom Ashby - Die Abenteuer des Herolds 1 - Das versteckte Siegel.m4a",
        {
            "title": "Das versteckte Siegel",
            "authors": ("Tom Ashby",),
            "series": "Die Abenteuer des Herolds",
            "series_position": "1",
            "format": "m4a",
        },
    ),
    (
        "Owen Blackwood, Jonas Falk - Das Lied der Zeit (komplett, Teil 1-37)",
        {"title": "Das Lied der Zeit", "authors": ("Owen Blackwood", "Jonas Falk")},
    ),
    (
        "Nora K. Vale - Die Erz#U00e4hlerin [1234567890]",
        {"title": "Die Erzählerin", "authors": ("Nora K. Vale",)},
    ),
    (
        "Nora K. Vale - [Crown of Ember 5] - City of Rain.m4b",
        {
            "title": "City of Rain",
            "authors": ("Nora K. Vale",),
            "series": "Crown of Ember",
            "series_position": "5",
            "format": "m4b",
        },
    ),
    (
        "Ember (Rangers\ua789 A Moonless Pack, Book 3)",
        {"title": "Ember", "series": "Rangers: A Moonless Pack", "series_position": "3"},
    ),
    ("Peter Halloway   Ashfall Gates", {"title": "Ashfall Gates", "authors": ("Peter Halloway",)}),
    (
        "Peter Halloway - Echoes of Frost (2013) 64K",
        {
            "title": "Echoes of Frost",
            "authors": ("Peter Halloway",),
            "bitrate_kbps": 64,
            "year": 2013,
        },
    ),
    (
        "Peter Halloway - The Hollow King - m4b",
        {"title": "The Hollow King", "authors": ("Peter Halloway",), "format": "m4b"},
    ),
    (
        "Peter.Halloway.Veloran.05.Silent.Rivers",
        {
            "title": "Silent Rivers",
            "authors": ("Peter Halloway",),
            "series": "Veloran",
            "series_position": "5",
        },
    ),
    (
        "Clara.Winslow.-.Die.Wächter.von.Arden.1-3.ungekuerzt-MP3",
        {
            "title": "Die Wächter von Arden 1-3",
            "authors": ("Clara Winslow",),
            "format": "mp3",
            "abridged": False,
        },
    ),
    (
        "The Pale Moon\ua789 Cedar Kingdom, Book 4",
        {"title": "The Pale Moon", "series": "Cedar Kingdom", "series_position": "4"},
    ),
    (
        "The Warden 2 - Die Stunde der Vergeltung",
        {"title": "Die Stunde der Vergeltung", "series": "The Warden", "series_position": "2"},
    ),
    (
        "The World of Owen Blackwood's The Turning Tide by Owen Blackwood, Maria Penrose",
        {
            "title": "The World of Owen Blackwood's The Turning Tide",
            "authors": ("Owen Blackwood", "Maria Penrose"),
        },
    ),
    (
        "The Serpents of Greyhollow  (The Tales of Ambrose and Quill #5) by Peter Halloway",
        {
            "title": "The Serpents of Greyhollow",
            "authors": ("Peter Halloway",),
            "series": "The Tales of Ambrose and Quill",
            "series_position": "5",
        },
    ),
    (
        "Rangers_ A Moonless Pack #3_ Ember",
        {"title": "Ember", "series": "Rangers: A Moonless Pack", "series_position": "3"},
    ),
    ("[01] Bent Honor", {"title": "Bent Honor", "series_position": "1"}),
    # --- Nothing to read --------------------------------------------------------------------
    ("", {}),
    ("   ", {}),
    ("[M4B]", {"format": "m4b"}),
]


@pytest.mark.parametrize(("name", "expected"), CASES, ids=[name or "empty" for name, _ in CASES])
def test_release_name_table(name: str, expected: dict[str, object]) -> None:
    parsed = parse_release_name(name)

    assert parsed.raw == name
    assert parsed.model_dump(exclude={"raw"}, exclude_defaults=True) == expected


KNOWN_LIMITS: list[tuple[str, dict[str, object]]] = [
    # A bare title with "by" and no author looks exactly like "Title by Author".
    ("Death by Chocolate", {"title": "Death by Chocolate"}),
    # A hyphen inside a name cannot be told from the separator in scene names.
    (
        "Jean-Paul_Moreau-Bretonische_Geheimnisse-Ungekuerzt-DE-AUDIOBOOK-2012-GRP",
        {
            "title": "Bretonische Geheimnisse",
            "authors": ("Jean-Paul Moreau",),
            "language": "de",
            "language_code": "de",
            "abridged": False,
            "year": 2012,
        },
    ),
    # Title first and author second cannot be told from the usual order when the title
    # looks like a name as well.
    (
        "Project Hail Mary - Andy Weir",
        {"title": "Project Hail Mary", "authors": ("Andy Weir",)},
    ),
    (
        "Jade_Flame_-_Lena_Marsh.m4b",
        {"title": "Jade Flame", "authors": ("Lena Marsh",), "format": "m4b"},
    ),
    (
        "Greywinds Gale - Mara Fielding",
        {"title": "Greywinds Gale", "authors": ("Mara Fielding",)},
    ),
    (
        "Mikas Verwandlung - Nachtläufer 1.mp3",
        {
            "title": "Mikas Verwandlung",
            "series": "Nachtläufer",
            "series_position": "1",
            "format": "mp3",
        },
    ),
    # Audible style "Title Series, Book N" without a separator between title and series.
    (
        "Ninth Gate Ninth Gate, Book 1.m4b",
        {"title": "Ninth Gate", "series": "Ninth Gate", "series_position": "1", "format": "m4b"},
    ),
    # A film with nothing but its name and year looks like a book.
    ("Cartoon Family (1999)", {"title": "Cartoon Family", "year": 1999, "foreign_media": "video"}),
]


@pytest.mark.xfail(strict=True, reason="known limit of parsing a name without further knowledge")
@pytest.mark.parametrize(("name", "wanted"), KNOWN_LIMITS, ids=[name for name, _ in KNOWN_LIMITS])
def test_known_limits(name: str, wanted: dict[str, object]) -> None:
    """Names the parser gets wrong on purpose. The matching step has to cope with them.

    If one of them starts to pass, move the row to ``CASES``.
    """
    parsed = parse_release_name(name)

    assert parsed.model_dump(exclude={"raw"}, exclude_defaults=True) == wanted


@pytest.mark.parametrize(
    ("name", "media"),
    [
        # Films and series, which often share a download folder with audiobooks.
        ("Starwatch - Season 1 (2023)", ForeignMedia.VIDEO),
        ("Example.Movie.2025.1080p.TS.EN-GRP", ForeignMedia.VIDEO),
        ("Example.Show.S02E04.1080p.AMZN.WEB-DL.DUAL.DDP2.0.H.264-GRP.mkv", ForeignMedia.VIDEO),
        ("Example Show (2018) S01 (1080p NF WEB-DL x265 10bit EAC3 5.1) [GRP]", ForeignMedia.VIDEO),
        ("Die.Beispielreise.2026.German.DTSD.DL.1080p.BluRay.x265-grp", ForeignMedia.VIDEO),
        ("Example.Part.Two.2024.2160p.UHD.BRRip.x265.HDR.DV.DD+5.1.Dual.GRP", ForeignMedia.VIDEO),
        ("Example Show - S24E08 - Play Time - 2160p HDR Ai Upscale -Grp", ForeignMedia.VIDEO),
        ("Example.Show.S09.GERMAN.DL.AC3.720p.BDRiP.x264-GRP", ForeignMedia.VIDEO),
        ("Example Movie (2001) [WEBRip] [720p]", ForeignMedia.VIDEO),
        ("Example Movie 2003 Remastered 1080p BluRay HEVC x265 5.1 GRP.mkv", ForeignMedia.VIDEO),
        ("Another Movie (2016) [2160p] [4K] [WEB] [5.1]", ForeignMedia.VIDEO),
        ("Example Cartoon (2013) S04E07 720p hevc x265 [GRP].mkv", ForeignMedia.VIDEO),
        ("Example Saga Episode VII - The Return (2015) [YTS.AG]", ForeignMedia.VIDEO),
        ("example.show.s05e05.720p.web.h264-grp[EZTVx.to].mkv", ForeignMedia.VIDEO),
        # Comics: "Lustiges Taschenbuch" volumes.
        ("LTB.001.-.Der.Beispielfalter.Verlag.1967.Nachdruck.1981", ForeignMedia.COMIC),
        ("LTB.002_-_Die_Lange_Reise_1._Auflage", ForeignMedia.COMIC),
        ("LTB.003_Der_stille_Dritte_1._Auflage", ForeignMedia.COMIC),
        ("Lustiges Taschenbuch 301 - Ein Tag am Meer", ForeignMedia.COMIC),
        ("Lustiges.Taschenbuch.594.-.Urlaub.am.See", ForeignMedia.COMIC),
        ("Lustiges.Taschenbuch.Sonder.Edition.90", ForeignMedia.COMIC),
        # E-books, only when no audio format is named.
        ("Jonas Falk - Aventra (EPUB)", ForeignMedia.EBOOK),
        ("Jonas Falk - Aventra.pdf", ForeignMedia.EBOOK),
    ],
)
def test_other_media_is_recognised(name: str, media: ForeignMedia) -> None:
    """A shared folder also holds films, series and comics. They must never pass as books."""
    assert parse_release_name(name).foreign_media is media


@pytest.mark.parametrize(
    "name",
    [
        "Die Vier Spürnasen - Folge 236 - Im Bann Des Wasserwolfs",
        "Jonas Falk - Aventra (EPUB, M4B)",
        "Tobias Vandermeer - Duskfall",
        "Terry_Pratchett-Scheibenwelt_08-Wachen",
    ],
)
def test_audiobooks_are_not_other_media(name: str) -> None:
    assert parse_release_name(name).foreign_media is None


def test_result_uses_the_domain_types() -> None:
    parsed = parse_release_name(
        "Frank Schätzing - Der Schwarm (Hörspiel) [GER] [M4B] gelesen von A B und C D"
    )

    assert parsed.language is Language.DE
    assert parsed.format is AudioFormat.M4B
    assert parsed.edition_kind is EditionKind.AUDIO_DRAMA
    assert parsed.author == "Frank Schätzing"
    assert parsed.narrator == "A B, C D"


def test_author_and_narrator_are_none_when_unknown() -> None:
    parsed = parse_release_name("Dune")

    assert parsed.author is None
    assert parsed.narrator is None


def test_unabridged_wins_over_the_word_it_contains() -> None:
    assert parse_release_name("Dune (Unabridged)").abridged is False
    assert parse_release_name("Dune (Abridged)").abridged is True
    assert parse_release_name("Dune").abridged is None


@pytest.mark.parametrize(
    "name",
    [
        "The Opus Trilogy by Some Author",
        "Some Author - Magnum Opus",
        "Some Author - Death in the Web",
        "Dan Simmons - Hyperion",
        "Learn German Fast by Some Author",
    ],
)
def test_ordinary_words_are_not_taken_for_tags(name: str) -> None:
    parsed = parse_release_name(name)

    assert parsed.format is None
    assert parsed.language_code is None
    assert parsed.title is not None
    assert parsed.title in name


@pytest.mark.parametrize(
    "name",
    [
        "-",
        "---",
        "()[]{}",
        "by",
        " by ",
        "(((",
        "]]] - [[[",
        "\x00\x00",
        "A - B - C - D - E - F",
        "a" * 5000,
        "- " * 500,
        "(" * 300 + ")" * 300,
        "by " * 200,
    ],
)
def test_odd_input_never_raises(name: str) -> None:
    assert isinstance(parse_release_name(name), ParsedRelease)
