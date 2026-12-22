/** Wording of the progress of a request (AP-190). The backend decides, this only words it. */
import type { RequestProgress, RequestStage, VolumeCounts } from '#lib/api/wishes.ts';
import { durationParts, formatDate, formatRelative, isUndated } from '#lib/format.ts';
import type { MessageKey } from '#lib/i18n/translate.ts';
import type { Tone } from './labels';

type Translate = (key: MessageKey, values?: Record<string, string | number>) => string;

export const stageLabel: Record<RequestStage, MessageKey> = {
	awaiting_approval: 'request.stage.awaitingApproval',
	searching: 'request.stage.searching',
	downloading: 'request.stage.downloading',
	importing: 'request.stage.importing',
	converting: 'request.stage.converting',
	available: 'request.stage.available',
	rejected: 'request.stage.rejected',
	cancelled: 'request.stage.cancelled'
};

/** Stages a request passes on its way, in order. Approval and M4B only when they apply. */
const PATH: readonly RequestStage[] = [
	'awaiting_approval',
	'searching',
	'downloading',
	'importing',
	'converting',
	'available'
];

export type StepState = 'done' | 'current' | 'todo';

export interface Step {
	stage: RequestStage;
	state: StepState;
}

/** The steps to show, or none for a request that ended (rejected, cancelled). */
export function requestSteps(progress: RequestProgress): Step[] {
	const current = PATH.indexOf(progress.stage);
	if (current === -1) return [];
	return PATH.filter(
		(stage) =>
			(stage !== 'awaiting_approval' || progress.stage === 'awaiting_approval') &&
			(stage !== 'converting' || progress.stage === 'converting')
	).map((stage) => {
		const index = PATH.indexOf(stage);
		const state: StepState =
			index < current || (index === current && stage === 'available')
				? 'done'
				: index === current
					? 'current'
					: 'todo';
		return { stage, state };
	});
}

export function stageTone(progress: RequestProgress): Tone {
	if (progress.hint === 'admin_checking' || progress.hint === 'failed') return 'danger';
	if (progress.hint === 'stalled' || progress.hint === 'paused' || progress.hint === 'not_found')
		return 'warn';
	switch (progress.stage) {
		case 'available':
			return 'ok';
		case 'awaiting_approval':
			return 'warn';
		case 'rejected':
		case 'cancelled':
			return 'muted';
		default:
			return 'busy';
	}
}

export function etaText(seconds: number, t: Translate): string {
	const time = durationParts(seconds)
		.map((part) => t(part.key, { count: part.count }))
		.join(' ');
	return t('request.eta', { time });
}

/** The sentence for people who are not admins, or null when the stage says it all. */
export function hintText(
	progress: RequestProgress,
	t: Translate,
	locale: string,
	now: Date = new Date()
): string | null {
	switch (progress.hint) {
		case 'waiting_for_release':
			if (isUndated(progress.release_date)) return t('request.hint.waitingForReleaseOpen');
			return progress.release_date
				? t('request.hint.waitingForRelease', {
						date: formatDate(progress.release_date, locale)
					})
				: null;
		case 'not_found':
			return progress.next_search_at
				? t('request.hint.notFound', {
						when: formatRelative(progress.next_search_at, locale, now)
					})
				: t('request.hint.notFoundSoon');
		case 'stalled':
			return t('request.hint.stalled');
		case 'queued':
			return t('request.hint.queued');
		case 'paused':
			return t('request.hint.paused');
		case 'waiting_turn':
			return t('request.hint.waitingTurn');
		case 'admin_checking':
			return t('request.hint.adminChecking');
		case 'failed':
			return t('request.hint.failed');
		default:
			return null;
	}
}

/** "5 of 12 volumes available, 2 downloading". */
export function volumeSummary(volumes: VolumeCounts, t: Translate): string {
	const parts = [
		t('request.volumes.available', { available: volumes.available, total: volumes.total })
	];
	const more: [number, MessageKey][] = [
		[volumes.downloading, 'request.volumes.downloading'],
		[volumes.converting, 'request.volumes.converting'],
		[volumes.importing, 'request.volumes.importing'],
		[volumes.searching, 'request.volumes.searching'],
		[volumes.awaiting_approval, 'request.volumes.awaitingApproval'],
		[volumes.problems, 'request.volumes.problems']
	];
	for (const [count, key] of more) if (count > 0) parts.push(t(key, { count }));
	return parts.join(', ');
}

/** Fraction for a bar: percent of the running step, all of it once available. */
export function barFraction(progress: RequestProgress): number | null {
	if (progress.stage === 'available') return null;
	if (progress.percent !== null) return progress.percent / 100;
	if (progress.volumes && progress.volumes.total > 0)
		return progress.volumes.available / progress.volumes.total;
	return null;
}
