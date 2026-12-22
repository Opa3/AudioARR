/*
 * The parts of the introduction a person can have seen (docs/einfuehrung.md): the two cards of
 * the request app, the tour of the admin area and the three tips of the request app. Each is
 * shown once per account; the server keeps the list (`users.seen_hints`, `GET /users/me`), the
 * browser keeps a copy under the keys below, which are the keys from before the account did.
 */

export const HINTS = ['intro', 'tour_admin', 'tip_news', 'tip_ask', 'tip_mine'] as const;
export type Hint = (typeof HINTS)[number];

/** Where this browser remembers that `login` saw `hint`. */
export function hintKey(hint: Hint, login: string): string {
	switch (hint) {
		case 'intro':
			// The key of the request app's old tour, which the cards took the place of: who saw
			// that tour does not get the cards by themselves.
			return `audioarr.tour.app.${login}`;
		case 'tour_admin':
			return `audioarr.tour.admin.${login}`;
		default:
			return `audioarr.tip.${hint.slice('tip_'.length)}.${login}`;
	}
}
