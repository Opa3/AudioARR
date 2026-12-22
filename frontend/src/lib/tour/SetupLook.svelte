<script lang="ts">
	import Segmented from '#lib/components/Segmented.svelte';
	import { i18n, localeNames, locales, t } from '#lib/i18n/index.svelte.ts';
	import { appThemes, theme, themes } from '#lib/theme.svelte.ts';

	/**
	 * First card of an introduction: the language of the app and light or dark. Both apply at
	 * once and are kept in this browser, the same as in the profile and the account menu. The
	 * request app offers its default first, in its own words (Dunkel, Hell, Wie mein Gerät).
	 */
	const themeOptions = $derived(
		theme.area === 'app'
			? appThemes.map((choice) => ({ value: choice, label: t(`portal.theme.${choice}`) }))
			: themes.map((choice) => ({ value: choice, label: t(`theme.short.${choice}`) }))
	);
</script>

<div class="grid gap-3">
	<Segmented
		label={t('tour.setup.appLanguage')}
		value={i18n.locale}
		options={locales.map((locale) => ({ value: locale, label: localeNames[locale] }))}
		onchange={(locale) => (i18n.locale = locale)}
	/>
	<Segmented
		label={t(theme.area === 'app' ? 'portal.profile.look' : 'theme.label')}
		value={theme.current}
		options={themeOptions}
		onchange={(choice) => (theme.current = choice)}
	/>
</div>
