import type { questionsDe } from './questions.de';

export const questionsEn: Record<keyof typeof questionsDe, string> = {
	'questions.pill': 'A question for you',
	'questions.adminAsks': 'An admin asks',
	'questions.audioarrAsks': 'AudioARR asks',
	'questions.yourAnswer': 'Your answer: {answer}',
	'questions.undo': 'Undo',
	'questions.change': 'Change answer',
	'questions.answerPlaceholder': 'Your answer',
	'questions.send': 'Send answer',
	'questions.obsolete': 'No longer needed',
	'questions.withdrawn': 'Withdrawn',
	'questions.language.de': 'German',
	'questions.language.en': 'English',
	'questions.adjective.de': 'German',
	'questions.adjective.en': 'English',

	'questions.abridged_only.pill': 'Abridged only',
	'questions.abridged_only.text':
		'The audiobook is not out unabridged yet. Is the abridged version ({hours} h) fine too?',
	'questions.abridged_only.textPlain':
		'The audiobook is not out unabridged yet. Is the abridged version fine too?',
	'questions.abridged_only.yes': 'Yes, abridged',
	'questions.abridged_only.no': 'No, rather wait',
	'questions.abridged_only.thanksYes': 'We will take the abridged version.',
	'questions.abridged_only.thanksNo': 'We will wait for the unabridged version and let you know.',
	'questions.abridged_only.later': 'The unabridged version is not out yet.',

	'questions.other_language.pill': 'Only in {offeredName}',
	'questions.other_language.text':
		'The audiobook is not out in {wantedName} yet. Is the {offered} narration fine too?',
	'questions.other_language.yes': 'Yes, in {offeredName}',
	'questions.other_language.no': 'No, rather wait',
	'questions.other_language.thanksYes': 'We will get the {offered} narration.',
	'questions.other_language.thanksNo': 'We will wait for the {wanted} narration and let you know.',
	'questions.other_language.later': 'The {wanted} narration is not out yet.',

	'questions.not_released.pill': 'Comes out later',
	'questions.not_released.text':
		'The new narration only comes out on {date}. Shall we get it then?',
	'questions.not_released.yes': 'Yes, get it then',
	'questions.not_released.no': 'No, thanks',
	'questions.not_released.thanksYes': 'We will get it as soon as it is out.',
	'questions.not_released.thanksNo': 'The request has ended.',

	'questions.in_library.pill': 'Already in Audiobookshelf',
	'questions.in_library.text':
		'The book is already in Audiobookshelf in {offeredName}, as “{title}”. Is that enough for you?',
	'questions.in_library.textSame':
		'The book is already in Audiobookshelf, as “{title}”. Is that enough for you?',
	'questions.in_library.yes': 'Yes, listen now',
	'questions.in_library.no': 'No, the original',
	'questions.in_library.thanksYes': 'Enjoy listening!',
	'questions.in_library.thanksNo': 'We keep looking for the original.',
	'questions.in_library.later': 'We have not found the original yet.',

	'questions.long_not_found.pill': 'Not found for long',
	'questions.long_not_found.text':
		'We have been searching for {days} days and cannot find it anywhere. Shall we keep searching?',
	'questions.long_not_found.yes': 'Yes, keep searching',
	'questions.long_not_found.no': 'End the request',
	'questions.long_not_found.thanksYes': 'We keep searching and let you know.',
	'questions.long_not_found.thanksNo': 'The request has ended.',

	'questions.audio_drama_only.pill': 'Audio drama only',
	'questions.audio_drama_only.text':
		'This only exists as an audio drama with a full cast, not read aloud. Is that fine too?',
	'questions.audio_drama_only.yes': 'Yes, an audio drama is fine',
	'questions.audio_drama_only.no': 'No, thanks',
	'questions.audio_drama_only.thanksYes': 'We will get the audio drama.',
	'questions.audio_drama_only.thanksNo': 'The request ends, nothing is downloaded.',

	'questions.other_narrator.pill': 'Another narration',
	'questions.other_narrator.text':
		'The narration from your request is no longer available. Is another narration fine too?',
	'questions.other_narrator.yes': 'Yes, another narration',
	'questions.other_narrator.no': 'Only this narration',
	'questions.other_narrator.thanksYes': 'We will get another narration.',
	'questions.other_narrator.thanksNo': 'We keep looking for this narration.',
	'questions.other_narrator.later': 'We have not found this narration yet.',

	'questions.collection_only.pill': 'Collection only',
	'questions.collection_only.text':
		'This volume only comes in the collection “{title}”. Shall we get the whole collection?',
	'questions.collection_only.yes': 'Yes, the collection',
	'questions.collection_only.no': 'Only this volume',
	'questions.collection_only.thanksYes': 'We will get the collection.',
	'questions.collection_only.thanksNo': 'We keep looking for the single volume.',
	'questions.collection_only.later': 'The single volume is not out yet.',

	'questions.own_question.pill': 'Question',
	'questions.own_question.text': 'An admin asks: “{text}”',
	'questions.own_question.yes': 'Answer',
	'questions.own_question.no': 'I do not mind',
	'questions.own_question.thanksYes': 'Thanks, the admin has your answer.',
	'questions.own_question.thanksNo': 'Thanks, the admin decides.',

	'questions.not_possible.pill': 'Not possible right now',
	'questions.not_possible.text': 'An admin writes: “{text}”',
	'questions.not_possible.textPlain': 'An admin writes: that is not possible right now, sorry.',
	'questions.not_possible.yes': 'Keep in mind for later',
	'questions.not_possible.no': 'Okay',
	'questions.not_possible.thanksYes': 'Kept in mind.',
	'questions.not_possible.thanksNo': 'All right.',

	'questions.admin.title': 'Ask instead of declining',
	'questions.admin.ask': 'Ask',
	'questions.admin.askOne': 'Ask about “{title}”',
	'questions.admin.reason': 'What do you ask?',
	'questions.admin.help.not_possible':
		'The request is declined. The person can keep the book in mind for later.',
	'questions.admin.help.own_question':
		'The person answers in own words or with “I do not mind”. Then you decide.',
	'questions.admin.help.audio_drama_only':
		'If the person says yes, the audio drama is pinned and approved. No ends the request.',
	'questions.admin.help.other_narrator':
		'If the person says yes, the narrator rule goes. Both answers approve.',
	'questions.admin.help.collection_only':
		'If the person says yes, the collection is requested. Both answers approve.',
	'questions.admin.help.abridged_only': 'AudioARR asks this by itself.',
	'questions.admin.help.other_language': 'AudioARR asks this by itself.',
	'questions.admin.help.not_released': 'AudioARR asks this by itself.',
	'questions.admin.help.in_library': 'AudioARR asks this by itself.',
	'questions.admin.help.long_not_found': 'AudioARR asks this by itself.',
	'questions.admin.loading': 'Loading editions …',
	'questions.admin.noDrama':
		'AudioARR knows no audio drama of this book. Pin it under “Change before approval” first, or ask in your own words.',
	'questions.admin.edition': 'Edition',
	'questions.admin.pickEdition': 'Pick an edition',
	'questions.admin.anyNarration': 'Any other narration',
	'questions.admin.collection': 'Collection',
	'questions.admin.collectionSearch': 'Search the title of the collection',
	'questions.admin.searchButton': 'Search',
	'questions.admin.text.own': 'Your question (the person sees it as written)',
	'questions.admin.text.reason': 'Reason (optional, the person sees it)',
	'questions.admin.text.optional': 'Own words (optional, else AudioARR words the question)',
	'questions.admin.send': 'Ask',
	'questions.admin.sendNo': 'Decline and let them know',
	'questions.admin.section': 'Question',
	'questions.admin.panel': 'Questions',
	'questions.admin.about': 'About “{title}”',
	'questions.admin.askedByAdmin': 'An admin asked, {when}',
	'questions.admin.volumes': 'Volumes with a question: {count}',
	'questions.admin.askedBy': 'Asked by {login}, {when}',
	'questions.admin.askedByAudioarr': 'AudioARR asked, {when}',
	'questions.admin.answer': 'Answer: {answer}',
	'questions.admin.answerText': '“{text}”',
	'questions.admin.waiting': 'No answer yet',
	'questions.admin.reminded': 'Reminded',
	'questions.admin.edit': 'Change words',
	'questions.admin.save': 'Save',
	'questions.admin.withdraw': 'Withdraw',
	'questions.admin.withdrawNo': 'Withdraw, the request waits again',
	'questions.admin.state.open': 'Open',
	'questions.admin.state.answered': 'Answered',
	'questions.admin.state.withdrawn': 'Withdrawn',
	'questions.admin.state.obsolete': 'Done',
	'questions.admin.bulk': 'Not possible right now',
	'questions.admin.bulkReason': 'Reason (optional, the people see it)',
	'questions.admin.bulkSend': 'Decline and let them know',
	'settings.portal.askAutomatically': 'Ask by itself',
	'settings.portal.askAutomaticallyHelp':
		'AudioARR asks the person who requested a book when it comes across something while searching: the book only exists in the other language, or it has been nowhere to be found for 30 days. They answer with one tap in the request app. Off: requests keep waiting and searching quietly. You can always ask yourself.'
};
