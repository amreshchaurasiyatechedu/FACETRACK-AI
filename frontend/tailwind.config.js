/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          burgundy: "var(--ft-burgundy)",
          rose: "var(--ft-rose)",
          sky: "var(--ft-sky)",
          "light-blue": "var(--ft-light-blue)",
          ice: "var(--ft-ice)",
          forest: "var(--ft-forest)",
          "deep-green": "var(--ft-deep-green)",
        },
      },
    },
  },
  plugins: [],
};
