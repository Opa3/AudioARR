/** Texts of the watchlist and followed series (AP-182), spread into `en.ts`. */
export const watchlistEn = {
	'watchlist.title': 'Watchlist',
	'watchlist.help':
		'What you save stays here until you request it. AudioARR requests new volumes of series you follow in your name on their release day.',
	'watchlist.empty': 'Nothing saved yet. Open a book and choose “Save for later”.',
	'watchlist.remove': 'Take off the watchlist',
	'watchlist.removeNamed': 'Take “{title}” off the watchlist',
	'watchlist.comesOut': 'out on {date}',
	'watchlist.comesOpen': 'no date yet',
	'watchlist.cameOut': 'out since {date}',
	'watchlist.state.upcoming': 'Requested on its release day',
	'watchlist.state.released': 'Out, request it now',
	'watchlist.state.requested': 'Requested',
	'watchlist.state.owned': 'In the library',
	'watchlist.notAllowed': 'you may not request right now',
	'watchlist.series': 'Series you follow',
	'watchlist.follow': 'Follow series',
	'watchlist.following': 'Following',
	'watchlist.followHelp': 'New volumes go on the watchlist and are requested on their release day',
	'watchlist.followWith': 'Request new volumes automatically',
	'watchlist.followWithHelp':
		'You follow the series: when a volume comes out later, AudioARR requests it in your name on its release day.',
	'watchlist.followingHelp':
		'You follow this series. AudioARR requests new volumes in your name on their release day.',
	'watchlist.followOffer':
		'Follow the series and AudioARR requests new volumes in your name on their release day.',
	'watchlist.unfollow': 'Stop following',
	'watchlist.unfollowNamed': 'Stop following “{name}”'
} as const;
