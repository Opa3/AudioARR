/** Questions of a request to the person who asked (backend `core/questions.py`).
 *  Per reason: `pill`, `text` (placeholders from the question's `params`), `yes` (first,
 *  light button), `no`, `thanksYes`, `thanksNo`; `later` where a "no" keeps the search going:
 *  what is still missing, for the hint while AudioARR searches on. */
export const questionsDe = {
	'questions.pill': 'Frage an dich',
	'questions.adminAsks': 'Ein Admin fragt',
	'questions.audioarrAsks': 'AudioARR fragt',
	'questions.yourAnswer': 'Deine Antwort: {answer}',
	'questions.undo': 'Rückgängig',
	'questions.change': 'Antwort ändern',
	'questions.answerPlaceholder': 'Deine Antwort',
	'questions.send': 'Antwort schicken',
	'questions.obsolete': 'Hat sich erledigt',
	'questions.withdrawn': 'Zurückgezogen',
	'questions.language.de': 'Deutsch',
	'questions.language.en': 'Englisch',
	'questions.adjective.de': 'deutsche',
	'questions.adjective.en': 'englische',

	'questions.abridged_only.pill': 'Nur gekürzt',
	'questions.abridged_only.text':
		'Ungekürzt gibt es das Hörbuch noch nicht. Ist die gekürzte Fassung ({hours} Std.) auch okay?',
	'questions.abridged_only.textPlain':
		'Ungekürzt gibt es das Hörbuch noch nicht. Ist die gekürzte Fassung auch okay?',
	'questions.abridged_only.yes': 'Ja, gekürzt',
	'questions.abridged_only.no': 'Nein, lieber warten',
	'questions.abridged_only.thanksYes': 'Wir nehmen die gekürzte Fassung.',
	'questions.abridged_only.thanksNo':
		'Wir warten auf die ungekürzte Fassung und sagen dir Bescheid.',
	'questions.abridged_only.later': 'Die ungekürzte Fassung gibt es noch nicht.',

	'questions.other_language.pill': 'Nur auf {offeredName}',
	'questions.other_language.text':
		'Auf {wantedName} gibt es das Hörbuch noch nicht. Ist die {offered} Lesung auch okay?',
	'questions.other_language.yes': 'Ja, auf {offeredName}',
	'questions.other_language.no': 'Nein, lieber warten',
	'questions.other_language.thanksYes': 'Wir holen die {offered} Lesung.',
	'questions.other_language.thanksNo': 'Wir warten auf die {wanted} Lesung und sagen dir Bescheid.',
	'questions.other_language.later': 'Die {wanted} Lesung gibt es noch nicht.',

	'questions.not_released.pill': 'Erscheint später',
	'questions.not_released.text':
		'Die neue Lesung erscheint erst am {date}. Sollen wir sie dann holen?',
	'questions.not_released.yes': 'Ja, dann holen',
	'questions.not_released.no': 'Nein, danke',
	'questions.not_released.thanksYes': 'Wir holen sie, sobald sie erscheint.',
	'questions.not_released.thanksNo': 'Die Anfrage ist beendet.',

	'questions.in_library.pill': 'Schon in Audiobookshelf',
	'questions.in_library.text':
		'Auf {offeredName} gibt es das Buch schon in Audiobookshelf, als „{title}“. Reicht dir das?',
	'questions.in_library.textSame':
		'Das Buch gibt es schon in Audiobookshelf, als „{title}“. Reicht dir das?',
	'questions.in_library.yes': 'Ja, jetzt hören',
	'questions.in_library.no': 'Nein, das Original',
	'questions.in_library.thanksYes': 'Viel Spaß beim Hören!',
	'questions.in_library.thanksNo': 'Wir suchen weiter nach dem Original.',
	'questions.in_library.later': 'Das Original haben wir noch nicht gefunden.',

	'questions.long_not_found.pill': 'Lange nicht gefunden',
	'questions.long_not_found.text':
		'Wir suchen seit {days} Tagen und finden es nirgends. Sollen wir weitersuchen?',
	'questions.long_not_found.yes': 'Ja, weitersuchen',
	'questions.long_not_found.no': 'Anfrage beenden',
	'questions.long_not_found.thanksYes': 'Wir suchen weiter und sagen dir Bescheid.',
	'questions.long_not_found.thanksNo': 'Die Anfrage ist beendet.',

	'questions.audio_drama_only.pill': 'Nur als Hörspiel',
	'questions.audio_drama_only.text':
		'Das gibt es nur als Hörspiel mit verteilten Rollen, nicht vorgelesen. Ist das auch okay?',
	'questions.audio_drama_only.yes': 'Ja, Hörspiel ist okay',
	'questions.audio_drama_only.no': 'Nein, danke',
	'questions.audio_drama_only.thanksYes': 'Wir holen das Hörspiel.',
	'questions.audio_drama_only.thanksNo': 'Die Anfrage endet, nichts wird geladen.',

	'questions.other_narrator.pill': 'Andere Lesung',
	'questions.other_narrator.text':
		'Die Lesung aus deiner Anfrage gibt es nicht mehr. Ist eine andere Lesung auch okay?',
	'questions.other_narrator.yes': 'Ja, andere Lesung',
	'questions.other_narrator.no': 'Nur diese Lesung',
	'questions.other_narrator.thanksYes': 'Wir holen eine andere Lesung.',
	'questions.other_narrator.thanksNo': 'Wir suchen weiter nach dieser Lesung.',
	'questions.other_narrator.later': 'Diese Lesung haben wir noch nicht gefunden.',

	'questions.collection_only.pill': 'Nur als Sammlung',
	'questions.collection_only.text':
		'Den Band gibt es nur in der Sammlung „{title}“. Sollen wir die ganze Sammlung holen?',
	'questions.collection_only.yes': 'Ja, die Sammlung',
	'questions.collection_only.no': 'Nur diesen Band',
	'questions.collection_only.thanksYes': 'Wir holen die Sammlung.',
	'questions.collection_only.thanksNo': 'Wir suchen weiter nach dem einzelnen Band.',
	'questions.collection_only.later': 'Den einzelnen Band gibt es noch nicht.',

	'questions.own_question.pill': 'Rückfrage',
	'questions.own_question.text': 'Ein Admin fragt: „{text}“',
	'questions.own_question.yes': 'Antworten',
	'questions.own_question.no': 'Ist mir egal',
	'questions.own_question.thanksYes': 'Danke, deine Antwort ist beim Admin.',
	'questions.own_question.thanksNo': 'Danke, der Admin entscheidet.',

	'questions.not_possible.pill': 'Geht gerade nicht',
	'questions.not_possible.text': 'Ein Admin schreibt: „{text}“',
	'questions.not_possible.textPlain': 'Ein Admin schreibt: Das geht gerade leider nicht.',
	'questions.not_possible.yes': 'Für später merken',
	'questions.not_possible.no': 'Okay',
	'questions.not_possible.thanksYes': 'Gemerkt.',
	'questions.not_possible.thanksNo': 'Alles klar.',

	'questions.admin.title': 'Nachfragen statt ablehnen',
	'questions.admin.ask': 'Nachfragen',
	'questions.admin.askOne': '„{title}“: nachfragen',
	'questions.admin.reason': 'Was fragst du?',
	'questions.admin.help.not_possible':
		'Der Wunsch wird abgelehnt. Die Person kann das Buch für später merken.',
	'questions.admin.help.own_question':
		'Die Person antwortet in eigenen Worten oder mit „Ist mir egal“. Danach entscheidest du.',
	'questions.admin.help.audio_drama_only':
		'Sagt die Person ja, wird das Hörspiel festgelegt und freigegeben. Nein beendet die Anfrage.',
	'questions.admin.help.other_narrator':
		'Sagt die Person ja, fällt die Sprecher-Vorgabe weg. Beide Antworten geben frei.',
	'questions.admin.help.collection_only':
		'Sagt die Person ja, wird die Sammlung angefragt. Beide Antworten geben frei.',
	'questions.admin.help.abridged_only': 'Fragt AudioARR selbst.',
	'questions.admin.help.other_language': 'Fragt AudioARR selbst.',
	'questions.admin.help.not_released': 'Fragt AudioARR selbst.',
	'questions.admin.help.in_library': 'Fragt AudioARR selbst.',
	'questions.admin.help.long_not_found': 'Fragt AudioARR selbst.',
	'questions.admin.loading': 'Ausgaben werden geladen …',
	'questions.admin.noDrama':
		'Zu diesem Buch kennt AudioARR kein Hörspiel. Lege es zuerst über „Vor der Freigabe ändern“ fest oder frag in eigenen Worten.',
	'questions.admin.edition': 'Ausgabe',
	'questions.admin.pickEdition': 'Ausgabe wählen',
	'questions.admin.anyNarration': 'Irgendeine andere Lesung',
	'questions.admin.collection': 'Sammlung',
	'questions.admin.collectionSearch': 'Titel der Sammlung suchen',
	'questions.admin.searchButton': 'Suchen',
	'questions.admin.text.own': 'Deine Frage (sieht die Person so)',
	'questions.admin.text.reason': 'Grund (optional, sieht die Person)',
	'questions.admin.text.optional': 'Eigene Worte (optional, sonst formuliert AudioARR die Frage)',
	'questions.admin.send': 'Frage stellen',
	'questions.admin.sendNo': 'Absagen und Bescheid geben',
	'questions.admin.section': 'Rückfrage',
	'questions.admin.panel': 'Rückfragen',
	'questions.admin.about': 'Zu „{title}“',
	'questions.admin.askedByAdmin': 'Ein Admin hat gefragt, {when}',
	'questions.admin.volumes': 'Bände mit Rückfrage: {count}',
	'questions.admin.askedBy': 'Gefragt von {login}, {when}',
	'questions.admin.askedByAudioarr': 'AudioARR hat gefragt, {when}',
	'questions.admin.answer': 'Antwort: {answer}',
	'questions.admin.answerText': '„{text}“',
	'questions.admin.waiting': 'Noch keine Antwort',
	'questions.admin.reminded': 'Erinnert',
	'questions.admin.edit': 'Worte ändern',
	'questions.admin.save': 'Speichern',
	'questions.admin.withdraw': 'Zurückziehen',
	'questions.admin.withdrawNo': 'Zurückziehen, Wunsch wartet wieder',
	'questions.admin.state.open': 'Offen',
	'questions.admin.state.answered': 'Beantwortet',
	'questions.admin.state.withdrawn': 'Zurückgezogen',
	'questions.admin.state.obsolete': 'Erledigt',
	'questions.admin.bulk': 'Geht gerade nicht',
	'questions.admin.bulkReason': 'Grund (optional, sehen die Personen)',
	'questions.admin.bulkSend': 'Absagen und Bescheid geben',
	'settings.portal.askAutomatically': 'Von selbst nachfragen',
	'settings.portal.askAutomaticallyHelp':
		'AudioARR fragt die Person, die ein Buch angefragt hat, wenn es beim Suchen auf etwas stößt: Es gibt das Buch nur in der anderen Sprache, oder es ist seit 30 Tagen nirgends zu finden. Die Antwort kommt mit einem Tippen in der Request-App. Aus: Anfragen warten und suchen still weiter. Nachfragen kannst du selbst immer.'
} as const;
