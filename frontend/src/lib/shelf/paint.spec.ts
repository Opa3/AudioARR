import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { fromHsl, toHsl, type Rgb } from '#lib/discover/tint.ts';
import { contrast, LETTERS, paintOf, type Paint } from './paint.ts';

const SIDE = 12;

/** A square picture as RGBA bytes, one colour per pixel. */
function picture(colourAt: (x: number, y: number) => Rgb): number[] {
	return Array.from({ length: SIDE * SIDE }, (_, index) => {
		const { r, g, b } = colourAt(index % SIDE, Math.floor(index / SIDE));
		return [r, g, b, 255];
	}).flat();
}

const plain = (colour: Rgb) => picture(() => colour);
const hueOf = (paint: Paint | null) => toHsl((paint as Paint).ground)[0];

const WHITE: Rgb = { r: 255, g: 255, b: 255 };
const BLACK: Rgb = { r: 0, g: 0, b: 0 };
const ORANGE: Rgb = { r: 217, g: 130, b: 43 };
const BLUE: Rgb = { r: 30, g: 60, b: 120 };

describe('paintOf', () => {
	it('keeps the colour of the cover where it can', () => {
		expect(paintOf(plain(ORANGE))).toEqual({ ground: ORANGE, letters: 'dark' });
		expect(paintOf(plain(BLUE))).toEqual({ ground: BLUE, letters: 'light' });
	});

	it('keeps the letters readable on every colour', () => {
		for (let hue = 0; hue < 360; hue += 10) {
			for (const saturation of [0, 0.15, 0.5, 1]) {
				for (let lightness = 0; lightness <= 1; lightness += 0.05) {
					const { ground, letters } = paintOf(plain(fromHsl(hue, saturation, lightness))) as Paint;
					expect(contrast(ground, LETTERS[letters])).toBeGreaterThanOrEqual(4.5);
				}
			}
		}
	});

	it('takes white and black for what they are, a little softened', () => {
		const white = paintOf(plain(WHITE)) as Paint;
		const black = paintOf(plain(BLACK)) as Paint;

		expect(white.letters).toBe('dark');
		expect(toHsl(white.ground)[2]).toBeCloseTo(0.87, 1);
		expect(black.letters).toBe('light');
		expect(toHsl(black.ground)[2]).toBeCloseTo(0.2, 1);
	});

	it('takes the colour that fills the cover and does not mix two', () => {
		const paint = paintOf(picture((x, y) => (y < 8 ? BLUE : ORANGE)));

		expect(Math.abs(hueOf(paint) - toHsl(BLUE)[0])).toBeLessThan(3);
	});

	it('goes by the left edge, where the spine begins, when two colours share the cover', () => {
		const paint = paintOf(picture((x) => (x < SIDE / 2 ? BLUE : ORANGE)));

		expect(Math.abs(hueOf(paint) - toHsl(BLUE)[0])).toBeLessThan(3);
	});

	it('leaves out transparent pixels and gives nothing for an empty picture', () => {
		const half = plain(BLUE).map((value, index) =>
			index % 4 === 3 && index % 8 === 3 ? 0 : value
		);

		expect(paintOf(half)?.ground).toEqual(BLUE);
		expect(paintOf([])).toBeNull();
		expect(paintOf([1, 2, 3, 0])).toBeNull();
	});

	it('knows the letters as layout.css has them', () => {
		const css = readFileSync(new URL('../../routes/layout.css', import.meta.url), 'utf8');
		const token = (name: string): Rgb => {
			const [, hex] = css.match(new RegExp(`${name}:\\s*#([0-9a-f]{6})`)) ?? [];
			const value = parseInt(hex, 16);
			return { r: value >> 16, g: (value >> 8) & 255, b: value & 255 };
		};

		expect(LETTERS).toEqual({ light: token('--spine-fg'), dark: token('--spine-ink') });
		for (let colour = 1; colour <= 8; colour++) {
			expect(contrast(token(`--spine-${colour}`), LETTERS.light)).toBeGreaterThanOrEqual(4.5);
		}
	});
});
