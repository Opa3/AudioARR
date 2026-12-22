import type { Quota } from '#lib/api/users.ts';
import type { MessageKey, Params } from '#lib/i18n/translate.ts';

type Translate = (key: MessageKey, params?: Params) => string;

/*
 * How many more audiobooks someone can request, as one sentence: under their name in the
 * profile, and on a book once "Anfragen" ran into a limit. The server works it out
 * (`GET /users/me` → `quota`): the least room any limit leaves, and which limit that is.
 */

/** The day the week leaves room again, in words: "Donnerstag, 27. November". */
function freeDay(iso: string, locale: string): string {
	return new Intl.DateTimeFormat(locale, {
		weekday: 'long',
		day: 'numeric',
		month: 'long'
	}).format(new Date(iso));
}

/**
 * "Du kannst diese Woche noch 6 Hörbücher anfragen.", and at 0 when it goes on again: from a
 * day (the requests of the last 7 days), or once a requested audiobook arrived (the open
 * requests). `null` without a limit.
 */
export function quotaSentence(
	quota: Quota | null | undefined,
	t: Translate,
	locale: string
): string | null {
	if (!quota || quota.remaining === null) return null;
	const left = quota.remaining;
	if (quota.limited_by === 'open') {
		if (left > 1) return t('portal.quota.open', { count: left });
		if (left === 1) return t('portal.quota.openOne');
		return `${t('portal.quota.openNone')} ${t('portal.quota.openGoesOn')}`;
	}
	if (left > 1) return t('portal.quota.week', { count: left });
	if (left === 1) return t('portal.quota.weekOne');
	const none = t('portal.quota.weekNone');
	return quota.next_free_at
		? `${none} ${t('portal.quota.freeFrom', { date: freeDay(quota.next_free_at, locale) })}`
		: none;
}
