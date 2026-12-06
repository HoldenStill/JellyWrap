/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      fontFamily: {
        display: ['"Syne"', "system-ui", "sans-serif"],
        sans: ['"Plus Jakarta Sans"', "system-ui", "sans-serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "monospace"],
      },
      colors: {
        surface: {
          950: "#07070a",
          900: "#101016",
          850: "#171720",
          800: "#20202b",
        },
        accent: {
          primary: "#8b5cf6",
          amber: "#f59e0b",
          rose: "#f43f5e",
          cyan: "#22d3ee",
        },
      },
    },
  },
  plugins: [],
};
