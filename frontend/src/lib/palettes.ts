/**
 * The colour themes of the app (routes/layout.css, `data-palette` on the root). Light or dark is
 * a choice of its own (`theme.svelte.ts`): every colour theme has a light and a dark variant, so
 * the two combine freely. Graphit is the look the app always had and is the one without
 * `data-palette`.
 */
export const palettes = [
	'graphit',
	'espresso',
	'hermes',
	'nous',
	'midnight',
	'ember',
	'rose',
	'wald'
] as const;
export type Palette = (typeof palettes)[number];

/** What applies to someone who never chose. */
export const defaultPalette: Palette = 'graphit';

export function isPalette(value: unknown): value is Palette {
	return typeof value === 'string' && (palettes as readonly string[]).includes(value);
}

export type Scheme = 'light' | 'dark';

/**
 * Three colours per theme and scheme, as in routes/layout.css (palettes.spec.ts holds them equal):
 * the ground (`--surface`) is what the browser's bar takes, and all three draw the little preview
 * of a theme in the choice. Graphit's ground is the one of the admin area; the request app's
 * paper differs from it a shade (`theme.svelte.ts` knows both).
 */
export const PALETTE_COLOURS: Record<
	Palette,
	Record<Scheme, { surface: string; accent: string; fg: string }>
> = {
	graphit: {
		light: { surface: '#f5f4ef', accent: '#18191a', fg: '#18191a' },
		dark: { surface: '#141516', accent: '#f1efe9', fg: '#f1efe9' }
	},
	espresso: {
		light: { surface: '#f6eee6', accent: '#7f5539', fg: '#2b1d14' },
		dark: { surface: '#21211f', accent: '#d1b59a', fg: '#efe5d8' }
	},
	hermes: {
		light: { surface: '#f7f0e4', accent: '#0b6460', fg: '#0a2e2e' },
		dark: { surface: '#041c1c', accent: '#ffbd38', fg: '#ffe6cb' }
	},
	nous: {
		light: { surface: '#eaf3fd', accent: '#0053fd', fg: '#101826' },
		dark: { surface: '#0d1117', accent: '#4a84fe', fg: '#e6edf3' }
	},
	midnight: {
		light: { surface: '#f4f1fc', accent: '#5b45d1', fg: '#1b1a3a' },
		dark: { surface: '#08081c', accent: '#8b80e8', fg: '#ddd6ff' }
	},
	ember: {
		light: { surface: '#fbf1e6', accent: '#af450a', fg: '#2a1206' },
		dark: { surface: '#160800', accent: '#d97316', fg: '#ffd8b0' }
	},
	rose: {
		light: { surface: '#fff4f7', accent: '#89023e', fg: '#2a1019' },
		dark: { surface: '#1a0f15', accent: '#f9a8d4', fg: '#ffd4e1' }
	},
	wald: {
		light: { surface: '#f2f5ee', accent: '#3f665c', fg: '#1c2b2f' },
		dark: { surface: '#1d292c', accent: '#84a98c', fg: '#e1e9d8' }
	}
};
