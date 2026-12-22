import type { UserInfo } from '#lib/api/auth.ts';
import { getUpdate, type UpdateInfo } from '#lib/api/system.ts';

/*
 * Whether a newer release than the running one exists (docs/updates.md), shared by the top bar
 * and the system page. Read once per login for an admin; the server keeps the answer for hours,
 * so asking again is cheap. Only admins can read it, and the hint is theirs.
 */

type Who = UserInfo | null | undefined;

const known = $state<{
	login: string | null;
	info: UpdateInfo | null;
	/** The answer could not be asked for, so nothing is known. */
	failed: boolean;
	checking: boolean;
}>({ login: null, info: null, failed: false, checking: false });
let loading: Promise<void> | null = null;

export const updateHint = {
	get info(): UpdateInfo | null {
		return known.info;
	},
	get failed(): boolean {
		return known.failed;
	},
	get checking(): boolean {
		return known.checking;
	}
};

/** Ask the server. `refresh`: ask GitHub now instead of using the answer it kept. */
export async function checkUpdates(refresh = false): Promise<void> {
	const login = known.login;
	known.checking = true;
	try {
		const info = await getUpdate(refresh);
		if (known.login === login) {
			known.info = info;
			known.failed = false;
		}
	} catch {
		if (known.login === login) known.failed = true;
	} finally {
		known.checking = false;
	}
}

/** Read the hint for the admin logged in, once per login (`null`: nobody, or nobody who may). */
export function loadUpdateHint(user: Who): Promise<void> {
	const login = user?.name ?? null;
	if (login !== known.login) {
		known.login = login;
		known.info = null;
		known.failed = false;
		loading = null;
	}
	if (login === null) return Promise.resolve();
	loading ??= checkUpdates();
	return loading;
}
