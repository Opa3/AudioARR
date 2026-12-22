<script lang="ts">
	import { wishTitle, type Wish } from '#lib/api/wishes.ts';
	import { withdrawRequest } from '#lib/book/requesting.svelte.ts';
	import { t } from '#lib/i18n/index.svelte.ts';

	/**
	 * "Zurückziehen" on an own request in the request app ("Meine Anfragen", the page of a
	 * series): at once and without asking, and the toast "Anfrage zurückgezogen" offers
	 * "Rückgängig" for 6 seconds (portal "Buch als Bühne"), as on the book. Shown while the
	 * request may still be withdrawn; the prototype's quiet underlined text, 44px tall to tap.
	 */
	let {
		wish,
		onchange,
		focusAfter
	}: {
		/** The request, with only the actions the person may take on it (`ownActions`). */
		wish: Wish;
		/** The request after withdrawing it and after "Rückgängig". */
		onchange: (wish: Wish) => void;
		/** Where the focus goes once the button is gone with the request, and after "Rückgängig". */
		focusAfter: () => HTMLElement | null;
	} = $props();

	let button = $state<HTMLButtonElement | null>(null);
	let busy = $state(false);
	let problem = $state<string | null>(null);

	async function withdraw(): Promise<void> {
		busy = true;
		problem = null;
		const refused = await withdrawRequest({
			asin: wish.series ? null : (wish.book?.asin ?? null),
			id: wish.id,
			title: wishTitle(wish),
			onchange,
			focusAfterUndo: focusAfter
		});
		busy = false;
		if (refused) {
			problem =
				refused.status === null ? t('error.network') : (refused.message ?? t('portal.book.failed'));
			return;
		}
		// The button goes with the request it withdrew; the focus stays in its place.
		const active = document.activeElement;
		if (active === button || active === null || active === document.body) {
			focusAfter()?.focus({ preventScroll: true });
		}
	}
</script>

{#if wish.actions.includes('cancel')}
	<!-- The text lines up with the lines above it; the target reaches 4px to each side. -->
	<button
		bind:this={button}
		type="button"
		onclick={withdraw}
		disabled={busy}
		class="-mx-1 inline-flex min-h-button-sm items-center px-1 text-sm font-semibold text-fg-muted underline underline-offset-3 hover:text-fg disabled:opacity-50"
	>
		{t('portal.action.withdraw')}
	</button>
{/if}
{#if problem}
	<p class="text-sm" role="alert">{problem}</p>
{/if}
