/** Follow a finger (or the mouse) that drags an element sideways. The element itself is moved
 * by whoever uses the action: it only reports how far the drag went and how it ended.
 *
 * The element needs `touch-action: pan-y`, so the browser keeps scrolling up and down itself
 * and leaves the sideways movement to us. A drag may start anywhere, also on a link or a
 * button: the click that would follow a drag is swallowed. It never starts on a form field,
 * and with the mouse not on text marked `data-selectable` (so it can still be copied). */

export interface SwipeableOptions {
	enabled: boolean;
	/** While dragging: the distance from where it started, in pixels. */
	onmove: (dx: number, dy: number) => void;
	/** The drag ended. `velocity`: horizontal speed at the end in pixels per millisecond,
	 * `width`: the width of the element. A drag the browser took over ends with zeros. */
	onend: (dx: number, dy: number, velocity: number, width: number) => void;
}

const START = 10;
const FIELDS = 'input, select, textarea, label';
/** A click this soon after a drag belongs to the drag. */
const CLICK_AFTER_DRAG = 400;

export function swipeable(
	node: HTMLElement,
	options: SwipeableOptions
): { update: (next: SwipeableOptions) => void; destroy: () => void } {
	let current = options;
	let pointer: number | null = null;
	let dragging = false;
	let startX = 0;
	let startY = 0;
	let lastX = 0;
	let lastTime = 0;
	let velocity = 0;
	let draggedAt = -Infinity;

	function reset(): void {
		if (pointer !== null && node.hasPointerCapture?.(pointer)) node.releasePointerCapture(pointer);
		pointer = null;
		dragging = false;
		velocity = 0;
	}

	function down(event: PointerEvent): void {
		if (!current.enabled || pointer !== null || !event.isPrimary) return;
		if (event.pointerType === 'mouse' && event.button !== 0) return;
		const target = event.target instanceof Element ? event.target : null;
		if (target?.closest(FIELDS)) return;
		if (event.pointerType === 'mouse' && target?.closest('[data-selectable]')) return;
		pointer = event.pointerId;
		startX = lastX = event.clientX;
		startY = event.clientY;
		lastTime = event.timeStamp;
	}

	function move(event: PointerEvent): void {
		if (event.pointerId !== pointer) return;
		const dx = event.clientX - startX;
		const dy = event.clientY - startY;
		if (!dragging) {
			if (Math.abs(dx) < START && Math.abs(dy) < START) return;
			if (Math.abs(dy) >= Math.abs(dx)) {
				// Up or down first: that is scrolling.
				reset();
				return;
			}
			dragging = true;
			node.setPointerCapture?.(event.pointerId);
		}
		const elapsed = event.timeStamp - lastTime;
		if (elapsed > 0) {
			// Smoothed, so one jittery sample at the end does not decide.
			velocity = 0.6 * ((event.clientX - lastX) / elapsed) + 0.4 * velocity;
			lastX = event.clientX;
			lastTime = event.timeStamp;
		}
		event.preventDefault();
		current.onmove(dx, dy);
	}

	function up(event: PointerEvent): void {
		if (event.pointerId !== pointer) return;
		const wasDragging = dragging;
		const dx = event.clientX - startX;
		const dy = event.clientY - startY;
		// A finger that rested before lifting has no speed left.
		const speed = event.timeStamp - lastTime > 120 ? 0 : velocity;
		reset();
		if (wasDragging) {
			draggedAt = event.timeStamp;
			current.onend(dx, dy, speed, node.offsetWidth);
		}
	}

	function cancel(event: PointerEvent): void {
		if (event.pointerId !== pointer) return;
		const wasDragging = dragging;
		reset();
		if (wasDragging) current.onend(0, 0, 0, node.offsetWidth);
	}

	/** Letting go over a link or a button after a drag is not a click on it. */
	function click(event: MouseEvent): void {
		if (event.timeStamp - draggedAt > CLICK_AFTER_DRAG) return;
		draggedAt = -Infinity;
		event.preventDefault();
		event.stopPropagation();
	}

	/** The browser's own dragging of links and pictures would end ours. */
	function nativeDrag(event: DragEvent): void {
		if (current.enabled) event.preventDefault();
	}

	node.addEventListener('pointerdown', down);
	node.addEventListener('pointermove', move);
	node.addEventListener('pointerup', up);
	node.addEventListener('pointercancel', cancel);
	node.addEventListener('click', click, true);
	node.addEventListener('dragstart', nativeDrag);

	return {
		update(next) {
			current = next;
			if (!next.enabled) reset();
		},
		destroy() {
			node.removeEventListener('pointerdown', down);
			node.removeEventListener('pointermove', move);
			node.removeEventListener('pointerup', up);
			node.removeEventListener('pointercancel', cancel);
			node.removeEventListener('click', click, true);
			node.removeEventListener('dragstart', nativeDrag);
		}
	};
}
