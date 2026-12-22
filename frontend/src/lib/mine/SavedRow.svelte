<script lang="ts">
	import type { DiscoverHit } from '#lib/api/discover.ts';
	import CoverTile from '#lib/discover/CoverTile.svelte';

	/**
	 * "Gemerkt" (prototype-spec §8): the bookmarked books as the covers of Entdecken, in a row
	 * that scrolls sideways on phones and wraps from 900px. A tap opens the book.
	 */
	let { hits }: { hits: DiscoverHit[] } = $props();
</script>

<ul
	class="-mx-4 -mt-1.5 flex snap-x scroll-px-4 gap-3.5 overflow-x-auto px-4 pt-1.5 pb-2 desktop:mx-0 desktop:flex-wrap desktop:gap-x-4.5 desktop:gap-y-5.5 desktop:overflow-visible desktop:px-0"
>
	{#each hits as hit (hit.asin)}
		<li class="snap-start">
			<CoverTile {hit} />
		</li>
	{/each}
</ul>
