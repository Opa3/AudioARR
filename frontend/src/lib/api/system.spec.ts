import { describe, expect, it } from 'vitest';
import { isPackageFile, uploadHeaders } from './system';

describe('uploads of backups and move packages', () => {
	it('sends name and password percent-encoded, so any character survives a header', () => {
		const file = new File(['x'], 'Umzug März.audioarr');

		const headers = uploadHeaders(file, 'Grüße & 100% sicher');

		expect(headers['Content-Type']).toBe('application/octet-stream');
		expect(decodeURIComponent(headers['X-Backup-Filename'])).toBe('Umzug März.audioarr');
		expect(decodeURIComponent(headers['X-Backup-Password'])).toBe('Grüße & 100% sicher');
		expect(headers['X-Backup-Password']).toMatch(/^[\x21-\x7e]+$/);
	});

	it('sends no password header without a password', () => {
		expect(uploadHeaders(new File(['x'], 'a.tar'), null)).not.toHaveProperty('X-Backup-Password');
	});

	it('asks for a password unless the file is a plain backup archive', () => {
		expect(isPackageFile(null)).toBe(false);
		expect(isPackageFile(new File(['x'], 'audioarr-backup-20261119-manual.TAR'))).toBe(false);
		expect(isPackageFile(new File(['x'], 'audioarr-umzug-20261119.audioarr'))).toBe(true);
		expect(isPackageFile(new File(['x'], 'umbenannt.bin'))).toBe(true);
	});
});
