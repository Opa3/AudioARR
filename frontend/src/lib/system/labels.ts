import type { CheckStatus, JobStatus } from '#lib/api/system.ts';
import { t, type MessageKey } from '#lib/i18n/index.svelte.ts';
import type { Tone } from '#lib/wishes/labels.ts';

export const checkStatusTone: Record<CheckStatus, Tone> = {
	ok: 'ok',
	warning: 'warn',
	error: 'danger',
	skipped: 'muted'
};

export const checkStatusLabel: Record<CheckStatus, MessageKey> = {
	ok: 'system.checkStatus.ok',
	warning: 'system.checkStatus.warning',
	error: 'system.checkStatus.error',
	skipped: 'system.checkStatus.skipped'
};

const checkLabel: Record<string, MessageKey> = {
	database: 'system.check.database',
	tools: 'system.check.tools',
	disk_config: 'system.check.diskConfig',
	disk_library: 'system.check.diskLibrary',
	prowlarr: 'system.check.prowlarr',
	qbittorrent: 'system.check.qbittorrent',
	sabnzbd: 'system.check.sabnzbd',
	audiobookshelf: 'system.check.audiobookshelf',
	searxng: 'system.check.searxng',
	filmarr: 'system.check.filmarr',
	jobs: 'system.check.jobs',
	imports: 'system.check.imports',
	downloads: 'system.check.downloads',
	myanonamouse: 'system.check.myanonamouse',
	notifications: 'system.check.notifications',
	backups: 'system.check.backups'
};

/** Name of a health check; unknown checks keep their ID. */
export function checkName(name: string): string {
	const key = checkLabel[name];
	return key ? t(key) : name;
}

export const jobStatusTone: Record<JobStatus, Tone> = {
	queued: 'muted',
	running: 'busy',
	succeeded: 'ok',
	failed: 'danger',
	cancelled: 'muted'
};

export const jobStatusLabel: Record<JobStatus, MessageKey> = {
	queued: 'system.jobStatus.queued',
	running: 'system.jobStatus.running',
	succeeded: 'system.jobStatus.succeeded',
	failed: 'system.jobStatus.failed',
	cancelled: 'system.jobStatus.cancelled'
};

const jobKindLabel: Record<string, MessageKey> = {
	'search.wish': 'system.job.searchWish',
	'search.missing': 'system.job.searchMissing',
	'downloads.poll': 'system.job.pollDownloads',
	'import.run': 'system.job.importRun',
	'import.verify': 'system.job.importVerify',
	'library.sync': 'system.job.librarySync',
	'library.empty_trash': 'system.job.emptyTrash',
	'library.tag_requesters': 'system.job.tagRequesters',
	'users.limit_abs': 'system.job.limitAbs',
	'monitor.check': 'system.job.monitorCheck',
	'jobs.purge': 'system.job.purge',
	'system.backup': 'system.job.backup',
	'notify.send': 'system.job.notify',
	'services.check': 'system.job.servicesCheck',
	'summary.check': 'system.job.summaryCheck',
	'summary.send': 'system.job.summarySend',
	'ai.purge_calls': 'system.job.aiPurge',
	'ai.release_match': 'system.job.aiReleaseMatch',
	'ai.recommendations': 'system.job.aiRecommendations',
	'ai.recommendations_schedule': 'system.job.aiRecommendationsSchedule',
	'mam.refresh': 'system.job.mamRefresh',
	'chapters.check': 'system.job.chaptersCheck',
	'chapters.lookup': 'system.job.chaptersLookup',
	'chapters.repair': 'system.job.chaptersRepair',
	'upgrades.scan': 'system.job.upgradesScan',
	'users.link_abs': 'system.job.linkAbs',
	'watchlist.check': 'system.job.watchlistCheck',
	'questions.check': 'system.job.questionsCheck',
	'lists.check': 'system.job.listsCheck',
	'lists.sync': 'system.job.listsSync',
	'ebooks.search': 'system.job.ebooksSearch',
	'ebooks.check': 'system.job.ebooksCheck',
	'ebooks.links': 'system.job.ebooksLinks',
	'library.lookup': 'system.job.libraryLookup',
	'library.full_check': 'system.job.libraryFullCheck',
	'library.move': 'system.job.libraryMove',
	'library.verify_moves': 'system.job.libraryVerifyMoves',
	'm4b.convert': 'system.job.m4bConvert',
	'm4b.sweep': 'system.job.m4bSweep',
	'stats.disks': 'system.job.statsDisks',
	'ai.wish_intent': 'system.job.aiWishIntent',
	'ai.metadata': 'system.job.aiMetadata',
	'ai.chapter_names': 'system.job.aiChapterNames',
	'ai.library_match': 'system.job.aiLibraryMatch',
	'ai.library_check': 'system.job.aiLibraryCheck',
	'ai.library_check_ahead': 'system.job.aiLibraryCheckAhead'
};

/** Name of a job kind or schedule; unknown ones keep their ID. */
export function jobName(kind: string): string {
	const key = jobKindLabel[kind];
	return key ? t(key) : kind;
}
