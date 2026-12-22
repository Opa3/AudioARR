// See https://svelte.dev/docs/kit/types#app.d.ts
// for information about these interfaces
declare global {
	namespace App {
		// interface Error {}
		// interface Locals {}
		// interface PageData {}
		/**
		 * Layers of the request app that live in the history without a page of their own
		 * (shallow routing, `goto(url, { shallow: true, state })`), so that Back closes them.
		 */
		interface PageState {
			/** The ASIN of the book open as a sheet over the current view (phones). */
			book?: string;
			/**
			 * The search on Entdecken put this entry into the history (`/app?q=…`): under two
			 * characters it goes back instead of replacing it (`lib/discover/searching.ts`).
			 */
			search?: boolean;
			/**
			 * The story "Seit deinem letzten Besuch" is open over Entdecken, at the key of the recap
			 * item whose circle was tapped (`lib/recap/open.svelte.ts`).
			 */
			story?: string;
			/**
			 * The introduction is open over the page: both cards on the first visit, or the four
			 * steps alone as help (`lib/tour/intro.svelte.ts`).
			 */
			intro?: 'first' | 'help';
		}
		// interface Platform {}
	}
}

export {};
