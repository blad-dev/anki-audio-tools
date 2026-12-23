// Dragging one of a column's boxes to another place by its grip.
const EDGE = 48; // px from the window's edge where the page scrolls along
const PACE = 9; // px a frame

/** ``box`` follows the pointer that takes ``grip``, and the boxes it passes make room; ``drop`` gets its new place. */
export function draggable(grip: HTMLElement, box: HTMLElement, drop: (to: number) => void): void {
  grip.addEventListener("pointerdown", (event) => {
    const boxes = [...box.parentElement!.children] as HTMLElement[];
    if (event.button || boxes.length < 2) return;
    const from = boxes.indexOf(box);
    const places = boxes.map((each) => ({ top: each.offsetTop, height: each.offsetHeight }));
    const { top, height } = places[from]!;
    const last = places[places.length - 1]!;
    const room = height + places[1]!.top - places[0]!.top - places[0]!.height;
    const start = event.clientY + scrollY;
    let pointer = event.clientY;
    let to = from;
    let frame = 0;
    const place = (): void => {
      const by = Math.max(places[0]!.top - top, Math.min(pointer + scrollY - start, last.top + last.height - height - top));
      to = from;
      boxes.forEach((each, index) => {
        const centre = places[index]!.top + places[index]!.height / 2;
        let shift = 0;
        if (index === from) shift = by;
        else if (index > from && top + by + height > centre) [to, shift] = [index, -room];
        else if (index < from && top + by < centre) [to, shift] = [Math.min(to, index), room];
        each.style.transform = shift ? `translateY(${shift}px)` : "";
      });
    };
    const scroll = (): void => {
      const by = pointer < EDGE ? -PACE : pointer > innerHeight - EDGE ? PACE : 0;
      if (by) {
        scrollBy(0, by);
        place();
      }
      frame = requestAnimationFrame(scroll);
    };
    const move = (moved: PointerEvent): void => {
      pointer = moved.clientY;
      place();
    };
    const end = (ended: Event): void => {
      cancelAnimationFrame(frame);
      grip.removeEventListener("pointermove", move);
      for (const type of ["pointerup", "pointercancel"]) grip.removeEventListener(type, end);
      box.classList.remove("sae-dragged");
      box.parentElement?.classList.remove("sae-dragging");
      for (const each of boxes) each.style.transform = "";
      if (ended.type === "pointerup" && to !== from) drop(to);
    };
    grip.setPointerCapture(event.pointerId);
    grip.addEventListener("pointermove", move);
    for (const type of ["pointerup", "pointercancel"]) grip.addEventListener(type, end);
    box.classList.add("sae-dragged");
    box.parentElement!.classList.add("sae-dragging");
    frame = requestAnimationFrame(scroll);
  });
}
