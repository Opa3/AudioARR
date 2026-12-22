import type { reportsDe } from './reports.de';

/** Problem reports (AP-174). */
export const reportsEn: Record<keyof typeof reportsDe, string> = {
	'nav.reports': 'Reports',

	'reports.title': 'Problem reports',
	'reports.ownTitle': 'My reports',
	'reports.intro':
		'Problems with books in the library. Answers go to the person who reported them.',
	'reports.ownIntro':
		'Problems you reported. You can report one on the page of a request once the book is there.',
	'reports.filter.label': 'Show reports',
	'reports.filter.open': 'Open',
	'reports.filter.resolved': 'Resolved',
	'reports.filter.all': 'All',
	'reports.filter.mine': 'Only mine',
	'reports.empty.open': 'No open reports.',
	'reports.empty.resolved': 'Nothing resolved yet.',
	'reports.empty.all': 'No reports yet.',

	'history.event.reportCreated': 'Problem reported',
	'history.event.reportReplied': 'Answer to a report',
	'history.event.reportCommented': 'Message on a report',
	'history.event.reportResolved': 'Report resolved',
	'history.event.reportReopened': 'Report reopened',
	'history.event.reportSearchAgain': 'Searched again after a report',

	'report.title': 'Report',
	'report.reason.broken_file': 'Broken file',
	'report.reason.chapters': 'Chapters missing or wrong',
	'report.reason.quality': 'Poor quality',
	'report.reason.wrong_book': 'Wrong book',
	'report.reason.wrong_language': 'Wrong language',
	'report.reason.other': 'Something else',
	'report.status.open': 'Open',
	'report.status.resolved': 'Resolved',
	'report.reported': 'Reported {when}',
	'report.reportedBy': 'by {name}',
	'report.resolvedInfo': 'Resolved {when} by {name}',
	'report.resolvedAt': 'Resolved {when}',
	'report.messageCount': 'Messages: {count}',
	'report.bookGone': 'The book is no longer in AudioARR.',
	'report.request': 'Open the request',
	'report.replacement': 'A replacement is being searched for.',
	'report.replacementLink': 'Open the replacement request',

	'report.button': 'Report a problem',
	'report.form.title': 'Report a problem with this book',
	'report.form.reason': 'What is wrong?',
	'report.form.text': 'Description (optional)',
	'report.form.placeholder': 'For example: from chapter 12 on there is only noise.',
	'report.form.send': 'Report',
	'report.form.cancel': 'Cancel',
	'report.form.already': 'Already reported:',

	'report.conversation': 'Conversation',
	'report.noMessages': 'No answer yet.',
	'report.system': 'AudioARR',
	'report.adminBadge': 'Admin',
	'report.anAdmin': 'An admin',
	'report.reply.label': 'Answer',
	'report.reply.placeholder': 'Write an answer …',
	'report.reply.send': 'Send',
	'report.resolve': 'Resolved',
	'report.resolveWithReply': 'Send and resolve',
	'report.reopen': 'Reopen',
	'report.searchAgain': 'Search again',
	'report.searchAgainHelp':
		'Blocks the release the book came from and looks for another one. It replaces the folder in the library, even if it is not better.',
	'report.searchAgainConfirm': 'Block and search again',
	'report.searchAgainCancel': 'Better not'
};
