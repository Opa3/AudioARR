import type { Adaptation, AdaptationLinks } from '#lib/api/adaptations.ts';

/** The name in the language of the page, else the other one. */
export function adaptationName(item: Pick<Adaptation, 'names'>, locale: string): string {
	return item.names[locale] ?? item.names.en ?? item.names.de ?? Object.values(item.names)[0] ?? '';
}

export interface AdaptationActions {
	/** The title in Jellyfin: to watch it. */
	watch: string | null;
	/** Filmarr has files to watch but no address in Jellyfin yet. */
	waiting: boolean;
	/** Seerr, where to ask for it: only while there is nothing to watch. */
	request: string | null;
	/** Filmarr's own page (admins). */
	filmarr: string | null;
}

/**
 * What to offer next to a film: watch it where it can be watched, else ask for it. Nothing
 * at all without Filmarr (`links` is `null`).
 */
export function adaptationActions(links: AdaptationLinks | null): AdaptationActions {
	if (!links) return { watch: null, waiting: false, request: null, filmarr: null };
	return {
		watch: links.watch_url,
		waiting: links.available && !links.watch_url,
		request: links.available ? null : links.request_url,
		filmarr: links.filmarr_url
	};
}
