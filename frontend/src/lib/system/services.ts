import type { CheckStatus, HealthCheck, ServiceLevel, ServiceReport } from '#lib/api/system.ts';
import type { MessageKey } from '#lib/i18n/index.svelte.ts';
import type { Tone } from '#lib/wishes/labels.ts';

/**
 * The checks that ask a service, in the order the list "Dienste" shows them (the system page
 * and the overview). Everything else is how AudioARR itself is doing.
 */
export const serviceChecks = [
	'audiobookshelf',
	'prowlarr',
	'qbittorrent',
	'sabnzbd',
	'myanonamouse',
	'searxng',
	'filmarr'
] as const;

export function isServiceCheck(name: string): boolean {
	return (serviceChecks as readonly string[]).includes(name);
}

export interface SplitChecks {
	/** The services, in the order of `serviceChecks`. */
	services: HealthCheck[];
	/** The rest, in the order the backend lists them. */
	own: HealthCheck[];
}

export function splitChecks(checks: readonly HealthCheck[]): SplitChecks {
	const rank = (check: HealthCheck): number =>
		(serviceChecks as readonly string[]).indexOf(check.name);
	return {
		services: checks.filter((check) => rank(check) >= 0).sort((a, b) => rank(a) - rank(b)),
		own: checks.filter((check) => rank(check) < 0)
	};
}

const severity: Record<CheckStatus, number> = { skipped: 0, ok: 0, warning: 1, error: 2 };

/** The worst state of some checks; what is not set up does not count. */
export function worstStatus(checks: readonly HealthCheck[]): Exclude<CheckStatus, 'skipped'> {
	const worst = Math.max(0, ...checks.map((check) => severity[check.status]));
	return worst === 2 ? 'error' : worst === 1 ? 'warning' : 'ok';
}

export const levelTone: Record<ServiceLevel, Tone> = {
	notice: 'busy',
	warning: 'warn',
	error: 'danger'
};

export const levelLabel: Record<ServiceLevel, MessageKey> = {
	notice: 'system.reports.level.notice',
	warning: 'system.reports.level.warning',
	error: 'system.reports.level.error'
};

const levelRank: Record<ServiceLevel, number> = { error: 0, warning: 1, notice: 2 };

/** What the card "Meldungen der Dienste" shows. */
export interface ReportView {
	/** Services with something to say (lines, or why they could not be asked), worst first. */
	speaking: ServiceReport[];
	/** Services that were asked and have nothing to report. */
	quiet: ServiceReport[];
}

export function reportView(reports: readonly ServiceReport[]): ReportView {
	const worst = (report: ServiceReport): number =>
		report.error !== null
			? -1
			: Math.min(...report.messages.map((message) => levelRank[message.level]));
	return {
		speaking: reports
			.filter((report) => report.error !== null || report.messages.length > 0)
			.sort((a, b) => worst(a) - worst(b)),
		quiet: reports.filter((report) => report.error === null && report.messages.length === 0)
	};
}
