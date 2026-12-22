#!/usr/bin/env python3
"""Check full files against this export, optionally for selected cases or paths."""
import argparse, hashlib, sys
from pathlib import Path
root = Path(__file__).resolve().parent
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paths', nargs='*', help='Relative paths, for example cases/pour or film')
    args=parser.parse_args()
    paths={Path(x.rstrip('/')).as_posix() for x in args.paths}
    checked=size=bad=0
    seen=set()
    for rec in (root/'SHA256SUMS').read_text(encoding='utf-8').splitlines():
        digest,name=rec.split('  ',1)
        matches={p for p in paths if name==p or name.startswith(p+'/') or p=='.'}
        if paths and not matches:
            continue
        seen.update(matches)
        file=root/name
        if not file.is_file():
            print('Missing',name)
            bad+=1
            continue
        with file.open('rb') as stream:
            head=stream.read(1024)
            if head.startswith(b'version https://git-lfs.github.com/spec/v1\n'):
                print('Git LFS content required',name)
                bad+=1
                continue
            h=hashlib.sha256(head)
            for block in iter(lambda:stream.read(2**20),b''):
                h.update(block)
        if h.hexdigest()!=digest:
            print('Checksum mismatch',name)
            bad+=1
            continue
        checked+=1
        size+=file.stat().st_size
    if paths-seen:
        print('Unknown paths',sorted(paths-seen))
        bad+=len(paths-seen)
    print(f'Verified {checked} files ({size:,} bytes). Problems {bad}.')
    return int(bool(bad) or not checked)
if __name__=='__main__':
    sys.exit(main())

