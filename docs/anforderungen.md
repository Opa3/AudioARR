# Muss-Anforderungen

Die Kernanforderung kommt aus der Frage, was an anderen Werkzeugen gefehlt hat (F-01): Bei den
bisher getesteten hat ein Buch wünschen nie zuverlässig funktioniert, wegen anderer Ordnerstruktur,
unausgereifter Abläufe und Büchern, die nicht richtig in Serien einsortiert wurden. Diese Seite
schreibt die drei Bereiche als Anforderungen fest, jede mit einem Abnahmekriterium, das sich im
Probebetrieb prüfen lässt, und mit den Tests, die sie heute absichern (AP-002).

Die Checklisten pro Meilenstein in [abnahme.md](abnahme.md) verweisen auf diese Nummern.

## W – Wunsch-Ablauf

| Nr. | Anforderung | Abnahmekriterium | Abgesichert durch |
| --- | --- | --- | --- |
| W-1 | Ein Buch lässt sich mit Sprache wünschen, der Wunsch ist sofort sichtbar. | Ein Buch über die Suche wünschen: Es steht unter Wünsche mit Sprache und Status. Ein zweiter Wunsch für dasselbe Buch oder ein Buch, das schon in der Bibliothek ist, wird abgelehnt und nennt den vorhandenen. | `tests/api/test_wishes_api.py` (`test_wish_for_an_audible_edition`, `test_second_wish_is_a_conflict`, `test_owned_book_is_a_conflict`) |
| W-2 | Ein Wunsch läuft ohne weitere Handgriffe bis in Audiobookshelf: suchen, auswählen, laden, importieren, Scan, Prüfung. | Ein Wunsch für ein Buch, das es bei MAM gibt, steht nach dem Download ohne einen Klick in Audiobookshelf beim richtigen Autor, in der richtigen Serie, mit der richtigen Bandnummer. | `tests/test_pipeline.py::test_a_sure_hit_is_downloaded_on_its_own`, `tests/test_imports.py::test_a_finished_download_lands_in_the_library_and_is_checked` |
| W-3 | Jeder Wunsch zeigt seinen Schritt und bei Problemen den Grund und die nächste mögliche Aktion. | Ein Wunsch ohne passenden Treffer zeigt, warum, und bietet erneut suchen oder von Hand auswählen an. Nur Knöpfe, die gerade gehen, sind zu sehen. | `tests/test_pipeline.py::test_nothing_suitable_leaves_the_wish_open`, `tests/test_imports.py::test_a_doubtful_download_waits_for_a_decision` |
| W-4 | Eine ganze Serie oder ihre fehlenden Bände lassen sich auf einmal wünschen. | Serienwunsch für eine Serie mit vorhandenen Bänden: Nur die fehlenden werden gewünscht, in Lesereihenfolge, ohne Sammelausgaben. | `tests/api/test_wishes_api.py::test_series_wish_lists_volumes_in_reading_order`, `tests/core/test_catalog.py::test_series_skips_volumes_in_another_language` |
| W-5 | Ausfälle halten einen Wunsch an, verlieren ihn aber nicht. | qBittorrent oder Prowlarr kurz stoppen: Der Wunsch wartet mit Hinweis und läuft danach von selbst weiter. Ein verschwundener Download führt zu einer neuen Suche. | `tests/test_pipeline.py` (`test_while_qbittorrent_is_down_downloads_wait`, `test_a_failing_search_is_retried_and_shown`, `test_a_vanished_download_leads_to_a_new_search`) |
| W-6 | Gesucht wird in der gewünschten Sprache, ungekürzt hat Vorrang. | Zu einem Buch gibt es eine gekürzte und eine ungekürzte Fassung: AudioARR nimmt die ungekürzte, eine andere Sprache nie von selbst. | `tests/core/test_scoring.py::test_abridged_depends_on_the_profile`, `tests/core/test_scoring.py::test_unknown_language_lowers_confidence` |

## O – Robuste Ordnerstruktur

| Nr. | Anforderung | Abnahmekriterium | Abgesichert durch |
| --- | --- | --- | --- |
| O-1 | Neue Bücher landen im Layout der Bibliothek: `Autor/Serie (DE)/NN - Titel/` mit `cover.jpg` und `metadata.json` im Format von Audiobookshelf. Das Namensschema ist einstellbar. | Ein neuer Band einer neuen Serie: Ordner mit Sprachzusatz, zweistellige Bandnummer, Cover und `metadata.json` liegen daneben, Audiobookshelf liest Titel, Serie und Band daraus. | `tests/importer/test_planner.py::test_new_series_gets_the_language_suffix`, `tests/importer/test_executor.py::test_metadata_json_in_the_format_of_audiobookshelf`, `tests/importer/test_executor.py::test_the_library_scan_sees_the_book_as_intended` |
| O-2 | Vorhandene Ordner werden wiedererkannt und weiterverwendet, umbenannt wird nichts. | Ein neuer Band einer Serie, die schon ohne Sprachzusatz und mit anderer Schreibweise des Autors in der Bibliothek liegt, landet in diesen Ordnern. Die Bandnummer folgt dem Stil der Nachbarn (`1 -`, `01 -`). | `tests/importer/test_planner.py` (`test_existing_series_folder_without_suffix_is_reused_for_german_books`, `test_author_folder_spelled_differently_is_reused`, `test_position_follows_the_style_of_the_series_folder`) |
| O-3 | Namen sind auf jedem Dateisystem sicher, nichts zeigt aus der Bibliothek heraus. | Titel mit `:`, `/`, `?` und Umlauten ergeben gültige Ordnernamen mit Umlauten; eine Verknüpfung im Zielpfad bricht den Import ab. | `tests/importer/test_planner.py` (`test_names_are_made_safe`, `test_linked_folder_in_the_library_is_unsafe`), `tests/importer/test_executor.py::test_link_planted_in_the_library_is_refused` |
| O-4 | Ein Import zerstört nichts und lässt sich wiederholen. Die Dateien zum Seeden bleiben unverändert. | Denselben Import zweimal starten: Der zweite Lauf ändert nichts. Die Dateien im Download-Ordner haben danach denselben Inhalt und Zeitstempel. | `tests/importer/test_executor.py` (`test_second_run_changes_nothing`, `test_the_download_is_never_changed`, `test_import_with_hardlinks`, `test_leftovers_of_a_crashed_run_are_cleaned_up`) |
| O-5 | Mehrteilige Hörbücher liegen in der richtigen Reihenfolge flach im Buchordner. | Ein Download mit CD-Ordnern ergibt durchnummerierte Dateien in Abspielreihenfolge; bei Lücken oder widersprüchlicher Reihenfolge fragt AudioARR. | `tests/importer/test_files_and_ordering.py` (`test_cd_folders_come_in_disc_order`, `test_gaps_are_missing_parts`, `test_tags_that_contradict_the_names_are_a_problem`) |
| O-6 | Nur Hörbücher kommen in die Bibliothek. | Ein Download mit einer ausführbaren Datei, einem Archiv oder einem Video wird abgelehnt. | `tests/importer/test_analysis.py` (`test_files_that_block_the_import`, `test_unreadable_empty_and_video_files`) |

## S – Korrekte Serienzuordnung

| Nr. | Anforderung | Abnahmekriterium | Abgesichert durch |
| --- | --- | --- | --- |
| S-1 | Serien werden pro Sprache getrennt geführt. | „Das Rad der Zeit“ erscheint als deutsche Serie mit 37 und als englische mit 14 Bänden, ein deutscher Band landet nie in der englischen. | `tests/core/test_catalog.py::test_languages_are_kept_apart`, `tests/importer/test_planner.py::test_series_folder_in_another_language_is_left_alone` |
| S-2 | Die Bandnummer stimmt: aus dem Katalog, fehlende von Hardcover, von Hand festlegbar. | Ein Band, den Audible ohne Nummer führt, bekommt sie von Hardcover; eine von Hand gesetzte Nummer bleibt auch nach dem nächsten Abgleich. | `tests/test_library_sync.py::test_volumes_without_number_get_hardcovers_if_it_is_on`, `tests/api/test_catalog_edit.py::test_a_volume_number_set_by_hand_stays_until_unlocked` |
| S-3 | Vor dem Import werden Autor, Serie, Bandnummer und Sprache geprüft. Im Zweifel fragt AudioARR, statt falsch einzusortieren. | Ein Download, dessen Sprache oder Laufzeit nicht zum Katalog passt, oder dessen Bandnummer schon belegt ist, wartet auf eine Entscheidung. | `tests/importer/test_planner.py` (`test_language_in_the_tags_must_fit`, `test_runtime_is_compared_with_the_catalog`, `test_position_already_taken`, `test_series_folder_without_any_language_hint_is_a_question`) |
| S-4 | Nach dem Import prüft AudioARR in Audiobookshelf, ob das Buch mit Serie und Bandnummer angekommen ist. | Zeigt Audiobookshelf eine andere Serie oder das Buch gar nicht, steht der Wunsch auf „Eingriff nötig“. | `tests/test_imports.py` (`test_a_wrong_series_in_audiobookshelf_needs_attention`, `test_a_book_audiobookshelf_never_shows_needs_attention`) |
| S-5 | Sammelausgaben zählen nicht als Band. | Eine Box mit Band 1 bis 3 erscheint als eigenes Buch, nicht als Band 1, und füllt keine Lücke. | `tests/core/test_catalog.py::test_omnibus_is_a_book_of_its_own` |

## Was nicht dazu gehört

Diese Liste deckt nur die Kernanforderung ab. Alles Weitere (M4B, Überwachung, KI, Portal)
steht als Soll oder Kann im Plan.
