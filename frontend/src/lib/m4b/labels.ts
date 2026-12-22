/** Labels for M4B conversions. Steps come from the backend and fall back to their names. */
import type { ChapterSource, ConversionStep, M4bEngine, M4bStatus } from '#lib/api/m4b.ts';
import { hasMessage, t, type MessageKey } from '#lib/i18n/index.svelte.ts';
import type { Tone } from '#lib/wishes/labels.ts';

export const m4bStatusLabel: Record<M4bStatus, MessageKey> = {
	pending: 'm4b.status.pending',
	waiting: 'm4b.status.waiting',
	review: 'm4b.status.review',
	encoding: 'm4b.status.encoding',
	verifying: 'm4b.status.verifying',
	completed: 'm4b.status.completed',
	skipped: 'm4b.status.skipped',
	failed: 'm4b.status.failed',
	cancelled: 'm4b.status.cancelled'
};

export const m4bStatusTone: Record<M4bStatus, Tone> = {
	pending: 'busy',
	waiting: 'muted',
	review: 'warn',
	encoding: 'busy',
	verifying: 'busy',
	completed: 'ok',
	skipped: 'muted',
	failed: 'danger',
	cancelled: 'muted'
};

export const chapterSourceLabel: Record<ChapterSource, MessageKey> = {
	embedded: 'm4b.source.embedded',
	files: 'm4b.source.files',
	catalog: 'm4b.source.catalog',
	numbered: 'm4b.source.numbered',
	manual: 'm4b.source.manual'
};

export const m4bEngineLabel: Record<M4bEngine, MessageKey> = {
	audiobookshelf: 'm4b.engine.audiobookshelf',
	ffmpeg: 'm4b.engine.ffmpeg'
};

export function m4bStepText(step: ConversionStep): string {
	const name = `m4b.step.${step.name}`;
	const status = `m4b.stepStatus.${step.status}`;
	return [
		hasMessage(name) ? t(name) : step.name,
		hasMessage(status) ? t(status) : step.status
	].join(': ');
}
