/**
 * The films and series based on a book: backend/src/audioarr/api/v1/discover.py
 * (`/discover/books/{asin}/adaptations`), docs/verfilmungen.md.
 */
import { apiRequest } from './client.ts';

/** Where to watch or ask for a title, from Filmarr (backend/src/audioarr/core/adaptation_links.py). */
export interface AdaptationLinks {
	/** Filmarr has the title (requested, or in Radarr, Sonarr or Jellyfin). */
	known: boolean;
	/** There is something to watch. */
	available: boolean;
	/** The title in Jellyfin. */
	watch_url: string | null;
	/** Its page in Seerr, where a person asks for it. */
	request_url: string | null;
	/** Its page in Filmarr. Only admins get it. */
	filmarr_url: string | null;
}

export interface Adaptation {
	/** The item at Wikidata (`Q1234`). */
	id: string;
	/** Its page at Wikidata. */
	url: string;
	kind: 'movie' | 'series';
	/** The number at TMDB: how Seerr and Filmarr know the title. */
	tmdb_id: number;
	/** The title by language (`de`, `en`); one may be missing. */
	names: Record<string, string>;
	year: number | null;
	/** `work`: based on this very book. `series`: on the series of books it is part of. */
	via: 'work' | 'series';
	/** `null` while Filmarr is not set up or does not answer. */
	links: AdaptationLinks | null;
}

export interface Adaptations {
	/**
	 * `off`: the switch is off, nobody was asked. `none`: no film known. `unavailable`:
	 * Wikidata did not answer.
	 */
	state: 'off' | 'none' | 'found' | 'unavailable';
	items: Adaptation[];
}

export function getAdaptations(asin: string): Promise<Adaptations> {
	return apiRequest<Adaptations>(`/discover/books/${encodeURIComponent(asin)}/adaptations`);
}
