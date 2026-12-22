<script lang="ts">
	import { searchCatalog, type CatalogHit } from '#lib/api/catalog.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { askQuestion, type QuestionReason } from '#lib/api/questions.ts';
	import { getWish, getWishChoices, type Edition, type Wish } from '#lib/api/wishes.ts';
	import { t, type MessageKey } from '#lib/i18n/index.svelte.ts';

	/**
	 * "Nachfragen" instead of "Ablehnen" (docs/portal.md#rückfragen-statt-ablehnen): the admin
	 * picks what to ask the person who requested the wish, or says it is not possible with a
	 * reason. The person answers in the request app.
	 */
	let {
		wish,
		onchange,
		onclose,
		card = true
	}: {
		wish: Wish;
		/** The wish after the question was asked. */
		onchange: (wish: Wish) => void;
		onclose: () => void;
		/** Larger controls, as in the cards and on the page of a wish. */
		card?: boolean;
	} = $props();

	const single = $derived(wish.series === null);
	const reasons = $derived<QuestionReason[]>(
		single
			? ['not_possible', 'own_question', 'audio_drama_only', 'other_narrator', 'collection_only']
			: ['not_possible', 'own_question']
	);

	let reason = $state<QuestionReason>('not_possible');
	let text = $state('');
	let editions = $state<Edition[] | null>(null);
	let editionId = $state<number | null>(null);
	let query = $state('');
	let hits = $state<CatalogHit[]>([]);
	let collectionAsin = $state<string | null>(null);
	let busy = $state(false);
	let searching = $state(false);
	let problem = $state<string | null>(null);
	const id = $props.id();

	const dramas = $derived((editions ?? []).filter((edition) => edition.kind === 'audio_drama'));
	const narrations = $derived(
		(editions ?? []).filter((edition) => edition.kind !== 'audio_drama' && edition.narrators.length)
	);
	const needsText = $derived(reason === 'own_question');
	const ready = $derived(
		!busy &&
			(!needsText || text.trim().length > 0) &&
			(reason !== 'audio_drama_only' || editionId !== null) &&
			(reason !== 'collection_only' || collectionAsin !== null)
	);

	$effect(() => {
		if (
			single &&
			editions === null &&
			(reason === 'audio_drama_only' || reason === 'other_narrator')
		) {
			void getWishChoices(wish.id)
				.then((choices) => (editions = choices.editions))
				.catch(() => (editions = []));
		}
	});

	function choose(next: QuestionReason): void {
		reason = next;
		editionId = null;
		problem = null;
	}

	async function search(): Promise<void> {
		if (query.trim().length < 2) return;
		searching = true;
		problem = null;
		try {
			hits = (await searchCatalog(query.trim(), null)).slice(0, 6);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			searching = false;
		}
	}

	async function send(): Promise<void> {
		busy = true;
		problem = null;
		try {
			await askQuestion({
				wish_id: wish.id,
				reason,
				text: text.trim() || null,
				offer_edition_id: reason === 'collection_only' ? null : editionId,
				offer_edition_asin: reason === 'collection_only' ? collectionAsin : null
			});
			onchange(await getWish(wish.id));
			onclose();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	function editionLabel(edition: Edition): string {
		const who = edition.narrators.join(', ');
		return who ? `${edition.title} · ${who}` : edition.title;
	}

	const control = $derived(
		card
			? 'h-9 rounded-md border border-border bg-surface px-3 text-sm'
			: 'h-8 rounded-md border border-border bg-surface px-2 text-sm'
	);
	const label = (key: string): string => t(key as MessageKey);
</script>

<form
	onsubmit={(event) => {
		event.preventDefault();
		if (ready) void send();
	}}
	class="flex w-full flex-col gap-3 rounded-md border border-border bg-surface-sunken p-3"
	aria-labelledby="{id}-title"
>
	<p id="{id}-title" class="text-sm font-bold">{t('questions.admin.title')}</p>
	<fieldset class="flex flex-wrap gap-1.5">
		<legend class="sr-only">{t('questions.admin.reason')}</legend>
		{#each reasons as option (option)}
			<label
				class={[
					'cursor-pointer rounded-full border px-3 py-1 text-sm',
					reason === option
						? 'border-fg bg-fg text-surface'
						: 'border-border-strong text-fg-muted hover:text-fg'
				]}
			>
				<input
					type="radio"
					name="{id}-reason"
					value={option}
					checked={reason === option}
					onchange={() => choose(option)}
					class="sr-only"
				/>
				{label(`questions.${option}.pill`)}
			</label>
		{/each}
	</fieldset>
	<p class="text-sm text-fg-muted">{label(`questions.admin.help.${reason}`)}</p>

	{#if reason === 'audio_drama_only' || reason === 'other_narrator'}
		{@const choices = reason === 'audio_drama_only' ? dramas : narrations}
		{#if editions === null}
			<p class="text-sm text-fg-muted">{t('questions.admin.loading')}</p>
		{:else if reason === 'audio_drama_only' && choices.length === 0}
			<p class="text-sm text-fg-muted">{t('questions.admin.noDrama')}</p>
		{:else}
			<label class="flex flex-col gap-1 text-sm">
				<span class="font-semibold">{t('questions.admin.edition')}</span>
				<select
					class={control}
					value={editionId ?? ''}
					onchange={(event) => {
						const value = event.currentTarget.value;
						editionId = value ? Number(value) : null;
					}}
				>
					{#if reason === 'other_narrator'}
						<option value="">{t('questions.admin.anyNarration')}</option>
					{:else}
						<option value="" disabled>{t('questions.admin.pickEdition')}</option>
					{/if}
					{#each choices as edition (edition.id)}
						<option value={edition.id}>{editionLabel(edition)}</option>
					{/each}
				</select>
			</label>
		{/if}
	{/if}

	{#if reason === 'collection_only'}
		<div class="flex flex-col gap-2 text-sm">
			<label class="font-semibold" for="{id}-collection">{t('questions.admin.collection')}</label>
			<div class="flex flex-wrap gap-2">
				<input
					id="{id}-collection"
					bind:value={query}
					onkeydown={(event) => {
						if (event.key === 'Enter') {
							event.preventDefault();
							void search();
						}
					}}
					placeholder={t('questions.admin.collectionSearch')}
					class={[control, 'min-w-0 flex-1 basis-48']}
				/>
				<button
					type="button"
					onclick={() => void search()}
					disabled={searching || query.trim().length < 2}
					class="rounded-md border border-border-strong px-3 text-sm font-semibold disabled:opacity-50"
				>
					{t('questions.admin.searchButton')}
				</button>
			</div>
			{#if hits.length}
				<ul class="flex flex-col gap-1">
					{#each hits as hit (hit.asin)}
						<li>
							<label class="flex cursor-pointer items-baseline gap-2">
								<input
									type="radio"
									name="{id}-hit"
									checked={collectionAsin === hit.asin}
									onchange={() => (collectionAsin = hit.asin)}
								/>
								<span class="min-w-0">
									<span class="font-semibold">{hit.title}</span>
									<span class="text-fg-muted"> · {hit.authors.join(', ')}</span>
								</span>
							</label>
						</li>
					{/each}
				</ul>
			{/if}
		</div>
	{/if}

	<label class="flex flex-col gap-1 text-sm">
		<span class="font-semibold"
			>{label(
				`questions.admin.text.${needsText ? 'own' : reason === 'not_possible' ? 'reason' : 'optional'}`
			)}</span
		>
		<textarea
			bind:value={text}
			maxlength="1000"
			rows="2"
			required={needsText}
			class="min-h-16 rounded-md border border-border bg-surface px-3 py-2 text-sm"></textarea>
	</label>

	<div class="flex flex-wrap items-center gap-2">
		<button
			type="submit"
			disabled={!ready}
			class={[
				'inline-flex h-9 items-center rounded-md border px-3.5 text-sm font-bold disabled:opacity-50',
				reason === 'not_possible' ? 'border-danger text-danger' : 'border-fg bg-fg text-surface'
			]}
		>
			{t(reason === 'not_possible' ? 'questions.admin.sendNo' : 'questions.admin.send')}
		</button>
		<button
			type="button"
			onclick={onclose}
			class="inline-flex h-9 items-center rounded-md px-3 text-sm font-semibold text-fg-muted hover:text-fg"
		>
			{t('wish.action.keep')}
		</button>
	</div>
	{#if problem}
		<p class="text-sm text-danger" role="alert">{problem}</p>
	{/if}
</form>
