import { describe, expect, it } from 'vitest';
import {
	changesFrom,
	errorFor,
	extraFields,
	initialState,
	isVisible,
	localErrors,
	offersTest,
	type FieldDef,
	type FormState,
	type Saved
} from './form';
import { ai, audiobookshelf, downloads, portal, prowlarr, qbittorrent, search } from './sections';

const savedQbittorrent = {
	url: 'http://qbittorrent:8080',
	username: 'admin',
	password_set: true,
	api_key_set: false,
	category: 'audioarr',
	save_path: '',
	path_mappings: [{ remote: '/downloads', local: '/data/downloads/torrents' }]
};

describe('settings form', () => {
	it('starts without changes', () => {
		const state = initialState(savedQbittorrent, qbittorrent.fields);

		expect(changesFrom(savedQbittorrent, state, qbittorrent.fields)).toEqual({});
		expect(state.secrets).toEqual({ api_key: '', password: '' });
	});

	it('sends only changed fields', () => {
		const state = initialState(savedQbittorrent, qbittorrent.fields);
		state.text.category = 'hoerbuecher';
		state.paths.path_mappings[0].local = '/data/torrents';

		expect(changesFrom(savedQbittorrent, state, qbittorrent.fields)).toEqual({
			category: 'hoerbuecher',
			path_mappings: [{ remote: '/downloads', local: '/data/torrents' }]
		});
	});

	it('leaves secrets out unless typed or removed', () => {
		const state = initialState(savedQbittorrent, qbittorrent.fields);
		state.secrets.api_key = '   ';
		expect(changesFrom(savedQbittorrent, state, qbittorrent.fields)).toEqual({});

		state.secrets.api_key = 'new-key';
		state.removed.password = true;
		expect(changesFrom(savedQbittorrent, state, qbittorrent.fields)).toEqual({
			api_key: 'new-key',
			password: null
		});
	});

	it('does not remove a secret that is not stored', () => {
		const state = initialState(savedQbittorrent, qbittorrent.fields);
		state.removed.api_key = true;

		expect(changesFrom(savedQbittorrent, state, qbittorrent.fields)).toEqual({});
	});

	it('drops empty path mapping rows', () => {
		const state = initialState(savedQbittorrent, qbittorrent.fields);
		state.paths.path_mappings.push({ remote: ' ', local: '' });
		expect(changesFrom(savedQbittorrent, state, qbittorrent.fields)).toEqual({});

		state.paths.path_mappings.splice(0, 1);
		expect(changesFrom(savedQbittorrent, state, qbittorrent.fields)).toEqual({
			path_mappings: []
		});
	});

	it('shows fields the UI does not know yet', () => {
		const saved = {
			url: '',
			token_set: false,
			library_id: '',
			path_mappings: [],
			match_after_import: true,
			public_url: '',
			tag_requesters: true,
			requester_tag: 'Angefragt von {name}',
			only_own_books: false,
			scan_after_import: true,
			folder_mode: 'copy',
			webhook_secret_set: true,
			retries: 3
		};

		const extras = extraFields(saved, audiobookshelf.fields);

		expect(extras).toEqual([
			{ name: 'scan_after_import', kind: 'toggle' },
			{ name: 'folder_mode', kind: 'text' },
			{ name: 'webhook_secret', kind: 'secret' },
			{ name: 'retries', kind: 'number' }
		] satisfies FieldDef[]);
		const state = initialState(saved, [...audiobookshelf.fields, ...extras]);
		state.flags.scan_after_import = false;
		state.numbers.retries = 5;
		expect(changesFrom(saved, state, [...audiobookshelf.fields, ...extras])).toEqual({
			scan_after_import: false,
			retries: 5
		});
	});

	it('sends numbers, and null for an emptied limit', () => {
		const saved = {
			max_grabs_per_day: 20,
			min_seed_hours: 72,
			seed_ratio_limit: 2.5,
			seed_time_limit_hours: null,
			remove_when_done: false,
			stalled_hours: 24,
			heal_stalled: false,
			heal_after_hours: 48
		};
		const state = initialState(saved, downloads.fields);
		expect(state.numbers.seed_time_limit_hours).toBeNull();
		expect(changesFrom(saved, state, downloads.fields)).toEqual({});

		state.numbers.seed_ratio_limit = null;
		state.numbers.min_seed_hours = 96;
		expect(changesFrom(saved, state, downloads.fields)).toEqual({
			seed_ratio_limit: null,
			min_seed_hours: 96
		});
	});

	it('checks addresses and number limits before sending', () => {
		const state = initialState({ url: 'prowlarr:9696', api_key_set: false }, prowlarr.fields);
		expect(localErrors(state, prowlarr.fields)).toEqual({ url: { key: 'settings.error.url' } });

		const numbers = initialState(
			{ interval_hours: 6, max_searches_per_hour: 30, min_seeders: 1 },
			search.fields
		);
		numbers.numbers.interval_hours = 0;
		numbers.numbers.max_searches_per_hour = null;
		numbers.numbers.min_seeders = 5000;
		expect(localErrors(numbers, search.fields)).toEqual({
			interval_hours: { key: 'settings.error.min', params: { min: 1 } },
			max_searches_per_hour: { key: 'settings.error.required' },
			min_seeders: { key: 'settings.error.max', params: { max: 1000 } }
		});

		const limits = initialState({ seed_ratio_limit: null }, downloads.fields);
		expect(localErrors(limits, downloads.fields)).not.toHaveProperty('seed_ratio_limit');
	});

	it('asks for a stored secret again when the address leads to another server', () => {
		const saved = { url: 'http://prowlarr:9696', api_key_set: true };
		const errorsFor = (change: (state: FormState) => void, from: Saved = saved) => {
			const state = initialState(from, prowlarr.fields);
			change(state);
			return localErrors(state, prowlarr.fields, from);
		};
		const again = { api_key: { key: 'settings.error.secretAgain' } };

		expect(errorsFor((state) => (state.text.url = 'http://other:9696'))).toEqual(again);
		expect(errorsFor((state) => (state.text.url = 'https://prowlarr:9696'))).toEqual(again);
		// The same server, no server, a new secret, none any more, or none before.
		expect(errorsFor((state) => (state.text.url = 'http://PROWLARR:9696/indexer/'))).toEqual({});
		expect(errorsFor((state) => (state.text.url = ''))).toEqual({});
		for (const change of [{ secrets: { api_key: 'new' } }, { removed: { api_key: true } }]) {
			expect(
				errorsFor((state) => Object.assign(state, change, { text: { url: 'http://other:9696' } }))
			).toEqual({});
		}
		const none = { ...saved, api_key_set: false };
		expect(errorsFor((state) => (state.text.url = 'http://other:9696'), none)).toEqual({});
	});

	it('shows the threshold only while requests may be approved by themselves', () => {
		const saved = {
			require_approval: true,
			auto_approve_sure_match: false,
			auto_approve_min_match: 100,
			ask_automatically: true,
			max_open_wishes: 20,
			max_wishes_per_week: 10,
			app_url: ''
		};
		const state = initialState(saved, portal.fields);
		const visible = () =>
			portal.fields.filter((field) => isVisible(field, state)).map((f) => f.name);

		expect(visible()).not.toContain('auto_approve_min_match');

		state.flags.auto_approve_sure_match = true;
		state.numbers.auto_approve_min_match = 40;
		expect(visible()).toContain('auto_approve_min_match');
		expect(localErrors(state, portal.fields)).toEqual({
			auto_approve_min_match: { key: 'settings.error.min', params: { min: 50 } }
		});

		state.numbers.auto_approve_min_match = 80;
		expect(changesFrom(saved, state, portal.fields)).toEqual({
			auto_approve_sure_match: true,
			auto_approve_min_match: 80
		});
	});

	it('shows provider fields only for the chosen provider', () => {
		const state = initialState({ provider: 'ollama' }, ai.fields);
		const visible = ai.fields.filter((field) => isVisible(field, state)).map((f) => f.name);

		const limits = ['max_tokens_per_day', 'max_cost_per_month_usd', 'max_output_tokens'];
		expect(visible).toEqual([
			'provider',
			'fallback_providers',
			'heading_ollama',
			'ollama_url',
			'ollama_api_key',
			'ollama_model',
			...limits
		]);

		state.text.provider = 'ollama_cloud';
		expect(ai.fields.filter((field) => isVisible(field, state)).map((f) => f.name)).toEqual([
			'provider',
			'fallback_providers',
			'heading_ollama_cloud',
			'ollama_cloud_api_key',
			'ollama_cloud_model',
			...limits
		]);

		state.text.provider = 'anthropic';
		expect(ai.fields.filter((field) => isVisible(field, state)).map((f) => f.name)).toEqual([
			'provider',
			'fallback_providers',
			'heading_anthropic',
			'anthropic_api_key',
			'anthropic_model',
			...limits
		]);

		state.text.provider = 'gemini';
		expect(ai.fields.filter((field) => isVisible(field, state)).map((f) => f.name)).toEqual([
			'provider',
			'fallback_providers',
			'heading_gemini',
			'gemini_api_key',
			'gemini_model',
			...limits
		]);
	});

	it('shows the fields of fallback providers and sends only the chosen ones', () => {
		const saved = { provider: 'gemini', fallback_providers: ['deepseek'] };
		const state = initialState(saved, ai.fields);
		const visible = () => ai.fields.filter((f) => isVisible(f, state)).map((f) => f.name);

		expect(state.lists.fallback_providers).toEqual(['deepseek', '', '']);
		expect(visible()).toContain('deepseek_api_key');
		expect(visible()).toContain('deepseek_model');
		expect(visible()).not.toContain('groq_api_key');
		expect(changesFrom(saved, state, ai.fields)).not.toHaveProperty('fallback_providers');

		state.lists.fallback_providers = ['', 'groq', 'groq'];
		expect(visible()).toContain('groq_model');
		expect(visible()).not.toContain('deepseek_api_key');
		expect(changesFrom(saved, state, ai.fields).fallback_providers).toEqual(['groq']);

		const model = ai.fields.find((f) => f.name === 'groq_model');
		expect(model?.provider).toBe('groq');
	});

	it('offers the AI test only for providers that have one', () => {
		const state = initialState({ provider: 'none' }, ai.fields);
		expect(offersTest(ai, state)).toBe(false);
		state.text.provider = 'ollama_cloud';
		expect(offersTest(ai, state)).toBe(true);
		state.text.provider = 'anthropic';
		expect(offersTest(ai, state)).toBe(true);
		state.text.provider = 'gemini';
		expect(offersTest(ai, state)).toBe(true);
		expect(offersTest(prowlarr, initialState({}, prowlarr.fields))).toBe(true);
	});

	it('finds errors of nested fields and drops the pydantic prefix', () => {
		const errors = {
			url: 'Value error, must start with http:// or https://',
			'path_mappings.0.remote': 'Field required'
		};

		expect(errorFor(errors, 'url')).toBe('must start with http:// or https://');
		expect(errorFor(errors, 'path_mappings')).toBe('Field required');
		expect(errorFor(errors, 'path')).toBeUndefined();
	});
});
