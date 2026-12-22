<script lang="ts">
	import { resolve } from '$app/paths';
	import type { Question, QuestionAnswer } from '#lib/api/questions.ts';
	import { sentenceText } from '#lib/book/actions.ts';
	import { ANSWER_MAX_LENGTH } from '#lib/book/question.ts';
	import { bookHref } from '#lib/discover/links.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { scrollBehavior } from '#lib/motion.ts';
	import { questionPart, questionText } from '#lib/questions/words.ts';
	import { BookAudio } from '@lucide/svelte';
	import { tick, untrack } from 'svelte';
	import { answer, answering, reopen } from './answering.svelte.ts';
	import { thankYou } from './thanks.ts';

	/**
	 * A question to the person in "Meine Hörbücher" (prototype-spec §7.4): the cover, why it asks,
	 * the title, the question, and its two answers side by side, the first one light. Answered, it
	 * turns into its thank-you card in place: "Danke!" and the thanks of the answer, with "Antwort
	 * ändern" while the answer can still change. After answering and after taking the answer back
	 * the keyboard focus goes to the first button of the card, or to the card where it has none
	 * left. "Antworten" to an admin's own
	 * question opens a field for the answer first.
	 */
	let { question }: { question: Question } = $props();

	let card = $state<HTMLElement | null>(null);
	let field = $state<HTMLTextAreaElement | null>(null);
	let writing = $state(false);
	let words = $state('');

	const id = $props.id();
	const thanked = $derived(question.state === 'answered' && question.answer !== null);
	const busy = $derived(answering.busy.get(question.id) ?? null);
	const reopening = $derived(answering.reopening.has(question.id));
	const problem = $derived.by(() => {
		const found = answering.problems.get(question.id);
		return found ? sentenceText(found, t) : null;
	});
	/** "Antwort schicken" with nothing written: the field says so. */
	const empty = $derived.by(() => {
		const found = answering.problems.get(question.id);
		return found !== undefined && 'key' in found && found.key === 'portal.question.empty';
	});
	const own = $derived(question.reason === 'own_question');
	const href = $derived(
		question.book?.asin
			? bookHref(question.book.asin)
			: resolve('/app/requests/[id]', { id: String(question.request_id) })
	);
	const thanks = $derived(
		thanked && question.answer
			? thankYou(
					questionPart(question, question.answer === 'yes' ? 'thanksYes' : 'thanksNo'),
					t('portal.thanks')
				)
			: null
	);

	let failed = $state(false);
	let problemLine = $state<HTMLElement | null>(null);

	// A sentence that comes up under the buttons is said and also seen: at the bottom of a phone it
	// scrolls up above the tabs (the frame's `scroll-padding-bottom`). Not for one the card
	// already had when it came.
	let problemBefore: string | null | undefined;
	$effect(() => {
		const now = problem;
		untrack(() => {
			const before = problemBefore;
			problemBefore = now;
			if (before === undefined || now === null || now === before) return;
			void tick().then(() =>
				problemLine?.scrollIntoView({ block: 'nearest', behavior: scrollBehavior() })
			);
		});
	});

	/** Where the focus goes after "Rückgängig" in the toast; the card hands it on once open again. */
	function self(): HTMLElement | null {
		return card?.isConnected ? card : null;
	}

	// The card turned (answered, open again, or its answer can no longer change): the focus that
	// was in it, or nowhere, goes to its first button, which is where the person goes on from; to
	// the card itself where none is left (a thank-you card without "Antwort ändern").
	let shownAs: 'ask' | 'thanks' | 'settled' | null = null;
	$effect(() => {
		const now = !thanked ? 'ask' : question.can_change ? 'thanks' : 'settled';
		untrack(() => {
			const before = shownAs;
			shownAs = now;
			if (before === null || before === now) return;
			if (now === 'ask' || before === 'ask') {
				writing = false;
				words = '';
			}
			const active = document.activeElement;
			const lost = active === null || active === document.body;
			if (!card || !(lost || card.contains(active))) return;
			(card.querySelector<HTMLElement>('button') ?? card).focus({ preventScroll: true });
		});
	});

	async function choose(event: MouseEvent, choice: QuestionAnswer): Promise<void> {
		if (event.detail > 1 || busy || reopening) return;
		if (own && choice === 'yes' && !writing) {
			// "Antworten": first the field for the answer.
			writing = true;
			await tick();
			field?.focus();
			return;
		}
		await answer(question, choice, {
			text: own && choice === 'yes' ? words : null,
			focusAfterUndo: self
		});
	}

	function send(event: SubmitEvent): void {
		event.preventDefault();
		if (busy || reopening) return;
		void answer(question, 'yes', { text: words, focusAfterUndo: self });
		// Nothing written: the field says why, and the person writes on there.
		if (words.trim() === '') field?.focus();
	}

	function change(event: MouseEvent): void {
		if (event.detail > 1 || reopening) return;
		void reopen(question);
	}

	const answerButton =
		'relative inline-flex min-h-button-sm items-center justify-center rounded-button px-2 text-sm font-bold';
	const yes =
		'bg-accent text-accent-fg hover:bg-[color-mix(in_srgb,var(--accent)_88%,var(--accent-fg))]';
	const no = 'border border-border text-fg hover:border-fg/60';
</script>

<article
	bind:this={card}
	tabindex="-1"
	aria-labelledby={`${id}-title`}
	data-book-card
	class="grid grid-cols-[3.5rem_minmax(0,1fr)] gap-3 rounded-card border border-border bg-surface-raised p-4"
>
	<div class="size-14 overflow-hidden rounded-cover" aria-hidden="true">
		{#if question.book?.cover_url && !failed}
			<img
				src={question.book.cover_url}
				alt=""
				loading="lazy"
				referrerpolicy="no-referrer"
				onerror={() => (failed = true)}
				class="size-full object-cover"
			/>
		{:else}
			<span class="grid size-full place-items-center bg-surface-sunken text-fg-faint">
				<BookAudio class="size-6" />
			</span>
		{/if}
	</div>

	<div class="min-w-0">
		{#if !thanked}
			<p
				class="mb-1.5 inline-block rounded-full bg-warn/14 px-2 py-0.5 text-[0.8125rem] font-bold text-warn"
			>
				{questionPart(question, 'pill')}
			</p>
		{/if}
		<h3
			id={`${id}-title`}
			class="font-title text-lg leading-[1.15] font-medium wrap-break-word hyphens-auto"
		>
			<a {href} class="hover:underline">{question.title}</a>
		</h3>
		{#if thanks}
			<p class="mt-1 text-sm text-fg-muted">
				{#if thanks.lead}<b class="font-bold text-fg">{thanks.lead}</b>{/if}
				{thanks.text}
			</p>
			{#if question.can_change}
				<button
					type="button"
					onclick={change}
					aria-disabled={reopening ? 'true' : undefined}
					class="-mx-1 mt-0.5 inline-flex min-h-button-sm items-center rounded-sm px-1 text-sm font-semibold text-fg underline underline-offset-3"
				>
					{t('questions.change')}
				</button>
			{/if}
		{:else}
			<p class="mt-1 text-sm text-fg-muted">{questionText(question)}</p>
		{/if}
	</div>

	{#if !thanked}
		<form class="col-span-full mt-1 grid gap-2" novalidate onsubmit={send}>
			{#if own && writing}
				<label class="grid gap-1.5 text-sm font-semibold">
					{t('questions.answerPlaceholder')}
					<textarea
						bind:this={field}
						bind:value={words}
						required
						maxlength={ANSWER_MAX_LENGTH}
						aria-invalid={empty ? 'true' : undefined}
						aria-describedby={problem ? `${id}-problem` : undefined}
						class="h-20 resize-none rounded-panel border border-border bg-surface px-3 py-2.5 text-base font-normal text-fg"
					></textarea>
				</label>
			{/if}
			<div class="grid grid-cols-2 gap-2">
				{#each ['yes', 'no'] as const as choice (choice)}
					{@const turning = busy === choice}
					{@const sends = own && writing && choice === 'yes'}
					<button
						type={sends ? 'submit' : 'button'}
						onclick={sends ? undefined : (event) => choose(event, choice)}
						aria-disabled={busy || reopening ? 'true' : undefined}
						aria-busy={turning ? 'true' : undefined}
						class={[answerButton, choice === 'yes' ? yes : no]}
					>
						<span
							class={[
								'absolute size-4.5 rounded-full border-2 [animation-duration:var(--motion-spin)]',
								choice === 'yes'
									? 'border-accent-fg/20 border-t-accent-fg'
									: 'border-fg/20 border-t-fg',
								turning ? 'animate-spin' : 'opacity-0'
							]}
							aria-hidden="true"
						></span>
						<!-- The words stay under the spinner, so that the button keeps its width. -->
						<span
							class={turning ? 'opacity-0' : undefined}
							aria-hidden={turning ? 'true' : undefined}
						>
							{sends ? t('questions.send') : questionPart(question, choice)}
						</span>
						{#if turning}<span class="sr-only">{t('portal.question.sending')}</span>{/if}
					</button>
				{/each}
			</div>
		</form>
	{/if}

	{#if problem}
		<p bind:this={problemLine} id={`${id}-problem`} class="col-span-full text-sm text-fg">
			{problem}
		</p>
	{/if}
</article>
