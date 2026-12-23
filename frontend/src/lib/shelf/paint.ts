import { fromHsl, luminance, toHsl, type Rgb } from '#lib/discover/tint.ts';

/*
 * The colour of a book's spine, read from its cover (docs/portal.md): the colour most of the
 * picture has, white and black included, because a real spine carries on the ground of its
 * cover. Letters stand on it light or dark, whichever is easier to read.
 */

export interface Paint {
	ground: Rgb;
	/** The letters on it: `--spine-fg` or `--spine-ink` of `routes/layout.css`. */
	letters: 'light' | 'dark';
}

/** The letters of a spine as colours: the tokens `--spine-fg` and `--spine-ink`. */
export const LETTERS: Readonly<Record<Paint['letters'], Rgb>> = {
	light: { r: 0xfd, g: 0xf6, b: 0xea },
	dark: { r: 0x1d, g: 0x17, b: 0x12 }
};

/** The letters reach at least this contrast (WCAG AA for normal text). */
const MIN_CONTRAST = 4.5;
/** Colours closer than this (in RGB) are one colour to the eye. */
const REACH = 52;
/** From this strength it is a colour of its own rather than white, grey or black. */
const MIN_CHROMA = 0.035;
/** Never as dark as the room, never as bright as a lamp. */
const LIGHTNESS = { min: 0.2, max: 0.87 } as const;

export function contrast(one: Rgb, other: Rgb): number {
	const [light, dark] = [luminance(one), luminance(other)].sort((a, b) => b - a);
	return (light + 0.05) / (dark + 0.05);
}

interface Point extends Rgb {
	weight: number;
}

/** The pixels of a square picture; its left edge, where the spine begins, counts double. */
function pointsOf(pixels: ArrayLike<number>): Point[] {
	const across = Math.max(1, Math.round(Math.sqrt(pixels.length / 4)));
	const points: Point[] = [];
	for (let index = 0; index + 3 < pixels.length; index += 4) {
		if (pixels[index + 3] < 128) continue;
		const point = { r: pixels[index], g: pixels[index + 1], b: pixels[index + 2] };
		const chroma =
			(Math.max(point.r, point.g, point.b) - Math.min(point.r, point.g, point.b)) / 255;
		const edge = (index / 4) % across < across / 4 ? 2 : 1;
		points.push({ ...point, weight: edge * (1 + chroma) });
	}
	return points;
}

function near(one: Rgb, other: Rgb): boolean {
	return (one.r - other.r) ** 2 + (one.g - other.g) ** 2 + (one.b - other.b) ** 2 < REACH ** 2;
}

/** The colour that has the most of the picture around it: no mixture of two. */
function mainColour(points: readonly Point[]): Rgb {
	let best: Rgb = points[0];
	let most = 0;
	for (let index = 0; index < points.length; index += 3) {
		const centre = points[index];
		let weight = 0;
		for (const point of points) if (near(centre, point)) weight += point.weight;
		if (weight > most) [best, most] = [centre, weight];
	}
	const sum = { r: 0, g: 0, b: 0 };
	for (const point of points) {
		if (!near(best, point)) continue;
		sum.r += point.r * point.weight;
		sum.g += point.g * point.weight;
		sum.b += point.b * point.weight;
	}
	return { r: sum.r / most, g: sum.g / most, b: sum.b / most };
}

/** How strong a colour can be at this lightness: nothing at black and white, all in between. */
function room(lightness: number): number {
	return 1 - Math.abs(2 * lightness - 1);
}

/** The spine for a picture given as RGBA bytes; `null` when there is nothing to see in it. */
export function paintOf(pixels: ArrayLike<number>): Paint | null {
	const points = pointsOf(pixels);
	if (points.length === 0) return null;
	const [hue, saturation, bright] = toHsl(mainColour(points));
	const chroma = saturation * room(bright);
	let lightness = Math.min(LIGHTNESS.max, Math.max(LIGHTNESS.min, bright));
	// White, grey and black take the warmth of paper and leather. A colour that had to leave the
	// far end of the scale does not get louder there: half its share, half its strength.
	const colour = () =>
		chroma < MIN_CHROMA
			? fromHsl(34, 0.06 + lightness / 4, lightness)
			: fromHsl(
					hue,
					Math.min(saturation, Math.sqrt((saturation * chroma) / room(lightness))),
					lightness
				);

	let ground = colour();
	const letters =
		contrast(ground, LETTERS.light) >= contrast(ground, LETTERS.dark) ? 'light' : 'dark';
	while (contrast(ground, LETTERS[letters]) < MIN_CONTRAST) {
		lightness += letters === 'light' ? -0.01 : 0.01;
		ground = colour();
	}
	return { ground, letters };
}
