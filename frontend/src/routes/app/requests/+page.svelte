<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { onMount } from 'svelte';

	// "Meine Anfragen" became "Meine Hörbücher". Links to here (older messages, bookmarks, the
	// backend's own links) keep working: they land there, and Back skips this address.
	onMount(() => {
		void goto(resolve('/app/mine'), { replace: true });
	});
</script>
