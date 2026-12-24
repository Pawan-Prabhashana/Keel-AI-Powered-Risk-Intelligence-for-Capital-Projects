const { fontFamily } = require('tailwindcss/defaultTheme');

/**
 * Tailwind v4 is CSS-first — the real design tokens live in
 * app/globals.css (@theme). This file only keeps the typography plugin and
 * aligns the default font stacks with the Keel next/font variables so any
 * legacy `font-sans` / `font-mono` usage resolves correctly.
 */
/** @type {import('tailwindcss').Config} */
module.exports = {
  theme: {
    extend: {
      fontFamily: {
        sans: ['var(--font-inter)', ...fontFamily.sans],
        display: ['var(--font-space-grotesk)', ...fontFamily.sans],
        mono: ['var(--font-jetbrains)', ...fontFamily.mono],
      },
    },
  },
  plugins: [require('@tailwindcss/typography')],
};
