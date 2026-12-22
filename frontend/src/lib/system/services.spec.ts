import { describe, expect, it } from 'vitest';
import type { CheckStatus, HealthCheck, ServiceMessage, ServiceReport } from '#lib/api/system.ts';
import { isServiceCheck, reportView, splitChecks, worstStatus } from './services.ts';

function check(name: string, status: CheckStatus = 'ok'): HealthCheck {
	return { name, status, message: '', link: null, version: null, checked_at: null };
}

function message(level: ServiceMessage['level']): ServiceMessage {
	return { level, message: level, wiki_url: null, at: null };
}

function report(
	kind: ServiceReport['kind'],
	messages: ServiceMessage[] = [],
	error: string | null = null
): ServiceReport {
	return { kind, name: kind, link: null, error, messages };
}

describe('splitChecks', () => {
	it('puts the services in their own order and leaves the rest as it came', () => {
		const split = splitChecks([
			check('database'),
			check('prowlarr'),
			check('tools'),
			check('audiobookshelf'),
			check('filmarr'),
			check('myanonamouse'),
			check('backups')
		]);

		expect(split.services.map((entry) => entry.name)).toEqual([
			'audiobookshelf',
			'prowlarr',
			'myanonamouse',
			'filmarr'
		]);
		expect(split.own.map((entry) => entry.name)).toEqual(['database', 'tools', 'backups']);
	});

	it('knows which checks are services', () => {
		expect(isServiceCheck('sabnzbd')).toBe(true);
		expect(isServiceCheck('jobs')).toBe(false);
		expect(isServiceCheck('unknown')).toBe(false);
	});
});

describe('worstStatus', () => {
	it('is the worst of the checks and ignores what is not set up', () => {
		expect(worstStatus([])).toBe('ok');
		expect(worstStatus([check('a', 'skipped'), check('b')])).toBe('ok');
		expect(worstStatus([check('a'), check('b', 'warning'), check('c', 'skipped')])).toBe('warning');
		expect(worstStatus([check('a', 'warning'), check('b', 'error')])).toBe('error');
	});
});

describe('reportView', () => {
	it('lists the services with something to say first, the worst on top', () => {
		const view = reportView([
			report('qbittorrent'),
			report('sabnzbd', [message('notice')]),
			report('prowlarr', [message('warning'), message('error')])
		]);

		expect(view.speaking.map((entry) => entry.kind)).toEqual(['prowlarr', 'sabnzbd']);
		expect(view.quiet.map((entry) => entry.kind)).toEqual(['qbittorrent']);
	});

	it('puts a service that could not be asked before all others', () => {
		const view = reportView([
			report('sabnzbd', [message('error')]),
			report('prowlarr', [], 'Prowlarr: not reachable')
		]);

		expect(view.speaking.map((entry) => entry.kind)).toEqual(['prowlarr', 'sabnzbd']);
		expect(view.quiet).toEqual([]);
	});
});
