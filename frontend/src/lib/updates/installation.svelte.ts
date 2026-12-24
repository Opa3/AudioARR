import { ApiError } from '#lib/api/client.ts';
import { problemOf } from '#lib/api/problems.ts';
import { getInstall, installUpdate, withdrawUpdate, type InstallInfo } from '#lib/api/system.ts';
import { isBusy } from './install.ts';

const EVERY = 2_000;
/** A request that nobody took after this long: `arr` does not listen. */
const SLOW_START = 60_000;
/** So long nothing was heard of AudioARR itself. arr gives a new version five minutes. */
const SLOW_RETURN = 12 * 60_000;

/**
 * An update by `arr`, followed from this page: asks, looks every two seconds how far it is, and
 * keeps looking while AudioARR is away, because it is stopped in the middle.
 */
export class Installation {
	info = $state<InstallInfo | null>(null);
	/** An update waits or runs, as far as this page knows. */
	busy = $state(false);
	/** AudioARR does not answer: it is being replaced. */
	away = $state(false);
	/** It takes longer than it should. */
	slow = $state(false);
	/** Asking or taking back did not work: what the server said, or empty for no answer. */
	problem = $state<string | null>(null);

	#asked: string | null = null;
	#timer: ReturnType<typeof setTimeout> | null = null;
	#since = 0;
	#gone = false;
	#reload: () => void;

	constructor(reload: () => void = () => window.location.reload()) {
		this.#reload = reload;
	}

	async load(): Promise<void> {
		try {
			this.#take(await getInstall());
		} catch {
			// No answer means no button; the card says itself that nothing could be asked for.
		}
	}

	async ask(version: string): Promise<void> {
		this.problem = null;
		try {
			const info = await installUpdate(version);
			this.#asked = info.request_id;
			this.#take(info);
		} catch (cause) {
			this.problem = problemOf(cause).message ?? '';
			await this.load(); // somebody else may have asked meanwhile
		}
	}

	async withdraw(): Promise<void> {
		this.problem = null;
		try {
			await withdrawUpdate();
			this.#asked = null;
		} catch {
			// arr has just taken it: the next look says how far it is.
		}
		await this.load();
	}

	stop(): void {
		this.#gone = true;
		if (this.#timer) clearTimeout(this.#timer);
	}

	#take(info: InstallInfo): void {
		const before = this.info;
		const wasBusy = this.busy;
		this.info = info;
		this.away = false;
		this.busy = isBusy(info, this.#asked);
		const moved =
			!wasBusy ||
			before?.request_id !== info.request_id ||
			before?.job?.id !== info.job?.id ||
			before?.job?.step !== info.job?.step;
		if (moved) this.#since = Date.now();
		this.slow = this.busy && info.job?.state !== 'running' && this.#elapsed() > SLOW_START;
		if (this.busy) this.#later();
		// The new version brings its own pages.
		else if (wasBusy && info.job?.state === 'done') this.#reload();
	}

	#elapsed(): number {
		return Date.now() - this.#since;
	}

	#later(): void {
		if (this.#gone) return;
		if (this.#timer) clearTimeout(this.#timer);
		this.#timer = setTimeout(() => void this.#look(), EVERY);
	}

	async #look(): Promise<void> {
		try {
			this.#take(await getInstall());
		} catch (cause) {
			if (cause instanceof ApiError && cause.status === 401) {
				this.#reload(); // back, but the login has ended: the page leads to it
				return;
			}
			if (!this.away) this.#since = Date.now();
			this.away = true;
			this.slow = this.#elapsed() > SLOW_RETURN;
			this.#later();
		}
	}
}
