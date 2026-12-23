/**
 * The colour of a cover, as a ground for a card with white text (docs/entdecken.md): the hue
 * that fills most of the picture, made dark enough for white text.
 *
 * Reading the pixels of a picture from another server needs that server's consent (CORS).
 * Where it is missing, or the picture has no colour, the card keeps its neutral ground
 * (token `stage`).
 */

export interface Rgb {
	r: number;
	g: number;
	b: number;
}

/** White text on the ground reaches at least this contrast (WCAG AAA for normal text). */
const MIN_CONTRAST = 7;

function channel(value: number): number {
	const unit = value / 255;
	return unit <= 0.03928 ? unit / 12.92 : ((unit + 0.055) / 1.055) ** 2.4;
}

/** How bright the colour is to the eye, 0 to 1 (WCAG). */
export function luminance({ r, g, b }: Rgb): number {
	return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
}

/** Contrast of white text on the colour, 1 to 21. */
export function contrastWithWhite(colour: Rgb): number {
	return 1.05 / (luminance(colour) + 0.05);
}

/** Hue in degrees, saturation and lightness 0 to 1. */
export function toHsl({ r, g, b }: Rgb): [number, number, number] {
	const [red, green, blue] = [r / 255, g / 255, b / 255];
	const max = Math.max(red, green, blue);
	const min = Math.min(red, green, blue);
	const lightness = (max + min) / 2;
	const spread = max - min;
	if (spread === 0) return [0, 0, lightness];
	const saturation = spread / (1 - Math.abs(2 * lightness - 1));
	let hue: number;
	if (max === red) hue = ((green - blue) / spread) % 6;
	else if (max === green) hue = (blue - red) / spread + 2;
	else hue = (red - green) / spread + 4;
	return [(hue * 60 + 360) % 360, saturation, lightness];
}

export function fromHsl(hue: number, saturation: number, lightness: number): Rgb {
	const chroma = (1 - Math.abs(2 * lightness - 1)) * saturation;
	const part = chroma * (1 - Math.abs(((hue / 60) % 2) - 1));
	const base = lightness - chroma / 2;
	const [red, green, blue] =
		hue < 60
			? [chroma, part, 0]
			: hue < 120
				? [part, chroma, 0]
				: hue < 180
					? [0, chroma, part]
					: hue < 240
						? [0, part, chroma]
						: hue < 300
							? [part, 0, chroma]
							: [chroma, 0, part];
	return {
		r: Math.round((red + base) * 255),
		g: Math.round((green + base) * 255),
		b: Math.round((blue + base) * 255)
	};
}

/** The colour wheel is cut into this many parts to find the hue that fills the picture. */
const PARTS = 12;
/** Below this a pixel counts as grey, black or white and has no say. */
const MIN_CHROMA = 0.08;
/** A picture has a colour when at least this share of its pixels has one. */
const MIN_COLOURFUL = 0.03;

/**
 * The ground for a picture given as RGBA bytes: the hue that fills most of its colourful
 * parts, at a strength that is neither grey nor loud, darkened until white text is easy to
 * read. Two colours are not mixed, the larger one wins. A picture without colour gives `null`.
 */
export function tintOf(pixels: ArrayLike<number>): Rgb | null {
	const parts = Array.from({ length: PARTS }, () => ({ r: 0, g: 0, b: 0, weight: 0 }));
	let seen = 0;
	let colourful = 0;
	for (let index = 0; index + 3 < pixels.length; index += 4) {
		if (pixels[index + 3] < 128) continue;
		seen += 1;
		const pixel = { r: pixels[index], g: pixels[index + 1], b: pixels[index + 2] };
		const [hue, saturation, lightness] = toHsl(pixel);
		const chroma = saturation * (1 - Math.abs(2 * lightness - 1));
		if (chroma < MIN_CHROMA) continue;
		colourful += 1;
		// The root lets a large dark area hold its own against a small bright spot.
		const share = Math.sqrt(chroma);
		const part = parts[Math.floor(hue / (360 / PARTS)) % PARTS];
		part.r += pixel.r * share;
		part.g += pixel.g * share;
		part.b += pixel.b * share;
		part.weight += share;
	}
	if (seen === 0 || colourful / seen < MIN_COLOURFUL) return null;
	// Two neighbouring parts together, so that a hue on their border stays whole.
	let first = parts[0];
	let second = parts[1];
	for (let index = 1; index < PARTS; index += 1) {
		const next = parts[(index + 1) % PARTS];
		if (parts[index].weight + next.weight > first.weight + second.weight) {
			first = parts[index];
			second = next;
		}
	}
	const weight = first.weight + second.weight;
	const [hue, saturation] = toHsl({
		r: (first.r + second.r) / weight,
		g: (first.g + second.g) / weight,
		b: (first.b + second.b) / weight
	});
	const strength = Math.min(0.6, Math.max(0.4, saturation));
	let lightness = 0.28;
	let tint = fromHsl(hue, strength, lightness);
	while (contrastWithWhite(tint) < MIN_CONTRAST && lightness > 0.08) {
		lightness -= 0.01;
		tint = fromHsl(hue, strength, lightness);
	}
	return tint;
}

export function cssColor({ r, g, b }: Rgb): string {
	return `rgb(${r} ${g} ${b})`;
}

const SAMPLE = 24;
const known = new Map<string, Promise<ArrayLike<number> | null>>();

/**
 * The cover at `url`, shrunk to a small square, as RGBA bytes row by row; `null` when the
 * picture cannot be read. Every cover is read once.
 */
export function coverPixels(url: string | null | undefined): Promise<ArrayLike<number> | null> {
	if (!url || typeof document === 'undefined') return Promise.resolve(null);
	let found = known.get(url);
	if (!found) {
		found = new Promise<ArrayLike<number> | null>((resolve) => {
			const image = new Image();
			image.crossOrigin = 'anonymous';
			image.referrerPolicy = 'no-referrer';
			image.decoding = 'async';
			image.onerror = () => resolve(null);
			image.onload = () => {
				try {
					const canvas = document.createElement('canvas');
					canvas.width = SAMPLE;
					canvas.height = SAMPLE;
					const context = canvas.getContext('2d', { willReadFrequently: true });
					if (!context) return resolve(null);
					context.drawImage(image, 0, 0, SAMPLE, SAMPLE);
					resolve(context.getImageData(0, 0, SAMPLE, SAMPLE).data);
				} catch {
					// The server did not allow reading the picture.
					resolve(null);
				}
			};
			image.src = url;
		});
		known.set(url, found);
	}
	return found;
}

/**
 * The ground for the cover at `url` as a CSS colour, or `null` when the picture cannot be read
 * or has no colour.
 */
export async function coverTint(url: string | null | undefined): Promise<string | null> {
	const pixels = await coverPixels(url);
	const tint = pixels && tintOf(pixels);
	return tint ? cssColor(tint) : null;
}
