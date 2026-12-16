/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Plus Jakarta Sans"', "system-ui", "sans-serif"],
        serif: ['"Instrument Serif"', "Georgia", "serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "monospace"],
      },
      boxShadow: {
        panel: "0 18px 40px -24px rgba(28, 25, 23, 0.16), 0 1px 2px 0 rgba(28, 25, 23, 0.05)",
        "panel-dark":
          "0 20px 50px -24px rgba(0, 0, 0, 0.85), inset 0 1px 0 0 rgba(255, 255, 255, 0.06)",
        glow: "0 0 28px -6px rgba(245, 158, 11, 0.45)",
      },
    },
  },
  plugins: [],
};
