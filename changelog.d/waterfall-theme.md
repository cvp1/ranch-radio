### Added

- The waterfall's colours can be picked apart from the page's theme: the theme menu has a Waterfall list (Match theme, Ranch Radio, X6200 gauss, Viridis, Inferno, Rainbow, Grayscale). A pick repaints the whole waterfall at once, on the radio page, in the 3D view and on the Shack's mini scopes, and reaches every radio frame on the station. "Match theme", the default, keeps today's colours (and the 3D view its own ramp).

### Fixed

- A browser that refuses the site its storage (Brave's Shields blocking cookies, a site-data block) no longer loses the radio page's scope: a settings write at load threw and stopped the page before the scope was made. Theme picks now apply to the page and its frames without storage too, though they are not kept.
