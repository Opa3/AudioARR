<script lang="ts">
	import { resolve } from '$app/paths';
	import {
		getCalendar,
		getWanted,
		type CalendarEntry,
		type WantedEntry
	} from '#lib/api/library.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import EmptyState from '#lib/components/EmptyState.svelte';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { formatDate, formatDateTime, isUndated } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import BookRow from '#lib/library/BookRow.svelte';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { wishStatusLabel, wishStatusTone } from '#lib/wishes/labels.ts';
	import { SearchCheck } from '@lucide/svelte';
	import { onMount } from 'svelte';

	let wanted = $state<WantedEntry[] | null>(null);
	let entries = $state<CalendarEntry[] | null>(null);
	let problem = $state<string | null>(null);
	let onlyMissing = $state(false);

	onMount(async () => {
		try {
			[wanted, entries] = await Promise.all([getWanted(), getCalendar()]);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	});

	/** Today as YYYY-MM-DD in local time, comparable with release dates. */
	function today(): string {
		const now = new Date();
		const month = String(now.getMonth() + 1).padStart(2, '0');
		const day = String(now.getDate()).padStart(2, '0');
		return `${now.getFullYear()}-${month}-${day}`;
	}

	function day(iso: string): string {
		// A plain date, read as local noon so no time zone moves it to another day.
		return formatDate(`${iso}T12:00:00`, i18n.locale);
	}

	function monthLabel(iso: string): string {
		return new Intl.DateTimeFormat(i18n.locale, { month: 'long', year: 'numeric' }).format(
			new Date(`${iso}T12:00:00`)
		);
	}

	const shown = $derived(
		(entries ?? []).filter((entry) => !onlyMissing || entry.state === 'missing')
	);
	const upcoming = $derived(shown.filter((entry) => entry.release_date > today()));
	const recent = $derived(shown.filter((entry) => entry.release_date <= today()).reverse());
	const months = $derived.by(() => {
		const groups: { key: string; label: string; entries: CalendarEntry[] }[] = [];
		for (const entry of upcoming) {
			const key = entry.release_date.slice(0, 7);
			let group = groups.at(-1);
			if (!group || group.key !== key) {
				group = { key, label: monthLabel(entry.release_date), entries: [] };
				groups.push(group);
			}
			group.entries.push(entry);
		}
		return groups;
	});

	function note(entry: CalendarEntry): string {
		const date =
			entry.release_date > today()
				? t('calendar.releasedOn', { date: day(entry.release_date) })
				: t('calendar.releasedAt', { date: day(entry.release_date) });
		return entry.monitored && entry.state === 'missing'
			? `${date} · ${t('calendar.monitored')}`
			: date;
	}

	function searchNote(entry: WantedEntry): string {
		if (entry.waiting_for_release && entry.release_date) {
			if (isUndated(entry.release_date)) return t('calendar.waitsForReleaseOpen');
			return t('calendar.waitsForRelease', { date: day(entry.release_date) });
		}
		const parts = [];
		if (entry.last_searched_at) {
			parts.push(
				t('calendar.lastSearched', { when: formatDateTime(entry.last_searched_at, i18n.locale) })
			);
		}
		parts.push(
			entry.next_search_at
				? t('calendar.nextSearch', { when: formatDateTime(entry.next_search_at, i18n.locale) })
				: t('calendar.searchSoon')
		);
		return parts.join(' · ');
	}
</script>

<PageHeader title={t('calendar.title')} />
<p class="mb-4 max-w-4xl text-sm text-fg-muted">{t('calendar.help')}</p>

{#if problem}
	<p class="text-danger" role="alert">{problem}</p>
{:else if wanted === null || entries === null}
	<p class="text-fg-muted">{t('common.loading')}</p>
{:else}
	<div class="grid max-w-4xl gap-8 uw:max-w-none">
		<section class="grid gap-2" aria-labelledby="wanted-title">
			<h2 id="wanted-title" class="text-lg font-semibold">
				{t('calendar.wanted')}
				<span class="text-sm font-normal text-fg-muted">({wanted.length})</span>
			</h2>
			<p class="text-sm text-fg-muted">{t('calendar.wantedHelp')}</p>
			{#if wanted.length === 0}
				<EmptyState icon={SearchCheck} text={t('calendar.noWanted')} />
			{:else}
				<ul
					class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised"
				>
					{#each wanted as entry (entry.wish_id)}
						<li class="flex flex-wrap items-start justify-between gap-2 px-4 py-3">
							<div class="grid min-w-0 gap-0.5">
								<p class="font-medium">
									<LanguageBadge language={entry.book.language} />
									<a
										href={resolve('/wishes/[id]', { id: String(entry.wish_id) })}
										class="hover:underline"
									>
										{entry.book.title}
									</a>
								</p>
								<p class="text-sm text-fg-muted">
									{entry.book.authors.map((author) => author.name).join(', ')}
								</p>
								<p class="text-sm text-fg-muted">{searchNote(entry)}</p>
							</div>
							<StatusBadge
								label={t(wishStatusLabel[entry.status])}
								tone={wishStatusTone[entry.status]}
							/>
						</li>
					{/each}
				</ul>
			{/if}
		</section>

		<div class="flex items-center justify-between gap-3">
			<h2 class="text-lg font-semibold">{t('calendar.upcoming')}</h2>
			<label class="flex items-center gap-2 text-sm">
				<input type="checkbox" bind:checked={onlyMissing} class="size-4 accent-accent" />
				{t('calendar.onlyMissing')}
			</label>
		</div>
		{#if months.length === 0}
			<p class="-mt-6 text-sm text-fg-muted">{t('calendar.noUpcoming')}</p>
		{/if}
		{#each months as month (month.key)}
			<section class="-mt-4 grid gap-2" aria-label={month.label}>
				<h3 class="text-sm font-semibold text-fg-muted">{month.label}</h3>
				<ul
					class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised"
				>
					{#each month.entries as entry (entry.id)}
						<BookRow book={entry} note={note(entry)} />
					{/each}
				</ul>
			</section>
		{/each}

		<section class="grid gap-2" aria-labelledby="recent-title">
			<h2 id="recent-title" class="text-lg font-semibold">{t('calendar.recent')}</h2>
			{#if recent.length === 0}
				<p class="text-sm text-fg-muted">{t('calendar.noRecent')}</p>
			{:else}
				<ul
					class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised"
				>
					{#each recent as entry (entry.id)}
						<BookRow book={entry} note={note(entry)} />
					{/each}
				</ul>
			{/if}
		</section>
	</div>
{/if}
