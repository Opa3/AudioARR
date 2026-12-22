import { describe, expect, it } from 'vitest';
import { describeBrowser, keyBytes, pushSupport } from './client';

const env = {
	userAgent: 'Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0',
	standalone: false,
	secure: true,
	hasServiceWorker: true,
	hasPushManager: true
};
const iphone =
	'Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1';

describe('pushSupport', () => {
	it('says yes in a secure browser with push', () => {
		expect(pushSupport(env)).toBe('supported');
	});

	it('needs HTTPS', () => {
		expect(pushSupport({ ...env, secure: false })).toBe('insecure');
	});

	it('needs the installed app on iPhone', () => {
		expect(pushSupport({ ...env, userAgent: iphone })).toBe('needs_install');
		expect(pushSupport({ ...env, userAgent: iphone, standalone: true })).toBe('supported');
	});

	it('says no without the APIs', () => {
		expect(pushSupport({ ...env, hasPushManager: false })).toBe('unsupported');
		expect(pushSupport(null)).toBe('unsupported');
	});
});

describe('describeBrowser', () => {
	it('names browser and system', () => {
		expect(describeBrowser(env.userAgent)).toEqual({ browser: 'Firefox', system: 'Linux' });
		expect(describeBrowser(iphone)).toEqual({ browser: 'Safari', system: 'iPhone' });
		expect(
			describeBrowser(
				'Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Mobile Safari/537.36'
			)
		).toEqual({ browser: 'Chrome', system: 'Android' });
		expect(
			describeBrowser(
				'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36 Edg/140.0.0.0'
			)
		).toEqual({ browser: 'Edge', system: 'Windows' });
	});
});

describe('keyBytes', () => {
	it('decodes base64url without padding', () => {
		const key =
			'BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4';
		const bytes = keyBytes(key);
		expect(bytes.length).toBe(65);
		expect(bytes[0]).toBe(4);
		expect(bytes[64]).toBe(0x0e);
	});
});
