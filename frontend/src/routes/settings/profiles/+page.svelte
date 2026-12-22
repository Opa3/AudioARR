<script lang="ts">
	import { ApiError } from '#lib/api/client.ts';
	import {
		draftOf,
		listQualityProfiles,
		newProfileDraft,
		type QualityProfile
	} from '#lib/api/qualityProfiles.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import ProfileEditor from '#lib/settings/ProfileEditor.svelte';
	import { Plus } from '@lucide/svelte';
	import { onMount } from 'svelte';

	let profiles = $state<QualityProfile[] | null>(null);
	let loadError = $state<ApiError | null>(null);
	/** Id of the open profile, `'new'` for a new one, `null` when all are closed. */
	let open = $state<number | 'new' | null>(null);

	async function load(): Promise<void> {
		loadError = null;
		try {
			profiles = await listQualityProfiles();
		} catch (cause) {
			loadError = cause instanceof ApiError ? cause : new ApiError(null);
		}
	}

	onMount(load);

	async function saved(): Promise<void> {
		open = null;
		// Making one profile the default changes the others too, so read them all again.
		await load();
	}

	function deleted(id: number): void {
		open = null;
		profiles = profiles?.filter((profile) => profile.id !== id) ?? null;
	}

	function summary(profile: QualityProfile): string {
		const parts = [
			profile.formats.map((format) => format.toUpperCase()).join(' › '),
			profile.preferred_language
				? t(profile.preferred_language === 'de' ? 'settings.language.de' : 'settings.language.en')
				: null,
			profile.preferred_kind === 'reading'
				? t('profiles.kind.reading')
				: profile.preferred_kind === 'audio_drama'
					? t('profiles.kind.audioDrama')
					: null,
			profile.allow_abridged
				? t('profiles.summary.abridgedAllowed')
				: t('profiles.summary.unabridged'),
			profile.min_bitrate_kbps
				? t('profiles.summary.bitrate', { kbps: profile.min_bitrate_kbps })
				: null
		];
		return parts.filter((part) => part !== null).join(' · ');
	}
</script>

<section class="rounded-lg border border-border bg-surface-raised" aria-labelledby="profiles-title">
	<header class="flex flex-wrap items-start justify-between gap-3 border-b border-border px-4 py-3">
		<div>
			<h2 id="profiles-title" class="font-semibold">{t('profiles.title')}</h2>
			<p class="mt-0.5 text-sm text-fg-muted">{t('profiles.description')}</p>
		</div>
		{#if profiles && open !== 'new'}
			<button
				type="button"
				onclick={() => (open = 'new')}
				class="flex items-center gap-1 rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg"
			>
				<Plus class="size-4" aria-hidden="true" />
				{t('profiles.new')}
			</button>
		{/if}
	</header>

	{#if loadError}
		<div class="grid justify-items-start gap-3 px-4 py-6" role="alert">
			<p class="text-danger">
				{loadError.status === null
					? t('error.network')
					: t('error.http', { status: loadError.status })}
			</p>
			<button
				type="button"
				onclick={load}
				class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg"
			>
				{t('common.retry')}
			</button>
		</div>
	{:else if !profiles}
		<p class="px-4 py-6 text-fg-muted">{t('common.loading')}</p>
	{:else}
		<ul class="divide-y divide-border">
			{#if open === 'new'}
				<li>
					<h3 class="px-4 pt-4 font-semibold">{t('profiles.new')}</h3>
					<ProfileEditor
						stored={null}
						initial={newProfileDraft()}
						onsaved={saved}
						ondeleted={deleted}
						oncancel={() => (open = null)}
					/>
				</li>
			{/if}
			{#each profiles as profile (profile.id)}
				<li>
					<div class="flex flex-wrap items-center gap-3 px-4 py-3">
						<div class="min-w-0 flex-1">
							<p class="flex flex-wrap items-center gap-2 font-medium">
								{profile.name}
								{#if profile.is_default}
									<span class="rounded-full bg-accent-soft px-2 py-0.5 text-xs font-normal">
										{t('profiles.default')}
									</span>
								{/if}
							</p>
							<p class="text-sm text-fg-muted">{summary(profile)}</p>
						</div>
						<button
							type="button"
							onclick={() => (open = open === profile.id ? null : profile.id)}
							aria-expanded={open === profile.id}
							class="rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken"
						>
							{open === profile.id ? t('profiles.close') : t('profiles.edit')}
						</button>
					</div>
					{#if open === profile.id}
						<ProfileEditor
							stored={profile}
							initial={draftOf(profile)}
							onsaved={saved}
							ondeleted={deleted}
							oncancel={() => (open = null)}
						/>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}
</section>
