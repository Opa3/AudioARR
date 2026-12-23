/** Texts of the messages for the admins: which channel gets what, their devices. */
export const adminMessagesDe = {
	'adminMessages.title': 'Was wohin geht',
	'adminMessages.text':
		'Worüber jeder Kanal den Admins Bescheid gibt. Ein ausgeschalteter Kanal schickt nichts und behält seine Auswahl.',
	'adminMessages.group': 'Meldung',
	'adminMessages.choose': '{group} über {channel}',
	'adminMessages.off': 'aus',
	'adminMessages.channel.push': 'Push',
	'adminMessages.channel.email': 'E-Mail',
	'adminMessages.channel.matrix': 'Matrix',
	'adminMessages.channel.ntfy': 'ntfy',
	'adminMessages.channel.webhook': 'Webhook',
	'adminMessages.available': 'Hörbuch verfügbar',
	'adminMessages.available.hint': 'Ein Wunsch ist in der Bibliothek angekommen',
	'adminMessages.approval': 'Freigabe',
	'adminMessages.approval.hint': 'Ein Wunsch wartet auf deine Freigabe',
	'adminMessages.attention': 'Eingriff nötig',
	'adminMessages.attention.hint': 'Import oder Download kommt ohne dich nicht weiter',
	'adminMessages.report': 'Problemmeldung',
	'adminMessages.report.hint': 'Jemand meldet ein Problem mit einem Hörbuch',
	'adminMessages.service': 'Dienste',
	'adminMessages.service.hint':
		'Prowlarr, Audiobookshelf oder ein anderer fällt aus oder ist wieder da',
	'adminMessages.error': 'Fehler',
	'adminMessages.error.hint': 'Import, Download oder Aufgabe fehlgeschlagen',
	'adminMessages.activity': 'Alltägliches',
	'adminMessages.activity.hint': 'Neuer Wunsch, gestarteter Download, Suche geht weiter',
	'adminMessages.summary': 'Wochenübersicht',
	'adminMessages.summary.hint': 'Einmal pro Woche, wenn sie unten eingeschaltet ist',

	'adminPush.title': 'Push',
	'adminPush.description':
		'Direkt auf Handys und Browser, ohne einen Dienst dazwischen. Geht an jedes Gerät, das ein Admin angemeldet hat.',
	'adminPush.enabled': 'Nachrichten an die Admins per Push',
	'adminPush.devices': 'Geräte der Admins',
	'adminPush.devices.empty':
		'Noch kein Gerät angemeldet. Öffne diese Seite auf dem Handy und melde es dort an.',
	'adminPush.device': '{login} · {delivered}',
	'adminPush.subscribe': 'Dieses Gerät anmelden',
	'adminPush.unsubscribe': 'Dieses Gerät abmelden',
	'adminPush.own':
		'Ein angemeldetes Gerät bekommt auch deine eigenen Nachrichten. Welche, stellst du unter „Eigene Benachrichtigungen“ ein.',
	'adminPush.removeLabel': '{name} abmelden',
	'adminPush.test': 'Testnachricht an alle Geräte',
	'adminPush.testSent.one': 'Testnachricht an ein Gerät gesendet.',
	'adminPush.testSent.many': 'Testnachricht an {count} Geräte gesendet.',

	'system.job.servicesCheck': 'Dienste auf Ausfälle prüfen',
	'history.event.serviceDown': 'Dienst ausgefallen',
	'history.event.serviceUp': 'Dienst wieder da',
	'history.event.wishNeedsAttention': 'Eingriff nötig'
};
