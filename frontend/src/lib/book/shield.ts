/*
 * A double tap must not act on the book that just opened, nor on what lies under a book that
 * just closed (portal prototype, docs/oberflaeche.md#request-app-nutzer). The app frame asks
 * `blocks` about every click before anything else hears it, and cancels what it says.
 */

/** How long a tap counts as the second half of the tap that opened or closed the book. */
export const SHIELD_MS = 400;

export interface StrayClick {
	/** The click lands in the book's sheet or on its scrim (`[data-book-layer]`). */
	inLayer: boolean;
	/** The click lands on the toast (`[data-toast]`): "Rückgängig" works at once. */
	onToast: boolean;
	/** `MouseEvent.detail`: 0 for a click by the keyboard, which always counts. */
	detail: number;
}

export interface Shield {
	/** The book opened: for a moment a click inside it is the rest of the tap that opened it. */
	guard(): void;
	/** The book closed: for a moment a tap anywhere but the toast is the rest of the closing tap. */
	shield(): void;
	/** Whether this click is such a rest, to be cancelled. */
	blocks(click: StrayClick): boolean;
}

export function createShield(now: () => number = () => performance.now()): Shield {
	let guarded = Number.NEGATIVE_INFINITY;
	let shielded = Number.NEGATIVE_INFINITY;
	return {
		guard() {
			guarded = now() + SHIELD_MS;
		},
		shield() {
			shielded = now() + SHIELD_MS;
		},
		blocks({ inLayer, onToast, detail }) {
			const at = now();
			if (inLayer && at < guarded) return true;
			return detail > 0 && !onToast && at < shielded;
		}
	};
}

/**
 * The shield of the request app's frame: the book's sheet arms it when it opens and closes, and
 * "Zurück zu „Entdecken“" when the search closes (prototype-spec §14.2).
 */
export const tapShield: Shield = createShield();
