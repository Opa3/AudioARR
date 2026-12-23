import type { Ebook } from '#lib/api/ebooks.ts';
import { describe, expect, it } from 'vitest';
import { myEbooks, readableSince } from './mine.ts';

const NOW = Date.parse('2026-03-01T12:00:00Z');

const ebook = (id: number, changes: Partial<Ebook>): Ebook => ({
	id,
	title: `Buch ${id}`,
	authors: ['Alex Beispiel'],
	series: null,
	series_position: null,
	language: 'de',
	year: null,
	cover_url: null,
	portrait_url: null,
	library_url: null,
	asin: null,
	status: 'searching',
	status_message: null,
	progress: null,
	eta_seconds: null,
	size_bytes: null,
	file_format: null,
	requested_by: 'alex',
	followers: [],
	created_at: '2026-02-01T00:00:00Z',
	done_at: null,
	ready_at: null,
	actions: [],
	...changes
});

const ids = (list: Ebook[]) => list.map((item) => item.id);

describe('myEbooks', () => {
	it('puts every request into one group', () => {
		const groups = myEbooks(
			[
				ebook(1, { status: 'awaiting_approval' }),
				ebook(2, { status: 'failed', created_at: '2026-02-10T00:00:00Z' }),
				ebook(3, { status: 'done', done_at: '2026-02-20T00:00:00Z' }),
				ebook(4, {
					status: 'done',
					done_at: '2026-02-19T00:00:00Z',
					ready_at: '2026-02-21T00:00:00Z'
				}),
				ebook(5, { status: 'done', done_at: '2026-01-02T00:00:00Z' }),
				ebook(6, { status: 'rejected' }),
				ebook(7, { status: 'cancelled', created_at: '2026-01-01T00:00:00Z' })
			],
			NOW
		);

		expect(ids(groups.way)).toEqual([2, 1]);
		expect(ids(groups.ready)).toEqual([4, 3]);
		expect(ids(groups.earlier)).toEqual([6, 5, 7]);
	});

	it('counts from when the book could be read, else from when it was filed', () => {
		expect(readableSince({ ready_at: null, done_at: '2026-02-20T00:00:00Z' })).toBe(
			'2026-02-20T00:00:00Z'
		);
		expect(readableSince({ ready_at: null, done_at: null })).toBeNull();
	});
});
