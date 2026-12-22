/** The system page: status, services, what the services report, how AudioARR itself is doing. */
export const systemPageDe = {
	'system.services': 'Dienste',
	'system.services.help': 'Stand der Verbindungen, höchstens 30 Sekunden alt.',
	'system.services.manage': 'Verbindungen verwalten',
	'system.services.checked': 'Geprüft {when}',
	'system.services.setUp': 'Einrichten',

	'system.health.help':
		'Wie es AudioARR selbst geht: Datenbank, Platz, Aufgaben, Importe, Downloads und Sicherungen.',

	'system.reports': 'Meldungen der Dienste',
	'system.reports.help':
		'Was Prowlarr, SABnzbd und qBittorrent selbst melden, in ihren Worten. AudioARR fragt höchstens alle zehn Minuten nach.',
	'system.reports.readAt': 'Gelesen',
	'system.reports.none':
		'Prowlarr, SABnzbd und qBittorrent melden sich hier, sobald sie verbunden sind.',
	'system.reports.connect': 'Verbindungen einrichten',
	'system.reports.open': 'In {service} ansehen',
	'system.reports.notAsked': 'Nicht erreicht: {reason}',
	'system.reports.quiet': 'Keine Meldungen: {services}',
	'system.reports.more': 'Mehr dazu',
	'system.reports.level.notice': 'Hinweis',
	'system.reports.level.warning': 'Warnung',
	'system.reports.level.error': 'Fehler'
} as const;
