/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        bg: "#0b0d12",
        panel: "#11151c",
        border: "#1f2632",
        muted: "#8b94a7",
      },
    },
  },
  plugins: [],
};
