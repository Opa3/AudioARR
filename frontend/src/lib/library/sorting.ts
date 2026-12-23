/**
 * The order of the lists on the page "Bibliothek", kept in the address (`?sort=`). Books are
 * sorted and searched by the server, because they come in pages; the authors are all there at
 * once, so the browser does it with every letter typed.
 */
import type { AuthorSummary, BookSort, LibraryBook } from '#lib/api/library.ts';
import { formatDate } from '#lib/format.ts';
import type { MessageKey } from '#lib/i18n/index.svelte.ts';

export const bookSorts = ['title', 'added', 'author', 'released'] as const satisfies BookSort[];

export const authorSorts = ['name', 'added', 'books'] as const;
export type AuthorSort = (typeof authorSorts)[number];

export const bookSortLabel: Record<BookSort, MessageKey> = {
	title: 'library.sort.title',
	added: 'library.sort.added',
	author: 'library.sort.author',
	released: 'library.sort.released'
};

export const authorSortLabel: Record<AuthorSort, MessageKey> = {
	name: 'library.sort.name',
	added: 'library.sort.added',
	books: 'library.sort.books'
};

/** What the address asks for; the first choice when it names none of this list. */
export function pickSort<T extends string>(value: string | null, sorts: readonly T[]): T {
	return sorts.find((sort) => sort === value) ?? sorts[0];
}

/** Without capitals, accents and umlaut dots, like `fold` of the server (`db/text.py`). */
function fold(text: string): string {
	return text.toLowerCase().replaceAll('ß', 'ss').normalize('NFKD').replace(/\p{M}/gu, '');
}

export function findAuthors(authors: readonly AuthorSummary[], typed: string): AuthorSummary[] {
	const term = fold(typed.trim());
	return authors.filter((author) => fold(author.name).includes(term));
}

/** Names from A to Z; dates and numbers with the newest and the most first, then by name. */
export function sortAuthors(
	authors: readonly AuthorSummary[],
	sort: AuthorSort,
	locale: string
): AuthorSummary[] {
	const { compare } = new Intl.Collator(locale);
	const added = (author: AuthorSummary): number =>
		author.added_at ? Date.parse(author.added_at) : Number.NEGATIVE_INFINITY;
	return [...authors].sort((a, b) => {
		const [left, right] =
			sort === 'added' ? [added(a), added(b)] : sort === 'books' ? [a.owned, b.owned] : [0, 0];
		if (left !== right) return left > right ? -1 : 1;
		return compare(a.name, b.name) || a.id - b.id;
	});
}

/** The day a book is sorted by, for its extra line; null while the order is about no day. */
export function sortDay(
	book: LibraryBook,
	sort: BookSort,
	locale: string,
	/** YYYY-MM-DD. */
	today: string
): { label: MessageKey; date: string } | null {
	if (sort === 'added' && book.added_at) {
		return { label: 'library.addedOn', date: formatDate(book.added_at, locale) };
	}
	if (sort === 'released' && book.release_date) {
		return {
			label: book.release_date > today ? 'calendar.releasedOn' : 'calendar.releasedAt',
			// A plain date, read as local noon so no time zone moves it to another day.
			date: formatDate(`${book.release_date}T12:00:00`, locale)
		};
	}
	return null;
}
