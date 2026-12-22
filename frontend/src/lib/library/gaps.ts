import type { GapSeries, GapVolume } from '#lib/api/gaps.ts';

/**
 * What the page of gaps works out from the answer of the backend (docs/bibliothek.md): the
 * order of the series, which volumes a card lists, and how to name many volume numbers shortly.
 */

/** The volumes a card lists below the strip: what is not there, in reading order. */
export function openVolumes(series: GapSeries): GapVolume[] {
	return series.volumes.filter((volume) => volume.state !== 'owned' && !volume.omnibus);
}

/** Missing volumes numbered below the highest owned one: the gaps in the narrow sense. */
export function holeVolumes(series: GapSeries): GapVolume[] {
	return series.volumes.filter((volume) => volume.requestable && volume.hole);
}

/** Missing volumes after the highest owned one: the series goes on. */
export function laterVolumes(series: GapSeries): GapVolume[] {
	return series.volumes.filter((volume) => volume.requestable && !volume.hole);
}

/**
 * What to leave out so that wishing the series asks only for the holes, or `null` if that
 * cannot be said: a later volume without an ASIN cannot be named.
 */
export function skipForHoles(series: GapSeries): string[] | null {
	const later = laterVolumes(series);
	if (later.some((volume) => volume.asin === null)) return null;
	return [...series.skip_asins, ...later.map((volume) => volume.asin as string)];
}

/**
 * The series a person can do most about first: the fewer volumes are missing, the further up,
 * with real holes before a series that only goes on. Series with everything on its way come
 * last. The order of the backend (author, name) breaks ties.
 */
export function orderSeries(series: readonly GapSeries[]): GapSeries[] {
	return series
		.map((entry, index) => ({ entry, index }))
		.sort(
			(one, other) =>
				Number(one.entry.missing === 0) - Number(other.entry.missing === 0) ||
				one.entry.missing - other.entry.missing ||
				other.entry.holes - one.entry.holes ||
				one.index - other.index
		)
		.map(({ entry }) => entry);
}

/**
 * Volume numbers in short: neighbouring whole numbers become a range ("3, 6–8, 10"). After
 * `max` parts the rest is left out and the text ends with "…".
 */
export function positionRanges(positions: readonly (string | null)[], max = 5): string {
	const parts: string[] = [];
	let start: number | null = null;
	let end: number | null = null;
	const close = (): void => {
		if (start === null || end === null) return;
		parts.push(start === end ? String(start) : `${start}–${end}`);
		start = end = null;
	};
	for (const position of positions) {
		if (!position) continue;
		const whole = /^\d+$/.test(position) ? Number(position) : null;
		if (whole !== null && end !== null && whole === end + 1) {
			end = whole;
			continue;
		}
		close();
		if (whole !== null) start = end = whole;
		else parts.push(position);
	}
	close();
	return parts.length > max ? `${parts.slice(0, max).join(', ')}, …` : parts.join(', ');
}
