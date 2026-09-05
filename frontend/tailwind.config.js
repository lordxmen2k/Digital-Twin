/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    "./app/**/*.{ts,tsx}",
    "./components/**/*.{ts,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        background: "hsl(220 20% 6%)",
        foreground: "hsl(220 20% 96%)",
        card: "hsl(220 18% 9%)",
        "card-foreground": "hsl(220 20% 96%)",
        primary: "hsl(195 80% 60%)",
        "primary-foreground": "hsl(220 20% 6%)",
        muted: "hsl(220 14% 14%)",
        "muted-foreground": "hsl(220 12% 60%)",
        accent: "hsl(195 80% 50%)",
        border: "hsl(220 14% 18%)",
        ring: "hsl(195 80% 60%)",
      },
      fontFamily: {
        sans: ["Inter", "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "monospace"],
      },
      animation: {
        "pulse-slow": "pulse 3s cubic-bezier(0.4, 0, 0.6, 1) infinite",
        "fade-in": "fadeIn 0.5s ease-in-out",
        "slide-up": "slideUp 0.3s ease-out",
      },
      keyframes: {
        fadeIn: {
          "0%": { opacity: "0" },
          "100%": { opacity: "1" },
        },
        slideUp: {
          "0%": { transform: "translateY(10px)", opacity: "0" },
          "100%": { transform: "translateY(0)", opacity: "1" },
        },
      },
    },
  },
  plugins: [],
};
