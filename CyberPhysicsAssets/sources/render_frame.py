"""Render one frame from an opened, extracted Blender project with no machine-specific configuration."""
from pathlib import Path
import argparse, sys
import bpy

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('frame', type=int)
parser.add_argument('output', type=Path)
parser.add_argument('--scale', type=int, default=100, choices=range(1, 101), metavar='1-100')
parser.add_argument('--samples', type=int, default=None)
args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
s = bpy.context.scene
if not s.frame_start <= args.frame <= s.frame_end:
    parser.error('The requested frame is outside the project timeline')
if args.output.suffix.lower() != '.png':
    parser.error('Choose a PNG output path')
out = args.output.resolve()
out.parent.mkdir(parents=True, exist_ok=True)
if out.exists():
    parser.error('Choose a new output file')
if s.render.engine == 'CYCLES':
    s.cycles.device = 'CPU'
    if args.samples is not None:
        s.cycles.samples = max(args.samples, 1)
s.render.resolution_percentage = args.scale
s.render.image_settings.file_format = 'PNG'
s.render.filepath = str(out)
s.frame_set(args.frame)
bpy.ops.render.render(write_still=True)
if not out.is_file():
    raise RuntimeError('Blender did not write the requested output file')
print('Rendered', out.name)
