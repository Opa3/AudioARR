<script lang="ts">
	import { resolve } from '$app/paths';
	import Card from '#lib/components/Card.svelte';
	import CopyBox from '#lib/components/CopyBox.svelte';
	import { formatDate, formatDateTime, formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import type { MessageKey } from '#lib/i18n/translate.ts';
	import { checkUpdates, updateHint } from '#lib/updates/hint.svelte.ts';
	import { finishedJob } from '#lib/updates/install.ts';
	import { Installation } from '#lib/updates/installation.svelte.ts';
	import ReleaseNotes from '#lib/updates/ReleaseNotes.svelte';
	import { onMount } from 'svelte';
	import UpdateInstall from './UpdateInstall.svelte';

	/**
	 * Whether a newer release exists: what changed since the running version, the line for the
	 * compose file and the command that installs it (docs/updates.md). Where `arr` runs on the
	 * server and may do that, a button takes their place. The answer comes from GitHub, is kept
	 * for hours, and "Jetzt prüfen" asks again.
	 */
	const installation = new Installation();
	const info = $derived(updateHint.info);
	const problem = $derived(
		info && info.status !== 'ok' && info.status !== 'off'
			? (`updates.status.${info.status}` as MessageKey)
			: null
	);

	const updated = $derived(info ? finishedJob(installation.info, info.current) : null);

	onMount(() => {
		if (!updateHint.info) void checkUpdates();
		void installation.load();
		return () => installation.stop();
	});
</script>

<Card id="updates" title={t('updates.title')} text={t('updates.text')}>
	{#snippet badge()}
		{#if info?.update_available && info.latest}
			<span class="rounded-[5px] border border-border bg-surface px-2 py-0.5 text-xs font-semibold">
				{t('updates.badge', { version: info.latest.version })}
			</span>
		{/if}
	{/snippet}
	{#snippet actions()}
		<a href={resolve('/settings/connections')} class="link">{t('updates.settings')}</a>
		{#if info && info.status !== 'off'}
			<button
				type="button"
				onclick={() => void checkUpdates(true)}
				disabled={updateHint.checking}
				class="rounded-md border border-border px-3 py-1.5 hover:bg-surface-sunken disabled:opacity-50"
			>
				{updateHint.checking ? t('updates.checking') : t('updates.check')}
			</button>
		{/if}
	{/snippet}

	{#if !info}
		<p class={['text-sm', updateHint.failed ? 'text-danger' : 'text-fg-muted']} role="status">
			{updateHint.failed ? t('updates.failed') : t('common.loading')}
		</p>
	{:else if info.status === 'off'}
		<div class="grid gap-1 text-sm">
			<p class="font-medium">{t('updates.off.title')}</p>
			<p class="text-fg-muted">{t('updates.off.text')}</p>
		</div>
	{:else if problem}
		<div class="grid gap-1 text-sm" role="alert">
			<p class="text-danger">{t(problem)}</p>
			{#if info.message}<p class="[overflow-wrap:anywhere] text-fg-muted">{info.message}</p>{/if}
		</div>
	{:else if info.update_available && info.latest}
		<div class="grid gap-1 text-sm">
			<p class="text-base font-semibold">
				{t('updates.available', { version: info.latest.version })}
			</p>
			<p class="text-fg-muted">
				{t('updates.installed', { version: info.current })}
				·
				<time
					datetime={info.latest.published_at}
					title={formatDateTime(info.latest.published_at, i18n.locale)}
					>{t('updates.published', {
						when: formatRelative(info.latest.published_at, i18n.locale)
					})}</time
				>
			</p>
		</div>

		{#if installation.info?.available}
			<UpdateInstall
				{installation}
				version={info.latest.version}
				newer={info.newer.map((release) => release.version)}
				service={info.service}
			/>
		{:else if info.compose_line}
			<div class="grid gap-2 text-sm">
				<h3 class="font-semibold">{t('updates.how.title')}</h3>
				<p class="text-fg-muted">{t('updates.how.compose', { service: info.service })}</p>
				<CopyBox text={info.compose_line} label={t('updates.how.composeLabel')} />
				<p class="text-fg-muted">{t('updates.how.start')}</p>
				<CopyBox text={`yams start ${info.service}`} label={t('updates.how.startLabel')} />
				<p class="text-xs text-fg-muted">
					{t('updates.how.docker', {
						command: `docker compose pull ${info.service} && docker compose up -d ${info.service}`
					})}
				</p>
				<p class="text-xs text-fg-muted">{t('updates.how.note')}</p>
			</div>
		{/if}

		<div class="grid gap-2">
			<h3 class="text-sm font-semibold">{t('updates.changes')}</h3>
			<div class="grid divide-y divide-border rounded-md border border-border">
				{#each info.newer as release, index (release.version)}
					<details open={index === 0} class="group px-3 py-2">
						<summary class="flex cursor-pointer flex-wrap items-baseline gap-x-3 gap-y-1 text-sm">
							<span class="font-semibold">{release.version}</span>
							<span class="text-fg-muted">{formatDate(release.published_at, i18n.locale)}</span>
						</summary>
						<div class="mt-2 grid gap-2 pb-1">
							{#if release.notes}
								<ReleaseNotes markdown={release.notes} />
							{:else}
								<p class="text-sm text-fg-muted">{t('updates.noNotes')}</p>
							{/if}
							<p class="text-sm">
								<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- GitHub -->
								<a href={release.url} class="link" target="_blank" rel="noopener noreferrer"
									>{t('updates.openRelease')}</a
								>
							</p>
						</div>
					</details>
				{/each}
			</div>
		</div>
	{:else if !info.current_known}
		<p class="text-sm text-fg-muted">
			{t('updates.unknownVersion', {
				version: info.current,
				latest: info.latest?.version ?? '–'
			})}
		</p>
	{:else}
		<div class="grid gap-1 text-sm">
			<p class="font-medium">{t('updates.upToDate', { version: info.current })}</p>
			{#if info.checked_at}
				<p class="text-fg-muted">
					<time datetime={info.checked_at} title={formatDateTime(info.checked_at, i18n.locale)}
						>{t('updates.checked', {
							when: formatRelative(info.checked_at, i18n.locale)
						})}</time
					>
				</p>
			{/if}
			{#if updated?.finished_at}
				<p class="text-fg-muted">
					{t('updates.install.done', {
						old: updated.old,
						version: updated.new,
						when: formatRelative(updated.finished_at, i18n.locale)
					})}
				</p>
			{/if}
		</div>
	{/if}
</Card>
