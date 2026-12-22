import type { ReportMessage, ReportReason, ReportStatus } from '#lib/api/reports.ts';
import type { MessageKey } from '#lib/i18n/index.svelte.ts';
import type { Tone } from '#lib/wishes/labels.ts';

export const reasonLabel: Record<ReportReason, MessageKey> = {
	broken_file: 'report.reason.broken_file',
	chapters: 'report.reason.chapters',
	quality: 'report.reason.quality',
	wrong_book: 'report.reason.wrong_book',
	wrong_language: 'report.reason.wrong_language',
	other: 'report.reason.other'
};

export const statusLabel: Record<ReportStatus, MessageKey> = {
	open: 'report.status.open',
	resolved: 'report.status.resolved'
};

export const statusTone: Record<ReportStatus, Tone> = { open: 'warn', resolved: 'ok' };

/** Report events in the live feed. Portal users get only those that name them. */
export const reportEvents = ['report.'] as const;

/** Who wrote a message of a report, as the reader may see it. */
export type Speaker = { kind: 'audioarr' } | { kind: 'admin' } | { kind: 'person'; name: string };

/**
 * In the request app, someone who is not an admin never sees an admin's name: an admin's
 * message reads "Ein Admin" there. AudioARR's own entries always read "AudioARR".
 */
export function speakerOf(
	message: Pick<ReportMessage, 'author' | 'from_admin'>,
	hideAdminNames: boolean
): Speaker {
	if (message.author === 'system') return { kind: 'audioarr' };
	if (message.from_admin && hideAdminNames) return { kind: 'admin' };
	return { kind: 'person', name: message.author };
}
