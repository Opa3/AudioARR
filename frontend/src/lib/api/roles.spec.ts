import { describe, expect, it } from 'vitest';
import { isBuiltinRole, roleIdFor } from './roles';

describe('roles', () => {
	it('makes ids from names', () => {
		expect(roleIdFor('Großeltern', [])).toBe('grosseltern');
		expect(roleIdFor('Kinder & Enkel', [])).toBe('kinder-enkel');
		expect(roleIdFor('Kinder', ['kinder', 'kinder-2'])).toBe('kinder-3');
		expect(roleIdFor('123', [])).toBe('role');
		expect(roleIdFor('Ärzte', [])).toBe('arzte');
	});

	it('knows the built-in roles', () => {
		expect(isBuiltinRole('approver')).toBe(true);
		expect(isBuiltinRole('kinder')).toBe(false);
		expect(isBuiltinRole(null)).toBe(false);
	});
});
