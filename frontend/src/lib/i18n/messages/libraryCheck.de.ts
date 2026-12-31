/** AI check of book folders in the library (UP-26). Own file, so that `de.ts` only gets one line. */
export const libraryCheckDe = {
	'libraryCheck.ask': 'Mit KI prüfen',
	'libraryCheck.askAgain': 'Erneut mit KI prüfen',
	'libraryCheck.askNext': 'Nächste {count} mit KI prüfen',
	'libraryCheck.help':
		'Die KI liest Ordner-, Dateinamen und Tags, sucht bei Audible und vergleicht Laufzeit, Sprache, Sprecher, gekürzt und Hörspiel mit dem Katalog. Sie prüft höchstens 10 Ordner auf einmal, die Grenzen aus den KI-Einstellungen gelten. Geändert wird nur, was du bestätigst.',
	'libraryCheck.queued': '{count} Ordner werden mit KI geprüft.',
	'libraryCheck.allChecked': 'Alle gezeigten Ordner sind schon geprüft.',
	'libraryCheck.running': 'KI prüft den Ordner …',

	'libraryCheck.verdict.confirmed': 'KI: Zuordnung passt',
	'libraryCheck.verdict.doubtful': 'KI: Zuordnung zweifelhaft',
	'libraryCheck.verdict.wrong': 'KI: falsches Buch zugeordnet',
	'libraryCheck.verdict.identified': 'KI: Buch erkannt',
	'libraryCheck.verdict.unknown': 'KI: nicht erkannt',

	'libraryCheck.doubt.runtime': 'Laufzeit weicht ab',
	'libraryCheck.doubt.language': 'Sprache weicht ab',
	'libraryCheck.doubt.narrator': 'Sprecher weicht ab',
	'libraryCheck.doubt.abridged': 'Gekürzt und ungekürzt weichen ab',
	'libraryCheck.doubt.dramatized': 'Hörspiel und Lesung weichen ab',
	'libraryCheck.doubt.sources': 'Quellen sind uneins',

	'libraryCheck.reading': 'Aus dem Ordner gelesen',
	'libraryCheck.folder': '{audio} Audiodateien, {duration}',
	'libraryCheck.folderNoDuration': '{audio} Audiodateien',
	'libraryCheck.candidates': 'Treffer bei Audible',
	'libraryCheck.noCandidates': 'Audible fand nichts Passendes.',
	'libraryCheck.best': 'Vorschlag der KI',
	'libraryCheck.linkedNow': 'jetzt zugeordnet',
	'libraryCheck.volume': 'Band {position}',
	'libraryCheck.abridged': 'gekürzt',
	'libraryCheck.drama': 'Hörspiel',
	'libraryCheck.link': 'So zuordnen',
	'libraryCheck.linked': 'Zugeordnet. Die Prüfung der Bibliothek ist aktualisiert.',
	'libraryCheck.linkedAutomatically':
		'Automatisch zugeordnet. Stimmt das nicht, wähle eine andere Ausgabe.',
	'libraryCheck.position': 'Band in „{series}“: {current} → {suggested}',
	'libraryCheck.positionNone': 'ohne Nummer',
	'libraryCheck.adoptPosition': 'Bandnummer übernehmen',
	'libraryCheck.positionAdopted': 'Bandnummer übernommen und festgehalten.',
	'libraryCheck.problem': 'Hinweis: {message}'
};
