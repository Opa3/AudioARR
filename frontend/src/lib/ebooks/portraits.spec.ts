import type { CoversAnswer, CoversQuery } from '#lib/api/ebooks.ts';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { forgetPortraits, portraits, seekPortraits } from './portraits.svelte.ts';

const book = (asin: string) => ({
	asin,
	title: `Buch ${asin}`,
	authors: ['Alex Beispiel'],
	series: [{ asin: 'S1', name: 'Die Reihe', position: '1' }]
});

/** Answers in this order; the questions are kept. */
function server(...answers: CoversAnswer[]) {
	const asked: CoversQuery[] = [];
	const ask = (wanted: CoversQuery): Promise<CoversAnswer> => {
		asked.push(wanted);
		const answer = answers.shift();
		return answer ? Promise.resolve(answer) : Promise.reject(new Error('nothing left'));
	};
	return { ask, asked };
}

const cover = (name: string) => `https://covers.example.com/${name}.jpg`;

beforeEach(() => {
	vi.useFakeTimers();
	forgetPortraits();
});
afterEach(() => {
	vi.useRealTimers();
});

describe('seekPortraits', () => {
	it('asks again only for the books whose cover is still looked for', async () => {
		const { ask, asked } = server(
			{ covers: [cover('a'), null], pending: true },
			{ covers: [cover('b')], pending: false }
		);

		seekPortraits({ books: [book('A'), book('B')], language: 'de', query: 'reihe' }, ask);
		await vi.advanceTimersByTimeAsync(0);
		expect(portraits.of('A')).toBe(cover('a'));
		expect(portraits.of('B')).toBeNull();

		await vi.advanceTimersByTimeAsync(10_000);
		expect(portraits.of('B')).toBe(cover('b'));
		expect(asked.map((wanted) => wanted.books.map((item) => item.title))).toEqual([
			['Buch A', 'Buch B'],
			['Buch B']
		]);
		expect(asked[0]).toMatchObject({ language: 'de', query: 'reihe' });
		expect(asked[0].books[0].series).toBe('Die Reihe');
	});

	it('does not ask twice for a book without an upright cover', async () => {
		const { ask, asked } = server({ covers: [null], pending: false });

		seekPortraits({ books: [book('A')], language: 'de' }, ask);
		await vi.advanceTimersByTimeAsync(0);
		seekPortraits({ books: [book('A')], language: 'de' }, ask);
		await vi.advanceTimersByTimeAsync(60_000);

		expect(asked).toHaveLength(1);
		expect(asked[0].query).toBeUndefined();
	});

	it('stops when the page shows other books', async () => {
		const { ask, asked } = server(
			{ covers: [null], pending: true },
			{ covers: [cover('a')], pending: false }
		);

		const stop = seekPortraits({ books: [book('A')], language: 'de' }, ask);
		await vi.advanceTimersByTimeAsync(0);
		stop();
		await vi.advanceTimersByTimeAsync(60_000);

		expect(asked).toHaveLength(1);
	});

	it('leaves the square covers alone when the server does not answer', async () => {
		const { ask, asked } = server();

		seekPortraits({ books: [book('A')], language: 'de' }, ask);
		await vi.advanceTimersByTimeAsync(60_000);

		expect(asked).toHaveLength(1);
		expect(portraits.of('A')).toBeNull();
	});
});
