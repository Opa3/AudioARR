import { describe, expect, it } from 'vitest';
import { ApiError } from '#lib/api/client.ts';
import { translate, type MessageKey, type Params } from '#lib/i18n/translate.ts';
import { NoServiceWorkerError, PushDeniedError } from './client.ts';
import { deviceName, portalPushProblem, portalPushSupportText, pushProblem } from './words.ts';

const t = (key: MessageKey, params?: Params) => translate('de', key, params);

describe('deviceName', () => {
	it('names browser and system', () => {
		expect(
			deviceName('Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0', t)
		).toBe('Firefox auf Linux');
	});
});

describe('pushProblem', () => {
	it('says what blocked push', () => {
		expect(pushProblem(new PushDeniedError(), t)).toBe(t('personal.push.denied'));
		expect(pushProblem(new ApiError(409, { detail: 'Schon angemeldet' }), t)).toBe(
			'Schon angemeldet'
		);
		expect(pushProblem(new Error('push service not available'), t)).toBe(
			'Der Browser konnte sich nicht für Push anmelden (Error: push service not available).'
		);
	});
});

describe('portalPushProblem', () => {
	it('says what to do, never what failed inside', () => {
		expect(portalPushProblem(new PushDeniedError(), t)).toBe(t('portal.push.denied'));
		expect(portalPushProblem(new NoServiceWorkerError(), t)).toBe(t('portal.push.reload'));
		const failed = portalPushProblem(new Error('push service not available'), t);
		expect(failed).toBe('Hat nicht geklappt. Versuch es später noch einmal.');
		expect(portalPushProblem(new ApiError(500, { detail: 'VAPID key missing' }), t)).toBe(failed);
	});
});

describe('portalPushSupportText', () => {
	it('names neither HTTPS nor the service worker', () => {
		for (const locale of ['de', 'en'] as const) {
			for (const key of Object.values(portalPushSupportText)) {
				expect(translate(locale, key)).not.toMatch(/https|service worker|vapid|browser/i);
			}
		}
	});
});
