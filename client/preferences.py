"""Local UI choices only. Never serialize profiles, keys or live connection state."""
import relay_profiles as profiles


class Preferences:
    def __init__(self):
        self.path = profiles.root() / 'preferences.json'
        try:
            self.data = profiles.read_object(self.path)
        except (ValueError, OSError):
            self.data = {}

    def get(self, section):
        value = self.data.get(section)
        return value if isinstance(value, dict) else {}

    def save(self, section, values):
        if self.data.get(section) == values:
            return
        updated = {**self.data, section: values}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        profiles.write_json(self.path, updated)
        self.data = updated

    def selected(self, name):
        adapters = self.get('adapters')
        if not adapters:
            return name.lower() != 'neko-tun'
        return adapters.get(name.casefold()) is True

    def remember_links(self, visible, selected):
        if visible:
            choices = self.get('adapters').copy()
            choices.update({name.casefold(): name in selected for name in visible})
            self.save('adapters', choices)
