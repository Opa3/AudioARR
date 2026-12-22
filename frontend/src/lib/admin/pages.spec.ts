import { describe, expect, it } from 'vitest';
import { navGroups, visible, type NavGroup } from './pages.ts';

const everybody = () => true;

describe('navGroups', () => {
	it('has the Gesamtübersicht right below the overview, in the group without a heading', () => {
		const first = navGroups[0];
		expect(first.label).toBeNull();
		expect(first.entries.map((entry) => entry.route)).toEqual(['/', '/dashboard']);
	});

	it('leaves the page out of the navigation until it is switched on', () => {
		const entry = navGroups[0].entries.find((candidate) => candidate.route === '/dashboard');
		expect(entry?.shown?.()).toBe(false);
	});
});

describe('visible', () => {
	const groups: readonly NavGroup[] = [
		{
			label: null,
			entries: [
				{ route: '/', label: 'nav.overview', icon: navGroups[0].entries[0].icon },
				{
					route: '/dashboard',
					label: 'dashboard.nav',
					icon: navGroups[0].entries[0].icon,
					shown: () => false
				}
			]
		},
		{
			label: 'nav.group.media',
			entries: [
				{
					route: '/library',
					label: 'nav.library',
					icon: navGroups[0].entries[0].icon,
					shown: () => false
				}
			]
		}
	];

	it('drops the entries that are not shown now, and a group left empty', () => {
		const shown = visible(groups, everybody);
		expect(shown.map((group) => group.entries.map((entry) => entry.route))).toEqual([['/']]);
	});

	it('keeps an entry without `shown`', () => {
		expect(visible(navGroups, everybody)[0].entries.map((entry) => entry.route)).toContain('/');
	});

	it('drops what the person may not open', () => {
		const only = visible(navGroups, (route) => route === '/wishes');
		expect(only.flatMap((group) => group.entries.map((entry) => entry.route))).toEqual(['/wishes']);
	});
});
