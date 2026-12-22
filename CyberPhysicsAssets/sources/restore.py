"""Verify the supplement, or recreate the source layout in a new working directory."""
import argparse, contextlib, csv, hashlib, io, json, shutil, struct, zipfile
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent
WATER = {'onset', 'pour', 'scoop'}
SOFT = {'eggplant', 'bread'}
def records(name):
    with (ROOT / name).open(encoding='utf-8', newline='') as stream:
        return list(csv.DictReader(stream))

def digest(data):
    return hashlib.sha256(data).hexdigest()

def check(data, record):
    if len(data) != int(record['bytes']) or digest(data) != record['sha256']:
        raise ValueError('Bad integrity check for ' + str(record))

def inside(parent, path):
    dest = (parent / path).resolve()
    if not dest.is_relative_to(parent.resolve()) or dest == parent.resolve():
        raise ValueError('Unsafe relative path ' + str(path))
    return dest

def arrays(archive, member):
    with np.load(io.BytesIO(archive.read(member)), allow_pickle=False) as data:
        return dict(data)

def mdd_to_numpy(src, destination, n):
    with src as f:
        frames, vertices = struct.unpack('>ii', f.read(8))
        if frames != n or vertices != 4134:
            raise ValueError('Unexpected hand cache shape')
        times = np.frombuffer(f.read(4 * n), '>f4')
        np.testing.assert_allclose(times, np.arange(n) * (519 / 15625), atol=4e-6)
        mm = np.lib.format.open_memmap(destination, mode='w+', shape=(n, vertices, 3), dtype='<f4')
        for i in range(0, n, 32):
            block = f.read(min(n-i, 32) * vertices * 12)
            mm[i:i+32] = np.frombuffer(block, '>f4').reshape(-1, vertices, 3)
        if f.read(1):
            raise ValueError('Unexpected trailing bytes in MDD')
        mm.flush()
        del mm

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cards', type=Path, default=ROOT.parent/'cases', help='Directory with scene/Simulation.zip and scene/Blender.zip')
    parser.add_argument('--out', type=Path, help='New directory. Without this option, verify only.')
    parser.add_argument('--blender', nargs='+', choices=['key','plate','box','spatula','onset','pour','scoop'], default=[],
                        help='Also expand final animated hand surfaces and the required water cache for selected scenes.')
    opt = parser.parse_args()
    if opt.blender and not opt.out:
        parser.error('--blender requires --out')
    if opt.out and opt.out.exists():
        parser.error('Choose an output directory that does not yet exist')
    if (ROOT/'MANIFEST.csv').exists():
        for row in records('MANIFEST.csv'):
            check(inside(ROOT, row['path']).read_bytes(), row)
    with contextlib.ExitStack() as stack:
        archives = {}
        for row in records('ARCHIVES.csv'):
            key = row['scene'] + '/' + row['archive']
            archives[key] = stack.enter_context(zipfile.ZipFile(inside(opt.cards, key)))
            actual = [x for x in archives[key].infolist() if not x.is_dir()]
            if len(actual) != int(row['entries']):
                print('Warning: archive entry count changed in', key)
        refs = records('REFERENCES.csv')
        if opt.out:
            shutil.copytree(ROOT/'tree', opt.out)
        for row in refs:
            if row['archive'] == 'supplement':
                b = inside(ROOT/'tree', row['member']).read_bytes()
            else:
                b = archives[row['archive']].read(row['member'])
            check(b, row)
            if opt.out:
                p = inside(opt.out, row['destination'])
                p.parent.mkdir(parents=True, exist_ok=True)
                with p.open('xb') as f:
                    f.write(b)
        print('Verified', len(refs), 'references across', len(archives), 'archives and the supplement')
        for row in records('CASES.csv'):
            k = row['scene']
            sim = archives[k+'/Simulation.zip']
            bl = archives[k+'/Blender.zip']
            bl.getinfo(row['blender_scene'])
            n = int(row['frames'])
            start, end = int(row['first_frame']), int(row['last_frame'])
            t = arrays(sim, row['simulation_motion'])
            if k in SOFT:
                if k == 'bread':
                    np.testing.assert_array_equal(t['frame'], np.arange(start, end+1))
                    assert t['guide_m'].shape == (n, 585, 3)
                else:
                    assert t['P'].shape[0] > end and t['Q'].shape[0] > end
                print(k, n, 'frames, archived controls checked')
                continue
            np.testing.assert_array_equal(t['frame'], np.arange(start, end+1))
            names = t['object_names'].tolist()
            assert names == row['bodies'].split()
            assert np.all(np.diff(t['timestamp_ns']) > 0)
            base = 'common/mj_inputs/bottle' if k == 'bottle' else k
            src = ROOT/'tree'/base
            with np.load(src/'local.npz', allow_pickle=False) as data:
                obj = dict(data)
            cam = dict(ids=t['frame'], ns=t['timestamp_ns'])
            if k != 'bottle':
                with np.load(src/'camera_model.npz', allow_pickle=False) as data:
                    cam.update(dict(data))
            if k in WATER:
                for name, value in arrays(sim, k+'/fluid/boundaries.npz').items():
                    obj[name] = value * 1000.0 if name.endswith('_v') else value
                ref = arrays(sim, k+'/fluid/reference.npz')
                with np.load(src/'flow/transport.npz', allow_pickle=False) as data:
                    ref.update(dict(data))
                ref['frame'] = t['frame']
                if opt.out:
                    np.savez_compressed(opt.out/base/'flow/state.npz', **ref)
            for i, name in enumerate(names):
                R = t['rotation'][:,i]
                P = t['pos_m'][:,i] * 1000.
                assert np.isfinite(P).all() and np.isfinite(R).all()
                assert np.max(np.abs(np.linalg.det(R)-1)) < 1e-5
                assert np.max(np.abs(R @ R.transpose(0,2,1)-np.eye(3))) < 1e-5
                v, f = obj[name+'_v'], obj[name+'_f']
                assert v.shape[1] == 3 and f.shape[1] == 3 and f.min() >= 0 and f.max() < len(v)
                assert np.isfinite(v).all() and len(obj[name+'_mat']) == len(f)
                obj[name+'_P'], obj[name+'_R'] = P, R
            if opt.out:
                np.savez_compressed(opt.out/base/'objects.npz', **obj)
                np.savez_compressed(opt.out/base/'camera.npz', **cam)
            if k in opt.blender:
                for h in (0, 1):
                    mdd_to_numpy(bl.open(k+'/hand%d.mdd' % h), opt.out/base/('aux/surface%d.npy' % h), n)
                if k in WATER:
                    dest = opt.out/base/'project/liquid.abc'
                    dest.parent.mkdir(exist_ok=True)
                    with bl.open(k+'/liquid.abc') as f, dest.open('xb') as g:
                        shutil.copyfileobj(f, g, length=1024*1024)
            print(k, n, 'frames,', len(names), 'bodies, topology and transforms checked')

if __name__ == '__main__':
    main()

