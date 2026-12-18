/** Glass for dialogs: the refraction filter the lens (glass.css) bends the page behind it with. */

// Refraction: low-frequency noise bends the backdrop a little, strongest where the noise peaks
const svg = '<svg width="0" height="0" style="position:absolute" aria-hidden="true"><filter id="m-refract" x="0" y="0" width="100%" height="100%" color-interpolation-filters="sRGB">'
  + '<feTurbulence type="fractalNoise" baseFrequency="0.006 0.009" numOctaves="2" seed="7" result="n"/>'
  + '<feGaussianBlur in="n" stdDeviation="2" result="s"/>'
  + '<feDisplacementMap in="SourceGraphic" in2="s" scale="28" xChannelSelector="R" yChannelSelector="G"/></filter></svg>'

const mount = () => document.body.insertAdjacentHTML('beforeend', svg)
if (document.body) mount()
else addEventListener('DOMContentLoaded', mount, { once: true })
