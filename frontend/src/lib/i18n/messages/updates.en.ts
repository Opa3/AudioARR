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

	'updates.install.button': 'Update now',
	'updates.install.again': 'Try again',
	'updates.install.explain':
		'arr loads the new version, copies the settings and restarts AudioARR. That usually takes a few minutes, and AudioARR cannot be reached for a moment. If the new version does not run, the old one comes back with the settings from before.',
	'updates.install.confirm': 'Update to {version}',
	'updates.install.keep': 'Not now',
	'updates.install.byHand': 'Or on the server: {command}',
	'updates.install.working': 'Updating AudioARR to {version}',
	'updates.install.goingBack':
		'The new version does not run. arr is bringing back {old} and the settings from before.',
	'updates.install.step.check': 'Check the version',
	'updates.install.step.pull': 'Load the new version',
	'updates.install.step.backup': 'Stop and copy the settings',
	'updates.install.step.start': 'Start the new version',
	'updates.install.step.verify': 'Wait until it runs',
	'updates.install.stay': 'You can close this page, the update goes on at the server.',
	'updates.install.away':
		'AudioARR cannot be reached right now, that is part of it. The page loads again as soon as it is back.',
	'updates.install.slowStart':
		'arr has not answered yet. On the server, "sudo arr updater" shows whether it is listening.',
	'updates.install.slowReturn':
		'This is taking unusually long. On the server, "sudo arr updater" shows how far it is.',
	'updates.install.withdraw': 'Take the request back',
	'updates.install.done': 'Updated from {old} to {version}, {when}',
	'updates.install.failed': 'The update to {version} did not work. Nothing was changed.',
	'updates.install.rolled_back':
		'The update to {version} did not work. {old} is running again, with the settings from before.',
	'updates.install.broken':
		'The update to {version} did not work, and {old} did not come back cleanly.',
	'updates.install.brokenHelp': 'Please look on the server: sudo arr logs {service}',
	'updates.install.detail': 'Show the message',
	'updates.install.reason.bad_request': 'arr could not read the request.',
	'updates.install.reason.not_installed': 'arr has not installed AudioARR on this server.',
	'updates.install.reason.github_unreachable': 'GitHub could not be reached from the server.',
	'updates.install.reason.unknown_version': 'GitHub does not know this version.',
	'updates.install.reason.not_newer': 'This version is not newer than the installed one.',
	'updates.install.reason.custom_image':
		'The image is set in compose.custom.yaml or .env, so arr does not change it.',
	'updates.install.reason.image_missing':
		'The image of this version does not exist yet. Right after a release that takes a while; try again later.',
	'updates.install.reason.pull_failed': 'The image could not be loaded.',
	'updates.install.reason.no_space': 'The server has too little free space for the copy.',
	'updates.install.reason.nas_missing': 'The media folder on the NAS is not mounted on the server.',
	'updates.install.reason.backup_failed': 'The settings could not be copied.',
	'updates.install.reason.crashed': 'The new version crashed on start.',
	'updates.install.reason.not_healthy': 'The new version did not answer in time.',
	'updates.install.reason.start_failed': 'Docker could not start the new version.',
	'updates.install.reason.interrupted': 'The update was cut off in the middle.',
	'updates.install.reason.other': 'On the server, "sudo arr updater" shows the reason.',

	'updates.copy': 'Copy',
	'updates.copied': 'Copied',
	'updates.copySelected': 'Selected, copy with Ctrl+C',

	'settings.updates.title': 'Update hint',
	'settings.updates.description':
		'AudioARR asks GitHub whether a newer version exists and shows it in the top bar and on the System page, with what is new and the line for the compose entry. Nothing is installed by itself.',
	'settings.updates.enabled': 'Point out new versions',
	'settings.updates.enabledHelp':
		'Off: AudioARR does not ask GitHub. On: at most every six hours; "Check now" on the System page asks at once.',
	'settings.updates.token': 'GitHub token (optional)',
	'settings.updates.tokenHelp':
		'A public repository needs none. Only for a private one: on GitHub under Settings → Developer settings → Fine-grained tokens, create one for that repository only, with the permission "Contents: Read-only". It goes to api.github.com only.'
} as const;
