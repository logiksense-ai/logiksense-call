import { clsx } from "clsx"
import { extendTailwindMerge } from "tailwind-merge"

/**
 * Class merging that knows this project's custom scale (tailwind.config.js),
 * so `cn("text-2xs", "text-sm")` resolves to one size and a custom shadow
 * replaces another rather than both being emitted.
 */
const twMerge = extendTailwindMerge({
  extend: {
    theme: {
      text: ["2xs"],
      shadow: ["popover"],
    },
  },
})

export function cn(...inputs) {
  return twMerge(clsx(inputs))
}
