import type { ReactNode } from "react";

export type ThemeMode = "light" | "dark";
export type SurfaceToken = "white" | "slate" | "zinc" | "stone" | "ink";
export type AccentToken = "indigo" | "blue" | "emerald" | "amber" | "rose" | "slate";
export type RadiusToken = "none" | "sm" | "md" | "lg" | "full";
export type FontToken = "sans" | "serif" | "mono";
export type DensityToken = "compact" | "comfortable" | "spacious";

export interface DesignTokensProps {
  surface: SurfaceToken;
  accent: AccentToken;
  radius: RadiusToken;
  fontFamily: FontToken;
  density: DensityToken;
  themeMode: ThemeMode;
}

const SAFE_HREF_PREFIXES = ["https://", "/", "#", "mailto:"] as const;

export function sanitizeHref(href?: string | null): string {
  if (!href) {
    return "#";
  }
  const trimmed = href.trim();
  const normalized = trimmed.toLowerCase();
  if (SAFE_HREF_PREFIXES.some((prefix) => normalized.startsWith(prefix))) {
    return trimmed;
  }
  return "#";
}

export function sanitizeImageSrc(assetRef?: string | null): string | null {
  if (!assetRef) {
    return null;
  }
  const trimmed = assetRef.trim();
  if (trimmed.startsWith("/assets/")) {
    return trimmed;
  }
  return null;
}

const PAGE_WIDTH_CLASS: Record<"full" | "7xl" | "6xl" | "5xl", string> = {
  full: "w-full",
  "7xl": "mx-auto max-w-7xl",
  "6xl": "mx-auto max-w-6xl",
  "5xl": "mx-auto max-w-5xl",
};

const PAGE_PADDING_CLASS: Record<"none" | "sm" | "md" | "lg", string> = {
  none: "p-0",
  sm: "px-4 py-4",
  md: "px-6 py-6 md:px-8",
  lg: "px-6 py-10 md:px-12",
};

const SURFACE_CLASS: Record<SurfaceToken, string> = {
  white: "bg-white text-slate-900",
  slate: "bg-slate-50 text-slate-900",
  zinc: "bg-zinc-50 text-zinc-900",
  stone: "bg-stone-50 text-stone-900",
  ink: "bg-slate-950 text-slate-100",
};

const FONT_CLASS: Record<FontToken, string> = {
  sans: "font-sans",
  serif: "font-serif",
  mono: "font-mono",
};

export interface PageProps {
  maxWidth: "full" | "7xl" | "6xl" | "5xl";
  padding: "none" | "sm" | "md" | "lg";
  tokens: DesignTokensProps;
  children?: ReactNode;
}

export function Page({ maxWidth, padding, tokens, children }: PageProps) {
  const surfaceCls = tokens.themeMode === "dark" ? SURFACE_CLASS.ink : SURFACE_CLASS[tokens.surface];
  return (
    <div
      className={`min-h-screen ${surfaceCls} ${FONT_CLASS[tokens.fontFamily]}`}
      data-accent={tokens.accent}
      data-density={tokens.density}
      data-radius={tokens.radius}
    >
      <div className={`${PAGE_WIDTH_CLASS[maxWidth]} ${PAGE_PADDING_CLASS[padding]}`}>
        {children}
      </div>
    </div>
  );
}

const SECTION_BG_CLASS: Record<"transparent" | "subtle" | "surface" | "accent" | "dark", string> = {
  transparent: "bg-transparent",
  subtle: "bg-slate-100/80 text-slate-900",
  surface: "bg-white text-slate-900",
  accent: "bg-indigo-600 text-white",
  dark: "bg-slate-900 text-slate-50",
};

const SECTION_SPACING_CLASS: Record<"sm" | "md" | "lg" | "xl", string> = {
  sm: "py-6",
  md: "py-10",
  lg: "py-16",
  xl: "py-24",
};

export interface SectionProps {
  id: string;
  background: "transparent" | "subtle" | "surface" | "accent" | "dark";
  spacing: "sm" | "md" | "lg" | "xl";
  children?: ReactNode;
}

export function Section({ id, background, spacing, children }: SectionProps) {
  return (
    <section
      id={id}
      className={`${SECTION_BG_CLASS[background]} ${SECTION_SPACING_CLASS[spacing]} px-4 md:px-6`}
    >
      {children}
    </section>
  );
}

const CONTAINER_WIDTH_CLASS: Record<"sm" | "md" | "lg" | "xl" | "7xl", string> = {
  sm: "max-w-screen-sm",
  md: "max-w-screen-md",
  lg: "max-w-screen-lg",
  xl: "max-w-screen-xl",
  "7xl": "max-w-7xl",
};

export interface ContainerProps {
  maxWidth: "sm" | "md" | "lg" | "xl" | "7xl";
  align: "left" | "center";
  children?: ReactNode;
}

export function Container({ maxWidth, align, children }: ContainerProps) {
  const alignCls = align === "center" ? "mx-auto" : "mr-auto";
  return <div className={`w-full ${CONTAINER_WIDTH_CLASS[maxWidth]} ${alignCls}`}>{children}</div>;
}

const GAP_CLASS: Record<"none" | "xs" | "sm" | "md" | "lg" | "xl", string> = {
  none: "gap-0",
  xs: "gap-1.5",
  sm: "gap-3",
  md: "gap-5",
  lg: "gap-8",
  xl: "gap-12",
};

const ALIGN_CLASS: Record<"start" | "center" | "end" | "stretch", string> = {
  start: "items-start",
  center: "items-center",
  end: "items-end",
  stretch: "items-stretch",
};

const JUSTIFY_CLASS: Record<"start" | "center" | "end" | "between", string> = {
  start: "justify-start",
  center: "justify-center",
  end: "justify-end",
  between: "justify-between",
};

export interface StackProps {
  direction: "row" | "column";
  gap: "none" | "xs" | "sm" | "md" | "lg" | "xl";
  align: "start" | "center" | "end" | "stretch";
  justify: "start" | "center" | "end" | "between";
  wrap?: boolean;
  children?: ReactNode;
}

export function Stack({ direction, gap, align, justify, wrap = false, children }: StackProps) {
  const dirCls = direction === "row" ? "flex-col sm:flex-row" : "flex-col";
  const wrapCls = wrap ? "flex-wrap" : "flex-nowrap";
  return (
    <div
      className={`flex ${dirCls} ${wrapCls} ${GAP_CLASS[gap]} ${ALIGN_CLASS[align]} ${JUSTIFY_CLASS[justify]}`}
    >
      {children}
    </div>
  );
}

const GRID_COLS_MOBILE: Record<1 | 2, string> = {
  1: "grid-cols-1",
  2: "grid-cols-2",
};

const GRID_COLS_TABLET: Record<1 | 2 | 3 | 4, string> = {
  1: "sm:grid-cols-1",
  2: "sm:grid-cols-2",
  3: "sm:grid-cols-3",
  4: "sm:grid-cols-4",
};

const GRID_COLS_DESKTOP: Record<1 | 2 | 3 | 4 | 5 | 6, string> = {
  1: "lg:grid-cols-1",
  2: "lg:grid-cols-2",
  3: "lg:grid-cols-3",
  4: "lg:grid-cols-4",
  5: "lg:grid-cols-5",
  6: "lg:grid-cols-6",
};

export interface GridProps {
  columns: 1 | 2 | 3 | 4 | 5 | 6;
  mobileColumns?: 1 | 2;
  tabletColumns?: 1 | 2 | 3 | 4;
  gap: "xs" | "sm" | "md" | "lg" | "xl";
  children?: ReactNode;
}

export function Grid({
  columns,
  mobileColumns = 1,
  tabletColumns = 2,
  gap,
  children,
}: GridProps) {
  return (
    <div
      className={`grid ${GRID_COLS_MOBILE[mobileColumns]} ${GRID_COLS_TABLET[tabletColumns]} ${GRID_COLS_DESKTOP[columns]} ${GAP_CLASS[gap]}`}
    >
      {children}
    </div>
  );
}

export interface NavLinkItem {
  label: string;
  href: string;
}

export interface NavbarProps {
  brandName: string;
  brandHref?: string;
  links: NavLinkItem[];
  ctaLabel?: string | null;
  ctaHref?: string | null;
  sticky?: boolean;
}

export function Navbar({
  brandName,
  brandHref = "/",
  links,
  ctaLabel,
  ctaHref,
  sticky = false,
}: NavbarProps) {
  const stickyCls = sticky ? "sticky top-0 z-20 backdrop-blur" : "";
  return (
    <header
      className={`border-b border-slate-200/80 bg-white/90 px-4 py-3 text-slate-900 ${stickyCls}`}
    >
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4">
        <a href={sanitizeHref(brandHref)} className="text-base font-semibold tracking-tight">
          {brandName}
        </a>
        <nav aria-label="Primary navigation" className="flex flex-wrap items-center gap-5 text-sm">
          {links.map((item, idx) => (
            <a
              key={`${item.label}-${idx}`}
              href={sanitizeHref(item.href)}
              className="text-slate-600 transition-colors hover:text-slate-950"
            >
              {item.label}
            </a>
          ))}
        </nav>
        {ctaLabel ? (
          <a
            href={sanitizeHref(ctaHref)}
            className="inline-flex items-center rounded-md bg-slate-900 px-3.5 py-2 text-sm font-medium text-white transition hover:bg-slate-800"
          >
            {ctaLabel}
          </a>
        ) : null}
      </div>
    </header>
  );
}

export interface HeroProps {
  eyebrow?: string | null;
  heading: string;
  subheading?: string | null;
  align?: "left" | "center";
  primaryCtaLabel?: string | null;
  primaryCtaHref?: string | null;
  secondaryCtaLabel?: string | null;
  secondaryCtaHref?: string | null;
  imageAssetRef?: string | null;
  imageAlt?: string | null;
}

export function Hero({
  eyebrow,
  heading,
  subheading,
  align = "left",
  primaryCtaLabel,
  primaryCtaHref,
  secondaryCtaLabel,
  secondaryCtaHref,
  imageAssetRef,
  imageAlt,
}: HeroProps) {
  const centered = align === "center";
  const resolvedSrc = sanitizeImageSrc(imageAssetRef);
  return (
    <div
      className={`grid gap-8 py-8 ${resolvedSrc ? "lg:grid-cols-12 lg:items-center" : ""} ${centered ? "text-center" : "text-left"}`}
    >
      <div className={`${resolvedSrc ? "lg:col-span-7" : "w-full"} space-y-4`}>
        {eyebrow ? (
          <p className="text-xs font-semibold tracking-wider text-indigo-600 uppercase">
            {eyebrow}
          </p>
        ) : null}
        <h1 className="text-3xl font-bold tracking-tight sm:text-5xl">{heading}</h1>
        {subheading ? (
          <p className={`text-base opacity-80 sm:text-lg ${centered ? "mx-auto max-w-2xl" : "max-w-2xl"}`}>
            {subheading}
          </p>
        ) : null}
        {primaryCtaLabel || secondaryCtaLabel ? (
          <div className={`flex flex-wrap gap-3 pt-2 ${centered ? "justify-center" : "justify-start"}`}>
            {primaryCtaLabel ? (
              <a
                href={sanitizeHref(primaryCtaHref)}
                className="inline-flex items-center rounded-md bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-500"
              >
                {primaryCtaLabel}
              </a>
            ) : null}
            {secondaryCtaLabel ? (
              <a
                href={sanitizeHref(secondaryCtaHref)}
                className="inline-flex items-center rounded-md border border-slate-300 bg-white px-5 py-2.5 text-sm font-semibold text-slate-800 transition hover:bg-slate-50"
              >
                {secondaryCtaLabel}
              </a>
            ) : null}
          </div>
        ) : null}
      </div>
      {imageAssetRef ? (
        <div className="lg:col-span-5">
          {resolvedSrc ? (
            <img
              src={resolvedSrc}
              alt={imageAlt || heading}
              className="aspect-video w-full rounded-lg border border-slate-200 object-cover shadow-sm"
            />
          ) : (
            <div
              role="img"
              aria-label={imageAlt || heading}
              className="flex aspect-video w-full items-center justify-center rounded-lg border border-dashed border-slate-300 bg-slate-100 p-4 text-center text-xs text-slate-500"
            >
              {imageAlt || "Visual frame placeholder"}
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}

const CARD_VARIANT_CLASS: Record<"elevated" | "outlined" | "subtle", string> = {
  elevated: "border border-slate-200 bg-white text-slate-900 shadow-sm",
  outlined: "border border-slate-300 bg-transparent",
  subtle: "border border-slate-200/70 bg-slate-50 text-slate-900",
};

const CARD_PADDING_CLASS: Record<"sm" | "md" | "lg", string> = {
  sm: "p-4",
  md: "p-6",
  lg: "p-8",
};

export interface CardProps {
  title?: string | null;
  subtitle?: string | null;
  variant: "elevated" | "outlined" | "subtle";
  padding: "sm" | "md" | "lg";
  children?: ReactNode;
}

export function Card({ title, subtitle, variant, padding, children }: CardProps) {
  return (
    <article className={`rounded-xl ${CARD_VARIANT_CLASS[variant]} ${CARD_PADDING_CLASS[padding]}`}>
      {title ? <h3 className="text-lg font-semibold tracking-tight">{title}</h3> : null}
      {subtitle ? <p className="mt-1 text-sm opacity-75">{subtitle}</p> : null}
      {children ? <div className={title || subtitle ? "mt-4" : ""}>{children}</div> : null}
    </article>
  );
}

const TEXT_VARIANT_CLASS: Record<
  "h1" | "h2" | "h3" | "h4" | "body" | "lead" | "muted" | "caption",
  string
> = {
  h1: "text-3xl font-bold tracking-tight sm:text-4xl",
  h2: "text-2xl font-semibold tracking-tight sm:text-3xl",
  h3: "text-xl font-semibold tracking-tight",
  h4: "text-base font-semibold",
  lead: "text-lg leading-relaxed",
  body: "text-base leading-relaxed",
  muted: "text-sm opacity-75",
  caption: "text-xs opacity-70",
};

const TEXT_TONE_CLASS: Record<"default" | "muted" | "accent" | "inverse", string> = {
  default: "",
  muted: "text-slate-600",
  accent: "text-indigo-600",
  inverse: "text-white",
};

const TEXT_ALIGN_CLASS: Record<"left" | "center" | "right", string> = {
  left: "text-left",
  center: "text-center",
  right: "text-right",
};

export interface TextProps {
  content: string;
  variant: "h1" | "h2" | "h3" | "h4" | "body" | "lead" | "muted" | "caption";
  tone?: "default" | "muted" | "accent" | "inverse";
  align?: "left" | "center" | "right";
}

export function Text({ content, variant, tone = "default", align = "left" }: TextProps) {
  const cls = `${TEXT_VARIANT_CLASS[variant]} ${TEXT_TONE_CLASS[tone]} ${TEXT_ALIGN_CLASS[align]}`;
  switch (variant) {
    case "h1":
      return <h1 className={cls}>{content}</h1>;
    case "h2":
      return <h2 className={cls}>{content}</h2>;
    case "h3":
      return <h3 className={cls}>{content}</h3>;
    case "h4":
      return <h4 className={cls}>{content}</h4>;
    default:
      return <p className={cls}>{content}</p>;
  }
}

const BUTTON_VARIANT_CLASS: Record<"primary" | "secondary" | "outline" | "ghost", string> = {
  primary: "bg-indigo-600 text-white hover:bg-indigo-500",
  secondary: "bg-slate-900 text-white hover:bg-slate-800",
  outline: "border border-slate-300 bg-white text-slate-900 hover:bg-slate-50",
  ghost: "bg-transparent text-slate-700 hover:bg-slate-100",
};

const BUTTON_SIZE_CLASS: Record<"sm" | "md" | "lg", string> = {
  sm: "px-3 py-1.5 text-xs",
  md: "px-4 py-2 text-sm",
  lg: "px-5 py-2.5 text-base",
};

export interface ButtonProps {
  label: string;
  variant: "primary" | "secondary" | "outline" | "ghost";
  size: "sm" | "md" | "lg";
  href?: string | null;
  disabled?: boolean;
}

export function Button({ label, variant, size, href, disabled = false }: ButtonProps) {
  const baseCls = `inline-flex items-center justify-center rounded-md font-medium transition ${BUTTON_VARIANT_CLASS[variant]} ${BUTTON_SIZE_CLASS[size]} ${disabled ? "pointer-events-none opacity-50" : ""}`;
  if (href && !disabled) {
    return (
      <a href={sanitizeHref(href)} className={baseCls}>
        {label}
      </a>
    );
  }
  return (
    <button type="button" disabled={disabled} className={baseCls}>
      {label}
    </button>
  );
}

const ASPECT_CLASS: Record<"auto" | "square" | "video" | "portrait", string> = {
  auto: "aspect-auto",
  square: "aspect-square",
  video: "aspect-video",
  portrait: "aspect-[3/4]",
};

const ROUNDED_CLASS: Record<"none" | "sm" | "md" | "lg" | "full", string> = {
  none: "rounded-none",
  sm: "rounded-sm",
  md: "rounded-md",
  lg: "rounded-xl",
  full: "rounded-full",
};

export interface ImageProps {
  assetRef: string;
  alt: string;
  aspectRatio?: "auto" | "square" | "video" | "portrait";
  rounded?: "none" | "sm" | "md" | "lg" | "full";
}

export function Image({
  assetRef,
  alt,
  aspectRatio = "video",
  rounded = "md",
}: ImageProps) {
  const resolved = sanitizeImageSrc(assetRef);
  const frameCls = `w-full overflow-hidden border border-slate-200 ${ASPECT_CLASS[aspectRatio]} ${ROUNDED_CLASS[rounded]}`;
  if (resolved) {
    return <img src={resolved} alt={alt} className={`${frameCls} object-cover`} />;
  }
  return (
    <div
      role="img"
      aria-label={alt}
      className={`${frameCls} flex items-center justify-center bg-slate-100 p-4 text-center text-xs text-slate-500`}
    >
      {alt}
    </div>
  );
}

export interface InputProps {
  label: string;
  name: string;
  inputType?: "text" | "email" | "search" | "password" | "number";
  placeholder?: string | null;
  required?: boolean;
}

export function Input({
  label,
  name,
  inputType = "text",
  placeholder,
  required = false,
}: InputProps) {
  const inputId = `ff-input-${name}`;
  return (
    <div className="w-full space-y-1.5">
      <label htmlFor={inputId} className="block text-sm font-medium text-slate-700">
        {label}
      </label>
      <input
        id={inputId}
        name={name}
        type={inputType}
        placeholder={placeholder ?? undefined}
        required={required}
        className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none"
      />
    </div>
  );
}

const BADGE_TONE_CLASS: Record<"neutral" | "accent" | "success" | "warning" | "danger", string> = {
  neutral: "bg-slate-100 text-slate-700",
  accent: "bg-indigo-100 text-indigo-700",
  success: "bg-emerald-100 text-emerald-700",
  warning: "bg-amber-100 text-amber-800",
  danger: "bg-rose-100 text-rose-700",
};

export interface BadgeProps {
  label: string;
  tone?: "neutral" | "accent" | "success" | "warning" | "danger";
}

export function Badge({ label, tone = "neutral" }: BadgeProps) {
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${BADGE_TONE_CLASS[tone]}`}
    >
      {label}
    </span>
  );
}

const DIVIDER_SPACING_CLASS: Record<"sm" | "md" | "lg", string> = {
  sm: "my-2",
  md: "my-4",
  lg: "my-8",
};

export interface DividerProps {
  orientation?: "horizontal" | "vertical";
  spacing?: "sm" | "md" | "lg";
}

export function Divider({ orientation = "horizontal", spacing = "md" }: DividerProps) {
  if (orientation === "vertical") {
    return <div role="separator" aria-orientation="vertical" className="mx-3 h-6 w-px bg-slate-200" />;
  }
  return <hr className={`border-slate-200 ${DIVIDER_SPACING_CLASS[spacing]}`} />;
}

export interface FooterProps {
  copyrightText: string;
  links: NavLinkItem[];
}

export function Footer({ copyrightText, links }: FooterProps) {
  return (
    <footer className="mt-8 border-t border-slate-200 px-4 py-8 text-sm text-slate-600">
      <div className="mx-auto flex max-w-7xl flex-col items-start justify-between gap-4 sm:flex-row sm:items-center">
        <p>{copyrightText}</p>
        <nav aria-label="Footer navigation" className="flex flex-wrap gap-4">
          {links.map((item, idx) => (
            <a
              key={`${item.label}-${idx}`}
              href={sanitizeHref(item.href)}
              className="transition-colors hover:text-slate-950"
            >
              {item.label}
            </a>
          ))}
        </nav>
      </div>
    </footer>
  );
}
