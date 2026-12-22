import type { AdviceConfidence, ReleaseAdvice, ReleaseJudgement } from '#lib/api/ai.ts';
import type { MessageKey } from '#lib/i18n/translate.ts';
import type { Tone } from '#lib/wishes/labels.ts';

export const confidenceLabel: Record<AdviceConfidence, MessageKey> = {
	high: 'ai.advice.confidence.high',
	medium: 'ai.advice.confidence.medium',
	low: 'ai.advice.confidence.low'
};

export const matchLabel: Record<ReleaseJudgement['match'], MessageKey> = {
	same_book: 'ai.advice.match.same_book',
	other_book: 'ai.advice.match.other_book',
	unclear: 'ai.advice.match.unclear'
};

/** The model's judgement of one hit, if it gave one. */
export function judgementOf(
	advice: ReleaseAdvice | null | undefined,
	releaseId: number
): ReleaseJudgement | undefined {
	return advice?.judgements.find((judgement) => judgement.release_id === releaseId);
}

export function judgementTone(judgement: ReleaseJudgement): Tone {
	if (judgement.match === 'other_book') return 'danger';
	if (judgement.match === 'unclear' || !judgement.fits_wish) return 'warn';
	return 'ok';
}
