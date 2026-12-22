/** Texts of "Qualität nachrüsten" (docs/wuensche.md), spread into `en.ts`. */
export const upgradesEn = {
	'quality.link': 'Upgrade quality',
	'quality.title': 'Upgrade quality',
	'quality.help':
		'Books below the cutoff of their quality profile: abridged, in a weaker format or with too low a bitrate. A better release replaces the old version in the same folder, so Audiobookshelf keeps listening progress and bookmarks. The old version goes to .audioarr-recycle in the library.',
	'quality.automaticOn':
		'The automatic looks up up to {perDay} books a day at the indexers. In the last 24 hours: {today}.',
	'quality.automaticOff':
		'The automatic is off. Only what you start here or at the book gets replaced.',
	'quality.onlyFree':
		'On its own AudioARR only downloads what costs no ratio (freeleech or Usenet).',
	'quality.settings': 'Settings',
	'quality.scan': 'Check now',
	'quality.scanHelp':
		'Looks up as many books at once as the daily limit still allows, also while the automatic is off.',
	'quality.scanStarted': 'The check is running. The list shows the result once it is done.',
	'quality.search': 'Title, author or series',
	'quality.stateFilter': 'State',
	'quality.stateAll': 'All',
	'quality.state.waiting': 'Waiting for a check',
	'quality.state.running': 'Being replaced',
	'quality.state.checked': 'Nothing better',
	'quality.state.blocked': 'By hand only',
	'quality.state.skipped': 'Taken out',
	'quality.reasonFilter': 'Reason',
	'quality.reasonAll': 'All reasons',
	'quality.reason.abridged': 'Abridged',
	'quality.reason.format': 'Format',
	'quality.reason.bitrate': 'Bitrate',
	'quality.count': 'Books below the cutoff: {count}',
	'quality.empty': 'No book is below the cutoff of its profile.',
	'quality.emptyFilter': 'No book fits this selection.',
	'quality.has': 'Present',
	'quality.wants': 'Good enough from',
	'quality.formatUnknown': 'Format unknown',
	'quality.kbps': '{kbps} kbit/s',
	'quality.fromKbps': 'from {kbps} kbit/s',
	'quality.abridged': 'abridged',
	'quality.unabridged': 'unabridged',
	'quality.orBetter': '{format} or better',
	'quality.profile': 'Profile “{name}”',
	'quality.checkedNothing': 'Checked {when}: nothing better, {hits} releases of this book.',
	'quality.checkedWished': 'Checked {when}: found a better release.',
	'quality.obstacle.format_unknown':
		'The format is unknown or not in the profile. The automatic leaves the book alone.',
	'quality.obstacle.no_unabridged':
		'The catalog knows no unabridged version. The automatic leaves the book alone.',
	'quality.skip': 'Take out',
	'quality.skipHelp': 'The automatic leaves this book as it is.',
	'quality.unskip': 'Take back in',
	'quality.toWish': 'To the wish',
	'settings.upgrades.title': 'Upgrade quality',
	'settings.upgrades.description':
		'AudioARR goes through the whole library and replaces books below the cutoff of their quality profile as soon as a better release exists. The cutoff is set in the quality profile. Library → Upgrade quality shows what was found.',
	'settings.upgrades.automatic': 'Upgrade the library automatically',
	'settings.upgrades.automaticHelp':
		'Off: only books imported with a profile that allows upgrades, and what you start by hand.',
	'settings.upgrades.booksPerDay': 'Books per day',
	'settings.upgrades.booksPerDayHelp':
		'How many books the automatic looks up at the indexers per day, spread over the day. Each one costs a search at the tracker.',
	'settings.upgrades.recheckDays': 'Check again after (days)',
	'settings.upgrades.recheckDaysHelp':
		'A book nothing better was found for is looked up again after this time.',
	'settings.upgrades.onlyFree': 'Only download what costs no ratio',
	'settings.upgrades.onlyFreeHelp':
		'Upgrades AudioARR starts on its own only download freeleech torrents and Usenet: a book that is there already is no reason to spend ratio. What you start by hand is not limited.',
	'profiles.upgradeUntil': 'Upgrade until',
	'profiles.upgradeUntilHelp':
		'A book that reaches this format and this bitrate is good enough and is not replaced any more.',
	'profiles.upgradeUntilFormat': 'Format',
	'profiles.upgradeUntilFirst': 'Only {format} (the best format)',
	'profiles.upgradeUntilBitrate': 'Bitrate (kbit/s)',
	'profiles.upgradeUntilBitrateDefault': 'Same as the minimum bitrate',
	'system.job.upgradesScan': 'Look through the library for better releases'
};
