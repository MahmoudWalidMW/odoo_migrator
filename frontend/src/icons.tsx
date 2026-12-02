import type { SVGProps } from "react"

export type IconProps = SVGProps<SVGSVGElement> & {
  size?: number | string
}

function Svg({
  size = 16,
  filled = false,
  children,
  ...rest
}: IconProps & { filled?: boolean }) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width={size}
      height={size}
      viewBox="0 0 16 16"
      fill={filled ? "currentColor" : "none"}
      stroke={filled ? undefined : "currentColor"}
      strokeWidth={filled ? undefined : 1.5}
      strokeLinecap={filled ? undefined : "round"}
      strokeLinejoin={filled ? undefined : "round"}
      aria-hidden="true"
      {...rest}
    >
      {children}
    </svg>
  )
}

export function Analytics(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M2 13.5h12" />
      <path d="M4.5 11V8" />
      <path d="M8 11V5.5" />
      <path d="M11.5 11V3.5" />
    </Svg>
  )
}

export function ArrowLeft(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M13 8H3" />
      <path d="M7 4L3 8l4 4" />
    </Svg>
  )
}

export function ArrowRight(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M3 8h10" />
      <path d="M9 4l4 4-4 4" />
    </Svg>
  )
}

export function Checkmark(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M3.2 8.4l3 3.1 6.6-6.8" />
    </Svg>
  )
}

export function CheckmarkFilled(props: IconProps) {
  return (
    <Svg filled {...props}>
      <path
        fillRule="evenodd"
        clipRule="evenodd"
        d="M8 1a7 7 0 100 14A7 7 0 008 1zm3.6 5.2a.75.75 0 00-1.08-1.04L7 8.8 5.48 7.22a.75.75 0 00-1.06 1.06l2.06 2.1a.75.75 0 001.08 0l4.04-4.18z"
      />
    </Svg>
  )
}

export function CheckmarkOutline(props: IconProps) {
  return (
    <Svg {...props}>
      <circle cx="8" cy="8" r="6" />
      <path d="M5.4 8.2l1.8 1.9 3.6-3.8" />
    </Svg>
  )
}

export function ChevronDown(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M4 6l4 4 4-4" />
    </Svg>
  )
}

export function ChevronRight(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M6 4l4 4-4 4" />
    </Svg>
  )
}

export function CircleDash(props: IconProps) {
  return (
    <Svg {...props}>
      <circle cx="8" cy="8" r="6" strokeDasharray="2.5 2" />
    </Svg>
  )
}

export function Clean(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M10.5 2.5l3 3-6.5 6.5H4v-3l6.5-6.5z" />
      <path d="M2.5 13.5h11" />
    </Svg>
  )
}

export function Close(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M4 4l8 8" />
      <path d="M12 4l-8 8" />
    </Svg>
  )
}

export function Code(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M5.5 4.5L2 8l3.5 3.5" />
      <path d="M10.5 4.5L14 8l-3.5 3.5" />
      <path d="M9 3.5L7 12.5" />
    </Svg>
  )
}

export function Copy(props: IconProps) {
  return (
    <Svg {...props}>
      <rect x="5.5" y="5.5" width="8" height="8" rx="1" />
      <path d="M3.5 10.5H3a1 1 0 01-1-1V3a1 1 0 011-1h6.5a1 1 0 011 1v.5" />
    </Svg>
  )
}

export function Document(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M4 2.5h5.5l2.5 2.5v8.5a1 1 0 01-1 1H4a1 1 0 01-1-1v-10a1 1 0 011-1z" />
      <path d="M9.5 2.5V5H12" />
      <path d="M5.5 8h5" />
      <path d="M5.5 10.5h3.5" />
    </Svg>
  )
}

export function Download(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M8 2.5v7.5" />
      <path d="M5 7.5l3 3 3-3" />
      <path d="M3 13h10" />
    </Svg>
  )
}

export function ErrorFilled(props: IconProps) {
  return (
    <Svg filled {...props}>
      <path
        fillRule="evenodd"
        clipRule="evenodd"
        d="M8 1a7 7 0 100 14A7 7 0 008 1zm2.72 4.28a.75.75 0 010 1.06L9.06 8l1.66 1.66a.75.75 0 11-1.06 1.06L8 9.06l-1.66 1.66a.75.75 0 11-1.06-1.06L6.94 8 5.28 6.34a.75.75 0 011.06-1.06L8 6.94l1.66-1.66a.75.75 0 011.06 0z"
      />
    </Svg>
  )
}

export function InformationFilled(props: IconProps) {
  return (
    <Svg filled {...props}>
      <path
        fillRule="evenodd"
        clipRule="evenodd"
        d="M8 1a7 7 0 100 14A7 7 0 008 1zm0 3.25a.85.85 0 110 1.7.85.85 0 010-1.7zM7.25 7.25a.75.75 0 011.5 0v4a.75.75 0 01-1.5 0v-4z"
      />
    </Svg>
  )
}

export function Moon(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M12.5 10.2A5 5 0 015.8 3.5 5.5 5.5 0 1012.5 10.2z" />
    </Svg>
  )
}

export function RadioButton(props: IconProps) {
  return (
    <Svg {...props}>
      <circle cx="8" cy="8" r="5.5" />
    </Svg>
  )
}

export function Renew(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M13 6.5A5 5 0 004.5 4.5" />
      <path d="M13 3.5v3h-3" />
      <path d="M3 9.5a5 5 0 008.5 2" />
      <path d="M3 12.5v-3h3" />
    </Svg>
  )
}

export function Reset(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M4 6.5a5 5 0 11.7 5.3" />
      <path d="M3.5 3.5v3h3" />
    </Svg>
  )
}

export function Save(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M3 2.5h8.5L13.5 4.5V13a.5.5 0 01-.5.5H3a.5.5 0 01-.5-.5V3a.5.5 0 01.5-.5z" />
      <path d="M5 2.5v3.5h5V2.5" />
      <path d="M5 13.5V9.5h6v4" />
    </Svg>
  )
}

export function Settings(props: IconProps) {
  return (
    <Svg {...props}>
      <circle cx="8" cy="8" r="2.2" />
      <path d="M8 2v1.3M8 12.7V14M2 8h1.3M12.7 8H14M3.8 3.8l.9.9M11.3 11.3l.9.9M12.2 3.8l-.9.9M4.7 11.3l-.9.9" />
    </Svg>
  )
}

export function Sun(props: IconProps) {
  return (
    <Svg {...props}>
      <circle cx="8" cy="8" r="2.8" />
      <path d="M8 2v1.2M8 12.8V14M2 8h1.2M12.8 8H14M3.8 3.8l.9.9M11.3 11.3l.9.9M12.2 3.8l-.9.9M4.7 11.3l-.9.9" />
    </Svg>
  )
}

export function Tools(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M9.8 3.2a2.8 2.8 0 00-3.3 3.7L3 10.4a1.1 1.1 0 001.6 1.6l3.5-3.5a2.8 2.8 0 003.7-3.3l-1.5 1.5-1.4-1.4 1.5-1.5z" />
    </Svg>
  )
}

export function WarningAlt(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M8 2.5L14 13H2L8 2.5z" />
      <path d="M8 6.5v3" />
      <path d="M8 11.2h.01" />
    </Svg>
  )
}

export function WarningFilled(props: IconProps) {
  return (
    <Svg filled {...props}>
      <path
        fillRule="evenodd"
        clipRule="evenodd"
        d="M8 1.5a1 1 0 01.87.5l5.7 9.9A1 1 0 0113.7 13.4H2.3a1 1 0 01-.87-1.5l5.7-9.9A1 1 0 018 1.5zm-.75 4.25a.75.75 0 011.5 0v3.25a.75.75 0 01-1.5 0V5.75zm.75 6a.85.85 0 110-1.7.85.85 0 010 1.7z"
      />
    </Svg>
  )
}
