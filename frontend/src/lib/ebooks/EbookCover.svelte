<script lang="ts">
	import { BookOpen } from '@lucide/svelte';

	/**
	 * The cover of an e-book in lists and cards: the upright one, else the square one of the
	 * audiobook, whole and at the same width. The width comes from `class`.
	 */
	let {
		portrait,
		square,
		shelfBook,
		class: size = 'w-14'
	}: {
		portrait: string | null | undefined;
		square: string | null;
		/** ASIN, where the book flies to the cart from here. */
		shelfBook?: string;
		class?: string;
	} = $props();

	/** Addresses whose picture did not come. */
	let failed = $state.raw<readonly string[]>([]);
	const usable = (url: string | null | undefined) => (url && !failed.includes(url) ? url : null);
	const upright = $derived(usable(portrait));
	const cover = $derived(upright ?? usable(square));
</script>

<span
	class={['grid aspect-[2/3] shrink-0 place-items-center', size]}
	data-shelf-book={shelfBook}
	aria-hidden="true"
>
	{#if cover}
		<img
			src={cover}
			alt=""
			loading="lazy"
			referrerpolicy="no-referrer"
			onerror={() => (failed = [...failed, cover])}
			class={[
				'w-full rounded-cover object-cover',
				upright ? 'h-full min-h-0' : 'aspect-square self-center'
			]}
		/>
	{:else}
		<span class="grid size-full place-items-center rounded-cover bg-surface-sunken text-fg-faint">
			<BookOpen class="size-2/5" />
		</span>
	{/if}
</span>
