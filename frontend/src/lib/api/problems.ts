import { ApiError } from './client';

/** Why the API refused a request, in words for a person, plus the ids a conflict names. */
export interface Problem {
	/** `null` if the server could not be reached. */
	status: number | null;
	message: string | null;
	/** The open wish a conflict points at. */
	wishId: number | null;
	/** The book in the library a conflict points at. */
	libraryItemId: number | null;
	/**
	 * A limit of the person (open requests, requests of the last 7 days) left no room: the request
	 * app says how much room is left (`Me.quota`) instead of the server's sentence.
	 */
	limitReached: boolean;
}

function numberOrNull(value: unknown): number | null {
	return typeof value === 'number' ? value : null;
}

/**
 * Read an error of `apiRequest`. FastAPI puts the reason under `detail`: plain text, an object
 * with `message` (conflicts of wishes, `WishConflict` in api/v1/wishes.py), or a list of field
 * errors.
 */
export function problemOf(error: unknown): Problem {
	const problem: Problem = {
		status: null,
		message: null,
		wishId: null,
		libraryItemId: null,
		limitReached: false
	};
	if (!(error instanceof ApiError)) return problem;
	problem.status = error.status;
	const body = error.detail as { detail?: unknown } | undefined;
	const detail = body?.detail;
	if (typeof detail === 'string') {
		problem.message = detail;
	} else if (Array.isArray(detail)) {
		const messages = detail
			.map((item) =>
				typeof item === 'object' && item !== null ? (item as { msg?: unknown }).msg : null
			)
			.filter((msg): msg is string => typeof msg === 'string')
			.map((msg) => msg.replace(/^Value error, /, ''));
		if (messages.length > 0) problem.message = messages.join('; ');
	} else if (typeof detail === 'object' && detail !== null) {
		const conflict = detail as {
			message?: unknown;
			wish_id?: unknown;
			library_item_id?: unknown;
			limit_reached?: unknown;
		};
		if (typeof conflict.message === 'string') problem.message = conflict.message;
		problem.wishId = numberOrNull(conflict.wish_id);
		problem.libraryItemId = numberOrNull(conflict.library_item_id);
		problem.limitReached = conflict.limit_reached === true;
	}
	return problem;
}
