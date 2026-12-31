import { ApiError, apiRequest } from './client';
import type { MessageGroup } from './notifications';

/**
 * Settings as the API returns them. Secrets never come back: `<field>_set` says whether one
 * is stored. The shapes follow backend/src/audioarr/core/settings/schema.py.
 */

export interface PathMapping {
	remote: string;
	local: string;
}

export interface GeneralSettings {
	/** The preferred language. */
	default_language: 'de' | 'en';
	/** Wishes in the preferred language that find nothing take the same work in this one. */
	fallback_language: 'none' | 'de' | 'en';
}

export interface LibrarySettings {
	root: string;
	series_folder_template: string;
	standalone_folder_template: string;
	single_file_template: string;
	multi_file_template: string;
	transfer_mode: 'hardlink' | 'copy';
	/** Octal, e.g. `775`. */
	folder_mode: string;
	file_mode: string;
	/** Link folders without a book on their own when Audible names it for certain. */
	auto_match: boolean;
	/** Move new folders whose place is certain after each reading (UP-25). */
	trash_days: number;
	auto_sort_new: boolean;
	/** Repair chapters that fit exactly after each check (docs/kapitel.md). */
	chapters_auto_repair: boolean;
}

export interface ProwlarrSettings {
	url: string;
	api_key_set: boolean;
	/** MyAnonamouse indexer to search; empty: the one with the best priority. */
	indexer_id: string;
	/** Also search the Usenet indexers of Prowlarr; only while SABnzbd is set up. */
	usenet: boolean;
}

export interface QbittorrentSettings {
	url: string;
	username: string;
	password_set: boolean;
	api_key_set: boolean;
	category: string;
	save_path: string;
	path_mappings: PathMapping[];
}

export interface SabnzbdSettings {
	url: string;
	api_key_set: boolean;
	category: string;
	save_path: string;
	path_mappings: PathMapping[];
	/** After the import: remove the job from SABnzbd and delete its folder. */
	remove_after_import: boolean;
}

export interface AudiobookshelfSettings {
	url: string;
	token_set: boolean;
	library_id: string;
	path_mappings: PathMapping[];
	match_after_import: boolean;
	/** Tag each book with the people who requested it ("Angefragt von anna"). */
	tag_requesters: boolean;
	/** The tag, `{name}` is the login of the person. */
	requester_tag: string;
	/** Linked accounts of people who are not admins see only the books with their tag. */
	only_own_books: boolean;
}

export interface HardcoverSettings {
	enabled: boolean;
	token_set: boolean;
}

/** The sister app for films and series (docs/filmarr.md). */
export interface FilmarrSettings {
	url: string;
	api_key_set: boolean;
	/** Address for links into Filmarr. Empty: `url`. */
	public_url: string;
	/** Let Filmarr fetch the access data for the AI, the channels and the download services. */
	share_settings: boolean;
	/** Let "Für dich von der KI" also go by the films and series a person watched. */
	films_in_suggestions: boolean;
}

/** The shared overview of AudioARR and Filmarr (docs/gesamtuebersicht.md). */
export interface DashboardSettings {
	/** Show the page in the navigation. */
	enabled: boolean;
	/** "Neu" shows what arrived in this many days. */
	new_days: number;
}

/** The search in the settings across both apps (docs/einstellungen.md). */
export interface SettingsSearchSettings {
	/** Also search the settings of the other app and link to the hits there. */
	other_app: boolean;
}

/** The hint that a newer release is out (docs/updates.md). */
export interface UpdatesSettings {
	/** Ask GitHub for the releases and show a hint when a newer one exists. */
	enabled: boolean;
	/** A GitHub token that may read the repository. The value is never returned. */
	github_token_set: boolean;
}

export type AiProviderName =
	| 'none'
	| 'ollama'
	| 'ollama_cloud'
	| 'anthropic'
	| 'gemini'
	| 'deepseek'
	| 'moonshot'
	| 'qwen'
	| 'zai'
	| 'openrouter'
	| 'groq'
	| 'mistral'
	| 'xai'
	| 'openai'
	| 'openai_compatible';

export interface AiSettings {
	provider: AiProviderName;
	/** Asked in this order when `provider` fails; each needs its own key. */
	fallback_providers: AiProviderName[];
	ollama_url: string;
	ollama_api_key_set: boolean;
	ollama_model: string;
	ollama_cloud_api_key_set: boolean;
	ollama_cloud_model: string;
	anthropic_api_key_set: boolean;
	/** Empty: `claude-opus-5-5`. */
	anthropic_model: string;
	gemini_api_key_set: boolean;
	/** Empty: `gemini-flash-latest`. */
	gemini_model: string;
	deepseek_api_key_set: boolean;
	/** Empty: `deepseek-chat`. */
	deepseek_model: string;
	moonshot_api_key_set: boolean;
	moonshot_model: string;
	qwen_api_key_set: boolean;
	qwen_model: string;
	zai_api_key_set: boolean;
	zai_model: string;
	openrouter_api_key_set: boolean;
	openrouter_model: string;
	groq_api_key_set: boolean;
	groq_model: string;
	mistral_api_key_set: boolean;
	mistral_model: string;
	xai_api_key_set: boolean;
	xai_model: string;
	openai_api_key_set: boolean;
	openai_model: string;
	openai_compatible_url: string;
	openai_compatible_api_key_set: boolean;
	openai_compatible_model: string;
	/** Tokens of all calls in 24 hours at most; `null`: no limit. */
	max_tokens_per_day: number | null;
	/** Estimated cost this month at most (Claude API only); `null`: no limit. */
	max_cost_per_month_usd: number | null;
	max_output_tokens: number;
}

export interface SearxngSettings {
	enabled: boolean;
	url: string;
	/** Only for a proxy in front of SearXNG. */
	api_key_set: boolean;
	/** Search results per query that the AI sees. */
	max_results: number;
	/** Web pages the AI may read per task; 0: titles and snippets only. */
	max_pages: number;
}

export interface SearchSettings {
	automatic: boolean;
	interval_hours: number;
	max_searches_per_hour: number;
	min_seeders: number;
	prefer_freeleech: boolean;
	freeleech_only: boolean;
	/** Extra points for this source while Usenet and torrents are both searched. */
	preferred_protocol: 'torrent' | 'usenet' | 'none';
}

export interface DownloadSettings {
	max_grabs_per_day: number;
	min_seed_hours: number;
	seed_ratio_limit: number | null;
	seed_time_limit_hours: number | null;
	remove_when_done: boolean;
	stalled_hours: number;
	/** Let go of a stuck download by itself: block its release, search again. */
	heal_stalled: boolean;
	heal_after_hours: number;
}

/** Protection of the MyAnonamouse account (UP-21, docs/mam.md). */
export interface MamSettings {
	/** A session (`mam_id`) of AudioARR's own is stored. */
	session_id_set: boolean;
	proxy_url: string;
	keep_seeding: boolean;
	seed_window_days: number;
	/** Used only without a session: then the account says it. */
	unsatisfied_limit: number;
	unsatisfied_reserve: number;
	/** `null`: no check. */
	min_ratio: number | null;
	/** `null`: no wedge by size. */
	wedge_min_size_mb: number | null;
	wedge_when_ratio_low: boolean;
	wedge_reserve: number;
}

export interface PortalSettings {
	/** Wishes of portal users wait until an admin approves them. */
	require_approval: boolean;
	/** Search a waiting book request at once; a sure enough release approves and downloads it. */
	auto_approve_sure_match: boolean;
	/** How sure, in percent (50 to 100). */
	auto_approve_min_match: number;
	/** AudioARR asks the requester by itself when it sees a reason while it searches. */
	ask_automatically: boolean;
	/** Defaults for every portal user; `null`: no limit. A user's own value goes first. */
	max_open_wishes: number | null;
	max_wishes_per_week: number | null;
}

export interface EbookSettings {
	enabled: boolean;
	/** Where finished e-books go; not the audiobook library. */
	folder: string;
	/** The library in Audiobookshelf that shows this folder. Empty: no link and no scan. */
	abs_library_id: string;
	/** Look for the upright covers of e-books in Apple's book store. */
	portrait_covers: boolean;
}

/** What every channel of the admins has. */
export interface ChannelSettings {
	enabled: boolean;
	/** What the channel reports (the card "Was wohin geht"). */
	groups: MessageGroup[];
}

export type AdminPushSettings = ChannelSettings;

export interface NotificationSettings {
	/** Address of AudioARR for links in messages. */
	link_url: string;
}

export interface NtfySettings extends ChannelSettings {
	url: string;
	topic: string;
	token_set: boolean;
}

export interface MatrixSettings extends ChannelSettings {
	homeserver_url: string;
	/** Room ID (`!…`) or alias (`#…`). */
	room: string;
	access_token_set: boolean;
}

export interface WebhookSettings extends ChannelSettings {
	/** The address is a secret: Discord puts the token into it. */
	url_set: boolean;
	format: 'json' | 'discord';
}

export interface EmailSettings extends ChannelSettings {
	notify_requesters: boolean;
	host: string;
	port: number;
	security: 'starttls' | 'tls' | 'none';
	username: string;
	password_set: boolean;
	sender: string;
	/** Admin addresses, separated by commas. */
	to: string;
}

export type M4bTiming = 'after_import' | 'after_seeding' | 'manual';

/** M4B merge by Audiobookshelf (docs/m4b.md). */
export interface M4bSettings {
	timing: M4bTiming;
	/** With `after_seeding`: merge anyway after this many days (with a copy). `null`: wait. */
	max_wait_days: number | null;
	always_copy: boolean;
	review_generic_chapters: boolean;
	max_hours: number;
	purge_backups: boolean;
}

/** The discover page (UP-17); `rows` is edited on the start page itself. */
export interface DiscoverSettings {
	rows: string[];
	/** Row "Für dich von der KI" (UP-27). */
	ai_count: number;
	ai_refresh_days: number;
	/** Made ahead of time for people who came lately, so the row shows them at once. */
	ai_background: boolean;
	ai_runs_per_day: number;
	ai_web_search: boolean;
}

/** Replacing books in the library with better releases on its own (docs/wuensche.md). */
export interface UpgradeSettings {
	automatic: boolean;
	/** Books the automatic looks up at the indexers per day. */
	books_per_day: number;
	recheck_days: number;
	/** Upgrades AudioARR asks for on its own only download freeleech torrents and Usenet. */
	only_free: boolean;
}

/** Connection to a chat agent such as Hermes Agent (docs/hermes.md). */
export interface HermesSettings {
	/** Serve the tools for the agent at `/mcp`. */
	enabled: boolean;
	/** Login the requests of the agent count for. Empty: `hermes`. */
	user: string;
	/** Language of the reports. */
	language: 'de' | 'en';
	webhook_enabled: boolean;
	webhook_url: string;
	webhook_secret_set: boolean;
	/** The agent may answer what waits for an admin. */
	admin_tools: boolean;
	/** The agent says who wrote, and AudioARR acts for that person (page "Nutzer"). */
	people: boolean;
	/** Report about every request, not only those the agent follows. */
	all_requests: boolean;
}

/** Films and series based on a book, from Wikidata (docs/verfilmungen.md). */
export interface AdaptationsSettings {
	/** Show them on the page of a book. Off: nobody is asked. */
	enabled: boolean;
}

export interface AllSettings {
	general: GeneralSettings;
	library: LibrarySettings;
	prowlarr: ProwlarrSettings;
	qbittorrent: QbittorrentSettings;
	sabnzbd: SabnzbdSettings;
	audiobookshelf: AudiobookshelfSettings;
	hardcover: HardcoverSettings;
	ai: AiSettings;
	searxng: SearxngSettings;
	search: SearchSettings;
	upgrades: UpgradeSettings;
	downloads: DownloadSettings;
	myanonamouse: MamSettings;
	portal: PortalSettings;
	ebooks: EbookSettings;
	notifications: NotificationSettings;
	admin_push: AdminPushSettings;
	ntfy: NtfySettings;
	matrix: MatrixSettings;
	webhook: WebhookSettings;
	email: EmailSettings;
	m4b: M4bSettings;
	discover: DiscoverSettings;
	hermes: HermesSettings;
	adaptations: AdaptationsSettings;
	filmarr: FilmarrSettings;
	dashboard: DashboardSettings;
	settings_search: SettingsSearchSettings;
	updates: UpdatesSettings;
}

export type SectionName = keyof AllSettings;

/** Fields to change. A secret that is left out stays as it is; `null` removes it. */
export type SectionChanges = Record<string, unknown>;

/** Sections with a connection test in the API. */
export type TestableSection =
	| 'prowlarr'
	| 'qbittorrent'
	| 'sabnzbd'
	| 'audiobookshelf'
	| 'ai'
	| 'searxng'
	| 'ntfy'
	| 'matrix'
	| 'webhook'
	| 'email'
	| 'hardcover'
	| 'updates'
	| 'myanonamouse'
	| 'hermes'
	| 'filmarr';

export interface ConnectionCheck {
	ok: boolean;
	message: string;
	version: string | null;
	/** Settings fields that have to be filled in before the test can run. */
	missing: string[];
}

export interface LibraryChoice {
	id: string;
	name: string;
	media_type: string;
	/** Folders as Audiobookshelf sees them. */
	folders: string[];
}

export interface ModelChoices {
	ok: boolean;
	message: string;
	missing: string[];
	models: string[];
}

export interface LibraryChoices {
	ok: boolean;
	message: string;
	missing: string[];
	libraries: LibraryChoice[];
}

export interface IndexerChoice {
	id: string;
	name: string;
	/** Prowlarr's priority, lower comes first. */
	priority: number;
}

export interface IndexerChoices {
	ok: boolean;
	message: string;
	missing: string[];
	/** MyAnonamouse indexers, best priority first. Without a choice the first is searched. */
	indexers: IndexerChoice[];
}

function json(method: string, body: unknown): RequestInit {
	return {
		method,
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify(body)
	};
}

export function getSettings(): Promise<AllSettings> {
	return apiRequest<AllSettings>('/settings');
}

export function getSection<S extends SectionName>(section: S): Promise<AllSettings[S]> {
	return apiRequest<AllSettings[S]>(`/settings/${section}`);
}

export function updateSection<S extends SectionName>(
	section: S,
	changes: SectionChanges
): Promise<AllSettings[S]> {
	return apiRequest<AllSettings[S]>(`/settings/${section}`, json('PATCH', changes));
}

/** Test with the values of the form. Nothing is saved; left-out secrets use the stored ones. */
export function testConnection(
	section: TestableSection,
	changes: SectionChanges = {}
): Promise<ConnectionCheck> {
	return apiRequest<ConnectionCheck>(`/settings/${section}/test`, json('POST', changes));
}

export function testAudible(): Promise<ConnectionCheck> {
	return apiRequest<ConnectionCheck>('/settings/audible/test', { method: 'POST' });
}

export function listProwlarrIndexers(changes: SectionChanges = {}): Promise<IndexerChoices> {
	return apiRequest<IndexerChoices>('/settings/prowlarr/indexers', json('POST', changes));
}

export function listAudiobookshelfLibraries(changes: SectionChanges = {}): Promise<LibraryChoices> {
	return apiRequest<LibraryChoices>('/settings/audiobookshelf/libraries', json('POST', changes));
}

/** Models of the chosen AI provider, with the values of the form. */
export function listAiModels(changes: SectionChanges = {}): Promise<ModelChoices> {
	return apiRequest<ModelChoices>('/settings/ai/models', json('POST', changes));
}

/**
 * Field errors of a refused change (HTTP 422), by field name. Nested fields are joined with
 * dots, e.g. `path_mappings.0.remote`. Errors that belong to no field are under `''`.
 */
export function fieldErrors(error: unknown): Record<string, string> {
	if (!(error instanceof ApiError) || error.status !== 422) return {};
	const detail = (error.detail as { detail?: unknown } | undefined)?.detail;
	if (!Array.isArray(detail)) return {};

	const errors: Record<string, string> = {};
	for (const item of detail) {
		if (typeof item !== 'object' || item === null) continue;
		const { loc, msg } = item as { loc?: unknown; msg?: unknown };
		const path = Array.isArray(loc) ? loc.slice(loc[0] === 'body' ? 1 : 0).join('.') : '';
		if (!(path in errors)) errors[path] = typeof msg === 'string' ? msg : '';
	}
	return errors;
}
