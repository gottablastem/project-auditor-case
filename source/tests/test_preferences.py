"""Only the explicit UI preferences can cross the persistent-settings boundary."""

from project_auditor.preferences import CHOICES, Preferences


class MemorySettings:
    class Status:
        NoError = 0

    def __init__(self):
        self.items = {}
        self.write_error = False
        self.fallback = True

    def setFallbacksEnabled(self, flag):
        self.fallback = flag

    def value(self, key, fallback=None):
        return self.items.get(key, fallback)

    def setValue(self, key, value):
        self.items[key] = value

    def remove(self, key):
        self.items.pop(key, None)

    def sync(self):
        pass

    def status(self):
        return int(self.write_error)


def test_corrupt_choices_fall_back_without_reading_unrelated_values():
    store = MemorySettings()
    defaults = {key: choices[0] for key, choices in CHOICES.items()}
    store.items.update(
        {
            "preferences/theme": "/some/project/path",
            "preferences/language": ["ru"],
            "preferences/restricted_start": True,
            "preferences/motion": "reduced",
            "preferences/password": "test-not-a-password",
        }
    )
    settings = Preferences(store)
    assert settings.read() == {
        **defaults,
        "motion": "reduced",
        "restricted_start": "on",
    }
    assert settings.privacy_fallback
    assert not store.fallback


def test_preference_writes_are_allowlisted_and_report_store_error():
    store = MemorySettings()
    settings = Preferences(store)
    assert not settings.write("project", "test-data")
    assert not settings.write("language", "es")
    assert not store.items
    assert settings.write("language", "en")
    assert store.items == {"preferences/language": "en"}
    store.write_error = True
    assert not settings.write("motion", "reduced")
    assert settings.read()["motion"] == "system"
    assert not settings.write("language", "ru")
    assert settings.read()["language"] == "en"


def test_only_invalid_privacy_or_unreadable_store_forces_safe_default():
    store = MemorySettings()
    settings = Preferences(store)
    assert settings.read()["restricted_start"] == "off"
    assert not settings.privacy_fallback
    store.items["preferences/theme"] = "old theme"
    assert settings.read()["restricted_start"] == "off"
    store.items["preferences/restricted_start"] = "invalid"
    assert settings.read()["restricted_start"] == "on"
    assert settings.privacy_fallback
    assert settings.write("restricted_start", "off")
    assert settings.read()["restricted_start"] == "off"
    assert not settings.privacy_fallback
    store.write_error = True
    assert settings.read()["restricted_start"] == "on"
    assert settings.privacy_fallback
