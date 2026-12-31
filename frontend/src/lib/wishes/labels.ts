/** Labels and colors for states the API reports. Colors only via semantic classes. */
import type { DownloadStage } from '#lib/api/activity.ts';
import type { EditionKind, WishStatus } from '#lib/api/catalog.ts';
import type { WishAction } from '#lib/api/wishes.ts';
import type { MessageKey } from '#lib/i18n/translate.ts';

export type Tone = 'busy' | 'ok' | 'warn' | 'danger' | 'muted';

export const toneText: Record<Tone, string> = {
	busy: 'text-info',
	ok: 'text-ok',
	warn: 'text-warn',
	danger: 'text-danger',
	muted: 'text-fg-muted'
};

/** The dot of a status tag: the state as a colour, next to a label in the text colour. */
export const toneDot: Record<Tone, string> = {
	busy: 'bg-info',
	ok: 'bg-ok',
	warn: 'bg-warn',
	danger: 'bg-danger',
	muted: 'bg-fg-faint'
};

export const wishStatusLabel: Record<WishStatus, MessageKey> = {
	awaiting_approval: 'wish.status.awaitingApproval',
	pending: 'wish.status.pending',
	searching: 'wish.status.searching',
	not_found: 'wish.status.notFound',
	downloading: 'wish.status.downloading',
	importing: 'wish.status.importing',
	needs_attention: 'wish.status.needsAttention',
	converting: 'wish.status.converting',
	fulfilled: 'wish.status.fulfilled',
	failed: 'wish.status.failed',
	cancelled: 'wish.status.cancelled',
	rejected: 'wish.status.rejected'
};

export const wishStatusTone: Record<WishStatus, Tone> = {
	awaiting_approval: 'warn',
	pending: 'busy',
	searching: 'busy',
	not_found: 'warn',
	downloading: 'busy',
	importing: 'busy',
	needs_attention: 'danger',
	converting: 'busy',
	fulfilled: 'ok',
	failed: 'danger',
	cancelled: 'muted',
	rejected: 'muted'
};

/** States in which AudioARR works on its own and the page should refresh. */
export const busyStatuses: readonly WishStatus[] = [
	'pending',
	'searching',
	'downloading',
	'importing',
	'converting'
];

export const downloadStageLabel: Record<DownloadStage, MessageKey> = {
	pending: 'download.stage.pending',
	queued: 'download.stage.queued',
	downloading: 'download.stage.downloading',
	stalled: 'download.stage.stalled',
	paused: 'download.stage.paused',
	checking: 'download.stage.checking',
	seeding: 'download.stage.seeding',
	completed: 'download.stage.completed',
	error: 'download.stage.error',
	missing: 'download.stage.missing',
	removed: 'download.stage.removed'
};

export const downloadStageTone: Record<DownloadStage, Tone> = {
	pending: 'busy',
	queued: 'busy',
	downloading: 'busy',
	stalled: 'warn',
	paused: 'warn',
	checking: 'busy',
	seeding: 'ok',
	completed: 'ok',
	error: 'danger',
	missing: 'danger',
	removed: 'muted'
};

export const actionLabel: Record<WishAction, MessageKey> = {
	search: 'wish.action.search',
	pick_release: 'wish.action.pickRelease',
	decide: 'wish.action.decide',
	retry: 'wish.action.retry',
	cancel: 'wish.action.cancel',
	approve: 'wish.action.approve',
	reject: 'wish.action.reject',
	accept_fallback: 'wish.action.acceptFallback',
	decline_fallback: 'wish.action.declineFallback'
};

export const kindLabel: Record<EditionKind, MessageKey> = {
	reading: 'edition.kind.reading',
	audio_drama: 'edition.kind.audioDrama'
};

/** Known kinds of history events. Others show their dotted name. */
export const eventLabel: Partial<Record<string, MessageKey>> = {
	'ebook.approved': 'history.event.ebookApproved',
	'ebook.available': 'history.event.ebookAvailable',
	'ebook.cancelled': 'history.event.ebookCancelled',
	'ebook.done': 'history.event.ebookDone',
	'ebook.failed': 'history.event.ebookFailed',
	'ebook.followed': 'history.event.ebookFollowed',
	'ebook.grabbed': 'history.event.ebookGrabbed',
	'ebook.not_found': 'history.event.ebookNotFound',
	'ebook.rejected': 'history.event.ebookRejected',
	'ebook.requested': 'history.event.ebookRequested',
	'wish.created': 'history.event.wishCreated',
	'wish.cancelled': 'history.event.wishCancelled',
	'wish.retried': 'history.event.wishRetried',
	'wish.found_in_library': 'history.event.wishFoundInLibrary',
	'wish.approved': 'history.event.wishApproved',
	'wish.rejected': 'history.event.wishRejected',
	'wish.changed': 'history.event.wishChanged',
	'wish.fallback_found': 'history.event.wishFallbackFound',
	'wish.fallback_accepted': 'history.event.wishFallbackAccepted',
	'wish.fallback_declined': 'history.event.wishFallbackDeclined',
	'wish.fell_back': 'history.event.wishFellBack',
	'wish.fallback_undone': 'history.event.wishFallbackUndone',
	'wish.not_found': 'history.event.wishNotFound',
	'hermes.follow': 'history.event.hermesFollow',
	'decision.put_off': 'history.event.decisionPutOff',
	'decision.reminder': 'history.event.decisionReminder',
	'book.release_moved': 'history.event.bookReleaseMoved',
	'library.linked': 'history.event.libraryLinked',
	'library.asin_replaced': 'history.event.libraryAsinReplaced',
	'library.trashed': 'history.event.libraryTrashed',
	'library.deleted': 'history.event.libraryDeleted',
	'library.restored': 'history.event.libraryRestored',
	'library.trash_emptied': 'history.event.libraryTrashEmptied',
	'library.duplicate_trashed': 'history.event.libraryDuplicateTrashed',
	'release.grabbed': 'history.event.releaseGrabbed',
	'release.blocked': 'history.event.releaseBlocked',
	'release.unblocked': 'history.event.releaseUnblocked',
	'download.completed': 'history.event.downloadCompleted',
	'download.missing': 'history.event.downloadMissing',
	'download.failed': 'history.event.downloadFailed',
	'download.healed': 'history.event.downloadHealed',
	'download.removed': 'history.event.downloadRemoved',
	'download.replaced': 'history.event.downloadReplaced',
	'downloads.paused': 'history.event.downloadsPaused',
	'downloads.resumed': 'history.event.downloadsResumed',
	'import.manual': 'history.event.importManual',
	'import.retried': 'history.event.importRetried',
	'import.needs_attention': 'history.event.importNeedsAttention',
	'import.rejected': 'history.event.importRejected',
	'import.transferred': 'history.event.importTransferred',
	'import.completed': 'history.event.importCompleted',
	'import.failed': 'history.event.importFailed',
	'job.failed': 'history.event.jobFailed',
	'report.created': 'history.event.reportCreated',
	'report.replied': 'history.event.reportReplied',
	'report.commented': 'history.event.reportCommented',
	'report.resolved': 'history.event.reportResolved',
	'report.reopened': 'history.event.reportReopened',
	'report.search_again': 'history.event.reportSearchAgain',
	'download.seed_satisfied': 'history.event.downloadSeedSatisfied',
	'download.seed_risk': 'history.event.downloadSeedRisk',
	'download.seed_safe': 'history.event.downloadSeedSafe',
	'download.resumed': 'history.event.downloadResumed',
	'seeding.offline': 'history.event.seedingOffline',
	'mam.unsatisfied_limit': 'history.event.mamUnsatisfiedLimit',
	'mam.ratio_low': 'history.event.mamRatioLow',
	'mam.bonus_cap': 'history.event.mamBonusCap',
	'mam.hit_and_run': 'history.event.mamHitAndRun',
	'mam.session_invalid': 'history.event.mamSessionInvalid',
	'chapters.repaired': 'history.event.chaptersRepaired',
	'chapters.restored': 'history.event.chaptersRestored',
	'author.monitored': 'history.event.authorMonitored',
	'author.unmonitored': 'history.event.authorUnmonitored',
	'series.monitored': 'history.event.seriesMonitored',
	'series.unmonitored': 'history.event.seriesUnmonitored',
	'series.position_changed': 'history.event.seriesPositionChanged',
	'series.positions_filled': 'history.event.seriesPositionsFilled',
	'book.edited': 'history.event.bookEdited',
	'service.down': 'history.event.serviceDown',
	'service.up': 'history.event.serviceUp',
	'wish.needs_attention': 'history.event.wishNeedsAttention',
	'download_client.unreachable': 'history.event.clientUnreachable',
	'download_client.reachable': 'history.event.clientReachable',
	'download_client.disconnected': 'history.event.clientDisconnected',
	'download_client.connected': 'history.event.clientConnected',
	'import.replaced': 'history.event.importReplaced',
	'library.moved': 'history.event.libraryMoved',
	'list.failed': 'history.event.listFailed',
	'm4b.started': 'history.event.m4bStarted',
	'm4b.review': 'history.event.m4bReview',
	'm4b.fallback': 'history.event.m4bFallback',
	'm4b.seed_changed': 'history.event.m4bSeedChanged',
	'm4b.completed': 'history.event.m4bCompleted',
	'm4b.failed': 'history.event.m4bFailed',
	'm4b.cancelled': 'history.event.m4bCancelled',
	'system.backup': 'history.event.systemBackup',
	'system.backup_uploaded': 'history.event.systemBackupUploaded',
	'system.package': 'history.event.systemPackage',
	'system.restart': 'history.event.systemRestart',
	'system.update': 'history.event.systemUpdate',
	'system.restore_planned': 'history.event.systemRestorePlanned',
	'system.restored': 'history.event.systemRestored',
	'system.restore_failed': 'history.event.systemRestoreFailed',
	'user.abs_linked': 'history.event.userAbsLinked',
	'user.abs_limited': 'history.event.userAbsLimited',
	'user.abs_freed': 'history.event.userAbsFreed',
	'watchlist.released': 'history.event.watchlistReleased',
	'wish.asked': 'history.event.wishAsked',
	'wish.answered': 'history.event.wishAnswered',
	'wish.answer_undone': 'history.event.wishAnswerUndone',
	'wish.question_changed': 'history.event.wishQuestionChanged',
	'wish.question_reminded': 'history.event.wishQuestionReminded',
	'wish.question_withdrawn': 'history.event.wishQuestionWithdrawn',
	'wish.restored': 'history.event.wishRestored',
	'wish.settled': 'history.event.wishSettled'
};

/** Events that the suffix rules below miss, most of them of the MyAnonamouse protection. */
const SEED_EVENT_TONE: Partial<Record<string, Tone>> = {
	'download.seed_satisfied': 'ok',
	'download.seed_safe': 'ok',
	'download.seed_risk': 'danger',
	'mam.hit_and_run': 'danger',
	'mam.session_invalid': 'danger',
	'seeding.offline': 'warn',
	'mam.unsatisfied_limit': 'warn',
	'mam.ratio_low': 'warn',
	'mam.bonus_cap': 'warn',
	'service.down': 'danger',
	'service.up': 'ok',
	'download_client.unreachable': 'warn',
	'download_client.disconnected': 'warn',
	'download_client.reachable': 'ok',
	'download_client.connected': 'ok',
	'm4b.fallback': 'warn',
	'm4b.seed_changed': 'danger',
	'system.restored': 'ok',
	'system.restore_failed': 'danger',
	'wish.settled': 'ok'
};

export function eventTone(eventType: string): Tone {
	const seed = SEED_EVENT_TONE[eventType];
	if (seed) return seed;
	if (eventType.endsWith('.missing') || eventType.endsWith('.failed')) return 'danger';
	if (
		eventType.endsWith('.rejected') ||
		eventType.endsWith('.needs_attention') ||
		eventType.endsWith('.blocked')
	)
		return 'warn';
	if (
		eventType.endsWith('.completed') ||
		eventType.endsWith('.imported') ||
		eventType.endsWith('.approved') ||
		eventType.endsWith('.repaired') ||
		eventType.endsWith('.found_in_library')
	)
		return 'ok';
	if (eventType.endsWith('.cancelled') || eventType.endsWith('.removed')) return 'muted';
	return 'busy';
}
