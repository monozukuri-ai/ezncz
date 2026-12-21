use super::vertex_limit;
use crate::{binary::Bytes, Geometry, Point3, Result};

// Translate to the first vertex before taking cross products. A small lot may
// sit on a national grid millions of units from the coordinate origin.
fn area_xy(points: &[Point3]) -> f64 {
    let o = points[0];
    let mut sum = 0.0;
    let mut correction = 0.0;
    for pair in points[1..].windows(2) {
        let (a, b) = (pair[0], pair[1]);
        let cross = (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x);
        let term = cross - correction;
        let next = sum + term;
        correction = (next - sum) - term;
        sum = next;
    }
    0.5 * sum.abs()
}

pub(super) fn polyline(b: Bytes<'_>, p: usize, label: String, max: usize) -> Result<Geometry> {
    let flags = b.u32(p + 15)?;
    let start = p + 27;
    let bytes = b.len().saturating_sub(start);
    if bytes < 48 || !bytes.is_multiple_of(24) {
        return Err(b.invalid(start, "invalid 24-byte vertex array"));
    }
    vertex_limit(b, bytes / 24, max)?;
    // The common position may be zero. It is not an extra vertex.
    let points = (start..b.len())
        .step_by(24)
        .map(|i| b.xy(i, b.f64(i + 16)?))
        .collect::<Result<Vec<_>>>()?;
    let first = points[0];
    let last = points[points.len() - 1];
    let repeated = first.x == last.x && first.y == last.y;
    let path_value = b.f64(p + 19).ok();
    let distance = |a: Point3, b: Point3| (b.x - a.x).hypot(b.y - a.y);
    let length_xy = points
        .windows(2)
        .map(|pair| distance(pair[0], pair[1]))
        .sum::<f64>();
    if points.len() >= 3 && (flags & 1 != 0 || repeated) {
        Ok(Geometry::Polygon {
            area_xy: area_xy(&points),
            length_xy: length_xy + distance(last, first),
            path_value,
            points,
            label,
            flags,
        })
    } else {
        Ok(Geometry::Polyline {
            points,
            label,
            flags,
            path_value,
            length_xy,
        })
    }
}

pub(super) fn curve(b: Bytes<'_>, p: usize, max: usize) -> Result<Geometry> {
    let base = b.point(8)?;
    let start = p + 36;
    let bytes = b.len().saturating_sub(start);
    if bytes < 18 || !bytes.is_multiple_of(9) {
        return Err(b.invalid(start, "invalid compressed curve samples"));
    }
    let n = bytes / 9;
    vertex_limit(b, n, max)?;
    let mut points = Vec::with_capacity(n);
    let mut vertex_flags = Vec::with_capacity(n);
    for at in (start..b.len()).step_by(9) {
        // Every sample is relative to the same origin. Adjacent flagged
        // samples delimit gaps used by elevation labels.
        let x = base.x + b.f32(at + 4)?;
        let y = base.y + b.f32(at)?;
        points.push(
            Point3::checked(x, y, base.z)
                .ok_or_else(|| b.invalid(at, "invalid curve coordinate"))?,
        );
        vertex_flags.push(b.u8(at + 8)?);
    }
    Ok(Geometry::Curve {
        points,
        vertex_flags,
    })
}

pub(super) fn rectangle(b: Bytes<'_>, p: usize) -> Result<Geometry> {
    let a = b.point(8)?;
    let c = b.xy(p + 18, a.z)?;
    let rotation = b.f32(p + 34)?;
    let (sin, cos) = rotation.sin_cos();
    let point = |x: f64, y: f64| {
        Point3::checked(a.x + x * cos - y * sin, a.y + x * sin + y * cos, a.z)
            .ok_or_else(|| b.invalid(p + 18, "invalid rotated corner"))
    };
    let (w, h) = (c.x - a.x, c.y - a.y);
    let points = [a, point(w, 0.)?, point(w, h)?, point(0., h)?];
    Ok(Geometry::Rectangle {
        points,
        rotation,
        label: b.string(p, 17)?,
    })
}

pub(super) fn clothoid(b: Bytes<'_>, p: usize, max: usize) -> Result<Geometry> {
    let origin = b.point(8)?;
    let tangent = b.xy(p, origin.z)?;
    let sign = b.i16(p + 16)?;
    let length = b.f64(p + 18)?;
    let radius = b.f64(p + 26)?;
    if !matches!(sign, -1 | 1)
        || b.i16(p + 34)? != sign
        || length <= 0.
        || radius <= 0.
        || length > 1e9
        || length / radius > 32.
        || tangent == origin
    {
        return Err(b.invalid(p, "unsupported transition curve parameters"));
    }
    // Curvature changes linearly with arc length. Integrate unit tangent
    // vectors over successive intervals using Simpson's rule. More intervals
    // for larger turns, bounded by the parameter check above.
    let heading = (tangent.y - origin.y).atan2(tangent.x - origin.x);
    let turn = -(sign as f64) * 0.5 * length / radius;
    let segments = 64.max((turn.abs() * 64.).ceil() as usize);
    vertex_limit(b, segments + 1, max)?;
    let mut points = Vec::with_capacity(segments + 1);
    let mut dx = 0.;
    let mut dy = 0.;
    let step = length / segments as f64;
    let dir = |i: f64| (heading + turn * (i / segments as f64).powi(2)).sin_cos();
    points.push(origin);
    for i in 0..segments {
        let i = i as f64;
        let (ay, ax) = dir(i);
        let (by, bx) = dir(i + 0.5);
        let (cy, cx) = dir(i + 1.);
        dx += step * (ax + 4. * bx + cx) / 6.;
        dy += step * (ay + 4. * by + cy) / 6.;
        points.push(
            Point3::checked(origin.x + dx, origin.y + dy, origin.z)
                .ok_or_else(|| b.invalid(p, "invalid transition curve coordinate"))?,
        );
    }
    Ok(Geometry::Clothoid {
        points,
        tangent,
        sign,
        length,
        radius,
    })
}
