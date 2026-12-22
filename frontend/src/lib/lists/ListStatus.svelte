<script lang="ts">
	import { page } from '$app/state';
	import { appAllows } from '#lib/api/auth.ts';
	import type { ImportList } from '#lib/api/lists.ts';
	import { formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { LoaderCircle } from '@lucide/svelte';

	/** When a list was synced, when it is next, and why the last sync failed (UP-20). */
	let { list }: { list: ImportList } = $props();

	const fetched = $derived(list.source !== 'goodreads_export');
	// In the request app nothing turns unless someone tapped: a sync runs on its own schedule
	// too, and the word says it already.
	const app = $derived(appAllows(page.url.pathname));
</script>

<div class="grid gap-1 text-sm">
	<p class="flex flex-wrap items-center gap-x-1 text-fg-muted">
		{#if list.syncing}
			<span class="inline-flex items-center gap-1 text-fg">
				{#if !app}<LoaderCircle class="size-3.5 animate-spin" aria-hidden="true" />{/if}
				{t('lists.syncing')}
			</span>
		{:else if list.source === 'audible' && !list.audible?.connected}
			<span class="text-warn">{t('lists.audible.waiting')}</span>
		{:else if list.synced_at}
			{t('lists.syncedAt', { when: formatRelative(list.synced_at, i18n.locale) })}
		{:else}
			{t('lists.neverSynced')}
		{/if}
		{#if fetched}
			{#if !list.enabled}
				<span>· {t('lists.paused')}</span>
			{:else if list.next_sync_at && !list.syncing}
				<span
					>· {t('lists.nextSync', { when: formatRelative(list.next_sync_at, i18n.locale) })}</span
				>
			{/if}
		{/if}
	</p>
	{#if list.sync_error}
		<p class="text-danger">{t('lists.error', { message: list.sync_error })}</p>
	{/if}
</div>
