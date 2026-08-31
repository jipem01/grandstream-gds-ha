// Load the presenter before Home Assistant lazily encounters an intercom card.
// Dynamic module imports are deduplicated with the identically versioned Lovelace resource.
window.grandstreamGdsFrontendLoading ||= import(
  "/grandstream_gds/grandstream-gds-intercom.js?v=54"
).catch((error) => {
  console.error("Unable to load Grandstream GDS frontend", error);
  window.grandstreamGdsFrontendLoading = null;
});
