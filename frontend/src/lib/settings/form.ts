/**
 * Form state for one settings section, kept apart from the Svelte components so it can be
 * tested on its own.
 *
 * Values are held per kind (text, number, switch, path list, secret) so every input binds to a value of
 * the right type. `changesFrom` compares them with what the API returned and yields only the
 * fields that differ: that is what a save or a connection test sends.
 */
import type {
	PathMapping,
	SectionChanges,
	SectionName,
	TestableSection
} from '#lib/api/settings.ts';
import type { MessageKey } from '#lib/i18n/translate.ts';

export type FieldKind =
	| 'text'
	| 'url'
	| 'template'
	| 'select'
	| 'library'
	| 'model'
	| 'indexer'
	| 'number'
	| 'toggle'
	| 'secret'
	| 'paths'
	| 'providers'
	| 'heading';

export interface FieldDef {
	/** Field name in the API. */
	name: string;
	kind: FieldKind;
	/** Without a label the field name is shown (fields the UI does not know yet). */
	label?: MessageKey;
	help?: MessageKey;
	placeholder?: string;
	options?: readonly { value: string; label: MessageKey }[];
	/** Number fields: limits as in the backend, and whether empty (`null`) means "no limit". */
	min?: number;
	max?: number;
	step?: number;
	nullable?: boolean;
	/**
	 * Show the field only while another field has this value (a switch: `true` or `false`), or
	 * while the list field `alsoIn` holds it (the key of a fallback AI provider).
	 */
	when?: { field: string; equals: string | boolean; alsoIn?: string };
	/** Library fields outside Audiobookshelf's own section: they ask over its saved connection. */
	savedConnection?: boolean;
	/**
	 * Secret fields: the fields with the server the secret is sent to, the address first. A stored
	 * secret stays with its server, for another one it has to be typed again.
	 */
	sentTo?: readonly string[];
	/** Model fields: the AI provider whose models they list. */
	provider?: string;
	/** `providers` fields: how many entries at most. `heading`: no value, only `label`. */
	maxItems?: number;
}

export interface SectionDef {
	section: SectionName;
	title: MessageKey;
	description?: MessageKey;
	/** Offer a connection test. */
	test?: TestableSection;
	/** Offer the test only while a field has one of these values. */
	testWhen?: { field: string; oneOf: readonly string[] };
	fields: readonly FieldDef[];
}

export interface FormState {
	text: Record<string, string>;
	/** `null` while the field is empty. */
	numbers: Record<string, number | null>;
	flags: Record<string, boolean>;
	paths: Record<string, PathMapping[]>;
	/** Ordered choices (`providers`), one entry per slot; empty slots are `''`. */
	lists: Record<string, string[]>;
	/** Newly typed secrets. Empty: keep the stored one. */
	secrets: Record<string, string>;
	/** Stored secrets to remove on save. */
	removed: Record<string, boolean>;
}

/** Section values as the API returns them. */
export type Saved = Readonly<Record<string, unknown>>;

/** Any section from the API, read field by field. */
export function asSaved(section: object): Saved {
	return section as Saved;
}

const TEXT_KINDS: ReadonlySet<FieldKind> = new Set([
	'text',
	'url',
	'template',
	'select',
	'library',
	'model',
	'indexer'
]);

export function isTextKind(kind: FieldKind): boolean {
	return TEXT_KINDS.has(kind);
}

export function initialState(saved: Saved, fields: readonly FieldDef[]): FormState {
	const state: FormState = {
		text: {},
		numbers: {},
		flags: {},
		paths: {},
		lists: {},
		secrets: {},
		removed: {}
	};
	for (const field of fields) {
		const value = saved[field.name];
		if (isTextKind(field.kind)) state.text[field.name] = typeof value === 'string' ? value : '';
		else if (field.kind === 'number')
			state.numbers[field.name] = typeof value === 'number' ? value : null;
		else if (field.kind === 'toggle') state.flags[field.name] = value === true;
		else if (field.kind === 'paths') state.paths[field.name] = copyMappings(value);
		else if (field.kind === 'providers') {
			const chosen = Array.isArray(value) ? value.map(String) : [];
			const slots = field.maxItems ?? chosen.length;
			state.lists[field.name] = Array.from({ length: slots }, (_, i) => chosen[i] ?? '');
		} else if (field.kind === 'secret') {
			state.secrets[field.name] = '';
			state.removed[field.name] = false;
		}
	}
	return state;
}

/** Only what differs from the saved values. Rows of a path list with both sides empty are dropped. */
export function changesFrom(
	saved: Saved,
	state: FormState,
	fields: readonly FieldDef[]
): SectionChanges {
	const changes: SectionChanges = {};
	for (const field of fields) {
		const name = field.name;
		if (isTextKind(field.kind)) {
			if (name in state.text && state.text[name] !== saved[name]) changes[name] = state.text[name];
		} else if (field.kind === 'number') {
			if (name in state.numbers && state.numbers[name] !== saved[name]) {
				changes[name] = state.numbers[name];
			}
		} else if (field.kind === 'toggle') {
			if (name in state.flags && state.flags[name] !== saved[name])
				changes[name] = state.flags[name];
		} else if (field.kind === 'providers') {
			const chosen = filledSlots(state.lists[name] ?? []);
			const before = Array.isArray(saved[name]) ? (saved[name] as unknown[]).map(String) : [];
			if (JSON.stringify(chosen) !== JSON.stringify(before)) changes[name] = chosen;
		} else if (field.kind === 'paths') {
			const rows = (state.paths[name] ?? []).filter((row) => row.remote.trim() || row.local.trim());
			if (JSON.stringify(rows) !== JSON.stringify(copyMappings(saved[name]))) {
				changes[name] = rows.map((row) => ({ remote: row.remote, local: row.local }));
			}
		} else if (field.kind === 'secret') {
			const typed = state.secrets[name]?.trim() ?? '';
			if (state.removed[name] && saved[`${name}_set`] === true) changes[name] = null;
			else if (typed) changes[name] = state.secrets[name];
		}
	}
	return changes;
}

/**
 * Fields the API returns that the UI has no definition for yet, so a field added in the backend
 * is editable right away. Text, numbers, switches and secrets; lists are skipped.
 */
export function extraFields(saved: Saved, fields: readonly FieldDef[]): FieldDef[] {
	const known = new Set<string>();
	for (const field of fields) {
		known.add(field.name);
		if (field.kind === 'secret') known.add(`${field.name}_set`);
	}
	const extras: FieldDef[] = [];
	for (const [key, value] of Object.entries(saved)) {
		if (known.has(key)) continue;
		if (key.endsWith('_set') && typeof value === 'boolean') {
			const name = key.slice(0, -'_set'.length);
			if (!known.has(name)) extras.push({ name, kind: 'secret' });
		} else if (typeof value === 'string') {
			extras.push({ name: key, kind: 'text' });
		} else if (typeof value === 'number') {
			extras.push({ name: key, kind: 'number' });
		} else if (typeof value === 'boolean') {
			extras.push({ name: key, kind: 'toggle' });
		}
	}
	return extras;
}

export interface LocalError {
	key: MessageKey;
	params?: Record<string, string | number>;
}

/**
 * Checks the browser can do before sending, so the most common mistakes get a translated
 * message. The backend checks everything again; its messages are English.
 */
export function localErrors(
	state: FormState,
	fields: readonly FieldDef[],
	saved: Saved = {}
): Record<string, LocalError> {
	const errors: Record<string, LocalError> = {};
	for (const field of fields) {
		if (!isVisible(field, state)) continue;
		if (field.kind === 'url') {
			const value = state.text[field.name]?.trim() ?? '';
			if (value && !/^https?:\/\//i.test(value)) errors[field.name] = { key: 'settings.error.url' };
		} else if (field.kind === 'number') {
			const value = state.numbers[field.name];
			if (value === null || value === undefined || Number.isNaN(value)) {
				if (!field.nullable) errors[field.name] = { key: 'settings.error.required' };
			} else if (field.min !== undefined && value < field.min) {
				errors[field.name] = { key: 'settings.error.min', params: { min: field.min } };
			} else if (field.max !== undefined && value > field.max) {
				errors[field.name] = { key: 'settings.error.max', params: { max: field.max } };
			}
		} else if (needsSecretAgain(field, state, saved)) {
			errors[field.name] = { key: 'settings.error.secretAgain' };
		}
	}
	return errors;
}

/** The address now leads to another server than the one the stored secret was entered for. */
export function needsSecretAgain(field: FieldDef, state: FormState, saved: Saved): boolean {
	if (field.kind !== 'secret' || !field.sentTo || saved[`${field.name}_set`] !== true) return false;
	if (state.removed[field.name] || state.secrets[field.name]?.trim()) return false;
	const now = (name: string): unknown => state.text[name]?.trim() ?? state.numbers[name];
	if (!now(field.sentTo[0])) return false;
	return field.sentTo.some((name) => serverOf(now(name)) !== serverOf(saved[name]));
}

/** Scheme, host and port of an address; other values (a host name, a port) as they are. */
function serverOf(value: unknown): unknown {
	if (typeof value !== 'string' || !URL.canParse(value)) return value;
	const { protocol, origin } = new URL(value);
	return /^https?:$/.test(protocol) ? origin : value;
}

export function isVisible(field: FieldDef, state: FormState): boolean {
	const when = field.when;
	if (!when) return true;
	const { equals } = when;
	if (typeof equals === 'boolean') return state.flags[when.field] === equals;
	if (state.text[when.field] === equals) return true;
	return when.alsoIn !== undefined && filledSlots(state.lists[when.alsoIn] ?? []).includes(equals);
}

/** The chosen entries of a `providers` field, in order, each once. */
export function filledSlots(slots: readonly string[]): string[] {
	const chosen: string[] = [];
	for (const slot of slots) if (slot && !chosen.includes(slot)) chosen.push(slot);
	return chosen;
}

export function offersTest(def: SectionDef, state: FormState): boolean {
	if (!def.test) return false;
	return !def.testWhen || def.testWhen.oneOf.includes(state.text[def.testWhen.field] ?? '');
}

/** The first error for a field or anything inside it (`path_mappings.0.remote`). */
export function errorFor(errors: Record<string, string>, name: string): string | undefined {
	if (name in errors) return cleanMessage(errors[name]);
	const nested = Object.keys(errors).find((key) => key.startsWith(`${name}.`));
	return nested === undefined ? undefined : cleanMessage(errors[nested]);
}

/** Pydantic prefixes custom checks with "Value error, ", which says nothing to a reader. */
function cleanMessage(message: string): string {
	return message.replace(/^Value error, /, '');
}

function copyMappings(value: unknown): PathMapping[] {
	if (!Array.isArray(value)) return [];
	return value
		.filter((row): row is PathMapping => typeof row === 'object' && row !== null)
		.map((row) => ({ remote: String(row.remote ?? ''), local: String(row.local ?? '') }));
}
