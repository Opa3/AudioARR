import { describe, expect, it } from 'vitest';
import { clock, SamplePlayer, type SampleAudio } from './sample.svelte.ts';

/** An audio element as far as the player uses it. The test plays the browser. */
class FakeAudio implements SampleAudio {
	src = '';
	preload = '';
	currentTime = 0;
	duration = Number.NaN;
	paused = true;
	readyState = 0;
	loads = 0;
	/** How `play()` ends: with the name of an error, or fine. */
	refuse: string | null = null;
	readonly #listeners = new Map<string, (() => void)[]>();

	play(): Promise<void> {
		if (this.refuse) return Promise.reject(Object.assign(new Error('no'), { name: this.refuse }));
		this.paused = false;
		return Promise.resolve();
	}

	pause(): void {
		this.paused = true;
	}

	load(): void {
		this.loads += 1;
	}

	removeAttribute(name: string): void {
		if (name === 'src') this.src = '';
	}

	addEventListener(type: string, listener: () => void): void {
		this.#listeners.set(type, [...(this.#listeners.get(type) ?? []), listener]);
	}

	emit(type: string): void {
		for (const listener of this.#listeners.get(type) ?? []) listener();
	}

	/** The browser has loaded enough and plays. */
	starts(duration = 300): void {
		this.duration = duration;
		this.readyState = 4;
		this.emit('durationchange');
		this.emit('playing');
	}

	reaches(seconds: number): void {
		this.currentTime = seconds;
		this.emit('timeupdate');
	}
}

function player(): { samples: SamplePlayer; audio: FakeAudio; made: () => number } {
	const audio = new FakeAudio();
	let made = 0;
	const samples = new SamplePlayer(() => {
		made += 1;
		return audio;
	});
	return { samples, audio, made: () => made };
}

const settled = (): Promise<void> => new Promise((resolve) => setTimeout(resolve, 0));

describe('SamplePlayer', () => {
	it('asks AudioARR for the sample only when it is played', () => {
		const { samples, audio, made } = player();

		expect(samples.stateOf('B0RAD00001')).toBe('idle');
		expect(made()).toBe(0);

		samples.toggle('B0RAD00001');

		expect(audio.src).toBe('/api/v1/discover/books/B0RAD00001/sample');
		expect(samples.stateOf('B0RAD00001')).toBe('loading');
		expect(samples.stateOf('B0RAD00002')).toBe('idle');
	});

	it('plays, pauses and goes on where it was', () => {
		const { samples, audio } = player();
		samples.toggle('B0RAD00001');
		audio.starts(300);
		audio.reaches(12.6);

		expect(samples.stateOf('B0RAD00001')).toBe('playing');
		expect([samples.position, samples.duration]).toEqual([12.6, 300]);

		samples.toggle('B0RAD00001');
		audio.emit('pause');
		expect(samples.stateOf('B0RAD00001')).toBe('paused');

		samples.toggle('B0RAD00001');
		audio.emit('playing');
		expect(samples.stateOf('B0RAD00001')).toBe('playing');
		expect(audio.currentTime).toBe(12.6);
	});

	it('waits when the connection is slow', () => {
		const { samples, audio } = player();
		samples.toggle('B0RAD00001');
		audio.starts();

		audio.readyState = 2;
		audio.emit('waiting');

		expect(samples.stateOf('B0RAD00001')).toBe('loading');
	});

	it('stops one sample when another starts', () => {
		const { samples, audio, made } = player();
		samples.toggle('B0RAD00001');
		audio.starts();
		audio.reaches(40);

		samples.toggle('B0RAD0002H');
		// What the browser still says about the first sample arrives late.
		audio.readyState = 0;
		audio.currentTime = 0;
		audio.duration = Number.NaN;
		audio.emit('pause');

		expect(audio.src).toBe('/api/v1/discover/books/B0RAD0002H/sample');
		expect(samples.stateOf('B0RAD00001')).toBe('idle');
		expect(samples.stateOf('B0RAD0002H')).toBe('loading');
		expect([samples.position, samples.duration]).toEqual([0, 0]);
		expect(made()).toBe(1);
	});

	it('is ready to play again after the end', () => {
		const { samples, audio } = player();
		samples.toggle('B0RAD00001');
		audio.starts(300);
		audio.reaches(300);

		audio.paused = true;
		audio.emit('pause');
		audio.emit('ended');

		expect(samples.stateOf('B0RAD00001')).toBe('paused');
		expect(samples.position).toBe(0);
	});

	it('lets go of the sample when its page is left', () => {
		const { samples, audio } = player();
		samples.toggle('B0RAD00001');
		audio.starts();

		samples.stop('B0RAD00002');
		expect(samples.stateOf('B0RAD00001')).toBe('playing');

		samples.stop('B0RAD00001');

		expect(samples.stateOf('B0RAD00001')).toBe('idle');
		expect(audio.paused).toBe(true);
		// The browser stops loading the rest.
		expect([audio.src, audio.loads]).toEqual(['', 1]);
		expect(samples.asin).toBeNull();
	});

	it('says so when the sample does not play, and tries again on the next press', async () => {
		const { samples, audio } = player();
		samples.toggle('B0RAD00001');

		audio.emit('error');

		expect(samples.stateOf('B0RAD00001')).toBe('failed');
		expect(samples.stateOf('B0RAD00002')).toBe('idle');
		expect(audio.src).toBe('');

		audio.refuse = 'NotSupportedError';
		samples.toggle('B0RAD00001');
		expect(samples.stateOf('B0RAD00001')).toBe('paused');
		await settled();
		expect(samples.stateOf('B0RAD00001')).toBe('failed');

		samples.stop('B0RAD00001');
		expect(samples.stateOf('B0RAD00001')).toBe('idle');
	});

	it('does not take a start that was paused in time for a failure', async () => {
		const { samples, audio } = player();
		audio.refuse = 'AbortError';

		samples.toggle('B0RAD00001');
		await settled();

		expect(samples.stateOf('B0RAD00001')).toBe('paused');
	});

	it('ignores the failure of a sample that was replaced meanwhile', async () => {
		const { samples, audio } = player();
		audio.refuse = 'NotSupportedError';
		samples.toggle('B0RAD00001');
		audio.refuse = null;
		samples.toggle('B0RAD00002');

		await settled();

		expect(samples.stateOf('B0RAD00001')).toBe('idle');
		expect(samples.stateOf('B0RAD00002')).toBe('loading');
	});
});

describe('clock', () => {
	it('shows minutes and seconds', () => {
		expect([clock(0), clock(9.9), clock(75.4), clock(600), clock(-3)]).toEqual([
			'0:00',
			'0:09',
			'1:15',
			'10:00',
			'0:00'
		]);
	});
});
