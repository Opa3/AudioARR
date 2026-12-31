import type { libraryCheckDe } from './libraryCheck.de';

/** AI check of book folders in the library (UP-26). */
export const libraryCheckEn: Record<keyof typeof libraryCheckDe, string> = {
	'libraryCheck.ask': 'Check with AI',
	'libraryCheck.askAgain': 'Check again with AI',
	'libraryCheck.askNext': 'Check next {count} with AI',
	'libraryCheck.help':
		'The AI reads folder names, file names and tags, searches Audible and compares runtime, language, narrator, abridged and audio drama with the catalog. It checks at most 10 folders at once, and the limits from the AI settings apply. Nothing changes until you confirm it.',
	'libraryCheck.queued': '{count} folders are being checked with AI.',
	'libraryCheck.allChecked': 'All folders shown have been checked already.',
	'libraryCheck.running': 'The AI is checking the folder …',

	'libraryCheck.verdict.confirmed': 'AI: link is right',
	'libraryCheck.verdict.doubtful': 'AI: link is doubtful',
	'libraryCheck.verdict.wrong': 'AI: wrong book linked',
	'libraryCheck.verdict.identified': 'AI: book recognised',
	'libraryCheck.verdict.unknown': 'AI: not recognised',

	'libraryCheck.doubt.runtime': 'Runtime differs',
	'libraryCheck.doubt.language': 'Language differs',
	'libraryCheck.doubt.narrator': 'Narrator differs',
	'libraryCheck.doubt.abridged': 'Abridged and unabridged differ',
	'libraryCheck.doubt.dramatized': 'Audio drama and reading differ',
	'libraryCheck.doubt.sources': 'Sources disagree',

	'libraryCheck.reading': 'Read from the folder',
	'libraryCheck.folder': '{audio} audio files, {duration}',
	'libraryCheck.folderNoDuration': '{audio} audio files',
	'libraryCheck.candidates': 'Hits on Audible',
	'libraryCheck.noCandidates': 'Audible found nothing that fits.',
	'libraryCheck.best': 'AI suggestion',
	'libraryCheck.linkedNow': 'linked now',
	'libraryCheck.volume': 'Book {position}',
	'libraryCheck.abridged': 'abridged',
	'libraryCheck.drama': 'audio drama',
	'libraryCheck.link': 'Link to this',
	'libraryCheck.linked': 'Linked. The library check is up to date.',
	'libraryCheck.linkedAutomatically':
		'Linked automatically. If that is wrong, pick another edition.',
	'libraryCheck.position': 'Book in “{series}”: {current} → {suggested}',
	'libraryCheck.positionNone': 'no number',
	'libraryCheck.adoptPosition': 'Use this number',
	'libraryCheck.positionAdopted': 'Number set and kept.',
	'libraryCheck.problem': 'Note: {message}'
};
