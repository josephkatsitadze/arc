/** The ARC wordmark, from brand/arc-yellow.svg (the letters only, cropped to their bounds). */
const PATHS = [
  "M70.9,118.9h20l23.1,43.1h-18.9l-3.4-7.4h-21.6l-3.4,7.4h-18.9L70.9,118.9ZM75,144.1h11.8l-5.9-12.7L75,144.1Z",
  "M156.7,118.9c8.9-.1,16.4,7.3,16.3,16.3,0,3.2-.9,6.1-2.6,8.8-1.7,2.6-4,4.6-6.8,5.9l9.4,12.1h-17.9l-8.1-10.6h-15v10.6h-16.8v-43.1H156.7ZM132,131.5v7.3h20.5q1.5,0,2.6-1c.7-.8,1.1-1.6,1.1-2.6,0-2.1-1.6-3.7-3.7-3.7H132Z",
  "M235.7,144.1c-1.1,14.5-13.8,18.9-29.3,18.9-16.2,0-29.5-4.7-29.5-21v-3.2c0-16.3,13.3-20.9,29.5-21,15.5,0,28.2,4.4,29.3,18.9h-17.2c-1.6-4.2-6.4-5.2-12.1-5.2-6.9,0-12.7,1.3-12.6,8.4v1c-.1,7,5.7,8.3,12.6,8.4,5.7,0,10.5-1,12.1-5.2H235.7Z",
];
export const LOGO_YELLOW = "#dbe355";

export default function Logo({ height = 18, color = LOGO_YELLOW }: { height?: number; color?: string }) {
  return (
    <svg viewBox="45 118 191.5 45.6" height={height} width={(height * 191.5) / 45.6} role="img" aria-label="ARC" style={{ display: "block" }}>
      {PATHS.map((d) => <path key={d} d={d} fill={color} />)}
    </svg>
  );
}
