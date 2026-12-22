<script lang="ts">
	import { resolve } from '$app/paths';
	import {
		activeM4bStatuses,
		convertGroup,
		listCandidates,
		listConversions,
		mergeable,
		planGroup,
		type AudioFormat,
		type Candidate,
		type CandidateFilter,
		type Conversion,
		type GroupOptions,
		type M4bEngine,
		type Plan,
		type PlanEntry
	} from '#lib/api/m4b.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { formatBytes } from '#lib/format.ts';
	import { i18n, t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import ConversionCard from '#lib/m4b/ConversionCard.svelte';
	import { chapterSourceLabel, m4bEngineLabel, m4bStatusLabel } from '#lib/m4b/labels.ts';
	import { toneText, type Tone } from '#lib/wishes/labels.ts';
	import { ArrowLeft, Search } from '@lucide/svelte';

	const PAGE = 100;
	const formats: readonly AudioFormat[] = ['mp3', 'm4a', 'm4b', 'flac', 'opus', 'ogg', 'other'];
	type Origin = 'all' | 'managed' | 'existing';

	const actionLabel: Record<PlanEntry['action'], MessageKey> = {
		copy: 'm4bLibrary.plan.action.copy',
		encode: 'm4bLibrary.plan.action.encode',
		skip: 'm4bLibrary.plan.action.skip',
		blocked: 'm4bLibrary.plan.action.blocked'
	};
	const actionTone: Record<PlanEntry['action'], Tone> = {
		copy: 'ok',
		encode: 'ok',
		skip: 'muted',
		blocked: 'danger'
	};

	let query = $state('');
	let format = $state<AudioFormat | ''>('');
	let origin = $state<Origin>('all');
	let candidates = $state<Candidate[] | null>(null);
	let total = $state(0);
	let maxGroup = $state(20);
	let loadingMore = $state(false);
	let problem = $state<string | null>(null);

	let selected = $state<number[]>([]);
	let allowReencode = $state(false);
	let engine = $state<M4bEngine | ''>('');
	let plan = $state<Plan | null>(null);
	/** Selection and options the dry run was made for. */
	let planKey = $state('');
	let busy = $state(false);
	let actionProblem = $state<string | null>(null);
	let notice = $state<string | null>(null);
	let refused = $state<{ title: string; reason: string }[]>([]);

	let conversions = $state<Conversion[] | null>(null);
	let conversionsProblem = $state<string | null>(null);

	function filter(offset = 0): CandidateFilter {
		return {
			q: query.trim() || undefined,
			format: format || undefined,
			managed: origin === 'all' ? undefined : origin === 'managed',
			limit: PAGE,
			offset
		};
	}

	async function load(): Promise<void> {
		try {
			const loaded = await listCandidates(filter());
			candidates = loaded.items;
			total = loaded.total;
			maxGroup = loaded.max_group;
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function loadMore(): Promise<void> {
		if (!candidates) return;
		loadingMore = true;
		try {
			const loaded = await listCandidates(filter(candidates.length));
			const known = new Set(candidates.map((item) => item.library_item_id));
			candidates.push(...loaded.items.filter((item) => !known.has(item.library_item_id)));
			total = loaded.total;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			loadingMore = false;
		}
	}

	async function loadConversions(): Promise<void> {
		try {
			conversions = await listConversions({ byHand: true, limit: 50 });
			conversionsProblem = null;
		} catch (cause) {
			conversionsProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	function submit(event: SubmitEvent): void {
		event.preventDefault();
		void load();
	}

	void load();
	void loadConversions();

	const working = $derived(
		conversions?.some((conversion) => activeM4bStatuses.includes(conversion.status)) ?? false
	);
	$effect(() => {
		if (!working) return;
		const timer = setInterval(loadConversions, 15_000);
		return () => clearInterval(timer);
	});

	const titles = $derived(
		new Map((candidates ?? []).map((item) => [item.library_item_id, item.title]))
	);
	const full = $derived(selected.length >= maxGroup);
	const options = $derived<GroupOptions>({ allowReencode, engine: engine || undefined });
	const currentKey = $derived(JSON.stringify([selected, allowReencode, engine]));
	const planned = $derived(plan !== null && planKey === currentKey ? plan : null);
	const toMerge = $derived(planned ? mergeable(planned) : []);

	function toggle(id: number): void {
		const index = selected.indexOf(id);
		if (index >= 0) selected.splice(index, 1);
		else if (!full) selected.push(id);
	}

	async function dryRun(): Promise<void> {
		busy = true;
		actionProblem = null;
		notice = null;
		refused = [];
		try {
			const key = currentKey;
			plan = await planGroup(selected, options);
			planKey = key;
		} catch (cause) {
			actionProblem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	async function convert(): Promise<void> {
		if (toMerge.length === 0) return;
		busy = true;
		actionProblem = null;
		try {
			const result = await convertGroup(
				toMerge.map((entry) => entry.library_item_id),
				options
			);
			notice = t('m4bLibrary.started', { count: result.started.length });
			refused = result.refused.map((entry) => ({
				title: titles.get(entry.library_item_id) ?? String(entry.library_item_id),
				reason: entry.reason
			}));
			selected = [];
			plan = null;
			await Promise.all([load(), loadConversions()]);
		} catch (cause) {
			actionProblem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	function entryDetails(entry: PlanEntry): string[] {
		const parts = [t('m4bLibrary.plan.files', { count: entry.files })];
		if (entry.codecs.length > 0) parts.push(entry.codecs.join(', '));
		if (entry.source_bytes > 0) parts.push(formatBytes(entry.source_bytes, i18n.locale));
		if (entry.chapters !== null && entry.chapter_source) {
			parts.push(
				t('m4bLibrary.plan.chapters', {
					count: entry.chapters,
					source: t(chapterSourceLabel[entry.chapter_source])
				})
			);
		}
		if (entry.all_generic) parts.push(t('m4bLibrary.plan.generic'));
		if (entry.linked_files > 0)
			parts.push(t('m4bLibrary.plan.linked', { count: entry.linked_files }));
		if (entry.copies_first) parts.push(t('m4bLibrary.plan.copiesFirst'));
		return parts;
	}

	const inputClass = 'rounded-md border border-border bg-surface px-3 py-1.5 text-sm';
	const buttonClass =
		'rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50';
</script>

<p class="mb-2">
	<a
		href={resolve('/library')}
		class="inline-flex items-center gap-1 text-sm text-fg-muted hover:text-fg"
	>
		<ArrowLeft class="size-4" aria-hidden="true" />
		{t('library.title')}
	</a>
</p>

<PageHeader title={t('m4bLibrary.title')} />

<div class="grid max-w-4xl gap-4 uw:max-w-none">
	<p class="text-fg-muted">{t('m4bLibrary.help', { max: maxGroup })}</p>

	<div class="flex flex-wrap items-center gap-2">
		<form onsubmit={submit} class="flex min-w-0 flex-1 basis-64 gap-2" role="search">
			<label class="sr-only" for="m4b-query">{t('m4bLibrary.search')}</label>
			<input
				id="m4b-query"
				type="search"
				bind:value={query}
				maxlength="200"
				placeholder={t('m4bLibrary.search')}
				autocomplete="off"
				class={[inputClass, 'min-w-0 flex-1']}
			/>
			<button
				type="submit"
				aria-label={t('catalog.search')}
				class="rounded-md border border-border px-3 py-1.5 text-fg-muted hover:bg-surface-sunken hover:text-fg"
			>
				<Search class="size-4" aria-hidden="true" />
			</button>
		</form>
		<label class="sr-only" for="m4b-format">{t('m4bLibrary.format')}</label>
		<select id="m4b-format" bind:value={format} onchange={() => load()} class={inputClass}>
			<option value="">{t('m4bLibrary.formatAll')}</option>
			{#each formats as choice (choice)}
				<option value={choice}>{choice.toUpperCase()}</option>
			{/each}
		</select>
		<label class="sr-only" for="m4b-origin">{t('m4bLibrary.origin')}</label>
		<select id="m4b-origin" bind:value={origin} onchange={() => load()} class={inputClass}>
			<option value="all">{t('m4bLibrary.originAll')}</option>
			<option value="existing">{t('m4bLibrary.originExisting')}</option>
			<option value="managed">{t('m4bLibrary.originManaged')}</option>
		</select>
	</div>

	{#if problem}
		<p class="text-danger" role="alert">{problem}</p>
	{:else if candidates === null}
		<p class="text-fg-muted">{t('common.loading')}</p>
	{:else if candidates.length === 0}
		<p class="rounded-lg border border-dashed border-border px-4 py-8 text-center text-fg-muted">
			{t('m4bLibrary.empty')}
		</p>
	{:else}
		<p class="text-sm text-fg-muted">{t('m4bLibrary.count', { count: total })}</p>
		<ul class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised">
			{#each candidates as item (item.library_item_id)}
				{@const checked = selected.includes(item.library_item_id)}
				<li>
					<label
						class={[
							'flex items-start gap-3 px-4 py-3',
							!checked && full ? 'opacity-60' : 'cursor-pointer hover:bg-surface-sunken'
						]}
					>
						<input
							type="checkbox"
							{checked}
							disabled={!checked && full}
							onchange={() => toggle(item.library_item_id)}
							aria-label={t('m4bLibrary.select', { title: item.title })}
							class="mt-1 size-4 shrink-0 accent-accent"
						/>
						<span class="grid min-w-0 gap-0.5">
							<span class="font-medium break-words">{item.title}</span>
							{#if item.authors.length > 0 || item.series}
								<span class="text-sm break-words text-fg-muted">
									{[item.authors.join(', '), item.series].filter(Boolean).join(' · ')}
								</span>
							{/if}
							<span class="text-xs break-all text-fg-muted">{item.rel_path}</span>
							<span class="flex flex-wrap gap-x-3 text-xs text-fg-muted">
								<span>{t('m4bLibrary.files', { count: item.file_count })}</span>
								{#if item.audio_format}<span>{item.audio_format.toUpperCase()}</span>{/if}
								{#if item.size_bytes}<span>{formatBytes(item.size_bytes, i18n.locale)}</span>{/if}
								{#if item.managed}<span>{t('m4bLibrary.managed')}</span>{/if}
								{#if item.last_conversion}
									<span
										class={item.last_conversion.status === 'failed' ? 'text-danger' : ''}
										title={item.last_conversion.error ?? item.last_conversion.message ?? ''}
									>
										{t('m4bLibrary.last', {
											status: t(m4bStatusLabel[item.last_conversion.status])
										})}
									</span>
								{/if}
							</span>
						</span>
					</label>
				</li>
			{/each}
		</ul>
		{#if candidates.length < total}
			<button
				type="button"
				onclick={loadMore}
				disabled={loadingMore}
				class={['justify-self-start', buttonClass]}
			>
				{t('library.more')}
			</button>
		{/if}
	{/if}

	<section
		class="sticky bottom-0 grid gap-3 rounded-lg border border-border bg-surface-raised px-4 py-3 text-sm"
		aria-labelledby="m4b-selection"
	>
		<div class="flex flex-wrap items-center gap-x-4 gap-y-2">
			<h2 id="m4b-selection" class="font-semibold">
				{t('m4bLibrary.selected', { count: selected.length, max: maxGroup })}
			</h2>
			{#if selected.length > 0}
				<button
					type="button"
					onclick={() => (selected = [])}
					class="text-fg-muted hover:text-fg hover:underline"
				>
					{t('m4bLibrary.clear')}
				</button>
			{/if}
			{#if full}
				<span class="text-warn">{t('m4bLibrary.full', { max: maxGroup })}</span>
			{/if}
		</div>
		<div class="flex flex-wrap items-center gap-3">
			<label class="flex items-center gap-2">
				{t('m4bLibrary.engine')}
				<select bind:value={engine} class={inputClass}>
					<option value="">{t('m4bLibrary.engineDefault')}</option>
					<option value="audiobookshelf">{t('settings.m4b.engineAudiobookshelf')}</option>
					<option value="ffmpeg">{t('settings.m4b.engineFfmpeg')}</option>
				</select>
			</label>
			<label class="flex items-center gap-2">
				<input type="checkbox" bind:checked={allowReencode} class="size-4 accent-accent" />
				{t('m4b.allowReencode')}
			</label>
			<button
				type="button"
				onclick={dryRun}
				disabled={busy || selected.length === 0}
				class={buttonClass}
			>
				{t('m4bLibrary.dryRun')}
			</button>
			<button
				type="button"
				onclick={convert}
				disabled={busy || toMerge.length === 0}
				class={[buttonClass, 'bg-accent-soft font-medium']}
			>
				{t('m4bLibrary.convert', { count: toMerge.length })}
			</button>
		</div>
		{#if actionProblem}
			<p class="text-danger" role="alert">{actionProblem}</p>
		{/if}
		{#if notice}
			<p class="text-ok" role="status">{notice}</p>
		{/if}
		{#if refused.length > 0}
			<ul class="list-disc pl-5 text-danger">
				{#each refused as entry, index (index)}
					<li class="break-words">{entry.title}: {entry.reason}</li>
				{/each}
			</ul>
		{/if}
	</section>

	{#if planned}
		<section class="grid gap-2" aria-labelledby="m4b-plan">
			<h2 id="m4b-plan" class="font-semibold">{t('m4bLibrary.plan.title')}</h2>
			<p class="text-sm text-fg-muted">
				{t('m4bLibrary.plan.changesNothing')}
				{planned.free_bytes === null
					? t('m4bLibrary.plan.spaceUnknown', {
							needed: formatBytes(planned.needed_bytes, i18n.locale)
						})
					: t('m4bLibrary.plan.space', {
							needed: formatBytes(planned.needed_bytes, i18n.locale),
							free: formatBytes(planned.free_bytes, i18n.locale)
						})}
			</p>
			{#if !planned.fits}
				<p class="text-sm text-warn">{t('m4bLibrary.plan.tooLittle')}</p>
			{/if}
			{#if toMerge.length === 0}
				<p class="text-sm text-warn">{t('m4bLibrary.plan.none')}</p>
			{/if}
			<ul class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised">
				{#each planned.entries as entry (entry.library_item_id)}
					<li class="grid gap-1 px-4 py-3 text-sm">
						<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
							<span class="font-medium break-words">{entry.title}</span>
							<span class={['text-xs font-medium', toneText[actionTone[entry.action]]]}>
								{t(actionLabel[entry.action])}
							</span>
							<span class="text-xs text-fg-muted">
								{t(m4bEngineLabel[entry.engine])}
							</span>
						</div>
						<p class="break-words">{entry.reason}</p>
						<p class="text-xs text-fg-muted">{entryDetails(entry).join(' · ')}</p>
						<p class="text-xs break-all text-fg-muted">{entry.rel_path}</p>
					</li>
				{/each}
			</ul>
		</section>
	{/if}

	<section class="grid gap-2" aria-labelledby="m4b-conversions">
		<h2 id="m4b-conversions" class="font-semibold">{t('m4bLibrary.conversions')}</h2>
		{#if conversionsProblem}
			<p class="text-danger" role="alert">{conversionsProblem}</p>
		{:else if conversions === null}
			<p class="text-fg-muted">{t('common.loading')}</p>
		{:else if conversions.length === 0}
			<p class="text-sm text-fg-muted">{t('m4bLibrary.conversionsEmpty')}</p>
		{:else}
			<ul class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised">
				{#each conversions as conversion (conversion.id)}
					<ConversionCard
						{conversion}
						title={conversion.rel_path ?? undefined}
						onchange={loadConversions}
					/>
				{/each}
			</ul>
		{/if}
	</section>
</div>
