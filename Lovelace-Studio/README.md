# Lovelace Studio Beta — 0.3.2

Manage existing storage-mode Lovelace dashboards from Home Assistant's admin-only Ingress interface on iPhone or desktop. Choose the dashboard, select a new YAML file, review the automatic comparison, then confirm the named update. The Advanced section retains raw editing, downloads and Nextpad++ export. Backups are written before every confirmed save, with preview-based rollback.

Large YAML drafts are uploaded in small parts to avoid gateway request-size limits. Validation still runs on the complete draft before confirmation.

The previous read-only discovery, screenshots and design-package exporter remain available on the same page.

**Beta channel:** add `https://github.com/Game2Freak/Lovelace-Studio#development` to the app store repositories. The stable main-channel app remains independent.

This beta now requests Home Assistant Core API access for the dashboard manager. Configuration files remain mapped read-only. No external ports, automatic file watching, user token entry, outbound upload, automation controls or direct writes to `.storage`. See DOCS.md for the update process, security limitations and tests.
