import type { UserInfo } from '#lib/api/auth.ts';
import { getMe, updateMe } from '#lib/api/users.ts';
import { i18n, type Locale } from '#lib/i18n/index.svelte.ts';
import { readStored, writeStored } from '#lib/storage.ts';
import type { Palette } from '#lib/palettes.ts';
import { look, palette, theme, type Look, type Theme } from '#lib/theme.svelte.ts';
import { HINTS, hintKey, type Hint } from './hints.ts';

/*
 * What a person chose and saw, kept at the account so that it follows them (docs/einfuehrung.md):
 * the look, the colour theme, the language of the app, the look of the request app, and which
 * parts of the introduction they saw. The browser keeps a copy (`localStorage`) so that the page does not flash before the
 * account answers, and so that nothing is lost where the account cannot be reached; the account
 * has the last word.
 *
 * On every login the account is read once (`GET /users/me`):
 *   - what the account has is shown and kept in the browser;
 *   - what only this browser knows (an introduction seen before the account kept it, a look
 *     chosen on the login page) is handed to the account.
 * From then on every choice and every seen part goes to the account when it is made.
 */

type Who = UserInfo | null | undefined;

const known = $state<{ login: string | null; settled: boolean; seen: Hint[] }>({
	login: null,
	settled: false,
	seen: []
});

/** What the person chose here since they came: the account's answer does not overwrite it. */
let touched = { theme: false, palette: false, locale: false, look: false };
let loading: Promise<void> | null = null;

function send(changes: Parameters<typeof updateMe>[0]): void {
	// No account row (an API key, say) or no answer: the browser's copy is all there is.
	void updateMe(changes).catch(() => {});
}

theme.onChosen((value: Theme) => {
	touched.theme = true;
	if (known.login !== null) send({ theme: value });
});

palette.onChosen((value: Palette) => {
	touched.palette = true;
	if (known.login !== null) send({ palette: value });
});

look.onChosen((value: Look) => {
	touched.look = true;
	if (known.login !== null) send({ portal_view: value });
});

i18n.onChosen((value: Locale) => {
	touched.locale = true;
	if (known.login !== null) send({ locale: value });
});

async function sync(login: string): Promise<void> {
	let me;
	try {
		me = await getMe();
	} catch {
		return;
	}
	if (known.login !== login) return;

	const push: Parameters<typeof updateMe>[0] = {};

	const atAccount = new Set<string>(me.seen ?? []);
	const toSend: Hint[] = [];
	for (const hint of HINTS) {
		const here = readStored(hintKey(hint, login)) !== null;
		if (atAccount.has(hint) && !here) writeStored(hintKey(hint, login), 'seen');
		if (here && !atAccount.has(hint)) toSend.push(hint);
	}
	known.seen = HINTS.filter((hint) => atAccount.has(hint) || toSend.includes(hint));
	if (toSend.length > 0) push.seen = toSend;

	// A choice made here (also on the login page, before there was an account to tell) is the
	// latest word and goes to the account; else the account's choice is shown, and without one
	// the browser's goes to the account.
	if (touched.theme || !me.theme) {
		if (theme.chosen) push.theme = theme.chosen;
	} else theme.adopt(me.theme);
	if (touched.palette || !me.palette) {
		if (palette.chosen) push.palette = palette.chosen;
	} else palette.adopt(me.palette);
	if (touched.locale || !me.locale) {
		if (i18n.chosen) push.locale = i18n.chosen;
	} else i18n.adopt(me.locale);
	if (touched.look || !me.portal_view) {
		if (look.chosen) push.portal_view = look.chosen;
	} else look.adopt(me.portal_view);

	if (Object.keys(push).length > 0) send(push);
}

/**
 * Read the account of the person who is logged in, once per login (`null`: nobody is: what was
 * known goes). Settled when the account answered or could not be reached.
 */
export function loadAccount(user: Who): Promise<void> {
	const login = user?.name ?? null;
	if (login !== known.login) {
		// A choice made on the login page (nobody known yet) still counts once they are in.
		if (login === null || known.login !== null)
			touched = { theme: false, palette: false, locale: false, look: false };
		known.login = login;
		known.settled = false;
		known.seen = [];
		loading = null;
	}
	if (login === null) return Promise.resolve();
	loading ??= sync(login).finally(() => {
		if (known.login === login) known.settled = true;
	});
	return loading;
}

/** Whether the account of `user` was asked (or could not be): what it says is known. */
export function accountSettled(user: Who): boolean {
	return !!user && known.login === user.name && known.settled;
}

/** Resolves once the account of `user` was asked (or could not be). */
export function whenSettled(user: Who): Promise<void> {
	return user && known.login === user.name && loading ? loading : Promise.resolve();
}

/**
 * Whether `user` saw `hint`: at the account, or in this browser (which hands it on). Where
 * neither can remember (private mode, an API key), it is known from the page's own memory.
 */
export function hasSeen(hint: Hint, user: Who): boolean {
	if (!user) return false;
	if (known.login === user.name && known.seen.includes(hint)) return true;
	return readStored(hintKey(hint, user.name)) !== null;
}

/** `user` saw `hint`: remembered here and at the account, for good. */
export function markSeen(hint: Hint, user: Who): void {
	if (!user) return;
	writeStored(hintKey(hint, user.name), 'seen');
	if (known.login === user.name && !known.seen.includes(hint)) known.seen = [...known.seen, hint];
	send({ seen: [hint] });
}
