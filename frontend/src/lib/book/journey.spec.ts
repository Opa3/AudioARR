import { describe, expect, it } from 'vitest';
import { translate } from '#lib/i18n/translate.ts';
import { portalState, type StateInput } from '#lib/portal/state.ts';
import { grownRails, journey, wayLine, type Journey } from './journey.ts';

const standing = (input: StateInput) => portalState(input, 'de');

/** Each step as "name: state", to compare a whole journey at a glance. */
function states(found: Journey): string[] {
	return found.steps.map((step) => `${translate('de', step.title)}: ${step.state}`);
}

function texts(found: Journey): string[] {
	return found.steps.map((step) => translate('de', step.text));
}

describe('journey before a request', () => {
	it('says what will happen, all four steps still to come', () => {
		const found = journey(null, { approval: true });
		expect(translate('de', found.heading)).toBe('So geht es weiter');
		expect(found.current).toBe(-1);
		expect(states(found)).toEqual([
			'Du fragst an: todo',
			'Ein Admin gibt frei: todo',
			'AudioARR besorgt es: todo',
			'Du hörst es: todo'
		]);
		expect(texts(found)).toEqual([
			'Einmal auf „Anfragen“ drücken genügt.',
			'Das geht meist noch am selben Tag.',
			'Suchen, laden, Kapitel ordnen. Du musst nichts tun.',
			'In der App Audiobookshelf.'
		]);
		expect(found.steps.every((step) => !step.needs && step.suffix === null)).toBe(true);
	});

	it('shows step 2 as done from the start where no approval is needed', () => {
		const found = journey(null, { approval: false });
		expect(states(found)).toEqual([
			'Du fragst an: todo',
			'Ein Admin gibt frei: done',
			'AudioARR besorgt es: todo',
			'Du hörst es: todo'
		]);
		expect(translate('de', found.steps[1].text)).toBe('Für dich nicht nötig, es geht gleich los.');
		expect(found.steps[1].suffix).toBe('portal.step.done');
	});

	it('starts again once a request ended', () => {
		const found = journey(standing({ status: 'cancelled' }), { approval: true });
		expect(found.heading).toBe('portal.journey.before');
		expect(found.current).toBe(-1);
	});
});

describe('journey after a request', () => {
	it('stands at step 2 while it waits for approval', () => {
		const found = journey(standing({ status: 'awaiting_approval' }), { approval: true });
		expect(translate('de', found.heading)).toBe('So weit ist es');
		expect(found.current).toBe(1);
		expect(states(found)).toEqual([
			'Du fragst an: done',
			'Ein Admin gibt frei: now',
			'AudioARR besorgt es: todo',
			'Du hörst es: todo'
		]);
		expect(found.steps.map((step) => step.suffix)).toEqual([
			'portal.step.done',
			'portal.step.now',
			null,
			null
		]);
	});

	it('stands at step 3 while AudioARR fetches it, also when not found yet', () => {
		for (const status of ['searching', 'downloading', 'not_found'] as const) {
			const found = journey(standing({ status }), { approval: true });
			expect(found.current).toBe(2);
			expect(states(found)).toEqual([
				'Du fragst an: done',
				'Ein Admin gibt frei: done',
				'AudioARR besorgt es: now',
				'Du hörst es: todo'
			]);
			expect(texts(found)[1]).toBe('Das geht meist noch am selben Tag.');
		}
	});

	it('stands at step 4 once it is ready', () => {
		const found = journey(standing({ owned: true }), { approval: true });
		expect(found.current).toBe(3);
		expect(states(found)).toEqual([
			'Du fragst an: done',
			'Ein Admin gibt frei: done',
			'AudioARR besorgt es: done',
			'Du hörst es: now'
		]);
	});

	it('says that approval was not needed', () => {
		const found = journey(standing({ status: 'searching' }), { approval: false });
		expect(found.steps[1]).toMatchObject({ state: 'done', text: 'portal.journey.noApproval' });
	});

	it('believes the request when it does wait for approval', () => {
		const found = journey(standing({ status: 'awaiting_approval' }), { approval: false });
		expect(found.steps[1]).toMatchObject({ state: 'now', text: 'portal.journey.approve' });
	});
});

describe('journey with a question', () => {
	it('asks for the answer at the step the request is at', () => {
		const found = journey(standing({ status: 'searching', asksYou: true }), { approval: true });
		expect(translate('de', found.heading)).toBe('Wir brauchen deine Antwort');
		expect(found.current).toBe(2);
		expect(found.steps[2]).toMatchObject({ state: 'now', needs: true });
		expect(translate('de', found.steps[2].text)).toBe(
			'AudioARR hat eine Frage an dich. Antworte oben, dann geht es weiter.'
		);
		expect(found.steps.filter((step) => step.needs)).toHaveLength(1);
		expect(states(found)).toEqual([
			'Du fragst an: done',
			'Ein Admin gibt frei: done',
			'AudioARR besorgt es: now',
			'Du hörst es: todo'
		]);
	});

	it('asks at step 3 whatever the status, with one current step', () => {
		// An admin asks instead of turning the request down: it still waits for approval.
		const found = journey(standing({ status: 'awaiting_approval', asksYou: true }), {
			approval: true
		});
		expect(found.current).toBe(2);
		// Step 2 still looks like where the request stands, never like a step not reached
		// between a done one and the current one; the current step is step 3 alone.
		expect(states(found)).toEqual([
			'Du fragst an: done',
			'Ein Admin gibt frei: now',
			'AudioARR besorgt es: now',
			'Du hörst es: todo'
		]);
		expect(found.steps[2]).toMatchObject({
			needs: true,
			text: 'portal.journey.fetchQuestion',
			suffix: 'portal.step.now'
		});
		expect(found.steps[1]).toMatchObject({
			needs: false,
			text: 'portal.journey.approve',
			suffix: null
		});
		expect(found.steps.filter((step) => step.suffix === 'portal.step.now')).toHaveLength(1);
		const reached = found.steps.map((step) => step.state !== 'todo');
		expect(reached.slice(0, found.current + 1).every(Boolean)).toBe(true);

		// Not found yet, or waiting for its release day: the same.
		for (const input of [
			{ status: 'not_found' as const, asksYou: true },
			{ status: 'searching' as const, releaseDate: '2099-01-01', asksYou: true }
		]) {
			const asked = journey(standing(input), { approval: false });
			expect(asked.current).toBe(2);
			expect(asked.steps[1]).toMatchObject({ state: 'done', text: 'portal.journey.noApproval' });
			expect(asked.steps[2].needs).toBe(true);
		}
	});

	it('has no steps for "Geht gerade nicht", whose request ended', () => {
		const found = journey(standing({ status: 'rejected', asksYou: true }), { approval: true });
		expect(found.current).toBe(-1);
		expect(found.steps.some((step) => step.needs)).toBe(false);
	});
});

describe('wayLine', () => {
	const line = (input: StateInput, approval = true) => {
		const shown = standing(input);
		if (!shown) throw new Error('no standing');
		const found = wayLine(shown, { approval });
		return { ...found, words: translate('de', found.text, found.params) };
	};

	it('says the step and what happens there, in the words of the state', () => {
		expect(line({ status: 'awaiting_approval' })).toMatchObject({
			step: 2,
			words: 'Wartet auf Freigabe',
			parts: ['done', 'now', 'todo', 'todo']
		});
		expect(line({ status: 'downloading' })).toMatchObject({
			step: 3,
			words: 'Wird besorgt',
			parts: ['done', 'done', 'now', 'todo']
		});
		expect(line({ status: 'not_found' })).toMatchObject({
			step: 3,
			words: 'Noch nicht gefunden, wir suchen jeden Tag weiter'
		});
		expect(line({ status: 'searching', releaseDate: '2099-03-04' })).toMatchObject({
			step: 3,
			words: 'Erscheint am 04.03.2099'
		});
	});

	it('counts step 2 as done for whoever needs no approval', () => {
		expect(line({ status: 'searching' }, false).parts).toEqual(['done', 'done', 'now', 'todo']);
	});
});

describe('grownRails', () => {
	const before = journey(null, { approval: true });

	it('grows the rail from "Du fragst an" once the request is there', () => {
		const after = journey(standing({ status: 'awaiting_approval' }), { approval: true });
		expect(grownRails(before, after)).toEqual([0]);
	});

	it('grows only the rails that were not paper yet', () => {
		const free = journey(null, { approval: false });
		const after = journey(standing({ status: 'searching' }), { approval: false });
		expect(states(after).slice(0, 2)).toEqual(['Du fragst an: done', 'Ein Admin gibt frei: done']);
		expect(grownRails(free, after)).toEqual([0]);
	});

	it('grows every rail a jump went past, never the one after the last step', () => {
		const ready = journey(standing({ status: 'fulfilled' }), { approval: true });
		expect(ready.steps.map((step) => step.state)).toEqual(['done', 'done', 'done', 'now']);
		expect(grownRails(before, ready)).toEqual([0, 1, 2]);
	});

	it('grows nothing where nothing became done, nor backwards', () => {
		const after = journey(standing({ status: 'awaiting_approval' }), { approval: true });
		expect(grownRails(after, after)).toEqual([]);
		expect(grownRails(after, before)).toEqual([]);
		expect(grownRails(before, { ...after, steps: after.steps.slice(0, 3) })).toEqual([]);
	});
});
