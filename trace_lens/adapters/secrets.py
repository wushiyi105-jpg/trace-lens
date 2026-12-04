from pathlib import Path
from cryptography.fernet import Fernet


class SecretBox:
    def __init__(self, root: Path):
        root.mkdir(parents=True, exist_ok=True)
        path = root / 'master.key'
        if not path.exists():
            try:
                with path.open('xb') as f:
                    f.write(Fernet.generate_key())
                path.chmod(0o600)
            except FileExistsError:
                pass
        self.cipher = Fernet(path.read_bytes())

    def encrypt(self, value: str) -> str:
        return self.cipher.encrypt(value.encode()).decode() if value else ''

    def decrypt(self, value: str) -> str:
        return self.cipher.decrypt(value.encode()).decode() if value else ''
