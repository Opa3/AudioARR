import type { RowStatus, TransferRow, TransferState } from '#lib/api/companion.ts';
import { t } from '#lib/i18n/index.svelte.ts';
import { hasMessage, type MessageKey } from '#lib/i18n/translate.ts';

/** The rows of one section of a group, in the order the backend sent them. */
export interface SectionRows {
	section: string;
	rows: TransferRow[];
}

export function bySection(rows: readonly TransferRow[]): SectionRows[] {
	const sections: SectionRows[] = [];
	for (const row of rows) {
		const last = sections.find((entry) => entry.section === row.section);
		if (last) last.rows.push(row);
		else sections.push({ section: row.section, rows: [row] });
	}
	return sections;
}

export function count(rows: readonly TransferRow[], status: RowStatus): number {
	return rows.filter((row) => row.status === status).length;
}

/** What a value looks like in the list: secrets and long lists are not spelled out. */
export function shown(value: unknown): string {
	if (value === null || value === undefined) return '';
	if (Array.isArray(value)) return value.map(String).join(', ');
	return String(value);
}

/** The name of a section in the list; one this version does not know is shown as it is. */
export function sectionLabel(section: string): string {
	const key = `takeover.section.${section}`;
	return hasMessage(key) ? t(key as MessageKey) : section;
}

/** Why there is nothing to take over (`ok` has no such sentence). */
export function stateText(state: TransferState): string {
	return state === 'ok' ? '' : t(`takeover.state.${state}`);
}
