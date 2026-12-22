# Lovelace Studio Beta

1. Add the repository URL with `#development` in Home Assistant's app/add-on store. Install Lovelace Studio Beta, start it, and select Open Web UI.
2. Check discovery counts. On iPhone or desktop, take dashboard screenshots and choose them in the add-on. Images are previewed and converted to JPEG locally. Remove any that should not be shared.
3. Optional automatic desktop capture: download the capture plan and capture helper, put them in the same folder, open a terminal and run the three commands shown in the UI. Sign into Home Assistant in the temporary browser when asked. Screenshots are saved to a desktop folder; review and attach them in the add-on. The helper has not been live-tested; browser installation and sandbox support are required. Full-page captures may miss nested scroll containers; sensitive pages are skipped unless requested.
4. Optional metadata: copy the read-only template into Home Assistant Developer Tools -> Template, then paste its JSON result into the add-on. Only supported feature metadata and selected sensor/climate/light states are retained.
5. Check the privacy box and select Prepare ZIP download, then tap the prepared link. If downloading in the Companion app fails, use Safari or Save to /share. If exporting still fails, Configuration only (fallback) collects the dashboard configuration without screenshot attachments or metadata. That option creates a new file in `/share/lovelace-studio/`; the user can access it using existing trusted file access. Delete local exports when no longer needed if desired.
6. Review the export before sharing privately. It can contain sensitive information despite filtering. Never commit it to a public repository.

## Security and limits
Home Assistant configuration is mapped read-only. The shared folder is writable solely for explicitly requested exports. Ingress is admin-only and the server accepts only Supervisor's ingress gateway IP. POST requests require an in-memory CSRF token. There is no Core/Supervisor admin API permission, no credential entry through the add-on, and no outbound upload. No secret file or YAML include is resolved. Dedicated theme YAML is parsed with safe loading and tagged values redacted. The theme export is best effort.

Screenshot collection in the add-on is manual, with optional automated desktop helper as an alternative. All images must be reviewed; automatic masks are incomplete. The helper does not store login credentials or browser profiles. No unattended embedded browser is started by the add-on.

Existing dashboards, devices, scripts and automations are not modified. Test the beta independently of v0.1.0.
