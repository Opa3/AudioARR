/** Texts of the messages for the admins: which channel gets what, their devices. */
export const adminMessagesEn = {
	'adminMessages.title': 'What goes where',
	'adminMessages.text':
		'What each channel tells the admins about. A channel that is switched off sends nothing and keeps its choice.',
	'adminMessages.group': 'Message',
	'adminMessages.choose': '{group} over {channel}',
	'adminMessages.off': 'off',
	'adminMessages.channel.push': 'Push',
	'adminMessages.channel.email': 'E-mail',
	'adminMessages.channel.matrix': 'Matrix',
	'adminMessages.channel.ntfy': 'ntfy',
	'adminMessages.channel.webhook': 'Webhook',
	'adminMessages.available': 'Audiobook available',
	'adminMessages.available.hint': 'A wish has arrived in the library',
	'adminMessages.approval': 'Approval',
	'adminMessages.approval.hint': 'A wish waits for your approval',
	'adminMessages.attention': 'Needs you',
	'adminMessages.attention.hint': 'An import or download does not go on without you',
	'adminMessages.report': 'Problem report',
	'adminMessages.report.hint': 'Someone reports a problem with an audiobook',
	'adminMessages.service': 'Services',
	'adminMessages.service.hint': 'Prowlarr, Audiobookshelf or another one goes down or is back',
	'adminMessages.error': 'Errors',
	'adminMessages.error.hint': 'An import, download or task failed',
	'adminMessages.activity': 'Everyday events',
	'adminMessages.activity.hint': 'New wish, download started, search goes on',
	'adminMessages.summary': 'Weekly summary',
	'adminMessages.summary.hint': 'Once a week, when it is switched on below',

	'adminPush.title': 'Push',
	'adminPush.description':
		'Straight to phones and browsers, with no service in between. Goes to every device an admin signed up.',
	'adminPush.enabled': 'Messages to the admins by push',
	'adminPush.devices': 'Devices of the admins',
	'adminPush.devices.empty':
		'No device signed up yet. Open this page on the phone and sign it up there.',
	'adminPush.device': '{login} · {delivered}',
	'adminPush.subscribe': 'Sign up this device',
	'adminPush.unsubscribe': 'Sign off this device',
	'adminPush.own':
		'A device that is signed up also gets your own messages. Choose which under “Your own notifications”.',
	'adminPush.removeLabel': 'Sign off {name}',
	'adminPush.test': 'Test message to all devices',
	'adminPush.testSent.one': 'Test message sent to one device.',
	'adminPush.testSent.many': 'Test message sent to {count} devices.',

	'system.job.servicesCheck': 'Check the services for outages',
	'history.event.serviceDown': 'Service down',
	'history.event.serviceUp': 'Service back',
	'history.event.wishNeedsAttention': 'Needs you'
};
