/** "7 Tage", "1 Tag", "7 days": a number of days with its unit in the right form. */
export function formatDays(days: number, locale: string): string {
	return new Intl.NumberFormat(locale, {
		style: 'unit',
		unit: 'day',
		unitDisplay: 'long'
	}).format(days);
}
