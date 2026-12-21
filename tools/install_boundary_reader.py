"""Install the optional, locally served DWG worker dependency during image build."""
from base64 import b64encode
from hashlib import sha512
from io import BytesIO
from pathlib import Path
import tarfile
from urllib.request import urlopen


URL = 'https://registry.npmjs.org/@mlightcad/libredwg-web/-/libredwg-web-0.9.11.tgz'
DIGEST = 'Dc7RRotH3am4V0f+1yAbpZgZNEd9W6yVWy3dgLCJI+f7q60w2nNrqqczGYhSX5YQ+5SLMti8cg6HyKCFYRr9ag=='


def install():
    folder = Path(__file__).resolve().parents[1] / "static" / "vendor" / "libredwg-0.9.11"
    with urlopen(URL, timeout=60) as response:
        data = response.read(12_000_000)
    if b64encode(sha512(data).digest()).decode() != DIGEST:
        raise ValueError("Invalid DWG reader archive")
    folder.mkdir(exist_ok=True, parents=True)
    with tarfile.open(fileobj=BytesIO(data), mode='r:gz') as archive:
        for name in ('dist/libredwg-web.js', 'wasm/libredwg-web.js', 'wasm/libredwg-web.wasm', 'README.md', 'package.json'):
            content = archive.extractfile('package/' + name)
            (folder / name).parent.mkdir(exist_ok=True, parents=True)
            (folder / name).write_bytes(content.read())


if __name__ == "__main__":
    install()
