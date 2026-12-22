import { dictionaries, hasMessage } from '#lib/i18n/translate.ts';
import { describe, expect, it } from 'vitest';
import { appName, itemLink, kindLabel, kindTone, knownKinds } from './kinds.ts';

describe('knownKinds', () => {
	it('have a short word in German and in English', () => {
		for (const kind of knownKinds) {
			const key = `dashboard.kind.${kind}`;
			expect(hasMessage(key), kind).toBe(true);
			expect(dictionaries.de[key as keyof typeof dictionaries.de], kind).toBeTruthy();
			expect(dictionaries.en[key as keyof typeof dictionaries.en], kind).toBeTruthy();
		}
	});

	it('are all the kinds AudioARR sends: its interventions and the states of what loads', () => {
		for (const kind of [
			'approval',
			'attention',
			'failed',
			'report',
			'pending',
			'searching',
			'downloading',
			'importing',
			'converting'
		]) {
			expect(knownKinds, kind).toContain(kind);
		}
	});

	it('are also the kinds Filmarr sends', () => {
		for (const kind of [
			'import_blocked',
			'download_failed',
			'stalled',
			'not_found',
			'request_failed',
			'not_in_jellyfin',
			'subtitles_missing',
			'service'
		]) {
			expect(knownKinds, kind).toContain(kind);
		}
	});
});

describe('kindLabel', () => {
	it('words a known kind', () => {
		expect(kindLabel('attention').length).toBeGreaterThan(0);
		expect(kindLabel('attention')).not.toBe('attention');
	});

	it('shows a kind of a newer version of the other app as it is', () => {
		expect(kindLabel('quarantined')).toBe('quarantined');
	});
});

describe('kindTone', () => {
	it('shows what went wrong in red and what waits on a person in amber', () => {
		expect(kindTone('stuck', 'failed')).toBe('danger');
		expect(kindTone('stuck', 'download_failed')).toBe('danger');
		expect(kindTone('stuck', 'approval')).toBe('warn');
		expect(kindTone('stuck', 'something_new')).toBe('warn');
	});

	it('shows what loads as busy and what is new as fine, whatever the kind', () => {
		expect(kindTone('loading', 'downloading')).toBe('busy');
		expect(kindTone('recent', 'added')).toBe('ok');
	});
});

describe('itemLink', () => {
	it('puts the folder the app is served from before a path of the app', () => {
		expect(itemLink({ href: '/wishes/4', external: false }, '')).toBe('/wishes/4');
		expect(itemLink({ href: '/wishes/4', external: false }, '/audioarr')).toBe(
			'/audioarr/wishes/4'
		);
	});

	it('leaves the address in the other app as it is', () => {
		expect(itemLink({ href: 'https://films.example/titles/7', external: true }, '/audioarr')).toBe(
			'https://films.example/titles/7'
		);
	});
});

describe('appName', () => {
	it('names the apps as they write themselves', () => {
		expect(appName('audioarr')).toBe('AudioARR');
		expect(appName('filmarr')).toBe('Filmarr');
	});
});
