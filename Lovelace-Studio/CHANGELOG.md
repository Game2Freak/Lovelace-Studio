# 0.3.2 Beta — guided dashboard updates
- Replace the technical update workflow with three guided steps: choose dashboard, choose YAML file, review and apply. Automatically load the latest live baseline and validate the imported file.
- Remove manual URL-path typing; require explicit acknowledgement and a named dashboard apply/restore button. Keep the server's exact target confirmation, preview binding, stale revision checks, backup and read-back.
- Show changed/added/removed/unchanged views, dashboard-wide settings and view reordering; warn about removed views and collapse the detailed YAML diff.
- Keep the YAML editor, downloads, Samba export and backups under clearly labelled expandable sections. Retain drafts on validation errors or cancelled previews; reload the editor after a verified update.
- Add change-summary and guided workflow regressions. No new permissions, dependencies or changes to the stable channel.

# 0.3.1 Beta — large dashboard uploads
- Send edited YAML as separate bounded 48 KiB byte parts for validation, avoiding single large JSON requests through Home Assistant ingress/reverse proxies (HTTP 413).
- Show upload progress and distinguish gateway request-size errors; retain the full draft after a failed upload.
- Enforce upload size, sequence, UTF-8, expiry and bounded concurrent uploads before handing the complete draft to the existing preview/confirmation workflow. No additional permission or direct dashboard file writes.
- Add regression tests for large UTF-8 configuration uploads, incomplete/invalid parts, expiry, and stale live revisions.

# 0.3.0 Beta — dashboard manager
- Load current storage-mode dashboard via Home Assistant Core's Lovelace API; export full local YAML and explicit Samba-share copy for Nextpad++.
- Import from Files, paste or edit raw YAML; optional lightweight syntax-colour overlay.
- Strict, bounded YAML parsing and basic dashboard validation, view/path summary and bounded diff.
- Explicit target confirmation; check for intervening edits at preview and before save. Core's API does not provide atomic compare-and-swap.
- Persist private snapshots before every update or restore; verify Core read-back; backup listing, download, preview-based rollback and explicit delete.
- Core API permission added for dashboard management; configuration mount still read-only, admin-only ingress and CSRF required. No host ports, outbound uploads, automatic imports, direct storage writes, service calls or add-on management.
- Keep all 0.2.1 discovery/export features and stable branch unchanged.
- Automated unit/HTTP tests against simulated Core, including errors and rollback; test real iPhone and HA on a disposable dashboard first.

# 0.2.1 Beta
- Accept chunked HTTP request bodies used by streaming ingress, in addition to fixed-length requests.
- Separate configuration-only ZIP fallback; clearer error messages.
- Added regression tests for streamed exports.

# 0.2.0 Beta
- Responsive dark discovery interface, inventory statistics and dashboard view manifest.
- Screenshot attachments with preview and removal, JPEG conversion and private local packaging.
- Optional desktop automation helper with interactive local login; no embedded browser or automatic uploads.
- Improved prepared ZIP download and explicit /share file export.
- Dedicated theme export and optional read-only live metadata template.
- Privacy confirmation, restricted ingress access, CSRF and upload-size limits.
- No changes to existing dashboards or devices.

# 0.1.0
Initial experimental storage-dashboard exporter.
