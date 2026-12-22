/** Going through the proposals of the library check card by card. Own file, so that `de.ts`
 * only gets one line. Counts are worded so that they need no plural. */
export const swipeDe = {
	'swipe.title': 'Swipen',
	'swipe.link': 'Swipen: Karte für Karte entscheiden',
	'swipe.linkHelp':
		'Ein Buch pro Karte, von der KI vorgeprüft: rechts genehmigen, links so lassen.',
	'swipe.help':
		'Ein Buch pro Karte. Nach rechts genehmigt den Umzug, nach links bleibt das Buch, wo es ist. Verschoben wird erst mit „Jetzt verschieben“: nur per Umbenennen, und jeder Lauf lässt sich rückgängig machen.',
	'swipe.helpShort':
		'Rechts: Umzug genehmigen. Links: so lassen. Verschoben wird erst mit „Jetzt verschieben“, nur per Umbenennen und mit Rückgängig.',
	'swipe.back': 'Bibliothek prüfen',
	'swipe.left': 'Noch offen: {count}',
	'swipe.keys': 'Tasten: → genehmigen · ← so lassen · S später · ⌫ zurück',

	'swipe.ai.progress': 'KI: {ready} von {total} geprüft',
	'swipe.ai.limit': 'Die KI prüft gerade nicht weiter. {reason}',
	'swipe.ai.waiting': 'Die KI sieht sich die nächsten Bücher an …',
	'swipe.ai.waitingHelp':
		'Karten erscheinen, sobald die KI sie geprüft hat. Das läuft im Hintergrund weiter, auch wenn du die Seite schließt.',
	'swipe.ai.showUnchecked': 'Ungeprüfte trotzdem zeigen',
	'swipe.ai.hideUnchecked': 'Nur von der KI geprüfte zeigen',
	'swipe.ai.none': 'Von der KI noch nicht geprüft',
	'swipe.ai.running': 'Die KI prüft diesen Ordner gerade …',
	'swipe.ai.failed': 'KI-Prüfung fehlgeschlagen: {error}',
	'swipe.ai.ask': 'Jetzt mit KI prüfen',
	'swipe.ai.retry': 'Erneut prüfen',
	'swipe.ai.details': 'KI-Prüfung im Einzelnen',
	'swipe.ai.suggests': 'Die KI hält es für: {title}',
	'swipe.ai.relink': 'Neu verknüpfen',
	'swipe.ai.relinking': 'Wird verknüpft …',
	'swipe.ai.relinkHelp':
		'Das Ziel stammt nicht von diesem Buch. Erst neu verknüpfen, dann kommt die Karte mit dem richtigen Ziel wieder.',
	'swipe.ai.relinked':
		'Neu verknüpft. Die Karte kommt mit dem neuen Ziel wieder, sobald sie geprüft ist.',
	'swipe.ai.chip.none': 'KI: ungeprüft',
	'swipe.ai.chip.running': 'KI prüft …',
	'swipe.ai.chip.failed': 'KI: fehlgeschlagen',

	'swipe.card.now': 'Jetzt',
	'swipe.card.target': 'Ziel',
	'swipe.card.why': 'Warum',
	'swipe.card.dryRun': 'Probelauf',
	'swipe.card.movable': 'Kann verschoben werden',
	'swipe.card.files': '{count} Dateien',
	'swipe.card.blocked': 'Kann gerade nicht verschoben werden',
	'swipe.card.creates': 'Neue Ordner: {folders}',
	'swipe.card.audible': 'Audible',
	'swipe.card.audibleSearch': 'Bei Audible suchen',
	'swipe.card.unknownTitle': 'Unbekanntes Buch',
	'swipe.card.volume': 'Band {position}',

	'swipe.approve': 'Genehmigen',
	'swipe.keep': 'So lassen',
	'swipe.later': 'Später',
	'swipe.undo': 'Zurück',
	'swipe.secondLook':
		'Die KI hält die Zuordnung für falsch. Besser erst neu verknüpfen. Noch einmal nach rechts, wenn das Ziel trotzdem stimmt.',
	'swipe.refused': 'Das Buch kann gerade nicht verschoben werden, die Karte sagt warum.',

	'swipe.pile': 'Genehmigt: {count}',
	'swipe.pile.show': 'Genehmigte ansehen',
	'swipe.pile.takeBack': 'Zurücknehmen',
	'swipe.move': 'Jetzt verschieben ({count})',
	'swipe.moving': 'Wird gestartet …',
	'swipe.moved': 'Lauf gestartet, Bücher darin: {count}.',
	'swipe.movedNone': 'Keins der genehmigten Bücher konnte verschoben werden.',
	'swipe.movedRefused': 'Nicht verschoben und wieder im Stapel:',

	'swipe.done.title': 'Alles entschieden',
	'swipe.done.approved': 'Zum Abschluss die genehmigten Bücher verschieben.',
	'swipe.done.empty':
		'Keine Karten: Alle Bücher liegen, wie sie sollen, oder sind schon entschieden.',
	'swipe.aside': 'Für später zurückgestellt: {count}',
	'swipe.aside.show': 'Zurückgestellte jetzt ansehen',
	'swipe.list': 'Zur Liste'
};
