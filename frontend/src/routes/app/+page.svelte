<script lang="ts">
	import ClassicStart from '#lib/discover/ClassicStart.svelte';
	import ShelfHome from '#lib/shelf/ShelfHome.svelte';
	import { look } from '#lib/theme.svelte.ts';

	// The start of the request app, in the look the person chose (docs/portal.md).
</script>

{#if look.current === 'shelf'}
	<ShelfHome />
{:else}
	<ClassicStart />
{/if}
