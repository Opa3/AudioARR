/** Texts of the connection to a chat agent (docs/hermes.md), spread into `de.ts`. */
export const hermesDe = {
	'settings.tab.hermes': 'Hermes',
	'settings.hermes.title': 'Chat-Agent (Hermes)',
	'settings.hermes.description':
		'Ein Chat-Agent wie Hermes Agent sucht und wünscht Hörbücher für dich, etwa aus Matrix heraus: „Hol mir Buch X“. AudioARR meldet ihm zurück, was aus der Anfrage wird.',
	'settings.hermes.enabled': 'Werkzeuge für den Agenten bereitstellen',
	'settings.hermes.enabledHelp':
		'Der Agent darf suchen, Hörbücher anfragen, den Stand ansehen und eigene Anfragen abbrechen. Ausgeschaltet gibt es die Adresse nicht.',
	'settings.hermes.user': 'Anfragen laufen unter',
	'settings.hermes.userHelp':
		'Login, unter dem Anfragen des Agenten in AudioARR stehen, etwa dein eigener. Leer: hermes. Sie brauchen keine Freigabe.',
	'settings.hermes.adminTools': 'Eingriffe über den Agenten erlauben',
	'settings.hermes.adminToolsHelp':
		'Der Agent darf beantworten, was auf einen Admin wartet: angehaltene Importe und Importkonflikte, mehrdeutige Treffer und Ordner, Freigaben. Dafür darf er Releases suchen und laden, die Downloads durchsehen, Ordner importieren und jede Anfrage abbrechen. Er handelt nur auf deine ausdrückliche Antwort im Chat. Nur einschalten, wenn allein Admins mit dem Agenten sprechen.',
	'settings.hermes.reports': 'Rückmeldungen an den Agenten',
	'settings.hermes.webhookEnabled': 'Rückmeldungen senden',
	'settings.hermes.webhookEnabledHelp':
		'Nur zu Anfragen, die über den Agenten kamen: fertig, noch nichts gefunden, Problem, abgebrochen, und die Rückfrage, ob die Ausgabe in der anderen Sprache recht ist. Mit Eingriffen über den Agenten zu allen Anfragen: ein angehaltener Import und eine Anfrage, die auf Freigabe wartet, jeweils mit den Möglichkeiten.',
	'settings.hermes.webhookUrl': 'Webhook des Agenten',
	'settings.hermes.webhookUrlHelp':
		'Adresse der Route in Hermes, so wie AudioARR sie erreicht. Der Name am Ende ist der Name der Route.',
	'settings.hermes.webhookSecret': 'Secret der Route',
	'settings.hermes.webhookSecretHelp':
		'Dasselbe Secret wie in der Route in Hermes. AudioARR unterschreibt damit jede Rückmeldung.',
	'settings.hermes.language': 'Sprache der Rückmeldungen',
	'settings.hermes.languageHelp': 'In dieser Sprache schreibt AudioARR die fertigen Sätze.',
	'hermes.setup.title': 'In Hermes einrichten',
	'hermes.setup.text':
		'Drei Einträge in Hermes, dann reicht eine Nachricht an den Agenten. Die Anleitung mit allen Einzelheiten steht in docs/hermes.md.',
	'hermes.token.title': '1. Token für den Agenten',
	'hermes.token.text':
		'Mit diesem Token meldet sich der Agent an. Er kann damit nur, was die Werkzeuge unten erlauben, nicht die ganze API.',
	'hermes.token.none': 'Es ist kein Token angelegt.',
	'hermes.token.set': 'Ein Token ist angelegt.',
	'hermes.token.create': 'Token erzeugen',
	'hermes.token.replace': 'Neues Token erzeugen',
	'hermes.token.replaceConfirm':
		'Das bisherige Token gilt dann nicht mehr. Der Agent braucht das neue in seiner Konfiguration.',
	'hermes.token.delete': 'Token löschen',
	'hermes.token.deleteConfirm': 'Token löschen? Der Agent erreicht AudioARR dann nicht mehr.',
	'hermes.token.created': 'Neues Token. Jetzt kopieren, es wird nicht noch einmal angezeigt:',
	'hermes.token.label': 'Token',
	'hermes.mcp.title': '2. AudioARR als MCP-Server eintragen',
	'hermes.mcp.text':
		'In ~/.hermes/config.yaml. Die Adresse muss die sein, unter der Hermes AudioARR erreicht.',
	'hermes.webhook.title': '3. Route für die Rückmeldungen anlegen',
	'hermes.webhook.text':
		'Ebenfalls in ~/.hermes/config.yaml. Das Secret wählst du selbst und trägst es oben ein. Mit deliver_only reicht Hermes den fertigen Satz ohne Umweg über das Sprachmodell nach Matrix weiter, mit mirror_to_session weiß der Agent danach, worauf du antwortest.',
	'hermes.snippet.label': 'Ausschnitt der Konfiguration',
	'hermes.copy': 'Kopieren',
	'hermes.copied': 'Kopiert',
	'hermes.tools.title': 'Was der Agent kann',
	'hermes.tools.readOnly': 'liest nur',
	'hermes.tools.writes': 'ändert etwas',
	'hermes.tools.admin': 'nur mit Eingriffen über den Agenten',
	'hermes.tool.search_audiobooks': 'Hörbücher im Audible-Katalog suchen',
	'hermes.tool.request_audiobook': 'Ein Hörbuch oder eine ganze Serie anfragen',
	'hermes.tool.list_requests': 'Anfragen mit ihrem Stand auflisten',
	'hermes.tool.get_request': 'Eine Anfrage genau ansehen',
	'hermes.tool.answer_language_question':
		'Die Rückfrage zur anderen Sprache beantworten, wenn du geantwortet hast',
	'hermes.tool.answer_question':
		'Andere Rückfragen zu Anfragen des Agenten beantworten, wenn du geantwortet hast',
	'hermes.tool.cancel_request':
		'Eine Anfrage abbrechen, die über den Agenten kam (mit Eingriffen über den Agenten jede)',
	'hermes.tool.list_decisions': 'Auflisten, was auf eine Entscheidung wartet',
	'hermes.tool.get_decision': 'Eine Entscheidung mit ihren Möglichkeiten ansehen',
	'hermes.tool.find_releases': 'Die gefundenen Releases einer Anfrage ansehen oder neu suchen',
	'hermes.tool.grab_release': 'Eines der gefundenen Releases laden',
	'hermes.tool.decide_import':
		'Einen angehaltenen Import entscheiden: trotzdem importieren, Ordner wählen oder erneut versuchen',
	'hermes.tool.browse_downloads': 'Die Downloads durchsehen',
	'hermes.tool.import_folder': 'Einen Ordner aus den Downloads importieren',
	'hermes.tool.decide_request': 'Eine Anfrage freigeben oder ablehnen',
	'hermes.tool.search_again': 'Für eine Anfrage erneut suchen',
	'notifications.toAgent': 'Agent',
	'history.event.wishNotFound': 'Noch nichts gefunden',
	'history.event.hermesFollow': 'Chat-Agent meldet den Stand'
} as const;
