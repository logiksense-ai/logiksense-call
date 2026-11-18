/**
 * Product identity.
 *
 * The one place screens read the product's name and tagline from. Defaults are
 * set in vite.config.js (shared with index.html); a white-label or renamed
 * deployment overrides VITE_APP_NAME / VITE_APP_TAGLINE in its environment.
 */
export const BRAND = Object.freeze({
  name: import.meta.env.VITE_APP_NAME,
  tagline: import.meta.env.VITE_APP_TAGLINE,
});
