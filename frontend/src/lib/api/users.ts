import type { Permission } from './auth';
import type { Language } from './catalog';
import { apiRequest } from './client';
import type { Palette } from '../palettes';

/** Shapes follow backend/src/audioarr/api/v1/users.py. */

/** A fallback language as someone chose it: a language, or `none` for "never fall back". */
export type FallbackChoice = Language | 'none';

export interface Limits {
	/** `null`: no limit. */
	max_open_wishes: number | null;
	max_wishes_per_week: number | null;
}

export interface Usage {
	/** Open book wishes, every volume of a series wish counts. */
	open_wishes: number;
	/** Book wishes of the last 7 days, without rejected and withdrawn ones. */
	wishes_this_week: number;
}

/** How many more books the person can ask for now; each volume of a series counts. */
export interface Quota {
	/** The least room any limit leaves, never below 0. `null`: no limit. */
	remaining: number | null;
	/** `week`: the requests of the last 7 days, `open`: the open requests (also when both are equal). */
	limited_by: 'week' | 'open' | null;
	/** Only when the week leaves no room: when the next request leaves the 7 days. */
	next_free_at: string | null;
}

export interface PortalUser {
	id: number;
	login: string;
	email: string | null;
	/** `name` from Keycloak. */
	display_name?: string | null;
	picture_url?: string | null;
	/** Role at the last login. */
	role: 'admin' | 'user';
	/** Role of AudioARR at the last Keycloak login, `null` for other logins. */
	role_id?: string | null;
	/** Name of that role, `null` if it no longer exists. */
	role_name?: string | null;
	last_login_at: string | null;
	created_at: string;
	/** Own values; `null` means the default from the settings applies. */
	max_open_wishes: number | null;
	max_wishes_per_week: number | null;
	default_language: Language | null;
	/** Own fallback language for wishes; `null`: the general setting applies. */
	fallback_language?: FallbackChoice | null;
	skip_approval: boolean;
	/** Granted (`true`) or taken away (`false`) on top of the role (AP-180). */
	permission_overrides?: Partial<Record<Permission, boolean>>;
	/** What applies now. */
	permissions?: Permission[];
	/** What applies now. */
	limits: Limits;
	usage: Usage;
	/** Linked account in Audiobookshelf (AP-173), `null`: none. */
	abs_user_id?: string | null;
	abs_username?: string | null;
	/** The link (or no link) was set by hand and stays as it is. */
	abs_link_manual?: boolean;
	/** The person's user id in the chat of the agent (Hermes), `null`: not known there. */
	chat_name?: string | null;
	/** What the agent does for the person while it tells people apart (`hermes.people`). */
	hermes_access?: HermesAccess;
}

/** Nothing, what the person may do in the request app, or everything the agent can. */
export type HermesAccess = 'none' | 'request' | 'admin';

export type UserChanges = Partial<
	Pick<
		PortalUser,
		| 'max_open_wishes'
		| 'max_wishes_per_week'
		| 'default_language'
		| 'fallback_language'
		| 'skip_approval'
		| 'permission_overrides'
		| 'chat_name'
		| 'hermes_access'
	>
>;

export interface Me {
	login: string;
	role: 'admin' | 'user';
	role_id?: string | null;
	role_name?: string | null;
	permissions?: Permission[];
	display_name?: string | null;
	picture_url?: string | null;
	email?: string | null;
	/** Preselected in the search. */
	default_language: Language;
	/** The own language, `null`: the general default. */
	own_language?: Language | null;
	/** What own wishes for a book in `default_language` fall back to, `null`: nothing. */
	fallback_language?: Language | null;
	/** The own choice, `null`: the general setting applies. */
	own_fallback_language?: FallbackChoice | null;
	/** New wishes wait for an admin. */
	requires_approval: boolean;
	limits: Limits;
	usage: Usage;
	/** What the limits leave now. */
	quota?: Quota;
	/** Linked account in Audiobookshelf (AP-173). */
	abs_username?: string | null;
	/** The look the person chose, kept at the account; `null`: never chose. */
	theme?: 'system' | 'light' | 'dark' | null;
	/** The colour theme the person chose (`lib/palettes.ts`); `null`: never chose (Graphit). */
	palette?: Palette | null;
	/** The language of the app the person chose, `null`: never chose. */
	locale?: 'de' | 'en' | null;
	/** The look of the request app the person chose, `null`: never chose (the classic one). */
	portal_view?: 'classic' | 'shelf' | null;
	/** The parts of the introduction the person saw (`lib/account/hints.ts`). */
	seen?: string[];
}

/** An account in Audiobookshelf (AP-173). */
export interface AbsAccount {
	id: string;
	username: string;
	email: string | null;
	type: 'root' | 'admin' | 'user' | 'guest' | string;
	is_active: boolean;
	/** Audiobookshelf knows the account from a Keycloak login. */
	has_openid_link: boolean;
	/** Who in AudioARR it is linked with. */
	linked_login: string | null;
}

export interface AbsLinkRun {
	/** Logins that got an account now. */
	linked: string[];
	/** Logins whose account is gone. */
	unlinked: string[];
	accounts: number;
}

/** By hand: an account or none (`null`); `automatic`: the rules decide again. */
export type AbsLinkChange = { abs_user_id: string | null } | { automatic: true };

export function listUsers(): Promise<PortalUser[]> {
	return apiRequest<PortalUser[]>('/users');
}

export function updateUser(id: number, changes: UserChanges): Promise<PortalUser> {
	return apiRequest<PortalUser>(`/users/${id}`, { method: 'PATCH', json: changes });
}

export function getMe(): Promise<Me> {
	return apiRequest<Me>('/users/me');
}

/**
 * Own languages; only what is sent changes, `null` hands it back to the general setting. A new
 * preferred language that was the own fallback swaps the two (the answer says what applies).
 */
export function updateMe(changes: {
	default_language?: Language | null;
	fallback_language?: FallbackChoice | null;
	/** The look, the colour theme and the language of the app; `null` forgets the choice. */
	theme?: 'system' | 'light' | 'dark' | null;
	palette?: Palette | null;
	locale?: 'de' | 'en' | null;
	portal_view?: 'classic' | 'shelf' | null;
	/** Parts of the introduction seen: added to those known, nothing is taken away. */
	seen?: string[];
}): Promise<Me> {
	return apiRequest<Me>('/users/me', { method: 'PATCH', json: changes });
}

/** 409: Audiobookshelf is not set up, 502: it did not answer. */
export function listAbsAccounts(): Promise<AbsAccount[]> {
	return apiRequest<AbsAccount[]>('/users/abs-accounts');
}

export function linkAbsAccounts(): Promise<AbsLinkRun> {
	return apiRequest<AbsLinkRun>('/users/abs-link', { method: 'POST' });
}

export function setAbsLink(id: number, change: AbsLinkChange): Promise<PortalUser> {
	return apiRequest<PortalUser>(`/users/${id}/abs-link`, { method: 'PUT', json: change });
}
