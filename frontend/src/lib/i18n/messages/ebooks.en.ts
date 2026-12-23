import type { ebooksDe } from './ebooks.de';

/** E-book requests in the admin area and their settings, spread into `en.ts`. */
export const ebooksEn: Record<keyof typeof ebooksDe, string> = {
	'nav.ebooks': 'E-books',
	'ebooks.title': 'E-books',
	'ebooks.intro': 'All requested e-books. Finished files go to the e-book folder of the settings.',
	'ebooks.filter.label': 'Filter the requests',
	'ebooks.filter.waiting': 'Waiting for you',
	'ebooks.filter.open': 'In progress',
	'ebooks.filter.done': 'Done',
	'ebooks.filter.all': 'All',
	'ebooks.empty': 'No e-book requests in this selection.',
	'ebooks.by': 'by {name}',
	'ebooks.status.awaiting_approval': 'Waiting for approval',
	'ebooks.status.searching': 'Searching',
	'ebooks.status.not_found': 'Not found',
	'ebooks.status.downloading': 'Downloading',
	'ebooks.status.done': 'Done',
	'ebooks.status.failed': 'Failed',
	'ebooks.status.rejected': 'Declined',
	'ebooks.status.cancelled': 'Withdrawn',
	'ebooks.action.approve': 'Approve',
	'ebooks.action.reject': 'Decline',
	'ebooks.action.retry': 'Search again',
	'ebooks.action.cancel': 'Cancel',
	'ebooks.reason': 'Reason (optional)',
	'ebooks.hits': 'Hits',
	'ebooks.noHits': 'The last search brought no hits.',
	'ebooks.seeders': '{count} seeders',
	'ebooks.grab': 'Download',
	'settings.ebooks.title': 'E-books',
	'settings.ebooks.description':
		'E-books can be requested like audiobooks. They are filed into a folder of their own, apart from the audiobook library.',
	'settings.ebooks.enabled': 'Allow requesting e-books',
	'settings.ebooks.enabledHelp':
		'Approval and limits work as for audiobooks. Prowlarr needs an indexer that has books.',
	'settings.ebooks.folder': 'E-book folder',
	'settings.ebooks.folderHelp':
		'For example the folder of an e-book library in Audiobookshelf. It has to exist and be writable, and must not lie in the audiobook or download folders.',
	'settings.ebooks.absLibrary': 'Library in Audiobookshelf',
	'settings.ebooks.absLibraryHelp':
		'The book library that shows this folder. With it, a finished e-book appears there at once and opens from the app for reading. “Audiobooks only” has to be off in that library.',
	'settings.ebooks.portraitCovers': 'Look for upright covers',
	'settings.ebooks.portraitCoversHelp':
		'Asks Apple Books for the cover of the e-book. Title and author go to Apple for that. Off: the square cover of the audiobook stays.',
	'ebooks.read': 'Read in Audiobookshelf',
	'ebooks.readTitle': 'Read in Audiobookshelf: “{title}”',
	'ebooks.mine.ready': 'Ready to read',
	'ebooks.mine.way': 'E-books on the way'
};
