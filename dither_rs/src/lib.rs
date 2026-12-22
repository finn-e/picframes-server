use ndarray::Array3;
use numpy::{IntoPyArray, PyReadonlyArray2, PyReadonlyArray3};
use pyo3::prelude::*;

// ---- perceptual colour helpers (f32; mirrored op-for-op in image/pipeline.py) ----

const LAB_EPS: f32 = 216.0 / 24389.0;
const LAB_KAPPA: f32 = 24389.0 / 27.0;
// sRGB -> XYZ (D65), rows X, Y, Z
const M: [[f32; 3]; 3] = [
    [0.4124564, 0.3575761, 0.1804375],
    [0.2126729, 0.7151522, 0.0721750],
    [0.0193339, 0.1191920, 0.9503041],
];
// D65 reference white
const WHITE: [f32; 3] = [0.95047, 1.0, 1.08883];

/// sRGB 0..255 -> linear 0..1 (sRGB EOTF, 0.04045 threshold); input clamped to [0, 255].
fn srgb_to_linear(v: f32) -> f32 {
    let c = v.clamp(0.0, 255.0) / 255.0;
    if c <= 0.04045 {
        c / 12.92
    } else {
        ((c + 0.055) / 1.055).powf(2.4)
    }
}

fn lab_f(t: f32) -> f32 {
    if t > LAB_EPS {
        t.cbrt()
    } else {
        (LAB_KAPPA * t + 16.0) / 116.0
    }
}

/// linear RGB (0..1) -> CIE Lab (D65)
fn linear_to_lab(r: f32, g: f32, b: f32) -> [f32; 3] {
    let x = M[0][0] * r + M[0][1] * g + M[0][2] * b;
    let y = M[1][0] * r + M[1][1] * g + M[1][2] * b;
    let z = M[2][0] * r + M[2][1] * g + M[2][2] * b;
    let fx = lab_f(x / WHITE[0]);
    let fy = lab_f(y / WHITE[1]);
    let fz = lab_f(z / WHITE[2]);
    [116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz)]
}

/// Perceptual Floyd-Steinberg dither: quantise an HxWx3 image to a 6-color palette.
///
/// Algorithm (image/pipeline.py::dither_floyd_steinberg is the bit-identical Python fallback):
///   - sRGB input (0..255) is converted to linear light (sRGB EOTF, 0.04045 threshold);
///     error diffusion happens in linear light
///   - serpentine scan: even rows left->right, odd rows right->left with a mirrored kernel
///   - the diffused value is clamped to [0,1] per channel before matching, so accumulated
///     error cannot run away
///   - every pixel is matched (no black/white passthrough or snap shortcuts): nearest
///     palette colour by squared distance in CIE Lab (D65), first-minimum tie-break
///     (matches numpy argmin); palette linear/Lab values are precomputed once
///   - error = clamped value - chosen palette colour (linear), diffused with 7/16, 3/16,
///     5/16, 1/16 (forward, lower-behind, below, lower-forward)
///   - all arithmetic is f32 with a fixed op order so Rust and numpy.float32 agree
///   - output is the exact palette rows (as u8), not the linear values
///
/// img_array : (H, W, 3) f32 array — sRGB pixel values in [0, 255]
/// palette   : (N, 3)    f32 array — palette colors, same range
/// returns   : (H, W, 3) u8 array — quantized image
#[pyfunction]
fn dither_floyd_steinberg<'py>(
    py: Python<'py>,
    img_array: PyReadonlyArray3<'_, f32>,
    palette: PyReadonlyArray2<'_, f32>,
) -> Bound<'py, numpy::PyArray3<u8>> {
    let img = img_array.as_array();
    let pal = palette.as_array();

    let h = img.shape()[0];
    let w = img.shape()[1];
    let n_colors = pal.shape()[0];

    // Build palette as a small stack-friendly array of [f32; 3]
    let pal_data: Vec<[f32; 3]> = (0..n_colors)
        .map(|i| [pal[[i, 0]], pal[[i, 1]], pal[[i, 2]]])
        .collect();

    // Palette in linear light (diffusion space) and in Lab (matching space), once.
    let pal_lin: Vec<[f32; 3]> = pal_data
        .iter()
        .map(|p| [srgb_to_linear(p[0]), srgb_to_linear(p[1]), srgb_to_linear(p[2])])
        .collect();
    let pal_lab: Vec<[f32; 3]> = pal_lin
        .iter()
        .map(|p| linear_to_lab(p[0], p[1], p[2]))
        .collect();

    // padded: (h+1) × (w+2) × 3  — mirrors numpy.pad(img, ((0,1),(1,1),(0,0)), 'edge')
    // Layout: col 0 = left edge, cols 1..=w = image, col w+1 = right edge
    //         row h  = bottom edge copy
    let ph = h + 1;
    let pw = w + 2;
    let mut padded = vec![0f32; ph * pw * 3];

    // Helper closure for flat index into padded
    let pidx = |y: usize, x: usize, c: usize| -> usize { (y * pw + x) * 3 + c };

    for y in 0..h {
        for c in 0..3 {
            // left-edge pad: copy col 0
            padded[pidx(y, 0, c)] = srgb_to_linear(img[[y, 0, c]]);
            // main image content (shifted right by 1)
            for x in 0..w {
                padded[pidx(y, x + 1, c)] = srgb_to_linear(img[[y, x, c]]);
            }
            // right-edge pad: copy last col
            padded[pidx(y, w + 1, c)] = srgb_to_linear(img[[y, w - 1, c]]);
        }
    }
    // Bottom-edge pad: copy row h-1 into row h
    for x in 0..pw {
        for c in 0..3 {
            padded[pidx(h, x, c)] = padded[pidx(h - 1, x, c)];
        }
    }

    let mut idx_map = vec![0usize; h * w];

    // Main dither loop — x ∈ [1, w] corresponds to image col x-1
    for y in 0..h {
        // Serpentine scan: even rows left→right, odd rows right→left. On reversed rows the
        // diffusion kernel is mirrored (forward neighbour is x-1, "behind" neighbour is x+1).
        let rev = y % 2 == 1;
        for i in 0..w {
            let x = if rev { w - i } else { i + 1 };
            let fwd = if rev { x - 1 } else { x + 1 };
            let back = if rev { x + 1 } else { x - 1 };
            // old_val: the error-diffused value (linear light), clamped to [0,1]
            // so accumulated error cannot run away
            let old_r = padded[pidx(y, x, 0)].clamp(0.0, 1.0);
            let old_g = padded[pidx(y, x, 1)].clamp(0.0, 1.0);
            let old_b = padded[pidx(y, x, 2)].clamp(0.0, 1.0);

            // Nearest palette colour: squared distance in Lab, first-minimum
            // (strict <, matches numpy argmin)
            let lab = linear_to_lab(old_r, old_g, old_b);
            let mut best_idx = 0usize;
            let mut best_dist = f32::INFINITY;
            for (i, p) in pal_lab.iter().enumerate() {
                let dl = p[0] - lab[0];
                let da = p[1] - lab[1];
                let db = p[2] - lab[2];
                let dist = dl * dl + da * da + db * db;
                if dist < best_dist {
                    best_dist = dist;
                    best_idx = i;
                }
            }
            idx_map[y * w + (x - 1)] = best_idx;

            let new_r = pal_lin[best_idx][0];
            let new_g = pal_lin[best_idx][1];
            let new_b = pal_lin[best_idx][2];

            let err_r = old_r - new_r;
            let err_g = old_g - new_g;
            let err_b = old_b - new_b;

            // Diffuse error: forward 7/16, lower-behind 3/16, below 5/16, lower-forward 1/16
            for c in 0..3 {
                let err = [err_r, err_g, err_b][c];
                padded[pidx(y, fwd, c)] += err * (7.0 / 16.0);
                padded[pidx(y + 1, back, c)] += err * (3.0 / 16.0);
                padded[pidx(y + 1, x, c)] += err * (5.0 / 16.0);
                padded[pidx(y + 1, fwd, c)] += err * (1.0 / 16.0);
            }
        }
    }

    // Output: the exact palette rows (as given, u8) for each chosen index
    let mut result = Array3::<u8>::zeros((h, w, 3));
    for y in 0..h {
        for x in 0..w {
            let i = idx_map[y * w + x];
            for c in 0..3 {
                result[[y, x, c]] = pal[[i, c]].clamp(0.0, 255.0) as u8;
            }
        }
    }

    result.into_pyarray_bound(py)
}

#[pymodule]
fn dither_rs(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(dither_floyd_steinberg, m)?)?;
    Ok(())
}
