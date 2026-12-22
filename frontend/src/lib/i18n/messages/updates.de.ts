/** Texts of the hint for new versions (docs/updates.md), spread into `de.ts`. */
export const updatesDe = {
	'updates.title': 'Updates',
	'updates.text': 'Ob es eine neuere Version von AudioARR gibt, mit dem, was neu ist.',
	'updates.settings': 'Einstellungen',
	'updates.check': 'Jetzt prüfen',
	'updates.checking': 'Wird geprüft …',
	'updates.failed': 'Die Updates ließen sich nicht abfragen.',
	'updates.badge': '{version} ist da',
	'updates.nav': 'Update {version}',
	'updates.nav.title': 'AudioARR {version} ist da. Zeigt, was neu ist.',

	'updates.off.title': 'Der Update-Hinweis ist aus',
	'updates.off.text':
		'AudioARR fragt dann GitHub nicht. Einschalten kannst du ihn in den Einstellungen unter Verbindungen.',

	'updates.status.needs_token':
		'GitHub zeigt das Repository nicht. Ist es privat, braucht AudioARR ein Token, das es lesen darf.',
	'updates.status.token_rejected':
		'GitHub hat das Token abgelehnt. Es ist falsch, abgelaufen oder darf dieses Repository nicht lesen.',
	'updates.status.rate_limited':
		'GitHub nimmt gerade keine Anfragen an (Limit erreicht). Später noch einmal prüfen oder ein Token eintragen.',
	'updates.status.unreachable': 'GitHub ist von AudioARR aus nicht erreichbar.',
	'updates.status.invalid': 'GitHub hat unerwartet geantwortet.',

	'updates.upToDate': 'AudioARR ist auf dem neuesten Stand ({version}).',
	'updates.checked': 'Geprüft {when}',
	'updates.unknownVersion':
		'Die laufende Version ({version}) ist keine Release-Version, deshalb wird nichts verglichen. Neueste Version auf GitHub: {latest}.',

	'updates.available': 'AudioARR {version} ist da',
	'updates.installed': 'Installiert ist {version}',
	'updates.published': 'veröffentlicht {when}',

	'updates.how.title': 'So aktualisierst du',
	'updates.how.compose': 'Im Compose-Eintrag von {service} diese Zeile eintragen:',
	'updates.how.composeLabel': 'Zeile für den Compose-Eintrag',
	'updates.how.start': 'Dann neu starten (YAMS):',
	'updates.how.startLabel': 'Befehl zum Starten',
	'updates.how.docker': 'Ohne YAMS: {command}',
	'updates.how.note':
		'Beim Start legt AudioARR vor jeder Datenbankänderung eine Kopie an. Was sich geändert hat, steht unten.',
	'updates.changes': 'Was neu ist',
	'updates.noNotes': 'Zu dieser Version gibt es keine Beschreibung.',
	'updates.openRelease': 'Auf GitHub ansehen',

	'updates.copy': 'Kopieren',
	'updates.copied': 'Kopiert',
	'updates.copySelected': 'Markiert, mit Strg+C kopieren',

	'settings.updates.title': 'Update-Hinweis',
	'settings.updates.description':
		'AudioARR fragt GitHub, ob es eine neuere Version gibt, und zeigt sie oben in der Leiste und auf der Systemseite, mit dem, was neu ist, und der Zeile für den Compose-Eintrag. Installiert wird nichts.',
	'settings.updates.enabled': 'Auf neue Versionen hinweisen',
	'settings.updates.enabledHelp':
		'Aus: AudioARR fragt GitHub nicht. An: höchstens alle sechs Stunden, „Jetzt prüfen“ auf der Systemseite fragt sofort.',
	'settings.updates.token': 'GitHub-Token (optional)',
	'settings.updates.tokenHelp':
		'Für ein öffentliches Repository nicht nötig. Nur wenn es privat ist: auf GitHub unter Settings → Developer settings → Fine-grained tokens eins nur für dieses Repository anlegen, mit dem Recht „Contents: Read-only“. Es geht nur an api.github.com.'
} as const;
