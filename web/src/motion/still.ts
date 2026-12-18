/** True when the user (OS or Helix setting) asked for less motion. */
export const still = () =>
  matchMedia('(prefers-reduced-motion: reduce)').matches || document.documentElement.classList.contains('reduced-animations')
