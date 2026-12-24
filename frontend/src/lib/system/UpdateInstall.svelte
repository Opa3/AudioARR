<script lang="ts">
	import { Check, LoaderCircle } from '@lucide/svelte';
	import { formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { failedJob, reasonKey, stepViews } from '#lib/updates/install.ts';
	import type { Installation } from '#lib/updates/installation.svelte.ts';

	/**
	 * Installs a newer release through `arr` on the server (docs/updates.md): a button, a second
	 * one to confirm, then how far it is, and why it went back if it did. AudioARR is away for a
	 * while in the middle; the page waits and loads anew with the new version.
	 */
	let {
		installation,
		version,
		newer,
		service
	}: {
		installation: Installation;
		/** The newest release. */
		version: string;
		/** All releases newer than the running one. */
		newer: string[];
		/** Name of the container, for the command on the server. */
		service: string;
	} = $props();

	let confirming = $state(false);
	let sending = $state(false);

	const job = $derived(installation.info?.job ?? null);
	const running = $derived(job?.state === 'running' ? job : null);
	const failed = $derived(installation.busy ? null : failedJob(installation.info, newer));
	const steps = $derived(stepViews(running?.step ?? null, installation.away));

	async function send(action: () => Promise<void>): Promise<void> {
		sending = true;
		confirming = false;
		await action();
		sending = false;
	}
</script>

{#if failed}
	<div class="grid gap-1 rounded-md border border-danger px-3 py-2.5 text-sm" role="alert">
		<p class="font-semibold text-danger">
			{t(`updates.install.${failed.state === 'running' ? 'failed' : failed.state}`, {
				version: failed.new || version,
				old: failed.old
			})}
		</p>
		<p>{t(reasonKey(failed.code))}</p>
		{#if failed.state === 'broken'}
			<p>{t('updates.install.brokenHelp', { service })}</p>
		{/if}
		{#if failed.finished_at}
			<p class="text-xs text-fg-muted">{formatRelative(failed.finished_at, i18n.locale)}</p>
		{/if}
		{#if failed.detail}
			<details class="mt-1">
				<summary class="cursor-pointer text-fg-muted">{t('updates.install.detail')}</summary>
				<pre
					class="mt-2 max-h-72 overflow-auto rounded-md bg-surface-sunken px-3 py-2 font-mono text-xs leading-relaxed [overflow-wrap:anywhere] whitespace-pre-wrap">{failed.detail}</pre>
			</details>
		{/if}
	</div>
{/if}

<div class="grid gap-3 text-sm" aria-live="polite">
	{#if installation.busy}
		<p class="font-semibold">
			{running?.step === 'rollback'
				? t('updates.install.goingBack', { old: running.old })
				: t('updates.install.working', { version: running?.new || version })}
		</p>
		{#if steps.length > 0}
			<ol class="grid gap-1.5">
				{#each steps as view (view.step)}
					<li
						class={['flex items-center gap-2', view.place === 'next' && 'text-fg-muted']}
						aria-current={view.place === 'now' ? 'step' : undefined}
					>
						<span class="flex size-4 shrink-0 items-center justify-center" aria-hidden="true">
							{#if view.place === 'done'}
								<Check class="size-4 text-ok" />
							{:else if view.place === 'now'}
								<LoaderCircle class="size-4 animate-spin motion-reduce:animate-none" />
							{:else}
								<span class="size-1.5 rounded-full bg-border"></span>
							{/if}
						</span>
						<span class={view.place === 'now' ? 'font-medium' : ''}>
							{t(`updates.install.step.${view.step}`)}
						</span>
					</li>
				{/each}
			</ol>
		{/if}
		{#if installation.slow}
			<div class="grid justify-items-start gap-2">
				<p class="text-warn">
					{installation.away ? t('updates.install.slowReturn') : t('updates.install.slowStart')}
				</p>
				{#if !installation.away}
					<button
						type="button"
						onclick={() => send(() => installation.withdraw())}
						disabled={sending}
						class="rounded-md border border-border px-3 py-1.5 hover:bg-surface-sunken disabled:opacity-50"
					>
						{t('updates.install.withdraw')}
					</button>
				{/if}
			</div>
		{:else}
			<p class="text-fg-muted">
				{installation.away ? t('updates.install.away') : t('updates.install.stay')}
			</p>
		{/if}
	{:else if confirming}
		<p>{t('updates.install.explain')}</p>
		<div class="flex flex-wrap gap-2">
			<button
				type="button"
				onclick={() => send(() => installation.ask(version))}
				class="rounded-md bg-accent px-3 py-1.5 font-medium text-accent-fg"
			>
				{t('updates.install.confirm', { version })}
			</button>
			<button
				type="button"
				onclick={() => (confirming = false)}
				class="rounded-md px-3 py-1.5 text-fg-muted hover:bg-surface-sunken"
			>
				{t('updates.install.keep')}
			</button>
		</div>
	{:else}
		<div class="flex flex-wrap items-center gap-3">
			<button
				type="button"
				onclick={() => (confirming = true)}
				disabled={sending}
				class="rounded-md bg-accent px-3 py-1.5 font-medium text-accent-fg disabled:opacity-50"
			>
				{failed ? t('updates.install.again') : t('updates.install.button')}
			</button>
			{#if installation.problem !== null}
				<p class="text-danger" role="alert">{installation.problem || t('error.network')}</p>
			{/if}
		</div>
		<p class="text-xs text-fg-muted">
			{t('updates.install.byHand', { command: `sudo arr update ${service}` })}
		</p>
	{/if}
</div>
