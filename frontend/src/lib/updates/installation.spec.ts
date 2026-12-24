import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '#lib/api/client.ts';
import type { InstallInfo, InstallJob, InstallStep } from '#lib/api/system.ts';
import { Installation } from './installation.svelte.ts';

const api = vi.hoisted(() => ({
	getInstall: vi.fn(),
	installUpdate: vi.fn(),
	withdrawUpdate: vi.fn()
}));
vi.mock('#lib/api/system.ts', () => api);

function info(change: Partial<InstallInfo> = {}): InstallInfo {
	return { available: true, request_id: null, requested_at: null, job: null, ...change };
}

function at(step: InstallStep, state: InstallJob['state'] = 'running'): InstallInfo {
	const rest = { code: '', detail: '', started_at: null, finished_at: null };
	return info({ job: { id: 'mine', old: '0.16.0', new: '0.17.0', state, step, ...rest } });
}

describe('Installation', () => {
	const reload = vi.fn();
	let installation: Installation;

	/** The answer to the next look, two seconds later. */
	async function look(answer: InstallInfo | Error): Promise<void> {
		if (answer instanceof Error) api.getInstall.mockRejectedValueOnce(answer);
		else api.getInstall.mockResolvedValueOnce(answer);
		await vi.advanceTimersByTimeAsync(2_000);
	}

	beforeEach(() => {
		vi.useFakeTimers();
		vi.resetAllMocks();
		installation = new Installation(reload);
	});

	afterEach(() => {
		installation.stop();
		vi.useRealTimers();
	});

	it('follows an update through the restart and loads the new version', async () => {
		api.installUpdate.mockResolvedValueOnce(info({ request_id: 'mine' }));
		await installation.ask('0.17.0');
		expect(api.installUpdate).toHaveBeenCalledWith('0.17.0');
		expect(installation.busy).toBe(true);

		await look(info()); // arr has it and has said nothing yet
		expect(installation.busy).toBe(true);
		await look(at('backup'));
		await look(new ApiError(null));
		expect(installation.away).toBe(true);
		await look(new ApiError(502));
		await look(at('verify'));
		expect(installation.away).toBe(false);
		expect(reload).not.toHaveBeenCalled();
		await look(at('verify', 'done'));
		expect(reload).toHaveBeenCalledOnce();

		await vi.advanceTimersByTimeAsync(60_000);
		expect(api.getInstall).toHaveBeenCalledTimes(6);
	});

	it('stays on the page when the old version came back', async () => {
		api.getInstall.mockResolvedValueOnce(at('start'));
		await installation.load();
		await look(at('rollback', 'rolled_back'));

		expect(installation.busy).toBe(false);
		expect(installation.info?.job?.state).toBe('rolled_back');
		expect(reload).not.toHaveBeenCalled();
	});

	it('does not load the page anew for an update of long ago', async () => {
		api.getInstall.mockResolvedValueOnce(at('verify', 'done'));
		await installation.load();
		await vi.advanceTimersByTimeAsync(10_000);

		expect(reload).not.toHaveBeenCalled();
		expect(api.getInstall).toHaveBeenCalledOnce();
	});

	it('leads to the login if that has ended meanwhile', async () => {
		api.getInstall.mockResolvedValueOnce(at('verify'));
		await installation.load();
		await look(new ApiError(401));

		expect(reload).toHaveBeenCalledOnce();
	});

	it('says after a minute that nobody took the request, and can take it back', async () => {
		api.installUpdate.mockResolvedValueOnce(info({ request_id: 'mine' }));
		await installation.ask('0.17.0');
		api.getInstall.mockResolvedValue(info({ request_id: 'mine' }));
		await vi.advanceTimersByTimeAsync(58_000);
		expect(installation.slow).toBe(false);
		await vi.advanceTimersByTimeAsync(6_000);
		expect(installation.slow).toBe(true);

		api.withdrawUpdate.mockResolvedValueOnce(undefined);
		api.getInstall.mockResolvedValue(info());
		await installation.withdraw();
		expect(installation.busy).toBe(false);
		expect(installation.slow).toBe(false);
	});

	it('says when AudioARR stays away for too long', async () => {
		api.getInstall.mockResolvedValueOnce(at('start'));
		await installation.load();
		api.getInstall.mockRejectedValue(new ApiError(null));
		await vi.advanceTimersByTimeAsync(11 * 60_000);
		expect(installation.slow).toBe(false);
		await vi.advanceTimersByTimeAsync(2 * 60_000);
		expect(installation.slow).toBe(true);
	});

	it('shows why it could not ask', async () => {
		api.installUpdate.mockRejectedValueOnce(
			new ApiError(409, { detail: 'Ein Update läuft schon' })
		);
		api.getInstall.mockResolvedValueOnce(at('pull'));
		await installation.ask('0.17.0');

		expect(installation.problem).toBe('Ein Update läuft schon');
		expect(installation.busy).toBe(true);
	});

	it('stops looking when the page is left', async () => {
		api.getInstall.mockResolvedValue(at('pull'));
		await installation.load();
		installation.stop();
		await vi.advanceTimersByTimeAsync(10_000);

		expect(api.getInstall).toHaveBeenCalledOnce();
	});
});
