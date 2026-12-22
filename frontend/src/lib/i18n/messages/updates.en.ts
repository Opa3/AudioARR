/** Texts of the hint for new versions (docs/updates.md), spread into `en.ts`. */
export const updatesEn = {
	'updates.title': 'Updates',
	'updates.text': 'Whether a newer version of AudioARR exists, with what is new.',
	'updates.settings': 'Settings',
	'updates.check': 'Check now',
	'updates.checking': 'Checking …',
	'updates.failed': 'The updates could not be looked up.',
	'updates.badge': '{version} is out',
	'updates.nav': 'Update {version}',
	'updates.nav.title': 'AudioARR {version} is out. Shows what is new.',

	'updates.off.title': 'The update hint is off',
	'updates.off.text':
		'AudioARR then does not ask GitHub. Switch it on in Settings under Connections.',

	'updates.status.needs_token':
		'GitHub does not show the repository. If it is private, AudioARR needs a token that may read it.',
	'updates.status.token_rejected':
		'GitHub refused the token. It is wrong, expired or may not read this repository.',
	'updates.status.rate_limited':
		'GitHub is not taking requests right now (limit reached). Check again later or enter a token.',
	'updates.status.unreachable': 'GitHub cannot be reached from AudioARR.',
	'updates.status.invalid': 'GitHub answered in a way AudioARR does not understand.',

	'updates.upToDate': 'AudioARR is up to date ({version}).',
	'updates.checked': 'Checked {when}',
	'updates.unknownVersion':
		'The running version ({version}) is not a release version, so nothing is compared. Newest version on GitHub: {latest}.',

	'updates.available': 'AudioARR {version} is out',
	'updates.installed': 'Installed is {version}',
	'updates.published': 'published {when}',

	'updates.how.title': 'How to update',
	'updates.how.compose': 'In the compose entry of {service}, set this line:',
	'updates.how.composeLabel': 'Line for the compose entry',
	'updates.how.start': 'Then restart it (YAMS):',
	'updates.how.startLabel': 'Command to start it',
	'updates.how.docker': 'Without YAMS: {command}',
	'updates.how.note':
		'On start AudioARR makes a copy of the database before any change to it. What changed is listed below.',
	'updates.changes': 'What is new',
	'updates.noNotes': 'This version has no description.',
	'updates.openRelease': 'View on GitHub',

	'updates.copy': 'Copy',
	'updates.copied': 'Copied',
	'updates.copySelected': 'Selected, copy with Ctrl+C',

	'settings.updates.title': 'Update hint',
	'settings.updates.description':
		'AudioARR asks GitHub whether a newer version exists and shows it in the top bar and on the System page, with what is new and the line for the compose entry. Nothing is installed.',
	'settings.updates.enabled': 'Point out new versions',
	'settings.updates.enabledHelp':
		'Off: AudioARR does not ask GitHub. On: at most every six hours; "Check now" on the System page asks at once.',
	'settings.updates.token': 'GitHub token (optional)',
	'settings.updates.tokenHelp':
		'A public repository needs none. Only for a private one: on GitHub under Settings → Developer settings → Fine-grained tokens, create one for that repository only, with the permission "Contents: Read-only". It goes to api.github.com only.'
} as const;
