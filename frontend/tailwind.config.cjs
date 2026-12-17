/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Manrope", "Segoe UI", "sans-serif"],
      },
      colors: {
        ink: "#0B0F17",
        deficit: "#10B981",
        warning: "#F59E0B",
        over: "#EF4444",
        water: "#38BDF8",
      },
    },
  },
  plugins: [],
};
