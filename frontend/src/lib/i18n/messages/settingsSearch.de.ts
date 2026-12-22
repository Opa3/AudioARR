/** Texts of the search in the settings (docs/einstellungen.md), spread into `de.ts`. */
export const settingsSearchDe = {
	'settingsSearch.label': 'Einstellungen durchsuchen',
	'settingsSearch.placeholder': 'Einstellung suchen, zum Beispiel „Kategorie“ oder „KI“',
	'settingsSearch.none': 'Zu „{query}“ gibt es keine Einstellung.',
	'settingsSearch.noneOther': 'Auch in den Einstellungen von {name} steht dazu nichts.',
	'settingsSearch.count': 'Treffer: {count}',
	'settingsSearch.more': 'Es gibt noch {count} weitere. Mit mehr Wörtern wird die Suche genauer.',
	'settingsSearch.results': 'Treffer der Suche in den Einstellungen',
	'settingsSearch.kind.tab': 'Seite der Einstellungen',
	'settingsSearch.other.title': 'In den Einstellungen von {name}',
	'settingsSearch.other.open': 'Öffnet {name} in einem neuen Tab',
	'settingsSearch.other.not_set_up':
		'{name} ist noch nicht verbunden (Einstellungen → Verbindungen), darum fehlen die Treffer von dort.',
	'settingsSearch.other.unreachable': '{name} antwortet nicht, darum fehlen die Treffer von dort.',
	'settingsSearch.other.refused':
		'{name} lehnt den API-Key ab (Einstellungen → Verbindungen), darum fehlen die Treffer von dort.',
	'settingsSearch.other.outdated':
		'Die Version von {name} kennt diese Suche noch nicht, darum fehlen die Treffer von dort.',
	'settingsSearch.other.invalid':
		'{name} hat mit etwas geantwortet, das keine Suche ist, darum fehlen die Treffer von dort.',

	'settingsSearch.switch.title': 'Suche in den Einstellungen',
	'settingsSearch.switch.description':
		'Das Suchfeld oben in den Einstellungen findet immer die Einstellungen von AudioARR. Hier lässt es sich auf Filmarr ausdehnen.',
	'settingsSearch.switch.otherApp': 'Auch in den Einstellungen von Filmarr suchen',
	'settingsSearch.switch.otherAppHelp':
		'Treffer aus Filmarr stehen unter denen von AudioARR, mit einem Link dorthin. Braucht die Verbindung zu Filmarr (oben) und eine Filmarr-Version, die diese Suche kennt. Aus: Filmarr wird dafür nicht gefragt.'
} as const;
