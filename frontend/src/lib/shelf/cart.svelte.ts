import { problemOf } from '#lib/api/problems.ts';
import { createEbook } from '#lib/api/ebooks.ts';
import { createWish } from '#lib/api/wishes.ts';
import { readStored, writeStored } from '#lib/storage.ts';
import type { Media } from './books.ts';

/*
 * The cart of the bookshelf (docs/portal.md): books put aside to be requested in one go. It
 * stays in this browser, one per login; nothing is requested until the person says so.
 */

export interface CartItem {
	media: Media;
	asin: string;
	title: string;
	authors: string[];
	cover_url: string | null;
	/** The upright cover of an e-book, where one was known. */
	portrait_url?: string | null;
}

/** How one item of the cart ended; `message`: the server's words for a refusal. */
export type CartResult =
	| { item: CartItem; ok: true; wishId: number | null }
	| { item: CartItem; ok: false; message: string | null };

/** More than this is no cart any more. */
export const CART_MAX = 30;

function keyOf(item: Pick<CartItem, 'media' | 'asin'>): string {
	return `${item.media}:${item.asin}`;
}

function isItem(value: unknown): value is CartItem {
	const item = value as Partial<CartItem> | null;
	return (
		typeof item === 'object' &&
		item !== null &&
		(item.media === 'audio' || item.media === 'ebook') &&
		typeof item.asin === 'string' &&
		typeof item.title === 'string' &&
		Array.isArray(item.authors)
	);
}

export function parseCart(stored: string | null): CartItem[] {
	if (!stored) return [];
	try {
		const value: unknown = JSON.parse(stored);
		return Array.isArray(value) ? value.filter(isItem).slice(0, CART_MAX) : [];
	} catch {
		return [];
	}
}

class Cart {
	items = $state<CartItem[]>([]);
	sending = $state(false);
	#login: string | null = null;

	/** The cart of `login`; another login never sees it. */
	load(login: string | null): void {
		if (login === this.#login) return;
		this.#login = login;
		this.items = login === null ? [] : parseCart(readStored(this.#storageKey()));
	}

	#storageKey(): string {
		return `audioarr.cart.${this.#login}`;
	}

	#keep(items: CartItem[]): void {
		this.items = items;
		if (this.#login !== null) {
			writeStored(this.#storageKey(), items.length > 0 ? JSON.stringify(items) : null);
		}
	}

	has(item: Pick<CartItem, 'media' | 'asin'>): boolean {
		return this.items.some((other) => keyOf(other) === keyOf(item));
	}

	/** `false` when it is in there already, or the cart is full. */
	add(item: CartItem): boolean {
		if (this.has(item) || this.items.length >= CART_MAX) return false;
		this.#keep([...this.items, item]);
		return true;
	}

	remove(item: Pick<CartItem, 'media' | 'asin'>): void {
		this.#keep(this.items.filter((other) => keyOf(other) !== keyOf(item)));
	}

	/**
	 * Request everything, one after the other, so that the limits of the person apply to each.
	 * What went through leaves the cart, the rest stays with the reason.
	 */
	async send(): Promise<CartResult[]> {
		if (this.sending) return [];
		this.sending = true;
		const results: CartResult[] = [];
		try {
			for (const item of [...this.items]) {
				try {
					let wishId: number | null = null;
					if (item.media === 'audio') {
						wishId = (await createWish({ edition_asin: item.asin })).id;
					} else {
						await createEbook({ asin: item.asin });
					}
					results.push({ item, ok: true, wishId });
					this.remove(item);
				} catch (cause) {
					results.push({ item, ok: false, message: problemOf(cause).message });
				}
			}
		} finally {
			this.sending = false;
		}
		return results;
	}
}

export const cart = new Cart();
