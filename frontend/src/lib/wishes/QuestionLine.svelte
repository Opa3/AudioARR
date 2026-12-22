<script lang="ts">
	import type { Question } from '#lib/api/questions.ts';
	import type { Wish } from '#lib/api/wishes.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { answerWords, questionPart } from '#lib/questions/words.ts';
	import { MessageCircleQuestionMark } from '@lucide/svelte';

	/**
	 * The question of a wish in one line, for the lists of the admin area: what was asked, and
	 * the answer or that none came yet. A series without one of its own says how many of its
	 * volumes have one.
	 */
	let { wish }: { wish: Wish } = $props();

	function shown(question: Question | null | undefined): question is Question {
		return question?.state === 'open' || question?.state === 'answered';
	}

	const question = $derived(shown(wish.question) ? wish.question : null);
	const volumes = $derived(
		question ? 0 : wish.volumes.filter((volume) => shown(volume.question)).length
	);
	/** "Geht gerade nicht" turned the wish down; no admin waits for its answer. */
	const waits = $derived(question?.state === 'open' && question.reason !== 'not_possible');
	const words = $derived.by(() => {
		if (!question) return volumes > 0 ? t('questions.admin.volumes', { count: volumes }) : null;
		const pill = questionPart(question, 'pill');
		const answer = answerWords(question);
		if (answer) return `${pill} · ${t('questions.admin.answer', { answer })}`;
		return waits ? `${pill} · ${t('questions.admin.waiting')}` : pill;
	});
	const tone = $derived(
		question?.state === 'answered' ? 'text-ok' : waits || !question ? 'text-warn' : 'text-fg-muted'
	);
</script>

{#if words}
	<p class="mt-0.5 flex min-w-0 items-start gap-1.5 text-[0.8125rem]" title={words}>
		<MessageCircleQuestionMark
			class={['mt-0.5 size-3.5 shrink-0', tone]}
			strokeWidth={2.2}
			aria-hidden="true"
		/>
		<span class="relative line-clamp-2 min-w-0">
			<span class="sr-only">{t('questions.admin.section')}:</span>
			{words}
		</span>
	</p>
{/if}
