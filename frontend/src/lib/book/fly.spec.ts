import { afterEach, describe, expect, it } from 'vitest';
import { armTabFlight, disarmTabFlight, takeTabFlight } from './fly.ts';

describe('the flight to "Meine Hörbücher"', () => {
	afterEach(() => {
		disarmTabFlight('B0DE000001');
		disarmTabFlight('B0OTHER001');
	});

	it('goes once, when the book that asked closes', () => {
		armTabFlight('B0DE000001');

		expect(takeTabFlight('B0DE000001')).toBe(true);
		expect(takeTabFlight('B0DE000001')).toBe(false);
	});

	it('does not go for another book', () => {
		armTabFlight('B0DE000001');

		// A sheet over the page of the book that asked closed.
		expect(takeTabFlight('B0OTHER001')).toBe(false);
		expect(takeTabFlight('B0DE000001')).toBe(true);
	});

	it('goes for the book that asked last', () => {
		armTabFlight('B0DE000001');
		armTabFlight('B0OTHER001');

		expect(takeTabFlight('B0DE000001')).toBe(false);
		expect(takeTabFlight('B0OTHER001')).toBe(true);
	});

	it('does not go once the request was undone or withdrawn', () => {
		armTabFlight('B0DE000001');

		expect(disarmTabFlight('B0OTHER001')).toBe(false);
		expect(disarmTabFlight('B0DE000001')).toBe(true);
		expect(disarmTabFlight('B0DE000001')).toBe(false);
		expect(takeTabFlight('B0DE000001')).toBe(false);
	});
});
