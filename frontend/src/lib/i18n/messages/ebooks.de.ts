/** E-book requests in the admin area and their settings (docs/ebooks.md), spread into `de.ts`. */
export const ebooksDe = {
	'nav.ebooks': 'E-Books',
	'ebooks.title': 'E-Books',
	'ebooks.intro':
		'Alle angefragten E-Books. Fertige Dateien landen im E-Book-Ordner aus den Einstellungen.',
	'ebooks.filter.label': 'Anfragen filtern',
	'ebooks.filter.waiting': 'Wartet auf dich',
	'ebooks.filter.open': 'In Arbeit',
	'ebooks.filter.done': 'Fertig',
	'ebooks.filter.all': 'Alle',
	'ebooks.empty': 'Keine E-Book-Anfragen in dieser Auswahl.',
	'ebooks.by': 'von {name}',
	'ebooks.status.awaiting_approval': 'Wartet auf Freigabe',
	'ebooks.status.searching': 'Wird gesucht',
	'ebooks.status.not_found': 'Nicht gefunden',
	'ebooks.status.downloading': 'Wird geladen',
	'ebooks.status.done': 'Fertig',
	'ebooks.status.failed': 'Fehlgeschlagen',
	'ebooks.status.rejected': 'Abgelehnt',
	'ebooks.status.cancelled': 'Zurückgezogen',
	'ebooks.action.approve': 'Freigeben',
	'ebooks.action.reject': 'Ablehnen',
	'ebooks.action.retry': 'Neu suchen',
	'ebooks.action.cancel': 'Abbrechen',
	'ebooks.reason': 'Grund (optional)',
	'ebooks.hits': 'Treffer',
	'ebooks.noHits': 'Die letzte Suche hat keine Treffer gebracht.',
	'ebooks.seeders': '{count} Seeder',
	'ebooks.grab': 'Laden',
	'settings.ebooks.title': 'E-Books',
	'settings.ebooks.description':
		'E-Books lassen sich wie Hörbücher anfragen. Sie werden in einen eigenen Ordner gelegt, getrennt von der Hörbuch-Bibliothek.',
	'settings.ebooks.enabled': 'E-Books anfragen erlauben',
	'settings.ebooks.enabledHelp':
		'Freigabe und Grenzen gelten wie bei Hörbüchern. Dafür muss Prowlarr einen Indexer mit Büchern haben.',
	'settings.ebooks.folder': 'E-Book-Ordner',
	'settings.ebooks.folderHelp':
		'Zum Beispiel der Ordner einer E-Book-Bibliothek in Audiobookshelf. Er muss existieren und beschreibbar sein und darf nicht im Hörbuch- oder Download-Ordner liegen.',
	'settings.ebooks.absLibrary': 'Bibliothek in Audiobookshelf',
	'settings.ebooks.absLibraryHelp':
		'Die Bücher-Bibliothek, die diesen Ordner zeigt. Damit erscheint ein fertiges E-Book dort sofort und lässt sich aus der App zum Lesen öffnen. „Nur Hörbücher“ muss in dieser Bibliothek aus sein.',
	'settings.ebooks.portraitCovers': 'Cover im Hochformat suchen',
	'settings.ebooks.portraitCoversHelp':
		'Fragt Apple Books nach dem Cover des E-Books. Dafür gehen Titel und Autor an Apple. Aus: Es bleibt beim quadratischen Cover des Hörbuchs.',
	/** The way into the reader of Audiobookshelf. */
	'ebooks.read': 'In Audiobookshelf lesen',
	'ebooks.readTitle': '„{title}“ in Audiobookshelf lesen',
	/** E-books on "Meine Hörbücher". */
	'ebooks.mine.ready': 'Bereit zum Lesen',
	'ebooks.mine.way': 'E-Books unterwegs'
} as const;
