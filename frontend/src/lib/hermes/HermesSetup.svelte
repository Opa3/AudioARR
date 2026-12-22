<script lang="ts">
	import {
		createHermesToken,
		deleteHermesToken,
		getHermesStatus,
		type HermesStatus
	} from '#lib/api/hermes.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import { onMount } from 'svelte';
	import { mcpSnippet, webhookSnippet } from './snippets';

	/** Token of the agent and what to enter in Hermes (docs/hermes.md). */
	let status = $state<HermesStatus | null>(null);
	let problem = $state<string | null>(null);
	let newToken = $state<string | null>(null);
	let busy = $state(false);
	let tokenError = $state('');
	let copied = $state<string | null>(null);

	async function load(): Promise<void> {
		try {
			status = await getHermesStatus();
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	onMount(load);

	async function makeToken(): Promise<void> {
		if (status?.token_set && !window.confirm(t('hermes.token.replaceConfirm'))) return;
		busy = true;
		tokenError = '';
		try {
			newToken = await createHermesToken();
			copied = null;
			if (status) status.token_set = true;
		} catch (cause) {
			tokenError = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	async function removeToken(): Promise<void> {
		if (!window.confirm(t('hermes.token.deleteConfirm'))) return;
		busy = true;
		tokenError = '';
		try {
			await deleteHermesToken();
			newToken = null;
			if (status) status.token_set = false;
		} catch (cause) {
			tokenError = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	async function copy(name: string, text: string): Promise<void> {
		try {
			await navigator.clipboard.writeText(text);
			copied = name;
		} catch {
			copied = null;
		}
	}

	const address = $derived(
		status && typeof window !== 'undefined'
			? new URL(status.mcp_path, window.location.origin).href
			: ''
	);
	const mcp = $derived(mcpSnippet(address, newToken));
	const webhook = webhookSnippet();

	const toolText = (name: string): MessageKey => `hermes.tool.${name}` as MessageKey;

	const inputClass = 'rounded-md border border-border bg-surface px-3 py-1.5 text-sm';
	const primaryButton =
		'rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50';
	const secondaryButton =
		'rounded-md border border-border px-3 py-1.5 text-sm font-medium hover:bg-surface-sunken disabled:opacity-50';
</script>

{#snippet code(name: string, text: string)}
	<div class="grid gap-2">
		<pre
			aria-label={t('hermes.snippet.label')}
			class="overflow-x-auto rounded-md border border-border bg-surface-sunken px-3 py-2 font-mono text-xs leading-relaxed">{text}</pre>
		<div>
			<button type="button" onclick={() => copy(name, text)} class={secondaryButton}>
				{copied === name ? t('hermes.copied') : t('hermes.copy')}
			</button>
		</div>
	</div>
{/snippet}

<section
	class="rounded-lg border border-border bg-surface-raised"
	aria-labelledby="hermes-setup-title"
>
	<header class="border-b border-border px-4 py-3">
		<h2 id="hermes-setup-title" class="font-semibold">{t('hermes.setup.title')}</h2>
		<p class="mt-0.5 text-sm text-fg-muted">{t('hermes.setup.text')}</p>
	</header>

	{#if problem}
		<p class="px-4 py-6 text-danger" role="alert">{problem}</p>
	{:else if status === null}
		<p class="px-4 py-6 text-fg-muted">{t('common.loading')}</p>
	{:else}
		<div class="grid gap-3 px-4 py-4">
			<div>
				<h3 class="text-sm font-semibold">{t('hermes.token.title')}</h3>
				<p class="mt-0.5 text-sm text-fg-muted">{t('hermes.token.text')}</p>
			</div>
			<p class="text-sm">
				{status.token_set ? t('hermes.token.set') : t('hermes.token.none')}
			</p>
			{#if newToken}
				<div class="grid gap-1">
					<p class="text-sm text-warn">{t('hermes.token.created')}</p>
					<div class="flex gap-2">
						<input
							readonly
							value={newToken}
							aria-label={t('hermes.token.label')}
							class="{inputClass} min-w-0 flex-1 font-mono"
							onfocus={(event) => event.currentTarget.select()}
						/>
						<button
							type="button"
							onclick={() => copy('token', newToken ?? '')}
							class={secondaryButton}
						>
							{copied === 'token' ? t('hermes.copied') : t('hermes.copy')}
						</button>
					</div>
				</div>
			{/if}
			<div class="flex flex-wrap items-center gap-2">
				<button type="button" onclick={makeToken} disabled={busy} class={primaryButton}>
					{status.token_set ? t('hermes.token.replace') : t('hermes.token.create')}
				</button>
				{#if status.token_set}
					<button type="button" onclick={removeToken} disabled={busy} class={secondaryButton}>
						{t('hermes.token.delete')}
					</button>
				{/if}
				{#if tokenError}<p class="text-sm text-danger" role="alert">{tokenError}</p>{/if}
			</div>
		</div>

		<div class="grid gap-3 border-t border-border px-4 py-4">
			<div>
				<h3 class="text-sm font-semibold">{t('hermes.mcp.title')}</h3>
				<p class="mt-0.5 text-sm text-fg-muted">{t('hermes.mcp.text')}</p>
			</div>
			{@render code('mcp', mcp)}
		</div>

		<div class="grid gap-3 border-t border-border px-4 py-4">
			<div>
				<h3 class="text-sm font-semibold">{t('hermes.webhook.title')}</h3>
				<p class="mt-0.5 text-sm text-fg-muted">{t('hermes.webhook.text')}</p>
			</div>
			{@render code('webhook', webhook)}
		</div>

		<div class="grid gap-2 border-t border-border px-4 py-4">
			<h3 class="text-sm font-semibold">{t('hermes.tools.title')}</h3>
			<ul class="grid gap-1 text-sm">
				{#each status.tools as tool (tool.name)}
					<li class="flex flex-wrap items-baseline gap-x-2">
						<span>{t(toolText(tool.name))}</span>
						<span class="text-xs text-fg-muted">
							{tool.read_only ? t('hermes.tools.readOnly') : t('hermes.tools.writes')}
						</span>
						{#if tool.admin}
							<span class="text-xs text-fg-muted">{t('hermes.tools.admin')}</span>
						{/if}
					</li>
				{/each}
			</ul>
		</div>
	{/if}
</section>
