import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '#lib/api/client.ts';
import { createEbook } from '#lib/api/ebooks.ts';
import { createWish } from '#lib/api/wishes.ts';
import { cart, parseCart, type CartItem } from './cart.svelte.ts';

vi.mock('#lib/api/wishes.ts', () => ({ createWish: vi.fn() }));
vi.mock('#lib/api/ebooks.ts', () => ({ createEbook: vi.fn() }));

const audio: CartItem = {
	media: 'audio',
	asin: 'B000000001',
	title: 'Der Hobbit',
	authors: ['J. R. R. Tolkien'],
	cover_url: null
};
const ebook: CartItem = { ...audio, media: 'ebook' };

beforeEach(() => {
	const stored = new Map<string, string>();
	vi.stubGlobal('localStorage', {
		getItem: (key: string) => stored.get(key) ?? null,
		setItem: (key: string, value: string) => void stored.set(key, value),
		removeItem: (key: string) => void stored.delete(key)
	});
	vi.mocked(createWish).mockReset();
	vi.mocked(createEbook).mockReset();
	cart.load(null);
	cart.load('alex');
});

describe('cart', () => {
	it('holds each book once per kind and keeps it for this login only', () => {
		expect(cart.add(audio)).toBe(true);
		expect(cart.add(audio)).toBe(false);
		expect(cart.add(ebook)).toBe(true);

		cart.load('sam');
		expect(cart.items).toEqual([]);
		cart.load('alex');
		expect(cart.items).toHaveLength(2);
		cart.remove(audio);
		expect(cart.items).toEqual([ebook]);
	});

	it('requests everything and keeps what was refused', async () => {
		vi.mocked(createWish).mockResolvedValue({ id: 7 } as never);
		vi.mocked(createEbook).mockRejectedValue(
			new ApiError(409, { detail: { message: 'Dieses E-Book ist schon angefragt' } })
		);
		cart.add(audio);
		cart.add(ebook);

		const results = await cart.send();

		expect(createWish).toHaveBeenCalledWith({ edition_asin: audio.asin });
		expect(results).toEqual([
			{ item: audio, ok: true, wishId: 7 },
			{ item: ebook, ok: false, message: 'Dieses E-Book ist schon angefragt' }
		]);
		expect(cart.items).toEqual([ebook]);
	});

	it('reads nothing but books from storage', () => {
		expect(parseCart('nonsense')).toEqual([]);
		expect(parseCart('{}')).toEqual([]);
		expect(parseCart(JSON.stringify([audio, { asin: 1 }, null]))).toEqual([audio]);
	});
});
