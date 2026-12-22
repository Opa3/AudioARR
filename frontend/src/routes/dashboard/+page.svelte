<script lang="ts">
	import { resolve } from '$app/paths';
	import {
		columns,
		getDashboard,
		type ColumnName,
		type Dashboard,
		type OtherApp
	} from '#lib/api/dashboard.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import ItemRow from '#lib/dashboard/ItemRow.svelte';
	import { appName } from '#lib/dashboard/kinds.ts';
	import { formatDays } from '#lib/dashboard/span.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { reloadOnLive } from '#lib/live.ts';
	import { LayoutPanelTop } from '@lucide/svelte';

	/**
	 * The shared overview of AudioARR and Filmarr (docs/gesamtuebersicht.md): what is stuck, what
	 * loads and what is new, both apps in three columns. The page is for admins and has to be
	 * switched on (Einstellungen → Verbindungen). AudioARR's own part follows the live events;
	 * Filmarr sends none, so the page asks again every minute.
	 */
	const REFRESH = 60_000;

	let data = $state<Dashboard | null>(null);
	let failed = $state(false);

	async function load(): Promise<void> {
		try {
			data = await getDashboard(i18n.locale);
			failed = false;
		} catch {
			failed = true;
		}
	}

	$effect(() => {
		// The sentences in the items are in the language of the page: a new language, a new load.
		void i18n.locale;
		void load();
		const timer = setInterval(() => void load(), REFRESH);
		const stop = reloadOnLive(() => void load(), {
			kinds: ['wish.', 'release.', 'download.', 'import.', 'm4b.', 'report.', 'library.']
		});
		return () => {
			clearInterval(timer);
			stop();
		};
	});

	const heading = {
		stuck: 'dashboard.stuck.title',
		loading: 'dashboard.loading.title',
		recent: 'dashboard.recent.title'
	} as const;
	const none = {
		stuck: 'dashboard.stuck.none',
		loading: 'dashboard.loading.none',
		recent: 'dashboard.recent.none'
	} as const;

	function aboutColumn(column: ColumnName, days: number): string {
		if (column === 'stuck') return t('dashboard.stuck.text');
		if (column === 'loading') return t('dashboard.loading.text');
		return t('dashboard.recent.text', { span: formatDays(days, i18n.locale) });
	}

	const notes = $derived<Record<Exclude<OtherApp['state'], 'ok'>, string>>({
		not_set_up: t('dashboard.other.not_set_up'),
		unreachable: t('dashboard.other.unreachable'),
		refused: t('dashboard.other.refused'),
		outdated: t('dashboard.other.outdated'),
		invalid: t('dashboard.other.invalid')
	});

	const primary =
		'inline-flex h-9 items-center justify-center rounded-md bg-accent px-4 text-sm font-bold text-accent-fg';
</script>

<PageHeader title={t('dashboard.title')} note={t('dashboard.note')} />

{#if failed && !data}
	<div class="grid justify-items-start gap-3" role="alert">
		<p class="text-danger">{t('dashboard.error')}</p>
		<button
			type="button"
			onclick={load}
			class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg"
		>
			{t('common.retry')}
		</button>
	</div>
{:else if !data}
	<p class="text-fg-muted">{t('common.loading')}</p>
{:else if !data.enabled}
	<div
		class="grid max-w-xl justify-items-start gap-3 rounded-lg border border-dashed border-border bg-surface-raised px-6 py-8"
	>
		<LayoutPanelTop class="size-8 text-fg-muted" aria-hidden="true" />
		<p class="text-lg font-semibold">{t('dashboard.off.title')}</p>
		<p class="text-fg-muted">{t('dashboard.off.text')}</p>
		<a href={resolve('/settings/connections')} class={primary}>{t('dashboard.off.open')}</a>
	</div>
{:else}
	<div class="grid max-w-[84rem] gap-8 uw:max-w-none">
		{#if data.other && data.other.state !== 'ok'}
			<div class="grid gap-1 border-y border-border py-3 text-[0.84375rem]" role="status">
				<p class="font-semibold text-warn">
					{t('dashboard.other.title', { app: appName(data.other.app) })}
				</p>
				<p class="text-fg-muted">{notes[data.other.state]}</p>
				{#if data.other.message && data.other.state !== 'not_set_up'}
					<p class="text-xs [overflow-wrap:anywhere] text-fg-faint">{data.other.message}</p>
				{/if}
				<p>
					<a
						href={resolve('/settings/connections')}
						class="font-semibold text-fg-muted hover:text-fg"
					>
						{data.other.state === 'not_set_up'
							? t('dashboard.other.connect')
							: t('dashboard.other.check')}
					</a>
				</p>
			</div>
		{/if}

		<div class="grid grid-cols-[minmax(0,1fr)] items-start gap-x-10 gap-y-8 xl:grid-cols-3">
			{#each columns as name (name)}
				{@const column = data[name]}
				<section aria-labelledby={`dashboard-${name}`}>
					<div class="flex items-baseline gap-3 pb-1">
						<h2 id={`dashboard-${name}`} class="flex-1 title-section">{t(heading[name])}</h2>
						<span class="text-[0.84375rem] text-fg-muted tabular-nums">{column.total}</span>
					</div>
					<p class="pb-3 text-[0.84375rem] text-fg-faint">{aboutColumn(name, data.new_days)}</p>
					{#if column.items.length === 0}
						<p class="border-y border-border py-5 text-fg-muted">{t(none[name])}</p>
					{:else}
						<ul class="border-b border-border" aria-label={t(heading[name])}>
							{#each column.items as item (`${item.app}:${item.id}`)}
								<ItemRow {item} column={name} />
							{/each}
						</ul>
						{#if column.total > column.items.length}
							<p class="pt-2.5 text-[0.8125rem] text-fg-muted">
								{t('dashboard.more', { count: column.total - column.items.length })}
							</p>
						{/if}
					{/if}
				</section>
			{/each}
		</div>
	</div>
{/if}
