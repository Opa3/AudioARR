import { API_BASE, ApiError, CSRF_COOKIE, CSRF_HEADER, apiRequest, readCookie } from './client';

export interface SystemStatus {
	version: string;
	db_revision: string;
	uptime_seconds: number;
	ffmpeg_available: boolean;
	ffprobe_available: boolean;
	/** Backup that is restored at the next start. */
	pending_restore: string | null;
	/** AudioARR can restart itself (`restartNow`). */
	can_restart: boolean;
	/** A planned restore ran at this start, or failed (notice after a move, AP-234). */
	restored: RestoreNotice | null;
}

export interface RestoreNotice {
	backup: string;
	/** Backup of the state before, to go back. */
	safety_backup: string | null;
	/** Why the restore failed; AudioARR then started with the state it had. */
	error: string | null;
	at: string;
}

export function getSystemStatus(): Promise<SystemStatus> {
	return apiRequest<SystemStatus>('/system/status');
}

// --- Health checks, jobs, logs, backups (docs/betrieb.md#systemseite) --------------------

export type CheckStatus = 'ok' | 'warning' | 'error' | 'skipped';

export interface HealthCheck {
	/** Stable ID, translated as `system.check.<name>`. */
	name: string;
	status: CheckStatus;
	/** German text from the backend, shown as it is. */
	message: string;
	/** Page of the web UI where the cause can be fixed. */
	link: string | null;
	/** Services only: what the service says its version is. */
	version: string | null;
	/** Services only: when the check asked the service; `null` if it did not (not set up). */
	checked_at: string | null;
}

export interface HealthReport {
	status: Exclude<CheckStatus, 'skipped'>;
	checked_at: string;
	checks: HealthCheck[];
}

/** Results are shared for 30 seconds; `refresh` checks now. */
export function getHealth(refresh = false): Promise<HealthReport> {
	return apiRequest<HealthReport>(`/system/health${refresh ? '?refresh=true' : ''}`);
}

export type SetupArea = 'connections' | 'categories' | 'paths';

/** One line of the set-up check ("Einrichtung prüfen"). */
export interface SetupFinding {
	/** Stable: `connection.prowlarr`, `category.qbittorrent.moved`, `path.library`, ... */
	id: string;
	area: SetupArea;
	/** What the line is about, German text from the backend. */
	subject: string;
	status: CheckStatus;
	/** German sentence, shown as it is. */
	message: string;
	/** What to do about it. */
	hint: string | null;
	/** Page of the web UI where it can be fixed. */
	link: string | null;
	/** Names of some of the downloads or folders concerned. */
	examples: string[];
}

export interface SetupCheck {
	status: Exclude<CheckStatus, 'skipped'>;
	checked_at: string;
	findings: SetupFinding[];
}

/** The last result since the start, or `null`. Asks nobody. */
export function getSetupCheck(): Promise<SetupCheck | null> {
	return apiRequest<SetupCheck | null>('/system/setup-check');
}

/** Checks the whole set-up now (connections, categories, folders). Takes up to half a minute
 * and changes nothing. */
export function runSetupCheck(): Promise<SetupCheck> {
	return apiRequest<SetupCheck>('/system/setup-check', { method: 'POST' });
}

export type ServiceLevel = 'notice' | 'warning' | 'error';

/** One line a service says about itself (Prowlarr's health check, SABnzbd's warnings, ...). */
export interface ServiceMessage {
	level: ServiceLevel;
	/** The service's own sentence, shown as it is. */
	message: string;
	/** Where the service explains it. */
	wiki_url: string | null;
	/** When the service noted it, if it says. */
	at: string | null;
}

export interface ServiceReport {
	kind: 'prowlarr' | 'sabnzbd' | 'qbittorrent';
	name: string;
	/** The service's own page. */
	link: string | null;
	/** Why the service could not be asked; then `messages` is empty. */
	error: string | null;
	/** Worst first, then newest first. Empty: nothing to report. */
	messages: ServiceMessage[];
}

export interface ServiceReports {
	read_at: string;
	/** Only the services that are set up. */
	services: ServiceReport[];
}

/** What Prowlarr, SABnzbd and qBittorrent report. Shared for ten minutes; `refresh` asks now. */
export function getServiceReports(refresh = false): Promise<ServiceReports> {
	return apiRequest<ServiceReports>(`/system/service-reports${refresh ? '?refresh=true' : ''}`);
}

// --- The hint that a newer release is out (docs/updates.md) ----------------------------------

/**
 * `off`: switched off, nobody is asked. `ok`: GitHub answered. The others say why it did not:
 * the repository is not visible without a token, the token is refused, the limit is reached, GitHub
 * is not reachable, the answer makes no sense.
 */
export type UpdateStatus =
	'off' | 'ok' | 'needs_token' | 'token_rejected' | 'rate_limited' | 'unreachable' | 'invalid';

export interface ReleaseInfo {
	/** `0.14.0`, as the compose file names the tag. */
	version: string;
	name: string;
	/** The notes in Markdown. Shown as text through `releaseNotes`, never as HTML. */
	notes: string;
	published_at: string;
	/** The page of the release on GitHub. */
	url: string;
}

export interface UpdateInfo {
	status: UpdateStatus;
	/** What went wrong, in English, as the connection words it. */
	message: string | null;
	/** The running version. */
	current: string;
	/** It is a release version, so it can be compared. */
	current_known: boolean;
	update_available: boolean;
	/** The highest release there is, also when it is not newer than the running one. */
	latest: ReleaseInfo | null;
	/** Newer than the running version, the highest first, at most ten. */
	newer: ReleaseInfo[];
	/** The image without a tag, `ghcr.io/opa3/audioarr`. */
	image: string;
	/** `image: ghcr.io/opa3/audioarr:0.14.0`, only while a newer release exists. */
	compose_line: string | null;
	/** Name of the container in the compose file, for `yams start <service>`. */
	service: string;
	checked_at: string | null;
}

/** Whether a newer release exists. Shared for six hours; `refresh` asks GitHub now. */
export function getUpdate(refresh = false): Promise<UpdateInfo> {
	return apiRequest<UpdateInfo>(`/system/update${refresh ? '?refresh=true' : ''}`);
}

export type InstallStep = 'check' | 'pull' | 'backup' | 'start' | 'verify' | 'rollback';
export type InstallJobState = 'running' | 'done' | 'failed' | 'rolled_back' | 'broken';

/** One update by `arr` on the server (docs/updates.md). */
export interface InstallJob {
	/** The `request_id` of the request it belongs to. */
	id: string;
	old: string;
	new: string;
	state: InstallJobState;
	step: InstallStep;
	/** Why it did not go well; empty if it did. */
	code: string;
	/** What Docker or the log said. */
	detail: string;
	started_at: string | null;
	finished_at: string | null;
}

export interface InstallInfo {
	/** `arr` takes requests on this server. Otherwise there is no button. */
	available: boolean;
	/** The request `arr` has not taken yet; after asking, the new one. */
	request_id: string | null;
	requested_at: string | null;
	/** The update under way, else the last one. */
	job: InstallJob | null;
}

/**
 * Whether `arr` can install a newer release, and how far it is. AudioARR is away for a while
 * then, so a 401 is left to the caller, who loads the page anew.
 */
export function getInstall(): Promise<InstallInfo> {
	return apiRequest<InstallInfo>('/system/update/install', { handleUnauthorized: false });
}

/** Ask `arr` for this version. */
export function installUpdate(version: string): Promise<InstallInfo> {
	return apiRequest<InstallInfo>('/system/update/install', { method: 'POST', json: { version } });
}

/** Take the request back, as long as `arr` has not started with it. */
export function withdrawUpdate(): Promise<void> {
	return apiRequest<void>('/system/update/install', { method: 'DELETE' });
}

export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';

export interface Job {
	id: number;
	kind: string;
	status: JobStatus;
	attempts: number;
	max_attempts: number;
	run_at: string;
	started_at: string | null;
	finished_at: string | null;
	created_at: string;
	schedule_name: string | null;
	last_error: string | null;
	payload: Record<string, unknown>;
}

export function listJobs(
	options: { statuses?: JobStatus[]; kind?: string; limit?: number; offset?: number } = {}
): Promise<Job[]> {
	const params = new URLSearchParams();
	for (const status of options.statuses ?? []) params.append('status', status);
	if (options.kind) params.set('kind', options.kind);
	params.set('limit', String(options.limit ?? 50));
	if (options.offset) params.set('offset', String(options.offset));
	return apiRequest<Job[]>(`/system/jobs?${params}`);
}

export function retryJob(id: number): Promise<Job> {
	return apiRequest<Job>(`/system/jobs/${id}/retry`, { method: 'POST' });
}

export function cancelJob(id: number): Promise<void> {
	return apiRequest<void>(`/system/jobs/${id}/cancel`, { method: 'POST' });
}

export interface Schedule {
	name: string;
	kind: string;
	interval_seconds: number;
	enabled: boolean;
	next_run_at: string | null;
	last_run_at: string | null;
	/** A run is queued or running. */
	active: boolean;
}

export function listSchedules(): Promise<Schedule[]> {
	return apiRequest<Schedule[]>('/system/schedules');
}

export function setScheduleEnabled(name: string, enabled: boolean): Promise<Schedule> {
	return apiRequest<Schedule>(`/system/schedules/${encodeURIComponent(name)}`, {
		method: 'PATCH',
		json: { enabled }
	});
}

export function runSchedule(name: string): Promise<Job> {
	return apiRequest<Job>(`/system/schedules/${encodeURIComponent(name)}/run`, {
		method: 'POST'
	});
}

export type LogLevel = 'DEBUG' | 'INFO' | 'WARNING' | 'ERROR';

export interface LogLine {
	/** Rising since the start. */
	id: number;
	time: string;
	level: string;
	logger: string;
	message: string;
	exception: string | null;
}

export function listLogs(
	options: { level?: LogLevel; after?: number; limit?: number } = {}
): Promise<LogLine[]> {
	const params = new URLSearchParams({
		level: options.level ?? 'INFO',
		limit: String(options.limit ?? 200)
	});
	if (options.after) params.set('after', String(options.after));
	return apiRequest<LogLine[]>(`/system/logs?${params}`);
}

export interface Backup {
	name: string;
	/** `full`: database and key (contains the tokens). `database`: copy before a migration. */
	kind: 'full' | 'database';
	/** `daily`, `manual`, `export`, `uploaded`, `before-restore` or `before-<revision>`. */
	label: string;
	size: number;
	created_at: string;
	version: string | null;
	revision: string | null;
	has_key: boolean;
}

export function listBackups(): Promise<Backup[]> {
	return apiRequest<Backup[]>('/system/backups');
}

export function createBackup(): Promise<Backup> {
	return apiRequest<Backup>('/system/backups', { method: 'POST' });
}

export function deleteBackup(name: string): Promise<void> {
	return apiRequest<void>(`/system/backups/${encodeURIComponent(name)}`, { method: 'DELETE' });
}

export function backupUrl(name: string): string {
	return `${API_BASE}/system/backups/${encodeURIComponent(name)}`;
}

export function scheduleRestore(
	name: string,
	restart = false
): Promise<{ backup: string; restarting: boolean }> {
	const query = restart ? '?restart=true' : '';
	return apiRequest<{ backup: string; restarting: boolean }>(
		`/system/backups/${encodeURIComponent(name)}/restore${query}`,
		{ method: 'POST' }
	);
}

// --- Move with one click (UP-23, docs/betrieb.md#umzug-auf-einen-anderen-host) ------------

export const MIN_PACKAGE_PASSWORD = 10;

/**
 * Move package (AP-230): a full backup, encrypted with `password`, downloaded by the browser.
 * Without `backup` AudioARR makes a new backup first.
 */
export async function downloadPackage(password: string, backup?: string): Promise<string> {
	const headers: Record<string, string> = {
		Accept: 'application/octet-stream',
		'Content-Type': 'application/json'
	};
	const csrf = readCookie(CSRF_COOKIE);
	if (csrf) headers[CSRF_HEADER] = csrf;
	let response: Response;
	try {
		response = await fetch(`${API_BASE}/system/backups/package`, {
			method: 'POST',
			headers,
			body: JSON.stringify({ password, backup: backup ?? null })
		});
	} catch {
		throw new ApiError(null);
	}
	if (!response.ok) {
		throw new ApiError(response.status, await response.json().catch(() => undefined));
	}
	const disposition = response.headers.get('Content-Disposition') ?? '';
	const filename = /filename="([^"]+)"/.exec(disposition)?.[1] ?? 'audioarr-umzug.audioarr';
	const blob = await response.blob();
	const url = URL.createObjectURL(blob);
	const link = document.createElement('a');
	link.href = url;
	link.download = filename;
	document.body.append(link);
	link.click();
	link.remove();
	setTimeout(() => URL.revokeObjectURL(url), 60_000);
	return filename;
}

/** Headers of an upload: the file is the body, password and name travel percent-encoded. */
export function uploadHeaders(file: File, password: string | null): Record<string, string> {
	const headers: Record<string, string> = {
		'Content-Type': 'application/octet-stream',
		'X-Backup-Filename': encodeURIComponent(file.name)
	};
	if (password) headers['X-Backup-Password'] = encodeURIComponent(password);
	return headers;
}

/** A move package needs its password; a plain backup archive (`.tar`) does not. */
export function isPackageFile(file: File | null): boolean {
	return !!file && !file.name.toLowerCase().endsWith('.tar');
}

/** Upload a move package or a full backup of another AudioARR (AP-231). */
export function uploadBackup(file: File, password: string | null): Promise<Backup> {
	return apiRequest<Backup>('/system/backups/upload', {
		method: 'POST',
		body: file,
		headers: uploadHeaders(file, password)
	});
}

/**
 * First start on a new host (AP-233): take over a move package instead of creating an admin
 * account. AudioARR restores it and restarts (`restarting`); then log in as on the old host.
 */
export function setupFromBackup(
	setupCode: string,
	file: File,
	password: string | null
): Promise<{ backup: string; restarting: boolean }> {
	return apiRequest<{ backup: string; restarting: boolean }>('/auth/setup/restore', {
		method: 'POST',
		body: file,
		headers: { ...uploadHeaders(file, password), 'X-Setup-Code': encodeURIComponent(setupCode) },
		handleUnauthorized: false
	});
}

/** Stop and start AudioARR again (AP-232); a planned restore runs at that start. */
export function restartNow(): Promise<{ restarting: boolean }> {
	return apiRequest<{ restarting: boolean }>('/system/restart', { method: 'POST' });
}

async function healthy(): Promise<boolean> {
	try {
		const response = await fetch('/healthz', { cache: 'no-store' });
		return response.ok;
	} catch {
		return false;
	}
}

const pause = (ms: number) => new Promise((done) => setTimeout(done, ms));

/**
 * Wait until AudioARR has stopped and answers again. `false` if it is not back in time
 * (then the person looks at the container).
 */
export async function waitUntilBack(timeoutMs = 180_000): Promise<boolean> {
	const start = Date.now();
	// First it goes away (it answers the request that asked for the restart, then stops).
	while (Date.now() - start < 15_000 && (await healthy())) await pause(500);
	while (Date.now() - start < timeoutMs) {
		if (await healthy()) return true;
		await pause(1_000);
	}
	return false;
}

export function cancelRestore(): Promise<void> {
	return apiRequest<void>('/system/restore', { method: 'DELETE' });
}
