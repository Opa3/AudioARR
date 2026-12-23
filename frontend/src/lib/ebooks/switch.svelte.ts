import type { UserInfo } from '#lib/api/auth.ts';
import { ebookConfig } from '#lib/api/ebooks.ts';

/*
 * Whether e-books are switched on (Einstellungen → Wunsch-Portal): the side navigation shows the
 * page of their requests only then (`shown` in ../admin/pages.ts). Read once per login; the
 * form of the switch tells when it was saved.
 */

type Who = UserInfo | null | undefined;

const known = $state<{ login: string | null; on: boolean }>({ login: null, on: false });
let loading: Promise<void> | null = null;

export const ebooksSwitch = {
	get on(): boolean {
		return known.on;
	}
};

async function read(login: string): Promise<void> {
	try {
		const config = await ebookConfig();
		if (known.login === login) known.on = config.enabled === true;
	} catch {
		// Without an answer the entry stays out; the page opens by its address all the same.
		if (known.login === login) loading = null;
	}
}

/** Read the switch for whoever is logged in, once per login (`null`: nobody who may). */
export function loadEbooksSwitch(user: Who): Promise<void> {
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

export function setEbooksSwitch(on: boolean): void {
	known.on = on;
}
