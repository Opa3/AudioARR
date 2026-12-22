<script lang="ts">
	import type { Language } from '#lib/api/catalog.ts';
	import { setMonitoring, type Monitoring } from '#lib/api/library.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { listQualityProfiles, type QualityProfile } from '#lib/api/qualityProfiles.ts';
	import { formatDate, formatDateTime } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { Eye } from '@lucide/svelte';
	import { onMount } from 'svelte';

	let {
		target,
		id,
		monitoring = $bindable(),
		language
	}: {
		target: 'series' | 'authors';
		id: number;
		/** null: never switched on. */
		monitoring: Monitoring | null;
		/** Fixed for a series; an author's books are watched in one chosen language. */
		language?: Language;
	} = $props();

	const languages: Language[] = ['de', 'en'];

	let profiles = $state<QualityProfile[]>([]);
	/** Follows the saved language until the user picks another one. */
	let chosenLanguage = $derived<Language>(monitoring?.language ?? language ?? 'de');
	let busy = $state(false);
	let problem = $state<string | null>(null);

	onMount(async () => {
		try {
			profiles = await listQualityProfiles();
		} catch {
			profiles = [];
		}
	});

	const monitored = $derived(monitoring?.monitored ?? false);
	const profileId = $derived(monitoring?.quality_profile_id ?? null);

	async function save(change: {
		monitored?: boolean;
		quality_profile_id?: number | null;
		language?: Language;
	}): Promise<void> {
		busy = true;
		problem = null;
		const next = {
			monitored: change.monitored ?? monitored,
			quality_profile_id:
				change.quality_profile_id !== undefined ? change.quality_profile_id : profileId,
			...(target === 'authors' ? { language: change.language ?? chosenLanguage } : {})
		};
		try {
			monitoring = await setMonitoring(target, id, next);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	function onProfile(event: Event): void {
		const value = (event.currentTarget as HTMLSelectElement).value;
		void save({ quality_profile_id: value === '' ? null : Number(value) });
	}

	function onLanguage(event: Event): void {
		chosenLanguage = (event.currentTarget as HTMLSelectElement).value as Language;
		if (monitored) void save({ language: chosenLanguage });
	}

	const fieldId = $derived(`monitor-${target}-${id}`);
</script>

<section
	class="grid gap-3 rounded-lg border border-border bg-surface-raised px-4 py-3"
	aria-labelledby={`${fieldId}-title`}
>
	<div class="flex flex-wrap items-center justify-between gap-3">
		<h2 id={`${fieldId}-title`} class="flex items-center gap-2 font-semibold">
			<Eye class="size-4" aria-hidden="true" />
			{t('monitor.title')}
		</h2>
		<label class="flex items-center gap-2 text-sm font-medium">
			<input
				type="checkbox"
				checked={monitored}
				disabled={busy}
				onchange={(event) => save({ monitored: event.currentTarget.checked })}
				class="size-4 accent-accent"
			/>
			{target === 'series' ? t('monitor.series') : t('monitor.author')}
		</label>
	</div>
	<div class="flex flex-wrap gap-4">
		{#if target === 'authors'}
			<div class="grid gap-1">
				<label for={`${fieldId}-language`} class="text-sm text-fg-muted">
					{t('monitor.language')}
				</label>
				<select
					id={`${fieldId}-language`}
					value={chosenLanguage}
					disabled={busy}
					onchange={onLanguage}
					class="rounded-md border border-border bg-surface px-3 py-1.5 text-sm"
				>
					{#each languages as option (option)}
						<option value={option}>{t(`settings.language.${option}`)}</option>
					{/each}
				</select>
			</div>
		{/if}
		<div class="grid gap-1">
			<label for={`${fieldId}-profile`} class="text-sm text-fg-muted">{t('monitor.profile')}</label>
			<select
				id={`${fieldId}-profile`}
				value={profileId === null ? '' : String(profileId)}
				disabled={busy}
				onchange={onProfile}
				class="rounded-md border border-border bg-surface px-3 py-1.5 text-sm"
			>
				<option value="">{t('monitor.defaultProfile')}</option>
				{#each profiles as profile (profile.id)}
					<option value={String(profile.id)}>{profile.name}</option>
				{/each}
			</select>
		</div>
	</div>
	<p class="text-sm text-fg-muted" aria-live="polite">
		{#if monitored && monitoring?.since}
			{t('monitor.since', { date: formatDate(monitoring.since, i18n.locale) })}
			{#if monitoring.checked_at}
				· {t('monitor.checked', { when: formatDateTime(monitoring.checked_at, i18n.locale) })}
			{:else}
				· {t('monitor.notChecked')}
			{/if}
		{:else}
			{target === 'series' ? t('monitor.helpSeries') : t('monitor.helpAuthor')}
		{/if}
	</p>
	{#if problem}<p class="text-sm text-danger" role="alert">{problem}</p>{/if}
</section>
