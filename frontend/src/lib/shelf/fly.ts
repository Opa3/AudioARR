import { animationOf, reducedMotion } from '#lib/motion.ts';

/*
 * A book put into the cart flies there as a small copy of its cover or spine. Nothing waits for
 * it, the copy takes no pointer, and under reduced motion nothing flies.
 */
export function flyToCart(from: Element | null, to: Element | null): void {
	if (!from || !to || reducedMotion() || typeof from.animate !== 'function') return;
	const start = from.getBoundingClientRect();
	const end = to.getBoundingClientRect();
	if (start.width === 0 || end.width === 0) return;
	const copy = from.cloneNode(true) as HTMLElement;
	copy.removeAttribute('id');
	copy.setAttribute('aria-hidden', 'true');
	copy.inert = true;
	Object.assign(copy.style, {
		position: 'fixed',
		left: `${start.left}px`,
		top: `${start.top}px`,
		width: `${start.width}px`,
		height: `${start.height}px`,
		margin: '0',
		zIndex: '60',
		pointerEvents: 'none'
	});
	document.body.append(copy);
	const x = end.left + end.width / 2 - (start.left + start.width / 2);
	const y = end.top + end.height / 2 - (start.top + start.height / 2);
	const scale = Math.min(1, 28 / Math.max(start.width, start.height));
	const flight = copy.animate(
		[
			{ transform: 'translate(0, 0) scale(1)', opacity: 1 },
			{
				transform: `translate(${x / 2}px, ${y / 2 - 60}px) scale(${(1 + scale) / 2})`,
				opacity: 1,
				offset: 0.5
			},
			{ transform: `translate(${x}px, ${y}px) scale(${scale})`, opacity: 0.4 }
		],
		{ ...animationOf('toTab'), fill: 'forwards' }
	);
	const done = (): void => {
		copy.remove();
		to.animate(
			[{ transform: 'scale(1)' }, { transform: 'scale(1.18)' }, { transform: 'scale(1)' }],
			animationOf('tabPulse')
		);
	};
	flight.finished.then(done, () => copy.remove());
}
