# Conversion pipeline: convert_entry artifacts, rotate param, out-of-bounds crop
# outfill, and one tiny run of the real Floyd-Steinberg dither.
import os

import numpy as np
from PIL import Image

import db
from image import (PALETTE, _crop_with_outfill, convert_entry,
                   dither_floyd_steinberg, entry_artifact_prefix,
                   entry_bmp_path, entry_bin_path)


def _make_entry(base='photo', size=(100, 70), color=(200, 60, 60), **edits):
    """Create original + playlist + entry directly via db layer; returns entry_id."""
    path = os.path.join(db.ORIGINALS_DIR, base + '.jpg')
    Image.new('RGB', size, color).save(path, format='JPEG')
    order = db.load_image_order(owner_id=1)
    if base not in order:
        order.append(base); db.save_image_order(order, owner_id=1)
    pid = db.create_playlist('convtest', owner_id=1)
    uuid = db.get_or_create_image(base, owner_id=1)
    eid = db.add_playlist_entry(pid, uuid, title=base)
    if edits:
        db.update_playlist_entry(eid, **edits)
    return eid


def test_convert_entry_produces_pe_artifacts_with_right_dimensions():
    eid = _make_entry()
    assert convert_entry(eid) is True
    prefix = entry_artifact_prefix(eid)
    assert prefix == f'pe{eid}'

    l_bmp = entry_bmp_path(eid, 800, 480, 'l')
    p_bmp = entry_bmp_path(eid, 800, 480, 'p')
    assert Image.open(l_bmp).size == (800, 480)
    # Portrait artifact is device-rotated into landscape pixel order
    assert Image.open(p_bmp).size == (800, 480)

    for ratio, flip in (('l53', 'u'), ('l53', 'f'), ('p35', 'u'), ('p35', 'f')):
        p = entry_bin_path(eid, 800, 480, ratio, flip)
        assert os.path.exists(p), f'{ratio}_{flip}.bin'
        assert os.path.getsize(p) == 800 * 480 // 2  # 4bpp packed


def test_convert_entry_rotate_90_changes_output():
    """Rotate is applied before crop: a left-red/right-blue image produces
    different artifacts when rotated 90 deg (the split becomes horizontal)."""
    def two_tone(base, rotate):
        path = os.path.join(db.ORIGINALS_DIR, base + '.jpg')
        img = Image.new('RGB', (100, 70), (255, 0, 0))
        img.paste(Image.new('RGB', (50, 70), (0, 0, 255)), (50, 0))
        img.save(path, format='JPEG', quality=95)
        order = db.load_image_order(owner_id=1)
        if base not in order:
            order.append(base); db.save_image_order(order, owner_id=1)
        pid = db.create_playlist('rot' + base, owner_id=1)
        uuid = db.get_or_create_image(base, owner_id=1)
        eid = db.add_playlist_entry(pid, uuid, title=base)
        if rotate:
            db.update_playlist_entry(eid, rotate=rotate)
        assert convert_entry(eid)
        return Image.open(entry_bmp_path(eid, 800, 480, 'l'))

    plain   = two_tone('tt0', 0)
    rotated = two_tone('tt90', 90)
    # Unrotated: left/right split → top-left red-ish, top-right blue-ish
    assert plain.getpixel((10, 240)) != plain.getpixel((790, 240))
    # Rotated 90: split is now top/bottom → left and right edges match
    assert rotated.getpixel((10, 240)) == rotated.getpixel((790, 240))
    assert rotated.getpixel((400, 10)) != rotated.getpixel((400, 470))


def test_crop_with_outfill_out_of_bounds_uses_bg_color():
    img = Image.new('RGB', (100, 70), (200, 60, 60))
    out = _crop_with_outfill(img, -50, -50, 100, 100, '#00ff00')
    assert out.size == (100, 100)
    assert out.getpixel((0, 0)) == (0, 255, 0)      # outfilled corner
    assert out.getpixel((99, 99)) == (200, 60, 60)  # image content
    # Bad bg string falls back to white
    out = _crop_with_outfill(img, -10, -10, 50, 50, 'nonsense')
    assert out.getpixel((0, 0)) == (255, 255, 255)


def test_convert_entry_out_of_bounds_crop_outfills():
    eid = _make_entry(base='oob', crop_l_x=-100, crop_l_y=-60,
                      crop_l_w=100, crop_l_h=60, bg_color='#00ff00')
    assert convert_entry(eid) is True
    l_bmp = Image.open(entry_bmp_path(eid, 800, 480, 'l'))
    assert l_bmp.size == (800, 480)
    # Crop rect is entirely out of bounds → whole output is bg color
    # (green is in the device palette, so it survives quantisation exactly)
    assert l_bmp.getpixel((400, 240)) == (0, 255, 0)


def test_convert_entry_missing_entry_returns_false():
    assert convert_entry(999999) is False


def test_flip_bin_is_bitreversed_variant():
    eid = _make_entry(base='flip')
    convert_entry(eid)
    u = open(entry_bin_path(eid, 800, 480, 'l53', 'u'), 'rb').read()
    f = open(entry_bin_path(eid, 800, 480, 'l53', 'f'), 'rb').read()
    assert len(u) == len(f)
    # flipping twice returns the original
    from image import _flip_bitstream
    assert _flip_bitstream(f) == u


def test_convert_entry_13in3_produces_correct_dimensions():
    """13in3 playlist entry produces 1200×1600 BMPs and 960,000-byte bins."""
    eid = _make_entry(base='photo13')
    from image import convert_entry_13in3, entry_artifact_prefix as eap
    assert convert_entry_13in3(eid) is True
    l_bmp = Image.open(entry_bmp_path(eid, 1600, 1200, 'l'))
    p_bmp = Image.open(entry_bmp_path(eid, 1600, 1200, 'p'))
    assert l_bmp.size == (1200, 1600)
    assert p_bmp.size == (1200, 1600)
    for ratio, flip in (('l43', 'u'), ('l43', 'f'), ('p34', 'u'), ('p34', 'f')):
        p = entry_bin_path(eid, 1600, 1200, ratio, flip)
        assert os.path.exists(p), f'{ratio}_{flip}.bin'
        assert os.path.getsize(p) == 960000  # 1200×1600×4bpp/8 packed 13in3


def test_convert_entry_for_screen_dispatches_correctly():
    """convert_entry_for_screen dispatches to 13in3 path for (1600, 1200)."""
    from image import convert_entry_for_screen, entry_artifact_prefix as eap
    eid = _make_entry(base='screen_dispatch')
    result = convert_entry_for_screen(eid, 1600, 1200)
    assert result is True
    l_bmp = Image.open(entry_bmp_path(eid, 1600, 1200, 'l'))
    assert l_bmp.size == (1200, 1600)


def test_real_dither_tiny():
    """Exercise the REAL Floyd-Steinberg dither (unpatched) on a tiny array."""
    rng = np.random.default_rng(42)
    arr = rng.integers(0, 256, size=(12, 16, 3)).astype(np.float32)
    out = dither_floyd_steinberg(arr, PALETTE)
    assert out.shape == (12, 16, 3)
    palette_set = {tuple(p) for p in PALETTE.astype(int)}
    for px in out.reshape(-1, 3):
        assert tuple(int(v) for v in px) in palette_set


def _python_dither(arr, palette):
    """Run the pure-Python fallback regardless of whether dither_rs is installed.
    Uses the module-level (real) dither_floyd_steinberg imported at collection time:
    the autouse fast_dither fixture replaces pl.dither_floyd_steinberg with a fake."""
    import image.pipeline as pl
    saved = pl._RUST_DITHER
    pl._RUST_DITHER = False
    try:
        return dither_floyd_steinberg(arr, palette)
    finally:
        pl._RUST_DITHER = saved


def test_serpentine_rust_matches_python():
    """Rust extension and Python fallback must agree (both scan serpentine)."""
    import pytest
    import image.pipeline as pl
    if not pl._RUST_DITHER:
        pytest.skip('dither_rs not built')
    rng = np.random.default_rng(0)
    arr = rng.integers(0, 256, size=(24, 31, 3)).astype(np.float32)
    a = pl._dither_rs_impl(np.ascontiguousarray(arr), np.ascontiguousarray(PALETTE))
    b = _python_dither(arr, PALETTE)
    assert np.array_equal(a, b)


def test_serpentine_is_not_left_to_right_only():
    """A flat mid-gray must not give identical statistics-by-direction: row 1 is
    not just row 0 shifted, i.e. odd rows really run right-to-left."""
    arr = np.full((8, 40, 3), 128, dtype=np.float32)
    out = _python_dither(arr, PALETTE)
    assert tuple(out[0, 0]) in {tuple(p) for p in PALETTE.astype(int)}
    # mirrored kernel => the pattern on row 1 differs from row 0
    assert not np.array_equal(out[0], out[1])


def _gradient(h=40, w=60):
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    return np.stack([xx / (w - 1) * 255, yy / (h - 1) * 255,
                     (xx + yy) / (w + h - 2) * 255], axis=2).astype(np.float32)


def test_parity_extremes_and_gradient():
    """Rust == Python exactly on saturated-edge images (stress the diffusion clamp)
    and on a smooth gradient."""
    import pytest
    import image.pipeline as pl
    if not pl._RUST_DITHER:
        pytest.skip('dither_rs not built')
    rng = np.random.default_rng(1)
    cases = [
        rng.choice([0, 1, 254, 255], size=(20, 25, 3)).astype(np.float32),
        _gradient(),
    ]
    for arr in cases:
        a = pl._dither_rs_impl(np.ascontiguousarray(arr), np.ascontiguousarray(PALETTE))
        assert np.array_equal(a, _python_dither(arr, PALETTE))


def test_flat_white_beside_gradient_stays_white():
    """With the black/white passthrough and L1 snaps gone, a flat 255 region (e.g.
    letterbox outfill) next to a gradient must still come out solid white: error
    diffused into it is clamped, and white is exactly representable."""
    arr = np.full((20, 40, 3), 255, dtype=np.float32)
    arr[:, :20] = _gradient(20, 20)
    for out in (_python_dither(arr, PALETTE), dither_floyd_steinberg(arr, PALETTE)):
        assert (out[:, 20:] == 255).all(), int((out[:, 20:] != 255).any(axis=2).sum())
    # and the mirror layout (white on the left, serpentine runs both ways)
    arr = arr[:, ::-1].copy()
    for out in (_python_dither(arr, PALETTE), dither_floyd_steinberg(arr, PALETTE)):
        assert (out[:, :20] == 255).all()


def test_output_is_exact_palette_rows_uint8():
    """Matching/diffusion run in linear light + Lab, but the output must still be the
    exact PALETTE rows as uint8 (the .bin pipeline depends on it), even for
    non-integer and out-of-range input."""
    rng = np.random.default_rng(3)
    arr = (rng.random((16, 20, 3)) * 300 - 20).astype(np.float32)  # includes <0 and >255
    palette_set = {tuple(p) for p in PALETTE.astype(int)}
    for out in (_python_dither(arr, PALETTE), dither_floyd_steinberg(arr, PALETTE)):
        assert out.dtype == np.uint8 and out.shape == arr.shape
        assert {tuple(int(v) for v in px) for px in out.reshape(-1, 3)} <= palette_set


def test_perceptual_parity_rust_vs_python():
    """Rust (f32, libm powf/cbrtf) and Python (np.float32, same formulas and op order)
    are expected to be bit-identical, and are on gradients. Random data is compared via
    an agreement fraction >= 99.9%, because numpy's vectorised float32 power/cbrt may
    legally differ from libm by an ulp on some CPUs/builds, which could flip a near-tie
    palette choice (and then diffusion diverges locally)."""
    import pytest
    import image.pipeline as pl
    if not pl._RUST_DITHER:
        pytest.skip('dither_rs not built')

    def rust(a):
        return pl._dither_rs_impl(np.ascontiguousarray(a), np.ascontiguousarray(PALETTE))

    g = _gradient(48, 64)
    assert np.array_equal(rust(g), _python_dither(g, PALETTE))

    rng = np.random.default_rng(7)
    arr = rng.random((40, 50, 3)).astype(np.float32) * 255
    agree = (rust(arr) == _python_dither(arr, PALETTE)).all(axis=2).mean()
    assert agree >= 0.999, agree
