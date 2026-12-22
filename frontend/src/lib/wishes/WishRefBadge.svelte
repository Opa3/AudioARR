<script lang="ts">
	import type { Snippet } from 'svelte';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { isAdmin } from '#lib/api/auth.ts';
	import type { WishRef } from '#lib/api/catalog.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import StatusBadge from './StatusBadge.svelte';
	import { wishStatusLabel, wishStatusTone } from './labels';

	/**
	 * State of an open wish next to a search hit. Admins get a link to the wish. Portal users
	 * only the state: the wish may be someone else's, and they cannot open those.
	 */
	let { wish, children }: { wish: WishRef; children?: Snippet } = $props();

	const admin = $derived(isAdmin(page.data.auth?.user));
</script>

{#if admin}
	<a
		href={resolve('/wishes/[id]', { id: String(wish.id) })}
		class="inline-flex items-center gap-2 text-sm hover:underline"
	>
		{@render children?.()}
		<StatusBadge label={t(wishStatusLabel[wish.status])} tone={wishStatusTone[wish.status]} />
	</a>
{:else}
	<span class="inline-flex items-center gap-2 text-sm">
		{@render children?.()}
		<StatusBadge label={t(wishStatusLabel[wish.status])} tone={wishStatusTone[wish.status]} />
	</span>
{/if}
