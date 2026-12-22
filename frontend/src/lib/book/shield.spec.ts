import { describe, expect, it } from 'vitest';
import { createShield, SHIELD_MS } from './shield.ts';

/** A shield on a clock the test moves by hand. */
function setup() {
	let time = 1000;
	const shield = createShield(() => time);
	return {
		shield,
		wait(ms: number) {
			time += ms;
		}
	};
}

const tap = { inLayer: false, onToast: false, detail: 1 };

describe('the click shield', () => {
	it('lets every click through while nothing opened or closed', () => {
		const { shield } = setup();

		expect(shield.blocks(tap)).toBe(false);
		expect(shield.blocks({ ...tap, inLayer: true })).toBe(false);
		expect(shield.blocks({ ...tap, detail: 0 })).toBe(false);
	});

	it('cancels taps inside the book for a moment after it opened', () => {
		const { shield, wait } = setup();
		shield.guard();

		expect(shield.blocks({ ...tap, inLayer: true })).toBe(true);
		// What lies outside the book (the toast) is not the book's.
		expect(shield.blocks(tap)).toBe(false);

		wait(SHIELD_MS - 1);
		expect(shield.blocks({ ...tap, inLayer: true })).toBe(true);
		wait(1);
		expect(shield.blocks({ ...tap, inLayer: true })).toBe(false);
	});

	it('cancels taps anywhere for a moment after the book closed, but not on the toast', () => {
		const { shield, wait } = setup();
		shield.shield();

		expect(shield.blocks(tap)).toBe(true);
		expect(shield.blocks({ ...tap, inLayer: true })).toBe(true);
		expect(shield.blocks({ ...tap, onToast: true })).toBe(false);

		wait(SHIELD_MS);
		expect(shield.blocks(tap)).toBe(false);
	});

	it('lets the keyboard through after the book closed', () => {
		const { shield } = setup();
		shield.shield();

		expect(shield.blocks({ ...tap, detail: 0 })).toBe(false);
	});

	it('starts its moment afresh when the book opens again', () => {
		const { shield, wait } = setup();
		shield.guard();
		wait(300);
		shield.guard();
		wait(300);

		expect(shield.blocks({ ...tap, inLayer: true })).toBe(true);
	});
});
