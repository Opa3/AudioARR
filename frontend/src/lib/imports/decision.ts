/** What the decision about an import shows: the catalog and the download, side by side. */
import type { ImportJob, ImportProblem, ImportReview, ReviewDownload } from '#lib/api/imports.ts';
import { durationParts, formatBytes } from '#lib/format.ts';
import { hasMessage, i18n, t, type MessageKey } from '#lib/i18n/index.svelte.ts';
import { runtimeText } from './labels';

export interface ComparisonRow {
	key: string;
	label: MessageKey;
	catalog: string | null;
	found: string | null;
	/** The download side is wrong: `danger` blocks the import, `warn` is only odd. */
	tone?: 'danger' | 'warn';
	note?: string;
}

/** Like `RUNTIME_PROBLEM_RATIO` and `RUNTIME_WARNING_RATIO` in the importer's planner. */
const RUNTIME_PROBLEM = 0.2;
const RUNTIME_WARNING = 0.05;

/** The codes one tap on "Trotzdem importieren" confirms: overridable and not confirmed before. */
export function confirmableCodes(job: ImportJob): string[] {
	const codes = job.problems
		.filter((entry: ImportProblem) => entry.overridable && !job.accepted.includes(entry.code))
		.map((entry) => entry.code);
	return [...new Set(codes)];
}

export function durationText(seconds: number): string {
	return durationParts(seconds)
		.map((part) => t(part.key, { count: part.count }))
		.join(' ');
}

function languageName(code: string | null): string | null {
	if (code === null) return null;
	const key = `settings.language.${code}`;
	return hasMessage(key) ? t(key) : code;
}

function version(abridged: boolean | null | undefined): string | null {
	if (abridged === true) return t('edition.abridged');
	if (abridged === false) return t('edition.unabridged');
	return null;
}

/** Rows with something to compare, in the order a person looks: length first. */
export function comparison(review: ImportReview, problems: ImportProblem[]): ComparisonRow[] {
	const { catalog, found, download, runtime_deviation: deviation } = review;
	const release = download?.release ?? null;
	const rows: ComparisonRow[] = [];

	const expected = catalog?.runtime_minutes ?? null;
	const seconds = found?.duration_seconds ?? null;
	if (expected !== null || seconds !== null) {
		const size = deviation === null ? 0 : Math.abs(deviation);
		rows.push({
			key: 'runtime',
			label: 'decision.runtime',
			catalog: expected !== null ? runtimeText(expected * 60) : null,
			found: seconds !== null ? runtimeText(seconds) : null,
			tone:
				size > RUNTIME_PROBLEM || problems.some((entry) => entry.code === 'runtime_mismatch')
					? 'danger'
					: size > RUNTIME_WARNING
						? 'warn'
						: undefined,
			note:
				deviation !== null && size > RUNTIME_WARNING
					? t(deviation < 0 ? 'decision.shorter' : 'decision.longer', {
							percent: Math.round(size * 100)
						})
					: undefined
		});
	}

	const catalogLanguage = catalog?.language ?? null;
	const foundLanguage = found?.tag_language ?? null;
	if (catalogLanguage !== null || foundLanguage !== null) {
		rows.push({
			key: 'language',
			label: 'decision.language',
			catalog: languageName(catalogLanguage),
			found:
				foundLanguage !== null ? `${languageName(foundLanguage)} (${t('decision.tags')})` : null,
			tone: problems.some((entry) => entry.code === 'language_mismatch') ? 'danger' : undefined
		});
	}

	if (found?.tag_title) {
		rows.push({
			key: 'title',
			label: 'decision.titleRow',
			catalog: catalog?.title ?? null,
			found: `${found.tag_title} (${t('decision.tags')})`
		});
	}

	if (catalog && catalog.narrators.length > 0) {
		rows.push({
			key: 'narrators',
			label: 'decision.narrators',
			catalog: catalog.narrators.join(', '),
			found: null
		});
	}

	const wanted = version(catalog?.abridged);
	const got = version(release?.abridged);
	if (wanted !== null || got !== null) {
		rows.push({
			key: 'version',
			label: 'decision.version',
			catalog: wanted,
			found: got,
			tone: wanted !== null && got !== null && wanted !== got ? 'warn' : undefined
		});
	}

	if (found && found.files > 0) {
		rows.push({
			key: 'files',
			label: 'decision.files',
			catalog: null,
			found: [
				[found.files, found.formats.map((format) => format.toUpperCase()).join(', ')]
					.filter((part) => part !== '')
					.join(' × '),
				formatBytes(found.bytes, i18n.locale),
				found.bitrate_kbps ? `${found.bitrate_kbps} kbit/s` : null
			]
				.filter((part): part is string => part !== null && part !== '')
				.join(' · ')
		});
	}
	return rows;
}

/** How long the torrent has seeded, and how long it must. `null` while it is not seeding. */
export function seededText(download: ReviewDownload): string | null {
	if (download.stage !== 'seeding' && download.stage !== 'completed') return null;
	if (download.client !== 'qbittorrent' || download.seeding_seconds === null) return null;
	const seeded = durationText(download.seeding_seconds);
	return download.min_seed_seconds
		? t('download.seededOf', { seeded, minimum: durationText(download.min_seed_seconds) })
		: t('download.seeded', { seeded });
}
