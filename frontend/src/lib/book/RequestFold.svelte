<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { ChevronDown } from '@lucide/svelte';
	import {
		languageChoices,
		NOTE_MAX_LENGTH,
		versionChoices,
		type Fold,
		type FoldBook
	} from './fold.ts';

	/**
	 * "Sprache und Fassung wählen" under the light button of a book (portal prototype): closed
	 * each time a book opens, everything in it optional. The language offers the two choices
	 * that fit the edition shown, the version "Egal" or "Nur ungekürzt", and a note goes to the
	 * admin. Native radio buttons drawn as segments, so arrow keys move between the choices.
	 */
	let {
		fold = $bindable(),
		book,
		open = $bindable(false),
		wide = false
	}: {
		fold: Fold;
		book: FoldBook;
		open?: boolean;
		/** The page of a book: from 900px without margins of its own, the language side by side. */
		wide?: boolean;
	} = $props();

	const id = $props.id();
	const languages = $derived(languageChoices(book.language));

	const caption = 'text-[0.8125rem] font-semibold text-fg-muted';
	const segments = 'grid gap-0 rounded-panel border border-border bg-surface-raised p-0.75';
	const segment =
		'grid min-h-11 cursor-pointer place-items-center rounded-[0.5rem] px-1.5 text-center text-sm font-semibold text-fg-muted has-checked:bg-accent has-checked:text-accent-fg has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-accent';
</script>

<details bind:open class={['mt-1.5 border-b border-border', wide && 'desktop:mt-7']}>
	<summary
		class="flex min-h-11 cursor-pointer list-none items-center justify-between gap-3 py-3.5 font-semibold [&::-webkit-details-marker]:hidden"
	>
		<span>
			{t('portal.fold.title')}
			<small class="block text-[0.8125rem] font-normal text-fg-faint">
				{t('portal.fold.subtitle')}
			</small>
		</span>
		<ChevronDown
			class={[
				'size-4.5 shrink-0 transition-transform duration-(--motion-chevron) ease-(--motion-ease-answer)',
				open && 'rotate-180'
			]}
			aria-hidden="true"
		/>
	</summary>
	<div class="grid gap-3.5 pb-5">
		{#if languages.length > 0}
			<fieldset class="grid gap-1.5">
				<legend class={['mb-1.5', caption]}>{t('portal.fold.language')}</legend>
				<!-- Stacked on phones: "Deutsch, sonst Englisch" needs the width. -->
				<div class={[segments, wide && 'desktop:auto-cols-fr desktop:grid-flow-col']}>
					{#each languages as choice (choice.value)}
						<label class={segment}>
							<input
								type="radio"
								name={`${id}-language`}
								value={choice.value}
								bind:group={fold.language}
								class="sr-only"
							/>
							{t(choice.label)}
						</label>
					{/each}
				</div>
			</fieldset>
		{/if}
		<fieldset class="grid gap-1.5">
			<legend class={['mb-1.5', caption]}>{t('portal.fold.version')}</legend>
			<div class={[segments, 'auto-cols-fr grid-flow-col']}>
				{#each versionChoices as choice (choice.value)}
					<label class={segment}>
						<input
							type="radio"
							name={`${id}-version`}
							value={choice.value}
							bind:group={fold.version}
							class="sr-only"
						/>
						{t(choice.label)}
					</label>
				{/each}
			</div>
		</fieldset>
		<label class={['grid gap-1.5', caption]}>
			{t('portal.fold.note')}
			<textarea
				bind:value={fold.note}
				maxlength={NOTE_MAX_LENGTH}
				placeholder={t('portal.fold.notePlaceholder')}
				class="h-16 resize-none rounded-panel border border-border bg-surface-raised px-3 py-2.5 text-[0.9375rem] font-normal text-fg placeholder:text-fg-faint"
			></textarea>
		</label>
	</div>
</details>
