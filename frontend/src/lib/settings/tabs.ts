import type { MessageKey } from '#lib/i18n/translate.ts';

/**
 * One entry per settings page. Other areas add their page here (for example the sign-in). The
 * list lives apart from the navigation (`lib/admin/pages.ts` re-exports it) so the search of the
 * settings can read it at build time without the icons and the state of the navigation.
 */
export const settingsTabs = [
	{ route: '/settings/connections', label: 'settings.tab.connections' },
	{ route: '/settings/library', label: 'settings.tab.library' },
	{ route: '/settings/profiles', label: 'settings.tab.profiles' },
	{ route: '/settings/search', label: 'settings.tab.search' },
	{ route: '/settings/myanonamouse', label: 'settings.tab.mam' },
	{ route: '/settings/metadata', label: 'settings.tab.metadata' },
	{ route: '/settings/ai', label: 'settings.tab.ai' },
	{ route: '/settings/security', label: 'settings.tab.security' },
	{ route: '/settings/roles', label: 'settings.tab.roles' },
	{ route: '/settings/portal', label: 'settings.tab.portal' },
	{ route: '/settings/notifications', label: 'settings.tab.notifications' },
	{ route: '/settings/hermes', label: 'settings.tab.hermes' }
] as const satisfies readonly { route: string; label: MessageKey }[];

export type SettingsTabRoute = (typeof settingsTabs)[number]['route'];
