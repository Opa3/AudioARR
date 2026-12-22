import { describe, expect, it } from 'vitest';
import { contrastWithWhite, cssColor, tintOf, type Rgb } from './tint.ts';

function picture(...colours: [number, number, number][]): number[] {
	return colours.flatMap(([r, g, b]) => [r, g, b, 255]);
}

function times(count: number, colour: [number, number, number]): [number, number, number][] {
	return Array.from({ length: count }, () => colour);
}

function hue(tint: Rgb | null): 'red' | 'green' | 'blue' | 'none' {
	if (!tint) return 'none';
	const { r, g, b } = tint;
	if (r >= g && r >= b) return 'red';
	return g >= b ? 'green' : 'blue';
}

describe('tintOf', () => {
	it('keeps the hue of the picture', () => {
		expect(hue(tintOf(picture([220, 40, 30])))).toBe('red');
		expect(hue(tintOf(picture([30, 160, 70])))).toBe('green');
		expect(hue(tintOf(picture([40, 80, 210])))).toBe('blue');
	});

	it('is dark enough for white text, whatever the picture', () => {
		const pictures = [
			picture([255, 235, 59]),
			picture([0, 255, 255]),
			picture([250, 250, 210], [255, 200, 0]),
			picture([255, 180, 220]),
			picture([40, 12, 12])
		];
		for (const pixels of pictures) {
			const tint = tintOf(pixels);
			expect(tint).not.toBeNull();
			expect(contrastWithWhite(tint as Rgb)).toBeGreaterThanOrEqual(7);
		}
	});

	it('lets the colourful part decide, not the white or black around it', () => {
		const tint = tintOf(picture([255, 255, 255], [255, 255, 255], [0, 0, 0], [200, 30, 30]));
		expect(hue(tint)).toBe('red');
	});

	it('takes the colour that fills the picture, not a small bright spot', () => {
		const tint = tintOf(picture(...times(80, [26, 10, 58]), ...times(12, [250, 220, 20])));
		expect(hue(tint)).toBe('blue');
	});

	it('does not mix two colours, the larger one wins', () => {
		const tint = tintOf(picture(...times(5, [220, 40, 30]), ...times(4, [30, 160, 70])));
		expect(hue(tint)).toBe('red');
		expect(Math.abs((tint as Rgb).g - (tint as Rgb).b)).toBeLessThan(16);
	});

	it('keeps a hue whole that lies on the border of two parts of the colour wheel', () => {
		// 29 and 31 degrees: one colour to the eye, larger together than the green.
		const tint = tintOf(
			picture(...times(3, [230, 126, 20]), ...times(3, [230, 133, 20]), ...times(5, [30, 160, 70]))
		);
		expect(hue(tint)).toBe('red');
	});

	it('gives nothing for a picture without colour', () => {
		expect(tintOf(picture([128, 128, 128], [200, 200, 200]))).toBeNull();
		expect(tintOf(picture(...times(99, [240, 240, 240]), [200, 30, 30]))).toBeNull();
		expect(tintOf([])).toBeNull();
	});

	it('leaves out transparent pixels', () => {
		const tint = tintOf([0, 0, 255, 0, 210, 40, 40, 255]);
		expect(hue(tint)).toBe('red');
	});

	it('keeps the quieter text of a stage readable on every tint', () => {
		// layout.css: on a stage (.on-cover) --fg-muted is --on-stage, white at 86 %, which hints
		// such as "Öffnet die App Audiobookshelf." use. AA asks 4.5:1 for small text.
		for (let degrees = 0; degrees < 360; degrees += 3) {
			for (const [saturation, lightness] of [
				[1, 0.5],
				[0.5, 0.75],
				[0.35, 0.3]
			]) {
				const tint = tintOf(picture(fromHsl(degrees, saturation, lightness))) as Rgb;
				expect(contrast(over(WHITE, 0.86, tint), tint)).toBeGreaterThanOrEqual(4.5);
			}
		}
	});
});

const WHITE: Rgb = { r: 255, g: 255, b: 255 };

/** A colour of the wheel as RGB bytes. */
function fromHsl(degrees: number, saturation: number, lightness: number): [number, number, number] {
	const amount = saturation * Math.min(lightness, 1 - lightness);
	const channel = (n: number) => {
		const k = (n + degrees / 30) % 12;
		return Math.round((lightness - amount * Math.max(-1, Math.min(k - 3, 9 - k, 1))) * 255);
	};
	return [channel(0), channel(8), channel(4)];
}

/** `colour` at `alpha` over `ground`, as the browser paints it. */
function over(colour: Rgb, alpha: number, ground: Rgb): Rgb {
	const mix = (top: number, below: number) => Math.round(alpha * top + (1 - alpha) * below);
	return { r: mix(colour.r, ground.r), g: mix(colour.g, ground.g), b: mix(colour.b, ground.b) };
}

function luminance({ r, g, b }: Rgb): number {
	const linear = (value: number) => {
		const unit = value / 255;
		return unit <= 0.03928 ? unit / 12.92 : ((unit + 0.055) / 1.055) ** 2.4;
	};
	return 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b);
}

function contrast(one: Rgb, other: Rgb): number {
	const [light, dark] = [luminance(one), luminance(other)].sort((a, b) => b - a);
	return (light + 0.05) / (dark + 0.05);
}

describe('cssColor', () => {
	it('writes the colour for a style', () => {
		expect(cssColor({ r: 103, g: 43, b: 27 })).toBe('rgb(103 43 27)');
	});
});
