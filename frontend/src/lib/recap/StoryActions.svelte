<script module lang="ts">
	/** The light button at the foot of a card, full width; the summary's "Zu meinen Hörbüchern" too. */
	export const lightButton =
		'relative inline-flex h-button w-full items-center justify-center gap-2.5 overflow-hidden rounded-button bg-accent px-7 text-[1.0625rem] font-bold text-accent-fg [transition:scale_var(--motion-press)_var(--motion-ease-answer),background-color_var(--motion-done)_var(--motion-ease-standard),color_var(--motion-done)_var(--motion-ease-standard)] hover:bg-[color-mix(in_srgb,var(--accent)_88%,var(--accent-fg))] active:scale-[.97] [@media(hover:hover)]:[transition-duration:var(--motion-press),var(--motion-hover),var(--motion-hover)]';
</script>

<script lang="ts">
	import { requesting } from '#lib/book/requesting.svelte.ts';
	import { ANSWER_MAX_LENGTH } from '#lib/book/question.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { answering } from '#lib/mine/answering.svelte.ts';
	import { ExternalLink } from '@lucide/svelte';
	import { tick, untrack } from 'svelte';
	import type { CardAction, StoryCard } from './cards.ts';
	import type { Hold } from './timing.ts';

	/**
	 * The buttons at the foot of a card of the story (prototype-spec §10.3), full width: the light
	 * one first, the ghosts under it, then the hint how to go on and what went wrong. The story
	 * does what they stand for (`onact`). "Antworten" to an admin's own question opens the field
	 * for the person's words first, as in "Meine Hörbücher", and the light button sends from it.
	 * A tap that is the rest of a double tap, or that comes in the first moment after the card
	 * appeared (`ready`), does nothing. The mouse over them and the focus in them hold the time.
	 */
	let {
		card,
		hint,
		problem,
		undoing,
		ready,
		onact,
		onfield,
		onhold
	}: {
		card: StoryCard;
		/** How to go on, under a card that waits. */
		hint: string | null;
		/** What went wrong with the last action. */
		problem: string | null;
		/** "Rückgängig" is on its way. */
		undoing: boolean;
		/** The card has been there long enough to take a tap. */
		ready: () => boolean;
		onact: (action: CardAction, text?: string) => void;
		/** "Antworten" opened the field for the own words: the card waits for them. */
		onfield: () => void;
		onhold: (reason: Extract<Hold, 'hover' | 'focus'>, on: boolean) => void;
	} = $props();

	const id = $props.id();
	let root = $state<HTMLElement | null>(null);
	let field = $state<HTMLTextAreaElement | null>(null);
	let writing = $state(false);
	let words = $state('');

	const question = $derived(card.question);
	const own = $derived(question?.reason === 'own_question');
	const answeringNow = $derived(question ? (answering.busy.get(question.id) ?? null) : null);
	const reopening = $derived(question ? answering.reopening.has(question.id) : false);
	const asking = $derived(
		card.kind === 'offer' && card.item.book?.asin ? requesting.has(card.item.book.asin) : false
	);

	// Another card, or the question answered or open again: the field for the own words closes.
	$effect(() => {
		void card.key;
		void card.kind;
		untrack(() => {
			writing = false;
			words = '';
		});
	});

	function busy(action: CardAction): boolean {
		switch (action.kind) {
			case 'yes':
				return answeringNow === 'yes';
			case 'no':
				return answeringNow === 'no';
			case 'change':
				return reopening;
			case 'request':
				return asking;
			case 'undo':
				return undoing;
			default:
				return false;
		}
	}

	/** Something of this card is on its way: its buttons wait. */
	const waiting = $derived(answeringNow !== null || reopening || asking || undoing);

	async function tap(event: MouseEvent, action: CardAction): Promise<void> {
		if (event.detail > 1 || !ready() || waiting) return;
		if (action.kind === 'yes' && own && !writing) {
			// "Antworten": first the field for the answer.
			writing = true;
			onfield();
			await tick();
			field?.focus();
			return;
		}
		onact(action, action.kind === 'yes' && own ? words : undefined);
	}

	function send(event: SubmitEvent): void {
		event.preventDefault();
		if (waiting || !ready()) return;
		const yes = card.actions.find((action) => action.kind === 'yes');
		if (yes) onact(yes, words);
		// Nothing written: the field says why, and the person writes on there.
		if (words.trim() === '') field?.focus();
	}

	function label(action: CardAction): string {
		switch (action.kind) {
			case 'yes':
				return own && writing ? t('questions.send') : action.label;
			case 'no':
				return action.label;
			case 'change':
				return t('questions.change');
			case 'request':
				return t('portal.book.request');
			case 'dismiss':
				return t('recap.offer.no');
			case 'undo':
				return t('portal.toast.undo');
			case 'listen':
				return t('portal.listen');
		}
	}

	/** The busy words for screen readers while the spinner turns. */
	function busyWords(action: CardAction): string {
		return t(action.kind === 'request' ? 'portal.book.requesting' : 'portal.question.sending');
	}

	const LIGHT: ReadonlySet<CardAction['kind']> = new Set(['listen', 'yes', 'request']);

	const light = lightButton;
	const ghost =
		'relative inline-flex h-button w-full items-center justify-center gap-2 rounded-button border border-scrim-fg/30 px-4.5 font-semibold text-scrim-fg hover:border-scrim-fg/60';
</script>

<div
	bind:this={root}
	role="group"
	onpointerenter={(event) => event.pointerType === 'mouse' && onhold('hover', true)}
	onpointerleave={(event) => event.pointerType === 'mouse' && onhold('hover', false)}
	onfocusin={() => onhold('focus', true)}
	onfocusout={(event) => {
		const next = event.relatedTarget;
		if (!(next instanceof Node) || !root?.contains(next)) onhold('focus', false);
	}}
	class="relative z-2 grid gap-2.5"
>
	{#if own && writing && card.kind === 'question'}
		<form id={`${id}-own`} novalidate onsubmit={send} class="grid">
			<label class="grid gap-1.5 text-left text-sm font-semibold text-scrim-fg">
				{t('questions.answerPlaceholder')}
				<textarea
					bind:this={field}
					bind:value={words}
					required
					maxlength={ANSWER_MAX_LENGTH}
					aria-describedby={problem ? `${id}-problem` : undefined}
					class="h-24 resize-none rounded-panel border border-scrim-fg/30 bg-scrim-ink/22 px-3 py-2.5 text-base font-normal text-scrim-fg select-text"
				></textarea>
			</label>
		</form>
	{/if}

	{#each card.actions as action (action.kind)}
		{@const turning = busy(action)}
		{#if action.kind === 'listen'}
			<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- Audiobookshelf -->
			<a
				href={action.href}
				target="_blank"
				rel="external noopener noreferrer"
				onclick={(event) => {
					if (event.detail > 1 || !ready()) {
						event.preventDefault();
						return;
					}
					onact(action);
				}}
				class={light}
			>
				{label(action)}
				<ExternalLink class="size-4.5" aria-hidden="true" />
			</a>
		{:else}
			{@const sends = action.kind === 'yes' && own && writing}
			<button
				type={sends ? 'submit' : 'button'}
				form={sends ? `${id}-own` : undefined}
				onclick={sends ? undefined : (event) => tap(event, action)}
				aria-disabled={waiting ? 'true' : undefined}
				aria-busy={turning ? 'true' : undefined}
				class={LIGHT.has(action.kind) ? light : ghost}
			>
				<span
					class={[
						'absolute size-5.5 rounded-full border-[2.5px] [animation-duration:var(--motion-spin)]',
						LIGHT.has(action.kind)
							? 'border-accent-fg/20 border-t-accent-fg'
							: 'border-scrim-fg/25 border-t-scrim-fg',
						turning ? 'animate-spin' : 'opacity-0'
					]}
					aria-hidden="true"
				></span>
				<!-- The words stay under the spinner, so that the button keeps its width. -->
				<span
					class={[
						'transition-opacity duration-(--motion-label) ease-(--motion-ease-standard)',
						turning && 'opacity-0'
					]}
					aria-hidden={turning ? 'true' : undefined}
				>
					{label(action)}
				</span>
				{#if turning}<span class="sr-only">{busyWords(action)}</span>{/if}
			</button>
		{/if}
	{/each}

	{#if problem}
		<p id={`${id}-problem`} class="text-center text-[0.9375rem] text-balance text-scrim-fg">
			{problem}
		</p>
	{/if}
	{#if hint}
		<p class="mt-0.5 text-center text-sm text-balance text-on-stage">{hint}</p>
	{/if}
</div>
