/** Texts of "Qualität nachrüsten" (docs/wuensche.md), spread into `de.ts`. */
export const upgradesDe = {
	'quality.link': 'Qualität nachrüsten',
	'quality.title': 'Qualität nachrüsten',
	'quality.help':
		'Bücher, die unter der Grenze ihres Qualitätsprofils liegen: gekürzt, im schwächeren Format oder mit zu niedriger Bitrate. Ein besseres Release ersetzt die alte Fassung im selben Ordner, damit Audiobookshelf Hörfortschritt und Lesezeichen behält. Die alte Fassung kommt nach .audioarr-recycle in der Bibliothek.',
	'quality.automaticOn':
		'Die Automatik schlägt bis zu {perDay} Bücher am Tag bei den Indexern nach. In den letzten 24 Stunden: {today}.',
	'quality.automaticOff':
		'Die Automatik ist aus. Ersetzt wird nur, was du hier oder am Buch anstößt.',
	'quality.onlyFree':
		'Von selbst lädt AudioARR nur, was kein Ratio kostet (Freeleech oder Usenet).',
	'quality.settings': 'Einstellungen',
	'quality.scan': 'Jetzt prüfen',
	'quality.scanHelp':
		'Schlägt sofort so viele Bücher nach, wie das Tageslimit noch erlaubt, auch wenn die Automatik aus ist.',
	'quality.scanStarted': 'Die Prüfung läuft. Die Liste zeigt das Ergebnis, sobald sie fertig ist.',
	'quality.search': 'Titel, Autor oder Serie',
	'quality.stateFilter': 'Stand',
	'quality.stateAll': 'Alle',
	'quality.state.waiting': 'Wartet auf Prüfung',
	'quality.state.running': 'Wird ersetzt',
	'quality.state.checked': 'Nichts Besseres',
	'quality.state.blocked': 'Nur von Hand',
	'quality.state.skipped': 'Ausgenommen',
	'quality.reasonFilter': 'Grund',
	'quality.reasonAll': 'Alle Gründe',
	'quality.reason.abridged': 'Gekürzt',
	'quality.reason.format': 'Format',
	'quality.reason.bitrate': 'Bitrate',
	'quality.count': 'Bücher unter der Grenze: {count}',
	'quality.empty': 'Kein Buch liegt unter der Grenze seines Profils.',
	'quality.emptyFilter': 'Zu dieser Auswahl passt kein Buch.',
	'quality.has': 'Vorhanden',
	'quality.wants': 'Gut genug ab',
	'quality.formatUnknown': 'Format unbekannt',
	'quality.kbps': '{kbps} kbit/s',
	'quality.fromKbps': 'ab {kbps} kbit/s',
	'quality.abridged': 'gekürzt',
	'quality.unabridged': 'ungekürzt',
	'quality.orBetter': '{format} oder besser',
	'quality.profile': 'Profil „{name}“',
	'quality.checkedNothing': 'Geprüft {when}: nichts Besseres, {hits} Releases zu diesem Buch.',
	'quality.checkedWished': 'Geprüft {when}: ein besseres Release gefunden.',
	'quality.obstacle.format_unknown':
		'Das Format ist unbekannt oder steht nicht im Profil. Die Automatik lässt das Buch in Ruhe.',
	'quality.obstacle.no_unabridged':
		'Der Katalog kennt keine ungekürzte Fassung. Die Automatik lässt das Buch in Ruhe.',
	'quality.skip': 'Ausnehmen',
	'quality.skipHelp': 'Die Automatik lässt dieses Buch, wie es ist.',
	'quality.unskip': 'Wieder aufnehmen',
	'quality.toWish': 'Zum Wunsch',
	'settings.upgrades.title': 'Qualität nachrüsten',
	'settings.upgrades.description':
		'AudioARR sieht die ganze Bibliothek durch und ersetzt Bücher, die unter der Grenze ihres Qualitätsprofils liegen, sobald es ein besseres Release gibt. Wo die Grenze liegt, steht im Qualitätsprofil. Was gefunden wurde, zeigt Bibliothek → Qualität nachrüsten.',
	'settings.upgrades.automatic': 'Bibliothek automatisch nachrüsten',
	'settings.upgrades.automaticHelp':
		'Aus: nur Bücher, die mit einem Profil importiert wurden, das Upgrades erlaubt, und was du von Hand anstößt.',
	'settings.upgrades.booksPerDay': 'Bücher pro Tag',
	'settings.upgrades.booksPerDayHelp':
		'So viele Bücher schlägt die Automatik pro Tag bei den Indexern nach, über den Tag verteilt. Jedes kostet eine Suche beim Tracker.',
	'settings.upgrades.recheckDays': 'Erneut prüfen nach (Tagen)',
	'settings.upgrades.recheckDaysHelp':
		'Ein Buch, für das es nichts Besseres gab, wird nach dieser Zeit wieder nachgeschlagen.',
	'settings.upgrades.onlyFree': 'Nur laden, was kein Ratio kostet',
	'settings.upgrades.onlyFreeHelp':
		'Upgrades, die AudioARR von selbst anstößt, laden nur Freeleech-Torrents und Usenet: Ein Buch, das schon da ist, ist kein Grund, Ratio auszugeben. Was du von Hand anstößt, ist nicht eingeschränkt.',
	'profiles.upgradeUntil': 'Nachrüsten bis',
	'profiles.upgradeUntilHelp':
		'Ein Buch, das dieses Format und diese Bitrate erreicht, gilt als gut genug und wird nicht mehr ersetzt.',
	'profiles.upgradeUntilFormat': 'Format',
	'profiles.upgradeUntilFirst': 'Nur {format} (das beste Format)',
	'profiles.upgradeUntilBitrate': 'Bitrate (kbit/s)',
	'profiles.upgradeUntilBitrateDefault': 'Wie Mindest-Bitrate',
	'system.job.upgradesScan': 'Bibliothek nach besseren Releases durchsehen'
};
