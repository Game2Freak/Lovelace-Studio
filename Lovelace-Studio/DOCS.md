# Lovelace Studio Beta 0.3.2

## Update the existing beta
In Home Assistant, open **Settings → Apps/Add-ons → Lovelace Studio Beta**, update to 0.3.2, start it and select Open Web UI. If the update is not listed, refresh the app store repository. Keep the stable Lovelace Studio 0.1.0 installation untouched. No host port, token entry or additional HACS card is needed. Make a Home Assistant backup before testing. The existing Core API permission via the Supervisor proxy is unchanged; no new permissions are needed for this update.

## Update a dashboard — three steps
1. **Choose dashboard.** For first testing, create a separate manually configured test dashboard in HA with at least one view. Premium Dark is preselected if available. Purely YAML-mode, strategy-only, empty/automatic dashboards are not managed.
2. **Choose updated YAML file.** Select the complete .yaml or .yml from Files (not a ZIP). Studio automatically reads the most recent live configuration, imports the draft and checks it. If validation fails, the draft is retained and can be checked again or edited in Advanced. If there are no changes, nothing needs applying.
3. **Review & apply.** Review the plain-language view counts, changed/added/removed views, view order and dashboard-wide settings. Expand the detailed YAML changes as needed (red removed, green added). A removed view warning is shown. Tick the named acknowledgement and select **Back up & apply to [dashboard]**. There is no path to type. The button stays disabled until you tick the confirmation. Cancel leaves the draft intact without updating HA.

The update is a full replacement, not a merge: review possible removal of manual edits. YAML validation checks the structure but does not verify every card, entity, custom resource or frontend rendering. If the bounded diff is truncated, download and compare the complete YAML separately before applying. YAML is serialised from Core's JSON configuration, so comments, formatting and anchors are not preserved; all JSON-compatible dashboard data and card templates are retained.

A short-lived one-use preview is bound to the dashboard's identity and the live revision. The UI sends the exact reviewed path internally together with your acknowledgement. The server still rejects a mismatched or unconfirmed target, intervening edits and expired previews. Avoid simultaneous edits in another tab: Core does not provide atomic compare-and-swap.

Studio creates a private snapshot before a confirmed save, checks the live revision again, sends the save through Core and checks the read-back digest. Success is shown with the backup ID, and the live editor is reloaded if possible. If the save is uncertain, no automatic retry is attempted; reload/check the dashboard first. Refresh Home Assistant and verify it renders correctly.

### Advanced — edit or export YAML
- Select a dashboard, expand Advanced and choose **Load current YAML**. Download to Files or save a timestamped unredacted copy to /share/lovelace-studio/ for Samba/Nextpad++. A prepared download link remains available if the Companion app does not automatically save the file.
- Edit or paste raw YAML in the editor, choose optional basic syntax colours, then tap **Check edited YAML**. Download the draft before discarding it. The editor never runs card code.
- To return to the guided workflow, choose a new file using the main file picker.

### Backups & restore
Choose the dashboard, expand **Backups & restore** and select **Show backups** if needed. Download, preview a restore, or explicitly delete a backup. Restoring uses the same named confirmation and creates a pre-restore backup. Each snapshot is bound to its original dashboard identity. Backups are private and unredacted; new saves are declined if backup creation fails or the limits (200 files or 256 MiB) are reached. Keep separate Home Assistant backups.

## Existing visual discovery / export

1. Add the repository URL with `#development` in Home Assistant's app/add-on store. Install Lovelace Studio Beta, start it, and select Open Web UI.
2. Check discovery counts. On iPhone or desktop, take dashboard screenshots and choose them in the add-on. Images are previewed and converted to JPEG locally. Remove any that should not be shared.
3. Optional automatic desktop capture: download the capture plan and capture helper, put them in the same folder, open a terminal and run the three commands shown in the UI. Sign into Home Assistant in the temporary browser when asked. Screenshots are saved to a desktop folder; review and attach them in the add-on. The helper has not been live-tested; browser installation and sandbox support are required. Full-page captures may miss nested scroll containers; sensitive pages are skipped unless requested.
4. Optional metadata: copy the read-only template into Home Assistant Developer Tools -> Template, then paste its JSON result into the add-on. Only supported feature metadata and selected sensor/climate/light states are retained.
5. Check the privacy box and select Prepare ZIP download, then tap the prepared link. If downloading in the Companion app fails, use Safari or Save to /share. If exporting still fails, Configuration only (fallback) collects the dashboard configuration without screenshot attachments or metadata. That option creates a new file in `/share/lovelace-studio/`; the user can access it using existing trusted file access. Delete local exports when no longer needed if desired.
6. Review the export before sharing privately. It can contain sensitive information despite filtering. Never commit it to a public repository.


## Security, scope and limits
- The configuration mount remains read-only. Dashboard changes are submitted through Home Assistant's existing administrator-authenticated Lovelace commands, not direct storage writes. `homeassistant_api: true` provides Core administrator-level permission and the app token therefore must be protected. It stays inside the app; the UI never receives it. This app only implements a fixed list of dashboard operations and has no generic API proxy, service-call access, Supervisor management permission, host network or exposed host port.
- Ingress admin panel only, ingress gateway IP check, existing CSRF guard for every manager POST, local private backups, explicit confirmation, size limits, one-use previews and digest verification. No outward transfer. The separate redacted discovery ZIP is unchanged in purpose; **manager YAML and backups are intentionally unredacted** and may contain credentials or private URLs already present in a dashboard. Do not publish or share them publicly. Any explicit `/share` export is readable according to your Samba permissions.
- Draft validation uses independent 48 KiB UTF-8 byte parts (about 64 KiB per JSON request) to avoid gateway HTTP 413 errors on large dashboards. The server assembles the complete draft in memory before preview; incomplete uploads expire after 15 minutes, and only four may be active. No dashboard is modified by uploading.
- Limit 6 MiB imported YAML, 12 MiB normalised configuration, bounded nesting and node count. Only plain JSON-compatible YAML maps/lists/scalars are supported. Custom tags, includes, merges, anchors/aliases, duplicate keys, empty/strategy-only dashboards and non-string mapping keys are rejected. No automation or other config changes. No automatic import/watch of the shared folder.
- Trust dashboard YAML you import: Lovelace custom cards and templates are executed by HA's frontend, not the manager, and third-party configurations can contain harmful actions or untrusted code. Validate & compare is a structural check, not a frontend security review.
- The app retains the existing discovery behavior, read-only configuration file mapping, local screenshot packaging, and privacy review. A full installation or backup includes HA's other integrations, HACS resources and uploaded assets separately. Dashboard Manager backups are not full Home Assistant backups.
- Tests: locally run `python -m pip install PyYAML==6.0.3 websockets==16.0` then `python -m unittest -v`. HTTP, simulated Core protocol, import, preview, backup, restore, stale revision, validation and error cases are covered. Run `node --test test_manager_ui.js` for simulated frontend workflow tests (no real browser or HA connection). Live Core permission/protocol, ingress downloads and iPhone frontend behavior must be tested on a disposable dashboard before using Premium Dark.

References:
- https://contributors.home-assistant.io/apps/guides/communication/
- https://developers.home-assistant.io/docs/apps/presentation/
