import { cancelEbook, type Ebook } from '#lib/api/ebooks.ts';
import { problemOf } from '#lib/api/problems.ts';
import { t } from '#lib/i18n/index.svelte.ts';
import { toast } from '#lib/portal/toast.svelte.ts';

/** Takes back the own wish for an e-book; others who asked for it keep theirs. */
export async function withdrawEbook(ebook: Pick<Ebook, 'id' | 'title'>): Promise<void> {
	try {
		await cancelEbook(ebook.id, { onlyMe: true });
	} catch (cause) {
		toast.show({ title: problemOf(cause).message ?? t('error.network'), text: ebook.title });
	}
}
