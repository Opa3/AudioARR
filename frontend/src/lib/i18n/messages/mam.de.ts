/** Texts of the MyAnonamouse protection (UP-21, docs/mam.md), spread into `de.ts`. */
export const mamDe = {
	'settings.tab.mam': 'MyAnonamouse',
	'settings.mam.title': 'Ratio- und Seed-Schutz',
	'settings.mam.description':
		'Jeder Download seedet seine 72 Stunden, automatische Downloads halten Abstand zur Grenze unbefriedigter Torrents. Mit einer eigenen Sitzung liest AudioARR auch Ratio, Bonuspunkte und Wedges.',
	'settings.mam.sessionId': 'Sitzung (mam_id)',
	'settings.mam.sessionIdHelp':
		'Auf MyAnonamouse unter Preferences → Security eine Sitzung für AudioARR anlegen, mit der IP oder dem ASN, über die AudioARR fragt. Ohne Sitzung zählt AudioARR nur seine eigenen Downloads.',
	'settings.mam.proxyUrl': 'Proxy',
	'settings.mam.proxyUrlHelp':
		'HTTP-Proxy für die Anfragen an MyAnonamouse, etwa der von gluetun, damit sie über dasselbe VPN gehen wie Prowlarr. Leer: direkt.',
	'settings.mam.keepSeeding': 'Angehaltene Downloads wieder starten',
	'settings.mam.keepSeedingHelp':
		'Startet einen Torrent wieder, der vor seiner Mindest-Seedzeit angehalten wurde (höchstens dreimal in sechs Stunden).',
	'settings.mam.seedWindowDays': 'Frist für die Seedzeit (Tage)',
	'settings.mam.seedWindowDaysHelp':
		'MyAnonamouse verlangt die 72 Stunden innerhalb von 30 Tagen nach dem Download.',
	'settings.mam.unsatisfiedLimit': 'Grenze unbefriedigter Torrents',
	'settings.mam.unsatisfiedLimitHelp':
		'Nur ohne Sitzung, sonst nennt das Konto die Grenze: User 50, Power User 100, VIP 150.',
	'settings.mam.unsatisfiedReserve': 'Reserve unter der Grenze',
	'settings.mam.unsatisfiedReserveHelp':
		'Automatische Downloads warten so viele Torrents vor der Grenze. Platz für Downloads von Hand und aus anderen Programmen.',
	'settings.mam.minRatio': 'Mindest-Ratio',
	'settings.mam.minRatioHelp':
		'Darunter lädt AudioARR von selbst nur Freeleech oder mit Wedge. Braucht die Sitzung. Leer: keine Prüfung.',
	'settings.mam.wedgeWhenRatioLow': 'Bei niedriger Ratio Wedge einsetzen',
	'settings.mam.wedgeWhenRatioLowHelp':
		'Unter der Mindest-Ratio wird ein Torrent ohne Freeleech mit einem Freeleech-Wedge geladen.',
	'settings.mam.wedgeMinSizeMb': 'Wedge ab Größe (MB)',
	'settings.mam.wedgeMinSizeMbHelp':
		'Torrents ab dieser Größe ohne Freeleech lädt AudioARR mit Wedge. Leer: nicht nach Größe.',
	'settings.mam.wedgeReserve': 'Wedges behalten',
	'settings.mam.wedgeReserveHelp':
		'So viele Wedges setzt AudioARR nie ein. AudioARR kauft keine Wedges, das geht nur im Bonus-Shop.',

	'mam.status.title': 'Konto bei MyAnonamouse',
	'mam.status.noSession':
		'Ohne eigene Sitzung. AudioARR zählt seine eigenen Downloads gegen die Grenze aus den Einstellungen.',
	'mam.status.notRead': 'Das Konto wurde noch nicht gelesen.',
	'mam.status.checked': 'Stand: {when}',
	'mam.status.refresh': 'Jetzt lesen',
	'mam.status.refreshing': 'Liest …',
	'mam.status.user': 'Benutzer',
	'mam.status.class': 'Klasse',
	'mam.status.ratio': 'Ratio',
	'mam.status.ratioInfinite': 'unendlich',
	'mam.status.ratioLow': 'unter {minimum}: nur Freeleech oder mit Wedge',
	'mam.status.bonus': 'Bonuspunkte',
	'mam.status.bonusOf': '{points} von höchstens {cap}',
	'mam.status.wedges': 'Freeleech-Wedges',
	'mam.status.unsatisfied': 'Unbefriedigte Torrents',
	'mam.status.unsatisfiedOf': '{count} von {limit}',
	'mam.status.ownDownloads': 'eigene Downloads',
	'mam.status.paused': 'Automatische Downloads warten',
	'mam.status.hitAndRuns': 'Hit & Runs',
	'mam.status.vipUntil': 'VIP bis',
	'mam.risk.title': 'Hit & Run droht',
	'mam.risk.none': 'Kein Download in Gefahr.',
	'mam.risk.deadline': 'Frist bis {when}',

	'history.event.downloadSeedSatisfied': 'Mindest-Seedzeit erreicht',
	'history.event.downloadSeedRisk': 'Hit & Run droht',
	'history.event.downloadSeedSafe': 'Hit & Run abgewendet',
	'history.event.downloadResumed': 'Seeden fortgesetzt',
	'history.event.seedingOffline': 'Seedzeit steht still',
	'history.event.mamUnsatisfiedLimit': 'Zu viele unbefriedigte Torrents',
	'history.event.mamRatioLow': 'Ratio zu niedrig',
	'history.event.mamBonusCap': 'Bonuspunkte fast am Limit',
	'history.event.mamHitAndRun': 'Hit & Run bei MyAnonamouse',
	'history.event.mamSessionInvalid': 'MyAnonamouse-Sitzung ungültig',
	'download.seedDeadline': 'Seedzeit bis {when}',
	'download.seedSatisfied': 'Mindest-Seedzeit erreicht',
	'download.wedge': 'Freeleech-Wedge',
	'system.check.myanonamouse': 'MyAnonamouse',
	'system.job.mamRefresh': 'MyAnonamouse-Konto lesen'
};
