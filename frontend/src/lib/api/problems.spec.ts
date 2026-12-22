import { describe, expect, it } from 'vitest';
import { ApiError } from './client';
import { problemOf } from './problems';

describe('problemOf', () => {
	it('reads plain text', () => {
		const problem = problemOf(new ApiError(409, { detail: 'Der Wunsch ist abgeschlossen' }));
		expect(problem).toMatchObject({ status: 409, message: 'Der Wunsch ist abgeschlossen' });
	});

	it('reads a wish conflict with the ids it names', () => {
		const problem = problemOf(
			new ApiError(409, {
				detail: { message: 'Schon gewünscht', wish_id: 7, library_item_id: null }
			})
		);
		expect(problem).toEqual({
			status: 409,
			message: 'Schon gewünscht',
			wishId: 7,
			libraryItemId: null,
			limitReached: false
		});
	});

	it('knows when a limit left no room', () => {
		const problem = problemOf(
			new ApiError(409, {
				detail: {
					message: 'Höchstens 3 offene Anfragen, du hast schon 3',
					wish_id: null,
					library_item_id: null,
					limit_reached: true
				}
			})
		);
		expect(problem).toMatchObject({ status: 409, limitReached: true, wishId: null });
		expect(problemOf(new ApiError(409, { detail: 'Der Wunsch ist abgeschlossen' }))).toMatchObject({
			limitReached: false
		});
	});

	it('joins field errors without the pydantic prefix', () => {
		const problem = problemOf(
			new ApiError(422, {
				detail: [{ loc: ['body'], msg: 'Value error, exactly one target is required' }]
			})
		);
		expect(problem.message).toBe('exactly one target is required');
	});

	it('has no message for network errors and foreign errors', () => {
		expect(problemOf(new ApiError(null)).message).toBeNull();
		expect(problemOf(new Error('boom'))).toMatchObject({ status: null, message: null });
	});
});
