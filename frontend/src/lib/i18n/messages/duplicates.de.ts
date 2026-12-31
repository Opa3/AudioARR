/** Books that lie in the library more than once. Own file, so that `de.ts` only gets one line. */
export const duplicatesDe = {
	'duplicates.title': 'Doppelte Hörbücher',
	'duplicates.link': 'Doppelte Hörbücher finden',
	'duplicates.help':
		'Zeigt Bücher, die mehrfach in der Bibliothek liegen: in zwei Ordnern, als zweite Ausgabe oder auf Deutsch und Englisch. Kreuze an, was bleibt, gern auch mehrere, etwa eine deutsche und eine englische Fassung. Der Rest kommt in den Papierkorb der Bibliothek und lässt sich zurückholen, bis der Papierkorb geleert wird.',
	'duplicates.note.open': 'Offen: {count}',
	'duplicates.note.none': 'Nichts offen',
	'duplicates.view.label': 'Ansicht',
	'duplicates.view.open': 'Offen',
	'duplicates.view.kept': 'Behalten',
	'duplicates.empty': 'Kein Buch liegt doppelt.',
	'duplicates.emptyHelp':
		'Geprüft wird, was das letzte Einlesen der Bibliothek gefunden hat. Übersetzte Titel erkennt AudioARR nur, wenn die Serie in beiden Sprachen gleich heißt oder verknüpft ist.',
	'duplicates.emptyKept': 'Du hast noch keine Gruppe als „kein Duplikat“ behalten.',
	'duplicates.listening.not_configured':
		'Wer was gehört hat, ist nicht bekannt: Audiobookshelf ist nicht eingerichtet.',
	'duplicates.listening.unavailable':
		'Wer was gehört hat, ist gerade nicht bekannt: Audiobookshelf antwortet nicht.',

	'duplicates.reason.same_book': 'Dasselbe Buch',
	'duplicates.reason.other_edition': 'Andere Ausgabe',
	'duplicates.reason.other_language': 'Andere Sprache',
	'duplicates.reason.same_names': 'Gleicher Name',
	'duplicates.reasonHelp.same_book': 'Alle Ordner sind demselben Buch im Katalog zugeordnet.',
	'duplicates.reasonHelp.other_edition':
		'Vermutung: gleicher Titel und Autor, bei Audible aber als eigenes Buch geführt.',
	'duplicates.reasonHelp.other_language':
		'Vermutung: dasselbe Werk auf Deutsch und Englisch. Wenn du beide Sprachen willst, kreuze aus jeder eine Fassung an.',
	'duplicates.reasonHelp.same_names':
		'Vermutung: Mindestens ein Ordner ist keinem Buch zugeordnet, heißt aber wie ein anderer.',
	'duplicates.guess': 'vermutet',

	'duplicates.choose': 'Welche Ordner bleiben?',
	'duplicates.keepThis': 'Diesen Ordner behalten: {path}',
	'duplicates.fact.files': 'Dateien: {count}',
	'duplicates.fact.bitrate': '{kbps} kbit/s',
	'duplicates.fact.narrators': 'Gelesen von {names}',
	'duplicates.fact.volume': '{series}, Band {position}',
	'duplicates.fact.managed': 'von AudioARR importiert',
	'duplicates.fact.unlinked': 'keinem Buch zugeordnet',
	'duplicates.fact.added': 'In der Bibliothek seit {when}',
	'duplicates.listened': 'In Audiobookshelf gehört, Konten: {count} ({time})',
	'duplicates.notListened': 'In Audiobookshelf von niemandem gehört',
	'duplicates.suggested': 'Vorschlag',
	'duplicates.suggested.listened': 'Vorschlag: der einzige Ordner, den jemand gehört hat',
	'duplicates.suggested.quality': 'Vorschlag: die bessere Fassung nach deinem Qualitätsprofil',
	'duplicates.blocked': 'Kann gerade nicht in den Papierkorb: {reason}',

	'duplicates.resolve': 'Auswahl behalten, Rest in den Papierkorb',
	'duplicates.keepAll': 'Alle behalten',
	'duplicates.keepAllHelp':
		'Kein Duplikat, oder du willst beide. Die Gruppe wird nicht mehr gezeigt.',
	'duplicates.showAgain': 'Wieder als doppelt zeigen',
	'duplicates.keptAll': 'Alle Ordner bleiben. Die Gruppe steht jetzt unter „Behalten“.',
	'duplicates.keptChosen':
		'Die angekreuzten Ordner bleiben nebeneinander und gelten nicht mehr als doppelt.',
	'duplicates.shownAgain': 'Die Gruppe steht wieder unter „Offen“.',

	'duplicates.confirm.title': 'In den Papierkorb legen?',
	'duplicates.confirm.keep': 'Bleibt',
	'duplicates.confirm.trash': 'Kommt in den Papierkorb',
	'duplicates.confirm.note':
		'Der Ordner wird nur nach „{folder}“ in der Bibliothek umbenannt. Laufende Downloads seeden weiter, und du kannst ihn zurückholen, bis der Papierkorb geleert wird.',
	'duplicates.confirm.abs':
		'Audiobookshelf zeigt den Eintrag danach als fehlend und behält ihn mit dem Hörfortschritt, bis du ihn dort entfernst.',
	'duplicates.confirm.listened':
		'Achtung: Ein Ordner, der in den Papierkorb kommt, wurde gehört. Der Hörfortschritt hängt in Audiobookshelf am Ordner und geht nicht auf einen anderen über.',
	'duplicates.confirm.yes': 'Ja, in den Papierkorb',
	'duplicates.confirm.cancel': 'Abbrechen',

	'duplicates.done': 'Im Papierkorb: {path}',
	'duplicates.undo': 'Rückgängig',
	'duplicates.undone': 'Zurückgeholt: {path}',
	'duplicates.failed': 'Nicht verschoben: {path}. {error}',

	'duplicates.trash.title': 'Papierkorb: doppelte Ordner ({count})',
	'duplicates.trash.help':
		'Diese Ordner liegen in „{folder}“ in der Bibliothek. Nach der unter Einstellungen → Bibliothek gewählten Zeit (Vorgabe 30 Tage) löscht AudioARR sie endgültig.',
	'duplicates.trash.kept': 'Geblieben ist {path}',
	'duplicates.trash.restore': 'Zurückholen',

	'history.event.libraryDuplicateTrashed': 'Doppelten Ordner in den Papierkorb gelegt'
};
