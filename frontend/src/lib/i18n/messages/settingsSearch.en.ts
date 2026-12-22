/** Texts of the search in the settings (docs/einstellungen.md), spread into `en.ts`. */
export const settingsSearchEn = {
	'settingsSearch.label': 'Search the settings',
	'settingsSearch.placeholder': 'Find a setting, for example “category” or “AI”',
	'settingsSearch.none': 'No setting matches “{query}”.',
	'settingsSearch.noneOther': 'The settings of {name} have nothing on it either.',
	'settingsSearch.count': 'Hits: {count}',
	'settingsSearch.more': '{count} more. Type more words to narrow it down.',
	'settingsSearch.results': 'Hits of the search in the settings',
	'settingsSearch.kind.tab': 'Page of the settings',
	'settingsSearch.other.title': 'In the settings of {name}',
	'settingsSearch.other.open': 'Opens {name} in a new tab',
	'settingsSearch.other.not_set_up':
		'{name} is not connected yet (Settings → Connections), so its hits are missing.',
	'settingsSearch.other.unreachable': '{name} does not answer, so its hits are missing.',
	'settingsSearch.other.refused':
		'{name} refuses the API key (Settings → Connections), so its hits are missing.',
	'settingsSearch.other.outdated':
		'The version of {name} does not know this search yet, so its hits are missing.',
	'settingsSearch.other.invalid':
		'{name} answered with something that is no search, so its hits are missing.',

	'settingsSearch.switch.title': 'Search in the settings',
	'settingsSearch.switch.description':
		'The search field at the top of the settings always finds the settings of AudioARR. Here it can reach Filmarr as well.',
	'settingsSearch.switch.otherApp': 'Also search the settings of Filmarr',
	'settingsSearch.switch.otherAppHelp':
		'Hits from Filmarr appear below those of AudioARR, with a link there. Needs the connection to Filmarr (above) and a Filmarr version that knows this search. Off: Filmarr is not asked for it.'
} as const;
