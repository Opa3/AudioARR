import { describe, expect, it } from 'vitest';
import type { WishStatus } from '#lib/api/catalog.ts';
import type { Question } from '#lib/api/questions.ts';
import type { RequestHint, RequestProgress, RequestStage, Wish } from '#lib/api/wishes.ts';
import { translate, type MessageKey, type Params } from '#lib/i18n/translate.ts';
import {
	portalState,
	portalSteps,
	requestHint,
	stateWord,
	volumeWords,
	wishAsks,
	type Standing
} from './state.ts';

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

/** Word, colour and the sentence under it, as the person reads them. */
function read(standing: Standing | null) {
	if (!standing) return null;
	return {
		word: stateWord(standing, t),
		dot: standing.dot,
		hint: standing.hint ? t(standing.hint) : null
	};
}

const ON_THE_WAY = 'Wir melden uns, sobald du es hören kannst.';
const ADMIN = 'Ein Admin schaut sich das an.';

describe('portalState by status', () => {
	const cases: [WishStatus, string, string, string | null][] = [
		['awaiting_approval', 'Wartet auf Freigabe', 'info', ON_THE_WAY],
		['pending', 'Wird besorgt', 'info', ON_THE_WAY],
		['searching', 'Wird besorgt', 'info', ON_THE_WAY],
		['downloading', 'Wird besorgt', 'info', ON_THE_WAY],
		['importing', 'Wird besorgt', 'info', ON_THE_WAY],
		['converting', 'Wird besorgt', 'info', ON_THE_WAY],
		[
			'not_found',
			'Noch nicht gefunden',
			'info',
			'Wir suchen jeden Tag weiter, du musst nichts tun.'
		],
		['needs_attention', 'Wird besorgt', 'info', ADMIN],
		['failed', 'Wird besorgt', 'info', ADMIN],
		['fulfilled', 'Bereit zum Hören', 'ok', 'Öffnet die App Audiobookshelf.'],
		['rejected', 'Geht gerade nicht', 'faint', null],
		['cancelled', 'Nicht mehr angefragt', 'faint', null]
	];

	it.each(cases)('words %s', (status, word, dot, hint) => {
		expect(read(portalState({ status }, 'de'))).toEqual({ word, dot, hint });
	});
});

describe('portalState by progress', () => {
	const stages: [RequestStage, string, string][] = [
		['awaiting_approval', 'Wartet auf Freigabe', 'info'],
		['searching', 'Wird besorgt', 'info'],
		['downloading', 'Wird besorgt', 'info'],
		['importing', 'Wird besorgt', 'info'],
		['converting', 'Wird besorgt', 'info'],
		['available', 'Bereit zum Hören', 'ok'],
		['rejected', 'Geht gerade nicht', 'faint'],
		['cancelled', 'Nicht mehr angefragt', 'faint']
	];

	it.each(stages)('words the stage %s', (stage, word, dot) => {
		const shown = read(portalState({ progress: progress({ stage }) }, 'de'));
		expect(shown?.word).toBe(word);
		expect(shown?.dot).toBe(dot);
	});

	const hints: [RequestHint, string, string][] = [
		['not_found', 'Noch nicht gefunden', 'Wir suchen jeden Tag weiter, du musst nichts tun.'],
		['stalled', 'Wird besorgt', 'Das dauert gerade etwas länger, du musst nichts tun.'],
		['admin_checking', 'Wird besorgt', ADMIN],
		['failed', 'Wird besorgt', ADMIN]
	];

	it.each(hints)('words the hint %s without red', (hint, word, sentence) => {
		const shown = read(portalState({ progress: progress({ hint }) }, 'de'));
		expect(shown).toEqual({ word, dot: 'info', hint: sentence });
	});

	it('names the release day of an announced book', () => {
		const shown = portalState(
			{
				status: 'pending',
				progress: progress({ hint: 'waiting_for_release', release_date: '2027-03-04' })
			},
			'de'
		);
		expect(shown?.state).toBe('release');
		expect(read(shown)?.word).toBe('Erscheint am 04.03.2027');
		expect(shown?.dot).toBe('info');
	});

	it('says only that it is on its way when the release day is unknown', () => {
		const shown = portalState({ progress: progress({ hint: 'waiting_for_release' }) }, 'de');
		expect(read(shown)?.word).toBe('Wird besorgt');
	});

	it('takes the stage before the status', () => {
		const shown = portalState(
			{ status: 'importing', progress: progress({ stage: 'available' }) },
			'de'
		);
		expect(shown?.state).toBe('ready');
	});

	it('keeps waiting for approval before a hint', () => {
		const shown = portalState(
			{ progress: progress({ stage: 'awaiting_approval', hint: 'waiting_for_release' }) },
			'de'
		);
		expect(shown?.state).toBe('waiting');
	});
});

describe('portalState', () => {
	it('is ready to listen for a book in the library, whatever its request says', () => {
		expect(portalState({ owned: true, status: 'pending' }, 'de')?.state).toBe('ready');
	});

	it('promises nothing in the app for a book the own account does not show yet', () => {
		const locked = portalState({ owned: true, locked: true }, 'de');
		expect(read(locked)).toEqual({ word: 'In der Bibliothek', dot: 'ok', hint: null });
		// Ready all the same: the book offers "Freischalten", the four steps stand at the end.
		expect(locked).toMatchObject({ state: 'ready', step: 3 });
		expect(read(portalState({ owned: true, locked: false }, 'de'))).toEqual({
			word: 'Bereit zum Hören',
			dot: 'ok',
			hint: 'Öffnet die App Audiobookshelf.'
		});
	});

	it('says nothing about a book that can be asked for', () => {
		expect(portalState({}, 'de')).toBeNull();
		expect(portalState({ owned: false, status: null, progress: null }, 'de')).toBeNull();
	});

	it('asks the person only once the data says so, and never for what is ready or ended', () => {
		expect(portalState({ status: 'searching' }, 'de')?.state).toBe('on_the_way');
		const asking = portalState({ status: 'searching', asksYou: true }, 'de');
		expect(read(asking)).toEqual({ word: 'Frage an dich', dot: 'warn', hint: null });
		expect(asking?.step).toBe(2);
		expect(portalState({ status: 'fulfilled', asksYou: true }, 'de')?.state).toBe('ready');
		expect(portalState({ status: 'cancelled', asksYou: true }, 'de')?.state).toBe('cancelled');
		// Waiting for approval, an admin asks instead of turning it down: the step stays 2.
		expect(portalState({ status: 'awaiting_approval', asksYou: true }, 'de')).toMatchObject({
			state: 'question',
			step: 1
		});
	});

	it('asks over a request that is not possible right now, without a step', () => {
		// "Geht gerade nicht" offers to keep the book in mind: a question, on a request that ended.
		const asking = portalState({ status: 'rejected', asksYou: true }, 'de');
		expect(read(asking)).toEqual({ word: 'Frage an dich', dot: 'warn', hint: null });
		expect(asking?.step).toBeNull();
		expect(portalSteps(asking)).toEqual([]);
		// A request that is not possible and asks nothing keeps its calm word.
		expect(read(portalState({ status: 'rejected' }, 'de'))).toEqual({
			word: 'Geht gerade nicht',
			dot: 'faint',
			hint: null
		});
	});

	it('is ready to listen once the request arrived, also while its M4B is being made', () => {
		const shown = portalState(
			{ status: 'fulfilled', progress: progress({ stage: 'converting', percent: 40 }) },
			'de'
		);
		expect(read(shown)).toEqual({
			word: 'Bereit zum Hören',
			dot: 'ok',
			hint: 'Öffnet die App Audiobookshelf.'
		});
	});

	it('waits for the release day where only the status and the book came along', () => {
		for (const status of ['pending', 'searching', 'not_found'] as const) {
			const shown = portalState({ status, releaseDate: '2099-03-04' }, 'de');
			expect(shown?.state).toBe('release');
			expect(read(shown)?.word).toBe('Erscheint am 04.03.2099');
			expect(shown?.step).toBe(2);
		}
	});

	it('never names the placeholder day of a volume that is only planned', () => {
		for (const shown of [
			portalState({ status: 'pending', releaseDate: '2200-01-01' }, 'de'),
			portalState(
				{ progress: progress({ hint: 'waiting_for_release', release_date: '2200-01-01' }) },
				'de'
			)
		]) {
			expect(shown?.state).toBe('release');
			expect(read(shown)?.word).toBe('Noch kein Termin');
		}
	});

	it('keeps its status once the day is past, and waiting for approval before the day', () => {
		expect(portalState({ status: 'searching', releaseDate: '2001-01-01' }, 'de')?.state).toBe(
			'on_the_way'
		);
		expect(portalState({ status: 'not_found', releaseDate: null }, 'de')?.state).toBe('not_found');
		expect(
			portalState({ status: 'awaiting_approval', releaseDate: '2099-03-04' }, 'de')?.state
		).toBe('waiting');
		expect(portalState({ status: 'downloading', releaseDate: '2099-03-04' }, 'de')?.state).toBe(
			'on_the_way'
		);
	});

	it('says not found for a series whose open volumes all found nothing, as its status does', () => {
		const volumes = {
			total: 4,
			available: 1,
			converting: 0,
			importing: 0,
			downloading: 0,
			searching: 3,
			awaiting_approval: 0,
			problems: 0
		};
		const series = progress({ stage: 'searching', hint: null, volumes });
		expect(read(portalState({ status: 'not_found', progress: series }, 'de'))).toEqual(
			read(portalState({ status: 'not_found' }, 'de'))
		);
		expect(portalState({ status: 'searching', progress: series }, 'de')?.state).toBe('on_the_way');
	});

	it('speaks English too', () => {
		const shown = portalState({ status: 'awaiting_approval' }, 'en');
		expect(shown && translate('en', shown.word)).toBe('Waiting for approval');
	});
});

describe('portalSteps', () => {
	const words = (standing: Standing | null) =>
		portalSteps(standing).map((step) => `${t(step.key)}: ${step.state}`);

	it('waits at the admin while approval is open', () => {
		expect(words(portalState({ status: 'awaiting_approval' }, 'de'))).toEqual([
			'Du fragst an: done',
			'Ein Admin gibt frei: now',
			'AudioARR besorgt es: todo',
			'Du hörst es: todo'
		]);
	});

	it('is at AudioARR while it is on its way or not found yet', () => {
		for (const status of ['searching', 'not_found', 'needs_attention'] as const) {
			expect(portalSteps(portalState({ status }, 'de')).map((step) => step.state)).toEqual([
				'done',
				'done',
				'now',
				'todo'
			]);
		}
	});

	it('ends at listening, and has no steps once a request ended', () => {
		expect(portalSteps(portalState({ status: 'fulfilled' }, 'de')).at(-1)?.state).toBe('now');
		expect(portalSteps(portalState({ status: 'rejected' }, 'de'))).toEqual([]);
		expect(portalSteps(portalState({ status: 'cancelled' }, 'de'))).toEqual([]);
		expect(portalSteps(null)).toEqual([]);
	});
});

describe('requestHint', () => {
	const hint = (standing: Standing | null, options?: Parameters<typeof requestHint>[1]) => {
		const key = requestHint(standing, options);
		return key ? t(key) : null;
	};
	const waiting = portalState({ status: 'awaiting_approval' }, 'de');

	it('promises a message while the messages about the request are on or not known', () => {
		expect(hint(waiting)).toBe(ON_THE_WAY);
		expect(hint(waiting, { notify: true })).toBe(ON_THE_WAY);
		expect(hint(waiting, { notify: null })).toBe(ON_THE_WAY);
	});

	it('promises none once the person switched them off', () => {
		const none = 'Du bekommst dazu keine Nachricht.';
		expect(hint(waiting, { notify: false })).toBe(none);
		expect(hint(portalState({ status: 'searching' }, 'de'), { notify: false })).toBe(none);
		const announced = portalState(
			{
				status: 'searching',
				progress: progress({ hint: 'waiting_for_release', release_date: '2099-05-01' })
			},
			'de'
		);
		expect(hint(announced, { notify: false })).toBe(none);
	});

	it('keeps the sentences that promise no message', () => {
		expect(hint(portalState({ status: 'not_found' }, 'de'), { notify: false })).toBe(
			'Wir suchen jeden Tag weiter, du musst nichts tun.'
		);
		expect(hint(portalState({ status: 'needs_attention' }, 'de'), { notify: false })).toBe(
			'Ein Admin schaut sich das an.'
		);
	});

	it('says nothing more once there is something to hear, or once it ended', () => {
		const series = portalState({ status: 'downloading' }, 'de');
		expect(hint(series, { listen: true })).toBeNull();
		expect(hint(series, { listen: true, notify: false })).toBeNull();
		expect(hint(portalState({ status: 'fulfilled' }, 'de'))).toBeNull();
		expect(hint(portalState({ status: 'rejected' }, 'de'))).toBeNull();
		expect(hint(null)).toBeNull();
	});
});

describe('wishAsks', () => {
	const question = (state: Question['state']): Question => ({ state }) as Question;
	const wish = (own: Question | null, volumes: (Question | null)[] = []) =>
		({
			question: own,
			volumes: volumes.map((item) => ({ question: item }))
		}) as unknown as Wish;

	it('hears a hit that says a question waits', () => {
		expect(wishAsks({ id: 1, status: 'searching', mine: true, asks_you: true })).toBe(true);
		expect(wishAsks({ id: 1, status: 'searching', mine: true, asks_you: false })).toBe(false);
		expect(wishAsks({ id: 1, status: 'searching', mine: true })).toBe(false);
		expect(wishAsks(null)).toBe(false);
		expect(wishAsks(undefined)).toBe(false);
	});

	it('hears an open question of the request or of one of its volumes', () => {
		expect(wishAsks(wish(question('open')))).toBe(true);
		expect(wishAsks(wish(null, [null, question('open')]))).toBe(true);
	});

	it('does not count an answered question, whose answer can still change', () => {
		expect(wishAsks(wish(question('answered')))).toBe(false);
		expect(wishAsks(wish(null, [question('answered'), question('withdrawn')]))).toBe(false);
		expect(wishAsks(wish(null))).toBe(false);
	});
});

describe('volumeWords', () => {
	const counts = {
		total: 12,
		available: 3,
		converting: 0,
		importing: 1,
		downloading: 1,
		searching: 2,
		awaiting_approval: 0,
		problems: 1
	};

	it('counts what is ready and what is on its way, problems included', () => {
		expect(volumeWords(counts, t)).toBe('3 von 12 Bänden bereit zum Hören, 5 werden besorgt');
	});

	it('words one volume on its own', () => {
		expect(
			volumeWords(
				{
					...counts,
					importing: 0,
					downloading: 0,
					searching: 1,
					problems: 0,
					awaiting_approval: 1
				},
				t
			)
		).toBe('3 von 12 Bänden bereit zum Hören, 1 wird besorgt, 1 wartet auf Freigabe');
		expect(
			volumeWords(
				{
					...counts,
					importing: 0,
					downloading: 0,
					searching: 0,
					problems: 0,
					awaiting_approval: 4
				},
				t
			)
		).toBe('3 von 12 Bänden bereit zum Hören, 4 warten auf Freigabe');
	});
});
