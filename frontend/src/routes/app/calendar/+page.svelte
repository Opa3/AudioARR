<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import type { Language } from '#lib/api/catalog.ts';
	import { getReleaseCalendar, type ReleaseCalendar } from '#lib/api/discover.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import {
		fullDayLabel,
		groupByMonth,
		isPersonal,
		monthLabel,
		weekdayLabel
	} from '#lib/discover/calendar.ts';
	import { defaultLanguage, languageParam } from '#lib/discover/language.ts';
	import LanguageFilter from '#lib/discover/LanguageFilter.svelte';
	import ReleaseEntry from '#lib/discover/ReleaseEntry.svelte';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { reloadOnLive } from '#lib/live.ts';

	// The release calendar (docs/entdecken.md#kalender): what comes out in one language, by
	// month and day. A book asked for from here (in its sheet or on its page) waits and is
	// searched from its release day on.
	let preferred = $state<Language | null>(null);
	$effect(() => {
		void defaultLanguage().then((language) => (preferred = language));
	});
	const language = $derived(languageParam(page.url) ?? preferred);

	let calendar = $state<ReleaseCalendar | null>(null);
	let problem = $state<string | null>(null);
	let scope = $state<'all' | 'mine'>('all');

	async function load(wanted: Language): Promise<void> {
		try {
			const found = await getReleaseCalendar(wanted);
			// The answer of a language the page has left by now is dropped.
			if (wanted === language) calendar = found;
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		if (language) void load(language);
	});

	// A request was approved, withdrawn or made elsewhere, or a release day moved.
	$effect(() =>
		reloadOnLive(
			() => {
				if (language) void load(language);
			},
			{ kinds: ['wish.', 'book.'] }
		)
	);

	async function choose(next: Language): Promise<void> {
		calendar = null;
		await goto(resolve(`/app/calendar?language=${next}`), { replace: true, reset: false });
	}

	const shown = $derived(
		(calendar?.items ?? []).filter((item) => scope === 'all' || isPersonal(item))
	);
	const months = $derived(groupByMonth(shown));
</script>

<svelte:head>
	<title>{t('releases.title')} · AudioARR</title>
</svelte:head>

<PageHeader
	title={t('releases.title')}
	note={calendar ? t('releases.count', { count: shown.length }) : undefined}
>
	{#snippet actions()}
		<div
			role="group"
			aria-label={t('releases.scope')}
			class="inline-flex rounded-md border border-border p-[0.1875rem] text-[0.8125rem]"
		>
			{#each ['all', 'mine'] as const as choice (choice)}
				<button
					type="button"
					onclick={() => (scope = choice)}
					aria-pressed={scope === choice}
					class={[
						'rounded-sm px-2.5 py-1 font-bold',
						scope === choice ? 'bg-surface-hover text-fg' : 'text-fg-faint hover:text-fg'
					]}
				>
					{t(`releases.scope.${choice}`)}
				</button>
			{/each}
		</div>
		{#if language}<LanguageFilter value={language} onchange={choose} />{/if}
	{/snippet}
</PageHeader>

<div class="grid max-w-4xl grid-cols-1 gap-6" data-page="detail">
	<p class="text-sm text-fg-muted">{t('releases.help')}</p>

	{#if problem}
		<p class="text-danger" role="alert">{problem}</p>
	{:else if calendar === null}
		<p class="text-fg-muted">{t('common.loading')}</p>
	{:else}
		{#if calendar.incomplete}
			<p class="text-sm text-warn" role="status">{t('releases.incomplete')}</p>
		{/if}
		{#if months.length === 0}
			<div
				class="grid justify-items-center gap-3 rounded-lg border border-dashed border-border px-4 py-10 text-center text-fg-muted"
			>
				<p>{t(scope === 'mine' ? 'releases.emptyMine' : 'releases.empty')}</p>
				<a href={resolve('/app')} class="link">{t('app.requests.discover')}</a>
			</div>
		{/if}
		{#each months as month (month.key)}
			<section class="grid grid-cols-1 gap-2.5" aria-labelledby={`month-${month.key}`}>
				<h2 id={`month-${month.key}`} class="flex items-baseline gap-2.5 title-section">
					{monthLabel(month.key, i18n.locale)}
					<span class="font-sans text-sm font-normal text-fg-muted tabular-nums">{month.count}</span
					>
				</h2>
				<div class="divide-y divide-border rounded-lg border border-border bg-surface-raised">
					{#each month.days as day (day.date)}
						{@const isToday = day.date === calendar.today}
						<div class="grid grid-cols-[3.25rem_minmax(0,1fr)] sm:grid-cols-[4.5rem_minmax(0,1fr)]">
							<div
								class="flex flex-col items-center gap-1 border-r border-border px-1 py-4 text-center"
							>
								<span
									class={[
										'text-[0.6875rem] font-bold tracking-wide uppercase',
										isToday ? 'text-fg' : 'text-fg-faint'
									]}
									aria-hidden="true"
								>
									{isToday ? t('releases.today') : weekdayLabel(day.date, i18n.locale)}
								</span>
								<span class="text-2xl leading-none font-semibold tabular-nums" aria-hidden="true">
									{Number(day.date.slice(8))}
								</span>
								<span class="sr-only">{fullDayLabel(day.date, i18n.locale)}</span>
							</div>
							<ul class="divide-y divide-border">
								{#each day.items as item (item.asin)}
									<ReleaseEntry hit={item} today={calendar.today} />
								{/each}
							</ul>
						</div>
					{/each}
				</div>
			</section>
		{/each}
	{/if}
</div>
