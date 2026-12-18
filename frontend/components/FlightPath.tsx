const PATH = "M 60 190 C 220 20, 500 20, 660 150";

// Açılış ekranı: rota boyunca uçan uçak
export default function FlightPath() {
  return (
    <svg viewBox="0 0 720 240" className="w-full max-w-xl" role="img" aria-label="A plane leaving your city">
      <path d={PATH} fill="none" stroke="#8f7e4f" strokeWidth="3" strokeLinecap="round" className="route" />
      <circle cx="60" cy="190" r="9" fill="#021f42" />
      <circle cx="660" cy="150" r="9" fill="#524632" />
      <text x="60" y="220" fill="#021f42" fontSize="16" fontWeight="700" textAnchor="middle">Your city</text>
      <text x="660" y="180" fill="#021f42" fontSize="16" fontWeight="700" textAnchor="middle">Your next route</text>
      <g>
        <path transform="scale(1.6)" fill="#021f42" d="M14 0 L-8 -3 L-12 -11 L-15 -11 L-12 -3 L-18 -2 L-21 -6 L-23 -6 L-21 0 L-23 6 L-21 6 L-18 2 L-12 3 L-15 11 L-12 11 L-8 3 Z" />
        <animateMotion dur="5s" repeatCount="indefinite" rotate="auto" path={PATH} />
      </g>
    </svg>
  );
}
