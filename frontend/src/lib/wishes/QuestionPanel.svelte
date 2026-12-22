<script lang="ts">
	import { page } from '$app/state';
	import { can } from '#lib/api/auth.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import {
		editQuestion,
		withdrawQuestion,
		type Question,
		type QuestionState
	} from '#lib/api/questions.ts';
	import { formatRelative } from '#lib/format.ts';
	import { i18n, t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import { answerWords, questionPart, questionText } from '#lib/questions/words.ts';
	import StatusBadge from './StatusBadge.svelte';
	import type { Tone } from './labels';

	/**
	 * The questions about a wish and its volumes on the page of the wish in the admin area,
	 * newest first: what was asked and by whom, and the answer. Whoever manages requests changes
	 * the words of an open question or takes it back.
	 */
	let {
		wishId,
		questions,
		onchange
	}: {
		/** The wish of the page; questions about one of its volumes name the volume. */
		wishId: number;
		questions: Question[];
		/** After a change: load the wish and its questions again. */
		onchange: () => void;
	} = $props();

	const manager = $derived(can(page.data.auth?.user, 'manage_requests'));

	const stateLabel: Record<QuestionState, MessageKey> = {
		open: 'questions.admin.state.open',
		answered: 'questions.admin.state.answered',
		withdrawn: 'questions.admin.state.withdrawn',
		obsolete: 'questions.admin.state.obsolete'
	};
	const stateTone: Record<QuestionState, Tone> = {
		open: 'warn',
		answered: 'ok',
		withdrawn: 'muted',
		obsolete: 'muted'
	};

	let editing = $state<number | null>(null);
	let draft = $state('');
	let busy = $state<number | null>(null);
	let problems = $state<Record<number, string>>({});

	function asked(question: Question): string {
		const when = formatRelative(question.asked_at, i18n.locale);
		if (question.asked_by === 'audioarr') return t('questions.admin.askedByAudioarr', { when });
		if (question.asked_by_login) {
			return t('questions.admin.askedBy', { login: question.asked_by_login, when });
		}
		return t('questions.admin.askedByAdmin', { when });
	}

	/** What the words of the question are for: the question itself, the reason, or own words. */
	function textLabel(question: Question): MessageKey {
		if (question.reason === 'own_question') return 'questions.admin.text.own';
		if (question.reason === 'not_possible') return 'questions.admin.text.reason';
		return 'questions.admin.text.optional';
	}

	function startEditing(question: Question): void {
		editing = question.id;
		draft = question.text ?? '';
		delete problems[question.id];
	}

	async function run(question: Question, change: () => Promise<Question>): Promise<void> {
		busy = question.id;
		delete problems[question.id];
		try {
			await change();
			editing = null;
			onchange();
		} catch (cause) {
			problems[question.id] = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = null;
		}
	}

	const small =
		'inline-flex h-8.5 items-center rounded-md border border-border-strong px-3 text-[0.84375rem] font-bold hover:bg-surface-hover disabled:opacity-50';
</script>

<section class="grid gap-2" aria-labelledby="questions-title">
	<h2 id="questions-title" class="text-lg font-semibold">{t('questions.admin.panel')}</h2>
	<ul class="divide-y divide-border rounded-lg border border-border bg-surface-raised">
		{#each questions as question (question.id)}
			{@const answer = answerWords(question)}
			<li class="grid gap-1.5 px-4 py-3">
				<div class="flex flex-wrap items-center gap-x-2 gap-y-1">
					<StatusBadge label={t(stateLabel[question.state])} tone={stateTone[question.state]} />
					<span class="text-sm font-semibold">{questionPart(question, 'pill')}</span>
					{#if question.wish_id !== wishId}
						<span class="min-w-0 truncate text-sm text-fg-muted">
							{t('questions.admin.about', { title: question.title })}
						</span>
					{/if}
				</div>
				<p class="text-sm">{questionText(question)}</p>
				<p class="text-xs text-fg-muted">
					{asked(question)}
					{#if question.reminded}· {t('questions.admin.reminded')}{/if}
				</p>
				{#if answer && question.answered_at}
					<p class="text-sm">
						<span class="font-semibold">{t('questions.admin.answer', { answer })}</span>
						<span class="text-fg-muted">
							· {formatRelative(question.answered_at, i18n.locale)}
						</span>
					</p>
				{:else if question.state === 'open'}
					<p class="text-sm text-fg-muted">{t('questions.admin.waiting')}</p>
				{/if}

				{#if manager && question.state === 'open'}
					{#if editing === question.id}
						<form
							onsubmit={(event) => {
								event.preventDefault();
								void run(question, () => editQuestion(question.id, draft.trim() || null));
							}}
							class="grid gap-2 pt-1"
						>
							<label class="text-sm font-semibold" for="question-{question.id}-text">
								{t(textLabel(question))}
							</label>
							<textarea
								id="question-{question.id}-text"
								bind:value={draft}
								maxlength="1000"
								rows="3"
								placeholder={question.reason === 'own_question' ? '' : questionText(question)}
								class="rounded-md border border-border bg-surface px-3 py-2 text-sm"></textarea>
							<div class="flex flex-wrap gap-2">
								<button
									type="submit"
									disabled={busy === question.id}
									class="inline-flex h-8.5 items-center rounded-md bg-accent px-3.5 text-[0.84375rem] font-bold text-accent-fg disabled:opacity-50"
								>
									{t('questions.admin.save')}
								</button>
								<button
									type="button"
									onclick={() => (editing = null)}
									class="inline-flex h-8.5 items-center rounded-md px-3 text-[0.84375rem] font-semibold text-fg-muted hover:text-fg"
								>
									{t('wish.action.keep')}
								</button>
							</div>
						</form>
					{:else}
						<div class="flex flex-wrap gap-2 pt-1">
							<button
								type="button"
								disabled={busy === question.id}
								onclick={() => startEditing(question)}
								class={small}
							>
								{t('questions.admin.edit')}
							</button>
							<button
								type="button"
								disabled={busy === question.id}
								onclick={() => run(question, () => withdrawQuestion(question.id))}
								class={small}
							>
								{t(
									question.reason === 'not_possible'
										? 'questions.admin.withdrawNo'
										: 'questions.admin.withdraw'
								)}
							</button>
						</div>
					{/if}
				{/if}
				{#if problems[question.id]}
					<p class="text-sm text-danger" role="alert">{problems[question.id]}</p>
				{/if}
			</li>
		{/each}
	</ul>
</section>
