<script lang="ts">
	import { page } from '$app/state';
	import { refreshBadge } from '#lib/app/badge.svelte.ts';
	import { refreshMe } from '#lib/app/me.svelte.ts';
	import { rememberWish } from '#lib/book/known.svelte.ts';
	import EbookCover from '#lib/ebooks/EbookCover.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { BookAudio, ShoppingBasket, Trash2, X } from '@lucide/svelte';
	import { untrack } from 'svelte';
	import { cart, type CartResult } from './cart.svelte.ts';

	/**
	 * The cart of the bookshelf: a round button that stays in reach, and a panel with what was
	 * put aside, requested all at once.
	 */
	let { onsent }: { onsent?: () => void } = $props();

	const login = $derived(page.data.auth?.user?.name ?? null);
	$effect(() => {
		const who = login;
		untrack(() => cart.load(who));
	});

	let dialog = $state<HTMLDialogElement | null>(null);
	/** What the last "request all" could not get, said under each book. */
	let refused = $state<CartResult[]>([]);
	let done = $state(0);

	function open(): void {
		refused = [];
		done = 0;
		dialog?.showModal();
	}

	async function send(): Promise<void> {
		const results = await cart.send();
		for (const result of results) {
			if (result.ok && result.item.media === 'audio' && result.wishId !== null) {
				rememberWish([result.item.asin], { id: result.wishId, status: 'pending', mine: true });
			}
		}
		refused = results.filter((result) => !result.ok);
		done = results.length - refused.length;
		void refreshBadge();
		void refreshMe();
		onsent?.();
	}

	function reasonOf(asin: string, media: string): string | null {
		const found = refused.find(
			(result) => result.item.asin === asin && result.item.media === media
		);
		if (!found || found.ok) return null;
		return found.message ?? t('error.network');
	}
</script>

<button
	type="button"
	data-cart-button
	onclick={open}
	aria-label={t('shelf.cart.open', { count: cart.items.length })}
	class="fixed right-4 bottom-20 z-30 grid size-15 place-items-center rounded-full border-2 border-surface bg-accent text-accent-fg transition-transform duration-(--motion-press) active:scale-95 desktop:right-8 desktop:bottom-8"
>
	<ShoppingBasket class="size-6.5" aria-hidden="true" />
	{#if cart.items.length > 0}
		<span
			class="absolute -top-1 -right-1 grid h-6 min-w-6 place-items-center rounded-full border-2 border-surface bg-fg px-1 text-xs font-bold text-surface tabular-nums"
			aria-hidden="true">{cart.items.length}</span
		>
	{/if}
</button>

<dialog
	bind:this={dialog}
	aria-labelledby="cart-title"
	onclick={(event) => {
		if (event.target === event.currentTarget) dialog?.close();
	}}
	class="cart-panel m-0 mt-auto max-h-[85dvh] w-full max-w-none rounded-t-sheet border border-border bg-surface-raised p-0 text-fg backdrop:bg-backdrop desktop:mt-0 desktop:ml-auto desktop:h-dvh desktop:max-h-none desktop:w-104 desktop:rounded-t-none desktop:rounded-l-sheet"
>
	<div class="flex max-h-[inherit] flex-col desktop:h-full">
		<header class="flex items-center justify-between gap-3 px-5 pt-4 pb-2">
			<h2 id="cart-title" class="title-section">{t('shelf.cart.title')}</h2>
			<button
				type="button"
				onclick={() => dialog?.close()}
				aria-label={t('shelf.cart.close')}
				class="-mr-2 grid size-11 place-items-center rounded-full text-fg-muted hover:text-fg"
			>
				<X class="size-5" aria-hidden="true" />
			</button>
		</header>

		<div class="min-h-0 flex-1 overflow-y-auto px-5 pb-3">
			<p class="text-sm text-ok" role="status">
				{#if done > 0}
					{done === 1 ? t('shelf.cart.doneOne') : t('shelf.cart.done', { count: done })}
				{/if}
			</p>
			{#if cart.items.length === 0}
				<p class="py-6 text-fg-muted">{t('shelf.cart.empty')}</p>
			{:else}
				<ul class="grid gap-3 py-2">
					{#each cart.items as item (`${item.media}:${item.asin}`)}
						{@const reason = reasonOf(item.asin, item.media)}
						<li class="flex items-center gap-3">
							{#if item.media === 'ebook'}
								<EbookCover portrait={item.portrait_url} square={item.cover_url} />
							{:else}
								<span
									class="grid h-14 w-14 shrink-0 place-items-center overflow-hidden rounded-cover bg-surface-sunken"
								>
									{#if item.cover_url}
										<img
											src={item.cover_url}
											alt=""
											referrerpolicy="no-referrer"
											class="size-full object-cover"
										/>
									{:else}
										<BookAudio class="size-6 text-fg-faint" aria-hidden="true" />
									{/if}
								</span>
							{/if}
							<span class="grid min-w-0 flex-1 text-sm">
								<span class="truncate font-bold">{item.title}</span>
								<span class="truncate text-fg-muted">
									{t(`shelf.kind.${item.media}`)} · {item.authors.join(', ')}
								</span>
								{#if reason}<span class="text-warn">{reason}</span>{/if}
							</span>
							<button
								type="button"
								onclick={() => cart.remove(item)}
								disabled={cart.sending}
								aria-label={t('shelf.cart.remove', { title: item.title })}
								class="grid size-11 shrink-0 place-items-center rounded-full text-fg-muted hover:text-fg"
							>
								<Trash2 class="size-4.5" aria-hidden="true" />
							</button>
						</li>
					{/each}
				</ul>
			{/if}
		</div>

		<footer class="border-t border-border px-5 py-4 pb-[max(1rem,env(safe-area-inset-bottom))]">
			<button
				type="button"
				onclick={send}
				disabled={cart.items.length === 0 || cart.sending}
				class="inline-flex min-h-button w-full items-center justify-center rounded-button bg-accent font-bold text-accent-fg disabled:opacity-50"
			>
				{#if cart.sending}
					{t('shelf.cart.sending')}
				{:else}
					{t('shelf.cart.send', { count: cart.items.length })}
				{/if}
			</button>
		</footer>
	</div>
</dialog>
