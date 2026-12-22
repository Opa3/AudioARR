import type { UserInfo } from '#lib/api/auth.ts';
import { ApiError } from '#lib/api/client.ts';
import type { DashboardSettings } from '#lib/api/settings.ts';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
	getSection: vi.fn<(section: string) => Promise<DashboardSettings>>()
}));
vi.mock('#lib/api/settings.ts', () => api);

const { dashboardSwitch, loadDashboardSwitch, setDashboardSwitch } =
	await import('./switch.svelte.ts');

let next = 0;
/** A fresh login per test: the module keeps who is logged in. */
function person(): UserInfo {
	next += 1;
	return { name: `admin-${next}`, method: 'local', role: 'admin', area: 'admin' };
}

beforeEach(() => {
	api.getSection.mockReset();
});

describe('dashboardSwitch', () => {
	it('is off until the settings say it is on', async () => {
		const user = person();
		api.getSection.mockResolvedValue({ enabled: true, new_days: 7 });

		const loaded = loadDashboardSwitch(user);
		expect(dashboardSwitch.on).toBe(false);
		await loaded;

		expect(api.getSection).toHaveBeenCalledWith('dashboard');
		expect(dashboardSwitch.on).toBe(true);
	});

	it('asks the settings once per login', async () => {
		const user = person();
		api.getSection.mockResolvedValue({ enabled: false, new_days: 7 });

		await loadDashboardSwitch(user);
		await loadDashboardSwitch(user);

		expect(api.getSection).toHaveBeenCalledTimes(1);
		expect(dashboardSwitch.on).toBe(false);
	});

	it('goes off with the login, and asks again for the next one', async () => {
		api.getSection.mockResolvedValue({ enabled: true, new_days: 7 });
		await loadDashboardSwitch(person());
		expect(dashboardSwitch.on).toBe(true);

		await loadDashboardSwitch(null);
		expect(dashboardSwitch.on).toBe(false);

		await loadDashboardSwitch(person());
		expect(dashboardSwitch.on).toBe(true);
		expect(api.getSection).toHaveBeenCalledTimes(2);
	});

	it('stays off where the settings cannot be read, and tries again next time', async () => {
		const user = person();
		api.getSection.mockRejectedValueOnce(new ApiError(403));

		await loadDashboardSwitch(user);
		expect(dashboardSwitch.on).toBe(false);

		api.getSection.mockResolvedValue({ enabled: true, new_days: 7 });
		await loadDashboardSwitch(user);
		expect(dashboardSwitch.on).toBe(true);
	});

	it('follows the form of the switch at once', async () => {
		const user = person();
		api.getSection.mockResolvedValue({ enabled: false, new_days: 7 });
		await loadDashboardSwitch(user);

		setDashboardSwitch(true);
		expect(dashboardSwitch.on).toBe(true);
		setDashboardSwitch(false);
		expect(dashboardSwitch.on).toBe(false);
	});
});
