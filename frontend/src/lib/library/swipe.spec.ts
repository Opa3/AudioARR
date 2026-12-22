import { describe, expect, it } from 'vitest';
import type { AiTask, LibraryCheckAdvice, LibraryVerdict } from '#lib/api/ai.ts';
import type { SwipeCard } from '#lib/api/swipe.ts';
import {
	actionOf,
	dragOutcome,
	dragProgress,
	dragTilt,
	keyAction,
	mergeDeck,
	needsSecondLook,
	suggestedBook,
	sureMove,
	verdictOf,
	waitsForChecks
} from './swipe';

function check(
	verdict: LibraryVerdict,
	bestAsin: string | null = null
): AiTask<LibraryCheckAdvice> {
	return {
		id: 1,
		kind: 'ai.library_check',
		status: 'succeeded',
		created_at: '2026-11-21T20:00:00Z',
		finished_at: '2026-11-21T20:00:20Z',
		ok: true,
		error: null,
		value: {
			verdict,
			best_asin: bestAsin,
			candidates: [
				{ asin: 'B0OTHER', title: 'Ein anderes Buch' },
				{ asin: 'B0BEST', title: 'Das richtige Buch' }
			]
		} as unknown as LibraryCheckAdvice
	};
}

function card(id: number, overrides: Partial<SwipeCard> = {}): SwipeCard {
	return {
		item: {
			library_item_id: id,
			path: `Autor/Buch ${id}`,
			expected_path: `Autor/Serie (DE)/Buch ${id}`,
			status: 'misplaced',
			sure: true,
			findings: [],
			identity: null,
			book_id: null,
			managed: false,
			new: false,
			abs_item_id: null,
			ignored: false,
			ignored_by: null,
			approved: false,
			checked_at: '2026-11-21T20:00:00Z'
		},
		cover_url: null,
		audible_url: null,
		step: {
			library_item_id: id,
			source: `Autor/Buch ${id}`,
			target: `Autor/Serie (DE)/Buch ${id}`,
			can_move: true,
			problems: [],
			warnings: [],
			create: [],
			files: 3,
			linked_files: 0
		},
		ai_state: null,
		check: null,
		...overrides
	};
}

const ids = (cards: SwipeCard[]): number[] => cards.map((entry) => entry.item.library_item_id);

describe('dragOutcome', () => {
	it('counts a drag over a third of a narrow card', () => {
		expect(dragOutcome(110, 5, 320)).toBe('right');
		expect(dragOutcome(-110, 5, 320)).toBe('left');
		expect(dragOutcome(100, 5, 320)).toBeNull();
	});

	it('needs no more than 140 pixels on a wide card', () => {
		expect(dragOutcome(141, 0, 900)).toBe('right');
		expect(dragOutcome(120, 0, 900)).toBeNull();
	});

	it('counts a quick flick in the same direction', () => {
		expect(dragOutcome(-50, 4, 360, -0.9)).toBe('left');
		// Too short, too slow, or flicked back at the end.
		expect(dragOutcome(-30, 4, 360, -0.9)).toBeNull();
		expect(dragOutcome(-50, 4, 360, -0.3)).toBeNull();
		expect(dragOutcome(-50, 4, 360, 0.9)).toBeNull();
	});

	it('takes a mostly vertical drag for scrolling', () => {
		expect(dragOutcome(150, 200, 360)).toBeNull();
	});
});

describe('dragTilt and dragProgress', () => {
	it('lean with the drag and stop at the limits', () => {
		expect(dragTilt(0, 360)).toBe(0);
		expect(dragTilt(90, 360)).toBe(6);
		expect(dragTilt(-900, 360)).toBe(-12);
		expect(dragTilt(50, 0)).toBe(0);
		expect(dragProgress(60, 360)).toBe(0.5);
		expect(dragProgress(-500, 360)).toBe(1);
	});
});

describe('keyAction', () => {
	it('maps the arrow keys and undo', () => {
		expect(keyAction({ key: 'ArrowRight' })).toBe('approve');
		expect(keyAction({ key: 'ArrowLeft' })).toBe('keep');
		expect(keyAction({ key: 's' })).toBe('later');
		// Up and down scroll a long card.
		expect(keyAction({ key: 'ArrowDown' })).toBeNull();
		expect(keyAction({ key: 'ArrowUp' })).toBeNull();
		expect(keyAction({ key: 'Backspace' })).toBe('undo');
		expect(keyAction({ key: 'z' })).toBe('undo');
		expect(keyAction({ key: 'Enter' })).toBeNull();
		expect(actionOf('right')).toBe('approve');
		expect(actionOf('left')).toBe('keep');
	});

	it('stays out of the way while typing and of browser shortcuts', () => {
		expect(keyAction({ key: 'ArrowRight', target: { tagName: 'INPUT' } })).toBeNull();
		expect(keyAction({ key: 'ArrowLeft', target: { tagName: 'select' } })).toBeNull();
		expect(keyAction({ key: 'ArrowLeft', altKey: true })).toBeNull();
		expect(keyAction({ key: 'z', ctrlKey: true })).toBeNull();
		expect(keyAction({ key: 'z', metaKey: true })).toBeNull();
		expect(keyAction({ key: 'ArrowRight', target: { tagName: 'BUTTON' } })).toBe('approve');
	});
});

describe('mergeDeck', () => {
	it('keeps the card on top and takes the rest from the server', () => {
		const merged = mergeDeck([card(2), card(3)], [card(1), card(2), card(4)], new Set());
		expect(ids(merged)).toEqual([2, 1, 4]);
	});

	it('refreshes the card on top when the server sent it again', () => {
		const fresh = card(2, { ai_state: 'ready' });
		expect(mergeDeck([card(2)], [fresh], new Set())[0].ai_state).toBe('ready');
	});

	it('leaves out what was decided here while the answer was on its way', () => {
		const merged = mergeDeck([card(1), card(2)], [card(1), card(2), card(3)], new Set([1]));
		expect(ids(merged)).toEqual([2, 3]);
		expect(ids(mergeDeck([], [card(5)], new Set()))).toEqual([5]);
		// The top card stays even when the server has not dealt it this time.
		expect(ids(mergeDeck([card(9)], [card(1)], new Set()))).toEqual([9, 1]);
	});
});

describe('what the language model said', () => {
	it('only counts a check that is through', () => {
		expect(verdictOf(card(1))).toBeNull();
		expect(verdictOf(card(1, { ai_state: 'running', check: check('wrong') }))).toBeNull();
		expect(verdictOf(card(1, { ai_state: 'ready', check: check('confirmed') }))).toBe('confirmed');
		const failed = { ...check('wrong'), ok: false, value: null };
		expect(verdictOf(card(1, { ai_state: 'failed', check: failed }))).toBeNull();
	});

	it('asks twice before moving a book the model takes for another one', () => {
		expect(needsSecondLook(card(1, { ai_state: 'ready', check: check('wrong') }))).toBe(true);
		expect(needsSecondLook(card(1, { ai_state: 'ready', check: check('doubtful') }))).toBe(false);
		expect(needsSecondLook(card(1))).toBe(false);
	});

	it('asks twice when metadata.json names another book than the one the model found', () => {
		const found = card(1, { ai_state: 'ready', check: check('identified', 'B0BEST') });
		const identity = {
			source: 'metadata' as const,
			title: 'En tierra lejana',
			authors: ['Mara Fielding'],
			series: null,
			position: null,
			language: null,
			asin: 'B0SPANISH',
			sure: false
		};
		const spanish = { ...found, item: { ...found.item, identity } };
		const same = { ...found, item: { ...found.item, identity: { ...identity, asin: 'b0best' } } };
		const named = {
			...found,
			item: {
				...found.item,
				identity: { ...identity, asin: null },
				findings: [{ code: 'folder_other_book' as const, detail: 'Graufells Mission' }]
			}
		};

		expect(needsSecondLook(spanish)).toBe(true);
		expect(needsSecondLook(same)).toBe(false);
		// Without an ASIN the folder name decides.
		expect(needsSecondLook(named)).toBe(true);
		expect(needsSecondLook(found)).toBe(false);
		// The model found no edition: nothing to compare with.
		expect(needsSecondLook({ ...spanish, check: check('identified'), ai_state: 'ready' })).toBe(
			false
		);
	});

	it('calls no move sure that the model contradicts', () => {
		expect(sureMove(card(1))).toBe(true);
		expect(sureMove(card(1, { ai_state: 'ready', check: check('confirmed') }))).toBe(true);
		expect(sureMove(card(1, { ai_state: 'ready', check: check('wrong', 'B0BEST') }))).toBe(false);
		const unsure = card(1);
		expect(sureMove({ ...unsure, item: { ...unsure.item, sure: false } })).toBe(false);
	});

	it('names the book the model suggests instead', () => {
		const suggested = card(1, { ai_state: 'ready', check: check('wrong', 'B0BEST') });
		expect(suggestedBook(suggested)?.title).toBe('Das richtige Buch');
		expect(suggestedBook(card(1, { ai_state: 'ready', check: check('confirmed') }))).toBeNull();
		expect(
			suggestedBook(card(1, { ai_state: 'ready', check: check('wrong', 'B0GONE') }))
		).toBeNull();
	});
});

describe('waitsForChecks', () => {
	const status = { waiting: 5, ready: 2, ai_configured: true, ai_limit: null };

	it('waits while the model has cards left, unless it cannot go on', () => {
		expect(waitsForChecks(status)).toBe(true);
		expect(waitsForChecks({ ...status, ready: 5 })).toBe(false);
		expect(waitsForChecks({ ...status, ai_configured: false })).toBe(false);
		expect(waitsForChecks({ ...status, ai_limit: 'Grenze erreicht' })).toBe(false);
	});
});
