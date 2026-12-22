import { describe, expect, it } from 'vitest';
import { bookAsinOf, plainClick } from './open.svelte.ts';

const at = (path: string) => new URL(path, 'https://audioarr.example');

describe('the address of a book', () => {
	it('gives the ASIN of a book in the request app', () => {
		expect(bookAsinOf(at('/app/books/B0DE000001'))).toBe('B0DE000001');
		expect(bookAsinOf(at('/app/books/B0DE000001?language=de#more'))).toBe('B0DE000001');
	});

	it('decodes what the link encoded', () => {
		expect(bookAsinOf(at('/app/books/A%2FB%3F'))).toBe('A/B?');
	});

	it('knows no book in other addresses', () => {
		expect(bookAsinOf(at('/app'))).toBeNull();
		expect(bookAsinOf(at('/app/books'))).toBeNull();
		expect(bookAsinOf(at('/app/books/'))).toBeNull();
		expect(bookAsinOf(at('/app/books/B0DE000001/more'))).toBeNull();
		expect(bookAsinOf(at('/app/series/B0DE000001'))).toBeNull();
		expect(bookAsinOf(at('/app/requests/7'))).toBeNull();
		// The admin area has no book sheets.
		expect(bookAsinOf(at('/books/B0DE000001'))).toBeNull();
		expect(bookAsinOf(at('/library/books/B0DE000001'))).toBeNull();
	});

	it('follows the base path of the app', () => {
		expect(bookAsinOf(at('/audioarr/app/books/B0DE000001'), '/audioarr/app')).toBe('B0DE000001');
		expect(bookAsinOf(at('/app/books/B0DE000001'), '/audioarr/app')).toBeNull();
	});

	it('gives nothing for a broken encoding', () => {
		expect(bookAsinOf(at('/app/books/%E0%A4%A'))).toBeNull();
	});
});

describe('a plain click', () => {
	const click = {
		defaultPrevented: false,
		button: 0,
		metaKey: false,
		ctrlKey: false,
		shiftKey: false,
		altKey: false
	};

	it('is a tap or Enter that nothing took before', () => {
		expect(plainClick(click)).toBe(true);
		expect(plainClick({ ...click, defaultPrevented: true })).toBe(false);
	});

	it('is not a click asking for a new tab or window', () => {
		expect(plainClick({ ...click, button: 1 })).toBe(false);
		expect(plainClick({ ...click, metaKey: true })).toBe(false);
		expect(plainClick({ ...click, ctrlKey: true })).toBe(false);
		expect(plainClick({ ...click, shiftKey: true })).toBe(false);
		expect(plainClick({ ...click, altKey: true })).toBe(false);
	});
});
