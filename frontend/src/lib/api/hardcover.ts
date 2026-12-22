import { apiRequest } from './client';

/** Shapes follow backend/src/audioarr/api/v1/hardcover.py. */

export interface HardcoverCheck {
	/** null: Hardcover knows no series of this name with one of the volumes in it. */
	hardcover_id: number | null;
	hardcover_name: string | null;
	/** Volumes that had no number and now have Hardcover's. */
	filled: { book_id: number; title: string; position: string }[];
	/** Volumes whose number differs at Hardcover. Not changed. */
	different: { book_id: number; title: string; ours: string; theirs: string }[];
	/** Books of the series at Hardcover without a volume in the catalog. */
	missing: { title: string; position: string; release_year: number | null }[];
}

/** Fill in missing volume numbers from Hardcover and list what Hardcover knows more. */
export function compareWithHardcover(seriesId: number): Promise<HardcoverCheck> {
	return apiRequest<HardcoverCheck>(`/series/${seriesId}/hardcover`, { method: 'POST' });
}
