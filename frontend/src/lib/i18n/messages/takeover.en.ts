/** Texts of "Take over settings from Filmarr" (docs/einstellungen-teilen.md), spread into `en.ts`. */
export const takeoverEn = {
	'takeover.title': 'Take over settings from Filmarr',
	'takeover.description':
		'What both apps need is entered once: AI access, notification channels and download services. Keys and passwords are not shown here, only transferred. Switches, limits, categories and folders stay as they are.',
	'takeover.failed': "Filmarr's settings could not be fetched.",
	'takeover.again': 'Ask again',

	'takeover.group.ai': 'AI',
	'takeover.group.ai.text':
		'Provider, keys, models and fallback providers. The limits stay per app.',
	'takeover.group.channels': 'Notifications',
	'takeover.group.channels.text':
		'Addresses and logins of ntfy, Matrix, e-mail and webhook. Whether a channel is on and what it reports stays here.',
	'takeover.group.downloads': 'Download services',
	'takeover.group.downloads.text':
		'Address and login of Prowlarr, SABnzbd and qBittorrent. Category, folders and paths stay here.',

	'takeover.section.ai': 'AI',
	'takeover.section.email': 'E-mail',
	'takeover.section.ntfy': 'ntfy',
	'takeover.section.matrix': 'Matrix',
	'takeover.section.webhook': 'Webhook',
	'takeover.section.prowlarr': 'Prowlarr',
	'takeover.section.sabnzbd': 'SABnzbd',
	'takeover.section.qbittorrent': 'qBittorrent',

	'takeover.status.new': 'new',
	'takeover.status.same': 'same',
	'takeover.status.different': 'different',
	'takeover.here': 'here',

	'takeover.nothing': 'Nothing is entered for this in Filmarr.',
	'takeover.summary': '{fresh} new, {different} different',
	'takeover.overwrite': 'Also overwrite the {count} different values that are already here',
	'takeover.apply': 'Take over',
	'takeover.working': 'Taking over …',
	'takeover.done': '{count} fields taken over.',
	'takeover.error': '{section} was not taken over: {reason}',

	'takeover.state.not_set_up':
		'The connection to Filmarr is not set up yet. Enter its address and API key above.',
	'takeover.state.unreachable': 'Filmarr does not answer. Is it running, is the address right?',
	'takeover.state.refused': 'Filmarr does not accept the API key.',
	'takeover.state.outdated': 'This version of Filmarr cannot do that yet. A newer version can.',
	'takeover.state.invalid':
		'Filmarr answered with something AudioARR does not understand. Is the address that of Filmarr?',
	'takeover.state.off':
		'Filmarr does not hand out its settings. In Filmarr, under Settings → Connections in the box "AudioARR", switch on "Hand out settings to AudioARR".',

	'settings.filmarr.share': 'Hand out settings to Filmarr',
	'settings.filmarr.shareHelp':
		'Lets Filmarr fetch the AI access, notification channels and download services from here, so you enter them once. The values leave AudioARR in plain text, but only to Filmarr with its API key. Off: nothing is handed out.',

	'settings.filmarr.films': 'Include watched films and series in suggestions',
	'settings.filmarr.filmsHelp':
		'The row "For you from the AI" also goes by the films and series the person watched in Filmarr (Jellyfin). The person needs their login among their accounts under People in Filmarr. The titles go to the AI without names. Off: only what was heard or requested counts.'
} as const;
