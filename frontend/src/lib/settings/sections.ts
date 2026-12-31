/** What the settings pages show for each section. Field names follow the API. */
import type { MessageKey } from '#lib/i18n/translate.ts';
import type { FieldDef, SectionDef } from './form';

const pathMappings = 'settings.field.pathMappings' as const;

export const general: SectionDef = {
	section: 'general',
	title: 'settings.general.title',
	fields: [
		{
			name: 'default_language',
			kind: 'select',
			label: 'settings.general.language',
			help: 'settings.general.languageHelp',
			options: [
				{ value: 'de', label: 'settings.language.de' },
				{ value: 'en', label: 'settings.language.en' }
			]
		},
		{
			name: 'fallback_language',
			kind: 'select',
			label: 'settings.general.fallbackLanguage',
			help: 'settings.general.fallbackLanguageHelp',
			options: [
				{ value: 'none', label: 'settings.general.fallbackNone' },
				{ value: 'de', label: 'settings.language.de' },
				{ value: 'en', label: 'settings.language.en' }
			]
		}
	]
};

export const library: SectionDef = {
	section: 'library',
	title: 'settings.library.title',
	description: 'settings.library.description',
	fields: [
		{
			name: 'root',
			kind: 'text',
			label: 'settings.library.root',
			help: 'settings.library.rootHelp',
			placeholder: '/data/books'
		},
		{
			name: 'series_folder_template',
			kind: 'template',
			label: 'settings.library.seriesTemplate',
			help: 'settings.library.seriesTemplateHelp'
		},
		{
			name: 'standalone_folder_template',
			kind: 'template',
			label: 'settings.library.standaloneTemplate',
			help: 'settings.library.standaloneTemplateHelp'
		},
		{
			name: 'single_file_template',
			kind: 'template',
			label: 'settings.library.singleFileTemplate',
			help: 'settings.library.singleFileTemplateHelp'
		},
		{
			name: 'multi_file_template',
			kind: 'template',
			label: 'settings.library.multiFileTemplate',
			help: 'settings.library.multiFileTemplateHelp'
		},
		{
			name: 'transfer_mode',
			kind: 'select',
			label: 'settings.library.transferMode',
			help: 'settings.library.transferModeHelp',
			options: [
				{ value: 'hardlink', label: 'settings.library.transferHardlink' },
				{ value: 'copy', label: 'settings.library.transferCopy' }
			]
		},
		{
			name: 'folder_mode',
			kind: 'text',
			label: 'settings.library.folderMode',
			help: 'settings.library.folderModeHelp',
			placeholder: '775'
		},
		{
			name: 'file_mode',
			kind: 'text',
			label: 'settings.library.fileMode',
			help: 'settings.library.fileModeHelp',
			placeholder: '664'
		},
		{
			name: 'auto_match',
			kind: 'toggle',
			label: 'settings.library.autoMatch',
			help: 'settings.library.autoMatchHelp'
		},
		{
			name: 'trash_days',
			kind: 'number',
			label: 'settings.library.trashDays',
			help: 'settings.library.trashDaysHelp',
			min: 0,
			max: 3650
		},
		{
			name: 'auto_sort_new',
			kind: 'toggle',
			label: 'settings.library.autoSortNew',
			help: 'settings.library.autoSortNewHelp'
		},
		{
			name: 'chapters_auto_repair',
			kind: 'toggle',
			label: 'settings.library.chaptersAutoRepair',
			help: 'settings.library.chaptersAutoRepairHelp'
		}
	]
};

export const prowlarr: SectionDef = {
	section: 'prowlarr',
	title: 'settings.prowlarr.title',
	description: 'settings.prowlarr.description',
	test: 'prowlarr',
	fields: [
		{
			name: 'url',
			kind: 'url',
			label: 'settings.field.url',
			placeholder: 'http://prowlarr:9696'
		},
		{
			name: 'api_key',
			kind: 'secret',
			sentTo: ['url'],
			label: 'settings.field.apiKey',
			help: 'settings.prowlarr.apiKeyHelp'
		},
		{
			name: 'indexer_id',
			kind: 'indexer',
			label: 'settings.prowlarr.indexer',
			help: 'settings.prowlarr.indexerHelp'
		},
		{
			name: 'usenet',
			kind: 'toggle',
			label: 'settings.prowlarr.usenet',
			help: 'settings.prowlarr.usenetHelp'
		}
	]
};

export const qbittorrent: SectionDef = {
	section: 'qbittorrent',
	title: 'settings.qbittorrent.title',
	description: 'settings.qbittorrent.description',
	test: 'qbittorrent',
	fields: [
		{
			name: 'url',
			kind: 'url',
			label: 'settings.field.url',
			placeholder: 'http://qbittorrent:8080'
		},
		{
			name: 'api_key',
			kind: 'secret',
			sentTo: ['url'],
			label: 'settings.field.apiKey',
			help: 'settings.qbittorrent.credentialsHelp'
		},
		{ name: 'username', kind: 'text', label: 'settings.field.username' },
		{ name: 'password', kind: 'secret', sentTo: ['url'], label: 'settings.field.password' },
		{
			name: 'category',
			kind: 'text',
			label: 'settings.qbittorrent.category',
			help: 'settings.qbittorrent.categoryHelp'
		},
		{
			name: 'save_path',
			kind: 'text',
			label: 'settings.qbittorrent.savePath',
			help: 'settings.qbittorrent.savePathHelp'
		},
		{
			name: 'path_mappings',
			kind: 'paths',
			label: pathMappings,
			help: 'settings.qbittorrent.pathMappingsHelp'
		}
	]
};

export const sabnzbd: SectionDef = {
	section: 'sabnzbd',
	title: 'settings.sabnzbd.title',
	description: 'settings.sabnzbd.description',
	test: 'sabnzbd',
	fields: [
		{
			name: 'url',
			kind: 'url',
			label: 'settings.field.url',
			placeholder: 'http://sabnzbd:8080'
		},
		{
			name: 'api_key',
			kind: 'secret',
			sentTo: ['url'],
			label: 'settings.field.apiKey',
			help: 'settings.sabnzbd.apiKeyHelp'
		},
		{
			name: 'category',
			kind: 'text',
			label: 'settings.qbittorrent.category',
			help: 'settings.sabnzbd.categoryHelp'
		},
		{
			name: 'save_path',
			kind: 'text',
			label: 'settings.qbittorrent.savePath',
			help: 'settings.sabnzbd.savePathHelp'
		},
		{
			name: 'path_mappings',
			kind: 'paths',
			label: pathMappings,
			help: 'settings.sabnzbd.pathMappingsHelp'
		},
		{
			name: 'remove_after_import',
			kind: 'toggle',
			label: 'settings.sabnzbd.removeAfterImport',
			help: 'settings.sabnzbd.removeAfterImportHelp'
		}
	]
};

export const audiobookshelf: SectionDef = {
	section: 'audiobookshelf',
	title: 'settings.audiobookshelf.title',
	description: 'settings.audiobookshelf.description',
	test: 'audiobookshelf',
	fields: [
		{
			name: 'url',
			kind: 'url',
			label: 'settings.audiobookshelf.url',
			help: 'settings.audiobookshelf.urlHelp',
			placeholder: 'http://audiobookshelf:13378'
		},
		{
			name: 'public_url',
			kind: 'url',
			label: 'settings.audiobookshelf.publicUrl',
			help: 'settings.audiobookshelf.publicUrlHelp',
			placeholder: 'https://abs.example.org'
		},
		{
			name: 'token',
			kind: 'secret',
			sentTo: ['url'],
			label: 'settings.field.token',
			help: 'settings.audiobookshelf.tokenHelp'
		},
		{
			name: 'library_id',
			kind: 'library',
			label: 'settings.audiobookshelf.library',
			help: 'settings.audiobookshelf.libraryHelp'
		},
		{
			name: 'path_mappings',
			kind: 'paths',
			label: pathMappings,
			help: 'settings.audiobookshelf.pathMappingsHelp'
		},
		{
			name: 'match_after_import',
			kind: 'toggle',
			label: 'settings.audiobookshelf.matchAfterImport',
			help: 'settings.audiobookshelf.matchAfterImportHelp'
		},
		{
			name: 'tag_requesters',
			kind: 'toggle',
			label: 'settings.audiobookshelf.tagRequesters',
			help: 'settings.audiobookshelf.tagRequestersHelp'
		},
		{
			name: 'requester_tag',
			kind: 'template',
			label: 'settings.audiobookshelf.requesterTag',
			help: 'settings.audiobookshelf.requesterTagHelp',
			placeholder: 'Angefragt von {name}',
			when: { field: 'tag_requesters', equals: true }
		},
		{
			name: 'only_own_books',
			kind: 'toggle',
			label: 'settings.audiobookshelf.onlyOwnBooks',
			help: 'settings.audiobookshelf.onlyOwnBooksHelp',
			when: { field: 'tag_requesters', equals: true }
		}
	]
};

export const filmarr: SectionDef = {
	section: 'filmarr',
	title: 'settings.filmarr.title',
	description: 'settings.filmarr.description',
	test: 'filmarr',
	fields: [
		{
			name: 'url',
			kind: 'url',
			label: 'settings.field.url',
			help: 'settings.filmarr.urlHelp',
			placeholder: 'http://filmarr:8586'
		},
		{
			name: 'api_key',
			kind: 'secret',
			sentTo: ['url'],
			label: 'settings.field.apiKey',
			help: 'settings.filmarr.apiKeyHelp'
		},
		{
			name: 'public_url',
			kind: 'url',
			label: 'settings.filmarr.publicUrl',
			help: 'settings.filmarr.publicUrlHelp',
			placeholder: 'https://requests.example.com'
		},
		{
			name: 'share_settings',
			kind: 'toggle',
			label: 'settings.filmarr.share',
			help: 'settings.filmarr.shareHelp'
		},
		{
			name: 'films_in_suggestions',
			kind: 'toggle',
			label: 'settings.filmarr.films',
			help: 'settings.filmarr.filmsHelp'
		}
	]
};

/** The switch of the page "Gesamtübersicht" (docs/gesamtuebersicht.md). */
export const dashboard: SectionDef = {
	section: 'dashboard',
	title: 'settings.dashboard.title',
	description: 'settings.dashboard.description',
	fields: [
		{
			name: 'enabled',
			kind: 'toggle',
			label: 'settings.dashboard.enabled',
			help: 'settings.dashboard.enabledHelp'
		},
		{
			name: 'new_days',
			kind: 'number',
			label: 'settings.dashboard.newDays',
			help: 'settings.dashboard.newDaysHelp',
			min: 1,
			max: 60,
			when: { field: 'enabled', equals: true }
		}
	]
};

/** The switch of the search across the settings of both apps (docs/einstellungen.md). */
export const settingsSearch: SectionDef = {
	section: 'settings_search',
	title: 'settingsSearch.switch.title',
	description: 'settingsSearch.switch.description',
	fields: [
		{
			name: 'other_app',
			kind: 'toggle',
			label: 'settingsSearch.switch.otherApp',
			help: 'settingsSearch.switch.otherAppHelp'
		}
	]
};

/** The hint that a newer release is out (docs/updates.md). */
export const updates: SectionDef = {
	section: 'updates',
	title: 'settings.updates.title',
	description: 'settings.updates.description',
	test: 'updates',
	fields: [
		{
			name: 'enabled',
			kind: 'toggle',
			label: 'settings.updates.enabled',
			help: 'settings.updates.enabledHelp'
		},
		{
			name: 'github_token',
			kind: 'secret',
			label: 'settings.updates.token',
			help: 'settings.updates.tokenHelp',
			when: { field: 'enabled', equals: true }
		}
	]
};

export const hardcover: SectionDef = {
	section: 'hardcover',
	title: 'settings.hardcover.title',
	description: 'settings.hardcover.description',
	test: 'hardcover',
	fields: [
		{ name: 'enabled', kind: 'toggle', label: 'settings.field.enabled' },
		{
			name: 'token',
			kind: 'secret',
			label: 'settings.field.token',
			help: 'settings.hardcover.tokenHelp'
		}
	]
};

/** AI providers in the order of the select; `none` comes first only for the main provider. */
const AI_PROVIDERS = [
	{ value: 'ollama', label: 'settings.ai.providerOllama' },
	{ value: 'ollama_cloud', label: 'settings.ai.providerOllamaCloud' },
	{ value: 'anthropic', label: 'settings.ai.providerAnthropic' },
	{ value: 'gemini', label: 'settings.ai.providerGemini' },
	{ value: 'deepseek', label: 'settings.ai.providerDeepseek' },
	{ value: 'moonshot', label: 'settings.ai.providerMoonshot' },
	{ value: 'qwen', label: 'settings.ai.providerQwen' },
	{ value: 'zai', label: 'settings.ai.providerZai' },
	{ value: 'openrouter', label: 'settings.ai.providerOpenrouter' },
	{ value: 'groq', label: 'settings.ai.providerGroq' },
	{ value: 'mistral', label: 'settings.ai.providerMistral' },
	{ value: 'xai', label: 'settings.ai.providerXai' },
	{ value: 'openai', label: 'settings.ai.providerOpenai' },
	{ value: 'openai_compatible', label: 'settings.ai.providerOpenaiCompatible' }
] as const satisfies readonly { value: string; label: MessageKey }[];

/** OpenAI-compatible providers: one key and one model each (backend `PRESETS`). */
const OPENAI_PRESETS = [
	{ value: 'deepseek', help: 'settings.ai.deepseekApiKeyHelp', placeholder: 'deepseek-chat' },
	{
		value: 'moonshot',
		help: 'settings.ai.moonshotApiKeyHelp',
		placeholder: 'kimi-k2-turbo-preview'
	},
	{ value: 'qwen', help: 'settings.ai.qwenApiKeyHelp', placeholder: 'qwen-plus' },
	{ value: 'zai', help: 'settings.ai.zaiApiKeyHelp', placeholder: 'glm-4.6' },
	{
		value: 'openrouter',
		help: 'settings.ai.openrouterApiKeyHelp',
		placeholder: 'deepseek/deepseek-chat'
	},
	{ value: 'groq', help: 'settings.ai.groqApiKeyHelp', placeholder: 'llama-3.3-70b-versatile' },
	{ value: 'mistral', help: 'settings.ai.mistralApiKeyHelp', placeholder: 'mistral-small-latest' },
	{ value: 'xai', help: 'settings.ai.xaiApiKeyHelp', placeholder: 'grok-4-fast' },
	{ value: 'openai', help: 'settings.ai.openaiApiKeyHelp', placeholder: 'gpt-5-mini' }
] as const satisfies readonly { value: string; help: MessageKey; placeholder: string }[];

const FALLBACKS = 'fallback_providers';

/** Shown for the main provider and for a fallback. */
function forProvider(provider: string): { when: FieldDef['when'] } {
	return { when: { field: 'provider', equals: provider, alsoIn: FALLBACKS } };
}

/** The provider's name above its fields, so a fallback's key is not taken for the main one. */
function heading(provider: (typeof AI_PROVIDERS)[number]['value']): FieldDef {
	const label = AI_PROVIDERS.find((entry) => entry.value === provider)?.label;
	return { name: `heading_${provider}`, kind: 'heading', label, ...forProvider(provider) };
}

function presetFields(): FieldDef[] {
	return OPENAI_PRESETS.flatMap((preset): FieldDef[] => [
		heading(preset.value),
		{
			name: `${preset.value}_api_key`,
			kind: 'secret',
			label: 'settings.field.apiKey',
			help: preset.help,
			...forProvider(preset.value)
		},
		{
			name: `${preset.value}_model`,
			kind: 'model',
			label: 'settings.ai.model',
			help: preset.value === 'openrouter' ? 'settings.ai.openrouterModelHelp' : undefined,
			placeholder: preset.placeholder,
			provider: preset.value,
			...forProvider(preset.value)
		}
	]);
}

export const ai: SectionDef = {
	section: 'ai',
	title: 'settings.ai.title',
	description: 'settings.ai.description',
	test: 'ai',
	testWhen: { field: 'provider', oneOf: AI_PROVIDERS.map((provider) => provider.value) },
	fields: [
		{
			name: 'provider',
			kind: 'select',
			label: 'settings.ai.provider',
			options: [{ value: 'none', label: 'settings.ai.providerNone' }, ...AI_PROVIDERS]
		},
		{
			name: FALLBACKS,
			kind: 'providers',
			label: 'settings.ai.fallbacks',
			help: 'settings.ai.fallbacksHelp',
			options: AI_PROVIDERS,
			maxItems: 3
		},
		heading('ollama'),
		{
			name: 'ollama_url',
			kind: 'url',
			label: 'settings.field.url',
			placeholder: 'http://ollama:11434',
			...forProvider('ollama')
		},
		{
			name: 'ollama_api_key',
			kind: 'secret',
			sentTo: ['ollama_url'],
			label: 'settings.field.apiKey',
			help: 'settings.ai.ollamaApiKeyHelp',
			...forProvider('ollama')
		},
		{
			name: 'ollama_model',
			kind: 'model',
			label: 'settings.ai.model',
			placeholder: 'qwen3:8b',
			provider: 'ollama',
			...forProvider('ollama')
		},
		heading('ollama_cloud'),
		{
			name: 'ollama_cloud_api_key',
			kind: 'secret',
			label: 'settings.field.apiKey',
			help: 'settings.ai.ollamaCloudApiKeyHelp',
			...forProvider('ollama_cloud')
		},
		{
			name: 'ollama_cloud_model',
			kind: 'model',
			label: 'settings.ai.model',
			help: 'settings.ai.cloudModelHelp',
			placeholder: 'gpt-oss:120b',
			provider: 'ollama_cloud',
			...forProvider('ollama_cloud')
		},
		heading('anthropic'),
		{
			name: 'anthropic_api_key',
			kind: 'secret',
			label: 'settings.field.apiKey',
			help: 'settings.ai.anthropicApiKeyHelp',
			...forProvider('anthropic')
		},
		{
			name: 'anthropic_model',
			kind: 'model',
			label: 'settings.ai.model',
			help: 'settings.ai.anthropicModelHelp',
			placeholder: 'claude-opus-5-5',
			provider: 'anthropic',
			...forProvider('anthropic')
		},
		heading('gemini'),
		{
			name: 'gemini_api_key',
			kind: 'secret',
			label: 'settings.field.apiKey',
			help: 'settings.ai.geminiApiKeyHelp',
			...forProvider('gemini')
		},
		{
			name: 'gemini_model',
			kind: 'model',
			label: 'settings.ai.model',
			help: 'settings.ai.geminiModelHelp',
			placeholder: 'gemini-flash-latest',
			provider: 'gemini',
			...forProvider('gemini')
		},
		...presetFields(),
		heading('openai_compatible'),
		{
			name: 'openai_compatible_url',
			kind: 'url',
			label: 'settings.field.url',
			help: 'settings.ai.openaiCompatibleUrlHelp',
			placeholder: 'http://litellm:4000/v1',
			...forProvider('openai_compatible')
		},
		{
			name: 'openai_compatible_api_key',
			kind: 'secret',
			sentTo: ['openai_compatible_url'],
			label: 'settings.field.apiKey',
			help: 'settings.ai.openaiCompatibleApiKeyHelp',
			...forProvider('openai_compatible')
		},
		{
			name: 'openai_compatible_model',
			kind: 'model',
			label: 'settings.ai.model',
			provider: 'openai_compatible',
			...forProvider('openai_compatible')
		},
		{
			name: 'max_tokens_per_day',
			kind: 'number',
			label: 'settings.ai.maxTokensPerDay',
			help: 'settings.ai.maxTokensPerDayHelp',
			min: 1000,
			max: 100000000,
			step: 1000,
			nullable: true
		},
		{
			name: 'max_cost_per_month_usd',
			kind: 'number',
			label: 'settings.ai.maxCostPerMonth',
			help: 'settings.ai.maxCostPerMonthHelp',
			min: 0,
			max: 10000,
			step: 0.5,
			nullable: true
		},
		{
			name: 'max_output_tokens',
			kind: 'number',
			label: 'settings.ai.maxOutputTokens',
			help: 'settings.ai.maxOutputTokensHelp',
			min: 256,
			max: 64000,
			step: 256
		}
	]
};

export const searxng: SectionDef = {
	section: 'searxng',
	title: 'settings.searxng.title',
	description: 'settings.searxng.description',
	test: 'searxng',
	fields: [
		{
			name: 'enabled',
			kind: 'toggle',
			label: 'settings.field.enabled',
			help: 'settings.searxng.enabledHelp'
		},
		{
			name: 'url',
			kind: 'url',
			label: 'settings.field.url',
			help: 'settings.searxng.urlHelp',
			placeholder: 'http://searxng:8080'
		},
		{
			name: 'api_key',
			kind: 'secret',
			sentTo: ['url'],
			label: 'settings.field.apiKey',
			help: 'settings.searxng.apiKeyHelp'
		},
		{
			name: 'max_results',
			kind: 'number',
			label: 'settings.searxng.maxResults',
			help: 'settings.searxng.maxResultsHelp',
			min: 1,
			max: 20,
			step: 1
		},
		{
			name: 'max_pages',
			kind: 'number',
			label: 'settings.searxng.maxPages',
			help: 'settings.searxng.maxPagesHelp',
			min: 0,
			max: 10,
			step: 1
		}
	]
};

/** The row "Für dich von der KI" (UP-27); `rows` of the same section is edited on the start page. */
export const discoverAi: SectionDef = {
	section: 'discover',
	title: 'discover.ai.settingsTitle',
	description: 'discover.ai.settingsDescription',
	fields: [
		{
			name: 'ai_count',
			kind: 'number',
			label: 'discover.ai.count',
			help: 'discover.ai.countHelp',
			min: 4,
			max: 30,
			step: 1
		},
		{
			name: 'ai_background',
			kind: 'toggle',
			label: 'discover.ai.background',
			help: 'discover.ai.backgroundHelp'
		},
		{
			name: 'ai_refresh_days',
			kind: 'number',
			label: 'discover.ai.refreshDays',
			help: 'discover.ai.refreshDaysHelp',
			min: 1,
			max: 90,
			step: 1
		},
		{
			name: 'ai_runs_per_day',
			kind: 'number',
			label: 'discover.ai.runsPerDay',
			help: 'discover.ai.runsPerDayHelp',
			min: 1,
			max: 20,
			step: 1
		},
		{
			name: 'ai_web_search',
			kind: 'toggle',
			label: 'discover.ai.webSearch',
			help: 'discover.ai.webSearchHelp'
		}
	]
};

export const search: SectionDef = {
	section: 'search',
	title: 'settings.search.title',
	description: 'settings.search.description',
	fields: [
		{
			name: 'automatic',
			kind: 'toggle',
			label: 'settings.search.automatic',
			help: 'settings.search.automaticHelp'
		},
		{
			name: 'interval_hours',
			kind: 'number',
			label: 'settings.search.intervalHours',
			help: 'settings.search.intervalHoursHelp',
			min: 1,
			max: 168
		},
		{
			name: 'max_searches_per_hour',
			kind: 'number',
			label: 'settings.search.maxSearchesPerHour',
			help: 'settings.search.maxSearchesPerHourHelp',
			min: 1,
			max: 600
		},
		{
			name: 'min_seeders',
			kind: 'number',
			label: 'settings.search.minSeeders',
			min: 0,
			max: 1000
		},
		{ name: 'prefer_freeleech', kind: 'toggle', label: 'settings.search.preferFreeleech' },
		{
			name: 'freeleech_only',
			kind: 'toggle',
			label: 'settings.search.freeleechOnly',
			help: 'settings.search.freeleechOnlyHelp'
		},
		{
			name: 'preferred_protocol',
			kind: 'select',
			label: 'settings.search.preferredProtocol',
			help: 'settings.search.preferredProtocolHelp',
			options: [
				{ value: 'torrent', label: 'settings.search.protocolTorrent' },
				{ value: 'usenet', label: 'settings.search.protocolUsenet' },
				{ value: 'none', label: 'settings.search.protocolNone' }
			]
		}
	]
};

export const upgrades: SectionDef = {
	section: 'upgrades',
	title: 'settings.upgrades.title',
	description: 'settings.upgrades.description',
	fields: [
		{
			name: 'automatic',
			kind: 'toggle',
			label: 'settings.upgrades.automatic',
			help: 'settings.upgrades.automaticHelp'
		},
		{
			name: 'books_per_day',
			kind: 'number',
			label: 'settings.upgrades.booksPerDay',
			help: 'settings.upgrades.booksPerDayHelp',
			min: 1,
			max: 100
		},
		{
			name: 'recheck_days',
			kind: 'number',
			label: 'settings.upgrades.recheckDays',
			help: 'settings.upgrades.recheckDaysHelp',
			min: 7,
			max: 365
		},
		{
			name: 'only_free',
			kind: 'toggle',
			label: 'settings.upgrades.onlyFree',
			help: 'settings.upgrades.onlyFreeHelp'
		}
	]
};

export const downloads: SectionDef = {
	section: 'downloads',
	title: 'settings.downloads.title',
	description: 'settings.downloads.description',
	fields: [
		{
			name: 'max_grabs_per_day',
			kind: 'number',
			label: 'settings.downloads.maxGrabsPerDay',
			help: 'settings.downloads.maxGrabsPerDayHelp',
			min: 1,
			max: 500
		},
		{
			name: 'min_seed_hours',
			kind: 'number',
			label: 'settings.downloads.minSeedHours',
			help: 'settings.downloads.minSeedHoursHelp',
			min: 0,
			max: 8760
		},
		{
			name: 'seed_ratio_limit',
			kind: 'number',
			label: 'settings.downloads.seedRatioLimit',
			help: 'settings.downloads.seedRatioLimitHelp',
			min: 0,
			step: 0.1,
			nullable: true
		},
		{
			name: 'seed_time_limit_hours',
			kind: 'number',
			label: 'settings.downloads.seedTimeLimitHours',
			help: 'settings.downloads.seedTimeLimitHoursHelp',
			min: 1,
			nullable: true
		},
		{
			name: 'remove_when_done',
			kind: 'toggle',
			label: 'settings.downloads.removeWhenDone',
			help: 'settings.downloads.removeWhenDoneHelp'
		},
		{
			name: 'stalled_hours',
			kind: 'number',
			label: 'settings.downloads.stalledHours',
			help: 'settings.downloads.stalledHoursHelp',
			min: 1,
			max: 720
		},
		{
			name: 'heal_stalled',
			kind: 'toggle',
			label: 'settings.downloads.healStalled',
			help: 'settings.downloads.healStalledHelp'
		},
		{
			name: 'heal_after_hours',
			kind: 'number',
			label: 'settings.downloads.healAfterHours',
			help: 'settings.downloads.healAfterHoursHelp',
			min: 1,
			max: 720,
			when: { field: 'heal_stalled', equals: true }
		}
	]
};

export const myanonamouse: SectionDef = {
	section: 'myanonamouse',
	title: 'settings.mam.title',
	description: 'settings.mam.description',
	test: 'myanonamouse',
	fields: [
		{
			name: 'session_id',
			kind: 'secret',
			label: 'settings.mam.sessionId',
			help: 'settings.mam.sessionIdHelp'
		},
		{
			name: 'proxy_url',
			kind: 'url',
			label: 'settings.mam.proxyUrl',
			help: 'settings.mam.proxyUrlHelp',
			placeholder: 'http://gluetun:8888'
		},
		{
			name: 'keep_seeding',
			kind: 'toggle',
			label: 'settings.mam.keepSeeding',
			help: 'settings.mam.keepSeedingHelp'
		},
		{
			name: 'seed_window_days',
			kind: 'number',
			label: 'settings.mam.seedWindowDays',
			help: 'settings.mam.seedWindowDaysHelp',
			min: 1,
			max: 365
		},
		{
			name: 'unsatisfied_limit',
			kind: 'number',
			label: 'settings.mam.unsatisfiedLimit',
			help: 'settings.mam.unsatisfiedLimitHelp',
			min: 1,
			max: 1000
		},
		{
			name: 'unsatisfied_reserve',
			kind: 'number',
			label: 'settings.mam.unsatisfiedReserve',
			help: 'settings.mam.unsatisfiedReserveHelp',
			min: 0,
			max: 1000
		},
		{
			name: 'min_ratio',
			kind: 'number',
			label: 'settings.mam.minRatio',
			help: 'settings.mam.minRatioHelp',
			min: 0,
			step: 0.1,
			nullable: true
		},
		{
			name: 'wedge_when_ratio_low',
			kind: 'toggle',
			label: 'settings.mam.wedgeWhenRatioLow',
			help: 'settings.mam.wedgeWhenRatioLowHelp'
		},
		{
			name: 'wedge_min_size_mb',
			kind: 'number',
			label: 'settings.mam.wedgeMinSizeMb',
			help: 'settings.mam.wedgeMinSizeMbHelp',
			min: 1,
			nullable: true
		},
		{
			name: 'wedge_reserve',
			kind: 'number',
			label: 'settings.mam.wedgeReserve',
			help: 'settings.mam.wedgeReserveHelp',
			min: 0,
			max: 10_000
		}
	]
};

export const ebooks: SectionDef = {
	section: 'ebooks',
	title: 'settings.ebooks.title',
	description: 'settings.ebooks.description',
	fields: [
		{
			name: 'enabled',
			kind: 'toggle',
			label: 'settings.ebooks.enabled',
			help: 'settings.ebooks.enabledHelp'
		},
		{
			name: 'folder',
			kind: 'text',
			label: 'settings.ebooks.folder',
			help: 'settings.ebooks.folderHelp',
			placeholder: '/data/ebooks'
		},
		{
			name: 'abs_library_id',
			kind: 'library',
			label: 'settings.ebooks.absLibrary',
			help: 'settings.ebooks.absLibraryHelp',
			savedConnection: true
		},
		{
			name: 'portrait_covers',
			kind: 'toggle',
			label: 'settings.ebooks.portraitCovers',
			help: 'settings.ebooks.portraitCoversHelp'
		}
	]
};

export const portal: SectionDef = {
	section: 'portal',
	title: 'settings.portal.title',
	description: 'settings.portal.description',
	fields: [
		{
			name: 'require_approval',
			kind: 'toggle',
			label: 'settings.portal.requireApproval',
			help: 'settings.portal.requireApprovalHelp'
		},
		{
			name: 'auto_approve_sure_match',
			kind: 'toggle',
			label: 'settings.portal.autoApprove',
			help: 'settings.portal.autoApproveHelp'
		},
		{
			name: 'auto_approve_min_match',
			kind: 'number',
			label: 'settings.portal.autoApproveMinMatch',
			help: 'settings.portal.autoApproveMinMatchHelp',
			min: 50,
			max: 100,
			when: { field: 'auto_approve_sure_match', equals: true }
		},
		{
			name: 'ask_automatically',
			kind: 'toggle',
			label: 'settings.portal.askAutomatically',
			help: 'settings.portal.askAutomaticallyHelp'
		},
		{
			name: 'max_open_wishes',
			kind: 'number',
			label: 'settings.portal.maxOpenWishes',
			help: 'settings.portal.maxOpenWishesHelp',
			min: 1,
			max: 10_000,
			nullable: true
		},
		{
			name: 'max_wishes_per_week',
			kind: 'number',
			label: 'settings.portal.maxWishesPerWeek',
			help: 'settings.portal.maxWishesPerWeekHelp',
			min: 1,
			max: 10_000,
			nullable: true
		},
		{
			name: 'app_url',
			kind: 'url',
			label: 'settings.portal.appUrl',
			help: 'settings.portal.appUrlHelp'
		}
	]
};

export const notifications: SectionDef = {
	section: 'notifications',
	title: 'settings.notifications.title',
	description: 'settings.notifications.description',
	fields: [
		{
			name: 'link_url',
			kind: 'url',
			label: 'settings.notifications.linkUrl',
			help: 'settings.notifications.linkUrlHelp',
			placeholder: 'https://audioarr.example.org'
		},
		{ name: 'heading_summary', kind: 'heading', label: 'summary.title' },
		{
			name: 'weekly_summary',
			kind: 'toggle',
			label: 'summary.admin.enable',
			help: 'summary.admin.enableHelp'
		},
		{
			name: 'weekly_summary_day',
			kind: 'select',
			label: 'summary.day',
			when: { field: 'weekly_summary', equals: true },
			options: [
				{ value: 'monday', label: 'summary.day.monday' },
				{ value: 'tuesday', label: 'summary.day.tuesday' },
				{ value: 'wednesday', label: 'summary.day.wednesday' },
				{ value: 'thursday', label: 'summary.day.thursday' },
				{ value: 'friday', label: 'summary.day.friday' },
				{ value: 'saturday', label: 'summary.day.saturday' },
				{ value: 'sunday', label: 'summary.day.sunday' }
			]
		},
		{
			name: 'weekly_summary_time',
			kind: 'text',
			label: 'summary.time',
			help: 'summary.admin.timeHelp',
			placeholder: '08:00',
			when: { field: 'weekly_summary', equals: true }
		}
	]
};

export const adminPush: SectionDef = {
	section: 'admin_push',
	title: 'adminPush.title',
	description: 'adminPush.description',
	fields: [{ name: 'enabled', kind: 'toggle', label: 'adminPush.enabled' }]
};

export const email: SectionDef = {
	section: 'email',
	title: 'settings.email.title',
	description: 'settings.email.description',
	test: 'email',
	fields: [
		{
			name: 'enabled',
			kind: 'toggle',
			label: 'settings.email.enabled',
			help: 'settings.email.enabledHelp'
		},
		{
			name: 'notify_requesters',
			kind: 'toggle',
			label: 'settings.email.notifyRequesters',
			help: 'settings.email.notifyRequestersHelp'
		},
		{ name: 'host', kind: 'text', label: 'settings.email.host', placeholder: 'mail.example.org' },
		{ name: 'port', kind: 'number', label: 'settings.email.port', min: 1, max: 65535 },
		{
			name: 'security',
			kind: 'select',
			label: 'settings.email.security',
			options: [
				{ value: 'starttls', label: 'settings.email.securityStarttls' },
				{ value: 'tls', label: 'settings.email.securityTls' },
				{ value: 'none', label: 'settings.email.securityNone' }
			]
		},
		{
			name: 'username',
			kind: 'text',
			label: 'settings.field.username',
			help: 'settings.email.usernameHelp'
		},
		{
			name: 'password',
			kind: 'secret',
			sentTo: ['host', 'port', 'security'],
			label: 'settings.field.password'
		},
		{
			name: 'sender',
			kind: 'text',
			label: 'settings.email.sender',
			placeholder: 'audioarr@example.org'
		},
		{
			name: 'to',
			kind: 'text',
			label: 'settings.email.to',
			help: 'settings.email.toHelp',
			placeholder: 'admin@example.org'
		}
	]
};

export const matrix: SectionDef = {
	section: 'matrix',
	title: 'settings.matrix.title',
	description: 'settings.matrix.description',
	test: 'matrix',
	fields: [
		{ name: 'enabled', kind: 'toggle', label: 'settings.field.enabled' },
		{
			name: 'homeserver_url',
			kind: 'url',
			label: 'settings.matrix.homeserver',
			placeholder: 'https://matrix.example.org'
		},
		{
			name: 'room',
			kind: 'text',
			label: 'settings.matrix.room',
			help: 'settings.matrix.roomHelp',
			placeholder: '#audioarr:example.org'
		},
		{
			name: 'access_token',
			kind: 'secret',
			sentTo: ['homeserver_url'],
			label: 'settings.matrix.accessToken',
			help: 'settings.matrix.accessTokenHelp'
		}
	]
};

export const ntfy: SectionDef = {
	section: 'ntfy',
	title: 'settings.ntfy.title',
	description: 'settings.ntfy.description',
	test: 'ntfy',
	fields: [
		{ name: 'enabled', kind: 'toggle', label: 'settings.field.enabled' },
		{ name: 'url', kind: 'url', label: 'settings.field.url', placeholder: 'https://ntfy.sh' },
		{ name: 'topic', kind: 'text', label: 'settings.ntfy.topic', placeholder: 'audioarr' },
		{
			name: 'token',
			kind: 'secret',
			sentTo: ['url'],
			label: 'settings.ntfy.token',
			help: 'settings.ntfy.tokenHelp'
		}
	]
};

export const webhook: SectionDef = {
	section: 'webhook',
	title: 'settings.webhook.title',
	description: 'settings.webhook.description',
	test: 'webhook',
	fields: [
		{ name: 'enabled', kind: 'toggle', label: 'settings.field.enabled' },
		{
			name: 'url',
			kind: 'secret',
			label: 'settings.field.url',
			help: 'settings.webhook.urlHelp'
		},
		{
			name: 'format',
			kind: 'select',
			label: 'settings.webhook.format',
			options: [
				{ value: 'json', label: 'settings.webhook.formatJson' },
				{ value: 'discord', label: 'settings.webhook.formatDiscord' }
			]
		}
	]
};

export const m4b: SectionDef = {
	section: 'm4b',
	title: 'settings.m4b.title',
	description: 'settings.m4b.description',
	fields: [
		{
			name: 'engine',
			kind: 'select',
			label: 'settings.m4b.engine',
			help: 'settings.m4b.engineHelp',
			options: [
				{ value: 'audiobookshelf', label: 'settings.m4b.engineAudiobookshelf' },
				{ value: 'ffmpeg', label: 'settings.m4b.engineFfmpeg' }
			]
		},
		{
			name: 'ffmpeg_fallback',
			kind: 'toggle',
			label: 'settings.m4b.ffmpegFallback',
			help: 'settings.m4b.ffmpegFallbackHelp',
			when: { field: 'engine', equals: 'audiobookshelf' }
		},
		{
			name: 'timing',
			kind: 'select',
			label: 'settings.m4b.timing',
			help: 'settings.m4b.timingHelp',
			options: [
				{ value: 'after_import', label: 'settings.m4b.timingAfterImport' },
				{ value: 'after_seeding', label: 'settings.m4b.timingAfterSeeding' },
				{ value: 'manual', label: 'settings.m4b.timingManual' }
			]
		},
		{
			name: 'max_wait_days',
			kind: 'number',
			label: 'settings.m4b.maxWaitDays',
			help: 'settings.m4b.maxWaitDaysHelp',
			min: 1,
			max: 3650,
			nullable: true,
			when: { field: 'timing', equals: 'after_seeding' }
		},
		{
			name: 'always_copy',
			kind: 'toggle',
			label: 'settings.m4b.alwaysCopy',
			help: 'settings.m4b.alwaysCopyHelp',
			when: { field: 'engine', equals: 'audiobookshelf' }
		},
		{
			name: 'review_generic_chapters',
			kind: 'toggle',
			label: 'settings.m4b.reviewChapters',
			help: 'settings.m4b.reviewChaptersHelp'
		},
		{
			name: 'max_hours',
			kind: 'number',
			label: 'settings.m4b.maxHours',
			help: 'settings.m4b.maxHoursHelp',
			min: 1,
			max: 48
		},
		{
			name: 'purge_backups',
			kind: 'toggle',
			label: 'settings.m4b.purgeBackups',
			help: 'settings.m4b.purgeBackupsHelp'
		}
	]
};

/** Chat agent such as Hermes Agent (docs/hermes.md): both directions in one section. */
export const hermes: SectionDef = {
	section: 'hermes',
	title: 'settings.hermes.title',
	description: 'settings.hermes.description',
	test: 'hermes',
	fields: [
		{
			name: 'enabled',
			kind: 'toggle',
			label: 'settings.hermes.enabled',
			help: 'settings.hermes.enabledHelp'
		},
		{
			name: 'user',
			kind: 'text',
			label: 'settings.hermes.user',
			help: 'settings.hermes.userHelp',
			placeholder: 'hermes'
		},
		{ name: 'heading_interventions', kind: 'heading', label: 'settings.hermes.interventions' },
		{
			name: 'admin_tools',
			kind: 'toggle',
			label: 'settings.hermes.adminTools',
			help: 'settings.hermes.adminToolsHelp'
		},
		{
			name: 'deletions',
			kind: 'toggle',
			label: 'settings.hermes.deletions',
			help: 'settings.hermes.deletionsHelp'
		},
		{ name: 'heading_people', kind: 'heading', label: 'settings.hermes.persons' },
		{
			name: 'people',
			kind: 'toggle',
			label: 'settings.hermes.people',
			help: 'settings.hermes.peopleHelp'
		},
		{ name: 'heading_reports', kind: 'heading', label: 'settings.hermes.reports' },
		{
			name: 'webhook_enabled',
			kind: 'toggle',
			label: 'settings.hermes.webhookEnabled',
			help: 'settings.hermes.webhookEnabledHelp'
		},
		{
			name: 'all_requests',
			kind: 'toggle',
			label: 'settings.hermes.allRequests',
			help: 'settings.hermes.allRequestsHelp'
		},
		{
			name: 'webhook_url',
			kind: 'url',
			label: 'settings.hermes.webhookUrl',
			help: 'settings.hermes.webhookUrlHelp',
			placeholder: 'http://hermes:8644/webhooks/audioarr'
		},
		{
			name: 'webhook_secret',
			kind: 'secret',
			label: 'settings.hermes.webhookSecret',
			help: 'settings.hermes.webhookSecretHelp'
		},
		{
			name: 'language',
			kind: 'select',
			label: 'settings.hermes.language',
			help: 'settings.hermes.languageHelp',
			options: [
				{ value: 'de', label: 'settings.language.de' },
				{ value: 'en', label: 'settings.language.en' }
			]
		}
	]
};

/** Whether the page of a book shows the films and series based on it. */
export const adaptations: SectionDef = {
	section: 'adaptations',
	title: 'settings.adaptations.title',
	description: 'settings.adaptations.description',
	fields: [
		{
			name: 'enabled',
			kind: 'toggle',
			label: 'settings.adaptations.enabled',
			help: 'settings.adaptations.enabledHelp'
		}
	]
};
