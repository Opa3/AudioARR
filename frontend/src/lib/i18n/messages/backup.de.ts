/** Backup and move with one click (UP-23). Own file, so that `de.ts` only gets one line. */
export const backupDe = {
	'system.backups.label.export': 'Für ein Umzugspaket',
	'system.backups.label.uploaded': 'Hochgeladen',
	'system.backups.restoreNow': 'Einspielen und neu starten',
	'system.backups.restoreHintRestart':
		'Der jetzige Stand wird vorher gesichert. AudioARR startet dafür kurz neu.',

	'system.backups.package': 'Umzugspaket',
	'system.backups.package.title': 'Umzugspaket herunterladen',
	'system.backups.package.help':
		'Eine frische Sicherung mit allen Einstellungen, Tokens, Wünschen und dem Verlauf, mit einem Passwort verschlüsselt. AudioARR speichert das Passwort nicht: Ohne es lässt sich das Paket nicht öffnen.',
	'system.backups.package.password': 'Passwort für das Paket',
	'system.backups.package.passwordRepeat': 'Passwort wiederholen',
	'system.backups.package.passwordRules': 'Mindestens {count} Zeichen.',
	'system.backups.package.mismatch': 'Die beiden Passwörter sind verschieden.',
	'system.backups.package.submit': 'Herunterladen',
	'system.backups.package.working': 'Wird gepackt …',
	'system.backups.package.done':
		'{name} ist heruntergeladen. Auf dem neuen Host beim ersten Start „Von einem anderen AudioARR übernehmen“ wählen.',

	'system.backups.upload': 'Hochladen',
	'system.backups.upload.title': 'Sicherung hochladen',
	'system.backups.upload.help':
		'Ein Umzugspaket (.audioarr) oder eine vollständige Sicherung (.tar) aus /config/backups eines anderen AudioARR.',
	'system.backups.upload.file': 'Datei',
	'system.backups.upload.password': 'Passwort des Umzugspakets',
	'system.backups.upload.restore': 'Gleich einspielen und neu starten',
	'system.backups.upload.submit': 'Hochladen',
	'system.backups.upload.working': 'Wird hochgeladen und geprüft …',
	'system.backups.upload.done': 'Hochgeladen als {name}. Einspielen geht in der Liste unten.',
	'system.backups.cancel': 'Abbrechen',

	'system.restart': 'Jetzt neu starten',
	'system.restart.help':
		'Beendet AudioARR und startet es im selben Container neu. Laufende Aufgaben bekommen fünf Sekunden, wer angemeldet ist, bleibt es.',
	'system.restart.confirm': 'Ja, neu starten',
	'system.restart.keep': 'Doch nicht',
	'system.restart.unavailable':
		'So, wie AudioARR hier läuft, kann es sich nicht selbst neu starten.',
	'system.restart.working': 'AudioARR startet neu …',
	'system.restart.timeout':
		'AudioARR ist nach drei Minuten noch nicht wieder da. Bitte das Log des Containers ansehen.',
	'system.backups.pendingRestart': 'Beim nächsten Start wird {name} eingespielt.',

	'system.restored.title': 'Sicherung eingespielt',
	'system.restored.body':
		'{name} ist eingespielt. Der vorige Stand liegt in {safety}. Nach einem Umzug: Adressen von Prowlarr, qBittorrent und Audiobookshelf und die Ordner prüfen. Die Zustandsprüfungen laufen dafür gerade neu.',
	'system.restored.bodyNoSafety':
		'{name} ist eingespielt. Nach einem Umzug: Adressen von Prowlarr, qBittorrent und Audiobookshelf und die Ordner prüfen. Die Zustandsprüfungen laufen dafür gerade neu.',
	'system.restored.failedTitle': 'Wiederherstellung fehlgeschlagen',
	'system.restored.failed':
		'{name} ließ sich nicht einspielen, AudioARR läuft mit dem bisherigen Stand weiter: {error}',
	'system.restored.connections': 'Verbindungen',
	'system.restored.library': 'Bibliothek',
	'system.restored.dismiss': 'Schließen',

	'auth.takeover.switch': 'Von einem anderen AudioARR übernehmen',
	'auth.takeover.back': 'Doch neuen Zugang anlegen',
	'auth.takeover.title': 'Von einem anderen AudioARR übernehmen',
	'auth.takeover.intro':
		'Lade das Umzugspaket vom alten Host hoch. AudioARR übernimmt alle Einstellungen, Zugänge, Wünsche und den Verlauf und startet neu. Danach meldest du dich an wie dort.',
	'auth.takeover.file': 'Umzugspaket oder Sicherung',
	'auth.takeover.password': 'Passwort des Umzugspakets',
	'auth.takeover.submit': 'Übernehmen',
	'auth.takeover.working': 'Wird hochgeladen und eingespielt …',
	'auth.takeover.restarting': 'Übernommen. AudioARR startet neu …',
	'auth.takeover.manualRestart':
		'Übernommen. Starte jetzt den Container neu, danach meldest du dich mit dem Zugang vom alten Host an.'
} as const;
