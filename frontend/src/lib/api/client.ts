/** Minimal client for the AudioARR REST API. All requests go to the same origin. */

export const API_BASE = '/api/v1';

/** Readable copy of the session's CSRF token, set by the backend at login. */
export const CSRF_COOKIE = 'audioarr_csrf';
export const CSRF_HEADER = 'X-CSRF-Token';

const UNSAFE_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);

export class ApiError extends Error {
	constructor(
		/** HTTP status, or `null` if the server could not be reached at all. */
		readonly status: number | null,
		readonly detail?: unknown
	) {
		super(status === null ? 'network error' : `HTTP ${status}`);
		this.name = 'ApiError';
	}

	/** Machine-readable reason sent by the backend as `{"detail": {"code": ...}}`, if any. */
	get code(): string | undefined {
		const inner = (this.detail as { detail?: unknown } | undefined)?.detail;
		if (inner && typeof inner === 'object' && 'code' in inner) {
			const code = (inner as { code: unknown }).code;
			return typeof code === 'string' ? code : undefined;
		}
		return undefined;
	}
}

type Fetch = typeof fetch;

export interface ApiRequestInit extends RequestInit {
	fetch?: Fetch;
	/** Sent as JSON body with the matching content type. */
	json?: unknown;
	/**
	 * `false` for requests whose 401 means "wrong password" rather than "logged out", so the
	 * app does not jump to the login page.
	 */
	handleUnauthorized?: boolean;
}

let unauthorizedHandler: (() => void) | null = null;

/** Called on every 401: the session has ended. The layout sends the user to the login page. */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
	unauthorizedHandler = handler;
}

export function readCookie(name: string, cookies?: string): string | null {
	const source = cookies ?? (typeof document === 'undefined' ? '' : document.cookie);
	for (const part of source.split(';')) {
		const [key, ...value] = part.trim().split('=');
		if (key === name) return decodeURIComponent(value.join('='));
	}
	return null;
}

export async function apiRequest<T>(path: string, init: ApiRequestInit = {}): Promise<T> {
	const { fetch: fetchImpl = fetch, json, handleUnauthorized = true, ...requestInit } = init;
	const method = (requestInit.method ?? 'GET').toUpperCase();

	const headers: Record<string, string> = { Accept: 'application/json' };
	if (json !== undefined) headers['Content-Type'] = 'application/json';
	if (UNSAFE_METHODS.has(method)) {
		const csrf = readCookie(CSRF_COOKIE);
		if (csrf) headers[CSRF_HEADER] = csrf;
	}

	let response: Response;
	try {
		response = await fetchImpl(`${API_BASE}${path}`, {
			...requestInit,
			method,
			body: json !== undefined ? JSON.stringify(json) : requestInit.body,
			headers: { ...headers, ...requestInit.headers }
		});
	} catch {
		throw new ApiError(null);
	}

	if (!response.ok) {
		const detail = await response.json().catch(() => undefined);
		if (response.status === 401 && handleUnauthorized) unauthorizedHandler?.();
		throw new ApiError(response.status, detail);
	}
	if (response.status === 204) return undefined as T;
	return (await response.json()) as T;
}
