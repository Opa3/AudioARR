import { redirect } from '@sveltejs/kit';
import { resolve } from '$app/paths';
import {
	adminAreaAllows,
	appAllows,
	appPathFor,
	getAuthStatus,
	homeFor,
	safeNext,
	usesAdminArea,
	type AuthStatus
} from '#lib/api/auth.ts';
import type { LayoutLoad } from './$types';

// Single-page app: everything is rendered in the browser, the backend only serves static files.
export const ssr = false;
export const prerender = false;

export const load: LayoutLoad = async ({ url, fetch }) => {
	let auth: AuthStatus | null = null;
	try {
		auth = await getAuthStatus(fetch);
	} catch {
		// Server not reachable: the pages show that themselves.
	}

	// Two interfaces in one web UI (docs/portal.md): the admin area and the request app under
	// /app, each with its own login page.
	const adminLogin = resolve('/login');
	const appLogin = resolve('/app/login');
	const path = url.pathname;
	const onLoginPage = path === adminLogin || path === appLogin;
	if (auth && !auth.authenticated && !onLoginPage) {
		const login = appAllows(path) ? appLogin : adminLogin;
		redirect(307, `${login}?next=${encodeURIComponent(path + url.search)}`);
	}
	if (auth?.authenticated && onLoginPage) {
		const asked = url.searchParams.get('next');
		const next = asked ? safeNext(asked) : path === appLogin ? resolve('/app') : homeFor(auth.user);
		const allowed =
			appAllows(next) || (usesAdminArea(auth.user) && adminAreaAllows(auth.user, next));
		redirect(307, allowed ? next : homeFor(auth.user));
	}
	// Users of the request app have that only: discover, search, request, their own requests.
	if (auth?.authenticated && !usesAdminArea(auth.user) && !appAllows(path)) {
		redirect(307, appPathFor(path));
	}
	// Approvers and other roles without admin rights see only their part of the admin area.
	if (auth?.authenticated && usesAdminArea(auth.user) && !appAllows(path)) {
		if (!onLoginPage && !adminAreaAllows(auth.user, path)) redirect(307, homeFor(auth.user));
	}
	return { auth };
};
