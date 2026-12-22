import { getMe, type Me } from '#lib/api/users.ts';

/*
 * The logged-in person as the request app needs them beyond the login: whether their requests
 * wait for an admin (`requires_approval`, step 2 of a book's journey) and how many more they can
 * request (`quota`, said under "Anfragen" once a limit is reached). Loaded once per login by the
 * app frame, asked again after every request, undo, withdrawal and restore. The profile keeps its
 * own `getMe()`: it changes the languages.
 */
export const me = $state<{ current: Me | null }>({ current: null });

/** The login `me.current` belongs to, or is being loaded for. */
let login: string | null = null;
let loading: Promise<void> | null = null;

/**
 * `Me` of `who`, once: a second call for the same login asks nothing, unless the first one
 * failed. Another login (or none) forgets what was known.
 */
export function loadMe(who: string | null): Promise<void> {
	if (who !== login) {
		login = who;
		me.current = null;
		loading = null;
	}
	if (who === null || me.current !== null) return Promise.resolve();
	loading ??= refreshMe().finally(() => {
		loading = null;
	});
	return loading;
}

/** Ask again, after something that changes the quota. What was known stays when it fails. */
export async function refreshMe(): Promise<void> {
	const wanted = login;
	if (wanted === null) return;
	try {
		const found = await getMe();
		if (login === wanted) me.current = found;
	} catch {
		// The next request, undo or withdrawal asks again.
	}
}
