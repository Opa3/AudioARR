/** Labels for imports. Problem codes and steps come from the backend and fall back to their text. */
import type { ImportProblem, ImportStatus, ImportStep } from '#lib/api/imports.ts';
import { hasMessage, t, type MessageKey } from '#lib/i18n/index.svelte.ts';
import type { Tone } from '#lib/wishes/labels.ts';

export const importStatusLabel: Record<ImportStatus, MessageKey> = {
	pending: 'import.status.pending',
	analyzing: 'import.status.analyzing',
	needs_attention: 'import.status.needsAttention',
	importing: 'import.status.importing',
	verifying: 'import.status.verifying',
	converting: 'import.status.converting',
	completed: 'import.status.completed',
	failed: 'import.status.failed',
	cancelled: 'import.status.cancelled'
};

export const importStatusTone: Record<ImportStatus, Tone> = {
	pending: 'busy',
	analyzing: 'busy',
	needs_attention: 'danger',
	importing: 'busy',
	verifying: 'busy',
	converting: 'busy',
	completed: 'ok',
	failed: 'danger',
	cancelled: 'muted'
};

/** A length of a book in hours and minutes, never days: `24 Std 56 Min`. */
export function runtimeText(seconds: number): string {
	const minutes = Math.max(1, Math.round(seconds / 60));
	const hours = Math.floor(minutes / 60);
	const rest = minutes % 60;
	return [
		hours > 0 ? t('duration.hours', { count: hours }) : null,
		rest > 0 || hours === 0 ? t('duration.minutes', { count: rest }) : null
	]
		.filter((part): part is string => part !== null)
		.join(' ');
}

const RUNTIME_DETAIL = /^expected (\d+) min, found (\d+) min$/;
const LANGUAGE_DETAIL = /^tags say (\w+), catalog says (\w+)$/;

/** What a problem concerns: the file, or its data in words (the planner words some in English). */
export function detailText(problem: ImportProblem): string {
	const runtime = RUNTIME_DETAIL.exec(problem.detail);
	if (runtime) {
		return t('import.detail.runtime', {
			expected: runtimeText(Number(runtime[1]) * 60),
			found: runtimeText(Number(runtime[2]) * 60)
		});
	}
	const language = LANGUAGE_DETAIL.exec(problem.detail);
	if (language) return t('import.detail.language', { tags: language[1], catalog: language[2] });
	return problem.detail || problem.rel_path;
}

/** A problem in the UI language, with the file or detail it concerns. */
export function problemText(problem: ImportProblem): string {
	const key = `import.problem.${problem.code}`;
	if (!hasMessage(key)) return problem.text;
	const where = detailText(problem);
	return where ? `${t(key)} (${where})` : t(key);
}

export function stepText(step: ImportStep): string {
	const name = `import.step.${step.name}`;
	const status = `import.stepStatus.${step.status}`;
	return [
		hasMessage(name) ? t(name) : step.name,
		hasMessage(status) ? t(status) : step.status
	].join(': ');
}
