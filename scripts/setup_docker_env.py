"""Generate missing private settings for the local Docker services once."""

from pathlib import Path
import secrets


def main():
    """Prepare the local Docker environment file with any missing settings."""
    path = Path('.env')
    if path.exists() and path.is_symlink():
        raise SystemExit('Use a regular local .env file, not a symlink.')
    existing = path.read_text() if path.exists() else ''
    names = {line.split('=', 1)[0].strip() for line in existing.splitlines()
             if '=' in line and not line.lstrip().startswith('#')}
    additions = [name + '=' + secrets.token_hex(32)
                 for name in ('SECRET_KEY', 'FEEDBACK_API_KEY', 'POSTGRES_PASSWORD')
                 if name not in names]
    if not path.exists():
        path.touch(mode=0o600, exist_ok=False)
    if additions:
        with path.open('a') as file:
            if existing and not existing.endswith('\n'):
                file.write('\n')
            file.write('\n'.join(additions) + '\n')
    path.chmod(0o600)
    print('Local .env is ready. Existing keys were preserved; no secrets were printed.')


if __name__ == '__main__':
    main()
