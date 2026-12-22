import type { systemPageDe } from './systemPage.de';

/** The system page: status, services, what the services report, how AudioARR itself is doing. */
export const systemPageEn: Record<keyof typeof systemPageDe, string> = {
	'system.services': 'Services',
	'system.services.help': 'State of the connections, at most 30 seconds old.',
	'system.services.manage': 'Manage connections',
	'system.services.checked': 'Checked {when}',
	'system.services.setUp': 'Set up',

	'system.health.help':
		'How AudioARR itself is doing: database, space, jobs, imports, downloads and backups.',

	'system.reports': 'Reports of the services',
	'system.reports.help':
		'What Prowlarr, SABnzbd and qBittorrent report themselves, in their words. AudioARR asks at most every ten minutes.',
	'system.reports.readAt': 'Read',
	'system.reports.none':
		'Prowlarr, SABnzbd and qBittorrent report here as soon as they are connected.',
	'system.reports.connect': 'Set up connections',
	'system.reports.open': 'View in {service}',
	'system.reports.notAsked': 'Not reached: {reason}',
	'system.reports.quiet': 'Nothing to report: {services}',
	'system.reports.more': 'Learn more',
	'system.reports.level.notice': 'Notice',
	'system.reports.level.warning': 'Warning',
	'system.reports.level.error': 'Error'
};
