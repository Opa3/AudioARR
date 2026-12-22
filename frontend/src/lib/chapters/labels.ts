/** Words and colours for the chapter marks page (docs/kapitel.md). */
import type {
	ChapterFinding,
	ChapterFit,
	ChapterItem,
	ChapterProposal,
	ChapterStatus,
	ChapterView
} from '#lib/api/chapters.ts';
import { durationParts } from '#lib/format.ts';
import { t } from '#lib/i18n/index.svelte.ts';
import type { MessageKey } from '#lib/i18n/translate.ts';
import type { Tone } from '#lib/wishes/labels.ts';

export const chapterViewNames: readonly ChapterView[] = [
	'problems',
	'missing',
	'broken',
	'tracks',
	'repaired',
	'ignored',
	'all'
];

export function chapterViewFrom(value: string | null): ChapterView | null {
	return chapterViewNames.includes(value as ChapterView) ? (value as ChapterView) : null;
}

export const chapterViewLabel: Record<ChapterView, MessageKey> = {
	problems: 'chapterMarks.view.problems',
	missing: 'chapterMarks.view.missing',
	broken: 'chapterMarks.view.broken',
	tracks: 'chapterMarks.view.tracks',
	repaired: 'chapterMarks.view.repaired',
	ignored: 'chapterMarks.view.ignored',
	all: 'chapterMarks.view.all'
};

export const chapterStatusLabel: Record<ChapterStatus, MessageKey> = {
	ok: 'chapterMarks.status.ok',
	missing: 'chapterMarks.status.missing',
	broken: 'chapterMarks.status.broken',
	tracks: 'chapterMarks.status.tracks'
};

/** Files as chapters still play fine, so they are a hint and no alarm. */
export const chapterStatusTone: Record<ChapterStatus, Tone> = {
	ok: 'ok',
	missing: 'danger',
	broken: 'danger',
	tracks: 'warn'
};

const fitLabel: Record<ChapterFit, MessageKey> = {
	exact: 'chapterMarks.fit.exact',
	close: 'chapterMarks.fit.close',
	mismatch: 'chapterMarks.fit.mismatch',
	no_chapters: 'chapterMarks.fit.no_chapters',
	no_asin: 'chapterMarks.fit.no_asin',
	unavailable: 'chapterMarks.fit.unavailable'
};

const fitTone: Record<ChapterFit, Tone> = {
	exact: 'ok',
	close: 'warn',
	mismatch: 'muted',
	no_chapters: 'muted',
	no_asin: 'muted',
	unavailable: 'muted'
};

/** A length in words, e.g. "1 Std 2 Min". */
export function spokenDuration(seconds: number): string {
	return durationParts(Math.abs(seconds))
		.map((part) => t(part.key, { count: part.count }))
		.join(' ');
}

/** One sentence per thing the check found. */
export function findingText(finding: ChapterFinding): string {
	return t(`chapterMarks.code.${finding.code}`, {
		count: finding.count ?? 0,
		duration: spokenDuration(finding.seconds ?? 0)
	});
}

/** Chapters of Audible that a repair can take, with or without a person's yes. */
export function usable(proposal: ChapterProposal | null): proposal is ChapterProposal {
	return proposal !== null && (proposal.fit === 'exact' || proposal.fit === 'close');
}

/** What Audible offers for a book, as one sentence and the colour of its dot. */
export function offer(proposal: ChapterProposal | null): { text: string; tone: Tone } {
	if (proposal === null) return { text: t('chapterMarks.fit.pending'), tone: 'busy' };
	return {
		text: t(fitLabel[proposal.fit], { count: proposal.chapters }),
		tone: fitTone[proposal.fit]
	};
}

/** What a person should know before taking the chapters: each a sentence of its own. */
export function offerNotes(proposal: ChapterProposal | null): string[] {
	if (proposal === null) return [];
	const notes: string[] = [];
	const difference = proposal.difference ?? 0;
	// Below a second the lengths are the same to a listener.
	if (proposal.fit !== 'exact' && Math.abs(difference) >= 1) {
		notes.push(
			t(difference > 0 ? 'chapterMarks.note.longer' : 'chapterMarks.note.shorter', {
				duration: spokenDuration(difference)
			})
		);
	}
	if (!usable(proposal)) return notes;
	if (!proposal.accurate) notes.push(t('chapterMarks.note.unsure'));
	if (proposal.trimmed) notes.push(t('chapterMarks.note.trimmed'));
	if (!proposal.named) notes.push(t('chapterMarks.note.unnamed'));
	return notes;
}

/** The length of a book in hours and minutes, as players show it: "26 Std 5 Min", never days. */
export function bookLength(seconds: number): string {
	const minutes = Math.max(0, Math.round(seconds / 60));
	const parts: string[] = [];
	if (minutes >= 60) parts.push(t('duration.hours', { count: Math.floor(minutes / 60) }));
	if (minutes % 60 > 0 || minutes < 60) parts.push(t('duration.minutes', { count: minutes % 60 }));
	return parts.join(' ');
}

/** Number of chapters and length of a book, for the quiet line under its name. */
export function chapterFacts(item: ChapterItem): string {
	return item.duration
		? t('chapterMarks.facts', { count: item.chapter_count, duration: bookLength(item.duration) })
		: t('chapterMarks.factsNoDuration', { count: item.chapter_count });
}
