/** Texts for books Audible does not list (folders without a book), spread into `en.ts`. */
export const ownBookEn = {
	'ownBook.button': 'Create without Audible',
	'ownBook.other.search': 'Search other sources too',
	'ownBook.other.busy': 'Searching other sources …',
	'ownBook.other.title': 'Hits from other sources',
	'ownBook.other.none':
		'The other sources find nothing for “{query}”. You can create the book from what the folder says.',
	'ownBook.other.use': 'Use',
	'ownBook.source.dnb': 'German National Library',
	'ownBook.source.hardcover': 'Hardcover',
	'ownBook.form.title': 'Create a book without Audible',
	'ownBook.form.help': 'Check the details. AudioARR creates the book and links the folder.',
	'ownBook.form.from': 'Details from: {source}',
	'ownBook.field.title': 'Title',
	'ownBook.field.authors': 'Author (several with commas)',
	'ownBook.field.series': 'Series',
	'ownBook.field.position': 'Volume',
	'ownBook.field.choose': 'Please choose',
	'ownBook.submit': 'Create and link',
	'ownBook.cancel': 'Cancel',
	'ownBook.incomplete': 'Title, author and language are required.',
	'ownBook.reused': 'AudioARR knew this book already.'
} as const;
