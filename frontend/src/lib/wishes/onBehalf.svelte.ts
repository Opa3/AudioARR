/**
 * On whose behalf the admin area wishes (AP-181): a login, or '' for oneself. Kept while
 * moving between the search and the series pages.
 */
export const onBehalf = $state({ login: '' });

/** The part of a new wish that names the person it is for. */
export function forWhom(): { requested_for?: string } {
	return onBehalf.login ? { requested_for: onBehalf.login } : {};
}
