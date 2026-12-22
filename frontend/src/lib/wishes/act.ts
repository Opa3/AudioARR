/** What the buttons of a wish do: lead to its page, or change it right away. */
import { resolve } from '$app/paths';
import {
	approveWish,
	cancelWish,
	decideFallback,
	rejectWish,
	retryWish,
	type Wish,
	type WishAction
} from '#lib/api/wishes.ts';

/** Where an action leads that happens on the page of the wish; `null` for the others. */
export function actionHref(wish: Wish, action: WishAction): string | null {
	const params = { id: String(wish.id) };
	if (action === 'search') return resolve('/wishes/[id]?search=1', params);
	if (action === 'pick_release') return resolve('/wishes/[id]#releases', params);
	if (action === 'decide') return resolve('/wishes/[id]#decision', params);
	return null;
}

/** Changes the wish and answers how it stands afterwards. `reason` is for a rejection. */
export function performAction(wish: Wish, action: WishAction, reason = ''): Promise<Wish> {
	if (action === 'cancel') return cancelWish(wish.id);
	if (action === 'approve') return approveWish(wish.id);
	if (action === 'reject') return rejectWish(wish.id, reason.trim());
	if (action === 'accept_fallback') return decideFallback(wish.id, true);
	if (action === 'decline_fallback') return decideFallback(wish.id, false);
	return retryWish(wish.id);
}
