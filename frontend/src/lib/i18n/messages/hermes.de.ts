/** Texts of the connection to a chat agent (docs/hermes.md), spread into `de.ts`. */
export const hermesDe = {
	'settings.tab.hermes': 'Hermes',
	'settings.hermes.title': 'Chat-Agent (Hermes)',
	'settings.hermes.description':
		'Ein Chat-Agent wie Hermes Agent sucht und wünscht Hörbücher für dich, etwa aus Matrix heraus: „Hol mir Buch X“. AudioARR meldet ihm zurück, was aus der Anfrage wird.',
	'settings.hermes.enabled': 'Werkzeuge für den Agenten bereitstellen',
	'settings.hermes.enabledHelp':
		'Der Agent darf suchen, Hörbücher anfragen, sagen, was neu ist, was lädt, was bald erscheint und ob alles läuft, und eigene Anfragen abbrechen. Sind E-Books an, fragt er auch die an. Ausgeschaltet gibt es die Adresse nicht.',
	'settings.hermes.user': 'Anfragen laufen unter',
	'settings.hermes.userHelp':
		'Login, unter dem Anfragen des Agenten in AudioARR stehen, etwa dein eigener. Leer: hermes. Sie brauchen keine Freigabe.',
	'settings.hermes.interventions': 'Eingriffe und Löschen',
	'settings.hermes.persons': 'Personen',
	'settings.hermes.adminTools': 'Eingriffe über den Agenten erlauben',
	'settings.hermes.adminToolsHelp':
		'Der Agent darf beantworten, was auf einen Admin wartet: angehaltene Importe und Importkonflikte, mehrdeutige Treffer und Ordner, Freigaben. Dafür darf er Releases suchen und laden, die Downloads durchsehen, anhalten und fortsetzen, Ordner importieren, jede Anfrage abbrechen und einen Eingriff zurückstellen. Er handelt nur auf deine ausdrückliche Antwort im Chat. Nur einschalten, wenn allein Admins mit dem Agenten sprechen oder „Personen unterscheiden“ an ist.',
	'settings.hermes.deletions': 'Löschen erlauben',
	'settings.hermes.deletionsHelp':
		'Der Agent darf ein Hörbuch aus der Bibliothek nehmen. Er fragt vorher nach, und der Ordner kommt in den Papierkorb, aus dem du ihn zurückholen kannst. Höchstens fünf Bücher in der Stunde.',
	'settings.hermes.people': 'Personen unterscheiden',
	'settings.hermes.peopleHelp':
		'Aus: jede Nachricht an den Agenten zählt als deine, Anfragen laufen unter dem Login oben. An: der Agent sagt bei jedem Aufruf, wer geschrieben hat, und AudioARR fragt unter dem Login dieser Person an, mit ihren Rechten und Grenzen. Wer was darf, steht unter Nutzer. Trag dich dort vorher selbst mit deinem Namen im Chat und „Alles“ ein.',
	'settings.hermes.reports': 'Rückmeldungen an den Agenten',
	'settings.hermes.webhookEnabled': 'Rückmeldungen senden',
	'settings.hermes.webhookEnabledHelp':
		'Nur zu Anfragen, die über den Agenten kamen: fertig, noch nichts gefunden, Problem, abgebrochen, und die Rückfrage, ob die Ausgabe in der anderen Sprache recht ist. Mit Eingriffen über den Agenten zu allen Anfragen: ein angehaltener Import und eine Anfrage, die auf Freigabe wartet, jeweils mit den Möglichkeiten. Immer: ein Dienst ist ausgefallen oder wieder da.',
	'settings.hermes.allRequests': 'Alle Anfragen melden',
	'settings.hermes.allRequestsHelp':
		'Auch zu Anfragen aus der Oberfläche melden, was aus ihnen wird. Rückfragen gehen weiter nur an die Person, die angefragt hat.',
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
		'Mit diesem Token meldet sich der Agent an. Er kann damit nur, was die Werkzeuge erlauben, nicht die ganze API.',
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
	'hermes.tools.title': 'Werkzeuge',
	'hermes.tools.text': 'Was Hermes über AudioARR tun kann.',
	'hermes.tools.readOnly': 'nur lesen',
	'hermes.tools.changes': 'ändert etwas',
	'hermes.tools.destructive': 'entfernt etwas',
	'hermes.tools.switch.decisions': 'nur mit „Eingriffe über den Agenten erlauben“',
	'hermes.tools.switch.deletions': 'nur mit „Löschen erlauben“',
	'hermes.tools.switch.ebooks': 'nur mit eingeschalteten E-Books',
	'hermes.tool.search_audiobooks': 'Hörbücher im Audible-Katalog suchen',
	'hermes.tool.request_audiobook': 'Ein Hörbuch oder eine ganze Serie anfragen',
	'hermes.tool.list_requests': 'Anfragen mit ihrem Stand auflisten',
	'hermes.tool.get_request': 'Eine Anfrage genau ansehen',
	'hermes.tool.get_status': 'Sagen, wie es um einen Titel steht, nach seinem Namen',
	'hermes.tool.queue': 'Sagen, was gerade lädt und was hängt',
	'hermes.tool.whats_new': 'Sagen, was neu in Audiobookshelf ist',
	'hermes.tool.whats_coming': 'Sagen, was in den nächsten Tagen erscheint',
	'hermes.tool.service_status': 'Sagen, ob alle Dienste erreichbar sind',
	'hermes.tool.answer_language_question':
		'Die Rückfrage zur anderen Sprache beantworten, wenn du geantwortet hast',
	'hermes.tool.answer_question':
		'Andere Rückfragen zu Anfragen des Agenten beantworten, wenn du geantwortet hast',
	'hermes.tool.cancel_request':
		'Eine Anfrage abbrechen, die über den Agenten kam (mit Eingriffen über den Agenten jede)',
	'hermes.tool.request_ebook': 'Ein E-Book anfragen',
	'hermes.tool.cancel_ebook': 'Eine E-Book-Anfrage zurückziehen',
	'hermes.tool.delete_audiobook': 'Ein Hörbuch nach Rückfrage in den Papierkorb legen',
	'hermes.tool.put_off_decision': 'Einen Eingriff für später zurückstellen',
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
	'hermes.tool.pause_downloads': 'Die Downloads von AudioARR anhalten',
	'hermes.tool.resume_downloads': 'Angehaltene Downloads fortsetzen',
	'users.hermes.title': 'Chat-Agent (Hermes)',
	'users.hermes.chatName': 'Name im Chat',
	'users.hermes.chatNameHelp':
		'Wie der Agent die Person nennt, zum Beispiel die Matrix-Kennung @alex:example.org.',
	'users.hermes.access': 'Über den Agenten',
	'users.hermes.none': 'Nichts',
	'users.hermes.request': 'Suchen und anfragen',
	'users.hermes.admin': 'Alles, wie ein Admin',
	'users.hermes.noneHelp': 'Der Agent lehnt alles ab, was die Person schreibt.',
	'users.hermes.requestHelp':
		'Anfragen unter dem eigenen Login, mit den Rechten, Grenzen und der Freigabe wie in der Wunsch-App. Sieht und bricht nur eigene Anfragen ab.',
	'users.hermes.adminHelp':
		'Alles, was der Agent kann. Anfragen sind sofort freigegeben. Eingriffe nur, wenn sie unter Einstellungen → Hermes an sind.',
	'users.hermes.off':
		'Gilt erst, wenn unter Einstellungen → Hermes „Personen unterscheiden“ an ist.',
	'users.hermes.needsName': 'Ohne Namen im Chat erkennt der Agent die Person nicht.',
	'notifications.toAgent': 'Agent',
	'history.event.wishNotFound': 'Noch nichts gefunden',
	'history.event.hermesFollow': 'Chat-Agent meldet den Stand',
	'history.event.libraryDeleted': 'Gelöscht, im Papierkorb',
	'history.event.ebookNotFound': 'Noch kein E-Book gefunden',
	'history.event.decisionPutOff': 'Eingriff zurückgestellt',
	'history.event.decisionReminder': 'An Eingriff erinnert',
	'history.event.downloadsPaused': 'Downloads angehalten',
	'history.event.downloadsResumed': 'Downloads fortgesetzt'
} as const;
