<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import {
		ITEM_STATES,
		deleteList,
		getList,
		listItems,
		syncList,
		uploadExport,
		type ImportList,
		type ListItem,
		type ListItemState
	} from '#lib/api/lists.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { formatDateTime } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { reloadOnLive } from '#lib/live.ts';
	import { ExternalLink, RefreshCw } from '@lucide/svelte';
	import { untrack } from 'svelte';
	import AudibleConnect from './AudibleConnect.svelte';
	import ListForm from './ListForm.svelte';
	import ListItemRow from './ListItemRow.svelte';
	import ListStatus from './ListStatus.svelte';
	import { sourceLabel, stateLabel } from './labels';

	/**
	 * One list (UP-20): its state, its entries by what became of them, and the unclear ones to
	 * decide by hand. `area`: admin area or request app, for the links.
	 */
	let { id, area }: { id: number; area: 'admin' | 'app' } = $props();
	const admin = $derived(area === 'admin');

	const PAGE = 50;
	type Filter = ListItemState | 'all' | 'removed';

	let list = $state<ImportList | null>(null);
	let problem = $state<string | null>(null);
	let filter = $state<Filter>('all');
	let items = $state<ListItem[] | null>(null);
	let total = $state(0);
	let itemsProblem = $state<string | null>(null);
	let editing = $state(false);
	let busy = $state(false);
	let actionProblem = $state<string | null>(null);
	let uploadResult = $state<string | null>(null);

	// The export is read only when uploaded, an Audible list only once it is connected.
	const fetched = $derived(
		list !== null &&
			list.source !== 'goodreads_export' &&
			(list.source !== 'audible' || (list.audible?.connected ?? false))
	);
	const filters = $derived.by((): Filter[] => {
		const found = ITEM_STATES.filter((state) => state === filter || (list?.counts[state] ?? 0) > 0);
		const removed = filter === 'removed' || (list?.removed ?? 0) > 0;
		return ['all', ...found, ...(removed ? (['removed'] as const) : [])];
	});

	async function loadList(): Promise<void> {
		try {
			list = await getList(id);
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function loadItems(more = false): Promise<void> {
		try {
			const page = await listItems(id, {
				state: filter === 'all' || filter === 'removed' ? undefined : [filter],
				removed: filter === 'removed',
				offset: more ? (items?.length ?? 0) : 0,
				limit: more ? PAGE : Math.max(PAGE, items?.length ?? 0)
			});
			items = more ? [...(items ?? []), ...page.items] : page.items;
			total = page.total;
			itemsProblem = null;
		} catch (cause) {
			itemsProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	function reload(): void {
		void loadList();
		void loadItems();
	}

	$effect(() => {
		void id;
		void loadList();
	});
	$effect(() => {
		void id;
		void filter;
		untrack(() => {
			items = null;
			void loadItems();
		});
	});
	$effect(() => reloadOnLive(reload, { kinds: ['list.', 'wish.'] }));

	// While the list is synced its entries change without an event: look again now and then.
	const syncing = $derived(list?.syncing ?? false);
	$effect(() => {
		if (!syncing) return;
		const timer = setInterval(reload, 4000);
		return () => clearInterval(timer);
	});

	async function run(action: () => Promise<unknown>): Promise<void> {
		busy = true;
		actionProblem = null;
		try {
			await action();
		} catch (cause) {
			actionProblem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	async function syncNow(): Promise<void> {
		await run(async () => {
			await syncList(id);
			if (list) list = { ...list, syncing: true };
		});
	}

	async function remove(): Promise<void> {
		if (!list || !window.confirm(t('lists.deleteConfirm', { name: list.name }))) return;
		await run(async () => {
			await deleteList(id);
			await goto(admin ? resolve('/lists') : resolve('/app/profile/lists'));
		});
	}

	async function upload(event: Event & { currentTarget: HTMLInputElement }): Promise<void> {
		const input = event.currentTarget;
		const file = input.files?.[0];
		if (!file) return;
		uploadResult = null;
		await run(async () => {
			const result = await uploadExport(id, file);
			uploadResult = t('lists.export.uploaded', { entries: result.entries, added: result.added });
			reload();
		});
		input.value = '';
	}

	function changed(item: ListItem): void {
		items = items?.map((entry) => (entry.id === item.id ? item : entry)) ?? null;
		void loadList();
	}

	function saved(updated: ImportList): void {
		list = updated;
		editing = false;
	}

	function filterLabel(choice: Filter): string {
		if (choice === 'all') return t('lists.items.all');
		if (choice === 'removed') return `${t('lists.items.gone')} (${list?.removed ?? 0})`;
		return `${t(stateLabel(choice, area))} (${list?.counts[choice] ?? 0})`;
	}

	const buttonClass =
		'inline-flex items-center gap-2 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50';
</script>

<svelte:head>
	<title>{list?.name ?? t('lists.title')} · AudioARR</title>
</svelte:head>

{#if problem}
	<div class="grid justify-items-start gap-3" role="alert">
		<p class="text-danger">{problem}</p>
		<button
			type="button"
			onclick={loadList}
			class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg"
		>
			{t('common.retry')}
		</button>
	</div>
{:else if list === null}
	<p class="text-fg-muted">{t('common.loading')}</p>
{:else}
	<PageHeader title={list.name}>
		{#snippet actions()}
			{#if fetched}
				<button
					type="button"
					onclick={syncNow}
					disabled={busy || list?.syncing}
					class={buttonClass}
				>
					<RefreshCw class="size-4" aria-hidden="true" />
					{t('lists.syncNow')}
				</button>
			{/if}
			{#if !editing}
				<button type="button" onclick={() => (editing = true)} class={buttonClass}>
					{t('lists.edit')}
				</button>
			{/if}
		{/snippet}
	</PageHeader>

	<div class="grid gap-6">
		{#if editing}
			<ListForm {list} {admin} onsaved={saved} oncancel={() => (editing = false)} />
		{:else}
			<section class="grid gap-3 rounded-lg border border-border bg-surface-raised p-4">
				<p class="flex flex-wrap items-center gap-x-2 text-sm">
					<span class="font-medium">{t(sourceLabel(list.source))}</span>
					{#if list.goodreads}
						<a
							href={list.goodreads.url}
							target="_blank"
							rel="external noreferrer"
							class="inline-flex items-center gap-1 text-fg-muted hover:underline"
						>
							{list.goodreads.shelf}
							<ExternalLink class="size-3.5" aria-hidden="true" />
						</a>
					{:else if list.hardcover}
						<span class="text-fg-muted">
							{list.hardcover.list_name ??
								t(
									list.hardcover.status === 2
										? 'lists.hardcover.status.2'
										: 'lists.hardcover.status.1'
								)}
						</span>
					{:else if list.export}
						<span class="text-fg-muted">{list.export.shelf}</span>
					{:else if list.audible}
						<span class="text-fg-muted">
							{t(`lists.audible.marketplace.${list.audible.marketplace}`)}
						</span>
					{/if}
					{#if admin}
						<span class="text-fg-muted"
							>· {t('lists.of', { owner: list.owner_name || list.owner })}</span
						>
					{/if}
				</p>
				<p class="text-sm text-fg-muted">
					{t(list.action === 'watch' ? 'lists.action.watch' : 'lists.action.request')} ·
					{t(`settings.language.${list.effective_language}`)}
				</p>
				<ListStatus {list} />

				{#if list.source === 'audible'}
					<AudibleConnect {list} onconnected={(updated) => (list = updated)} />
				{/if}
				{#if list.source === 'goodreads_export'}
					<div class="grid gap-2 border-t border-border pt-3 text-sm">
						<p class="text-fg-muted">
							{#if list.export?.file_name && list.export.imported_at}
								{t('lists.export.last', {
									file: list.export.file_name,
									when: formatDateTime(list.export.imported_at, i18n.locale)
								})}
							{:else}
								{t('lists.export.none')}
							{/if}
						</p>
						<label class="w-fit cursor-pointer {buttonClass}">
							{t('lists.export.upload')}
							<input
								type="file"
								accept=".csv,text/csv"
								class="sr-only"
								disabled={busy}
								onchange={upload}
							/>
						</label>
						<p class="text-xs text-fg-muted">{t('lists.export.help')}</p>
						{#if uploadResult}
							<p class="text-ok" aria-live="polite">{uploadResult}</p>
						{/if}
					</div>
				{/if}
				{#if actionProblem}
					<p class="text-sm text-danger" role="alert">{actionProblem}</p>
				{/if}
				<div>
					<!-- Red only in the admin area; the request app has none, the question asks first. -->
					<button
						type="button"
						onclick={remove}
						disabled={busy}
						class={[
							'rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50',
							admin && 'text-danger'
						]}
					>
						{t('lists.delete')}
					</button>
				</div>
			</section>
		{/if}

		<section class="grid gap-3">
			<div class="flex flex-wrap items-center justify-between gap-3">
				<h2 class="font-semibold">{t('lists.items')}</h2>
				<label class="flex items-center gap-2 text-sm">
					{t('lists.items.filter')}
					<select
						bind:value={filter}
						class="rounded-md border border-border bg-surface px-2 py-1 text-sm text-fg"
					>
						{#each filters as choice (choice)}
							<option value={choice}>{filterLabel(choice)}</option>
						{/each}
					</select>
				</label>
			</div>
			{#if itemsProblem}
				<p class="text-danger" role="alert">{itemsProblem}</p>
			{:else if items === null}
				<p class="text-fg-muted">{t('common.loading')}</p>
			{:else if items.length === 0}
				<p
					class="rounded-lg border border-dashed border-border px-4 py-8 text-center text-fg-muted"
				>
					{t('lists.items.empty')}
				</p>
			{:else}
				<ul class="divide-y divide-border rounded-lg border border-border bg-surface-raised">
					{#each items as item (item.id)}
						<ListItemRow {item} listId={id} {admin} onchange={changed} />
					{/each}
				</ul>
				{#if items.length < total}
					<div>
						<button type="button" onclick={() => loadItems(true)} class={buttonClass}>
							{t('lists.items.more')}
						</button>
					</div>
				{/if}
			{/if}
		</section>
	</div>
{/if}
