import { countReports } from '#lib/api/reports.ts';
import { getHealth, type HealthReport } from '#lib/api/system.ts';

/** Open reports, next to "Meldungen" in the navigation of the admin area. */
export const openReports = $state({ count: 0 });

export async function refreshOpenReports(): Promise<void> {
	try {
		openReports.count = (await countReports()).open;
	} catch {
		// No number is fine; the page of the reports shows them anyway.
	}
}

/**
 * The health checks, shared by the top bar and the overview (admins only). `failed`: they could
 * not be asked for, so nothing is known.
 */
export const health = $state<{ report: HealthReport | null; failed: boolean }>({
	report: null,
	failed: false
});

export async function refreshHealth(): Promise<void> {
	try {
		health.report = await getHealth();
		health.failed = false;
	} catch {
		health.failed = true;
	}
}
