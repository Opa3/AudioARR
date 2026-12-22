<script lang="ts">
	import { problemOf } from '#lib/api/problems.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { BellPlus, BellRing } from '@lucide/svelte';
	import { toggleFollow, watching } from './watching.svelte.ts';

	/**
	 * "Serie folgen" (AP-182): new volumes land on the watchlist and are requested on their
	 * release day. Only with the permission `request_series`. `portal`: a quiet button of the
	 * request app (44px, its corners, no red), as on the page of a book; like "Gemerkt" it shows
	 * "on" only by its words and a filled bell, never by a background.
	 */
	let { asin, portal = false }: { asin: string; portal?: boolean } = $props();

	let busy = $state(false);
	let problem = $state<string | null>(null);
	const followed = $derived(watching.series[asin] !== undefined);

	async function toggle(): Promise<void> {
		busy = true;
		problem = null;
		try {
			await toggleFollow(asin);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}
</script>

{#if watching.canFollow}
	<button
		type="button"
		onclick={toggle}
		disabled={busy}
		aria-pressed={followed}
		title={followed ? t('watchlist.unfollow') : t('watchlist.followHelp')}
		class={portal
			? 'inline-flex h-button-sm items-center gap-2 rounded-button border border-fg/30 px-4 text-[0.9375rem] font-semibold text-fg hover:border-fg/60 disabled:opacity-50'
			: [
					'inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-sm font-medium disabled:opacity-50',
					followed
						? 'border-accent bg-accent-soft text-fg'
						: 'border-border text-fg-muted hover:bg-surface-sunken hover:text-fg'
				]}
	>
		{#if followed}
			<BellRing
				class={portal ? 'size-4.5' : 'size-4'}
				fill={portal ? 'currentColor' : 'none'}
				aria-hidden="true"
			/>
			{t('watchlist.following')}
		{:else}
			<BellPlus class={portal ? 'size-4.5' : 'size-4'} aria-hidden="true" />
			{t('watchlist.follow')}
		{/if}
	</button>
	{#if problem}
		<span class={['text-xs', portal ? 'text-fg' : 'text-danger']} role="alert">{problem}</span>
	{/if}
{/if}
