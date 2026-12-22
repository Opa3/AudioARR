import { sampleHref } from '#lib/api/discover.ts';

/**
 * The sample of an edition (docs/entdecken.md): a few minutes of the recording, to hear the
 * narrator before requesting. One player for the whole app, so starting a sample stops the
 * one that plays; every "Hörprobe" button shows its part of it.
 */

/** What a button shows for its edition. */
export type SampleState = 'idle' | 'loading' | 'playing' | 'paused' | 'failed';

/** The part of an audio element the player uses. Tests put a fake here. */
export interface SampleAudio {
	src: string;
	preload: string;
	currentTime: number;
	readonly duration: number;
	readonly paused: boolean;
	readonly readyState: number;
	play(): Promise<void>;
	pause(): void;
	load(): void;
	removeAttribute(name: string): void;
	addEventListener(type: string, listener: () => void): void;
}

/** `HTMLMediaElement.HAVE_FUTURE_DATA`: enough is loaded to play on. */
const CAN_PLAY = 3;
const EVENTS = [
	'play',
	'playing',
	'waiting',
	'pause',
	'timeupdate',
	'durationchange',
	'seeked'
] as const;

export class SamplePlayer {
	/** The edition whose sample is loaded, playing or paused. */
	asin = $state<string | null>(null);
	/** Seconds played. */
	position = $state(0);
	/** Seconds the sample runs; 0 until the browser knows. */
	duration = $state(0);
	#phase = $state<'loading' | 'playing' | 'paused'>('paused');
	/** The edition whose sample did not play at the last try. */
	#failed = $state<string | null>(null);
	#audio: SampleAudio | null = null;
	readonly #create: () => SampleAudio;

	constructor(create: () => SampleAudio = () => new Audio()) {
		this.#create = create;
	}

	stateOf(asin: string): SampleState {
		if (this.asin === asin) return this.#phase;
		return this.#failed === asin ? 'failed' : 'idle';
	}

	/** Play the sample of `asin`, or pause it if it plays. Another sample stops. */
	toggle(asin: string): void {
		const audio = this.#element();
		if (this.asin !== asin) {
			audio.pause();
			this.asin = asin;
			this.position = 0;
			this.duration = 0;
			audio.src = sampleHref(asin);
		}
		this.#failed = null;
		if (audio.paused) {
			// Rejected with an AbortError when paused or replaced before it started: no failure.
			// A sample that does not load also sends `error`, but not in every browser.
			audio.play().catch((cause: unknown) => {
				if ((cause as { name?: string } | null)?.name !== 'AbortError') this.#fail(asin);
			});
		} else {
			audio.pause();
		}
		this.#sync();
	}

	/** Let go of the sample of `asin` (its page is left); of any sample without `asin`. */
	stop(asin?: string): void {
		if (asin === undefined || this.#failed === asin) this.#failed = null;
		if (this.asin === null || !this.#audio) return;
		if (asin !== undefined && this.asin !== asin) return;
		this.asin = null;
		this.#audio.pause();
		// Without this the browser keeps loading the rest of the file.
		this.#audio.removeAttribute('src');
		this.#audio.load();
		this.#sync();
	}

	#element(): SampleAudio {
		if (this.#audio) return this.#audio;
		const audio = this.#create();
		audio.preload = 'auto';
		for (const event of EVENTS) audio.addEventListener(event, this.#sync);
		audio.addEventListener('ended', () => {
			// Ready to play from the start again.
			audio.currentTime = 0;
			this.#sync();
		});
		audio.addEventListener('error', () => {
			if (this.asin !== null) this.#fail(this.asin);
		});
		this.#audio = audio;
		return audio;
	}

	/** Read the state from the element: events of a sample just replaced arrive late. */
	readonly #sync = (): void => {
		const audio = this.#audio;
		if (!audio || this.asin === null) {
			this.#phase = 'paused';
			this.position = 0;
			this.duration = 0;
			return;
		}
		this.position = audio.currentTime;
		this.duration = Number.isFinite(audio.duration) ? audio.duration : 0;
		this.#phase = audio.paused ? 'paused' : audio.readyState < CAN_PLAY ? 'loading' : 'playing';
	};

	#fail(asin: string): void {
		if (this.asin !== asin) return;
		this.stop(asin);
		this.#failed = asin;
	}
}

export const samples = new SamplePlayer();

/** `75.4` → `1:15`. */
export function clock(seconds: number): string {
	const whole = Math.max(0, Math.floor(seconds));
	return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`;
}
