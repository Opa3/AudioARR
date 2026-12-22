import type {
	AiTask,
	LibraryCandidate,
	LibraryCheckAdvice,
	LibraryDoubtCode,
	LibraryVerdict
} from '#lib/api/ai.ts';
import type { MessageKey } from '#lib/i18n/translate.ts';
import type { Tone } from '#lib/wishes/labels.ts';

export const verdictLabel: Record<LibraryVerdict, MessageKey> = {
	confirmed: 'libraryCheck.verdict.confirmed',
	doubtful: 'libraryCheck.verdict.doubtful',
	wrong: 'libraryCheck.verdict.wrong',
	identified: 'libraryCheck.verdict.identified',
	unknown: 'libraryCheck.verdict.unknown'
};

export const verdictTone: Record<LibraryVerdict, Tone> = {
	confirmed: 'ok',
	doubtful: 'warn',
	wrong: 'danger',
	identified: 'busy',
	unknown: 'muted'
};

export const doubtLabel: Record<LibraryDoubtCode, MessageKey> = {
	runtime: 'libraryCheck.doubt.runtime',
	language: 'libraryCheck.doubt.language',
	narrator: 'libraryCheck.doubt.narrator',
	abridged: 'libraryCheck.doubt.abridged',
	dramatized: 'libraryCheck.doubt.dramatized',
	sources: 'libraryCheck.doubt.sources'
};

/** 630 -> "10:30 h". */
export function hours(minutes: number): string {
	const whole = Math.round(minutes);
	return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')} h`;
}

/** The model's pick first, then the linked entry, then Audible's order. */
export function orderedCandidates(advice: LibraryCheckAdvice): LibraryCandidate[] {
	const rank = (candidate: LibraryCandidate): number =>
		candidate.asin === advice.best_asin ? 0 : candidate.linked ? 1 : 2;
	return advice.candidates
		.map((candidate, index) => ({ candidate, index }))
		.sort((a, b) => rank(a.candidate) - rank(b.candidate) || a.index - b.index)
		.map(({ candidate }) => candidate);
}

/** Linking makes sense for every hit but the one the folder already points to. */
export function canLink(candidate: LibraryCandidate): boolean {
	return !candidate.linked;
}

/** Short facts of a hit, without its title: authors, series, language, runtime, kind. */
export function candidateFacts(
	candidate: LibraryCandidate,
	words: { volume: (position: string) => string; abridged: string; drama: string }
): string[] {
	const facts: string[] = [];
	if (candidate.authors.length > 0) facts.push(candidate.authors.join(', '));
	if (candidate.series) {
		facts.push(
			candidate.position
				? `${candidate.series} · ${words.volume(candidate.position)}`
				: candidate.series
		);
	}
	if (candidate.language) facts.push(candidate.language.toUpperCase());
	if (candidate.runtime_minutes) facts.push(hours(candidate.runtime_minutes));
	if (candidate.abridged) facts.push(words.abridged);
	if (candidate.kind === 'audio_drama') facts.push(words.drama);
	if (candidate.narrators.length > 0) facts.push(candidate.narrators.join(', '));
	return facts;
}

/** What the model read from the folder, as one line. */
export function readingLine(advice: LibraryCheckAdvice): string {
	const reading = advice.reading;
	const series = reading.series
		? reading.position
			? `${reading.series} ${reading.position}`
			: reading.series
		: '';
	return [
		reading.title,
		reading.authors.join(', '),
		series,
		reading.language?.toUpperCase(),
		reading.narrators.join(', ')
	]
		.filter(Boolean)
		.join(' · ');
}

/** Shown folders that were never checked, in page order; checking again is done one by one. */
export function nextToCheck(
	itemIds: number[],
	checks: Record<number, AiTask<LibraryCheckAdvice>>,
	count: number
): number[] {
	return itemIds.filter((id) => !checks[id]).slice(0, count);
}
