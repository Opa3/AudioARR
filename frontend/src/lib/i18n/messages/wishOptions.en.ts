import type { wishOptionsDe } from './wishOptions.de';

export const wishOptionsEn: Record<keyof typeof wishOptionsDe, string> = {
	'wish.options.label': 'Choices',
	'wish.options.unabridged': 'Unabridged only',
	'wish.options.abridged': 'Abridged only',
	'wish.options.any': 'Abridged or unabridged',
	'wish.options.narrator': 'Narrator: {name}',
	'wish.options.onlyLanguage': '{language} only',
	'wish.options.elseLanguage': 'Else {language}',
	'wish.options.note': 'Note',

	'wish.change.version': 'Version',
	'wish.change.narrator': 'Narrator',
	'wish.change.noRule': 'No preference'
};
