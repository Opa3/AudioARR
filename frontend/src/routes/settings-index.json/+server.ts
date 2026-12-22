import { json } from '@sveltejs/kit';
import { locales } from '#lib/i18n/translate.ts';
import { buildIndex } from '#lib/settings/search/build.ts';
import type { RequestHandler } from './$types';

/**
 * What the pages of the settings hold, in every language, written into the build as
 * `settings-index.json`. The backend reads that file for the other app's search
 * (`/api/v1/settings-search/index`, docs/einstellungen.md), so the list of what is searchable is
 * made in one place, from the same definitions the pages are drawn from.
 */
export const prerender = true;

export const GET: RequestHandler = () =>
	json(Object.fromEntries(locales.map((locale) => [locale, buildIndex(locale)])));
