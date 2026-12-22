import { beforeEach, describe, expect, it } from 'vitest';
import type { WishRef } from '#lib/api/catalog.ts';
import type { Question } from '#lib/api/questions.ts';
import type { RecapItem } from '#lib/api/recap.ts';
import { i18n } from '#lib/i18n/index.svelte.ts';
import { translate, type Locale } from '#lib/i18n/translate.ts';
import { storyCard, type StoryCard } from './cards.ts';
import { numberWord, summaryRows } from './summary.ts';

const NOW = Date.parse('2026-11-26T08:30:00Z');

const t =
	(locale: Locale) =>
	(key: Parameters<typeof translate>[1], params?: Parameters<typeof translate>[2]) =>
		translate(locale, key, params);

function item(id: number, change: Partial<RecapItem> & Pick<RecapItem, 'kind'>): RecapItem {
	return {
		key: `${change.kind}:${id}`,
		occurred_at: '2026-11-26T06:00:00Z',
		title: `Buch ${id}`,
		wish: { id, status: 'searching', mine: true },
		book: {
			id,
			title: `Buch ${id}`,
			subtitle: null,
			language: 'de',
			authors: [{ id: 1, name: 'Marc-Uwe Kling' }],
			series: [],
			cover_url: `/covers/${id}.jpg`
		},
		series: null,
		progress: null,
		step: null,
		question: null,
		offer: null,
		...change
	};
}

function question(id: number, change: Partial<Question> = {}): Question {
	return {
		id,
		wish_id: id,
		request_id: id,
		reason: 'abridged_only',
		state: 'open',
		asked_by: 'audioarr',
		asked_by_login: null,
		text: null,
		params: {},
		title: `Buch ${id}`,
		book: null,
		offer: null,
		offer_edition: null,
		answer: null,
		answer_text: null,
		asked_at: '2026-11-26T06:00:00Z',
		answered_at: null,
		reminded: false,
		undo_until: null,
		can_change: false,
		...change
	};
}

function card(
	entry: RecapItem,
	extra: { question?: Question; requested?: WishRef; withdrawn?: boolean } = {},
	locale: Locale = 'de'
): StoryCard {
	return storyCard({
		item: entry,
		question: extra.question ?? entry.question,
		requested: extra.requested ?? null,
		justRequested: false,
		withdrawn: extra.withdrawn ?? false,
		approval: true,
		now: NOW,
		locale,
		translate: t(locale),
		timeZone: 'Europe/Berlin'
	});
}

function offer(id: number, author: string | null): RecapItem {
	const base = item(id, { kind: 'offer', wish: null });
	return {
		...base,
		book: base.book && {
			...base.book,
			authors: author ? [{ id: 2, name: author }] : []
		},
		offer: {
			series: { id: 4, name: 'Reihe', language: 'de', position: null, is_primary: true },
			position: String(id),
			requested: 'Buch 1'
		}
	};
}

beforeEach(() => {
	i18n.locale = 'de';
});

describe('number words', () => {
	it('count in words up to twelve, then in digits', () => {
		expect(numberWord(0, t('de'))).toBe('Keine');
		expect(numberWord(2, t('de'))).toBe('Zwei');
		expect(numberWord(12, t('de'))).toBe('Zwölf');
		expect(numberWord(13, t('de'))).toBe('13');
		expect(numberWord(3, t('en'))).toBe('Three');
	});
});

describe('the rows of the summary', () => {
	it('name one card of a group by its state and its title', () => {
		const rows = summaryRows(
			[
				card(item(1, { kind: 'ready', wish: { id: 1, status: 'fulfilled' } })),
				card(item(2, { kind: 'question', question: question(2) })),
				card(item(3, { kind: 'progress' })),
				card(item(4, { kind: 'not_found', wish: { id: 4, status: 'not_found' } })),
				card(item(5, { kind: 'progress' }), { withdrawn: true })
			],
			{ locale: 'de', translate: t('de') }
		);
		expect(rows.map(({ kind, line, sub }) => ({ kind, line, sub }))).toEqual([
			{ kind: 'ready', line: 'Bereit zum Hören', sub: 'Buch 1' },
			{ kind: 'questions', line: 'Eine Frage an dich', sub: 'In „Meine Hörbücher“' },
			{ kind: 'progress', line: 'Wird besorgt', sub: 'Buch 3' },
			{
				kind: 'not_found',
				line: 'Noch nicht gefunden',
				sub: 'Buch 4 · wir suchen jeden Tag weiter'
			},
			{ kind: 'withdrawn', line: 'Zurückgezogen', sub: 'Buch 5' }
		]);
		expect(rows[0]).toMatchObject({ covers: ['/covers/1.jpg'], keys: ['ready:1'] });
	});

	it('count several cards in words and show three covers at most', () => {
		const ready = [1, 2, 3, 4].map((id) =>
			card(item(id, { kind: 'ready', wish: { id, status: 'fulfilled' } }))
		);
		const [row] = summaryRows(ready, { locale: 'de', translate: t('de') });
		expect(row).toEqual({
			kind: 'ready',
			line: 'Vier Hörbücher bereit zum Hören',
			sub: 'Buch 1, Buch 2, Buch 3, Buch 4',
			covers: ['/covers/1.jpg', '/covers/2.jpg', '/covers/3.jpg'],
			keys: ['ready:1', 'ready:2', 'ready:3', 'ready:4']
		});
	});

	it('say the questions were answered once none is open', () => {
		const answered = (id: number) =>
			card(item(id, { kind: 'question', question: question(id) }), {
				question: question(id, { state: 'answered', answer: 'yes' })
			});
		const done = summaryRows([answered(1), answered(2)], { locale: 'de', translate: t('de') });
		expect(done.map(({ line, sub }) => ({ line, sub }))).toEqual([
			{ line: 'Zwei Fragen beantwortet', sub: 'Danke, wir machen weiter' }
		]);
		const one = summaryRows([answered(1)], { locale: 'de', translate: t('de') });
		expect(one[0].line).toBe('Eine Frage beantwortet');
		const mixed = summaryRows(
			[answered(1), card(item(2, { kind: 'question', question: question(2) }))],
			{ locale: 'de', translate: t('de') }
		);
		expect(mixed.map(({ kind, line }) => ({ kind, line }))).toEqual([
			{ kind: 'questions', line: 'Eine Frage an dich' }
		]);
	});

	it('count the other groups too', () => {
		const rows = summaryRows(
			[
				card(item(1, { kind: 'question', question: question(1) })),
				card(item(2, { kind: 'question', question: question(2) })),
				card(item(3, { kind: 'progress' })),
				card(item(4, { kind: 'progress' })),
				card(item(5, { kind: 'not_found' })),
				card(item(6, { kind: 'not_found' })),
				card(item(7, { kind: 'progress' }), { withdrawn: true }),
				card(item(8, { kind: 'progress' }), { withdrawn: true })
			],
			{ locale: 'de', translate: t('de') }
		);
		expect(rows.map(({ line, sub }) => ({ line, sub }))).toEqual([
			{ line: 'Zwei Fragen an dich', sub: 'In „Meine Hörbücher“' },
			{ line: 'Zwei werden besorgt', sub: 'Buch 3, Buch 4' },
			{ line: 'Zwei noch nicht gefunden', sub: 'Buch 5, Buch 6 · wir suchen jeden Tag weiter' },
			{ line: 'Zwei zurückgezogen', sub: 'Buch 7, Buch 8' }
		]);
	});

	it('give the new volumes one row per author, with where each stands', () => {
		const rows = summaryRows(
			[
				card(offer(1, 'Marc-Uwe Kling')),
				card(offer(2, 'Andy Weir'), { requested: { id: 9, status: 'awaiting_approval' } }),
				card(offer(3, 'Marc-Uwe Kling'), { requested: { id: 10, status: 'searching' } }),
				card(offer(4, null))
			],
			{ locale: 'de', translate: t('de') }
		);
		expect(rows.map(({ kind, line, sub, keys }) => ({ kind, line, sub, keys }))).toEqual([
			{
				kind: 'offer',
				line: 'Neu von Marc-Uwe Kling',
				sub: 'Buch 1 · noch nicht angefragt, Buch 3 · wird besorgt',
				keys: ['offer:1', 'offer:3']
			},
			{
				kind: 'offer',
				line: 'Neu von Andy Weir',
				sub: 'Buch 2 · wartet auf Freigabe',
				keys: ['offer:2']
			},
			{
				kind: 'offer',
				line: 'Neu für dich',
				sub: 'Buch 4 · noch nicht angefragt',
				keys: ['offer:4']
			}
		]);
	});

	it('read in English too', () => {
		const rows = summaryRows(
			[
				card(item(1, { kind: 'ready', wish: { id: 1, status: 'fulfilled' } }), {}, 'en'),
				card(item(2, { kind: 'ready', wish: { id: 2, status: 'fulfilled' } }), {}, 'en'),
				card(offer(3, 'Andy Weir'), { requested: { id: 9, status: 'awaiting_approval' } }, 'en')
			],
			{ locale: 'en', translate: t('en') }
		);
		expect(rows.map(({ line, sub }) => ({ line, sub }))).toEqual([
			{ line: 'Two audiobooks ready to listen', sub: 'Buch 1, Buch 2' },
			{ line: 'New from Andy Weir', sub: 'Buch 3 · waiting for approval' }
		]);
	});

	it('are none without cards', () => {
		expect(summaryRows([], { locale: 'de', translate: t('de') })).toEqual([]);
	});
});
