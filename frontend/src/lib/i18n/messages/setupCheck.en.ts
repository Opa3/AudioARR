import type { setupCheckDe } from './setupCheck.de';

/** The set-up check on the system page ("Check the set-up"). */
export const setupCheckEn: Record<keyof typeof setupCheckDe, string> = {
	'system.setup': 'Check the set-up',
	'system.setup.help':
		'Looks at everything together: connections, categories in the download clients and folders. Changes nothing.',
	'system.setup.run': 'Check now',
	'system.setup.again': 'Check again',
	'system.setup.running': 'Checking …',
	'system.setup.runningHelp':
		'AudioARR asks Prowlarr, Audiobookshelf and the download clients and looks into the folders. This takes up to half a minute.',
	'system.setup.intro':
		'Not checked yet. The button shows whether everything fits together: whether the services answer, whether the category of AudioARR belongs to AudioARR alone and whether the folders are right.',
	'system.setup.allFine': 'Everything fits together.',
	'system.setup.summary': 'Errors: {errors}, warnings: {warnings}.',
	'system.setup.examples': 'For example: {names}',
	'system.setup.area.connections': 'Connections',
	'system.setup.area.categories': 'Categories',
	'system.setup.area.paths': 'Folders and paths'
};
