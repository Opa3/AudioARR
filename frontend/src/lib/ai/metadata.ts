import type { BookSuggestion, MetadataField } from '#lib/api/ai.ts';
import type { BookChanges, PositionChange } from '#lib/api/library.ts';
import type { MessageKey } from '#lib/i18n/translate.ts';

export const fieldLabel: Record<MetadataField, MessageKey> = {
	position: 'ai.metadata.field.position',
	subtitle: 'ai.metadata.field.subtitle',
	release_date: 'ai.metadata.field.release_date',
	description: 'ai.metadata.field.description'
};

export interface Requests {
	/** For ``PATCH /books/{id}``, or null when no book field was picked. */
	book: BookChanges | null;
	/** For ``PATCH /series/{id}/books/{id}``, or null when the number was not picked. */
	position: PositionChange | null;
}

/** The requests that apply the picked changes of a suggestion. */
export function requestsFor(suggestion: BookSuggestion, picked: Set<MetadataField>): Requests {
	const book: BookChanges = {};
	let position: PositionChange | null = null;
	for (const change of suggestion.changes) {
		if (!picked.has(change.field)) continue;
		if (change.field === 'position') position = { position: change.suggested, locked: true };
		else book[change.field] = change.suggested;
	}
	return { book: Object.keys(book).length > 0 ? book : null, position };
}

/** Host of a source address, for a short link text. */
export function hostOf(url: string): string {
	try {
		return new URL(url).hostname.replace(/^www\./, '');
	} catch {
		return url;
	}
}
