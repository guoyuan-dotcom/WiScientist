"""Compare decoded graphics; never modify the saved or regenerated files."""
from pathlib import Path
import hashlib
import shutil
import subprocess
import uuid


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def pixels(left, right):
    from PIL import Image, ImageChops
    with Image.open(left) as a, Image.open(right) as b:
        a.load(); b.load()
        info = {'saved_size': list(a.size), 'regenerated_size': list(b.size),
                'saved_mode': a.mode, 'regenerated_mode': b.mode}
        if a.size != b.size:
            return {**info, 'equal': False, 'reason': 'Pixel dimensions differ.'}
        ordinary = {'1', 'L', 'LA', 'P', 'RGB', 'RGBA', 'CMYK'}
        if a.mode in ordinary and b.mode in ordinary:
            a, b = a.convert('RGBA'), b.convert('RGBA')
            info['comparison_mode'] = 'RGBA decoded pixels'
        elif a.mode != b.mode:
            return {**info, 'equal': False, 'reason': 'Different high-depth image modes; no lossy conversion allowed.'}
        else:
            info['comparison_mode'] = 'native decoded pixels (no depth reduction)'
        equal = a.tobytes() == b.tobytes()
        info.update(equal=equal, saved_pixel_sha256=hashlib.sha256(a.tobytes()).hexdigest(),
                    regenerated_pixel_sha256=hashlib.sha256(b.tobytes()).hexdigest())
        if not equal:
            left_pixels = getattr(a, 'get_flattened_data', a.getdata)()
            right_pixels = getattr(b, 'get_flattened_data', b.getdata)()
            differing = [i for i, (x, y) in enumerate(zip(left_pixels, right_pixels)) if x != y]
            xs = [i % a.width for i in differing]; ys = [i // a.width for i in differing]
            info.update(different_pixels=len(differing), total_pixels=a.width*a.height,
                        bounding_box=[min(xs), min(ys), max(xs)+1, max(ys)+1])
        else:
            info.update(different_pixels=0, total_pixels=a.width*a.height, bounding_box=None)
        return info


def compare(saved, regenerated, artifact_root, command_log=None, dpi=150):
    saved, regenerated = Path(saved), Path(regenerated)
    if sha(saved) == sha(regenerated):
        return {'reproduced': True, 'mode': 'graphic_byte_exact', 'reason': 'Graphic files are byte-identical.'}
    suffix = saved.suffix.lower()
    if suffix == '.png':
        result = pixels(saved, regenerated)
        return {'reproduced': result['equal'], 'mode': 'png_decoded_pixel_exact', 'pixels': result}
    if suffix != '.pdf':
        return {'reproduced': False, 'mode': 'graphic_byte_exact',
                'reason': 'Byte-different graphic type has no approved normalization adapter.'}
    converter = shutil.which('pdftoppm')
    if not converter:
        return {'reproduced': False, 'mode': 'pdf_fixed_dpi_pixel_exact', 'reason': 'pdftoppm is unavailable.'}
    folder = Path(artifact_root) / ('comparison_' + uuid.uuid4().hex[:12])
    folder.mkdir(parents=True, exist_ok=False)
    records = []
    for label, path in [('saved', saved), ('regenerated', regenerated)]:
        argv = [converter, '-r', str(dpi), '-png', str(path), str(folder / label)]
        if command_log:
            command_log(argv, folder, 'figure_comparison_only')
        done = subprocess.run(argv, capture_output=True, timeout=120)
        records.append({'argv': argv, 'returncode': done.returncode,
                        'stderr': done.stderr.decode(errors='replace')})
        if done.returncode:
            return {'reproduced': False, 'mode': 'pdf_fixed_dpi_pixel_exact', 'dpi': dpi,
                    'reason': 'PDF raster comparison failed.', 'commands': records, 'artifacts': str(folder)}
    left, right = sorted(folder.glob('saved-*.png')), sorted(folder.glob('regenerated-*.png'))
    pages = [pixels(a, b) for a, b in zip(left, right)]
    equal = bool(left) and len(left) == len(right) and all(p['equal'] for p in pages)
    return {'reproduced': equal, 'mode': 'pdf_fixed_dpi_pixel_exact', 'dpi': dpi,
            'saved_pages': len(left), 'regenerated_pages': len(right), 'pages': pages,
            'commands': records, 'artifacts': str(folder),
            'reason': 'All pages have identical decoded pixels at the fixed DPI.' if equal else 'Page count, dimensions or decoded pixels differ.'}
