/** Texts of the Gesamtübersicht (docs/gesamtuebersicht.md), spread into `de.ts`. */
export const dashboardDe = {
	'dashboard.nav': 'Gesamtübersicht',
	'dashboard.title': 'Gesamtübersicht',
	'dashboard.note': 'Was hängt, was lädt und was neu ist: AudioARR und Filmarr in einer Ansicht.',
	'dashboard.error': 'Die Gesamtübersicht ließ sich nicht laden.',

	'dashboard.stuck.title': 'Hängt',
	'dashboard.stuck.text': 'Wartet auf eine Entscheidung oder einen Eingriff, das Älteste zuerst.',
	'dashboard.stuck.none': 'Nichts hängt.',
	'dashboard.loading.title': 'Lädt',
	'dashboard.loading.text': 'Wird geladen, importiert oder umgewandelt, das Weiteste zuerst.',
	'dashboard.loading.none': 'Gerade lädt nichts.',
	'dashboard.recent.title': 'Neu',
	'dashboard.recent.text': 'Neu dazugekommen, das Neueste zuerst. Zeitraum: {span}.',
	'dashboard.recent.none': 'In diesem Zeitraum ist nichts dazugekommen.',
	'dashboard.more': 'Und {count} weitere in der App selbst.',
	'dashboard.opensIn': 'Öffnet {app}',
	'dashboard.progress': '{percent} geladen',

	'dashboard.media.book': 'Buch',
	'dashboard.media.movie': 'Film',
	'dashboard.media.series': 'Serie',

	'dashboard.off.title': 'Die Gesamtübersicht ist aus',
	'dashboard.off.text':
		'Sie zeigt AudioARR und Filmarr in einer Ansicht. Einschalten kannst du sie in den Einstellungen unter Verbindungen.',
	'dashboard.off.open': 'Zu den Einstellungen',

	'dashboard.other.title': '{app} fehlt in dieser Ansicht',
	'dashboard.other.not_set_up':
		'Die Verbindung zu Filmarr ist noch nicht eingerichtet. Bis dahin zeigt die Seite nur AudioARR.',
	'dashboard.other.unreachable':
		'Filmarr antwortet nicht. Die Seite zeigt vorerst nur AudioARR und versucht es in einer Minute wieder.',
	'dashboard.other.refused':
		'Filmarr nimmt den API-Key nicht an. Die Seite zeigt vorerst nur AudioARR.',
	'dashboard.other.outdated':
		'Diese Version von Filmarr kennt die Gesamtübersicht noch nicht. Mit einer neueren Version erscheint Filmarr hier.',
	'dashboard.other.invalid':
		'Filmarr hat etwas geantwortet, das AudioARR nicht versteht. Ist die Adresse die von Filmarr?',
	'dashboard.other.connect': 'Verbindung einrichten',
	'dashboard.other.check': 'Verbindung testen',

	'settings.dashboard.title': 'Gesamtübersicht',
	'settings.dashboard.description':
		'Eine Seite für AudioARR und Filmarr zusammen: was hängt, was lädt und was neu ist. Sie liest Filmarr über die Verbindung oben. In Filmarr gibt es denselben Schalter.',
	'settings.dashboard.enabled': 'Gesamtübersicht anzeigen',
	'settings.dashboard.enabledHelp':
		'Aus: die Seite fehlt in der Navigation. Filmarr kann AudioARRs Teil trotzdem lesen.',
	'settings.dashboard.newDays': 'Neu: Tage',
	'settings.dashboard.newDaysHelp': 'So weit zurück reicht die Spalte „Neu“. 1 bis 60 Tage.',

	'dashboard.kind.approval': 'Freigabe nötig',
	'dashboard.kind.import_blocked': 'Import hängt',
	'dashboard.kind.download_failed': 'Download fehlgeschlagen',
	'dashboard.kind.stalled': 'Download steht',
	'dashboard.kind.not_found': 'Nichts gefunden',
	'dashboard.kind.request_failed': 'Anfrage klemmt',
	'dashboard.kind.not_in_jellyfin': 'Fehlt in Jellyfin',
	'dashboard.kind.subtitles_missing': 'Untertitel fehlen',
	'dashboard.kind.service': 'Dienst',
	'dashboard.kind.attention': 'Eingriff nötig',
	'dashboard.kind.failed': 'Fehlgeschlagen',
	'dashboard.kind.report': 'Gemeldet',
	'dashboard.kind.pending': 'Wartet',
	'dashboard.kind.searching': 'Sucht',
	'dashboard.kind.downloading': 'Lädt',
	'dashboard.kind.importing': 'Wird importiert',
	'dashboard.kind.converting': 'Wird umgewandelt'
} as const;
