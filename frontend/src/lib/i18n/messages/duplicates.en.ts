import type { duplicatesDe } from './duplicates.de';

/** Books that lie in the library more than once. */
export const duplicatesEn: Record<keyof typeof duplicatesDe, string> = {
	'duplicates.title': 'Duplicate audiobooks',
	'duplicates.link': 'Find duplicate audiobooks',
	'duplicates.help':
		'Shows books that are in the library more than once: in two folders, as a second edition, or in German and English. Tick what stays, more than one if you like, such as a German and an English version. The rest goes to the trash of the library and can be brought back until the trash is emptied.',
	'duplicates.note.open': 'Open: {count}',
	'duplicates.note.none': 'Nothing open',
	'duplicates.view.label': 'View',
	'duplicates.view.open': 'Open',
	'duplicates.view.kept': 'Kept',
	'duplicates.empty': 'No book is in the library twice.',
	'duplicates.emptyHelp':
		'The check uses what the last reading of the library found. AudioARR only recognises translated titles when the series has the same name in both languages or is linked.',
	'duplicates.emptyKept': 'You have not kept any group as "no duplicate" yet.',
	'duplicates.listening.not_configured':
		'Who listened to what is not known: Audiobookshelf is not set up.',
	'duplicates.listening.unavailable':
		'Who listened to what is not known right now: Audiobookshelf does not answer.',

	'duplicates.reason.same_book': 'Same book',
	'duplicates.reason.other_edition': 'Other edition',
	'duplicates.reason.other_language': 'Other language',
	'duplicates.reason.same_names': 'Same name',
	'duplicates.reasonHelp.same_book': 'All folders are linked to the same book in the catalog.',
	'duplicates.reasonHelp.other_edition':
		'A guess: same title and author, but Audible lists it as a book of its own.',
	'duplicates.reasonHelp.other_language':
		'A guess: the same work in German and English. If you want both languages, tick one version of each.',
	'duplicates.reasonHelp.same_names':
		'A guess: at least one folder is not linked to a book but is named like another one.',
	'duplicates.guess': 'guess',

	'duplicates.choose': 'Which folders stay?',
	'duplicates.keepThis': 'Keep this folder: {path}',
	'duplicates.fact.files': 'Files: {count}',
	'duplicates.fact.bitrate': '{kbps} kbit/s',
	'duplicates.fact.narrators': 'Read by {names}',
	'duplicates.fact.volume': '{series}, volume {position}',
	'duplicates.fact.managed': 'imported by AudioARR',
	'duplicates.fact.unlinked': 'not linked to a book',
	'duplicates.fact.added': 'In the library since {when}',
	'duplicates.listened': 'Listened to in Audiobookshelf, accounts: {count} ({time})',
	'duplicates.notListened': 'Nobody listened to it in Audiobookshelf',
	'duplicates.suggested': 'Suggestion',
	'duplicates.suggested.listened': 'Suggestion: the only folder somebody listened to',
	'duplicates.suggested.quality': 'Suggestion: the better version by your quality profile',
	'duplicates.blocked': 'Cannot go to the trash right now: {reason}',

	'duplicates.resolve': 'Keep selection, move the rest to the trash',
	'duplicates.keepAll': 'Keep all',
	'duplicates.keepAllHelp': 'Not a duplicate, or you want both. The group is not shown any more.',
	'duplicates.showAgain': 'Show as duplicate again',
	'duplicates.keptAll': 'All folders stay. The group is now under "Kept".',
	'duplicates.keptChosen':
		'The ticked folders stay next to each other and no longer count as duplicates.',
	'duplicates.shownAgain': 'The group is back under "Open".',

	'duplicates.confirm.title': 'Move to the trash?',
	'duplicates.confirm.keep': 'Stays',
	'duplicates.confirm.trash': 'Goes to the trash',
	'duplicates.confirm.note':
		'The folder is only renamed to "{folder}" inside the library. Running downloads keep seeding, and you can bring it back until the trash is emptied.',
	'duplicates.confirm.abs':
		'Audiobookshelf then shows the item as missing and keeps it with its listening progress until you remove it there.',
	'duplicates.confirm.listened':
		'Careful: somebody listened to a folder that goes to the trash. In Audiobookshelf the listening progress belongs to the folder and does not move to another one.',
	'duplicates.confirm.yes': 'Yes, move to the trash',
	'duplicates.confirm.cancel': 'Cancel',

	'duplicates.done': 'In the trash: {path}',
	'duplicates.undo': 'Undo',
	'duplicates.undone': 'Brought back: {path}',
	'duplicates.failed': 'Not moved: {path}. {error}',

	'duplicates.trash.title': 'Trash: duplicate folders ({count})',
	'duplicates.trash.help':
		'These folders are in "{folder}" inside the library. AudioARR deletes them for good after the time set under Settings → Library (30 days by default).',
	'duplicates.trash.kept': '{path} stayed',
	'duplicates.trash.restore': 'Bring back',

	'history.event.libraryDuplicateTrashed': 'Moved a duplicate folder to the trash'
};
