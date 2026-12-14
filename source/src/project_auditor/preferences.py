"""Small, allowlisted host preferences; project contents never enter this store."""

CHOICES = {
    "theme": ("dark", "light", "system"),
    "language": ("ru", "en"),
    "motion": ("system", "reduced"),
    "sidebar": ("auto", "compact", "pinned"),
    "restricted_start": ("off", "on"),
}


class Preferences:
    def __init__(self, store):
        self.store = store
        self.store.setFallbacksEnabled(False)
        self.privacy_fallback = False

    def read(self):
        values = {}
        for key, choices in CHOICES.items():
            value = self.store.value("preferences/" + key, choices[0])
            if key == "restricted_start":
                # A clean profile has no key and receives the normal default.
                # A present but invalid value must not silently permit exports.
                self.privacy_fallback = (
                    value not in choices
                    or self.store.status() != self.store.Status.NoError
                )
                if self.privacy_fallback:
                    value = "on"
            values[key] = value if value in choices else choices[0]
        return values

    def write(self, key, value):
        if key not in CHOICES or value not in CHOICES[key]:
            return False
        name = "preferences/" + key
        previous = self.store.value(name)
        self.store.setValue(name, value)
        self.store.sync()
        if self.store.status() == self.store.Status.NoError:
            return True
        # QSettings can retain a pending in-memory value after an I/O failure.
        if previous is None:
            self.store.remove(name)
        else:
            self.store.setValue(name, previous)
        return False
