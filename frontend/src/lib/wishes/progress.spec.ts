import { describe, expect, it } from 'vitest';
import type { RequestProgress } from '#lib/api/wishes.ts';
import { translate } from '#lib/i18n/translate.ts';
import type { MessageKey, Params } from '#lib/i18n/translate.ts';
import { barFraction, hintText, requestSteps, stageTone, volumeSummary } from './progress';

const t = (key: MessageKey, params?: Params) => translate('de', key, params);

function progress(values: Partial<RequestProgress>): RequestProgress {
	return {
		stage: 'searching',
		hint: null,
		percent: null,
		eta_seconds: null,
		next_search_at: null,
		release_date: null,
		library_url: null,
		volumes: null,
		...values
	};
}

describe('requestSteps', () => {
	it('marks the stages before the current one as done', () => {
		expect(requestSteps(progress({ stage: 'downloading', percent: 40 }))).toEqual([
			{ stage: 'searching', state: 'done' },
			{ stage: 'downloading', state: 'current' },
			{ stage: 'importing', state: 'todo' },
			{ stage: 'available', state: 'todo' }
		]);
	});

	it('shows approval and M4B only when they apply', () => {
		const waiting = requestSteps(progress({ stage: 'awaiting_approval' }));
		expect(waiting[0]).toEqual({ stage: 'awaiting_approval', state: 'current' });
		const converting = requestSteps(progress({ stage: 'converting' })).map((step) => step.stage);
		expect(converting).toEqual([
			'searching',
			'downloading',
			'importing',
			'converting',
			'available'
		]);
	});

	it('ends with available done, and has no steps once rejected', () => {
		expect(requestSteps(progress({ stage: 'available' })).at(-1)).toEqual({
			stage: 'available',
			state: 'done'
		});
		expect(requestSteps(progress({ stage: 'rejected' }))).toEqual([]);
	});
});

describe('hintText', () => {
	const now = new Date('2026-11-19T10:00:00Z');

	it('says when the search looks again', () => {
		const text = hintText(
			progress({ hint: 'not_found', next_search_at: '2026-11-19T13:00:00Z' }),
			t,
			'de',
			now
		);
		expect(text).toBe('Noch kein passendes Release gefunden. Nächste Suche in 3 Stunden.');
		expect(hintText(progress({ hint: 'not_found' }), t, 'de', now)).toContain('bald');
	});

	it('explains problems without details', () => {
		expect(hintText(progress({ hint: 'admin_checking' }), t, 'de')).toBe(
			'Ein Admin schaut sich das an.'
		);
		expect(hintText(progress({}), t, 'de')).toBeNull();
	});
});

describe('volumeSummary', () => {
	it('counts what is available and what runs', () => {
		const volumes = {
			total: 12,
			available: 5,
			converting: 0,
			importing: 0,
			downloading: 2,
			searching: 0,
			awaiting_approval: 0,
			problems: 1
		};
		expect(volumeSummary(volumes, t)).toBe(
			'5 von 12 Bänden verfügbar, 2 im Download, 1 mit Problem'
		);
	});
});

describe('bar and tone', () => {
	it('uses the percent, the share of volumes, or nothing', () => {
		expect(barFraction(progress({ stage: 'downloading', percent: 42 }))).toBe(0.42);
		expect(barFraction(progress({ stage: 'available', percent: 100 }))).toBeNull();
		expect(barFraction(progress({ stage: 'importing' }))).toBeNull();
	});

	it('colors problems', () => {
		expect(stageTone(progress({ stage: 'importing', hint: 'failed' }))).toBe('danger');
		expect(stageTone(progress({ stage: 'available' }))).toBe('ok');
	});
});
