<script lang="ts">
	import { resolve } from '$app/paths';
	import { searchCatalog, type CatalogHit, type Language } from '#lib/api/catalog.ts';
	import {
		importAs,
		type ExistingDownload,
		type ImportJob,
		type ImportTarget
	} from '#lib/api/imports.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import { formatBytes, formatDate } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import Cover from '#lib/wishes/Cover.svelte';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { File, Folder, FolderOpen, Search } from '@lucide/svelte';
	import { importStatusLabel, importStatusTone } from './labels';

	let {
		entry,
		onopen
	}: {
		entry: ExistingDownload;
		/** Show what lies in this folder. */
		onopen: (path: string) => void;
	} = $props();

	const ASIN = /^[A-Z0-9]{10}$/;

	let searching = $state(false);
	// Taken over once; the person edits it from there.
	// svelte-ignore state_referenced_locally
	let query = $state(
		[entry.parsed.title ?? entry.name, entry.parsed.authors[0]].filter(Boolean).join(' ')
	);
	// svelte-ignore state_referenced_locally
	let language = $state<Language | ''>(entry.parsed.language ?? '');
	let hits = $state<CatalogHit[] | null>(null);
	let busy = $state(false);
	let problem = $state<string | null>(null);
	let started = $state<{ job: ImportJob; title: string } | null>(null);

	const typedAsin = $derived(
		ASIN.test(query.trim().toUpperCase()) ? query.trim().toUpperCase() : null
	);
	const job = $derived(started?.job ?? entry.last_import);
	const imported = $derived(job?.status === 'completed');
	/** The parser found more than the name itself says. */
	const informative = $derived(
		entry.parsed.title !== null &&
			(entry.parsed.title !== entry.name ||
				entry.parsed.authors.length > 0 ||
				entry.parsed.language !== null ||
				entry.parsed.foreign_media !== null)
	);

	async function search(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		if (query.trim().length < 2) return;
		busy = true;
		problem = null;
		try {
			hits = await searchCatalog(query.trim(), language || null);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	async function start(target: ImportTarget, title: string): Promise<void> {
		busy = true;
		problem = null;
		try {
			started = { job: await importAs(entry.path, target), title };
			searching = false;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	function details(): string {
		const parts = [
			entry.is_dir
				? t('existing.audioFiles', { count: entry.audio_files })
				: (entry.parsed.format ?? '').toUpperCase(),
			formatBytes(entry.audio_bytes, i18n.locale)
		];
		if (!entry.complete) parts[0] = t('existing.atLeast', { text: parts[0] });
		if (entry.subfolders > 0) parts.push(t('existing.subfolders', { count: entry.subfolders }));
		if (entry.modified_at) parts.push(formatDate(entry.modified_at, i18n.locale));
		return parts.filter(Boolean).join(' · ');
	}

	const button =
		'rounded-md border border-border px-3 py-1 text-sm hover:bg-surface-sunken disabled:opacity-50';
</script>

<li class="grid gap-2 px-4 py-3">
	<div class="flex flex-wrap items-start justify-between gap-2">
		<div class="grid min-w-0 gap-0.5">
			<p class="flex items-start gap-2 font-medium break-all">
				{#if entry.is_dir}
					<Folder class="mt-0.5 size-4 shrink-0 text-fg-muted" aria-hidden="true" />
				{:else}
					<File class="mt-0.5 size-4 shrink-0 text-fg-muted" aria-hidden="true" />
				{/if}
				{entry.name}
			</p>
			<p class="text-sm text-fg-muted">{details()}</p>
			{#if informative}
				<p class="text-sm">
					<LanguageBadge language={entry.parsed.language} />
					{entry.parsed.title}
					{#if entry.parsed.authors.length > 0}
						<span class="text-fg-muted">· {entry.parsed.authors.join(', ')}</span>
					{/if}
					{#if entry.parsed.foreign_media}
						<span class="text-warn">· {t('existing.foreign')}</span>
					{/if}
				</p>
			{/if}
		</div>
		<div class="flex flex-wrap items-center gap-2">
			{#if entry.download_id !== null}
				<StatusBadge label={t('existing.own')} tone="muted" />
			{/if}
			{#if job}
				<StatusBadge label={t(importStatusLabel[job.status])} tone={importStatusTone[job.status]} />
			{/if}
			{#if entry.is_dir && entry.subfolders > 0}
				<button
					type="button"
					onclick={() => onopen(entry.path)}
					class={[button, 'inline-flex items-center gap-1.5']}
				>
					<FolderOpen class="size-4" aria-hidden="true" />
					{t('existing.open')}
				</button>
			{/if}
		</div>
	</div>

	{#if started}
		<p class="text-sm text-ok" role="status">
			{t('existing.started', { title: started.title })}
			<a href={resolve('/activity')} class="underline">{t('existing.toActivity')}</a>
		</p>
	{:else if job && job.target && imported}
		<p class="text-sm text-fg-muted">{t('existing.importedTo', { target: job.target })}</p>
	{/if}

	{#if !started && !imported}
		<div class="flex flex-wrap items-center gap-2">
			{#if entry.suggestion}
				<button
					type="button"
					onclick={() =>
						entry.suggestion &&
						start({ wish_id: entry.suggestion.wish_id }, entry.suggestion.title)}
					disabled={busy}
					class="rounded-md bg-accent px-3 py-1 text-sm font-medium text-accent-fg disabled:opacity-50"
				>
					{t('existing.asWish', { title: entry.suggestion.title })}
				</button>
			{/if}
			{#if entry.parsed.asin}
				<button
					type="button"
					onclick={() =>
						entry.parsed.asin &&
						start({ edition_asin: entry.parsed.asin }, entry.parsed.title ?? entry.parsed.asin)}
					disabled={busy}
					class={button}
				>
					{t('existing.asAsin', { asin: entry.parsed.asin })}
				</button>
			{/if}
			{#if !searching}
				<button type="button" onclick={() => (searching = true)} class={button}>
					{t('existing.search')}
				</button>
			{/if}
		</div>

		{#if searching}
			<form onsubmit={search} class="flex flex-wrap gap-2" role="search">
				<label class="sr-only" for={`existing-query-${entry.path}`}>{t('unmatched.query')}</label>
				<input
					id={`existing-query-${entry.path}`}
					type="search"
					bind:value={query}
					maxlength="200"
					placeholder={t('unmatched.query')}
					autocomplete="off"
					class="min-w-0 flex-1 basis-64 rounded-md border border-border bg-surface px-3 py-1.5 text-sm"
				/>
				<label class="sr-only" for={`existing-language-${entry.path}`}>
					{t('catalog.language')}
				</label>
				<select
					id={`existing-language-${entry.path}`}
					bind:value={language}
					class="rounded-md border border-border bg-surface px-2 py-1.5 text-sm"
				>
					<option value="">{t('catalog.allLanguages')}</option>
					<option value="de">{t('settings.language.de')}</option>
					<option value="en">{t('settings.language.en')}</option>
				</select>
				<button
					type="submit"
					disabled={busy || query.trim().length < 2}
					class="inline-flex items-center gap-1.5 rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
				>
					<Search class="size-4" aria-hidden="true" />
					{t('catalog.search')}
				</button>
				{#if typedAsin}
					<button
						type="button"
						onclick={() => typedAsin && start({ edition_asin: typedAsin }, typedAsin)}
						disabled={busy}
						class={button}
					>
						{t('existing.asAsin', { asin: typedAsin })}
					</button>
				{/if}
			</form>
			{#if hits !== null}
				{#if hits.length === 0}
					<p class="text-sm text-fg-muted">{t('catalog.noHits', { query: query.trim() })}</p>
				{:else}
					<ul class="grid gap-1.5">
						{#each hits as hit (hit.asin)}
							<li
								class="flex items-center gap-3 rounded-md border border-border bg-surface px-3 py-2"
							>
								<Cover url={hit.cover_url} size="sm" />
								<div class="grid min-w-0 flex-1 gap-0.5 text-sm">
									<p class="font-medium">
										<LanguageBadge language={hit.language} expected={entry.parsed.language} />
										{hit.title}
									</p>
									<p class="text-fg-muted">
										{hit.authors.join(', ')}
										{#if hit.series[0]}
											· {hit.series[0].position
												? t('edition.seriesVolume', {
														series: hit.series[0].name,
														position: hit.series[0].position
													})
												: hit.series[0].name}
										{/if}
										{#if hit.abridged}· {t('edition.abridged')}{/if}
										· {hit.asin}
									</p>
								</div>
								<button
									type="button"
									onclick={() => start({ edition_asin: hit.asin }, hit.title)}
									disabled={busy}
									class={button}
								>
									{t('existing.import')}
								</button>
							</li>
						{/each}
					</ul>
				{/if}
			{/if}
		{/if}
	{/if}
	{#if problem}
		<p class="text-sm text-danger" role="alert">{problem}</p>
	{/if}
</li>
