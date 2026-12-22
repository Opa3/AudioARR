<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { listLists, type ImportList } from '#lib/api/lists.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { reloadOnLive } from '#lib/live.ts';
	import { ListPlus } from '@lucide/svelte';
	import ListForm from './ListForm.svelte';
	import ListStatus from './ListStatus.svelte';
	import { SUMMARY_STATES, sourceLabel, stateLabel } from './labels';

	/**
	 * The connected lists (UP-20). In the admin area everyone's, in the request app the own
	 * ones. A new list opens on its own page right away, where its first sync shows up.
	 */
	let { area }: { area: 'admin' | 'app' } = $props();
	const admin = $derived(area === 'admin');

	let lists = $state<ImportList[] | null>(null);
	let problem = $state<string | null>(null);
	let adding = $state(false);

	async function load(): Promise<void> {
		try {
			lists = await listLists(!admin);
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void load();
	});
	$effect(() => reloadOnLive(load, { kinds: ['list.', 'wish.'] }));

	// While a list is synced, its numbers change without an event: look again now and then.
	const syncing = $derived(lists?.some((list) => list.syncing) ?? false);
	$effect(() => {
		if (!syncing) return;
		const timer = setInterval(() => void load(), 4000);
		return () => clearInterval(timer);
	});

	async function saved(list: ImportList): Promise<void> {
		adding = false;
		lists = [...(lists ?? []), list];
		const id = String(list.id);
		await goto(admin ? resolve('/lists/[id]', { id }) : resolve('/app/profile/lists/[id]', { id }));
	}

	const numberFormat = $derived(new Intl.NumberFormat(i18n.locale));
</script>

<section class="grid gap-4">
	{#if !adding}
		<div>
			<button
				type="button"
				onclick={() => (adding = true)}
				class="inline-flex items-center gap-2 rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg"
			>
				<ListPlus class="size-4" aria-hidden="true" />
				{t('lists.add')}
			</button>
		</div>
	{:else}
		<ListForm {admin} onsaved={saved} oncancel={() => (adding = false)} />
	{/if}

	{#if problem}
		<div class="grid justify-items-start gap-3" role="alert">
			<p class="text-danger">{problem}</p>
			<button
				type="button"
				onclick={load}
				class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg"
			>
				{t('common.retry')}
			</button>
		</div>
	{:else if lists === null}
		<p class="text-fg-muted">{t('common.loading')}</p>
	{:else if lists.length === 0}
		<p class="rounded-lg border border-dashed border-border px-4 py-8 text-center text-fg-muted">
			{t('lists.empty')}
		</p>
	{:else}
		<ul class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised">
			{#each lists as list (list.id)}
				<li class="grid gap-1.5 px-4 py-3">
					<div class="flex flex-wrap items-baseline gap-x-3 gap-y-1">
						<a
							href={admin
								? resolve('/lists/[id]', { id: String(list.id) })
								: resolve('/app/profile/lists/[id]', { id: String(list.id) })}
							class="font-medium hover:underline">{list.name}</a
						>
						<span class="text-sm text-fg-muted">
							{t(sourceLabel(list.source))}
							{#if admin}· {t('lists.of', { owner: list.owner_name || list.owner })}{/if}
						</span>
					</div>
					<ListStatus {list} />
					<p class="flex flex-wrap gap-x-3 gap-y-1 text-xs text-fg-muted">
						{#each SUMMARY_STATES as state (state)}
							{#if list.counts[state]}
								{@const count = numberFormat.format(list.counts[state] ?? 0)}
								<span>{t(stateLabel(state, area))}: {count}</span>
							{/if}
						{/each}
						{#if list.removed > 0}
							<span>{t('lists.removed', { count: list.removed })}</span>
						{/if}
					</p>
				</li>
			{/each}
		</ul>
	{/if}
</section>
