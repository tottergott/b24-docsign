/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        brand: {
          graphite: '#222222',
          gray: '#545454',
          beige: '#F5F5EF',
          white: '#FFFFFF',
          turquoise: '#00C4BB',
          teal: '#02989E',
          deep: '#16575D',
          mustard: '#DCDC14',
          coral: '#FF5757',
        },
      },
      fontFamily: {
        sans: ['Arial', 'Helvetica', 'sans-serif'],
      },
    },
  },
  plugins: [],
};
