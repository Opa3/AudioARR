<script lang="ts">
	import {
		audioFormats,
		createQualityProfile,
		deleteQualityProfile,
		profileChanges,
		refusal,
		updateQualityProfile,
		type AudioFormat,
		type QualityProfile,
		type QualityProfileDraft
	} from '#lib/api/qualityProfiles.ts';
	import { t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import { ArrowDown, ArrowUp, Plus, X } from '@lucide/svelte';

	let {
		stored,
		initial,
		onsaved,
		ondeleted,
		oncancel
	}: {
		/** The profile being edited, `null` for a new one. */
		stored: QualityProfile | null;
		initial: QualityProfileDraft;
		onsaved: (profile: QualityProfile) => void;
		ondeleted: (id: number) => void;
		oncancel: () => void;
	} = $props();

	// The editor is created for one profile and keeps its own copy while it is open.
	// svelte-ignore state_referenced_locally
	let draft = $state<QualityProfileDraft>($state.snapshot(initial));
	let busy = $state(false);
	let problem = $state('');
	let confirmDelete = $state(false);

	const prefix = $derived(stored ? `profile-${stored.id}` : 'profile-new');
	const changes = $derived(stored ? profileChanges(stored, draft) : draft);
	const dirty = $derived(!stored || Object.keys(changes).length > 0);
	const remaining = $derived(audioFormats.filter((format) => !draft.formats.includes(format)));
	const mp3Contradiction = $derived(draft.mp3_policy === 'reject' && draft.formats.includes('mp3'));
	let toAdd = $state<AudioFormat | ''>('');

	const formatLabels: Record<AudioFormat, MessageKey> = {
		m4b: 'profiles.format.m4b',
		m4a: 'profiles.format.m4a',
		mp3: 'profiles.format.mp3',
		flac: 'profiles.format.flac',
		opus: 'profiles.format.opus',
		ogg: 'profiles.format.ogg',
		other: 'profiles.format.other'
	};

	function move(index: number, by: -1 | 1): void {
		const target = index + by;
		if (target < 0 || target >= draft.formats.length) return;
		const [format] = draft.formats.splice(index, 1);
		draft.formats.splice(target, 0, format);
	}

	function removeFormat(index: number): void {
		const [gone] = draft.formats.splice(index, 1);
		// Only a format the profile takes can be good enough.
		if (draft.upgrade_until_format === gone) draft.upgrade_until_format = null;
	}

	/** The cutoff the select shows: the first format is the same as none. */
	function cutoffFormat(): AudioFormat | null {
		const format = draft.upgrade_until_format;
		return format && draft.formats.indexOf(format) > 0 ? format : null;
	}

	function addFormat(): void {
		if (toAdd && !draft.formats.includes(toAdd)) draft.formats.push(toAdd);
		toAdd = '';
	}

	function failed(cause: unknown): void {
		problem = refusal(cause) ?? t('error.network');
	}

	async function save(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		if (busy || !dirty) return;
		busy = true;
		problem = '';
		try {
			const body = $state.snapshot(changes) as Partial<QualityProfileDraft>;
			const saved = stored
				? await updateQualityProfile(stored.id, body)
				: await createQualityProfile(body as QualityProfileDraft);
			onsaved(saved);
		} catch (cause) {
			failed(cause);
		} finally {
			busy = false;
		}
	}

	async function remove(): Promise<void> {
		if (!stored || busy) return;
		busy = true;
		problem = '';
		try {
			await deleteQualityProfile(stored.id);
			ondeleted(stored.id);
		} catch (cause) {
			failed(cause);
			confirmDelete = false;
		} finally {
			busy = false;
		}
	}

	const inputClass = 'rounded-md border border-border bg-surface px-3 py-1.5 text-sm';
	const smallButton =
		'rounded-md border border-border p-1.5 text-fg-muted hover:bg-surface-sunken hover:text-fg disabled:opacity-30';
</script>

<form novalidate onsubmit={save} class="grid gap-4 px-4 py-4">
	<div class="grid content-start gap-1">
		<label for={`${prefix}-name`} class="text-sm font-medium">{t('profiles.name')}</label>
		<input
			id={`${prefix}-name`}
			bind:value={draft.name}
			maxlength="100"
			autocomplete="off"
			class={inputClass}
		/>
	</div>

	<label class="flex items-center gap-2 text-sm font-medium">
		<input
			type="checkbox"
			bind:checked={draft.is_default}
			disabled={stored?.is_default}
			class="size-4 accent-accent"
		/>
		{t('profiles.isDefault')}
	</label>
	{#if stored?.is_default}
		<p class="-mt-3 text-sm text-fg-muted">{t('profiles.isDefaultHelp')}</p>
	{/if}

	<div class="grid gap-4 sm:grid-cols-2">
		<div class="grid content-start gap-1">
			<label for={`${prefix}-language`} class="text-sm font-medium">
				{t('profiles.language')}
			</label>
			<select id={`${prefix}-language`} bind:value={draft.preferred_language} class={inputClass}>
				<option value={null}>{t('profiles.noPreference')}</option>
				<option value="de">{t('settings.language.de')}</option>
				<option value="en">{t('settings.language.en')}</option>
			</select>
		</div>
		<div class="grid content-start gap-1">
			<label for={`${prefix}-kind`} class="text-sm font-medium">{t('profiles.kind')}</label>
			<select id={`${prefix}-kind`} bind:value={draft.preferred_kind} class={inputClass}>
				<option value={null}>{t('profiles.noPreference')}</option>
				<option value="reading">{t('profiles.kind.reading')}</option>
				<option value="audio_drama">{t('profiles.kind.audioDrama')}</option>
			</select>
		</div>
	</div>

	<div class="grid gap-2">
		<label class="flex items-center gap-2 text-sm font-medium">
			<input type="checkbox" bind:checked={draft.prefer_unabridged} class="size-4 accent-accent" />
			{t('profiles.preferUnabridged')}
		</label>
		<label class="flex items-center gap-2 text-sm font-medium">
			<input type="checkbox" bind:checked={draft.allow_abridged} class="size-4 accent-accent" />
			{t('profiles.allowAbridged')}
		</label>
	</div>

	<fieldset class="grid gap-2">
		<legend class="text-sm font-medium">{t('profiles.formats')}</legend>
		<p class="text-sm text-fg-muted">{t('profiles.formatsHelp')}</p>
		<ol class="grid gap-1">
			{#each draft.formats as format, index (format)}
				<li class="flex items-center gap-2 rounded-md border border-border px-3 py-1.5 text-sm">
					<span class="w-5 text-fg-muted">{index + 1}.</span>
					<span class="flex-1">{t(formatLabels[format])}</span>
					<button
						type="button"
						onclick={() => move(index, -1)}
						disabled={index === 0}
						aria-label={t('profiles.formatUp', { format: t(formatLabels[format]) })}
						class={smallButton}
					>
						<ArrowUp class="size-4" aria-hidden="true" />
					</button>
					<button
						type="button"
						onclick={() => move(index, 1)}
						disabled={index === draft.formats.length - 1}
						aria-label={t('profiles.formatDown', { format: t(formatLabels[format]) })}
						class={smallButton}
					>
						<ArrowDown class="size-4" aria-hidden="true" />
					</button>
					<button
						type="button"
						onclick={() => removeFormat(index)}
						disabled={draft.formats.length === 1}
						aria-label={t('profiles.formatRemove', { format: t(formatLabels[format]) })}
						class={smallButton}
					>
						<X class="size-4" aria-hidden="true" />
					</button>
				</li>
			{/each}
		</ol>
		{#if remaining.length > 0}
			<div class="flex gap-2">
				<select
					bind:value={toAdd}
					aria-label={t('profiles.formatAdd')}
					class={[inputClass, 'min-w-0 flex-1']}
				>
					<option value="">{t('profiles.formatChoose')}</option>
					{#each remaining as format (format)}
						<option value={format}>{t(formatLabels[format])}</option>
					{/each}
				</select>
				<button
					type="button"
					onclick={addFormat}
					disabled={!toAdd}
					class="flex items-center gap-1 rounded-md border border-border px-3 py-1.5 text-sm text-fg-muted hover:bg-surface-sunken hover:text-fg disabled:opacity-50"
				>
					<Plus class="size-4" aria-hidden="true" />
					{t('profiles.formatAdd')}
				</button>
			</div>
		{/if}
	</fieldset>

	<div class="grid gap-4 sm:grid-cols-2">
		<div class="grid content-start gap-1">
			<label for={`${prefix}-mp3`} class="text-sm font-medium">{t('profiles.mp3')}</label>
			<select id={`${prefix}-mp3`} bind:value={draft.mp3_policy} class={inputClass}>
				<option value="keep">{t('profiles.mp3.keep')}</option>
				<option value="convert">{t('profiles.mp3.convert')}</option>
				<option value="reject">{t('profiles.mp3.reject')}</option>
			</select>
			{#if mp3Contradiction}
				<p class="text-sm text-warn">{t('profiles.mp3.contradiction')}</p>
			{/if}
		</div>
		<div class="grid content-start gap-1">
			<label for={`${prefix}-bitrate`} class="text-sm font-medium">
				{t('profiles.minBitrate')}
			</label>
			<input
				id={`${prefix}-bitrate`}
				type="number"
				min="8"
				max="1536"
				step="1"
				bind:value={draft.min_bitrate_kbps}
				placeholder={t('profiles.noMinimum')}
				class={inputClass}
			/>
		</div>
	</div>

	<div class="grid gap-2">
		<label class="flex items-center gap-2 text-sm font-medium">
			<input type="checkbox" bind:checked={draft.convert_to_m4b} class="size-4 accent-accent" />
			{t('profiles.convertToM4b')}
		</label>
		<label class="flex items-center gap-2 text-sm font-medium">
			<input type="checkbox" bind:checked={draft.allow_upgrades} class="size-4 accent-accent" />
			{t('profiles.allowUpgrades')}
		</label>
	</div>

	<fieldset class="grid gap-2">
		<legend class="text-sm font-medium">{t('profiles.upgradeUntil')}</legend>
		<p class="text-sm text-fg-muted">{t('profiles.upgradeUntilHelp')}</p>
		<div class="grid gap-4 sm:grid-cols-2">
			<div class="grid content-start gap-1">
				<label for={`${prefix}-until-format`} class="text-sm font-medium">
					{t('profiles.upgradeUntilFormat')}
				</label>
				<select
					id={`${prefix}-until-format`}
					bind:value={cutoffFormat, (format) => (draft.upgrade_until_format = format)}
					class={inputClass}
				>
					<option value={null}>
						{t('profiles.upgradeUntilFirst', { format: t(formatLabels[draft.formats[0]]) })}
					</option>
					{#each draft.formats.slice(1) as format (format)}
						<option value={format}>
							{t('quality.orBetter', { format: t(formatLabels[format]) })}
						</option>
					{/each}
				</select>
			</div>
			<div class="grid content-start gap-1">
				<label for={`${prefix}-until-bitrate`} class="text-sm font-medium">
					{t('profiles.upgradeUntilBitrate')}
				</label>
				<input
					id={`${prefix}-until-bitrate`}
					type="number"
					min="8"
					max="1536"
					step="1"
					bind:value={draft.upgrade_until_bitrate_kbps}
					placeholder={t('profiles.upgradeUntilBitrateDefault')}
					class={inputClass}
				/>
			</div>
		</div>
	</fieldset>

	<div class="flex flex-wrap items-center gap-2 border-t border-border pt-4">
		<button
			type="submit"
			disabled={busy || !dirty || !draft.name.trim() || mp3Contradiction}
			class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
		>
			{stored ? t('settings.save') : t('profiles.create')}
		</button>
		<button
			type="button"
			onclick={oncancel}
			class="rounded-md px-3 py-1.5 text-sm text-fg-muted hover:bg-surface-sunken hover:text-fg"
		>
			{t('profiles.cancel')}
		</button>
		{#if stored && !stored.is_default}
			{#if confirmDelete}
				<button
					type="button"
					onclick={remove}
					disabled={busy}
					class="ml-auto rounded-md bg-danger px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
				>
					{t('profiles.deleteConfirm')}
				</button>
			{:else}
				<button
					type="button"
					onclick={() => (confirmDelete = true)}
					class="ml-auto rounded-md px-3 py-1.5 text-sm text-danger hover:bg-surface-sunken"
				>
					{t('profiles.delete')}
				</button>
			{/if}
		{/if}
		{#if problem}
			<p class="w-full text-sm text-danger" role="alert">{problem}</p>
		{/if}
	</div>
</form>
