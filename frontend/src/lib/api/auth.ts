import { apiRequest } from './client';

export type AuthMethod = 'local' | 'oidc' | 'api_key' | 'audiobookshelf' | 'proxy';

/** `admin`: every permission. `user`: what `permissions` lists. See docs/portal.md. */
export type Role = 'admin' | 'user';

/** Which web interface someone uses: today's admin UI or the request app under /app. */
export type Area = 'admin' | 'app';

/** Single permissions like in Seerr (AP-180), see backend/src/audioarr/core/permissions.py. */
export type Permission =
	| 'request'
	| 'request_series'
	| 'auto_approve'
	| 'request_advanced'
	| 'view_requests'
	| 'manage_requests'
	| 'report_issues'
	| 'manage_issues'
	| 'manage_users'
	| 'admin';

export const PERMISSIONS: readonly Permission[] = [
	'request',
	'request_series',
	'auto_approve',
	'request_advanced',
	'view_requests',
	'manage_requests',
	'report_issues',
	'manage_issues',
	'manage_users',
	'admin'
];

export interface UserInfo {
	name: string;
	method: AuthMethod;
	role: Role;
	area: Area;
	/** Role of AudioARR for Keycloak logins, `null` for other logins (admins). */
	role_id?: string | null;
	/** `['admin']` for admins. Missing from servers before AP-180. */
	permissions?: Permission[];
}

export interface AuthStatus {
	authenticated: boolean;
	user: UserInfo | null;
	setup_required: boolean;
	oidc: { enabled: boolean; provider_name: string; auto_redirect: boolean };
	/** Audiobookshelf accounts can log in with the form. */
	audiobookshelf: boolean;
	/** Own address of the request app, empty: only under /app. */
	app_url: string;
	/** Address of AudioARR (Keycloak settings), for the way back to the admin area. */
	admin_url: string;
}

export interface OidcSettings {
	enabled: boolean;
	issuer_url: string;
	client_id: string;
	client_secret_set: boolean;
	provider_name: string;
	allowed_groups: string[];
	/** Members are admins, other allowed accounts use the request portal. Empty: all admins. */
	admin_groups: string[];
	username_claim: string;
	public_url: string;
	auto_redirect: boolean;
	/** Logging out of AudioARR also logs out of Keycloak. */
	logout_at_provider: boolean;
	redirect_uri: string;
	/** With an own address of the request app: enter this redirect URI in Keycloak too. */
	app_redirect_uri: string | null;
}

/** Only the fields that are sent change. `client_secret: ''` removes the secret. */
export type OidcUpdate = Partial<
	Omit<OidcSettings, 'client_secret_set' | 'redirect_uri' | 'app_redirect_uri'>
> & {
	client_secret?: string;
};

export type AbsAccountType = 'root' | 'admin' | 'user' | 'guest';

export const absAccountTypes: readonly AbsAccountType[] = ['root', 'admin', 'user', 'guest'];

export interface AbsLoginSettings {
	enabled: boolean;
	/** Accounts of these types are admins. A type in both lists is admin. */
	admin_types: AbsAccountType[];
	/** No longer used: users of the request app log in via Keycloak only. */
	user_types: AbsAccountType[];
	/** Address from the Audiobookshelf connection. Empty: the login cannot work yet. */
	server_url: string;
}

export type AbsLoginUpdate = Partial<Omit<AbsLoginSettings, 'server_url'>>;

/**
 * What an account type may do: the form shows one choice per type. Only admin or nothing,
 * because users of the request app log in via Keycloak (docs/anmeldung.md).
 */
export type AbsAccess = 'admin' | 'none';

export function absAccess(settings: AbsLoginSettings): Record<AbsAccountType, AbsAccess> {
	const access = {} as Record<AbsAccountType, AbsAccess>;
	for (const type of absAccountTypes) {
		access[type] = settings.admin_types.includes(type) ? 'admin' : 'none';
	}
	return access;
}

export function absTypes(
	access: Record<AbsAccountType, AbsAccess>
): Pick<AbsLoginSettings, 'admin_types' | 'user_types'> {
	return {
		admin_types: absAccountTypes.filter((type) => access[type] === 'admin'),
		user_types: []
	};
}

/** Login via the header of a reverse proxy (Authelia, Authentik). */
export interface ProxyAuthSettings {
	enabled: boolean;
	/** Addresses or networks (CIDR). Only requests straight from there may send the header. */
	trusted_proxies: string[];
	user_header: string;
	groups_header: string;
	email_header: string;
	allowed_groups: string[];
	admin_groups: string[];
	/** Where this request came from, as AudioARR sees it: the proxy, if it went through one. */
	request_peer: string | null;
}

export type ProxyAuthUpdate = Partial<Omit<ProxyAuthSettings, 'request_peer'>>;

export interface AuthSettings {
	admin_username: string;
	api_key_set: boolean;
	oidc: OidcSettings;
	audiobookshelf: AbsLoginSettings;
	proxy: ProxyAuthSettings;
}

export interface ConnectionTestResult {
	ok: boolean;
	message: string;
}

const PATH = '/auth';

export function getAuthStatus(fetchImpl?: typeof fetch): Promise<AuthStatus> {
	return apiRequest<AuthStatus>(`${PATH}/status`, { fetch: fetchImpl });
}

export function login(username: string, password: string): Promise<AuthStatus> {
	return apiRequest<AuthStatus>(`${PATH}/login`, {
		method: 'POST',
		json: { username, password },
		handleUnauthorized: false
	});
}

export function setup(setupCode: string, username: string, password: string): Promise<AuthStatus> {
	return apiRequest<AuthStatus>(`${PATH}/setup`, {
		method: 'POST',
		json: { setup_code: setupCode, username, password },
		handleUnauthorized: false
	});
}

export interface LogoutResult {
	/** Go here to log out of Keycloak too (setting "logout_at_provider"). */
	provider_logout_url: string | null;
}

/**
 * Ends the session. `returnTo` is the login page Keycloak sends the browser back to after its
 * own logout. Resolves to the address of that logout, if there is one.
 */
export async function logout(returnTo: '/login' | '/app/login' = '/login'): Promise<string | null> {
	const result = await apiRequest<LogoutResult | undefined>(`${PATH}/logout`, {
		method: 'POST',
		json: { return_to: returnTo },
		handleUnauthorized: false
	});
	return result?.provider_logout_url ?? null;
}

/** Full page navigation to Keycloak (not a fetch): the browser has to follow the redirects. */
export function oidcLoginUrl(next: string): string {
	return `/api/v1${PATH}/oidc/login?next=${encodeURIComponent(next)}`;
}

export function changePassword(currentPassword: string | null, newPassword: string): Promise<void> {
	return apiRequest<void>(`${PATH}/password`, {
		method: 'POST',
		json: { current_password: currentPassword, new_password: newPassword },
		handleUnauthorized: false
	});
}

export function revokeSessions(): Promise<void> {
	return apiRequest<void>(`${PATH}/sessions/revoke`, { method: 'POST' });
}

export async function createApiKey(): Promise<string> {
	const result = await apiRequest<{ api_key: string }>(`${PATH}/api-key`, { method: 'POST' });
	return result.api_key;
}

export function deleteApiKey(): Promise<void> {
	return apiRequest<void>(`${PATH}/api-key`, { method: 'DELETE' });
}

export function getAuthSettings(): Promise<AuthSettings> {
	return apiRequest<AuthSettings>(`${PATH}/settings`);
}

export function updateOidc(changes: OidcUpdate): Promise<OidcSettings> {
	return apiRequest<OidcSettings>(`${PATH}/oidc`, { method: 'PATCH', json: changes });
}

export function updateAbsLogin(changes: AbsLoginUpdate): Promise<AbsLoginSettings> {
	return apiRequest<AbsLoginSettings>(`${PATH}/audiobookshelf`, { method: 'PATCH', json: changes });
}

export function updateProxyAuth(changes: ProxyAuthUpdate): Promise<ProxyAuthSettings> {
	return apiRequest<ProxyAuthSettings>(`${PATH}/proxy`, { method: 'PATCH', json: changes });
}

/** Comma separated input to a list, without empty entries. */
export function commaList(value: string): string[] {
	return value
		.split(',')
		.map((entry) => entry.trim())
		.filter(Boolean);
}

export function testOidc(): Promise<ConnectionTestResult> {
	return apiRequest<ConnectionTestResult>(`${PATH}/oidc/test`, { method: 'POST' });
}

/** Admin unless the backend says otherwise (also while the status could not be loaded). */
export function isAdmin(user: UserInfo | null | undefined): boolean {
	return user?.role !== 'user';
}

/** Admins can everything. Without a list (older server) users have the basic permissions. */
export function can(user: UserInfo | null | undefined, permission: Permission): boolean {
	if (isAdmin(user)) return true;
	const held = user?.permissions ?? ['request', 'request_series', 'report_issues'];
	return held.includes('admin') || held.includes(permission);
}

function under(pathname: string, prefix: string): boolean {
	return pathname === prefix || pathname.startsWith(`${prefix}/`);
}

/**
 * Pages of the admin area someone without admin rights may open (AP-180): the wishes with
 * `view_requests` or `manage_requests`, the user list with `manage_users`.
 */
export function adminAreaAllows(user: UserInfo | null | undefined, pathname: string): boolean {
	if (isAdmin(user)) return true;
	if (under(pathname, '/wishes') || under(pathname, '/ebooks')) {
		return can(user, 'view_requests') || can(user, 'manage_requests');
	}
	if (under(pathname, '/reports')) return can(user, 'manage_issues');
	if (under(pathname, '/users')) return can(user, 'manage_users');
	return false;
}

export const APP_HOME = '/app';
export const APP_LOGIN = '/app/login';

/** Uses the admin area, unless the backend says otherwise (also while unknown). */
export function usesAdminArea(user: UserInfo | null | undefined): boolean {
	return user?.area !== 'app';
}

/** Pages of the request app (AP-183). Everyone logged in may open them. */
export function appAllows(pathname: string): boolean {
	return pathname === APP_HOME || pathname.startsWith(`${APP_HOME}/`);
}

/** @deprecated The portal pages moved into the request app: use `appAllows`. */
export const portalAllows = appAllows;

/** Where someone lands after the login, without a page of their own to go to. */
export function homeFor(user: UserInfo | null | undefined): string {
	if (!usesAdminArea(user)) return APP_HOME;
	if (isAdmin(user)) return '/';
	return adminAreaAllows(user, '/wishes') ? '/wishes' : '/users';
}

/** The page of the request app for a page of the admin area a user of the app opened. */
export function appPathFor(pathname: string): string {
	// Links in older messages: one request or report keeps its page.
	const one = /^\/(wishes|reports)\/(\d+)\/?$/.exec(pathname);
	if (one) return `${APP_HOME}/${one[1] === 'wishes' ? 'requests' : 'reports'}/${one[2]}`;
	if (pathname === '/wishes' || pathname.startsWith('/wishes/')) return `${APP_HOME}/mine`;
	if (pathname === '/reports' || pathname.startsWith('/reports/')) return `${APP_HOME}/reports`;
	return APP_HOME;
}

/** Paths on this site only, never an external address (open redirect). */
export function safeNext(value: string | null | undefined): string {
	if (!value || !value.startsWith('/') || value.startsWith('//') || value.startsWith('/\\')) {
		return '/';
	}
	if (value.startsWith('/api/') || value.startsWith('/login') || value.startsWith(APP_LOGIN)) {
		return '/';
	}
	return value;
}

/**
 * The browser is on the request app's own address (`portal.app_url`). Links to the admin area
 * then have to go to the address of AudioARR instead.
 */
export function onAppHost(status: AuthStatus | null | undefined, origin: string): boolean {
	if (!status?.app_url) return false;
	try {
		return new URL(status.app_url).origin === origin;
	} catch {
		return false;
	}
}

/** Link from the request app to the admin area, `null` if the address is not known. */
export function adminAreaUrl(status: AuthStatus | null | undefined, origin: string): string | null {
	if (!onAppHost(status, origin)) return '/';
	return status?.admin_url ? `${status.admin_url}/` : null;
}

/** Link from the admin area to the request app: its own address, if it has one. */
export function appUrl(status: AuthStatus | null | undefined): string {
	return status?.app_url ? `${status.app_url}${APP_HOME}` : APP_HOME;
}
