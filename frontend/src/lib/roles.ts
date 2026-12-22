import type { Permission } from '#lib/api/auth.ts';
import { isBuiltinRole } from '#lib/api/roles.ts';
import { t } from '#lib/i18n/index.svelte.ts';

/** Name of a role: built-in roles in the language of the UI, others as named in the settings. */
export function roleLabel(id: string | null | undefined, name?: string | null): string {
	if (isBuiltinRole(id)) return t(`role.builtin.${id}`);
	return name || id || t('users.roleUnknown');
}

export function permissionLabel(permission: Permission): string {
	return t(`permission.${permission}`);
}

export function permissionHelp(permission: Permission): string {
	return t(`permission.${permission}.help`);
}
