<script lang="ts">
	import { setNotifyMe } from '#lib/api/personal.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import type { Wish } from '#lib/api/wishes.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { Bell, BellOff } from '@lucide/svelte';

	/**
	 * "Notify me" on a request (AP-192): messages as chosen in the profile. `portal`: a quiet
	 * button of the request app (44px, its corners) that says "Nachricht", as the profile does,
	 * and shows "on" like "Gemerkt" only by a filled bell, never by a background; the admin area
	 * keeps its chip and "Benachrichtige mich".
	 */
	let {
		wish,
		onchange,
		portal = false
	}: { wish: Wish; onchange?: (updated: Wish) => void; portal?: boolean } = $props();

	let busy = $state(false);
	let problem = $state<string | null>(null);

	async function toggle(): Promise<void> {
		busy = true;
		problem = null;
		try {
			onchange?.(await setNotifyMe(wish.id, !wish.notify_me));
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}
</script>

<div class="flex flex-wrap items-center gap-2 text-sm">
	<button
		type="button"
		aria-pressed={wish.notify_me === true}
		title={t('request.notifyMeHelp')}
		disabled={busy}
		onclick={toggle}
		class={portal
			? 'inline-flex h-button-sm items-center gap-2 rounded-button border border-fg/30 px-4 text-[0.9375rem] font-semibold text-fg hover:border-fg/60 disabled:opacity-50'
			: [
					'inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 disabled:opacity-50',
					wish.notify_me
						? 'border-accent bg-accent-soft text-fg'
						: 'border-border text-fg-muted hover:bg-surface-sunken hover:text-fg'
				]}
	>
		{#if wish.notify_me}
			<Bell
				class={portal ? 'size-4.5' : 'size-4'}
				fill={portal ? 'currentColor' : 'none'}
				aria-hidden="true"
			/>
		{:else}
			<BellOff class={portal ? 'size-4.5' : 'size-4'} aria-hidden="true" />
		{/if}
		{t(portal ? 'portal.notify' : 'request.notifyMe')}
	</button>
	<!-- The request app says what went wrong in its words, not in red. -->
	{#if problem}<span class={portal ? 'text-fg' : 'text-danger'} role="alert">{problem}</span>{/if}
</div>
