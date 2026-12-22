import type { requestsDe } from './requests.de';

export const requestsEn: Record<keyof typeof requestsDe, string> = {
	'app.request.title': 'Request',
	'app.request.fulfilled': 'arrived {when}',
	'app.request.wholeSeries': 'Whole series'
};
