/** Texts of the MyAnonamouse protection (UP-21, docs/mam.md), spread into `en.ts`. */
export const mamEn = {
	'settings.tab.mam': 'MyAnonamouse',
	'settings.mam.title': 'Ratio and seed protection',
	'settings.mam.description':
		'Every download seeds its 72 hours, automatic downloads keep a distance to the limit of unsatisfied torrents. With a session of its own AudioARR also reads ratio, bonus points and wedges.',
	'settings.mam.sessionId': 'Session (mam_id)',
	'settings.mam.sessionIdHelp':
		'Create a session for AudioARR on MyAnonamouse under Preferences → Security, with the IP or ASN AudioARR asks from. Without a session AudioARR counts only its own downloads.',
	'settings.mam.proxyUrl': 'Proxy',
	'settings.mam.proxyUrlHelp':
		'HTTP proxy for the requests to MyAnonamouse, for example the one of gluetun, so they leave through the same VPN as Prowlarr. Empty: direct.',
	'settings.mam.keepSeeding': 'Start stopped downloads again',
	'settings.mam.keepSeedingHelp':
		'Starts a torrent again that was stopped before its minimum seed time (at most three times in six hours).',
	'settings.mam.seedWindowDays': 'Deadline for the seed time (days)',
	'settings.mam.seedWindowDaysHelp':
		'MyAnonamouse wants the 72 hours within 30 days of the download.',
	'settings.mam.unsatisfiedLimit': 'Limit of unsatisfied torrents',
	'settings.mam.unsatisfiedLimitHelp':
		'Only without a session, otherwise the account names the limit: User 50, Power User 100, VIP 150.',
	'settings.mam.unsatisfiedReserve': 'Reserve below the limit',
	'settings.mam.unsatisfiedReserveHelp':
		'Automatic downloads wait this many torrents before the limit. Room for downloads by hand and from other programs.',
	'settings.mam.minRatio': 'Minimum ratio',
	'settings.mam.minRatioHelp':
		'Below it AudioARR downloads on its own only freeleech or with a wedge. Needs the session. Empty: no check.',
	'settings.mam.wedgeWhenRatioLow': 'Use a wedge at a low ratio',
	'settings.mam.wedgeWhenRatioLowHelp':
		'Below the minimum ratio a torrent without freeleech is downloaded with a freeleech wedge.',
	'settings.mam.wedgeMinSizeMb': 'Wedge from size (MB)',
	'settings.mam.wedgeMinSizeMbHelp':
		'Torrents of this size and more without freeleech are downloaded with a wedge. Empty: not by size.',
	'settings.mam.wedgeReserve': 'Wedges to keep',
	'settings.mam.wedgeReserveHelp':
		'AudioARR never uses this many wedges. AudioARR buys no wedges, that is only possible in the bonus shop.',

	'mam.status.title': 'MyAnonamouse account',
	'mam.status.noSession':
		'No session of its own. AudioARR counts its own downloads against the limit in the settings.',
	'mam.status.notRead': 'The account has not been read yet.',
	'mam.status.checked': 'As of {when}',
	'mam.status.refresh': 'Read now',
	'mam.status.refreshing': 'Reading …',
	'mam.status.user': 'User',
	'mam.status.class': 'Class',
	'mam.status.ratio': 'Ratio',
	'mam.status.ratioInfinite': 'infinite',
	'mam.status.ratioLow': 'below {minimum}: only freeleech or with a wedge',
	'mam.status.bonus': 'Bonus points',
	'mam.status.bonusOf': '{points} of at most {cap}',
	'mam.status.wedges': 'Freeleech wedges',
	'mam.status.unsatisfied': 'Unsatisfied torrents',
	'mam.status.unsatisfiedOf': '{count} of {limit}',
	'mam.status.ownDownloads': 'own downloads',
	'mam.status.paused': 'Automatic downloads wait',
	'mam.status.hitAndRuns': 'Hit & runs',
	'mam.status.vipUntil': 'VIP until',
	'mam.risk.title': 'Hit & run threatens',
	'mam.risk.none': 'No download in danger.',
	'mam.risk.deadline': 'Deadline {when}',

	'history.event.downloadSeedSatisfied': 'Minimum seed time reached',
	'history.event.downloadSeedRisk': 'Hit & run threatens',
	'history.event.downloadSeedSafe': 'Hit & run averted',
	'history.event.downloadResumed': 'Seeding resumed',
	'history.event.seedingOffline': 'Seed time stands still',
	'history.event.mamUnsatisfiedLimit': 'Too many unsatisfied torrents',
	'history.event.mamRatioLow': 'Ratio too low',
	'history.event.mamBonusCap': 'Bonus points close to the cap',
	'history.event.mamHitAndRun': 'Hit & run at MyAnonamouse',
	'history.event.mamSessionInvalid': 'MyAnonamouse session invalid',
	'download.seedDeadline': 'Seed time until {when}',
	'download.seedSatisfied': 'Minimum seed time reached',
	'download.wedge': 'Freeleech wedge',
	'system.check.myanonamouse': 'MyAnonamouse',
	'system.job.mamRefresh': 'Read MyAnonamouse account'
};
