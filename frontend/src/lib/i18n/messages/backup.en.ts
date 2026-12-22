import type { backupDe } from './backup.de';

/** Backup and move with one click (UP-23). */
export const backupEn: Record<keyof typeof backupDe, string> = {
	'system.backups.label.export': 'For a move package',
	'system.backups.label.uploaded': 'Uploaded',
	'system.backups.restoreNow': 'Restore and restart',
	'system.backups.restoreHintRestart':
		'The current state is backed up first. AudioARR restarts briefly for it.',

	'system.backups.package': 'Move package',
	'system.backups.package.title': 'Download move package',
	'system.backups.package.help':
		'A fresh backup with all settings, tokens, wishes and the history, encrypted with a password. AudioARR does not store the password: without it the package cannot be opened.',
	'system.backups.package.password': 'Password for the package',
	'system.backups.package.passwordRepeat': 'Repeat password',
	'system.backups.package.passwordRules': 'At least {count} characters.',
	'system.backups.package.mismatch': 'The two passwords differ.',
	'system.backups.package.submit': 'Download',
	'system.backups.package.working': 'Packing …',
	'system.backups.package.done':
		'{name} has been downloaded. On the new host, choose “Take over from another AudioARR” at the first start.',

	'system.backups.upload': 'Upload',
	'system.backups.upload.title': 'Upload a backup',
	'system.backups.upload.help':
		'A move package (.audioarr) or a full backup (.tar) from /config/backups of another AudioARR.',
	'system.backups.upload.file': 'File',
	'system.backups.upload.password': 'Password of the move package',
	'system.backups.upload.restore': 'Restore right away and restart',
	'system.backups.upload.submit': 'Upload',
	'system.backups.upload.working': 'Uploading and checking …',
	'system.backups.upload.done': 'Uploaded as {name}. Restore it from the list below.',
	'system.backups.cancel': 'Cancel',

	'system.restart': 'Restart now',
	'system.restart.help':
		'Stops AudioARR and starts it again in the same container. Running jobs get five seconds, and whoever is signed in stays signed in.',
	'system.restart.confirm': 'Yes, restart',
	'system.restart.keep': 'Not now',
	'system.restart.unavailable': 'The way AudioARR runs here, it cannot restart itself.',
	'system.restart.working': 'AudioARR is restarting …',
	'system.restart.timeout':
		'AudioARR is not back after three minutes. Please look at the log of the container.',
	'system.backups.pendingRestart': '{name} is restored at the next start.',

	'system.restored.title': 'Backup restored',
	'system.restored.body':
		'{name} has been restored. The previous state is in {safety}. After a move: check the addresses of Prowlarr, qBittorrent and Audiobookshelf and the folders. The health checks are running again for this.',
	'system.restored.bodyNoSafety':
		'{name} has been restored. After a move: check the addresses of Prowlarr, qBittorrent and Audiobookshelf and the folders. The health checks are running again for this.',
	'system.restored.failedTitle': 'Restore failed',
	'system.restored.failed':
		'{name} could not be restored, AudioARR keeps running with the state it had: {error}',
	'system.restored.connections': 'Connections',
	'system.restored.library': 'Library',
	'system.restored.dismiss': 'Close',

	'auth.takeover.switch': 'Take over from another AudioARR',
	'auth.takeover.back': 'Create a new account instead',
	'auth.takeover.title': 'Take over from another AudioARR',
	'auth.takeover.intro':
		'Upload the move package from the old host. AudioARR takes over all settings, accounts, wishes and the history and restarts. Then log in as you did there.',
	'auth.takeover.file': 'Move package or backup',
	'auth.takeover.password': 'Password of the move package',
	'auth.takeover.submit': 'Take over',
	'auth.takeover.working': 'Uploading and restoring …',
	'auth.takeover.restarting': 'Taken over. AudioARR is restarting …',
	'auth.takeover.manualRestart':
		'Taken over. Restart the container now, then log in with the account of the old host.'
};
