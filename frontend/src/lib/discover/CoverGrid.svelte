<script lang="ts">
	import type { CatalogHit } from '#lib/api/catalog.ts';
	import CoverTile from './CoverTile.svelte';

	/** Covers in a grid that fills the width, for pages of one person or series. */
	let {
		hits,
		positions = false
	}: {
		hits: CatalogHit[];
		/** Show the volume number of the first series. */
		positions?: boolean;
	} = $props();
</script>

<div class="grid grid-cols-[repeat(auto-fill,minmax(9rem,1fr))] gap-x-4 gap-y-6">
	{#each hits as hit (hit.asin)}
		<CoverTile {hit} wide position={positions ? (hit.series[0]?.position ?? null) : null} />
	{/each}
</div>
