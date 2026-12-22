import { describe, expect, it } from 'vitest';
import { locales } from '#lib/i18n/translate.ts';
import * as sections from '../sections.ts';
import type { SectionDef } from '../form.ts';
import { settingsTabs } from '../tabs.ts';
import { buildIndex } from './build.ts';
import { catalog } from './catalog.ts';

const sources = import.meta.glob<string>('/src/**/*.svelte', {
	query: '?raw',
	import: 'default',
	eager: true
});
const pages = Object.entries(sources).filter(([path]) =>
	/^\/src\/routes\/settings\/[^/]+\/\+page\.svelte$/.test(path)
);
const allSource = Object.values(sources).join('\n');
const forms = sections as unknown as Record<string, SectionDef | undefined>;

describe('the index of the settings', () => {
	for (const locale of locales) {
		describe(locale, () => {
			const index = buildIndex(locale);

			it('has a page entry for every tab, in the order of the tabs', () => {
				const tabs = index.filter((entry) => entry.kind === 'tab').map((entry) => entry.path);
				expect(tabs).toEqual(settingsTabs.map((tab) => tab.route));
			});

			it('names every entry once', () => {
				const seen = new Set<string>();
				for (const entry of index) {
					expect(seen.has(entry.id), entry.id).toBe(false);
					seen.add(entry.id);
				}
			});

			it('sends every entry to a path of the app, with at most one anchor, once', () => {
				const paths = new Set<string>();
				for (const entry of index) {
					expect(entry.path, entry.id).toMatch(/^\/settings\/[a-z]+(#[A-Za-z0-9_-]+)?$/);
					expect(paths.has(entry.path), entry.path).toBe(false);
					paths.add(entry.path);
				}
			});

			it('has a label and no unfilled place in any text', () => {
				for (const entry of index) {
					expect(entry.label, entry.id).not.toBe('');
					expect(entry.label, entry.id).not.toMatch(/^[a-z]+(\.[A-Za-z]+)+$/);
					for (const text of [entry.label, entry.text, entry.keywords, entry.group]) {
						expect(text, entry.id).not.toMatch(/\{\w+\}/);
					}
					expect(entry.text.length, entry.id).toBeLessThanOrEqual(600);
				}
			});
		});
	}

	it('has the same entries in every language', () => {
		const [first, ...others] = locales.map((locale) => buildIndex(locale).map((entry) => entry.id));
		for (const other of others) expect(other).toEqual(first);
	});
});

describe('the catalog and the pages', () => {
	it('knows every form a page of the settings shows', () => {
		expect(pages.length).toBeGreaterThan(5);
		for (const [path, source] of pages) {
			const tab = `/settings/${path.split('/')[4]}` as keyof typeof catalog;
			for (const [, name] of source.matchAll(/<SectionForm\s+def=\{(\w+)\}/g)) {
				const def = forms[name];
				expect(def, `${name} (${path}) is not in sections.ts`).toBeDefined();
				const known = catalog[tab]?.some(
					(part) => 'form' in part && part.form.section === def?.section
				);
				expect(known, `${name} on ${tab} is not in the catalog`).toBe(true);
			}
		}
	});

	it('does not name a form that the page does not show', () => {
		for (const [path, source] of pages) {
			const tab = `/settings/${path.split('/')[4]}` as keyof typeof catalog;
			for (const part of catalog[tab] ?? []) {
				if (!('form' in part)) continue;
				const shown = [...source.matchAll(/<SectionForm\s+def=\{(\w+)\}/g)].some(
					([, name]) => forms[name]?.section === part.form.section
				);
				expect(shown, `${part.form.section} is not on ${tab}`).toBe(true);
			}
		}
	});

	it('finds the anchor of every card on a page', () => {
		for (const parts of Object.values(catalog)) {
			for (const part of parts) {
				if (!('card' in part)) continue;
				expect(allSource, part.card.anchor).toContain(`id="${part.card.anchor}"`);
			}
		}
	});

	it('draws the anchors of forms and fields the way the index names them', () => {
		const form = sources['/src/lib/settings/SectionForm.svelte'];
		expect(form).toContain('`${def.section}-title`');
		expect(form).toContain('`${def.section}-${field.name}`');
	});
});
