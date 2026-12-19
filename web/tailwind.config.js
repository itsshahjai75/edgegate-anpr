/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx,ts,tsx}'],
  theme: {
    extend: {
      colors: {
        slatebg: '#0b1120',
        panel: '#111827',
        borderdark: '#1f2937',
      },
    },
  },
  plugins: [],
};
