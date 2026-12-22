import type { CatalogHit } from '#lib/api/catalog.ts';
import { durationParts } from '#lib/format.ts';
import { t } from '#lib/i18n/index.svelte.ts';

/**
 * Abridged or not, runtime and year of an edition, for one line under its title. An audio drama
 * says so; a reading goes without saying (the request app never shows "Art: Lesung").
 */
export function editionFacts(hit: CatalogHit, { year = true } = {}): string[] {
	const runtime = hit.runtime_minutes
		? durationParts(hit.runtime_minutes * 60)
				.map((part) => t(part.key, { count: part.count }))
				.join(' ')
		: null;
	return [
		hit.kind === 'audio_drama' ? t('edition.kind.audioDrama') : null,
		hit.abridged === true
			? t('edition.abridged')
			: hit.abridged === false
				? t('edition.unabridged')
				: null,
		runtime,
		year && hit.release_date ? hit.release_date.slice(0, 4) : null
	].filter((fact): fact is string => fact !== null);
}

// Like is_omnibus_position in backend/src/audioarr/core/catalog.py: "1-3" is several volumes.
const RANGE = /\d\s*[-–,/&+]\s*\d/;

/** A series wish would ask for this volume (as SeriesPreview.missing counts). */
export function requestableVolume(hit: CatalogHit): boolean {
	const position = hit.series[0]?.position;
	return !hit.owned && hit.wish === null && !!position && !RANGE.test(position);
}

export function isUpcoming(hit: CatalogHit, today = new Date()): boolean {
	return hit.release_date !== null && hit.release_date > today.toISOString().slice(0, 10);
}
