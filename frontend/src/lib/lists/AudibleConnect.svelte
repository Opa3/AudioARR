<script lang="ts">
	import { audibleConnect, audibleLogin, type ImportList } from '#lib/api/lists.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { formatDate } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { ExternalLink } from '@lucide/svelte';

	/**
	 * Connect a list to the Audible wishlist (AP-203): the person signs in at Amazon in their
	 * own browser, then pastes the address it ends on. AudioARR never sees the password.
	 */
	let { list, onconnected }: { list: ImportList; onconnected: (list: ImportList) => void } =
		$props();

	const connected = $derived(list.audible?.connected ?? false);
	let open = $state(false);
	let loginUrl = $state<string | null>(null);
	let pasted = $state('');
	let busy = $state(false);
	let problem = $state<string | null>(null);

	async function start(): Promise<void> {
		busy = true;
		problem = null;
		try {
			loginUrl = (await audibleLogin(list.id)).url;
			open = true;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	async function connect(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		if (!pasted.trim()) return;
		busy = true;
		problem = null;
		try {
			const updated = await audibleConnect(list.id, pasted.trim());
			open = false;
			loginUrl = null;
			pasted = '';
			onconnected(updated);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	const buttonClass =
		'rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50';
</script>

<div class="grid gap-2 border-t border-border pt-3 text-sm">
	<h3 class="font-semibold">{t('lists.audible.title')}</h3>
	{#if connected && list.audible}
		<p class="text-fg-muted">
			{t('lists.audible.connected', {
				name: list.audible.customer_name ?? '?',
				when: list.audible.connected_at ? formatDate(list.audible.connected_at, i18n.locale) : '?'
			})}
		</p>
	{:else}
		<p>{t('lists.audible.notConnected')}</p>
	{/if}

	{#if !open}
		<div>
			<button
				type="button"
				onclick={start}
				disabled={busy}
				class={connected
					? buttonClass
					: 'rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50'}
			>
				{connected ? t('lists.audible.reconnect') : t('lists.audible.login')}
			</button>
		</div>
	{:else if loginUrl}
		<ol class="grid gap-3">
			<li class="grid gap-2">
				<span>{t('lists.audible.step1')}</span>
				<a
					href={loginUrl}
					target="_blank"
					rel="external noreferrer"
					class="inline-flex w-fit items-center gap-1 rounded-md bg-accent px-3 py-1.5 font-medium text-accent-fg"
				>
					{t('lists.audible.openLogin')}
					<ExternalLink class="size-3.5" aria-hidden="true" />
				</a>
			</li>
			<li class="grid gap-2">
				<span>{t('lists.audible.step2')}</span>
				<form onsubmit={connect} class="flex flex-wrap gap-2">
					<label class="sr-only" for={`audible-${list.id}`}>{t('lists.audible.paste')}</label>
					<input
						id={`audible-${list.id}`}
						bind:value={pasted}
						placeholder="https://www.amazon…/ap/maplanding?…"
						autocomplete="off"
						class="min-w-0 flex-1 basis-64 rounded-md border border-border bg-surface px-3 py-1.5 text-sm"
					/>
					<button
						type="submit"
						disabled={busy || !pasted.trim()}
						class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
					>
						{t('lists.audible.connect')}
					</button>
					<button type="button" onclick={() => (open = false)} class={buttonClass}>
						{t('lists.cancel')}
					</button>
				</form>
			</li>
		</ol>
	{/if}
	{#if problem}
		<p class="text-danger" role="alert">{problem}</p>
	{/if}
	<p class="text-xs text-fg-muted">{t('lists.audible.removeHint')}</p>
</div>
