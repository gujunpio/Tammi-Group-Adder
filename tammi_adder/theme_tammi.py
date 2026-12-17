"""Tammi Web (Viettel Tammi) authentic light-mode design tokens for Tkinter UI.

Aligned directly with actual Tammi Web screenshots (Settings, Chat, Modals)
and documented in project DESIGN.md:
- White sidebar & header (#FFFFFF) with 1px #EFEFEF dividers
- Soft cool-gray content canvas (#F5F6F8) with pure white cards (#FFFFFF)
- Blush-pink active nav (#FDE8EE + #EE0033 text) instead of heavy solid red
- Clean white outline secondary buttons (#FFFFFF + #DCDFE6)
- Sparing Tammi Crimson (#EE0033) strictly for Primary CTAs & brand accents
"""

from __future__ import annotations

# Brand colors (Viettel Tammi Red — used sparingly per 90/8/2 rule)
BRAND_PRIMARY = "#EE0033"
BRAND_PRIMARY_HOVER = "#D4002D"
BRAND_SOFT_BG = "#FDE8EE"       # Active sidebar item / selected filter chip / soft accent button
BRAND_SOFT_HOVER = "#FAD4DF"    # Hover for blush-pink items
BRAND_SOFT_BORDER = "#F8C4D4"   # Whisper-light pink border
BRAND_DARK_CTA = "#1D1D1D"      # Dark confirm button (modal style)

# Backwards-compatible aliases
BRAND_50 = BRAND_SOFT_BG
BRAND_100 = BRAND_SOFT_HOVER
BRAND_25 = "#FEF2F2"
BRAND_INFO_BLUE = "#1D4ED8"

# Surfaces & backgrounds
BG_SIDEBAR = "#FFFFFF"          # Pure white left navigation column (Tammi Settings style)
BG_HEADER = "#FFFFFF"           # Pure white top header bar (Tammi Settings style)
BG_HEADER_CHAT = BG_HEADER      # Alias preserved for compatibility
BG_CANVAS = "#F5F6F8"           # Cool off-white content canvas behind white cards
BG_CARD = "#FFFFFF"             # Pure white card surface
BG_SUBTLE = "#F7F8FA"           # Subtle stats/log container inside cards
BG_INPUT = "#F4F5F7"            # Soft gray input / combobox fill (Tammi search input style)
BG_HOVER = "#F5F6F8"            # Subtle neutral hover surface
BG_ACTIVE = "#EEF0F4"           # Pressed / subtle active surface
BG_DISABLED = "#F2F3F5"         # Disabled button fill (Tammi modal disabled button)

# Text hierarchy
TEXT_PRIMARY = "#1A1A1A"        # Headings, card titles, primary labels
TEXT_SECONDARY = "#374151"      # Secondary body & inactive menu items
TEXT_TERTIARY = "#6B7280"       # Subtitles & helper descriptions
TEXT_QUATERNARY = "#8C919A"     # Footnotes, timestamps, version caption
TEXT_DISABLED = "#9CA3AF"       # Disabled button/input text
TEXT_ON_BRAND = "#FFFFFF"       # Text on #EE0033 primary buttons / badges

# Dividers & borders
BORDER_DIVIDER = "#EFEFEF"      # 1px structural divider (sidebar right, header bottom)
BORDER_CARD = "#ECEEF2"         # Whisper-light card outline on #F5F6F8 canvas
BORDER_CONTROL = "#DCDFE6"      # Clean outline for white secondary buttons & inputs
BORDER_GRAY = BORDER_CARD       # Alias
BORDER_MUTED = BORDER_CONTROL   # Alias
BORDER_LIGHT = "#D1D5DB"
BORDER_PINK = BRAND_SOFT_BORDER

# Semantic status colors (bg, border, fg)
SEMANTIC_SUCCESS_BG = "#ECFDF3"
SEMANTIC_SUCCESS_BORDER = "#ABEFC6"
SEMANTIC_SUCCESS_FG = "#067647"

SEMANTIC_INFO_BG = "#EFF6FF"
SEMANTIC_INFO_BORDER = "#BFDBFE"
SEMANTIC_INFO_FG = "#1D4ED8"

SEMANTIC_WARNING_BG = "#FFFBEB"
SEMANTIC_WARNING_BORDER = "#FDE68A"
SEMANTIC_WARNING_FG = "#B45309"

SEMANTIC_ERROR_BG = "#FEF2F2"
SEMANTIC_ERROR_BORDER = "#FECACA"
SEMANTIC_ERROR_FG = "#DC2626"
