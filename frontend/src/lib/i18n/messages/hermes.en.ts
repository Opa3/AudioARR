/** Texts of the connection to a chat agent (docs/hermes.md), spread into `en.ts`. */
export const hermesEn = {
	'settings.tab.hermes': 'Hermes',
	'settings.hermes.title': 'Chat agent (Hermes)',
	'settings.hermes.description':
		'A chat agent such as Hermes Agent searches and requests audiobooks for you, for example from Matrix: “Get me book X”. AudioARR reports back to it what becomes of the request.',
	'settings.hermes.enabled': 'Offer tools to the agent',
	'settings.hermes.enabledHelp':
		'The agent may search, request audiobooks, say what is new, what is downloading, what comes out soon and whether everything is running, and cancel its own requests. With e-books on, it requests those too. While switched off, the address does not exist.',
	'settings.hermes.user': 'Requests count for',
	'settings.hermes.userHelp':
		'Login the requests of the agent are filed under in AudioARR, for example your own. Empty: hermes. They need no approval.',
	'settings.hermes.interventions': 'Interventions and deleting',
	'settings.hermes.persons': 'People',
	'settings.hermes.adminTools': 'Allow decisions through the agent',
	'settings.hermes.adminToolsHelp':
		'The agent may answer what waits for an admin: stopped imports and import conflicts, ambiguous hits and folders, approvals. For that it may search and grab releases, look through, pause and resume the downloads, import folders, cancel any request and put an intervention off. It acts only on your explicit answer in the chat. Only switch this on if only admins talk to the agent or “Tell people apart” is on.',
	'settings.hermes.deletions': 'Allow deleting',
	'settings.hermes.deletionsHelp':
		'The agent may take an audiobook out of the library. It asks first, and the folder goes into the trash, from where you can bring it back. At most five books an hour.',
	'settings.hermes.people': 'Tell people apart',
	'settings.hermes.peopleHelp':
		'Off: every message to the agent counts as yours, requests run under the login above. On: the agent says with every call who wrote, and AudioARR requests under that person’s login, with their rights and limits. Who may do what is set under Users. First enter yourself there with your name in the chat and “Everything”.',
	'settings.hermes.reports': 'Reports to the agent',
	'settings.hermes.webhookEnabled': 'Send reports',
	'settings.hermes.webhookEnabledHelp':
		'Only for requests that came through the agent: available, nothing found yet, problem, cancelled, and the question whether the edition in the other language will do. With decisions through the agent, for every request: a stopped import and a request waiting for approval, each with its options. Always: a service is away or back.',
	'settings.hermes.allRequests': 'Report every request',
	'settings.hermes.allRequestsHelp':
		'Also report what becomes of requests made in the web interface. Questions still go only to the person who requested.',
	'settings.hermes.webhookUrl': 'Webhook of the agent',
	'settings.hermes.webhookUrlHelp':
		'Address of the route in Hermes, as AudioARR reaches it. The name at the end is the name of the route.',
	'settings.hermes.webhookSecret': 'Secret of the route',
	'settings.hermes.webhookSecretHelp':
		'The same secret as in the route in Hermes. AudioARR signs every report with it.',
	'settings.hermes.language': 'Language of the reports',
	'settings.hermes.languageHelp': 'AudioARR writes the finished sentences in this language.',
	'hermes.setup.title': 'Set up in Hermes',
	'hermes.setup.text':
		'Three entries in Hermes, then a message to the agent is all it takes. The guide with every detail is docs/hermes.md.',
	'hermes.token.title': '1. Token for the agent',
	'hermes.token.text':
		'The agent signs in with this token. With it, it can only do what the tools allow, not the whole API.',
	'hermes.token.none': 'No token has been created.',
	'hermes.token.set': 'A token has been created.',
	'hermes.token.create': 'Create token',
	'hermes.token.replace': 'Create new token',
	'hermes.token.replaceConfirm':
		'The current token stops working. The agent needs the new one in its configuration.',
	'hermes.token.delete': 'Delete token',
	'hermes.token.deleteConfirm': 'Delete the token? The agent can no longer reach AudioARR.',
	'hermes.token.created': 'New token. Copy it now, it will not be shown again:',
	'hermes.token.label': 'Token',
	'hermes.mcp.title': '2. Add AudioARR as an MCP server',
	'hermes.mcp.text':
		'In ~/.hermes/config.yaml. The address has to be the one Hermes reaches AudioARR at.',
	'hermes.webhook.title': '3. Create the route for the reports',
	'hermes.webhook.text':
		'Also in ~/.hermes/config.yaml. You choose the secret yourself and enter it above. With deliver_only Hermes passes the finished sentence on to Matrix without a detour through the language model, with mirror_to_session the agent then knows what you are answering.',
	'hermes.snippet.label': 'Part of the configuration',
	'hermes.copy': 'Copy',
	'hermes.copied': 'Copied',
	'hermes.tools.title': 'Tools',
	'hermes.tools.text': 'What Hermes can do through AudioARR.',
	'hermes.tools.readOnly': 'read only',
	'hermes.tools.changes': 'changes something',
	'hermes.tools.destructive': 'removes something',
	'hermes.tools.switch.decisions': 'only with "Allow decisions through the agent"',
	'hermes.tools.switch.deletions': 'only with "Allow deleting"',
	'hermes.tools.switch.ebooks': 'only with e-books switched on',
	'hermes.tool.search_audiobooks': 'Search audiobooks in the Audible catalog',
	'hermes.tool.request_audiobook': 'Request an audiobook or a whole series',
	'hermes.tool.list_requests': 'List requests with their state',
	'hermes.tool.get_request': 'Look at one request in detail',
	'hermes.tool.get_status': 'Say where a title stands, by its name',
	'hermes.tool.queue': 'Say what is downloading and what is stuck',
	'hermes.tool.whats_new': 'Say what is new in Audiobookshelf',
	'hermes.tool.whats_coming': 'Say what comes out in the next days',
	'hermes.tool.service_status': 'Say whether every service is reachable',
	'hermes.tool.answer_language_question':
		'Answer the question about the other language, once you have answered',
	'hermes.tool.answer_question':
		"Answer other questions about the agent's requests, once you have answered",
	'hermes.tool.cancel_request':
		'Cancel a request that came through the agent (with decisions through the agent: any)',
	'hermes.tool.request_ebook': 'Request an e-book',
	'hermes.tool.cancel_ebook': 'Take back an e-book request',
	'hermes.tool.delete_audiobook': 'Put an audiobook into the trash, after asking',
	'hermes.tool.put_off_decision': 'Put an intervention off until later',
	'hermes.tool.list_decisions': 'List what waits for a decision',
	'hermes.tool.get_decision': 'Look at one decision and its options',
	'hermes.tool.find_releases': 'Look at the releases found for a request, or search anew',
	'hermes.tool.grab_release': 'Grab one of the releases found',
	'hermes.tool.decide_import':
		'Decide a stopped import: import anyway, choose a folder or run it again',
	'hermes.tool.browse_downloads': 'Look through the downloads',
	'hermes.tool.import_folder': 'Import a folder from the downloads',
	'hermes.tool.decide_request': 'Approve or reject a request',
	'hermes.tool.search_again': 'Search again for a request',
	'hermes.tool.pause_downloads': "Pause AudioARR's downloads",
	'hermes.tool.resume_downloads': 'Resume paused downloads',
	'users.hermes.title': 'Chat agent (Hermes)',
	'users.hermes.chatName': 'Name in the chat',
	'users.hermes.chatNameHelp':
		'How the agent names the person, for example the Matrix id @alex:example.org.',
	'users.hermes.access': 'Through the agent',
	'users.hermes.none': 'Nothing',
	'users.hermes.request': 'Search and request',
	'users.hermes.admin': 'Everything, like an admin',
	'users.hermes.noneHelp': 'The agent refuses everything the person writes.',
	'users.hermes.requestHelp':
		'Requests under their own login, with the rights, limits and approval of the request app. Sees and cancels only their own requests.',
	'users.hermes.adminHelp':
		'Everything the agent can do. Requests are approved at once. Decisions only while they are on under Settings → Hermes.',
	'users.hermes.off': 'Applies once “Tell people apart” is on under Settings → Hermes.',
	'users.hermes.needsName': 'Without a name in the chat the agent does not recognise the person.',
	'notifications.toAgent': 'Agent',
	'history.event.wishNotFound': 'Nothing found yet',
	'history.event.libraryDeleted': 'Deleted, in the trash',
	'history.event.ebookNotFound': 'No e-book found yet',
	'history.event.decisionPutOff': 'Intervention put off',
	'history.event.decisionReminder': 'Reminded of an intervention',
	'history.event.hermesFollow': 'Chat agent reports the state',
	'history.event.downloadsPaused': 'Downloads paused',
	'history.event.downloadsResumed': 'Downloads resumed'
} as const;
