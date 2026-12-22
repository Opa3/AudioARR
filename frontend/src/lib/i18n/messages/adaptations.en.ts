import type { adaptationsDe } from './adaptations.de';

/** Texts of the films and series behind a book (docs/verfilmungen.md), spread into `en.ts`. */
export const adaptationsEn: Record<keyof typeof adaptationsDe, string> = {
	'adaptations.title': 'Adaptations',
	'adaptations.help': 'Films and series based on this book. The information comes from Wikidata.',
	'adaptations.movie': 'Film',
	'adaptations.series': 'Series',
	'adaptations.viaWork': 'Based on this book',
	'adaptations.viaSeries': 'Based on the whole series of books',
	'adaptations.source': 'View at Wikidata',
	'adaptations.watch': 'Watch in Jellyfin',
	'adaptations.waiting': 'Available, Jellyfin is still scanning it',
	'adaptations.request': 'Request in Seerr',
	'adaptations.filmarr': 'Open in Filmarr',

	'settings.adaptations.title': 'Adaptations of books',
	'settings.adaptations.description':
		'Shows on the page of a book which films and series are based on it. The information comes from Wikidata.',
	'settings.adaptations.enabled': 'Show adaptations',
	'settings.adaptations.enabledHelp':
		'Off: AudioARR never asks Wikidata. On: the title and author of the book go to Wikidata when somebody opens the book’s page. Nothing else.'
};
