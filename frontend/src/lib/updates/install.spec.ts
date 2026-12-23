import { describe, expect, it } from 'vitest';
import type { InstallInfo, InstallJob } from '#lib/api/system.ts';
import { updatesDe } from '#lib/i18n/messages/updates.de.ts';
import { updatesEn } from '#lib/i18n/messages/updates.en.ts';
import { failedJob, finishedJob, isBusy, reasonKey, stepViews } from './install.ts';

function job(change: Partial<InstallJob> = {}): InstallJob {
	return {
		id: 'request-1',
		old: '0.16.0',
		new: '0.17.0',
		state: 'running',
		step: 'pull',
		code: '',
		detail: '',
		started_at: null,
		finished_at: null,
		...change
	};
}

function info(change: Partial<InstallInfo> = {}): InstallInfo {
	return { available: true, request_id: null, requested_at: null, job: null, ...change };
}

describe('stepViews', () => {
	it('says what is done, under way and to come', () => {
		expect(stepViews('backup').map((view) => view.place)).toEqual([
			'done',
			'done',
			'now',
			'next',
			'next'
		]);
		expect(stepViews(null).map((view) => view.place)).toEqual([
			'now',
			'next',
			'next',
			'next',
			'next'
		]);
	});

	it('knows that the app has been stopped when it does not answer', () => {
		const now = (step: 'pull' | 'start') =>
			stepViews(step, true).find((view) => view.place === 'now')?.step;
		expect(now('pull')).toBe('backup');
		expect(now('start')).toBe('start');
	});

	it('shows no steps on the way back', () => {
		expect(stepViews('rollback')).toEqual([]);
	});
});

describe('isBusy', () => {
	it('is busy while a request waits or an update runs', () => {
		expect(isBusy(info())).toBe(false);
		expect(isBusy(info({ request_id: 'request-1' }))).toBe(true);
		expect(isBusy(info({ job: job() }))).toBe(true);
		expect(isBusy(info({ job: job({ state: 'done' }) }))).toBe(false);
	});

	it('bridges the moment after arr took the request', () => {
		const earlier = info({ job: job({ id: 'request-0', state: 'failed' }) });
		expect(isBusy(earlier, 'request-1')).toBe(true);
		expect(isBusy(info({ job: job({ state: 'failed' }) }), 'request-1')).toBe(false);
	});

	it('does not wait for an arr that was switched off', () => {
		expect(isBusy(info({ available: false }), 'request-1')).toBe(false);
	});
});

describe('the last update', () => {
	it('tells of a failure until the version is there or replaced', () => {
		const broken = info({ job: job({ state: 'rolled_back', code: 'crashed' }) });
		expect(failedJob(broken, ['0.17.0'])?.code).toBe('crashed');
		expect(failedJob(broken, ['0.18.0'])).toBeNull();
		expect(failedJob(info({ job: job() }), ['0.17.0'])).toBeNull();
		expect(failedJob(null, ['0.17.0'])).toBeNull();
		expect(failedJob(info({ job: job({ state: 'failed', new: '' }) }), [])).not.toBeNull();
	});

	it('tells of a success while that version runs', () => {
		const done = info({ job: job({ state: 'done' }) });
		expect(finishedJob(done, '0.17.0')?.old).toBe('0.16.0');
		expect(finishedJob(done, '0.18.0')).toBeNull();
	});
});

describe('reasonKey', () => {
	it('has words for every reason arr knows, and for one it learns later', () => {
		// The keys of WORDS in src/arrcli/safeupdate.py (Opa3/arr).
		const codes =
			'bad_request not_installed github_unreachable unknown_version not_newer custom_image ' +
			'image_missing pull_failed no_space nas_missing backup_failed crashed not_healthy ' +
			'start_failed interrupted';
		for (const code of codes.split(' ')) {
			const key = reasonKey(code);
			expect(key).toBe(`updates.install.reason.${code}`);
			expect(updatesDe).toHaveProperty([key]);
			expect(updatesEn).toHaveProperty([key]);
		}
		expect(reasonKey('something_new')).toBe('updates.install.reason.other');
		expect(reasonKey('')).toBe('updates.install.reason.other');
	});
});
