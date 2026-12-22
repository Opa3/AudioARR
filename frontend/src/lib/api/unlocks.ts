import { apiRequest } from './client';

/** Shapes follow backend/src/audioarr/api/v1/unlocks.py ("Freischalten"). */

export interface Unlocked {
	book_id: number;
	/** `false`: unlocked before already, nothing changed. */
	new: boolean;
	/** The book in Audiobookshelf: the account opens it once the tag is there, within seconds. */
	library_url: string | null;
}

/**
 * Unlock a book of the library for oneself: the own account in Audiobookshelf shows it within a
 * minute. Only for hits with `locked`; 409 for a book that is not in the library (request it).
 */
export function unlockBook(bookId: number): Promise<Unlocked> {
	return apiRequest<Unlocked>('/unlocks', { method: 'POST', json: { book_id: bookId } });
}
