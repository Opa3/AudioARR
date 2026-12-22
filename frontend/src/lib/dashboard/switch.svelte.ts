import type { UserInfo } from '#lib/api/auth.ts';
import { getSection } from '#lib/api/settings.ts';

/*
 * Whether the page "Gesamtübersicht" is switched on (Einstellungen → Verbindungen): the side
 * navigation shows its entry only then (`shown` in ../admin/pages.ts). The setting is read once
 * per login; the form of the switch tells when it was saved, so the entry comes and goes
 * without loading the page again. Only admins can read the settings, and the page is theirs.
 */

type Who = UserInfo | null | undefined;

const known = $state<{ login: string | null; on: boolean }>({ login: null, on: false });
let loading: Promise<void> | null = null;

/** Whether the page is switched on, as far as it is known. */
export const dashboardSwitch = {
	get on(): boolean {
		return known.on;
	}
};

async function read(login: string): Promise<void> {
	try {
		const section = await getSection('dashboard');
		if (known.login === login) known.on = section.enabled === true;
	} catch {
		// Without an answer the entry stays out; the page opens by its address all the same.
		if (known.login === login) loading = null;
	}
}

/** Read the switch for the admin logged in, once per login (`null`: nobody, or nobody who may). */
export function loadDashboardSwitch(user: Who): Promise<void> {
	const login = user?.name ?? null;
	if (login !== known.login) {
		known.login = login;
		known.on = false;
		loading = null;
	}
	if (login === null) return Promise.resolve();
	loading ??= read(login);
	return loading;
}

/** The switch was saved: the entry follows at once. */
export function setDashboardSwitch(on: boolean): void {
	known.on = on;
}
