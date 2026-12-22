<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { listExisting, type ExistingDownloads } from '#lib/api/imports.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import EmptyState from '#lib/components/EmptyState.svelte';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import ExistingRow from '#lib/imports/ExistingRow.svelte';
	import { ArrowLeft, FolderSearch } from '@lucide/svelte';

	// The folder lives in the address, so the back button returns to the folder above.
	const path = $derived(page.url.searchParams.get('path'));

	let everything = $state(false);
	let filter = $state('');
	let listing = $state<ExistingDownloads | null>(null);
	let problem = $state<string | null>(null);

	async function load(folder: string | null, all: boolean): Promise<void> {
		listing = null;
		problem = null;
		try {
			listing = await listExisting(folder, all);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void load(path, everything);
	});

	async function open(folder: string): Promise<void> {
		filter = '';
		await goto(resolve(`/activity/existing?${new URLSearchParams({ path: folder })}`));
	}

	/** The folders from the download folder down to the listed one. */
	const crumbs = $derived.by(() => {
		if (!listing) return [];
		const { root, folder } = listing;
		const parts = folder.slice(root.length).split('/').filter(Boolean);
		const found = [{ label: root, path: root }];
		let current = root;
		for (const part of parts) {
			current = `${current.replace(/\/$/, '')}/${part}`;
			found.push({ label: part, path: current });
		}
		return found;
	});

	const shown = $derived.by(() => {
		const words = filter.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
		const entries = listing?.entries ?? [];
		if (words.length === 0) return entries;
		return entries.filter((entry) => {
			const text = [entry.name, entry.parsed.title, ...entry.parsed.authors]
				.filter(Boolean)
				.join(' ')
				.toLocaleLowerCase();
			return words.every((word) => text.includes(word));
		});
	});
</script>

<p class="mb-2">
	<a
		href={resolve('/activity')}
		class="inline-flex items-center gap-1 text-sm text-fg-muted hover:text-fg"
	>
		<ArrowLeft class="size-4" aria-hidden="true" />
		{t('activity.title')}
	</a>
</p>

<PageHeader title={t('existing.title')} />

<div class="grid max-w-4xl gap-4 uw:max-w-none">
	<p class="text-sm text-fg-muted">{t('existing.help')}</p>

	{#if listing}
		<nav aria-label={t('existing.folder')} class="flex flex-wrap items-center gap-1 text-sm">
			{#each crumbs as crumb, index (crumb.path)}
				{#if index > 0}<span class="text-fg-muted" aria-hidden="true">/</span>{/if}
				{#if crumb.path === listing.folder}
					<span class="font-mono font-medium" aria-current="page">{crumb.label}</span>
				{:else}
					<button type="button" onclick={() => open(crumb.path)} class="font-mono link">
						{crumb.label}
					</button>
				{/if}
			{/each}
		</nav>
		{#if listing.roots.length > 1}
			<p class="flex flex-wrap items-center gap-2 text-sm">
				<span class="text-fg-muted">{t('existing.otherRoots')}</span>
				{#each listing.roots.filter((root) => root !== listing?.root) as root (root)}
					<button type="button" onclick={() => open(root)} class="font-mono link">
						{root}
					</button>
				{/each}
			</p>
		{/if}
	{/if}

	<div class="flex flex-wrap items-center justify-between gap-3">
		<label class="sr-only" for="existing-filter">{t('existing.filter')}</label>
		<input
			id="existing-filter"
			type="search"
			bind:value={filter}
			placeholder={t('existing.filter')}
			autocomplete="off"
			class="min-w-0 flex-1 basis-64 rounded-md border border-border bg-surface px-3 py-1.5 text-sm"
		/>
		<label class="flex items-center gap-2 text-sm text-fg-muted">
			<input type="checkbox" bind:checked={everything} class="size-4 accent-accent" />
			{t('existing.everything')}
		</label>
	</div>

	{#if problem}
		<p class="text-danger" role="alert">{problem}</p>
	{:else if listing === null}
		<p class="text-fg-muted">{t('common.loading')}</p>
	{:else}
		{#if !listing.complete}
			<p class="text-sm text-warn">{t('existing.incomplete')}</p>
		{/if}
		{#if shown.length === 0}
			<EmptyState icon={FolderSearch} text={t('existing.empty')} />
		{:else}
			<ul class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised">
				{#each shown as entry (entry.path)}
					<ExistingRow {entry} onopen={open} />
				{/each}
			</ul>
		{/if}
		{#if listing.hidden > 0 && !everything}
			<p class="text-sm text-fg-muted">{t('existing.hidden', { count: listing.hidden })}</p>
		{/if}
	{/if}
</div>
