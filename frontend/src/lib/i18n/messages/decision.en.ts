import type { decisionDe } from './decision.de';

/** The decision about an import that stopped, on the page of the wish. */
export const decisionEn: Record<keyof typeof decisionDe, string> = {
	'wish.action.decide': 'Decide',
	'history.event.downloadReplaced': 'Download replaced',
	'import.detail.runtime': 'catalog {expected}, download {found}',
	'import.detail.language': 'tags: {tags}, catalog: {catalog}',
	'decision.title': 'Decision needed',
	'decision.lead':
		'The download is finished, but AudioARR does not import it by itself. Everything that counts for the decision is here.',
	'decision.leadOpen': 'AudioARR cannot go on here and needs you.',
	'decision.why': 'Why the import stopped',
	'decision.canConfirm': 'Can be confirmed',
	'decision.mustFix': 'Must be fixed',
	'decision.compare': 'Catalog and download compared',
	'decision.catalog': 'Catalog',
	'decision.download': 'Download',
	'decision.runtime': 'Runtime',
	'decision.language': 'Language',
	'decision.titleRow': 'Title',
	'decision.version': 'Version',
	'decision.files': 'Files',
	'decision.narrators': 'Narrators',
	'decision.shorter': '{percent} % shorter',
	'decision.longer': '{percent} % longer',
	'decision.tags': 'according to tags',
	'decision.unknown': 'unknown',
	'decision.release': 'Downloaded release',
	'decision.noDownload': 'AudioARR did not download this release itself.',
	'decision.options': 'What should happen?',
	'decision.accept': 'Import anyway',
	'decision.acceptHint':
		'Takes the download as it is and puts it into the library. The book counts as there then.',
	'decision.acceptBlocked': 'This cannot be confirmed. Fix the cause or pick another release.',
	'decision.retry': 'Try the import again',
	'decision.retryHint': 'Checks the download once more, for example after you fixed the cause.',
	'decision.otherRelease': 'Pick another release',
	'decision.otherReleaseHint': 'You pick another release from the results below.',
	'decision.otherReleaseReplaces':
		'You pick another release from the results below. The downloaded one is replaced and blocked.',
	'decision.otherFolder': 'Import another folder',
	'decision.otherFolderHint': 'The right book already lies somewhere else in the download folder.',
	'decision.started': 'The import is running again.',
	'release.ready':
		'Waiting in the download folder. Whether it is imported is up to you, in the decision above.',
	'release.loadingNow': 'Downloading right now.',
	'release.replace': 'Download instead',
	'release.replaceRejected': 'Download instead anyway',
	'release.replaceConfirm': 'Replace the downloaded one?',
	'release.replaceHint':
		'The download “{name}” is ready and waiting. Another release replaces it: the download is blocked and removed. A torrent that still has to seed stays in qBittorrent until its seed time is over.'
};
