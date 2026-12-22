<script lang="ts">
	import {
		getChapters,
		ignoreChapters,
		lookUpChapters,
		repairChapters,
		undoChapterRepair,
		type ChapterDetail,
		type ChapterItem,
		type ChapterMark
	} from '#lib/api/chapters.ts';
	import { chapterTime } from '#lib/api/m4b.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import LibraryLink from '#lib/components/LibraryLink.svelte';
	import { formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { toneDot } from '#lib/wishes/labels.ts';
	import {
		chapterFacts,
		chapterStatusLabel,
		chapterStatusTone,
		findingText,
		offer,
		offerNotes
	} from './labels';

	let { item, onchange }: { item: ChapterItem; onchange: (next: ChapterItem) => void } = $props();

	let open = $state(false);
	let detail = $state<ChapterDetail | null>(null);
	let detailProblem = $state<string | null>(null);
	let busy = $state(false);
	let problem = $state<string | null>(null);
	let asin = $state('');

	const id = $derived(item.library_item_id);
	const offered = $derived(offer(item.proposal));
	const notes = $derived(offerNotes(item.proposal));
	/** `system`: the automatic repair after a check. */
	const repairer = $derived(
		item.repaired_by && item.repaired_by !== 'system' ? item.repaired_by : 'AudioARR'
	);
	const byline = $derived([item.authors.join(', '), item.series].filter(Boolean).join(' · '));
	/** Chapters that fit exactly need no second look. */
	const sure = $derived(item.proposal?.fit === 'exact' && !item.can_undo);
	const close = $derived(item.proposal?.fit === 'close' && !item.can_undo);

	async function loadDetail(): Promise<void> {
		try {
			detail = await getChapters(id);
			detailProblem = null;
		} catch (cause) {
			detailProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function toggle(): Promise<void> {
		open = !open;
		if (open) await loadDetail();
	}

	/** One change to the book: show what came back, and the chapters as they are now. */
	async function act(run: () => Promise<ChapterItem>): Promise<void> {
		busy = true;
		problem = null;
		try {
			onchange(await run());
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
		// A refused repair may have read the book anew, so the comparison is asked again too.
		if (open) await loadDetail();
		busy = false;
	}

	function tryAsin(event: SubmitEvent): void {
		event.preventDefault();
		const wanted = asin.trim();
		if (!wanted) return;
		void act(() => lookUpChapters(id, { asin: wanted })).then(() => (asin = ''));
	}

	const primary =
		'inline-flex h-8.5 items-center rounded-md bg-accent px-3.5 text-sm font-bold text-accent-fg disabled:opacity-50';
	const outline =
		'inline-flex h-8.5 items-center rounded-md border border-border-strong px-3.5 text-sm font-bold hover:bg-surface-hover disabled:opacity-50 aria-expanded:bg-surface-hover';
	const quiet =
		'inline-flex h-8.5 items-center px-2 text-[0.84375rem] font-semibold text-fg-muted hover:text-fg disabled:opacity-50';
</script>

{#snippet marks(title: string, list: ChapterMark[] | null, missing: string)}
	<section class="grid min-w-0 content-start gap-1.5">
		<h3 class="flex items-baseline gap-2 text-[0.78125rem] font-semibold text-fg-muted">
			{title}
			{#if list && list.length > 0}
				<span class="font-medium text-fg-faint tabular-nums">{list.length}</span>
			{/if}
		</h3>
		{#if list === null}
			<p class="text-sm text-fg-muted">{missing}</p>
		{:else if list.length === 0}
			<p class="text-sm text-fg-muted">{t('chapterMarks.detail.none')}</p>
		{:else}
			<ol
				class="max-h-80 divide-y divide-border overflow-y-auto rounded-md border border-border bg-surface text-sm"
			>
				{#each list as mark, index (index)}
					<li class="flex gap-3 px-3 py-1.5">
						<span class="w-16 shrink-0 text-fg-muted tabular-nums">{chapterTime(mark.start)}</span>
						<span class="min-w-0 break-words">{mark.title}</span>
					</li>
				{/each}
			</ol>
		{/if}
	</section>
{/snippet}

<li class="flex min-w-0 flex-col gap-2.5 px-3.5 py-3.5">
	<div class="flex flex-wrap items-start gap-x-4 gap-y-2.5">
		<div class="grid min-w-0 flex-[1_1_20rem] gap-0.5">
			<span class="font-semibold break-words">{item.title}</span>
			{#if byline}
				<span class="text-sm break-words text-fg-muted">{byline}</span>
			{/if}
			<span class="text-xs break-all text-fg-faint">{item.path}</span>
		</div>
		<div class="flex flex-wrap items-center gap-2">
			{#if item.can_undo}
				<button
					type="button"
					disabled={busy}
					onclick={() => act(() => undoChapterRepair(id))}
					class={outline}
				>
					{t('chapterMarks.action.undo')}
				</button>
			{:else if sure}
				<button
					type="button"
					disabled={busy}
					onclick={() => act(() => repairChapters(id))}
					class={primary}
				>
					{t(
						item.status === 'missing' || item.status === 'broken'
							? 'chapterMarks.action.repair'
							: 'chapterMarks.action.replace'
					)}
				</button>
			{/if}
			<button
				type="button"
				onclick={toggle}
				aria-expanded={open}
				aria-controls={open ? `chapters-${id}` : undefined}
				class={outline}
			>
				{t(open ? 'chapterMarks.action.hide' : 'chapterMarks.action.compare')}
			</button>
			{#if item.ignored}
				<button
					type="button"
					disabled={busy}
					onclick={() => act(() => ignoreChapters(id, false))}
					class={quiet}
				>
					{t('chapterMarks.action.unignore')}
				</button>
			{:else if item.status !== 'ok'}
				<button
					type="button"
					disabled={busy}
					onclick={() => act(() => ignoreChapters(id, true))}
					class={quiet}
				>
					{t('chapterMarks.action.ignore')}
				</button>
			{/if}
		</div>
	</div>

	<div class="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-sm">
		<StatusBadge label={t(chapterStatusLabel[item.status])} tone={chapterStatusTone[item.status]} />
		<span class="text-fg-muted tabular-nums">{chapterFacts(item)}</span>
		{#if item.library_url}<LibraryLink href={item.library_url} />{/if}
	</div>

	{#if item.findings.length > 0}
		<ul class="grid gap-0.5 text-sm">
			{#each item.findings as finding (finding.code)}
				<li class="break-words">{findingText(finding)}</li>
			{/each}
		</ul>
	{/if}

	{#if item.status !== 'ok' || item.proposal}
		<p class="flex items-baseline gap-2 text-sm">
			<span
				class={['size-1.5 shrink-0 -translate-y-0.5 rounded-full', toneDot[offered.tone]]}
				aria-hidden="true"
			></span>
			<span class="min-w-0 break-words">
				{offered.text}
				{#if notes.length > 0}
					<span class="text-fg-muted">{notes.join(' ')}</span>
				{/if}
			</span>
		</p>
	{/if}

	{#if item.repaired_at}
		<p class="text-sm text-fg-muted">
			{t('chapterMarks.repaired', {
				when: formatRelative(item.repaired_at, i18n.locale),
				by: repairer
			})}
		</p>
	{/if}
	{#if item.ignored && item.ignored_by}
		<p class="text-sm text-fg-muted">{t('chapterMarks.ignoredBy', { by: item.ignored_by })}</p>
	{/if}
	{#if problem}
		<p class="text-sm break-words text-danger" role="alert">{problem}</p>
	{/if}

	{#if open}
		<div
			id={`chapters-${id}`}
			class="grid gap-3.5 rounded-md border border-border bg-surface-raised p-3.5"
		>
			{#if detailProblem}
				<p class="text-sm text-danger" role="alert">{detailProblem}</p>
			{:else if detail === null}
				<p class="text-sm text-fg-muted">{t('common.loading')}</p>
			{:else}
				<div class="grid gap-3.5 md:grid-cols-2">
					{@render marks(
						t('chapterMarks.detail.current'),
						detail.current,
						t('chapterMarks.detail.unknown')
					)}
					{#if item.can_undo && detail.previous !== null}
						{@render marks(t('chapterMarks.detail.previous'), detail.previous, '')}
					{:else}
						{@render marks(
							t('chapterMarks.detail.proposed'),
							detail.proposed.length > 0 ? detail.proposed : null,
							t('chapterMarks.detail.nothing')
						)}
					{/if}
				</div>
			{/if}

			{#if close}
				<div class="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm">
					<p class="min-w-0 flex-[1_1_16rem]">{t('chapterMarks.closeWarning')}</p>
					<button
						type="button"
						disabled={busy}
						onclick={() => act(() => repairChapters(id, true))}
						class={outline}
					>
						{t('chapterMarks.action.repairClose')}
					</button>
				</div>
			{/if}

			{#if !item.can_undo}
				<form onsubmit={tryAsin} class="grid gap-1.5 border-t border-border pt-3.5 text-sm">
					<label for={`chapters-asin-${id}`} class="font-semibold">
						{t('chapterMarks.asin.label')}
					</label>
					<p class="text-fg-muted">
						{t('chapterMarks.asin.help')}
						{#if item.asin_by_hand}
							{t('chapterMarks.asinByHand', { asin: item.asin_by_hand })}
						{:else if item.proposal?.asin}
							{t('chapterMarks.asin.asked', { asin: item.proposal.asin })}
						{/if}
					</p>
					<div class="flex flex-wrap items-center gap-2">
						<input
							id={`chapters-asin-${id}`}
							bind:value={asin}
							maxlength="10"
							placeholder="B0…"
							autocomplete="off"
							spellcheck="false"
							class="h-8.5 w-40 rounded-md border border-border bg-surface px-3 text-sm uppercase placeholder:normal-case"
						/>
						<button type="submit" disabled={busy || asin.trim() === ''} class={outline}>
							{t('chapterMarks.asin.try')}
						</button>
						<button
							type="button"
							disabled={busy}
							onclick={() => act(() => lookUpChapters(id))}
							class={quiet}
						>
							{t('chapterMarks.action.lookup')}
						</button>
						{#if item.asin_by_hand}
							<button
								type="button"
								disabled={busy}
								onclick={() => act(() => lookUpChapters(id, { forget: true }))}
								class={quiet}
							>
								{t('chapterMarks.asin.forget')}
							</button>
						{/if}
					</div>
				</form>
			{/if}
		</div>
	{/if}
</li>
