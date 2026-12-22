<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { can } from '#lib/api/auth.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import type { Wish, WishAction } from '#lib/api/wishes.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { actionHref, performAction } from './act';
	import AskPanel from './AskPanel.svelte';
	import { actionLabel } from './labels';

	// The admin area's buttons for a wish. The request app withdraws its own requests at once,
	// with "Rückgängig" in the toast (`lib/app/WithdrawButton.svelte`).
	let {
		wish,
		onchange,
		compact = false,
		hidden = []
	}: {
		wish: Wish;
		/** The wish after a change. */
		onchange: (wish: Wish) => void;
		compact?: boolean;
		/** Actions the place already shows itself, e.g. "decide" on the page that holds the decision. */
		hidden?: WishAction[];
	} = $props();

	// Users of the request app only ever get "cancel", which withdraws their waiting wish.
	// Whoever manages requests (admins, approvers) cancels any wish.
	const admin = $derived(can(page.data.auth?.user, 'manage_requests'));
	const actions = $derived(wish.actions.filter((action) => !hidden.includes(action)));

	let busy = $state(false);
	let confirmCancel = $state(false);
	let rejecting = $state(false);
	let problem = $state<string | null>(null);

	async function run(action: WishAction): Promise<void> {
		const href = actionHref(wish, action);
		if (href) {
			// eslint-disable-next-line svelte/no-navigation-without-resolve -- resolved in act.ts
			await goto(href);
			return;
		}
		if (action === 'cancel' && !confirmCancel) {
			confirmCancel = true;
			return;
		}
		if (action === 'reject') {
			// "Nachfragen" instead of "Ablehnen": the panel asks or turns the wish down.
			rejecting = !rejecting;
			return;
		}
		busy = true;
		problem = null;
		try {
			onchange(await performAction(wish, action));
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
			confirmCancel = false;
		}
	}

	function cancelLabel(): string {
		if (!admin) return t(confirmCancel ? 'wish.action.withdrawConfirm' : 'wish.action.withdraw');
		if (!confirmCancel) return t(actionLabel.cancel);
		return wish.series ? t('wish.action.cancelSeriesConfirm') : t('wish.action.cancelConfirm');
	}

	const button = $derived(
		compact
			? 'rounded-md border border-border px-2 py-1 text-xs hover:bg-surface-sunken disabled:opacity-50'
			: 'rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50'
	);
	/** The question after the first tap, in red. */
	const cancelTone = $derived(confirmCancel ? 'border-danger text-danger' : 'text-fg-muted');
</script>

{#if actions.length > 0 || problem}
	<div class="flex flex-wrap items-center gap-2">
		{#each actions as action (action)}
			{#if action === 'cancel'}
				<button
					type="button"
					onclick={() => run(action)}
					disabled={busy}
					class={[button, cancelTone]}
				>
					{cancelLabel()}
				</button>
			{:else if action === 'approve' || action === 'accept_fallback'}
				<button
					type="button"
					onclick={() => run(action)}
					disabled={busy}
					class={[button, 'border-accent bg-accent text-accent-fg hover:bg-accent']}
				>
					{t(actionLabel[action])}
				</button>
			{:else if action === 'reject'}
				<button
					type="button"
					onclick={() => run(action)}
					disabled={busy}
					aria-expanded={rejecting}
					class={button}
				>
					{t('questions.admin.ask')}
				</button>
			{:else}
				<button type="button" onclick={() => run(action)} disabled={busy} class={button}>
					{t(actionLabel[action])}
				</button>
			{/if}
		{/each}
		{#if rejecting}
			<AskPanel {wish} {onchange} onclose={() => (rejecting = false)} card={!compact} />
		{/if}
		{#if problem}
			<p class="w-full text-sm text-danger" role="alert">{problem}</p>
		{/if}
	</div>
{/if}
