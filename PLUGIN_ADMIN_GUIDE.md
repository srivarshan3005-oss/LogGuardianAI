# Plugin Administration

Authenticated API: `/api/v1/plugins/catalog`, `/installed`, `/install`, `/{plugin_id}/{action}`, `/audit`. Admin role is checked server-side for install/lifecycle changes. Catalogue metadata registration is organization scoped. `enable` intentionally fails closed (409) because execution runtime is not present. `disable` and `uninstall` are metadata lifecycle operations. Review audit events for actor and action.
