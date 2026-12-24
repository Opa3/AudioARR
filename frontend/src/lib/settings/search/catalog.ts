/**
 * What the search of the settings knows about the pages of the settings.
 *
 * A form (`SectionForm`) is searched field by field, from its definition: a field that gets a
 * label and a help text is found without anything more. What a page draws by hand (a card of
 * the sign-in, the roles, the audible check) is named here as a card: the id of its heading,
 * its title and text. The anchor of a field is the id of its input (`<section>-<field>`), the
 * anchor of a form is the id of its heading (`<section>-title`).
 *
 * `catalog.spec.ts` looks into the pages and stops the tests when a page shows a form that is
 * not named here, so a new form cannot go unsearched.
 */
import type { MessageKey } from '#lib/i18n/translate.ts';
import type { SectionDef } from '../form.ts';
import {
	adaptations,
	adminPush,
	ai,
	audiobookshelf,
	dashboard,
	discoverAi,
	downloads,
	ebooks,
	email,
	filmarr,
	general,
	hardcover,
	hermes,
	library,
	m4b,
	matrix,
	myanonamouse,
	notifications,
	ntfy,
	portal,
	prowlarr,
	qbittorrent,
	sabnzbd,
	search,
	searxng,
	settingsSearch,
	updates,
	upgrades,
	webhook
} from '../sections.ts';
import type { SettingsTabRoute } from '../tabs.ts';

/** A card a page draws by hand. */
export interface CatalogCard {
	/** The id of its heading on the page. */
	anchor: string;
	title: MessageKey;
	text?: MessageKey;
	/** Words that find the card though they are not in its title or text. */
	keywords?: readonly MessageKey[];
}

export type CatalogPart = { form: SectionDef } | { card: CatalogCard };

const form = (def: SectionDef): CatalogPart => ({ form: def });
const card = (part: CatalogCard): CatalogPart => ({ card: part });

/** Every page of the settings, top to bottom as the page shows its parts. */
export const catalog: Record<SettingsTabRoute, readonly CatalogPart[]> = {
	'/settings/connections': [
		form(prowlarr),
		form(qbittorrent),
		form(sabnzbd),
		form(audiobookshelf),
		form(filmarr),
		form(dashboard),
		form(settingsSearch),
		form(updates)
	],
	'/settings/library': [form(library), form(m4b), form(general)],
	'/settings/profiles': [
		card({ anchor: 'profiles-title', title: 'profiles.title', text: 'profiles.description' })
	],
	'/settings/search': [form(search), form(upgrades), form(downloads)],
	'/settings/myanonamouse': [
		card({ anchor: 'mam-status-title', title: 'mam.status.title' }),
		form(myanonamouse)
	],
	'/settings/metadata': [
		card({
			anchor: 'audible-title',
			title: 'settings.audible.title',
			text: 'settings.audible.description'
		}),
		form(hardcover),
		form(adaptations)
	],
	'/settings/ai': [
		form(ai),
		card({
			anchor: 'ai-usage-title',
			title: 'ai.usage.title',
			text: 'ai.usage.description'
		}),
		form(searxng),
		form(discoverAi)
	],
	'/settings/security': [
		card({
			anchor: 'security-oidc',
			title: 'security.oidc.title',
			text: 'security.oidc.text',
			keywords: [
				'security.oidc.issuer',
				'security.oidc.clientId',
				'security.oidc.clientSecret',
				'security.oidc.providerName',
				'security.oidc.usernameClaim',
				'security.oidc.adminGroups',
				'security.oidc.allowedGroups',
				'security.oidc.autoRedirect',
				'security.oidc.logoutAtProvider',
				'security.oidc.redirectUri'
			]
		}),
		card({
			anchor: 'security-abs',
			title: 'security.abs.title',
			text: 'security.abs.text',
			keywords: ['security.abs.enabled', 'security.abs.types']
		}),
		card({
			anchor: 'security-proxy',
			title: 'security.proxy.title',
			text: 'security.proxy.text',
			keywords: [
				'security.proxy.enabled',
				'security.proxy.userHeader',
				'security.proxy.emailHeader',
				'security.proxy.groupsHeader',
				'security.proxy.trusted'
			]
		}),
		card({
			anchor: 'security-account',
			title: 'security.account.title',
			keywords: [
				'security.account.current',
				'security.account.new',
				'security.account.repeat',
				'security.account.submit'
			]
		}),
		card({
			anchor: 'security-api-key',
			title: 'security.apiKey.title',
			text: 'security.apiKey.text',
			keywords: ['security.apiKey.create', 'security.apiKey.delete']
		}),
		card({
			anchor: 'security-sessions',
			title: 'security.sessions.title',
			text: 'security.sessions.text',
			keywords: ['security.sessions.revoke']
		})
	],
	'/settings/roles': [
		card({ anchor: 'roles-list-title', title: 'roles.list' }),
		card({
			anchor: 'roles-mappings-title',
			title: 'roles.mappings',
			text: 'roles.mappingsHelp'
		})
	],
	'/settings/portal': [form(portal), form(ebooks)],
	'/settings/notifications': [
		card({
			anchor: 'message-rules-title',
			title: 'adminMessages.title',
			text: 'adminMessages.text',
			keywords: [
				'adminMessages.available',
				'adminMessages.approval',
				'adminMessages.attention',
				'adminMessages.report',
				'adminMessages.service',
				'adminMessages.service.hint',
				'adminMessages.error',
				'adminMessages.activity'
			]
		}),
		form(adminPush),
		form(email),
		form(matrix),
		form(ntfy),
		form(webhook),
		form(notifications),
		card({ anchor: 'summary-now-title', title: 'summary.admin.try' }),
		card({ anchor: 'deliveries-title', title: 'notifications.log.title' })
	],
	'/settings/hermes': [
		form(hermes),
		card({ anchor: 'hermes-tools', title: 'hermes.tools.title', text: 'hermes.tools.text' }),
		card({
			anchor: 'hermes-setup-title',
			title: 'hermes.setup.title',
			text: 'hermes.setup.text',
			keywords: ['hermes.token.title', 'hermes.mcp.title', 'hermes.webhook.title']
		})
	]
};
