import { describe, expect, it } from 'vitest';
import type { CheckStatus, SetupArea, SetupCheck, SetupFinding } from '#lib/api/system.ts';
import { areaViews, problemCount } from './setupCheck.ts';

function finding(id: string, area: SetupArea, status: CheckStatus): SetupFinding {
	return { id, area, subject: id, status, message: '', hint: null, link: null, examples: [] };
}

function check(...findings: SetupFinding[]): SetupCheck {
	return { status: 'ok', checked_at: '2026-12-15T12:00:00Z', findings };
}

describe('areaViews', () => {
	it('groups by part in a fixed order and puts what is wrong first', () => {
		const views = areaViews(
			check(
				finding('path.a', 'paths', 'ok'),
				finding('connection.a', 'connections', 'skipped'),
				finding('connection.b', 'connections', 'ok'),
				finding('connection.c', 'connections', 'error'),
				finding('category.a', 'categories', 'warning'),
				finding('path.b', 'paths', 'error'),
				finding('connection.d', 'connections', 'error')
			)
		);

		expect(views.map((view) => view.area)).toEqual(['connections', 'categories', 'paths']);
		expect(views[0].findings.map((entry) => entry.id)).toEqual([
			'connection.c',
			'connection.d',
			'connection.b',
			'connection.a'
		]);
		expect(views[2].findings.map((entry) => entry.id)).toEqual(['path.b', 'path.a']);
		expect(views.map((view) => [view.errors, view.warnings])).toEqual([
			[2, 0],
			[0, 1],
			[1, 0]
		]);
	});

	it('leaves out a part without lines', () => {
		expect(areaViews(check(finding('path.a', 'paths', 'ok'))).map((view) => view.area)).toEqual([
			'paths'
		]);
	});
});

describe('problemCount', () => {
	it('counts errors and warnings, nothing else', () => {
		expect(
			problemCount(
				check(
					finding('a', 'paths', 'error'),
					finding('b', 'paths', 'warning'),
					finding('c', 'paths', 'warning'),
					finding('d', 'paths', 'skipped'),
					finding('e', 'paths', 'ok')
				)
			)
		).toEqual({ errors: 1, warnings: 2 });
	});
});
