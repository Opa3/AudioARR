import type { Wish } from '#lib/api/wishes.ts';
import type { MessageKey } from '#lib/i18n/translate.ts';

type Translate = (key: MessageKey, values?: Record<string, string | number>) => string;

/**
 * The rules a wish was asked with, in words: version, narrator and what it does when its
 * language finds nothing. The note is not a rule and stands on its own.
 */
export function optionLabels(
	wish: Pick<Wish, 'language' | 'wanted_version' | 'wanted_narrator' | 'fallback_language'>,
	t: Translate
): string[] {
	const labels: string[] = [];
	if (wish.wanted_version) labels.push(t(`wish.options.${wish.wanted_version}`));
	if (wish.wanted_narrator) labels.push(t('wish.options.narrator', { name: wish.wanted_narrator }));
	const fallback = wish.fallback_language;
	if (fallback === 'none') {
		labels.push(
			t('wish.options.onlyLanguage', { language: t(`settings.language.${wish.language}`) })
		);
	} else if (fallback && fallback !== wish.language) {
		labels.push(t('wish.options.elseLanguage', { language: t(`settings.language.${fallback}`) }));
	}
	return labels;
}
