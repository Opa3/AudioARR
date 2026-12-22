<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { can } from '#lib/api/auth.ts';
	import { wishTitle, type Wish } from '#lib/api/wishes.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import { formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import Cover from './Cover.svelte';
	import FallbackNote from './FallbackNote.svelte';
	import QuestionLine from './QuestionLine.svelte';
	import RequestProgress from './RequestProgress.svelte';
	import StatusBadge from './StatusBadge.svelte';
	import WishActions from './WishActions.svelte';
	import { wishStatusLabel, wishStatusTone } from './labels';
	import { barFraction } from './progress';

	let {
		wish,
		onchange,
		selected,
		onselect
	}: {
		wish: Wish;
		onchange: (wish: Wish) => void;
		/** With `onselect`: a checkbox for deciding several wishes at once (AP-181). */
		selected?: boolean;
		onselect?: (selected: boolean) => void;
	} = $props();

	// Admins and approvers see who asked and the status of the backend; portal users only ever
	// see their own wishes, worded as stages (AP-190, AP-180).
	const admin = $derived(
		can(page.data.auth?.user, 'view_requests') || can(page.data.auth?.user, 'manage_requests')
	);
	const requester = $derived(admin ? wish.requested_by : null);
	const progress = $derived(wish.progress ?? null);

	const cover = $derived(
		wish.book?.cover_url ?? wish.volumes.find((volume) => volume.book?.cover_url)?.book?.cover_url
	);
	const primarySeries = $derived(wish.book?.series.find((series) => series.is_primary));
	const byline = $derived(
		[
			wish.book?.authors.map((author) => author.name).join(', '),
			primarySeries
				? primarySeries.position
					? t('edition.seriesVolume', {
							series: primarySeries.name,
							position: primarySeries.position
						})
					: primarySeries.name
				: null,
			wish.series ? t('wish.volumes', { count: wish.volumes.length }) : null
		].filter(Boolean)
	);
</script>

<li class="flex gap-3 px-4 py-3">
	{#if onselect}
		<input
			type="checkbox"
			checked={selected ?? false}
			onchange={(event) => onselect(event.currentTarget.checked)}
			aria-label={t('wishes.select', { title: wishTitle(wish) })}
			class="mt-1 size-4 shrink-0"
		/>
	{/if}
	<Cover url={cover ?? null} size="sm" progress={progress ? barFraction(progress) : null} />
	<div class="grid min-w-0 flex-1 gap-1">
		<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
			<LanguageBadge language={wish.language} />
			<a
				href={resolve('/wishes/[id]', { id: String(wish.id) })}
				class="font-medium hover:underline"
			>
				{#if wish.series}<span class="text-fg-muted">{t('wish.seriesPrefix')}</span>{/if}
				{#if wish.replaces}<span class="text-fg-muted">{t('upgrade.prefix')}</span>{/if}
				{wishTitle(wish)}
			</a>
			{#if admin || !progress}
				<StatusBadge label={t(wishStatusLabel[wish.status])} tone={wishStatusTone[wish.status]} />
			{/if}
		</div>
		<p class="text-sm text-fg-muted">{byline.join(' · ')}</p>
		{#if progress}
			<RequestProgress {progress} compact badge={!admin} />
		{/if}
		{#if wish.status_message}
			<p class="text-sm">{wish.status_message}</p>
		{/if}
		<FallbackNote {wish} />
		{#if admin}<QuestionLine {wish} />{/if}
		<p class="text-xs text-fg-muted">
			{t('wish.created', { when: formatRelative(wish.created_at, i18n.locale) })}
			{#if requester}· {t('wish.requestedBy', { name: requester })}{/if}
			{#if admin && wish.edition_id !== null}· {t('wish.pinned')}{/if}
		</p>
		<WishActions {wish} {onchange} compact />
	</div>
</li>
