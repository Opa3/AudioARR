<script lang="ts">
	import type { Ebook } from '#lib/api/ebooks.ts';
	import type { Wish } from '#lib/api/wishes.ts';
	import { withdrawRequest } from '#lib/book/requesting.svelte.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import EbookCover from '#lib/ebooks/EbookCover.svelte';
	import ReadLink from '#lib/ebooks/ReadLink.svelte';
	import { withdrawEbook } from '#lib/ebooks/withdraw.ts';
	import { durationParts, formatBytes } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { toast } from '#lib/portal/toast.svelte.ts';
	import { BookAudio, Check, X } from '@lucide/svelte';
	import { ebookStep, STEPS, wishStep, type Media } from './books.ts';

	/**
	 * What is on its way, in the person's words: the steps to the shelf, how far the download
	 * is, and the way to take a request back. Nothing about where it comes from.
	 */
	let {
		wishes,
		ebooks,
		onchange
	}: {
		/** Own audiobook requests being loaded or put away. */
		wishes: readonly Wish[];
		/** Own e-book requests that are open or just arrived. */
		ebooks: readonly Ebook[];
		onchange: () => void;
	} = $props();

	interface Item {
		key: string;
		media: Media;
		title: string;
		authors: string;
		language: 'de' | 'en';
		cover: string | null;
		/** The upright cover of an e-book. */
		portrait: string | null;
		step: number;
		/** Said under the steps: why it waits, else nothing. */
		note: string | null;
		percent: number | null;
		eta: number | null;
		size: number | null;
		/** Where it can be read. */
		read: string | null;
		cancel: (() => Promise<void>) | null;
	}

	async function withdraw(wish: Wish, title: string): Promise<void> {
		const problem = await withdrawRequest({
			asin: wish.book?.asin ?? null,
			id: wish.id,
			title,
			onchange
		});
		if (problem) toast.show({ title: problem.message ?? t('error.network'), text: title });
	}

	function ofWish(wish: Wish): Item {
		const title = wish.book?.title ?? wish.series?.name ?? '';
		const percent = wish.progress?.percent ?? null;
		return {
			key: `audio:${wish.id}`,
			media: 'audio',
			title,
			authors: wish.book?.authors.map((author) => author.name).join(', ') ?? '',
			language: wish.language,
			cover: wish.book?.cover_url ?? null,
			portrait: null,
			step: wishStep(wish.status) ?? 0,
			note: null,
			percent,
			eta: wish.progress?.eta_seconds ?? null,
			size: null,
			read: null,
			cancel: wish.actions.includes('cancel') ? () => withdraw(wish, title) : null
		};
	}

	function ofEbook(ebook: Ebook): Item {
		const noted =
			ebook.status === 'awaiting_approval' ||
			ebook.status === 'not_found' ||
			ebook.status === 'failed' ||
			ebook.status === 'rejected';
		return {
			key: `ebook:${ebook.id}`,
			media: 'ebook',
			title: ebook.title,
			authors: ebook.authors.join(', '),
			language: ebook.language,
			cover: ebook.cover_url,
			portrait: ebook.portrait_url,
			step: ebookStep(ebook.status) ?? 0,
			note: noted ? t(`shelf.ebook.${ebook.status}`) : null,
			percent: ebook.progress === null ? null : ebook.progress * 100,
			eta: ebook.eta_seconds,
			size: ebook.status === 'downloading' ? ebook.size_bytes : null,
			read: ebook.library_url,
			cancel: ebook.actions.includes('cancel') ? () => withdrawEbook(ebook).then(onchange) : null
		};
	}

	const items = $derived([...wishes.map(ofWish), ...ebooks.map(ofEbook)]);

	function eta(seconds: number): string {
		return durationParts(seconds)
			.map((part) => t(part.key, { count: part.count }))
			.join(' ');
	}

	function facts(item: Item): string[] {
		const words: string[] = [];
		if (item.size !== null) words.push(formatBytes(item.size, i18n.locale));
		if (item.percent !== null) words.push(`${Math.round(item.percent)} %`);
		if (item.eta !== null && item.eta > 0 && item.step === 1) {
			words.push(t('shelf.eta', { time: eta(item.eta) }));
		}
		return words;
	}
</script>

{#if items.length > 0}
	<section aria-labelledby="shelf-loading">
		<h2 id="shelf-loading" class="mb-3 title-section">{t('shelf.downloads')}</h2>
		<ul class="grid gap-3 wide:grid-cols-2">
			{#each items as item (item.key)}
				<li class="grid gap-3 rounded-card border border-border bg-surface-raised p-4">
					<div class="flex items-center gap-3">
						{#if item.media === 'ebook'}
							<EbookCover portrait={item.portrait} square={item.cover} />
						{:else}
							<span
								class="grid h-16 w-16 shrink-0 place-items-center overflow-hidden rounded-cover bg-surface-sunken"
							>
								{#if item.cover}
									<img
										src={item.cover}
										alt=""
										referrerpolicy="no-referrer"
										class="size-full object-cover"
									/>
								{:else}
									<BookAudio class="size-6 text-fg-faint" aria-hidden="true" />
								{/if}
							</span>
						{/if}
						<span class="grid min-w-0 flex-1 gap-0.5">
							<span class="truncate font-title text-lg leading-tight">{item.title}</span>
							<span class="flex min-w-0 items-center gap-1.5 text-sm text-fg-muted">
								<LanguageBadge language={item.language} />
								<span class="truncate">{t(`shelf.kind.${item.media}`)} · {item.authors}</span>
							</span>
						</span>
						{#if item.cancel}
							<button
								type="button"
								onclick={() => void item.cancel?.()}
								aria-label={t('shelf.cancel', { title: item.title })}
								class="grid size-11 shrink-0 place-items-center rounded-full text-danger hover:bg-surface-hover"
							>
								<X class="size-5" aria-hidden="true" />
							</button>
						{/if}
					</div>

					<ol class="grid grid-cols-4 text-center text-[0.6875rem] leading-tight text-fg-faint">
						{#each STEPS as step, index (step)}
							{@const passed = index < item.step || item.step === STEPS.length - 1}
							{@const now = !passed && index === item.step}
							<li class="grid justify-items-center gap-1.5" aria-current={now ? 'step' : undefined}>
								<span
									class={[
										'grid size-6 place-items-center rounded-full border-2',
										passed
											? 'border-accent bg-accent text-accent-fg'
											: now
												? 'border-accent text-accent'
												: 'border-border-strong'
									]}
									aria-hidden="true"
								>
									{#if passed}
										<Check class="size-3.5" strokeWidth={3} />
									{:else if now}
										<span class="size-2 rounded-full bg-accent"></span>
									{/if}
								</span>
								<span class={[(passed || now) && 'font-bold text-fg']}>{t(step)}</span>
							</li>
						{/each}
					</ol>

					{#if item.percent !== null && item.step === 1}
						<div
							class="h-2 overflow-hidden rounded-full bg-surface-sunken"
							role="progressbar"
							aria-label={item.title}
							aria-valuemin="0"
							aria-valuemax="100"
							aria-valuenow={Math.round(item.percent)}
						>
							<div
								class="h-full rounded-full bg-accent transition-[width] duration-(--motion-rail)"
								style:width={`${Math.min(100, Math.max(0, item.percent))}%`}
							></div>
						</div>
					{/if}

					{#if item.read}
						<ReadLink href={item.read} title={item.title} />
					{:else if item.note}
						<p class="text-sm text-warn">{item.note}</p>
					{:else if facts(item).length > 0}
						<p class="text-sm text-fg-muted tabular-nums">{facts(item).join(' · ')}</p>
					{/if}
				</li>
			{/each}
		</ul>
	</section>
{/if}
