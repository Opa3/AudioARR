/** Texts of "Einstellungen von Filmarr übernehmen" (docs/einstellungen-teilen.md), spread into `de.ts`. */
export const takeoverDe = {
	'takeover.title': 'Einstellungen von Filmarr übernehmen',
	'takeover.description':
		'Was beide Apps brauchen, trägst du nur einmal ein: KI-Zugang, Benachrichtigungswege und Download-Dienste. Schlüssel und Passwörter siehst du hier nicht, sie werden nur übertragen. Schalter, Limits, Kategorien und Ordner bleiben, wie sie sind.',
	'takeover.failed': 'Die Einstellungen von Filmarr ließen sich nicht abfragen.',
	'takeover.again': 'Nochmal fragen',

	'takeover.group.ai': 'KI',
	'takeover.group.ai.text':
		'Anbieter, Schlüssel, Modelle und Ersatz-Anbieter. Die Limits bleiben pro App.',
	'takeover.group.channels': 'Benachrichtigungen',
	'takeover.group.channels.text':
		'Adressen und Zugänge von ntfy, Matrix, E-Mail und Webhook. Ob ein Weg an ist und was er meldet, bleibt hier.',
	'takeover.group.downloads': 'Download-Dienste',
	'takeover.group.downloads.text':
		'Adresse und Zugang von Prowlarr, SABnzbd und qBittorrent. Kategorie, Ordner und Pfade bleiben hier.',

	'takeover.section.ai': 'KI',
	'takeover.section.email': 'E-Mail',
	'takeover.section.ntfy': 'ntfy',
	'takeover.section.matrix': 'Matrix',
	'takeover.section.webhook': 'Webhook',
	'takeover.section.prowlarr': 'Prowlarr',
	'takeover.section.sabnzbd': 'SABnzbd',
	'takeover.section.qbittorrent': 'qBittorrent',

	'takeover.status.new': 'neu',
	'takeover.status.same': 'gleich',
	'takeover.status.different': 'anders',
	'takeover.here': 'hier',

	'takeover.nothing': 'In Filmarr ist dafür nichts eingetragen.',
	'takeover.summary': '{fresh} neu, {different} anders',
	'takeover.overwrite': 'Auch die {count} anderen Werte überschreiben, die hier schon stehen',
	'takeover.apply': 'Übernehmen',
	'takeover.working': 'Übernehme …',
	'takeover.done': '{count} Felder übernommen.',
	'takeover.error': '{section} wurde nicht übernommen: {reason}',

	'takeover.state.not_set_up':
		'Die Verbindung zu Filmarr ist noch nicht eingerichtet. Trag oben Adresse und API-Key ein.',
	'takeover.state.unreachable': 'Filmarr antwortet nicht. Läuft es, stimmt die Adresse?',
	'takeover.state.refused': 'Filmarr nimmt den API-Key nicht an.',
	'takeover.state.outdated':
		'Diese Version von Filmarr kann das noch nicht. Mit einer neueren Version geht es.',
	'takeover.state.invalid':
		'Filmarr hat etwas geantwortet, das AudioARR nicht versteht. Ist die Adresse die von Filmarr?',
	'takeover.state.off':
		'Filmarr gibt seine Einstellungen nicht heraus. In Filmarr unter Einstellungen → Verbindungen im Kasten „AudioARR“ „Einstellungen an AudioARR weitergeben“ einschalten.',

	'settings.filmarr.share': 'Einstellungen an Filmarr weitergeben',
	'settings.filmarr.shareHelp':
		'Erlaubt Filmarr, KI-Zugang, Benachrichtigungswege und Download-Dienste von hier zu holen, damit du sie nur einmal einträgst. Die Werte verlassen AudioARR im Klartext, aber nur an Filmarr mit seinem API-Key. Aus: nichts wird herausgegeben.',

	'settings.filmarr.films': 'Gesehene Filme und Serien in die Vorschläge einbeziehen',
	'settings.filmarr.filmsHelp':
		'Die Reihe „Für dich von der KI“ berücksichtigt auch, welche Filme und Serien die Person in Filmarr (Jellyfin) gesehen hat. Dafür muss die Person in Filmarr unter Personen ihren Login haben. Die Titel gehen an die KI, ohne Namen. Aus: nur Gehörtes und Angefragtes zählt.'
} as const;
