/** Texts of the combined overview (docs/gesamtuebersicht.md), spread into `en.ts`. */
export const dashboardEn = {
	'dashboard.nav': 'Combined overview',
	'dashboard.title': 'Combined overview',
	'dashboard.note':
		'What is stuck, what is loading and what is new: AudioARR and Filmarr in one view.',
	'dashboard.error': 'The combined overview could not be loaded.',

	'dashboard.stuck.title': 'Stuck',
	'dashboard.stuck.text': 'Waits for a decision or for you to step in, the oldest first.',
	'dashboard.stuck.none': 'Nothing is stuck.',
	'dashboard.loading.title': 'Loading',
	'dashboard.loading.text': 'Being loaded, imported or converted, the furthest along first.',
	'dashboard.loading.none': 'Nothing is loading right now.',
	'dashboard.recent.title': 'New',
	'dashboard.recent.text': 'Newly arrived, the newest first. Period: {span}.',
	'dashboard.recent.none': 'Nothing arrived in this period.',
	'dashboard.more': 'And {count} more in the app itself.',
	'dashboard.opensIn': 'Opens {app}',
	'dashboard.progress': '{percent} loaded',

	'dashboard.media.book': 'Book',
	'dashboard.media.movie': 'Film',
	'dashboard.media.series': 'Series',

	'dashboard.off.title': 'The combined overview is off',
	'dashboard.off.text':
		'It shows AudioARR and Filmarr in one view. You can switch it on in the settings under Connections.',
	'dashboard.off.open': 'Go to the settings',

	'dashboard.other.title': '{app} is missing from this view',
	'dashboard.other.not_set_up':
		'The connection to Filmarr is not set up yet. Until then the page shows AudioARR only.',
	'dashboard.other.unreachable':
		'Filmarr does not answer. For now the page shows AudioARR only and tries again in a minute.',
	'dashboard.other.refused':
		'Filmarr does not accept the API key. For now the page shows AudioARR only.',
	'dashboard.other.outdated':
		'This version of Filmarr does not know the combined overview yet. With a newer version Filmarr shows up here.',
	'dashboard.other.invalid':
		'Filmarr answered with something AudioARR does not understand. Is the address the one of Filmarr?',
	'dashboard.other.connect': 'Set up the connection',
	'dashboard.other.check': 'Test the connection',

	'settings.dashboard.title': 'Combined overview',
	'settings.dashboard.description':
		'One page for AudioARR and Filmarr together: what is stuck, what is loading and what is new. It reads Filmarr through the connection above. Filmarr has the same switch.',
	'settings.dashboard.enabled': 'Show the combined overview',
	'settings.dashboard.enabledHelp':
		"Off: the page is missing from the navigation. Filmarr can still read AudioARR's part.",
	'settings.dashboard.newDays': 'New: days',
	'settings.dashboard.newDaysHelp': 'How far back the column "New" reaches. 1 to 60 days.',

	'dashboard.kind.approval': 'Needs approval',
	'dashboard.kind.import_blocked': 'Import stuck',
	'dashboard.kind.download_failed': 'Download failed',
	'dashboard.kind.stalled': 'Download stalled',
	'dashboard.kind.not_found': 'Nothing found',
	'dashboard.kind.request_failed': 'Request failed',
	'dashboard.kind.not_in_jellyfin': 'Not in Jellyfin',
	'dashboard.kind.subtitles_missing': 'Subtitles missing',
	'dashboard.kind.service': 'Service',
	'dashboard.kind.attention': 'Needs attention',
	'dashboard.kind.failed': 'Failed',
	'dashboard.kind.report': 'Reported',
	'dashboard.kind.pending': 'Waiting',
	'dashboard.kind.searching': 'Searching',
	'dashboard.kind.downloading': 'Loading',
	'dashboard.kind.importing': 'Importing',
	'dashboard.kind.converting': 'Converting'
} as const;
