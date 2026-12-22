import type { SeriesPreview } from '#lib/api/catalog.ts';
import type { Me } from '#lib/api/users.ts';
import { requestableVolume } from './facts.ts';

/** What a series holds and what asking for all of it would add, for the lines before asking. */
export interface SeriesCounts {
	volumes: number;
	/** In the library. */
	owned: number;
	/** Not in the library, with an open wish. */
	requested: number;
	/** What a series wish would ask for. */
	missing: number;
}

export function seriesCounts(preview: SeriesPreview): SeriesCounts {
	return {
		volumes: preview.volumes.length,
		owned: preview.volumes.filter((hit) => hit.owned).length,
		requested: preview.volumes.filter((hit) => !hit.owned && hit.wish !== null).length,
		missing: preview.volumes.filter(requestableVolume).length
	};
}

/**
 * How many more books the limits of the person allow, `null`: as many as they like. Every
 * volume of a series counts, and a series is never requested in part.
 */
export function roomFor(me: Me | null): number | null {
	if (!me) return null;
	const { limits, usage } = me;
	const rooms = [
		limits.max_open_wishes === null ? null : limits.max_open_wishes - usage.open_wishes,
		limits.max_wishes_per_week === null ? null : limits.max_wishes_per_week - usage.wishes_this_week
	].filter((room): room is number => room !== null);
	return rooms.length > 0 ? Math.max(0, Math.min(...rooms)) : null;
}
