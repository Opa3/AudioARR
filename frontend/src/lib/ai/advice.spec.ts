import type { ReleaseAdvice, ReleaseJudgement } from '#lib/api/ai.ts';
import { describe, expect, it } from 'vitest';
import { judgementOf, judgementTone } from './advice';

const judgement = (overrides: Partial<ReleaseJudgement>): ReleaseJudgement => ({
	release_id: 1,
	match: 'same_book',
	fits_wish: true,
	reason: 'Band 2',
	...overrides
});

describe('AI advice on hits', () => {
	it('finds the judgement of a hit', () => {
		const advice: ReleaseAdvice = {
			wish_id: 7,
			recommended_release_id: 1,
			confidence: 'high',
			summary: 'Passt.',
			judgements: [judgement({}), judgement({ release_id: 2, match: 'other_book' })],
			release_ids: [1, 2, 3],
			model: 'claude-opus-5-5',
			call_id: 4
		};

		expect(judgementOf(advice, 2)?.match).toBe('other_book');
		expect(judgementOf(advice, 3)).toBeUndefined();
		expect(judgementOf(null, 1)).toBeUndefined();
	});

	it('colours the verdict', () => {
		expect(judgementTone(judgement({}))).toBe('ok');
		expect(judgementTone(judgement({ fits_wish: false }))).toBe('warn');
		expect(judgementTone(judgement({ match: 'unclear' }))).toBe('warn');
		expect(judgementTone(judgement({ match: 'other_book', fits_wish: true }))).toBe('danger');
	});
});
