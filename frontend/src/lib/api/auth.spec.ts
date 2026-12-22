import { describe, expect, it } from 'vitest';
import {
	absAccess,
	absTypes,
	adminAreaAllows,
	adminAreaUrl,
	appAllows,
	appPathFor,
	appUrl,
	can,
	commaList,
	homeFor,
	isAdmin,
	oidcLoginUrl,
	safeNext,
	usesAdminArea,
	type AuthStatus,
	type UserInfo
} from './auth';

describe('safeNext', () => {
	it('keeps paths on this site', () => {
		expect(safeNext('/wishes?tab=open')).toBe('/wishes?tab=open');
	});

	it.each([
		null,
		'',
		'https://evil.test',
		'//evil.test',
		'/\\evil.test',
		'/api/v1/x',
		'/login',
		'/app/login?next=/app'
	])('falls back to the start page for %s', (value) => {
		expect(safeNext(value)).toBe('/');
	});
});

describe('oidcLoginUrl', () => {
	it('carries the page to return to', () => {
		expect(oidcLoginUrl('/wishes?a=1')).toBe('/api/v1/auth/oidc/login?next=%2Fwishes%3Fa%3D1');
	});
});

const anna: UserInfo = { name: 'anna', method: 'oidc', role: 'user', area: 'app' };
const alex: UserInfo = { name: 'alex', method: 'oidc', role: 'admin', area: 'admin' };

describe('roles and the two interfaces', () => {
	it('treats only the role user as portal user', () => {
		expect(isAdmin(anna)).toBe(false);
		expect(isAdmin(alex)).toBe(true);
		expect(isAdmin(null)).toBe(true);
	});

	it('sends users of the request app there', () => {
		expect(usesAdminArea(anna)).toBe(false);
		expect(usesAdminArea(alex)).toBe(true);
		expect(usesAdminArea(null)).toBe(true);
		expect(homeFor(anna)).toBe('/app');
		expect(homeFor(alex)).toBe('/');
	});

	it('lets users of the request app open its pages only', () => {
		expect(appAllows('/app')).toBe(true);
		expect(appAllows('/app/requests')).toBe(true);
		expect(appAllows('/app/mine')).toBe(true);
		expect(appAllows('/app/books/B0BOOK0001')).toBe(true);
		expect(appAllows('/apple')).toBe(false);
		expect(appAllows('/')).toBe(false);
		expect(appAllows('/wishes')).toBe(false);
		expect(appAllows('/settings/security')).toBe(false);
	});

	it('maps the old portal pages into the request app', () => {
		// The own requests are in "Meine Hörbücher"; one request keeps its page.
		expect(appPathFor('/wishes')).toBe('/app/mine');
		expect(appPathFor('/wishes/12')).toBe('/app/requests/12');
		expect(appPathFor('/wishes/12/')).toBe('/app/requests/12');
		expect(appPathFor('/wishes/new')).toBe('/app/mine');
		expect(appPathFor('/reports')).toBe('/app/reports');
		expect(appPathFor('/reports/7')).toBe('/app/reports/7');
		expect(appPathFor('/settings')).toBe('/app');
	});
});

describe('permissions (AP-180)', () => {
	const approver: UserInfo = {
		name: 'ben',
		method: 'oidc',
		role: 'user',
		area: 'admin',
		role_id: 'approver',
		permissions: ['request', 'view_requests', 'manage_requests']
	};
	const guest: UserInfo = {
		name: 'gast',
		method: 'oidc',
		role: 'user',
		area: 'app',
		role_id: 'guest',
		permissions: []
	};
	const admin: UserInfo = { name: 'alex', method: 'local', role: 'admin', area: 'admin' };

	it('admins can everything, others what they hold', () => {
		expect(can(admin, 'manage_users')).toBe(true);
		expect(can(approver, 'manage_requests')).toBe(true);
		expect(can(approver, 'manage_users')).toBe(false);
		expect(can(guest, 'request')).toBe(false);
	});

	it('older servers without a list keep the basic permissions', () => {
		const old: UserInfo = { name: 'anna', method: 'oidc', role: 'user', area: 'app' };
		expect(can(old, 'request')).toBe(true);
		expect(can(old, 'auto_approve')).toBe(false);
	});

	it('approvers get the wishes of the admin area only', () => {
		expect(adminAreaAllows(approver, '/wishes')).toBe(true);
		expect(adminAreaAllows(approver, '/wishes/12')).toBe(true);
		expect(adminAreaAllows(approver, '/')).toBe(false);
		expect(adminAreaAllows(approver, '/settings/roles')).toBe(false);
		expect(adminAreaAllows(approver, '/users')).toBe(false);
		expect(adminAreaAllows(approver, '/reports')).toBe(false);
		expect(adminAreaAllows({ ...approver, permissions: ['manage_issues'] }, '/reports/3')).toBe(
			true
		);
		expect(homeFor(approver)).toBe('/wishes');
		expect(adminAreaAllows(admin, '/settings')).toBe(true);
	});

	it('managing users opens the user list', () => {
		const keeper: UserInfo = { ...approver, permissions: ['manage_users'] };
		expect(adminAreaAllows(keeper, '/users')).toBe(true);
		expect(adminAreaAllows(keeper, '/wishes')).toBe(false);
		expect(homeFor(keeper)).toBe('/users');
	});
});

describe('addresses of the two interfaces', () => {
	const status = {
		app_url: 'https://hoerbuecher.example.test',
		admin_url: 'https://audioarr.example.test'
	} as AuthStatus;

	it('links from the request app to the admin area', () => {
		expect(adminAreaUrl(status, 'https://audioarr.example.test')).toBe('/');
		expect(adminAreaUrl(status, 'https://hoerbuecher.example.test')).toBe(
			'https://audioarr.example.test/'
		);
		expect(adminAreaUrl({ ...status, admin_url: '' }, 'https://hoerbuecher.example.test')).toBe(
			null
		);
		expect(adminAreaUrl(null, 'http://localhost')).toBe('/');
	});

	it('links from the admin area to the request app', () => {
		expect(appUrl(status)).toBe('https://hoerbuecher.example.test/app');
		expect(appUrl({ ...status, app_url: '' })).toBe('/app');
	});
});

describe('Audiobookshelf account types', () => {
	it('shows one choice per type, admin first', () => {
		const access = absAccess({
			enabled: true,
			admin_types: ['root', 'admin'],
			user_types: ['admin', 'user'],
			server_url: 'http://abs:13378'
		});
		// Only admin or nothing: users of the request app log in via Keycloak.
		expect(access).toEqual({ root: 'admin', admin: 'admin', user: 'none', guest: 'none' });
	});

	it('turns the choices back into the lists', () => {
		expect(absTypes({ root: 'admin', admin: 'none', user: 'admin', guest: 'none' })).toEqual({
			admin_types: ['root', 'user'],
			user_types: []
		});
	});
});

describe('commaList', () => {
	it('drops empty entries and spaces', () => {
		expect(commaList(' 172.18.0.5 , ,fd00::1/128,')).toEqual(['172.18.0.5', 'fd00::1/128']);
		expect(commaList('')).toEqual([]);
	});
});
