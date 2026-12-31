//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// How a price, a time and a wait are written, wherever the panels write one.
//

/**
 * A price with its unit.
 *
 * A quote carries the price as a bare number; the currency comes from the
 * provider's configuration, and a provider that does not declare one leaves the
 * number to speak for itself rather than being labelled with a guess.
 *
 * Dollars are written '$1,234.50' whatever the editor's locale - which would
 * otherwise make them 'US$1,234.50' or '1.234,50 $' - because that is what a
 * reader looks for, and what the 2D tab's picture writes on a component too
 * ('price_label' in 'partcad/render_overlay.py'). Any other currency is written
 * the locale's way. Only what is shown is: the log and 'pc' keep the code.
 */
export function formatPrice(price: number | null | undefined, currency: string | null | undefined): string {
    if (price === null || price === undefined) {
        return '';
    }
    if (currency && /^[A-Za-z]{3}$/.test(currency)) {
        const code = currency.toUpperCase();
        try {
            return new Intl.NumberFormat(code === 'USD' ? 'en-US' : undefined, {
                style: 'currency',
                currency: code,
            }).format(price);
        } catch {
            // Three letters that are not a currency code after all.
        }
    }
    return currency ? `${price.toFixed(2)} ${currency}` : price.toFixed(2);
}

/** A POSIX timestamp as a local date and time, or '' when there is none. */
export function formatTime(timestamp: number | null | undefined): string {
    if (typeof timestamp !== 'number' || !Number.isFinite(timestamp)) {
        return '';
    }
    // Seconds since the epoch: what a provider's quote carries (see
    // 'examples/provider_store'), where JavaScript counts milliseconds.
    return new Date(timestamp * 1000).toLocaleString();
}

/** A wait in words: '40 seconds', '12 minutes', '23 hours', '6 days'. As 'partcad_utils.ask_again' says the short ones. */
export function duration(seconds: number): string {
    const [count, unit] =
        seconds < 90
            ? [Math.max(Math.round(seconds), 1), 'second']
            : seconds < 90 * 60
              ? [Math.ceil(seconds / 60), 'minute']
              : seconds < 48 * 3600
                ? [Math.round(seconds / 3600), 'hour']
                : [Math.round(seconds / 86400), 'day'];
    return `${count} ${unit}${count === 1 ? '' : 's'}`;
}
