"""Download the official SINTEF Solomon archive and extract its text instances."""

import argparse
import hashlib
import io
import json
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    url = 'https://www.sintef.no/globalassets/project/top/vrptw/solomon/solomon-100.zip'
    content = urlopen(Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=60).read()
    with ZipFile(io.BytesIO(content)) as archive:
        files = [(Path(info.filename).name.lower(), archive.read(info))
                 for info in archive.infolist() if not info.is_dir() and info.filename.lower().endswith('.txt')]
    if len(files) != 56 or len(set(name for name, _ in files)) != 56:
        raise ValueError('Expected 56 distinct Solomon instances.')
    args.out.mkdir(parents=True, exist_ok=True)
    for name, data in files:
        target = args.out / name
        if target.exists() and target.read_bytes() != data:
            raise ValueError(f'Existing instance differs: {target}')
        target.write_bytes(data)
    (args.out / 'solomon-100.zip').write_bytes(content)
    (args.out / 'source.json').write_text(json.dumps({
        'url': url, 'sha256': hashlib.sha256(content).hexdigest(), 'instances': len(files),
    }, indent=2) + '\n', encoding='utf-8')
    print(f'Downloaded {len(files)} instances to {args.out}')


if __name__ == '__main__':
    main()
