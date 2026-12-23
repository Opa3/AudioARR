import { appAllows } from '#lib/api/auth.ts';
import {
	defaultPalette,
	isPalette,
	PALETTE_COLOURS,
	type Palette,
	type Scheme
} from '#lib/palettes.ts';
import { readStored, writeStored } from '#lib/storage.ts';

export const themes = ['system', 'light', 'dark'] as const;
export type Theme = (typeof themes)[number];
/** The request app lists its default first (prototype: Dunkel, Hell, Wie mein Gerät). */
export const appThemes: readonly Theme[] = ['dark', 'light', 'system'];

/** The request app under /app, or the admin area around it. */
export type Area = 'app' | 'admin';

// The same keys and the same rules are in the inline script of app.html, before the first paint.
const STORAGE_KEY = 'audioarr.theme';
const PALETTE_KEY = 'audioarr.palette';
const LOOK_KEY = 'audioarr.look';
/** The ground (`--surface`) of the shelf look in layout.css. */
const SHELF_BAR = '#131110';

/**
 * The look of the request app: the one it always had, or the bookshelf (docs/portal.md). The
 * shelf brings its own dark colours, whatever theme and colour theme say.
 */
export const looks = ['classic', 'shelf'] as const;
export type Look = (typeof looks)[number];

function isLook(value: unknown): value is Look {
	return typeof value === 'string' && (looks as readonly string[]).includes(value);
}

/** The colour of the browser's bar per theme: the ground (`--surface`) of layout.css. */
const BAR: Record<Scheme, Record<Area, string>> = {
	light: { app: '#f6f4ef', admin: '#f5f4ef' },
	dark: { app: '#141516', admin: '#141516' }
};

/**
 * The colour of the browser's bar for a `theme-color` tag: the ground of the theme that applies,
 * or with the device's choice the one of the scheme the tag stands for (its `media`). The colour
 * themes have the same ground in both areas, Graphit's request app a shade of its own.
 */
export function barColour(value: Theme, colours: Palette, area: Area, media: string): string {
	const scheme: Scheme = value === 'system' ? (media.includes('dark') ? 'dark' : 'light') : value;
	return colours === defaultPalette ? BAR[scheme][area] : PALETTE_COLOURS[colours][scheme].surface;
}

function isTheme(value: unknown): value is Theme {
	return typeof value === 'string' && (themes as readonly string[]).includes(value);
}

export function areaOf(pathname: string): Area {
	return appAllows(pathname) ? 'app' : 'admin';
}

/**
 * What applies: the stored choice, "Wie mein Gerät" (`system`) included, in both areas. Someone
 * who never chose gets dark in the request app, and the device's choice in the admin area.
 */
export function themeFor(stored: string | null, area: Area): Theme {
	if (isTheme(stored)) return stored;
	return area === 'app' ? 'dark' : 'system';
}

const stored = readStored(STORAGE_KEY);
let saved = $state<Theme | null>(isTheme(stored) ? stored : null);
const storedPalette = readStored(PALETTE_KEY);
let savedPalette = $state<Palette | null>(isPalette(storedPalette) ? storedPalette : null);
const storedLook = readStored(LOOK_KEY);
let savedLook = $state<Look | null>(isLook(storedLook) ? storedLook : null);
let area = $state<Area>(typeof location === 'undefined' ? 'admin' : areaOf(location.pathname));

function apply(): void {
	if (typeof document === 'undefined') return;
	const root = document.documentElement;
	const value = themeFor(saved, area);
	const colours = savedPalette ?? defaultPalette;
	root.dataset.area = area;
	if (value === 'system') delete root.dataset.theme;
	else root.dataset.theme = value;
	if (colours === defaultPalette) delete root.dataset.palette;
	else root.dataset.palette = colours;
	const shelf = area === 'app' && savedLook === 'shelf';
	if (shelf) root.dataset.look = 'shelf';
	else delete root.dataset.look;
	for (const meta of document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]')) {
		// With the device's choice each tag holds the colour of its own scheme again.
		meta.content = shelf ? SHELF_BAR : barColour(value, colours, area, meta.media);
	}
}

/**
 * A theme chosen in the request app shows at once: for two frames nothing fades from the old
 * colours to the new (`theming` on the root, routes/layout.css; prototype `applyTheme`). So does
 * the device's own switch under "Wie mein Gerät" (`followDevice`). The admin area changes as
 * before.
 */
function withoutFades(change: () => void): void {
	if (
		typeof document === 'undefined' ||
		area !== 'app' ||
		typeof requestAnimationFrame !== 'function'
	) {
		change();
		return;
	}
	const root = document.documentElement;
	root.classList.add('theming');
	change();
	requestAnimationFrame(() => requestAnimationFrame(() => root.classList.remove('theming')));
}

let following = false;

/**
 * Under "Wie mein Gerät" the device switches between light and dark by itself (at sunset, say):
 * the request app changes its colours at once then too, as the prototype does on that change.
 */
function followDevice(): void {
	if (following || typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
		return;
	}
	following = true;
	window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
		if (themeFor(saved, area) === 'system') withoutFades(() => {});
	});
}

/** Told about every choice made here (`adopt` is not one): the account keeps it. */
let onChosen: ((value: Theme) => void) | null = null;
let onPaletteChosen: ((value: Palette) => void) | null = null;

export const theme = {
	/** The theme that applies here: the choice, else the default of the area. */
	get current(): Theme {
		return themeFor(saved, area);
	},
	set current(value: Theme) {
		saved = value;
		writeStored(STORAGE_KEY, value);
		withoutFades(apply);
		onChosen?.(value);
	},
	/** What was chosen, `null`: nothing yet (the default of the area applies). */
	get chosen(): Theme | null {
		return saved;
	},
	/** The choice the account has: shown and kept here like one made here, but not told on. */
	adopt(value: Theme): void {
		if (saved === value) return;
		saved = value;
		writeStored(STORAGE_KEY, value);
		withoutFades(apply);
	},
	/** `listener` hears of every choice made here. */
	onChosen(listener: (value: Theme) => void): void {
		onChosen = listener;
	},
	get area(): Area {
		return area;
	},
	/** The root layout calls this on every page: the default differs between the areas. */
	enter(pathname: string): void {
		const next = areaOf(pathname);
		if (typeof document === 'undefined') return;
		followDevice();
		if (next === area && document.documentElement.dataset.area === next) return;
		area = next;
		apply();
	}
};

/**
 * The colour theme (`palettes.ts`), chosen apart from light or dark and kept the same way: in
 * this browser, and at the account (`onChosen`, `adopt`).
 */
export const palette = {
	/** The colour theme that applies: the choice, else Graphit. */
	get current(): Palette {
		return savedPalette ?? defaultPalette;
	},
	set current(value: Palette) {
		savedPalette = value;
		writeStored(PALETTE_KEY, value);
		withoutFades(apply);
		onPaletteChosen?.(value);
	},
	/** What was chosen, `null`: nothing yet (Graphit applies). */
	get chosen(): Palette | null {
		return savedPalette;
	},
	/** The choice the account has: shown and kept here like one made here, but not told on. */
	adopt(value: Palette): void {
		if (savedPalette === value) return;
		savedPalette = value;
		writeStored(PALETTE_KEY, value);
		withoutFades(apply);
	},
	/** `listener` hears of every choice made here. */
	onChosen(listener: (value: Palette) => void): void {
		onPaletteChosen = listener;
	}
};

let onLookChosen: ((value: Look) => void) | null = null;

/** The look of the request app, chosen and kept like the theme. */
export const look = {
	/** The look that applies in the request app: the choice, else the classic one. */
	get current(): Look {
		return savedLook ?? 'classic';
	},
	set current(value: Look) {
		savedLook = value;
		writeStored(LOOK_KEY, value);
		withoutFades(apply);
		onLookChosen?.(value);
	},
	/** What was chosen, `null`: nothing yet. */
	get chosen(): Look | null {
		return savedLook;
	},
	/** The choice the account has: shown and kept here like one made here, but not told on. */
	adopt(value: Look): void {
		if (savedLook === value) return;
		savedLook = value;
		writeStored(LOOK_KEY, value);
		withoutFades(apply);
	},
	/** `listener` hears of every choice made here. */
	onChosen(listener: (value: Look) => void): void {
		onLookChosen = listener;
	}
};
