/**
 * The guided tour through the admin area (docs/einfuehrung.md). A step names its page and the
 * part of it to point at; `Tour.svelte` goes there, highlights the part and shows the text next
 * to it. The request app has no tour: two cards and three tips took its place (`Intro.svelte`,
 * `Tip.svelte`).
 *
 * A part is marked in the page with `data-tour="name"`. Several elements may carry the same
 * name (the navigation exists twice, for wide and for narrow screens): the first visible one
 * counts. A step whose part is not on the page still shows, in the middle of the screen.
 *
 * It begins with setting things up: a step with a `form` shows choices in its card (language of
 * the app and look) that apply at once.
 */
import { hintKey } from '#lib/account/hints.ts';
import { adminAreaAllows, homeFor, isAdmin, type UserInfo } from '#lib/api/auth.ts';
import type { MessageKey } from '#lib/i18n/translate.ts';

export type TourName = 'admin';

export type TourRoute =
	'/' | '/activity' | '/library' | '/settings/connections' | '/system' | '/users' | '/wishes';

type Who = UserInfo | null | undefined;

/** Choices shown in the card of a step: `look` is the language of the app and light or dark
 * (`SetupLook.svelte`). */
export type TourForm = 'look';

export interface TourStep {
	id: string;
	/** The page of the step; the tour goes there. Without one it stays where it is. */
	route?: TourRoute;
	/** `data-tour` names in order of preference. None: the card shows in the middle. */
	targets?: readonly string[];
	/** Choices to make in the card, below the text. */
	form?: TourForm;
	title: MessageKey;
	text: MessageKey;
	/** Left out for people this does not apply to. */
	when?: (user: Who) => boolean;
}

const allowed =
	(route: TourRoute) =>
	(user: Who): boolean =>
		adminAreaAllows(user, route);

/** Through the admin area. Roles without admin rights get the steps of their pages only. */
const adminSteps: readonly TourStep[] = [
	{
		id: 'welcome',
		form: 'look',
		title: 'tour.admin.welcome.title',
		text: 'tour.admin.welcome.text'
	},
	{
		id: 'overview',
		route: '/',
		targets: ['overview-waiting', 'nav-overview'],
		title: 'tour.admin.overview.title',
		text: 'tour.admin.overview.text',
		when: isAdmin
	},
	{
		id: 'settings',
		route: '/settings/connections',
		targets: ['settings-tabs', 'nav-settings'],
		title: 'tour.admin.settings.title',
		text: 'tour.admin.settings.text',
		when: isAdmin
	},
	{
		id: 'library',
		route: '/library',
		targets: ['library-views', 'nav-library'],
		title: 'tour.admin.library.title',
		text: 'tour.admin.library.text',
		when: isAdmin
	},
	{
		id: 'review',
		route: '/library',
		targets: ['library-tools', 'library-inventory'],
		title: 'tour.admin.review.title',
		text: 'tour.admin.review.text',
		when: isAdmin
	},
	{
		id: 'wishes',
		route: '/wishes',
		targets: ['wishes-search', 'nav-wishes'],
		title: 'tour.admin.wishes.title',
		text: 'tour.admin.wishes.text',
		when: isAdmin
	},
	{
		// Approvers do not search here first: what waits for them is the point of the page.
		id: 'wishes-approve',
		route: '/wishes',
		targets: ['nav-wishes'],
		title: 'tour.admin.wishes.title',
		text: 'tour.admin.wishes.textApprove',
		when: (user) => !isAdmin(user) && allowed('/wishes')(user)
	},
	{
		id: 'activity',
		route: '/activity',
		targets: ['nav-activity'],
		title: 'tour.admin.activity.title',
		text: 'tour.admin.activity.text',
		when: isAdmin
	},
	{
		id: 'users',
		route: '/users',
		targets: ['nav-users'],
		title: 'tour.admin.users.title',
		text: 'tour.admin.users.text',
		when: allowed('/users')
	},
	{
		id: 'system',
		route: '/system',
		targets: ['nav-system'],
		title: 'tour.admin.system.title',
		text: 'tour.admin.system.text',
		when: isAdmin
	},
	{
		id: 'more',
		targets: ['nav'],
		title: 'tour.admin.more.title',
		text: 'tour.admin.more.text',
		when: isAdmin
	},
	{
		id: 'request-app',
		targets: ['nav-request-app'],
		title: 'tour.admin.requestApp.title',
		text: 'tour.admin.requestApp.text'
	},
	{
		id: 'done',
		targets: ['tour-restart'],
		title: 'tour.admin.done.title',
		text: 'tour.admin.done.text'
	}
];

const tours: Record<TourName, readonly TourStep[]> = { admin: adminSteps };

/** The steps of a tour for this person, in order. */
export function stepsFor(name: TourName, user: Who): TourStep[] {
	return tours[name].filter((step) => step.when?.(user) ?? true);
}

/**
 * The page on which the tour offers itself the first time: where the login leads to. On any
 * other page (a link from a message, say) it would get in the way of what the person came for.
 */
export function startPage(user: Who): '/' | '/users' | '/wishes' {
	return homeFor(user) as '/' | '/users' | '/wishes';
}

/** Same page, with or without a slash at the end. */
export function samePage(pathname: string, route: string): boolean {
	const trim = (value: string): string => (value.length > 1 ? value.replace(/\/+$/, '') : value);
	return trim(pathname) === trim(route);
}

/**
 * Where this browser remembers "seen": per login (the account keeps it too, `lib/account`).
 * `app` is the introduction of the request app (`intro.svelte.ts`), which took the place of its
 * tour and keeps its key: who saw that tour does not get the introduction by itself.
 */
export function seenKey(name: TourName | 'app', user: Who): string {
	return hintKey(name === 'app' ? 'intro' : 'tour_admin', user?.name ?? '');
}
