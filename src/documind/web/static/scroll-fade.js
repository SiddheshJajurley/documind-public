// Soft fades at the top and bottom of a scrolling box: each fade grows with the distance left
// to scroll on its side, up to MAX px, so a box at rest at the top shows no top fade. The mask
// itself is CSS (.scroll-fade in app.css); this only sets --fade-top and --fade-bottom.
"use strict";

function scrollFade(box, max = 28) {
  if (!box || box.dataset.scrollFade) return;
  box.dataset.scrollFade = "on";
  box.classList.add("scroll-fade");
  let frame = 0;
  const update = () => {
    const rest = Math.max(0, box.scrollHeight - box.clientHeight - box.scrollTop);
    box.style.setProperty("--fade-top", `${Math.round(Math.min(max, box.scrollTop))}px`);
    box.style.setProperty("--fade-bottom", `${Math.round(Math.min(max, rest))}px`);
  };
  const schedule = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(update); };
  box.addEventListener("scroll", schedule, { passive: true });
  const observer = new ResizeObserver(schedule);
  observer.observe(box);
  for (const child of box.children) observer.observe(child);
  update();
}
