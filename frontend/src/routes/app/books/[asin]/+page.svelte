<script lang="ts">
	import { afterNavigate, goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import BookView from '#lib/book/BookView.svelte';
	import { fromTextField } from '#lib/book/open.svelte.ts';

	// The page of one book (AP-171, docs/entdecken.md, portal "Buch als Bühne"): from 900px
	// beside the side bar, on phones after a link from outside the app (a message, a bookmark).
	// What it shows is the book's own (`BookView`); the page only knows where "Zurück" leads.
	const asin = $derived(page.params.asin ?? '');

	/**
	 * A link or a goto of the app led here: there is an app page behind this one. A book that
	 * opened as a sheet over this page (shallow) changes nothing about that.
	 */
	let cameFromApp = $state(false);
	afterNavigate(({ from, type, shallow }) => {
		if (type !== 'popstate' && !shallow) cameFromApp = from !== null;
	});

	interface HistoryEntry {
		url: string | null;
	}
	interface NavigationHistory {
		currentEntry: { index: number } | null;
		entries(): HistoryEntry[];
	}

	/**
	 * Whether the entry before this one in the tab is a page of the request app. The Navigation
	 * API knows it also after back and forward; without it, how the page was reached says it.
	 */
	function appPageBehind(): boolean {
		const navigation = (window as Window & { navigation?: NavigationHistory }).navigation;
		const index = navigation?.currentEntry?.index;
		if (!navigation || index === undefined) return cameFromApp;
		const before = index > 0 ? navigation.entries()[index - 1]?.url : null;
		if (!before) return false;
		const url = new URL(before);
		const app = resolve('/app');
		return (
			url.origin === location.origin &&
			(url.pathname === app || url.pathname.startsWith(`${app}/`)) &&
			url.pathname !== resolve('/app/login')
		);
	}

	/** "Zurück": to where the person came from in the app, else to Entdecken. */
	function back(): void {
		if (appPageBehind()) history.back();
		else void goto(resolve('/app'));
	}

	/**
	 * Esc leaves the page like "Zurück" (prototype), unless a dialog or a book sheet over it
	 * takes Esc, or it was meant for a field (the search at the top).
	 */
	function keydown(event: KeyboardEvent): void {
		if (event.key !== 'Escape' || event.defaultPrevented) return;
		if (page.state.book !== undefined || document.querySelector('dialog[open]')) return;
		if (fromTextField(event.target)) return;
		event.preventDefault();
		back();
	}
</script>

<svelte:window onkeydown={keydown} />

<BookView {asin} shell="page" onclose={back} />
