import {
  Children,
  createContext,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type ChangeEvent,
  type ComponentType,
  type HTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type TableHTMLAttributes,
  type TdHTMLAttributes,
  type TextareaHTMLAttributes,
  type ThHTMLAttributes,
} from "react"
import { createPortal } from "react-dom"
import { CheckmarkFilled, ChevronDown, ChevronRight, Close, Copy, RadioButton, CircleDash } from "./icons"

/* ------------------------------------------------------------------ */
/* Theme                                                              */
/* ------------------------------------------------------------------ */
export function Theme({ theme = "g10", children }: { theme?: string; children: ReactNode }) {
  return <div className={`om--${theme}`}>{children}</div>
}

/* ------------------------------------------------------------------ */
/* Button                                                             */
/* ------------------------------------------------------------------ */
type ButtonKind = "primary" | "secondary" | "tertiary" | "ghost" | "danger" | "danger--ghost"
type ButtonSize = "sm" | "md" | "lg" | "xl"

export type ButtonProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, "type"> & {
  kind?: ButtonKind
  size?: ButtonSize
  type?: "button" | "submit" | "reset"
  renderIcon?: ComponentType<{ size?: number; className?: string }>
  hasIconOnly?: boolean
  iconDescription?: string
}

export function Button({
  kind = "primary",
  size = "md",
  type = "button",
  renderIcon: Icon,
  hasIconOnly,
  iconDescription,
  className = "",
  children,
  ...rest
}: ButtonProps) {
  const iconOnly = hasIconOnly || (!children && Boolean(Icon))
  const classes = [
    "om--btn",
    `om--btn--${kind}`,
    `om--btn--${size}`,
    iconOnly ? "om--btn--icon-only" : "",
    className,
  ]
    .filter(Boolean)
    .join(" ")

  return (
    <button
      type={type}
      className={classes}
      aria-label={rest["aria-label"] || (iconOnly ? iconDescription : undefined)}
      {...rest}
    >
      {children}
      {Icon && <Icon size={16} className="om--btn__icon" aria-hidden="true" />}
    </button>
  )
}

/* ------------------------------------------------------------------ */
/* Tag                                                                */
/* ------------------------------------------------------------------ */
type TagType = "green" | "red" | "blue" | "purple" | "cool-gray" | "warm-gray" | "gray"

export function Tag({
  type = "cool-gray",
  size = "md",
  renderIcon: Icon,
  className = "",
  children,
  ...rest
}: HTMLAttributes<HTMLSpanElement> & {
  type?: TagType
  size?: "sm" | "md" | "lg"
  renderIcon?: ComponentType<{ size?: number; className?: string }>
}) {
  return (
    <span className={`om--tag om--tag--${type} om--tag--${size} ${className}`.trim()} {...rest}>
      {Icon && <Icon size={12} className="om--tag__custom-icon" aria-hidden="true" />}
      <span className="om--tag__label">{children}</span>
    </span>
  )
}

/* ------------------------------------------------------------------ */
/* Tile                                                               */
/* ------------------------------------------------------------------ */
export function Tile({ className = "", children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div className={`om--tile ${className}`.trim()} {...rest}>
      {children}
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* TextInput & TextArea                                               */
/* ------------------------------------------------------------------ */
export function TextInput({
  id,
  labelText,
  helperText,
  size = "md",
  className = "",
  ...rest
}: Omit<InputHTMLAttributes<HTMLInputElement>, "size"> & {
  id: string
  labelText: ReactNode
  helperText?: ReactNode
  size?: "sm" | "md" | "lg"
}) {
  return (
    <div className="om--form-item om--text-input-wrapper">
      {labelText && (
        <label htmlFor={id} className="om--label">
          {labelText}
        </label>
      )}
      <div className="om--text-input__field-wrapper">
        <input id={id} className={`om--text-input om--text-input--${size} ${className}`.trim()} {...rest} />
      </div>
      {helperText && <div className="om--form__helper-text">{helperText}</div>}
    </div>
  )
}

export function TextArea({
  id,
  labelText,
  helperText,
  className = "",
  ...rest
}: TextareaHTMLAttributes<HTMLTextAreaElement> & {
  id: string
  labelText: ReactNode
  helperText?: ReactNode
}) {
  return (
    <div className="om--form-item">
      {labelText && (
        <label htmlFor={id} className="om--label">
          {labelText}
        </label>
      )}
      <div className="om--text-area__wrapper">
        <textarea id={id} className={`om--text-area__textarea ${className}`.trim()} {...rest} />
      </div>
      {helperText && <div className="om--form__helper-text">{helperText}</div>}
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* Checkbox                                                           */
/* ------------------------------------------------------------------ */
export function Checkbox({
  id,
  labelText,
  checked,
  onChange,
  disabled,
  className = "",
}: {
  id: string
  labelText: ReactNode
  checked?: boolean
  onChange?: (e: ChangeEvent<HTMLInputElement>, data: { checked: boolean; id: string }) => void
  disabled?: boolean
  className?: string
}) {
  return (
    <div className={`om--form-item om--checkbox-wrapper ${className}`.trim()}>
      <input
        id={id}
        type="checkbox"
        className="om--checkbox"
        checked={Boolean(checked)}
        disabled={disabled}
        onChange={(e) => onChange?.(e, { checked: e.target.checked, id })}
      />
      <label htmlFor={id} className="om--checkbox-label">
        <span className="om--checkbox-label-text">{labelText}</span>
      </label>
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* Modal & ComposedModal                                              */
/* ------------------------------------------------------------------ */
export function ComposedModal({
  open,
  onClose,
  size = "md",
  selectorPrimaryFocus,
  className = "",
  children,
}: {
  open: boolean
  onClose?: () => void
  size?: "xs" | "sm" | "md" | "lg"
  selectorPrimaryFocus?: string
  className?: string
  children: ReactNode
}) {
  const containerRef = useRef<HTMLDivElement>(null)
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose

  useEffect(() => {
    if (!open) return
    const prevFocus = document.activeElement as HTMLElement | null
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onCloseRef.current?.()
    }
    window.addEventListener("keydown", onKey)
    const t = window.setTimeout(() => {
      if (selectorPrimaryFocus) {
        const target = containerRef.current?.querySelector<HTMLElement>(selectorPrimaryFocus)
        target?.focus()
      }
    }, 10)
    return () => {
      window.removeEventListener("keydown", onKey)
      window.clearTimeout(t)
      prevFocus?.focus?.()
    }
  }, [open, selectorPrimaryFocus])

  if (!open) return null

  return createPortal(
    <div
      className={`om--modal is-visible ${className}`.trim()}
      role="presentation"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose?.()
      }}
    >
      <div
        ref={containerRef}
        className={`om--modal-container om--modal-container--${size}`}
        role="dialog"
        aria-modal="true"
      >
        {children}
      </div>
    </div>,
    document.body,
  )
}

export function ModalHeader({
  title,
  label,
  buttonOnClick,
}: {
  title: ReactNode
  label?: ReactNode
  buttonOnClick?: () => void
}) {
  return (
    <div className="om--modal-header">
      {label && <p className="om--modal-header__label">{label}</p>}
      <h2 className="om--modal-header__heading">{title}</h2>
      <button
        type="button"
        className="om--modal-close"
        aria-label="Close"
        onClick={buttonOnClick}
      >
        <Close size={18} aria-hidden="true" />
      </button>
    </div>
  )
}

export function ModalBody({ children }: { children: ReactNode }) {
  return <div className="om--modal-content">{children}</div>
}

export function ModalFooter({ children }: { children: ReactNode }) {
  return <div className="om--modal-footer">{children}</div>
}

export function Modal({
  open,
  onRequestClose,
  onRequestSubmit,
  modalHeading,
  modalLabel,
  primaryButtonText = "Save",
  secondaryButtonText = "Cancel",
  primaryButtonDisabled,
  danger,
  passiveModal,
  size = "md",
  selectorPrimaryFocus,
  className = "",
  children,
}: {
  open: boolean
  onRequestClose?: () => void
  onRequestSubmit?: () => void
  modalHeading?: ReactNode
  modalLabel?: ReactNode
  primaryButtonText?: ReactNode
  secondaryButtonText?: ReactNode
  primaryButtonDisabled?: boolean
  danger?: boolean
  passiveModal?: boolean
  size?: "xs" | "sm" | "md" | "lg"
  selectorPrimaryFocus?: string
  className?: string
  role?: string
  "aria-label"?: string
  children: ReactNode
}) {
  return (
    <ComposedModal
      open={open}
      onClose={onRequestClose}
      size={size}
      selectorPrimaryFocus={selectorPrimaryFocus}
      className={className}
    >
      <ModalHeader title={modalHeading} label={modalLabel} buttonOnClick={onRequestClose} />
      <ModalBody>{children}</ModalBody>
      {!passiveModal && (
        <ModalFooter>
          <Button kind="secondary" onClick={onRequestClose}>
            {secondaryButtonText}
          </Button>
          <Button
            kind={danger ? "danger" : "primary"}
            disabled={primaryButtonDisabled}
            onClick={onRequestSubmit}
          >
            {primaryButtonText}
          </Button>
        </ModalFooter>
      )}
    </ComposedModal>
  )
}

/* ------------------------------------------------------------------ */
/* Tabs                                                               */
/* ------------------------------------------------------------------ */
const TabsCtx = createContext<{ index: number; setIndex: (i: number) => void }>({
  index: 0,
  setIndex: () => {},
})

export function Tabs({
  selectedIndex,
  onChange,
  children,
}: {
  selectedIndex?: number
  onChange?: (data: { selectedIndex: number }) => void
  children: ReactNode
}) {
  const [internal, setInternal] = useState(0)
  const index = selectedIndex ?? internal
  const setIndex = (i: number) => {
    setInternal(i)
    onChange?.({ selectedIndex: i })
  }
  return <TabsCtx.Provider value={{ index, setIndex }}>{children}</TabsCtx.Provider>
}

export function TabList({
  children,
  className = "",
  style,
  "aria-label": ariaLabel,
}: HTMLAttributes<HTMLDivElement> & { "aria-label"?: string }) {
  const { index, setIndex } = useContext(TabsCtx)
  const items = Children.toArray(children)
  return (
    <div className={`om--tabs ${className}`.trim()} style={style}>
      <div className="om--tab--list" role="tablist" aria-label={ariaLabel}>
        {items.map((child, i) => (
          <TabsItemContext.Provider key={i} value={{ tabIndex: i, selected: index === i, select: () => setIndex(i) }}>
            {child}
          </TabsItemContext.Provider>
        ))}
      </div>
    </div>
  )
}

const TabsItemContext = createContext<{ tabIndex: number; selected: boolean; select: () => void }>({
  tabIndex: 0,
  selected: false,
  select: () => {},
})

export function Tab({ children, disabled }: { children: ReactNode; disabled?: boolean }) {
  const { selected, select } = useContext(TabsItemContext)
  return (
    <button
      type="button"
      role="tab"
      aria-selected={selected}
      disabled={disabled}
      className={`om--tabs__nav-item om--tabs__nav-link ${selected ? "om--tabs__nav-item--selected" : ""}`}
      onClick={select}
    >
      {children}
    </button>
  )
}

export function TabPanels({ children }: { children: ReactNode }) {
  const { index } = useContext(TabsCtx)
  const panels = Children.toArray(children)
  return <div className="om--tab-panels">{panels[index] ?? null}</div>
}

export function TabPanel({ children }: { children: ReactNode }) {
  return (
    <div className="om--tab-panel" role="tabpanel">
      {children}
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* DataTable Primitives                                               */
/* ------------------------------------------------------------------ */
export function TableContainer({ className = "", children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div className={`om--data-table-container ${className}`.trim()} {...rest}>
      {children}
    </div>
  )
}

export function Table({
  size = "md",
  className = "",
  children,
  ...rest
}: TableHTMLAttributes<HTMLTableElement> & { size?: "xs" | "sm" | "md" | "lg" | "xl" }) {
  return (
    <table className={`om--data-table om--data-table--${size} ${className}`.trim()} {...rest}>
      {children}
    </table>
  )
}

export function TableHead({ children, ...rest }: HTMLAttributes<HTMLTableSectionElement>) {
  return <thead {...rest}>{children}</thead>
}

export function TableBody({ children, ...rest }: HTMLAttributes<HTMLTableSectionElement>) {
  return <tbody {...rest}>{children}</tbody>
}

export function TableRow({ children, ...rest }: HTMLAttributes<HTMLTableRowElement>) {
  return <tr {...rest}>{children}</tr>
}

export function TableHeader({ children, ...rest }: ThHTMLAttributes<HTMLTableCellElement>) {
  return <th scope="col" {...rest}>{children}</th>
}

export function TableCell({ children, ...rest }: TdHTMLAttributes<HTMLTableCellElement>) {
  return <td {...rest}>{children}</td>
}

/* ------------------------------------------------------------------ */
/* Accordion                                                          */
/* ------------------------------------------------------------------ */
export function Accordion({ className = "", children }: { className?: string; children: ReactNode }) {
  return <ul className={`om--accordion ${className}`.trim()}>{children}</ul>
}

export function AccordionItem({
  title,
  open: initialOpen = false,
  children,
}: {
  title: ReactNode
  open?: boolean
  children: ReactNode
}) {
  const [open, setOpen] = useState(initialOpen)
  const contentId = useId()
  return (
    <li className={`om--accordion__item ${open ? "om--accordion__item--active" : ""}`}>
      <button
        type="button"
        className="om--accordion__heading"
        aria-expanded={open}
        aria-controls={contentId}
        onClick={() => setOpen((o) => !o)}
      >
        <ChevronRight size={16} className="om--accordion__arrow" aria-hidden="true" />
        <span className="om--accordion__title">{title}</span>
      </button>
      {open && (
        <div id={contentId} className="om--accordion__content">
          {children}
        </div>
      )}
    </li>
  )
}

/* ------------------------------------------------------------------ */
/* CodeSnippet                                                        */
/* ------------------------------------------------------------------ */
export function CodeSnippet({
  type = "multi",
  feedback = "Copied!",
  className = "",
  children,
}: {
  type?: "single" | "inline" | "multi"
  feedback?: string
  className?: string
  children: ReactNode
}) {
  const [copied, setCopied] = useState(false)
  const preRef = useRef<HTMLPreElement>(null)

  const handleCopy = () => {
    const text = preRef.current?.textContent || ""
    void navigator.clipboard?.writeText(text)
    setCopied(true)
    window.setTimeout(() => setCopied(false), 1800)
  }

  return (
    <div className={`om--snippet om--snippet--${type} ${className}`.trim()}>
      <div className="om--snippet-container">
        <pre ref={preRef}>
          <code>{children}</code>
        </pre>
      </div>
      <button type="button" className="om--copy-btn" onClick={handleCopy} aria-label="Copy code">
        <Copy size={14} aria-hidden="true" />
        {copied && <span className="om--copy-btn__feedback">{feedback}</span>}
      </button>
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* ProgressBar                                                        */
/* ------------------------------------------------------------------ */
export function ProgressBar({
  label,
  hideLabel,
  value = 0,
  max = 100,
  status = "active",
  size = "big",
}: {
  label: string
  hideLabel?: boolean
  value?: number
  max?: number
  status?: "active" | "finished" | "error"
  size?: "small" | "big"
}) {
  const pct = max > 0 ? Math.min(100, Math.max(0, Math.round((value / max) * 100))) : 0
  return (
    <div className={`om--progress-bar om--progress-bar--${size} om--progress-bar--${status}`}>
      {!hideLabel && <span className="om--progress-bar__label">{label}</span>}
      <div
        className="om--progress-bar__track"
        role="progressbar"
        aria-label={label}
        aria-valuenow={value}
        aria-valuemin={0}
        aria-valuemax={max}
      >
        <div className="om--progress-bar__fill" style={{ width: `${pct}%` }} />
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* ProgressIndicator & ProgressStep                                   */
/* ------------------------------------------------------------------ */
export function ProgressIndicator({
  spaceEqually,
  children,
}: {
  currentIndex?: number
  spaceEqually?: boolean
  children: ReactNode
}) {
  return (
    <ul className={`om--progress-indicator ${spaceEqually ? "om--progress-indicator--space-equally" : ""}`}>
      {children}
    </ul>
  )
}

export function ProgressStep({
  label,
  secondaryLabel,
  description,
  complete,
  current,
  disabled,
  onClick,
}: {
  label: string
  secondaryLabel?: string
  description?: string
  complete?: boolean
  current?: boolean
  disabled?: boolean
  onClick?: () => void
}) {
  const stateClass = complete
    ? "om--progress-step--complete"
    : current
    ? "om--progress-step--current"
    : "om--progress-step--incomplete"

  return (
    <li className={`om--progress-step ${stateClass} ${disabled ? "om--progress-step--disabled" : ""}`}>
      <button
        type="button"
        className="om--progress-step-button"
        disabled={disabled}
        title={description}
        onClick={onClick}
      >
        <span className="om--progress-step-icon" aria-hidden="true">
          {complete ? <CheckmarkFilled size={16} /> : current ? <RadioButton size={16} /> : <CircleDash size={16} />}
        </span>
        <span className="om--progress-step-text">
          <span className="om--progress-label">{label}</span>
          {secondaryLabel && <span className="om--progress-optional">{secondaryLabel}</span>}
        </span>
      </button>
      <span className="om--progress-line" />
    </li>
  )
}
