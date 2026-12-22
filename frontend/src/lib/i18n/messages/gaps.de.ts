/** Gaps in the series of the library: the page in the request app and the view of the admin
 * library (docs/bibliothek.md). The request app says "anfragen", the admin area "wünschen". */
export const gapsDe = {
	'app.nav.gaps': 'Lücken',
	'gaps.title': 'Lücken in Serien',
	'gaps.description':
		'Serien aus der Bibliothek, von denen Bände fehlen. Was am wenigsten braucht, steht oben.',
	'gaps.help':
		'Serien, von denen mindestens ein Band in der Bibliothek liegt und andere fehlen. Was am wenigsten braucht, steht oben.',
	'gaps.empty':
		'Keine Lücken: Von jeder Serie in der Bibliothek ist alles da, was Audible als Band führt.',
	'gaps.summary':
		'Serien mit fehlenden Bänden: {series} · fehlende Bände: {missing} · davon Lücken: {holes}',
	'gaps.owned': '{owned} von {total} Bänden',
	'gaps.requestAll': 'Fehlende anfragen ({count})',
	'gaps.wishAll': 'Fehlende wünschen ({count})',
	'gaps.onlyHoles': 'Nur die Lücken ({count})',
	'gaps.strip': 'Bände der Serie',
	'gaps.volumeNumber': 'Band {position}',
	'gaps.noNumber': 'Ohne Nummer',
	'gaps.state.owned': 'vorhanden',
	'gaps.state.inOmnibus': 'im Sammelband vorhanden',
	'gaps.state.requested': 'angefragt',
	'gaps.state.wished': 'gewünscht',
	'gaps.state.hole': 'Lücke',
	'gaps.state.later': 'fehlt',
	'gaps.state.announced': 'angekündigt',
	'gaps.legend.later': 'weitere Bände',
	'gaps.holesAt': 'Lücke bei Band',
	'gaps.laterAt': 'Weiter mit Band',
	'gaps.releaseOn': 'Erscheint am {date}',
	'gaps.releaseOpen': 'Angekündigt, noch ohne Termin',
	'gaps.showAll': 'Alle {count} zeigen',
	'gaps.showLess': 'Weniger zeigen',
	'gaps.requestedTitle': 'Schon angefragt',
	'gaps.wishedTitle': 'Schon gewünscht',
	'gaps.seriesWished': 'Serie gewünscht',
	'gaps.unknown': 'Ohne Ausgabe bei Audible: Band {positions}',
	'gaps.unchecked':
		'Nur Bände, die AudioARR schon kennt. Audible wurde noch nicht nach allen Bänden gefragt.',
	'gaps.uncheckedSeries':
		'Serien, deren Bände noch nicht von Audible geholt wurden: {count}. Ihre Lücken erscheinen nach einem der nächsten Abgleiche der Bibliothek.'
} as const;
