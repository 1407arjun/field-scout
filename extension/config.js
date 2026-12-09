// Default FieldScout backend. After deploying the shared backend (see the project README,
// "Shared cloud deployment"), set this to its URL, and reload the extension.
// It must match host_permissions in manifest.json (the only backend granted at install). Users can point the
// extension at another backend on the options page; Chrome then asks them to allow that origin.
self.FIELDSCOUT_DEFAULT_BACKEND = "https://field-scout-api.vercel.app";
