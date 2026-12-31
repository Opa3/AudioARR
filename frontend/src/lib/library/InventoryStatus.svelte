<script lang="ts">
	import { resolve } from '$app/paths';
	import { getInventory, scanLibrary, type InventoryState } from '#lib/api/inventory.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { formatDateTime, formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { RefreshCw } from '@lucide/svelte';

	let { onfinish }: { /** A run finished: the lists may have changed. */ onfinish: () => void } =
		$props();

	let inventory = $state<InventoryState | null>(null);
	let starting = $state(false);
	let problem = $state<string | null>(null);

	async function load(): Promise<void> {
		const wasRunning = inventory?.running ?? false;
		try {
			inventory = await getInventory();
			problem = null;
			if (wasRunning && !inventory.running) onfinish();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function scan(): Promise<void> {
		starting = true;
		problem = null;
		try {
			await scanLibrary();
			if (inventory) inventory.running = true;
			else await load();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			starting = false;
		}
	}

	void load();

	const running = $derived(inventory?.running ?? false);
	$effect(() => {
		if (!running) return;
		const timer = setInterval(load, 3_000);
		return () => clearInterval(timer);
	});

	const last = $derived(inventory?.last_run ?? null);
	const summary = $derived(last?.summary ?? null);
	const unmatched = $derived(inventory ? inventory.present - inventory.linked : 0);
</script>

<section
	class="grid gap-2 rounded-lg border border-border bg-surface-raised px-4 py-3 text-sm"
	aria-labelledby="inventory-title"
	data-tour="library-inventory"
>
	<div class="flex flex-wrap items-center justify-between gap-2">
		<h2 id="inventory-title" class="font-semibold">{t('inventory.title')}</h2>
		<button
			type="button"
			onclick={scan}
			disabled={starting || running || inventory === null}
			class="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1 hover:bg-surface-sunken disabled:opacity-50"
		>
			<RefreshCw class={running ? 'size-4 animate-spin' : 'size-4'} aria-hidden="true" />
			{running ? t('inventory.running') : t('inventory.scan')}
		</button>
	</div>

	{#if problem}
		<p class="text-danger" role="alert">{problem}</p>
	{/if}
	{#if inventory}
		<p>
			{t('inventory.counts', {
				present: inventory.present,
				linked: inventory.linked,
				managed: inventory.managed
			})}
			{#if inventory.missing > 0}
				· <span class="text-warn">{t('inventory.missing', { count: inventory.missing })}</span>
			{/if}
		</p>
		{#if last}
			<p class="text-fg-muted">
				{#if last.finished_at}
					<time datetime={last.finished_at} title={formatDateTime(last.finished_at, i18n.locale)}>
						{t('inventory.lastRun', { when: formatRelative(last.finished_at, i18n.locale) })}
					</time>
				{/if}
				{#if summary}
					· {t('inventory.audiobookshelf', { state: summary.audiobookshelf })}
					{#if summary.wishes_fulfilled.length > 0}
						· {t('inventory.wishesFulfilled', { count: summary.wishes_fulfilled.length })}
					{/if}
				{/if}
			</p>
			{#if last.status === 'failed' && last.error}
				<p class="break-words text-danger">{t('inventory.failed', { error: last.error })}</p>
			{/if}
			{#if summary?.missing_kept}
				<p class="text-warn">{t('inventory.missingKept')}</p>
			{/if}
			{#if summary && summary.issues.length > 0}
				<details>
					<summary class="cursor-pointer text-warn">
						{t('inventory.issues', { count: summary.issues.length })}
					</summary>
					<ul class="mt-1 grid gap-0.5 pl-4">
						{#each summary.issues as issue, index (index)}
							<li>
								{issue.text}
								{#if issue.rel_path || issue.detail}
									<span class="break-all text-fg-muted">({issue.rel_path || issue.detail})</span>
								{/if}
							</li>
						{/each}
					</ul>
				</details>
			{/if}
		{:else if !running}
			<p class="text-fg-muted">{t('inventory.never')}</p>
		{/if}
		{#if unmatched > 0}
			<a href={resolve('/library/unmatched')} class="justify-self-start link">
				{t('inventory.unmatched', { count: unmatched })}
			</a>
		{/if}
		{#if inventory.present > 0}
			<div class="grid justify-items-start gap-2 justify-self-start" data-tour="library-tools">
				<a href={resolve('/library/full-check')} class="font-semibold link">
					{t('fullCheck.link')}
				</a>
				<a href={resolve('/library/review')} class="link">
					{t('review.link')}
				</a>
				<a href={resolve('/library/duplicates')} class="link">
					{t('duplicates.link')}
				</a>
				<a href={resolve('/library/m4b')} class="link">
					{t('m4bLibrary.link')}
				</a>
				<a href={resolve('/library/quality')} class="link">
					{t('quality.link')}
				</a>
				<a href={resolve('/library/chapters')} class="link">
					{t('chapterMarks.link')}
				</a>
			</div>
		{/if}
	{/if}
</section>
