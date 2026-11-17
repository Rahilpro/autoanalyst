import Link from "next/link";

type BrandProps = { href?: string; compact?: boolean };

export default function Brand({ href = "/", compact = false }: BrandProps) {
  return (
    <Link href={href} className="brand" aria-label="AutoAnalyst home">
      <svg className="brand-mark" viewBox="0 0 40 40" fill="none" aria-hidden="true" focusable="false">
        <circle cx="20" cy="20" r="17.25" stroke="currentColor" strokeOpacity=".42" strokeWidth="1.5" />
        <path d="M8.5 23.5h5l3.2-7.2 4.1 11 3.6-8.1 2.3 4.3h4.8" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        <path d="m27.6 19.4 3.9 4.1-5.6.5" stroke="#70e4f2" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
        <circle cx="8.5" cy="23.5" r="1.55" fill="#70e4f2" />
        <circle cx="16.7" cy="16.3" r="1.55" fill="#70e4f2" />
        <circle cx="20.8" cy="27.3" r="1.55" fill="currentColor" />
        <circle cx="31.5" cy="23.5" r="1.55" fill="#70e4f2" />
      </svg>
      {!compact && <span className="brand-name">AutoAnalyst</span>}
    </Link>
  );
}
