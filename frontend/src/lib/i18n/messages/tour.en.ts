import type { tourDe } from './tour.de';

export const tourEn: Record<keyof typeof tourDe, string> = {
	'tour.label': 'Introduction',
	'tour.progress': 'Step {step} of {total}',
	'tour.start': 'Let’s go',
	'tour.next': 'Next',
	'tour.back': 'Back',
	'tour.skip': 'Skip',
	'tour.finish': 'Done',
	'tour.close': 'Close the introduction',
	'tour.setup.appLanguage': 'Language of the app',
	'tour.setup.problem': 'That was not saved. Please try again in a moment.',

	'intro.welcome.title': 'Welcome to AudioARR.',
	'intro.welcome.text':
		'Two questions, then off you go. You can change everything later in your profile.',
	'intro.welcome.look': 'How should AudioARR look?',
	'intro.welcome.languages': 'Which language do you listen in?',
	'intro.steps.title': 'Four steps to your audiobook.',
	'intro.steps.ask': 'Pick an audiobook and press “Request”.',
	'intro.steps.fetch': 'You don’t have to do anything.',
	'intro.steps.listen': 'You get a message and listen in the Audiobookshelf app.',
	'intro.next': 'Next',
	'intro.back': 'Back',
	'intro.start': 'Let’s go',
	'intro.done': 'Done',
	'intro.close': 'Close',

	'tip.understood': 'Got it',
	'tip.news.title': 'New since your last visit',
	'tip.news.touch': 'Tap a picture.',
	'tip.news.click': 'Click a picture.',
	'tip.news.runs': 'The news then moves on by itself.',
	'tip.news.turnTouch': 'Tap right: next, tap left: back.',
	'tip.news.turnArrows': 'Use the arrows to page through.',
	'tip.news.turnMouse': 'A click on the right side goes on, on the left side back.',
	'tip.ask.title': 'Request here',
	'tip.ask.text': 'Requested by mistake? You can undo it for 6\u00a0seconds afterwards.',
	'tip.mine.title': 'It’s here now',
	'tip.mine.text': 'In “My audiobooks” you can see how far your requests are.',

	'tour.admin.welcome.title': 'Welcome to the admin area',
	'tour.admin.welcome.text':
		'This is where you run AudioARR: wishes, downloads, the library and who may do what. Choose language and theme, then the introduction shows you the most important pages.',
	'tour.admin.overview.title': 'Overview',
	'tour.admin.overview.text':
		'The admin area starts here: what waits for you, what is running, whether the services answer and what came into the library last.',
	'tour.admin.settings.title': 'First: the connections',
	'tour.admin.settings.text':
		'AudioARR needs Audiobookshelf, Prowlarr and a download client. Enter them here and check each with its connection test. The other tabs cover library, quality, search, AI, sign-in, roles and notifications.',
	'tour.admin.library.title': 'Library',
	'tour.admin.library.text':
		'Everything AudioARR knows, by author or by book, each one present, wished for or missing. “Gaps” shows series with missing volumes.',
	'tour.admin.review.title': 'Check the library',
	'tour.admin.review.text':
		'“Check and re-sort the library” finds folders in the wrong place and proposes the right one. In swipe mode you approve the moves card by card. Books in several parts can be converted to M4B from here.',
	'tour.admin.wishes.title': 'Wishes',
	'tour.admin.wishes.text':
		'“Add a wish” searches the catalogue for a book or a series. Below are all wishes with their state, the most urgent first. The tabs show what waits for approval, what is running and where you have to step in.',
	'tour.admin.wishes.textApprove':
		'Here are the requests that wait for approval, and all wishes with their state. The number next to “Wishes” shows how many are waiting.',
	'tour.admin.activity.title': 'Activity',
	'tour.admin.activity.text':
		'Running downloads, imports and the history. If an import needs a decision from you, it is here.',
	'tour.admin.users.title': 'Users',
	'tour.admin.users.text':
		'Who has signed in, with role, limits and linked Audiobookshelf account. Single permissions and limits are changed per user.',
	'tour.admin.system.title': 'System',
	'tour.admin.system.text':
		'State of the connections, background tasks, backups and the log. If something is stuck, look here first.',
	'tour.admin.more.title': 'Also',
	'tour.admin.more.text':
		'Reports: problems users report about an audiobook. Lists: Goodreads, Hardcover and Audible lists as wishes. Calendar: upcoming volumes. Statistics: numbers about the library and listening.',
	'tour.admin.requestApp.title': 'What your users see',
	'tour.admin.requestApp.text':
		'The request app is the interface for everyone else: discover, search, request. It has an introduction of its own.',
	'tour.admin.done.title': 'That’s it',
	'tour.admin.done.text':
		'You can start this introduction again at any time: here in your account menu, next to language, theme and logout.'
};
