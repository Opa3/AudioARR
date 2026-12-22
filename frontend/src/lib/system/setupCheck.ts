import type { SetupArea, SetupCheck, SetupFinding } from '#lib/api/system.ts';
import type { MessageKey } from '#lib/i18n/index.svelte.ts';

/** The parts of the check, in the order the card shows them. */
export const setupAreas: readonly SetupArea[] = ['connections', 'categories', 'paths'];

export const areaTitle: Record<SetupArea, MessageKey> = {
	connections: 'system.setup.area.connections',
	categories: 'system.setup.area.categories',
	paths: 'system.setup.area.paths'
};

export interface AreaView {
	area: SetupArea;
	findings: SetupFinding[];
	errors: number;
	warnings: number;
}

const rank = { error: 0, warning: 1, ok: 2, skipped: 3 } as const;

/**
 * The findings by part. Within a part what is wrong comes first, what is fine after it and what
 * could not be looked at last; lines of the same state keep the order of the backend.
 */
export function areaViews(check: SetupCheck): AreaView[] {
	return setupAreas
		.map((area) => {
			const findings = check.findings
				.map((finding, index) => ({ finding, index }))
				.filter(({ finding }) => finding.area === area)
				.sort((a, b) => rank[a.finding.status] - rank[b.finding.status] || a.index - b.index)
				.map(({ finding }) => finding);
			return {
				area,
				findings,
				errors: findings.filter((finding) => finding.status === 'error').length,
				warnings: findings.filter((finding) => finding.status === 'warning').length
			};
		})
		.filter((view) => view.findings.length > 0);
}

/** How many lines are wrong, for the line under the heading. */
export function problemCount(check: SetupCheck): { errors: number; warnings: number } {
	return {
		errors: check.findings.filter((finding) => finding.status === 'error').length,
		warnings: check.findings.filter((finding) => finding.status === 'warning').length
	};
}
