<script lang="ts">
	import { resolve } from '$app/paths';
	import { problemOf } from '#lib/api/problems.ts';
	import { getSpace, type SpaceFigures } from '#lib/api/stats.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { formatBytes } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import StatsTabs from '#lib/stats/StatsTabs.svelte';
	import { formatCount } from '#lib/stats/figures.ts';
	import { RefreshCw } from '@lucide/svelte';
	import { onMount } from 'svelte';

	let space = $state<SpaceFigures | null>(null);
	let problem = $state<string | null>(null);
	let loading = $state(true);

	async function load(refresh = false): Promise<void> {
		loading = true;
		try {
			space = await getSpace(refresh);
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			loading = false;
		}
	}

	onMount(() => {
		void load();
	});

	const locale = $derived(i18n.locale);
	const count = (value: number) => formatCount(value, locale);
	const bytes = (value: number) => formatBytes(value, locale);
</script>

<PageHeader title={t('stats.title')}>
	{#snippet actions()}
		<button
			type="button"
			onclick={() => load(true)}
			disabled={loading}
			class="flex items-center gap-2 rounded-md border border-border bg-surface-raised px-3 py-1.5 text-sm font-medium hover:bg-surface-sunken disabled:opacity-60"
		>
			<RefreshCw class={['size-4', loading && 'animate-spin']} aria-hidden="true" />
			{t('stats.refresh')}
		</button>
	{/snippet}
</PageHeader>

<div class="grid max-w-5xl grid-cols-[minmax(0,1fr)] gap-6">
	<StatsTabs />

	{#if problem && !space}
		<p role="alert" class="rounded-lg border border-border bg-surface-raised px-4 py-6 text-danger">
			{problem}
		</p>
	{:else if !space}
		<p class="text-fg-muted">{t('common.loading')}</p>
	{:else}
		<section
			class={[
				'grid grid-cols-[minmax(0,1fr)] gap-4 rounded-lg border border-border bg-surface-raised px-4 py-4 transition-opacity',
				loading && 'opacity-60'
			]}
			aria-labelledby="space-title"
		>
			<div>
				<h2 id="space-title" class="font-semibold">{t('stats.space.title')}</h2>
				<p class="mt-0.5 text-sm text-fg-muted">{t('stats.space.help')}</p>
			</div>

			{#if space.status !== 'ok'}
				<div class="grid justify-items-start gap-1 text-sm">
					<p class={space.status === 'unavailable' ? 'text-danger' : 'text-fg-muted'}>
						{space.message}
					</p>
					<a href={resolve('/settings/connections')} class="link">
						{t('stats.listening.settings')}
					</a>
				</div>
			{:else if space.failed_accounts > 0}
				<p class="text-sm text-warn">
					{t('stats.space.failed', { count: count(space.failed_accounts) })}
				</p>
			{/if}

			{#if space.people.length === 0}
				<p class="text-sm text-fg-muted">{t('stats.space.none')}</p>
			{:else}
				<div class="overflow-x-auto">
					<table class="w-full text-left text-sm">
						<thead class="text-xs text-fg-muted">
							<tr>
								<th scope="col" class="py-1 pr-3 font-medium">{t('stats.col.person')}</th>
								<th scope="col" class="py-1 pr-3 text-right font-medium"
									>{t('stats.space.books')}</th
								>
								<th scope="col" class="py-1 pr-3 text-right font-medium">{t('stats.col.size')}</th>
								<th scope="col" class="py-1 pr-3 text-right font-medium"
									>{t('stats.space.unheard')}</th
								>
								<th scope="col" class="py-1 text-right font-medium"
									>{t('stats.space.unheardSize')}</th
								>
							</tr>
						</thead>
						<tbody class="divide-y divide-border">
							{#each space.people as person (person.login)}
								<tr>
									<td class="py-1.5 pr-3">
										{person.name ?? person.login}
										{#if person.name && person.name !== person.login}
											<span class="text-fg-muted">({person.login})</span>
										{/if}
									</td>
									<td class="py-1.5 pr-3 text-right tabular-nums">{count(person.books)}</td>
									<td class="py-1.5 pr-3 text-right whitespace-nowrap tabular-nums">
										{bytes(person.size_bytes)}
									</td>
									<td class="py-1.5 pr-3 text-right tabular-nums">
										{person.unheard_books === null ? '–' : count(person.unheard_books)}
									</td>
									<td class="py-1.5 text-right whitespace-nowrap tabular-nums">
										{person.unheard_bytes === null ? '–' : bytes(person.unheard_bytes)}
									</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			{/if}
		</section>
	{/if}
</div>
