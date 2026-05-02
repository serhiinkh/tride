import os


class EnvSecretProvider:
    def get(self, name: str) -> str:
        value = os.environ.get(name.upper().replace("-", "_"), "")
        if not value:
            raise KeyError(f"secret {name!r} not set in environment")
        return value
