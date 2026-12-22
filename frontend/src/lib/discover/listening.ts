import type { DiscoverHit, ListeningState } from '#lib/api/discover.ts';
import { formatPercent } from '#lib/format.ts';
import { i18n, t } from '#lib/i18n/index.svelte.ts';

/** What the row "Weiterhören" says about a book someone is in (docs/entdecken.md). */

/** Listening time as hours and minutes ("5 Std 12 Min"): audiobooks are not counted in days. */
export function listeningTime(seconds: number): string {
	const minutes = Math.max(1, Math.round(seconds / 60));
	const hours = Math.floor(minutes / 60);
	const rest = minutes % 60;
	const parts: string[] = [];
	if (hours > 0) parts.push(t('duration.hours', { count: hours }));
	if (rest > 0 || hours === 0) parts.push(t('duration.minutes', { count: rest }));
	return parts.join(' ');
}

/** How far someone is, as a number: a started book never reads "0 %". */
export function heardPercent(state: ListeningState): string {
	return formatPercent(state.finished ? 1 : Math.max(0.01, state.progress), i18n.locale);
}

/** "noch 5 Std 12 Min"; `null` for a finished book or one of unknown length. */
export function timeLeft(state: ListeningState): string | null {
	if (state.finished || state.seconds_left === null) return null;
	return t('discover.listening.left', { time: listeningTime(state.seconds_left) });
}

/**
 * The number of `next` in the series it continues `hit` in. A book can be in two series (a
 * cycle inside a universe); the one both share counts.
 */
export function volumeOf(hit: DiscoverHit, next: DiscoverHit): string | null {
	const shared = next.series.find((ref) =>
		hit.series.some((own) => own.asin !== null && own.asin === ref.asin)
	);
	return (shared ?? next.series[0])?.position ?? null;
}
