import type { Permission } from './auth';
import { apiRequest } from './client';

/** Shapes follow backend/src/audioarr/api/v1/roles.py (AP-180). */

export type RoleSource = 'group' | 'role';

export interface RoleDef {
	id: string;
	name: string;
	/** Built-in roles cannot be removed; `admin` always has every permission. */
	builtin: boolean;
	permissions: Permission[];
}

export interface RoleMapping {
	source: RoleSource;
	/** Group (without the leading `/`) or Keycloak role. */
	value: string;
	role: string;
}

export interface RolesView {
	/** `false`: taken from the older Keycloak fields, not saved yet. */
	configured: boolean;
	roles: RoleDef[];
	/** The first one that matches decides. */
	mappings: RoleMapping[];
	/** For accounts that match no mapping; `null`: they do not get in. */
	default_role: string | null;
	permissions: Permission[];
	overridable: Permission[];
}

export interface RolesUpdate {
	roles: Omit<RoleDef, 'builtin'>[];
	mappings: RoleMapping[];
	default_role: string | null;
}

export const BUILTIN_ROLES = ['admin', 'approver', 'trusted', 'user', 'guest'] as const;
export type BuiltinRole = (typeof BUILTIN_ROLES)[number];

export function isBuiltinRole(id: string | null | undefined): id is BuiltinRole {
	return (BUILTIN_ROLES as readonly string[]).includes(id ?? '');
}

export function getRoles(): Promise<RolesView> {
	return apiRequest<RolesView>('/roles');
}

export function saveRoles(update: RolesUpdate): Promise<RolesView> {
	return apiRequest<RolesView>('/roles', { method: 'PUT', json: update });
}

/** An id for a new role from its name: lowercase letters, digits and `-`, unique. */
export function roleIdFor(name: string, taken: readonly string[]): string {
	const base =
		name
			.replace(/ß/g, 'ss')
			.normalize('NFKD')
			.replace(/[̀-ͯ]/g, '')
			.toLowerCase()
			.replace(/[^a-z0-9]+/g, '-')
			.replace(/^-+|-+$/g, '')
			.replace(/^[^a-z]+/, '')
			.slice(0, 24) || 'role';
	let id = base;
	for (let index = 2; taken.includes(id); index += 1) id = `${base}-${index}`;
	return id;
}
