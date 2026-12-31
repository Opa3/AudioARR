/**
 * The pages of the admin area in one place: the side navigation draws its groups from here and
 * the jump box ("Suchen oder springen") its targets. A new page joins with one line.
 */
import { dashboardSwitch } from '#lib/dashboard/switch.svelte.ts';
import { ebooksSwitch } from '#lib/ebooks/switch.svelte.ts';
import type { MessageKey } from '#lib/i18n/translate.ts';
import {
	Activity,
	BookOpen,
	CalendarDays,
	ChartColumn,
	LayoutDashboard,
	LayoutPanelTop,
	Library,
	ListChecks,
	MessageSquareWarning,
	Server,
	Settings,
	Sparkles,
	Users
} from '@lucide/svelte';

export type AdminRoute =
	| '/'
	| '/dashboard'
	| '/library'
	| '/wishes'
	| '/ebooks'
	| '/lists'
	| '/calendar'
	| '/activity'
	| '/reports'
	| '/stats'
	| '/system'
	| '/users'
	| '/settings';

export interface NavEntry {
	route: AdminRoute;
	label: MessageKey;
	icon: typeof Library;
	/**
	 * Whether the entry is in the navigation right now. Left out: always. A page that has to be
	 * switched on in the settings answers with the switch; it reads state of Svelte, so the
	 * navigation follows it. The page itself opens by its address all the same.
	 */
	shown?: () => boolean;
}

export interface NavGroup {
	/** The first group has no heading: the overview stands on its own. */
	label: MessageKey | null;
	entries: readonly NavEntry[];
}

export const navGroups: readonly NavGroup[] = [
	{
		label: null,
		entries: [
			{ route: '/', label: 'nav.overview', icon: LayoutDashboard },
			// Einstellungen → Verbindungen → Gesamtübersicht (docs/gesamtuebersicht.md)
			{
				route: '/dashboard',
				label: 'dashboard.nav',
				icon: LayoutPanelTop,
				shown: () => dashboardSwitch.on
			}
		]
	},
	{
		label: 'nav.group.media',
		entries: [
			{ route: '/library', label: 'nav.library', icon: Library },
			{ route: '/wishes', label: 'nav.wishes', icon: Sparkles },
			// Einstellungen → Wunsch-Portal → E-Books (docs/ebooks.md)
			{ route: '/ebooks', label: 'nav.ebooks', icon: BookOpen, shown: () => ebooksSwitch.on },
			{ route: '/lists', label: 'nav.lists', icon: ListChecks },
			{ route: '/calendar', label: 'nav.calendar', icon: CalendarDays }
		]
	},
	{
		label: 'nav.group.operation',
		entries: [
			{ route: '/activity', label: 'nav.activity', icon: Activity },
			{ route: '/reports', label: 'nav.reports', icon: MessageSquareWarning },
			{ route: '/stats', label: 'nav.stats', icon: ChartColumn },
			{ route: '/system', label: 'nav.system', icon: Server }
		]
	},
	{
		label: 'nav.group.management',
		entries: [
			{ route: '/users', label: 'nav.users', icon: Users },
			{ route: '/settings', label: 'nav.settings', icon: Settings }
		]
	}
];

/**
 * The entries of `groups` that the person may open (`allows`) and that are `shown` now; a group
 * left empty goes. The side navigation and the jump box both draw from this.
 */
export function visible(
	groups: readonly NavGroup[],
	allows: (route: AdminRoute) => boolean
): NavGroup[] {
	return groups
		.map((group) => ({
			...group,
			entries: group.entries.filter((entry) => allows(entry.route) && (entry.shown?.() ?? true))
		}))
		.filter((group) => group.entries.length > 0);
}

/** `data-tour` name of an entry: `nav.wishes` is `nav-wishes`. */
export function tourName(label: MessageKey): string {
	return label.replace('.', '-');
}

export { settingsTabs } from '#lib/settings/tabs.ts';

/** Pages below the library that have no entry of their own in the navigation. */
export const libraryTools = [
	{ route: '/library/full-check', label: 'fullCheck.title' },
	{ route: '/library/review', label: 'review.title' },
	{ route: '/library/swipe', label: 'swipe.title' },
	{ route: '/library/moves', label: 'moves.title' },
	{ route: '/library/duplicates', label: 'duplicates.title' },
	{ route: '/library/m4b', label: 'm4bLibrary.title' },
	{ route: '/library/quality', label: 'quality.title' },
	{ route: '/library/chapters', label: 'chapterMarks.title' },
	{ route: '/library/unmatched', label: 'unmatched.title' }
] as const satisfies readonly { route: string; label: MessageKey }[];
