<script lang="ts">
	import LibraryCheckResult from '#lib/ai/LibraryCheckResult.svelte';
	import { candidateFacts, verdictLabel, verdictTone } from '#lib/ai/libraryCheck.ts';
	import { linkItem } from '#lib/api/inventory.ts';
	import { moveCodes, type MoveCode, type MoveNote } from '#lib/api/moves.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { changedParts } from '#lib/api/review.ts';
	import type { SwipeCard } from '#lib/api/swipe.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import { t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import { toneText } from '#lib/wishes/labels.ts';
	import Cover from '#lib/wishes/Cover.svelte';
	import { ArrowDown, Check, ExternalLink, Sparkles, TriangleAlert } from '@lucide/svelte';
	import { needsSecondLook, suggestedBook, sureMove, verdictOf } from './swipe';

	let {
		card,
		asking = false,
		onask,
		onchanged
	}: {
		card: SwipeCard;
		/** A check of this folder was just asked for. */
		asking?: boolean;
		/** Check this folder with the language model (again). Left out: no button. */
		onask?: () => void;
		/** A book or a volume number from the model's advice was taken over. */
		onchanged?: (what: 'link' | 'position') => Promise<void> | void;
	} = $props();

	const item = $derived(card.item);
	const identity = $derived(item.identity);
	const verdict = $derived(verdictOf(card));
	const advice = $derived(card.check?.ok ? card.check.value : null);
	const suggestion = $derived(suggestedBook(card));
	/** The target was built from another book than the one the model takes the folder for. */
	const contradicted = $derived(needsSecondLook(card));
	const sure = $derived(sureMove(card));
	const words = $derived({
		volume: (position: string) => t('libraryCheck.volume', { position }),
		abridged: t('libraryCheck.abridged'),
		drama: t('libraryCheck.drama')
	});
	let linking = $state(false);
	let linkProblem = $state<string | null>(null);
	const language = $derived(
		identity?.language === 'de' || identity?.language === 'en' ? identity.language : null
	);
	const checking = $derived(card.ai_state === 'running' || asking);
	/** "Unsure" is said next to the title already. */
	const shownWarnings = $derived(card.step.warnings.filter((note) => note.code !== 'unsure'));
	/** The model's answer at a glance, next to the title. The reason follows further down. */
	const chip = $derived.by(() => {
		if (card.ai_state === null) return null;
		if (verdict && advice) {
			return { text: t(verdictLabel[verdict]), tone: toneText[verdictTone[verdict]] };
		}
		if (checking) return { text: t('swipe.ai.chip.running'), tone: 'text-fg-muted' };
		if (card.ai_state === 'failed') return { text: t('swipe.ai.chip.failed'), tone: 'text-warn' };
		return { text: t('swipe.ai.chip.none'), tone: 'text-fg-muted' };
	});

	/** Link the folder to the book the model suggests. The check of the library follows on the
	 * server, so the card comes back with the target of that book. */
	async function relink(): Promise<void> {
		if (!suggestion || linking) return;
		linking = true;
		linkProblem = null;
		try {
			await linkItem(item.library_item_id, { edition_asin: suggestion.asin });
			await onchanged?.('link');
		} catch (cause) {
			linkProblem = problemOf(cause).message ?? t('error.network');
		} finally {
			linking = false;
		}
	}

	function noteText(note: MoveNote): string {
		if ((moveCodes as readonly string[]).includes(note.code)) {
			const text = t(`moves.code.${note.code as MoveCode}` as MessageKey);
			return note.detail ? `${text} (${note.detail})` : text;
		}
		return t(`moves.warning.${note.code}` as MessageKey, { detail: note.detail });
	}

	const labelClass = 'text-xs font-medium tracking-wide text-fg-muted uppercase';
	const linkClass =
		'inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 text-sm font-medium hover:bg-surface-sunken';
</script>

<article class="grid gap-4 p-4 sm:p-5">
	<header class="flex gap-3">
		<Cover url={card.cover_url} size="lg" />
		<div class="grid min-w-0 flex-1 content-start gap-1">
			<h2 class="font-title text-[1.375rem] leading-tight font-semibold break-words">
				{identity?.title ?? t('swipe.card.unknownTitle')}
			</h2>
			{#if identity && identity.authors.length > 0}
				<p class="break-words text-fg-muted">{identity.authors.join(', ')}</p>
			{/if}
			<p class="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
				{#if identity?.series}
					<span class="break-words">
						{identity.series}{identity.position
							? ` · ${t('swipe.card.volume', { position: identity.position })}`
							: ''}
					</span>
				{/if}
				{#if identity}<LanguageBadge {language} />{/if}
			</p>
			<p class="flex flex-wrap items-center gap-2 pt-1">
				{#if card.audible_url}
					<!-- eslint-disable svelte/no-navigation-without-resolve -- Audible -->
					<a
						href={card.audible_url}
						target="_blank"
						rel="external noopener noreferrer"
						class={linkClass}
					>
						<ExternalLink class="size-3.5" aria-hidden="true" />
						{identity?.asin ? t('swipe.card.audible') : t('swipe.card.audibleSearch')}
					</a>
					<!-- eslint-enable svelte/no-navigation-without-resolve -->
				{/if}
				<span class={['text-xs', sure ? 'text-ok' : 'text-warn']}>
					{sure ? t('review.sure') : t('review.unsure')}
				</span>
				{#if item.new}
					<span class="rounded bg-accent-soft px-1.5 text-xs">{t('review.new')}</span>
				{/if}
			</p>
			{#if chip}
				<p class={['flex items-center gap-1 text-xs font-medium', chip.tone]}>
					<Sparkles
						class={['size-3.5 shrink-0', checking && !advice ? 'animate-pulse' : '']}
						aria-hidden="true"
					/>
					{chip.text}
				</p>
			{/if}
		</div>
	</header>

	{#if !card.step.can_move}
		<!-- Right below the title, so nobody has to look for why the swipe does not take. -->
		<section class="grid gap-1 rounded-lg border border-danger p-3 text-sm">
			<p class="flex items-center gap-2 font-medium text-danger">
				<TriangleAlert class="size-4 shrink-0" aria-hidden="true" />
				{t('swipe.card.blocked')}
			</p>
			{#each card.step.problems as note, index (index)}
				<p class="break-words text-danger">{noteText(note)}</p>
			{/each}
		</section>
	{/if}

	<section class="grid gap-1 rounded-lg bg-surface-sunken p-3 text-sm">
		<p class={labelClass}>{t('swipe.card.now')}</p>
		<p class="break-words select-text" data-selectable>
			{#each item.path.split('/') as part, index (index)}
				{#if index > 0}<span class="text-fg-muted"> / </span>{/if}{part}
			{/each}
		</p>
		<p class="flex items-center gap-1 pt-1">
			<ArrowDown class="size-3.5 text-accent" aria-hidden="true" />
			<span class={labelClass}>{t('swipe.card.target')}</span>
		</p>
		<p class="break-words select-text" data-selectable>
			{#each changedParts(item.path, item.expected_path ?? '') as piece, index (index)}
				{#if index > 0}<span class="text-fg-muted"> / </span>{/if}<span
					class={piece.changed ? 'font-semibold text-accent' : ''}>{piece.part}</span
				>
			{/each}
		</p>
	</section>

	{#if card.ai_state !== null}
		<section class="grid gap-1.5 text-sm" aria-live="polite">
			{#if verdict && advice}
				<p class="flex flex-wrap items-center gap-x-2 gap-y-0.5">
					<Sparkles class="size-4 shrink-0 text-fg-muted" aria-hidden="true" />
					<span class={['font-medium', toneText[verdictTone[verdict]]]}>
						{t(verdictLabel[verdict])}
					</span>
				</p>
				<p class="break-words">{advice.reason}</p>
				{#if suggestion}
					<!-- Not hidden in the details: with a wrong link this is the next step. -->
					<div class="grid gap-1.5 rounded-lg border border-warn p-3">
						<p class="font-medium break-words text-warn">
							{t('swipe.ai.suggests', { title: suggestion.title })}
						</p>
						<p class="text-xs break-words text-fg-muted">
							{candidateFacts(suggestion, words).join(' · ')}
						</p>
						{#if contradicted}
							<p class="text-xs break-words">{t('swipe.ai.relinkHelp')}</p>
						{/if}
						{#if !suggestion.linked}
							<button
								type="button"
								onclick={relink}
								disabled={linking}
								class="justify-self-start rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
							>
								{linking ? t('swipe.ai.relinking') : t('swipe.ai.relink')}
							</button>
						{/if}
						{#if linkProblem}
							<p class="break-words text-danger" role="alert">{linkProblem}</p>
						{/if}
					</div>
				{/if}
				{#if card.check}
					<details>
						<summary class="cursor-pointer text-xs font-medium text-fg-muted">
							{t('swipe.ai.details')}
						</summary>
						<div class="mt-2">
							<LibraryCheckResult task={card.check} onchanged={(what) => onchanged?.(what)} />
						</div>
					</details>
				{/if}
			{:else if checking}
				<p class="inline-flex items-center gap-1.5 text-fg-muted">
					<Sparkles class="size-4 animate-pulse" aria-hidden="true" />
					{t('swipe.ai.running')}
				</p>
			{:else}
				<p
					class={[
						'flex items-start gap-1.5 break-words',
						card.ai_state === 'failed' ? 'text-warn' : 'text-fg-muted'
					]}
				>
					<Sparkles class="mt-0.5 size-4 shrink-0" aria-hidden="true" />
					{card.ai_state === 'failed'
						? t('swipe.ai.failed', { error: card.check?.error ?? t('error.network') })
						: t('swipe.ai.none')}
				</p>
				{#if onask}
					<button
						type="button"
						onclick={onask}
						class="justify-self-start rounded-md border border-border px-3 py-1 text-sm hover:bg-surface-sunken"
					>
						{card.ai_state === 'failed' ? t('swipe.ai.retry') : t('swipe.ai.ask')}
					</button>
				{/if}
			{/if}
		</section>
	{/if}

	{#if item.findings.length > 0}
		<section class="grid gap-1 text-sm">
			<p class={labelClass}>{t('swipe.card.why')}</p>
			<ul class="grid gap-0.5 pl-4">
				{#each item.findings as finding, index (index)}
					<li class="list-disc break-words">
						{t(`review.code.${finding.code}` as MessageKey)}
						{#if finding.detail}
							<span class="break-words text-fg-muted">({finding.detail})</span>
						{/if}
					</li>
				{/each}
			</ul>
		</section>
	{/if}

	{#if card.step.can_move || shownWarnings.length > 0}
		<section class="grid gap-1 text-sm">
			<p class={labelClass}>{t('swipe.card.dryRun')}</p>
			{#if card.step.can_move}
				<p class="flex flex-wrap items-center gap-x-2 text-ok">
					<Check class="size-4 shrink-0" aria-hidden="true" />
					{t('swipe.card.movable')}
					{#if card.step.files > 0}
						<span class="text-fg-muted">· {t('swipe.card.files', { count: card.step.files })}</span>
					{/if}
				</p>
				{#if card.step.create.length > 0}
					<p class="text-xs break-words text-fg-muted">
						{t('swipe.card.creates', { folders: card.step.create.join(', ') })}
					</p>
				{/if}
			{/if}
			{#each shownWarnings as note, index (index)}
				<p class="text-xs break-words text-warn">{noteText(note)}</p>
			{/each}
		</section>
	{/if}
</article>
