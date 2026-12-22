import type { VolumeChoice } from '#lib/api/ai.ts';
import type { CatalogHit } from '#lib/api/catalog.ts';

/** `"2"` and `"2.5"` as numbers, `"1-3"` and other text as `null`. */
export function positionNumber(position: string | null | undefined): number | null {
	if (!position || !/^\d+([.,]\d+)?$/.test(position.trim())) return null;
	return Number(position.trim().replace(',', '.'));
}

export interface Volume {
	hit: CatalogHit;
	position: number;
}

/** Volumes of a series preview in reading order, without collections like "1-3". */
export function volumesOf(hits: CatalogHit[], seriesAsin: string): Volume[] {
	const volumes: Volume[] = [];
	for (const hit of hits) {
		const ref = hit.series.find((series) => series.asin === seriesAsin);
		const position = positionNumber(ref?.position);
		if (position !== null) volumes.push({ hit, position });
	}
	return volumes.sort((a, b) => a.position - b.position);
}

/**
 * The volumes the text asks for that can still be wished (not owned, no open wish).
 * "next": after the highest volume that is owned or wished, `count` of them or all.
 */
export function chooseVolumes(
	volumes: Volume[],
	choice: VolumeChoice,
	positions: string[],
	count: number | null
): Volume[] {
	const open = (volume: Volume) => !volume.hit.owned && volume.hit.wish === null;
	if (choice === 'positions') {
		const wanted = new Set(positions.map(positionNumber).filter((value) => value !== null));
		return volumes.filter((volume) => wanted.has(volume.position) && open(volume));
	}
	if (choice === 'next') {
		const reached = volumes
			.filter((volume) => !open(volume))
			.reduce((highest, volume) => Math.max(highest, volume.position), -Infinity);
		const next = volumes.filter((volume) => volume.position > reached && open(volume));
		return count === null ? next : next.slice(0, count);
	}
	return volumes.filter(open);
}
