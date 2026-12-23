import type { InstallInfo, InstallJob, InstallStep } from '#lib/api/system.ts';
import type { MessageKey } from '#lib/i18n/translate.ts';

/*
 * What the card shows about an update that `arr` installs (docs/updates.md). The requests are in
 * `installation.svelte.ts`.
 */

/** In their order. `rollback` comes only if the new version does not run. */
export const INSTALL_STEPS = ['check', 'pull', 'backup', 'start', 'verify'] as const;

export interface StepView {
	step: (typeof INSTALL_STEPS)[number];
	place: 'done' | 'now' | 'next';
}

/**
 * The steps with what is done, under way and still to come. None on the way back. `away`: AudioARR
 * does not answer, so arr has stopped it by now, whatever it said last.
 */
export function stepViews(step: InstallStep | null, away = false): StepView[] {
	const said = step === null ? 0 : (INSTALL_STEPS as readonly string[]).indexOf(step);
	if (said < 0) return [];
	const now = away ? Math.max(said, INSTALL_STEPS.indexOf('backup')) : said;
	return INSTALL_STEPS.map((name, index) => ({
		step: name,
		place: index < now ? 'done' : index === now ? 'now' : 'next'
	}));
}

/** A request waits, or an update runs. `asked`: the id of the request made on this page. */
export function isBusy(info: InstallInfo, asked: string | null = null): boolean {
	if (info.request_id !== null || info.job?.state === 'running') return true;
	// Between "arr took the request" and "arr says something about it" lies a moment.
	return asked !== null && info.available && info.job?.id !== asked;
}

/** The last update, if it did not go well and the version it was for is still to come. */
export function failedJob(info: InstallInfo | null, newer: string[]): InstallJob | null {
	const job = info?.job;
	if (!job || job.state === 'running' || job.state === 'done') return null;
	return newer.includes(job.new) || job.new === '' ? job : null;
}

/** The last update, if it brought the version that runs. */
export function finishedJob(info: InstallInfo | null, current: string): InstallJob | null {
	const job = info?.job;
	return job?.state === 'done' && job.new === current ? job : null;
}

const REASONS = [
	'bad_request',
	'not_installed',
	'github_unreachable',
	'unknown_version',
	'not_newer',
	'custom_image',
	'image_missing',
	'pull_failed',
	'no_space',
	'nas_missing',
	'backup_failed',
	'crashed',
	'not_healthy',
	'start_failed',
	'interrupted'
] as const;

/** Why it did not go well, in words. A newer `arr` may name a reason this version does not know. */
export function reasonKey(code: string): MessageKey {
	const known = REASONS.find((reason) => reason === code);
	return known ? `updates.install.reason.${known}` : 'updates.install.reason.other';
}
