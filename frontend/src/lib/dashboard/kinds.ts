import type { ColumnName, DashboardItem } from '#lib/api/dashboard.ts';
import { t } from '#lib/i18n/index.svelte.ts';
import { hasMessage, type MessageKey } from '#lib/i18n/translate.ts';
import type { Tone } from '#lib/wishes/labels.ts';

/**
 * The codes the two apps send in `kind` and the short word for each (`dashboard.kind.*`). A
 * code that is not here (a newer version of the other app) is shown as it is.
 */
export const knownKinds = [
	'approval',
	'import_blocked',
	'download_failed',
	'stalled',
	'not_found',
	'request_failed',
	'not_in_jellyfin',
	'subtitles_missing',
	'service',
	'attention',
	'failed',
	'report',
	'pending',
	'searching',
	'downloading',
	'importing',
	'converting'
] as const;

export function kindLabel(kind: string): string {
	const key = `dashboard.kind.${kind}`;
	return hasMessage(key) ? t(key as MessageKey) : kind;
}

/** What went wrong (red), what waits on a person (amber), what works (blue), what is new (green). */
const wrong: ReadonlySet<string> = new Set([
	'download_failed',
	'request_failed',
	'failed',
	'service'
]);

export function kindTone(column: ColumnName, kind: string): Tone {
	if (column === 'loading') return 'busy';
	if (column === 'recent') return 'ok';
	return wrong.has(kind) ? 'danger' : 'warn';
}

/**
 * Where an item leads. An item of this app is a path inside it, to which `base` is put (the
 * folder the app is served from, `''` at the root); one of the other app comes with its full
 * address.
 */
export function itemLink(item: Pick<DashboardItem, 'href' | 'external'>, base: string): string {
	return item.external ? item.href : `${base}${item.href}`;
}

const appNames = { audioarr: 'AudioARR', filmarr: 'Filmarr' } as const;

export function appName(app: keyof typeof appNames): string {
	return appNames[app];
}
