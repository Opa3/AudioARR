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

	'updates.install.button': 'Jetzt aktualisieren',
	'updates.install.again': 'Noch einmal versuchen',
	'updates.install.explain':
		'arr lädt die neue Version, sichert die Einstellungen und startet AudioARR neu. Das dauert meist ein paar Minuten, und AudioARR ist kurz nicht erreichbar. Läuft die neue Version nicht, kommt die alte mit den Einstellungen von vorher zurück.',
	'updates.install.confirm': 'Auf {version} aktualisieren',
	'updates.install.keep': 'Doch nicht',
	'updates.install.byHand': 'Oder auf dem Server: {command}',
	'updates.install.working': 'AudioARR wird auf {version} aktualisiert',
	'updates.install.goingBack':
		'Die neue Version läuft nicht. arr stellt {old} und die Einstellungen von vorher wieder her.',
	'updates.install.step.check': 'Version prüfen',
	'updates.install.step.pull': 'Neue Version laden',
	'updates.install.step.backup': 'Anhalten und Einstellungen sichern',
	'updates.install.step.start': 'Neue Version starten',
	'updates.install.step.verify': 'Warten, bis sie läuft',
	'updates.install.stay': 'Du kannst die Seite schließen, das Update läuft auf dem Server weiter.',
	'updates.install.away':
		'AudioARR ist gerade nicht erreichbar, das gehört dazu. Die Seite lädt neu, sobald es wieder da ist.',
	'updates.install.slowStart':
		'arr hat sich noch nicht gemeldet. Auf dem Server zeigt „sudo arr updater“, ob es zuhört.',
	'updates.install.slowReturn':
		'Das dauert ungewöhnlich lange. Auf dem Server zeigt „sudo arr updater“, wie weit es ist.',
	'updates.install.withdraw': 'Auftrag zurückziehen',
	'updates.install.done': 'Von {old} auf {version} aktualisiert, {when}',
	'updates.install.failed': 'Das Update auf {version} ging nicht. Geändert wurde nichts.',
	'updates.install.rolled_back':
		'Das Update auf {version} ging nicht. {old} läuft wieder, mit den Einstellungen von vorher.',
	'updates.install.broken':
		'Das Update auf {version} ging nicht, und {old} kam nicht sauber zurück.',
	'updates.install.brokenHelp': 'Bitte auf dem Server nachsehen: sudo arr logs {service}',
	'updates.install.detail': 'Meldung anzeigen',
	'updates.install.reason.bad_request': 'arr konnte den Auftrag nicht lesen.',
	'updates.install.reason.not_installed': 'arr hat AudioARR auf diesem Server nicht installiert.',
	'updates.install.reason.github_unreachable': 'GitHub war vom Server aus nicht erreichbar.',
	'updates.install.reason.unknown_version': 'GitHub kennt diese Version nicht.',
	'updates.install.reason.not_newer': 'Diese Version ist nicht neuer als die installierte.',
	'updates.install.reason.custom_image':
		'Das Image ist in compose.custom.yaml oder .env fest eingetragen, deshalb stellt arr es nicht um.',
	'updates.install.reason.image_missing':
		'Das Image dieser Version gibt es noch nicht. Direkt nach einem Release dauert das eine Weile, versuch es später noch einmal.',
	'updates.install.reason.pull_failed': 'Das Image ließ sich nicht laden.',
	'updates.install.reason.no_space': 'Auf dem Server ist zu wenig Platz für die Sicherung frei.',
	'updates.install.reason.nas_missing':
		'Der Medienordner auf dem NAS ist auf dem Server nicht eingebunden.',
	'updates.install.reason.backup_failed': 'Die Einstellungen ließen sich nicht sichern.',
	'updates.install.reason.crashed': 'Die neue Version stürzte beim Start ab.',
	'updates.install.reason.not_healthy': 'Die neue Version antwortete nicht rechtzeitig.',
	'updates.install.reason.start_failed': 'Docker konnte die neue Version nicht starten.',
	'updates.install.reason.interrupted': 'Das Update wurde mittendrin unterbrochen.',
	'updates.install.reason.other': 'Den Grund zeigt auf dem Server „sudo arr updater“.',

	'updates.copy': 'Kopieren',
	'updates.copied': 'Kopiert',
	'updates.copySelected': 'Markiert, mit Strg+C kopieren',

	'settings.updates.title': 'Update-Hinweis',
	'settings.updates.description':
		'AudioARR fragt GitHub, ob es eine neuere Version gibt, und zeigt sie oben in der Leiste und auf der Systemseite, mit dem, was neu ist, und der Zeile für den Compose-Eintrag. Von selbst installiert wird nichts.',
	'settings.updates.enabled': 'Auf neue Versionen hinweisen',
	'settings.updates.enabledHelp':
		'Aus: AudioARR fragt GitHub nicht. An: höchstens alle sechs Stunden, „Jetzt prüfen“ auf der Systemseite fragt sofort.',
	'settings.updates.token': 'GitHub-Token (optional)',
	'settings.updates.tokenHelp':
		'Für ein öffentliches Repository nicht nötig. Nur wenn es privat ist: auf GitHub unter Settings → Developer settings → Fine-grained tokens eins nur für dieses Repository anlegen, mit dem Recht „Contents: Read-only“. Es geht nur an api.github.com.'
} as const;
